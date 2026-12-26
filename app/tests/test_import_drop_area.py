# -*- coding: utf-8 -*-
"""左侧导入栏桌面拖放：真实 Qt 拖放事件 → 导入栏 handler → 导入链路。"""
from __future__ import annotations

import os
import types

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
QtGui = pytest.importorskip("PySide6.QtGui")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from app.modules.lego.import_drop_area import ImportDropCard, video_paths_from_mime

_MIME_KEEPALIVE = []


@pytest.fixture(scope="module")
def qt_app():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(["import-drop-test"])
    return app


def _video(tmp_path, name="clip.mp4"):
    p = tmp_path / name
    p.write_bytes(b"not-a-real-video")
    return p


def _mime(paths):
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def _drop_event(paths):
    mime = _mime(paths)
    _MIME_KEEPALIVE.append(mime)
    return QtGui.QDropEvent(
        QtCore.QPointF(4.0, 4.0),
        QtCore.Qt.DropAction.CopyAction,
        mime,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )


def test_video_paths_from_mime_filters_missing_unsupported_and_dirs(tmp_path):
    video = _video(tmp_path, "a.MP4")
    txt = tmp_path / "note.txt"
    txt.write_text("x", encoding="utf-8")
    folder = tmp_path / "folder.mp4"
    folder.mkdir()

    got = video_paths_from_mime(_mime([video, txt, folder, tmp_path / "missing.mp4", video]))

    assert got == [os.path.normpath(str(video))]


def test_drop_card_accepts_enter_and_emits_files_on_drop(qt_app, tmp_path):
    video = _video(tmp_path, "拖入 视频.mp4")
    card = ImportDropCard()
    received = []
    card.files_dropped.connect(received.append)

    enter_mime = _mime([video])
    _MIME_KEEPALIVE.append(enter_mime)
    enter = QtGui.QDragEnterEvent(
        QtCore.QPoint(4, 4),
        QtCore.Qt.DropAction.CopyAction,
        enter_mime,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    card.dragEnterEvent(enter)
    assert enter.isAccepted()
    assert bool(card.property("dragActive")) is True

    drop = _drop_event([video])
    card.dropEvent(drop)

    assert drop.isAccepted()
    assert received == [[os.path.normpath(str(video))]]
    assert not card.property("dragActive")


def test_drop_card_rejects_non_video_without_emitting(qt_app, tmp_path):
    txt = tmp_path / "note.txt"
    txt.write_text("x", encoding="utf-8")
    card = ImportDropCard()
    received = []
    card.files_dropped.connect(received.append)

    enter_mime = _mime([txt])
    _MIME_KEEPALIVE.append(enter_mime)
    enter = QtGui.QDragEnterEvent(
        QtCore.QPoint(4, 4),
        QtCore.Qt.DropAction.CopyAction,
        enter_mime,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    card.dragEnterEvent(enter)
    drop = _drop_event([txt])
    card.dropEvent(drop)

    assert not enter.isAccepted()
    assert not drop.isAccepted()
    assert received == []


def test_left_import_panel_is_wired_to_drop_handler(qt_app, tmp_path):
    from app.modules.lego.editor_ui_builder_mixin import EditorUiBuilderMixin

    class Host(EditorUiBuilderMixin):
        def __init__(self):
            self.button_imports = 0
            self.dropped_paths = []

        def _import_video(self):
            self.button_imports += 1

        def _on_import_files_dropped(self, paths):
            self.dropped_paths.extend(paths)

    host = Host()
    card = host._create_left_panel()
    assert isinstance(card, ImportDropCard)
    assert card.acceptDrops() is True

    video = _video(tmp_path, "desktop.mp4")
    card.dropEvent(_drop_event([video]))

    assert host.dropped_paths == [os.path.normpath(str(video))]
    assert host.button_imports == 0


def test_import_video_and_drop_share_single_file_import_entry(monkeypatch, tmp_path):
    EM = pytest.importorskip("app.modules.lego.editor_module")

    class FakeEditor:
        def __init__(self):
            self.calls = []

        def _import_video_file(self, path):
            self.calls.append(path)
            return True

    fake = FakeEditor()
    for name in ("_import_video", "_on_import_files_dropped"):
        setattr(fake, name, types.MethodType(getattr(EM.EditorModule, name), fake))
    video = _video(tmp_path, "dialog.mp4")
    monkeypatch.setattr(EM.QFileDialog, "getOpenFileName", lambda *a, **k: (str(video), "视频文件"))

    assert fake._import_video() is True
    fake._on_import_files_dropped([str(video), str(video)])

    assert fake.calls == [str(video), str(video), str(video)]


def test_import_video_file_updates_preview_asset_and_source(monkeypatch, tmp_path):
    EM = pytest.importorskip("app.modules.lego.editor_module")
    import app.core.local_asset_manager as LAM

    calls = []

    class FakeAsset:
        def to_dict(self):
            return {"id": "a1", "name": "clip.mp4", "path": r"D:\videos\clip.mp4", "width": 1280, "height": 720}

    class FakeBus:
        def emit(self, event, payload):
            calls.append(("event", event, payload))

    class FakeEditor:
        def __init__(self):
            self._video_source = ""
            self._playhead_position = 9.0
            self._event_bus = FakeBus()

        def _update_import_preview(self, path):
            calls.append(("preview", path))

        def _load_video(self, path):
            calls.append(("load", path))

        def _kick_proxy_for_path(self, path, width=0, height=0):
            calls.append(("proxy", path, width, height))

    fake = FakeEditor()
    fake._import_video_file = types.MethodType(EM.EditorModule._import_video_file, fake)
    monkeypatch.setattr(LAM.local_asset_manager, "import_asset", lambda path, category="videos": FakeAsset())

    src = str(tmp_path / "clip.mp4")
    assert fake._import_video_file(src) is True
    assert calls[0] == ("preview", src)
    assert ("load", r"D:\videos\clip.mp4") in calls
    assert ("proxy", r"D:\videos\clip.mp4", 1280, 720) in calls
    assert fake._video_source == r"D:\videos\clip.mp4"
    assert fake._playhead_position == 0.0
    assert calls[-1][0] == "event" and calls[-1][2]["asset_id"] == "a1"
