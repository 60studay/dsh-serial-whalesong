# -*- coding: utf-8 -*-
"""`bridge.py calc`：采集 -> 序列 -> 计算（不写脚本就能算每通道增量）。

解析规则来自场景 extra_polls；没有序列数据时会按配置解析 capture 里的原始行。
"""


def add_calc_parser(sub):
    node = sub.add_parser("calc", help="按通道算增量/方向/样本数（用序列或按配置解析）")
    node.add_argument("--channel", default="")
    node.add_argument("--scene", default="")
    node.add_argument("--tag", default="")
    node.add_argument("--field", default="total")
    node.add_argument("--from-ms", dest="from_ms", type=int, default=0)
    node.add_argument("--to-ms", dest="to_ms", type=int, default=0)
    node.add_argument("--parse-capture", dest="parse_capture", action="store_true",
                      help="序列为空时，按场景配置解析 capture 原始行")
    return node


def _scene_cfg(paths, name):
    if not name:
        return {}
    try:
        from .config import load_scene
        return dict(load_scene(paths["common_config"], paths["protocol_root"], name).cfg or {})
    except Exception:
        return {}


def cmd_calc(paths, args):
    from . import cli_base, series

    channel = str(getattr(args, "channel", "") or "").strip()
    scene = str(getattr(args, "scene", "") or "").strip()
    tag = str(getattr(args, "tag", "") or "").strip()
    field = str(getattr(args, "field", "") or "total").strip()
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)

    got = series.summarize(paths, tag=tag, field=field, from_ms=from_ms, to_ms=to_ms,
                           scene=scene)
    if got["channels"]:
        return cli_base._ok({"source": "series", **got})

    cfg = _scene_cfg(paths, scene)
    polls = (cfg.get("extra_polls") or [])
    if not polls:
        return cli_base._ok({"source": "none",
                             "text": "该场景没配补采（extra_polls），取不到这个维度",
                             "channels": []})

    # 兜底：按配置解析 capture 原始行
    try:
        from . import capture, polls as polls_mod
        rows = []
        from_ms = from_ms or 0
        to_ms = to_ms or int(__import__("time").time() * 1000)
        data = capture.read_any(paths, channel, from_ms, to_ms, 0)
        text = b"".join(chunk.get("bytes") or b"" for chunk in (data.get("chunks") or []))
        rule = polls_mod.polls_of(cfg)[0]
        for line in text.decode("utf-8", "replace").splitlines():
            fields = polls_mod.parse_line(line, rule.get("parse"))
            if fields:
                rows.append(fields)
        if not rows:
            return cli_base._ok({"source": "capture", "text": "这段时间没有可解析的补采行",
                                 "channels": []})
        table = {}
        stamp = to_ms
        for fields in rows:
            ch = str(fields.get("ch") or fields.get("channel") or "?")
            try:
                value = float(fields.get(field))
            except (TypeError, ValueError):
                continue
            table.setdefault(ch, []).append((stamp, value))
        lines = []
        channels = []
        for ch in sorted(table):
            values = table[ch]
            nums = [value for _stamp, value in values]
            delta = nums[-1] - nums[0] if len(nums) >= 2 else 0.0
            channels.append({"channel": ch, "delta": delta, "samples": len(nums),
                             "direction": series.direction(values)})
            lines.append("%s %+d（%s，%d 个样本）"
                         % (ch, int(round(delta)), series.direction(values), len(nums)))
        return cli_base._ok({"source": "capture", "channels": channels,
                             "text": "\n".join(lines)[:800], "tag": tag, "field": field})
    except Exception as exc:
        return cli_base._ok({"source": "error", "text": "算不了：%r" % (exc,)})
