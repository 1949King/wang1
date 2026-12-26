# -*- coding: utf-8 -*-
"""画布桥 · 执行层端点（V4.46.5 · 2026-10-23）

`GET  /host/execution-status` —— 执行层快照：算力档位、本地引擎、硬件档、λ、云端可用性。
`POST /host/execution-bias`   —— 设置混合算力偏好（0=纯本地 … 50=动态混合 … 100=纯云端）。
`GET  /host/execution-plan`   —— 只读试算：给某个能力出一份调度计划（不执行生成）。
`GET  /host/model-capabilities` —— 统一模型能力表（E1，只读快照，不下载不联网）。
`GET  /host/model-route`      —— 只读候选筛选（E2，按条件回答「谁满足」，不做最终路由）。

为什么单开 mixin：`canvas_routes_post.py` 已 1,982/2,000 行，按 dub/roughcut/digital_human
先例外开，避免撞规模守卫。

身份：档位是**用户偏好**（存 data/compute_bias.json），不是密钥，不需要 host token 之外的
额外校验；但读接口仍过 `_check_host_token`，与既有 /host/* 一致。
"""
from __future__ import annotations

import json
import logging

from app.core.canvas_route_registry import _route_get, _route_post

logger = logging.getLogger(__name__)


def _cs():
    """延迟取 canvas_server 模块（顶层导入会循环：canvas_server 要继承本 mixin）。"""
    from app.core import canvas_server

    return canvas_server


class CanvasExecutionRoutesMixin:
    """执行层（混合算力）端点集合（由 `_BridgeHandler` 继承）。"""

    @_route_get("/host/execution-status")
    def _g_host_execution_status(self, parsed) -> None:
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            from app.core.ai.execution_planner import status

            self._json(200, {"ok": True, **status()})
        except Exception as e:
            logger.debug("[/host/execution-status] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"执行层状态读取失败: {e}"})

    @_route_post("/host/execution-bias")
    def _p_host_execution_bias(self, parsed, raw: bytes, ctype: str) -> None:
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"ok": False, "message": "invalid json"})
            return
        try:
            from app.core.ai.compute_bias import get_bias
            from app.core.ai.quality_gate import get_gate

            b = get_bias()
            g = get_gate()
            if "quality" in body:
                # 质量总闸（draft/standard/fine/cinema）与算力偏好并列
                if not g.set(body.get("quality")):
                    self._json(400, {"ok": False,
                                     "message": "quality 必须是 draft/standard/fine/cinema"})
                    return
            if "bias" not in body:
                # 只读回显：便于前端打开面板时同步当前值
                self._json(200, {"ok": True, **b.status(), **g.status()})
                return
            ok = b.set(int(body.get("bias")))
            if not ok:
                self._json(400, {"ok": False, "message": "bias 必须是 0-100 的整数"})
                return
            self._json(200, {"ok": True, **b.status(), **g.status()})
        except Exception as e:
            logger.debug("[/host/execution-bias] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"算力偏好设置失败: {e}"})

    @_route_get("/host/engines")
    def _g_host_engines(self, parsed) -> None:
        """引擎注册表快照（W1）：族/角色/健康/用量，供画布与排障面板消费。"""
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            from app.core.engine_registry import status

            self._json(200, {"ok": True, **status()})
        except Exception as e:
            logger.debug("[/host/engines] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"引擎注册表读取失败: {e}"})

    @_route_get("/host/execution-plan")
    def _g_host_execution_plan(self, parsed) -> None:
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            from urllib.parse import parse_qs

            from app.core.ai.execution_planner import plan

            qs = parse_qs(parsed.query)
            cap = (qs.get("capability") or ["image"])[0]
            has_ref = (qs.get("has_reference") or [""])[0] in ("1", "true", "True")
            self._json(200, {"ok": True, "plan": plan(
                capability=cap, has_reference=has_ref,
                quality=(qs.get("quality") or [""])[0],
                explicit_channel=(qs.get("channel_id") or [""])[0])})
        except Exception as e:
            logger.debug("[/host/execution-plan] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"执行层试算失败: {e}"})

    @_route_get("/host/model-capabilities")
    def _g_host_model_capabilities(self, parsed) -> None:
        """统一模型能力表（E1）：一次 collect 的只读快照，不下载、不联网。"""
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            from app.core.ai import model_capability_registry as reg

            self._json(200, {
                "ok": True,
                **reg.snapshot(),
                "note": "只读能力表：不是路由结论；最终选谁由执行规划器决定",
            })
        except Exception as e:
            logger.debug("[/host/model-capabilities] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"模型能力表读取失败: {e}"})

    @_route_get("/host/model-route")
    def _g_host_model_route(self, parsed) -> None:
        """只读候选路由（E2）：按条件回答「谁满足」，不执行生成、不决定最终选谁。

        非法枚举/数字一律 400，不静默当成无候选 —— 否则用户会以为「没有模型能用」。
        """
        cs = _cs()
        if not cs._check_host_token(self):
            self._json(401, {"ok": False, "message": "unauthorized"})
            return
        try:
            from urllib.parse import parse_qs

            from app.core.ai import model_capability_registry as reg

            qs = parse_qs(getattr(parsed, "query", "") or "")

            def _one(name: str) -> str:
                return (qs.get(name) or [""])[0].strip()

            capability = _one("capability")
            runtime = _one("runtime")
            mode = _one("mode")
            resolution = _one("resolution")
            if capability and capability not in (reg.CAP_IMAGE, reg.CAP_VIDEO):
                self._json(400, {"ok": False, "message": "capability 只能是 image / video"})
                return
            if runtime and runtime not in (reg.RUNTIME_LOCAL, reg.RUNTIME_CLOUD):
                self._json(400, {"ok": False, "message": "runtime 只能是 local / cloud"})
                return
            if mode and mode not in reg.KNOWN_MODES:
                self._json(400, {"ok": False, "message": f"mode 未登记：{mode}"})
                return
            duration_raw = _one("max_duration_s")
            limit_raw = _one("limit")
            try:
                max_duration = float(duration_raw) if duration_raw else None
                limit = int(limit_raw) if limit_raw else None
            except ValueError:
                self._json(400, {"ok": False, "message": "max_duration_s / limit 必须是数字"})
                return
            if max_duration is not None and not max_duration > 0:
                self._json(400, {"ok": False, "message": "max_duration_s 必须大于 0"})
                return
            if limit is not None and limit < 0:
                self._json(400, {"ok": False, "message": "limit 不能为负"})
                return
            require_installed = _one("require_installed").lower() in ("1", "true", "yes", "on")
            result = reg.select_models(
                mode=mode,
                capability=capability,
                runtime=runtime,
                require_installed=require_installed,
                max_duration_s=max_duration,
                resolution=resolution,
                limit=limit,
            )
            self._json(200, {
                "ok": True,
                **result,
                "request": {
                    "mode": mode,
                    "capability": capability,
                    "runtime": runtime,
                    "resolution": resolution,
                    "max_duration_s": max_duration,
                    "require_installed": require_installed,
                    "limit": limit,
                },
                "note": "只读候选：不是最终路由；最终选谁由执行规划器决定",
            })
        except Exception as e:
            logger.debug("[/host/model-route] 失败", exc_info=True)
            self._json(500, {"ok": False, "message": f"模型候选读取失败: {e}"})
