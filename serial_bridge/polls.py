# -*- coding: utf-8 -*-
"""第三批 ①：extra_polls —— 配置驱动的"主动补采"。

规则（对面 10:10）：
  · 写在场景 config.json：{"extra_polls":[{"command":"E","every_ms":300,
        "parse":{"type":"regex","pattern":"...","fields":["ch","raw","total","spd"]}}]}
  · 解析规则也在配置里；**代码里不出现任何具体命令串**
  · 走常驻会话：一次开、多次发（不是每轮起进程）
  · 采到的行进 capture（source=poll）
  · 不配则该设备行为完全不变
"""
import io
import json
import os
import re
import threading
import time

MIN_MS, MAX_MS, DEFAULT_MS = 100, 5000, 300
_loop = {"thread": None, "stop": None}


def polls_of(cfg):
    """从场景配置里取 extra_polls（做范围夹紧 + 过滤非法项）。"""
    out = []
    for item in (cfg or {}).get("extra_polls") or []:
        command = str(item.get("command") or "").strip()
        if not command:
            continue
        try:
            every = int(item.get("every_ms") or DEFAULT_MS)
        except (TypeError, ValueError):
            every = DEFAULT_MS
        every = max(MIN_MS, min(MAX_MS, every))
        parse = item.get("parse") or {}
        rule = {}
        if str(parse.get("type") or "regex") == "regex" and parse.get("pattern"):
            try:
                compiled = re.compile(str(parse["pattern"]))
            except re.error:
                compiled = None
            if compiled is not None:
                rule = {"regex": compiled, "fields": list(parse.get("fields") or [])}
        out.append({"command": command, "every_ms": every, "parse": rule})
    return out


def parse_line(line, rule):
    """一行 -> {字段名: 值}；不匹配返回 None。字段名全来自配置。"""
    if not rule or not rule.get("regex"):
        return None
    match = rule["regex"].search(str(line or ""))
    if not match:
        return None
    names = rule.get("fields") or []
    out = {}
    for index, name in enumerate(names):
        try:
            out[str(name)] = match.group(index + 1)
        except (IndexError, re.error):
            break
    return out or None


def sample_once(cfg, device, poll, timeout_s=1.0):
    """发一条补采命令、读回包、按配置解析。返回 [{line, fields}]。

    走 serial_io.transact（和普通发送同一条路），拿不到口就返回 []。
    """
    from . import io as serial_io

    try:
        result = serial_io.transact(cfg, device, poll["command"])
    except Exception:
        return []
    text = result.get("rx_text") or result.get("response") or ""
    rows = []
    for line in str(text).splitlines():
        fields = parse_line(line, poll.get("parse"))
        if fields:
            rows.append({"line": line, "fields": fields})
    return rows


def start(paths, cfg, device, scene=""):
    """起常驻补采线程（幂等）。没有 extra_polls 就什么都不做。"""
    polls = polls_of(cfg)
    if not polls:
        return {"active": False, "polls": 0, "line": "本场景没配 extra_polls"}
    if _loop.get("thread") is not None and _loop["thread"].is_alive():
        return {"active": True, "polls": len(polls), "line": "补采已在跑"}
    event = threading.Event()
    _loop["stop"] = event
    stats = {"samples": 0, "rounds": 0, "since": time.time(), "device": device,
             "scene": scene, "last": {}}

    def run():
        from . import capture
        while not event.is_set():
            for poll in polls:
                if event.is_set():
                    break
                rows = sample_once(cfg, device, poll)
                if not rows:
                    _log(paths, "采样 0 行（设备静默或口被监听占着；命令 %s）"
                         % poll["command"])
                stats["rounds"] += 1
                if rows:
                    stats["samples"] += len(rows)
                    stats["last"] = rows[-1]["fields"]
                    # N22：解析结果落结构化序列（不再只写原始行）
                    try:
                        from . import series
                        batch = []
                        for row in rows:
                            batch += series.rows_from_fields(
                                int(__import__("time").time() * 1000),
                                row["fields"].get("ch") or row["fields"].get("channel") or "",
                                poll["command"], row["fields"], scene=scene)
                        written = series.append(paths, batch)
                        _log(paths, "series +%d（tag=%s ch=%s）"
                             % (written.get("written", 0), poll["command"],
                                row["fields"].get("ch") or "?"))
                    except Exception:
                        pass
                    raw = "\n".join(row["line"] for row in rows) + "\n"
                    try:
                        capture.record(paths, device, raw.encode("utf-8", "replace"),
                                       passive=True)
                    except Exception:
                        pass
                event.wait(poll["every_ms"] / 1000.0)
        stats["active"] = False

    thread = threading.Thread(target=run, name="polls", daemon=True)
    _loop["thread"] = thread
    thread.start()
    _log(paths, "补采启动：%d 条配置，间隔 %dms" % (len(polls), polls[0]["every_ms"]))
    write_state(paths, active=True, pid=os.getpid(), configured=True,
                polls=len(polls), every_ms=polls[0]["every_ms"],
                started_at=round(time.time(), 3))
    return {"active": True, "polls": len(polls),
            "line": "补采中（%d 条，间隔 %dms）" % (len(polls), polls[0]["every_ms"])}


