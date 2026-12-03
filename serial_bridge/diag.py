# -*- coding: utf-8 -*-
"""发送失败时的**诊断与提示**（从 cli.py 拆出来，1.106）。

## 为什么独立

`cli.py` 涨到 852 行（硬上限 800），而增长几乎全在"失败时怎么跟人说清楚"这一段：
占用者是谁、设备是不是搬到别的 USB 口了、本机还有哪些同型号口。
这些东西**和命令解析无关**，抽出来既让 cli.py 回到线内，也让它们能单独测。

## 三个入口

- `explain_port_busy(exc, paths)`：把"被占用"补成人话（自家页面/会话 vs 外部程序）
- `diagnose_moved_device(cfg, device)`：设备没回话时，只读探活同型号其它口；
  在别处应答就抛 `location_changed_maybe`
- `explain_no_response(exc, resolved, cfg)`：补"本机还有同型号口 + 位置"的提示

三条都**只加提示、不改控制流** —— 调用方决定要不要重试或放弃。
"""

import io
import json
import os
import time

from .swallow import swallow
from .errors import BridgeError

PLUGIN_ROOT = None      # 由调用方设置（cli 里设一次），用于 selfclean 判"是不是自己人"


def explain_port_busy(exc, paths, plugin_root=None):
    """把"被占用"说清楚：占用者是谁、怎么关。失败静默（提示不是主流程）。"""
    try:
        from . import selfclean
        root = plugin_root or PLUGIN_ROOT
        said = selfclean.describe_holders(
            selfclean.inspect(root, paths["runtime_root"]))
        if said:
            exc.hint = list(exc.hint or []) + [said + ". Close that page/session, or wait for it to release."]
    except Exception as exc:  swallow("diag.py:39", exc)
    return exc


def diagnose_moved_device(cfg, device):
    """设备没回话 → 看看它是不是搬到别的 USB 口去了。

    只读探活：对**同型号的其它口**发一次 `V`（不改任何config、不写日志）。
    找到了就抛 `location_changed_maybe`，报出"它现在在哪个口、哪个位置"。
    """
    from .ports import same_model_with_locations
    from . import io as _io

    wanted_loc = str(cfg.get("match_location") or cfg.get("_last_location") or "")
    if not wanted_loc:
        return
    moved = []
    for item in same_model_with_locations(device):
        probe_cfg = dict(cfg)
        probe_cfg["com"] = item["device"]
        probe_cfg["_override_com"] = item["device"]
        probe_cfg["timeout_read_ms"] = 250
        probe_cfg["wait_first_byte_ms"] = 500
        try:
            got = _io.transact(probe_cfg, item["device"], "V")
        except BridgeError:
            continue
        except Exception:
            continue
        if (got.get("rx_text") or "").strip():
            moved.append((item, got["rx_text"].strip()))
    if not moved:
        return
    item, reply = moved[0]
    loc = str(item.get("location") or "")
    raise BridgeError(
        "location_changed_maybe",
        "这块设备现在在 %s（USB 位置 %s），config里写的是 %s —— 看起来是换了个 USB 口。"
        % (item["device"], loc, wanted_loc),
        hint=[
            "它在那里回了：%r" % reply[:40],
            "把场景 config.json 的 match_location 改成 %s" % (loc or "（该口无位置信息）"),
            "或者清空 match_location，让它在下次成功收发时重新学",
        ],
    )


