# -*- coding: utf-8 -*-
"""从 cli.py 纯搬运出来的发送命令实现（cmd_send / _cmd_send_inner / _prof）。逻辑未改。"""
import json
import os
import time

from . import cli_base
from . import cli_forward
from . import pipeline
from .cli_base import (BASE, Logger, _coerce, _emit, _fail, _guard_refuse,
                       _guard_stop, _ok, _paths, _scene, default_log_root)
from .cli_forward import (_ensure_session, _forward_to_web, _session_alive,
                          _session_http, _warn_page_not_seeing)
from .cli_web import _default_scene
from . import push as push_mod
from . import diag
from . import cli_misc
from . import io as serial_io
from .dangers import explain as danger_explain, matching as danger_match
from .ports import resolve_port, same_model_ports
from .errors import BridgeError
from .rules import RuleEngine
from .state import SharedState, _safe_name
from .swallow import swallow

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _prof(line):
    """SERIAL_BRIDGE_PROFILE=1 时把分段耗时打到 stderr（B49 用）。"""
    import os
    import sys
    if os.environ.get("SERIAL_BRIDGE_PROFILE"):
        sys.stderr.write("[profile-cli] %s\n" % line)


def cmd_send(paths, args):
    from .port_yield import guard
    import time as _pt
    _t0 = _pt.time()
    with guard(paths):      # 发送期间让补采跳拍，别抢口
        _guard_ms = (_pt.time() - _t0) * 1000.0
        _t1 = _pt.time()
        result = _cmd_send_inner(paths, args)
        _inner_ms = (_pt.time() - _t1) * 1000.0
        _prof("guard_wait=%.0fms inner=%.0fms total=%.0fms"
              % (_guard_ms, _inner_ms, (_pt.time() - _t0) * 1000.0))
        return result
