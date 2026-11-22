/* 回显区显示口径（2026-11-24 00:00 用户：默认要看**原始**）。
 *
 * 「看原始 / 看处理」开关已下线（2026-11-23 22:05 决定）。
 * 现在的规则：有原文就显示原文；没有原文才显示处理后文本并标 "(无原文)"。
 * 保留 showRawEcho()/setShowRawEcho() 是为了老调用点不报错（永远 true）。
 */

export function showRawEcho() {
  return true;
}

export function setShowRawEcho() {
  /* 开关已下线：不做任何事 */
}

/** 一帧该显示哪份文本：原文优先，没有原文才用 view，并标明。 */
export function echoTextOf(frame) {
  const f = frame || {};
  const raw = f.rx || f.rx_text_raw || f.rx_text || '';
  if (raw) return raw;
  const view = (f.view && (f.view.text || f.view.sticky)) || '';
  return view ? view + '\n(无原文)' : '（无数据）';
}

/** 兼容旧调用（按钮已删，文案不再使用）。 */
export function toggleLabel() {
  return '';
}
