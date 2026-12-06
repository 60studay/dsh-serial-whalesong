# -*- coding: utf-8 -*-
"""`bridge.py raw`：按时间区间取原始字节（含 A 的读法判定与 B 的上下文预算）。

从 cli_misc.py 拆出来的原因：那个文件被 cmd_raw 顶到 722 行，超了 700 的体检线。
"""
import os
from .swallow import swallow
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
    # 历史窗口：按**整段平均**速率再判一次（尾部 2 秒口径会把高速旧窗算成低速）
    try:
        from . import rate as _rate
        span_ms = max(0, int(to_ms or 0) - int(from_ms or 0))
        if span_ms >= 300000:
            _lps, _bps = _rate.samples_from(got.get("chunks") or [], window_s=10 ** 6)
            if _lps > _rate.ENTER_LPS or _bps > _rate.ENTER_BPS:
                read_mode = "processed"
    except Exception as exc:  swallow("cli_raw.py:49", exc)
    if str(getattr(args, "format", "text")) == "json":
        try:
            from . import bounds as _bounds_json
            _scope_json = _bounds_json.describe(paths, str(getattr(args, "scene", "") or ""))
        except Exception:
            _scope_json = {}
        return _ok({k: v for k, v in got.items() if k != "chunks"} | {"read_mode": read_mode} |
                   ({k: _scope_json[k] for k in ("includes", "excludes") if _scope_json.get(k)}) |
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
    # 收尾②（对面 14:15）：processed 模式 / 超预算 -> 走新压缩层（view.sample）
    omitted_spans = []
    view_summary = ""
    try:
        from . import view as view_mod
        over = len(picked_text) > 800
        if read_mode == "processed":
            # ① 对面 15:40：时间必须取**真实行时间**（行自带 ts_ms），
            #    没有才退回按窗口均摊（并把这个事实写进 note）
            stamped = []
            real_time = 0
            base_ms = min((int(c.get("ts_ms") or 0) for c in got["chunks"]), default=0)
            end_ms = max((int(c.get("ts_ms") or 0) for c in got["chunks"]), default=base_ms)
            span_ms = max(1, end_ms - base_ms)
            for index, row in enumerate(rows):
                ts = int(row.get("ts_ms") or row.get("ts") or 0)
                if ts:
                    real_time += 1
                else:
                    ts = int(base_ms + span_ms * (index / float(max(1, len(rows)))))
                stamped.append((ts, row["bytes"].decode("utf-8", "replace")))
            if real_time:
                note = (note + "；" if note else "") + "时间取真实行时间（%d/%d 行有）" % (
                    real_time, len(rows))
            # H7b：跟随全局默认 2000；场景 config 可用 view.max_chars 覆盖
            _cap = 2000
            try:
                from .config import load_scene as _load_scene
                _cfg = dict(_load_scene(paths["common_config"], paths["protocol_root"],
                                        str(getattr(args, "scene", "") or "")).cfg or {})
                _cap = int((_cfg.get("view") or {}).get("max_chars") or 2000)
            except Exception as exc:  swallow("cli_raw.py:view-cap", exc)
            sampled = view_mod.sample(stamped, max_chars=_cap)
            picked_text = sampled.get("text") or picked_text
            omitted_spans = sampled.get("omitted_spans") or []
            view_summary = sampled.get("summary") or ""
            if view_summary:
                picked_text = picked_text + "\n〔总结〕" + view_summary
            file_hint = str(got.get("raw_ref") or "") or "capture/%s" % channel
            if view_summary:
                note = (note + "；" if note else "") + "视图：新压缩层（%d 段省略，共 %d 行）" % (
                    len(omitted_spans), total)
        else:
            # legacy：保持"一字不差"（超 800 时按行边界截断，绝不截半行）
            if len(picked_text) > 800 and "\n" in picked_text:
                cut = picked_text[:800]
                picked_text = cut[:cut.rfind("\n")]
                note = (note + "；" if note else "") + "正文超 800，已按行边界截断（原文看 capture/%s）" % channel
            from . import budget
            allowed = budget.allow(picked_text, paths["runtime_root"],
                                   file_path=str(got.get("raw_ref") or "capture/%s" % channel),
                                   line_range="%d 行" % total)
            if allowed.get("blocked"):
                return _ok({"channel": channel, "bytes": got["bytes"], "lines": total,
                            "blocked": True, "text": "", "note": allowed["note"]})
            picked_text = allowed["text"]
            if allowed.get("note"):
                note = (note + "；" + allowed["note"]) if note else allowed["note"]
    except Exception as exc:  swallow("cli_raw.py:127", exc)
    # 16:25 ②：所有路径最后再兜一次 —— 正文一律 <=800，且只截在行边界
    if len(picked_text) > 800:
        cut = picked_text[:800]
        if "\n" in cut:
            cut = cut[:cut.rfind("\n")]
        picked_text = cut
        note = (note + "；" if note else "") + "正文超 800，已按行边界截断"
    # A①（对面 18:10）：大窗读（无 --tail）走升级链，返回 level/steps
    if not tail and str(getattr(args, "format", "text")) == "text":
        try:
            from . import ladder as _ladder
            paths["_ladder_scene"] = str(getattr(args, "scene", "") or "")
            chain = _ladder.answer(paths, channel, from_ms, to_ms,
                                   question=str(getattr(args, "question", "") or ""))
            return _ok({"channel": channel, "level": chain.get("level"),
                        "steps": chain.get("steps"), "read_mode": read_mode,
                        "lines": total, "bytes": got["bytes"],
                        "text": chain.get("text") or "",
                        "omitted_spans": chain.get("omitted_spans") or [],
                        "note": note})
        except Exception as exc:
            note = (note + "；" if note else "") + "升级链不可用：%r" % (exc,)
    counts = got.get("counts") or {"active": len(got["chunks"]), "passive": 0}
    passive_note = ""
    if counts.get("passive"):
        passive_note = "其中被动（设备自己吐的）%d 段 / %d 字节" % (
            counts["passive"],
            sum(int(c.get("passive_bytes") or 0) for c in got["chunks"]
                if c.get("source") == "passive"))
        note = (note + "；" + passive_note) if note else passive_note
    try:
        from . import bounds as _bounds
        _scope = _bounds.describe(paths, str(getattr(args, "scene", "") or ""))
    except Exception:
        _scope = {}
    return _ok({"channel": channel, "read_mode": read_mode,
                **({"mode_note": mode_note} if mode_note else {}),
                "bytes": got["bytes"], "chunks": len(got["chunks"]),
                "counts": counts, "lines": total,
                "truncated": got["truncated"], "ts_source": got["ts_source"],
                "max_error_ms": got["max_error_ms"],
                **({"includes": _scope.get("includes"),
                    "excludes": _scope.get("excludes")} if _scope else {}),
                **({"omitted_spans": omitted_spans} if omitted_spans else {}),
                **({"view_summary": view_summary} if view_summary else {}),
                **({"sampled": note} if note else {}),
                "text": picked_text})

