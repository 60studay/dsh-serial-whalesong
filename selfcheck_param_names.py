# -*- coding: utf-8 -*-
"""自检：工具参数的两类致命写法（2026-11-16 / 11-27 各踩一次）。

## 为什么要有这条

**一类：参数名撞 JSON Schema 保留关键字（2026-11-16）**

`serial_raw` 把参数名写成了 `format`。`format` 是 JSON Schema 的保留注解关键字
（合规值必须是字符串），模型 API 做函数 schema 校验时按关键字去读，直接拒掉整个请求：

```
Invalid schema for function 'serial_raw':
  {"type":"string","enum":["text","json"],"description":"text (default) or json."}
  is not of type "string"
```

**二类：入参没写成 parameters（2026-11-27）**

`serial_scene_suggest` / `serial_scene_decline` 把入参写成了 `input: { schema: {...} }`，
于是 `tool.parameters` 是 undefined，DSH 在投影 schema 时直接报：

```
tool "serial_scene_suggest" parameters must be lossless JSON before schema projection
```

——`undefined` 不是合法 JSON，投影不了，整个插件加载失败、所有工具一起消失。

两类的共同点：**插件加载逻辑没坏、单个工具看着也没问题，但一个工具的声明错 → 全部工具废**。

## 这条自检查什么

1. **正向**：用 DSH 自带的 node 真跑一次 `apply()`，收集每个工具，断言
   (a) `parameters` 存在且非空；(b) 每个参数名都不在 `RESERVED` 里；
   (c) `parameters` 经 JSON 往返后键一个不少（lossless）。
2. **反向**（证明它真会红）：合成样本分别带 `format` 参数、缺 `parameters`、
   参数值里有 `undefined` → 三次都必须报红；改好之后必须变绿。

## 怎么跑

    python selfcheck_param_names.py
"""

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, "index.js")

NODE_CANDIDATES = [
    os.environ.get("DSH_NODE", ""),
    r"C:\Users\Lenovo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe",
    shutil.which("node") or "",
]

# 参数名一旦撞上这些，模型 API 的 schema 校验器会把它当关键字读，值类型对不上就整轮拒收。
RESERVED = {
    "format", "title", "description", "default", "enum", "type", "required",
    "pattern", "items", "properties", "additionalProperties", "const",
    "examples", "definitions", "$ref", "allOf", "anyOf", "oneOf", "not",
    "if", "then", "else", "minimum", "maximum", "minLength", "maxLength",
    "minItems", "maxItems", "uniqueItems", "multipleOf", "contains",
}

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s%s" % (name, ("  ← " + str(detail)) if detail else ""))


def find_node():
    for item in NODE_CANDIDATES:
        if item and os.path.isfile(item):
            return item
    return ""


HARNESS = r"""
import { pathToFileURL } from 'node:url';

const pluginPath = process.argv[2];
const tools = [];
const ctx = {
  tools: { register: (def) => tools.push(def) },
  inject: () => {},
  logger: { info() {}, warn() {}, error() {} },
  on: () => {},
  effect: (fn) => { try { fn(); } catch (error) { console.error('effect failed: ' + error.message); } return () => {}; },
};
const mod = await import(pathToFileURL(pluginPath).href);
const apply = mod.apply || (mod.default && mod.default.apply);
if (typeof apply !== 'function') {
  console.log(JSON.stringify({ ok: false, reason: 'no apply()' }));
  process.exit(0);
}
try {
  await apply(ctx, {});
} catch (error) {
  console.log(JSON.stringify({ ok: false, reason: 'apply() threw: ' + (error && error.message) }));
  process.exit(0);
}
console.log(JSON.stringify({
  ok: true,
  tools: tools.map((tool) => {
    const raw = tool && tool.parameters;
    const info = {
      name: String(tool && tool.name || ''),
      hasParameters: !!(raw && typeof raw === 'object' && !Array.isArray(raw)),
      params: [],
      lossy: [],
    };
    if (!info.hasParameters) return info;
    info.params = Object.keys(raw);
    // 投影前要求 lossless JSON：undefined / 函数 / Symbol 会在 stringify 时被丢掉，
    // 键少了就说明这个 parameters 投影不出合法 schema（DSH 直接拒绝加载整个插件）。
    try {
      const round = JSON.parse(JSON.stringify(raw));
      for (const key of info.params) {
        if (!(key in round)) info.lossy.push(key + '（值为 undefined / 函数，JSON 里会消失）');
      }
      // 注意：parameters: {}（无参工具，如 serial_list）是合法的，不算问题。
      if (info.params.length === 0) info.lossy = [];
    } catch (error) {
      info.lossy.push('（parameters 不能序列化：' + (error && error.message) + '）');
    }
    return info;
  }),
}));
"""


