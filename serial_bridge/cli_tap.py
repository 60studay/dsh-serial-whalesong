# -*- coding: utf-8 -*-
"""`bridge.py tap`：全保真采集（对面 22:25 的 serial_tap）。"""


def add_tap_parser(sub):
    node = sub.add_parser("tap", help="全保真采集：连续读 N 秒，按行带毫秒时间戳落盘")
    node.add_argument("--scene", default="")
    node.add_argument("--com", default="")
    node.add_argument("--baud", type=int, default=0)
    node.add_argument("--seconds", type=float, default=10)
    node.add_argument("--out", default="", help="相对 runtime 根的路径；不传就写到 tap/ 下")
    return node


def cmd_tap(paths, args):
    from . import cli_base, cli_forward, tap
    from .config import load_scene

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
        return cli_base._ok({"error": "没有可用的串口（先 serial_list）"})
    result = tap.run(paths, cfg, resolved["device"],
                     seconds=float(getattr(args, "seconds", 10) or 10),
                     out_path=str(getattr(args, "out", "") or ""), by="cli")
    return cli_base._ok(result)
