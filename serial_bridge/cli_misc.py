# -*- coding: utf-8 -*-
"""三个"小命令"（1.106 从 cli.py 拆出）：say / notes / probe-novel。

拆的理由：`cli.py` 涨到 852 行（硬上限 800），其中这三条是**自成一体的短命令**，
和"发送主链路"没有共享逻辑，搬出来最省事、风险最低。
"""

import io
import os
import time

from . import io as serial_io
from . import session as session_mod
from .cli_base import _coerce, _guard_refuse, _ok, _scene
from .log import Logger
from .cli_forward import _session_http
from .errors import BridgeError

# 插件根（建场景时要写到 <root>/protocols）
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from .state import SharedState

from .cli_base import _ok

def cmd_say(paths, args):
    """AI → 人 说一句（1.100）。绝不走串口。"""
    from . import notes
    record = notes.append(paths["runtime_root"], args.scene, args.text,
                          actor="ai", target="human",
                          need=str(getattr(args, "need", "info") or "info"),
                          source=str(getattr(args, "source", "") or "cli"))
    return _ok({"sent": True, "note": record})

def cmd_probe_novel(paths, args):
    """陌生设备探测（1.95）。默认只静听；加 --i-know-the-risk 才发只读探针。"""
    from .probe_novel import probe
    cfg = {"baud": 115200, "newline": "\\r\\n", "timeout_read_ms": 300,
           "wait_first_byte_ms": 500, "com": args.com, "_override_com": args.com}
    result = probe(cfg, args.com,
                   seconds=float(getattr(args, "seconds", 3) or 3),
                   i_know_the_risk=bool(getattr(args, "i_know_the_risk", False)))
    return _ok(result)

def cmd_loopback(paths, args):
    """跨口环回：往 --from 写、从 --to 读（2026-11-10，gcSTM32 反馈第 2 条）。"""
    from .loopback import loopback
    if str(args.from_com).upper() == str(args.to_com).upper():
        raise BridgeError("config", "--from and --to are the same port; loopback needs one writer and one reader.",
                          hint=["e.g. loopback --from COM10 --to COM7 --data PING"])
    logger = Logger(paths["log_root"], getattr(args, "scene", "") or "loopback")
    result = loopback(args.from_com, args.to_com, args.data,
                      baud=int(args.baud or 115200), expect=args.expect,
                      timeout_ms=int(args.timeout_ms or 1500),
                      newline=serial_io.decode_newline(getattr(args, "newline", "\\r\\n")),
                      logger=logger)
    try:
        from . import push as push_mod
        push_mod.push_frame(paths, getattr(args, "scene", "") or "",
                            "[%s→%s] %s" % (args.from_com, args.to_com, result["sent"]),
                            result["received"], "ai", args.to_com)
    except Exception:
        pass
    return _ok(result)

def cmd_close(paths, args):
    """释放串口会话（serial_close）。没有会话也算成功 —— 幂等。"""
    _guard_refuse(paths, "close the serial port", getattr(args, "by", ""))
    com = str(getattr(args, "com", "") or "").strip()
    if not com:
        # 不带 com：把所有会话都关掉
        closed = []
        try:
            names = os.listdir(os.path.join(paths["runtime_root"], "state"))
        except OSError:
            names = []
        for name in names:
            if name.startswith("session-") and name.endswith(".json"):
                com_x = name[len("session-"):-len(".json")].replace("-", ":")
                info = session_mod.read_session(paths, com_x)
                if info:
                    try:
                        _session_http(str(info.get("url")), "/close", {}, timeout=5)
                    except Exception:
                        pass
                session_mod.clear_session(paths, com_x)
                closed.append(com_x)
        return _ok({"closed": closed, "note": "已释放全部会话" if closed else "没有活动会话"})

    info = session_mod.read_session(paths, com)
    if info:
        try:
            _session_http(str(info.get("url") or ""), "/close", {}, timeout=5)
        except Exception:
            pass
    session_mod.clear_session(paths, com)
    return _ok({"com": com, "closed": True,
                "note": "会话已释放" if info else "这个口本来就没有会话"})

