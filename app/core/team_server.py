# -*- coding: utf-8 -*-
"""团队协作服务端（Team Hub HTTP）—— **独立进程 / 独立端口**，只同步文档。

## 与 canvas_server 的边界（不要合并！）

| | canvas_server | team_server（本文件） |
|---|---|---|
| 监听 | `127.0.0.1:18765` | `0.0.0.0:18770`（可配） |
| 能力 | 跑 GPU 推理、读写本机文件、起子进程 | **只有文档 CRUD + 交接** |
| 暴露到局域网 | ❌ 绝对不行 | ✅ 本来就是给同事连的 |

所以团队模式**不会**打开 canvas 的局域网入口；同事只能同步画布文档，
其余能力仍只在本机。

## 鉴权

`POST /team/join` 换取令牌（响应里只出现一次），之后所有请求带
`Authorization: Bearer <token>`。令牌在库里只存 sha256。

**附件字节流是例外**：`<video src="…">` / `<img src="…">` 带不了请求头，所以
`GET /team/projects/{id}/assets/{sha}` 额外接受 `?token=` 查询参数 —— 代价是令牌
会出现在 URL 里（浏览器历史 / 服务日志可见）。这是内网 + 一次性令牌 + 只读字节流
的权衡，不适用密码类凭据；真要收紧就得上签名 URL（带过期时间），本轮不做。

## 附件（2026-11-02）

bundle 是 JSON，塞不下视频：base64 会让 100MB 上限在 200 张图内撞线，而本地路径
（`/inbox_file/x.mp4`）到同事机上就是 404。所以**大文件走独立端点**，边收边写盘
（512MB 视频不进内存），bundle 里只留 `mediaIndex` 映射。

## CORS

画布页面来自 `http://127.0.0.1:18765`，而团队服务是另一个端口 ⇒ 跨域。
这里放开 `Access-Control-Allow-Origin: *`：服务本身是**内网 + 令牌鉴权**，
放开来源的收益（少配一次白名单，IP 变了也能用）大于风险；**但令牌校验不能省**。

## 启动

```
python -m app.core.team_server --host 0.0.0.0 --port 18770 --root data/team
```
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from app.core.team_discovery import Beacon
from app.core.team_hub import (EDITOR_ROLE, ConflictError, Hub, LockedError, MAX_ASSET_BYTES,
                               OWNER_ROLE, VIEWER_ROLE, TeamError, allow_role)

logger = logging.getLogger(__name__)

DEFAULT_PORT = 18770
#: 单请求体上限（与 Hub 的 bundle 上限对齐，另留 5MB 给 JSON 包装）
MAX_BODY = 105 * 1024 * 1024
#: 附件请求体上限（Hub 会再校验一遍，这里拦是为了**不白收 512MB 再报错**）
MAX_ASSET_BODY = MAX_ASSET_BYTES + (1 << 20)
#: 流式落盘的读块大小（64KB：8GB 机器上 512MB 也不会一次进内存）
_CHUNK = 64 * 1024
SERVER_NAME = "shiguang-team-hub"
#: 3 = 加了配对码（让同事用 6 位数加入，不必知道 IP）
SERVER_VERSION = "4"
#: 允许从附件名里挑 `kind` 的取值
_ASSET_KINDS = frozenset(["image", "video", "audio", "text", "file"])

# ── 配对码失败限速（2026-11-02）────────────────────────────
#
# 6 位码只有 90 万种组合。**不限速的话，局域网里一台机器一小时就能穷举完**
# （18770 是明文 HTTP，没有 TLS 层限速）。策略与常见做法一致：同一来源 IP
# 60 秒内失败 10 次就冷处理 60 秒 —— 穷举需要几十年，而打错一两次的人毫无感觉。
_PAIR_FAIL_WINDOW = 60.0
_PAIR_FAIL_MAX = 10
_PAIR_FAILS: Dict[str, list] = {}
_PAIR_LOCK = threading.Lock()


def _pair_wait_seconds(ip: str) -> float:
    """还要等多少秒才能再试（0 = 现在就可以）。"""
    now = time.time()
    with _PAIR_LOCK:
        hits = [t for t in _PAIR_FAILS.get(str(ip), []) if now - t < _PAIR_FAIL_WINDOW]
        if hits:
            _PAIR_FAILS[str(ip)] = hits
        else:
            _PAIR_FAILS.pop(str(ip), None)
    if len(hits) < _PAIR_FAIL_MAX:
        return 0.0
    return max(0.0, _PAIR_FAIL_WINDOW - (now - hits[0]))


def _pair_strike(ip: str) -> None:
    """记一次失败尝试。"""
    now = time.time()
    with _PAIR_LOCK:
        hits = [t for t in _PAIR_FAILS.get(str(ip), []) if now - t < _PAIR_FAIL_WINDOW]
        hits.append(now)
        _PAIR_FAILS[str(ip)] = hits


def _pair_clear(ip: str) -> None:
    with _PAIR_LOCK:
        _PAIR_FAILS.pop(str(ip), None)



def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


#: 邀请链接的形状：`http://<内网IP>:<端口>/pair?code=…`
#:
#: **2026-11-04 移除二维码**（用户决定）：配对只留两条路 —— ① 6 位数字码
#: （当面念/微信发数字）② 邀请链接（发一串 URL）。二维码本质只是把这条 URL
#: 编成图，属于同一个东西的第三种包装，砍掉后少一层 cv2 依赖和一个
#: 「图生成失败」的分支。链接本身没动，`/pair?code=` 落地页照旧。


def _pairing_payload(handler: Any, info: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """配对码的对外形状：码 + 名额 + 剩余秒数 + 本机地址 + 邀请链接。

    `info` 为 `None` 表示「这个成员手上现在没有活码」—— 返回空码而不是伪造一张。
    `pair_url` 是 `http://<本机内网IP>:<端口>/pair?code=…`，点开是一个能复制
    地址 + 看名额的极简页面（手机上也能开）。
    """
    port = int(getattr(getattr(handler, "server", None), "server_port", 0) or 0)
    ip = TeamServer.lan_ip()
    address = ("http://%s:%d" % (ip, port)) if (ip and port) else ""
    out: Dict[str, Any] = {
        "ok": True,
        "host_name": str(getattr(handler, "beacon_name", "") or ""),
        "address": address,
        "host_ip": ip or "",
        "host_port": port,
        "code": "",
        "max_uses": 0,
        "uses": 0,
        "remaining": 0,
        "expires_at": 0.0,
        "ttl": 0,
        "alive": False,
        "exhausted": False,
        "expired": False,
        "revoked": False,
        "reused": False,
        "replaced": False,
        "role": EDITOR_ROLE,
        "pair_url": "",
    }
    if not info:
        return out
    for key in ("code", "max_uses", "uses", "remaining", "expires_at", "alive",
                "exhausted", "expired", "revoked", "created_by", "used_by", "role"):
        if key in info:
            out[key] = info[key]
    # `ttl` 是「还剩几秒」，和 `expires_at` 一起给，前端倒计时不用自己算时钟差
    out["ttl"] = max(0, int(float(info.get("expires_at") or 0) - time.time()))
    if info.get("reused") is not None:
        out["reused"] = bool(info.get("reused"))
    if info.get("replaced") is not None:
        out["replaced"] = bool(info.get("replaced"))
    code = str(out.get("code") or "")
    if address and code:
        out["pair_url"] = address + "/pair?code=" + code
    return out


class _TeamHandler(BaseHTTPRequestHandler):
    server_version = "ShiguangTeam/" + SERVER_VERSION
    hub: Hub = None  # type: ignore[assignment]
    beacon_name: str = "拾光剪影团队"

    # ── 基础响应 ────────────────────────────────────────
    def _send(self, status: int, payload: Any, extra: Optional[Dict[str, str]] = None) -> None:
        body = _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _pair_page(self) -> None:
        """邀请链接点开后看到的页面：**只做一件事 —— 让地址和码可复制**。

        这一页不需要装了软件 —— 手机上、同事的电脑上、任何浏览器都能开。
        电脑上没有画布（或者他不是在软件里点链接），所以这一页不做假的
        「加入」按钮，只把 `http://ip:port`、6 位码、**还能请几个人**摆出来，
        方便复制回软件里。码失效也照常显示地址（地址永远有用），并如实说
        是作废了、用完了还是过期了 —— 三种情况下一步动作不一样。

        二维码已在 2026-11-04 移除，但这一页留着：它是**邀请链接的落地页**，
        与二维码无关。
        """
        from html import escape as _esc

        ip = str(self.client_address[0]) if self.client_address else ""
        wait = _pair_wait_seconds(ip)
        if wait > 0:
            self._send_html(
                429,
                "<html><body><h1>请求过于频繁</h1><p>请 %d 秒后再试</p></body></html>" % int(wait),
            )
            return
        q = parse_qs(urlparse(self.path).query)
        code = str((q.get("code") or [""])[0]).strip()
        port = int(getattr(getattr(self, "server", None), "server_port", 0) or 0)
        ip = TeamServer.lan_ip()
        address = ("http://%s:%d" % (ip, port)) if (ip and port) else ""
        info = self.hub.pairing_info(code) if code else None
        if code and info is None:
            _pair_strike(ip)
        left = int((info or {}).get("remaining") or 0)
        total = int((info or {}).get("max_uses") or 0)
        if not code:
            badge = "<p class=bad>这个链接里没有配对码，让同事把完整链接再发一次</p>"
        elif info is None:
            badge = "<p class=bad>没有这张配对码（可能已被清理），让同事重新生成一个</p>"
        elif (info or {}).get("revoked"):
            badge = "<p class=bad>这张码被主人作废了 —— 让他重新出一个</p>"
        elif (info or {}).get("exhausted"):
            badge = "<p class=bad>这张码已经请满 %d 人 —— 让同事再出一个新的</p>" % total
        elif (info or {}).get("expired"):
            badge = "<p class=bad>这张码过期了（只有 2 分钟）—— 让同事重新生成一个</p>"
        else:
            badge = "<p class=ok>有效 · 还能请 %d 人（这张码共 %d 个名额）</p>" % (left, total)
        html = """<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>拾光剪影 · 加入团队</title>
