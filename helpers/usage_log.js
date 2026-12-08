/* H29-a：工具使用记录（从 index.js 抽出来，主入口别再涨）。
 *
 * 每月一个文件 tool-usage-YYYYMM.jsonl，保留 6 个月；
 * 字段：ts / tool / scene / ok / ms / session_id / call_seq /
 *       args_bytes / result_bytes / fail_kind / source
 * 打点失败绝不能影响工具（所有 fs 操作都在 try 里）。
 */
import { appendFileSync, mkdirSync, readdirSync, statSync, unlinkSync } from 'node:fs';
import path from 'node:path';

const KEEP_MONTHS = 6;
const MONTH_FILE = /^tool-usage-(\d{6})\.jsonl$/;

function failKind(error) {
  const raw = String((error && (error.kind || error.code)) || (error && error.message) || '');
  if (/no_device|不存在|没找到|not found|cannot open/i.test(raw)) return 'no_device';
  if (/timeout|超时|timed out/i.test(raw)) return 'timeout';
  if (/busy|占用|被占|locked/i.test(raw)) return 'busy';
  if (/config|参数不|invalid|illegal/i.test(raw)) return 'config';
  return raw ? 'error' : '';
}

export function createUsageLog({ stateDir, sessionId }) {
  const seq = new Map();
  const monthStamp = (date = new Date()) =>
    String(date.getFullYear()) + String(date.getMonth() + 1).padStart(2, '0');
  const fileFor = (stamp) => path.join(stateDir, 'tool-usage-' + stamp + '.jsonl');

  const prune = () => {
    try {
      const keep = new Set();
      const now = new Date();
      for (let i = 0; i < KEEP_MONTHS; i += 1) {
        keep.add(monthStamp(new Date(now.getFullYear(), now.getMonth() - i, 1)));
      }
      for (const name of readdirSync(stateDir)) {
        const match = MONTH_FILE.exec(name);
        if (match && !keep.has(match[1])) {
          try { unlinkSync(path.join(stateDir, name)); } catch (_) { /* 单个失败不影响 */ }
        }
      }
    } catch (_) { /* 清理失败不影响打点 */ }
  };

  const append = (tool, scene, ok, ms, extra = {}) => {
    try {
      mkdirSync(stateDir, { recursive: true });
      const id = String(sessionId() || '');
      const callSeq = (seq.get(id) || 0) + 1;
      seq.set(id, callSeq);
      const file = fileFor(monthStamp());
      appendFileSync(file, JSON.stringify({
        ts: Date.now(), tool, scene: String(scene || ''), ok: !!ok,
        ms: Math.round(Number(ms) || 0),
        session_id: id, call_seq: callSeq,
        args_bytes: Math.round(Number(extra.argsBytes) || 0),
        result_bytes: Math.round(Number(extra.resultBytes) || 0),
        fail_kind: ok ? '' : (extra.failKind || ''),
        source: 'ai',
      }) + '\n', 'utf8');
      if (statSync(file).size > 1024 * 1024) prune();
    } catch (_) { /* 打点不能影响工具 */ }
  };

  return { append, prune, failKind };
}
