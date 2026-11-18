# -*- coding: utf-8 -*-
"""`bridge.py listen`：P1 常驻监听的开关与状态。"""


def add_listen_parser(sub):
    parser = sub.add_parser("listen", help="常驻监听：start / stop / status")
    parser.add_argument("--action", default="status", choices=["start", "stop", "status"])
    parser.add_argument("--scene", default="")
    parser.add_argument("--com", default="")
    parser.add_argument("--baud", type=int, default=0)
    return parser


def cmd_listen(paths, args):
    from . import cli_base, listener
    from .config import load_scene
    from . import cli_forward

    action = str(getattr(args, "action", "status"))
    root = paths["runtime_root"]
    if action == "status":
        return cli_base._ok(listener.status(root))
    if action == "stop":
        return cli_base._ok(listener.stop(paths))

    scene_name = str(getattr(args, "scene", "") or "").strip()
    scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name) if scene_name else None
    cfg = dict(scene.cfg) if scene else {}
    if getattr(args, "com", ""):
        cfg["com"] = str(args.com)
        cfg["_override_com"] = str(args.com)
    if getattr(args, "baud", 0):
        cfg["baud"] = int(args.baud)
    resolved = cli_forward.resolve_or_ask(paths, scene_name, cfg) if scene else None
    if not resolved:
        return cli_base._err("no_device", "没有可用的串口（先 serial_list）")
    return cli_base._ok(listener.start(paths, cfg, resolved["device"], scene=scene_name))
