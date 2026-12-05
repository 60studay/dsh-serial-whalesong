# -*- coding: utf-8 -*-
"""只读类子命令：scan / info / read / status / control。

为什么单独一个文件（1.19 拆 cli.py）
------------------------------------
这五个子命令的共同点是"问一句、答一句"：不占串口、不落状态（control 除外，它只改状态机），
和 `send` 那条要开串口的三级降级链完全无关。拆出去之后 `cli.py` 只留发送与入口。

改这里要注意：`scan` / `info` 的返回字段被 index.js 的工具 schema 依赖
（`serial_list` / `serial_info`），**加字段可以，改名要同时改 schema 和自检**。
"""

import io
import os

from .cli_base import _ok, _scene
from .config import list_scenes
from .swallow import swallow
from .errors import BridgeError
from .log import Logger
from .ports import resolve_port, scan_ports
from .state import SharedState
from .transport import describe_transport


def _scene_enabled(paths, name):
    """场景是否已开放（A4）：未开放的场景在 serial_list 里标成「未启用」。"""
    try:
        from . import scene_gate
        return scene_gate.is_enabled(paths["runtime_root"], name)
    except Exception:
        return False


def _direct_example_port(ports):
    """举例用哪个口：**优先 USB 口**（有 vid_pid 的），才是"插上就能用"的那种。

    以前取 ports[0]，这台机器上是 COM3（蓝牙虚拟串口），举例反而把人带偏。
    """
    for item in ports or []:
        if str(item.get("vid_pid") or "").strip():
            return str(item.get("device") or "")
    return str((ports[0].get("device") if ports else "") or "")


def cmd_scan(paths, args):
    ports = scan_ports()
    scenes = list_scenes(paths["common_config"], paths["protocol_root"])
    # 给每个场景预解析一次，让 AI 一眼看到"这个场景现在会落到哪个口"
    for scene in scenes:
        try:
            merged = _scene(paths, scene["name"]).cfg
            resolved = resolve_port(merged)
            scene["resolved"] = {
                "device": resolved["device"],
                "source": resolved["source"],
                "note": resolved["note"],
            }
        except BridgeError as exc:
            scene["resolved"] = None
            scene["resolve_error"] = exc.to_dict()
    # 1.64：给每个场景补上**真正匹配到的**候选口。
    # 以前前端拿"所有端口"当候选，于是 match_vid_pid=1A86:7523 的场景
    # 会列出 COM3..COM10 八个（含 6 个蓝牙虚拟口），"匹配到 2 个"和候选对不上。
    try:
        from .ports import match_candidates
        for scene in scenes:
            scene["candidates"] = match_candidates(scene)
    except Exception:
        for scene in scenes:
            scene.setdefault("candidates", [])
    except Exception:
        for scene in scenes:
            scene.setdefault("candidates", [])
    # 20:40：场景顺序 = 页面里拖出来的顺序（已启用在前，按 order；其余按名字）
    try:
        from . import scene_gate
        scenes = scene_gate.sort_scenes(paths["runtime_root"], scenes or [])
    except Exception as exc:  swallow("cli_query.py:78", exc)

    # 16:25：每个口带别名（没有就空）——页面/工具都能显示"示例设备线 · COM7(1-9)"
    try:
        from . import port_names
        for _item in ports:
            _loc = str(_item.get("location") or "")
            _item["alias"] = port_names.name_of(paths["runtime_root"], _loc) if _loc else ""
    except Exception as exc:  swallow("cli_query.py:87", exc)

    # A4：场景默认不开放 —— 这里标出「已开放 / 未启用」
    for _item in (scenes or []):
        if isinstance(_item, dict):
            _item["enabled"] = _scene_enabled(paths, _item.get("name") or "")
    return _ok({
        # A4：先告诉调用方"端口就能直接发，不需要场景"——场景只是可选的知识包
        "direct_hint": "任一端口都能直接发：serial_send(com=\"%s\", baud=115200, command=\"AT\")，不需要场景"
        % (_direct_example_port(ports) or "COM3"),
        "ports": ports, "scenes": scenes, "log_root": paths["log_root"]})


