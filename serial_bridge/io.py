"""串口收发核心。
保持 v1 的两个好设计：
- **不常驻、不占口**：每次调用临时开连接 → 收发 → 关闭
- **回包节奏**：先等首字节（设备可能要想一会儿才回）→ 再等线路安静
v2 新增：
- 三类故障分开报（未连接 / 被占用 / 无响应），见 errors.py
- 收发统一返回原始 bytes，hex 由上层渲染（3.4 要求"不要后端先解码再转，会丢数据"）
v3 起底层改成 Transport：这里只保留"业务级收发"（发一条、按节奏收一段），
具体是串口还是 TCP 由 transport.py 决定，本文件不 import pyserial。
"""
import json
import os
import threading
import time
from .swallow import swallow
from .errors import BridgeError
from .hooks import after_result as capture_result
from .locking import port_lock
from .ports import resolve_port
from .transport import create_transport
from . import txlog as _txlog
MAX_RX_BYTES = 256 * 1024
#
#
_KEEP = {"ser": None, "device": "", "baud": 0, "until": 0.0, "thread": None}
_keep_lock = threading.Lock()
KEEP_DEFAULT_S = 3.0
def _keep_seconds(cfg):
    try:
        return float((cfg or {}).get("keep_port_s") or 0.0)
    except (TypeError, ValueError):
        return 0.0
def _keep_marker_path(cfg, device):
    """保活标记文件：让**别的进程**知道"这个口是我家网页保活着的，几秒后自己放"。
    没有它的话，别人撞到 port_busy 会把自家网页当成"外部程序占用"（1.47 那类误报），
    而且只能硬失败。有了它就能"等一下再开"。
    """
    root = str((cfg or {}).get("_runtime_root") or "")
    if not root:
        try:
            from .locking import _default_runtime_root
            root = _default_runtime_root()
        except Exception:
            return ""
    safe = "".join(ch if (ch.isalnum() or ch in "-_.") else "_" for ch in str(device or ""))
    return os.path.join(root, "locks", "%s.keep.json" % (safe or "unknown"))
def _keep_marker_write(cfg, device, baud, until):
    path = _keep_marker_path(cfg, device)
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "device": device, "baud": baud,
                       "until": until}, handle, ensure_ascii=False)
    except OSError:
        pass
def _keep_marker_clear(cfg, device):
    path = _keep_marker_path(cfg, device)
    if not path:
        return
    try:
        os.unlink(path)
    except OSError:
        pass
def wait_kept_port(cfg, device, max_s=3.5):
    """别人要口、撞到 port_busy 时：若是**自家网页的保活**在占着，就等它放。
    返回 True 表示"等它放开了，可以重试打开"。没有标记/标记是死的 → False（照常报错）。
    """
    path = _keep_marker_path(cfg, device)
    if not path or not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8-sig") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return False
    try:
        from .locking import _pid_alive
        if not _pid_alive(info.get("pid")):
            _keep_marker_clear(cfg, device)
            return False
    except Exception as exc:
        swallow("io.py:101", exc)
    budget = float(max_s)
    deadline = (cfg or {}).get("_deadline")
    if deadline:
        budget = min(budget, max(0.0, float(deadline) - time.time()))
    waited = 0.0
    while waited < budget:
        if not os.path.exists(path):
            return True
        time.sleep(0.1)
        waited += 0.1
    return not os.path.exists(path)
def _keep_drop_locked():
    ser = _KEEP["ser"]
    device = _KEEP["device"]
    _KEEP["ser"] = None
    _KEEP["until"] = 0.0
    if ser is not None:
        try:
            ser.close()
        except Exception as exc:
            swallow("io.py:124", exc)
    if device:
        _keep_marker_clear(None, device)
def _keep_take(cfg, device, baud):
    """有同口同波特率的保活句柄就拿去用；否则返回 None（照常新开）。"""
    if _keep_seconds(cfg) <= 0:
        return None
    with _keep_lock:
        ser = _KEEP["ser"]
        if ser is None:
            return None
        same = (_KEEP["device"] == str(device or "")
                and int(_KEEP["baud"] or 0) == int(baud or 0))
        if not same:
            _keep_drop_locked()          # 换了口/波特率：旧的先放掉
            return None
        _KEEP["ser"] = None              # 交出去用，看门狗别再管它
        _KEEP["until"] = 0.0
        _keep_marker_clear(cfg, _KEEP["device"])
        return ser
