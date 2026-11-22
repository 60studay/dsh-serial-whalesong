# -*- coding: utf-8 -*-
"""命令行入口：index.js 只跟这一层说话。

约定：
- stdout 永远是一行 JSON（``{"ok": true, "data": ...}`` 或 ``{"ok": false, "error": {...}}``）
- 失败时 **不打印 Python 堆栈**，退出码 1
- 所有设备知识来自场景config，这里只有通用逻辑

子命令（与 index.js 的工具一一对应）：
    scan                         列出串口 + 场景          → cli_query
    info   --scene S             场景参数 + 协议档案       → cli_query
    send   --scene S --command C [--as human|ai] [--auto] → 本文件（三级降级链）
    read   --scene S [--lines N] 读日志尾部               → cli_query
    status --scene S             控制权状态 + 最近告警     → cli_query
    control --scene S --action   切控制权                → cli_query
    watch  --scene S --action start|stop|status [--set k=v] → 本文件
    daemon --scene S --action start|stop|status          → 本文件
    web    --scene S [--port P] [--mode light|watch]     → cli_web
    webctl --action open|status|close|reap               → cli_web
    prefs  [--set KEY=VALUE]                             → cli_web

1.19 拆分说明：这个文件原来 751 行，塞了"输出格式 + 路径解析 + 11 个子命令 +
argparse 定义"四层。现在：
    cli_base.py   → 输出约定 / 路径规则 / 小工具（谁都要用，放这里避免循环 import）
    cli_query.py  → 五个"问一句答一句"的只读类命令
    cli_web.py    → 网页那组命令（web / webctl / prefs）
本文件只留**发送**与**入口**：`send` 的三级降级链（管家 → 网页 → 直接开串口）
是整个 CLI 里最容易出事的一段，留在入口旁边，改的时候一眼能看全。

对外引用不变：`from serial_bridge.cli import _paths / _default_scene / build_parser`
这类调用（bridge.py、daemon.py、selfcheck_*.py）照旧能用 —— 下面把名字 re-export 了。
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

from . import cli_query, cli_web
from . import cli_ask, cli_identify, cli_infer, cli_notes, cli_profile, cli_shadow
from . import io as serial_io
from . import session as session_mod
from . import push as push_mod
# 插件根目录（1.91-B：判断"是不是自己人"必须用绝对路径，不能按名字匹配）
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from . import cli_forward
from . import diag
from . import cli_clock, cli_kb, cli_prune, cli_listen, cli_silence
from . import (cli_directory, cli_segments, cli_events, cli_tap, cli_raw, cli_poll, cli_ladder, cli_index, cli_stream, cli_help, cli_calc)
from . import cli_misc
from .cli_base import (BASE, Logger, _coerce, _emit, _fail, _guard_refuse, _guard_stop, _ok, _paths,
                       _scene, default_log_root)
# `_default_scene` 是 webctl 的老入口，外部（selfcheck_webctl.py）还在从 cli 导入它
from .cli_web import _default_scene
from .errors import BridgeError
from .dangers import explain as danger_explain, matching as danger_match
from .cli_forward import (_ensure_session, _forward_to_web, _session_alive,
                          _session_http, _warn_page_not_seeing)
from .ports import resolve_port, same_model_ports
from .rules import RuleEngine
from .state import SharedState, _safe_name

# 兼容旧的导入路径：这些名字原来都定义在本文件里，别的地方还在用。
__all__ = ["BASE", "Logger", "build_parser", "main", "default_log_root",
           "cmd_daemon", "cmd_send", "cmd_watch", "_coerce", "_emit", "_fail",
           "_ok", "_paths", "_scene"]

def cmd_scene_enable(paths, args):
    """开放/关闭一个场景（A4）。默认不开放，用到才开放。"""
    from . import scene_gate
    on = not bool(getattr(args, "off", False))
    ok = scene_gate.enable(paths["runtime_root"], args.scene, on=on)
    return _ok({"scene": args.scene, "enabled": bool(ok and on),
                "all": scene_gate.enabled(paths["runtime_root"]),
                "note": ("已开放，可以用它发命令了" if on else "已关闭")})

def cmd_send(paths, args):
    # 展示层（G2 第二步）：processed 换压缩视图；legacy 原样（_ok 返回退出码，必须在这里换）
    from . import pipeline as _pm
    _ok_send = lambda p: _ok(_pm.decorate_safe(p, paths, str(getattr(args, "scene", "") or "")))

    # 1.35：场景可省。只给 --com 时造临时场景，用完就丢（场景不是入场券）
    _where_location = cli_forward.resolve_where(paths, getattr(args, "where", ""))
    adhoc_com = str(getattr(args, "com", "") or "").strip()
    adhoc_baud = int(getattr(args, "baud", 0) or 0)
    if args.scene:
        scene = _scene(paths, args.scene)
    elif (not adhoc_com and (_where_location or getattr(args, "location", ""))
          and cli_forward.scene_for_location(
              paths, _where_location or str(getattr(args, "location", "") or "").strip())):
        # 16:25：where/location 命中的位置上有"最近的场景" → **借它的 baud/newline/规则**，
        # 只把口位置换掉。否则示例设备(38400)会按 115200 发，回包全是乱码。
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
        raise BridgeError(
            "scene_missing",
            "要么给 scene（用 serial_list 看有哪些），要么给 com（直接说哪个口）。",
            hint=["run serial_list to see which ports are plugged in",
                  "e.g. serial_send(com=\"COM10\", text=\"AT\")"],
        )
    cli_forward.refuse_if_user_waiting(paths)
    # A4 / 19:45：**场景默认不开放**，用到才开放（workspace 级）。
    # 直连（只给 --com）不经过这里，所以"不知道用什么"的人永远有一条路可走。
    if args.scene:
        from . import scene_gate
        scene_gate.require(paths["runtime_root"], scene.name)
    if cli_forward.maybe_rename_port(paths, args):
        return _ok_send({"renamed": True})
    cfg = dict(scene.cfg)
    # L1：让 registry 记下"这个口是谁在用、为什么用"
    cfg["_scene"] = scene.name
    cfg["_runtime_root"] = paths["runtime_root"]   # 16:15 排除法要用历史反查
    cfg["_paths"] = paths                            # 20:45 C：起会话要用 log/protocol 根
    cfg["_keep_ms"] = cli_forward.keep_ms(paths, getattr(args, "keep_ms", 0))
    cfg["_command"] = args.command          # diag 用：判断是不是 AT 类命令
    cfg["_reason"] = "tool" if str(getattr(args, "actor", "") or "").lower() == "ai" else "cli"
    # 1.38：临时覆盖 com/baud，**不写回config**
    if _where_location or getattr(args, "location", ""):
        cfg["match_location"] = _where_location or str(args.location).strip()
        cfg.pop("_override_com", None)
    if adhoc_com:
        # 23:20 组 1：显式给 com = 用户指名道姓，**不要再拿场景的位置去拦**
        cfg["_explicit_com"] = True
        cfg["com"] = adhoc_com
        cfg["_override_com"] = adhoc_com
    if adhoc_baud:
        cfg["baud"] = adhoc_baud
    state = SharedState(paths["runtime_root"], scene.name)
    # 14:25 ①：**位置memory只从 port-history 取**（唯一来源）
    try:
        from . import port_history
        _hist = port_history.for_scene(paths["runtime_root"], scene.name)
        if _hist and _hist.get("location"):
            cfg["_last_location"] = _hist["location"]
    except Exception:
        pass
    # ⚠️ 必须放在 state 创建之后 —— 放到前面会 NameError，被 except 吞掉（我踩过一次）
    try:
        saved_loc = str(state.read().get("last_location") or "").strip()
        if saved_loc and not str(cfg.get("match_location") or "").strip():
            cfg["_last_location"] = saved_loc
    except Exception:
        pass
    logger = Logger(paths["log_root"], scene.name)

    actor = (args.actor or "human").lower()
    if actor == "ai":
        allowed, current = state.check_ai_allowed()
        if not allowed:
            reason = state.ai_block_reason() or ""
            # 同样留痕：网页没开的时候，用户事后翻「状态轨道」也能看到这次被拒
            try:
                state.append_alert({
                    "rule": "控制权拦截",
                    "blame": "AI 尝试发送「%s」被拒（控制权在 %s）"
                             % (args.command[:40], current.get("state")),
                })
            except Exception:
                pass
            # 用户 11-13 定：**人类接管 = 暂停**（不是 AI 放弃了任务）。
            # 所以文案要说"停在这一步、怎么继续"，不许写成"失败/被占用"。
            raise BridgeError(
                "control_blocked",
                "control is with the human (%s) - AI stopped at this step and will not retry."
                " Flip the control switch (back to AI) and continue from the next step." % current.get("state"),
                hint=[reason,
                      "any command from the human pulls control back to human automatically",
                      "see the current state: serial_status"],
            )
    else:
        # 安全规则 1：人类命令永远优先，AI 托管立即让位。
        # 时长和网页走同一个偏好（否则 CLI 发命令是 10 秒、页面发是 5 秒，用户会懵）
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
            # 1.76：warn 级别只提示、照发（例如改波特率：拦下来反而没法工作）
            _danger_warning = danger_explain(_danger)
        elif not getattr(args, "yes", False):
            raise BridgeError("dangerous_command", danger_explain(_danger),
                              hint=["to send anyway add --yes (confirm: true in the tool)",
                                    "there is usually a safer alternative; see the note above and protocol.md"])

    try:
        cfg["_last_port"] = str(state.read().get("last_port") or "")
    except Exception:
        pass

    # 0a 级：自动波特率（1.48）—— 实现搬进 cli_forward.py 了
    if bool(getattr(args, "auto_baud", False)):
        try:
            _auto_device = resolve_port(cfg)["device"]
        except BridgeError:
            raise
        return cli_forward.auto_baud_send(paths, scene, cfg, args, actor, _auto_device)

    # 0 级：要求"保持会话"（1.38）→ 交给会话进程。控制权检查在上面已经做过，
    #    会话不会绕过它（human/paused 到不了这里）。
    if bool(getattr(args, "hold", False)):
        resolved_com = ""
        try:
            # 注意：这里**不能**再写 `from .ports import resolve_port` ——
            # 函数内 import 会把 resolve_port 变成整个函数的局部名，
            # 于是下面普通分支里的 resolve_port(...) 直接 UnboundLocalError
            # （对面 18:10 抓到的 P0 就是这个）。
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
        # 数据处理流水线（G0）：只挂模式标记，legacy 下输出逐字节不变
        from . import pipeline as pipeline_mod
        return _ok_send(pipeline_mod.decorate_safe(data, paths, scene.name))

    # 一级：管家在跑 → 走它（常驻连接，~几十毫秒）
    via_daemon = cli_forward._forward_to_daemon(paths, scene.name, args.command, actor,
                                    no_wait=bool(getattr(args, "no_wait", False)))
    if via_daemon is not None:
        return _ok_send(cli_forward._require_reply(via_daemon, cfg))

    # 二级：网页在跑时统一走它的 /send，这样用户能在页面上看到 AI 发了什么。
    forwarded = _forward_to_web(paths, scene.name, args.command, actor,
                                com=str(getattr(args, "com", "") or ""),
                                baud=int(getattr(args, "baud", 0) or 0))
    if forwarded is None:
        # 页面记录在、连不上 = 实例已死：顺手收尸，并告诉调用方"可以直接重试"
        # （这台页面发过的命令只在日志里，页面上不会出现，所以要明说）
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
        # 22:20：借道成功要说清是"经页面发的"，以及页面当时是不是监视模式
        forward_note = ("经页面实例发送（页面处于监视模式）"
                        if accepted_only else "经页面实例发送（页面处于轻模式）")
        data = {
            "scene": scene.name,
            "command": args.command,
            "port": forwarded.get("port") or "",
            # 转发路径也要如实说"这次用的是哪个口、怎么定的"：
            # 带 --com 时是 override，否则沿用实例给的（auto/override）。
            # 对面 19:30 的判据就是看这个字段（给了 --com 必须能看到 override）。
            "port_source": forwarded.get("port_source") or "web",
            "note": forwarded.get("note") or "已交给网页发送",
            "response": forwarded.get("rx_text") or "",
            "response_hex": forwarded.get("rx_hex") or "",
            "bytes": int(forwarded.get("bytes") or 0),
            "elapsed_ms": int(forwarded.get("elapsed_ms") or 0),
            "empty": not bool(forwarded.get("rx_text")),
            # 明确标记"这条是网页实例发的"（port_source 可能是 override，不能拿它判断）
            "forwarded": True,
            # 1.77：新增字段必须过一次转发路径（warn 级危险提示）
            **({"warning": (forwarded.get("warning") or _danger_warning)}
               if (forwarded.get("warning") or _danger_warning) else {}),
        }
        if accepted_only:
            data["note"] = "已交给网页发送（监视模式，回显在网页上）"
        # 21:10：页面已压过一次（rx_text 是摘要）——采纳它的 view，不再 decorate
        from . import forward_view
        if forward_view.adopt_forwarded(data, forwarded)[1]:
            return _ok(cli_forward._require_reply(data, cfg))
        # 1.72 补漏：转发路径也要记住成功的口（否则页面开着时成功永远不记 last_port）
        try:
            if data.get("port"):
                state.remember_port(data["port"])
        except Exception:
            pass
        return _ok_send(cli_forward._require_reply(data, cfg))

    resolved = cli_forward.resolve_or_ask(paths, scene.name, cfg)
    from . import listener as _listener   # P1：发命令前让监听让口
    _paused = _listener.request_pause(paths["runtime_root"])

    # 没有管家、又要求"发完就走"：写完立刻关，回显之后用 read 取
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
        try:
            from . import web_service
            _info, _cleaned = web_service.live_instance(paths, scene.name)
            stale_page = bool(_cleaned)
        except Exception:
            stale_page = False
        # 14:25 ③：所有重试策略收进一个 3 秒总预算里
        result = cli_forward.send_with_budget(
            cfg, resolved["device"], args.command,
            budget_s=float(getattr(args, "send_budget", 0) or 0) or None,
            retry_once=bool(getattr(args, "retry_once", False)),
            dangerous=(_danger is not None), retry_busy=stale_page)
        if getattr(args, "retry_once", False) is False and isinstance(result, dict):
            result.pop("retry_note", None)
        # 1.71：记住这个场景成功的口，下次歧义时优先它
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
                # 14:25 ①：位置memory只写 port-history（唯一来源），state 里不再存
                try:
                    from . import port_history
                    port_history.remember(paths["runtime_root"], resolved["device"],
                                          scene=scene.name, location=loc,
                                          vid_pid=str(resolved.get("vid_pid") or ""))
                except Exception:
                    pass
        except Exception:
            pass
    except BridgeError as exc:
        # 16:45 B1：歧义时**问人一次**（不做关键词表），然后停下等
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
            except Exception:
                pass
        # 1.55：**失败也要留一行**，否则"AI 发了但没回应"在页面上完全看不出来
        push_mod.push_frame(paths, scene.name, args.command, "",
                            push_mod.push_source(actor),
                            error_kind=exc.kind, error_message=exc.message)
        # 1.63：设备不回话时，如果本机还有**同型号**的另一个口，直接点出来 ——
        # "场景落到 A 口、设备其实插在 B 口"是最常见的坑，只提示接线会让人白拆。
        if exc.kind == "port_busy":
            diag.explain_port_busy(exc, paths, HERE)
        if exc.kind == "no_response":
            # 1.104：设备没回话时先看它是不是搬到别的 USB 口了（只读探活），
            # 再由 diag 补"本机还有哪些同型号口"
            if not cfg.get("_explicit_com"):
                diag.diagnose_moved_device(cfg, resolved["device"])
            diag.explain_no_response(exc, resolved, cfg, scene.name)
        raise
    # 1.55：页面开着时，页面之外的直发也要进帧流（空回显也算一条 TX）
    push_mod.push_frame(paths, scene.name, args.command,
                        result.get("rx_text") or "",
                        push_mod.push_source(actor), resolved.get("device", ""))
    logger.append("TX", args.command, resolved.get("device", ""))
    if result["rx_text"]:
        logger.append("RX", result["rx_text"])
    state.update(port=resolved["device"], baud=int(cfg.get("baud") or 0), scene=scene.name)

    garbage_hint = diag.explain_garbage(result.get("rx_text") or "", resolved, cfg, scene.name)

    wait_s = float(result.get("release_wait_s") or 0.0) if isinstance(result, dict) else 0.0

    data = {
        "scene": scene.name,
        "command": args.command,
        **({"warning": _danger_warning} if _danger_warning else {}),
        "port": resolved["device"],
        "port_source": resolved["source"],
        "note": resolved["note"],
        "response": result["rx_text"],
        "response_hex": result["rx_hex"],
        "bytes": result["bytes"],
        **({"retry_note": result["retry_note"]} if result.get("retry_note") else {}),
        **({"release_wait_s": wait_s} if wait_s
           else {}),
        **({"note": "等了 %.1f 秒（页面刚关闭，串口句柄在释放）" % wait_s} if wait_s else {}),
        **({"hints": garbage_hint} if garbage_hint else {}),
        "elapsed_ms": result["elapsed_ms"],
        "empty": result["empty"],
        **({"reused_session": True} if result.get("reused_session") else {}),
        **({"new_session": True} if result.get("new_session") else {}),
    }
    return _ok_send(cli_forward._require_reply(data, cfg))

def cmd_daemon(paths, args):
    _guard_stop(paths, args, "stop the daemon")   # 值守期间不许收尾
    """管家：常驻持有连接的独立进程（start / stop / status）。

    start 是幂等的：已经在跑就返回现有 pid，不会起第二个。
    """
    from . import daemon as daemon_mod
    scene = _scene(paths, args.scene)
    port = int(args.port or daemon_mod.DEFAULT_PORT)
    idle = int(args.idle or daemon_mod.DEFAULT_IDLE_S)
    action = args.action

    if action == "start":
        status = daemon_mod.ensure_started(paths, scene.name, port=port, idle_s=idle)
        current = status.get("status") if isinstance(status, dict) else None
        return _ok({
            "running": True,
            "pid": (current or {}).get("pid") or status.get("pid"),
            "url": status.get("url"),
            "port": (current or status).get("port") or "",
            "control": (current or status).get("control") or "",
            "note": "管家已启动，占用 %s，期间串口助手打不开；空闲 %d 秒自动释放"
                    % ((current or status).get("port") or "串口",
                       (current or status).get("idle_timeout_s") or idle),
            "transport": (current or status).get("transport"),
        })

    if action == "stop":
        return _ok(daemon_mod.stop(paths, scene.name))

    status = daemon_mod.running(paths, scene.name)
    if not status:
        return _ok({"running": False, "scene": scene.name})
    return _ok(status)

def build_parser():
    parser = argparse.ArgumentParser(description="DSH Whalesong（鲸歌）v2")
    sub = parser.add_subparsers(dest="action_name")

    # 只读类五个（cli_query）与网页那组（cli_web）各管自己的参数定义，
    # 这里只负责把它们挂上去 —— 加子命令只改一个文件。
    cli_query.add_parsers(sub)

    loop = sub.add_parser("loopback")
    loop.add_argument("--from", dest="from_com", required=True, help="写入的口，例如 COM10")
    loop.add_argument("--to", dest="to_com", required=True, help="读取的口，例如 COM7")
    loop.add_argument("--data", required=True, help="要写出去的文本")
    loop.add_argument("--expect", default="", help="期望从 --to 读到什么（可选，用于判定）")
    loop.add_argument("--baud", type=int, default=115200)
    loop.add_argument("--timeout-ms", type=int, default=1500)
    loop.add_argument("--newline", default="\\r\\n", help="写入时追加的换行（默认 CRLF）")
    loop.add_argument("--scene", default="", help="只用于日志目录与页面归属（可选）")

    close = sub.add_parser("close")
    close.add_argument("--by", default="", help="值守期间：human = 人自己点/自己敲，放行")
    close.add_argument("--com", default="", help="要释放哪个口的会话；省略=全部")

    probe_cmd = sub.add_parser("probe-novel", help="陌生设备探测（默认只静听）")
    probe_cmd.add_argument("--com", required=True)
    probe_cmd.add_argument("--seconds", type=float, default=3.0)
    probe_cmd.add_argument("--i-know-the-risk", dest="i_know_the_risk",
                           action="store_true",
                           help="允许发只读探针（AT/V/ABCD/AA55）；不发config类命令")
    probe_cmd.set_defaults(func=cli_misc.cmd_probe_novel)

    update = sub.add_parser("scene-update", help="改场景：命令表增删改 / 追加说明")
    update.add_argument("--scene", required=True)
    update.add_argument("--command-set", dest="command_set", default="")
    update.add_argument("--command-upsert", dest="command_upsert", default="")
    update.add_argument("--command-delete", dest="command_delete", default="")
    update.add_argument("--protocol-append", dest="protocol_append", default="")
    update.add_argument("--note", default="")
    update.set_defaults(func=cli_misc.cmd_scene_update)

    delete = sub.add_parser("scene-delete", help="删场景（示例要 --force；user 进 .trash）")
    delete.add_argument("--scene", required=True)
    delete.add_argument("--force", action="store_true")
    delete.set_defaults(func=cli_misc.cmd_scene_delete)

    pname = sub.add_parser("port-name", help="给 USB 位置起名（别名），或列出已有别名")
    pname.add_argument("--location", default="")
    pname.add_argument("--name", default="")
    pname.set_defaults(func=cli_misc.cmd_port_name)

    create = sub.add_parser("scene-create", help="新建一个场景（AI/用户都能用）")
    create.add_argument("--scene", required=True)
    create.add_argument("--baud", type=int, required=True)
    create.add_argument("--com", default=""); create.add_argument("--match", default="")
    create.add_argument("--match-location", dest="match_location", default="")
    create.add_argument("--protocol", default="")
    create.add_argument("--prompt", default="", help="场景提示词（写 prompt.md 五段式）")
    create.add_argument("--extra-polls", dest="extra_polls", default="",
                        help="主动补采配置（JSON 数组）")
    create.add_argument("--newline", default="\r\n"); create.add_argument("--actor", default="human")
    create.add_argument("--overwrite", action="store_true"); create.add_argument("--force-sample", dest="force_sample", action="store_true")
    create.set_defaults(func=cli_misc.cmd_scene_create)

    gate = sub.add_parser("scene-enable", help="开放/关闭一个场景（默认不开放）")
    gate.add_argument("--scene", required=True)
    gate.add_argument("--off", action="store_true")
    gate.set_defaults(func=cmd_scene_enable)

    say = sub.add_parser("say", help="AI 对人说一句（绝不走串口）")
    say.add_argument("--scene", required=True)
    say.add_argument("--text", required=True)
    say.add_argument("--need", default="info",
                     choices=["info", "action"],
                     help='action = 需要人动手（页面会响、高亮、等「已完成」）')
    say.set_defaults(func=cli_misc.cmd_say)

    notes_cmd = sub.add_parser("notes", help="读人说的话（1.100）")
    notes_cmd.add_argument("--scene", required=True)
    notes_cmd.add_argument("--since", type=int, default=0)
    notes_cmd.add_argument("--target", default="")
    notes_cmd.add_argument("--source", default="", help="留言来源（cli/tool/script）")
    notes_cmd.add_argument("--all", action="store_true",
                           help="读全部历史（默认只回未读；每条正文截到 200 字）")
    notes_cmd.set_defaults(func=cli_notes.cmd_notes)

    send = sub.add_parser("send")
    send.add_argument("--scene", default="",
                      help="场景名；**可省** —— 只给 --com 也能发（1.35）")
    send.add_argument("--com", default="", help="临时指定串口，不写回config（1.38）")
    send.add_argument("--baud", type=int, default=0, help="临时指定波特率，不写回config（1.38）")
    send.add_argument("--command", required=True)
    send.add_argument("--as", dest="actor", default="human", choices=["human", "ai"])
    send.add_argument("--auto", action="store_true", help="按自动命令处理，强制白名单检查")
    send.add_argument("--location", default="",
                      help="按 USB 位置定位（如 1-9，插拔不变）")
    send.add_argument("--where", default="",
                      help="按**别名**定位（如 示例设备线）；口号请用 --com")
    send.add_argument("--name", default="",
                      help="配合 --location：给这个位置起名（别名）")
    send.add_argument("--send-budget", dest="send_budget", type=float, default=0.0,
                      help="单次发送总预算（秒，默认 3.0；超时立刻报 deadline_exceeded）")
    send.add_argument("--retry-once", dest="retry_once", action="store_true",
                      help="回包为空/污染时重发一次（默认关；危险命令永不重发）")
    send.add_argument("--auto-baud", action="store_true",
                      help="依次试 BAUD_CHOICES，用第一条有回显的档位发这条命令")
    send.add_argument("--yes", action="store_true", help="确认发送场景里标记为 dangerous_commands 的命令")
    send.add_argument("--keep-ms", dest="keep_ms", type=int, default=0,
                      help="发完保持会话多少毫秒（默认取偏好 session_keep_ms=3000）")
    send.add_argument("--hold", action="store_true",
                      help="保持串口打开，供后续调用复用（会话）；空闲 60 秒自动释放")
    send.add_argument("--idle", type=float, default=60.0, help="会话空闲多少秒释放（默认 60）")
    send.add_argument("--no-wait", action="store_true", help="发完立刻返回，不等回显（批量下命令用）")

    wait = sub.add_parser("wait"); wait.add_argument("--scene", default="")
    wait.add_argument("--timeout-ms", type=int, default=30000)
    guard = sub.add_parser("guard")
    guard.add_argument("--action", default="status", choices=["start", "stop", "status", "defer", "deferred", "clear-deferred", "tick"])
    guard.add_argument("--minutes", type=int, default=0)
    guard.add_argument("--scene", default="", help="留空 = 唯一的场景")
    guard.add_argument("--by", default="ai")
    guard.add_argument("--note", default="", help="defer：值守结束后要办的活")
    cli_misc.add_pipeline_parser(sub); cli_misc.add_raw_parser(sub); cli_misc.add_capture_parser(sub); cli_misc.add_trend_parser(sub); cli_shadow.add_shadow_parser(sub); cli_infer.add_infer_parser(sub); cli_profile.add_profile_parser(sub); cli_identify.add_identify_parser(sub); cli_ask.add_ask_parser(sub) ; cli_clock.add_clock_parser(sub); cli_kb.add_kb_parser(sub); cli_prune.add_prune_parser(sub); cli_listen.add_listen_parser(sub); cli_silence.add_silence_parser(sub); cli_directory.add_directory_parser(sub); cli_segments.add_segments_parser(sub); cli_events.add_events_parser(sub); cli_tap.add_tap_parser(sub); cli_poll.add_poll_parser(sub); cli_ladder.add_ladder_parser(sub); cli_index.add_index_parser(sub); cli_stream.add_stream_parsers(sub); cli_help.add_help_parser(sub); cli_calc.add_calc_parser(sub)
    watch = sub.add_parser("watch")
    watch.add_argument("--scene", required=True)
    watch.add_argument("--action", default="status", choices=["start", "stop", "status"])
    watch.add_argument("--set", action="append", metavar="KEY=VALUE")

    daemon = sub.add_parser("daemon")
    daemon.add_argument("--scene", required=True)
    daemon.add_argument("--action", default="status", choices=["start", "stop", "status"])
    daemon.add_argument("--port", type=int, default=0)
    daemon.add_argument("--idle", type=int, default=0, help="空闲多少秒自动退出")

    cli_web.add_parsers(sub)

    return parser

def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.action_name:
        parser.print_help()
        return 1
    paths = _paths()
    # L1 步骤 2：启动时把"场景 → 口"按**当前解析结果**刷一遍（旧映射会被清掉）。
    # 只读解析，不改任何config；失败也不影响命令本身。
    try:
        from . import port_state
        port_state.ensure_fresh(paths["runtime_root"], paths)
    except Exception:
        pass
    handler = {
        "scan": cli_query.cmd_scan,
        "info": cli_query.cmd_info,
        "send": cmd_send,
        "loopback": cli_misc.cmd_loopback,
        "close": cli_misc.cmd_close,
        "read": cli_query.cmd_read,
        "status": cli_query.cmd_status,
        "control": cli_query.cmd_control,
        "wait": cli_misc.cmd_wait,
        "guard": cli_misc.cmd_guard,
        "pipeline": cli_misc.cmd_pipeline, "raw": cli_raw.cmd_raw, "capture": cli_misc.cmd_capture, "trend": cli_misc.cmd_trend, "shadow": cli_shadow.cmd_shadow, "infer": cli_infer.cmd_infer, "profile": cli_profile.cmd_profile, "identify": cli_identify.cmd_identify, "ask": cli_ask.cmd_ask,
        "watch": cli_misc.cmd_watch,
        "web": cli_web.cmd_web,
        "daemon": cmd_daemon,
        "webctl": cli_web.cmd_webctl,
        "prefs": cli_web.cmd_prefs,
        # 1.100 人机传话（绝不走串口）
        "say": cli_misc.cmd_say,
        "scene-enable": cmd_scene_enable,
        "port-name": cli_misc.cmd_port_name,
        "scene-create": cli_misc.cmd_scene_create,
        "scene-update": cli_misc.cmd_scene_update,
        "scene-delete": cli_misc.cmd_scene_delete,
        "probe-novel": cli_misc.cmd_probe_novel,
        "notes": cli_notes.cmd_notes, "clock": cli_clock.cmd_clock, "kb": cli_kb.cmd_kb,
        "prune": cli_prune.cmd_prune, "listen": cli_listen.cmd_listen, "silence": cli_silence.cmd_silence, "directory": cli_directory.cmd_directory, "segments": cli_segments.cmd_segments, "events": cli_events.cmd_events, "tap": cli_tap.cmd_tap, "poll": cli_poll.cmd_poll, "ladder": cli_ladder.cmd_ladder, "index": cli_index.cmd_index, "live": cli_stream._cmd_live, "seq": cli_stream._cmd_seq, "window": cli_stream._cmd_window, "help": cli_help.cmd_help, "calc": cli_calc.cmd_calc, "diff": cli_stream._cmd_diff, "tap": cli_tap.cmd_tap,
    }[args.action_name]
    try:
        return handler(paths, args)
    except BridgeError as exc:
        return _fail(exc)
    except KeyboardInterrupt:
        return _fail(BridgeError("internal", "interrupted"))
    except Exception as exc:  # 兜底：绝不把堆栈漏给插件层
        return _fail(BridgeError(
            "internal",
            "鲸歌内部错误。",
            hint=["report this message together with the detail below"],
            detail="%s: %s" % (type(exc).__name__, exc),
        ))

if __name__ == "__main__":
    import sys
    sys.exit(main())
