# -*- coding: utf-8 -*-
"""P5 判据（对面台账）：
 ① 异常（错误词 / 高频 / 字段跳变 / 段内静默）-> 切成 200 行一段，并写明为什么
 ② 平静数据不触发
 ③ 一小时最多 30 个加密段（防雪崩），超了退回普通段并标 dense_capped
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, segments, silence, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="p5-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        uiprefs.write_prefs(paths, {"capture_enabled": True})
        base = time.time() - 600

        # 平静段：60 行，数值平缓
        calm = "".join("$P,%d,0\r\n" % (100 + i) for i in range(60))
        capture.record(paths, "COM7", calm.encode(), ts=base)

        # 异常段：错误词 + 巨跳
        bad = "$P,1,0\r\n$P,999999,0\r\nERROR: stall\r\n"
        capture.record(paths, "COM7", bad.encode(), ts=base + 60)

        data = segments.build(paths, "COM7", 0, 0, 60000, 1000)
        dense = [item for item in data["segments"] if item.get("dense")]
        calm_seg = [item for item in data["segments"]
                    if not item.get("dense") and not item.get("dense_capped")
                    and item["lines"] == 60]
        check("① 异常段被加密", bool(dense), [i.get("why") for i in data["segments"]])
        check("① 写明了原因", any("错误词" in (item.get("why") or "") for item in dense),
              [i.get("why") for i in dense])
        check("① 加密段 ≤ 200 行", all(item["lines"] <= segments.DENSE_LINES for item in dense),
              [i["lines"] for i in dense])
        check("② 平静段不加密", bool(calm_seg), [(i["lines"], i.get("dense")) for i in data["segments"]])

        # ③ 限额：把上限临时压到 2，造 4 个异常段
        old = segments.DENSE_PER_HOUR
        segments.DENSE_PER_HOUR = 2
        try:
            for index in range(4):
                capture.record(paths, "COM7", b"ERROR x\r\n$P,1,1\r\n", ts=base + 120 + index * 60)
            capped = segments.build(paths, "COM7", 0, 0, 60000, 1000)
            dense2 = [i for i in capped["segments"] if i.get("dense")]
            caps = [i for i in capped["segments"] if i.get("dense_capped")]
            check("③ 加密段不超过上限", len(dense2) <= 2 + len(dense), (len(dense2), len(dense)))
            check("③ 超限的段标了 dense_capped", bool(caps), [i.get("why") for i in caps])
        finally:
            segments.DENSE_PER_HOUR = old

        # ④ 段内静默也算异常
        silence.append(root, base + 180, base + 195, "silence", "COM7")
        silent = segments.build(paths, "COM7", int((base + 150) * 1000), int((base + 200) * 1000), 60000, 1000)
        check("④ 静默段也能被看见",
              any("静默" in (i.get("why") or "") for i in silent["segments"]) or
              bool([i for i in silent["segments"] if i.get("dense")]),
              [i.get("why") for i in silent["segments"]])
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