def stop(paths=None):
    event = _loop.get("stop")
    if event is not None:
        event.set()
    _loop["thread"] = None
    _loop["stop"] = None
    if paths:
        write_state(paths, active=False, pid=os.getpid(), configured=True,
                    stopped_at=round(time.time(), 3))
    return {"active": False, "line": "补采已停"}


def _state_path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state", "polls.json")


def write_state(paths, **values):
    """把补采状态落盘（页面进程写，CLI 读；线程本身跨进程看不到）。"""
    import json as _json
    path = _state_path(paths)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_json.dumps(values, ensure_ascii=False))
    except OSError:
        pass


def read_state(paths):
    import json as _json
    try:
        with io.open(_state_path(paths), encoding="utf-8") as handle:
            return _json.load(handle) or {}
    except (OSError, ValueError):
        return {}


def status(paths=None):
    thread = _loop.get("thread")
    alive = bool(thread is not None and thread.is_alive())
    saved = read_state(paths) if paths else {}
    if alive:
        return {"active": True, "pid": os.getpid(),
                "line": "补采中（本进程）", "last_ok_at": saved.get("last_ok_at")}
    if saved.get("configured") and saved.get("active") is False:
        return {"active": False, "pid": saved.get("pid"),
                "line": "配了补采但线程没起（页面重启过？）",
                "last_ok_at": saved.get("last_ok_at")}
    if saved.get("configured") is False:
        return {"active": False, "line": "未配置补采（extra_polls 为空）"}
    return {"active": False, "line": "未在补采"}


def boot(paths, scene_name, device):
    """页面启动时调用（一行）：按场景配置起补采；没配就是 no-op。"""
    from .config import load_scene
    try:
        scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name)
    except Exception:
        return {"active": False}
    return start(paths, dict(scene.cfg or {}), device, scene=scene_name)


DEBOUNCE_S = 30.0


def _log(paths, message):
    """补采日志（排查"序列到底写没写"用）。"""
    import os as _os
    import time as _t
    path = _os.path.join(str((paths or {}).get("runtime_root") or "."), "state", "polls.log")
    try:
        _os.makedirs(_os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s %s\n" % (_t.strftime("%H:%M:%S"), message))
    except OSError:
        pass


def try_once(paths, cfg, device, now=None):
    """L3：真的发一条补采（30 秒防抖；没有 extra_polls 返回 None）。"""
    import json as _json
    import os as _os
    import time as _t

    polls = polls_of(cfg)
    if not polls:
        return None
    now = float(now if now is not None else _t.time())
    root = str((paths or {}).get("runtime_root") or ".")
    marker = _os.path.join(root, "state", "poll-last.json")
    try:
        with io.open(marker, encoding="utf-8") as handle:
            last = float((_json.load(handle) or {}).get("at") or 0)
    except (OSError, ValueError):
        last = 0.0
    if now - last < DEBOUNCE_S:
        return {"sent": False, "reason": "30 秒内刚补采过（%.0f 秒前）" % (now - last)}
    rows = sample_once(cfg, device, polls[0])
    try:
        _os.makedirs(_os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_json.dumps({"at": round(now, 3), "command": polls[0]["command"]}))
    except OSError:
        pass
    return {"sent": True, "command": polls[0]["command"], "rows": rows}
