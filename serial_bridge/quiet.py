# -*- coding: utf-8 -*-
"""S2：判断"这段值守里到底有没有人说过话"（空转就别叫醒）。

单独放一个文件：guard.py 已贴 700 行结构守卫，加 30 行就顶穿。
口径与 E1 一致：只认 actor=human + source=page-user（人亲手打的）。
"""
import time


def had_human_talk(runtime_root, scene, started_at, ended_at=None):
    """[started_at, ended_at] 之间有没有人说过话。

    查不清时返回 True（宁可叫醒，也不要漏掉用户的话）。
    """
    if not str(runtime_root or "").strip():
        return True                       # 路径都没给，别猜：当成有人说过
    try:
        from . import notes as notes_mod
        rows = notes_mod.listing(runtime_root, scene, since=0, target="ai")
    except Exception:
        return True
    start = float(started_at or 0)
    end = float(ended_at or time.time())
    for row in rows:
        if str(row.get("actor") or "") != "human":
            continue
        if str(row.get("source") or "page-user") != "page-user":
            continue
        stamp = float(row.get("ts") or 0)
        if start <= stamp <= end:
            return True
    return False
