# -*- coding: utf-8 -*-
"""`bridge.py scene-check`：场景体检（缺什么 + 怎么补）。"""


def add_scenecheck_parser(sub):
    node = sub.add_parser("scene-check", help="场景体检：列出缺什么、怎么补")
    node.add_argument("--scene", default="")
    return node


def cmd_scenecheck(paths, args):
    from . import cli_base, scenecheck

    name = str(getattr(args, "scene", "") or "").strip()
    return cli_base._ok(scenecheck.check(paths, name))
