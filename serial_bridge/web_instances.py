# -*- coding: utf-8 -*-
"""B4：找同场景已在跑的网页实例（实例文件可能没写成，所以再扫一遍常见端口）。"""
import json
import socket
import urllib.parse
import urllib.request

PORTS = tuple(range(8898, 8906))


def url_alive(url, timeout=0.2):
    """H21b：只做 TCP 连接判断"这个页面还在不在"，不等 /status 的 JSON。

    热启动只要确认实例还活着；/status 在页面忙时要 0.5~1s，会拖慢「打开页面」。
    """
    try:
        parsed = urllib.parse.urlparse(str(url or ""))
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def find_registered(paths, scene_name):
    """H21b：先看页面自己的登记（state/pages.json），别一上来扫 8 个端口。

    - 有活页：只探活它们登记的 url（最多几个，每个 0.3s 上限）
    - 没有**同场景**活页：返回 ""（冷启动快路径，绝不借别的场景的页面）
    - 读登记失败：返回 None，让调用方退回原来的端口扫描
    """
    try:
        from . import page_registry
        rows = page_registry.alive_rows(paths)
    except Exception:
        return None
    if not rows:
        return ""
    for row in rows:
        if str(row.get("scene") or "") != str(scene_name):
            continue
        probe = str(row.get("url") or "").rstrip("/")
        if not probe:
            continue
        try:
            with urllib.request.urlopen(probe + "/ping", timeout=0.3) as resp:
                if resp.status != 200:
                    continue
        except Exception:
            continue
        return {"url": probe, "scene": str(scene_name), "pid": row.get("pid")}
    return ""


def find_other(paths, scene_name):
    """有没有**别的场景**的活页（P1：同一时间只允许一个页面，撞到要拒绝）。"""
    try:
        from . import page_registry
        rows = page_registry.alive_rows(paths)
    except Exception:
        return ""
    for row in rows:
        if str(row.get("scene") or "") == str(scene_name):
            continue
        probe = str(row.get("url") or "").rstrip("/")
        if not probe:
            continue
        try:
            with urllib.request.urlopen(probe + "/ping", timeout=0.3) as resp:
                if resp.status != 200:
                    continue
        except Exception:
            continue
        return {"url": probe, "scene": str(row.get("scene") or ""), "pid": row.get("pid")}
    return ""


def find_existing(scene_name, skip_url=""):
    """返回同场景活页面的 url（http://127.0.0.1:port），没有就返回 ""。"""
    for port in PORTS:
        probe = "http://127.0.0.1:%d" % port
        if probe == (skip_url or "").rstrip("/"):
            continue
        try:
            with urllib.request.urlopen(probe + "/status", timeout=0.1) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            continue
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        if payload.get("scene") == scene_name:
            return {"url": probe, "scene": scene_name, "pid": payload.get("pid")}
    return ""


def find_any(skip_url=""):
    """任意场景的活页面（P1：不同场景也不许同时开）。"""
    for port in PORTS:
        probe = "http://127.0.0.1:%d" % port
        if probe == (skip_url or "").rstrip("/"):
            continue
        try:
            with urllib.request.urlopen(probe + "/status", timeout=0.1) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            continue
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        scene = payload.get("scene") or ""
        if scene:
            return {"url": probe, "scene": scene, "pid": payload.get("pid")}
    return ""


def refuse(existing, current_scene):
    """P1：把"已有页面"变成给调用方的 JSON（带场景/pid/url）。"""
    scene = (existing or {}).get("scene") or ""
    pid = (existing or {}).get("pid") or "未知"
    url = (existing or {}).get("url") or ""
    if scene == current_scene:
        message = "这个场景已经有一个网页实例在运行（pid=%s），不再重复启动。" % pid
    else:
        message = "已有「%s」页面在跑（pid=%s，%s），请先关闭它再开新页面。" % (scene, pid, url)
    return {"ok": False, "error": message, "url": url, "scene": scene, "pid": pid}
