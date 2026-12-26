# -*- coding: utf-8 -*-
"""画布 HTTP 下发 AI 配置的脱敏助手。"""
from __future__ import annotations

from typing import Any, Dict, List


def redact_ai_config_patch(patch: Dict[str, Any]) -> Dict[str, Any]:
    """HTTP 下发前的脱敏副本：渠道 `apiKey` 换成布尔 `hasKey`。"""
    out: Dict[str, Any] = dict(patch or {})
    channels: List[Dict[str, Any]] = []
    for ch in (patch or {}).get("channels") or []:
        if not isinstance(ch, dict):
            continue
        item = dict(ch)
        key = str(item.pop("apiKey", "") or "")
        item["hasKey"] = bool(key.strip())
        channels.append(item)
    out["channels"] = channels
    return out