def _keep_put(cfg, device, baud, ser):
    """用完别关，交给看门狗保活 keep 秒。返回 True 表示"接管了，别关"。"""
    seconds = _keep_seconds(cfg)
    if seconds <= 0 or ser is None:
        return False
    with _keep_lock:
        old = _KEEP["ser"]
        if old is not None and old is not ser:
            try:
                old.close()
            except Exception as exc:
                swallow("io.py:159", exc)
        _KEEP["ser"] = ser
        _KEEP["device"] = str(device or "")
        _KEEP["baud"] = int(baud or 0)
        _KEEP["until"] = time.time() + seconds
        _keep_marker_write(cfg, _KEEP["device"], _KEEP["baud"], _KEEP["until"])
        if _KEEP["thread"] is None:
            thread = threading.Thread(target=_keep_watchdog, name="keep-port", daemon=True)
            _KEEP["thread"] = thread
            thread.start()
    return True

def _keep_watchdog():
    """到点就关句柄（不续命一定放）。句柄被拿走用的时候自己退出，下轮再起。"""
    while True:
        time.sleep(0.1)
        with _keep_lock:
            if _KEEP["ser"] is None:
                _KEEP["thread"] = None
                return
            if time.time() < _KEEP["until"]:
                continue
            _keep_drop_locked()
            _KEEP["thread"] = None
            return

def release_kept_port():
    """把本进程里保活着的口立刻放掉（页面切模式/关闭时用）。"""
    with _keep_lock:
        _keep_drop_locked()

def decode_newline(value, default="\\r\\n"):
    """把config里的 "\\r\\n" 这类转义串变成真正的字节。"""
    text = value if isinstance(value, str) else default
    try:
        return text.encode("utf-8").decode("unicode_escape").encode("latin1")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return b"\r\n"

def open_port(cfg, device, baud=None):
    """打开连接并返回 Transport 对象。

    返回的对象仍然是"鸭子类型"的串口（write/read/close 都一样），
    所以老调用方（supervisor 的常驻句柄）不用改一行。
    具体用哪种传输方式由 cfg["transport"] 决定，默认串口。
    """
    return create_transport(cfg, device, baud).open()

def _yield_session_once(cfg, device):
    """碰到 `port_busy` 时先问一句：**是不是我们自家会话占着**？

    20:45 C 第 3 步：是就请它让开（写完当前那条再放），不是就返回 False
    让调用方照常报错。返回自增用的毫秒数（0 表示没让）。
    """
    try:
        from . import cli_forward
        paths = (cfg or {}).get("_paths")
        if not paths:
            root = str((cfg or {}).get("_runtime_root") or "")
            if not root:
                from .locking import _default_runtime_root
                root = _default_runtime_root()
            paths = {"runtime_root": root}
        released, waited = cli_forward.yield_session(paths, str(device or ""))
        if released:
            cfg["_yielded_ms"] = waited
        return waited if released else 0
    except Exception:
        return 0

_FAIL_WORDS = ("ERR", "FAIL", "ERROR")

def _looks_failed(text):
    """回包里出现明确的失败词 -> 当失败（对面 11:05：ERR ARG 这种"有字但答错"要算失败）。"""
    upper = str(text or "").upper()
    return any(word in upper for word in _FAIL_WORDS)

def _is_idempotent(cfg, payload):
    """这条命令重发是否安全（场景 config.json 的 idempotent_commands，逗号分隔或数组）。"""
    raw = (cfg or {}).get("idempotent_commands")
    if isinstance(raw, str):
        raw = [item for item in raw.replace(",", " ").split() if item]
    heads = [str(item).strip().upper() for item in (raw or []) if str(item).strip()]
    if not heads:
        return False
    command = str(payload or "").strip().upper()
    return any(command == head or command.startswith(head + " ") for head in heads)

