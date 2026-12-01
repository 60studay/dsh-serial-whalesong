# -*- coding: utf-8 -*-
"""S4：发送前"用前核对"（只在不带显式 com 时；有指纹才探；<=300ms；30 秒缓存）。

check(scene, device) -> {"checked": bool, "match": bool, "note": str, "evidence": str}
uiprefs.send_check_fingerprint=False 时完全不探。
"""
import io
from .swallow import swallow
import json
import os
import time

from . import fingerprint

CACHE_S = 300.0   # B48②：同一口+同一场景 5 分钟内不重复探（原来 30 秒，10 轮里会反复吃 1 秒）


def _cache_path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state",
                        "identity-check.json")


def _load(paths):
    try:
        with io.open(_cache_path(paths), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(paths, data):
    try:
        path = _cache_path(paths)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except OSError:
        pass


def check(paths, scene, device):
    """发送前核对一次"这个口上是不是这台设备"。不匹配只警告，不拦。"""
    try:
        from . import uiprefs
        if not uiprefs.read_prefs(paths).get("send_check_fingerprint", True):
            return {"checked": False, "match": True, "note": "", "evidence": ""}
    except Exception as exc:  swallow("send_check.py:47", exc)

    signature = fingerprint.signature_of(getattr(scene, "cfg", {}) or {})
    if not signature or not (signature.get("expect") or signature.get("probe")):
        return {"checked": False, "match": True, "note": "", "evidence": ""}

    _baud = int(signature.get("baud") or (getattr(scene, "cfg", {}) or {}).get("baud") or 0)
    key = "%s|%s|%s" % (getattr(scene, "name", ""), device, _baud)
    cache = _load(paths)
    hit = cache.get(key)
    if hit and (time.time() - float(hit.get("at") or 0)) < CACHE_S:
        value = dict(hit.get("value") or {})
        value.update({"probed_at": hit.get("at"), "source": "cache",
                      "age_ms": int((time.time() - float(hit.get("at") or 0)) * 1000)})
        return value

    from . import io as serial_io
    cfg = {"baud": int(signature.get("baud") or (getattr(scene, "cfg", {}) or {}).get("baud")
                       or 115200),
           "newline": "\r\n", "wait_first_byte_ms": 300, "read_timeout_ms": 300}
    text = ""
    try:
        import time as _time
        os.environ["SB_READ_LOCK_WAIT"] = "0.3"      # B49：探测不跟补采长时间抢锁
        try:
            result = serial_io.transact(cfg, device,
                                        signature.get("probe") or fingerprint.DEFAULT_PROBE)
            text = str(result.get("rx_text") or result.get("response") or "")
        finally:
            os.environ.pop("SB_READ_LOCK_WAIT", None)
    except Exception as exc:
        from .errors import BridgeError as _BE
        if isinstance(exc, _BE) and getattr(exc, "code", "") == "port_busy":
            return {"checked": False, "match": True,
                    "note": "补采正占用串口，本次跳过用前核对", "evidence": ""}
        text = ""
        evidence = "探测失败：%r" % (exc,)
    else:
        evidence = text.strip().splitlines()[-1][:60] if text.strip() else ""

    value = fingerprint.score(text, signature)
    score = float(value[0]) if isinstance(value, (tuple, list)) else float(value or 0)
    expect = [str(item) for item in (signature.get("expect") or []) if str(item).strip()]
    saw_expect = any(item in text for item in expect) if expect else (score > 0)
    if score >= 0.5 or saw_expect:
        match = True
    else:
        # B54：一条 expect 都没读到 -> 这是"没读到"，不是"不是这台设备"
        return {"checked": False, "match": True,
                "note": "这次没读到「%s」的指纹特征（设备可能正忙着上报），未判定"
                        % (getattr(scene, "name", "") or device),
                "evidence": evidence, "unknown": True}
    note = ""
    value = {"checked": True, "match": match, "note": note, "evidence": evidence,
             "probed_at": round(time.time(), 3), "source": "probe", "age_ms": 0}
    cache[key] = {"at": round(time.time(), 3), "value": value}
    _save(paths, cache)
    return value


def maybe_check(paths, scene, args):
    """S4 接线用的门面：不带显式 com 才核对；顺便把结果登记给响应层。"""
    try:
        if getattr(args, "com", ""):
            return None
        device = str((getattr(scene, "cfg", {}) or {}).get("com") or "")
        if not device:
            return None
        info = check(paths, scene, device)
        if info.get("note"):
            print(info["note"])
        if info.get("checked"):
            from . import cli_base
            cli_base.note_identity(info)
        return info
    except Exception:
        return None


def miss(paths, scene_name, device):
    """B56②：连续 2 次 ack_missing -> 清掉该 scene|device 的指纹缓存（下次强制重探）。"""
    import json as _json
    root = str((paths or {}).get("runtime_root") or ".")
    path = os.path.join(root, "state", "identity-miss.json")
    try:
        rows = {}
        if os.path.isfile(path):
            with io.open(path, encoding="utf-8-sig") as handle:
                rows = _json.load(handle) or {}
        key = "%s|%s" % (scene_name, device)
        rows[key] = int(rows.get(key) or 0) + 1
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_json.dumps(rows, ensure_ascii=False))
        if rows[key] >= 2:
            cache = _load(paths)
            for name in [item for item in cache if str(item).startswith("%s|%s|" % (scene_name, device))]:
                cache.pop(name, None)
            _save(paths, cache)
            rows[key] = 0
            with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(_json.dumps(rows, ensure_ascii=False))
    except Exception as exc:
        swallow("send_check.py:miss", exc)
