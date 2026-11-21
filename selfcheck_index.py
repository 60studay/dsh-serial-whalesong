# -*- coding: utf-8 -*-
"""C 的判据：改一字节报错 / 100 次全过 / 删库重建一致。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import index  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="index-")
    try:
        paths = {"runtime_root": root}
        capture = os.path.join(root, "capture")
        os.makedirs(capture)
        # 真机布局：capture/<通道>/<日期>.raw + 同名 .idx（offset,size,ts）
        channel_dir = os.path.join(capture, "COM7")
        os.makedirs(channel_dir, exist_ok=True)
        target = os.path.join(channel_dir, "2026-11-21.raw")
        payload = b"".join(("$P,%d,0,0\r\n" % i).encode() for i in range(40000))
        with open(target, "wb") as handle:
            handle.write(payload)
        with open(target[:-4] + ".idx", "w", encoding="utf-8", newline="\n") as handle:
            step = 4096
            for offset in range(0, len(payload), step):
                handle.write("%d,%d,%d\n" % (offset, step, 1795200000000 + offset))

        made = index.build(paths, "COM7")
        check("⓪ 两级布局扫到文件", made.get("files", 0) >= 1, made)
        check("① 建索引有块", made["chunks"] > 0, made)
        check("① 建索引耗时 <=3 秒", made["seconds"] <= 3.0, made["seconds"])

        sample = index.query(paths, "chunks", "COM7", limit=1)[0]
        check("⓪ ts_from 非 0（来自 idx）", int(sample.get("ts_from") or 0) > 0, sample)
        ids = [row["id"] for row in index.query(paths, "chunks", "COM7", limit=100)]
        ok = 0
        for cid in ids:
            try:
                index.fetch(paths, cid)
                ok += 1
            except ValueError:
                pass
        check("② 100 次回取全过", ok == len(ids) and ok >= 50, (ok, len(ids)))

        # 先验"删库重建一致"（此时原始文件还没被改）
        before = index.query(paths, "chunks", "COM7", limit=100)
        os.remove(index.db_path(paths))
        index.build(paths, "COM7")
        after = index.query(paths, "chunks", "COM7", limit=100)
        check("④ 重建后块数一致", len(before) == len(after), (len(before), len(after)))
        check("④ 重建后 sha 一致",
              [r["head_sha16"] for r in before] == [r["head_sha16"] for r in after], "")

        # 再改一个字节 -> 必须报错
        with open(target, "r+b") as handle:
            handle.write(b"X")
        refused = False
        try:
            index.fetch(paths, ids[0])
        except ValueError as exc:
            refused = "不一致" in str(exc)
        check("③ 改字节后拒绝返回", refused, "没报错")

        # actions
        index.act(paths, "mark", "22:30 那段可疑")
        rows = index.query(paths, "actions", tag="mark")
        check("⑤ actions 可查", bool(rows) and rows[0]["kind"] == "mark", rows[:1])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
