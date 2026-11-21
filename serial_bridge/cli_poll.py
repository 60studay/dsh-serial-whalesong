# -*- coding: utf-8 -*-
"""`bridge.py poll`：补采状态/开关（extra_polls）。"""


def add_poll_parser(sub):
    node = sub.add_parser("poll", help="补采：status / start / stop")
    node.add_argument("--action", default="status", choices=["status", "start", "stop"])
    node.add_argument("--scene", default="")
    return node


def cmd_poll(paths, args):
    from . import cli_base, polls
    from .config import load_scene

    action = str(getattr(args, "action", "status"))
    if action == "stop":
        return cli_base._ok(polls.stop())
    if action == "status":
        return cli_base._ok(polls.status())
    name = str(getattr(args, "scene", "") or "").strip()
    if not name:
        return cli_base._ok({"error": "start 需要 --scene"})
    scene = load_scene(paths["common_config"], paths["protocol_root"], name)
    import sys
    from . import cli_base as _base
    # 补采线程必须活在长寿进程里：这里只报"配置了几条"，真起在页面里
    items = polls.polls_of(dict(scene.cfg or {}))
    return _base._ok({"scene": name, "polls": len(items),
                      "note": "补采线程由页面进程按配置自动启动；CLI 只读配置"})
