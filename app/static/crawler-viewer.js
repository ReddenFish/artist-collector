/* 画师收集器 · 爬取完整作品大图查看器
 * 独立模块：不依赖 app.js 的 store / DOM 结构；通过 window.CrawlerViewer 暴露接口。
 * API: open(items, startIndex, options), close(), isOpen(), next(), prev(), getState()
 * 功能：滚轮/双击/按钮缩放、拖动平移、触屏双指缩放、复制图片到剪贴板、底部鸟瞰图切换。
 */
(function () {
  'use strict';

  var MIN_SCALE = 0.5;
  var MAX_SCALE = 6;
  var ZOOM_STEP = 1.25;
  var MAX_COPY_SIDE = 8192;

  var ICON = {
    copy: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"></rect><path d="M5 15V5a2 2 0 0 1 2-2h10"></path></svg>',
    external: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6"></path><path d="M20 4l-9 9"></path><path d="M19 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5"></path></svg>',
    close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"></path></svg>',
    left: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"></path></svg>',
    right: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7"></path></svg>',
    plus: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"></path></svg>',
    minus: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"></path></svg>',
    image: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"></rect><circle cx="8.5" cy="9.5" r="1.5"></circle><path d="M21 15l-5-5L5 20"></path></svg>'
  };

  var state = {
    open: false,
    items: [],
    index: 0,
    options: {},
    scale: 1,
    tx: 0,
    ty: 0,
    hasImage: false,
    loaded: false,
    loadToken: 0,
    copying: false,
    lastFocus: null,
    lastFocusLocator: null,
    root: null,
    els: null,
    pointers: new Map(),
    drag: null,
    pinch: null,
    toastTimer: null,
    copyCache: null
    , session: 0
    , copyToken: 0
  };

  function clampNumber(value, min, max) {
    var n = Number(value);
    if (!isFinite(n)) n = min;
    return Math.max(min, Math.min(max, n));
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function isSafeHttpUrl(value) {
    return /^https?:\/\//i.test(String(value || '').trim());
  }

  function mediaUrl(path) {
    var p = String(path == null ? '' : path).trim();
    if (!p) return '';
    if (/^(?:https?:|data:|blob:)/i.test(p) || p.indexOf('/media/') === 0) return p;
    return '/media/' + p.replace(/^\/+/, '').replace(/^media\//, '');
  }

  function currentWork() {
    return state.items[state.index] || {};
  }

  function currentTitle() {
    var w = currentWork();
    var title = w && w.title ? String(w.title).trim() : '';
    if (title) return title;
    if (w && (w.source_label || w.source)) return (w.source_label || w.source) + ' 作品';
    return '未命名作品';
  }

  function sourceNameOf(work) {
    var w = work || {};
    return w.source_label || w.source || '';
  }

  function resolveUrl(kind, work, index) {
    var fn = state.options && state.options[kind];
    if (typeof fn === 'function') {
      try {
        var custom = fn(work, index);
        return custom == null ? '' : String(custom);
      } catch (e) {
        return '';
      }
    }
    if (!work) return '';
    if (kind === 'resolveImage') return mediaUrl(work.image || work.thumb || '');
    return mediaUrl(work.thumb || work.image || '');
  }

  function originalHrefOf(work) {
    var w = work || {};
    if (isSafeHttpUrl(w.url)) return String(w.url).trim();
    if (isSafeHttpUrl(w.original_url)) return String(w.original_url).trim();
    return '';
  }

  function buildRoot() {
    var root = document.createElement('div');
    root.id = 'cviewRoot';
    root.className = 'cview-root';
    root.hidden = true;
    root.innerHTML =
      '<div class="cview-backdrop" data-cview-backdrop></div>' +
      '<section class="cview-dialog" role="dialog" aria-modal="true" aria-label="爬取作品大图查看" tabindex="-1">' +
        '<header class="cview-top">' +
          '<div class="cview-heading">' +
            '<div class="cview-eyebrow">' +
              '<span class="cview-kicker">爬取完整作品</span>' +
              '<span class="cview-counter" data-cview-counter></span>' +
              '<span class="cview-artist" data-cview-artist></span>' +
              '<span class="cview-source" data-cview-source></span>' +
            '</div>' +
            '<div class="cview-title" data-cview-title></div>' +
          '</div>' +
          '<div class="cview-tools">' +
            '<button type="button" class="cview-tool cview-tool-copy" data-cview-action="copy" aria-label="复制图片到剪贴板" title="复制图片到剪贴板">' + ICON.copy + '<span class="cview-tool-label">复制图片</span></button>' +
            '<button type="button" class="cview-tool cview-tool-original" data-cview-action="original" aria-label="打开原帖" title="打开原帖">' + ICON.external + '<span class="cview-tool-label">原帖</span></button>' +
            '<button type="button" class="cview-tool cview-tool-close" data-cview-action="close" aria-label="关闭大图查看" title="关闭（Esc）">' + ICON.close + '</button>' +
          '</div>' +
        '</header>' +
        '<div class="cview-stage" data-cview-stage data-state="empty">' +
          '<div class="cview-loader" data-cview-loader hidden><span class="cview-spinner" aria-hidden="true"></span><span>加载大图…</span></div>' +
          '<img class="cview-img" data-cview-img alt="" decoding="async" draggable="false" hidden>' +
          '<div class="cview-error" data-cview-error hidden>' + ICON.image + '<span data-cview-error-text>图片加载失败</span></div>' +
          '<button type="button" class="cview-nav cview-prev" data-cview-action="prev" aria-label="上一件作品" title="上一件（←）">' + ICON.left + '</button>' +
          '<button type="button" class="cview-nav cview-next" data-cview-action="next" aria-label="下一件作品" title="下一件（→）">' + ICON.right + '</button>' +
          '<div class="cview-zoom" role="group" aria-label="缩放与平移控制">' +
            '<button type="button" data-cview-action="zoom-out" aria-label="缩小" title="缩小（-）">' + ICON.minus + '</button>' +
            '<button type="button" class="cview-zoom-val" data-cview-action="reset" aria-label="重置缩放与平移" title="重置（0 或双击）">100%</button>' +
            '<button type="button" data-cview-action="zoom-in" aria-label="放大" title="放大（+）">' + ICON.plus + '</button>' +
            '<button type="button" class="cview-fit" data-cview-action="reset" aria-label="适应窗口" title="适应窗口">适应</button>' +
          '</div>' +
          '<div class="cview-hint">滚轮缩放 · 拖动平移 · 双击复位</div>' +
        '</div>' +
        '<footer class="cview-bottom">' +
          '<div class="cview-bottom-head">' +
            '<span class="cview-bottom-title">鸟瞰图</span>' +
            '<span class="cview-bottom-count" data-cview-stripcount></span>' +
            '<span class="cview-bottom-note">点击缩略图切换 · 左右方向键翻阅</span>' +
          '</div>' +
          '<div class="cview-thumbs" data-cview-thumbs role="listbox" aria-label="作品鸟瞰图"></div>' +
        '</footer>' +
        '<div class="cview-toast" data-cview-toast role="status" aria-live="polite"></div>' +
      '</section>';
    document.body.appendChild(root);
    return root;
  }

  function ensureRoot() {
    if (state.root && document.body.contains(state.root)) return state.root;
    var root = buildRoot();
    state.root = root;
    state.els = {
      dialog: root.querySelector('.cview-dialog'),
      counter: root.querySelector('[data-cview-counter]'),
      artist: root.querySelector('[data-cview-artist]'),
      source: root.querySelector('[data-cview-source]'),
      title: root.querySelector('[data-cview-title]'),
      copyBtn: root.querySelector('[data-cview-action="copy"]'),
      originalBtn: root.querySelector('[data-cview-action="original"]'),
      closeBtn: root.querySelector('[data-cview-action="close"]'),
      prevBtn: root.querySelector('[data-cview-action="prev"]'),
      nextBtn: root.querySelector('[data-cview-action="next"]'),
      stage: root.querySelector('[data-cview-stage]'),
      loader: root.querySelector('[data-cview-loader]'),
      img: root.querySelector('[data-cview-img]'),
      error: root.querySelector('[data-cview-error]'),
      errorText: root.querySelector('[data-cview-error-text]'),
      zoomVal: root.querySelector('.cview-zoom-val'),
      zoomBtns: Array.prototype.slice.call(root.querySelectorAll('[data-cview-action="zoom-in"], [data-cview-action="zoom-out"], [data-cview-action="reset"]')),
      thumbs: root.querySelector('[data-cview-thumbs]'),
      stripCount: root.querySelector('[data-cview-stripcount]'),
      toast: root.querySelector('[data-cview-toast]')
    };
    bindRootEvents(root);
    return root;
  }

  function bindRootEvents(root) {
    root.addEventListener('click', function (ev) {
      ev.stopPropagation();
      if (ev.target.closest('[data-cview-backdrop]')) {
        closeViewer();
        return;
      }
      // 注意：root 自身也带 data-cview-index（当前序号），这里必须限定到缩略图，
      // 否则任意按钮点击都会被当成“点了当前缩略图”而提前 return。
      var thumb = ev.target.closest('.cview-thumb[data-cview-index]');
      if (thumb && root.contains(thumb)) {
        goTo(parseInt(thumb.getAttribute('data-cview-index'), 10));
        return;
      }
      var actionEl = ev.target.closest('[data-cview-action]');
      if (!actionEl || !root.contains(actionEl)) return;
      var action = actionEl.getAttribute('data-cview-action');
      if (action === 'close') { closeViewer(); return; }
      if (action === 'prev') { goTo(state.index - 1); return; }
      if (action === 'next') { goTo(state.index + 1); return; }
      if (action === 'zoom-in') { zoomBy(ZOOM_STEP); return; }
      if (action === 'zoom-out') { zoomBy(1 / ZOOM_STEP); return; }
      if (action === 'reset') { resetView(); return; }
      if (action === 'copy') { copyCurrentImage(); return; }
      if (action === 'original') {
        var href = originalHrefOf(currentWork());
        var cb = state.options && state.options.onOpenOriginal;
        if (href && typeof cb === 'function') {
          try { cb(currentWork(), state.index); } catch (e) { /* callback 自己负责提示 */ }
        } else if (href) {
          window.open(href, '_blank', 'noopener,noreferrer');
        }
      }
    });
    root.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
    root.addEventListener('mousedown', function (ev) { ev.stopPropagation(); });
    root.addEventListener('wheel', function (ev) { ev.stopPropagation(); }, { passive: true });
    root.addEventListener('dblclick', function (ev) { ev.stopPropagation(); });
    root.addEventListener('contextmenu', function (ev) { ev.stopPropagation(); });
    root.addEventListener('error', function (ev) {
      var target = ev.target;
      if (!target || target.tagName !== 'IMG') return;
      if (target === state.els.img) { onMainImageError(); return; }
      var wrap = target.closest('.cview-thumb');
      if (wrap) {
        wrap.classList.add('is-broken');
        if (!wrap.querySelector('svg')) wrap.insertAdjacentHTML('beforeend', ICON.image);
      }
    }, true);
  }

  function bindStageEvents() {
    var stage = state.els.stage;
    var img = state.els.img;

    stage.addEventListener('wheel', function (ev) {
      if (!state.open || !state.hasImage) return;
      ev.preventDefault();
      ev.stopPropagation();
      var factor = Math.exp(-clampNumber(ev.deltaY, -240, 240) * 0.0015);
      factor = Math.max(0.7, Math.min(1.4, factor));
      var r = stage.getBoundingClientRect();
      zoomAt(state.scale * factor, {
        x: ev.clientX - (r.left + r.width / 2),
        y: ev.clientY - (r.top + r.height / 2)
      });
    }, { passive: false });

    stage.addEventListener('pointerdown', function (ev) {
      if (!state.open || !state.hasImage) return;
      if (ev.target.closest && ev.target.closest('button')) return;
      if (ev.pointerType === 'mouse' && ev.button !== 0) return;
      // 只处理前两指；第三指等额外触点忽略，避免 pinch 基线错乱。
      if (state.pointers.size >= 2) return;
      ev.preventDefault();
      try { stage.setPointerCapture(ev.pointerId); } catch (e) { /* noop */ }
      var p = stagePoint(ev);
      state.pointers.set(ev.pointerId, p);
      if (state.pointers.size === 1) {
        state.pinch = null;
        state.drag = { startX: p.x, startY: p.y, baseTx: state.tx, baseTy: state.ty };
        stage.classList.add('is-dragging');
      } else if (state.pointers.size === 2) {
        startPinch();
      }
    });

    stage.addEventListener('pointermove', function (ev) {
      if (!state.open || !state.pointers.has(ev.pointerId)) return;
      var p = stagePoint(ev);
      state.pointers.set(ev.pointerId, p);
      if (state.pointers.size >= 2 && state.pinch) {
        movePinch();
      } else if (state.drag) {
        setTransform(state.scale, state.drag.baseTx + (p.x - state.drag.startX), state.drag.baseTy + (p.y - state.drag.startY), false);
      }
    });

    function endPointer(ev) {
      if (!state.pointers.has(ev.pointerId)) return;
      state.pointers.delete(ev.pointerId);
      try { stage.releasePointerCapture(ev.pointerId); } catch (e) { /* noop */ }
      if (state.pointers.size === 1) {
        state.pinch = null;
        var remain = state.pointers.values().next().value;
        state.drag = { startX: remain.x, startY: remain.y, baseTx: state.tx, baseTy: state.ty };
      } else if (state.pointers.size === 0) {
        state.drag = null;
        state.pinch = null;
        stage.classList.remove('is-dragging');
      }
    }
    stage.addEventListener('pointerup', endPointer);
    stage.addEventListener('pointercancel', endPointer);
    stage.addEventListener('lostpointercapture', endPointer);
    window.addEventListener('blur', function () {
      state.pointers.clear();
      state.drag = null;
      state.pinch = null;
      if (state.els) state.els.stage.classList.remove('is-dragging');
    });

    stage.addEventListener('dblclick', function (ev) {
      if (!state.open || !state.hasImage) return;
      if (ev.target.closest && ev.target.closest('button')) return;
      ev.preventDefault();
      var r = stage.getBoundingClientRect();
      var point = { x: ev.clientX - (r.left + r.width / 2), y: ev.clientY - (r.top + r.height / 2) };
      if (state.scale > 1.05) resetView();
      else zoomAt(2.2, point);
    });

    img.addEventListener('dragstart', function (ev) { ev.preventDefault(); });

    window.addEventListener('resize', function () {
      if (!state.open || !state.hasImage) return;
      setTransform(state.scale, state.tx, state.ty, false);
    });
  }

  function stagePoint(ev) {
    var r = state.els.stage.getBoundingClientRect();
    return {
      x: ev.clientX - (r.left + r.width / 2),
      y: ev.clientY - (r.top + r.height / 2)
    };
  }

  function startPinch() {
    var pts = Array.from(state.pointers.values());
    if (pts.length < 2) return;
    var a = pts[0], b = pts[1];
    var dx = b.x - a.x, dy = b.y - a.y;
    var dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
    state.pinch = {
      startDist: dist,
      startScale: state.scale,
      startTx: state.tx,
      startTy: state.ty,
      startMid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
    };
    state.drag = null;
    state.els.stage.classList.add('is-dragging');
  }

  function movePinch() {
    var p = state.pinch;
    if (!p) return;
    var pts = Array.from(state.pointers.values());
    if (pts.length < 2) return;
    var a = pts[0], b = pts[1];
    var dx = b.x - a.x, dy = b.y - a.y;
    var dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
    var mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    var next = clampNumber(p.startScale * (dist / p.startDist), MIN_SCALE, MAX_SCALE);
    var bx = (p.startMid.x - p.startTx) / p.startScale;
    var by = (p.startMid.y - p.startTy) / p.startScale;
    setTransform(next, mid.x - bx * next, mid.y - by * next, false);
  }

  function imageBaseSize() {
    var img = state.els && state.els.img;
    if (!img) return { w: 0, h: 0 };
    return { w: img.offsetWidth || 0, h: img.offsetHeight || 0 };
  }

  function clampPan(scale, tx, ty) {
    var stage = state.els && state.els.stage;
    if (!stage) return { x: tx, y: ty };
    var base = imageBaseSize();
    var sw = stage.clientWidth || 0;
    var sh = stage.clientHeight || 0;
    var maxX = Math.max(0, (base.w * scale - sw) / 2);
    var maxY = Math.max(0, (base.h * scale - sh) / 2);
    return {
      x: Math.max(-maxX, Math.min(maxX, Number(tx) || 0)),
      y: Math.max(-maxY, Math.min(maxY, Number(ty) || 0))
    };
  }

  function applyTransform(animate) {
    var els = state.els;
    if (!els) return;
    if (animate === false) els.img.classList.add('is-immediate');
    else els.img.classList.remove('is-immediate');
    els.img.style.transform = 'translate3d(' + state.tx.toFixed(2) + 'px,' + state.ty.toFixed(2) + 'px,0) scale(' + state.scale.toFixed(4) + ')';
    els.zoomVal.textContent = Math.round(state.scale * 100) + '%';
  }

  function setTransform(scale, tx, ty, animate) {
    var nextScale = clampNumber(scale, MIN_SCALE, MAX_SCALE);
    var clamped = clampPan(nextScale, tx, ty);
    state.scale = nextScale;
    state.tx = clamped.x;
    state.ty = clamped.y;
    if (animate === false) {
      applyTransform(false);
    } else {
      applyTransform(true);
    }
  }

  function zoomAt(nextScale, point) {
    if (!state.open || !state.hasImage) return;
    nextScale = clampNumber(nextScale, MIN_SCALE, MAX_SCALE);
    var p = point || { x: 0, y: 0 };
    var bx = (p.x - state.tx) / state.scale;
    var by = (p.y - state.ty) / state.scale;
    setTransform(nextScale, p.x - bx * nextScale, p.y - by * nextScale, true);
  }

  function zoomBy(factor) {
    if (!state.open || !state.hasImage) return;
    zoomAt(state.scale * factor, { x: 0, y: 0 });
  }

  function resetView() {
    if (!state.open || !state.hasImage) return;
    state.scale = 1;
    state.tx = 0;
    state.ty = 0;
    state.els.stage.classList.remove('is-dragging');
    applyTransform(true);
  }

  function setZoomEnabled(enabled) {
    var els = state.els;
    if (!els) return;
    els.zoomBtns.forEach(function (btn) {
      btn.disabled = !enabled;
      btn.setAttribute('aria-disabled', enabled ? 'false' : 'true');
    });
    els.copyBtn.disabled = !enabled || state.copying;
    els.copyBtn.setAttribute('aria-disabled', (!enabled || state.copying) ? 'true' : 'false');
  }

  function showViewerToast(message, isError) {
    var el = state.els && state.els.toast;
    if (!el) return;
    el.textContent = message || '';
    el.classList.toggle('is-error', !!isError);
    el.classList.add('is-visible');
    if (state.toastTimer) clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(function () {
      state.toastTimer = null;
      if (el) el.classList.remove('is-visible');
    }, isError ? 3600 : 2400);
  }

  function renderThumbs() {
    var items = state.items;
    var els = state.els;
    els.thumbs.innerHTML = items.map(function (w, idx) {
      var title = (w && w.title ? String(w.title).trim() : '') || ((w && (w.source_label || w.source)) ? ((w.source_label || w.source) + ' 作品') : ('作品 ' + (idx + 1)));
      var thumb = resolveUrl('resolveThumb', w, idx);
      var inner = thumb
        ? '<img src="' + esc(thumb) + '" alt="" loading="lazy" decoding="async" draggable="false">'
        : ICON.image;
      return '<button type="button" class="cview-thumb' + (thumb ? '' : ' is-broken') + '" role="option" tabindex="' + (idx === state.index ? 0 : -1) + '" aria-selected="false" data-cview-index="' + idx + '" title="' + esc(title) + '" aria-label="第 ' + (idx + 1) + ' 件：' + esc(title) + '">' +
        inner + '<span class="cview-thumb-no" aria-hidden="true">' + (idx + 1) + '</span></button>';
    }).join('');
    els.stripCount.textContent = '共 ' + items.length + ' 件';
    els.thumbs.scrollLeft = 0;
  }

  function updateActiveThumb() {
    var els = state.els;
    if (!els) return;
    var nodes = els.thumbs.querySelectorAll('.cview-thumb');
    for (var i = 0; i < nodes.length; i++) {
      var on = i === state.index;
      nodes[i].classList.toggle('is-active', on);
      nodes[i].setAttribute('aria-selected', on ? 'true' : 'false');
      nodes[i].tabIndex = on ? 0 : -1;
    }
    // 焦点原本在缩略图上（如点击后按方向键切图）时，跟随到新的当前缩略图，
    // 避免焦点停留在 tabIndex=-1 的旧缩略图上，导致 Tab 逃出模态。
    var focused = document.activeElement;
    var activeNode = nodes[state.index];
    if (focused && els.thumbs.contains(focused) && focused.classList.contains('cview-thumb') && focused !== activeNode) {
      try { activeNode.focus({ preventScroll: true }); } catch (e) { /* noop */ }
    }
  }

  function scrollThumbIntoView(index, smooth) {
    var els = state.els;
    if (!els) return;
    var strip = els.thumbs;
    var btn = strip.querySelector('[data-cview-index="' + index + '"]');
    if (!btn) return;
    var sr = strip.getBoundingClientRect();
    var br = btn.getBoundingClientRect();
    var target = strip.scrollLeft + (br.left - sr.left) - (sr.width - br.width) / 2;
    target = Math.max(0, Math.min(Math.max(0, strip.scrollWidth - strip.clientWidth), target));
    if (Math.abs(target - strip.scrollLeft) < 2) return;
    try {
      strip.scrollTo({ left: target, behavior: smooth ? 'smooth' : 'auto' });
    } catch (e) {
      strip.scrollLeft = target;
    }
  }

  function updateMeta() {
    var els = state.els;
    var items = state.items;
    var w = currentWork();
    var total = items.length;
    var num = String(state.index + 1).padStart(2, '0') + ' / ' + String(total).padStart(2, '0');
    els.counter.textContent = num;
    els.artist.textContent = (state.options && state.options.artistName) || (w && w.author) || '';
    var src = sourceNameOf(w);
    els.source.textContent = src ? '· ' + src : '';
    els.title.textContent = currentTitle();
    els.dialog.setAttribute('aria-label', '爬取作品大图查看 · ' + currentTitle());
    var href = originalHrefOf(w);
    var canOpen = !!href && typeof (state.options && state.options.onOpenOriginal) === 'function';
    els.originalBtn.hidden = !canOpen;
    els.originalBtn.disabled = !canOpen;
    els.prevBtn.disabled = state.index <= 0;
    els.nextBtn.disabled = state.index >= total - 1;
    els.prevBtn.setAttribute('aria-disabled', state.index <= 0 ? 'true' : 'false');
    els.nextBtn.setAttribute('aria-disabled', state.index >= total - 1 ? 'true' : 'false');
    state.root.setAttribute('data-cview-index', String(state.index));
    state.root.setAttribute('data-cview-count', String(total));
  }

  function onMainImageLoad() {
    if (!state.open) return;
    state.loaded = true;
    state.hasImage = true;
    state.els.loader.hidden = true;
    state.els.error.hidden = true;
    state.els.img.hidden = false;
    state.els.img.classList.add('is-loaded');
    state.els.stage.setAttribute('data-state', 'loaded');
    setZoomEnabled(true);
    applyTransform(false);
    preloadAround();
  }

  function onMainImageError() {
    if (!state.open) return;
    state.loaded = false;
    state.hasImage = false;
    state.els.loader.hidden = true;
    state.els.img.hidden = true;
    state.els.img.classList.remove('is-loaded');
    state.els.error.hidden = false;
    state.els.errorText.textContent = '图片加载失败，可能文件已被移动或删除';
    state.els.stage.setAttribute('data-state', 'error');
    setZoomEnabled(false);
  }

  function preloadAround() {
    [state.index - 1, state.index + 1].forEach(function (i) {
      if (i < 0 || i >= state.items.length) return;
      var url = resolveUrl('resolveImage', state.items[i], i);
      if (!url) return;
      try { var pre = new Image(); pre.src = url; } catch (e) { /* noop */ }
    });
  }

  function cacheCopyBlob(index) {
    var work = state.items[index];
    var url = resolveUrl('resolveImage', work, index);
    if (!url) { state.copyCache = null; return; }
    if (state.copyCache && state.copyCache.index === index && state.copyCache.url === url) return;
    var entry = { index: index, url: url, promise: null };
    state.copyCache = entry;
    try {
      entry.promise = fetch(url, { cache: 'force-cache', credentials: 'same-origin' }).then(function (res) {
        if (!res.ok) throw new Error('fetch ' + res.status);
        return res.blob();
      }).catch(function () { return null; });
    } catch (e) {
      entry.promise = Promise.resolve(null);
    }
  }

  function applyIndex(index, scroll) {
    var els = state.els;
    var items = state.items;
    if (!items.length) return;
    state.index = Math.max(0, Math.min(items.length - 1, Number(index) || 0));
    state.loadToken += 1;
    var token = state.loadToken;
    state.scale = 1;
    state.tx = 0;
    state.ty = 0;
    state.loaded = false;
    state.hasImage = false;
    state.els.stage.classList.remove('is-dragging');
    state.pointers.clear();
    state.drag = null;
    state.pinch = null;
    els.img.classList.remove('is-loaded', 'is-immediate');
    els.img.hidden = true;
    els.img.style.transform = 'translate3d(0px,0px,0) scale(1)';
    els.zoomVal.textContent = '100%';
    els.loader.hidden = true;
    els.error.hidden = true;
    updateActiveThumb();
    updateMeta();
    setZoomEnabled(false);

    var work = currentWork();
    var url = resolveUrl('resolveImage', work, state.index);
    if (!url) {
      state.copyCache = null;
      state.els.stage.setAttribute('data-state', 'empty');
      els.error.hidden = false;
      els.errorText.textContent = '这件爬取作品没有可查看的本地图片';
      els.img.removeAttribute('src');
      if (scroll !== false) scrollThumbIntoView(state.index, true);
      return;
    }

    state.els.stage.setAttribute('data-state', 'loading');
    els.loader.hidden = false;
    els.img.alt = currentTitle();
    els.img.onload = function () {
      if (token !== state.loadToken || !state.open) return;
      onMainImageLoad();
    };
    els.img.onerror = function () {
      if (token !== state.loadToken || !state.open) return;
      onMainImageError();
    };
    els.img.hidden = false;
    els.img.src = url;
    cacheCopyBlob(state.index);
    if (scroll !== false) scrollThumbIntoView(state.index, true);
    // 缓存命中时 onload 可能异步触发；若浏览器已同步完成，补一次检查。
    try {
      if (els.img.complete && els.img.naturalWidth > 0 && token === state.loadToken) {
        onMainImageLoad();
      }
    } catch (e) { /* noop */ }
  }

  function goTo(index) {
    if (!state.open || !state.items.length) return;
    var next = Math.max(0, Math.min(state.items.length - 1, Number(index) || 0));
    if (next === state.index) return;
    applyIndex(next, true);
  }

  function resetCopyButton() {
    var els = state.els;
    if (!els) return;
    state.copying = false;
    els.copyBtn.classList.remove('is-busy');
    els.copyBtn.removeAttribute('aria-busy');
    els.copyBtn.querySelector('.cview-tool-label').textContent = '复制图片';
    els.copyBtn.disabled = !state.hasImage;
  }

  function fallbackCopyText(text) {
    if (navigator.clipboard && window.isSecureContext && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return legacyCopyText(text); });
    }
    return Promise.resolve(legacyCopyText(text));
  }

  function legacyCopyText(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', 'readonly');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      ta.style.top = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return !!ok;
    } catch (e) {
      return false;
    }
  }

  function blobToPngBlob(blob) {
    return new Promise(function (resolve, reject) {
      if (!blob || !blob.size) { reject(new Error('empty image')); return; }
      if (blob.type === 'image/png') { resolve(blob); return; }
      var url = URL.createObjectURL(blob);
      var img = new Image();
      img.onload = function () {
        try {
          var w = img.naturalWidth || img.width;
          var h = img.naturalHeight || img.height;
          if (!w || !h) throw new Error('empty image');
          var ratio = Math.min(1, MAX_COPY_SIDE / Math.max(w, h));
          var cw = Math.max(1, Math.round(w * ratio));
          var ch = Math.max(1, Math.round(h * ratio));
          var canvas = document.createElement('canvas');
          canvas.width = cw;
          canvas.height = ch;
          var ctx = canvas.getContext('2d');
          if (!ctx) throw new Error('canvas unavailable');
          ctx.drawImage(img, 0, 0, cw, ch);
          URL.revokeObjectURL(url);
          canvas.toBlob(function (png) {
            if (png && png.type === 'image/png') resolve(png);
            else reject(new Error('png encode failed'));
          }, 'image/png');
        } catch (err) {
          URL.revokeObjectURL(url);
          reject(err);
        }
      };
      img.onerror = function () {
        URL.revokeObjectURL(url);
        reject(new Error('decode failed'));
      };
      img.src = url;
    });
  }

  async function copyCurrentImage() {
    if (!state.open || state.copying || !state.hasImage) return;
    var els = state.els;
    var session = state.session;
    var copyToken = ++state.copyToken;
    var isCurrentCopy = function () {
      return state.open && state.session === session && state.copyToken === copyToken;
    };
    var work = currentWork();
    var index = state.index;
    var url = resolveUrl('resolveImage', work, index);
    if (!url) { showViewerToast('当前作品没有可复制的图片', true); return; }
    state.copying = true;
    els.copyBtn.classList.add('is-busy');
    els.copyBtn.setAttribute('aria-busy', 'true');
    els.copyBtn.disabled = true;
    els.copyBtn.querySelector('.cview-tool-label').textContent = '复制中…';
    var copiedImage = false;
    var copiedText = false;
    try {
      var blob = null;
      if (state.copyCache && state.copyCache.index === index && state.copyCache.url === url && state.copyCache.promise) {
        blob = await state.copyCache.promise;
        if (!isCurrentCopy()) return;
      }
      if (!blob) {
        var res = await fetch(url, { cache: 'force-cache', credentials: 'same-origin' });
        if (!isCurrentCopy()) return;
        if (!res.ok) throw new Error('fetch ' + res.status);
        blob = await res.blob();
        if (!isCurrentCopy()) return;
      }
      if (!blob || !blob.size) throw new Error('empty image');
      var png = await blobToPngBlob(blob);
      if (!isCurrentCopy()) return;
      if (navigator.clipboard && typeof navigator.clipboard.write === 'function' && typeof window.ClipboardItem !== 'undefined' && window.isSecureContext) {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })]);
        if (!isCurrentCopy()) return;
        copiedImage = true;
      } else {
        throw new Error('clipboard image api unavailable');
      }
    } catch (err) {
      if (!isCurrentCopy()) return;
      copiedImage = false;
    }
    if (copiedImage) {
      resetCopyButton();
      showViewerToast('已复制图片到剪贴板', false);
      return;
    }
    // 图片剪贴板不可用时，退而求其次复制可在外部分享的绝对图片地址，避免静默失败。
    var absoluteUrl = url;
    try { absoluteUrl = new URL(url, window.location.href).href; } catch (e) { /* keep original */ }
    try { copiedText = await fallbackCopyText(absoluteUrl); } catch (e2) { copiedText = false; }
    if (!isCurrentCopy()) return;
    resetCopyButton();
    if (copiedText) {
      showViewerToast('未能写入图片剪贴板，已复制图片地址', true);
    } else {
      showViewerToast('复制失败：请检查剪贴板权限，或右键图片另存', true);
    }
  }

  function closeViewer() {
    if (!state.open) return;
    var opts = state.options || {};
    var lastFocus = state.lastFocus;
    var lastFocusLocator = state.lastFocusLocator;
    state.open = false;
    state.session += 1;
    state.copyToken += 1;
    state.loadToken += 1;
    if (state.toastTimer) { clearTimeout(state.toastTimer); state.toastTimer = null; }
    state.pointers.clear();
    state.drag = null;
    state.pinch = null;
    state.copying = false;
    state.copyCache = null;
    if (state.els) {
      state.els.stage.classList.remove('is-dragging');
      state.els.img.onload = null;
      state.els.img.onerror = null;
      state.els.img.removeAttribute('src');
      state.els.img.classList.remove('is-loaded', 'is-immediate');
      state.els.thumbs.innerHTML = '';
      state.els.toast.classList.remove('is-visible');
      state.els.toast.textContent = '';
      state.els.copyBtn.classList.remove('is-busy');
      state.els.copyBtn.removeAttribute('aria-busy');
      state.els.copyBtn.querySelector('.cview-tool-label').textContent = '复制图片';
    }
    if (state.root) state.root.hidden = true;
    document.body.classList.remove('cview-open');
    state.items = [];
    state.options = {};
    state.lastFocus = null;
    state.lastFocusLocator = null;
    /* 画师抽屉刷新会整批替换作品卡片：旧 opener 脱离文档时，按 data-action/data-index 找到新节点还焦点。 */
    var restoreTarget = null;
    if (lastFocus && typeof lastFocus.focus === 'function' && document.contains(lastFocus) && lastFocus !== document.body) {
      restoreTarget = lastFocus;
    }
    if (!restoreTarget && lastFocusLocator && lastFocusLocator.action === 'open-crawler-work' && lastFocusLocator.index != null) {
      var scope = document.getElementById('drawerRoot') || document;
      var wantedIndex = String(lastFocusLocator.index);
      var wantedArtist = lastFocusLocator.artistId == null ? '' : String(lastFocusLocator.artistId);
      var tiles = scope.querySelectorAll('[data-action="open-crawler-work"][data-index]');
      var sameIndexFallback = null;
      for (var i = 0; i < tiles.length; i++) {
        var tile = tiles[i];
        if (!tile || tile.disabled || tile.hidden || !document.contains(tile)) continue;
        if (String(tile.getAttribute('data-index')) !== wantedIndex) continue;
        if (wantedArtist && String(tile.getAttribute('data-artist-id') || '') !== wantedArtist) {
          if (!sameIndexFallback) sameIndexFallback = tile;
          continue;
        }
        restoreTarget = tile;
        break;
      }
      if (!restoreTarget) restoreTarget = sameIndexFallback;
    }
    if (restoreTarget) {
      try { restoreTarget.focus({ preventScroll: true }); } catch (e) { /* noop */ }
    }
    if (typeof opts.onClose === 'function') {
      try { opts.onClose(); } catch (e2) { /* noop */ }
    }
  }

  function openViewer(items, startIndex, options) {
    if (!Array.isArray(items) || !items.length) return false;
    if (state.open) closeViewer();
    var root = ensureRoot();
    if (!state.stageBound) {
      state.stageBound = true;
      bindStageEvents();
    }
    var opts = options && typeof options === 'object' ? options : {};
    var idx = Math.max(0, Math.min(items.length - 1, Math.floor(Number(startIndex) || 0)));
    state.items = items.slice();
    state.index = idx;
    state.options = opts;
    var opener = document.activeElement;
    state.lastFocus = opener;
    state.lastFocusLocator = null;
    if (opener && typeof opener.closest === 'function') {
      var openerTile = opener.closest('[data-action="open-crawler-work"][data-index]');
      if (openerTile) {
        state.lastFocusLocator = {
          action: 'open-crawler-work',
          index: openerTile.getAttribute('data-index'),
          artistId: openerTile.getAttribute('data-artist-id') || ''
        };
      }
    }
    state.open = true;
    state.session += 1;
    state.copyToken += 1;
    state.copying = false;
    state.copyCache = null;
    state.scale = 1;
    state.tx = 0;
    state.ty = 0;
    root.hidden = false;
    root.classList.add('is-open');
    document.body.classList.add('cview-open');
    renderThumbs();
    applyIndex(idx, false);
    requestAnimationFrame(function () {
      if (!state.open) return;
      scrollThumbIntoView(state.index, false);
    });
    var closeBtn = state.els.closeBtn;
    if (closeBtn) {
      try { closeBtn.focus({ preventScroll: true }); } catch (e) { /* noop */ }
    }
    return true;
  }

  function onDocumentKeydown(ev) {
    if (!state.open) return;
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var key = ev.key;
    var dialog = state.els && state.els.dialog;
    var active = document.activeElement;
    if (key === 'Tab') {
      if (!dialog) return;
      var focusables = Array.prototype.slice.call(
        dialog.querySelectorAll('button:not([disabled]):not([hidden]), [href], [tabindex]:not([tabindex="-1"])')
      ).filter(function (node) {
        if (node.tabIndex < 0 || node.hidden || node.getAttribute('aria-hidden') === 'true') return false;
        var rect = node.getBoundingClientRect();
        return rect.width > 0 || rect.height > 0;
      });
      if (!focusables.length) return;
      var first = focusables[0];
      var last = focusables[focusables.length - 1];
      if (focusables.indexOf(active) === -1) {
        // active 在对话框内但已不可 Tab 到达（例如旧缩略图 tabIndex=-1）：
        // 按 DOM 顺序手工找它之后/之前的最近可聚焦控件，首尾循环。
        ev.preventDefault();
        if (!dialog.contains(active)) {
          (ev.shiftKey ? last : first).focus();
          return;
        }
        var target = null;
        if (ev.shiftKey) {
          for (var i = 0; i < focusables.length; i++) {
            if (focusables[i].compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING) target = focusables[i];
          }
        } else {
          for (var j = 0; j < focusables.length; j++) {
            if (active.compareDocumentPosition(focusables[j]) & Node.DOCUMENT_POSITION_FOLLOWING) { target = focusables[j]; break; }
          }
        }
        (target || (ev.shiftKey ? last : first)).focus();
        return;
      }
      if (!dialog.contains(active)) {
        ev.preventDefault();
        (ev.shiftKey ? last : first).focus();
      } else if (ev.shiftKey && active === first) {
        ev.preventDefault();
        last.focus();
      } else if (!ev.shiftKey && active === last) {
        ev.preventDefault();
        first.focus();
      }
      return;
    }
    // 焦点不在查看器内（也不在 body）时，不劫持后台输入框的按键。
    if (dialog && active && active !== document.body && !dialog.contains(active)) return;
    var handled = true;
    if (key === 'Escape') closeViewer();
    else if (key === 'ArrowLeft') goTo(state.index - 1);
    else if (key === 'ArrowRight') goTo(state.index + 1);
    else if (key === '+' || key === '=') zoomBy(ZOOM_STEP);
    else if (key === '-' || key === '_') zoomBy(1 / ZOOM_STEP);
    else if (key === '0') resetView();
    else handled = false;
    if (!handled) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
  }
  document.addEventListener('keydown', onDocumentKeydown, true);

  window.CrawlerViewer = {
    open: openViewer,
    close: closeViewer,
    isOpen: function () { return state.open; },
    next: function () { goTo(state.index + 1); },
    prev: function () { goTo(state.index - 1); },
    getState: function () {
      return {
        open: state.open,
        index: state.index,
        count: state.items.length,
        scale: state.scale,
        tx: state.tx,
        ty: state.ty,
        loaded: state.loaded,
        title: state.open ? currentTitle() : ''
      };
    }
  };
})();
