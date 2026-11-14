/* 背景图「所见即所得」调整（用户 15:4x）：
 *
 *   不再在预览里画一个框去"选"——直接给一块**和网页同尺寸**的画布，
 *   在它上面左键拖动 = 移动背景图，滚轮 = 缩放，看到什么就是保存后的效果。
 *
 * 存的状态是 `{scale, cx, cy}`：
 *   scale  相对"盖满视口"的倍数（0 = 自动 cover）
 *   cx/cy  视口中心落在图片上的归一化坐标（0~1）
 * 这样"拖到最上方"就是 cy 变小，保存后顶部就真的在顶部（框选那套算过两次、会偏）。
 */

export function layoutBackground(imgEl, layerEl, view) {
  if (!imgEl || !layerEl) return;
  const nw = imgEl.naturalWidth || 0;
  const nh = imgEl.naturalHeight || 0;
  if (!nw || !nh) return;

  const boxW = layerEl.clientWidth || window.innerWidth;
  const boxH = layerEl.clientHeight || window.innerHeight;

  const cover = Math.max(boxW / nw, boxH / nh);
  const v = view || {};
  const scale = (v.scale && v.scale > 0) ? v.scale * cover : cover;
  const cx = typeof v.cx === 'number' ? v.cx : 0.5;
  const cy = typeof v.cy === 'number' ? v.cy : 0.5;

  const w = nw * scale;
  const h = nh * scale;

  imgEl.style.width = Math.round(w) + 'px';
  imgEl.style.height = Math.round(h) + 'px';
  imgEl.style.left = Math.round(boxW / 2 - cx * w) + 'px';
  imgEl.style.top = Math.round(boxH / 2 - cy * h) + 'px';
}

export function initBgCrop(deps) {
  const { $, post, errLine, onSaved, notify } = deps;
  const wrap = $('cropWrap');
  if (!wrap) return null;

  const img = $('cropImg');
  let view = { scale: 0, cx: 0.5, cy: 0.5 };
  let drag = null;

  function paint() {
    if (!img) return;
    layoutBackground(img, wrap, view);
    const label = $('cropZoom');
    if (label) label.textContent = '缩放 ' + Math.round((view.scale || 0) * 100 || 100) + '%';
  }

  function open(currentView) {
    view = Object.assign({ scale: 0, cx: 0.5, cy: 0.5 }, currentView || {});
    const src = ($('themeBg').value || '').trim();
    if ($('themeModal')) $('themeModal').classList.remove('show');
    $('cropModal').classList.add('show');
    if (img && src) {
      img.onload = function () {
        if (img.naturalWidth && img.naturalHeight) paint();
      };
      if (img.getAttribute('src') !== src) img.setAttribute('src', src);
      if (img.complete && img.naturalWidth) paint();
    }
    setTimeout(paint, 40);
  }

  function close() {
    $('cropModal').classList.remove('show');
    if ($('themeModal')) $('themeModal').classList.add('show');
  }

  // 左键拖动 = 移动背景图（拖向右 = 图片跟着向右，看到的画面往左走）
  wrap.addEventListener('mousedown', function (ev) {
    if (ev.button !== 0) return;
    drag = { x: ev.clientX, y: ev.clientY, view: { ...view } };
    ev.preventDefault();
  });
  window.addEventListener('mousemove', function (ev) {
    if (!drag || !img) return;
    const nw = img.naturalWidth || 1;
    const nh = img.naturalHeight || 1;
    const cover = Math.max((wrap.clientWidth || 1) / nw, (wrap.clientHeight || 1) / nh);
    const scale = (view.scale && view.scale > 0) ? view.scale * cover : cover;
    // 像素位移 -> 归一化坐标位移
    view.cx = drag.view.cx - (ev.clientX - drag.x) / (nw * scale);
    view.cy = drag.view.cy - (ev.clientY - drag.y) / (nh * scale);
    view.cx = Math.min(1, Math.max(0, view.cx));
    view.cy = Math.min(1, Math.max(0, view.cy));
    paint();
  });
  window.addEventListener('mouseup', function () { drag = null; });

  // 滚轮 = 以鼠标位置为中心缩放
  wrap.addEventListener('wheel', function (ev) {
    ev.preventDefault();
    if (!img) return;
    const nw = img.naturalWidth || 1;
    const nh = img.naturalHeight || 1;
    const boxW = wrap.clientWidth || 1;
    const boxH = wrap.clientHeight || 1;
    const cover = Math.max(boxW / nw, boxH / nh);
    const cur = (view.scale && view.scale > 0) ? view.scale * cover : cover;
    const bounds = wrap.getBoundingClientRect();
    // 鼠标处当前的图片坐标
    const px = (ev.clientX - bounds.left - boxW / 2) / cur + view.cx * nw;
    const py = (ev.clientY - bounds.top - boxH / 2) / cur + view.cy * nh;
    const next = Math.min(4, Math.max(cover, cur * (ev.deltaY > 0 ? 1 / 1.12 : 1.12)));
    view.scale = next / cover;
    view.cx = Math.min(1, Math.max(0, (px - (ev.clientX - bounds.left - boxW / 2) / next) / nw));
    view.cy = Math.min(1, Math.max(0, (py - (ev.clientY - bounds.top - boxH / 2) / next) / nh));
    paint();
  }, { passive: false });

  if ($('btnCropReset')) {
    $('btnCropReset').addEventListener('click', function () {
      view = { scale: 0, cx: 0.5, cy: 0.5 };
      paint();
    });
  }
  if ($('btnCropCancel')) $('btnCropCancel').addEventListener('click', close);
  if ($('btnCropSave')) {
    $('btnCropSave').addEventListener('click', function () {
      const payload = {
        scale: Math.round((view.scale || 0) * 1000) / 1000,
        cx: Math.round(view.cx * 1000) / 1000,
        cy: Math.round(view.cy * 1000) / 1000,
      };
      post('/theme', { bg_view: payload }).then(function (data) {
        if (!data.ok) { if (notify) notify('bad', '没存上：' + errLine(data.error)); return; }
        close();
        if (onSaved) onSaved(payload);
        if (notify) notify('ok', '背景位置已保存');
      });
    });
  }

  return { open, paint };
}
