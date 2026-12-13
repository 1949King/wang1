# -*- coding: utf-8 -*-
"""生成队列优先级（2026-12-13，§40.44 X4）。

要点：数值越大越先跑；**同优先级仍是 FIFO**（用递增 seq 保证稳定），
脏/越界优先级夹到 [-1000,1000]，绝不因为一个坏参数把队列顺序搞乱。
"""
import threading
import time

import pytest

import app.core.canvas_gen_jobs as J


@pytest.fixture
def q(monkeypatch):
    monkeypatch.setenv("SG_GEN_CONCURRENCY", "1")
    J._shutdown_for_tests()
    yield J
    J._shutdown_for_tests()


def _wait_until(pred, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_priority_runs_high_first(q):
    order = []
    gate = threading.Event()
    started = threading.Event()

    def blocker(rep):
        started.set()
        gate.wait(5)
        order.append("block")
        return {"ok": True}

    def make(tag):
        def _f(rep):
            order.append(tag)
            return {"ok": True}
        return _f

    q.submit("image", blocker, label="block")
    assert started.wait(3), "阻塞任务没有开始跑"
    q.submit("image", make("low"), priority=0, label="low")
    q.submit("image", make("high"), priority=10, label="high")
    q.submit("image", make("mid"), priority=5, label="mid")
    gate.set()

    assert _wait_until(lambda: len(order) >= 4), f"只跑了 {order}"
    assert order[:4] == ["block", "high", "mid", "low"]


def test_same_priority_keeps_fifo(q):
    order = []
    gate = threading.Event()
    started = threading.Event()

    def blocker(rep):
        started.set()
        gate.wait(5)
        order.append("block")
        return {"ok": True}

    def make(tag):
        def _f(rep):
            order.append(tag)
            return {"ok": True}
        return _f

    q.submit("image", blocker, label="block")
    assert started.wait(3)
    for tag in ("a", "b", "c"):
        q.submit("image", make(tag), priority=0, label=tag)
    gate.set()
    assert _wait_until(lambda: len(order) >= 4), f"只跑了 {order}"
    assert order[:4] == ["block", "a", "b", "c"]


@pytest.mark.parametrize("raw,expect", [
    (10, 10),
    ("7", 7),
    ("abc", 0),
    (None, 0),
    (99999, 1000),
    (-99999, -1000),
])
def test_priority_clamped(raw, expect):
    assert J._clamp_priority(raw) == expect


def test_job_carries_priority_and_stats_by_kind(q):
    done = threading.Event()

    def ok(rep):
        done.set()
        return {"ok": True}

    job = q.submit("image", ok, priority=3, label="p3")
    assert job["priority"] == 3
    assert done.wait(5)
    stats = q.queue_stats()
    assert "kinds" in stats
    assert "image" in stats["kinds"]