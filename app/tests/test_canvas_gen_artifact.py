# -*- coding: utf-8 -*-
"""画布生成任务「产物真实性」回归（画布第 7 项 · 2026-12-13）。

背景：`canvas_gen_jobs` 原先只要任务体返回 ``ok=True`` 就置 ``done``，
于是「模型说成功、用户没拿到可用文件」会被当成成功（历史实测过）。

验收口径（可执行断言）：
    * 声称落盘 ⇒ 文件必须真实存在且非空，否则判失败；
    * data URL / http 链接 ⇒ 有产物但不落盘，不否决；
    * 媒体类任务完全没有产物 ⇒ 判失败（不假成功）；
    * 非媒体任务（工作流/流水线）无产物 ⇒ 不误判；
    * 批量结果的嵌套 segments[].local_path 要被收集；
    * 端到端：submit 后坏路径任务终态 failed，真文件任务终态 done。
"""
import time

import pytest

from app.core import canvas_gen_jobs as gj


def _wait_terminal(job_id: str, timeout: float = 5.0) -> dict:
    """等任务到终态；超时直接失败，避免测试挂死。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = gj.get_job(job_id)
        if job and job.get("status") in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"任务 {job_id} 在 {timeout}s 内未结束")


# ── 纯函数判定 ────────────────────────────────────────────────────────

def test_local_file_verified(tmp_path):
    f = tmp_path / "out.mp4"
    f.write_bytes(b"x" * 32)
    v = gj.assess_artifact({"ok": True, "video_path": str(f)}, kind="video")
    assert v["verified"] is True and v["enforced"] is True
    assert v["kind"] == "local" and v["paths"] == [str(f)]


def test_missing_file_fails(tmp_path):
    missing = str(tmp_path / "nope.mp4")
    v = gj.assess_artifact({"ok": True, "video_path": missing}, kind="video")
    assert v["verified"] is False and v["enforced"] is True
    assert "不存在" in v["message"]


def test_empty_file_fails(tmp_path):
    f = tmp_path / "empty.png"
    f.write_bytes(b"")
    v = gj.assess_artifact({"ok": True, "image_path": str(f)}, kind="image")
    assert v["verified"] is False and "空文件" in v["message"]


def test_data_url_is_inline_not_enforced():
    v = gj.assess_artifact({"ok": True, "image_data_url": "data:image/png;base64,AAAA"}, kind="image")
    assert v["verified"] is True and v["enforced"] is False
    assert v["kind"] == "inline"


def test_remote_url_not_enforced():
    v = gj.assess_artifact({"ok": True, "url": "https://example.com/a.mp4"}, kind="video")
    assert v["verified"] is True and v["kind"] == "remote"


def test_media_kind_without_artifact_fails():
    v = gj.assess_artifact({"ok": True, "message": "done"}, kind="video")
    assert v["verified"] is False and v["enforced"] is True
    assert "没有任何产物" in v["message"]


def test_non_media_kind_not_enforced():
    v = gj.assess_artifact({"ok": True, "steps": 3}, kind="workflow")
    assert v["verified"] is None and v["enforced"] is False


def test_nested_segments_paths_collected(tmp_path):
    a = tmp_path / "s1.mp4"
    a.write_bytes(b"a" * 8)
    b = tmp_path / "s2.mp4"
    b.write_bytes(b"b" * 8)
    v = gj.assess_artifact(
        {"ok": True, "segments": [{"local_path": str(a)}, {"local_path": str(b)}]},
        kind="video",
    )
    assert v["verified"] is True and len(v["paths"]) == 2


# ── 端到端：任务表终态 ────────────────────────────────────────────────

@pytest.fixture()
def _jobs():
    yield
    gj._shutdown_for_tests()


def test_submit_bad_artifact_marks_failed(_jobs, tmp_path):
    missing = str(tmp_path / "ghost.mp4")

    def _body(report):
        report.stage("persist")
        return {"ok": True, "video_path": missing}

    job = gj.submit("video", _body, label="坏产物")
    final = _wait_terminal(job["job_id"])
    assert final["status"] == "failed"
    assert final["result"] is None  # 失败不给结果
    assert final["artifact"]["verified"] is False


def test_submit_real_artifact_marks_done(_jobs, tmp_path):
    f = tmp_path / "good.mp4"
    f.write_bytes(b"hello")

    def _body(report):
        report.stage("persist")
        return {"ok": True, "video_path": str(f)}

    job = gj.submit("video", _body, label="好产物")
    final = _wait_terminal(job["job_id"])
    assert final["status"] == "done"
    assert final["artifact"]["verified"] is True
    assert final["result"]["video_path"] == str(f)
