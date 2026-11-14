# -*- coding: utf-8 -*-
"""自检：工具定义的"体量"必须小（12:00 测试方给的统计口径）。

## 口径（照他说，别自己估）

每个工具取这四段的 `JSON.stringify().length`：
```
{ name, description, parameters, output: { schema } }
```
- 不算 `render` / `execute` 源码，不算缩进；中文按 1 字符
- 门限：**合计 ≤ 10,000**，**单个 ≤ 2,000**

## 为什么要有它

定义太大有两个实际代价：① AI 每次调用都要读一遍，浪费上下文；
② 参数描述越长越容易和真实行为漂移。这条自检让"加参数导致变大"立刻变红。

## 怎么量

用 node 跑一小段脚本（`tools/_measure.js` 里的纯函数），把每个工具的 chars 打到 stdout，
本文件只做断言与报告。
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOTAL_LIMIT = 10000
ONE_LIMIT = 2000

PASS = 0
FAIL = 0

SCRIPT = r"""
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const modules = ['serial.js', 'loopback.js', 'notes.js', 'probe.js',
                 'control.js', 'daemon.js', 'web.js', 'scene.js'];

const registered = [];
const ctx = {
  register(tool) { registered.push(tool); return () => {}; },
  runCli: async () => ({}),
  sceneParam: { type: 'string' },
  logRoot: '.',
};

const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\//, ''));
for (const name of modules) {
  const mod = await import(pathToFileURL(path.join(here, 'tools', name)).href);
  if (typeof mod.register === 'function') mod.register(ctx);
}
const out = registered.map((tool) => ({
  name: tool.name,
  chars: JSON.stringify({
    name: tool.name,
    description: tool.description,
    parameters: tool.parameters,
    output: tool.output ? { schema: tool.output.schema } : undefined,
  }).length,
}));
process.stdout.write(JSON.stringify(out));
"""


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s%s" % (name, ("  ← " + str(detail)) if detail else ""))


def measure():
    script = os.path.join(HERE, "_measure_tools.tmp.mjs")
    with open(script, "w", encoding="utf-8") as handle:
        handle.write(SCRIPT)
    try:
        out = subprocess.run(["node", script], cwd=HERE,
                             capture_output=True, text=True, encoding="utf-8")
        if out.returncode != 0:
            raise SystemExit("node 失败：%s" % (out.stderr or "")[:400])
        return json.loads(out.stdout)
    finally:
        try:
            os.remove(script)
        except OSError:
            pass


def main():
    print("=" * 70)
    print("自检：工具定义体量（合计 ≤ %d 字符，单个 ≤ %d）" % (TOTAL_LIMIT, ONE_LIMIT))
    print("=" * 70)

    rows = measure()
    rows.sort(key=lambda item: -item["chars"])
    total = sum(item["chars"] for item in rows)

    for item in rows:
        flag = "超" if item["chars"] > ONE_LIMIT else "  "
        print("  %s %-22s %5d" % (flag, item["name"], item["chars"]))
    print("  " + "-" * 40)
    print("  合计 %d（上限 %d）" % (total, TOTAL_LIMIT))

    check("工具数量 > 0（测量脚本能跑通）", len(rows) > 0, len(rows))
    check("合计 ≤ %d" % TOTAL_LIMIT, total <= TOTAL_LIMIT, total)
    check("单个都 ≤ %d" % ONE_LIMIT,
          all(item["chars"] <= ONE_LIMIT for item in rows),
          [item["name"] for item in rows if item["chars"] > ONE_LIMIT])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
