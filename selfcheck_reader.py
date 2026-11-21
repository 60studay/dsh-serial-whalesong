# -*- coding: utf-8 -*-
"""W7：任何一次读取的首末行都是完整行；半行留给下一轮；窗口来自 W6。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, reader, window_ai  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def _feed(paths, channel, payload):
    """直接写 capture/<通道>/<日期>.raw（capture.record 受 capture_enabled 开关影响）。"""
    import time

    folder = os.path.join(paths["runtime_root"], "capture", channel)
    os.makedirs(folder, exist_ok=True)
    day = time.strftime("%Y-%m-%d")
    with open(os.path.join(folder, day + ".raw"), "ab") as handle:
        handle.write(payload)
    with open(os.path.join(folder, day + ".idx"), "a", encoding="utf-8") as handle:
        handle.write("0,%d,%d\n" % (len(payload), int(time.time() * 1000)))


def main():
    root = tempfile.mkdtemp(prefix="w7-")
    paths = {"runtime_root": root}
    try:
        os.makedirs(os.path.join(root, "state"), exist_ok=True)
        # 造 20 行整行 + 1 个半行
        body = b"".join(("$P,%d,0,0\r\n" % i).encode() for i in range(20))
        _feed(paths, "COM7", body + b"$P,999,incomp")

        got = reader.read_window(paths, "COM7", seconds=30, carry="")
        check("① 读到整行", got["lines"] >= 1, got["lines"])
        check("② 末行是完整行（不含半行内容）", "incomp" not in got["last_line"],
              got["last_line"])
        check("③ 半行留在 pending", got["pending_bytes"] > 0 and "incomp" in got["pending"],
              (got["pending_bytes"], got["pending"]))
        check("④ 有收尾标志", got.get("finishing") is True, got.get("finishing"))
        check("⑤ 窗口来自 W6（有值且在 0.5~10）", 0.5 <= got["window_s"] <= 10.0,
              got["window_s"])
        check("⑥ 下一轮窗口已算好", got.get("next_window_s") is not None,
              got.get("next_window_s"))

        # 半行带回去 -> 拼成完整行，且不再有 pending
        got2 = reader.read_window(paths, "COM7", seconds=30, carry=got["pending"])
        joined = got2["first_line"] + " " + got2["last_line"]
        check("⑦ 半行能拼回", "incomp" in joined, joined[:60])

        # 没有数据时：不能编，enough=False
        empty = reader.read_window(paths, "NOPE", seconds=1)
        check("⑧ 没数据不编", empty["lines"] == 0 and empty["enough"] is False, empty["lines"])

        # 人工指定 read_seconds 时窗口听人的
        window_ai.write_knobs(paths, read_seconds=3)
        got3 = reader.read_window(paths, "COM7")
        check("⑨ ai-knobs 的 read_seconds 优先", got3["window_s"] == 3.0, got3["window_s"])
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
