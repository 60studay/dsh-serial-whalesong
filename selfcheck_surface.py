# -*- coding: utf-8 -*-
"""E6 三面同源自检：

1. web/css/surface.css 里**每一条选择器**都必须带 [data-surface=...]
   （否则侧栏/窗口专属样式会漏到普通页面，等于又串扰了）
2. app.css / panels.css 里不许再出现宽度 @media（宽度断点已改 @container）
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAIL = []


def _check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        FAIL.append(name)


surface = io.open(os.path.join(HERE, "web", "css", "surface.css"), encoding="utf-8").read()
surface = re.sub(r"/\*.*?\*/", "", surface, flags=re.S)
bad = []
for block in re.finditer(r"([^{}]+)\{", surface):
    selector = block.group(1).strip()
    if not selector or selector.startswith("@"):
        continue
    if "[data-surface=" not in selector:
        bad.append(selector[:60])
_check("surface.css 每条规则都带 [data-surface=...]", not bad, "、".join(bad[:3]))

for name in ("app.css", os.path.join("css", "panels.css")):
    text = io.open(os.path.join(HERE, "web", name), encoding="utf-8").read()
    left = re.findall(r"@media[^{]*\(max-width", text)
    _check("%s 没有宽度 @media（已换 @container）" % name, not left, str(len(left)))

print("=" * 70)
print("PASS %d / FAIL %d" % (2, len(FAIL)))
sys.exit(1 if FAIL else 0)
