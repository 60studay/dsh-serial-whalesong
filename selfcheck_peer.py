# -*- coding: utf-8 -*-
"""E3 v0 自检：名册/工具/投递/幂等/收件箱只收件/blank 拒绝/mode/绑定/扩展位。"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = os.environ.get("DSH_NODE") or r"C:\Users\Lenovo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"

HARNESS = r"""
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const ROOT = process.env.PEER_ROOT;
const mod = await import(pathToFileURL(ROOT + '/tools/peer.js').href);

const prompts = [];
const sessions = new Map([
  ['session-lead', { sessionId: 'session-lead', running: true, agentAvailable: true, blank: false }],
  ['session-dev', { sessionId: 'session-dev', running: false, agentAvailable: false, blank: false }],
  ['session-blank', { sessionId: 'session-blank', running: false, agentAvailable: false, blank: true }],
]);
const hostCtx = {
  get: (name) => (name === 'sessionController' ? {
    list: async () => ({ items: [...sessions.values()] }),
    prompt: async (request) => { prompts.push(request); return { accepted: true }; },
  } : undefined),
};
const peer = {
  enabled: true,
  runtimeRoot: process.env.PEER_RUNTIME,
  hostCtx,
  selfSession: () => 'session-lead',
  boardPath: () => '',
};

const defs = new Map();
mod.register({ register: (def) => defs.set(def.name, def), peer });
if (defs.size !== 6) { console.log(JSON.stringify({ fatal: 'expected 6 tools, got ' + defs.size })); process.exit(0); }

const list = await defs.get('serial_peer_list').execute({});
const who = await defs.get('serial_peer_whoami').execute({});
const sent = await defs.get('serial_peer_send').execute({ to: 'dev', kind: 'question', text: 'ping', id: 'm-1', mode: 'steer' });
const dup = await defs.get('serial_peer_send').execute({ to: 'dev', kind: 'info', text: 'again', id: 'm-1' });
const promptsAfterDup = prompts.length;
const bad = await defs.get('serial_peer_send').execute({ to: 'nobody', kind: 'info', text: 'x' });
const blank = await defs.get('serial_peer_send').execute({ to: 'blanky', kind: 'info', text: 'x', id: 'm-blank' });
const inboxPlain = await defs.get('serial_peer_inbox').execute({});
const inboxOut = await defs.get('serial_peer_inbox').execute({ outbox: true });

// dev 回一条给 lead，收件箱应能看到
peer.selfSession = () => 'session-dev';
const reply = await defs.get('serial_peer_send').execute({ to: 'lead', kind: 'info', text: 'pong', id: 'm-2' });
peer.selfSession = () => 'session-lead';
const inboxAfter = await defs.get('serial_peer_inbox').execute({});

const bind = await defs.get('serial_peer_bind').execute({ as: 'qa', role: 'human-proxy', hardware: false });
const whoAfterBind = await defs.get('serial_peer_whoami').execute({});

// 派工草稿：建 -> 改 -> 发（带编辑后的 body）-> 重复发失败；丢弃不发但留痕
const dispatchMod = await import(pathToFileURL(ROOT + '/helpers/dispatch.js').href);
const channelMod = await import(pathToFileURL(ROOT + '/helpers/peer_channel.js').href);
const draftTool = await defs.get('serial_peer_draft').execute({
  target: 'dev', summary: '跑一轮自检', why: '验证草稿链路', accept: '面板看到卡片', body: 'body 原始',
});
const draftId = draftTool.draft.id;
const pendingAfterCreate = dispatchMod.pendingCount(process.env.PEER_RUNTIME);
const rows = channelMod.loadRoster(process.env.PEER_RUNTIME).rows;
const promptsBeforeApprove = prompts.length;
const approve = await dispatchMod.approveDraft({
  runtimeRoot: process.env.PEER_RUNTIME, hostCtx, rows, id: draftId, body: 'body 改后', by: 'panel',
});
const approve2 = await dispatchMod.approveDraft({
  runtimeRoot: process.env.PEER_RUNTIME, hostCtx, rows, id: draftId, by: 'panel',
});
const pendingAfterApprove = dispatchMod.pendingCount(process.env.PEER_RUNTIME);
const lastPromptText = String((prompts[prompts.length - 1] || {}).content?.[0]?.text || '');
const lastMessage = JSON.parse(fs.readFileSync(process.env.PEER_RUNTIME + '/state/peer-messages.jsonl', 'utf8')
  .trim().split('\n').pop());
