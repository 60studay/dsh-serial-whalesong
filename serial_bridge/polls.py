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
from .swallow import swallow
import json
import os
import re
import threading
import time
from . import cadence as _cadence_mod
MIN_MS, MAX_MS, DEFAULT_MS = 100, 5000, 300
_loop = {"thread": None, "stop": None}
DEBOUNCE_S = 30.0
def _rotate_log(path, limit=1024 * 1024, keep=2):
    """polls.log 超过 limit 就轮转，保留 keep 份。"""
    try:
        if os.path.getsize(path) <= limit:
            return
        for index in range(keep, 0, -1):
            old = "%s.%d" % (path, index)
            new = "%s.%d" % (path, index + 1)
            if os.path.isfile(old):
                if index == keep:
                    os.remove(old)
                else:
                    os.replace(old, new)
        os.replace(path, path + ".1")
    except OSError:
        pass
def _log(paths, message):
    """补采日志（排查"序列到底写没写"用）。"""
    import time as _t
    path = os.path.join(str((paths or {}).get("runtime_root") or "."), "state", "polls.log")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s %s\n" % (_t.strftime("%H:%M:%S"), message))
    except OSError:
        pass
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
        parse = item.get("parse") or {}; rule = {}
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
    if not rule:
        return None
    regex = rule.get("regex")
    if regex is None and rule.get("pattern"):
        try:
            regex = re.compile(str(rule["pattern"]))
        except re.error:
            regex = None
    if regex is None:
        return None
    match = regex.search(str(line or "").strip())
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
def sample_once(cfg, device, poll, timeout_s=1.0, detail=None, tries=0):
    """发一条补采命令、读回包、按配置解析。返回 [{line, fields}]。
    设备在主动上报时，一次读取常常只拿到 $P/$M 遥测，E 的回包被错过；
    所以最多重试 tries 次，每次收到的行都过一遍规则，命中即返回。
    detail（dict，可选）会写清楚为什么没拿到：error=port_busy/timeout/empty/no-match
    """
    from . import io as serial_io
    info = detail if detail is not None else {}
    if not tries:
        tries = 1 if (poll.get("parse") or {}).get("pattern") else 3
    last_text = ""
    _busy_marker = ""
    try:
        _root = str((cfg or {}).get("_runtime_root") or "")
        if _root:
            _busy_marker = os.path.join(_root, "state", "send.busy")
    except Exception:
        _busy_marker = ""
    _t_start = time.time()
    _prof_rows = []
    _prof_on = bool(os.environ.get("SERIAL_BRIDGE_POLL_PROFILE"))
    def _prof_flush():
        if not _prof_on:
            return
        try:
            import json as _json_p
            root = str((cfg or {}).get("_runtime_root") or "")
            if not root:
                return
            path = os.path.join(root, "state", "poll-timing.jsonl")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(_json_p.dumps({"cmd": str(poll.get("command"))[:20],
                                            "total_ms": round((time.time() - _t_start) * 1000.0),
                                            "attempts": _prof_rows},
                                           ensure_ascii=False) + "\n")
        except Exception:
            pass
    for _attempt in range(max(1, int(tries))):
        if _busy_marker and os.path.isfile(_busy_marker):
            info["error"] = "yielded"; info["reply"] = "让给手动命令"
            try:   # H13：有人在等口 -> 立刻放掉保活句柄（否则 CLI 要等到 keep 过期）
                from . import io as _io_keep
                with _io_keep._keep_lock:
                    _io_keep._keep_drop_locked()
            except Exception:
                pass
            return []
        try:
            _fast = dict(cfg)
            _fast["_prefer_ack"] = False ; _fast["_reason"] = "polls"
            _fast["keep_port_s"] = max(1.0, float(cfg.get("keep_port_s") or 2.0)) ; _fast["_runtime_root"] = str((cfg or {}).get("_runtime_root") or "")
            _fast["_poll_prof"] = False  # B66：由 run() 统一写一行
            if _busy_marker:
                _fast["_stop_file"] = _busy_marker
            _fast["wait_first_byte_ms"] = 150
            _fast["quiet_ms"] = min(int(_fast.get("quiet_ms") or 120), 20)
            _fast["read_timeout_ms"] = min(int(_fast.get("read_timeout_ms") or 800), 120)
            _fast["tail_ms"] = 0; _fast["drain_ms"] = 0; _fast["_skip_flush_wait"] = True
            _parse = (poll.get("parse") or {})
            if _parse.get("pattern"):
                _fast["match_regex"] = _parse["pattern"]
                _fast["line_quiet_ms"] = 999999  # 自动 60ms 方案实测 0%，已回退
                _ml = _parse.get("max_lines")
                _fast["max_lines"] = 0 if _ml is None else max(0, int(_ml))
            _fast["match_timeout_ms"] = int(_parse.get("match_timeout_ms") or 150)
            _t_try = time.time()
            from . import gate as _gate
            _t_gate = time.time()
            _root = str((cfg or {}).get("_runtime_root") or "")
            _pending_path = (os.path.join(_root, "state", "send-pending.json")
                             if _root else "")
            if _pending_path: _fast["_stop_file"] = _pending_path   # H9-C：手动发送能打断这一拍
            if _pending_path and os.path.isfile(_pending_path):
                try:
                    if time.time() - os.path.getmtime(_pending_path) < 1.0:
                        info["skipped"] = "send-pending"
                        try:   # H9-B：手动发送在等口 -> 放保活句柄
                            from . import io as _io_pend
                            with _io_pend._keep_lock: _io_pend._keep_drop_locked()
                        except Exception: pass
                        continue
                except OSError:
                    pass
            try:   # H9-A：刚有人等锁 -> 这一拍让出去
                _waiter = os.path.join(_root or "", "state", "wait-owner.json")
                if _root and time.time() - os.path.getmtime(_waiter) < 0.6:
                    info["skipped"] = "waiter"; continue
            except OSError: pass
            info["stage"] = "gate"
            with _gate.priority(1):
                info["stage"] = "transact"; info["gate_wait_ms"] = round((time.time() - _t_gate) * 1000.0, 1)
                result = serial_io.transact(_fast, device, poll["command"])
                info["stage"] = "done"
                info["prof"] = dict(_fast.get("_prof") or {}); info["prof"]["opened_kind"] = _fast.get("_opened_kind") or ""
                info["bytes_in"] = int(result.get("bytes") or 0)
            if _prof_on:
                _prof_rows.append({"ms": round((time.time() - _t_try) * 1000.0),
                                   "bytes": int(result.get("bytes") or 0),
                                   "error": str(detail.get("error") or "") if detail else ""})
        except Exception as exc:
            _kind = str(getattr(exc, "kind", "") or "")
            if _kind in ("port_busy", "deadline_exceeded", "port_missing"):
                info["skipped"] = "lock-" + _kind      # 让口/超预算：这一拍跳过，不算失败
            else:
                info["error"] = type(exc).__name__; info["err_name"] = type(exc).__name__
            info["err_detail"] = str(exc)[:80]
            info["reply"] = str(exc)[:120]
            continue
        text = result.get("rx_text") or result.get("response") or ""
        last_text = last_text or str(text).strip()[:120]
        rows = []
        _t_parse = time.time()
        for line in str(text).splitlines():
            fields = parse_line(line, poll.get("parse"))
            if fields:
                rows.append({"line": line, "fields": fields})
        info["parse_ms"] = round((time.time() - _t_parse) * 1000.0, 1)
        if rows:
            _prof_flush()
            info["error"] = ""
            info["reply"] = last_text
            info["tries"] = _attempt + 1
            return rows
    _prof_flush()
    if not info.get("error"):
        info["error"] = "no-match" if last_text else "empty"
    info["reply"] = last_text
    return []
