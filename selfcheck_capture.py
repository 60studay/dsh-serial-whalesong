# -*- coding: utf-8 -*-
"""任务 1 判据：capture 落盘对拍 / 写者唯一 / 3 万行区间查 <100ms。

三条判据来自 2026-11-16 派工表：
    ① 落盘字节 = 输入字节（sha256 对拍）
    ② 同通道只允许一个写者（第二个实例只读）
    ③ 3 万行查 3 秒 < 100ms（区间检索走 .idx 二分，不是逐行扫）
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="capture-")
    paths = {"runtime_root": root}
    channel = "COM7"
    try:
        # ① 默认关：没开时一个字节都不写
        check("默认关闭", capture.enabled(paths) is False)
        check("关着时 record 返回 0",
              capture.record(paths, channel, b"\x01\x02") == 0)
        check("关着时没有 capture 目录",
              not os.path.isdir(os.path.join(root, "capture")))

        uiprefs.write_prefs(paths, {"capture_enabled": True})
        check("能打开", capture.enabled(paths) is True)

        # ② 落盘字节 = 输入字节（sha256 对拍）
        chunks = [b"$P,1,2,3\r\n", b"\x00\xff\x1c", "中文".encode("utf-8")]
        written = 0
        for index, chunk in enumerate(chunks):
            written += capture.record(paths, channel, chunk, ts=time.time() + index)
        total = sum(len(c) for c in chunks)
        check("record 返回写入字节数", written == total, "%d vs %d" % (written, total))

        raw_dir = capture.channel_dir(paths, channel)
        raw_files = [n for n in os.listdir(raw_dir) if n.endswith(".raw")]
        check("只生成一个当天文件", len(raw_files) == 1, raw_files)
        raw_path = os.path.join(raw_dir, raw_files[0])
        on_disk = io.open(raw_path, "rb").read()
        check("落盘字节与输入完全一致", on_disk == b"".join(chunks))
        check("sha256 对拍",
              hashlib.sha256(on_disk).hexdigest() == hashlib.sha256(b"".join(chunks)).hexdigest())
        idx_rows = capture._read_idx(os.path.join(raw_dir, raw_files[0][:-4] + ".idx"))
        check("索引条数 = 段数", len(idx_rows) == len(chunks), len(idx_rows))
        check("索引偏移正确", [r["o"] for r in idx_rows] == [0, 10, 13], [r["o"] for r in idx_rows])

        # ③ 写者唯一：owner 指向另一个活进程 -> 只读
        owner_path = os.path.join(raw_dir, capture.OWNER_NAME)
        io.open(owner_path, "w", encoding="utf-8").write(
            json.dumps({"pid": os.getppid(), "started_at": time.time()}))
        before = os.path.getsize(raw_path)
        blocked = capture.record(paths, channel, b"SHOULD-NOT-WRITE")
        check("第二个写者被挡住", blocked == 0, blocked)
        check("只读时字节没变", os.path.getsize(raw_path) == before)
        os.remove(owner_path)          # 收回所有权

        # ④ 3 万行区间查 < 100ms
        big_dir = capture.channel_dir(paths, "BIG")
        os.makedirs(big_dir, exist_ok=True)
        big_raw = os.path.join(big_dir, time.strftime("%Y-%m-%d") + ".raw")
        big_idx = big_raw[:-4] + ".idx"
        with io.open(big_raw, "wb") as handle:
            handle.write(b"X" * 30000)
        base = int(time.time() * 1000)
        with io.open(big_idx, "w", encoding="utf-8", newline="\n") as handle:
            for i in range(30000):
                handle.write("%d,1,%d\n" % (i, base + i))
        # ④ 3 万行区间查 < 100ms（跑 3 次取最好：机器被别的活占着时单次会飘）
        best_ms = None
        for _ in range(3):
            started = time.time()
            got = capture.read({"runtime_root": root}, "BIG", from_ms=base + 20000,
                               to_ms=base + 20010)
            cost_ms = (time.time() - started) * 1000
            best_ms = cost_ms if best_ms is None else min(best_ms, cost_ms)
        check("3 万行区间查 <100ms", best_ms < 100, "%.1fms" % best_ms)
        check("区间取到 11 条", len(got["chunks"]) == 11, len(got["chunks"]))
        check("区间内容正确", got["chunks"][0]["bytes"] == b"X")

        # ⑤ stats 能给人看
        stats = capture.stats(paths, channel)
        check("stats 有字节数", stats["raw_bytes"] == total, stats)
        check("stats 带 sha256 指纹", len(stats["sha256_head"]) == 16, stats["sha256_head"])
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
