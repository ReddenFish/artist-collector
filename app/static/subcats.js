/* 插画师二级分类：左栏子菜单 / 标注 / DSH 自动分类
 * 独立模块，挂载 window.Subcats；app.js 只通过公开方法接入，避免改动其内部结构。
 * DOM 契约见 tools/test_subcats_ui.py 与团队消息。
 */
(function () {
  'use strict';

  var POLL_MS = 1800;
  var MAX_SUB_TAGS = 10;
  var MAX_SUB_TAG_LEN = 16;
  var MAX_REFRESH_POLL_ERRORS = 5;

  var state = {
    inited: false,
    loaded: false,
    loading: false,
    loadingPromise: null,
    loadError: '',
    loadedAt: 0,
    data: null,
    builtin: {},       // lowercase -> canonical builtin
    tagGroup: {},      // canonical builtin -> group key
    panelOpen: false,
    selected: [],
    hooks: {},
    dsh: {
      phase: 'idle',   // idle | starting | running | done | error
      running: false,
      mode: 'unclassified',
      token: 0,
      timer: null,
      pollErrors: 0,
      cancelBusy: false,
      cancelRequested: false,
      error: '',
      transientError: '',
      snapshot: null,
      lastStatus: null,
      lastRunningSeen: false,
      lastDone: null
    }
  };

  var ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) { return ESC_MAP[ch]; });
  }
  function attr(value) { return esc(value); }
  function cssEsc(value) {
    var s = String(value == null ? '' : value);
    if (typeof window !== 'undefined' && window.CSS && typeof window.CSS.escape === 'function') {
      try { return window.CSS.escape(s); } catch (e) { /* fallthrough */ }
    }
    return s.replace(/["\\\]\[#.:>+~*^$|={},()\s]/g, '\\$&');
  }
  function toast(message, kind) {
    var fn = state.hooks && state.hooks.toast;
    if (typeof fn === 'function') {
      try { fn(String(message || ''), kind || 'info'); } catch (e) { /* noop */ }
    }
  }
  function toCount(v) {
    var n = Number(v);
    if (!isFinite(n) || n < 0) return 0;
    return Math.floor(n);
  }
  function fmtInt(n) {
    var v = toCount(n);
    try { return v.toLocaleString('zh-CN'); } catch (e) { return String(v); }
  }
  function cleanText(raw) {
    var s = String(raw == null ? '' : raw);
    s = s.replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g, ' ');
    return s.replace(/\s+/g, ' ').trim();
  }
  function ensureSentence(s) {
    s = cleanText(s);
    if (!s) return '';
    return /[。！？.!?…]$/.test(s) ? s : s + '。';
  }
  function hasOwn(obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); }

  /* ------------------------------------------------------------------ *
   * 分类数据（GET /api/categories）
   * ------------------------------------------------------------------ */
  function normalizeCategories(raw) {
    var groups = [];
    var builtin = {};
    var tagGroup = {};
    (Array.isArray(raw.groups) ? raw.groups : []).forEach(function (g) {
      if (!g || typeof g !== 'object') return;
      var key = cleanText(g.key || '');
      var label = cleanText(g.label || key);
      var items = [];
      (Array.isArray(g.items) ? g.items : []).forEach(function (it) {
        var name = typeof it === 'string' ? cleanText(it) : '';
        if (!name) return;
        if (items.indexOf(name) >= 0) return;
        items.push(name);
        var low = name.toLowerCase();
        if (!hasOwn(builtin, low)) builtin[low] = name;
        tagGroup[name] = key || label;
      });
      if (items.length) groups.push({ key: key || ('group' + groups.length), label: label || key || '分类', items: items });
    });

    var counts = {};
    if (raw.counts && typeof raw.counts === 'object' && !Array.isArray(raw.counts)) {
      Object.keys(raw.counts).forEach(function (k) {
        var tag = cleanText(k);
        if (tag) counts[tag] = toCount(raw.counts[k]);
      });
    }
    var customItems = [];
    (Array.isArray(raw.custom_items) ? raw.custom_items : []).forEach(function (it) {
      var name = typeof it === 'string' ? cleanText(it) : '';
      if (name && customItems.indexOf(name) < 0) customItems.push(name);
    });

    var totalArtists = toCount(raw.total_artists);
    var unclassified = toCount(raw.unclassified != null ? raw.unclassified : raw.main_unclassified);
    var classified = raw.classified != null ? toCount(raw.classified) : Math.max(0, totalArtists - unclassified);
    var withSubtags = toCount(raw.with_subtags);
    var noSubtags = raw.no_subtags != null ? toCount(raw.no_subtags) : Math.max(0, totalArtists - withSubtags);
    /* 补标候选口径：仅「插画师」且无 sub_tags（与 no_subtags=全 curated 无次分类不同）。 */
    var missingSubtags = raw.missing_subtags != null ? toCount(raw.missing_subtags) : 0;

    return {
      applies_to: cleanText(raw.applies_to || '插画师') || '插画师',
      groups: groups,
      counts: counts,
      custom_items: customItems,
      total_artists: totalArtists,
      unclassified: unclassified,
      classified: classified,
      with_subtags: withSubtags,
      no_subtags: noSubtags,
      missing_subtags: missingSubtags
    };
  }

  function groupOf(tag) {
    if (tag && hasOwn(state.tagGroup, tag)) return state.tagGroup[tag];
    return 'custom';
  }
  function isBuiltinTag(tag) {
    return !!(tag && hasOwn(state.builtin, String(tag).toLowerCase()));
  }
  function canonicalTag(name) {
    var text = cleanText(name);
    if (!text) return '';
    var low = text.toLowerCase();
    if (hasOwn(state.builtin, low)) return state.builtin[low];
    return text;
  }
  function normalizeSubTags(raw) {
    if (!Array.isArray(raw)) return [];
    var out = [];
    var seen = {};
    raw.forEach(function (item) {
      if (typeof item !== 'string') return;
      var text = canonicalTag(item);
      if (!text) return;
      // 显示/去重时不做长度截断，避免悄悄改写旧数据；长度由编辑/保存校验负责。
      var low = text.toLowerCase();
      if (seen[low]) return;
      seen[low] = true;
      out.push(text);
    });
    return out;
  }
  function countOf(tag) {
    if (!state.data || !state.data.counts) return 0;
    return toCount(state.data.counts[tag]);
  }

  function loadCategories(opts) {
    var o = opts || {};
    if (state.loading && state.loadingPromise) return state.loadingPromise;
    state.loading = true;
    if (!o.silent) {
      state.loadError = '';
      if (state.panelOpen) rerenderPanelUI();
    }
    var p = requestJSON('/api/categories').then(function (res) {
      if (!res || typeof res !== 'object' || !Array.isArray(res.groups)) {
        throw new Error('分类数据格式异常');
      }
      var data = normalizeCategories(res);
      state.data = data;
      state.loaded = true;
      state.loadError = '';
      state.loadedAt = Date.now();
      state.builtin = {};
      state.tagGroup = {};
      data.groups.forEach(function (g) {
        g.items.forEach(function (t) {
          var low = t.toLowerCase();
          if (!hasOwn(state.builtin, low)) state.builtin[low] = t;
          state.tagGroup[t] = g.key;
        });
      });
      state.selected = state.selected.filter(function (t) { return isBuiltinTag(t); });
      try { if (typeof state.hooks.onCategoriesChange === 'function') state.hooks.onCategoriesChange(data); } catch (e) { /* noop */ }
      return data;
    }, function (err) {
      if (!o.silent || !state.data) {
        state.loadError = (err && err.message && err.message.indexOf('HTTP') < 0)
          ? String(err.message)
          : ((err && err.status) ? ('请求失败（HTTP ' + err.status + '）') : '网络连接失败');
      }
      throw err;
    }).then(function (data) {
      state.loading = false;
      state.loadingPromise = null;
      if (state.panelOpen) rerenderPanelUI();
      return data;
    }, function (err) {
      state.loading = false;
      state.loadingPromise = null;
      if (state.panelOpen) rerenderPanelUI();
      throw err;
    });
    state.loadingPromise = p;
    return p;
  }

  function refreshCategoriesSilently() {
    return loadCategories({ silent: true }).catch(function () { /* 保留旧数据 */ });
  }
  function retryCategories() {
    if (state.loading) return;
    loadCategories({ silent: false }).catch(function () { /* 面板内展示错误 */ });
  }

  /* ------------------------------------------------------------------ *
   * 网络与错误
   * ------------------------------------------------------------------ */
  function requestJSON(path, options) {
    var o = options || {};
    var init = { method: o.method || 'GET', headers: { 'Accept': 'application/json' }, cache: 'no-store' };
    if (o.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(o.body);
    }
    return fetch(path, init).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
        if (!res.ok) {
          var msg = data && typeof data === 'object' ? (data.message || data.error || data.detail) : '';
          if (msg && typeof msg === 'object') msg = '';
          if (!msg) {
            if (res.status === 503) msg = '服务暂时不可用（HTTP 503）';
            else if (res.status === 404) msg = '接口不存在（HTTP 404）';
            else msg = '请求失败（HTTP ' + res.status + '）';
          }
          var err = new Error(String(msg));
          err.status = res.status;
          err.code = data && data.error ? String(data.error) : '';
          err.payload = data;
          throw err;
        }
        if (data == null) throw new Error('服务返回了无法解析的数据');
        return data;
      });
    });
  }

  function errorMessage(err, fallback) {
    if (err && err.message) return String(err.message);
    return fallback || '网络请求失败';
  }

  function classifyErrorText(err, phase) {
    var status = err && err.status;
    var msg = err && err.message ? String(err.message) : '';
    if (status === 503) {
      if (msg && msg.indexOf('HTTP') < 0 && /DSH|dsh|未配置|不可用|暂不可用/.test(msg)) return ensureSentence(msg);
      return 'DSH 暂不可用（可能尚未配置）。请先配置 DSH 后重试。';
    }
    if (status === 409) return '已有 DSH 分类任务正在运行，请等待完成或先停止。';
    if (status === 404) return 'DSH 自动分类接口不可用（HTTP 404），请确认服务端已更新后重试。';
    if (status) {
      if (msg && msg.indexOf('HTTP') < 0) return ensureSentence(msg);
      return ensureSentence(phase === 'cancel' ? ('停止 DSH 分类失败（HTTP ' + status + '）') : ('启动 DSH 分类失败（HTTP ' + status + '）'));
    }
    if (/Failed to fetch|NetworkError|Load failed|network/i.test(msg)) {
      return '无法连接本地服务，请确认服务正在运行后重试。';
    }
    return ensureSentence(msg || (phase === 'cancel' ? '停止 DSH 分类失败，请稍后重试' : 'DSH 自动分类暂时失败，请稍后重试'));
  }

  /* ------------------------------------------------------------------ *
   * DSH 状态解析与渲染
   * ------------------------------------------------------------------ */
  function parseDsh(raw) {
    var s = (raw && typeof raw === 'object') ? raw : {};
    var stRaw = String(s.state || s.status || '').toLowerCase();
    var running;
    if (typeof s.running === 'boolean') running = s.running;
    else running = (stRaw === 'running' || stRaw === 'queued' || stRaw === 'starting' || stRaw === 'in_progress' || stRaw === 'cancelling');
    var results = Array.isArray(s.results) ? s.results : [];
    var processed = s.processed != null ? toCount(s.processed) : (s.done != null ? toCount(s.done) : (results.length || toCount(s.completed)));
    var total = s.total != null ? toCount(s.total) : (s.total_count != null ? toCount(s.total_count) : toCount(s.count));
    var failed;
    if (Array.isArray(s.failed)) failed = s.failed.length;
    else if (s.failed != null) failed = toCount(s.failed);
    else failed = results.filter(function (r) { return r && (r.ok === false || r.error); }).length;
    var skipped = Array.isArray(s.skipped) ? s.skipped.length : toCount(s.skipped);
    var current = '';
    var cur = s.current;
    if (typeof cur === 'string' || typeof cur === 'number') current = cleanText(cur);
    else if (cur && typeof cur === 'object') current = cleanText(cur.name || cur.title || cur.id || cur.artist_id || '');
    if (!current) current = cleanText(s.current_artist || s.current_name || '');
    var stateName = stRaw;
    if (!stateName) stateName = running ? 'running' : (s.error ? 'error' : (processed > 0 || total > 0 ? 'done' : 'idle'));
    var errText = cleanText(s.error || '');
    var message = cleanText(s.message || '');
    return {
      rawState: stateName,
      running: !!running,
      total: total,
      processed: processed,
      failed: failed,
      skipped: skipped,
      current: current,
      message: message,
      error: errText,
      mode: cleanText(s.mode || ''),
      started_at: s.started_at || '',
      finished_at: s.finished_at || '',
      results: results
    };
  }

  function dshStateName() {
    var d = state.dsh;
    if (d.running || d.phase === 'starting') return 'running';
    if (d.phase === 'error') return 'error';
    if (d.phase === 'done') return 'done';
    return 'idle';
  }
  function dshRunning() {
    var d = state.dsh;
    return !!(d.running || d.phase === 'starting');
  }
  function dshIsMissingMode() {
    var d = state.dsh;
    var m = String(d.mode || (d.snapshot && d.snapshot.mode) || (d.lastDone && d.lastDone.mode) || '');
    return m === 'missing_subtags';
  }

  function dshCountsHTML(st) {
    var html = '已处理 <b data-dsh-count="processed">' + fmtInt(st.processed) + '</b> / '
      + '<span data-dsh-count="total">' + fmtInt(st.total) + '</span>'
      + ' · 失败 <b data-dsh-count="failed">' + fmtInt(st.failed) + '</b>';
    if (st.skipped > 0) html += ' · 跳过 <b data-dsh-count="skipped">' + fmtInt(st.skipped) + '</b>';
    return html;
  }

  function dshStatusInnerHTML() {
    var d = state.dsh;
    var stateName = dshStateName();
    if (stateName === 'idle') return '';
    if (stateName === 'running') {
      var starting = d.phase === 'starting';
      var st = d.snapshot || { processed: 0, total: 0, failed: 0, skipped: 0, current: '' };
      var total = toCount(st.total), processed = toCount(st.processed);
      var pct = total > 0 ? Math.max(0, Math.min(100, Math.round(processed / total * 100))) : 0;
      var label = d.cancelRequested ? '正在停止…'
        : (starting ? (dshIsMissingMode() ? '正在启动 DSH 自动补标…' : '正在启动 DSH 分类…')
          : (dshIsMissingMode() ? 'DSH 自动补标中' : 'DSH 分类中'));
      var actions = '';
      if (!starting) {
        var stopLabel = (d.cancelBusy || d.cancelRequested) ? '停止中…' : '停止';
        var stopDisabled = !!(d.cancelBusy || d.cancelRequested);
        actions = '<div class="av-dsh-actions">'
          + '<button type="button" id="avDshClassifyCancelBtn" class="av-dsh-cancel" data-testid="dsh-classify-cancel" data-action="dsh-classify-cancel"'
          + (stopDisabled ? ' disabled aria-disabled="true"' : '') + '>' + esc(stopLabel) + '</button>'
          + '<span class="av-dsh-hint">关闭页面后重新打开可恢复进度</span>'
          + '</div>';
      }
      return '<div class="av-dsh-progress" role="progressbar" aria-label="DSH 分类进度" aria-valuemin="0" aria-valuemax="' + esc(total) + '" aria-valuenow="' + esc(processed) + '"><span style="width:' + pct + '%"></span></div>'
        + '<div class="av-dsh-line"><span class="dsh-status-text">' + esc(label) + '</span><span class="av-dsh-counts">' + dshCountsHTML(st) + '</span></div>'
        + '<div class="av-dsh-current">当前：<span data-dsh-count="current">' + esc(st.current || '—') + '</span></div>'
        + (d.transientError ? '<div class="av-dsh-transient" role="status">' + esc(d.transientError) + '</div>' : '')
        + actions;
    }
    if (stateName === 'error') {
      return '<div class="av-dsh-error" data-testid="dsh-classify-error" role="alert">' + esc(d.error || 'DSH 自动分类失败，请稍后重试。') + '</div>'
        + '<div class="av-dsh-error-hint">可点击上方按钮重试，或刷新页面恢复任务进度。</div>';
    }
    // done
    var done = d.lastDone || { processed: 0, total: 0, failed: 0, skipped: 0, cancelled: false, message: '' };
    var doneLabel = done.cancelled ? '已停止' : (dshIsMissingMode() ? '补标完成' : '分类完成');
    var doneMsg = done.message && !done.cancelled ? '<div class="av-dsh-done-msg">' + esc(done.message) + '</div>' : '';
    return '<div class="av-dsh-done' + (done.cancelled ? ' is-cancelled' : '') + '" data-testid="dsh-classify-done">'
      + '<div class="av-dsh-line"><span class="dsh-status-text">' + doneLabel + '</span><span class="av-dsh-counts">' + dshCountsHTML(done) + '</span></div>'
      + '<div class="av-dsh-current is-empty">当前：<span data-dsh-count="current">—</span></div>'
      + doneMsg
      + '</div>';
  }

  function dshAreaHTML() {
    var d = state.dsh;
    var data = state.data;
    var active = dshRunning() || !!d.cancelBusy;
    var stateName = dshStateName();
    var label;
    if (d.phase === 'starting') label = '正在启动 DSH 分类…';
    else if (d.running) label = dshIsMissingMode() ? 'DSH 自动补标中…' : 'DSH 分类中…';
    else if (!data) label = '用 DSH 自动分类未分类画师（—）';
    else label = '用 DSH 自动分类未分类画师（' + fmtInt(data.unclassified) + '）';
    var dshBusyNow = !!(d.running || d.phase === 'starting' || d.cancelBusy);
    var disabled = !!(dshBusyNow || !data || (data && data.unclassified <= 0));
    var btnTitle = '';
    if (d.running || d.phase === 'starting') btnTitle = 'DSH 正在分类未分类画师，请稍候';
    else if (!data) btnTitle = '分类数据尚未加载完成';
    else if (data.unclassified <= 0) btnTitle = '当前没有未分类画师';
    else btnTitle = '调用 DSH 为 ' + data.unclassified + ' 位未分类画师自动分类并写入二级分类';

    /* 补标候选数只认后端 missing_subtags（=插画师且无 sub_tags），
       不使用 no_subtags（全 curated 口径），也不以主流程完成为前置条件。 */
    var missingCount = data ? toCount(data.missing_subtags) : 0;
    var missingHtml = '';
    if (data && missingCount > 0) {
      var missDisabled = !!(dshBusyNow || !data || missingCount <= 0);
      var missTitle = dshBusyNow ? 'DSH 任务运行中，请稍候'
        : ('调用 DSH 为 ' + missingCount + ' 位尚无二级分类的插画师自动补标次分类（仅写 sub_tags，不改主标签）');
      missingHtml = '<button type="button" id="avDshClassifyMissingBtn" class="av-dsh-missing-btn" data-testid="dsh-classify-missing-btn" data-action="dsh-classify-missing" aria-describedby="avDshClassifyStatus"'
        + (missDisabled ? ' disabled aria-disabled="true"' : '') + ' title="' + attr(missTitle) + '">自动补标次分类（' + fmtInt(missingCount) + '）</button>';
    }
    var statusInner = dshStatusInnerHTML();
    var statusHidden = stateName === 'idle';
    return '<div class="av-dsh" id="avDshBox" data-testid="dsh-classify-box">'
      + '<button type="button" id="avDshClassifyBtn" class="av-dsh-btn' + (dshRunning() ? ' is-running' : '') + '" data-testid="dsh-classify-btn" data-action="dsh-classify-run" aria-describedby="avDshClassifyStatus"'
      + (disabled ? ' disabled aria-disabled="true"' : '') + ' title="' + attr(btnTitle) + '">' + esc(label) + '</button>'
      + missingHtml
      + '<div id="avDshClassifyStatus" class="av-dsh-status" data-testid="dsh-classify-status" role="status" aria-live="polite" data-state="' + stateName + '"' + (statusHidden ? ' hidden' : '') + '>' + statusInner + '</div>'
      + '<p class="av-dsh-note">自动分类仅处理「未分类」画师；自动补标仅处理尚无次分类的插画师，不改主标签。</p>'
      + '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 左栏子面板
   * ------------------------------------------------------------------ */
  function railChipHTML(tag, groupKey) {
    var selected = state.selected.indexOf(tag) >= 0;
    var count = countOf(tag);
    var title = tag + ' · ' + count + ' 位画师' + (selected ? '（已选，点击取消）' : '（点击选择）');
    return '<button type="button" class="av-subchip' + (selected ? ' is-active' : '') + '" data-action="toggle-subtag" data-subtag="' + attr(tag) + '" data-subgroup="' + attr(groupKey) + '" aria-pressed="' + (selected ? 'true' : 'false') + '" title="' + attr(title) + '">'
      + '<span class="av-subchip-name">' + esc(tag) + '</span>'
      + '<span class="av-subchip-count" aria-label="' + attr(count + ' 位画师') + '">' + fmtInt(count) + '</span>'
      + '</button>';
  }

  function railPanelHTML() {
    var data = state.data;
    var head = '<div class="av-subpanel-head"><span class="av-subpanel-title" id="artistSubpanelTitle">插画师细分</span>'
      + '<button type="button" class="av-subpanel-clear" data-action="clear-subtags" data-testid="subtags-clear" aria-label="清除已选二级分类"'
      + (state.selected.length ? '' : ' disabled') + '>清除细分</button></div>';
    var body = '';
    if (!data) {
      if (state.loadError) {
        body = '<div class="av-subpanel-error" data-testid="subcats-error" role="alert">分类数据加载失败：' + esc(state.loadError)
          + ' <button type="button" class="av-subpanel-retry" data-action="subcats-reload">重试</button></div>';
      } else {
        body = '<div class="av-subpanel-loading" data-testid="subcats-loading"><span class="av-spinner" aria-hidden="true"></span><span>正在加载二级分类…</span></div>';
      }
    } else if (!data.groups.length) {
      body = '<div class="av-subpanel-loading">暂无可用的二级分类。</div>';
    } else {
      body = data.groups.map(function (g) {
        return '<section class="av-subgroup" data-group="' + attr(g.key) + '" aria-label="' + attr(g.label) + '">'
          + '<div class="av-subgroup-head"><span class="av-subgroup-title">' + esc(g.label) + '</span></div>'
          + '<div class="av-subgroup-chips" role="group" aria-label="' + attr(g.label + '（可多选，任一命中即显示）') + '">'
          + g.items.map(function (t) { return railChipHTML(t, g.key); }).join('')
          + '</div></section>';
      }).join('');
      /* 自定义二级分类：仅当有画师实际使用过（API custom_items 非空）时，在左栏面板末尾展示，
       * 让用户也能按自定义标签筛选；名称由 railChipHTML 统一 esc/attr 转义。 */
      if (data.custom_items && data.custom_items.length) {
        body += '<section class="av-subgroup" data-group="custom" aria-label="自定义">'
          + '<div class="av-subgroup-head"><span class="av-subgroup-title">自定义</span></div>'
          + '<div class="av-subgroup-chips" data-testid="subtag-chips-custom" role="group" aria-label="自定义（可多选，任一命中即显示）">'
          + data.custom_items.map(function (t) { return railChipHTML(t, 'custom'); }).join('')
          + '</div></section>';
      }
    }
    return '<div class="av-subpanel" id="artistSubpanel" data-testid="artist-subpanel" role="region" aria-labelledby="artistSubpanelTitle">'
      + head + body + dshAreaHTML() + '</div>';
  }

  function updateDshDom() {
    var box = document.getElementById('avDshBox');
    if (!box) return;
    var active = document.activeElement;
    var focusId = '';
    if (active && box.contains(active) && active.id) focusId = active.id;
    var wrap = document.createElement('div');
    wrap.innerHTML = dshAreaHTML();
    var fresh = wrap.firstElementChild;
    if (!fresh) return;
    box.replaceWith(fresh);
    if (focusId) {
      var ne = fresh.querySelector('#' + cssEsc(focusId));
      if (!ne || ne.disabled) ne = fresh.querySelector('#avDshClassifyCancelBtn:not([disabled]), #avDshClassifyBtn:not([disabled])');
      if (ne && !ne.disabled) { try { ne.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
    }
  }

  function rerenderPanelUI() {
    var old = document.getElementById('artistSubpanel');
    if (!old) return;
    var active = document.activeElement;
    var focusSel = '';
    var hadFocus = !!(active && old.contains(active));
    var focusedDsh = false;
    if (hadFocus) {
      if (active.id) {
        focusSel = '#' + cssEsc(active.id);
        focusedDsh = active.id.indexOf('avDsh') === 0;
      } else if (active.getAttribute && active.getAttribute('data-action')) {
        var a = active.getAttribute('data-action');
        var t = active.getAttribute('data-subtag');
        focusSel = '[data-action="' + cssEsc(a) + '"]' + (t ? '[data-subtag="' + cssEsc(t) + '"]' : '');
      }
    }
    old.outerHTML = railPanelHTML();
    if (!hadFocus || !focusSel) return;
    var fresh = document.getElementById('artistSubpanel');
    if (!fresh) return;
    var ne = null;
    try { ne = fresh.querySelector(focusSel); } catch (e) { ne = null; }
    if (!ne || ne.disabled) {
      if (focusedDsh) ne = fresh.querySelector('#avDshClassifyCancelBtn:not([disabled]), #avDshClassifyBtn:not([disabled])');
      else ne = fresh.querySelector('.av-subchip:not([disabled]), #avDshClassifyBtn:not([disabled])');
    }
    if (ne && !ne.disabled) { try { ne.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  /* ------------------------------------------------------------------ *
   * 结果栏摘要 / 卡片徽标 / 抽屉展示与编辑
   * ------------------------------------------------------------------ */
  function activeSummaryHTML() {
    if (!state.selected.length) return '';
    var chips = state.selected.map(function (t) {
      return '<button type="button" class="av-active-subtag" data-action="toggle-subtag" data-subtag="' + attr(t) + '" aria-label="' + attr('移除二级分类：' + t) + '" title="' + attr('点击移除「' + t + '」') + '">'
        + '<span class="av-active-subtag-text">' + esc(t) + '</span><span class="av-active-subtag-x" aria-hidden="true">×</span></button>';
    }).join('');
    return '<div class="av-active-subtags" data-testid="active-subtags" role="group" aria-label="已选二级分类">'
      + '<span class="av-active-subtags-label">二级分类</span>' + chips
      + '<button type="button" class="av-active-subtags-clear" data-action="clear-subtags" data-testid="active-subtags-clear">清除细分</button></div>';
  }

  function cardSubtagsHTML(artist) {
    var tags = normalizeSubTags(artist && artist.sub_tags);
    if (!tags.length) return '';
    return '<div class="artist-subtags" data-testid="artist-subtags" aria-label="二级分类">'
      + tags.map(function (t) {
        return '<span class="artist-subtag' + (isBuiltinTag(t) ? '' : ' is-custom') + '" data-subtag="' + attr(t) + '" title="' + attr('二级分类：' + t) + '">' + esc(t) + '</span>';
      }).join('')
      + '</div>';
  }

  function drawerChipHTML(tag, groupKey, selectedList) {
    var selected = selectedList.indexOf(tag) >= 0;
    var count = countOf(tag);
    var title = tag + (count > 0 ? ' · ' + count + ' 位画师' : '') + (selected ? '（已选，点击取消）' : '（点击选择）');
    return '<button type="button" class="av-subchip' + (selected ? ' is-active' : '') + '" data-action="drawer-toggle-subtag" data-subtag="' + attr(tag) + '" data-subgroup="' + attr(groupKey) + '" aria-pressed="' + (selected ? 'true' : 'false') + '" title="' + attr(title) + '">'
      + '<span class="av-subchip-name">' + esc(tag) + '</span>'
      + (count > 0 ? '<span class="av-subchip-count">' + fmtInt(count) + '</span>' : '')
      + '</button>';
  }

  function isIllustratorMain(mainTag) {
    var m = cleanText(mainTag == null ? '' : mainTag);
    return m === '' || m === '插画师';
  }

  function drawerEditorFieldHTML(draft, errors) {
    var d = draft && typeof draft === 'object' ? draft : {};
    var errs = errors && typeof errors === 'object' ? errors : {};
    var sel = normalizeSubTags(d.sub_tags);
    var data = state.data;
    var groups = data && Array.isArray(data.groups) ? data.groups : [];
    var mainTag = d.main_tag != null ? d.main_tag : (d.category != null ? d.category : '插画师');
    var illustrator = isIllustratorMain(mainTag);
    var errText = errs.sub_tags ? String(errs.sub_tags) : '';
    var groupsHtml = groups.map(function (g) {
      return '<div class="av-dr-group" data-group="' + attr(g.key) + '">'
        + '<div class="av-dr-group-title">' + esc(g.label) + '</div>'
        + '<div class="av-dr-group-chips" role="group" aria-label="' + attr(g.label + '（可多选，最多 ' + MAX_SUB_TAGS + ' 个）') + '">'
        + g.items.map(function (t) { return drawerChipHTML(t, g.key, sel); }).join('')
        + '</div></div>';
    }).join('');
    if (!data) {
      groupsHtml = '<div class="av-dr-subtags-hint-inline">' + (state.loadError ? ('分类数据加载失败：' + esc(state.loadError)) : '正在加载分类数据…') + '</div>';
    }
    var customSelected = sel.filter(function (t) { return !isBuiltinTag(t); });
    var customHtml = '';
    if (customSelected.length) {
      customHtml = '<div class="av-dr-group" data-group="custom"><div class="av-dr-group-title">自定义</div><div class="av-dr-group-chips" role="group" aria-label="自定义二级分类">'
        + customSelected.map(function (t) { return drawerChipHTML(t, 'custom', sel); }).join('')
        + '</div></div>';
    }
    var hint = illustrator ? '' : '<p class="av-dr-hint" data-testid="drawer-subtags-hint">当前主标签不是插画师：二级分类仍会保存，但左栏「插画师」二级分类筛选不会纳入该画师。</p>';
    return '<div class="dr-field av-dr-subtags' + (errText ? ' has-error' : '') + '" data-drawer-subtags data-testid="drawer-subtags">'
      + '<div class="av-dr-subtags-head"><span class="dr-field-label">内容分类 / 画风</span>'
      + '<span class="av-dr-subtag-count" data-subtag-count aria-live="polite">已选 ' + sel.length + ' / ' + MAX_SUB_TAGS + '</span>'
      + '<span class="av-dr-subtags-hint-inline" id="drawerSubtagsHelp">可多选；与上方「细分风格标签」相互独立，保存后写入二级分类。</span></div>'
      + groupsHtml + customHtml
      + '<div class="av-dr-error" id="drawerSubtagsError" role="alert"' + (errText ? '' : ' hidden') + '>' + esc(errText) + '</div>'
      + hint
      + '<div class="av-dr-custom-row">'
      + '<label class="sr-only" for="drawerSubtagCustomInput">添加自定义二级分类</label>'
      + '<input id="drawerSubtagCustomInput" type="text" maxlength="' + MAX_SUB_TAG_LEN + '" placeholder="输入自定义次分类，回车添加" data-drawer-subtag-input autocomplete="off" spellcheck="false" aria-describedby="drawerSubtagsHelp">'
      + '<button type="button" class="av-dr-custom-add" data-action="drawer-add-subtag-custom" data-testid="drawer-subtag-add">添加</button>'
      + '</div>'
      + '<div class="av-dr-custom-meta">自定义标签 ' + MAX_SUB_TAG_LEN + ' 字以内；最多选择 ' + MAX_SUB_TAGS + ' 个二级分类。点击选中项即可取消。</div>'
      + '</div>';
  }

  function drawerViewRowsHTML(artist) {
    var a = artist && typeof artist === 'object' ? artist : {};
    var sel = normalizeSubTags(a.sub_tags);
    var illustrator = isIllustratorMain(a.main_tag != null ? a.main_tag : a.category);
    var groups = state.data && Array.isArray(state.data.groups) ? state.data.groups : [];
    var knownGroup = {};
    groups.forEach(function (g) { g.items.forEach(function (t) { knownGroup[t] = g; }); });
    var subject = [], style = [], custom = [];
    sel.forEach(function (t) {
      var g = knownGroup[t];
      if (!g) custom.push(t);
      else if (g.key === 'style') style.push(t);
      else if (g.key === 'subject') subject.push(t);
      else if (state.tagGroup[t] === 'style') style.push(t);
      else subject.push(t);
    });
    function row(label, list, customRow) {
      var chips = list.length
        ? list.map(function (t) { return '<span class="av-view-subtag' + (customRow ? ' is-custom' : '') + '" data-subtag="' + attr(t) + '">' + esc(t) + '</span>'; }).join('')
        : '<span class="av-view-empty">—</span>';
      return '<div class="av-dr-view-row"><span class="av-dr-view-label">' + esc(label) + '</span><div class="av-dr-view-val">' + chips + '</div></div>';
    }
    var subjects = subject.length ? subject : sel.filter(function (t) { return knownGroup[t] && knownGroup[t].key !== 'style' && knownGroup[t].key !== 'subject'; });
    var html = row('内容题材', subjects, false) + row('画风', style, false);
    if (custom.length) html += row('自定义', custom, true);
    if (!illustrator) html += '<p class="av-dr-hint" data-testid="drawer-subtags-hint">当前主标签不是插画师：以上为已保存的二级分类，左栏「插画师」二级分类筛选不会纳入该画师。</p>';
    return '<div class="av-dr-view" data-testid="drawer-subtags-view">' + html + '</div>';
  }

  /* ------------------------------------------------------------------ *
   * 选择状态
   * ------------------------------------------------------------------ */
  function handleMainClick(prev, next) {
    var p = String(prev == null ? '' : prev);
    var n = String(next == null ? '' : next);
    if (n === '插画师') {
      if (p === '插画师') state.panelOpen = !state.panelOpen;
      else { state.panelOpen = true; state.selected = []; }
    } else {
      state.panelOpen = false;
      state.selected = [];
    }
  }
  function resetForFilters() {
    state.panelOpen = false;
    state.selected = [];
  }
  function toggleSubtag(tag) {
    var t = canonicalTag(tag);
    if (!t) return false;
    var idx = state.selected.indexOf(t);
    if (idx >= 0) {
      state.selected.splice(idx, 1);
      return true;
    }
    if (state.selected.length >= MAX_SUB_TAGS) {
      toast('最多选择 ' + MAX_SUB_TAGS + ' 个二级分类，请先取消一个已选项', 'info');
      return false;
    }
    state.selected.push(t);
    return true;
  }
  function clearSelected() {
    state.selected = [];
  }
  function hasSelection() { return state.selected.length > 0; }
  function matchesArtist(artist) {
    if (!state.selected.length) return true;
    var tags = normalizeSubTags(artist && artist.sub_tags);
    if (!tags.length) return false;
    for (var i = 0; i < tags.length; i++) {
      if (state.selected.indexOf(tags[i]) >= 0) return true;
    }
    return false;
  }
  function noteParts() {
    if (!state.selected.length) return [];
    return ['二级分类：' + state.selected.join('、')];
  }
  function layoutClass() { return state.panelOpen ? ' has-subpanel' : ''; }

  function tryFocus(el) {
    if (!el || el.disabled) return false;
    try { el.focus({ preventScroll: true }); return true; } catch (e) { return false; }
  }
  function focusRailItem(value) {
    var v = String(value == null ? '全部' : value);
    var el = document.querySelector('.av-rail-list [data-action="set-artist-main"][data-value="' + cssEsc(v) + '"]');
    tryFocus(el);
  }
  function focusAfterToggle(tag) {
    var chip = null;
    try { chip = document.querySelector('#artistSubpanel .av-subchip[data-subtag="' + cssEsc(tag) + '"]'); } catch (e) { chip = null; }
    if (tryFocus(chip)) return;
    var first = document.querySelector('.av-active-subtags .av-active-subtag');
    if (tryFocus(first)) return;
    focusRailItem('插画师');
  }
  function focusAfterClear() {
    var chip = document.querySelector('#artistSubpanel .av-subchip');
    if (tryFocus(chip)) return;
    focusRailItem('插画师');
  }

  /* ------------------------------------------------------------------ *
   * DSH 运行 / 轮询 / 取消 / 恢复
   * ------------------------------------------------------------------ */
  function stopPolling() {
    var d = state.dsh;
    d.token = (d.token || 0) + 1;
    if (d.timer) { clearTimeout(d.timer); d.timer = null; }
  }
  function schedulePoll(delay) {
    var d = state.dsh;
    if (d.timer) { clearTimeout(d.timer); d.timer = null; }
    var token = d.token;
    d.timer = setTimeout(function () {
      d.timer = null;
      pollOnce(token);
    }, delay == null ? POLL_MS : delay);
  }

  async function pollOnce(token) {
    var d = state.dsh;
    if (d.token !== token || !d.running) return;
    try {
      var raw = await requestJSON('/api/classify/status');
      if (d.token !== token) return;
      d.pollErrors = 0;
      d.transientError = '';
      d.lastStatus = raw;
      var st = parseDsh(raw);
      d.snapshot = st;
      if (st.mode) d.mode = st.mode;
      if (st.running) {
        d.running = true;
        d.phase = d.phase === 'starting' ? 'running' : (d.phase === 'running' ? 'running' : 'running');
        d.lastRunningSeen = true;
        updateDshDom();
        schedulePoll(POLL_MS);
        return;
      }
      finishRun(st);
    } catch (err) {
      if (d.token !== token) return;
      d.pollErrors = (d.pollErrors || 0) + 1;
      if (d.pollErrors >= MAX_REFRESH_POLL_ERRORS) {
        d.running = false;
        d.phase = 'error';
        d.transientError = '';
        d.error = '获取 DSH 分类进度失败：' + ensureSentence(classifyErrorText(err, 'poll')) + '可点击重试，或刷新页面恢复任务进度。';
        stopPolling();
        rerenderPanelUI();
        toast('获取 DSH 分类进度失败，已停止自动刷新；任务可能仍在后台运行。', 'error');
      } else {
        d.transientError = '状态查询暂时失败，正在重试…';
        updateDshDom();
        schedulePoll(1200);
      }
    }
  }

  async function refreshAfterRun() {
    try { await loadCategories({ silent: true }); } catch (e) { /* 保留旧 data，等待用户刷新 */ }
    try {
      var fn = state.hooks && state.hooks.refreshAfterClassify;
      if (typeof fn === 'function') await fn();
    } catch (e) { /* 不阻塞状态展示 */ }
    rerenderPanelUI();
  }

  function finishRun(rawState) {
    var d = state.dsh;
    var st = rawState || {};
    stopPolling();
    d.running = false;
    d.cancelBusy = false;
    d.transientError = '';
    d.lastStatus = st;
    d.snapshot = st;
    var total = toCount(st.total), processed = toCount(st.processed), failed = toCount(st.failed), skipped = toCount(st.skipped);
    var stName = String(st.rawState || st.state || '').toLowerCase();
    if (st.mode) d.mode = st.mode;
    var isMissing = dshIsMissingMode();
    var cancelled = !!(d.cancelRequested || stName === 'cancelled' || stName === 'canceled' || stName === 'cancelling');
    var errMsg = '';
    if (stName === 'error' || stName === 'failed') errMsg = st.error || st.message || 'DSH 自动分类执行失败，请稍后重试。';
    if (errMsg) {
      d.phase = 'error';
      d.error = ensureSentence(errMsg);
      d.cancelRequested = false;
      rerenderPanelUI();
      toast('DSH ' + (isMissing ? '自动补标' : '自动分类') + '失败：' + d.error, 'error');
      refreshAfterRun();
      return;
    }
    if (stName === 'idle' && processed === 0 && total === 0) {
      d.phase = 'idle';
      d.error = '';
      d.cancelRequested = false;
      d.lastDone = null;
      rerenderPanelUI();
      return;
    }
    d.phase = 'done';
    d.error = '';
    d.cancelRequested = false;
    d.lastDone = {
      state: stName || 'done',
      processed: processed,
      total: total,
      failed: failed,
      skipped: skipped,
      cancelled: cancelled,
      message: st.message || ''
    };
    rerenderPanelUI();
    var msg;
    if (cancelled) {
      msg = 'DSH ' + (isMissing ? '自动补标' : '分类') + '已停止：已处理 ' + fmtInt(processed) + ' / ' + fmtInt(total) + ' 位画师';
    } else if (failed > 0) {
      msg = 'DSH ' + (isMissing ? '自动补标' : '自动分类') + '完成：已处理 ' + fmtInt(processed) + ' / ' + fmtInt(total) + ' 位，失败 ' + fmtInt(failed) + ' 位';
    } else {
      msg = 'DSH ' + (isMissing ? '自动补标' : '自动分类') + '完成：已处理 ' + fmtInt(processed) + ' 位画师';
    }
    toast(msg, cancelled ? 'info' : (failed > 0 ? 'error' : 'ok'));
    refreshAfterRun();
  }

  async function dshRun(mode) {
    var d = state.dsh;
    var m = mode === 'missing_subtags' ? 'missing_subtags' : 'unclassified';
    if (d.running || d.phase === 'starting' || d.cancelBusy) return false;
    var data = state.data;
    if (!data) {
      if (!state.loading) retryCategories();
      toast('分类数据尚未加载，请稍后重试', 'info');
      return false;
    }
    if (m === 'unclassified' && data.unclassified <= 0) {
      toast('没有未分类画师，无需运行 DSH 分类', 'info');
      return false;
    }
    if (m === 'missing_subtags' && toCount(data.missing_subtags) <= 0) {
      toast('没有需要补标次分类的插画师', 'info');
      return false;
    }
    stopPolling();
    d.mode = m;
    d.phase = 'starting';
    d.running = false;
    d.error = '';
    d.cancelRequested = false;
    d.cancelBusy = false;
    d.transientError = '';
    d.pollErrors = 0;
    d.lastDone = null;
    d.snapshot = null;
    d.lastStatus = null;
    d.lastRunningSeen = false;
    updateDshDom();
    try {
      var raw = await requestJSON('/api/classify/run', { method: 'POST', body: { mode: m } });
      d.lastStatus = raw;
      var st = parseDsh(raw);
      d.snapshot = st;
      if (st.mode) d.mode = st.mode;
      if (st.running || st.state === 'running' || st.state === 'queued' || st.state === 'starting') {
        d.running = true;
        d.phase = 'running';
        d.lastRunningSeen = true;
        updateDshDom();
        schedulePoll(POLL_MS);
        return true;
      }
      finishRun(st);
      return true;
    } catch (err) {
      if (err && err.status === 409) {
        d.running = true;
        d.phase = 'running';
        d.lastRunningSeen = true;
        d.lastStatus = err.payload || null;
        d.snapshot = parseDsh(err.payload || {});
        d.snapshot.running = true;
        rerenderPanelUI();
        toast('已有 DSH 分类任务在运行，已恢复进度显示', 'info');
        schedulePoll(120);
        return true;
      }
      d.running = false;
      d.phase = 'error';
      d.error = classifyErrorText(err, 'run');
      rerenderPanelUI();
      toast(d.error, 'error');
      return false;
    }
  }

  async function dshCancel() {
    var d = state.dsh;
    if (!d.running || d.cancelBusy || d.cancelRequested) return false;
    d.cancelBusy = true;
    updateDshDom();
    try {
      var raw = await requestJSON('/api/classify/cancel', { method: 'POST', body: {} });
      d.cancelBusy = false;
      d.cancelRequested = true;
      d.lastStatus = raw;
      var st = parseDsh(raw);
      d.snapshot = st;
      if (st.running) {
        d.running = true;
        d.phase = 'running';
        updateDshDom();
        schedulePoll(POLL_MS);
      } else {
        finishRun(st);
      }
      return true;
    } catch (err) {
      d.cancelBusy = false;
      updateDshDom();
      toast('停止 DSH 分类失败：' + ensureSentence(classifyErrorText(err, 'cancel')), 'error');
      return false;
    }
  }

  async function resumeDshFromServer() {
    try {
      var raw = await requestJSON('/api/classify/status');
      var st = parseDsh(raw);
      var d = state.dsh;
      if (!st.running) return;
      if (d.running || d.phase === 'starting' || d.phase === 'done') return;
      stopPolling();
      d.running = true;
      d.phase = 'running';
      d.lastStatus = raw;
      d.snapshot = st;
      if (st.mode) d.mode = st.mode;
      d.cancelRequested = false;
      d.cancelBusy = false;
      d.pollErrors = 0;
      d.transientError = '';
      d.error = '';
      d.lastRunningSeen = true;
      rerenderPanelUI();
      schedulePoll(POLL_MS);
    } catch (e) { /* 未配置/不可用时保持空闲，用户点击按钮时再显示错误 */ }
  }

  /* ------------------------------------------------------------------ *
   * 初始化与对外接口
   * ------------------------------------------------------------------ */
  function init(hooksArg) {
    state.hooks = Object.assign({}, state.hooks, hooksArg || {});
    if (state.inited) return;
    state.inited = true;
    loadCategories({ silent: false }).catch(function () { /* 面板内展示，重试按钮重拉 */ });
    resumeDshFromServer();
  }

  function getState() {
    var d = state.dsh;
    return {
      inited: state.inited,
      loaded: state.loaded,
      loading: state.loading,
      loadError: state.loadError,
      data: state.data,
      panelOpen: state.panelOpen,
      selected: state.selected.slice(),
      dsh: {
        phase: d.phase,
        running: d.running,
        mode: d.mode,
        error: d.error,
        transientError: d.transientError,
        cancelBusy: d.cancelBusy,
        cancelRequested: d.cancelRequested,
        pollErrors: d.pollErrors,
        snapshot: d.snapshot,
        lastDone: d.lastDone
      }
    };
  }

  window.Subcats = {
    MAX_SUB_TAGS: MAX_SUB_TAGS,
    MAX_SUB_TAG_LEN: MAX_SUB_TAG_LEN,
    init: init,
    getState: getState,
    normalizeSubTags: normalizeSubTags,
    canonicalTag: canonicalTag,
    isBuiltinTag: isBuiltinTag,
    cleanCustomTag: function (raw) {
      var text = canonicalTag(raw);
      if (!text) return { ok: false, message: '请输入自定义二级分类名称' };
      if (text.length > MAX_SUB_TAG_LEN) return { ok: false, message: '自定义二级分类最多 ' + MAX_SUB_TAG_LEN + ' 个字符' };
      return { ok: true, value: text };
    },
    railPanelHTML: railPanelHTML,
    handleMainClick: handleMainClick,
    layoutClass: layoutClass,
    hasSelection: hasSelection,
    matchesArtist: matchesArtist,
    noteParts: noteParts,
    activeSummaryHTML: activeSummaryHTML,
    cardSubtagsHTML: cardSubtagsHTML,
    drawerEditorFieldHTML: drawerEditorFieldHTML,
    drawerViewRowsHTML: drawerViewRowsHTML,
    toggleSubtag: toggleSubtag,
    clearSelected: clearSelected,
    resetForFilters: resetForFilters,
    retryCategories: retryCategories,
    refreshCategoriesSilently: refreshCategoriesSilently,
    focusRailItem: focusRailItem,
    focusAfterToggle: focusAfterToggle,
    focusAfterClear: focusAfterClear,
    dshRun: dshRun,
    dshCancel: dshCancel,
    refreshAfterRun: refreshAfterRun
  };
})();
