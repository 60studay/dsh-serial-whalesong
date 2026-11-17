# -*- coding: utf-8 -*-
"""协议指纹（第二级识别）判据：命中/并列/全不中三种情况都要有明确结论。

铁律：位置对上不算数；认不出就明说 ambiguous，绝不挑一个最像的。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import fingerprint  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


CAR = {"scene": "车底盘", "signature": {"baud": 38400, "expect": ["$P,", "$M,"]}}
STC = {"scene": "STC8G测试板", "signature": {"baud": 115200, "expect": ["OK VER stc8g-lab"]}}


def reader(mapping):
    def probe(baud, command):
        return mapping.get(baud, "")
    return probe


def main():
    # ① 只有 STC8G 回包 -> 认 STC8G
    got = fingerprint.identify([CAR, STC], reader({115200: "OK VER stc8g-lab v5\r\n"}))
    check("① 认对场景", got["scene"] == "STC8G测试板", got)
    check("① 不是 ambiguous", got["ambiguous"] is False, got)
    check("① 有证据", bool(got["evidence"]), got["evidence"])

    # ② 只有车底盘回包 -> 认车底盘
    got = fingerprint.identify([CAR, STC], reader({38400: "$P,35,0,-1\r\n$M,-1,15,10\r\n"}))
    check("② 认对场景", got["scene"] == "车底盘", got)

    # ③ 两个都不回 -> ambiguous，且不挑一个
    got = fingerprint.identify([CAR, STC], reader({}))
    check("③ 无回包 -> ambiguous", got["ambiguous"] is True, got)
    check("③ 不给结论", got["scene"] == "", got["scene"])
    check("③ 说明原因", "不猜" in (got.get("reason") or ""), got.get("reason"))

    # ④ 两个同时像 -> ambiguous（并列不猜）
    both = {"scene": "混合", "signature": {"baud": 9600, "expect": ["OK"]}}
    twin = {"scene": "混合2", "signature": {"baud": 9600, "expect": ["OK"]}}
    got = fingerprint.identify([both, twin], reader({9600: "OK PONG"}))
    check("④ 并列 -> ambiguous", got["ambiguous"] is True, got)
    check("④ 说明是并列", "同分" in (got.get("reason") or ""), got.get("reason"))

    # ⑤ 探针抛异常不炸，按 0 分处理
    def boom(baud, command):
        raise OSError("port busy")
    got = fingerprint.identify([CAR, STC], boom)
    check("⑤ 探针异常不炸", got["ambiguous"] is True and got["scene"] == "", got)

    # ⑥ signature_of：简写字符串与 dict 都认
    check("⑥ 字符串简写", fingerprint.signature_of(
        {"baud": 9600, "protocol_fingerprint": "OK"})["expect"] == ["OK"],
        fingerprint.signature_of({"baud": 9600, "protocol_fingerprint": "OK"}))
    check("⑥ 没配置就 None", fingerprint.signature_of({}) is None)

    # ⑦ 空回包不误判（脏数据不算命中）
    check("⑦ 空文本 0 分", fingerprint.score("", {"expect": ["OK"]}) == 0.0)

    # ⑧ 22:20：第一次被脏数据污染、第二次才干净 -> 仍要认对，并在 evidence 写明第几次
    def dirty_then_ok(baud, command):
        if baud == 115200:
            return ["ERR CMD ?", "OK VER stc8g-lab v5"]
        return ["", ""]

    got = fingerprint.identify([CAR, STC], dirty_then_ok)
    check("⑧ 脏→干净仍认对", got["scene"] == "STC8G测试板", got.get("scene"))
    check("⑧ evidence 写第 2 次命中",
          any("第 2 次命中" in line for line in got["evidence"]), got["evidence"])
    check("⑧ 保留各次得分",
          any("0.0/1.0" in line for line in got["evidence"]), got["evidence"])

    # ⑨ 两次都脏 -> 0 分、不猜
    def always_dirty(baud, command):
        return ["ERR CMD ?", "ERR CMD ?"]

    got = fingerprint.identify([CAR, STC], always_dirty)
    check("⑨ 全脏 -> 不猜", got["ambiguous"] is True and got["scene"] == "", got)

    # ⑩ score_attempts：字符串也兼容（老调用方）
    check("⑩ 字符串兼容",
          fingerprint.score_attempts("OK VER stc8g-lab", STC["signature"])[0] == 1.0)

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