def _cmd_send_inner(paths, args):
    from . import pipeline as _pm
    def _ok_send(payload):
        """S1：推断来的场景要在 JSON 里说明，否则 AI 只读 JSON 时看不出。"""
        try:
            note = str(getattr(scene, "cfg", {}).get("_infer_note") or "")
            if note and isinstance(payload, dict):
                payload = dict(payload)
                payload["scene_source"] = "inferred(only_usb_port+only_scene)"
                payload["note"] = note
        except Exception as exc:  swallow("cli.py:98", exc)
        _out = _pm.decorate_safe(payload, paths, str(getattr(args, "scene", "") or ""))
        return _ok(_out)
    _where_location = cli_forward.resolve_where(paths, getattr(args, "where", ""))
    adhoc_com = str(getattr(args, "com", "") or "").strip()
    adhoc_baud = int(getattr(args, "baud", 0) or 0)
    if args.scene:
        scene = _scene(paths, args.scene)
    elif (not adhoc_com and (_where_location or getattr(args, "location", ""))
          and cli_forward.scene_for_location(
              paths, _where_location or str(getattr(args, "location", "") or "").strip())):
        _loc = _where_location or str(getattr(args, "location", "") or "").strip()
        _borrowed = cli_forward.scene_for_location(paths, _loc)
        scene = _scene(paths, _borrowed)
        args.scene = _borrowed                 # 走正常场景路径（含门禁/历史/规则）
    elif adhoc_com or _where_location or getattr(args, "location", ""):
        from .config import Scene
        _loc = _where_location or str(getattr(args, "location", "") or "").strip()
        scene = Scene("(临时)", "", {
            "com": adhoc_com, "baud": adhoc_baud or 115200,
            "newline": "\r\n", "match": "", "match_vid_pid": "",
            "match_location": _loc,
        })
    else:
        from . import scene_infer as _si
        _fp_scene, _fp_note, _fp_many = _si.infer_by_fingerprint(paths)
        if _fp_many:
            raise BridgeError(
                "scene_ambiguous",
                "按指纹认出了多个场景：%s，需要你选一个。" % "、".join(_fp_many),
                hint=["serial_send(scene=\"<名字>\") 指定一个"])
        if _fp_scene:
            args.scene = _fp_scene
            scene = _scene(paths, _fp_scene)
            try:
                scene.cfg["_infer_note"] = _fp_note
                from . import cli_base as _cb2
                _cb2.note_inferred(_fp_scene, _fp_note, source="fingerprint")
            except Exception as exc:  swallow("cli.py:137", exc)
            print(_fp_note)
            _inferred = None
        else:
            _inferred, _infer_note = cli_misc.infer_single_scene(paths)
        if _fp_scene:
            pass
        elif _inferred:
            args.scene = _inferred
            scene = _scene(paths, _inferred)
            try:
                scene.cfg["_infer_note"] = _infer_note
                from . import cli_base as _cb
                _cb.note_inferred(_inferred, _infer_note)
            except Exception as exc:  swallow("cli.py:152", exc)
            print(_infer_note)
        else:
            raise BridgeError(
                "scene_missing",
                "要么给 scene（用 serial_list 看有哪些），要么给 com（直接说哪个口）。",
                hint=["run serial_list to see which ports are plugged in",
                      "e.g. serial_send(com=\"COM10\", text=\"AT\")"],
            )
    import time as _pt2
    _t_ir = _pt2.time()
    from . import identity_resolve as _ir   # S5：身份优先决定口/速率
    _ir.apply(paths, scene, args)
    _ir_ms = (_pt2.time() - _t_ir) * 1000.0; _t_sc = _pt2.time()
    from . import send_check as _sc
    _sc.maybe_check(paths, scene, args)
    _sc_ms = (_pt2.time() - _t_sc) * 1000.0
    _prof("identity=%.0fms send_check=%.0fms" % (_ir_ms, _sc_ms))
    from . import binary_send as _bin
    _binary = _bin.maybe_send_binary(paths, scene, args, adhoc_com, adhoc_baud)
    if _binary is not None:
        return _ok_send(_binary)
    cli_forward.refuse_if_user_waiting(paths)
    if args.scene:
        from . import scene_gate
        scene_gate.require(paths["runtime_root"], scene.name)
    if cli_forward.maybe_rename_port(paths, args):
        return _ok_send({"renamed": True})
    cfg = dict(scene.cfg)
    cfg["_scene"] = scene.name
    cfg["_runtime_root"] = paths["runtime_root"]   # 16:15 排除法要用历史反查
    cfg["_paths"] = paths                            # 20:45 C：起会话要用 log/protocol 根
    cfg["_keep_ms"] = cli_forward.keep_ms(paths, getattr(args, "keep_ms", 0))
    cfg["_command"] = args.command          # diag 用：判断是不是 AT 类命令
    cfg["_reason"] = "tool" if str(getattr(args, "actor", "") or "").lower() == "ai" else "cli"
    if _where_location or getattr(args, "location", ""):
        cfg["match_location"] = _where_location or str(args.location).strip()
        cfg.pop("_override_com", None)
    if adhoc_com:
        cfg["_explicit_com"] = True
        cfg["com"] = adhoc_com
        cfg["_override_com"] = adhoc_com
    if adhoc_baud:
        cfg["baud"] = adhoc_baud
    state = SharedState(paths["runtime_root"], scene.name)
    try:
        from . import port_history
        _hist = port_history.for_scene(paths["runtime_root"], scene.name)
        if _hist and _hist.get("location"):
            cfg["_last_location"] = _hist["location"]
    except Exception as exc:  swallow("cli.py:200", exc)
    try:
        saved_loc = str(state.read().get("last_location") or "").strip()
        if saved_loc and not str(cfg.get("match_location") or "").strip():
            cfg["_last_location"] = saved_loc
    except Exception as exc:  swallow("cli.py:206", exc)
    logger = Logger(paths["log_root"], scene.name)
    actor = (args.actor or "human").lower()
    if actor == "ai":
        allowed, current = state.check_ai_allowed()
        if not allowed:
            reason = state.ai_block_reason() or ""
            try:
                state.append_alert({
                    "rule": "控制权拦截",
                    "blame": "AI 尝试发送「%s」被拒（控制权在 %s）"
                             % (args.command[:40], current.get("state")),
                })
            except Exception as exc:  swallow("cli.py:221", exc)
            raise BridgeError(
                "control_blocked",
                "control is with the human (%s) - AI stopped at this step and will not retry."
                " Flip the control switch (back to AI) and continue from the next step." % current.get("state"),
                hint=[reason,
                      "any command from the human pulls control back to human automatically",
                      "see the current state: serial_status"],
            )
    else:
        try:
            from .uiprefs import read_prefs
            hold = float(read_prefs(paths).get("human_hold_seconds") or 3)
        except Exception:
            hold = 3.0
        state.note_human_command(hold_s=hold)
    if args.auto:
        engine = RuleEngine(scene.watch_cfg())
        if not engine._is_allowed(args.command):
            raise BridgeError(
                "allowlist_blocked",
                "自动命令 %r 不在白名单内。" % args.command,
                hint=["add it to watch.allowed_auto_commands in the scene config.json",
                      "an empty allowlist blocks every auto command"],
            )
    _danger = danger_match(scene.cfg, args.command)
    _danger_warning = ""
    if _danger is not None:
        from .dangers import severity as danger_severity
        if danger_severity(_danger) == "warn":
            _danger_warning = danger_explain(_danger)
        elif not getattr(args, "yes", False):
            raise BridgeError("dangerous_command", danger_explain(_danger),
                              hint=["to send anyway add --yes (confirm: true in the tool)",
                                    "there is usually a safer alternative; see the note above and protocol.md"])
    try:
        cfg["_last_port"] = str(state.read().get("last_port") or "")
    except Exception as exc:  swallow("cli.py:262", exc)
    if bool(getattr(args, "auto_baud", False)):
        try:
            _auto_device = resolve_port(cfg)["device"]
        except BridgeError:
            raise
        return cli_forward.auto_baud_send(paths, scene, cfg, args, actor, _auto_device)
    if bool(getattr(args, "hold", False)):
        resolved_com = ""
        try:
            resolved_com = resolve_port(cfg)["device"]
        except BridgeError:
            resolved_com = str(cfg.get("com") or "").strip()
        if not resolved_com:
            raise BridgeError("no_device", "no usable serial port; cannot open a session.",
                              hint=["run serial_list to see which ports are plugged in",
                                    "or pass com directly: serial_send(com=\"COM10\", hold=true)"])
        url = _ensure_session(paths, resolved_com, int(cfg.get("baud") or 115200),
                              float(getattr(args, "idle", 60) or 60),
                              scene_name=scene.name)
        result = _session_http(url, "/send",
                               {"text": args.command,
                                "wait": not bool(getattr(args, "no_wait", False))},
                               timeout=60)
        if not result.get("ok"):
            err = result.get("error") or {}
            raise BridgeError(err.get("kind") or "internal",
                              err.get("message") or "session send failed", hint=err.get("hint"))
        data = {
            "scene": scene.name, "command": args.command,
            "port": resolved_com, "port_source": "session",
            "response": result.get("rx_text", ""),
            "response_hex": result.get("rx_hex", ""),
            "bytes": int(result.get("bytes") or 0),
            "empty": not result.get("rx_text"),
            "session_seq": int(result.get("seq") or 0),
            "note": "会话第 %d 条（端口保持打开）" % int(result.get("seq") or 0),
        }
        if getattr(args, "no_wait", False): data["submitted"] = True
        from . import pipeline as pipeline_mod
        return _ok_send(pipeline_mod.decorate_safe(data, paths, scene.name))
    import os as _os_ack
    _cmd_key = str(getattr(args, "command", "") or "").strip().split(" ")[0]
    _acks = cfg.get("command_acks") or {}
    _expected = (str(_acks.get(_cmd_key) or _acks.get(args.command) or "") if isinstance(_acks, dict) else "")
    _cfg_ack = str(cfg.get("ack_pattern") or "")
    _has_acks = bool(cfg.get("command_acks") or cfg.get("commands"))
    # H4：陌生设备（没配 ack / 没命令表）-> 第一条非 $ 完整行就当应答
    _default_ack = r"^(OK|ERR|\+)" if (_cfg_ack or _has_acks or _expected) else r"^[^$]"
    cfg["ack_pattern"] = _expected or _cfg_ack or _default_ack
    if bool(str(getattr(args, "com", "") or "").strip()):
        cfg["_no_session"] = True          # H13：显式口就不走会话让口（会等 ~10s）
    cfg["_prefer_ack"] = True; _os_ack.environ["SERIAL_BRIDGE_ACK_PATTERN"] = str(cfg["ack_pattern"])
    _adhoc_com = bool(str(getattr(args, "com", "") or "").strip())
    via_daemon = None if _adhoc_com else cli_forward._forward_to_daemon(
        paths, scene.name, args.command, actor,
        no_wait=bool(getattr(args, "no_wait", False)),
        ack_pattern=cfg["ack_pattern"])
    if via_daemon is not None:
        return _ok_send(cli_forward._require_reply(via_daemon, cfg))
    # H13：显式给了 com 就别再试页面转发（页面不在跑/场景不同时白等 5 秒）
    forwarded = None if _adhoc_com else _forward_to_web(
        paths, scene.name, args.command, actor,
        com=str(getattr(args, "com", "") or ""),
        baud=int(getattr(args, "baud", 0) or 0),
        ack_pattern=cfg["ack_pattern"])
    if forwarded is None:
        try:
            from . import web_service
            _, cleaned = web_service.live_instance(paths, scene.name)
        except Exception:
            cleaned = False
        _warn_page_not_seeing(paths, scene.name)
    if forwarded is not None:
        if not forwarded.get("ok"):
            err = forwarded.get("error") or {}
            raise BridgeError(err.get("kind") or "internal",
                              err.get("message") or "网页转发失败",
                              hint=err.get("hint"))
        accepted_only = forwarded.get("mode") == "watch"
        forward_note = ("经页面实例发送（页面处于监视模式）"
                        if accepted_only else "经页面实例发送（页面处于轻模式）")
        data = {
            "scene": scene.name,
            "command": args.command,
            "port": forwarded.get("port") or "",
            "port_source": forwarded.get("port_source") or "web",
            "note": forwarded.get("note") or "已交给网页发送",
            "response": forwarded.get("rx_text") or "",
            "response_hex": forwarded.get("rx_hex") or "",
            "bytes": int(forwarded.get("bytes") or 0),
            "elapsed_ms": int(forwarded.get("elapsed_ms") or 0),
            "empty": not bool(forwarded.get("rx_text")),
            "forwarded": True,
            **({"warning": (forwarded.get("warning") or _danger_warning)}
               if (forwarded.get("warning") or _danger_warning) else {}),
        }
        if accepted_only:
            data["note"] = "已交给网页发送（监视模式，回显在网页上）"
        from . import forward_view
        if forward_view.adopt_forwarded(data, forwarded)[1]:
            return _ok(cli_forward._require_reply(data, cfg))
        try:
            if data.get("port"):
                state.remember_port(data["port"])
        except Exception as exc:  swallow("cli.py:354", exc)
        return _ok_send(cli_forward._require_reply(data, cfg))
    resolved = cli_forward.resolve_or_ask(paths, scene.name, cfg)
    from . import listener as _listener   # P1：发命令前让监听让口
    _paused = _listener.request_pause(paths["runtime_root"])
    if getattr(args, "no_wait", False):
        sent = serial_io.send_only(cfg, resolved["device"], args.command)
        push_mod.push_frame(paths, scene.name, args.command, "",
                            push_mod.push_source(actor), resolved.get("device", ""))
        logger.append("TX", args.command, resolved.get("device", ""))
        state.update(port=resolved["device"], baud=int(cfg.get("baud") or 0),
                     scene=scene.name)
        return _ok_send({
            "scene": scene.name,
            "command": args.command,
            "port": resolved["device"],
            "port_source": resolved["source"],
            "note": resolved["note"],
            "response": "",
            "response_hex": "",
            "bytes": 0,
            "submit_ms": sent["submit_ms"],
            "elapsed_ms": sent["submit_ms"],
            "empty": True,
            "submitted": True,
        })
    try:
        stale_page = False
        import time as _pt3
        _t_web = _pt3.time()
        try:
            from . import web_service
            _info, _cleaned = web_service.live_instance(paths, scene.name)
            stale_page = bool(_cleaned)
        except Exception:
            stale_page = False
        _prof("web_live=%.0fms" % ((_pt3.time() - _t_web) * 1000.0))
        _t_send = _pt3.time()
        result = cli_forward.send_with_budget(
            cfg, resolved["device"], args.command,
            budget_s=float(getattr(args, "send_budget", 0) or 0) or None,
            retry_once=bool(getattr(args, "retry_once", False)),
            dangerous=(_danger is not None), retry_busy=stale_page)
        _prof("send_call=%.0fms" % ((_pt3.time() - _t_send) * 1000.0))
        if getattr(args, "retry_once", False) is False and isinstance(result, dict):
            result.pop("retry_note", None)
        try:
            state.remember_port(resolved["device"])
            loc = str(resolved.get("location") or "").strip()
            if not loc:
                from .ports import scan_ports
                for item in scan_ports():
                    if str(item.get("device") or "").upper() == str(resolved["device"]).upper():
                        loc = str(item.get("location") or "")
                        break
            if loc:
                try:
                    from . import port_history
                    port_history.remember(paths["runtime_root"], resolved["device"],
                                          scene=scene.name, location=loc,
                                          vid_pid=str(resolved.get("vid_pid") or ""))
                except Exception as exc:  swallow("cli.py:414", exc)
        except Exception as exc:  swallow("cli.py:416", exc)
    except BridgeError as exc:
        if exc.kind == "ambiguous_device" and not getattr(args, "com", "") and not getattr(args, "where", ""):
            try:
                from . import notes as notes_mod, pending_question
                options = [str(item.split()[0]) for item in (exc.candidates or [])][:4]
                evidence = {opt: "位置 " + opt for opt in options}
                question = "哪个口是「%s」？" % scene.name
                pending_question.ask(paths["runtime_root"], question, options,
                                     evidence=evidence, scene=scene.name)
                notes_mod.append(paths["runtime_root"], scene.name,
                                 "%s 候选：%s（回一句口号就行；说「等待」我就继续等）"
                                 % (question, " / ".join(options)),
                                 actor="ai", target="human", need="action", source="agent")
                raise BridgeError(
                    "need_port_choice", question + " 候选：" + " / ".join(options),
                    hint=["just answer with a port name (e.g. COM7)", "or click \"wait a bit longer\" on that row in the page"],
                    candidates=options)
            except BridgeError:
                raise
            except Exception as exc:  swallow("cli.py:437", exc)
        push_mod.push_frame(paths, scene.name, args.command, "",
                            push_mod.push_source(actor),
                            error_kind=exc.kind, error_message=exc.message)
        if exc.kind == "port_busy":
            diag.explain_port_busy(exc, paths, HERE)
        if exc.kind == "no_response":
            if not cfg.get("_explicit_com"):
                diag.diagnose_moved_device(cfg, resolved["device"])
            diag.explain_no_response(exc, resolved, cfg, scene.name)
        raise
    push_mod.push_frame(paths, scene.name, args.command,
                        result.get("rx_text") or "",
                        push_mod.push_source(actor), resolved.get("device", ""))
    logger.append("TX", args.command, resolved.get("device", ""))
    _rx = result.get("rx_text")
    if _rx:
        logger.append("RX", _rx)
    elif isinstance(result, dict) and "rx_text" not in result:
        try:
            logger.append("WARN", "这一路没有回显字段（rx_text 缺失）")
        except Exception as exc:
            swallow("cli.py:b50-note", exc)
    state.update(port=resolved["device"], baud=int(cfg.get("baud") or 0), scene=scene.name)
    _cmd_acks = cfg.get("command_acks") or {}
    _cmd_head = str(getattr(args, "command", "") or "").strip().split(" ")[0]
    _expect = ""
    if isinstance(_cmd_acks, dict):
        _expect = str(_cmd_acks.get(_cmd_head) or _cmd_acks.get(args.command) or "")
    ack_missing = False
    retried_no_ack = False
    if _expect:
        import re as _re_ack
        _seen = any(_re_ack.search(_expect, line.strip())
                    for line in str(result.get("rx_text") or "").splitlines())
        if not _seen:
            ack_missing = True
            _sc.miss(paths, scene.name, resolved["device"])
            if bool(cfg.get("retry_on_no_ack")):
                try:
                    again = serial_io.transact(cfg, resolved["device"], args.command)
                    retried_no_ack = True
                    if again:
                        result = again
                        _seen2 = any(_re_ack.search(_expect, line.strip())
                                     for line in str(again.get("rx_text") or "").splitlines())
                        ack_missing = not _seen2
                except Exception as exc:
                    swallow("cli.py:b54-retry", exc)
    garbage_hint = diag.explain_garbage(result.get("rx_text") or "", resolved, cfg, scene.name)
    wait_s = float(result.get("release_wait_s") or 0.0) if isinstance(result, dict) else 0.0
    data = {
        "scene": scene.name,
        "command": args.command,
        **({"warning": _danger_warning} if _danger_warning else {}),
        "port": resolved["device"],
        "port_source": resolved["source"],
        "note": resolved["note"],
        "response": (result.get("rx_text") or result.get("text")
                     or result.get("response") or ""),
        "response_hex": result.get("rx_hex") or "",
        "bytes": result.get("bytes") or 0,
        **({"retry_note": result["retry_note"]} if result.get("retry_note") else {}),
        **({"release_wait_s": wait_s} if wait_s
           else {}),
        **({"note": "等了 %.1f 秒（页面刚关闭，串口句柄在释放）" % wait_s} if wait_s else {}),
        **({"hints": garbage_hint} if garbage_hint else {}),
        **({"ack_missing": True} if ack_missing else {}),
        **({"retried": True} if retried_no_ack else {}),
        "elapsed_ms": result["elapsed_ms"],
        "empty": result["empty"],
        **({"reused_session": True} if result.get("reused_session") else {}),
        **({"new_session": True} if result.get("new_session") else {}),
    }
    return _ok_send(cli_forward._require_reply(data, cfg))
