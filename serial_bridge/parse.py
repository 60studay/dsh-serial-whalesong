# -*- coding: utf-8 -*-
"""解析与记录化（任务 5）：把原始字节切成一条条 record。

为什么单独一层
    capture 只管"字节落盘"，之后所有计算（统计/压缩/趋势）都要的是"一条条记录"。
    中间这一步最容易出错：回显、粘连、半包、CRC、噪声，每一个都能把统计带偏。

设计取舍
    ① **无状态函数 + 显式 rest**：不把"半个包"藏在对象里，调用方自己带着走。
       这样"半包"和"粘连"是同一个函数在不同输入下的自然结果，不用两套逻辑。
    ② **解不出就明说**：返回 degraded 原因（"no-sync"/"crc-mismatch"/"bad-length"），
       绝不硬猜一帧 —— 假数据比没数据更糟（统计会被它带偏）。
    ③ 回显剔除单独一个函数：设备把命令原样吐回来是最常见的"多余一帧"。

支持的分帧方式（profile 里选一种）
    lines          按分隔符切行（最常见，文本协议）
    fixed          定长帧
    length_prefix  帧头 + 长度字段
    crc            帧头 + 长度 + 校验（CRC8/和校验）
    raw            不分帧（整段当一条）
"""
import re

DEFAULT_SEP = b"\r\n"


def strip_echo(data, sent):
    """去掉"设备把命令原样吐回来"的那一小段。

    只去掉**开头**、且必须完全匹配（含换行差异），不做模糊匹配 ——
    否则会把真正以同样字符开头的回包也吃掉。
    """
    if not data or not sent:
        return data
    sent = sent if isinstance(sent, bytes) else str(sent).encode("utf-8", "replace")
    head = data[:len(sent)]
    if head == sent:
        return data[len(sent):]
    # 有的设备回显不带结尾换行：逐级试一下短一点的匹配
    for cut in (len(sent.rstrip(b"\r\n")), len(sent) - 1):
        if cut > 0 and data[:cut] == sent[:cut]:
            rest = data[cut:]
            return rest.lstrip(b"\r\n")
    return data


def _rec(data, **extra):
    row = {"raw": data, "len": len(data)}
    row.update(extra)
    return row


def split_lines(buf, sep=DEFAULT_SEP, drop_empty=True):
    """按分隔符切行；返回 (records, rest)。rest 是最后那半行。"""
    if not sep:
        return ([_rec(buf)] if buf else []), b""
    parts = buf.split(sep)
    rest = parts.pop() if parts else b""
    rows = []
    for part in parts:
        if drop_empty and not part.strip():
            continue
        rows.append(_rec(part))
    return rows, rest


def split_fixed(buf, size):
    """定长帧；余下不足一帧的留作 rest。"""
    size = int(size or 0)
    if size <= 0:
        return [], buf
    rows = [_rec(buf[i:i + size]) for i in range(0, len(buf) - size + 1, size)]
    used = len(rows) * size
    return rows, buf[used:]


def split_length_prefix(buf, header=b"", len_bytes=1, big_endian=True,
                        max_payload=4096):
    """帧头 + 长度字段 分帧。

    找不到帧头 / 长度不合理 -> 丢弃到下一个帧头，记一次 resync。
    返回 (records, rest, resyncs)
    """
    header = header or b""
    len_bytes = max(1, int(len_bytes or 1))
    rows = []
    resync = 0
    pos = 0
    while True:
        if header:
            idx = buf.find(header, pos)
            if idx < 0:
                # 没有完整帧头：保留尾部可能是帧头一半的字节
                keep = len(header) - 1
                return rows, buf[max(pos, len(buf) - keep):], resync
            if idx != pos:
                resync += 1
                pos = idx
        start = pos + len(header)
        if start + len_bytes > len(buf):
            return rows, buf[pos:], resync
        size = int.from_bytes(buf[start:start + len_bytes],
                              "big" if big_endian else "little")
        if size <= 0 or size > max_payload:
            resync += 1
            pos += 1
            continue
        end = start + len_bytes + size
        if end > len(buf):
            return rows, buf[pos:], resync
        rows.append(_rec(buf[pos:end], payload=buf[start + len_bytes:end]))
        pos = end


