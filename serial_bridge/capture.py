# -*- coding: utf-8 -*-
"""capture 层：把串口收到的**原始字节**按通道落盘（任务 1）。

为什么先做它
------------
后面所有"计算"（解析/统计/压缩/回放）都要有一份**没被处理过**的原始数据做地基，
否则压缩错了就永远回不去。所以 capture 是唯一允许"只写不读"的一层。

目录与文件
----------
    <runtime_root>/capture/<通道>/<YYYY-MM-DD>.raw    原始字节（纯 bytes，不加工）
    <runtime_root>/capture/<通道>/<YYYY-MM-DD>.idx    索引，一行一条：
        {"o": 偏移, "n": 长度, "t": 毫秒时间戳, "s": 序号}
    <runtime_root>/capture/<通道>/owner.json          写者（pid + 启动时间）

三条硬规矩
----------
① **写者唯一**：owner.json 里的 pid 活着且不是自己 -> 本次只读，一个字节都不写。
   （2026-11-16 派工表 §一⑦⑧：页面实例写、AI 侧只读）
② **开关默认关**：偏好 `capture_enabled=false`。关着时 record() 立刻返回，开销一个 if。
③ **绝不影响收发**：所有异常都吞掉（capture 挂了也不能让一次 send 失败）。
"""
import hashlib
from .swallow import swallow
import json
import os

from . import capture_owner as _owner
import time

from . import uiprefs

LOCK_SUFFIX = ".lock"
OWNER_NAME = "owner.json"
LAST_NAME = "last.json"
LOCK_STALE_S = 2.0
# io.transact 那一层拿不到 paths（它只认 cfg），所以由 CLI 入口把 runtime_root 记在这里。
# 没设过 = 未初始化 = record() 直接返回 0（比猜一个目录安全）。
_DEFAULT_ROOT = ""



class _Lock:
    """同通道的追加锁：O_CREAT|O_EXCL 文件，2 秒陈旧就抢过来。"""

    def __init__(self, base):
        self.path = os.path.join(base, LOCK_SUFFIX)

    def __enter__(self):
        deadline = time.time() + 0.5
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > LOCK_STALE_S:
                        os.remove(self.path)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise TimeoutError("capture lock busy")
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass

def set_root(runtime_root):
    """CLI 入口调用一次，给 io 层一个落盘根。"""
    global _DEFAULT_ROOT
    _DEFAULT_ROOT = str(runtime_root or "")


def _paths(paths):
    if paths:
        return paths
    if _DEFAULT_ROOT:
        return {"runtime_root": _DEFAULT_ROOT}
    # 兜底：持口进程（页面/会话）不一定会调 cli_base._paths()，但它是被 CLI 起的，
    # 环境变量会继承下来。这条兜底让"老进程里也能落盘"（对面 23:50 要我先证明
    # record 到底有没有被调用 —— 日志里能看到它用的是哪个根）。
    env_root = (os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
                or (os.path.join(os.environ["SERIAL_BRIDGE_LOG_DIR"], ".runtime")
                    if os.environ.get("SERIAL_BRIDGE_LOG_DIR") else ""))
    return {"runtime_root": env_root} if env_root else None


def log_call(paths, channel, size, result, detail=""):
    """记一次 record 调用（最近 200 条），给 `capture --action debug` 看。

    为什么要有：端到端不落盘时，第一件事是分清"没被调用"和"被调用了但被拒"，
    否则只能在两个猜测之间来回试（这就是上一轮的状态）。
    """
    try:
        root = _root(paths)
        if not root:
            return
        path = os.path.join(root, "calls.jsonl")
        os.makedirs(root, exist_ok=True)
        row = {"at": int(time.time() * 1000), "pid": os.getpid(),
               "channel": str(channel), "bytes": int(size), "result": str(result)}
        if detail:
            row["detail"] = str(detail)[:120]
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as exc:  swallow("capture.py:110", exc)


