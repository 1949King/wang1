# -*- coding: utf-8 -*-
"""从 ffprobe 视频流读取显示旋转元数据的小助手。"""
from __future__ import annotations


def video_stream_rotation(video_stream) -> float:
    """返回 ffprobe stream 的旋转角度（side_data 优先，兼容 tags.rotate）。"""
    rotation = 0.0
    try:
        for side in video_stream.get("side_data_list") or []:
            if isinstance(side, dict) and side.get("rotation") is not None:
                rotation = float(side.get("rotation"))
                break
        if not rotation:
            tags = video_stream.get("tags") or {}
            for key in ("rotate", "rotation"):
                if tags.get(key) is not None:
                    rotation = float(tags.get(key))
                    break
    except (TypeError, ValueError):
        rotation = 0.0
    return rotation
