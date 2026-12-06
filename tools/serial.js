/* 鲸歌工具层 · 串口读写与状态（serial_list / send / read / info / status）。
 * 这五个工具互相不共享状态：每次 execute 都独立跑一次 CLI。
 */

import { renderError } from '../helpers/errors.js';
import { sendDirect } from '../helpers/direct.js';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));

export function register({ register, runCli, sceneParam, logRoot, autoOpen }) {
// ── serial_list ────────────────────────────────────────────────────────────
register({
  name: 'serial_list',
  description:
        'START HERE: list serial ports (usable without a scene) and configured scenes. Call it before the first send. Pitfall: stale scenes may point at an old COM.',
  parameters: {},
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['ports', 'scenes', 'logRoot', 'directHint'],
      properties: {
        ports: {
          type: 'array',
          items: {
            type: 'object',
            additionalProperties: false,
            required: ['device', 'description', 'vidPid'],
            properties: {
              device: { type: 'string' },
              description: { type: 'string' },
              vidPid: { type: 'string' },
              alias: { type: 'string' },
              location: { type: 'string' },
            },
          },
        },
        scenes: {
          type: 'array',
          items: {
            type: 'object',
            additionalProperties: false,
            required: ['name', 'com', 'match', 'baud', 'newline', 'hasProtocol', 'resolved',
                       'origin', 'enabled'],
            properties: {
              name: { type: 'string' },
              com: { type: 'string' },
              match: { type: 'string' },
              baud: { type: 'integer' },
              newline: { type: 'string' },
              hasProtocol: { type: 'boolean' },
              origin: { type: 'string', description: 'sample = bundled example; user = created by the user or the AI.' },
              enabled: { type: 'boolean', description: 'Whether this scene is enabled in the current workspace.' },
              resolved: {
                type: 'object',
                additionalProperties: false,
                required: ['device', 'source', 'note'],
                properties: {
                  device: { type: 'string' },
                  source: { type: 'string', description: 'Which rule matched: match_vid_pid / match / com / only_port.' },
                  note: { type: 'string', description: 'Non-empty when the port moved and was auto-corrected.' },
                },
              },
              resolveError: { type: 'string', description: 'Present when this scene cannot resolve a port.' },
            },
          },
        },
        logRoot: { type: 'string' },
        directHint: { type: 'string', description: 'Reminder that any port can be used directly, without a scene.' },
      },
    },
    render: (_args, value) => {
      const lines = ['<type>serial_ports</type>'];
      if (value.ports.length === 0) {
        lines.push('<ports>（没有检测到串口：检查 USB 线/驱动是否插好）</ports>');
      } else {
        lines.push('<ports>');
        for (const port of value.ports) {
          const extra = port.vidPid ? `  [${port.vidPid}]` : '';
          // 16:25：显示成「示例设备线 · COM7(1-9)  描述」，口号不再是唯一信息
          // 16:35 A2：没起名的位置也要看得出来，别只剩一个口号
          const tag = port.alias ? `${port.alias} · `
            : (port.location ? `未命名口(${port.location}) · ` : '');
          const loc = port.location ? `(${port.location})` : '';
          lines.push(`  ${tag}${port.device}${loc}  ${port.description}${extra}`);
        }
        lines.push('</ports>');
      }
      // 20:50（同步单第 5 件）：把 direct_hint 渲染出来 —— 数据一直有，但没人读，
      // 结果 AI 看不到"不需要场景也能直接发"。
      if (value.directHint) lines.push('<direct>', value.directHint, '</direct>');
      if (value.scenes.length === 0) {
        lines.push('<scenes hint="场景配置可选，不知道就用端口直连">（还没有场景配置）</scenes>');
      } else {
        // 「场景配置」= 这个设备用哪个口、多少波特率、发什么命令、回什么算正常。
        // 对外一律这么叫（用户原话：叫"场景"，路人看不懂）。
        lines.push('<scenes hint="场景配置 = 这个设备用哪个口、多少波特率、发什么命令、回什么算正常；不知道就用端口直连">');
        for (const scene of value.scenes) {
          // 场景来源与启用状态：让 AI 一眼看出"这是示例还是我的"、"现在能不能用"
          const tag = scene.origin === 'user' ? '[我的]' : '[示例]';
          const state = scene.enabled ? '' : '（未启用）';
          const head = `${scene.name} ${tag}${state}  →  ${scene.baud || '?'} 8N1`;
          if (!scene.resolved || scene.resolved.device === '') {
            // 1.34a：**不再判死**。场景只是"长期配置"，不是入场券 ——
            // 解析不出来时把候选口列出来，并给出下一条能直接执行的调用。
            const reason = String(scene.resolveError || '串口不可用').split('\n')[0];
            // 1.64：只列**这个场景真正匹配到的**口。以前把全部端口当候选，
            // 于是"匹配到 2 个"后面跟着 8 个串口（含 6 个蓝牙虚拟口）。
            const candidates = (Array.isArray(scene.candidates) && scene.candidates.length)
              ? scene.candidates
              : [];
            lines.push(`  ${head}  ⚠ ${reason}`);
            if (candidates.length > 0) {
              lines.push(`      候选（本场景匹配到的）：${candidates.join(' / ')}`);
              const guess = candidates.find((device) => /CH340|CH341|CP210|FT232/i.test(
                value.ports.find((port) => port.device === device)?.description ?? '')) || candidates[0];
              lines.push(`      直接可发：serial_send({com:"${guess}", command:"AT"})`);
            }
            continue;
          }
          lines.push(`  ${head}  ${scene.resolved.device}（${scene.resolved.source}）` +
            `${scene.hasProtocol ? '' : '  (无 protocol.md)'}`);
          if (scene.resolved.note) lines.push(`      ⚠ ${scene.resolved.note}`);
        }
        lines.push('</scenes>');
      }
      lines.push(`<log_root>${value.logRoot}</log_root>`);
      return [{ type: 'text', text: lines.join('\n') }];
    },
  },
  isConcurrencySafe: () => true,
  async execute() {
    const data = await runCli(['scan']);
    return {
      ports: (data.ports ?? []).map((port) => ({
        device: port.device ?? '',
        description: port.description ?? '',
        vidPid: port.vid_pid ?? '',
      })),
      scenes: (data.scenes ?? []).map((scene) => ({
        name: scene.name,
        com: scene.com ?? '',
        match: scene.match ?? '',
        baud: Number(scene.baud) || 0,
        newline: scene.newline ?? '\\r\\n',
        hasProtocol: Boolean(scene.has_protocol),
        origin: scene.origin ?? 'sample',
        enabled: Boolean(scene.enabled),
        resolved: scene.resolved
          ? {
              device: scene.resolved.device ?? '',
              source: scene.resolved.source ?? '',
              note: scene.resolved.note ?? '',
            }
          : {
              device: '',
              source: '',
              note: '',
            },
        ...(scene.resolve_error
          ? { resolveError: renderError(scene.resolve_error.kind, scene.resolve_error) }
          : {}),
      })),
      logRoot,
      directHint: data.direct_hint ?? '',
    };
  },
});

