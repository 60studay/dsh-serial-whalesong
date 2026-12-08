# -*- coding: utf-8 -*-
"""H29-a：bridge.py usage（人读）/ usage --json（机器读）。不是工具，不进 AI 上下文。"""

import sys

from . import usage_report
from .cli_base import _ok


def cmd_usage(paths, args):
    removed = usage_report.prune(paths)
    report = usage_report.build_report(paths)
    if getattr(args, "json", False):
        report["pruned"] = removed
        return _ok(report)
    if removed:
        sys.stdout.write("（清理了 %d 个过期月份文件：%s）\n"
                         % (len(removed), ", ".join(removed)))
    sys.stdout.write(usage_report.format_text(report) + "\n")
    return 0
