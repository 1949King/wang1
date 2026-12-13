# -*- coding: utf-8 -*-
"""GPU 独占闸（2026-12-13）。

## 为什么需要它

审计（§40.44 X4）实测：`canvas_gen_jobs` 是固定线程池（默认 3 并发）且**不区分资源**，
而本地视频生成在 HTTP 处理线程里**同步阻塞**（`canvas_routes_local_video.py`），
`local_video_infer` 内部也没有任何推理锁 ⇒ 两个前端请求同时进来就并行占两张显存，
谁先 OOM 谁失败，用户看到的是「随机失败」。

## 设计取舍（为什么默认关闭）

- 这是**进程级单飞锁**（同一时刻只允许一个 GPU 重任务），不做事先显存预估 —— 预估需要读卡，
  读不到就只能猜，而「猜」正是本项目明令禁止的（假指标）。
- 默认 **不启用**（`SG_GPU_EXCLUSIVE=1` 才开）：未经真机验证就默认串行化，
  可能把原本能并行的图片生成也堵住。开启方式写进文档，由用户按机器实测决定。
- 拿不到锁时**诚实失败**（抛 GpuBusyError 或返回 False），不静默排队到天荒地老。
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("AI短剧编辑器.gpu_gate")

#: 默认等锁上限（秒）。0 = 不等，立刻失败。
DEFAULT_TIMEOUT = 300.0


def enabled() -> bool:
    """是否启用独占（`SG_GPU_EXCLUSIVE=1`）；读环境变量，运行期可改，便于真机对比。"""
    return str(os.environ.get("SG_GPU_EXCLUSIVE", "0")).strip() == "1"


class GpuBusyError(RuntimeError):
    """等锁超时：GPU 正被别的任务占用。"""


class _Gate:
    """进程内单飞锁 + 当前持有者信息（仅用于状态展示与排查）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()  # 保护 _owner/_since/_waiters 的元数据
        self._sem = threading.BoundedSemaphore(1)
        self._owner: Optional[str] = None
        self._since: float = 0.0
        self._waiters: int = 0
        self._acquired_count: int = 0
        self._timeout_count: int = 0

    def acquire(self, owner: str = "", timeout: Optional[float] = None) -> bool:
        wait = DEFAULT_TIMEOUT if timeout is None else float(timeout)
        with self._lock:
            self._waiters += 1
        try:
            ok = self._sem.acquire(timeout=max(0.0, wait)) if wait > 0 else self._sem.acquire(blocking=False)
        finally:
            with self._lock:
                self._waiters -= 1
        if not ok:
            with self._lock:
                self._timeout_count += 1
            logger.warning("[gpu] 等锁超时（%.0fs），当前持有者=%s", wait, self._owner or "?")
            return False
        with self._lock:
            self._owner = str(owner or "unknown")
            self._since = time.time()
            self._acquired_count += 1
        return True

    def release(self) -> None:
        with self._lock:
            self._owner = None
            self._since = 0.0
        try:
            self._sem.release()
        except ValueError:  # stability-gate: allow-swallow（重复释放只记日志，不能影响调用方）
            logger.debug("[gpu] 重复释放被忽略", exc_info=True)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            held = self._since > 0
            return {
                "enabled": enabled(),
                "held": held,
                "owner": self._owner or "",
                "held_seconds": round(time.time() - self._since, 1) if held else 0.0,
                "waiters": self._waiters,
                "acquired": self._acquired_count,
                "timeouts": self._timeout_count,
            }


GATE = _Gate()


def acquire(owner: str = "", timeout: Optional[float] = None) -> bool:
    """拿 GPU 独占权。未启用时恒 True（零副作用）。"""
    if not enabled():
        return True
    return GATE.acquire(owner=owner, timeout=timeout)


def release() -> None:
    """释放；未启用时什么都不做（与 acquire 对称）。"""
    if not enabled():
        return
    GATE.release()


def snapshot() -> Dict[str, Any]:
    """状态快照（排查/UI 用）；未启用时 held 恒 False。"""
    return GATE.snapshot()


@contextlib.contextmanager
def exclusive(owner: str = "", timeout: Optional[float] = None) -> Iterator[None]:
    """with 用法：拿不到锁抛 GpuBusyError（诚实失败，不静默排长队）。"""
    if not acquire(owner=owner, timeout=timeout):
        raise GpuBusyError(f"GPU 正被占用，{timeout if timeout is not None else DEFAULT_TIMEOUT:.0f}s 内未拿到独占权（owner={owner}）")
    try:
        yield
    finally:
        release()