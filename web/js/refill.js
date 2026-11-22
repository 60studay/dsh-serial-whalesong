/* N9：侧栏控件按 /status 回填（串口下拉 / 波特率）。
 * 为什么单独一个文件：app.js 贴着 700 行守卫，这段纯 DOM 回填没必要占它的行数。
 */
export function refillPortControls($, data) {
  try {
    var sel = $('portSelect');
    if (sel && data && data.port) {
      var found = false;
      for (var i = 0; i < sel.options.length; i += 1) {
        if (sel.options[i].value === data.port) { sel.selectedIndex = i; found = true; break; }
      }
      if (!found) {
        var opt = document.createElement('option');
        opt.value = data.port;
        opt.textContent = data.port;
        sel.appendChild(opt);
        sel.value = data.port;
      }
    }
    var bsel = $('baudSelect');
    if (bsel && data && data.baud) {
      var b = String(data.baud);
      var has = false;
      for (var j = 0; j < bsel.options.length; j += 1) {
        if (bsel.options[j].value === b) { has = true; break; }
      }
      if (!has) {
        var bo = document.createElement('option');
        bo.value = b;
        bo.textContent = b;
        bsel.appendChild(bo);
      }
      bsel.value = b;
    }
  } catch (exc) {
    if (window.__sbShowError) {
      window.__sbShowError('n9 控件回填: ' + ((exc && exc.message) || exc));
    }
  }
}
