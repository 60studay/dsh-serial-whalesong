/* 背景图裁剪（用户 15:1x）：选图时**拖动裁剪框**挑出要显示的那一块。
 *
 * 为什么用"存比例 + JS 定位"而不是后端裁图：
 *   · 不装图像库也能做（PIL 不是我们的依赖）
 *   · 换个窗口大小、换台显示器都还原得回来（像素裁了就改不回去了）
 *   · 用户后悔时把裁剪框拖回整张即可
 *
 * 归一化坐标：x/y/w/h 都是 0~1，相对图片本身。
 */

export function layoutBackground(imgEl, layerEl, crop) {
  if (!imgEl || !layerEl) return;
  const c = crop || { x: 0, y: 0, w: 1, h: 1 };
  const boxW = layerEl.clientWidth || window.innerWidth;
  const boxH = layerEl.clientHeight || window.innerHeight;
  if (!imgEl.naturalWidth) return;

  const cw = Math.max(0.02, c.w) * imgEl.naturalWidth;
  const ch = Math.max(0.02, c.h) * imgEl.naturalHeight;
  // 让"裁剪出来的那块"刚好盖满容器（cover，不拉变形）
  const scale = Math.max(boxW / cw, boxH / ch);
  const w = imgEl.naturalWidth * scale;
  const h = imgEl.naturalHeight * scale;
  imgEl.style.width = w + 'px';
  imgEl.style.height = h + 'px';
  imgEl.style.left = Math.round(-c.x * imgEl.naturalWidth * scale + (boxW - cw * scale) / 2) + 'px';
  imgEl.style.top = Math.round(-c.y * imgEl.naturalHeight * scale + (boxH - ch * scale) / 2) + 'px';
}

export function initBgCrop(deps) {
  const { $, post, pushEvent, errLine, onSaved } = deps;
  const box = $('cropBox');
  const wrap = $('cropWrap');
  if (!box || !wrap) return null;

  let rect = { x: 0, y: 0, w: 1, h: 1 };
  let dragging = null;

  function paintRect() {
    const bw = wrap.clientWidth || 1;
    const bh = wrap.clientHeight || 1;
    box.style.left = (rect.x * bw) + 'px';
    box.style.top = (rect.y * bh) + 'px';
    box.style.width = (rect.w * bw) + 'px';
    box.style.height = (rect.h * bh) + 'px';
  }

  function open(currentCrop) {
    rect = Object.assign({ x: 0, y: 0, w: 1, h: 1 }, currentCrop || {});
    const img = $('cropImg');
    const src = $('themeBg').value.trim();
    if (img && src) img.src = src;
    $('cropModal').classList.add('show');
    setTimeout(paintRect, 30);
  }

  function close() { $('cropModal').classList.remove('show'); }

  function point(ev) {
    const bounds = wrap.getBoundingClientRect();
    return {
      x: Math.min(1, Math.max(0, (ev.clientX - bounds.left) / bounds.width)),
      y: Math.min(1, Math.max(0, (ev.clientY - bounds.top) / bounds.height)),
    };
  }

  wrap.addEventListener('mousedown', function (ev) {
    dragging = { start: point(ev) };
    ev.preventDefault();
  });
  window.addEventListener('mousemove', function (ev) {
    if (!dragging) return;
    const now = point(ev);
    const sx = dragging.start.x;
    const sy = dragging.start.y;
    rect = {
      x: Math.min(sx, now.x), y: Math.min(sy, now.y),
      w: Math.max(0.02, Math.abs(now.x - sx)),
      h: Math.max(0.02, Math.abs(now.y - sy)),
    };
    paintRect();
  });
  window.addEventListener('mouseup', function () { dragging = null; });
  window.addEventListener('resize', paintRect);

  if ($('btnCropReset')) {
    $('btnCropReset').addEventListener('click', function () {
      rect = { x: 0, y: 0, w: 1, h: 1 };
      paintRect();
    });
  }
  if ($('btnCropCancel')) {
    $('btnCropCancel').addEventListener('click', close);
  }
  if ($('btnCropSave')) {
    $('btnCropSave').addEventListener('click', function () {
      const crop = {
        x: Math.round(rect.x * 1000) / 1000,
        y: Math.round(rect.y * 1000) / 1000,
        w: Math.round(rect.w * 1000) / 1000,
        h: Math.round(rect.h * 1000) / 1000,
      };
      post('/theme', { bg_crop: crop }).then(function (data) {
        if (!data.ok) { pushEvent('bad', '裁剪没存上：' + errLine(data.error)); return; }
        close();
        if (typeof onSaved === 'function') onSaved(crop);
        pushEvent('', '背景裁剪已保存');
      });
    });
  }

  return { open, paintRect };
}
