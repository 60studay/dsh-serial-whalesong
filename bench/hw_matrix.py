# -*- coding: utf-8 -*-
"""hw_matrix.py —— 串口能力矩阵基线测试（可移植，只依赖 pyserial）

用途
    对着一块"按命令装故障"的测试板（stc8g-lab v5），把 20 个测试点跑一遍，
    记录每个测试点**原始收到的字节、耗时、帧数、断流情况**，产出一份基线。
    以后插件做"数据处理流水线"改了什么，用同一份脚本再跑一次、对比基线即可。

为什么放插件里
    这是"给别人也能用"的能力：换台电脑、换个串口，只要板子还是这套协议，
    就能复现同一组实验。所以不写死路径、不写死 COM 号、不依赖本机安装包。

用法
    python hw_matrix.py                      # 自动找 CH340，跑全部
    python hw_matrix.py --com COM7           # 指定串口
    python hw_matrix.py --out baseline.json  # 指定输出
    python hw_matrix.py --only T1,T3,T13     # 只跑几项
    python hw_matrix.py --list               # 只列测试点

依赖
    pyserial。若没装，会尝试用插件自带的 vendor/pyserial-3.5。
"""
import argparse
from serial_bridge.swallow import swallow
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(os.path.dirname(HERE), "vendor", "pyserial-3.5")
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

try:
    import serial
    from serial.tools import list_ports
except Exception as exc:  # pragma: no cover
    raise SystemExit("需要 pyserial：pip install pyserial（或让 vendor/pyserial-3.5 在位）\n%s" % exc)


# ---------------------------------------------------------------- 测试点定义
# (id, 说明, 发送, 期望包含, 读多久ms, 是否允许超时)
TESTS = [
    ("T1",  "一问一答",          "V",         ["OK VER"], 800,  False),
    ("T2",  "超短回包",          "A",         ["ERR CMD"], 800, True),   # v5 没有 A，保留看行为
    ("T2b", "超短回包(P)",       "P",         ["OK PONG"], 800, False),
    ("T3",  "三条粘连",          "C",         ["OK NEG"], 800,  True),
    ("T3b", "粘连(专测)",        "O",         ["OK O"],   800,  True),
    ("T4",  "长回包 2200B",      "Z",         ["OK LONG END"], 3000, False),
    ("T5",  "回显 开",           "E1",        ["OK ECHO 1"], 1200, False),
    ("T5b", "回显 关",           "E0",        ["OK ECHO 0"], 1200, False),
    ("T6",  "错误回包",          "X",         ["ERR CMD"], 800, True),
    ("T7",  "慢速 2s",           "M1",        ["OK SLOW 1"], 1200, False),
    ("T7b", "慢速下一条命令",     "P",         ["OK PONG"], 3500, False),
    ("T7c", "恢复常速",           "M0",        ["OK SLOW 0"], 3500, False),
    ("T8",  "CRC 二进制帧",       "B",         [b"\xAA\x55"], 1000, False),
    ("T9",  "长度前缀帧",         "U",         [b"$LP"], 900, False),
    ("T10", "负数/定点",          "C",         ["OK NEG"], 800, True),
    ("T11", "含逗号字段",         "O",         ["note,with,comma"], 800, True),
    ("T12", "半包(20ms)",        "Q",         ["SECOND-HALF"], 1500, False),
    ("T13", "10Hz 遥测 3 秒",     "T1",        ["OK TELEM 1"], 3200, False),
    ("T13b","停遥测",             "T0",        ["OK TELEM 0"], 1200, False),
    ("T14", "100Hz 高频 1 秒",    "F1",        ["OK FAST 1"], 1500, False),
    ("T14b","停高频",             "F0",        ["OK FAST 0"], 1200, False),
    ("T15", "突发 500 行",        "W",         ["$B,499"], 6000, False),
    ("T16", "丢帧模式 3 秒",      "R1",        ["OK DROP 1"], 3200, False),
    ("T16b","停丢帧",             "R0",        ["OK DROP 0"], 1200, False),
    ("T17", "设备复位",           "*",         ["OK RESET"], 1200, False),
    ("T18", "PNG 头",            "G",         [b"\x89PNG"], 1000, False),
    ("T19", "高熵 256B",         "Y",         [], 1200, True),
]

# 这些测试点是"开了之后要连续收一段"，不是收到关键字就停
COLLECT_TESTS = {
    "T13": 3000,   # 10Hz 收 3 秒
    "T14": 900,    # 100Hz 收 0.9 秒
    "T16": 3000,   # 丢帧模式收 3 秒
}


def find_port():
    """自动找 CH340；找不到返回 None。"""
    for p in list_ports.comports():
        desc = (p.description or "").upper()
        if "CH340" in desc or "USB-SERIAL" in desc:
            return p.device
    return None


def read_until(ser, deadline, want_quiet_ms=120, want=b"", hard_stop=None):
    """读到"安静 want_quiet_ms"或超时；返回 (bytearray, 是否命中 want, 分段到达时刻)。"""
    buf = bytearray()
    stamps = []
    last_rx = time.time()
    hit = False
    while time.time() < deadline:
        chunk = ser.read(256)
        now = time.time()
        if chunk:
            buf.extend(chunk)
            stamps.append((now, len(chunk)))
            last_rx = now
            if want and want in bytes(buf):
                hit = True
                break
            if hard_stop and hard_stop in bytes(buf):
                hit = True
                break
        else:
            if buf and (now - last_rx) * 1000 >= want_quiet_ms:
                break
            time.sleep(0.002)
    return buf, hit, stamps


