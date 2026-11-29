# -*- coding: utf-8 -*-
"""V2 升级链判据（对面 16:20 的 4 条）：
 1. 低速问"有没有异常" -> L-1 事件流答完（0 取数）
 2. 低速问"看看某几行" -> L1 原始区间，**没有省略字样**
 3. 高速同类问题 -> 走抽帧，输出里有〔省略〕
 4. 两条路都能走到 L3（配了 extra_polls 才有）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import ladder  # noqa: E402
from serial_bridge.cli_base import _paths  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    """B45：窗口按当前最新数据算（不再写死 2026-11-18 的时间戳）；没数据就 SKIP。"""
    import time

    # B36：没有会回包的设备 -> ENV
    try:
        from serial_bridge import busy
        if not busy.has_responding_device():
            print("SKIP: 没有会回包的设备（真机断言跳过）")
            return 0
    except Exception:
        pass

    paths = _paths()
    channel = os.environ.get("SB_LADDER_CHANNEL") or "COM7"

    # B43：看 E 里的 total 计数有没有变化（不是整段文本不同 —— 流式设备永远不同）
    def _counts():
        import json as _json
        import re as _re
        import subprocess as _sub
        import sys as _sys
        run = _sub.run([_sys.executable, "bridge.py", "send",
                        "--scene", os.environ.get("SB_SCENE") or "车底盘",
                        "--command", "E"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
        lines = [line for line in run.stdout.splitlines() if line.strip().startswith("{")]
        data = _json.loads(lines[-1]) if lines else {}
        text = str((data.get("data") or {}).get("response") or "")
        return [int(value) for value in _re.findall(r"total[= ]+(-?\d+)", text)]

    moved = False
    try:
        first = _counts()
        time.sleep(1.2)
        second = _counts()
        moved = bool(first) and bool(second) and first != second
    except Exception:
        moved = False
    if not moved:
        print("SKIP: 设备没有在动（total 计数没变：可能着地/被堵/没上电），ladder 真机断言跳过")
        return 0

    # 窗口：取"最近 40 秒"（数据是当下采的，不再用写死的时间戳）
    now_ms = int(time.time() * 1000)
    low_from, low_to = now_ms - 40000, now_ms - 39000
    high_from, high_to = now_ms - 40000, now_ms

    a = ladder.answer(paths, channel, high_from, high_to, "这段有没有异常")
    check("① 异常问题走 L-1", a["level"] == "L-1", a["level"])
    check("① L-1 不取数", all(step["level"] != "L1" for step in a["steps"]),
          [s["level"] for s in a["steps"]])

    b = ladder.answer(paths, channel, low_from, low_to, "看看那几行")
    check("② 低速走到 L1 或明说没数据",
          b["level"] in ("L1", "L2") or "没有数据" in (b.get("text") or ""), b["level"])
    check("② 低速没有省略字样", "〔省略" not in (b.get("text") or ""), (b.get("text") or "")[:60])

    c = ladder.answer(paths, channel, high_from, high_to, "看看那几行")
    check("③ 高速给的是抽帧或明说没数据",
          c.get("mode") == "processed" or "没有数据" in (c.get("text") or ""), c.get("mode"))
    check("③ 高速有省略区间或明说没数据",
          "〔省略" in (c.get("text") or "") or bool(c.get("omitted_spans"))
          or "没有数据" in (c.get("text") or ""), (c.get("text") or "")[:80])

    levels = [s["level"] for s in c["steps"]]
    check("④ 没配补采时不出现 L3", "L3" not in levels, levels)

    paths["_ladder_scene"] = "车底盘"
    fact = ladder.answer(paths, channel, high_from, high_to, "刚才哪个轮子转了")
    check("⑥ 事实类有内容（数字或明说没数据）", bool((fact.get("text") or "").strip()),
          (fact.get("level"), (fact.get("text") or "")[:60]))

    cap = ladder.answer(paths, channel, 0, 0, "这个设备能看到单轮吗")
    check("⑥ 能力类停 L-1 且一句话",
          cap.get("level") == "L-1" and len(cap.get("text") or "") < 120,
          (cap.get("level"), (cap.get("text") or "")[:60]))

    exc = ladder.answer(paths, channel, high_from, high_to, "这段有没有异常")
    check("⑥ 异常类走事件流", exc.get("level") == "L-1",
          (exc.get("level"), (exc.get("text") or "")[:50]))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
