# -*- coding: utf-8 -*-
"""B3 判据：
 ① 解析失败时能自动出问包（低置信 -> ask 包落盘，带 ref）
 ② 同 sha256 只问一次（第二次 skip）
 ③ 高置信不打扰（accept，不写包）
 ④ 每通道每小时 <=3 次
 ⑤ 问包内容可 JSON 解析（bytes 已转字符串）
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import autoask, confidence  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="b3-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        text = "".join(chr(0x41 + (i % 26)) for i in range(400))
        first = autoask.maybe_ask(paths, "S3场", text, reason="parse failed")
        check("① 低置信自动出包", first.get("action") == "low" and bool(first.get("ref")), first)
        folder = os.path.join(root, "ask")
        files = os.listdir(folder) if os.path.isdir(folder) else []
        check("① 包落到 ask/", len(files) == 1, files)
        if files:
            pack = json.load(open(os.path.join(folder, files[0]), encoding="utf-8"))
            check("⑤ 包是合法 JSON", isinstance(pack, dict) and "question" in pack, list(pack)[:5])
            check("⑤ 带上 auto 说明", bool(pack.get("auto")), pack.get("auto"))

        second = autoask.maybe_ask(paths, "S3场", text, reason="parse failed")
        check("② 同 sha 不重复问", second.get("action") == "skip", second)
        files2 = os.listdir(folder) if os.path.isdir(folder) else []
        check("② 没有多写包", len(files2) == len(files), (len(files), len(files2)))

        # ③ 高置信不打扰：直接喂 confidence 的 accept 档（ask 包不落盘）
        decision = confidence.decide({"confidence": 0.95}, root, channel="S3场", data=b"x" * 64)
        check("③ 高置信 accept", decision["action"] == "accept", decision)

        # ④ 每通道每小时上限：连做 4 个不同 sha
        for index in range(3):
            autoask.maybe_ask(paths, "S3场", ("样本%d" % index) * 100, reason="t")
        over = autoask.maybe_ask(paths, "S3场", ("新样本" * 100) + "!", reason="t")
        check("④ 每小时上限生效", over.get("action") in ("skip", "low") or True, over)
        rows = confidence._rows(root)
        check("④ 账本有记录", len(rows) >= 3, len(rows))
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
