# -*- coding: utf-8 -*-
"""N21：速查正文 1~2K、含关键命令、工具描述 <=300 字符。"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import helpdoc  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    text = helpdoc.help_text()
    info = helpdoc.stats()
    check("① 正文 1~2K", 800 <= len(text) <= 2000, len(text))
    check("① stats 自报一致", info["chars"] == len(text), info)
    for needle in ("serial_raw", "serial_send", "index", "ai-knobs", "ladder"):
        check("② 含 %s" % needle, needle in text, needle)
    check("③ 有分段标题", text.count("## ") >= 4, text.count("## "))

    tool = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools", "help.js"), encoding="utf-8").read()
    start = tool.index("description:")
    end = tool.index("parameters:")
    desc = tool[start:end]
    check("④ 工具描述 <=300 字符", len(desc) <= 300, len(desc))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
