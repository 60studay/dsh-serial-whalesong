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


def buckets(channel, bucket_ms=60000, agg="mean", limit=0):
    """按桶聚合。返回 [{t0, t1, n, mean, min, max}]（每个桶都带时间戳）。

    agg: mean / last / max（last = 桶内最后一条，适合"当前值"类的量）
    """
    buf = buffer_for(channel)
    rows = buf.points()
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
    elif agg == "max":
        pick = max(values)
    else:
        pick = sum(values) / len(values)
    return {"t0": int(t0), "t1": int(t0) + max(0, (items[-1][0] - items[0][0])),
            "n": len(values), "value": pick,
            "mean": sum(values) / len(values), "min": min(values), "max": max(values)}


def cost_ms(fn, *args, **kwargs):
    """给判据用：量一次调用的耗时。"""
    started = time.time()
    result = fn(*args, **kwargs)
    return result, (time.time() - started) * 1000.0
