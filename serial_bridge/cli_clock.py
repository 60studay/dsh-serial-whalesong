# -*- coding: utf-8 -*-
"""`bridge.py clock`：掐表（F1）。参数注册与实现在这里，免得 cli.py 继续变长。"""
import json


def add_clock_parser(sub):
    parser = sub.add_parser("clock", help="连发 N 次，量往返耗时分布")
    parser.add_argument("--scene", default="")
    parser.add_argument("--command", required=True)
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--gap-ms", dest="gap_ms", type=int, default=0)
    parser.add_argument("--com", default="")
    parser.add_argument("--baud", type=int, default=0)
    return parser


def cmd_clock(paths, args):
    from . import clock, cli_base
    from .config import load_scene
    from . import cli_forward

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
    report = clock.clock_report(cfg, resolved["device"], str(args.command),
                                count=int(args.count), gap_ms=int(args.gap_ms))
    report["scene"] = scene_name
    return cli_base._ok(report)
