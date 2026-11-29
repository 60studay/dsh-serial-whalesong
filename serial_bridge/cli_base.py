# -*- coding: utf-8 -*-
"""CLI 的公共底座：输出格式、路径解析、参数聚合。

为什么单独一个文件（1.19 拆 cli.py）
------------------------------------
`cli.py` 曾经一个文件 751 行，里面塞着"怎么打印 JSON"、"怎么找路径"、
"每个子命令的业务逻辑"、"argparse 定义"四层东西。拆的时候问题在于：
子命令分成两个文件之后，两边都要 `_ok()` 和 `_paths()`，
如果它们还留在 `cli.py`，`cli_web` / `cli_query` 就得反过来 import `cli`，
而 `cli` 又要 import 它们来填 dispatch 表 —— **循环 import**。

所以把这些"谁都要用、且不依赖业务"的东西放这里：
    BASE / default_log_root / _paths   路径规则（必须和 index.js 同一套）
    _emit / _ok / _fail                一行 JSON 的输出约定
    _scene / _coerce                   两个纯小工具
    Logger                             兼容 shim（真实现在 log.py）

`cli.py` 仍然 re-export 这些名字：`from serial_bridge.cli import _paths` 这类
外部引用（bridge.py、selfcheck_*.py、daemon.py）一个都不用改。
"""

import json
import io
import os
import sys

from .config import load_scene, read_json
from .swallow import swallow
from .errors import BridgeError

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Windows 控制台默认 GBK，输出中文会崩；强制 UTF-8。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception as exc:  swallow("cli_base.py:35", exc)


def _user_state_root():
    """用户可写的默认根（与 index.js 的 DEFAULT_LOG_ROOT 同一规则）。

    B（2026-11-29）：装在 Program Files / npm 全局（只读）时写不进插件目录，
    页面直接起不来。改成用户状态目录，环境变量仍然优先。
    """
    env = os.environ.get("SERIAL_BRIDGE_LOG_DIR")
    if env:
        return env
    home = os.path.expanduser("~")
    candidates = []
    if os.name == "nt":
        appdata = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        candidates.append(os.path.join(appdata, "dsh-whalesong"))
    else:
        xdg = os.environ.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
        candidates.append(os.path.join(xdg, "dsh-whalesong"))
    import tempfile
    candidates.append(os.path.join(tempfile.gettempdir(), "dsh-whalesong"))
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".writable")
            with io.open(probe, "w", encoding="utf-8") as handle:
                handle.write("1")
            os.unlink(probe)
            return path
        except OSError:
            continue
    return candidates[-1]


def default_log_root():
    """默认日志/状态目录。

    **必须和 index.js 的 DEFAULT_LOG_ROOT 是同一个值**，否则会出现
    "两份 state、控制权不同步"（Bug 3：网页点了[交给AI]，工具却还报 human）。
    """
    return _user_state_root()


def _paths():
    """解析运行目录。

    注意：**手动启动网页时没有插件注入的环境变量**，所以不能只靠 env。
    早期版本这里把 log_root 默认成插件目录下的 logs/，而插件进程用的是config里的路径，
    于是两边各写一份 state 文件——网页点了[交给AI]，serial_status 却还显示 human（Bug 3）。

    现在统一：env > config.json 的 log_root > 与 index.js 完全相同的默认值。
    默认值必须是"同一个表达式"，否则开源版把 log_root 留空后又会分裂。
    """
    common_path = os.path.join(BASE, "config.json")
    common = read_json(common_path, {}) or {}
    # 20:30：协议根可以是**多个**目录（用 ; 分隔）：
    #   protocols/ + 本地私有协议目录（不进 npm 包）
    # 顺序 = 优先顺序：前面的根里同名场景优先。
    _primary_root = (os.environ.get("SERIAL_BRIDGE_PROTO_DIR")
                     or common.get("protocol_root")
                     or os.path.join(BASE, "protocols"))
    _roots = []
    env_roots = os.environ.get("SERIAL_BRIDGE_PROTOCOL_ROOTS", "")
    if env_roots.strip():
        # G：POSIX 的 pathsep 是 ":"，但用户可能仍写 ";"（Windows 习惯），两种都认
        _roots = []
        for _chunk in env_roots.split(os.pathsep):
            _roots.extend(part for part in _chunk.split(";") if part.strip())
    else:
        _roots = [_primary_root]
        _dev = os.path.join(BASE, "_dev", "protocols")
        if os.path.isdir(_dev):
            _roots.append(_dev)      # 本地开发用的私有场景；打包已排除，别人机器上没有
    protocol_root = os.pathsep.join(_roots)
    log_root = (os.environ.get("SERIAL_BRIDGE_LOG_DIR")
                or common.get("log_root")
                or default_log_root())
    runtime_root = (os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
                    or common.get("runtime_root")
                    or os.path.join(log_root, ".runtime"))
    # 任务 1：io 层拿不到 paths，给它一个落盘根（没开 capture 时 record() 直接返回 0）
    try:
        from . import capture as _capture
        _capture.set_root(runtime_root)
    except Exception as exc:  swallow("cli_base.py:90", exc)
    return {
        "protocol_root": protocol_root,            # 以 ; 分隔的多个根
        "protocol_roots": _roots,
        "common_config": common_path,
        "log_root": log_root,
        "runtime_root": runtime_root,
    }


