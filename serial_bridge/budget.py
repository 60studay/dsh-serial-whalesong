# -*- coding: utf-8 -*-
"""B 修正（对面 01:10）：累计预算必须**跨进程持久**，按天计。

问题：之前 session 默认是 pid，CLI 每次调用都从 0 开始 -> 20K 上限等于不存在。

现在：
  · state/read-budget.json 存 {date, chars, calls, updated_at}
  · 每次读取先原子加；当天累计 >= 20K 就只给路径 + 行号区间
  · 日期变了自动归零（每天 00:00）
  · 用户可 reset()（页面「其他设置」按钮 / CLI）
"""
import io
import json
import os
import time

CAP_CHARS = 800
SESSION_CAP = 20000
BUDGET_FILE = "read-budget.json"


def _today():
    return time.strftime("%Y-%m-%d")


def _path(runtime_root):
    return os.path.join(str(runtime_root or "."), "state", BUDGET_FILE)


def _load(runtime_root):
    try:
        with io.open(_path(runtime_root), encoding="utf-8") as handle:
            data = json.load(handle) or {}
    except (OSError, ValueError):
        data = {}
    if str(data.get("date")) != _today():
        data = {"date": _today(), "chars": 0, "calls": 0}
    return data


def _save(runtime_root, data):
    path = _path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def status(runtime_root):
    data = _load(runtime_root)
    return {"date": data.get("date"), "chars": int(data.get("chars") or 0),
            "calls": int(data.get("calls") or 0), "cap": SESSION_CAP,
            "left": max(0, SESSION_CAP - int(data.get("chars") or 0)),
            "line": "今天已读 %d / %d 字符（%d 次）"
                    % (int(data.get("chars") or 0), SESSION_CAP, int(data.get("calls") or 0))}


def reset(runtime_root):
    _save(runtime_root, {"date": _today(), "chars": 0, "calls": 0,
                         "reset_at": round(time.time(), 3)})
    return status(runtime_root)


def allow(text, runtime_root, session="", file_path="", line_range="", ref=""):
    """先抽帧到 800，再读当天累计；超了只给路径 + 行号区间。

    session 参数保留兼容，但**不再决定预算**（预算按天、跨进程）。
    """
    text = str(text or "")
    data = _load(runtime_root)
    used = int(data.get("chars") or 0)

    note = ""
    body = text
    if len(text) > CAP_CHARS:
        rows = text.splitlines()
        keep = max(2, CAP_CHARS // 60)
        head, tail = rows[:keep], rows[-keep:]
        dropped = max(0, len(rows) - len(head) - len(tail))
        body = "\n".join(head + ["…（省 %d 行，原文见 %s）" % (dropped, file_path or "文件")] + tail)
        if len(body) > CAP_CHARS:
            body = body[:CAP_CHARS]
        note = ("正文 %d 字符超过单次上限 %d，已抽帧（省 %d 行）"
                % (len(text), CAP_CHARS, dropped))

    if used + len(body) > SESSION_CAP:
        _save(runtime_root, dict(data, calls=int(data.get("calls") or 0) + 1,
                                 blocked_at=round(time.time(), 3)))
        return {"text": "", "blocked": True, "file": str(file_path or ""),
                "lines": str(line_range or ""),
                "note": "今天已读 %d/%d 字符，不再给正文；看文件：%s（%s）。"
                        "要清空读「其他设置」里的清空读取预算"
                        % (used, SESSION_CAP, file_path or "?", line_range or "全部"),
                "ref": str(ref or "")}

    _save(runtime_root, dict(data, chars=used + len(body),
                             calls=int(data.get("calls") or 0) + 1))
    return {"text": body, "blocked": False, "file": str(file_path or ""),
            "note": note, "ref": str(ref or "")}
