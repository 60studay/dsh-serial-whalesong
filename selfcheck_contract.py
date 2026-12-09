# -*- coding: utf-8 -*-
"""自检 contract：**CLI / 工具层 / 返回字段** 三层对不对版。

今天六成 bug 是同一类："某一层改名了，另一层还按旧名字找"。
这条只查"名字是否存在"，不查语义 —— 便宜、误报低、能挡住最常见的崩。

  PASS 级（名字错了就是 bug）
    ① 工具层用到的 --flag 必须存在于 Python CLI 的 add_argument
    ② 工具名不重复，且数量在 15~29（改注册面时这里会响）
       注：2026-11-28 S3 新增 serial_scene_suggest / serial_scene_decline，由 27 升到 29；
       这是临时额度 —— R7（工具面 ≤12）落地时要降回去。
  WARN 级（不一定错，但要看得见）
    ③ output.schema 里有、render 里没出现的字段（"返回了但从不显示"）

页面侧（id / fetch 路由）在 selfcheck_page_refs.py。
"""
import io
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent
PYDIR = ROOT / "serial_bridge"
TOOLDIR = ROOT / "tools"

passes = 0
fails = []
warns = []


def check(name, ok, detail=""):
    global passes
    if ok:
        passes += 1
        print("  PASS", name)
    else:
        fails.append(name)
        print("  FAIL", name, "|", str(detail)[:300])


def read(path):
    try:
        return io.open(path, encoding="utf-8").read()
    except OSError:
        return ""


# ── ① CLI 支持的 flag ──────────────────────────────────────────────
cli_flags = set()
for path in list(PYDIR.glob("cli*.py")) + [PYDIR / "daemon.py"]:
    for match in re.finditer(r'add_argument\("(--[A-Za-z0-9_-]+)"', read(path)):
        cli_flags.add(match.group(1))

tool_flags = set()
tool_sources = {}
for path in TOOLDIR.glob("*.js"):
    text = read(path)
    tool_sources[path.name] = text
    for match in re.finditer(r"""['"](--[A-Za-z0-9_-]+)['"]""", text):
        tool_flags.add(match.group(1))

missing_flags = sorted(tool_flags - cli_flags)
check("工具层用到的 --flag 都存在", not missing_flags,
      "CLI 里没有这些 flag：%s" % ", ".join(missing_flags))

# ── ② 工具名唯一 + 数量 ────────────────────────────────────────────
tool_names = []
for name, text in tool_sources.items():
    for match in re.finditer(r"name:\s*'(serial_[a-z_]+)'", text):
        tool_names.append(match.group(1))
unique_names = sorted(set(tool_names))
# E3 v0：peer_* 是多智能体开关控制的可选工具（默认关），默认/全量注册都不包含它们。
GATED_NAMES = {name for name in unique_names if name.startswith('serial_peer_')}
always_names = [name for name in unique_names if name not in GATED_NAMES]
dup = sorted(n for n in unique_names if tool_names.count(n) > 1)
check("工具名不重复", not dup, "重复：%s" % dup)
# 数量断言不再写死区间：读 tool-profile.json + 真跑一次 index.js 的 apply 核对
import json as _json
import shutil as _shutil
import subprocess as _subprocess
import tempfile as _tempfile

_profile_path = ROOT / "tools" / "tool-profile.json"
try:
    _profile = _json.load(io.open(_profile_path, encoding="utf-8"))
    _core = list(_profile.get("core") or [])
except (OSError, ValueError) as _exc:
    _core = []
    check("① 能读到 tool-profile.json", False, str(_exc))

_missing_core = [name for name in _core if name not in unique_names]
check("① core 名单里每个名字都真实存在", not _missing_core, "不存在：%s" % _missing_core)

