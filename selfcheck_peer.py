# -*- coding: utf-8 -*-
"""E3 v0 自检：名册/四个工具/投递/幂等/扩展位（node 直接加载 tools/peer.js）。"""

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
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const ROOT = process.env.PEER_ROOT;
const mod = await import(pathToFileURL(ROOT + '/tools/peer.js').href);

const prompts = [];
const sessions = new Map([
  ['session-lead', { sessionId: 'session-lead', running: true, agentAvailable: true }],
  ['session-dev', { sessionId: 'session-dev', running: false, agentAvailable: false }],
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
if (defs.size !== 4) { console.log(JSON.stringify({ fatal: 'expected 4 tools, got ' + defs.size })); process.exit(0); }

const list = await defs.get('serial_peer_list').execute({});
const who = await defs.get('serial_peer_whoami').execute({});
const sent = await defs.get('serial_peer_send').execute({ to: 'dev', kind: 'question', text: 'ping', id: 'm-1' });
const dup = await defs.get('serial_peer_send').execute({ to: 'dev', kind: 'info', text: 'again', id: 'm-1' });
const bad = await defs.get('serial_peer_send').execute({ to: 'nobody', kind: 'info', text: 'x' });
const inbox = await defs.get('serial_peer_inbox').execute({});
const ext = await defs.get('serial_peer_list').execute({});

let disabled = 0;
mod.register({ register: () => { disabled += 1; }, peer: null });

console.log(JSON.stringify({
  count: defs.size, list, who, sent, dup, bad, inbox, ext,
  prompts: prompts.length, disabled,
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
            print("node failed:", (proc.stdout or "")[-500:], (proc.stderr or "")[-500:])
            print("PASS 0 / FAIL 1")
            return 1
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        if data.get("fatal"):
            print("fatal:", data["fatal"])
            return 1
        check("注册了 4 个 peer 工具", data.get("count") == 4, data.get("count"))
        listing = data["list"]
        ids = [row["id"] for row in listing["rows"]]
        check("名册列出 lead/dev", ids == ["lead", "dev"], ids)
        selfs = [row["id"] for row in listing["rows"] if row["self"]]
        check("self 标注正确", selfs == ["lead"], selfs)
        dev = [row for row in listing["rows"] if row["id"] == "dev"][0]
        check("dev 显示空闲/已绑定", dev["running"] is False and dev["bound"] is True, dev)
        check("扩展位 allow 被记录为未启用",
              any(note["field"] == "allow" for note in listing["notes"]), listing["notes"])
        check("whoami = lead", data["who"]["id"] == "lead", data["who"])
        check("投递成功", data["sent"]["ok"] is True and data["sent"]["message"]["status"] == "delivered", data["sent"])
        check("投递只调一次 prompt", data["prompts"] == 1, data["prompts"])
        check("幂等：重复 id 不再投", data["dup"].get("duplicate") is True and data["prompts"] == 1, data["dup"])
        check("未知目标报错清晰", data["bad"]["ok"] is False and data["bad"]["code"] == "peer/unknown-target", data["bad"])
        check("inbox 能读回消息", len(data["inbox"]["messages"]) == 1, data["inbox"])
        check("关着时不注册任何 peer 工具", data["disabled"] == 0, data["disabled"])
        files = os.listdir(os.path.join(runtime, "state"))
        check("落地文件：peer-messages.jsonl / peer-events.jsonl",
              "peer-messages.jsonl" in files and "peer-events.jsonl" in files, files)
        rows = open(os.path.join(runtime, "state", "peer-messages.jsonl"), encoding="utf-8").read().strip().splitlines()
        check("幂等后 jsonl 只有 1 条", len(rows) == 1, len(rows))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    failed = [row for row in results if not row[1]]
    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(results) - len(failed), len(failed)))
    for name, _c, detail in failed:
        print("  · %s | %s" % (name, detail))
    print("=" * 70)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
