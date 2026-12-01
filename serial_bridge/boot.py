# -*- coding: utf-8 -*-
"""页面启动时的一次性初始化（超 supervisor 行数守卫后拆出来的）。"""
import time


def once(paths, scene_name, device):
    """做两件：补扫最近 24h 的事件；按配置起 extra_polls 补采。"""
    out = {}
    try:
        from . import events
        now = int(time.time() * 1000)
        out["events"] = events.scan_all(paths.get("runtime_root") or "", now - 86400000, now)
    except Exception as exc:
        out["events"] = "failed: %r" % (exc,)
    try:
        from . import polls
        import threading

        def _start_polls():
            try:
                polls.boot(paths, scene_name, device)
            except Exception:
                pass

        # 放到独立线程：boot 的调用方（页面 heartbeat）只做登记，不做串口操作
        threading.Thread(target=_start_polls, name="polls-warmup", daemon=True).start()
        out["polls"] = "started(async)"
    except Exception as exc:
        out["polls"] = "failed: %r" % (exc,)
    return out
