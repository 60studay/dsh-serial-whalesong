# -*- coding: utf-8 -*-
"""把"发给网页/会话"这几条转发路径从 cli.py 拆出来（2026-11-10）。

为什么拆：`cli.py` 长到 710 行，破了 700 行硬上限（结构体检会红）。
这几条路径的共同点是"**本进程不碰串口**，只把命令交给别处的持有者"：
  · `_forward_to_web`   交给同场景网页（页面开着时）
  · `_forward_to_daemon` 交给管家（管家持口时）
  · `_ensure_session` / `_session_http` / `_session_alive` 交给 hold 会话
  · `_warn_page_not_seeing` 提醒"页面开着但没显示"
它们和"真正打开串口发送"是两类事，分开放反而更好找。
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from .cli_base import BASE
from . import io as serial_io
from .errors import BridgeError
from . import session as session_mod
from .state import _safe_name


def _forward_to_web(paths, scene_name, command, actor, com="", baud=0):
    """网页在跑时，把命令交给它发（Bug 8）。

    返回网页的 JSON 结果；网页没跑/不可达时返回 None，调用方回退到直接开串口。
    这样"网页开着 → 双方都看得见"，"网页没开 → 照常能用"。
    """
    inst = os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % _safe_name(scene_name))
    try:
        with open(inst, encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return None
    url = str(info.get("url") or "").rstrip("/")
    if not url:
        return None
    payload = json.dumps({
        "text": command,
        "mode": "text",
        "actor": actor,
        "source": "ai" if actor == "ai" else "web",
        # 1.45：`--com/--baud` 是**这一次调用**的覆盖，转发给页面时也必须带过去，
        # 否则实例拿着场景重新解析 → 双 CH340 时歧义 → 命令明明有口却发不出去。
        "com": com or "",
        "baud": int(baud or 0),
    }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url + "/send", data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # 4xx 也带 JSON 错误体（比如 control_blocked），要原样传出去
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return None
    except Exception:
        return None


def _warn_page_not_seeing(paths, scene_name):
    """网页记录在、但连不上时，明确告诉调用方"这条不会出现在页面上"。"""
    inst = os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % _safe_name(scene_name))
    if not os.path.exists(inst):
        return
    try:
        with open(inst, encoding="utf-8") as handle:
            url = str(json.load(handle).get("url") or "").rstrip("/")
    except (OSError, ValueError):
        return
    if not url:
        return
    print("[提示] 场景「%s」的网页实例（%s）连不上：这条命令只在日志里，"
          "**页面上不会显示**。想让它上页面，先重开网页："
          "python bridge.py webctl --action open --scene %s"
          % (scene_name, url, scene_name), file=sys.stderr)


def _session_http(url, path, payload=None, timeout=20):
    import urllib.request
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url + path, data=data,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _session_alive(url):
    try:
        return bool(_session_http(url, "/ping", None, timeout=3).get("ok"))
    except Exception:
        return False


def _ensure_session(paths, com, baud, idle=60.0, scene_name=""):
    """拿到（必要时拉起）这个口上的会话进程，返回它的 url。"""
    info = session_mod.read_session(paths, com)
    url = str((info or {}).get("url") or "")
    if url and _session_alive(url):
        return url
    if info:
        session_mod.clear_session(paths, com)
    import subprocess
    env = dict(os.environ)
    env["SERIAL_BRIDGE_RUNTIME_DIR"] = paths["runtime_root"]
    env["SERIAL_BRIDGE_LOG_DIR"] = paths["log_root"]
    env["SERIAL_BRIDGE_PROTO_DIR"] = paths["protocol_root"]
    # 1.52：让会话知道自己该把帧投给哪个网页（没有网页就不设，会话不打扰任何人）
    try:
        inst = os.path.join(paths["runtime_root"], "state",
                            "%s.web.json" % session_mod._safe(scene_name))
        if os.path.exists(inst):
            with open(inst, encoding="utf-8") as handle:
                env["WB_FRAME_URL"] = str(json.load(handle).get("url") or "")
    except Exception:
        pass
    flags = 0
    if os.name == "nt":
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP + CREATE_NO_WINDOW（1.51）
        flags = 0x00000008 | 0x00000200 | 0x08000000
    subprocess.Popen(
        [sys.executable, "-m", "serial_bridge.session",
         "--com", com, "--baud", str(baud), "--idle", str(idle)],
        cwd=BASE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags)
    deadline = time.time() + 10
    while time.time() < deadline:
        info = session_mod.read_session(paths, com)
        url = str((info or {}).get("url") or "")
        if url and _session_alive(url):
            return url
        time.sleep(0.15)
    raise BridgeError("port_busy", "会话进程没起来（%s）。" % com,
                      hint=["口是否被别的程序占着", "再试一次；或先 serial_close 清掉旧会话"])


def send_with_release_wait(cfg, device, command, retry_busy=False):
    """页面刚关掉时，Windows 要 1~2 秒才释放句柄 —— 这里**短重试**并如实报等待（22:20）。

    只在 `port_busy` 时重试，最多 2 秒（每 200ms 一次）。不做无限重试，
    也不静默：等到就告诉调用方"等了 X 秒"，等不到就把原错误抛出去。
    """
    waited = 0.0
    step = 0.2
    while True:
        try:
            result = serial_io.transact(cfg, device, command)
            if waited:
                result = dict(result)
                result["release_wait_s"] = round(waited, 1)
            return result
        except BridgeError as exc:
            # 只在"调用方确认过这个口刚被一个已退出的页面实例占着"时才重试；
            # 否则一次 port_busy 会被反复重试 + 反复探测，实测能拖到 60 秒以上。
            if exc.kind != "port_busy" or not retry_busy or waited >= 2.0:
                raise
            time.sleep(step)
            waited += step


def auto_baud_send(paths, scene, cfg, args, actor, resolved_device):
    """自动波特率（1.48）：扫一遍档位，返回"哪档有回应 + 回了什么 + 证据"。

    以前这段在 cli.py 里（那时 852 行破限），搬出来纯为结构。
    命中判据按**可读性**：像文本就算命中，噪声不算 —— 否则
    "先回 ERR CMD 再吐 $P,0,0,0" 这类设备永远判不中（22:20 修的）。
    """
    import time as _time

    from . import cli_base
    from . import io as serial_io
    from .errors import BridgeError
    from .ports import BAUD_CHOICES
    from . import push as push_mod

    tried, hit = [], None
    for baud in BAUD_CHOICES:
        cfg_try = dict(cfg)
        cfg_try["baud"] = int(baud)
        cfg_try["wait_first_byte_ms"] = 400
        cfg_try["timeout_read_ms"] = 200
        got = ""
        result = None
        for attempt in (1, 2):
            try:
                result = serial_io.transact(cfg_try, resolved_device, args.command)
            except BridgeError as exc:
                if attempt == 2:
                    tried.append({"baud": baud, "kind": exc.kind})
                result = None
                continue
            got = (result.get("rx_text") or "").strip()
            try:
                from .probe_novel import _is_noise
                noise = _is_noise(got)
            except Exception:
                noise = False
            if got and not noise:
                break
            got = ""
            _time.sleep(0.2)
        if got:
            try:
                from .probe_novel import _hit_pattern, _readability
                evidence = {"pattern": _hit_pattern(got),
                            "printable": round(_readability(got), 2)}
            except Exception:
                evidence = {}
            hit = {"baud": baud, "response": got,
                   "rx_hex": (result or {}).get("rx_hex") or "",
                   "evidence": evidence}
            break
        tried.append({"baud": baud, "kind": "no_valid_response"})
    if not hit:
        raise BridgeError("no_response", "所有波特率都没有回应：%s"
                          % ", ".join(str(item["baud"]) for item in tried),
                          hint=["确认设备已上电、TX/RX 没接反",
                                "有些模块要求先按 KEY 进 AT 模式"])
    push_mod.push_frame(paths, scene.name, args.command, hit["response"],
                        push_mod.push_source(actor), resolved_device)
    return cli_base._ok({
        "scene": scene.name, "command": args.command,
        "port": resolved_device, "port_source": "auto-baud",
        "baud": hit["baud"], "response": hit["response"],
        "response_hex": hit["rx_hex"], "bytes": len(hit["response"]),
        "empty": False, "tried": tried,
        "evidence": hit.get("evidence") or {},
        "note": "自动波特率：%d 有回应（试了 %d 档，证据见 evidence）"
                % (hit["baud"], len(tried)),
    })


def send_with_retry_once(cfg, device, command, retry_once=False, dangerous=False,
                         retry_busy=False):
    """发一条；`retry_once=true` 且回包为空/是噪声时**只重发一次**（10:30 第 5 件）。

    默认关闭：重发在某些设备上会执行两遍（例如"重启"），所以必须显式要。
    危险命令一律不重发，并且在返回里说明为什么不重发。
    """
    result = serial_io.transact(cfg, device, command)
    if not retry_once:
        return result

    text = (result.get("rx_text") or "").strip()
    retry_needed = not text
    if text:
        try:
            from .probe_novel import _is_noise
            retry_needed = _is_noise(text)
        except Exception:
            retry_needed = False
    if not retry_needed:
        return result
    if dangerous:
        result = dict(result)
        result["retry_note"] = "首条回包不干净，但这是危险命令 —— **没有重发**"
        return result

    retry = send_with_release_wait(cfg, device, command, retry_busy=False)
    retry = dict(retry)
    retry["retry_note"] = "首条为空或污染，已重发一次"
    retry["retry_first"] = {"bytes": result.get("bytes") or 0, "hex": (result.get("rx_hex") or "")[:80]}
    return retry


SEND_BUDGET_S = 3.0


def send_with_budget(cfg, device, command, budget_s=None, retry_once=False,
                     dangerous=False, retry_busy=False):
    """一次发送的**总预算**（14:25 ③）：默认 3 秒，超了立刻报 `deadline_exceeded`。

    以前三条重试策略各自 sleep（等释放 2s + 打开重试 3×0.25s + 显式重发），
    叠起来总耗时不可预测（实测被拖到 60 秒，用户以为插件卡死）。
    现在：一个 deadline 贯穿"等释放/打开/重发"，每一步都看剩余时间；
    超时文案写清卡在哪一步。
    """
    budget = float(budget_s if budget_s is not None else SEND_BUDGET_S)
    deadline = time.time() + budget
    local_cfg = dict(cfg or {})
    local_cfg["_deadline"] = deadline

    def _fail(step, exc=None):
        from .errors import BridgeError
        return BridgeError(
            "deadline_exceeded",
            "发送超时（%.1f 秒预算用完）：卡在 %s。" % (budget, step),
            hint=["口可能被别的程序长期占着",
                  "或设备没上电/接线不对",
                  "可以直接 serial_status 看占用者是谁"],
            detail=(str(exc) if exc else "") + " step=%s" % step,
        )

    try:
        result = send_with_release_wait(local_cfg, device, command,
                                       retry_busy=retry_busy)
    except Exception as exc:
        kind = getattr(exc, "kind", "")
        if time.time() >= deadline and kind != "port_busy":
            raise _fail("等待串口可用", exc)
        raise

    if not retry_once:
        return result

    text = (result.get("rx_text") or "").strip()
    need_retry = not text
    if text:
        try:
            from .probe_novel import _is_noise
            need_retry = _is_noise(text)
        except Exception:
            need_retry = False
    if not need_retry:
        return result
    if dangerous:
        result = dict(result)
        result["retry_note"] = "首条回包不干净，但这是危险命令 —— 没有重发"
        return result
    if time.time() >= deadline:
        result = dict(result)
        result["retry_note"] = "首条回包不干净，但 3 秒预算已经用完 —— 没有重发"
        return result

    retry = send_with_release_wait(local_cfg, device, command, retry_busy=False)
    retry = dict(retry)
    retry["retry_note"] = "首条为空或污染，已重发一次"
    retry["retry_first"] = {"bytes": result.get("bytes") or 0,
                            "hex": (result.get("rx_hex") or "")[:80]}
    return retry
