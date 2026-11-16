# -*- coding: utf-8 -*-
"""任务 9 接线的判据：开关、按列 push、异常不外溢、容量上限。"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import trend, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="trendpush-")
    paths = {"runtime_root": root}
    try:
        # ① 默认关
        check("① 默认关", trend.enabled(paths) is False)
        uiprefs.write_prefs(paths, {"trend_enabled": True})
        check("① 能打开", trend.enabled(paths) is True)

        # ② 按列 push：$M,-24,-15,1014 -> 三条独立序列
        numbers = trend.extract_numbers("$M,-24,-15,1014")
        check("② 取到 3 个数", numbers == [-24.0, -15.0, 1014.0], numbers)
        trend.push_columns("COM7", 1000.0, numbers, capacity=100)
        third = trend.buckets(trend.channel_for("COM7", 2), bucket_ms=1000)
        check("② 第 3 列能查到", third and third[0]["value"] == 1014.0, third)
        first = trend.buckets(trend.channel_for("COM7", 0), bucket_ms=1000)
        check("② 第 1 列独立", first and first[0]["value"] == -24.0, first)

        # ③ 文本里带字段名也能取（CH12 的 12 不该被当成数）
        nums = trend.extract_numbers("CH12 T=100 A=0 O=78 d=0")
        check("③ 不把 CH12 的 12 当数", 12.0 not in nums, nums)
        check("③ 取到 T/A/O/d", nums == [100.0, 0.0, 78.0, 0.0], nums)

        # ④ 容量上限：推 6000 条只留 5000
        buf = trend.buffer_for("CAP#0", 5000)
        for i in range(6000):
            buf.push(1000 + i, i)
        check("④ 容量上限生效", len(buf) <= 5000, len(buf))

        # ⑤ 异常不外溢：坏输入不抛
        try:
            trend.push_columns("X", None, [None, "bad", 3], capacity=10)
            check("⑤ 坏输入不抛", True)
        except Exception as exc:
            check("⑤ 坏输入不抛", False, repr(exc))

        # ⑥ 非数值不 push
        trend.buffer_for("EMPTY#0", 10).clear()
        trend.push_columns("EMPTY", 1000, [], capacity=10)
        check("⑥ 空列表不产生序列", trend.available("EMPTY#0") is False)
        # ⑦ 06:20 补丁：快照落盘 + 合并查询（临时会话退了也要能查到）
        chan = trend.channel_for("SNAP", 0)
        buf = trend.buffer_for(chan, 5000)
        for i in range(60):
            buf.push(1000 * (i + 1), i)          # 1 秒一个点，跨 60 个桶
        flushed = trend.flush_buckets(paths, chan, bucket_ms=1000)
        check("⑦ 闭合桶落盘", flushed >= 50, flushed)
        check("⑦ 快照文件读得到", len(trend.read_buckets(paths, chan)) >= 50)
        trend.buffer_for(chan, 5000).clear()     # 模拟"临时会话进程退了"
        merged = trend.query(paths, chan, bucket_ms=1000)
        check("⑦ 内存清了仍能查到（来自快照）", merged["source"] == "snapshot", merged["source"])
        check("⑦ 合并结果带 t0/t1", "t0" in merged["buckets"][0], merged["buckets"][0])
        trend.buffer_for(chan, 5000).push(61000, 99)
        both = trend.query(paths, chan, bucket_ms=1000)
        t0s = [int(r["t0"]) for r in both["buckets"]]
        check("⑦ 内存+快照无重复桶", len(t0s) == len(set(t0s)), len(t0s) - len(set(t0s)))
        empty = trend.query(paths, "NOPE#0", bucket_ms=1000)
        check("⑦ 什么都没有 -> 空结果（CLI 翻成 no_snapshot）",
              empty["buckets"] == [] and empty["source"] == "", empty["source"])
    finally:
        shutil.rmtree(root, ignore_errors=True)
        for name in list(trend._BUFFERS):
            trend._BUFFERS.pop(name, None)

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
