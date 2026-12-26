# -*- coding: utf-8 -*-
"""团队协作中枢（Team Hub）—— **存储 + 逻辑层**，纯 stdlib，可单测。

## 为什么独立于 canvas_server（这条最容易被误判）

`canvas_server` 绑 `127.0.0.1:18765`，而它的路由能跑 GPU 推理、读写本机文件、
启动子进程。**把它 bind 到 0.0.0.0 就等于把整台机器交给局域网**。
团队协作真正需要的只是「文档同步 + 交接」，所以这里另起一个最小 HTTP 服务，
只认下列几个 JSON 端点，攻击面 = 文档读写。

## 数据模型

| 表 | 作用 |
|---|---|
| `member` | 成员（姓名 / 角色 / 令牌哈希） |
| `project` | 共享项目（当前 rev / 拥有者） |
| `version` | 历史版本（bundle 存**文件**，DB 只存 sha256 —— 画布 bundle 带 data URL 能到几十 MB，塞进 SQLite 会拖死它） |
| `claim` | 编辑锁（带过期，防止有人开着界面走了） |
| `handoff` | 交接单（谁交给谁 / 留言 / 状态） |
| `asset` | 附件登记（视频/图片/音频的字节存 `blobs/<sha256>.<ext>`，DB 只记元信息） |

## 附件为什么单独一层（2026-11-02）

bundle 是 JSON，媒体只能以两种形式进去：base64（1 张 512² 图 ≈ 300~500KB，
200 张就撞 100MB 上限）或本地路径（`/inbox_file/x.mp4`，**同事机上不存在 ⇒ 404**）。
所以大文件一律走 `asset`：字节按内容哈希独立存盘，bundle 里只留
`mediaIndex: { "/inbox_file/x.mp4": "<sha256>" }` 这张映射表，同事端渲染时
把本地路径改写成团队 URL。**同一份内容换台机器传两遍不会变成两份文件**（sha256 去重）。

## 三条纪律（与项目既有口径一致）

1. **冲突不静默合并**：push 带 `base_rev`，不等于当前 rev 就返回 `conflict` +
   双方作者，让界面提示「张三刚改过，要不要先拉」——**绝不自动 merge 画布图**；
2. **锁有 TTL**：认领（claim）默认 10 分钟过期，避免「同事下班没释放」导致项目死锁；
3. **令牌只存哈希**：LAN 里抓包能拿到明文，但库里不该有可直接重放的令牌。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

#: 项目名 / 成员名的长度上限（防止把 JSON 撑爆）
MAX_NAME = 64
#: 单个 bundle 的硬上限（100MB）：超过说明用户把视频塞进了 data URL，应走媒体库
MAX_BUNDLE_BYTES = 100 * 1024 * 1024
#: 单个附件的硬上限（512MB）：一条 1 分钟 1080p 成片约 50~200MB，够用；
#: 再大说明该走网盘而不是团队服务（8GB 机器流式落盘也不能让它扛几个 G）
MAX_ASSET_BYTES = 512 * 1024 * 1024
#: 附件名长度上限
MAX_ASSET_NAME = 120
#: 认领默认 TTL（秒）
DEFAULT_CLAIM_TTL = 600

#: 角色（2026-11-04 起**真正参与鉴权**，不再只是登记信息）。
#:
#: | 角色 | 能做什么 | 谁能给 |
#: |---|---|---|
#: | `owner`  | 全部 + 改别人角色 | 只有本机主人（`ensure_owner` 自举，一个团队一个） |
#: | `editor` | 读 + 改（推/拉/锁/历史/传素材/提批注） | 主人发的码默认给这个 |
#: | `viewer` | 只能读 + 提批注，改不了任何东西 | 发码时选「只看」，或没拿码直接进的人 |
#:
#: 为什么要分这三档而不是「有令牌就能干」：设计评审最常见的动作是**把工程发给甲方/外部人
#: 看**。以前只要给账号就是全权限 —— 客户能删你项目。现在给 viewer 就够。
OWNER_ROLE = "owner"
EDITOR_ROLE = "editor"
VIEWER_ROLE = "viewer"

#: 角色强弱（数字越大权限越多）。`allow_role` 只比这个数，不写 if 链。
_ROLE_RANK = {VIEWER_ROLE: 1, EDITOR_ROLE: 2, OWNER_ROLE: 3}


def role_rank(role: Any) -> int:
    """角色的权限等级；认不出的角色当 **viewer**（未知不等于高权限）。"""
    return _ROLE_RANK.get(str(role or "").strip().lower(), 1)


def allow_role(role: Any, need: str) -> bool:
    """`role` 够不够做 `need` 这件事。

    认不出的角色按 viewer 算 —— 这一条是**故意的不对称**：写错角色名时宁可少给权限
    （用户看到 403 会来问），也不要多给（他永远不会发现）。
    """
    return role_rank(role) >= role_rank(need)

#: 「最后一次活跃」的刷新节流（秒）。面板每 2 秒轮询多个端点，逐次写库没必要；
#: 20 秒粒度足够回答「他还在不在」，也不至于让一条空闲连接显示成掉线。
SEEN_THROTTLE = 20.0

#: 配对码有效期（秒）。**2 分钟**是刻意选的：念一串 6 位数给对方、对方输完，
#: 通常 15~30 秒；给太长等于给暴力枚举留窗口，给太短会当场过期。
PAIR_TTL = 120
#: 配对码位数（纯数字，首位不为 0 ⇒ 100 万以内 90 万种组合）
PAIR_LEN = 6

#: 单条批注的正文上限（字）。评审意见是给人读的一句话/一段话，2 千字够长；
#: 再长应该是文档或附件，塞进批注表只会让面板列表变成一堵墙。
MAX_COMMENT_BODY = 2000
#: `node_id` 上限。画布节点 id 是 `n_` + 十六进制那种，128 已经极宽松 ——
#: 卡上限是为了防止有人把整段 JSON 塞进来当 id。
MAX_COMMENT_NODE = 128

#: 附件扩展名白名单（**不信任客户端给的后缀**，宁可落 `.bin` 也不让 `..%2f` 之类穿透目录）
_ASSET_EXTS = frozenset([
    ".mp4", ".webm", ".mov", ".mkv", ".m4v",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac",
    ".json", ".txt", ".md", ".srt", ".csv",
])


class TeamError(Exception):
    """带 code 的业务错误（服务层据此映射 HTTP 状态码）。"""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class ConflictError(TeamError):
    def __init__(self, current_rev: int, author: str) -> None:
        super().__init__("conflict", "项目已被 %s 更新到第 %d 版" % (author or "他人", current_rev))
        self.current_rev = current_rev
        self.author = author


class LockedError(TeamError):
    def __init__(self, holder: str, expires_at: float) -> None:
        super().__init__("locked", "项目正被 %s 认领（%d 秒后过期）"
                         % (holder or "他人", max(0, int(expires_at - time.time()))))
        self.holder = holder
        self.expires_at = expires_at


def _now() -> float:
    return time.time()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(("shiguang-team:" + str(token)).encode("utf-8")).hexdigest()


# ── 版本差异（纯函数 · 可单测）──────────────────────────────
#: 节点里跟**内容**无关的 UI 状态。拖动/选中/重算测量值都不算「改了内容」——
#: 尤其是 `position`：React Flow 在布局回写时会带浮点微差，算进去就是满屏假差异。
_NODE_NOISE = frozenset([
    "selected", "dragging", "measured", "width", "height",
    "positionAbsolute", "position", "resizing",
])


def _node_payload(node: Any) -> str:
    """节点里参与差异判定的部分（去掉 UI 状态，键序稳定 ⇒ 可直接比字符串）。"""
    if not isinstance(node, dict):
        return repr(node)
    try:
        clean = {k: v for k, v in node.items() if k not in _NODE_NOISE}
        return json.dumps(clean, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        return repr(node)


def _node_title(node: Any) -> str:
    """给人看的节点名：优先 data.title，退到 type，最后「节点」。"""
    if isinstance(node, dict):
        data = node.get("data")
        if isinstance(data, dict):
            for k in ("title", "name", "label"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()[:40]
        t = node.get("type")
        if isinstance(t, str) and t.strip():
            return t.strip()[:40]
    return "节点"


def _clips_of(bundle: Any) -> List[dict]:
    if not isinstance(bundle, dict):
        return []
    tl = bundle.get("timeline")
    if not isinstance(tl, dict):
        return []
    cs = tl.get("clips")
    return [c for c in cs if isinstance(c, dict)] if isinstance(cs, list) else []


def _clip_key(clip: Any) -> str:
    """片段稳定主键：id 优先，path@start_time 兜底（与 project_snapshot 同口径）。"""
    if not isinstance(clip, dict):
        return ""
    cid = clip.get("id")
    if cid is not None and cid != "":
        return "id:" + str(cid)
    return "path:%s@%s" % (clip.get("path") or "", clip.get("start_time") or 0)


def _clip_payload(clip: Any) -> str:
    try:
        return json.dumps(clip, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        return repr(clip)


def _index_by(seq: Any, key_of) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not isinstance(seq, list):
        return out
    for item in seq:
        if not isinstance(item, dict):
            continue
        k = key_of(item)
        if k:
            out[k] = item
    return out


def diff_bundle(old: Any, new: Any) -> Dict[str, Any]:
    """两份 bundle 的摘要差异 —— 回答「同事到底改了哪」。

    只回**计数 + 少量标题**，不回整份内容：目的是让人一眼判断「要不要拉」，
    真要逐字比就自己拉下来看。
    """
    o = old if isinstance(old, dict) else {}
    n = new if isinstance(new, dict) else {}

    on = _index_by(o.get("nodes"), lambda x: str(x.get("id") or ""))
    nn = _index_by(n.get("nodes"), lambda x: str(x.get("id") or ""))
    n_added = [k for k in nn if k not in on]
    n_removed = [k for k in on if k not in nn]
    n_changed = [k for k in nn if k in on and _node_payload(on[k]) != _node_payload(nn[k])]

    oe = _index_by(o.get("edges"), lambda x: str(x.get("id") or ""))
    ne = _index_by(n.get("edges"), lambda x: str(x.get("id") or ""))
    e_added = [k for k in ne if k not in oe]
    e_removed = [k for k in oe if k not in ne]

    oc = _index_by(_clips_of(o), _clip_key)
    nc = _index_by(_clips_of(n), _clip_key)
    c_added = [k for k in nc if k not in oc]
    c_removed = [k for k in oc if k not in nc]
    c_changed = [k for k in nc if k in oc and _clip_payload(oc[k]) != _clip_payload(nc[k])]

    def titles(keys: List[str], idx: Dict[str, Any], limit: int = 6) -> List[str]:
        return [_node_title(idx[k]) for k in keys[:limit]]

    title_o = str(o.get("dramaTitle") or "")
    title_n = str(n.get("dramaTitle") or "")

    return {
        "nodes": {
            "added": len(n_added), "removed": len(n_removed), "changed": len(n_changed),
            "added_titles": titles(n_added, nn),
            "removed_titles": titles(n_removed, on),
            "changed_titles": titles(n_changed, nn),
        },
        "edges": {"added": len(e_added), "removed": len(e_removed)},
        "timeline": {
            "before": len(oc), "after": len(nc),
            "added": len(c_added), "removed": len(c_removed), "changed": len(c_changed),
        },
        "title": {"before": title_o, "after": title_n, "changed": title_o != title_n},
    }


class Hub:
    """团队中枢。线程安全（所有写操作在同一把锁内）。"""

    def __init__(self, root: str) -> None:
        self.root = os.path.abspath(root)
        self.projects_dir = os.path.join(self.root, "projects")
        #: 附件字节库（按内容哈希命名，跨项目共享去重）
        self.blobs_dir = os.path.join(self.root, "blobs")
        os.makedirs(self.projects_dir, exist_ok=True)
        os.makedirs(self.blobs_dir, exist_ok=True)
        self.db_path = os.path.join(self.root, "team.db")
        self._lock = threading.RLock()
        self._init_db()

    # ── 初始化 ──────────────────────────────────────────
    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS member (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'editor',
                    token_hash TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    last_seen REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS project (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    rev INTEGER NOT NULL DEFAULT 1,
                    updated_at REAL NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS version (
                    project_id TEXT NOT NULL,
                    rev INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    bytes INTEGER NOT NULL,
                    author_id TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    PRIMARY KEY (project_id, rev)
                );
                CREATE TABLE IF NOT EXISTS claim (
                    project_id TEXT PRIMARY KEY,
                    member_id TEXT NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS handoff (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    from_id TEXT NOT NULL,
                    to_id TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_handoff_to ON handoff (to_id, status);
                CREATE TABLE IF NOT EXISTS asset (
                    project_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'file',
                    mime TEXT NOT NULL DEFAULT '',
                    bytes INTEGER NOT NULL,
                    author_id TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    PRIMARY KEY (project_id, sha256)
                );
                -- 配对码（2026-11-02）：把「地址 + 凭据」压成 6 位数字，
                -- 同事不必再手填 http://192.168.x.x:18770（多屏协同那套思路）
                CREATE TABLE IF NOT EXISTS pairing (
                    code TEXT PRIMARY KEY,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    used_at REAL NOT NULL DEFAULT 0,
                    used_by TEXT NOT NULL DEFAULT '',
                    max_uses INTEGER NOT NULL DEFAULT 1,
                    uses INTEGER NOT NULL DEFAULT 0,
                    role TEXT NOT NULL DEFAULT 'editor'
                );
                -- 批注（2026-11-04）：设计评审的载体。
                -- 🔴 关键设计：**挂在 `node_id` 上，不是挂在整份文档上**。
                -- 挂文档上会退化成"聊天记录"（"第三卡那个字幕不对" 到底是哪个？），
                -- 挂节点上才能「点到那个图就看到那条意见」。node_id 是画布节点的
                -- 稳定 id，不是坐标 —— 坐标会随排版变，一改位置批注就漂走了。
                -- `node_id` 为空串表示「针对整份画布」的意见（比如"整体色调偏冷"）。
                CREATE TABLE IF NOT EXISTS comment (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    node_id TEXT NOT NULL DEFAULT '',
                    rev INTEGER NOT NULL DEFAULT 0,
                    author_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    resolved_at REAL NOT NULL DEFAULT 0,
                    resolved_by TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_comment_proj ON comment (project_id, created_at);
                """
            )
            self._migrate_asset_columns(conn)
            self._migrate_pairing_columns(conn)
            self._migrate_member_columns(conn)

    @staticmethod
    def _migrate_pairing_columns(conn: sqlite3.Connection) -> None:
        """给 `pairing` 补后来才加的列（幂等）。

        老库里的码都是「一人一次」，所以补列后要把已用过的行标成 `uses = 1`
        —— 否则那些行会显示成「还能加 1 人」，等于把废码说成活的。
        `role` 补列取 `editor`：老码当初发出去就是「能改的同事」，不是只读，
        升级后把他们降成 viewer 会让人莫名其妙改不动东西。
        """
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(pairing)").fetchall()}
        added_max = False
        if "max_uses" not in cols:
            conn.execute("ALTER TABLE pairing ADD COLUMN max_uses INTEGER NOT NULL DEFAULT 1")
            added_max = True
        if "uses" not in cols:
            conn.execute("ALTER TABLE pairing ADD COLUMN uses INTEGER NOT NULL DEFAULT 0")
            # 老语义：used_at>0 就是「用掉了」，等价于用满 1 次
            conn.execute("UPDATE pairing SET uses = 1 WHERE used_at > 0")
        elif added_max:
            conn.execute("UPDATE pairing SET max_uses = 1 WHERE max_uses < 1")
        if "role" not in cols:
            conn.execute("ALTER TABLE pairing ADD COLUMN role TEXT NOT NULL DEFAULT 'editor'")

    @staticmethod
    def _migrate_asset_columns(conn: sqlite3.Connection) -> None:
        """给 `asset` 补后来才加的列（幂等）。

        SQLite 没有 `ADD COLUMN IF NOT EXISTS`，所以先查 `PRAGMA table_info`。
        老库升级后列值取默认值，不需要回填 —— 早期上传的附件本来就没这些信息，
        编一个出来反而是假数据。
        """
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(asset)").fetchall()}
        #: 归属提示：来自哪个镜 / 哪个片段（`镜 03`），空串表示无从得知
        if "owner" not in cols:
            conn.execute("ALTER TABLE asset ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        #: 封面附件的 sha256（视频首帧），空串表示没有
        if "poster" not in cols:
            conn.execute("ALTER TABLE asset ADD COLUMN poster TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _migrate_member_columns(conn: sqlite3.Connection) -> None:
        """给 `member` 补 `last_seen`（幂等）。

        老库补完是 0 而不是「现在」—— 那些成员最后一次动是什么时候我们确实不知道，
        写个 now 出来会让所有人一升级就显示成「在线」，那是编的。
        """
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(member)").fetchall()}
        if "last_seen" not in cols:
            conn.execute("ALTER TABLE member ADD COLUMN last_seen REAL NOT NULL DEFAULT 0")

    # ── 成员 ────────────────────────────────────────────
    def register_member(self, name: str, role: str = "editor", member_id: str = "") -> Dict[str, Any]:
        """登记成员并返回**明文令牌**（只此一次，库里存哈希）。

        `member_id` 可外部指定：配对流程要先「作废配对码（同时记下谁用的）」再
        「注册成员」，没有 ID 就记不了 `used_by`；反过来先注册后作废，则坏码会
        留下一串幽灵成员。所以让调用方预生成 ID，顺序就顺了。
        """
        clean = str(name or "").strip()[:MAX_NAME]
        if not clean:
            raise TeamError("bad_name", "成员名不能为空")
        token = secrets.token_urlsafe(32)
        mid = str(member_id or "").strip() or ("m_" + secrets.token_hex(8))
        with self._lock, self._conn() as conn:
            now = _now()
            conn.execute(
                "INSERT INTO member (id, name, role, token_hash, created_at, last_seen)"
                " VALUES (?,?,?,?,?,?)",
                (mid, clean, str(role or "editor")[:32], _token_hash(token), now, now),
            )
        return {"member_id": mid, "name": clean, "role": role, "token": token}

    def register_member_with_first_owner(self, name: str, member_id: str = "") -> Dict[str, Any]:
        """原子判断首个成员并注册：空库第一个人才是 owner，其余为 viewer。"""
        clean = str(name or "").strip()[:MAX_NAME]
        if not clean:
            raise TeamError("bad_name", "成员名不能为空")
        token = secrets.token_urlsafe(32)
        mid = str(member_id or "").strip() or ("m_" + secrets.token_hex(8))
        with self._lock, self._conn() as conn:
            count = int(conn.execute("SELECT COUNT(*) AS n FROM member").fetchone()["n"])
            role = OWNER_ROLE if count == 0 else VIEWER_ROLE
            now = _now()
            conn.execute(
                "INSERT INTO member (id, name, role, token_hash, created_at, last_seen)"
                " VALUES (?,?,?,?,?,?)",
                (mid, clean, role, _token_hash(token), now, now),
            )
        return {"member_id": mid, "name": clean, "role": role, "token": token}

    def auth(self, token: str) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT id, name, role, last_seen FROM member WHERE token_hash = ?", (_token_hash(token),)
            ).fetchone()
            if not row:
                return None
            # 「谁还在」只能靠请求痕迹推：面板每 2 秒轮询好几个端点，每来一次就写一次库
            # 没必要，所以按 SEEN_THROTTLE 节流。返回值不带 last_seen（调用方要的是身份，
            # 不是活跃时间；要给前端看的走 members()）。
            now = _now()
            if now - float(row["last_seen"] or 0.0) >= SEEN_THROTTLE:
                conn.execute("UPDATE member SET last_seen = ? WHERE id = ?", (now, row["id"]))
        return {"id": row["id"], "name": row["name"], "role": row["role"]}

    def members(self) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT id, name, role, created_at, last_seen FROM member ORDER BY created_at"
            ).fetchall()
        return [dict(r) for r in rows]

    def member_count(self) -> int:
        """成员总数。用来判断「这是不是第一次加入」—— 第一个进来的人才是 owner。"""
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM member").fetchone()
        return int(row["n"] if row else 0)

    def set_member_role(self, actor_id: str, target_id: str, role: str) -> Dict[str, Any]:
        """改某个成员的角色。**只有 owner 能改**，而且改不了 owner 自己。

        为什么不让 owner 互改：这个团队模型是「一台机器一个主人」（`ensure_owner` 保证单例）。
        允许出现第二个 owner 之后，「谁是这台机器的主人」就没有答案了，而所有
        「本机主人」相关逻辑（出码、服务器开关）都建立在这个唯一性上。

        为什么允许降级：设计评审里客户看完一轮就该收回权限，让他变回 viewer 比
        踢出团队再重加一遍礼貌得多 —— 后者会丢他提过的批注归属。
        """
        want = EDITOR_ROLE if str(role or "").strip().lower() == EDITOR_ROLE else VIEWER_ROLE
        with self._lock, self._conn() as conn:
            actor = conn.execute("SELECT id, role FROM member WHERE id = ?", (actor_id,)).fetchone()
            if actor is None or str(actor["role"]) != OWNER_ROLE:
                raise TeamError("forbidden", "只有本机主人能改成员角色")
            target = conn.execute("SELECT id, role FROM member WHERE id = ?", (target_id,)).fetchone()
            if target is None:
                raise TeamError("not_found", "没有这个成员（他可能已经被移除了）")
            if str(target["role"]) == OWNER_ROLE:
                raise TeamError("forbidden", "本机主人的角色不能让渡 —— 团队始终只有一个主人")
            conn.execute("UPDATE member SET role = ? WHERE id = ?", (want, target_id))
            row = conn.execute(
                "SELECT id, name, role, created_at, last_seen FROM member WHERE id = ?", (target_id,)
            ).fetchone()
        return dict(row)

    def member_by_role(self, role: str) -> Optional[Dict[str, Any]]:
        """按角色取最早的一位成员（没有就 None）。给「本机主人」这类单例角色用。"""
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT id, name, role FROM member WHERE role = ? ORDER BY created_at LIMIT 1",
                (str(role or ""),),
            ).fetchone()
        return dict(row) if row else None

    def ensure_owner(self, name: str = "") -> Dict[str, Any]:
        """保证本机有一个 `owner` 成员，并回一份**新的**明文令牌。

        为什么需要它：面板要出配对码/邀请链接就得有 Bearer（`created_by` 记谁发的），
        而令牌只存哈希、原样取不回来。于是老流程变成「启动服务 → 手填自己地址 →
        点加入自己 → 才能发码」，把用户绊在第一步。这里由服务端直接把主人认了。

        三级策略（兼容老库，别造出第二个人）：
          ① 已有 owner  → 换令牌，`member_id` 不变（项目归属/历史版本都挂在它上面）
          ② 没有 owner 但有成员 → 把**最早那位**提升为 owner（服务器通常就是第一个加入的人），
             否则会凭空多出一个「本机主人」，成员列表里两个人长得一样
          ③ 一个成员都没有 → 新建

        ⚠️ 每次都换令牌 ⇒ 调用方必须**先拿盘上的令牌试 `auth()`**，还有效就复用；
        否则每轮询一次就把自己别处的会话踢掉（见 `canvas_routes_team._owner_cred`）。
        """
        token = secrets.token_urlsafe(32)
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT id, name FROM member WHERE role = ? ORDER BY created_at LIMIT 1",
                (OWNER_ROLE,),
            ).fetchone()
            promoted = False
            if row is None:
                row = conn.execute(
                    "SELECT id, name FROM member ORDER BY created_at LIMIT 1"
                ).fetchone()
                promoted = row is not None
            if row is not None:
                mid = str(row["id"])
                conn.execute(
                    "UPDATE member SET role = ?, token_hash = ? WHERE id = ?",
                    (OWNER_ROLE, _token_hash(token), mid),
                )
                return {"member_id": mid, "name": str(row["name"]), "role": OWNER_ROLE,
                        "token": token, "created": False, "promoted": promoted}
        info = self.register_member(name or "本机主人", role=OWNER_ROLE)
        return {**info, "created": True, "promoted": False}

    # ── 配对码（2026-11-02）───────────────────────────────
    #
    # 借「多屏协同」的思路：把**地址 + 凭据**压成一串 6 位数。
    # 同事不用再手填 `http://192.168.1.4:18770` —— 那是整个加入流程里唯一
    # 真正需要「技术知识」的一步，而它恰好最容易出错（IP 变了、少打一位、
    # 用了 127.0.0.1）。
    #
    # 三条纪律：
    #   ① **限次**：默认一人一次（`max_uses=1`），也能一次请 3、5 个人 —— 工作室
    #      三个人要加，不该让主人念三遍码。用满即废，截图发群里也顶多用满配额；
    #   ② **短命**：120 秒，够念给同事，不够暴力枚举（6 位 = 90 万组合，
    #      配合服务层的失败限速，穷举不现实）；
    #   ③ **可复用同一张**：同一个人连着点两次不该换号 —— 用户念到一半、
    #      或者同事正要输，码变了就是白念；
    #   ④ **可主动作废**：念给了错的人（隔壁工位那种），一键废掉比干等 120 秒强。

    @staticmethod
    def _pairing_public(row: Any, now: float) -> Dict[str, Any]:
        """一行配对码 → 对外形状（含「还能加几人 / 已用几次 / 是废了还是过期了」）。

        `revoked` 与 `exhausted` 必须分开：一个是人主动废的，一个是配额用完，
        界面上要说清是哪种 —— 都糊成「已失效」的话，人不知道该重新出码还是
        该等同事重试。
        """
        max_uses = max(1, int(row["max_uses"] or 1))
        uses = max(0, int(row["uses"] or 0))
        left = max(0, max_uses - uses)
        used_at = float(row["used_at"] or 0)
        expires = float(row["expires_at"])
        expired = expires <= now
        return {
            "code": str(row["code"]),
            "created_by": str(row["created_by"] or ""),
            "used_by": str(row["used_by"] or ""),
            #: 用这张码进来的人是什么角色（`editor` 能改 / `viewer` 只看）
            "role": str(row["role"] or EDITOR_ROLE),
            "max_uses": max_uses,
            "uses": uses,
            "remaining": left,
            "expires_at": expires,
            "exhausted": left <= 0,
            "expired": expired,
            "revoked": used_at > 0 and left > 0,
            "alive": left > 0 and used_at <= 0 and not expired,
        }

    def create_pairing(
        self, member_id: str, ttl: float = PAIR_TTL, max_uses: int = 1, role: str = EDITOR_ROLE
    ) -> Dict[str, Any]:
        """生成（或复用）一张配对码。

        `max_uses` = 这张码能请几个人（夹在 1~9）。**要更多人时会作废旧码**：
        配额只能往上加不能半路改 —— 否则「已请 2 人」的码被改成「只能请 1 人」
        就成了自相矛盾的状态。调用方拿到 `replaced=True` 要如实提示「旧码作废了」。

        `role` = 用这张码进来的人是什么角色。只允许 `editor` / `viewer`：
        **码不能发 owner**（主人只有一个，得靠 `ensure_owner` 自举，不能靠转发链接长出来）。
        角色和名额一样，是「码的属性」—— 复用旧码时沿用旧码的 role，不改它：
        同一串数字不能对甲是可改、对乙是只读。
        """
        now = _now()
        span = max(30.0, float(ttl or PAIR_TTL))
        want = max(1, min(int(max_uses or 1), 9))
        want_role = VIEWER_ROLE if str(role or "").strip().lower() == VIEWER_ROLE else EDITOR_ROLE
        with self._lock, self._conn() as conn:
            # 顺手清掉一天前的死码，别让这张表无限长
            conn.execute("DELETE FROM pairing WHERE expires_at < ?", (now - 86400,))
            row = conn.execute(
                "SELECT * FROM pairing WHERE created_by = ?"
                " AND used_at = 0 AND expires_at > ? AND uses < max_uses"
                " ORDER BY created_at DESC LIMIT 1",
                (member_id, now),
            ).fetchone()
            replaced = False
            if row is not None:
                if int(row["max_uses"] or 1) >= want and str(row["role"] or "") == want_role:
                    return {**self._pairing_public(row, now), "ttl": int(row["expires_at"] - now),
                            "reused": True, "replaced": False}
                # 名额不够、或者要的角色不一样：废掉它再发新的（不然会出现两张并存的活码）
                conn.execute("UPDATE pairing SET used_at = ? WHERE code = ?", (now, row["code"]))
                replaced = True
            for _ in range(32):
                code = str(secrets.randbelow(900000) + 100000)
                try:
                    conn.execute(
                        "INSERT INTO pairing (code, created_by, created_at, expires_at,"
                        " max_uses, uses, role) VALUES (?,?,?,?,?,0,?)",
                        (code, member_id, now, now + span, want, want_role),
                    )
                    fresh = conn.execute("SELECT * FROM pairing WHERE code = ?", (code,)).fetchone()
                    return {**self._pairing_public(fresh, now), "ttl": int(span),
                            "reused": False, "replaced": replaced}
                except sqlite3.IntegrityError:
                    continue        # 撞上别人正在用的码，换一个（概率 1/90 万，真撞过就重试）
        raise TeamError("pair_busy", "生成配对码失败：连续撞号，稍等一秒再点一次")

    def pairing_alive(self, code: str) -> bool:
        """这张码还能用吗（未过期、没被作废、名额还有）。**只读**：不该在这条路径上消耗它。"""
        clean = str(code or "").strip()
        if not clean:
            return False
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM pairing WHERE code = ? AND used_at = 0"
                " AND expires_at > ? AND uses < max_uses",
                (clean, _now()),
            ).fetchone()
        return row is not None

    def pairing_info(self, code: str) -> Optional[Dict[str, Any]]:
        """查一张码的完整状态（手机落地页 / 面板轮询用）。不存在回 `None`。"""
        clean = str(code or "").strip()
        if not clean:
            return None
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM pairing WHERE code = ?", (clean,)).fetchone()
        return self._pairing_public(row, now) if row is not None else None

    def latest_pairing(self, member_id: str) -> Optional[Dict[str, Any]]:
        """我这个成员手上**还能用**的那张码；没有回 `None`。

        **只读**：面板每 2 秒轮询一次，绝不能顺手新建一张 —— 那会让人每隔
        两秒就看到一个新号码。
        """
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM pairing WHERE created_by = ?"
                " AND used_at = 0 AND expires_at > ? AND uses < max_uses"
                " ORDER BY created_at DESC LIMIT 1",
                (member_id, now),
            ).fetchone()
        return self._pairing_public(row, now) if row is not None else None

    def last_pairing(self, member_id: str) -> Optional[Dict[str, Any]]:
        """我这个成员**最近一张**码（活死都算，只看 10 分钟内）。

        存在的理由：码被用满/作废之后，面板还得说清「刚才那张 229140 已经请满 3 人」。
        只回「没有活码」的话，人就不知道该重新出码还是该等同事重试。
        """
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM pairing WHERE created_by = ? AND expires_at > ?"
                " ORDER BY created_at DESC LIMIT 1",
                (member_id, now - 600),
            ).fetchone()
        return self._pairing_public(row, now) if row is not None else None

    def pairing_revoke(self, code: str, member_id: str = "") -> Dict[str, Any]:
        """主动作废一张码（只能废自己发的）。

        和「用满」区分开记：`used_at` 只表示「不再可用」，配额用没用完看 `uses`。
        """
        clean = str(code or "").strip()
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM pairing WHERE code = ?", (clean,)).fetchone()
            if row is None:
                raise TeamError("not_found", "没有这张配对码")
            if member_id and str(row["created_by"]) != str(member_id):
                raise TeamError("bad_owner", "这张码不是你发的，作废不了")
            if float(row["used_at"] or 0) > 0:
                return {**self._pairing_public(row, now), "revoked": False}   # 已经是废的，幂等
            conn.execute("UPDATE pairing SET used_at = ? WHERE code = ?", (now, clean))
            row = conn.execute("SELECT * FROM pairing WHERE code = ?", (clean,)).fetchone()
        return {**self._pairing_public(row, now), "revoked": True}

    def pairing_claim(self, code: str, member_id: str = "") -> Dict[str, Any]:
        """兑换配对码：校验通过就**消耗一个名额**，返回码的元信息。

        名额与校验放在同一把锁 + 同一事务里「先查后改」：sqlite 的 rowcount 在
        并发下不够直观，而这种码被两个人同时输错/同时输对，都是真会发生的事。
        """
        clean = str(code or "").strip()
        now = _now()
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM pairing WHERE code = ?", (clean,)).fetchone()
            if row is None:
                raise TeamError("bad_code", "配对码不对：是 6 位数字，核对一下再输")
            info = self._pairing_public(row, now)
            if info["revoked"]:
                raise TeamError("code_revoked", "这张配对码被主人作废了，让他重新出一个")
            if info["exhausted"]:
                raise TeamError("code_used", "这个配对码已经用完了，让同事再点一次「让同事加入」")
            if info["expired"]:
                raise TeamError("code_expired", "配对码过期了（只有 %d 分钟），让同事重新生成一个"
                                % (PAIR_TTL // 60))
            uses = info["uses"] + 1
            # 用满就把 used_at 一起写掉：这样「还有没有活码」只需看 used_at 一处
            conn.execute(
                "UPDATE pairing SET uses = ?, used_by = ?, used_at = ? WHERE code = ?",
                (uses, member_id, now if uses >= info["max_uses"] else 0.0, clean),
            )
            row = conn.execute("SELECT * FROM pairing WHERE code = ?", (clean,)).fetchone()
        return self._pairing_public(row, now)

    # ── 项目 / 版本 ─────────────────────────────────────
    def _project_row(self, project_id: str) -> sqlite3.Row:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise TeamError("not_found", "项目不存在：%s" % project_id)
        return row

    def _bundle_path(self, project_id: str, rev: int) -> str:
        return os.path.join(self.projects_dir, project_id, "rev-%04d.json" % int(rev))

    def _write_bundle(self, project_id: str, rev: int, bundle: Any) -> Tuple[str, int]:
        raw = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_BUNDLE_BYTES:
            raise TeamError("too_large", "工程过大（%.1fMB > %dMB），请先清理叠卡大图"
                            % (len(raw) / 1048576.0, MAX_BUNDLE_BYTES // 1048576))
        d = os.path.join(self.projects_dir, project_id)
        os.makedirs(d, exist_ok=True)
        path = self._bundle_path(project_id, rev)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
        return _sha256(raw), len(raw)

    def create_project(self, name: str, owner_id: str, bundle: Any) -> Dict[str, Any]:
        clean = str(name or "").strip()[:MAX_NAME]
        if not clean:
            raise TeamError("bad_name", "项目名不能为空")
        pid = "p_" + secrets.token_hex(8)
        sha, size = self._write_bundle(pid, 1, bundle)
        ts = _now()
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO project (id, name, owner_id, rev, updated_at, created_at) VALUES (?,?,?,?,?,?)",
                (pid, clean, owner_id, 1, ts, ts),
            )
            conn.execute(
                "INSERT INTO version (project_id, rev, sha256, bytes, author_id, message, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (pid, 1, sha, size, owner_id, "初始版本", ts),
            )
        return {"project_id": pid, "name": clean, "rev": 1, "sha256": sha, "bytes": size}

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT p.*, m.name AS owner_name FROM project p"
                " LEFT JOIN member m ON m.id = p.owner_id ORDER BY p.updated_at DESC"
            ).fetchall()
            # 认领人**要显示名字**：`claim` 表存的是 member_id，直接吐出来
            # 界面上就是「🔒 m_fb5c19f919ff85c6 在改」—— 用户读不出这是谁
            # （2026-11-05 端到端实测发现，画布面板与小窗同时中招）。
            claim_rows = conn.execute(
                "SELECT c.project_id, c.expires_at, c.member_id, m.name AS holder_name"
                " FROM claim c LEFT JOIN member m ON m.id = c.member_id"
                " WHERE c.expires_at > ?", (_now(),)
            ).fetchall()
            claims = {r["project_id"]: r for r in claim_rows}
        out = []
        for r in rows:
            c = claims.get(r["id"])
            out.append({
                "project_id": r["id"], "name": r["name"], "rev": int(r["rev"]),
                "owner": r["owner_name"] or r["owner_id"],
                "updated_at": float(r["updated_at"]),
                "claimed_by": (c["holder_name"] or c["member_id"]) if c else "",
                "claim_expires_at": float(c["expires_at"]) if c else 0.0,
            })
        return out

    def get_bundle(self, project_id: str, rev: int = 0) -> Dict[str, Any]:
        row = self._project_row(project_id)
        target = int(rev or row["rev"])
        path = self._bundle_path(project_id, target)
        if not os.path.isfile(path):
            raise TeamError("not_found", "版本不存在：rev=%d" % target)
        with open(path, "rb") as f:
            bundle = json.loads(f.read().decode("utf-8"))
        return {"project_id": project_id, "name": row["name"], "rev": target,
                "latest_rev": int(row["rev"]), "bundle": bundle}

    def push(self, project_id: str, member_id: str, bundle: Any,
             base_rev: int = 0, message: str = "") -> Dict[str, Any]:
        """上传新版本。`base_rev` 与当前 rev 不符 ⇒ Conflict（不自动合并）。"""
        with self._lock:
            row = self._project_row(project_id)
            current = int(row["rev"])
            base = int(base_rev or 0)
            if base and base != current:
                author = self._author_of(project_id, current)
                raise ConflictError(current, author)
            return self._publish(project_id, member_id, bundle, current + 1, message)

    def _publish(self, project_id: str, member_id: str, bundle: Any,
                 new_rev: int, message: str = "") -> Dict[str, Any]:
        """把一份 bundle 落成第 `new_rev` 版。**调用方必须已持有 `self._lock`**
        （`push` 与 `rollback` 共用这里，避免两条路各写一遍插入语句、日后漏改一边）。"""
        sha, size = self._write_bundle(project_id, new_rev, bundle)
        ts = _now()
        with self._conn() as conn:
            conn.execute("UPDATE project SET rev = ?, updated_at = ? WHERE id = ?",
                         (new_rev, ts, project_id))
            conn.execute(
                "INSERT INTO version (project_id, rev, sha256, bytes, author_id, message, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (project_id, new_rev, sha, size, member_id, str(message or "")[:500], ts),
            )
        return {"project_id": project_id, "rev": new_rev, "sha256": sha, "bytes": size}

    def rollback(self, project_id: str, member_id: str, to_rev: int,
                 base_rev: int = 0) -> Dict[str, Any]:
        """把历史版本 `to_rev` 的内容**重新发布成最新版**。

        为什么不是「删掉后面的版本、把指针退回去」：那会把同事在这之后做的工作直接
        抹掉，而回滚的人往往只想救自己那一版、并不想删别人的。所以历史**只增不删** ——
        回滚＝又提交了一版，内容是旧的，备注写清「回滚到 rev N」。事后想再回到回滚前
        的那一版，rev 还在列表里。

        `base_rev` 与当前 rev 不符 ⇒ Conflict：不让「看着 rev 3 的旧界面」把别人后来
        提交的 rev 4 一起盖掉。
        """
        with self._lock:
            row = self._project_row(project_id)
            current = int(row["rev"])
            target = int(to_rev or 0)
            if target < 1 or target > current:
                raise TeamError("not_found", "版本不存在：rev=%d" % target)
            if target == current:
                raise TeamError("noop", "rev %d 已经是最新版了，不用回滚" % target)
            base = int(base_rev or 0)
            if base and base != current:
                raise ConflictError(current, self._author_of(project_id, current))
            # 源版本的文件要先读得出来：删过 data 目录时宁可在这里报错，
            # 也不要「回滚成功」却发现新版本内容是空的。
            src = self._read_bundle(project_id, target)
            src_meta = next((v for v in self.versions(project_id) if v["rev"] == target), {})
            note = "回滚到 rev %d（%s）" % (target, src_meta.get("author") or "同事")
            res = self._publish(project_id, member_id, src, current + 1, note)
        return {**res, "rolled_back_to": target}

    def _author_of(self, project_id: str, rev: int) -> str:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT m.name FROM version v LEFT JOIN member m ON m.id = v.author_id"
                " WHERE v.project_id = ? AND v.rev = ?",
                (project_id, rev),
            ).fetchone()
        return str(row["name"]) if row and row["name"] else ""

    def versions(self, project_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT v.*, m.name AS author_name FROM version v"
                " LEFT JOIN member m ON m.id = v.author_id"
                " WHERE v.project_id = ? ORDER BY v.rev DESC",
                (project_id,),
            ).fetchall()
        return [{"rev": int(r["rev"]), "sha256": r["sha256"], "bytes": int(r["bytes"]),
                 "author": r["author_name"] or r["author_id"],
                 "message": r["message"], "created_at": float(r["created_at"])} for r in rows]

    def _read_bundle(self, project_id: str, rev: int) -> Any:
        path = self._bundle_path(project_id, rev)
        if not os.path.isfile(path):
            raise TeamError("not_found", "版本不存在：rev=%d" % int(rev))
        with open(path, "rb") as f:
            return json.loads(f.read().decode("utf-8"))

    def diff(self, project_id: str, from_rev: int, to_rev: int) -> Dict[str, Any]:
        """对比两个版本，给「同事到底改了哪」一个能读的答案。

        为什么不让前端拉两个 bundle 自己比：一个含内嵌图的 bundle 几十 MB，
        拉两遍只为看差异是浪费。这里在服务端读文件比对，只回摘要。
        """
        row = self._project_row(project_id)
        latest = int(row["rev"])
        a = int(from_rev or 0)
        b = int(to_rev or 0)
        # 0 = 不指定（界面默认走这条），不是「第 0 版」
        if b <= 0:
            b = latest
        if a <= 0:
            a = max(1, b - 1)
        # 🔴 超范围的 rev **报错而不是悄悄夹到最新**：夹了会给出一份「看起来对、
        # 其实不是你问的那两版」的差异，比报错难查得多。
        if a < 1 or b < 1:
            raise TeamError("not_found", "版本不存在：rev=%d" % (a if a < 1 else b))
        if a > latest or b > latest:
            raise TeamError("not_found", "版本不存在：rev %d（最新 rev %d）"
                            % (a if a > latest else b, latest))
        if a > b:
            a, b = b, a      # 传反了不报错，交换即可
        if a == b:
            return {"project_id": project_id, "from_rev": a, "to_rev": b,
                    "revisions": 0, "same": True, "nodes": {}, "edges": {},
                    "timeline": {}, "title": {}}
        return {"project_id": project_id, "revisions": b - a, "same": False,
                **diff_bundle(self._read_bundle(project_id, a),
                              self._read_bundle(project_id, b)),
                "from_rev": a, "to_rev": b}

    # ── 认领（编辑锁）──────────────────────────────────
    def claim(self, project_id: str, member_id: str, ttl: int = DEFAULT_CLAIM_TTL) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM claim WHERE project_id = ?", (project_id,)).fetchone()
            now = _now()
            if row is not None and row["member_id"] != member_id and float(row["expires_at"]) > now:
                holder = self._member_name(row["member_id"])
                raise LockedError(holder, float(row["expires_at"]))
            expires = now + max(30, int(ttl))
            conn.execute(
                "INSERT INTO claim (project_id, member_id, expires_at) VALUES (?,?,?)"
                " ON CONFLICT(project_id) DO UPDATE SET member_id = excluded.member_id,"
                " expires_at = excluded.expires_at",
                (project_id, member_id, expires),
            )
        return {"project_id": project_id, "member_id": member_id, "expires_at": expires}

    def release(self, project_id: str, member_id: str) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM claim WHERE project_id = ?", (project_id,)).fetchone()
            if row is not None and row["member_id"] != member_id:
                raise TeamError("locked", "锁在 %s 手上，不能代释放" % self._member_name(row["member_id"]))
            conn.execute("DELETE FROM claim WHERE project_id = ?", (project_id,))
        return {"project_id": project_id, "released": True}

    def _member_name(self, member_id: str) -> str:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT name FROM member WHERE id = ?", (member_id,)).fetchone()
        return str(row["name"]) if row else ""

    # ── 交接 ────────────────────────────────────────────
    def handoff(self, project_id: str, from_id: str, to_id: str, message: str = "") -> Dict[str, Any]:
        if not self._member_name(to_id):
            raise TeamError("bad_target", "交接对象不存在")
        hid = "h_" + secrets.token_hex(8)
        ts = _now()
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO handoff (id, project_id, from_id, to_id, message, status, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (hid, project_id, from_id, to_id, str(message or "")[:500], "pending", ts),
            )
            # 交接即释放锁：接手的人要能立刻认领
            conn.execute("DELETE FROM claim WHERE project_id = ?", (project_id,))
        return {"handoff_id": hid, "project_id": project_id, "to": to_id, "status": "pending"}

    def inbox(self, member_id: str) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT h.*, p.name AS project_name, m.name AS from_name FROM handoff h"
                " LEFT JOIN project p ON p.id = h.project_id"
                " LEFT JOIN member m ON m.id = h.from_id"
                " WHERE h.to_id = ? AND h.status = 'pending' ORDER BY h.created_at DESC",
                (member_id,),
            ).fetchall()
        return [{"handoff_id": r["id"], "project_id": r["project_id"],
                 "project_name": r["project_name"] or "", "from": r["from_name"] or r["from_id"],
                 "message": r["message"], "created_at": float(r["created_at"])} for r in rows]

    def ack_handoff(self, handoff_id: str, member_id: str) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM handoff WHERE id = ?", (handoff_id,)).fetchone()
            if row is None:
                raise TeamError("not_found", "交接单不存在")
            if row["to_id"] != member_id:
                raise TeamError("forbidden", "只能确认发给自己的交接")
            conn.execute("UPDATE handoff SET status = 'accepted' WHERE id = ?", (handoff_id,))
        return {"handoff_id": handoff_id, "status": "accepted"}

    # ── 附件（视频 / 图片 / 音频 / 剧本文件）───────────
    @staticmethod
    def _safe_ext(name: str) -> str:
        """只从**白名单**取后缀：客户端给的名字不进路径，防目录穿透。"""
        ext = os.path.splitext(str(name or ""))[1].lower()
        return ext if ext in _ASSET_EXTS else ".bin"

    def _asset_path(self, project_id: str, sha: str, name: str = "") -> str:
        # 一个 sha 一种扩展名：首次落盘时定下，后续按同样规则算，不依赖调用方传 name
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT name FROM asset WHERE project_id = ? AND sha256 = ?", (project_id, sha)
            ).fetchone()
        ext = self._safe_ext(str(row["name"]) if row else name)
        # blobs 全局共享（不含 project_id）：跨项目同一份素材只占一份盘
        return os.path.join(self.blobs_dir, sha + ext)

    def _upsert_asset(self, project_id: str, sha: str, name: str, kind: str,
                      mime: str, size: int, member_id: str,
                      owner: str = "", poster: str = "") -> Dict[str, Any]:
        clean = str(name or "").strip()[:MAX_ASSET_NAME] or (sha[:12] + ".bin")
        clean_owner = str(owner or "").strip()[:MAX_ASSET_NAME]
        clean_poster = str(poster or "").strip()[:64]
        ts = _now()
        with self._lock, self._conn() as conn:
            has_project = conn.execute("SELECT 1 FROM project WHERE id = ?", (project_id,)).fetchone()
            if has_project is None:
                raise TeamError("not_found", "项目不存在：%s" % project_id)
            # 空值不覆盖已记下的信息：同一份素材会被多个节点引用，后一次上传
            # 往往没带 owner/poster，不该把前一次记的抹掉。
            conn.execute(
                "INSERT INTO asset (project_id, sha256, name, kind, mime, bytes, author_id,"
                " created_at, owner, poster) VALUES (?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(project_id, sha256) DO UPDATE SET name = excluded.name,"
                " kind = excluded.kind, mime = excluded.mime,"
                " owner = CASE WHEN excluded.owner != '' THEN excluded.owner ELSE asset.owner END,"
                " poster = CASE WHEN excluded.poster != '' THEN excluded.poster ELSE asset.poster END",
                (project_id, sha, clean, str(kind or "file")[:16], str(mime or "")[:120],
                 int(size), member_id, ts, clean_owner, clean_poster),
            )
        return {"sha256": sha, "name": clean, "kind": str(kind or "file")[:16],
                "mime": str(mime or "")[:120], "bytes": int(size),
                "owner": clean_owner, "poster": clean_poster}

    def save_asset(self, project_id: str, member_id: str, name: str, data: bytes,
                   kind: str = "file", mime: str = "",
                   owner: str = "", poster: str = "") -> Dict[str, Any]:
        """小文件路径（≤ 单测 / 截图）：整块进内存，落盘后登记。"""
        raw = bytes(data or b"")
        if not raw:
            raise TeamError("bad_asset", "附件内容为空（0 字节不登记，免得同事点开是白屏）")
        if len(raw) > MAX_ASSET_BYTES:
            raise TeamError("too_large", "附件过大（%.0fMB > %dMB），成片请先压缩或走网盘"
                            % (len(raw) / 1048576.0, MAX_ASSET_BYTES // 1048576))
        sha = _sha256(raw)
        path = self._asset_path(project_id, sha, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.isfile(path):
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, path)
        return self._upsert_asset(project_id, sha, name, kind, mime, len(raw), member_id,
                                  owner, poster)

    def commit_asset_file(self, project_id: str, member_id: str, name: str,
                          tmp_path: str, sha: str, size: int,
                          kind: str = "file", mime: str = "",
                          owner: str = "", poster: str = "") -> Dict[str, Any]:
        """生产路径：服务层**边收边写**到 tmp 后调这里收编（512MB 视频不进内存）。"""
        if size <= 0:
            try:
                os.remove(tmp_path)
            except OSError:
                # 清理临时文件失败不该盖住真正的错误（0 字节），但也不能静默
                logger.debug("[team] 临时文件清理失败 %s", tmp_path, exc_info=True)
            raise TeamError("bad_asset", "附件内容为空（0 字节不登记）")
        if size > MAX_ASSET_BYTES:
            try:
                os.remove(tmp_path)
            except OSError:
                logger.debug("[team] 临时文件清理失败 %s", tmp_path, exc_info=True)
            raise TeamError("too_large", "附件过大（%.0fMB > %dMB），成片请先压缩或走网盘"
                            % (size / 1048576.0, MAX_ASSET_BYTES // 1048576))
        path = self._asset_path(project_id, sha, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(path):
            os.remove(tmp_path)          # 内容已存在（跨机器重传），tmp 丢掉即可
        else:
            os.replace(tmp_path, path)
        return self._upsert_asset(project_id, sha, name, kind, mime, size, member_id,
                                  owner, poster)

    def list_assets(self, project_id: str) -> List[Dict[str, Any]]:
        """项目里的附件（**封面附件不列出来**）。

        封面本身也是一张附件（这样同事那边也能拿到那张 JPEG），但它对用户没有
        独立意义 —— 列出来只会变成「成片.mp4 / 成片.mp4.poster.jpg」两行，
        把本来要解决的「分不清哪个是哪个」又变成「多了一倍的条目」。
        规则：谁的 sha 被别的行 `poster` 引用，谁就不进列表（仍可按 sha 取字节）。
        """
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT a.*, m.name AS author_name FROM asset a"
                " LEFT JOIN member m ON m.id = a.author_id"
                " WHERE a.project_id = ?"
                "   AND a.sha256 NOT IN (SELECT poster FROM asset"
                "                         WHERE project_id = ? AND poster != '')"
                " ORDER BY a.created_at",
                (project_id, project_id),
            ).fetchall()
        return [{"sha256": r["sha256"], "name": r["name"], "kind": r["kind"],
                 "mime": r["mime"], "bytes": int(r["bytes"]),
                 "author": r["author_name"] or r["author_id"],
                 "created_at": float(r["created_at"]),
                 "owner": r["owner"] or "", "poster": r["poster"] or ""} for r in rows]

    def asset_path_of(self, project_id: str, sha: str) -> Tuple[str, Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM asset WHERE project_id = ? AND sha256 = ?", (project_id, sha)
            ).fetchone()
        if row is None:
            raise TeamError("not_found", "附件不存在：%s" % sha[:12])
        path = os.path.join(self.blobs_dir, row["sha256"] + self._safe_ext(row["name"]))
        if not os.path.isfile(path):
            # 登记还在但文件没了（手删 blobs / 拷库没拷附件）⇒ 如实报，别回空字节
            raise TeamError("not_found", "附件字节已丢失：%s（重传一次即可）" % row["name"])
        return path, dict(row)

    def delete_asset(self, project_id: str, sha: str) -> Dict[str, Any]:
        """删登记；**全表无引用**才真删字节（另一个项目还挂着就不能删）。"""
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT name FROM asset WHERE project_id = ? AND sha256 = ?", (project_id, sha)
            ).fetchone()
            if row is None:
                raise TeamError("not_found", "附件不存在：%s" % sha[:12])
            conn.execute("DELETE FROM asset WHERE project_id = ? AND sha256 = ?", (project_id, sha))
            still = conn.execute("SELECT COUNT(*) AS n FROM asset WHERE sha256 = ?", (sha,)).fetchone()
        removed = False
        if int(still["n"] if still else 0) == 0:
            path = os.path.join(self.blobs_dir, sha + self._safe_ext(row["name"]))
            try:
                os.remove(path)
                removed = True
            except FileNotFoundError:
                removed = True
            except OSError:
                logger.debug("[team] 附件字节删除失败 %s", path, exc_info=True)
        return {"sha256": sha, "removed": removed}

    # ── 批注（2026-11-04 · 设计评审）────────────────────
    #
    # 团队到这一版为止解决了「传」，但没解决「说」。设计协作的真实循环是
    # 「做 → 给人看 → 收意见 → 改」，而意见以前只能走微信（截个图圈红框）。
    #
    # 三条纪律：
    #   ① **挂节点**：`node_id` 指向画布节点，不指向坐标 —— 一改位置批注就漂走
    #      的话，这条功能等于不存在；空串 = 针对整份画布的意见。
    #   ② **不改 bundle**：批注是独立表，不进版本快照。否则每提一条意见都产生
    #      一个新 rev，"谁改了什么" 会被意见淹掉；而且 reviewer 提意见时并不想
    #      动别人的画布。
    #   ③ **提到第几版就说第几版**（`rev`）：意见是对着某一版说的。存下来才能
    #      回答「他看的是哪一版」——不然改完再看他提的问题会觉得莫名其妙。

    @staticmethod
    def _comment_public(row: Any) -> Dict[str, Any]:
        """一行批注 → 对外形状。`resolved` 直接给布尔，前端不用比时间戳。"""
        return {
            "id": str(row["id"]),
            "project_id": str(row["project_id"]),
            "node_id": str(row["node_id"] or ""),
            "rev": int(row["rev"] or 0),
            "author_id": str(row["author_id"]),
            "author": str(row["author_name"] or ""),
            "body": str(row["body"]),
            "created_at": float(row["created_at"] or 0),
            "resolved": float(row["resolved_at"] or 0) > 0,
            "resolved_at": float(row["resolved_at"] or 0),
            "resolved_by": str(row["resolved_by"] or ""),
            "resolver": str(row["resolver_name"] or ""),
        }

    _COMMENT_SELECT = (
        "SELECT c.*, m.name AS author_name, r.name AS resolver_name"
        " FROM comment c"
        " LEFT JOIN member m ON m.id = c.author_id"
        " LEFT JOIN member r ON r.id = c.resolved_by"
    )

    def _comment_row(self, comment_id: str) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                self._COMMENT_SELECT + " WHERE c.id = ?", (comment_id,)
            ).fetchone()
        if row is None:
            raise TeamError("not_found", "没有这条批注（可能已经被删了）")
        return self._comment_public(row)

    def add_comment(self, project_id: str, author_id: str, body: str,
                    node_id: str = "", rev: int = 0) -> Dict[str, Any]:
        """提一条批注。返回完整的一条（带作者名），前端不必再查一次。"""
        text = str(body or "").strip()
        if not text:
            raise TeamError("empty_body", "批注不能是空的 —— 写一句要改什么")
        if len(text) > MAX_COMMENT_BODY:
            raise TeamError("too_long", "一条批注最多 %d 字，再长就写成文档吧" % MAX_COMMENT_BODY)
        node = str(node_id or "").strip()[:MAX_COMMENT_NODE]
        self._project_row(project_id)          # 项目不存在 ⇒ not_found
        cid = "c_" + secrets.token_hex(8)
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO comment (id, project_id, node_id, rev, author_id, body, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (cid, project_id, node, max(0, int(rev or 0)), author_id, text, _now()),
            )
        return self._comment_row(cid)

    def list_comments(self, project_id: str) -> List[Dict[str, Any]]:
        """按时间正序列出。**未解决与已解决都给** —— 前端要能切换看历史。"""
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                self._COMMENT_SELECT + " WHERE c.project_id = ?"
                " ORDER BY c.created_at ASC, c.id ASC",
                (project_id,),
            ).fetchall()
        return [self._comment_public(r) for r in rows]

    def set_comment_resolved(self, project_id: str, comment_id: str,
                             member_id: str, resolved: bool = True) -> Dict[str, Any]:
        """标记已解决 / 重新打开。

        `resolved_by` 在重开时清空 —— 留着的话「谁解决的」会指向一个其实没解决的人。
        """
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT id FROM comment WHERE id = ? AND project_id = ?",
                (comment_id, project_id),
            ).fetchone()
            if row is None:
                raise TeamError("not_found", "没有这条批注（可能已经被删了）")
            conn.execute(
                "UPDATE comment SET resolved_at = ?, resolved_by = ? WHERE id = ?",
                (_now() if resolved else 0.0, member_id if resolved else "", comment_id),
            )
        return self._comment_row(comment_id)

    # ── 健康 ────────────────────────────────────────────
    def stats(self) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            projects = conn.execute("SELECT COUNT(*) AS n FROM project").fetchone()["n"]
            members = conn.execute("SELECT COUNT(*) AS n FROM member").fetchone()["n"]
            pending = conn.execute("SELECT COUNT(*) AS n FROM handoff WHERE status='pending'").fetchone()["n"]
            assets = conn.execute("SELECT COUNT(*) AS n FROM asset").fetchone()["n"]
            asset_bytes = conn.execute("SELECT COALESCE(SUM(bytes),0) AS n FROM asset").fetchone()["n"]
            open_comments = conn.execute(
                "SELECT COUNT(*) AS n FROM comment WHERE resolved_at = 0"
            ).fetchone()["n"]
        return {"projects": int(projects), "members": int(members),
                "pending_handoffs": int(pending), "assets": int(assets),
                "asset_bytes": int(asset_bytes), "open_comments": int(open_comments)}
