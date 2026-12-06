# -*- coding: utf-8 -*-
"""串口扫描与自动匹配（v2 交接文档 3.1）。

匹配顺序是硬性要求：
  match_vid_pid → match（描述模糊） → com（精确号）
并且**永远先扫描**：config里写了 com 也不能跳过扫描，因为 COM 号会变。

**歧义时 com 是收窄依据**（以前不是，这是个真 bug）：
以前 com 只在"第 3 步"生效，而同型号多块板子的歧义在第 1 步（VID:PID）就抛错了，
于是错误提示让用户"把 com 写成具体的串口号"——用户照做了，**还是同样的错**。
现在每个"多块命中"的分支都会先用 com 收窄一次，再决定报不报歧义。

自动纠正：config写 COM7，但按 match 找到 CH340 在 COM9 → 用 COM9 并注明。

注意：本模块不认识任何具体设备。CH340 / CP210x 之类只出现在注释里当例子，
真正的规则来自场景config的 match / match_vid_pid 字段。
"""

import io
import time

from .swallow import swallow
from .errors import BridgeError, port_label

# 网页波特率下拉框的候选值。放在这里（而不是 supervisor）是因为
# web_handler（路由层）也要用，而路由层不该反过来依赖业务层。
BAUD_CHOICES = [9600, 19200, 38400, 57600, 74880, 115200, 230400, 250000, 460800, 921600]


def _load_serial():
    try:
        import serial  # noqa: F401
        from serial.tools import list_ports
        return serial, list_ports
    except ImportError:
        raise BridgeError(
            "config",
            "pyserial 没有加载成功。",
            hint=[
                "插件自带的 pyserial 在 vendor/pyserial-3.5",
                "若手工运行 bridge.py，请设置 PYTHONPATH 指向该目录，或 pip install pyserial",
            ],
        )


# 扫口缓存：Windows 上枚举 + 查描述要 100~300ms，而页面每 700ms 拉一次 /status。
# 不缓存的话 /status 从 ~10ms 涨到 ~150ms，页面明显发顿（用户 23:5x 的实际体感）。
# 1 秒 TTL：刚插上的设备最多晚 1 秒出现，换来的手感提升值这个价。
_SCAN_CACHE = {"at": 0.0, "data": None}
_SCAN_TTL_S = 1.0


def scan_ports(force=False):
    """返回当前所有串口的结构化列表（device / description / vid_pid / serial_number）。

    `force=True` 跳过缓存（"AI 自动选择"这种明确要现况的地方用）。
    """
    now = time.time()
    if not force and _SCAN_CACHE["data"] is not None and now - _SCAN_CACHE["at"] < _SCAN_TTL_S:
        return [dict(item) for item in _SCAN_CACHE["data"]]
    _serial, list_ports = _load_serial()
    result = []
    for port in list_ports.comports():
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        vid_pid = ""
        if vid is not None and pid is not None:
            vid_pid = "%04X:%04X" % (vid, pid)
        result.append({
            "device": getattr(port, "device", "") or "",
            "description": getattr(port, "description", "") or "",
            "vid_pid": vid_pid,
            "serial_number": getattr(port, "serial_number", "") or "",
            # 1.102：两个 CH340 克隆片没有序列号，**USB 物理位置**是唯一稳定的身份
            "location": str(getattr(port, "location", "") or ""),
            "hwid": str(getattr(port, "hwid", "") or ""),
        })
    result.sort(key=lambda item: _port_sort_key(item["device"]))
    _SCAN_CACHE["at"] = time.time()
    _SCAN_CACHE["data"] = [dict(item) for item in result]
    return result


def _port_sort_key(device):
    """COM10 排在 COM9 后面，而不是字典序的 COM10 < COM9。"""
    digits = "".join(ch for ch in device if ch.isdigit())
    prefix = "".join(ch for ch in device if not ch.isdigit())
    return (prefix, int(digits) if digits else 0, device)


def _normalize_vid_pid(value):
    text = str(value or "").strip().upper().replace("0X", "")
    if ":" in text:
        left, right = text.split(":", 1)
        return "%s:%s" % (left.strip(), right.strip())
    return text


