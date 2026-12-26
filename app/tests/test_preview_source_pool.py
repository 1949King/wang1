# -*- coding: utf-8 -*-
"""多轨辅助预览源池：复用、有界淘汰、缩放与清理。"""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from app.core.preview_manager import PreviewManager
from app.core.preview_source_pool import AuxVideoSource, PreviewSourcePool


class _FakeManager:
    preview_quality = "low"

    def _apply_effects_sync(self, frame, effects):
        return frame

    def _ndarray_to_qimage(self, frame):
        return frame


def _make_video(path: Path, color, *, size=(1280, 720), frames=12) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, size)
    assert writer.isOpened(), "cv2 VideoWriter 无法创建测试视频"
    try:
        frame = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        frame[:] = color
        for _ in range(frames):
            writer.write(frame)
    finally:
        writer.release()


def test_pool_reuses_source_and_evicts_oldest_lru():
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for i, color in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255))):
            p = Path(d) / f"src{i}.mp4"
            _make_video(p, color)
            paths.append(str(p))
        pool = PreviewSourcePool(max_sources=2)
        manager = _FakeManager()
        try:
            first = pool.get_frame(paths[0], 0.2, manager)
            assert first is not None
            assert first.shape[:2] == (360, 640)  # low 档长边 640，按源宽高缩放
            pool.get_frame(paths[1], 0.2, manager)
            pool.get_frame(paths[0], 0.3, manager)
            assert pool.size() == 2 and pool.open_count == 2
            pool.get_frame(paths[2], 0.2, manager)
            assert pool.size() == 2 and pool.open_count == 3 and pool.evicted_count == 1
            # 渲染缓存清掉后仍能靠 raw 缓存取回，不重新打开解码器
            pool.clear_rendered()
            again = pool.get_frame(paths[2], 0.2, manager)
            assert again is not None and again.shape[:2] == (360, 640)
            assert pool.open_count == 3
        finally:
            pool.close_all()
        assert pool.size() == 0


def test_sequential_read_skips_seek_and_failure_resets_cursor():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "seq.mp4"
        _make_video(p, (10, 20, 30), size=(320, 180), frames=8)
        src = AuxVideoSource(str(p))
        try:
            seeks: list[int] = []
            orig_cap = src._cap

            class _SpyCap:
                def __init__(self, cap):
                    self._cap = cap
                    self.fail_next = False

                def set(self, prop, value):
                    if prop == cv2.CAP_PROP_POS_FRAMES:
                        seeks.append(int(value))
                    return self._cap.set(prop, value)

                def read(self):
                    if self.fail_next:
                        self.fail_next = False
                        return False, None
                    return self._cap.read()

                def grab(self):
                    return self._cap.grab()

                def release(self):
                    return self._cap.release()

            spy = _SpyCap(orig_cap)
            src._cap = spy
            assert src._read_frame(0) is not None
            assert src._read_frame(1) is not None
            assert src._read_frame(2) is not None
            # 仅首帧 seek 一次；后续 gap==0 直接顺序 read，不再 seek
            assert seeks == [0]
            # 模拟第 3 帧读失败：游标必须复位为 -1，下次重试重新 seek 恢复
            spy.fail_next = True
            assert src._read_frame(3) is None
            assert src._next_idx == -1
            assert src._read_frame(3) is not None
            assert seeks == [0, 3]
        finally:
            src.close()


def test_preview_manager_routing_quality_and_promote_release():
    with tempfile.TemporaryDirectory() as d:
        p_main = Path(d) / "main.mp4"
        p_aux = Path(d) / "overlay.mp4"
        _make_video(p_main, (200, 10, 10), size=(1280, 720), frames=10)
        _make_video(p_aux, (10, 200, 10), size=(1280, 720), frames=10)
        pm = PreviewManager()
        try:
            pm.set_preview_quality("low")
            assert pm.open_video(str(p_main), preload=False, for_scrub=True)
            # 活动源走 get_frame_at，不进入辅助池
            with patch.object(pm, "get_frame_at", wraps=pm.get_frame_at) as spy_main:
                img_main = pm.get_frame_from_source(str(p_main), 0.2)
                assert img_main is not None
                assert spy_main.call_count == 1
                assert pm._aux_preview_pool.size() == 0
            # 非活动源走辅助池，low 档缩放为 640x360
            img_low = pm.get_frame_from_source(str(p_aux), 0.2)
            assert img_low is not None
            assert (img_low.width(), img_low.height()) == (640, 360)
            assert pm._aux_preview_pool.size() == 1
            assert pm._aux_preview_pool.open_count == 1
            # 切回 high 档后清辅助 rendered 缓存，不重开解码器但产出高清帧
            pm.set_preview_quality("high")
            img_high = pm.get_frame_from_source(str(p_aux), 0.2)
            assert img_high is not None
            assert (img_high.width(), img_high.height()) == (1280, 720)
            assert pm._aux_preview_pool.open_count == 1
            # 将辅助源切为主源时，辅助池同步释放同路径句柄（不留双句柄）
            assert pm.open_video(str(p_aux), preload=False, for_scrub=True)
            assert pm._aux_preview_pool.size() == 0
        finally:
            pm.shutdown()
