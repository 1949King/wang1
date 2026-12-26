# -*- coding: utf-8 -*-
"""轨道静音/独奏接通导出，变速音画使用同一倍率的 atempo 链（2026-12-26）。"""
import math
import re
import sys
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest

from app.modules.lego.timeline_track_state import effective_track_volume

pytestmark = pytest.mark.unit


def _tracks():
    return [
        {"type": "video", "name": "主视频", "volume": 1.0, "muted": False, "solo": False},
        {"type": "audio", "name": "BGM", "volume": 0.5, "muted": False, "solo": False},
        {"type": "audio", "name": "人声", "volume": 1.0, "muted": True, "solo": False},
    ]


def _editor(tracks, clips=()):
    """最小宿主：只提供导出读取的轨道表、片段快照和真实的有效音量方法。"""
    from app.modules.lego.editor_module import EditorModule

    host = SimpleNamespace(
        _timeline_widget=SimpleNamespace(_tracks=tracks),
        _timeline_store=SimpleNamespace(snapshot=lambda: list(clips)),
        _is_linked_video_audio_clip=lambda clip: False,
    )
    host._track_volume_for_clip = MethodType(EditorModule._track_volume_for_clip, host)
    return host


def test_effective_track_volume_applies_mute_solo_and_zero():
    tracks = _tracks()
    assert effective_track_volume(tracks, {"track": 1}) == pytest.approx(0.5)
    assert effective_track_volume(tracks, {"track": 2}) == 0.0

    tracks[1]["solo"] = True
    assert effective_track_volume(tracks, {"track": 0}) == 0.0
    assert effective_track_volume(tracks, {"track": 1}) == pytest.approx(0.5)
    assert effective_track_volume(tracks, {"track": 2}) == 0.0

    tracks = _tracks()
    tracks[0]["volume"] = 0
    assert effective_track_volume(tracks, {"track": 0}) == 0.0

    assert effective_track_volume(tracks, {"track": 99}) == 1.0
    assert effective_track_volume([], {"track": 0}) == 1.0
    assert effective_track_volume(tracks, None) == 1.0


def test_editor_track_gain_uses_effective_volume():
    host = _editor(_tracks())
    assert host._track_volume_for_clip({"track": 1}) == pytest.approx(0.5)
    assert host._track_volume_for_clip({"track": 2}) == 0.0
    assert host._track_volume_for_clip({"track": 99}) == 1.0
    assert host._track_volume_for_clip(None) == 1.0


def test_single_clip_audio_edits_do_not_take_raw_export_fast_path(tmp_path):
    from app.modules.lego.editor_export_panel import EditorExportPanelMixin

    media = tmp_path / "src.mp4"
    media.write_bytes(b"x")
    clip = {
        "type": "video", "path": str(media), "track": 0,
        "start_time": 0.0, "volume": 1.0, "speed": 1.0,
    }
    tracks = [{"type": "video", "volume": 1.0, "muted": False, "solo": False}]
    host = _editor(tracks, [clip])
    host._master_volume = 1.0
    host._probe_video_duration = lambda path: 10.0

    assert EditorExportPanelMixin._has_timeline_edits(host) is False

    tracks[0]["muted"] = True
    assert EditorExportPanelMixin._has_timeline_edits(host) is True
    tracks[0]["muted"] = False

    clip["volume"] = 0.0
    assert EditorExportPanelMixin._has_timeline_edits(host) is True
    clip["volume"] = 1.0

    tracks[0]["volume"] = 0.5
    assert EditorExportPanelMixin._has_timeline_edits(host) is True
    tracks[0]["volume"] = 1.0

    host._master_volume = 0.5
    assert EditorExportPanelMixin._has_timeline_edits(host) is True
    host._master_volume = 1.0

    assert EditorExportPanelMixin._has_timeline_edits(host) is False


