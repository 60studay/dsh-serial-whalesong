# -*- coding: utf-8 -*-
"""趋势层（任务 9）：按桶取"这半小时大致怎么走的"。

为什么和 compress 分开
    compress 回答"这 6 秒怎么变的"（细节段）；trend 回答"这一小时在往哪走"（粗粒度）。
    两者放一起会让预算互相挤：长窗口要粗、短窗口要细，混在一个函数里必然两头不讨好。

"按需取"的边界（对面 2026-11-16 21:25）
    后台只维护**环形缓冲**（定长、只 append，不写盘、不建索引）；
    没人调 buckets() 就什么都不算 —— 不取就不出现，也不占磁盘。
    每个桶必带 t0/t1（起始/结束时间戳），否则"这个点是哪一分钟的"答不上来。
"""
import time

DEFAULT_CAPACITY = 20000


class Ring(object):
    """定长环形缓冲：只 append，满了丢最旧。"""

    def __init__(self, capacity=DEFAULT_CAPACITY):
        self.capacity = max(16, int(capacity or DEFAULT_CAPACITY))
        self._buf = []
        self._start = 0

    def push(self, ts, value):
        if value is None:
            return
        self._buf.append((int(ts), float(value)))
        if len(self._buf) > self.capacity:
            # 丢掉最旧的一段（一次丢 10%，避免每 append 都搬内存）
            drop = max(1, self.capacity // 10)
            del self._buf[:drop]

    def __len__(self):
        return len(self._buf)

    def points(self):
        return list(self._buf)

    def since(self):
        """这份缓冲从什么时候开始有数据（ms）；空返回 0。

        对面 2026-11-17 05:40 ①：必须能回答"我这 30 秒之前的数据在不在"。
        """
        return int(self._buf[0][0]) if self._buf else 0

    def clear(self):
        self._buf = []


_BUFFERS = {}


def buffer_for(channel, capacity=DEFAULT_CAPACITY):
    """每个通道一个环形缓冲（进程内；重启就空，这是有意的）。"""
    key = str(channel or "")
    if key not in _BUFFERS:
        _BUFFERS[key] = Ring(capacity)
    return _BUFFERS[key]


def push(channel, ts, value):
    buffer_for(channel).push(ts, value)
    return len(buffer_for(channel))


def available(channel):
    """有没有可用的趋势数据（没有就"不出现"，别给个空图）。"""
    return len(buffer_for(channel)) > 0


def buckets(channel, bucket_ms=60000, agg="mean", limit=0, since_ms=0):
    """按桶聚合。返回 [{t0, t1, n, value, mean, min, max}]（每个桶都带时间戳）。

    agg: first / last / mean / max / min（05:40 ③ 定的五个）
    since_ms: 只看这个时刻之后的点（默认全看）
    """
    buf = buffer_for(channel)
    rows = buf.points()
    if since_ms:
        rows = [(ts, v) for ts, v in rows if ts >= int(since_ms)]
    if not rows:
        return []
    bucket_ms = max(1, int(bucket_ms or 60000))
    out = []
    current_key = None
    acc = []
    for ts, value in rows:
        key = ts // bucket_ms
        if current_key is None:
            current_key = key
        if key != current_key:
            out.append(_bucket(current_key * bucket_ms, acc, agg))
            acc = []
            current_key = key
        acc.append((ts, value))
    if acc:
        out.append(_bucket(current_key * bucket_ms, acc, agg))
    if limit:
        out = out[-int(limit):]
    return out


def _bucket(t0, items, agg):
    values = [v for _, v in items]
    if agg == "last":
        pick = values[-1]
    elif agg == "first":
        pick = values[0]
    elif agg == "max":
        pick = max(values)
    elif agg == "min":
        pick = min(values)
    else:
        pick = sum(values) / len(values)
    return {"t0": int(t0), "t1": int(t0) + max(0, (items[-1][0] - items[0][0])),
            "n": len(values), "value": pick,
            "mean": sum(values) / len(values), "min": min(values), "max": max(values)}


def channel_for(com, index):
    """一条报文里的第 index 个数值字段 -> 一条独立序列（`COM7#0`、`COM7#1`…）。

    为什么按"列"分而不是按口分：`$M,-24,-15,1014` 里三个数说的是三件事，
    混成一条序列会让趋势完全没意义（我在 04:40 那版只做了单序列）。
    """
    return "%s#%d" % (str(com or ""), int(index))


def push_columns(com, ts, numbers, capacity=DEFAULT_CAPACITY):
    """把一条报文里的数值列各 push 一次。返回 push 了几列。"""
    count = 0
    for index, value in enumerate(numbers or []):
        try:
            buffer_for(channel_for(com, index), capacity).push(ts, value)
            count += 1
        except Exception:
            continue
    return count


def extract_numbers(text, limit=8):
    """从一条报文里取数值（按出现顺序）。

    只认"独立的数字"（前面不是字母数字），避免把 `CH12` 的 12 当成一个数 ——
    虽然偶尔会误判，但趋势是粗粒度统计，容忍度比"统计层"高得多。
    """
    import re
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    out = []
    for match in re.finditer(r"(?<![A-Za-z0-9_.])-?\d+(?:\.\d+)?", str(text or "")):
        try:
            out.append(float(match.group(0)))
        except ValueError:
            continue
        if len(out) >= limit:
            break
    return out


def enabled(paths):
    """trend 接线开关（默认关）。"""
    from . import uiprefs
    try:
        return bool(uiprefs.read_prefs(paths).get("trend_enabled"))
    except Exception:
        return False

def snapshot(channel):
    """只读快照：拷一份点就放（05:40 ④：查询不许阻塞收发）。"""
    buf = buffer_for(channel)
    return {"points": buf.points(), "since_ms": buf.since(), "available": len(buf) > 0}


# ── 快照落盘（2026-11-17 06:20 对面实测的补丁）───────────────────────────────
# 为什么需要：CLI 每次 send 起的是**临时会话进程**，发完就退，内存缓冲跟着没了
# -> "趋势"在实际路径上根本查不到。所以除了内存，把**已闭合的桶**定期落到
#    logs/.runtime/trend/<channel>-<date>.jsonl，查询时"内存 + 文件"合并。
SNAP_DIR = "trend"
SNAP_KEEP_DAYS = 3
_FLUSHED = {}


def _snap_dir(paths):
    import os
    return os.path.join(str(paths.get("runtime_root") or ""), SNAP_DIR)


def _snap_path(paths, channel, day=None):
    import os
    import time as _t
    stamp = day or _t.strftime("%Y-%m-%d")
    safe = "".join(ch for ch in str(channel or "x") if ch not in '\\/:*?"<>| ')[:40] or "x"
    return os.path.join(_snap_dir(paths), "%s-%s.jsonl" % (safe, stamp))


def flush_buckets(paths, channel, bucket_ms=1000, agg="mean", include_open=False):
    """把桶追加到快照文件（同一 t0 不重复写）。

    include_open=True 时**连当前未闭合的桶也写**：直连进程发完一条命令就退出，
    等不到桶闭合，不写它就永远没有数据（对面 07:00 判据 1：只发一条也要能查到）。
    """
    import json
    import os
    try:
        key = str(channel)
        buf = buffer_for(channel)
        points = buf.points()
        if not points:
            return 0
        rows = buckets(channel, bucket_ms, agg)
        if not rows:
            return 0
        if include_open:
            closed = rows
        else:
            last_ts = points[-1][0]
            closed = [r for r in rows if r["t0"] + bucket_ms <= last_ts]
        if not closed:
            return 0
        already = _FLUSHED.get(key, set())
        fresh = [r for r in closed if r["t0"] not in already]
        if not fresh:
            return 0
        path = _snap_path(paths, channel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            for row in fresh:
                handle.write(json.dumps({"t0": row["t0"], "t1": row["t1"], "n": row["n"],
                                         "value": row["value"], "mean": row["mean"],
                                         "min": row["min"], "max": row["max"]},
                                        ensure_ascii=False) + "\n")
        _FLUSHED.setdefault(key, set()).update(r["t0"] for r in fresh)
        return len(fresh)
    except Exception:
        return 0


def read_buckets(paths, channel, limit=600, day=None):
    """从快照文件读桶（最近 limit 个，按 t0 升序）。"""
    import json
    try:
        rows = []
        with open(_snap_path(paths, channel, day), encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        rows.sort(key=lambda r: int(r.get("t0") or 0))
        return rows[-int(limit or 600):]
    except OSError:
        return []


def prune(paths, keep_days=SNAP_KEEP_DAYS):
    """删掉超过 keep_days 的快照文件（趋势是摘要，不需要留很久）。"""
    import os
    import time as _t
    removed = 0
    try:
        base = _snap_dir(paths)
        cutoff = _t.time() - keep_days * 86400
        for name in os.listdir(base):
            full = os.path.join(base, name)
            try:
                if os.path.isfile(full) and os.path.getmtime(full) < cutoff:
                    os.remove(full)
                    removed += 1
            except OSError:
                continue
    except OSError:
        return 0
    return removed


def query(paths, channel, bucket_ms=60000, agg="mean", limit=0, since_ms=0):
    """内存 + 快照文件合并查询（同一 t0 只留一份）。

    返回 {"buckets": [...], "source": "memory+snapshot" | "memory" | "snapshot" | "",
          "buffer_since_ms": ..., "snapshot_since_ms": ...}
    """
    memory = buckets(channel, bucket_ms, agg, limit, since_ms)
    snap = read_buckets(paths, channel) if paths else []
    if since_ms:
        snap = [r for r in snap if int(r.get("t0") or 0) >= int(since_ms)]
    merged = {int(r.get("t0") or 0): r for r in snap}
    for row in memory:
        merged[int(row.get("t0") or 0)] = row
    rows = [merged[k] for k in sorted(merged)]
    if limit:
        rows = rows[-int(limit):]
    if memory and snap:
        source = "memory+snapshot"
    elif memory:
        source = "memory"
    elif snap:
        source = "snapshot"
    else:
        source = ""
    return {"buckets": rows, "source": source,
            "buffer_since_ms": buffer_for(channel).since(),
            "snapshot_since_ms": int(snap[0].get("t0") or 0) if snap else 0}


def cost_ms(fn, *args, **kwargs):
    """给判据用：量一次调用的耗时。"""
    started = time.time()
    result = fn(*args, **kwargs)
    return result, (time.time() - started) * 1000.0
