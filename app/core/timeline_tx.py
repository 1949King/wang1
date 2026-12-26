# -*- coding: utf-8 -*-
"""时间线整条替换（从 editor_module 迁出 + 事务化，2026-12-13）。

为什么单独成文件：
    ``editor_module.py`` 处于单文件体积基线（9717 行，只许减不许增），
    而整条替换是 Agent 写入时间线的落点，需要加「失败回滚」。故按项目既有
    mixin 先例把实现搬出宿主，宿主只保留基类接线，净减行数。

与迁移前的唯一行为差异：
    清空之后、重建途中的任何异常，会把写前快照写回并重建控件，返回
    ``ok:False`` + ``rolled_back:True``；迁移前是「停在半截 + 只记日志」。

刻意不做：锁外的 ``_sync_kernel_timeline`` / 重排 / 首帧刷新失败不回滚——
那里时间线数据已一致，回滚反而会把正确的数据改坏。
"""
from __future__ import annotations

import copy
import logging
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AI短剧编辑器.editor")


class TimelineReplaceMixin:
    """Agent 整条替换时间线的落点（含写前快照与失败回滚）。"""

    def agent_replace_timeline_clips(self, clips: List[Dict[str, Any]], *,
                                     base_revision: Optional[int] = None,
                                     enforce_gate: bool = True) -> Dict[str, Any]:
        """Agent 公开接口：整条替换时间线片段（工程级快照直导/回滚的落点）。

        复用 ``import_project`` 的重建序列（清空 _clips → 逐个 add_clip → 同步内核 →
        重排 → 刷首帧），但不弹文件框、不碰字幕/贴纸（那些属于独立工程资产）。
        返回诚实结果：失败时 ``ok:False`` + 可执行中文指引，绝不假成功。
        ``base_revision``（刀1）陈旧 ⇒ ``conflict``；``enforce_gate``（刀3）block ⇒
        ``gate_blocked`` 整段不写；无分数素材不判定（语境区分见 ``ingest_gate``）。
        重建途中异常 ⇒ 回滚到替换前状态并返回 ``rolled_back:True``。
        """
        try:
            if not isinstance(clips, list):
                return {"ok": False, "message": "clips 必须是数组"}
            lock = getattr(self, "_clips_lock", None) or threading.RLock()
            self._clips_lock = lock
            with lock:
                busy = self._timeline_store.stale_or_none(base_revision)  # 闸在所有写入之前
                if busy is not None:
                    return busy
                refused = self._gate_before_ingest(clips, enforce=enforce_gate)
                if refused is not None:
                    return refused
                snapshot = self._snapshot_timeline_state()  # 写前快照，供回滚
                try:
                    self._timeline_store.clear()
                    self._clip_widgets = []
                    self._clip_id_to_widget = {}
                    self._current_clip = None

                    # 清空现有轨道片段控件
                    self._clear_clip_widgets()

                    for clip in clips:
                        if not isinstance(clip, dict):
                            continue
                        self._timeline_store.add(clip)
                        self._attach_clip_widget(clip)
                        if not self._current_clip:
                            self._current_clip = clip

                    self._ensure_linked_audio_clips()
                    try:
                        self._heal_linked_av_duration_mismatch()
                    except Exception as e:
                        logger.error(f"联动音画时长修复失败: {e}")
                    for c in self._clips:  # 主选优先视频片
                        if str(c.get("type", "")).lower() != "audio" and c.get("path"):
                            self._current_clip = c
                            break
                except Exception as exc:
                    self._restore_timeline_state(snapshot)
                    logger.exception(f"[Agent] 时间线替换中断，已回滚: {exc}")
                    return {
                        "ok": False,
                        "rolled_back": True,
                        "message": f"替换时间线失败，已回滚到替换前状态: {exc}",
                    }
            self._sync_kernel_timeline()
            if hasattr(self, "_timeline_widget") and hasattr(self._timeline_widget, "relayout_clips"):
                self._timeline_widget.relayout_clips()
            self._force_show_first_video_frame()
            self._notify_edit(f"已导入 {len(self._clips)} 个片段（工程快照）")
            return {"ok": True, "message": f"已替换时间线：{len(self._clips)} 个片段"}
        except Exception as e:
            logger.exception(f"[Agent] agent_replace_timeline_clips 失败: {e}")
            return {"ok": False, "message": f"替换时间线失败（非假成功）: {e}"}

    # ── 回滚支撑 ────────────────────────────────────────────────────────

    def _snapshot_timeline_state(self) -> Dict[str, Any]:
        """取写前快照。深拷贝失败（含不可拷贝对象）时降级浅拷贝，保证回滚总能执行。"""
        clips = list(getattr(self, "_clips", None) or [])
        try:
            rows = copy.deepcopy(clips)
        except Exception as exc:
            logger.warning(f"时间线快照深拷贝失败，降级为浅拷贝: {exc}")
            rows = [dict(c) for c in clips if isinstance(c, dict)]
        current_id = None
        current = getattr(self, "_current_clip", None)
        if isinstance(current, dict):
            current_id = current.get("id")
        return {"clips": rows, "current_id": current_id}

    def _clear_clip_widgets(self) -> None:
        """清空时间线片段控件（有批量接口走批量，否则按轨道布局逐个摘除）。"""
        if not (hasattr(self, "_timeline_widget") and self._timeline_widget):
            return
        if hasattr(self._timeline_widget, "all_clip_widgets"):
            for w in list(self._timeline_widget.all_clip_widgets()):
                cid = w.clip_data.get("id")
                self._timeline_widget.remove_clip_widget_by_id(cid)
        else:
            for track in getattr(self._timeline_widget, "_tracks", []):
                layout = track.get("content_layout")
                if not layout:
                    continue
                for i in reversed(range(layout.count())):
                    w = layout.itemAt(i).widget()
                    if w is not None and hasattr(w, "clip_data"):
                        layout.removeWidget(w)
                        w.deleteLater()
        self._timeline_widget.reset_clips_projection()

    def _attach_clip_widget(self, clip: Dict[str, Any]) -> None:
        """为单条片段建控件并登记（前进与回滚共用）。"""
        if not (hasattr(self, "_timeline_widget") and self._timeline_widget):
            return
        widget = self._timeline_widget.add_clip(clip, int(clip.get("track", 0)))
        if widget is not None:
            self._clip_widgets.append(widget)
            if clip.get("id"):
                self._clip_id_to_widget[clip["id"]] = widget

    def _restore_timeline_state(self, snapshot: Dict[str, Any]) -> None:
        """把快照写回 store 并重建控件（回滚路径，失败只记日志不递归回滚）。"""
        rows = list(snapshot.get("clips") or [])
        self._timeline_store.replace_all(rows)
        self._clip_widgets = []
        self._clip_id_to_widget = {}
        self._current_clip = None
        try:
            self._clear_clip_widgets()
        except Exception as exc:
            logger.error(f"回滚时清空控件失败: {exc}")
        for clip in rows:
            if not isinstance(clip, dict):
                continue
            try:
                self._attach_clip_widget(clip)
            except Exception as exc:
                logger.error(f"回滚时重建控件失败({clip.get('id')}): {exc}")
            if not self._current_clip:
                self._current_clip = clip
        target_id = snapshot.get("current_id")
        if target_id:
            for c in rows:
                if isinstance(c, dict) and c.get("id") == target_id:
                    self._current_clip = c
                    break
        if hasattr(self, "_timeline_widget") and hasattr(self._timeline_widget, "relayout_clips"):
            try:
                self._timeline_widget.relayout_clips()
            except Exception as exc:
                logger.error(f"回滚后重排失败: {exc}")