def record_result(cfg, device, result):
    """把一次收发的结果落盘（io 层三个公开入口都调它）。

    io.py 已经 720 行撞结构守卫，所以这段逻辑放这里，那边只留一行调用。
    兼容"会话/网页只返回文本没有 rx_bytes"的情况；
    拿不到字节也记一笔 no-bytes，好让 `capture --action debug` 看出被调用过。
    """
    try:
        result = result or {}
        raw = result.get("rx_bytes")
        if not raw:
            text = result.get("rx_text") or result.get("response") or ""
            if text:
                raw = str(text).encode("utf-8", "replace")
        channel = (cfg or {}).get("_capture_channel") or device
        # bug 2：顺手记下这次用的速率（同口号换设备后，取样要靠它分流/警告）
        try:
            baud = int((cfg or {}).get("baud") or 0)
            if baud:
                note_baud(None, channel, baud)
        except Exception as exc:  swallow("capture.py:134", exc)
        if not raw:
            log_call(None, channel, 0, "no-bytes")
            return 0
        return record(None, channel, raw)
    except Exception:
        return 0


def debug(paths, limit=10):
    """最近 N 条 record 调用（含被拒原因）。"""
    root = _root(paths)
    if not root:
        return []
    path = os.path.join(root, "calls.jsonl")
    rows = []
    try:
        with open(path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return rows[-int(limit or 10):]


def _root(paths):
    paths = _paths(paths)
    if not paths:
        return ""
    return os.path.join(str(paths.get("runtime_root") or ""), "capture")


def channel_dir(paths, channel):
    root = _root(paths)
    if not root:
        return ""
    safe = "".join(ch for ch in str(channel or "unknown")
                   if ch not in '\\/:*?"<>| ')[:40] or "unknown"
    return os.path.join(root, safe)


def enabled(paths):
    """capture 开着吗（默认关）。"""
    paths = _paths(paths)
    if not paths:
        return False
    try:
        return bool(uiprefs.read_prefs(paths).get("capture_enabled"))
    except Exception:
        return False


def _day_paths(paths, channel, ts=None):
    stamp = time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))
    base = channel_dir(paths, channel)
    return os.path.join(base, stamp + ".raw"), os.path.join(base, stamp + ".idx")


def writer_pid(paths, channel):
    """当前写者 pid（没写过 / 文件不在 -> 0）。给 /status 和会话返回用。"""
    base = channel_dir(paths, channel)
    if not base:
        return 0
    try:
        with open(os.path.join(base, OWNER_NAME), encoding="utf-8-sig") as handle:
            return int((json.load(handle) or {}).get("pid") or 0)
    except (OSError, ValueError):
        return 0


