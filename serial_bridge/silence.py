# -*- coding: utf-8 -*-
"""新需求【3】（对面 02:50）：没有数据的时候怎么记。

铁律：**不往 capture 原始文件里塞空记录**（会污染字节流、解析器还要处理假数据）。
改成由"10 秒目录"记一条 bytes=0 的区间：
    {t0, t1, bytes:0, lines:0, reason:"silence" | "listen_gap"}
  · silence     我们在听，但设备没说话
  · listen_gap  我们让口了（有人在发命令），不是设备的问题

查询时明确回答两种空，复盘不许混。
"""
import io
import json
import os
import time

BUCKET_S = 10.0
FILE = "silence.jsonl"


def _path(runtime_root):
    return os.path.join(str(runtime_root), "state", FILE)


def append(runtime_root, t0, t1, reason, channel=""):
    """记一条空档（只写目录，不碰 capture）。返回写下的行。"""
    row = {"t0": round(float(t0), 3), "t1": round(float(t1), 3),
           "bytes": 0, "lines": 0, "reason": str(reason), "channel": str(channel or "")}
    path = _path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return row


def rows(runtime_root, from_ts=0.0, to_ts=0.0):
    path = _path(runtime_root)
    if not os.path.isfile(path):
        return []
    out = []
    try:
        for line in io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            row = json.loads(line)
            if from_ts and float(row.get("t1") or 0) < float(from_ts):
                continue
            if to_ts and float(row.get("t0") or 0) > float(to_ts):
                continue
            out.append(row)
    except Exception:
        return []
    return out


def summarize(runtime_root, from_ts=0.0, to_ts=0.0):
    """把空档按 reason 归并成"人能读的一句话"。"""
    got = rows(runtime_root, from_ts, to_ts)
    silence = [row for row in got if row.get("reason") == "silence"]
    gaps = [row for row in got if row.get("reason") == "listen_gap"]
    parts = []
    if silence:
        parts.append("我们在听、设备没说话 %d 段（共 %.0f 秒）"
                     % (len(silence), sum(float(r["t1"]) - float(r["t0"]) for r in silence)))
    if gaps:
        parts.append("我们让口了、这段没在听 %d 段（共 %.0f 秒）"
                     % (len(gaps), sum(float(r["t1"]) - float(r["t0"]) for r in gaps)))
    if not parts:
        return "这段时间没有空档记录（要么一直在收数据，要么监听没开）"
    return "；".join(parts)


def describe(runtime_root, from_ts=0.0, to_ts=0.0, channel=""):
    """查询某段：明确回答"无数据"的原因，而不是"文件不存在/空"。"""
    got = rows(runtime_root, from_ts, to_ts)
    if channel:
        got = [row for row in got if row.get("channel") in ("", channel)]
    if not got:
        return {"ok": True, "empty": True,
                "message": "这段时间没有空档记录 —— 说明一直在收数据（或没开监听）",
                "rows": []}
    return {"ok": True, "empty": True, "message": summarize(runtime_root, from_ts, to_ts),
            "rows": got, "silence": len([r for r in got if r["reason"] == "silence"]),
            "listen_gap": len([r for r in got if r["reason"] == "listen_gap"])}
