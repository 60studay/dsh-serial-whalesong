# -*- coding: utf-8 -*-
"""三个"小命令"（1.106 从 cli.py 拆出）：say / notes / probe-novel。

拆的理由：`cli.py` 涨到 852 行（硬上限 800），其中这三条是**自成一体的短命令**，
和"发送主链路"没有共享逻辑，搬出来最省事、风险最低。
"""

import os
import time

from . import io as serial_io
from . import session as session_mod
from .cli_base import _coerce, _ok, _scene
from .log import Logger
from .cli_forward import _session_http
from .errors import BridgeError
from .state import SharedState


from .cli_base import _ok


def cmd_say(paths, args):
    """AI → 人 说一句（1.100）。绝不走串口。"""
    from . import notes
    record = notes.append(paths["runtime_root"], args.scene, args.text,
                          actor="ai", target="human")
    return _ok({"sent": True, "note": record})

def cmd_notes(paths, args):
    """读人说的话（1.100）。AI 每轮读一次。"""
    from . import notes
    rows = notes.listing(paths["runtime_root"], args.scene,
                         since=int(getattr(args, "since", 0) or 0),
                         target=str(getattr(args, "target", "") or ""))
    last = rows[-1]["seq"] if rows else int(getattr(args, "since", 0) or 0)
    return _ok({"scene": args.scene, "notes": rows, "count": len(rows),
                "since": int(getattr(args, "since", 0) or 0), "last_seq": last})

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
        raise BridgeError("config", "--from 和 --to 是同一个口；环回必须一写一读两个口。",
                          hint=["例：loopback --from COM10 --to COM7 --data PING"])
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

def cmd_watch(paths, args):
    """监视/轮询的开关与运行时状态。

    **两个开关完全独立**（文档 3.6 的核心要求）：
      send_enabled  只管定时发送
      check_enabled 只管规则判定
    关掉任意一个，另一个照常工作；改动立即生效（settings 写进共享状态）。
    """
    scene = _scene(paths, args.scene)
    state = SharedState(paths["runtime_root"], scene.name)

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
            raise BridgeError("config", "--set 需要 key=value 形式：%r" % item)
        key, value = item.split("=", 1)
        updates[key.strip()] = _coerce(value.strip())
    if not updates:
        raise BridgeError("config", "--set 至少要给一个键，例如 send_enabled=true")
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
