# -*- coding: utf-8 -*-
"""片段缩略图线程生命周期回归：运行中的 QThread 不能被提前回收。"""
from __future__ import annotations

import gc
import threading
import time

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from app.modules.lego import clip_widget as CW


@pytest.fixture(scope="module")
def qt_app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(["clip-worker-lifetime-test"])


def test_reschedule_while_thumbnail_worker_running_keeps_it_and_retries_later(monkeypatch, tmp_path, qt_app):
    started = threading.Event()
    release = threading.Event()
    calls = []

    def slow_extract(path, timestamps, height, is_interrupted=None):
        calls.append(path)
        started.set()
        release.wait(5.0)
        return [], 0.0

    monkeypatch.setattr(CW, "_extract_filmstrip_frames", slow_extract)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    clip = CW.ClipWidget(
        {"id": "c1", "path": str(video), "duration": 20.0, "start_time": 0.0, "track": 0, "type": "video"}
    )
    clip.resize(240, 48)

    clip._schedule_thumbnail_generation()
    assert started.wait(2.0)
    first_worker = clip._thumbnail_worker
    assert first_worker is not None and first_worker.isRunning()

    clip._schedule_thumbnail_generation()

    assert clip._thumbnail_worker is first_worker
    assert clip._thumb_retry_pending is True
    assert len(calls) == 1  # 旧线程未结束前不启动第二个线程

    release.set()
    deadline = time.time() + 4.0
    while time.time() < deadline:
        QtCore.QCoreApplication.processEvents()
        if len(calls) >= 2 and clip._thumbnail_worker is None:
            break
        time.sleep(0.02)

    assert len(calls) >= 2  # finished 后自动重试最新 key
    assert clip._thumbnail_worker is None
    assert clip not in getattr(CW, "_RETIRED_MEDIA_WORKERS", set())


def test_retire_running_worker_survives_local_reference_gc(qt_app):
    started = threading.Event()

    class BlockingThread(QtCore.QThread):
        def run(self):
            started.set()
            while not self.isInterruptionRequested():
                time.sleep(0.01)

    worker = BlockingThread()
    worker.setObjectName("BlockingThread")
    worker.finished.connect(worker.deleteLater)
    worker.start()
    assert started.wait(2.0)

    CW._retire_running_media_worker(worker)
    assert worker in CW._RETIRED_MEDIA_WORKERS

    del worker
    gc.collect()
    assert len(CW._RETIRED_MEDIA_WORKERS) == 1

    retired = next(iter(CW._RETIRED_MEDIA_WORKERS))
    retired.requestInterruption()
    deadline = time.time() + 3.0
    while time.time() < deadline and CW._RETIRED_MEDIA_WORKERS:
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.02)

    assert not CW._RETIRED_MEDIA_WORKERS
