/* 命令面板的纯逻辑（B2）：过滤/排序/危险判定。抽出来是为了能单测。

规则（对面 2026-11-18 06:20 写死的那五条）
1. 每次从**全量**重新过滤（不是在上次结果里减，避免漏）
2. 排序：前缀命中 > 命令包含 > 说明包含；同分按协议表顺序
3. 只剩 1 条就只渲染 1 行（渲染层照结果长度来，这里不用特判）
4. 0 条 -> 渲染层给"没有匹配的命令"
5. 大小写不敏感
*/

export const DANGER_PATTERN = /^(A|X|W|BURN|FLASH|ERASE)\b/i;

export function isDangerous(cmd) {
  return DANGER_PATTERN.test(String(cmd || '').trim());
}

export function filterCommands(rows, text) {
  const raw = String(text == null ? '' : text).trim().toLowerCase();
  const words = raw.split(/\s+/).filter(Boolean);   // B6：多词 = 逐个都要命中
  const all = Array.isArray(rows) ? rows : [];
  if (!words.length) return all.slice();
  const scored = [];
  all.forEach(function (row, index) {
    const cmd = String(row && row.cmd != null ? row.cmd : '').toLowerCase();
    const desc = String(row && row.desc != null ? row.desc : '').toLowerCase();
    let score = 0;
    for (const word of words) {
      const wordScore = cmd.startsWith(word) ? 3
        : (cmd.indexOf(word) >= 0 ? 2 : (desc.indexOf(word) >= 0 ? 1 : 0));
      if (!wordScore) { score = 0; break; }        // 有一个词没命中就整体不命中
      score += wordScore;
    }
    if (score > 0) scored.push({ row, score, index });
  });
  scored.sort(function (a, b) {
    if (b.score !== a.score) return b.score - a.score;
    // 同分按协议表顺序（rows 的原始顺序），不是字母序
    const ao = a.row && Number.isFinite(a.row.order) ? a.row.order : a.index;
    const bo = b.row && Number.isFinite(b.row.order) ? b.row.order : b.index;
    return ao - bo;
  });
  return scored.map(function (item) { return item.row; });
}