def explain_no_response(exc, resolved, cfg, *words):
    """设备不回话时：本机同型号口 + **设备知识里常用的波特率**（来自 packs，不硬编码）。"""
    """设备不回话时，把"本机还有哪些同型号口、各自在哪个位置"补进提示。"""
    # ② AT 没反应 → 很可能这块设备根本没有 AT 指令集（别让人继续试下去）
    try:
        command = str((cfg or {}).get("_command") or "").strip().upper()
        if command.startswith("AT"):
            exc.hint = list(exc.hint or []) + [
                "这块设备对 AT 没反应，很可能**不是 AT 固件设备**（HC-05/ESP 之类才有 AT）。",
                "别继续试 AT，先用 serial_probe(com=\"%s\", iKnowTheRisk=true) 认一下是什么设备。"
                % str((resolved or {}).get("device") or "COMx"),
            ]
    except Exception as exc:  swallow("diag.py:99", exc)

    # ① 波特率：从 packs 查"这类设备常用多少"，并给一条可直接执行的调用
    try:
        from . import packs
        device = str((resolved or {}).get("device") or "")
        current_baud = int((cfg or {}).get("baud") or 0)
        values, note = packs.baud_candidates(*[w for w in words if w], device)
        others = [v for v in values if v and v != current_baud]
        if others:
            exc.hint = list(exc.hint or []) + [
                "设备可能在别的波特率（%s）：%s" % ("/".join(str(v) for v in others), note or "见 packs"),
                "直接试：%s" % packs.direct_call(device, others[0]),
            ]
    except Exception as exc:  swallow("diag.py:114", exc)

    # 扩展坞提示（19:45）：location 形如 `1-3.1` = 挂在 HUB 上；枚举不稳时建议直插
    try:
        loc = str((resolved or {}).get("location") or "")
        if "." in loc:
            exc.hint = list(exc.hint or []) + [
                "这个口在扩展坞/HUB 上（USB 位置 %s）：若枚举不稳、掉字节，先直插主板 USB 口" % loc]
    except Exception as exc:  swallow("diag.py:123", exc)

    try:
        from .ports import same_model_with_locations, same_model_ports
        device = str((resolved or {}).get("device") or "")
        others = same_model_with_locations(device) or same_model_ports(device)
        if not others:
            return exc
        names = "、".join(
            "%s%s" % (item["device"],
                      "（位置 %s）" % item["location"] if item.get("location") else "")
            for item in others)
        exc.hint = list(exc.hint or []) + [
            "本机还有同型号口 %s；如果这块设备不在 %s，"
            "用 serial_list 看场景落到哪个口，或 --com %s 指定"
            % (names, device, others[0]["device"])
        ]
    except Exception as exc:  swallow("diag.py:141", exc)
    return exc


def explain_garbage(text, resolved, cfg, scene_name=""):
    """收到"非文本"字节时提醒：很可能波特率不对（20:45，用户实测的乱码）。

    判据：非空白字符里可打印 ASCII 占比 < 75% → 判为乱码。
    返回提示列表（空列表 = 这段回包像正常文本）。
    """
    body = text or ""
    sample = [ch for ch in body if not ch.isspace()]
    if not sample:
        return []
    printable = sum(1 for ch in sample if " " <= ch <= "~")
    if printable / float(len(sample)) >= 0.75:
        return []
    device = str((resolved or {}).get("device") or "")
    current = int((cfg or {}).get("baud") or 0)
    hints = ["the reply looks like garbage/binary (first bytes are not text) - **the baud rate is probably wrong** (now %d)" % current]
    try:
        from . import packs
        values, note = packs.baud_candidates(scene_name or "", device)
        others = [v for v in values if v and v != current]
        if others:
            hints.append("this device usually runs at %s: %s" % ("/".join(str(v) for v in others), note or "see packs"))
        hints.append("if unsure, probe once: serial_probe(com=\"%s\", iKnowTheRisk=true)" % device)
    except Exception as exc:  swallow("diag.py:169", exc)
    return hints


REASON_TEXT = {
    "tool": "一次工具调用",
    "cli": "命令行的一次发送",
    "watch": "定时发送",
    "web": "网页监视",
    "forward": "网页转发",
    "hold": "一条 hold 会话（保持串口打开）",
    "probe": "一次设备探测",
    "loopback": "一次环回测试",
    "other": "另一个操作",
}


