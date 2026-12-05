# -*- coding: utf-8 -*-
"""T3 自检：旁观缓冲只读、环形截断、CLI --since-seq 不碰串口。"""

import io
import json
import os
import shutil
import tempfile

from serial_bridge import tapbuf


def main():
    root = tempfile.mkdtemp(prefix="tapbuf-")
    try:
        assert tapbuf.append(root, "车底盘", "$M,1,2\n$P,3,4\n") == 2
        assert tapbuf.append(root, "车底盘", "E1 raw=1") == 1
        got = tapbuf.read(root, "车底盘", since_seq=0, limit=200)
        assert got["total"] == 3, got
        assert [row["line"] for row in got["lines"]] == ["$M,1,2", "$P,3,4", "E1 raw=1"], got
        tail = tapbuf.read(root, "车底盘", since_seq=1, limit=2)
        assert [row["line"] for row in tail["lines"]] == ["$P,3,4", "E1 raw=1"], tail
        assert tail["next_seq"] == 3
        # 环形截断：写 30 行、cap=10，只剩最后 10 行
        tapbuf.append(root, "车底盘", "\n".join("L%d" % i for i in range(30)), cap=10)
        after = tapbuf.read(root, "车底盘", since_seq=0, limit=200)
        assert after["total"] == 10, after
        assert after["lines"][-1]["line"] == "L29", after
        # 场景不存在：空结果，不报错
        empty = tapbuf.read(root, "没有这个场景")
        assert empty["ok"] and empty["lines"] == [], empty
        # 文件确实是 jsonl、每行带 ts
        path = tapbuf.path(root, "车底盘")
        first = json.loads(io.open(path, encoding="utf-8").readline())
        assert isinstance(first.get("ts"), float) and first.get("line")
        print("PASS T3 tapbuf：append/read/since_seq/环形截断/空场景")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
