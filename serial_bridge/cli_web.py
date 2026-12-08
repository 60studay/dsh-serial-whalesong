# -*- coding: utf-8 -*-
"""网页相关子命令：web / webctl / prefs。

为什么单独一个文件（1.19 拆 cli.py）
------------------------------------
这一组是"**关于网页**"的命令，逻辑上不碰串口：web 起前台服务、webctl 遥控
后台实例、prefs 读写 UI 偏好。它们也是最好测的一组（`selfcheck_webctl.py`
直接对着它们跑），所以先拆这组。

注意 `webctl` 的默认值是"**不弹浏览器**"：不传 flag = 用户没说 = 别打扰。
弹窗只有三个来源（见 `cmd_webctl` 里的注释），改这里之前先读那段。
"""

from .cli_base import _coerce, _guard_refuse, _ok
from .config import list_scenes
from .swallow import swallow
from .errors import BridgeError
from . import uiprefs


def _default_scene(paths):
    """没指定场景时：只有一个场景就用它，多个就报错让调用方明确。"""
    scenes = [s["name"] for s in list_scenes(paths["common_config"], paths["protocol_root"])]
    if len(scenes) == 1:
        return scenes[0]
    if not scenes:
        raise BridgeError("scene_missing", "there are no scenes at all.",
                          hint=["create a scene directory under protocols/"])
    raise BridgeError("config", "several scenes exist; scene is required.",
                      hint=["available scenes: %s" % ", ".join(scenes),
                            "or call serial_list to see which port each scene resolves to"])


def _web_scene(paths, requested):
    """网页用的场景：0 个场景时退到临时“直连”（H28），有场景时保持原规则。"""
    from . import direct_scene
    names = direct_scene.scene_names(paths)
    want = str(requested or "").strip()
    if want and want in names:
        return want
    if not names:
        return direct_scene.DIRECT_NAME
    if want:
        raise BridgeError("scene_missing", "no such scene: %s" % want)
    return _default_scene(paths)


def cmd_webctl(paths, args):
    action = str(getattr(args, "action", "") or "")
    scene_name = str(getattr(args, "scene", "") or "")
    from . import web_service
    action = args.action

    # 收尸：不起服务、也不需要场景。用户没法一条命令清干净死实例，所以单独给个动作。
    if action == "reap":
        return _ok(web_service.reap_dead(paths))

    # 其余动作先顺手扫一遍：死掉的实例文件留着会让人以为"还在跑"。
    # 没有实例文件时这一步是空转（只是 listdir），不给调用方增加可见延迟。
    web_service.reap_dead(paths)
    # 2026-11-15 4（对面 14:25 定案）：打开页面时记下"这是哪个会话打开的"。
    # 这样首次使用（还没调过任何工具）也能被叫醒。多标签后开覆盖先开（取最新 + 时间戳）。
    _session = str(getattr(args, "session", "") or "").strip()
    if action == "open" and _session:
        try:
            import json as _json
            import time as _time
            from pathlib import Path as _Path

            _state = _Path(paths["runtime_root"]) / "state"
            _state.mkdir(parents=True, exist_ok=True)
            _payload = {"sessionId": _session, "at": int(_time.time() * 1000),
                        "scene": scene_name}
            (_state / "last-session.json").write_text(
                _json.dumps(_payload), encoding="utf-8")
            # 2026-11-15：单独记一份"页面归属"。它才是叫醒目标的锚 ——
            # "谁开的页面就通知谁"，不会被别人的工具调用覆盖。
            (_state / "page-owner.json").write_text(
                _json.dumps(_payload), encoding="utf-8")
        except Exception as exc:  swallow("cli_web.py:72", exc)

    if action == "close":
        _guard_refuse(paths, "close the web page", getattr(args, "by", ""))

    scene = _web_scene(paths, args.scene)
    if action == "open":
        # 不传 flag = 不弹（"用户没说就别打扰"）。弹窗只有三个来源：
        #   ① 用户/AI 显式要（--open-browser；页面已在跑再加 --force-browser）；
        #   ② 开关=开 时由 send/read/control 触发的自动路径（--open-browser --reopen-if-idle）；
        #   ③ ②的补充：页面在跑但窗口被关了，--reopen-if-idle 会再弹一次。
        # 以前这里写死 True，把"用户没说"翻译成"要弹"，复用路径还无条件重弹，
        # 于是每看一眼网页就弹一个窗口。
        return _ok(web_service.open_web(
            paths, scene,
            port=int(args.port or 0),
            mode=args.mode,
            open_browser=bool(getattr(args, "open_browser", False)),
            force_window=bool(getattr(args, "force_window", False)),
            reopen_if_idle=bool(getattr(args, "reopen_if_idle", False)),
            app_mode=bool(getattr(args, "app_mode", False))))
    if action == "close":
        return _ok(web_service.close_web(paths, scene))
    return _ok(web_service.status_web(paths, scene))


