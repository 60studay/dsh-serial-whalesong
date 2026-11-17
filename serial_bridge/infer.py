# -*- coding: utf-8 -*-
"""自动推断（任务 11）：从一段原始字节猜出"它大概是怎么分帧的"。

为什么值得做
    profile 是手写的，写错一个字段整条链路都歪（半包/粘连/CRC 全对不上）。
    先给一个"猜测 + 依据"，人只要确认或否定，比从白纸开始快得多。

输出（不猜就明说，绝不硬给）
    {"mode": "lines" | "fixed" | "header" | "raw",
     "sep": bytes|None, "size": int|None, "header": bytes|None,
     "confidence": 0..1, "reason": "为什么不猜/为什么这么猜",
     "positions": {"constant": [偏移...], "changing": [...]}}

三个证据
    ① 可打印率 + 换行频率  -> 文本行协议
    ② 某个 1~2 字节标记的**间隔是否稳定** -> 帧头（稳定=定界成功）
    ③ 定长：同偏移字节的重复率高 -> 周期性帧
"""
PRINTABLE = set(range(0x20, 0x7F)) | {0x09, 0x0A, 0x0D}


def _printable_ratio(data):
    if not data:
        return 0.0
    return sum(1 for b in data if b in PRINTABLE) / float(len(data))


def _pick_sep(data):
    for sep in (b"\r\n", b"\n", b"\r"):
        if data.count(sep) >= 3:
            return sep
    return None


def _header_candidates(data):
    """找出"像帧头"的 1~2 字节标记：出现 >=3 次、间隔稳定。"""
    found = []
    for width in (1, 2):
        seen = {}
        for index in range(0, len(data) - width):
            key = bytes(data[index:index + width])
            seen.setdefault(key, []).append(index)
        for key, places in seen.items():
            if len(places) < 3:
                continue
            gaps = [places[i] - places[i - 1] for i in range(1, len(places))]
            if not gaps:
                continue
            mean = sum(gaps) / float(len(gaps))
            if mean < 3:
                continue
            spread = max(gaps) - min(gaps)
            if spread <= max(2, mean * 0.15):
                found.append((len(places), width, key, mean, spread))
    # 出现次数多的优先；次数相同时**宽度大的优先**（AA55 比 AA 更像帧头）。
    # 另外：含 0x00 / 换行的标记降级 —— 那是填充和断行，不是帧头（实测 ③ 会把
    # "03 00" 当成帧头）。只有在没有别的候选时才回退到它们。
    clean = [item for item in found if b"\x00" not in item[2] and item[2] not in (b"\n", b"\r")]
    if clean:
        found = clean
    found.sort(key=lambda item: (-item[0], -item[1]))
    return found


def _period_of(data, limit=64):
    """找"同偏移重复"的最小周期（定长帧的迹象）。"""
    best = None
    for size in range(2, limit + 1):
        if len(data) < size * 3:
            break
        same = 0
        total = 0
        for offset in range(0, len(data) - size, size):
            total += 1
            if data[offset] == data[offset + size]:
                same += 1
        if total >= 3 and same / float(total) >= 0.9:
            best = size
            break
    return best


def _fields_positions(lines):
    """lines 模式下按**字段序号**统计（不是字节偏移）。

    2026-11-17 17:30 对面指出的语义错误：`$P,35,0,-1` 的 changing=[0..6] 是
    "字节偏移在变"，拿它去生成 profile 会把字节偏移当字段位置，规则直接写歪。
    现在：按分隔符切列，报第几列恒定/在变；第 0 列是标签（$P/CH1…），跳过但单独标出来。
    """
    rows = []
    sep = "," if any(b"," in line for line in lines) else None
    for line in lines:
        text = line.decode("utf-8", "replace").strip()
        if not text:
            continue
        parts = text.split(sep) if sep else text.split()
        rows.append([p.strip() for p in parts])
    if not rows:
        return {"mode": "fields", "constant": [], "changing": [], "tag_column": None}
    # 混着 "OK VER ..." 这种没有分隔符的行时，min() 会把列数压成 1 —— 用**最常见列数**
    # （真实设备就是 CSV 遥测 + 少量状态行混在一起）
    counts = {}
    for row in rows:
        counts[len(row)] = counts.get(len(row), 0) + 1
    width = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
    rows = [row for row in rows if len(row) == width]
    # 一条流里常混着多种报文（$P / $M）。按第 0 列分组，各算各的 ——
    # 混在一起算会得出"所有列都在变"，等于没信息（真机就是这样）。
    groups = {}
    for row in rows:
        groups.setdefault(row[0], []).append(row)
    main_tag, main_rows = max(groups.items(), key=lambda item: len(item[1]))
    constant, changing = [], []
    for index in range(1, width):          # 跳过第 0 列（标签）
        if len({row[index] for row in main_rows}) == 1:
            constant.append(index)
        else:
            changing.append(index)
    per_tag = {}
    for tag, group in groups.items():
        per_tag[tag] = {
            "count": len(group),
            "changing": [i for i in range(1, width) if len({r[i] for r in group}) > 1],
            "constant": [i for i in range(1, width) if len({r[i] for r in group}) == 1],
            "samples": [r for r in group[:1]],
        }
    return {"mode": "fields", "constant": constant, "changing": changing,
            "columns": width, "tag_column": 0, "tag": main_tag, "tags": per_tag}


