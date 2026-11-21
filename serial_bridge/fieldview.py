# -*- coding: utf-8 -*-
"""把"解析结果"渲染成摘要（20:35 第 1 件）：字段结构，不是抽行。

为什么要这一步
    之前 processed 只是"按行抽样"——行少了 86%，但 AI 看到的还是原始行，
    "x 从 35 到 147、θ 一直是 -1"这种结论根本不在摘要里。压缩要真有用，
    必须先用 profile 解析成字段，再压字段。

渲染形态（一行一种报文）
    $P ×149  f1 35→147 Δ+112  f2 恒0  f3 恒-1
    $M ×150  f1 恒-1  f2 恒15  f3 -1310→-1277 Δ+33

失败必须写明
    parse=failed + reason，然后调用方回退成"抽行"（可接受，但不许假装成功）
"""
DEFAULT_BUDGET = 600


def _num(value):
    """数字尽量短：整数不带 .0，小数留 2 位。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number - round(number)) < 1e-9:
        return "%d" % int(round(number))
    return ("%.2f" % number).rstrip("0").rstrip(".")


def wrap_delta(prev, cur, wrap=None):
    """带回绕的差值：角度 1799 -> -1799 在 wrap=3600 时是 **+2**（不是 -3598）。

    wrap 为空/0 -> 普通减法（没有回绕的设备完全不受影响）。
    """
    if not wrap:
        return cur - prev
    try:
        span = abs(float(wrap))
    except (TypeError, ValueError):
        return cur - prev
    if span <= 0:
        return cur - prev
    delta = cur - prev
    if delta > span / 2.0:
        delta -= span
    elif delta < -span / 2.0:
        delta += span
    return delta


def _field_stats(values, wrap=None):
    """一列的统计：单调给"单调 a→b"，抖动给"抖 min~max（来回 N 次，σ X）"。

    对面 10:10 ④：只说"首→末"会把人骗了 —— 来回抖 37 次和单调上升
    末值可能一样，但含义完全不同。
    """
    import math

    nums = [float(v) for v in values if v is not None]
    if not nums:
        return None
    first, last = nums[0], nums[-1]
    low, high = min(nums), max(nums)
    if high - low < 1e-9:
        return "恒%s" % _num(first)
    mean = sum(nums) / len(nums)
    var = sum((value - mean) ** 2 for value in nums) / len(nums)
    sigma = math.sqrt(var)
    # 过零次数：相对均值上下穿越算一次"来回"
    crossings = 0
    side = 0
    for value in nums:
        now_side = 1 if value > mean else (-1 if value < mean else 0)
        if now_side and side and now_side != side:
            crossings += 1
        if now_side:
            side = now_side
    rising = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
    falling = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
    if rising or falling:        # 单调优先：严格上升也会"过一次均值"，不能算抖
        delta = wrap_delta(first, last, wrap) if wrap else (last - first)
        arrow = "↑" if delta > 0 else ("↓" if delta < 0 else "→")
        return "单调 %s%s%s" % (_num(first), arrow, _num(last))
    return "抖 %s~%s（来回 %d 次，σ %s）" % (
        _num(low), _num(high), crossings,
        ("%.1f" % sigma).rstrip("0").rstrip("."))


def split_fields(line):
    """一行 -> 列（兼容逗号/空格，跟 infer 的口径一致）。"""
    text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
    text = text.strip()
    if not text:
        return []
    return [part.strip() for part in (text.split(",") if "," in text else text.split())]


def _as_number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None



def template_of(line):
    """把一行里的数字归一成 #（今日单子第 3 条）。

    例：`Motor ready, temp=42C` -> `Motor ready, temp=#C`
        `tick 1000 / 1001`     -> `tick # / #`
    带符号小数一起归一（-1294 / -1294.5 都是 #），否则温度/电压这种永远合不起来。
    """
    import re as _re

    return _re.sub(r"-?\d+(?:\.\d+)?", "#", str(line or ""))


def _text_block(records, text_lines, limit=6):
    """把"文字行"（如 Motor ready, temp=42C）收成一段：每种模板留一条 + ×N。

    今日单子第 3 条：**先按模板（数字归一成 #）合并计数**，再挑前 N 种展开；
    每种给一个原文示例，免得只剩 "#" 看不懂是什么。
    """
    import re as _re

    if not text_lines:
        return "", 0, []
    patterns = []
    for item in text_lines:
        try:
            patterns.append(_re.compile(str(item)))
        except _re.error:
            continue
    if not patterns:
        return "", 0, []
    buckets = {}
    for record in records or []:
        try:
            line = (record.decode("utf-8", "replace")
                    if isinstance(record, bytes) else str(record))
        except Exception:
            continue
        line = line.strip()
        if not line:
            continue
        if not any(p.search(line) for p in patterns):
            continue
        key = template_of(line)
        slot = buckets.setdefault(key, {"times": 0, "sample": line})
        slot["times"] += 1
    if not buckets:
        return "", 0, []
    total = sum(slot["times"] for slot in buckets.values())
    kept = sorted(buckets.items(), key=lambda kv: (-kv[1]["times"], kv[0]))[:limit]
    out = ["文字行（%d 种模板 / %d 条）：" % (len(buckets), total)]
    for key, slot in kept:
        if key == slot["sample"]:
            out.append("  %s ×%d" % (key, slot["times"]))
        else:
            out.append("  %s ×%d（例：%s）" % (key, slot["times"], slot["sample"]))
    if len(buckets) > len(kept):
        out.append("  …（还有 %d 种没展开）" % (len(buckets) - len(kept)))
    return "\n".join(out), total, sorted(buckets)


def render(records, frames=None, budget=DEFAULT_BUDGET, text_lines=None):
    """把解析出的记录渲染成"按报文一行"的字段摘要。

    records: [bytes|str]（每帧一行）；frames: profile 里的 frames[]（给字段名/索引）
    返回 {"text", "tags", "frames", "reason"}
    """
    frames = frames or []
    named = {}
    for frame in frames:
        tag = str(((frame.get("match") or {}).get("tag")) or "").strip()
        if not tag:
            continue
        mapping = {int(f.get("index")): (str(f.get("name") or ("f%s" % f.get("index"))),
                                         f.get("wrap"))
                   for f in (frame.get("fields") or []) if f.get("index") is not None}
        # 分组键是去掉 $ 的（$P -> P），两种写法都登记，免得字段名对不上
        named[tag] = mapping
        named[tag.lstrip("$").upper()] = mapping
        named[tag.lstrip("$")] = mapping
    rows_all = list(records or [])
    groups = {}
    for record in rows_all:
        cols = split_fields(record)
        if len(cols) < 2:
            continue
        tag = cols[0].lstrip("$")
        groups.setdefault(tag, []).append(cols)
    text_block, text_count, text_groups = _text_block(rows_all, text_lines)
    if not groups:
        if text_count:
            return {"text": text_block, "tags": [], "frames": 0,
                    "parsed_rows": 0, "total_rows": len(rows_all),
                    "reason": "", "text_count": text_count}
        return {"text": "", "tags": [], "frames": 0,
                "reason": "没有可解析成字段的行（分隔符/字段对不上）"}
    # 有 profile 时**只认已知报文类型**：否则 "OK TELEM 1" 这种状态行会被当成
    # 一种报文（$OK ×1 f2 恒1），凭空多一条没意义的字段摘要
    if named:
        known = {tag.lstrip("$") for tag in named}
        groups = {tag: rows for tag, rows in groups.items() if tag in known}
        if not groups:
            if text_count:          # 纯文字行样本：文字段就是全部内容
                return {"text": text_block, "tags": [], "frames": 0,
                        "parsed_rows": 0, "total_rows": len(rows_all),
                        "reason": "", "text_count": text_count}
            return {"text": "", "tags": [], "frames": 0,
                    "parsed_rows": 0, "total_rows": len(rows_all),
                    "reason": "样本里没有 profile 认识的报文类型"}
    lines = []
    for tag in sorted(groups):
        rows = groups[tag]
        names = named.get(tag) or {}
        width = min(len(row) for row in rows)
        parts = []
        for index in range(1, width):
            values = [_as_number(row[index]) for row in rows]
            if all(v is None for v in values):
                continue
            label, wrap = names.get(index, ("f%d" % index, None))
            stat = _field_stats(values, wrap)
            if not stat:
                continue
            parts.append("%s %s" % (label, stat))
        if not parts:
            continue
        lines.append("$%s ×%d  %s" % (tag, len(rows), "  ".join(parts)))
    if not lines:
        return {"text": "", "tags": sorted(groups), "frames": len(groups),
                "parsed_rows": 0, "total_rows": len(rows_all),
                "reason": "字段位置都是非数值，无法生成字段摘要"}
    # 超预算就砍行（不是砍字段），保证一行里字段是完整的
    while len("\n".join(lines)) > budget and len(lines) > 1:
        lines.pop()
    text = "\n".join(lines)
    if len(text) > budget:                     # 单行也超：截断并明说
        text = text[:budget] + "…"
    parsed_rows = sum(len(v) for v in groups.values())
    if text_block:
        text = text + "\n" + text_block
    return {"text": text, "tags": sorted(list(groups) + list(text_groups)), "frames": len(groups),
            "parsed_rows": parsed_rows, "total_rows": len(rows_all), "reason": "",
            "text_count": text_count}
