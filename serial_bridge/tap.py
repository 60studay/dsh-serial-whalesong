# -*- coding: utf-8 -*-
"""serial_tap：最原始的全保真采集（对面 22:25 / 22:35）。

定位：**补采集，不是绕过压缩**。
  · 采集端（水龙头）：开->连续读->按行带毫秒时间戳落盘->关，一行不少
  · 展示端（滤网）：processed 摘要 / 段摘要 / 目录 / 事件照旧，一条不废
硬约束：
  · 只能显式调用（不做默认路径）
  · 输出默认落文件，返回只给行数/行速/首末行（不灌上下文）
  · 每次调用记一条 tap-log（谁发起、多久、多少行）
  · 与监听/命令共存：进来先 request_pause，走完 release_pause
"""
import io
from .swallow import swallow
import json
import os
import time


class LineSplitter:
    """按 \\n 切行并打毫秒时间戳（可单测，不碰串口）。"""

    def __init__(self):
        self.buf = b""
        self.lines = []          # [(ts_ms, bytes), ...]

    def feed(self, chunk, ts_ms=None):
        stamp = int(ts_ms if ts_ms is not None else time.time() * 1000)
        self.buf += bytes(chunk or b"")
        out = []
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            line = raw.rstrip(b"\r")
            if not line:
                continue
            self.lines.append((stamp, line))
            out.append((stamp, line))
        return out

    def flush(self, ts_ms=None):
        if not self.buf:
            return []
        stamp = int(ts_ms if ts_ms is not None else time.time() * 1000)
        line = self.buf.rstrip(b"\r")
        self.buf = b""
        if not line:
            return []
        self.lines.append((stamp, line))
        return [(stamp, line)]


def _summary(lines, started, ended, path, bytes_total):
    span = max(0.001, ended - started)
    rate = len(lines) / span
    def show(item):
        return "%d %s" % (item[0], item[1].decode("utf-8", "replace"))
    return {
        "lines": len(lines),
        "lines_per_sec": round(rate, 1),
        "span_s": round(span, 3),
        "bytes": int(bytes_total),
        "file": path,
        "first": [show(item) for item in lines[:5]],
        "last": [show(item) for item in lines[-3:]],
    }


def run(paths, cfg, device, seconds=10, out_path="", by="ai"):
    """开->连续读->落盘->关。返回摘要（行数/行速/首末行/文件）。"""
    from . import capture, io as serial_io, listener

    runtime_root = str((paths or {}).get("runtime_root") or "")
    seconds = max(0.5, float(seconds or 10))
    root = runtime_root or "."
    folder = os.path.join(root, "tap")
    os.makedirs(folder, exist_ok=True)
    if out_path:
        target = out_path if os.path.isabs(out_path) else os.path.join(root, out_path)
    else:
        target = os.path.join(folder, "%d-%s.txt" % (int(time.time()), device))

    paused = False
    try:
        paused = listener.request_pause(root) if runtime_root else False
    except Exception:
        paused = False

    splitter = LineSplitter()
    total_bytes = 0
    started = time.time()
    error = ""
    ser = None
    try:
        ser = serial_io.open_port(cfg, device)
        ser.timeout = 0.05
        deadline = started + seconds
        with io.open(target, "w", encoding="utf-8", newline="\n") as handle:
            while time.time() < deadline:
                chunk = b""
                try:
                    waiting = getattr(ser, "in_waiting", 0) or 0
                    chunk = ser.read(waiting if waiting > 0 else 1)
                except Exception as exc:
                    error = str(exc)[:120]
                    break
                if not chunk:
                    continue
                total_bytes += len(chunk)
                for stamp, line in splitter.feed(chunk):
                    handle.write("%d %s\n" % (stamp, line.decode("utf-8", "replace")))
            for stamp, line in splitter.flush():
                handle.write("%d %s\n" % (stamp, line.decode("utf-8", "replace")))
    except Exception as exc:
        error = str(exc)[:200]
    finally:
        if ser is not None:
            try:
                ser.close()
            except Exception as exc:  swallow("tap.py:118", exc)
        if paused:
            try:
                listener.release_pause(root)
            except Exception as exc:  swallow("tap.py:123", exc)

    ended = time.time()
    # 同一套去重：原始字节也进 capture（已经有就不重复记）
    try:
        raw = b"\n".join(line for _stamp, line in splitter.lines) + b"\n"
        if raw.strip():
            capture.record(paths, device, raw)
    except Exception as exc:  swallow("tap.py:132", exc)

    result = _summary(splitter.lines, started, ended, target, total_bytes)
    if error:
        result["error"] = error
    # 每次 tap 记一条账（月底能看出有没有滥用）
    try:
        log_path = os.path.join(root, "state", "tap-log.jsonl")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with io.open(log_path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"at": round(started, 3), "device": device,
                                     "seconds": seconds, "lines": result["lines"],
                                     "bytes": result["bytes"], "by": by,
                                     "file": target}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return result
