/* ==========================================================================
   画师收集器 — following.js
   软件内「关注列表」（#/following）：收件箱渲染、平台筛选、加入档案、
   更新预览图（4 位/批、进度、取消）、移除记录与 XHS 只读提示。
   后端契约：docs/following-extension-spec.md 第 3 节。
   作为独立 IIFE 运行（非 ES module），只暴露 window.FollowingUI；
   业务回调（打开档案抽屉 / 刷新馆藏 / toast）由 app.js 在 mount 时注入。
   ========================================================================== */
(function () {
  'use strict';

  var API_BASE = '/api/following';
  var REFRESH_BATCH = 4;   // 契约：refresh 每请求 1–8 条；产品要求 4 条/批
  var IMPORT_BATCH = 40;   // 契约：import 每请求 ≤80 条；40 条/批留余量
  var EXTENSION_PATH = 'G:\\画师收集器\\extension';
  var XHS_NOTE = '小红书不自动抓取作品，封面使用采集到的头像。';
  var PLATFORM_ORDER = ['pixiv', 'twitter', 'bilibili', 'weibo', 'artstation', 'mihuashi', 'xiaohongshu'];
  var PLATFORM_LABELS = {
    pixiv: 'Pixiv', twitter: 'Twitter/X', bilibili: 'Bilibili', xiaohongshu: '小红书',
    weibo: '微博', artstation: 'ArtStation', mihuashi: '米画师'
  };

  var ICONS = {
    bookmark: '<path d="M19 21 12 16l-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    refresh: '<path d="M21 12a9 9 0 0 1-9 9 9 9 0 0 1-8.5-6"/><path d="M3 12a9 9 0 0 1 9-9 9 9 0 0 1 8.5 6"/><path d="M3 3v6h6"/><path d="M21 21v-6h-6"/>',
    'user-plus': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6"/><path d="M22 11h-6"/>',
    user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    'alert-triangle': '<path d="M10.3 3.8 2.2 18a2 2 0 0 0 1.8 3h16a2 2 0 0 0 1.8-3L13.7 3.8a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    'alert-circle': '<circle cx="12" cy="12" r="9"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    'folder-open': '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v1H3z"/><path d="M3 10h18l-2 8H3z"/>',
    trash: '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    filter: '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    layers: '<path d="m12 2 10 5-10 5L2 7l10-5z"/><path d="m2 12 10 5 10-5"/><path d="m2 17 10 5 10-5"/>',
    'arrow-right': '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
    'x-circle': '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6"/><path d="m15 9-6 6"/>',
    'check-circle': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    check: '<path d="m5 12 5 5L20 7"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    sliders: '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/><path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/><path d="M1 14h6"/><path d="M9 8h6"/><path d="M17 16h6"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    'rotate-ccw': '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    sparkles: '<path d="m12 3 1.9 5.6L19.5 10l-5.6 1.4L12 17l-1.9-5.6L4.5 10l5.6-1.4L12 3z"/><path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
    'external-link': '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
  };

  /* ------------------------------------------------------------------------
     小工具
     ------------------------------------------------------------------------ */
  function icon(name, cls) {
    var body = ICONS[name] || ICONS.info;
    return '<svg class="icon' + (cls ? ' ' + cls : '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }
  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function attr(v) { return esc(v); }
  function str(v) { return v == null ? '' : String(v); }
  function toInt(v, fallback) {
    var n = parseInt(v, 10);
    return isFinite(n) && !isNaN(n) ? n : (fallback == null ? 0 : fallback);
  }
  function initialOf(name) {
    var chars;
    try { chars = Array.from(String(name == null ? '' : name).trim()); } catch (e) { chars = String(name || '').trim().split(''); }
    var ch = chars.length ? chars[0] : '?';
    if (/[a-z]/.test(ch)) ch = ch.toUpperCase();
    return ch || '?';
  }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function fmtDate(value) {
    var raw = str(value).trim();
    if (!raw) return '';
    var m = raw.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
    if (m) return m[1] + '-' + m[2] + '-' + m[3] + ' ' + m[4] + ':' + m[5];
    var d = new Date(raw);
    if (!isNaN(d.getTime())) {
      return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    }
    return raw.slice(0, 16);
  }
  function sourceLabel(url) {
    var raw = str(url).trim();
    if (!raw) return '';
    try {
      var u = new URL(raw);
      var host = u.hostname.replace(/^www\./i, '');
      var path = u.pathname === '/' ? '' : u.pathname;
      return (host + path).replace(/\/$/, '');
    } catch (e) { return raw; }
  }
  function mediaUrl(ref) {
    var text = str(ref).trim();
    if (!text) return '';
    if (/^(https?:|data:|blob:|\/)/i.test(text)) return text;
    return '/media/' + text.replace(/^\/+/, '');
  }
  function avatarSrcOf(e) {
    if (e.avatar) return mediaUrl(e.avatar);
    var u = str(e.avatar_url).trim();
    if (/^(https?:\/\/|data:image\/)/i.test(u)) return u;
    return '';
  }
  function platformLabelOf(e) { return e.platform_label || PLATFORM_LABELS[e.platform] || e.platform || '其他平台'; }
  function isSupported(e) { return e.preview_supported !== false && e.platform !== 'xiaohongshu'; }

  /* ------------------------------------------------------------------------
     状态（模块级，跨视图重挂载保持；轮询/刷新导致的重渲染不丢筛选与进度）
     ------------------------------------------------------------------------ */
  var state = {
    loaded: false, loading: false, attempted: false, error: '', refreshing: false,
    syncing: null, seq: 0, lastFetchAt: 0,
    data: null, filter: 'all',
    rowBusy: {}, rowErrors: {}, failedAvatars: {},
    batch: null, enterDirty: false, lastDismissedAt: 0
  };
  var hostRoot = null;
  var hooks = {};

  /* ------------------------------------------------------------------------
     数据归一化（严格跟随 docs/following-extension-spec.md 3.2 字段）
     ------------------------------------------------------------------------ */
  function normalizeEntry(raw) {
    if (!raw || typeof raw !== 'object') return null;
    var platform = str(raw.platform).trim() || 'unknown';
    var id = str(raw.id).trim();
    if (!id) {
      var uid = str(raw.user_id || raw.handle).trim();
      if (!uid) return null;
      id = platform + '_' + uid;
    }
    var previewSupported = platform === 'xiaohongshu' ? false : (raw.preview_supported == null ? true : !!raw.preview_supported);
    var previewCount = toInt(raw.preview_count, 0);
    return {
      id: id,
      platform: platform,
      platform_label: str(raw.platform_label) || PLATFORM_LABELS[platform] || platform,
      user_id: str(raw.user_id), handle: str(raw.handle),
      name: str(raw.name) || str(raw.artist_name) || '未命名画师',
      profile_url: str(raw.profile_url),
      avatar_url: str(raw.avatar_url), avatar: str(raw.avatar), bio: str(raw.bio),
      collected_at: str(raw.collected_at), source_page: str(raw.source_page),
      in_archive: !!raw.in_archive, artist_id: str(raw.artist_id), artist_name: str(raw.artist_name),
      preview_count: previewCount, has_preview: !!raw.has_preview || previewCount > 0,
      preview_supported: previewSupported,
      preview_note: str(raw.preview_note) || (previewSupported ? '' : XHS_NOTE),
      preview_error: str(raw.preview_error),
      last_preview_update: str(raw.last_preview_update), imported_at: str(raw.imported_at),
      owners: Array.isArray(raw.owners) ? raw.owners.map(function (x) { return str(x).trim(); }).filter(Boolean) : []
    };
  }

  function buildPlatforms(rawPlatforms, entries) {
    var rawMap = {};
    if (Array.isArray(rawPlatforms)) {
      rawPlatforms.forEach(function (p) { if (p && p.key) rawMap[String(p.key)] = p; });
    }
    var keys = PLATFORM_ORDER.slice();
    Object.keys(rawMap).forEach(function (k) { if (keys.indexOf(k) < 0) keys.push(k); });
    entries.forEach(function (e) { if (e.platform && keys.indexOf(e.platform) < 0) keys.push(e.platform); });
    return keys.map(function (key) {
      var r = rawMap[key] || {};
      var mine = entries.filter(function (e) { return e.platform === key; });
      var supported = key === 'xiaohongshu' ? false : (r.preview_supported == null ? true : !!r.preview_supported);
      return {
        key: key,
        label: str(r.label) || PLATFORM_LABELS[key] || key,
        count: r.count == null ? mine.length : toInt(r.count, mine.length),
        new_count: r.new_count == null ? mine.filter(function (e) { return !e.in_archive; }).length : toInt(r.new_count, 0),
        preview_supported: supported,
        preview_note: str(r.preview_note) || (supported ? '' : XHS_NOTE)
      };
    });
  }

  function applyInboxData(raw) {
    var entries = [];
    var seen = {};
    (raw.entries || []).forEach(function (r) {
      var e = normalizeEntry(r);
      if (!e || seen[e.id]) return;
      seen[e.id] = true;
      entries.push(e);
    });
    var inArchive = entries.filter(function (e) { return e.in_archive; }).length;
    state.data = {
      updated_at: str(raw.updated_at),
      total: raw.total == null ? entries.length : toInt(raw.total, entries.length),
      new_count: raw.new_count == null ? (entries.length - inArchive) : toInt(raw.new_count, entries.length - inArchive),
      archived_count: raw.archived_count == null ? inArchive : toInt(raw.archived_count, inArchive),
      platforms: buildPlatforms(raw.platforms, entries),
      entries: entries
    };
    if (state.filter !== 'all' && !state.data.platforms.some(function (p) { return p.key === state.filter; })) state.filter = 'all';
    Object.keys(state.rowErrors).forEach(function (id) { if (!seen[id]) delete state.rowErrors[id]; });
    Object.keys(state.rowBusy).forEach(function (id) {
      // 批量任务进行中的 id 暂时可能不在旧数据里；只清理没有任务的行
      if (!seen[id] && !(state.batch && state.batch.running && state.batch.pendingIds && state.batch.pendingIds.indexOf(id) >= 0)) delete state.rowBusy[id];
    });
  }

  /* ------------------------------------------------------------------------
     HTTP
     ------------------------------------------------------------------------ */
  async function apiRequest(url, options) {
    var opts = Object.assign({ headers: { 'Accept': 'application/json' } }, options || {});
    if (opts.body !== undefined && opts.body !== null && typeof opts.body !== 'string') {
      opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers);
      opts.body = JSON.stringify(opts.body);
    }
    var res;
    try {
      res = await fetch(url, opts);
    } catch (e) {
      var ne = new Error('无法连接本地服务，请确认画师收集器正在运行');
      ne.code = 'network';
      throw ne;
    }
    var text = '';
    try { text = await res.text(); } catch (e2) { text = ''; }
    var data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e3) { data = null; }
    if (!res.ok) {
      var msg = (data && (data.message || data.error)) || (res.status === 404 ? '关注列表接口不存在（HTTP 404）' : '请求失败（HTTP ' + res.status + '）');
      var err = new Error(msg);
      err.status = res.status; err.data = data;
      throw err;
    }
    if (!data || typeof data !== 'object') {
      throw new Error('本地服务返回了无法解析的数据');
    }
    return data;
  }

  /* ------------------------------------------------------------------------
     Toast / 侧栏角标 / 宿主回调
     ------------------------------------------------------------------------ */
  function notify(message, type) {
    var kind = type === 'error' ? 'error' : (type === 'ok' ? 'ok' : 'info');
    if (typeof hooks.toast === 'function') {
      try { hooks.toast(message, kind); return; } catch (e) { /* 回退到本地 toast */ }
    }
    var root = document.getElementById('toastRoot');
    if (!root) return;
    var node = document.createElement('div');
    node.className = 'toast toast-' + kind;
    node.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    node.setAttribute('data-testid', 'following-toast');
    node.innerHTML = icon(kind === 'error' ? 'alert-triangle' : (kind === 'ok' ? 'check-circle' : 'info'), 'icon-sm') + '<span>' + esc(message || '') + '</span>';
    root.appendChild(node);
    while (root.children.length > 4) root.removeChild(root.firstElementChild);
    setTimeout(function () { if (node.parentNode) node.parentNode.removeChild(node); }, kind === 'error' ? 5600 : 3600);
  }

  function badgeHTML() {
    var n = state.data ? toInt(state.data.new_count, 0) : 0;
    if (!n) return '';
    return '<span class="nav-badge fg-nav-badge" data-following-badge title="' + attr(n + ' 位关注画师尚未加入档案') + '">' + (n > 99 ? '99+' : n) + '</span>';
  }

  function patchSidebarBadge() {
    var nav = document.querySelector('.nav-item[data-nav="following"]');
    if (!nav) return;
    var existing = nav.querySelector('[data-following-badge]');
    var html = badgeHTML();
    if (html) {
      if (existing) existing.outerHTML = html;
      else nav.insertAdjacentHTML('beforeend', html);
    } else if (existing) {
      existing.parentNode.removeChild(existing);
    }
  }

  /* ------------------------------------------------------------------------
     取数
     ------------------------------------------------------------------------ */
  async function loadInbox(opts) {
    var options = opts || {};
    var seq = ++state.seq;
    state.loading = true;
    state.attempted = true;
    state.lastFetchAt = Date.now();
    if (!options.silent) state.error = '';
    if (options.silent) render();
    var ok = false;
    try {
      var res = await apiRequest(API_BASE, { method: 'GET' });
      if (seq !== state.seq) return false;
      if (!res || !Array.isArray(res.entries)) throw new Error((res && (res.message || res.error)) || '关注列表接口返回格式异常');
      applyInboxData(res);
      state.loaded = true;
      state.error = '';
      ok = true;
    } catch (err) {
      if (seq !== state.seq) return false;
      state.error = (err && err.message) || '刷新关注列表失败';
    } finally {
      if (seq === state.seq) {
        state.loading = false;
        state.lastFetchAt = Date.now();
        render();
        patchSidebarBadge();
      }
    }
    return ok;
  }

  // app.js 启动 / 刷新馆藏时调用：只同步收件箱数据与侧栏角标；任何失败都静默。
  function syncInbox() {
    if (state.syncing) return state.syncing;
    var p = loadInbox({ silent: true }).then(function (ok) {
      if (ok) patchSidebarBadge();
      return ok;
    }, function () { return false; }).then(function (v) {
      state.syncing = null;
      return v;
    });
    state.syncing = p;
    return p;
  }

  async function refreshInboxManual() {
    if (state.refreshing) return;
    state.refreshing = true;
    state.error = '';
    render();
    var ok = await loadInbox({ manual: true });
    state.refreshing = false;
    if (ok) {
      var n = state.data ? state.data.entries.length : 0;
      notify(n ? '关注列表已刷新，共 ' + n + ' 位画师' : '关注列表已刷新，目前还没有采集记录', 'ok');
    } else {
      notify(state.error || '刷新关注列表失败，请稍后重试', 'error');
    }
    render();
  }

  async function afterMutation(catalogChanged) {
    await loadInbox({ silent: true });
    if (catalogChanged && typeof hooks.refreshCatalog === 'function') {
      try { await hooks.refreshCatalog(); } catch (e) { /* 馆藏刷新失败不覆盖已完成的操作 */ }
    } else {
      patchSidebarBadge();
      render();
    }
  }

  /* ------------------------------------------------------------------------
     单行操作
     ------------------------------------------------------------------------ */
  function findEntry(id) {
    if (!state.data) return null;
    for (var i = 0; i < state.data.entries.length; i++) {
      if (String(state.data.entries[i].id) === String(id)) return state.data.entries[i];
    }
    return null;
  }

  async function importOne(id) {
    var e = findEntry(id);
    if (!e || state.rowBusy[id] || (state.batch && state.batch.running)) return;
    if (e.in_archive) { openArtistOf(e); return; }
    state.rowBusy[id] = 'import';
    delete state.rowErrors[id];
    render();
    var ok = false;
    try {
      var res = await apiRequest(API_BASE + '/import', { method: 'POST', body: { ids: [id] } });
      var results = Array.isArray(res.results) ? res.results : [];
      var r = null;
      for (var i = 0; i < results.length; i++) { if (String(results[i].id) === String(id)) { r = results[i]; break; } }
      if (!r) {
        if (res.ok === false || !(toInt(res.imported, 0) || toInt(res.exists, 0))) throw new Error(res.message || res.error || '加入档案失败');
        r = { id: id, status: toInt(res.imported, 0) ? 'imported' : 'exists', message: res.message || '' };
      }
      if (r.status === 'error') {
        var em = r.message || r.error || res.message || '加入档案失败';
        state.rowErrors[id] = em;
        notify(em, 'error');
      } else if (r.status === 'exists') {
        notify(r.message || '该画师已在画师档案中', 'info');
        ok = true;
      } else {
        notify(r.message || '已加入画师档案（含头像）', 'ok');
        ok = true;
      }
    } catch (err) {
      var msg = (err && err.message) || '加入档案失败';
      state.rowErrors[id] = msg;
      notify(msg, 'error');
    }
    delete state.rowBusy[id];
    render();
    await afterMutation(ok);
  }

  async function refreshOne(id) {
    var e = findEntry(id);
    if (!e || state.rowBusy[id] || (state.batch && state.batch.running)) return;
    if (!isSupported(e)) {
      notify(e.preview_note || XHS_NOTE, 'info');
      return;
    }
    state.rowBusy[id] = 'refresh';
    delete state.rowErrors[id];
    render();
    var catalogChanged = false;
    try {
      var res = await apiRequest(API_BASE + '/refresh', { method: 'POST', body: { ids: [id] } });
      var results = Array.isArray(res.results) ? res.results : [];
      var r = null;
      for (var i = 0; i < results.length; i++) { if (String(results[i].id) === String(id)) { r = results[i]; break; } }
      if (!r) {
        if (res.ok === false) throw new Error(res.message || res.error || '更新预览图失败');
        r = { id: id, status: toInt(res.updated, 0) ? 'updated' : 'error', message: res.message || '' };
      }
      if (r.status === 'error') {
        var em = r.error || r.message || res.message || '更新预览图失败';
        state.rowErrors[id] = em;
        notify(em, 'error');
        // 未入档条目刷新时后端会先建档；即使随后抓取失败，画师档案也已新增，需要同步馆藏与角标。
        if (r.artist_id) catalogChanged = true;
      } else if (r.status === 'skipped') {
        notify(r.message || e.preview_note || XHS_NOTE, 'info');
      } else if (r.status === 'imported_updated') {
        catalogChanged = true;
        notify(r.message || '已加入档案并更新预览图', 'ok');
      } else {
        catalogChanged = true;
        notify(r.message || ('已更新 ' + toInt(r.preview_count, 0) + ' 张预览图'), 'ok');
      }
    } catch (err) {
      var msg = (err && err.message) || '更新预览图失败';
      state.rowErrors[id] = msg;
      notify(msg, 'error');
    }
    delete state.rowBusy[id];
    render();
    await afterMutation(catalogChanged);
  }

  async function removeOne(id) {
    var e = findEntry(id);
    if (!e || state.rowBusy[id] || (state.batch && state.batch.running)) return;
    state.rowBusy[id] = 'remove';
    render();
    try {
      var res = await apiRequest(API_BASE + '/remove', { method: 'POST', body: { ids: [id] } });
      if (res.ok === false) throw new Error(res.message || res.error || '移除记录失败');
      delete state.rowErrors[id];
      notify(res.message || '已从关注列表移除记录（画师档案不受影响）', 'ok');
      delete state.rowBusy[id];
      await afterMutation(false);
    } catch (err) {
      delete state.rowBusy[id];
      notify((err && err.message) || '移除记录失败', 'error');
      render();
    }
  }

  function openArtistOf(e) {
    var artistId = e.artist_id || e.id;
    if (typeof hooks.openArtist !== 'function') { notify('档案抽屉暂不可用', 'error'); return; }
    try {
      var p = hooks.openArtist(artistId);
      if (p && typeof p.catch === 'function') p.catch(function (err) { notify((err && err.message) || '打开画师档案失败', 'error'); });
    } catch (err2) {
      notify((err2 && err2.message) || '打开画师档案失败', 'error');
    }
  }

  /* ------------------------------------------------------------------------
     批量任务：refresh（4/批）/ import（40/批），带进度与取消（当前批次结束后停止）
     ------------------------------------------------------------------------ */
  function refreshEligible() {
    if (!state.data) return [];
    return state.data.entries.filter(isSupported);
  }
  function failedRefreshEligible() {
    if (!state.data) return [];
    return state.data.entries.filter(function (e) { return isSupported(e) && !!e.preview_error; });
  }
  function importEligible() {
    if (!state.data) return [];
    return state.data.entries.filter(function (e) { return !e.in_archive; });
  }
  function batchRunning() { return !!(state.batch && state.batch.running); }

  async function startBatch(kind, opts) {
    opts = opts || {};
    var onlyFailed = kind === 'refresh' && !!opts.failed;
    if (batchRunning() || state.refreshing) return;
    var targets = kind === 'import' ? importEligible() : (onlyFailed ? failedRefreshEligible() : refreshEligible());
    if (!targets.length) {
      notify(kind === 'import' ? '关注列表中的画师都已加入档案' : (onlyFailed ? '当前没有抓取失败的画师需要重试' : '没有支持更新预览图的画师'), 'info');
      return;
    }
    var size = kind === 'import' ? IMPORT_BATCH : REFRESH_BATCH;
    var batch = {
      kind: kind, total: targets.length, done: 0,
      failedOnly: onlyFailed,
      batchIndex: 0, batchCount: Math.ceil(targets.length / size),
      running: true, cancelled: false, stoppedEarly: false,
      counts: kind === 'import' ? { imported: 0, exists: 0, error: 0 } : { updated: 0, imported_updated: 0, skipped: 0, error: 0 },
      failures: [], currentName: '', pendingIds: targets.map(function (t) { return t.id; }),
      startedAt: Date.now()
    };
    state.batch = batch;
    // 开始新任务时清掉上一轮遗留的行错误
    targets.forEach(function (t) { delete state.rowErrors[t.id]; });
    render();

    var catalogChanged = false;
    for (var i = 0; i < targets.length; i += size) {
      if (batch.cancelled) break;
      var chunk = targets.slice(i, i + size);
      batch.batchIndex += 1;
      batch.currentName = chunk.length === 1 ? chunk[0].name : (chunk[0].name + ' 等 ' + chunk.length + ' 位');
      chunk.forEach(function (e) { state.rowBusy[e.id] = kind === 'import' ? 'import' : 'refresh'; });
      render();

      var url = API_BASE + (kind === 'import' ? '/import' : '/refresh');
      try {
        var body = onlyFailed ? { failed: true } : { ids: chunk.map(function (e) { return e.id; }) };
        var res = await apiRequest(url, { method: 'POST', body: body });
        var results = Array.isArray(res.results) ? res.results : [];
        for (var j = 0; j < chunk.length; j++) {
          var e = chunk[j];
          var r = null;
          for (var k = 0; k < results.length; k++) { if (String(results[k].id) === String(e.id)) { r = results[k]; break; } }
          var status = r ? r.status : (res.ok === false ? 'error' : (kind === 'import' ? 'imported' : 'updated'));
          var rmsg = r ? (r.error || r.message || '') : (res.message || res.error || '');
          if (kind === 'import') {
            if (status === 'imported') { batch.counts.imported++; catalogChanged = true; }
            else if (status === 'exists') { batch.counts.exists++; }
            else {
              batch.counts.error++;
              var im = rmsg || '加入档案失败';
              state.rowErrors[e.id] = im;
              batch.failures.push({ id: e.id, name: e.name, message: im });
            }
          } else {
            if (status === 'updated') { batch.counts.updated++; catalogChanged = true; }
            else if (status === 'imported_updated') { batch.counts.imported_updated++; catalogChanged = true; }
            else if (status === 'skipped') { batch.counts.skipped++; }
            else {
              batch.counts.error++;
              var rm = rmsg || '更新预览图失败';
              state.rowErrors[e.id] = rm;
              batch.failures.push({ id: e.id, name: e.name, message: rm });
              // 未入档条目在刷新前已建档（抓取失败也会留下档案），同步馆藏角标
              if (r && r.artist_id) catalogChanged = true;
            }
          }
        }
      } catch (err) {
        var netMsg = (err && err.message) || '网络异常';
        chunk.forEach(function (e) {
          batch.counts.error++;
          state.rowErrors[e.id] = netMsg;
          batch.failures.push({ id: e.id, name: e.name, message: netMsg });
        });
      }
      chunk.forEach(function (e) { delete state.rowBusy[e.id]; });
      batch.done += chunk.length;
      batch.pendingIds = targets.slice(i + chunk.length).map(function (t) { return t.id; });
      render();
    }

    batch.running = false;
    batch.stoppedEarly = batch.cancelled && batch.done < batch.total;
    batch.currentName = '';
    batch.pendingIds = [];
    batch.finishedAt = Date.now();
    render();

    var errorCount = toInt(batch.counts.error, 0);
    if (batch.stoppedEarly) {
      notify('已取消' + (kind === 'import' ? '加入档案' : '更新预览图') + '，已完成 ' + batch.done + ' / ' + batch.total + ' 位', 'info');
    } else if (kind === 'import') {
      var imp = toInt(batch.counts.imported, 0), ex = toInt(batch.counts.exists, 0);
      notify('加入档案完成：新增 ' + imp + ' 位' + (ex ? '，已在档案 ' + ex + ' 位' : '') + (errorCount ? '，失败 ' + errorCount + ' 位' : ''), errorCount && !imp && !ex ? 'error' : 'ok');
    } else {
      var good = toInt(batch.counts.updated, 0) + toInt(batch.counts.imported_updated, 0), skip = toInt(batch.counts.skipped, 0);
      var label = onlyFailed ? '失败抓取重试' : '预览图更新';
      notify(label + '完成：成功 ' + good + ' 位' + (skip ? '，跳过 ' + skip + ' 位' : '') + (errorCount ? '，失败 ' + errorCount + ' 位' : ''), errorCount ? (good || skip ? 'info' : 'error') : 'ok');
    }
    await afterMutation(catalogChanged);
  }

  function cancelBatch() {
    var b = state.batch;
    if (!b || !b.running || b.cancelled) return;
    b.cancelled = true;
    notify('正在取消：等待当前批次结束后停止', 'info');
    render();
  }

  function dismissProgress() {
    if (!state.batch || state.batch.running) return;
    state.batch = null;
    state.lastDismissedAt = Date.now();
    render();
  }

  /* ------------------------------------------------------------------------
     视图渲染
     ------------------------------------------------------------------------ */
  function platformRows() {
    return state.data ? state.data.platforms : buildPlatforms(null, []);
  }
  function filteredEntries() {
    if (!state.data) return [];
    if (state.filter === 'all') return state.data.entries;
    return state.data.entries.filter(function (e) { return e.platform === state.filter; });
  }

  function headHTML() {
    var d = state.data;
    var total = d ? toInt(d.total, d.entries.length) : 0;
    var updated = d && d.updated_at ? fmtDate(d.updated_at) : '';
    var empty = !d || !d.entries.length;
    return '<header class="fg-head">' +
      '<div class="fg-head-glow" aria-hidden="true"></div>' +
      '<div class="fg-head-copy">' +
        '<span class="fg-eyebrow">' + icon('bookmark', 'fg-eyebrow-ic') + '<span>FOLLOWING INBOX</span><i></i><span>关注采集收件箱</span></span>' +
        '<div class="fg-title-row"><h1 class="fg-title">关注列表</h1>' +
          (d ? '<span class="fg-title-chip" data-testid="following-count" title="关注列表中的记录总数">' + total + ' 位画师</span>' : '') +
        '</div>' +
        '<p class="fg-sub">从 Chrome 插件采集到的关注画师会先来到这里。看过头像、简介与来源，再决定加入画师档案，或为他们抓取最新的作品预览。</p>' +
      '</div>' +
      '<div class="fg-head-meta">' +
        '<span class="fg-sync-chip' + (d && d.new_count > 0 ? ' has-new' : '') + '">' +
          '<span class="fg-sync-dot" aria-hidden="true"></span>' +
          '<span>' + (d ? (updated ? '最近采集 ' + esc(updated) : '本地收件箱已就绪') : '正在读取本地收件箱') + '</span>' +
        '</span>' +
        '<a class="fg-head-link" href="#/settings" data-testid="following-settings-link">' + icon('sliders', 'icon-xs') + '<span>插件安装与设置</span>' + icon('arrow-right', 'icon-xs') + '</a>' +
      '</div>' +
    '</header>';
  }

  function statsHTML() {
    var d = state.data;
    if (!d) return '';
    var total = toInt(d.total, d.entries.length);
    var fresh = toInt(d.new_count, 0);
    var archived = toInt(d.archived_count, 0);
    return '<section class="fg-stats" aria-label="关注列表统计">' +
      '<div class="fg-stat fg-stat-total" data-testid="following-stat-total">' +
        '<span class="fg-stat-ic" aria-hidden="true">' + icon('users') + '</span>' +
        '<span class="fg-stat-body"><b class="fg-stat-value" data-stat="total">' + total + '</b><span class="fg-stat-label">关注总数 <em>TRACKED</em></span></span>' +
      '</div>' +
      '<div class="fg-stat fg-stat-new' + (fresh ? ' has-fresh' : '') + '" data-testid="following-stat-new">' +
        '<span class="fg-stat-ic" aria-hidden="true">' + icon('sparkles') + '</span>' +
        '<span class="fg-stat-body"><b class="fg-stat-value" data-stat="new">' + fresh + '</b><span class="fg-stat-label">未入档 <em>NEW</em></span></span>' +
      '</div>' +
      '<div class="fg-stat fg-stat-archived" data-testid="following-stat-archived">' +
        '<span class="fg-stat-ic" aria-hidden="true">' + icon('folder-open') + '</span>' +
        '<span class="fg-stat-body"><b class="fg-stat-value" data-stat="archived">' + archived + '</b><span class="fg-stat-label">已入画师档案 <em>ARCHIVED</em></span></span>' +
      '</div>' +
    '</section>';
  }

  function chipsHTML() {
    var rows = platformRows();
    var entries = state.data ? state.data.entries : [];
    var total = entries.length;
    var chips = '<button type="button" class="fg-chip' + (state.filter === 'all' ? ' is-active' : '') + '" data-following-action="filter" data-platform="all" data-testid="following-filter-all" aria-pressed="' + (state.filter === 'all' ? 'true' : 'false') + '">' +
        '<span class="fg-chip-dot fg-chip-dot-all" aria-hidden="true"></span><span class="fg-chip-label">全部</span><span class="fg-chip-count">' + total + '</span></button>';
    rows.forEach(function (p) {
      var active = state.filter === p.key;
      var title = p.count + ' 位关注' + (p.new_count ? '，其中 ' + p.new_count + ' 位未入档' : '') + (p.preview_supported ? '' : '；' + (p.preview_note || XHS_NOTE));
      chips += '<button type="button" class="fg-chip' + (active ? ' is-active' : '') + '" data-following-action="filter" data-platform="' + attr(p.key) + '" data-testid="following-filter-' + attr(p.key) + '" aria-pressed="' + (active ? 'true' : 'false') + '" title="' + attr(title) + '">' +
        '<span class="fg-chip-dot" data-platform="' + attr(p.key) + '" aria-hidden="true"></span><span class="fg-chip-label">' + esc(p.label) + '</span><span class="fg-chip-count">' + p.count + '</span>' +
        (p.preview_supported ? '' : '<span class="fg-chip-flag" aria-label="不支持更新预览图">' + icon('lock', 'fg-ic-flag') + '</span>') +
        '</button>';
    });
    return '<div class="fg-platforms" role="group" aria-label="按平台筛选关注" data-testid="following-platforms">' + chips + '</div>';
  }

  function toolbarHTML() {
    var d = state.data;
    if (!d) return '';
    var entries = d.entries;
    var refreshTargets = refreshEligible();
    var failedTargets = failedRefreshEligible();
    var importTargets = importEligible();
    var running = batchRunning();
    var isImportBatch = running && state.batch.kind === 'import';
    var isRefreshBatch = running && state.batch.kind === 'refresh';
    var refreshLabel = state.refreshing ? '刷新中…' : '刷新列表';
    var xhsCount = entries.filter(function (e) { return !isSupported(e); }).length;
    var eligibleCount = refreshTargets.length;
    var failedCount = failedTargets.length;
    var html = '<section class="fg-panel" aria-label="筛选与批量操作" data-testid="following-toolbar">' +
      '<div class="fg-filterbar">' +
        '<span class="fg-filterbar-label">' + icon('filter', 'fg-ic-xs') + '<span>平台</span></span>' +
        chipsHTML() +
      '</div>' +
      '<div class="fg-actionbar">' +
        '<div class="fg-actionbar-info">' +
          '<span class="fg-actionbar-title">' + icon('layers', 'fg-ic-xs') + '<span>批量操作</span></span>' +
          '<span class="fg-actionbar-sub">全部 ' + toInt(d.total, entries.length) + ' 位 · 未入档 ' + toInt(d.new_count, importTargets.length) + ' 位 · 当前显示 ' + filteredEntries().length + ' 位</span>' +
        '</div>' +
        '<div class="fg-actionbar-btns">' +
          '<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm fg-btn fg-btn-refresh" data-following-action="refresh" data-testid="following-refresh"' + (state.refreshing ? ' disabled aria-busy="true"' : '') + ' title="重新读取本地关注收件箱">' +
            (state.refreshing ? '<span class="fg-spinner fg-spinner-sm" aria-hidden="true"></span>' : icon('refresh', 'icon-sm')) + '<span>' + refreshLabel + '</span></button>' +
          (failedCount ? '<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm fg-btn fg-btn-refresh-failed" data-following-action="refresh-failed" data-testid="following-refresh-failed"' + (running ? ' disabled aria-disabled="true"' : '') + ' title="只重新抓取上次抓取预览失败的画师">' +
            icon('alert-triangle', 'icon-sm') + '<span>刷新抓取失败</span><span class="fg-btn-count">' + failedCount + '</span></button>' : '') +
          '<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm fg-btn fg-btn-import-all" data-following-action="import-all" data-testid="following-import-all"' + (running || !importTargets.length ? ' disabled aria-disabled="true"' : '') + ' title="只保存头像与基本资料，不抓取作品、不写入 Eagle">' +
            (isImportBatch ? '<span class="fg-spinner fg-spinner-sm" aria-hidden="true"></span>' : icon('user-plus', 'icon-sm')) + '<span>全部加入档案</span>' +
            (importTargets.length ? '<span class="fg-btn-count">' + importTargets.length + '</span>' : '') + '</button>' +
          '<button type="button" class="hm-btn hm-btn-primary hm-btn-sm fg-btn fg-btn-refresh-all" data-following-action="refresh-all" data-testid="following-refresh-all"' + (running || !eligibleCount ? ' disabled aria-disabled="true"' : '') + ' title="每批 4 位顺序更新；未入档会先自动建档案；当前批次结束后停止取消">' +
            (isRefreshBatch ? '<span class="fg-spinner fg-spinner-sm fg-spinner-light" aria-hidden="true"></span>' : icon('image', 'icon-sm')) + '<span>更新全部预览图</span>' +
            (eligibleCount ? '<span class="fg-btn-count">' + eligibleCount + '</span>' : '') + '</button>' +
        '</div>' +
      '</div>' +
      (xhsCount ? '<p class="fg-xhs-hint" data-testid="following-xhs-hint">' + icon('info', 'icon-sm') + '<span><b>小红书 ' + xhsCount + ' 位不参与预览更新：</b>平台限制，插件只采集关注记录与头像；「更新全部预览图」已自动排除，加入档案后仅以头像作封面。</span></p>' : '') +
    '</section>';
    return html;
  }

  function progressHTML() {
    var b = state.batch;
    if (!b) return '';
    var total = Math.max(1, toInt(b.total, 0));
    var done = Math.min(toInt(b.done, 0), toInt(b.total, 0));
    var pct = b.total ? Math.round(done / b.total * 100) : 0;
    var running = !!b.running;
    var stopped = !running && !!b.stoppedEarly;
    var isImport = b.kind === 'import';
    var stateAttr = running ? (b.cancelled ? 'cancelling' : 'running') : (stopped ? 'cancelled' : 'done');
    var failedOnly = !isImport && !!b.failedOnly;
    var titleMain = running ? (isImport ? '正在加入档案…' : (failedOnly ? '正在重试失败抓取…' : '正在更新预览图…')) : (stopped ? '已取消批量任务' : (isImport ? '批量加入档案完成' : (failedOnly ? '失败抓取重试完成' : '批量更新预览图完成')));
    var sub;
    if (running) {
      sub = b.cancelled ? '已请求取消，正在等待当前批次返回…' : (b.currentName ? '正在处理：' + b.currentName : '准备中…');
    } else {
      sub = stopped ? '已完成 ' + done + ' / ' + toInt(b.total, 0) + ' 位，其余 ' + (toInt(b.total, 0) - done) + ' 位未执行' : '关注列表与画师档案已同步刷新';
    }
    var c = b.counts || {};
    var countHTML;
    if (isImport) {
      countHTML = '<span class="fg-count-chip is-ok">新增 ' + toInt(c.imported, 0) + '</span>' +
        '<span class="fg-count-chip is-muted">已在档案 ' + toInt(c.exists, 0) + '</span>' +
        '<span class="fg-count-chip' + (toInt(c.error, 0) ? ' is-fail' : '') + '">失败 ' + toInt(c.error, 0) + '</span>';
    } else {
      countHTML = '<span class="fg-count-chip is-ok">成功 ' + (toInt(c.updated, 0) + toInt(c.imported_updated, 0)) + '</span>' +
        (toInt(c.imported_updated, 0) ? '<span class="fg-count-chip is-muted">含新入档 ' + toInt(c.imported_updated, 0) + '</span>' : '') +
        (toInt(c.skipped, 0) ? '<span class="fg-count-chip is-muted">跳过 ' + toInt(c.skipped, 0) + '</span>' : '') +
        '<span class="fg-count-chip' + (toInt(c.error, 0) ? ' is-fail' : '') + '">失败 ' + toInt(c.error, 0) + '</span>';
    }
    var batchSize = isImport ? IMPORT_BATCH : REFRESH_BATCH;
    var batchInfo = toInt(b.batchCount, 1) > 1 ? ('第 ' + Math.min(toInt(b.batchIndex, 1), toInt(b.batchCount, 1)) + ' / ' + toInt(b.batchCount, 1) + ' 批 · 每批 ' + batchSize + ' 位') : ('每批 ' + batchSize + ' 位');
    if (!running && !stopped) batchInfo = '共 ' + toInt(b.batchCount, 1) + ' 批完成';
    var actionBtn;
    if (running) {
      actionBtn = '<button type="button" class="fg-progress-btn fg-cancel-btn" data-following-action="cancel-batch" data-testid="following-cancel"' + (b.cancelled ? ' disabled' : '') + ' title="当前批次请求结束后停止，不再发送后续批次">' + (b.cancelled ? '<span class="fg-spinner fg-spinner-sm fg-spinner-light" aria-hidden="true"></span><span>正在取消…</span>' : icon('x', 'icon-sm') + '<span>取消</span>') + '</button>';
    } else {
      actionBtn = '<button type="button" class="fg-progress-btn" data-following-action="dismiss-progress" data-testid="following-progress-close">' + icon('x', 'icon-sm') + '<span>关闭</span></button>';
    }
    var failuresHTML = '';
    if (b.failures && b.failures.length) {
      failuresHTML = '<details class="fg-progress-failures"><summary>' + icon('alert-triangle', 'icon-sm') + '<span>查看 ' + b.failures.length + ' 条失败原因</span></summary><ul>' +
        b.failures.map(function (f) { return '<li><b>' + esc(f.name || f.id) + '</b><span>' + esc(f.message || '失败') + '</span></li>'; }).join('') +
        '</ul></details>';
    }
    return '<section class="fg-progress" data-testid="following-progress" data-kind="' + attr(b.kind) + '" data-state="' + attr(stateAttr) + '" data-failed-only="' + (failedOnly ? 'true' : 'false') + '" data-done="' + done + '" data-total="' + toInt(b.total, 0) + '" role="status" aria-live="polite">' +
      '<div class="fg-progress-top">' +
        '<div class="fg-progress-heading">' +
          '<span class="fg-progress-ic' + (running ? ' is-running' : (stopped ? ' is-stopped' : ' is-done')) + '" aria-hidden="true">' + (running ? '<span class="fg-spinner fg-spinner-light"></span>' : icon(stopped ? 'x-circle' : 'check-circle')) + '</span>' +
          '<div class="fg-progress-titles"><b class="fg-progress-title" data-testid="following-progress-title">' + esc(titleMain) + ' <span class="fg-progress-frac"><span data-progress-done>' + done + '</span> / ' + toInt(b.total, 0) + '</span></b><span class="fg-progress-sub">' + esc(sub) + '</span></div>' +
        '</div>' +
        actionBtn +
      '</div>' +
      '<div class="fg-progress-track" role="progressbar" aria-label="' + attr(isImport ? '批量加入档案进度' : '批量更新预览图进度') + '" aria-valuemin="0" aria-valuemax="' + toInt(b.total, 0) + '" aria-valuenow="' + done + '"><span class="fg-progress-fill" style="width:' + pct + '%"></span></div>' +
      '<div class="fg-progress-foot"><span class="fg-progress-batch">' + esc(batchInfo) + '</span><span class="fg-progress-counts">' + countHTML + '</span></div>' +
      failuresHTML +
    '</section>';
  }

  function skeletonHTML() {
    var rows = '';
    for (var i = 0; i < 3; i++) {
      rows += '<div class="fg-skel-row" aria-hidden="true"><span class="fg-skel-av"></span><span class="fg-skel-lines"><span class="fg-skel-line w1"></span><span class="fg-skel-line w2"></span><span class="fg-skel-line w3"></span></span><span class="fg-skel-btn"></span></div>';
    }
    return '<section class="fg-skeleton" data-testid="following-loading" aria-busy="true" aria-live="polite">' +
      '<span class="fg-sr-only">正在读取关注列表…</span>' + rows + '</section>';
  }

  function errorStateHTML() {
    return '<section class="fg-state fg-error" data-testid="following-error" role="alert">' +
      '<span class="fg-state-art is-error" aria-hidden="true">' + icon('alert-triangle') + '</span>' +
      '<span class="fg-state-eyebrow">INBOX UNAVAILABLE</span>' +
      '<h2 class="fg-state-title">关注列表没有加载出来</h2>' +
      '<p class="fg-state-desc">' + esc(state.error || '无法读取本地关注收件箱，请稍后重试。') + '</p>' +
      '<p class="fg-state-hint">' + icon('shield', 'icon-sm') + '<span>只是收件箱接口暂时不可用，你的画师档案与作品数据不受影响。</span></p>' +
      '<div class="fg-state-actions">' +
        '<button type="button" class="hm-btn hm-btn-primary hm-btn-sm" data-following-action="refresh" data-testid="following-retry"' + (state.refreshing ? ' disabled aria-busy="true"' : '') + '>' + (state.refreshing ? '<span class="fg-spinner fg-spinner-sm fg-spinner-light" aria-hidden="true"></span>' : icon('rotate-ccw', 'icon-sm')) + '<span>' + (state.refreshing ? '正在重试…' : '重试加载') + '</span></button>' +
        '<a class="hm-btn hm-btn-ghost hm-btn-sm" href="#/settings">' + icon('sliders', 'icon-sm') + '<span>查看插件安装步骤</span>' + icon('arrow-right', 'icon-sm') + '</a>' +
      '</div>' +
    '</section>';
  }

  function emptyStateHTML() {
    return '<section class="fg-empty" data-testid="following-empty">' +
      '<div class="fg-empty-art" aria-hidden="true"><span class="fg-empty-ring fg-empty-ring-b">' + icon('user-plus') + '</span><span class="fg-empty-ring fg-empty-ring-a">' + icon('bookmark') + '</span></div>' +
      '<span class="fg-empty-eyebrow">NO FOLLOWING YET · 收件箱为空</span>' +
      '<h2 class="fg-empty-title">关注列表还是空的</h2>' +
      '<p class="fg-empty-lede">用 Chrome 插件在各平台的关注页采集画师，记录会先进入这里。挑出想收藏的画师，再加入档案或更新预览图。</p>' +
      '<ol class="fg-empty-steps" data-testid="following-empty-steps" aria-label="安装并开始采集的四个步骤">' +
        '<li class="fg-empty-step"><span class="fg-step-no">01</span><div class="fg-step-body"><b>打开扩展管理页</b><p>在 Chrome 地址栏输入 <code>chrome://extensions</code>，打开右上角的「开发者模式」。</p></div></li>' +
        '<li class="fg-empty-step"><span class="fg-step-no">02</span><div class="fg-step-body"><b>加载已解压的扩展程序</b><p>点击「加载已解压的扩展程序」，选择文件夹 <code class="fg-code-path">' + esc(EXTENSION_PATH) + '</code>。</p></div></li>' +
        '<li class="fg-empty-step"><span class="fg-step-no">03</span><div class="fg-step-body"><b>在关注页点插件「获取本页 / 获取全部」</b><p>支持 Pixiv、X、Bilibili、微博、ArtStation、米画师、小红书；采集完成后回到本页。</p></div></li>' +
        '<li class="fg-empty-step"><span class="fg-step-no">04</span><div class="fg-step-body"><b>刷新收件箱并整理画师</b><p>点「刷新关注列表」，再把画师「加入档案」或「更新预览图」。小红书仅保留头像封面，不自动抓取作品。</p></div></li>' +
      '</ol>' +
      '<div class="fg-empty-actions">' +
        '<button type="button" class="hm-btn hm-btn-primary" data-following-action="refresh" data-testid="following-empty-refresh"' + (state.refreshing ? ' disabled aria-busy="true"' : '') + '>' + (state.refreshing ? '<span class="fg-spinner fg-spinner-sm fg-spinner-light" aria-hidden="true"></span>' : icon('refresh', 'icon-sm')) + '<span>' + (state.refreshing ? '正在刷新…' : '刷新关注列表') + '</span></button>' +
        '<a class="hm-btn hm-btn-ghost" href="#/settings" data-testid="following-empty-settings-link">' + icon('sliders', 'icon-sm') + '<span>查看插件安装步骤</span>' + icon('arrow-right', 'icon-sm') + '</a>' +
      '</div>' +
      '<p class="fg-empty-foot">' + icon('shield', 'icon-sm') + '<span>采集记录只保存在本机；插件与本地服务 8788 通信，不会上传到第三方。</span></p>' +
    '</section>';
  }

  function filterEmptyHTML() {
    var label = '该平台';
    platformRows().forEach(function (p) { if (p.key === state.filter) label = p.label; });
    return '<section class="fg-state fg-filter-empty" data-testid="following-filter-empty">' +
      '<span class="fg-state-art" aria-hidden="true">' + icon('filter') + '</span>' +
      '<h2 class="fg-state-title">「' + esc(label) + '」下还没有关注记录</h2>' +
      '<p class="fg-state-desc">换一个平台看看，或者回到全部关注。</p>' +
      '<div class="fg-state-actions"><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-following-action="filter" data-platform="all" data-testid="following-filter-empty-all">' + icon('layers', 'icon-sm') + '<span>查看全部关注</span></button></div>' +
    '</section>';
  }

  function inlineErrorHTML() {
    return '<div class="fg-inline-error" role="alert" data-testid="following-inline-error">' + icon('alert-triangle', 'icon-sm') + '<span><b>刷新收件箱失败：</b>' + esc(state.error || '请稍后重试') + '（下方显示的是上一次成功读取的数据）</span><button type="button" class="fg-inline-retry" data-following-action="refresh" data-testid="following-inline-retry">重试</button></div>';
  }

  function footNoteHTML() {
    var d = state.data;
    if (!d) return '';
    var xhs = d.entries.filter(function (e) { return !isSupported(e); }).length;
    return '<footer class="fg-footnote" data-testid="following-footnote">' + icon('info', 'icon-sm') + '<span>关注列表只是采集收件箱：加入档案仅保存头像与基本资料，不会抓取作品、不写入 Eagle；更新预览图每批 ' + REFRESH_BATCH + ' 位顺序执行，未入档会先自动建档，失败保留原有预览。' + (xhs ? '小红书（' + xhs + ' 位）仅保留采集头像，不参与预览更新。' : '') + '</span></footer>';
  }

  function rowHTML(e) {
    var busy = state.rowBusy[e.id] || '';
    var running = batchRunning();
    var archived = !!e.in_archive;
    var supported = isSupported(e);
    var label = platformLabelOf(e);
    var src = avatarSrcOf(e);
    var failed = !!(src && state.failedAvatars[src]);
    var initial = initialOf(e.name);
    var errMsg = state.rowErrors[e.id] || e.preview_error || '';
    var srcText = e.source_page ? sourceLabel(e.source_page) : '';
    var collected = fmtDate(e.collected_at);
    var previewText;
    if (toInt(e.preview_count, 0) > 0) previewText = '预览 ' + toInt(e.preview_count, 0) + ' 张';
    else if (!supported) previewText = '仅头像封面';
    else if (archived) previewText = '暂无预览';
    else previewText = '仅采集头像';
    var owners = e.owners || [];
    var meta = '';
    if (srcText) meta += '<span class="fg-meta-item fg-meta-source" title="采集来源：' + attr(e.source_page) + '">' + icon('link', 'fg-ic-xs') + '<span>' + esc(srcText) + '</span></span>';
    if (collected) meta += '<span class="fg-meta-item fg-meta-time">' + icon('clock', 'fg-ic-xs') + '<span>采集于 ' + esc(collected) + '</span></span>';
    meta += '<span class="fg-meta-item fg-meta-preview' + (toInt(e.preview_count, 0) > 0 ? ' has-preview' : '') + '" data-testid="following-preview-count">' + icon('image', 'fg-ic-xs') + '<span>' + esc(previewText) + '</span></span>';
    if (owners.length) meta += '<span class="fg-meta-item fg-meta-owner" title="采集自这些账号的关注列表">' + icon('user', 'fg-ic-xs') + '<span>' + esc(owners.join('、')) + ' 的关注</span></span>';
    var extraNotes = '';
    if (errMsg) extraNotes += '<p class="fg-error-note" data-testid="following-row-error" role="status">' + icon('alert-triangle', 'fg-ic-xs') + '<span>' + esc(errMsg) + '</span></p>';
    if (!supported) extraNotes += '<p class="fg-unsupported-note" data-testid="following-unsupported-note">' + icon('lock', 'fg-ic-xs') + '<span>' + esc(e.preview_note || XHS_NOTE) + '</span></p>';

    var primaryBtn;
    if (archived) {
      primaryBtn = '<button type="button" class="fg-act fg-act-primary" data-following-action="open-artist" data-id="' + attr(e.artist_id || e.id) + '" data-artist-id="' + attr(e.artist_id || e.id) + '" data-testid="following-open-artist" title="在画师档案抽屉中打开" ' + (busy ? ' disabled' : '') + '>' + icon('folder-open') + '<span>打开档案</span></button>';
    } else {
      primaryBtn = '<button type="button" class="fg-act fg-act-primary' + (busy === 'import' ? ' is-busy' : '') + '" data-following-action="import-one" data-id="' + attr(e.id) + '" data-testid="following-import"' + ((busy || running) ? ' disabled' : '') + ' aria-busy="' + (busy === 'import' ? 'true' : 'false') + '" title="仅保存头像与基本资料，不抓取作品">' + (busy === 'import' ? '<span class="fg-spinner" aria-hidden="true"></span>' : icon('user-plus')) + '<span>' + (busy === 'import' ? '加入中…' : '加入档案') + '</span></button>';
    }
    var refreshDisabled = !supported || !!busy || running;
    var refreshTitle = !supported ? (e.preview_note || XHS_NOTE) : (running ? '批量任务进行中，请等待当前批次结束' : '抓取最新作品作为预览图' + (archived ? '' : '（会先自动建档）'));
    var refreshInner = busy === 'refresh' ? '<span class="fg-spinner" aria-hidden="true"></span><span>' + (e.preview_error ? '重试中…' : '更新中…') + '</span>' : icon(supported ? 'refresh' : 'lock') + '<span>' + (e.preview_error ? '重试抓取' : '更新预览图') + '</span>';
    var refreshBtn = '<button type="button" class="fg-act fg-act-refresh' + (busy === 'refresh' ? ' is-busy' : '') + '" data-following-action="refresh-one" data-id="' + attr(e.id) + '" data-testid="following-refresh-one" data-unsupported="' + (supported ? 'false' : 'true') + '" title="' + attr(refreshTitle) + '"' + (refreshDisabled ? ' disabled aria-disabled="true"' : '') + (busy === 'refresh' ? ' aria-busy="true"' : '') + '>' + refreshInner + '</button>';
    var removeBtn = '<button type="button" class="fg-act fg-act-remove' + (busy === 'remove' ? ' is-busy' : '') + '" data-following-action="remove-one" data-id="' + attr(e.id) + '" data-testid="following-remove" title="仅从关注列表移除记录，不删除画师档案" ' + ((busy || running) ? ' disabled' : '') + ' aria-busy="' + (busy === 'remove' ? 'true' : 'false') + '">' + (busy === 'remove' ? '<span class="fg-spinner" aria-hidden="true"></span>' : icon('trash')) + '<span>' + (busy === 'remove' ? '移除中…' : '移除记录') + '</span></button>';

    var disabledCls = 'fg-row' + (archived ? ' is-archived' : ' is-new') + (busy ? ' is-busy' : '') + (errMsg ? ' has-error' : '');
    return '<article class="' + disabledCls + '" role="listitem" data-testid="following-row" data-id="' + attr(e.id) + '" data-platform="' + attr(e.platform) + '" data-in-archive="' + (archived ? 'true' : 'false') + '" data-preview-supported="' + (supported ? 'true' : 'false') + '" data-busy="' + attr(busy || '') + '">' +
      '<span class="fg-avatar' + (failed ? ' is-failed' : '') + '" aria-hidden="true"><span class="fg-avatar-fallback">' + esc(initial) + '</span>' + ((src && !failed) ? '<img class="fg-avatar-img" src="' + attr(src) + '" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">' : '') + '</span>' +
      '<div class="fg-main">' +
        '<div class="fg-row-head">' +
          '<h3 class="fg-name" title="' + attr(e.name) + '">' + esc(e.name) + '</h3>' +
          '<span class="fg-platform" data-platform="' + attr(e.platform) + '">' + esc(label) + '</span>' +
          '<span class="fg-state-pill ' + (archived ? 'is-archived' : 'is-new') + '" data-testid="following-archive-state">' + (archived ? icon('check', 'fg-ic-xxs') + '已入档' : '未入档') + '</span>' +
          (archived && e.artist_name && e.artist_name !== e.name ? '<span class="fg-alias" title="画师档案中的名称">档案名：' + esc(e.artist_name) + '</span>' : '') +
        '</div>' +
        (e.bio ? '<p class="fg-bio">' + esc(e.bio) + '</p>' : '<p class="fg-bio is-empty">还没有采集到简介。</p>') +
        '<div class="fg-meta">' + meta + '</div>' +
        extraNotes +
      '</div>' +
      '<div class="fg-actions" data-testid="following-row-actions">' + primaryBtn + refreshBtn + removeBtn + '</div>' +
    '</article>';
  }

  function viewHTML() {
    var html = headHTML() + statsHTML();
    if (state.data && state.data.entries.length) html += toolbarHTML();
    else if (state.data && state.loaded) html += '';
    html += progressHTML();
    if (state.data && state.loaded) {
      if (state.error) html += inlineErrorHTML();
      if (!state.data.entries.length) {
        html += emptyStateHTML();
      } else {
        var list = filteredEntries();
        if (!list.length) html += filterEmptyHTML();
        else html += '<div class="fg-list" data-testid="following-list" role="list" aria-label="关注画师列表">' + list.map(rowHTML).join('') + '</div>';
      }
      html += footNoteHTML();
    } else if (!state.loading && state.attempted && state.error) {
      html += errorStateHTML();
    } else {
      html += skeletonHTML();
    }
    return html;
  }

  function render() {
    if (!hostRoot || !hostRoot.isConnected) return;
    hostRoot.innerHTML = viewHTML();
  }

  /* ------------------------------------------------------------------------
     事件
     ------------------------------------------------------------------------ */
  function onRootClick(ev) {
    var t = ev.target;
    if (!t || !t.closest || !hostRoot) return;
    var el = t.closest('[data-following-action]');
    if (!el || !hostRoot.contains(el)) return;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    var action = el.getAttribute('data-following-action');
    if (!action) return;
    ev.preventDefault();
    var id = el.getAttribute('data-id') || '';
    handleAction(action, el, id);
  }

  function handleAction(action, el, id) {
    if (action === 'filter') {
      var key = el.getAttribute('data-platform') || 'all';
      if (state.filter === key) return;
      state.filter = key;
      render();
      focusChip(key);
      return;
    }
    if (action === 'refresh') { refreshInboxManual(); return; }
    if (action === 'refresh-failed') { startBatch('refresh', { failed: true }); return; }
    if (action === 'import-all') { startBatch('import'); return; }
    if (action === 'refresh-all') { startBatch('refresh'); return; }
    if (action === 'import-one') { importOne(id); return; }
    if (action === 'refresh-one') { refreshOne(id); return; }
    if (action === 'open-artist') {
      var artistId = el.getAttribute('data-artist-id') || id;
      if (!artistId || typeof hooks.openArtist !== 'function') { notify('暂时无法打开画师档案', 'error'); return; }
      try {
        var p = hooks.openArtist(artistId);
        if (p && typeof p.catch === 'function') p.catch(function (err) { notify((err && err.message) || '打开画师档案失败', 'error'); });
      } catch (err) { notify((err && err.message) || '打开画师档案失败', 'error'); }
      return;
    }
    if (action === 'remove-one') { removeOne(id); return; }
    if (action === 'cancel-batch') { cancelBatch(); return; }
    if (action === 'dismiss-progress') { dismissProgress(); return; }
  }

  function focusChip(key) {
    if (!hostRoot || !hostRoot.isConnected) return;
    var sel = '.fg-chip[data-platform="' + String(key).replace(/"/g, '') + '"]';
    var chip = hostRoot.querySelector(sel);
    if (chip) { try { chip.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function onImgError(ev) {
    var img = ev.target;
    if (!img || !img.closest || !hostRoot || !hostRoot.contains(img)) return;
    if (!img.matches || !img.matches('.fg-avatar-img')) return;
    var av = img.closest('.fg-avatar');
    if (!av) return;
    var src = img.getAttribute('src') || '';
    if (src) state.failedAvatars[src] = true;
    av.classList.add('is-failed');
    img.style.display = 'none';
  }

  /* ------------------------------------------------------------------------
     挂载（由 app.js renderCurrentView 调用）
     ------------------------------------------------------------------------ */
  function mount(root, nextHooks) {
    if (!root) return;
    hostRoot = root;
    if (nextHooks) hooks = Object.assign({}, hooks, nextHooks);
    if (!root.__fgBound) {
      root.__fgBound = true;
      root.addEventListener('click', onRootClick);
      root.addEventListener('error', onImgError, true);
    }
    root.innerHTML = viewHTML();
    var force = state.enterDirty;
    state.enterDirty = false;
    if (!state.loaded && !state.loading && (!state.attempted || force)) {
      loadInbox({});
    } else if (force && !state.syncing) {
      loadInbox({ silent: state.loaded });
    }
  }

  // hash 变化时标记：下次挂载进入关注页时静默刷新（pollTick 等同一路由重挂载不重复请求）
  window.addEventListener('hashchange', function () {
    try {
      var h = String(location.hash || '');
      if (/^#\/?following(?:[\/?]|$)/.test(h)) state.enterDirty = true;
    } catch (e) { /* noop */ }
  });

  // CSP 禁止内联事件：用全局捕获阶段监听处理首页 hero 与档案封面的头像加载失败（首字母/占位兜底）
  document.addEventListener('error', function (ev) {
    var img = ev.target;
    if (!img || img.tagName !== 'IMG') return;
    try {
      if (img.classList && img.classList.contains('hm-pol-avatar-img')) {
        var wrap = img.closest('.hm-pol-avatar');
        if (wrap && !wrap.classList.contains('is-failed')) {
          var nameEl = wrap.parentNode ? wrap.parentNode.querySelector('.hm-pol-artist-name') : null;
          var ch = nameEl ? String(nameEl.textContent || '').trim().charAt(0) : '';
          wrap.classList.add('is-failed');
          wrap.textContent = ch || '画';
        }
      } else if (img.classList && img.classList.contains('cover-avatar-img')) {
        var cell = img.closest('.cover-avatar-cell');
        if (cell && !cell.classList.contains('is-failed')) {
          cell.classList.add('is-failed');
          var frame = cell.querySelector('.cover-avatar-frame');
          if (frame) frame.innerHTML = '<span class="cover-avatar-fallback" aria-hidden="true">画</span>';
        }
      }
    } catch (e) { /* 头像兜底失败不影响页面 */ }
  }, true);

  window.FollowingUI = {
    version: '1.0.0',
    mount: mount,
    syncInbox: syncInbox,
    badgeHTML: badgeHTML,
    patchSidebarBadge: patchSidebarBadge,
    refresh: refreshInboxManual,
    // 只读调试快照（不用于业务写入）
    getState: function () {
      return {
        loaded: state.loaded, loading: state.loading, error: state.error, filter: state.filter,
        total: state.data ? state.data.total : 0, new_count: state.data ? state.data.new_count : 0,
        archived_count: state.data ? state.data.archived_count : 0,
        entries: state.data ? state.data.entries.length : 0,
        batch: state.batch ? { kind: state.batch.kind, running: state.batch.running, done: state.batch.done, total: state.batch.total, cancelled: state.batch.cancelled } : null
      };
    }
  };
})();