def _scene_commands(scene):
    try:
        from . import commands_table
        path = os.path.join(scene.dir, "protocol.md")
        with io.open(path, encoding="utf-8") as handle:
            return commands_table.commands_of(handle.read())
    except Exception:
        return []


def cmd_info(paths, args):
    scene = _scene(paths, args.scene)
    # 看这个场景的档案 = 要用它 → 自动开放（A4 的隐式开放路径）
    try:
        from . import scene_gate
        scene_gate.enable(paths["runtime_root"], scene.name, on=True)
    except Exception as exc:  swallow("cli_query.py:117", exc)
    cfg = scene.cfg
    resolved = None
    resolve_error = None
    try:
        resolved = resolve_port(cfg)
    except BridgeError as exc:
        resolve_error = exc.to_dict()
    watch = scene.watch_cfg()
    # 21:xx info 读回 prompt 原文 + extra_polls（对面派工 B②）
    import os as _os
    _extra = {}
    try:
        _scene_dir = _os.path.dirname(str(scene.protocol_path or ""))
        _prompt = _os.path.join(_scene_dir, "prompt.md")
        if _os.path.isfile(_prompt):
            with io.open(_prompt, encoding="utf-8") as _handle:
                _extra["prompt_text"] = _handle.read()[:4000]
        _extra["extra_polls"] = (scene.cfg.get("extra_polls") or [])
    except Exception as exc:  swallow("cli_query.py:137", exc)
    return _ok({
        **_extra,
        "scene": scene.name,
        "com": str(cfg.get("com") or ""),
        "match": str(cfg.get("match") or ""),
        "match_vid_pid": str(cfg.get("match_vid_pid") or ""),
        "baud": int(cfg.get("baud") or 0),
        "transport": describe_transport(cfg,
                                        (resolved or {}).get("device")),
        "newline": cfg.get("newline") if cfg.get("newline") is not None else "\\r\\n",
        "protocol": scene.protocol_text(),
        # 23:50：结构化命令表（唯一权威），AI 直接读这个
        "commands": _scene_commands(scene),
        "protocol_path": scene.protocol_path,
        "resolved": resolved,
        "resolve_error": resolve_error,
        "watch": {
            "send_enabled": bool(watch.get("send_enabled")),
            "check_enabled": bool(watch.get("check_enabled")),
            "check_source": str(watch.get("check_source") or "watch_only"),
            "command": watch.get("command") or "",
            "interval_ms": int(watch.get("interval_ms") or 0),
            "rules": watch.get("rules") or [],
            "allowed_auto_commands": watch.get("allowed_auto_commands") or [],
        },
    })


def _budget_gate(paths, args, text, channel=""):
    """B：把读到的正文压进上下文预算（<=800 字符；超了只给路径+行号）。"""
    try:
        from . import budget
        allowed = budget.allow(text, paths.get("runtime_root") or "",
                               session=str(getattr(args, "session", "") or ("pid-%d" % os.getpid())),
                               file_path="logs/%s/log.txt" % (channel or "?"),
                               line_range="全部")
        return allowed.get("text", text), allowed.get("blocked"), allowed.get("note", "")
    except Exception:
        return text, False, ""


def cmd_read(paths, args):
    scene = _scene(paths, args.scene)
    logger = Logger(paths["log_root"], scene.name)
    text = logger.tail(args.lines)
    return _ok({
        "scene": scene.name,
        "text": text,
        "log_path": logger.path,
        "empty": text.strip() == "",
    })


