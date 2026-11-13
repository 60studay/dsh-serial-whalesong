# -*- coding: utf-8 -*-
"""设备知识包（packs/）的只读查询：给报错提示找"这台设备常用哪个波特率"。

为什么单独成模块：`no_response` 的提示里要说"设备可能在别的波特率"，
而且**不能把这个数字写死在代码里** —— 它属于设备知识，住在 `packs/index.json`。
"""

import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "packs", "index.json")


def _load():
    try:
        with io.open(INDEX, encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _text(text):
    return str(text or "").strip().lower()


def match_pack(*words):
    """按 id / 名称 / 别名，找第一个能对上这些词的知识包。"""
    wanted = [_text(w) for w in words if _text(w)]
    if not wanted:
        return None
    for item in _load().get("packs", []):
        names = [_text(item.get("id")), _text(item.get("name"))]
        names += [_text(a) for a in (item.get("aliases") or [])]
        for name in names:
            if not name:
                continue
            if any(name in w or w in name for w in wanted):
                return item
    return None


def baud_candidates(*words):
    """返回 (常用波特率列表, 说明)。没有结构化信息就返回 ([], "")。"""
    pack = match_pack(*words)
    if not pack:
        return [], ""
    info = pack.get("baud") or {}
    values = []
    for key in ("default", "config", "common"):
        value = info.get(key) if isinstance(info, dict) else None
        if isinstance(value, int) and value not in values:
            values.append(value)
    note = str((info.get("note") if isinstance(info, dict) else "") or
               pack.get("baud_hint") or "").strip()
    return values, note


def direct_call(com, baud, command="AT"):
    """生成一条**可直接执行**的建议调用（别只给文案）。"""
    return 'serial_send(com="%s", baud=%s, command="%s")' % (com or "COMx", baud or 115200, command)
