# -*- coding: utf-8 -*-
"""首素材自动画幅：按视频真实宽高/旋转后的显示比例，不吸附固定预设。"""
from __future__ import annotations

import types

import pytest

from app.core.sequence_format import SequenceFormat


@pytest.fixture(scope="module")
def qt_app():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(["auto-format-test"])


def test_from_video_size_keeps_arbitrary_real_ratio():
    sf = SequenceFormat.from_video_size(960, 544)
    assert (sf.width, sf.height) == (960, 544)
    assert sf.aspect == "30:17"
    assert sf.fit_mode == "contain"

    sf2 = SequenceFormat.from_video_size(2560, 1080)
    assert (sf2.width, sf2.height) == (2560, 1080)
    assert sf2.aspect == "64:27"

    sf3 = SequenceFormat.from_video_size(1080, 2400)
    assert (sf3.width, sf3.height) == (1080, 2400)
    assert sf3.aspect == "9:20"
    assert sf3.orientation() == "竖屏"


def test_from_video_size_odd_edges_make_even_without_preset_snap():
    sf = SequenceFormat.from_video_size(1919, 1080)
    assert (sf.width, sf.height) == (1918, 1080)
    assert sf.aspect == "959:540"
    assert sf.fit_mode == "contain"

    cover = SequenceFormat.from_video_size(1280, 536, fit_mode="cover")
    assert (cover.width, cover.height) == (1280, 536)
    assert cover.aspect == "160:67"
    assert cover.fit_mode == "cover"


def test_from_video_size_invalid_returns_default():
    assert SequenceFormat.from_video_size(0, 1080) == SequenceFormat.default()
    assert SequenceFormat.from_video_size(1920, -1) == SequenceFormat.default()


def test_adapt_sequence_format_to_probed_video_size():
    from app.modules.lego import editor_module as EM

    calls = []

    class FakeEditor:
        _clips = []
        _sequence_format = SequenceFormat.default()

        def _probe_video_display_size(self, path):
            calls.append(("probe", path))
            return (960, 544)

        def _apply_sequence_format_to_export_combos(self):
            calls.append(("combos", self._sequence_format.to_dict()))

        def _refresh_preview_aspect_badge(self):
            calls.append(("badge", self._sequence_format.badge_text()))

    fake = FakeEditor()
    fake._adapt_sequence_format_to_video = types.MethodType(
        EM.EditorModule._adapt_sequence_format_to_video, fake
    )
    assert fake._adapt_sequence_format_to_video("video.mp4") is True

    sf = fake._sequence_format
    assert (sf.width, sf.height) == (960, 544)
    assert sf.aspect == "30:17"
    assert sf.fit_mode == "contain"
    assert [c[0] for c in calls] == ["probe", "combos", "badge"]


def test_adapt_sequence_format_preserves_user_fit_mode_and_skips_existing_video():
    from app.modules.lego import editor_module as EM

    class FakeEditor:
        _clips = []
        _sequence_format = SequenceFormat("9:16", 1080, 1920, "cover")

        def _probe_video_display_size(self, path):
            return (1440, 1080)

        def _apply_sequence_format_to_export_combos(self):
            pass

        def _refresh_preview_aspect_badge(self):
            pass

    fake = FakeEditor()
    fake._adapt_sequence_format_to_video = types.MethodType(
        EM.EditorModule._adapt_sequence_format_to_video, fake
    )
    assert fake._adapt_sequence_format_to_video("horizontal.mp4") is True
    assert (fake._sequence_format.width, fake._sequence_format.height) == (1440, 1080)
    assert fake._sequence_format.aspect == "4:3"
    assert fake._sequence_format.fit_mode == "cover"

    # 已有视频片段时不再改画幅，也不应触发探测。
    class Existing(FakeEditor):
        _clips = [{"id": "c1", "type": "video"}]

        def _probe_video_display_size(self, path):
            raise AssertionError("不应重新探测/更改已有工程的画幅")

    existing = Existing()
    existing._sequence_format = fake._sequence_format
    existing._adapt_sequence_format_to_video = types.MethodType(
        EM.EditorModule._adapt_sequence_format_to_video, existing
    )
    assert existing._adapt_sequence_format_to_video("vertical.mp4") is False
    assert (existing._sequence_format.width, existing._sequence_format.height) == (1440, 1080)


