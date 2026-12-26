# -*- coding: utf-8 -*-
"""导出前检查（2026-12-13）。

为什么需要：主导出流程原先只做 ``source_clip_path`` 是否为空一项检查，
素材文件缺失的视频片段会在列表推导里被**静默过滤**——导出照常成功，
只是成片里少了镜头，用户往往导出完才发现。

本模块只做**可核验**的检查，不猜、不做重型分析：
    * 视频片段缺路径 / 文件不存在 ⇒ 阻断级（会被丢弃）
    * 音频、字幕片段文件不存在 ⇒ 提醒级（会被跳过）
    * 时间线没有任何视频片段 ⇒ 阻断级

纯函数、无 Qt 依赖，便于单测。
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, List

#: 非视频类片段（缺失只提醒，不阻断）
_NON_VIDEO_TYPES = ("audio", "subtitle")


def _clip_kind(clip: Dict[str, Any]) -> str:
    return str(clip.get("type", "") or "").strip().lower()


def _clip_label(clip: Dict[str, Any], path: str) -> str:
    for key in ("name", "title", "label"):
        value = str(clip.get(key) or "").strip()
        if value:
            return value
    return os.path.basename(path) if path else "未命名片段"


def run_preflight(
    clips: Any,
    exists: Callable[[str], bool] = os.path.exists,
) -> Dict[str, List[str]]:
    """检查时间线片段能否安全导出。

    返回 ``{"blocking": [...], "warnings": [...]}``，两个列表都是**中文可执行文案**；
    没有问题时两个列表都为空。
    """
    blocking: List[str] = []
    warnings: List[str] = []
    video_total = 0

    for clip in clips or []:
        if not isinstance(clip, dict):
            continue
        path = str(clip.get("path") or "").strip()
        label = _clip_label(clip, path)
        if _clip_kind(clip) in _NON_VIDEO_TYPES:
            if path and not exists(path):
                warnings.append(f"「{label}」的文件不存在，导出时会被跳过：{path}")
            continue
        video_total += 1
        if not path:
            blocking.append(f"视频片段「{label}」没有素材路径，导出时会被丢弃")
        elif not exists(path):
            blocking.append(f"视频片段「{label}」的素材文件不存在：{path}")

    if video_total == 0:
        blocking.append("时间线上没有视频片段，无法导出成片")

    return {"blocking": blocking, "warnings": warnings}
