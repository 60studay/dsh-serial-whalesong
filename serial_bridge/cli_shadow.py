# -*- coding: utf-8 -*-
"""`bridge.py shadow` 的命令行入口（任务 10）。

单独一个文件是因为 cli_misc.py 已经贴着 700 行结构守卫；这里只做参数 + 输出。
"""
from . import shadow_report
from .cli_base import _ok


def add_shadow_parser(sub):
    """注册 `bridge.py shadow`。"""
    node = sub.add_parser("shadow")
    node.add_argument("--date", default="", help="哪一天（YYYY-MM-DD，默认今天）")
    node.add_argument("--limit", type=int, default=3, help="给几条对照样例")
    node.add_argument("--format", default="text", choices=["text", "json"])
    return node


def cmd_shadow(paths, args):
    day = str(getattr(args, "date", "") or "") or None
    result = shadow_report.report(paths, day, int(getattr(args, "limit", 3) or 3))
    if str(getattr(args, "format", "text")) == "json":
        return _ok(result)
    return _ok({"summary": shadow_report.render(result), **result})
