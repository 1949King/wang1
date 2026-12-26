# -*- coding: utf-8 -*-
"""轨道状态与工程序列化（2026-12-13）。

## 为什么要这个模块

审计（docs/现行技术文档.md §40.44 E2）实测：
- `timeline_widget._tracks` 里虽有 `locked/muted/solo/name/volume`，但 `locked` 全仓**唯一消费点**
  是轨道拖拽排序 ⇒ 片段照样能拖/裁/切/删，「锁了等于没锁」；
- 这些字段**纯内存**，工程只存 clips/zoom/subtitles/master_volume ⇒ 重开全丢。

本模块只做两件事：① 判定「这个片段所在的轨道是不是锁了」；② 轨道状态的存取。
UI 与命令执行点各自调用，避免在 9700 行的 editor_module 里再长一套状态。
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

#: 进工程的轨道字段。id/type 由内存结构决定，不落盘（重建时按顺序对齐）。
TRACK_PERSIST_KEYS = ("name", "muted", "solo", "locked", "volume")


def track_index_of(clip: Optional[Mapping[str, Any]]) -> int:
    """片段所在轨道下标；脏值一律 0（与既有 _track_volume_for_clip 同口径）。"""
    if not clip:
        return 0
    try:
        return int(clip.get("track", 0) or 0)
    except (TypeError, ValueError):
        return 0


def track_state(tracks: Optional[Sequence[Mapping[str, Any]]], index: int) -> Dict[str, Any]:
    """取某轨道状态；越界返回空 dict（调用方按「无状态」处理，不猜默认值）。"""
    if not tracks:
        return {}
    if 0 <= int(index) < len(tracks):
        return dict(tracks[int(index)] or {})
    return {}


def track_name(tracks: Optional[Sequence[Mapping[str, Any]]], clip: Optional[Mapping[str, Any]]) -> str:
    """轨道显示名（提示文案用）；取不到时给「轨道 N」。"""
    idx = track_index_of(clip)
    st = track_state(tracks, idx)
    name = str(st.get("name") or "").strip()
    return name or f"轨道 {idx + 1}"


def is_track_locked(tracks: Optional[Sequence[Mapping[str, Any]]], index: int) -> bool:
    return bool(track_state(tracks, index).get("locked"))


def clip_locked(tracks: Optional[Sequence[Mapping[str, Any]]], clip: Optional[Mapping[str, Any]]) -> bool:
    """片段是否落在已锁定轨道上。"""
    if not clip:
        return False
    return is_track_locked(tracks, track_index_of(clip))


def serialize_tracks(tracks: Optional[Sequence[Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """轨道状态 → 可写进工程的普通 dict 列表（只收白名单字段，坏值回默认）。"""
    out: List[Dict[str, Any]] = []
    for t in (tracks or []):
        item: Dict[str, Any] = {}
        for key in TRACK_PERSIST_KEYS:
            val = (t or {}).get(key)
            if key == "volume":
                try:
                    item[key] = float(val if val is not None else 1.0)
                except (TypeError, ValueError):
                    item[key] = 1.0
            elif key == "name":
                item[key] = str(val or "")
            else:
                item[key] = bool(val)
        out.append(item)
    return out


def apply_tracks(tracks: Optional[Sequence[Any]], saved: Any) -> int:
    """把工程里的轨道状态盖回内存轨道（按顺序对齐）；返回实际生效条数。

    只改白名单字段，**不新建/不删除轨道**（轨结构由工程默认布局决定）。
    脏数据逐项跳过，绝不把整份工程判成坏文件。
    """
    if not tracks or not isinstance(saved, (list, tuple)):
        return 0
    applied = 0
    for idx, raw in enumerate(saved):
        if idx >= len(tracks):
            break
        if not isinstance(raw, Mapping):
            continue
        tgt = tracks[idx]
        if not isinstance(tgt, dict):
            continue
        changed = False
        for key in TRACK_PERSIST_KEYS:
            if key not in raw:
                continue
            val = raw[key]
            if key == "volume":
                try:
                    tgt[key] = float(val)
                    changed = True
                except (TypeError, ValueError):
                    continue
            elif key == "name":
                tgt[key] = str(val or "")
                changed = True
            else:
                tgt[key] = bool(val)
                changed = True
        if changed:
            applied += 1
    return applied


def muted_track_indices(tracks: Optional[Sequence[Mapping[str, Any]]]) -> List[int]:
    """被静音/独奏规则判为「不该出声」的轨道下标（导出/预览经 effective_track_volume 消费）。"""
    if not tracks:
        return []
    any_solo = any(bool((t or {}).get("solo")) for t in tracks)
    out: List[int] = []
    for i, t in enumerate(tracks):
        st = t or {}
        if bool(st.get("muted")):
            out.append(i)
        elif any_solo and not bool(st.get("solo")):
            out.append(i)
    return out


def effective_track_volume(
    tracks: Optional[Sequence[Mapping[str, Any]]],
    clip: Optional[Mapping[str, Any]],
) -> float:
    """返回片段所在轨的有效增益：静音/独奏命中为 0.0，否则为轨道音量（缺值 1.0）。

    轨道下标越界或轨道表为空时沿用旧口径返回 1.0；音量 0 是显式静音，不能当缺值回退。
    """
    if not clip or not tracks:
        return 1.0
    idx = track_index_of(clip)
    if idx < 0 or idx >= len(tracks):
        return 1.0
    if idx in muted_track_indices(tracks):
        return 0.0
    raw = track_state(tracks, idx).get("volume", 1.0)
    try:
        return float(1.0 if raw is None else raw)
    except (TypeError, ValueError):
        return 1.0