class Logger(object):
    """兼容旧引用：实现已移到 log.py（daemon 也要用，避免循环 import）。"""

    def __new__(cls, log_root, scene):
        from .log import Logger as _Logger
        return _Logger(log_root, scene)


def _emit(data):
    # S1：推断说明对成功/失败都要可见（统一在这里兜）
    if _PENDING_INFER and isinstance(data, dict):
        data = dict(data)
        note = _PENDING_INFER.get("note", "")
        scene = _PENDING_INFER.get("scene", "")
        if isinstance(data.get("data"), dict):
            data["data"] = dict(data["data"],
                                scene_source=_PENDING_INFER.get("source", ""),
                                note=note)
        if isinstance(data.get("error"), dict):
            data["error"] = dict(data["error"], inferred_scene=scene, note=note)
    if _PENDING_IDENTITY and isinstance(data, dict):
        data = dict(data)
        _src = str(_PENDING_IDENTITY.get("source") or "")
        _note = str(_PENDING_IDENTITY.get("note") or "")
        if isinstance(data.get("data"), dict):
            payload = dict(data["data"], identity_check=_PENDING_IDENTITY)
            # S5：port_source 写"识别来的"；note 别丢
            if _src in ("identity", "ident-cache"):
                payload["port_source"] = _src
            if _note and not payload.get("note"):
                payload["note"] = _note
            data["data"] = payload
        if isinstance(data.get("error"), dict):
            data["error"] = dict(data["error"], identity_check=_PENDING_IDENTITY)
    sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _guard_refuse(paths, action, by=""):
    """值守期间拒绝"收尾类"调用（关串口 / 关网页 / 停监视 / 停管家）。

    只有两种情况放行：调用方明确 `by="human"`（页面按钮 / 用户命令行），或值守已到期。
    `guard.refuse()` 返回的是带英文 why / should_do 的 BridgeError，直接抛。
    """
    if str(by or "").strip().lower() == "human":
        return
    from . import guard
    err = guard.refuse(paths["runtime_root"], action)
    if err is not None:
        raise err


def _guard_stop(paths, args, action):
    """给"带 action 的子命令"用的一行式值守检查（stop 才拦）。"""
    if str(getattr(args, "action", "") or "").strip() == "stop":
        _guard_refuse(paths, action, getattr(args, "by", ""))


def _guard_brief(paths):
    """值守中：每次工具返回都带一句"你现在该干什么"（用户/对面 23:20 的要求）。"""
    try:
        from . import guard
        return guard.brief(paths["runtime_root"])
    except Exception:
        return {"active": False}


def _ok(data):
    # 值守期间任何工具返回都附一段 guard（不依赖模型记性）
    try:
        brief = _guard_brief(_paths())
        if brief.get("active") and isinstance(data, dict):
            data = dict(data)
            data["guard"] = brief
    except Exception as exc:  swallow("cli_base.py:175", exc)
    _emit({"ok": True, "data": data})
    return 0


_PENDING_INFER = {}
_PENDING_IDENTITY = {}


def note_identity(info):
    """S4/S5：把"用前核对/身份识别"的结果合并到本次响应上（不许互相清掉）。"""
    data = dict(info or {})
    # 先写的 note（S5 的"按识别到的…"）优先；后来的只作为 check_note
    if data.get("note") and _PENDING_IDENTITY.get("note"):
        data["check_note"] = data.pop("note")
    # 只在"非空"时覆盖 —— 否则 S4 的空 note 会把 S5 的说明清成空串
    for key, value in data.items():
        if value in ("", None):
            continue
        _PENDING_IDENTITY[key] = value


def note_inferred(scene, note, source="inferred(only_usb_port+only_scene)"):
    """S1/S2：登记"本次场景是推断来的"，成功/失败响应里都要能看出来。"""
    _PENDING_INFER["scene"] = str(scene or "")
    _PENDING_INFER["note"] = str(note or "")
    _PENDING_INFER["source"] = str(source or "")


def _fail(error):
    payload = error.to_dict() if isinstance(error, BridgeError) else {
        "kind": "internal", "message": str(error)}
    if _PENDING_INFER and isinstance(payload, dict):
        payload = dict(payload)
        payload["inferred_scene"] = _PENDING_INFER.get("scene", "")
        payload["note"] = _PENDING_INFER.get("note", "")
    _emit({"ok": False, "error": payload})
    return 1


def _scene(paths, name):
    scene = load_scene(paths["common_config"], paths["protocol_root"], name)
    # 1.89：把"显示/发送编码"接进来（场景显式写了就听场景的）
    try:
        from .uiprefs import apply_encoding
        apply_encoding(paths, scene.cfg)
    except Exception as exc:  swallow("cli_base.py:222", exc)
    return scene


def _coerce(text):
    lowered = text.lower()
    if lowered in ("true", "yes", "on", "1"):
        return True
    if lowered in ("false", "no", "off", "0"):
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text
