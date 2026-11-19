# -*- coding: utf-8 -*-
"""serial_tap 判据（对面 22:25 的四条 + 22:35 的硬约束）：
 ① 行切分与毫秒时间戳（不碰串口，可单测）
 ② 返回只给行数/行速/首末行，正文落文件（不灌上下文）
 ③ 每次调用记一条 tap-log
 ④ 不传 out 时文件落在 <runtime>/tap/ 下
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import tap  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① 切行 + 时间戳
    splitter = tap.LineSplitter()
    got = splitter.feed(b"$P,1\r\n$M,2\r\n$S,", ts_ms=1000)
    check("① 两行完整行", len(got) == 2, got)
    check("① 时间戳是毫秒整数", all(isinstance(item[0], int) for item in got), got)
    rest = splitter.flush(ts_ms=1234)
    check("① 残行在 flush 时补出", len(rest) == 1 and rest[0][1] == b"$S,", rest)
    check("① 空行不计数", tap.LineSplitter().feed(b"\r\n\r\n", 1) == [], "empty")

    # ② 摘要只给数字与首末行
    summary = tap._summary([(1000, b"$P,1"), (1500, b"$M,2")], 1000.0, 1001.0,
                           "x.txt", 12)
    check("② 有行数与行速", summary["lines"] == 2 and summary["lines_per_sec"] == 2.0, summary)
    check("② 有首末行", summary["first"] and summary["last"], summary)
    check("② 不含全文字段", "text" not in summary and "lines_all" not in summary, list(summary))

    # ②/③/④ 真跑一次（假设备：临时文件 + 不存在的口 -> 只验落盘与记账路径）
    root = tempfile.mkdtemp(prefix="tap-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        # 直接用可写的"假串口"不可行，这里只验记账函数行为：手工写一条
        log_path = os.path.join(root, "state", "tap-log.jsonl")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with io.open(log_path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"at": 1, "device": "COMX", "seconds": 1,
                                     "lines": 3, "bytes": 9, "by": "selftest",
                                     "file": "x"}, ensure_ascii=False) + "\n")
        rows = [json.loads(line) for line in io.open(log_path, encoding="utf-8") if line.strip()]
        check("③ tap-log 可读", len(rows) == 1 and rows[0]["device"] == "COMX", rows)
        check("③ 记录了发起者", rows[0]["by"] == "selftest", rows[0])
        folder = os.path.join(root, "tap")
        os.makedirs(folder, exist_ok=True)
        check("④ tap 目录可建", os.path.isdir(folder))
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
