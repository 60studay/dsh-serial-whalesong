# -*- coding: utf-8 -*-
"""A：默认低速读法 + 带滞后的自动升级（对面 00:05 派工 A）。"""
import io
import time

ENTER_LPS = 30.0
ENTER_BPS = 1000.0
EXIT_LPS = 15.0
EXIT_BPS = 500.0
HOLD_S = 3.0


class RateGuard:
    """按滑动窗口决定 legacy / processed。

    升级：行/秒 > 30 **或** 字节/秒 > 1000，连续 3 秒
    降级：降到一半以下（15 行/秒 且 500 B/s），连续 3 秒
    目的：卡在阈值附近不许来回跳（滞后）。
    """

    def __init__(self, mode="legacy", enter_lps=ENTER_LPS, enter_bps=ENTER_BPS,
                 exit_lps=EXIT_LPS, exit_bps=EXIT_BPS, hold_s=HOLD_S):
        self.mode = str(mode or "legacy")
        self.enter_lps, self.enter_bps = enter_lps, enter_bps
        self.exit_lps, self.exit_bps = exit_lps, exit_bps
        self.hold_s = hold_s
        self._since = 0.0
        self._pending = ""
        self.last_high_at = 0.0
        self.last_low_at = 0.0
        self.last_seen_at = 0.0

    def _want(self, lines_per_sec, bytes_per_sec):
        if self.mode == "legacy":
            return "processed" if (lines_per_sec > self.enter_lps
                                   or bytes_per_sec > self.enter_bps) else ""
        return "legacy" if (lines_per_sec < self.exit_lps
                            and bytes_per_sec < self.exit_bps) else ""

    def feed(self, lines_per_sec, bytes_per_sec, now=None):
        """喂一次观测；返回 {"mode", "switched", "note"}。

        降级用**时间戳锚点**（对面 03:55）：CLI 每次是独立瞬时进程，
        "连续 3 秒观察"永远等不到 —— 所以改成
          · 本批速率 > 阈值 -> processed，记 last_high_at
          · now - last_high_at > hold_s **且** 本批 < 半阈值 -> legacy，记 last_low_at
        """
        now = float(now if now is not None else time.time())
        lps = float(lines_per_sec or 0)
        bps = float(bytes_per_sec or 0)
        note = ""
        if self.mode == "legacy":
            if lps > self.enter_lps or bps > self.enter_bps:
                if not self.last_high_at or now - self.last_high_at > self.hold_s:
                    self.mode = "processed"
                    self.last_high_at = now
                    note = "读法切换 legacy -> processed（%.1f 行/秒, %.0f B/秒）" % (lps, bps)
                else:
                    self.last_high_at = max(self.last_high_at, now - self.hold_s)
                    note = ""
            else:
                self.last_high_at = 0.0
        else:
            low = lps < self.exit_lps and bps < self.exit_bps
            high_anchor = float(self.last_high_at or 0)
            if low and (not high_anchor or now - high_anchor > self.hold_s):
                self.mode = "legacy"
                self.last_low_at = now
                note = "读法切换 processed -> legacy（%.1f 行/秒, %.0f B/秒）" % (lps, bps)
            elif lps > self.enter_lps or bps > self.enter_bps:
                self.last_high_at = now
        self.last_seen_at = now
        return {"mode": self.mode, "switched": bool(note), "note": note}

def samples_from(chunks, window_s=2.0):
    """算 (行/秒, 字节/秒)。

    对面 16:25：**分子与分母必须同源**。
    以前分母固定 window_s（2 秒），而 chunk 稀疏时（每 15 秒才一块）
    整块字节 / 2 秒会虚高几十倍 -> 低速数据被误判成 processed。
    现在：span = 选中块首 ts 到末 ts（下限 0.5 秒），
         窗口用"真实跨度"截取，分母也用真实跨度。
    """
    if not chunks:
        return 0.0, 0.0

    def _ts(chunk):
        return int(chunk.get("ts_ms") or 0)

    stamps = [_ts(chunk) for chunk in chunks if _ts(chunk)]
    if not stamps:
        return 0.0, 0.0
    newest, oldest = max(stamps), min(stamps)
    lo = newest - int(float(window_s) * 1000)
    picked = [chunk for chunk in chunks if _ts(chunk) >= lo] if window_s else list(chunks)
    if not picked:
        picked = list(chunks)
    picked_stamps = [_ts(chunk) for chunk in picked if _ts(chunk)]
    first, last = min(picked_stamps), max(picked_stamps)
    span = max(0.5, (last - first) / 1000.0)
    total_bytes = sum(len(chunk.get("bytes") or b"") for chunk in picked)
    lines = 0
    for chunk in picked:
        data = chunk.get("bytes") or b""
        lines += data.count(b"\n")
    return lines / span, total_bytes / span
