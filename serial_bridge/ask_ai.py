# -*- coding: utf-8 -*-
"""问 AI 兜底（S4b）：推断不出来时，把"值得看的那点材料"整理成一个问题交给 AI。

为什么不让程序自己硬猜
    自动推断只能认出"文本行/定长/帧头"这三类常见形状；认不出时（未知协议、加密、
    状态机）只有"看一段真实字节 + 人的领域知识"能定。这一层就是那条兜底路径：
    程序提问 -> AI（或人）回答 -> 回答写成 profile.draft.json（source=ai）。

输出（一段紧凑的问题包，不是整段原始数据）
    {"question": "...", "sample_text": ..., "sample_hex": ..., "sha256": ...,
     "infer": {...}, "missing": [...], "how_to_answer": "..."}
"""
import hashlib

MAX_TEXT = 600
MAX_HEX = 80        # 80 字节 -> 约 240 字符；再长就等于把上下文烧光了


def frames_have_fields(tags):
    """tags 里有没有"名字"（只有 changing/constant 列号不算字段结构）。"""
    for info in (tags or {}).values():
        if not isinstance(info, dict):
            continue
        for key in ("changing", "constant"):
            if info.get(key):
                return False          # 只有列号，没有名字
    return bool(tags)


def _printable_ratio(data):
    if not data:
        return 0.0
    ok = sum(1 for b in data if 0x20 <= b < 0x7F or b in (9, 10, 13))
    return ok / float(len(data))


def pack(data, inferred=None, scene="", channel="", profile=None):
    """把一段字节整理成"问 AI"的材料。

    2026-11-18 10:05（对面）：question **不能写死**。infer 已经推出 lines 时还说
    "推断不出分帧方式"，AI 照着答就白跑一轮。这里按推断结果分三种问法。
    """
    data = bytes(data or b"")
    text = data.decode("utf-8", "replace")
    inferred = inferred or {}
    mode = str(inferred.get("mode") or "raw")
    confidence = float(inferred.get("confidence") or 0)
    tags = (inferred.get("positions") or {}).get("tags") or {}
    shape = ""
    if mode == "lines":
        sep = inferred.get("sep")
        sep_text = sep.decode("latin-1") if isinstance(sep, (bytes, bytearray)) else (sep or "")
        shape = "lines（分隔符 %r）" % sep_text
    elif mode == "header":
        shape = "帧头 %s + 帧长 %s" % (inferred.get("header"), inferred.get("size"))
    elif mode == "fixed":
        shape = "定长 %s 字节" % (inferred.get("size"),)

    # 14:30（A3）：**先看 confirmed profile** —— 已经有 frames 就别再问 frames
    confirmed = (profile or {}).get("frames") or []
    missing = []
    if confirmed:
        pass                                     # 有已确认的字段结构，只问真正的缺口
    elif not tags:
        missing.append("frames/fields（每种报文的字段结构）")
    elif not frames_have_fields(tags):
        missing.append("fields（字段名）")

    if mode == "raw" or not shape:
        question = ("这段数据我**推断不出分帧方式**（没有稳定分隔符/帧头/周期）。"
                    "请根据下面的样本给出 splitter（lines/fixed/header/raw）与 frames[]。")
    elif confidence < 0.5:
        question = ("我只能**粗略猜**是 %s（置信 %.2f，样本 %d 行），请先确认或纠正分帧方式，"
                    "再给 frames[]。" % (shape, confidence, len(text.splitlines())))
    elif confirmed:
        question = ("分帧方式**已经推到** %s（置信 %.2f），而且该场景**已有 confirmed profile**"
                    "（%d 条 frame）；请只针对下面样本里对不上的部分给修正，不要重写整份。"
                    % (shape, confidence, len(confirmed)))
    else:
        question = ("分帧方式**已经推到** %s（置信 %.2f，基于 %d 行样本）；"
                    "还缺「每种报文的字段结构」，请给 frames[]（字段序号 + 名字）。"
                    % (shape, confidence, len(text.splitlines())))
    return {
        "scene": scene,
        "channel": channel,
        "question": question,
        "sample_bytes": len(data),
        "sample_lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "sample_text": text[:MAX_TEXT],
        "sample_hex": data[:MAX_HEX].hex(" "),
        "printable_ratio": round(_printable_ratio(data), 3),
        "sha256": hashlib.sha256(data).hexdigest(),
        "infer": {k: v for k, v in (inferred or {}).items()
                  if k in ("mode", "sep", "header", "size", "confidence", "reason")},
        "missing": missing,
        "how_to_answer": (
            "把答案写成 JSON，用 `bridge.py profile --action draft --scene <场景> --from <文件>` 导入；"
            "字段形状：{\"splitter\":{\"mode\":\"lines\",\"sep\":\"\\r\\n\"},"
            "\"frames\":[{\"match\":{\"tag\":\"<标签>\"},\"fields\":[{\"index\":1,\"name\":\"<字段名>\"}]}],"
            "\"notes\":\"为什么这么判\"}"
        ),
    }


def render(pack_data):
    """人话摘要（工具返回/CLI 都能用）。"""
    if not pack_data:
        return "没有材料"
    head = "问 AI：%s（%d 字节，可打印率 %.0f%%）" % (
        pack_data.get("scene") or pack_data.get("channel") or "这段数据",
        pack_data.get("sample_bytes") or 0,
        (pack_data.get("printable_ratio") or 0) * 100)
    missing = pack_data.get("missing") or []
    if missing:
        head += "\n缺：" + "；".join(missing)
    return head
