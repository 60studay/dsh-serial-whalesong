# -*- coding: utf-8 -*-
"""B66-b：发送分段打点（state/send-tx.jsonl）。一行一次发送，方便定位慢条卡在哪。

字段：ts / via / wait_owner_ms / acquire_ms / open_ms / write_ms / read_ms /
      decode_ms / push_ms / total_ms / ok
调用方（web/serial.send、cli_forward.send_with_budget）自己量好传进来即可。
"""
import json
import os
import time

FIELDS = ("via", "wait_owner_ms", "acquire_ms", "open_ms", "write_ms",
          "read_ms", "decode_ms", "push_ms", "total_ms")


def write(paths, via="", total_ms=None, **segments):
    """写一行；失败静默（打点绝不能影响发送）。"""
    try:
        root = str((paths or {}).get("runtime_root") or "")
        if not root:
            return  # 宁缺勿错：没有 runtime_root 就不写，别落到当前目录
        path = os.path.join(root, "state", "send-tx.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"ts": round(time.time(), 3), "via": str(via or "")}
        for key in FIELDS:
            if key in segments and segments[key] is not None:
                row[key] = round(float(segments[key]), 1)
        if total_ms is not None:
            row["total_ms"] = round(float(total_ms), 1)
        if segments.get("attempt") is not None:
            row["attempt"] = int(segments.get("attempt") or 1)
        for key in ("actor", "source", "command"):
            value = segments.get(key)
            if value is not None and value != "":
                row[key] = str(value)[:40]
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def heartbeat(cfg, why="", ms=None, ok=True):
    """记一次"为了发心跳/打开端口"的动作（state/heartbeat-tx.jsonl）。"""
    try:
        root = str((cfg or {}).get("_runtime_root") or "")
        if not root:
            return
        path = os.path.join(root, "state", "heartbeat-tx.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"ts": round(time.time(), 3), "why": str(why or ""), "ok": bool(ok)}
        if ms is not None:
            row["ms"] = round(float(ms), 1)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
