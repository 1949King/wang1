# -*- coding: utf-8 -*-
"""拓展中心异步回调/退出清理 Mixin（从 extensions_module.py 拆出，控制单文件规模）。"""
from __future__ import annotations

import logging

from PySide6.QtWidgets import QMessageBox

logger = logging.getLogger("AI短剧编辑器.extensions")


class ExtensionsAsyncMixin:

    def _on_store_fetched(self) -> None:
        """商店异步拉取完成：主线程刷新商店页。"""
        try:
            if self._store is not None:
                self._refresh_store()
        except Exception as e:
            logger.debug("刷新商店页面失败: %s", e)

    def _on_mcp_connect_finished(self, result: dict) -> None:
        """MCP 连接结果回主线程刷新控件与弹窗。"""
        config = result.get("config") or {}
        if result.get("success"):
            tools = result.get("tools") or []
            mcp_info = {
                "name": config.get("name", "Unknown"),
                "state": "已连接",
                "tools": tools,
                "config": config,
            }
            self._connected_mcps.append(mcp_info)
            self._update_connected_mcp_list()
            self._show_mcp_tools(mcp_info)
            self._set_status(f"已连接: {config.get('name', 'MCP')} ({len(tools)} 个工具)")
            return
        error = result.get("error") or "未知错误"
        self._set_status(f"连接失败: {error}")
        if not result.get("auto"):
            QMessageBox.warning(self, "连接失败", f"无法连接到「{config.get('name', 'MCP')}」:\n{error}")

    def cleanup(self):
        """主窗口退出清理入口（释放 MCP 子进程）。"""
        self._unload()

    def _unload(self):
        """模块卸载时清理：断开所有 MCP 连接。"""
        if self._mcp_client:
            self._mcp_client.disconnect()
        self._connected_mcps.clear()
