# -*- coding: utf-8 -*-
"""N13：按"匹配行之间的短静默"判断一条补采命令收完（不写死通道数）。

规则（对面 14:35 定稿）：
  1 只统计能匹配 match_regex 的行；其它行（$P/$M 等遥测）不算、也不影响判断
  2 收到过匹配行后，连续 line_quiet_ms（默认 120ms）没有新的匹配行 -> 收完，立刻返回
  3 硬上限 match_timeout_ms（默认 800ms），到点按已收到的返回
  4 没有匹配行 -> 按硬上限返回（polls 里记"无匹配行"）
"""
import re
import time


def read(ser, cfg, first_byte_ms=1500, quiet_ms=200, budget_ms=None):
    """读一条命令的回包：匹配行断流即返回。返回 bytes。"""
    pattern = cfg.get("match_regex") or ""
    try:
        regex = re.compile(pattern) if pattern else None
    except re.error:
        regex = None
    line_quiet = float(cfg.get("line_quiet_ms") or 120) / 1000.0
    hard_cap = float(cfg.get("match_timeout_ms") or 800) / 1000.0
    started = time.time()
    first_deadline = started + float(first_byte_ms or 1500) / 1000.0
    hard_deadline = started + hard_cap
    max_lines = int(cfg.get("max_lines") or 0)
    out = bytearray()
    pending = b""
    last_match = 0.0
    matched = 0
    while True:
        now = time.time()
        if now >= hard_deadline:
            break
        waiting = ser.in_waiting if hasattr(ser, "in_waiting") else 0
        chunk = ser.read(waiting or 1)
        if chunk:
            out += chunk
            pending += chunk
            while b"\n" in pending:
                line, _sep, pending = pending.partition(b"\n")
                text = line.decode("utf-8", "replace").strip()
                if regex is not None and regex.search(text):
                    matched += 1
                    last_match = time.time()
                    if max_lines and matched >= max_lines:
                        return bytes(out)
            continue
        now = time.time()
        if matched and (now - last_match) >= line_quiet:
            break
        if not matched and now >= first_deadline:
            break
        time.sleep(0.005)
    return bytes(out)
