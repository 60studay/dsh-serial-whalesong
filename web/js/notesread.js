import { tr } from './i18n.js';
/* 11:50 第 8 件：让用户知道 AI 到底读没读他的留言（从 app.js 拆出，给主文件腾行数）。
 *
 * <1 分钟 → 刚刚；>10 分钟 → 变灰并提示"它现在没在看串口"；从没读过 → 还没读过。
 */

/* B5：分钟数换成"人话"（>=60 分钟转小时，>=48 小时转天） */
function humanAge(minutes) {
  const m = Number(minutes) || 0;
  if (m < 1) return '刚刚';
  if (m < 60) return m + ' 分钟前';
  const hours = Math.floor(m / 60);
  if (hours < 48) return hours + ' 小时前';
  return Math.floor(hours / 24) + ' 天前';
}

export function initNotesRead(deps) {
  const { $, post, pushEvent, errLine } = deps;


  /** 18:30：页面把一句话发给 AI / 记成注释 —— app.js 调的就是这个函数。
   *  以前 app.js 调 `notesRead.sendTo`，而这里只导出 `paint`，于是必 TypeError。 */
  function sendTo(target, text) {
    const body = String(text || '').trim();
    if (!body) return;
    post('/notes', { text: body, target: target, actor: 'human' })
      .then(function (data) {
        if (!data.ok) {
          if (pushEvent) pushEvent('bad', '没发出去：' + (errLine ? errLine(data.error) : ''));
          return;
        }
        if (pushEvent) {
          pushEvent('', (target === 'ai' ? '💬→AI ' : '💬注释 ') + body);
        }
      })
      .catch(function (exc) {
        if (pushEvent) pushEvent('bad', '没发出去：' + ((exc && exc.message) || exc));
      });
  }

  function paint(data) {
    const box = $('notesReadHint');
    if (!box) return;
    const stamp = Number(data && data.notes_last_read_at) || 0;
    const now = Date.now() / 1000;
    const minutes = stamp ? Math.floor((now - stamp) / 60) : -1;

    // 16:4x（用户）：这一行改成**"我能不能看见你的话"的小状态灯**，字越短越好
    let mark = '○';
    let text = 'AI 没在看窗口';
    let cls = 'stale';
    if (minutes >= 0 && minutes < 2) {
      mark = '●'; text = 'AI 在看'; cls = 'live';
    } else if (minutes >= 0 && minutes < 10) {
      mark = '◐'; text = 'AI ' + humanAge(minutes) + '看过'; cls = 'warm';
    } else if (minutes >= 10) {
      mark = '○'; text = 'AI ' + humanAge(minutes) + '看过'; cls = 'stale';
    }
    // B64：AI 最近 30 秒内有动作 -> "正在做：<工具>（开始于 HH:MM:SS）"
    const act = data && data.ai_activity;
    if (act && !act.done && Number(act.age_ms) <= 30000) {
      const when = new Date(Number(act.at) * 1000);
      const hh = String(when.getHours()).padStart(2, '0');
      const mm = String(when.getMinutes()).padStart(2, '0');
      const ss = String(when.getSeconds()).padStart(2, '0');
      const tool = String(act.tool || '工作');
      mark = '◌';
      text = 'AI 正在做：' + tool + '（开始于 ' + hh + ':' + mm + ':' + ss + '）';
      cls = 'live';
      box.title = act.detail ? '这步的参数：' + act.detail : 'AI 正在执行工具';
    }
    box.textContent = mark + ' ' + text;
    box.className = 'notes-read-hint ' + cls;
    box.title = stamp
      ? '我上次读你的留言：' + humanAge(minutes)
      : '我还没读过你的留言';
    box.hidden = false;
  }

  return { paint, sendTo };
}