def _positions(frames):
    """逐偏移统计"这一位是否恒定"（帧头是常定的，数据位会变）。"""
    if not frames:
        return {"constant": [], "changing": []}
    width = min(len(f) for f in frames)
    if width <= 0:
        return {"constant": [], "changing": []}
    constant, changing = [], []
    for offset in range(width):
        values = {f[offset] for f in frames}
        (constant if len(values) == 1 else changing).append(offset)
    return {"constant": constant, "changing": changing}


def infer(data):
    """推断分帧方式。返回结构见模块说明。"""
    data = bytes(data or b"")
    out = {"mode": "raw", "sep": None, "size": None, "header": None,
           "confidence": 0.0, "reason": "样本太少，不做推断",
           "positions": {"constant": [], "changing": []}}
    if len(data) < 8:
        return out

    # ① 文本行
    ratio = _printable_ratio(data)
    sep = _pick_sep(data)
    if sep and ratio >= 0.9:
        lines = [line for line in data.split(sep) if line]
        lengths = [len(line) for line in lines] or [0]
        steady = (max(lengths) - min(lengths)) <= max(8, int(sum(lengths) / len(lengths) * 0.5))
        return {"mode": "lines", "sep": sep, "size": None, "header": None,
                "confidence": 0.9 if steady else 0.75,
                "reason": "可打印率 %.0f%%，%s 出现 %d 次，行数 %d"
                          % (ratio * 100, sep, data.count(sep), len(lines)),
                "positions": _fields_positions(lines)}

    # ② 帧头（间隔稳定）
    headers = _header_candidates(data)
    if headers:
        count, width, key, mean, spread = headers[0]
        confidence = 0.8 if width == 2 else 0.65
        frames = [data[i:i + int(round(mean))]
                  for i in data.split(key)[0:0]] or []
        places = [i for i in range(len(data) - width) if data[i:i + width] == key]
        frames = [data[places[i]:places[i] + int(round(mean))]
                  for i in range(len(places) - 1)]
        return {"mode": "header", "sep": None, "size": int(round(mean)), "header": key,
                "confidence": confidence,
                "reason": "标记 %s 出现 %d 次，间隔稳定在 %.0f±%d 字节"
                          % (key.hex(" "), count, mean, spread),
                "positions": _positions(frames)}

    # ③ 定长（周期性）
    size = _period_of(data)
    if size:
        frames = [data[i:i + size] for i in range(0, len(data) - size + 1, size)]
        return {"mode": "fixed", "sep": None, "size": size, "header": None,
                "confidence": 0.6,
                "reason": "同偏移字节重复率 >=90%%，周期 %d 字节" % size,
                "positions": _positions(frames)}

    out["reason"] = ("没有任何分帧证据（可打印率 %.0f%%、无稳定标记、无固定周期）—— "
                     "建议按 raw 处理或人工看一段原始数据" % (ratio * 100))
    return out


def describe(result):
    """一句话人话（CLI/工具返回用）。"""
    mode = result.get("mode") or "raw"
    if mode == "lines":
        return "文本行：分隔符 %r（置信 %.2f）" % (result.get("sep"), result.get("confidence", 0))
    if mode == "header":
        return "帧头 %s，帧长约 %d（置信 %.2f）" % (
            (result.get("header") or b"").hex(" "), result.get("size") or 0,
            result.get("confidence", 0))
    if mode == "fixed":
        return "定长 %d 字节（置信 %.2f）" % (result.get("size") or 0, result.get("confidence", 0))
    return "推断不出：%s" % (result.get("reason") or "")
