# -*- coding: utf-8 -*-
"""观测面板（第 3 件）：页面一行回答"压缩生效了吗 / 这个窗口省了什么 / 哪里出过错"。

为什么单独一层
    这些数字分散在 pipeline（模式/解析率）、capture（带宽）、rules（告警）三处，
    页面不该自己去拼三份状态文件 —— 后端合成一行，页面只负责显示。

数据来源（都不新增写入方）
    · pipeline._to_processed 每次压缩后写一行 state/observe.json（最近一次视图的样子）
    · capture 的 idx 用来算"最近 N 秒收了多少字节"（带宽）
    · state/alerts.jsonl 最后一条 = 最近告警
"""
import json
import os

STATE = "observe.json"
WINDOW_S = 10.0


def _path(paths):
    return os.path.join(str(paths.get("runtime_root") or ""), "state", STATE)


def remember(paths, info):
    """记下"最近一次压缩视图"的样子（pipeline 调用，失败不影响发送）。"""
    row = {"at": int(__import__("time").time() * 1000)}
    for key in ("mode", "parse", "parse_reason", "omitted", "before", "after", "scene"):
        if info.get(key) is not None:
            row[key] = info.get(key)
    try:
        path = _path(paths)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(row, handle, ensure_ascii=False)
    except OSError:
        return


def last(paths):
    try:
        with open(_path(paths), encoding="utf-8-sig") as handle:
            return json.load(handle) or {}
    except (OSError, ValueError):
        return {}


def bandwidth(paths, channel, seconds=WINDOW_S):
    """最近 N 秒收到多少字节（用 capture 的 idx，不额外统计）。"""
    import time

    from . import capture

    now = int(time.time() * 1000)
    try:
        got = capture.read_any(paths, channel, now - int(seconds * 1000), now, 0)
        return {"bytes": int(got.get("bytes") or 0), "seconds": seconds,
                "bps": round((got.get("bytes") or 0) / seconds, 1)}
    except Exception:
        return {"bytes": 0, "seconds": seconds, "bps": 0.0}


def last_alert(paths, scene):
    """G3：最近一条**值得摘要**的告警（notify!=false 且 10 分钟内）；更旧的只报条数。"""
    import time as _time
    now = _time.time()
    try:
        from .state import SharedState
        rows = SharedState(paths["runtime_root"], scene).read_alerts(50, scene=scene)
        if not rows:
            return {}
        fresh, older = [], 0
        for row in rows:
            if row.get("notify") is False:   # AI/CLI 发的失败：不占状态行
                continue
            try:
                ts = float(row.get("ts") or 0)
            except (TypeError, ValueError):
                ts = 0.0
            if ts and (now - ts) <= 600:
                fresh.append(row)
            else:
                older += 1
        if not fresh:
            if older:
                return {"at": "", "text": "更早还有 %d 条告警（设置里看）" % older,
                        "stale": True, "older": older}
            return {}
        row = fresh[-1]
        # 只留"规则名 + 一句原因"：整条 JSON 塞进观测行会把那一行撑得没法看
        rule = str(row.get("rule") or row.get("name") or "").strip()
        reason = str(row.get("reason") or row.get("text") or "").strip()
        text = (rule + "：" + reason) if rule else reason
        return {"at": row.get("at") or row.get("ts") or "", "text": text[:40]}
    except Exception:
        return {}


def panel(paths, scene, channel, mode_info=None):
    """合成页面那一行要的全部数字。"""
    view = last(paths)
    before = int(view.get("before") or 0)
    after = int(view.get("after") or 0)
    ratio = round(after / float(before), 3) if before else None
    return {
        "mode": (mode_info or {}).get("mode") or view.get("mode") or "",
        "mode_source": (mode_info or {}).get("source") or "",
        "parse": view.get("parse") or "未跑过",
        "parse_reason": view.get("parse_reason") or "",
        "ratio": ratio,
        "before": before, "after": after,
        "omitted": view.get("omitted") or {},
        "bandwidth": bandwidth(paths, channel),
        "alert": last_alert(paths, scene),
        "at": view.get("at") or 0,
    }


def render_line(data):
    """一句话（页面/CLI 都能直接用）。"""
    if not data:
        return "观测：还没有数据"
    parts = []
    if data.get("mode"):
        parts.append("模式 %s%s" % (data["mode"],
                                   "(%s)" % data["mode_source"] if data.get("mode_source") else ""))
    if data.get("parse"):
        # 14:30（A2）：四态要用人话，别把 "没有匹配帧" 写成 "解析失败"
        from . import parse_state
        parts.append(parse_state.label(data["parse"]))
    if data.get("ratio") is not None:
        before = data.get("before") or 0
        after = data.get("after") or 0
        ratio = data["ratio"]
        # B3：不再写"197→491 字符（249%）"这种看着像膨胀的百分比
        if ratio < 1:
            parts.append("原始 %d 字节（中文占多，视图 %d 字符，压到 %.0f%%）"
                         % (before, after, ratio * 100))
        else:
            parts.append("原始 %d 字节（中文占多，视图 %d 字符）" % (before, after))
    omitted = data.get("omitted") or {}
    if omitted:
        parts.append("省略 " + "、".join("%s×%s" % (k, v) for k, v in omitted.items()))
    bw = data.get("bandwidth") or {}
    if bw.get("bps"):
        parts.append("%.0f B/s" % bw["bps"])
    alert = data.get("alert") or {}
    if alert.get("text"):
        parts.append(alert["text"] if alert.get("stale") else "最近告警：%s" % alert["text"])
    return " · ".join(parts)
