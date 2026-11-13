# -*- coding: utf-8 -*-
"""陌生设备探测（1.95 / `serial_probe`）：一条命令回答"这是什么设备"。

## 它解决什么

今天摸一块陌生的 NRF 桥，我临时写了三个脚本：听开机 banner / 扫波特率 × 探针 / 判断回声。
下次换台机器又得重写。所以固化成一条命令。

## 安全规矩（沿用 C8，别放宽）

- **默认关闭**：必须显式 `--i-know-the-risk`（工具侧 `iKnowTheRisk: true`）才真的发探针；
  不带这个参数时只**静听 banner**（不发任何字节），并明确告诉调用方"没开探针"。
- **只发只读探针**：`AT` / `V` / `ABCD` / `AA55`。**绝不**发配置类命令
  （改波特率、清配对、复位……那些在 `dangers.py` 里，这里一条都不碰）。

## 结论只有四种（不要编第五种）

| verdict | 含义 |
|---|---|
| `at-device` | 认 AT（回了 `OK` / `ERROR` / `+XXX`） |
| `echo-device` | 有回声 / 有版本号（回了 `OK VER ...` 之类） |
| `transparent-silent` | 全程静默，但**能确定不是死口**（端口打得开、没报错）→ 疑透传，需对端 |
| `no-device` | 打不开口 / 一个字节都没回来且端口都开不了 |
"""

import time

from . import io as serial_io
from .errors import BridgeError

# 波特率阶梯（顺序 = 由常见到少见；命中就停）
BAUD_LADDER = (115200, 9600, 38400, 57600, 19200, 74880, 230400, 460800)

# 只读探针表：标签 → 要发的字节；`expect_any` = 只要有任何字节回来就算"有回应"
PROBE_TABLE = (
    ("AT", b"AT\r\n"),
    ("V", b"V\r\n"),
    ("ABCD", b"ABCD\r\n"),
    ("AA55", bytes([0xAA, 0x55])),
)

AT_TOKENS = ("OK", "ERROR", "FAIL", "+NAME", "+ADDR", "+VERSION", "+BAUD")


def _kind_from_reply(text, label=""):
    """按"哪条探针回的"来分类，而不是只看回什么。

    为什么：很多设备对 `V` 就回 `OK VER ...`，光看 "OK" 会误判成 AT 设备
    （实测 STC8G：AT → `ERR CMD A`，V → `OK VER stc8g-lab v4`）。
    """
    body = (text or "").strip()
    if not body:
        return ""
    upper = body.upper()
    if label == "AT":
        if any(token in upper for token in AT_TOKENS) and "VER" not in upper:
            return "at-device"
    if "VER" in upper or "OK VER" in upper:
        return "echo-device"
    if any(token in upper for token in AT_TOKENS):
        return "at-device"
    return "echo-device"


def _listen(cfg, device, seconds):
    """静听（不发任何字节）：返回收到的文本与字节数。"""
    text = ""
    total = 0
    try:
        transport = serial_io.open_port(cfg, device)
    except BridgeError as exc:
        return {"ok": False, "kind": exc.kind, "text": "", "bytes": 0}
    try:
        deadline = time.time() + max(0.0, float(seconds))
        while time.time() < deadline:
            chunk = transport.read(256)
            if not chunk:
                time.sleep(0.02)
                continue
            total += len(chunk)
            text += chunk.decode("utf-8", errors="replace")
    finally:
        try:
            transport.close()
        except Exception:
            pass
    return {"ok": True, "text": text, "bytes": total}


def probe(cfg, device, seconds=3.0, i_know_the_risk=False, bauds=None, probes=None):
    """探测一块陌生设备。返回结构化结论（见模块文档的四种 verdict）。"""
    device = str(device or "").strip().upper()
    if not device:
        raise BridgeError("config", "要给一个口号，例如 COM10",
                          hint=["serial_list 看当前插着哪些口"])
    bauds = tuple(bauds or BAUD_LADDER)
    probes = tuple(probes or PROBE_TABLE)

    base = dict(cfg or {})
    base["com"] = device
    base["_override_com"] = device

    banner = _listen(dict(base, baud=bauds[0]), device, seconds)
    if not banner.get("ok"):
        return {
            "device": device,
            "verdict": "no-device",
            "banner": "",
            "baud_hit": 0,
            "responded": False,
            "risky": bool(i_know_the_risk),
            "tried": [],
            "note": "打不开这个口（%s）" % banner.get("kind"),
            "suggest": ["确认设备上电、USB 插好", "serial_list 看口号是否还在"],
        }

    tried = []
    hit_baud = 0
    hit_text = ""
    hit_kind = ""
    if i_know_the_risk:
        for baud in bauds:
            cfg_baud = dict(base)
            cfg_baud["baud"] = int(baud)
            cfg_baud["timeout_read_ms"] = 300
            cfg_baud["wait_first_byte_ms"] = 500
            for label, payload in probes:
                try:
                    got = serial_io.transact(
                        cfg_baud, device, payload.decode("latin1"),
                        raw_bytes=payload)
                    text = (got.get("rx_text") or "").strip()
                except BridgeError as exc:
                    tried.append({"baud": int(baud), "probe": label, "error": exc.kind})
                    continue
                except Exception:
                    continue
                tried.append({"baud": int(baud), "probe": label, "reply": text[:80]})
                if not text:
                    continue
                # 设备回"不支持这条命令"（ERR CMD / ERROR）也算"有回应"，
                # 但**别停在这里** —— 继续试下一条探针，往往能拿到真正的版本号。
                # （实测：STC8G 对 AT 回 `ERR CMD A`，对 V 才回 `OK VER ...`）
                looks_error = text.upper().startswith("ERR")
                if not hit_baud and looks_error:
                    hit_baud = int(baud)
                    hit_text = text
                    hit_kind = "echo-device"
                    continue
                if text:
                    hit_baud = int(baud)
                    hit_text = text
                    hit_kind = _kind_from_reply(text, label)
                    break
            if hit_baud:
                break

    if hit_baud:
        verdict = hit_kind or "echo-device"
        # 建议里给**可直接执行的一条调用**，别只给文案（测试方 19:45）
        from . import packs as _packs
        suggest = ["用这个波特率发正式命令：%s" % _packs.direct_call(device, hit_baud, "V"),
                   "把它写进场景配置的 baud（或直接用上面的 com+baud 发）"]
    elif not i_know_the_risk:
        verdict = "transparent-silent" if banner.get("bytes") == 0 else "echo-device"
        suggest = ["探针默认关闭：确认风险后加 --i-know-the-risk 才会真的发 AT/V",
                   "如果静默且有回声，可能是透传链路，需要对端设备"]
    else:
        verdict = "transparent-silent"
        suggest = ["所有波特率 × 探针都没回应 → 疑透传或设备在等对端",
                   "换一条线/确认设备真的上电后再试"]

    return {
        "device": device,
        "verdict": verdict,
        "banner": (banner.get("text") or "")[:200],
        "banner_bytes": int(banner.get("bytes") or 0),
        "baud_hit": hit_baud,
        "responded": bool(hit_baud) or bool(banner.get("bytes")),
        "reply": hit_text[:120],
        "risky": bool(i_know_the_risk),
        "tried": tried[:40],
        "note": "" if i_know_the_risk else "探针未开启（默认安全模式，只静听了 banner）",
        "suggest": suggest,
    }
