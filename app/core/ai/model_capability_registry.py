# -*- coding: utf-8 -*-
"""统一模型能力注册表（T2.1 · 2026-12-19）。

## 解决什么问题

项目里「模型能干什么」此前散在四张互不相识的表里：

* `ai/provider_caps.py` —— 云端视频渠道（Kling / DashScope / Seedance / CogVideo）的
  能力位、时长、分辨率、单价；
* `neural/video_gen.py::VIDEO_MODELS` —— 本地视频模型（SVD / Wan）的 modes / 显存 / 体积；
* `neural/diffsynth_image.py::IMAGE_MODELS` 与 `neural/diffusers_image.py::DIFFUSERS_IMAGE_MODELS`
  —— 同一批本地图像模型的双栈登记；
* `neural/local_family_catalog.py::LOCAL_FAMILY_MODELS` —— 只登记下载源、尚无执行入口的族。

调用方想知道「本地有没有能跑 i2v 且已下载的模型」时，只能分别 import 四个模块再自己拼。
本模块把它们**合并成一张只读表**，并给出一致的查询 / 过滤 / 自检口径。

## 纪律（与 provider_caps / local_models_view 一致）

1. **只读聚合，不另造真源**：每条记录的字段都来自原注册表；本模块不修改它们。
2. **不自动下载、不探测网络**：本地可用性只用引擎的 `is_downloaded()`（文件系统探测）。
3. **诚实未知**：没有版本号就写 `version=""` + `version_source="unknown"`；
   没有权重探测的族写 `installed=None`（不是 False，False 会假装「确认没下载」）。
4. **纯 stdlib 顶层**：重引擎一律函数内惰性 import；单测 / 画布 HTTP 线程可安全调用。
5. **不做最终路由**：这里只回答「哪些模型满足条件」，最终选谁仍由
   `provider_caps.resolve_order` / 执行规划器决定。

## 记录结构

```python
{
  "id": "local:video:wan21-t2v-1.3b",       # 命名空间稳定 id
  "asset_id": "local:video:wan21-t2v-1.3b", # T2.3 资产记忆沿用的身份
  "raw_id": "wan21-t2v-1.3b",               # 原注册表 id
  "kind": "local_model" | "cloud_provider" | "local_family" | "local_placeholder",
  "capability": "video" | "image",
  "runtime": "local" | "cloud",
  "label": "…",
  "modes": ["t2v", "i2v", …],
  "constraints": {…},                        # 时长/分辨率/显存/体积等（缺省不写）
  "availability": {
      "installed": True | False | None,
      "verified": "verified" | "unverified" | "blocked" | "",
      "license": "…",
      "dir": "…",                            # 仅本地模型
      "engines": ["video_gen"],              # 承载引擎
      "source": "video_gen",                 # 字段来源
      "wired": True | False | None,          # 是否真有可调用客户端；None=未评估
  },
  "version": "",                             # 未知就不编
  "version_source": "unknown",
  "notes": ["…"],
}
```
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("AI短剧编辑器.core.ai.model_capability_registry")

SCHEMA_VERSION = 1

RUNTIME_LOCAL = "local"
RUNTIME_CLOUD = "cloud"

CAP_IMAGE = "image"
CAP_VIDEO = "video"

KIND_LOCAL_MODEL = "local_model"
KIND_CLOUD_PROVIDER = "cloud_provider"
KIND_LOCAL_FAMILY = "local_family"
KIND_LOCAL_PLACEHOLDER = "local_placeholder"

#: 允许出现的 mode（与 provider_caps / 各模型注册表的 modes 字段对齐）
KNOWN_MODES: Tuple[str, ...] = (
    "t2i", "i2i", "t2v", "i2v",
    "first_last_frame", "edit_video", "lip_sync",
)

MODE_LABELS: Dict[str, str] = {
    "t2i": "文生图",
    "i2i": "图生图",
    "t2v": "文生视频",
    "i2v": "图生视频",
    "first_last_frame": "首尾帧",
    "edit_video": "指令式编辑",
    "lip_sync": "口型同步",
}

#: provider_caps 的能力位 → 本表的 mode
_PROVIDER_MODE_BITS: Tuple[Tuple[str, str], ...] = (
    ("text_to_video", "t2v"),
    ("image_to_video", "i2v"),
    ("first_last_frame", "first_last_frame"),
    ("edit_video", "edit_video"),
    ("lip_sync", "lip_sync"),
)

_VERIFIED_STATES = ("verified", "unverified", "blocked", "")

#: 云端渠道 → 客户端模块（任一存在即视为「已接线」）。
#: 2026-12-19 实测：seedance / cogvideo 的客户端模块在本仓库**不存在**，
#: `video_generation_client` 加载失败后会静默顺延到下一渠道。能力表必须把这件事
#: 说出来（「已接线」/「未接线」），否则四家云端长得一样，用户看不出谁真能跑。
_CLOUD_CLIENT_MODULES: Dict[str, Tuple[str, ...]] = {
    "kling": ("app.core.canvas_aigc",),
    "dashscope": ("app.core.ai.dashscope_video",),
    "seedance": ("app.core.ai.byted_seedance", "app.core.ai.byted_seedance_client"),
    "cogvideo": ("app.core.ai.cogvideo_client",),
}


# ═══════════════════════════════════════════════════════════
# 小工具
# ═══════════════════════════════════════════════════════════


def _as_float(value: Any) -> Optional[float]:
    """把注册表里的数字字段转 float；非法/缺失返回 None（不编 0）。"""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> Optional[int]:
    f = _as_float(value)
    return int(f) if f is not None else None


def _modes_from_provider(caps: Dict[str, Any]) -> List[str]:
    return [mode for bit, mode in _PROVIDER_MODE_BITS if bool(caps.get(bit))]


def _verification_map() -> Dict[str, str]:
    """族 → 三态验证（model_family 不可用则空表，不猜）。"""
    try:
        from app.core.neural import model_family as MF

        return {s.family: s.verification for s in MF.families()}
    except Exception:
        logger.debug("[model_capability_registry] model_family 不可用", exc_info=True)
        return {}


def _family_of(model_id: str, capability: str) -> str:
    if capability == CAP_IMAGE:
        return "sdxl" if "sdxl" in model_id else "sd15"
    return "svd" if model_id.startswith("svd") else ("wan" if "wan" in model_id else "")


def _module_available(name: str) -> bool:
    """模块能否被找到（只查 spec，不 import；异常一律当作不可用）。"""
    try:
        import importlib.util

        return importlib.util.find_spec(name) is not None
    except Exception:
        logger.debug("[model_capability_registry] 探测模块 %s 失败", name, exc_info=True)
        return False


def _provider_wired(pid: str) -> Optional[bool]:
    """云端渠道是否真有客户端代码：未登记的渠道返回 None（不猜）。"""
    modules = _CLOUD_CLIENT_MODULES.get(pid)
    if not modules:
        return None
    return any(_module_available(m) for m in modules)


def _record(
    *,
    namespace: str,
    raw_id: str,
    kind: str,
    capability: str,
    runtime: str,
    label: str,
    modes: Sequence[str],
    constraints: Optional[Dict[str, Any]] = None,
    installed: Optional[bool] = None,
    verified: str = "",
    license: str = "",
    directory: str = "",
    engines: Optional[Sequence[str]] = None,
    source: str = "",
    version: str = "",
    version_source: str = "unknown",
    wired: Optional[bool] = None,
    notes: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """组装一条规范记录（唯一入口，避免各处字段漂移）。"""
    full_id = "%s:%s" % (namespace, raw_id)
    return {
        "id": full_id,
        "asset_id": full_id,
        "raw_id": raw_id,
        "kind": kind,
        "capability": capability,
        "runtime": runtime,
        "label": label or raw_id,
        "modes": [m for m in modes if m],
        "constraints": dict(constraints or {}),
        "availability": {
            "installed": installed,
            "verified": verified,
            "license": license,
            "dir": directory,
            "engines": list(engines or []),
            "source": source,
            # 是否真有可调用的客户端/执行入口；None = 未评估（不猜）
            "wired": wired,
        },
        "version": version,
        "version_source": version_source,
        "notes": list(notes or []),
    }


# ═══════════════════════════════════════════════════════════
# 四类来源
# ═══════════════════════════════════════════════════════════


def _cloud_provider_records(verification: Dict[str, str]) -> List[Dict[str, Any]]:
    """云端视频渠道（provider_caps）。`local` 单独作为本地占位条目处理。"""
    out: List[Dict[str, Any]] = []
    try:
        from app.core.ai import provider_caps as PC
    except Exception:
        logger.debug("[model_capability_registry] provider_caps 不可用", exc_info=True)
        return out

    for pid, caps in PC.PROVIDER_CAPS.items():
        if pid == PC.LOCAL_PROVIDER_ID:
            continue
        modes = _modes_from_provider(caps)
        wired = _provider_wired(pid)
        notes = ["云端渠道；实际可用性取决于 Key / 网络，不能只看本表"]
        if wired is False:
            notes.append("当前仓库未找到该渠道的客户端模块：路由会跳过，不会真的调用")
        out.append(_record(
            namespace="provider",
            raw_id=pid,
            kind=KIND_CLOUD_PROVIDER,
            capability=CAP_VIDEO,
            runtime=RUNTIME_CLOUD,
            label=str(caps.get("name") or pid),
            modes=modes,
            constraints={
                "max_duration_s": _as_float(caps.get("max_duration")),
                "resolutions": list(caps.get("resolutions") or []),
                "quality_tier": _as_int(caps.get("quality_tier")),
                "price_per_clip": _as_float(caps.get("price_per_clip")),
            },
            installed=None,  # 云端没有「本地安装」概念
            verified="",
            license="",
            engines=["provider_caps"],
            source="provider_caps",
            wired=wired,
            notes=notes,
        ))
    # 云端按 quality_tier 降序（同 tier 按 id，保证稳定）
    out.sort(key=lambda r: (-(r["constraints"].get("quality_tier") or 0), r["raw_id"]))
    return out


def _local_placeholder_record() -> Optional[Dict[str, Any]]:
    """provider_caps 里的 `local` 是 FFmpeg 色块占位，不是真模型。"""
    try:
        from app.core.ai import provider_caps as PC

        caps = PC.PROVIDER_CAPS.get(PC.LOCAL_PROVIDER_ID) or {}
    except Exception:
        logger.debug("[model_capability_registry] provider_caps.local 不可用", exc_info=True)
        return None
    return _record(
        namespace="local",
        raw_id=PC.LOCAL_PROVIDER_ID,
        kind=KIND_LOCAL_PLACEHOLDER,
        capability=CAP_VIDEO,
        runtime=RUNTIME_LOCAL,
        label=str(caps.get("name") or "本地占位生成"),
        modes=_modes_from_provider(caps),
        constraints={
            "max_duration_s": _as_float(caps.get("max_duration")),
            "resolutions": list(caps.get("resolutions") or []),
            "quality_tier": _as_int(caps.get("quality_tier")),
            "price_per_clip": _as_float(caps.get("price_per_clip")),
        },
        installed=True,
        verified="unverified",
        engines=["provider_caps"],
        source="provider_caps",
        wired=True,
        notes=["FFmpeg 色块占位；可离线兜底，但不是真生成模型，不能冒充画质"],
    )


def _local_video_records(verification: Dict[str, str]) -> List[Dict[str, Any]]:
    """本地视频模型（video_gen.VIDEO_MODELS）。"""
    out: List[Dict[str, Any]] = []
    try:
        from app.core.neural import video_gen as VG
    except Exception:
        logger.debug("[model_capability_registry] video_gen 不可用", exc_info=True)
        return out

    for mid, spec in VG.VIDEO_MODELS.items():
        try:
            installed = bool(VG.VideoGenEngine.is_downloaded(mid))
        except Exception:
            logger.debug("[model_capability_registry] 探测 %s 失败", mid, exc_info=True)
            installed = None
        try:
            directory = VG.VideoGenEngine.local_dir(mid)
        except Exception:
            directory = ""
        family = _family_of(mid, CAP_VIDEO)
        modes = list(spec.get("modes") or [])
        notes = [str(spec.get("note") or "")] if spec.get("note") else []
        if spec.get("base_model"):
            notes.append("基模：%s" % spec["base_model"])
        if spec.get("lora"):
            notes.append("LoRA：%s" % spec["lora"])
        out.append(_record(
            namespace="local:video",
            raw_id=mid,
            kind=KIND_LOCAL_MODEL,
            capability=CAP_VIDEO,
            runtime=RUNTIME_LOCAL,
            label=str(spec.get("label") or mid),
            modes=modes,
            constraints={
                "family": family,
                "params": spec.get("params"),
                "repo": spec.get("repo"),
                "pipeline": spec.get("pipeline"),
                "download_gb": _as_float(spec.get("subset_gb")),
                "full_repo_gb": _as_float(spec.get("full_repo_gb")),
                "vram_gb": _as_float(spec.get("vram_gb")),
                "ram_gb": _as_float(spec.get("ram_gb")),
            },
            installed=installed,
            verified=verification.get(family, ""),
            license=str(spec.get("license") or ""),
            directory=directory,
            engines=["video_gen"],
            source="video_gen",
            version=str(spec.get("version") or ""),
            version_source="registry" if spec.get("version") else "unknown",
            wired=True,
            notes=notes,
        ))
    out.sort(key=lambda r: r["raw_id"])
    return out


def _image_engine_rows() -> List[Tuple[str, Dict[str, Any], Optional[bool], str]]:
    """收集两个图像栈：(engine_id, row, installed, dir)。异常只少列不崩。

    探测异常时 `installed=None`（未探测），不能写成 False —— False 会假装
    「确认没下载」，与实际状态（探测失败）不符。
    """
    rows: List[Tuple[str, Dict[str, Any], Optional[bool], str]] = []
    try:
        from app.core.neural import diffsynth_image as DS

        for m in DS.available_models():
            mid = str(m.get("id") or "")
            if not mid:
                continue
            try:
                installed: Optional[bool] = bool(DS.DiffsynthImageEngine.is_downloaded(mid))
                directory = DS.DiffsynthImageEngine.local_dir(mid)
            except Exception:
                logger.debug("[model_capability_registry] 探测 diffsynth %s 失败", mid, exc_info=True)
                installed, directory = None, ""
            rows.append(("diffsynth_image", m, installed, directory))
    except Exception:
        logger.debug("[model_capability_registry] diffsynth_image 不可用", exc_info=True)
    try:
        from app.core.neural import diffusers_image as DI

        for m in DI.available_models():
            mid = str(m.get("id") or "")
            if not mid:
                continue
            try:
                installed = bool(DI.DiffusersImageEngine.is_downloaded(mid))
                directory = DI.DiffusersImageEngine.local_dir(mid)
            except Exception:
                logger.debug("[model_capability_registry] 探测 diffusers %s 失败", mid, exc_info=True)
                installed, directory = None, ""
            rows.append(("diffusers_image", m, installed, directory))
    except Exception:
        logger.debug("[model_capability_registry] diffusers_image 不可用", exc_info=True)
    return rows


def _local_image_records(verification: Dict[str, str]) -> List[Dict[str, Any]]:
    """本地图像模型（diffsynth + diffusers 双栈按 id 合并）。"""
    merged: Dict[str, Dict[str, Any]] = {}
    for engine, row, installed, directory in _image_engine_rows():
        mid = str(row.get("id") or "")
        if not mid:
            continue
        rec = merged.get(mid)
        if rec is None:
            family = _family_of(mid, CAP_IMAGE)
            rec = _record(
                namespace="local:image",
                raw_id=mid,
                kind=KIND_LOCAL_MODEL,
                capability=CAP_IMAGE,
                runtime=RUNTIME_LOCAL,
                label=str(row.get("label") or mid),
                modes=list(row.get("modes") or []),
                constraints={
                    "family": family,
                    "params": row.get("params"),
                    "download_gb": _as_float(row.get("download_gb") or row.get("size_gb")),
                    "vram_gb": _as_float(row.get("vram_gb")),
                    "ram_gb": _as_float(row.get("ram_gb")),
                    "native_size": _as_int(row.get("native_size")),
                },
                installed=installed,
                verified=verification.get(family, ""),
                license=str(row.get("license") or ""),
                directory=directory,
                engines=[engine],
                source=engine,
                version=str(row.get("version") or ""),
                version_source="registry" if row.get("version") else "unknown",
                wired=True,
                notes=[str(row.get("note") or "")] if row.get("note") else [],
            )
            merged[mid] = rec
            continue

        # 同一 id 的第二条栈：合并 modes / engines，已下载取并集
        for mode in row.get("modes") or []:
            if mode not in rec["modes"]:
                rec["modes"].append(mode)
        if engine not in rec["availability"]["engines"]:
            rec["availability"]["engines"].append(engine)
        was_installed = rec["availability"]["installed"] is True
        states = [rec["availability"]["installed"], installed]
        if any(state is True for state in states):
            rec["availability"]["installed"] = True
        elif any(state is None for state in states):
            rec["availability"]["installed"] = None
        else:
            rec["availability"]["installed"] = False
        # 目录必须跟「真正已下载」的那条栈走；不要留下另一栈的预测路径
        if installed and not was_installed and directory:
            rec["availability"]["dir"] = directory
        elif not rec["availability"]["dir"] and directory:
            rec["availability"]["dir"] = directory
        if rec["version_source"] == "unknown" and row.get("version"):
            rec["version"] = str(row["version"])
            rec["version_source"] = "registry"

    out = sorted(merged.values(), key=lambda r: r["raw_id"])
    return out


def _local_family_records(verification: Dict[str, str]) -> List[Dict[str, Any]]:
    """只登记下载源、尚无执行入口的族（local_family_catalog）。"""
    out: List[Dict[str, Any]] = []
    try:
        from app.core.neural import local_family_catalog as LFC
    except Exception:
        logger.debug("[model_capability_registry] local_family_catalog 不可用", exc_info=True)
        return out

    for mid, spec in LFC.LOCAL_FAMILY_MODELS.items():
        family = str(spec.get("kind") or "")
        notes = [str(spec.get("note") or "")] if spec.get("note") else []
        notes.append("只有下载源登记，未接执行入口；installed=None 表示未探测")
        out.append(_record(
            namespace="family",
            raw_id=mid,
            kind=KIND_LOCAL_FAMILY,
            capability=CAP_VIDEO,
            runtime=RUNTIME_LOCAL,
            label=str(spec.get("label") or mid),
            modes=list(spec.get("modes") or []),
            constraints={
                "family": family,
                "repo": spec.get("repo"),
                "pipeline": spec.get("pipeline"),
                "download_gb": _as_float(spec.get("subset_gb")),
                "full_repo_gb": _as_float(spec.get("full_repo_gb")),
                "vram_gb": _as_float(spec.get("vram_gb")),
                "ram_gb": _as_float(spec.get("ram_gb")),
                "pull": bool(spec.get("pull")),
            },
            installed=None,
            verified=verification.get(family, ""),
            license=str(spec.get("license") or ""),
            engines=[],
            source="local_family_catalog",
            wired=False,
            notes=notes,
        ))
    out.sort(key=lambda r: r["raw_id"])
    return out


# ═══════════════════════════════════════════════════════════
# 对外 API
# ═══════════════════════════════════════════════════════════


def collect_models() -> List[Dict[str, Any]]:
    """全量规范记录（本地模型 → 本地族 → 云端渠道 → 本地占位）。

    顺序刻意本地优先：回答「不出域能跑什么」时，自然先看到本机资产。
    本函数只读注册表 + 文件系统探测，不下载、不联网。
    """
    vmap = _verification_map()
    rows: List[Dict[str, Any]] = []
    rows.extend(_local_image_records(vmap))
    rows.extend(_local_video_records(vmap))
    rows.extend(_local_family_records(vmap))
    rows.extend(_cloud_provider_records(vmap))
    placeholder = _local_placeholder_record()
    if placeholder is not None:
        rows.append(placeholder)
    return rows


def resolve_model_id(model_id: str) -> List[str]:
    """把「命名空间 id / 原注册表 id」解析成候选规范 id 列表。

    * 原 id 若只对应一条记录 → 返回那一条；
    * 原 id 有歧义（未来 image/video 重名）→ 返回全部候选，由调用方决定；
    * 未知 → 空列表（不抛异常）。
    """
    wanted = str(model_id or "").strip()
    if not wanted:
        return []
    rows = collect_models()
    exact = [r["id"] for r in rows if r["id"] == wanted]
    if exact:
        return exact
    return [r["id"] for r in rows if r["raw_id"] == wanted]


def get_model(model_id: str) -> Optional[Dict[str, Any]]:
    """按 id 取一条记录；原 id 有歧义或未知时返回 None（请用 resolve_model_id）。"""
    ids = resolve_model_id(model_id)
    if not ids:
        return None
    if len(ids) > 1:
        logger.info("[model_capability_registry] id 有歧义：%s → %s", model_id, ids)
        return None
    target = ids[0]
    for rec in collect_models():
        if rec["id"] == target:
            return rec
    return None


def supports(
    model_id: str,
    *,
    mode: str = "",
    max_duration_s: Optional[float] = None,
    resolution: str = "",
    require_installed: bool = False,
) -> Tuple[bool, List[str]]:
    """检查一条记录是否满足请求。返回 (ok, 人话理由列表)。"""
    rec = get_model(model_id)
    if rec is None:
        return False, ["未登记（id 未知或有歧义）"]
    reasons: List[str] = []

    if mode and mode not in rec["modes"]:
        label = MODE_LABELS.get(mode, mode)
        reasons.append("不支持%s（%s）" % (label, mode))

    limit = _as_float(rec["constraints"].get("max_duration_s"))
    if max_duration_s is not None and limit is not None:
        if float(max_duration_s) > limit:
            reasons.append("超时长（请求 %gs > 上限 %gs）" % (max_duration_s, limit))

    res_list = rec["constraints"].get("resolutions") or []
    if resolution and res_list and "*" not in res_list:
        if resolution not in res_list:
            reasons.append("不支持分辨率 %s（支持：%s）" % (resolution, "/".join(res_list)))

    installed = rec["availability"].get("installed")
    if require_installed and installed is not True:
        if installed is None:
            reasons.append("本地权重未探测（不能当作已下载）")
        else:
            reasons.append("本地权重不在盘")

    return (not reasons), reasons


def select_models(
    *,
    mode: str = "",
    capability: str = "",
    runtime: str = "",
    require_installed: bool = False,
    max_duration_s: Optional[float] = None,
    resolution: str = "",
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """按条件筛选记录（**不是最终路由**，只回答「谁满足」）。

    Returns::

        {"kept": [record...], "dropped": [{"id": ..., "reasons": [...]}, ...]}
    """
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    for rec in collect_models():
        if capability and rec["capability"] != capability:
            continue
        if runtime and rec["runtime"] != runtime:
            continue
        ok, reasons = _supports_record(
            rec,
            mode=mode,
            max_duration_s=max_duration_s,
            resolution=resolution,
            require_installed=require_installed,
        )
        if ok:
            kept.append(rec)
        else:
            dropped.append({"id": rec["id"], "reasons": reasons})
    if limit is not None and limit >= 0:
        kept = kept[:limit]
    return {"kept": kept, "dropped": dropped}


def _supports_record(
    rec: Dict[str, Any],
    *,
    mode: str,
    max_duration_s: Optional[float],
    resolution: str,
    require_installed: bool,
) -> Tuple[bool, List[str]]:
    """supports() 的纯记录版本（避免 select 时重复 collect）。"""
    reasons: List[str] = []
    if mode and mode not in rec["modes"]:
        label = MODE_LABELS.get(mode, mode)
        reasons.append("不支持%s（%s）" % (label, mode))
    limit = _as_float(rec["constraints"].get("max_duration_s"))
    if max_duration_s is not None and limit is not None and float(max_duration_s) > limit:
        reasons.append("超时长（请求 %gs > 上限 %gs）" % (max_duration_s, limit))
    res_list = rec["constraints"].get("resolutions") or []
    if resolution and res_list and "*" not in res_list and resolution not in res_list:
        reasons.append("不支持分辨率 %s（支持：%s）" % (resolution, "/".join(res_list)))
    installed = rec["availability"].get("installed")
    if require_installed and installed is not True:
        reasons.append("本地权重未探测" if installed is None else "本地权重不在盘")
    return (not reasons), reasons


def matrix() -> Dict[str, Any]:
    """一页统计：总量 / 运行时 / 能力 / mode / 本地已下载 / 已验证。"""
    return _matrix_of(collect_models())


def _matrix_of(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """matrix() 的纯记录版本（snapshot 只 collect 一次）。"""
    by_runtime: Dict[str, int] = {}
    by_capability: Dict[str, int] = {}
    by_mode: Dict[str, int] = {}
    installed_local = 0
    verified = 0
    for rec in rows:
        by_runtime[rec["runtime"]] = by_runtime.get(rec["runtime"], 0) + 1
        by_capability[rec["capability"]] = by_capability.get(rec["capability"], 0) + 1
        for mode in rec["modes"]:
            by_mode[mode] = by_mode.get(mode, 0) + 1
        if rec["runtime"] == RUNTIME_LOCAL and rec["availability"].get("installed") is True:
            installed_local += 1
        if rec["availability"].get("verified") == "verified":
            verified += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "total": len(rows),
        "by_runtime": by_runtime,
        "by_capability": by_capability,
        "by_mode": by_mode,
        "installed_local": installed_local,
        "verified": verified,
    }


def violations() -> List[str]:
    """自检：重复 id / 空 modes / 非法值域 / 声明已下载但目录不存在。"""
    return _violations_of(collect_models())


def _violations_of(rows: List[Dict[str, Any]]) -> List[str]:
    """violations() 的纯记录版本（snapshot 只 collect 一次）。"""
    out: List[str] = []
    seen: Dict[str, int] = {}
    for rec in rows:
        rid = str(rec.get("id") or "")
        seen[rid] = seen.get(rid, 0) + 1
        if not rid:
            out.append("存在空 id 的记录")
            continue
        if rec.get("asset_id") != rid:
            out.append("%s: asset_id 与 id 不一致" % rid)
        if rec.get("runtime") not in (RUNTIME_LOCAL, RUNTIME_CLOUD):
            out.append("%s: runtime=%r 非法" % (rid, rec.get("runtime")))
        if rec.get("capability") not in (CAP_IMAGE, CAP_VIDEO):
            out.append("%s: capability=%r 非法" % (rid, rec.get("capability")))
        if not rec.get("modes"):
            out.append("%s: modes 为空（生成模型不能什么都不支持）" % rid)
        bad_modes = [m for m in rec.get("modes") or [] if m not in KNOWN_MODES]
        if bad_modes:
            out.append("%s: 未知 mode %s" % (rid, bad_modes))
        ver = (rec.get("availability") or {}).get("verified")
        if ver not in _VERIFIED_STATES:
            out.append("%s: verified=%r 不在三态值域" % (rid, ver))
        availability = rec.get("availability") or {}
        if availability.get("installed") is True and availability.get("dir"):
            if not os.path.isdir(str(availability["dir"])):
                out.append("%s: 声明已下载但目录不存在：%s" % (rid, availability["dir"]))
        if rec.get("kind") == KIND_CLOUD_PROVIDER and availability.get("installed") is not None:
            out.append("%s: 云端渠道不应有本地 installed 值" % rid)
        if rec.get("kind") == KIND_LOCAL_FAMILY and availability.get("installed") is not None:
            out.append("%s: 无执行入口的族应 installed=None" % rid)
    for rid, n in seen.items():
        if n > 1:
            out.append("重复 id：%s 出现 %d 次" % (rid, n))
    return out


def snapshot() -> Dict[str, Any]:
    """一次 collect 出完整只读快照（画布能力表 / E1 端点用）。

    只读聚合：不下载、不联网、不做最终路由。`mode_labels` 一并下发，
    避免前端再抄一份中文标签（抄了就会漂移）。
    """
    rows = collect_models()
    return {
        "schema_version": SCHEMA_VERSION,
        "matrix": _matrix_of(rows),
        "models": rows,
        "violations": _violations_of(rows),
        "mode_labels": dict(MODE_LABELS),
    }


def describe() -> str:
    """人类可读的一页账（日志 / 诊断 / CLI 用）。"""
    m = matrix()
    lines = [
        "模型能力注册表：%d 条 ｜ runtime %s ｜ capability %s"
        % (m["total"], m["by_runtime"], m["by_capability"]),
        "本地已下载 %d 条 ｜ 已验证 %d 条 ｜ mode %s"
        % (m["installed_local"], m["verified"], m["by_mode"]),
    ]
    for rec in collect_models():
        avail = rec["availability"]
        state = {
            True: "已下载",
            False: "未下载",
            None: "未探测",
        }.get(avail.get("installed"), "?")
        ver = avail.get("verified") or "未验证"
        modes = "/".join(rec["modes"]) or "—"
        lines.append("  · %-34s %-8s %-4s %s"
                     % (rec["id"], state, ver, modes))
    bad = violations()
    lines.append("违约 %d 条" % len(bad))
    for item in bad:
        lines.append("  ✗ %s" % item)
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover - CLI
    print(describe())  # stability-gate: allow-print（__main__ CLI 输出给人看）