def cmd_wait(paths, args):
    """等人类的下一条留言（值守里用：我这一轮等他操作完回话）。

    取舍写在这里，免得以后猜：
      · 只认**本场景**的 notes、actor=human、target=ai（另一个 AI 的话不混进来）
      · 2 秒内的多句合并成一条（用户连打三句别炸三次）
      · 超时不算失败：返回 {timeout:true, waited_ms}，调用方可以决定再等一轮
    """
    import time as _time

    from . import notes as notes_mod

    scene = _scene(paths, getattr(args, "scene", "") or "")
    root = paths["runtime_root"]
    timeout_ms = int(getattr(args, "timeout_ms", 0) or 30000)
    # 单次≤60 秒：够接近 QQ 那种"几分钟同一轮"，又不至于把"终止"卡死
    # （20 秒太短，一轮要调好几次；300 秒那次用户按终止没反应）
    timeout_ms = max(1000, min(60000, timeout_ms))
    merge_s = float(getattr(args, "merge_s", 0) or 0.8)
    since = int(getattr(args, "since", 0) or 0)
    if not since:
        # 起点 = 我上次读到哪（notes-read.json），**不是**"当前最新一条"。
        # 后者会把"我干活时你说话、我还没读过"的那些直接跳过（2026-11-15 实测漏过）。
        since = int(notes_mod.last_read_seq(root) or 0)
        if not since:
            rows = notes_mod.listing(root, scene.name, since=0)
            since = max([int(r.get("seq") or 0) for r in rows] or [0])

    # 2026-11-15（照 QQ 机器人）：等待期间写心跳，页面/补投看到就不再注入。
    def _write_hb():
        try:
            import json as _json
            from pathlib import Path as _P

            _hb = _P(root) / "state" / "awaiting-ai.json"
            _hb.parent.mkdir(parents=True, exist_ok=True)
            _hb.write_text(_json.dumps({"at": _time.time(), "scene": scene.name}),
                           encoding="utf-8")
        except Exception:
            pass

    _write_hb()
    hb_at = _time.time()

    started = _time.time()
    deadline = started + timeout_ms / 1000.0
    # 开始时是不是在值守里：在值守里等，"值守一结束"就要立刻返回。
    try:
        from . import guard as _guard_mod
        guarding = bool(_guard_mod.active(root))
    except Exception:
        _guard_mod = None
        guarding = False
    picked = []
    while _time.time() < deadline:
        if guarding and _guard_mod is not None and not _guard_mod.active(root):
            return _ok({"timeout": True, "guard_ended": True,
                        "waited_ms": int((_time.time() - started) * 1000),
                        "scene": scene.name,
                        "hint": "值守已结束（用户结束 / 到点 / 界面没了），可以收尾了"})
        if _time.time() - hb_at > 5.0:
            _write_hb()
            hb_at = _time.time()
        rows = notes_mod.listing(root, scene.name, since=since)
        fresh = [r for r in rows
                 if str(r.get("actor")) == "human" and str(r.get("target")) == "ai"]
        if fresh:
            picked.extend(fresh)
            since = max(int(r.get("seq") or 0) for r in fresh)
            # 合并窗口：再等 merge_s 秒，把紧跟着的话并进来
            tail = min(deadline, _time.time() + merge_s)
            while _time.time() < tail:
                _time.sleep(0.08)
                more = [r for r in notes_mod.listing(root, scene.name, since=since)
                        if str(r.get("actor")) == "human" and str(r.get("target")) == "ai"]
                if more:
                    picked.extend(more)
                    since = max(int(r.get("seq") or 0) for r in more)
                    tail = min(deadline, _time.time() + merge_s)
            break
        _time.sleep(0.08)

    waited = int((_time.time() - started) * 1000)
    if not picked:
        return _ok({"timeout": True, "waited_ms": waited, "scene": scene.name,
                    "hint": "他还没说话；可以再等一轮，或先做别的"})
    # 推进"读到哪"的水位：否则下一次 wait 会把同一批话再给我一遍（2026-11-15）
    try:
        notes_mod.mark_read(root, scene.name, max(int(r.get("seq") or 0) for r in picked))
    except Exception:
        pass
    text = "\n".join(str(r.get("text") or "") for r in picked)
    return _ok({"timeout": False, "waited_ms": waited, "scene": scene.name,
                "seq": picked[-1].get("seq"), "merged": len(picked), "text": text})

