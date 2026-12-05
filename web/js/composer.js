import { tr } from './i18n.js';
/* 1.109/1.112：输入行的「接收方」行为（从 app.js 拆出）。
 *
 * 2026-11-14 用户拍板：**这个下拉就是模式切换，不许锁死**。
 * 以前每次加载都强制 `picker.value = 'device'`（理由是"浏览器会恢复上次选择，
 * 上次停在「发给 AI」，用户再打字就进了状态轨道，实测报过"）——
 * 但那等于把用户自己选好的模式掰回去，用户的原话是"这功能不就是切换模式吗怎么要锁死"。
 *
 * 现在的做法：
 *   · 记住用户上次选的（localStorage: sb.sendTo），刷新后恢复；
 *   · 没记过才默认「设备」；
 *   · 占位文案跟着接收方变化，避免"以为在发串口"。
 */

const KEY = 'sb.sendTo';
const VALID = ['device', 'ai', 'human'];

export function initComposer(deps) {
  const { $, post, pushEvent, errLine } = deps;
  const picker = $('sendTo');
  const box = $('cmd');
  if (!picker) return null;

  const hints = {
    device: tr('输入指令，回车发送（Shift+回车换行）'),
    ai: tr('给 AI 说一句，回车发送（不会走串口）'),
    human: tr('记一笔（只有人看得到，不走串口）'),
  };

  function stored() {
    try {
      const value = window.localStorage.getItem(KEY);
      return VALID.indexOf(value) >= 0 ? value : '';
    } catch (_) {
      return '';
    }
  }

  const remembered = stored();
  if (remembered) picker.value = remembered;      // 恢复用户上次的选择

  function refresh() {
    if (box) box.placeholder = hints[picker.value] || hints.device;
  }

  picker.addEventListener('change', function () {
    try {
      window.localStorage.setItem(KEY, picker.value);
    } catch (_) { /* 隐私模式写不了就算了 */ }
    refresh();
  });

  refresh();
  return { refresh };
}
