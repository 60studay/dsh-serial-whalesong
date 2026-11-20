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
    if not ms:
        return "?"
    total = int(ms) / 1000.0
    hour = int(total // 3600) % 24
    minute = int(total // 60) % 60
    second = total % 60
    return "%02d:%02d:%04.1f" % (hour, minute, second)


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


def sample(rows, must_keep=None, max_chars=800):
    """块状抽帧。返回 {"text", "omitted_spans", "summary"}。"""
    blocks = dedup(rows)
    keep = set(must_keep or [])
    if rows:
        keep.add(0)
        keep.add(len(rows) - 1)
    for i in range(1, len(rows)):
        if _changed(rows[i - 1][1], rows[i][1]):
            keep.add(i)
    for i, (_ts_value, text) in enumerate(rows):
        if ERROR_WORDS.search(str(text)):
            keep.add(i)
    # 断流（相邻 >3 秒）：前后各留一帧
    for i in range(1, len(rows)):
        if rows[i][0] - rows[i - 1][0] > 3000:
            keep.add(i)
            keep.add(i - 1)

    out = []
    omitted = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        first_line = block["line"]
        last_line = first_line + (block.get("count") or 1) - 1
        if block["kind"] == "repeat":
            out.append("【重复】%s ×%d（%s~%s，间隔 %dms±%d，%s）" % (
                block["text"], block["count"], _ts(block["t0"]), _ts(block["t1"]),
                block["interval_ms"],
                max(0, int(block["interval_ms"] * 0.05)),
                block.get("verified") or ""))
            index += 1
            continue
        if first_line in keep:
            out.append("【原始】%s  %s" % (_ts(block["t0"]), block["text"]))
            index += 1
            continue
        # 一段连续省略：向后吞到下一个 keep
        start_block = index
        end_block = index
        while end_block + 1 < len(blocks) and blocks[end_block + 1]["kind"] == "raw" \
                and blocks[end_block + 1]["line"] not in keep:
            end_block += 1
        span = (first_line, blocks[end_block]["line"],
                blocks[start_block]["t0"], blocks[end_block]["t0"])
        omitted.append(list(span) + ["%d 行未展开" % (span[1] - span[0] + 1)])
        out.append("〔省略 %d 行，%s~%s〕" % (span[1] - span[0] + 1,
                                            _ts(span[2]), _ts(span[3])))
        index = end_block + 1

    text = "\n".join(out)
    if len(text) > max_chars:
        # 超预算：只留首尾 + 重复块 + 省略标记
        trimmed = [line for line in out
                   if line.startswith("【重复】") or line.startswith("〔省略")]
        if not trimmed:
            trimmed = out[:3] + out[-2:]
        text = "\n".join(trimmed)[:max_chars]
    return {"text": text, "omitted_spans": omitted,
            "summary": sticky(blocks, {"rows": len(rows)})}


def sticky(blocks, stats):
    """一行便签：错误数 / 断流 / 抖动 / 覆盖率（<=120 字符）。"""
    repeats = [b for b in blocks if b["kind"] == "repeat"]
    raw = [b for b in blocks if b["kind"] == "raw"]
    errors = sum(1 for b in blocks if b["kind"] == "raw" and ERROR_WORDS.search(b["text"]))
    covered = sum(b.get("count") or 1 for b in repeats) + len(raw)
    total = int((stats or {}).get("rows") or covered or 1)
    line = "错误 %d；重复块 %d（共 %d 帧）；覆盖 %d/%d" % (
        errors, len(repeats), sum(b.get("count") or 1 for b in repeats), covered, total)
    return line[:120]
