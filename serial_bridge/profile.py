# -*- coding: utf-8 -*-
"""知识库 = profile.json 的三件套管理（任务 12）：draft -> 人工确认 -> 激活。

载体（对面 18:15 定死，不另造格式）
    protocols/<场景>/profile.json   机器读：splitter + frames[] + commands[]
    protocols/<场景>/profile.draft.json   草稿：字段与 profile.json 完全相同，
                                          只多 "status":"draft"
    state/device-index.json         跨场景索引（指纹），**只在激活时写**

五条硬规矩
    ① provenance 必填：source/by/at/sample_sha256/lines/confidence
    ② profile_version 必填（整数）
    ③ 人工确认留痕：confirmed{by,at,note}，不是布尔
    ④ 合并：人工确认过的字段永不覆盖；冲突写进 conflicts[] 等人选
    ⑤ 指纹只在激活时写；draft 不写（否则把错规则绑到端口上）
"""
import json
import os
import time

PROFILE = "profile.json"
DRAFT = "profile.draft.json"
INDEX = "device-index.json"
VERSION = 2


def _read(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(tmp, path)


def profile_path(scene_dir):
    return os.path.join(scene_dir, PROFILE)


def draft_path(scene_dir):
    return os.path.join(scene_dir, DRAFT)


def index_path(paths):
    return os.path.join(paths.get("runtime_root") or "", "state", INDEX)


def build_draft(inferred, sample=None):
    """由推断结果造一份 draft（字段与正式 profile 相同 + status=draft）。"""
    sample = dict(sample or {})
    splitter = {"mode": inferred.get("mode") or "raw"}
    if inferred.get("sep"):
        # JSON 里不能放 bytes：用 latin-1 解码（可无损往返），写进文件后仍是 "\r\n"
        sep = inferred["sep"]
        splitter["sep"] = sep.decode("latin-1") if isinstance(sep, (bytes, bytearray)) else str(sep)
    if inferred.get("header"):
        header = inferred["header"]
        splitter["header"] = (header.hex(" ") if isinstance(header, (bytes, bytearray))
                              else str(header))
    if inferred.get("size"):
        splitter["size"] = inferred["size"]
    return {
        "profile_version": VERSION,
        "status": "draft",
        "splitter": splitter,
        "frames": [],
        "provenance": {
            "source": "inferred",
            "by": "infer v1",
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "sample_sha256": sample.get("sha256") or "",
            "sample_head_hex": sample.get("head_hex") or "",
            "lines": int(sample.get("lines") or 0),
            "confidence": float(inferred.get("confidence") or 0),
        },
    }


def merge(existing, incoming):
    """把推断结果并进已有 profile：人工确认过的字段不覆盖，冲突单列。"""
    existing = dict(existing or {})
    incoming = dict(incoming or {})
    merged = dict(existing)
    conflicts = list(existing.get("conflicts") or [])
    for key, value in incoming.items():
        if key in ("conflicts", "confirmed", "provenance", "profile_version", "status"):
            continue
        if key not in existing:
            merged[key] = value
            continue
        current = existing[key]
        # 人工确认过的（confirmed 里有这个键，或该键没被标成 inferred）一律保留
        confirmed_keys = set((existing.get("confirmed") or {}).get("fields") or [])
        if key in confirmed_keys:
            if current != value:
                conflicts.append({"key": key, "kept": current, "offered": value})
            continue
        merged[key] = value
    if conflicts:
        merged["conflicts"] = conflicts
    return merged


def write_draft(scene_dir, inferred, sample=None, existing=None):
    """写 draft（不写指纹、不碰正式 profile）。返回 draft 的 dict。"""
    base = existing if existing is not None else _read(profile_path(scene_dir)) or {}
    if base:
        draft = merge(base, build_draft(inferred, sample))
        draft["status"] = "draft"
        draft["profile_version"] = VERSION
        if "provenance" not in draft:
            draft["provenance"] = build_draft(inferred, sample)["provenance"]
    else:
        draft = build_draft(inferred, sample)
    _write(draft_path(scene_dir), draft)
    return draft


def activate(paths, scene_dir, baud=0, by="human", note=""):
    """把 draft 提升成正式 profile，并写指纹。返回 (ok, 说明)。"""
    draft = _read(draft_path(scene_dir))
    if not draft:
        return False, "没有 profile.draft.json（先跑 profile --action draft）"
    out = dict(draft)
    out["status"] = "confirmed"
    out["profile_version"] = VERSION
    out["confirmed"] = {"by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "note": note}
    _write(profile_path(scene_dir), out)
    # ⑤ 指纹只在激活时写
    prov = out.get("provenance") or {}
    head = str(prov.get("sample_head_hex") or "").replace(" ", "")[:8]
    if baud and head:
        index = _read(index_path(paths)) or {}
        index["%d_%s" % (int(baud), head)] = {
            "scene": os.path.basename(os.path.normpath(scene_dir)),
            "profile_version": VERSION,
            "confidence": float(prov.get("confidence") or 0),
        }
        _write(index_path(paths), index)
    try:
        os.remove(draft_path(scene_dir))
    except OSError:
        pass
    return True, "已激活：%s（指纹%s）" % (PROFILE, "已写" if (baud and head) else "未写（缺 baud/head）")


def describe(result):
    """一句话人话。"""
    if not result:
        return "没有 profile"
    status = result.get("status") or "confirmed"
    splitter = result.get("splitter") or {}
    prov = result.get("provenance") or {}
    parts = [status, "v%s" % (result.get("profile_version") or "?")]
    if splitter:
        parts.append("分帧 %s" % (splitter.get("mode") or "?"))
    if prov.get("confidence"):
        parts.append("置信 %.2f" % prov["confidence"])
    if result.get("conflicts"):
        parts.append("冲突 %d 条待人工选" % len(result["conflicts"]))
    return "；".join(parts)
