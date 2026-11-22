# -*- coding: utf-8 -*-
"""reader：接三阈值控制器（时间软阈值 / 字符软阈值 800 / 硬上限 3000）。

收尾行为：谁先到用谁 -> 只交出完整行 -> 停（绝不切半行）；
读完记一次 calib（含 scene/channel/model），返回 view.t。
"""
import time

SOFT_CHARS = 800
HARD_CHARS = 3000
MIN_LINES = 5


def _collect(paths, channel, seconds):
    from . import capture

    now = int(time.time() * 1000)
    got = capture.read_any(paths, channel, now - int(seconds * 1000), now, 0)
    return b"".join(chunk.get("bytes") or b"" for chunk in (got.get("chunks") or []))


def _split_complete(data):
    text = data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else str(data)
    if "\n" not in text:
        return [], text
    head, _, tail = text.rpartition("\n")
    lines = [line for line in head.split("\n")] if head else []
    return lines, tail


def _take_until_soft(lines, soft=SOFT_CHARS, hard=HARD_CHARS):
    """按行累加到软阈值就停（绝不切半行）；硬上限保证不超过。"""
    picked = []
    chars = 0
    truncated = False
    for line in lines:
        piece = len(line) + 1
        if chars + piece > hard:
            truncated = True
            break
        picked.append(line)
        chars += piece
        if chars >= soft:
            truncated = len(picked) < len(lines)
            break
    return picked, chars, truncated


def read_window(paths, channel, seconds=None, model="default", carry="", scene="",
                budget=SOFT_CHARS):
    """读一个窗口：只交整行；先到软阈值就收尾；返回 {text, lines, view.t, ...}。"""
    from . import window_ai

    window = float(seconds or window_ai.next_window(paths, scene, channel, model))
    window = max(0.5, min(10.0, window))
    knobs = window_ai.read_knobs(paths)["knobs"] if hasattr(window_ai, "read_knobs") else {}
    if knobs.get("read_seconds"):
        window = float(knobs["read_seconds"])

    data = carry.encode("utf-8") if isinstance(carry, str) else (carry or b"")
    data += _collect(paths, channel, window)
    lines, pending = _split_complete(data)
    picked, chars, truncated = _take_until_soft(lines, soft=budget)

    watch_line = None
    try:
        from . import window_ai as _w
        watch_line = _w.watch_hit(knobs, picked) if hasattr(_w, "watch_hit") else None
    except Exception:
        watch_line = None

    if not picked:
        return {
            "window_s": round(window, 2), "finishing": True, "lines": 0,
            "complete": True, "first_line": "", "last_line": "",
            "pending_bytes": len(pending.encode("utf-8")), "pending": pending,
            "watch_hit": None, "enough": False, "truncated": False,
            "silent": True, "chars": 0, "state": "silent",
            "t": {"now": round(window, 2), "prev": round(window, 2), "k": 0.0,
                  "probe": False},
            "next_window_s": round(window, 2),
            "note": "设备静默（无数据），未计入窗口学习", "text": "",
        }

    info = window_ai.record(paths, scene, channel, model, lines=len(picked),
                            chars=chars, truncated=truncated,
                            probe=False) if hasattr(window_ai, "record") else {}
    text = "\n".join(picked)
    if info.get("show_note"):
        tail = "〔%s〕" % info["note"]
        room = max(80, HARD_CHARS - len(tail) - 1)
        if len(text) > room:
            cut = text[:room].rfind("\n")
            text = text[:cut] if cut > 0 else text[:room]
        text = text + "\n" + tail

    return {
        "window_s": round(window, 2), "finishing": True,
        "lines": len(picked), "complete": True,
        "first_line": (picked[0] if picked else ""),
        "last_line": (picked[-1] if picked else ""),
        "pending_bytes": len(pending.encode("utf-8")), "pending": pending,
        "watch_hit": watch_line, "truncated": truncated,
        "chars": chars, "state": info.get("state"),
        "enough": info.get("state") == "in",
        "t": {"now": info.get("t"), "prev": info.get("prev"),
              "k": info.get("k"), "probe": info.get("probe")},
        "next_window_s": info.get("t"), "note": info.get("note") or "",
        "text": text,
    }
