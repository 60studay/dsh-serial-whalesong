/* 背景图裁剪（用户 15:1x / 15:2x）：**固定比例**的框，可以整体拖动、可以缩放。
 *
 * 用户的纠正（15:2x）：
 *   "网页长宽比例不是固定的吗？我想拖一个固定比例的框去放大缩小、左右横移。
 *    鼠标随便选一个矩形不太对。"
 *
 * 所以这里：
 *   · 框的宽高比 = 视口宽高比（永远和网页一致，裁出来不会变形）
 *   · 在框内拖动 = 平移（pan）
 *   · 拖四个角 = 等比缩放（zoom）
 *   · 滚轮 = 以鼠标位置为中心缩放
 *
 * 存的是**归一化比例**（x/y/w/h 相对图片），换窗口大小、换分辨率都能还原。
 */

export function layoutBackground(imgEl, layerEl, crop) {
  if (!imgEl || !layerEl) return;
  const c = crop || { x: 0, y: 0, w: 1, h: 1 };
  const boxW = layerEl.clientWidth || window.innerWidth;
  const boxH = layerEl.clientHeight || window.innerHeight;
  const nw = imgEl.naturalWidth || 0;
  const nh = imgEl.naturalHeight || 0;
  if (!nw || !nh) return;

  const cw = Math.max(0.01, c.w) * nw;
  const ch = Math.max(0.01, c.h) * nh;
  // 让"裁出来的那块"刚好盖满容器（cover，不拉变形）
  const scale = Math.max(boxW / cw, boxH / ch);
  imgEl.style.width = Math.round(nw * scale) + 'px';
  imgEl.style.height = Math.round(nh * scale) + 'px';
  imgEl.style.left = Math.round(-c.x * nw * scale + (boxW - cw * scale) / 2) + 'px';
  imgEl.style.top = Math.round(-c.y * nh * scale + (boxH - ch * scale) / 2) + 'px';
}

