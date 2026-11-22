# -*- coding: utf-8 -*-
"""场景的**结构化命令表**（23:50 用户提的那条：命令删了/改意思了怎么办）。

## 为什么不是"append 一段文字"

用户原话：「假如以前有的命令删除了，或者更改意思了，修改好吗？我看你说的增量怕是不好修改。」

他说得对：命令**新增**用追加没问题，但**删掉**或**改语义**时，追加会留下
"旧命令还在、新命令也在"，AI 反而更迷惑。所以命令表必须是**唯一一份、可增删改**的。

## 存哪儿

`protocol.md` 里固定一块（唯一权威）：

```
```commands
# id | 命令 | 说明 | 期望回应
stop   | X     | 立即停车 | OK
```

外面的人读 `serial_info` 时看到的就是这张表。

## 怎么改

`update_commands(scene_dir, set=..., upsert=..., delete=...)` —— 四个操作互斥：
- `command_set`     整表替换（协议大改时用）
- `command_upsert`  按 id 覆盖/新增（改意思用这个）
- `command_delete`  删一行
- 每次都往 `protocol.md` 末尾写一条**变更记录**（只记动作，不保留旧表）

散文（坑、经验）仍用 append，两者不冲突。
"""

import io
import os
import time

BEGIN = "```commands"
END = "```"
CHANGELOG_HEAD = "## 变更记录"


def _read(path):
    try:
        with io.open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, ValueError):
        return ""


def _write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _blocks(text):
    """按行扫出所有 ```commands 块：返回 [(起行号, 止行号)]（含首尾两行）。"""
    lines = (text or "").splitlines()
    spans = []
    index = 0
    while index < len(lines):
        if lines[index].strip().startswith(BEGIN):
            close = index + 1
            while close < len(lines) and lines[close].strip() != END:
                close += 1
            if close < len(lines):
                spans.append((index, close))
                index = close + 1
                continue
        index += 1
    return spans


def _split(text):
    """返回 (前面, 命令表行列表, 后面)；没有命令表就返回 (text, None, "")。"""
    lines = (text or "").splitlines()
    spans = _blocks(text)
    if not spans:
        return text, None, ""
    first, last = spans[0]
    head = "\n".join(lines[:first])
    body = lines[first + 1:last]
    tail = "\n".join(lines[last + 1:])
    return head, body, tail


def parse_commands(text):
    """把命令表解析成 [{'id','cmd','note','expect'}]（只认 ```commands 块）。"""
    _head, rows, _tail = _split(text or "")
    if rows is None:
        return []
    out = []
    for line in rows:
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = [part.strip() for part in raw.split("|")]
        while len(parts) < 4:
            parts.append("")
        out.append({"id": clean_cell(parts[0]), "cmd": clean_cell(parts[1]),
                    "note": clean_cell(parts[2]), "expect": clean_cell(parts[3])})
    return out


def _render(rows):
    lines = [BEGIN, "# id | 命令 | 说明 | 期望回应"]
    for row in rows:
        lines.append("%s | %s | %s | %s" % (row.get("id", ""), row.get("cmd", ""),
                                            row.get("note", ""), row.get("expect", "")))
    lines.append(END)
    return "\n".join(lines)


def _stamp():
    return time.strftime("%Y-%m-%d %H:%M")


def _log(scene_dir, line):
    path = os.path.join(scene_dir, "protocol.md")
    text = _read(path)
    if CHANGELOG_HEAD not in text:
        text = text.rstrip() + "\n\n" + CHANGELOG_HEAD + "\n"
    text = text.rstrip() + "\n- %s  %s\n" % (_stamp(), line)
    _write(path, text)


def _collapse(text):
    """只保留第一个 ```commands 块（早期 bug 会留下重复/空块）。"""
    lines = (text or "").splitlines()
    spans = _blocks(text)
    if len(spans) <= 1:
        return text
    drop = set()
    for first, last in spans[1:]:
        for index in range(first, last + 1):
            drop.add(index)
    kept = [line for index, line in enumerate(lines) if index not in drop]
    return "\n".join(kept)