def cmd_guard(paths, args):
    """值守的开关与状态（AI 也用它：serial_guard -> bridge.py guard）。"""
    from . import guard as guard_mod

    root = paths["runtime_root"]
    action = str(getattr(args, "action", "") or "status").strip().lower()
    by = str(getattr(args, "by", "") or "ai").strip()
    if action == "start":
        minutes = int(getattr(args, "minutes", 0) or 5)
        scene_name = str(getattr(args, "scene", "") or "").strip()
        # 2026-11-15（用户拍板）：界面起不来就拒绝开值守
        info = guard_mod.start_guarded(root, minutes, by, scene=scene_name)
        # 对面 16:30 ①：开值守时确认页面在跑（人得有地方看/操作）。
        # 不叫醒自己：AI 侧开值守那一轮本来就在跑。
        try:
            scene_name = str(getattr(args, "scene", "") or "").strip()
            if not scene_name:
                # 没给场景就先看"是不是只有唯一场景"；多场景时 _default_scene 会抛错，
                # 那种情况直接跳过起页面（叫醒不依赖页面，别让值守因此失败）
                from .cli_web import _default_scene
                try:
                    scene_name = _default_scene(paths) or ""
                except Exception:
                    scene_name = ""
            page = guard_mod.ensure_page(root, scene_name) if scene_name else "skipped"
            info = dict(info)
            info["page"] = page
        except Exception:
            pass
        try:
            from . import notes as notes_mod
            notes_mod.append(root, "", "AI 开了值守（%d 分钟）—— 我会保持端口、等你配合；说“别守了”我就停" % minutes,
                             actor="ai", target="human", need="info", source="agent")
        except Exception:
            pass
        return _ok({"action": "start", "guard": info})
    if action in ("stop", "end"):
        return _ok({"action": "stop", "guard": guard_mod.stop(root, by)})
    if action == "defer":
        # 值守中"暂停往后步骤"的账本：结束时会带在收尾消息里（用户 20:1x）
        items = guard_mod.add_deferred(root, getattr(args, "note", "") or "",
                                       scene=str(getattr(args, "scene", "") or ""))
        return _ok({"action": "defer", "deferred": items, "count": len(items)})
    if action == "deferred":
        items = guard_mod.list_deferred(root)
        return _ok({"action": "deferred", "deferred": items, "count": len(items)})
    if action == "clear-deferred":
        guard_mod.clear_deferred(root)
        return _ok({"action": "clear-deferred", "deferred": []})
    if action == "tick":
        # 供"页面已经死了、没人调 heartbeat"时由插件 JS 定时器驱动：
        # 界面消失要能按时结束、结束要能叫醒（2026-11-15 实测：页面一死就没人再判了）
        scene_name = str(getattr(args, "scene", "") or "")
        return _ok({"action": "tick", "tick": guard_mod.tick(root, scene_name)})
    info = guard_mod.view(root)
    try:
        info = dict(info)
        info["deferred"] = len(guard_mod.list_deferred(root))
    except Exception:
        pass
    return _ok({"action": "status", "guard": info})

def add_pipeline_parser(sub):
    """注册 `bridge.py pipeline`（G0 的模式开关）。放在这里是因为 cli.py 已到 710 行。"""
    pipe = sub.add_parser("pipeline")
    pipe.add_argument("--action", default="get", choices=["get", "set", "clear"])
    pipe.add_argument("--mode", default="", choices=["", "legacy", "shadow", "processed"])
    pipe.add_argument("--scene", default="", help="留空 = 全局")
    return pipe

def add_raw_parser(sub):
    """注册 `bridge.py raw`（任务 2：区间取原始字节）。"""
    raw = sub.add_parser("raw")
    raw.add_argument("--channel", default="", help="通道（默认 COM 口名）")
    raw.add_argument("--from-ms", type=int, default=0, help="起始毫秒时间戳（0=不限）")
    raw.add_argument("--to-ms", type=int, default=0, help="结束毫秒时间戳（0=到现在）")
    raw.add_argument("--limit", type=int, default=0, help="最多取几段（0=不限）")
    raw.add_argument("--format", default="text", choices=["text", "json"])
    raw.add_argument("--max-frames", default="auto",
                     help="auto=按帧数自动抽（<20 全给；20~200 抽 20；>200 抽 30）")
    raw.add_argument("--tail", type=int, default=0, help="只看最近 N 行（0=按时间区间）")
    return raw

