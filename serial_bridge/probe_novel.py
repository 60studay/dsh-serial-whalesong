# -*- coding: utf-8 -*-
"""陌生设备探测（1.95 / `serial_probe`）：一条命令回答"这是什么设备"。

## 它解决什么

今天摸一块陌生的 NRF 桥，我临时写了三个脚本：听开机 banner / 扫波特率 × 探针 / 判断回声。
下次换台机器又得重写。所以固化成一条命令。

## 安全规矩（沿用 C8，别放宽）

- **默认关闭**：必须显式 `--i-know-the-risk`（工具侧 `iKnowTheRisk: true`）才真的发探针；
  不带这个参数时只**静听 banner**（不发任何字节），并明确告诉调用方"没开探针"。
- **只发只读探针**：`AT` / `V` / `ABCD` / `AA55`。**绝不**发config类命令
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
from .swallow import swallow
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


READABLE_TOKENS = ("OK", "ERR", "AT", "VER", "+", "$", "#", "READY")


def _readability(text):
    """回包的"像人话"程度 0~1：可打印 ASCII 占比，且含已知关键词时加成。

    为什么需要：115200 接到一台 38400 的设备上，收到的是 `\x00\xe0\xfc…` 噪声。
    旧逻辑"有字节就算设备应答"，于是永远把 115200 判成命中（测试方 20:45 抓到的误报）。
    """
    body = text or ""
    if not body.strip():
        return 0.0
    printable = sum(1 for ch in body if " " <= ch <= "~" or ch in "\r\n\t")
    ratio = printable / float(len(body))
    score = ratio
    upper = body.upper()
    if any(token in upper for token in READABLE_TOKENS):
        score += 0.25
    return min(1.0, score)


def _is_noise(text, threshold=0.75):
    """可打印占比太低 = 噪声（多半是波特率不对）。"""
    return bool((text or "").strip()) and _readability(text) < threshold


def _kind_from_reply(text, label=""):
    """按"哪条探针回的"来分类，而不是只看回什么。

    为什么：很多设备对 `V` 就回 `OK VER ...`，光看 "OK" 会误判成 AT 设备
    （实测 示例板：AT → `ERR CMD A`，V → `OK VER 示例板-lab v4`）。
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


def _hit_pattern(text):
    """从回包里挑一个像协议的证据片段（给 baud_hit 附证据用）。"""
    body = (text or "").strip()
    upper = body.upper()
    for token in ("ERR CMD", "OK VER", "OK", "READY", "ERROR"):
        if token in upper:
            return token
    printable = "".join(ch for ch in body if " " <= ch <= "~")
    return printable[:20]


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
        except Exception as exc:  swallow("probe_novel.py:122", exc)
    return {"ok": True, "text": text, "bytes": total}


# ── "猜两次不通就停"（用户 13:10 的硬规矩）────────────────────────────────
# 为什么要有它：自动识别会一直试（换口、换波特率、换探测命令），最后一次"碰巧"通，
# 人就以为它认对了；认错的时候却没人知道它试过几次。
# 规矩：同一个口的自动识别最多 2 次，每次都留证据，第 2 次失败后必须停下来问人。
MAX_IDENTIFY_ATTEMPTS = 2


def _attempt_path(runtime_root, device):
    from pathlib import Path

    safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in str(device or "unknown"))
    return Path(runtime_root) / "state" / ("identify-%s.json" % safe)


def read_attempts(runtime_root, device):
    """已经自动识别过几次（读不到就当 0 次）。"""
    import json

    if not runtime_root:
        return 0
    try:
        data = json.loads(_attempt_path(runtime_root, device).read_text(encoding="utf-8"))
        return int(data.get("attempts") or 0)
    except Exception:
        return 0


