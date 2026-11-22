# -*- coding: utf-8 -*-
"""U 组：中断型值守（U1/U2/U3）。

规则（对面 11:00）：
  U1 中断型事件立刻叫醒：错误词 / 命令没回包 / 帧丢失 / 告警 / 设备重新上电
  U2 遥测数据流**永远不叫醒**（只落盘 + 进摘要）
  U3 同类中断 60 秒内只叫一次；一小时最多 6 次，超了只记账
叫醒源用 actions 里的 kind=event（不新建系统），本模块只做"该不该叫"。
"""
import io
import json
import os
import time

DEDUPE_S = 60
MAX_PER_HOUR = 6

INTERRUPT_KINDS = ("错误", "error", "fail", "fault", "告警", "alert", "帧丢失",
                   "没回包", "超时", "timeout", "重新上电", "reboot", "power", "reset")
TELEMETRY_HINTS = ("帧间隔异常", "高频", "字段跳变", "遥测", "telemetry", "read_mode")


def _ledger(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "interrupt-log.jsonl")


def is_interrupt(kind="", summary=""):
    """中断型 or 遥测型。遥测型优先（"帧间隔异常"这类是数据特征，不是中断）。"""
    text = ("%s %s" % (kind or "", summary or "")).lower()
    for hint in TELEMETRY_HINTS:
        if hint.lower() in text:
            return False
    for hint in INTERRUPT_KINDS:
        if hint.lower() in text:
            return True
    return False


def _recent(paths, now, seconds):
    rows = []
    path = _ledger(paths)
    if os.path.isfile(path):
        try:
            with io.open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
    return [row for row in rows if float(row.get("at") or 0) >= now - seconds]


def classify(kind="", summary=""):
    """三分类：telemetry / interrupt / unknown（未知不再静默当遥测）。"""
    text = ("%s %s" % (kind or "", summary or "")).lower()
    for hint in TELEMETRY_HINTS:
        if hint.lower() in text:
            return "telemetry"
    for hint in INTERRUPT_KINDS:
        if hint.lower() in text:
            return "interrupt"
    return "unknown"


def is_interrupt(kind="", summary=""):
    """未知类型按中断处理（宁可多叫，靠去重与小时上限兜住）。"""
    return classify(kind, summary) in ("interrupt", "unknown")


def decide(paths, kind, summary="", now=None):
    """决定这次中断要不要叫醒；返回 {wake, reason, kind, category}（会记账）。"""
    now = float(now if now is not None else time.time())
    kind = str(kind or "event")
    summary = str(summary or "")
    category = classify(kind, summary)

    if category == "telemetry":
        reason = "遥测型：不叫醒（只落盘）"
        _write(paths, {"at": now, "kind": kind, "summary": summary[:200],
                       "wake": False, "category": category, "reason": reason})
        return {"wake": False, "reason": reason, "kind": kind, "category": category}

    prefix = "中断型：立刻叫醒" if category == "interrupt" else "未知类型，按中断处理"

    recent = _recent(paths, now, 3600)
    woke_rows = [row for row in recent if row.get("wake")]
    # ① 全局小时上限：不分 kind，一小时内叫满 6 次就只记账
    if len(woke_rows) >= MAX_PER_HOUR:
        reason = "一小时已叫 %d 次，超上限只记账" % len(woke_rows)
        _write(paths, {"at": now, "kind": kind, "summary": summary[:200],
                       "wake": False, "category": category, "reason": reason})
        return {"wake": False, "reason": reason, "kind": kind, "category": category}

    same = [row for row in woke_rows if row.get("kind") == kind]
    last = same[-1] if same else None
    if last and now - float(last.get("at") or 0) < DEDUPE_S:
        reason = "同类 60 秒内已叫过（%.0f 秒前）" % (now - float(last["at"]))
        _write(paths, {"at": now, "kind": kind, "summary": summary[:200],
                       "wake": False, "category": category, "reason": reason})
        return {"wake": False, "reason": reason, "kind": kind, "category": category}

    reason = prefix
    _write(paths, {"at": now, "kind": kind, "summary": summary[:200],
                   "wake": True, "category": category, "reason": reason})
    return {"wake": True, "reason": reason, "kind": kind, "category": category}


def _write(paths, row):
    path = _ledger(paths)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def feed_events(paths, rows, now=None):
    """把 actions 里 kind=event 的行喂进来，返回该叫醒的那些。"""
    woke = []
    for row in rows or []:
        got = decide(paths, row.get("kind") or "event", row.get("summary") or "", now=now)
        if got["wake"]:
            woke.append({"kind": row.get("kind"), "summary": row.get("summary")})
    return woke


def ledger(paths, limit=50):
    path = _ledger(paths)
    rows = []
    if os.path.isfile(path):
        try:
            with io.open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except ValueError:
                            continue
        except OSError:
            pass
    return rows[-int(limit or 50):]
