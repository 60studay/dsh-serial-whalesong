# -*- coding: utf-8 -*-
"""今日单子第 5 条：10 秒目录。

每个 10 秒桶记一行：
  {t0, t1, bytes, lines, first_tag, last_tag, error_words, max_gap_ms, source}
  · source = active（我们问出来的）/ passive（设备自己吐的）/ mixed / silence（在听没数据）
  · error_words：ERROR / FAIL / ERR / FAULT / NAK / 错误 / 失败（大小写不敏感）
  · max_gap_ms：桶内相邻块的最大间隔（判断"卡了一下"）

为什么要有它：原始数据是"字节流"，人问"那十分钟发生了什么"时看不动；
10 秒桶是**人能扫一眼**的粒度，也是 P3 的交付物。
"""
import io
import re

BUCKET_MS = 10000
ERROR_WORDS = re.compile(rb"error|fail|err\b|fault|nak|\xe9\x94\x99\xe8\xaf\xaf|\xe5\xa4\xb1\xe8\xb4\xa5",
                         re.IGNORECASE)
TAG = re.compile(rb"\$([A-Za-z][A-Za-z0-9]{0,7})")


def _tag_of(chunk_bytes):
    match = TAG.search(chunk_bytes or b"")
    if match:
        return "$" + match.group(1).decode("latin-1")
    return ""



CACHE_DAYS = 90


def _cache_dir(paths):
    import os
    return os.path.join(str(paths.get("runtime_root") or ""), "index")


def _cache_path(paths, channel, day):
    import os
    return os.path.join(_cache_dir(paths), "%s-%s.jsonl" % (channel, day))


def _day_of(ts_ms):
    import time
    return time.strftime("%Y-%m-%d", time.localtime(int(ts_ms) / 1000.0))