def _crc8_sum(data):
    return sum(data) & 0xFF


def split_crc(buf, header=b"", len_bytes=1, crc_after_payload=True,
              max_payload=4096):
    """帧头 + 长度 + 校验。校验不过 -> 跳到下一帧头（resync+1），不猜。"""
    header = header or b""
    rows = []
    resync = 0
    pos = 0
    while True:
        idx = buf.find(header, pos) if header else pos
        if idx < 0:
            keep = max(0, len(header) - 1)
            return rows, buf[max(0, len(buf) - keep):], resync
        if idx != pos:
            resync += 1
        start = idx + len(header)
        if start + len_bytes + 1 > len(buf):
            return rows, buf[idx:], resync
        size = int.from_bytes(buf[start:start + len_bytes], "big")
        if size <= 0 or size > max_payload:
            resync += 1
            pos = idx + 1
            continue
        end = start + len_bytes + size
        if crc_after_payload:
            end += 1
        if end > len(buf):
            return rows, buf[idx:], resync
        body = buf[start + len_bytes:start + len_bytes + size]
        got = buf[start + len_bytes + size] if crc_after_payload else 0
        if _crc8_sum(body) != got:
            resync += 1
            pos = idx + 1
            continue
        rows.append(_rec(buf[idx:end], payload=body))
        pos = end


def parse_stream(buf, plan=None, sent=b""):
    """把一段字节解析成记录。

    plan（dict）：
        mode        lines / fixed / length_prefix / crc / raw（默认 lines）
        sep         分隔符（lines）
        size        帧长（fixed）
        header      帧头（length_prefix / crc）
        len_bytes   长度字段字节数
        big_endian  长度字节序
        max_payload 单帧上限（防"长度字段被噪声搞成 60000"）
    返回：
        {"records":[...], "rest":b"", "resync":n, "degraded":"", "mode":...}
    """
    plan = dict(plan or {})
    mode = str(plan.get("mode") or "lines").strip().lower()
    data = strip_echo(bytes(buf or b""), sent)
    out = {"records": [], "rest": b"", "resync": 0, "degraded": "", "mode": mode}
    try:
        if mode == "lines":
            rows, rest = split_lines(data, plan.get("sep") or DEFAULT_SEP)
        elif mode == "fixed":
            rows, rest = split_fixed(data, plan.get("size"))
            if not plan.get("size"):
                out["degraded"] = "no-size"
        elif mode == "length_prefix":
            rows, rest, out["resync"] = split_length_prefix(
                data, plan.get("header") or b"", plan.get("len_bytes") or 1,
                plan.get("big_endian", True), plan.get("max_payload") or 4096)
        elif mode == "crc":
            rows, rest, out["resync"] = split_crc(
                data, plan.get("header") or b"", plan.get("len_bytes") or 1,
                plan.get("crc_after_payload", True), plan.get("max_payload") or 4096)
        elif mode == "raw":
            rows, rest = ([_rec(data)] if data else []), b""
        else:
            rows, rest = [], data
            out["degraded"] = "unknown-mode"
    except Exception as exc:                     # 解析永远不该把上层打挂
        rows, rest = [], data
        out["degraded"] = "exception:%s" % type(exc).__name__
    out["records"] = rows
    out["rest"] = rest
    if out["resync"]:
        out["degraded"] = out["degraded"] or "resync"
    return out


def parse_text_fields(record_text, fields=None):
    """把一条文本记录按"名字=值"或 CSV 拆成字段（统计层用）。

    缺失字段返回 absent（**不填 0**，统计时分母要减掉它）。
    """
    if isinstance(record_text, bytes):
        record_text = record_text.decode("utf-8", "replace")
    text = str(record_text or "").strip()
    out = {}
    for spec in (fields or []):
        key = spec if isinstance(spec, str) else str(spec.get("key") or "")
        if not key:
            continue
        match = re.search(r"\(?\b%s\b\)?\s*[=:]\s*(-?\d+(?:\.\d+)?)" % re.escape(key), text)
        out[key] = float(match.group(1)) if match else None
    return out
