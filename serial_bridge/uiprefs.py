# -*- coding: utf-8 -*-
"""UI 偏好：设置页里那些"用户自己选"的开关（目前只有一个：自动打开网页）。

三条规矩，改之前先看懂：

① **单写者**。只有设置页的 POST（`prefs --set`）会写这个文件；工具层、网页、CLI
   一律只读。以前 state 文件两边各写一份，吃完 Bug 3 的亏，这里从第一天就定死。

② **原子写**。临时文件 + os.replace()。Python 侧任何时刻读到的要么是旧值、
   要么是新值，不会读到半个 JSON。

③ **别写进 config.json**。那是 git 跟踪的文件，每动一次开关就弄脏工作区，
   而两个 AI 共用一个仓库。放 `<runtime_root>/ui-prefs.json`（`.runtime/` 已 ignore）。

位置由 `cli._paths()` 的 runtime_root 决定：env > config.json > `<log_root>/.runtime`。
"""

import json
import os

from .errors import BridgeError

PREFS_NAME = "ui-prefs.json"

# 未知键直接报错，不静默吞掉：拼错了要立刻看得见（bili-watch 吃过静默丢 patch 的亏）。
# 默认 **开**（用户 2026-11-09 决定）：用串口就顺手把网页带上，看得见发生了什么。
# 想要安静的人可以在设置页关掉；关过之后这个文件里就是 False，永远优先于默认值。
DEFAULTS = {"auto_open_browser": True, "human_hold_seconds": 3,
            "session_keep_ms": 3000,
            "text_encoding": "auto",
            # 数据处理流水线模式（G0，2026-11-16）：legacy 是退路，processed 才省 token
            "pipeline_mode": "processed",
            # 原始字节落盘（任务 1）：默认关，开了才有 capture/ 目录
            "capture_enabled": False,
            # 趋势缓冲（任务 9 接线）：默认关；开着时每条收发顺手 push 数值字段
            "trend_enabled": False,
            # S4（用前核对）：发送前探一次指纹；可关
            "send_check_fingerprint": True,
            # 命令面板（B2，2026-11-18 08:25）：输入框聚焦时弹出命令列表；默认开，可关
            "cmdpalette_enabled": True,
            # P1（对面 01:20）：常驻监听，默认关（开了才会占口听）
            "listen_enabled": False,
            # 保留策略（对面 20:20 / 用户 20:35）：数字，单位见 serial_bridge/retention.py
            "retention_capture_max_mb": 100, "retention_window_days": 7,
            "retention_window_max": 500, "retention_trend_days": 30,
            "retention_history_days": 180, "retention_history_max_mb": 20,
              "scene_switch_take_control": True,
            # H10：AI 工具面（页面设置改这里；插件启动时读取）
            "tool_profile": "core", "tool_checked": []}
_BOOL_KEYS = frozenset(["auto_open_browser", "capture_enabled", "trend_enabled",
                        "cmdpalette_enabled", "listen_enabled"])
# 1.89：显示/发送的字符集。只认这三档（GB18030 归在 gbk 名下）
_CHOICE_KEYS = {"text_encoding": ("auto", "utf-8", "gbk"),
                "pipeline_mode": ("legacy", "processed"),
                "tool_profile": ("core", "full", "custom")}
# 场景级覆盖：`pipeline_mode.<场景名>`，白名单里放不下（场景名是用户建的），按前缀认
_SCENE_PREFIXES = ("pipeline_mode.",)
# 保留策略（对面 20:20 / 用户 20:35）：六个数字键，单位和默认值见 retention.DEFAULTS
_RETENTION_KEYS = frozenset(["retention_capture_max_mb", "retention_window_days",
                             "retention_window_max", "retention_trend_days",
                             "retention_history_days", "retention_history_max_mb"])
_INT_KEYS = frozenset(["human_hold_seconds", "session_keep_ms"]) | _RETENTION_KEYS
# 1.49：整数键的范围（越界明确报错，不静默夹紧 —— 用户要的是"能填数字"，不是"猜"
_INT_RANGES = {"human_hold_seconds": (1, 120)}