def analyze(data, stamps):
    """把原始字节算成几个不依赖协议的指标。"""
    total = len(data)
    if not total:
        return {"bytes": 0, "lines": 0, "ascii_ratio": 0.0, "max_gap_ms": 0,
                "frames_est": 0, "duration_ms": 0}
    printable = sum(1 for b in data if 32 <= b <= 126 or b in (9, 10, 13))
    lines = data.count(b"\n")
    gaps = [0.0]
    for i in range(1, len(stamps)):
        gaps.append((stamps[i][0] - stamps[i - 1][0]) * 1000.0)
    # 一帧的粗略估计：出现过的行首标记数（$ 开头）
    frames = data.count(b"$")
    dur = (stamps[-1][0] - stamps[0][0]) * 1000.0 if len(stamps) > 1 else 0.0
    return {
        "bytes": total,
        "lines": lines,
        "frames_est": frames,
        "ascii_ratio": round(printable / float(total), 3),
        "max_gap_ms": round(max(gaps), 1),
        "duration_ms": round(dur, 1),
        "b_per_s": round(total / (dur / 1000.0), 1) if dur > 1 else None,
    }


def run_one(ser, tid, desc, cmd, want, read_ms, allow_timeout):
    # 先复位设备状态：否则上一次测试留下的遥测流会把 rx 撑大（实测发 V 读到 2KB 遥测）
    try:
        ser.reset_input_buffer()
        ser.write(b"*\r\n")
        ser.flush()
        time.sleep(0.30)
        ser.reset_input_buffer()
    except Exception as exc:  swallow("hw_matrix.py:149", exc)
    t0 = time.time()
    if isinstance(cmd, str):
        payload = cmd.encode("ascii")
    else:
        payload = cmd
    ser.write(payload + b"\r\n")
    ser.flush()
    deadline = t0 + read_ms / 1000.0
    wants = [w if isinstance(w, bytes) else w.encode("ascii") for w in want]
    buf = bytearray()
    hit = False
    stamps = []

    collect_ms = COLLECT_TESTS.get(tid, 0)
    if collect_ms:
        # 两阶段：先确认"已开启"，再连续收 collect_ms 毫秒的数据
        for w in wants:
            sub, subhit, substamps = read_until(ser, deadline, want=w)
            buf.extend(sub)
            stamps.extend(substamps)
            if subhit:
                hit = True
                break
        t_coll = time.time()
        while (time.time() - t_coll) * 1000.0 < collect_ms:
            chunk = ser.read(256)
            now = time.time()
            if chunk:
                buf.extend(chunk)
                stamps.append((now, len(chunk)))
            else:
                time.sleep(0.002)
    elif not wants:
        # 没有期望关键字：把整个窗口读完
        sub, _h, substamps = read_until(ser, deadline, want=b"")
        buf.extend(sub)
        stamps.extend(substamps)
        hit = None
    else:
        for w in wants:
            sub, subhit, substamps = read_until(ser, deadline, want=w)
            buf.extend(sub)
            stamps.extend(substamps)
            if subhit:
                hit = True
                break
    elapsed = (time.time() - t0) * 1000.0
    if not wants:
        hit = None
    stats = analyze(bytes(buf), stamps)
    ok = True if hit is None else bool(hit)
    if allow_timeout and not hit:
        ok = True
    return {
        "id": tid, "desc": desc, "cmd": cmd if isinstance(cmd, str) else "bytes",
        "expect": [w.decode("latin-1") if isinstance(w, bytes) else w for w in want],
        "hit": hit, "ok": ok, "elapsed_ms": round(elapsed, 1),
        "stats": stats,
        "head_hex": bytes(buf[:48]).hex(" "),
        "head_text": bytes(buf[:120]).decode("utf-8", "replace").replace("\r", "\\r").replace("\n", "\\n"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--com")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", default=os.path.join(HERE, "hw_baseline.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--settle", type=float, default=0.25, help="两次测试之间的间隔秒")
    args = ap.parse_args()

    if args.list:
        for tid, desc, cmd, want, ms, allow in TESTS:
            print("%-6s %-16s %-4s expect=%s" % (tid, desc, cmd, want))
        return 0

    port = args.com or find_port()
    if not port:
        print("没找到串口（CH340）；用 --com 指定，例如 --com COM7")
        return 2

    only = set(x.strip() for x in args.only.split(",") if x.strip())
    todo = [t for t in TESTS if not only or t[0] in only]

    print("端口 %s @ %d，共 %d 项" % (port, args.baud, len(todo)))
    results = []
    with serial.Serial(port, args.baud, timeout=0.05) as ser:
        time.sleep(0.3)
        for tid, desc, cmd, want, read_ms, allow in todo:
            r = run_one(ser, tid, desc, cmd, want, read_ms, allow)
            results.append(r)
            flag = "PASS" if r["ok"] else "FAIL"
            print("  %-6s %-16s %s  %5sms  %5dB  ascii=%.2f  gap<=%.0fms" % (
                tid, desc, flag, r["elapsed_ms"], r["stats"]["bytes"],
                r["stats"]["ascii_ratio"], r["stats"]["max_gap_ms"]))
            time.sleep(args.settle)

    doc = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "port": port, "baud": args.baud,
        "board": "stc8g-lab v5", "tool": "hw_matrix.py",
        "results": results,
        "summary": {
            "total": len(results),
            "pass": sum(1 for r in results if r["ok"]),
            "fail": sum(1 for r in results if not r["ok"]),
        },
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    print("\n基线已写入 %s" % args.out)
    print("汇总：%d 项，PASS %d，FAIL %d" % (
        doc["summary"]["total"], doc["summary"]["pass"], doc["summary"]["fail"]))
    return 0 if doc["summary"]["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
