# -*- coding: utf-8 -*-
"""跨模块 P0/P1 修复的广覆盖回归测试。

覆盖安全/团队/认证、AI 文案/字幕、任务队列、插件预检、Ollama、设置诊断。
所有测试均使用临时目录或纯内存假对象，不污染真实用户数据。
"""
from __future__ import annotations

import json
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from app.core import plugin_loader as pl
from app.core import team_server
from app.core.security import PathSecurityChecker, SecureToken, check_file_path_safe
from app.core.team_hub import Hub, OWNER_ROLE, VIEWER_ROLE
from app.core.team_server import _TeamHandler, _pair_clear, _pair_strike, _pair_wait_seconds
from app.modules.lego import auth as auth_mod
from app.modules.lego import email_service as email_service_mod
from app.modules.lego.auth import AuthDatabase, AuthService, User
from app.modules.lego.batch_task_manager import BatchTaskManager, TaskPriority, TaskStatus
from app.modules.lego.batch_task_manager import BatchTask
from app.modules.lego.copywriting_module import CopywritingModule
from app.modules.lego.editor_agent_panel_mixin import EditorAgentPanelMixin
from app.modules.lego.editor_agent_runtime_mixin import EditorAgentRuntimeMixin
from app.modules.lego.editor_subtitle_panel import _SubtitleResultRelay
from app.modules.lego.email_service import EmailService, EmailServiceConfig
from app.modules.lego.ollama_client import OllamaClient, OllamaConfig
from app.modules.lego import settings_module
from app.core.exceptions import SecurityError


class _DummyButton:
    def __init__(self):
        self.enabled = True
        self.text = ""
        self.visible = True

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setText(self, value):
        self.text = value

    def setVisible(self, value):
        self.visible = bool(value)


# ── 安全：令牌与路径 ──────────────────────────────────────────────


def test_session_token_tamper_future_and_legacy_rejected():
    token = SecureToken.generate_session_token()
    assert SecureToken.verify_session_token(token)
    ts, nonce, sig = token.split(".")
    assert not SecureToken.verify_session_token(f"{ts}.{nonce}.{sig}0")
    assert not SecureToken.verify_session_token("9999999999.nonce.sig")
    assert not SecureToken.verify_session_token("1000.abc123")