// ── serial_send ────────────────────────────────────────────────────────────


register({
  name: 'serial_send',
  description:
        'Send one command and return the reply; pass `scene`, or `com` + `baud`. '
    + 'Motion cmds: confirm the device is clear, then send stop. A must report RUNNING before S moves; A send is retried up to 3 times.',
  parameters: {
    scene: { ...sceneParam, required: false,
      description: 'Scene name (optional; use `com` to send without a scene).' },
    com: { type: 'string', description: 'Port for this call, e.g. COM10 (overrides the scene port).' },
    baud: { type: 'integer', description: 'Baud for this call, e.g. 115200.' },
    command: { type: 'string', required: true,
      description: 'Command text without line ending (the scene appends its own).' },
    confirm: { type: 'boolean',
      description: 'Send even if the scene marks it dangerous (kind: dangerous_command).' },
    autoBaud: { type: 'boolean',
      description: 'Try common baud rates; returns the one that answered plus evidence.' },
    hold: { type: 'boolean',
      description: 'Keep the port open for the next calls (multi-step AT). Auto-released after 60s idle; serial_close ends it now.' },
    wait: { type: 'boolean',
      description: 'false = do not wait for the reply (read it later with serial_read); true (default) waits.' },
  },
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['scene', 'command', 'port', 'response', 'responseHex', 'bytes', 'empty'],
      properties: {
        scene: { type: 'string' },
        command: { type: 'string' },
        port: { type: 'string', description: 'The port actually used after auto-matching.' },
        portSource: { type: 'string' },
        note: { type: 'string', description: 'Non-empty when the port was auto-corrected.' },
        response: { type: 'string' },
        responseHex: { type: 'string' },
        bytes: { type: 'integer' },
        empty: { type: 'boolean' },
        warning: { type: 'string', description: 'Present when the device stayed silent.' },
        submitted: { type: 'boolean', description: 'True when wait=false: the bytes are out, the reply was not waited for.' },
        baud: { type: 'integer', description: 'Baud rate that answered (autoBaud=true).' },
        hints: {
          type: 'array',
          items: { type: 'string' },
        },
        baudTried: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              baud: { type: 'integer' },
              kind: { type: 'string', description: 'no_valid_response / no_response / port_busy …' },
            },
            required: ['baud'],
            additionalProperties: false,
          },
        },
        sessionSeq: { type: 'integer', description: 'Which command this was inside the held session (hold=true).' },
        submitMs: { type: 'integer', description: 'Time until the bytes were on the wire.' },
      },
    },
    render: (_args, value) => {
      const head = [`<scene>${value.scene}</scene>`, `<tx>${value.command}</tx>`, `<port>${value.port}</port>`];
      if (value.note) head.push(`<note>${value.note}</note>`);
      const body = value.submitted
        ? '（已发出，未等回显；用 serial_read 取回显）'
        : (value.empty ? '(无回显)' : `${value.response}\n【hex】${value.responseHex}`);
      const lines = [...head, '<rx>', body, '</rx>'];
      if (Number.isFinite(value.submitMs)) lines.push(`<submit_ms>${value.submitMs}</submit_ms>`);
      if (Array.isArray(value.baudTried) && value.baudTried.length) {
        lines.push(`<baud_tried>${value.baudTried.map((t) => `${t.baud}:${t.kind || '?'}`).join(' ')}</baud_tried>`);
      }
      // 21:10：乱码/波特率不对这类提示要在工具输出里看到（以前只在 CLI 里有）
      for (const hint of (value.hints || [])) lines.push(`<hint>${hint}</hint>`);
      if (value.warning) lines.push(`<warning>${value.warning}</warning>`);
      return [{ type: 'text', text: lines.join('\n') }];
    },
    presentationMeta: (_args, value) => ({ scene: value.scene }),
  },
  isConcurrencySafe: () => false,
  async execute(args) {
    // F2：A 是使能命令，必须先确认 RUNNING；失败自动重试（最多 3 次）
    const enable = /^A(\s|$)/i.test(String(args?.command ?? '').trim());
    const max = enable ? 3 : 1;
    let lastError;
    for (let attempt = 1; attempt <= max; attempt += 1) {
      try {
        return await sendOnce(args);
      } catch (err) {
        lastError = err;
        if (attempt < max) await new Promise((resolve) => setTimeout(resolve, 300));
      }
    }
    throw lastError;
  },
});

  async function sendOnce(args) {
    const scene = String(args?.scene ?? '').trim();
    const com = String(args?.com ?? '').trim();
    const baud = Number(args?.baud) || 0;
    const command = typeof args?.command === 'string' ? args.command
      : (typeof args?.text === 'string' ? args.text : '');
    if (!scene && !com) {
      throw new Error('要么给 scene（用 serial_list 看有哪些），要么给 com（例如 "COM10"）。'
        + ' 例：serial_send({com:"COM10", text:"AT"})');
    }
    if (command.trim() === '') throw new Error('command 不能为空');

    const wait = args?.wait !== false;      // 默认 true

    // 方案 A（对面 11:05）：daemon -> 页面 -> spawn。直连成功就不 spawn（省 ~0.9 秒）。
    // 只在"最普通的那条路"上直连：带 --hold / --auto-baud / --confirm / --no-wait 的
    // 走 CLI，避免把特殊语义复制成两份。
    if (scene && wait && !args?.hold && !args?.autoBaud && !args?.confirm) {
      const direct = await sendDirect({
        scene, com, baud, command, wait, pluginRoot: path.resolve(__dirname, '..'),
      });
      if (direct) {
        // 直连没走 runCli，钩子会漏：这里补一次（不 await、异常吞掉）
        try { autoOpen && autoOpen(scene); } catch (_) { /* ignore */ }
        return {
          scene: direct.scene, command: direct.command, port: direct.port,
          portSource: direct.port_source, note: direct.note || '',
          response: direct.response, responseHex: direct.response_hex,
          bytes: direct.bytes, empty: direct.empty, hints: direct.hints || [],
          ...(direct.baud ? { baud: direct.baud } : {}),
          ...(direct.submitted ? { submitted: true } : {}),
          ...(Number.isFinite(direct.session_seq) ? { sessionSeq: direct.session_seq } : {}),
          ...(direct.warning ? { warning: direct.warning } : {}),
        };
      }
    }

    const argv = ['send', '--command', command, '--as', 'ai'];
    if (scene) argv.push('--scene', scene);
    if (com) argv.push('--com', com);
    if (baud) argv.push('--baud', String(baud));
    if (args?.confirm === true) argv.push('--yes');
    if (args?.autoBaud === true) argv.push('--auto-baud');
    if (args?.hold === true) argv.push('--hold');
    if (!wait) argv.push('--no-wait');
    const data = await runCli(argv);
    return {
      scene: data.scene ?? scene,
      command: data.command ?? command,
      port: data.port ?? '',
      portSource: data.port_source ?? '',
      note: data.note ?? '',
      response: data.response ?? '',
      responseHex: data.response_hex ?? '',
      bytes: Number(data.bytes) || 0,
      empty: Boolean(data.empty),
      hints: data.hints ?? [],
      ...(data.submitted ? { submitted: true } : {}),
      ...(Number.isFinite(data.submit_ms) ? { submitMs: data.submit_ms } : {}),
      ...(Number.isFinite(data.session_seq) ? { sessionSeq: data.session_seq } : {}),
      ...(data.baud ? { baud: Number(data.baud) } : {}),
      ...(Array.isArray(data.tried) ? { baudTried: data.tried } : {}),
      ...(data.warning ? { warning: data.warning } : {}),
    };
  }

