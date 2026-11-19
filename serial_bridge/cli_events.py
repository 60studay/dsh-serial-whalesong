# -*- coding: utf-8 -*-
"""`bridge.py events`：P6 事件流。list / scan / raw。"""


def add_events_parser(sub):
    node = sub.add_parser("events", help="事件流：出过事的时段清单（同类 60 秒合并）")
    node.add_argument("--action", default="list", choices=["list", "scan", "raw"])
    node.add_argument("--channel", default="")
    node.add_argument("--kind", default="")
    node.add_argument("--id", type=int, default=0)
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--minutes", type=int, default=60, help="scan：往回扫多少分钟")
    node.add_argument("--limit", type=int, default=20)
    return node


def cmd_events(paths, args):
    from . import cli_base, events

    root = paths["runtime_root"]
    action = str(getattr(args, "action", "list"))
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)

    if action == "scan":
        channel = str(getattr(args, "channel", "") or "").strip()
        if not channel:
            return cli_base._ok({"error": "scan 需要 --channel（比如 COM7）"})
        minutes = int(getattr(args, "minutes", 60) or 60)
        import time as _t
        end = int(_t.time() * 1000) if not to_ms else to_ms
        start = end - minutes * 60 * 1000 if not from_ms else from_ms
        result = events.scan(root, channel, start, end)
        return cli_base._ok(result)

    if action == "raw":
        event = events.get(root, int(getattr(args, "id", 0) or 0))
        if not event:
            return cli_base._ok({"error": "没有这个事件 id"})
        return cli_base._ok({"event": event,
                             "hint": "用 serial_raw --channel %s --from-ms %d --to-ms %d 取原始"
                                     % (event.get("channel") or "?", event.get("raw_from_ms") or 0,
                                        event.get("raw_to_ms") or 0)})

    rows = events.listing(root, float(from_ms) / 1000.0 if from_ms else 0,
                          float(to_ms) / 1000.0 if to_ms else 0,
                          kind=str(getattr(args, "kind", "") or ""),
                          limit=int(getattr(args, "limit", 20) or 0))
    return cli_base._ok({"count": len(rows), "events": rows})
