# -*- coding: utf-8 -*-
"""`bridge.py silence`：查某段时间的"空档"（新需求【3】）。"""


def add_silence_parser(sub):
    node = sub.add_parser("silence", help="查空档：这段是没数据、还是我们让口了")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--channel", default="")
    return node


def cmd_silence(paths, args):
    from . import cli_base, silence

    root = paths["runtime_root"]
    from_ts = float(getattr(args, "from_ms", 0) or 0) / 1000.0
    to_ts = float(getattr(args, "to_ms", 0) or 0) / 1000.0
    result = silence.describe(root, from_ts, to_ts,
                              channel=str(getattr(args, "channel", "") or ""))
    return cli_base._ok(result)
