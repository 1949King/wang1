# -*- coding: utf-8 -*-
"""Agent 会话检查点健康度回归（2026-12-13 · P1-2）。

背景：保存失败与检查点损坏原先只写一条 warning，调用方无法区分
「存好了」与「一直没存上」，「重启后没恢复」也没有任何可执行指引。
验收：保存失败要能被查询到；损坏要给出原因与处理路径；无文件不应被当成故障。
"""
import json
import os

from app.core.agent_session import AgentSessionStore


def _store():
    return AgentSessionStore()


def test_save_failure_is_observable(tmp_path):
    store = _store()
    bad = str(tmp_path / "not_exist_dir" / "ckpt.json")

    assert store.save_checkpoint(bad, force=True) is False

    health = store.save_health()
    assert health["ok"] is False
    assert health["consecutive_failures"] >= 1
    assert health["last_error"]


def test_success_clears_failure_state(tmp_path):
    store = _store()
    bad = str(tmp_path / "not_exist_dir" / "ckpt.json")
    good = str(tmp_path / "ckpt.json")

    store.save_checkpoint(bad, force=True)
    assert store.save_health()["ok"] is False

    assert store.save_checkpoint(good, force=True) is True
    health = store.save_health()
    assert health["ok"] is True
    assert health["consecutive_failures"] == 0
    assert health["last_error"] == ""
    assert os.path.isfile(good)


def test_missing_checkpoint_is_not_an_error(tmp_path):
    store = _store()
    result = store.load_checkpoint(str(tmp_path / "absent.json"))

    assert result["ok"] is False
    assert result["reason"] == "missing"
    assert "无需处理" in result["message"]


def test_corrupted_checkpoint_gives_guidance(tmp_path):
    store = _store()
    path = tmp_path / "ckpt.json"
    path.write_text("{ this is not json", encoding="utf-8")

    result = store.load_checkpoint(str(path))

    assert result["ok"] is False
    assert result["reason"] == "corrupted"
    assert "备份" in result["message"]
    assert str(path) in result["message"]


def test_abnormal_structure_is_reported_as_corrupted(tmp_path):
    store = _store()
    path = tmp_path / "ckpt.json"
    path.write_text(json.dumps({"sessions": "not-a-list"}), encoding="utf-8")

    result = store.load_checkpoint(str(path))

    assert result["ok"] is False
    assert result["reason"] == "corrupted"
    assert "sessions" in result["message"]
