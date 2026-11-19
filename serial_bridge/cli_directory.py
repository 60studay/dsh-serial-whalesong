# -*- coding: utf-8 -*-
"""`bridge.py directory`：10 秒目录（今日单子第 5 条）。"""


def add_directory_parser(sub):
    node = sub.add_parser("directory", help="10 秒目录：每桶的字节/行数/tag/错误词/最大间隔")
    node.add_argument("--channel", default="", help="比如 COM7")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--bucket-s", type=int, default=10)
    node.add_argument("--limit", type=int, default=0, help="只回最近 N 个桶")
    return node


def cmd_directory(paths, args):
    from . import cli_base, directory

    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return cli_base._ok({"error": "需要 --channel（比如 COM7）"})
    result = directory.build(paths, channel,
                             int(getattr(args, "from_ms", 0) or 0),
                             int(getattr(args, "to_ms", 0) or 0),
                             int(getattr(args, "bucket_s", 10) or 10) * 1000)
    limit = int(getattr(args, "limit", 0) or 0)
    if limit:
        result["buckets"] = result["buckets"][-limit:]
    return cli_base._ok(result)
