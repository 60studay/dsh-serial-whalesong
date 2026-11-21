# -*- coding: utf-8 -*-
"""N10 自检：用公开测试向量验算子（错了就是对不上已知值）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import ops  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # 校验：CRC16/Modbus 的公开向量 "123456789" -> 0x4B37
    check("① CRC16 公开向量", ops.crc16_modbus(b"123456789") == 0x4B37,
          hex(ops.crc16_modbus(b"123456789")))

    # 累加和 / 异或
    check("② 累加和", ops.checksum_sum(b"\x01\x02\x03") == 6, ops.checksum_sum(b"\x01\x02\x03"))
    check("② 异或", ops.checksum_xor(b"\x01\x02\x03") == 0, ops.checksum_xor(b"\x01\x02\x03"))

    # NMEA：$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47
    sentence = "GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"
    check("③ NMEA 校验", ops.nmea_checksum(sentence) == 0x47,
          hex(ops.nmea_checksum(sentence)))

    # 位域：5 -> bit0、bit2
    bits = [cell["bit"] for cell in ops.bitfield(5) if cell["set"]]
    check("④ 位域展开", bits == [0, 2], bits)

    # 定点：raw=331, scale=0.1 -> 33.1；带 offset
    check("⑤ 定点还原", abs(ops.fixed(331, 0.1) - 33.1) < 1e-9, ops.fixed(331, 0.1))
    check("⑤ 定点带偏移", abs(ops.fixed(10, 0.5, -2) - 3.0) < 1e-9, ops.fixed(10, 0.5, -2))

    # 占空比：10 个里 6 个 > 0.5
    check("⑥ 占空比", abs(ops.duty([0.1, 0.9] * 5) - 0.5) < 1e-9, ops.duty([0.1, 0.9] * 5))

    # 频率：100ms 间隔 -> 10 Hz
    check("⑦ 频率", abs(ops.freq([0, 100, 200, 300]) - 10.0) < 1e-6,
          ops.freq([0, 100, 200, 300]))

    # 去抖：1,1,1,2,2,2 -> 认可 1 然后 2
    check("⑧ 去抖", ops.debounce([1, 1, 1, 2, 2, 2], stable=3) == [1, 2],
          ops.debounce([1, 1, 1, 2, 2, 2], stable=3))

    # 丢帧率：应到 100 实到 97 -> 0.03
    check("⑨ 丢帧率", abs(ops.frame_loss_rate(100, 97) - 0.03) < 1e-9,
          ops.frame_loss_rate(100, 97))

    # 抖动：σ 与峰峰值
    got = ops.jitter([10, 10, 12, 12])
    check("⑩ 抖动", got["span"] == 2.0 and got["sigma"] > 0, got)

    # 算子表自报
    table = ops.OPERATORS()
    check("⑪ 算子表覆盖 11 项", len(table) == 11, len(table))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
