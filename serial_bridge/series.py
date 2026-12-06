# -*- coding: utf-8 -*-
"""N22：采集 -> 序列 -> 计算 的中间层。

现状（对面 15:55）：polls 解析出 {ch,raw,total,spd} 后只把原始行落盘，fields 被丢掉；
calc 要 {通道: [(ts, 值)]}，两头没接上。

本模块做两件事：
  append(...)  把解析结果写成结构化序列（state/series.jsonl）
  series(...)  按 tag/field/时间窗取出来，直接喂给 calc
"""
import io
import json
import re
import os

FIELDS = ("ts_ms", "channel", "tag", "field", "value", "scene")


def _path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "series.jsonl")


MAX_BYTES = 64 * 1024 * 1024


def _rotate(path):
    """B66：series 超过 64MB 就滚动（改名带时间戳），避免单文件无上限增长。"""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < MAX_BYTES:
            return
        import time as _t
        stamp = _t.strftime("%Y%m%d-%H%M%S")
        base, ext = os.path.splitext(path)
        os.replace(path, "%s-%s%s" % (base, stamp, ext or ".jsonl"))
    except OSError:
        pass


def append(paths, rows):
    """rows: [{ts_ms, channel, tag, field, value, scene}]，追加写。"""
    if not rows:
        return {"written": 0}
    path = _path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _rotate(path)
    path = _path(paths)
    written = 0
    with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            clean = {key: row.get(key) for key in FIELDS}
            if clean["field"] is None or clean["value"] is None:
                continue
            handle.write(json.dumps(clean, ensure_ascii=False) + "\n")
            written += 1
    return {"written": written}


def rows_from_fields(ts_ms, channel, tag, fields, scene=""):
    """把 polls 解析出来的 {字段: 值} 摊成多行（一条 E 行出 4 条）。"""
    out = []
    for name, value in (fields or {}).items():
        out.append({"ts_ms": int(ts_ms), "channel": str(channel or ""),
                    "tag": str(tag or ""), "field": str(name),
                    "value": value, "scene": str(scene or "")})
    return out



KEEP_ROLLS = 7


