# -*- coding: utf-8 -*-
"""B66-b：补采节拍状态机（纯逻辑，可单测）。

三态：
  active —— 变化即续命，背靠背（间隔 0）；单次最长 30 秒，之后强制回 mid 5 拍再判
  mid    —— 300ms 起手；连续 10 秒没变化且 total 60 秒没变化 -> idle
  idle   —— 800ms；有任何变化 -> 立刻 active

规则（对面 05:45 确认）：
  · 变化即续命，不设拍数上限
  · 单次 active 上限 30 秒 -> 强制 mid 5 拍（冷却），再判
  · active 期间每 10 秒检查：这 10 秒变化 <2 次 -> 降 mid
  · 最小驻留：active>=2s、mid>=5s（防抖）
  · 手动/AI 发送 poll_wake() 立刻置 active（事件优先，硬约束）
"""

ACTIVE_MAX_MS = 30000
ACTIVE_MIN_MS = 2000
MID_MIN_MS = 5000
MID_DEFAULT_MS = 300
IDLE_MS = 800
IDLE_AFTER_MS = 60000
ACTIVE_QUIET_DEMOTE_MS = 10000
ACTIVE_QUIET_MIN_CHANGES = 2
COOLDOWN_TICKS = 5


class Cadence(object):
    def __init__(self, mid_ms=MID_DEFAULT_MS):
        self.mid_ms = int(mid_ms or MID_DEFAULT_MS)
        self.state = "mid"
        self.since = 0.0
        self.changes = 0
        self.window_start = 0.0
        self.window_changes = 0
        self.cooldown = 0
        self.last_change = 0.0

    def _to(self, state, now):
        if state != self.state:
            self.state = state
            self.since = now
            if state == "active":
                # 进入 active 必须重开观察窗，否则会被上一次留下的旧 window 立刻踢回 mid
                self.window_start = now
                self.window_changes = 0
                # 冷却计数只属于"上次 active 超时后的 mid 冷却期"，进了 active 就作废
                # （否则会在 active 里连减 5 拍又把人踢回 mid —— 对面 06:45 抓到的抖动）
                self.cooldown = 0

    def wake(self, now):
        """事件优先：手动/AI 命令 -> 立刻 active（不被最小驻留挡住）。"""
        self._to("active", now)
        self.last_change = now
        self.cooldown = 0

    def step(self, now, changed):
        dt = max(0.0, now - self.since)
        if changed:
            self.changes += 1
            self.window_changes += 1
            self.last_change = now
        if self.state == "active":
            if changed:
                self.window_changes = 0
                self.window_start = now
            if dt * 1000.0 >= ACTIVE_MAX_MS:
                self.cooldown = COOLDOWN_TICKS
                self._to("mid", now)
                return self._interval()
            if now - self.window_start >= ACTIVE_QUIET_DEMOTE_MS / 1000.0:
                if self.window_changes < ACTIVE_QUIET_MIN_CHANGES and dt * 1000.0 >= ACTIVE_MIN_MS:
                    self._to("mid", now)
                    return self._interval()
                self.window_changes = 0
                self.window_start = now
            return self._interval()
        # mid / idle
        if self.state == "mid" and self.cooldown > 0:
            # 上次 active 撞满 30 秒 -> 强制 5 拍 mid 冷却，期间不允许再升档
            self.cooldown -= 1
            return self._interval()
        if changed:
            if dt * 1000.0 >= MID_MIN_MS or self.state == "idle":
                self._to("active", now)
            return self._interval()
        if self.state == "mid":
            quiet = now - max(self.last_change, self.since)
            if dt * 1000.0 >= MID_MIN_MS and quiet * 1000.0 >= IDLE_AFTER_MS:
                self._to("idle", now)
        return self._interval()

    def _interval(self):
        if self.state == "active":
            return 0
        if self.state == "idle":
            return IDLE_MS
        return self.mid_ms


def changed_fields(prev, rows):
    """只比"数值字段"（total/spd）：丢行不算动作，也不更新快照。

    返回 (是否变化, 新快照)；快照按通道存 (total, spd)。
    """
    snap = {}
    for row in rows or []:
        fields = row.get("fields") or {}
        channel = str(fields.get("ch") or fields.get("channel") or "")
        if not channel:
            continue
        total = fields.get("total")
        spd = fields.get("spd")
        if total is None and spd is None:
            continue
        try:
            snap[channel] = (int(total if total is not None else -10 ** 9),
                             int(spd if spd is not None else -10 ** 9))
        except (TypeError, ValueError):
            continue
    if not prev:
        return False, snap
    changed = any(channel in prev and prev[channel] != value
                  for channel, value in snap.items())
    merged = dict(prev)
    merged.update(snap)
    return changed, merged
