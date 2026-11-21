# -*- coding: utf-8 -*-
"""`bridge.py live|seq|diff`：N7 现场能力。"""


def add_stream_parsers(sub):
    live = sub.add_parser("live", help="连收 N 秒给摘要（优先监听缓冲，不占口）")
    live.add_argument("--channel", default="")
    live.add_argument("--com", default="")
    live.add_argument("--scene", default="")
    live.add_argument("--seconds", type=int, default=5)
    live.add_argument("--baud", type=int, default=0)
    live.set_defaults(func=_cmd_live)

    win = sub.add_parser("window", help="按 W6 的窗口读一次（只给整行，半行留到下一轮）")
    win.add_argument("--channel", default="")
    win.add_argument("--seconds", type=float, default=0)
    win.add_argument("--model", default="default")
    win.add_argument("--carry", default="")
    win.set_defaults(func=_cmd_window)

    seq = sub.add_parser("seq", help="连发多条命令，每条给人回包/超时/耗时")
    seq.add_argument("--scene", default="")
    seq.add_argument("--com", default="")
    seq.add_argument("--commands", default="")
    seq.add_argument("--gap-ms", dest="gap_ms", type=int, default=300)
    seq.add_argument("--baud", type=int, default=0)
    seq.set_defaults(func=_cmd_seq)

    diff = sub.add_parser("diff", help="与本命令上次的解析结果比")
    diff.add_argument("--scene", default="")
    diff.add_argument("--com", default="")
    diff.add_argument("--command", default="")
    diff.add_argument("--baud", type=int, default=0)
    diff.set_defaults(func=_cmd_diff)


def _cli():
    from . import cli_base
    return cli_base


def _cmd_live(paths, args):
    from . import stream
    channel = str(getattr(args, "channel", "") or "").strip()
    com = str(getattr(args, "com", "") or "").strip()
    if not channel and com:
        channel = com
    if not channel:
        return _cli()._ok({"error": "需要 --channel（或 --com）"})
    return _cli()._ok(stream.live(paths, channel, int(getattr(args, "seconds", 5) or 5)))


def _bare_cfg(args):
    """没有 --scene 时，用 --com/--baud 造一份最小 cfg。"""
    com = str(getattr(args, "com", "") or "").strip()
    if not com:
        return None, ""
    return {"com": com, "baud": int(getattr(args, "baud", 0) or 115200),
            "newline": "\r\n"}, com


def _fail(kind, message):
    from . import cli_base
    from .errors import BridgeError
    return cli_base._fail(BridgeError(kind, message))


def _cmd_window(paths, args):
    from . import reader
    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return _cli()._ok({"error": "需要 --channel"})
    return _cli()._ok(reader.read_window(
        paths, channel,
        seconds=float(getattr(args, "seconds", 0) or 0) or None,
        model=str(getattr(args, "model", "default") or "default"),
        carry=str(getattr(args, "carry", "") or "")))


def _scene_cfg(paths, args):
    from .cli_base import _scene
    name = str(getattr(args, "scene", "") or "").strip()
    if not name:
        return None, ""
    scene = _scene(paths, name)
    resolved = ""
    try:
        from .ports import resolve_port
        resolved = str(resolve_port(dict(scene.cfg)).get("device") or "")
    except Exception:
        resolved = str(getattr(args, "com", "") or "")
    return scene, resolved


def _cmd_seq(paths, args):
    from . import stream
    scene, device = _scene_cfg(paths, args)
    cfg = dict(scene.cfg) if scene is not None else {}
    if scene is None:
        cfg, device = _bare_cfg(args) or ({}, "")
    if not device:
        return _fail("config", "需要 --scene（能解析到口）或 --com + --baud")
    raw = str(getattr(args, "commands", "") or "")
    commands = [part.strip() for part in raw.split("|") if part.strip()]
    if not commands:
        return _cli()._ok({"error": '需要 --commands "A|W 300 300 300 300|X"'})
    return _cli()._ok(stream.sequence(paths, cfg, device, commands,
                                      int(getattr(args, "gap_ms", 300) or 300)))


def _cmd_diff(paths, args):
    from . import stream
    from .io import transact
    scene, device = _scene_cfg(paths, args)
    cfg = dict(scene.cfg) if scene is not None else {}
    if scene is None:
        cfg, device = _bare_cfg(args) or ({}, "")
    command = str(getattr(args, "command", "") or "").strip()
    if not device or not command:
        return _fail("config", "需要 --scene（或 --com + --baud）与 --command")
    try:
        reply = (transact(cfg, device, command).get("rx_text") or "")
    except Exception as exc:
        return _fail("send_failed", "发不出去：%r" % (exc,))
    return _cli()._ok(stream.diff(paths, str(getattr(args, "scene", "")), command, reply))
