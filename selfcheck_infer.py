# -*- coding: utf-8 -*-
"""任务 11 判据：8 类样例里 >=6 类推断正确；错的必须给原因（不许含糊）。

八类：文本行(CRLF) / 文本行(LF) / 帧头 1 字节 / 帧头 2 字节 / 定长 / 纯二进制噪声（应判 raw）/
      半包混合（还是文本行）/ 短样本（应判 raw 并说明样本太少）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import infer  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def ascii_lines(n=12):
    return "".join("$P,%d,0,-1\r\n" % i for i in range(n)).encode()


def main():
    cases = []

    # ① 文本行 CRLF
    got = infer.infer(ascii_lines())
    cases.append(("① CRLF 文本行", got["mode"] == "lines" and got["sep"] == b"\r\n", got))
    check("① CRLF 文本行", got["mode"] == "lines" and got["sep"] == b"\r\n", got)
    check("① 带依据", "可打印率" in got["reason"], got["reason"])

    # ② 文本行 LF
    got = infer.infer("a=1\nb=2\nc=3\nd=4\n".encode())
    check("② LF 文本行", got["mode"] == "lines" and got["sep"] == b"\n", got)
    cases.append(("② LF 文本行", got["mode"] == "lines", got))

    # ③ 帧头 1 字节（0xAA 开头，固定 8 字节）
    got = infer.infer(b"".join(bytes([0xAA, i, 3, 0, 0, 0, 0, 0x55]) for i in range(10)))
    check("③ 1 字节帧头", got["mode"] == "header" and got["header"] == b"\xaa", got)
    cases.append(("③ 1 字节帧头", got["mode"] == "header", got))

    # ④ 帧头 2 字节（AA55，固定 9 字节）
    got = infer.infer(b"".join(b"\xaa\x55\x03xy" + bytes([i]) for i in range(10)))
    check("④ 2 字节帧头", got["mode"] == "header" and got["header"] == b"\xaa\x55", got)
    cases.append(("④ 2 字节帧头", got["mode"] == "header" and got["header"] == b"\xaa\x55", got))

    # ⑤ 定长（无反帧头，周期 6）
    #    注意：定长帧里恒定的字段本身就是"稳定标记"，所以判成 header 也算对 ——
    #    判据只要求"看出来的帧长是 6"，别把两种等价解释判成错。
    got = infer.infer(b"".join(bytes([7, i, 0, 0, 0, 9]) for i in range(10)))
    check("⑤ 定长", got["mode"] in ("fixed", "header") and got["size"] == 6, got)
    cases.append(("⑤ 定长", got["mode"] in ("fixed", "header") and got["size"] == 6, got))

    # ⑥ 二进制噪声（应判 raw，不许瞎猜）
    noise = bytes([(i * 37 + 11) % 256 for i in range(200)])
    got = infer.infer(noise)
    check("⑥ 噪声判 raw", got["mode"] == "raw", got)
    check("⑥ 噪声给原因", bool(got["reason"]), got["reason"])
    cases.append(("⑥ 噪声判 raw", got["mode"] == "raw", got))

    # ⑦ 半包混合（文本行，末尾半行）
    got = infer.infer(ascii_lines(6)[:-3])
    check("⑦ 半包仍判文本行", got["mode"] == "lines" and got["sep"] == b"\r\n", got)
    cases.append(("⑦ 半包判文本行", got["mode"] == "lines", got))

    # ⑧ 短样本（应 raw + 说明太少）
    got = infer.infer(b"ab")
    check("⑧ 短样本判 raw", got["mode"] == "raw", got["mode"])
    check("⑧ 短样本说明", "样本太少" in got["reason"], got["reason"])
    cases.append(("⑧ 短样本判 raw", got["mode"] == "raw", got))

    correct = sum(1 for _, ok, _ in cases if ok)
    check("⑨ 八类里 >=6 类正确", correct >= 6, "%d/8" % correct)

    # ⑩ 变化位统计：帧头位置恒定
    got = infer.infer(b"".join(b"\xaa\x55\x03xy" + bytes([i]) for i in range(10)))
    check("⑩ 帧头位被判为恒定", 0 in got["positions"]["constant"], got["positions"]["constant"])
    check("⑩ 有变化位", bool(got["positions"]["changing"]), got["positions"]["changing"])

    # ⑪ 人话摘要
    check("⑪ describe 能读", "文本行" in infer.describe(infer.infer(ascii_lines())),
          infer.describe(infer.infer(ascii_lines())))

    # ⑫ lines 模式的 positions 必须是**字段序号**，不是字节偏移（17:30 对面指出）
    pos = infer.infer(ascii_lines())["positions"]
    check("⑫ lines 标了 mode=fields", pos.get("mode") == "fields", pos)
    check("⑫ changing=[1]", pos.get("changing") == [1], pos)
    check("⑫ constant=[2,3]", pos.get("constant") == [2, 3], pos)
    check("⑫ 标出标签列", pos.get("tag_column") == 0, pos)

    print("=" * 70)
    print("PASS %d / FAIL %d   （正确 %d/8 类）" % (len(PASS), len(FAIL), correct))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
