# -*- coding: utf-8 -*-
"""B62：脱离 DSH 进程树之后的兜底 —— 页面空闲太久自动退出。

阈值来源（优先级从高到低）：
  1 环境变量 WHALESONG_WEB_IDLE_SECONDS（测试/临时用，允许小数）
  2 场景配置 web_idle_hours（config.json，默认 6 小时）
  3 默认 6 小时
<=0 表示不自动退出（用户明确要常驻）。
"""

import os
import time

DEFAULT_HOURS = 6.0


def idle_limit_seconds(cfg=None):
    env = os.environ.get("WHALESONG_WEB_IDLE_SECONDS")
    if env not in (None, ""):
        try:
            return float(env)
        except (TypeError, ValueError):
            pass
    hours = (cfg or {}).get("web_idle_hours", DEFAULT_HOURS)
    try:
        return float(hours) * 3600.0
    except (TypeError, ValueError):
        return DEFAULT_HOURS * 3600.0


def tick(server):
    """空闲超限就请求页面退出；返回 True 表示已经开始退出。"""
    limit = idle_limit_seconds(getattr(getattr(server, "scene", None), "cfg", {}) or {})
    if limit <= 0:
        return False
    last = max(float(getattr(server, "_viewer_seen", 0) or 0),
               float(getattr(server, "_started_at", 0) or 0))
    if time.time() - last <= limit:
        return False
    try:
        server.request_shutdown()
    except Exception:
        try:
            server.shutdown_event.set()
        except Exception:
            return False
    return True
