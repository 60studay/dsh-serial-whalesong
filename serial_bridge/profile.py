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


def import_draft(scene_dir, payload, source="ai", sample=None, note=""):
    """导入一份"AI/人写好的" profile 候选（S4b 兜底回答）。

    只校验形状（splitter/frames），不做业务推断 —— 判断是提问方的责任，
    这里只保证"写进去的东西能被 validator 读"。
    """
    import hashlib

    payload = dict(payload or {})
    splitter = payload.get("splitter") or {}
    if not isinstance(splitter, dict) or not str(splitter.get("mode") or "").strip():
        raise ValueError("缺少 splitter.mode（lines / fixed / header / raw）")
    frames = payload.get("frames")
    if frames is not None and not isinstance(frames, list):
        raise ValueError("frames 必须是数组")
    sample = dict(sample or {})
    draft = {
        "profile_version": VERSION,
        "status": "draft",
        "splitter": splitter,
        "frames": frames or [],
        "provenance": {
            "source": str(source or "ai"),
            "by": str(source or "ai"),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "sample_sha256": sample.get("sha256") or "",
            "sample_head_hex": sample.get("head_hex") or "",
            "lines": int(sample.get("lines") or 0),
            "confidence": float(payload.get("confidence") or 0),
            "note": str(note or payload.get("notes") or ""),
        },
    }
    draft["status"] = status_of(draft)
    _write(draft_path(scene_dir), draft)
    return draft


def scene_dir(paths, name):
    """场景目录：protocol_root 可能是多个根用 ; 拼起来的，逐个找。"""
    name = str(name or "").strip()
    if not name:
        return ""
    roots = paths.get("protocol_roots") or str(paths.get("protocol_root") or "").split(";")
    for root in roots:
        root = str(root).strip()
        if root and os.path.isdir(os.path.join(root, name)):
            return os.path.join(root, name)
    first = str((roots[0] if roots else "") or "").strip()
    return os.path.join(first, name) if first else ""


def profile_path(scene_dir):
    return os.path.join(scene_dir, PROFILE)


def draft_path(scene_dir):
    return os.path.join(scene_dir, DRAFT)


def index_path(paths):
    return os.path.join(paths.get("runtime_root") or "", "state", INDEX)


def frames_from(inferred):
    """从推断结果生成 frames[]：**每种报文一条**（$P / $M 各一条）。

    对面 18:40：不要只写"4 列、按分隔"，要把每个 tag 的变化列/恒定列变成字段定义，
    这样后面回写知识库才有内容（否则 frames 永远是空的）。
    """
    positions = (inferred or {}).get("positions") or {}
    tags = positions.get("tags") or {}
    frames = []
    for tag, info in tags.items():
        if "\n" in str(tag) or "\r" in str(tag):
            raise ValueError("切分异常：tag 里出现换行（%r）—— 样本被粘成一行，先修切分"
                             % str(tag)[:80])
        changing = set(info.get("changing") or [])
        constant = set(info.get("constant") or [])
        fields = []
        for index in sorted(changing | constant):
            fields.append({"index": index,
                           "name": "f%d" % index,
                           "kind": "changing" if index in changing else "constant",
                           "source": "inferred"})
        if not fields:
            continue
        frames.append({"match": {"tag": tag}, "fields": fields,
                       "samples": int(info.get("count") or 0),
                       "source": "inferred"})
    return frames


def status_of(prof):
    """状态三档（对面 18:40）：incomplete / draft / confirmed，不许混。"""
    prof = prof or {}
    if (prof.get("status") or "") == "confirmed" or prof.get("confirmed"):
        return "confirmed"
    if not (prof.get("frames") or []):
        return "incomplete"
    return "draft"


def load_active(scene_dir):
    """**只有 confirmed 的 profile 才能被规则用**；incomplete/draft 等于没有。"""
    data = _read(profile_path(scene_dir))
    if data and status_of(data) == "confirmed":
        return data
    return None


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
    draft = {
        "profile_version": VERSION,
        "status": "draft",
        "splitter": splitter,
        "frames": frames_from(inferred),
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
    # 状态三档（18:40）：有 frames 才是 draft，只推出分帧的叫 incomplete
    draft["status"] = status_of(draft)
    return draft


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
