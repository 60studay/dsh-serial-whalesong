# -*- coding: utf-8 -*-
"""H1 自检：合成滚动文件，验证跨边界查询合并、二分起点、滚动文件裁剪。"""

import io
import json
import os
import shutil
import tempfile
import time

from serial_bridge import series


def write_rows(path, rows):
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    root = tempfile.mkdtemp(prefix="series-roll-")
    try:
        state = os.path.join(root, "state")
        os.makedirs(state)
        paths = {"runtime_root": root}
        current = os.path.join(state, "series.jsonl")
        rolled = os.path.join(state, "series-20261206-105205.jsonl")
        older = os.path.join(state, "series-20261206-100000.jsonl")
        base = int(time.time() * 1000)
        # 滚动文件：更早的窗口
        write_rows(rolled, [
            {"ts_ms": base - 120000, "channel": "CH1", "tag": "E", "field": "raw", "value": 11, "scene": "车底盘"},
            {"ts_ms": base - 60000, "channel": "CH1", "tag": "E", "field": "raw", "value": 12, "scene": "车底盘"},
        ])
        # 当前文件：滚动之后
        write_rows(current, [
            {"ts_ms": base, "channel": "CH1", "tag": "E", "field": "raw", "value": 13, "scene": "车底盘"},
        ])
        # 跨边界窗口（从滚动文件里取一条 + 当前一条）
        got = series.series(paths, tag="E", field="raw", scene="车底盘",
                            from_ms=base - 90000, to_ms=base + 1000)
        values = [value for _ts, value in got.get("CH1", [])]
        assert values == [12, 13], values
        print("PASS 跨边界合并:", values)

        # 只看滚动文件里的旧窗口
        got = series.series(paths, tag="E", field="raw", scene="车底盘",
                            from_ms=base - 130000, to_ms=base - 100000)
        values = [value for _ts, value in got.get("CH1", [])]
        assert values == [11], values
        print("PASS 旧窗口:", values)

        # 裁剪：塞 10 个滚动文件，只留 KEEP_ROLLS 个
        for index in range(10):
            write_rows(os.path.join(state, "series-2026120%d-000000.jsonl" % index),
                       [{"ts_ms": base - 999999 - index, "channel": "CH1", "tag": "E",
                         "field": "raw", "value": index, "scene": "车底盘"}])
        series.series(paths, tag="E", field="raw", from_ms=base - 200000, to_ms=base)
        left = [n for n in os.listdir(state) if n.startswith("series-")]
        assert len(left) <= series.KEEP_ROLLS, left
        print("PASS 滚动文件只留", series.KEEP_ROLLS, "个，实际", len(left))
        print("PASS H1 series 合并滚动文件")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