<style>
 body{margin:0;padding:24px 18px;background:#16181e;color:#e9ecf1;
      font:15px/1.7 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
 h1{font-size:17px;margin:0 0 14px}
 .card{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.14);
       border-radius:12px;padding:14px;margin-bottom:14px}
 .lbl{color:#8b93a3;font-size:12px;margin-bottom:6px}
 code{display:block;font:15px/1.6 ui-monospace,Consolas,monospace;
      color:#9ed0ff;word-break:break-all;user-select:all}
 .code{font-size:30px;letter-spacing:6px;color:#ffd59a;font-weight:700}
 button{margin-top:10px;padding:8px 14px;border-radius:8px;font-size:14px;
        border:1px solid rgba(255,255,255,.2);background:rgba(255,255,255,.1);color:#e9ecf1}
 .ok{color:#8fe0b4;font-size:13px;margin:8px 0 0}
 .bad{color:#ffa9a9;font-size:13px;margin:8px 0 0}
 .tip{color:#7f8798;font-size:12.5px;line-height:1.75}
</style>
<h1>加入「%(name)s」</h1>
<div class=card>
  <div class=lbl>团队地址（在电脑上的拾光剪影里填这个）</div>
  <code id=addr>%(addr)s</code>
  <button onclick="copyAddr()">复制地址</button>
</div>
<div class=card>
  <div class=lbl>配对码（6 位数字）</div>
  <code class=code id=code>%(code)s</code>
  %(badge)s
  <button onclick="copyCode()">复制配对码</button>
</div>
<p class=tip>电脑上：画布左侧点 👥 → ② 段「我连别人的团队」→ 把上面 6 位数输进去 →
点「用配对码加入」，不用填地址。</p>
<script>
function copyText(t){
  var ok=false;
  try{ if(navigator.clipboard){ navigator.clipboard.writeText(t); ok=true; } }catch(e){}
  if(!ok){
    var ta=document.createElement('textarea'); ta.value=t; document.body.appendChild(ta);
    ta.select(); try{ document.execCommand('copy'); ok=true; }catch(e){}
    document.body.removeChild(ta);
  }
  return ok;
}
function copyAddr(){
  var t=document.getElementById('addr').textContent.trim();
  var ok=copyText(t);
  event.target.textContent = ok ? '已复制地址' : '长按上面的地址手动复制';
}
function copyCode(){
  var t=document.getElementById('code').textContent.trim();
  var ok=copyText(t);
  event.target.textContent = ok ? '已复制配对码' : '长按上面的号码手动复制';
}
</script></html>""" % {"name": _esc(str(self.beacon_name or "团队")),
                        "addr": _esc(address or "（这台机器没有可用的内网地址）"),
                        "code": _esc(code or "——"),
                        "badge": badge}
        self._send_html(200, html)

    def _send_html(self, status: int, html: str) -> None:
        """极简 HTML 响应（只给手机扫码后的那一页用）。"""
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, mime: str, name: str = "") -> None:
        """字节流响应，支持 `Range`（浏览器 `<video>` 要能拖进度条才不卡）。"""
        size = os.path.getsize(path)
        start, end = 0, size - 1
        status = 200
        rng = str(self.headers.get("Range") or "").strip()
        if rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:                       # bytes=-N ⇒ 末尾 N 字节
                    start = max(0, size - int(m.group(2) or 0))
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "Content-Range, Content-Length")
        if name:
            # 中文名要 percent-encode，裸 UTF-8 进 header 会让某些客户端解析失败
            from urllib.parse import quote
            self.send_header("Content-Disposition",
                             "inline; filename*=UTF-8''%s" % quote(name))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(_CHUNK, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return              # 客户端拖动进度条会主动断开，属正常
                left -= len(chunk)

    def _err(self, status: int, code: str, message: str = "", **extra: Any) -> None:
        self._send(status, {"ok": False, "code": code, "message": message or code, **extra})

    def log_message(self, fmt: str, *args: Any) -> None:
        try:
            msg = fmt % args if args else fmt
        except Exception:
            msg = fmt
        msg = re.sub(r"(?i)([?&]token=)[^&\s]+", r"\1***", str(msg))
        logger.info("[team] " + msg)

    # ── 读取请求 ────────────────────────────────────────
    def _body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise TeamError("too_large", "请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            raise TeamError("bad_json", "请求体不是合法 JSON：%s" % e) from e
        if not isinstance(data, dict):
            raise TeamError("bad_json", "请求体必须是对象")
        return data

    def _tmp_dir(self) -> str:
        """临时落点必须在 hub.root 底下 —— 跨盘 `os.replace` 会抛 EXDEV。"""
        d = os.path.join(self.hub.root, "tmp")
        os.makedirs(d, exist_ok=True)
        return d

    def _raw_to_tmp(self, limit: int) -> Tuple[str, str, int]:
        """请求体**流式**写进临时文件，返回 (tmp 路径, sha256, 字节数)。

        为什么不能 `self.rfile.read(length)`：512MB 成片一次性进内存，在 8GB 机器上
        会直接触发换页、把整个服务拖死；而且中途断开时已经收的字节全白读。
        """
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            raise TeamError("bad_asset", "附件内容为空（0 字节不登记）")
        if length > limit:
            # 在**读之前**就拒：否则等于白收几百兆再报错
            raise TeamError("too_large", "附件过大（%.0fMB > %dMB），成片请先压缩或走网盘"
                            % (length / 1048576.0, limit // 1048576))
        fd, tmp = tempfile.mkstemp(prefix="asset_", suffix=".part", dir=self._tmp_dir())
        digest = hashlib.sha256()
        got = 0
        try:
            with os.fdopen(fd, "wb") as f:
                while got < length:
                    chunk = self.rfile.read(min(_CHUNK, length - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
        except BaseException:
            self._drop(tmp)
            raise
        if got != length:
            self._drop(tmp)
            raise TeamError("bad_asset", "上传中断（收到 %d / %d 字节），请重试一次"
                            % (got, length))
        return tmp, digest.hexdigest(), got

    @staticmethod
    def _drop(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            logger.debug("[team] 临时文件清理失败 %s", path, exc_info=True)

    def _token(self) -> str:
        auth = str(self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return str(parse_qs(urlparse(self.path).query).get("token", [""])[0] or "")

    def _member(self) -> Dict[str, Any]:
        m = self.hub.auth(self._token())
        if not m:
            raise TeamError("unauthorized", "令牌无效或缺失（先 POST /team/join）")
        return m

    def _need(self, need: str) -> Dict[str, Any]:
        """取当前成员，**并校验角色够不够**。不够 ⇒ 403 `forbidden`。

        `need` 取 `"editor"`（要能改）或 `"owner"`（要能管人）。读操作不用它。

        文案讲究：403 不能只说「没权限」。人看到的第一反应是「是不是坏了」。
        所以要把「你现在是什么角色 / 谁能给你升」写进去 —— 尤其 viewer 这个角色
        是 2026-11-04 才出现的，老成员第一次遇到 403 会一头雾水。
        """
        me = self._member()
        if not allow_role(me.get("role"), need):
            raise TeamError(
                "forbidden",
                "你是「查看者」，只能看和提意见 —— 改动需要编辑权限。"
                "让团队的主人在成员列表里把你升成编辑者",
            )
        return me

    # ── 路由 ────────────────────────────────────────────
    def _assets_route(self, method: str) -> bool:
        """附件端点（二进制，不在 JSON 路由表里）。**返回 True = 已处理**。

        | 方法 | 路径 | 作用 |
        |---|---|---|
        | GET    | `/team/projects/{id}/assets` | 列出附件元信息 |
        | GET    | `/team/projects/{id}/assets/{sha}` | 取字节流（支持 Range） |
        | POST   | `/team/projects/{id}/assets?name=&kind=` | 上传（body = 原始字节） |
        | DELETE | `/team/projects/{id}/assets/{sha}` | 删登记（无引用才删字节） |

        单独判断而**不并进 `_route_post` 的 `len(parts)==5` 分支**：那个分支会把
        `assets` 当成 action 去解 JSON，二进制请求会被当坏 JSON 拒掉。
        """
        parts = urlparse(self.path).path.rstrip("/").split("/")
        if (len(parts) not in (5, 6) or parts[1] != "team" or parts[2] != "projects"
                or parts[4] != "assets"):
            return False
        pid = parts[3]
        sha = unquote(parts[5]) if len(parts) == 6 else ""
        if method == "GET":
            self._member()
            if not sha:
                self._send(200, {"ok": True, "assets": self.hub.list_assets(pid)})
            else:
                path, row = self.hub.asset_path_of(pid, sha)
                self._send_file(path, str(row["mime"]), str(row["name"]))
            return True
        if method == "POST":
            me = self._need(EDITOR_ROLE)
            if sha:
                raise TeamError("not_found", "上传请用 /assets（URL 末尾不带 sha）")
            query = parse_qs(urlparse(self.path).query)
            name = unquote(str((query.get("name") or [""])[0]))
            kind = str((query.get("kind") or ["file"])[0] or "file")
            # 归属提示（「镜 03」）与封面 sha：都是可选，缺了就不记 —— 别编默认值
            owner = unquote(str((query.get("owner") or [""])[0]))
            poster = str((query.get("poster") or [""])[0] or "")
            if poster and not re.fullmatch(r"[a-f0-9]{64}", poster, re.I):
                poster = ""          # 形不合法就当没给，不能把乱字符串写进库里
            tmp, digest, size = self._raw_to_tmp(MAX_ASSET_BODY)
            res = self.hub.commit_asset_file(pid, me["id"], name, tmp, digest, size,
                                             kind if kind in _ASSET_KINDS else "file",
                                             str(self.headers.get("Content-Type") or ""),
                                             owner=owner, poster=poster)
            self._send(200, {"ok": True, **res})
            return True
        if method == "DELETE":
            self._need(EDITOR_ROLE)
            if not sha:
                raise TeamError("not_found", "要删哪个附件？URL 末尾要带 sha256")
            self._send(200, {"ok": True, **self.hub.delete_asset(pid, sha)})
            return True
        return False

    def do_OPTIONS(self) -> None:
        self._send(204, {})

    def do_GET(self) -> None:
        try:
            if self._assets_route("GET"):
                return
            self._route_get(urlparse(self.path).path.rstrip("/") or "/")
        except TeamError as e:
            self._err(self._status_of(e), e.code, e.message)
        except Exception:
            logger.exception("[team] GET 失败")
            self._err(500, "internal", "服务端异常")

    def do_DELETE(self) -> None:
        try:
            if self._assets_route("DELETE"):
                return
            raise TeamError("not_found", "未知端点：%s" % urlparse(self.path).path)
        except TeamError as e:
            self._err(self._status_of(e), e.code, e.message)
        except Exception:
            logger.exception("[team] DELETE 失败")
            self._err(500, "internal", "服务端异常")

    def do_POST(self) -> None:
        try:
            if self._assets_route("POST"):
                return
            self._route_post(urlparse(self.path).path.rstrip("/") or "/")
        except TeamError as e:
            extra: Dict[str, Any] = {}
            if isinstance(e, ConflictError):
                extra = {"current_rev": e.current_rev, "author": e.author}
            elif isinstance(e, LockedError):
                extra = {"holder": e.holder, "expires_at": e.expires_at}
            self._err(self._status_of(e), e.code, e.message, **extra)
        except Exception:
            logger.exception("[team] POST 失败")
            self._err(500, "internal", "服务端异常")

    @staticmethod
    def _status_of(e: TeamError) -> int:
        return {
            "unauthorized": 401,
            "forbidden": 403,
            "not_found": 404,
            "conflict": 409,
            "locked": 423,
            "too_large": 413,
        }.get(e.code, 400)

    def _route_get(self, path: str) -> None:
        hub = self.hub
        if path in ("/team/ping", "/ping"):
            self._send(200, {"ok": True, "service": SERVER_NAME, "name": self.beacon_name,
                             "version": SERVER_VERSION})
            return
        if path in ("/team/info", "/team"):
            self._send(200, {"ok": True, "service": SERVER_NAME, "name": self.beacon_name,
                             "version": SERVER_VERSION, **hub.stats()})
            return
        if path == "/pair":
            self._pair_page()
            return
        if path == "/team/pairing":
            # **只读**：面板每 2 秒轮询一次用来刷新倒计时/名额。这条路径绝不能
            # 新建码，否则面板会每隔两秒换一个号码（人还在念，码就变了）。
            # 手上的码用尽/作废后，回「最近一张」而不是空 —— 面板要说清是哪种。
            me = self._member()
            info = hub.latest_pairing(me["id"]) or hub.last_pairing(me["id"])
            self._send(200, _pairing_payload(self, info))
            return
        if path == "/team/members":
            self._member()
            self._send(200, {"ok": True, "members": hub.members()})
            return
        if path == "/team/projects":
            self._member()
            self._send(200, {"ok": True, "projects": hub.list_projects()})
            return
        if path == "/team/inbox":
            me = self._member()
            self._send(200, {"ok": True, "items": hub.inbox(me["id"])})
            return
        parts = path.split("/")
        # /team/projects/{id}
        if len(parts) == 4 and parts[1] == "team" and parts[2] == "projects":
            self._member()
            rev = int(parse_qs(urlparse(self.path).query).get("rev", ["0"])[0] or 0)
            self._send(200, {"ok": True, **hub.get_bundle(parts[3], rev)})
            return
        # /team/projects/{id}/versions
        if len(parts) == 5 and parts[4] == "versions":
            self._member()
            self._send(200, {"ok": True, "versions": hub.versions(parts[3])})
            return
        # /team/projects/{id}/comments —— 读**任何角色**都能（viewer 就是来看意见的）
        if len(parts) == 5 and parts[4] == "comments":
            self._member()
            self._send(200, {"ok": True, "comments": hub.list_comments(parts[3])})
            return
        # /team/projects/{id}/diff?from=&to=
        if len(parts) == 5 and parts[4] == "diff":
            self._member()
            q = parse_qs(urlparse(self.path).query)

            def _rev(name: str) -> int:
                try:
                    return int((q.get(name) or ["0"])[0] or 0)
                except (TypeError, ValueError):
                    # 参数写坏了按「不指定」处理（自动取最近两版），别回 500 让人猜
                    return 0

            self._send(200, {"ok": True, **hub.diff(parts[3], _rev("from"), _rev("to"))})
            return
        raise TeamError("not_found", "未知端点：%s" % path)

    def _route_post(self, path: str) -> None:
        hub = self.hub
        if path == "/team/join":
            # 🔴 2026-11-04：这条**没有令牌也能打**，所以它的权限必须按最保守的给。
            #
            # 以前这里直接把请求里的 `role` 原样写库 —— 局域网里任何人 POST 一下
            # `{"name":"x","role":"owner"}` 就成了主人。那是真洞，不是理论风险。
            #
            # 现在的规则只有两条：
            #   · **第一个成员** = owner（这台机器的主人自举，与 `ensure_owner` 一致）
            #   · **之后的所有人** = viewer（能看、能提意见，改不了东西）
            # 想要「能改」，必须拿主人发的配对码（`/team/pair`，码里带着 role）。
            # 这条不破坏原有路径：扫描局域网/手填地址照样能进，只是进来是只读的。
            data = self._body()
            info = hub.register_member_with_first_owner(str(data.get("name") or ""))
            self._send(200, {"ok": True, **info})
            return
        if path == "/team/pairing":
            me = self._need(EDITOR_ROLE)
            data = self._body()
            info = hub.create_pairing(me["id"], max_uses=int(data.get("max_uses") or 1),
                                      role=str(data.get("role") or EDITOR_ROLE))
            self._send(200, _pairing_payload(self, info))
            return
        if path == "/team/pairing/revoke":
            me = self._need(EDITOR_ROLE)
            data = self._body()
            info = hub.pairing_revoke(str(data.get("code") or ""), me["id"])
            payload = _pairing_payload(self, None)      # 作废后「我手上没有活码」
            payload.update({"revoked": True, "code": str(info.get("code") or ""),
                            "message": "这张码已经作废，念出去也进不来了"})
            self._send(200, payload)
            return
        if path == "/team/pair":
            # 🔴 **这条不需要令牌** —— 它就是用码换令牌的那一条。
            # 安全边界：限次码 + 120 秒寿命 + 同 IP 失败限速（见 _pair_wait_seconds）。
            ip = str(self.client_address[0]) if self.client_address else ""
            wait = _pair_wait_seconds(ip)
            if wait > 0:
                raise TeamError(
                    "too_many",
                    "配对失败次数太多了，%d 秒后再试（或直接让同事重新生成一个码）" % int(wait) + "",
                )
            data = self._body()
            name = str(data.get("name") or "").strip()
            code = str(data.get("code") or "").strip()
            if not name:
                raise TeamError("bad_name", "先填你的名字，同事才知道刚加进来的是谁")
            if not code:
                raise TeamError("bad_code", "配对码是 6 位数字，别空着")
            mid = "m_" + secrets.token_hex(8)
            try:
                claimed = hub.pairing_claim(code, mid)     # 校验通过就消耗一个名额
            except TeamError:
                _pair_strike(ip)
                raise
            _pair_clear(ip)
            # 角色**只能来自码**，不接受请求体里的 `role` —— 否则拿到一张只读码的人
            # 自己加一句 `"role":"editor"` 就绕过去了。码才是主人表达意图的地方。
            info = hub.register_member(name, str(claimed.get("role") or EDITOR_ROLE), member_id=mid)
            self._send(200, {"ok": True, **info, "paired": True,
                             "remaining": claimed.get("remaining", 0),
                             "max_uses": claimed.get("max_uses", 1),
                             "host_name": self.beacon_name})
            return
        # POST /team/members/{id}/role —— **只有主人能改**（2026-11-04）
        if (len(path.split("/")) == 5 and path.startswith("/team/members/")
                and path.endswith("/role")):
            me = self._need(OWNER_ROLE)
            data = self._body()
            target = path.split("/")[3]
            row = hub.set_member_role(me["id"], target, str(data.get("role") or VIEWER_ROLE))
            self._send(200, {"ok": True, "member": row})
            return
        if path == "/team/projects":
            me = self._need(EDITOR_ROLE)
            data = self._body()
            res = hub.create_project(str(data.get("name") or ""), me["id"], data.get("bundle") or {})
            self._send(200, {"ok": True, **res})
            return
        parts = path.split("/")
        # /team/projects/{id}/comments —— **viewer 也能提**，这是评审的角色分工：
        # 客户只读但必须能说话。所以这条不能用 `_need(EDITOR_ROLE)`，
        # 而且必须排在下面那个「len(parts)==5 一律要编辑权」的分支之前。
        if len(parts) == 5 and parts[1] == "team" and parts[2] == "projects" and parts[4] == "comments":
            me = self._member()
            data = self._body()
            res = hub.add_comment(parts[3], me["id"], str(data.get("body") or ""),
                                  node_id=str(data.get("node_id") or ""),
                                  rev=int(data.get("rev") or 0))
            self._send(200, {"ok": True, "comment": res})
            return
        # /team/projects/{id}/comments/{cid} —— 标记已解决 / 重新打开（要编辑权）
        if (len(parts) == 6 and parts[1] == "team" and parts[2] == "projects"
                and parts[4] == "comments"):
            me = self._need(EDITOR_ROLE)
            data = self._body()
            res = hub.set_comment_resolved(parts[3], parts[5], me["id"],
                                           bool(data.get("resolved", True)))
            self._send(200, {"ok": True, "comment": res})
            return
        if len(parts) == 5 and parts[1] == "team" and parts[2] == "projects":
            me = self._need(EDITOR_ROLE)
            pid, action = parts[3], parts[4]
            data = self._body()
            if action == "push":
                res = hub.push(pid, me["id"], data.get("bundle") or {},
                               int(data.get("base_rev") or 0), str(data.get("message") or ""))
            elif action == "claim":
                res = hub.claim(pid, me["id"], int(data.get("ttl") or 600))
            elif action == "release":
                res = hub.release(pid, me["id"])
            elif action == "rollback":
                res = hub.rollback(pid, me["id"], int(data.get("to_rev") or 0),
                                   int(data.get("base_rev") or 0))
            elif action == "handoff":
                res = hub.handoff(pid, me["id"], str(data.get("to") or ""),
                                  str(data.get("message") or ""))
            else:
                raise TeamError("not_found", "未知动作：%s" % action)
            self._send(200, {"ok": True, **res})
            return
        # /team/inbox/{hid}/ack
        if len(parts) == 5 and parts[1] == "team" and parts[2] == "inbox" and parts[4] == "ack":
            me = self._need(EDITOR_ROLE)
            res = hub.ack_handoff(parts[3], me["id"])
            self._send(200, {"ok": True, **res})
            return
        raise TeamError("not_found", "未知端点：%s" % path)


class TeamServer:
    """可启停的团队服务（供 Qt6 设置页/CLI 调用）。"""

    def __init__(self, root: str, host: str = "0.0.0.0", port: int = DEFAULT_PORT,
                 name: str = "拾光剪影团队") -> None:
        self.hub = Hub(root)
        self.host = host
        self.port = port
        self.name = name
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._beacon: Optional[Beacon] = None

    def start(self) -> Dict[str, Any]:
        if self._httpd is not None:
            return {"ok": True, "host": self.host, "port": self.port, "already": True}
        handler = type("_BoundTeamHandler", (_TeamHandler,), {"hub": self.hub, "beacon_name": self.name})
        self._httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self._httpd.daemon_threads = True
        # port=0 时由内核分配：把实际端口写回来，测试/设置页要显示它
        self.port = int(getattr(self._httpd, "server_port", self.port) or self.port)
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        name="TeamHub", daemon=True)
        self._thread.start()
        # 局域网自动发现：服务端一起广播，同事那边「扫描」即可看到
        # 把「配对码是否还有效」交给 Hub 判：beacon 只在**真有这张码**时才应答
        self._beacon = Beacon(self.name, self.port, self.lan_ip(),
                              pair_alive=self.hub.pairing_alive)
        self._beacon.start()
        logger.info("[team] 服务已启动 http://%s:%d（本机 %s）",
                    self.host, self.port, self.lan_ip())
        return {"ok": True, "host": self.host, "port": self.port, "lan_ip": self.lan_ip(),
                "discovery": True, "address": "http://%s:%d" % (self.lan_ip(), self.port)}

    def stop(self) -> None:
        if self._beacon is not None:
            self._beacon.stop()
            self._beacon = None
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None

    @staticmethod
    def lan_ip() -> str:
        """本机在局域网里的地址（不发包，只让内核选路）。"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                return str(s.getsockname()[0])
            finally:
                s.close()
        except Exception:  # stability-gate: allow-swallow（离线时退回本机地址，不影响启动）
            return "127.0.0.1"


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="拾光剪影 · 团队协作服务端")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--root", default=os.path.join("data", "team"))
    ap.add_argument("--name", default="拾光剪影团队")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    srv = TeamServer(args.root, args.host, args.port, args.name)
    info = srv.start()
    logger.info("团队服务已启动：%s", json.dumps(info, ensure_ascii=False))
    logger.info("同事在局域网里填这个地址：%s", info.get("address"))
    try:
        while True:
            threading.Event().wait(3600)
    except KeyboardInterrupt:
        logger.info("收到 Ctrl+C，正在停止…")
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
