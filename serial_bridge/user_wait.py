# -*- coding: utf-8 -*-
"""用户按下的「等待」：**AI 什么都不做**，等到倒计时结束或人来新指令。

## 为什么单独一个状态

之前只有"问口"时才等。用户提的是一般化的情况：
```
东西还没配好，但 AI 已经开始动了 -> 人点「等待」-> AI 停手，别在那儿瞎试
```
所以它不该绑在某个具体问题上，而是**工作区级的一个开关 + 截止时间**。

## 数据

`state/user-wait.json`
```json
{"created_at": 1794..., "seconds": 120, "until": 1794..., "note": "我在接线"}
```

AI 侧：任何工具调用前先看它；在等待中 -> `kind=user_waiting`（不是失败），
带 `seconds_left` 与"什么都不用做"的说明。
"""

import io
import json
import os
import time

NAME = "user-wait.json"
DEFAULT_SECONDS = 120


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def start(runtime_root, seconds=None, note=""):
    """开始等待；返回写入后的状态。"""
    total = int(seconds if seconds is not None else DEFAULT_SECONDS)
    total = max(5, min(3600, total))
    now = time.time()
    payload = {"created_at": round(now, 3), "seconds": total,
               "until": round(now + total, 3), "note": str(note or "")}
    try:
        os.makedirs(os.path.dirname(_path(runtime_root)), exist_ok=True)
        with io.open(_path(runtime_root), "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass
    return payload


def current(runtime_root):
    """读当前等待；已过期自动删掉并返回 None。"""
    path = _path(runtime_root)
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    left = float(payload.get("until") or 0) - time.time()
    if left <= 0:
        cancel(runtime_root)
        return None
    payload["seconds_left"] = int(round(left))
    return payload


def cancel(runtime_root):
    try:
        os.remove(_path(runtime_root))
        return True
    except OSError:
        return False
