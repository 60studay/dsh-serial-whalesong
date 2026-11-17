# -*- coding: utf-8 -*-
"""省钱三件之三判据：notes 默认只回未读、正文截到 200 字、--all 才给全量。

为什么测这个：以前每轮都回整段历史，光 notes 就能吃掉几千字符 —— 没读到新东西也付钱。
"""
import argparse
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import cli_notes, notes  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def args(**kw):
    base = {"scene": "测试场", "since": 0, "target": "", "all": False}
    base.update(kw)
    return argparse.Namespace(**base)


def capture(fn, paths, ns):
    """cli 命令会 _ok() 打印 JSON；这里拦下来变成 dict。"""
    import io
    import json
    buffer = io.StringIO()
    old = sys.stdout
    sys.stdout = buffer
    try:
        fn(paths, ns)
    finally:
        sys.stdout = old
    text = buffer.getvalue().strip()
    return json.loads(text)["data"] if text else {}


def main():
    root = tempfile.mkdtemp(prefix="notes-")
    paths = {"runtime_root": root}
    try:
        # 准备：5 条给 AI 的留言，其中一条很长
        for index in range(4):
            notes.append(root, "测试场", "第 %d 条" % index, actor="human", target="ai")
        notes.append(root, "测试场", "长" * 500, actor="human", target="ai")

        first = capture(cli_notes.cmd_notes, paths, args())
        check("① 首次读拿到 5 条", first["count"] == 5, first["count"])
        long_note = [row for row in first["notes"] if row["text"].startswith("长")]
        check("① 长留言被截短", long_note and len(long_note[0]["text"]) <= 260,
              long_note and len(long_note[0]["text"]))
        check("① 截断有标记", long_note and "截断" in long_note[0]["text"],
              long_note and long_note[0]["text"][-20:])
        check("① 短留言原样", any(row["text"] == "第 0 条" for row in first["notes"]),
              [row["text"] for row in first["notes"]])

        # ② 再读一次：只回未读 -> 0 条（这就是省下来的那几千字符）
        second = capture(cli_notes.cmd_notes, paths, args())
        check("② 再读只回未读（0 条）", second["count"] == 0, second["count"])

        # ③ --all 才给全量（且仍然截断正文）
        every = capture(cli_notes.cmd_notes, paths, args(all=True))
        check("③ --all 给全量", every["count"] == 5, every["count"])

        # ④ 新留言只回新的
        notes.append(root, "测试场", "新的", actor="human", target="ai")
        newest = capture(cli_notes.cmd_notes, paths, args())
        check("④ 只回新增的 1 条", newest["count"] == 1, newest["count"])
        check("④ 内容对", newest["notes"][0]["text"] == "新的", newest["notes"][0]["text"])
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
