# -*- coding: utf-8 -*-
"""F3 判据：kb_search 只读检索（命中排序 / 跳过目录 / 空查询 / 不越界）。"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import kb  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    io.open(path, "w", encoding="utf-8", newline="\n").write(text)


def main():
    root = tempfile.mkdtemp(prefix="kb-")
    try:
        write(os.path.join(root, "docs", "规则.md"),
              "# 预算规则\n\n每批最多 3 条待办。\n交付时要点编号。\n")
        write(os.path.join(root, "protocols", "甲板", "protocol.md"),
              "# 甲板\n\n## 指令\n\n| 命令 | 说明 |\n|---|---|\n| A | 前进 |\n")
        write(os.path.join(root, "logs", "噪音.md"), "# 预算规则\n不该被搜到\n")
        write(os.path.join(root, "node_modules", "x.md"), "# 预算规则\n不该被搜到\n")

        hits = kb.search(root, "预算规则", limit=5)
        files = [h["file"] for h in hits]
        check("① 命中标题行", any("docs" in f for f in files), files)
        check("② 标题行排前面", hits and hits[0]["text"].startswith("#"), hits[:1])
        check("③ 跳过 logs/", not any("logs" in f for f in files), files)
        check("④ 跳过 node_modules/", not any("node_modules" in f for f in files), files)

        multi = kb.search(root, "每批 待办", limit=5)
        check("⑤ 多关键词命中", bool(multi), multi)
        check("⑥ 空查询返回空", kb.search(root, "   ", limit=5) == [])

        limits = kb.search(root, "的", limit=1)
        check("⑦ limit 生效", len(limits) <= 1, len(limits))

        none = kb.search(root, "绝对不存在的词xyzzy", limit=5)
        check("⑧ 无命中返回空", none == [], none)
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
