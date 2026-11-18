# -*- coding: utf-8 -*-
"""D/E 组判据（14:30）：seq 回绕、跨批粘包、notes source、值守复盘、wait 默认值。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import notes, raw_view, review, stats  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="de-")
    try:
        # D1：16 位计数器回绕 65281 -> 0 应算 +255，不是 -65281
        check("D1 回绕补偿", stats.wrap_delta(65281, 0) == 255.0, stats.wrap_delta(65281, 0))
        check("D1 正常跳变不受影响", stats.wrap_delta(10, 13) == 3.0)
        check("D1 8 位量程", stats.wrap_delta(250, 2, width=256) == 8.0,
              stats.wrap_delta(250, 2, width=256))
        check("D1 序列连续", [round(x) for x in stats.wrap_series([65281, 0, 3])] == [255, 3],
              stats.wrap_series([65281, 0, 3]))

        # D2：跨批粘包 "-1$P,35,0,-1" 要在 $ 处断开，尾块单独留
        rows = raw_view.lines_of([{"bytes": b"-1$P,35,0,-1\r\n$M,-1,15,10\r\n", "ts": 1}])
        texts = [row["bytes"] for row in rows]
        check("D2 粘包按 $ 断开", b"$P,35,0,-1\r" in texts, texts)
        check("D2 第二帧完整", b"$M,-1,15,10\r" in texts, texts)
        check("D2 尾块单独留", b"-1" in texts, texts)
        # 普通文本行不受影响（没有 $ 的行原样保留）
        plain = raw_view.lines_of([{"bytes": b"OK VER stc8g-lab v5\n", "ts": 1}])
        check("D2 文本行原样", plain and plain[0]["bytes"] == b"OK VER stc8g-lab v5", plain)

        # E1：notes 带 source（17:10 收窄成四类；旧值 tool 归到 page-user）
        rec = notes.append(root, "测试场", "你好", actor="human", target="ai", source="page-user")
        check("E1 source 落盘", rec.get("source") == "page-user", rec.get("source"))
        rec2 = notes.append(root, "测试场", "AI 说", actor="ai", source="cli")
        check("E1 AI 侧来源", rec2.get("source") == "cli", rec2.get("source"))

        # E2：值守结束写复盘清单
        folder = review.write_review(root, "测试场", reason="stop",
                                    extra={"值守时长": "3.0 分钟"})
        check("E2 复盘文件生成", bool(folder) and os.path.isfile(folder), folder)
        body = open(folder, encoding="utf-8").read() if folder else ""
        check("E2 写了结束原因", "stop" in body, body[:80])
        check("E2 写了时长", "3.0 分钟" in body, body[:120])
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # E3：wait 默认 120 秒 + 超时只回 no-message（看源码里的两个常量/渲染）
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "wait.js")
    src = open(js, encoding="utf-8").read()
    check("E3 默认 120 秒", "DEFAULT_WAIT_MS = 120000" in src)
    check("E3 超时不带 hint", 'timeout="true"' in src and "<hint>" not in src.split("timeout=\"true\"")[1][:200])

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
