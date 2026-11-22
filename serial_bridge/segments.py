# -*- coding: utf-8 -*-
"""P4：段摘要（1000 行 / 5 分钟一段）。

回答的问题只有一个：**"这一段时间有没有异常"**，且要能在不看原始字节的情况下回答。

每段输出（一行，尽量短）：
  <起始时间> 行数/字节  tags  P: tick 1000→1300 Δ300 | val -1 平  错 0  源 active
  · 字段趋势：数值列给"起→止 Δ"或"平/抖"
  · 错误数：ERROR/FAIL/FAULT/NAK/错误/失败
  · 源：active（我们问的）/ passive（设备自己吐的）/ mixed

为什么是 1000 行 / 5 分钟：1000 行是"人一次能扫完"的量；5 分钟是"一小时 12 段、
一屏能放"的粒度（对面 12:55 的判据是空闲一小时约 36 段 / <20KB，段长可调）。
"""
import io
import re
import time

DENSE_LINES = 200
HIGH_LPS = 12.0
JUMP_ABS = 10000.0
DENSE_PER_HOUR = 30
SEG_MS = 300000
MAX_LINES = 1000
ERROR_WORDS = re.compile(r"error|fail|fault|nak|错误|失败", re.IGNORECASE)
TAG_LINE = re.compile(r"^\$([A-Za-z][A-Za-z0-9]{0,7})[,;\t ]")


def _hms(ms):
    return time.strftime("%H:%M:%S", time.localtime(int(ms) / 1000.0))


def _trend(values, wrap=None):
    """一串数字 -> "起→止 Δn" 或 "平" / "抖"。

    只给三个事实：起、止、是否单调；不做统计学的花样（人看摘要要的是"变没变"）。
    """
    nums = [v for v in values if v is not None]
    if not nums:
        return ""
    if len(set(nums)) == 1:
        return "平 %s" % (("%g" % nums[0]) if nums[0] != int(nums[0]) else "%d" % nums[0])
    first, last = nums[0], nums[-1]
    from .fieldview import wrap_delta
    delta = wrap_delta(first, last, wrap) if wrap else (last - first)
    rising = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
    falling = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
    arrow = "↑" if rising and delta > 0 else ("↓" if falling and delta < 0 else "~")
    return "%g→%g %s%g" % (first, last, arrow, delta)


