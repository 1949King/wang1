# -*- coding: utf-8 -*-
"""编辑器视频导入入口 Mixin（从 editor_module.py 拆出，控制单文件规模）。"""
from __future__ import annotations

import logging
import os
from PySide6.QtWidgets import QMessageBox

from .core import EventType

logger = logging.getLogger("AI短剧编辑器.editor_module")


class EditorImportMixin:

    def _import_video_file(self, file_path):
        """导入视频按钮与左侧导入栏拖放共用的实际导入链路。"""
        if not file_path:
            return False
        try:
            # ── 更新导入预览 ──
            self._update_import_preview(file_path)
            
            from app.core.local_asset_manager import local_asset_manager as _lam
            _asset = _lam.import_asset(file_path, category="videos")
            if _asset is None:
                raise RuntimeError("素材导入失败")
            asset_info = _asset.to_dict()
            logger.info(f"导入素材成功: {asset_info['name']}")
            try:
                # 显式导入即按本次素材真实画幅重设工程（即使已有旧片段）。
                self._adapt_sequence_format_to_video(asset_info["path"], force=True)
            except Exception as e:
                logger.debug("导入时自动匹配工程画幅失败: %s", e)
            # _load_video → 加片 → 已 open + 刷首帧；勿再 force/open（会清空缓存+帧数探针）
            self._load_video(asset_info["path"])
            self._video_source = asset_info["path"]
            self._playhead_position = 0.0
            # 后台静默生成代理（预览用；导出仍用原片）
            try:
                w = int(asset_info.get("width") or 0)
                h = int(asset_info.get("height") or 0)
                self._kick_proxy_for_path(asset_info["path"], width=w, height=h)
            except Exception as e:
                logger.debug("导入后启动代理失败: %s", e)
            self._event_bus.emit(EventType.VIDEO_LOADED, {"path": asset_info["path"], "asset_id": asset_info["id"]})
            return True
        except Exception as e:
            QMessageBox.warning(self, "导入失败", f"导入视频失败: {str(e)}")
            logger.error(f'导入视频失败: {e}')
            return False

    def _on_import_files_dropped(self, file_paths):
        """左侧导入栏桌面拖放：逐个文件走与导入按钮相同的入库/加载链路。"""
        for file_path in file_paths or []:
            if self._import_video_file(file_path):
                logger.info(f'✅ 导入栏拖放导入成功: {os.path.basename(file_path)}')
