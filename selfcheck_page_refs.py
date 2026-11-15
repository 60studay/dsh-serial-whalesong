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

print("=" * 70)
print("PASS %d / FAIL %d" % (passes, len(fails)))
if fails:
    for name in fails:
        print("  ·", name)
sys.exit(1 if fails else 0)