def delete_prefs(paths, keys):
    """删掉若干键（14:40 第 ① 条：清场景覆盖）。

    为什么不能用 write_prefs：它是**合并**语义，pop 掉的键会被磁盘旧值补回来。
    这里直接读原始 JSON、删键、原子写回。
    """
    drop = [str(k) for k in (keys or []) if str(k)]
    if not drop:
        return 0
    path = prefs_path(paths)
    try:
        with open(path, "r", encoding="utf-8-sig") as fp:
            data = json.load(fp)
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    removed = 0
    for key in drop:
        if key in data:
            data.pop(key, None)
            removed += 1
    if removed:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    return removed


def prefs_path(paths):
    """偏好文件绝对路径。目录不存在也没关系，写的时候会建。"""
    return os.path.join(paths["runtime_root"], PREFS_NAME)


def read_prefs(paths):
    """读偏好。文件没写过 / 坏了 / 不是对象，一律回默认值，不抛异常。

    为什么要容错：这是 UI 的开关，读失败不该让整个 `serial_web` 报错——
    退化成默认值总比"网页起不来"好。
    """
    data = dict(DEFAULTS)
    path = prefs_path(paths)
    try:
        with open(path, "r", encoding="utf-8-sig") as fp:
            raw = json.load(fp)
    except (IOError, OSError):
        return data
    except ValueError:
        # 半个文件 / 手改坏了：忽略内容，回默认
        return data
    if not isinstance(raw, dict):
        return data
    for key in DEFAULTS:
        if key not in raw:
            continue
        if key in _CHOICE_KEYS:
            value = str(raw[key] or "").strip().lower()
            if value in _CHOICE_KEYS[key]:
                data[key] = value
            continue
        if key in _INT_KEYS:
            # 1.49：整数键不能走 bool 解析（否则 5 会被读成 True）
            low, high = _INT_RANGES.get(key, (0, 10 ** 6))
            try:
                number = int(str(raw[key]).strip())
            except (TypeError, ValueError):
                continue                    # 文件里是脏值 → 保持默认
            if low <= number <= high:
                data[key] = number
            continue
        data[key] = _as_bool(raw[key], DEFAULTS[key])
    # H10：勾选列表（字符串数组）
    if isinstance(raw.get("tool_checked"), list):
        data["tool_checked"] = [str(item) for item in raw["tool_checked"] if str(item).strip()]
    # 场景级覆盖（pipeline_mode.<场景>）：值必须是三档之一，否则忽略
    for key, value in raw.items():
        text = str(key or "")
        if not text.startswith(_SCENE_PREFIXES):
            continue
        picked = str(value or "").strip().lower()
        if picked in _CHOICE_KEYS["pipeline_mode"]:
            data[text] = picked
    return data


