# -*- coding: utf-8 -*-
"""按**物理口**存状态（L1 步骤 2）：`state/ports/<COM>.json`。

## 为什么

以前三份记录各说各的：

```
state/<场景>.json        ← 场景自己的 port / override_com / 控制权
state/session-<COM>.json ← --hold 会话
locks/<COM>.lock         ← 谁在写
```

同一块板子被两个场景盯着时，"控制权现在归谁"就出现两份答案。
这一步把它们收成**一份以物理口为键**的记录。

## 文件长这样

```json
{
  "device": "COM10",
  "scene": "蓝牙AT",            // 最近一次用它的场景
  "state": "human",             // 控制权（按口算）
  "changed_by": "human-explicit",
  "control_until": null,
  "since": 1731...,
  "last_reason": "manual",
  "location": "1-4",
  "updated_at": 1731...
}
```

## 迁移（只做一次）

启动时若还没迁移过（没有 `state/ports/.migrated`）：
1. 把整个 `state/` 备份成 `state.bak-<时间戳>`（**先备份再动**）
2. 扫旧的按场景文件，按 `port` / `override_com` 合成 `state/ports/<COM>.json`
3. 写 `.migrated` 标记，之后不再扫

**旧文件不删**（用户设置在里面），只是**不再写**它 —— 读的时候新文件优先。
"""

import json
import os
import shutil
import time

MARKER = ".migrated"


def _safe(device):
    return "".join(ch if ch.isalnum() else "-" for ch in str(device or "")) or "port"


def ports_dir(runtime_root):
    return os.path.join(runtime_root, "state", "ports")


def path_for(runtime_root, device):
    return os.path.join(ports_dir(runtime_root), "%s.json" % _safe(device))


def _atomic_write(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            time.sleep(0.01)
    try:
        os.remove(tmp)
    except OSError:
        pass


def read(runtime_root, device):
    try:
        with open(path_for(runtime_root, device), encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def patch(runtime_root, device, **fields):
    """合并写。返回合并后的完整记录。"""
    if not str(device or "").strip():
        return {}
    current = read(runtime_root, device)
    current.setdefault("device", str(device).upper())
    current.update({key: value for key, value in fields.items() if value is not None})
    current["updated_at"] = round(time.time(), 3)
    _atomic_write(path_for(runtime_root, device), current)
    return current


def all_ports(runtime_root):
    """{口号: 记录}"""
    out = {}
    directory = ports_dir(runtime_root)
    if not os.path.isdir(directory):
        return out
    for name in os.listdir(directory):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("device"):
            out[data["device"]] = data
    return out


def ensure_migrated(runtime_root, backup=True):
    """一次性迁移。返回 {"migrated": bool, "ports": n, "backup": path|""}。"""
    marker = os.path.join(ports_dir(runtime_root), MARKER)
    if os.path.isfile(marker):
        return {"migrated": False, "ports": len(all_ports(runtime_root)), "backup": ""}

    state_dir = os.path.join(runtime_root, "state")
    if not os.path.isdir(state_dir):
        os.makedirs(ports_dir(runtime_root), exist_ok=True)
        _atomic_write(marker, {"at": round(time.time(), 3), "ports": 0})
        return {"migrated": True, "ports": 0, "backup": ""}

    backup_path = ""
    if backup:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_path = os.path.join(runtime_root, "state.bak-%s" % stamp)
        try:
            shutil.copytree(state_dir, backup_path)
        except OSError:
            backup_path = ""

    merged = {}
    for name in os.listdir(state_dir):
        if not name.endswith(".json") or name.endswith(".web.json"):
            continue
        try:
            with open(os.path.join(state_dir, name), encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        device = str(data.get("port") or data.get("override_com") or "").strip().upper()
        if not device:
            continue
        record = merged.setdefault(device, {"device": device})
        record["scene"] = str(data.get("scene") or os.path.splitext(name)[0])
        # 控制权以"有明确 changed_by 的那份"为准，避免把默认 AI 盖掉别人的 human
        if data.get("changed_by") and str(data.get("changed_by")) != "init":
            record["state"] = data.get("state")
            record["changed_by"] = data.get("changed_by")
            record["control_until"] = data.get("control_until")
            record["since"] = data.get("since")
        if data.get("override_baud"):
            record["override_baud"] = data.get("override_baud")

    for device, record in merged.items():
        record.setdefault("state", "ai")
        record["migrated_at"] = round(time.time(), 3)
        _atomic_write(path_for(runtime_root, device), record)
    _atomic_write(marker, {"at": round(time.time(), 3), "ports": len(merged),
                           "backup": backup_path})
    return {"migrated": True, "ports": len(merged), "backup": backup_path}