def test_adapt_force_overrides_existing_video_project_with_imported_ratio():
    from app.modules.lego import editor_module as EM

    class FakeEditor:
        _clips = [{"id": "old", "type": "video"}]
        _sequence_format = SequenceFormat("9:16", 1080, 1920, "contain")

        def _probe_video_display_size(self, path):
            return (960, 544)

        def _apply_sequence_format_to_export_combos(self):
            return None

        def _refresh_preview_aspect_badge(self):
            return None

    fake = FakeEditor()
    fake._adapt_sequence_format_to_video = types.MethodType(
        EM.EditorModule._adapt_sequence_format_to_video, fake
    )
    assert fake._adapt_sequence_format_to_video("horizontal.mp4", force=True) is True
    assert (fake._sequence_format.width, fake._sequence_format.height) == (960, 544)
    assert fake._sequence_format.aspect == "30:17"
    assert fake._sequence_format.orientation() == "横屏"


def test_probe_video_display_size_swaps_rotated_portrait(monkeypatch):
    from app.modules.lego import editor_module as EM
    import app.modules.lego.video_processor as VP

    fake = types.SimpleNamespace()
    fake._probe_video_display_size = types.MethodType(
        EM.EditorModule._probe_video_display_size, fake
    )
    monkeypatch.setattr(
        VP,
        "get_video_info",
        lambda path: types.SimpleNamespace(width=1920, height=1080, rotation=-90.0),
    )
    assert fake._probe_video_display_size("portrait.mp4") == (1080, 1920)

    monkeypatch.setattr(
        VP,
        "get_video_info",
        lambda path: types.SimpleNamespace(width=1920, height=1080, rotation=0.0),
    )
    assert fake._probe_video_display_size("landscape.mp4") == (1920, 1080)


def test_export_panel_init_inherits_auto_matched_format(qt_app):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from app.modules.lego import editor_module as EM
    from app.modules.lego.editor_ui_builder_mixin import EditorUiBuilderMixin

    class FakeEditor:
        _sequence_format = SequenceFormat.from_video_size(960, 544)

        def __init__(self):
            self._platform_var = QtWidgets.QComboBox()
            self._platform_var.addItems(["抖音", "快手", "视频号", "B站", "小红书", "默认"])
            self._output_mode_var = QtWidgets.QComboBox()
            self._output_mode_var.addItems([
                "漫剧竖屏快切", "自定义参数", "30秒爆款引流", "90秒剧情解说",
                "8分钟挂车长视频", "B站横屏长视频",
            ])
            self._resolution_var = QtWidgets.QComboBox()
            self._resolution_var.addItems(["1080x1920", "720x1280", "1920x1080", "1280x720", "1080x1080"])
            self._aspect_var = QtWidgets.QComboBox()
            self._aspect_var.addItems(["9:16", "16:9", "1:1", "4:3"])
            self._fit_mode_var = QtWidgets.QComboBox()
            self._fit_mode_var.addItem("等比黑边", "contain")
            self._fit_mode_var.addItem("裁切铺满", "cover")

        def _refresh_preview_aspect_badge(self):
            return None

        def _refresh_export_project_info(self):
            return None

    fake = FakeEditor()
    for name in ("_set_export_combo_text", "_apply_sequence_format_to_export_combos"):
        setattr(fake, name, types.MethodType(getattr(EM.EditorModule, name), fake))
    fake._init_export_panel_from_current_format = types.MethodType(
        EditorUiBuilderMixin._init_export_panel_from_current_format, fake
    )
    fake._init_export_panel_from_current_format()

    sf = fake._sequence_format
    assert (sf.width, sf.height) == (960, 544)
    assert sf.aspect == "30:17"
    assert sf.fit_mode == "contain"
    assert fake._platform_var.currentText() == "B站"
    assert fake._output_mode_var.currentText() == "自定义参数"
    assert fake._resolution_var.currentText() == "960x544"
    assert fake._aspect_var.currentText() == "30:17"
    assert fake._fit_mode_var.currentData() == "contain"