def _match_by_location(ports, wanted):
    """按 USB 物理位置匹配（`LOCATION=1-9` 里的 `1-9`）。

    为什么需要：CH340 克隆片没有序列号，`match_vid_pid` 只能"拒答"；
    但同一根线插同一个 USB 口，位置永远不变 —— 这是唯一稳的身份。
    """
    target = str(wanted or "").strip()
    if not target:
        return []
    return [p for p in ports if str(p.get("location") or "").strip() == target]


def _match_by_vid_pid(ports, wanted):
    target = _normalize_vid_pid(wanted)
    if not target:
        return []
    return [p for p in ports if _normalize_vid_pid(p.get("vid_pid")) == target]


def _match_by_description(ports, wanted):
    needle = str(wanted or "").strip().lower()
    if not needle:
        return []
    hits = []
    for port in ports:
        haystack = " ".join([
            port.get("description", ""),
            port.get("device", ""),
            port.get("serial_number", ""),
        ]).lower()
        if needle in haystack:
            hits.append(port)
    return hits


def _match_by_device(ports, wanted):
    target = str(wanted or "").strip().lower()
    if not target:
        return []
    return [p for p in ports if p.get("device", "").lower() == target]


def _available_hint(ports):
    if not ports:
        return ["no serial device detected"]
    return ["当前可用串口：" + "、".join(port_label(p)["device"] for p in ports)]


def _match_by_serial(ports, wanted):
    target = str(wanted or "").strip().lower()
    if not target:
        return []
    return [p for p in ports
            if str(p.get("serial_number") or "").strip().lower() == target]


def real_ports(ports):
    """只留**真实的 USB 串口**，把蓝牙/虚拟串口挡在外面。

    为什么必须挡：Windows 上一对蓝牙虚拟口是没有 VID:PID 的，而且一插就两三个。
    旧代码用 `len(ports) == 1` 做"只有一个设备就自动纠正"，
    用户机器上有 7 个口（6 个蓝牙）→ 这个条件**永远不成立** → 换 USB 口后彻底失效。

    判据：有 VID:PID 才算真设备；描述里带蓝牙/Bluetooth 的一律排除。
    """
    out = []
    for port in ports:
        if not str(port.get("vid_pid") or "").strip():
            continue
        desc = str(port.get("description") or "").lower()
        if "蓝牙" in desc or "bluetooth" in desc:
            continue
        out.append(port)
    return out


def _guess(port, source):
    return {
        "device": port["device"],
        "description": port.get("description", ""),
        "vid_pid": port.get("vid_pid", ""),
        "source": source,
        "note": "",
    }


def guess_port(cfg, ports=None):
    """config解析不出来时**真的去猜**该用哪个口；猜不出来返回 None。

    这是按钮叫「AI 自动选择」该有的行为：config写死 COM7、设备却被 Windows
    换成了 COM10 时，用户期待它去找，而不是把候选列在错误信息里然后不动。

    顺序：match_serial（芯片唯一）→ match_vid_pid → match → 只剩一个真实 USB 串口。
    **只在真实 USB 串口里猜**，蓝牙虚拟口不参与（见 real_ports）。
    """
    ports = scan_ports() if ports is None else ports
    real = real_ports(ports)

    # D3（17:10）：示例场景（config 里 auto_match=false）不参与自动匹配 ——
    # 它们写的是 match="CH340"，一插板就变成"7 个场景抢 COM7"。
    if cfg.get("auto_match") is False:
        return None

    hits = _match_by_serial(real, cfg.get("match_serial"))
    if len(hits) == 1:
        return _guess(hits[0], "match_serial")

    hits = _match_by_vid_pid(real, cfg.get("match_vid_pid"))
    if len(hits) == 1:
        return _guess(hits[0], "match_vid_pid")

    hits = _match_by_description(real, cfg.get("match"))
    if len(hits) == 1:
        return _guess(hits[0], "match")

    if len(real) == 1:
        return _guess(real[0], "only_usb_port")

    return None


def resolve_port(cfg):
    """H16-lite-2：先按原规则解析，再统一补“原口不在场”的说明（一条路管全部匹配分支）。"""
    resolved = _resolve_port_impl(cfg)
    try:
        wanted = str(cfg.get("com") or "").strip()
        device = str(resolved.get("device") or "")
        if wanted and device and device.upper() != wanted.upper():
            present = any(str(item.get("device") or "").strip().upper() == wanted.upper()
                          for item in scan_ports())
            if not present:
                resolved = dict(resolved)
                resolved["note"] = ("原口不在了：场景里写的 %s 当前不存在，已改用 %s（按 %s 匹配）"
                                    % (wanted, device, resolved.get("source") or "自动"))
    except Exception:
        pass
    return resolved


