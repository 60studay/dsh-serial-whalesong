# -*- coding: utf-8 -*-
"""stc8g.py —— STC8G 系列冷启动烧录（可移植，随插件一起分发）

为什么放在 flash/ 目录
    这里是"MCU 烧录"能力的统一入口（L5 规划项）：
        flash/stc8g.py     ← 本文件：STC8G/STC8H（冷启动，走 stcgal）
        flash/stm32.py     ← 以后：STM32（走 st-flash / openocd / 串口 ISP）
        flash/common.py    ← 以后：找端口、找工具、进度、结果结构
    统一约定：`python flash/<芯片>.py --help` 就能看用法，换电脑能直接跑。

设计原则（很重要）
    1) 不写死路径、不写死 COM 号
    2) 工具按顺序找：命令行参数 → PATH → 常见安装位置 → python -m
    3) 只做"能不能烧"和"烧成功没有"，不做花哨 UI
    4) 失败要说人话 + 给下一步（断电重上电 / 换口 / 装 stcgal）

用法
    python flash/stc8g.py --list                 # 看有哪些串口
    python flash/stc8g.py --hex LED.hex          # 烧一个现成 hex（自动找 CH340）
    python flash/stc8g.py --hex LED.hex --com COM7
    python flash/stc8g.py --demo                 # 打印将要执行的命令，不真烧

依赖
    stcgal（pip install stcgal）。找不到时会给安装提示。
"""
import argparse
from serial_bridge.swallow import swallow
import glob
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VENDOR = os.path.join(ROOT, "vendor", "pyserial-3.5")
if os.path.isdir(VENDOR) and VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)


def list_ports():
    """列出串口；优先用 pyserial，没有就退回系统命令。"""
    out = []
    try:
        from serial.tools import list_ports as lp
        for p in lp.comports():
            out.append((p.device, p.description or ""))
        return out
    except Exception as exc:  swallow("stc8g.py:49", exc)
    if os.name == "nt":
        return []
    for pattern in ("/dev/ttyUSB*", "/dev/ttyACM*", "/dev/cu.usbserial*"):
        for dev in sorted(glob.glob(pattern)):
            out.append((dev, "serial"))
    return out


def find_ch340():
    for dev, desc in list_ports():
        d = desc.upper()
        if "CH340" in d or "USB-SERIAL" in d or "STC" in d:
            return dev
    return None


def find_stcgal():
    """返回一个可执行的调用前缀（list）。找不到返回 None。"""
    exe = shutil.which("stcgal")
    if exe:
        return [exe]
    # Windows 上 pip --user 的 Scripts 目录经常不在 PATH
    cands = []
    home = os.path.expanduser("~")
    if os.name == "nt":
        cands += glob.glob(os.path.join(home, "AppData", "Local", "Programs", "Python", "Python*", "Scripts", "stcgal.exe"))
        cands += glob.glob(os.path.join(home, "AppData", "Roaming", "Python", "Python*", "Scripts", "stcgal.exe"))
    else:
        cands += glob.glob(os.path.join(home, ".local", "bin", "stcgal"))
    for c in cands:
        if os.path.exists(c):
            return [c]
    # 最后试 python -m stcgal
    for py in (sys.executable, "python", "python3"):
        if not py:
            continue
        try:
            r = subprocess.run([py, "-m", "stcgal", "--version"],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0 or "stcgal" in (r.stdout + r.stderr).lower():
                return [py, "-m", "stcgal"]
        except Exception:
            continue
    return None


def build_stcgal_cmd(stcgal, port, hexfile, baud=115200, proto="stc8g"):
    """按实测可用的形状构造命令：`-P stc8g -p <port> -b <baud> <hex>`

    注意：**不要加 `-t`**。`-t` 会让 stcgal 请求芯片把内部 RC 微调到指定频率，
    而 STC8G1K08A 的步进落不到 11.0592MHz，直接报
    "frequency trimming unsuccessful"。芯片现有 ~11.05MHz 够用（UART 误差 0.05%）。
    也不要加 `-a`（那是另一种"不 trim"的写法，和 -t 同时出现容易互相干扰）。
    """
    return list(stcgal) + [
        "-P", proto,
        "-p", port,
        "-b", str(baud),
        hexfile,
    ]


def main():
    ap = argparse.ArgumentParser(description="STC8G 冷启动烧录")
    ap.add_argument("--hex", help="要烧的 Intel HEX 文件")
    ap.add_argument("--com", help="串口，如 COM7 / /dev/ttyUSB0（默认自动找 CH340）")
    ap.add_argument("--baud", type=int, default=115200, help="握手后使用的波特率")
    ap.add_argument("--list", action="store_true", help="列出串口")
    ap.add_argument("--demo", action="store_true", help="只打印命令，不执行")
    ap.add_argument("--proto", default="stc8g", help="stcgal 协议名，默认 stc8g")
    ap.add_argument("--retries", type=int, default=3, help="冷启动握手的重试次数")
    args = ap.parse_args()

    if args.list:
        ports = list_ports()
        if not ports:
            print("没找到任何串口")
            return 1
        for dev, desc in ports:
            print("%-12s %s" % (dev, desc))
        return 0

    if not args.hex:
        ap.error("要 --hex <文件>（或用 --list 看串口）")
    if not os.path.exists(args.hex):
        print("找不到 hex 文件：%s" % args.hex)
        return 2

    port = args.com or find_ch340()
    if not port:
        print("没找到 CH340 串口。用 --list 看有哪些口，再 --com 指定。")
        return 2

    stcgal = find_stcgal()
    if not stcgal:
        print("没找到 stcgal。装一下：")
        print("  pip install stcgal")
        print("（装完如果还找不到，用 --com 指定口，或把 Scripts 目录加进 PATH）")
        return 2

    cmd = build_stcgal_cmd(stcgal, port, args.hex, args.baud, args.proto)
    print("端口：%s" % port)
    print("命令：%s" % " ".join(cmd))
    if args.demo:
        print("（--demo：只打印，不执行）")
        return 0

    for attempt in range(1, args.retries + 1):
        print("\n>>> 第 %d/%d 次：请把 MCU **断电再上电**（冷启动才进 bootloader）" % (attempt, args.retries))
        try:
            r = subprocess.run(cmd, timeout=90)
        except subprocess.TimeoutExpired:
            print("    超时（90 秒没握手）")
            continue
        if r.returncode == 0:
            print("\n烧录成功 ✅")
            return 0
        print("    这次没成功（退出码 %d）" % r.returncode)
        time.sleep(0.5)
    print("\n连续 %d 次失败。检查：接线(TXD/RXD 交叉、GND 共地) / 冷启动时机 / 端口是否被占用" % args.retries)
    return 1


if __name__ == "__main__":
    sys.exit(main())

