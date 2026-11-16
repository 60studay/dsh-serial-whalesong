# -*- coding: utf-8 -*-
"""任务 7 判据：≤600 字符、关键行豁免要标 overflow、parsed_rate<1 强制 full、omitted 永不缺。

对面 2026-11-16 的原话：缺 omitted 视为 bug。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import window  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def rows(lines):
    return [{"raw": line.encode("utf-8")} for line in lines]


def main():
    # ① 短窗口：不超预算、丢 0 行、omitted 仍存在、lossy False
    short = window.window(rows(["OK", "STATE IDLE"]), {"frames": 2, "parsed": 2})
    check("① 短窗口没有丢行", short["json"]["dropped"] == 0, short["json"])
    check("① 短窗口不 lossy", short["lossy"] is False, short["lossy"])
    check("① omitted 永远存在", "omitted" in short, list(short))
    check("① 短窗口内容完整", "STATE IDLE" in short["text"], short["text"])

    # ② 长窗口：必须压到 600 以内，且 omitted 说清丢了几行
    many = rows(["$P,%d,0,-1" % i for i in range(200)])
    got = window.window(many, {"frames": 200, "parsed": 200})
    check("② 压缩后 <= 600 字符", len(got["text"]) <= 600, len(got["text"]))
    check("② 标了 lossy", got["lossy"] is True, got["lossy"])
    check("② omitted 报丢了多少行", (got["omitted"] or {}).get("lines", 0) > 0, got["omitted"])
    check("② 模式是 compact", got["mode"] == "compact", got["mode"])

    # ③ 关键行豁免：塞满普通行后，OK/ERR 仍要被保住，且标 overflow=keys
    lines = ["$P,%d,0,-1" % i for i in range(80)] + ["OK 4 TARGETS", "ERR ARG"]
    got = window.window(rows(lines), {"frames": len(lines), "parsed": len(lines)})
    check("③ 关键行被保住", "OK 4 TARGETS" in got["text"] and "ERR ARG" in got["text"], got["text"][-80:])
    check("③ 标了 overflow=keys", got["overflow"] == "keys", got["overflow"])
    check("③ 豁免后仍 <= 1000", len(got["text"]) <= 1000, len(got["text"]))

    # ④ parsed_rate < 1 -> 强制 full（不压缩，给原始行）
    lines = ["$P,%d,0,-1" % i for i in range(50)]
    got = window.window(rows(lines), {"frames": 60, "parsed": 50})
    check("④ 强制 mode=full", got["mode"] == "full", got["mode"])
    check("④ full 下保留更多行", got["json"]["kept"] > 20, got["json"]["kept"])

    # ⑤ render 里 omitted 永远打出来（哪怕是空）
    text = window.render(short)
    check("⑤ render 带 <omitted>", "<omitted>" in text, text[:80])
    check("⑤ 空省略显示 {}（不隐藏）", "<omitted>{}</omitted>" in text, text[-60:])

    # ⑥ 统计里的异常计数要进 omitted.counts
    got = window.window(rows(["a", "b"]), {"frames": 4, "parsed": 2, "parse_fail": 2})
    check("⑥ 异常计数进 omitted",
          (got["omitted"].get("counts") or {}).get("parse_fail") == 2, got["omitted"])
    check("⑥ 有异常时强制 full", got["mode"] == "full", got["mode"])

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