// ── serial_read ────────────────────────────────────────────────────────────
register({
  name: 'serial_read',
  description: 'Read the most recent TX/RX lines the bridge logged for a scene.\nUse i…',
  parameters: {
    scene: { ...sceneParam, required: true },
    lines: {
      type: 'integer',
      description: 'How many trailing log lines to return (default 20, max 1000)',
    },
  },
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['scene', 'text', 'logPath', 'empty'],
      properties: {
        scene: { type: 'string' },
        text: { type: 'string' },
        logPath: { type: 'string' },
        empty: { type: 'boolean' },
      },
    },
    render: (_args, value) => [{
      type: 'text',
      text: value.empty
        ? `<scene>${value.scene}</scene>\n<log>（还没有日志：这个场景还没发过命令）</log>`
        : `<scene>${value.scene}</scene>\n<log>\n${value.text}\n</log>`,
    }],
    presentationMeta: (_args, value) => ({ path: value.logPath }),
  },
  isConcurrencySafe: () => true,
  async execute(args) {
    const scene = String(args?.scene ?? '').trim();
    if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
    const lines = Number.isFinite(args?.lines)
      ? Math.min(1000, Math.max(1, Math.trunc(args.lines)))
      : 20;
    const data = await runCli(['read', '--scene', scene, '--lines', String(lines)]);
    return {
      scene: data.scene ?? scene,
      text: data.text ?? '',
      logPath: data.log_path ?? '',
      empty: Boolean(data.empty),
    };
  },
});

