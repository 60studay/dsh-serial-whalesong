# -*- coding: utf-8 -*-
"""N14/N15：二进制帧发送。

- `--hex "AB CD 0D 0A"`：按字节发，不补换行、不做文本编码
- 场景 config 里的 `command_frames`：
    [{"name":"read-params","tx":"AA E2 0D 0A","reply_len":14}]
  用 `--command read-params` 即可发这一帧，并按 reply_len 截取回包
- 返回同时给文本视角与十六进制视角
"""
import re

HEX_CLEAN = re.compile(r"[^0-9A-Fa-f]")


def parse_hex(text):
    """把 "AB CD 0D 0A" / "ABCD0D0A" 解析成 bytes。非法就抛 ValueError。"""
    cleaned = HEX_CLEAN.sub("", str(text or ""))
    if not cleaned:
        raise ValueError("hex 是空的")
    if len(cleaned) % 2:
        raise ValueError("hex 位数是奇数：%s" % text)
    return bytes(int(cleaned[index:index + 2], 16) for index in range(0, len(cleaned), 2))


def frame_of(cfg, name):
    """从场景 config 里找 command_frames 条目（按 name）。"""
    for frame in (cfg or {}).get("command_frames") or []:
        if str(frame.get("name") or "").strip() == str(name or "").strip():
            return frame
    return None


def frames_text(cfg):
    """列出可用帧（给报错时用）。"""
    return [str(frame.get("name") or "?") for frame in (cfg or {}).get("command_frames") or []]


def send(paths, scene, cfg, device, payload_bytes, reply_len=0, timeout_ms=1500):
    """发一串字节并读回包；reply_len>0 时按定长截取。"""
    from . import io as serial_io

    local = dict(cfg or {})
    local["wait_first_byte_ms"] = int(timeout_ms or 1500)
    result = serial_io.transact(local, device, "", raw_bytes=bytes(payload_bytes))
    raw = result.get("rx_bytes") or b""
    if reply_len:
        raw = raw[:int(reply_len)]
    text = raw.decode("utf-8", "replace")
    return {
        "scene": getattr(scene, "name", "") or "",
        "port": device,
        "tx_hex": " ".join("%02X" % byte for byte in bytes(payload_bytes)),
        "bytes": len(raw),
        "response": text,
        "response_hex": " ".join("%02X" % byte for byte in raw),
        "empty": not raw,
        "elapsed_ms": int(result.get("elapsed_ms") or 0),
        "mode": "binary",
    }


def maybe_send_binary(paths, scene, args, adhoc_com="", adhoc_baud=0):
    """N14/N15：如果这次是二进制发送（--hex 或命中 command_frames），就发；否则返回 None。"""
    from .errors import BridgeError
    from .ports import resolve_port

    raw_hex = str(getattr(args, "hex", "") or "").strip()
    cfg = dict(getattr(scene, "cfg", {}) or {})
    frame = frame_of(cfg, getattr(args, "command", ""))
    if not raw_hex and not frame:
        return None
    if adhoc_com:
        cfg["com"] = adhoc_com
        cfg["_override_com"] = adhoc_com
    if adhoc_baud:
        cfg["baud"] = adhoc_baud
    device = resolve_port(cfg)["device"]
    try:
        if frame:
            payload = parse_hex(frame.get("tx") or "")
            reply_len = int(frame.get("reply_len") or 0)
        else:
            payload = parse_hex(raw_hex)
            reply_len = 0
    except ValueError as exc:
        raise BridgeError("bad_hex", str(exc),
                          hint=["AB CD 0D 0A 与 ABCD0D0A 都可以（偶数位十六进制）"])
    data = send(paths, scene, cfg, device, payload, reply_len=reply_len)
    data["command"] = getattr(args, "command", "") or data["tx_hex"]
    if data.get("empty"):
        # H6：二进制帧没回包不能报 ok=true（和文本路径一致）
        raise BridgeError("no_response",
                          "设备无回包（16 进制发送 %d 字节）" % len(payload),
                          hint=["查波特率是否对（可以先 --auto-baud）",
                                "确认设备会回包；只发不收的帧请用 --no-wait"])
    return data