def cmd_web(paths, args):
    from .supervisor import run_web
    return run_web(paths, _web_scene(paths, args.scene), args.port, args.mode,
                   bool(getattr(args, "open_browser", False)),
                   bool(getattr(args, "app_mode", False)))


def cmd_prefs(paths, args):
    """读/写 UI 偏好（设置页用）。

    不带 --set = 读；带 --set 键=值 = 写（**唯一写入口**，见 uiprefs 的注释）。
    返回完整的当前值，设置页拿它直接回显，不用再读一次。
    """
    sets = getattr(args, "set", None) or []
    if not sets:
        return _ok(uiprefs.read_prefs(paths))
    patch = {}
    for item in sets:
        if "=" not in item:
            raise BridgeError("config", "--set expects key=value, got: %s" % item,
                              hint=["e.g. --set auto_open_browser=true"])
        key, value = item.split("=", 1)
        key = key.strip()
        if key == "tool_checked":
            import json as _json
            patch[key] = _json.loads(value.strip() or "[]")
        else:
            patch[key] = _coerce(value.strip())
    return _ok(uiprefs.write_prefs(paths, patch))


def add_parsers(sub):
    """把 web / webctl / prefs 的定义挂到子命令表上。"""
    web = sub.add_parser("web")
    web.add_argument("--scene", required=True)
    web.add_argument("--port", type=int, default=0)
    web.add_argument("--mode", default="light", choices=["light", "watch"])
    web.add_argument("--open-browser", dest="open_browser", action="store_true", default=None,
                     help="强制打开浏览器（压过设置页的开关）")
    web.add_argument("--app", dest="app_mode", action="store_true",
                     help="配合 --open-browser：用 Edge/Chrome --app 开独立窗口")
    web.add_argument("--no-browser", dest="open_browser", action="store_false",
                     help="强制不打开浏览器（压过设置页的开关）")

    # 网页遥控：ai 工具 serial_web 用的。web 是前台阻塞，webctl 是"起完就返回"
    webctl = sub.add_parser("webctl")
    webctl.add_argument("--action", default="status",
                        choices=["open", "status", "close", "reap"])
    webctl.add_argument("--scene", default="", help="留空 = 唯一的场景")
    webctl.add_argument("--port", type=int, default=0, help="0 = 自动挑（8898 起）")
    webctl.add_argument("--mode", default="light", choices=["light", "watch"])
    webctl.add_argument("--open-browser", dest="open_browser", action="store_true",
                        default=None,
                        help="这次起页面时顺手打开浏览器（只在'从没有到有'时生效）")
    webctl.add_argument("--no-browser", dest="open_browser", action="store_false",
                        help="明确不打开浏览器（默认就是这条）")
    webctl.add_argument("--force-browser", dest="force_window", action="store_true",
                        help="页面已经在跑也弹一次——只有用户亲口说要才传")
    webctl.add_argument("--session", default="", help="这次打开页面所属的 DSH 会话 id")
    webctl.add_argument("--by", default="", help="谁在操作：human 可越过值守拦截")
    webctl.add_argument("--app", dest="app_mode", action="store_true",
                        help="用 Edge/Chrome 的 --app 模式开无地址栏独立窗口（独立 userData）")
    webctl.add_argument("--reopen-if-idle", dest="reopen_if_idle", action="store_true",
                        help="页面在跑但浏览器窗口已关（看客心跳断了）→ 再弹一次；给自动路径用")

    # UI 偏好：设置页读写。不带 --set 就是读。
    prefs = sub.add_parser("prefs")
    prefs.add_argument("--set", action="append", metavar="KEY=VALUE",
                       help="写一个偏好项；不带就是读")