_cadence = None
def _wake_path(paths):
    import os as _os
    return _os.path.join(str((paths or {}).get("runtime_root") or "."),
                         "state", "poll-wake.json")
def wake(paths, scene=""):
    """事件优先：手动/AI 发送前调一次，让补采立刻切 active。"""
    import json as _json
    import os as _os
    import time as _t
    try:
        path = _wake_path(paths)
        _os.makedirs(_os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            _json.dump({"ts": _t.time(), "scene": str(scene or "")}, handle)
    except Exception:
        pass
def _tick_cadence(paths, stats, rows, poll):
    """每拍算一次节拍（读 wake 文件、比对字段、返回间隔 ms）。"""
    import json as _json
    import os as _os
    import time as _t
    global _cadence
    if _cadence is None:
        _cadence = _cadence_mod.Cadence()   # mid 基线固定 300
    try:
        wpath = _wake_path(paths)
        if _os.path.isfile(wpath):
            with open(wpath, encoding="utf-8") as handle:
                data = _json.load(handle) or {}
            if _t.time() - float(data.get("ts") or 0) < 3.0:
                _cadence.wake(_t.time())
                try:
                    _os.unlink(wpath)
                except OSError:
                    pass
        changed, snap = _cadence_mod.changed_fields(stats.get("snap"), rows)
        stats["snap"] = snap
        streak = int(stats.get("cad_streak") or 0) + 1 if changed else 0
        stats["cad_streak"] = streak
        return _cadence.step(_t.time(), streak >= 2), _cadence
    except Exception:
        return int(poll.get("every_ms") or 300), _cadence
def start(paths, cfg, device, scene=""):
    """起常驻补采线程（幂等）。没有 extra_polls 就什么都不做。"""
    polls = polls_of(cfg)
    if not polls:
        try:
            from .ports import resolve_port
            _dev = str(resolve_port(dict(cfg or {})).get("device") or "")
        except Exception as exc:
            swallow("polls.py:boot-no-polls", exc)
            _dev = str((cfg or {}).get("com") or "")
        write_state(paths, active=False, configured=False, scene=scene,
                    device=_dev, stopped_at=round(time.time(), 3),
                    readonly=False, shared_with=[])
        return {"active": False, "polls": 0, "line": "本场景没配 extra_polls"}
    sig = (str(scene or ""), str(device or ""),
           tuple((str(item.get("command") or ""), int(item.get("every_ms") or 0),
                  str(((item.get("parse") or {}).get("pattern") or "")))
                 for item in polls))
    if _loop.get("thread") is not None and _loop["thread"].is_alive():
        if _loop.get("sig") == sig:
            return {"active": True, "polls": len(polls), "line": "补采已在跑"}
        try:
            stop(paths, wait_s=3.0)
        except Exception as exc:  swallow("polls.py:162-restart", exc)
    _loop["sig"] = sig
    event = threading.Event()
    _loop["stop"] = event
    _loop.setdefault("events", []).append(event)   # B9：停的时候要把"所有"线程都停
    stats = {"samples": 0, "rounds": 0, "since": time.time(), "device": device,
             "scene": scene, "last": {}}
    try:
        _old = read_state(paths) or {}
        write_state(paths,
                    total_ok_count=int(_old.get("total_ok_count") or _old.get("ok_count") or 0),
                    total_fail_count=int(_old.get("total_fail_count")
                                         or _old.get("fail_count") or 0),
                    ok_count=0, fail_count=0, rate_session=None,
                    avg_interval_ms=None, samples_n=0,
                    tx_ms=None, wait_ms=None, wait_owner_ms=None,
                    started_at=round(time.time(), 3), stopped_at=None,
                    readonly=False, shared_with=[])
    except Exception as exc:  swallow("polls.py:167", exc)
    def run():
        from . import capture
        while not event.is_set():
            for poll in polls:
                if event.is_set():
                    break
                _tick_start = time.time()
                busy = os.path.join(str(paths.get("runtime_root") or "."), "state", "send.busy")
                _wait_owner = 0.0
                while os.path.isfile(busy) and not event.is_set():
                    event.wait(0.05)
                    _wait_owner += 0.05
                _tx_start = time.time()
                info = {}
                from . import serial_read as _sr
                _fd = _sr.try_acquire(paths)
                if _fd is None:
                    time.sleep(max(0.02, poll["every_ms"] / 1000.0))
                    continue
                _sampling = os.path.join(str(paths.get("runtime_root") or "."),
                                         "state", "polls-sampling")
                try:
                    os.makedirs(os.path.dirname(_sampling), exist_ok=True)
                    with io.open(_sampling, "w", encoding="utf-8") as _mark:
                        _mark.write(str(os.getpid()))
                except OSError:
                    _sampling = ""
                _hb = None
                try:
                    if _fd is not None and hasattr(_sr, "_Heartbeat"):
                        _hb = _sr._Heartbeat(paths, interval=1.0)   # B30：长单拍期间刷 ts
                except Exception:
                    _hb = None
                try:
                    rows = sample_once(dict(cfg, _runtime_root=str(paths.get("runtime_root") or ""), _scene=scene), device, poll, detail=info)
                finally:
                    if _hb is not None:
                        try:
                            _hb.close()
                        except Exception:
                            pass
                    if _sampling:
                        try:
                            os.unlink(_sampling)
                        except OSError:
                            pass
                    _sr.release(paths, _fd)
                _tx_ms = (time.time() - _tx_start) * 1000.0
                if event.is_set():      # B19：切换已被要求停 -> 这一拍结果直接丢掉
                    break
                if not rows:
                    _no_match = True
                    msg = "采样 0 行%s（命令 %s，设备 %s，原因 %s：%s）" % (
                        "·无匹配行" if _no_match else "",
                        poll["command"], device, info.get("error") or "?",
                        (info.get("reply") or "")[:60])
                    try:
                        bump_pending(paths, ok=False)
                    except Exception as exc:  swallow("polls.py:196", exc)
                    prev = read_state(paths) or {}
                    last_msg = str(prev.get("last_err") or "")
                    last_at = float(prev.get("last_err_at") or 0)
                    if msg != last_msg or (time.time() - last_at) >= 60:
                        _log(paths, msg)
                        write_state(paths, last_err_at=round(time.time(), 3))
                    state = read_state(paths)
                    write_state(paths, active=True, pid=os.getpid(), configured=True,
                                device=device, scene=scene,
                                every_ms=poll["every_ms"],
                                last_ok_at=state.get("last_ok_at"),
                                no_match=bool(_no_match), last_err=msg)
                stats["rounds"] += 1
                if rows:
                    stats["samples"] += len(rows)
                    stats["last"] = rows[-1]["fields"]
                    _t_persist = time.time()
                    try:
                        from . import series
                        batch = []
                        for row in rows:
                            batch += series.rows_from_fields(
                                int(__import__("time").time() * 1000),
                                row["fields"].get("ch") or row["fields"].get("channel") or "",
                                poll["command"], row["fields"], scene=scene)
                        written = series.append(paths, batch)
                        write_state(paths, active=True, pid=os.getpid(), configured=True,
                                    device=device, scene=scene, every_ms=poll["every_ms"],
                                    last_ok_at=round(time.time(), 3), last_err="",
                                    no_match=False)
                        try:
                            bump_pending(paths, ok=True)   # B66：攒批写
                        except Exception as exc:  swallow("polls.py:231", exc)
                    except Exception as exc:  swallow("polls.py:233", exc)
                    raw = "\n".join(row["line"] for row in rows) + "\n"
                    try:
                        capture.record(paths, device, raw.encode("utf-8", "replace"),
                                       passive=True)
                    except Exception as exc:  swallow("polls.py:239", exc)
                    _persist_ms = round((time.time() - _t_persist) * 1000.0, 1)
                else:
                    _persist_ms = 0.0
                _done = time.time()
                _prev = stats.get("last_done")
                if _prev:
                    _gap_ms = (_done - _prev) * 1000.0
                    _old = float(stats.get("avg_interval_ms") or 0)
                    stats["avg_interval_ms"] = round(
                        _gap_ms if not _old else _old * 0.8 + _gap_ms * 0.2, 1)
                    stats["samples_n"] = int(stats.get("samples_n") or 0) + 1
                stats["last_done"] = _done
                try:
                    from . import txlog as _txlog
                    _row = dict(info.get("prof") or {})
                    _row.update({"gate_wait_ms": info.get("gate_wait_ms"),
                                 "parse_ms": info.get("parse_ms"),
                                 "persist_ms": _persist_ms,
                                 "loop_total_ms": round((time.time() - _tick_start) * 1000.0, 1),
                                 "tx_ms": round(_tx_ms, 1),
                                 "ok": bool(rows), "err": str(info.get("error") or ""),
                                 "stage": str(info.get("stage") or ""),
                                 "skipped": str(info.get("skipped") or ""),
                                 "opened": (_row.get("opened_kind") == "opened"),
                                 "reused": (_row.get("opened_kind") == "reused"),
                                 "opened_kind": str(_row.get("opened_kind") or ("failed" if not rows else "unknown")),
                                 "wrote": bool(_row.get("write_ms") is not None),
                                 "bytes_in": info.get("bytes_in", 0),
                                 "flushed": bool(_row.get("drain_ms") is not None),
                                 "err_name": str(info.get("err_name") or ""),
                                 "cadence_state": (_cd.state if _cd else ""),
                                 "cadence_interval_ms": _interval_ms if "_interval_ms" in dir() else None})
                    _txlog.write(dict(cfg, _runtime_root=str(paths.get("runtime_root") or "")), _row)
                except Exception as exc:
                    swallow("polls.py:b66-row", exc)
                _cd = _cadence
                _interval_ms = int(poll.get("every_ms") or 300)
                try:
                    _interval_ms, _cd = _tick_cadence(paths, stats, rows, poll)
                except Exception:
                    _interval_ms = int(poll.get("every_ms") or 300)
                _wait_ms = max(0.0, _interval_ms - (time.time() - _done) * 1000.0)
                _avg_tx = float(stats.get("tx_ms") or 0)
                stats["tx_ms"] = round(_tx_ms if not _avg_tx else _avg_tx * 0.8 + _tx_ms * 0.2, 1)
                stats["wait_ms"] = round(_wait_ms, 1); stats["wait_owner_ms"] = round(
                    float(stats.get("wait_owner_ms") or 0) * 0.8 + _wait_owner * 1000.0 * 0.2, 1)
                try:
                    write_state(paths, avg_interval_ms=stats.get("avg_interval_ms"),
                                configured_ms=int(poll["every_ms"]),
                                samples_n=stats.get("samples_n"),
                                tx_ms=stats.get("tx_ms"), wait_ms=stats.get("wait_ms"),
                                wait_owner_ms=stats.get("wait_owner_ms"))
                except Exception as exc:  swallow("polls.py:263", exc)
                try:
                    from . import page_registry
                    _others = [row.get("scene") for row in
                               page_registry.shared_with(paths, device)]
                    _state_now = read_state(paths) or {}
                    if list(_state_now.get("shared_with") or []) != _others:
                        write_state(paths, shared_with=_others, readonly=False)
                except Exception as exc:  swallow("polls.py:262", exc)
                _every_ms = int(poll["every_ms"] or 300); _total_ms = (time.time() - _done) * 1000.0; _now = time.time()
                _target_ms = max(_every_ms, _total_ms + 30.0) if _total_ms > _every_ms else _every_ms
                _last = stats.get("last_start")
                stats["actual_interval_ms"] = round((_now - float(_last)) * 1000.0, 1) if _last else stats.get("actual_interval_ms")
                stats["last_start"] = _now; write_state(paths, actual_interval_ms=stats.get("actual_interval_ms"))
                event.wait(max(0.0, _target_ms / 1000.0 - (_now - _done)))
        stats["active"] = False
    thread = threading.Thread(target=run, name="polls", daemon=True)
    _loop["thread"] = thread
    thread.start()
    _log(paths, "补采启动：%d 条配置（命令 %s），间隔 %dms"
         % (len(polls), "、".join(str(item.get("command")) for item in polls),
            polls[0]["every_ms"]))
    write_state(paths, active=True, pid=os.getpid(), configured=True,
                polls=len(polls), every_ms=polls[0]["every_ms"],
                commands=[str(item.get("command") or "") for item in polls],
                device=device, scene=scene,
                started_at=round(time.time(), 3))
    return {"active": True, "polls": len(polls),
            "line": "补采中（%d 条，间隔 %dms）" % (len(polls), polls[0]["every_ms"])}
def stop(paths=None, wait_s=5.0):
    event = _loop.get("stop")
    thread = _loop.get("thread")
    events = list(_loop.get("events") or [])
    if event is not None and event not in events:
        events.append(event)
    for item in events:
        try:
            item.set()
        except Exception as exc:  swallow("polls.py:stop-set", exc)
    _loop["events"] = []
    if (thread is not None and thread.is_alive()
            and thread is not threading.current_thread()):
        try:
            thread.join(timeout=float(wait_s))
        except RuntimeError as exc:
            swallow("polls.py:stop-join", exc)
    _loop["thread"] = None
    _loop["stop"] = None
    try:
        from . import io as _io_keep
        with _io_keep._keep_lock:
            _io_keep._keep_drop_locked()
    except Exception as exc:  swallow("polls.py:stop-keep", exc)
    if paths:
        write_state(paths, active=False, pid=os.getpid(), configured=True,
                    stopped_at=round(time.time(), 3))
    return {"active": False, "line": "补采已停"}
def _state_path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state", "polls.json")
def _scene_state_path(paths, scene):
    import re as _re
    safe = _re.sub(r"[^\w.-]+", "_", str(scene or "").strip())
    return (os.path.join(str((paths or {}).get("runtime_root") or "."), "state",
                         "polls.%s.json" % safe) if safe else "")
_bump_buf = {"ok": 0, "fail": 0, "flushes": 0}
def bump_pending(paths, ok=True, flush_every=20):
    """B66：先攒在内存里，每 flush_every 拍才 read+write 一次 state（原来每拍都写）。"""
    _bump_buf["ok" if ok else "fail"] += 1
    _bump_buf["flushes"] += 1
    if _bump_buf["flushes"] % int(flush_every or 20):
        return
    try:
        bump_counters(paths, ok=True + 0 * 1) if False else None
    except Exception:
        pass
    flush_pending(paths)
def flush_pending(paths):
    """把攒下的成功/失败一次性写进 state（失败不影响采样）。"""
    ok, fail = int(_bump_buf.get("ok") or 0), int(_bump_buf.get("fail") or 0)
    if not ok and not fail:
        return
    _bump_buf["ok"] = _bump_buf["fail"] = 0
    try:
        state = read_state(paths) or {}
        state["ok_count"] = int(state.get("ok_count") or 0) + ok
        state["fail_count"] = int(state.get("fail_count") or 0) + fail
        write_state(paths, ok_count=state["ok_count"], fail_count=state["fail_count"])
    except Exception:
        pass
def bump_counters(paths, ok=True, rate_window_s=3600):
    """M1：累计成功/失败次数，并算最近一小时的样本（用 state/polls-hits.jsonl）。"""
    import json as _json
    import time as _time
    root = str((paths or {}).get("runtime_root") or ".")
    state = read_state(paths) or {}
    state["ok_count"] = int(state.get("ok_count") or 0) + (1 if ok else 0)
    state["fail_count"] = int(state.get("fail_count") or 0) + (0 if ok else 1)
    hits_path = os.path.join(root, "state", "polls-hits.jsonl")
    now = _time.time()
    rows = []
    try:
        os.makedirs(os.path.dirname(hits_path), exist_ok=True)
        rows = [{"t": now, "ok": bool(ok)}]
        if os.path.isfile(hits_path):
            with io.open(hits_path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = _json.loads(line)
                    except ValueError:
                        continue
                    if now - float(row.get("t") or 0) <= rate_window_s:
                        rows.append(row)
        with io.open(hits_path, "w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(_json.dumps(row) + "\n")
    except OSError:
        rows = []
    good = sum(1 for row in rows if row.get("ok"))
    state["rate_recent"] = round(good / len(rows), 3) if rows else None
    state["samples_1h"] = len(rows)
    state["rate_1h"] = state["rate_recent"]        # 兼容旧读法
    _ok = int(state.get("ok_count") or 0)
    _fail = int(state.get("fail_count") or 0)
    state["rate_session"] = round(_ok / (_ok + _fail), 3) if (_ok + _fail) else None
    write_state(paths, **state)
    return state
def write_state(paths, **values):
    """把补采状态落盘（页面进程写，CLI 读；线程本身跨进程看不到）。
    合并写：调用方只给自己知道的键，别把 ok_count/rate_1h 这类计数键冲掉（M1）。
    """
    import json as _json
    merged = read_state(paths) or {}
    merged.update(values)
    values = merged
    path = _state_path(paths)
    targets = [path]
    scene_path = _scene_state_path(paths, values.get("scene"))
    if scene_path:
        targets.append(scene_path)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        body = _json.dumps(values, ensure_ascii=False)
        for target in targets:
            tmp = target + ".tmp%d" % os.getpid()
            with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(body)
            os.replace(tmp, target)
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
def boot(paths, scene_name, device="", cfg=None):
    """页面启动时调用：按**场景当前配置**解析端口后起补采（不用缓存的口）。"""
    from .config import load_scene
    try:
        scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name)
    except Exception:
        return {"active": False}
    cfg = dict(cfg if cfg is not None else (scene.cfg or {}))
    if device:
        resolved = device
        cfg["com"] = device
    else:
        try:
            from .ports import resolve_port
            resolved = str(resolve_port(cfg).get("device") or "")
        except Exception:
            resolved = str(cfg.get("com") or "")
    try:
        from . import page_registry
        page_registry.alive_rows(paths)          # B2：先清死登记，再判同口冲突
        others = page_registry.shared_with(paths, resolved)
    except Exception as exc:
        swallow("polls.py:404", exc)
        others = []
    if others:
        _log(paths, "同口还有别的页面在用 %s（%s），本页面不起补采"
             % (resolved, "、".join(str(row.get("scene")) for row in others)))
        write_state(paths, device=resolved, scene=scene_name, active=False,
                    configured=True, readonly=False,
                    shared_with=[row.get("scene") for row in others])
        return {"active": False, "shared": others}
    result = start(paths, cfg, resolved, scene=scene_name)
    for command in (cfg.get("on_connect") or []):
        try:
            from . import io as serial_io
            serial_io.transact(dict(cfg, wait_first_byte_ms=1000), resolved, str(command))
            _log(paths, "on_connect 已发：%s" % command)
        except Exception as exc:
            _log(paths, "on_connect 失败：%s（%r）" % (command, exc))
    write_state(paths, device=resolved, scene=scene_name,
                active=bool(result.get("active")), configured=True,
                polls=int(result.get("polls") or 0),
                last_ok_at=read_state(paths).get("last_ok_at"),
                last_err=read_state(paths).get("last_err"))
    return result
def try_once(paths, cfg, device, now=None):
    """L3：真的发一条补采（30 秒防抖；没有 extra_polls 返回 None）。"""
    import json as _json
    polls = polls_of(cfg)
    if not polls:
        return None
    now = float(now if now is not None else time.time())
    root = str((paths or {}).get("runtime_root") or ".")
    marker = os.path.join(root, "state", "poll-last.json")
    try:
        with io.open(marker, encoding="utf-8") as handle:
            last = float((_json.load(handle) or {}).get("at") or 0)
    except (OSError, ValueError):
        last = 0.0
    if now - last < DEBOUNCE_S:
        return {"sent": False, "reason": "30 秒内刚补采过（%.0f 秒前）" % (now - last)}
    rows = sample_once(cfg, device, polls[0])
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_json.dumps({"at": round(now, 3),
                                      "command": polls[0]["command"]}))
    except OSError:
        pass
    return {"sent": True, "command": polls[0]["command"], "rows": rows}