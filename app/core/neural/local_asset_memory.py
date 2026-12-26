# -*- coding: utf-8 -*-
"""本地模型 / 资产版本记忆（T2.3 · 2026-12-19）。

## 解决什么问题

`local_models_view` 每次现场探测「在不在盘」，但**不记得上次是什么样**：

* 用户换了模型版本 / 手动替换了权重，界面只显示「已下载」，看不出变过；
* 两个并行会话 / 两次启动之间，没人能回答「上次这台机器上有哪些资产」；
* 3D 场景的 `assetVersion` 已经随 SceneSpec 走，但**本地执行资产**（生成模型族）
  还没有一份跨会话的版本账。

本模块把 T2.1 注册表里的本地条目落盘成一份**只读快照 + 对账结果**：
记录 asset id、版本（未知就写 unknown）、安装态、验证态、目录指纹、首次/最近出现时间。
下次启动或手动刷新时，能明确报出「新增 / 消失 / 变化」。

## 诚实边界（红线）

1. **不下载、不联网**：只读注册表 + 文件系统元数据；
2. **指纹是元数据指纹**（相对路径 + 大小 + mtime），不是内容哈希。
   它用于发现「文件变过」，不能证明「内容等于某个官方版本」；
3. **不知道版本就写 `version=""` / `version_source="unknown"`**，不按仓库名猜版本；
4. **没有权重探测的族写 `installed=None`**，不冒充「确认没下载」；
5. 写盘失败如实返回 `saved=False`，不假装记住；
6. 损坏的记忆文件按空账启动并告警，不阻断主流程。

## 存储

默认 `data/local_asset_memory.json`（已在 .gitignore），可用
`SHIGUANG_ASSET_MEMORY_PATH` 指向其他路径（测试隔离用）。
原子写：临时文件 + `os.replace`。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("AI短剧编辑器.core.neural.local_asset_memory")

SCHEMA_VERSION = 1
GENERATOR = "local_asset_memory/%d" % SCHEMA_VERSION

#: 指纹最多统计的文件数（防止异常大的缓存目录把一次刷新拖死）
MAX_FINGERPRINT_FILES = 20000

#: 参与「变化」判定的字段
_CHANGE_FIELDS: Tuple[str, ...] = (
    "installed", "fingerprint", "version", "verified", "dir", "size_bytes", "modes",
)

_APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))  # app/core/neural → app → 仓库根
_DEFAULT_PATH = os.path.join(_APP_ROOT, "data", "local_asset_memory.json")

_lock = threading.RLock()


# ═══════════════════════════════════════════════════════════
# 路径与读写
# ═══════════════════════════════════════════════════════════


def resolve_path(path: str = "") -> str:
    """记忆文件路径：显式参数 > 环境变量 > 默认 data/。"""
    return str(path or os.environ.get("SHIGUANG_ASSET_MEMORY_PATH") or _DEFAULT_PATH)


def empty_memory() -> Dict[str, Any]:
    return {"schema": SCHEMA_VERSION, "generator": GENERATOR, "saved_at": 0.0,
            "assets": {}, "warnings": []}


def load_memory(path: str = "") -> Dict[str, Any]:
    """读取记忆；缺失 / 损坏 / 版本不符 → 空账（不抛异常）。"""
    target = resolve_path(path)
    try:
        if not os.path.isfile(target):
            return empty_memory()
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        logger.warning("[local_asset_memory] 读取失败，按空账启动：%s", target, exc_info=True)
        return empty_memory()

    if not isinstance(data, dict):
        logger.warning("[local_asset_memory] 文件不是对象，按空账启动：%s", target)
        return empty_memory()
    try:
        schema = int(data.get("schema") or 0)
    except (TypeError, ValueError):
        schema = 0
    if schema != SCHEMA_VERSION:
        logger.warning("[local_asset_memory] schema=%r 非 %d，按空账启动：%s",
                       data.get("schema"), SCHEMA_VERSION, target)
        return empty_memory()
    assets = data.get("assets")
    if not isinstance(assets, dict):
        logger.warning("[local_asset_memory] assets 不是对象，按空账启动：%s", target)
        return empty_memory()

    # 只保留结构完整的条目；坏条目丢弃并留一条警告
    clean: Dict[str, Any] = {}
    warnings = list(data.get("warnings") or []) if isinstance(data.get("warnings"), list) else []
    for asset_id, item in assets.items():
        if isinstance(item, dict) and str(item.get("asset_id") or "") == str(asset_id):
            clean[str(asset_id)] = item
        else:
            warnings.append("丢弃结构不完整的记忆条目：%r" % (asset_id,))
    return {
        "schema": SCHEMA_VERSION,
        "generator": str(data.get("generator") or GENERATOR),
        "saved_at": float(data.get("saved_at") or 0.0),
        "assets": clean,
        "warnings": warnings,
    }


def save_memory(memory: Dict[str, Any], path: str = "") -> bool:
    """原子写入；失败返回 False（不抛异常）。"""
    target = resolve_path(path)
    payload = dict(memory or {})
    payload["schema"] = SCHEMA_VERSION
    payload["generator"] = GENERATOR
    try:
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, target)
        return True
    except Exception:
        logger.warning("[local_asset_memory] 写入失败（不影响主流程）：%s", target, exc_info=True)
        try:
            if os.path.exists(target + ".tmp"):
                os.remove(target + ".tmp")
        except OSError:
            logger.debug("[local_asset_memory] 清理临时文件失败", exc_info=True)
        return False


# ═══════════════════════════════════════════════════════════
# 指纹（元数据，不是内容哈希）
# ═══════════════════════════════════════════════════════════


def fingerprint_dir(directory: str) -> Dict[str, Any]:
    """目录元数据指纹：相对路径 + 大小 + mtime 的 SHA-256。

    Returns::

        {"fingerprint": "sha256:...", "size_bytes": n, "file_count": n,
         "newest_mtime_ns": n, "truncated": bool}
    """
    result: Dict[str, Any] = {
        "fingerprint": "", "size_bytes": 0, "file_count": 0,
        "newest_mtime_ns": 0, "truncated": False,
    }
    if not directory or not os.path.isdir(directory):
        return result

    digest = hashlib.sha256()
    total = 0
    count = 0
    newest = 0
    truncated = False
    try:
        for root, dirs, files in os.walk(directory):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(root, name)
                try:
                    st = os.stat(full)
                except OSError:
                    logger.debug("[local_asset_memory] stat 失败：%s", full, exc_info=True)
                    continue
                if count >= MAX_FINGERPRINT_FILES:
                    truncated = True
                    break
                rel = os.path.relpath(full, directory).replace("\\", "/")
                digest.update(("%s\0%d\0%d\n" % (rel, st.st_size, st.st_mtime_ns)).encode("utf-8"))
                total += int(st.st_size)
                newest = max(newest, int(st.st_mtime_ns))
                count += 1
            if truncated:
                break
    except OSError:
        logger.warning("[local_asset_memory] 遍历目录失败：%s", directory, exc_info=True)
        return result

    result.update({
        "fingerprint": "sha256:" + digest.hexdigest() if count else "",
        "size_bytes": total,
        "file_count": count,
        "newest_mtime_ns": newest,
        "truncated": truncated,
    })
    return result


# ═══════════════════════════════════════════════════════════
# 快照
# ═══════════════════════════════════════════════════════════


def _asset_from_record(
    rec: Dict[str, Any],
    previous: Optional[Dict[str, Any]],
    now: float,
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """把一条 T2.1 记录转成记忆条目；非本地执行资产返回 (None, [])。"""
    if rec.get("runtime") != "local":
        return None, []
    if rec.get("kind") not in ("local_model", "local_family"):
        return None, []

    warnings: List[str] = []
    asset_id = str(rec.get("asset_id") or rec.get("id") or "")
    if not asset_id:
        return None, ["丢弃无 asset_id 的记录"]

    availability = rec.get("availability") or {}
    installed = availability.get("installed")
    directory = str(availability.get("dir") or "")
    fp = {"fingerprint": "", "size_bytes": 0, "file_count": 0,
          "newest_mtime_ns": 0, "truncated": False}
    if installed is True:
        if directory:
            fp = fingerprint_dir(directory)
            if not fp["fingerprint"]:
                warnings.append("%s: 声明已下载但指纹为空（目录不可读？）" % asset_id)
            if fp["truncated"]:
                warnings.append("%s: 文件数超过 %d，指纹只覆盖前 %d 个"
                                % (asset_id, MAX_FINGERPRINT_FILES, MAX_FINGERPRINT_FILES))
        else:
            warnings.append("%s: 声明已下载但没有目录，无法计算指纹" % asset_id)

    prev = previous or {}
    first_seen = float(prev.get("first_seen") or now)
    notes = list(rec.get("notes") or [])
    if installed is None:
        notes.append("未探测本地权重；installed=None 不是「确认没下载」")

    item = {
        "asset_id": asset_id,
        "raw_id": str(rec.get("raw_id") or ""),
        "kind": str(rec.get("kind") or ""),
        "capability": str(rec.get("capability") or ""),
        "label": str(rec.get("label") or asset_id),
        "family": str((rec.get("constraints") or {}).get("family") or ""),
        "version": str(rec.get("version") or ""),
        "version_source": str(rec.get("version_source") or "unknown"),
        "installed": installed,
        "verified": str(availability.get("verified") or ""),
        "license": str(availability.get("license") or ""),
        "repo": str((rec.get("constraints") or {}).get("repo") or ""),
        "engines": list(availability.get("engines") or []),
        "dir": directory,
        "fingerprint": fp["fingerprint"],
        "size_bytes": fp["size_bytes"],
        "file_count": fp["file_count"],
        "newest_mtime_ns": fp["newest_mtime_ns"],
        "modes": list(rec.get("modes") or []),
        "constraints": dict(rec.get("constraints") or {}),
        "first_seen": first_seen,
        "last_seen": now,
        "notes": notes,
    }
    return item, warnings


def build_snapshot(
    records: Sequence[Dict[str, Any]],
    *,
    previous: Optional[Dict[str, Any]] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """由 T2.1 记录构建记忆快照（纯函数；不做 IO）。"""
    stamp = float(now if now is not None else time.time())
    prev_assets = (previous or {}).get("assets") or {}
    assets: Dict[str, Any] = {}
    warnings: List[str] = []
    for rec in records or []:
        asset_id = str(rec.get("asset_id") or "")
        item, item_warnings = _asset_from_record(rec, prev_assets.get(asset_id), stamp)
        warnings.extend(item_warnings)
        if item is not None:
            assets[item["asset_id"]] = item
    return {
        "schema": SCHEMA_VERSION,
        "generator": GENERATOR,
        "saved_at": stamp,
        "assets": assets,
        "warnings": warnings,
    }


# ═══════════════════════════════════════════════════════════
# 对账
# ═══════════════════════════════════════════════════════════


def _same(a: Any, b: Any) -> bool:
    return json.dumps(a, ensure_ascii=False, sort_keys=True) == \
        json.dumps(b, ensure_ascii=False, sort_keys=True)


def compare(current: Dict[str, Any], previous: Dict[str, Any]) -> Dict[str, Any]:
    """比较两份 assets 字典；返回新增 / 消失 / 变化 / 未变。"""
    cur = current or {}
    prev = previous or {}
    cur_ids = set(cur)
    prev_ids = set(prev)
    added = sorted(cur_ids - prev_ids)
    removed = sorted(prev_ids - cur_ids)
    changed: List[Dict[str, Any]] = []
    unchanged: List[str] = []
    for asset_id in sorted(cur_ids & prev_ids):
        fields = [
            name for name in _CHANGE_FIELDS
            if not _same(cur[asset_id].get(name), prev[asset_id].get(name))
        ]
        if fields:
            changed.append({"id": asset_id, "fields": fields})
        else:
            unchanged.append(asset_id)
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
        "counts": {
            "current": len(cur),
            "previous": len(prev),
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "unchanged": len(unchanged),
        },
    }


def _current_records() -> List[Dict[str, Any]]:
    from app.core.ai import model_capability_registry as MCR

    return MCR.collect_models()


def refresh(
    path: str = "",
    *,
    records: Optional[Sequence[Dict[str, Any]]] = None,
    dry_run: bool = False,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """现场快照 → 对账 → 原子落盘。

    `records` 仅供测试注入；生产不传，自动用 T2.1 注册表。
    `dry_run=True` 时只算不写。
    """
    target = resolve_path(path)
    with _lock:
        previous = load_memory(target)
        current = build_snapshot(
            records if records is not None else _current_records(),
            previous=previous,
            now=now,
        )
        result = compare(current["assets"], previous.get("assets") or {})
        out = {
            "ok": True,
            "saved": False,
            "dry_run": bool(dry_run),
            "path": target,
            "previous_saved_at": float(previous.get("saved_at") or 0.0),
            "current_saved_at": float(current.get("saved_at") or 0.0),
            "current": len(current["assets"]),
            "previous": len(previous.get("assets") or {}),
            "compare": result,
            "warnings": current.get("warnings") or [],
        }
        if dry_run:
            return out
        out["saved"] = save_memory(current, target)
        out["ok"] = bool(out["saved"])
        return out


def status(path: str = "", *, records: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """只读对账：不写盘，供 UI / 诊断 / Agent 查看。"""
    target = resolve_path(path)
    previous = load_memory(target)
    current = build_snapshot(
        records if records is not None else _current_records(),
        previous=previous,
    )
    result = compare(current["assets"], previous.get("assets") or {})
    return {
        "schema": SCHEMA_VERSION,
        "path": target,
        "memory_exists": os.path.isfile(target),
        "memory_saved_at": float(previous.get("saved_at") or 0.0),
        "current": len(current["assets"]),
        "previous": len(previous.get("assets") or {}),
        "compare": result,
        "warnings": (previous.get("warnings") or []) + (current.get("warnings") or []),
    }


def reconcile_with_view(
    rows: Optional[Sequence[Dict[str, Any]]] = None,
    path: str = "",
) -> List[Dict[str, Any]]:
    """把记忆状态贴到 `local_models_view.list_local_models()` 的行上（只读）。

    每行新增 `memory` 字段：

        {"state": "unchanged"|"changed"|"not_in_memory",
         "asset_id": ..., "version": ..., "fingerprint": ...}
    """
    if rows is None:
        from app.core.neural import local_models_view as LV

        rows = LV.list_local_models()
    memory = load_memory(path)
    by_raw: Dict[str, Dict[str, Any]] = {}
    for item in (memory.get("assets") or {}).values():
        raw = str(item.get("raw_id") or "")
        if raw:
            by_raw[raw] = item

    out: List[Dict[str, Any]] = []
    for row in rows:
        item = by_raw.get(str(row.get("id") or ""))
        decorated = dict(row)
        if item is None:
            decorated["memory"] = {"state": "not_in_memory"}
        else:
            changed = (
                (item.get("installed") is not None
                 and bool(row.get("downloaded")) != bool(item.get("installed")))
                or (item.get("dir") and str(row.get("dir") or "") != str(item.get("dir")))
            )
            decorated["memory"] = {
                "state": "changed" if changed else "unchanged",
                "asset_id": item.get("asset_id"),
                "version": item.get("version") or "",
                "version_source": item.get("version_source") or "unknown",
                "fingerprint": item.get("fingerprint") or "",
            }
        out.append(decorated)
    return out


def describe(path: str = "", *, records: Optional[Sequence[Dict[str, Any]]] = None) -> str:
    """人类可读的一页账（CLI / 日志 / 诊断用）。"""
    st = status(path, records=records)
    cmp = st["compare"]
    lines = [
        "本地资产记忆：%s" % st["path"],
        "当前 %d 条 ｜ 上次 %d 条 ｜ 新增 %d ｜ 消失 %d ｜ 变化 %d ｜ 未变 %d"
        % (st["current"], st["previous"], cmp["counts"]["added"],
           cmp["counts"]["removed"], cmp["counts"]["changed"],
           cmp["counts"]["unchanged"]),
    ]
    for asset_id in cmp["added"][:10]:
        lines.append("  + %s" % asset_id)
    for asset_id in cmp["removed"][:10]:
        lines.append("  - %s" % asset_id)
    for item in cmp["changed"][:10]:
        lines.append("  ~ %s（%s）" % (item["id"], "、".join(item["fields"])))
    for warning in st["warnings"][:10]:
        lines.append("  ! %s" % warning)
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover - CLI
    import sys

    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action == "refresh":
        print(json.dumps(refresh(), ensure_ascii=False, indent=1))  # stability-gate: allow-print（CLI 输出）
    else:
        print(describe())  # stability-gate: allow-print（CLI 输出）
