# -*- coding: utf-8 -*-
"""自适应时间窗控制器（对面 14:00 定稿版）。

要点：
  · 三个阈值：时间软阈值 t（0.5~10s）、字符软阈值 800、字符硬上限 3000
  · 三态方向（仅内部用）：over（触到 3000 或截断）/ under（<5 行或 <300 字符）/ in（300~800 且未截断）
  · 调窗用乘法：t *= exp(±k)，k∈[0.03, 0.40]；连续同向 k*1.5，方向翻转 k*0.5；t 夹 0.5~10
  · 稳定期：连续 4 次 in -> 停止微调；之后每 20 次强制探针
  · 探针：k = max(0.03, min(0.20, k*2))，方向与最近一次调整相反；记 probe=true，**不参与 k 调整**
  · 学习粒度：(场景, 通道, 模型)
"""
import io
import json
import math
import os
import time

WIN_MIN, WIN_MAX, WIN_DEFAULT = 0.5, 10.0, 5.0
K_MIN, K_MAX = 0.03, 0.40
K_PROBE_MAX = 0.20
SOFT_LINES = 5
SOFT_CHARS_LOW, SOFT_CHARS_HIGH = 300, 800
HARD_CHARS = 3000
STABLE_IN_A_ROW = 4
PROBE_EVERY = 20


def _state_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "calib-state.json")


def _calib_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "calib.jsonl")


def _key(scene, channel, model):
    return "%s|%s|%s" % (str(scene or "-"), str(channel or "-"), str(model or "default"))


def _load(paths):
    try:
        with io.open(_state_path(paths), encoding="utf-8") as handle:
            return json.load(handle) or {}
    except (OSError, ValueError):
        return {}


def _save(paths, data):
    path = _state_path(paths)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except OSError:
        pass


def _cell(data, key):
    cell = data.get(key) or {}
    cell.setdefault("t", WIN_DEFAULT)
    cell.setdefault("k", K_MIN)
    cell["direction"] = int(cell.get("direction") or 0)   # 1=放大 / -1=缩小 / 0=不动
    cell.setdefault("in_a_row", 0)          # 连续 in 的次数
    cell.setdefault("since_probe", 0)       # 离上次探针的读数次数
    cell.setdefault("n", 0)
    return cell


KNOB_KEYS = ("read_seconds", "window_hint", "watch_for", "monitor_s", "detail", "note")


def _knob_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "ai-knobs.json")


def read_knobs(paths):
    """只返回六个白名单键；其余键只读不生效（列在 ignored）。"""
    try:
        with io.open(_knob_path(paths), encoding="utf-8-sig") as handle:
            raw = json.load(handle) or {}
    except (OSError, ValueError):
        raw = {}
    return {"knobs": {key: raw.get(key) for key in KNOB_KEYS},
            "ignored": sorted(key for key in raw if key not in KNOB_KEYS)}


def write_knobs(paths, **values):
    bad = [key for key in values if key not in KNOB_KEYS]
    if bad:
        raise ValueError("只有这六个键可写：%s（拒绝：%s）"
                         % (" / ".join(KNOB_KEYS), "、".join(bad)))
    data = read_knobs(paths)["knobs"]
    data.update(values)
    path = _knob_path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False)
    return data


def clear_knobs(paths):
    return write_knobs(paths, read_seconds=None, window_hint=None, watch_for=None,
                       monitor_s=None, detail="verdict", note="")


def watch_hit(knobs, lines):
    """watch_for={"tag":"$S","equals":"1"} 是否命中；没配返回 None。"""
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


def next_window(paths, scene="", channel="", model="default"):
    """下一次读多久（秒）。"""
    data = _load(paths)
    key = _key(scene, channel, model)
    cell = _cell(data, key)
    return round(max(WIN_MIN, min(WIN_MAX, float(cell["t"]))), 2)


def classify(lines, chars, truncated=False):
    """三态：over / under / in（只在内部用）。"""
    if truncated or chars >= HARD_CHARS:
        return "over"
    if lines < SOFT_LINES or chars < SOFT_CHARS_LOW:
        return "under"
    if SOFT_CHARS_LOW <= chars <= SOFT_CHARS_HIGH:
        return "in"
    return "over" if chars > SOFT_CHARS_HIGH else "under"


