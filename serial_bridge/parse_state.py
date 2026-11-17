# -*- coding: utf-8 -*-
"""A1-A3：解析状态四态（ok/partial/no-match/failed）+ observe/ask 同步（14:30 派工）。

四态定义（对面 14:30 点名）
    ok        每一行都落进某个已知报文，且都渲染出了字段
    partial   有报文渲染出来了，但还有一部分行没落进任何已知报文
    no-match  一行都没落进已知报文（例如 V 的回包 "OK VER ..." 不在 profile 里）
              —— 这**不是失败**，只是这段样本里没有 profile 认识的帧
    failed    真正出问题：profile 分帧方式不支持、解析抛异常、字段全是非数值

为什么必须分开
    以前 no-match 和 failed 都写"解析失败"，页面一片红 ——
    可"这段数据里没有我认识的帧"是完全正常的（V/P 的回包就不是遥测帧）。
"""
STATES = ("ok", "partial", "no-match", "failed")
LABEL = {"ok": "解析 ok", "partial": "部分解析", "no-match": "没有匹配帧", "failed": "解析失败"}


def state_of(rendered, total_rows=0):
    """由 fieldview.render 的结果推断状态。rendered 是它返回的 dict。"""
    rendered = rendered or {}
    parsed_rows = int(rendered.get("parsed_rows") or 0)
    total = int(total_rows or rendered.get("total_rows") or 0)
    if rendered.get("error"):
        return "failed"
    if not rendered.get("text"):
        return "failed" if rendered.get("fatal") else "no-match"
    if total and parsed_rows and parsed_rows < total:
        return "partial"
    return "ok"


def label(state):
    return LABEL.get(str(state or ""), str(state or "?"))
