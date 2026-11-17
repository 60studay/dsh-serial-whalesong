# -*- coding: utf-8 -*-
"""离线重放对拍（2026-11-17 19:45）：改了代码想确认"没改坏"，就拿历史 raw 跑一遍。

为什么不再用 shadow 模式
    用户的原话："反正原始数据随便读，完全可以模拟原先的状态和现在的状态，没必要留着切换吧"。
    有了 capture 全量 raw，"线上跑两套"就没必要了 —— 线上只留 legacy（回退开关）和
    processed（正常模式），对照放到离线。

用法
    python bench/replay.py --channel COM7 [--from-ms .. --to-ms .. --tail 300]
    python bench/replay.py --raw capture/COM7/2026-11-17.raw --from-ms .. --to-ms ..

输出
    {"legacy_chars": 原文长度, "processed_chars": 压缩后长度, "ratio": ..,
     "omitted": {...}, "view": "摘要前 200 字", "diff": [差异说明]}
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from serial_bridge import capture, raw_view, window  # noqa: E402


def read_text(args, paths):
    """取一段原始文本：优先 --raw（文件），否则走 capture 的通道+时间区间。"""
    if args.raw:
        with open(args.raw, "rb") as handle:
            data = handle.read()
        return data.decode("utf-8", "replace")
    got = capture.read_any(paths, args.channel, args.from_ms, args.to_ms, 0)
    rows = raw_view.lines_of(got["chunks"])
    if args.tail:
        rows = rows[-args.tail:]
    return "\n".join(row["bytes"].decode("utf-8", "replace") for row in rows)


def replay(text, budget=None):
    """算一遍"legacy vs processed"的差异。纯函数，便于自检。"""
    lines = [line for line in text.splitlines() if line.strip()]
    rows = [{"raw": line.encode("utf-8")} for line in lines]
    size = len(text)
    limit = budget or max(120, min(600, size // 5))
    view = window.window(rows, {"frames": len(rows), "parsed": len(rows)}, budget=limit)
    out = {"legacy_chars": size, "processed_chars": len(view["text"]),
           "ratio": round(len(view["text"]) / float(size), 3) if size else 1.0,
           "omitted": view["omitted"] or {}, "view": view["text"][:200], "diff": []}
    if out["processed_chars"] >= size:
        out["diff"].append("processed 没有变短（规则可能没起作用，或回包本来就短）")
    if view["lossy"]:
        out["diff"].append("processed 砍掉了内容：%s" % (view["omitted"] or {}))
    dropped = size - out["processed_chars"]
    if dropped > 0:
        out["diff"].append("少掉 %d 字符（约 %.0f%%）" % (dropped, dropped * 100.0 / size))
    return out


def main():
    parser = argparse.ArgumentParser(description="离线重放对拍：legacy vs processed")
    parser.add_argument("--raw", default="", help="直接读一个 .raw 文件")
    parser.add_argument("--channel", default="", help="通道（比如 COM7）")
    parser.add_argument("--from-ms", type=int, default=0)
    parser.add_argument("--to-ms", type=int, default=0)
    parser.add_argument("--tail", type=int, default=0, help="只取最近 N 行")
    parser.add_argument("--budget", type=int, default=0, help="压缩预算（默认按原文 1/5）")
    args = parser.parse_args()
    if not args.raw and not args.channel:
        parser.error("要么 --raw <文件>，要么 --channel <口号>")
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from serial_bridge import cli_base
    paths = cli_base._paths()
    text = read_text(args, paths)
    if not text.strip():
        print(json.dumps({"ok": False, "error": "这段没有数据"},
                         ensure_ascii=False))
        return 1
    result = replay(text, args.budget or None)
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