def note_attempt(runtime_root, device, evidence=None):
    """记一次失败的自动识别，返回累计次数。"""
    import json
    import time

    if not runtime_root:
        return 0
    path = _attempt_path(runtime_root, device)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        data = {"device": str(device), "attempts": 0, "evidence": []}
    data["attempts"] = int(data.get("attempts") or 0) + 1
    data["last_at"] = int(time.time() * 1000)
    if evidence:
        rows = list(data.get("evidence") or [])
        rows.append(evidence)
        data["evidence"] = rows[-2:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data["attempts"]


def clear_attempts(runtime_root, device):
    """人工指定成功后清掉计数（下次又能认两次）。"""
    if not runtime_root:
        return
    try:
        _attempt_path(runtime_root, device).unlink()
    except OSError:
        pass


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
    best = None   # 可读性最高的候选（不是按表顺序第一个有字节的）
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
                # 噪声（可打印占比太低）不算命中：多半是波特率不对
                if _is_noise(text):
                    tried.append({"baud": int(baud), "probe": label, "noise": True})
                    continue
                score = _readability(text)
                # 设备回"不支持这条命令"（ERR CMD / ERROR）也算"有回应"，
                # 但**别停在这里** —— 继续试下一条探针，往往能拿到真正的版本号。
                # （实测：示例板 对 AT 回 `ERR CMD A`，对 V 才回 `OK VER ...`）
                looks_error = text.upper().startswith("ERR")
                kind_guess = _kind_from_reply(text, label)
                better = (
                    best is None
                    or (best.get("error") and not looks_error)
                    or (bool(best.get("error")) == bool(looks_error) and score > best.get("score", 0))
                )
                if better:
                    best = {"baud": int(baud), "text": text, "kind": kind_guess,
                            "score": score, "error": looks_error, "label": label}
            if best and not best.get("error") and best.get("score", 0) >= 0.9:
                break       # 已经拿到很干净的回包，不用再往后试

    if best:
        hit_baud = int(best["baud"])
        hit_text = best["text"]
        hit_kind = best["kind"]
        evidence = {"pattern": _hit_pattern(hit_text), "printable": round(best["score"], 2),
                    "probe": best["label"]}
    else:
        evidence = {}

    if hit_baud:
        verdict = hit_kind or "echo-device"
        # 建议里给**可直接执行的一条调用**，别只给文案（测试方 19:45）
        from . import packs as _packs
        suggest = ["用这个波特率发正式命令：%s" % _packs.direct_call(device, hit_baud, "V"),
                   "把它写进场景config的 baud（或直接用上面的 com+baud 发）"]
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
        # 20:45：baud_hit 必须带证据（哪一个探针、可打印占比、命中模式），
        # 否则"噪声也算命中"这种错很难被发现
        "evidence": evidence,
        "risky": bool(i_know_the_risk),
        "tried": tried[:40],
        "noise_bauds": sorted({item["baud"] for item in tried if item.get("noise")}),
        "note": "" if i_know_the_risk else "探针未开启（默认安全模式，只静听了 banner）",
        "suggest": suggest,
    }


def require_attempts_left(runtime_root, device):
    """自动识别次数用完了就直接拒绝（"猜两次不通就停"，用户 13:10）。

    失败时抛 BridgeError(ask_human)，带 identify_attempts 和每次尝试的证据。
    """
    import json

    from .errors import BridgeError

    used = read_attempts(runtime_root, device)
    if used < MAX_IDENTIFY_ATTEMPTS:
        return used
    evidence = []
    try:
        evidence = json.loads(
            _attempt_path(runtime_root, device).read_text(encoding="utf-8")
        ).get("evidence") or []
    except Exception:
        evidence = []
    raise BridgeError(
        "ask_human",
        "already tried auto-identify %d times on %s, stopping (rule: at most %d)."
        % (used, device, MAX_IDENTIFY_ATTEMPTS),
        hint=["stop guessing: give me the port and baud rate explicitly "
              "(e.g. serial_send(com=\"COM10\", baud=38400, command=\"P\"))",
              "or tell me the board model and I will use its config"]
             + ["attempt %d: %s" % (i + 1, str(item)[:120]) for i, item in enumerate(evidence)],
        identify_attempts="%d/%d" % (used, MAX_IDENTIFY_ATTEMPTS),
        evidence=evidence,
    )
