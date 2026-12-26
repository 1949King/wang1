# -*- coding: utf-8 -*-
"""E3a：`/host/ai-config-patch` 的 HTTP 脱敏 + 能力表「已接线」标注（2026-12-19）。

守四件事：
① 下发给前端的渠道不再带 `apiKey`，只带布尔 `hasKey`；
② 脱敏不改原 patch（后端内部消费还要真 Key）；
③ 占位渠道的 `needsKey` 与 `hasKey` 语义分开，不互相覆盖；
④ 能力表的 `wired` 只按客户端模块存在与否回答，缺模块就写 False，不猜。
"""
from __future__ import annotations

import types

from app.core import canvas_aigc
from app.core import canvas_routes_get as R
from app.core.ai import model_capability_registry as M

SECRET = "sk-should-never-reach-the-browser"


def _patch() -> dict:
    return {
        "channels": [
            {
                "id": "shiguang-ollama",
                "name": "拾光·Ollama",
                "baseUrl": "http://127.0.0.1:11434/v1",
                "apiKey": "ollama",
                "models": [{"name": "qwen", "capability": "text"}],
            },
            {
                "id": "shiguang-aigc",
                "name": "拾光·AIGC",
                "baseUrl": "https://api.example.com/v1",
                "apiKey": SECRET,
                "models": [{"name": "img", "capability": "image"}],
            },
            {
                "id": "shiguang-empty",
                "name": "未配 Key 的占位",
                "apiKey": "",
                "needsKey": True,
                "models": [],
            },
        ],
        "defaults": {"imageModel": "shiguang-aigc::img"},
        "warnings": [],
        "configured_providers": ["aigc"],
    }


def test_redaction_removes_api_key_and_keeps_has_key():
    original = _patch()
    redacted = canvas_aigc.redact_ai_config_patch(original)

    assert SECRET not in str(redacted)
    assert all("apiKey" not in ch for ch in redacted["channels"])
    assert [ch["hasKey"] for ch in redacted["channels"]] == [True, True, False]
    # 非密钥字段原样透传
    assert redacted["defaults"] == original["defaults"]
    assert redacted["channels"][0]["baseUrl"] == "http://127.0.0.1:11434/v1"


def test_redaction_does_not_mutate_cached_patch():
    original = _patch()
    canvas_aigc.redact_ai_config_patch(original)
    assert original["channels"][1]["apiKey"] == SECRET, "内部消费仍要真 Key，脱敏必须是副本"
    assert "hasKey" not in original["channels"][1]


def test_needs_key_stays_separate_from_has_key():
    redacted = canvas_aigc.redact_ai_config_patch(_patch())
    placeholder = next(ch for ch in redacted["channels"] if ch["id"] == "shiguang-empty")
    assert placeholder["hasKey"] is False
    assert placeholder["needsKey"] is True, "占位提示与「是否已配 Key」不是同一件事"


class _Handler:
    def __init__(self) -> None:
        self.code = None
        self.payload = None

    def _json(self, code, payload) -> None:
        self.code, self.payload = code, payload


def _cs_ok():
    return types.SimpleNamespace(
        _check_host_token=lambda handler: True,
        build_host_ai_config_patch=_patch,
    )


def _cs_denied():
    return types.SimpleNamespace(
        _check_host_token=lambda handler: False,
        build_host_ai_config_patch=_patch,
    )


def _call(cs) -> _Handler:
    handler = _Handler()
    original = R._cs
    R._cs = lambda: cs
    try:
        R.CanvasGetRoutesMixin._route_host_ai_config_patch(handler, None)
    finally:
        R._cs = original
    return handler


def test_route_never_returns_api_key():
    handler = _call(_cs_ok())
    assert handler.code == 200
    assert handler.payload["ok"] is True
    assert SECRET not in str(handler.payload)
    assert handler.payload["channels"][1]["hasKey"] is True


def test_route_still_rejects_missing_token():
    handler = _call(_cs_denied())
    assert handler.code == 401
    assert handler.payload["ok"] is False


def test_cloud_records_carry_wired_flag(monkeypatch):
    monkeypatch.setattr(M, "_module_available", lambda name: True)
    assert M._provider_wired("seedance") is True
    monkeypatch.setattr(M, "_module_available", lambda name: False)
    assert M._provider_wired("seedance") is False
    assert M._provider_wired("未登记渠道") is None, "未登记的渠道不猜接线状态"

    monkeypatch.setattr(M, "_module_available", lambda name: name == "app.core.canvas_aigc")
    kling = M.get_model("provider:kling")
    seedance = M.get_model("provider:seedance")
    assert kling["availability"]["wired"] is True
    assert seedance["availability"]["wired"] is False
    assert any("未找到该渠道的客户端模块" in n for n in seedance["notes"])


def test_local_records_mark_wiring_honestly():
    assert M.get_model("local:image:sd15-t2i")["availability"]["wired"] is True
    family = M.get_model("family:cogvideox-2b")
    assert family is not None
    assert family["availability"]["wired"] is False