def _expect_markers(cfg):
    """场景config里的"期望回包"标记（`expect`）。

    为什么需要：无线链路会丢包，丢的那一条不是"空回包"，而是**只有 10Hz 上报、
    没有 `STATE`/`OK`**。原来的重发只认"空/乱码"，所以补不回来
    （20:0x 实测：无线连发 10 条 P，8/10 带回 STATE，开 retry_once 只到 9/10，
    因为丢的那条回包里有 `$P/$M`，被当成"收到了"）。
    现在：场景里写 `"expect": ["OK", "STATE"]`，回包里一个都没命中就**重发一次**
    （默认开，可用 `expect_retry: false` 关）。
    """
    raw = (cfg or {}).get("expect")
    if isinstance(raw, str):
        raw = [raw]
    return [str(item) for item in (raw or []) if str(item).strip()]

def _read_window(ser, first_byte_ms, quiet_ms, total_budget_ms, stop_file=None):
    """读一个窗口：等首字节 → 等线路安静。两者都有总预算，刷数据的设备也不会卡死。"""
    out = b""
    t0 = time.time()
    last_byte = None
    while True:
        now = time.time()
        if (now - t0) * 1000 >= total_budget_ms:
            break
        if stop_file:
            try:
                import os as _os_stop
                if _os_stop.path.isfile(stop_file):
                    break
            except OSError:
                pass
        chunk = ser.read(256)
        now = time.time()
        if chunk:
            out += chunk
            last_byte = now
            if len(out) >= MAX_RX_BYTES:      # 防止刷屏设备把内存吃满
                break
            continue
        if last_byte is None:
            if (now - t0) * 1000 >= first_byte_ms:
                break
        elif (now - last_byte) * 1000 >= quiet_ms:
            break
        time.sleep(0.01)
    return out

from .io_port import _open_with_retry   # 纯搬运：实现见 io_port.py

def _encode_text(cfg, payload):
    """发送时按所选编码出字节（1.89 判据 5：发送要跟随编码）。

    以前写死 UTF-8：界面上选了 GBK，线上却还是 UTF-8 字节 —— 提示和实现对不上。
    `encoding=auto` 仍然发 UTF-8（自动只是接收侧的判定策略）。
    """
    from . import codec
    return codec.encode(str(payload), cfg.get("encoding", "auto"))

def _transact_impl(cfg, device, payload, baud=None, raw_bytes=None):
    """N11 补：发送期间写 send.busy 并请 listener 让口，任何退出路径都撤掉。"""
    from . import send_marker
    import time as _t
    _t0 = _t.time()
    with send_marker.busy(cfg):
        _lock_ms = (_t.time() - _t0) * 1000.0
        cfg["_prof_lock_ms"] = _lock_ms
        return _transact_inner(cfg, device, payload, baud, raw_bytes)

