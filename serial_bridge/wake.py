# -*- coding: utf-8 -*-
"""叫醒（Python 侧版）：页面直接往 DSH 会话里注入一条消息。

为什么不用 JS 定时器：桌面版每次启动换端口（8899 → 14829 → 5065），
而且"轮询 → 写结果"那条链在多进程下不好观察。Python 侧直接做，同步、可验证、失败立刻能报。

机制仍然是 DSH 自己的会话 RPC（从对面 qq-bridge 的 dsh-client.js 确认）：
  Cookie: dsh-auth-<base64url(sha256(authority))> = v1.<base64url(json)>.<base64url(hmac)>
  POST /api/session/prompt
  {type:'client-request', rpcId, method, payload:{args:{request:{sessionId,mode,content,requestId}}}}
"""
import base64
from .swallow import swallow
import hashlib
import hmac
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

RECORD_KEY = "client-connection/browser-session"


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _dsh_home():
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def session_secret():
    """~/.dsh/.credentials.yaml 里那条 32 字节密钥。"""
    try:
        lines = (_dsh_home() / ".credentials.yaml").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    start = next((i for i, line in enumerate(lines)
                  if line.strip().startswith(RECORD_KEY + ":")), -1)
    if start < 0:
        return None
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = []
    for line in lines[start + 1:]:
        if not line.strip():
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        block.append(line)
    import re
    match = re.search(r"secret:\s*[\"']?([A-Za-z0-9_-]{20,})[\"']?", "\n".join(block))
    if not match:
        return None
    raw = base64.urlsafe_b64decode(match.group(1) + "=" * (-len(match.group(1)) % 4))
    return raw if len(raw) == 32 else None


def mint_cookie(base_url, secret):
    authority = base_url.split("://", 1)[-1].split("/")[0]
    now = int(time.time() * 1000)
    body = _b64url(json.dumps({
        "version": 1, "authority": authority, "issuedAt": now, "expiresAt": now + 3600_000,
    }, separators=(",", ":")).encode("utf-8"))
    signature = _b64url(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())
    name = "dsh-auth-" + _b64url(hashlib.sha256(authority.encode("utf-8")).digest())
    return "%s=v1.%s.%s" % (name, body, signature)


def _listening_ports():
    """本机 127.0.0.1 上由 DSH 进程监听的端口（桌面版每次启动会变，写死没用）。"""
    pids = set()
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=15, encoding="utf-8", errors="replace").stdout
        for row in out.splitlines():
            parts = [p.strip('"') for p in row.split('","')]
            if len(parts) >= 2 and "DeepSeek" in parts[0]:
                pids.add(parts[1])
    except Exception:
        return []
    ports = []
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True,
                             text=True, timeout=20, encoding="utf-8", errors="replace").stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 5 or parts[3] != "LISTENING":
                continue
            local, pid = parts[1], parts[4]
            if pid in pids and local.startswith("127.0.0.1:"):
                ports.append(int(local.rsplit(":", 1)[1]))
    except Exception:
        return []
    return sorted(set(ports))


def _post(base_url, cookie, method, args, timeout=8):
    body = json.dumps({
        "type": "client-request", "rpcId": str(uuid.uuid4()), "method": method,
        "payload": {"args": args},
    }).encode("utf-8")
    req = urllib.request.Request(base_url.rstrip("/") + "/api/" + method, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "cookie": cookie})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_origin(runtime_root=None, cache_minutes=10):
    """找到当前 DSH 的地址：缓存文件 -> 扫描 DSH 进程的监听端口（用 session/list 验一下）。"""
    cache = Path(runtime_root) / "state" / "dsh-origin.json" if runtime_root else None
    if cache and cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if time.time() - float(data.get("at") or 0) < cache_minutes * 60:
                return data.get("origin") or ""
        except Exception as exc:  swallow("wake.py:119", exc)
    secret = session_secret()
    if not secret:
        return ""
    for port in _listening_ports():
        base = "http://127.0.0.1:%d" % port
        try:
            _post(base, mint_cookie(base, secret), "session/list", {"_request": {}}, timeout=3)
        except Exception:
            continue
        if cache:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps({"origin": base, "at": time.time()}), encoding="utf-8")
            except OSError:
                pass
        return base
    return ""


