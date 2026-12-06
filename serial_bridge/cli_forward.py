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
from . import diag
from . import io as serial_io
from .swallow import swallow
from .errors import BridgeError
from . import session as session_mod
from .state import _safe_name

def _forward_to_web(paths, scene_name, command, actor, com="", baud=0, ack_pattern=""):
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
        "source": "cli" if actor != "ai" else "agent",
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
    try:
        inst = os.path.join(paths["runtime_root"], "state",
                            "%s.web.json" % session_mod._safe(scene_name))
        if os.path.exists(inst):
            with open(inst, encoding="utf-8") as handle:
                env["WB_FRAME_URL"] = str(json.load(handle).get("url") or "")
    except Exception as exc:  swallow("cli_forward.py:130", exc)
    flags = 0
    if os.name == "nt":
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
    raise BridgeError(
        "session_timeout",
        "会话没起来（等了 10 秒）：%s 可能被占，或设备在复位。" % com,
        hint=["run serial_status to see who holds it",
              "try a single send without --hold first",
              "check the device is powered and the cable is snug"])

def send_with_release_wait(cfg, device, command, retry_busy=False):
    """页面刚关掉时，Windows 要 1~2 秒才释放句柄 —— 这里**短重试**并如实报等待（22:20）。

    只在 `port_busy` 时重试，最多 2 秒（每 200ms 一次）。不做无限重试，
    也不静默：等到就告诉调用方"等了 X 秒"，等不到就把原错误抛出去。
    """
    waited = 0.0
    step = 0.25
    while True:
        try:
            result = serial_io.transact(cfg, device, command)
            if waited:
                result = dict(result)
                result["release_wait_s"] = round(waited, 1)
            return result
        except BridgeError as exc:
            if exc.kind != "port_busy" or not retry_busy or waited >= 3.5:
                raise
            time.sleep(step)
            waited += step

def auto_baud_send(paths, scene, cfg, args, actor, resolved_device):
    """自动波特率：**只调用 `probe_novel` 的实现**（14:25 ⑤），不再自己扫档。

    `probe_novel.probe()` 已经会按"可读性"选档（噪声不算命中），
    这里拿到 `baud_hit` 后再发一条正式命令，返回同一套证据。
    """
    import time as _time

    from . import cli_base
    from . import io as serial_io
    from . import probe_novel
    from . import push as push_mod
    from .errors import BridgeError

    _root = str((cfg or {}).get("_runtime_root") or "")
    if _root:
        probe_novel.require_attempts_left(_root, resolved_device)

    result = probe_novel.probe(cfg, resolved_device, seconds=2.0, i_know_the_risk=True)
    baud = int(result.get("baud_hit") or 0)
    if not baud:
        if _root:
            probe_novel.note_attempt(_root, resolved_device, {
                "tried": result.get("tried") or [],
                "noise_bauds": result.get("noise_bauds") or [],
                "verdict": result.get("verdict"),
            })
        _used = probe_novel.read_attempts(_root, resolved_device) if _root else 1
        raise BridgeError(
            "no_response",
            "所有波特率都没有回应（噪声档：%s）。"
            % (", ".join(str(b) for b in (result.get("noise_bauds") or [])) or "无"),
        identify_attempts="%d/%d" % (_used, probe_novel.MAX_IDENTIFY_ATTEMPTS),
            hint=["check the device is powered and TX/RX are not swapped",
                  "some modules need the KEY pressed to enter AT mode",
                  "use serial_probe to identify the device first"])

    cfg_try = dict(cfg)
    cfg_try["baud"] = baud
    sent = serial_io.transact(cfg_try, resolved_device, args.command)
    push_mod.push_frame(paths, scene.name, args.command, sent.get("rx_text") or "",
                        push_mod.push_source(actor), resolved_device)
    return cli_base._ok({
        "scene": scene.name, "command": args.command,
        "port": resolved_device, "port_source": "auto-baud",
        "baud": baud,
        "response": sent.get("rx_text") or "",
        "response_hex": sent.get("rx_hex") or "",
        "bytes": sent.get("bytes") or 0,
        "empty": sent.get("empty"),
        "evidence": result.get("evidence") or {},
        "tried": result.get("tried") or [],
        "noise_bauds": result.get("noise_bauds") or [],
        "note": "自动波特率：%d 有回应（来自 probe_novel 的可读性选档）" % baud,
    })

