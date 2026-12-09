# -*- coding: utf-8 -*-
"""B62 自检：空闲阈值解析 + 空闲 tick 触发退出（不真起页面）。"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import web_idle                          # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


class FakeServer(object):
    def __init__(self, viewer_seen, started_at, cfg=None):
        self._viewer_seen = viewer_seen
        self._started_at = started_at
        self.scene = type("Scene", (), {"cfg": cfg or {}})()
        self.shutdown_event = type("Event", (), {"set": lambda _self: None})()
        self.requested = 0

    def request_shutdown(self):
        self.requested += 1


now = time.time()

# 1) 阈值来源优先级
os.environ.pop("WHALESONG_WEB_IDLE_SECONDS", None)
check("默认 6 小时", web_idle.idle_limit_seconds({}) == 6 * 3600)
check("场景配置 web_idle_hours", web_idle.idle_limit_seconds({"web_idle_hours": 2}) == 7200)
os.environ["WHALESONG_WEB_IDLE_SECONDS"] = "60"
check("环境变量优先", web_idle.idle_limit_seconds({"web_idle_hours": 2}) == 60.0)
os.environ["WHALESONG_WEB_IDLE_SECONDS"] = "0"
check("0 = 不自动退出", web_idle.idle_limit_seconds({}) == 0.0)
os.environ["WHALESONG_WEB_IDLE_SECONDS"] = "6"

# 2) tick：没超期不动；超期调 request_shutdown
idle_server = FakeServer(now - 2, now - 100)
check("刚 ping 过 -> 不退出", web_idle.tick(idle_server) is False and idle_server.requested == 0)
sleepy = FakeServer(now - 100, now - 200)
check("超期 -> 请求退出", web_idle.tick(sleepy) is True and sleepy.requested == 1)
check("_started_at 也能作起点",
      web_idle.tick(FakeServer(0, now - 100)) is True)
os.environ["WHALESONG_WEB_IDLE_SECONDS"] = "0"
check("阈值 0 -> 永不退出", web_idle.tick(FakeServer(0, 0)) is False)
os.environ.pop("WHALESONG_WEB_IDLE_SECONDS", None)

# 3) 页面 spawn 的 breakaway 标记存在（静态检查）
service = open(os.path.join(HERE, "serial_bridge", "web_service.py"),
               encoding="utf-8").read()
check("页面 spawn 尝试 CREATE_BREAKAWAY_FROM_JOB",
      "0x01000000" in service and "breakaway" in service)
check("breakaway 失败会回退原 flags",
      "except OSError as exc:" in service and "swallow(\"web_service.py:breakaway\"" in service)

print("=" * 70)
print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
for item in FAIL:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not FAIL else 1)
