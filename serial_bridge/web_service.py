# -*- coding: utf-8 -*-
"""网页服务的"遥控器"：启动 / 查询 / 关闭，给 AI 工具用。

为什么要单独一层：`bridge.py web` 是**前台阻塞**的，AI 调它会把工具调用挂住。
这里改成"派一个后台子进程 + 等它就绪 + 立刻返回 URL"，AI 拿到 URL 直接贴给用户。

三条硬要求（都是实测踩过的）：
1. 幂等：同一场景已经有实例在跑，就返回它，不再起第二个（两个进程会抢串口）
2. 端口要挑：8899 常被 DSH 自己占着，被占就往后找，返回**真实**端口
3. close 要真的释放：不能只停 HTTP，串口句柄也得还回去
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from .swallow import swallow
from .errors import BridgeError
from .state import _safe_name

DEFAULT_PORT = 8898          # 8899 被 DSH Web GUI 占着，默认从 8898 起；被占就往后找
PORT_SEARCH_LIMIT = 20


def instance_path(paths, scene):
    return os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % _safe_name(scene))


def read_instance(paths, scene):
    """返回实例信息 dict（含 url/pid/port）；没有或已死返回 None。"""
    path = instance_path(paths, scene)
    try:
        with open(path, encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return None
    url = str(info.get("url") or "")
    if not url:
        return None
    # H21b：/ping 84ms，/status 700ms+ —— 只判断"在不在"，不要每个调用都算状态
    ping = _get(url, "/ping", timeout=0.5)
    if ping:
        info["status"] = {}
        return info
    # 宁可复用一个探不到的实例，也不要复制出一堆。
    if _pid_alive(info.get("pid")):
        info["status"] = {}
        return info
    return None


def _pid_alive(pid):
    from .platform_probe import is_pid_alive
    value = is_pid_alive(pid)
    return bool(value) if value is not None else True   # E：None=未知，保守当作活着


def _instance_alive(info, timeout=0.8):
    """实例还活着吗。

    ① 能连上 `/ping` -> 活（H31：/ping 73ms；/status 在补采占口时要 2~5s，
       而 status/presence 只想知道“还在不在”，不该为它等这么久）。
    ② 连不上但**进程还在** -> 也算活（2026-11-15 22:5x：COM7 在喷噪声时 /status
       会超过 1 秒，原来就判"死了"，于是同一场景被一路开出 8898/8900/8905 三个实例，
       端口越占越多）。宁可不重开，也不要复制出一堆页面。
    """
    url = str((info or {}).get("url") or "").rstrip("/")
    if url and _get(url, "/ping", timeout=timeout) is not None:
        return True
    return _pid_alive((info or {}).get("pid"))


def live_instance(paths, scene):
    """这个场景的页面实例**现在还活着吗**（22:20 的根因）。

    判两条：① `state/<场景>.web.json` 里的 pid 存活 ② 它的端口真的在 listen。
    任意一条不成立 → 当成"没有页面"，并把死文件删掉（顺手收尸）。
    返回 (info 或 None, 是否清理过)。
    """
    path = os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % scene)
    try:
        with open(path, encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return None, False
    if _instance_alive(info):
        return info, False
    # pid 死了 / 端口没人听 → 陈旧记录，删掉
    try:
        os.remove(path)
    except OSError:
        pass
    return None, True


def reap_web_stale(paths, scene):
    """只收这一个场景的尸（/status、send 前顺手调用）。"""
    return live_instance(paths, scene)


def reap_dead(paths):
    """给失效的网页实例"收尸"：删掉指向已死服务的 state/*.web.json。

    以前每个场景要单独 `close` 一次，用户没法一条命令清干净；
    更糟的是死文件一直躺着，`serial_web status` 看着像"还在跑"。
    返回收了哪些、留下哪些，让工具层能如实报数。
    """
    state_dir = os.path.join(paths["runtime_root"], "state")
    reaped, kept = [], []
    try:
        names = sorted(os.listdir(state_dir))
    except OSError:
        return {"reaped": reaped, "kept": kept, "dir": state_dir}

    for name in names:
        if not name.endswith(".web.json"):
            continue
        path = os.path.join(state_dir, name)
        scene = name[:-len(".web.json")]
        try:
            with open(path, encoding="utf-8") as handle:
                info = json.load(handle)
        except (OSError, ValueError):
            info = None
        if _instance_alive(info):
            kept.append(scene)
            continue
        try:
            os.remove(path)
        except OSError:
            kept.append(scene)          # 删不掉就别假装收下了
            continue
        reaped.append(scene)
    return {"reaped": reaped, "kept": kept, "dir": state_dir}


def _get(url, path, timeout=2.0):
    try:
        with urllib.request.urlopen(url + path, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _post(url, path, payload, timeout=5.0):
    request = urllib.request.Request(
        url + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8"))
        except Exception:
            return None
    except Exception:
        return None


def _port_free(port):
    """端口能不能用。

    两个坑，都在 Windows 上实测踩到：
    1. 带 SO_REUSEADDR 的 bind 在 Windows 上**能抢占已占用的端口**，
       于是"检测"永远返回可用 —— 必须不带复用地试绑。
    2. 只试绑还不够稳：先探一下有没有人在监听。
    """
    port = int(port)
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.2)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False                    # 已经有人在听
    except Exception as exc:  swallow("web_service.py:201", exc)
    finally:
        probe.close()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))      # 不设 SO_REUSEADDR
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _remembered_port(paths, scene):
    """这个场景上次用的端口（1.34c：端口要固定，用户的收藏/快捷方式才不会失效）。"""
    inst = read_instance(paths, scene)
    try:
        port = int((inst or {}).get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    return port if port > 0 else 0


def _remember_port(paths, scene, port):
    """把这次用的端口写进该场景的实例记录（实例挂了也留着，下次优先用）。"""
    import json
    import os
    path = os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % "".join(
                            ch if ch.isalnum() or ch in "-_" else "-" for ch in scene))
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {"scene": scene}
    data["preferred_port"] = int(port)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass


def remembered_preferred(paths, scene):
    """优先用：显式 --port > 上次同场景用的口 > 默认 8898。"""
    import json
    import os
    path = os.path.join(paths["runtime_root"], "state",
                        "%s.web.json" % "".join(
                            ch if ch.isalnum() or ch in "-_" else "-" for ch in scene))
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        value = int(data.get("preferred_port") or 0)
        if value > 0:
            return value
    except (OSError, ValueError, TypeError):
        pass
    return 0


PREFERRED_PORT = 8898   # 2026-11-15：页面端口默认固定用这个（用户书签/窗口不用每次换）


def pick_port(preferred=0):
    """从 preferred 开始找一个能绑的端口。返回 (port, tried)。"""
    start = int(preferred or DEFAULT_PORT)
    tried = []
    for offset in range(PORT_SEARCH_LIMIT):
        port = start + offset
        tried.append(port)
        if _port_free(port):
            return port, tried
    raise BridgeError(
        "config",
        "没有可用端口：从 %d 起试了 %d 个都被占用。" % (start, PORT_SEARCH_LIMIT),
        hint=["显式指定 --port", "关掉占用端口的程序后再试"],
    )


OPEN_DEDUPE_S = 60.0


def _claim_open_slot(paths, url, mode="web"):
    """同一个 URL + 同一种窗口（web / app）**60 秒内只弹一次**。

    以前按 url 去重、不分窗型：先点「打开浮窗」再点「打开页面」，
    第二次会被 60 秒去重挡掉，看起来两个按钮互斥。现在按窗型分开记。
    看客心跳已经挡住了大部分重复弹，这里只是最后一道：连续调几个工具时，
    即使窗口状态判断失误，也不会"一秒开一个标签"。
    """
    key = "%s#%s" % (url, "app" if mode == "app" else "web")
    stamp_path = os.path.join(paths["runtime_root"], "last-open.json")
    now = time.time()
    data = {}
    try:
        with open(stamp_path, encoding="utf-8") as handle:
            loaded = json.load(handle)
        if isinstance(loaded, dict):
            data = loaded
    except (OSError, ValueError):
        data = {}
    try:
        last = float(data.get(key) or 0.0)
    except (TypeError, ValueError):
        last = 0.0
    if now - last < OPEN_DEDUPE_S:
        return False
    data[key] = now
    # 只留最近 20 条，别让这个文件长毛
    if len(data) > 20:
        items = sorted(data.items(), key=lambda kv: float(kv[1] or 0))[-20:]
        data = dict(items)
    try:
        os.makedirs(paths["runtime_root"], exist_ok=True)
        tmp = stamp_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp, stamp_path)
    except OSError:
        pass
    return True


def _app_browser():
    """找一个 Edge/Chrome 可执行文件（--app 模式用）；找不到返回空串。"""
    import os as _os
    candidates = [
        _os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        _os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        _os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
        _os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
    ]
    for item in candidates:
        if item and _os.path.isfile(item):
            return item
    return ""


def _open_browser(url, paths=None, app_mode=False, dedupe=True):
    """把 URL 丢给系统浏览器。失败不影响服务本身（只是用户需要自己点链接）。

    传了 `paths` 就走 60 秒去重（按 web/app 分开记）；dedupe=False 用于“用户亲口要”的强制弹。
    app_mode=True：用 Edge/Chrome 的 --app 开无地址栏窗口，userData 独立目录。
    """
    if paths is not None and dedupe and not _claim_open_slot(
            paths, url, "app" if app_mode else "web"):
        return False
    if app_mode:
        exe = _app_browser()
        if exe:
            try:
                import os as _os
                import subprocess
                root = str((paths or {}).get("runtime_root") or "")
                user_data = _os.path.join(_os.path.expandvars(r"%LocalAppData%") or root,
                                          "dsh-whalesong", "window")
                _os.makedirs(user_data, exist_ok=True)
                # E6 三面同源：独立窗口带 ?surface=window，专属样式才敢只对它生效
                app_url = str(url)
                if "surface=" not in app_url:
                    app_url += ("&" if "?" in app_url else "?") + "surface=window"
                subprocess.Popen([exe, "--app=%s" % app_url, "--user-data-dir=%s" % user_data],
                                 close_fds=True)
                return True
            except Exception:
                pass
    try:
        import webbrowser
        return webbrowser.open(str(url))
    except Exception:
        return False


def _viewer_idle(url, timeout=1.0):
    """浏览器窗口还在吗？（网页每 **5 秒** ping 一次，断了就是窗口被关了）

    问不到就当"有人看着"——宁可不弹，也不制造噪音。
    """
    try:
        with urllib.request.urlopen(str(url).rstrip("/") + "/viewer",
                                    timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return False
    return not bool((data or {}).get("viewing", True))


def _mark_viewer_seen(url, timeout=1.0):
    """刚弹过一次窗口，先记成"有人在看"，否则紧接着的下一次调用会再弹一遍。"""
    try:
        req = urllib.request.Request(str(url).rstrip("/") + "/ping", data=b"{}",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=timeout).read()
    except Exception as exc:  swallow("web_service.py:359", exc)


class _OpenLock:
    """同一个场景"起页面"串行化：并发 open 会各起一个实例，端口越开越多。

    2026-11-15 22:4x 事故：值守开、叫醒、webctl 三条路同时 open，机器上出现了
    8898/8900/8901 三个同场景页面，还都被判成"界面不可用"。
    用 O_CREAT|O_EXCL 的锁文件；30 秒还没释放就当陈旧锁抢过来（进程崩了不能永久堵）。
    """

    STALE_S = 30.0

    def __init__(self, paths, scene):
        safe = "".join(ch for ch in str(scene or "scene")
                       if ch not in '\\/:*?"<>| ')[:40] or "scene"
        self.path = os.path.join(paths["runtime_root"], "state", "web-open-%s.lock" % safe)

    def acquire(self, wait_s=5.0):
        deadline = time.time() + wait_s
        while True:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, str(os.getpid()).encode("ascii", "ignore"))
                finally:
                    os.close(fd)
                return True
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > self.STALE_S:
                        os.remove(self.path)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    return False        # 抢不到也继续：宁可可能重开，不要卡死
                time.sleep(0.15)
            except OSError:
                return False

    def release(self):
        try:
            os.remove(self.path)
        except OSError:
            pass



def _pprof(msg):
    if os.environ.get("WHS_PARENT_PROF"):
        sys.stderr.write("[open] %.3f %s\n" % (time.time(), msg)); sys.stderr.flush()

def open_web(paths, scene, port=0, mode="light", open_browser=False, app_mode=False,
             force_window=False, reopen_if_idle=False, wait_s=12.0):
    """对外的入口：串行化 + 转给真正的实现（避免并发 open 各起一个实例）。"""
    _t0 = time.time(); _pprof('open_web start')
    lock = _OpenLock(paths, scene)
    lock.acquire()
    _pprof('lock %.0fms' % ((time.time() - _t0) * 1000))
    try:
        return _open_web_impl(paths, scene, port=port, mode=mode, open_browser=open_browser,
                              app_mode=app_mode,
                              force_window=force_window, reopen_if_idle=reopen_if_idle,
                              wait_s=wait_s)
    finally:
        lock.release()


def _open_web_impl(paths, scene, port=0, mode="light", open_browser=False, app_mode=False,
                   force_window=False, reopen_if_idle=False, wait_s=12.0):
    """起一个后台网页实例并返回它的 URL。已经在跑就直接返回现有的。

    三个参数必须分清（通讯板 12:48 / 12:49，加上用户后来加的一条）：

    - `open_browser`：这次"从没有到有"起页面时，要不要顺手把窗口打开。
    - `force_window`：**页面已经在跑**时也要弹一次。只有"用户亲口说要"才允许传 True。
    - `reopen_if_idle`：自动路径用。页面还在跑、但**浏览器窗口已经被关了**
      （看客心跳断了 ≥60 秒，或收到 /bye）→ 再弹一次。用户关窗口通常只是
      "先不看了"，下次用串口就该把页面给他送回来。
    """
    open_browser = bool(open_browser)
    force_window = bool(force_window)
    reopen_if_idle = bool(reopen_if_idle)
    _t0 = time.time()      # 阶段打点用（WHS_PARENT_PROF=1 才有输出）

    # 于是每次自动开页面都新起一个 .trash 实例 —— 端口一路占满、COM7 被它们攥着，
    # 真正的发送反而全报"端口被占用"，然后重试再来一个，成环。
    # 这里是最底层的入口，一律拒绝管理目录名（隐藏目录不是场景）。
    if str(scene or "").strip().startswith("."):
        raise BridgeError(
            "scene_missing",
            "「%s」是管理目录，不是场景，不能开页面。" % str(scene).strip(),
            hint=["pick a real scene (serial_list 里的名字，比如 示例设备)",
                  "if you meant to clear the deleted-scene trash, it is not a scene"],
        )
    existing = read_instance(paths, scene)
    # H21d：实例文件可能没写成（旧版本/竞态），但页面其实在跑。
    # 先按 pages.json 登记找一次；找到就直接复用，别再起子进程去撞 refuse。
    if not existing:
        try:
            from . import web_instances as _wi
            found = _wi.find_registered(paths, scene)
            if found:
                existing = {"url": found.get("url") or "", "pid": found.get("pid"),
                            "port": int(str(found.get("url") or "").rsplit(":", 1)[-1] or 0)
                            if str(found.get("url") or "").rsplit(":", 1)[-1].isdigit() else 0,
                            "scene": scene, "status": {}}
        except Exception:
            pass
    if existing:
        url = existing.get("url")
        should_pop = force_window
        if not should_pop and reopen_if_idle and url:
            should_pop = _viewer_idle(url)
        if should_pop and url:
            try:
                # 复用路径也要分清“网页窗口”和“浮窗（--app）”：以前这里写死 True，
                # 于是“打开页面”在页面已在跑时永远弹 --app 无地址栏窗口。
                # 用户亲口的强制弹（force_window）不去重，避免点了没反应。
                _open_browser(url, paths, app_mode, not force_window)
            except TypeError:
                _open_browser(url, paths)   # 测试里 monkeypatch 的两参数版本
            _mark_viewer_seen(url)
        return {
            "running": True,
            "already_running": True,
            "url": existing.get("url"),
            "port": existing.get("port"),
            "pid": existing.get("pid"),
            "scene": scene,
            "mode": (existing.get("status") or {}).get("mode"),
            "note": "该场景已经有网页实例在跑，直接复用（不会再起第二个）",
        }
    # H24-2：同场景没在跑、但别的场景在跑 -> 立刻按 P1 拒绝。
    # （以前丢给子进程去 refuse，父进程要等满 12 秒才发现失败 —— 用户看到十几秒“缓冲”）
    try:
        from . import web_instances as _wi_other
        other = _wi_other.find_other(paths, scene)
        if other:
            raise BridgeError(
                "no_device",
                "已有「%s」页面在跑（pid=%s，%s），请先关闭它再开新页面。"
                % (other.get("scene") or "?", other.get("pid") or "?", other.get("url") or ""))
    except BridgeError:
        raise
    except Exception:
        pass
    # 1.34c：同场景**优先用上次那个端口**（显式 --port 仍然最高优先）
    if not port:
        remembered = remembered_preferred(paths, scene)
        if remembered:
            port = remembered
    _pprof('before pick_port %.0fms' % ((time.time() - _t0) * 1000))
    chosen, tried = pick_port(port)
    _remember_port(paths, scene, chosen)
    env = dict(os.environ)
    vendor = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "vendor", "pyserial-3.5")
    parts = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
    if os.path.isdir(vendor):
        parts.append(vendor)
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    argv = [sys.executable, "-m", "serial_bridge.cli", "web",
            "--scene", scene, "--port", str(chosen), "--mode", mode]
    # 显式把决定结果传给子进程：子进程自己也会读开关，但两边各读一次万一文件正在改
    # 就可能不一致。这里一次说定。
    argv.append("--open-browser" if open_browser else "--no-browser")
    if app_mode:
        argv.append("--app")
    # 1.42：Windows 上必须是 CREATE_NO_WINDOW，否则从桌面端（Electron，本身没有控制台）
    # 起子进程时，系统会给这个控制台程序**新建一个黑窗口**；用户关掉那个窗口 =
    # 杀进程 = 串口突然释放、页面失效（用户当场看到并来问"是不是中毒了"）。
    # start_new_session 是 POSIX 语义，对 Windows 窗口问题没用。
    creation = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW
    # B62：页面要脱离 DSH 的 Job Object，否则 DSH 一重启页面就被一起收走。
    # Job 不允许 breakaway 时 CreateProcess 会报 ACCESS_DENIED -> 退回原 flags 重试。
    breakaway = 0x01000000      # CREATE_BREAKAWAY_FROM_JOB
    launch_flags = creation | breakaway if creation else 0
    try:
        proc = subprocess.Popen(
            argv,
            cwd=parts[0],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
            creationflags=launch_flags,
        )
    except OSError as exc:
        swallow("web_service.py:breakaway", exc)   # Job 不放行 -> 退回原 flags，不能因此起不来
        proc = subprocess.Popen(
            argv,
            cwd=parts[0],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
            creationflags=creation,
        )
    _pprof('spawned %.0fms' % ((time.time() - _t0) * 1000))
    deadline = time.time() + max(3.0, float(wait_s))
    while time.time() < deadline:
        time.sleep(0.2)
        info = read_instance(paths, scene)
        if info:
            _pprof('instance %.0fms' % ((time.time() - _t0) * 1000))
            status = info.get("status") or {}
            return {
                "running": True,
                "already_running": False,
                "url": info.get("url"),
                "port": info.get("port"),
                "pid": info.get("pid"),
                "scene": scene,
                "mode": status.get("mode") or mode,
                "note": "网页已启动（后台进程，关掉终端也不影响）",
            }
    # 子进程如果自己被拒（比如已有别的场景页面在跑），把它那条 JSON 原样带出来
    try:
        if proc.poll() is not None:
            out = (proc.stdout.read() if proc.stdout else "") or ""
            err = (proc.stderr.read() if proc.stderr else "") or ""
            lines = [line for line in out.splitlines() if line.strip().startswith("{")]
            if lines:
                payload = json.loads(lines[-1])
                error = payload.get("error")
                if isinstance(error, dict):
                    raise BridgeError(str(error.get("kind") or "no_device"),
                                      str(error.get("message") or "网页没起来"),
                                      hint=error.get("hint") or [])
                if payload.get("ok") is False:
                    raise BridgeError("no_device", str(error or "网页没起来"),
                                      hint=payload.get("hint") or [])
            if err.strip():
                raise BridgeError("no_device", err.strip().splitlines()[-1])
    except BridgeError:
        raise
    except Exception as exc:  swallow("web_service.py:open-error", exc)
    raise BridgeError(
        "no_device",
        "网页没起来（等了 %.0f 秒）。" % wait_s,
        hint=["手工跑一次看错误：python bridge.py web --scene %s --port %d" % (scene, chosen),
              "端口可能被别的程序抢了，换个 --port"],
    )


def status_web(paths, scene):
    info = read_instance(paths, scene)
    if not info:
        return {"running": False, "scene": scene}
    status = info.get("status") or {}
    return {
        "running": True,
        "url": info.get("url"),
        "port": info.get("port"),
        "pid": info.get("pid"),
        "scene": scene,
        "mode": status.get("mode"),
        "control": status.get("control"),
        "port_held": status.get("port_held"),
        "transport": status.get("transport"),
    }


def close_web(paths, scene, wait_s=10.0):
    """停掉网页实例，并确认端口的**真的**放开了才返回。
    只等"实例文件消失"是不够的：文件是进程退出时删的，但 HTTP 端口
    可能还在收尾（实测要 ~2.5 秒）。这段时间里如果立刻返回"已停止"，
    用户马上开串口助手仍会看到端口被占——所以这里以"端口能重新绑定"为准。
    """
    info = read_instance(paths, scene)
    if not info:
        return {"running": False, "stopped": False, "scene": scene,
                "note": "该场景没有在跑的网页"}
    url = info.get("url")
    port = int(info.get("port") or 0)
    pid = info.get("pid")
    _post(url, "/shutdown", {}, timeout=3.0)
    deadline = time.time() + max(3.0, float(wait_s))
    while time.time() < deadline:
        time.sleep(0.2)
        gone = read_instance(paths, scene) is None
        # 端口能绑定 = 真的释放了（光看文件会早退）
        freed = _port_free(port) if port else True
        if gone and freed:
            # B32：关掉之后把自己从 pages.json 摘掉，别留死登记影响"同口被占"判断
            try:
                from . import page_registry
                page_registry.forget_pid(paths, pid)
            except Exception as exc:
                swallow("web_service.py:forget-page", exc)
            return {"running": False, "stopped": True, "scene": scene,
                    "released": True,
                    "note": "网页已停止，端口已释放；Windows 上串口句柄可能还要 1~2 秒"
                            "才彻底归还，立刻打开失败的话稍等一下再试"}
    # 兜底：进程还赖着就结束它，再确认一次
    if pid:
        try:
            os.kill(int(pid), 9)
        except Exception as exc:  swallow("web_service.py:581", exc)
        time.sleep(0.5)
    try:
        os.remove(instance_path(paths, scene))
    except OSError:
        pass
    freed = _port_free(port) if port else True
    return {"running": False, "stopped": True, "scene": scene,
            "released": bool(freed),
            "note": "HTTP 没在时限内退出，已强制结束进程" if freed
                    else "已强制结束进程，但端口仍被占用（可能被别的程序接手）"}

