# -*- coding: utf-8 -*-
"""19:45 判据：shadow 从运行时模式降级为离线对拍。

1. pipeline --action set --mode shadow -> 明确报错（不许静默接受）
2. pipeline get 只回 legacy / processed
3. replay 对同一段 raw 给出 legacy_chars / processed_chars，且 ratio < 0.5
4. legacy 仍是回退开关（能 set 回去）—— parity 由 selfcheck_legacy_parity 守
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "bench"))

from serial_bridge import pipeline  # noqa: E402
import replay  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    # ① shadow 不再是合法模式
    check("① MODES 里没有 shadow", "shadow" not in pipeline.MODES, pipeline.MODES)
    try:
        pipeline.set_mode({}, "shadow")
        check("① 切 shadow 要报错", False, "没有报错")
    except ValueError as exc:
        check("① 切 shadow 要报错", "replay" in str(exc), str(exc))
    except Exception as exc:                       # 别的异常也算没给出可读原因
        check("① 切 shadow 要报错", False, repr(exc))

    # ② 合法模式只剩两个
    check("② 只有 legacy/processed",
          set(pipeline.MODES) == {"legacy", "processed"}, pipeline.MODES)

    # ③ replay：同一段文本能算出两套长度，ratio < 0.5
    text = "".join("$P,%d,0,-1\n$M,-1,15,%d\n" % (i, i) for i in range(200))
    got = replay.replay(text)
    check("③ 有 legacy_chars", got["legacy_chars"] == len(text), got["legacy_chars"])
    check("③ processed 更短", got["processed_chars"] < got["legacy_chars"],
          (got["processed_chars"], got["legacy_chars"]))
    check("③ ratio < 0.5", got["ratio"] < 0.5, got["ratio"])
    check("③ 说清省了多少", any("少掉" in d for d in got["diff"]), got["diff"])

    # ④ 短文本不硬压（不该为了 ratio 把内容也砍掉）
    small = "OK VER v5\nSTATE IDLE\n"
    got_small = replay.replay(small)
    check("④ 短文本基本不压", got_small["processed_chars"] <= len(small) + 2,
          (got_small["processed_chars"], len(small)))

    # ⑤ 空文本不炸（比例按 1.0 处理）
    empty = replay.replay("")
    check("⑤ 空文本不炸", empty["legacy_chars"] == 0 and empty["ratio"] == 1.0, empty)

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
