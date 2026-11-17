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


def _printable_ratio(data):
    if not data:
        return 0.0
    ok = sum(1 for b in data if 0x20 <= b < 0x7F or b in (9, 10, 13))
    return ok / float(len(data))


def pack(data, inferred=None, scene="", channel=""):
    """把一段字节整理成"问 AI"的材料。"""
    data = bytes(data or b"")
    text = data.decode("utf-8", "replace")
    question = ("这段数据我推断不出分帧方式。请根据下面的样本，给出 splitter（lines/fixed/"
                "header/raw）与 frames[]（每种报文的字段），或者明确说'需要更多样本'。")
    missing = []
    if inferred:
        if (inferred.get("mode") or "raw") == "raw":
            missing.append("分帧方式（mode=raw：没有找到稳定的分隔符/帧头/周期）")
        if not (inferred.get("positions") or {}).get("tags"):
            missing.append("报文类型与字段（没有可解析的列）")
    else:
        missing.append("任何推断结果（样本太短或没跑推断）")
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
            "\"frames\":[{\"match\":{\"tag\":\"$P\"},\"fields\":[{\"index\":1,\"name\":\"yaw\"}]}],"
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
