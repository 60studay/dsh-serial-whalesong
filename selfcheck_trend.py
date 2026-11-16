# -*- coding: utf-8 -*-
"""任务 9 判据：不取就不出现、每桶带时间戳、耗时 <20ms、环形缓冲不无限涨。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import trend  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    # ① 不取就不出现：没有数据时 available=False、buckets 为空
    check("① 空缓冲不可用", trend.available("NOPORT") is False)
    check("① 空缓冲取桶为空", trend.buckets("NOPORT") == [])

    # ② 推数据后可用；每桶带 t0/t1
    buf = trend.buffer_for("P")
    # 对齐到整分钟再推：否则 120 秒可能跨 3 个分钟边界（判据会误报）
    base = (1_700_000_000_000 // 60000) * 60000
    for i in range(120):
        trend.push("P", base + i * 1000, 100 + i)
    check("② 有数据后可用", trend.available("P") is True)
    got = trend.buckets("P", bucket_ms=60000)
    check("② 两个 60 秒桶", len(got) == 2, len(got))
    check("② 每桶都有 t0/t1", all("t0" in b and "t1" in b for b in got), got[0])
    check("② 桶内条数正确", sum(b["n"] for b in got) == 120, [b["n"] for b in got])
    check("② 均值落在合理区间", 100 <= got[0]["mean"] <= 220, got[0]["mean"])

    # ③ 性能：1 万个点分桶 < 20ms
    big = trend.buffer_for("BIG")
    for i in range(10000):
        big.push(base + i * 100, i % 500)
    got_big, cost = trend.cost_ms(trend.buckets, "BIG", bucket_ms=1000)
    check("③ 1 万点分桶 < 20ms", cost < 20, "%.2fms" % cost)
    check("③ 桶数合理", len(got_big) >= 9, len(got_big))

    # ④ 环形缓冲不无限涨
    small = trend.buffer_for("SMALL", capacity=100)
    for i in range(1000):
        small.push(base + i, i)
    check("④ 容量受限", len(small) <= 100, len(small))
    check("④ 留的是最新数据", small.points()[-1][1] == 999.0, small.points()[-1])

    # ⑤ agg 变体
    last = trend.buckets("P", bucket_ms=600000, agg="last")[0]
    check("⑤ last = 桶内最后一条", last["value"] == 219.0, last["value"])
    peak = trend.buckets("P", bucket_ms=600000, agg="max")[0]
    check("⑤ max = 桶内最大", peak["value"] == 219.0, peak["value"])

    # ⑥ limit 取最近 N 桶
    limited = trend.buckets("BIG", bucket_ms=1000, limit=3)
    check("⑥ limit 生效", len(limited) == 3, len(limited))

    # ⑦ 时间戳单调（桶按时间升序，不乱序）
    times = [b["t0"] for b in got_big]
    check("⑦ 桶按时间升序", times == sorted(times), times[:5])

    # ⑧ 05:40 新增：agg=first/min、since_ms、buffer_since、snapshot 只读
    check("⑧ agg=first", trend.buckets("P", bucket_ms=600000, agg="first")[0]["value"] == 100.0,
          trend.buckets("P", bucket_ms=600000, agg="first")[0]["value"])
    check("⑧ agg=min", trend.buckets("P", bucket_ms=600000, agg="min")[0]["value"] == 100.0)
    since = trend.buckets("P", bucket_ms=60000, since_ms=base + 100000)
    check("⑧ since_ms 过滤", all(b["t0"] >= base + 60000 for b in since), [b["t0"] for b in since])
    check("⑧ buffer_since 报起点", trend.buffer_for("P").since() == base, trend.buffer_for("P").since())
    snap = trend.snapshot("P")
    check("⑧ snapshot 只读快照带 since", snap["available"] and snap["since_ms"] == base, snap["since_ms"])

    trend.buffer_for("P").clear()
    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
