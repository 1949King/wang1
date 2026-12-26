# -*- coding: utf-8 -*-
"""导出前检查回归（2026-12-13）。

背景：视频片段素材缺失时，导出流程会静默丢弃该片段，成片少镜头且无任何提示。
验收：缺素材必须进入 blocking；音频/字幕缺失只提醒；空时间线阻断。
"""
from app.core.export_preflight import run_preflight


def test_missing_video_media_blocks(tmp_path):
    ok = tmp_path / "a.mp4"
    ok.write_bytes(b"x")
    clips = [
        {"type": "video", "path": str(ok), "name": "正常"},
        {"type": "video", "path": str(tmp_path / "gone.mp4"), "name": "丢了的镜头"},
    ]
    result = run_preflight(clips)
    assert len(result["blocking"]) == 1
    assert "丢了的镜头" in result["blocking"][0]
    assert "不存在" in result["blocking"][0]


def test_video_without_path_blocks():
    result = run_preflight([{"type": "video", "path": ""}])
    assert result["blocking"] and "没有素材路径" in result["blocking"][0]


def test_missing_audio_only_warns(tmp_path):
    clips = [
        {"type": "video", "path": str(tmp_path / "ok.mp4"), "name": "画面"},
        {"type": "audio", "path": str(tmp_path / "bgm.mp3"), "name": "背景音乐"},
    ]
    (tmp_path / "ok.mp4").write_bytes(b"x")
    result = run_preflight(clips)
    assert result["blocking"] == []
    assert len(result["warnings"]) == 1
    assert "背景音乐" in result["warnings"][0]


def test_empty_timeline_blocks():
    result = run_preflight([])
    assert result["blocking"] and "没有视频片段" in result["blocking"][0]


def test_all_good_is_silent(tmp_path):
    f = tmp_path / "ok.mp4"
    f.write_bytes(b"x")
    result = run_preflight([{"type": "video", "path": str(f)}])
    assert result == {"blocking": [], "warnings": []}


def test_custom_exists_hook_is_respected():
    # 允许注入探测函数，避免测试依赖真实磁盘
    result = run_preflight(
        [{"type": "video", "path": "D:/fake/clip.mp4", "name": "网络盘"}],
        exists=lambda _p: True,
    )
    assert result["blocking"] == []
