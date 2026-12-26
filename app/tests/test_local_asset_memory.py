# -*- coding: utf-8 -*-
"""本地资产记忆（T2.3）：指纹 / 快照 / 对账 / 落盘 / 容错（2026-12-19）。"""
from __future__ import annotations

import json
import os

from app.core.neural import local_asset_memory as L


def _record(asset_id="local:video:fake", **kwargs):
    rec = {
        "id": asset_id,
        "asset_id": asset_id,
        "raw_id": asset_id.split(":")[-1],
        "kind": "local_model",
        "capability": "video",
        "runtime": "local",
        "label": "假模型",
        "modes": ["t2v"],
        "constraints": {"family": "wan", "repo": "fake/repo"},
        "availability": {
            "installed": True,
            "verified": "verified",
            "license": "Apache-2.0",
            "dir": "",
            "engines": ["video_gen"],
            "source": "test",
        },
        "version": "",
        "version_source": "unknown",
        "notes": [],
    }
    for key, value in kwargs.items():
        if key == "availability":
            rec["availability"] = dict(rec["availability"], **value)
        elif key == "constraints":
            rec["constraints"] = dict(rec["constraints"], **value)
        else:
            rec[key] = value
    return rec


def _write(root, name, content="x"):
    path = os.path.join(str(root), name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def test_fingerprint_is_stable_and_changes_with_content_or_new_file(tmp_path):
    _write(tmp_path, "a.bin", "aaaa")
    first = L.fingerprint_dir(str(tmp_path))
    second = L.fingerprint_dir(str(tmp_path))
    assert first["fingerprint"].startswith("sha256:")
    assert first == second
    assert first["file_count"] == 1
    assert first["size_bytes"] == 4

    _write(tmp_path, "a.bin", "bbbbbb")
    changed = L.fingerprint_dir(str(tmp_path))
    assert changed["fingerprint"] != first["fingerprint"]
    assert changed["size_bytes"] == 6

    _write(tmp_path, "b.bin", "c")
    more = L.fingerprint_dir(str(tmp_path))
    assert more["fingerprint"] != changed["fingerprint"]
    assert more["file_count"] == 2


def test_fingerprint_of_missing_dir_is_empty_not_fake(tmp_path):
    fp = L.fingerprint_dir(str(tmp_path / "nope"))
    assert fp["fingerprint"] == ""
    assert fp["file_count"] == 0
    assert fp["size_bytes"] == 0


def test_build_snapshot_skips_cloud_and_keeps_unknown_installed(tmp_path):
    _write(tmp_path, "w.bin", "12345")
    records = [
        _record("local:video:a", availability={"dir": str(tmp_path)}),
        _record("local:video:b", availability={"installed": None, "dir": ""}),
        _record("provider:kling", kind="cloud_provider", runtime="cloud",
                availability={"installed": None}),
    ]
    snap = L.build_snapshot(records, now=1000.0)
    assert set(snap["assets"]) == {"local:video:a", "local:video:b"}
    assert snap["saved_at"] == 1000.0
    assert snap["schema"] == L.SCHEMA_VERSION

    a = snap["assets"]["local:video:a"]
    assert a["installed"] is True
    assert a["fingerprint"].startswith("sha256:")
    assert a["size_bytes"] == 5
    assert a["first_seen"] == 1000.0

    b = snap["assets"]["local:video:b"]
    assert b["installed"] is None
    assert b["fingerprint"] == ""
    assert any("未探测" in note for note in b["notes"])


def test_build_snapshot_preserves_first_seen_and_updates_last_seen(tmp_path):
    _write(tmp_path, "w.bin", "1")
    previous = L.build_snapshot(
        [_record("local:video:a", availability={"dir": str(tmp_path)})],
        now=100.0,
    )
    again = L.build_snapshot(
        [_record("local:video:a", availability={"dir": str(tmp_path)})],
        previous=previous,
        now=200.0,
    )
    item = again["assets"]["local:video:a"]
    assert item["first_seen"] == 100.0
    assert item["last_seen"] == 200.0


def test_compare_reports_added_removed_changed_unchanged():
    base = {
        "x": {"installed": True, "fingerprint": "sha256:1", "version": "",
              "verified": "verified", "dir": "d", "size_bytes": 1, "modes": ["t2v"]},
        "y": {"installed": False, "fingerprint": "", "version": "",
              "verified": "", "dir": "", "size_bytes": 0, "modes": ["t2v"]},
    }
    current = {
        "x": dict(base["x"], fingerprint="sha256:2"),   # 变化
        "z": dict(base["y"], installed=True),            # 新增
    }
    diff = L.compare(current, base)
    assert diff["added"] == ["z"]
    assert diff["removed"] == ["y"]
    assert diff["unchanged"] == []
    assert diff["changed"][0]["id"] == "x"
    assert "fingerprint" in diff["changed"][0]["fields"]
    assert diff["counts"] == {"current": 2, "previous": 2, "added": 1,
                              "removed": 1, "changed": 1, "unchanged": 0}

    same = L.compare(current, current)
    assert same["added"] == []
    assert same["changed"] == []
    assert same["counts"]["unchanged"] == 2


def test_refresh_saves_then_second_run_is_unchanged(tmp_path):
    data_dir = tmp_path / "weights"
    data_dir.mkdir()
    _write(data_dir, "w.bin", "12345")
    target = str(tmp_path / "memory.json")
    records = [_record("local:video:a", availability={"dir": str(data_dir)})]

    first = L.refresh(target, records=records, now=10.0)
    assert first["ok"] is True and first["saved"] is True
    assert first["compare"]["added"] == ["local:video:a"]
    assert os.path.isfile(target)

    second = L.refresh(target, records=records, now=20.0)
    assert second["saved"] is True
    assert second["compare"]["added"] == []
    assert second["compare"]["changed"] == []
    assert second["compare"]["unchanged"] == ["local:video:a"]

    # 权重内容变化 → 指纹变化 → 报变化
    _write(data_dir, "w.bin", "123456789")
    third = L.refresh(target, records=records, now=30.0)
    assert third["compare"]["changed"][0]["id"] == "local:video:a"
    assert "fingerprint" in third["compare"]["changed"][0]["fields"]


def test_refresh_dry_run_does_not_write(tmp_path):
    target = str(tmp_path / "memory.json")
    result = L.refresh(target, records=[_record()], dry_run=True)
    assert result["dry_run"] is True
    assert result["saved"] is False
    assert not os.path.exists(target)


def test_corrupt_or_wrong_schema_memory_starts_empty_with_warning(tmp_path):
    target = tmp_path / "bad.json"
    target.write_text("{not json", encoding="utf-8")
    mem = L.load_memory(str(target))
    assert mem["assets"] == {}
    assert mem["schema"] == L.SCHEMA_VERSION

    target.write_text(json.dumps({"schema": 999, "assets": {"a": {}}}), encoding="utf-8")
    mem = L.load_memory(str(target))
    assert mem["assets"] == {}

    target.write_text(json.dumps({"schema": 1, "assets": {"a": {"nope": 1}}}), encoding="utf-8")
    mem = L.load_memory(str(target))
    assert mem["assets"] == {}
    assert any("结构不完整" in w for w in mem["warnings"])


def test_save_memory_is_atomic_and_no_tmp_left(tmp_path):
    target = str(tmp_path / "sub" / "memory.json")
    ok = L.save_memory({"assets": {"a": {"asset_id": "a"}}}, target)
    assert ok is True
    assert os.path.isfile(target)
    assert not os.path.exists(target + ".tmp")
    loaded = L.load_memory(target)
    assert "a" in loaded["assets"]


def test_env_var_selects_memory_path(tmp_path, monkeypatch):
    target = tmp_path / "from_env.json"
    monkeypatch.setenv("SHIGUANG_ASSET_MEMORY_PATH", str(target))
    assert L.resolve_path() == str(target)
    assert L.refresh(records=[_record()])["path"] == str(target)


def test_reconcile_with_view_marks_missing_and_changed(tmp_path):
    data_dir = tmp_path / "w"
    data_dir.mkdir()
    _write(data_dir, "w.bin", "1")
    target = str(tmp_path / "memory.json")
    L.refresh(target, records=[
        _record("local:video:a", availability={"dir": str(data_dir)}),
        _record("local:video:b", availability={"installed": False, "dir": ""}),
    ])
    rows = [
        {"id": "a", "downloaded": True, "dir": str(data_dir)},
        {"id": "b", "downloaded": True, "dir": "elsewhere"},  # 与记忆不一致
        {"id": "c", "downloaded": False, "dir": ""},          # 不在记忆里
    ]
    out = L.reconcile_with_view(rows, path=target)
    states = {r["id"]: r["memory"]["state"] for r in out}
    assert states == {"a": "unchanged", "b": "changed", "c": "not_in_memory"}
    assert out[0]["memory"]["asset_id"] == "local:video:a"
    assert "fingerprint" in out[0]["memory"]


def test_status_and_describe_read_only(tmp_path):
    target = str(tmp_path / "memory.json")
    st = L.status(target, records=[_record()])
    assert st["memory_exists"] is False
    assert st["current"] == 1
    assert st["compare"]["added"] == ["local:video:fake"]
    assert not os.path.exists(target)

    text = L.describe(target, records=[_record()])
    assert "本地资产记忆" in text
    assert "+ local:video:fake" in text


def test_real_registry_snapshot_is_honest_about_versions():
    """真实注册表：本地条目全部落账；没有版本号的不许编。"""
    from app.core.ai import model_capability_registry as MCR

    rows = [r for r in MCR.collect_models() if r["runtime"] == "local"]
    snap = L.build_snapshot(rows, now=1.0)
    assert snap["assets"], "真实本地资产至少要有几条"
    for item in snap["assets"].values():
        assert item["version_source"] in ("registry", "unknown")
        if item["version"]:
            assert item["version_source"] == "registry"
        else:
            assert item["version_source"] == "unknown"
        assert item["installed"] in (True, False, None)
