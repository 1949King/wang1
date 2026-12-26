# -*- coding: utf-8 -*-
"""时间线预览轴与逐帧定位：悬停不改播放头、单击定位、拖动不误触。"""
from __future__ import annotations

import types

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
QtGui = pytest.importorskip("PySide6.QtGui")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
QtTest = pytest.importorskip("PySide6.QtTest")

from app.modules.lego.timeline_widget import TimelineWidget


@pytest.fixture(scope="module")
def qt_app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(["preview-axis-test"])


def _make_timeline(qt_app):
    tl = TimelineWidget()
    tl.resize(1200, 480)
    tl.show()
    qt_app.processEvents()
    clip = {
        "id": "clip_preview_axis",
        "name": "clip.mp4",
        "path": str(r"D:\no_such_preview_axis\clip.mp4"),
        "start_time": 2.0,
        "duration": 12.0,
        "in_point": 0.0,
        "out_point": 12.0,
        "track": 0,
        "type": "video",
        "effects": {},
        "transitions": [],
    }
    widget = tl.add_clip(clip, 0)
    widget._thumbnails_generated = True
    tl._snap_enabled = False
    qt_app.processEvents()
    assert widget is not None and widget.width() > 20
    return tl, widget, clip


def _mouse_event(kind, local, global_pos, button, buttons, modifiers=None):
    return QtGui.QMouseEvent(
        kind,
        QtCore.QPointF(local),
        QtCore.QPointF(global_pos),
        button,
        buttons,
        modifiers if modifiers is not None else QtCore.Qt.KeyboardModifier.NoModifier,
    )


def test_preview_axis_hover_emits_time_without_moving_formal_playhead(qt_app):
    tl, widget, clip = _make_timeline(qt_app)
    hovered = []
    hidden = []
    tl.preview_hovered.connect(hovered.append)
    tl.preview_hidden.connect(lambda: hidden.append(True))
    tl.set_playhead_position(0.0)

    local_x = int(widget.width() * 0.45)
    gpos = widget.mapToGlobal(QtCore.QPoint(local_x, max(1, widget.height() // 2)))
    tl.update_preview_hover(gpos)

    expected = clip["start_time"] + local_x / tl.px_per_sec()
    assert hovered and abs(hovered[-1] - expected) <= tl.frame_duration() + 1e-6
    assert tl._preview_guide.guide_time == pytest.approx(hovered[-1])
    assert tl._playhead_pos == pytest.approx(0.0)
    assert widget._pending_seek_global is None

    tl.clear_preview_hover()
    assert hidden == [True]
    assert tl._preview_guide.guide_time is None
    assert tl._playhead_pos == pytest.approx(0.0)


def test_click_on_filmstrip_seeks_formal_playhead_to_clicked_position(qt_app):
    tl, widget, clip = _make_timeline(qt_app)
    tl.set_playhead_position(0.0)
    moved = []
    tl.playhead_moved.connect(moved.append)

    local_x = int(widget.width() * 0.42)
    QtTest.QTest.mouseClick(
        widget,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.QPoint(local_x, max(1, widget.height() // 2)),
    )
    qt_app.processEvents()

    expected = clip["start_time"] + local_x / tl.px_per_sec()
    assert moved and abs(tl._playhead_pos - expected) <= tl.frame_duration() + 1e-6
    assert moved[-1] == pytest.approx(tl._playhead_pos)
    assert widget._pending_seek_global is None
    assert tl._preview_click_pending_global is None


def test_seek_after_hover_ends_preview_axis_state(qt_app):
    tl, widget, _clip = _make_timeline(qt_app)
    hidden = []
    tl.preview_hidden.connect(lambda: hidden.append(True))
    tl.set_playhead_position(0.0)
    gpos = widget.mapToGlobal(QtCore.QPoint(int(widget.width() * 0.4), max(1, widget.height() // 2)))
    tl.update_preview_hover(gpos)
    assert tl._preview_guide.guide_time is not None

    tl.seek_to_global_pos(gpos)

    assert hidden == [True]
    assert tl._preview_guide.guide_time is None
    assert tl._playhead_pos > 0.0


def test_audio_track_click_also_seeks_preview_time(qt_app):
    tl, _video_widget, _video_clip = _make_timeline(qt_app)
    audio = {
        "id": "audio_preview_axis",
        "name": "clip.mp4 (音频)",
        "path": str(r"D:\no_such_preview_axis\clip.mp4"),
        "start_time": 3.0,
        "duration": 8.0,
        "in_point": 0.0,
        "out_point": 8.0,
        "track": 1,
        "type": "audio",
        "effects": {},
        "transitions": [],
    }
    audio_widget = tl.add_clip(audio, 1)
    audio_widget._waveform_peaks = []
    audio_widget._waveform_failed = True
    tl.set_playhead_position(0.0)
    qt_app.processEvents()

    local_x = int(audio_widget.width() * 0.35)
    QtTest.QTest.mouseClick(
        audio_widget,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.QPoint(local_x, max(1, audio_widget.height() // 2)),
    )
    qt_app.processEvents()

    expected = audio["start_time"] + local_x / tl.px_per_sec()
    assert abs(tl._playhead_pos - expected) <= tl.frame_duration() + 1e-6


def test_dragging_clip_moves_it_without_seeking_formal_playhead(qt_app):
    tl, widget, _clip = _make_timeline(qt_app)
    tl.set_playhead_position(0.0)
    moved = []
    tl.playhead_moved.connect(moved.append)

    start_local = QtCore.QPoint(int(widget.width() * 0.5), max(1, widget.height() // 2))
    end_local = QtCore.QPoint(start_local.x() + 48, start_local.y())
    start_global = widget.mapToGlobal(start_local)
    end_global = widget.mapToGlobal(end_local)
    widget.mousePressEvent(
        _mouse_event(
            QtCore.QEvent.Type.MouseButtonPress,
            start_local,
            start_global,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton,
        )
    )
    widget.mouseMoveEvent(
        _mouse_event(
            QtCore.QEvent.Type.MouseMove,
            end_local,
            end_global,
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.MouseButton.LeftButton,
        )
    )
    widget.mouseReleaseEvent(
        _mouse_event(
            QtCore.QEvent.Type.MouseButtonRelease,
            end_local,
            end_global,
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.NoButton,
        )
    )
    qt_app.processEvents()

    assert widget._did_edit_drag is False  # 松手后已复位
    assert tl._playhead_pos == pytest.approx(0.0)
    assert moved == []


def test_hover_preview_restores_editor_state_after_preview_only_render():
    EM = pytest.importorskip("app.modules.lego.editor_module")

    class FakeEditor:
        _current_clip = "selected-clip"
        _playhead_position = 4.0
        _current_time = 4.0
        _video_source = "orig.mp4"
        _preview_seg_key = ("orig",)
        _preview_hovering = False

        def _render_timeline_frame(self, timeline_t, *, preview_only=False):
            assert preview_only is True
            assert self._preview_hovering is True
            self._current_clip = "hovered-clip"
            self._playhead_position = float(timeline_t)
            self._current_time = float(timeline_t)
            self._video_source = "hover.mp4"
            self._preview_seg_key = ("hover",)

    fake = FakeEditor()
    fake._render_hover_preview_at = types.MethodType(EM.EditorModule._render_hover_preview_at, fake)
    fake._render_hover_preview_at(9.5)

    assert fake._current_clip == "selected-clip"
    assert fake._playhead_position == pytest.approx(4.0)
    assert fake._current_time == pytest.approx(4.0)
    assert fake._video_source == "orig.mp4"
    assert fake._preview_seg_key == ("orig",)
    assert fake._preview_hovering is False
