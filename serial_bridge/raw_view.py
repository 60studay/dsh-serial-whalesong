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
            if not line.strip():
                continue
            # D2（14:30）：跨批粘包。上一批的尾巴 + 本批的头会粘成 "-1$P,35,0,-1"，
            # 按行切就把它们当成一行了。这里在**行内的 $ 边界**再切一刀：
            # 第 0 个 '$' 之前的内容算上一帧的尾巴，从 '$' 开始才是新帧。
            chunks = line.split("$")
            if len(chunks) == 1:          # 这一行里没有 '$'：普通文本行，原样保留
                rows.append({"bytes": line.encode("utf-8"), "ts": ts})
                continue
            head = chunks[0]
            if head.strip():
                rows.append({"bytes": head.encode("utf-8"), "ts": ts})
            for part in chunks[1:]:
                if part.strip():
                    rows.append({"bytes": ("$" + part).encode("utf-8"), "ts": ts})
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


def _kind_of(data):
    """一帧的"类型"：`$P,12,0,-1` -> '$P'，`CH1 T=..` -> 'CH1'。

    用来算"同类帧的常见长度"，避免不同协议的帧互相比较。
    """
    try:
        text = bytes(data).decode("utf-8", "replace")
    except Exception:
        return "?"
    head = text.split(",")[0].split("=")[0].split()[0] if text.strip() else "?"
    return head[:6]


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
    # 长度突变：**按帧类型**比常见长度（2026-11-17 16:10 对面观察）
    # 旧写法"和上一行长度不同"在真实设备上几乎恒真（$P 和 $M 天然差几十字节），
    # 于是必取集合=全集，抽帧退化成"末 N 行"。现在按"同类型的中位长度"判定。
    lengths = [len(c["bytes"]) for c in chunks]
    keys = [_kind_of(c["bytes"]) for c in chunks]
    typical = {}
    for key in set(keys):
        same = sorted(lengths[i] for i in range(len(keys)) if keys[i] == key)
        typical[key] = same[len(same) // 2] if same else 0
    global_median = sorted(lengths)[len(lengths) // 2] if lengths else 0
    counts = {key: keys.count(key) for key in set(keys)}
    for index, size in enumerate(lengths):
        key = keys[index]
        # 同类型样本太少（<3，比如混进来一条异常帧）就用全局中位当基准，
        # 否则"自己和自己比"永远不报警（自检 ④ 就是这种构造）
        base = typical.get(key) or 0
        if counts.get(key, 0) < 3:
            base = global_median
        if base and abs(size - base) > max(8, int(base * 0.3)):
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