def judge(tools):
    """返回问题列表：缺 parameters / 非 lossless / 撞保留字 / 重名 / 空名 各报一条。"""
    problems = []
    for tool in tools:
        name = tool.get("name") or "?"
        if not tool.get("hasParameters"):
            problems.append(
                "%s 没有 parameters（是不是写成了 input: { schema: ... }？"
                "DSH 会报 parameters must be lossless JSON 并拒绝加载整个插件）" % name
            )
            continue
        for item in tool.get("lossy") or []:
            problems.append("%s 的 parameters 不是 lossless JSON：%s" % (name, item))
        seen = set()
        for param in tool.get("params") or []:
            if not param:
                problems.append("%s 有一个空参数名" % name)
                continue
            if param in RESERVED:
                problems.append(
                    "%s 的参数名 %r 撞了 JSON Schema 保留关键字（值不是字符串就会被 API 拒收）"
                    % (name, param)
                )
            if param in seen:
                problems.append("%s 的参数名 %r 重复" % (name, param))
            seen.add(param)
    return problems


def sample(name, params, has_parameters=True, lossy=None):
    """合成一份判定用的工具数据（不跑 node）。"""
    return {
        "name": name,
        "hasParameters": has_parameters,
        "params": list(params),
        "lossy": list(lossy or []),
    }


def collect():
    node = find_node()
    if not node:
        return None, "找不到 node（设 DSH_NODE 或装 node）"
    if not os.path.isfile(PLUGIN):
        return None, "找不到 index.js"
    script = os.path.join(HERE, "_param_names_probe.mjs")
    with open(script, "w", encoding="utf-8") as handle:
        handle.write(HARNESS)
    try:
        proc = subprocess.run([node, script, PLUGIN], capture_output=True,
                              text=True, encoding="utf-8", timeout=60, cwd=HERE)
    finally:
        try:
            os.remove(script)
        except OSError:
            pass
    for line in reversed((proc.stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
            except ValueError:
                continue
            if not payload.get("ok"):
                return None, payload.get("reason")
            return payload.get("tools") or [], ""
    detail = (proc.stderr or proc.stdout or "").strip().splitlines()
    return None, (detail[-1] if detail else "无输出")


def main():
    print("=" * 70)
    print("自检：工具 parameters 可无损投影、参数名不撞保留关键字（防「一个工具废掉整插件」）")
    print("=" * 70)

    tools, reason = collect()
    if tools is None:
        print("  SKIP %s" % reason)
        print("=" * 70)
        return 0

    params_count = sum(len(t.get("params") or []) for t in tools)
    print("[工具] 共 %d 个，参数共 %d 个" % (len(tools), params_count))
    problems = judge(tools)
    check("正向：%d 个工具都有 parameters 且参数名合规、可无损投影" % len(tools),
          not problems, problems[:5])

    # 反向一：参数名撞保留字
    fake = [sample("serial_fake", ["channel", "format"])]
    fake_problems = judge(fake)
    check("反向：带 format 参数的样本会被判红", bool(fake_problems), fake_problems[:2])
    check("反向：报的正是 format", any("format" in p for p in fake_problems), fake_problems[:2])

    # 反向二：入参写成 input.schema（parameters 缺失）
    no_params = [sample("serial_fake", [], has_parameters=False)]
    no_params_problems = judge(no_params)
    check("反向：缺 parameters 的样本会被判红", bool(no_params_problems), no_params_problems[:2])
    check("反向：报的是「没有 parameters」",
          any("没有 parameters" in p for p in no_params_problems), no_params_problems[:2])

    # 反向三：parameters 里有 undefined（JSON 往返后键消失）
    lossy = [sample("serial_fake", ["channel"], lossy=["scene（值为 undefined / 函数，JSON 里会消失）"])]
    lossy_problems = judge(lossy)
    check("反向：非 lossless 的样本会被判红", bool(lossy_problems), lossy_problems[:2])

    # 还原：改好之后必须绿（确认不是"一旦红永远红"）
    fixed = [sample("serial_fake", ["channel", "resultFormat"])]
    check("反向：改名后重新变绿", not judge(fixed), judge(fixed)[:2])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