def update_commands(scene_dir, set_rows=None, upsert=None, delete=None, note=""):
    """四个操作只做一种；返回 (新的行列表, 变更说明)。"""
    path = os.path.join(scene_dir, "protocol.md")
    text = _read(path)
    head, rows, tail = _split(text)
    current = parse_commands(text)

    if set_rows is not None:
        current = []
        for row in set_rows:
            current.append({"id": str(row.get("id") or "").strip(),
                            "cmd": str(row.get("cmd") or "").strip(),
                            "note": str(row.get("note") or "").strip(),
                            "expect": str(row.get("expect") or "").strip()})
        action = "command_set：整表替换（%d 条）" % len(current)
    elif upsert:
        index = {row["id"]: pos for pos, row in enumerate(current)}
        changed = []
        for item in upsert:
            wanted = {"id": str(item.get("id") or "").strip(),
                      "cmd": str(item.get("cmd") or "").strip(),
                      "note": str(item.get("note") or "").strip(),
                      "expect": str(item.get("expect") or "").strip()}
            if not wanted["id"]:
                continue
            if wanted["id"] in index:
                pos = index[wanted["id"]]
                old = current[pos]
                merged = {"id": wanted["id"],
                          "cmd": wanted["cmd"] or old.get("cmd", ""),
                          "note": wanted["note"] or old.get("note", ""),
                          "expect": wanted["expect"] or old.get("expect", "")}
                current[pos] = merged
                changed.append("改 %s（说明：%s）" % (wanted["id"], merged["note"]))
            else:
                current.append(wanted)
                index[wanted["id"]] = len(current) - 1
                changed.append("加 %s（%s）" % (wanted["id"], wanted["note"] or wanted["cmd"]))
        action = "command_upsert：" + "；".join(changed) if changed else "command_upsert：无变化"
    elif delete:
        wanted = {str(name).strip() for name in delete if str(name).strip()}
        kept = [row for row in current if row["id"] not in wanted]
        removed = [row["id"] for row in current if row["id"] in wanted]
        current = kept
        action = "command_delete：%s（已移除）" % "、".join(removed) if removed else "command_delete：没找到"
    else:
        return current, "没有要改的"

    if note:
        action += "  备注：%s" % note

    new_block = _render(current)
    lines = text.splitlines()
    spans = _blocks(text)
    if not spans:
        body = text.rstrip() + "\n\n" + new_block + "\n"
        _write(path, body)
    else:
        first, last = spans[0]
        rest = [line for index, line in enumerate(lines)
                if index < first or index > last]
        _write(path, "\n".join(rest[:first] + new_block.splitlines() + rest[first:]))
    _write(path, _collapse(_read(path)))
    _log(scene_dir, action)
    return current, action


NOTE_HEAD = "## 补充说明"


def append_note(scene_dir, text):
    """把一段散文放进「## 补充说明」（命令表之后、变更记录之前）。

    以前直接往文件末尾追加，结果文字插进了「变更记录」中间，把列表劈开。
    现在结构固定：散文 → 补充说明；变更记录永远是最后一节。
    """
    path = os.path.join(scene_dir, "protocol.md")
    body = _read(path).rstrip()
    block = str(text or "").strip()
    if not block:
        return False

    # 先把「变更记录」整段摘出来
    changelog = ""
    index = body.find(CHANGELOG_HEAD)
    if index != -1:
        changelog = body[index:].rstrip()
        body = body[:index].rstrip()

    if NOTE_HEAD in body:
        body = body.rstrip() + "\n\n" + block
    else:
        body = body.rstrip() + "\n\n" + NOTE_HEAD + "\n\n" + block

    if changelog:
        body = body.rstrip() + "\n\n" + changelog
    _write(path, body + "\n")
    return True


