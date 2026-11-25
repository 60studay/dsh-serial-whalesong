# -*- coding: utf-8 -*-
"""N21 验收：用假 DOM 跑 scenegate.initSceneSwitch —— 立刻改标题（不等 promise），
失败时回滚并显示红条。"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = """
const state = { scene: '旧场景', title: '鲸歌 · 旧场景' };
const node = { get textContent() { return '· ' + state.scene; },
               set textContent(v) { state.scene = String(v).replace(/^·\\s*/, ''); } };
const errors = [];
globalThis.document = { set title(v) { state.title = v; }, get title() { return state.title; } };
globalThis.window = { __sbShowError: (msg) => errors.push(msg) };
const select = { value: '', handlers: {}, addEventListener(ev, fn) { this.handlers[ev] = fn; },
                 appendChild() {}, innerHTML: '', };
const nodes = { sceneSwitch: select, sceneName: node };
const $ = (id) => nodes[id] || null;
let resolvePost;
const post = () => new Promise((res) => { resolvePost = res; });
const api = (path) => Promise.resolve({ ok: true, scenes: [
  { name: '旧场景', enabled: true }, { name: '新场景', enabled: true }] });
const pushEvent = () => {};
const errLine = (e) => (e && e.message) || '出错了';

import('file:///%s/web/js/scenegate.js').then(async (m) => {
  m.initSceneSwitch({ $, api, post, pushEvent, errLine });
  await new Promise((r) => setTimeout(r, 50));
  select.value = '新场景';
  select.handlers.change();
  console.log(JSON.stringify({ immediateTitle: state.title, immediateScene: state.scene }));
  resolvePost({ ok: false, error: { message: '端口不在' } });
  await new Promise((r) => setTimeout(r, 50));
  console.log(JSON.stringify({ rolledTitle: state.title, rolledScene: state.scene, errors }));
});
""" % HERE.replace("\\", "/")

import shutil  # noqa: E402

candidates = [shutil.which("node"), os.environ.get("NODE_EXE") or "",
              os.path.expanduser(
                  "~/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/node/bin/node.exe")]
node = next((item for item in candidates if item), "")
if not node:
    print("PASS 0 / FAIL 1 · 没找到 node")
    sys.exit(1)

run = subprocess.run([node, "-e", SCRIPT], capture_output=True, text=True,
                     encoding="utf-8", timeout=60)
if run.returncode != 0:
    print("FAIL node 执行失败:", (run.stderr or "")[-300:])
    sys.exit(1)

rows = [json.loads(line) for line in run.stdout.splitlines() if line.strip().startswith("{")]
passed, failed = [], []
first, second = rows[0], rows[1]
if first["immediateTitle"] == "鲸歌 · 新场景" and first["immediateScene"] == "新场景":
    passed.append("① 请求未回就改了标题/场景名")
else:
    failed.append("① 立刻更新失败: %s" % first)
if second["rolledTitle"] == "鲸歌 · 旧场景" and second["rolledScene"] == "旧场景":
    passed.append("② 失败后回滚标题/场景名")
else:
    failed.append("② 回滚失败: %s" % second)
if second["errors"] and "失败" in second["errors"][0]:
    passed.append("③ 失败时有红条文案")
else:
    failed.append("③ 没有红条: %s" % second["errors"])

print("=" * 70)
print("PASS %d / FAIL %d" % (len(passed), len(failed)))
for item in failed:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not failed else 1)
