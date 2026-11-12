# -*- coding: utf-8 -*-
"""收发编码（1.89）：显示/发送的字符集处理。

## 为什么要单独一层

串口是**字节流**，一次 read 可能停在一个汉字的中间（`E4 B8` 缺 `AD`）。
以前 transport 每读到一块就 `decode('utf-8', errors='replace')` —— 半包立刻变成 `�`，
而且一旦变成 `�` 就再也拼不回去了。

所以这里用**增量解码器**：喂字节，它自己攒着凑不齐的那截，凑齐了才吐字符。

## 三种模式

| 模式 | 行为 |
|---|---|
| `auto`（默认） | **先严格 UTF-8**；解不开且错误在**缓冲区末尾**（= 半包）→ 等下一块；解不开且不在末尾 → 整段按 GB18030 解，并记下"这条按 GBK 解的" |
| `utf-8` | 只认 UTF-8；解不开就是替换字符（不补救） |
| `gbk` | 只认 GBK/GB18030 |

**绝不猜**：`auto` 只在"严格 UTF-8 失败"时才退 GBK，不是统计猜测。

## 发送

`encode(text, mode)`：`auto` = UTF-8；`utf-8`/`gbk` 照所选编码出字节。
hex 模式**完全绕过**这一层（调用方直接给 bytes）。
"""

import codecs

MODE_AUTO = "auto"
MODE_UTF8 = "utf-8"
MODE_GBK = "gbk"

# GB18030 是 GBK 的超集：同一个解码器就能覆盖"GBK 存不下的字"
GBK_CODEC = "gb18030"

MODES = (MODE_AUTO, MODE_UTF8, MODE_GBK)


def normalize_mode(mode):
    text = str(mode or "").strip().lower()
    if text in ("", MODE_AUTO, "自动"):
        return MODE_AUTO
    if text in ("utf8", "utf-8", "utf_8"):
        return MODE_UTF8
    if text in ("gbk", "gb2312", "gb18030", "cp936"):
        return MODE_GBK
    return MODE_AUTO


class StreamDecoder(object):
    """增量解码：喂 bytes，吐出"能确定"的文本。

    实例是**一路数据流一份**（一个串口会话一份）；不要跨设备复用。
    """

    def __init__(self, mode=MODE_AUTO):
        self.mode = normalize_mode(mode)
        self._pending = b""          # 还没凑齐的字节
        self.used = ""               # 上一次实际用的编码（给界面标注）
        self._utf8 = codecs.getincrementaldecoder("utf-8")()

    def feed(self, chunk):
        """喂一块字节，返回这一块能确定的文本（可能为空串）。"""
        if not chunk:
            return ""
        if self.mode == MODE_UTF8:
            self.used = "utf-8"
            try:
                return self._utf8.decode(chunk)
            except UnicodeDecodeError:
                # 强制 UTF-8：解不开就替换，不补救（对面临界：乱码就是乱码）
                self._utf8 = codecs.getincrementaldecoder("utf-8")()
                return chunk.decode("utf-8", errors="replace")
        if self.mode == MODE_GBK:
            self.used = MODE_GBK
            return self._decode_gbk_buffered(chunk)

        # auto：先攒，再严格 UTF-8；解不开看错误位置
        self._pending += bytes(chunk)
        try:
            text = self._pending.decode("utf-8")
        except UnicodeDecodeError as exc:
            # 错误发生在末尾 → 可能只是半包，继续等
            if exc.start >= max(0, len(self._pending) - 3) and exc.reason.startswith("unexpected end"):
                self.used = "utf-8"
                return ""
            # 真不是 UTF-8 → 整段按 GB18030 解
            self._pending = b""
            self.used = MODE_GBK
            return bytes(exc.object).decode(GBK_CODEC, errors="replace")
        self._pending = b""
        self.used = "utf-8"
        return text

    def _decode_gbk_buffered(self, chunk):
        """GBK 一字两字节：奇数长度就先留最后一个字节。"""
        self._pending += bytes(chunk)
        cut = len(self._pending)
        if cut % 2:
            cut -= 1
        if cut <= 0:
            return ""
        head, self._pending = self._pending[:cut], self._pending[cut:]
        return head.decode(GBK_CODEC, errors="replace")

    def flush(self):
        """收尾：把攒着的半截吐出来（替换字符），用于会话关闭。"""
        rest, self._pending = self._pending, b""
        if not rest:
            return ""
        codec = GBK_CODEC if self.used in (MODE_GBK, "gb18030") else "utf-8"
        return rest.decode(codec, errors="replace")

    def reset(self):
        self._pending = b""
        self._utf8 = codecs.getincrementaldecoder("utf-8")()
        self.used = ""


def decode_all(raw, mode=MODE_AUTO):
    """一次性解码（没有后续数据时用）。返回 (text, used_mode)。"""
    decoder = StreamDecoder(mode)
    text = decoder.feed(raw) + decoder.flush()
    return text, decoder.used or ("utf-8" if normalize_mode(mode) != MODE_GBK else MODE_GBK)


def encode(text, mode=MODE_AUTO):
    """发送：auto = UTF-8；utf-8 / gbk 照所选。解不出来就替换，不抛。"""
    picked = normalize_mode(mode)
    body = str(text or "")
    if picked == MODE_GBK:
        return body.encode(GBK_CODEC, errors="replace")
    return body.encode("utf-8", errors="replace")