def _transact_inner(cfg, device, payload, baud=None, raw_bytes=None):
    """发一条命令并读回显。

    raw_bytes 不为 None 时**原样发送这些字节**（十六进制模式、二进制协议），
    不再把 payload 当文本做 utf-8 编码。没有它就只能发文本，hex 模式会退化成
    把 "AA 55" 这 5 个 ASCII 字符发出去（Bug 11）。

    返回 dict：
      tx           原始发送文本（给人看的那个）
      rx_bytes     原始回显 bytes
      rx_text      UTF-8 解码（errors=replace），给"文字模式"
      rx_hex       空格分隔的十六进制，给"十六进制模式"
      bytes        回显字节数
      elapsed_ms   本次耗时
      empty        是否没收到任何字节

    读不到任何字节不算异常（很多命令本来就不回应），由上层决定是否报
    "no response from the device"——所以这里只回报事实。
    """
    first_byte_ms = int(cfg.get("wait_first_byte_ms", 500))
    quiet_ms = int(cfg.get("quiet_ms", 200))
    gap_ms = int(cfg.get("timeout_read_ms", 300))
    newline = decode_newline(cfg.get("newline"), "\\r\\n")
    total_budget_ms = first_byte_ms + gap_ms

    started = time.time()
    _prof = {}
    _t_open = time.time()
    ser = _keep_take(cfg, device, baud)
    if ser is None:
        ser = _open_with_retry(cfg, device, baud, may_yield=True)
    else: cfg["_opened_kind"] = "reused"   # 显式三态：复用保活句柄
    _prof["open_ms"] = round((time.time() - _t_open) * 1000.0, 1)
    keep_ok = False
    out = b""          # 失败路径也要落盘（对面 23:05 ③）：先占位，finally 里统一写
    try:
        try:
            _drain_ms = 80.0 if cfg.get("drain_ms") is None else float(cfg.get("drain_ms")); deadline = time.time() + max(0.0, _drain_ms) / 1000.0      # 收口3：排干上限 150ms -> 80ms
            while time.time() < deadline:
                chunk = ser.read(256)
                if not chunk:
                    break
        except Exception as exc:
            swallow("io.py:b46-drain", exc)
        _prof["drain_ms"] = round((time.time() - _t_open) * 1000.0 - _prof["open_ms"], 1)
        _t_write = time.time()
        ser.reset_input_buffer()
        if raw_bytes is not None:
            ser.write(raw_bytes)
            _flush_tx(ser, cfg)
        else:
            ser.write(_encode_text(cfg, payload) + newline)
            _flush_tx(ser, cfg)
        _prof["write_ms"] = round((time.time() - _t_write) * 1000.0, 1)
        _t_read = time.time()
        if (cfg.get("match_regex") and raw_bytes is None
                and cfg.get("_prefer_ack") is False):
            from . import line_read
            out = line_read.read(ser, cfg, first_byte_ms, quiet_ms, total_budget_ms)
        else:
            _ack = (cfg.get("ack_pattern") or cfg.get("_ack_pattern")
                    or os.environ.get("SERIAL_BRIDGE_ACK_PATTERN"))
            # H4：陌生设备什么都没配 -> 第一条非 $ 的完整行就当应答（车/STC8G 有配置，不受影响）
            if not _ack and raw_bytes is None:
                _ack = r"^[^$]"
            if _ack and raw_bytes is None:
                from . import ackread
                out, _matched = ackread.read_until_ack(ser, cfg, first_byte_ms, quiet_ms,
                                                       total_budget_ms, _ack,
                                                       stop_file=cfg.get("_stop_file"))
                cfg["_ack_matched"] = _matched
            else:
                out = _read_window(ser, first_byte_ms, quiet_ms, total_budget_ms,
                                   stop_file=cfg.get("_stop_file"))
        markers = _expect_markers(cfg)
        retried = False
        expect_ok = bool(cfg.get("expect_ok"))
        if (expect_ok and raw_bytes is None and not retried
                and _looks_failed(_decode_rx(cfg, out)) and _is_idempotent(cfg, payload)):
            first_text = _decode_rx(cfg, out)
            ser.write(_encode_text(cfg, payload) + newline)
            _flush_tx(ser, cfg)
            again = _read_window(ser, first_byte_ms, quiet_ms, total_budget_ms)
            retried = True
            second_text = _decode_rx(cfg, again)
            out = again if again else out
            if _looks_failed(second_text):
                cfg["_expect_failed_twice"] = True
        if markers and raw_bytes is None and cfg.get("expect_retry", True):
            text = _decode_rx(cfg, out)
            if not any(marker in text for marker in markers):
                deadline = cfg.get("_deadline")
                room = (float(deadline) - time.time()) if deadline else None
                if room is None or room > 1.0:
                    ser.write(_encode_text(cfg, payload) + newline)
                    _flush_tx(ser, cfg)
                    again = _read_window(ser, first_byte_ms, quiet_ms, total_budget_ms)
                    retried = True
                    if again:
                        again_text = _decode_rx(cfg, again)
                        out = again if any(m in again_text for m in markers) else out + again
        _prof["read_ms"] = round((time.time() - _t_read) * 1000.0, 1)
        _t_tail = time.time()
        try:
            _tail_ms = 50.0 if cfg.get("tail_ms") is None else float(cfg.get("tail_ms")); tail_deadline = time.time() + max(0.0, _tail_ms) / 1000.0   # 收口3：读后尾巴 120ms -> 50ms
            extra = b""
            while time.time() < tail_deadline:
                chunk = ser.read(256)
                if not chunk:
                    break
                extra += chunk
            if extra:
                out = (out or b"") + extra
        except Exception as exc:
            swallow("io.py:b46-tail", exc)
        _prof["tail_ms"] = round((time.time() - _t_tail) * 1000.0, 1); _prof["total_ms"] = round((time.time() - started) * 1000.0, 1)
        _prof["lock_ms"] = round(float(cfg.get("_prof_lock_ms") or 0), 1)
        cfg["_prof"] = _prof
        if cfg.get("_poll_prof"):
            _txlog.write(cfg, _prof)
        if os.environ.get("SERIAL_BRIDGE_PROFILE"):
            import sys as _sys
            _sys.stderr.write("[profile] %s\n" % _prof)
        keep_ok = True          # 这一条收发正常，句柄值得保活
        return {
            "tx": str(payload),
            "rx_bytes": out,
            "rx_text": _decode_rx(cfg, out),
            "rx_hex": " ".join("%02X" % byte for byte in out),
            "bytes": len(out),
            "elapsed_ms": int((time.time() - started) * 1000),
            "empty": len(out) == 0,
            "retried_missing": retried,
            "failed_twice": bool(cfg.get("_expect_failed_twice")),
            "note_failed_twice": ("两次回包都带失败词（ERR/FAIL），已停止重发，"
                                  "多半是参数不对或链路有问题" if cfg.get("_expect_failed_twice") else ""),
        }
    except BridgeError:
        raise
    except Exception as exc:
        raise BridgeError(
            "internal",
            "error while talking to %s." % device,
            hint=["the device may be unplugged", "try another USB cable"],
            detail=str(exc),
        )
    finally:
        _flush_tx(ser, cfg)
        if not (keep_ok and _keep_put(cfg, device, baud, ser)):
            try:
                ser.close()
            except Exception as exc:
                swallow("io.py:470", exc)

