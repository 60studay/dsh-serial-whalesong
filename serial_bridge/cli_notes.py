# -*- coding: utf-8 -*-
"""`bridge.py notes`（读人说的话）。单独一个文件：cli_misc.py 顶着 700 行结构守卫。

2026-11-17 22:35（省钱三件之三）：**默认只回未读**，每条正文截到 200 字；
要全文用 --all。以前每轮把整段历史回给 AI，光 notes 就能吃掉几千字符。
"""
from .cli_base import _ok
from .swallow import swallow


def cmd_notes(paths, args):
    """读人说的话（1.100）。AI 每轮读一次。

    2026-11-17 22:35（省钱三件之三）：**默认只回未读**，每条截短到 200 字。
    以前每次把整段历史回给 AI，光 notes 就能吃掉几千字符 —— 没读到新东西也付钱。
    要全文用 --all；标题字段（seq/at/actor）都保留，只截正文。
    """
    from . import notes
    root = paths["runtime_root"]
    since = int(getattr(args, "since", 0) or 0)
    read_all = bool(getattr(args, "all", False))
    if since == 0 and not read_all:
        since = int(notes.last_read_seq(root) or 0)      # 只取未读
    rows = notes.listing(root, args.scene, since=since,
                         target=str(getattr(args, "target", "") or ""))
    for row in rows:
        text = str(row.get("text") or "")
        if len(text) > 200:
            row["text"] = text[:200] + "…（截断，全文见 --all）"
    last = rows[-1]["seq"] if rows else since
    # 11:50 第 8 件：记下"AI 刚读过"，页面才能显示"上次读：N 分钟前"
    try:
        notes.mark_read(paths["runtime_root"], args.scene, last)
    except Exception as exc:  swallow("cli_notes.py:33", exc)
    return _ok({"scene": args.scene, "notes": rows, "count": len(rows),
                "since": int(getattr(args, "since", 0) or 0), "last_seq": last})
