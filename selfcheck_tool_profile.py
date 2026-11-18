# -*- coding: utf-8 -*-
"""F2 判据：核心工具集恰好 9 个，且每个名字都真实存在于 tools/*.js。

为什么不跑 JS：注册发生在宿主里，测试环境起不来。
这里核对"名单 ⊆ 真实工具名" + "数量 = 9" + "必需的那几个都在"，
再读 index.js 确认它真的用了这份名单（防止改了 JSON 但代码没接）。
"""
import glob
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def real_tools():
    names = set()
    for path in glob.glob(os.path.join(HERE, "tools", "*.js")):
        text = io.open(path, encoding="utf-8").read()
        names.update(re.findall(r"name:\s*'(serial_[a-z_]+)'", text))
    return names


def main():
    profile = json.load(io.open(os.path.join(HERE, "tools", "tool-profile.json"),
                                encoding="utf-8"))
    core = profile.get("core") or []
    tools = real_tools()

    check("① 核心恰好 9 个", len(core) == 9, len(core))
    check("① 名单不重复", len(set(core)) == len(core), core)
    missing = [name for name in core if name not in tools]
    check("② 名单里的工具都真实存在", not missing, missing)

    # ③ 日常必用的几个必须在核心里
    must = ["serial_list", "serial_send", "serial_read", "serial_wait", "serial_notes"]
    check("③ 必需工具都在核心", all(name in core for name in must),
          [name for name in must if name not in core])

    # ④ index.js 真的接了这个名单（而不是写死另一份）
    index_text = io.open(os.path.join(HERE, "index.js"), encoding="utf-8").read()
    check("④ index.js 读 tool-profile.json", "tool-profile.json" in index_text)
    check("④ index.js 有 full 开关", "toolProfile" in index_text and "full" in index_text)

    # ⑤ 核心之外的仍可被 full 打开（它们确实在 tools/*.js 里注册）
    others = sorted(tools - set(core))
    check("⑤ 非核心工具存在（可 full 打开）", len(others) >= 9, len(others))

    print("=" * 70)
    print("核心 %d 个：%s" % (len(core), " ".join(core)))
    print("其余 %d 个：%s" % (len(others), " ".join(others)))
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
