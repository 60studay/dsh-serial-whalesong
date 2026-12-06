# -*- coding: utf-8 -*-
"""按 ack_pattern 早停的读窗口（B48）。"""
import re
import time

DEFAULT_ACK = r"^\s*(OK|ERR|VER|\+)"
TAIL_S = 0.12


def read_until_ack(ser, cfg, first_byte_ms, quiet_ms, total_budget_ms, pattern=None, stop_file=None):
    """读到"确认句"就收；返回 (bytes, matched)。"""
    pattern = str(pattern or DEFAULT_ACK)
    first_line = pattern.strip() == "@first"
    try:
        regex = None if first_line else re.compile(pattern)
    except re.error:
        regex = re.compile(DEFAULT_ACK)

    def _hit(text):
        """@first：已经出现完整行（带换行）且该行不是 "$" 开头。"""
        if first_line:
            for line in text.splitlines(True):
                if not line.endswith(("\n", "\r")):
                    continue
                body = line.strip()
                if body and not body.startswith("$"):
                    return True
            return False
        return any(regex.match(line.strip()) for line in text.splitlines() if line.strip())
    deadline = time.time() + max(0.2, (total_budget_ms or 800) / 1000.0)
    out = b""
    matched = False
    while time.time() < deadline:
        if stop_file:
            try:
                import os as _os
                if _os.path.isfile(stop_file):   # H9-C：有人在等口 -> 立刻收手
                    break
            except OSError:
                pass
        try:
            chunk = ser.read(256)
        except Exception:
            break
        if not chunk:
            if out and not matched:
                # 已经收到东西但停在半行，稍等下一批
                time.sleep(0.02)
            elif not out and time.time() > deadline - 0.001:
                break
            continue
        out += chunk
        try:
            text = out.decode("utf-8", "replace")
        except Exception:
            text = ""
        if _hit(text):
            matched = True
            # 补一小段尾巴，把同一批里后续字节收干净
            tail_deadline = time.time() + TAIL_S
            while time.time() < tail_deadline:
                try:
                    more = ser.read(256)
                except Exception:
                    break
                if not more:
                    break
                out += more
            break
    return out, matched
