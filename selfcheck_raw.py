# -*- coding: utf-8 -*-
"""任务 2 判据：跨天区间检索正确、带 ts_source / max_error_ms、limit 生效。

为什么单独一个自检：capture 只证"写对了"，这里证"能按时间取回来"——
两者失败起来完全不同（写错是数据坏，查错是索引/边界坏）。
"""
import datetime
import hashlib
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def write_day(root, channel, day_str, chunks):
    """按 capture 的格式手写一天的数据。chunks = [(ts_ms, bytes)]"""
    base = capture.channel_dir({"runtime_root": root}, channel)
    os.makedirs(base, exist_ok=True)
    raw_path = os.path.join(base, day_str + ".raw")
    idx_path = os.path.join(base, day_str + ".idx")
    offset = 0
    with io.open(raw_path, "wb") as raw, io.open(idx_path, "w", encoding="utf-8", newline="\n") as idx:
        for ts_ms, data in chunks:
            raw.write(data)
            idx.write("%d,%d,%d\n" % (offset, len(data), ts_ms))
            offset += len(data)
    return raw_path


def main():
    root = tempfile.mkdtemp(prefix="raw-")
    paths = {"runtime_root": root}
    channel = "COM7"
    try:
        uiprefs.write_prefs(paths, {"capture_enabled": True})
        today = datetime.date.today()
        yesterday = today - datetime.timedelta(days=1)
        y_str, t_str = yesterday.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")

        def bounds(day):
            start = datetime.datetime.combine(day, datetime.time())
            return int(start.timestamp() * 1000)

        y0 = bounds(yesterday)
        t0 = bounds(today)
        write_day(root, channel, y_str, [(y0 + 1000, b"AAA"), (y0 + 5000, b"BBB")])
        write_day(root, channel, t_str, [(t0 + 2000, b"CCC")])

        # ① 跨天：从昨天 0 点到现在，三段都要按时间顺序回来
        got = capture.read_any(paths, channel, y0, t0 + 10000)
        check("跨天取到 3 段", len(got["chunks"]) == 3, len(got["chunks"]))
        check("顺序按时间", [c["bytes"] for c in got["chunks"]] == [b"AAA", b"BBB", b"CCC"],
              [c["bytes"] for c in got["chunks"]])
        check("字节数正确", got["bytes"] == 9, got["bytes"])
        check("ts_source = host_rx", got["ts_source"] == "host_rx", got["ts_source"])
        check("max_error_ms = 连续流内最大间隔（跨天静默不算）", got["max_error_ms"] == 4000,
              got["max_error_ms"])

        # ② 只取昨天：不能把今天带进来
        only_y = capture.read_any(paths, channel, y0, t0 - 1)
        check("只查昨天只有 2 段", len(only_y["chunks"]) == 2, len(only_y["chunks"]))
        check("只查昨天没今天的数据",
              all(c["bytes"] != b"CCC" for c in only_y["chunks"]))

        # ③ 只取今天
        only_t = capture.read_any(paths, channel, t0, t0 + 10000)
        check("只查今天只有 1 段", len(only_t["chunks"]) == 1, len(only_t["chunks"]))

        # ④ limit 生效并标 truncated
        lim = capture.read_any(paths, channel, y0, t0 + 10000, limit=2)
        check("limit=2 只给 2 段", len(lim["chunks"]) == 2, len(lim["chunks"]))
        check("limit 命中标 truncated", lim["truncated"] is True)

        # ⑤ from_ms=0 不炸（Windows mktime 曾在这里 OverflowError）
        try:
            loose = capture.read_any(paths, channel, 0, 0)
            check("from_ms=0 不抛异常", True)
            check("from_ms=0 取到今天", len(loose["chunks"]) >= 1, len(loose["chunks"]))
        except Exception as exc:
            check("from_ms=0 不抛异常", False, repr(exc))

        # ⑥ 空通道不炸
        empty = capture.read_any(paths, "NOSUCH", 0, 0)
        check("空通道返回空", empty["chunks"] == [] and empty["bytes"] == 0)

        # ⑦ 字节完整性：取回来的拼起来 == 原文件
        raw_today = os.path.join(capture.channel_dir(paths, channel), t_str + ".raw")
        raw_all = io.open(raw_today, "rb").read()
        check("今天取回内容与原文件一致",
              b"".join(c["bytes"] for c in only_t["chunks"]) == raw_all)
        check("sha256 一致",
              hashlib.sha256(b"".join(c["bytes"] for c in only_t["chunks"])).hexdigest()
              == hashlib.sha256(raw_all).hexdigest())
    finally:
        shutil.rmtree(root, ignore_errors=True)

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