# ①b：core 必须包含日常必用的几个 —— 否则"从 core 删掉 read"这种事不会响
_MUST_CORE = ["serial_list", "serial_send", "serial_read", "serial_wait", "serial_help"]
_missing_must = [name for name in _MUST_CORE if name not in _core]
check("①b core 含日常必用工具（list/send/read/wait/help）", not _missing_must,
      "缺：%s" % _missing_must)

_NODE = """
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const mode = process.argv[2] || 'core';
const mod = await import(pathToFileURL(path.join(process.cwd(), 'index.js')).href);
const names = [];
const ctx = {
  tools: { register(def) { names.push(def?.name || ''); return () => {}; } },
  effect(fn) { try { const d = fn(); return typeof d === 'function' ? d : () => {}; } catch (_) { return () => {}; } },
  on() { return () => {}; }, use() {}, inject() {}, get() { return undefined; },
  config: mode === 'full' ? { toolProfile: 'full' }
    : (mode === 'core' ? { toolProfile: 'core' } : {}),
  log: () => {}, logger: { info() {}, warn() {}, error() {}, debug() {} },
};
await mod.apply(ctx, ctx.config);
console.log(JSON.stringify({ mode, count: names.length, names }));
"""


def _registered(mode):
    node = _shutil.which("node") or os.environ.get("NODE_EXE") or ""
    if not node:
        return None
    handle = _tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False,
                                          encoding="utf-8", dir=str(ROOT))
    try:
        handle.write(_NODE)
        handle.close()
        run = _subprocess.run([node, handle.name, mode], cwd=str(ROOT), capture_output=True,
                              text=True, encoding="utf-8", timeout=120,
                              env=dict(os.environ, WHALESONG_MULTI_AGENT="0"))
        rows = [line for line in run.stdout.splitlines() if line.strip().startswith("{")]
        return _json.loads(rows[-1]) if rows else None
    except (OSError, _subprocess.SubprocessError, ValueError):
        return None
    finally:
        try:
            os.remove(handle.name)
        except OSError:
            pass


_default_run = _registered("default")
_core_run = _registered("core")
_full_run = _registered("full")
if _default_run is None or _core_run is None or _full_run is None:
    WARN("② 跑一次 index.js 核对注册数（没找到 node，跳过）")
else:
    # H10：默认（无配置）= 全部工具；显式 toolProfile=core 才是 10 个
    check("② 默认（无配置）注册数 == 全部工具数",
          _default_run["count"] == len(always_names)
          and not (GATED_NAMES & set(_default_run["names"])),
          "%s vs %s" % (_default_run["count"], len(always_names)))
    check("② 显式 core 注册数 == core 名单长度",
          _core_run["count"] == len(_core),
          "%s vs %s" % (_core_run["count"], len(_core)))
    check("② 显式 core 注册的就是 core 名单",
          sorted(_core_run["names"]) == sorted(_core), _core_run["names"])
    check("③ full 模式注册数 == 全部工具数",
          _full_run["count"] == len(always_names),
          "%s vs %s" % (_full_run["count"], len(always_names)))

# ── ③ output 字段是否出现在 render（WARN）─────────────────────────
for name, text in tool_sources.items():
    for block in re.finditer(r"output:\s*\{[\s\S]{0,4000}?\n  \},", text):
        chunk = block.group(0)
        props = re.search(r"properties:\s*\{([\s\S]*?)\n        \}", chunk)
        if not props:
            continue
        tail = chunk.split("render:", 1)[-1]
        for field in re.finditer(r"(\w+):\s*\{\s*type:", props.group(1)):
            key = field.group(1)
            if key not in tail:
                warns.append("%s.%s" % (name, key))

if warns:
    print("  WARN schema 里有、render 里没出现的字段：", ", ".join(warns[:10]))

print("=" * 70)
print("PASS %d / FAIL %d / WARN %d" % (passes, len(fails), len(warns)))
if fails:
    print("失败项：")
    for name in fails:
        print("  ·", name)
sys.exit(1 if fails else 0)
