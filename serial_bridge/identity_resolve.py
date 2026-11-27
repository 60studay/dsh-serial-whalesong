# -*- coding: utf-8 -*-
"""S5 身份优先：用"指纹/波特率"决定用哪个口、哪个速率，口号降级。

apply(paths, scene, args)：
  · 显式 --com/--baud：完全照办，一次都不探（人的指定最权威）
  · 场景有指纹：真实 USB 口（最多 2 个）× 候选波特率（场景声明的档优先，再常见档）
    每口最多 2 次探测；命中 -> 改写 scene.cfg 的 com/baud，缓存 state/port-ident.json 30 秒
  · 没指纹 / 认不出：不动（按配置走），必要时打一行"没认出来，按配置"
  · 全失败：不动，让下游照旧报错（错误里带上试过的口与档）
整段上限 ~3 秒；缓存命中 ~0 开销。
"""
import io
import json
import os
import time

from . import fingerprint

# 按"常见度"排：绝大多数开发板 / CH340 设备是 115200
CANDIDATE_BAUDS = (115200, 9600, 38400, 57600, 19200)
CACHE_S = 30.0
MAX_PORTS = 2
MAX_TRIES_PER_PORT = 4


def _cache_path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state",
                        "port-ident.json")


def _load_cache(paths):
    try:
        with io.open(_cache_path(paths), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(paths, data):
    try:
        path = _cache_path(paths)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except OSError:
        pass


def _probe(device, baud, command, expect=None):
    from . import io as serial_io
    cfg = {"baud": int(baud), "newline": "\r\n",
           "wait_first_byte_ms": 300, "read_timeout_ms": 300}
    if expect:
        # 首探：等到期望行才算收到（否则读到的是别的设备的遥测噪声）
        cfg["expect"] = expect
        cfg["read_timeout_ms"] = 500
    try:
        result = serial_io.transact(cfg, device, command)
    except Exception:
        return ""
    return str(result.get("rx_text") or result.get("response") or "")


def _score(text, signature):
    value = fingerprint.score(text, signature)
    if isinstance(value, (tuple, list)):
        return float(value[0] or 0)
    return float(value or 0)


def resolve(paths, scene):
    """返回 {"device","baud","source","note","tried"}；不改配置。"""
    cfg = dict(getattr(scene, "cfg", {}) or {})
    signature = fingerprint.signature_of(cfg)
    scene_baud = int(cfg.get("baud") or 0)
    tried = []
    if not signature:
        return {"device": "", "baud": scene_baud, "source": "config",
                "note": "", "tried": tried}

    key = "|".join([str(getattr(scene, "name", "")),
                    str(signature.get("probe") or ""),
                    str(signature.get("baud") or scene_baud)])
    cache = _load_cache(paths)
    hit = cache.get(key)
    if hit and (time.time() - float(hit.get("at") or 0)) < CACHE_S:
        cached_baud = int(hit.get("baud") or 0)
        cached_note = ("按缓存的识别结果使用 %s @ %d（30 秒内已确认）"
                       % (hit.get("device", ""), cached_baud))
        return {"device": hit.get("device", ""), "baud": cached_baud,
                "source": "ident-cache", "note": cached_note, "tried": tried}

    try:
        from .ports import real_ports, scan_ports
        ports = real_ports(scan_ports())[:MAX_PORTS]
    except Exception:
        ports = []
    command = signature.get("probe") or fingerprint.DEFAULT_PROBE
    bauds = []
    for value in [int(signature.get("baud") or scene_baud)] + list(CANDIDATE_BAUDS):
        if value and value not in bauds:
            bauds.append(value)

    for port in ports:
        device = port.get("device") or ""
        probes = 0
        for baud in bauds:
            if probes >= MAX_TRIES_PER_PORT:
                break       # 预算按"探测次数"算，不是"取候选表前 N 个"
            probes += 1
            expect = signature.get("expect") if probes == 0 else None
            text = _probe(device, baud, command, expect)
            noise = len(str(text or "").strip())
            score = _score(text, signature)
            tried.append({"device": device, "baud": baud, "score": round(score, 2),
                          "noise_bytes": noise})
            if score >= 0.5:
                cache[key] = {"device": device, "baud": baud, "at": round(time.time(), 3)}
                _save_cache(paths, cache)
                note = ("按识别到的 %s @ %d 使用（场景写的是 %s @ %s）"
                        % (device, baud, cfg.get("com") or "未写",
                           scene_baud or "未写"))
                return {"device": device, "baud": baud, "source": "identity",
                        "note": note, "tried": tried}

    return {"device": "", "baud": scene_baud, "source": "config",
            "note": "没认出来，按配置走", "tried": tried}


def apply(paths, scene, args):
    """S5 接线门面：不带显式 com/baud 时用识别结果改写 scene.cfg。"""
    try:
        if str(getattr(args, "com", "") or "") or int(getattr(args, "baud", 0) or 0):
            return None
        info = resolve(paths, scene)
        if info.get("device") and info.get("source") in ("identity", "ident-cache"):
            scene.cfg["com"] = info["device"]
            scene.cfg["baud"] = int(info.get("baud") or scene.cfg.get("baud") or 115200)
            # S5：让下游（/status 的 port_source、返回里的 note）知道"这是识别来的"
            scene.cfg["_port_source"] = info["source"]
            print(info["note"])
            from . import cli_base
            cli_base.note_identity({"checked": True, "match": True,
                                    "note": info["note"], "source": info["source"]})
        elif info.get("note"):
            print(info["note"])
        return info
    except Exception:
        return None
