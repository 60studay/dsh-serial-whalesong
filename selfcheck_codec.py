# -*- coding: utf-8 -*-
"""自检：收发编码（1.89）。

对着测试方给的六条判据里的可离线部分逐条验：

1. GBK 字节 `D6 D0 CE C4` → 自动 → 「中文」，并标出用的是 GBK
2. UTF-8 的「中文」→ 自动 → 「中文」，标 UTF-8（行为与以前一致）
3. UTF-8 中文**拆两包**（中间隔一下）→ 拼成「中文」，不出 `�`
4. 强制 UTF-8 解 GBK 字节 → 乱码（不补救）
5. 发送：选 GBK 时「中文」→ `D6 D0 CE C4`；自动时 → UTF-8 字节
6. GB18030 覆盖 GBK 存不下的字（超集）
"""

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import codec  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, detail))


def main():
    print("=" * 70)
    print("自检：收发编码（1.89）")
    print("=" * 70)

    gbk_bytes = bytes([0xD6, 0xD0, 0xCE, 0xC4])      # 「中文」的 GBK
    utf8_bytes = "中文".encode("utf-8")

    print("\n[1] 自动模式：GBK 字节")
    text, used = codec.decode_all(gbk_bytes, "auto")
    check("GBK 字节解成「中文」", text == "中文", repr(text))
    check("标出用的是 GBK", used == "gbk", used)

    print("\n[2] 自动模式：UTF-8 字节")
    text, used = codec.decode_all(utf8_bytes, "auto")
    check("UTF-8 解成「中文」", text == "中文", repr(text))
    check("标 UTF-8", used == "utf-8", used)

    print("\n[3] 半包：UTF-8 中文拆两次喂")
    decoder = codec.StreamDecoder("auto")
    first = decoder.feed(utf8_bytes[:2])       # E4 B8 —— 少了 AD
    check("第一块不吐字符（攒着）", first == "", repr(first))
    second = decoder.feed(utf8_bytes[2:])
    check("第二块凑齐吐「中文」", second == "中文", repr(second))
    check("全程没有替换字符", "\ufffd" not in (first + second), repr(first + second))

    print("\n[3b] 半包：一次读两块中间夹着别的字节")
    decoder = codec.StreamDecoder("auto")
    got = decoder.feed(utf8_bytes[:1]) + decoder.feed(utf8_bytes[1:3]) + decoder.feed(utf8_bytes[3:])
    check("三段拼回「中文」", got == "中文", repr(got))

    print("\n[4] 强制 UTF-8 解 GBK 字节 → 乱码（不补救）")
    text, used = codec.decode_all(gbk_bytes, "utf-8")
    check("不是「中文」", text != "中文", repr(text))
    check("标 UTF-8", used == "utf-8", used)

    print("\n[5] 发送编码")
    check("选 GBK 发「中文」→ D6 D0 CE C4",
          codec.encode("中文", "gbk") == gbk_bytes, codec.encode("中文", "gbk").hex(" "))
    check("自动发「中文」→ UTF-8 字节",
          codec.encode("中文", "auto") == utf8_bytes, codec.encode("中文", "auto").hex(" "))

    print("\n[6] GB18030 是 GBK 的超集")
    # 「鿏」在 GBK 里没有，GB18030 有
    rare = "\u9fcf"
    encoded = codec.encode(rare, "gbk")
    back, used = codec.decode_all(encoded, "gbk")
    check("生僻字能编码再解回", back == rare, "%r -> %r" % (rare, back))
    check("用的仍是 GB18030 解码器", used == "gbk", used)

    print("\n[7] 模式归一化")
    check("'自动' → auto", codec.normalize_mode("自动") == "auto")
    check("'GB2312' → gbk", codec.normalize_mode("GB2312") == "gbk")
    check("'utf8' → utf-8", codec.normalize_mode("utf8") == "utf-8")
    check("空 → auto", codec.normalize_mode("") == "auto")

    print("\n[8] 纯 ASCII 不受影响")
    text, used = codec.decode_all(b"OK VER stc8g-lab v4\r\n", "auto")
    check("ASCII 原样", text == "OK VER stc8g-lab v4\r\n", repr(text))
    check("标 UTF-8", used == "utf-8", used)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
