import io
# -*- coding: utf-8 -*-
"""`bridge.py ladder`：按升级链回答一个问题（L-1 索引 -> L1 取数 -> L2 -> L3）。"""


def add_ladder_parser(sub):
    node = sub.add_parser("ladder", help="升级链：索引->取数->回取->补采（最多升 2 级）")
    node.add_argument("--channel", default="")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--question", default="")
    node.add_argument("--budget", type=int, default=800)
    node.add_argument("--scene", default="")
    return node


def _scene_for_channel(paths, channel):
    """按 channel 反查场景（场景配置的 com 与 channel 相同）。"""
    import os
    roots = paths.get("protocol_roots") or str(paths.get("protocol_root") or "").split(";")
    for root in roots:
        root = str(root).strip()
        if not root or not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            cfg_path = os.path.join(root, name, "config.json")
            if not os.path.isfile(cfg_path):
                continue
            try:
                import json
                with io.open(cfg_path, encoding="utf-8-sig") as handle:
                    cfg = json.load(handle) or {}
            except Exception:
                continue
            if str(cfg.get("com") or "").upper() == str(channel).upper():
                return name
    return ""


def cmd_ladder(paths, args):
    from . import cli_base, ladder

    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return cli_base._ok({"error": "需要 --channel（比如 COM7）"})
    scene = str(getattr(args, "scene", "") or "").strip()
    if not scene and channel:
        scene = _scene_for_channel(paths, channel)
    paths["_ladder_scene"] = scene
    result = ladder.answer(paths, channel,
                           int(getattr(args, "from_ms", 0) or 0),
                           int(getattr(args, "to_ms", 0) or 0),
                           question=str(getattr(args, "question", "") or ""),
                           budget=int(getattr(args, "budget", 800) or 800))
    return cli_base._ok(result)