def cmd_raw(paths, args):
    """按时间区间取原始字节（跨天可查；带 ts_source / max_error_ms）。"""
    from . import capture as capture_mod, raw_view

    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return _ok({"error": "需要 --channel（比如 COM7）"})
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)
    limit = int(getattr(args, "limit", 0) or 0)
    got = capture_mod.read_any(paths, channel, from_ms, to_ms, limit)
    # A（对面 01:45 第三次提醒）：把实际读速喂给 RateGuard，决定本次读法
    read_mode, mode_note = "legacy", ""
    try:
        from . import rate as _rate
        guard, guard_path = _rate.load_guard(paths["runtime_root"])
        lps, bps = _rate.samples_from(got.get("chunks") or [])
        decided = guard.feed(lps, bps)
        _rate.save_guard(guard, guard_path)
        read_mode, mode_note = decided["mode"], decided["note"]
        if decided.get("switched"):
            try:
                from . import events as _events
                _events.append(paths["runtime_root"], "read_mode_switch",
                               decided["note"], time.time(), time.time(),
                               channel=channel, extra={"from": "rate"})
            except Exception:
                pass
    except Exception:
        pass
    if str(getattr(args, "format", "text")) == "json":
        return _ok({k: v for k, v in got.items() if k != "chunks"} |
                   {"read_mode": locals().get("read_mode", "legacy"),
                    "chunks": [{k: v for k, v in c.items() if k != "bytes"}
                               for c in got["chunks"]]})
    text = "".join(c["bytes"].decode("utf-8", "replace") for c in got["chunks"])
    rows = raw_view.lines_of(got["chunks"])
    tail = int(getattr(args, "tail", 0) or 0)
    if tail > 0:
        # --tail N：直接取最近 N 行，不用人算时间戳（16:10 对面的建议）
        rows = rows[-tail:]
        text = "\n".join(r["bytes"].decode("utf-8", "replace") for r in rows)
    total = len(rows)
    max_frames = str(getattr(args, "max_frames", "auto") or "auto").strip().lower()
    want = raw_view.want_frames(total, max_frames)
    note = ""
    picked_text = text
    if want and want < total:
        indexes, reasons = raw_view.pick_frames(rows, want)
        picked_text = "\n".join(rows[i]["bytes"].decode("utf-8", "replace") for i in indexes)
        why = "、".join("%s %d" % (k, v) for k, v in reasons.items())
        note = "抽帧：共 %d 行，取 %d 行（%s）" % (total, len(indexes), why or "按需")
    # B：正文过上下文预算（<=800；超了只给路径）
    try:
        from . import budget
        file_hint = str(got.get("raw_ref") or "") or "capture/%s" % channel
        allowed = budget.allow(picked_text, paths["runtime_root"], session=str(getattr(args, "session", "") or ("pid-%d" % os.getpid())),
                               file_path=file_hint, line_range="%d 行" % total)
        if allowed.get("blocked"):
            return _ok({"channel": channel, "bytes": got["bytes"], "lines": total,"blocked": True, "file": file_hint, "text": "", "note": allowed["note"],
                        "hint": ["用 --from-ms/--to-ms 缩小窗口，或看落盘文件"]})
        picked_text = allowed["text"]
        if allowed.get("note"):
            note = (note + "；" + allowed["note"]) if note else allowed["note"]
    except Exception:
        pass
    counts = got.get("counts") or {"active": len(got["chunks"]), "passive": 0}
    passive_note = ""
    if counts.get("passive"):
        passive_note = "其中被动（设备自己吐的）%d 段 / %d 字节" % (
            counts["passive"],
            sum(int(c.get("passive_bytes") or 0) for c in got["chunks"]
                if c.get("source") == "passive"))
        note = (note + "；" + passive_note) if note else passive_note
    return _ok({"channel": channel, "read_mode": read_mode,
                **({"mode_note": mode_note} if mode_note else {}),
                "bytes": got["bytes"], "chunks": len(got["chunks"]),
                "counts": counts, "lines": total,
                "truncated": got["truncated"], "ts_source": got["ts_source"],
                "max_error_ms": got["max_error_ms"],
                **({"sampled": note} if note else {}),
                "text": picked_text})