def test_path_allowed_directory_contains_not_prefix(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    sibling = tmp_path / "base_evil"
    sibling.mkdir()
    inside = base / "ok.txt"
    outside = sibling / "evil.txt"
    inside.write_text("ok", encoding="utf-8")
    outside.write_text("no", encoding="utf-8")
    checker = PathSecurityChecker(allowed_base_dirs=[str(base)])
    assert checker.check_path(str(inside), check_existence=True, check_permissions=False).is_safe
    assert not checker.check_path(str(outside), check_existence=False, check_permissions=False).is_safe


def test_blocked_path_reported_unsafe(tmp_path):
    target = tmp_path / "blocked.txt"
    target.write_text("x", encoding="utf-8")
    checker = PathSecurityChecker()
    checker.block_path(str(target))
    result = checker.check_path(str(target), check_existence=False, check_permissions=False)
    assert result.is_safe is False
    assert any("阻止" in e for e in result.errors)


def test_explicit_allowed_dirs_use_independent_checker(tmp_path):
    base = tmp_path / "custom"
    base.mkdir()
    f = base / "inside.txt"
    f.write_text("ok", encoding="utf-8")
    assert check_file_path_safe(str(f), allowed_base_dirs=[str(base)]) is True
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(SecurityError):
        check_file_path_safe(str(f), allowed_base_dirs=[str(other)])


# ── 团队 ────────────────────────────────────────────────────────


def test_hub_conn_is_closed_after_context(tmp_path):
    hub = Hub(str(tmp_path / "hub"))
    ctx = hub._conn()
    conn = ctx.__enter__()
    ctx.__exit__(None, None, None)
    with pytest.raises(Exception):
        conn.execute("SELECT 1")


def test_hub_first_member_owner_is_atomic(tmp_path):
    hub = Hub(str(tmp_path / "hub"))
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        infos = list(pool.map(lambda n: hub.register_member_with_first_owner(n), ["a", "b", "c", "d"]))
    roles = [i["role"] for i in infos]
    assert roles.count(OWNER_ROLE) == 1
    assert roles.count(VIEWER_ROLE) == 3
    assert hub.member_count() == 4


def test_pair_rate_limit_strikes_and_window():
    ip = f"pytest-{time.time_ns()}"
    try:
        _pair_clear(ip)
        for _ in range(9):
            _pair_strike(ip)
        assert _pair_wait_seconds(ip) == 0.0
        _pair_strike(ip)
        assert _pair_wait_seconds(ip) > 0.0
    finally:
        _pair_clear(ip)


def test_team_log_message_redacts_token(monkeypatch):
    captured = []
    monkeypatch.setattr(team_server.logger, "info", lambda msg, *args: captured.append(msg % args if args else msg))
    handler = object.__new__(_TeamHandler)
    handler.log_message("GET /team/assets?token=SECRET123&x=1 HTTP/1.1")
    assert captured
    assert "SECRET123" not in captured[0]
    assert "token=***" in captured[0]


# ── 认证/邮件 ────────────────────────────────────────────────────


def _isolated_auth_db(tmp_path):
    db = object.__new__(AuthDatabase)
    db._conn = None
    db._db_path = tmp_path / "auth.db"
    db._initialized = True
    db._init_db()
    return db


def test_update_user_persists_password_hash(tmp_path):
    db = _isolated_auth_db(tmp_path)
    try:
        user = User(id="u1", email="u1@qq.com", nickname="n", password_hash="old")
        assert db.create_user(user)
        user.password_hash = "new-hash"
        assert db.update_user(user)
        stored = db.get_user_by_email("u1@qq.com")
        assert stored is not None and stored.password_hash == "new-hash"
    finally:
        db.close()


def test_register_with_email_calls_service_verification(monkeypatch):
    service = object.__new__(AuthService)
    service._login_failures = {}
    service._failures_lock = threading.Lock()

    class FakeDB:
        created = False

        def get_user_by_email(self, email):
            return None

        def create_user(self, user):
            FakeDB.created = True
            return True

    service._db = FakeDB()
    calls = []
    monkeypatch.setattr(
        email_service_mod.email_service,
        "verify_code",
        lambda email, code: (calls.append((email, code)) or (False, "验证码错误")),
    )
    ok, msg = service.register_with_email("123456@qq.com", "password123", "000000", "nick")
    assert ok is False and "验证码" in msg
    assert calls == [("123456@qq.com", "000000")]
    assert FakeDB.created is False


def test_register_with_email_succeeds_after_service_verification(monkeypatch):
    service = object.__new__(AuthService)
    service._login_failures = {}
    service._failures_lock = threading.Lock()

    class FakeDB:
        created = False

        def get_user_by_email(self, email):
            return None

        def create_user(self, user):
            FakeDB.created = True
            return True

    service._db = FakeDB()
    monkeypatch.setattr(email_service_mod.email_service, "verify_code", lambda email, code: (True, "验证成功"))
    ok, _msg = service.register_with_email("654321@qq.com", "password123", "123456", "nick")
    assert ok is True and FakeDB.created is True


def test_email_service_secret_config_is_encrypted(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from app.core import secure_store

    monkeypatch.setattr(secure_store, "_FERNET_INSTANCE", Fernet(Fernet.generate_key()))
    service = object.__new__(EmailService)
    service._config_path = tmp_path / "email_service_config.enc.json"
    service._config = None
    cfg = EmailServiceConfig(provider="sendgrid", api_key="SUPER_SECRET_KEY", sender_email="a@b.com")
    assert service.save_config(cfg) is True
    raw = service._config_path.read_text(encoding="utf-8")
    assert "SUPER_SECRET_KEY" not in raw
    loaded = object.__new__(EmailService)
    loaded._config_path = service._config_path
    loaded._config = None
    loaded._load_config()
    assert loaded._config is not None
    assert loaded._config.api_key == "SUPER_SECRET_KEY"


def test_email_service_refuses_plaintext_when_key_unavailable(tmp_path, monkeypatch):
    from app.core import secure_store

    monkeypatch.setattr(secure_store, "_fernet", lambda: None)
    service = object.__new__(EmailService)
    service._config_path = tmp_path / "email_service_config.enc.json"
    service._config = None
    assert service.save_config(EmailServiceConfig(api_key="SHOULD_NOT_LEAK")) is False
    assert not (tmp_path / "email_service_config.enc.json").exists()


# ── AI / 文案 / 字幕 ──────────────────────────────────────────


def test_copywriting_result_success_resets_button_and_calls_callback():
    obj = types.SimpleNamespace(
        _copy_llm_running=True,
        _generate_btn=_DummyButton(),
        _copy_cancel_btn=_DummyButton(),
        _copy_import_running=False,
        _copy_llm_callback=None,
    )
    obj._show_copy_cancel = lambda show: CopywritingModule._show_copy_cancel(obj, show)
    got = []
    obj._copy_llm_callback = got.append
    CopywritingModule._on_copy_llm_done(obj, {"cancelled": False, "raw": "hello"})
    assert got == ["hello"]
    assert obj._copy_llm_running is False
    assert obj._generate_btn.enabled is True
    assert obj._copy_cancel_btn.visible is False


def test_copywriting_cancelled_result_is_discarded():
    obj = types.SimpleNamespace(
        _copy_llm_running=True,
        _generate_btn=_DummyButton(),
        _copy_cancel_btn=_DummyButton(),
        _copy_import_running=False,
        _copy_llm_callback=lambda raw: pytest.fail("取消的结果不应回调"),
    )
    obj._show_copy_cancel = lambda show: CopywritingModule._show_copy_cancel(obj, show)
    CopywritingModule._on_copy_llm_done(obj, {"cancelled": True, "raw": "late"})
    assert obj._copy_llm_running is False


def test_copywriting_cancel_sets_both_flags_and_button_text():
    obj = types.SimpleNamespace(_copy_cancel_btn=_DummyButton())
    CopywritingModule._cancel_copy_generation(obj)
    assert obj._copy_llm_cancel is True
    assert obj._copy_import_cancel is True
    assert obj._copy_cancel_btn.text == "取消中…"


def test_subtitle_relay_writes_on_caller_thread_data():
    class FakeSignal:
        def __init__(self):
            self.values = []

        def emit(self, value):
            self.values.append(value)

    class FakeMgr:
        def __init__(self):
            self.subtitles = ["old"]
            self.items = []

        def create_subtitle(self, text, start, end):
            self.items.append((text, start, end))

    editor = types.SimpleNamespace(
        _subtitle_manager=FakeMgr(),
        _project_dirty=False,
        _subtitle_generated_signal=FakeSignal(),
        _ai_subtitle_running=True,
        _ai_subtitle_cancel=False,
        _emit_ai_fail=lambda msg: None,
    )
    relay = _SubtitleResultRelay(editor)
    seg = types.SimpleNamespace(text=" hello ", start_time=1.0, end_time=2.0)
    relay._apply(([seg], 10.0))
    assert editor._subtitle_manager.subtitles == []
    assert editor._subtitle_manager.items == [("hello", 11.0, 12.0)]
    assert editor._project_dirty is True
    assert editor._subtitle_generated_signal.values == [1]
    assert editor._ai_subtitle_running is False


def test_subtitle_relay_cancelled_does_not_touch_manager():
    class FakeSignal:
        def emit(self, value):
            pytest.fail("取消后不应发信号")

    class FakeMgr:
        def __init__(self):
            self.subtitles = ["old"]
            self.items = []

        def create_subtitle(self, *args):
            self.items.append(args)

    editor = types.SimpleNamespace(
        _subtitle_manager=FakeMgr(),
        _project_dirty=False,
        _subtitle_generated_signal=FakeSignal(),
        _ai_subtitle_running=True,
        _ai_subtitle_cancel=True,
        _emit_ai_fail=lambda msg: None,
    )
    relay = _SubtitleResultRelay(editor)
    relay._apply(([types.SimpleNamespace(text="x", start_time=0, end_time=1)], 0.0))
    assert editor._subtitle_manager.subtitles == ["old"]
    assert editor._subtitle_manager.items == []
    assert editor._ai_subtitle_running is False


def test_manual_edit_finished_restores_button_and_reports(monkeypatch):
    obj = types.SimpleNamespace(
        _manual_edit_running=True,
        _agent_manual_edit_btn=_DummyButton(),
    )
    messages = []
    obj._append_agent_message = lambda who, text: messages.append((who, text))
    obj._agent_manual_edit_btn.setEnabled(False)
    EditorAgentRuntimeMixin._on_manual_edit_finished(obj, {"success": True, "output": {"message": "done"}})
    assert obj._manual_edit_running is False
    assert obj._agent_manual_edit_btn.enabled is True
    assert "done" in messages[-1][1]


# ── FFmpeg 命令行构造 ────────────────────────────────────────


def _fake_subprocess(has_audio: bool, captured: list):
    def fake_run(cmd, **kwargs):
        captured.append(list(cmd))
        if "ffprobe" in str(cmd[0]):
            return types.SimpleNamespace(returncode=0, stdout=b"audio" if has_audio else b"", stderr=b"")
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    return fake_run


def test_single_clip_silent_no_filter_no_audio_map(tmp_path, monkeypatch):
    import subprocess

    out = tmp_path / "out.mp4"
    out.write_bytes(b"x")
    captured = []
    monkeypatch.setattr(subprocess, "run", _fake_subprocess(False, captured))
    result = EditorAgentPanelMixin._apply_single_clip_ffmpeg(
        None, "ffmpeg", str(tmp_path / "in.mp4"), 5.0, "", "", str(out)
    )
    assert result == str(out)
    ffmpeg_cmd = captured[-1]
    assert "-filter_complex" not in ffmpeg_cmd
    assert "[0:a]" not in ffmpeg_cmd
    assert "-map" in ffmpeg_cmd and "[0:v]" in ffmpeg_cmd


def test_single_clip_subtitle_audio_adds_filter_and_audio_map(tmp_path, monkeypatch):
    import subprocess

    out = tmp_path / "out.mp4"
    out.write_bytes(b"x")
    captured = []
    monkeypatch.setattr(subprocess, "run", _fake_subprocess(True, captured))
    EditorAgentPanelMixin._apply_single_clip_ffmpeg(
        None, "ffmpeg", str(tmp_path / "in.mp4"), 5.0, "hi", "", str(out)
    )
    ffmpeg_cmd = captured[-1]
    assert "-filter_complex" in ffmpeg_cmd
    assert "[0:a]" in ffmpeg_cmd
    assert "drawtext=" in " ".join(ffmpeg_cmd)


def test_single_clip_bgm_without_source_audio_uses_bgm_map(tmp_path, monkeypatch):
    import subprocess

    out = tmp_path / "out.mp4"
    out.write_bytes(b"x")
    bgm = tmp_path / "bgm.m4a"
    bgm.write_bytes(b"x")
    captured = []
    monkeypatch.setattr(subprocess, "run", _fake_subprocess(False, captured))
    EditorAgentPanelMixin._apply_single_clip_ffmpeg(
        None, "ffmpeg", str(tmp_path / "in.mp4"), 5.0, "", str(bgm), str(out)
    )
    ffmpeg_cmd = captured[-1]
    assert "[1:a]" in ffmpeg_cmd
    assert "[0:a]" not in ffmpeg_cmd
    assert "amix" not in " ".join(ffmpeg_cmd)


# ── 任务中心 ─────────────────────────────────────────────────


def test_cancel_queue_cancels_pending_and_running():
    mgr = BatchTaskManager(max_workers=1)
    qid = mgr.create_queue("pytest-cancel")
    mgr.add_task(qid, "one", "dummy", params={}, priority=TaskPriority.NORMAL)
    mgr.add_task(qid, "two", "dummy", params={}, priority=TaskPriority.NORMAL)
    queue = mgr.task_queues[qid]
    queue.tasks[0].status = TaskStatus.RUNNING
    mgr.cancel_queue(qid)
    assert queue.status == TaskStatus.CANCELLED
    assert [t.status for t in queue.tasks] == [TaskStatus.CANCELLED, TaskStatus.CANCELLED]


def test_execute_task_respects_cancelled_status():
    mgr = BatchTaskManager(max_workers=1)
    mgr.register_processor("dummy", lambda params, cb: {"status": "success"})
    task = BatchTask(
        task_id="t1", name="t", task_type="dummy", params={},
        priority=TaskPriority.NORMAL, status=TaskStatus.CANCELLED,
        progress=0.0, created_at=__import__("datetime").datetime.now(),
    )
    mgr._execute_task(task)
    assert task.status == TaskStatus.CANCELLED
    assert task.progress == 0.0


# ── 插件 / Ollama / 设置 ────────────────────────────────────


def test_plugin_static_precheck_rejects_dangerous_import_and_allows_safe(tmp_path):
    safe = tmp_path / "safe_plugin.py"
    safe.write_text("class Plugin:\n    pass\n", encoding="utf-8")
    assert pl._static_plugin_precheck(str(safe)) is None
    bad = tmp_path / "bad_plugin.py"
    bad.write_text("import subprocess\nclass Plugin:\n    pass\n", encoding="utf-8")
    assert "禁止导入" in pl._static_plugin_precheck(str(bad))
    missing = tmp_path / "missing_plugin.py"
    missing.write_text("VALUE = 1\n", encoding="utf-8")
    assert "Plugin" in pl._static_plugin_precheck(str(missing))


def test_plugin_module_name_is_namespaced(tmp_path):
    path = tmp_path / "same_name.py"
    path.write_text("class Plugin:\n    pass\n", encoding="utf-8")
    loader = pl.PluginLoader()
    module = loader._load_module(str(path))
    assert module is not None
    assert module.__name__.startswith("shiguang_plugin.")
    assert sys.modules.get(module.__name__) is module
    sys.modules.pop(module.__name__, None)


def test_ollama_save_config_normalizes_host_and_is_atomic(tmp_path):
    client = object.__new__(OllamaClient)
    client._config = OllamaConfig()
    client._config_file = str(tmp_path / "ollama_config.json")
    client._active_model = ""
    client.save_config(host="localhost:11434", port=11434, timeout=9)
    data = json.loads((tmp_path / "ollama_config.json").read_text(encoding="utf-8"))
    assert data["host"] == "http://localhost:11434"
    assert data["port"] == 11434
    assert data["timeout"] == 9
    assert not (tmp_path / "ollama_config.json.tmp").exists()


def test_env_diagnostics_collects_pure_data_without_ui(monkeypatch):
    class FFTool:
        @staticmethod
        def find_ffmpeg():
            return "C:/ffmpeg/bin/ffmpeg.exe"

        @staticmethod
        def find_ffprobe():
            return "C:/ffmpeg/bin/ffprobe.exe"

    class HW:
        @staticmethod
        def detect():
            return {"has_gpu": True, "gpu_vendor": "NVIDIA", "available_encoders": ["h264_nvenc"]}

    class Engine:
        def get_available_providers(self):
            return ["ollama", "openai"]

    fake_rm = types.SimpleNamespace(FFmpegTool=FFTool, HardwareDetector=HW)
    fake_ai = types.SimpleNamespace(AIEngine=Engine)

    def fake_import(name):
        return fake_rm if name == "render_manager" else (fake_ai if name == "ai_engine" else None)

    monkeypatch.setattr(settings_module, "_safe_import_core", fake_import)
    result = settings_module._collect_env_diagnostics()
    assert result["ffmpeg"][0] == "✅"
    assert result["ffprobe"][0] == "✅"
    assert result["gpu"][0] == "✅"
    assert result["ai"][0] == "✅"
    assert "ollama" in result["ai"][1]
