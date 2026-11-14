# -*- coding: utf-8 -*-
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

import time

from .errors import BridgeError
from .locking import port_lock
from .ports import resolve_port
from .transport import create_transport

# 单次收发最多收多少字节。防止"设备一直刷数据"把内存吃满，
# 也给刷屏设备一个硬上限（实测 STC8G 靶子会连发 OK PONG）。
MAX_RX_BYTES = 256 * 1024


def decode_newline(value, default="\\r\\n"):
    """把配置里的 "\\r\\n" 这类转义串变成真正的字节。"""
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


def _open_with_retry(cfg, device, baud=None, attempts=3, gap_s=0.25,
                     may_yield=False):
    """打开连接，遇到"被占用"时短暂重试。

    为什么需要：同一个口可能被另一个客户端瞬间占用——最常见的是网页的
    定时发送线程刚好在开关口，或者用户的串口助手刚点开一下。
    这种瞬时冲突重试几次就过去了，直接报错反而像"插件坏了"。
    真被长期占用时三次都失败再报，文案仍是"被占用 + 该关掉谁"。

    `may_yield=True` 时（只在真正要写字节的路径上传）：第一次 `port_busy`
    先请自家会话让位，让开就**立刻**重试（不睡那 250ms）。
    `may_yield=False`（`drain` 这类只读路径）绝不让位 —— 页面每秒都在 drain，
    见人就放会把"保持住别复位板子"这件事整垮。
    """
    last = None
    deadline = cfg.get("_deadline")          # 14:25 ③：单次 send 的总预算
    yielded = False
    for index in range(max(1, attempts)):
        if deadline and time.time() >= deadline:
            from .errors import BridgeError as _BE
            raise _BE("deadline_exceeded", "打开 %s 超时（总预算用完了）。" % device,
                      hint=["换一个口试试", "口可能被别的程序长期占着"],
                      detail="step=open")
        try:
            return open_port(cfg, device, baud)
        except BridgeError as exc:
            if exc.kind != "port_busy":
                raise
            last = exc
            if may_yield and not yielded:
                yielded = True
                if _yield_session_once(cfg, device):
                    continue                 # 让开了就立刻再开一次，不睡
            if index < attempts - 1:
                time.sleep(min(gap_s, max(0.0, (deadline - time.time())) if deadline else gap_s))
    raise last


def _encode_text(cfg, payload):
    """发送时按所选编码出字节（1.89 判据 5：发送要跟随编码）。

    以前写死 UTF-8：界面上选了 GBK，线上却还是 UTF-8 字节 —— 提示和实现对不上。
    `encoding=auto` 仍然发 UTF-8（自动只是接收侧的判定策略）。
    """
    from . import codec
    return codec.encode(str(payload), cfg.get("encoding", "auto"))


