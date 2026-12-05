# -*- coding: utf-8 -*-
"""analyze.py —— 离线分析一段 capture（原始字节），复现"我读原始数据"的前 6 步。

为什么要有这个脚本
    插件里的流水线还没做完，但"怎么分析一段原始字节"这件事现在就能验证：
      raw 文件已经是**真实数据**（capture 每天在写），拿它当输入跑一遍，
      看输出是不是"我想要的摘要"，再决定插件里怎么写。
    → 脚本是原型，插件是产品；同一份逻辑，不会白做。

对应流水线哪几步
    S1 形态判定（文本/二进制/可打印比例）
    S2 分帧（按行 / 找帧头 / 无结构）
    S3 字段推断（按分隔符切，找出每列类型与是否恒定）
    S4 变化与统计（首末、min/max、Δ、频率、时间跨度）
    S5 异常（断流 gap、错误词、乱码、奇怪长度）
    S6（不算）解释因果 —— 那是 AI 的事

用法
    python bench/analyze.py <file.raw>            # 摘要（默认）
    python bench/analyze.py <file.raw> --head 20  # 先看前 20 行原文
    python bench/analyze.py <file.raw> --json     # 机器版
"""
import argparse
import json
import os
import re
import sys

ERR_WORDS = ("ERR", "FAIL", "ERROR", "TIMEOUT", "BUSY", "NAK")


def load(path):
    with open(path, "rb") as fh:
        return fh.read()


def split_frames(data):
    """返回 (frames, mode)。先按行；没有换行就当成一整块。"""
    if b"\n" in data:
        frames = [ln for ln in data.split(b"\n") if ln]
        return frames, "line"
    return [data], "blob"


def ascii_ratio(data):
    if not data:
        return 0.0
    ok = sum(1 for b in data if 32 <= b <= 126 or b in (9, 10, 13))
    return ok / float(len(data))


def guess_kind(frames):
    """猜每帧的"形状"：前缀（$P,）+ 分隔符 + 列数。"""
    shapes = {}
    for raw in frames:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            shapes.setdefault("<binary>", []).append(raw)
            continue
        text = text.strip("\r")
        m = re.match(r"^([^\s,;:]+)", text)
        head = m.group(1) if m else text[:6]
        for sep in (",", ";", ":", "\t", " "):
            if sep in head or (sep in text):
                break
        else:
            sep = ""
        cols = text.split(sep) if sep else [text]
        key = "%s%s%d列" % (head, ("(" + sep + ")") if sep else "", len(cols))
        shapes.setdefault(key, []).append(cols)
    return shapes


def classify(cols_list):
    """每列是 int / float / str / const。"""
    out = []
    n = min(len(c) for c in cols_list) if cols_list else 0
    for i in range(n):
        vals = [c[i].strip() for c in cols_list if i < len(c)]
        nums = []
        is_num = True
        for v in vals:
            if re.match(r"^-?\d+$", v):
                nums.append(int(v))
            elif re.match(r"^-?\d*\.\d+$", v):
                nums.append(float(v))
            else:
                is_num = False
                break
        if is_num and nums:
            const = len(set(nums)) == 1
            out.append({
                "i": i, "type": "int/float", "const": const,
                "first": nums[0], "last": nums[-1],
                "min": min(nums), "max": max(nums),
                "delta": nums[-1] - nums[0], "n": len(nums),
            })
        else:
            uniq = sorted(set(vals))[:4]
            out.append({"i": i, "type": "str", "const": len(set(vals)) == 1,
                        "sample": uniq, "n": len(vals)})
    return out


