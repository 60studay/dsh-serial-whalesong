# -*- coding: utf-8 -*-
"""端口历史：**唯一一份"上次用哪个口"的记忆**（14:25 ① 的执行）。

## 为什么要有它

以前"上次用哪个口"散在两处：
```
state/<场景>.json 的 last_port / last_location   ← 场景自己记
ports.resolve_port 里的 _last_location 分支       ← 解析时再读一次
```
两边会分叉（`status` 认 COM11、`send` 认 COM10 就是这么来的），
而且 `.trash` 那种"只清了一处"的事故也是同一类问题。

现在只有 `state/port-history.json`：

```json
{
  "COM10": {"location": "1-4", "vid_pid": "1A86:7523", "scene": "车底盘", "last_ok_at": 1794...},
  "COM11": {"location": "1-3.1", "vid_pid": "1A86:7523", "scene": "默认", "last_ok_at": 1794...}
}
```

## 它怎么被用

`resolve_port` 的顺序（14:25 ① 定的）：
```
① 用户指定的 com（config / --com）     ← 最高优先，不变
② 历史：这个场景上次用的口还在吗？ → 同位置 → 同型号
③ 场景规则（match_location / vid_pid / match）
④ 只剩一个 USB 口
```
历史只是"② 的输入"，**不再作为独立的一层**参与判断。
"""

import io
import json
import os
import time

NAME = "port-history.json"
MAX_ENTRIES = 40


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def load(runtime_root):
    try:
        with io.open(_path(runtime_root), encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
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


def remember(runtime_root, device, scene="", location="", vid_pid="", serial_number=""):
    """记下"这个口刚刚成功用过"（场景名一并记，用于场景→口的历史）。"""
    name = str(device or "").strip().upper()
    if not name:
        return None
    data = load(runtime_root)
    entry = data.get(name) or {}
    entry.update({
        "location": str(location or entry.get("location") or ""),
        "vid_pid": str(vid_pid or entry.get("vid_pid") or ""),
        "serial_number": str(serial_number or entry.get("serial_number") or ""),
        "scene": str(scene or entry.get("scene") or ""),
        "last_ok_at": round(time.time(), 3),
    })
    data[name] = entry
    if len(data) > MAX_ENTRIES:
        # 只留最近的若干条，避免文件无限长
        ordered = sorted(data.items(), key=lambda kv: kv[1].get("last_ok_at") or 0, reverse=True)
        data = dict(ordered[:MAX_ENTRIES])
    _save(runtime_root, data)
    return entry


def for_scene(runtime_root, scene):
    """这个场景上次用的那条（最近一次）。没有就返回 None。"""
    wanted = str(scene or "")
    best = None
    for device, entry in load(runtime_root).items():
        if str(entry.get("scene") or "") != wanted:
            continue
        if best is None or (entry.get("last_ok_at") or 0) > (best[1].get("last_ok_at") or 0):
            best = (device, entry)
    if not best:
        return None
    device, entry = best
    return {"device": device, "location": entry.get("location") or "",
            "vid_pid": entry.get("vid_pid") or "",
            "last_ok_at": entry.get("last_ok_at") or 0}


def location_for(runtime_root, device):
    entry = load(runtime_root).get(str(device or "").strip().upper()) or {}
    return str(entry.get("location") or "")
