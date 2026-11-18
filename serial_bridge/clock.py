# -*- coding: utf-8 -*-
"""掐表：连发 N 次，量往返耗时分布（F1）。

为什么单开一个文件：cli_misc.py 已经 600+ 行，结构守卫线在 700。
"""
import time


def summarize(samples):
    """samples: [毫秒...] -> {count,min,median,p95,max,jitter}。

    中位数用"排序取中间"，p95 用最近秩（不做插值）—— 数据量小的时候插值会骗人。
    """
    values = sorted(float(x) for x in samples if x is not None)
    if not values:
        return {"count": 0, "min": None, "median": None, "p95": None, "max": None,
                "jitter": None}
    count = len(values)
    median = values[count // 2] if count % 2 else (values[count // 2 - 1] + values[count // 2]) / 2.0
    index = min(count - 1, int(round(0.95 * (count - 1))))
    return {
        "count": count,
        "min": round(values[0], 1),
        "median": round(median, 1),
        "p95": round(values[index], 1),
        "max": round(values[-1], 1),
        "jitter": round(values[-1] - values[0], 1),
    }


def run(cfg, device, command, count=5, gap_ms=0, raw_bytes=None):
    """连发 count 次，返回 (samples, failures[])。"""
    from . import io as serial_io

    samples = []
    failures = []
    for index in range(max(1, int(count))):
        if index and gap_ms:
            time.sleep(max(0, float(gap_ms)) / 1000.0)
        try:
            result = serial_io.transact(cfg, device, command, raw_bytes=raw_bytes)
            elapsed = float(result.get("elapsed_ms") or 0)
            samples.append(elapsed)
        except Exception as exc:              # 一次失败不影响整轮，但要记下来
            failures.append({"index": index + 1, "error": str(exc)[:120]})
    return samples, failures


def clock_report(cfg, device, command, count=5, gap_ms=0):
    samples, failures = run(cfg, device, command, count=count, gap_ms=gap_ms)
    report = summarize(samples)
    report.update({"command": command, "device": device,
                   "attempts": max(1, int(count)), "failures": failures})
    return report
