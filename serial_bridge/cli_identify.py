# -*- coding: utf-8 -*-
"""`bridge.py identify`：这个口上**现在**插的是谁（协议指纹，第二级识别）。

用法：bridge.py identify --com COM7 [--only 场景名] [--format text|json]
不猜的时候会明确说"不像谁/多个同分"，不会硬给一个最像的。
"""
from . import fingerprint
from .swallow import swallow
from .cli_base import _ok
from .config import load_scene, list_scenes


def add_identify_parser(sub):
    node = sub.add_parser("identify")
    node.add_argument("--com", default="", help="要识别的口（比如 COM7）")
    node.add_argument("--only", default="", help="只跟这个场景比（逗号分隔可多个）")
    node.add_argument("--format", default="text", choices=["text", "json"])
    return node


def candidates_from(paths, only=""):
    """从**场景 config 里的 protocol_fingerprint** 收集候选。"""
    wanted = [item.strip() for item in str(only or "").split(",") if item.strip()]
    out = []
    for item in list_scenes(paths["common_config"], paths["protocol_root"]):
        name = str(item.get("name") or "")
        if wanted and name not in wanted:
            continue
        try:
            scene = load_scene(paths["common_config"], paths["protocol_root"], name)
            cfg = dict(getattr(scene, "cfg", {}) or {})
        except Exception:
            continue
        signature = fingerprint.signature_of(cfg)
        if not signature or not signature.get("baud") or not signature.get("expect"):
            continue
        out.append({"scene": name, "signature": signature})
    return out


def _reader(paths, com):
    from . import io as serial_io

    def probe(baud, command):
        """返回**每次尝试的回包列表**（不是第一个非空就返回）。

        2026-11-17 22:20 对面复现：先用错波特率探一次，板子会收进一堆乱字节残留在行缓冲；
        紧接着按正确速率发命令时，板子把「残留 + 命令」当一条 -> 回 "ERR CMD ?"。
        所以：① 探针前先发一个空行清行缓冲；② 两次尝试都保留，由调用方取最高分。
        """
        cfg = {"baud": int(baud), "newline": "\r\n", "wait_first_byte_ms": 500,
               "timeout_read_ms": 150, "quiet_ms": 80}
        try:
            serial_io.drain(cfg, com, duration_ms=100)
        except Exception as exc:  swallow("cli_identify.py:54", exc)
        try:                                  # ① 清行：空行 + 丢掉回包
            serial_io.transact(cfg, com, "")
        except Exception as exc:  swallow("cli_identify.py:58", exc)
        texts = []
        for _ in range(2):
            try:
                result = serial_io.transact(cfg, com, command)
            except Exception:
                texts.append("")
                continue
            text = result.get("rx_text") or result.get("response") or ""
            texts.append("".join(ch for ch in text
                                 if ch in "\r\n" or ch.isprintable()))
        return texts
    return probe


def cmd_identify(paths, args):
    com = str(getattr(args, "com", "") or "").strip()
    if not com:
        return _ok({"error": "需要 --com（比如 --com COM7）"})
    candidates = candidates_from(paths, str(getattr(args, "only", "") or ""))
    if not candidates:
        return _ok({"error": "没有任何场景配置了 protocol_fingerprint",
                    "hint": ["在场景 config.json 里加：\"protocol_fingerprint\": "
                             "{\"baud\": 115200, \"expect\": [\"OK VER\"]}"]})
    result = fingerprint.identify(candidates, _reader(paths, com))
    result["port"] = com
    if str(getattr(args, "format", "text")) == "json":
        return _ok(result)
    if result.get("scene"):
        summary = "这个口上是 %s（置信 %.2f）" % (result["scene"], result["confidence"])
    else:
        summary = "认不出是谁：%s" % (result.get("reason") or "没有匹配")
    return _ok({"summary": summary, **result})
