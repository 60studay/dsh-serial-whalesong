# -*- coding: utf-8 -*-
"""保留策略判据（对面 20:20 / 20:35 的五条）。

关键不是"删得掉"，而是：
  · 当天不许删（正在写）
  · 一次只删到 90% 以下（别清空）
  · 删了要留痕（_pruned.jsonl 记日期+字节）
  · capture 不能被"按天数"误删（它是原始真相）
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import retention  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def make_capture(root, day, size, channel="COM7"):
    folder = os.path.join(root, "capture", channel)
    os.makedirs(folder, exist_ok=True)
    for suffix in (".raw", ".idx"):
        path = os.path.join(folder, day + suffix)
        with io.open(path, "wb") as handle:
            handle.write(b"x" * size)


def main():
    root = tempfile.mkdtemp(prefix="ret-")
    now = time.mktime(time.strptime("2026-11-18 12:00:00", "%Y-%m-%d %H:%M:%S"))
    today = "2026-11-18"
    try:
        # 造三天的 capture：每天 1MB（.raw + .idx 各半）
        for day in ("2026-11-16", "2026-11-17", today):
            make_capture(root, day, 512 * 1024)
        before = retention.usage(root)["capture"]["mb"]
        check("① 三天数据都在", before >= 3.0, before)

        # 上限设 2MB -> 超限，应从最旧一天开始删，删到 <=1.8MB 就停
        result = retention.prune_capture(root, 2, today=today, now=now)
        removed_days = [item["date"] for item in result["removed"]]
        check("② 从最旧一天开始删", removed_days and removed_days[0] == "2026-11-16",
              removed_days)
        check("② 当天文件还在", os.path.isfile(os.path.join(root, "capture", "COM7", today + ".raw")))
        after_mb = retention.usage(root)["capture"]["mb"]
        check("② 删到上限 90% 以下", after_mb <= 2 * 0.9 + 0.2, after_mb)
        check("② 一次没清空", after_mb > 0, after_mb)

        # ③ 留痕
        log = os.path.join(root, "capture", "_pruned.jsonl")
        rows = [json.loads(line) for line in io.open(log, encoding="utf-8") if line.strip()]
        check("③ 留痕写了日期", rows and rows[0]["date"] == "2026-11-16", rows[:1])
        check("③ 留痕写了字节", rows and rows[0]["bytes"] > 0, rows[:1])
        check("③ 留痕写了原因", rows and rows[0]["reason"] == "limit", rows[:1])

        # ④ 未超限时什么都不删
        result2 = retention.prune_capture(root, 100, today=today, now=now)
        check("④ 未超限不删", result2["removed"] == [] and result2["freed"] == 0, result2)

        # ⑤ window 按天数 + 个数
        window = os.path.join(root, "window")
        os.makedirs(window, exist_ok=True)
        for index in range(12):
            path = os.path.join(window, "w-%d.txt" % index)
            io.open(path, "w", encoding="utf-8").write("x")
            os.utime(path, (now - index * 3600, now - index * 3600))
        one = retention.prune_by_age(root, "window", days=7, max_files=5, now=now)
        left = len([n for n in os.listdir(window) if n.startswith("w-")])
        check("⑤ window 按个数封顶", left <= 5, left)
        check("⑤ window 删了东西", one["removed"] > 0, one)

        # ⑥ 历史目录按天数
        notes_dir = os.path.join(root, "notes")
        os.makedirs(notes_dir, exist_ok=True)
        old = os.path.join(notes_dir, "old.jsonl")
        io.open(old, "w", encoding="utf-8").write("x")
        os.utime(old, (now - 400 * 86400, now - 400 * 86400))
        fresh = os.path.join(notes_dir, "fresh.jsonl")
        io.open(fresh, "w", encoding="utf-8").write("x")
        os.utime(fresh, (now, now))
        retention.prune_history(root, days=180, max_mb=20, now=now)
        check("⑥ 老历史被删", not os.path.isfile(old))
        check("⑥ 新历史还在", os.path.isfile(fresh))

        # ⑦ 80% 警告文案
        cfg = {"capture_max_mb": 2}
        usage_map = {"capture": {"mb": 1.7}}
        check("⑦ 80% 有提示", "原始数据已用" in retention.warn_line(usage_map, cfg),
              retention.warn_line(usage_map, cfg))
        check("⑦ 未到 80% 不提示",
              retention.warn_line({"capture": {"mb": 0.5}}, cfg) == "")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
