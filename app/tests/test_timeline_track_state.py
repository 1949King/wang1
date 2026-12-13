# -*- coding: utf-8 -*-
"""轨道状态与序列化（2026-12-13）：锁必须真的拦住编辑，状态必须进工程。"""
import pytest

from app.modules.lego.timeline_track_state import (
    apply_tracks,
    clip_locked,
    is_track_locked,
    muted_track_indices,
    serialize_tracks,
    track_index_of,
    track_name,
    track_state,
)


def _tracks():
    return [
        {"id": 1, "name": "主视频", "type": "video", "locked": False, "muted": False, "solo": False, "volume": 1.0},
        {"id": 2, "name": "BGM", "type": "audio", "locked": True, "muted": False, "solo": False, "volume": 0.5},
        {"id": 3, "name": "", "type": "audio", "locked": False, "muted": True, "solo": False, "volume": 1.0},
    ]


@pytest.mark.parametrize("clip,expect", [
    ({"track": 1}, 1),
    ({"track": "2"}, 2),
    ({"track": "x"}, 0),
    ({}, 0),
    (None, 0),
])
def test_track_index_tolerates_dirty(clip, expect):
    assert track_index_of(clip) == expect


def test_clip_locked_reflects_track():
    tracks = _tracks()
    assert clip_locked(tracks, {"track": 1}) is True
    assert clip_locked(tracks, {"track": 0}) is False
    assert clip_locked(tracks, {"track": 99}) is False  # 越界不锁
    assert clip_locked(tracks, None) is False
    assert clip_locked([], {"track": 1}) is False


def test_is_track_locked_and_state():
    tracks = _tracks()
    assert is_track_locked(tracks, 1) is True
    assert is_track_locked(tracks, 0) is False
    assert track_state(tracks, 99) == {}


def test_track_name_falls_back_to_index():
    tracks = _tracks()
    assert track_name(tracks, {"track": 1}) == "BGM"
    assert track_name(tracks, {"track": 2}) == "轨道 3"  # 空名回落，且是 1-based
    assert track_name([], {"track": 0}) == "轨道 1"


def test_serialize_then_apply_roundtrip():
    tracks = _tracks()
    saved = serialize_tracks(tracks)
    assert len(saved) == 3
    assert set(saved[1]) == {"name", "muted", "solo", "locked", "volume"}
    assert saved[1]["locked"] is True

    fresh = [dict(t, locked=False, muted=False, solo=False, volume=1.0, name="新轨") for t in tracks]
    n = apply_tracks(fresh, saved)
    assert n == 3
    assert fresh[1]["locked"] is True
    assert fresh[1]["volume"] == 0.5
    assert fresh[2]["muted"] is True
    assert fresh[0]["name"] == "主视频"


def test_apply_never_creates_or_drops_tracks():
    tracks = _tracks()
    before = len(tracks)
    apply_tracks(tracks, [{"locked": True}] * 10)  # 多给的忽略
    assert len(tracks) == before
    apply_tracks(tracks, [])  # 空的什么也不做
    assert len(tracks) == before


def test_apply_skips_dirty_items():
    tracks = _tracks()
    n = apply_tracks(tracks, ["坏数据", None, {"volume": "abc", "locked": True}])
    assert n == 1  # 只有第 3 条有效（volume 坏值跳过，locked 生效）
    assert tracks[2]["locked"] is True
    assert tracks[2]["volume"] == 1.0


def test_apply_with_non_list_returns_zero():
    assert apply_tracks(_tracks(), None) == 0
    assert apply_tracks(_tracks(), "x") == 0


def test_muted_index_respects_solo():
    tracks = _tracks()
    assert muted_track_indices(tracks) == [2]  # 3 号静音
    solo = _tracks()
    solo[0]["solo"] = True
    assert muted_track_indices(solo) == [1, 2]  # 有 solo ⇒ 其余都算不该出声


def test_serialize_empty():
    assert serialize_tracks(None) == []
    assert serialize_tracks([]) == []