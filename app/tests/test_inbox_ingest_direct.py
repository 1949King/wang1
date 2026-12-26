# -*- coding: utf-8 -*-
"""画布 /inbox_file 本地快通道：不复制、不丢镜号，媒体类型按扩展名识别（2026-12-26）。"""
import pytest

from app.core import canvas_bridge


class _FakeBus:
    def __init__(self):
        self.events = []

    def emit(self, event_type, data, source=""):
        self.events.append((event_type, data, source))


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.setattr(canvas_bridge, "canvas_inbox_dir", lambda: str(tmp_path))
    return tmp_path


def _wire_bus(monkeypatch):
    from app.modules.lego.core import EventBus, EventType

    bus = _FakeBus()
    monkeypatch.setattr(EventBus, "get_instance", lambda: bus)
    return bus, EventType


def _payloads(bus, event_type):
    return [data for typ, data, _source in bus.events if typ == event_type]


def test_inbox_ref_keeps_identity_and_does_not_copy(inbox, monkeypatch):
    bus, event_type = _wire_bus(monkeypatch)
    media = inbox / "shot.mp4"
    media.write_bytes(b"not-a-real-video-but-exists")
    before = sorted(p.name for p in inbox.iterdir())

    res = canvas_bridge.ingest_local_file(
        "http://127.0.0.1:18765/inbox_file/shot.mp4?t=1",
        title="镜 1",
        send_to_editor=True,
        canvas_node_id="node-1",
        canvas_kind="shot",
        duration_sec=2.5,
        shot_number=3,
    )

    assert res["success"] is True
    assert res["asset"]["path"] == str(media)
    assert res["asset"]["kind"] == "video"
    assert sorted(p.name for p in inbox.iterdir()) == before  # 已在 inbox：不复制第二份
    payload = _payloads(bus, event_type.MATERIAL_TO_TIMELINE)[-1]
    assert payload["file_path"] == str(media)
    assert payload["canvas_node_id"] == "node-1"
    assert payload["canvas_kind"] == "shot"
    assert payload["kind"] == "video"
    assert payload["shot_number"] == 3
    assert payload["duration_hint"] == 2.5


def test_audio_inbox_ref_is_audio_not_fake_image(inbox, monkeypatch):
    bus, event_type = _wire_bus(monkeypatch)
    audio = inbox / "bgm.mp3"
    audio.write_bytes(b"not-a-real-mp3-but-exists")

    res = canvas_bridge.ingest_local_file(
        "/inbox_file/bgm.mp3",
        title="BGM",
        send_to_editor=True,
        canvas_node_id="node-2",
        canvas_kind="music",
        shot_number="2",
    )

    assert res["success"] is True
    assert res["asset"]["kind"] == "audio"
    payload = _payloads(bus, event_type.MATERIAL_TO_TIMELINE)[-1]
    assert payload["kind"] == "audio"
    assert payload["shot_number"] == 2
    assert payload["canvas_kind"] == "music"


def test_resolved_inbox_path_is_canonical_asset_path(inbox):
    from app.core.asset_hub import asset_ref_from_ingest
    from app.core.canvas_bridge import _resolve_inbox_reference

    media = inbox / "镜 1.mp4"
    media.write_bytes(b"x")
    resolved = _resolve_inbox_reference("/inbox_file/%E9%95%9C%201.mp4?t=1")
    assert resolved == str(media)
    from_resolved = asset_ref_from_ingest({"path": resolved, "source": "infinite_canvas"})
    from_local = asset_ref_from_ingest({"path": str(media), "source": "infinite_canvas"})
    assert from_resolved.asset_id == from_local.asset_id


def test_invalid_shot_number_is_not_stamped(inbox, monkeypatch):
    bus, event_type = _wire_bus(monkeypatch)
    (inbox / "shot.mp4").write_bytes(b"x")

    res = canvas_bridge.ingest_local_file(
        "/inbox_file/shot.mp4",
        title="脏镜号",
        send_to_editor=True,
        shot_number="abc",
    )

    assert res["success"] is True
    payload = _payloads(bus, event_type.MATERIAL_TO_TIMELINE)[-1]
    assert "shot_number" not in payload