def _guard_suggest(paths):
    """该不该开值守：看"最近有人说话 + 这轮连发过命令"（给 AI 的判断依据，不是给它记规则）。

    语境定义（用户 23:2x）：**任务需要人在现实世界里配合**（上电/拔插线/按住 BOOT/看轮子），
    而 AI 看不见也控制不了 —— 这时候才该开值守，保住端口、别收工。
    """
    out = {"likely_needed": False, "why": "", "how": "serial_guard(action=start, minutes=1)"}
    try:
        from . import guard, notes
        if guard.active(paths["runtime_root"]):
            out["why"] = "值守已经在开了"
            out["likely_needed"] = False
            return out
        rows = notes.listing(paths["runtime_root"], "", since=0)
        now = __import__("time").time()
        recent = [r for r in rows if str(r.get("actor")) == "human"
                  and (now - float(r.get("ts") or 0)) < 300]
        if recent:
            out["likely_needed"] = True
            out["why"] = ("最近 5 分钟他在跟你说话；如果下一步要他上电/拔插线/看轮子这类现实动作，"
                          "先开值守，别做完收工他还等着")
    except Exception as exc:  swallow("cli_query.py:213", exc)
    return out


def _guard_view(paths):
    """值守状态（/status.guard）。直接委托 guard.view()，
    这样页面能拿到 seconds_left 自己每秒减（2026-11-15 用户要求）。"""
    try:
        from . import guard
        return guard.view(paths["runtime_root"])
    except Exception:
        return {"active": False, "minutes_left": 0, "seconds_left": 0, "started_by": ""}

def _notes_last_read_at(paths):
    try:
        from . import notes
        return float(notes.last_read_at(paths["runtime_root"]) or 0)
    except Exception:
        return 0.0


def _unread_from_human(paths, scene_name):
    """人类在页面上"发给 AI"的话里，我还没读过的那几条（最多 5 条）。

    为什么放进 status：页面的留言只是写进 notes 文件，**没有任何东西来通知 AI**。
    用户实测过一次"我暂停了 AI 并说明了情况"，而我完全不知道 —— 这就是那个洞。
    现在只要 AI 调一次 status / serial_status，就能看到 `human_said` 里有话。
    """
    out = {"count": 0, "items": []}
    try:
        from . import notes
    except Exception:
        return out
    try:
        mark = float(notes.last_read_at(paths["runtime_root"]) or 0)
        rows = notes.listing(paths["runtime_root"], scene_name, since=0)
        for row in rows:
            if str(row.get("actor")) != "human" or str(row.get("target")) != "ai":
                continue
            if float(row.get("ts") or 0) <= mark:
                continue
            out["items"].append({"seq": row.get("seq"), "text": row.get("text") or "",
                                 "need": row.get("need") or ""})
        out["count"] = len(out["items"])
        out["items"] = out["items"][-5:]
    except Exception as exc:  swallow("cli_query.py:259", exc)
    return out


def _web_watching(paths, scene_name):
    """网页在不在看：有实例文件、pid 活着、端口在听。陈旧实例会被清理并如实报 False。"""
    try:
        from . import web_service
        info, cleaned = web_service.live_instance(paths, scene_name)
        if info is None:
            return {"alive": False, "url": "", "pid": 0,
                    "cleaned": bool(cleaned),
                    "note": "页面实例已经退出（记录已清理）" if cleaned else ""}
        return {"alive": True, "url": str(info.get("url") or ""),
                "pid": int(info.get("pid") or 0), "cleaned": False, "note": ""}
    except Exception as exc:
        return {"alive": False, "url": "", "pid": 0, "cleaned": False,
                "note": "检查失败：%s" % exc}