def pick_mode(runtime_root, idle_ms=5000, session_id=""):
    """挑 prompt 模式。**2026-11-15 23:5x 实测纠正**（这条很关键）：

        session/prompt 的 mode 决定这条消息落在 inbox 的哪个边界：
          · mode="steer" -> next-step：**在当前这一轮的下一步就交给我**（像工具返回）
          · mode="queue" -> next-turn：等这一轮结束，开新的一轮（用户最烦的"退出再开一节"）

    所以判据是"目标会话是否正在跑"，不是"最近有没有工具调用"：
        在跑 -> steer（进当前这轮）
        没在跑 -> queue（开一轮，steer 没地方落）
        查不到 -> 退回旧的经验判断（idle_ms 内有过工具调用就 queue）
    """
    import time
    from pathlib import Path

    running = None
    if session_id:
        running = session_running(runtime_root, session_id)
    if running is True:
        return "steer", None
    if running is False:
        return "queue", None
    try:
        data = json.loads((Path(runtime_root) / "state" / "last-session.json")
                          .read_text(encoding="utf-8"))
        age = int(time.time() * 1000) - int(data.get("at") or 0)
    except Exception:
        return "queue", None
    if age < 0:
        return "queue", None
    if age < idle_ms:
        return "queue", age
    return "steer", age


def page_owner(runtime_root, max_age_s=12 * 3600):
    """这个页面是谁开的（谁开的就通知谁）。过期或没记过 -> ""。"""
    import time
    from pathlib import Path

    try:
        data = json.loads((Path(runtime_root) / "state" / "page-owner.json")
                          .read_text(encoding="utf-8"))
    except Exception:
        return ""
    sid = str(data.get("sessionId") or "")
    at = float(data.get("at") or 0) / 1000.0
    if not sid or (time.time() - at) > max_age_s:
        return ""
    return sid


def remember_owner(runtime_root, session_id, scene=""):
    """把"刚被这个页面叫醒、并且真的回了话"的会话记成页面归属。

    为什么需要（对面 18:5x）：CLI 开的页面没有 opener session，
    page-owner 是空的 -> 每次叫醒都回退到"最近调工具的会话"（常常是我自己这边）。
    记下"谁真的在跟这个页面干活"，下一次就优先叫它 —— 这才是"用户正在对话的会话"。
    """
    import time
    from pathlib import Path

    sid = str(session_id or "").strip()
    if not sid:
        return
    try:
        state = Path(runtime_root) / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "page-owner.json").write_text(
            json.dumps({"sessionId": sid, "at": int(time.time() * 1000),
                        "scene": str(scene or ""), "via": "wake"},
                       ensure_ascii=False),
            encoding="utf-8")
    except OSError:
        pass


def pick_target(runtime_root):
    """叫醒谁：页面归属 > 最近调工具的会话 > last-session.json。

    （显式 sessionId 由 send() 先处理，走到这里说明没人指定。）
    """
    owner = page_owner(runtime_root)
    if owner:
        return owner
    return _pick_recent(runtime_root)


def _pick_recent(runtime_root):
    """没有页面归属时：sessions.json 里最近活跃的，再退 last-session.json。"""
    from pathlib import Path

    state = Path(runtime_root) / "state"
    try:
        sessions = json.loads((state / "sessions.json").read_text(encoding="utf-8"))
    except Exception:
        sessions = {}
    best, best_at = "", 0
    for sid, info in (sessions or {}).items():
        try:
            seen = int((info or {}).get("last_seen") or 0)
        except Exception:
            seen = 0
        if seen > best_at:
            best, best_at = str(sid), seen
    if best:
        return best
    try:
        last = json.loads((state / "last-session.json").read_text(encoding="utf-8"))
        return str(last.get("sessionId") or "")
    except Exception:
        return ""


def known_sessions(runtime_root, limit=10):
    """给页面显示/以后下拉用：页面归属 + 最近调过工具的会话。"""
    from pathlib import Path

    rows = []
    owner = page_owner(runtime_root)
    if owner:
        rows.append({"sessionId": owner, "role": "page-owner", "last_seen": 0, "scene": ""})
    # 默认优先 role=user，其次最近活跃
    rows.sort(key=lambda r: (r["role"] != "user", -int(r.get("last_seen") or 0)))
    try:
        sessions = json.loads((Path(runtime_root) / "state" / "sessions.json")
                              .read_text(encoding="utf-8"))
    except Exception:
        sessions = {}
    for sid, info in (sessions or {}).items():
        if sid == owner:
            continue
        rows.append({"sessionId": str(sid),
                     "role": str((info or {}).get("role") or "unknown"),
                     "last_seen": int((info or {}).get("last_seen") or 0),
                     "scene": str((info or {}).get("scene") or "")})
    rows.sort(key=lambda r: (r["role"] != "page-owner", -r["last_seen"]))
    return rows[:limit]


def list_sessions(runtime_root, origin="", limit=20):
    """列会话（带标题）。失败返回 []，绝不影响叫醒本身。

    对面 18:40：标题在 /api/session/list 的 item.projections.values.title。
    """
    secret = session_secret()
    base = origin or find_origin(runtime_root)
    if not secret or not base:
        return []
    try:
        raw = _post(base, mint_cookie(base, secret), "session/list", {"_request": {}})
    except Exception:
        return []
    body = raw.get("result") if isinstance(raw, dict) else None
    value = (body or {}).get("value") if isinstance(body, dict) else None
    items = (value or {}).get("items") if isinstance(value, dict) else None
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = ""
        try:
            title = str(((item.get("projections") or {}).get("values") or {}).get("title") or "")
        except Exception:
            title = ""
        rows.append({
            "sessionId": str(item.get("sessionId") or ""),
            "title": title or "(无标题)",
            "updatedAt": int(item.get("updatedAt") or 0),
            "running": bool(item.get("running")),
        })
    rows.sort(key=lambda r: r["updatedAt"], reverse=True)
    return rows[:limit]