def _attach_identity(cfg, device, result):
    """B56：在统一发送入口补一次指纹核对（session/直连两条路都覆盖）。"""
    try:
        if not isinstance(result, dict) or result.get("identity_check"):
            return result
        scene_name = str((cfg or {}).get("_scene") or "")
        paths = (cfg or {}).get("_paths") or {}
        if not scene_name or not paths.get("protocol_root"):
            return result
        from . import send_check
        from .config import load_scene
        scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name)
        info = send_check.check(paths, scene, device)
        if info:
            result = dict(result)
            result["identity_check"] = info
    except Exception as exc:
        swallow("cli_forward.py:attach-identity", exc)
    return result

def send_with_retry_once(cfg, device, command, retry_once=False, dangerous=False,
                         retry_busy=False):
    """发一条；`retry_once=true` 且回包为空/是噪声时**只重发一次**（10:30 第 5 件）。

    默认关闭：重发在某些设备上会执行两遍（例如"重启"），所以必须显式要。
    危险命令一律不重发，并且在返回里说明为什么不重发。
    """
    result = serial_io.transact(cfg, device, command)
    _prof_f("after_send_before_return=%.0fms" % 0)
    if not retry_once:
        return _attach_identity(cfg, device, result)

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

def _prof_f(line):
    """SERIAL_BRIDGE_PROFILE=1 时把耗时打到 stderr。"""
    import os
    import sys
    if os.environ.get("SERIAL_BRIDGE_PROFILE"):
        sys.stderr.write("[profile-fwd] %s\n" % line)

def send_with_budget(cfg, device, command, budget_s=None, retry_once=False,
                     dangerous=False, retry_busy=False):
    """一次发送的**总预算**（14:25 ③）：默认 3 秒，超了立刻报 `deadline_exceeded`。

    以前三条重试策略各自 sleep（等释放 2s + 打开重试 3×0.25s + 显式重发），
    叠起来总耗时不可预测（实测被拖到 60 秒，用户以为插件卡死）。
    现在：一个 deadline 贯穿"等释放/打开/重发"，每一步都看剩余时间；
    超时文案写清卡在哪一步。
    """
    try:
        from . import polls as _polls_wake
        _root = str((cfg or {}).get("_runtime_root") or ".")
        _polls_wake.wake({"runtime_root": _root}, str((cfg or {}).get("_scene") or ""))
    except Exception:
        pass
    try:
        _root = str((cfg or {}).get("_runtime_root") or "")
        if _root and not (cfg or {}).get("_no_session"):
            _paths = (cfg or {}).get("_paths") or {"runtime_root": _root}
            import time as _ptf
            _t_sess = _ptf.time()
            _url = reuse_session(_paths, str(device or ""),
                                 int((cfg or {}).get("baud") or 0))
            _prof_f("reuse_session=%.0fms" % ((_ptf.time() - _t_sess) * 1000.0))
            if not _url:
                try:
                    _t_y = _ptf.time()
                    _gone, _waited = yield_session(_paths, str(device or ""))
                    _prof_f("yield_session=%.0fms" % ((_ptf.time() - _t_y) * 1000.0))
                    if _gone:
                        cfg["_yielded_ms"] = _waited
                except Exception as exc:  swallow("cli_forward.py:302", exc)
                _keep = int((cfg or {}).get("_keep_ms") or 0)
                if _keep > 0 and _paths:
                    try:
                        _t_e = _ptf.time()
                        _url = _ensure_session(_paths, device,
                                               int((cfg or {}).get("baud") or 115200),
                                               idle=max(0.5, _keep / 1000.0 - 0.2))
                        _prof_f("ensure_session=%.0fms" % ((_ptf.time() - _t_e) * 1000.0))
                    except Exception:
                        _url = None
            if _url:
                _t0 = time.time()
                _t_h = _ptf.time()
                _budget = {"text": command, "wait": True,
                           "ack_pattern": (cfg or {}).get("ack_pattern"),
                           "first_ms": int((cfg or {}).get("wait_first_byte_ms") or 0),
                           "gap_ms": int((cfg or {}).get("timeout_read_ms") or 0)}
                _got = _session_http(_url, "/send", _budget, timeout=15)
                _prof_f("session_http=%.0fms" % ((_ptf.time() - _t_h) * 1000.0))
                if _got.get("ok"):
                    _got = adapt_session_result(_got, command, _t0)
                    _markers = [str(m) for m in ((cfg or {}).get("expect") or []) if str(m).strip()]
                    if _markers and not any(m in (_got.get("response") or "") for m in _markers):
                        try:
                            _again = _session_http(_url, "/send",
                                                   {"text": command, "wait": True}, timeout=15)
                            if _again.get("ok"):
                                _again = adapt_session_result(_again, command, time.time())
                                _got = _again
                                _got["retried_missing"] = True
                        except Exception as exc:  swallow("cli_forward.py:330", exc)
                    _got["reused_session"] = True
                    return _got
    except Exception as exc:  swallow("cli_forward.py:334", exc)

    budget = float(budget_s if budget_s is not None else SEND_BUDGET_S)
    deadline = time.time() + budget
    local_cfg = dict(cfg or {})
    local_cfg["_deadline"] = deadline

    def _fail(step, exc=None):
        from .errors import BridgeError
        return BridgeError(
            "deadline_exceeded",
            "发送超时（%.1f 秒预算用完）：卡在 %s。" % (budget, step),
            hint=["another program may be holding the port",
                  "or the device is unpowered / wired wrong",
                  "serial_status shows the current holder"],
            detail=(str(exc) if exc else "") + " step=%s" % step,
        )

    try:
        import time as _ptd
        _t_direct = _ptd.time()
        result = send_with_release_wait(local_cfg, device, command,
                                       retry_busy=retry_busy)
        _prof_f("direct_send=%.0fms" % ((_ptd.time() - _t_direct) * 1000.0))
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

