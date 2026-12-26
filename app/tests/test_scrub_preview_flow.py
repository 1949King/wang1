"""拖动预览调度与 PySide6 行对齐回归。"""

from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
import ast


def _method(file, owner, name):
    src = Path(__file__).resolve().parents[1] / "modules" / "lego" / file
    cls = next(n for n in ast.parse(src.read_text(encoding="utf-8")).body
               if isinstance(n, ast.ClassDef) and n.name == owner)
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
    scope = {"_quantize_time": lambda t, _step: t}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(src), "exec"), scope)
    return scope[name]


class ScrubPreviewTest(TestCase):
    def test_continuous_input_does_not_restart_pending_timer(self):
        from unittest.mock import Mock

        timer = Mock()
        timer.isActive.side_effect = [False, True, True]
        editor = SimpleNamespace(_scrub_preview_timer=timer, _update_time_display=lambda: None,
                                 _begin_preview_scrub=lambda: None)
        move = _method("editor_module.py", "EditorModule", "_on_timeline_playhead_moved")
        for t in (1.0, 1.1, 1.2):
            move(editor, t)
        timer.start.assert_called_once_with()
        self.assertEqual(editor._scrub_preview_pending, 1.2)

    def test_presentation_does_not_have_to_emit_seek(self):
        from unittest.mock import Mock

        widget = Mock()
        widget._is_playing = False
        display = _method("timeline_widget.py", "TimelineWidget", "set_playhead_position")
        display(widget, 1.2, emit_moved=False)
        widget.playhead_moved.emit.assert_not_called()
        widget._time_ruler.set_playhead.assert_called_once_with(1.2)
        display(widget, 2.0)
        widget.playhead_moved.emit.assert_called_once_with(2.0)

    def test_qimage_bgr_conversion_handles_padded_rows(self):
        from PySide6.QtGui import QColor, QImage

        image = QImage(641, 7, QImage.Format.Format_RGB888)
        image.fill(QColor(10, 20, 30))
        self.assertGreater(image.bytesPerLine(), 641 * 3)
        convert = _method("editor_module.py", "EditorModule", "_qimage_or_ndarray_to_bgr")
        bgr = convert(None, image)
        self.assertEqual(bgr.shape, (7, 641, 3))
        self.assertTrue((bgr == [30, 20, 10]).all())