@pytest.mark.parametrize("speed, expected_parts", [
    (1.5, [1.5]),
    (3.0, [2.0, 1.5]),
    (0.25, [0.5, 0.5]),
    (8.0, [2.0, 2.0, 2.0]),
])
def test_timeline_atempo_chain_covers_speed_outside_single_stage_range(speed, expected_parts):
    from app.modules.lego.video_processor import timeline_atempo

    parts = [float(x) for x in re.findall(r"atempo=([0-9.]+)", timeline_atempo(speed))]
    assert parts == pytest.approx(expected_parts)
    assert all(0.5 <= part <= 2.0 for part in parts)
    assert math.prod(parts) == pytest.approx(speed)


def test_timeline_atempo_rejects_invalid_speed():
    from app.modules.lego.video_processor import timeline_atempo

    for bad in (0, 0.001, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            timeline_atempo(bad)


def test_export_audio_collector_skips_muted_and_soloed_out_tracks(tmp_path):
    from app.modules.lego.editor_export import collect_export_audio_clips

    media = tmp_path / "bgm.wav"
    media.write_bytes(b"RIFF")
    clips = [
        {"id": "a", "type": "audio", "track": 1, "path": str(media), "volume": 0.8},
        {"id": "b", "type": "audio", "track": 2, "path": str(media), "volume": 0.8},
    ]

    tracks = _tracks()
    tracks[2]["muted"] = False
    tracks[1]["muted"] = True
    assert [c["id"] for c in collect_export_audio_clips(_editor(tracks, clips))] == ["b"]

    tracks = _tracks()
    tracks[1]["solo"] = True
    tracks[2]["muted"] = False
    collected = collect_export_audio_clips(_editor(tracks, clips))
    assert [c["id"] for c in collected] == ["a"]
    assert collected[0]["volume"] == pytest.approx(0.4)


@pytest.mark.parametrize("speed, expected_parts", [
    (3.0, [2.0, 1.5]),
    (0.25, [0.5, 0.5]),
])
def test_build_edited_video_sends_chained_atempo_and_zero_track_gain(
    tmp_path, monkeypatch, speed, expected_parts
):
    from app.core import editor_scheduler as scheduler_module
    from app.modules.lego import editor_export, video_processor

    src = tmp_path / "src.mp4"
    src.write_bytes(b"x")
    output = tmp_path / "out.mp4"
    clip = {
        "id": "c1", "type": "video", "path": str(src), "track": 0,
        "start_time": 0.0, "in_point": 0.0, "out_point": 4.0,
        "speed": speed, "volume": 1.0,
    }
    tracks = [{"type": "video", "volume": 1.0, "muted": True, "solo": False}]
    host = _editor(tracks, [clip])
    host._probe_video_duration = lambda path: 4.0

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"x")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    def fake_trim(src_path, out_path, start, end, ffmpeg_path):
        Path(out_path).write_bytes(b"x")
        return True

    monkeypatch.setattr(
        scheduler_module.editor_scheduler, "get_video_processor",
        lambda: SimpleNamespace(ffmpeg_path="ffmpeg"),
    )
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setattr(editor_export.subprocess, "run", fake_run)
    monkeypatch.setattr(video_processor, "trim_video", fake_trim)
    monkeypatch.setattr(video_processor, "map_filter_to_vf", lambda *a, **k: "")
    monkeypatch.setattr(video_processor, "collect_clip_keyframes", lambda *a, **k: [])
    monkeypatch.setattr(
        video_processor, "bake_clip_transform",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("静音轨道不应进入变换烘焙")),
    )

    assert editor_export.build_edited_video(host, str(output)) is True

    speed_cmd = next(cmd for cmd in calls if "-filter:v" in cmd)
    # 允许后续追加帧率/后端过滤（如 ,fps=source_fps）；只钉死变速比例本身。
    assert speed_cmd[speed_cmd.index("-filter:v") + 1].startswith(f"setpts={1.0 / speed}*PTS")
    audio_filter = speed_cmd[speed_cmd.index("-filter:a") + 1]
    parts = [float(x) for x in re.findall(r"atempo=([0-9.]+)", audio_filter)]
    assert parts == pytest.approx(expected_parts)

    audio_filters = []
    for cmd in calls:
        for flag in ("-af", "-filter:a"):
            if flag in cmd:
                audio_filters.append(cmd[cmd.index(flag) + 1])
    assert any("volume=0" in item for item in audio_filters)
    assert output.exists()