def add_capture_parser(sub):
    """注册 `bridge.py capture`（看/重启 capture 写者）。"""
    cap = sub.add_parser("capture")
    cap.add_argument("--action", default="status",
                     choices=["status", "debug", "restart-writer", "takeover"])
    cap.add_argument("--channel", default="", help="通道（默认 COM 口名）")
    return cap

def cmd_capture(paths, args):
    """capture 状态 / 重启写者 / 强制夺权。

    为什么要"重启写者"：真正的 transact 跑在**持口的会话进程**里，
    那个进程可能是 capture 代码上线之前起的 —— 它没有 set_root、也没有落盘钩子，
    于是"模块能写、端到端不落盘"。清掉 owner + 该口会话，下一次发送就换成新代码。

    takeover（对面 2026-11-19 20:10）：owner 僵死时新进程一律被拒 -> 数据静默丢失，
    这条命令直接夺权。
    """
    from . import capture as capture_mod
    channel = str(getattr(args, "channel", "") or "").strip()
    action = str(getattr(args, "action", "") or "status").strip().lower()
    if action == "takeover":
        from . import capture_owner
        if not channel:
            return _ok({"error": "takeover 需要 --channel（比如 COM7）"})
        return _ok(capture_owner.takeover(paths, channel))
    if action == "status":
        from . import capture_owner
        root = capture_mod.root_path(paths)
        names = ([name for name in sorted(os.listdir(root))
                  if os.path.isdir(os.path.join(root, name))] if os.path.isdir(root) else [])
        return _ok({"channel": channel or "all",
                    "blocked": capture_owner.blocked(paths),
                    "writers": {name: capture_mod.writer_pid(paths, name) for name in names}})
    if action == "restart-writer":
        removed = False
        base = capture_mod.channel_dir(paths, channel) if channel else ""
        if base:
            owner = os.path.join(base, capture_mod.OWNER_NAME)
            try:
                os.remove(owner)
                removed = True
            except OSError:
                pass
        cleared = False
        try:
            from . import session as session_mod
            session_mod.clear_session(paths, channel)
            cleared = True
        except Exception:
            pass
        return _ok({"action": "restart-writer", "channel": channel,
                    "owner_removed": removed, "session_cleared": cleared,
                    "note": "下一次发送会起一个带当前代码的会话"})
    if action == "debug":
        # 端到端不落盘时先看这个：最近 10 次 record 调用 + 被拒原因
        return _ok({"action": "debug", "channel": channel,
                    "calls": capture_mod.debug(paths, 10)})
    if not channel:
        return _ok({"error": "需要 --channel（比如 COM7）"})
    stats = capture_mod.stats(paths, channel)
    writer = capture_mod.writer_pid(paths, channel)
    return _ok({"action": "status", "channel": channel,
                "enabled": stats["enabled"], "bytes_today": stats["raw_bytes"],
                "chunks": stats["chunks"], "writer_pid": writer,
                "sha256_head": stats["sha256_head"]})

def add_trend_parser(sub):
    """注册 `bridge.py trend`（任务 9 接线：查持口会话的热数据）。"""
    tr = sub.add_parser("trend")
    tr.add_argument("--channel", default="", help="通道（默认 COM 口名）")
    tr.add_argument("--bucket-ms", type=int, default=60000)
    tr.add_argument("--agg", default="mean", choices=["first", "last", "mean", "max", "min"])
    tr.add_argument("--limit", type=int, default=0)
    tr.add_argument("--since-ms", type=int, default=0)
    return tr