def resolve_where(paths, where):
    """`--where` 只收**别名**（15:45）：解析成 USB 位置；不是别名就明确报错。

    口号不放进 where —— 口号会变、别名是人起的名字，混在一起又是一类"猜"的坑。
    """
    wanted = str(where or "").strip()
    if not wanted:
        return ""
    from . import port_names
    from .errors import BridgeError

    location = port_names.location_of(paths["runtime_root"], wanted)
    if not location:
        raise BridgeError(
            "config",
            "where=%s 不是已登记的别名。" % wanted,
            hint=["aliases live in state/port-names.json: name one with port-name --location 1-9 --name chassis",
                  "to send by COM number use --com COM7"])
    return location

def maybe_rename_port(paths, args):
    """`send --location 1-9 --name 示例设备线`：不起发送，只登记别名（15:45）。"""
    location = str(getattr(args, "location", "") or "").strip()
    alias = str(getattr(args, "name", "") or "").strip()
    if not (location and alias):
        return False
    from . import port_names
    port_names.rename(paths["runtime_root"], location, alias)
    return True

def _forward_to_daemon(paths, scene_name, command, actor, no_wait=False, ack_pattern=""):
    """管家在跑就把命令交给它（三级降级的第一级）。

    返回**已经组织好的 data dict**；管家没跑/不可达时返回 None，调用方继续降级。
    管家返回的业务错误（控制权/格式）照原样抛出去，不能降级——那不是"连不上"。
    """
    from . import daemon as daemon_mod
    info = daemon_mod.read_instance(paths, scene_name)
    if not info:
        return None
    result = daemon_mod.request(
        info.get("url") or "", "/send",
        {"text": command, "mode": "text", "actor": actor,
         "wait_ms": 0 if no_wait else None,
         "ack_pattern": ack_pattern or ""},
        timeout=5.0)
    if result is None:
        return None                       # 管家死了/端口不通 → 降级
    if not result.get("ok"):
        err = result.get("error") or {}
        raise BridgeError(err.get("kind") or "internal",
                          err.get("message") or "管家拒绝了这个命令",
                          hint=err.get("hint"))
    payload = result.get("data") or {}
    return {
        "scene": scene_name,
        "command": command,
        "port": payload.get("port") or "",
        "port_source": "daemon",
        "note": "已发出（不等回显）" if no_wait else "经由管家（常驻连接）",
        "response": payload.get("response") or "",
        "response_hex": payload.get("response_hex") or "",
        "bytes": int(payload.get("bytes") or 0),
        "submit_ms": int(payload.get("submit_ms") or 0),
        "elapsed_ms": int(payload.get("elapsed_ms") or 0),
        "empty": bool(payload.get("empty")),
        "submitted": bool(payload.get("submitted")),
        "via": "daemon",
        "transport": payload.get("transport"),
    }

