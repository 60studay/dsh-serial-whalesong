# -*- coding: utf-8 -*-
"""判据（对面 23:50）：代码/提示里不许出现自家设备的写死示例。

扫描 ask_ai.py 的 how_to_answer 与几个模块的注释，不得出现 $P / $M / yaw / CH1 这类具体名。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import ask_ai  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    hint = ask_ai.pack(b"\x01\x02\x03" * 40)["how_to_answer"]
    for word in ("$P", "$M", "yaw", "pitch"):
        check("① how_to_answer 不含 %s" % word, word not in hint, hint[:80])
    check("① 用中性占位", "<标签>" in hint and "<字段名>" in hint, hint[:80])

    for name in ("fieldview.py", "parse.py", "segment.py", "segments.py"):
        path = os.path.join(HERE, "serial_bridge", name)
        if not os.path.isfile(path):
            continue
        text = io.open(path, encoding="utf-8").read()
        bad = [word for word in ("$P,", "yaw") if word in text]
        check("② %s 注释/示例已中性化" % name, not bad, bad)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
