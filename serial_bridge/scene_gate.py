# -*- coding: utf-8 -*-
"""场景开关（A4 / 19:45 第三件的最小版）：**默认不开放，用到才开放**。

## 为什么

用户原话："在某轮对话中提到、或用户明确指示要用某个场景配置，才开放这个场景；
从未接触过的场景不予开放。"

理由很实在：场景是"设备知识包"，一个 workspace 从没碰过的设备，
列一堆场景只会干扰判断（而且我们的测试场景曾经也在里面）。
所以默认只给"端口直连"，场景按需开放。

## 状态放哪

`<runtime_root>/state/scene-gate.json`：

```json
{"enabled": ["HC-05 配对"], "updated_at": 1731...}
```

**workspace 级**（跟 runtime_root 走），不是全局，也不是进程内。
测试方原话是"跟着 workspace/会话走"，这里取 workspace 这一层。

## 怎么开放

- 显式：`bridge.py scene-enable --scene X`，或页面上下拉里点一下
- 隐式：`serial_info(scene=X)`（读这个场景的协议档案 = 表示要用它）
- 关闭：`bridge.py scene-enable --scene X --off`
"""

import io
import json
import os
import time

NAME = "scene-gate.json"


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def _load(runtime_root):
    try:
        with io.open(_path(runtime_root), encoding="utf-8-sig") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"enabled": []}


def _save(runtime_root, data):
    path = _path(runtime_root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data["updated_at"] = round(time.time(), 3)
    tmp = path + ".tmp%d" % os.getpid()
    with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.01)


def _seed_if_new(runtime_root):
    """第一次用时：把这个 workspace **已经用过**的场景自动算作"接触过"。

    依据是 `state/<场景>.json` 存在（真的发过/切过控制权）。
    从没用过的场景仍然不开放 —— 那正是这条规矩要挡的。
    """
    path = _path(runtime_root)
    if os.path.isfile(path):
        return
    state_dir = os.path.join(runtime_root, "state")
    names = []
    if os.path.isdir(state_dir):
        for name in os.listdir(state_dir):
            if not name.endswith(".json"):
                continue
            if name.endswith(".web.json") or name.startswith("session-"):
                continue
            names.append(name[: -len(".json")])
    _save(runtime_root, {"enabled": sorted(set(names)), "seeded": True})


def enabled(runtime_root):
    _seed_if_new(runtime_root)
    return list(_load(runtime_root).get("enabled") or [])


def is_enabled(runtime_root, scene):
    return str(scene or "") in enabled(runtime_root)


def enable(runtime_root, scene, on=True):
    name = str(scene or "").strip()
    if not name:
        return False
    data = _load(runtime_root)
    names = [n for n in (data.get("enabled") or []) if n != name]
    if on:
        names.append(name)
    data["enabled"] = names
    _save(runtime_root, data)
    return True


def require(runtime_root, scene):
    """没开放就抛一个**教人怎么开放**的错误。"""
    from .errors import BridgeError
    name = str(scene or "").strip()
    if not name or is_enabled(runtime_root, name):
        return
    raise BridgeError(
        "scene_not_enabled",
        "场景配置「%s」本轮没开放。" % name,
        hint=[
            "要用它：说一句「用 %s 场景」（或 serial_send(scene=\"%s\") 前先 scene-enable）" % (name, name),
            "不想用场景也可以直连：serial_send(com=\"COM7\", baud=115200, command=\"AT\")",
        ],
    )
