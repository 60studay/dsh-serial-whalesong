# -*- coding: utf-8 -*-
"""端口别名：给"位置"起个人名（15:45 第 2 条）。

## 为什么

口号（COM7）是 Windows 插上才分的，**插拔会变**；人记的是"那根线"。
CH340 一批货还没有序列号 —— 同型号之间**除了 USB 位置没有别的身份**。
所以：位置当主键，人名/别名给人看和给人说。

```json
{"1-9": "示例设备线", "1-3.1": "示例板 调试线"}
```

- 页面显示 `示例设备线 · COM7(1-9)`
- `serial_send(where="示例设备线")` 直接用它（`where` **只收别名**，不收口号）

## 为什么不把口号也塞进 where

口号会变、别名是"人给它起的名字"。两种东西混进一个参数，以后又是一类"猜"的坑
（16:15 测试方明确要求：`where="COM7"` 要报错并提示改用 `com=`）。
"""

import io
import json
import os

NAME = "port-names.json"


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def load(runtime_root):
    """返回 {location: alias}。"""
    try:
        with io.open(_path(runtime_root), encoding="utf-8-sig") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if str(k).strip()}
    except (OSError, ValueError):
        pass
    return {}


def _save(runtime_root, data):
    path = _path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp%d" % os.getpid()
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass


def rename(runtime_root, location, alias):
    """给一个位置起名/改名；别名传空则删掉。"""
    data = load(runtime_root)
    loc = str(location or "").strip()
    if not loc:
        return None
    name = str(alias or "").strip()
    if name:
        data[loc] = name
    else:
        data.pop(loc, None)
    _save(runtime_root, data)
    return data


def name_of(runtime_root, location):
    return load(runtime_root).get(str(location or "").strip(), "")


def location_of(runtime_root, alias):
    """别名 → 位置。别名不存在返回空串（别拿它猜）。"""
    wanted = str(alias or "").strip()
    if not wanted:
        return ""
    for location, name in load(runtime_root).items():
        if name == wanted:
            return location
    return ""


def label(runtime_root, device, location=""):
    """显示用：`示例设备线 · COM7(1-9)`；没有别名就 `COM7(1-9)`。"""
    device = str(device or "").strip()
    loc = str(location or "").strip()
    alias = name_of(runtime_root, loc) if loc else ""
    tail = "%s(%s)" % (device, loc) if loc else device
    return ("%s · %s" % (alias, tail)) if alias else tail
