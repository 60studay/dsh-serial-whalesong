# -*- coding: utf-8 -*-
"""P6：事件流 —— "出过事的时段"单独记一份清单。

每条事件：{id, kind, summary, t0, t1, count, channel, raw_from_ms, raw_to_ms}
  · 同类事件 **60 秒内合并成一条**（count+1），窗口随后一条延长
  · **一天最多 500 条**（超出不再记，但记一笔 dropped）
  · 保留 **90 天**（按天文件，超期删）
  · 每条带"去原始数据哪一段看"的指针（raw_from_ms/raw_to_ms）

文件：<runtime>/state/events-<YYYY-MM-DD>.jsonl
"""
import io
import json
import os
import time

MERGE_S = 60
DAY_LIMIT = 500
KEEP_DAYS = 90


def _day(ts=None):
    return time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))


def _path(runtime_root, day=None):
    return os.path.join(str(runtime_root), "state", "events-%s.jsonl" % (day or _day()))


def _read_day(runtime_root, day):
    path = _path(runtime_root, day)
    if not os.path.isfile(path):
        return []
    out = []
    try:
        for line in io.open(path, encoding="utf-8"):
            if line.strip():
                out.append(json.loads(line))
    except Exception:
        return []
    return out


def _write_day(runtime_root, day, rows):
    path = _path(runtime_root, day)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def append(runtime_root, kind, summary, t0, t1, channel="", extra=None):
    """记一条事件（同类 60 秒内合并）。返回落盘的那条（被上限挡住时返回 None）。"""
    kind = str(kind or "event")
    t0 = float(t0 or time.time())
    t1 = float(t1 or t0)
    day = _day(t1)
    rows = _read_day(runtime_root, day)
    if rows:
        # 去重/合并（顺序很重要，踩过两次）：
        #   窗口完全一样 -> 重扫，直接返回，不动计数
        #   与那条相邻 <=60 秒 -> 合并 count+1、延长 t1（跨分钟也合并）
        #   否则 -> 新的一条
        origin = str((extra or {}).get("from") or "")
        for row in reversed(rows):
            if str(row.get("kind")) != kind:
                continue
            if origin == "segments":
                # 段扫描：按分钟桶去重（子段 t0 每次重算会抖几秒，按窗口去重挡不住）
                if (int(float(row.get("t0") or 0) // 60) == int(t0 // 60)
                        and str(row.get("from") or "") == "segments"):
                    return row
                continue
            same_window = (abs(float(row.get("t1") or 0) - t1) < 0.5
                           and abs(float(row.get("t0") or 0) - t0) < 0.5)
            if same_window:
                return row
            gap = t0 - float(row.get("t1") or 0)
            if 0 <= gap <= MERGE_S:
                row["count"] = int(row.get("count") or 1) + 1
                row["t1"] = round(max(t1, float(row.get("t1") or 0)), 3)
                row["raw_to_ms"] = int(row["t1"] * 1000)
                row["summary"] = summary or row.get("summary")
                _write_day(runtime_root, day, rows)
                return row
        last = row if rows else None
    if len(rows) >= DAY_LIMIT:
        # 到上限就不再记；**不写占位行**（否则每次调用都多一条，反而爆得更快）
        return None
    row = {"id": int(rows[-1].get("id") or 0) + 1 if rows else 1,
           "kind": kind, "summary": str(summary or ""), "count": 1,
           "t0": round(t0, 3), "t1": round(t1, 3), "channel": str(channel or ""),
           "raw_from_ms": int(t0 * 1000), "raw_to_ms": int(t1 * 1000)}
    if extra:
        row.update({k: v for k, v in extra.items() if k not in row})
    rows.append(row)
    _write_day(runtime_root, day, rows)
    return row


def days(runtime_root, from_s=0.0, to_s=0.0):
    """区间覆盖的天（默认今天）。"""
    if not from_s and not to_s:
        return [_day()]
    lo = _day(from_s or to_s)
    hi = _day(to_s or from_s)
    out = []
    cursor = time.mktime(time.strptime(lo, "%Y-%m-%d"))
    end = time.mktime(time.strptime(hi, "%Y-%m-%d"))
    while cursor <= end and len(out) < 400:
        out.append(time.strftime("%Y-%m-%d", time.localtime(cursor)))
        cursor += 86400
    return out


def listing(runtime_root, from_s=0.0, to_s=0.0, kind="", limit=0):
    rows = []
    for day in days(runtime_root, from_s, to_s):
        rows += _read_day(runtime_root, day)
    if kind:
        rows = [row for row in rows if row.get("kind") == kind]
    rows.sort(key=lambda row: float(row.get("t0") or 0))
    if limit:
        rows = rows[-int(limit):]
    return rows


def get(runtime_root, event_id, day_from=0.0, day_to=0.0):
    for row in listing(runtime_root, day_from, day_to):
        if int(row.get("id") or 0) == int(event_id):
            return row
    return None


def scan(runtime_root, channel, from_ms=0, to_ms=0, seg_ms=300000):
    """把"加密段"变成事件（同类合并、带 raw 指针）。返回新增/合并条数。"""
    from . import segments

    data = segments.build({"runtime_root": str(runtime_root)}, channel,
                          from_ms, to_ms, seg_ms)
    added = 0
    for item in data.get("segments") or []:
        if not item.get("dense"):
            continue
        kind = "anomaly"
        why = str(item.get("why") or "")
        for word in ("帧丢失", "帧间隔异常", "高频", "字段跳变", "错误词"):
            if word in why:
                kind = word
                break
        row = append(runtime_root, kind, why, item.get("t0", 0) / 1000.0,
                     item.get("t1", 0) / 1000.0, channel=channel,
                     extra={"lines": item.get("lines"), "from": "segments"})
        if row is not None:
            added += 1
    return {"scanned": len(data.get("segments") or []), "added": added}


def prune(runtime_root, days_keep=KEEP_DAYS, now=None):
    """删掉超过保留期的事件文件。"""
    now = now or time.time()
    folder = os.path.join(str(runtime_root), "state")
    if not os.path.isdir(folder):
        return {"removed": 0}
    cutoff = now - float(days_keep) * 86400
    removed = 0
    for name in os.listdir(folder):
        if not (name.startswith("events-") and name.endswith(".jsonl")):
            continue
        full = os.path.join(folder, name)
        try:
            if os.path.getmtime(full) < cutoff:
                os.remove(full)
                removed += 1
        except OSError:
            continue
    return {"removed": removed}


def scan_all(runtime_root, from_ms=0, to_ms=0):
    """扫描所有 capture 通道（启动时补昨天没扫的、值守结束时扫本次区间）。"""
    import os as _os

    folder = _os.path.join(str(runtime_root), "capture")
    if not _os.path.isdir(folder):
        return {"channels": 0, "added": 0}
    total = 0
    channels = 0
    for name in sorted(_os.listdir(folder)):
        if not _os.path.isdir(_os.path.join(folder, name)) or name.startswith("_"):
            continue
        channels += 1
        try:
            total += int(scan(runtime_root, name, from_ms, to_ms).get("added") or 0)
        except Exception:
            continue
    return {"channels": channels, "added": total}


def boot(paths):
    """服务启动时补扫最近 24h（supervisor 一行调用）。"""
    import time as _t
    now = int(_t.time() * 1000)
    return scan_all((paths or {}).get("runtime_root") or "", now - 86400000, now)


def window(runtime_root, t0, t1):
    """值守结束时扫本次区间（guard 一行调用）。"""
    return scan_all(runtime_root or "", int(float(t0 or 0) * 1000),
                    int(float(t1 or 0) * 1000))