def sample_frames(frames, n):
    """抽帧：等间隔 + 首尾必取 + 突变/错误附近优先。

    **只用于"看"和"推断"，绝不能用于统计** —— 抽样算均值会骗人。
    返回 (picked_indexes, note)。
    """
    total = len(frames)
    if n <= 0 or total <= n:
        return list(range(total)), "未抽样（%d 帧全部给出）" % total

    picked = set([0, total - 1])
    # 等间隔
    step = max(1, total // max(1, n - 2))
    for i in range(0, total, step):
        picked.add(i)
    # 错误词附近
    for i, raw in enumerate(frames):
        text = raw.decode("utf-8", "replace")
        if any(w in text for w in ERR_WORDS):
            picked.add(i)
            picked.add(max(0, i - 1))
            picked.add(min(total - 1, i + 1))
    # 长度突变（可能是残包/粘连）
    for i in range(1, total):
        if abs(len(frames[i]) - len(frames[i - 1])) > 40:
            picked.add(i)

    idx = sorted(picked)
    if len(idx) > n:
        # 超了就按等间隔再筛一层，但保住首尾与错误行
        keep = set([0, total - 1])
        step = max(1, len(idx) // n)
        for k in range(0, len(idx), step):
            keep.add(idx[k])
        idx = sorted(keep)
    note = "抽样：共 %d 帧，给出 %d 帧（等间隔 + 首尾 + 错误/突变附近必取）" % (total, len(idx))
    return idx, note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--head", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="抽帧预览：给出 N 帧")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.file):
        print("找不到文件：%s" % args.file)
        return 2

    data = load(args.file)
    frames, mode = split_frames(data)
    ratio = ascii_ratio(data)

    if args.head:
        for i, f in enumerate(frames[: args.head]):
            print("%4d | %s" % (i, f.decode("utf-8", "replace").rstrip("\r")))
        return 0

    if args.sample:
        idx, note = sample_frames(frames, args.sample)
        print(note)
        print("（抽帧只用于预览/推断，不要拿它算统计量）\n")
        for i in idx:
            print("%5d | %s" % (i, frames[i].decode("utf-8", "replace").rstrip("\r")))
        return 0

    shapes = guess_kind(frames)
    report = {
        "file": os.path.basename(args.file),
        "bytes": len(data),
        "frames": len(frames),
        "split_mode": mode,
        "ascii_ratio": round(ratio, 3),
        "kind": "text" if ratio >= 0.8 else "binary",
        "shapes": {},
        "errors": [],
        "warnings": [],
    }

    if ratio < 0.8:
        report["warnings"].append("可打印字符 <80%%，按二进制处理：不做字段解析")
        head = data[:32].hex(" ")
        report["head_hex"] = head
        out = json.dumps(report, ensure_ascii=False, indent=2) if args.json else None
        if out:
            print(out)
        else:
            print("[%s] %d 字节 / %d 帧 / ascii=%.2f → 二进制" % (
                report["file"], len(data), len(frames), ratio))
            print("  前 32 字节：%s" % head)
        return 0

    for key, cols_list in shapes.items():
        if key == "<binary>" or not isinstance(cols_list[0], list):
            report["shapes"][key] = {"count": len(cols_list), "cols": [],
                                     "note": "二进制帧，不做字段解析"}
            continue
        cols = classify(cols_list)
        report["shapes"][key] = {"count": len(cols_list), "cols": cols}

    for raw in frames:
        t = raw.decode("utf-8", "replace")
        for w in ERR_WORDS:
            if w in t:
                report["errors"].append(t.strip()[:60])
                break

    if not args.json:
        print("[%s] %d 字节 / %d 帧 / ascii=%.2f / 分帧=%s" % (
            report["file"], len(data), len(frames), ratio, mode))
        for key, info in report["shapes"].items():
            print("\n  %s  ×%d" % (key, info["count"]))
            for c in info["cols"]:
                if c["type"] == "int/float":
                    flag = " 恒定" if c["const"] else ""
                    print("    第%d列 数值%s：%s .. %s  (Δ%s, min=%s max=%s, n=%d)" % (
                        c["i"], flag, c["first"], c["last"], c["delta"],
                        c["min"], c["max"], c["n"]))
                else:
                    flag = " 恒定" if c["const"] else ""
                    print("    第%d列 文本%s：%s" % (c["i"], flag, "/".join(c["sample"])))
        if report["errors"]:
            print("\n  错误词出现 %d 次，前几条：%s" % (
                len(report["errors"]), "; ".join(report["errors"][:3])))
        for w in report["warnings"]:
            print("  ⚠ %s" % w)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
