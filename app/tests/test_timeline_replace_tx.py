# -*- coding: utf-8 -*-
"""时间线整条替换的回归（2026-12-13 · P0-4 事务化）。

背景：``agent_replace_timeline_clips`` 原实现先 ``store.clear()`` 再逐条重建，
中途抛异常只记日志（见 §40.39 前的记录），时间线会停在半截。
验收：任何重建期异常都必须回滚到替换前状态，且控件同步恢复。
"""
import threading

import pytest

from app.core.timeline_store import TimelineStore
from app.core.timeline_tx import TimelineReplaceMixin


class _Widget:
    def __init__(self, clip_data):
        self.clip_data = clip_data


class _TimelineWidget:
    """可控失败点的假时间线控件：add_clip 第 fail_on 次抛异常。"""

    def __init__(self, fail_on=None):
        self.added = []
        self.fail_on = fail_on
        self.calls = 0
        self.relayouted = 0

    def add_clip(self, clip, track):
        self.calls += 1
        if self.fail_on is not None and self.calls == self.fail_on:
            raise RuntimeError("模拟控件构建失败")
        self.added.append(clip.get("id"))
        return _Widget(clip)

    def all_clip_widgets(self):
        return [_Widget({"id": cid}) for cid in self.added]

    def remove_clip_widget_by_id(self, cid):
        if cid in self.added:
            self.added.remove(cid)

    def reset_clips_projection(self):
        pass

    def relayout_clips(self):
        self.relayouted += 1


class _StaleStore:
    """只用于并发闸用例：任何 base_revision 都判定为冲突。"""

    def stale_or_none(self, base_revision):
        return {"ok": False, "code": "conflict", "message": "revision 已变更"}

    def clear(self):  # pragma: no cover - 冲突路径不应调用
        raise AssertionError("冲突时不得写入")

    def add(self, clip, **kwargs):  # pragma: no cover
        raise AssertionError("冲突时不得写入")


class _Host(TimelineReplaceMixin):
    def __init__(self, clips, widget=None, store=None):
        self._clips_lock = threading.RLock()
        self._clips = list(clips)
        self._timeline_store = store or TimelineStore(self._clips, self._clips_lock)
        self._clip_widgets = []
        self._clip_id_to_widget = {}
        self._current_clip = None
        self._timeline_widget = widget
        self.notes = []
        self.gate_result = None

    def _gate_before_ingest(self, clips, enforce=True):
        return self.gate_result

    def _ensure_linked_audio_clips(self):
        pass

    def _heal_linked_av_duration_mismatch(self):
        pass

    def _sync_kernel_timeline(self):
        pass

    def _force_show_first_video_frame(self):
        pass

    def _notify_edit(self, message):
        self.notes.append(message)


def _clip(cid, track=0):
    return {"id": cid, "type": "video", "path": f"{cid}.mp4", "track": track, "duration": 1.0}


def test_rollback_when_widget_build_fails():
    old = [_clip("c1"), _clip("c2")]
    widget = _TimelineWidget(fail_on=2)
    host = _Host(old, widget=widget)

    result = host.agent_replace_timeline_clips([_clip("n1"), _clip("n2"), _clip("n3")])

    assert result["ok"] is False
    assert result.get("rolled_back") is True
    # store 与宿主 _clips 必须恢复到替换前
    assert [c["id"] for c in host._clips] == ["c1", "c2"]
    assert [c["id"] for c in host._timeline_store.snapshot()] == ["c1", "c2"]
    # 控件也必须重建回两条（不是空壳）
    assert len(host._clip_widgets) == 2
    assert widget.added == ["c1", "c2"]


def test_success_path_replaces_all_clips():
    host = _Host([_clip("c1")], widget=_TimelineWidget())
    result = host.agent_replace_timeline_clips([_clip("n1"), _clip("n2"), _clip("n3"), _clip("n4")])

    assert result["ok"] is True
    assert [c["id"] for c in host._clips] == ["n1", "n2", "n3", "n4"]
    assert len(host._clip_widgets) == 4


def test_gate_refusal_leaves_state_untouched():
    host = _Host([_clip("c1"), _clip("c2")], widget=_TimelineWidget())
    host.gate_result = {"ok": False, "code": "gate_blocked", "message": "拒绝"}

    result = host.agent_replace_timeline_clips([_clip("n1")])

    assert result["code"] == "gate_blocked"
    assert [c["id"] for c in host._clips] == ["c1", "c2"]


def test_revision_conflict_does_not_write():
    host = _Host([_clip("c1")], store=_StaleStore())
    result = host.agent_replace_timeline_clips([_clip("n1")], base_revision=99)
    assert result["code"] == "conflict"


def test_deepcopy_failure_falls_back_to_shallow_snapshot():
    bad = _clip("c1")
    bad["lock"] = threading.Lock()  # deepcopy 会抛 TypeError
    widget = _TimelineWidget(fail_on=2)
    host = _Host([bad, _clip("c2")], widget=widget)

    result = host.agent_replace_timeline_clips([_clip("n1"), _clip("n2")])

    assert result["ok"] is False
    assert result.get("rolled_back") is True
    assert [c["id"] for c in host._clips] == ["c1", "c2"]


def test_non_list_input_is_rejected():
    host = _Host([_clip("c1")])
    assert host.agent_replace_timeline_clips("not-a-list")["ok"] is False