def write_prefs(paths, patch):
    """把 patch 合并进偏好文件并原子落盘，返回合并后的完整值。

    只接受白名单键，且值必须是 bool（或 "true"/"false"/1/0）。别的键直接抛
    `config` 错误——让设置页能把原因显示出来，而不是存了个没人认识的字段。
    """
    if not isinstance(patch, dict) or not patch:
        raise BridgeError("config", "没给要改的字段。",
                          hint=["用 --set auto_open_browser=true 这种形式"])
    unknown = [key for key in patch
               if key not in DEFAULTS and not str(key).startswith(_SCENE_PREFIXES)]
    if unknown:
        raise BridgeError(
            "config",
            "不认识的偏好项：%s" % "、".join(sorted(unknown)),
            hint=["可用的键：%s" % "、".join(sorted(DEFAULTS))],
        )

    merged = read_prefs(paths)
    for key, value in patch.items():
        if key in _CHOICE_KEYS:
            picked = str(value or "").strip().lower()
            if picked not in _CHOICE_KEYS[key]:
                raise BridgeError(
                    "config",
                    "%s 只能是 %s，收到 %r" % (key, " / ".join(_CHOICE_KEYS[key]), value),
                    hint=["例如 --set text_encoding=gbk"],
                )
            merged[key] = picked
            continue
        if str(key).startswith(_SCENE_PREFIXES):
            picked = str(value or "").strip().lower()
            if picked not in _CHOICE_KEYS["pipeline_mode"]:
                raise BridgeError(
                    "config",
                    "%s 只能是 %s，收到 %r"
                    % (key, " / ".join(_CHOICE_KEYS["pipeline_mode"]), value),
                    hint=["例如 --scene 示例设备 --mode processed"],
                )
            merged[key] = picked
            continue
        if key == "tool_checked":
            # H10：字符串数组（页面勾选的工具名）
            if not isinstance(value, (list, tuple)):
                raise BridgeError("config", "tool_checked 只能是工具名数组",
                                  hint=['例如 --set tool_checked=["serial_send","serial_read"]'])
            merged[key] = [str(item).strip() for item in value if str(item).strip()]
            continue
        if key in _INT_KEYS:
            merged[key] = _coerce_int(key, value)
            continue
        parsed = _coerce_bool(value)
        if parsed is None:
            # 写的时候不猜：认不出来的值直接报错，别让用户以为"设好了"
            raise BridgeError(
                "config",
                "%s 只接受 true / false，收到：%r" % (key, value),
                hint=["例如 --set %s=true" % key],
            )
        merged[key] = parsed

    # H10：工具面镜像给 host（JS 侧不直接读 ui-prefs，单写者规矩照旧）
    if "tool_profile" in merged or "tool_checked" in merged:
        try:
            state_dir = os.path.join(paths["runtime_root"], "state")
            os.makedirs(state_dir, exist_ok=True)
            mirror_path = os.path.join(state_dir, "tool-profile.json")
            mtmp = mirror_path + ".tmp"
            with open(mtmp, "w", encoding="utf-8", newline="\n") as fp:
                json.dump({"profile": merged.get("tool_profile") or "core",
                           "checked": merged.get("tool_checked") or []}, fp, ensure_ascii=False)
            os.replace(mtmp, mirror_path)
        except OSError:
            pass

    path = prefs_path(paths)
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fp:
        json.dump(merged, fp, ensure_ascii=False, indent=2, sort_keys=True)
        fp.write("\n")
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp, path)
    return merged


def _as_bool(value, fallback):
    """读文件时用：认不出来就用 fallback，不猜（文件可能被手改坏）。"""
    parsed = _coerce_bool(value)
    return bool(fallback) if parsed is None else parsed


def _coerce_bool(value):
    """把值收敛成 bool；认不出来返回 None（写的时候要报错，不能静默吞）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "on", "1"):
            return True
        if lowered in ("false", "no", "off", "0"):
            return False
    return None


def _coerce_int(key, value):
    """整数偏好：必须是数字且在范围内。

    1.49：以前所有键都走 `_coerce_bool`，于是 `--set human_hold_seconds=2`
    被当成"只能 true/false"拒掉 —— "可config"是假的。越界要**明确报错**，
    不做静默夹紧：用户填 999 就该看见"允许 5~120"。
    """
    low, high = _INT_RANGES.get(key, (0, 10 ** 6))
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise BridgeError(
            "config",
            "%s 只接受整数（%d~%d），收到：%r" % (key, low, high, value),
            hint=["例如 --set %s=10" % key],
        )
    if number < low or number > high:
        raise BridgeError(
            "config",
            "%s 允许 %d~%d，收到 %d" % (key, low, high, number),
            hint=["倒计时太短会来不及点[人类接管]；太长则 AI 干等"],
        )
    return number


def apply_encoding(paths, cfg):
    """把偏好里的编码写进场景config（1.89）。

    优先级：场景 config.json 里**显式写了** `encoding` 就听它的（设备知识），
    否则用用户在设置里选的（`ui-prefs.json` 的 `text_encoding`，默认 auto）。
    """
    if not isinstance(cfg, dict):
        return cfg
    if str(cfg.get("encoding") or "").strip():
        return cfg
    cfg["encoding"] = read_prefs(paths).get("text_encoding", "auto")
    return cfg
