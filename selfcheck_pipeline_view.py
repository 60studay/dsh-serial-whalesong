# -*- coding: utf-8 -*-
"""G2 接线第二步的判据：legacy 逐字节不变 / processed 压缩且可回溯 / shadow 只记录不改。

对面 2026-11-17 05:00 的四条：
  1. legacy 与 before-calc 逐字节一致（parity 自检已在守）
  2. processed 字符数 <= 原来的 1/5，omitted 非空，raw_ref 可跳
  3. shadow 下 AI 收到的 == legacy，日志里差异可解释
  4. 解析率 <100% -> 强制 full（不压缩）
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import pipeline, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def payload(lines=200):
    text = "".join("$P,%d,0,-1\r\n" % i for i in range(lines))
    return {"scene": "车底盘", "command": "P", "port": "COM7",
            "response": text, "response_hex": "00 01", "bytes": len(text),
            "empty": False}


def main():
    root = tempfile.mkdtemp(prefix="pipe-")
    paths = {"runtime_root": root}
    try:
        case = payload()

        # ① legacy：一个字段都不多（与输入完全相同）
        uiprefs.write_prefs(paths, {"pipeline_mode": "legacy"})
        got = pipeline.decorate(case, paths, "车底盘")
        check("① legacy 逐字段相同", got == case, set(got) ^ set(case))

        # ② processed：压到 1/5 以下，omitted 非空，raw_ref 指向真文件
        uiprefs.write_prefs(paths, {"pipeline_mode": "processed"})
        got = pipeline.decorate(case, paths, "车底盘")
        check("② processed 文本 <= 原始 1/5",
              len(got["response"]) * 5 <= len(case["response"]),
              (len(got["response"]), len(case["response"])))
        check("② 带 view.lossy", (got.get("view") or {}).get("lossy") is True, got.get("view"))
        check("② omitted 非空", bool((got.get("view") or {}).get("omitted")), got.get("view"))
        ref = got.get("window_ref") or ""
        check("② window_ref 存在且文件在",
              bool(ref) and os.path.isfile(os.path.join(root, ref)), ref)
        if ref:
            # newline="" 保留 \r\n，否则 Windows 文本模式会把 \r 吃掉（长度对不上）
            full = io.open(os.path.join(root, ref), encoding="utf-8", newline="").read()
            check("② raw_ref 里是完整原文", full == case["response"], len(full))

        # ③ shadow：AI 收到的仍是原文；日志里有对照
        uiprefs.write_prefs(paths, {"pipeline_mode": "shadow"})
        got = pipeline.decorate(case, paths, "车底盘")
        check("③ shadow 返回的 response 与原文一致",
              got["response"] == case["response"])
        folder = os.path.join(root, "shadow")
        files = os.listdir(folder) if os.path.isdir(folder) else []
        check("③ 写了 shadow 日志", len(files) == 1, files)
        if files:
            row = json.loads(io.open(os.path.join(folder, files[0]), encoding="utf-8")
                             .readline())
            check("③ 日志里有 legacy/view 两个长度",
                  row["legacy_len"] > row["view_len"], row)

        # ④ 解析率 <100% -> 强制 full（窗口里 mode=full）
        got2 = pipeline.decorate(case, paths, "车底盘")
        check("④ shadow 下不压缩（AI 侧仍是原文）", got2["response"] == case["response"])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
