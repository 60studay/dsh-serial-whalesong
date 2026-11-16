# -*- coding: utf-8 -*-
"""任务 5 判据：8 种协议样例都必须"解出"或"明确降级"（不许硬猜）。

样例覆盖派工表点名的八类：
    文本行 / 定长 / 长度前缀 / CRC / 半包 / 粘连 / 回显 / 二进制（含 0D 0A）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import parse  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    # ① 文本行
    got = parse.parse_stream(b"OK\r\nERR ARG\r\n", {"mode": "lines"})
    check("① 文本行解出 2 条", len(got["records"]) == 2, got)
    check("① 无残留", got["rest"] == b"", got["rest"])

    # ② 定长
    got = parse.parse_stream(b"AAAABBBBCC", {"mode": "fixed", "size": 4})
    check("② 定长解出 2 条", len(got["records"]) == 2, got)
    check("② 余 2 字节留作 rest", got["rest"] == b"CC", got["rest"])

    # ③ 长度前缀：header=AA55, len 1 字节
    frame = b"\xaa\x55\x03xyz"
    got = parse.parse_stream(frame + frame, {"mode": "length_prefix",
                                             "header": b"\xaa\x55", "len_bytes": 1})
    check("③ 长度前缀解出 2 条", len(got["records"]) == 2, len(got["records"]))
    check("③ payload 正确", got["records"][0]["payload"] == b"xyz", got["records"][0])

    # ④ CRC：header=AA55, len=3, sum8
    body = b"xyz"
    good = b"\xaa\x55\x03" + body + bytes([sum(body) & 0xFF])
    got = parse.parse_stream(good * 2, {"mode": "crc", "header": b"\xaa\x55"})
    check("④ CRC 解出 2 条", len(got["records"]) == 2, len(got["records"]))
    check("④ 没有 resync", got["resync"] == 0, got["resync"])

    # ⑤ 半包：第一段只给半个帧 -> 0 条 + rest 保留
    half = parse.parse_stream(good[:3], {"mode": "crc", "header": b"\xaa\x55"})
    check("⑤ 半包不产出记录", half["records"] == [], half["records"])
    check("⑤ 半包留作 rest", half["rest"] == good[:3], half["rest"])
    # 补上后半段 -> 解出 1 条
    joined = parse.parse_stream(half["rest"] + good[3:], {"mode": "crc", "header": b"\xaa\x55"})
    check("⑤ 补齐后解出 1 条", len(joined["records"]) == 1, len(joined["records"]))

    # ⑥ 粘连：两条挤在一起，仍要解成两条
    got = parse.parse_stream(b"OK 1\r\nOK 2\r\n", {"mode": "lines"})
    check("⑥ 粘连解出 2 条", len(got["records"]) == 2, got)

    # ⑦ 回显：命令原样回来，要剔掉
    got = parse.parse_stream(b"P\r\nSTATE IDLE\r\n", {"mode": "lines"}, sent=b"P")
    check("⑦ 回显不产生记录", got["records"][0]["raw"] == b"STATE IDLE", got["records"])
    check("⑦ 只留 1 条", len(got["records"]) == 1, len(got["records"]))

    # ⑧ 二进制（含 0D 0A）：不能按行切坏
    blob = bytes([0x00, 0x0D, 0x0A, 0xFF, 0x1C])
    got = parse.parse_stream(blob, {"mode": "fixed", "size": 5})
    check("⑧ 二进制按定长解出", got["records"][0]["raw"] == blob, got["records"])
    # 同一条数据按 lines 切会碎成多段 —— 这就是"必须由 profile 指定分帧方式"的理由
    got_lines = parse.parse_stream(blob, {"mode": "lines"})
    check("⑧ 用错分帧方式会被切断（profile 必须指定分帧）",
          got_lines["rest"] != b"" or len(got_lines["records"]) != 1,
          (len(got_lines["records"]), got_lines["rest"]))

    # ⑨ 坏 CRC：明说降级，不许硬猜
    bad = b"\xaa\x55\x03xyz\x00"
    got = parse.parse_stream(bad, {"mode": "crc", "header": b"\xaa\x55"})
    check("⑨ 坏 CRC 不产出记录", got["records"] == [], got["records"])
    check("⑨ 明说降级(resync)", got["degraded_kind"] == "resync", got["degraded"])

    # ⑩ 未知模式：明说降级
    got = parse.parse_stream(b"abc", {"mode": "nonsense"})
    check("⑩ 未知模式降级", got["degraded_kind"] == "unknown-mode", got["degraded"])

    # ⑪ 缺字段不填 0
    fields = parse.parse_text_fields("P=329 T=-108", ["P", "nope"])
    check("⑪ 命中字段有值", fields["P"] == 329.0, fields)
    check("⑪ 缺字段是 None（不填 0）", fields["nope"] is None, fields)

    # ⑫ 文本按名字取值
    fields = parse.parse_text_fields("STATE IDLE\nCH1 T=100 A=0 O=78 d=0", ["T", "O", "d"])
    check("⑫ 按名字取值", fields["T"] == 100.0 and fields["O"] == 78.0, fields)

    # ⑬ 按位置取值（车底盘 $P,35,0,-1 这种纯位置格式）
    pos = parse.parse_text_fields("$P,35,0,-1", positional=("tag", "yaw", "pitch", "roll"))
    check("⑬ 按位置取值", pos["yaw"] == 35.0 and pos["roll"] == -1.0, pos)
    check("⑬ 标签列不是数值 -> None", pos["tag"] is None, pos)

    # ⑭ rest 上限：凑不齐的半个包不能无限长，且丢掉的字节要交回（不许消失）
    #    用"定长 20000 但只来了 9000 字节"制造"永远凑不齐"
    overflow = parse.parse_stream(b"x" * 9000, {"mode": "fixed", "size": 20000},
                                  rest_limit=8192)
    check("⑭ 超限标 rest_overflow", overflow["degraded_kind"] == "rest_overflow",
          overflow["degraded"])
    check("⑭ 丢掉的字节交回调用方", len(overflow.get("overflow_bytes") or b"") > 0,
          len(overflow.get("overflow_bytes") or b""))
    check("⑭ rest 清空", overflow["rest"] == b"")

    # ⑮ rest 带起点时间戳
    plan = {"mode": "crc", "header": b"\xaa\x55"}
    half = parse.parse_stream(b"\xaa\x55\x03xy", plan, rest_since_ts=0.0, now_ts=1700000000.0)
    check("⑮ rest 带起点 ts", half["rest_since_ts"] == 1700000000.0, half["rest_since_ts"])

    # ⑯ degraded 必须可诊断（不许只有原因词）
    for item in (parse.parse_stream(b"\xaa\x55\x03xyz\x00", plan),          # 坏 CRC
                 parse.parse_stream(b"abc", {"mode": "nope"})):             # 未知模式
        deg = item.get("degraded") or {}
        check("⑯ 降级带 mode_tried 和 head_hex",
              bool(deg.get("mode_tried")) and bool(deg.get("head_hex")), deg)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
