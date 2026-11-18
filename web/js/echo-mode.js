/* 回显区内容切换（用户 2026-11-18 21:50）：
 * 「载入历史」旁的一个按钮，来回切两种看法：
 *   看原始   = 设备回包的原文（rx）
 *   看处理   = 处理后（字段摘要，processed 模式下服务端给的 frame.view）
 * 选择记在 localStorage，刷新后仍然生效。
 */
const KEY = 'sb.showRawEcho';

export function showRawEcho() {
  try { return localStorage.getItem(KEY) === '1'; } catch (e) { return false; }
}

export function setShowRawEcho(value) {
  try { localStorage.setItem(KEY, value ? '1' : '0'); } catch (e) { /* 隐私模式 */ }
}

/** 一帧该显示哪份文本。raw=true 取原文，否则优先服务端给的处理后文本。 */
export function echoTextOf(frame, raw) {
  const f = frame || {};
  if (raw) return f.rx || '';
  return f.view || f.rx || '';
}

/** 按钮文案：显示"点下去会变成什么"。 */
export function toggleLabel(raw) {
  return raw ? '看处理' : '看原始';
}