def _send_only_impl(cfg, device, payload, baud=None, raw_bytes=None):
    """只发不收：写出去就关。

    批量下命令（PID 调参之类连发几十条）时用——不必每条都等设备回话，
    回显之后用 drain() 统一收。
    """
    newline = decode_newline(cfg.get("newline"), "\\r\\n")
    started = time.time()
    ser = _keep_take(cfg, device, baud)
    if ser is None:
        ser = _open_with_retry(cfg, device, baud, may_yield=True)
    else: cfg["_opened_kind"] = "reused"   # 显式三态：复用保活句柄
    keep_ok = False
    try:
        ser.write(raw_bytes if raw_bytes is not None
                  else _encode_text(cfg, payload) + newline)
        _flush_tx(ser, cfg)
        submit_ms = int((time.time() - started) * 1000)
        keep_ok = True
    except Exception as exc:
        raise BridgeError("internal", "failed to write to %s." % device,
                          hint=["the device may be unplugged"], detail=str(exc))
    finally:
        _flush_tx(ser, cfg)
        if not (keep_ok and _keep_put(cfg, device, baud, ser)):
            try:
                ser.close()
            except Exception as exc:
                swallow("io.py:501", exc)
    return {"submit_ms": submit_ms, "bytes": 0, "empty": True, "submitted": True}

