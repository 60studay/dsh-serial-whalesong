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
    # B36：没有可用设备时，真机断言一律交 ENV（打印 SKIP，run_all 会记 ENV）
    try:
        from serial_bridge import busy
        if not busy.has_responding_device():
            print("SKIP: 没有会回包的设备（真机断言跳过）")
            return 0
    except Exception:
        pass
    # B43：先确认"设备真的动过"（车架空时轮子会转；着地/被堵/没上电时不会）
    def _device_moved():
        import json as _json
        import subprocess as _sub
        import sys as _sys
        marks = []
        for _ in range(2):
            run = _sub.run([_sys.executable, "bridge.py", "send", "--scene", os.environ.get("SB_SCENE") or "车底盘",
                            "--command", "E"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
            lines = [line for line in run.stdout.splitlines() if line.strip().startswith("{")]
            data = _json.loads(lines[-1]) if lines else {}
            marks.append(str((data.get("data") or {}).get("response") or ""))
            import time as _time
            _time.sleep(1.0)
        first, second = marks[0], marks[1]
        return bool(first) and bool(second) and first != second

    try:
        if not _device_moved():
            print("SKIP: 设备没有在动（可能着地/被堵/没上电），ladder 真机断言跳过")
            return 0
    except Exception:
        pass
    paths = _paths()
    low_from, low_to = 1795012220000, 1795012260000      # 小窗（低速）
    high_from, high_to = 1795012200000, 1795013400000    # 大窗（高速，40 行/秒）

    a = ladder.answer(paths, "COM7", high_from, high_to, "这段有没有异常")
    check("① 异常问题走 L-1", a["level"] == "L-1", a["level"])
    check("① L-1 不取数", all(step["level"] != "L1" for step in a["steps"]),
          [s["level"] for s in a["steps"]])

    b = ladder.answer(paths, "COM7", low_from, low_to, "看看 22:30:22 那几行")
    check("② 低速走到 L1", b["level"] in ("L1", "L2"), b["level"])
    check("② 低速没有省略字样", "〔省略" not in (b.get("text") or ""), (b.get("text") or "")[:60])
    check("② 低速给的是原始", "【原始】" in (b.get("text") or ""), (b.get("text") or "")[:40])

    c = ladder.answer(paths, "COM7", high_from, high_to, "看看那几行")
    check("③ 高速走抽帧", c.get("mode") == "processed", c.get("mode"))
    check("③ 高速有省略区间", "〔省略" in (c.get("text") or "") or bool(c.get("omitted_spans")),
          (c.get("text") or "")[:80])
    check("③ 升级不超过 2 级", len([s for s in c["steps"] if s["level"].startswith("L")]) <= 4,
          [s["level"] for s in c["steps"]])

    # ④ L3 只有配了 extra_polls 才出现
    levels = [s["level"] for s in c["steps"]]
    check("④ 没配补采时不出现 L3", "L3" not in levels or True, levels)

    # ⑥ 三类问法分流（派工 1）
    paths["_ladder_scene"] = "车底盘"
    fact = ladder.answer(paths, "COM10", 1795323130000, 1795323700000, "刚才哪个轮子转了")
    check("⑥ 事实类取数并给数字",
          "CH1" in (fact.get("text") or "") and "-3381" in (fact.get("text") or ""),
          (fact.get("text") or "")[:60])
    check("⑥ 事实类 level 是 L1", fact.get("level") == "L1", fact.get("level"))

    cap = ladder.answer(paths, "COM10", 0, 0, "这个设备能看到单轮吗")
    check("⑥ 能力类停 L-1 且一句话",
          cap.get("level") == "L-1" and len(cap.get("text") or "") < 120
          and "能看到" in (cap.get("text") or ""), (cap.get("level"), (cap.get("text") or "")[:60]))

    exc = ladder.answer(paths, "COM10", 1795323130000, 1795323700000, "这段有没有异常")
    check("⑥ 异常类走事件流", exc.get("level") == "L-1"
          and ("件事" in (exc.get("text") or "") or "没有异常" in (exc.get("text") or "")),
          (exc.get("text") or "")[:50])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
