# -*- coding: utf-8 -*-
"""D1~D4 自检：真实行带时间 / 连续均匀才 ×N / 不连续各自保留 / 三态名字 /
非帧行原样 / 无禁用词 / <=800 且末行完整。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import plain  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    rows = [(1000 + i * 100, "$P,0,0,0") for i in range(6)]
    rows += [(1600, "$S,0"), (1700, "OK IDLE"), (1800, "$P,0,0,0")]

    got = plain.render(rows, profile=None, has_scene=True)["text"]
    check("① 真实行带时间", "【原始】" in got and ":" in got, got[:40])
    check("② 连续均匀压成 ×6", "×6" in got and "间隔 100ms" in got, got[:60])
    check("③ 不连续的相同行各自保留（最后一条 $P 是原文）",
          got.count("【原始】") >= 2, got.count("【原始】"))
    check("④ 非帧行原样", "OK IDLE" in got and "第 1 个数 IDLE" not in got, "")
    check("⑤ 白话术语（无 恒/单调/抖）",
          not any(word in got for word in ("恒", "单调", "抖")), "")

    names = {"status": "confirmed",
             "frames": [{"match": {"tag": "$P"},
                         "fields": [{"index": 1, "name": "x"}, {"index": 2, "name": "y"},
                                    {"index": 3, "name": "th", "type": "angle"}]}]}
    confirmed = plain.render(rows, profile=names, has_scene=True)["text"]
    check("⑥ confirmed 用真名", "x 不变" in confirmed or "th 不变" in confirmed, confirmed[:80])

    draft = {"status": "draft", "frames": names["frames"]}
    draft_text = plain.render(rows, profile=draft, has_scene=True)["text"]
    check("⑦ draft 仍用第 N 个数", "第 1 个数" in draft_text and "x 不变" not in draft_text,
          draft_text[:60])

    no_scene = plain.render(rows, profile=None, has_scene=False)["text"]
    check("⑧ 无场景三件套",
          "（无场景）" in no_scene and "行首(猜测)" not in no_scene
          and "要看懂含义请建场景" in no_scene and "要点：" in no_scene, no_scene[:80])
    check("⑨ 长度 <=800", len(got) <= 800, len(got))
    check("⑩ 末行完整（不以半个字段结尾）", not got.rstrip().endswith(","), got[-20:])

    # B1：长回包（46 行）不许崩，必须出现〔省略〕且末行完整
    long_rows = [(1000 + i * 100, ["$P,0,0,0", "$M,0,-14,-13"][i % 2]) for i in range(46)]
    try:
        long_text = plain.render(long_rows, profile=None, has_scene=True,
                                 max_chars=800)["text"]
        default_text = plain.render(long_rows, profile=None, has_scene=True)["text"]
    except Exception as exc:                     # noqa: BLE001
        long_text = ""
        check("B1 长回包不抛异常", False, repr(exc))
    else:
        check("B1 长回包不抛异常", True, "")
    check("B1 长回包有〔省略〕", "〔省略" in long_text, long_text[:60])
    check("B1 长回包末行完整", bool(long_text) and not long_text.rstrip().endswith(","),
          long_text[-30:])
    check("B1 长回包 <=800", len(long_text) <= 800, len(long_text))
    # H7：默认阈值 2000 时，46 行不折叠
    check("B1 默认 2000 下 46 行不折叠", "〔省略" not in default_text, default_text[:60])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