def cmd_status(paths, args):
    scene = _scene(paths, args.scene)
    state = SharedState(paths["runtime_root"], scene.name)
    # 1.50：先结算"人接管到期"，再读状态 —— 否则返回的是结算前那份，
    # 用户会看到"倒计时已经到 0，status 还说 human"（对面 21:25 抓到）。
    try:
        state.expire_human_command()
    except Exception as exc:  swallow("cli_query.py:287", exc)
    current = state.read()
    # ai_may_send 必须是**真实门禁结果**，不能只看 state 字符串：
    # 没人开网页时门禁是宽松的，此时 state 仍是 human 但 AI 其实可以发。
    allowed, _ = state.check_ai_allowed()
    # 1.105：status 和 send 必须给**同一个口号**。以前 status 只有 state.port（文件里记的），
    # 而 send 是现算的 —— 换口后两边打架，控制权都写错文件。
    resolved_port = ""
    resolved_source = ""
    port_note = ""
    try:
        from .ports import resolve_port as _resolve_view
        cfg_view = dict(scene.cfg)
        saved_view = state.read()
        loc_view = str(saved_view.get("last_location") or "").strip()
        if loc_view and not str(cfg_view.get("match_location") or "").strip():
            cfg_view["_last_location"] = loc_view
        stale_override = str(saved_view.get("override_com") or "").strip()
        if stale_override:
            try:
                with_override = dict(cfg_view)
                with_override["_override_com"] = stale_override
                got = _resolve_view(with_override)
            except Exception:
                got = None
            if got and got.get("source") == "override":
                resolved_port = str(got.get("device") or "")
                resolved_source = "override"
            else:
                # 旧 override 已经不可用（换口/拔了）→ **作废并说明**，不要静默沿用
                port_note = "之前的 %s 已不可用，改回按位置解析" % stale_override
                try:
                    state.update(override_com="")
                except Exception as exc:  swallow("cli_query.py:321", exc)
        if not resolved_port:
            got = _resolve_view(cfg_view)
            resolved_port = str(got.get("device") or "")
            resolved_source = str(got.get("source") or "")
    except Exception as exc:
        port_note = port_note or ("解析失败：%s" % exc)

    try:
        resolved = resolve_port(scene.cfg)
        transport_info = describe_transport(scene.cfg, resolved["device"])
    except BridgeError:
        transport_info = describe_transport(scene.cfg)
    return _ok({
        "scene": scene.name,
        "port": resolved_port,
        "port_source": resolved_source,
        **({"port_note": port_note} if port_note else {}),
        "state": current,
        # P2：设置页要读顶层 control（和网页 /status 同口径）
        "control": current.get("state") or "",
        # 1.54：这次调用用的是哪个解释器（排查黑窗/环境问题要用）
        "python_path": os.environ.get("SERIAL_BRIDGE_PYTHON", ""),
        # 1.68：这个口现在被谁占着（别的程序占着时，AI 也能一眼看出来）
        "port_owner": _probe_owner(scene),
        "ai_may_send": bool(allowed),
        "watched": state.presence_alive(),
        # 22:20：网页实例是不是**真的活着**（pid 存活 + 端口在听）；陈旧记录会被顺手收尸
        "web_watching": _web_watching(paths, scene.name),
        # 11:50 第 8 件：AI 上次读留言的时间（工作区级，不按场景分）
        "notes_last_read_at": _notes_last_read_at(paths),
        # 19:0x 用户实测撞到的洞：他在页面上"暂停 AI 并说明情况"，我这边**一点都不知道**
        #（页面上发的话只写进 notes，AI 不会被通知）。所以把"我还没读过的人类留言"
        # 直接塞进 status —— 任何 AI 只要调一次 status 就能看见，不用靠人再催一遍。
        "human_said": _unread_from_human(paths, scene.name),
        "transport": transport_info,
        # 值守状态（对面 23:20：/status.guard）
        "guard": _guard_view(paths),
        "guard_suggest": _guard_suggest(paths),
        "alerts": state.read_alerts(args.alerts),
        "alerts_path": state.alerts_path,
    })


