# -*- coding: utf-8 -*-
"""【3】判据（对面 02:50 三条）：
 1. 空闲 10 分钟 -> 目录里约 60 条 bytes=0，且 reason 正确
 2. 查询该区间返回"无数据"说明，而不是"文件不存在/空"
 3. 两种空必须区分（silence vs listen_gap），复盘不许混
另外再验一条铁律：空记录**不写进 capture**。
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, silence  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="n3-")
    paths = {"runtime_root": root, "log_root": root}
    now = time.time()
    try:
        # ① 造 10 分钟空闲：60 桶 × 10 秒
        start = now - 600
        for index in range(60):
            silence.append(root, start + index * 10, start + (index + 1) * 10,
                           "silence", "COM7")
        rows = silence.rows(root)
        check("① 10 分钟约 60 条", 58 <= len(rows) <= 62, len(rows))
        check("① 全是 bytes=0", all(row["bytes"] == 0 for row in rows))
        check("① reason 正确", all(row["reason"] == "silence" for row in rows))

        # ③ 两种空区分
        silence.append(root, now - 20, now - 10, "listen_gap", "COM7")
        summary = silence.summarize(root, start, now + 1)
        check("③ 摘要里两种空都点名", "设备没说话" in summary and "让口" in summary, summary)
        got = silence.describe(root, start, now + 1, channel="COM7")
        check("③ 条数分开统计", got["silence"] == 60 and got["listen_gap"] == 1,
              (got["silence"], got["listen_gap"]))

        # ② 查询给"说明"，不是"文件不存在"
        empty = silence.describe(root, 0, now - 3600)
        check("② 无记录时给说明", empty["empty"] and "没有空档记录" in empty["message"], empty)

        # 铁律：空记录只进 state/silence.jsonl，不进 capture
        capture.record(paths, "COM7", b"real-bytes", passive=False)
        check("④ 空档目录在 state/ 下",
              os.path.isfile(os.path.join(root, "state", "silence.jsonl")))
        inside = []
        for dirpath, _d, names in os.walk(os.path.join(root, "capture")):
            inside += [name for name in names if "silence" in name]
        check("④ capture 里没有空档文件", not inside, inside)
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
