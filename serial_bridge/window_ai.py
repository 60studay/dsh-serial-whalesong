# -*- coding: utf-8 -*-
"""W6 自适应窗口（求最小可行窗口）+ W8 盯值口子 + W5 六个键。

设计稿 §5/§6/§7：
  ai-knobs.json 只有六个键：read_seconds / window_hint / watch_for / monitor_s / detail / note
  调窗：够用且成本高 -> t*0.9；不够用 -> t*1.3；每 10 次 1 次探索（t*2 或 t/2）
       上限 10s、下限 0.5s；连续 5 次 bad 或换模型 -> 重置 5s
  watch_for 命中前**不进学习**；命中后 monitor_s 长时监视；超时清除
"""
import io
import json
import os
import random
import time

KNOB_KEYS = ("read_seconds", "window_hint", "watch_for", "monitor_s", "detail", "note")

WIN_MIN, WIN_MAX, WIN_DEFAULT = 0.5, 10.0, 5.0
SHRINK, EXPAND = 0.9, 1.3
EXPLORE_EVERY = 10
DRIFT_BAD = 5
ENOUGH_RATE = 0.95


def _knob_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "ai-knobs.json")


def _calib_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "calib.jsonl")


def _calib_state(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "calib-state.json")


def read_knobs(paths):
    """只返回六个白名单键；其余键**只读不生效**（返回里单列 ignored）。"""
    try:
        with io.open(_knob_path(paths), encoding="utf-8-sig") as handle:
            raw = json.load(handle) or {}
    except (OSError, ValueError):
        raw = {}
    knobs = {key: raw.get(key) for key in KNOB_KEYS}
    ignored = sorted(key for key in raw if key not in KNOB_KEYS)
    return {"knobs": knobs, "ignored": ignored}


def write_knobs(paths, **values):
    """写六个键之一/之几；非法键直接报错（不许悄悄丢）。"""
    bad = [key for key in values if key not in KNOB_KEYS]
    if bad:
        raise ValueError("只有这六个键可写：%s（拒绝：%s）"
                         % (" / ".join(KNOB_KEYS), "、".join(bad)))
    data = read_knobs(paths)["knobs"]
    data.update({key: value for key, value in values.items()})
    path = _knob_path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False)
    return data


def clear_knobs(paths):
    return write_knobs(paths, read_seconds=None, window_hint=None, watch_for=None,
                       monitor_s=None, detail="verdict", note="")


# ── W8 盯值 ────────────────────────────────────────────
def watch_hit(knobs, lines):
    """watch_for={"tag":"$S","equals":"1"} 是否命中；没配就是 None。"""
    watch = (knobs or {}).get("watch_for")
    if not watch:
        return None
    tag = str(watch.get("tag") or "")
    equals = str(watch.get("equals") or "")
    for line in lines or []:
        text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
        if not tag or tag not in text:
            continue
        parts = [part.strip() for part in text.replace(",", " ").split()]
        if not equals or equals in parts or text.strip().endswith(equals):
            return text.strip()
    return None


# ── W6 调窗 ────────────────────────────────────────────
def _load_state(paths, model):
    try:
        with io.open(_calib_state(paths), encoding="utf-8") as handle:
            data = json.load(handle) or {}
    except (OSError, ValueError):
        data = {}
    return data.get(model) or {"window_s": WIN_DEFAULT, "n": 0, "bad_run": 0}


def _save_state(paths, model, state):
    path = _calib_state(paths)
    try:
        with io.open(path, encoding="utf-8") as handle:
            data = json.load(handle) or {}
    except (OSError, ValueError):
        data = {}
    data[model] = state
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False)


def next_window(paths, model="default"):
    """下一次读多久（只读，不改学习状态）。"""
    state = _load_state(paths, model)
    window = float(state.get("window_s") or WIN_DEFAULT)
    return round(max(WIN_MIN, min(WIN_MAX, window)), 2)


def record(paths, model, verdict, expanded=False, chars=0, calls=1, elapsed_ms=0,
           watched=False):
    """记一次读数结果：更新 t + 写 calib.jsonl。

    · 每第 10 次**强制探索**（t*2 或 t/2），返回 explore=True 并写进 calib
    · 其余：够用 -> 压小（t<=0.8 时只 ×0.95）；不够用 -> ×1.3
    · 连续 5 次 bad -> 重置 5s
    · 盯值命中前（watched=True）不进学习
    """
    if watched:
        return {"window_s": next_window(paths, model), "verdict": str(verdict),
                "explore": False, "note": "盯值命中前豁免（不进学习）"}
    state = _load_state(paths, model)
    window = float(state.get("window_s") or WIN_DEFAULT)
    state["n"] = int(state.get("n") or 0) + 1

    explore = state["n"] % EXPLORE_EVERY == 0
    note = ""
    if explore:
        window = window * 2 if random.random() < 0.5 else window / 2
        note = "探索（第 %d 次）" % state["n"]
    else:
        enough = (str(verdict).lower() not in ("bad", "fail")) and not expanded
        if enough:
            factor = 0.95 if window <= 0.8 else SHRINK      # ② 贴近下限要减速
            window *= factor
            state["bad_run"] = 0
            note = "够用 -> ×%.2f" % factor
        else:
            window *= EXPAND
            state["bad_run"] = int(state.get("bad_run") or 0) + 1
            note = "不够用 -> ×%.2f" % EXPAND
        if state.get("bad_run", 0) >= DRIFT_BAD:
            window = WIN_DEFAULT
            state["bad_run"] = 0
            note = "连续 %d 次 bad，重置 %ss" % (DRIFT_BAD, WIN_DEFAULT)

    state["window_s"] = max(WIN_MIN, min(WIN_MAX, round(window, 2)))
    _save_state(paths, model, state)

    row = {"ts": round(time.time(), 3), "model": model, "window_s": state["window_s"],
           "expanded": bool(expanded), "explore": bool(explore),
           "chars": int(chars), "calls": int(calls),
           "elapsed_ms": int(elapsed_ms), "verdict": str(verdict)}
    path = _calib_path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"window_s": state["window_s"], "verdict": str(verdict),
            "explore": bool(explore), "note": note}


def report(paths, model=""):
    """够用率 vs t 表 + 最小可行窗口（样本 <30 标"样本不足"）。"""
    rows = []
    try:
        with io.open(_calib_path(paths), encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if model and row.get("model") != model:
                    continue
                rows.append(row)
    except OSError:
        rows = []
    buckets = {}
    for row in rows:
        key = round(float(row.get("window_s") or 0), 1)
        cell = buckets.setdefault(key, {"n": 0, "ok": 0})
        cell["n"] += 1
        if not row.get("expanded") and str(row.get("verdict")).lower() not in ("bad", "fail"):
            cell["ok"] += 1
    table = [{"window_s": key, "n": cell["n"], "enough_rate": round(cell["ok"] / cell["n"], 3)}
             for key, cell in sorted(buckets.items())]
    feasible = next((row["window_s"] for row in table if row["enough_rate"] >= ENOUGH_RATE), None)
    if len(rows) < 30:
        note = "样本不足（%d 条，至少 30）" % len(rows)
    elif feasible is not None and float(feasible) <= WIN_MIN:
        note = ("结论落在下限：样本里没有'不够用'的证据，但也不代表 0.5 秒真的够用 —— "
                "建议补 0.3/0.5 两档的对照样本")
    elif feasible is not None and float(feasible) <= 0.8:
        note = "已接近下限，建议人工确认"
    else:
        note = ""
    return {"rows": len(rows), "table": table, "feasible_s": feasible, "note": note}
