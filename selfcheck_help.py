# -*- coding: utf-8 -*-
"""H29-b 自检：help 两段式（索引 ≤500 字符、工具齐全、query 详情、分组、自动纳入新工具）。

不依赖 DSH：用 node 直接加载 tools/help.js，喂一份和真实注册同源的目录
（工具名/描述从 tools/*.js 扫出来），然后调 execute 看返回值。
"""

import glob
import io
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
def _node_bin():
    env = os.environ.get("DSH_NODE")
    if env and os.path.isfile(env):
        return env
    for candidate in (r"C:\Users\Lenovo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe",
                      "node"):
        if candidate == "node" or os.path.isfile(candidate):
            return candidate
    return "node"


NODE = _node_bin()

HARNESS = r"""
const catalog = CATALOG_JSON;
let def = null;
const ctx = { register: (d) => { def = d; }, catalog,
  sceneParam: { type: 'string', description: '场景' } };
const mod = await import(HELP_URL);
mod.register(ctx);
const index = await def.execute({});
const ladder = await def.execute({ query: 'ladder' });
const group = await def.execute({ group: '读数据' });
const unknown = await def.execute({ query: 'nope_not_a_tool' });
console.log(JSON.stringify({ index, ladder, group, unknown,
  params: (def.parameters || {}) }));
"""


def tool_catalog():
    rows = []
    for path in glob.glob(os.path.join(HERE, "tools", "*.js")):
        text = io.open(path, encoding="utf-8").read()
        for match in re.finditer(
                r"name:\s*'(serial_[a-z_]+)'[\s\S]{0,400}?description:\s*'((?:[^'\\]|\\.)*)'", text):
            rows.append({"name": match.group(1), "description": match.group(2), "params": []})
    return rows


def run_js(catalog):
    tmp = tempfile.mkdtemp(prefix="wh29b_")
    harness = os.path.join(tmp, "harness.mjs")
    js = ("import { pathToFileURL } from 'node:url';\n"
          "const HELP_URL = pathToFileURL(" + json.dumps(os.path.join(HERE, "tools", "help.js")) + ").href;\n"
          "const CATALOG_JSON = " + json.dumps(catalog, ensure_ascii=False) + ";\n"
          + HARNESS)
    io.open(harness, "w", encoding="utf-8", newline="\n").write(js)
    env = dict(os.environ)
    env["NODE_PATH"] = env.get("NODE_PATH", "")
    proc = subprocess.run([NODE, harness], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    return proc, tmp


def main():
    catalog = tool_catalog()
    catalog.append({"name": "serial_fake_new", "description": "新加的工具（测试自动入索引）", "params": []})
    catalog_with_ladder = []
    for row in catalog:
        if row["name"] == "serial_ladder":
            row = dict(row)
            row["params"] = [
                {"name": "question", "type": "string", "required": True, "desc": "要回答的问题"},
                {"name": "fromMs", "type": "number", "required": False, "desc": "起点 ms"},
                {"name": "toMs", "type": "number", "required": False, "desc": "终点 ms"},
            ]
        catalog_with_ladder.append(row)
    proc, tmp = run_js(catalog_with_ladder)
    try:
        if proc.returncode != 0:
            print("node failed:", proc.stderr[:800])
            print("PASS 0 / FAIL 1")
            return 1
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        results = []

        def check(name, cond, detail=""):
            results.append((name, cond, detail))

        index_text = data["index"]["text"]
        check("索引 ≤500 字符", data["index"]["chars"] <= 500, data["index"]["chars"])
        missing = [row["name"].replace("serial_", "") for row in catalog
                   if row["name"].replace("serial_", "") not in index_text]
        check("所有工具都在索引里（含新加工具）", not missing, missing[:5])
        check("索引带 chars 字段", isinstance(data["index"].get("chars"), int))
        ladder_text = data["ladder"]["text"]
        check("query ladder 有参数", "参数:" in ladder_text and "question" in ladder_text, ladder_text[:100])
        check("query ladder 有示例", "示例:" in ladder_text, ladder_text[:100])
        check("query ladder 有常见坑", "常见坑:" in ladder_text, ladder_text[:100])
        check("group 读数据 可用", "读数据" in data["group"]["text"]
              and "ladder" in data["group"]["text"], data["group"]["text"][:100])
        check("未知工具给可用清单", "没找到工具" in data["unknown"]["text"])
        check("参数面已收窄（仅 scene/query/tool/group）",
              set(data.get("params", {}).keys()) <= {"scene", "query", "tool", "group"},
              list(data.get("params", {}).keys()))

        failed = [row for row in results if not row[1]]
        print("=" * 70)
        print("PASS %d / FAIL %d" % (len(results) - len(failed), len(failed)))
        for name, _cond, detail in failed:
            print("  · %s | %s" % (name, detail))
        print("索引字符数:", data["index"]["chars"])
        print("=" * 70)
        return 0 if not failed else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
