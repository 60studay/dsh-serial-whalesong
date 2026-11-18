# -*- coding: utf-8 -*-
"""打包审计判据（对面 21:10）：用户的场景/真机测量结果不许进包。

不跑 npm pack（要网络/时间），而是把 files 清单**按 npm 的规则**展开成本地文件列表，
再断言：示例场景在、用户场景不在、硬件基线不在、_dev 不在。
"""
import glob
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def expand(pattern):
    """把一条 files 模式展开成相对路径集合（够用的最小实现）。"""
    if pattern.startswith("!"):
        return set()
    path = os.path.join(HERE, pattern)
    if any(ch in pattern for ch in "*?["):
        return {os.path.relpath(p, HERE).replace("\\", "/")
                for p in glob.glob(path, recursive=True) if os.path.isfile(p)}
    return {pattern} if os.path.isfile(path) else set()


def packaged():
    data = json.load(io.open(os.path.join(HERE, "package.json"), encoding="utf-8-sig"))
    included = set()
    excluded = set()
    for pattern in data.get("files") or []:
        if pattern.startswith("!"):
            excluded |= expand(pattern[1:])
        else:
            included |= expand(pattern)
    return included - excluded


def main():
    files = packaged()
    check("① 示例场景进包", any(f.startswith("protocols/默认/") for f in files), sorted(files)[:5])
    check("① 蓝牙AT 进包", any(f.startswith("protocols/蓝牙AT/") for f in files))
    check("① Modbus从站 进包", any(f.startswith("protocols/Modbus从站/") for f in files))

    user_scenes = [f for f in files if f.startswith("protocols/车底盘/")]
    check("② 用户场景不进包（车底盘）", not user_scenes, user_scenes[:3])

    trash = [f for f in files if "/.trash/" in f or f.startswith("protocols/.trash")]
    check("③ 回收站不进包", not trash, trash[:3])

    baseline = [f for f in files if "hw_baseline" in f]
    check("④ 真机基线不进包", not baseline, baseline)

    dev = [f for f in files if f.startswith("_dev/")]
    check("⑤ _dev 不进包", not dev, dev[:3])

    # ⑥ 打包清单里不能再有"用户场景也可能命中"的宽通配
    data = json.load(io.open(os.path.join(HERE, "package.json"), encoding="utf-8-sig"))
    loose = [p for p in data.get("files") or []
             if p in ("protocols/**", "protocols/*", "protocols/*/config.json",
                      "protocols/*/protocol.md")]
    check("⑥ 没有宽通配 protocols", not loose, loose)

    print("=" * 70)
    print("打包文件数：%d（示例场景 %d 个文件）"
          % (len(files), len([f for f in files if f.startswith("protocols/")])))
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