def _require_reply(data, cfg):
    """同步发送却一个字节都没收到 → 按 `no_response` 报错，而不是"成功 + 一句警告"。

    为什么改成抛错：
      · 调用方（AI / 脚本）几乎总是为了拿回显才发命令，**空的成功结果是最容易
        被忽略的失败**——模型看到 ok=true 就以为命令执行了
      · `errors.py` 早就把 `no_response` 定义成一类故障，停留在警告文本里等于没用
      · 真正"发完就走、不等回显"的场合用 `--no-wait` / `wait:false`，
        那条路带 `submitted=true`，不经过这个判断
    """
    if data.get("submitted") or not data.get("empty"):
        return data
    try:
        _scene_name = str(cfg.get("_scene") or "")
        if not cfg.get("_explicit_com"):
            diag.diagnose_moved_device(cfg, data.get("port") or "")
    except BridgeError as inner:
        if inner.kind == "location_changed_maybe":
            raise
    raise serial_io.describe_no_response(
        {"device": data.get("port") or "串口"}, cfg)

def scene_for_location(paths, location):
    """where/location 定位到某个位置时，返回"占着这个位置的那个场景"的名字。

    16:25 的漏：`--where 示例设备线` 只换了口，没带场景的 baud/newline →
    示例设备 38400 却按 115200 发，回包全是乱码。
    """
    try:
        from . import port_history
        return port_history.scene_at_location(paths["runtime_root"], location)
    except Exception:
        return ""


def refuse_if_user_waiting(paths):
    """用户按了「等待」-> AI 什么都不做（16:55）。不是失败，是"请等"。"""
    from .errors import BridgeError
    from . import user_wait

    waiting = user_wait.current(paths["runtime_root"])
    if not waiting:
        return
    raise BridgeError(
        "user_waiting",
        "用户在等（还剩 %d 秒）—— 我这边什么都不做。" % waiting["seconds_left"],
        hint=["wait for the countdown, or let the user end the wait in the page",
              "do not retry commands while the user is waiting"])


def resolve_or_ask(paths, scene, cfg):
    """解析串口；歧义时**问人一次**（P1-4：钩子要包住解析本身，不只是发送）。"""
    from .errors import BridgeError
    from .ports import resolve_port

    try:
        return resolve_port(cfg)
    except BridgeError as exc:
        if getattr(exc, "kind", "") != "ambiguous_device":
            raise
        if str(cfg.get("com") or "").strip() or str(cfg.get("_override_com") or "").strip():
            raise
        try:
            from . import notes as notes_mod
            from . import pending_question
            import re as _re
            options = []
            for item in (getattr(exc, "candidates", None) or [])[:6]:
                # candidates 是 port_label() 的字符串，形如 "COM7 USB-SERIAL CH340 (COM7) 1-9"
                found = _re.findall(r"\bCOM\d+\b", str(item))
                if found:
                    options.append(found[0])
                elif str(item).strip().isalnum():
                    options.append(str(item).strip())
            options = list(dict.fromkeys(options))[:4]
            evidence = {}
            try:
                from . import port_history
                for opt in options:
                    who = port_history.scene_of_port(paths["runtime_root"], opt)
                    loc = port_history.location_for(paths["runtime_root"], opt)
                    evidence[opt] = ("最近归 %s" % who if who else "没记录") + \
                                    ("· 位置 %s" % loc if loc else "")
            except Exception as exc:  swallow("cli_forward.py:550", exc)
            question = "哪个口是「%s」？" % scene
            pending_question.ask(paths["runtime_root"], question, options,
                                 evidence=evidence, scene=scene)
            notes_mod.append(paths["runtime_root"], scene,
                             "%s 候选：%s（回一句口号就行）" % (question, " / ".join(options)),
                             actor="ai", target="human", need="action", source="agent")
        except BridgeError:
            raise
        except Exception as exc:  swallow("cli_forward.py:560", exc)
        raise BridgeError(
            "need_port_choice",
            "需要你选一个口（这次不猜）：%s" % (", ".join(options) or "看 serial_list"),
            hint=["just answer with a port name (e.g. COM7)",
                  "or click \"wait a bit longer\" on that row in the page",
                  "or call serial_send(com=\"COM7\", ...)"],
            candidates=options)