def _resolve_port_impl(cfg):
    """按 3.1 的顺序解析出真正要用的串口。

    返回 dict：
      device        最终使用的串口（如 COM9）
      description   该串口的描述
      vid_pid
      source        命中的规则：match_vid_pid / match / com / only_port
      note          需要告知用户的变化，例如"已从 COM7 自动切换到 COM9"
    解析不出来时抛 BridgeError（含候选与建议）。
    """
    ports = scan_ports()
    wanted_com = str(cfg.get("com") or "").strip()
    wanted_desc = str(cfg.get("match") or "").strip()
    wanted_vid_pid = str(cfg.get("match_vid_pid") or "").strip()
    wanted_serial = str(cfg.get("match_serial") or "").strip()

    # 0) **页面上明确选的口，优先级最高**（用户 11-09 现场：在页面选了 COM3，
    #    场景config写着 match=CH340，结果报"没找到匹配的 CH340" —— 人已经指名道姓了，
    #    再用匹配规则去否决他，就是"选了没用"）。
    #    仍然先确认这个口号现在真的存在；不存在就走下面的匹配/报错流程。
    if cfg.get("_override_com"):
        pinned_com = str(cfg.get("_override_com")).strip().upper()
        pinned = [item for item in ports
                  if str(item.get("device") or "").strip().upper() == pinned_com]
        # 1.105：override 也要跟"位置memory/config"对一下账。
        # 换了 USB 口以后，旧 override 会指向一个已经不是那块板子的口 ——
        # 以前它优先级最高、无条件生效，于是 status 认 COM11、send 认 COM10，两边打架。
        # 组 1（23:20）：**显式给 com 就是最高优先级**，不跟位置memory对账。
        # 用户/工具指名道姓说 COM11，就发 COM11 —— 否则"明明回了 OK VER 却被位置诊断拦掉"。
        if cfg.get("_explicit_com"):
            if len(pinned) == 1:
                return _resolved(pinned[0], "override", "")
        wanted_loc_override = str(cfg.get("match_location") or cfg.get("_last_location") or "").strip()
        if len(pinned) == 1:
            # 2026-11-14 用户："**我选了就该用它**"。以前这里把"和config里的 USB 位置不一致"
            # 判成"过期 override"直接**否掉**，于是下拉框选了 COM10、发送却还回到 COM7 ——
            # 用户的话是"只能识别到一个，我连选的机会都没有了"。
            # 现在：人的显式选择照样生效，只把不一致如实写进 note（不改人的决定）。
            note = ""
            actual_loc = str(pinned[0].get("location") or "").strip()
            if wanted_loc_override and actual_loc and actual_loc != wanted_loc_override:
                note = ("你选的 %s 在 USB 位置 %s，而场景config记的是 %s —— 这次就按你选的发"
                        % (pinned[0].get("device"), actual_loc, wanted_loc_override))
            resolved = _resolved(pinned[0], "override", "")
            if note:
                resolved["note"] = note
            return resolved

    # 用户指定的 com（config 里的 com / --com）= **最高优先**（用户 23:34 明确要求）：
    # 口在就用它，不跟位置memory对账；口不在才往下降级（位置 → vid_pid → 描述）。
    wanted_com_missing = False
    if wanted_com:
        named = _match_by_device(ports, wanted_com)
        if named:
            return _resolved(named[0], "com", wanted_com)
        # 2026-11-14 22:40（对面抓到的回归）：`--com` 是**显式指名道姓**，
        # 这个口号现在没有设备就该直接说 no_device，**不许**再掉进下面的位置诊断
        # 去报 location_changed（"上次这个场景用 USB 位置 1-3.1 没设备了"——
        # 用户明明指着 COM10，却被一句历史位置拦住）。
        if cfg.get("_explicit_com"):
            raise BridgeError(
                "no_device",
                "there is no %s port right now." % wanted_com,
                hint=["serial_list 可以看到当前插着哪些串口",
                      "拔插后 Windows 可能换号；要按位置找就用「AI 自动选择」",
                      "检查线是否插好、驱动是否正常"],
            )
        wanted_com_missing = True       # 写了这个口但它不在：降级时要如实说
        try:
            import json as _json
            import os as _os
            _path = _os.path.join(str(cfg.get("runtime_root") or ""), "state", "port-bauds.json")
            if _os.path.isfile(_path):
                _data = _json.load(io.open(_path, encoding="utf-8-sig")) or {}
                if _data.pop(str(wanted_com).upper(), None) is not None:
                    with io.open(_path, "w", encoding="utf-8", newline="\n") as _h:
                        _json.dump(_data, _h, ensure_ascii=False)
        except Exception as exc:  swallow("ports.py:297", exc)

    # 0.5) **按 USB 物理位置**（1.102）：CH340 克隆片没序列号，这是唯一稳的身份。
    #      两种来源：场景config `match_location`，或上次成功收发时记住的 `last_location`。
    wanted_location = str(cfg.get("match_location") or "").strip()
    if not wanted_location:
        wanted_location = str(cfg.get("_last_location") or "").strip()
        location_from = "memory"
    else:
        location_from = "config"
    if wanted_location:
        hits = _match_by_location(ports, wanted_location)
        if len(hits) == 1:
            resolved = _resolved(hits[0], "match_location", wanted_com)
            if wanted_com_missing:
                resolved["note"] = ("config里写的 %s 不在了（拔插后 Windows 会换号），"
                                    "resolved to %s by USB location %s" % (wanted_com, wanted_location,
                                                              resolved["device"]))
            return resolved
        if not hits and str(cfg.get("_last_location") or "").strip():
            # 17:45 P1-3：记住的位置不在了，但同型号还有别的口时，
            # 先按"最近归谁"排除（第 ④ 级），能不打扰人就不打扰
            same_kind = []
            for item in ports:
                if not wanted_vid_pid or str(item.get("vid_pid") or "") == wanted_vid_pid:
                    if str(item.get("vid_pid") or ""):
                        same_kind.append(item)
            if len(same_kind) > 1:
                _picked = _exclude_other_scenes(cfg, same_kind)
                if _picked is not None:
                    return _picked
            # 记住的位置**不在了** → 明确说"位置变了"，不许静默错配
            raise BridgeError(
                "location_changed",
                "this scene last used USB location %s, but no port is at that location now." % wanted_location,
                hint=["did you move the cable to another USB port?",
                      "run serial_list to see the current location, then fix or clear match_location in config.json"],
            )
        if len(hits) > 1:
            raise _ambiguous(wanted_location, "match_location", hits, ports)
    # 1) VID:PID 精确匹配
    if wanted_vid_pid:
        hits = _match_by_vid_pid(ports, wanted_vid_pid)
        if len(hits) == 1:
            return _resolved(hits[0], "match_vid_pid", wanted_com)
        if len(hits) > 1:
            # 同型号有多块（比如两块 CH340）：靠序列号再分一次
            narrowed = _match_by_serial(hits, wanted_serial)
            if len(narrowed) == 1:
                return _resolved(narrowed[0], "match_serial", wanted_com)
            # 序列号没有/没配对时，再按config里的 com 收窄（不然"填 com"的建议是空的）
            pinned = _narrow_by_com(hits, wanted_com)
            if len(pinned) == 1:
                return _resolved(pinned[0], "com", wanted_com)
            # 1.102 优先级：记住的 USB 位置高于"上次用的口号"
            # （口号会随插拔顺序变，位置不会；两者冲突时以位置为准）
            preferred = (None if str(cfg.get("_last_location") or "").strip()
                         else _prefer_last_port(cfg, hits))
            if preferred is not None:
                return _resolved(preferred, "preferred:last_port", wanted_com)
            _picked = _exclude_other_scenes(cfg, hits)
            if _picked is not None:
                return _picked
            raise _ambiguous(wanted_vid_pid, "match_vid_pid", hits, ports)
            _picked = _exclude_other_scenes(cfg, hits)
            if _picked is not None:
                return _picked
        raise _ambiguous(wanted_vid_pid, "match_vid_pid", hits, ports)
        raise BridgeError(
            "no_device",
            "没找到匹配的串口（VID:PID %s）。" % wanted_vid_pid,
            hint=[
                "USB 是否插好",
                "设备管理器里有没有黄色感叹号？",
                "是不是需要装驱动？",
            ] + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )

    # 1b) 序列号精确匹配：同型号多块板子时唯一能分清的判据（换 USB 口也不变）
    if wanted_serial:
        hits = _match_by_serial(ports, wanted_serial)
        if len(hits) == 1:
            return _resolved(hits[0], "match_serial", wanted_com)
        if len(hits) > 1:
            pinned = _narrow_by_com(hits, wanted_com)
            if len(pinned) == 1:
                return _resolved(pinned[0], "com", wanted_com)
            # 1.102 优先级：记住的 USB 位置高于"上次用的口号"
            # （口号会随插拔顺序变，位置不会；两者冲突时以位置为准）
            preferred = (None if str(cfg.get("_last_location") or "").strip()
                         else _prefer_last_port(cfg, hits))
            if preferred is not None:
                return _resolved(preferred, "preferred:last_port", wanted_com)
            raise _ambiguous(wanted_serial, "match_serial", hits, ports)
        raise BridgeError(
            "no_device",
            "no serial port with serial number %s." % wanted_serial,
            hint=["is the USB plugged in?", "check the serial_number field via serial_list"]
                 + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )

    # 2) 描述模糊匹配
    if wanted_desc:
        hits = _match_by_description(ports, wanted_desc)
        if len(hits) == 1:
            return _resolved(hits[0], "match", wanted_com)
        if len(hits) > 1:
            pinned = _narrow_by_com(hits, wanted_com)
            if len(pinned) == 1:
                return _resolved(pinned[0], "com", wanted_com)
            # 1.102 优先级：记住的 USB 位置高于"上次用的口号"
            # （口号会随插拔顺序变，位置不会；两者冲突时以位置为准）
            preferred = (None if str(cfg.get("_last_location") or "").strip()
                         else _prefer_last_port(cfg, hits))
            if preferred is not None:
                return _resolved(preferred, "preferred:last_port", wanted_com)
            raise _ambiguous(wanted_desc, "match", hits, ports)
        raise BridgeError(
            "no_device",
            "没找到匹配的串口（描述里含 %s）。" % wanted_desc,
            hint=[
                "USB 是否插好",
                "设备管理器里有没有黄色感叹号？",
                "是不是需要装驱动？",
            ] + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )

    # 3) 精确 COM 号
    if wanted_com:
        hits = _match_by_device(ports, wanted_com)
        if hits:
            return _resolved(hits[0], "com", wanted_com)
        # config的号不在了 —— 拔插 USB 后 Windows 换号是常态。
        # 先看"真实 USB 串口"里是不是只剩一个（蓝牙虚拟口不算，否则永远不成立）。
        real = real_ports(ports)
        if len(real) == 1:
            resolved = _resolved(real[0], "only_usb_port", wanted_com)
            resolved["note"] = ("原口不在了：场景里写的 %s 当前不存在，临时改用唯一的 USB 口 %s（%s），"
                                "可能不是同一块板" % (wanted_com, real[0]["device"],
                                                        real[0].get("description") or "无描述"))
            return resolved
        if len(ports) == 1:
            resolved = _resolved(ports[0], "only_port", wanted_com)
            resolved["note"] = "%s is gone; only %s (%s) is present now, switched automatically" % (
                wanted_com, ports[0]["device"], ports[0].get("description") or "无描述")
            return resolved
        raise BridgeError(
            "no_device",
            "%s cannot open: that COM port does not exist right now." % wanted_com,
            hint=[
                "USB 是否插好（拔插后 Windows 可能换号）",
                "click \"AI auto-select\" to re-find it by VID:PID / serial number",
                "or pick a port by hand in the sidebar",
            ] + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )

    # N16 ②：位置对不上时，如果当前只有一个真实 USB 口，就回退用它并明说
    # （车底盘有这条，STC8G 没有 -> 同一个功能两种行为，统一到这里）
    try:
        real_now = real_ports(ports)
        if len(real_now) == 1:
            resolved = _resolved(real_now[0], "only_usb_port", wanted_com)
            resolved["note"] = ("场景写的 %s%s，但当前唯一的 USB 口是 %s（%s），已按它打开"
                                % (wanted_com or "（未指定）",
                                   " / 位置 " + wanted_location if wanted_location else "",
                                   real_now[0]["device"],
                                   real_now[0].get("description") or "无描述"))
            return resolved
    except BridgeError:
        raise

    # 4) 什么都没配    # 4) 什么都没配
    real = real_ports(ports)
    if len(real) == 1:
        resolved = _resolved(real[0], "only_usb_port", "")
        resolved["note"] = "场景没config串口，当前唯一的 USB 串口是 %s，已默认使用" % real[0]["device"]
        return resolved
    if len(ports) == 1:
        resolved = _resolved(ports[0], "only_port", "")
        resolved["note"] = "场景没config串口，当前只有 %s，已默认使用" % ports[0]["device"]
        return resolved
    if wanted_location:
        # 配了位置但那个位置现在没口：这是"位置对不上"，不是"没config"
        raise BridgeError(
            "no_device",
            "场景配置要求 USB 位置 %s，但现在没有哪个串口在那个位置。" % wanted_location,
            hint=["口换位置了吗？（换个 USB 口位置会变）",
                  "把 config.json 里的 match_location 改成现在的位置，或清掉让它重新学",
                  "serial_list 会显示每个口的位置"] + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )
    raise BridgeError(
        "config",
        "场景配置里没有指定串口（com / match / match_vid_pid / match_serial 都是空的）。",
        hint=["在这个场景的 config.json 里写 com / match / match_serial",
              "serial_list 会列出当前可用的串口"] + _available_hint(ports),
        candidates=[port_label(p) for p in ports],
    )


