# -*- coding: utf-8 -*-
"""W9：多通道计算必须分开（对面 06:35）。

规则：
  · 默认逐通道：stats 每个通道一份，每条带 channel —— 不合并
  · 指定通道：calc(target="V2.spd") 只算那一个
  · 混合必须显式：aggregate(mix={op, channels})，op 只允许 sum/avg/min/max/diff/ratio
  · 时间对齐：group_window_ms（默认 100ms）；缺样本记 missing，**不许填 0**
  · 混合时有 missing -> 拒绝并说明缺哪个通道哪个时刻
"""
GROUP_WINDOW_MS = 100
MIX_OPS = ("sum", "avg", "min", "max", "diff", "ratio")


def _error(message, hint=None):
    from .errors import BridgeError
    return BridgeError("calc", message, hint=hint or [])


def _bucket(ts, window_ms=GROUP_WINDOW_MS):
    return int(ts) // max(1, int(window_ms))


def align(series, window_ms=GROUP_WINDOW_MS):
    """{通道: [(ts, value)]} -> {桶: {通道: value}}（每桶取最后一条，缺就是缺）。"""
    buckets = {}
    for channel, rows in (series or {}).items():
        for ts, value in rows:
            buckets.setdefault(_bucket(ts, window_ms), {})[channel] = value
    return buckets


def stats(series, window_ms=GROUP_WINDOW_MS):
    """逐通道统计：每个通道一份，带 channel 字段（绝不合并）。"""
    out = []
    for channel, rows in (series or {}).items():
        values = [float(v) for _ts, v in rows if v not in (None, "")]
        if not values:
            continue
        out.append({"channel": channel, "n": len(values),
                    "last": values[-1], "min": min(values), "max": max(values),
                    "mean": sum(values) / len(values)})
    return out


def calc(series, target=None, window_ms=GROUP_WINDOW_MS):
    """指定通道算统计；target 形如 "V2.spd"（只取通道 V2）。"""
    if not target:
        raise _error("calc 要给 target（例如 V2.spd）；要多通道请用 stats 或 aggregate")
    channel = str(target).split(".")[0]
    picked = {channel: (series or {}).get(channel) or []}
    if not picked[channel]:
        raise _error("没有通道 %s 的数据" % channel, list((series or {}).keys()))
    return stats(picked, window_ms)[0]


def aggregate(series, mix, window_ms=GROUP_WINDOW_MS):
    """显式混合：mix={"op": "sum", "channels": ["V1","V2"]}。"""
    op = str((mix or {}).get("op") or "").strip()
    channels = [str(c) for c in (mix or {}).get("channels") or []]
    if op not in MIX_OPS:
        raise _error("mix.op「%s」不在允许词表里（可选：%s）" % (op, " / ".join(MIX_OPS)))
    if op == "diff" and len(channels) != 2:
        raise _error("diff 只接受两个通道（收到 %d 个：%s）"
                     % (len(channels), "、".join(channels)))
    if op == "ratio" and len(channels) != 2:
        raise _error("ratio 只接受两个通道（收到 %d 个）" % len(channels))
    if not channels:
        raise _error("mix.channels 不能为空")

    buckets = align(series, window_ms)
    rows = []
    missing = []
    for bucket in sorted(buckets):
        cell = buckets[bucket]
        absent = [c for c in channels if c not in cell]
        if absent:
            missing.append({"bucket": bucket, "missing": absent})
            continue
        values = [float(cell[c]) for c in channels]
        if op == "sum":
            value = sum(values)
        elif op == "avg":
            value = sum(values) / len(values)
        elif op == "min":
            value = min(values)
        elif op == "max":
            value = max(values)
        elif op == "diff":
            value = values[0] - values[1]
        else:
            value = (values[0] / values[1]) if values[1] else None
        rows.append({"bucket": bucket, "value": value, "channels": channels})
    if missing:
        first = missing[0]
        raise _error("混合被拒绝：%d 个窗口缺样本（例如窗口 %d 缺 %s）—— 不填 0"
                     % (len(missing), first["bucket"], "、".join(first["missing"])))
    label = "混合(%s)" % ("%s%s%s" % (channels[0], {"sum": "+", "avg": "&", "diff": "-",
                                                   "ratio": "/"}.get(op, ","), channels[1])
                          if len(channels) == 2 else "+".join(channels))
    return {"op": op, "channels": channels, "label": label, "n": len(rows), "rows": rows}


# ── N10 后半：算子接入（按 type 限定）──────────────────
OPS_BY_TYPE = {
    "state": ("last", "eq", "changed"),
    "flags": ("last", "bits", "bit", "changed"),
    "error_code": ("last", "eq", "changed"),
}
NUMERIC_EXTRAS = ("duty", "freq", "frame_loss_rate", "jitter", "debounce", "fixed")


def allowed_ops(type_name):
    """这个 type 允许哪些算子（数值型才有 duty/freq/jitter 这些）。"""
    name = str(type_name or "raw")
    if name in OPS_BY_TYPE:
        return list(OPS_BY_TYPE[name])
    return ["last", "min", "max", "mean", "delta", "rate"] + list(NUMERIC_EXTRAS)


def _error_op(type_name, op):
    raise _error("type=%s 不支持 %s()（可用：%s）"
                 % (type_name, op, " / ".join(allowed_ops(type_name))))


def compute(series, op, type_name="raw", detail="verdict", threshold=0.5,
            expected=None, stable=3, scale=1.0):
    """按 type 限定跑一个算子；默认 detail=verdict 时**不返回算子结果**。"""
    name = str(type_name or "raw")
    if op not in allowed_ops(name):
        _error_op(name, op)
    if str(detail or "verdict") != "full":
        return {"skipped": True, "reason": "detail=verdict 不算算子（要 full 或显式 calc）"}

    from . import ops

    values, stamps = [], []
    for channel, rows in (series or {}).items():
        for ts, value in rows:
            values.append(value)
            stamps.append(ts)
    if op == "duty":
        return {"op": op, "value": ops.duty(values, threshold)}
    if op == "freq":
        return {"op": op, "value": ops.freq(stamps)}
    if op == "frame_loss_rate":
        return {"op": op, "value": ops.frame_loss_rate(expected or len(values), len(values))}
    if op == "jitter":
        return {"op": op, "value": ops.jitter(values)}
    if op == "debounce":
        return {"op": op, "value": ops.debounce(values, stable)}
    if op == "fixed":
        return {"op": op, "value": [ops.fixed(value, scale) for value in values[:20]]}
    return {"op": op, "value": None, "note": "这个算子由 typerender 处理"}