def _free_usb_port(device, runtime_root):
    """找一个**当前空闲**的 USB 口，用来说"或改用 COM11"。找不到就返回空串。"""
    try:
        from .ports import scan_ports
        from . import registry
        busy = set()
        try:
            for item in registry.PortRegistry({"runtime_root": runtime_root}).snapshot().values():
                if not isinstance(item, dict):
                    continue      # B16：快照里混了字符串/list
                busy.add(str(item.get("device") or "").upper())
        except Exception as exc:  swallow("diag.py:196", exc)
        for item in scan_ports():
            name = str(item.get("device") or "").upper()
            if name == str(device or "").upper():
                continue
            if not str(item.get("vid_pid") or "").strip():
                continue      # 优先真 USB 口，别推蓝牙虚拟串口
            if name in busy:
                continue
            return name
    except Exception as exc:  swallow("diag.py:207", exc)
    return ""


def _is_ours(pid, runtime_root=""):
    """这个 pid 是不是"我们自己人"：本进程，或本插件的一个页面实例。"""
    try:
        if int(pid) == os.getpid():
            return "本进程"
    except (TypeError, ValueError):
        return ""
    try:
        state_dir = os.path.join(runtime_root, "state")
        for name in os.listdir(state_dir):
            if not name.endswith(".web.json"):
                continue
            try:
                with io.open(os.path.join(state_dir, name), encoding="utf-8-sig") as handle:
                    info = json.load(handle)
            except (OSError, ValueError):
                continue
            if int(info.get("pid") or 0) == int(pid):
                return "本插件的页面实例"
    except Exception as exc:  swallow("diag.py:231", exc)
    return ""


def busy_report(device, runtime_root, holder=None, elapsed=0.0, extra_hints=None):
    """占口报错要**说清四件事**（L1 步骤 3 / 设计文档 G3）。

    返回 (message, hints)：谁占的、占用用途、占了多久、怎么办（三条，能直接执行）。
    """
    holder = holder or {}
    scene = str(holder.get("scene") or "").strip()
    reason = str(holder.get("reason") or "").strip()
    pid = holder.get("pid")
    since = float(holder.get("since") or 0)
    if since and not elapsed:
        elapsed = max(0.0, time.time() - since)

    use = REASON_TEXT.get(reason, REASON_TEXT["other"])
    if scene and pid:
        who = "「%s」的%s（pid %s）" % (scene, use, pid)
    elif pid and _is_ours(pid, runtime_root):
        # 13:25：自家占的不能说成"外部程序"，否则用户会去关别人的程序
        who = "%s（pid %s）" % (_is_ours(pid, runtime_root), pid)
    elif pid and reason in ("other", ""):
        # N11：owner 文件是我们自己写的（有 kind/pid），那它就是本插件的另一个进程
        who = "同插件的另一个进程（pid %s）" % pid
    elif pid:
        who = "pid %s 的%s" % (pid, use)
    elif scene:
        who = "「%s」的%s" % (scene, use)
    else:
        # B74-③：认不出 pid 时别一口咬定"外部程序"，也常是自家补采/页面握着的
        who = "其他程序（也可能是本插件的补采/页面）"

    message = "%s 正被%s占用（已 %.1f 秒）" % (device, who, elapsed)

    hints = []
    if reason in ("watch", "web", "forward"):
        hints.append("wait for it to finish (a timed send in the page takes ~0.5s per round)")
        hints.append("or turn off that page's timed send / watch mode")
    elif reason in ("hold", "cli", "tool"):
        hints.append("wait for it to finish (one send takes a few hundred ms)")
        hints.append("or close that session: serial_close releases a --hold session")
    else:
        hints.append("wait for it to finish, or close the program using this port")
        hints.append("if it is a crash leftover, clear the lock file and retry")

    for extra in (extra_hints or []):
        if extra and extra not in hints:
            hints.append(extra)

    other = _free_usb_port(device, runtime_root)
    if other:
        hints.append("or switch to %s (currently free)" % other)
    else:
        hints.append("no other free USB port on this machine right now; wait for it to be released")
    return message, hints
