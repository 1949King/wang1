# -*- coding: utf-8 -*-
"""模型能力表 / 候选路由端点（E1/E2 · 2026-12-19）。

守四件事：
① `/host/model-capabilities` 只 collect 一次，返回 matrix / models / violations / mode_labels；
② `/host/model-route` 只回答「谁满足」，非法枚举/数字一律 400，不静默无候选；
③ 未授权必须 401（与既有 /host/* 一致）；
④ 内部异常如实 500 + message，不假装成功。
"""
from __future__ import annotations

import json
import types

from app.core import canvas_routes_execution as R
from app.core.ai import model_capability_registry as M


class _Handler:
    def __init__(self) -> None:
        self.code = None
        self.payload = None

    def _json(self, code, payload) -> None:
        self.code, self.payload = code, payload


class _CsOk:
    @staticmethod
    def _check_host_token(handler) -> bool:
        return True


class _CsDenied:
    @staticmethod
    def _check_host_token(handler) -> bool:
        return False


def _parsed(query: str = "") -> types.SimpleNamespace:
    return types.SimpleNamespace(query=query)


def _call(name: str, query: str = "", cs=_CsOk):
    handler = _Handler()
    original = R._cs
    R._cs = lambda: cs
    try:
        getattr(R.CanvasExecutionRoutesMixin, name)(handler, _parsed(query))
    finally:
        R._cs = original
    return handler


def test_snapshot_collects_once_and_matches_public_helpers():
    calls = []
    real = M.collect_models

    def counting():
        calls.append(1)
        return real()

    original = M.collect_models
    M.collect_models = counting
    try:
        snap = M.snapshot()
    finally:
        M.collect_models = original

    assert len(calls) == 1, "snapshot 只应 collect 一次（否则三份数据可能不一致）"
    assert snap["matrix"] == M.matrix()
    assert snap["models"] == M.collect_models()
    assert snap["violations"] == M.violations()
    assert snap["mode_labels"]["t2v"] == "文生视频"
    assert snap["schema_version"] == M.SCHEMA_VERSION


def test_capabilities_endpoint_returns_readonly_snapshot():
    h = _call("_g_host_model_capabilities")
    assert h.code == 200
    assert h.payload["ok"] is True
    assert h.payload["matrix"]["total"] == len(h.payload["models"])
    assert h.payload["violations"] == []
    assert "不是路由结论" in h.payload["note"]
    # 端点最终要过 json.dumps：Path / 自定义对象必须已被 dict 化
    assert json.dumps(h.payload, ensure_ascii=False)


def test_capabilities_endpoint_rejects_missing_token():
    h = _call("_g_host_model_capabilities", cs=_CsDenied)
    assert h.code == 401
    assert h.payload["ok"] is False


def test_model_route_filters_and_echoes_request():
    h = _call(
        "_g_host_model_route",
        "capability=video&runtime=local&mode=i2v&require_installed=1&max_duration_s=4&limit=3",
    )
    assert h.code == 200
    assert h.payload["ok"] is True
    assert h.payload["request"]["mode"] == "i2v"
    assert h.payload["request"]["require_installed"] is True
    assert h.payload["request"]["max_duration_s"] == 4.0
    assert len(h.payload["kept"]) <= 3
    for rec in h.payload["kept"]:
        assert rec["runtime"] == "local"
        assert "i2v" in rec["modes"]
        assert rec["availability"]["installed"] is True
    assert "不是最终路由" in h.payload["note"]


def test_model_route_uses_registry_reasons_for_dropped():
    h = _call("_g_host_model_route", "capability=video&max_duration_s=999")
    assert h.code == 200
    # 被上限挡掉的候选必须带原因，不能只回空列表
    assert any("超时长" in reason for d in h.payload["dropped"] for reason in d["reasons"])


def test_model_route_rejects_unknown_enum_and_bad_numbers():
    cases = [
        ("capability=audio", "capability"),
        ("runtime=gpu", "runtime"),
        ("mode=magic", "mode"),
        ("max_duration_s=abc", "max_duration_s"),
        ("max_duration_s=-1", "max_duration_s"),
        ("limit=-2", "limit"),
    ]
    for query, needle in cases:
        h = _call("_g_host_model_route", query)
        assert h.code == 400, query
        assert needle in h.payload["message"], query


def test_model_route_returns_500_with_message_on_internal_error(monkeypatch):
    def boom(**_kwargs):
        raise RuntimeError("注册表炸了")

    monkeypatch.setattr(M, "select_models", boom)
    h = _call("_g_host_model_route", "capability=image")
    assert h.code == 500
    assert "注册表炸了" in h.payload["message"]