// ── serial_info ────────────────────────────────────────────────────────────
register({
  name: 'serial_info',
  description: 'Show one scene in detail: port, matching rule, baud, line ending, watc…',
  parameters: {
    scene: { ...sceneParam, required: true },
  },
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['scene', 'baud', 'newline', 'protocol', 'protocolPath', 'com', 'match'],
      properties: {
        scene: { type: 'string' },
        com: { type: 'string' },
        match: { type: 'string' },
        matchVidPid: { type: 'string' },
        baud: { type: 'integer' },
        newline: { type: 'string' },
        protocol: { type: 'string' },
        protocolPath: { type: 'string' },
        resolved: {
          type: 'object',
          additionalProperties: false,
          required: ['device', 'source', 'note'],
          properties: {
            device: { type: 'string' },
            source: { type: 'string' },
            note: { type: 'string' },
          },
        },
        watch: {
          type: 'object',
          additionalProperties: false,
          required: ['sendEnabled', 'checkEnabled', 'checkSource', 'command', 'intervalMs'],
          properties: {
            sendEnabled: { type: 'boolean' },
            checkEnabled: { type: 'boolean' },
            checkSource: { type: 'string' },
            command: { type: 'string' },
            intervalMs: { type: 'integer' },
            rules: { type: 'integer' },
            autoCommands: { type: 'integer' },
          },
        },
        resolveError: { type: 'string' },
      },
    },
    render: (_args, value) => {
      const lines = [
        `<scene>${value.scene}</scene>`,
        `<serial>${value.resolved?.device || value.com || '(未解析)'}  ${value.baud || '?'} 8N1  newline=${JSON.stringify(value.newline)}</serial>`,
        `<matching>com=${value.com || '-'}  match=${value.match || '-'}  vidpid=${value.matchVidPid || '-'}</matching>`,
      ];
      if (value.resolved?.note) lines.push(`<note>${value.resolved.note}</note>`);
      if (value.resolveError) lines.push(`<error>${value.resolveError}</error>`);
      lines.push(
        `<watch>定时发送=${value.watch.sendEnabled ? '开' : '关'}  异常判定=${value.watch.checkEnabled ? '开' : '关'}` +
          `（来源 ${value.watch.checkSource}）  规则 ${value.watch.rules} 条  自动命令白名单 ${value.watch.autoCommands} 条</watch>`,
      );
      lines.push(`<protocol path="${value.protocolPath}">`, value.protocol, '</protocol>');
      return [{ type: 'text', text: lines.join('\n') }];
    },
    presentationMeta: (_args, value) => ({ path: value.protocolPath }),
  },
  isConcurrencySafe: () => true,
  async execute(args) {
    const scene = String(args?.scene ?? '').trim();
    if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
    const data = await runCli(['info', '--scene', scene]);
    const watch = data.watch ?? {};
    return {
      scene: data.scene ?? scene,
      com: data.com ?? '',
      match: data.match ?? '',
      matchVidPid: data.match_vid_pid ?? '',
      baud: Number(data.baud) || 0,
      newline: data.newline ?? '\\r\\n',
      protocol: data.protocol ?? '',
      protocolPath: data.protocol_path ?? '',
      resolved: data.resolved
        ? {
            device: data.resolved.device ?? '',
            source: data.resolved.source ?? '',
            note: data.resolved.note ?? '',
          }
        : { device: '', source: '', note: '' },
      resolveError: data.resolve_error
        ? renderError(data.resolve_error.kind, data.resolve_error)
        : '',
      watch: {
        sendEnabled: Boolean(watch.send_enabled),
        checkEnabled: Boolean(watch.check_enabled),
        checkSource: watch.check_source ?? 'watch_only',
        command: watch.command ?? '',
        intervalMs: Number(watch.interval_ms) || 0,
        rules: (watch.rules ?? []).length,
        autoCommands: (watch.allowed_auto_commands ?? []).length,
      },
    };
  },
});

