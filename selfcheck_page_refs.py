# -*- coding: utf-8 -*-
"""自检 page_refs：**页面引用的东西是否真的存在**（id / fetch 路由 / 方法名）。

今天真实发生过的一类 bug：JS 里 getElementById('x') 而 index.html 没有 x，
于是某个提示永远不显示、某个按钮永远点不动，且控制台不报错（null 静默）。

检查项：
  ① getElementById('x') 的 id 必须出现在 index.html，或在 JS 里被动态创建（.id = 'x'）
  ② fetch('/path') 的 path 必须由 web_handler.py 处理
  ③ 页面调用 /guard 的动作名必须是后端认识的那几个
"""
import io
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent
WEBDIR = ROOT / "web"
PYDIR = ROOT / "serial_bridge"

passes = 0
fails = []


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


html = read(WEBDIR / "index.html")
js_files = sorted(WEBDIR.glob("js/*.js"))
js_text = "\n".join(read(p) for p in js_files)
if (WEBDIR / "app.js").exists():
    js_text += "\n" + read(WEBDIR / "app.js")

# ① id 存在（静态 或 动态创建）
html_ids = set(re.findall(r'id="([A-Za-z0-9_-]+)"', html))
dynamic_ids = set(re.findall(r"\.id\s*=\s*'([A-Za-z0-9_-]+)'", js_text))
# 用 innerHTML 字符串建出来的节点（id="x"）也算动态创建
dynamic_ids |= set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', js_text))
js_ids = set(re.findall(r"getElementById\('([A-Za-z0-9_-]+)'\)", js_text))
missing = sorted(js_ids - html_ids - dynamic_ids)
check("getElementById 的 id 都存在（或动态创建）", not missing,
      "既不在 index.html 也没被 .id 创建：%s" % ", ".join(missing))

# ② fetch 路由被后端处理
handler = read(PYDIR / "web_handler.py")
routes = set()
for path in js_files + [WEBDIR / "app.js"]:
    for match in re.finditer(r"""fetch\(\s*['"](/[A-Za-z0-9_/?=&.-]*)['"]""", read(path)):
        routes.add(match.group(1).split("?")[0])
unhandled = [r for r in sorted(routes) if r not in handler]
check("fetch 的路由后端都有处理", not unhandled,
      "web_handler.py 里找不到：%s" % ", ".join(unhandled))

# ③ /guard 的动作名后端认识
guard_actions = set(re.findall(r"""action\s*:\s*['"]([a-z]+)['"]""", js_text))
known = {"start", "stop", "end", "extend"}
unknown = sorted(a for a in guard_actions if a in {"stop", "start", "resume", "pause"} - known)
check("/guard 的动作名合法", not unknown, "后端不认识：%s" % unknown)

# ④ 值守按钮 IIFE 里调用的自定义函数，必须在这个 IIFE 内有定义
#    （2026-11-15 对面 17:20：showWakeResult 被写到 #controlbar 的闭包里，
#      值守按钮调用它 -> ReferenceError -> 后面的 fetch('/guard') 根本没执行）
sidebar = read(WEBDIR / "js" / "sidebar.js")
guard_start = sidebar.find("getElementById('guardBtn')")
# 从 guardBtn 往前找到所在 IIFE 的起点，再按大括号配对找终点
# （2026-11-15 实测：直接找第一个 "})();" 会被嵌套 IIFE 截断 -> 误报）
guard_end = -1
if guard_start >= 0:
    head = sidebar.rfind("(function () {", 0, guard_start)
    if head >= 0:
        depth = 0
        for idx in range(head, len(sidebar)):
            if sidebar[idx] == "{":
                depth += 1
            elif sidebar[idx] == "}":
                depth -= 1
                if depth == 0:
                    guard_end = idx
                    break
        guard_start = head
if guard_start < 0 or guard_end < 0:
    check("值守按钮 IIFE 存在", False, "sidebar.js 里找不到 getElementById('guardBtn') 所在的 IIFE")
else:
    block = sidebar[guard_start:guard_end]
    needed = ("showWakeResult", "minutesWanted", "paint", "apply", "poll")
    import re as _re2
    missing_defs = [name for name in needed
                    if not _re2.search(r"function\s+" + name + r"\s*\(", block)]
    check("值守 IIFE 内部函数都有定义", not missing_defs,
          "这个 IIFE 里没有定义：%s（定义跑到别的闭包里了？）" % ", ".join(missing_defs))
    # 顺带钉住调用顺序：不能先 showWakeResult() 再 fetch('/guard')
    pre_call = block.find("showWakeResult();")
    fetch_at = block.find("fetch('/guard'")
    check("叫醒提示在请求之后才显示", not (0 <= pre_call < fetch_at),
          "showWakeResult() 出现在 fetch('/guard') 之前 —— 请求会根本不发")

print("=" * 70)
print("PASS %d / FAIL %d" % (passes, len(fails)))
if fails:
    for name in fails:
        print("  ·", name)
sys.exit(1 if fails else 0)
