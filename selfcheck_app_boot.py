# -*- coding: utf-8 -*-
"""自检：页面**启动期**不能有 TDZ/import 错误（13:25 那条"页面全死"的回归闸门）。

## 背景：同一个坑连着踩了两次

```
① countdown is not defined   —— 拆模块后 `const countdown` 写在文件末尾，renderStatus 先调用
② notesRead  is not defined  —— 同一个毛病
```
两种都让 `app.js` 在**启动阶段**抛 ReferenceError，整个入口模块不执行，
页面停在静态 HTML（页头"·"、端口"—"、下拉空），用户只看到"页面死了"。

## 这条自检查什么

1. `web/index.html` 必须有启动期错误横幅（`#bootError` + error/unhandledrejection 监听）
   —— 否则下次再出这类错，我们只能靠猜
2. `app.js` 里**在初始化之前就被调用**的那几个对象（countdown / notesRead），
   必须用 `var X = null` 先占位，后面再赋值（不能用 `const`）
3. `web/js/` 下的模块 import 目标都存在（静态查 import 路径）

## 怎么跑

    python selfcheck_app_boot.py
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")
APP_JS = os.path.join(WEB, "app.js")
INDEX = os.path.join(WEB, "index.html")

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


def read(path):
    try:
        with io.open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def main():
    print("=" * 70)
    print("自检：页面启动期不能崩（TDZ / import 阶段）")
    print("=" * 70)

    index = read(INDEX)
    app = read(APP_JS)

    # ① 启动期错误横幅
    check("index.html 有 #bootError 容器", 'id="bootError"' in index)
    check("监听了 window error", "addEventListener('error'" in index)
    check("监听了 unhandledrejection", "unhandledrejection" in index)

    # ② 早期被使用的对象必须 var 占位（不能 const 后置声明）
    for name in ("countdown", "notesRead"):
        has_var = re.search(r"var\s+%s\s*=\s*null" % name, app) is not None
        has_late_const = re.search(r"^\s*const\s+%s\s*=" % name, app, re.M) is not None
        check("%s 用 var 先占位" % name, has_var, "缺 `var %s = null;`" % name)
        check("%s 没有后置 const 声明" % name, not has_late_const,
              "还有 `const %s = ...`（TDZ 会崩）" % name)

    # ③ 模块 import 路径都存在（相对路径，按 web/ 解析）
    missing = []
    for base, _dirs, files in os.walk(WEB):
        for name in files:
            if not name.endswith(".js"):
                continue
            path = os.path.join(base, name)
            text = read(path)
            for match in re.finditer(r"from\s*'(\.[^']+)'", text):
                spec = match.group(1)
                # app.js 在浏览器里是站点根（/app.js），所以 "../js/x" 等价于 "js/x"；
                # 其它模块按文件自身目录解析（./x、../js/x）。
                if os.path.abspath(path) == os.path.abspath(APP_JS):
                    target = os.path.normpath(os.path.join(WEB, spec.replace("../", "")))
                else:
                    target = os.path.normpath(os.path.join(base, spec))
                if not os.path.isfile(target):
                    missing.append("%s → %s" % (name, spec))
    check("所有 import 目标都存在", not missing, missing[:5])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
