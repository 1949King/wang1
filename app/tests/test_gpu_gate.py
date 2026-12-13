# -*- coding: utf-8 -*-
"""GPU 独占闸（2026-12-13）：默认关闭、开启后单飞、拿不到就诚实失败。"""
import threading
import time

import pytest

import app.core.gpu_gate as G


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.delenv("SG_GPU_EXCLUSIVE", raising=False)
    yield


def test_disabled_by_default_is_passthrough():
    assert G.enabled() is False
    assert G.acquire("a") is True
    G.release()
    st = G.snapshot()
    assert st["enabled"] is False
    assert st["held"] is False


def test_enabled_single_flight(monkeypatch):
    monkeypatch.setenv("SG_GPU_EXCLUSIVE", "1")
    assert G.acquire("first", timeout=0) is True
    try:
        assert G.acquire("second", timeout=0) is False  # 立刻失败，不排队
        st = G.snapshot()
        assert st["held"] is True
        assert st["owner"] == "first"
        assert st["timeouts"] == 1
    finally:
        G.release()
    assert G.acquire("third", timeout=0) is True
    G.release()


def test_exclusive_context_raises_when_busy(monkeypatch):
    monkeypatch.setenv("SG_GPU_EXCLUSIVE", "1")
    assert G.acquire("hold", timeout=0) is True
    try:
        with pytest.raises(G.GpuBusyError):
            with G.exclusive("wait", timeout=0):
                pass  # pragma: no cover
    finally:
        G.release()


def test_exclusive_context_releases(monkeypatch):
    monkeypatch.setenv("SG_GPU_EXCLUSIVE", "1")
    with G.exclusive("job", timeout=0):
        assert G.snapshot()["held"] is True
    assert G.snapshot()["held"] is False


def test_release_when_not_enabled_is_noop():
    G.release()  # 不该抛
    assert G.snapshot()["held"] is False


def test_waiter_blocks_until_release(monkeypatch):
    monkeypatch.setenv("SG_GPU_EXCLUSIVE", "1")
    assert G.acquire("holder", timeout=0) is True
    got = []

    def _waiter():
        got.append(G.acquire("waiter", timeout=2.0))
        if got and got[-1]:
            G.release()

    th = threading.Thread(target=_waiter)
    th.start()
    time.sleep(0.2)
    assert got == []  # 还拿不到
    G.release()
    th.join(3)
    assert got == [True]

def test_wrapper_passthrough_when_disabled(monkeypatch):
    """未启用时 generate_video_local 原样直通（零行为变化）。"""
    from app.core import local_video_infer as L

    monkeypatch.delenv("SG_GPU_EXCLUSIVE", raising=False)
    called = {}

    def fake(**kw):
        called.update(kw)
        return {"ok": True, "message": "impl"}

    monkeypatch.setattr(L, "_generate_video_local_impl", fake)
    assert L.generate_video_local(prompt="x")["message"] == "impl"
    assert called.get("prompt") == "x"


def test_wrapper_reports_busy_instead_of_blocking(monkeypatch):
    """启用且 GPU 被占时：诚实返回 ok=False，不静默排队。"""
    from app.core import gpu_gate
    from app.core import local_video_infer as L

    monkeypatch.setenv("SG_GPU_EXCLUSIVE", "1")
    monkeypatch.setattr(L, "_generate_video_local_impl", lambda **kw: {"ok": True})
    assert gpu_gate.acquire("holder", timeout=0) is True
    try:
        res = L.generate_video_local(prompt="x", model="wan", _gpu_timeout=0)
        assert res["ok"] is False
        assert "GPU" in res["message"]
    finally:
        gpu_gate.release()