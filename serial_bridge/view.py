# -*- coding: utf-8 -*-
"""新压缩层（对面 12:20 派工）：只有三个函数，别再加别的。

dedup  —— 只合并「值完全相同 且 相邻间隔均匀」的连续帧
sample —— 块状抽帧：必取首/末/变化点/断流前后/错误词，其余等间隔补齐；给 omitted_spans
sticky —— 一行便签：错误数 / 断流次数 / 抖动强度 / 覆盖率（<=120 字符）
"""
import re

ERROR_WORDS = re.compile(r"error|fail|fault|nak|错误|失败", re.IGNORECASE)
JUMP = re.compile(r"[~\u2191\u2193]\s*(-?\d+(?:\.\d+)?)")


def _ts(ms):
    """epoch 毫秒 -> **本地**时间字符串（HH:MM:SS.d）。

    以前直接 hour = total // 3600 % 24 算的是 UTC，
    09:29 发的命令会显示成 01:29（差 8 小时）。必须走 time.localtime。
    """
    if not ms:
        return "?"
    import time as _time
    stamp = float(ms) / 1000.0
    local = _time.localtime(stamp)
    tenth = int((stamp % 1) * 10)
    return _time.strftime("%H:%M:%S", local) + (".%d" % tenth)


def dedup(rows, interval_tol=0.05):
    """合并"值完全相同且间隔均匀"的连续帧。

    rows: [(ts_ms, text), ...]
    返回 blocks: 每块 {"kind": "repeat"|"raw", ...}
      repeat -> {"line", "count", "t0", "t1", "interval_ms", "interval_uniform",
                 "verified"}
    """
    blocks = []
    index = 0
    total = len(rows)
    while index < total:
        ts, text = rows[index]
        body = str(text).strip()
        run = 1
        while (index + run < total and str(rows[index + run][1]).strip() == body):
            run += 1
        if run < 3:
            blocks.append({"kind": "raw", "line": index, "t0": ts, "text": body})
            index += 1
            continue
        stamps = [rows[index + i][0] for i in range(run)]
        gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
        gaps = [g for g in gaps if g > 0]
        uniform = False
        interval = 0
        if len(gaps) >= 2:
            interval = sorted(gaps)[len(gaps) // 2]
            bad = [g for g in gaps if abs(g - interval) > interval * interval_tol]
            uniform = not bad
        if not uniform:
            # 间隔不匀 -> 不许合并（防"用间隔传数据"的固件），逐行返回
            for i in range(run):
                blocks.append({"kind": "raw", "line": index + i,
                               "t0": rows[index + i][0], "text": body})
            index += run
            continue
        blocks.append({"kind": "repeat", "line": index, "text": body, "count": run,
                       "t0": stamps[0], "t1": stamps[-1], "interval_ms": interval,
                       "interval_uniform": True,
                       "verified": "%d 帧全等" % run})
        index += run
    return blocks


def _changed(a, b):
    return str(a).strip() != str(b).strip()


def _block_lines(block):
    return (block["line"], block["line"] + int(block.get("count") or 1) - 1)


def _must_keep_blocks(blocks, rows):
    """必取块：首块 / 末块 / 变化块 / 断流前后 / 含错误词。"""
    keep = {0, len(blocks) - 1} if blocks else set()
    for index, block in enumerate(blocks):
        if ERROR_WORDS.search(str(block.get("text") or "")):
            keep.add(index)
        if block["kind"] == "repeat":
            continue
        line = block["line"]
        if index and _changed(blocks[index - 1].get("text"), block.get("text")):
            keep.add(index)
        if 0 < line < len(rows) and rows[line][0] - rows[line - 1][0] > 3000:
            keep.add(index)
            keep.add(index - 1)
    return keep


def _render(block):
    if block["kind"] == "repeat":
        return "【重复】%s ×%d（%s~%s，间隔 %dms±%d，%s）" % (
            block["text"], block["count"], _ts(block["t0"]), _ts(block["t1"]),
            block["interval_ms"], max(0, int(block["interval_ms"] * 0.05)),
            block.get("verified") or "")
    return "【原始】%s  %s" % (_ts(block["t0"]), block["text"])


def _compose(blocks, keep_index, rows):
    """按保留块拼输出，缺口插〔省略〕；返回 (text, omitted_spans, shown_lines)。"""
    keep_index = sorted(keep_index)
    lines = []
    spans = []
    shown = 0
    for position, index in enumerate(keep_index):
        if position:
            left = keep_index[position - 1]
            if index - left > 1:
                dropped = blocks[left + 1:index]
                first_line = blocks[left + 1]["line"]
                last_line = blocks[index - 1]["line"] + int(
                    blocks[index - 1].get("count") or 1) - 1
                lines.append("〔省略 %d 块（行 %d~%d），%s~%s〕"
                             % (len(dropped), first_line, last_line,
                                _ts(dropped[0]["t0"]), _ts(dropped[-1]["t0"])))
                spans.append([first_line, last_line, dropped[0]["t0"],
                              dropped[-1]["t0"], "%d 块未展开" % len(dropped)])
        block = blocks[index]
        lines.append(_render(block))
        shown += int(block.get("count") or 1)
    return "\n".join(lines), spans, shown


def sample(rows, must_keep=None, max_chars=2000):
    """块状抽帧：返回 {text, blocks, omitted_spans, summary}。

    · 必取：首块 / 末块 / 变化块 / 断流前后 / 含错误词块
    · 超预算：**等间隔抽稀保留集合**（不是"只留首末"），保证至少 5 行；
      缺口写〔省略〕并进 omitted_spans；永不截半行
    """
    blocks = dedup(rows)
    if not blocks:
        return {"text": "", "blocks": [], "omitted_spans": [], "summary": ""}

    keep = _must_keep_blocks(blocks, rows)
    for item in (must_keep or []):
        try:
            position = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= position < len(blocks):
            keep.add(position)
        elif 0 <= position < len(rows):
            keep.add(min(len(blocks) - 1, position))
    keep = sorted(keep) or [0]

    text, spans, shown = _compose(blocks, keep, rows)
    if len(text) <= max_chars:
        summary = _summary(blocks, rows, shown, len(keep))
        return {"text": text, "blocks": blocks, "omitted_spans": spans,
                "summary": summary}

    # 仍超：按等间隔抽稀（每 k 个保留块留 1），并保证至少 5 行
    total = len(keep)
    k = 1
    while k < total:
        thinned = keep[::k] if k == 1 else keep[::k]
        if keep[-1] not in thinned:
            thinned = thinned + [keep[-1]]
        if 0 not in thinned:
            thinned = [0] + thinned
        text, spans, shown = _compose(blocks, sorted(set(thinned)), rows)
        if len(text) <= max_chars and len(text.splitlines()) >= 5:
            summary = _summary(blocks, rows, shown, len(set(thinned)))
            return {"text": text, "blocks": blocks, "omitted_spans": spans,
                    "summary": summary}
        k += 1

    # 极端情况（单块就超）：按行边界截断，但保证不截半行
    text, spans, shown = _compose(blocks, sorted(set(keep))[:5], rows)
    if len(text) > max_chars and "\n" in text:
        text = text[:text.rfind("\n")]
    return {"text": text, "blocks": blocks, "omitted_spans": spans,
            "summary": _summary(blocks, rows, shown, 5)}


def _summary(blocks, rows, shown, kept_blocks):
    repeats = [b for b in blocks if b["kind"] == "repeat"]
    errors = sum(1 for b in blocks
                 if b["kind"] == "raw" and ERROR_WORDS.search(str(b.get("text") or "")))
    omitted = max(0, len(rows) - shown)
    return ("原始 %d 行 + %d 行省略 / 共 %d 行；错误 %d；重复块 %d（共 %d 帧）"
            % (shown, omitted, len(rows), errors, len(repeats),
               sum(int(b.get("count") or 1) for b in repeats)))[:120]


def sticky(blocks, stats=None):
    """一行便签：错误数 / 重复块 / 覆盖帧数（<=120 字符）。

    兼容两种入参：blocks 列表，或 sample() 的返回字典。
    """
    if isinstance(blocks, dict):
        if blocks.get("summary"):
            return str(blocks["summary"])[:120]
        stats = stats or {"rows": len(blocks.get("blocks") or [])}
        blocks = blocks.get("blocks") or []
    blocks = list(blocks or [])
    repeats = [b for b in blocks if b.get("kind") == "repeat"]
    raw = [b for b in blocks if b.get("kind") == "raw"]
    errors = sum(1 for b in blocks
                 if b.get("kind") == "raw" and ERROR_WORDS.search(str(b.get("text") or "")))
    covered = sum(int(b.get("count") or 1) for b in repeats) + len(raw)
    total = int((stats or {}).get("rows") or covered or 1)
    return ("错误 %d；重复块 %d（共 %d 帧）；覆盖 %d/%d"
            % (errors, len(repeats), sum(int(b.get("count") or 1) for b in repeats),
               covered, total))[:120]