def cmd_trend(paths, args):
    """查趋势：只有**持口会话进程**里才有热数据，所以转发给会话。

    对面 2026-11-17 05:40 ②：会话没跑时返回 kind=no_session，
    **不许返回空数组** —— 空数组会被读成"这段时间没数据"，实际是"没有进程在记"。
    """
    import json as _json
    import urllib.parse
    import urllib.request

    from . import session as session_mod
    from . import trend as trend_mod

    channel = str(getattr(args, "channel", "") or "").strip()
    # 列名规范化（2026-11-17 用户指出）：趋势按**列**存（COM10#0/#1/…），
    # 但人/工具只会说"COM10"。不补后缀 -> 查出来永远是空，功能等于没做。
    if channel and "#" not in channel:
        channel = trend_mod.channel_for(channel, 0)
    bucket_ms = int(getattr(args, "bucket_ms", 60000) or 60000)
    agg = str(getattr(args, "agg", "mean") or "mean")
    limit = int(getattr(args, "limit", 0) or 0)
    since_ms = int(getattr(args, "since_ms", 0) or 0)
    info = session_mod.read_session(paths, channel) if channel else {}
    url = str((info or {}).get("url") or "")
    if url:
        query = "channel=%s&bucket_ms=%d&agg=%s&limit=%d&since_ms=%d" % (
            urllib.parse.quote(channel or trend_mod.channel_for(channel or "COM", 0)),
            bucket_ms, agg, limit, since_ms)
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/trend?" + query, timeout=5) as resp:
                return _ok(_json.loads(resp.read().decode("utf-8")))
        except Exception:
            pass        # 会话查不到就退到快照文件（下面的兜底）
    # 06:20 兜底：临时会话进程早退了，但快照文件里还有"刚才那段"
    merged = trend_mod.query(paths, channel, bucket_ms, agg, limit, since_ms)
    if not merged["buckets"]:
        return _ok({"kind": "no_snapshot", "channel": channel,
                    "hint": "这段没有任何趋势数据：既没有活着的会话，也没有快照文件。"
                            "先发几条命令（trend_enabled=true）再来查"})
    return _ok({"kind": "snapshot", "channel": channel, "source": merged["source"],
                "snapshot_since_ms": merged["snapshot_since_ms"],
                "buckets": merged["buckets"]})

def cmd_pipeline(paths, args):
    """数据处理流水线的模式开关（G0）：get / set，热生效不用重启。"""
    from . import pipeline as pipeline_mod

    scene = str(getattr(args, "scene", "") or "")
    action = str(getattr(args, "action", "") or "get").strip().lower()
    if action == "set":
        try:
            mode = pipeline_mod.set_mode(paths, getattr(args, "mode", ""), scene=scene)
        except ValueError as exc:      # 19:45：切到已取消的 shadow 要给可读原因
            from .errors import BridgeError
            raise BridgeError("config", str(exc), hint=["可选：legacy / processed"])
        info = pipeline_mod.source_of(paths, scene)
        out = {"action": "set", "mode": mode, "scene": scene,
               "source": info["source"], "modes": list(pipeline_mod.MODES)}
        # 14:40 第 ② 条：设全局时如果还有场景覆盖，必须说出来
        if not scene and info["overrides"]:
            out["warning"] = "有 %d 个场景会覆盖它：%s" % (
                len(info["overrides"]),
                "、".join("%s=%s" % (k, v) for k, v in info["overrides"].items()))
        return _ok(out)
    if action == "clear":
        removed = pipeline_mod.clear_mode(paths, scene)
        info = pipeline_mod.source_of(paths, scene)
        return _ok({"action": "clear", "scene": scene, "removed": bool(removed),
                    "mode": info["mode"], "source": info["source"],
                    "overrides": info["overrides"],
                    "note": ("已清掉 %s 的场景覆盖，立刻生效" % scene) if removed
                            else ("%s 本来就没有场景覆盖" % scene)})
    info = pipeline_mod.source_of(paths, scene)
    return _ok({"action": "get", "mode": info["mode"], "source": info["source"],
                "scene": scene, "overrides": info["overrides"],
                "modes": list(pipeline_mod.MODES)})

