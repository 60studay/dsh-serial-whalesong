# -*- coding: utf-8 -*-
"""自家残留（1.91）：认出"是我们自己占着口"，只清**死掉的**，活的复用。

## 为什么不能一把梭

占用者可能是：
1. 别的程序（串口助手 / 烧录工具）—— **一律不许动**，烧录工具被杀可能砖机
2. 我们自己的**活会话**（`send --hold`、管家、页面监视模式）—— **复用**，杀掉就是杀正在干的活
3. 我们自己的**残留**（崩了/被杀了一半、没有锁文件也没心跳）—— 可以清

判据只有一条硬的：**命令行里必须出现本插件的绝对路径**。
按 `serial_bridge` 这种名字匹配，会误杀别的工程目录里的同名脚本（对面 12:55 的坑 1）。

## 怎么判断"活的"

- 有 `<runtime_root>/locks/<口号>.lock` 且里面 `pid` 对得上 → 活的（正在收发）
- 是 `<runtime_root>/state/*.web.json` 里登记的实例、进程还在 → 活的（页面/监视）
- 上述都不满足 → 认为残留

## 边界

`clean_stale()` **只 terminate，不 kill 树**；调用方拿不到"清干净"就如实报占用，
不会反复重试（对面 12:55 的坑 3：杀完端口未必立刻释放，重开要退避）。
"""

import json
import os
import subprocess
import time

# 只认这几个脚本名（都在本插件里）
_OWN_SCRIPTS = ("bridge.py", "serial_bridge", "web_service", "daemon")
PS_QUERY = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
            "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")


def _processes():
    """[(pid, cmdline)]。查不到就返回空列表，绝不抛。"""
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_QUERY],
                              capture_output=True, text=True, encoding="utf-8", timeout=20)
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        out = []
        for item in data:
            try:
                out.append((int(item.get("ProcessId")), str(item.get("CommandLine") or "")))
            except (TypeError, ValueError):
                continue
        return out
    except Exception:
        return []


def own_processes(plugin_root):
    """命令行里带**本插件绝对路径**的那些 python 进程。"""
    root = os.path.normcase(os.path.abspath(plugin_root))
    found = []
    for pid, cmdline in _processes():
        line = os.path.normcase(cmdline)
        if root in line and any(name in line for name in _OWN_SCRIPTS):
            found.append((pid, cmdline))
    return found


def _alive_holders(runtime_root):
    """活着的自家持有者：{pid: 为什么算活的}。"""
    alive = {}
    lock_dir = os.path.join(runtime_root, "locks")
    if os.path.isdir(lock_dir):
        for name in os.listdir(lock_dir):
            if not name.endswith(".lock"):
                continue
            try:
                with open(os.path.join(lock_dir, name), encoding="utf-8") as handle:
                    payload = json.load(handle)
                pid = int(payload.get("pid") or 0)
                age = time.time() - float(payload.get("ts") or 0)
                if pid and age < 120:            # 锁还在、且是最近写的 → 活的
                    alive[pid] = {"why": "正在持锁收发", "scene": ""}
            except Exception:
                continue
    state_dir = os.path.join(runtime_root, "state")
    if os.path.isdir(state_dir):
        # 1.99：`send --hold` 走的是 session，**既不写锁也不是页面实例**，
        # 以前完全识别不到 → 报错只会说"其他程序"。
        for name in os.listdir(state_dir):
            if not (name.startswith("session-") and name.endswith(".json")):
                continue
            try:
                with open(os.path.join(state_dir, name), encoding="utf-8-sig") as handle:
                    payload = json.load(handle)
                pid = int(payload.get("pid") or 0)
                if pid:
                    alive.setdefault(pid, {
                        "why": "CLI 的 --hold 会话",
                        "scene": "",
                        "how_to_close": "等它 idle 超时，或关掉那个终端",
                    })
            except Exception:
                continue
    if os.path.isdir(state_dir):
        for name in os.listdir(state_dir):
            if not name.endswith(".web.json"):
                continue
            try:
                with open(os.path.join(state_dir, name), encoding="utf-8") as handle:
                    payload = json.load(handle)
                pid = int(payload.get("pid") or 0)
                if pid:
                    alive.setdefault(pid, {"why": "页面实例",
                                           "scene": str(payload.get("scene") or "")})
            except Exception:
                continue
    return alive


def inspect(plugin_root, runtime_root):
    """返回 {"alive": [...], "stale": [...]}；只读，不改任何东西。"""
    alive_map = _alive_holders(runtime_root)
    alive, stale = [], []
    seen = set()
    for pid, cmdline in own_processes(plugin_root):
        seen.add(pid)
        if pid == os.getpid():
            continue
        meta = alive_map.get(pid) or ""
        if isinstance(meta, dict):
            why, scene = meta.get("why", ""), meta.get("scene", "")
            how = meta.get("how_to_close", "")
        else:
            why, scene, how = meta, "", ""
        item = {"pid": pid, "why": why, "scene": scene, "how_to_close": how,
                "cmd": cmdline[:120]}
        (alive if item["why"] else stale).append(item)
    # 1.99 补漏：session / 页面实例登记过的 pid，即使命令行里没有本插件绝对路径
    # （用户可能用相对路径 `bridge.py send --hold` 起会话），也**算自家**。
    # 依据是"我们自己写的登记文件"，比命令行更可靠。
    for pid, meta in alive_map.items():
        if pid in seen or pid == os.getpid():
            continue
        if not isinstance(meta, dict):
            continue
        alive.append({"pid": pid, "why": meta.get("why") or "自家会话",
                      "scene": meta.get("scene") or "",
                      "how_to_close": meta.get("how_to_close") or "",
                      "cmd": ""})
    return {"alive": alive, "stale": stale}


def clean_stale(plugin_root, runtime_root):
    """清掉**没有心跳**的自家进程。返回 (killed, kept)。

    `kept` 是活着的（调用方应当去复用，而不是杀）。
    """
    report = inspect(plugin_root, runtime_root)
    killed = []
    for item in report["stale"]:
        try:
            subprocess.run(["taskkill", "/PID", str(item["pid"]), "/F"],
                           capture_output=True, timeout=10)
            killed.append(item["pid"])
        except Exception:
            continue
    return killed, [item["pid"] for item in report["alive"]]


def describe_holders(info):
    """把 inspect() 的结果说成人话（1.91-B：报错文案要带 pid + 场景）。

    普通用户不会去翻 `serial_status` 认 pid —— 所以"被占用"必须自己说清楚：
    是我们自己的页面/会话，还是外部程序。
    """
    alive = (info or {}).get("alive") or []
    if not alive:
        return ""
    parts = []
    for item in alive:
        why = item.get("why") or "在用"
        scene = item.get("scene") or ""
        piece = "pid %s %s" % (item.get("pid"), why)
        if scene:
            piece += "「%s」" % scene
        how = item.get("how_to_close") or ""
        if how:
            piece += "（%s）" % how
        parts.append(piece)
    return "占用者属于本插件：" + "、".join(parts)
