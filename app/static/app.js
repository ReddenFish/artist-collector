/* ==========================================================================
   画师收集器 — app.js
   本地单页应用：画师档案 / 爬虫列表 / Eagle 档案 / 设置
   所有数据来自 app/server.py 的本地 API；不依赖任何外部资源。
   ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------------------
     基础常量
     ------------------------------------------------------------------------ */
  const NAV_ITEMS = [
    { route: 'artists', label: '画师档案', icon: 'users' },
    { route: 'following', label: '关注列表', icon: 'bookmark' },
    { route: 'crawler', label: '爬虫列表', icon: 'layers' },
    { route: 'eagle', label: 'Eagle 档案', icon: 'eagle' },
    { route: 'settings', label: '设置', icon: 'sliders' }
  ];
  const ROUTE_META = {
    home: { label: '馆藏首页' },
    artists: { label: '画师档案' },
    following: { label: '关注列表' },
    crawler: { label: '爬虫列表' },
    eagle: { label: 'Eagle 档案' },
    settings: { label: '设置' }
  };
  // Chrome 关注采集插件的本地目录（设置页插件卡 / 复制路径用）
  const FOLLOWING_EXTENSION_PATH = 'G:\\画师收集器\\extension';
  const GROUP_MAIN_FALLBACK = { artist: '插画师', outfit: '穿搭', coser: 'Coser', doll: '娃圈', game: '游戏/资讯' };
  const PLATFORM_LABELS = { pixiv: 'Pixiv', twitter: 'Twitter/X' };
  const DEFAULT_SOURCE_LABELS = { pixiv: 'Pixiv', twitter: 'Twitter/X' };
  const MAIN_TONES = ['forest', 'terracotta', 'gold', 'sage', 'ink', 'clay'];
  const CRAWLER_SOURCES = ['pixiv', 'twitter', 'gelbooru', 'artstation', 'bilibili', 'mihuashi', 'weibo', 'xiaohongshu'];
  const CRAWLER_SOURCE_LABELS = {
    pixiv: 'Pixiv', twitter: 'Twitter/X', gelbooru: 'Gelbooru',
    artstation: 'ArtStation', bilibili: 'Bilibili', mihuashi: '米画师',
    weibo: '微博', xiaohongshu: '小红书'
  };
  const CRAWLER_TARGET_HINTS = {
    pixiv: 'Pixiv 用户 ID（如 24048889）或主页链接',
    twitter: 'Twitter/X 账号（如 @AimeeSN7）或主页链接',
    gelbooru: 'Gelbooru 标签（空格分隔，如 1girl）',
    artstation: 'ArtStation 用户名（如 wlop）或主页链接',
    bilibili: 'Bilibili UID（纯数字）或空间链接',
    mihuashi: '米画师画师 ID（纯数字）或主页链接',
    weibo: '微博 UID（纯数字）或主页链接',
    xiaohongshu: '带 xsec_token 的单篇笔记链接（不支持主页）'
  };
  const CRAWLER_STATUS_LABELS = { ok: '已抓取', empty: '无作品', error: '失败', running: '抓取中', idle: '未抓取', never: '未抓取', pending: '排队中' };
  const CRAWLER_PHASE_LABELS = { start: '准备', prepare: '准备', scan: '扫描', discover: '发现作品', collect: '收集作品', fetch: '抓取', download: '下载', images: '下载图片', save: '保存', eagle: '同步 Eagle', done: '完成', error: '失败' };
  const CRAWLER_RENDER_LIMIT = 120;

  const icons = {
    home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6h5v6"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    'user-plus': '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6"/><path d="M22 11h-6"/>',
    users2: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    layers: '<path d="m12 2 10 5-10 5L2 7l10-5z"/><path d="m2 12 10 5 10-5"/><path d="m2 17 10 5 10-5"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
    sparkles: '<path d="m12 3 1.9 5.6L19.5 10l-5.6 1.4L12 17l-1.9-5.6L4.5 10l5.6-1.4L12 3z"/><path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.4-3.4"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    'chevron-left': '<path d="m15 18-6-6 6-6"/>',
    'chevron-right': '<path d="m9 18 6-6-6-6"/>',
    'chevron-up': '<path d="m18 15-6-6-6 6"/>',
    'arrow-right': '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
    'arrow-left': '<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>',
    'arrow-up-right': '<path d="M7 17 17 7"/><path d="M7 7h10v10"/>',
    'external-link': '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8z"/>',
    bookmark: '<path d="M19 21 12 16l-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    refresh: '<path d="M21 12a9 9 0 0 1-9 9 9 9 0 0 1-8.5-6"/><path d="M3 12a9 9 0 0 1 9-9 9 9 0 0 1 8.5 6"/><path d="M3 3v6h6"/><path d="M21 21v-6h-6"/>',
    'rotate-ccw': '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    check: '<path d="m5 12 5 5L20 7"/>',
    'check-circle': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    'x-circle': '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6"/><path d="m15 9-6 6"/>',
    'alert-triangle': '<path d="M10.3 3.8 2.2 18a2 2 0 0 0 1.8 3h16a2 2 0 0 0 1.8-3L13.7 3.8a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    tag: '<path d="M20.6 13.4 12 22l-9-9V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1"/>',
    tags: '<path d="M9 5H3v6l8.4 8.4a2 2 0 0 0 2.8 0l4.2-4.2a2 2 0 0 0 0-2.8L9 5z"/><circle cx="6.5" cy="8.5" r="1"/><path d="M14 3h7v7l-2 2"/>',
    plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'folder-open': '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v1H3z"/><path d="M3 10h18l-2 8H3z"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    'map-pin': '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 0 1 16 0z"/><circle cx="12" cy="10" r="3"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7"/>',
    terminal: '<path d="m4 17 6-5-6-5"/><path d="M12 19h8"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
    list: '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
    filter: '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8"/><path d="M7 3v5h8"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4"/><path d="M8 3v4"/><path d="M3 11h18"/>',
    eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
    inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/>',
    eagle: '<path d="M5 21c4.5-1.3 8.5-4.4 10.6-8.2"/><path d="M21 3c-6.2.6-11 3-13.7 6.6-1.4 1.8-2.2 4-2.3 6.2 3.8-.2 7.6-1.9 10-4.7"/><path d="m9 12 6-2"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    sliders: '<path d="M4 21v-7"/><path d="M4 10V3"/><path d="M12 21v-9"/><path d="M12 8V3"/><path d="M20 21v-5"/><path d="M20 12V3"/><path d="M1 14h6"/><path d="M9 8h6"/><path d="M17 16h6"/>',
    menu: '<path d="M3 6h18"/><path d="M3 12h18"/><path d="M3 18h18"/>',
    sort: '<path d="m3 16 4 4 4-4"/><path d="M7 20V4"/><path d="m21 8-4-4-4 4"/><path d="M17 4v16"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
    play: '<path d="m6 3 14 9-14 9z"/>',
    palette: '<circle cx="12" cy="12" r="9"/><circle cx="8" cy="10" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16" cy="10" r="1"/><circle cx="15.5" cy="15" r="1"/>',
    'trending-up': '<path d="m3 17 6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    'maximize': '<path d="M8 3H5a2 2 0 0 0-2 2v3"/><path d="M21 8V5a2 2 0 0 0-2-2h-3"/><path d="M3 16v3a2 2 0 0 0 2 2h3"/><path d="M16 21h3a2 2 0 0 0 2-2v-3"/>',
    'alert-circle': '<circle cx="12" cy="12" r="9"/><path d="M12 8v4"/><path d="M12 16h.01"/>'
    ,trash: '<path d="M3 6h18"/><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/>'
    ,'link-plus': '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/><path d="M17 15v6"/><path d="M14 18h6"/>'
  };
  function icon(name, cls) {
    const body = icons[name] || icons.info;
    return '<svg class="icon' + (cls ? ' ' + cls : '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }

  /* ------------------------------------------------------------------------
     通用工具
     ------------------------------------------------------------------------ */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function attr(v) { return esc(v); }
  function asArray(v) { return Array.isArray(v) ? v : []; }
  function uniq(list) {
    const out = [];
    const seen = new Set();
    (list || []).forEach(function (v) {
      const s = String(v == null ? '' : v).trim();
      if (s && !seen.has(s)) { seen.add(s); out.push(s); }
    });
    return out;
  }
  function imgUrl(ref) {
    if (!ref) return '';
    const text = String(ref).trim();
    if (!text) return '';
    if (/^(https?:|data:|blob:|\/)/i.test(text)) return text;
    return '/media/' + text.replace(/^\/+/, '');
  }
  function cssUrl(ref) {
    return "url('" + imgUrl(ref).replace(/'/g, '%27').replace(/\\/g, '%5C').replace(/"/g, '%22') + "')";
  }
  function basename(path) {
    if (!path) return '';
    const text = String(path).replace(/\\/g, '/');
    const idx = text.lastIndexOf('/');
    return idx >= 0 ? text.slice(idx + 1) : text;
  }
  function safeHref(url) {
    if (!url) return '';
    const text = String(url).trim();
    return /^https?:\/\//i.test(text) ? text : '';
  }
  function platformLabel(key) {
    const k = String(key || '');
    if (!k) return '未知平台';
    const src = sourceOptions().find(function (s) { return s.key === k; });
    return (src && src.label) || DEFAULT_SOURCE_LABELS[k] || PLATFORM_LABELS[k] || k;
  }
  function sourceOptions() {
    const s = store.settings || {};
    const sync = store.sync || {};
    const arr = (Array.isArray(s.sources_available) && s.sources_available.length) ? s.sources_available : (Array.isArray(sync.sources_available) ? sync.sources_available : []);
    const out = [];
    arr.forEach(function (it) {
      const key = (it && (it.key || it.value)) || '';
      if (key && !out.some(function (x) { return x.key === key; })) out.push({ key: key, label: it.label || DEFAULT_SOURCE_LABELS[key] || key });
    });
    Object.keys(DEFAULT_SOURCE_LABELS).forEach(function (key) {
      if (!out.some(function (x) { return x.key === key; })) out.push({ key: key, label: DEFAULT_SOURCE_LABELS[key] });
    });
    return out;
  }
  function sourceLabel(key) { return platformLabel(key); }

  function parseDate(value) {
    if (value == null || value === '') return null;
    if (value instanceof Date) return isNaN(value.getTime()) ? null : value;
    if (typeof value === 'number') return new Date(value < 1e12 ? value * 1000 : value);
    const text = String(value).trim();
    if (!text) return null;
    let d = new Date(text);
    if (isNaN(d.getTime())) d = new Date(text.replace(' ', 'T'));
    return isNaN(d.getTime()) ? null : d;
  }
  function serverNow() { return parseDate((store.settings && store.settings.now) || (store.sync && store.sync.now)) || new Date(); }
  function pad2(n) { return String(n).padStart(2, '0'); }
  function fmtInt(v) {
    const n = Number(v);
    return Number.isFinite(n) ? Math.round(n).toLocaleString('zh-CN') : '0';
  }
  function fmtCount(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return '0';
    if (Math.abs(n) >= 100000000) return (n / 100000000).toFixed(1).replace(/\.0$/, '') + '亿';
    if (Math.abs(n) >= 10000) return (n / 10000).toFixed(1).replace(/\.0$/, '') + '万';
    return Math.round(n).toLocaleString('zh-CN');
  }
  function fmtShort(value) {
    const d = parseDate(value);
    if (!d) return '';
    return pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }
  function fmtDate(value) {
    const d = parseDate(value);
    if (!d) return '—';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }
  function fmtDateTime(value) {
    const d = parseDate(value);
    if (!d) return '—';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }
  function fmtClock(value) {
    const d = parseDate(value);
    if (!d) return '';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }
  function fmtRelative(value) {
    const d = parseDate(value);
    if (!d) return '';
    const diff = Math.floor((serverNow().getTime() - d.getTime()) / 1000);
    if (diff < 0) return fmtShort(d);
    if (diff < 60) return '刚刚';
    if (diff < 3600) return Math.floor(diff / 60) + ' 分钟前';
    if (diff < 86400) return Math.floor(diff / 3600) + ' 小时前';
    if (diff < 86400 * 7) return Math.floor(diff / 86400) + ' 天前';
    return fmtShort(d);
  }
  function fmtNextRun(value) {
    const d = parseDate(value);
    if (!d) return '等待排期';
    const now = serverNow();
    const dayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    const targetDay = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    const hm = pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    const dayDiff = Math.round((targetDay - dayStart) / 86400000);
    if (dayDiff === 0) return '今天 ' + hm;
    if (dayDiff === 1) return '明天 ' + hm;
    if (dayDiff === -1) return '昨天 ' + hm;
    return pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + hm;
  }
  function fmtHours(hours) {
    const n = Number(hours);
    if (!Number.isFinite(n) || n <= 0) return '—';
    if (n >= 1 && Math.abs(n - Math.round(n)) < 0.0001) return Math.round(n) + ' 小时';
    const mins = Math.round(n * 60);
    if (mins < 60) return mins + ' 分钟';
    return n.toFixed(2).replace(/0+$/, '').replace(/\.$/, '') + ' 小时';
  }
  function fmtDuration(start, end) {
    const a = parseDate(start), b = parseDate(end);
    if (!a || !b) return '';
    const sec = Math.max(0, Math.round((b.getTime() - a.getTime()) / 1000));
    if (sec < 60) return sec + ' 秒';
    const min = Math.floor(sec / 60), rest = sec % 60;
    if (min < 60) return min + ' 分 ' + rest + ' 秒';
    return Math.floor(min / 60) + ' 小时 ' + (min % 60) + ' 分';
  }
  function triggerLabel(trigger) {
    const t = String(trigger || '');
    if (t === 'manual') return '手动同步';
    if (t === 'schedule' || t === 'scheduled' || t === 'timer') return '定时同步';
    if (t === 'startup') return '启动时同步';
    if (t === 'test') return '测试同步';
    return t ? t : '同步任务';
  }
  function daysToChinese(value) {
    if (!value) return '—';
    return String(value);
  }
  function worksOf(artist) {
    const raw = artist && (artist.representative_works || artist.works || artist.latest_works || artist.recent_works);
    return asArray(raw).filter(function (w) { return w && typeof w === 'object'; });
  }
  function stylesOf(artist) {
    return uniq(asArray(artist && artist.style_tags).map(function (t) { return typeof t === 'object' ? (t.value || t.name || t.label || '') : t; }));
  }
  /* 二级分类（内容题材 / 画风）与 style_tags 完全独立；无 sub_tags 视为空。 */
  function subTagsOf(artist) {
    return (window.Subcats && typeof window.Subcats.normalizeSubTags === 'function')
      ? window.Subcats.normalizeSubTags(artist && artist.sub_tags)
      : (Array.isArray(artist && artist.sub_tags) ? artist.sub_tags.slice() : []);
  }
  function genericTagsOf(artist) {
    return uniq(asArray(artist && artist.tags).map(function (t) { return typeof t === 'object' ? (t.value || t.name || t.label || '') : t; }));
  }
  function mainTagOf(artist) {
    const direct = artist && (artist.main_tag || artist.mainTag);
    if (direct) return String(direct);
    const cat = artist && artist.category;
    if (cat === '游戏/资讯') return '游戏';
    if (cat) return String(cat);
    const g = artist && artist.primary_group;
    if (g && GROUP_MAIN_FALLBACK[g]) return GROUP_MAIN_FALLBACK[g];
    return '未分类';
  }
  function artistIndex(artist) {
    return Number(artist && artist.following_order) || 9999;
  }
  function artistWorkLikes(artist) {
    const works = worksOf(artist);
    const sum = works.reduce(function (acc, w) { return acc + (Number(w && (w.likes || w.bookmarks || w.like_count)) || 0); }, 0);
    return sum || Number(artist && (artist.work_likes || artist.likes)) || 0;
  }
  function artistFollowers(artist) {
    const st = (artist && artist.stats) || {};
    return Number(st.followers != null ? st.followers : (artist && artist.followers)) || 0;
  }
  function isMasked(artist) { return !!(artist && artist.stats_masked === true); }
  function statOrDash(artist, key) {
    if (isMasked(artist) && key !== 'posted') return '—';
    const st = (artist && artist.stats) || {};
    let v = st[key];
    if (v == null && key === 'likes') v = st.likes_collects != null ? st.likes_collects : (artist && artist.work_likes);
    if (v == null && key === 'works') return String(worksOf(artist).length || Number(artist && artist.work_count) || 0);
    return Number(v || 0).toLocaleString('zh-CN');
  }
  function statRaw(artist, key) {
    if (isMasked(artist) && key !== 'posted') return 0;
    const st = (artist && artist.stats) || {};
    let v = st[key];
    if (v == null && key === 'likes') v = st.likes_collects != null ? st.likes_collects : (artist && artist.work_likes);
    return Number(v || 0);
  }
  function artistSearchText(artist) {
    const works = worksOf(artist).map(function (w) { return w.title || ''; }).join(' ');
    return [artist.name, artist.id, artist.bio, artist.location, platformLabel(artist.platform), mainTagOf(artist), stylesOf(artist).join(' '), genericTagsOf(artist).join(' '), works].join(' ').toLowerCase();
  }
  function artistMatchesQuery(artist, q) {
    const query = String(q || '').trim().toLowerCase();
    if (!query) return true;
    return query.split(/\s+/).every(function (part) { return artistSearchText(artist).indexOf(part) >= 0; });
  }
  function toneForMain(value) {
    const list = allMainTagValues();
    const i = list.indexOf(String(value || ''));
    return MAIN_TONES[(i < 0 ? 0 : i) % MAIN_TONES.length];
  }

  /* ------------------------------------------------------------------------
     API 访问
     ------------------------------------------------------------------------ */
  class ApiError extends Error {
    constructor(message, status, payload, code) {
      super(message || '请求失败');
      this.name = 'ApiError';
      this.status = status || 0;
      this.payload = payload || null;
      this.code = code || '';
    }
  }
  async function api(path, opts) {
    const options = opts || {};
    const init = { method: options.method || 'GET', headers: { 'Accept': 'application/json' } };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    if (options.signal) init.signal = options.signal;
    let response;
    try { response = await fetch(path, init); }
    catch (err) {
      if (err && err.name === 'AbortError') throw err;
      throw new ApiError('无法连接本地服务，请确认 app/server.py 正在运行。', 0, null, 'network_error');
    }
    let text = '';
    try { text = await response.text(); } catch (e) { text = ''; }
    let data = null;
    if (text) { try { data = JSON.parse(text); } catch (e) { data = null; } }
    const errField = data && data.error;
    const errCode = typeof errField === 'string' ? errField : (data && typeof data.code === 'string' ? data.code : '');
    if (!response.ok || (data && data.ok === false)) {
      const msg = (data && (data.message || (typeof errField === 'string' ? errField : ''))) || ('请求失败（HTTP ' + response.status + '）');
      throw new ApiError(msg, response.status, data, errCode);
    }
    if (data == null) throw new ApiError('服务返回了无法解析的数据。', response.status, null, 'bad_response');
    return data;
  }

  /* 所有站外链接统一交给本地服务打开；旧版服务没有该接口时退回新标签页。 */
  async function openUrl(url) {
    const href = safeHref(url);
    if (!href) return false;
    try {
      const res = await api('/api/open-url', { method: 'POST', body: { url: href } });
      if (res && res.ok === false) throw new Error('open_failed');
      return true;
    } catch (err) {
      try {
        const win = window.open(href, '_blank', 'noopener,noreferrer');
        if (win) return true;
      } catch (e2) { /* noop */ }
      showToast('无法打开链接', 'error');
      return false;
    }
  }

  /* ------------------------------------------------------------------------
     应用状态
     ------------------------------------------------------------------------ */
  const DEFAULT_FILTERS = { main: '全部', tag: '全部', platform: '全部', q: '', sort: 'order' };
  const store = {
    route: 'artists',
    catalog: { loaded: false, loading: false, error: null, items: [], facets: null, stats: null, promise: null },
    facets: null,
    stats: null,
    artistMap: {},
    filters: Object.assign({}, DEFAULT_FILTERS),
    filterError: '',
    eagleFolderQuery: '',
    settings: null,
    settingsDraft: null,
    settingsErrors: {},
    settingsSaving: false,
    settingsLoaded: false,
    settingsLoadError: null,
    syncLoaded: false,
    sync: null,
    eagle: null,
    eagleLoaded: false,
    eagleError: null,
    eagleLoading: false,
    eagleFolders: { loaded: false, loading: false, promise: null, error: '', available: false, rootFolderId: '', rootName: '', rootExists: null, folders: [], linkedCount: 0, loadedAt: 0 },
    crawlerAuth: { loaded: false, loading: false, promise: null, saving: false, unavailable: false, error: '', platforms: { pixiv: { configured: false, updated_at: '' }, twitter: { configured: false, updated_at: '' }, weibo: { configured: false, updated_at: '' } } },
    crawlerAuthInputs: { pixiv: '', twitter: '', weibo: '' },
    crawlerAuthManualOpen: false,
    crawlerLogin: null,
    actionBusy: { sync: false, eagle: false, refresh: false, save: false, import: false },
    drawer: null,
    drawerSeq: 0,
    lightbox: null,
    modal: null,
    toastSeq: 0,
    poll: { timer: null, busy: false, eagleSig: '', settingsSig: '', settingsLiveSig: '' },
    crawler: { loaded: false, loading: false, error: null, data: null, timer: null, busy: false, pendingToast: false, eagleWasRunning: false, pageRunning: false, pageEagle: false, pageEagleWait: 0 },
    crawlerDrawer: { timer: null, busy: false, artistId: '', stopped: false, lastRunning: false, lastEagle: false, lastRunExpect: false, expectPolls: 0, eagleWaitPolls: 0, result: null, showResult: false },
    lastFocused: null
  };

  function resetFilters() {
    store.filters = Object.assign({}, DEFAULT_FILTERS);
    store.filterError = '';
    if (window.Subcats && typeof window.Subcats.resetForFilters === 'function') window.Subcats.resetForFilters();
  }

  /* ------------------------------------------------------------------------
     数据规范化
     ------------------------------------------------------------------------ */
  function normalizeWork(w) {
    const raw = (w && typeof w === 'object') ? w : {};
    return {
      image: raw.image || raw.image_url || raw.cover || raw.url_image || raw.media || '',
      title: raw.title || raw.name || raw.desc || '未命名作品',
      likes: Number(raw.likes != null ? raw.likes : (raw.bookmarks != null ? raw.bookmarks : raw.like_count)) || 0,
      url: raw.url || raw.link || raw.work_url || '',
      id: raw.note_id || raw.work_id || raw.id || '',
      raw: raw
    };
  }
  function normalizeArtist(a) {
    const raw = (a && typeof a === 'object') ? a : {};
    const works = worksOf(raw).map(normalizeWork);
    const main = mainTagOf(raw);
    const styleTags = stylesOf(raw);
    const crawlerWorks = asArray(raw.crawler_works).map(normalizeCrawlerWork);
    const crawlerState = (raw.crawler_state && typeof raw.crawler_state === 'object') ? raw.crawler_state : {};
    return Object.assign({}, raw, {
      id: String(raw.id || raw.artist_id || ''),
      name: String(raw.name || raw.nickname || '未命名画师'),
      platform: String(raw.platform || ''),
      platform_label: raw.platform_label || platformLabel(raw.platform),
      avatar: raw.avatar || raw.avatar_url || '',
      bio: raw.bio || raw.description || '',
      location: raw.location || '',
      main_tag: main,
      category: raw.category || main,
      style_tags: styleTags,
      sub_tags: subTagsOf(raw),
      tags: genericTagsOf(raw),
      stats: (raw.stats && typeof raw.stats === 'object') ? raw.stats : {},
      representative_works: works,
      social_links: normalizeLinkList(raw.social_links),
      custom_links: normalizeLinkList(raw.custom_links),
      crawler_targets: normalizeCrawlerTargets(raw.crawler_targets || raw.targets),
      crawler_suggestions: normalizeCrawlerTargets(raw.crawler_suggestions || raw.suggestions),
      crawler_works: crawlerWorks,
      crawler_state: Object.assign({ status: '', message: '', count: crawlerWorks.length, updated_at: '', running: false }, crawlerState,
        raw.crawler_count != null && crawlerState.count == null ? { count: Number(raw.crawler_count) || 0 } : {}),
      crawler_count: Number(raw.crawler_count != null ? raw.crawler_count : (crawlerState.count != null ? crawlerState.count : crawlerWorks.length)) || 0,
      crawler_last: raw.crawler_last || crawlerState.updated_at || '',
      notes_note: raw.notes_note != null ? String(raw.notes_note) : '',
      aliases: asArray(raw.aliases),
      is_artist: raw.is_artist !== false
    });
  }
  function normalizeCrawlerWork(w) {
    const raw = (w && typeof w === 'object') ? w : {};
    return {
      key: String(raw.key || raw.id || raw.work_id || ''),
      id: String(raw.id || raw.work_id || raw.key || ''),
      source: String(raw.source || ''),
      source_label: String(raw.source_label || CRAWLER_SOURCE_LABELS[raw.source] || platformLabel(raw.source) || ''),
      title: raw.title != null ? String(raw.title) : '',
      image: raw.image || raw.image_url || raw.thumb || '',
      url: raw.url || raw.original_url || raw.link || '',
      // 查看器需要缩略图与远端原图地址；保留在顶层，原始数据仍留在 raw。
      thumb: raw.thumb || raw.thumbnail || raw.thumb_url || '',
      original_url: raw.original_url || raw.orig_url || raw.original || '',
      likes: Number(raw.likes != null ? raw.likes : raw.like_count) || 0,
      bookmarks: Number(raw.bookmarks != null ? raw.bookmarks : 0) || 0,
      created_at: raw.created_at || '',
      author: raw.author || '',
      raw: raw
    };
  }
  function normalizeCrawlerTargets(raw) {
    const src = (raw && typeof raw === 'object') ? raw : {};
    const out = {};
    CRAWLER_SOURCES.forEach(function (key) {
      out[key] = uniq(asArray(src[key]).map(function (v) {
        if (v && typeof v === 'object') return v.value || v.id || v.url || v.tag || '';
        return v;
      }));
    });
    return out;
  }
  /* 爬虫目标：访问链接生成 + 完整链接解析为规范目标值（纯前端，离线可用） */
  function crawlerUrlObj(value) {
    let v = String(value == null ? '' : value).trim();
    if (!v) return null;
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(v)) {
      if (/^(?:www\.|m\.|mobile\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d+)?(?:\/|$|\?)/i.test(v)) v = 'https://' + v.replace(/^\/+/, '');
      else return null;
    }
    try {
      const u = new URL(v);
      if (!u.hostname || u.hostname.indexOf('.') < 0) return null;
      return u;
    } catch (e) { return null; }
  }
  function crawlerDecodeSeg(s) {
    try { return decodeURIComponent(String(s || '')); } catch (e) { return String(s || ''); }
  }
  function crawlerTargetUrl(site, value) {
    const t = String(value == null ? '' : value).trim();
    if (!t) return '';
    const looksUrl = /^https?:\/\//i.test(t) || /^www\./i.test(t);
    if (looksUrl) return safeHref(/^www\./i.test(t) ? 'https://' + t : t) || '';
    const enc = encodeURIComponent(t);
    if (site === 'pixiv') return 'https://www.pixiv.net/users/' + encodeURIComponent(t.replace(/^@/, ''));
    if (site === 'twitter') return 'https://x.com/' + encodeURIComponent(t.replace(/^@+/, ''));
    if (site === 'gelbooru') return 'https://gelbooru.com/index.php?page=post&s=list&tags=' + encodeURIComponent(t);
    if (site === 'artstation') return 'https://www.artstation.com/' + enc;
    if (site === 'bilibili') return 'https://space.bilibili.com/' + encodeURIComponent(t.replace(/^@/, ''));
    if (site === 'mihuashi') return 'https://www.mihuashi.com/profiles/' + enc;
    if (site === 'weibo') return 'https://weibo.com/u/' + encodeURIComponent(t.replace(/^@/, ''));
    if (site === 'xiaohongshu') return 'https://www.xiaohongshu.com/user/profile/' + enc;
    return '';
  }
  function crawlerTargetValueList(site, raw) {
    const text = String(raw == null ? '' : raw).trim();
    if (!text) return [];
    if (site === 'xiaohongshu' && /^(?:https?:\/\/)?(?:www\.)?xiaohongshu\.com\//i.test(text) && !/\s/.test(text)) return [text];
    return text.split(/[\n,，;；、]+/).map(function (s) { return s.trim(); }).filter(Boolean).slice(0, 10);
  }
  function crawlerTargetUrls(site, raw) {
    return crawlerTargetValueList(site, raw).map(function (v) {
      return { value: v, url: crawlerTargetUrl(site, v) };
    }).filter(function (x) { return !!x.url; });
  }
  function normalizeCrawlerTargetValue(site, raw) {
    const text = String(raw == null ? '' : raw).trim();
    if (!text) return '';
    const u = crawlerUrlObj(text);
    if (!u) {
      // 与后端解析器保持一致：非链接输入也做轻量规范化（去除 @、数字 ID、Gelbooru tags=）。
      const stripped = text.replace(/^@+/, '');
      if (site === 'twitter') return /^[A-Za-z0-9_]{1,30}$/.test(stripped) ? stripped : text;
      if (site === 'artstation') return /^[A-Za-z0-9_][A-Za-z0-9_-]{0,39}$/.test(stripped) ? stripped : text;
      if (site === 'pixiv' || site === 'bilibili' || site === 'mihuashi' || site === 'weibo') {
        return /^\d{1,20}$/.test(stripped) ? stripped : text;
      }
      if (site === 'gelbooru' && /^tags=/i.test(text)) {
        const tagText = text.slice(5).replace(/\+/g, ' ').trim();
        try { return decodeURIComponent(tagText) || text; } catch (e) { return tagText || text; }
      }
      return text;
    }
    const host = u.hostname.toLowerCase();
    const segs = u.pathname.split('/').filter(Boolean).map(crawlerDecodeSeg);
    const seg0 = (segs[0] || '').toLowerCase();
    const seg1 = segs[1] || '';
    if (site === 'pixiv') {
      if (!/(^|\.)pixiv\.(net|com)$/i.test(host)) return text;
      const m = u.pathname.match(/(?:^|\/)(?:[a-z]{2}\/)?users\/(\d+)/i);
      if (m) return m[1];
      const id = u.searchParams.get('id') || u.searchParams.get('illust_id') || '';
      if (/^\d+$/.test(id)) return id;
      return text;
    }
    if (site === 'twitter') {
      if (!/(^|\.)(x|twitter)\.com$/i.test(host)) return text;
      let h = '';
      if (seg0 && ['home', 'i', 'intent', 'share', 'explore', 'notifications', 'messages', 'search', 'settings', 'login', 'signup', 'tos', 'privacy'].indexOf(seg0) < 0) h = segs[0];
      else if (u.searchParams.get('screen_name')) h = u.searchParams.get('screen_name');
      else if (u.searchParams.get('text')) {
        try { h = new URL('https://x.com/intent/follow?screen_name=' + u.searchParams.get('text')).searchParams.get('screen_name') || ''; } catch (e) { h = ''; }
      }
      h = h.replace(/^@+/, '');
      return /^[A-Za-z0-9_]{1,30}$/.test(h) ? h : text;
    }
    if (site === 'gelbooru') {
      if (!/(^|\.)gelbooru\.com$/i.test(host)) return text;
      const tags = u.searchParams.get('tags');
      if (tags != null && tags.trim() !== '') return tags.replace(/\+/g, ' ').trim();
      return text;
    }
    if (site === 'artstation') {
      if (!/(^|\.)artstation\.com$/i.test(host)) return text;
      const reserved = ['artwork', 'artworks', 'projects', 'project', 'contests', 'jobs', 'learning', 'marketplace', 'search', 'prints', 'blog', 'about', 'careers', 'help', 'profile', 'settings', 'notifications', 'messages', 'following', 'followers', 'collect', 'channels'];
      if ((seg0 === 'artists' || seg0 === 'users') && seg1) return seg1;
      if (segs[0] && reserved.indexOf(seg0) < 0) return segs[0];
      return text;
    }
    if (site === 'bilibili') {
      if (!/(^|\.)bilibili\.com$/i.test(host)) return text;
      if (/^space\.bilibili\.com$/i.test(host) && segs[0] && /^\d+$/.test(segs[0])) return segs[0];
      const m = u.pathname.match(/\/space\/(\d+)/i);
      if (m) return m[1];
      if (u.searchParams.get('mid') && /^\d+$/.test(u.searchParams.get('mid'))) return u.searchParams.get('mid');
      return text;
    }
    if (site === 'mihuashi') {
      if (!/(^|\.)mihuashi\.com$/i.test(host)) return text;
      // 后端只接受数字画师 ID（/profiles、/users、/artists 均可）；统一收敛为纯数字。
      if ((seg0 === 'profiles' || seg0 === 'users' || seg0 === 'artists') && /^\d{1,20}$/.test(seg1)) return String(parseInt(seg1, 10));
      return text;
    }
    if (site === 'weibo') {
      if (!/(^|\.)(weibo\.com|weibo\.cn|weibo\.cc)$/i.test(host)) return text;
      if (seg0 === 'u' || seg0 === 'profile') {
        if (/^\d{1,20}$/.test(seg1)) return String(parseInt(seg1, 10));
        return text;
      }
      if (segs[0] && /^\d{1,20}$/.test(segs[0])) return String(parseInt(segs[0], 10));
      // /n/<昵称> 无法匿名解析为 UID，保持原样交给后端给出明确校验提示。
      return text;
    }
    if (site === 'xiaohongshu') {
      if (!/(^|\.)xiaohongshu\.com$/i.test(host)) return text;
      if (/\/user\/profile\//i.test(u.pathname)) return u.protocol + '//' + u.hostname + u.pathname + u.search;
      return u.protocol + '//' + u.hostname + u.pathname + u.search;
    }
    return text;
  }
  function normalizeCrawlerTargetInput(site, raw) {
    const text = String(raw == null ? '' : raw).trim();
    if (!text) return '';
    if (site === 'xiaohongshu' && /^(?:https?:\/\/)?(?:www\.)?xiaohongshu\.com\//i.test(text) && !/\s/.test(text)) {
      return normalizeCrawlerTargetValue('xiaohongshu', text);
    }
    return text.split(/[\n,，;；、]+/).map(function (part) {
      return normalizeCrawlerTargetValue(site, part.trim());
    }).filter(Boolean).join(', ');
  }
  function normalizeLinkList(raw) {
    const out = [];
    asArray(raw).forEach(function (it) {
      let item = it;
      if (typeof it === 'string') item = { url: it };
      if (!item || typeof item !== 'object') return;
      let url = item.url || item.href || '';
      // 历史资料里偶有省略协议的链接，统一补全；非 http(s) 的链接直接丢弃。
      if (/^www\./i.test(String(url).trim())) url = 'https://' + String(url).trim();
      url = safeHref(url);
      if (!url) return;
      const label = String(item.label || item.name || item.title || '链接').trim() || '链接';
      out.push({ label: label.slice(0, 40), url: url });
    });
    return out;
  }
  function crawlerTargetCount(targets) {
    const t = normalizeCrawlerTargets(targets);
    return CRAWLER_SOURCES.reduce(function (n, k) { return n + t[k].length; }, 0);
  }
  function crawlerTargetsActive(a) {
    return !!(a && (a.crawler_active || crawlerTargetCount(a.crawler_targets) > 0));
  }
  function crawlerTargetBadgesHTML(targets, limit) {
    const t = normalizeCrawlerTargets(targets);
    const out = [];
    CRAWLER_SOURCES.forEach(function (key) {
      t[key].forEach(function (v) {
        out.push(`<span class="crawler-target" title="${attr(key + ':' + v)}"><b>${esc(key)}</b>:${esc(v)}</span>`);
      });
    });
    if (limit && out.length > limit) return out.slice(0, limit).join('') + `<span class="crawler-target crawler-target-more">+${out.length - limit}</span>`;
    return out.join('');
  }
  function normalizeFacetList(raw, opts) {
    const options = opts || {};
    const out = [];
    asArray(raw).forEach(function (it) {
      let value, label, count;
      if (it && typeof it === 'object') {
        value = it.value != null ? it.value : (it.key != null ? it.key : (it.name != null ? it.name : it.category));
        label = it.label != null ? it.label : (it.name != null ? it.name : value);
        count = it.count != null ? Number(it.count) : Number(it.artists != null ? it.artists : (it.total || 0));
      } else {
        value = it; label = it; count = 0;
      }
      if (value == null || value === '') return;
      value = String(value); label = String(label == null ? value : label);
      if (options.skipAll && (value === '全部' || value === 'all')) return;
      if (out.some(function (x) { return x.value === value; })) return;
      out.push({ value: value, label: label, count: Number.isFinite(count) ? count : 0 });
    });
    return out;
  }
  function normalizeFacets(raw) {
    const f = (raw && typeof raw === 'object') ? raw : {};
    const tagsSource = Array.isArray(f.tags) ? f.tags : (Array.isArray(f.style_tags) ? f.style_tags : []);
    const mainSource = Array.isArray(f.main_tags) ? f.main_tags : (Array.isArray(f.categories) ? f.categories : []);
    let mainTags = normalizeFacetList(mainSource, { skipAll: true });
    if (!mainTags.length) {
      const counts = {};
      store.catalog.items.forEach(function (a) { const m = mainTagOf(a); counts[m] = (counts[m] || 0) + 1; });
      mainTags = Object.keys(counts).map(function (k) { return { value: k, label: k, count: counts[k] }; });
    } else {
      // 旧数据 categories 可能包含细分类，仅保留真正的主标签；新 API 会直接给 main_tags
      if (!Array.isArray(f.main_tags)) mainTags = mainTags.filter(function (m) { return m.value === '未分类' || m.value === '插画师' || m.value === '穿搭' || m.value === 'Coser' || m.value === '娃圈' || m.value.indexOf('游戏') >= 0 || m.value === '资讯'; });
      const seen = {};
      mainTags.forEach(function (m) { seen[m.value] = true; });
      store.catalog.items.forEach(function (a) {
        const m = mainTagOf(a);
        if (!seen[m]) { seen[m] = true; const c = store.catalog.items.filter(function (x) { return mainTagOf(x) === m; }).length; mainTags.push({ value: m, label: m, count: c }); }
      });
      if (Array.isArray(f.main_tags)) {
        const vals = mainTags.map(function (x) { return x.value; });
        mainTags.forEach(function (m) { if (m.count === 0) m.count = store.catalog.items.filter(function (x) { return mainTagOf(x) === m.value; }).length; });
      }
    }
    let tags = normalizeFacetList(tagsSource, { skipAll: true });
    if (!tags.length) {
      const counts = {};
      store.catalog.items.forEach(function (a) { stylesOf(a).forEach(function (t) { counts[t] = (counts[t] || 0) + 1; }); });
      tags = Object.keys(counts).map(function (k) { return { value: k, label: k, count: counts[k] }; });
    }
    let fineTags = normalizeFacetList(Array.isArray(f.fine_tags) ? f.fine_tags : [], { skipAll: true });
    if (!fineTags.length) fineTags = tags;
    let byMain = {};
    if (f.fine_tags_by_main && typeof f.fine_tags_by_main === 'object' && !Array.isArray(f.fine_tags_by_main)) {
      Object.keys(f.fine_tags_by_main).forEach(function (k) { byMain[k] = normalizeFacetList(f.fine_tags_by_main[k], { skipAll: true }); });
    }
    if (!Object.keys(byMain).length) {
      store.catalog.items.forEach(function (a) {
        const m = mainTagOf(a);
        if (!byMain[m]) byMain[m] = [];
        stylesOf(a).forEach(function (t) {
          let it = byMain[m].find(function (x) { return x.value === t; });
          if (!it) { it = { value: t, label: t, count: 0 }; byMain[m].push(it); }
          it.count += 1;
        });
      });
      Object.keys(byMain).forEach(function (k) { byMain[k].sort(function (a, b) { return b.count - a.count || a.value.localeCompare(b.value, 'zh-Hans-CN'); }); });
    }
    let platforms = normalizeFacetList(Array.isArray(f.platforms) ? f.platforms : [], { skipAll: true });
    if (!platforms.length) {
      const counts = {};
      store.catalog.items.forEach(function (a) { counts[a.platform] = (counts[a.platform] || 0) + 1; });
      platforms = Object.keys(counts).map(function (k) { return { value: k, label: platformLabel(k), count: counts[k] }; });
    }
    return {
      main_tags: mainTags,
      fine_tags: fineTags,
      tags: tags,
      fine_tags_by_main: byMain,
      platforms: platforms,
      total: Number(f.total) || store.catalog.items.length,
      total_works: Number(f.total_works) || store.catalog.items.reduce(function (n, a) { return n + worksOf(a).length; }, 0)
    };
  }
  function normalizeStats(raw) {
    const s = (raw && typeof raw === 'object') ? raw : {};
    const items = store.catalog.items || [];
    const platforms = s.platforms && typeof s.platforms === 'object' && !Array.isArray(s.platforms) ? s.platforms : null;
    let platformCount = 0;
    if (platforms) platformCount = Object.keys(platforms).filter(function (k) { return Number(platforms[k]) > 0; }).length;
    else platformCount = (store.facets && store.facets.platforms ? store.facets.platforms.length : new Set(items.map(function (a) { return a.platform; })).size);
    const totalWorks = s.total_works != null ? Number(s.total_works) : items.reduce(function (n, a) { return n + worksOf(a).length; }, 0);
    return Object.assign({}, s, {
      total_artists: Number(s.total_artists != null ? s.total_artists : items.length) || 0,
      total_works: totalWorks || 0,
      total_followers: Number(s.total_followers) || 0,
      total_following: Number(s.total_following) || 0,
      platforms: platforms || {},
      platform_count: platformCount,
      last_updated: s.last_updated || s.generated_at || '',
      work_likes_total: Number(s.work_likes_total) || 0
    });
  }
  function loadCatalogIntoStore(res) {
    const items = asArray(res && (res.artists || res.items || res.data)).map(normalizeArtist);
    store.catalog.items = items;
    store.catalog.facetsRaw = res && res.facets;
    store.catalog.statsRaw = res && res.stats;
    store.facets = normalizeFacets(res && res.facets);
    store.stats = normalizeStats(res && res.stats);
    store.catalog.facets = store.facets;
    store.catalog.stats = store.stats;
    store.catalog.loaded = true;
    store.catalog.error = null;
    const map = {};
    items.forEach(function (a) { map[a.id] = a; });
    store.artistMap = map;
  }

  /* 主标签 / 细分标签 / 平台 / 排序 */
  function allMainTags() {
    const list = (store.facets && Array.isArray(store.facets.main_tags)) ? store.facets.main_tags.slice() : [];
    if (!list.length) {
      const counts = {};
      store.catalog.items.forEach(function (a) { const m = mainTagOf(a); counts[m] = (counts[m] || 0) + 1; });
      return Object.keys(counts).map(function (k) { return { value: k, label: k, count: counts[k] }; });
    }
    return list;
  }
  function allMainTagValues() {
    const vals = allMainTags().map(function (m) { return m.value; });
    if (vals.indexOf('未分类') < 0) vals.push('未分类');
    return vals;
  }
  function mainTagsWithCounts(main) {
    const base = store.facets && Array.isArray(store.facets.fine_tags_by_main) ? store.facets.fine_tags_by_main : {};
    const tags = (main && main !== '全部' && Array.isArray(base[main])) ? base[main] : ((store.facets && store.facets.fine_tags) || []);
    return tags.map(function (t) { return { value: t.value, label: t.label || t.value, count: Number(t.count) || 0 }; });
  }
  function fineCountMap(main) {
    const map = {};
    mainTagsWithCounts(main).forEach(function (t) { map[t.value] = t.count; });
    return map;
  }
  function platformFacets() {
    return (store.facets && Array.isArray(store.facets.platforms) && store.facets.platforms.length) ? store.facets.platforms : [];
  }
  function sortArtistList(list, sort) {
    const arr = list.slice();
    const cmpName = function (a, b) { return a.name.localeCompare(b.name, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' }); };
    switch (sort) {
      case 'name': arr.sort(cmpName); break;
      case 'likes': arr.sort(function (a, b) { return artistWorkLikes(b) - artistWorkLikes(a) || cmpName(a, b); }); break;
      case 'followers': arr.sort(function (a, b) { return artistFollowers(b) - artistFollowers(a) || cmpName(a, b); }); break;
      case 'works': arr.sort(function (a, b) { return worksOf(b).length - worksOf(a).length || artistWorkLikes(b) - artistWorkLikes(a); }); break;
      case 'updated': arr.sort(function (a, b) { return (parseDate(b.last_updated) || 0) - (parseDate(a.last_updated) || 0) || artistIndex(a) - artistIndex(b); }); break;
      default: arr.sort(function (a, b) { return artistIndex(a) - artistIndex(b) || cmpName(a, b); });
    }
    return arr;
  }
  function filteredArtists() {
    const f = store.filters;
    const list = store.catalog.items.filter(function (a) {
      if (f.main && f.main !== '全部' && mainTagOf(a) !== f.main) return false;
      if (f.tag && f.tag !== '全部' && stylesOf(a).indexOf(f.tag) < 0) return false;
      if (f.platform && f.platform !== '全部' && a.platform !== f.platform) return false;
      if (f.main === '插画师' && window.Subcats && window.Subcats.hasSelection() && !window.Subcats.matchesArtist(a)) return false;
      if (f.q && !artistMatchesQuery(a, f.q)) return false;
      return true;
    });
    return sortArtistList(list, f.sort);
  }
  function computeAllWorks() {
    const out = [];
    const all = sortArtistList(store.catalog.items, 'order');
    all.forEach(function (artist) {
      worksOf(artist).forEach(function (work, wi) {
        out.push({
          uid: artist.id + '::' + wi,
          work: work,
          artist: artist,
          artistId: artist.id,
          artistName: artist.name,
          main_tag: mainTagOf(artist),
          style_tags: stylesOf(artist),
          likes: Number(work.likes) || 0,
          title: work.title || '未命名作品',
          order: artistIndex(artist) * 1000 + wi
        });
      });
    });
    return out;
  }
  let allWorksCache = { key: '', items: [] };
  function allWorks() {
    const items = store.catalog.items;
    const key = items.length + ':' + (store.catalog.stats ? store.catalog.stats.total_works : '') + ':' + items.reduce(function (n, a) { return n + worksOf(a).length; }, 0);
    if (allWorksCache.key !== key) { allWorksCache = { key: key, items: computeAllWorks() }; }
    return allWorksCache.items;
  }

  /* ------------------------------------------------------------------------
     状态派生 / 公共展示
  ------------------------------------------------------------------------ */
  function getSyncInfo() {
    const s = store.settings || {};
    const y = store.sync || {};
    const sched = (y.scheduler && typeof y.scheduler === 'object' && Object.keys(y.scheduler).length) ? y.scheduler : (s.scheduler || {});
    const nested = s.sync && typeof s.sync === 'object' ? s.sync : {};
    const interval = s.interval_hours != null ? Number(s.interval_hours) : (y.interval_hours != null ? Number(y.interval_hours) : 12);
    return {
      enabled: s.enabled != null ? !!s.enabled : (y.sync_enabled != null ? !!y.sync_enabled : true),
      interval: Number.isFinite(interval) && interval > 0 ? interval : 12,
      nextRun: y.next_run || s.next_run || '',
      lastRun: y.last_run || s.last_run || '',
      running: !!(y.running || nested.running),
      schedulerAlive: sched.alive != null ? sched.alive === true : null,
      schedulerEnabled: sched.enabled !== false,
      scheduler: sched,
      syncEagle: s.sync_eagle != null ? !!s.sync_eagle : (y.sync_eagle_enabled != null ? !!y.sync_eagle_enabled : true),
      lastMessage: y.message || nested.message || '',
      lastOk: y.ok !== false && nested.ok !== false,
      trigger: y.trigger || '',
      sources: Array.isArray(y.sources) ? y.sources : (Array.isArray(s.sources) ? s.sources : []),
      startedAt: y.started_at || '',
      finishedAt: y.finished_at || '',
      exitCode: y.exit_code != null ? y.exit_code : null,
      error: y.error || sched.last_error || nested.error || '',
      history: Array.isArray(y.history) ? y.history : [],
      logTail: y.log_tail || '',
      logFile: y.log_file || '',
      eagleResult: y.eagle_result || '',
      lastTick: sched.last_tick || '',
      tickSeconds: sched.tick_seconds || null
    };
  }
  function isSyncRunning() { return !!(store.sync && store.sync.running); }
  function isEagleRunning() {
    const e = store.eagle || {};
    return !!((e.sync && e.sync.running) || e.running);
  }
  function syncChipInfo() {
    if (!store.syncLoaded && !store.settingsLoaded) return { tone: 'unknown', text: '同步状态读取中…', title: '正在读取同步状态' };
    if (isSyncRunning()) return { tone: 'running', text: '同步进行中…', title: '画师与作品正在后台同步，点击查看同步状态' };
    if (isEagleRunning()) return { tone: 'running', text: 'Eagle 同步中…', title: 'Eagle 正在同步文件夹与作品' };
    if (isCrawlerBusy()) return { tone: 'running', text: '爬虫抓取中…', title: '爬虫正在抓取完整作品，完成后会同步到 Eagle' };
    const info = getSyncInfo();
    if (!info.enabled) return { tone: 'off', text: '自动更新已关闭', title: '定时自动更新当前关闭，点击前往设置' };
    if (info.schedulerAlive === false) return { tone: 'warn', text: '定时线程未运行', title: '定时调度线程当前未运行，点击查看设置' };
    if (info.nextRun) return { tone: 'ok', text: '自动同步 · ' + fmtNextRun(info.nextRun), title: '下次定时更新：' + fmtDateTime(info.nextRun) };
    return { tone: 'warn', text: '自动同步待排期', title: '尚未生成下次运行时间，点击前往设置' };
  }
  function eagleStateData() { return (store.eagle && store.eagle.state && typeof store.eagle.state === 'object') ? store.eagle.state : null; }
  function eagleFolderCount(eState) {
    const s = eState || eagleStateData() || {};
    if (Array.isArray(s.folders)) return s.folders.length;
    return Number(s.folders_imported) || 0;
  }
  function eagleWorksCount(eState) {
    const s = eState || eagleStateData() || {};
    if (s.items_imported != null) return Number(s.items_imported) || 0;
    if (Array.isArray(s.folders)) return s.folders.reduce(function (n, f) { return n + (Number(f && (f.count || f.work_count)) || 0); }, 0);
    return 0;
  }
  function eagleHealthy() {
    const e = store.eagle || {};
    const state = eagleStateData();
    if (e.available === false) return false;
    if (e.error) return false;
    if (state && state.status && state.status !== 'ok') return false;
    return true;
  }
  function eaglePillInfo() {
    const e = store.eagle || {};
    if (!store.eagleLoaded) return { tone: 'muted', text: '读取中…' };
    if (isEagleRunning()) return { tone: 'running', text: '同步中…' };
    if (!eagleHealthy()) return { tone: 'warn', text: '连接异常' };
    const state = eagleStateData();
    if (state && eagleFolderCount(state) > 0) return { tone: 'ok', text: '已同步' };
    if (state) return { tone: 'warn', text: '待同步' };
    return { tone: 'muted', text: '暂无数据' };
  }
  function eagleHomeLine() {
    const state = eagleStateData();
    if (isEagleRunning()) return 'Eagle 同步中…';
    if (!store.eagleLoaded) return '读取 Eagle 状态…';
    if (!eagleHealthy()) return 'Eagle 连接异常，点击查看';
    if (!state) return '暂无 Eagle 同步记录';
    return eagleFolderCount(state) + ' 个文件夹 · ' + fmtInt(eagleWorksCount(state)) + ' 件作品';
  }
  function homeNextLine(info) {
    if (isSyncRunning()) return '正在同步 · 后台运行中';
    if (!info.enabled) return '自动更新已关闭';
    if (info.schedulerAlive === false) return '定时线程未运行';
    if (info.nextRun) return fmtNextRun(info.nextRun);
    return '等待调度器排期';
  }
  function glyphOf(name) {
    const text = String(name == null ? '' : name).trim();
    if (!text) return '画';
    const first = Array.from(text)[0];
    return /[a-z0-9]/i.test(first) ? first.toUpperCase() : first;
  }
  function avatarHTML(artist, cls) {
    const name = artist && artist.name ? artist.name : '画师';
    const avatar = artist && artist.avatar ? String(artist.avatar) : '';
    const fallback = `<span class="img-fallback" aria-hidden="true"><span class="fallback-glyph">${esc(glyphOf(name))}</span></span>`;
    const image = avatar ? `<img class="media-img" src="${attr(imgUrl(avatar))}" alt="${attr(name)} 的头像" loading="lazy" decoding="async" data-media data-avatar>` : '';
    return `<span class="${cls || 'avatar'} media-frame">${image}${fallback}</span>`;
  }
  function frameHTML(work, opts) {
    const o = opts || {};
    const title = work && work.title ? work.title : '作品';
    const image = work && work.image ? `<img class="media-img" src="${attr(imgUrl(work.image))}" alt="${attr(o.alt || title)}" loading="${o.eager ? 'eager' : 'lazy'}" decoding="async" data-media>` : '';
    const note = o.note ? '<span class="fallback-note">作品暂不可见</span>' : '';
    return `<span class="media-frame ${o.cls || ''}">${image}<span class="img-fallback" aria-hidden="true"><span class="fallback-glyph">${esc(glyphOf(title))}</span>${note}</span></span>`;
  }
  function stylePillsHTML(tags, main, max) {
    const list = asArray(tags).filter(Boolean);
    const counts = fineCountMap(main || '全部');
    const shown = list.slice(0, max || 4);
    if (!shown.length) return '<span class="style-empty-note">细分标签待补</span>';
    return shown.map(function (t) {
      const c = counts[t];
      return `<span class="style-pill"><span class="hash">#</span>${esc(t)}${c != null ? `<i>${fmtInt(c)}</i>` : ''}</span>`;
    }).join('') + (list.length > shown.length ? `<span class="style-pill more">+${list.length - shown.length}</span>` : '');
  }
  function platformBadge(a) {
    const label = a && (a.platform_label || platformLabel(a.platform));
    return `<span class="platform-tag source-badge"><span class="platform-dot"></span>${esc(label || '未知来源')}</span>`;
  }
  function topLikedWorks(n) {
    return allWorks().slice().sort(function (a, b) { return (b.likes || 0) - (a.likes || 0) || a.order - b.order; }).slice(0, n);
  }
  function homeArtistPicks(n) {
    return store.catalog.items.slice().sort(function (a, b) { return (a.order || 0) - (b.order || 0); }).slice(0, n);
  }
  function visibleMainTags() {
    const list = allMainTags().filter(function (m) { return m.count > 0 || m.value !== '未分类'; });
    return list.length ? list : allMainTags();
  }
  function loadingBlock(label) {
    return `<div class="hm-skel is-cold" aria-live="polite"><span class="mini-spinner" aria-hidden="true"></span><span class="hm-skel-title">${esc(label || '加载中…')}</span></div>`;
  }

  /* ------------------------------------------------------------------------
     外框：顶栏（品牌 + 横向主导航 + 右侧操作）
  ------------------------------------------------------------------------ */
  function renderSidebar(prevNav) {
    const el = document.getElementById('sidebar');
    if (!el) return;
    const prevKey = prevNav && prevNav.key ? prevNav.key : '';
    const prevScroll = prevNav && typeof prevNav.scrollLeft === 'number' ? prevNav.scrollLeft : 0;
    const current = store.route || 'artists';
    const artistsCount = store.catalog.items.length || 0;
    const crawlerCount = (store.crawler.data && store.crawler.data.counts && store.crawler.data.counts.artists != null)
      ? Number(store.crawler.data.counts.artists) || 0
      : store.catalog.items.filter(crawlerTargetsActive).length;
    const navItem = function (item) {
      const active = current === item.route;
      let tail = '';
      if (item.route === 'artists') tail = `<span class="nav-badge">${fmtInt(artistsCount)}</span>`;
      else if (item.route === 'following') tail = (window.FollowingUI && typeof window.FollowingUI.badgeHTML === 'function') ? window.FollowingUI.badgeHTML() : '';
      else if (item.route === 'crawler') tail = crawlerCount ? `<span class="nav-badge">${fmtInt(crawlerCount)}</span>` : '';
      return `<a class="nav-item${active ? ' is-active' : ''}" href="#/${item.route}" data-nav="${item.route}"${active ? ' aria-current="page"' : ''}><span class="nav-icon">${icon(item.icon)}</span><span class="nav-label">${esc(item.label)}</span>${tail}</a>`;
    };
    el.innerHTML = NAV_ITEMS.map(navItem).join('');
    /* 窄屏下导航可横向滚动：路由切换后让当前项进入可视区；同一路由的
       顶栏重绘则保留用户手动滚动的位置，避免轮询把导航滚回起点。 */
    if (el.scrollWidth > el.clientWidth + 1) {
      const active = el.querySelector('.nav-item[aria-current="page"]');
      if (active && prevKey && active.getAttribute('data-nav') === prevKey) {
        el.scrollLeft = prevScroll;
      } else if (active) {
        const box = el.getBoundingClientRect();
        const item = active.getBoundingClientRect();
        if (item.left < box.left || item.right > box.right) {
          el.scrollLeft += ((item.left + item.right) - (box.left + box.right)) / 2;
        }
      }
    }
  }

  function renderTopbar() {
    const el = document.getElementById('topbar');
    if (!el) return;
    const chip = syncChipInfo();
    const busy = isSyncRunning() || isEagleRunning() || !!(store.crawler.data && store.crawler.data.running);
    el.innerHTML = `<a class="brand" href="#/artists" aria-label="画师收集器">
        <span class="brand-mark" aria-hidden="true">${icon('layers')}</span>
        <span class="brand-text"><span class="brand-name">画师收集器</span></span>
      </a>
      <nav id="sidebar" class="nav sidebar-nav" aria-label="主导航"></nav>
      <div class="topbar-right">
        <button type="button" class="sidebar-add-btn topbar-add-btn" data-action="open-import" aria-label="添加画师" title="添加画师">${icon('user-plus')}<span class="topbar-add-text">添加画师</span></button>
        <div class="topbar-actions">
          <a class="sync-chip tone-${chip.tone}" href="#/settings" title="${attr(chip.title)}">${icon(busy ? 'refresh' : 'clock', 'icon-sm' + (busy ? ' is-spin' : ''))}<span class="sync-chip-text">${esc(chip.text)}</span><span class="sync-chip-dot" aria-hidden="true"></span></a>
          <button type="button" class="icon-btn topbar-refresh" data-action="refresh-all" aria-label="刷新" title="刷新"${store.actionBusy.refresh ? ' disabled' : ''}>${icon('refresh', 'icon-sm' + (store.actionBusy.refresh ? ' is-spin' : ''))}</button>
        </div>
      </div>`;
  }

  function renderChrome() {
    document.body.dataset.route = store.route || 'artists';
    const meta = ROUTE_META[store.route] || ROUTE_META.artists;
    document.title = meta.label + ' · 画师收集器';
    const oldNav = document.getElementById('sidebar');
    const oldActive = oldNav ? oldNav.querySelector('.nav-item[aria-current="page"]') : null;
    const navState = {
      key: oldActive ? oldActive.getAttribute('data-nav') : '',
      scrollLeft: oldNav ? oldNav.scrollLeft : 0
    };
    renderTopbar();
    renderSidebar(navState);
  }

  /* ------------------------------------------------------------------------
     首页
  ------------------------------------------------------------------------ */
  function renderHomeView() {
    if (!store.catalog.loaded) return loadingBlock('正在整理馆藏…');
    const st = store.stats || normalizeStats({});
    const artists = store.catalog.items;
    const info = getSyncInfo();
    const mains = visibleMainTags();
    const heroPicks = topLikedWorks(3);
    const picks = homeArtistPicks(6);
    const showcase = topLikedWorks(6);
    const platformCount = st.platform_count != null ? st.platform_count : platformFacets().length;
    const updated = st.last_updated || '';
    const eagleState = eagleStateData();
    const eaglePill = eaglePillInfo();
    const eagleName = eagleState && eagleState.root_folder ? eagleState.root_folder : 'Eagle Library';
    const eagleRootId = eagleState && eagleState.root_folder_id ? eagleState.root_folder_id : '';
    const eagleUpdated = eagleState && eagleState.last_sync ? eagleState.last_sync : '';
    const running = isSyncRunning();
    const eagleRunning = isEagleRunning();
    const eagleStateError = (store.eagle && store.eagle.error) || (!eagleHealthy() ? '无法连接 Eagle 或状态读取失败。' : '');
    const heroStat = function (value, unit, label) {
      return `<div class="hm-stat"><dt>${esc(label)}</dt><dd><b>${esc(value)}</b><span>${esc(unit)}</span></dd></div>`;
    };
    const mainCards = mains.map(function (m, i) {
      const tone = toneForMain(m.value);
      const sample = artists.filter(function (a) { return mainTagOf(a) === m.value; }).slice(0, 3);
      const fine = mainTagsWithCounts(m.value).slice(0, 3);
      return `<a class="hm-main-card tone-${tone}" href="#/artists?main=${encodeURIComponent(m.value)}" aria-label="查看主标签 ${attr(m.label || m.value)} 的画师">
        <span class="hm-main-no">${pad2(i + 1)}</span>
        <span class="hm-main-body">
          <span class="hm-main-name">${esc(m.label || m.value)}</span>
          <span class="hm-main-count"><b>${fmtInt(m.count)}</b> 位画师</span>
          <span class="hm-main-fine">${fine.length ? fine.map(function (f) { return `<span>#${esc(f.value)} <i>${f.count}</i></span>`; }).join('') : '<span>细分标签整理中</span>'}</span>
        </span>
        <span class="hm-main-side">
          <span class="hm-main-avatars">${sample.map(function (a) { return avatarHTML(a, 'avatar avatar-xs'); }).join('')}</span>
          <span class="hm-main-arrow">${icon('arrow-up-right')}</span>
        </span>
      </a>`;
    }).join('');
    const pickCards = picks.map(function (a) {
      const works = worksOf(a);
      const tags = stylesOf(a);
      const main = mainTagOf(a);
      const tone = toneForMain(main);
      const loc = a.location ? `<span class="hm-artist-loc">${esc(a.location)}</span>` : '';
      return `<article class="hm-artist-card tone-${tone}" data-action="open-artist" data-id="${attr(a.id)}" tabindex="0" role="button" aria-label="打开画师 ${attr(a.name)} 的档案">
        <div class="hm-artist-head">
          ${avatarHTML(a, 'avatar hm-artist-avatar')}
          <div class="hm-artist-id">
            <span class="hm-artist-kicker">${icon('bookmark', 'icon-xs')} 馆藏 #${pad2(a.order != null ? a.order : 0)}</span>
            <h3 class="hm-artist-name">${esc(a.name)}</h3>
            <span class="hm-artist-meta"><span class="badge badge-cat">${esc(main)}</span>${platformBadge(a)}${loc}</span>
          </div>
          <span class="hm-artist-arrow">${icon('arrow-up-right', 'icon-sm')}</span>
        </div>
        <div class="hm-artist-strip" style="--strip:${Math.max(1, Math.min(6, works.length))}">
          ${works.length ? works.slice(0, 6).map(function (w) { return `<span class="hm-strip-cell">${frameHTML(w, { cls: 'hm-strip-frame' })}</span>`; }).join('') : '<span class="hm-strip-empty">暂无代表作品</span>'}
        </div>
        <p class="hm-artist-bio${a.bio ? '' : ' is-empty'}">${esc(a.bio || '这位画师还没有写下简介。')}</p>
        <div class="hm-artist-foot">
          <span class="hm-artist-tags">${stylePillsHTML(tags, '全部', 3)}</span>
          <span class="hm-artist-cta">查看档案 ${icon('arrow-right', 'icon-xs')}</span>
        </div>
      </article>`;
    }).join('');
    const showcaseCards = showcase.map(function (g) {
      const title = g.title || g.work.title || '未命名作品';
      return `<button type="button" class="hm-work" data-action="open-lightbox" data-scope="home" data-uid="${attr(g.uid)}" aria-label="查看作品：${attr(title)}">
        ${frameHTML(g.work, { cls: 'hm-work-frame', note: true })}
        <span class="hm-work-shade"></span>
        <span class="hm-work-top"><span class="hm-work-tag">${esc(g.main_tag || '未分类')}</span><span class="hm-work-likes">${icon('heart', 'icon-xs')}${fmtCount(g.likes || 0)}</span></span>
        <span class="hm-work-info"><span class="hm-work-title">${esc(title)}</span><span class="hm-work-artist">${esc(g.artistName)}<i>·</i>${esc(g.platform_label || platformLabel(g.platform))}</span></span>
      </button>`;
    }).join('');

    return `<div class="hm-view hm-home">
      <section class="hm-hero" aria-labelledby="hmHeroTitle">
        <div class="hm-hero-copy">
          <div class="hm-eyebrow"><span class="hm-eyebrow-line"></span><span>PRIVATE COLLECTION</span><span class="hm-eyebrow-dot"></span><span>本地馆藏</span><span class="hm-eyebrow-year">${esc(String(serverNow().getFullYear()))}</span></div>
          <h1 class="hm-title" id="hmHeroTitle">把喜欢的画师，<br><em>慢慢收进自己的馆藏。</em></h1>
          <p class="hm-lead">从插画师到穿搭、Coser、娃圈与游戏资讯，把散落在不同平台的心动画师，整理成一座只属于你的私人档案馆。每一张代表作、每一个标签，都在这里被认真收藏。</p>
          <div class="hm-actions">
            <a class="hm-btn hm-btn-primary" href="#/artists">${icon('users', 'icon-sm')}<span>进入画师档案</span>${icon('arrow-right', 'icon-sm')}</a>
            <a class="hm-btn hm-btn-ghost" href="#/following">${icon('heart', 'icon-sm')}<span>查看关注列表</span></a>
            <button type="button" class="hm-btn hm-btn-text" data-action="open-import">${icon('plus', 'icon-sm')}<span>添加画师</span></button>
          </div>
          <dl class="hm-stats">
            ${heroStat(fmtInt(st.total_artists), '位', '在册画师')}
            ${heroStat(fmtInt(st.total_works), '件', '收录作品')}
            ${heroStat(fmtInt(mains.length), '类', '主标签')}
            ${heroStat(fmtInt(platformCount), '个', '来源平台')}
          </dl>
        </div>
        <div class="hm-hero-art" aria-label="馆藏代表作拼贴">
          <div class="hm-collage">
            ${heroPicks.map(function (g, i) {
              const title = g.title || g.work.title || '未命名作品';
              const artistAvatar = (g.artist && g.artist.avatar) ? imgUrl(g.artist.avatar) : '';
              const artistCap = `<span class="hm-pol-artist">${artistAvatar ? `<span class="hm-pol-avatar" aria-hidden="true"><img class="hm-pol-avatar-img" src="${attr(artistAvatar)}" alt="" loading="lazy" decoding="async"></span>` : ''}<span class="hm-pol-artist-name">${esc(g.artistName)}</span></span>`;
              return `<button type="button" class="hm-polaroid hm-p${i + 1}" data-action="open-lightbox" data-scope="home" data-uid="${attr(g.uid)}" aria-label="查看代表作：${attr(title)}">
                ${frameHTML(g.work, { cls: 'hm-polaroid-frame', eager: true })}
                <span class="hm-polaroid-cap"><span class="hm-pol-title">${esc(title)}</span>${artistCap}</span>
              </button>`;
            }).join('')}
            <span class="hm-stamp" aria-hidden="true"><span class="hm-stamp-small">ARTIST</span><b class="hm-stamp-big">画师</b><span class="hm-stamp-line"></span><span class="hm-stamp-small">ARCHIVE</span><span class="hm-stamp-no">NO. ${esc(String(st.total_artists || 0).padStart(3, '0'))}</span></span>
            <span class="hm-art-count" aria-hidden="true"><b>${fmtInt(st.total_works)}</b><span>WORKS<br>COLLECTED</span></span>
          </div>
        <div class="hm-art-caption"><span class="hm-art-caption-line"></span><span>${icon('heart', 'icon-xs')} 取自真实馆藏的代表作 · 六图精选</span><a href="#/artists">全部画师 ${icon('arrow-right', 'icon-xs')}</a></div>
        </div>
      </section>

      <div class="hm-ticker" aria-label="馆藏更新状态">
        <div class="hm-ticker-cell"><span class="hm-t-label">${icon('calendar', 'icon-xs')} 最近整理</span><b>${updated ? esc(fmtShort(updated)) : '尚未同步'}</b></div>
        <span class="hm-ticker-dot" aria-hidden="true"></span>
        <div class="hm-ticker-cell"><span class="hm-t-label">${icon('clock', 'icon-xs')} 下次定时更新</span><b>${esc(homeNextLine(info))}</b></div>
        <span class="hm-ticker-dot" aria-hidden="true"></span>
        <div class="hm-ticker-cell"><span class="hm-t-label">${icon('eagle', 'icon-xs')} Eagle 同步</span><b>${esc(eagleHomeLine())}</b></div>
        <span class="hm-ticker-spacer"></span>
        <a class="hm-ticker-link" href="#/settings">同步与设置 ${icon('arrow-right', 'icon-xs')}</a>
      </div>

      <section class="hm-section hm-main-section" aria-labelledby="hmMainTitle">
        <div class="hm-section-head">
          <div class="hm-sec-copy"><span class="hm-sec-kicker">COLLECTIONS BY MAIN TAG</span><h2 class="hm-sec-title" id="hmMainTitle">按主标签，浏览馆藏</h2></div>
          <a class="hm-sec-link" href="#/artists">全部画师 ${icon('arrow-right', 'icon-sm')}</a>
        </div>
        <div class="hm-main-grid">${mainCards || '<p class="hm-inline-empty">暂无主标签数据。</p>'}</div>
      </section>

      <section class="hm-section hm-artists-section" aria-labelledby="hmArtistsTitle">
        <div class="hm-section-head">
          <div class="hm-sec-copy"><span class="hm-sec-kicker">CURATED ARTISTS</span><h2 class="hm-sec-title" id="hmArtistsTitle">精选画师<span class="hm-sec-note">按馆藏顺序</span></h2></div>
          <a class="hm-sec-link" href="#/artists?sort=order">查看全部 ${fmtInt(st.total_artists)} 位 ${icon('arrow-right', 'icon-sm')}</a>
        </div>
        <div class="hm-artist-grid">${pickCards || '<p class="hm-inline-empty">还没有画师档案。</p>'}</div>
      </section>

      <section class="hm-section hm-workspace" aria-labelledby="hmWorksTitle">
        <div class="hm-section-head">
          <div class="hm-sec-copy"><span class="hm-sec-kicker">SELECTED WORKS &amp; LIVE STATUS</span><h2 class="hm-sec-title" id="hmWorksTitle">代表作精选<span class="hm-sec-note">按获赞排序</span></h2></div>
          <a class="hm-sec-link" href="#/artists">进入画师档案 ${icon('arrow-right', 'icon-sm')}</a>
        </div>
        <div class="hm-workspace-grid">
          <div class="hm-showcase">${showcaseCards || '<p class="hm-inline-empty">暂无作品预览。</p>'}</div>
          <aside class="hm-status-col" aria-label="同步状态摘要">
            <div class="hm-status-card hm-next-card${running ? ' is-running' : ''}">
              <div class="hm-status-head"><span class="hm-status-icon">${icon('clock', 'icon-sm')}</span><span class="hm-status-kicker">NEXT RUN</span><span class="hm-pill tone-${running ? 'running' : (info.enabled && info.schedulerAlive !== false ? 'ok' : 'warn')}">${running ? '同步中' : (!info.enabled ? '已关闭' : (info.schedulerAlive === false ? '未运行' : '已排期'))}</span></div>
              <h3 class="hm-status-title">下次定时更新</h3>
              <div class="hm-status-value">${esc(homeNextLine(info))}</div>
              <p class="hm-status-desc">${info.enabled ? `每 ${esc(fmtHours(info.interval))}自动同步画师与作品${info.syncEagle ? '，并同步 Eagle 档案' : ''}。` : '自动更新目前关闭；你仍然可以手动更新数据。'}</p>
              <div class="hm-status-actions">
                <button type="button" class="hm-btn hm-btn-primary hm-btn-sm${running || store.actionBusy.sync ? ' is-busy' : ''}" data-action="trigger-sync"${running || store.actionBusy.sync ? ' disabled' : ''}>${icon(running ? 'refresh' : 'rotate-ccw', 'icon-sm' + (running || store.actionBusy.sync ? ' is-spin' : ''))}<span>${running ? '同步进行中…' : (store.actionBusy.sync ? '正在启动…' : '立即更新数据')}</span></button>
                <a class="hm-status-link" href="#/settings">调整频率 ${icon('arrow-right', 'icon-xs')}</a>
              </div>
            </div>
            <div class="hm-status-card hm-eagle-card${eagleRunning ? ' is-running' : ''}">
              <div class="hm-status-head"><span class="hm-status-icon">${icon('eagle', 'icon-sm')}</span><span class="hm-status-kicker">EAGLE ARCHIVE</span><span class="hm-pill tone-${eaglePill.tone}">${esc(eaglePill.text)}</span></div>
              <h3 class="hm-status-title">${esc(eagleName)}</h3>
              <div class="hm-eagle-id">${icon('folder', 'icon-xs')}<span>${eagleRootId ? esc(eagleRootId) : '尚未建立 Eagle 根文件夹'}</span></div>
              <div class="hm-eagle-metrics">
                <div><b>${eagleState ? fmtInt(eagleFolderCount(eagleState)) : '—'}</b><span>画师文件夹</span></div>
                <div><b>${eagleState ? fmtInt(eagleWorksCount(eagleState)) : '—'}</b><span>已同步作品</span></div>
                <div><b>${eagleUpdated ? esc(fmtShort(eagleUpdated)) : '—'}</b><span>最近同步</span></div>
              </div>
              ${eagleStateError ? `<p class="hm-status-error">${icon('alert-triangle', 'icon-xs')}<span>${esc(eagleStateError)}</span></p>` : `<p class="hm-status-desc">${esc(eagleState && eagleState.message ? eagleState.message : '将画师档案同步为 Eagle 文件夹与作品，方便在同一处浏览与整理。')}</p>`}
              <div class="hm-status-actions">
                <button type="button" class="hm-btn hm-btn-dark hm-btn-sm${eagleRunning || store.actionBusy.eagle ? ' is-busy' : ''}" data-action="trigger-eagle-sync"${eagleRunning || store.actionBusy.eagle ? ' disabled' : ''}>${icon(eagleRunning ? 'refresh' : 'rotate-ccw', 'icon-sm' + (eagleRunning || store.actionBusy.eagle ? ' is-spin' : ''))}<span>${eagleRunning ? 'Eagle 同步中…' : (store.actionBusy.eagle ? '正在启动…' : '立即同步 Eagle')}</span></button>
                <a class="hm-status-link" href="#/eagle">打开 Eagle 档案 ${icon('arrow-right', 'icon-xs')}</a>
              </div>
            </div>
            <div class="hm-local-note">${icon('shield', 'icon-xs')}<span>所有数据都保存在这台电脑的本地档案库中，不会上传云端。</span></div>
          </aside>
        </div>
      </section>
      <footer class="hm-footline"><span>画师收集器 · 本地私人馆藏</span><span class="hm-footline-line"></span><span>共 ${fmtInt(st.total_artists)} 位画师 · ${fmtInt(st.total_works)} 件作品</span><a href="#/settings">${icon('sliders', 'icon-xs')} 设置</a></footer>
    </div>`;
  }

  /* ------------------------------------------------------------------------
     画师档案
  ------------------------------------------------------------------------ */
  function artistCardHTML(a, index) {
    const main = mainTagOf(a);
    const tone = toneForMain(main);
    const works = worksOf(a);
    const tags = stylesOf(a);
    const masked = isMasked(a);
    const badge = `<span class="badge card-main-badge tag-pill">${esc(main)}</span>`;
    // 封面六格全部留给作品；头像移至信息区姓名旁的小圆头像（无作品时仍用头像/首字兜底）。
    const sample = works.slice(0, 6);
    const cover = sample.length
      ? `<div class="cover-grid six" style="--n:${sample.length}">${sample.map(function (w) { return `<span class="cover-cell">${frameHTML(w, { cls: 'cover-frame' })}</span>`; }).join('')}</div>`
      : (a.avatar
        ? `<div class="cover-empty cover-avatar"><img class="media-img" src="${attr(imgUrl(a.avatar))}" alt="" loading="lazy" decoding="async"></div>`
        : `<div class="cover-empty"><span class="fallback-glyph">${esc(glyphOf(a.name))}</span></div>`);
    const worksCount = Math.max(Number(a.crawler_count || 0) || 0, works.length);
    const styleChips = tags.slice(0, 3).map(function (t) { return `<span class="style-pill tag-pill">${esc(t)}</span>`; }).join('');
    const platform = a.platform_label || platformLabel(a.platform);
    return `<article class="artist-card tone-${tone}" data-action="open-artist" data-id="${attr(a.id)}" tabindex="0" role="button" aria-label="打开画师 ${attr(a.name)} 的档案，主标签 ${attr(main)}">
      <div class="card-cover artist-cover">
        ${cover}
        <div class="card-cover-top">${platformBadge(a)}${badge}</div>
        <button type="button" class="quick-delete" data-action="quick-delete-artist" data-id="${attr(a.id)}" aria-label="删除画师 ${attr(a.name)}" title="删除画师">${icon('trash')}</button>
        ${worksCount ? `<span class="card-cover-count" title="作品数">${icon('image', 'icon-xs')} ${fmtInt(worksCount)}</span>` : ''}
      </div>
      <div class="card-body artist-body">
        <div class="artist-name-row">${avatarHTML(a, 'avatar artist-name-avatar')}<h3 class="card-name artist-name">${esc(a.name)}</h3></div>
        <div class="card-sub"><span class="card-platform-label">${esc(platform || '')}</span>${crawlerTargetsActive(a) ? `<span class="crawler-mark" title="已加入爬虫">${icon('layers', 'icon-xs')}</span>` : ''}</div>
        <div class="style-band" aria-label="风格标签">${styleChips || `<span class="style-pill tag-pill">${esc(main)}</span>`}</div>
        ${window.Subcats ? window.Subcats.cardSubtagsHTML(a) : ''}
      </div>
    </article>`;
  }

  function artistsRailHTML(platforms, sortOptions) {
    const f = store.filters;
    const total = store.catalog.items.length;
    const mains = visibleMainTags();
    const subState = window.Subcats ? window.Subcats.getState() : null;
    const subOpen = !!(f.main === '插画师' && subState && subState.panelOpen);
    const items = [{ value: '全部', label: '全部画师', count: total }].concat(mains.map(function (m) { return { value: m.value, label: m.label || m.value, count: m.count }; }));
    return `<aside class="av-rail rail${subOpen ? ' has-subpanel' : ''}" aria-label="主标签分类">
      <div class="av-rail-head"><h2 class="av-rail-title">主标签</h2></div>
      <div class="av-rail-list${subOpen ? ' has-subpanel' : ''}" role="group" aria-label="按主标签筛选">
        ${items.map(function (m) {
          const active = (f.main || '全部') === m.value;
          const tone = m.value === '全部' ? 'all' : toneForMain(m.value);
          const subAttrs = m.value === '插画师' ? ` aria-expanded="${subOpen ? 'true' : 'false'}"${subOpen ? ' aria-controls="artistSubpanel"' : ''}` : '';
          return `<button type="button" class="av-rail-item tone-${tone}${active ? ' is-active' : ''}" data-action="set-artist-main" data-value="${attr(m.value)}" aria-pressed="${active ? 'true' : 'false'}"${subAttrs}>
            <span class="av-rail-name">${esc(m.label)}</span>
            <span class="av-rail-count">${fmtInt(m.count)}</span>
          </button>`;
        }).join('')}
        ${subOpen && window.Subcats ? window.Subcats.railPanelHTML() : ''}
      </div>
      <div class="av-rail-tools" role="group" aria-label="平台与排序">
        <div class="av-selects">
          <label class="av-select-wrap select-wrap"><span class="av-select-label">${icon('globe', 'icon-xs')}<span>平台</span></span><select id="artistsPlatform" class="input av-select select" data-filter="artists-platform" aria-label="按来源平台筛选"><option value="全部">全部平台</option>${platforms.map(function (p) { return `<option value="${attr(p.value)}"${f.platform === p.value ? ' selected' : ''}>${esc(p.label || platformLabel(p.value))} (${p.count})</option>`; }).join('')}</select>${icon('chevron-down', 'icon-xs av-select-caret')}</label>
          <label class="av-select-wrap select-wrap"><span class="av-select-label">${icon('sort', 'icon-xs')}<span>排序</span></span><select id="artistsSort" class="input av-select select" data-filter="artists-sort" aria-label="画师排序方式">${sortOptions.map(function (s) { return `<option value="${s[0]}"${f.sort === s[0] ? ' selected' : ''}>${s[1]}</option>`; }).join('')}</select>${icon('chevron-down', 'icon-xs av-select-caret')}</label>
        </div>
      </div>
    </aside>`;
  }

  function artistsFineBandHTML() {
    const f = store.filters;
    const main = f.main && f.main !== '全部' ? f.main : '全部';
    const list = mainTagsWithCounts(main);
    const tags = [{ value: '全部', label: '全部', count: filteredArtistsByTaglessCount(main) }].concat(list);
    return `<div class="av-fineband facet-row" aria-label="细分标签">
      <div class="av-fine-chips" role="group" aria-label="按细分标签筛选">
        ${tags.map(function (t) {
          const active = (f.tag || '全部') === t.value;
          return `<button type="button" class="av-chip${active ? ' is-active' : ''}" data-action="set-artist-tag" data-value="${attr(t.value)}" aria-pressed="${active ? 'true' : 'false'}"><span class="hash">#</span>${esc(t.label || t.value)}<i>${fmtInt(t.count)}</i></button>`;
        }).join('')}
      </div>
    </div>`;
  }
  function filteredArtistsByTaglessCount(main) {
    // 仅计算该主标签下的画师数，供“全部细分”芯片展示，不依赖当前 tag 条件。
    return store.catalog.items.filter(function (a) {
      if (main && main !== '全部' && mainTagOf(a) !== main) return false;
      const f = store.filters;
      if (f.platform && f.platform !== '全部' && a.platform !== f.platform) return false;
      if (f.q && !artistMatchesQuery(a, f.q)) return false;
      return true;
    }).length;
  }

  function artistsResultsHTML(items) {
    if (!items.length) {
      return `<div class="empty-state av-empty" id="artistsEmpty" data-testid="artists-empty">
        <span class="empty-icon">${icon('search')}</span>
        <h3>没有符合条件的画师</h3>
        <button type="button" class="btn btn-ghost btn-sm" data-action="reset-artist-filters">${icon('rotate-ccw', 'icon-sm')}<span>清空筛选</span></button>
        ${store.catalog.items.length ? '' : `<button type="button" class="btn btn-primary btn-sm" data-action="open-import">${icon('user-plus', 'icon-sm')}<span>添加画师</span></button>`}
      </div>`;
    }
    return items.map(function (a, i) { return artistCardHTML(a, i); }).join('');
  }

  function artistsSubFilterActive() {
    const f = store.filters;
    return !!(f.main === '插画师' && window.Subcats && window.Subcats.hasSelection());
  }

  /* 结果栏说明：搜索/主标签/细分/平台/二级分类共同生效，二级分类摘要用已转义文本。 */
  function artistsResultMetaHTML() {
    const f = store.filters;
    const total = store.catalog.items.length;
    const noteParts = [];
    if (f.q) noteParts.push(`搜索「${esc(f.q)}」`);
    if (f.main && f.main !== '全部') noteParts.push(esc(f.main));
    if (f.tag && f.tag !== '全部') noteParts.push('#' + esc(f.tag));
    if (f.platform && f.platform !== '全部') noteParts.push(esc(platformLabel(f.platform)));
    if (artistsSubFilterActive()) {
      const subParts = window.Subcats.noteParts();
      if (subParts.length) noteParts.push(esc(subParts[0]));
    }
    const resultNote = noteParts.length ? noteParts.join(' · ') : `共 ${fmtInt(total)} 位`;
    const activeFilters = !!(f.q || (f.main && f.main !== '全部') || (f.tag && f.tag !== '全部') || (f.platform && f.platform !== '全部') || artistsSubFilterActive());
    return `<span id="artistsResultNote">${resultNote}</span>${artistsSubFilterActive() ? window.Subcats.activeSummaryHTML() : ''}${activeFilters ? `<button type="button" class="btn-link" data-action="reset-artist-filters">清空筛选</button>` : ''}`;
  }

  function renderArtistsView() {
    if (!store.catalog.loaded) return loadingBlock('正在读取画师档案…');
    const f = store.filters;
    const items = filteredArtists();
    const sortOptions = [['order', '默认顺序'], ['name', '名称 A→Z'], ['likes', '获赞最多'], ['followers', '粉丝最多'], ['works', '作品最多'], ['updated', '最近更新']];
    const platforms = platformFacets();
    const subOpen = !!(f.main === '插画师' && window.Subcats && window.Subcats.getState().panelOpen);
    return `<div class="view av-view">
      <header class="view-head av-head">
        <h1 class="view-title av-title">画师档案</h1>
        <div class="view-actions">
          <button type="button" class="btn btn-primary btn-sm" data-action="open-import">${icon('user-plus', 'icon-sm')}<span>添加画师</span></button>
        </div>
      </header>
      <div class="av-layout${subOpen ? ' has-subpanel' : ''}">
        ${artistsRailHTML(platforms, sortOptions)}
        <div class="av-main">
          <div class="av-toolbar toolbar">
            <div class="av-search search-box">
              <label class="sr-only" for="artistsSearch">搜索画师</label>
              <span class="av-search-icon">${icon('search')}</span>
              <input id="artistsSearch" class="input av-search-input" type="search" placeholder="搜索画师" value="${attr(f.q || '')}" autocomplete="off" spellcheck="false" data-filter="artists-q">
              <button type="button" class="av-search-clear${f.q ? '' : ' is-hidden'}" data-action="clear-artists-search" aria-label="清空搜索">${icon('x', 'icon-sm')}</button>
            </div>
          </div>
          ${artistsFineBandHTML()}
          <div class="av-resultbar">
            <div class="av-result-count" aria-live="polite"><b id="artistsCount">${fmtInt(items.length)}</b><span>位画师</span></div>
            <div class="av-result-meta">${artistsResultMetaHTML()}</div>
          </div>
          <div id="artistsResults" class="artist-grid" aria-live="polite">${artistsResultsHTML(items)}</div>
        </div>
      </div>
    </div>`;
  }

  /* ------------------------------------------------------------------------
     Eagle 档案
  ------------------------------------------------------------------------ */
  function eagleFolderArtist(folder) {
    const f = folder || {};
    if (f.artist_id && store.artistMap[f.artist_id]) return store.artistMap[f.artist_id];
    const name = String(f.name || '');
    const leaf = name.indexOf('/') >= 0 ? name.split('/').pop() : name;
    const items = store.catalog.items || [];
    return items.find(function (a) { return a.name === leaf || a.name === name; }) || null;
  }
  function eagleFolderRowsHTML() {
    const state = eagleStateData();
    const folders = asArray(state && state.folders);
    if (!folders.length) return `<div class="eg-empty-inline"><span class="empty-icon">${icon('folder')}</span><h3>Eagle 档案里还没有画师文件夹</h3><p>点击“立即同步 Eagle”，把爬虫列表中的完整作品同步为 Eagle 文件夹与作品。</p></div>`;
    const q = String(store.eagleFolderQuery || '').trim().toLowerCase();
    const rows = folders.filter(function (f) {
      if (!q) return true;
      const a = eagleFolderArtist(f);
      const hay = [f.name, f.category, f.artist_id, a && a.name, a && a.main_tag].filter(Boolean).join(' ').toLowerCase();
      return hay.indexOf(q) >= 0;
    });
    if (!rows.length) return `<div class="eg-empty-inline eg-empty-search"><span class="empty-icon">${icon('search')}</span><h3>没有找到匹配的文件夹</h3><p>换一个关键词，或清空搜索查看全部 ${fmtInt(folders.length)} 个文件夹。</p><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="clear-eagle-folder-search">${icon('x', 'icon-sm')}<span>清空搜索</span></button></div>`;
    return rows.map(function (f) {
      const a = eagleFolderArtist(f);
      const display = a && a.name ? a.name : (String(f.name || '').split('/').pop() || '未命名文件夹');
      const category = f.category || (a ? mainTagOf(a) : '') || '未分类';
      const artistId = a ? a.id : (f.artist_id || '');
      const count = Number(f.count) || 0;
      const idx = folders.indexOf(f);
      return `<div class="eg-folder-row">
        <span class="eg-folder-index">${pad2(idx + 1)}</span>
        <span class="eg-folder-icon tone-${toneForMain(category)}">${icon('folder')}</span>
        <span class="eg-folder-copy">
          <span class="eg-folder-name">${esc(display)}</span>
          <span class="eg-folder-path">${esc(f.name || display)}${f.artist_id ? ` <i>·</i> ${esc(f.artist_id)}` : ''}</span>
        </span>
        <span class="eg-folder-tags"><span class="badge badge-cat">${esc(category)}</span><span class="eg-folder-count">${icon('image', 'icon-xs')} ${fmtInt(count)} 件</span></span>
        ${artistId && a ? `<button type="button" class="eg-folder-link" data-action="open-artist" data-id="${attr(artistId)}" aria-label="打开 ${attr(display)} 的档案">档案 ${icon('arrow-up-right', 'icon-xs')}</button>` : `<span class="eg-folder-link is-off">仅 Eagle</span>`}
      </div>`;
    }).join('');
  }

  function eagleHistoryHTML(history) {
    const list = asArray(history).slice().reverse().slice(0, 8);
    if (!list.length) return '<p class="st-history-empty">暂无 Eagle 同步历史记录。</p>';
    return `<div class="st-history-list" role="list">${list.map(function (h) {
      const ok = h && h.ok === true;
      const failed = h && h.ok === false;
      const trig = triggerLabel(h && h.trigger);
      return `<div class="st-history-row" role="listitem">
        <span class="st-history-dot ${failed ? 'is-fail' : (ok ? 'is-ok' : 'is-muted')}" aria-hidden="true"></span>
        <div class="st-history-main"><div class="st-history-title"><b>${esc(h && h.started_at ? fmtDateTime(h.started_at) : '未知时间')}</b><span class="st-history-trigger">${esc(trig)}</span></div><div class="st-history-sub">${h && h.message ? esc(h.message) : (failed ? '未记录错误信息' : (ok ? 'Eagle 同步完成' : '记录中'))}${h && h.finished_at ? ` <i>·</i> 结束 ${esc(fmtDateTime(h.finished_at))}` : ''}</div>${h && h.log_file ? `<div class="st-history-file">${icon('terminal', 'icon-xs')} ${esc(h.log_file)}</div>` : ''}</div>
        <span class="st-result ${failed ? 'is-fail' : (ok ? 'is-ok' : 'is-muted')}">${icon(failed ? 'x-circle' : (ok ? 'check-circle' : 'clock'), 'icon-xs')}${failed ? '失败' : (ok ? '成功' : '—')}</span>
      </div>`;
    }).join('')}</div>`;
  }

  function renderEagleView() {
    if (!store.eagleLoaded && !store.eagle) return loadingBlock('正在连接 Eagle 档案…');
    const e = store.eagle || {};
    const state = eagleStateData();
    const sync = (e.sync && typeof e.sync === 'object') ? e.sync : {};
    const folders = asArray(state && state.folders);
    const running = isEagleRunning();
    const pill = eaglePillInfo();
    const healthy = eagleHealthy();
    const rootName = (state && state.root_folder) || '画师收集器';
    const rootId = (state && state.root_folder_id) || '';
    const library = (state && state.library) || '';
    const lastSync = (state && state.last_sync) || sync.last_run || '';
    const itemsImported = state ? eagleWorksCount(state) : null;
    const logTail = e.log_tail || sync.log_tail || '';
    const logFile = sync.log_file || '';
    const errorText = store.eagleError || e.error || (e.available === false ? (e.message || 'Eagle 暂不可用，请确认 Eagle 应用正在运行。') : '');
    const syncMessage = running ? 'Eagle 正在后台同步文件夹与作品，请稍候…' : (sync.message || (healthy ? 'Eagle 同步状态正常。' : ''));
    const q = String(store.eagleFolderQuery || '').trim();
    const matchedCount = q ? folders.filter(function (f) { const a = eagleFolderArtist(f); return [f.name, f.category, f.artist_id, a && a.name].filter(Boolean).join(' ').toLowerCase().indexOf(q.toLowerCase()) >= 0; }).length : folders.length;
    const stateMsg = state && state.message ? state.message : '';
    return `<div class="eg-view">
      <header class="eg-head">
        <div class="eg-head-copy">
          <span class="eg-eyebrow"><span class="eg-eyebrow-line"></span>EAGLE ARCHIVE · EAGLE 档案</span>
          <h1 class="eg-title">Eagle 里的画师，<em>与馆藏一一对应。</em></h1>
          <p class="eg-lead">画师收集器只把爬虫列表里已抓取的完整作品按画师同步到 Eagle 文件夹；预览图不会进入 Eagle。你可以在这里查看文件夹映射、最近同步状态与运行日志，也可以随时手动触发一次同步。</p>
        </div>
        <div class="eg-head-side">
          <div class="eg-actions">
            <button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="eagle-folder-open" data-artist-id="" data-testid="eagle-link-open">${icon('folder-open', 'icon-sm')}<span>关联 Eagle 文件夹</span></button>
            <button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="refresh-eagle"${store.actionBusy.refresh ? ' disabled' : ''}>${icon('refresh', 'icon-sm' + (store.actionBusy.refresh ? ' is-spin' : ''))}<span>刷新状态</span></button>
            <button type="button" class="hm-btn hm-btn-primary hm-btn-sm${running || store.actionBusy.eagle ? ' is-busy' : ''}" data-action="trigger-eagle-sync"${running || store.actionBusy.eagle ? ' disabled' : ''}>${icon(running ? 'refresh' : 'eagle', 'icon-sm' + (running || store.actionBusy.eagle ? ' is-spin' : ''))}<span>${running ? 'Eagle 同步中…' : (store.actionBusy.eagle ? '正在启动…' : '立即同步 Eagle')}</span></button>
          </div>
          <div class="eg-head-stamp"><span>FOLDERS</span><b>${fmtInt(folders.length)}</b><span>${esc(rootName)}</span></div>
        </div>
      </header>

      ${!healthy ? `<div class="eg-alert" role="alert"><span class="eg-alert-ic">${icon('alert-triangle', 'icon-sm')}</span><div><b>Eagle 当前不可用或状态读取异常</b><p>${esc(errorText || '请确认 Eagle 应用正在运行，且本地状态文件 data/eagle_state.json 可读取。')}</p></div><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="refresh-eagle">${icon('refresh', 'icon-sm')}<span>重新检查</span></button></div>` : ''}

      <div class="eg-metrics">
        <div class="eg-metric"><span class="eg-metric-ic tone-forest">${icon('folder-open')}</span><div><span class="eg-metric-label">画师文件夹</span><b class="eg-metric-value">${fmtInt(folders.length)}</b><span class="eg-metric-sub">每个画师一个独立文件夹</span></div></div>
        <div class="eg-metric"><span class="eg-metric-ic tone-terracotta">${icon('image')}</span><div><span class="eg-metric-label">已导入作品</span><b class="eg-metric-value">${itemsImported != null ? fmtInt(itemsImported) : '—'}</b><span class="eg-metric-sub">来自爬虫列表的完整作品</span></div></div>
        <div class="eg-metric"><span class="eg-metric-ic tone-gold">${icon('clock')}</span><div><span class="eg-metric-label">最近同步</span><b class="eg-metric-value eg-metric-time">${lastSync ? esc(fmtShort(lastSync)) : '—'}</b><span class="eg-metric-sub">${lastSync ? esc(fmtRelative(lastSync)) : '尚未同步'}</span></div></div>
        <div class="eg-metric"><span class="eg-metric-ic tone-sage">${icon('eagle')}</span><div><span class="eg-metric-label">Eagle 状态</span><b class="eg-metric-value">${esc(pill.text)}</b><span class="eg-metric-sub">${running ? '同步任务运行中' : (healthy ? '连接正常' : '请检查 Eagle 应用')}</span></div></div>
      </div>

      <div class="eg-layout">
        <section class="eg-panel eg-folders" aria-labelledby="egFoldersTitle">
          <div class="eg-panel-head">
            <div><span class="eg-panel-kicker">FOLDER MAPPING</span><h2 class="eg-panel-title" id="egFoldersTitle">画师文件夹映射<span class="hm-sec-note">${fmtInt(folders.length)} 个</span></h2></div>
            <div class="eg-search"><span class="eg-search-icon">${icon('search', 'icon-sm')}</span><label class="sr-only" for="eagleFolderSearch">搜索 Eagle 文件夹</label><input id="eagleFolderSearch" class="input eg-search-input" type="search" placeholder="搜索文件夹、画师或分类…" value="${attr(store.eagleFolderQuery || '')}" autocomplete="off" spellcheck="false" data-filter="eagle-folder-search"><button type="button" class="eg-search-clear${store.eagleFolderQuery ? '' : ' is-hidden'}" data-action="clear-eagle-folder-search" aria-label="清空 Eagle 文件夹搜索">${icon('x', 'icon-sm')}</button></div>
          </div>
          <div class="eg-rootbar"><span class="eg-root-pill">${icon('folder-open', 'icon-xs')} 根文件夹 <b>${esc(rootName)}</b></span>${rootId ? `<span class="eg-root-id"><span class="eg-hash">#</span>${esc(rootId)}</span><button type="button" class="eg-copy-btn" data-action="copy-eagle-root" title="复制根文件夹 ID">${icon('copy', 'icon-xs')}<span>复制 ID</span></button>` : ''}<span class="eg-root-spacer"></span><span class="eg-folder-visible" id="eagleFolderCountLabel" aria-live="polite">${q ? `匹配 ${fmtInt(matchedCount)} / ${fmtInt(folders.length)} 个` : `共 ${fmtInt(folders.length)} 个文件夹`}</span></div>
          <div class="eg-folder-list" id="eagleFolderList">${eagleFolderRowsHTML()}</div>
        </section>

        <aside class="eg-side">
          <section class="eg-panel eg-sync-panel" aria-labelledby="egSyncTitle">
            <div class="eg-panel-head"><div><span class="eg-panel-kicker">SYNC STATUS</span><h2 class="eg-panel-title" id="egSyncTitle">最近一次同步</h2></div><span class="hm-pill tone-${running ? 'running' : (!healthy ? 'warn' : (sync.ok === false ? 'warn' : 'ok'))}">${running ? '同步中' : (sync.ok === false ? '上次失败' : (sync.started_at ? '已完成' : '暂无记录'))}</span></div>
            <div class="eg-sync-state"><span class="eg-sync-ic${running ? ' is-spin' : ''}">${icon(running ? 'refresh' : (sync.ok === false ? 'alert-triangle' : 'check-circle'))}</span><div><b>${running ? 'Eagle 同步进行中…' : (sync.ok === false ? '上次 Eagle 同步失败' : (syncMessage || '暂无 Eagle 同步记录'))}</b>${running ? `<span>开始于 ${esc(fmtDateTime(sync.started_at))}，完成后会自动刷新列表</span>` : (sync.finished_at ? `<span>结束于 ${esc(fmtDateTime(sync.finished_at))}</span>` : '')}</div></div>
            <dl class="eg-kv">
              <div><dt>同步来源</dt><dd>Eagle 同步脚本 · ${esc(e.tools && e.tools.eagle_script ? e.tools.eagle_script : 'tools/eagle_sync.py')}</dd></div>
              <div><dt>触发方式</dt><dd>${esc(sync.trigger ? triggerLabel(sync.trigger) : '—')}</dd></div>
              <div><dt>本次新增 / 已有</dt><dd>${stateMsg ? esc(stateMsg) : '—'}</dd></div>
              <div><dt>退出码</dt><dd>${sync.exit_code != null ? esc(String(sync.exit_code)) : '—'}</dd></div>
            </dl>
            <div class="eg-sync-actions">
              <button type="button" class="hm-btn hm-btn-primary hm-btn-sm${running || store.actionBusy.eagle ? ' is-busy' : ''}" data-action="trigger-eagle-sync"${running || store.actionBusy.eagle ? ' disabled' : ''}>${icon(running ? 'refresh' : 'rotate-ccw', 'icon-sm' + (running || store.actionBusy.eagle ? ' is-spin' : ''))}<span>${running ? 'Eagle 同步中…' : '立即同步 Eagle'}</span></button>
              <a class="hm-status-link" href="#/settings">同步与定时设置 ${icon('arrow-right', 'icon-xs')}</a>
            </div>
            <p class="eg-sync-note">${icon('info', 'icon-xs')}<span>Eagle 同步失败不会影响馆藏数据；你可以稍后重试，或查看下方日志定位原因。</span></p>
          </section>

          <section class="eg-panel eg-log-panel" aria-labelledby="egLogTitle">
            <div class="eg-panel-head"><div><span class="eg-panel-kicker">LIVE LOG</span><h2 class="eg-panel-title" id="egLogTitle">Eagle 同步日志</h2></div><button type="button" class="eg-copy-btn" data-action="copy-eagle-log"${logTail ? '' : ' disabled'}>${icon('copy', 'icon-xs')}<span>复制日志</span></button></div>
            ${logFile ? `<div class="eg-log-file">${icon('terminal', 'icon-xs')}<span>${esc(logFile)}</span></div>` : ''}
            <pre class="log-console" id="eagleLogConsole" tabindex="0" aria-label="Eagle 同步日志">${esc(logTail || '暂无 Eagle 同步日志。同步完成后，这里会显示最近一次运行的日志。')}</pre>
          </section>

          <section class="eg-panel eg-history-panel" aria-labelledby="egHistoryTitle">
            <div class="eg-panel-head"><div><span class="eg-panel-kicker">RECENT RUNS</span><h2 class="eg-panel-title" id="egHistoryTitle">Eagle 同步历史</h2></div><span class="eg-history-count">最近 ${Math.min(8, asArray(sync.history).length)} 次</span></div>
            ${eagleHistoryHTML(sync.history)}
          </section>

          <div class="eg-local-note">${icon('shield', 'icon-xs')}<span>画师收集器只读取并同步自己的根文件夹「${esc(rootName)}」，不会修改 Eagle 中的其他素材。</span></div>
        </aside>
      </div>
      <footer class="hm-footline"><span>Eagle 档案 · ${esc(rootName)}</span><span class="hm-footline-line"></span><span>${esc(library || '本地 Eagle 素材库')}</span><a href="#/settings">${icon('sliders', 'icon-xs')} 同步设置</a></footer>
    </div>`;
  }

  /* ------------------------------------------------------------------------
     设置与同步状态
  ------------------------------------------------------------------------ */
  function settingsDraftFrom(s) {
    const src = s || {};
    return {
      enabled: src.enabled != null ? !!src.enabled : true,
      safe_mode: src.safe_mode != null ? !!src.safe_mode : true,
      interval: src.interval_hours != null ? String(src.interval_hours) : '12',
      sources: Array.isArray(src.sources) ? src.sources.slice() : [],
      sync_eagle: src.sync_eagle != null ? !!src.sync_eagle : true
    };
  }
  function ensureSettingsDraft(force) {
    if (force || !store.settingsDraft) store.settingsDraft = settingsDraftFrom(store.settings || {});
    return store.settingsDraft;
  }
  function settingsSourceOptions() {
    const s = store.settings || {};
    const list = asArray(s.sources_available).filter(function (o) { return o && o.key; }).map(function (o) { return { key: o.key, label: o.label || sourceLabel(o.key) }; });
    if (list.length) return list;
    if (Array.isArray(s.sources_available) && !s.sources_available.length) return [];
    const keys = uniq(asArray(s.sources).concat(['pixiv', 'twitter']));
    return keys.map(function (k) { return { key: k, label: sourceLabel(k) }; });
  }
  function sourceMark(key) {
    const k = String(key || '');
    if (k.indexOf('twitter') >= 0 || k === 'x') return 'X';
    if (k.indexOf('pixiv') >= 0) return 'P';
    return glyphOf(k);
  }
  function validateSettingsDraft() {
    const s = store.settings || {};
    if (!store.crawlerAuth || !store.crawlerAuth.loaded) {
      setTimeout(function () {
        loadCrawlerAuth(false).then(function () {
          if (store.route === 'settings' && !isInputFocusedInMain()) renderCurrentView();
        });
      }, 0);
    }
    const d = ensureSettingsDraft();
    const errors = {};
    const min = Number(s.min_interval_hours != null ? s.min_interval_hours : 0.25);
    const max = Number(s.max_interval_hours != null ? s.max_interval_hours : 720);
    const raw = String(d.interval == null ? '' : d.interval).trim();
    const n = Number(raw);
    if (!raw) errors.interval = '请填写更新间隔。';
    else if (!/^(?:\d+\.?\d*|\.\d+)$/.test(raw) || !Number.isFinite(n)) errors.interval = '请输入有效的数字，例如 12 或 0.25。';
    else if (n < min) errors.interval = `更新间隔不能小于 ${min} 小时（${Math.round(min * 60)} 分钟）。`;
    else if (n > max) errors.interval = `更新间隔不能大于 ${max} 小时。`;
    if (!Array.isArray(d.sources)) errors.sources = '来源设置格式有误，请刷新设置后重试。';
    return errors;
  }
  function settingsChangedPatch() {
    const s = store.settings || {};
    const d = ensureSettingsDraft();
    const patch = {};
    if (!!d.enabled !== !!s.enabled) patch.enabled = !!d.enabled;
    if (!!d.safe_mode !== (s.safe_mode != null ? !!s.safe_mode : true)) patch.safe_mode = !!d.safe_mode;
    if (!!d.sync_eagle !== (s.sync_eagle != null ? !!s.sync_eagle : true)) patch.sync_eagle = !!d.sync_eagle;
    const origSources = asArray(s.sources).slice().sort().join('|');
    const draftSources = asArray(d.sources).slice().sort().join('|');
    if (origSources !== draftSources) {
      const order = settingsSourceOptions().map(function (o) { return o.key; });
      patch.sources = order.filter(function (k) { return d.sources.indexOf(k) >= 0; });
    }
    const origInterval = Number(s.interval_hours != null ? s.interval_hours : 12);
    const draftInterval = String(d.interval == null ? '' : d.interval).trim();
    if (draftInterval !== '' && /^(?:\d+\.?\d*|\.\d+)$/.test(draftInterval) && Number.isFinite(Number(draftInterval))) {
      if (Math.abs(Number(draftInterval) - origInterval) > 1e-9) patch.interval_hours = Number(draftInterval);
    }
    return patch;
  }
  function settingsSaveState() {
    const errors = validateSettingsDraft();
    const patch = settingsChangedPatch();
    const dirty = Object.keys(patch).length > 0 || Object.keys(errors).length > 0 || !!(store.settingsErrors && Object.keys(store.settingsErrors).length);
    return { errors: errors, patch: patch, dirty: dirty, valid: Object.keys(errors).length === 0 };
  }
  function schedulerDisplayInfo() {
    const s = store.settings || {};
    const sched = (s.scheduler && typeof s.scheduler === 'object') ? s.scheduler : ((store.sync && store.sync.scheduler) || {});
    const enabled = !!s.enabled;
    const alive = sched.alive === true;
    let text = '调度器运行中';
    let tone = 'ok';
    if (!enabled) { text = '自动更新已关闭'; tone = 'off'; }
    else if (!alive) { text = '调度线程未运行'; tone = 'warn'; }
    return { enabled: enabled, alive: alive, sched: sched, text: text, tone: tone };
  }
  function syncLogTailOf(info) {
    const y = store.sync || {};
    return y.log_tail || info.logTail || '';
  }
  function triggerSourceLabels(sources) {
    const arr = asArray(sources);
    if (!arr.length) return '未选择来源';
    const opts = settingsSourceOptions();
    const map = {};
    opts.forEach(function (o) { map[o.key] = o.label; });
    return arr.map(function (k) { return map[k] || sourceLabel(k); }).join('、');
  }
  function eagleResultLabel(v) {
    if (!v) return '未执行';
    if (v === 'ok') return 'Eagle 已同步';
    if (v === 'failed' || v === 'error') return 'Eagle 同步失败';
    if (v === 'skipped' || v === 'disabled') return '未同步 Eagle';
    return String(v);
  }
  function syncHistoryListHTML(history) {
    const list = asArray(history).slice().reverse().slice(0, 12);
    if (!list.length) return `<div class="st-history-empty"><span class="empty-icon">${icon('history')}</span><p>还没有同步历史。触发一次“同步画师与作品”后，这里会留下每次运行的记录。</p></div>`;
    return `<div class="st-history-table" role="table" aria-label="同步历史">
      <div class="st-history-th" role="row"><span role="columnheader">开始 · 结束时间</span><span role="columnheader">触发 / 来源</span><span role="columnheader">结果</span><span role="columnheader">Eagle</span><span role="columnheader">日志</span></div>
      ${list.map(function (h) {
        const ok = h && h.ok === true;
        const fail = h && h.ok === false;
        const statusText = fail ? '失败' : (ok ? '成功' : '进行中');
        const clamp = function (v) { return v == null ? '—' : String(v); };
        return `<div class="st-history-tr" role="row">
          <span class="st-h-when" role="cell"><b>${esc(h && h.started_at ? fmtDateTime(h.started_at) : '未知开始时间')}</b><i>${h && h.finished_at ? '结束 ' + esc(fmtDateTime(h.finished_at)) : '尚未结束'}</i></span>
          <span class="st-h-trigger" role="cell"><span class="st-history-trigger">${esc(triggerLabel(h && h.trigger))}</span><i>${esc(triggerSourceLabels(h && h.sources))}</i></span>
          <span class="st-h-result" role="cell"><span class="st-result ${fail ? 'is-fail' : (ok ? 'is-ok' : 'is-muted')}">${icon(fail ? 'x-circle' : (ok ? 'check-circle' : 'clock'), 'icon-xs')}${statusText}</span>${h && h.exit_code != null ? `<i>退出码 ${esc(clamp(h.exit_code))}</i>` : ''}</span>
          <span class="st-h-eagle" role="cell"><span class="st-eagle-res ${h && (h.eagle_result === 'failed' || h.eagle_result === 'error') ? 'is-fail' : ''}">${esc(eagleResultLabel(h && h.eagle_result))}</span>${h && h.message ? `<i title="${attr(h.message)}">${esc(h.message)}</i>` : ''}</span>
          <span class="st-h-log" role="cell"><code>${esc(h && h.log_file ? h.log_file : '—')}</code></span>
        </div>`;
      }).join('')}
    </div>`;
  }
  function syncActivityHTML() {
    if (!store.syncLoaded && !store.sync && !store.settingsLoaded) return `<div class="st-activity-loading"><span class="mini-spinner"></span><span>正在读取同步状态…</span></div>`;
    const info = getSyncInfo();
    const y = store.sync || {};
    const running = isSyncRunning();
    const hasRun = !!(info.lastRun || info.startedAt || info.finishedAt);
    const failed = info.lastOk === false || (info.exitCode != null && info.exitCode !== 0);
    const logTail = syncLogTailOf(info);
    let tone = 'muted';
    let headline = '尚未执行同步';
    let subline = '点击“立即同步画师与作品”开始第一次手动同步。';
    let ic = 'clock';
    if (running) { tone = 'running'; headline = '正在同步画师与作品…'; subline = info.startedAt ? `开始于 ${fmtDateTime(info.startedAt)}，完成后会自动刷新馆藏数据。` : '同步任务运行中，请稍候。'; ic = 'refresh'; }
    else if (failed) { tone = 'fail'; headline = '最近一次同步失败'; subline = info.error || info.lastMessage || '请查看下方日志了解失败原因，或稍后重试。'; ic = 'alert-triangle'; }
    else if (hasRun) { tone = 'ok'; headline = info.lastMessage || '同步完成'; subline = info.finishedAt ? `完成于 ${fmtDateTime(info.finishedAt)}` : (info.lastRun ? `最近运行于 ${fmtDateTime(info.lastRun)}` : ''); ic = 'check-circle'; }
    if (info.enabled && info.schedulerAlive === false && !running) subline += (subline ? ' ' : '') + '定时调度线程当前未运行，自动更新暂停。';
    const metaItems = [
      ['最近运行', info.lastRun ? fmtDateTime(info.lastRun) : '—'],
      ['触发方式', info.trigger ? triggerLabel(info.trigger) : '—'],
      ['同步来源', triggerSourceLabels(info.sources.length ? info.sources : (store.settings && store.settings.sources))],
      ['Eagle 结果', info.eagleResult ? eagleResultLabel(info.eagleResult) : (info.syncEagle ? '将在同步后执行' : '未开启 Eagle 同步')],
      ['退出码', info.exitCode != null ? String(info.exitCode) : '—'],
      ['调度线程', info.schedulerAlive === false ? '未运行' : (info.schedulerAlive === true ? '运行中' : '—')]
    ];
    return `<div class="st-activity-body">
      <div class="st-sync-banner tone-${tone}" role="status">
        <span class="st-sync-banner-ic${running ? ' is-spin' : ''}">${icon(ic)}</span>
        <div class="st-sync-banner-copy"><strong>${esc(headline)}</strong><span>${esc(subline)}</span></div>
        ${info.lastRun ? `<span class="st-sync-banner-time"><i>最近运行</i><b>${esc(fmtDateTime(info.lastRun))}</b></span>` : ''}
      </div>
      <div class="st-sync-meta">${metaItems.map(function (m) { return `<div class="st-sync-meta-item"><span>${esc(m[0])}</span><b>${esc(m[1])}</b></div>`; }).join('')}</div>
      <div class="st-log-block">
        <div class="st-log-head"><div><span class="st-log-kicker">${icon('terminal', 'icon-xs')} LATEST LOG</span><h3 class="st-log-title">最近同步日志</h3></div><div class="st-log-tools">${info.logFile ? `<code>${esc(info.logFile)}</code>` : ''}<button type="button" class="st-copy-btn" data-action="copy-sync-log"${logTail ? '' : ' disabled'}>${icon('copy', 'icon-xs')}<span>复制日志</span></button></div></div>
        <pre class="log-console${logTail ? '' : ' is-empty'}" id="syncLogConsole" tabindex="0" aria-label="最近同步日志">${esc(logTail || '暂无同步日志。同步运行时会在这里显示终端输出。')}</pre>
      </div>
      <div class="st-history-block">
        <div class="st-history-head"><div><span class="st-log-kicker">${icon('history', 'icon-xs')} HISTORY</span><h3 class="st-log-title">同步历史</h3></div><span class="st-history-note">最近 ${Math.min(12, info.history.length)} 次 · 新记录在最上方</span></div>
        ${syncHistoryListHTML(info.history)}
      </div>
    </div>`;
  }

  /* ======================================================================
     设置页：登录 Cookie（进阶）
  ====================================================================== */
  const CRAWLER_AUTH_KEYS = ['pixiv', 'twitter', 'weibo'];
  const CRAWLER_AUTH_LABELS = { pixiv: 'Pixiv', twitter: 'Twitter / X', weibo: '微博' };
  const CRAWLER_LOGIN_ACTIVE = ['starting', 'waiting', 'saving', 'cancelling'];
  const CRAWLER_LOGIN_TERMINAL = ['success', 'error', 'cancelled', 'timeout', 'closed'];
  const CRAWLER_LOGIN_DESC = {
    pixiv: '在软件内打开登录窗口；完成后自动保存 Cookie，用于 R18 / 受限作品抓取与关注预览。',
    twitter: '在软件内登录 X，自动保存 Cookie，用于关注预览与受限内容（可选）。',
    weibo: '在软件内登录微博，自动保存 Cookie，用于关注预览与受限内容（可选）。'
  };
  const CRAWLER_LOGIN_POLL_MS = 1500;
  const CRAWLER_LOGIN_POLL_MAX_ERRORS = 8;
  function crawlerAuthEndpointMissing(err) {
    const s = Number(err && err.status);
    if (s === 404 || s === 405 || s === 501) return true;
    const code = String((err && err.code) || '');
    if (code === 'http_404' || code === 'not_found') return true;
    return /404|not found|接口不存在|未实现/i.test(String((err && err.message) || ''));
  }
  function crawlerAuthFriendlyError(err) {
    if (crawlerAuthEndpointMissing(err)) return '登录 Cookie 功能需要重启软件后可用（当前运行的服务尚未包含对应接口）。';
    if (err && Number(err.status) === 0) return '无法连接本地服务，请确认画师收集器正在运行后重试。';
    return (err && err.message) || '登录 Cookie 保存失败，请稍后重试。';
  }
  function extractCrawlerAuthPlatforms(res) {
    let root = (res && typeof res === 'object') ? res : {};
    let d = (root.data && typeof root.data === 'object') ? root.data : root;
    let src = (d.platforms && typeof d.platforms === 'object') ? d.platforms : ((root.platforms && typeof root.platforms === 'object') ? root.platforms : null);
    if (!src) {
      if (d.pixiv || d.twitter || d.weibo) src = d;
      else if (root.pixiv || root.twitter || root.weibo) src = root;
      else if (d.data && typeof d.data === 'object' && (d.data.pixiv || d.data.twitter || d.data.weibo || d.data.platforms)) {
        src = d.data.platforms || d.data;
      }
    }
    if (!src) return null;
    const out = {};
    CRAWLER_AUTH_KEYS.forEach(function (k) {
      const o = src[k];
      let configured = false;
      let updatedAt = '';
      if (o && typeof o === 'object') {
        const flags = [o.configured, o.present, o.set, o.has_cookie, o.saved];
        const flag = flags.find(function (v) { return v !== undefined && v !== null; });
        configured = flag !== undefined ? !!flag : !!o.cookie;
        updatedAt = o.updated_at || o.updated || o.saved_at || '';
      } else {
        configured = !!o;
      }
      out[k] = { configured: !!configured, updated_at: String(updatedAt || '') };
    });
    return out;
  }
  function ensureCrawlerAuthState() {
    if (!store.crawlerAuth || typeof store.crawlerAuth !== 'object') {
      store.crawlerAuth = { loaded: false, loading: false, promise: null, saving: false, unavailable: false, error: '', platforms: {} };
    }
    const ca = store.crawlerAuth;
    if (!ca.platforms || typeof ca.platforms !== 'object') ca.platforms = {};
    CRAWLER_AUTH_KEYS.forEach(function (k) {
      if (!ca.platforms[k] || typeof ca.platforms[k] !== 'object') ca.platforms[k] = { configured: false, updated_at: '' };
    });
    if (!store.crawlerAuthInputs || typeof store.crawlerAuthInputs !== 'object') store.crawlerAuthInputs = { pixiv: '', twitter: '', weibo: '' };
    return ca;
  }
  function loadCrawlerAuth(force) {
    const ca = ensureCrawlerAuthState();
    if (ca.loading && ca.promise) return ca.promise;
    if (ca.loaded && !force) return Promise.resolve(ca);
    ca.loading = true;
    const p = api('/api/crawler-auth').then(function (res) {
      const platforms = extractCrawlerAuthPlatforms(res);
      if (platforms) ca.platforms = platforms;
      ca.unavailable = false;
      ca.error = '';
      ca.loaded = true;
      ca.loading = false;
      ca.loadedAt = Date.now();
      ca.promise = null;
      return ca;
    }, function (err) {
      ca.loading = false;
      ca.loaded = true;
      ca.loadedAt = Date.now();
      ca.promise = null;
      if (crawlerAuthEndpointMissing(err)) {
        ca.unavailable = true;
        ca.error = '登录 Cookie 功能需要重启软件后可用（当前运行的服务尚未包含对应接口）。';
      } else {
        ca.error = crawlerAuthFriendlyError(err);
      }
      return ca;
    }).then(function (ca) {
      /* 同时同步“软件内登录”状态：若上次登录仍在进行（例如刷新页面），自动接管轮询；
         旧版服务没有 /api/crawler-auth/login 时只记录友好提示，不影响既有 Cookie 读写。 */
      return syncCrawlerLoginFromServer().catch(function () { return null; }).then(function () { return ca; });
    });
    ca.promise = p;
    return p;
  }
  function crawlerAuthInputValue(key) {
    const dom = document.getElementById('crawlerAuth' + key.charAt(0).toUpperCase() + key.slice(1));
    if (dom) return String(dom.value || '');
    return String((store.crawlerAuthInputs && store.crawlerAuthInputs[key]) || '');
  }
  function crawlerAuthPendingUpdates() {
    const updates = {};
    CRAWLER_AUTH_KEYS.forEach(function (k) {
      let v = crawlerAuthInputValue(k);
      if (!v && store.crawlerAuthInputs) v = String(store.crawlerAuthInputs[k] || '');
      v = String(v || '').trim();
      if (v) updates[k] = v;
    });
    return updates;
  }
  function crawlerAuthHasPendingInputs() {
    return Object.keys(crawlerAuthPendingUpdates()).length > 0;
  }
  function updateCrawlerAuthButtons() {
    const ca = ensureCrawlerAuthState();
    const loginBusy = crawlerLoginBusy();
    const save = document.getElementById('crawlerAuthSaveBtn');
    if (save) save.disabled = !!ca.saving || !!ca.unavailable || loginBusy || !crawlerAuthHasPendingInputs();
    CRAWLER_AUTH_KEYS.forEach(function (k) {
      const btn = document.getElementById('crawlerAuth' + k.charAt(0).toUpperCase() + k.slice(1) + 'Clear');
      if (!btn) return;
      const conf = !!(ca.platforms && ca.platforms[k] && ca.platforms[k].configured);
      const pending = !!(String((store.crawlerAuthInputs || {})[k] || '').trim()) || !!(crawlerAuthInputValue(k) || '').trim();
      btn.disabled = !!ca.saving || !!ca.unavailable || loginBusy || (!conf && !pending);
    });
    document.querySelectorAll('[data-login-clear]').forEach(function (btn) {
      btn.disabled = !!ca.saving || !!ca.unavailable || loginBusy;
    });
  }
  function crawlerAuthBadgeHTML(key, ca) {
    const p = (ca.platforms && ca.platforms[key]) || { configured: false, updated_at: '' };
    if (p.configured) {
      return `<span class="st-cookie-badge is-on" data-testid="crawler-auth-badge-${key}">${icon('check-circle', 'icon-xs')}<span>已配置</span>${p.updated_at ? `<span class="st-cookie-time">更新于 ${esc(fmtShort(p.updated_at))}</span>` : ''}</span>`;
    }
    return `<span class="st-cookie-badge" data-testid="crawler-auth-badge-${key}">${icon('info', 'icon-xs')}<span>未配置</span></span>`;
  }
  function crawlerAuthFieldHTML(key, ca, opts) {
    const o = opts || {};
    const loginBusy = crawlerLoginBusy();
    const disabled = !!ca.saving || !!ca.unavailable || loginBusy;
    const platformKey = key;
    const cap = key.charAt(0).toUpperCase() + key.slice(1);
    const label = CRAWLER_AUTH_LABELS[key] || key;
    const inputVal = String((store.crawlerAuthInputs && store.crawlerAuthInputs[key]) || '');
    const placeholder = key === 'pixiv' ? 'PHPSESSID=...' : (key === 'twitter' ? 'auth_token=...; ct0=...' : 'SUB=...; SUBP=...（可选）');
    const hint = key === 'pixiv'
      ? '在浏览器登录 Pixiv 后，从开发者工具复制 <code>PHPSESSID</code> 的值（整段 Cookie 也可）；用于 R18 / 受限作品的完整抓取与关注预览。'
      : (key === 'twitter'
        ? '从已登录 X / Twitter 的浏览器复制 <code>auth_token</code> 与 <code>ct0</code> 两项，用分号分隔。'
        : '从已登录微博的浏览器复制 <code>SUB</code> 等 Cookie；用于受限内容的关注预览。');
    return `<div class="st-cookie-field${key === 'pixiv' ? ' is-primary' : ''}" data-cookie-field="${attr(platformKey)}">
      <div class="st-cookie-field-head">
        <label class="st-cookie-label" for="crawlerAuth${cap}">${icon(key === 'pixiv' ? 'pixiv' : (key === 'twitter' ? 'twitter' : 'weibo'), 'icon-sm')}<span>${esc(label)}</span></label>
        ${o.hideBadge ? '' : crawlerAuthBadgeHTML(key, ca)}
        <button type="button" class="st-cookie-clear" id="crawlerAuth${cap}Clear" data-action="crawler-auth-clear" data-platform="${attr(platformKey)}" data-testid="crawler-auth-clear-${key}"${(ca.unavailable || ca.saving || loginBusy) ? ' disabled' : ''}>${icon('x', 'icon-xs')}<span>清除</span></button>
      </div>
      <input class="input st-cookie-input" id="crawlerAuth${cap}" name="crawlerAuth${cap}" type="password" value="${attr(inputVal)}" placeholder="${attr(placeholder)}" autocomplete="new-password" autocapitalize="off" autocorrect="off" spellcheck="false" data-cookie-input="${attr(platformKey)}" data-testid="crawler-auth-input-${key}" aria-label="${attr(label)} 登录 Cookie"${disabled ? ' disabled' : ''}>
      <p class="st-cookie-hint">${hint}</p>
    </div>`;
  }
  /* ===== 软件内登录获取 Cookie（Pixiv / X / 微博）===== */
  function ensureCrawlerLoginState() {
    if (!store.crawlerLogin || typeof store.crawlerLogin !== 'object') {
      store.crawlerLogin = { loaded: false, loading: false, endpointMissing: false, apiError: '', status: 'idle', running: false, platform: '', message: '', error: '', startedAt: '', updatedAt: '', finishedAt: '', starting: false, cancelBusy: false, open: false, pollTimer: null, gen: 0, pollErrors: 0, handledKey: '', modalSig: '' };
    }
    return store.crawlerLogin;
  }
  function crawlerLoginPlatformLabel(key) {
    return CRAWLER_AUTH_LABELS[key] || key || 'Pixiv';
  }
  function crawlerLoginBusy(lg) {
    lg = lg || ensureCrawlerLoginState();
    return !!(lg.starting || lg.cancelBusy || lg.running || CRAWLER_LOGIN_ACTIVE.indexOf(String(lg.status || '')) >= 0);
  }
  function crawlerLoginFriendlyError(err) {
    const status = Number(err && err.status) || 0;
    const payload = err && (err.payload || err.data);
    const code = String((err && (err.code || (payload && payload.error))) || '');
    const msg = String((err && err.message) || '').trim();
    if (status === 0) return '无法连接本地服务，请确认画师收集器正在运行后重试。';
    if (status === 409 || code === 'login_busy') return msg || '已有登录任务正在进行，请稍候。';
    if (status === 503 || code === 'crawler_login_unavailable') return msg || '软件内登录窗口模块暂不可用，请重启软件后重试。';
    if (status === 404 || status === 405 || status === 501 || code === 'not_found') return '软件内登录获取 Cookie 需要重启软件后可用（当前运行的服务尚未包含登录接口）。';
    return msg || '登录请求失败，请稍后重试。';
  }
  function extractCrawlerLoginState(raw) {
    const seen = [];
    function looksLikeState(x) {
      if (!x || typeof x !== 'object') return false;
      const st = x.status;
      return typeof st === 'string' && (st === 'idle' || CRAWLER_LOGIN_ACTIVE.indexOf(st) >= 0 || CRAWLER_LOGIN_TERMINAL.indexOf(st) >= 0);
    }
    function walk(x, depth) {
      if (!x || typeof x !== 'object' || depth > 3 || seen.indexOf(x) >= 0) return null;
      seen.push(x);
      if (looksLikeState(x)) return x;
      const candidates = [x.login, x.data, x.data && x.data.login];
      for (let i = 0; i < candidates.length; i++) {
        const found = walk(candidates[i], depth + 1);
        if (found) return found;
      }
      return null;
    }
    return walk(raw, 0);
  }
  function applyCrawlerLoginSnapshot(raw) {
    const s = extractCrawlerLoginState(raw);
    if (!s) return null;
    const lg = ensureCrawlerLoginState();
    const status = String(s.status || 'idle');
    lg.status = status;
    lg.running = typeof s.running === 'boolean' ? s.running : (CRAWLER_LOGIN_ACTIVE.indexOf(status) >= 0);
    lg.platform = String(s.platform || lg.platform || '');
    lg.message = String(s.message || '');
    lg.error = String(s.error || '');
    lg.startedAt = String(s.started_at || s.startedAt || '');
    lg.updatedAt = String(s.updated_at || s.updatedAt || '');
    lg.finishedAt = String(s.finished_at || s.finishedAt || '');
    if (lg.running) lg.handledKey = '';
    return lg;
  }
  function crawlerLoginRejectedSnapshot(err) {
    /* 登录 GET 在 cancelled/error/timeout/closed 终态仍是 HTTP 200 + ok:false；
       api() 会按 ok:false 抛错，这里把同一响应里的终态快照还原，避免误判为接口故障。 */
    const data = err && (err.payload || err.data);
    if (!data || typeof data !== 'object' || data.ok !== false) return null;
    const s = extractCrawlerLoginState(data);
    return s && s.status ? s : null;
  }
  function syncCrawlerLoginFromServer() {
    const lg = ensureCrawlerLoginState();
    if (lg.pollTimer || lg.starting || lg.cancelBusy || lg.running || lg.loading) return Promise.resolve(lg);
    lg.loading = true;
    return api('/api/crawler-auth/login').then(function (res) {
      lg.loading = false;
      lg.loaded = true;
      lg.endpointMissing = false;
      lg.apiError = '';
      const snap = applyCrawlerLoginSnapshot(res);
      if (snap && snap.running && !snap.pollTimer && !snap.starting && !snap.cancelBusy) {
        /* 上次登录仍在进行（例如刷新了设置页）：接管轮询，不自动弹窗；卡片内联状态可取消。 */
        const gen = (snap.gen || 0) + 1;
        snap.gen = gen;
        scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
      }
      return lg;
    }).catch(function (err) {
      lg.loading = false;
      lg.loaded = true;
      const rejected = crawlerLoginRejectedSnapshot(err);
      if (rejected) {
        lg.endpointMissing = false;
        lg.apiError = '';
        applyCrawlerLoginSnapshot(rejected);
        if (lg.running && !lg.pollTimer && !lg.starting && !lg.cancelBusy) {
          const gen = (lg.gen || 0) + 1;
          lg.gen = gen;
          scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
        }
        return lg;
      }
      const st = Number(err && err.status);
      if (st === 404 || st === 405 || st === 501) lg.endpointMissing = true;
      lg.apiError = crawlerLoginFriendlyError(err);
      return lg;
    });
  }
  function crawlerLoginProgressHTML(lg) {
    const s = String(lg.status || '');
    const steps = ['打开登录窗口', '在窗口中完成登录', '保存 Cookie'];
    let idx = 0;
    if (s === 'waiting' || s === 'cancelling') idx = 1;
    else if (s === 'saving') idx = 2;
    return `<ol class="login-steps" aria-label="登录进度">${steps.map(function (label, i) {
      const cls = i < idx ? 'is-done' : (i === idx ? 'is-active' : '');
      return `<li class="login-step ${cls}"><span class="login-step-dot" aria-hidden="true">${i < idx ? '✓' : String(i + 1)}</span><span class="login-step-label">${label}</span></li>`;
    }).join('')}</ol>`;
  }
  function crawlerLoginModalHTML(lg, ca) {
    const active = !!crawlerLoginBusy(lg);
    const status = String(lg.status || 'idle');
    const platformKey = lg.platform || 'pixiv';
    const label = crawlerLoginPlatformLabel(platformKey);
    const cancelling = status === 'cancelling' || !!lg.cancelBusy;
    const saving = status === 'saving';
    let iconHtml, title, lead, detail = '', tips = '', footer = '';
    if (active) {
      iconHtml = `<span class="login-result-icon is-busy" aria-hidden="true"><span class="spinner spinner-lg"></span></span>`;
      title = cancelling ? '正在取消登录…' : (saving ? '登录成功，正在保存 Cookie…' : `正在等待 ${label} 登录…`);
      lead = cancelling ? '正在为你关闭登录窗口并取消本次登录，请稍候…' : '等待登录窗口完成…';
      const line = lg.message || '已弹出浏览器窗口，请在窗口中登录并保持窗口打开。';
      detail = `<p class="login-status-line" data-testid="crawler-login-status-line">${esc(line)}</p>`;
      tips = `<div class="login-tips" data-testid="crawler-login-tips">
        <div class="login-tip">${icon('external-link', 'icon-xs')}<span>已弹出浏览器窗口，请在窗口中登录并保持窗口打开；若没看到，请检查任务栏或按 Alt+Tab 切换过去。</span></div>
        <div class="login-tip">${icon('shield', 'icon-xs')}<span>请在弹出窗口完成登录；成功后会自动保存 Cookie（只保存 Cookie，不保存密码）并关闭窗口。</span></div>
        ${platformKey === 'pixiv' ? `<div class="login-tip">${icon('eye', 'icon-xs')}<span>抓取 R18 / 受限作品前，请先在 Pixiv 账号设置中开启「显示 R-18 作品」。</span></div>` : ''}
        <div class="login-tip">${icon('clock', 'icon-xs')}<span>若关闭窗口或超过约 8 分钟未完成，登录会自动取消且不会保存 Cookie。</span></div>
      </div>`;
      const cancelDisabled = cancelling || !!lg.starting || !!lg.cancelBusy || saving;
      footer = `<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm login-btn" data-action="crawler-auth-login-close" data-testid="crawler-login-background"${cancelling ? ' disabled' : ''}>${icon('clock', 'icon-sm')}<span>后台等待</span></button>
        <button type="button" class="hm-btn hm-btn-sm login-btn login-btn-cancel" data-action="crawler-auth-login-cancel" data-testid="crawler-login-cancel"${cancelDisabled ? ' disabled' : ''}>${cancelling ? '<span class="spinner spinner-sm"></span><span>正在取消…</span>' : `${icon('x', 'icon-sm')}<span>取消登录</span>`}</button>`;
    } else if (status === 'success') {
      iconHtml = `<span class="login-result-icon is-ok" aria-hidden="true">${icon('check-circle', 'icon-lg')}</span>`;
      title = '登录成功';
      lead = lg.message || `${label} 登录成功，Cookie 已保存（仅存于本机）。`;
      detail = `<p class="login-status-line">登录状态与「已配置」徽标已刷新，现在可以关闭此窗口继续使用。</p>`;
      footer = `<button type="button" class="hm-btn hm-btn-primary hm-btn-sm login-btn login-primary" data-action="crawler-auth-login-close" data-testid="crawler-login-done">${icon('check', 'icon-sm')}<span>完成</span></button>`;
    } else {
      iconHtml = `<span class="login-result-icon ${status === 'cancelled' ? 'is-info' : 'is-warn'}" aria-hidden="true">${icon(status === 'cancelled' ? 'rotate-ccw' : 'alert-triangle', 'icon-lg')}</span>`;
      title = status === 'cancelled' ? '已取消登录' : (status === 'timeout' ? '登录超时' : (status === 'closed' ? '登录窗口已关闭' : '登录未完成'));
      lead = status === 'cancelled' ? (lg.message || '已取消登录，未保存 Cookie。') : (lg.error || lg.message || '登录未完成，未保存 Cookie。');
      if (lg.message && lg.error && lg.message !== lg.error) detail = `<p class="login-status-line">${esc(lg.message)}</p>`;
      detail += `<p class="login-status-line is-muted">本次未保存 Cookie，原有 Cookie 配置保持不变。</p>`;
      footer = `<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm login-btn" data-action="crawler-auth-login-close" data-testid="crawler-login-close">${icon('x', 'icon-sm')}<span>关闭</span></button>
        <button type="button" class="hm-btn hm-btn-primary hm-btn-sm login-btn login-primary" data-action="crawler-auth-login-retry" data-platform="${attr(platformKey)}" data-testid="crawler-login-retry">${icon('refresh', 'icon-sm')}<span>重新登录</span></button>`;
    }
    return `<div class="login-layer" data-testid="crawler-login-layer">
      <div class="login-backdrop" data-action="crawler-auth-login-close" aria-hidden="true"></div>
      <div class="login-dialog" role="dialog" aria-modal="true" aria-labelledby="crawlerLoginTitle" data-testid="crawler-login-modal">
        <button type="button" class="login-x" data-action="crawler-auth-login-close" data-testid="crawler-login-dismiss" aria-label="关闭登录窗口提示" title="${active ? '隐藏（登录在后台继续）' : '关闭'}">${icon('x', 'icon-md')}</button>
        <div class="login-head">
          ${iconHtml}
          <div class="login-head-copy">
            <span class="login-kicker">${icon('lock', 'icon-xs')} 登录获取 · ${esc(label)}</span>
            <h3 class="login-title" id="crawlerLoginTitle">${esc(title)}</h3>
            <p class="login-lead">${esc(lead)}</p>
          </div>
        </div>
        <div class="login-body" aria-live="polite" data-testid="crawler-login-body">
          ${active ? crawlerLoginProgressHTML(lg) : ''}
          ${detail}
          ${tips}
        </div>
        <div class="login-foot" data-testid="crawler-login-foot">${footer}</div>
      </div>
    </div>`;
  }
  function renderCrawlerLoginModal(force) {
    const root = document.getElementById('crawlerLoginRoot');
    if (!root) return;
    const lg = ensureCrawlerLoginState();
    const ca = ensureCrawlerAuthState();
    const sig = [lg.open ? 1 : 0, lg.status || '', lg.platform || '', lg.message || '', lg.error || '', lg.starting ? 1 : 0, lg.cancelBusy ? 1 : 0, lg.running ? 1 : 0,
      ca.platforms.pixiv && ca.platforms.pixiv.configured ? 1 : 0, ca.platforms.twitter && ca.platforms.twitter.configured ? 1 : 0, ca.platforms.weibo && ca.platforms.weibo.configured ? 1 : 0].join('|');
    const hasChild = !!root.firstElementChild;
    if (!force && lg.modalSig === sig && (lg.open ? hasChild : !hasChild)) return;
    const prevSig = String(lg.modalSig || '');
    const prevStatus = prevSig.split('|')[1] || '';
    const wasOpen = hasChild;
    lg.modalSig = sig;
    if (!lg.open) {
      root.innerHTML = '';
      document.body.classList.remove('login-modal-open');
      return;
    }
    root.innerHTML = crawlerLoginModalHTML(lg, ca);
    document.body.classList.add('login-modal-open');
    if (force || !wasOpen || prevStatus !== lg.status) {
      setTimeout(function () {
        if (!lg.open) return;
        const r = document.getElementById('crawlerLoginRoot');
        const el = r && r.querySelector('.login-btn-cancel:not(:disabled), .login-primary:not(:disabled), .login-x');
        if (el && typeof el.focus === 'function') {
          try { el.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
        }
      }, 40);
    }
  }
  function crawlerLoginLiveHTML(lg) {
    if (!crawlerLoginBusy(lg)) return '';
    const status = String(lg.status || '');
    const label = crawlerLoginPlatformLabel(lg.platform);
    const cancelling = status === 'cancelling' || !!lg.cancelBusy;
    const saving = status === 'saving';
    const starting = status === 'starting' || !!lg.starting;
    const msg = lg.message || '已弹出浏览器窗口，请在窗口中登录并保持窗口打开。';
    const cancelDisabled = cancelling || starting || !!lg.cancelBusy || saving;
    return `<div class="st-cookie-login-live" data-testid="crawler-login-status" role="status" aria-live="polite">
      <span class="spinner spinner-sm" aria-hidden="true"></span>
      <div class="st-login-live-copy">
        <b>${esc(cancelling ? '正在取消登录…' : (saving ? '登录成功，正在保存 Cookie…' : `正在等待 ${label} 登录…`))}</b>
        <span>${esc(saving ? '马上完成，请稍候…' : msg)}</span>
      </div>
      <button type="button" class="hm-btn hm-btn-sm login-btn login-btn-cancel st-login-cancel-btn" data-action="crawler-auth-login-cancel" data-testid="crawler-login-inline-cancel"${cancelDisabled ? ' disabled' : ''}>${cancelling ? '<span class="spinner spinner-sm"></span><span>正在取消…</span>' : `${icon('x', 'icon-sm')}<span>取消登录</span>`}</button>
    </div>`;
  }
  function crawlerAuthLoginRowHTML(key, ca, lg) {
    const label = CRAWLER_AUTH_LABELS[key] || key;
    const p = (ca.platforms && ca.platforms[key]) || { configured: false };
    const configured = !!p.configured;
    const busy = crawlerLoginBusy(lg);
    const status = String(lg.status || '');
    const activeHere = busy && String(lg.platform || '') === key;
    const cancelling = status === 'cancelling' || !!lg.cancelBusy;
    const starting = status === 'starting' || !!lg.starting;
    let btnLabel;
    if (key === 'pixiv') btnLabel = configured ? '重新登录获取' : '登录获取 Cookie';
    else btnLabel = configured ? '重新登录' : '登录获取';
    if (activeHere) btnLabel = cancelling ? '正在取消…' : (starting ? '正在打开…' : '等待登录…');
    const disabled = busy || !!ca.saving || !!ca.unavailable;
    const iconName = key === 'pixiv' ? 'pixiv' : (key === 'twitter' ? 'twitter' : 'weibo');
    const btnClass = key === 'pixiv' ? 'hm-btn hm-btn-primary hm-btn-sm st-login-btn' : 'hm-btn hm-btn-ghost hm-btn-sm st-login-btn';
    return `<div class="st-login-row${configured ? ' is-configured' : ''}" data-testid="crawler-login-row-${key}">
      <span class="st-login-icon" aria-hidden="true">${icon(iconName, 'icon-md')}</span>
      <div class="st-login-info">
        <div class="st-login-line"><span class="st-login-name">${esc(label)}</span>${crawlerAuthBadgeHTML(key, ca)}${configured ? `<button type="button" class="st-cookie-clear st-login-clear" data-action="crawler-auth-clear" data-platform="${attr(key)}" data-login-clear="${attr(key)}" data-testid="crawler-login-clear-${key}" title="清除已保存的 ${attr(label)} Cookie"${disabled ? ' disabled' : ''}>${icon('x', 'icon-xs')}<span>清除</span></button>` : ''}</div>
        <p class="st-login-desc">${esc(CRAWLER_LOGIN_DESC[key] || '')}</p>
      </div>
      <div class="st-login-action">
        <button type="button" class="${btnClass}" data-action="crawler-auth-login" data-platform="${attr(key)}" data-testid="crawler-login-btn-${key}"${disabled ? ' disabled' : ''}>${activeHere ? '<span class="spinner spinner-sm"></span>' : icon(iconName, 'icon-sm')}<span>${esc(btnLabel)}</span></button>
      </div>
    </div>`;
  }
  function crawlerAuthCardHTML() {
    const ca = ensureCrawlerAuthState();
    const lg = ensureCrawlerLoginState();
    const saving = !!ca.saving;
    const unavailable = !!ca.unavailable;
    const loading = !!ca.loading && !ca.loaded;
    const busy = crawlerLoginBusy(lg);
    let notice = '';
    if (unavailable) {
      notice = `<div class="st-cookie-notice is-warn" role="status" data-testid="crawler-auth-unavailable">${icon('alert-triangle', 'icon-sm')}<div><b>登录 Cookie 暂不可用</b><span>${esc(ca.error || '登录 Cookie 功能需要重启软件后可用（当前运行的服务尚未包含对应接口）。')} 重启后刷新本页即可配置。</span></div></div>`;
    } else if (ca.error) {
      notice = `<div class="st-cookie-notice is-error" role="alert" data-testid="crawler-auth-error">${icon('alert-triangle', 'icon-sm')}<div><b>读取或保存失败</b><span>${esc(ca.error)}</span></div></div>`;
    }
    let loginNotice = '';
    if (!unavailable && !busy && !lg.running && (lg.endpointMissing || lg.apiError)) {
      loginNotice = `<div class="st-cookie-notice is-warn" role="status" data-testid="crawler-login-unavailable">${icon('alert-triangle', 'icon-sm')}<div><b>软件内登录暂不可用</b><span>${esc(lg.apiError || '软件内登录获取 Cookie 需要重启软件后可用（当前运行的服务尚未包含登录接口）。')}</span></div></div>`;
    }
    const saveDisabled = saving || unavailable || busy || !crawlerAuthHasPendingInputs();
    const manualOpen = !!store.crawlerAuthManualOpen;
    return `<section class="st-cookie-card st-cookie-login-card${unavailable ? ' is-unavailable' : ''}" data-testid="crawler-auth-card" aria-labelledby="stCookieTitle">
      <div class="st-cookie-head">
        <div class="st-cookie-head-copy">
          <span class="st-log-kicker">${icon('lock', 'icon-xs')} LOGIN COOKIES · 自动获取</span>
          <h2 class="st-cookie-title" id="stCookieTitle">登录 Cookie</h2>
          <p class="st-cookie-lead">在软件内登录一次，即可自动获取并保存登录 Cookie。仅保存在本机，用于 R18 / 受限作品的抓取与关注预览；不会上传到任何第三方服务，也不回显完整 Cookie。</p>
        </div>
        <span class="st-cookie-shield" aria-hidden="true">${icon('shield', 'icon-sm')}</span>
      </div>
      ${loading ? `<div class="st-cookie-loading"><span class="spinner spinner-sm"></span><span>正在读取 Cookie 配置状态…</span></div>` : ''}
      ${notice}
      ${crawlerLoginLiveHTML(lg)}
      ${loginNotice}
      <div class="st-login-list" data-testid="crawler-login-list">
        ${CRAWLER_AUTH_KEYS.map(function (k) { return crawlerAuthLoginRowHTML(k, ca, lg); }).join('')}
      </div>
      <details class="st-cookie-advanced" data-cookie-advanced data-testid="crawler-auth-advanced"${manualOpen ? ' open' : ''}>
        <summary class="st-cookie-advanced-summary" data-testid="crawler-auth-advanced-toggle">${icon('terminal', 'icon-xs')}<span>高级：手动粘贴 Cookie（备用）</span><span class="st-cookie-advanced-hint">默认隐藏 · 需要时展开</span></summary>
        <div class="st-cookie-advanced-body">
          <p class="st-cookie-advanced-note">${icon('info', 'icon-xs')}<span>仅在无法使用软件内登录窗口时使用：从已登录的浏览器复制 Cookie 粘贴到对应平台后点保存；留空不会覆盖已有配置。也可点各平台旁的「清除」移除已保存的 Cookie。</span></p>
          <div class="st-cookie-fields">
            ${crawlerAuthFieldHTML('pixiv', ca, { hideBadge: true })}
            ${crawlerAuthFieldHTML('twitter', ca, { hideBadge: true })}
            ${crawlerAuthFieldHTML('weibo', ca, { hideBadge: true })}
          </div>
          <div class="st-cookie-foot">
            <p class="st-cookie-foot-note">${icon('info', 'icon-xs')}<span>输入后点「保存 Cookie」写入本机；只提交已填写的平台，留空不会覆盖已有配置。「清除」会移除该平台的 Cookie。</span></p>
            <button type="button" class="hm-btn hm-btn-primary hm-btn-sm st-cookie-save${saving ? ' is-busy' : ''}" id="crawlerAuthSaveBtn" data-action="crawler-auth-save" data-testid="crawler-auth-save"${saveDisabled ? ' disabled' : ''}>${saving ? `<span class="spinner spinner-sm"></span><span>保存中…</span>` : `${icon('save', 'icon-sm')}<span>保存 Cookie</span>`}</button>
          </div>
        </div>
      </details>
    </section>`;
  }
  async function saveCrawlerAuth() {
    const ca = ensureCrawlerAuthState();
    if (ca.saving) return;
    if (crawlerLoginBusy()) { showToast('登录窗口进行中，请先完成或取消登录。', 'info'); return; }
    if (ca.unavailable) { showToast(ca.error || '登录 Cookie 功能需要重启软件后可用。', 'error'); return; }
    const updates = crawlerAuthPendingUpdates();
    const keys = Object.keys(updates);
    if (!keys.length) { showToast('请先输入要保存的 Cookie（至少填写 Pixiv 的 PHPSESSID）', 'info'); return; }
    ca.saving = true;
    ca.error = '';
    updateCrawlerAuthButtons();
    try {
      let res;
      try {
        res = await api('/api/crawler-auth', { method: 'POST', body: updates });
      } catch (e1) {
        if (Number(e1.status) === 400 && keys.length === 1) {
          res = await api('/api/crawler-auth', { method: 'POST', body: { platform: keys[0], cookie: updates[keys[0]] } });
        } else {
          throw e1;
        }
      }
      let parsed = extractCrawlerAuthPlatforms(res);
      if (!parsed) {
        parsed = Object.assign({}, ca.platforms);
        keys.forEach(function (k) { parsed[k] = { configured: true, updated_at: ca.loadedAt ? new Date(ca.loadedAt).toISOString() : '' }; });
      }
      ca.platforms = parsed;
      keys.forEach(function (k) {
        store.crawlerAuthInputs[k] = '';
        const dom = document.getElementById('crawlerAuth' + k.charAt(0).toUpperCase() + k.slice(1));
        if (dom) dom.value = '';
      });
      ca.unavailable = false;
      ca.loaded = true;
      ca.loadedAt = Date.now();
      ca.saving = false;
      showToast(keys.length > 1 ? '已保存 ' + keys.map(function (k) { return CRAWLER_AUTH_LABELS[k] || k; }).join('、') + ' 的 Cookie' : '已保存 ' + (CRAWLER_AUTH_LABELS[keys[0]] || keys[0]) + ' 的 Cookie', 'ok');
      if (store.route === 'settings') renderCurrentView();
      else updateCrawlerAuthButtons();
      loadCrawlerAuth(true).then(function () { if (store.route === 'settings') { renderCurrentView(); } });
    } catch (err) {
      ca.saving = false;
      const msg = crawlerAuthFriendlyError(err);
      if (crawlerAuthEndpointMissing(err)) ca.unavailable = true;
      ca.error = msg;
      showToast(msg, 'error');
      if (store.route === 'settings') renderCurrentView();
    }
  }
  async function clearCrawlerAuth(key) {
    const ca = ensureCrawlerAuthState();
    if (ca.saving) return;
    if (crawlerLoginBusy()) { showToast('登录窗口进行中，请先完成或取消登录。', 'info'); return; }
    if (CRAWLER_AUTH_KEYS.indexOf(key) < 0) return;
    if (ca.unavailable) { showToast(ca.error || '登录 Cookie 功能需要重启软件后可用。', 'error'); return; }
    ca.saving = true;
    ca.error = '';
    updateCrawlerAuthButtons();
    try {
      let res;
      try {
        res = await api('/api/crawler-auth', { method: 'POST', body: { [key]: '' } });
      } catch (e1) {
        if (Number(e1.status) === 400 || Number(e1.status) === 422) {
          res = await api('/api/crawler-auth', { method: 'POST', body: { platform: key, clear: true } });
        } else {
          throw e1;
        }
      }
      let parsed = extractCrawlerAuthPlatforms(res);
      if (!parsed) {
        parsed = Object.assign({}, ca.platforms);
        parsed[key] = { configured: false, updated_at: '' };
      }
      ca.platforms = parsed;
      store.crawlerAuthInputs[key] = '';
      const dom = document.getElementById('crawlerAuth' + key.charAt(0).toUpperCase() + key.slice(1));
      if (dom) dom.value = '';
      ca.unavailable = false;
      ca.loaded = true;
      ca.loadedAt = Date.now();
      ca.saving = false;
      showToast('已清除 ' + (CRAWLER_AUTH_LABELS[key] || key) + ' 的登录 Cookie', 'ok');
      if (store.route === 'settings') renderCurrentView();
      else updateCrawlerAuthButtons();
      loadCrawlerAuth(true).then(function () { if (store.route === 'settings') renderCurrentView(); });
    } catch (err) {
      ca.saving = false;
      const msg = crawlerAuthFriendlyError(err);
      if (crawlerAuthEndpointMissing(err)) ca.unavailable = true;
      ca.error = msg;
      showToast(msg, 'error');
      if (store.route === 'settings') renderCurrentView();
    }
  }

  /* ===== 登录状态机：启动 / 轮询 / 取消 / 收尾 ===== */
  function clearCrawlerLoginTimer(lg) {
    if (lg && lg.pollTimer) {
      clearTimeout(lg.pollTimer);
      lg.pollTimer = null;
    }
  }
  function scheduleCrawlerLoginPoll(gen, delay) {
    const lg = ensureCrawlerLoginState();
    clearCrawlerLoginTimer(lg);
    const wait = (typeof delay === 'number' && delay >= 0) ? delay : CRAWLER_LOGIN_POLL_MS;
    lg.pollTimer = setTimeout(function () {
      lg.pollTimer = null;
      pollCrawlerLogin(gen);
    }, wait);
  }
  async function finalizeCrawlerLogin(lg, gen) {
    lg = lg || ensureCrawlerLoginState();
    if (typeof gen === 'number' && gen !== lg.gen) return;
    clearCrawlerLoginTimer(lg);
    const status = String(lg.status || 'idle');
    const key = status + '|' + (lg.finishedAt || lg.updatedAt || '') + '|' + (lg.error || '');
    const fresh = lg.handledKey !== key;
    lg.handledKey = key;
    lg.starting = false;
    lg.cancelBusy = false;
    lg.running = false;
    if (fresh) {
      if (status === 'success') {
        try { await loadCrawlerAuth(true); } catch (e) { /* ignore */ }
        showToast(lg.message || (crawlerLoginPlatformLabel(lg.platform) + ' 登录成功，Cookie 已保存（仅存于本机）。'), 'ok');
      } else if (status === 'cancelled') {
        showToast(lg.message || '已取消登录，未保存 Cookie。', 'info');
      } else if (status === 'timeout') {
        showToast(lg.error || '登录超时，未保存 Cookie。请重新发起登录。', 'error');
      } else if (status === 'closed') {
        showToast(lg.error || '浏览器窗口已关闭，登录已取消，未保存 Cookie。', 'error');
      } else {
        showToast(lg.error || lg.message || '登录未完成，未保存 Cookie。', 'error');
      }
    }
    if (store.route === 'settings') renderCurrentView();
    renderCrawlerLoginModal();
  }
  async function startCrawlerAuthLogin(key) {
    const lg = ensureCrawlerLoginState();
    if (typeof key !== 'string' || CRAWLER_AUTH_KEYS.indexOf(key) < 0) { showToast('不支持的登录平台。', 'error'); return; }
    if (lg.starting || lg.cancelBusy) return;
    if (lg.endpointMissing) { showToast(crawlerLoginFriendlyError({ status: 404, code: 'not_found' }), 'error'); return; }
    if (lg.running || CRAWLER_LOGIN_ACTIVE.indexOf(String(lg.status || '')) >= 0) {
      /* 已有会话在运行：重新打开等待弹窗并接管轮询，不重复启动。 */
      lg.open = true;
      renderCrawlerLoginModal(true);
      if (!lg.pollTimer) {
        const gen = (lg.gen || 0) + 1;
        lg.gen = gen;
        scheduleCrawlerLoginPoll(gen, 300);
      }
      return;
    }
    clearCrawlerLoginTimer(lg);
    const gen = (lg.gen || 0) + 1;
    lg.gen = gen;
    lg.open = true;
    lg.starting = true;
    lg.cancelBusy = false;
    lg.running = true;
    lg.status = 'starting';
    lg.platform = key;
    lg.message = '正在打开登录窗口…';
    lg.error = '';
    lg.apiError = '';
    lg.pollErrors = 0;
    lg.handledKey = '';
    lg.finishedAt = '';
    lg.startedAt = '';
    lg.updatedAt = '';
    renderCrawlerLoginModal(true);
    if (store.route === 'settings') renderCurrentView();
    try {
      const res = await api('/api/crawler-auth/login', { method: 'POST', body: { platform: key } });
      if (gen !== lg.gen) return;
      lg.starting = false;
      const snap = applyCrawlerLoginSnapshot(res);
      if (!snap) {
        lg.running = true;
        lg.status = 'waiting';
        lg.platform = key;
        lg.message = (res && res.message) || '已弹出浏览器窗口，请在窗口中登录并保持窗口打开。';
      } else {
        lg.platform = lg.platform || key;
        if (!lg.running && CRAWLER_LOGIN_TERMINAL.indexOf(lg.status) < 0) {
          lg.running = true;
          lg.status = 'waiting';
        }
      }
      if (!lg.running) {
        await finalizeCrawlerLogin(lg, gen);
        return;
      }
      renderCrawlerLoginModal(true);
      if (store.route === 'settings') renderCurrentView();
      scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
    } catch (err) {
      if (gen !== lg.gen) return;
      lg.starting = false;
      const st = Number(err && err.status) || 0;
      const errPayload = err && (err.payload || err.data);
      const code = String((err && (err.code || (errPayload && errPayload.error))) || '');
      if (st === 409 || code === 'login_busy') {
        /* 已有会话（另一个标签页/窗口启动，或旧请求尚未结束）：后端 409 会带回当前 login 状态。 */
        let snap = null;
        const busyPayload = err && (err.data || err.payload);
        if (busyPayload) snap = applyCrawlerLoginSnapshot(busyPayload);
        if (!snap) {
          try {
            const res2 = await api('/api/crawler-auth/login');
            if (gen === lg.gen) snap = applyCrawlerLoginSnapshot(res2);
          } catch (e2) { /* ignore */ }
        }
        if (gen !== lg.gen) return;
        if (snap && snap.running) {
          lg.open = true;
          if (!lg.message) lg.message = '已有登录任务正在进行，已为你显示当前状态。';
          renderCrawlerLoginModal(true);
          if (store.route === 'settings') renderCurrentView();
          scheduleCrawlerLoginPoll(gen, 800);
          return;
        }
      }
      let msg = crawlerLoginFriendlyError(err);
      if (code === 'login_busy' && st !== 409) msg = '已有登录任务正在进行，请稍候。';
      lg.running = false;
      lg.status = 'error';
      lg.open = true;
      lg.message = '登录窗口启动失败，未保存 Cookie。';
      lg.error = msg;
      if (st === 404 || st === 405 || st === 501 || code === 'not_found') {
        lg.endpointMissing = true;
        lg.apiError = msg;
      } else if (st === 503 || code === 'crawler_login_unavailable') {
        lg.apiError = msg;
      }
      renderCrawlerLoginModal(true);
      if (store.route === 'settings') renderCurrentView();
      showToast(msg, 'error');
    }
  }
  async function pollCrawlerLogin(gen) {
    const lg = ensureCrawlerLoginState();
    if (gen !== lg.gen) return;
    if (lg.starting || lg.cancelBusy) {
      scheduleCrawlerLoginPoll(gen, 700);
      return;
    }
    try {
      const res = await api('/api/crawler-auth/login');
      if (gen !== lg.gen) return;
      lg.pollErrors = 0;
      const beforeSig = lg.modalSig;
      const snap = applyCrawlerLoginSnapshot(res);
      if (!snap) {
        scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
        return;
      }
      if (lg.running) {
        renderCrawlerLoginModal();
        if (store.route === 'settings' && beforeSig !== lg.modalSig) renderCurrentView();
        scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
        return;
      }
      const status = String(lg.status || 'idle');
      if (status === 'idle') {
        lg.status = 'error';
        lg.error = '登录会话已结束，但未返回结果，请重试。';
        lg.message = '登录未完成，未保存 Cookie。';
      }
      await finalizeCrawlerLogin(lg, gen);
    } catch (err) {
      if (gen !== lg.gen) return;
      const rejected = crawlerLoginRejectedSnapshot(err);
      if (rejected) {
        lg.pollErrors = 0;
        const beforeSig = lg.modalSig;
        applyCrawlerLoginSnapshot(rejected);
        if (lg.running) {
          renderCrawlerLoginModal();
          if (store.route === 'settings' && beforeSig !== lg.modalSig) renderCurrentView();
          scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
          return;
        }
        if (String(lg.status || '') === 'idle') {
          lg.status = 'error';
          lg.error = '登录会话已结束，但未返回结果，请重试。';
          lg.message = '登录未完成，未保存 Cookie。';
        }
        await finalizeCrawlerLogin(lg, gen);
        return;
      }
      lg.pollErrors = (lg.pollErrors || 0) + 1;
      const st = Number(err && err.status) || 0;
      const payload = err && (err.payload || err.data);
      const code = String((err && (err.code || (payload && payload.error))) || '');
      const hardStop = st === 404 || st === 405 || st === 501 || st === 503 || st === 0 || code === 'crawler_login_unavailable';
      if (hardStop || lg.pollErrors >= CRAWLER_LOGIN_POLL_MAX_ERRORS) {
        const msg = crawlerLoginFriendlyError(err);
        lg.running = false;
        lg.starting = false;
        lg.cancelBusy = false;
        lg.status = 'error';
        lg.message = '无法获取登录窗口状态，登录结果未知。';
        lg.error = hardStop ? msg : '多次读取登录状态失败，请检查本地服务后重试。';
        lg.apiError = msg;
        if (st === 404 || st === 405 || st === 501) lg.endpointMissing = true;
        await finalizeCrawlerLogin(lg, gen);
        return;
      }
      scheduleCrawlerLoginPoll(gen, CRAWLER_LOGIN_POLL_MS);
    }
  }
  async function cancelCrawlerAuthLogin() {
    const lg = ensureCrawlerLoginState();
    if (lg.cancelBusy || lg.status === 'cancelling') return;
    if (!lg.running && !lg.starting) { closeCrawlerLoginModal(); return; }
    const gen = lg.gen;
    lg.cancelBusy = true;
    lg.status = 'cancelling';
    lg.message = '正在取消登录，窗口即将关闭…';
    renderCrawlerLoginModal(true);
    if (store.route === 'settings') renderCurrentView();
    try {
      const res = await api('/api/crawler-auth/login/cancel', { method: 'POST', body: {} });
      if (gen !== lg.gen) return;
      lg.cancelBusy = false;
      let snap = applyCrawlerLoginSnapshot(res);
      if (!snap) {
        try {
          const cur = await api('/api/crawler-auth/login');
          if (gen === lg.gen) snap = applyCrawlerLoginSnapshot(cur);
        } catch (e2) { /* handled by poll */ }
      }
      if (gen !== lg.gen) return;
      if (lg.running || CRAWLER_LOGIN_ACTIVE.indexOf(String(lg.status || '')) >= 0) {
        renderCrawlerLoginModal(true);
        if (store.route === 'settings') renderCurrentView();
        scheduleCrawlerLoginPoll(gen, 700);
        return;
      }
      await finalizeCrawlerLogin(lg, gen);
    } catch (err) {
      if (gen !== lg.gen) return;
      lg.cancelBusy = false;
      const st = Number(err && err.status) || 0;
      const msg = crawlerLoginFriendlyError(err);
      if (st === 404 || st === 405 || st === 501) { lg.endpointMissing = true; lg.apiError = msg; }
      else if (st === 503) lg.apiError = msg;
      showToast('取消登录请求失败：' + msg, 'error');
      renderCrawlerLoginModal(true);
      if (store.route === 'settings') renderCurrentView();
      scheduleCrawlerLoginPoll(gen, 1000);
    }
  }
  function closeCrawlerLoginModal() {
    const lg = ensureCrawlerLoginState();
    lg.open = false;
    renderCrawlerLoginModal(true);
  }

  function renderSettingsView() {
    if (!store.settingsLoaded && !store.settings && !store.settingsLoadError) return loadingBlock('正在读取同步设置…');
    if (!store.settings && store.settingsLoadError) {
      return `<div class="st-view"><div class="empty-state st-load-error"><span class="empty-icon">${icon('alert-triangle')}</span><h3>暂时无法读取设置</h3><p>${esc(store.settingsLoadError)}</p><button type="button" class="hm-btn hm-btn-primary hm-btn-sm" data-action="refresh-settings">${icon('rotate-ccw', 'icon-sm')}<span>重新读取</span></button></div></div>`;
    }
    const s = store.settings || {};
    const d = ensureSettingsDraft();
    const save = settingsSaveState();
    const errors = save.errors;
    const saving = !!store.settingsSaving;
    const info = getSyncInfo();
    const schedInfo = schedulerDisplayInfo();
    const sources = settingsSourceOptions();
    const presets = asArray(s.interval_options && s.interval_options.length ? s.interval_options : [1, 6, 12, 24, 72]);
    const min = Number(s.min_interval_hours != null ? s.min_interval_hours : 0.25);
    const max = Number(s.max_interval_hours != null ? s.max_interval_hours : 720);
    const nextRun = s.next_run || '';
    const running = isSyncRunning();
    const eagleRunning = isEagleRunning();
    const st = store.stats || {};
    const eagleState = eagleStateData();
    const eaglePill = eaglePillInfo();
    const ai = getSyncInfo();
    const dirtyHintText = saving ? '正在保存设置…' : (Object.keys(save.errors).length ? '请先修正表单中的错误' : (save.dirty ? '有未保存的修改' : '已与服务器同步'));
    const dirtyHintCls = saving ? 'is-saving' : (Object.keys(save.errors).length ? 'is-invalid' : (save.dirty ? 'is-dirty' : 'is-clean'));
    const intervalPresetActive = function (v) { return Math.abs(Number(d.interval) - Number(v)) < 1e-9; };
    const sourceCards = sources.map(function (o) {
      const checked = asArray(d.sources).indexOf(o.key) >= 0;
      return `<label class="st-source-card${checked ? ' is-checked' : ''}">
        <input type="checkbox" class="st-source-input" data-setting="source" value="${attr(o.key)}"${checked ? ' checked' : ''}>
        <span class="st-source-mark">${esc(sourceMark(o.key))}</span>
        <span class="st-source-copy"><span class="st-source-name">${esc(o.label)}</span></span>
        <span class="st-source-check" aria-hidden="true">${icon('check', 'icon-xs')}</span>
      </label>`;
    }).join('');
    return `<div class="st-view">
      <header class="st-head">
        <div class="st-head-copy"><h1 class="st-title">设置</h1></div>
        <div class="st-head-side"><div class="st-head-actions"><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="refresh-settings"${store.actionBusy.refresh ? ' disabled' : ''}>${icon('refresh', 'icon-sm' + (store.actionBusy.refresh ? ' is-spin' : ''))}<span>刷新</span></button></div></div>
      </header>

      ${store.settingsLoadError ? `<div class="eg-alert st-alert" role="alert"><span class="eg-alert-ic">${icon('alert-triangle', 'icon-sm')}</span><div><b>设置刷新失败</b><p>${esc(store.settingsLoadError)}</p></div><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="refresh-settings">${icon('refresh', 'icon-sm')}<span>重试</span></button></div>` : ''}

      <div class="st-layout">
        <div class="st-form-panel">
          <div class="st-form-head"><div><h2 class="st-form-title">同步</h2></div><span class="dirty-hint ${dirtyHintCls}" id="settingsDirtyHint" role="status">${esc(dirtyHintText)}</span></div>

          <label class="safe-toggle" for="safeModeToggle">
            <div class="st-setting-copy"><h3 class="st-setting-title">全年龄筛选</h3><p class="st-setting-desc">关闭后允许 R-18 / sensitive 内容</p></div>
            <span class="st-switch"><input id="safeModeToggle" type="checkbox" class="st-switch-input" data-setting="safe_mode"${d.safe_mode ? ' checked' : ''}><span class="st-switch-track"><span class="st-switch-thumb"></span></span><span class="st-switch-text">${d.safe_mode ? '已开启' : '已关闭'}</span></span>
          </label>

          <div class="st-form-section">
            <div class="st-setting-row">
              <div class="st-setting-copy"><h3 class="st-setting-title">自动更新</h3><p class="st-setting-desc">按间隔刷新画师资料</p></div>
              <label class="st-switch" aria-label="启用定时自动更新"><input type="checkbox" class="st-switch-input" data-setting="enabled"${d.enabled ? ' checked' : ''}><span class="st-switch-track"><span class="st-switch-thumb"></span></span><span class="st-switch-text">${d.enabled ? '已开启' : '已关闭'}</span></label>
            </div>
          </div>

          <div class="st-form-section">
            <div class="st-setting-row st-setting-row-top">
              <div class="st-setting-copy"><h3 class="st-setting-title">更新间隔</h3><p class="st-setting-desc">${esc(String(min))}–${esc(String(max))} 小时</p></div>
              <div class="st-interval-presets" role="group" aria-label="常用更新间隔">
                ${presets.map(function (v) { return `<button type="button" class="st-preset${intervalPresetActive(v) ? ' is-active' : ''}" data-action="settings-preset" data-value="${attr(String(v))}" aria-pressed="${intervalPresetActive(v) ? 'true' : 'false'}">${esc(String(v))} 小时</button>`; }).join('')}
              </div>
            </div>
            <div class="st-interval-row">
              <span class="st-interval-prefix">每</span>
              <div class="st-interval-field"><input id="settingsInterval" class="input st-interval-input${errors.interval ? ' is-invalid' : ''}" type="number" inputmode="decimal" min="${attr(String(min))}" max="${attr(String(max))}" step="0.25" value="${attr(d.interval)}" data-setting="interval" aria-describedby="settingsIntervalHelp settingsIntervalError" aria-invalid="${errors.interval ? 'true' : 'false'}" autocomplete="off"><span class="st-interval-unit">小时</span></div>
              <span class="st-interval-derived" id="settingsIntervalDerived">${esc(intervalDerivedText(d.interval))}</span>
            </div>
            <p class="st-field-hint" id="settingsIntervalHelp">下次运行：${nextRun ? esc(fmtDateTime(nextRun)) : '尚未排期'}</p>
            <p class="st-field-error" id="settingsIntervalError" data-error-for="interval" role="alert"${errors.interval ? '' : ' hidden'}>${esc(errors.interval || '')}</p>
          </div>

          <div class="st-form-section">
            <div class="st-setting-row st-setting-row-top">
              <div class="st-setting-copy"><h3 class="st-setting-title">同步来源</h3></div>
              <span class="st-source-total" id="settingsSourceCount">${d.sources.length} / ${sources.length}</span>
            </div>
            <div class="st-sources" role="group" aria-label="同步来源">${sourceCards || `<span class="st-field-hint">暂无可用来源</span>`}</div>
            <p class="st-field-warning" id="settingsSourcesWarning"${d.sources.length ? ' hidden' : ''}>${icon('alert-triangle', 'icon-xs')}<span>未选择来源</span></p>
            <p class="st-field-error" data-error-for="sources" role="alert"${errors.sources ? '' : ' hidden'}>${esc(errors.sources || '')}</p>
          </div>

          <div class="st-form-section">
            <div class="st-setting-row">
              <div class="st-setting-copy"><h3 class="st-setting-title">同步 Eagle</h3><p class="st-setting-desc">自动刷新后整理「${esc((eagleState && eagleState.root_folder) || '画师收集器')}」里的爬虫完整作品（预览图不进入 Eagle）</p></div>
              <label class="st-switch" aria-label="自动刷新后同步 Eagle 中的爬虫完整作品"><input type="checkbox" class="st-switch-input" data-setting="sync_eagle"${d.sync_eagle ? ' checked' : ''}><span class="st-switch-track"><span class="st-switch-thumb"></span></span><span class="st-switch-text">${d.sync_eagle ? '已开启' : '已关闭'}</span></label>
            </div>
          </div>

          <div class="st-save-row">
            <button type="button" class="hm-btn hm-btn-primary st-save-btn${saving ? ' is-busy' : ''}" data-action="save-settings" id="settingsSaveBtn"${(!save.dirty || !save.valid || saving) ? ' disabled' : ''}>${icon(saving ? 'refresh' : 'save', 'icon-sm' + (saving ? ' is-spin' : ''))}<span>${saving ? '保存中…' : '保存设置'}</span></button>
            <button type="button" class="hm-btn hm-btn-ghost st-reset-btn" data-action="reset-settings" id="settingsResetBtn"${(!save.dirty && !Object.keys(errors).length) || saving ? ' disabled' : ''}>${icon('rotate-ccw', 'icon-sm')}<span>重置更改</span></button>
            <p class="st-save-note">只保存设置，不触发同步</p>
          </div>
          ${d.enabled && d.sync_eagle ? `<div class="st-save-preview"><span class="st-save-preview-ic">${icon('calendar', 'icon-xs')}</span><p>每 <b>${esc(fmtHours(validIntervalNumber(d.interval)))}</b> 同步 <b>${esc(triggerSourceLabels(d.sources))}</b>，并同步 Eagle</p></div>` : (d.sources.length === 0 ? `<div class="st-save-preview is-warn"><span class="st-save-preview-ic">${icon('alert-triangle', 'icon-xs')}</span><p>未选择同步来源</p></div>` : '')}
        </div>

        <aside class="st-side">
          <section class="st-side-card st-next-card" aria-labelledby="stNextTitle">
            <div class="st-side-head"><span class="st-side-ic tone-${schedInfo.tone}">${icon('clock', 'icon-sm')}</span><span class="hm-pill tone-${running ? 'running' : schedInfo.tone}">${running ? '同步中' : esc(schedInfo.text)}</span></div>
            <h2 class="st-side-title" id="stNextTitle">下次定时更新</h2>
            <div class="st-next-value">${nextRun ? esc(fmtNextRun(nextRun)) : (schedInfo.enabled ? '等待排期' : '已关闭')}</div>
            <div class="st-next-full">${nextRun ? esc(fmtDateTime(nextRun)) : (schedInfo.enabled ? '等待排期' : '自动更新已关闭')}</div>
            <dl class="st-side-meta">
              <div><dt>自动更新</dt><dd>${schedInfo.enabled ? '已开启' : '已关闭'}</dd></div>
              <div><dt>更新间隔</dt><dd>每 ${esc(fmtHours(s.interval_hours != null ? s.interval_hours : 12))}</dd></div>
              <div><dt>调度器</dt><dd>${schedInfo.sched && schedInfo.sched.alive === true ? '运行中' : (schedInfo.enabled ? '未运行' : '已停用')}</dd></div>
              <div><dt>上次触发</dt><dd>${schedInfo.sched && schedInfo.sched.last_trigger ? esc(fmtDateTime(schedInfo.sched.last_trigger)) : '—'}</dd></div>
              ${schedInfo.sched && schedInfo.sched.last_tick ? `<div><dt>最近心跳</dt><dd>${esc(fmtDateTime(schedInfo.sched.last_tick))}${schedInfo.sched.tick_seconds ? ` · ${esc(String(schedInfo.sched.tick_seconds))}s` : ''}</dd></div>` : ''}
              ${schedInfo.sched && schedInfo.sched.last_error ? `<div><dt>调度错误</dt><dd class="is-error">${esc(schedInfo.sched.last_error)}</dd></div>` : ''}
            </dl>
            <div class="st-side-actions"><button type="button" class="hm-btn hm-btn-primary hm-btn-sm${running || store.actionBusy.sync ? ' is-busy' : ''}" data-action="trigger-sync"${running || store.actionBusy.sync ? ' disabled' : ''}>${icon(running ? 'refresh' : 'rotate-ccw', 'icon-sm' + (running || store.actionBusy.sync ? ' is-spin' : ''))}<span>${running ? '同步中…' : (store.actionBusy.sync ? '正在启动…' : '立即同步')}</span></button></div>
          </section>

          <section class="st-side-card st-eagle-brief" aria-labelledby="stEagleTitle">
            <div class="st-side-head"><span class="st-side-ic tone-ok">${icon('eagle', 'icon-sm')}</span><span class="hm-pill tone-${eaglePill.tone}">${esc(eaglePill.text)}</span></div>
            <h2 class="st-side-title" id="stEagleTitle">${esc((eagleState && eagleState.root_folder) || '画师收集器')}</h2>
            <div class="st-eagle-counts"><div><b>${eagleState ? fmtInt(eagleFolderCount(eagleState)) : '—'}</b><span>画师文件夹</span></div><div><b>${eagleState ? fmtInt(eagleWorksCount(eagleState)) : '—'}</b><span>已导入作品</span></div><div><b>${eagleState && eagleState.last_sync ? esc(fmtShort(eagleState.last_sync)) : '—'}</b><span>最近同步</span></div></div>
            <p class="st-side-desc">${esc(eagleRunning ? 'Eagle 同步进行中…' : (eagleState && eagleState.message ? eagleState.message : ''))}</p>
            <div class="st-side-actions">
              <button type="button" class="hm-btn hm-btn-dark hm-btn-sm${eagleRunning || store.actionBusy.eagle ? ' is-busy' : ''}" data-action="trigger-eagle-sync"${eagleRunning || store.actionBusy.eagle ? ' disabled' : ''}>${icon(eagleRunning ? 'refresh' : 'rotate-ccw', 'icon-sm' + (eagleRunning || store.actionBusy.eagle ? ' is-spin' : ''))}<span>${eagleRunning ? 'Eagle 同步中…' : (store.actionBusy.eagle ? '正在启动…' : '同步 Eagle')}</span></button>
              <a class="hm-status-link" href="#/eagle">Eagle 档案 ${icon('arrow-right', 'icon-xs')}</a>
            </div>
          </section>
        </aside>
      </div>

      ${crawlerAuthCardHTML()}

      ${settingsExtensionCardHTML()}

      <section class="st-activity" aria-labelledby="stActivityTitle">
        <div class="st-activity-head">
          <h2 class="st-activity-title" id="stActivityTitle">同步日志</h2>
          <div class="st-activity-actions"><span class="st-activity-updated">${info.lastTick ? `最近检查 ${esc(fmtDateTime(info.lastTick))}` : '状态来自本地服务'}</span><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="refresh-sync"${store.actionBusy.refresh ? ' disabled' : ''}>${icon('refresh', 'icon-sm' + (store.actionBusy.refresh ? ' is-spin' : ''))}<span>刷新同步状态</span></button></div>
        </div>
        <div id="syncActivity" aria-live="polite">${syncActivityHTML()}</div>
      </section>
      <footer class="hm-footline"><span>设置保存于 data/settings.json</span><a href="#/artists">画师档案</a></footer>
    </div>`;
  }

  /* 设置页：Chrome 关注采集插件安装卡（路径与扩展目录保持一致；复制按钮复用全局 copy-text） */
  function settingsExtensionCardHTML() {
    const path = FOLLOWING_EXTENSION_PATH;
    return `<section class="st-extension-card" data-testid="settings-extension-card" aria-labelledby="stExtensionTitle">
      <div class="st-ext-head">
        <div class="st-ext-heading">
          <span class="st-ext-eyebrow">${icon('sparkles', 'icon-xs')}<span>CHROME EXTENSION</span><span>·</span><span>关注采集</span></span>
          <h2 class="st-ext-title" id="stExtensionTitle">Chrome 关注采集插件</h2>
          <p class="st-ext-lede">在已登录的 Chrome 里打开各站的关注页，用插件一键采集关注画师；回到「关注列表」，挑出喜欢的加入档案，或为已入档的画师更新预览图。</p>
        </div>
        <div class="st-ext-actions">
          <button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="copy-text" data-copy="${attr(path)}" data-testid="extension-copy-path" title="复制 ${attr(path)}">${icon('copy', 'icon-sm')}<span>复制扩展路径</span></button>
          <a class="hm-btn hm-btn-primary hm-btn-sm" href="#/following" data-testid="extension-open-following">${icon('bookmark', 'icon-sm')}<span>打开关注列表</span>${icon('arrow-right', 'icon-sm')}</a>
        </div>
      </div>
      <ol class="st-ext-steps" aria-label="插件安装与使用步骤">
        <li class="st-ext-step"><span class="st-ext-step-no" aria-hidden="true">01</span><div class="st-ext-step-body"><b>打开扩展页并启用开发者模式</b><p>Chrome 地址栏输入 <code>chrome://extensions</code>，打开右上角「开发者模式」。</p></div></li>
        <li class="st-ext-step"><span class="st-ext-step-no" aria-hidden="true">02</span><div class="st-ext-step-body"><b>加载已解压的扩展程序</b><p>点「加载已解压的扩展程序」，选择 <code class="st-ext-path">${esc(path)}</code>；可先复制路径再粘贴。</p></div></li>
        <li class="st-ext-step"><span class="st-ext-step-no" aria-hidden="true">03</span><div class="st-ext-step-body"><b>在关注页用插件采集</b><p>打开已登录的 Pixiv、X、Bilibili 等关注页，点插件里的「获取本页」或「获取全部」，等待采集完成。</p></div></li>
        <li class="st-ext-step"><span class="st-ext-step-no" aria-hidden="true">04</span><div class="st-ext-step-body"><b>回关注列表整理</b><p>回到本页「关注列表」，先刷新列表；加入档案只保存头像，更新预览图会按批补全作品并在上方显示进度。</p></div></li>
      </ol>
      <div class="st-ext-support">
        <div class="st-ext-support-main"><span class="st-ext-support-label">支持平台</span><span class="st-ext-tags"><span class="st-ext-tag">Pixiv</span><span class="st-ext-tag">X / Twitter</span><span class="st-ext-tag">Bilibili</span><span class="st-ext-tag">微博</span><span class="st-ext-tag">ArtStation</span><span class="st-ext-tag">米画师</span><span class="st-ext-tag is-limited">${icon('lock', 'icon-xs')}小红书（仅采集，不更新预览）</span></span></div>
        <div class="st-ext-xhs"><span class="st-ext-xhs-tag">${icon('lock', 'icon-xs')}<span>小红书限制</span></span><p>受平台限制，插件只能采集小红书关注记录与头像；加入档案后仅以头像作为封面。关注列表会跳过小红书的预览更新，「更新全部预览图」也会自动排除它——想展示作品，请改用爬虫或手动添加。</p></div>
      </div>
      <p class="st-ext-foot">${icon('shield', 'icon-sm')}<span>插件与本地服务（8788）通信，数据只保存在本机。若浏览器里还没装插件，先按以上步骤加载；已安装后无需重复加载。</span></p>
    </section>`;
  }
  function validIntervalNumber(raw) {
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? n : 0;
  }
  function intervalDerivedText(raw) {
    const n = validIntervalNumber(raw);
    if (!n) return '';
    const mins = Math.round(n * 60);
    if (mins < 60) return `约 ${mins} 分钟一次`;
    if (Math.abs(n - Math.round(n)) < 1e-9) return `约每天 ${(24 / n).toFixed(2).replace(/0+$/, '').replace(/\.$/, '')} 次`;
    return `约 ${(n * 60).toFixed(0)} 分钟一次`;
  }

  /* ======================================================================
     画师档案抽屉：查看 / 编辑
  ====================================================================== */
  const DRAWER_NAME_MAX = 60;
  const DRAWER_BIO_MAX = 500;
  const DRAWER_STYLE_MAX = 24;
  const DRAWER_TAG_MAX = 30;
  const DRAWER_TAG_LEN_MAX = 40;
  const DRAWER_NOTE_MAX = 2000;
  const DRAWER_URL_MAX = 300;

  function drawerProfileURL(artist) {
    const a = artist || {};
    if (a.profile_url != null && String(a.profile_url).trim()) return String(a.profile_url).trim();
    if (a.raw && a.raw.profile_url) return String(a.raw.profile_url).trim();
    return '';
  }

  function drawerDraftFromArtist(artist) {
    const a = artist || {};
    return {
      name: String(a.name != null ? a.name : ''),
      bio: String(a.bio != null ? a.bio : ''),
      main_tag: mainTagOf(a),
      style_tags: stylesOf(a).slice(),
      sub_tags: subTagsOf(a).slice(),
      tags: genericTagsOf(a).slice(),
      notes_note: String(a.notes_note != null ? a.notes_note : ''),
      profile_url: drawerProfileURL(a)
    };
  }

  function drawerCurArtist() {
    const d = store.drawer;
    if (!d) return null;
    if (d.artist) return d.artist;
    return store.artistMap[d.artistId] || null;
  }

  function updateArtistInStore(updated) {
    if (!updated || !updated.id) return;
    const a = normalizeArtist(updated);
    store.artistMap[a.id] = a;
    const idx = store.catalog.items.findIndex(function (x) { return x.id === a.id; });
    if (idx >= 0) store.catalog.items[idx] = a;
  }

  function cleanTagToken(raw) {
    return String(raw == null ? '' : raw).replace(/^#+/, '').replace(/\s+/g, ' ').trim();
  }

  function cleanTagArray(list) {
    const seen = {};
    const out = [];
    (Array.isArray(list) ? list : []).forEach(function (item) {
      const token = cleanTagToken(item);
      if (!token) return;
      const key = token.toLowerCase();
      if (seen[key]) return;
      seen[key] = true;
      out.push(token);
    });
    return out;
  }

  function sortedTagArray(list) {
    return cleanTagArray(list).sort(function (a, b) { return a.localeCompare(b, 'zh-CN'); });
  }

  function sameTagSet(a, b) {
    return JSON.stringify(sortedTagArray(a)) === JSON.stringify(sortedTagArray(b));
  }

  function drawerBuildPatch(artist, draft) {
    const a = artist || {};
    const d = draft || {};
    const patch = {};
    const name = String(d.name == null ? '' : d.name).trim();
    if (name !== String(a.name == null ? '' : a.name).trim()) patch.name = name;
    const bio = String(d.bio == null ? '' : d.bio).trim();
    if (bio !== String(a.bio == null ? '' : a.bio).trim()) patch.bio = bio;
    const main = String(d.main_tag == null ? '' : d.main_tag).trim();
    if (main !== mainTagOf(a)) patch.main_tag = main;
    if (!sameTagSet(d.style_tags, stylesOf(a))) patch.style_tags = cleanTagArray(d.style_tags);
    const prevSubs = subTagsOf(a);
    const nextSubs = subTagsOf({ sub_tags: d.sub_tags });
    if (JSON.stringify(prevSubs) !== JSON.stringify(nextSubs)) patch.sub_tags = nextSubs;
    if (!sameTagSet(d.tags, genericTagsOf(a))) patch.tags = cleanTagArray(d.tags);
    const note = String(d.notes_note == null ? '' : d.notes_note).trim();
    if (note !== String(a.notes_note == null ? '' : a.notes_note).trim()) patch.notes_note = note;
    const url = String(d.profile_url == null ? '' : d.profile_url).trim();
    if (url !== drawerProfileURL(a)) patch.profile_url = url;
    return patch;
  }

  function validateDrawerDraft(draft) {
    const d = draft || {};
    const errors = {};
    const name = String(d.name == null ? '' : d.name).trim();
    if (!name) errors.name = '画师名称不能为空。';
    else if (name.length > DRAWER_NAME_MAX) errors.name = '画师名称最多 ' + DRAWER_NAME_MAX + ' 个字符。';
    const bio = String(d.bio == null ? '' : d.bio).trim();
    if (bio.length > DRAWER_BIO_MAX) errors.bio = '简介最多 ' + DRAWER_BIO_MAX + ' 个字符，当前超出 ' + (bio.length - DRAWER_BIO_MAX) + ' 个。';
    const main = String(d.main_tag == null ? '' : d.main_tag).trim();
    if (main && allMainTagValues().indexOf(main) < 0) errors.main_tag = '请选择系统支持的主标签（如 插画师 / 穿搭 / Coser / 娃圈 / 游戏 / 资讯 / 未分类）。';
    const styles = cleanTagArray(d.style_tags);
    if (styles.length > DRAWER_STYLE_MAX) errors.style_tags = '细分标签最多 ' + DRAWER_STYLE_MAX + ' 个，当前 ' + styles.length + ' 个。';
    else if (styles.some(function (t) { return t.length > DRAWER_TAG_LEN_MAX; })) errors.style_tags = '单个细分标签最多 ' + DRAWER_TAG_LEN_MAX + ' 个字符。';
    const tags = cleanTagArray(d.tags);
    if (tags.length > DRAWER_TAG_MAX) errors.tags = '通用标签最多 ' + DRAWER_TAG_MAX + ' 个，当前 ' + tags.length + ' 个。';
    else if (tags.some(function (t) { return t.length > DRAWER_TAG_LEN_MAX; })) errors.tags = '单个通用标签最多 ' + DRAWER_TAG_LEN_MAX + ' 个字符。';
    const subs = subTagsOf({ sub_tags: d.sub_tags });
    const subMax = (window.Subcats && window.Subcats.MAX_SUB_TAGS) || 10;
    const subLenMax = (window.Subcats && window.Subcats.MAX_SUB_TAG_LEN) || 16;
    if (subs.length > subMax) errors.sub_tags = '二级分类最多 ' + subMax + ' 个，当前 ' + subs.length + ' 个。';
    else if (subs.some(function (t) { return t.length > subLenMax; })) errors.sub_tags = '单个二级分类最多 ' + subLenMax + ' 个字符。';
    const note = String(d.notes_note == null ? '' : d.notes_note).trim();
    if (note.length > DRAWER_NOTE_MAX) errors.notes_note = '私人笔记最多 ' + DRAWER_NOTE_MAX + ' 个字符，当前 ' + note.length + ' 个。';
    const url = String(d.profile_url == null ? '' : d.profile_url).trim();
    if (url && url.length > DRAWER_URL_MAX) errors.profile_url = '主页链接最多 ' + DRAWER_URL_MAX + ' 个字符。';
    else if (url && !/^https?:\/\/\S+$/i.test(url)) errors.profile_url = '主页链接需要以 http:// 或 https:// 开头，且不能包含空格。';
    return errors;
  }

  function drawerEditorState() {
    const d = store.drawer;
    if (!d || !d.artist || !d.draft) return { dirty: false, valid: true, errors: {}, patch: {}, firstError: '' };
    const errors = validateDrawerDraft(d.draft);
    const patch = drawerBuildPatch(d.artist, d.draft);
    const dirty = Object.keys(patch).length > 0;
    const keys = Object.keys(errors);
    return { dirty: dirty, valid: keys.length === 0, errors: errors, patch: patch, firstError: keys.length ? errors[keys[0]] : '' };
  }

  function drawerTagCountForStyle(main) {
    const map = {};
    mainTagsWithCounts(main).forEach(function (t) { map[t.value] = t.count; });
    return map;
  }

  function drawerStyleSuggestions(draft) {
    const selected = cleanTagArray(draft.style_tags).map(function (t) { return t.toLowerCase(); });
    const chosenMain = String(draft.main_tag || '').trim();
    const seen = {};
    const items = [];
    mainTagsWithCounts(chosenMain).forEach(function (t) {
      if (!t || !t.value) return;
      const key = String(t.value).toLowerCase();
      if (selected.indexOf(key) >= 0 || seen[key]) return;
      seen[key] = true;
      items.push({ value: String(t.value), count: Number(t.count) || 0 });
    });
    return items.slice(0, 12);
  }

  function drawerGenericTagSuggestions(draft) {
    const selected = cleanTagArray(draft.tags).map(function (t) { return t.toLowerCase(); });
    const seen = {};
    const counts = {};
    store.catalog.items.forEach(function (a) {
      genericTagsOf(a).forEach(function (t) {
        const key = String(t).toLowerCase();
        if (!key || selected.indexOf(key) >= 0) return;
        if (!counts[key]) { counts[key] = { value: t, count: 0 }; seen[key] = true; }
        counts[key].count += 1;
      });
    });
    return Object.keys(counts).map(function (k) { return counts[k]; })
      .sort(function (a, b) { return b.count - a.count || a.value.localeCompare(b.value, 'zh-CN'); })
      .slice(0, 12);
  }

  function drawerChipsHTML(list, action, kind) {
    const arr = cleanTagArray(list);
    if (!arr.length) {
      return `<span class="edit-empty">${kind === 'style' ? '还没有细分标签，点击上方推荐或输入自定义标签。' : '还没有通用标签，点击上方推荐或输入自定义标签。'}</span>`;
    }
    return arr.map(function (t) {
      const hash = kind === 'style' ? `<span class="hash" aria-hidden="true">#</span>` : '';
      return `<span class="edit-tag${kind === 'tag' ? ' edit-tag-plain' : ''}">${hash}<span class="et-text">${esc(t)}</span><button type="button" class="et-remove" data-action="${action}" data-value="${attr(t)}" aria-label="移除标签 ${attr(t)}" title="移除">${icon('x', 'icon-xs')}</button></span>`;
    }).join('');
  }

  function drawerSuggestionsHTML(items, action, kind) {
    if (!items || !items.length) {
      return `<div class="suggest-row"><span class="suggest-label">${icon('sparkles', 'icon-xs')} 灵感</span><span class="suggest-empty">暂无更多推荐，直接输入自定义标签即可。</span></div>`;
    }
    return `<div class="suggest-row"><span class="suggest-label">${icon('sparkles', 'icon-xs')} ${kind === 'style' ? '常搭配细分' : '常用标签'}</span>${items.map(function (t) {
      return `<button type="button" class="suggest-chip" data-action="${action}" data-value="${attr(t.value)}"><span class="hash">${kind === 'style' ? '#' : '+'}</span>${esc(t.value)}${t.count ? `<i>${fmtInt(t.count)}</i>` : ''}</button>`;
    }).join('')}</div>`;
  }

  function drawerFieldErrorHTML(errors, key) {
    return errors && errors[key] ? `<span class="field-error">${icon('alert-triangle', 'icon-xs')} ${esc(errors[key])}</span>` : '';
  }

  function drawerEditorHTML(a, d) {
    const draft = d.draft || drawerDraftFromArtist(a);
    const st = drawerEditorState();
    const errors = st.errors || {};
    const styles = cleanTagArray(draft.style_tags);
    const tags = cleanTagArray(draft.tags);
    const mainOptions = allMainTagValues();
    const mainNow = String(draft.main_tag || '').trim() || '未分类';
    if (mainOptions.indexOf(mainNow) < 0) mainOptions.push(mainNow);
    const styleSugg = drawerStyleSuggestions(draft);
    const tagSugg = drawerGenericTagSuggestions(draft);
    const noteLen = String(draft.notes_note == null ? '' : draft.notes_note).trim().length;
    const bioLen = String(draft.bio == null ? '' : draft.bio).trim().length;
    const editError = d.editError || st.firstError || '';
    return `<div class="detail-section" id="drawerEditor">
      <div class="section-head">
        <h3 class="section-title">${icon('edit', 'icon-md')} 编辑画师档案</h3>
        <span class="section-count">仅提交发生变化的字段</span>
      </div>
      <form id="drawerEditForm" class="dr-edit-form" data-form="drawer-edit" novalidate autocomplete="off">
        <div id="drawerEditError" class="inline-warning${editError ? '' : ' is-hidden'}" role="alert">${icon('alert-triangle', 'icon-sm')} <span>${esc(editError || '')}</span></div>
        <div class="dr-form-grid">
          <label class="dr-field${errors.name ? ' has-error' : ''}">
            <span class="dr-field-label">画师名称 <em class="dr-required">必填</em></span>
            <input id="drawerNameInput" class="input" type="text" value="${attr(draft.name || '')}" maxlength="${DRAWER_NAME_MAX}" data-drawer-field="name" autocomplete="off" spellcheck="false" aria-label="画师名称" aria-invalid="${errors.name ? 'true' : 'false'}">
            ${drawerFieldErrorHTML(errors, 'name')}
          </label>
          <label class="dr-field${errors.main_tag ? ' has-error' : ''}">
            <span class="dr-field-label">${icon('layers', 'icon-xs')} 主标签 <em class="dr-hint-inline">决定左侧主分类</em></span>
            <span class="dr-select-wrap">
              <select id="drawerMainSelect" class="input" data-drawer-field="main_tag" data-drawer-rerender="1" aria-label="主标签">
                ${mainOptions.map(function (m) { return `<option value="${attr(m)}"${m === mainNow ? ' selected' : ''}>${esc(m)}</option>`; }).join('')}
              </select>
              ${icon('chevron-down', 'icon-xs dr-select-caret')}
            </span>
            ${drawerFieldErrorHTML(errors, 'main_tag')}
          </label>
        </div>
        <label class="dr-field${errors.profile_url ? ' has-error' : ''}">
          <span class="dr-field-label">${icon('link', 'icon-xs')} 画师主页链接 <em class="dr-hint-inline">以 http(s):// 开头，可留空</em></span>
          <input id="drawerProfileInput" class="input" type="text" inputmode="url" value="${attr(draft.profile_url || '')}" maxlength="${DRAWER_URL_MAX}" placeholder="https://…" data-drawer-field="profile_url" autocomplete="off" spellcheck="false" aria-label="画师主页链接" aria-invalid="${errors.profile_url ? 'true' : 'false'}">
          ${drawerFieldErrorHTML(errors, 'profile_url')}
        </label>
        <label class="dr-field${errors.bio ? ' has-error' : ''}">
          <span class="dr-field-label">${icon('user', 'icon-xs')} 画师简介 <span class="dr-count" data-count-for="bio">${bioLen} / ${DRAWER_BIO_MAX}</span></span>
          <textarea id="drawerBioInput" class="textarea" rows="3" maxlength="${DRAWER_BIO_MAX}" placeholder="写一句关于这位画师的介绍…" data-drawer-field="bio" aria-label="画师简介" aria-invalid="${errors.bio ? 'true' : 'false'}">${esc(draft.bio || '')}</textarea>
          ${drawerFieldErrorHTML(errors, 'bio')}
        </label>
        <div class="dr-field${errors.style_tags ? ' has-error' : ''}">
          <div class="dr-field-label">${icon('tags', 'icon-xs')} 细分风格标签 <span class="dr-count">${styles.length} / ${DRAWER_STYLE_MAX}</span><em class="dr-hint-inline">可多个，将同步到筛选与档案展示</em></div>
          <div class="tag-editor dr-tag-editor">
            <div class="edit-tags" data-drawer-tags="style">${drawerChipsHTML(styles, 'drawer-remove-style', 'style')}</div>
            ${drawerSuggestionsHTML(styleSugg, 'drawer-suggest-style', 'style')}
            <div class="tag-input-row">
              <label class="sr-only" for="drawerStyleInput">添加细分风格标签</label>
              <input id="drawerStyleInput" class="input" type="text" maxlength="${DRAWER_TAG_LEN_MAX}" placeholder="输入细分标签，回车添加（例如：厚涂、复古）" data-drawer-input="style" autocomplete="off" spellcheck="false">
              <button type="button" class="btn btn-ghost btn-sm" data-action="drawer-add-style-input">${icon('plus', 'icon-xs')}<span>添加</span></button>
            </div>
            ${drawerFieldErrorHTML(errors, 'style_tags')}
          </div>
        </div>
        ${window.Subcats ? window.Subcats.drawerEditorFieldHTML(draft, errors) : ''}
        <div class="dr-field${errors.tags ? ' has-error' : ''}">
          <div class="dr-field-label">${icon('tag', 'icon-xs')} 通用标签 <span class="dr-count">${tags.length} / ${DRAWER_TAG_MAX}</span><em class="dr-hint-inline">自由关键词，不影响主分类</em></div>
          <div class="tag-editor dr-tag-editor">
            <div class="edit-tags" data-drawer-tags="tag">${drawerChipsHTML(tags, 'drawer-remove-tag', 'tag')}</div>
            ${drawerSuggestionsHTML(tagSugg, 'drawer-suggest-tag', 'tag')}
            <div class="tag-input-row">
              <label class="sr-only" for="drawerTagInput">添加通用标签</label>
              <input id="drawerTagInput" class="input" type="text" maxlength="${DRAWER_TAG_LEN_MAX}" placeholder="输入通用标签，回车添加（例如：日系、治愈）" data-drawer-input="tag" autocomplete="off" spellcheck="false">
              <button type="button" class="btn btn-ghost btn-sm" data-action="drawer-add-tag-input">${icon('plus', 'icon-xs')}<span>添加</span></button>
            </div>
            ${drawerFieldErrorHTML(errors, 'tags')}
          </div>
        </div>
        <label class="dr-field${errors.notes_note ? ' has-error' : ''}">
          <span class="dr-field-label">${icon('edit', 'icon-xs')} 私人笔记 <span class="dr-count" data-count-for="note">${noteLen} / ${DRAWER_NOTE_MAX}</span><em class="dr-hint-inline">只保存在本地档案，不会公开</em></span>
          <div class="note-wrap">
            <textarea id="drawerNoteInput" class="textarea" rows="4" maxlength="${DRAWER_NOTE_MAX}" placeholder="记录喜欢的作品、约稿备忘、风格观察……" data-drawer-field="notes_note" aria-label="私人笔记" aria-invalid="${errors.notes_note ? 'true' : 'false'}">${esc(draft.notes_note || '')}</textarea>
            <div class="note-foot"><span>内容保存后会写入本地 curated 数据与备份文件。</span><span class="note-count">${noteLen} 字</span></div>
          </div>
          ${drawerFieldErrorHTML(errors, 'notes_note')}
        </label>
        <div class="editor-foot dr-edit-foot">
          <span id="drawerDirtyHint" class="dirty-hint${st.dirty ? '' : ' is-clean'}">${icon(st.dirty ? 'clock' : 'check', 'icon-xs')} ${st.dirty ? '有未保存的修改' : '所有修改已保存'}</span>
          <div class="dr-edit-actions">
            <button type="button" id="drawerResetBtn" class="btn btn-ghost btn-sm" data-action="drawer-reset"${(st.dirty && !d.saving) ? '' : ' disabled'}>${icon('rotate-ccw', 'icon-sm')}<span>撤销修改</span></button>
            <button type="button" id="drawerCancelBtn" class="btn btn-ghost btn-sm" data-action="cancel-edit"${d.saving ? ' disabled' : ''}>取消</button>
            <button type="submit" id="drawerSaveBtn" data-testid="drawer-subtags-save" class="btn btn-primary btn-sm"${(!st.dirty || !st.valid || d.saving) ? ' disabled' : ''}>${d.saving ? '<span class="spinner spinner-sm"></span> 保存中…' : icon('save', 'icon-sm') + '<span>保存修改</span>'}</button>
          </div>
        </div>
      </form>
    </div>`;
  }

  /* ------------------------------------------------------------------------
     爬虫 / 完整作品 / 自定义链接（抽屉内）
     ------------------------------------------------------------------------ */
  function crawlerStateInfo(a) {
    const st = (a && a.crawler_state && typeof a.crawler_state === 'object') ? a.crawler_state : {};
    let key = String(st.status || a.crawler_status || '').trim().toLowerCase();
    if (key === 'idle' || key === 'never' || key === 'none') key = 'never';
    if (!key) key = crawlerTargetsActive(a) ? (asArray(a.crawler_works).length ? 'ok' : 'never') : 'never';
    const cls = { ok: 'is-ok', empty: 'is-empty', error: 'is-error', running: 'is-running', never: 'is-idle', pending: 'is-running' }[key] || 'is-idle';
    const count = Math.max(Number(a && a.crawler_count != null ? a.crawler_count : 0) || 0, asArray(a && a.crawler_works).length);
    const updated = st.updated_at || st.last_run || st.last_fetched || st.finished_at || a.crawler_last || st.last_sync || '';
    return { key: key, label: CRAWLER_STATUS_LABELS[key] || key, cls: cls, count: count, updated: updated, message: st.message || st.error || '', raw: st };
  }
  function crawlerDraftFromTargets(a) {
    const t = normalizeCrawlerTargets(a && a.crawler_targets);
    const rows = [];
    CRAWLER_SOURCES.forEach(function (key) {
      asArray(t[key]).forEach(function (value) {
        const text = String(value == null ? '' : value).trim();
        if (text) rows.push({ site: key, target: text });
      });
    });
    return rows;
  }
  function ensureCrawlerDraft(a) {
    const c = store.crawlerDrawer;
    if (Array.isArray(c.draft) && String(c.artistId) === String(a.id)) return c.draft;
    const t = normalizeCrawlerTargets(a.crawler_targets);
    const s = normalizeCrawlerTargets(a.crawler_suggestions);
    const rows = [];
    CRAWLER_SOURCES.forEach(function (key) {
      const list = t[key].length ? t[key] : s[key];
      asArray(list).forEach(function (value) {
        const text = String(value == null ? '' : value).trim();
        if (text) rows.push({ site: key, target: text });
      });
    });
    if (!rows.length) rows.push({ site: 'pixiv', target: '' });
    c.draft = rows;
    c.dirty = false;
    c.formError = '';
    return c.draft;
  }
  function parseCrawlerTargets(draft) {
    const out = {};
    CRAWLER_SOURCES.forEach(function (key) { out[key] = []; });
    asArray(draft).forEach(function (row) {
      const site = String((row && row.site) || '').trim();
      if (CRAWLER_SOURCES.indexOf(site) < 0) return;
      const raw = String((row && row.target) || '');
      raw.split(/[\n,，;；、]+/).forEach(function (part) {
        const text = part.trim();
        if (text) out[site].push(text);
      });
    });
    CRAWLER_SOURCES.forEach(function (key) { out[key] = uniq(out[key]).slice(0, 10); });
    return out;
  }
  function clearCrawlerDrawerTimer() {
    const c = store.crawlerDrawer;
    if (c.timer) { clearTimeout(c.timer); c.timer = null; }
  }
  function resetCrawlerDrawerForArtist(id) {
    clearCrawlerDrawerTimer();
    const c = store.crawlerDrawer;
    c.artistId = String(id == null ? '' : id);
    c.busy = false;
    c.stopped = false;
    c.lastRunning = false;
    c.lastEagle = false;
    c.lastRunExpect = false;
    c.expectPolls = 0;
    c.eagleWaitPolls = 0;
    c.draft = null;
    c.dirty = false;
    c.formError = '';
    c.linkError = '';
    c.progress = null;
    c.activeHint = null;
    c.pollErrors = 0;
    c.showResult = false;
    c.result = null;
    c.workLimit = CRAWLER_RENDER_LIMIT;
  }
  function crawlerProgressBodyHTML(a) {
    const c = store.crawlerDrawer;
    const p = c.progress || null;
    const cur = p && p.current ? p.current : null;
    if (!p) return '';
    if (!p.running) {
      const e = p.eagle || {};
      if (e.running || c.lastEagle || (e.triggered && c.eagleWaitPolls > 0)) {
        return `<div class="crawler-progress is-running" role="status" aria-live="polite">
          <div class="crawler-progress-text">${icon('refresh', 'icon-sm is-spin')}<b>Eagle 同步中…</b><span class="crawler-progress-msg">${esc(e.message || '正在归档完整作品')}</span></div>
          <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>
        </div>`;
      }
      if (!c.showResult || !a) return '';
      const res = c.result || (p.results && p.results[String(a.id)]) || null;
      if (!res) return '';
      const ok = res.status === 'ok' || res.status === 'empty';
      const cls = ok ? (res.status === 'ok' ? 'is-done' : 'is-empty') : 'is-error';
      const label = ok ? '抓取完成' : '抓取失败';
      const countText = res.count != null ? fmtInt(res.count) + ' 件' : '';
      const msg = res.message || '';
      return `<div class="crawler-progress ${cls}" role="status" aria-live="polite">
        <div class="crawler-progress-text">${icon(ok ? 'check' : 'alert-triangle', 'icon-sm')}<b>${esc(label)}</b>${countText ? `<span>${esc(countText)}</span>` : ''}${msg ? `<span class="crawler-progress-msg">${esc(msg)}</span>` : ''}</div>
        <div class="progress-track"><div class="progress-fill" style="width:${ok ? 100 : 0}%"></div></div>
      </div>`;
    }
    const mine = !!(cur && a && String(cur.artist_id == null ? '' : cur.artist_id) === String(a.id));
    const total = Number(cur && cur.total) || 0;
    const done = Number(cur && cur.done) || 0;
    const pct = total > 0 ? Math.max(0, Math.min(100, Math.round(done / total * 100))) : (cur ? 6 : 3);
    const phase = cur && cur.phase ? (CRAWLER_PHASE_LABELS[cur.phase] || String(cur.phase)) : '';
    const name = cur && cur.artist_name ? String(cur.artist_name) : '';
    const title = mine ? ('正在抓取' + (name ? ' · ' + name : '') + (phase ? ' · ' + phase : '')) : (name ? ('其他画师运行中 · ' + name + (phase ? ' · ' + phase : '')) : '等待抓取任务…');
    const countText = total > 0 ? (fmtInt(done) + ' / ' + fmtInt(total)) : (done ? fmtInt(done) : '');
    const msg = (cur && cur.message) ? String(cur.message) : '';
    return `<div class="crawler-progress${mine ? ' is-running' : ' is-waiting'}" role="status" aria-live="polite">
      <div class="crawler-progress-text">${icon('refresh', 'icon-sm' + (mine ? ' is-spin' : ''))}<b>${esc(title)}</b>${countText ? `<span>${esc(countText)}</span>` : ''}${msg ? `<span class="crawler-progress-msg">${esc(msg)}</span>` : ''}</div>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
    </div>`;
  }
  function crawlerActionsHTML(a) {
    const c = store.crawlerDrawer;
    const active = crawlerTargetsActive(a) || !!c.activeHint;
    const p = c.progress || null;
    const cur = p && p.running && p.current ? p.current : null;
    const mineRunning = !!(cur && a && String(cur.artist_id == null ? '' : cur.artist_id) === String(a.id));
    const busy = !!c.busy || mineRunning;
    if (active) {
      return `<button type="submit" class="btn btn-primary btn-sm" data-crawler-submit${busy ? ' disabled' : ''}>${busy ? '<span class="spinner spinner-sm"></span><span>抓取中…</span>' : icon('refresh', 'icon-sm') + '<span>重新抓取</span>'}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-action="crawler-remove"${busy ? ' disabled' : ''}>${icon('x', 'icon-sm')}<span>移出爬虫列表</span></button>`;
    }
    return `<button type="submit" class="btn btn-primary btn-sm" data-crawler-submit${busy ? ' disabled' : ''}>${busy ? '<span class="spinner spinner-sm"></span><span>抓取中…</span>' : icon('play', 'icon-sm') + '<span>保存并抓取</span>'}</button>`;
  }
  function crawlerEagleHintHTML(a, active) {
    if (!active) return '';
    const folder = drawerEagleFolder(a);
    const info = crawlerStateInfo(a);
    const worksCount = Math.max(Number(info.count) || 0, asArray(a.crawler_works).length);
    if (info.key === 'running' || info.key === 'error' || worksCount <= 0) {
      if (!store.eagleLoaded) return `<span class="crawler-eagle-hint">Eagle 状态未载入</span>`;
      return `<span class="crawler-eagle-hint">Eagle 未归档</span>`;
    }
    if (folder) {
      const count = Number(folder.count != null ? folder.count : (folder.work_count != null ? folder.work_count : 0)) || 0;
      if (count > 0) return `<span class="crawler-eagle-hint is-ok">${icon('eagle', 'icon-xs')} Eagle 已归档 ${fmtInt(count)} 件</span>`;
    }
    if (!store.eagleLoaded) return `<span class="crawler-eagle-hint">Eagle 状态未载入</span>`;
    return `<span class="crawler-eagle-hint">Eagle 未归档</span>`;
  }
  /* 爬取作品大图查看器接线：定位渲染这份列表的画师，再把完整作品数组交给 window.CrawlerViewer。 */
  function crawlerWorkArtist(artistId) {
    const id = String(artistId == null ? '' : artistId);
    const cur = drawerCurArtist();
    if (cur && (!id || String(cur.id) === id)) return cur;
    if (id && store.artistMap && store.artistMap[id]) return store.artistMap[id];
    if (id) {
      const items = (store.catalog && Array.isArray(store.catalog.items)) ? store.catalog.items : [];
      for (let i = 0; i < items.length; i++) {
        if (items[i] && String(items[i].id) === id) return items[i];
      }
    }
    return null;
  }

  function openCrawlerWorkViewer(artistId, index) {
    const a = crawlerWorkArtist(artistId);
    if (!a) { showToast('未找到画师档案，无法查看作品大图', 'error'); return; }
    const works = asArray(a.crawler_works);
    if (!works.length) { showToast('暂无可查看的爬取作品', 'info'); return; }
    const raw = Number(index);
    const start = Number.isFinite(raw) ? Math.floor(raw) : 0;
    if (start < 0 || start >= works.length) { showToast('作品列表已更新，请重新点击查看', 'info'); return; }
    const viewer = window.CrawlerViewer;
    if (!viewer || typeof viewer.open !== 'function') {
      showToast('图片查看器尚未就绪，请刷新页面后重试', 'error');
      return;
    }
    try {
      viewer.open(works, start, {
        artistName: a.name || '',
        resolveImage: function (w) { return w && w.image ? imgUrl(w.image) : ''; },
        resolveThumb: function (w) { return w && (w.thumb || w.image) ? imgUrl(w.thumb || w.image) : ''; },
        onOpenOriginal: function (w) {
          const href = safeHref(w && w.url) || safeHref(w && w.original_url);
          if (href) openExternal(href);
        },
        onClose: function () {}
      });
    } catch (err) {
      showToast('图片查看器打开失败，请稍后重试', 'error');
    }
  }

  function crawlerWorksHTML(a) {
    const works = asArray(a.crawler_works);
    if (!works.length) {
      const info = crawlerStateInfo(a);
      const text = info.key === 'error' ? (info.message || '抓取失败，可重试') : (info.key === 'running' ? '正在抓取作品…' : (crawlerTargetsActive(a) ? '暂无完整作品' : '尚未加入爬虫'));
      return `<div class="crawler-empty${info.key === 'error' ? ' is-error' : ''}" data-state="${attr(info.key)}">${icon('image', 'icon-md')}<span>${esc(text)}</span></div>`;
    }
    const c = store.crawlerDrawer;
    const limit = Math.max(CRAWLER_RENDER_LIMIT, Number(c.workLimit) || CRAWLER_RENDER_LIMIT);
    const list = works.slice(0, limit);
    const grid = `<div class="crawler-works">${list.map(function (w, idx) {
      const href = safeHref(w.url);
      const image = imgUrl(w.image);
      const title = w.title || ((w.source_label || '') ? (w.source_label + ' 作品') : '作品');
      const meta = [];
      if (w.source_label || w.source) meta.push(`<span class="crawler-work-source">${esc(w.source_label || w.source)}</span>`);
      if (Number(w.likes) > 0) meta.push(`<span class="crawler-work-likes">${icon('heart', 'icon-xs')} ${esc(fmtCount(w.likes))}</span>`);
      const thumb = `<span class="crawler-work-thumb"><span class="crawler-work-fallback">${icon('image', 'icon-md')}</span>${image ? `<img src="${attr(image)}" alt="${attr(title)}" loading="lazy" decoding="async" onerror="this.onerror=null;this.style.display='none';this.parentNode.classList.add('is-broken');">` : ''}</span>`;
      const inner = thumb + (meta.length ? `<span class="crawler-work-meta">${meta.join('')}</span>` : '');
      return image
        ? `<button type="button" class="crawler-work" data-action="open-crawler-work" data-index="${idx}" data-artist-id="${attr(a.id)}" title="${attr(title)}" aria-label="${attr(title)}">${inner}</button>`
        : (href
          ? `<button type="button" class="crawler-work" data-action="open-url" data-url="${attr(href)}" title="${attr(title)}" aria-label="${attr(title)}">${inner}</button>`
          : `<div class="crawler-work is-nolink" title="${attr(title)}">${inner}</div>`);
    }).join('')}</div>`;
    const more = works.length > list.length
      ? `<div class="crawler-works-more"><button type="button" class="btn btn-ghost btn-sm" data-action="crawler-show-all-works">显示全部 ${fmtInt(works.length)} 件</button></div>`
      : '';
    return grid + more;
  }
  function crawlerVisitButtonOuterHTML(site, target) {
    const label = CRAWLER_SOURCE_LABELS[site] || site;
    const visitUrl = (crawlerTargetUrls(site, target)[0] || {}).url || '';
    return visitUrl
      ? `<a class="btn btn-ghost btn-sm crawler-row-visit" href="${attr(visitUrl)}" target="_blank" rel="noopener noreferrer" data-action="open-url" data-url="${attr(visitUrl)}" data-visit-site="${attr(site)}" title="访问 ${attr(label)} 主页（${attr(visitUrl)}）" aria-label="访问 ${attr(label)} 主页">${icon('external-link', 'icon-sm')}<span>访问</span></a>`
      : `<button type="button" class="btn btn-ghost btn-sm crawler-row-visit is-disabled" data-visit-site="${attr(site)}" disabled aria-disabled="true" title="填写${attr(label)}目标后即可访问" aria-label="访问 ${attr(label)} 主页（未填写目标）">${icon('external-link', 'icon-sm')}<span>访问</span></button>`;
  }
  function normalizeCrawlerTargetField(el) {
    if (!el || !el.getAttribute || el.getAttribute('data-crawler-row-target') == null) return false;
    const rowEl = el.closest ? el.closest('[data-crawler-row]') : null;
    const rowIdx = rowEl ? Number(rowEl.getAttribute('data-crawler-row')) : NaN;
    const d = store.drawer;
    const c = store.crawlerDrawer;
    if (!d || !c || !Array.isArray(c.draft) || !Number.isFinite(rowIdx)) return false;
    const row = c.draft[rowIdx];
    if (!row) return false;
    const siteEl = rowEl.querySelector('[data-crawler-row-site]');
    const site = (siteEl && siteEl.value) || row.site || 'pixiv';
    const before = String(el.value == null ? '' : el.value);
    const after = normalizeCrawlerTargetInput(site, before);
    let changed = false;
    if (after !== before) { el.value = after; changed = true; }
    if (row.target !== after) { row.target = after; row.dirty = true; c.dirty = true; changed = true; }
    if (Object.prototype.hasOwnProperty.call(row, 'rawTarget')) delete row.rawTarget;
    const actions = rowEl.querySelector('.crawler-row-actions');
    const visit = actions ? actions.querySelector('.crawler-row-visit') : null;
    if (visit) {
      const holder = document.createElement('div');
      holder.innerHTML = crawlerVisitButtonOuterHTML(site, after);
      const fresh = holder.firstElementChild;
      if (fresh) {
        fresh.setAttribute('data-visit-site', site);
        visit.replaceWith(fresh);
      }
    }
    if (changed && typeof updateDrawerEditorMeta === 'function') updateDrawerEditorMeta();
    return changed;
  }
  function onDocumentFocusOut(ev) {
    const el = ev.target;
    if (el && el.getAttribute && el.getAttribute('data-crawler-row-target') != null) {
      normalizeCrawlerTargetField(el);
    }
  }

  function drawerCrawlerHTML(a) {
    const c = store.crawlerDrawer;
    const draft = ensureCrawlerDraft(a);
    const rows = Array.isArray(draft) ? draft : [];
    const targets = normalizeCrawlerTargets(a.crawler_targets);
    const tcount = crawlerTargetCount(targets);
    const info = crawlerStateInfo(a);
    const active = crawlerTargetsActive(a) || !!c.activeHint;
    const worksCount = Math.max(info.count, asArray(a.crawler_works).length);
    const last = info.updated ? `最近抓取 ${esc(fmtShort(info.updated))}` : '';
    const stateChip = `<span class="state-pill ${info.cls}" data-state="${attr(info.key)}">${esc(info.label)}</span>`;
    const p = c.progress || null;
    const cur = p && p.running && p.current ? p.current : null;
    const mineRunning = !!(cur && String(cur.artist_id == null ? '' : cur.artist_id) === String(a.id));
    const rowBusy = !!c.busy || mineRunning;
    const rowHTML = rows.map(function (row, idx) {
      const site = CRAWLER_SOURCES.indexOf(row && row.site) >= 0 ? row.site : 'pixiv';
      const target = String((row && row.target) || '');
      const label = CRAWLER_SOURCE_LABELS[site] || site;
      const hint = CRAWLER_TARGET_HINTS[site] || '填写爬取目标';
      const siteOptions = CRAWLER_SOURCES.map(function (key) {
        return `<option value="${attr(key)}"${key === site ? ' selected' : ''}>${esc(CRAWLER_SOURCE_LABELS[key] || key)}</option>`;
      }).join('');
      const visitUrl = (crawlerTargetUrls(site, target)[0] || {}).url || '';
      const visitHTML = visitUrl
        ? `<a class="btn btn-ghost btn-sm crawler-row-visit" href="${attr(visitUrl)}" target="_blank" rel="noopener noreferrer" data-action="open-url" data-url="${attr(visitUrl)}" data-visit-site="${attr(site)}" title="访问 ${attr(label)} 主页（${attr(visitUrl)}）" aria-label="访问 ${attr(label)} 主页">${icon('external-link', 'icon-sm')}<span>访问</span></a>`
        : `<button type="button" class="btn btn-ghost btn-sm crawler-row-visit is-disabled" data-visit-site="${attr(site)}" disabled aria-disabled="true" title="填写${attr(label)}目标后即可访问" aria-label="访问 ${attr(label)} 主页（未填写目标）">${icon('external-link', 'icon-sm')}<span>访问</span></button>`;
      return `<div class="crawler-site-row" data-crawler-row="${idx}">
        <span class="crawler-row-no">${idx + 1}</span>
        <select class="input crawler-site-select" data-crawler-row-site aria-label="第 ${idx + 1} 行网站"${rowBusy ? ' disabled' : ''}>${siteOptions}</select>
        <input class="input crawler-target-input" type="text" data-crawler-row-target value="${attr(target)}" placeholder="${attr(hint)}" autocomplete="off" spellcheck="false" aria-label="第 ${idx + 1} 行 ${attr(label)} 爬取目标"${rowBusy ? ' disabled' : ''}>
        <div class="crawler-row-actions">
          ${visitHTML}
          <button type="button" class="btn btn-primary btn-sm crawler-row-crawl" data-action="crawler-row-crawl" data-row="${idx}" title="只抓取这一行的 ${attr(label)} 作品" aria-label="抓取 ${attr(label)} 作品"${rowBusy ? ' disabled' : ''}>${icon('play', 'icon-sm')}<span>抓取</span></button>
          <button type="button" class="btn btn-ghost btn-sm crawler-row-remove" data-action="crawler-row-remove" data-row="${idx}" title="删除这一行" aria-label="删除第 ${idx + 1} 行"${rowBusy ? ' disabled' : ''}>${icon('trash', 'icon-sm')}<span>删除</span></button>
        </div>
      </div>`;
    }).join('');
    return `<section class="detail-section drawer-crawler" id="drawerCrawler">
      <div class="section-head">
        <h3 class="section-title">${icon('layers', 'icon-md')} 爬虫 / 完整作品</h3>
        ${stateChip}
      </div>
      <form class="crawler-form" data-form="drawer-crawler" novalidate autocomplete="off">
        <div class="crawler-site-head" aria-hidden="true"><span></span><span>网站</span><span>爬取目标</span><span>操作</span></div>
        <div class="crawler-site-rows" role="group" aria-label="爬虫网站列表">
          ${rowHTML || '<div class="crawler-rows-empty">还没有网站行，点击下方“添加网站”开始。</div>'}
        </div>
        <div class="crawler-rows-foot">
          <button type="button" class="btn btn-ghost btn-sm" data-action="crawler-row-add" id="crawlerRowAddBtn"${rowBusy ? ' disabled' : ''}>${icon('plus', 'icon-sm')}<span>添加网站</span></button>
          <span class="crawler-rows-hint">列表可自由增减；每行选择网站并填写目标，“抓取”只抓该行网站，“删除”移除该行。每个网站最多 10 个目标，多个目标用逗号分隔。</span>
        </div>
        <div class="crawler-actions" id="crawlerActions">${crawlerActionsHTML(a)}</div>
        ${c.formError ? `<div class="inline-warning crawler-form-error" role="alert">${icon('alert-triangle', 'icon-sm')}<span>${esc(c.formError)}</span></div>` : ''}
      </form>
      <div class="crawler-targets${tcount ? '' : ' is-empty'}" aria-label="已加入爬虫的目标">
        ${tcount ? crawlerTargetBadgesHTML(targets) : `<span class="crawler-targets-empty">${icon('link', 'icon-xs')} 未加入爬虫列表</span>`}
      </div>
      <div id="crawlerProgress">${crawlerProgressBodyHTML(a)}</div>
    </section>`;
  }
  function drawerCrawlerMetaHTML(a) {
    const c = store.crawlerDrawer;
    const info = crawlerStateInfo(a);
    const active = crawlerTargetsActive(a) || !!c.activeHint;
    const worksCount = Math.max(Number(info.count) || 0, asArray(a.crawler_works).length);
    const last = info.updated ? `最近抓取 ${esc(fmtShort(info.updated))}` : '';
    return `<span class="crawler-count">${fmtInt(worksCount)} 件作品</span>
      ${last ? `<span class="crawler-last">${last}</span>` : ''}
      ${crawlerEagleHintHTML(a, active)}`;
  }
  function drawerCrawlerWorksHTML(a) {
    const info = crawlerStateInfo(a);
    const c = store.crawlerDrawer;
    const active = crawlerTargetsActive(a) || !!c.activeHint;
    const has = asArray(a.crawler_works).length > 0;
    return `<section class="detail-section drawer-crawler-works" id="drawerCrawlerWorks" data-testid="drawer-crawler-works">
      <div class="section-head">
        <h3 class="section-title">${icon('image', 'icon-md')} 爬虫作品</h3>
        <span class="state-pill ${info.cls}" data-state="${attr(info.key)}">${esc(info.label)}</span>
      </div>
      <div class="crawler-meta" id="drawerCrawlerMeta">${drawerCrawlerMetaHTML(a)}</div>
      <div class="crawler-works-wrap">${crawlerWorksHTML(a)}</div>
      ${(!has && active) ? `<p class="crawler-works-tip">${icon('info', 'icon-xs')} 抓取完成后的完整作品会出现在这里，点击缩略图即可查看大图、缩放或浏览全图。</p>` : ''}
    </section>`;
  }
  function drawerLinksHTML(a) {
    const d = store.drawer;
    if (!d) return '';
    if (!d.linkDraft) d.linkDraft = { name: '', url: '' };
    const socials = [];
    const profile = safeHref(drawerProfileURL(a));
    if (profile) socials.push({ label: '主页', url: profile });
    normalizeLinkList(a.social_links).forEach(function (it) {
      if (socials.some(function (x) { return x.url === it.url; })) return;
      socials.push(it);
    });
    const socialHTML = socials.length
      ? `<div class="social-links">${socials.map(function (s) {
          return `<a class="link-chip social-link" href="${attr(s.url)}" target="_blank" rel="noopener noreferrer" title="${attr(s.url)}" data-external="1">${icon('link', 'icon-xs')}<span>${esc(s.label)}</span>${icon('external-link', 'icon-xs')}</a>`;
        }).join('')}</div>`
      : '';
    const customs = normalizeLinkList(a.custom_links);
    const customHTML = customs.length
      ? `<div class="custom-links">${customs.map(function (l, i) {
          return `<div class="custom-link"><a class="custom-link-main link-chip" href="${attr(l.url)}" target="_blank" rel="noopener noreferrer" title="${attr(l.url)}" data-external="1">${icon('link', 'icon-xs')}<span>${esc(l.label)}</span></a><button type="button" class="link-x" data-action="delete-custom-link" data-index="${i}" aria-label="删除链接 ${attr(l.label)}" title="删除链接"${d.linkBusy ? ' disabled' : ''}>×</button></div>`;
        }).join('')}</div>`
      : `<div class="custom-links is-empty"><span class="crawler-empty-mini">暂无自定义链接</span></div>`;
    return `<section class="detail-section drawer-links" id="drawerLinks">
      <div class="section-head"><h3 class="section-title">${icon('link', 'icon-md')} 链接</h3></div>
      ${socialHTML}
      ${customHTML}
      <form class="custom-link-form" data-form="custom-link" novalidate autocomplete="off">
        <label class="sr-only" for="customLinkName">链接名称</label>
        <input id="customLinkName" class="input custom-link-name" type="text" maxlength="40" placeholder="名称" value="${attr(d.linkDraft.name || '')}" data-link-field="name" autocomplete="off" spellcheck="false">
        <label class="sr-only" for="customLinkUrl">链接地址</label>
        <input id="customLinkUrl" class="input custom-link-url" type="url" maxlength="500" placeholder="https://..." value="${attr(d.linkDraft.url || '')}" data-link-field="url" autocomplete="off" spellcheck="false">
        <button type="submit" class="btn btn-ghost btn-sm"${d.linkBusy ? ' disabled' : ''}>${icon('plus', 'icon-xs')}<span>添加</span></button>
      </form>
      ${d.linkError ? `<div class="inline-warning custom-link-error" role="alert">${icon('alert-triangle', 'icon-sm')}<span>${esc(d.linkError)}</span></div>` : ''}
    </section>`;
  }
  function renderDrawerKeepScroll() {
    const sc = document.getElementById('drawerScroll');
    const top = sc ? sc.scrollTop : 0;
    /* 三栏各自独立滚动：整层重绘（Eagle 状态、链接、保存、轮询兜底等）时逐栏保留位置，
       窄屏仍只有一个滚动容器，继续用 drawerScroll 的滚动值。 */
    const colTops = [];
    const cols = document.querySelectorAll('#drawerRoot .drawer-col[data-testid]');
    for (let i = 0; i < cols.length; i++) {
      colTops.push({ key: cols[i].getAttribute('data-testid'), top: cols[i].scrollTop });
    }
    renderDrawer();
    const sc2 = document.getElementById('drawerScroll');
    if (sc2) sc2.scrollTop = top;
    for (let j = 0; j < colTops.length; j++) {
      const c2 = document.querySelector('#drawerRoot .drawer-col[data-testid="' + colTops[j].key + '"]');
      if (c2) c2.scrollTop = colTops[j].top;
    }
  }

  function drawerStatsHTML(a) {
    const works = worksOf(a);
    return `<div class="detail-stats" aria-label="画师数据">
      <div class="detail-stat"><span class="ds-label">代表作</span><b class="ds-value">${fmtInt(works.length)}</b></div>
      <div class="detail-stat"><span class="ds-label">获赞</span><b class="ds-value">${esc(statOrDash(a, 'likes'))}</b></div>
      <div class="detail-stat"><span class="ds-label">粉丝</span><b class="ds-value">${esc(statOrDash(a, 'followers'))}</b></div>
      <div class="detail-stat"><span class="ds-label">关注</span><b class="ds-value">${esc(statOrDash(a, 'following'))}</b></div>
    </div>`;
  }

  function drawerViewHTML(a) {
    const main = mainTagOf(a);
    const styles = stylesOf(a);
    const tags = genericTagsOf(a);
    const notes = String(a.notes_note == null ? '' : a.notes_note).trim();
    const styleChips = styles.length
      ? styles.map(function (t) { return `<span class="dr-view-chip tag-pill"><span class="hash">#</span>${esc(t)}</span>`; }).join('')
      : `<span class="dr-view-empty">—</span>`;
    const tagChips = tags.length
      ? tags.map(function (t) { return `<span class="dr-view-chip dr-view-chip-plain tag-pill">${esc(t)}</span>`; }).join('')
      : `<span class="dr-view-empty">—</span>`;
    return `<div class="detail-block">
      ${drawerStatsHTML(a)}
    </div>
    <section class="detail-section" id="drawerAbout">
      <div class="section-head">
        <h3 class="section-title">${icon('tags', 'icon-md')} 标签</h3>
        <button type="button" class="btn btn-primary btn-sm dr-edit-open" data-action="edit-artist">${icon('edit', 'icon-sm')}<span>编辑档案</span></button>
      </div>
      <div class="dr-view-tags">
        <div class="dr-view-row"><span class="dr-view-label">主标签</span><div class="dr-view-val"><span class="badge badge-cat dr-main-badge tag-pill">${esc(main)}</span></div></div>
        <div class="dr-view-row"><span class="dr-view-label">细分标签</span><div class="dr-view-val"><div class="dr-view-chips">${styleChips}</div></div></div>
        <div class="dr-view-row"><span class="dr-view-label">内容 / 画风</span><div class="dr-view-val">${window.Subcats ? window.Subcats.drawerViewRowsHTML(a) : '<span class="dr-view-empty">—</span>'}</div></div>
        <div class="dr-view-row"><span class="dr-view-label">通用标签</span><div class="dr-view-val"><div class="dr-view-chips">${tagChips}</div></div></div>
        ${notes ? `<div class="dr-view-row dr-view-row-note"><span class="dr-view-label">笔记</span><div class="dr-view-val"><p class="dr-view-note-text">${esc(notes)}</p></div></div>` : ''}
      </div>
    </section>`;
  }

  function drawerWorksHTML(a) {
    const works = worksOf(a);
    if (!works.length) {
      return `<section class="detail-section" id="drawerWorks">
        <div class="section-head"><h3 class="section-title">${icon('image', 'icon-md')} 代表作</h3><span class="section-count">0 件</span></div>
        <div class="detail-placeholder"><span>暂无代表作</span></div>
      </section>`;
    }
    return `<section class="detail-section" id="drawerWorks">
      <div class="section-head">
        <h3 class="section-title">${icon('image', 'icon-md')} 代表作</h3><span class="section-count">${fmtInt(works.length)} 件</span>
      </div>
      <div class="drawer-works-grid">
        ${works.map(function (w, i) {
          const hrefW = safeHref(w.url);
          return `<article class="dwork">
            <button type="button" class="dwork-media" data-action="open-lightbox" data-scope="drawer" data-artist-id="${attr(a.id)}" data-index="${i}" aria-label="在作品灯箱中查看：${attr(w.title)}">${frameHTML(w, { cls: 'dr-frame', note: true, alt: w.title })}</button>
            <div class="dwork-cap">
              <div class="dwork-title">${esc(w.title)}</div>
              <div class="dwork-meta">
                <span class="dwork-likes">${icon('heart', 'icon-xs')} ${esc(fmtCount(w.likes || 0))}</span>
                ${hrefW ? `<a class="dwork-source" href="${attr(hrefW)}" target="_blank" rel="noopener noreferrer" data-external="1">${icon('external-link', 'icon-xs')} 原帖</a>` : `<span class="dwork-source is-disabled">${icon('image', 'icon-xs')} 无原帖链接</span>`}
              </div>
            </div>
          </article>`;
        }).join('')}
      </div>
    </section>`;
  }

  function drawerEagleFolder(a) {
    const state = eagleStateData();
    const folders = asArray(state && state.folders);
    for (let i = 0; i < folders.length; i++) {
      const f = folders[i] || {};
      if (String(f.artist_id || '') === String(a.id)) return f;
      const matched = eagleFolderArtist(f);
      if (matched && String(matched.id) === String(a.id)) return f;
      const name = String(f.name || '');
      if (name && (name === a.name || name.split('/').pop() === a.name)) return f;
    }
    return null;
  }

  /* Eagle 关联：以画师自身的 eagle_folder_id 与 /api/eagle/status 的 artist_id 映射为准；
     同名归档文件夹只作为旧版提示，不再视作“已关联”。 */
  function eagleLinkedFolder(a) {
    if (!a) return null;
    const aid = String(a.id || '');
    const fid = String(a.eagle_folder_id || '').trim();
    const ef = store.eagleFolders || {};
    const folders = asArray(ef.folders);
    if (fid) {
      for (let i = 0; i < folders.length; i++) {
        if (String(folders[i].id || '') === fid) return folders[i];
      }
      const old = drawerEagleFolder(a);
      return {
        id: fid,
        name: (old && String(old.id || '') === fid && old.name) ? String(old.name) : '',
        path: '',
        item_count: 0,
        descendant_count: 0,
        in_root: false,
        linked_artist_id: aid,
        linked_artist_name: a.name || '',
        _partial: true
      };
    }
    for (let j = 0; j < folders.length; j++) {
      if (String(folders[j].linked_artist_id || '') === aid) return folders[j];
    }
    return null;
  }

  function drawerEagleHTML(a) {
    const linked = eagleLinkedFolder(a);
    const oldFolder = drawerEagleFolder(a);
    const ef = store.eagleFolders || {};
    const busy = !!store.eagleFolderBusy;
    const archivedCount = linked
      ? Number(linked.item_count != null ? linked.item_count : (oldFolder && oldFolder.count != null ? oldFolder.count : (oldFolder && oldFolder.work_count != null ? oldFolder.work_count : 0))) || 0
      : (oldFolder ? Number(oldFolder.count != null ? oldFolder.count : (oldFolder.work_count != null ? oldFolder.work_count : 0)) || 0 : 0);
    const linkedCount = linked ? Number(linked.item_count != null ? linked.item_count : (linked.descendant_count != null ? linked.descendant_count : 0)) || 0 : 0;
    const folderName = linked ? (linked.name || linked.path || linked.id || 'Eagle 文件夹') : '';
    const folderPath = linked && linked.path && linked.path !== folderName ? linked.path : '';
    const folderId = linked ? String(linked.id || '') : '';
    let statusLine = '';
    if (linked) {
      statusLine = `${folderPath ? esc(folderPath) + ' · ' : ''}${fmtInt(linkedCount)} 件 · ${linked.in_root ? '位于「画师收集器」根目录内' : '不在「画师收集器」根目录'}`;
    } else if (!ef.loaded) {
      statusLine = '正在读取 Eagle 文件夹列表…';
    } else if (!ef.available) {
      statusLine = 'Eagle 暂不可用；稍后重试即可关联已有文件夹。';
    } else {
      statusLine = `可从 ${fmtInt(asArray(ef.folders).length)} 个真实 Eagle 文件夹中选择；仅建立本地关联，不会移动或删除 Eagle 内容。`;
    }
    const archiveLine = (linked && archivedCount)
      ? `<div class="eagle-archive-hint is-ok">${icon('eagle', 'icon-xs')} 已归档 ${fmtInt(archivedCount)} 件</div>`
      : ((!linked && oldFolder) ? `<div class="eagle-archive-hint">${icon('eagle', 'icon-xs')} 同名归档文件夹「${esc(oldFolder.name || '')}」已归档 ${fmtInt(archivedCount)} 件（尚未关联）</div>` : '');
    return `<section class="detail-section drawer-eagle" id="drawerEagle" data-testid="drawer-eagle">
      <div class="section-head"><h3 class="section-title">${icon('eagle', 'icon-md')} Eagle</h3><span class="state-pill ${linked ? 'is-ok' : 'is-idle'}" data-testid="eagle-link-state">${linked ? '已关联' : '未关联'}</span></div>
      <div class="eagle-folder-current${linked ? ' is-linked' : ''}" data-testid="eagle-linked-folder">
        <span class="eagle-folder-ic">${icon(linked ? 'folder-open' : 'eagle')}</span>
        <div class="eagle-folder-copy">
          <b class="eagle-folder-name" data-testid="eagle-linked-folder-name">${linked ? esc(folderName) : '尚未关联 Eagle 文件夹'}</b>
          <span class="eagle-folder-sub">${statusLine}</span>
          ${folderId ? `<span class="eagle-folder-id"><code>${esc(folderId)}</code><button type="button" class="mini-copy-btn" data-action="copy-text" data-copy="${attr(folderId)}" aria-label="复制 Eagle 文件夹 ID" title="复制文件夹 ID">${icon('copy', 'icon-xs')} 复制 ID</button></span>` : ''}
        </div>
      </div>
      ${archiveLine}
      <div class="eagle-folder-actions">
        <button type="button" class="btn ${linked ? 'btn-ghost' : 'btn-primary'} btn-sm" data-action="eagle-folder-open" data-artist-id="${attr(a.id)}" data-testid="eagle-folder-open"${busy ? ' disabled' : ''}>${icon('folder-open', 'icon-sm')}<span>${linked ? '更换 Eagle 文件夹' : '关联 Eagle 文件夹'}</span></button>
        ${linked ? `<button type="button" class="btn btn-ghost btn-sm btn-danger-ghost" data-action="eagle-folder-unlink" data-artist-id="${attr(a.id)}" data-testid="eagle-folder-unlink"${busy ? ' disabled' : ''}>${icon('x', 'icon-sm')}<span>解除关联</span></button>` : ''}
        <button type="button" class="btn btn-ghost btn-sm" data-action="drawer-open-eagle">${icon('arrow-right', 'icon-sm')}<span>Eagle 档案</span></button>
      </div>
      ${ef.error ? `<div class="inline-warning eagle-folder-warning" role="alert">${icon('alert-triangle', 'icon-sm')}<span>${esc(ef.error)}</span></div>` : ''}
    </section>`;
  }

  function drawerQuickActionsHTML(a) {
    const profile = safeHref(drawerProfileURL(a));
    const canOpen = !!profile;
    return `<section class="detail-section drawer-actions" id="drawerActions" data-testid="drawer-actions">
      <div class="section-head"><h3 class="section-title">${icon('layers', 'icon-md')} 操作</h3></div>
      <div class="drawer-action-grid">
        <button type="button" class="drawer-action-btn" data-action="edit-artist">${icon('edit', 'icon-sm')}<span><b>编辑档案</b><small>姓名、标签、简介与链接</small></span></button>
        <button type="button" class="drawer-action-btn" data-action="drawer-open-eagle">${icon('eagle', 'icon-sm')}<span><b>在 Eagle 中查看</b><small>打开 Eagle 档案与同步状态</small></span></button>
        ${canOpen ? `<a class="drawer-action-btn" href="${attr(profile)}" target="_blank" rel="noopener noreferrer" data-external="1">${icon('external-link', 'icon-sm')}<span><b>打开画师主页</b><small>${esc(profile.replace(/^https?:\/\//, '').slice(0, 44))}</small></span></a>` : ''}
        <button type="button" class="drawer-action-btn" data-action="copy-text" data-copy="${attr(a.id)}">${icon('copy', 'icon-sm')}<span><b>复制画师 ID</b><small>${esc(a.id)}</small></span></button>
      </div>
    </section>`;
  }

  function drawerFootHTML(a, d) {
    const lastEdit = a.updated_at || a.saved_at || a.created_at || (a.raw && (a.raw.updated_at || a.raw.saved_at || a.raw.created_at)) || '';
    return `<div class="detail-foot">
      <span class="df-meta">${d.saving ? '正在保存…' : (lastEdit ? icon('clock', 'icon-xs') + ' 最近更新 ' + esc(fmtShort(lastEdit)) : '')}</span>
      <button type="button" class="btn btn-ghost btn-sm btn-danger drawer-delete-btn" data-action="delete-artist-from-drawer" data-id="${attr(a.id)}">${icon('trash', 'icon-sm')}<span>删除此画师</span></button>
    </div>`;
  }

  /* 抽屉退出按钮：从右上角 X 改为左上角「←退出」，放在头像行最左侧，保留 data-action="close-drawer"。 */
  function drawerExitHTML(extraClass) {
    return `<button type="button" class="drawer-close drawer-exit${extraClass ? ' ' + extraClass : ''}" data-action="close-drawer" title="退出画师档案（Esc）"><span class="drawer-exit-arrow" aria-hidden="true">←</span><span class="drawer-exit-label">退出</span></button>`;
  }

  function drawerLoadedHTML(a, d) {
    const main = mainTagOf(a);
    const bio = String(a.bio == null ? '' : a.bio).trim();
    const hero = `<header class="drawer-hero">
      <div class="drawer-hero-inner">
        <div class="drawer-profile">
          ${drawerExitHTML()}
          ${avatarHTML(a, 'avatar avatar-xl')}
          <div class="drawer-id">
            <h2 class="drawer-name" id="drawerName">${esc(a.name || '未命名画师')}</h2>
            <div class="drawer-badges">
              ${platformBadge(a)}
              <span class="badge badge-cat tag-pill">${esc(main)}</span>
              ${crawlerTargetsActive(a) ? `<span class="state-pill is-ok crawler-mark">${icon('layers', 'icon-xs')} 爬虫</span>` : ''}
            </div>
          </div>
        </div>
        ${bio ? `<p class="drawer-bio">${esc(bio)}</p>` : ''}
        ${d.editing ? '' : `<nav class="drawer-jumps" aria-label="快速定位档案内容">
          <button type="button" class="drawer-jump" data-action="drawer-view-crawler">${icon('layers', 'icon-xs')}<span>爬虫作品</span><b>${fmtInt(asArray(a.crawler_works).length)}</b></button>
          <button type="button" class="drawer-jump" data-action="drawer-view-works">${icon('image', 'icon-xs')}<span>代表作</span><b>${fmtInt(worksOf(a).length)}</b></button>
        </nav>`}
      </div>
    </header>`;
    return `<div class="drawer-scroll" id="drawerScroll" tabindex="-1">
      <div class="drawer-cols${d.editing ? ' is-editing' : ''}" data-testid="drawer-cols">
        <div class="drawer-col drawer-col-left" data-testid="drawer-col-left">
          ${hero}
          ${d.editing ? drawerEditorHTML(a, d) : drawerViewHTML(a)}
          ${d.editing ? '' : drawerLinksHTML(a)}
          ${d.editing ? '' : drawerCrawlerHTML(a)}
          ${d.editing ? '' : drawerWorksHTML(a)}
        </div>
        <div class="drawer-col drawer-col-center" data-testid="drawer-col-center">
          ${d.editing ? '' : drawerCrawlerWorksHTML(a)}
        </div>
        <div class="drawer-col drawer-col-right" data-testid="drawer-col-right">
          ${drawerEagleHTML(a)}
          ${d.editing ? '' : drawerQuickActionsHTML(a)}
          ${drawerFootHTML(a, d)}
        </div>
      </div>
    </div>`;
  }

  function drawerLayerOpenHTML(inner) {
    return `<div class="drawer-layer" role="dialog" aria-modal="true" aria-labelledby="drawerName">
      <div class="drawer-scrim" data-action="close-drawer" aria-hidden="true"></div>
      <aside class="drawer" role="document">
        ${inner}
      </aside>
    </div>`;
  }

  function renderDrawer() {
    const root = document.getElementById('drawerRoot');
    if (!root) return;
    const d = store.drawer;
    if (!d) { root.innerHTML = ''; syncBodyLock(); return; }
    const a = drawerCurArtist();
    let inner;
    if (!a && d.error) {
      inner = `<div class="drawer-scroll drawer-state">${drawerExitHTML('drawer-exit-state')}<div class="empty-state">
        <span class="empty-icon">${icon('alert-triangle', 'icon-lg')}</span>
        <h3>档案读取失败</h3>
        <p>${esc(d.error || '请稍后重试')}</p>
        <div class="empty-actions"><button type="button" class="btn btn-primary btn-sm" data-action="retry-drawer">${icon('refresh', 'icon-sm')}<span>重新读取</span></button><button type="button" class="btn btn-ghost btn-sm" data-action="close-drawer">关闭</button></div>
      </div></div>`;
    } else if (!a) {
      inner = `<div class="drawer-scroll drawer-state">${drawerExitHTML('drawer-exit-state')}<div class="drawer-skeleton"><span class="spinner spinner-lg"></span><span>加载中…</span></div></div>`;
    } else {
      inner = drawerLoadedHTML(a, d) + (d.error ? `<div class="drawer-inline-error" role="alert">${icon('alert-triangle', 'icon-sm')} ${esc(d.error)}</div>` : '');
    }
    root.innerHTML = drawerLayerOpenHTML(inner);
    placeDrawerWorksLayout();
    syncBodyLock();
    updateDrawerEditorMeta();
  }

  /* 代表作预览的位置随视口自适应：
     ≥1300px 三栏时固定在左栏最下方（档案/链接/爬虫目标之后）；
     ≤1299px 沿用原单列右抽屉的堆叠顺序（信息 → 爬虫作品 → Eagle/操作 → 代表作）。 */
  function placeDrawerWorksLayout() {
    const root = document.getElementById('drawerRoot');
    if (!root) return;
    const works = document.getElementById('drawerWorks');
    if (!works) return;
    const left = root.querySelector('.drawer-col-left');
    const right = root.querySelector('.drawer-col-right');
    if (!left || !right) return;
    const wide = window.matchMedia ? window.matchMedia('(min-width: 1300px)').matches : window.innerWidth >= 1300;
    if (wide) {
      if (works.parentNode !== left) left.appendChild(works);
    } else if (works.parentNode !== right) {
      right.appendChild(works);
    }
  }

  function updateDrawerEditorMeta() {
    const d = store.drawer;
    if (!d) return;
    const st = drawerEditorState();
    const saveBtn = document.getElementById('drawerSaveBtn');
    if (saveBtn) saveBtn.disabled = (!st.dirty || !st.valid || !!d.saving);
    const resetBtn = document.getElementById('drawerResetBtn');
    if (resetBtn) resetBtn.disabled = (!st.dirty || !!d.saving);
    const cancelBtn = document.getElementById('drawerCancelBtn');
    if (cancelBtn) cancelBtn.disabled = !!d.saving;
    const hint = document.getElementById('drawerDirtyHint');
    if (hint) {
      hint.classList.toggle('is-clean', !st.dirty);
      hint.classList.toggle('is-invalid', st.dirty && !st.valid);
      hint.innerHTML = icon(st.dirty ? (st.valid ? 'clock' : 'alert-triangle') : 'check', 'icon-xs') + ' ' + (d.saving ? '正在保存…' : (st.dirty ? (st.valid ? '有未保存的修改' : '请先修正标出的问题') : '所有修改已保存'));
    }
    const errorBox = document.getElementById('drawerEditError');
    if (errorBox) {
      const msg = d.editError || (st.dirty ? st.firstError : '') || '';
      errorBox.classList.toggle('is-hidden', !msg);
      const span = errorBox.querySelector('span');
      if (span) span.textContent = msg;
    }
    if (d.draft) {
      const bioCount = document.querySelector('[data-count-for="bio"]');
      if (bioCount) bioCount.textContent = String(d.draft.bio || '').trim().length + ' / ' + DRAWER_BIO_MAX;
      const noteCount = document.querySelector('[data-count-for="note"]');
      if (noteCount) noteCount.textContent = String(d.draft.notes_note || '').trim().length + ' / ' + DRAWER_NOTE_MAX;
    }
  }

  async function loadArtistForDrawer(artistId, seq, opts) {
    const options = opts || {};
    try {
      const res = await api('/api/artists/' + encodeURIComponent(artistId));
      if (!store.drawer || store.drawer.seq !== seq) return;
      const updated = mergeDrawerArtistDetail(res, null);
      if (!updated) throw new Error('服务端未返回画师档案');
      if (String(updated.id) !== String(artistId)) updated.id = String(artistId);
      updateArtistInStore(updated);
      const d = store.drawer;
      d.artist = updated;
      d.loading = false;
      d.error = '';
      if (d.editing) d.draft = drawerDraftFromArtist(updated);
      const c = store.crawlerDrawer;
      if (String(c.artistId) === String(artistId)) {
        if (c.draft && !c.dirty) c.draft = crawlerTargetCount(updated.crawler_targets) > 0 ? crawlerDraftFromTargets(updated) : null;
        if (!c.artistId) c.artistId = String(artistId);
        c.activeHint = crawlerTargetCount(updated.crawler_targets) > 0 || !!updated.crawler_active;
      }
      if (options.preserveScroll) renderDrawerKeepScroll(); else renderDrawer();
      if (!options.silent) startCrawlerDrawerPoll(900);
      ensureEagleFolders(false).then(function () {
        if (store.drawer && store.drawer.seq === seq && !store.drawer.editing) renderDrawerKeepScroll();
      }, function () {
        if (store.drawer && store.drawer.seq === seq && !store.drawer.editing) renderDrawerKeepScroll();
      });
      return updated;
    } catch (err) {
      if (!store.drawer || store.drawer.seq !== seq) return;
      const d = store.drawer;
      d.loading = false;
      d.error = err && err.message ? err.message : '读取画师档案失败';
      renderDrawer();
      return null;
    }
  }

  function openArtistDrawer(artistId) {
    const id = String(artistId == null ? '' : artistId);
    if (!id) { showToast('缺少画师 ID，无法打开档案', 'error'); return; }
    const known = store.artistMap[id] || null;
    const active = document.activeElement;
    if (active && !(document.getElementById('drawerRoot') && document.getElementById('drawerRoot').contains(active))) {
      try { store.lastFocused = active; } catch (e) { /* noop */ }
    }
    const seq = (store.drawerSeq || 0) + 1;
    store.drawerSeq = seq;
    resetCrawlerDrawerForArtist(id);
    store.drawer = {
      seq: seq,
      artistId: id,
      artist: known,
      loading: true,
      error: '',
      editing: false,
      draft: null,
      editError: '',
      saving: false,
      linkDraft: { name: '', url: '' },
      linkBusy: false,
      linkError: '',
      lastFocus: active
    };
    renderDrawer();
    const closeBtn = document.querySelector('#drawerRoot .drawer-close');
    if (closeBtn) { try { closeBtn.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
    loadArtistForDrawer(id, seq);
  }

  function closeArtistDrawerNow() {
    const prev = store.drawer;
    clearCrawlerDrawerTimer();
    store.crawlerDrawer.stopped = true;
    store.crawlerDrawer.busy = false;
    store.crawlerDrawer.lastRunning = false;
    store.crawlerDrawer.artistId = '';
    store.drawer = null;
    store.drawerSeq = (store.drawerSeq || 0) + 1;
    renderDrawer();
    if (store.route === 'crawler') reloadCrawlerPage();
    const focusTarget = (prev && prev.lastFocus) || store.lastFocused;
    if (focusTarget && document.contains(focusTarget)) { try { focusTarget.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function requestCloseDrawer() {
    const d = store.drawer;
    if (!d) return;
    if (d.saving) { showToast('正在保存修改，请稍候…', 'info'); return; }
    const st = drawerEditorState();
    if (d.editing && st.dirty) {
      openConfirmModal({
        title: '放弃未保存的修改？',
        text: '你在这位画师的档案里改动了标签、分类或笔记，离开后这些修改不会写入本地档案。',
        confirmLabel: '放弃并关闭',
        cancelLabel: '继续编辑',
        tone: 'danger',
        onConfirm: closeArtistDrawerNow
      });
      return;
    }
    closeArtistDrawerNow();
  }

  function drawerStartEdit() {
    const d = store.drawer;
    if (!d || !d.artist) return;
    d.editing = true;
    d.draft = drawerDraftFromArtist(d.artist);
    d.editError = '';
    renderDrawer();
    const first = document.getElementById('drawerNameInput');
    if (first) {
      try { first.focus({ preventScroll: true }); } catch (e) { /* noop */ }
    } else {
      const el = document.getElementById('drawerEditor');
      if (el && el.scrollIntoView) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  function drawerExitEdit() {
    const d = store.drawer;
    if (!d) return;
    d.editing = false;
    d.draft = null;
    d.editError = '';
    d.saving = false;
    renderDrawer();
    const btn = document.querySelector('#drawerAbout .dr-edit-open');
    if (btn) { try { btn.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function requestCancelEdit() {
    const d = store.drawer;
    if (!d) return;
    if (d.saving) { showToast('正在保存修改，请稍候…', 'info'); return; }
    const st = drawerEditorState();
    if (st.dirty) {
      openConfirmModal({
        title: '放弃本次编辑？',
        text: '当前草稿里有尚未保存的改动，放弃后会恢复到已保存的档案内容。',
        confirmLabel: '放弃修改',
        cancelLabel: '继续编辑',
        tone: 'danger',
        onConfirm: drawerExitEdit
      });
      return;
    }
    drawerExitEdit();
  }

  function drawerResetDraft() {
    const d = store.drawer;
    if (!d || !d.artist || d.saving) return;
    d.draft = drawerDraftFromArtist(d.artist);
    d.editError = '';
    const activeInput = document.activeElement && document.activeElement.getAttribute && document.activeElement.getAttribute('data-drawer-field');
    renderDrawer();
    if (activeInput) {
      const el = document.getElementById('drawerNameInput');
      if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
    }
    showToast('已恢复到上次保存的内容', 'info');
  }

  function drawerApplyInputField(field, value) {
    const d = store.drawer;
    if (!d || !d.draft || !d.editing) return;
    if (['name', 'bio', 'profile_url', 'notes_note'].indexOf(field) >= 0) {
      d.draft[field] = value;
      d.editError = '';
      updateDrawerEditorMeta();
    }
  }

  function drawerRerenderKeepFocus(selector) {
    renderDrawer();
    if (selector) {
      const el = document.querySelector(selector);
      if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
    }
  }

  function drawerAddTagValue(kind, rawValue) {
    const d = store.drawer;
    if (!d || !d.draft || d.saving) return false;
    const token = cleanTagToken(rawValue);
    const isStyle = kind === 'style';
    const key = isStyle ? 'style_tags' : 'tags';
    const max = isStyle ? DRAWER_STYLE_MAX : DRAWER_TAG_MAX;
    if (!token) { showToast('请输入标签内容后再添加', 'info'); return false; }
    if (token.length > DRAWER_TAG_LEN_MAX) { showToast('单个标签最多 ' + DRAWER_TAG_LEN_MAX + ' 个字符', 'error'); return false; }
    const list = cleanTagArray(d.draft[key]);
    if (list.some(function (t) { return t.toLowerCase() === token.toLowerCase(); })) {
      showToast('「' + token + '」已经在标签列表里了', 'info');
      return false;
    }
    if (list.length >= max) { showToast((isStyle ? '细分标签' : '通用标签') + '最多添加 ' + max + ' 个', 'error'); return false; }
    list.push(token);
    d.draft[key] = list;
    d.editError = '';
    drawerRerenderKeepFocus(isStyle ? '#drawerStyleInput' : '#drawerTagInput');
    return true;
  }

  function drawerRemoveTagValue(kind, value) {
    const d = store.drawer;
    if (!d || !d.draft || d.saving) return;
    const key = kind === 'style' ? 'style_tags' : 'tags';
    const token = cleanTagToken(value).toLowerCase();
    d.draft[key] = cleanTagArray(d.draft[key]).filter(function (t) { return t.toLowerCase() !== token; });
    d.editError = '';
    drawerRerenderKeepFocus(kind === 'style' ? '#drawerStyleInput' : '#drawerTagInput');
  }

  function drawerSubtagChipFocus(tag) {
    const chips = document.querySelectorAll('#drawerEditor [data-action="drawer-toggle-subtag"]');
    let target = null;
    for (let i = 0; i < chips.length; i++) {
      if (chips[i].getAttribute('data-subtag') === tag) { target = chips[i]; break; }
    }
    if (!target) target = document.getElementById('drawerSubtagCustomInput');
    if (target) { try { target.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function drawerToggleSubtag(tag) {
    const d = store.drawer;
    if (!d || !d.draft || !d.editing || d.saving || !window.Subcats) return;
    const tagName = String(tag || '');
    if (!tagName) return;
    const subs = subTagsOf({ sub_tags: d.draft.sub_tags });
    const idx = subs.indexOf(tagName);
    if (idx >= 0) {
      subs.splice(idx, 1);
    } else {
      const max = window.Subcats.MAX_SUB_TAGS || 10;
      if (subs.length >= max) {
        showToast('二级分类最多选择 ' + max + ' 个，请先取消一个已选项', 'info');
        return;
      }
      subs.push(tagName);
    }
    d.draft.sub_tags = subs;
    d.editError = '';
    renderDrawer();
    drawerSubtagChipFocus(tagName);
  }

  function drawerAddCustomSubtag() {
    const d = store.drawer;
    if (!d || !d.draft || !d.editing || d.saving || !window.Subcats) return;
    const input = document.getElementById('drawerSubtagCustomInput');
    if (!input) return;
    const res = window.Subcats.cleanCustomTag(input.value);
    if (!res || !res.ok) {
      showToast((res && res.message) || '请输入有效的自定义二级分类', 'error');
      try { input.focus({ preventScroll: true }); } catch (e) { /* noop */ }
      return;
    }
    const subs = subTagsOf({ sub_tags: d.draft.sub_tags });
    if (subs.some(function (t) { return t.toLowerCase() === res.value.toLowerCase(); })) {
      showToast('「' + res.value + '」已经在二级分类里了', 'info');
      try { input.focus({ preventScroll: true }); } catch (e) { /* noop */ }
      return;
    }
    const max = window.Subcats.MAX_SUB_TAGS || 10;
    if (subs.length >= max) {
      showToast('二级分类最多选择 ' + max + ' 个，请先取消一个已选项', 'info');
      return;
    }
    subs.push(res.value);
    d.draft.sub_tags = subs;
    d.editError = '';
    renderDrawer();
    const fresh = document.getElementById('drawerSubtagCustomInput');
    if (fresh) { try { fresh.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function drawerAddFromInput(kind) {
    const d = store.drawer;
    if (!d || !d.draft) return;
    const input = document.getElementById(kind === 'style' ? 'drawerStyleInput' : 'drawerTagInput');
    if (!input) return;
    const token = cleanTagToken(input.value);
    if (!token) { showToast('请输入标签内容后再添加', 'info'); try { input.focus(); } catch (e) { /* noop */ } return; }
    const ok = drawerAddTagValue(kind, token);
    if (ok) {
      const el = document.getElementById(kind === 'style' ? 'drawerStyleInput' : 'drawerTagInput');
      if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
    }
  }

  async function refreshCatalogAfterMutation(focusArtistId, opts) {
    const options = opts || {};
    try {
      const res = await api('/api/artists');
      if (!res || !Array.isArray(res.artists)) return;
      loadCatalogIntoStore(res);
      if (window.FollowingUI && typeof window.FollowingUI.syncInbox === 'function') {
        try { window.FollowingUI.syncInbox(); } catch (e) { /* 关注收件箱同步失败不影响馆藏刷新 */ }
      }
      if (focusArtistId && store.artistMap[focusArtistId] && store.drawer && String(store.drawer.artistId) === String(focusArtistId)) {
        const prev = store.drawer.artist;
        const fresh = Object.assign({}, store.artistMap[focusArtistId]);
        if (options.preserveCrawler !== false && prev) {
          ['crawler_works', 'crawler_suggestions', 'crawler_state', 'crawler_count', 'crawler_last'].forEach(function (k) {
            if (prev[k] == null) return;
            if (k === 'crawler_works' && !asArray(prev[k]).length) return;
            if (k === 'crawler_suggestions' && !crawlerTargetCount(prev[k])) return;
            fresh[k] = prev[k];
          });
          if (crawlerTargetCount(prev.crawler_targets) > 0) fresh.crawler_targets = prev.crawler_targets;
        }
        const merged = normalizeArtist(fresh);
        store.artistMap[merged.id] = merged;
        store.drawer.artist = merged;
        if (!store.drawer.editing) store.drawer.draft = null;
        const c = store.crawlerDrawer;
        if (String(c.artistId) === String(merged.id)) c.activeHint = crawlerTargetCount(merged.crawler_targets) > 0 || !!merged.crawler_active;
      }
      renderCurrentView();
      // 关注列表批量建档等场景不经过画师页的刷新入口：同步侧栏计数与顶栏，避免「画师档案」角标滞后。
      renderChrome();
    } catch (e) {
      /* 保存本身已成功；列表刷新失败不覆盖保存结果，等下次轮询/刷新恢复。 */
    }
  }

  async function saveArtistDraft() {
    const d = store.drawer;
    if (!d || !d.artist || !d.editing || d.saving) return;
    const a = d.artist;
    const st = drawerEditorState();
    if (st.firstError) {
      d.editError = st.firstError;
      renderDrawer();
      showToast(st.firstError, 'error');
      return;
    }
    if (!st.dirty) {
      showToast('没有需要保存的修改', 'info');
      drawerExitEdit();
      return;
    }
    d.saving = true;
    d.editError = '';
    renderDrawer();
    try {
      const res = await api('/api/artists/' + encodeURIComponent(a.id), { method: 'PATCH', body: st.patch });
      if (!store.drawer || store.drawer !== d) return;
      const updated = normalizeArtist((res && res.artist) || Object.assign({}, a, st.patch));
      updateArtistInStore(updated);
      d.artist = updated;
      d.draft = drawerDraftFromArtist(updated);
      d.saving = false;
      d.editing = false;
      d.editError = '';
      renderDrawer();
      showToast((res && res.message) || '档案已保存', 'ok');
      if (window.Subcats && typeof window.Subcats.refreshCategoriesSilently === 'function') window.Subcats.refreshCategoriesSilently();
      refreshCatalogAfterMutation(a.id);
    } catch (err) {
      if (!store.drawer || store.drawer !== d) return;
      d.saving = false;
      d.editError = (err && err.message) ? err.message : '保存失败，请稍后重试';
      renderDrawer();
      showToast(d.editError, 'error');
    }
  }

  function drawerScrollToSection(sectionId) {
    const el = document.getElementById(sectionId);
    if (!el) return;
    const col = el.closest ? el.closest('.drawer-col') : null;
    const root = document.getElementById('drawerScroll');
    let scroller = null;
    if (col) {
      const cs = window.getComputedStyle(col);
      if (cs && (cs.overflowY === 'auto' || cs.overflowY === 'scroll')) scroller = col;
    }
    if (!scroller && root) {
      const rs = window.getComputedStyle(root);
      if (rs && (rs.overflowY === 'auto' || rs.overflowY === 'scroll')) scroller = root;
    }
    if (scroller && typeof scroller.scrollTo === 'function') {
      const top = scroller.scrollTop + el.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 12;
      try { scroller.scrollTo({ top: Math.max(0, top), behavior: 'smooth' }); } catch (e) { scroller.scrollTop = Math.max(0, top); }
      return;
    }
    if (el.scrollIntoView) { try { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { el.scrollIntoView(); } }
  }
  function drawerScrollToWorks() { drawerScrollToSection('drawerWorks'); }
  function drawerScrollToCrawlerWorks() { drawerScrollToSection('drawerCrawlerWorks'); }

  async function drawerOpenEagle() {
    const d = store.drawer;
    if (d) {
      if (d.saving) { showToast('正在保存修改，请稍候…', 'info'); return; }
      const st = drawerEditorState();
      if (d.editing && st.dirty) {
        openConfirmModal({
          title: '离开并前往 Eagle 归档？',
          text: '当前编辑还没有保存，离开会丢弃这些改动。',
          confirmLabel: '放弃并前往',
          cancelLabel: '继续编辑',
          tone: 'danger',
          onConfirm: function () { closeArtistDrawerNow(); navigate('#/eagle'); }
        });
        return;
      }
      closeArtistDrawerNow();
    }
    navigate('#/eagle');
  }

    /* ======================================================================
     作品灯箱
  ====================================================================== */
  function syncBodyLock() {
    const locked = !!(store.drawer || store.lightbox || store.modal);
    document.body.classList.toggle('no-scroll', locked);
    document.body.classList.toggle('has-overlay', locked);
  }

  function lightboxFallbackHTML(title, note) {
    return `<div class="lightbox-fallback"><span class="fallback-glyph">${esc(glyphOf(title || '作品'))}</span><span>${esc(note || '作品图片暂时无法加载')}</span></div>`;
  }

  function lightboxStep(delta) {
    const lb = store.lightbox;
    if (!lb || !lb.items || !lb.items.length) return;
    const next = Math.max(0, Math.min(lb.items.length - 1, lb.index + Number(delta || 0)));
    if (next === lb.index) return;
    lb.index = next;
    renderLightbox();
    const close = document.querySelector('#lightboxRoot .lightbox-close');
    if (close) { try { close.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function renderLightbox() {
    const root = document.getElementById('lightboxRoot');
    if (!root) return;
    const lb = store.lightbox;
    if (!lb || !lb.items || !lb.items.length) { root.innerHTML = ''; syncBodyLock(); return; }
    const total = lb.items.length;
    const idx = Math.max(0, Math.min(total - 1, lb.index));
    const item = lb.items[idx] || {};
    const w = item.work || {};
    const a = item.artist || {};
    const title = w.title || '未命名作品';
    const artistName = a.name || item.artistName || '未知画师';
    const artistId = a.id || item.artistId || '';
    const imageSrc = w.image ? imgUrl(w.image) : '';
    const href = safeHref(w.url);
    const sourceName = a.platform_label || platformLabel(a.platform || '');
    const main = mainTagOf(a);
    const likes = Number(w.likes) || 0;
    const figure = `<figure class="lightbox-figure${imageSrc ? '' : ' is-broken'}">
      ${imageSrc ? `<img class="lightbox-img" src="${attr(imageSrc)}" alt="${attr(title)} · ${attr(artistName)}" decoding="async" data-lightbox-img>` : ''}
      ${lightboxFallbackHTML(title, imageSrc ? '作品图片暂时无法加载' : '这件作品没有可展示的图片')}
    </figure>`;
    const artistLine = `<span class="lightbox-artist">${avatarHTML(a, 'avatar avatar-mini')}<strong>${esc(artistName)}</strong><span class="lb-sep">·</span><span>${esc(sourceName || '画师档案')}</span></span>`;
    const links = [];
    if (href) links.push(`<a class="lightbox-link is-primary" href="${attr(href)}" target="_blank" rel="noopener noreferrer" data-action="lightbox-source-link"><span>查看原帖</span>${icon('arrow-up-right', 'icon-sm')}</a>`);
    else links.push(`<span class="lightbox-link is-disabled"><span>暂无原帖链接</span>${icon('link', 'icon-sm')}</span>`);
    links.push(`<button type="button" class="lightbox-link is-primary" data-action="lightbox-open-artist" data-artist-id="${attr(artistId)}"><span>打开画师档案</span>${icon('user', 'icon-sm')}</button>`);
    links.push(`<button type="button" class="lightbox-link" data-action="close-lightbox"><span>关闭灯箱</span>${icon('x', 'icon-sm')}</button>`);
    root.innerHTML = `<div class="lightbox" role="dialog" aria-modal="true" aria-label="作品灯箱 · ${attr(title)}" data-lightbox-scope="${attr(lb.scope || 'home')}">
      <div class="lightbox-top">
        <div class="lightbox-counter"><span class="lb-kicker">作品灯箱</span><span>${pad2(idx + 1)} / ${pad2(total)}</span><span class="lb-counter-artist">${esc(artistName)}</span></div>
        <button type="button" class="lightbox-close" data-action="close-lightbox" aria-label="关闭作品灯箱" title="关闭（Esc）">${icon('x', 'icon-md')}</button>
      </div>
      <div class="lightbox-body">
        <div class="lightbox-stage" data-lightbox-stage>
          <button type="button" class="lightbox-nav prev" data-action="lightbox-prev" aria-label="上一件作品" title="上一件（←）"${idx <= 0 ? ' disabled' : ''}>${icon('chevron-left', 'icon-md')}</button>
          ${figure}
          <button type="button" class="lightbox-nav next" data-action="lightbox-next" aria-label="下一件作品" title="下一件（→）"${idx >= total - 1 ? ' disabled' : ''}>${icon('chevron-right', 'icon-md')}</button>
        </div>
        <aside class="lightbox-side">
          <span class="lightbox-kicker">${esc(main)} · ${esc(sourceName || '作品档案')}</span>
          <h2 class="lightbox-title" id="lightboxTitle">${esc(title)}</h2>
          ${artistLine}
          <div class="lightbox-stats">
            <span class="lightbox-stat">${icon('heart', 'icon-xs')} ${isMasked(a) ? '—' : fmtCount(likes) + ' 获赞'}</span>
            <span class="lightbox-stat">${icon('image', 'icon-xs')} 第 ${idx + 1} / ${total} 件 ${lb.scope === 'drawer' ? '代表作' : '作品'}</span>
          </div>
          <div class="lightbox-divider"></div>
          <div class="lightbox-links">${links.join('')}</div>
          <p class="lightbox-note"><kbd>←</kbd> <kbd>→</kbd> 翻阅作品 · <kbd>Esc</kbd> 关闭灯箱</p>
        </aside>
      </div>
    </div>`;
    syncBodyLock();
  }

  function openLightboxWithItems(items, index, scope, extra) {
    if (!items || !items.length) { showToast('暂时没有可展示的作品图片', 'info'); return; }
    const active = document.activeElement;
    const i = Math.max(0, Math.min(items.length - 1, Number(index) || 0));
    store.lightbox = Object.assign({ scope: scope || 'home', items: items, index: i, lastFocus: active }, extra || {});
    renderLightbox();
    const close = document.querySelector('#lightboxRoot .lightbox-close');
    if (close) { try { close.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function closeLightboxNow() {
    const prev = store.lightbox;
    if (!prev) return;
    store.lightbox = null;
    renderLightbox();
    syncBodyLock();
    const f = prev.lastFocus;
    if (f && document.contains(f)) { try { f.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function openHomeLightbox(uid) {
    const pool = topLikedWorks(6);
    let idx = pool.findIndex(function (g) { return g.uid === uid; });
    let items = pool.map(function (g) { return { work: g.work, artist: g.artist, uid: g.uid }; });
    if (idx < 0) {
      const all = allWorks();
      idx = all.findIndex(function (g) { return g.uid === uid; });
      items = all.map(function (g) { return { work: g.work, artist: g.artist, uid: g.uid }; });
    }
    openLightboxWithItems(items, idx, 'home');
  }

  function openDrawerLightbox(artistId, index) {
    const drawerArtist = store.drawer && String(store.drawer.artistId) === String(artistId) ? drawerCurArtist() : null;
    const a = drawerArtist || store.artistMap[String(artistId)] || null;
    if (!a) { showToast('未能找到这位画师的作品', 'error'); return; }
    const works = worksOf(a);
    const items = works.map(function (w) { return { work: w, artist: a }; });
    openLightboxWithItems(items, index, 'drawer', { artistId: String(artistId) });
  }

  function lightboxOpenArtist(artistId) {
    const lb = store.lightbox;
    const id = String(artistId || (lb && lb.items[lb.index] && lb.items[lb.index].artist && lb.items[lb.index].artist.id) || '');
    const fromDrawer = lb && lb.scope === 'drawer';
    closeLightboxNow();
    if (!id) return;
    if (fromDrawer && store.drawer && String(store.drawer.artistId) === id) return;
    if (store.drawer && String(store.drawer.artistId) !== id) closeArtistDrawerNow();
    openArtistDrawer(id);
  }

  /* ======================================================================
     导入 / 确认弹窗
  ====================================================================== */
  function importModalHTML(m) {
    if (m.result) {
      const art = m.result.artist || {};
      const works = worksOf(art);
      const eagle = m.result.eagle || {};
      const synced = eagle.synced === true || eagle.ok === true || eagle.status === 'ok';
      const eagleMsg = eagle.message || (synced ? '已同步到 Eagle' : 'Eagle 同步尚未完成，可稍后在 Eagle 页手动同步');
      return `<button type="button" class="modal-close" data-action="close-modal" aria-label="关闭导入结果" title="关闭">${icon('x', 'icon-md')}</button>
        <span class="modal-icon tone-ok">${icon('check-circle', 'icon-lg')}</span>
        <h2 class="modal-title" id="modalTitle">画师已成功导入</h2>
        <p class="modal-text">${esc(m.result.message || '新画师档案已写入本地馆藏，并已更新筛选分类与馆藏档案。')}</p>
        <div class="import-result-card">
          ${avatarHTML(art, 'avatar avatar-lg')}
          <div class="ir-copy">
            <div class="ir-name">${esc(art.name || '未命名画师')}</div>
            <div class="ir-badges"><span class="platform-tag">${esc(art.platform_label || platformLabel(art.platform || ''))}</span><span class="badge badge-cat">${esc(mainTagOf(art))}</span><span class="ir-count">${fmtInt(works.length)} 张代表作</span></div>
            <div class="ir-sub">${icon('eagle', 'icon-xs')} ${esc(eagleMsg)}</div>
          </div>
        </div>
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" data-action="import-another">${icon('user-plus', 'icon-sm')}<span>继续导入</span></button>
          <button type="button" class="btn btn-primary" data-action="import-open-artist" data-id="${attr(art.id || '')}">${icon('user', 'icon-sm')}<span>打开画师档案</span></button>
          <button type="button" class="btn btn-ghost" data-action="close-modal">完成</button>
        </div>`;
    }
    const busy = !!m.submitting;
    const existingId = m.existingId || '';
    return `<button type="button" class="modal-close" data-action="close-modal" aria-label="关闭导入弹窗" title="关闭"${busy ? ' disabled' : ''}>${icon('x', 'icon-md')}</button>
      <span class="modal-icon">${icon('user-plus', 'icon-lg')}</span>
      <h2 class="modal-title" id="modalTitle">导入一位新画师</h2>
      <p class="modal-text">粘贴画师主页链接，服务端会验证并抓取主页与代表作，写入真实馆藏档案；导入成功后会自动尝试同步到 Eagle。</p>
      <form id="importForm" data-form="import" novalidate autocomplete="off">
        <label class="modal-field-label" for="importUrl">画师主页链接 <em>必填</em></label>
        <div class="import-input-row">
          <input id="importUrl" class="input modal-input" type="url" inputmode="url" value="${attr(m.url || '')}" placeholder="https://…" autocomplete="off" spellcheck="false" data-import-field="url" aria-label="画师主页链接" aria-invalid="${m.error ? 'true' : 'false'}"${busy ? ' disabled' : ''}>
          <button type="submit" id="importSubmitBtn" class="btn btn-primary"${busy ? ' disabled' : ''}>${busy ? `<span class="spinner spinner-sm"></span><span>抓取中…</span>` : icon('sparkles', 'icon-sm') + '<span>开始导入</span>'}</button>
        </div>
        <div id="importError" class="modal-error${m.error ? '' : ' is-hidden'}" role="alert">${icon('alert-triangle', 'icon-sm')}<span>${esc(m.error || '')}</span></div>
        ${existingId ? `<button type="button" class="btn btn-ghost btn-sm import-existing-btn" data-action="import-open-existing" data-id="${attr(existingId)}">${icon('user', 'icon-sm')}<span>打开已存在的画师档案</span></button>` : ''}
        <p class="modal-hint">${icon('info', 'icon-xs')} 支持 Pixiv 用户主页（<code>pixiv.net/users/…</code>）与 Twitter/X 主页（<code>x.com/用户名</code>）；重复导入已有画师时会提示并给出原档案入口。抓取过程可能需要十几秒，请耐心等待。</p>
      </form>
      <div class="modal-actions">
        <button type="button" class="btn btn-ghost" data-action="close-modal"${busy ? ' disabled' : ''}>取消</button>
      </div>`;
  }

  function confirmModalHTML(m) {
    const danger = m.tone === 'danger';
    return `<button type="button" class="modal-close" data-action="modal-cancel" aria-label="关闭确认弹窗" title="关闭">${icon('x', 'icon-md')}</button>
      <span class="modal-icon ${danger ? 'tone-danger' : ''}">${icon(danger ? 'alert-triangle' : 'info', 'icon-lg')}</span>
      <h2 class="modal-title" id="modalTitle">${esc(m.title || '请确认操作')}</h2>
      <p class="modal-text">${esc(m.text || '')}</p>
      <div class="modal-actions">
        <button type="button" class="btn btn-ghost" data-action="modal-cancel">${esc(m.cancelLabel || '取消')}</button>
        <button type="button" class="btn ${danger ? 'btn-terracotta' : 'btn-primary'}" data-action="modal-confirm">${esc(m.confirmLabel || '确认')}</button>
      </div>`;
  }

  function renderModal() {
    const root = document.getElementById('modalRoot');
    if (!root) return;
    const m = store.modal;
    if (!m) { root.innerHTML = ''; syncBodyLock(); return; }
    const inner = m.type === 'import' ? importModalHTML(m) : (m.type === 'eagle-folder' ? eagleFolderModalHTML(m) : confirmModalHTML(m));
    root.innerHTML = `<div class="modal-layer" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
      <div class="modal-scrim" data-action="close-modal" aria-hidden="true"></div>
      <div class="modal" role="document">${inner}</div>
    </div>`;
    syncBodyLock();
  }

  function closeModal() {
    const m = store.modal;
    if (!m) return;
    if (m.type === 'import' && m.submitting) { showToast('正在抓取画师主页，请稍候完成…', 'info'); return; }
    if (m.type === 'eagle-folder' && m.saving) { showToast('正在关联 Eagle 文件夹，请稍候…', 'info'); return; }
    store.modal = null;
    renderModal();
    const f = m.lastFocus;
    if (f && document.contains(f)) { try { f.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function modalCancel() {
    closeModal();
  }

  function modalConfirm() {
    const m = store.modal;
    if (!m || m.type !== 'confirm' || m.submitting) return;
    const cb = m.onConfirm;
    m.submitting = true;
    store.modal = null;
    renderModal();
    if (typeof cb === 'function') {
      try { cb(); } catch (e) { showToast(e && e.message ? e.message : '操作失败', 'error'); }
    }
  }

  function openConfirmModal(opts) {
    const o = opts || {};
    const active = document.activeElement;
    store.modal = {
      type: 'confirm',
      title: o.title || '请确认操作',
      text: o.text || '',
      confirmLabel: o.confirmLabel || '确认',
      cancelLabel: o.cancelLabel || '取消',
      tone: o.tone || '',
      onConfirm: o.onConfirm,
      submitting: false,
      lastFocus: active
    };
    renderModal();
    const cancelBtn = document.querySelector('#modalRoot [data-action="modal-cancel"].btn');
    if (cancelBtn) { try { cancelBtn.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function openImportModal() {
    const active = document.activeElement;
    store.modal = { type: 'import', url: '', submitting: false, error: '', existingId: '', result: null, lastFocus: active };
    renderModal();
    const input = document.getElementById('importUrl');
    if (input) { try { input.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  /* ======================================================================
     Eagle 文件夹关联：同一弹窗供抽屉与 Eagle 页使用
  ====================================================================== */
  function normalizeEagleFolder(f, depthFallback) {
    const o = (f && typeof f === 'object') ? f : {};
    const id = o.id == null ? '' : String(o.id);
    const name = o.name == null ? id : String(o.name);
    const path = o.path == null ? name : String(o.path);
    const linkedId = o.linked_artist_id != null ? String(o.linked_artist_id) : (o.artist_id != null ? String(o.artist_id) : '');
    const linkedName = o.linked_artist_name != null ? String(o.linked_artist_name) : '';
    return Object.assign({}, o, {
      id: id,
      name: name,
      path: path,
      parent_id: o.parent_id == null ? '' : String(o.parent_id),
      depth: Number.isFinite(Number(o.depth)) ? Number(o.depth) : (Number(depthFallback) || 0),
      item_count: Number(o.item_count != null ? o.item_count : (o.count != null ? o.count : 0)) || 0,
      descendant_count: Number(o.descendant_count != null ? o.descendant_count : (o.item_count != null ? o.item_count : 0)) || 0,
      in_root: !!o.in_root,
      linked_artist_id: linkedId,
      linked_artist_name: linkedName
    });
  }
  function ensureEagleFolders(force) {
    const cur = store.eagleFolders || (store.eagleFolders = { loaded: false, loading: false, folders: [] });
    if (cur.loading && cur.promise) return cur.promise;
    if (cur.loaded && !force) return Promise.resolve(cur);
    cur.loading = true;
    cur.error = '';
    const p = api('/api/eagle/folders').then(function (res) {
      const d = (res && res.data && typeof res.data === 'object') ? Object.assign({}, res, res.data) : (res || {});
      let folders = asArray(d.folders).map(function (f) { return normalizeEagleFolder(f, (d.folders || []).indexOf(f) >= 0 ? 0 : 0); });
      const rootId = d.root_folder_id != null ? String(d.root_folder_id) : '';
      if (rootId) {
        folders.forEach(function (f) {
          if (f.id === rootId) f.is_root = true;
          if (String(f.parent_id || '') === rootId) f.in_root = true;
        });
      }
      const rootFound = folders.find(function (f) { return !!f.is_root || (!!rootId && String(f.id) === rootId); });
      cur.available = d.available !== false;
      cur.message = d.message || (cur.available ? '' : 'Eagle 暂不可用');
      cur.rootFolderId = rootId;
      cur.rootName = d.root_name || (rootFound && rootFound.name) || '画师收集器';
      cur.rootExists = d.root_exists != null ? !!d.root_exists : !!rootFound;
      cur.folders = folders;
      cur.total = Number.isFinite(Number(d.total)) ? Number(d.total) : folders.length;
      cur.linkedCount = Number.isFinite(Number(d.linked_count)) ? Number(d.linked_count) : folders.filter(function (f) { return !!f.linked_artist_id; }).length;
      cur.loaded = true;
      cur.loading = false;
      cur.loadedAt = Date.now();
      cur.error = '';
      cur.promise = null;
      return cur;
    }, function (err) {
      cur.loading = false;
      cur.loaded = false;
      cur.promise = null;
      cur.error = eagleFolderErrorText(err);
      if (cur.folders && cur.folders.length) cur.stale = true;
      throw err;
    });
    cur.promise = p;
    return p;
  }
  function eagleFolderErrorText(err) {
    const code = err && err.code ? String(err.code) : '';
    if (err && Number(err.status) === 404 && (code === 'not_found' || code === 'http_404' || !code || /not found|不存在/i.test(String(err.message || '')))) {
      const msg = String(err.message || '');
      if (!/文件夹不存在/.test(msg) || /接口|API|404/i.test(msg)) return '此功能需要重启软件后可用（当前运行的服务尚未包含 Eagle 关联接口）。';
    }
    if (err && Number(err.status) === 0) return '无法连接本地服务，请确认画师收集器正在运行后重试。';
    return (err && err.message) || 'Eagle 文件夹操作失败，请稍后重试。';
  }
  function eagleArtistById(id) {
    const aid = String(id == null ? '' : id);
    if (!aid) return null;
    if (store.drawer && String(store.drawer.artistId) === aid) {
      const cur = drawerCurArtist();
      if (cur && String(cur.id) === aid) return cur;
    }
    if (store.artistMap && store.artistMap[aid]) return store.artistMap[aid];
    const items = asArray(store.catalog && store.catalog.items);
    for (let i = 0; i < items.length; i++) {
      if (items[i] && String(items[i].id) === aid) return items[i];
    }
    return null;
  }
  function eagleFolderModalCountText(m) {
    const ef = store.eagleFolders || {};
    const folders = asArray(ef.folders);
    const q = String(m && m.search || '').trim();
    if (m && m.loading && !folders.length) return '读取中…';
    if (!q) return `共 ${fmtInt(folders.length)} 个文件夹`;
    return `匹配 ${fmtInt(eagleFolderModalFiltered(m).length)} / ${fmtInt(folders.length)} 个`;
  }
  function eagleFolderModalFiltered(m) {
    const ef = store.eagleFolders || {};
    const list = asArray(ef.folders).slice();
    const q = String(m && m.search || '').trim().toLowerCase();
    if (!q) return list;
    const terms = q.split(/\s+/).filter(Boolean);
    return list.filter(function (f) {
      const hay = [f.name, f.path, f.id, f.linked_artist_name, f.linked_artist_id].filter(Boolean).join(' ').toLowerCase();
      return terms.every(function (t) { return hay.indexOf(t) >= 0; });
    });
  }
  function eagleFolderModalListHTML(m) {
    const ef = store.eagleFolders || {};
    const folders = asArray(ef.folders);
    const aid = String(m.artistId || '');
    if (m.loading && !folders.length) {
      return `<div class="eagle-pick-state"><span class="spinner"></span><span>正在读取 Eagle 文件夹…</span></div>`;
    }
    if (m.error && !folders.length) {
      return `<div class="eagle-pick-state is-error">${icon('alert-triangle', 'icon-md')}<b>无法读取 Eagle 文件夹</b><p>${esc(m.error)}</p><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="eagle-folder-reload">${icon('refresh', 'icon-sm')}<span>重新读取</span></button></div>`;
    }
    if (!folders.length) {
      return `<div class="eagle-pick-state"><span class="empty-icon">${icon('folder-open', 'icon-md')}</span><b>${ef.available === false ? 'Eagle 暂不可用' : '还没有可关联的 Eagle 文件夹'}</b><p>${esc(ef.message || (ef.available === false ? '请确认 Eagle 应用正在运行后重试；本功能不会移动或删除 Eagle 中的任何文件夹。' : '请先在 Eagle 中创建文件夹。'))}</p></div>`;
    }
    const list = eagleFolderModalFiltered(m);
    if (!list.length) {
      return `<div class="eagle-pick-state"><span class="empty-icon">${icon('search', 'icon-md')}</span><b>没有找到匹配的文件夹</b><p>换一个关键词（可搜索文件夹名称、路径或已绑画师），或清空搜索查看全部 ${fmtInt(folders.length)} 个文件夹。</p><button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="eagle-folder-modal-clear-search">${icon('x', 'icon-sm')}<span>清空搜索</span></button></div>`;
    }
    const rootId = String(ef.rootFolderId || '');
    return list.map(function (f) {
      const fid = String(f.id || '');
      const otherId = String(f.linked_artist_id || '');
      const other = !!otherId && otherId !== aid;
      const selected = !!m.selectedFolderId && String(m.selectedFolderId) === fid;
      const mine = !!otherId && otherId === aid;
      const badges = [];
      if (rootId && fid === rootId) badges.push('<span class="epick-badge is-root">根目录</span>');
      if (f.in_root) badges.push('<span class="epick-badge">根目录内</span>');
      if (other) badges.push(`<span class="epick-badge is-linked">${icon('lock', 'icon-xs')} 已绑：${esc(f.linked_artist_name || otherId)}</span>`);
      else if (mine) badges.push('<span class="epick-badge is-mine">当前画师已绑</span>');
      const title = (f.path || f.name || fid) + (other ? ('（已关联画师：' + (f.linked_artist_name || otherId) + '）') : '');
      return `<button type="button" class="epick-row${selected ? ' is-selected' : ''}${other ? ' is-disabled' : ''}" data-action="eagle-folder-choose" data-folder-id="${attr(fid)}" role="option" aria-selected="${selected ? 'true' : 'false'}"${other ? ' disabled aria-disabled="true"' : ''} title="${attr(title)}">
        <span class="epick-radio" aria-hidden="true"><span></span></span>
        <span class="epick-main"><span class="epick-name">${icon('folder-open', 'icon-sm')}<b>${esc(f.name || fid)}</b></span><span class="epick-path">${esc(f.path && f.path !== f.name ? f.path : fid)}</span></span>
        <span class="epick-side"><span class="epick-count">${fmtInt(f.item_count != null ? f.item_count : 0)} 件${f.descendant_count && f.descendant_count !== f.item_count ? ` · 含子文件夹 ${fmtInt(f.descendant_count)}` : ''}</span><span class="epick-badges">${badges.join('')}</span></span>
      </button>`;
    }).join('');
  }
  function eagleFolderModalHTML(m) {
    const ef = store.eagleFolders || {};
    const aid = String(m.artistId || '');
    const a = aid ? eagleArtistById(aid) : null;
    const artistName = a ? (a.name || aid) : '';
    const linked = a ? eagleLinkedFolder(a) : null;
    const folders = asArray(ef.folders);
    const selectedFolder = m.selectedFolderId ? (folders.find(function (f) { return String(f.id) === String(m.selectedFolderId); }) || null) : null;
    const currentId = linked ? String(linked.id || '') : '';
    // 当前关联可能指向 Eagle 中已删除 / 不存在的旧文件夹（历史 state 残留）：
    // 此时实时列表里找不到该 folder_id，必须禁用确认，避免提交一个必然 404 的 folder_id。
    const sameAsCurrent = !!(selectedFolder && currentId && String(selectedFolder.id) === currentId);
    const listReady = ef.available !== false && !m.error && !m.loading && !!ef.loaded;
    const staleCurrent = !!(currentId && m.selectedFolderId && String(m.selectedFolderId) === currentId && !selectedFolder);
    const listUnavailable = ef.available === false || (!!m.error && !folders.length);
    const canConfirm = !!aid && !!m.selectedFolderId && !!selectedFolder && !sameAsCurrent && !staleCurrent && !m.saving && !m.loading && ef.available !== false && folders.length > 0;
    const artistOptions = asArray(store.catalog && store.catalog.items).slice().sort(function (x, y) {
      return String(x.name || '').localeCompare(String(y.name || ''), 'zh-CN');
    }).map(function (x) {
      const xl = eagleLinkedFolder(x);
      return `<option value="${attr(x.id)}"${String(x.id) === aid ? ' selected' : ''}>${esc(x.name || x.id)}${xl ? '（已关联：' + esc(xl.name || xl.id) + '）' : ''}</option>`;
    }).join('');
    const searchVal = String(m.search || '');
    const errText = m.error || '';
    return `<div class="modal-head eagle-modal-head" data-testid="eagle-folder-modal">
      <div class="eagle-modal-heading">
        <span class="eagle-modal-eyebrow">${icon('eagle', 'icon-sm')} EAGLE 文件夹关联</span>
        <h2 id="modalTitle">${linked ? '更换 Eagle 文件夹' : '关联 Eagle 文件夹'}</h2>
        <p class="eagle-modal-sub">为画师选择已有的 Eagle 文件夹。只建立本地关联，不会移动、重命名或删除 Eagle 中的任何内容；同一文件夹只能关联一位画师。</p>
      </div>
      <button type="button" class="modal-close icon-btn" data-action="close-modal" aria-label="关闭 Eagle 文件夹关联弹窗" title="关闭（Esc）">${icon('x', 'icon-md')}</button>
    </div>
    <div class="eagle-modal-body">
      <div class="eagle-modal-artist">
        ${aid
          ? `<span class="eagle-modal-artist-label">画师</span><b class="eagle-modal-artist-name">${esc(artistName || aid)}</b>${linked ? `<span class="eagle-modal-current">${icon('folder-open', 'icon-xs')}<span>当前：${esc(linked.name || linked.path || linked.id)}</span></span>` : `<span class="eagle-modal-current is-none">${icon('info', 'icon-xs')}<span>尚未关联 Eagle 文件夹</span></span>`}`
          : `<label class="eagle-modal-artist-label" for="eagleFolderArtistSelect">选择画师</label><select id="eagleFolderArtistSelect" class="input eagle-modal-artist-select" data-eagle-artist-select aria-label="选择要关联 Eagle 文件夹的画师"><option value="">请选择画师…</option>${artistOptions}</select>${linked ? `<span class="eagle-modal-current">${icon('folder-open', 'icon-xs')}<span>当前：${esc(linked.name || linked.path || linked.id)}</span></span>` : ''}`}
      </div>
      ${errText ? `<div class="inline-warning eagle-modal-error" role="alert" data-testid="eagle-folder-modal-error">${icon('alert-triangle', 'icon-sm')}<span>${esc(errText)}</span></div>` : ''}
      <div class="eagle-modal-toolbar">
        <div class="eg-search eagle-modal-search"><span class="eg-search-icon">${icon('search', 'icon-sm')}</span><label class="sr-only" for="eagleFolderModalSearch">搜索 Eagle 文件夹</label><input id="eagleFolderModalSearch" class="input eg-search-input" type="search" placeholder="搜索文件夹名称、路径或已绑画师…" value="${attr(searchVal)}" autocomplete="off" spellcheck="false" data-filter="eagle-folder-modal-search" data-testid="eagle-folder-modal-search"><button type="button" class="eg-search-clear${searchVal ? '' : ' is-hidden'}" id="eagleFolderModalSearchClear" data-action="eagle-folder-modal-clear-search" aria-label="清空 Eagle 文件夹搜索">${icon('x', 'icon-sm')}</button></div>
        <span class="eagle-modal-count" id="eagleFolderModalCount" aria-live="polite">${esc(eagleFolderModalCountText(m))}</span>
      </div>
      ${(ef.rootExists === false && listReady && folders.length > 0) ? `<p class="eagle-modal-rootnote">${icon('info', 'icon-xs')}<span>当前 Eagle 中没有名为「${esc(ef.rootName || '画师收集器')}」的根文件夹，仍可关联任意已有文件夹。</span></p>` : ''}
      <div class="eagle-pick-list" id="eagleFolderModalList" role="listbox" aria-label="Eagle 文件夹">${eagleFolderModalListHTML(m)}</div>
      <div class="eagle-modal-foot">
        <div class="eagle-modal-foot-copy">
          ${(staleCurrent && listReady)
            ? `<span class="eagle-modal-same eagle-modal-stale" role="alert" data-testid="eagle-modal-stale">${icon('alert-triangle', 'icon-xs')}<span>当前关联的文件夹已不在 Eagle 中，请选择新的文件夹或解除关联</span></span>`
            : (listUnavailable && linked ? `<span class="eagle-modal-same" data-testid="eagle-modal-unavailable-note">${icon('info', 'icon-xs')}<span>暂时无法读取 Eagle 文件夹，当前关联保持不变；可稍后重新读取或解除关联</span></span>`
              : (m.selectedFolderId ? `<span class="eagle-modal-picked">${icon(selectedFolder ? 'folder-open' : 'check-circle', 'icon-xs')}<span>已选择：<b>${esc(selectedFolder ? (selectedFolder.path || selectedFolder.name || selectedFolder.id) : m.selectedFolderId)}</b></span></span>` : `<span class="eagle-modal-hint">${aid ? '已关联的文件夹未出现在当前列表中，可选择新文件夹或解除关联' : '请先选择画师与文件夹'}</span>`))}
          ${(!m.saving && sameAsCurrent) ? `<span class="eagle-modal-same">与该画师当前关联相同</span>` : ''}
        </div>
        <div class="eagle-modal-foot-actions">
          ${linked ? `<button type="button" class="hm-btn hm-btn-ghost hm-btn-sm btn-danger-ghost" data-action="eagle-folder-unlink" data-artist-id="${attr(aid)}" data-testid="eagle-modal-unlink"${m.saving ? ' disabled' : ''}>${icon('x', 'icon-sm')}<span>解除关联</span></button>` : ''}
          <button type="button" class="hm-btn hm-btn-ghost hm-btn-sm" data-action="modal-cancel"${m.saving ? ' disabled' : ''}>取消</button>
          <button type="button" class="hm-btn hm-btn-primary hm-btn-sm" data-action="eagle-folder-confirm" data-testid="eagle-folder-modal-confirm"${canConfirm ? '' : ' disabled'}>${m.saving ? `<span class="spinner spinner-sm"></span><span>关联中…</span>` : icon('check', 'icon-sm') + `<span>${linked ? '更换为该文件夹' : '确认关联'}</span>`}</button>
        </div>
      </div>
    </div>`;
  }
  function focusEagleFolderModal() {
    const search = document.getElementById('eagleFolderModalSearch');
    if (search) { try { search.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }
  function updateEagleFolderModalListOnly() {
    const m = store.modal;
    if (!m || m.type !== 'eagle-folder') return;
    const list = document.getElementById('eagleFolderModalList');
    if (list) list.innerHTML = eagleFolderModalListHTML(m);
    const count = document.getElementById('eagleFolderModalCount');
    if (count) count.textContent = eagleFolderModalCountText(m);
    const clear = document.getElementById('eagleFolderModalSearchClear');
    if (clear) clear.classList.toggle('is-hidden', !String(m.search || '').trim());
  }
  function refreshEagleFolderModalAfterLoad(ef) {
    const m = store.modal;
    if (!m || m.type !== 'eagle-folder') return;
    const hadList = !m.loading;
    m.loading = false;
    if (ef && ef.error && !hadList) m.error = ef.error;
    if (hasFocusInEagleModalSearch()) {
      updateEagleFolderModalListOnly();
      const errBox = document.querySelector('#modalRoot .eagle-modal-error');
      if (m.error && !errBox && ef && ef.error) {
        const warn = document.getElementById('eagleModalInlineError');
        if (warn) warn.innerHTML = ef.error;
      }
    } else {
      renderModal();
      if (!hadList) focusEagleFolderModal();
    }
  }
  function hasFocusInEagleModalSearch() {
    const ae = document.activeElement;
    return !!(ae && ae.id === 'eagleFolderModalSearch');
  }
  function openEagleFolderModal(artistId) {
    let aid = String(artistId == null ? '' : artistId);
    let a = aid ? eagleArtistById(aid) : null;
    if (!aid || !a) { aid = ''; a = null; }
    const linked = a ? eagleLinkedFolder(a) : null;
    const ef = store.eagleFolders || {};
    const cached = !!(ef.loaded && ef.folders && ef.folders.length);
    store.modal = {
      type: 'eagle-folder',
      artistId: aid,
      artistName: a ? (a.name || '') : '',
      folderId: linked ? String(linked.id || '') : '',
      selectedFolderId: linked ? String(linked.id || '') : '',
      search: '',
      loading: !cached,
      saving: false,
      error: '',
      lastFocus: document.activeElement
    };
    renderModal();
    if (cached) focusEagleFolderModal();
    ensureEagleFolders(true).then(function (ef2) {
      refreshEagleFolderModalAfterLoad(ef2);
      if (ef2 && ef2.available === false) showToast(ef2.message || 'Eagle 暂不可用，请先打开 Eagle 桌面应用后重试。', 'error');
    }, function (err) {
      const m = store.modal;
      if (!m || m.type !== 'eagle-folder') return;
      const hadList = !m.loading;
      m.loading = false;
      m.error = eagleFolderErrorText(err);
      if (hasFocusInEagleModalSearch()) updateEagleFolderModalListOnly();
      else { renderModal(); if (!hadList) focusEagleFolderModal(); }
      showToast(m.error, 'error');
    });
  }
  function chooseEagleFolder(folderId) {
    const m = store.modal;
    if (!m || m.type !== 'eagle-folder' || m.saving) return;
    const fid = String(folderId || '');
    const f = asArray(store.eagleFolders && store.eagleFolders.folders).find(function (x) { return String(x.id) === fid; });
    if (!f) { showToast('该 Eagle 文件夹已不存在，请刷新列表后重试', 'error'); return; }
    if (f.linked_artist_id && String(f.linked_artist_id) !== String(m.artistId)) {
      showToast('该文件夹已关联「' + (f.linked_artist_name || f.linked_artist_id) + '」，请先解除后再关联。', 'error');
      return;
    }
    m.selectedFolderId = fid;
    m.error = '';
    renderModal();
    const okBtn = document.querySelector('#modalRoot [data-action="eagle-folder-confirm"]');
    if (okBtn && !okBtn.disabled) { try { okBtn.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }
  async function saveEagleFolderBinding() {
    const m = store.modal;
    if (!m || m.type !== 'eagle-folder' || m.saving) return;
    if (!m.artistId) { m.error = '请先选择要关联的画师。'; renderModal(); return; }
    if (!m.selectedFolderId) { m.error = '请选择一个 Eagle 文件夹。'; renderModal(); return; }
    const aid = String(m.artistId);
    const fid = String(m.selectedFolderId);
    m.saving = true;
    m.error = '';
    renderModal();
    store.eagleFolderBusy = true;
    try {
      const res = await api('/api/artists/' + encodeURIComponent(aid) + '/eagle-folder', { method: 'POST', body: { folder_id: fid } });
      const body = (res && res.data && typeof res.data === 'object') ? res.data : (res || {});
      const ef = store.eagleFolders || (store.eagleFolders = { loaded: true, folders: [] });
      const folders = asArray(ef.folders);
      const picked = folders.find(function (f) { return String(f.id) === fid; });
      const artistName = (body.artist && body.artist.name) || (picked && picked.linked_artist_name) || (eagleArtistById(aid) || {}).name || '';
      folders.forEach(function (f) {
        if (String(f.id) === fid) { f.linked_artist_id = aid; f.linked_artist_name = artistName; }
        else if (String(f.linked_artist_id || '') === aid) { f.linked_artist_id = ''; f.linked_artist_name = ''; }
      });
      ef.linkedCount = folders.filter(function (f) { return !!f.linked_artist_id; }).length;
      let updated = null;
      if (body.artist && typeof body.artist === 'object') {
        updated = normalizeArtist(Object.assign({}, body.artist, { eagle_folder_id: fid }));
        updateArtistInStore(updated);
      } else {
        const base = eagleArtistById(aid) || { id: aid };
        updated = normalizeArtist(Object.assign({}, base, { eagle_folder_id: fid }));
        updateArtistInStore(updated);
      }
      if (store.drawer && String(store.drawer.artistId) === aid) {
        store.drawer.artist = Object.assign({}, store.drawer.artist || {}, updated);
      }
      store.modal = null;
      renderModal();
      if (store.drawer) renderDrawerKeepScroll();
      showToast(body.message || '已关联 Eagle 文件夹', 'ok');
      refreshAfterEagleFolderChange();
    } catch (err) {
      const msg = eagleFolderErrorText(err);
      const mm = store.modal;
      if (mm && mm.type === 'eagle-folder') { mm.saving = false; mm.error = msg; renderModal(); }
      showToast(msg, 'error');
    } finally {
      store.eagleFolderBusy = false;
      if (store.drawer) renderDrawerKeepScroll();
    }
  }
  async function unlinkEagleFolder(artistId) {
    const aid = String(artistId || (store.modal && store.modal.artistId) || '');
    if (!aid) { showToast('缺少画师 ID，无法解除关联', 'error'); return; }
    if (store.eagleFolderBusy) return;
    const m = store.modal;
    store.eagleFolderBusy = true;
    if (m && m.type === 'eagle-folder') { m.saving = true; m.error = ''; renderModal(); }
    if (store.drawer) renderDrawerKeepScroll();
    try {
      const res = await api('/api/artists/' + encodeURIComponent(aid) + '/eagle-folder', { method: 'POST', body: { folder_id: null } });
      const body = (res && res.data && typeof res.data === 'object') ? res.data : (res || {});
      const ef = store.eagleFolders || {};
      asArray(ef.folders).forEach(function (f) {
        if (String(f.linked_artist_id || '') === aid) { f.linked_artist_id = ''; f.linked_artist_name = ''; }
      });
      let updated;
      if (body.artist && typeof body.artist === 'object') {
        updated = normalizeArtist(Object.assign({}, body.artist, { eagle_folder_id: '' }));
      } else {
        updated = normalizeArtist(Object.assign({}, eagleArtistById(aid) || { id: aid }, { eagle_folder_id: '' }));
      }
      updateArtistInStore(updated);
      if (store.drawer && String(store.drawer.artistId) === aid) {
        store.drawer.artist = Object.assign({}, store.drawer.artist || {}, updated);
      }
      const mm = store.modal;
      if (mm && mm.type === 'eagle-folder') {
        mm.saving = false;
        mm.folderId = '';
        mm.selectedFolderId = '';
        mm.error = '';
        renderModal();
      }
      showToast(body.message || '已解除 Eagle 文件夹关联', 'ok');
      refreshAfterEagleFolderChange();
    } catch (err) {
      const msg = eagleFolderErrorText(err);
      const mm = store.modal;
      if (mm && mm.type === 'eagle-folder') { mm.saving = false; mm.error = msg; renderModal(); }
      showToast(msg, 'error');
    } finally {
      store.eagleFolderBusy = false;
      if (store.drawer) renderDrawerKeepScroll();
    }
  }
  let eagleFolderRefreshTimer = null;
  function refreshAfterEagleFolderChange() {
    if (eagleFolderRefreshTimer) { clearTimeout(eagleFolderRefreshTimer); eagleFolderRefreshTimer = null; }
    ensureEagleFolders(true).catch(function () { /* 列表刷新失败不覆盖已成功结果 */ });
    if (store.route === 'eagle') {
      refreshStatuses(false).then(function () {
        if (store.route === 'eagle' && !store.modal) renderCurrentView();
      }, function () { /* noop */ });
    }
  }

  async function submitImport() {
    const m = store.modal;
    if (!m || m.type !== 'import' || m.submitting) return;
    const input = document.getElementById('importUrl');
    const url = String((input ? input.value : m.url) || '').trim();
    m.url = url;
    m.error = '';
    m.existingId = '';
    let validUrl = false;
    try {
      const parsed = new URL(url);
      validUrl = /^https?:$/.test(parsed.protocol) && !!parsed.hostname;
    } catch (e) { validUrl = false; }
    if (!url) {
      m.error = '请输入画师主页链接，例如 https://www.pixiv.net/users/123456';
      renderModal();
      const el = document.getElementById('importUrl'); if (el) el.focus();
      return;
    }
    if (!validUrl) {
      m.error = '链接格式不正确，请输入以 http:// 或 https:// 开头的完整画师主页链接。';
      renderModal();
      const el = document.getElementById('importUrl'); if (el) el.focus();
      return;
    }
    m.submitting = true;
    m.error = '';
    renderModal();
    try {
      const res = await api('/api/import', { method: 'POST', body: { url: url } });
      if (!store.modal || store.modal !== m) return;
      const art = normalizeArtist((res && res.artist) || {});
      if (art.id) updateArtistInStore(art);
      m.submitting = false;
      m.error = '';
      m.url = '';
      m.result = { artist: art, message: (res && res.message) || '画师已成功导入', eagle: (res && res.eagle) || null };
      renderModal();
      showToast(m.result.message, 'ok');
      await refreshCatalogAfterMutation(art.id);
      if (store.modal === m) renderModal();
    } catch (err) {
      if (!store.modal || store.modal !== m) return;
      m.submitting = false;
      const payload = err && err.payload ? err.payload : null;
      const code = err && err.code ? err.code : (payload && payload.error) || '';
      m.error = (payload && payload.message) || (err && err.message) || '导入失败，请稍后重试';
      if (code === 'already_exists') {
        m.existingId = String((payload && (payload.artist_id || (payload.artist && payload.artist.id))) || '');
      }
      renderModal();
      const el = document.getElementById('importUrl');
      if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
      showToast(m.error, 'error');
    }
  }

  function importAnother() {
    const m = store.modal;
    if (!m || m.type !== 'import') return;
    m.result = null;
    m.url = '';
    m.submitting = false;
    m.error = '';
    m.existingId = '';
    renderModal();
    const el = document.getElementById('importUrl');
    if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  function importOpenArtist(artistId) {
    const id = String(artistId || '');
    closeModal();
    if (id) openArtistDrawer(id);
  }

  /* ======================================================================
     Toast 与复制
  ====================================================================== */
  function showToast(message, type) {
    const root = document.getElementById('toastRoot');
    if (!root) return;
    const kind = type === 'error' ? 'error' : (type === 'ok' ? 'ok' : 'info');
    const node = document.createElement('div');
    node.className = 'toast toast-' + kind;
    node.setAttribute('data-testid', 'toast');
    node.setAttribute('data-toast-kind', kind);
    node.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    node.innerHTML = icon(kind === 'error' ? 'alert-triangle' : (kind === 'ok' ? 'check-circle' : 'info'), 'icon-sm') + '<span>' + esc(message || '') + '</span>';
    root.appendChild(node);
    while (root.children.length > 4) root.removeChild(root.firstElementChild);
    const ttl = kind === 'error' ? 5600 : 3600;
    setTimeout(function () {
      if (!node.parentNode) return;
      node.classList.add('is-out');
      setTimeout(function () { if (node.parentNode) node.parentNode.removeChild(node); }, 320);
    }, ttl);
  }

  async function copyTextValue(text, okMessage) {
    const value = String(text == null ? '' : text);
    if (!value) { showToast('没有可复制的内容', 'info'); return false; }
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
        ok = true;
      }
    } catch (e) { ok = false; }
    if (!ok) {
      try {
        const ta = document.createElement('textarea');
        ta.value = value;
        ta.setAttribute('readonly', 'readonly');
        ta.style.position = 'fixed'; ta.style.left = '-9999px'; ta.style.top = '0';
        document.body.appendChild(ta);
        ta.focus(); ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch (e2) { ok = false; }
    }
    if (ok) showToast(okMessage || ('已复制：' + (value.length > 48 ? value.slice(0, 45) + '…' : value)), 'ok');
    else showToast('复制失败，请手动选中文本复制', 'error');
    return ok;
  }

  function handleCopyAction(action, btn) {
    if (!btn) return;
    if (action === 'copy-text') { copyTextValue(btn.getAttribute('data-copy') || ''); return; }
    if (action === 'copy-eagle-root') {
      const state = eagleStateData() || {};
      copyTextValue(state.root_folder_id || '', '已复制 Eagle 根文件夹 ID');
      return;
    }
    if (action === 'copy-sync-log') { copyTextValue(syncLogTailOf(getSyncInfo()), '已复制同步日志'); return; }
    if (action === 'copy-eagle-log') {
      const e = store.eagle || {};
      copyTextValue(e.log_tail || (store.sync && store.sync.log_tail) || '', '已复制 Eagle 同步日志');
      return;
    }
  }

  /* ======================================================================
     Part 3.5：爬虫列表、完整作品、快捷删除
  ====================================================================== */

  function crawlerSafeModeNow() {
    if (store.crawler && store.crawler.data && typeof store.crawler.data.safe_mode === 'boolean') return !!store.crawler.data.safe_mode;
    if (store.settings && typeof store.settings.safe_mode === 'boolean') return !!store.settings.safe_mode;
    return true;
  }

  function normalizeEagleRuntime(raw) {
    const e = (raw && typeof raw === 'object') ? raw : {};
    return { running: !!e.running, triggered: !!e.triggered, message: e.message != null ? String(e.message) : '' };
  }

  function normalizeCrawlerIndex(res) {
    const r = (res && typeof res === 'object') ? res : {};
    return {
      running: !!r.running,
      current: (r.current && typeof r.current === 'object') ? r.current : null,
      started_at: r.started_at || '',
      finished_at: r.finished_at || '',
      last_error: r.last_error || '',
      eagle: normalizeEagleRuntime(r.eagle),
      safe_mode: r.safe_mode !== false,
      counts: Object.assign({ artists: 0, works: 0, pixiv: 0, twitter: 0, gelbooru: 0 }, (r.counts && typeof r.counts === 'object') ? r.counts : {}),
      artists: asArray(r.artists).map(function (a) { return normalizeArtist(a); }),
      results: (r.results && typeof r.results === 'object') ? r.results : {},
      loaded: true
    };
  }

  function mergeCrawlerRuntime(res) {
    const c = store.crawler;
    const s = (res && typeof res === 'object') ? res : {};
    if (!c.data || typeof c.data !== 'object') {
      c.data = {
        running: false, current: null, started_at: '', finished_at: '', last_error: '',
        eagle: { running: false, triggered: false, message: '' },
        safe_mode: (store.settings && typeof store.settings.safe_mode === 'boolean') ? !!store.settings.safe_mode : true,
        counts: null, artists: null, results: {}, loaded: false
      };
    }
    const next = Object.assign({}, c.data);
    ['running', 'current', 'started_at', 'finished_at', 'last_error', 'results'].forEach(function (k) {
      if (s[k] !== undefined) next[k] = s[k];
    });
    if (s.eagle !== undefined) next.eagle = normalizeEagleRuntime(s.eagle);
    if (s.safe_mode !== undefined) next.safe_mode = !!s.safe_mode;
    if (Array.isArray(s.artists)) next.artists = s.artists.map(function (a) { return normalizeArtist(a); });
    if (s.counts && typeof s.counts === 'object') next.counts = Object.assign({}, c.data.counts || {}, s.counts);
    c.data = next;
    return next;
  }

  function isCrawlerBusy() {
    const c = store.crawler || {};
    const data = (c.data && typeof c.data === 'object') ? c.data : null;
    if (data && (data.running || (data.eagle && data.eagle.running))) return true;
    if (c.pageRunning || c.pageEagle || (Number(c.pageEagleWait) || 0) > 0) return true;
    const dd = store.crawlerDrawer;
    if (dd && (dd.lastRunning || dd.lastEagle)) return true;
    return false;
  }

  function crawlerDraftFromForm(form) {
    const out = [];
    if (!form) return out;
    Array.prototype.forEach.call(form.querySelectorAll('[data-crawler-row]'), function (rowEl) {
      const siteEl = rowEl.querySelector('[data-crawler-row-site]');
      const targetEl = rowEl.querySelector('[data-crawler-row-target]');
      out.push({
        site: siteEl ? String(siteEl.value || 'pixiv') : 'pixiv',
        target: targetEl ? String(targetEl.value || '') : ''
      });
    });
    return out;
  }

  function drawerCrawlerApplyRow(index, field, value) {
    const c = store.crawlerDrawer;
    if (!Array.isArray(c.draft)) c.draft = [];
    const idx = Number(index);
    if (!isFinite(idx) || idx < 0 || idx >= c.draft.length) return;
    if (field === 'site') {
      const site = String(value == null ? '' : value);
      if (CRAWLER_SOURCES.indexOf(site) < 0) return;
      c.draft[idx].site = site;
      // 只刷新该行提示，不重绘整张表单，避免下拉框失焦。
      const form = document.querySelector('form[data-form="drawer-crawler"]');
      const rowEl = form ? form.querySelector('[data-crawler-row="' + idx + '"]') : null;
      if (rowEl) {
        const inputEl = rowEl.querySelector('[data-crawler-row-target]');
        const label = CRAWLER_SOURCE_LABELS[site] || site;
        const hint = CRAWLER_TARGET_HINTS[site] || '填写爬取目标';
        if (inputEl) {
          inputEl.placeholder = hint;
          inputEl.setAttribute('aria-label', '第 ' + (idx + 1) + ' 行 ' + label + ' 爬取目标');
        }
        const crawlBtn = rowEl.querySelector('.crawler-row-crawl');
        if (crawlBtn) {
          crawlBtn.title = '只抓取这一行的 ' + label + ' 作品';
          crawlBtn.setAttribute('aria-label', '抓取 ' + label + ' 作品');
        }
      }
    } else if (field === 'target') {
      c.draft[idx].target = String(value == null ? '' : value);
    } else {
      return;
    }
    c.dirty = true;
    c.formError = '';
  }

  function openExternal(url) {
    return openUrl(url);
  }

  async function refreshEagleQuiet() {
    try {
      const res = await api('/api/eagle/status');
      store.eagle = res;
      store.eagleLoaded = true;
      store.eagleError = null;
    } catch (e) { /* 保持旧状态 */ }
  }

  /* ---------- 爬虫列表页 ---------- */

  function clearCrawlerPagePoll() {
    const c = store.crawler;
    if (c.timer) { clearTimeout(c.timer); c.timer = null; }
    c._pageBusy = false;
  }

  function scheduleCrawlerPagePoll(delay) {
    const c = store.crawler;
    if (c.timer) { clearTimeout(c.timer); c.timer = null; }
    c._pageBusy = false;
    const ms = Math.max(500, Number(delay) || 1500);
    c.timer = setTimeout(function () { c.timer = null; crawlerPagePollTick(); }, ms);
  }

  async function loadCrawlerPageData(opts) {
    const c = store.crawler;
    const o = opts || {};
    if (c._loadPromise) return c._loadPromise;
    c.loading = true;
    if (!o.silent) c.error = null;
    const p = api('/api/crawler').then(function (res) {
      const data = normalizeCrawlerIndex(res);
      c.data = data;
      c.loaded = true;
      c.loading = false;
      c.error = null;
      c._loadPromise = null;
      return data;
    }, function (err) {
      c.loading = false;
      c._loadPromise = null;
      if (!c.loaded || !o.silent) c.error = (err && err.message) || '读取爬虫列表失败';
      if (!o.silent) throw err;
      return null;
    });
    c._loadPromise = p;
    return p;
  }

  function reloadCrawlerPage() {
    const c = store.crawler;
    if (store.route !== 'crawler') { loadCrawlerPageData({ silent: true }); return; }
    if (c.loading) return;
    c.loaded = false;
    c.error = null;
    renderCurrentView();
    renderChrome();
    loadCrawlerPageData().catch(function () {
      if (store.route === 'crawler') { renderCurrentView(); renderChrome(); }
    });
  }

  function afterCrawlerViewRender() {
    if (store.route !== 'crawler') return;
    const c = store.crawler;
    if (!c.loaded) {
      if (!c.loading && !c.error) {
        loadCrawlerPageData().then(function () {
          if (store.route === 'crawler') { renderCurrentView(); renderChrome(); }
        }, function () {
          if (store.route === 'crawler') { renderCurrentView(); renderChrome(); }
        });
      }
      return;
    }
    if (isCrawlerBusy() && !c._pageBusy && !c.timer) scheduleCrawlerPagePoll(1500);
  }

  function crawlerPageProgressHTML() {
    const c = store.crawler;
    const d = c.data || {};
    const cur = d.current || {};
    const e = normalizeEagleRuntime(d.eagle);
    if (d.running) {
      const total = Number(cur.total) || 0;
      const done = Number(cur.done) || 0;
      const pct = total > 0 ? Math.max(0, Math.min(100, Math.round(done / total * 100))) : (cur.phase ? 6 : 3);
      const phase = cur.phase ? (CRAWLER_PHASE_LABELS[cur.phase] || String(cur.phase)) : '';
      const title = '正在抓取' + (cur.artist_name ? ' · ' + cur.artist_name : '') + (phase ? ' · ' + phase : '');
      const count = total > 0 ? (fmtInt(done) + ' / ' + fmtInt(total)) : (done ? fmtInt(done) : '');
      const msg = cur.message ? String(cur.message) : '';
      return `<div class="crawler-progress is-running" role="status" aria-live="polite">
        <div class="crawler-progress-text">${icon('refresh', 'icon-sm is-spin')}<b>${esc(title)}</b>${count ? `<span>${esc(count)}</span>` : ''}${msg ? `<span class="crawler-progress-msg">${esc(msg)}</span>` : ''}</div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
      </div>`;
    }
    if (e.running && (c.pageEagle || e.triggered || (Number(c.pageEagleWait) || 0) > 0)) {
      return `<div class="crawler-progress is-running" role="status" aria-live="polite">
        <div class="crawler-progress-text">${icon('refresh', 'icon-sm is-spin')}<b>Eagle 同步中…</b><span class="crawler-progress-msg">${esc(e.message || '正在把完整作品同步到 Eagle')}</span></div>
        <div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>
      </div>`;
    }
    return '';
  }

  function crawlerPageRowHTML(a, d) {
    const info = crawlerStateInfo(a);
    const cur = (d && d.running && d.current) ? d.current : null;
    const mineRunning = !!(cur && String(cur.artist_id == null ? '' : cur.artist_id) === String(a.id));
    const key = mineRunning ? 'running' : info.key;
    const cls = mineRunning ? 'is-running' : info.cls;
    const label = mineRunning ? CRAWLER_STATUS_LABELS.running : info.label;
    const count = Math.max(Number(info.count) || 0, 0);
    const active = crawlerTargetsActive(a);
    const sub = [count ? (fmtInt(count) + ' 件作品') : '暂无完整作品'];
    if (info.updated) sub.push(fmtShort(info.updated));
    return `<article class="crawler-row${mineRunning ? ' is-running' : ''}${(d && d.running && !mineRunning) ? ' is-busy' : ''}">
      <div class="crawler-row-main" role="button" tabindex="0" data-action="open-artist" data-id="${attr(a.id)}" aria-label="打开 ${attr(a.name)} 的档案">
        ${avatarHTML(a, '')}
        <div class="crawler-row-info">
          <span class="crawler-row-name">${esc(a.name)}</span>
          <div class="crawler-row-sub">${sub.map(function (x) { return `<span>${esc(x)}</span>`; }).join('')}</div>
          <div class="crawler-targets">${crawlerTargetBadgesHTML(a.crawler_targets)}</div>
        </div>
      </div>
      <span class="state-pill ${attr(cls)}" data-state="${attr(key)}">${esc(label)}</span>
      <div class="crawler-row-actions">
        <button type="button" class="icon-btn" data-action="refresh-crawler" data-id="${attr(a.id)}" title="重新抓取" aria-label="重新抓取 ${attr(a.name)}"${!(active || mineRunning) ? ' disabled' : ''}>${icon('refresh')}</button>
        <button type="button" class="icon-btn danger" data-action="remove-from-crawler" data-id="${attr(a.id)}" title="移出爬虫列表" aria-label="把 ${attr(a.name)} 移出爬虫列表">${icon('x')}</button>
        <button type="button" class="icon-btn danger" data-action="quick-delete-artist" data-id="${attr(a.id)}" title="删除画师" aria-label="删除画师 ${attr(a.name)}">${icon('trash')}</button>
        <button type="button" class="icon-btn" data-action="open-artist" data-id="${attr(a.id)}" title="查看详情" aria-label="查看 ${attr(a.name)} 的详情">${icon('arrow-right')}</button>
      </div>
    </article>`;
  }

  function renderCrawlerView() {
    const c = store.crawler;
    const d = (c.data && typeof c.data === 'object') ? c.data : null;
    if (!c.loaded || !d || !Array.isArray(d.artists)) {
      const err = c.error;
      return `<div class="crawler-page">
        <div class="view-head"><h1 class="view-title">爬虫列表</h1></div>
        ${err
          ? `<div class="empty-state st-load-error"><span class="empty-icon">${icon('alert-triangle')}</span><h3>无法读取爬虫列表</h3><p>${esc(err)}</p><button type="button" class="btn btn-primary btn-sm" data-action="reload-crawler-page">${icon('rotate-ccw', 'icon-sm')}<span>重试</span></button></div>`
          : loadingBlock('正在读取爬虫列表…')}
      </div>`;
    }
    const safe = (typeof d.safe_mode === 'boolean') ? d.safe_mode : crawlerSafeModeNow();
    const counts = d.counts || {};
    const artists = asArray(d.artists);
    const busy = isCrawlerBusy();
    const artistsCount = counts.artists != null ? counts.artists : artists.length;
    const worksCount = counts.works != null ? counts.works : artists.reduce(function (n, a) { return n + (Number(crawlerStateInfo(a).count) || 0); }, 0);
    const progress = crawlerPageProgressHTML();
    const eagleInfo = (d.eagle && typeof d.eagle === 'object') ? d.eagle : {};
    const eagleText = eagleInfo.running
      ? 'Eagle 已自动触发同步中…'
      : (eagleInfo.triggered ? String(eagleInfo.message || 'Eagle 已自动同步完整作品。') : '');
    const eagleHTML = eagleText
      ? `<div class="crawler-eagle-note">${icon('check', 'icon-xs')}<span>${esc(eagleText)}</span></div>`
      : '';
    const rows = artists.map(function (a) { return crawlerPageRowHTML(a, d); }).join('');
    const listHTML = rows
      ? `<div class="crawler-list">${rows}</div>`
      : `<div class="crawler-empty">${icon('layers', 'icon-md')}<p class="crawler-empty-title">还没有画师加入爬虫</p><p>在画师详情页选择 Pixiv、Twitter、Gelbooru、ArtStation、Bilibili、米画师、微博或小红书后开始抓取。</p><a class="btn btn-ghost btn-sm" href="#/artists">${icon('user-plus', 'icon-xs')}<span>画师档案</span></a></div>`;
    const sourceHTML = CRAWLER_SOURCES.map(function (k) {
      return `<span class="crawler-stat"><b>${esc(CRAWLER_SOURCE_LABELS[k] || k)}</b> ${fmtInt(Number(counts[k] || 0))}</span>`;
    }).join('');
    return `<div class="crawler-page">
      <div class="view-head">
        <h1 class="view-title">爬虫列表</h1>
        <div class="crawler-toolbar">
          <a class="safe-chip" href="#/settings" data-safe-mode="${safe ? 'true' : 'false'}" title="在设置中切换年龄筛选">${icon('shield', 'icon-xs')} ${safe ? '全年龄开启' : '全年龄关闭'}</a>
          <button type="button" class="btn btn-ghost btn-sm" data-action="reload-crawler-page" title="刷新爬虫列表">${icon('rotate-ccw', 'icon-sm')}<span>刷新</span></button>
          <button type="button" class="btn btn-primary btn-sm" data-action="run-crawler"${(busy || !artists.length) ? ' disabled' : ''}>${busy ? '<span class="spinner spinner-sm"></span><span>抓取中…</span>' : icon('play', 'icon-sm') + '<span>抓取全部</span>'}</button>
        </div>
      </div>
      ${progress}
      ${eagleHTML}
      <div class="crawler-stats">
        <span class="crawler-stat">${icon('layers', 'icon-xs')} 爬虫画师 <b>${fmtInt(artistsCount)}</b></span>
        <span class="crawler-stat">${icon('image', 'icon-xs')} 完整作品 <b>${fmtInt(worksCount)}</b></span>
        ${sourceHTML}
      </div>
      ${listHTML}
    </div>`;
  }

  async function startCrawlerJob(artistId) {
    const c = store.crawler;
    const id = String(artistId == null ? '' : artistId);
    if (isCrawlerBusy()) { showToast('已有爬虫任务正在运行，请稍候…', 'info'); return; }
    if (c.busy) return;
    c.busy = true;
    try {
      const res = await api('/api/crawler/run', { method: 'POST', body: id ? { artist_id: id } : {} });
      mergeCrawlerRuntime(res.job || {});
      if (c.data) c.data.running = true;
      c.pageRunning = true;
      c.pendingToast = false;
      c.pageEagle = false;
      c.pageEagleWait = 0;
      renderCurrentView();
      renderChrome();
      if (store.route === 'crawler') scheduleCrawlerPagePoll(900);
      showToast((res && res.message) || (id ? '已开始抓取该画师。' : '已开始抓取全部画师。'), 'ok');
    } catch (err) {
      showToast((err && err.message) || '启动抓取失败，请稍后重试', 'error');
    } finally {
      c.busy = false;
      renderChrome();
    }
  }

  async function crawlerPagePollTick() {
    const c = store.crawler;
    if (store.route !== 'crawler') return;
    if (c._pageBusy) { scheduleCrawlerPagePoll(1200); return; }
    c._pageBusy = true;
    let delay = 0;
    try {
      let res;
      try { res = await api('/api/crawler/status'); }
      catch (err) {
        c._pageBusy = false;
        if (store.route === 'crawler') scheduleCrawlerPagePoll(1800);
        return;
      }
      if (store.route !== 'crawler') { c._pageBusy = false; return; }
      const prevRunning = !!c.pageRunning;
      const prevEagle = !!c.pageEagle;
      const hadWait = (Number(c.pageEagleWait) || 0) > 0;
      mergeCrawlerRuntime(res);
      const running = !!(res.running || (c.data && c.data.running));
      const eagle = normalizeEagleRuntime(res.eagle);
      if (running) {
        c.pageRunning = true;
        c.pageEagle = false;
        c.pageEagleWait = 0;
        c.pendingToast = false;
        delay = 1200;
      } else if (prevRunning) {
        c.pageRunning = false;
        c.pageEagle = false;
        c.pageEagleWait = 5;
        c.pendingToast = false;
        delay = 600;
      } else if (hadWait) {
        if (eagle.running) {
          c.pageEagle = true;
          c.pageEagleWait = 0;
          if (!c.pendingToast) {
            c.pendingToast = true;
            if (!store.drawer) showToast('完整作品已抓取，Eagle 同步中…', 'ok');
          }
          delay = 1500;
        } else if (eagle.triggered) {
          c.pageEagle = false;
          c.pageEagleWait = 0;
          if (!c.pendingToast) {
            c.pendingToast = true;
            if (!store.drawer) showToast('完整作品已抓取，Eagle 同步完成。', 'ok');
          }
          await loadCrawlerPageData({ silent: true });
          await refreshEagleQuiet();
          delay = 0;
        } else {
          const left = Math.max(0, (Number(c.pageEagleWait) || 0) - 1);
          c.pageEagleWait = left;
          if (left <= 0) {
            c.pageEagle = false;
            if (!c.pendingToast) {
              c.pendingToast = true;
              const msg = (eagle.message || '');
              const failed = /失败|未启动|异常/.test(msg) || !!res.last_error;
              if (!store.drawer) showToast(msg || (failed ? 'Eagle 同步未完成。' : '完整作品已抓取。'), failed ? 'error' : 'ok');
            }
            await loadCrawlerPageData({ silent: true });
            await refreshEagleQuiet();
            delay = 0;
          } else {
            delay = 600;
          }
        }
      } else if (prevEagle) {
        if (eagle.running) {
          delay = 1500;
        } else {
          c.pageEagle = false;
          c.pageEagleWait = 0;
          if (!c.pendingToast) {
            c.pendingToast = true;
            if (!store.drawer) showToast('Eagle 同步完成。', 'ok');
          }
          await loadCrawlerPageData({ silent: true });
          await refreshEagleQuiet();
          delay = 0;
        }
      } else if (eagle.running && eagle.triggered) {
        c.pageEagle = true;
        c.pageEagleWait = 0;
        c.pendingToast = false;
        delay = 1500;
      } else {
        c.pageEagle = false;
        c.pageEagleWait = 0;
        delay = 0;
      }
      c._pageBusy = false;
      renderCurrentView();
      renderChrome();
      if (delay > 0 && store.route === 'crawler') scheduleCrawlerPagePoll(delay);
    } catch (err) {
      c._pageBusy = false;
      if (store.route === 'crawler') scheduleCrawlerPagePoll(1800);
    }
  }

  /* ---------- 抽屉内爬虫 / 自定义链接 ---------- */

  function mergeDrawerArtistDetail(src, prev) {
    const s = (src && typeof src === 'object') ? src : {};
    const p = (prev && typeof prev === 'object') ? prev : null;
    const ar = (s.artist && typeof s.artist === 'object') ? s.artist : {};
    if (!ar.id && !(p && p.id)) return null;
    const base = Object.assign({}, p || {}, ar);
    const detail = Object.assign({}, base, {
      crawler_works: Array.isArray(s.crawler_works) ? s.crawler_works : (p ? asArray(p.crawler_works) : []),
      crawler_suggestions: (s.crawler_suggestions && typeof s.crawler_suggestions === 'object')
        ? s.crawler_suggestions
        : ((base.crawler_suggestions && typeof base.crawler_suggestions === 'object') ? base.crawler_suggestions : (p && p.crawler_suggestions ? p.crawler_suggestions : null)),
      crawler_state: (s.crawler_state && typeof s.crawler_state === 'object')
        ? s.crawler_state
        : ((base.crawler_state && typeof base.crawler_state === 'object') ? base.crawler_state : (p && p.crawler_state ? p.crawler_state : null)),
      crawler_targets: (s.crawler_targets && typeof s.crawler_targets === 'object')
        ? s.crawler_targets
        : ((base.crawler_targets && typeof base.crawler_targets === 'object') ? base.crawler_targets : (p ? p.crawler_targets : null)),
      custom_links: Array.isArray(s.custom_links)
        ? s.custom_links
        : (Array.isArray(ar.custom_links) ? ar.custom_links : (p ? asArray(p.custom_links) : (base.custom_links || [])))
    });
    if (s.crawler_count !== undefined && s.crawler_count !== null) detail.crawler_count = s.crawler_count;
    if (s.crawler_last !== undefined && s.crawler_last !== '') detail.crawler_last = s.crawler_last;
    if (s.crawler_active !== undefined) detail.crawler_active = s.crawler_active;
    if (ar.crawler_count !== undefined && s.crawler_count === undefined) detail.crawler_count = ar.crawler_count;
    if (ar.crawler_last !== undefined && s.crawler_last === undefined) detail.crawler_last = ar.crawler_last;
    return normalizeArtist(detail);
  }

  async function refreshDrawerCrawlerData(artistId, opts) {
    const o = opts || {};
    try {
      const res = await api('/api/artists/' + encodeURIComponent(artistId));
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return null;
      const d = store.drawer;
      const updated = mergeDrawerArtistDetail(res, d.artist);
      if (!updated) return null;
      updateArtistInStore(updated);
      d.artist = updated;
      if (d.editing) {
        if (!d.draft) d.draft = drawerDraftFromArtist(updated);
      }
      const c = store.crawlerDrawer;
      if (String(c.artistId) === String(artistId)) {
        c.activeHint = crawlerTargetsActive(updated) || !!updated.crawler_active;
        if (c.draft && !c.dirty) c.draft = crawlerTargetCount(updated.crawler_targets) > 0 ? crawlerDraftFromTargets(updated) : null;
      }
      if (!o.noRender) renderDrawerKeepScroll();
      return updated;
    } catch (e) {
      return null;
    }
  }

  function startCrawlerDrawerPoll(delay) {
    const c = store.crawlerDrawer;
    if (!store.drawer || !store.drawer.artistId) return;
    clearCrawlerDrawerTimer();
    const ms = Math.max(300, Number(delay) || 900);
    c.timer = setTimeout(function () { c.timer = null; crawlerDrawerPollTick(); }, ms);
  }

  function updateCrawlerDrawerRuntime() {
    if (!store.drawer || store.drawer.editing) return;
    const a = drawerCurArtist();
    if (!a) return;
    const prog = document.getElementById('crawlerProgress');
    if (prog) prog.innerHTML = crawlerProgressBodyHTML(a);
    const acts = document.getElementById('crawlerActions');
    if (acts) acts.innerHTML = crawlerActionsHTML(a);
    const wrap = document.querySelector('#drawerCrawlerWorks .crawler-works-wrap, #drawerCrawler .crawler-works-wrap');
    if (wrap) wrap.innerHTML = crawlerWorksHTML(a);
    const meta = document.getElementById('drawerCrawlerMeta');
    if (meta) meta.innerHTML = drawerCrawlerMetaHTML(a);
  }

  async function crawlerDrawerPollTick() {
    const d = store.drawer;
    const a = drawerCurArtist();
    const c = store.crawlerDrawer;
    if (!d || !a || String(c.artistId) !== String(a.id)) return;
    if (c.busy) { startCrawlerDrawerPoll(500); return; }
    if (c._polling) { startCrawlerDrawerPoll(800); return; }
    c._polling = true;
    let next = 0;
    let finalize = false;
    let toastMsg = '';
    let toastType = 'ok';
    try {
      let res;
      try { res = await api('/api/crawler/status'); }
      catch (err) {
        c._polling = false;
        c.pollErrors = (Number(c.pollErrors) || 0) + 1;
        if (c.pollErrors <= 6) startCrawlerDrawerPoll(1800);
        return;
      }
      c.pollErrors = 0;
      if (!store.drawer || !drawerCurArtist() || String(store.crawlerDrawer.artistId) !== String(a.id)) { c._polling = false; return; }
      mergeCrawlerRuntime(res);
      c.progress = res;
      const cur = res.current || {};
      const mineRunning = !!(res.running && String(cur.artist_id == null ? '' : cur.artist_id) === String(a.id));
      const eagle = normalizeEagleRuntime(res.eagle);
      const eagleRunning = !!eagle.running;
      const triggered = !!eagle.triggered;
      const active = crawlerTargetsActive(a) || !!c.activeHint;
      const result = (res.results && res.results[String(a.id)]) || null;
      if (mineRunning) {
        c.lastRunning = true;
        c.lastRunExpect = true;
        c.expectPolls = 0;
        c.eagleWaitPolls = 0;
        c.lastEagle = false;
        c.showResult = false;
        c.result = null;
        next = 800;
      } else if (c.lastRunning) {
        c.lastRunning = false;
        c.lastRunExpect = false;
        c.expectPolls = 4;
        next = 600;
      } else if (c.expectPolls > 0) {
        if (eagleRunning) {
          c.expectPolls = 0;
          c.lastEagle = true;
          c.eagleWaitPolls = 8;
          c.result = result || c.result;
          c.showResult = true;
          next = 1500;
        } else if (triggered) {
          c.expectPolls = 0;
          c.lastEagle = false;
          c.eagleWaitPolls = 0;
          c.result = result || c.result;
          c.showResult = true;
          finalize = true;
          toastMsg = '完整作品已抓取，Eagle 同步完成。';
          toastType = 'ok';
          next = 0;
        } else {
          c.expectPolls -= 1;
          if (c.expectPolls <= 0) {
            c.result = result || c.result;
            c.showResult = true;
            c.lastEagle = false;
            c.eagleWaitPolls = 0;
            const msg = (eagle.message || '') || (c.result && c.result.message) || '';
            const failed = !!((c.result && c.result.status === 'error')) || /失败|未启动|异常/.test(msg);
            finalize = true;
            toastMsg = msg || (failed ? '抓取未完成。' : '抓取完成。');
            toastType = failed ? 'error' : ((c.result && c.result.status === 'empty') ? 'info' : 'ok');
            next = 0;
          } else {
            next = 600;
          }
        }
      } else if (c.lastEagle) {
        if (eagleRunning) {
          next = 1500;
        } else {
          c.lastEagle = false;
          c.eagleWaitPolls = 0;
          finalize = true;
          toastMsg = 'Eagle 同步完成。';
          toastType = 'ok';
          next = 0;
        }
      } else if (active && eagleRunning && triggered) {
        c.lastEagle = true;
        c.eagleWaitPolls = 8;
        next = 1500;
      } else {
        next = 0;
      }
      c._polling = false;
      if (finalize) {
        c.lastRunning = false;
        c.expectPolls = 0;
        c.lastEagle = false;
        c.eagleWaitPolls = 0;
        await refreshDrawerCrawlerData(String(a.id), { noRender: true });
        if (!store.drawer || String(store.drawer.artistId) !== String(a.id)) return;
        if (store.route === 'crawler' || !store.crawler.loaded) {
          await loadCrawlerPageData({ silent: true });
          if (store.route === 'crawler') renderCurrentView();
        }
        await refreshEagleQuiet();
        if (!store.drawer || String(store.drawer.artistId) !== String(a.id)) return;
        renderDrawerKeepScroll();
        renderChrome();
        if (toastMsg) showToast(toastMsg, toastType);
        return;
      }
      if (next > 0) {
        updateCrawlerDrawerRuntime();
        renderChrome();
        startCrawlerDrawerPoll(next);
      } else {
        updateCrawlerDrawerRuntime();
        renderChrome();
      }
    } catch (err) {
      c._polling = false;
      startCrawlerDrawerPoll(1500);
    }
  }

  function crawlerRowFocus(index) {
    if (typeof requestAnimationFrame !== 'function') return;
    requestAnimationFrame(function () {
      const form = document.querySelector('form[data-form="drawer-crawler"]');
      if (!form) return;
      const rows = form.querySelectorAll('[data-crawler-row]');
      const rowEl = (index != null && rows[index]) ? rows[index] : null;
      const el = rowEl ? rowEl.querySelector('[data-crawler-row-target]') : null;
      if (el) { try { el.focus(); } catch (e) { /* 聚焦失败忽略 */ } }
    });
  }

  function crawlerRowAdd() {
    const c = store.crawlerDrawer;
    if (c.busy) return;
    const form = document.querySelector('form[data-form="drawer-crawler"]');
    if (form) c.draft = crawlerDraftFromForm(form);
    if (!Array.isArray(c.draft)) {
      const a = drawerCurArtist();
      c.draft = a ? ensureCrawlerDraft(a) : [{ site: 'pixiv', target: '' }];
    }
    const used = c.draft.map(function (row) { return String((row && row.site) || ''); });
    let site = '';
    for (let i = 0; i < CRAWLER_SOURCES.length; i += 1) {
      if (used.indexOf(CRAWLER_SOURCES[i]) < 0) { site = CRAWLER_SOURCES[i]; break; }
    }
    if (!site) site = 'pixiv';
    c.draft.push({ site: site, target: '' });
    c.dirty = true;
    c.formError = '';
    renderDrawerKeepScroll();
    crawlerRowFocus(c.draft.length - 1);
  }

  function crawlerRowRemove(index) {
    const c = store.crawlerDrawer;
    if (c.busy) return;
    const form = document.querySelector('form[data-form="drawer-crawler"]');
    if (form) c.draft = crawlerDraftFromForm(form);
    if (!Array.isArray(c.draft)) return;
    const idx = Number(index);
    if (!isFinite(idx) || idx < 0 || idx >= c.draft.length) return;
    c.draft.splice(idx, 1);
    c.dirty = true;
    c.formError = '';
    renderDrawerKeepScroll();
  }

  function crawlerRowCrawl(index) {
    const c = store.crawlerDrawer;
    if (c.busy) return;
    const form = document.querySelector('form[data-form="drawer-crawler"]');
    if (!form) return;
    c.draft = crawlerDraftFromForm(form);
    const idx = Number(index);
    const row = (isFinite(idx) && idx >= 0 && idx < c.draft.length) ? c.draft[idx] : null;
    if (!row) return;
    const site = CRAWLER_SOURCES.indexOf(row.site) >= 0 ? row.site : '';
    if (!site) {
      c.formError = '请选择要抓取的网站';
      renderDrawerKeepScroll();
      return;
    }
    const bits = String(row.target || '').split(/[\n,，;；、]+/).map(function (s) { return s.trim(); }).filter(Boolean);
    if (!bits.length) {
      c.formError = '请先填写 ' + (CRAWLER_SOURCE_LABELS[site] || site) + ' 的爬取目标';
      c.dirty = true;
      renderDrawerKeepScroll();
      crawlerRowFocus(idx);
      return;
    }
    submitCrawlerForm(form, { platform: site, rowIndex: idx });
  }

  async function submitCrawlerForm(form, options) {
    const opts = options || {};
    const d = store.drawer;
    const a = drawerCurArtist();
    const c = store.crawlerDrawer;
    if (!d || !a || c.busy) return;
    const platform = CRAWLER_SOURCES.indexOf(opts.platform) >= 0 ? opts.platform : '';
    const draft = crawlerDraftFromForm(form);
    c.draft = draft;
    c.dirty = true;
    const rowCounts = {};
    draft.forEach(function (row) {
      const site = CRAWLER_SOURCES.indexOf(row && row.site) >= 0 ? row.site : '';
      if (!site) return;
      const bits = String((row && row.target) || '').split(/[\n,，;；、]+/).map(function (s) { return s.trim(); }).filter(Boolean);
      rowCounts[site] = (rowCounts[site] || 0) + bits.length;
    });
    const over = CRAWLER_SOURCES.filter(function (k) { return (rowCounts[k] || 0) > 10; });
    if (over.length) {
      c.formError = '每个来源最多添加 10 个目标';
      renderDrawerKeepScroll();
      showToast(c.formError, 'error');
      if (opts.rowIndex != null) crawlerRowFocus(opts.rowIndex);
      return;
    }
    const targets = parseCrawlerTargets(draft);
    if (!crawlerTargetCount(targets)) {
      c.formError = '请至少填写一个爬虫目标';
      renderDrawerKeepScroll();
      if (opts.rowIndex != null) crawlerRowFocus(opts.rowIndex);
      return;
    }
    if (platform && !(targets[platform] || []).length) {
      c.formError = '请先填写 ' + (CRAWLER_SOURCE_LABELS[platform] || platform) + ' 的爬取目标';
      renderDrawerKeepScroll();
      if (opts.rowIndex != null) crawlerRowFocus(opts.rowIndex);
      return;
    }
    const p = c.progress || null;
    const mineRunning = !!(p && p.running && p.current && String(p.current.artist_id == null ? '' : p.current.artist_id) === String(a.id));
    if (mineRunning || isCrawlerBusy()) {
      c.formError = '已有爬虫任务正在运行，请等待完成后再试';
      renderDrawerKeepScroll();
      showToast(c.formError, 'info');
      return;
    }
    const artistId = String(a.id);
    c.busy = true;
    c.formError = '';
    c.pollErrors = 0;
    renderDrawerKeepScroll();
    try {
      const body = { artist_id: artistId, targets: targets, sync_eagle: true };
      if (platform) body.platform = platform;
      const res = await api('/api/crawler', { method: 'POST', body: body });
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) { c.busy = false; return; }
      c.busy = false;
      const prev = drawerCurArtist() || a;
      const updated = mergeDrawerArtistDetail({
        artist: (res && res.artist) || Object.assign({}, prev, { crawler_targets: targets, crawler_active: true }),
        crawler_works: [],
        crawler_count: 0,
        crawler_last: '',
        crawler_state: { status: 'running', updated_at: (res && res.job && res.job.started_at) || '', message: '正在抓取完整作品' }
      }, prev);
      if (updated) {
        updateArtistInStore(updated);
        d.artist = updated;
        if (d.editing && !d.draft) d.draft = drawerDraftFromArtist(updated);
      }
      const curArtist = updated || prev;
      c.activeHint = true;
      c.dirty = false;
      c.draft = crawlerDraftFromTargets(curArtist);
      c.progress = Object.assign({
        running: true,
        current: { artist_id: artistId, artist_name: curArtist.name || a.name || '', total: 0, done: 0, phase: 'prepare', message: '正在准备抓取…' },
        eagle: { running: false, triggered: false, message: '' },
        results: {}
      }, (res && res.job && typeof res.job === 'object') ? res.job : {});
      mergeCrawlerRuntime(res && res.job ? res.job : {});
      if (c.data) c.data.running = true;
      c.progress.running = true;
      c.lastRunning = true;
      c.lastRunExpect = true;
      c.expectPolls = 0;
      c.lastEagle = false;
      c.eagleWaitPolls = 0;
      c.showResult = false;
      c.result = null;
      renderDrawerKeepScroll();
      renderChrome();
      showToast((res && res.message) || '已保存爬虫目标，开始抓取…', 'ok');
      refreshCatalogAfterMutation(artistId, { preserveCrawler: true });
      startCrawlerDrawerPoll(500);
    } catch (err) {
      c.busy = false;
      c.formError = (err && err.message) || '保存爬虫目标失败，请稍后重试';
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return;
      renderDrawerKeepScroll();
      showToast(c.formError, 'error');
      if (err && (err.status === 409 || err.code === 'crawler_busy')) startCrawlerDrawerPoll(1500);
    }
  }

  async function submitCustomLinkForm(form) {
    const d = store.drawer;
    const a = drawerCurArtist();
    if (!d || !a || d.linkBusy) return;
    const nameEl = form.querySelector('[data-link-field="name"]');
    const urlEl = form.querySelector('[data-link-field="url"]');
    const name = String((nameEl ? nameEl.value : (d.linkDraft.name || '')) || '').trim();
    const rawUrl = String((urlEl ? urlEl.value : (d.linkDraft.url || '')) || '').trim();
    d.linkDraft = { name: name, url: rawUrl };
    if (!rawUrl) { d.linkError = '请输入链接地址'; renderDrawerKeepScroll(); return; }
    if (!/^https?:\/\//i.test(rawUrl)) { d.linkError = '链接需以 http:// 或 https:// 开头'; renderDrawerKeepScroll(); return; }
    const customs = normalizeLinkList(a.custom_links);
    if (customs.length >= 20) { d.linkError = '最多添加 20 个自定义链接'; renderDrawerKeepScroll(); return; }
    const links = customs.concat([{ label: (name || '链接').slice(0, 40), url: rawUrl.slice(0, 500) }]);
    d.linkBusy = true;
    d.linkError = '';
    const artistId = String(a.id);
    renderDrawerKeepScroll();
    try {
      const res = await api('/api/artists/' + encodeURIComponent(artistId), { method: 'PATCH', body: { custom_links: links } });
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return;
      const updated = mergeDrawerArtistDetail(res, d.artist);
      if (updated) {
        updateArtistInStore(updated);
        d.artist = updated;
        if (d.editing && !d.draft) d.draft = drawerDraftFromArtist(updated);
      }
      d.linkBusy = false;
      d.linkError = '';
      d.linkDraft = { name: '', url: '' };
      renderDrawerKeepScroll();
      renderChrome();
      showToast('已添加链接', 'ok');
      refreshCatalogAfterMutation(artistId, { preserveCrawler: true });
    } catch (err) {
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return;
      d.linkBusy = false;
      d.linkError = (err && err.message) || '添加链接失败，请稍后重试';
      renderDrawerKeepScroll();
      showToast(d.linkError, 'error');
    }
  }

  function deleteCustomLink(index) {
    const d = store.drawer;
    const a = drawerCurArtist();
    if (!d || !a || d.linkBusy) return;
    const customs = normalizeLinkList(a.custom_links);
    const idx = Number(index);
    if (!(idx >= 0 && idx < customs.length)) return;
    const target = customs[idx];
    const artistId = String(a.id);
    openConfirmModal({
      title: '删除链接',
      text: '从档案中移除链接「' + target.label + '」？',
      confirmLabel: '删除',
      tone: 'danger',
      onConfirm: function () { doDeleteCustomLink(artistId, idx); }
    });
  }

  async function doDeleteCustomLink(artistId, index) {
    const d = store.drawer;
    if (!d || String(d.artistId) !== String(artistId) || d.linkBusy) return;
    const a = drawerCurArtist();
    if (!a) return;
    const customs = normalizeLinkList(a.custom_links);
    if (!(index >= 0 && index < customs.length)) return;
    const links = customs.filter(function (_, i) { return i !== index; });
    d.linkBusy = true;
    d.linkError = '';
    renderDrawerKeepScroll();
    try {
      const res = await api('/api/artists/' + encodeURIComponent(artistId), { method: 'PATCH', body: { custom_links: links } });
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return;
      const updated = mergeDrawerArtistDetail(res, d.artist);
      if (updated) {
        updateArtistInStore(updated);
        d.artist = updated;
        if (d.editing && !d.draft) d.draft = drawerDraftFromArtist(updated);
      }
      d.linkBusy = false;
      d.linkError = '';
      renderDrawerKeepScroll();
      renderChrome();
      showToast('已删除链接', 'ok');
      refreshCatalogAfterMutation(artistId, { preserveCrawler: true });
    } catch (err) {
      if (!store.drawer || String(store.drawer.artistId) !== String(artistId)) return;
      d.linkBusy = false;
      d.linkError = (err && err.message) || '删除链接失败，请稍后重试';
      renderDrawerKeepScroll();
      showToast(d.linkError, 'error');
    }
  }

  function showAllCrawlerWorks() {
    const a = drawerCurArtist();
    if (!a) return;
    const works = asArray(a.crawler_works);
    store.crawlerDrawer.workLimit = Math.max(CRAWLER_RENDER_LIMIT, works.length);
    updateCrawlerDrawerRuntime();
  }

  function quickDeleteArtist(id, fromDrawer) {
    const artistId = String(id == null ? '' : id);
    if (!artistId) return;
    const a = (fromDrawer && store.drawer && String(store.drawer.artistId) === artistId ? drawerCurArtist() : null) || store.artistMap[artistId] || null;
    const name = (a && a.name) || artistId;
    const active = !!(a && crawlerTargetsActive(a));
    openConfirmModal({
      title: '删除画师',
      text: '将删除「' + name + '」的档案、预览图与爬虫作品' + (active ? '，并移出 Eagle 文件夹' : '') + '。此操作不可撤销。',
      confirmLabel: '删除',
      tone: 'danger',
      onConfirm: function () { doDeleteArtist(artistId, !!fromDrawer); }
    });
  }

  async function doDeleteArtist(artistId, fromDrawer) {
    const id = String(artistId == null ? '' : artistId);
    if (!id) return;
    store._artistDeleting = store._artistDeleting || {};
    if (store._artistDeleting[id]) return;
    store._artistDeleting[id] = true;
    const routeAtStart = store.route || '';
    try {
      const res = await api('/api/artists/' + encodeURIComponent(id), { method: 'DELETE' });
      delete store.artistMap[id];
      store.artistMap = store.artistMap || {};
      if (store.catalog.items) store.catalog.items = store.catalog.items.filter(function (x) { return String(x.id) !== id; });
      const wasOpen = !!(store.drawer && String(store.drawer.artistId) === id);
      if (wasOpen) closeArtistDrawerNow();
      await loadCatalog().catch(function () { /* 列表稍后恢复 */ });
      if (store.crawler.data && Array.isArray(store.crawler.data.artists)) {
        store.crawler.data.artists = store.crawler.data.artists.filter(function (x) { return String(x.id) !== id; });
      }
      if (routeAtStart === 'crawler') {
        if (!wasOpen) { store.crawler.loaded = false; reloadCrawlerPage(); }
      } else {
        renderCurrentView();
      }
      renderChrome();
      refreshStatuses(false).catch(function () { /* 保持当前状态 */ });
      loadCrawlerPageData({ silent: true });
      const warnings = (res && Array.isArray(res.warnings)) ? res.warnings : [];
      const baseMsg = (res && res.message) || '已删除画师';
      showToast(warnings.length ? (baseMsg + '（' + warnings[0] + '）') : baseMsg, warnings.length ? 'info' : 'ok');
    } catch (err) {
      showToast((err && err.message) || '删除失败，请稍后重试', 'error');
    } finally {
      if (store._artistDeleting) delete store._artistDeleting[id];
    }
  }

  function removeFromCrawler(fromDrawer, artistId) {
    const id = String(artistId == null ? '' : artistId);
    if (!id) return;
    const a = (fromDrawer && store.drawer && String(store.drawer.artistId) === id ? drawerCurArtist() : null) || store.artistMap[id] || null;
    const name = (a && a.name) || id;
    const active = !!(a && crawlerTargetsActive(a));
    openConfirmModal({
      title: '移出爬虫列表',
      text: active
        ? '将「' + name + '」移出爬虫列表？爬虫目标、已抓取作品与 Eagle 中的完整作品将被移除，画师档案和预览图保留。'
        : '将清除「' + name + '」的爬虫配置与完整作品，画师档案保留。',
      confirmLabel: '移出',
      tone: 'danger',
      onConfirm: function () { doRemoveFromCrawler(id); }
    });
  }

  async function doRemoveFromCrawler(artistId) {
    const id = String(artistId == null ? '' : artistId);
    if (!id) return;
    const c = store.crawlerDrawer;
    const fromDrawer = !!(store.drawer && String(store.drawer.artistId) === id);
    if (c.busy) { showToast('正在处理爬虫请求，请稍候…', 'info'); return; }
    c.busy = true;
    if (fromDrawer) {
      clearCrawlerDrawerTimer();
      c.formError = '';
      c.linkError = '';
      renderDrawerKeepScroll();
    }
    try {
      const res = await api('/api/crawler/' + encodeURIComponent(id), { method: 'DELETE' });
      const prev = fromDrawer ? drawerCurArtist() : (store.artistMap[id] || null);
      const updated = mergeDrawerArtistDetail({
        artist: (res && res.artist) || null,
        crawler_works: [],
        crawler_count: 0,
        crawler_last: '',
        crawler_state: { status: 'never', updated_at: '', message: '' }
      }, prev);
      if (updated) updateArtistInStore(updated);
      if (store.drawer && String(store.drawer.artistId) === id && updated) {
        store.drawer.artist = updated;
        if (store.drawer.editing && !store.drawer.draft) store.drawer.draft = drawerDraftFromArtist(updated);
        c.draft = null;
        c.dirty = false;
        c.activeHint = false;
        c.formError = '';
        c.progress = null;
        c.showResult = false;
        c.result = null;
        c.lastRunning = false;
        c.lastEagle = false;
        c.lastRunExpect = false;
        c.expectPolls = 0;
        c.eagleWaitPolls = 0;
      }
      c.busy = false;
      if (store.drawer && String(store.drawer.artistId) === id) renderDrawerKeepScroll();
      await loadCatalog().catch(function () { /* 列表稍后恢复 */ });
      await refreshEagleQuiet();
      if (store.route === 'crawler') {
        store.crawler.loaded = false;
        reloadCrawlerPage();
      } else {
        renderCurrentView();
        renderChrome();
      }
      const warnings = (res && Array.isArray(res.warnings)) ? res.warnings : [];
      const baseMsg = (res && res.message) || '已移出爬虫列表';
      showToast(warnings.length ? (baseMsg + '（' + warnings[0] + '）') : baseMsg, warnings.length ? 'info' : 'ok');
      startCrawlerDrawerPoll(500);
    } catch (err) {
      c.busy = false;
      if (store.drawer && String(store.drawer.artistId) === id) {
        c.formError = (err && err.message) || '移出爬虫列表失败，请稍后重试';
        renderDrawerKeepScroll();
        startCrawlerDrawerPoll(1500);
      }
      showToast((err && err.message) || '移出爬虫列表失败，请稍后重试', 'error');
    }
  }

  /* ======================================================================
     Part 4：路由、数据加载、全局事件、轮询与启动
  ====================================================================== */

  function routeFromHash() {
    const raw = String(location.hash || '');
    if (!raw || raw === '#') return 'home';
    if (raw === '#main') return null;
    const m = raw.match(/^#\/?([A-Za-z0-9_-]+)/);
    const key = m ? m[1] : '';
    return Object.prototype.hasOwnProperty.call(ROUTE_META, key) ? key : null;
  }

  // 导航已改为顶栏横向菜单：窄屏换行/横向滚动全部交给 CSS，不再有汉堡按钮与蒙层。
  // 保留 closeMobileNav()/toggleMobileNav() 作为无副作用兼容入口（旧 action 与 ESC 仍可安全调用）。
  function closeMobileNav() {
    const app = document.getElementById('app');
    if (app) app.classList.remove('nav-open');
    const btns = document.querySelectorAll('[data-action="toggle-mobile-nav"]');
    for (let i = 0; i < btns.length; i++) btns[i].setAttribute('aria-expanded', 'false');
  }

  function toggleMobileNav() {
    closeMobileNav();
  }

  function scrollMainTop(smooth) {
    const main = document.getElementById('main');
    if (main) {
      try { main.scrollTo({ top: 0, behavior: smooth ? 'smooth' : 'auto' }); } catch (e) { main.scrollTop = 0; }
    }
    try { window.scrollTo({ top: 0, behavior: smooth ? 'smooth' : 'auto' }); } catch (e2) { window.scrollTo(0, 0); }
  }

  function applyRoute(route, opts) {
    const next = Object.prototype.hasOwnProperty.call(ROUTE_META, route) ? route : 'home';
    const changed = store.route !== next;
    store.route = next;
    clearCrawlerPagePoll();
    closeMobileNav();
    if ((!opts || opts.scroll !== false) && changed) scrollMainTop(false);
    renderChrome();
    renderCurrentView();
  }

  function navigate(target) {
    let hash = String(target == null ? '' : target);
    if (hash.charAt(0) !== '#') hash = '#' + hash;
    const m = hash.match(/^#\/?([A-Za-z0-9_-]+)/);
    const route = m && Object.prototype.hasOwnProperty.call(ROUTE_META, m[1]) ? m[1] : 'home';
    const canonical = '#/' + route;
    if (location.hash === canonical) {
      applyRoute(route, { scroll: false });
      return;
    }
    location.hash = canonical;
  }

  function catalogErrorBlock(message) {
    return `<div class="empty-state st-load-error">
      <span class="empty-icon">${icon('alert-triangle')}</span>
      <h3>暂时无法读取馆藏</h3>
      <p>${esc(message || '本地档案文件正在被更新，或数据服务暂时不可用。请稍后重试。')}</p>
      <button type="button" class="hm-btn hm-btn-primary hm-btn-sm" data-action="reload-catalog">${icon('rotate-ccw', 'icon-sm')}<span>重新读取馆藏</span></button>
    </div>`;
  }

  function renderCurrentView() {
    const main = document.getElementById('main');
    if (!main) return;
    const route = store.route || 'home';
    let html = '';
    if (route === 'crawler') {
      html = renderCrawlerView();
    } else if (route === 'eagle') {
      if (!store.eagleLoaded && !store.eagle) html = loadingBlock('正在连接 Eagle 档案…');
      else html = renderEagleView();
    } else if (route === 'settings') {
      if (!store.settingsLoaded && !store.settings && !store.settingsLoadError) html = loadingBlock('正在读取同步设置…');
      else html = renderSettingsView();
    } else if (route === 'following') {
      main.innerHTML = '<div id="followingRoot" class="following-view" data-testid="following-root" aria-label="关注列表"></div>';
      const followingRoot = document.getElementById('followingRoot');
      if (followingRoot && window.FollowingUI && typeof window.FollowingUI.mount === 'function') {
        window.FollowingUI.mount(followingRoot, {
          openArtist: openArtistDrawer,
          refreshCatalog: refreshCatalogAfterMutation,
          toast: showToast
        });
        if (window.FollowingUI.patchSidebarBadge) window.FollowingUI.patchSidebarBadge();
      } else if (followingRoot) {
        followingRoot.innerHTML = '<div class="fg-state"><span class="fg-state-title">关注列表脚本未加载</span><p class="fg-state-desc">请刷新页面重试；若问题持续，请确认 /static/following.js 可访问。</p></div>';
      }
      return;
    } else if (!store.catalog.loaded) {
      if (store.catalog.error) html = catalogErrorBlock(store.catalog.error);
      else html = loadingBlock(route === 'artists' ? '正在读取画师档案…' : '正在展开馆藏首页…');
    } else if (route === 'artists') {
      html = renderArtistsView();
    } else {
      html = renderHomeView();
    }
    main.innerHTML = html;
    if (route === 'crawler') afterCrawlerViewRender();
  }

  async function loadCatalog() {
    if (store.catalog.promise) return store.catalog.promise;
    store.catalog.loading = true;
    store.catalog.error = null;
    const p = api('/api/artists').then(function (res) {
      loadCatalogIntoStore(res);
      store.catalog.loaded = true;
      store.catalog.error = null;
    }, function (err) {
      store.catalog.error = (err && err.message) || '无法连接本地服务。';
      throw err;
    }).then(function () {
      store.catalog.loading = false;
      store.catalog.promise = null;
    }, function (err) {
      store.catalog.loading = false;
      store.catalog.promise = null;
      throw err;
    });
    store.catalog.promise = p;
    return p;
  }

  async function reloadCatalog() {
    if (store.catalog.loading) return;
    store.catalog.error = null;
    renderCurrentView();
    try {
      await loadCatalog();
    } catch (e) {
      showToast((e && e.message) || '重新读取馆藏失败', 'error');
    }
    renderCurrentView();
    renderChrome();
    if (window.FollowingUI && typeof window.FollowingUI.syncInbox === 'function') {
      try { window.FollowingUI.syncInbox(); } catch (e) { /* 关注收件箱同步失败静默 */ }
    }
  }

  async function refreshStatuses(forceDraft) {
    const wasDirty = store.settingsDraft ? !!settingsSaveState().dirty : false;
    const crawlerWasRunning = isCrawlerBusy();
    const settingsTask = api('/api/settings').then(function (res) {
      store.settings = res;
      store.settingsLoaded = true;
      store.settingsLoadError = null;
      if (forceDraft || !store.settingsDraft || !wasDirty) {
        store.settingsDraft = settingsDraftFrom(res);
        store.settingsErrors = {};
      }
    }, function (err) {
      store.settingsLoadError = (err && err.message) || '读取设置失败。';
      if (store.settings) store.settingsLoaded = true;
    });
    const syncTask = api('/api/sync/status').then(function (res) {
      store.sync = res;
      store.syncLoaded = true;
    }, function () {
      if (store.sync) store.syncLoaded = true;
    });
    const eagleTask = api('/api/eagle/status').then(function (res) {
      store.eagle = res;
      store.eagleLoaded = true;
      store.eagleError = null;
    }, function (err) {
      store.eagleError = (err && err.message) || '读取 Eagle 状态失败。';
      store.eagleLoaded = true;
    });
    const crawlerTask = api('/api/crawler/status').then(function (res) {
      mergeCrawlerRuntime(res);
      if (crawlerWasRunning && !res.running && !(res.eagle && res.eagle.running)) {
        store.crawler.loaded = false;
        loadCatalog().catch(function () { /* 下次刷新恢复 */ });
      }
    }, function () { /* 保持旧状态 */ });
    const authTask = loadCrawlerAuth(true).catch(function () { /* 保持旧状态 */ });
    await Promise.all([settingsTask, syncTask, eagleTask, crawlerTask, authTask]);
  }

  function isInputFocusedInMain() {
    const ae = document.activeElement;
    if (!ae || !ae.closest) return false;
    if (!ae.closest('#main')) return false;
    const tag = ae.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
  }

  function statusSignature() {
    const sync = store.sync ? {
      running: !!store.sync.running,
      last_run: store.sync.last_run || '',
      started_at: store.sync.started_at || '',
      finished_at: store.sync.finished_at || '',
      ok: store.sync.ok,
      exit_code: store.sync.exit_code,
      message: store.sync.message || ''
    } : null;
    const eagle = store.eagle ? {
      available: store.eagle.available,
      state: store.eagle.state ? {
        last_sync: store.eagle.state.last_sync || '',
        items_imported: store.eagle.state.items_imported,
        folders: asArray(store.eagle.state.folders).length
      } : null,
      sync: store.eagle.sync ? {
        running: !!store.eagle.sync.running,
        last_run: store.eagle.sync.last_run || '',
        ok: store.eagle.sync.ok
      } : null
    } : null;
    const settings = store.settings ? {
      enabled: !!store.settings.enabled,
      next_run: store.settings.next_run || '',
      last_run: store.settings.last_run || '',
      interval_hours: store.settings.interval_hours,
      sources: asArray(store.settings.sources),
      sync_eagle: !!store.settings.sync_eagle
    } : null;
    const crawler = (store.crawler && store.crawler.data) ? {
      running: !!store.crawler.data.running,
      started_at: store.crawler.data.started_at || '',
      finished_at: store.crawler.data.finished_at || '',
      last_error: store.crawler.data.last_error || ''
    } : null;
    return JSON.stringify({ sync: sync, eagle: eagle, settings: settings, crawler: crawler });
  }

  function schedulePoll(delay) {
    if (store.poll.timer) { clearTimeout(store.poll.timer); store.poll.timer = null; }
    store.poll.timer = setTimeout(function () {
      store.poll.timer = null;
      pollTick();
    }, Math.max(1000, Number(delay) || 12000));
  }

  async function pollTick() {
    if (store.poll.busy) { schedulePoll(5000); return; }
    if (document.hidden) { schedulePoll(15000); return; }
    store.poll.busy = true;
    const before = statusSignature();
    const wasRunning = isSyncRunning() || isEagleRunning() || isCrawlerBusy();
    try {
      await refreshStatuses(false);
      const running = isSyncRunning() || isEagleRunning() || isCrawlerBusy();
      const changed = before !== statusSignature();
      let reloaded = false;
      const lastRun = (store.sync && store.sync.last_run) || '';
      if (!running && lastRun && lastRun !== (store.poll.homeSig || '')) {
        try {
          await loadCatalog();
          store.poll.homeSig = lastRun;
          reloaded = true;
        } catch (e) { /* 保持旧数据，等待下轮或手动刷新 */ }
      }
      const overlayOpen = !!(store.drawer || store.lightbox || store.modal);
      if (!overlayOpen) {
        const route = store.route || 'home';
        if (route === 'settings') {
          const dirty = !!(store.settingsDraft && settingsSaveState().dirty);
          const editing = isInputFocusedInMain();
          if (!dirty && !editing && (changed || reloaded)) {
            renderCurrentView();
          } else {
            const box = document.getElementById('syncActivity');
            if (box) box.innerHTML = syncActivityHTML();
            const act = document.querySelector('.st-activity-updated');
            const info = getSyncInfo();
            if (act) act.textContent = info.lastTick ? '最近检查 ' + fmtDateTime(info.lastTick) : '状态来自本地服务';
          }
        } else if (changed || reloaded) {
          if (!isInputFocusedInMain() || route === 'home') renderCurrentView();
        }
      }
      if (changed || reloaded || wasRunning !== running) renderChrome();
      store.poll.busy = false;
      schedulePoll(running ? 2500 : 12000);
    } catch (e) {
      store.poll.busy = false;
      schedulePoll(15000);
    }
  }

  async function manualRefresh(kind) {
    if (store.actionBusy.refresh) return;
    store.actionBusy.refresh = true;
    const dirtyBefore = store.settingsDraft ? !!settingsSaveState().dirty : false;
    renderCurrentView();
    renderChrome();
    let errMsg = '';
    try {
      if (kind === 'eagle') {
        try {
          const res = await api('/api/eagle/status');
          store.eagle = res; store.eagleLoaded = true; store.eagleError = null;
        } catch (e) {
          errMsg = (e && e.message) || '刷新 Eagle 状态失败。';
          store.eagleError = errMsg; store.eagleLoaded = true;
        }
      } else if (kind === 'sync') {
        try {
          const res = await api('/api/sync/status');
          store.sync = res; store.syncLoaded = true;
        } catch (e) {
          errMsg = (e && e.message) || '刷新同步状态失败。';
        }
      } else {
        await refreshStatuses(!dirtyBefore);
        if (store.settingsLoadError) errMsg = store.settingsLoadError;
        else if (store.eagleError) errMsg = store.eagleError;
      }
      if (kind !== 'eagle') {
        const lastRun = (store.sync && store.sync.last_run) || '';
        if (!isSyncRunning() && lastRun && lastRun !== (store.poll.homeSig || '')) {
          try { await loadCatalog(); store.poll.homeSig = lastRun; } catch (e) { /* noop */ }
        }
      }
      store.actionBusy.refresh = false;
      renderCurrentView();
      renderChrome();
      if (errMsg) showToast(errMsg, 'error'); else showToast('状态已刷新', 'ok');
    } catch (e) {
      store.actionBusy.refresh = false;
      renderCurrentView();
      renderChrome();
      showToast((e && e.message) || '刷新失败，请稍后重试', 'error');
    }
  }

  /* 顶栏刷新：馆藏与同步/Eagle/爬虫状态一起重读（全为只读 GET）。
     与其它刷新入口共用 actionBusy.refresh，保证图标转圈、按钮禁用与防并发。 */
  async function reloadCatalogAndStatuses() {
    if (store.actionBusy.refresh) return;
    store.actionBusy.refresh = true;
    renderChrome();
    const dirtyBefore = store.settingsDraft ? !!settingsSaveState().dirty : false;
    let errMsg = '';
    try {
      await Promise.all([
        loadCatalog().catch(function (e) {
          errMsg = (e && e.message) || '重新读取馆藏失败';
        }),
        refreshStatuses(!dirtyBefore)
      ]);
      if (!errMsg && store.settingsLoadError) errMsg = store.settingsLoadError;
      else if (!errMsg && store.eagleError) errMsg = store.eagleError;
    } catch (e) {
      errMsg = (e && e.message) || '刷新失败，请稍后重试';
    }
    store.actionBusy.refresh = false;
    renderCurrentView();
    renderChrome();
    if (window.FollowingUI && typeof window.FollowingUI.syncInbox === 'function') {
      try { window.FollowingUI.syncInbox(); } catch (e) { /* 关注收件箱同步失败静默 */ }
    }
    if (errMsg) showToast(errMsg, 'error'); else showToast('已刷新', 'ok');
  }

  async function startSync() {
    if (isCrawlerBusy()) {
      showToast('爬虫抓取正在运行中，请稍候再试', 'info');
      return;
    }
    if (isSyncRunning() || store.actionBusy.sync) {
      showToast(isSyncRunning() ? '同步任务正在运行中，请稍候…' : '正在启动同步…', 'info');
      return;
    }
    store.actionBusy.sync = true;
    renderCurrentView();
    renderChrome();
    try {
      const res = await api('/api/sync', { method: 'POST' });
      try {
        store.sync = await api('/api/sync/status');
        store.syncLoaded = true;
      } catch (e) {
        if (res && res.sync) { store.sync = Object.assign({}, store.sync || {}, res.sync); store.syncLoaded = true; }
      }
      store.actionBusy.sync = false;
      renderCurrentView();
      renderChrome();
      showToast((res && res.message) || '同步任务已启动，正在后台运行…', 'ok');
      schedulePoll(1500);
    } catch (e) {
      store.actionBusy.sync = false;
      renderCurrentView();
      renderChrome();
      showToast((e && e.message) || '启动同步失败，请稍后重试', 'error');
    }
  }

  async function startEagleSync() {
    if (isCrawlerBusy()) {
      showToast('爬虫抓取正在运行中，请稍候再试', 'info');
      return;
    }
    if (isEagleRunning() || store.actionBusy.eagle) {
      showToast(isEagleRunning() ? 'Eagle 同步正在运行中，请稍候…' : '正在启动 Eagle 同步…', 'info');
      return;
    }
    store.actionBusy.eagle = true;
    renderCurrentView();
    renderChrome();
    try {
      const res = await api('/api/eagle/sync', { method: 'POST' });
      try {
        store.eagle = await api('/api/eagle/status');
        store.eagleLoaded = true;
        store.eagleError = null;
      } catch (e2) { /* 状态会由轮询补上 */ }
      store.actionBusy.eagle = false;
      renderCurrentView();
      renderChrome();
      showToast((res && res.message) || 'Eagle 同步已启动，正在轮询状态…', 'ok');
      schedulePoll(1500);
    } catch (e) {
      store.actionBusy.eagle = false;
      renderCurrentView();
      renderChrome();
      showToast((e && e.message) || '启动 Eagle 同步失败，请稍后重试', 'error');
    }
  }

  function updateArtistsResultsOnly() {
    const box = document.getElementById('artistsResults');
    if (!box) return;
    const items = filteredArtists();
    box.innerHTML = artistsResultsHTML(items);
    const c = document.getElementById('artistsCount');
    if (c) c.textContent = fmtInt(items.length);
    const meta = document.querySelector('.av-result-meta');
    if (meta) meta.innerHTML = artistsResultMetaHTML();
    const clear = document.querySelector('.av-search-clear');
    if (clear) clear.classList.toggle('is-hidden', !store.filters.q);
  }

  function updateEagleFoldersOnly() {
    const state = eagleStateData();
    const folders = asArray(state && state.folders);
    const q = String(store.eagleFolderQuery || '').trim().toLowerCase();
    let matched = folders.length;
    if (q) {
      matched = folders.filter(function (f) {
        const a = eagleFolderArtist(f);
        return [f.name, f.category, f.artist_id, a && a.name, a && a.main_tag].filter(Boolean).join(' ').toLowerCase().indexOf(q) >= 0;
      }).length;
    }
    const list = document.getElementById('eagleFolderList');
    if (list) list.innerHTML = eagleFolderRowsHTML();
    const label = document.getElementById('eagleFolderCountLabel');
    if (label) label.textContent = q ? ('匹配 ' + fmtInt(matched) + ' / ' + fmtInt(folders.length) + ' 个') : ('共 ' + fmtInt(folders.length) + ' 个文件夹');
    const clear = document.querySelector('.eg-search-clear');
    if (clear) clear.classList.toggle('is-hidden', !q);
  }

  function updateSettingsIntervalUI() {
    const d = ensureSettingsDraft();
    const save = settingsSaveState();
    const errors = save.errors || {};
    const saving = !!store.settingsSaving;
    const saveBtn = document.getElementById('settingsSaveBtn');
    if (saveBtn) saveBtn.disabled = (!save.valid || !save.dirty || saving);
    const resetBtn = document.getElementById('settingsResetBtn');
    if (resetBtn) resetBtn.disabled = ((!save.dirty && !Object.keys(errors).length) || saving);
    const derived = document.getElementById('settingsIntervalDerived');
    if (derived) derived.textContent = intervalDerivedText(d.interval);
    const errEl = document.querySelector('[data-error-for="interval"]');
    if (errEl) { errEl.hidden = !errors.interval; errEl.textContent = errors.interval || ''; }
    const input = document.getElementById('settingsInterval');
    if (input) {
      input.classList.toggle('is-invalid', !!errors.interval);
      input.setAttribute('aria-invalid', errors.interval ? 'true' : 'false');
    }
    const hint = document.getElementById('settingsDirtyHint');
    if (hint) {
      hint.className = 'dirty-hint' + (saving ? ' is-saving' : (Object.keys(errors).length ? ' is-invalid' : (save.dirty ? ' is-dirty' : ' is-clean')));
      hint.innerHTML = icon(saving ? 'refresh' : (Object.keys(errors).length ? 'alert-triangle' : (save.dirty ? 'clock' : 'check')), 'icon-xs' + (saving ? ' is-spin' : '')) + ' ' + esc(saving ? '正在保存设置…' : (Object.keys(errors).length ? '请先修正表单中的错误' : (save.dirty ? '有未保存的修改' : '已与服务器同步')));
    }
  }

  function handleSettingChange(el) {
    const key = el.getAttribute('data-setting');
    const d = ensureSettingsDraft();
    if (key === 'safe_mode' && isCrawlerBusy()) {
      d.safe_mode = (store.settings && typeof store.settings.safe_mode === 'boolean') ? !!store.settings.safe_mode : true;
      showToast('爬虫任务进行中，请稍后再切换年龄筛选', 'info');
      renderCurrentView();
      renderChrome();
      return;
    }
    if (key === 'enabled') d.enabled = !!el.checked;
    else if (key === 'sync_eagle') d.sync_eagle = !!el.checked;
    else if (key === 'safe_mode') d.safe_mode = !!el.checked;
    else if (key === 'source') {
      const value = el.value;
      const idx = d.sources.indexOf(value);
      if (el.checked) { if (idx < 0) d.sources.push(value); }
      else if (idx >= 0) d.sources.splice(idx, 1);
    } else {
      return;
    }
    store.settingsErrors = {};
    renderCurrentView();
    if (key === 'safe_mode') {
      if (store.crawler && store.crawler.data) store.crawler.data.safe_mode = d.safe_mode;
      renderChrome();
      saveSettings();
      return;
    }
    let target = null;
    if (key === 'source') {
      const all = document.querySelectorAll('[data-setting="source"]');
      for (let i = 0; i < all.length; i++) { if (all[i].value === el.value) { target = all[i]; break; } }
    } else {
      target = document.querySelector('[data-setting="' + key + '"]');
    }
    if (target) { try { target.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
  }

  async function saveSettings() {
    if (store.settingsSaving) return;
    const st = settingsSaveState();
    if (!st.valid) {
      store.settingsErrors = st.errors || {};
      updateSettingsIntervalUI();
      showToast('请先修正设置中的错误', 'error');
      return;
    }
    if (!st.dirty) { showToast('没有需要保存的改动', 'info'); return; }
    store.settingsSaving = true;
    store.settingsErrors = {};
    renderCurrentView();
    renderChrome();
    try {
      const res = await api('/api/settings', { method: 'POST', body: st.patch });
      store.settings = res;
      store.settingsLoaded = true;
      store.settingsLoadError = null;
      store.settingsDraft = settingsDraftFrom(res);
      store.settingsErrors = {};
      store.settingsSaving = false;
      await refreshStatuses(true);
      renderCurrentView();
      renderChrome();
      showToast((res && res.message) || '设置已保存', 'ok');
      schedulePoll(4000);
    } catch (e) {
      store.settingsSaving = false;
      if (store.settingsDraft && store.settings && typeof store.settings.safe_mode === 'boolean') {
        store.settingsDraft.safe_mode = !!store.settings.safe_mode;
      }
      renderCurrentView();
      renderChrome();
      showToast((e && e.message) || '保存设置失败，请稍后重试', 'error');
    }
  }

  function resetSettings() {
    if (store.settingsSaving) return;
    store.settingsDraft = settingsDraftFrom(store.settings || {});
    store.settingsErrors = {};
    renderCurrentView();
    showToast('已恢复为服务器上的设置', 'info');
  }

  function dispatchAction(action, el) {
    Promise.resolve().then(function () { return runAction(action, el); }).catch(function (err) {
      showToast((err && err.message) || '操作失败，请稍后重试', 'error');
    });
  }

  async function runAction(action, el) {
    const val = function (name) { return el.getAttribute('data-' + name) || ''; };
    if (action.indexOf('copy-') === 0) { handleCopyAction(action, el); return; }
    switch (action) {
      case 'toggle-mobile-nav': toggleMobileNav(); return;
      case 'close-mobile-nav': closeMobileNav(); return;
      case 'open-artist': openArtistDrawer(val('id')); return;
      case 'open-import': openImportModal(); return;
      case 'open-lightbox': {
        const scope = val('scope');
        if (scope === 'drawer') openDrawerLightbox(val('artist-id'), parseInt(val('index'), 10) || 0);
        else openHomeLightbox(val('uid'));
        return;
      }
      case 'close-lightbox': closeLightboxNow(); return;
      case 'lightbox-prev': lightboxStep(-1); return;
      case 'lightbox-next': lightboxStep(1); return;
      case 'lightbox-open-artist': lightboxOpenArtist(val('artist-id') || val('id')); return;
      case 'close-modal': closeModal(); return;
      case 'modal-cancel': if (typeof modalCancel === 'function') modalCancel(); else closeModal(); return;
      case 'modal-confirm': modalConfirm(); return;
      case 'open-crawler-work': openCrawlerWorkViewer(val('artist-id'), parseInt(val('index'), 10)); return;
      case 'open-url': openExternal(val('url')); return;
      case 'refresh-all': await reloadCatalogAndStatuses(); return;
      case 'run-crawler': startCrawlerJob(''); return;
      case 'reload-crawler-page': reloadCrawlerPage(); return;
      case 'refresh-crawler': startCrawlerJob(val('id')); return;
      case 'crawler-show-all-works': showAllCrawlerWorks(); return;
      case 'remove-from-crawler': removeFromCrawler(false, val('id')); return;
      case 'crawler-remove': removeFromCrawler(true, val('id') || (store.drawer && store.drawer.artistId)); return;
      case 'crawler-row-add': crawlerRowAdd(); return;
      case 'crawler-row-remove': crawlerRowRemove(parseInt(val('row'), 10)); return;
      case 'crawler-row-crawl': crawlerRowCrawl(parseInt(val('row'), 10)); return;
      case 'quick-delete-artist': quickDeleteArtist(val('id'), false); return;
      case 'delete-artist-from-drawer': quickDeleteArtist(val('id') || (store.drawer && store.drawer.artistId), true); return;
      case 'delete-custom-link': deleteCustomLink(parseInt(val('index'), 10) || 0); return;
      case 'import-another': importAnother(); return;
      case 'import-open-artist': importOpenArtist(val('id')); return;
      case 'import-open-existing': {
        const id = val('id');
        closeModal();
        if (id) openArtistDrawer(id);
        return;
      }
      case 'reload-catalog': reloadCatalog(); return;
      case 'refresh-settings': manualRefresh('all'); return;
      case 'refresh-sync': manualRefresh('sync'); return;
      case 'refresh-eagle': manualRefresh('eagle'); return;
      case 'trigger-sync': startSync(); return;
      case 'trigger-eagle-sync': startEagleSync(); return;
      case 'save-settings': saveSettings(); return;
      case 'reset-settings': resetSettings(); return;
      case 'settings-preset': {
        const d = ensureSettingsDraft();
        d.interval = val('value');
        store.settingsErrors = {};
        renderCurrentView();
        renderChrome();
        return;
      }
      case 'clear-artists-search': {
        store.filters.q = '';
        store.filterError = '';
        renderCurrentView();
        const input = document.getElementById('artistsSearch');
        if (input) { try { input.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
        return;
      }
      case 'reset-artist-filters': {
        resetFilters();
        store.filterError = '';
        renderCurrentView();
        return;
      }
      case 'set-artist-main': {
        const prevMain = store.filters.main || '全部';
        const nextMain = val('value') || '全部';
        if (window.Subcats) window.Subcats.handleMainClick(prevMain, nextMain);
        store.filters.main = nextMain;
        store.filters.tag = '全部';
        store.filterError = '';
        renderCurrentView();
        const subOpenNow = !!(nextMain === '插画师' && window.Subcats && window.Subcats.getState().panelOpen);
        let focusSel;
        if (subOpenNow) focusSel = '#artistSubpanel .av-subchip:not([disabled])';
        else {
          let escMain = nextMain.replace(/["\\\]\[#.:>+~*^$|={},()\s]/g, '\\$&');
          focusSel = '.av-rail-list [data-action="set-artist-main"][data-value="' + escMain + '"]';
        }
        const fe = document.querySelector(focusSel);
        if (fe) { try { fe.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
        return;
      }
      case 'set-artist-tag': {
        store.filters.tag = val('value') || '全部';
        store.filterError = '';
        renderCurrentView();
        return;
      }
      case 'toggle-subtag': {
        if (!window.Subcats) return;
        window.Subcats.toggleSubtag(val('subtag'));
        store.filterError = '';
        renderCurrentView();
        window.Subcats.focusAfterToggle(val('subtag'));
        return;
      }
      case 'clear-subtags': {
        if (!window.Subcats) return;
        window.Subcats.clearSelected();
        store.filterError = '';
        renderCurrentView();
        window.Subcats.focusAfterClear();
        return;
      }
      case 'subcats-reload': {
        if (window.Subcats) window.Subcats.retryCategories();
        return;
      }
      case 'dsh-classify-run': {
        if (window.Subcats) window.Subcats.dshRun('unclassified');
        return;
      }
      case 'dsh-classify-missing': {
        if (window.Subcats) window.Subcats.dshRun('missing_subtags');
        return;
      }
      case 'dsh-classify-cancel': {
        if (window.Subcats) window.Subcats.dshCancel();
        return;
      }
      case 'drawer-toggle-subtag': {
        drawerToggleSubtag(val('subtag'));
        return;
      }
      case 'drawer-add-subtag-custom': {
        drawerAddCustomSubtag();
        return;
      }
      case 'clear-eagle-folder-search': {
        store.eagleFolderQuery = '';
        renderCurrentView();
        const input = document.getElementById('eagleFolderSearch');
        if (input) { try { input.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
        return;
      }
      case 'edit-artist': {
        if (store.drawer && store.drawer.artist && !store.drawer.editing) {
          if (typeof drawerStartEdit === 'function') drawerStartEdit();
        }
        return;
      }
      case 'cancel-edit': requestCancelEdit(); return;
      case 'drawer-reset': drawerResetDraft(); return;
      case 'close-drawer': requestCloseDrawer(); return;
      case 'retry-drawer': {
        const id = store.drawer && store.drawer.artistId;
        if (id) openArtistDrawer(id);
        return;
      }
      case 'drawer-view-works': drawerScrollToWorks(); return;
      case 'drawer-view-crawler': drawerScrollToCrawlerWorks(); return;
      case 'drawer-open-eagle': drawerOpenEagle(); return;
      case 'eagle-folder-open': openEagleFolderModal(val('artist-id')); return;
      case 'eagle-folder-choose': chooseEagleFolder(val('folder-id')); return;
      case 'eagle-folder-confirm': await saveEagleFolderBinding(); return;
      case 'eagle-folder-unlink': await unlinkEagleFolder(val('artist-id')); return;
      case 'eagle-folder-reload': {
        const mm = store.modal;
        if (mm && mm.type === 'eagle-folder') {
          mm.loading = true;
          mm.error = '';
          renderModal();
          ensureEagleFolders(true).then(function () { refreshEagleFolderModalAfterLoad(store.eagleFolders); }, function (err) {
            const m2 = store.modal;
            if (m2 && m2.type === 'eagle-folder') { m2.loading = false; m2.error = eagleFolderErrorText(err); renderModal(); showToast(m2.error, 'error'); }
          });
        }
        return;
      }
      case 'eagle-folder-modal-clear-search': {
        const mm = store.modal;
        if (mm && mm.type === 'eagle-folder') {
          mm.search = '';
          const inp = document.getElementById('eagleFolderModalSearch');
          if (inp) { inp.value = ''; try { inp.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
          updateEagleFolderModalListOnly();
        }
        return;
      }
      case 'crawler-auth-save': await saveCrawlerAuth(); return;
      case 'crawler-auth-clear': await clearCrawlerAuth(val('platform')); return;
      case 'crawler-auth-login': await startCrawlerAuthLogin(val('platform')); return;
      case 'crawler-auth-login-retry': await startCrawlerAuthLogin(val('platform')); return;
      case 'crawler-auth-login-cancel': await cancelCrawlerAuthLogin(); return;
      case 'crawler-auth-login-close': closeCrawlerLoginModal(); return;
      case 'drawer-add-style-input': drawerAddFromInput('style'); return;
      case 'drawer-add-tag-input': drawerAddFromInput('tag'); return;
      case 'drawer-remove-style': drawerRemoveTagValue('style', val('value')); return;
      case 'drawer-remove-tag': drawerRemoveTagValue('tag', val('value')); return;
      case 'drawer-suggest-style': drawerAddTagValue('style', val('value')); return;
      case 'drawer-suggest-tag': drawerAddTagValue('tag', val('value')); return;
      default:
        console.warn('[画师档案库] 未处理的动作：' + action);
    }
  }

  function onDocumentClick(ev) {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('.nav-item, .brand')) closeMobileNav();
    const externalLink = t.closest('a[data-external="1"], a[target="_blank"]');
    if (externalLink && !t.closest('[data-action]')) {
      ev.preventDefault();
      openExternal(externalLink.getAttribute('href') || externalLink.getAttribute('data-url') || '');
      return;
    }
    const el = t.closest('[data-action]');
    if (!el) return;
    const action = el.getAttribute('data-action');
    if (!action || action === 'lightbox-source-link') return;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    ev.preventDefault();
    dispatchAction(action, el);
  }

  function onDocumentSubmit(ev) {
    const form = ev.target;
    if (!form || !form.getAttribute) return;
    const id = form.id || '';
    const kind = form.getAttribute('data-form') || '';
    if (id === 'importForm' || kind === 'import') {
      ev.preventDefault();
      submitImport();
    } else if (id === 'drawerEditForm' || kind === 'drawer-edit') {
      ev.preventDefault();
      saveArtistDraft();
    } else if (kind === 'drawer-crawler') {
      ev.preventDefault();
      submitCrawlerForm(form);
    } else if (kind === 'custom-link') {
      ev.preventDefault();
      submitCustomLinkForm(form);
    }
  }

  function onDocumentInput(ev) {
    const el = ev.target;
    if (!el || !el.getAttribute) return;
    if (el.id === 'eagleFolderModalSearch') {
      const m = store.modal;
      if (m && m.type === 'eagle-folder') { m.search = el.value || ''; updateEagleFolderModalListOnly(); }
      return;
    }
    const cookieKey = el.getAttribute('data-cookie-input');
    if (cookieKey) {
      store.crawlerAuthInputs[cookieKey] = el.value || '';
      updateCrawlerAuthButtons();
      return;
    }
    const filter = el.getAttribute('data-filter');
    if (filter === 'artists-q') {
      store.filters.q = el.value || '';
      store.filterError = '';
      updateArtistsResultsOnly();
      return;
    }
    if (filter === 'eagle-folder-search') {
      store.eagleFolderQuery = el.value || '';
      updateEagleFoldersOnly();
      return;
    }
    if (el.getAttribute('data-setting') === 'interval') {
      const d = ensureSettingsDraft();
      d.interval = el.value;
      store.settingsErrors = {};
      updateSettingsIntervalUI();
      return;
    }
    if (el.hasAttribute('data-drawer-subtag-input')) return;
    const drawerField = el.getAttribute('data-drawer-field');
    if (drawerField) {
      drawerApplyInputField(drawerField, el.value);
      return;
    }
    const crawlerTargetRow = el.getAttribute('data-crawler-row-target');
    if (crawlerTargetRow != null) {
      const rowEl = el.closest ? el.closest('[data-crawler-row]') : null;
      const rowIdx = rowEl ? rowEl.getAttribute('data-crawler-row') : crawlerTargetRow;
      drawerCrawlerApplyRow(rowIdx, 'target', el.value);
      return;
    }
    const linkField = el.getAttribute('data-link-field');
    if (linkField) {
      const d = store.drawer;
      if (d && d.linkDraft) {
        d.linkDraft[linkField] = el.value || '';
        d.linkError = '';
      }
      return;
    }
    if (el.getAttribute('data-import-field') === 'url' && store.modal && store.modal.type === 'import') {
      store.modal.url = el.value || '';
    }
  }

  function onDocumentChange(ev) {
    const el = ev.target;
    if (!el || !el.getAttribute) return;
    if (el.getAttribute('data-eagle-artist-select') != null) {
      const m = store.modal;
      if (m && m.type === 'eagle-folder') {
        const aid = el.value || '';
        const a = aid ? eagleArtistById(aid) : null;
        const linked = a ? eagleLinkedFolder(a) : null;
        m.artistId = aid;
        m.artistName = a ? (a.name || '') : '';
        m.folderId = linked ? String(linked.id || '') : '';
        m.selectedFolderId = linked ? String(linked.id || '') : '';
        m.error = '';
        renderModal();
        focusEagleFolderModal();
      }
      return;
    }
    const crawlerSiteRow = el.getAttribute('data-crawler-row-site');
    if (crawlerSiteRow != null) {
      const rowEl = el.closest ? el.closest('[data-crawler-row]') : null;
      const rowIdx = rowEl ? rowEl.getAttribute('data-crawler-row') : crawlerSiteRow;
      drawerCrawlerApplyRow(rowIdx, 'site', el.value);
      return;
    }
    const setting = el.getAttribute('data-setting');
    if (setting) {
      if (setting === 'interval') {
        const d = ensureSettingsDraft();
        d.interval = el.value;
        updateSettingsIntervalUI();
      } else {
        handleSettingChange(el);
      }
      return;
    }
    const filter = el.getAttribute('data-filter');
    if (filter === 'artists-platform') {
      store.filters.platform = el.value || '全部';
      store.filterError = '';
      renderCurrentView();
      return;
    }
    if (filter === 'artists-sort') {
      store.filters.sort = el.value || 'order';
      renderCurrentView();
      return;
    }
    const drawerField = el.getAttribute('data-drawer-field');
    if (drawerField === 'main_tag') {
      const d = store.drawer;
      if (d && d.draft && d.editing) {
        d.draft.main_tag = el.value || '其他';
        d.editError = '';
        renderDrawer();
      }
      return;
    }
    if (el.getAttribute('data-import-field') === 'url' && store.modal && store.modal.type === 'import') {
      store.modal.url = el.value || '';
    }
  }

  function onDocumentKeydown(ev) {
    // 爬取作品大图查看器打开时由它自己处理键盘；不要和它抢 Esc / 方向键。
    if (ev.defaultPrevented) return;
    const cv = window.CrawlerViewer;
    if (cv && typeof cv.isOpen === 'function') {
      let viewerOpen = false;
      try { viewerOpen = !!cv.isOpen(); } catch (err) { viewerOpen = false; }
      if (viewerOpen) {
        /* 焦点被抽屉轮询刷新抢回后台时，查看器内部的 Esc 处理会忽略按键；
           这里在查看器确实打开时兜底关闭，避免 Esc 被抽屉/页面误吃。 */
        if (ev.key === 'Escape' && typeof cv.close === 'function') {
          try { cv.close(); } catch (errClose) { /* noop */ }
          ev.preventDefault();
        }
        return;
      }
    }
    const key = ev.key;
    const t = ev.target;
    if (key === 'Enter' && t && t.getAttribute && t.getAttribute('data-crawler-row-target') != null) {
      ev.preventDefault();
      normalizeCrawlerTargetField(t);
      return;
    }
    if (key === 'Escape') {
      /* 软件内登录提示窗：Esc 仅隐藏弹窗（登录仍在后台继续），不关闭背后的抽屉/弹窗。 */
      if (document.querySelector('#crawlerLoginRoot .login-layer')) {
        ev.preventDefault();
        closeCrawlerLoginModal();
        return;
      }
      if (store.modal) {
        ev.preventDefault();
        if (store.modal.type === 'import' && store.modal.submitting) { showToast('正在导入画师，请稍候…', 'info'); return; }
        if (typeof modalCancel === 'function') modalCancel(); else closeModal();
        return;
      }
      if (store.lightbox) { ev.preventDefault(); closeLightboxNow(); return; }
      if (store.drawer) { ev.preventDefault(); requestCloseDrawer(); return; }
      closeMobileNav();
      return;
    }
    if (store.lightbox && !ev.altKey && !ev.ctrlKey && !ev.metaKey) {
      const tag = t && t.tagName ? t.tagName.toLowerCase() : '';
      if (tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
        if (key === 'ArrowLeft') { ev.preventDefault(); lightboxStep(-1); return; }
        if (key === 'ArrowRight') { ev.preventDefault(); lightboxStep(1); return; }
      }
    }
    if (key === 'Enter' || key === ' ') {
      if (key === 'Enter' && !ev.isComposing && t && t.getAttribute && t.getAttribute('data-drawer-subtag-input') != null) {
        ev.preventDefault();
        drawerAddCustomSubtag();
        return;
      }
      if (t && t.getAttribute && t.getAttribute('data-drawer-input')) {
        if (key === 'Enter') {
          ev.preventDefault();
          drawerAddFromInput(t.getAttribute('data-drawer-input'));
          return;
        }
      }
      const card = t && t.closest ? t.closest('[data-action][role="button"]') : null;
      if (card) {
        const tagName = card.tagName;
        if (tagName === 'BUTTON' || tagName === 'A') return;
        ev.preventDefault();
        card.click();
      }
    }
  }

  function onHashChange() {
    const raw = String(location.hash || '');
    if (raw === '#main') {
      const main = document.getElementById('main');
      if (main) { try { main.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
      return;
    }
    const route = routeFromHash();
    if (!route) {
      if (raw && raw !== '#' && raw !== '#/') {
        try { history.replaceState(null, '', '#/home'); } catch (e) { /* noop */ }
      }
      applyRoute('home');
      return;
    }
    applyRoute(route);
  }

  function bindGlobalEvents() {
    document.addEventListener('click', onDocumentClick);
    document.addEventListener('submit', onDocumentSubmit);
    document.addEventListener('input', onDocumentInput);
    document.addEventListener('change', onDocumentChange);
    document.addEventListener('keydown', onDocumentKeydown);
    document.addEventListener('focusout', onDocumentFocusOut);
    /* <details> 的 open 状态由浏览器自行切换：捕获 toggle 事件，记住手动 Cookie 区的展开状态，避免轮询重渲染把它合上。 */
    document.addEventListener('toggle', function (ev) {
      const t = ev.target;
      if (t && t.matches && t.matches('[data-cookie-advanced]')) store.crawlerAuthManualOpen = !!t.open;
    }, true);
    window.addEventListener('hashchange', onHashChange);
    const scrim = document.getElementById('sidebarScrim');
    if (scrim) scrim.addEventListener('click', closeMobileNav);
    window.addEventListener('resize', function () {
      if (window.innerWidth > 900) closeMobileNav();
      placeDrawerWorksLayout();
    });
  }

  async function bootApp() {
    if (store.booted) return;
    store.booted = true;
    const app = document.getElementById('app');
    if (!app) return;
    const initial = routeFromHash();
    if (initial === null || !location.hash || location.hash === '#') {
      try { history.replaceState(null, '', '#/home'); } catch (e) { /* noop */ }
      store.route = 'home';
    } else {
      store.route = initial;
    }
    document.addEventListener('error', function (ev) {
      const img = ev.target;
      if (img && img.matches && img.matches('[data-lightbox-img]')) {
        const figure = img.closest('.lightbox-figure');
        if (figure) figure.classList.add('is-broken');
      }
    }, true);
    bindGlobalEvents();
    if (window.Subcats && typeof window.Subcats.init === 'function') {
      window.Subcats.init({
        toast: showToast,
        refreshAfterClassify: function () { return refreshCatalogAfterMutation(); },
        onCategoriesChange: function () {
          if (!store.drawer || !store.drawer.editing || store.drawer.saving) return;
          const host = document.querySelector('[data-drawer-subtags]');
          if (!host || host.querySelector('.av-dr-group')) return;
          const active = document.activeElement;
          const activeId = active && active.id ? active.id : '';
          renderDrawer();
          if (activeId) {
            const el = document.getElementById(activeId);
            if (el) { try { el.focus({ preventScroll: true }); } catch (e) { /* noop */ } }
          }
        }
      });
    }
    renderChrome();
    renderCurrentView();
    await Promise.all([
      loadCatalog().catch(function () { /* 错误由 renderCurrentView 展示 */ }),
      refreshStatuses(true),
      loadCrawlerPageData({ silent: true }).catch(function () { /* 保持默认爬虫状态 */ }),
      (window.FollowingUI && typeof window.FollowingUI.syncInbox === 'function') ? window.FollowingUI.syncInbox() : Promise.resolve(false)
    ]);
    if (store.sync) store.poll.homeSig = store.sync.last_run || '';
    app.classList.remove('is-booting');
    renderChrome();
    renderCurrentView();
    schedulePoll(12000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootApp);
  } else {
    bootApp();
  }

  /* __PART4_END__ */

})();
