# -*- coding: utf-8 -*-
"""人机传话（1.100 / E11 最小版）：`logs/.runtime/notes/<场景>.jsonl`。

## 为什么要有它

现场调车时，"跑到一半想跟人说一句 / 人想跟 AI 说一句"没有通道：
AI 只能往串口发（那是给设备的），人在页面上也只能点按钮。
于是这一步只做**传话**：一行一条，落盘，AI 每轮读一次。

## 边界（测试方 21:00 定的，别扩）

- **绝不走串口**：串口只放设备命令
- 只做 `say` / `notes` + 页面一行输入；**不做** ask 弹卡、5 秒超时、实时推送
- 记录**落盘**，页面重启后还在

## 文件格式

一行一个 JSON：
```
{"seq":1,"ts":1731...,"actor":"ai|human","target":"ai|human","text":"..."}
```
`actor` = 谁说的；`target` = 给谁看（`ai` / `human`）。
"""

import io
from .swallow import swallow
import json
import os
import threading
import time

_LOCK = threading.Lock()


def safe_name(scene):
    keep = []
    for ch in str(scene or ""):
        keep.append(ch if (ch.isalnum() or ch in "-_") else "_")
    return "".join(keep) or "scene"


def notes_path(runtime_root, scene):
    return os.path.join(runtime_root, "notes", "%s.jsonl" % safe_name(scene))


SOURCES = ("page-user", "page-script", "cli", "agent")


def normalize_source(source, actor="human"):
    """把来源收敛成四类；旧值（human/ai/web/tool）也收敛，**新写入不许出现 human**。"""
    value = str(source or "").strip().lower()
    if value in SOURCES:
        return value
    # 旧值兼容：human/web -> page-user；ai -> agent；tool/script -> page-script
    if value in ("human", "web", "page"):
        return "page-user"
    if value in ("tool", "script", "page-tool"):
        return "page-script"
    if value in ("ai", "agent"):
        return "agent"
    return "page-user" if str(actor or "").lower() == "human" else "agent"


def _compat_source(record):
    """旧记录里的 source="human"/"web" 读出来当 page-user（不改盘，只影响本次调用）。"""
    if isinstance(record, dict) and str(record.get("source") or "").lower() in ("human", "web"):
        record = dict(record)
        record["source"] = "page-user"
    return record


