# -*- coding: utf-8 -*-
"""新需求【1】判据：混流样本摘要里必须能看到文字行（Motor ready, temp=42C ×5）。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import fieldview  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


FRAMES = [{"match": {"tag": "$P"},
           "fields": [{"index": 1, "name": "tick"}, {"index": 2, "name": "val"}]}]
PATTERNS = [r"^[A-Za-z]"]


def main():
    lines = ["$P,1000,0", "Motor ready, temp=42C", "$P,1001,1", "Motor ready, temp=42C",
             "boot ok", "$P,1002,2", "Motor ready, temp=42C", "Motor ready, temp=42C",
             "Motor ready, temp=42C"]

    # ① 混流：字段段 + 文字段都在
    result = fieldview.render(lines, FRAMES, 900, text_lines=PATTERNS)
    text = result["text"]
    check("① 文字行进了摘要", "Motor ready, temp=42C" in text, text[:200])
    check("① 模板计数是 ×5", "temp=#C ×5" in text, text[:200])
    check("① 字段段还在", "$P ×3" in text, text[:200])
    check("① 种类计数（按模板）", "2 种模板 / 6 条" in text, text[:200])
    check("① text_count 报出来", result.get("text_count") == 6, result.get("text_count"))

    # ② 只有文字行的样本也要出摘要（以前会返回"没有可解析的行"）
    only_text = fieldview.render(["Motor ready, temp=42C"] * 2, FRAMES, 900,
                                 text_lines=PATTERNS)
    check("② 纯文字样本有输出", "Motor ready" in (only_text["text"] or ""), only_text)

    # ③ 没有 text_lines 时行为不变（纯数据帧）
    plain = fieldview.render(["$P,1,2", "$P,3,4"], FRAMES, 900)
    check("③ 不配 text_lines 不产生文字段", "文字行" not in (plain["text"] or ""), plain["text"])

    # ④ 不匹配正则的行不进文字段（避免把数据帧当文字）
    other = fieldview.render(["$P,1,2", "###junk###"], FRAMES, 900, text_lines=PATTERNS)
    check("④ 不匹配的不进文字段", "###junk###" not in (other["text"] or ""), other["text"])

    # ⑤ 模板化：12 条"line 0..11"应当合成 **1 种模板**（line # ×12）
    many = ["line %d" % i for i in range(12)]
    crowded = fieldview.render(many, FRAMES, 900, text_lines=PATTERNS)
    crowded_text = crowded["text"] or ""
    check("⑤ 数字归一后合成 1 种", "1 种模板 / 12 条" in crowded_text, crowded_text)
    check("⑤ 模板是 line #", "line # ×12" in crowded_text, crowded_text)

    # ⑥ 真·多种模板时只展开前 6 种
    varied = ["alpha %d" % i for i in range(4)] + ["beta %d" % i for i in range(4)] + \
             ["gamma %d" % i for i in range(4)] + ["delta %d" % i for i in range(4)] + \
             ["eps %d" % i for i in range(4)] + ["zeta %d" % i for i in range(4)] + \
             ["eta %d" % i for i in range(4)]
    crowded2 = fieldview.render(varied, FRAMES, 900, text_lines=PATTERNS)
    check("⑥ 7 种模板只展开 6 种", "还有 1 种没展开" in (crowded2["text"] or ""),
          crowded2["text"])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
