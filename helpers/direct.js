/* 直连（方案 A，对面 11:05 定稿）：daemon → 页面实例 → spawn 兜底。
 *
 * 为什么：每条命令 900~950ms 里 ~0.9 秒是"起一个 python 进程"，跟串口本身无关。
 * 页面/管家本来就是常驻的 HTTP 服务，工具直接 POST 它们就不用起进程了。
 *
 * 三条规矩（照对面要求）：
 *   1. 顺序 daemon -> 页面 -> null（null = 调用方退回去 spawn）
 *   2. 任何失败（文件没有 / 连不上 / 超时 / 返回体不认识）都**立刻**返回 null，不重试
 *   3. 按场景挑实例，绝不串场景（只读 <scene>.daemon.json / <scene>.web.json）
 */

import fs from 'node:fs';
import path from 'node:path';

const SAFE = (name) => String(name || '').replace(/[^\p{L}\p{N}._-]/gu, '_') || 'unknown';

function runtimeRoot(pluginRoot) {
  if (process.env.SERIAL_BRIDGE_RUNTIME_DIR) return process.env.SERIAL_BRIDGE_RUNTIME_DIR;
  const logRoot = process.env.SERIAL_BRIDGE_LOG_DIR || path.join(pluginRoot, 'logs');
  return path.join(logRoot, '.runtime');
}

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (_) {
    return null;
  }
}

function candidates(scene, pluginRoot) {
  const out = [];
  if (!scene) return out;                    // 只给 com 时不直连（没有场景就没有实例文件）
  const state = path.join(runtimeRoot(pluginRoot), 'state');
  const name = SAFE(scene);
  for (const suffix of ['.daemon.json', '.web.json']) {
    const info = readJson(path.join(state, name + suffix));
    const url = String((info && info.url) || '').replace(/\/+$/, '');
    if (url) out.push({ url, kind: suffix.includes('daemon') ? 'daemon' : 'web' });
  }
  return out;
}

async function post(url, payload, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url + '/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const body = await resp.json();
    return body && typeof body === 'object' ? body : null;
  } catch (_) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * 直连发一条。成功返回可映射的 data 对象；任何异常/降级情况返回 null。
 * data 形状统一成 CLI 的字段名（response/response_hex/bytes/empty/...）。
 */
export async function sendDirect({ scene, com = '', baud = 0, command, wait = true, pluginRoot }) {
  if (!scene || !command) return null;
  const payload = {
    text: command, mode: 'text', actor: 'ai',
    source: 'ai', com: String(com || ''), baud: Number(baud) || 0,
    wait: wait !== false,
  };
  for (const item of candidates(scene, pluginRoot)) {
    const body = await post(item.url, payload, 8000);
    if (!body || body.ok !== true) continue;         // 失败就换下一个来源
    const data = body.data && typeof body.data === 'object' ? body.data : body;
    const hasShape = ('response' in data) || ('rx_text' in data) || ('bytes' in data);
    if (!hasShape) continue;
    const text = String(data.response ?? data.rx_text ?? '');
    return {
      scene: data.scene ?? scene,
      command: data.command ?? command,
      port: data.port ?? '',
      port_source: data.port_source ?? (item.kind === 'daemon' ? 'daemon' : 'web'),
      note: data.note ?? '',
      response: text,
      response_hex: data.response_hex ?? data.rx_hex ?? '',
      bytes: Number(data.bytes) || 0,
      empty: data.empty !== undefined ? Boolean(data.empty) : text.trim() === '',
      hints: data.hints ?? [],
      via: item.kind,
      direct_ms: 0,
      ...(data.baud ? { baud: Number(data.baud) } : {}),
      ...(data.submitted ? { submitted: true } : {}),
      ...(Number.isFinite(data.session_seq) ? { session_seq: data.session_seq } : {}),
      ...(data.warning ? { warning: data.warning } : {}),
    };
  }
  return null;
}
