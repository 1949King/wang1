# -*- coding: utf-8 -*-
"""T1.2 沙箱威胁模型门：默认 NO-GO、JSON 放行、文档与策略同步（2026-12-19）。"""
from __future__ import annotations

from pathlib import Path

from app.core.ai import scene_sandbox_policy as P

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "沙箱威胁模型.md"
ADAPTER = ROOT / "vendor" / "packages" / "canvas-core" / "src" / "sceneCodeAdapter.ts"


def test_default_is_no_go_and_env_cannot_enable(monkeypatch):
    assert P.CURRENT_DECISION == P.DECISION_NO_GO
    assert P.ARBITRARY_JS_ALLOWED is False
    monkeypatch.setenv("SHIGUANG_SCENE_JS_SANDBOX", "1")
    result = P.evaluate({"language": "javascript"})
    assert result["allowed"] is False
    assert result["code"] == "SCENE_JS_SANDBOX_NOT_CERTIFIED"
    assert result["decision"] == "no-go"
    assert any("环境变量" in r for r in result["reasons"])


def test_declarative_json_is_allowed_but_js_is_denied():
    ok = P.evaluate({"language": "json"})
    assert ok["allowed"] is True
    assert ok["code"] == "OK_DECLARATIVE_JSON"
    assert ok["missing_controls"] == []

    for lang in ("js", "JavaScript", "ts", "threejs"):
        denied = P.evaluate({"language": lang})
        assert denied["allowed"] is False, lang
        assert denied["code"] == "SCENE_JS_SANDBOX_NOT_CERTIFIED"


def test_unknown_language_is_denied_honestly():
    result = P.evaluate({"language": "python"})
    assert result["allowed"] is False
    assert result["code"] == "UNSUPPORTED_SCENE_LANGUAGE"
    assert result["reasons"]


def test_status_exposes_all_p0_controls():
    status = P.status()
    assert status["threat_model"] == P.THREAT_MODEL_VERSION
    assert status["arbitrary_js_allowed"] is False
    ids = [c["id"] for c in status["p0_controls"]]
    assert ids == ["C%d" % i for i in range(1, 13)]
    assert status["missing_controls"] == ids, "首版 12 项 P0 全部未实现"


def test_threat_model_doc_exists_and_lists_every_control():
    assert DOC.is_file(), "威胁模型文档必须存在"
    text = DOC.read_text(encoding="utf-8")
    assert "NO-GO" in text
    assert P.THREAT_MODEL_VERSION in text
    for item in P.P0_CONTROLS:
        assert item["id"] in text, "文档缺少控制 %s" % item["id"]
        assert item["title"] in text, "文档与控制 %s 标题不一致" % item["id"]


def test_frontend_scene_adapter_does_not_eval_anything():
    src = ADAPTER.read_text(encoding="utf-8")
    assert "eval(" not in src
    assert "new Function" not in src
    assert "threat-model" in src or "T1.2" in src


def test_code_video_static_rules_still_block_network_and_eval():
    """威胁模型复用的既有规则不能被悄悄删掉。"""
    from app.core.code_video import security as SEC

    rule_ids = {r[0] for r in SEC.FORBIDDEN_RULES}
    for required in ("S1-fetch", "S1-xhr", "S1-websocket", "S1-eval", "S1-new-function"):
        assert required in rule_ids
