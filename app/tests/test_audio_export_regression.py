"""导出回归：单片段快路径、零增益、变速音画时长和独立混音。"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.modules.lego import editor_export, video_processor
from app.modules.lego.editor_export_panel import EditorExportPanelMixin
from app.modules.lego.timeline_track_state import effective_track_volume


class Host(EditorExportPanelMixin):
    _kernel_mode = "pro"

    def __init__(self, clips, tracks, master=1.0):
        self._timeline_store = SimpleNamespace(snapshot=lambda: list(clips))
        self._timeline_widget = SimpleNamespace(_tracks=tracks)
        self._master_volume = master

    def _track_volume_for_clip(self, clip):
        return effective_track_volume(self._timeline_widget._tracks, clip)

    def _probe_video_duration(self, path):
        return 3.0

    def _is_linked_video_audio_clip(self, clip):
        return False

    def _refresh_export_project_info(self):
        return None

    def _notify_edit(self, message):
        return None


class AudioExportTests(unittest.TestCase):
    def test_detect_audio_edits(self):
        clip = {"path": "source.mp4", "track": 0, "out_point": 3.0}
        self.assertFalse(Host([clip], [{}])._has_timeline_edits())
        for track in ({"muted": True}, {"volume": 0}, {"volume": 0.3}):
            self.assertTrue(Host([clip], [track])._has_timeline_edits())
        self.assertTrue(Host([clip], [{}, {"solo": True}])._has_timeline_edits())
        self.assertTrue(Host([clip], [{}], master=0)._has_timeline_edits())
        self.assertTrue(Host([dict(clip, volume=0)], [{}])._has_timeline_edits())

    def test_failed_build_never_exports_original_audio(self):
        host = Host([{"path": __file__, "track": 0}], [{"muted": True}])
        with (
            patch("app.core.export_preflight.run_preflight", return_value={"blocking": [], "warnings": []}),
            patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=("unused.mp4", "")),
            patch("PySide6.QtWidgets.QMessageBox.warning") as warn,
            patch.object(host, "_build_edited_video", return_value=False),
        ):
            host._export_video()
            self.assertIn("时间线构建失败", warn.call_args.args[2])

    def test_tempo(self):
        for speed in (0.125, 0.25, 1, 3, 8):
            factors = [float(f.split("=")[1]) for f in video_processor.timeline_atempo(speed).split(",")]
            self.assertTrue(all(0.5 <= f <= 2 for f in factors))
            self.assertAlmostEqual(math.prod(factors), speed)
        with self.assertRaises(ValueError):
            video_processor.timeline_atempo(float("inf"))


def media(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=30).stdout


def peak(path, start=0.1):
    samples = array("h", media("ffmpeg", "-v", "error", "-ss", str(start), "-i", path,
                             "-t", "0.2", "-ac", "1", "-f", "s16le", "-"))
    return max(map(abs, samples))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 FFmpeg/ffprobe")
class AudioMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.src = str(cls.root / "source.mp4")
        media("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=96x64:r=30:d=3",
              "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-c:a", "aac", cls.src)

    def export(self, track=None, master=1.0, extra=None, **changes):
        clip = dict(path=self.src, track=0, in_point=0.5, out_point=2.0, **changes)
        host = Host([clip], [track or {}], master)
        if extra:
            host._timeline_widget._tracks.append(extra)
        scheduler = SimpleNamespace(get_video_processor=lambda: SimpleNamespace(ffmpeg_path="ffmpeg"))
        out = str(self.root / "edited.mp4")
        # 只隔离原生调度器，裁剪、变速、音量滤镜、封装均执行真实 FFmpeg。
        with patch.dict(sys.modules, {"app.core.editor_scheduler": SimpleNamespace(editor_scheduler=scheduler)}):
            self.assertTrue(editor_export.build_edited_video(host, out))
        return editor_export.finalize_multitrack_export(host, out)

    def test_timing(self):
        for speed in (0.25, 3.0):
            path = self.export(speed=speed)
            streams = json.loads(media("ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
                                        "-of", "json", path))["streams"]
            durations = {s["codec_type"]: float(s["duration"]) for s in streams}
            for kind in ("audio", "video"):
                self.assertAlmostEqual(durations[kind], 1.5 / speed, delta=0.04, msg=str(durations))

    def test_mute(self):
        self.assertGreater(peak(self.src), 1000)
        self.assertEqual(peak(self.export(volume=0)), 0)
        self.assertEqual(peak(self.export(master=0)), 0)
        self.assertEqual(peak(self.export(extra={"solo": True})), 0)
        self.assertEqual(peak(self.export(track={"muted": True}, keyframes=[{"prop": "volume", "value": 1}])), 0)

    def test_independent_audio(self):
        silent = self.export(volume=0)
        output = str(self.root / "mixed.mp4")
        audio = {"path": self.src, "type": "audio", "track": 1, "out_point": 1.5, "speed": 3.0}
        for state in ({"muted": True}, {"volume": 0}):
            self.assertEqual(editor_export.collect_export_audio_clips(Host([audio], [{}, state])), [])
        self.assertTrue(video_processor.mix_timeline_audio(silent, [audio], output))
        self.assertGreater(peak(output), 1000)
        self.assertEqual(peak(output, 0.8), 0)
        self.assertTrue(video_processor.mix_timeline_audio(silent, [dict(audio, volume=0)], output))
        self.assertEqual(peak(output), 0)
        self.assertTrue(video_processor.mix_timeline_audio(self.src, [audio], output, master_volume=0))
        self.assertEqual(peak(output), 0)