def cmd_watch(paths, args):
    """监视/轮询的开关与运行时状态。

    **两个开关完全独立**（文档 3.6 的核心要求）：
      send_enabled  只管定时发送
      check_enabled 只管规则判定
    关掉任意一个，另一个照常工作；改动立即生效（settings 写进共享状态）。
    """
    scene = _scene(paths, args.scene)
    state = SharedState(paths["runtime_root"], scene.name)

    if args.action == "stop":
        _guard_refuse(paths, "stop the watch", getattr(args, "by", ""))
    if args.action == "status":
        current = state.read()
        return _ok({
            "scene": scene.name,
            "watch": current.get("watch") or {},
            "state": current.get("state"),
            "alerts": state.read_alerts(10),
        })

    updates = {}
    for item in args.set or []:
        if "=" not in item:
            raise BridgeError("config", "--set needs key=value, got: %r" % item)
        key, value = item.split("=", 1)
        updates[key.strip()] = _coerce(value.strip())
    if not updates:
        raise BridgeError("config", "--set needs at least one key, e.g. send_enabled=true")
    if args.action == "stop":
        updates.setdefault("running", False)
    elif args.action == "start":
        updates.setdefault("running", True)

    current = state.read()
    merged = dict(current.get("watch") or {})
    merged.update(updates)
    state.update(watch=merged)
    return _ok({"scene": scene.name, "watch": merged, "changed": updates})

# ── 入口 ────────────────────────────────────────────────────────────────────