def cmd_control(paths, args):
    """改控制权。按文档的按钮表校验"当前状态能不能点这个按钮"。

    action: ai(交给AI) / pause(暂停AI) / resume(继续AI) / human(人类接管)

    注意：不能只看目标状态。resume 的目标也是 ai，而 ai→resume 在按钮表里是
    禁用的（那是"继续"已经停掉的托管，不是重复授予）。所以这里按"动作 + 源状态"校验。
    """
    scene = _scene(paths, args.scene)
    state = SharedState(paths["runtime_root"], scene.name)
    from .state import STATE_AI, STATE_HUMAN, STATE_PAUSED

    # 1.105：控制权要写到**解析出来的那个口**上。
    # 以前写的是"场景文件里记着的 port"，换口以后那个 port 早就不是这块板子了
    # —— 于是切 human 落到 COM10、切回 ai 落到 COM11，两份文件从此各说各话。
    resolved_device_for_control = ""
    try:
        from .ports import resolve_port
        cfg_for_control = dict(scene.cfg)
        saved = state.read()
        loc = str(saved.get("last_location") or "").strip()
        if loc and not str(cfg_for_control.get("match_location") or "").strip():
            cfg_for_control["_last_location"] = loc
        resolved_device_for_control = str(resolve_port(cfg_for_control).get("device") or "")
    except Exception:
        resolved_device_for_control = ""

    mapping = {
        "ai": (STATE_AI, "交给AI", {STATE_HUMAN, STATE_PAUSED}),
        "pause": (STATE_PAUSED, "暂停AI", {STATE_AI}),
        "resume": (STATE_AI, "继续AI", {STATE_PAUSED}),
        "human": (STATE_HUMAN, "人类接管", {STATE_AI, STATE_PAUSED}),
    }
    if args.action not in mapping:
        raise BridgeError("config", "unknown control action: %r" % args.action)
    target, label, sources = mapping[args.action]

    # AI 不能在人看着网页时自己把控制权抢回去（见 state.assert_self_grant_allowed）
    requester = (getattr(args, "by", None) or "cli")
    # "自授权"= 调用方是 AI 且当前没人在看网页（有人看时上面那行会直接拒绝）。
    # 这一步要留痕：调用方自己也该看到"这次是你自己拿的"，否则等于偷偷越权。
    self_granted = bool(
        target == STATE_AI
        and str(requester).lower() == "ai"
        and not state.presence_alive()
    )
    if target == STATE_AI:
        state.assert_self_grant_allowed(requester)

    notes = []
    if self_granted:
        notes.append(
            "⚠ 你现在是以 AI 身份自授权：当前无人在看网页，控制权由 AI 自己取得，"
            "已记入状态文件 changed_by=ai（可审计）。"
        )

    current_state = state.read().get("state")
    # 1.44-b：倒计时中点[人类接管]要能升级成永久（别被"幂等"挡住）
    if args.action == "human":
        current = state.force_state(
            STATE_HUMAN, "human-explicit",
            "人类点击了[人类接管]（不自动恢复）", permanent=True)
        # ② info 读回 prompt 原文 + extra_polls（对面 18:10 B②）
    extra = {}
    try:
        import os as _os
        scene_dir = ""
        try:
            from . import profile as _profile
            scene_dir = _profile.scene_dir(paths, str(getattr(args, "scene", "") or ""))
        except Exception:
            scene_dir = ""
        if scene_dir:
            prompt_path = _os.path.join(scene_dir, "prompt.md")
            if _os.path.isfile(prompt_path):
                with io.open(prompt_path, encoding="utf-8") as handle:
                    extra["prompt_text"] = handle.read()[:4000]
            cfg_path = _os.path.join(scene_dir, "config.json")
            if _os.path.isfile(cfg_path):
                import json as _json
                with io.open(cfg_path, encoding="utf-8-sig") as handle:
                    extra["extra_polls"] = (_json.load(handle) or {}).get("extra_polls") or []
    except Exception as exc:  swallow("cli_query.py:446", exc)
    return _ok({**extra, "scene": scene.name, "state": current,
                    "self_granted": False,
                    "note": "已切换为「人类接管」：不会自动恢复"})
    # 幂等：已经在目标状态就直接成功（重按同一个按钮不该报错）
    if current_state == target:
        return _ok({"scene": scene.name, "state": state.read(),
                    "self_granted": self_granted,
                    "note": " ".join(["已经是%s，无需切换" % label] + notes)})
    if current_state not in sources:
        raise BridgeError(
            "control_blocked",
            "当前是 %s，不能执行[%s]。" % (current_state, label),
            hint=["human can only grant [to AI]; ai can only [pause] / [take over];"
                  "paused can [to AI] / [resume] / [take over]"],
        )

    try:
        # 1.44：两条人接管的路要**分开记** ——
        #   human（点按钮）  → human-explicit，control_until=None（永久）
        #   ai（交还）       → 清掉计时
        #   renew（还在打字）→ 把倒计时续回完整时长
        if args.action == "human":
            current = state.force_state(
                STATE_HUMAN, "human-explicit",
                "人类点击了接管（不自动恢复）", permanent=True)
        elif args.action == "ai":
            current = state.force_state(STATE_AI, args.by or "cli", label)
        else:
            current = state.set_state(target, args.by, label)
    except ValueError as exc:
        raise BridgeError("control_blocked", "state transition rejected (%s)." % exc)
    data = {"scene": scene.name, "state": current, "self_granted": self_granted}
    if notes:
        data["note"] = " ".join(notes)
    return _ok(data)


