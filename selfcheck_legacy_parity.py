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
# 黄金基线**进仓库**（对面 2026-11-16 22:45：新 clone 首跑不许重建基线，
# 否则这份对拍只能防"本机改坏"，换台机器就失去意义）。
GOLDEN = os.path.join(HERE, "legacy_golden.json")
TMP_DIR = os.path.join(HERE, "_testlogs")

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
        check("默认模式 = processed（B40：默认给用户处理后视图）",
              pipeline.get_mode(paths) == "processed", pipeline.get_mode(paths))

        # ② 三种模式都能写、能读回
        for mode in pipeline.MODES:
            pipeline.set_mode(paths, mode)
            check("模式可写读 %s" % mode, pipeline.get_mode(paths) == mode)
        pipeline.set_mode(paths, "processed", scene="车底盘")
        check("场景级覆盖生效", pipeline.get_mode(paths, "车底盘") == "processed")
        pipeline.set_mode(paths, "legacy", scene="车底盘")     # 复位：否则会污染后面的用例
        pipeline.set_mode(paths, "legacy")
        check("场景级可复位", pipeline.get_mode(paths, "车底盘") == "legacy",
              pipeline.get_mode(paths, "车底盘"))

        # ③ 非法模式要拒绝
        try:
            pipeline.set_mode(paths, "bogus")
            check("非法模式被拒", False, "没有抛")
        except ValueError:
            check("非法模式被拒", True)

        # ④ legacy 下 20 组输出逐字节一致，且**一个字段都不多**
        actual = []
        for index, case in enumerate(CASES):
            out = pipeline.decorate(case, paths, str(case.get("scene") or ""))
            check("case%02d 输出不变" % (index + 1), out == case,
                  "多出/改了字段：%s" % (set(out) ^ set(case)))
            check("case%02d 没有多余字段" % (index + 1), "pipeline" not in out)
            actual.append({"in": case, "out": out})

        # ④b 非 legacy 才挂 mode 标记（这是"回退干净"的另一半）
        pipeline.set_mode(paths, "processed")
        tagged = pipeline.decorate(CASES[0], paths)
        check("processed 下挂 pipeline 标记", tagged.get("pipeline") == "processed", tagged.get("pipeline"))
        pipeline.set_mode(paths, "legacy")
        check("切回 legacy 后不再挂", "pipeline" not in pipeline.decorate(CASES[0], paths))

        # ⑤ 与黄金基线比（第一次建立）。基线只存**每组输出的短哈希**：
        #    要的是"变了没变"，不是"存一份全文"（对面要求基线几百字节、进仓库）。
        import hashlib

        def digest(obj):
            blob = json.dumps(obj, ensure_ascii=False, sort_keys=True)
            return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

        snapshot = {"version": 1, "digests": [digest(item["out"]) for item in actual]}
        blob = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=1)
        os.makedirs(TMP_DIR, exist_ok=True)
        if not os.path.isfile(GOLDEN):
            io.open(GOLDEN, "w", encoding="utf-8", newline="\n").write(blob + "\n")
            print("  （建立黄金基线：%s，%d 字节）" % (os.path.basename(GOLDEN), len(blob)))
            check("黄金基线已建立", True)
        else:
            golden = json.loads(io.open(GOLDEN, encoding="utf-8").read())
            want = list(golden.get("digests") or [])
            got = snapshot["digests"]
            diffs = [i + 1 for i in range(min(len(want), len(got))) if want[i] != got[i]]
            check("与黄金基线逐组一致", len(want) == len(got) and not diffs,
                  "不一致的用例：%s（文件：%s）" % (diffs or "数量不同", GOLDEN))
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