export function initBgCrop(deps) {
  const { $, post, errLine, onSaved, notify } = deps;
  const wrap = $('cropWrap');
  const box = $('cropBox');
  if (!wrap || !box) return null;

  const img = $('cropImg');
  let rect = { x: 0, y: 0, w: 1, h: 1 };
  let drag = null;
  let imgAspect = 16 / 9;

  function viewAspect() {
    return (window.innerWidth || 1600) / (window.innerHeight || 900);
  }

  /** 让 h 跟着 w 走，保持"框的像素比例 = 视口比例"。 */
  function fitAspect() {
    const ratio = imgAspect / viewAspect();      // h(归一化) = w * ratio
    if (rect.h > 0 && Math.abs(rect.h - rect.w * ratio) > 1e-4) {
      rect.h = rect.w * ratio;
    }
    const next = { ...rect };
    if (next.h > 1) { const k = 1 / next.h; next.h = 1; next.w *= k; }
    if (next.w > 1) { const k = 1 / next.w; next.w = 1; next.h *= k; }
    next.x = Math.min(Math.max(0, next.x), 1 - next.w);
    next.y = Math.min(Math.max(0, next.y), 1 - next.h);
    rect = next;
  }

  /** 图片在裁剪框里实际显示的那块（object-fit: contain 会留黑边）。 */
  function imageRect() {
    const bw = wrap.clientWidth || 1;
    const bh = wrap.clientHeight || 1;
    const ia = imgAspect || (bw / bh);
    const wa = bw / bh;
    let w = bw, h = bh, left = 0, top = 0;
    if (ia > wa) {                 // 图更宽：上下留边
      h = bw / ia; top = (bh - h) / 2;
    } else {                       // 图更高：左右留边
      w = bh * ia; left = (bw - w) / 2;
    }
    return { left: left, top: top, w: w, h: h };
  }

  function paint() {
    fitAspect();
    const area = imageRect();
    box.style.left = (area.left + rect.x * area.w) + 'px';
    box.style.top = (area.top + rect.y * area.h) + 'px';
    box.style.width = (rect.w * area.w) + 'px';
    box.style.height = (rect.h * area.h) + 'px';
    const zoomHint = $('cropZoom');
    if (zoomHint) zoomHint.textContent = '缩放 ' + Math.round(100 / Math.max(0.01, rect.w)) + '%';
  }

  function point(ev) {
    // 归一化目标：**图片本身**（不是包裹层，否则 contain 的黑边会让比例算错）
    const outer = wrap.getBoundingClientRect();
    const area = imageRect();
    return {
      x: Math.min(1, Math.max(0, (ev.clientX - outer.left - area.left) / area.w)),
      y: Math.min(1, Math.max(0, (ev.clientY - outer.top - area.top) / area.h)),
    };
  }

  function open(currentCrop) {
    rect = Object.assign({ x: 0, y: 0, w: 1, h: 1 }, currentCrop || {});
    const src = ($('themeBg').value || '').trim();
    if (img && src) {
      // **每次打开都重新量真实尺寸**：图已经在页面上加载过时 onload 不会再触发，
      // 之前就因此用着默认 16/9，导致"左右对、上下不对"（用户 15:2x 抓到的）。
      img.onload = function () {
        if (img.naturalWidth && img.naturalHeight) {
          imgAspect = img.naturalWidth / img.naturalHeight;
        }
        paint();
      };
      if (img.getAttribute('src') !== src) img.setAttribute('src', src);
      if (img.complete && img.naturalWidth && img.naturalHeight) {
        imgAspect = img.naturalWidth / img.naturalHeight;
      }
    }
    // 用户 15:2x：裁剪别"叠在"外观上看着像在下面 -> 先把外观收起来，裁剪独占前台
    if ($('themeModal')) $('themeModal').classList.remove('show');
    $('cropModal').classList.add('show');
    setTimeout(paint, 40);
  }

  function close() {
    $('cropModal').classList.remove('show');
    if ($('themeModal')) $('themeModal').classList.add('show');   // 关掉裁剪回到外观
  }

  wrap.addEventListener('mousedown', function (ev) {
    const handle = ev.target && ev.target.dataset ? ev.target.dataset.handle : '';
    const start = point(ev);
    if (handle) {
      drag = { mode: 'resize', start: start, rect: { ...rect } };
    } else {
      // 框内 = 平移；框外 = 把框挪过来（以点击点为中心）
      const inside = start.x >= rect.x && start.x <= rect.x + rect.w &&
                     start.y >= rect.y && start.y <= rect.y + rect.h;
      if (inside) {
        drag = { mode: 'move', start: start, rect: { ...rect } };
      } else {
        rect.x = start.x - rect.w / 2;
        rect.y = start.y - rect.h / 2;
        paint();
        drag = { mode: 'move', start: start, rect: { ...rect } };
      }
    }
    ev.preventDefault();
  });

  window.addEventListener('mousemove', function (ev) {
    if (!drag) return;
    const now = point(ev);
    if (drag.mode === 'move') {
      rect.x = drag.rect.x + (now.x - drag.start.x);
      rect.y = drag.rect.y + (now.y - drag.start.y);
    } else {
      // 等比：宽度跟鼠标走，高度按比例算；方向由拖的是哪个角决定
      const dx = now.x - drag.start.x;
      const sign = ev.target && ev.target.dataset && ev.target.dataset.handle || '';
      let w = drag.rect.w;
      if (sign.indexOf('w') >= 0) w = drag.rect.w - dx;
      else if (sign.indexOf('e') >= 0) w = drag.rect.w + dx;
      else w = drag.rect.w + dx;
      w = Math.max(0.05, Math.min(1, w));
      const ratio = imgAspect / viewAspect();
      rect = { x: drag.rect.x, y: drag.rect.y, w: w, h: w * ratio };
      if (sign.indexOf('w') >= 0) rect.x = drag.rect.x + drag.rect.w - w;
      if (sign.indexOf('n') >= 0) rect.y = drag.rect.y + drag.rect.h - w * ratio;
    }
    paint();
  });
  window.addEventListener('mouseup', function () { drag = null; });
  window.addEventListener('resize', function () { if ($('cropModal').classList.contains('show')) paint(); });

  wrap.addEventListener('wheel', function (ev) {
    ev.preventDefault();
    const at = point(ev);
    const k = ev.deltaY > 0 ? 1.08 : 1 / 1.08;      // 往下滚 = 缩小显示区域
    const w = Math.max(0.05, Math.min(1, rect.w * k));
    const ratio = imgAspect / viewAspect();
    rect.x = at.x - (at.x - rect.x) * (w / rect.w);
    rect.y = at.y - (at.y - rect.y) * (w / rect.w);
    rect.w = w;
    rect.h = w * ratio;
    paint();
  }, { passive: false });

  if ($('btnCropReset')) {
    $('btnCropReset').addEventListener('click', function () {
      rect = { x: 0, y: 0, w: 1, h: 1 };
      paint();
    });
  }
  if ($('btnCropCancel')) $('btnCropCancel').addEventListener('click', close);
  if ($('btnCropSave')) {
    $('btnCropSave').addEventListener('click', function () {
      const crop = {
        x: Math.round(rect.x * 1000) / 1000,
        y: Math.round(rect.y * 1000) / 1000,
        w: Math.round(rect.w * 1000) / 1000,
        h: Math.round(rect.h * 1000) / 1000,
      };
      post('/theme', { bg_crop: crop }).then(function (data) {
        if (!data.ok) { if (notify) notify('bad', '裁剪没存上：' + errLine(data.error)); return; }
        close();
        if (onSaved) onSaved(crop);
        if (notify) notify('ok', '背景裁剪已保存');
      });
    });
  }

  return { open, paint };
}
