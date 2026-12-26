# -*- coding: utf-8 -*-
"""统一模型能力注册表（T2.1）：覆盖、命名空间、筛选、自检（2026-12-19）。"""
from __future__ import annotations

from app.core.ai import model_capability_registry as M


def _fake_record(**kwargs):
    base = dict(
        namespace="local:video",
        raw_id="fake-model",
        kind=M.KIND_LOCAL_MODEL,
        capability=M.CAP_VIDEO,
        runtime=M.RUNTIME_LOCAL,
        label="假模型",
        modes=["t2v"],
        constraints={"family": "wan", "download_gb": 1.0},
        installed=True,
        verified="unverified",
        license="Apache-2.0",
        directory="",
        engines=["video_gen"],
        source="test",
    )
    base.update(kwargs)
    return M._record(**base)


def test_registry_covers_cloud_and_all_local_sources():
    rows = M.collect_models()
    ids = {r["id"] for r in rows}
    # 云端视频渠道
    for pid in ("kling", "dashscope", "seedance", "cogvideo"):
        assert "provider:%s" % pid in ids
    # 本地图像双栈（同 id 只出现一次）
    assert "local:image:sd15-t2i" in ids
    assert "local:image:sdxl-t2i" in ids
    # 本地视频
    for mid in ("svd-xt-i2v", "wan21-t2v-1.3b", "wan22-ti2v-5b"):
        assert "local:video:%s" % mid in ids
    # 只有下载源的族
    assert "family:cogvideox-2b" in ids
    # 本地占位
    assert "local:local" in ids
    assert len(rows) >= 15


def test_ids_are_namespaced_unique_and_self_consistent():
    rows = M.collect_models()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    for rec in rows:
        assert rec["asset_id"] == rec["id"]
        assert rec["id"].startswith(("local:", "provider:", "family:"))
        assert rec["runtime"] in (M.RUNTIME_LOCAL, M.RUNTIME_CLOUD)
        assert rec["capability"] in (M.CAP_IMAGE, M.CAP_VIDEO)
        assert rec["modes"], rec["id"]
    assert M.violations() == []


def test_provider_modes_are_derived_from_capability_bits():
    kling = M.get_model("provider:kling")
    assert kling is not None
    assert {"t2v", "i2v", "edit_video"} <= set(kling["modes"])
    assert kling["runtime"] == M.RUNTIME_CLOUD
    assert kling["availability"]["installed"] is None
    assert kling["constraints"]["max_duration_s"] == 10.0

    seedance = M.get_model("provider:seedance")
    assert seedance is not None
    assert "first_last_frame" in seedance["modes"]

    dashscope = M.get_model("provider:dashscope")
    assert dashscope is not None
    assert "i2v" not in dashscope["modes"], "未接线的能力不许声明"


def test_local_models_carry_modes_resources_and_verification():
    image = M.get_model("local:image:sd15-t2i")
    assert image is not None
    assert {"t2i", "i2i"} <= set(image["modes"])
    assert image["constraints"]["family"] == "sd15"
    assert image["constraints"]["download_gb"]
    assert image["availability"]["verified"] == "verified"
    assert set(image["availability"]["engines"]) == {"diffsynth_image", "diffusers_image"}

    video = M.get_model("local:video:wan21-t2v-1.3b")
    assert video is not None
    assert video["modes"] == ["t2v"]
    assert video["constraints"]["family"] == "wan"
    assert video["constraints"]["vram_gb"] == 8.2


def test_get_model_accepts_raw_and_namespaced_ids():
    assert M.get_model("wan21-t2v-1.3b")["id"] == "local:video:wan21-t2v-1.3b"
    assert M.get_model("local:video:wan21-t2v-1.3b")["id"] == "local:video:wan21-t2v-1.3b"
    assert M.resolve_model_id("svd-xt-i2v") == ["local:video:svd-xt-i2v"]
    assert M.resolve_model_id("不存在的模型") == []
    assert M.get_model("不存在的模型") is None


