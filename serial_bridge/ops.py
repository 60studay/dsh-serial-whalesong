# -*- coding: utf-8 -*-
"""N10 计算算子表（纯函数，谁都能调）。

包含：和校验 / XOR / NMEA / CRC16-Modbus / 位域 / 定点缩放 / 占空比 / 频率 / 去抖 / 丢帧率
约定：全部只做计算，不碰串口、不读写文件。
"""
import math


def checksum_sum(data, bits=8):
    """累加和（默认取低 8 位）。data 可以是 bytes 或 str。"""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data or b"")
    mask = (1 << bits) - 1
    return sum(raw) & mask


def checksum_xor(data):
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data or b"")
    value = 0
    for byte in raw:
        value ^= byte
    return value


def nmea_checksum(sentence):
    """$GPGGA,...*5B 的 "*" 之后两位；给的是 $ 与 * 之间那段。"""
    text = str(sentence or "").strip()
    if text.startswith("$"):
        text = text[1:]
    if "*" in text:
        text = text.split("*", 1)[0]
    return checksum_xor(text)


def crc16_modbus(data, initial=0xFFFF):
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data or b"")
    crc = initial
    for byte in raw:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def bitfield(value, width=None):
    """位域展开：[{bit, set}]，width 不给就按值的位宽。"""
    number = int(value)
    width = int(width or max(1, number.bit_length()))
    return [{"bit": index, "set": bool(number >> index & 1)} for index in range(width)]


def fixed(value, scale=1.0, offset=0.0):
    """定点还原：raw * scale + offset（scale=0 不合法）。"""
    scale = float(scale)
    if scale == 0:
        raise ValueError("scale 不能是 0（定点还原会失去意义）")
    return float(value) * scale + float(offset)


def duty(values, threshold=0.5):
    """占空比：序列里 > 阈值的比例（0~1）。"""
    nums = [float(value) for value in values or []]
    if not nums:
        return 0.0
    high = sum(1 for value in nums if value > float(threshold))
    return high / len(nums)


def freq(timestamps_ms):
    """频率：按相邻间隔的中位数算（Hz）；少于 2 个点返回 0。"""
    stamps = sorted(float(stamp) for stamp in timestamps_ms or [])
    if len(stamps) < 2:
        return 0.0
    gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
    gaps = [gap for gap in gaps if gap > 0]
    if not gaps:
        return 0.0
    gaps.sort()
    median = gaps[len(gaps) // 2]
    return round(1000.0 / median, 3)


def debounce(values, stable=3):
    """去抖：连续 stable 个相同值才认可，返回认可后的序列。"""
    keep = max(1, int(stable))
    out = []
    run = []
    for value in values or []:
        if run and value != run[-1]:
            run = []
        run.append(value)
        if len(run) >= keep:
            if not out or out[-1] != value:
                out.append(value)
    return out


def frame_loss_rate(expected, got):
    """丢帧率 = (期望到达 - 实际到达) / 期望到达。

    入参是**计数**（expected=100, got=97 -> 0.03），不是到达率；
    想要"到达率"请用 arrival_rate(got, expected)（=0.97）。
    """
    expected = int(expected or 0)
    got = int(got or 0)
    if expected <= 0:
        return 0.0
    loss = max(0, expected - got)
    return round(loss / float(expected), 4)


def jitter(values):
    """抖动：标准差 + 峰峰值（给便签用）。"""
    nums = [float(value) for value in values or []]
    if not nums:
        return {"sigma": 0.0, "span": 0.0}
    mean = sum(nums) / len(nums)
    sigma = math.sqrt(sum((value - mean) ** 2 for value in nums) / len(nums))
    return {"sigma": round(sigma, 3), "span": round(max(nums) - min(nums), 3)}


def OPERATORS():
    """算子表（给文档/工具层看）：名字 -> 说明。"""
    return {
        "checksum_sum": "累加和（低 8 位）",
        "checksum_xor": "异或校验",
        "nmea_checksum": "NMEA $...*hh",
        "crc16_modbus": "CRC16/Modbus",
        "bitfield": "位域展开",
        "fixed": "定点还原 raw*scale+offset",
        "duty": "占空比（>阈值比例）",
        "freq": "频率（间隔中位数）",
        "debounce": "去抖（连续 N 个相同才认）",
        "frame_loss_rate": "丢帧率",
        "jitter": "抖动 σ / 峰峰值",
    }


def arrival_rate(got, expected):
    """到达率 = 实际到达 / 期望到达（got=97, expected=100 -> 0.97）。

    与 frame_loss_rate 互为补数：arrival_rate + frame_loss_rate == 1。
    """
    expected = int(expected or 0)
    if expected <= 0:
        return 0.0
    return round(max(0, int(got or 0)) / float(expected), 4)


def loss_from_windows(per_window_counts, expected_per_window):
    """按窗口算丢帧率：per_window_counts 是每个窗口的实到数（不是期望数）。"""
    counts = [int(value) for value in per_window_counts or []]
    expected = int(expected_per_window or 0)
    if not counts or expected <= 0:
        return 0.0
    total_expected = expected * len(counts)
    return frame_loss_rate(total_expected, sum(counts))
