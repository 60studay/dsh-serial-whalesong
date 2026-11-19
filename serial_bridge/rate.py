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

    def _want(self, lines_per_sec, bytes_per_sec):
        if self.mode == "legacy":
            return "processed" if (lines_per_sec > self.enter_lps
                                   or bytes_per_sec > self.enter_bps) else ""
        return "legacy" if (lines_per_sec < self.exit_lps
                            and bytes_per_sec < self.exit_bps) else ""

    def feed(self, lines_per_sec, bytes_per_sec, now=None):
        """喂一次观测；返回 {"mode": 当前模式, "switched": bool, "note": str}。"""
        now = float(now if now is not None else time.time())
        want = self._want(float(lines_per_sec or 0), float(bytes_per_sec or 0))
        if not want:
            self._pending, self._since = "", 0.0
            return {"mode": self.mode, "switched": False, "note": ""}
        if want != self._pending:
            self._pending, self._since = want, now
            return {"mode": self.mode, "switched": False,
                    "note": "准备切到 %s（等 %.1f 秒）" % (want, self.hold_s)}
        if now - self._since >= self.hold_s:
            old = self.mode
            self.mode = want
            self._pending, self._since = "", 0.0
            return {"mode": self.mode, "switched": True,
                    "note": "读法切换 %s -> %s（%.1f 行/秒, %.0f B/秒）"
                            % (old, self.mode, lines_per_sec, bytes_per_sec)}
        return {"mode": self.mode, "switched": False,
                "note": "继续观察 %.1f/%.1f 秒" % (now - self._since, self.hold_s)}


def samples_from(chunks, window_s=2.0):
    """从 chunks（[{ts_ms, bytes}]）算 (行/秒, 字节/秒)，滑动窗口用最近 window_s。"""
    if not chunks:
        return 0.0, 0.0
    stamps = [int(chunk.get("ts_ms") or 0) for chunk in chunks]
    newest = max(stamps)
    lo = newest - int(window_s * 1000)
    picked = [chunk for chunk in chunks if int(chunk.get("ts_ms") or 0) >= lo]
    if not picked:
        return 0.0, 0.0
    span = max(0.5, (newest - min(int(c.get("ts_ms") or 0) for c in picked)) / 1000.0)
    total_bytes = sum(len(c.get("bytes") or b"") for c in picked)
    lines = 0
    for chunk in picked:
        data = chunk.get("bytes") or b""
        lines += data.count(b"\n")
    return lines / span, total_bytes / span


def mode_note(result):
    return str((result or {}).get("note") or "")


def load_guard(runtime_root, state_file="read-rate.json"):
    """从 state/read-rate.json 恢复 RateGuard（跨进程连续判断）。"""
    import io as _io, json as _json, os as _os

    path = _os.path.join(str(runtime_root or "."), "state", state_file)
    data = {}
    try:
        with _io.open(path, encoding="utf-8") as handle:
            data = _json.load(handle) or {}
    except (OSError, ValueError):
        data = {}
    guard = RateGuard(mode=str(data.get("mode") or "legacy"))
    guard._since = float(data.get("since") or 0)
    guard._pending = str(data.get("pending") or "")
    return guard, path


def save_guard(guard, path):
    import io as _io, json as _json, os as _os

    try:
        _os.makedirs(_os.path.dirname(path), exist_ok=True)
        with _io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            _json.dump({"mode": guard.mode, "since": guard._since,
                        "pending": guard._pending}, handle, ensure_ascii=False)
    except OSError:
        pass
