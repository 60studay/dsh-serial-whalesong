# -*- coding: utf-8 -*-
"""`bridge.py help`：速查（1~2K 字符）。"""


def add_help_parser(sub):
    node = sub.add_parser("help", help="速查：常用能力与典型命令（1~2K）")
    node.add_argument("--scene", default="")
    return node


def cmd_help(paths, args):
    from . import cli_base, helpdoc

    text = helpdoc.help_text(paths.get("runtime_root") or "", paths)
    scene = str(getattr(args, "scene", "") or "").strip()
    if scene:
        extra = helpdoc.extend_for_scene(paths, scene)
        if extra:
            text = text + "\n" + extra
    return cli_base._ok({"text": text, "chars": len(text)})