def test_supports_checks_mode_duration_resolution_and_install(monkeypatch):
    rec = _fake_record(
        constraints={"max_duration_s": 5.0, "resolutions": ["720p", "1080p"]},
        installed=False,
    )
    monkeypatch.setattr(M, "collect_models", lambda: [rec])

    ok, reasons = M.supports(rec["id"], mode="t2v", max_duration_s=5, resolution="1080p")
    assert ok and reasons == []

    ok, reasons = M.supports(rec["id"], mode="i2v")
    assert not ok and any("不支持图生视频" in r for r in reasons)

    ok, reasons = M.supports(rec["id"], max_duration_s=6)
    assert not ok and any("超时长" in r for r in reasons)

    ok, reasons = M.supports(rec["id"], resolution="480p")
    assert not ok and any("不支持分辨率" in r for r in reasons)

    ok, reasons = M.supports(rec["id"], require_installed=True)
    assert not ok and any("不在盘" in r for r in reasons)


def test_select_models_filters_and_keeps_unprobed_out_of_installed(monkeypatch):
    installed = _fake_record(raw_id="a", modes=["t2v", "i2v"], installed=True)
    missing = _fake_record(raw_id="b", modes=["t2v"], installed=False)
    unknown = _fake_record(
        namespace="family", raw_id="c", kind=M.KIND_LOCAL_FAMILY,
        modes=["t2v"], installed=None,
    )
    monkeypatch.setattr(M, "collect_models", lambda: [installed, missing, unknown])

    result = M.select_models(mode="i2v")
    assert [r["raw_id"] for r in result["kept"]] == ["a"]

    result = M.select_models(require_installed=True)
    assert [r["raw_id"] for r in result["kept"]] == ["a"]
    dropped = {d["id"]: d["reasons"] for d in result["dropped"]}
    assert any("不在盘" in r for r in dropped["local:video:b"])
    assert any("未探测" in r for r in dropped["family:c"])


def test_image_double_stack_merge_keeps_unknown_when_both_probes_fail(monkeypatch):
    row = {"id": "x-t2i", "label": "X", "modes": ["t2i"], "params": "1B"}
    monkeypatch.setattr(M, "_image_engine_rows", lambda: [
        ("diffsynth_image", row, None, ""),
        ("diffusers_image", row, None, ""),
    ])
    rows = M._local_image_records({})
    assert len(rows) == 1, "同一 id 双栈必须合并成一条"
    rec = rows[0]
    assert rec["availability"]["installed"] is None, "两条探测都失败不能写成「确认没下载」"
    assert set(rec["availability"]["engines"]) == {"diffsynth_image", "diffusers_image"}

    monkeypatch.setattr(M, "_image_engine_rows", lambda: [
        ("diffsynth_image", row, True, "D:/fake"),
        ("diffusers_image", row, None, ""),
    ])
    rows = M._local_image_records({})
    assert rows[0]["availability"]["installed"] is True, "任一栈确认已下载即为 True"


def test_violations_catch_duplicate_empty_modes_and_bad_verified(monkeypatch):
    good = _fake_record(raw_id="same")
    dup = _fake_record(raw_id="same")
    empty = _fake_record(raw_id="empty", modes=[])
    bad_ver = _fake_record(raw_id="bad", verified="差不多")
    cloud = _fake_record(
        namespace="provider", raw_id="cloud",
        kind=M.KIND_CLOUD_PROVIDER, runtime=M.RUNTIME_CLOUD, installed=True,
    )
    monkeypatch.setattr(M, "collect_models", lambda: [good, dup, empty, bad_ver, cloud])
    bad = M.violations()
    assert any("重复 id" in x for x in bad)
    assert any("modes 为空" in x for x in bad)
    assert any("verified" in x for x in bad)
    assert any("云端渠道不应有本地 installed" in x for x in bad)


def test_matrix_and_describe_are_honest(monkeypatch):
    rows = [
        _fake_record(raw_id="a", installed=True, verified="verified"),
        _fake_record(raw_id="b", installed=None, verified="unverified"),
    ]
    monkeypatch.setattr(M, "collect_models", lambda: rows)
    m = M.matrix()
    assert m["total"] == 2
    assert m["installed_local"] == 1
    assert m["verified"] == 1
    assert m["by_mode"]["t2v"] == 2
    text = M.describe()
    assert "模型能力注册表" in text
    assert "违约 0 条" in text