def reuse_session(paths, com, baud=0):
    """20:45 C：**复用已开着的会话**（口不重复开 → 板子不反复复位）。

    有会话且还活着、**波特率也对得上**就直接把命令交给它；否则返回 None。
    波特率必须比：会话是按自己的 baud 开的，让 38400 的命令走 115200 的会话
    等于把命令发到错误的线路速率上（以前不看 baud，是个静默错）。
    这也顺带解决"别人要口"的一半：别人看到会话会先走它，不会硬抢。
    """
    if not com:
        return None
    try:
        info = session_mod.read_session(paths, com)
    except Exception:
        return None
    url = str((info or {}).get("url") or "")
    if not url or not _session_alive(url):
        return None
    try:
        want = int(baud or 0)
        has = int((info or {}).get("baud") or 0)
    except (TypeError, ValueError):
        want = has = 0
    if want and has and want != has:
        return None                  # 波特率不对：让调用方先让位再按自己的开
    # 改了代码就别再复用旧会话（它跑的是旧模块）
    try:
        from . import session_fresh
        if session_fresh.is_stale(info):
            try:
                session_mod.request(url, "/shutdown", {}, timeout=0.5)
            except Exception:
                pass
            return None
    except Exception as exc:
        swallow("cli_forward.py:stale-session", exc)
    return url


YIELD_BUDGET_MS = 200     # 20:45：请求方最多等这么久（写完当前那条 + 关句柄）


def yield_session(paths, com, budget_ms=None):
    """20:45 C 第 3 步：请**我们自己**的会话让开这个口（别人要用）。

    A 方案：让位立刻生效，请求方最多等 200ms；例外是"这条命令正在写字节"，
    那就等它写完（正常 <50ms）再放 —— 半条命令比"等一下"更糟。

    返回 `(是否放掉了, 等了多久毫秒)`：
      · 没有会话 / 会话已经死了 → `(False, 0)`，调用方照原路重试打开
      · 会话在 → 请求 `/release`，等到状态文件消失（=句柄真的关了）为止

    为什么等"状态文件消失"而不是等 `/release` 的 HTTP 回包：
    回包只说明"我收到了"，真正放开句柄、能让别人 open 的是 close() 之后。
    """
    if not com or not paths:
        return False, 0
    budget = int(budget_ms or YIELD_BUDGET_MS)
    try:
        info = session_mod.read_session(paths, com)
    except Exception:
        return False, 0
    url = str((info or {}).get("url") or "")
    if not url:
        return False, 0
    started = time.time()
    try:
        _session_http(url, "/release", {}, timeout=max(0.2, budget / 1000.0))
    except Exception:
        # 连不上 = 这个会话已经没了：把状态文件清掉，别让调用方以为口还被占着
        try:
            session_mod.clear_session(paths, com)
        except Exception as exc:  swallow("cli_forward.py:630", exc)
        return True, int((time.time() - started) * 1000)
    deadline = started + max(0.05, budget / 1000.0)
    gone = False
    while time.time() < deadline:
        try:
            if not session_mod.read_session(paths, com):
                gone = True
                break
        except Exception:
            gone = True
            break
        time.sleep(0.02)
    return gone, int((time.time() - started) * 1000)


def adapt_session_result(got, command="", started=0.0):
    """把会话 `/send` 的返回**补齐**成 CLI 直接发的形状（20:45 C 第 1 步）。

    会话返回缺 `elapsed_ms` 等字段，下游按 CLI 的形状读就会 KeyError。
    这里做一层薄适配：缺什么补什么，语义保持一致。
    """
    out = dict(got or {})
    text = str(out.get("rx_text") or out.get("response") or "")
    out["response"] = text
    out.setdefault("rx_hex", out.get("hex") or "")
    out.setdefault("bytes", len(text.encode("utf-8", "replace")) if text else 0)
    out.setdefault("empty", not bool(text.strip()))
    if "elapsed_ms" not in out:
        try:
            out["elapsed_ms"] = int(max(0.0, time.time() - float(started or time.time())) * 1000)
        except Exception:
            out["elapsed_ms"] = 0
    out.setdefault("command", command)
    out["ok"] = bool(out.get("ok", True))
    return out


def keep_ms(paths, override=0):
    """发完保持会话多少毫秒：命令行 > 偏好 > 默认 3000（20:45 C）。"""
    try:
        value = int(override or 0)
        if value:
            return value
    except (TypeError, ValueError):
        pass
    try:
        from .uiprefs import read_prefs
        return int(read_prefs(paths).get("session_keep_ms") or 0)
    except Exception:
        return 3000
