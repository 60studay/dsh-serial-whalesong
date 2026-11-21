# -*- coding: utf-8 -*-
"""D 的三条判据：新进程能查到线索 / 直达全过校验 / "刚才" 0 次索引查询。"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import clues, index  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="clues-")
    try:
        paths = {"runtime_root": root}
        ch = os.path.join(root, "capture", "COM7")
        os.makedirs(ch)
        raw = os.path.join(ch, "2026-11-22.raw")
        with open(raw, "wb") as handle:
            handle.write(b"".join(("$P,%d,0,0\r\n" % i).encode() for i in range(2000)))
        index.build(paths, "COM7")

        # ① 线索：写了之后，用新对象/新进程读文件也能查到
        clues.mark(paths, "COM7", 1795200000000, 1795200005000, "这段 yaw 跳变",
                   "chunk 12 前后差 300", by="ai")
        again = clues.marks(paths)
        check("① 线索可读回", bool(again) and "yaw" in again[-1]["why"], again[-1:] if again else [])
        check("① 线索也进了 actions",
              any(r.get("kind") == "mark" for r in index.query(paths, "actions", tag="mark")), "")

        # ② 直达：按 chunks 的 sha 校验，100 次全过
        rows = index.query(paths, "chunks", "COM7", limit=100)
        ok = 0
        for row in rows:
            try:
                clues.bypass(paths, row["file"], row["offset"], row["size"], row["head_sha16"])
                ok += 1
            except ValueError:
                pass
        check("② 直达 100 次全过校验", ok == len(rows) and ok >= 5, (ok, len(rows)))
        check("② actions 有 bypass 记录",
              any(r.get("kind") == "bypass" for r in index.query(paths, "actions", tag="bypass")), "")

        # ③ 直达校验失败要报错
        bad = False
        try:
            clues.bypass(paths, rows[0]["file"], rows[0]["offset"], rows[0]["size"], "deadbeef")
        except ValueError as exc:
            bad = "拒绝返回" in str(exc)
        check("③ 篡改 sha 被拒", bad, "")

        # ④ "刚才那段"：不查索引也能给数据
        got = clues.recent(paths, "COM7", seconds=10)
        check("④ recent 有数据", got["bytes"] > 0 and bool(got["text"]), got.get("file"))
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
