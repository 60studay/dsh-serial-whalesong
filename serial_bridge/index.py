# -*- coding: utf-8 -*-
"""C：SQLite 索引（chunks / fields / actions）+ head_sha16 校验回取。

原则：
  · 真相在 capture 原始文件里；索引只是"哪里有数据、从哪切"
  · 取数一律按 chunks.file/offset/size 读，读完校验 head_sha16，不一致就报错拒绝返回
  · fields 默认不写（只有开了"按值查"才写）
  · index.db 删掉能从原始文件重建
"""
import hashlib
import io
import os
import sqlite3
import time

DB_NAME = "index.db"
BLOCK = 4096
SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel TEXT, day TEXT, file TEXT,
  offset INTEGER, size INTEGER,
  ts_from INTEGER, ts_to INTEGER,
  lines INTEGER, bytes INTEGER, head_sha16 TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_ts ON chunks(ts_from, ts_to);
CREATE INDEX IF NOT EXISTS idx_chunks_channel ON chunks(channel, day);
CREATE TABLE IF NOT EXISTS fields(
  ts_ms INTEGER, chunk_id INTEGER, tag TEXT, idx INTEGER, value TEXT
);
CREATE INDEX IF NOT EXISTS idx_fields_tag ON fields(tag, value);
CREATE TABLE IF NOT EXISTS actions(
  ts_ms INTEGER, kind TEXT, summary TEXT, ref_chunk INTEGER
);
CREATE INDEX IF NOT EXISTS idx_actions_kind ON actions(kind, ts_ms);
"""


def db_path(paths):
    return os.path.join(str(paths.get("runtime_root") or "."), DB_NAME)


def connect(paths):
    path = db_path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def sha16(data):
    return hashlib.sha256(data).hexdigest()[:16]


def channels(paths):
    """capture/ 下有哪些通道目录（真机布局是 capture/<通道>/<日期>.raw）。"""
    root = str(paths.get("runtime_root") or ".")
    base = os.path.join(root, "capture")
    out = []
    if os.path.isdir(base):
        for name in sorted(os.listdir(base)):
            if os.path.isdir(os.path.join(base, name)):
                out.append(name)
    return out


def _signal_files(paths, channel):
    """返回 [(raw_path, idx_path)]，支持 capture/<通道>/<日期>.raw 两级布局。"""
    root = str(paths.get("runtime_root") or ".")
    out = []
    base = os.path.join(root, "capture")
    if not os.path.isdir(base):
        return out
    for entry in sorted(os.listdir(base)):
        full = os.path.join(base, entry)
        if os.path.isdir(full):
            name = entry
            if channel and channel != name:
                continue
            for item in sorted(os.listdir(full)):
                if not item.endswith(".raw"):
                    continue
                raw = os.path.join(full, item)
                idx = raw[:-4] + ".idx"
                out.append((raw, idx if os.path.isfile(idx) else ""))
        elif entry.endswith(".raw"):          # 兼容旧的平铺布局
            if channel and channel not in entry:
                continue
            idx = full[:-4] + ".idx"
            out.append((full, idx if os.path.isfile(idx) else ""))
    return out


def _load_idx(idx_path):
    """一次性把 .idx 读进内存：[(offset, size, ts)]（按 offset 升序）。"""
    rows = []
    if not idx_path or not os.path.isfile(idx_path):
        return rows
    try:
        with io.open(idx_path, encoding="utf-8") as handle:
            for line in handle:
                parts = line.strip().split(",")
                if len(parts) < 3:
                    continue
                try:
                    rows.append((int(parts[0]), int(parts[1] or 0), int(parts[2])))
                except ValueError:
                    continue
    except OSError:
        return []
    rows.sort()
    return rows


def _span_at(rows, offset, size=1):
    """二分：块 [offset, offset+size) 覆盖的 idx 记录 -> (首条 ts, 末条 ts)。

    对面 01:55 ②：以前 ts_to 直接等于 ts_from，一个块只记了一个点，
    按时间查会整块查不到；现在取覆盖范围内的首末两条记录。
    """
    if not rows:
        return 0, 0
    end_off = offset + max(1, size)
    lo, hi = 0, len(rows) - 1
    first = None
    while lo <= hi:
        mid = (lo + hi) // 2
        rec_start, rec_size, stamp = rows[mid]
        if rec_start + max(1, rec_size) <= offset:
            lo = mid + 1
        elif rec_start >= end_off:
            hi = mid - 1
        else:
            first = mid
            hi = mid - 1
    if first is None:
        return 0, 0
    last = first
    while last + 1 < len(rows) and rows[last + 1][0] < end_off:
        last += 1
    return rows[first][2], rows[last][2]


def build(paths, channel="", with_fields=False, block=BLOCK):
    """扫描原始文件建索引。返回 {chunks, files, seconds, db}。"""
    started = time.time()
    conn = connect(paths)
    if channel:
        conn.execute("DELETE FROM chunks WHERE channel = ?", (channel,))
    else:                       # 不带 channel：整表重建（否则旧行会和新行混在一起）
        conn.execute("DELETE FROM chunks")
    total = 0
    files = 0
    for raw_path, idx_path in _signal_files(paths, channel):
        files += 1
        size = os.path.getsize(raw_path)
        idx_rows = _load_idx(idx_path)
        offset = 0
        day = os.path.basename(raw_path).replace(".raw", "")
        chan = os.path.basename(os.path.dirname(raw_path)) or (channel or "")
        with io.open(raw_path, "rb") as handle:
            while offset < size:
                handle.seek(offset)
                data = handle.read(block)
                if not data:
                    break
                ts_from, ts_to = _span_at(idx_rows, offset, len(data))
                conn.execute(
                    "INSERT INTO chunks(channel, day, file, offset, size, ts_from, ts_to,"
                    " lines, bytes, head_sha16) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (chan, day, raw_path, offset, len(data), ts_from, ts_to,
                     data.count(b"\n"), len(data), sha16(data[:16])))
                total += 1
                offset += len(data)
    conn.commit()
    conn.close()
    return {"chunks": total, "files": files, "seconds": round(time.time() - started, 2),
            "db": db_path(paths)}


def fetch(paths, chunk_id):
    """按 chunks.offset/size 取回一段，校验 head_sha16；不一致就抛错。"""
    conn = connect(paths)
    row = conn.execute("SELECT file, offset, size, head_sha16 FROM chunks WHERE id = ?",
                       (int(chunk_id),)).fetchone()
    conn.close()
    if not row:
        raise ValueError("没有这个 chunk：%s" % chunk_id)
    file_path, offset, size, want = row
    with io.open(file_path, "rb") as handle:
        handle.seek(int(offset))
        data = handle.read(int(size))
    got = sha16(data[:16])
    if got != want:
        raise ValueError("索引与原始不一致（chunk %s：期望 %s，实得 %s），拒绝返回"
                         % (chunk_id, want, got))
    return data


def query(paths, kind="chunks", channel="", from_ms=0, to_ms=0, tag="", limit=50):
    conn = connect(paths)
    try:
        if kind == "actions":
            rows = conn.execute(
                "SELECT ts_ms, kind, summary FROM actions WHERE kind LIKE ? "
                "ORDER BY ts_ms DESC LIMIT ?", ("%" + (tag or "") + "%", int(limit))).fetchall()
            return [{"ts_ms": r[0], "kind": r[1], "summary": r[2]} for r in rows]
        if kind == "fields":
            rows = conn.execute(
                "SELECT ts_ms, chunk_id, tag, value FROM fields WHERE tag = ? LIMIT ?",
                (tag, int(limit))).fetchall()
            return [{"ts_ms": r[0], "chunk_id": r[1], "tag": r[2], "value": r[3]} for r in rows]
        sql = "SELECT id, channel, file, offset, size, lines, ts_from, ts_to, head_sha16 FROM chunks WHERE 1=1"
        args = []
        if channel:
            sql += " AND channel = ?"
            args.append(channel)
        if from_ms:
            sql += " AND (ts_to = 0 OR ts_to >= ?)"
            args.append(int(from_ms))
        if to_ms:
            sql += " AND (ts_from = 0 OR ts_from <= ?)"
            args.append(int(to_ms))
        sql += " ORDER BY id LIMIT ?"
        args.append(int(limit))
        rows = conn.execute(sql, args).fetchall()
        return [{"id": r[0], "channel": r[1], "file": r[2], "offset": r[3],
                 "size": r[4], "lines": r[5], "ts_from": r[6], "ts_to": r[7],
                 "head_sha16": r[8]} for r in rows]
    finally:
        conn.close()


def act(paths, kind, summary, ref_chunk=None, ts_ms=None):
    conn = connect(paths)
    conn.execute("INSERT INTO actions(ts_ms, kind, summary, ref_chunk) VALUES(?,?,?,?)",
                 (int(ts_ms or time.time() * 1000), str(kind), str(summary), ref_chunk))
    conn.commit()
    conn.close()
