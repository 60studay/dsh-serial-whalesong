# -*- coding: utf-8 -*-
"""S2：按指纹在"已启用场景"里选场景（不带 scene 时用）。

思路（保守）：
  · 只看已启用场景（「默认」不算），只看真实 USB 口（最多 2 个，避免拖时间）
  · 每个"有指纹定义"的场景，用它的 probe 命令 + baud 在该口上探一次（300ms 超时）
  · 命中唯一且分数 >= 0.5 -> 用它；命中多个 -> 不猜，返回候选；一个都不中 -> None
  · 整段最多耗时 ~2 秒；任何异常一律放弃（退回 S1 / 纯串口）
"""
from . import fingerprint
from .errors import BridgeError  # noqa: F401  （保持一致的错误类型）

PROBE_MS = 300
MAX_PORTS = 2


def _probe(device, baud, command):
    from . import io as serial_io
    cfg = {"baud": int(baud or 115200), "newline": "\r\n",
           "wait_first_byte_ms": PROBE_MS, "read_timeout_ms": PROBE_MS}
    try:
        result = serial_io.transact(cfg, device, command)
    except Exception:
        return ""
    return str(result.get("rx_text") or result.get("response") or "")


def infer_by_fingerprint(paths):
    """返回 (scene, note, ambiguous_list)。找不出唯一答案时 scene 为 None。"""
    try:
        from . import scene_gate
        from .config import load_scene
        from .ports import real_ports, scan_ports
    except Exception:
        return None, "", []

    names = [n for n in scene_gate.enabled(paths["runtime_root"])
             if not n.startswith(".") and n != scene_gate.DEFAULT_SCENE]
    if not names:
        return None, "", []
    ports = real_ports(scan_ports())[:MAX_PORTS]
    if not ports:
        return None, "", []

    hits = []
    for name in names:
        try:
            scene = load_scene(paths["common_config"], paths["protocol_root"], name)
        except Exception:
            continue
        signature = fingerprint.signature_of(scene.cfg or {})
        if not signature or not (signature.get("expect") or signature.get("probe")):
            continue
        for port in ports:
            text = _probe(port.get("device"), signature.get("baud") or (scene.cfg or {}).get("baud"),
                          signature.get("probe") or fingerprint.DEFAULT_PROBE)
            if not text:
                continue
            value = fingerprint.score(text, signature)
            score = float(value[0]) if isinstance(value, (tuple, list)) else float(value or 0)
            if score >= 0.5:
                hits.append({"scene": name, "device": port.get("device"),
                             "score": round(score, 2)})
                break

    scenes = []
    for item in hits:
        if item["scene"] not in scenes:
            scenes.append(item["scene"])
    if len(scenes) == 1:
        note = ("没给场景：按指纹在 %s 上认出「%s」，按它使用" % (hits[0]["device"], scenes[0]))
        return scenes[0], note, []
    if len(scenes) > 1:
        return None, "", scenes
    return None, "", []
