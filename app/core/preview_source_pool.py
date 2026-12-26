# -*- coding: utf-8 -*-
"""多轨预览的辅助解码器池。

主 PreviewManager 只保留一个活动 capture；两条不同素材同时可见时，旧路径
每层都调用 open_video，导致每帧反复释放/打开解码器。本模块为「非活动源」
保留少量随用随换的解码器（有界 LRU），使每帧只解码、不重新打开。

边界：不复用主源的预读/特效线程，不改变主源 get_frame_at 的冻结行为；
池满时释放最久未用的源。所有缓存只在 UI 预览线程使用，且每源有独立锁。
"""
from __future__ import annotations

import logging
import os
import threading
from collections import OrderedDict
from typing import Any, Optional

import cv2
import numpy as np

from app.core.frame_cache import FrameCache

logger = logging.getLogger(__name__)


def _target_size(width: int, height: int, quality: str) -> tuple[int, int]:
    """与 PreviewManager._get_target_size 同档位规则（按该源自身宽高）。"""
    vw = max(1, int(width or 640))
    vh = max(1, int(height or 360))
    q = str(quality or "high").lower()
    long_edge = {"low": 640, "medium": 960}.get(q)
    if not long_edge or max(vw, vh) <= long_edge:
        return vw, vh
    scale = long_edge / float(max(vw, vh))
    tw = max(2, int(round(vw * scale)))
    th = max(2, int(round(vh * scale)))
    return max(2, tw - tw % 2), max(2, th - th % 2)


def _effects_signature(effects: Optional[dict]) -> str:
    if not effects:
        return ""
    try:
        return str(sorted((k, str(effects.get(k))) for k in effects.keys()))
    except Exception:
        return str(id(effects))


class AuxVideoSource:
    """单条辅助源的顺序解码器 + 小型 raw/render LRU。"""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
        if not self._cap.isOpened():
            self._cap.release()
            raise OSError(f"辅助预览源无法打开: {path}")
        self.fps = float(self._cap.get(cv2.CAP_PROP_FPS) or 0.0) or 30.0
        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1) or 1
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1) or 1
        self.frame_count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self._next_idx = -1
        self._raw = FrameCache(12)
        self._rendered = FrameCache(8)

    def close(self) -> None:
        with self._lock:
            try:
                if self._cap is not None:
                    self._cap.release()
            except Exception:
                logger.debug("辅助预览源释放失败: %s", self.path, exc_info=True)
            finally:
                self._cap = None
                self._raw.clear()
                self._rendered.clear()

    def clear_rendered(self) -> None:
        with self._lock:
            self._rendered.clear()

    def _read_frame(self, idx: int) -> Optional[np.ndarray]:
        cap = self._cap
        if cap is None:
            return None
        ok = False
        frame = None
        gap = idx - self._next_idx
        if self._next_idx >= 0 and gap == 0:
            # 游标正好在目标帧：直接顺序读，省掉每帧 seek。
            ok, frame = cap.read()
        elif self._next_idx >= 0 and 0 < gap <= 48:
            # 顺序快进：grab 丢弃中间帧，避免每次 seek。
            for _ in range(gap):
                if not cap.grab():
                    break
            ok, frame = cap.read()
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok:
                # 与主源一致：某些 H.264 文件 seek 后需先 grab 一帧预热。
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                cap.grab()
                ok, frame = cap.read()
        if not ok or frame is None:
            # 读帧或顺序快进失败后复位游标，避免下次同帧/邻帧继续顺读不 seek。
            self._next_idx = -1
            return None
        self._next_idx = idx + 1
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def frame_at(self, time_sec: float, manager: Any, effects: Optional[dict] = None) -> Any:
        with self._lock:
            idx = int(round(float(time_sec or 0.0) * self.fps))
            idx = max(0, idx)
            if self.frame_count > 0:
                idx = min(idx, self.frame_count - 1)
            sig = _effects_signature(effects)
            key = (idx, sig)
            hit = self._rendered.get(key)
            if hit is not None:
                return hit
            raw = self._raw.get(idx)
            if raw is None:
                raw = self._read_frame(idx)
                if raw is None:
                    return None
                self._raw[idx] = raw
            frame = raw.copy()
            tw, th = _target_size(self.width, self.height, getattr(manager, "preview_quality", "high"))
            if frame.shape[1] != tw or frame.shape[0] != th:
                frame = cv2.resize(frame, (tw, th), interpolation=cv2.INTER_AREA)
            if effects:
                frame = manager._apply_effects_sync(frame, effects)
            image = manager._ndarray_to_qimage(frame)
            if image is not None:
                self._rendered[key] = image
            return image


class PreviewSourcePool:
    """有界辅助解码器池（默认最多 3 个非活动源）。"""

    def __init__(self, max_sources: int = 3):
        self.max_sources = max(1, int(max_sources or 3))
        self._sources: "OrderedDict[str, AuxVideoSource]" = OrderedDict()
        self._lock = threading.RLock()
        self.open_count = 0
        self.evicted_count = 0

    @staticmethod
    def _key(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def get_frame(self, path: str, time_sec: float, manager: Any,
                  effects: Optional[dict] = None) -> Any:
        if not path:
            return None
        key = self._key(path)
        with self._lock:
            source = self._sources.get(key)
            if source is None:
                while len(self._sources) >= self.max_sources:
                    _, old = self._sources.popitem(last=False)
                    old.close()
                    self.evicted_count += 1
                try:
                    source = AuxVideoSource(path)
                except Exception as e:
                    logger.debug("辅助预览源打开失败: %s (%s)", path, e)
                    return None
                self._sources[key] = source
                self.open_count += 1
            else:
                self._sources.move_to_end(key)
        try:
            return source.frame_at(time_sec, manager, effects)
        except Exception as e:
            logger.debug("辅助预览源解码失败: %s (%s)", path, e)
            return None

    def clear_rendered(self) -> None:
        with self._lock:
            sources = list(self._sources.values())
        for source in sources:
            source.clear_rendered()

    def release(self, path: str) -> bool:
        """释放并移除指定路径的辅助源（例如该源切换为主解码器时避免双句柄）。"""
        if not path:
            return False
        key = self._key(path)
        with self._lock:
            source = self._sources.pop(key, None)
        if source is None:
            return False
        source.close()
        return True

    def close_all(self) -> None:
        with self._lock:
            sources = list(self._sources.values())
            self._sources.clear()
        for source in sources:
            source.close()

    def size(self) -> int:
        with self._lock:
            return len(self._sources)