def _roll_files(paths):
    """滚动文件，按文件名时间戳**从新到旧**；顺带裁到 KEEP_ROLLS 个。"""
    base = _path(paths)
    folder = os.path.dirname(base)
    stem = os.path.splitext(os.path.basename(base))[0]
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    pat = re.compile(r"^%s-(\d{8}-\d{6})\.jsonl$" % re.escape(stem))
    found = []
    for name in names:
        match = pat.match(name)
        if match:
            found.append((match.group(1), os.path.join(folder, name)))
    found.sort(key=lambda item: item[0], reverse=True)
    for _stamp, old in found[KEEP_ROLLS:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return [path for _stamp, path in found[:KEEP_ROLLS]]


def _first_ts(path):
    """文件第一行可解析的 ts_ms（没有就 0）。"""
    try:
        with io.open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    return int(json.loads(line).get("ts_ms") or 0)
                except (ValueError, TypeError):
                    continue
    except OSError:
        return 0
    return 0


def _seek_start(handle, from_ms):
    """二分找第一条 ts_ms >= from_ms 的字节偏移（文件按时间追加）。"""
    try:
        size = os.path.getsize(handle.name)
    except OSError:
        return 0
    low, high = 0, size
    while low < high:
        mid = (low + high) // 2
        handle.seek(mid)
        if mid:
            handle.readline()          # 丢掉半行
        line = handle.readline()
        if not line:
            high = mid
            continue
        next_offset = handle.tell()
        try:
            stamp = int(json.loads(line).get("ts_ms") or 0)
        except (ValueError, TypeError):
            low = next_offset
            continue
        if stamp < from_ms:
            low = next_offset
        else:
            high = mid
    return low


def _scan_file(path, tag, field, scene, from_ms, to_ms, out, seek=True):
    if not os.path.isfile(path):
        return
    try:
        handle = io.open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        if from_ms and seek and os.path.getsize(path) > 4 * 1024 * 1024:
            start = _seek_start(handle, from_ms)
            handle.seek(start)
            if start:
                handle.readline()
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if tag and str(row.get("tag")) != tag:
                continue
            if field and str(row.get("field")) != field:
                continue
            if scene and str(row.get("scene")) != scene:
                continue
            stamp = int(row.get("ts_ms") or 0)
            if from_ms and stamp < from_ms:
                continue
            if to_ms and stamp > to_ms:
                break
            try:
                value = float(row.get("value"))
            except (TypeError, ValueError):
                continue
            channel = str(row.get("channel") or "?")
            out.setdefault(channel, []).append((stamp, value))


def series(paths, tag="", field="", from_ms=0, to_ms=0, scene=""):
    """按 tag/field/时间窗取序列 -> {通道: [(ts, 值)]}。

    H1：当前文件 + 滚动文件一起读；只补读到覆盖 from_ms 为止（二分起点，不整读）。
    """
    current = _path(paths)
    out = {}
    if not os.path.isfile(current):
        return out
    _scan_file(current, tag, field, scene, from_ms, to_ms, out, seek=True)
    if from_ms:
        earliest = _first_ts(current)
        if earliest and earliest > from_ms:
            for rolled in _roll_files(paths):
                _scan_file(rolled, tag, field, scene, from_ms, to_ms, out, seek=True)
                head = _first_ts(rolled)
                if head and head <= from_ms:
                    break
    for channel in out:
        out[channel].sort()
    return out


def direction(values):
    """方向：增 / 减 / 不动（按首末差）。"""
    nums = [float(value) for _stamp, value in values or []]
    if len(nums) < 2:
        return "样本不足"
    delta = nums[-1] - nums[0]
    if abs(delta) < 1e-9:
        return "不动"
    return "正向" if delta > 0 else "反向"


def summarize(paths, tag="", field="", from_ms=0, to_ms=0, scene=""):
    """每通道一行：CH1 -3381（反向，120 个样本）—— 总长 <=800。"""
    table = series(paths, tag, field, from_ms, to_ms, scene)
    if not table:
        return {"channels": [], "text": "这段时间没有序列数据（先让补采跑起来）"}
    lines = []
    channels = []
    for channel in sorted(table):
        values = table[channel]
        nums = [value for _stamp, value in values]
        delta = (nums[-1] - nums[0]) if len(nums) >= 2 else 0.0
        gaps = sorted(values[i + 1][0] - values[i][0]
                      for i in range(len(values) - 1))
        mid = gaps[len(gaps) // 2] if gaps else 0
        p95 = gaps[min(len(gaps) - 1, int(len(gaps) * 0.95))] if gaps else 0
        channels.append({"channel": channel, "delta": delta, "samples": len(nums),
                         "direction": direction(values),
                         "resolution_ms": round(float(mid), 1),
                         "uneven_ratio": round(float(p95) / mid, 2) if mid else None,
                         "coverage_ms": int(values[-1][0] - values[0][0])})
        lines.append("%s %+d（%s，%d 个样本）"
                     % (channel, int(round(delta)), direction(values), len(nums)))
    text = "\n".join(lines)
    if len(text) > 800:
        text = text[:800]
        text = text[:text.rfind("\n")] if "\n" in text else text
    return {"channels": channels, "text": text, "tag": tag, "field": field}


def backfill(paths, cfg, channel, from_ms=0, to_ms=0, scene=""):
    """按场景配置的 extra_polls 解析 capture 原始行，补成序列（不用等设备说话）。"""
    from . import capture, polls as polls_mod

    rules = polls_mod.polls_of(cfg)
    if not rules:
        return {"written": 0, "reason": "该场景没配 extra_polls"}
    data = capture.read_any(paths, channel, int(from_ms or 0),
                           int(to_ms or 0), 0)
    chunks = data.get("chunks") or []
    # 用 chunk 的真实时间做 ts（没有就退到窗口末）
    rows = []
    matched = 0
    scanned = 0
    for chunk in chunks:
        stamp = int(chunk.get("ts_ms") or 0)
        body = (chunk.get("bytes") or b"").decode("utf-8", "replace")
        for line in body.splitlines():
            scanned += 1
            for rule in rules:
                fields = polls_mod.parse_line(line, rule.get("parse"))
                if not fields:
                    continue
                matched += 1
                rows += rows_from_fields(stamp, fields.get("ch") or fields.get("channel") or "",
                                         rule["command"], fields, scene=scene)
                break
    result = append(paths, rows)
    return {"written": result.get("written", 0), "scanned": scanned,
            "matched": matched, "chunks": len(chunks), "channel": channel}