def _resolved(port, source, wanted_com):
    device = port["device"]
    note = ""
    if source == "match" and wanted_com and wanted_com.lower() != device.lower():
        desc = port.get("description") or "设备"
        note = "%s moved from %s to %s, switched automatically" % (desc, wanted_com, device)
    return {
        "device": device,
        "description": port.get("description", ""),
        "vid_pid": port.get("vid_pid", ""),
        "serial_number": port.get("serial_number", ""),
        "location": port.get("location", ""),
        "source": source,
        "note": note,
    }


def _narrow_by_com(hits, wanted_com):
    """同型号命中多块时，用config里写死的 `com` 再收窄一次。
    为什么需要它：错误提示一直让用户"把 com 写成其中一个具体串口号"，
    但 com 以前只在第 3 步查，而歧义在第 1/2 步就抛了 —— 用户照做仍然报同样的错。
    """
    if not wanted_com:
        return []
    wanted = wanted_com.strip().lower()
    return [p for p in hits if str(p.get("device") or "").strip().lower() == wanted]


def _prefer_last_port(cfg, hits):
    # 1.102：只要config或memory里给了 USB 位置，就不再按"上次的口号"猜
    if str(cfg.get("_last_location") or "").strip():
        return None
    """歧义时优先"这个场景上次成功的口"（1.71）。
    两块同型号 CH340 同时插着时，"按 match CH340"永远歧义 → 场景整个不能用
    （gcSTM32 那边就是被这个卡住的）。`last_port` 是这个场景上一次**真的发成功**的口，
    优先它不是猜，是"上次就这个口通的"。
    """
    try:
        wanted = str(cfg.get("_last_port") or "").strip().upper()
        if not wanted:
            return None
        for item in hits:
            if str(item.get("device") or "").strip().upper() == wanted:
                return item
    except Exception as exc:  swallow("ports.py:547", exc)
    return None