def append(runtime_root, scene, text, actor="ai", target="human", need="info",
           options=None, source=""):
    # E1（17:10）：只有**人亲手打的**（page-user）才算"用户在说话"；
    # 脚本调 /send、CLI、AI 自己写的都不许把值守叫醒（否则脚本一刷就当成人在喊）。
    source = normalize_source(source, actor)
    # 人在说话 -> 值守顺延（别让他在忙的时候值守到点关掉）
    if str(actor) == "human" and source == "page-user":
        try:
            from . import guard as guard_mod
            guard_mod.touch(runtime_root)
        except Exception as exc:  swallow("notes.py:81", exc)
        # 值守内的"常驻对话"（用户 15:2x，照 QQ 机器人）：
        # 人往"发给 AI"里说话 = 群里有人说话 -> 叫醒 AI 一次（带节流、后台线程）
        if str(target) == "ai":
            try:
                from . import guard as guard_mod
                guard_mod.maybe_wake_on_note(runtime_root, scene, text)
            except Exception as exc:  swallow("notes.py:89", exc)
    """追加一条。返回落盘后的那条记录（带 seq / ts）。"""
    body = str(text or "").strip()
    if not body:
        raise ValueError("text 不能为空")
    actor = "ai" if str(actor).lower() == "ai" else "human"
    target = "ai" if str(target).lower() == "ai" else "human"
    path = notes_path(runtime_root, scene)
    with _LOCK:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rows = [_compat_source(r) for r in _read_rows(path)]
        record = {
            "seq": (rows[-1]["seq"] + 1) if rows else 1,
            "ts": round(time.time(), 3),
            "actor": actor,
            # E1（14:30）：这条是谁送进来的 —— human / cli / tool / script / ai
            "source": source,
            "target": target,
            "text": body,
        }
        # 16:2x：AI 可以说一句"带选项"的话，页面把选项渲染成按钮，点一下就是回话
        if options:
            record["options"] = [str(o) for o in options if str(o).strip()][:6]
        # 11:50 第 7 件：need="action" = 需要人动手（页面会响、会高亮、有"已完成"）
        if str(need or "").lower() == "action":
            record["need"] = "action"
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _read_rows(path):
    rows = []
    try:
        with open(path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue          # 半行/坏行跳过，不让一条脏数据毁掉整份记录
                if isinstance(item, dict) and "seq" in item:
                    rows.append(item)
    except OSError:
        return []
    return rows


def listing(runtime_root, scene, since=0, target=""):
    """读记录。`since` 是**序号**（不含），`target` 过滤给谁看。"""
    rows = _read_rows(notes_path(runtime_root, scene))
    wanted = str(target or "").strip().lower()
    out = []
    for item in rows:
        try:
            seq = int(item.get("seq") or 0)
        except (TypeError, ValueError):
            continue
        if seq <= int(since or 0):
            continue
        if wanted and str(item.get("target") or "").lower() != wanted:
            continue
        out.append(item)
    return out


READ_FILE = "notes-read.json"


def _read_path(runtime_root):
    return os.path.join(runtime_root, "state", READ_FILE)


def mark_read(runtime_root, scene, seq=0):
    """记下"AI 刚刚读过留言"（11:50 第 8 件：让用户知道 AI 在不在听）。

    工作区级，不按场景分：换场景还是同一个值。
    """
    payload = {"last_read_at": round(time.time(), 3),
               "scene": str(scene or ""), "seq": int(seq or 0)}
    path = _read_path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass
    return payload


def last_read_seq(runtime_root):
    """AI 上次读到哪一条（返回 seq，读不到返回 0）。

    为什么需要（2026-11-15 22:5x 实测 bug）：cmd_wait 原来不给 since 时把
    "当前最新一条"当起点，于是**轮到我已经写入、但我还没读过的话全被跳过** ——
    正好是"我干活时你说话，回头 wait 却拿不到"的那种漏。
    """
    try:
        with io.open(_read_path(runtime_root), encoding="utf-8-sig") as handle:
            return int(json.load(handle).get("seq") or 0)
    except (OSError, ValueError):
        return 0


def last_read_at(runtime_root):
    try:
        with io.open(_read_path(runtime_root), encoding="utf-8-sig") as handle:
            return float(json.load(handle).get("last_read_at") or 0)
    except (OSError, ValueError):
        return 0.0


def annotate(runtime_root, scene, seq, suffix):
    """给某条 note 补一句尾注（P0-2：发送失败时**同一条**标出来，不留重复行）。"""
    if not seq:
        return False
    path = notes_path(runtime_root, scene)
    try:
        lines = io.open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return False

    target_text = ""
    rows = []
    for line in lines:
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    for row in rows:
        if row.get("seq") == seq:
            target_text = str(row.get("text") or "")
            break
    if not target_text:
        return False

    out, changed = [], False
    for row in rows:
        text = str(row.get("text") or "")
        if row.get("seq") == seq and not changed:
            row["text"] = text + " " + str(suffix)
            row["failed"] = True
            out.append(row)
            changed = True
            continue
        # 早前有一次"另开一行"的写法留下了重复：同文本且带尾注的另一行，丢掉
        if text.startswith(target_text) and str(suffix) in text and row.get("seq") != seq:
            continue
        out.append(row)
    if not changed:
        return False
    with _LOCK:
        try:
            io.open(path, "w", encoding="utf-8", newline="\n").write(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n")
        except OSError:
            return False
    return True
