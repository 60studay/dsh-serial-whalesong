# -*- coding: utf-8 -*-
"""H29-a2：bridge.py usage（人读）/ usage --json（机器读）。

覆盖率的两个口径（全部会话 / 排除某个工作目录后）都打印，避免
“开发目录里的自测”把数字整体抬高。
"""

import sys

from . import usage_report
from .cli_base import _ok


def _scope_args(args):
    return {"exclude_cwd": str(getattr(args, "exclude_cwd", "") or ""),
            "exclude_title": str(getattr(args, "exclude_title", "") or "")}


def cmd_usage(paths, args):
    removed = usage_report.prune(paths)
    scope = _scope_args(args)
    sessions = usage_report.list_session_dirs()
    all_report = usage_report.build_report(paths, sessions=sessions)
    excluded_report = usage_report.build_report(paths, sessions=sessions, **scope)
    if getattr(args, "json", False):
        return _ok({"all": all_report, "excluded": excluded_report,
                    "filters": scope, "pruned": removed})
    if removed:
        sys.stdout.write("（清理了 %d 个过期月份文件：%s）\n"
                         % (len(removed), ", ".join(removed)))
    sys.stdout.write("=== 口径 1：全部会话 ===\n")
    sys.stdout.write(usage_report.format_text(all_report) + "\n")
    if scope["exclude_cwd"] or scope["exclude_title"]:
        sys.stdout.write("\n=== 口径 2：排除 %s 后 ===\n"
                         % (scope["exclude_cwd"] or scope["exclude_title"]))
        sys.stdout.write(usage_report.format_text(excluded_report) + "\n")
    else:
        sys.stdout.write("\n（要排除开发目录时加 --exclude-cwd D:\\work）\n")
    return 0
