# -*- coding: utf-8 -*-
"""D：线索 mark / 直达 bypass / 零检索 recent。

原则（对面）：
  · mark 要能被"新进程/新会话"查到 -> 同时写 actions(kind=mark) 与 state/marks.jsonl
  · bypass 按 (file, offset, size) 或时间区间直切；必须带 sha 校验；写 actions(kind=bypass)
  · recent 不查索引，直接读最新窗口（"刚才那段"）
"""
import io
import json
import os
import time

from . import index


def _marks_file(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), "state", "marks.jsonl")


def mark(paths, channel, from_ms, to_ms, why, evidence="", by="ai"):
    """标一条线索：写 actions(kind=mark) + 小文件（新进程也能查到）。"""
    record = {"ts_ms": int(time.time() * 1000), "channel": str(channel or ""),
              "from_ms": int(from_ms or 0), "to_ms": int(to_ms or 0),
              "why": str(why or ""), "evidence": str(evidence or "")[:500],
              "by": str(by or "ai")}
    index.act(paths, "mark", "%s %s~%s %s" % (record["channel"], record["from_ms"],
                                              record["to_ms"], record["why"]))
    path = _marks_file(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def marks(paths, limit=50):
    """读回线索（新进程直接读文件，不依赖内存）。"""
    path = _marks_file(paths)
    out = []
    if os.path.isfile(path):
        try:
            with io.open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            pass
    return out[-int(limit or 50):]


def bypass(paths, file_path, offset, size, expect_sha=""):
    """直切一段：读 file[offset:offset+size]，校验 sha16，写 actions(kind=bypass)。

    expect_sha 为空时只算不校验（用于"我知道要哪一段、只求快"）；
    给了 expect_sha（比如从 chunks.head_sha16 拿的）就必须一致。
    """
    with io.open(file_path, "rb") as handle:
        handle.seek(int(offset))
        data = handle.read(int(size))
    got = index.sha16(data[:16])
    if expect_sha and got != expect_sha:
        raise ValueError("直达校验失败（期望 %s，实得 %s），拒绝返回" % (expect_sha, got))
    index.act(paths, "bypass", "%s @%d+%d sha=%s" % (os.path.basename(file_path),
                                                     int(offset), int(size), got))
    return {"bytes": len(data), "sha16": got, "head": data[:80].decode("utf-8", "replace")}


def recent(paths, channel, seconds=10, tail_bytes=8192):
    """"刚才那段"：**不查索引**，直接按文件尾读最新窗口。"""
    root = str(paths.get("runtime_root") or ".")
    base = os.path.join(root, "capture", str(channel or ""))
    newest = ""
    newest_at = 0
    if os.path.isdir(base):
        for name in os.listdir(base):
            if not name.endswith(".raw"):
                continue
            full = os.path.join(base, name)
            at = os.path.getmtime(full)
            if at > newest_at:
                newest, newest_at = full, at
    if not newest:
        return {"bytes": 0, "text": "", "file": ""}
    size = os.path.getsize(newest)
    start = max(0, size - int(tail_bytes))
    with io.open(newest, "rb") as handle:
        handle.seek(start)
        data = handle.read()
    index.act(paths, "bypass", "%s recent %ds (no index query)" % (channel, int(seconds)))
    return {"bytes": len(data), "file": newest,
            "text": data.decode("utf-8", "replace")[-600:]}