def _drain_impl(cfg, device, duration_ms=400, baud=None):
    """只读不发：短暂开一次口，尽可能收干净。

    网页"轻模式"的 /poll 用它——不长期占口，但也能捡到设备主动上报的数据
    （代价是两次 poll 之间的数据仍可能漏，这点在文档里已如实说明）。
    """
    first_byte_ms = int(cfg.get("wait_first_byte_ms", 500))
    quiet_ms = int(cfg.get("quiet_ms", 200))
    budget_ms = max(int(duration_ms), first_byte_ms)

    started = time.time()
    ser = _keep_take(cfg, device, baud)
    if ser is None:
        ser = _open_with_retry(cfg, device, baud, may_yield=True)
    else: cfg["_opened_kind"] = "reused"   # 显式三态：复用保活句柄
    keep_ok = False
    try:
        out = b""
        t0 = time.time()
        last_byte = None
        while True:
            now = time.time()
            if (now - t0) * 1000 >= budget_ms:      # 预算先判，理由同 transact
                break
            chunk = ser.read(256)
            now = time.time()
            if chunk:
                out += chunk
                last_byte = now
                if len(out) >= MAX_RX_BYTES:
                    break
                continue
            if last_byte is None:
                if (now - t0) * 1000 >= budget_ms:
                    break
            elif (now - last_byte) * 1000 >= quiet_ms:
                break
            time.sleep(0.01)
        keep_ok = True
        return {
            "rx_bytes": out,
            "rx_text": _decode_rx(cfg, out),
            "rx_hex": " ".join("%02X" % byte for byte in out),
            "bytes": len(out),
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    finally:
        _flush_tx(ser, cfg)
        if not (keep_ok and _keep_put(cfg, device, baud, ser)):
            try:
                ser.close()
            except Exception as exc:
                swallow("io.py:556", exc)
def open_and_check(cfg, baud=None):
    """只验证"能不能打开"，立刻关掉。用于状态显示与占用检测。"""
    resolved = resolve_port(cfg)
    ser = open_port(cfg, resolved["device"], baud)
    ser.close()
    return resolved
def describe_no_response(resolved, cfg, baud=None):
    """打开了但没回显 → 生成 3.2 要求的"no response from the device"提示。

    除了通用检查项，还带上场景config里的 `no_response_hint`：
    不同硬件的"没回显"原因千差万别（例如某些透传模块会卡在自己的命令模式里），
    这类知识属于设备，写在 protocols/<场景>/config.json，代码保持通用。
    """
    hints = [
        "波特率是否正确（当前 %s）" % int(baud or cfg.get("baud") or 115200),
        "设备是否上电",
        "TX/RX 是否接反",
        "命令是否需要换行结尾（当前 newline=%r）" % cfg.get("newline", "\\r\\n"),
    ]
    try:
        from .ports import same_model_ports
        for item in same_model_ports(resolved.get("device")):
            hints.append(
                "本机还有一个同型号口 %s；如果这块设备不在 %s，"
                "用 serial_list 看场景落到哪个口，或 --com %s 指定"
                % (item.get("device"), resolved.get("device"), item.get("device")))
            break
    except Exception as exc:
        swallow("io.py:592", exc)

    extra = cfg.get("no_response_hint")
    if isinstance(extra, str):
        extra = [extra]
    if isinstance(extra, (list, tuple)):
        for item in extra:
            text = str(item or "").strip()
            if text:
                hints.append(text)
    return BridgeError(
        "no_response",
        "已连接 %s，但no response from the device。" % resolved["device"],
        hint=hints,
    )

#
#
def _pending_path(cfg):
    import os as _os
    root = str((cfg or {}).get("_runtime_root") or "")
    if not root:
        return ""
    return _os.path.join(root, "state", "send-pending.json")
def _mark_pending(cfg):
    """B：写串口前留个标记，补采看到就跳过这一拍（保守版，不改调度）。"""
    path = _pending_path(cfg)
    if not path:
        return ""
    try:
        import json as _json
        import os as _os
        import time as _t
        _os.makedirs(_os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            _json.dump({"ts": _t.time()}, handle)
        return path
    except Exception:
        return ""
def _clear_pending(path):
    if not path:
        return
    try:
        import os as _os
        _os.unlink(path)
    except OSError:
        pass
def transact(cfg, device, payload, baud=None, raw_bytes=None):
    """发一条命令并读回显（实现见 _transact_impl，这里只加跨进程锁）。

    L1：锁改走 `registry`（同一把锁文件），顺带记"谁在写这个口、为什么"。
    """
    from .registry import for_cfg
    _t_tx = time.time()
    _pending = "" if str(cfg.get("_reason") or "") == "polls" else _mark_pending(cfg)
    _t_acq = time.time()
    with for_cfg(cfg).acquire(device, scene=cfg.get("_scene") or "",
                              reason=cfg.get("_reason") or "other"):
        _wait_owner_ms = (time.time() - _t_acq) * 1000.0
        result = _transact_impl(cfg, device, payload, baud, raw_bytes)
    capture_result(cfg, device, result)
    try: cfg.setdefault("_device", device); from . import motion_guard as _mg; _mg.note(cfg, payload)
    except Exception: pass
    # B66-b A：所有发送路径的公共收口 —— 一行 send-tx（写失败不影响发送）
    try:
        from . import send_tx as _send_tx
        _prof = dict(cfg.get("_prof") or {}); _prof.setdefault("opened_kind", cfg.get("_opened_kind") or "")
        _reason = str(cfg.get("_reason") or ""); _via = str(cfg.get("_via") or "")
        _actor = str(cfg.get("_actor") or ("human" if _reason == "manual" else "ai"))
        if _reason == "polls":
            _source = "poll"
        elif _reason == "manual" or _via == "page":
            _source = "page"
            _actor = "human" if _reason == "manual" else _actor
        else:
            _source = _via or "cli"
        _send_tx.write({"runtime_root": cfg.get("_runtime_root") or ""},
                       via=("poll" if _reason == "polls" else (_via or "direct")),
                       actor=_actor, source=_source,
                       command=str(payload or "")[:40],
                       attempt=int(cfg.get("_attempt") or 1),
                       wait_owner_ms=_wait_owner_ms,
                       acquire_ms=_wait_owner_ms,
                       open_ms=_prof.get("open_ms"),
                       write_ms=_prof.get("write_ms"),
                       read_ms=_prof.get("read_ms") or _prof.get("total_ms"),
                       total_ms=(time.time() - _t_tx) * 1000.0)
    except Exception:
        pass
    try:  # F4：把这一拍收到的原始行写进旁观缓冲（E/$P/$M/$S 全收，带 kind）
        from . import tapbuf
        tapbuf.append(cfg.get("_runtime_root") or "", cfg.get("_scene") or "",
                      result.get("rx_text") or result.get("response") or "")
    except Exception:
        pass
    return result
def send_only(cfg, device, payload, baud=None, raw_bytes=None):
    """只发不收（实现见 _send_only_impl，这里只加跨进程锁）。"""
    from .registry import for_cfg
    with for_cfg(cfg).acquire(device, scene=cfg.get("_scene") or "",
                              reason=cfg.get("_reason") or "other"):
        result = _send_only_impl(cfg, device, payload, baud, raw_bytes)
    capture_result(cfg, device, result)
    return result
def drain(cfg, device, duration_ms=400, baud=None):
    """只读不发（实现见 _drain_impl，这里只加跨进程锁）。

    drain 也要锁：它虽然不写字节，但会**读走**别的调用等着的那段回显，
    这正是"串包"的另一半。
    """
    with port_lock(cfg, device):
        result = _drain_impl(cfg, device, duration_ms, baud)
    capture_result(cfg, device, result)
    return result

from .io_port import _flush_tx   # 纯搬运：实现见 io_port.py
def _decode_rx(cfg, raw):
    """把收到的字节解成文字（1.89）。

    以前是 `raw.decode("utf-8", errors="replace")`：一次 read 停在汉字中间
    （`E4 B8` 缺 `AD`）就立刻变成 `�`，而且再也拼不回去。
    现在交给 `codec.StreamDecoder`：**增量解码**，凑不齐的字节先攒着；
    `auto` 模式下严格 UTF-8 失败才退 GB18030，并如实回报用的是哪种。
    """
    from . import codec
    text, used = codec.decode_all(raw, cfg.get("encoding", "auto"))
    return text
def parse_hex_text(text):
    """把 "AA 55 01" 这种十六进制写法解析成字节；不合法返回 None。

    1.65：`supervisor._autosend_loop` 里用了 `_parse_hex` 却没 import（它原本只在
    daemon.py 里有），定时发送一开 hex 模式就会 NameError。放到 io 里两边共用。
    """
    raw = str(text or "").strip().replace(",", " ").replace("0x", "").replace("0X", "")
    if not raw:
        return None
    compact = raw.replace(" ", "")
    try:
        if len(compact) % 2 != 0:
            return None
        return bytes.fromhex(compact)
    except ValueError:
        return None
