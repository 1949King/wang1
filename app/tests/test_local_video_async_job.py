# -*- coding: utf-8 -*-
"""本地视频异步化：HTTP 立即返回 job，结果经 canvas_gen_jobs 落盘校验后回传。"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.core import canvas_gen_jobs as gen_jobs
from app.core.canvas_routes_local_video import CanvasLocalVideoRoutesMixin


class _Handler(CanvasLocalVideoRoutesMixin):
    def __init__(self) -> None:
        self.code = None
        self.payload = None

    def _json(self, code, payload) -> None:
        self.code = code
        self.payload = payload


class _Engine:
    def __init__(self, out_path: str):
        self.out_path = out_path

    def generate(self, *args, **kwargs):
        return {
            "ok": True,
            "video_path": self.out_path,
            "video_url": "/inbox_file/async-local.mp4",
            "frames": 4,
        }


def test_async_generate_returns_job_and_finishes():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "out.mp4"
        p.write_bytes(b"mock video bytes")
        handler = _Handler()
        body = {
            "action": "generate",
            "async": True,
            "image_path": str(p),
            "model_id": "svd-xt-i2v",
            "prompt": "test",
        }
        with patch("app.core.canvas_server._check_host_token", return_value=True), patch(
            "app.core.neural.video_gen.get_video_engine", return_value=_Engine(str(p))
        ):
            handler._p_host_local_video_generate(
                SimpleNamespace(query=""), json.dumps(body).encode("utf-8"), "application/json"
            )
            assert handler.code == 200
            job = handler.payload["job"]
            assert handler.payload["ok"] is True
            job_id = job["job_id"]

            terminal = {"done", "failed", "cancelled"}
            deadline = time.time() + 5
            latest = job
            while time.time() < deadline:
                latest = gen_jobs.get_job(job_id) or latest
                if latest.get("status") in terminal:
                    break
                time.sleep(0.02)
        assert latest.get("status") == "done", latest
        assert latest.get("result", {}).get("video_path") == str(p)
        assert latest.get("artifact", {}).get("kind") == "local"
