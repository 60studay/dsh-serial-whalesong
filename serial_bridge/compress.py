# -*- coding: utf-8 -*-
"""压缩层（任务 8）：把一段采样压成"一眼看懂"的几行。

为什么不能只给统计数字
    统计（min/max/均值）回答不了"它是怎么变的"：同样 min/max 的两段数据，
    一段是平滑上升、一段是中间跳了一次。所以这里给**分段 + 火花线 + 形态标签**。

三条规则（对面 2026-11-16 21:25）
    ① 输出 ≤600 字符，且必须含 min / max / Δ / spark
    ② 压缩态（compressed）下**不许 passthrough**：哪怕只有 500 B/s 也要走压缩
       —— 500 B/s × 6 秒 = 3000 字节，塞进上下文是纯浪费
    ③ 段太多时只留"变化最大的几段"，其余进 omitted（省略要报数）

分段依据：时间间隔 > gap_ms（默认 1500ms）就切一段；这既是"断流"也是"两件事"的分界。
"""
SPARK = "▁▂▃▄▅▆▇█"
DEFAULT_GAP_MS = 1500
DEFAULT_BUDGET = 600
MAX_SEGMENTS_SHOWN = 3


def sparkline(values, width=20):
    """把一串数映射成火花线（等分 8 档）。"""
    nums = [float(v) for v in values if v is not None]
    if not nums:
        return ""
    if len(nums) > width:
        step = len(nums) / float(width)
        nums = [nums[int(i * step)] for i in range(width)]
    low, high = min(nums), max(nums)
    if high - low < 1e-9:
        return SPARK[3] * len(nums)
    out = []
    for value in nums:
        index = int((value - low) / (high - low) * (len(SPARK) - 1))
        out.append(SPARK[max(0, min(len(SPARK) - 1, index))])
    return "".join(out)


def shape_label(values):
    """形态标签：升 / 降 / 平 / 抖 / 跳。"""
    nums = [float(v) for v in values if v is not None]
    if len(nums) < 2:
        return "单点"
    delta = nums[-1] - nums[0]
    span = max(nums) - min(nums)
    if span < 1e-9:
        return "平"
    ratio = abs(delta) / span
    if ratio > 0.85:
        return "升" if delta > 0 else "降"
    if ratio < 0.15:
        return "抖"
    return "跳"


def segment(series, gap_ms=DEFAULT_GAP_MS):
    """按时间间隔切段。series = [(ts_ms, value)]"""
    rows = [(int(ts), value) for ts, value in (series or []) if value is not None]
    segments = []
    current = []
    for item in rows:
        if current and item[0] - current[-1][0] > gap_ms:
            segments.append(current)
            current = []
        current.append(item)
    if current:
        segments.append(current)
    return segments


def _seg_brief(items):
    values = [v for _, v in items]
    return {
        "n": len(values),
        "min": min(values),
        "max": max(values),
        "first": values[0],
        "last": values[-1],
        "delta": values[-1] - values[0],
        "shape": shape_label(values),
        "spark": sparkline(values),
        "t0": items[0][0],
        "t1": items[-1][0],
    }


def compress(series, span_ms=0, byte_rate=0.0, budget=DEFAULT_BUDGET,
             gap_ms=DEFAULT_GAP_MS, label="series"):
    """把一段采样压成文本。返回 {text, segments, omitted, spans, mode}。"""
    segments = segment(series, gap_ms)
    briefs = [_seg_brief(seg) for seg in segments]
    # 变化大的段优先展示
    briefs.sort(key=lambda b: -(abs(b["delta"]) + (b["max"] - b["min"])))
    shown = briefs[:MAX_SEGMENTS_SHOWN]
    omitted = {"segments": max(0, len(briefs) - len(shown))}
    total_points = sum(b["n"] for b in briefs)
    head = "%s %.1fs %d段/%d点" % (label, (span_ms or 0) / 1000.0, len(briefs), total_points)
    if byte_rate:
        head += " %.0fB/s" % byte_rate
    lines = [head]
    for brief in shown:
        lines.append("%s %.0f→%.0f Δ%+.0f min%.0f max%.0f %s %s" % (
            brief["shape"], brief["first"], brief["last"], brief["delta"],
            brief["min"], brief["max"], brief["spark"], ""))
        lines[-1] = lines[-1].rstrip()
    # 段间的"断流"要显式说出来
    gaps = []
    for index in range(1, len(segments)):
        gap = segments[index][0][0] - segments[index - 1][-1][0]
        if gap > 0:
            gaps.append(gap)
    if gaps:
        lines.append("断流 %d 处（最长 %.1fs）" % (len(gaps), max(gaps) / 1000.0))
        omitted["gaps"] = len(gaps)
    text = "\n".join(lines)
    if len(text) > budget:
        # 超预算：砍段（不是砍字段），并把砍掉的段数报进 omitted
        while len(lines) > 2 and len("\n".join(lines)) > budget:
            dropped = lines.pop()
            if dropped.startswith("断流"):
                omitted.pop("gaps", None)
            else:
                omitted["segments"] = omitted.get("segments", 0) + 1
        text = "\n".join(lines)
    return {
        "text": text,
        "segments": shown,
        "omitted": omitted,
        "spans": {"points": total_points, "segments": len(briefs),
                  "span_ms": int(span_ms or 0), "byte_rate": float(byte_rate or 0)},
        "mode": "compressed",
    }
