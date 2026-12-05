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
        if (data.get("data") or {}).get("scene") == scene_name:
            return probe
    return ""
