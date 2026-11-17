# -*- coding: utf-8 -*-
"""统计层（任务 6）：把记录算成"能回答问题的数字"。

四条硬规矩（2026-11-17 派工表 + 对面 03:25）
    ① 缺字段不填 0、不沿用上次值 —— 分母是**真正有这个字段的帧数**
       （50 帧里 20 帧没这个字段 -> count=30，不是 50）
    ② 超出范围的**单列 outliers**，不静默剔除
    ③ 解析失败的帧不进分母（它连字段都没有）
    ④ coverage / parse_fail / log_loss / dup 分开报，不合并成一个"正常率"

duplicate / log_loss 的定义
    dup        相邻两帧原始字节完全相同（设备重发或链路回环）
    log_loss   相邻时间戳间隔 > 3 倍中位间隔（采集断了，不是设备停发）
    两者都**不计入统计**，但计数必须报出来 —— 否则"看起来数据很干净"。
"""
import math



def wrap_delta(prev, current, width=65536):
    """计数器回绕补偿（D1）：65281 -> 0 应算 +15，而不是 -65281。

    width 是计数器量程（16 位 = 65536，8 位 = 256，32 位 = 2**32）。
    只有"差值的绝对值超过半个量程"时才补偿 —— 正常跳变不会被误伤。
    """
    if prev is None or current is None:
        return None
    delta = float(current) - float(prev)
    half = float(width) / 2.0
    if delta <= -half:
        delta += float(width)
    elif delta > half:
        delta -= float(width)
    return delta


def wrap_series(values, width=65536):
    """把一串计数器的**相邻差值**都做回绕补偿，返回 [delta...]。"""
    out = []
    prev = None
    for value in values:
        if value is None:
            prev = None
            continue
        delta = wrap_delta(prev, value, width)
        if delta is not None:
            out.append(delta)
        prev = value
    return out


def _median(values):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    mid = len(ordered) // 2
    return float(ordered[mid]) if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0


def _slope(points):
    """最小二乘斜率（单位：值/毫秒）。点少于 2 个返回 0。"""
    if len(points) < 2:
        return 0.0
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom == 0:
        return 0.0
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom


def summarize(records, fields=None, ranges=None):
    """把一批记录算成统计。

    records： [{"ts": ms, "raw": bytes, "fields": {key: float|None}, "parse_fail": bool}]
    fields：  要统计的字段名（不给就取所有出现过的）
    ranges：  {key: (low, high)} —— 超出范围的单列 outliers
    返回：{"frames":n, "parsed":n, "coverage":0~1, "parse_fail":n, "dup":n,
           "log_loss":n, "fields":{key:{count,mean,min,max,delta,slope,missing,outliers}}}
    """
    rows = list(records or [])
    ranges = dict(ranges or {})
    frames = len(rows)
    parse_fail = 0
    dup = 0
    usable = []
    prev_raw = None
    for row in rows:
        if row.get("parse_fail"):
            parse_fail += 1
            prev_raw = None
            continue
        raw = row.get("raw")
        if raw is not None and raw == prev_raw:
            dup += 1                      # 相邻重复：算 dup，不进统计
            continue
        prev_raw = raw
        usable.append(row)
    # log_loss：相邻时间戳间隔 > 3 倍中位间隔
    gaps = []
    for index in range(1, len(usable)):
        try:
            gaps.append(int(usable[index].get("ts") or 0) - int(usable[index - 1].get("ts") or 0))
        except (TypeError, ValueError):
            continue
    gap_median = _median([g for g in gaps if g > 0])
    log_loss = sum(1 for g in gaps if gap_median > 0 and g > 3 * gap_median)
    out = {"frames": frames, "parsed": len(usable),
           "coverage": (len(usable) / frames) if frames else 0.0,
           "parse_fail": parse_fail, "dup": dup, "log_loss": log_loss,
           "fields": {}}
    names = list(fields or [])
    if not names:
        seen = []
        for row in usable:
            for key in (row.get("fields") or {}):
                if key not in seen:
                    seen.append(key)
        names = seen
    for key in names:
        values = []
        outliers = []
        missing = 0
        for row in usable:
            value = (row.get("fields") or {}).get(key)
            if value is None:
                missing += 1              # 缺字段：分母减少，**不补 0**
                continue
            low_high = ranges.get(key)
            if low_high:
                low, high = low_high
                if value < low or value > high:
                    outliers.append({"ts": row.get("ts"), "value": value})
                    continue
            values.append((row.get("ts"), float(value)))
        if not values:
            out["fields"][key] = {"count": 0, "mean": None, "min": None, "max": None,
                                  "delta": None, "slope": None, "missing": missing,
                                  "outliers": outliers}
            continue
        nums = [v for _, v in values]
        out["fields"][key] = {
            "count": len(nums),
            "mean": sum(nums) / len(nums),
            "min": min(nums),
            "max": max(nums),
            "delta": nums[-1] - nums[0],
            "slope": _slope(values) if len(values) > 1 else 0.0,
            "missing": missing,
            "outliers": outliers,
        }
    return out


def brief(summary, limit=3):
    """一句话人话摘要（给页面/AI 看，不用读整份 JSON）。"""
    if not summary or not summary.get("frames"):
        return "没有数据"
    parts = ["%d 帧（解析成功 %d，覆盖率 %.0f%%）"
             % (summary["frames"], summary["parsed"], summary["coverage"] * 100)]
    if summary.get("parse_fail"):
        parts.append("解析失败 %d" % summary["parse_fail"])
    if summary.get("dup"):
        parts.append("重复 %d" % summary["dup"])
    if summary.get("log_loss"):
        parts.append("断流 %d 处" % summary["log_loss"])
    shown = 0
    for key, stat in (summary.get("fields") or {}).items():
        if shown >= limit or not stat.get("count"):
            continue
        piece = "%s: n=%d 均%.2f 范围%.2f~%.2f" % (
            key, stat["count"], stat["mean"], stat["min"], stat["max"])
        if stat.get("outliers"):
            piece += "（%d 个超范围）" % len(stat["outliers"])
        parts.append(piece)
        shown += 1
    return "；".join(parts)
