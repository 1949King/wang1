"""视频成片不得丢掉主轨片段或在构建失败后改用原片。"""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.modules.lego import editor_export, video_processor
from app.modules.lego.editor_export_panel import EditorExportPanelMixin


class _Host(EditorExportPanelMixin):
    _kernel_mode = "pro"

    def __init__(self, clips):
        self._timeline_store = SimpleNamespace(snapshot=lambda: list(clips))

    def _track_volume_for_clip(self, clip):
        return 1.0

    def _probe_video_duration(self, path):
        return 1.0

    def _refresh_export_project_info(self):
        return None

    def _notify_edit(self, message):
        return None


def _clip(path, name, start=0, track=0):
    return dict(path=str(path), type="video", name=name, in_point=0,
                out_point=1, start_time=start, track=track)


@pytest.fixture
def pipeline(monkeypatch):
    scheduler = SimpleNamespace(
        get_video_processor=lambda: SimpleNamespace(ffmpeg_path="ffmpeg"), export_video=Mock(),
    )
    monkeypatch.setitem(sys.modules, "app.core.editor_scheduler", SimpleNamespace(editor_scheduler=scheduler))
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setattr(video_processor, "map_filter_to_vf", lambda *a, **k: "")
    merge = Mock(side_effect=AssertionError("主轨有缺片时不能拼接"))
    monkeypatch.setattr(video_processor, "merge_with_transitions", merge)
    monkeypatch.setattr(video_processor, "merge_videos", merge)
    return scheduler, merge


def test_middle_trim_failure_does_not_export_partial_result(tmp_path, monkeypatch, pipeline):
    clips = []
    for index, name in enumerate(("第一段", "中间段", "第三段")):
        src = tmp_path / f"src{index}.mp4"
        src.write_bytes(b"source")
        clips.append(_clip(src, name, index))
    temp_paths = []

    def trim(src, dst, *_args):
        temp_paths.append(Path(dst))
        Path(dst).write_bytes(b"partial")
        return src != clips[1]["path"]

    monkeypatch.setattr(video_processor, "trim_video", trim)
    out = tmp_path / "out.mp4"
    with pytest.raises(RuntimeError, match="中间段.*裁剪失败"):
        editor_export.build_edited_video(_Host(clips), str(out))
    assert len(temp_paths) == 2 and not any(p.exists() for p in temp_paths)
    assert not out.exists()
    pipeline[1].assert_not_called()


def test_missing_main_original_does_not_promote_overlay(tmp_path, monkeypatch, pipeline):
    proxies = tmp_path / "proxies"
    proxies.mkdir()
    proxy, overlay = proxies / "base.mp4", tmp_path / "overlay.mp4"
    proxy.write_bytes(b"proxy")
    overlay.write_bytes(b"overlay")
    base = _clip(proxy, "主轨")
    base["original_path"] = str(tmp_path / "missing.mp4")
    trim = Mock()
    monkeypatch.setattr(video_processor, "trim_video", trim)
    with pytest.raises(RuntimeError, match="主轨.*原片"):
        editor_export.build_edited_video(_Host([base, _clip(overlay, "上层", track=1)]), str(tmp_path / "out.mp4"))
    trim.assert_not_called()
    pipeline[1].assert_not_called()


def test_resolved_proxy_path_does_not_change_live_clip(tmp_path, monkeypatch, pipeline):
    original = tmp_path / "original.mp4"
    original.write_bytes(b"original")
    proxy = tmp_path / "proxies" / "deleted.mp4"
    clip = _clip(proxy, "代理片")
    clip["original_path"] = str(original)

    def trim(src, dst, *_args):
        assert src == str(original)
        Path(dst).write_bytes(b"trimmed")
        return True

    monkeypatch.setattr(video_processor, "trim_video", trim)
    out = tmp_path / "out.mp4"
    assert editor_export.build_edited_video(_Host([clip]), str(out))
    assert out.read_bytes() == b"trimmed"
    assert clip["path"] == str(proxy)


@pytest.mark.parametrize("build_outcome", [False, True, RuntimeError("中间段裁剪失败")])
def test_panel_never_falls_back_to_original_after_failed_build(tmp_path, monkeypatch, pipeline, build_outcome):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    src = tmp_path / "source.mp4"
    src.write_bytes(b"source")
    out = tmp_path / "out.mp4"
    clip = _clip(src, "有裁剪的片段")
    clip["in_point"] = 0.2
    host = _Host([clip])
    if isinstance(build_outcome, RuntimeError):
        host._build_edited_video = Mock(side_effect=build_outcome)
    else:
        host._build_edited_video = Mock(return_value=build_outcome)
    warn = Mock()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    monkeypatch.setattr(QMessageBox, "warning", warn)
    host._export_video()
    host._build_edited_video.assert_called_once()
    assert "时间线构建失败" in warn.call_args.args[2]
    pipeline[0].export_video.assert_not_called()
    assert not out.exists()


def test_panel_never_falls_back_when_finalize_returns_no_file(tmp_path, monkeypatch, pipeline):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    src = tmp_path / "source.mp4"
    src.write_bytes(b"source")
    out = tmp_path / "out.mp4"
    clip = dict(_clip(src, "有裁剪的片段"), in_point=0.2)
    host = _Host([clip])
    built_paths = []

    def build(path):
        built_paths.append(Path(path))
        Path(path).write_bytes(b"edited")
        return True

    host._build_edited_video = build
    host._finalize_multitrack_export = Mock(return_value=None)
    warn = Mock()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    monkeypatch.setattr(QMessageBox, "warning", warn)
    host._export_video()
    assert "未返回有效产物" in warn.call_args.args[2]
    assert built_paths and not built_paths[0].exists()
    pipeline[0].export_video.assert_not_called()
    assert not out.exists()


def test_panel_blocks_missing_video_only_for_rendered_export(tmp_path, monkeypatch, pipeline):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    host = _Host([_clip(tmp_path / "missing.mp4", "丢失的片段")])
    warn = Mock()
    monkeypatch.setattr(QMessageBox, "warning", warn)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "out.mp4"), ""))
    host._export_video()
    assert "丢失的片段" in warn.call_args.args[2]
    pipeline[0].export_video.assert_not_called()

    host._export_timeline_document = Mock()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "out.otio"), ""))
    host._export_video()
    host._export_timeline_document.assert_called_once()
