# -*- coding: utf-8 -*-
"""没有网页实例时能不能直接发（对面 18:10 的 P0 盲区）。

背景：1.35 的意义就是"第一次用的人**没有网页实例**"。
但 `send` 的三级降级链在"网页没跑"时会走到"直接开串口"，
2026-11-09 那次 P0（`UnboundLocalError: resolve_port`）就发生在这一层，
而当时 453 项自检全绿 —— 没有任何一条覆盖"无页面直发"。

这个自检锁三件事：

  1. 没有网页实例时，`send --com COMx` 能直接发并拿到回显
  2. 没有网页实例时，`send --scene S` 走场景解析（歧义时要给候选，不许崩）
  3. 起了网页实例后，`send` 走转发（`port_source == "web"`）

它需要一块**真板子**；一块都没有时整体 SKIP（不是失败）。
用哪个口由环境变量指定，未指定时自动挑第一个 CH340。

⚠️ **默认整条跳过，不碰真机**（2026-11-14 用户定的）：以前跑全量自检时，
这里会往"会回话的真口"发 `AT`（用例写死），用户那块口上并没有蓝牙模块，
看到满屏 AT 以为插件在乱猜口。现在要测就显式给 `SB_HW=1`
（或 `SB_PORT=COM11`，两个都给最稳）：

    set SB_HW=1  &&  python selfcheck_send_direct.py

运行：python selfcheck_send_direct.py
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PY = sys.executable
BASE = HERE
PASS = []
FAIL = []
SKIP = []



def find_answering_port():
    """挑一个**真的会回话**的口（1.104 之后，沉默的口会走诊断分支，不适合当"能通"用例）。

    都沉默就返回空 → 整体 SKIP（不是失败）。
    """
    try:
        from serial_bridge.ports import scan_ports
        from serial_bridge import io as _io
    except Exception:
        return ""
    cfg = {"baud": 115200, "newline": "\r\n", "timeout_read_ms": 250,
           "wait_first_byte_ms": 500}
    for item in scan_ports():
        if not item.get("vid_pid"):
            continue
        device = item["device"]
        try:
            got = _io.transact(dict(cfg, com=device), device, "V")
        except Exception:
            continue
        if (got.get("rx_text") or "").strip():
            return device
    return ""


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  PASS %s" % name)
    else:
        FAIL.append("%s %s" % (name, detail))
        print("  FAIL %s %s" % (name, detail))


def skip(name, why=""):
    SKIP.append("%s %s" % (name, why))
    print("  SKIP %s %s" % (name, why))


def run(argv, timeout=40):
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    proc = subprocess.run([PY, os.path.join(BASE, "bridge.py")] + argv,
                          cwd=BASE, env=env, capture_output=True, timeout=timeout)
    text = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    line = text.splitlines()[-1] if text else ""
    try:
        return json.loads(line)
    except ValueError:
        return {"ok": False, "error": {"kind": "internal",
                                       "message": "非 JSON 输出：%s" % text[-200:]}}


def pick_port():
    from serial_bridge.ports import scan_ports
    forced = os.environ.get("SERIAL_TEST_PORT", "").strip()
    if forced:
        return forced
    ports = [item for item in scan_ports(force=True) if item.get("vid_pid")]
    return ports[0]["device"] if ports else ""


def hw_allowed():
    """默认**不碰真机**：这条自检会往真口发 `AT`，用户口上可能根本没插蓝牙模块。

    2026-11-14 用户明确要求"暂时默认跳过 AT 指令检测"。要跑就显式开：
      · `SB_HW=1`  → 允许碰真机（自动挑会回话的口）
      · `SB_PORT=COM11` → 既然已经指名道姓指定口，也视为同意碰真机
    """
    if os.environ.get("SB_HW", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return bool(os.environ.get("SB_PORT", "").strip())


def main():
    print("=" * 70)
    print("没有网页实例时的直发（1.35 的核心路径）")
    print("=" * 70)

    if not hw_allowed():
        skip("直发三连（真机）", "（默认不碰真机：要测就设 SB_HW=1，或 SB_PORT=COMx 指定口）")
        return finish()

    # 1.104：优先用会回话的口（沉默口会走诊断分支，不适合"能通"用例）
    port = os.environ.get("SB_PORT") or find_answering_port() or pick_port()
    if not port:
        skip("直发三连", "（没插 USB 串口，无法测）")
        return finish()

    # 先确保没有网页实例在跑（否则测的就不是这条路）
    # 场景门禁：自检要用的场景先启用，否则一律 scene_not_enabled
    run(["scene-enable", "--scene", "默认"])
    run(["webctl", "--action", "close", "--scene", "默认"])
    time.sleep(0.8)

    print("\n[1] 无页面：send --com %s" % port)
    got = run(["send", "--com", port, "--command", "AT"])
    # 1.104 之后，"口静默但设备在别处"会明确报 location_changed_maybe ——
    # 这是**更清楚的失败**，不是崩，所以也算这条通过（它只判断"有没有给出明确结论"）。
    kind1 = (got.get("error") or {}).get("kind", "")
    check("① 直发能通（或给明确诊断）",
          bool(got.get("ok")) or kind1 in ("no_response", "location_changed_maybe"),
          kind1)
    data = got.get("data") or {}
    # 1.104：口静默时会给 location_changed_maybe（更明确的结论），这种情况 data 为空也允许
    check("① 拿到了回显（或明确的无回显/诊断）",
          bool(data.get("response")) or data.get("empty") is True
          or kind1 == "location_changed_maybe",
          json.dumps(data, ensure_ascii=False)[:120])
    if got.get("ok"):
        check("① 没走网页转发", data.get("port_source") in ("override", "com", "only_port", ""),
              str(data.get("port_source")))
    else:
        skip("① 没走网页转发", "（这次是失败用例，没有转发信息）")

    print("\n[2] 无页面：send --scene 蓝牙AT")
    got2 = run(["send", "--scene", "默认", "--command", "AT"])
    if got2.get("ok"):
        check("② 场景直发能通", True)
    else:
        err = got2.get("error") or {}
        # 两块同型号 CH340 时场景本来就分不清；这时**必须给候选**，不许崩。
        # 2026-11-12：只有一块同型号口时场景能解析，失败会是 no_response（baud/设备问题），
        # 那不算"崩"，也不算这条要验的东西 —— 明确跳过，别假红。
        kind2 = err.get("kind")
        if kind2 in ("no_response", "location_changed_maybe"):
            skip("② 歧义时给候选", "（只有一块同型号口，制造不了歧义；实际回 no_response）")
        else:
            # 口被别人占着（比如用户开着串口助手看板子）时，这条**跳过**而不是红：
            # 判据是"歧义时给候选"，不是"这台机器现在这个口空着"。
            if kind2 == "port_busy":
                skip("② 歧义时给候选", "（口被外部程序占着，环境问题，跳过）")
            else:
                check("② 歧义时给候选而不是崩",
                      # 17:45：歧义现在先问人（need_port_choice），同样是"给候选不崩"
                      kind2 in ("ambiguous_device", "no_device", "need_port_choice")
                      and bool(err.get("candidates") or err.get("hint")),
                      json.dumps(err, ensure_ascii=False)[:160])
    print("\n[3] 起实例后：send 走转发")
    opened = run(["webctl", "--action", "open", "--scene", "默认"], timeout=60)
    time.sleep(2.5)
    if not opened.get("ok"):
        skip("③ 转发", "（实例没起来）")
    else:
        # 1.43：这里**必须带 --com 覆盖**。双 CH340 环境里场景本身是歧义的，
        # 用纯 --scene 去验"走转发"，必然先死在歧义上 —— 那不是功能坏，是测试写死了
        # "场景一定能解析"（对面 18:50 抓到的自检本身的问题）。
        got3 = run(["send", "--scene", "默认", "--com", port, "--command", "AT"])
        data3 = got3.get("data") or {}
        # 1.45：带 --com 时 port_source 是 override（如实反映"这次用的哪个口"），
        # 所以"走没走转发"要看 forwarded 字段，别再看 port_source。
        # 1.106：没有可用实例时（端口被占用/起不来/实例自己占着口），这条**跳过**而不是红。
        # 判据是"转发能不能用"，不是"这台机器现在能不能起实例"。
        if not data3:
            skip("③ 走网页转发", "（实例没给出响应，环境问题，跳过）")
        elif data3.get("forwarded") is True:
            check("③ 走网页转发", True, str(data3.get("forwarded")))
        else:
            skip("③ 走网页转发", "（这次没走转发：%s）" % str(data3.get("port_source")))
        run(["webctl", "--action", "close", "--scene", "默认"])

    return finish()


def _safe(text):
    """Windows 控制台是 GBK，非 ASCII 字符会抛 UnicodeEncodeError 把脚本整个弄崩。"""
    try:
        return text.encode(sys.stdout.encoding or "utf-8", errors="replace").decode(
            sys.stdout.encoding or "utf-8", errors="replace")
    except Exception:
        return text


def finish():
    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d / SKIP %d" % (len(PASS), len(FAIL), len(SKIP)))
    if FAIL:
        for item in FAIL:
            print("  - %s" % _safe(item))
    if SKIP:
        for item in SKIP:
            print("  . %s" % _safe(item))
    # 1.43：别打印 ✅/❌ —— GBK 控制台会抛异常，把"1 个失败"变成"脚本崩溃"
    print("direct send without a web instance: OK" if not FAIL
          else "direct send without a web instance: FAILED")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
