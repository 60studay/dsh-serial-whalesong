# -*- coding: utf-8 -*-
"""把"页面已经压过一遍"的转发结果并进 CLI 的返回（21:10 二次压缩修复）。

为什么单独放：cli.py 已经在结构守卫线附近，这段逻辑放进去就顶穿。
语义：页面给的 rx_text 已经是**摘要**，CLI 不许再 decorate 一次；
把页面的 view/pipeline/window_ref 等原样带出来即可。
"""

VIEW_KEYS = ("window_ref", "ts_from", "ts_to", "raw_ref")


def adopt_forwarded(data, forwarded):
    """返回 (data, 是否已带视图)。已带视图时调用方**不要再 decorate**。"""
    view = (forwarded or {}).get("view")
    if not isinstance(view, dict) or not view.get("parse"):
        return data, False
    data["view"] = view
    data["pipeline"] = forwarded.get("pipeline") or "processed"
    for key in VIEW_KEYS:
        value = forwarded.get(key)
        if value not in (None, "", {}, []):
            data[key] = value
    if forwarded.get("response") and not data.get("response"):
        data["response"] = forwarded["response"]
    return data, True
