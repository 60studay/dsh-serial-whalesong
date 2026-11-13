# -*- coding: utf-8 -*-
"""自检：**CLI 返回的字段，工具 schema 里必须声明**（21:50 提的，防第四次翻车）。

## 为什么要有这条

同一种 bug 已经出现三次：
```
direct_hint   → 数据有，serial_list 的 execute() 没拷、schema 没声明 → AI 看不到
origin/enabled→ 同上
hints         → 同上（serial_send 的乱码提示）
```
`additionalProperties: false` 会把"没声明"的字段**静默裁掉**，所以光看 CLI 对不够。

## 这条自检查什么

1. **正向**：`serial_send` 的 schema 里必须有 `hints`（数组）并能被 render 读到；
   `serial_list` 的 schema 里必须有 `directHint`、`scenes[].origin`、`scenes[].enabled`
2. **反向**（证明它真会红）：故意把 `hints` 从 schema 文本里删掉，重跑检查 → 必须报红；
   再把文本还原 → 必须报绿

## 怎么跑

    python selfcheck_tool_fields.py
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERIAL_JS = os.path.join(HERE, "tools", "serial.js")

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


def read_source():
    with io.open(SERIAL_JS, encoding="utf-8") as handle:
        return handle.read()


def check_source(text):
    """返回 (是否全绿, 失败项列表)。纯文本检查，不跑 JS。"""
    problems = []

    # serial_send：hints 必须在 schema 里声明
    send_start = text.find("name: 'serial_send'")
    send_end = text.find("name: 'serial_read'")
    send_part = text[send_start:send_end] if send_start != -1 and send_end != -1 else ""
    if "hints: {" not in send_part:
        problems.append("serial_send 的 schema 没有声明 hints")
    if "hints: data.hints" not in send_part:
        problems.append("serial_send 的 execute() 没把 data.hints 拷进返回值")
    if "value.hints" not in send_part:
        problems.append("serial_send 的 render 没读 value.hints")

    # serial_list：directHint / origin / enabled
    list_start = text.find("name: 'serial_list'")
    list_end = text.find("name: 'serial_send'")
    list_part = text[list_start:list_end] if list_start != -1 and list_end != -1 else ""
    if "directHint: {" not in list_part:
        problems.append("serial_list 的 schema 没有声明 directHint")
    if "directHint: data.direct_hint" not in list_part:
        problems.append("serial_list 的 execute() 没拷 data.direct_hint")
    if "origin: {" not in list_part:
        problems.append("serial_list 的 schema 没有声明 scenes[].origin")
    if "enabled: {" not in list_part:
        problems.append("serial_list 的 schema 没有声明 scenes[].enabled")

    # render 必须真的输出这些字段
    if "<direct>" not in text:
        problems.append("serial_list 的 render 没输出 <direct>")
    if "<hint>" not in text:
        problems.append("serial_send 的 render 没输出 <hint>")

    return (not problems), problems


def main():
    print("=" * 70)
    print("自检：工具 schema 声明了 CLI 返回的字段（防「数据有、工具看不到」）")
    print("=" * 70)

    text = read_source()
    ok, problems = check_source(text)
    check("正向：hints / directHint / origin / enabled 都声明并渲染", ok, problems[:3])

    # 反向：故意删掉 hints 的 schema 声明，检查必须报红
    broken = text.replace("        hints: {\n", "        hintsRemoved: {\n", 1)
    if broken == text:
        check("反向：能构造出「schema 缺 hints」的样本", False, "替换没生效")
    else:
        ok2, problems2 = check_source(broken)
        check("反向：删掉 hints 声明后检查会红", not ok2,
              "错在应为红却绿了")
        check("反向：报的正是 hints", any("hints" in item for item in problems2), problems2[:2])

    # 还原后再检查一次（确认不是"一旦红永远红"）
    ok3, _ = check_source(text)
    check("还原后重新变绿", ok3)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
