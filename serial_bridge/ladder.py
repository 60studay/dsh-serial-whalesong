# -*- coding: utf-8 -*-
"""V2 升级链（对面 16:20 定的树形，不是直线）。

问一个问题：
  L-1 索引能不能答？ --能--> 直接答（0 取数）
        |不能
        +-- 当前低速（legacy）--> L1 读原始区间 --> L2 换/加区间 --> L3 补采
        +-- 当前高速（processed）--> L1 抽帧+省略 --> L2 按 omitted_spans 回取 --> L3 补采

硬约束：一次问答最多升 2 级；每次升写一句原因。
"""
import time

MAX_STEPS = 2
EXCEPTION_WORDS = ("异常", "错误", "出过事", "报错", "故障")


def _mode_of(paths, channel, from_ms, to_ms):
    """当前读法：用 rate 的整段平均（与 cli_raw 一致）。"""
    try:
        from . import capture, rate
        got = capture.read_any(paths, channel, from_ms, to_ms, 0)
        lps, bps = rate.samples_from(got.get("chunks") or [], window_s=10 ** 6)
        if lps > rate.ENTER_LPS or bps > rate.ENTER_BPS:
            return "processed", got
        return "legacy", got
    except Exception:
        return "legacy", {"chunks": []}


def _index_answer(paths, channel, from_ms, to_ms, question):
    """L-1：能不能用索引直接答（事件流 / 目录 / 能力边界）。"""
    facts = {}
    try:
        from . import events
        rows = events.listing(paths["runtime_root"], from_ms / 1000.0, to_ms / 1000.0)
        facts["events"] = rows
    except Exception:
        facts["events"] = []
    try:
        from . import capture
        got = capture.read_any(paths, channel, from_ms, to_ms, 0)
        facts["chunks"] = len(got.get("chunks") or [])
        facts["bytes"] = got.get("bytes")
    except Exception:
        facts["chunks"], facts["bytes"] = 0, 0
    asked_exception = any(word in str(question or "") for word in EXCEPTION_WORDS)
    if asked_exception:
        if facts["events"]:
            lines = []
            for row in facts["events"][:5]:
                stamp = time.strftime("%H:%M:%S",
                                      time.localtime(float(row.get("t0") or 0)))
                lines.append("%s %s×%d" % (stamp, row.get("kind") or "?",
                                           int(row.get("count") or 1)))
            return {"answered": True,
                    "text": "这段时间出过 %d 件事：%s" % (len(facts["events"]), "；".join(lines)),
                    "reason": "L-1 事件流能直接回答（0 取数）"}
        return {"answered": True, "text": "这段时间事件流里没有异常记录",
                "reason": "L-1 事件流为空（0 取数）"}
    if facts["chunks"] == 0:
        return {"answered": True, "text": "这段时间没有数据（可查 silence：是没数据还是让口了）",
                "reason": "L-1 目录显示 0 块（0 取数）"}
    return {"answered": False, "reason": "索引答不了，要取数", "facts": facts}


def _fetch(paths, channel, from_ms, to_ms, mode, budget=800):
    """按读法取数：legacy 给原始（无省略），processed 走抽帧（有省略）。"""
    from . import capture, raw_view
    got = capture.read_any(paths, channel, from_ms, to_ms, 0)
    rows = raw_view.lines_of(got.get("chunks") or [])
    if mode == "processed":
        from . import view
        stamped = [(int(r.get("ts_ms") or 0), r["bytes"].decode("utf-8", "replace"))
                   for r in rows]
        sampled = view.sample(stamped, must_keep=[0, max(0, len(stamped) - 1)],
                             max_chars=budget)
        return {"text": sampled["text"], "omitted_spans": sampled.get("omitted_spans") or [],
                "lines": len(rows), "mode": "processed"}
    text = "\n".join(r["bytes"].decode("utf-8", "replace") for r in rows[:20])
    if len(text) > budget:                     # legacy 也守预算，但只截行边界、不加省略标记
        text = text[:budget]
        text = text[:text.rfind("\n")] if "\n" in text else text
    return {"text": "【原始】\n" + text, "omitted_spans": [], "lines": len(rows),
            "mode": "legacy"}


def answer(paths, channel, from_ms, to_ms, question="", budget=800):
    """跑一次升级链，返回 {level, text, steps, reason}。"""
    steps = []
    index = _index_answer(paths, channel, from_ms, to_ms, question)
    steps.append({"level": "L-1", "reason": index["reason"]})
    if index.get("answered"):
        return {"level": "L-1", "text": index["text"], "steps": steps,
                "omitted_spans": []}

    mode, _got = _mode_of(paths, channel, from_ms, to_ms)
    steps.append({"level": "L0", "reason": "读法判定：%s" % mode})
    if len(steps) > MAX_STEPS + 1:
        return {"level": "L0", "text": "", "steps": steps,
                "reason": "超过升级上限（最多 2 级）"}

    got = _fetch(paths, channel, from_ms, to_ms, mode, budget)
    steps.append({"level": "L1", "reason": "按 %s 取数（%d 行）" % (mode, got["lines"])})
    text = got["text"]
    omitted = got.get("omitted_spans") or []

    # L2：高速且有省略 -> 提示按区间回取；低速 -> 提示换/加区间
    if mode == "processed" and omitted:
        steps.append({"level": "L2", "reason": "可按 omitted_spans 回取（%d 段）" % len(omitted)})
        text += "\n〔可回取〕" + "；".join(
            "行 %d~%d" % (span[0], span[1]) for span in omitted[:3])
    elif len(text) >= budget - 2:
        steps.append({"level": "L2", "reason": "已到预算，换更小窗口或分两次取"})

    # L3：配了 extra_polls 就**真发一条**（30 秒防抖；一次问答最多 1 次）
    try:
        from . import bounds, polls
        from .config import load_scene
        scene_name = str(paths.get("_ladder_scene") or "")
        scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name) \
            if scene_name else None
        cfg = dict(scene.cfg or {}) if scene else {}
        if polls.polls_of(cfg):
            done = polls.try_once(paths, cfg, channel)
            if done and done.get("sent"):
                steps.append({"level": "L3",
                              "reason": "补采了 1 次（命令 %s，得 %d 行）"
                                        % (done.get("command"), len(done.get("rows") or []))})
                if done.get("rows"):
                    text += "\n〔补采〕" + str(done["rows"][-1].get("fields"))
            else:
                steps.append({"level": "L3",
                              "reason": "补采被防抖挡住：%s" % (
                                  (done or {}).get("reason") or "刚采过")})
        else:
            # 判据：没配 extra_polls 时**不出现 L3 步**，只在回答里说明
            text += "\n〔说明〕采不到单轮/分速：本场景没配 extra_polls（要配了才有这一级）"
    except Exception as exc:
        text += "\n〔说明〕补采不可用：%r" % (exc,)
    levels = [step["level"] for step in steps]
    level = "L3" if "L3" in levels else steps[-1]["level"]
    return {"level": level, "text": text, "steps": steps,
            "omitted_spans": omitted, "mode": mode}