const throwaway = dispatchMod.createDraft(process.env.PEER_RUNTIME, {
  from: 'lead', target: 'dev', title: '要丢的', body: 'dont send',
});
const promptsBeforeDiscard = prompts.length;
const discard = dispatchMod.discardDraft(process.env.PEER_RUNTIME, throwaway.draft.id, 'panel');
const promptsAfterDiscard = prompts.length;
const pendingAfterDiscard = dispatchMod.pendingCount(process.env.PEER_RUNTIME);
const draftLines = fs.readFileSync(process.env.PEER_RUNTIME + '/state/dispatch-drafts.jsonl', 'utf8')
  .trim().split('\n').length;

let disabled = 0;
mod.register({ register: () => { disabled += 1; }, peer: null });

console.log(JSON.stringify({
  count: defs.size, list, who, sent, dup, bad, blank, inboxPlain, inboxOut, reply,
  inboxAfter, bind, whoAfterBind, prompts: prompts.length,
  promptModes: prompts.map((p) => p.mode), promptsAfterDup, disabled,
  draftId, draftTool, pendingAfterCreate, approve, approve2, pendingAfterApprove, lastPromptText, lastMessage,
  promptsBeforeApprove, promptsBeforeDiscard, promptsAfterDiscard,
  discard, pendingAfterDiscard, draftLines,
  roster: JSON.parse(fs.readFileSync(process.env.PEER_RUNTIME + '/state/agents.json', 'utf8')),
}));
"""


def main():
    root = tempfile.mkdtemp(prefix="whpeer_")
    runtime = os.path.join(root, "runtime")
    os.makedirs(os.path.join(runtime, "state"), exist_ok=True)
    roster = {
        "_comment": "test",
        "agents": [
            {"id": "lead", "name": "lead", "session": "session-lead", "role": "brain",
             "hardware": False, "can": [], "notes": "boss", "allow": ["dev"]},
            {"id": "dev", "name": "dev", "session": "session-dev", "role": "spine",
             "hardware": True, "can": ["serial_*"], "notes": "worker"},
            {"id": "blanky", "name": "blanky", "session": "session-blank", "role": "spine",
             "hardware": False, "can": []},
        ],
    }
    with open(os.path.join(runtime, "state", "agents.json"), "w", encoding="utf-8") as handle:
        json.dump(roster, handle, ensure_ascii=False)

    env = dict(os.environ)
    env["PEER_ROOT"] = HERE
    env["PEER_RUNTIME"] = runtime
    env["PYTHONIOENCODING"] = "utf-8"
    harness = os.path.join(root, "harness.mjs")
    with open(harness, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(HARNESS)
    proc = subprocess.run([NODE, harness], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)

    results = []

    def check(name, cond, detail=""):
        results.append((name, cond, detail))

    try:
        if proc.returncode != 0:
            print("node failed:", (proc.stdout or "")[-400:], (proc.stderr or "")[-400:])
            print("PASS 0 / FAIL 1")
            return 1
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        if data.get("fatal"):
            print("fatal:", data["fatal"])
            return 1
        check("注册了 6 个 peer 工具", data["count"] == 6, data["count"])
        rows = {row["id"]: row for row in data["list"]["rows"]}
        check("名册 lead/dev/blanky", sorted(rows) == ["blanky", "dev", "lead"], sorted(rows))
        check("self = lead", [row["id"] for row in data["list"]["rows"] if row["self"]] == ["lead"])
        check("dev 空闲/已绑定", rows["dev"]["running"] is False and rows["dev"]["bound"] is True)
        check("allow 扩展位记为未启用",
              any(note["field"] == "allow" for note in data["list"]["notes"]))
        check("whoami = lead", data["who"]["id"] == "lead", data["who"])
        check("投递成功", data["sent"]["ok"] is True and data["sent"]["message"]["status"] == "delivered")
        check("mode=steer 透传到 prompt", "steer" in data["promptModes"], data["promptModes"])
        check("返回里标明 mode", data["sent"].get("mode") == "steer", data["sent"].get("mode"))
        check("幂等：重复 id 不再投", data["dup"].get("duplicate") is True
              and data.get("promptsAfterDup") == 1, data.get("promptsAfterDup"))
        check("未知目标报错清晰",
              data["bad"]["ok"] is False and data["bad"]["code"] == "peer/unknown-target", data["bad"])
        check("blank 目标被拒绝",
              data["blank"]["ok"] is False and data["blank"]["code"] == "peer/blank-target", data["blank"])
        check("收件箱默认不含自己发的", data["inboxPlain"]["total"] == 0, data["inboxPlain"]["total"])
        check("outbox=true 能看到自己发的", data["inboxOut"]["total"] == 2, data["inboxOut"]["total"])
        check("对方回执后收件箱=1", data["inboxAfter"]["total"] == 1, data["inboxAfter"]["total"])
        check("收件箱方向标记 in", data["inboxAfter"]["messages"][0]["direction"] == "in",
              data["inboxAfter"]["messages"][0].get("direction"))
        check("peer_bind 新建并绑定", data["bind"]["ok"] and data["bind"]["id"] == "qa", data["bind"])
        check("绑定后 whoami = qa", data["whoAfterBind"]["id"] == "qa", data["whoAfterBind"])
        bound = [row for row in data["roster"]["agents"] if row.get("session") == "session-lead"]
        check("同一个会话只留在一条名册记录上", len(bound) == 1, bound)
        check("关着时不注册任何 peer 工具", data["disabled"] == 0, data["disabled"])
        # 派工草稿 + 人工确认
        draft_tool = data["draftTool"]
        check("serial_peer_draft 建出 pending 草稿",
              draft_tool.get("ok") is True and draft_tool["draft"]["status"] == "pending", draft_tool)
        check("草稿工具报 confirm 模式", draft_tool.get("autonomy") == "confirm", draft_tool.get("autonomy"))
        check("建草稿后待派工=1", data["pendingAfterCreate"] == 1, data["pendingAfterCreate"])
        check("审批后状态 sent",
              data["approve"].get("ok") is True and data["approve"]["draft"]["status"] == "sent",
              data["approve"])
        check("审批只发一次 prompt", data["prompts"] == data["promptsBeforeApprove"] + 1,
              (data["promptsBeforeApprove"], data["prompts"]))
        check("发送的是编辑后的正文",
              "body 改后" in data["lastPromptText"] and "body 原始" not in data["lastPromptText"],
              data["lastPromptText"][:120])
        check("消息 reply_to = 草稿 id", data["lastMessage"].get("reply_to") == data["draftId"],
              data["lastMessage"].get("reply_to"))
        check("重复审批被拒",
              data["approve2"].get("ok") is False and data["approve2"].get("code") == "dispatch/not-pending",
              data["approve2"])
        check("审批后待派工=0", data["pendingAfterApprove"] == 0, data["pendingAfterApprove"])
        check("丢弃不发消息", data["discard"].get("ok") is True
              and data["discard"]["draft"]["status"] == "discarded"
              and data["promptsAfterDiscard"] == data["promptsBeforeDiscard"],
              (data["discard"], data["promptsBeforeDiscard"], data["promptsAfterDiscard"]))
        check("丢弃后待派工=0", data["pendingAfterDiscard"] == 0, data["pendingAfterDiscard"])
        check("草稿 jsonl 有留痕（创建/审批/丢弃都追加）", data["draftLines"] == 4, data["draftLines"])
        files = os.listdir(os.path.join(runtime, "state"))
        check("落地文件齐全",
              "peer-messages.jsonl" in files and "peer-events.jsonl" in files
              and "dispatch-drafts.jsonl" in files, files)
        lines = open(os.path.join(runtime, "state", "peer-messages.jsonl"),
                     encoding="utf-8").read().strip().splitlines()
        check("消息记录 4 条（m-1/m-blank/m-2/派工）", len(lines) == 4, len(lines))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    failed = [row for row in results if not row[1]]
    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(results) - len(failed), len(failed)))
    for name, _cond, detail in failed:
        print("  · %s | %s" % (name, detail))
    print("=" * 70)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