def _transact_impl(cfg, device, payload, baud=None, raw_bytes=None):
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
    "设备无响应"——所以这里只回报事实。
    """
    first_byte_ms = int(cfg.get("wait_first_byte_ms", 1500))
    quiet_ms = int(cfg.get("quiet_ms", 200))
    gap_ms = int(cfg.get("timeout_read_ms", 500))
    newline = decode_newline(cfg.get("newline"), "\\r\\n")

    started = time.time()
    ser = _open_with_retry(cfg, device, baud, may_yield=True)
    try:
        ser.reset_input_buffer()
        if raw_bytes is not None:
            # 原始字节模式：帧由调用方给全，**不自动补换行**。
            # 二进制协议（Modbus 等）的帧长度是定死的，多补 2 字节会直接破坏帧；
            # 需要 CRLF 就在 hex 里写明 "0D 0A"。
            ser.write(raw_bytes)
            _flush_tx(ser)
        else:
            ser.write(_encode_text(cfg, payload) + newline)
            _flush_tx(ser)
        out = b""
        t0 = time.time()
        last_byte = None
        # 总预算：首字节等待 + 静默窗口。
        # ⚠️ 必须先判预算再读：早期版本把预算检查放在"读到空"的分支里，
        # 一旦设备**持续刷数据**（实测：STC8G 靶子连发 OK PONG），
        # 循环会一直 continue，预算永远不检查 → 工具卡死 25s 以上。
        total_budget_ms = first_byte_ms + gap_ms
        while True:
            now = time.time()
            if (now - t0) * 1000 >= total_budget_ms:
                break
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
        return {
            "tx": str(payload),
            "rx_bytes": out,
            "rx_text": _decode_rx(cfg, out),
            "rx_hex": " ".join("%02X" % byte for byte in out),
            "bytes": len(out),
            "elapsed_ms": int((time.time() - started) * 1000),
            "empty": len(out) == 0,
        }
    except BridgeError:
        raise
    except Exception as exc:
        raise BridgeError(
            "internal",
            "读写 %s 时出错。" % device,
            hint=["设备可能被拔掉", "换条 USB 线试试"],
            detail=str(exc),
        )
    finally:
        _flush_tx(ser)
        try:
            ser.close()
        except Exception:
            pass


def _send_only_impl(cfg, device, payload, baud=None, raw_bytes=None):
    """只发不收：写出去就关。

    批量下命令（PID 调参之类连发几十条）时用——不必每条都等设备回话，
    回显之后用 drain() 统一收。
    """
    newline = decode_newline(cfg.get("newline"), "\\r\\n")
    started = time.time()
    ser = _open_with_retry(cfg, device, baud, may_yield=True)
    try:
        ser.write(raw_bytes if raw_bytes is not None
                  else _encode_text(cfg, payload) + newline)
        # 只发不收的风险更大：write 完立刻 close 会把还在驱动缓冲里的字节丢掉
        _flush_tx(ser)
        submit_ms = int((time.time() - started) * 1000)
    except Exception as exc:
        raise BridgeError("internal", "向 %s 写入失败。" % device,
                          hint=["设备可能被拔掉"], detail=str(exc))
    finally:
        _flush_tx(ser)
        try:
            ser.close()
        except Exception:
            pass
    return {"submit_ms": submit_ms, "bytes": 0, "empty": True, "submitted": True}


def _drain_impl(cfg, device, duration_ms=400, baud=None):
    """只读不发：短暂开一次口，尽可能收干净。

    网页"轻模式"的 /poll 用它——不长期占口，但也能捡到设备主动上报的数据
    （代价是两次 poll 之间的数据仍可能漏，这点在文档里已如实说明）。
    """
    first_byte_ms = int(cfg.get("wait_first_byte_ms", 1500))
    quiet_ms = int(cfg.get("quiet_ms", 200))
    budget_ms = max(int(duration_ms), first_byte_ms)

    started = time.time()
    ser = _open_with_retry(cfg, device, baud)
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
        return {
            "rx_bytes": out,
            "rx_text": _decode_rx(cfg, out),
            "rx_hex": " ".join("%02X" % byte for byte in out),
            "bytes": len(out),
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    finally:
        _flush_tx(ser)
        try:
            ser.close()
        except Exception:
            pass


def open_and_check(cfg, baud=None):
    """只验证"能不能打开"，立刻关掉。用于状态显示与占用检测。"""
    resolved = resolve_port(cfg)
    ser = open_port(cfg, resolved["device"], baud)
    ser.close()
    return resolved


def describe_no_response(resolved, cfg, baud=None):
    """打开了但没回显 → 生成 3.2 要求的"设备无响应"提示。

    除了通用检查项，还带上场景配置里的 `no_response_hint`：
    不同硬件的"没回显"原因千差万别（例如某些透传模块会卡在自己的命令模式里），
    这类知识属于设备，写在 protocols/<场景>/config.json，代码保持通用。
    """
    hints = [
        "波特率是否正确（当前 %s）" % int(baud or cfg.get("baud") or 115200),
        "设备是否上电",
        "TX/RX 是否接反",
        "命令是否需要换行结尾（当前 newline=%r）" % cfg.get("newline", "\\r\\n"),
    ]
    # 1.63：本机还有"同型号"的另一个口 → 直接点出来。
    # 两条 CH340 同时插着时，"场景落到 A、设备其实在 B"是最常见的坑；
    # 只提示波特率/接线会让人白拆线。
    try:
        from .ports import same_model_ports
        for item in same_model_ports(resolved.get("device")):
            hints.append(
                "本机还有一个同型号口 %s；如果这块设备不在 %s，"
                "用 serial_list 看场景落到哪个口，或 --com %s 指定"
                % (item.get("device"), resolved.get("device"), item.get("device")))
            break
    except Exception:
        pass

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
        "已连接 %s，但设备无响应。" % resolved["device"],
        hint=hints,
    )


# ── 对外入口：全部套上「按物理端口」的跨进程锁 ──────────────────────────────
#
# 为什么锁加在这一层：serial_send / 网页发送 / 定时发送 / 管家，
# **四条路径最终都走这里**，加在 supervisor 或 cli 都会漏掉别的入口。
#
# 为什么要锁：两个 AI 同时用一个串口时会**串包**（A 拿到 B 的回包），
# 不是"慢一点"的问题。实测 6 个并发、8 个请求，回包正确 0/8。


def transact(cfg, device, payload, baud=None, raw_bytes=None):
    """发一条命令并读回显（实现见 _transact_impl，这里只加跨进程锁）。

    L1：锁改走 `registry`（同一把锁文件），顺带记"谁在写这个口、为什么"。
    """
    from .registry import for_cfg
    with for_cfg(cfg).acquire(device, scene=cfg.get("_scene") or "",
                              reason=cfg.get("_reason") or "other"):
        return _transact_impl(cfg, device, payload, baud, raw_bytes)


def send_only(cfg, device, payload, baud=None, raw_bytes=None):
    """只发不收（实现见 _send_only_impl，这里只加跨进程锁）。"""
    from .registry import for_cfg
    with for_cfg(cfg).acquire(device, scene=cfg.get("_scene") or "",
                              reason=cfg.get("_reason") or "other"):
        return _send_only_impl(cfg, device, payload, baud, raw_bytes)


def drain(cfg, device, duration_ms=400, baud=None):
    """只读不发（实现见 _drain_impl，这里只加跨进程锁）。

    drain 也要锁：它虽然不写字节，但会**读走**别的调用等着的那段回显，
    这正是"串包"的另一半。
    """
    with port_lock(cfg, device):
        return _drain_impl(cfg, device, duration_ms, baud)


def _flush_tx(ser):
    """等 TX 真的发完（pyserial 的 flush **就是等发送完成**，不是清缓冲）。

    ⚠️ 别当成没用删掉：`ser.write()` 只是把字节交给驱动，
    紧接着 `close()` 会把还没上线的字节一起丢掉 —— 这就是"偶尔少一条/半条"的根。
    """
    try:
        ser.flush()
    except Exception:
        pass
    try:
        import time as _time
        _time.sleep(0.01)      # 给驱动一点时间把最后几个字节推出去
    except Exception:
        pass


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