def _exclude_other_scenes(cfg, hits):
    """同型号多台时用"最近归谁"做排除（16:15 解析链第 4 步）。"""
    try:
        from . import port_history
        runtime_root = cfg.get("_runtime_root") or ""
        mine = str(cfg.get("_scene") or "")
        if not runtime_root:
            return None
        candidates = []
        for item in hits:
            device = str(item.get("device") or "").upper()
            owner = port_history.scene_of_port(runtime_root, device)
            if owner and mine and owner != mine:
                continue
            candidates.append(item)
        if len(candidates) == 1:
            resolved = _resolved(candidates[0], "exclude_other_scenes", "")
            resolved["note"] = ("同型号有 %d 台；%s 最近没被别的场景用，选它"
                                % (len(hits), candidates[0].get("device")))
            return resolved
    except Exception:
        return None
    return None


def _ambiguous(value, field, hits, ports):
    # 0 个匹配是"没找到"，不是"分不清" —— 文案必须分开（测试方 11:45 抓到的）
    if not hits:
        return BridgeError(
            "no_device",
            "没找到匹配的串口（%s=%s）。" % (field, value),
            hint=["check the device is plugged in and the driver installed",
                  "serial_list shows the current ports",
                  "or pass com to pick one port"] + _available_hint(ports),
            candidates=[port_label(p) for p in ports],
        )
    return BridgeError(
        "ambiguous_device",
        # ②⑥ 别只说"无法确定"：直接把候选点出来，并给一条能照抄的调用
        "%d ports match (%s=%s); pass com to pick one: %s"
        % (len(hits), field, value,
           " / ".join(str(item.get("device") or "") for item in hits)),
        hint=[
            "例如：serial_send(com=\"%s\", baud=115200, command=\"AT\")"
            % str((hits[0] if hits else {}).get("device") or "COM7"),
            "或把场景 config.json 的 \"com\" 写成其中一个具体串口号",
            "or use a tighter match_vid_pid / match_location",
        ] + _available_hint(ports),
        candidates=[port_label(p) for p in hits],
    )