// ── serial_status ──────────────────────────────────────────────────────────
register({
  name: 'serial_status',
  description:
        "Show who currently controls a scene's port (human / ai / paused) plus recent alerts.\nUse it before autonomous action, and after the user hands the hardware over.",
  parameters: {
    scene: { ...sceneParam, required: true },
    alerts: {
      type: 'integer',
      description: 'How many recent alerts to include (default 10, max 100)',
    },
  },
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['scene', 'state', 'alerts', 'aiMaySend', 'watched'],
      properties: {
        scene: { type: 'string' },
        state: { type: 'string', description: 'human | ai | paused' },
        changedBy: { type: 'string' },
        note: { type: 'string' },
        aiMaySend: {
          type: 'boolean',
        },
        watched: {
          type: 'boolean',
        },
        alerts: {
          type: 'array',
          items: {
            type: 'object',
            additionalProperties: false,
            required: ['time', 'rule', 'reason', 'action', 'source'],
            properties: {
              time: { type: 'string' },
              rule: { type: 'string' },
              reason: { type: 'string' },
              action: { type: 'string' },
              source: { type: 'string' },
            },
          },
        },
        alertsPath: { type: 'string' },
        transport: {
          type: 'object',
          additionalProperties: true,
          description:
            'How bytes physically leave this scene: serial (type/device/baud/frame) or a future ' +
            'tcp/file transport. The field set depends on the transport kind, so it is not enumerated.',
        },
      },
    },
    render: (_args, value) => {
      const lines = [
        `<scene>${value.scene}</scene>`,
        `<control state="${value.state}" by="${value.changedBy}">${value.note || ''}</control>`,
        `<ai_may_send>${value.aiMaySend ? 'yes' : 'no'}</ai_may_send>`,
        `<web_watching>${value.watched ? 'yes' : 'no'}</web_watching>`,
      ];
      if (!value.aiMaySend && value.watched) {
        lines.push('<hint>网页正在监视本场景，AI 发送需要人类点[交给AI]或[继续AI]。</hint>');
      }
      if (value.alerts.length === 0) {
        lines.push('<alerts>（没有异常记录）</alerts>');
      } else {
        lines.push('<alerts>');
        for (const alert of value.alerts) {
          lines.push(`  [${alert.time}] 规则「${alert.rule}」${alert.reason} → ${alert.action}（${alert.source}）`);
        }
        lines.push('</alerts>');
      }
      return [{ type: 'text', text: lines.join('\n') }];
    },
    presentationMeta: (_args, value) => ({ path: value.alertsPath }),
  },
  isConcurrencySafe: () => true,
  async execute(args) {
    const scene = String(args?.scene ?? '').trim();
    if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
    const limit = Number.isFinite(args?.alerts)
      ? Math.min(100, Math.max(1, Math.trunc(args.alerts)))
      : 10;
    const data = await runCli(['status', '--scene', scene, '--alerts', String(limit)]);
    const current = data.state ?? {};
    return {
      scene: data.scene ?? scene,
      state: current.state ?? 'human',
      changedBy: current.changed_by ?? '',
      note: current.note ?? '',
      aiMaySend: Boolean(data.ai_may_send),
      watched: Boolean(data.watched),
      // 只有拿到描述时才带上：schema 里它是 object，塞 null 会被校验拒掉
      ...(data.transport ? { transport: data.transport } : {}),
      alerts: (data.alerts ?? []).map((alert) => ({
        time: alert.time ?? '',
        rule: alert.rule ?? '',
        reason: alert.reason ?? '',
        action: alert.action ?? '',
        source: alert.source ?? '',
      })),
      alertsPath: data.alerts_path ?? '',
    };
  },
});


// ── serial_close ───────────────────────────────────────────────────────────
register({
  name: 'serial_close',
  description: 'Release a held serial session created with `hold: true`.\nUse it when…',
  parameters: {
    com: { type: 'string', required: false, description: 'Port whose session to release; omit to release all.' },
  },
  output: {
    schema: {
      type: 'object',
      additionalProperties: false,
      required: ['closed', 'note'],
      properties: {
        com: { type: 'string' },
        closed: { type: 'boolean' },
        note: { type: 'string' },
      },
    },
    render: (_args, value) => [{
      type: 'text',
      text: `<closed>${value.closed}</closed>\n${value.note}`,
    }],
  },
  isConcurrencySafe: () => true,
  async execute(args) {
    const com = String(args?.com ?? '').trim();
    const argv = ['close'];
    if (com) argv.push('--com', com);
    const data = await runCli(argv);
    return {
      com: data.com ?? com,
      closed: Boolean(data.closed),
      note: data.note ?? '',
    };
  },
});
}
