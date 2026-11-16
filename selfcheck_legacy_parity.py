# -*- coding: utf-8 -*-
"""G0 判据：legacy 输出必须逐字节不变（20 组固定输入 + 黄金基线）。

为什么要有它
------------
对面 2026-11-16 的派工表第一条：**任何一步都要能一键退回 legacy**。
退回的前提是"legacy 到底该输出什么"有据可查 —— 否则改着改着就说不清了。

做法
----
1. 造 20 组有代表性的 send 返回（空/超长/乱码/hex/无回包/仅空格/…）
2. 用当前代码跑 `pipeline.decorate`（mode=legacy）
3. 与 `_testlogs/legacy_golden.json` 里的**黄金值**逐字节比
   · 第一次跑（没有黄金文件）就写一份，算建立基线
   · 之后每次跑都必须一致；不一致就是 legacy 被改动了 -> FAIL

边界：它只证明"legacy 没变"，不证明 processed 对不对（那是后面的任务）。
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import pipeline  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "_testlogs", "legacy_golden.json")

CASES = [
    {"scene": "车底盘", "command": "P", "port": "COM7", "port_source": "auto",
     "response": "STATE IDLE\r\n", "response_hex": "53 54 41 54 45", "bytes": 12, "empty": False},
    {"scene": "车底盘", "command": "A", "port": "COM7", "response": "OK RUNNING\r\n",
     "response_hex": "4F 4B", "bytes": 12, "empty": False, "elapsed_ms": 56},
    {"scene": "车底盘", "command": "X", "port": "COM7", "response": "", "response_hex": "",
     "bytes": 0, "empty": True},
    {"scene": "蓝牙AT", "command": "AT", "port": "COM3", "response": "OK\r\n", "bytes": 4,
     "empty": False, "elapsed_ms": 101},
    {"scene": "默认", "command": "V", "port": "COM7", "response": "   ", "bytes": 3,
     "empty": False},
    {"scene": "默认", "command": "P", "port": "COM7", "response": "$P,1,2,3\r\n" * 40,
     "bytes": 360, "empty": False},
    {"scene": "默认", "command": "P", "port": "COM7", "response": "\x00\x01\x02乱码\xff",
     "bytes": 9, "empty": False},
    {"scene": "默认", "command": "L", "port": "COM7", "response": "a" * 2000, "bytes": 2000,
     "empty": False},
    {"scene": "测试歧义", "command": "H", "port": "COM10", "response": "OK 3\r\nECHO\r\n",
     "bytes": 12, "empty": False},
    {"scene": "默认", "command": "S0", "port": "COM7", "response": "ERR ARG\r\n", "bytes": 10,
     "empty": False},
    {"scene": "默认", "command": "C", "port": "COM7", "response": "OK\r\n", "bytes": 4,
     "empty": False, "submitted": True},
    {"scene": "默认", "command": "T0", "port": "COM7", "response": "0\r\n", "bytes": 3,
     "empty": False, "note": "会话第 3 条（端口保持打开）"},
    {"scene": "车底盘", "command": "W 100 100 100 100", "port": "COM7",
     "response": "OK 4 TARGETS\r\n", "bytes": 15, "empty": False, "elapsed_ms": 213},
    {"scene": "车底盘", "command": "P", "port": "COM7",
     "response": "STATE RUNNING\r\nCH1 T=100 A=0 O=78 d=0\r\n", "bytes": 48, "empty": False},
    {"scene": "默认", "command": "", "port": "COM7", "response": "", "bytes": 0, "empty": True},
    {"scene": "默认", "command": "G", "port": "COM7", "response": "OK\n\n\n", "bytes": 6,
     "empty": False},
    {"scene": "默认", "command": "R", "port": "COM7", "response": "OK RESET\r\n", "bytes": 10,
     "empty": False},
    {"scene": "默认", "command": "P", "port": "COM7", "response": "$M,-7,-11,1024\r\n" * 3,
     "bytes": 51, "empty": False},
    {"scene": "默认", "command": "E1", "port": "COM7", "response": "OK 1\r\nOK 2\r\nOK 3\r\n",
     "bytes": 18, "empty": False},
    {"scene": "默认", "command": "N", "port": "COM7", "response": "-12.5\r\n", "bytes": 7,
     "empty": False},
]


def main():
    passed = []
    failed = []

    def check(name, cond, detail=""):
        if cond:
            passed.append(name)
        else:
            failed.append("%s %s" % (name, detail))

    root = tempfile.mkdtemp(prefix="parity-")
    paths = {"runtime_root": root}
    try:
        # ① 默认就是 legacy（不该被别的自检残留污染）
        check("默认模式 = legacy", pipeline.get_mode(paths) == "legacy",
              pipeline.get_mode(paths))

        # ② 三种模式都能写、能读回
        for mode in pipeline.MODES:
            pipeline.set_mode(paths, mode)
            check("模式可写读 %s" % mode, pipeline.get_mode(paths) == mode)
        pipeline.set_mode(paths, "processed", scene="车底盘")
        check("场景级覆盖生效", pipeline.get_mode(paths, "车底盘") == "processed")
        pipeline.set_mode(paths, "legacy")

        # ③ 非法模式要拒绝
        try:
            pipeline.set_mode(paths, "bogus")
            check("非法模式被拒", False, "没有抛")
        except ValueError:
            check("非法模式被拒", True)

        # ④ legacy 下 20 组输出逐字节一致
        actual = []
        for index, case in enumerate(CASES):
            out = pipeline.decorate(case, paths, str(case.get("scene") or ""))
            body = {k: v for k, v in out.items() if k != "pipeline"}
            same = body == case
            check("case%02d 输出不变" % (index + 1), same,
                  "多出/改了字段：%s" % (set(out) ^ set(case)))
            actual.append({"in": case, "out": out})

        # ⑤ 与黄金基线比（第一次建立）
        blob = json.dumps(actual, ensure_ascii=False, sort_keys=True)
        os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
        if not os.path.isfile(GOLDEN):
            io.open(GOLDEN, "w", encoding="utf-8", newline="\n").write(blob)
            print("  （建立黄金基线：%s）" % os.path.relpath(GOLDEN, HERE))
            check("黄金基线已建立", True)
        else:
            golden = io.open(GOLDEN, encoding="utf-8").read()
            check("与黄金基线逐字节一致", golden == blob,
                  "大小 %d vs %d" % (len(golden), len(blob)))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(passed), len(failed)))
    if failed:
        print("\n没通过：")
        for item in failed:
            print("  · " + item)
    print("=" * 70)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
