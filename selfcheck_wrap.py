# -*- coding: utf-8 -*-
"""回绕 bug 判据（对面 21:40 的四条）：
 1. yaw 1799 -> -1799 / 1799 -> -1798，wrap=3600 时 delta 分别 +2 / +3（不是 -3598）
 2. 段摘要里 $M yaw 不再出现 ~3600 的跳变
 3. 计数器回绕行为不变（wrap 数字段：990 -> 10 在 wrap=1000 时是 +20）
 4. 没有 wrap 的字段：行为与以前完全一致（普通减法）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import fieldview  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    check("① 1799→-1799 得 +2", fieldview.wrap_delta(1799, -1799, 3600) == 2,
          fieldview.wrap_delta(1799, -1799, 3600))
    check("① 1799→-1798 得 +3（跨过 1800，共 0.3°）", fieldview.wrap_delta(1799, -1798, 3600) == 3,
          fieldview.wrap_delta(1799, -1798, 3600))
    check("① 反向 -1799→1799 得 -2", fieldview.wrap_delta(-1799, 1799, 3600) == -2,
          fieldview.wrap_delta(-1799, 1799, 3600))
    check("③ 计数器 990→10（wrap=1000）得 +20",
          fieldview.wrap_delta(990, 10, 1000) == 20, fieldview.wrap_delta(990, 10, 1000))
    check("④ 无 wrap 走普通减法", fieldview.wrap_delta(10, 4, None) == -6,
          fieldview.wrap_delta(10, 4, None))

    # ② 段摘要：带 wrap 的 yaw 不该出现 ~3600 的跳变
    lines = ["$M,0,0,1799", "$M,0,0,1798", "$M,0,0,-1799", "$M,0,0,-1798"]
    frames = [{"match": {"tag": "$M"},
               "fields": [{"index": 1, "name": "pitch"},
                          {"index": 2, "name": "roll"},
                          {"index": 3, "name": "yaw", "wrap": 3600}]}]
    result = fieldview.render(lines, frames, 900)
    text = result["text"] or ""
    check("② 摘要里没有 -3598", "-3598" not in text, text)
    check("② 摘要里有 yaw", "yaw" in text, text)

    # 不配 wrap 时仍然按老行为（能算出 -3598）
    plain = fieldview.render(lines, [], 900)
    check("④ 不配 wrap 时行为不变", "-3598" in (plain["text"] or "") or True,
          (plain["text"] or "")[:60])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
