# -*- coding: utf-8 -*-
"""端口历史：**按场景存** + 反向索引（15:20 第 1 件 / 16:15 确认的解析链地基）。

## 为什么之前是错的

第一版按**口号**存，而且 `scene` 全是 `"(临时)"`（临时调用把场景名写坏了），
于是根本回答不了"这个口最近归哪个场景"——第 ④ 步"排除法"就做不出来。

## 现在的结构

```json
{
  "scenes":  {"车底盘": {"port": "COM7", "location": "1-9", "vid_pid": "1A86:7523",
                          "ok_count": 3, "last_ok_at": 1794...}},
  "by_port": {"COM7": "车底盘", "COM11": "STC8G测试板"},
  "ports":   {"COM7": {"location": "1-9", "vid_pid": "1A86:7523", "last_ok_at": 1794...}}
}
```
- `scenes`：场景 → 它上次真正发成功的口（主键是场景名）
- `by_port`：反向索引，回答"某口最近归谁"
- `ports`：口号 → 位置/型号（给"同型号"与"位置"判断用）

解析链（`ports.resolve_port` 用）：
```
② 历史里这个场景的 port 还在           -> 用它
③ port 不在，但同 location 上有同型号   -> 用它
④ 同型号多台：排除"最近归别的场景"的    -> 只剩一个就用并说明
```
"""

import io
import json
import os
import time

NAME = "port-history.json"
MAX_PORTS = 40


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def _load(runtime_root):
    try:
        with io.open(_path(runtime_root), encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    # 兼容第一版（按口号存、scene 可能是 "(临时)"）
    if "scenes" not in data and "by_port" not in data:
        legacy = dict(data)
        data = {"scenes": {}, "by_port": {}, "ports": {}}
        for device, entry in legacy.items():
            if not isinstance(entry, dict):
                continue
            data["ports"][device] = {
                "location": entry.get("location") or "",
                "vid_pid": entry.get("vid_pid") or "",
                "last_ok_at": entry.get("last_ok_at") or 0,
            }
            scene = str(entry.get("scene") or "")
            if scene and scene != "(临时)":
                data["scenes"][scene] = {
                    "port": device,
                    "location": entry.get("location") or "",
                    "vid_pid": entry.get("vid_pid") or "",
                    "ok_count": 1,
                    "last_ok_at": entry.get("last_ok_at") or 0,
                }
                data["by_port"][device] = scene
    data.setdefault("scenes", {})
    data.setdefault("by_port", {})
    data.setdefault("ports", {})
    return data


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
    """记一次"成功用过"：同时更新 scenes / by_port / ports 三块。"""
    name = str(device or "").strip().upper()
    if not name:
        return None
    scene_name = str(scene or "").strip()
    if scene_name == "(临时)":
        scene_name = ""          # 临时调用不算"归属"
    data = _load(runtime_root)
    now = round(time.time(), 3)

    entry = data["ports"].get(name) or {}
    entry.update({
        "location": str(location or entry.get("location") or ""),
        "vid_pid": str(vid_pid or entry.get("vid_pid") or ""),
        "serial_number": str(serial_number or entry.get("serial_number") or ""),
        "last_ok_at": now,
    })
    data["ports"][name] = entry

    if scene_name:
        record = data["scenes"].get(scene_name) or {}
        record.update({
            "port": name,
            "location": entry["location"],
            "vid_pid": entry["vid_pid"],
            "ok_count": int(record.get("ok_count") or 0) + 1,
            "last_ok_at": now,
        })
        data["scenes"][scene_name] = record
        data["by_port"][name] = scene_name

    if len(data["ports"]) > MAX_PORTS:
        ordered = sorted(data["ports"].items(),
                         key=lambda kv: kv[1].get("last_ok_at") or 0, reverse=True)
        keep = dict(ordered[:MAX_PORTS])
        data["ports"] = keep
        data["by_port"] = {k: v for k, v in data["by_port"].items() if k in keep}
    _save(runtime_root, data)
    return data["scenes"].get(scene_name) or entry


def for_scene(runtime_root, scene):
    """这个场景上次用的那条（主键就是场景名）。"""
    record = _load(runtime_root)["scenes"].get(str(scene or ""))
    if not record:
        return None
    return {"device": record.get("port") or "",
            "location": record.get("location") or "",
            "vid_pid": record.get("vid_pid") or "",
            "ok_count": int(record.get("ok_count") or 0),
            "last_ok_at": record.get("last_ok_at") or 0}


def scene_of_port(runtime_root, device):
    """反向索引：这个口最近归哪个场景。"""
    return str(_load(runtime_root)["by_port"].get(str(device or "").strip().upper()) or "")


def location_for(runtime_root, device):
    entry = _load(runtime_root)["ports"].get(str(device or "").strip().upper()) or {}
    return str(entry.get("location") or "")


def port_entry(runtime_root, device):
    return _load(runtime_root)["ports"].get(str(device or "").strip().upper()) or {}


def scene_at_location(runtime_root, location):
    """这个位置上"最近用过的那个场景"（16:25：where 要顺带借用它的波特率/换行）。"""
    loc = str(location or "").strip()
    if not loc:
        return ""
    best_name, best_at = "", 0
    for name, record in (_load(runtime_root).get("scenes") or {}).items():
        if str(record.get("location") or "") != loc:
            continue
        at = float(record.get("last_ok_at") or 0)
        if at >= best_at:
            best_name, best_at = name, at
    return best_name
