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
    from .swallow import swallow

    channel = str(getattr(args, "channel", "") or "").strip()
    scene = str(getattr(args, "scene", "") or "").strip()
    tag = str(getattr(args, "tag", "") or "").strip()
    field = str(getattr(args, "field", "") or "total").strip()
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)

    got = series.summarize(paths, tag=tag, field=field, from_ms=from_ms, to_ms=to_ms,
                           scene=scene)

    def _only(result):
        """按 --channel 过滤通道（不改数据，只减输出）。"""
        if not channel:
            return result
        want = channel.upper().lstrip("CH")
        kept = [ch for ch in (result.get("channels") or [])
                if str(ch.get("channel") or "").upper().lstrip("CH") == want]
        out = dict(result)
        out["channels"] = kept
        lines = []
        for ch in kept:
            lines.append("%s %+d（%s，%d 个样本）"
                         % (ch.get("channel"), int(round(ch.get("delta") or 0)),
                            ch.get("direction") or "", int(ch.get("samples") or 0)))
        out["text"] = "\n".join(lines)[:800]
        return out


    def _thin(result):
        """样本太少/跨度太短（说明补采还没把这段采完）。"""
        channels = result.get("channels") or []
        if not channels:
            return True
        few = any(int(ch.get("samples") or 0) < 3 for ch in channels)
        try:
            spans = [int(ch.get("to") or 0) - int(ch.get("from") or 0) for ch in channels]
            narrow = min(spans) < 1000 if spans else True
        except (TypeError, ValueError):
            narrow = False
        return few or narrow

    if got["channels"] and not _thin(got):
        _only(got)
        return cli_base._ok({"source": "series",
                             "window": {"from": from_ms, "to": to_ms},
                             **got})

    # B47：刚转完就问时，补采可能还没把这段落进 series —— 窗口自动往前扩（最多 3 个周期）
    if from_ms:
        try:
            _cfg = _scene_cfg(paths, scene)
            _polls = _cfg.get("extra_polls") or []
            _every = int((_polls[0].get("every_ms") if _polls else 1000) or 1000)
            _period = max(500, _every)
            _best = None
            _moved = 0
            for _step in range(1, 4):
                _moved = _period * _step
                widened = series.summarize(paths, tag=tag, field=field,
                                           from_ms=max(0, from_ms - _moved), to_ms=to_ms,
                                           scene=scene)
                _best = widened
                if widened["channels"] and not _thin(_only(widened)):
                    widened["note"] = ("窗口内样本太少（补采还没采完这段），已自动前移 %dms 再算"
                                       % _moved)
                    _samples = sum(int(ch.get("samples") or 0)
                                   for ch in widened.get("channels") or [])
                    return cli_base._ok({"source": "series",
                                         "window": {"from": max(0, from_ms - _moved),
                                                    "to": to_ms, "samples": _samples},
                                         "auto_widen_ms": _moved,
                                         **_only(widened)})
            if _best is not None and _best.get("channels"):
                _samples = sum(int(ch.get("samples") or 0)
                               for ch in _best.get("channels") or [])
                _best["note"] = ("这段数据还没采完（样本 %d，已前移 %dms）"
                                 % (_samples, _moved))
                return cli_base._ok({"source": "series",
                                     "window": {"from": max(0, from_ms - _moved),
                                                "to": to_ms, "samples": _samples},
                                     "auto_widen_ms": _moved,
                                     **_only(_best)})
        except Exception as exc:
            swallow("cli_calc.py:b47-widen", exc)

    cfg = _scene_cfg(paths, scene)
    if not channel:
        channel = str(cfg.get("com") or "") or str(cfg.get("match") or "")
    polls = (cfg.get("extra_polls") or [])
    if not polls:
        return cli_base._ok({"source": "none",
                             "text": "该场景没配补采（extra_polls），取不到这个维度",
                             "channels": []})

    # 兜底：按配置解析 capture 原始行（带"扫到多少 / 匹配多少 / 用的正则"）
    try:
        from . import capture, polls as polls_mod
        from_ms = from_ms or 0
        to_ms = to_ms or int(__import__("time").time() * 1000)
        _poll_cfg = cfg.get("extra_polls") or []
        _period = max(500, int((_poll_cfg[0].get("every_ms") if _poll_cfg else 1000) or 1000))
        _auto_widen = 0
        rows = []
        detail = {}
        for _step in range(0, 4):
            _shift = _period * _step
            _from = max(0, from_ms - _shift) if _step else from_ms
            data = capture.read_any(paths, channel, _from, to_ms, 0)
            chunks = data.get("chunks") or []
            text = b"".join(chunk.get("bytes") or b"" for chunk in chunks)
            lines = text.decode("utf-8", "replace").splitlines()
            rule = polls_mod.polls_of(cfg)[0]
            pattern = (rule.get("parse") or {}).get("regex")
            matched = 0
            rows = []
            for line in lines:
                fields = polls_mod.parse_line(line, rule.get("parse"))
                if fields:
                    rows.append(fields)
                    matched += 1
            if rows:
                from_ms = _from
                _auto_widen = _shift
                break
        detail = {"channel": channel, "scanned": len(lines), "matched": matched,
                  "regex": pattern.pattern if pattern else "(没配 parse.pattern)",
                  "samples": [line[:60] for line in lines[:3]]}
        if not rows:
            return cli_base._ok({"source": "capture", "channels": [], "detail": detail,
                                 "window": {"from": from_ms, "to": to_ms, "samples": 0},
                                 "auto_widen_ms": 0,
                                 "note": "窗口内没有匹配样本（扫到 %d 行），这段数据可能还没采完"
                                         % len(lines),
                                 "text": "窗口内扫到 %d 行、匹配 0 行（正则 %s）—— 是没数据还是规则不对，看 detail"
                                         % (len(lines), detail["regex"])})
        table = {}
        stamp = to_ms
        for fields in rows:
            ch = str(fields.get("ch") or fields.get("channel") or "?")
            try:
                value = float(fields.get(field))
            except (TypeError, ValueError):
                continue
            table.setdefault(ch, []).append((stamp, value))
        lines_out = []
        channels = []
        for ch in sorted(table):
            values = table[ch]
            nums = [value for _stamp, value in values]
            delta = nums[-1] - nums[0] if len(nums) >= 2 else 0.0
            gaps = sorted(values[i + 1][0] - values[i][0]
                          for i in range(len(values) - 1))
            mid = gaps[len(gaps) // 2] if gaps else 0
            p95 = gaps[min(len(gaps) - 1, int(len(gaps) * 0.95))] if gaps else 0
            channels.append({"channel": ch, "delta": delta, "samples": len(nums),
                             "direction": series.direction(values),
                             "resolution_ms": round(float(mid), 1),
                             "uneven_ratio": round(float(p95) / mid, 2) if mid else None,
                             "coverage_ms": int(values[-1][0] - values[0][0])})
            lines_out.append("%s %+d（%s，%d 个样本）"
                             % (ch, int(round(delta)), series.direction(values), len(nums)))
        return cli_base._ok({"source": "capture", "channels": channels, "detail": detail,
                             "text": "\n".join(lines_out)[:800], "tag": tag, "field": field})
    except Exception as exc:
        return cli_base._ok({"source": "error", "text": "算不了：%r" % (exc,)})
