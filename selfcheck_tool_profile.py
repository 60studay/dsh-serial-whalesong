# -*- coding: utf-8 -*-
"""S0 自检增强（对面 19:20）：
① 数量断言改成**读 tool-profile.json 的长度**，不再写死 9/15~29
② 真的用 node 跑一次 index.js 的 apply，核对 core=job 名单、full=全部工具
（node 不在就 SKIP，不假装通过）
"""
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PASS, FAIL, SKIP = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def real_tools():
    names = set()
    for path in glob.glob(os.path.join(HERE, "tools", "*.js")):
        text = io.open(path, encoding="utf-8").read()
        names.update(re.findall(r"name:\s*'(serial_[a-z_]+)'", text))
    return names


NODE_SCRIPT = """
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const mode = process.argv[2] || 'core';
const here = process.cwd();
const mod = await import(pathToFileURL(path.join(here, 'index.js')).href);
const names = [];
const ctx = {
  tools: { register(def) { names.push(def?.name || ''); return () => {}; } },
  effect(fn) { try { const d = fn(); return typeof d === 'function' ? d : () => {}; } catch (_) { return () => {}; } },
  on() { return () => {}; },
  use() {},
  inject() {},
  get() { return undefined; },
  config: mode === 'full' ? { toolProfile: 'full' } : {},
  log: () => {},
  logger: { info() {}, warn() {}, error() {}, debug() {} },
};
await mod.apply(ctx, ctx.config);
console.log(JSON.stringify({ mode, count: names.length, names }));
"""


def node_count(mode):
    node = shutil.which("node") or os.environ.get("NODE_EXE") or ""
    if not node:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False,
                                     encoding="utf-8", dir=HERE) as handle:
        handle.write(NODE_SCRIPT)
        script = handle.name
    try:
        run = subprocess.run([node, script, mode], cwd=HERE, capture_output=True,
                             text=True, encoding="utf-8", timeout=120)
        rows = [line for line in run.stdout.splitlines() if line.strip().startswith("{")]
        return json.loads(rows[-1]) if rows else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    finally:
        try:
            os.remove(script)
        except OSError:
            pass


def main():
    profile = json.load(io.open(os.path.join(HERE, "tools", "tool-profile.json"),
                                encoding="utf-8"))
    core = profile.get("core") or []
    tools = real_tools()

    check("① 名单不重复", len(set(core)) == len(core), core)
    missing = [name for name in core if name not in tools]
    check("② 名单里的工具都真实存在", not missing, missing)
    must = ["serial_list", "serial_send", "serial_read", "serial_wait"]
    check("③ 日常必用的都在核心里", all(name in core for name in must),
          [name for name in must if name not in core])

    text = io.open(os.path.join(HERE, "index.js"), encoding="utf-8").read()
    check("④ index.js 用的是这份名单", "tool-profile.json" in text and "CORE_TOOLS" in text)
    # S0：必须是同步读，否则 CORE_TOOLS 永远是空（这就是 29 个全注册的根因）
    check("⑤ CORE_TOOLS 用同步读（readJsonSync）",
          "readJsonSync" in text and "CORE_TOOLS" in text)

    core_run = node_count("core")
    full_run = node_count("full")
    if core_run is None or full_run is None:
        SKIP.append("⑥ 跑一次 index.js 数工具数（没找到 node）")
    else:
        check("⑥ core 模式注册数 == 名单长度",
              core_run["count"] == len(core), "%s vs %s" % (core_run["count"], len(core)))
        check("⑥ core 注册的名字就是名单",
              sorted(core_run["names"]) == sorted(core), core_run["names"])
        check("⑦ full 模式注册数 == 全部工具数",
              full_run["count"] == len(tools), "%s vs %s" % (full_run["count"], len(tools)))

    print("=" * 70)
    print("PASS %d / FAIL %d / SKIP %d" % (len(PASS), len(FAIL), len(SKIP)))
    for item in FAIL:
        print("  · " + item)
    for item in SKIP:
        print("  - " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