def same_model_ports(device, ports=None):
    """和 `device` 同 VID:PID 的**其它**口（1.63）。
    为什么需要：两块 CH340 同时插着时，"场景落到 A 口、设备其实在 B 口"
    是最常见的坑。设备不回话时如果能点出"本机还有一个同型号口"，人一眼就懂了；
    只提示"波特率/接线"会让人去拆线。
    """
    try:
        current = str(device or "").strip().upper()
        listing = ports if ports is not None else scan_ports()
        mine = None
        for item in listing:
            if str(item.get("device") or "").upper() == current:
                mine = item
                break
        if not mine:
            return []
        vid_pid = _normalize_vid_pid(mine.get("vid_pid") or "")
        if not vid_pid:
            return []
        return [item for item in listing
                if str(item.get("device") or "").upper() != current
                and _normalize_vid_pid(item.get("vid_pid") or "") == vid_pid]
    except Exception:
        return []


def match_candidates(scene, ports=None):
    """这个场景**按自己的匹配条件**能命中哪些口（1.64）。
    只用来给 serial_list 的"候选"一行：说"匹配到 2 个"就该只列那 2 个，
    把 8 个口（含蓝牙虚拟口）全列出来等于没说，还会误导人去选错口。
    """
    try:
        listing = ports if ports is not None else scan_ports()
        cfg = {
            "com": str(scene.get("com") or ""),
            "match": str(scene.get("match") or ""),
            "match_vid_pid": str(scene.get("match_vid_pid") or ""),
        }
        hits = []
        wanted_vid = _normalize_vid_pid(cfg["match_vid_pid"])
        if wanted_vid:
            hits = _match_by_vid_pid(listing, wanted_vid)
        if not hits and cfg["match"]:
            hits = _match_by_description(listing, cfg["match"])
        if not hits and cfg["com"]:
            hits = _match_by_device(listing, cfg["com"])
        if not hits:
            return []                      # 没有条件/没命中 → 不装作有候选
        return [port_label(item)["device"] for item in hits]
    except Exception:
        return []


def same_model_with_locations(device, ports=None):
    """和 `device` 同型号的**其它**口，带 location（1.104 诊断用）。
    为什么需要：换 USB 口后，config里的位置指向一个空口 —— 用户看到的是
    "no response from the device"，而真正有板子的口可能就在旁边。要先能列出候选，
    才知道该探谁。
    """
    listing = ports if ports is not None else scan_ports()
    mine = None
    for item in listing:
        if str(item.get("device") or "").upper() == str(device or "").upper():
            mine = item
            break
    if mine is None:
        return []
    target_vid = _normalize_vid_pid(mine.get("vid_pid") or "")
    desc = str(mine.get("description") or "")
    out = []
    for item in listing:
        if str(item.get("device") or "").upper() == str(device or "").upper():
            continue
        if not str(item.get("vid_pid") or "").strip():
            continue                      # 只比真实 USB 串口
        if target_vid and _normalize_vid_pid(item.get("vid_pid")) == target_vid:
            out.append(item)
        elif not target_vid and desc and str(item.get("description") or "") == desc:
            out.append(item)
    return out
