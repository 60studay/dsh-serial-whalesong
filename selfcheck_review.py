# -*- coding: utf-8 -*-
"""E2 判据（对面 18:30）：
  ① 只在 <runtime_root>/review 下写，**当前工作目录不得新增目录**
  ② 内容不能再只有三行：要有留言数 / 观测 / 告警或时间段中的至少两项
  ③ 空 runtime_root 直接拒绝（不许写 cwd/review）
"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import notes, review  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="review-")
    cwd = os.getcwd()
    sandbox = tempfile.mkdtemp(prefix="cwd-")      # 拿临时目录当"工作目录"
    before = set(os.listdir(sandbox))
    try:
        os.chdir(sandbox)
        # 造一条留言（复盘里的"期间留言"应当数到它）
        notes.append(root, "复盘场", "这是一句人说的话", actor="human",
                     target="ai", source="page-user")

        path = review.write_review(root, "复盘场", reason="stop",
                                  extra={"值守时长": "2.0 分钟"})
        check("① 文件写在 runtime_root 下", bool(path) and path.startswith(root), path)
        check("① 工作目录没多出目录", set(os.listdir(sandbox)) == before,
              sorted(set(os.listdir(sandbox)) - before))

        body = io.open(path, encoding="utf-8").read() if path else ""
        check("② 有结束原因", "stop" in body, body[:80])
        check("② 有值守时长", "2.0 分钟" in body)
        check("② 写了期间留言数", "期间留言" in body, body)
        check("③ 内容不止三行", len(body.strip().splitlines()) >= 6,
              len(body.strip().splitlines()))

        # ③ 空路径必须拒绝
        cwd_before = set(os.listdir(sandbox))
        empty = review.write_review("", "复盘场", reason="stop")
        check("③ 空 runtime_root 返回空", empty == "", empty)
        check("③ 空 runtime_root 不写 cwd",
              set(os.listdir(sandbox)) == cwd_before, sorted(os.listdir(sandbox)))
        check("③ 仓库根没有 review 目录",
              not os.path.isdir(os.path.join(cwd, "review")), os.path.join(cwd, "review"))
    finally:
        os.chdir(cwd)
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(sandbox, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
