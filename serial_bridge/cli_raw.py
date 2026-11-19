# -*- coding: utf-8 -*-
"""`bridge.py raw`：按时间区间取原始字节（含 A 的读法判定与 B 的上下文预算）。

从 cli_misc.py 拆出来的原因：那个文件被 cmd_raw 顶到 722 行，超了 700 的体检线。
"""
import os
import time

from .cli_base import _ok


def _read_mode(paths, chunks, channel):
    """A：把实际读速喂 RateGuard，返回 (mode, note)；模式跨进程持久。"""
    try:
        from . import events as _events, rate as _rate
        guard, guard_path = _rate.load_guard(paths["runtime_root"])
        lps, bps = _rate.samples_from(chunks)
        decided = guard.feed(lps, bps)
        _rate.save_guard(guard, guard_path)
        if decided.get("switched"):
            _events.append(paths["runtime_root"], "read_mode_switch", decided["note"],
                           time.time(), time.time(), channel=channel,
                           extra={"from": "rate"})
        return decided["mode"], decided["note"]
    except Exception:
        return "legacy", ""


def cmd_raw(paths, args):
    """按时间区间取原始字节（跨天可查；带 ts_source / max_error_ms）。"""
    from . import capture as capture_mod, raw_view

    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return _ok({"error": "需要 --channel（比如 COM7）"})
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)
    limit = int(getattr(args, "limit", 0) or 0)
    got = capture_mod.read_any(paths, channel, from_ms, to_ms, limit)
    read_mode, mode_note = _read_mode(paths, got.get("chunks") or [], channel)
    if str(getattr(args, "format", "text")) == "json":
        return _ok({k: v for k, v in got.items() if k != "chunks"} | {"read_mode": read_mode} |
                   {"chunks": [{k: v for k, v in c.items() if k != "bytes"} for c in got["chunks"]]})
    text = "".join(c["bytes"].decode("utf-8", "replace") for c in got["chunks"])
    rows = raw_view.lines_of(got["chunks"])
    tail = int(getattr(args, "tail", 0) or 0)
    if tail > 0:
        # --tail N：直接取最近 N 行，不用人算时间戳（16:10 对面的建议）
        rows = rows[-tail:]
        text = "\n".join(r["bytes"].decode("utf-8", "replace") for r in rows)
    total = len(rows)
    max_frames = str(getattr(args, "max_frames", "auto") or "auto").strip().lower()
    want = raw_view.want_frames(total, max_frames)
    note = ""
    picked_text = text
    if want and want < total:
        indexes, reasons = raw_view.pick_frames(rows, want)
        picked_text = "\n".join(rows[i]["bytes"].decode("utf-8", "replace") for i in indexes)
        why = "、".join("%s %d" % (k, v) for k, v in reasons.items())
        note = "抽帧：共 %d 行，取 %d 行（%s）" % (total, len(indexes), why or "按需")
    # B：正文过上下文预算（<=800；超了只给路径）
    try:
        from . import budget
        file_hint = str(got.get("raw_ref") or "") or "capture/%s" % channel
        allowed = budget.allow(picked_text, paths["runtime_root"], session=str(getattr(args, "session", "") or ("pid-%d" % os.getpid())),
                               file_path=file_hint, line_range="%d 行" % total)
        if allowed.get("blocked"):
            return _ok({"channel": channel, "bytes": got["bytes"], "lines": total,"blocked": True, "file": file_hint, "text": "", "note": allowed["note"],
                        "hint": ["用 --from-ms/--to-ms 缩小窗口，或看落盘文件"]})
        picked_text = allowed["text"]
        if allowed.get("note"):
            note = (note + "；" + allowed["note"]) if note else allowed["note"]
    except Exception:
        pass
    counts = got.get("counts") or {"active": len(got["chunks"]), "passive": 0}
    passive_note = ""
    if counts.get("passive"):
        passive_note = "其中被动（设备自己吐的）%d 段 / %d 字节" % (
            counts["passive"],
            sum(int(c.get("passive_bytes") or 0) for c in got["chunks"]
                if c.get("source") == "passive"))
        note = (note + "；" + passive_note) if note else passive_note
    return _ok({"channel": channel, "read_mode": read_mode,
                **({"mode_note": mode_note} if mode_note else {}),
                "bytes": got["bytes"], "chunks": len(got["chunks"]),
                "counts": counts, "lines": total,
                "truncated": got["truncated"], "ts_source": got["ts_source"],
                "max_error_ms": got["max_error_ms"],
                **({"sampled": note} if note else {}),
                "text": picked_text})

