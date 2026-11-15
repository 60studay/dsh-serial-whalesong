/* 叫醒 DSH 会话（照搬 qq-bridge 的 dsh-client.js 做法，只取最小可用的一段）。
 *
 * 机制（2026-11-15 从对面 QQ 插件的源码里确认）：
 *   ① 鉴权不靠 launch token：~/.dsh/.credentials.yaml 里有一条常驻签名密钥，
 *      本机同用户进程可以直接用它签出一个合法 Cookie
 *        cookie 名 = 'dsh-auth-' + base64url(sha256(authority))
 *        cookie 值 = base64url(json{version,authority,issuedAt,expiresAt}) + '.' + base64url(hmac)
 *   ② RPC 走**普通 HTTP**：POST /api/<method>，body 是
 *        {type:'client-request', rpcId, method, payload:{args}}
 *      WebSocket 只负责事件流，这里不需要
 *   ③ session/prompt 的 args 必须带 requestId（新版 DSH 强制）
 *
 * 失败一律返回 {ok:false, reason}，绝不抛：叫醒是锦上添花，不能连累页面。
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const RECORD_KEY = 'client-connection/browser-session';
const COOKIE_PREFIX = 'dsh-auth-';
const MINT_LIFETIME_MS = 60 * 60 * 1000;

const b64url = (buf) => Buffer.from(buf).toString('base64')
  .replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');

function dshHome() {
  return process.env.DSH_HOME || path.join(os.homedir(), '.dsh');
}

/** 读 .credentials.yaml 里那条常驻密钥（32 字节）。读不到返回 null。 */
export function readSessionSecret() {
  try {
    const text = fs.readFileSync(path.join(dshHome(), '.credentials.yaml'), 'utf8');
    const lines = text.split(/\r?\n/);
    const at = lines.findIndex((line) => line.trim().startsWith(RECORD_KEY + ':'));
    if (at < 0) return null;
    // 只扫这一条记录：缩进比它深的行都属于它（文件里有 3 条 grant，串了就 401）
    const baseIndent = lines[at].match(/^\s*/)[0].length;
    const block = [];
    for (let i = at + 1; i < lines.length; i += 1) {
      const line = lines[i];
      if (line.trim() === '') continue;
      const indent = line.match(/^\s*/)[0].length;
      if (indent <= baseIndent) break;
      block.push(line);
    }
    const slice = block.join('\n');
    const match = slice.match(/secret:\s*["']?([A-Za-z0-9_-]{20,})["']?/);
    if (!match) return null;
    const decoded = Buffer.from(match[1].replaceAll('-', '+').replaceAll('_', '/'), 'base64');
    return decoded.byteLength === 32 ? decoded : null;
  } catch {
    return null;
  }
}

/** 给某个 DSH 地址签一个浏览器会话 Cookie。 */
export function mintCookie(baseUrl, secret, lifetimeMs = MINT_LIFETIME_MS) {
  const authority = new URL(baseUrl).host;
  const now = Date.now();
  const payload = {
    version: 1, authority, issuedAt: now, expiresAt: now + lifetimeMs,
  };
  const body = b64url(JSON.stringify(payload));
  const signature = b64url(crypto.createHmac('sha256', secret).update(body).digest());
  const name = COOKIE_PREFIX + b64url(crypto.createHash('sha256').update(authority).digest());
  return `${name}=v1.${body}.${signature}`;
}

/** 一次 RPC（HTTP 版）。返回 result 或抛错。 */
export async function callRpc(baseUrl, cookie, method, args, timeoutMs = 15000) {
  const rpcId = crypto.randomUUID();
  const res = await fetch(`${String(baseUrl).replace(/\/+$/, '')}/api/${method}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', cookie },
    body: JSON.stringify({
      type: 'client-request', rpcId, method, payload: { args },
    }),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${text.slice(0, 200)}`);
  let full;
  try {
    full = JSON.parse(text);
  } catch {
    throw new Error(`非 JSON 响应：${text.slice(0, 200)}`);
  }
  if (full?.type === 'server-response' && full.error) {
    throw new Error(`RPC 错误：${JSON.stringify(full.error).slice(0, 200)}`);
  }
  return full?.result ?? full;
}

/** 往某个会话投一条消息（等价于"用户又说了一句"）。 */
export async function promptSession({ baseUrl, sessionId, text, timeoutMs = 15000 } = {}) {
  const secret = readSessionSecret();
  if (!secret) return { ok: false, reason: 'no-secret' };
  if (!baseUrl) return { ok: false, reason: 'no-base-url' };
  if (!sessionId) return { ok: false, reason: 'no-session' };
  try {
    const cookie = mintCookie(baseUrl, secret);
    // typert 网关要按描述符包一层：session/prompt 的 args 是 { request: {...} }
    const result = await callRpc(baseUrl, cookie, 'session/prompt', {
      request: {
        sessionId,
        mode: 'queue',
        content: [{ type: 'text', text: String(text || '') }],
        requestId: crypto.randomUUID(),
      },
    }, timeoutMs);
    return { ok: true, result };
  } catch (exc) {
    return { ok: false, reason: String(exc?.message || exc).slice(0, 200) };
  }
}
