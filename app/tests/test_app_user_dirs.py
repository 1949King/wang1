# -*- coding: utf-8 -*-
"""启动期用户目录回退：正常环境不改动，主目录不可写时整体隔离。"""
from __future__ import annotations

import os

import app.core.app_user_dirs as AUD


def _set_user_env(monkeypatch, home, tmp_path):
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("SHIGUANG_USER_HOME", str(tmp_path / "fallback"))


def test_writable_user_dirs_are_untouched(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _set_user_env(monkeypatch, home, tmp_path)
    before = {k: os.environ.get(k) for k in AUD._ENV_KEYS}

    assert AUD.ensure_writable_user_dirs() is None
    assert {k: os.environ.get(k) for k in AUD._ENV_KEYS} == before


def test_unwritable_home_redirects_all_user_dirs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _set_user_env(monkeypatch, home, tmp_path)
    original = AUD._writable_dir

    def fake_writable(path):
        return False if os.path.abspath(path).startswith(os.path.abspath(str(home))) else original(path)

    monkeypatch.setattr(AUD, "_writable_dir", fake_writable)
    fallback = tmp_path / "fallback"

    got = AUD.ensure_writable_user_dirs()

    assert got == str(fallback)
    assert os.environ["USERPROFILE"] == str(fallback)
    assert os.environ["HOME"] == str(fallback)
    assert os.environ["APPDATA"] == str(fallback / "AppData" / "Roaming")
    assert os.environ["LOCALAPPDATA"] == str(fallback / "AppData" / "Local")
    assert os.path.expanduser("~") == str(fallback)
    assert (fallback / ".video_editor_cache").is_dir()


def test_redirect_is_idempotent(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _set_user_env(monkeypatch, home, tmp_path)
    original = AUD._writable_dir
    monkeypatch.setattr(
        AUD, "_writable_dir",
        lambda path: False if os.path.abspath(path).startswith(os.path.abspath(str(home))) else original(path),
    )

    assert AUD.ensure_writable_user_dirs() == str(tmp_path / "fallback")
    redirected = {k: os.environ.get(k) for k in AUD._ENV_KEYS}
    assert AUD.ensure_writable_user_dirs() is None
    assert {k: os.environ.get(k) for k in AUD._ENV_KEYS} == redirected


def test_explicit_skip_keeps_original_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    _set_user_env(monkeypatch, home, tmp_path)
    monkeypatch.setenv("SHIGUANG_SKIP_USER_DIR_FALLBACK", "1")
    before = {k: os.environ.get(k) for k in AUD._ENV_KEYS}

    assert AUD.ensure_writable_user_dirs() is None
    assert {k: os.environ.get(k) for k in AUD._ENV_KEYS} == before