def session_running(runtime_root, session_id):
    """目标会话现在是不是还"在一轮里"（对面 2026-11-15 17:35 的判据）。

    为什么用它：值守中的消息不该再被注入成新一轮 —— 如果它正跑着一轮，
    消息留给它正在跑的 wait 取走就行。`running` 只有 DSH 知道（session/list）。
    查不到返回 None：调用方自己决定保守（当成在跑）还是激进。
    """
    sid = str(session_id or "")
    if not sid:
        return None
    try:
        for row in list_sessions(runtime_root, limit=60):
            if row.get("sessionId") == sid:
                return bool(row.get("running"))
    except Exception:
        return None
    return None


def enrich_sessions(runtime_root, rows, limit=12):
    """把 known_sessions 的结果补上标题/运行状态，按 updatedAt 倒序，限制条数。

    known_sessions 只知道自己见过谁；标题只有 DSH 知道 —— 两张表按 sessionId 合。
    """
    listed = list_sessions(runtime_root, limit=60)
    by_id = {r["sessionId"]: r for r in listed}
    merged = []
    for row in rows or []:
        sid = str(row.get("sessionId") or "")
        info = by_id.get(sid) or {}
        merged.append({
            "sessionId": sid,
            "role": row.get("role") or "unknown",
            "scene": row.get("scene") or "",
            "title": info.get("title") or "(未知会话)",
            "updatedAt": int(info.get("updatedAt") or row.get("last_seen") or 0),
            "running": bool(info.get("running")),
        })
    # known_sessions 里没有、但 DSH 里有的（比如用户在用的那个），也列出来
    known = {m["sessionId"] for m in merged}
    for item in listed:
        if item["sessionId"] in known:
            continue
        merged.append({
            "sessionId": item["sessionId"], "role": "recent", "scene": "",
            "title": item["title"], "updatedAt": item["updatedAt"],
            "running": item["running"],
        })
    merged.sort(key=lambda r: r["updatedAt"], reverse=True)
    return merged[:limit]


def _dedupe_ok(runtime_root, scene, text, window_s=60):
    """60 秒去重（对面 16:50 ③）：同场景 + 同句内容只投一次。"""
    import time
    from pathlib import Path

    key = ("%s|%s" % (scene or "", text or ""))[:300]
    path = Path(runtime_root) / "state" / "wake-dedupe.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    now = time.time()
    last = float(data.get(key) or 0)
    if now - last < window_s:
        return False
    data = {k: v for k, v in data.items() if now - float(v or 0) < window_s}
    data[key] = now
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return True


def send(runtime_root, text, session_id="", origin="", mode="", scene="", source="页面", dedupe=True):
    """往会话里注入一条消息。返回 {ok, reason, target, origin}，不抛异常。"""
    secret = session_secret()
    if not secret:
        return {"ok": False, "reason": "no-secret"}
    target = str(session_id or "") or pick_target(runtime_root)
    if not target:
        return {"ok": False, "reason": "no-session"}
    base = origin or find_origin(runtime_root)
    if not base:
        return {"ok": False, "reason": "no-origin", "target": target}
    if dedupe and not _dedupe_ok(runtime_root, scene, text):
        return {"ok": True, "deduped": True, "target": target, "reason": "same message within 60s"}
    chosen_mode, age_ms = (mode, None) if mode else pick_mode(runtime_root, session_id=target)
    try:
        result = _post(base, mint_cookie(base, secret), "session/prompt", {
            "request": {
                "sessionId": target, "mode": chosen_mode,
                "content": [{"type": "text", "text": "（%s）%s" % (source, text)}],
                "requestId": str(uuid.uuid4()),
            },
        })
    except urllib.error.HTTPError as exc:
        return {"ok": False, "reason": "http-%s" % exc.code, "target": target, "origin": base}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)[:120], "target": target, "origin": base}
    title = ""
    try:
        for row in list_sessions(runtime_root, limit=80):
            if row["sessionId"] == target:
                title = row["title"]
                break
    except Exception:
        title = ""
    out = {"ok": True, "target": target, "target_title": title, "origin": base,
           "mode": chosen_mode, "source": source, "result": result}
    if age_ms is not None:
        out["idle_ms"] = age_ms
        if chosen_mode == "queue":
            # 忙时给个"约 N 秒"的估计：剩下的等待 + 一条命令的余量
            out["eta_s"] = max(1, int(round((5000 - age_ms) / 1000.0)) + 2)
    return out
