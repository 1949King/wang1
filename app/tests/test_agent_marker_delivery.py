"""真实事件发送端 → Qt 时间线标记层：线程交接、快照与销毁退订。"""
import os
import threading
import unittest
from types import SimpleNamespace


class AgentMarkerDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication(['marker-test'])

    def test_editor_worker_delivery_and_teardown(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from app.modules.lego.core import EventBus, EventType
        from app.modules.lego.editor_module import EditorModule
        from app.modules.lego.timeline_subwidgets import TimelineMarkerLayer

        bus = EventBus.get_instance()
        topic = EventType.AGENT_MARKERS_UPDATED
        before = list(bus._listeners[topic])
        layer = TimelineMarkerLayer()
        sender = SimpleNamespace()
        try:
            EditorModule._emit_agent_marker(sender, {'id': 'first', 'time': 1, 'status': 'success'})
            self.assertEqual(layer._agent_feedback_markers, sender._agent_markers)
            callbacks = [cb for cb in bus._listeners[topic] if cb not in before]
            self.assertEqual(len(callbacks), 1)
            marker = {'id': 'second', 'time': 2, 'status': 'failed'}
            worker = threading.Thread(target=EditorModule._emit_agent_marker, args=(sender, marker))
            worker.start()
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(len(layer._agent_feedback_markers), 1)
            marker['time'] = 99
            self.app.processEvents()
            self.assertEqual([m['time'] for m in layer._agent_feedback_markers], [1, 2])
            event = bus.emit(topic, {'markers': []})
            self.assertEqual(layer._agent_feedback_markers, [])
        finally:
            layer.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertEqual(bus._listeners[topic], before)
        callbacks[0](event)  # 退订前复制出的在途回调不能触碰已销毁的 QWidget
