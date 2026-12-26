# -*- coding: utf-8 -*-
"""3D 场景代码沙箱策略门（T1.2 · 2026-12-19）。

## 这个模块负责什么

它只回答一件事：**这次场景输入能不能执行任意 JS / Three.js 代码？**

答案是硬编码的 **NO-GO**，直到 `docs/沙箱威胁模型.md` §7 的 P0 控制全部落地
并通过独立复核。这样做的原因：

* 威胁模型不能只写在文档里 —— 文档会被绕过，代码不会；
* 环境变量不能成为后门：`SHIGUANG_SCENE_JS_SANDBOX=1` **不生效**；
* 声明式 SceneSpec JSON 仍然允许：它不是代码，不需要 JS 沙箱，但仍须走
  `normalizeSceneSpec` 的 fail-closed 校验。

## 与其它模块的边界

* 本模块**不执行**任何代码，也不解析 JS；
* 真正的实现若将来落地，应在独立进程 / 独立 origin 中，并复用
  `app/core/code_video/security.py` 的路径 jail 与
  `render_worker.py` 的「主进程不 import Chromium」纪律；
* 本模块是**纯 stdlib**，画布 HTTP 线程 / 单测可安全调用。
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AI短剧编辑器.core.ai.scene_sandbox_policy")

#: 威胁模型版本（与 docs/沙箱威胁模型.md 标题一致）
THREAT_MODEL_VERSION = "scene-js-sandbox-v1"

#: 威胁模型文档（相对仓库根）
THREAT_MODEL_DOC = "docs/沙箱威胁模型.md"

#: 当前决策：no-go / go
DECISION_NO_GO = "no-go"
DECISION_GO = "go"
CURRENT_DECISION = DECISION_NO_GO

#: 是否允许任意 JS（硬编码；环境变量不能改）
ARBITRARY_JS_ALLOWED = False

#: P0 控制（ID, 标题）。必须与威胁模型 §7 表格逐条一致（守卫测试会核对）。
P0_CONTROLS: List[Dict[str, str]] = [
    {"id": "C1", "title": "独立 origin + iframe sandbox（无 allow-same-origin）"},
    {"id": "C2", "title": "沙箱进程默认禁网"},
    {"id": "C3", "title": "沙箱进程默认禁文件"},
    {"id": "C4", "title": "不注入 18765 桥、不传宿主句柄"},
    {"id": "C5", "title": "代码入口 AST / 体积 / 深度限制"},
    {"id": "C6", "title": "宿主看门狗 + 硬超时 + 资源上限"},
    {"id": "C7", "title": "单向输出协议（只回帧 + 受限 JSON）"},
    {"id": "C8", "title": "凭证隔离 + 临时 profile"},
    {"id": "C9", "title": "审计与用户确认"},
    {"id": "C10", "title": "失败关闭（任一控制缺失即拒绝）"},
    {"id": "C11", "title": "依赖与 CSP 硬化"},
    {"id": "C12", "title": "红队用例覆盖 T-01 ~ T-14"},
]

#: 即使有人误设环境变量也不能打开（显式记录，便于审计）
_ENV_OVERRIDE = "SHIGUANG_SCENE_JS_SANDBOX"

#: 允许的声明式输入语言（不需要 JS 沙箱）
DECLARATIVE_LANGUAGES = ("json", "scene-spec", "scenespec")

#: 需要任意 JS 执行的语言
JS_LANGUAGES = ("js", "javascript", "ts", "typescript", "three", "threejs")


def _normalize_language(language: str) -> str:
    return str(language or "").strip().lower().replace("_", "-")


def controls() -> List[Dict[str, str]]:
    """返回 P0 控制的副本（防止调用方改到全局）。"""
    return [dict(item) for item in P0_CONTROLS]


def missing_controls() -> List[str]:
    """当前仍未实现的 P0 控制 id。

    在 T1.2 首版，全部 12 项都未实现（本模块本身就是「拒绝」而不是沙箱）。
    将来每落地一项，从这里移除一项；全部为空才允许重评 GO。
    """
    return [item["id"] for item in P0_CONTROLS]


def evaluate(request: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """评估一次场景代码请求（纯函数，不执行任何输入）。

    ``request`` 可含：``language`` / ``source`` / ``run_mode``。
    返回::

        {
          "allowed": bool,
          "decision": "no-go" | "go",
          "code": "OK_DECLARATIVE_JSON" | "SCENE_JS_SANDBOX_NOT_CERTIFIED" | ...,
          "message": "人话理由",
          "reasons": [...],
          "missing_controls": ["C1", ...],
          "threat_model": "scene-js-sandbox-v1",
          "doc": "docs/沙箱威胁模型.md",
        }
    """
    req = dict(request or {})
    language = _normalize_language(req.get("language") or "")
    env_override = os.environ.get(_ENV_OVERRIDE, "").strip()

    base = {
        "decision": CURRENT_DECISION,
        "threat_model": THREAT_MODEL_VERSION,
        "doc": THREAT_MODEL_DOC,
        "missing_controls": missing_controls(),
    }

    if language in DECLARATIVE_LANGUAGES:
        base.update({
            "allowed": True,
            "code": "OK_DECLARATIVE_JSON",
            "message": "声明式 SceneSpec JSON 允许；必须走 normalizeSceneSpec 严格校验。",
            "reasons": [],
            # 声明式输入不需要 JS 沙箱，P0 缺口与本次请求无关
            "missing_controls": [],
        })
        return base

    if language in JS_LANGUAGES:
        reasons = [
            "任意 JS / Three.js 执行尚未通过威胁模型准入（当前 NO-GO）",
            "沙箱缺 P0 控制：%s" % "、".join(missing_controls()),
            "宿主页面禁止 eval / new Function；不得把当前 JSON 适配器称为安全沙箱",
        ]
        if env_override:
            reasons.append("环境变量 %s 不生效：安全决策不能由运行期开关绕过" % _ENV_OVERRIDE)
            logger.warning("[scene_sandbox_policy] 忽略 %s=%r", _ENV_OVERRIDE, env_override)
        base.update({
            "allowed": False,
            "code": "SCENE_JS_SANDBOX_NOT_CERTIFIED",
            "message": "拒绝执行：请改用 SceneSpec JSON，或等待 T1.2 沙箱通过准入。",
            "reasons": reasons,
        })
        return base

    base.update({
        "allowed": False,
        "code": "UNSUPPORTED_SCENE_LANGUAGE",
        "message": "未知的场景输入语言；只允许声明式 SceneSpec JSON。",
        "reasons": ["language=%r 不在允许列表（json/scene-spec）" % (language or "<空>")],
    })
    return base


def status() -> Dict[str, Any]:
    """供诊断 / 文档 / 测试读取的一页状态（不含用户输入）。"""
    return {
        "threat_model": THREAT_MODEL_VERSION,
        "doc": THREAT_MODEL_DOC,
        "decision": CURRENT_DECISION,
        "arbitrary_js_allowed": ARBITRARY_JS_ALLOWED,
        "p0_controls": controls(),
        "missing_controls": missing_controls(),
        "env_override_ignored": _ENV_OVERRIDE,
        "declarative_languages": list(DECLARATIVE_LANGUAGES),
        "js_languages": list(JS_LANGUAGES),
    }
