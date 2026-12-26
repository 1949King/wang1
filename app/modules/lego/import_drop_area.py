# -*- coding: utf-8 -*-
"""左侧导入栏的桌面文件拖放接收器。

导入栏此前只有「或拖拽文件到此处」文案，卡片未启用 Qt 拖放，桌面拖入不会触发
任何事件；时间线的拖放链路也只负责加片，不会走导入按钮的素材入库/预览刷新。
本模块只负责识别并发射有效视频文件列表，导入逻辑由 EditorModule 复用。
"""
from __future__ import annotations

import os
from typing import List

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame


VIDEO_EXTENSIONS = (".mp4", ".avi", ".mov", ".mkv", ".webm")


def video_paths_from_mime(mime) -> List[str]:
    """从拖放 MIME 中提取真实存在、扩展名受支持的本地视频文件（去重保序）。"""
    if mime is None or not mime.hasUrls():
        return []
    paths: List[str] = []
    seen = set()
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        local_path = url.toLocalFile()
        if not local_path or not os.path.isfile(local_path):
            continue
        if os.path.splitext(local_path)[1].lower() not in VIDEO_EXTENSIONS:
            continue
        normalized = os.path.normpath(local_path)
        if normalized not in seen:
            seen.add(normalized)
            paths.append(normalized)
    return paths


class ImportDropCard(QFrame):
    """可接收桌面视频拖放的导入卡片。"""

    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drag_active = False

    def _set_drag_active(self, active: bool):
        if self._drag_active == active:
            return
        self._drag_active = active
        self.setProperty("dragActive", active)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

    @staticmethod
    def _valid_paths(event) -> List[str]:
        try:
            return video_paths_from_mime(event.mimeData())
        except Exception:
            return []

    def dragEnterEvent(self, event):
        if self._valid_paths(event):
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._valid_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drag_active(False)
        paths = self._valid_paths(event)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.files_dropped.emit(paths)