def cmd_scene_create(paths, args):
    """给 AI / 用户留的建场景通道（20:30）。

    AI 和用户聊出一个新设备 → 当场记成场景 → 下次不用再问一遍。
    这就是"知识沉淀"：用户说过的，能存下来。

    写到 `protocols/`（`origin=user`），并**自动启用**（用户认可了才建）。
    同名已存在默认拒绝；要覆盖必须 `--overwrite`，且**sample 不许直接覆盖**。
    """
    import json as _json
    import os as _os

    from . import scene_gate
    from .errors import BridgeError

    name = str(args.scene or "").strip()
    if not name:
        raise BridgeError("config", "scene name cannot be empty")
    baud = int(getattr(args, "baud", 0) or 0)
    if baud <= 0:
        raise BridgeError("config", "baud rate is required, e.g. --baud 115200")

    primary = _os.path.join(BASE, "protocols")
    target = _os.path.join(primary, name)
    if _os.path.isdir(target) and not getattr(args, "overwrite", False):
        raise BridgeError(
            "scene_exists",
            "场景「%s」已经存在，没有覆盖。" % name,
            hint=["add --overwrite to replace it", "or pick another name"],
        )
    if _os.path.isdir(target) and getattr(args, "overwrite", False):
        # sample 不许被直接覆盖：先改名/复制成自己的
        cfg_path = _os.path.join(target, "config.json")
        try:
            with io.open(cfg_path, encoding="utf-8-sig") as handle:
                old = _json.load(handle)
        except Exception:
            old = {}
        if str(old.get("origin") or "sample") == "sample" and not getattr(args, "force_sample", False):
            raise BridgeError(
                "config",
                "「%s」是随插件带的示例场景，不能直接覆盖。" % name,
                hint=["pick another name (recommended)", "or add --force-sample to overwrite the sample"],
            )

    _os.makedirs(target, exist_ok=True)
    cfg = {
        "com": str(getattr(args, "com", "") or ""),
        "baud": baud,
        "newline": str(getattr(args, "newline", "\r\n") or "\r\n"),
        "origin": "user",
    }
    if getattr(args, "match_location", ""):
        cfg["match_location"] = str(args.match_location)
    if getattr(args, "match", ""):
        cfg["match"] = str(args.match)
    with io.open(_os.path.join(target, "config.json"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(_json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")

    note = str(getattr(args, "protocol", "") or "").strip() or "（还没有写下设备说明）"
    with io.open(_os.path.join(target, "protocol.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("# %s\n\n" % name)
        handle.write("> 这个场景是 %s 建的（origin=user），升级插件不会覆盖它。\n\n" % (
            "AI" if str(getattr(args, "actor", "") or "").lower() == "ai" else "用户"))
        handle.write("## 为什么建它 / 这设备是什么\n\n%s\n" % note)

    enabled = scene_gate.enable(paths["runtime_root"], name, on=True)
    resolved = ""
    try:
        from .ports import resolve_port
        resolved = str(resolve_port(dict(cfg)).get("device") or "")
    except Exception:
        resolved = ""
    return _ok({"scene": name, "path": target, "enabled": bool(enabled),
                "resolved": resolved, "origin": "user",
                "next": "现在可以直接发：serial_send(scene=\"%s\", command=\"AT\")" % name})

def cmd_scene_update(paths, args):
    """改一个场景（23:50 / 组 2 第 7 件）：命令表可增删改，散文只能追加。"""
    from . import commands_table
    from .config import load_scene
    from .errors import BridgeError

    scene = load_scene(paths["common_config"], paths["protocol_root"], args.scene)
    scene_dir = scene.dir

    rows = None
    if getattr(args, "command_set", ""):
        import json as _json
        rows = _json.loads(args.command_set)
    upsert = None
    if getattr(args, "command_upsert", ""):
        import json as _json
        upsert = _json.loads(args.command_upsert)
    delete = None
    if getattr(args, "command_delete", ""):
        delete = [part.strip() for part in args.command_delete.split(",") if part.strip()]

    action = ""
    if rows is not None or upsert or delete:
        current, action = commands_table.update_commands(
            scene_dir, set_rows=rows, upsert=upsert, delete=delete,
            note=str(getattr(args, "note", "") or ""))
    if getattr(args, "protocol_append", ""):
        commands_table.append_note(scene_dir, str(args.protocol_append))
        action = (action + "；" if action else "") + "protocol_append：写进「补充说明」"
    if not action:
        raise BridgeError("config", "an action is required: --command-set / --command-upsert / "
                                    "--command-delete / --protocol-append")

    from . import commands_table as _tables
    with io.open(os.path.join(scene_dir, "protocol.md"), encoding="utf-8") as handle:
        commands = _tables.commands_of(handle.read())
    return _ok({"scene": args.scene, "action": action, "commands": commands,
                "path": scene_dir})

def cmd_scene_delete(paths, args):
    """删一个场景（组 2 第 5 件）：示例拒绝删；user 场景进 protocols/.trash/ 留 7 天。"""
    import shutil
    from .errors import BridgeError
    from .scene_gate import DEFAULT_SCENE

    name = str(args.scene or "").strip()
    if name == DEFAULT_SCENE:
        raise BridgeError("config", "\"%s\" is the fallback scene and cannot be deleted." % name,
                          hint=["to clear its config, edit its config.json directly"])
    primary = os.path.join(BASE, "protocols")
    target = os.path.join(primary, name)
    if not os.path.isdir(target):
        raise BridgeError("scene_missing", "no such scene: %s" % name)
    try:
        import json as _json
        with io.open(os.path.join(target, "config.json"), encoding="utf-8-sig") as handle:
            cfg = _json.load(handle)
    except Exception:
        cfg = {}
    origin = str(cfg.get("origin") or "sample")
    if origin != "user" and not getattr(args, "force", False):
        raise BridgeError(
            "config",
            "「%s」是随插件带的示例，不能直接删。" % name,
            hint=["first copy it to your own scene (scene-create), then delete that one",
                  "or add --force to delete a sample"])
    trash = os.path.join(primary, ".trash")
    os.makedirs(trash, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(trash, "%s-%s" % (name, stamp))
    shutil.move(target, dest)
    # 顺手把它从 gate 里摘掉
    try:
        from . import scene_gate
        scene_gate.enable(paths["runtime_root"], name, on=False)
    except Exception:
        pass
    return _ok({"scene": name, "deleted": True, "trashed_to": dest,
                "note": "放进 .trash，7 天后可手动清理"})

def cmd_port_name(paths, args):
    """给位置起名/改名，或列出（15:45 第 2 条）。"""
    from . import port_names
    location = str(getattr(args, "location", "") or "").strip()
    name = str(getattr(args, "name", "") or "").strip()
    if location:
        port_names.rename(paths["runtime_root"], location, name)
        return _ok({"location": location, "alias": name,
                    "all": port_names.load(paths["runtime_root"])})
    return _ok({"all": port_names.load(paths["runtime_root"])})
