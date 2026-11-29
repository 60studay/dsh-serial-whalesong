# -*- coding: utf-8 -*-
"""场景开关（A4 / 19:45 第三件的最小版）：**默认不开放，用到才开放**。

## 为什么

用户原话："在某轮对话中提到、或用户明确指示要用某个场景config，才开放这个场景；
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
from .swallow import swallow
import json
import os
import time

NAME = "scene-gate.json"
# 23:40 组 2：「默认」这个场景（原「直连调试」）**新装就启用**，
# 它是"手上没设备知识时的兜底"，不该还要用户先去勾一下。其它示例仍默认关。
DEFAULT_SCENE = "默认"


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


def _migrate(runtime_root):
    """一次性迁移：`seeded: true` 的旧文件把 enabled 清空。

    早先版本把"已用过的场景"自动当成接触过 —— 一个全新 workspace 里
    `state/` 有文件就会全开，开关等于没用（测试方 19:40 抓到的正是这个）。
    现在默认 **一个都不启用**，只保留用户显式勾过的。
    """
    data = _load(runtime_root)
    if not data.get("seeded"):
        return
    # 迁移：老文件里的 explicit 并回 enabled（只保留一个列表）
    explicit = [n for n in (data.get("explicit") or []) if n]
    data.pop("seeded", None)
    data.pop("explicit", None)
    data["enabled"] = explicit
    _save(runtime_root, data)



def _scene_exists(runtime_root, name):
    """这个场景在协议根下真的存在吗（B33：不要从 runtime_root 推场景根）。

    B 之后默认 runtime_root 在用户目录（LOCALAPPDATA/dsh-whalesong/.runtime），
    再按 dirname(dirname()) 推就得到用户目录 —— 那里没有 protocols/，会把真场景全判"不存在"。
    """
    try:
        from .cli_base import _paths
        roots = str(_paths().get("protocol_root") or "").split(os.pathsep)
        for root in roots:
            if not root.strip():
                continue
            if os.path.isfile(os.path.join(root, name, "config.json")):
                return True
            if os.path.isdir(os.path.join(root, name)):
                return True
    except Exception:
        return True          # 判断不了就当存在（宁可不删）
    return False

def enabled(runtime_root):
    _migrate(runtime_root)
    data = _load(runtime_root)
    names = [str(n) for n in (data.get("enabled") or []) if str(n)]
    # 12:50：`.trash` 之类的管理目录不是场景，别让它出现在启用列表里
    cleaned = [n for n in names if not n.startswith(".")]
    if cleaned != names:
        data["enabled"] = cleaned
        _save(runtime_root, data)
    names = cleaned
    # B4：目录已经不存在的"幽灵场景"清掉（并回写，别每次刷新又冒出来）
    alive = [name for name in names if _scene_exists(runtime_root, name)]
    if alive != names:
        data["enabled"] = alive
        _save(runtime_root, data)
        names = alive
    if DEFAULT_SCENE not in names:
        names.insert(0, DEFAULT_SCENE)     # 兜底场景永远在
    return names


def is_enabled(runtime_root, scene):
    return str(scene or "") in enabled(runtime_root)


def enable(runtime_root, scene, on=True, reason="user"):
    name = str(scene or "").strip()
    if not name:
        return False
    # `.trash` 这类管理目录不是场景（2026-11-15 现场事故：它被"开放"过一次，
    # 之后每次叫醒都去 ensure_page(".trash")，一个接一个地弹页面、把 COM7 占满）
    if name.startswith("."):
        return False
    data = _load(runtime_root)
    _migrate(runtime_root)
    data = _load(runtime_root)
    names = [n for n in (data.get("enabled") or []) if n != name]
    data.pop("explicit", None)      # 13:00：只保留 enabled 一个列表
    by = dict(data.get("enabled_by") or {})
    if on:
        names.append(name)
        by[name] = str(reason or "user")
    else:
        by.pop(name, None)
    data["enabled"] = names
    data["enabled_by"] = by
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
        "场景「%s」本轮没开放。" % name,
        hint=[
            "一条命令就能开：python bridge.py scene-enable --scene \"%s\"" % name,
            "或者在网页侧栏「场景配置」里勾上它",
            "不想用场景也可以直连：serial_send(com=\"COM7\", baud=115200, command=\"AT\")",
        ],
    )


PROTECTED_ORIGIN = ("user",)     # 21:10：用户自己建的场景，批量操作不许动


def _origin_of(runtime_root, scene):
    """场景来源（user/sample）；读不到就当 user，宁可不删。"""
    try:
        import os
        import json
        root = str(runtime_root or "")
        for base in ("protocols", "_dev/protocols"):
            path = os.path.join(root, "..", base, scene, "config.json")
            path = os.path.normpath(path)
            if os.path.isfile(path):
                cfg = json.load(io.open(path, encoding="utf-8-sig"))
                return str(cfg.get("origin") or "user")
    except Exception as exc:  swallow("scene_gate.py:165", exc)
    return "user"


def set_enabled(runtime_root, names):
    """页面多选一次提交：整份替换（并记成用户显式选择）。

    管理目录（`.trash` 之类）一律过滤掉：它们不是场景，放进来会引发
    "每次叫醒都去开一个 .trash 页面"的连锁（2026-11-15 现场事故）。
    """
    keep = [str(n).strip() for n in (names or [])
            if str(n).strip() and not str(n).strip().startswith(".")]
    # 21:10（对面复核：示例设备被连带禁了）——origin=user 的场景是用户自己的，
    # 批量替换时**必须保留**（已经在启用列表里的那些），否则一次提交就把主场景关掉。
    before = set(enabled(runtime_root))
    # P1-a：用户取消勾选要作数（以前这里把 origin=user 的场景强行加回来，
    # 于是"取消勾选 -> 刷新又勾上"）。只有"提交为空"时才保护 user 场景，
    # 避免一次误操作把所有场景都关掉。
    if not keep:
        keep = [scene for scene in before
                if _origin_of(runtime_root, scene) in PROTECTED_ORIGIN]
    data = _load(runtime_root)
    data.pop("seeded", None)
    data.pop("explicit", None)
    data["enabled"] = sorted(set(keep))
    data["enabled_by"] = {n: "user" for n in data["enabled"]}
    _save(runtime_root, data)
    return data["enabled"]


def order(runtime_root):
    """显示顺序（20:40）。只影响显示，不影响解析/门禁。"""
    return [str(n) for n in (_load(runtime_root).get("order") or [])]


def set_order(runtime_root, names):
    data = _load(runtime_root)
    data["order"] = [str(n).strip() for n in (names or []) if str(n).strip()]
    _save(runtime_root, data)
    return data["order"]


def sort_scenes(runtime_root, items, key="name"):
    """按 order 排：order 里有的按它排前面，其余按名字。

    已启用在前、未启用在后（测试方 20:40 的判据 + 我建议的排法）。
    """
    seq = {name: index for index, name in enumerate(order(runtime_root))}
    enabled = set(enabled_names := [str(n) for n in (_load(runtime_root).get("enabled") or [])])
    def sort_key(item):
        name = str(item.get(key) if isinstance(item, dict) else item or "")
        return (0 if name in enabled else 1, seq.get(name, 10 ** 6), name)
    return sorted(items, key=sort_key)
