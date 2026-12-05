# -*- coding: utf-8 -*-
"""B4：找同场景已在跑的网页实例（实例文件可能没写成，所以再扫一遍常见端口）。"""
import json
import urllib.request

PORTS = tuple(range(8898, 8906))


def find_existing(scene_name, skip_url=""):
    """返回同场景活页面的 url（http://127.0.0.1:port），没有就返回 ""。"""
    for port in PORTS:
        probe = "http://127.0.0.1:%d" % port
        if probe == (skip_url or "").rstrip("/"):
            continue
        try:
            with urllib.request.urlopen(probe + "/status", timeout=0.4) as resp:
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
            with urllib.request.urlopen(probe + "/status", timeout=0.4) as resp:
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
