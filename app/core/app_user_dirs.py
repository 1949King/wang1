# -*- coding: utf-8 -*-
"""启动期用户目录可写性探针与隔离回退。

受控文件夹/只读用户配置环境下，Qt 与各业务模块会在构造期直接向
``~/.video_editor_cache``、``%APPDATA%``、``%LOCALAPPDATA%`` 写入，权限错误
会导致整个模块加载失败（例如 AI 画布加载出错）。入口在导入重型模块前调用
``ensure_writable_user_dirs``：正常环境零行为变化；只要有一处不可写，就把
用户级目录整体切到项目 ``data/user_home``（或临时目录），保持所有消费者对
``~`` / APPDATA / LOCALAPPDATA 的既有契约一致。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

_ENV_KEYS = ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA")


def _writable_dir(path: str) -> bool:
    """真实写入探针（os.access 在 Windows ACL 下会误报）。"""
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".sg_write_probe_{os.getpid()}")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def _fallback_candidates() -> list[str]:
    project_root = Path(__file__).resolve().parents[2]
    candidates = [
        str(os.environ.get("SHIGUANG_USER_HOME") or "").strip(),
        str(project_root / "data" / "user_home"),
        os.path.join(tempfile.gettempdir(), "shiguang_user_home"),
    ]
    return [c for c in candidates if c]


def _apply_fallback(root: str) -> bool:
    appdata = os.path.join(root, "AppData", "Roaming")
    localappdata = os.path.join(root, "AppData", "Local")
    required = [
        root,
        appdata,
        localappdata,
        os.path.join(root, ".video_editor_cache"),
        os.path.join(appdata, "AI短剧编辑器"),
        os.path.join(localappdata, "AI短剧编辑器"),
    ]
    if not all(_writable_dir(p) for p in required):
        return False
    os.environ.update(
        {
            "USERPROFILE": root,
            "HOME": root,
            "APPDATA": appdata,
            "LOCALAPPDATA": localappdata,
        }
    )
    return True


def ensure_writable_user_dirs() -> Optional[str]:
    """若默认用户目录不可写则重定向；返回采用的回退根，正常环境返回 None。"""
    if os.environ.get("SHIGUANG_SKIP_USER_DIR_FALLBACK") == "1":
        return None
    home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or os.path.expanduser("~")
    appdata = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    localappdata = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    required = [
        os.path.join(home, ".video_editor_cache"),
        os.path.join(appdata, "AI短剧编辑器"),
        os.path.join(localappdata, "AI短剧编辑器"),
    ]
    if all(_writable_dir(p) for p in required):
        return None
    for candidate in _fallback_candidates():
        if os.path.abspath(candidate) == os.path.abspath(home):
            continue
        if _apply_fallback(candidate):
            return candidate
    return None