def add_parsers(sub):
    """把 scan / info / read / status / control 的定义挂到子命令表上。

    留在各自模块里，是为了以后加**一个**子命令时只改一个文件：
    以前所有 parser 都堆在 `build_parser()` 里，加到第 10 个就只能靠翻。
    """
    sub.add_parser("scan")

    info = sub.add_parser("info")
    info.add_argument("--scene", required=True)

    read = sub.add_parser("read")
    read.add_argument("--scene", required=True)
    read.add_argument("--lines", type=int, default=20)

    status = sub.add_parser("status")
    status.add_argument("--scene", required=True)
    status.add_argument("--alerts", type=int, default=20)

    control = sub.add_parser("control")
    control.add_argument("--scene", required=True)
    control.add_argument("--action", required=True,
                         choices=["ai", "pause", "resume", "human", "renew"])
    control.add_argument("--by", default="cli", help="谁改的（记在状态文件里）")


def _probe_owner(scene):
    """一次性探测串口占用（1.68）。失败一律返回 unknown，不能因为"查不出去"就报错。"""
    try:
        from .ports import resolve_port
        from . import io as serial_io
        cfg = dict(scene.cfg)
        try:
            device = resolve_port(cfg)["device"]
        except BridgeError:
            # 场景匹配到多个同型号口（两块 CH340 常见）：拿第一个候选来探，
            # 只要能回答"这个口现在被占着没有"就够了。
            from .ports import match_candidates
            cands = match_candidates({
                "com": cfg.get("com"), "match": cfg.get("match"),
                "match_vid_pid": cfg.get("match_vid_pid"),
            })
            if not cands:
                raise
            device = cands[0]
            cfg["_override_com"] = device
        try:
            serial_io.open_and_check(cfg)
            return {"owner": "free", "device": device, "detail": "%s 空闲" % device}
        except BridgeError as exc:
            if exc.kind == "port_busy":
                # 16:50：如果是**我们自己的监听**占着口，那不是"别的程序"
                try:
                    from . import listener
                    state = listener.status(
                        (scene.paths or {}).get("runtime_root", "")
                        if hasattr(scene, "paths") else "")
                except Exception:
                    state = {}
                if state.get("active") or state.get("paused"):
                    return {"owner": "self", "device": device,
                            "detail": "插件自己的监听占着口（读取时会自动让口）",
                            "pid": state.get("pid")}
                return {"owner": "other", "device": device,
                        "detail": "被其他程序占用（串口助手 / 别的脚本）",
                        "process_name": "未知（Windows 不提供占用进程名）"}
            return {"owner": "unknown", "device": device, "detail": exc.message}
    except Exception as exc:
        return {"owner": "unknown", "device": "", "detail": str(exc)}