def _pid_alive(pid):
    """进程还在吗（Windows：OpenProcess；不要用 os.kill(pid,0)，那会杀进程）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False









def root_path(paths):
    """capture 根目录的**绝对路径**（对面 13:15 第 4 条：/status 要能一眼对账）。"""
    try:
        paths = _paths(paths)
        return os.path.abspath(_root(paths)) if paths else ""
    except Exception:
        return ""


def _last_path(paths, channel):
    return os.path.join(channel_dir(paths, channel), LAST_NAME)


def last_span(paths, channel):
    """最近一次落盘的时间窗与索引行号（给 send/read/wait 的 ts_from/ts_to/raw_ref）。"""
    try:
        paths = _paths(paths)
        with open(_last_path(paths, channel), encoding="utf-8-sig") as handle:
            data = json.load(handle) or {}
        return {"channel": str(channel), "ts_ms": int(data.get("ts_ms") or 0),
                "line": int(data.get("line") or 0), "bytes": int(data.get("bytes") or 0)}
    except (OSError, ValueError):
        return {"channel": str(channel), "ts_ms": 0, "line": 0, "bytes": 0}


def record(paths, channel, data, ts=None, passive=False):
    """把一段原始字节追加进 capture。返回写入字节数；关着/只读/出错都返回 0。

    每次调用都会在 `capture/calls.jsonl` 记一行（含被拒原因），
    端到端不落盘时先用 `capture --action debug` 分清"没被调用"还是"被拒"。
    """
    if passive:
        # P1：被动监听收到的数据 —— 标一笔，事后能分清"设备自己吐的"和"我们问出来的"
        try:
            import io as _io, json as _json, os as _os, time as _t
            row = {"channel": str(channel), "ts": round(ts or _t.time(), 3),
                   "bytes": len(data or b"")}
            folder = _root(paths)          # 已经是 <runtime_root>/capture
            _os.makedirs(folder, exist_ok=True)
            with _io.open(_os.path.join(folder, "_passive.jsonl"), "a",
                          encoding="utf-8", newline="\n") as handle:
                handle.write(_json.dumps(row, ensure_ascii=False) + "\n")
        except Exception as exc:  swallow("capture.py:285", exc)

    size = len(data or b"")
    if not data:
        return 0
    paths = _paths(paths)
    if not paths:
        log_call(None, channel, size, "no-root")
        return 0
    try:
        if not enabled(paths):
            # 关着时**不建目录**（判据：关掉 capture 不该在磁盘上留下任何东西），
            # 只有目录已经存在时才记一笔，方便 debug 看到"被调用但开关是关的"。
            if os.path.isdir(_root(paths)):
                log_call(paths, channel, size, "off")
            return 0
        if _owner.claim_writer(paths, channel) != "writer":
            log_call(paths, channel, size, "reader", "owner is another live pid")
            return 0
        stamp = float(ts or time.time())
        raw_path, idx_path = _day_paths(paths, channel, stamp)
        os.makedirs(os.path.dirname(raw_path), exist_ok=True)
        payload = bytes(data)
        with _Lock(channel_dir(paths, channel)):
            offset = os.path.getsize(raw_path) if os.path.exists(raw_path) else 0
            with open(raw_path, "ab") as handle:
                handle.write(payload)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            with open(idx_path, "a", encoding="utf-8", newline="\n") as handle:
                # 索引用**逗号纯文本**而不是 JSON：3 万行时 json.loads 要 ~80ms，
                # 这一行只有三个整数，split 一下就行（判据要求 <100ms）。
                handle.write("%d,%d,%d\n" % (offset, len(payload), int(stamp * 1000)))
        log_call(paths, channel, size, "written")
        _owner.touch_owner(paths, channel)
        # 记"最近一段"的元数据：send/read/wait 的 ts_from/ts_to/raw_ref 靠它
        try:
            prev = last_span(paths, channel)
            with open(_last_path(paths, channel), "w", encoding="utf-8") as handle:
                json.dump({"ts_ms": int(stamp * 1000), "line": int(prev.get("line") or 0) + 1,
                           "bytes": len(payload)}, handle)
        except OSError:
            pass
        return len(payload)
    except Exception as exc:
        log_call(paths, channel, size, "error", repr(exc))
        return 0


def _read_idx(idx_path):
    """读索引：每行 `offset,length,ts_ms`（旧的 JSON 行也认，方便过渡）。"""
    rows = []
    try:
        with open(idx_path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                if line[0] == "{":
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(item, dict) and "o" in item and "n" in item:
                        rows.append({"o": int(item["o"]), "n": int(item["n"]),
                                     "t": int(item.get("t") or 0)})
                    continue
                parts = line.split(",")
                if len(parts) < 3:
                    continue
                try:
                    rows.append({"o": int(parts[0]), "n": int(parts[1]), "t": int(parts[2])})
                except ValueError:
                    continue
    except OSError:
        return []
    return rows


def days_between(from_ms, to_ms, max_days=400):
    """区间跨了哪几天（本地日期，按天升序）。

    用 datetime 算日期、不用 mktime：Windows 上 mktime 对 1970 附近/过远处会
    OverflowError（from_ms=0 时第一版就这么炸的）。from_ms=0 按"从今天起"处理。
    """
    import datetime

    end = datetime.datetime.fromtimestamp((to_ms or time.time() * 1000) / 1000.0)
    if from_ms:
        start = datetime.datetime.fromtimestamp(from_ms / 1000.0)
    else:
        start = end
    out = []
    day = start.date()
    last = end.date()
    while day <= last and len(out) < max_days:
        out.append(day.strftime("%Y-%m-%d"))
        day += datetime.timedelta(days=1)
    return out


def _day_bounds_ms(day):
    """某一天的 [起, 止) 毫秒（本地时区）。"""
    import datetime

    start = datetime.datetime.strptime(day, "%Y-%m-%d")
    end = start + datetime.timedelta(days=1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)



def passive_chunks(paths, channel, from_ms=0, to_ms=0, gap_s=30.0):
    """把 _passive.jsonl 里落在区间内的行**合并成连续区间**（source=passive）。

    为什么合并：被动监听一秒能记几十行，一行一个占位块会把查询结果撑爆；
    这里按"相邻 30 秒内算同一段"合并，返回每段 {ts_ms, end_ms, passive_bytes}。
    """
    import io as _io, json as _json, os as _os

    path = _os.path.join(_root(paths), "_passive.jsonl")
    if not _os.path.isfile(path):
        return []
    stamps = []
    try:
        for line in _io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            row = _json.loads(line)
            if str(row.get("channel") or "") != str(channel):
                continue
            ts_ms = int(round(float(row.get("ts") or 0) * 1000))
            if from_ms and ts_ms < int(from_ms):
                continue
            if to_ms and ts_ms > int(to_ms):
                continue
            stamps.append((ts_ms, int(row.get("bytes") or 0)))
    except Exception:
        return []
    if not stamps:
        return []
    stamps.sort()
    out = []
    begin, last, total = stamps[0][0], stamps[0][0], 0
    for ts_ms, size in stamps:
        if ts_ms - last > int(gap_s * 1000):
            out.append({"ts_ms": begin, "end_ms": last, "bytes": b"",
                        "source": "passive", "passive_bytes": total})
            begin, total = ts_ms, 0
        last = ts_ms
        total += size
    out.append({"ts_ms": begin, "end_ms": last, "bytes": b"",
                "source": "passive", "passive_bytes": total})
    return out


def read_any(paths, channel, from_ms=0, to_ms=0, limit=0, include_passive=True):
    """跨天区间检索（任务 2）。

    ts_source 说明：capture 记的是**主机收到那一刻**的时间（不是设备时间戳），
    所以时间精度受"读取间隔"限制 —— 这里把它如实写进 max_error_ms，
    下游要算频率/斜率时必须先看这个值（派工表 §一⑤ 的要求）。
    """
    picked = []
    truncated = False
    for day in days_between(from_ms, to_ms):
        day_lo, day_hi = _day_bounds_ms(day)
        lo = max(int(from_ms or 0), day_lo)
        hi = min(int(to_ms or day_hi), day_hi)
        if hi <= lo:
            continue
        part = read_day(paths, channel, day, lo, hi, (limit - len(picked)) if limit else 0)
        picked.extend(part["chunks"])
        truncated = truncated or part["truncated"]
        if limit and len(picked) >= int(limit):
            truncated = True
            break
    # 时间精度：只看"连续数据流内"的相邻间隔（<60s），跨天/长时间静默的间隔
    # 不是精度，是"中间没人说话"，算进去会把 max_error_ms 灌成几小时。
    for chunk in picked:
        chunk.setdefault("source", "active")
    passive = passive_chunks(paths, channel, from_ms, to_ms) if include_passive else []
    if passive:
        # 被动段只作"来源标记"（字节已经在主文件里），合并成区间后插入排序
        merged = sorted(picked + passive, key=lambda row: int(row.get("ts_ms") or 0))
        if limit:
            merged = merged[:int(limit)]
        picked = merged
    gaps = [int(picked[i + 1]["ts_ms"]) - int(picked[i]["ts_ms"])
            for i in range(len(picked) - 1)]
    gaps = [g for g in gaps if 0 <= g < 60000]
    return {
        "channel": str(channel),
        "counts": {"active": len([c for c in picked if c.get("source") == "active"]),
                   "passive": len([c for c in picked if c.get("source") == "passive"])},
        "chunks": picked,
        "bytes": sum(len(c["bytes"]) for c in picked),
        "truncated": truncated,
        "ts_source": "host_rx",
        "max_error_ms": max(gaps) if gaps else 0,
    }


def read_day(paths, channel, day, from_ms=0, to_ms=0, limit=0):
    """读某一天的区间（内部用；read/read_any 都走它）。"""
    base = channel_dir(paths, channel)
    if not base:
        return {"chunks": [], "bytes": 0, "truncated": False}
    raw_path = os.path.join(base, day + ".raw")
    idx_path = os.path.join(base, day + ".idx")
    rows = _read_idx(idx_path)
    if not rows:
        return {"chunks": [], "bytes": 0, "truncated": False}
    lo, hi = 0, len(rows)
    while lo < hi:                                  # 第一个 t >= from_ms
        mid = (lo + hi) // 2
        if int(rows[mid].get("t") or 0) < from_ms:
            lo = mid + 1
        else:
            hi = mid
    picked = []
    total = 0
    truncated = False
    try:
        with open(raw_path, "rb") as handle:
            for item in rows[lo:]:
                if to_ms and int(item.get("t") or 0) > to_ms:
                    break
                if limit and len(picked) >= int(limit):
                    truncated = True
                    break
                handle.seek(int(item["o"]))
                chunk = handle.read(int(item["n"]))
                picked.append({"ts_ms": int(item.get("t") or 0), "offset": int(item["o"]),
                               "size": len(chunk), "bytes": chunk})
                total += len(chunk)
    except OSError:
        return {"chunks": [], "bytes": 0, "truncated": False}
    return {"chunks": picked, "bytes": total, "truncated": truncated}


def read(paths, channel, from_ms=0, to_ms=0, limit=0):
    """按时间区间取原始字节（同一天；跨天用 read_any）。"""
    day = time.strftime("%Y-%m-%d", time.localtime((from_ms or time.time() * 1000) / 1000.0))
    return read_day(paths, channel, day, from_ms, to_ms, limit)


def stats(paths, channel):
    """一行概览：今天写了多少字节、多少段、时间跨度。"""
    raw_path, idx_path = _day_paths(paths, channel)
    rows = _read_idx(idx_path)
    span = 0
    if rows:
        span = int(rows[-1].get("t") or 0) - int(rows[0].get("t") or 0)
    size = os.path.getsize(raw_path) if os.path.exists(raw_path) else 0
    return {"channel": str(channel), "raw_bytes": size, "chunks": len(rows),
            "span_ms": max(0, span), "enabled": enabled(paths),
            "sha256_head": _sha256_head(raw_path)}


def _sha256_head(path, limit=1 << 20):
    """前 1MB 的 sha256（给"落盘对不对"当指纹，不读整份大文件）。"""
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            digest.update(handle.read(limit))
        return digest.hexdigest()[:16]
    except OSError:
        return ""


def note_baud(paths, channel, baud, ts=None):
    """记一笔"这一段是用什么速率采的"（bug 2：同口号换设备后取样会串）。"""
    try:
        stamp = float(ts or time.time())
        day = time.strftime("%Y-%m-%d", time.localtime(stamp))
        base = channel_dir(paths, channel)
        os.makedirs(base, exist_ok=True)
        path = os.path.join(base, day + ".meta.jsonl")
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"ts": round(stamp, 3), "baud": int(baud)},
                                    ensure_ascii=False) + "\n")
        return True
    except (OSError, ValueError, TypeError):
        return False


def bauds_of_day(paths, channel, day):
    """这一天出现过的速率列表（去重、按出现顺序）。"""
    base = channel_dir(paths, channel)
    path = os.path.join(base, str(day) + ".meta.jsonl")
    if not os.path.isfile(path):
        return []
    seen = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                value = json.loads(line).get("baud")
                if value and int(value) not in seen:
                    seen.append(int(value))
    except (OSError, ValueError):
        return []
    return seen


def recent_window_ms(minutes=10, now=None):
    """取样默认窗口：最近 N 分钟（bug 2：一天一个文件，不能整份拿来抽）。"""
    end = int((now or time.time()) * 1000)
    return max(0, end - int(max(1, int(minutes)) * 60000)), end


def recent_mixed(paths, channel, from_ms=0, to_ms=0):
    """这段时间里出现过几种速率/几种帧头 —— 用来警告"样本混了不同设备"。

    速率从 <day>.meta.jsonl 读（record_result 每次真收发都会写一笔）。
    """
    stamps = []
    for day in days_between(from_ms, to_ms):
        base = channel_dir(paths, channel)
        path = os.path.join(base, day + ".meta.jsonl")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    stamp = int(float(row.get("ts") or 0) * 1000)
                    if from_ms and stamp < int(from_ms):
                        continue
                    if to_ms and stamp > int(to_ms):
                        continue
                    stamps.append(int(row.get("baud") or 0))
        except (OSError, ValueError):
            continue
    bauds = []
    for value in stamps:
        if value and value not in bauds:
            bauds.append(value)
    mixed = len(bauds) > 1
    warn = ""
    if mixed:
        warn = ("样本里混着不同设备的数据（检测到 %s）—— 请用 --from-ms/--to-ms 或 --minutes "
                "缩小到同一段" % " / ".join(str(b) for b in bauds))
    return {"bauds": bauds, "mixed": mixed, "warn": warn, "samples": len(stamps)}
