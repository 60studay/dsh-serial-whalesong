# -*- coding: utf-8 -*-
"""窗口输出格式（任务 7）：一次工具调用能带回来的"压缩窗口"。

为什么要有这一层
    原始数据一段 2500 字节，全塞进上下文既贵又读不动；但只给统计数字又会丢现场。
    这一层负责"在 600 字符里说清发生了什么"，并且**必须回答"我省略了什么"** ——
    省略而不说 = 骗人（对面 2026-11-16 的硬要求：缺 omitted 视为 bug）。

三条规则
    ① 默认文本 ≤ 600 字符；关键行（OK/ERR/STATE/FAIL）豁免截断，
       但豁免后总长到 1000 就必须标 overflow="keys"（不静默超）
    ② parsed_rate < 1（有帧没解出来）-> 强制 mode="full"：不做压缩，给原始行
       —— 没解出来的时候压缩等于把证据也压掉
    ③ 返回里 omitted 永远存在（哪怕为空 dict）；lossy 表示"这窗口被压缩过"
"""
KEY_MARKERS = ("OK", "ERR", "STATE", "FAIL", "ERROR", "TARGETS")
DEFAULT_BUDGET = 600
KEY_BUDGET = 1000


def _is_key(line):
    text = str(line or "")
    return any(marker in text for marker in KEY_MARKERS)


def _decode(record):
    raw = record.get("raw")
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace").strip()
    return str(raw or "").strip()


def window(records, summary=None, budget=DEFAULT_BUDGET, mode="", title=""):
    """把一批记录 + 统计压成一次工具返回的窗口。

    返回 {"mode", "text", "json", "omitted", "lossy", "overflow"}
    """
    rows = [r for r in (records or []) if _decode(r)]
    parsed = int((summary or {}).get("parsed") or len(rows))
    frames = int((summary or {}).get("frames") or len(rows))
    parsed_rate = (parsed / frames) if frames else 1.0
    # ② 有没解出来的帧 -> 强制 full（不压缩，保留现场）
    chosen = mode or ("full" if parsed_rate < 1 else "compact")
    lines = [_decode(r) for r in rows]
    kept, dropped, key_lines, overflow = [], 0, 0, ""
    used = len(title or "")
    budget = KEY_BUDGET if chosen == "full" else int(budget or DEFAULT_BUDGET)
    seen_key = set()          # 同一条关键行重复出现时只算第一次（见下）
    for index, line in enumerate(lines):
        cost = len(line) + 1
        # 2026-11-17：T1 这类"遥测 dump"里每行都含 OK TELEM —— 如果每行都当关键行豁免，
        # 窗口就永远压不下来（实测 8KB 全留）。规则改成"**同一条**关键行只豁免第一次"。
        is_key = _is_key(line) and line not in seen_key
        if used + cost <= budget:
            kept.append(line)
            used += cost
            if is_key:
                key_lines += 1
                seen_key.add(line)
            continue
        if is_key:
            # ① 关键行豁免：但计入 key 预算，且必须标 overflow
            if used + cost <= KEY_BUDGET:
                kept.append(line)
                used += cost
                key_lines += 1
                seen_key.add(line)
                overflow = "keys"
                continue
        dropped += 1
    if chosen == "full" and used > KEY_BUDGET:
        # full 也不许无限长：超出部分标 overflow，但不说"省略"（它在 omitted 里）
        overflow = overflow or "full"
    text = "\n".join(kept)
    if title:
        text = title + "\n" + text
    omitted = {}
    if dropped:
        omitted["lines"] = dropped
    if summary and (summary.get("parse_fail") or summary.get("dup") or summary.get("log_loss")):
        omitted["counts"] = {"parse_fail": summary.get("parse_fail") or 0,
                             "dup": summary.get("dup") or 0,
                             "log_loss": summary.get("log_loss") or 0}
    lossy = bool(omitted) or overflow != ""
    return {
        "mode": chosen,
        "text": text,
        "json": {"frames": frames, "parsed": parsed, "parsed_rate": parsed_rate,
                 "kept": len(kept), "dropped": dropped,
                 "overflow": overflow, "summary": summary or {}},
        "omitted": omitted,
        "lossy": lossy,
        "overflow": overflow,
    }


def render(result):
    """工具层用：一段带标签的文本（omitted 永远出现，哪怕是空）。"""
    head = "<window mode=\"%s\" kept=\"%d\" dropped=\"%d\"%s>" % (
        result["mode"], result["json"]["kept"], result["json"]["dropped"],
        (' overflow="%s"' % result["overflow"]) if result.get("overflow") else "")
    omitted = result.get("omitted") or {}
    return "\n".join([head, result["text"],
                      "<omitted>%s</omitted>" % (omitted if omitted else "{}")])