def read_cache(paths, channel, from_ms=0, to_ms=0):
    """把区间内的缓存桶读出来：{bucket_key: row}。"""
    import json as _json, os as _os

    out = {}
    days = _days_between(from_ms, to_ms)
    for day in days:
        path = _cache_path(paths, channel, day)
        if not _os.path.isfile(path):
            continue
        try:
            for line in io.open(path, encoding="utf-8"):
                if not line.strip():
                    continue
                row = _json.loads(line)
                out[int(row.get("t0") or 0) // int(row.get("bucket_ms") or BUCKET_MS)] = row
        except Exception:
            continue
    return out


def _days_between(from_ms, to_ms):
    import time

    if not from_ms and not to_ms:
        return [time.strftime("%Y-%m-%d")]
    lo = _day_of(from_ms or to_ms)
    hi = _day_of(to_ms or from_ms)
    days = []
    cursor = time.mktime(time.strptime(lo, "%Y-%m-%d"))
    end = time.mktime(time.strptime(hi, "%Y-%m-%d"))
    while cursor <= end and len(days) < 400:
        days.append(time.strftime("%Y-%m-%d", time.localtime(cursor)))
        cursor += 86400
    return days


def write_cache(paths, channel, rows):
    """把新算的桶追加进按天缓存。"""
    import json as _json, os as _os

    if not rows:
        return 0
    folder = _cache_dir(paths)
    try:
        _os.makedirs(folder, exist_ok=True)
    except OSError:
        return 0
    written = 0
    grouped = {}
    for row in rows:
        grouped.setdefault(_day_of(row.get("t0") or 0), []).append(row)
    for day, items in grouped.items():
        try:
            with io.open(_cache_path(paths, channel, day), "a", encoding="utf-8",
                         newline="\n") as handle:
                for item in items:
                    handle.write(_json.dumps(item, ensure_ascii=False) + "\n")
                    written += 1
        except OSError:
            continue
    return written


def prune_cache(paths, days=CACHE_DAYS, now=None):
    """删掉超过 days 天的目录缓存（capture 有硬上限，这里只按年龄）。"""
    import os as _os
    import time as _t

    now = now or _t.time()
    folder = _cache_dir(paths)
    if not _os.path.isdir(folder):
        return {"removed": 0}
    cutoff = now - float(days) * 86400
    removed = 0
    for name in _os.listdir(folder):
        full = _os.path.join(folder, name)
        try:
            if _os.path.isfile(full) and _os.path.getmtime(full) < cutoff:
                _os.remove(full)
                removed += 1
        except OSError:
            continue
    return {"removed": removed}


def build(paths, channel, from_ms=0, to_ms=0, bucket_ms=BUCKET_MS):
    """按桶汇总，返回 {channel, bucket_ms, buckets[], counts}。"""
    from . import capture, silence

    want = max(1000, int(bucket_ms or BUCKET_MS))
    cached = read_cache(paths, channel, from_ms, to_ms)
    # 整段都在缓存里 -> 直接命中，不碰 capture（这是"秒回"的关键）
    if cached and from_ms and to_ms:
        span = (int(to_ms) - int(from_ms)) // want + 1
        if len([k for k in cached if int(from_ms) // want <= k <= int(to_ms) // want]) >= span - 1:
            rows = [cached[k] for k in sorted(cached)
                    if int(from_ms) // want <= k <= int(to_ms) // want]
            return {"channel": channel, "bucket_ms": want, "buckets": rows,
                    "counts": {"buckets": len(rows),
                               "bytes": sum(int(r.get("bytes") or 0) for r in rows),
                               "lines": sum(int(r.get("lines") or 0) for r in rows),
                               "errors": sum(int(r.get("error_words") or 0) for r in rows),
                               "silence": len([r for r in rows if r.get("source") == "silence"]),
                               "listen_gap": len([r for r in rows if r.get("source") == "listen_gap"])},
                    "stats": {"cached": len(rows), "computed": 0, "hit": True}}
    got = capture.read_any(paths, channel, from_ms, to_ms, 0, include_passive=True)
    chunks = got.get("chunks") or []
    if not chunks:
        return {"channel": channel, "bucket_ms": want, "buckets": [], "counts": {},
                "note": "这段时间没有数据（可用 silence 查是「没数据」还是「让口了」）"}
    buckets = {}
    for chunk in chunks:
        ts_ms = int(chunk.get("ts_ms") or 0)
        key = ts_ms // want
        slot = buckets.setdefault(key, {"t0": key * want, "t1": (key + 1) * want,
                                        "bytes": 0, "lines": 0, "first_tag": "",
                                        "last_tag": "", "error_words": 0,
                                        "max_gap_ms": 0, "sources": set(),
                                        "stamps": []})
        source = str(chunk.get("source") or "active")
        if source == "passive":
            slot["sources"].add("passive")
            slot["bytes"] += int(chunk.get("passive_bytes") or 0)
            continue
        data = chunk.get("bytes") or b""
        slot["sources"].add("active")
        slot["bytes"] += len(data)
        slot["lines"] += data.count(b"\n") or (1 if data.strip() else 0)
        tag = _tag_of(data)
        if tag:
            if not slot["first_tag"]:
                slot["first_tag"] = tag
            slot["last_tag"] = tag
        slot["error_words"] += len(ERROR_WORDS.findall(data))
        slot["stamps"].append(ts_ms)
    # 空档桶：这段时间在听但没数据 / 让口了
    for row in silence.rows(paths["runtime_root"], float(from_ms) / 1000.0 if from_ms else 0,
                            float(to_ms) / 1000.0 if to_ms else 0):
        key = int(float(row.get("t0")) * 1000) // want
        slot = buckets.setdefault(key, {"t0": key * want, "t1": (key + 1) * want,
                                        "bytes": 0, "lines": 0, "first_tag": "",
                                        "last_tag": "", "error_words": 0,
                                        "max_gap_ms": 0, "sources": set(), "stamps": []})
        slot["sources"].add("silence" if row.get("reason") == "silence" else "listen_gap")
    out = []
    for key in sorted(buckets):
        slot = buckets[key]
        stamps = sorted(slot.pop("stamps"))
        gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
        slot["max_gap_ms"] = max(gaps) if gaps else 0
        sources = slot.pop("sources")
        slot["source"] = ("mixed" if {"active", "passive"} <= sources else
                          ("active" if "active" in sources else
                           ("passive" if "passive" in sources else
                            ("silence" if "silence" in sources else "listen_gap"))))
        out.append(slot)
    counts = {"buckets": len(out),
              "bytes": sum(item["bytes"] for item in out),
              "lines": sum(item["lines"] for item in out),
              "errors": sum(item["error_words"] for item in out),
              "silence": len([i for i in out if i["source"] == "silence"]),
              "listen_gap": len([i for i in out if i["source"] == "listen_gap"])}
    fresh = [row for row in out if (int(row["t0"]) // want) not in cached]
    merged = {int(row["t0"]) // want: row for row in out}
    for key, row in cached.items():
        merged.setdefault(key, row)
    ordered = [merged[key] for key in sorted(merged)]
    written = write_cache(paths, channel, fresh)
    counts["buckets"] = len(ordered)
    return {"channel": channel, "bucket_ms": want, "buckets": ordered, "counts": counts,
            "stats": {"cached": len(cached), "computed": len(fresh), "written": written}}
