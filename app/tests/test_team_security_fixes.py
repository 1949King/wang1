# -*- coding: utf-8 -*-
"""安全路径/令牌、团队首人原子注册与模型无关的最小回归。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.core.security import PathSecurityChecker, SecureToken
from app.core.team_hub import Hub, OWNER_ROLE, VIEWER_ROLE


def test_session_token_is_hmac_signed_and_not_future_dated():
    token = SecureToken.generate_session_token()
    assert SecureToken.verify_session_token(token)
    ts, nonce, sig = token.split(".")
    assert not SecureToken.verify_session_token(f"{ts}.{nonce}.{sig}x")
    assert not SecureToken.verify_session_token("9999999999.any.any")


def test_allowed_directory_does_not_allow_sibling_prefix(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    sibling = tmp_path / "base_evil"
    sibling.mkdir()
    target = sibling / "evil.txt"
    target.write_text("x", encoding="utf-8")
    checker = PathSecurityChecker(allowed_base_dirs=[str(base)])
    result = checker.check_path(str(target), check_existence=False, check_permissions=False)
    assert result.is_safe is False


def test_first_member_owner_is_atomic(tmp_path):
    hub = Hub(str(tmp_path / "hub"))
    names = ["a", "b", "c", "d"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        infos = list(pool.map(lambda n: hub.register_member_with_first_owner(n), names))
    roles = [i["role"] for i in infos]
    assert roles.count(OWNER_ROLE) == 1
    assert roles.count(VIEWER_ROLE) == len(names) - 1
