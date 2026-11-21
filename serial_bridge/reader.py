# -*- coding: utf-8 -*-
"""W7 到点不截断 + W6 的执行者（"谁来读 t 秒"）。

规则：
  · 每次读取先问 window_ai.next_window() 读多久
  · 时间到 -> 置"本轮收尾"标志 -> 只处理**已收整行** -> 才算结束（半行留到下一轮）
  · 返回里给 first_line / last_line / pending（半行字节数），调用方可判断"没截断"
  · 读完把结果记进 calib（够用否、字符数、耗时、是否扩窗）
"""
import io
import os
import time

MAX_CHARS = 800
MIN_LINES = 5


def _collect(paths, channel, seconds):
    """从 capture 最近 N 秒取字节；没有监听缓冲就返回空。"""
    from . import capture

    now = int(time.time() * 1000)
    got = capture.read_any(paths, channel, now - int(seconds * 1000), now, 0)
    return b"".join(chunk.get("bytes") or b"" for chunk in (got.get("chunks") or []))


def _split_complete(data):
    """按行切，只有以 \\n 结尾的才算整行；剩下的是半行。"""
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
    if "\n" not in text:
        return [], text
    head, _, tail = text.rpartition("\n")
    lines = [line for line in head.split("\n")] if head else []
    return lines, tail


def read_window(paths, channel, seconds=None, model="default", carry="", budget=MAX_CHARS):
    """读一个窗口：只交出整行；半行留在返回里由调用方下次带回来。"""
    from . import window_ai

    started = time.time()
    window = float(seconds or window_ai.next_window(paths, model))
    knobs = window_ai.read_knobs(paths)["knobs"]
    if knobs.get("read_seconds"):
        window = float(knobs["read_seconds"])          # 人工指定优先
    window = max(0.5, min(10.0, float(window)))        # 设计稿：窗口 0.5~10s
    data = carry.encode("utf-8") if isinstance(carry, str) else (carry or b"")
    data += _collect(paths, channel, window)
    lines, pending = _split_complete(data)

    watch_line = window_ai.watch_hit(knobs, lines)
    finishing = True            # 到点：先置收尾标志，再只处理整行（W7）
    text = "\n".join(lines)
    truncated = len(text) > budget
    if truncated:
        text = text[:budget]
        cut = text.rfind("\n")
        text = text[:cut] if cut > 0 else text

    # 静默设备不算"窗口不够"：整窗 0 行 -> silent，不动 t、不写 calib
    if not lines:
        return {
            "window_s": round(window, 2), "finishing": True, "lines": 0,
            "complete": True, "first_line": "", "last_line": "",
            "pending_bytes": len(pending.encode("utf-8")), "pending": pending,
            "watch_hit": None, "enough": False, "truncated": False,
            "next_window_s": round(window, 2), "explore": False, "silent": True,
            "note": "设备静默（无数据），未计入窗口学习", "text": "",
        }

    enough = len(lines) >= MIN_LINES and not truncated
    result = window_ai.record(paths, model, "ok" if enough else "bad",
                              expanded=not enough, chars=len(text), calls=1,
                              elapsed_ms=int((time.time() - started) * 1000),
                              watched=bool(watch_line))
    out = {
        "window_s": round(window, 2), "finishing": finishing,
        "lines": len(lines), "complete": True,
        "first_line": (lines[0] if lines else ""),
        "last_line": (lines[-1] if lines else ""),
        "pending_bytes": len(pending.encode("utf-8")),
        "pending": pending,
        "watch_hit": watch_line,
        "enough": enough, "truncated": truncated,
        "next_window_s": result.get("window_s"),
        "explore": result.get("explore"),
        "note": result.get("note"),
        "text": text,
    }
    return out