def _num(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None



def _seq_missed(values):
    """丢了几帧：按"步长相对中位数的倍数"算（兼容 tick 类计数器）。

    · 中位数 <= 100 才算"像计数器/tick"（否则当时间列/随机值，忽略）
    · 步长 1.5~4 倍中位数 -> 丢 round(step/median)-1 帧
    · 超过 4 倍 -> 重启/长时间静默/换段，不计（避免把 tick 大跳当丢几千帧）
    """
    nums = [int(v) for v in values if v is not None and float(v).is_integer()]
    if len(nums) < 6:
        return 0
    steps = [nums[i + 1] - nums[i] for i in range(len(nums) - 1)]
    steps = [step for step in steps if step > 0]
    if len(steps) < 5:
        return 0
    ordered = sorted(steps)
    median = ordered[len(ordered) // 2]
    if median < 3 or median > 100:
        # 步长 1~2：高频遥测的抖动和丢帧分不开，宁可不说（免得误报）
        return 0
    missed = 0
    for step in steps:
        ratio = step / float(median)
        if 1.5 <= ratio <= 4.0:
            missed += max(1, int(round(ratio)) - 1)
    if missed > 0.3 * len(nums):
        return 0                      # 丢这么多不是"丢帧"，是换段/重启
    return missed


def _interval_anomaly(stamps):
    """块间隔：中位数与最大值，最大 > 2 倍中位数 -> (median, max) 否则 None。"""
    if len(stamps) < 10:
        return None
    gaps = sorted(stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1))
    gaps = [gap for gap in gaps if gap > 0]
    if len(gaps) < 4:
        return None
    median = gaps[len(gaps) // 2]
    worst = gaps[-1]
    if median and worst > 2 * median:
        return (median, worst)
    return None


def _dense_reason(info, seconds):
    """这一段为什么值得加密（返回原因串；空串 = 平静）。"""
    reasons = []
    if int(info.get("errors") or 0) > 0:
        reasons.append("错误词 %d 次" % int(info["errors"]))
    lps = (info.get("lines") or 0) / float(seconds or 1)
    if lps > HIGH_LPS:
        reasons.append("高频 %.0f 行/秒" % lps)
    text = str(info.get("text") or "")
    import re
    jumps = [abs(float(value)) for value in
             re.findall(r"[~\u2191\u2193]\s*(-?\d+(?:\.\d+)?)", text)]
    if jumps and max(jumps) > JUMP_ABS:
        reasons.append("字段跳变 %.0f" % max(jumps))
    if int(info.get("missed") or 0) > 0:
        reasons.append("帧丢失 %d" % int(info["missed"]))
    anomaly = info.get("interval") or None
    if anomaly:
        reasons.append("帧间隔异常 %dms→%dms" % (int(anomaly[0]), int(anomaly[1])))
    return "；".join(reasons)


def _dense_quota_left(runtime_root, channel, t0_ms, dense_used=0):
    """这个小时还能加密几段（默认 30）。"""
    return max(0, DENSE_PER_HOUR - int(dense_used or 0))


    try:
        return float(text)
    except (TypeError, ValueError):
        return None


E_LINE = re.compile(r"^E(\d)\s+raw=(-?\d+)\s+total=(-?\d+)\s+spd=(-?\d+)\s*$")


def normalize_e_lines(lines):
    """补采行 "E1 raw=… total=… spd=…" -> "$E1,raw,total,spd"（段摘要按通道分组）。"""
    out = []
    for line in lines or []:
        text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
        hit = E_LINE.match(text.strip())
        out.append("$E%s,%s,%s,%s" % hit.groups() if hit else text)
    return out


def summarize_segment(lines, source="active", wraps=None):
    """把一段的行集合成一行摘要（lines 是 str 列表）。"""
    lines = normalize_e_lines(lines)
    tags = {}
    texts = {}
    errors = 0
    for line in lines:
        text = line.strip()
        if not text:
            continue
        errors += len(ERROR_WORDS.findall(text))
        match = TAG_LINE.match(text)
        if not match:
            # 认不出的行**不造标签**（"OK TELEM 1" 不是 $OK 报文）；
            # 按模板合并成 text 一类，样例留原文
            from .fieldview import template_of
            key = template_of(text)
            slot = texts.setdefault(key, {"times": 0, "sample": text})
            slot["times"] += 1
            continue
        tag = "$" + match.group(1)
        cols = re.split(r"[,;\t ]+", text)
        tags.setdefault(tag, {"rows": 0, "cols": []})
        slot = tags[tag]
        slot["rows"] += 1
        for index, cell in enumerate(cols[1:], start=1):
            value = _num(cell)
            if value is None:
                continue
            while len(slot["cols"]) < index:
                slot["cols"].append([])
            slot["cols"][index - 1].append(value)
    parts = []
    wraps = wraps or {}
    for tag in sorted(tags):
        slot = tags[tag]
        tag_wraps = wraps.get(tag) or wraps.get(tag.lstrip("$")) or {}
        # N1（对面 11:40）：段摘要也用抖动指标（抖 X~Y（来回 N 次，σ Z）/ 单调 a↑b）
        from .fieldview import _field_stats as _fs
        trends = [_fs(col, tag_wraps.get(index + 1))
                  for index, col in enumerate(slot["cols"])]
        trends = [item for item in trends if item and not item.startswith("平")][:3]
        if not trends:
            trends = [item for item in (_trend(col) for col in slot["cols"]) if item][:2]
        parts.append("%s×%d %s" % (tag, slot["rows"], " / ".join(trends) or "无数值"))
    for key in sorted(texts)[:2]:
        slot = texts[key]
        sample = slot["sample"] if len(slot["sample"]) <= 40 else slot["sample"][:40] + "…"
        parts.append("text×%d \"%s\"" % (slot["times"], sample))
    missed = 0
    for slot in tags.values():
        if slot["cols"]:
            missed = max(missed, _seq_missed(slot["cols"][0]))
    return {"lines": len(lines), "errors": errors, "source": source,
            "tags": tags, "texts": texts, "missed": missed,
            "text": "；".join(parts)}


def wraps_from(frames):
    """profile frames -> {tag: {index: wrap}}（角度类字段的回绕量）。"""
    out = {}
    for frame in frames or []:
        tag = str((frame.get("match") or {}).get("tag") or "").strip()
        if not tag:
            continue
        mapping = {}
        for field in frame.get("fields") or []:
            if field.get("index") is not None and field.get("wrap"):
                mapping[int(field["index"])] = field["wrap"]
        if mapping:
            out[tag] = mapping
            out[tag.lstrip("$")] = mapping
    return out


def build(paths, channel, from_ms=0, to_ms=0, seg_ms=SEG_MS, max_lines=MAX_LINES,
          frames=None):
    """按段汇总，返回 {segments[], counts, bytes_estimate}。"""
    from . import capture

    want = max(60000, int(seg_ms or SEG_MS))
    got = capture.read_any(paths, channel, from_ms, to_ms, 0, include_passive=True)
    chunks = got.get("chunks") or []
    if not chunks:
        return {"channel": channel, "seg_ms": want, "segments": [],
                "note": "这段时间没有数据（可用 silence 看是没数据还是让口了）",
                "counts": {"segments": 0}}
    # 先按段分桶（被动段只贡献 source 标记，不重复算字节）
    buckets = {}
    for chunk in chunks:
        ts_ms = int(chunk.get("ts_ms") or 0)
        key = ts_ms // want
        slot = buckets.setdefault(key, {"t0": key * want, "chunks": [],
                                        "sources": set()})
        source = str(chunk.get("source") or "active")
        slot["sources"].add("passive" if source == "passive" else "active")
        if source != "passive":
            slot["chunks"].append(chunk)
    out = []
    dense_count = [0]
    for key in sorted(buckets):
        slot = buckets[key]
        lines = []
        for chunk in slot["chunks"]:
            text = (chunk.get("bytes") or b"").decode("utf-8", "replace")
            lines += [item for item in re.split(r"\r?\n", text) if item.strip()]
        raw_lines = len(lines)
        sampled = False
        if raw_lines > max_lines:
            # 段内等距取样（保留首尾，中间均匀抽）—— 段的时间标签不能因为"行多"而变
            step = raw_lines / float(max_lines)
            lines = [lines[min(raw_lines - 1, int(i * step))] for i in range(max_lines)]
            sampled = True
        info = summarize_segment(lines, source=_source_of(slot["sources"]),
                                 wraps=wraps_from(frames))
        info["t0"] = slot["t0"]
        info["t1"] = slot["t0"] + want
        info["label"] = _hms(slot["t0"])
        info["bytes"] = sum(len((c.get("bytes") or b"")) for c in slot["chunks"])
        info["raw_lines"] = raw_lines
        info["sampled"] = sampled
        info["interval"] = _interval_anomaly(sorted(int(c.get("ts_ms") or 0)
                                                   for c in slot["chunks"]))
        # P5：不对劲就加密成 200 行一段（并写明为什么），平静时不加密
        seconds = max(1.0, (info["t1"] - info["t0"]) / 1000.0)
        why = _dense_reason(info, seconds)
        if why:
            if dense_count[0] < DENSE_PER_HOUR:
                step = DENSE_LINES
                idx = 0
                for start in range(0, max(1, raw_lines), step):
                    piece = lines[start:start + step] if sampled else lines[start:start + step]
                    if not piece:
                        continue
                    sub = summarize_segment(piece, source=info["source"])
                    sub["t0"] = info["t0"] + int(idx * step * seconds * 1000 / max(1, raw_lines))
                    sub["t1"] = info["t1"]
                    sub["label"] = _hms(sub["t0"])
                    sub["bytes"] = 0
                    sub["raw_lines"] = len(piece)
                    sub["sampled"] = False
                    sub["dense"] = True
                    sub["why"] = why
                    out.append(sub)
                    dense_count[0] += 1
                    idx += 1
                continue
            info["dense_capped"] = True
            info["why"] = why
        out.append(info)
    total_bytes = sum(item["bytes"] for item in out)
    try:
        from . import bounds as _bounds
        _scope = _bounds.describe({"runtime_root": str(paths.get("runtime_root") or "")},
                                  "")
    except Exception:
        _scope = {}
    return {"channel": channel, "seg_ms": want, "segments": out,
            **({"includes": _scope.get("includes"),
                "excludes": _scope.get("excludes")} if _scope else {}),
            "counts": {"segments": len(out),
                       "lines": sum(item["lines"] for item in out),
                       "errors": sum(item["errors"] for item in out),
                       "bytes": total_bytes,
                       "verdict": ("有异常"
                                   if any(i["errors"] or i.get("dense") for i in out)
                                   else "没有异常")}}


def _source_of(sources):
    if sources == {"active", "passive"}:
        return "mixed"
    return "passive" if "passive" in sources else "active"


def render(data, limit=0):
    """把段摘要渲染成多行文本（每段一行，便于"扫一眼看有没有异常"）。"""
    segments = data.get("segments") or []
    if limit:
        segments = segments[-int(limit):]
    out = []
    for item in segments:
        head = "%s %4d行" % (item.get("label") or "?", item.get("lines") or 0)
        if item.get("dense"):
            head += "〔加密：%s〕" % (item.get("why") or "")
        if item.get("dense_capped"):
            head += "〔已到每小时上限，保持普通段：%s〕" % (item.get("why") or "")
        if item.get("sampled"):
            head += "（原 %d 行，等距取样）" % (item.get("raw_lines") or 0)
        out.append("%s %s 错%d %s" % (head, item.get("text") or "无数值",
                                      item.get("errors") or 0,
                                      item.get("source") or "?"))
    return "\n".join(out)
