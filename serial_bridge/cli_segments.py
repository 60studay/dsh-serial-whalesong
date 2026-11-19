# -*- coding: utf-8 -*-
"""`bridge.py segments`：P4 段摘要（1000 行 / 5 分钟一段）。"""


def add_segments_parser(sub):
    node = sub.add_parser("segments", help="段摘要：每段字段趋势 + 错误数 + 来源")
    node.add_argument("--channel", default="")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--seg-s", type=int, default=300, help="段长秒数（默认 300 = 5 分钟）")
    node.add_argument("--max-lines", dest="max_lines", type=int, default=1000)
    node.add_argument("--limit", type=int, default=0, help="只回最近 N 段")
    node.add_argument("--format", default="text", choices=["text", "json"])
    return node


def cmd_segments(paths, args):
    from . import cli_base, segments

    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return cli_base._ok({"error": "需要 --channel（比如 COM7）"})
    data = segments.build(paths, channel,
                          int(getattr(args, "from_ms", 0) or 0),
                          int(getattr(args, "to_ms", 0) or 0),
                          int(getattr(args, "seg_s", 300) or 300) * 1000,
                          int(getattr(args, "max_lines", 1000) or 1000))
    if str(getattr(args, "format", "text")) == "json":
        return cli_base._ok(data)
    return cli_base._ok({"summary": segments.render(data, int(getattr(args, "limit", 0) or 0)),
                         "counts": data.get("counts"),
                         "segments": len(data.get("segments") or [])})