def record(paths, scene="", channel="", model="default", lines=0, chars=0,
           truncated=False, probe=False):
    """记一次读数，返回 {t, prev, k, probe, state, note}。probe 记录不参与 k 调整。"""
    data = _load(paths)
    key = _key(scene, channel, model)
    cell = _cell(data, key)
    prev_t = float(cell["t"])
    state = classify(int(lines or 0), int(chars or 0), bool(truncated))

    # 第 20 次强制探针（稳定期才需要探）
    if not probe and cell["in_a_row"] >= STABLE_IN_A_ROW and cell["since_probe"] >= PROBE_EVERY:
        probe = True

    k = float(cell["k"])
    direction = int(cell["direction"])
    if probe:
        k = max(K_MIN, min(K_PROBE_MAX, k * 2))
        want = -direction if direction else -1
        t = prev_t * math.exp(want * k)
        note = "探针（k=%.2f，%s）" % (k, "放大" if want > 0 else "缩小")
        cell["since_probe"] = 0
        cell["probe_at"] = round(time.time(), 3)
    else:
        want = 1 if state == "under" else (-1 if state == "over" else 0)
        if want == 0:
            cell["in_a_row"] = int(cell["in_a_row"]) + 1
            cell["since_probe"] = int(cell["since_probe"]) + 1
            t = prev_t
            note = "区间内（不动）"
        else:
            if direction and want != direction:
                k = max(K_MIN, k * 0.5)          # 方向翻转 -> 变小步
            elif direction == want:
                k = min(K_MAX, k * 1.5)          # 连续同向 -> 变大步
            t = prev_t * math.exp(want * k)
            cell["direction"] = int(want)
            cell["in_a_row"] = 0
            cell["since_probe"] = int(cell["since_probe"]) + 1
            note = "%s（k=%.2f）" % ("放大" if want > 0 else "缩小", k)
        cell["k"] = round(k, 3)

    t = max(WIN_MIN, min(WIN_MAX, t))
    cell["t"] = round(t, 2)
    cell["n"] = int(cell["n"]) + 1
    data[key] = cell
    _save(paths, data)

    moved = 0
    if t > prev_t + 1e-9:
        moved = 1
    elif t < prev_t - 1e-9:
        moved = -1
    row = {"window_s": round(t, 2), "k": round(k, 3),
           "direction": int(moved),
           "lines": int(lines or 0), "chars": int(chars or 0),
           "truncated": bool(truncated), "scene": scene, "channel": channel,
           "model": model, "state": state, "probe": bool(probe)}
    try:
        os.makedirs(os.path.dirname(_calib_path(paths)), exist_ok=True)
        with io.open(_calib_path(paths), "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass

    note_text = note
    if not probe and prev_t and abs(t - prev_t) / prev_t > 0.20:
        note_text = "时间窗 %.1f 秒（上次 %.1f，%s %s）" % (
            t, prev_t, "缩小" if t < prev_t else "放大", "%.1f" % abs(t - prev_t))
    return {"t": round(t, 2), "prev": round(prev_t, 2), "k": round(k, 3),
            "probe": bool(probe), "state": state, "note": note_text,
            "show_note": bool(probe or (prev_t and abs(t - prev_t) / prev_t > 0.20))}


def report(paths, scene="", channel="", model=""):
    """够用率 vs 时间窗（出表用；不再写"够用/不够用"给人看）。"""
    rows = []
    try:
        with io.open(_calib_path(paths), encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        rows = []
    if scene:
        rows = [row for row in rows if row.get("scene") == scene]
    if channel:
        rows = [row for row in rows if row.get("channel") == channel]
    buckets = {}
    for row in rows:
        key = round(float(row.get("window_s") or 0), 1)
        cell = buckets.setdefault(key, {"n": 0, "in_range": 0})
        cell["n"] += 1
        if row.get("state") == "in":
            cell["in_range"] += 1
    table = [{"window_s": key, "n": cell["n"],
              "in_range_rate": round(cell["in_range"] / cell["n"], 3)}
             for key, cell in sorted(buckets.items())]
    feasible = next((row["window_s"] for row in table if row["in_range_rate"] >= 0.95), None)
    if len(rows) < 30:
        note = "样本不足（%d 条，至少 30）" % len(rows)
    elif feasible is not None and float(feasible) <= WIN_MIN:
        note = ("结论落在下限：样本里没有'不够用'的证据，但也不代表 0.5 秒真的够用 —— "
                "建议补 0.3/0.5 两档的对照样本")
    else:
        note = ""
    return {"rows": len(rows), "table": table, "feasible_s": feasible, "note": note}
