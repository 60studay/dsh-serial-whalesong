# -*- coding: utf-8 -*-
"""抽帧（13:15 第 2 条）：一段很长的时间窗里，只把"值得看的那几帧"交给 AI。

为什么单独一个模块：cli_misc.py 已经顶到 700 行结构守卫，这段逻辑是纯函数、没有依赖，
搬出来最干净。规则见 want_frames / pick_frames 的注释。
"""


def lines_of(chunks):
    """把读批次（chunks）摊成**行**，并给每行标时间戳（用于 gap 判断）。

    15:35 修正：抽帧的单位必须是"行/帧"，不是"读批次" —— 一个批次里常有几十行。
    时间戳：批次起点用它的 ts，同批次内的后续行沿用同一个 ts（gap 只看批次边界）。
    """
    rows = []
    for chunk in chunks or []:
        ts = int(chunk.get("ts") or 0)
        text = chunk["bytes"].decode("utf-8", "replace")
        for line in text.split("\n"):
            if line.strip():
                rows.append({"bytes": line.encode("utf-8"), "ts": ts})
    return rows


def want_frames(total, spec="auto"):
    """auto 规则：<20 全给；20~200 抽 20；>200 抽 30。spec 是数字就用它。"""
    text = str(spec or "auto").strip().lower()
    if text == "auto":
        return total if total < 20 else (20 if total <= 200 else 30)
    try:
        return int(text)
    except ValueError:
        return total


def pick_frames(chunks, want):
    """抽帧：必取首帧、末帧、gap 前后、错误词、长度突变，再按需补满 want 个。"""
    if want <= 0 or len(chunks) <= want:
        return list(range(len(chunks))), {}
    picked = {0, len(chunks) - 1}
    reasons = {"first_last": 2}
    error_words = ("ERR", "FAIL", "ERROR", "TIMEOUT", "NO RESPONSE")
    for index, chunk in enumerate(chunks):
        text = chunk["bytes"].decode("utf-8", "replace")
        if any(word in text.upper() for word in error_words):
            picked.add(index)
            reasons["errors"] = reasons.get("errors", 0) + 1
    lengths = [len(c["bytes"]) for c in chunks]
    for index in range(1, len(lengths)):
        if lengths[index] != lengths[index - 1]:
            picked.add(index)
            reasons["length_change"] = reasons.get("length_change", 0) + 1
    gaps = []
    for index in range(1, len(chunks)):
        delta = int(chunks[index].get("ts") or 0) - int(chunks[index - 1].get("ts") or 0)
        if delta > 1500:                         # 1.5 秒没说话 = 一段结束
            picked.update({index - 1, index})
            gaps.append(index)
    if gaps:
        reasons["gaps"] = len(gaps)
    # 还差多少就等距补，保证排序后均匀
    need = want - len(picked)
    if need > 0:
        step = max(1, len(chunks) // need)
        for index in range(0, len(chunks), step):
            picked.add(index)
            if len(picked) >= want:
                break
        reasons["even"] = len(picked)
    return sorted(picked)[:want], reasons
