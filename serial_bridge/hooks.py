# -*- coding: utf-8 -*-
"""收发的"旁路钩子"：capture 落盘 + trend 采样，都在这里，且都不许影响收发。

为什么单独一个模块
    io.py 已经顶在 699 行（结构守卫 700），而这两个钩子都要挂在"三个公开入口"上。
    放这里之后 io 只需要一行 import，调用点一个字都不用改。

铁律
    任何异常都吞掉：旁路挂了也必须让这次收发成功（对面 2026-11-17 07:00 ③）。
"""
from . import capture, trend
from .swallow import swallow


def after_result(cfg, device, result, paths=None):
    """一次收发结束后调用。

    paths 允许为 None：capture 有 env 兜底，trend 的快照目录需要 paths
    （拿不到就只留内存，不落盘 —— 宁可不落，也不猜目录）。
    """
    try:
        capture.record_result(cfg, device, result)
    except Exception as exc:  swallow("hooks.py:22", exc)
    try:
        text = (result or {}).get("rx_text") or (result or {}).get("response") or ""
        if not text:
            return
        root = paths or capture._paths(None)          # 和 capture 共用同一套"根目录兜底"
        if not root or not trend.enabled(root):
            return
        numbers = trend.extract_numbers(text)
        if not numbers:
            return
        ts = __import__("time").time() * 1000.0
        trend.push_columns(device, ts, numbers, capacity=5000)
        # 直连进程马上会退：不立刻 flush 就丢（07:00 ①）。只写已闭合的桶、不加 fsync。
        for index in range(len(numbers)):
            trend.flush_buckets(paths or root, trend.channel_for(device, index),
                                bucket_ms=1000, include_open=True)
    except Exception as exc:  swallow("hooks.py:40", exc)


def after_result_with_paths(paths):
    """给 cli 用：先绑定 paths，再返回一个两参钩子。"""
    def hook(cfg, device, result):
        return after_result(cfg, device, result, paths=paths)
    return hook
