# -*- coding: utf-8 -*-
"""N22 自检：series 落盘/取序列/方向；calc 命令用真机数据；没配补采要明说。"""
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile

REPO = r"E:\DSHwork\whalesong\dsh-serial-bridge"
sys.path.insert(0, REPO)

from serial_bridge import series  # noqa: E402

PASS, FAIL, ENV = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="n22-")
    paths = {"runtime_root": root}
    try:
        # ① 一条 E 行摊成 4 条字段行
        rows = series.rows_from_fields(1000, "1", "E", {"ch": "1", "raw": "10",
                                                       "total": "-3381", "spd": "12"})
        check("① 一行摊成 4 条", len(rows) == 4, len(rows))
        check("① 每条带 ts/channel/tag/field/value",
              all({"ts_ms", "channel", "tag", "field", "value"} <= set(row) for row in rows), rows[0])

        # ② 落盘后能按 tag/field 取回，并按 channel 分组
        series.append(paths, rows)
        series.append(paths, series.rows_from_fields(1100, "1", "E",
                                                    {"ch": "1", "total": "-3000"}))
        series.append(paths, series.rows_from_fields(1100, "2", "E",
                                                    {"ch": "2", "total": "-2640"}))
        got = series.series(paths, tag="E", field="total")
        check("② 按通道分组", sorted(got) == ["1", "2"], sorted(got))
        check("② 序列按时间排序", [stamp for stamp, _v in got["1"]] == [1000, 1100], got["1"])

        # ③ 汇总文本：每通道一行，带方向
        text = series.summarize(paths, tag="E", field="total")["text"]
        check("③ 文本含 CH1 增量与方向", "1 +381" in text and "正向" in text, text[:80])
        check("③ 文本 <=800", len(text) <= 800, len(text))

        # ④ 真机数据（11-22 12:50~13:10）算出来要和对面给的黄金值一致
        import datetime
        day = datetime.date(2026, 11, 22)
        lo = int(datetime.datetime.combine(day, datetime.time(12, 50)).timestamp() * 1000)
        hi = int(datetime.datetime.combine(day, datetime.time(13, 10)).timestamp() * 1000)
        out = subprocess.run([sys.executable, "bridge.py", "calc", "--channel", "COM10",
                              "--scene", "车底盘", "--tag", "E", "--field", "total",
                              "--from-ms", str(lo), "--to-ms", str(hi), "--parse-capture"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", cwd=REPO)
        data = json.loads(out.stdout).get("data") or {}
        table = {row["channel"]: int(round(row["delta"])) for row in data.get("channels") or []}
        if not table:
            # B35：默认运行期根改到用户目录后，历史 series 可能不在这台机器上 —— 判 ENV
            print("SKIP: 拿不到历史 series（黄金值用例需要 11-22 12:50~13:10 的真实数据）")
            ENV.append("④ 黄金值（缺历史数据）")
        else:
            check("④ 黄金值 CH1 -3381", table.get("1") == -3381, table)
            check("④ 黄金值 CH2 -2640", table.get("2") == -2640, table)
            check("④ CH3/CH4 为 0", table.get("3") == 0 and table.get("4") == 0, table)

        # ⑤a 没配 extra_polls 的场景必须明说"没配补采"（蓝牙AT 就没配）
        out2 = subprocess.run([sys.executable, "bridge.py", "calc", "--channel", "COM7",
                               "--scene", "蓝牙AT", "--tag", "E", "--field", "total"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=REPO)
        data2 = json.loads(out2.stdout).get("data") or {}
        _text2 = str(data2.get("text") or "")
        check("⑤a 没配补采要明说", "没配补采" in _text2, _text2[:120])

        # ⑤b 配了 extra_polls 的场景不许说"没配补采"（要么给表，要么明说没扫到）
        out3 = subprocess.run([sys.executable, "bridge.py", "calc", "--channel", "COM7",
                               "--scene", "STC8G测试板", "--tag", "E", "--field", "total"],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=REPO)
        data3 = json.loads(out3.stdout).get("data") or {}
        _text3 = str(data3.get("text") or "")
        check("⑤b 配了补采就不许说没配", "没配补采" not in _text3, _text3[:120])
        has_row = bool(re.search(r"\d+\s*[+-]\d+", _text3)) or ("CH" in _text3)
        check("⑤b 有表或明说没扫到",
              has_row or ("扫到 0 行" in _text3) or ("正则" in _text3),
              _text3[:120])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d / ENV %d" % (len(PASS), len(FAIL), len(ENV)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