def parse_markdown_commands(text):
    """解析 `## 指令/命令` 下的 Markdown 表格（可以是多张 ### 子表）。

    2026-11-18 修：旧实现 `startswith("##")` 把 "### 礼貌命令" 当成结尾，
    导致 示例板 的协议（二级标题 + 两张三级子表）解析出 **0 条命令**，
    页面于是回退到白名单 —— 用户看到"这个场景没有命令表"。
    """
    lines = (text or "").splitlines()

    def is_h2(stripped):
        return stripped.startswith("## ") and not stripped.startswith("###")

    start = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if is_h2(stripped) and ("指令" in stripped or "命令" in stripped):
            start = index + 1
            break
    if start is None:
        return []

    tables = []          # [(表头, [行...])]
    header = None
    rows = None
    for line in lines[start:]:
        stripped = line.strip()
        if is_h2(stripped):
            break
        if stripped.startswith("###"):
            header, rows = None, None       # 换一张子表
            continue
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= set("-: ") for cell in cells):
            continue                        # 分隔行 |---|---|
        if header is None:
            header = cells
            rows = []
            tables.append((header, rows))
            continue
        rows.append(cells)

    out = []
    for header, rows in tables:
        note_col = expect_col = None
        for col, title in enumerate(header):
            low = str(title).lower()
            if col == 0:
                continue
            if expect_col is None and any(k in low for k in ("回包", "回应", "应答", "expected")):
                expect_col = col
            elif note_col is None and any(k in low for k in ("说明", "用途", "行为", "note", "desc")):
                note_col = col
        for cells in rows:
            padded = cells + [""] * (4 - len(cells))
            note = padded[note_col] if note_col is not None and note_col < len(padded) else ""
            expect = padded[expect_col] if expect_col is not None and expect_col < len(padded) else ""
            if not note:
                note = padded[1] if len(padded) > 1 else ""
            if not expect:
                expect = padded[2] if len(padded) > 2 else ""
            out.append({
                "id": clean_cell(padded[0]),
                "cmd": clean_cell(padded[0]),
                "note": clean_cell(note),
                "expect": clean_cell(expect),
            })
    return out


def clean_cell(text):
    """把单元格里的 Markdown 痕迹去掉：`反引号`、**粗体**、__粗体__。

    B1/B3（2026-11-18 14:30）：命令表里写 `A` 进 RUNNING 是给人看的，
    但页面/工具把它当纯文本显示，反引号和星号就直接露出来了。
    """
    out = str(text or "")
    out = out.replace("`", "")
    out = out.replace("**", "").replace("__", "")
    return out.strip()


def parse_any_command_tables(text):
    """兜底：只要表头首列含"命令"，不管是哪个小节下的表都收。"""
    rows = []
    lines = (text or "").splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not (line.startswith("|") and "命令" in line.split("|")[1]):
            index += 1
            continue
        header = [cell.strip() for cell in line.strip("|").split("|")]
        expect_col = 2
        for position, cell in enumerate(header):
            if any(word in cell for word in ("回包", "期望", "应答", "回应")):
                expect_col = position
                break
        index += 1
        while index < len(lines) and lines[index].strip().startswith("|"):
            cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
            joined = "".join(cells)
            if cells and not set(joined) <= set("-: "):
                command = clean_cell(cells[0]).strip("`")
                if command:
                    rows.append({"id": command, "cmd": command,
                                 "note": clean_cell(cells[1]) if len(cells) > 1 else "",
                                 "expect": clean_cell(cells[expect_col])
                                 if len(cells) > expect_col else ""})
            index += 1
    return rows


def commands_of(text):
    """统一入口：先找 ```commands 块，没有再退回 Markdown 表格。"""
    parsed = parse_commands(text)
    if parsed:
        return parsed
    rows = parse_markdown_commands(text)
    if rows:
        return rows
    return parse_any_command_tables(text)
