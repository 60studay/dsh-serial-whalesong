# -*- coding: utf-8 -*-
"""H28：一个场景都没有时，也能把网页起起来。

判据（通讯板 18:35）：
  · protocols/ 清空后 webctl open -> 页面起来，/ping 200、/status 有 scene
  · 页面里选 COM 口 + 波特率就能发（不需要落盘配置）
  · 恢复场景目录后行为与现在完全一致

做法：临时“直连”场景只活在内存里（Scene 对象 + 默认 cfg），
不写 config.json、不进 protocols/，页面切场景/新建场景后照常走既有逻辑。
"""

import os

from .config import Scene, list_scenes

DIRECT_NAME = "直连"


def scene_names(paths):
    """现有场景名列表；读失败当 0 个（起页面优先，不因为坏目录卡死）。"""
    try:
        return [str(item.get("name") or "") for item in
                list_scenes(paths["common_config"], paths["protocol_root"])
                if item.get("name")]
    except Exception:
        return []


def is_zero(paths):
    return not scene_names(paths)


def build(paths, name=DIRECT_NAME):
    """临时直连场景：只有默认串口参数，没有持久化文件。"""
    directory = os.path.join(str(paths.get("runtime_root") or "."), "direct-scene")
    cfg = {
        "baud": 115200,
        "encoding": "auto",
        "web_port": 0,
        # 页面发送走 com/baud 覆盖，不依赖场景里写死口
        "port": "",
    }
    return Scene(name, directory, cfg, None)
