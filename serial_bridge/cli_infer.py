# -*- coding: utf-8 -*-
"""`bridge.py infer` 的命令行入口（任务 11）：从 capture 取一段字节猜分帧方式。

单独一个文件：cli_misc.py 已贴着结构守卫，这里只做参数和输出。
"""
from . import capture, infer, raw_view
from .cli_base import _ok


def add_infer_parser(sub):
    node = sub.add_parser("infer")
    node.add_argument("--channel", default="", help="通道（串口名，比如 COM7）")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--tail", type=int, default=300, help="只看最近 N 行（默认 300）")
    node.add_argument("--format", default="text", choices=["text", "json"])
    return node


def cmd_infer(paths, args):
    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return _ok({"error": "需要 --channel（比如 COM7）"})
    got = capture.read_any(paths, channel, int(getattr(args, "from_ms", 0) or 0),
                           int(getattr(args, "to_ms", 0) or 0), 0)
    rows = raw_view.lines_of(got["chunks"])
    tail = int(getattr(args, "tail", 300) or 0)
    if tail > 0:
        rows = rows[-tail:]
    data = b"\n".join(r["bytes"] for r in rows)
    result = infer.infer(data)
    # JSON 里不能有 bytes：sep/header 转成可读形式（也方便人看）
    result["sep"] = (result.get("sep") or b"").decode("latin-1") or None
    result["header"] = (result.get("header") or b"").hex(" ") or None
    result["channel"] = channel
    result["sample_bytes"] = len(data)
    result["sample_lines"] = len(rows)
    if str(getattr(args, "format", "text")) == "json":
        return _ok(result)
    return _ok({"summary": infer.describe(result), **result})
