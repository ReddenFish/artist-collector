/*
 * 画师收集器 · 关注采集插件 —— 页面内采集器（content script）
 *
 * 由 background.js 通过 chrome.scripting.executeScript 注入：
 *   shared/sites.js   （提供 globalThis.ArtistCollectorSites）
 *   content/collector.js（本文件）
 *
 * 对外只通过 chrome.runtime.onMessage 接收 AC_PING / AC_COLLECT。
 * - API 平台（Pixiv、Bilibili）：在页面同源 context 中带登录 Cookie 直接 fetch。
 * - DOM 平台（Twitter/X、小红书、微博、ArtStation、米画师）：只读当前页面 DOM。
 *
 * 生产节奏：滚动每轮等待约 1.2s；测试可在 AC_COLLECT.timing 中传入更短的值。
 */
(function () {
  'use strict';

  const root = typeof globalThis !== 'undefined' ? globalThis : window;
  if (root.__artistCollectorContentLoaded) return;
  root.__artistCollectorContentLoaded = true;

  const Sites = root.ArtistCollectorSites;
  if (!Sites) return;

  const VERSION = '1.0.0';
  const PX_PER_VIEWPORT_STEP = 0.8;
  const WAIT = 1200;

  const PIXIV_PAGE_SIZE = 24;
  const BILIBILI_PAGE_SIZE = 20;
  const PIXIV_MAX_ALL = 5000;
  const PIXIV_MAX_PAGES = 1000;
  const PIXIV_STALE_PAGES = 2;
  const BILIBILI_MAX_ALL = 5000;
  const DOM_MAX_ALL = { twitter: 5000, xiaohongshu: 2000 };

  const ACTION_TEXTS = new Set([
    '关注', '已关注', '互相关注', '正在关注', '取消关注', '回关', '已回关', '粉丝', '获赞', '赞', '收藏',
    '作品', '笔记', '更多', '查看', '展开', '收起', 'following', 'follow',
    'following you', 'follows you', 'follow back', 'followback', 'unfollow', 'message', 'more', 'verified', '已认证'
  ]);
  const GENERIC_ALT_RE = /^(头像|用户头像|头像图片|avatar|profile picture|profile image|user avatar|user image|image|photo|图片|屏幕截图)$/i;
  const NAME_HINT_SELECTORS = [
    '[itemprop="name"]',
    '[data-testid*="user-name" i]',
    '[data-testid*="username" i]',
    '[data-testid*="nickname" i]',
    '[class*="nickname"]',
    '[class*="userName"]',
    '[class*="username"]',
    '[class*="user-name"]',
    '[class*="user_name"]',
    '[class*="nickName"]',
    '[class*="nick-name"]',
    '[class*="nick_name"]',
    '[class*="name"]'
  ];

  /* ------------------------------------------------------------------ */
  /* 小工具                                                              */
  /* ------------------------------------------------------------------ */

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function cleanText(value) {
    return String(value == null ? '' : value)
      .replace(/\u00a0/g, ' ')
      .replace(/[\u200b-\u200d\ufeff]/g, '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function rawInnerText(el) {
    if (!el) return '';
    const text = typeof el.innerText === 'string' ? el.innerText : el.textContent;
    return String(text == null ? '' : text);
  }

  function isActionOrCount(value) {
    const t = cleanText(value).toLowerCase();
    if (!t) return true;
    if (ACTION_TEXTS.has(t)) return true;
    if (/^(关注|已关注|互相关注|正在关注|取消关注|回关|已回关|粉丝|获赞|赞|收藏|作品|笔记|更多|查看|展开|收起|following you|follows you|follow back|followback)$/.test(t)) return true;
    if (/^[\d\s.,:+万千wWkK]+$/.test(t)) return true;
    if (/^[\d\s.,:+万千wWkK]+(粉丝|关注|获赞|作品|笔记|followers?|following|posts?)$/i.test(t)) return true;
    return false;
  }

  function firstMeaningfulLine(raw) {
    const text = String(raw == null ? '' : raw);
    const lines = text.split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      const t = cleanText(lines[i]);
      if (t && !isActionOrCount(t) && !GENERIC_ALT_RE.test(t)) return t;
    }
    return '';
  }

  /* http(s) 头像地址规范化；拒绝 data:、javascript:、blob: 等。 */
  function normalizeAvatarUrl(raw) {
    let s = String(raw == null ? '' : raw).trim();
    if (!s) return '';
    if (s.startsWith('//')) s = 'https:' + s;
    try {
      const u = new URL(s, location.href);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return '';
      return u.href;
    } catch (err) {
      return '';
    }
  }

  function normalizeTiming(raw) {
    const r = raw && typeof raw === 'object' ? raw : {};
    function num(value, fallback, min, max) {
      const n = Number(value);
      if (!Number.isFinite(n)) return fallback;
      return Math.min(max, Math.max(min, n));
    }
    return {
      poll: num(r.poll, WAIT, 10, 8000),
      settle: num(r.settle, WAIT, 10, 8000),
      step: num(r.step, PX_PER_VIEWPORT_STEP, 0.25, 2),
      maxRounds: Math.floor(num(r.maxRounds, 400, 1, 2000)),
      staleLimit: Math.floor(num(r.staleLimit, 3, 1, 12)),
      apiDelay: num(r.apiDelay, 180, 0, 3000)
    };
  }

  let activeRunId = '';

  function emitProgress(payload) {
    const message = Object.assign({ type: 'AC_PROGRESS' }, activeRunId ? { runId: activeRunId } : {}, payload || {});
    try {
      if (root.chrome && chrome.runtime && typeof chrome.runtime.sendMessage === 'function') {
        chrome.runtime.sendMessage(message, function () {
          // 读取 lastError 以避免无人接收（popup 关闭）时的控制台报错。
          void chrome.runtime.lastError;
        });
      }
    } catch (err) {
      /* 进度只是提示，绝不能中断采集。 */
    }
  }

  function friendlyError(err) {
    if (!err) return '采集失败，请稍后重试。';
    if (typeof err === 'string') return err;
    return err.message || String(err);
  }

  function nowIso() {
    return new Date().toISOString();
  }

  /* ------------------------------------------------------------------ */
  /* 通用 DOM 可见性 / 图片 / 名字                                       */
  /* ------------------------------------------------------------------ */

  function isLayoutVisible(el, requireOffsetParent) {
    if (!el || !el.isConnected) return false;
    if (requireOffsetParent && el.offsetParent === null) return false;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false;
    if (Number(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    return true;
  }

  function isInViewport(el) {
    if (!el || typeof el.getBoundingClientRect !== 'function') return false;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth || document.documentElement.clientWidth || 0;
    const vh = window.innerHeight || document.documentElement.clientHeight || 0;
    if (rect.width <= 0 || rect.height <= 0) return false;
    return rect.bottom > 0 && rect.top < vh && rect.right > 0 && rect.left < vw;
  }

  function imageRawCandidates(img) {
    const out = [];
    if (!img) return out;
    try { if (img.currentSrc) out.push(img.currentSrc); } catch (err) { /* ignore */ }
    const attrs = ['src', 'data-src', 'data-original', 'data-url', 'data-lazy-src', 'data-lazy'];
    for (let i = 0; i < attrs.length; i++) {
      const v = img.getAttribute(attrs[i]);
      if (v) out.push(v);
    }
    const srcset = img.getAttribute('srcset') || img.getAttribute('data-srcset') || '';
    if (srcset) {
      srcset.split(',').forEach(function (part) {
        const u = part.trim().split(/\s+/)[0];
        if (u) out.push(u);
      });
    }
    return out;
  }

  function avatarPreference(platform, raws) {
    const joined = raws.join(' ');
    if (platform === 'twitter') return /profile_images/i.test(joined) ? 3 : 1;
    if (platform === 'xiaohongshu') return /xhscdn|xiaohongshu/i.test(joined) ? 3 : 1;
    if (platform === 'weibo') return /sinaimg/i.test(joined) ? 3 : 1;
    if (platform === 'artstation') return /artstation/i.test(joined) ? 3 : 1;
    if (platform === 'mihuashi') return /mihuashi|hdslb|alicdn|xhscdn/i.test(joined) ? 2 : 1;
    return 1;
  }

  /* 返回 {url, quality}；优先平台指定 CDN，其次卡片内任意 http(s) 图片。 */
  function pickAvatar(card, platform) {
    if (!card) return { url: '', quality: 0 };
    const imgs = Array.from(card.querySelectorAll('img'));
    let bestUrl = '';
    let bestQuality = 0;
    for (let i = 0; i < imgs.length; i++) {
      const raws = imageRawCandidates(imgs[i]);
      let url = '';
      for (let j = 0; j < raws.length; j++) {
        const norm = normalizeAvatarUrl(raws[j]);
        if (norm) { url = norm; break; }
      }
      if (!url) continue;
      const quality = avatarPreference(platform, raws);
      if (quality > bestQuality) {
        bestUrl = url;
        bestQuality = quality;
      }
      if (bestQuality >= 3) break;
    }
    return { url: bestUrl, quality: bestQuality };
  }

  function pickAlt(card) {
    if (!card) return '';
    const imgs = Array.from(card.querySelectorAll('img'));
    for (let i = 0; i < imgs.length; i++) {
      const alt = cleanText(imgs[i].getAttribute('alt') || imgs[i].alt || '');
      if (alt && !isActionOrCount(alt) && !GENERIC_ALT_RE.test(alt)) return alt;
    }
    return '';
  }

  function pickCardNameHint(card) {
    if (!card) return '';
    for (let i = 0; i < NAME_HINT_SELECTORS.length; i++) {
      let nodes;
      try { nodes = card.querySelectorAll(NAME_HINT_SELECTORS[i]); } catch (err) { nodes = []; }
      for (let j = 0; j < nodes.length; j++) {
        const name = firstMeaningfulLine(rawInnerText(nodes[j])).replace(/^@+/, '');
        if (name && name.length <= 80) return name;
      }
    }
    return '';
  }

  function addCandidate(list, name, quality) {
    if (!name) return;
    list.push({ name: name, quality: quality });
  }

  /* 从卡片（含锚点）推断用户名，返回 {name, quality}。 */
  function inferName(platform, anchor, card) {
    const candidates = [];
    const anchorName = firstMeaningfulLine(rawInnerText(anchor)).replace(/^@+/, '');
    addCandidate(candidates, anchorName, 3);

    const hintName = pickCardNameHint(card);
    addCandidate(candidates, hintName, 2.5);

    if (platform === 'xiaohongshu' && card) {
      const firstCardLine = firstMeaningfulLine(rawInnerText(card)).replace(/^@+/, '');
      if (firstCardLine && firstCardLine.length <= 60) addCandidate(candidates, firstCardLine, 2);
    }

    addCandidate(candidates, pickAlt(card), 1.5);

    let best = null;
    for (let i = 0; i < candidates.length; i++) {
      const c = candidates[i];
      if (!c.name || isActionOrCount(c.name) || GENERIC_ALT_RE.test(c.name)) continue;
      if (!best || c.quality > best.quality) best = c;
    }
    return best || { name: '', quality: 0 };
  }

  /* 向上找到“只包含这一位用户”的卡片容器。 */
  function hasOtherUserLink(parent, platform, owner, targetKey) {
    const anchors = parent.querySelectorAll('a[href]');
    for (let i = 0; i < anchors.length; i++) {
      const ref = resolveUserRef(platform, anchors[i], owner);
      if (ref && ref.key !== targetKey) return true;
    }
    return false;
  }

  function findCardForAnchor(anchor, platform, owner, ref) {
    let node = anchor;
    for (let depth = 0; depth < 6; depth++) {
      const parent = node.parentElement;
      if (!parent || parent === document.body || parent === document.documentElement) break;
      const tag = parent.tagName;
      if (tag === 'UL' || tag === 'OL' || tag === 'MAIN' || tag === 'NAV' || tag === 'BODY' || tag === 'HTML') break;
      if (hasOtherUserLink(parent, platform, owner, ref.key)) break;
      node = parent;
      const role = (parent.getAttribute('role') || '').toLowerCase();
      if (tag === 'LI' || tag === 'ARTICLE' || role === 'listitem' || role === 'article') break;
    }
    return node || anchor;
  }

  /* ------------------------------------------------------------------ */
  /* 各 DOM 平台的链接 → 用户引用                                        */
  /* ------------------------------------------------------------------ */

  function safeAnchorUrl(anchor) {
    const raw = anchor.getAttribute('href') || anchor.href || '';
    if (!raw) return null;
    try {
      const u = new URL(raw, location.href);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
      return u;
    } catch (err) {
      return null;
    }
  }

  function isWeiboHost(host) {
    return host === 'weibo.com' || host.endsWith('.weibo.com') ||
           host === 'weibo.cn' || host.endsWith('.weibo.cn');
  }

  function isArtstationHost(host) {
    return host === 'artstation.com' || host.endsWith('.artstation.com');
  }

  function isMihuashiHost(host) {
    return host === 'mihuashi.com' || host.endsWith('.mihuashi.com');
  }

  function isXhsHost(host) {
    return host === 'xiaohongshu.com' || host.endsWith('.xiaohongshu.com');
  }

  function isPixivHost(host) {
    return host === 'pixiv.net' || host.endsWith('.pixiv.net');
  }

  function isAsciiDigits(value) {
    const s = String(value == null ? '' : value);
    if (!s) return false;
    for (let i = 0; i < s.length; i++) {
      const code = s.charCodeAt(i);
      if (code < 48 || code > 57) return false;
    }
    return true;
  }

  function pixivIdFromPath(pathname) {
    let p = String(pathname || '');
    while (p.length > 1 && p.endsWith('/')) p = p.slice(0, -1);
    const parts = p.split('/');
    if (parts.length !== 3 || parts[0] !== '' || parts[1] !== 'users') return '';
    return isAsciiDigits(parts[2]) ? parts[2] : '';
  }

  /**
   * 解析 DOM 用户链接。
   * - Pixiv：/users/<digits>，排除 owner uid
   * - 小红书：/user/profile/<id>，排除 owner uid
   * - 微博：/u/<digits>（支持相对 /u/…、//weibo.com/u/…、https://weibo.com/u/…），排除 owner uid
   * - ArtStation：站内单段用户名链接，排除保留路由和 owner
   * - 米画师：/profiles/<id>，排除 owner
   */
  function resolveUserRef(platform, anchor, owner) {
    const u = safeAnchorUrl(anchor);
    if (!u) return null;
    const host = u.hostname.toLowerCase();
    const path = u.pathname || '';

    if (platform === 'pixiv') {
      if (!isPixivHost(host)) return null;
      const id = pixivIdFromPath(path);
      if (!id) return null;
      if (owner && owner.user_id && id === String(owner.user_id)) return null;
      return {
        id: id,
        key: id,
        profile_url: 'https://www.pixiv.net/users/' + id
      };
    }

    if (platform === 'xiaohongshu') {
      if (!isXhsHost(host)) return null;
      const m = path.match(/^\/user\/profile\/([A-Za-z0-9_-]+)\/?$/);
      if (!m) return null;
      const id = m[1];
      if (owner && owner.user_id && id === owner.user_id) return null;
      return {
        id: id,
        key: id,
        profile_url: 'https://www.xiaohongshu.com/user/profile/' + id
      };
    }

    if (platform === 'weibo') {
      if (!isWeiboHost(host)) return null;
      const m = path.match(/^\/u\/(\d+)\/?$/);
      if (!m) return null;
      const id = m[1];
      if (owner && owner.user_id && id === owner.user_id) return null;
      return {
        id: id,
        key: id,
        profile_url: 'https://weibo.com/u/' + id
      };
    }

    if (platform === 'artstation') {
      if (!isArtstationHost(host)) return null;
      const m = path.match(/^\/([A-Za-z0-9_.-]+)\/?$/);
      if (!m) return null;
      const handle = m[1];
      if (Sites.ARTSTATION_RESERVED.has(handle.toLowerCase())) return null;
      if (owner && owner.handle && handle.toLowerCase() === owner.handle.toLowerCase()) return null;
      return {
        handle: handle,
        key: handle.toLowerCase(),
        profile_url: 'https://www.artstation.com/' + handle
      };
    }

    if (platform === 'mihuashi') {
      if (!isMihuashiHost(host)) return null;
      const m = path.match(/^\/profiles\/([A-Za-z0-9_-]+)\/?$/);
      if (!m) return null;
      const id = m[1];
      if (owner && owner.user_id && id === owner.user_id) return null;
      return {
        id: id,
        key: id,
        profile_url: 'https://www.mihuashi.com/profiles/' + id + '?role=painter'
      };
    }

    return null;
  }

  /* 解析 Twitter/X 卡片内单段主页链接 → handle。 */
  function twitterHandleFromAnchor(anchor) {
    const u = safeAnchorUrl(anchor);
    if (!u) return '';
    const host = u.hostname.toLowerCase();
    if (!(host === 'x.com' || host.endsWith('.x.com') || host === 'twitter.com' || host.endsWith('.twitter.com'))) return '';
    const m = (u.pathname || '').match(/^\/([A-Za-z0-9_]{1,15})\/?$/);
    if (!m) return '';
    const handle = m[1];
    if (Sites.TWITTER_RESERVED.has(handle.toLowerCase())) return '';
    return handle;
  }

  function parseTwitterCard(card) {
    let handle = '';
    const anchors = Array.from(card.querySelectorAll('a[href]'));
    for (let i = 0; i < anchors.length; i++) {
      const h = twitterHandleFromAnchor(anchors[i]);
      if (h) { handle = h; break; }
    }
    if (!handle) return null;

    // 取展示名：优先非 @ 的展示名候选，避开按钮/计数；拿不到用 handle。
    const nameCandidates = [];
    const spans = Array.from(card.querySelectorAll('[dir="ltr"] span'));
    spans.forEach(function (span) {
      const line = firstMeaningfulLine(rawInnerText(span));
      if (line) nameCandidates.push(line);
    });
    rawInnerText(card).split(/\r?\n/).forEach(function (line) {
      const t = cleanText(line);
      if (t) nameCandidates.push(t);
    });

    let displayName = '';
    for (let i = 0; i < nameCandidates.length; i++) {
      const c = nameCandidates[i];
      if (c.startsWith('@')) continue;
      if (isActionOrCount(c)) continue;
      if (c.toLowerCase() === handle.toLowerCase()) continue;
      displayName = c;
      break;
    }
    if (!displayName) displayName = handle;

    let bio = '';
    const bioEl = card.querySelector('[data-testid="UserDescription"]');
    if (bioEl) bio = cleanText(rawInnerText(bioEl));

    const lower = handle.toLowerCase();
    return {
      user_id: '',
      handle: lower,
      name: cleanText(displayName).replace(/^@+/, '') || lower,
      profile_url: 'https://x.com/' + lower,
      avatar_url: pickAvatar(card, 'twitter').url,
      bio: bio,
      _profileKey: lower
    };
  }

  /* ------------------------------------------------------------------ */
  /* Twitter/X 关注页适配（2026 新 DOM / 虚拟列表）                       */
  /* ------------------------------------------------------------------ */

  const TW_LOGIN_RE = /登录\s*[Xx]|登录 Twitter|请先登录|登录后(?:即可|查看|继续|以继续)|Sign in to (?:X|Twitter)|Log in to (?:X|Twitter)|Sign in to continue|Log in to continue|You must (?:be logged in|sign in)|请登录/i;
  const TW_CAPTCHA_RE = /验证码|完成安全验证|人机验证|安全验证|Verify (?:you are|that you are) human|Are you a robot|Prove you.?re human|CAPTCHA|Arkose|challenge required|confirm you are human|Verify your identity/i;
  const TW_RECOMMEND_RE = /推荐关注|推荐用户|推荐你关注|你可能认识|可能认识的人|推荐你|Who to follow|Suggested for you|Suggested accounts|You might like|Recommended for you|Recommended users|Recommended accounts|People you may know|Discover more/i;

  function twitterRoot() {
    const primary = document.querySelector('[data-testid="primaryColumn"]');
    if (primary && isLayoutVisible(primary, false)) return primary;
    const main = document.querySelector('main[role="main"], main');
    if (main && isLayoutVisible(main, false)) return main;
    return document.body || document.documentElement;
  }

  function twitterExcludedByArea(el) {
    if (!el || !el.closest) return true;
    return !!el.closest('nav, aside, [data-testid="sidebarColumn"], [data-testid="whoToFollow"], [data-testid="WhoToFollow"], [data-testid="recommendedUsers"], [aria-label*="推荐关注"], [aria-label*="推荐用户"], [aria-label*="Who to follow" i], [aria-label*="Recommended" i], [aria-label*="Suggested" i]');
  }

  function twitterIssueNote(kind, count) {
    if (kind === 'captcha') {
      if (count > 0) return 'X 出现验证码或人机验证，已保留本次采集到的 ' + count + ' 位关注（可能不完整）。请完成验证后重试。';
      return '检测到 X 要求完成验证码或人机验证，暂时无法读取关注列表。请在浏览器中完成验证后重试。';
    }
    if (kind === 'login') {
      if (count > 0) return 'X 登录状态已失效，已保留本次采集到的 ' + count + ' 位关注（可能不完整）。请重新登录 X 后重试。';
      return '检测到 X 登录墙：当前未登录或登录已失效。请先在浏览器登录 X，再打开「正在关注」页重试。';
    }
    if (kind === 'loading') {
      return 'X 关注列表仍在加载中。请等待页面显示关注用户后再试，或点击「获取全部」等待自动加载。';
    }
    return '已识别 X 关注页，但当前没有找到可识别的关注用户（可能是关注数为 0、页面尚未加载完或页面结构变化）。请稍后重试，或点击「获取全部」自动滚动采集。';
  }

  /* 返回强登录墙/验证码信号；只有明确的验证码控件、弹窗或登录提示才触发，避免误伤正常关注页。 */
  function twitterStrongIssue() {
    const captchaSelectors = [
      'iframe[src*="captcha" i]', 'iframe[src*="arkose" i]', 'iframe[src*="challenge" i]',
      '[data-testid="captcha"]', '[data-testid*="captcha" i]', '[id*="captcha" i]', '[class*="captcha" i]',
      '[data-testid="challenge"]', '[aria-label*="验证码"]', '[aria-label*="captcha" i]'
    ];
    for (let i = 0; i < captchaSelectors.length; i++) {
      let nodes;
      try { nodes = document.querySelectorAll(captchaSelectors[i]); } catch (err) { continue; }
      for (let j = 0; j < nodes.length; j++) {
        if (isLayoutVisible(nodes[j], false)) return { kind: 'captcha' };
      }
    }
    const overlays = document.querySelectorAll('[role="dialog"], [role="alertdialog"], [data-testid="sheetDialog"], [data-testid="modalDialog"]');
    for (let i = 0; i < overlays.length; i++) {
      const el = overlays[i];
      if (!isLayoutVisible(el, false)) continue;
      const text = cleanText(rawInnerText(el) + ' ' + (el.getAttribute('aria-label') || ''));
      if (TW_CAPTCHA_RE.test(text)) return { kind: 'captcha' };
      if (TW_LOGIN_RE.test(text)) return { kind: 'login' };
    }
    const loginPrompts = document.querySelectorAll('[data-testid="loginPrompt"], [data-testid="LoginPrompt"], [data-testid="login-prompt"], [data-testid="loginWall"]');
    for (let i = 0; i < loginPrompts.length; i++) {
      if (isLayoutVisible(loginPrompts[i], false)) return { kind: 'login' };
    }
    return null;
  }

  function twitterIsLoading(root) {
    const scope = root || twitterRoot();
    const selectors = [
      '[role="progressbar"]', '[data-testid="Spinner"]', '[data-testid="spinner"]',
      '[data-testid*="spinner" i]', '[aria-label="正在加载"]', '[aria-label="Loading" i]'
    ];
    for (let i = 0; i < selectors.length; i++) {
      let nodes;
      try { nodes = scope.querySelectorAll(selectors[i]); } catch (err) { continue; }
      for (let j = 0; j < nodes.length; j++) {
        if (isLayoutVisible(nodes[j], false)) return true;
      }
    }
    const text = cleanText(rawInnerText(scope)).slice(0, 4000);
    return /正在加载|Loading(?:…|\.\.\.)?/i.test(text);
  }

  function twitterZeroInfo(mode) {
    const root = twitterRoot();
    const issue = twitterStrongIssue();
    if (issue) return { kind: issue.kind, note: twitterIssueNote(issue.kind, 0) };
    const text = cleanText(rawInnerText(root)).slice(0, 20000);
    if (TW_LOGIN_RE.test(text)) return { kind: 'login', note: twitterIssueNote('login', 0) };
    if (twitterIsLoading(root)) return { kind: 'loading', note: twitterIssueNote('loading', 0) };
    if (mode === 'all') {
      return {
        kind: 'empty',
        note: '已识别 X 关注页，但滚动后仍未找到可识别的关注用户（可能是关注数为 0、页面尚未加载完或页面结构变化）。请稍后重试，或刷新页面后再点「获取全部」。'
      };
    }
    return {
      kind: 'empty',
      note: '已识别 X 关注页，但当前没有找到可识别的关注用户（可能是关注数为 0、页面尚未加载完或页面结构变化）。请稍后重试，或点击「获取全部」自动滚动采集。'
    };
  }

  function twitterCountFromText(raw) {
    const text = cleanText(raw);
    if (!text) return null;
    const patterns = [
      /(?:正在关注|Following)\s*([0-9][0-9,.\s]*)(?:\s*(万|千|亿|[KkMmWw]))?/i,
      /([0-9][0-9,.\s]*)(?:\s*(万|千|亿|[KkMmWw]))?\s*位?\s*(?:正在关注|Following)/i
    ];
    for (let i = 0; i < patterns.length; i++) {
      const m = text.match(patterns[i]);
      if (!m) continue;
      const num = parseFloat(m[1].replace(/[,\s]/g, ''));
      if (!isFinite(num)) continue;
      const suffix = String(m[2] || '').toLowerCase();
      let mult = 1;
      if (suffix === '万' || suffix === 'w') mult = 10000;
      else if (suffix === '千' || suffix === 'k') mult = 1000;
      else if (suffix === '亿') mult = 100000000;
      else if (suffix === 'm') mult = 1000000;
      const count = Math.floor(num * mult);
      if (isFinite(count) && count >= 0 && count <= 50000000) return count;
    }
    return null;
  }

  function twitterReportedTotal(root) {
    const scope = root || twitterRoot();
    const nodes = scope.querySelectorAll('a[href*="/following"], [role="tab"], h1, h2, [role="heading"], [data-testid="title"]');
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      if (el.closest('[data-testid="UserCell"]')) continue;
      const count = twitterCountFromText(rawInnerText(el));
      if (count !== null) return count;
    }
    const labelled = scope.querySelectorAll('[aria-label*="正在关注"], [aria-label*="Following"]');
    for (let i = 0; i < labelled.length; i++) {
      const count = twitterCountFromText(labelled[i].getAttribute('aria-label') || '');
      if (count !== null) return count;
    }
    return null;
  }

  function twitterAnchorRef(anchor, owner) {
    const handle = twitterHandleFromAnchor(anchor);
    if (!handle) return null;
    const lower = handle.toLowerCase();
    if (owner && owner.handle && lower === String(owner.handle).toLowerCase()) return null;
    return { key: lower, handle: lower, profile_url: 'https://x.com/' + lower };
  }

  function twitterHandlesIn(el, owner) {
    const out = [];
    const seen = new Set();
    if (!el || !el.querySelectorAll) return out;
    const anchors = el.querySelectorAll('a[href]');
    for (let i = 0; i < anchors.length; i++) {
      const ref = twitterAnchorRef(anchors[i], owner);
      if (ref && !seen.has(ref.key)) {
        seen.add(ref.key);
        out.push({ key: ref.key, handle: ref.handle, profile_url: ref.profile_url });
      }
    }
    return out;
  }

  function twitterHandleFromText(card, owner) {
    if (!card || !card.querySelectorAll) return '';
    const attrNodes = card.querySelectorAll('[data-screen-name], [data-handle], [data-username]');
    for (let i = 0; i < attrNodes.length; i++) {
      for (let k = 0; k < 3; k++) {
        const attr = ['data-screen-name', 'data-handle', 'data-username'][k];
        const raw = cleanText(attrNodes[i].getAttribute(attr) || '').replace(/^@+/, '');
        if (/^[A-Za-z0-9_]{1,15}$/.test(raw)) {
          const lower = raw.toLowerCase();
          if (!Sites.TWITTER_RESERVED.has(lower) && !(owner && owner.handle && lower === String(owner.handle).toLowerCase())) return lower;
        }
      }
    }
    const nodes = card.querySelectorAll('span, a, div, strong');
    for (let i = 0; i < nodes.length; i++) {
      const t = cleanText(rawInnerText(nodes[i]));
      const m = t.match(/^@([A-Za-z0-9_]{1,15})$/);
      if (!m) continue;
      const lower = m[1].toLowerCase();
      if (Sites.TWITTER_RESERVED.has(lower)) continue;
      if (owner && owner.handle && lower === String(owner.handle).toLowerCase()) continue;
      return lower;
    }
    const lines = rawInnerText(card).split(/\r?\n/);
    for (let i = 0; i < lines.length; i++) {
      const m = cleanText(lines[i]).match(/^@([A-Za-z0-9_]{1,15})$/);
      if (!m) continue;
      const lower = m[1].toLowerCase();
      if (Sites.TWITTER_RESERVED.has(lower)) continue;
      if (owner && owner.handle && lower === String(owner.handle).toLowerCase()) continue;
      return lower;
    }
    return '';
  }

  function twitterHasFollowControl(card) {
    if (!card || !card.querySelectorAll) return false;
    const controls = card.querySelectorAll('button, [role="button"], [data-testid*="follow" i]');
    for (let i = 0; i < controls.length; i++) {
      const ctrl = controls[i];
      if (!isLayoutVisible(ctrl, false)) continue;
      const txt = cleanText(rawInnerText(ctrl) || ctrl.getAttribute('aria-label') || '');
      const aria = ctrl.getAttribute('aria-label') || '';
      const testid = ctrl.getAttribute('data-testid') || '';
      if (/follow|关注/i.test(testid)) return true;
      if (/^(正在关注|已关注|互相关注|回关|已回关|关注|follow|following|unfollow|follow back|followback|follows you)$/i.test(txt)) return true;
      if (/关注|following|follow/i.test(aria)) return true;
    }
    return false;
  }

  function twitterHasHeading(el) {
    if (!el) return false;
    const text = cleanText(rawInnerText(el)).slice(0, 120);
    if (TW_RECOMMEND_RE.test(text)) return true;
    return false;
  }

  /* 只排除明确的“推荐关注”模块，不要误伤整条时间线。 */
  function twitterIsRecommended(card, root, owner) {
    if (!card) return false;
    const boundary = root || document.body;
    let node = card;
    for (let depth = 0; depth < 8 && node && node !== boundary && node !== document.body && node !== document.documentElement; depth++) {
      const attrs = [
        node.getAttribute('aria-label') || '',
        node.getAttribute('data-testid') || ''
      ].join(' ');
      if (/推荐关注|推荐用户|推荐你关注|你可能认识|可能认识的人|Who to follow|Suggested for you|You might like|Recommended (?:for you|users|accounts)|People you may know|Discover more/i.test(attrs)) return true;
      node = node.parentElement;
    }
    let branch = card;
    for (let level = 0; level < 7; level++) {
      const parent = branch.parentElement;
      if (!parent || parent === document.body || parent === document.documentElement) break;
      const prev = branch.previousElementSibling;
      if (prev) {
        if (prev.matches && prev.matches('h1,h2,h3,h4,[role="heading"]') && twitterHasHeading(prev)) return true;
        if (!twitterHandlesIn(prev, owner).length) {
          const prevText = cleanText(rawInnerText(prev));
          if (prevText.length <= 90 && TW_RECOMMEND_RE.test(prevText)) return true;
          const hs = prev.querySelectorAll ? prev.querySelectorAll('h1,h2,h3,h4,[role="heading"]') : [];
          for (let i = 0; i < hs.length; i++) {
            if (twitterHasHeading(hs[i])) return true;
          }
        }
      }
      if (parent === boundary) break;
      branch = parent;
    }
    return false;
  }

  function twitterPickHandle(card, owner) {
    const anchors = card.querySelectorAll('a[href]');
    let best = null;
    let bestScore = -1;
    for (let i = 0; i < anchors.length; i++) {
      const anchor = anchors[i];
      const ref = twitterAnchorRef(anchor, owner);
      if (!ref) continue;
      const t = cleanText(rawInnerText(anchor));
      let score = 1;
      if (t.match(/^@[A-Za-z0-9_]{1,15}$/) && t.slice(1).toLowerCase() === ref.key) score = 5;
      else if (t && t.toLowerCase() !== ref.key) score = 3;
      if (anchor.querySelector('img')) score += 1;
      if (score > bestScore) {
        bestScore = score;
        best = ref;
      }
    }
    if (best) return best.handle;
    return twitterHandleFromText(card, owner);
  }

  function twitterPickName(card, handle) {
    const h = String(handle || '').toLowerCase();
    const seen = new Set();
    const candidates = [];
    function add(raw) {
      const t = cleanText(raw);
      if (t && !seen.has(t)) {
        seen.add(t);
        candidates.push(t);
      }
    }
    const nameSpans = card.querySelectorAll('[data-testid="User-Name"] span, [data-testid="UserName"] span, [data-testid*="user-name" i] span, [data-testid*="username" i] span, [dir="ltr"] span');
    for (let i = 0; i < nameSpans.length; i++) add(rawInnerText(nameSpans[i]));
    rawInnerText(card).split(/\r?\n/).forEach(add);
    for (let i = 0; i < candidates.length; i++) {
      const c = candidates[i];
      if (c.length > 80) continue;
      if (c.startsWith('@')) continue;
      if (c.replace(/^@+/, '').toLowerCase() === h) continue;
      if (isActionOrCount(c)) continue;
      if (GENERIC_ALT_RE.test(c)) continue;
      if (/^(?:Followed by|Following you|Follows you|关注了你|被你关注|已关注你|推荐关注|正在关注|Following|Follow)\b/i.test(c)) continue;
      if (/^[\d\s.,:+万千wWkK]+$/.test(c)) continue;
      if (c.length <= 24 && /正在关注|已关注|互相关注|回关|取消关注|Follow|Following/i.test(c)) continue;
      if (/^https?:\/\//i.test(c)) continue;
      return c.replace(/^@+/, '');
    }
    return handle;
  }

  function findTwitterCardForAnchor(anchor, root, owner) {
    let node = anchor;
    const cell = anchor.closest('[data-testid="UserCell"]');
    if (cell && (!root || root === document.body || root === document.documentElement || root.contains(cell)) && twitterHandlesIn(cell, owner).length <= 1) return cell;
    for (let depth = 0; depth < 9; depth++) {
      const parent = node.parentElement;
      if (!parent || parent === document.body || parent === document.documentElement) break;
      if (root && root !== document.body && root !== document.documentElement && parent === root) break;
      const tag = parent.tagName;
      if (tag === 'UL' || tag === 'OL' || tag === 'MAIN' || tag === 'NAV' || tag === 'ASIDE' || tag === 'BODY' || tag === 'HTML') break;
      const handles = twitterHandlesIn(parent, owner);
      if (handles.length > 1) break;
      node = parent;
      const role = (parent.getAttribute('role') || '').toLowerCase();
      const isCell = !!parent.matches('[data-testid="cellInnerDiv"], article, li') || role === 'listitem' || role === 'article';
      if (isCell) {
        if (twitterHasFollowControl(parent) || parent.querySelector('[data-testid="UserDescription"]') || parent.querySelector('img')) break;
      }
      if (twitterHasFollowControl(parent) && parent.querySelector('img')) break;
    }
    return node || anchor;
  }

  function twitterParseEntry(card, preferredHandle, owner) {
    if (!card || !card.isConnected) return null;
    let handle = String(preferredHandle || '').replace(/^@+/, '').toLowerCase();
    if (!handle || !/^[A-Za-z0-9_]{1,15}$/.test(handle)) handle = twitterPickHandle(card, owner);
    handle = String(handle || '').replace(/^@+/, '').toLowerCase();
    if (!handle || !/^[A-Za-z0-9_]{1,15}$/.test(handle)) return null;
    if (Sites.TWITTER_RESERVED.has(handle)) return null;
    if (owner && owner.handle && handle === String(owner.handle).toLowerCase()) return null;

    let bio = '';
    const bioEl = card.querySelector('[data-testid="UserDescription"]');
    if (bioEl) bio = cleanText(rawInnerText(bioEl));

    return {
      user_id: '',
      handle: handle,
      name: twitterPickName(card, handle) || handle,
      profile_url: 'https://x.com/' + handle,
      avatar_url: pickAvatar(card, 'twitter').url,
      bio: bio,
      _profileKey: handle
    };
  }

  function scanTwitterInto(map, owner, opts) {
    const root = twitterRoot();
    function consider(card, preferredHandle) {
      if (!card || !isLayoutVisible(card, false)) return;
      if (twitterExcludedByArea(card)) return;
      if (twitterIsRecommended(card, root, owner)) return;
      const entry = twitterParseEntry(card, preferredHandle || '', owner);
      if (!entry) return;
      mergeEntry(map, 'twitter:' + entry._profileKey, entry, 'twitter');
    }

    // 1) 显式 UserCell（兼容新旧结构，也支持无主页链接、仅有 @handle 文本的卡片）。
    const cells = root.querySelectorAll('[data-testid="UserCell"]');
    for (let i = 0; i < cells.length; i++) consider(cells[i], '');

    // 2) 主栏内所有用户主页链接（a[href="/handle"]）驱动，适配 cellInnerDiv 等新 DOM。
    const anchors = root.querySelectorAll('a[href]');
    for (let i = 0; i < anchors.length; i++) {
      const anchor = anchors[i];
      if (!isLayoutVisible(anchor, false) || twitterExcludedByArea(anchor)) continue;
      const ref = twitterAnchorRef(anchor, owner);
      if (!ref) continue;
      const card = findTwitterCardForAnchor(anchor, root, owner);
      if (!card || !isLayoutVisible(card, false) || twitterExcludedByArea(card)) continue;
      if (twitterIsRecommended(card, root, owner)) continue;
      consider(card, ref.handle);
    }

    // 3) 没有可识别主页链接、但带 @handle 文本的用户行（兜底，不把整页任意文本当用户）。
    const rows = root.querySelectorAll('[data-testid="cellInnerDiv"], [role="listitem"]');
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (!isLayoutVisible(row, false) || twitterExcludedByArea(row)) continue;
      if (twitterHandlesIn(row, owner).length > 0) continue;
      if (row.querySelector('[data-testid="UserCell"]')) continue;
      if (!(twitterHasFollowControl(row) || row.querySelector('[data-testid="UserDescription"]') || twitterHandleFromText(row, owner))) continue;
      consider(row, '');
    }
  }

  /* X 的滚动容器可能是 window、primaryColumn 或其中某个可滚动 wrapper；按可见滚动范围选主栏目标。 */
  function findTwitterScrollTarget() {
    const root = twitterRoot();
    const vh = window.innerHeight || document.documentElement.clientHeight || 800;
    function isCandidate(el) {
      if (!el || el === document.body || el === document.documentElement) return false;
      if (twitterExcludedByArea(el)) return false;
      const style = getComputedStyle(el);
      if (!(style.overflowY === 'auto' || style.overflowY === 'scroll' || style.overflowY === 'overlay')) return false;
      if (style.display === 'none' || style.visibility === 'hidden') return false;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return false;
      const visibleHeight = Math.min(rect.bottom, vh) - Math.max(rect.top, 0);
      if (visibleHeight < 70) return false;
      if (el.scrollHeight - el.clientHeight < 8 && el.getAttribute('data-testid') !== 'primaryColumn') return false;
      return true;
    }
    function score(el) {
      const rect = el.getBoundingClientRect();
      const visibleHeight = Math.max(1, Math.min(rect.bottom, vh) - Math.max(rect.top, 0));
      return Math.max(1, el.scrollHeight - el.clientHeight) * visibleHeight;
    }
    let best = null;
    let bestScore = -1;
    const sample = root.querySelector('[data-testid="UserCell"], [data-testid="cellInnerDiv"]') || (root.matches && root.matches('[data-testid="primaryColumn"]') ? root : null);
    let node = sample;
    while (node && node !== document.body && node !== document.documentElement) {
      if (isCandidate(node)) {
        const s = score(node);
        if (s > bestScore) { best = node; bestScore = s; }
      }
      node = node.parentElement;
    }
    if (!best) {
      const nodes = root.querySelectorAll('div, section, main, [role="region"], [role="list"], [role="dialog"]');
      for (let i = 0; i < nodes.length; i++) {
        const el = nodes[i];
        if (!isCandidate(el)) continue;
        if (el.scrollHeight - el.clientHeight < 8) continue;
        if (!el.querySelector('[data-testid="UserCell"], [data-testid="cellInnerDiv"], [data-testid="UserDescription"], a[href]')) continue;
        const s = score(el);
        if (s > bestScore) { best = el; bestScore = s; }
      }
    }
    return best ? { type: 'element', el: best } : { type: 'window' };
  }

  /* ------------------------------------------------------------------ */
  /* 扫描当前 DOM 并合并去重                                              */
  /* ------------------------------------------------------------------ */

  function makeDomEntry(platform, anchor, card, ref) {
    const inferred = inferName(platform, anchor, card);
    const avatar = pickAvatar(card, platform);
    const fallbackName = ref.id || ref.handle || '';
    let name = inferred.name || fallbackName;
    if (!name) return null;

    let entry;
    if (platform === 'xiaohongshu') {
      entry = {
        user_id: ref.id,
        handle: '',
        name: cleanText(name).slice(0, 120),
        profile_url: ref.profile_url,
        avatar_url: avatar.url,
        bio: ''
      };
    } else if (platform === 'weibo') {
      entry = {
        user_id: ref.id,
        handle: '',
        name: cleanText(name).slice(0, 120),
        profile_url: ref.profile_url,
        avatar_url: avatar.url,
        bio: ''
      };
    } else if (platform === 'artstation') {
      entry = {
        user_id: '',
        handle: ref.handle,
        name: cleanText(name).slice(0, 120),
        profile_url: ref.profile_url,
        avatar_url: avatar.url,
        bio: ''
      };
    } else {
      entry = {
        user_id: ref.id,
        handle: '',
        name: cleanText(name).slice(0, 120),
        profile_url: ref.profile_url,
        avatar_url: avatar.url,
        bio: ''
      };
    }
    // 仅用于同一轮重复链接之间择优合并，不参与消息序列化。
    Object.defineProperty(entry, '_quality', { value: inferred.quality || (inferred.name ? 1 : 0), writable: true, enumerable: false });
    Object.defineProperty(entry, '_avatarQuality', { value: avatar.quality || 0, writable: true, enumerable: false });
    return entry;
  }

  /* 重复条目合并：名字从“兜底值”升级为真实文本，或补全头像。 */
  function mergeEntry(map, key, incoming, platform) {
    const existing = map.get(key);
    if (!existing) {
      map.set(key, incoming);
      return true;
    }
    const incomingQ = incoming._quality || 0;
    const existingQ = existing._quality || 0;
    const fallbackNames = [existing.user_id, existing.handle, incoming.user_id, incoming.handle].filter(Boolean);
    const existingLooksFallback = existing._quality <= 1 || (existing._quality < 2 && fallbackNames.indexOf(existing.name) !== -1);
    if (incomingQ > existingQ && incoming.name) {
      existing.name = incoming.name;
      existing._quality = incomingQ;
    } else if (existingLooksFallback && incomingQ > existingQ) {
      existing.name = incoming.name;
      existing._quality = incomingQ;
    }
    const incomingA = incoming._avatarQuality || 0;
    const existingA = existing._avatarQuality || 0;
    if (incomingA > existingA && incoming.avatar_url) {
      existing.avatar_url = incoming.avatar_url;
      existing._avatarQuality = incomingA;
    } else if (!existing.avatar_url && incoming.avatar_url) {
      existing.avatar_url = incoming.avatar_url;
      existing._avatarQuality = incomingA;
    }
    if (!existing.bio && incoming.bio) existing.bio = incoming.bio;
    return false;
  }

  function domAnchorSelector(platform) {
    if (platform === 'pixiv') return 'a[href*="/users/"]';
    if (platform === 'xiaohongshu') return 'a[href*="/user/profile/"]';
    if (platform === 'weibo') return 'a[href]';
    if (platform === 'artstation') return 'a[href]';
    if (platform === 'mihuashi') return 'a[href*="/profiles/"]';
    return 'a[href]';
  }

  function scanInto(map, platform, owner, opts) {
    const options = opts || {};
    const requireInViewport = !!options.requireInViewport;

    if (platform === 'twitter') {
      scanTwitterInto(map, owner, options);
      return;
    }

    const anchors = document.querySelectorAll(domAnchorSelector(platform));
    for (let i = 0; i < anchors.length; i++) {
      const anchor = anchors[i];
      if (requireInViewport) {
        // 小红书按契约额外要求 offsetParent !== null（隐藏/固定定位不可见链接排除）。
        if (platform === 'xiaohongshu') {
          if (!isLayoutVisible(anchor, true) || !isInViewport(anchor)) continue;
        } else if (!isLayoutVisible(anchor, false) || !isInViewport(anchor)) {
          continue;
        }
      } else {
        if (!isLayoutVisible(anchor, platform === 'xiaohongshu')) continue;
      }
      const ref = resolveUserRef(platform, anchor, owner);
      if (!ref) continue;
      const card = findCardForAnchor(anchor, platform, owner, ref);
      if (!isLayoutVisible(card, false)) {
        if (!isLayoutVisible(anchor, false)) continue;
      }
      const entry = makeDomEntry(platform, anchor, card, ref);
      if (!entry) continue;
      const key = platform + ':' + ref.key;
      mergeEntry(map, key, entry, platform);
    }
  }

  function cleanEntryForOutput(entry) {
    return {
      user_id: cleanText(entry.user_id || '').slice(0, 80),
      handle: cleanText(entry.handle || '').replace(/^@+/, '').slice(0, 80),
      name: cleanText(entry.name || '').slice(0, 120),
      profile_url: String(entry.profile_url || '').trim(),
      avatar_url: normalizeAvatarUrl(entry.avatar_url || ''),
      bio: cleanText(entry.bio || '').slice(0, 2000)
    };
  }

  function finalizeEntries(map) {
    const out = [];
    map.forEach(function (entry) {
      const clean = cleanEntryForOutput(entry);
      if (!clean.user_id && !clean.handle && !clean.profile_url) return;
      out.push(clean);
    });
    return out;
  }

  /* ------------------------------------------------------------------ */
  /* DOM 滚动                                                            */
  /* ------------------------------------------------------------------ */

  function findScrollTarget(platform) {
    if (platform === 'twitter') return findTwitterScrollTarget();
    if (platform !== 'xiaohongshu' && platform !== 'mihuashi') {
      return { type: 'window' };
    }
    const selector = platform === 'xiaohongshu' ? 'a[href*="/user/profile/"]' : 'a[href*="/profiles/"]';
    const nodes = document.querySelectorAll('div, section, main, [role="dialog"], [role="list"], [role="region"]');
    const vh = window.innerHeight || document.documentElement.clientHeight || 0;
    let best = null;
    let bestScore = -1;
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      if (el === document.body || el === document.documentElement) continue;
      const style = getComputedStyle(el);
      if (!(style.overflowY === 'auto' || style.overflowY === 'scroll' || style.overflowY === 'overlay')) continue;
      if (style.display === 'none' || style.visibility === 'hidden') continue;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      const visibleHeight = Math.min(rect.bottom, vh) - Math.max(rect.top, 0);
      if (visibleHeight < 80) continue;
      if (el.scrollHeight - el.clientHeight < 20) continue;
      if (!el.querySelector(selector)) continue;
      const score = (el.scrollHeight - el.clientHeight) * Math.max(1, visibleHeight);
      if (score > bestScore) {
        bestScore = score;
        best = el;
      }
    }
    return best ? { type: 'element', el: best } : { type: 'window' };
  }

  function getScrollState(target) {
    if (target && target.type === 'element' && target.el) {
      const el = target.el;
      return {
        top: el.scrollTop || 0,
        height: el.scrollHeight || 0,
        client: el.clientHeight || 0
      };
    }
    const se = document.scrollingElement || document.documentElement;
    const top = window.scrollY || window.pageYOffset || (se ? se.scrollTop : 0) || 0;
    const height = Math.max(
      (se && se.scrollHeight) || 0,
      document.documentElement ? document.documentElement.scrollHeight : 0,
      document.body ? document.body.scrollHeight : 0
    );
    const client = window.innerHeight || document.documentElement.clientHeight || (se ? se.clientHeight : 0) || 0;
    return { top: top, height: height, client: client };
  }

  function isAtBottom(target) {
    const s = getScrollState(target);
    return s.top + s.client >= s.height - 2;
  }

  /* 瞬间滚动（避免页面 CSS scroll-behavior:smooth 让滚动还没完成就扫描）。 */
  function scrollWindowTo(top) {
    const se = document.scrollingElement || document.documentElement;
    if (!se) return;
    try {
      if (typeof window.scrollTo === 'function') {
        // behavior:'instant' 在 Chromium 中有效；失败时退回直接赋值。
        window.scrollTo({ top: top, left: 0, behavior: 'instant' });
      }
    } catch (err) {
      /* ignore */
    }
    if (Math.abs((window.scrollY || 0) - top) > 2) {
      se.scrollTop = top;
      if (document.body && Math.abs((window.scrollY || 0) - top) > 2) document.body.scrollTop = top;
    }
  }

  function moveToTop(target) {
    if (target && target.type === 'element' && target.el) {
      const before = target.el.scrollTop || 0;
      if (before > 0) target.el.scrollTop = 0;
      return before > 0;
    }
    const beforeState = getScrollState(target);
    if (beforeState.top > 0) {
      scrollWindowTo(0);
      return true;
    }
    return false;
  }

  function scrollDownBy(target, delta) {
    if (target && target.type === 'element' && target.el) {
      const el = target.el;
      const max = Math.max(0, el.scrollHeight - el.clientHeight);
      el.scrollTop = Math.min(max, (el.scrollTop || 0) + delta);
      return;
    }
    const s = getScrollState(target);
    const max = Math.max(0, s.height - s.client);
    scrollWindowTo(Math.min(max, s.top + delta));
  }

  function zeroNote(platform, page, mode) {
    if (platform === 'twitter') return twitterZeroInfo(mode).note;
    const readyHint = page.page_kind === 'ready' ? (page.hint || '') : '';
    if (mode === 'all') {
      if (readyHint) return '未采集到关注用户。' + readyHint;
      return '没有采集到关注用户。请确认已打开关注列表并等待页面加载，再试一次。';
    }
    if (readyHint) return '未在当前页面找到可采集的用户。' + readyHint;
    return '未在当前页面找到可采集的用户。请确认已打开关注列表并等待页面加载；也可点击「获取全部」自动滚动页面。';
  }

  /* ------------------------------------------------------------------ */
  /* DOM 采集入口                                                        */
  /* ------------------------------------------------------------------ */

  async function collectDom(platform, page, mode, timing) {
    const owner = page.owner || {};
    const maxEntries = DOM_MAX_ALL[platform] || 5000;
    const isTwitter = platform === 'twitter';

    if (mode === 'page') {
      const map = new Map();
      emitProgress({ phase: 'collecting', count: 0, message: '正在读取当前页面已加载的用户…' });
      scanInto(map, platform, owner, { requireInViewport: true });
      const entries = finalizeEntries(map);
      let partial = false;
      let note = '';
      let errorKind = '';
      if (entries.length === 0) {
        if (isTwitter) {
          const zi = twitterZeroInfo(mode);
          errorKind = zi.kind;
          note = zi.note;
        } else {
          note = zeroNote(platform, page, mode);
        }
      } else if (isTwitter) {
        const issue = twitterStrongIssue();
        if (issue) {
          partial = true;
          errorKind = issue.kind;
          note = twitterIssueNote(issue.kind, entries.length);
        }
      }
      const total = isTwitter ? twitterReportedTotal(twitterRoot()) : null;
      const result = {
        ok: true,
        platform: platform,
        platform_label: page.platform_label,
        mode: mode,
        page_url: location.href,
        owner: owner,
        entries: entries,
        partial: partial,
        note: note
      };
      if (errorKind) result.error_kind = errorKind;
      if (total !== null) result.reported_total = total;
      return result;
    }

    const map = new Map();
    const target = findScrollTarget(platform);
    const reportedTotal = isTwitter ? twitterReportedTotal(twitterRoot()) : null;
    emitProgress({
      phase: 'collecting',
      count: 0,
      total: reportedTotal !== null ? reportedTotal : undefined,
      message: '正在读取关注列表，并自动滚动加载全部…'
    });

    const moved = moveToTop(target);
    // 回到顶部后给虚拟列表/懒加载一个渲染窗口；即使已在顶部也稍等首屏。
    await sleep(timing.poll);

    let rounds = 0;
    let stale = 0;
    let reason = 'bottom';
    let issueKind = '';

    // 首屏：允许收集当前已挂载的全部卡片（不要求都在视口内）。
    scanInto(map, platform, owner, { requireInViewport: false });
    if (isTwitter) {
      const firstIssue = twitterStrongIssue();
      if (firstIssue) {
        issueKind = firstIssue.kind;
        reason = 'blocked';
      }
    }

    while (reason !== 'blocked' && map.size < maxEntries) {
      if (rounds >= timing.maxRounds) {
        reason = 'rounds';
        break;
      }
      const state = getScrollState(target);

      if (isAtBottom(target)) {
        // 已在底部：再给懒加载一个 settle 窗口，看是否追加了新节点/高度。
        const prevHeight = state.height;
        const beforeSettleCount = map.size;
        await sleep(timing.settle);
        scanInto(map, platform, owner, { requireInViewport: false });
        if (isTwitter) {
          const settleIssue = twitterStrongIssue();
          if (settleIssue) {
            issueKind = settleIssue.kind;
            reason = 'blocked';
            break;
          }
        }
        const afterState = getScrollState(target);
        if (afterState.height > prevHeight + 2 || !isAtBottom(target) || map.size > beforeSettleCount) {
          stale = 0;
          rounds++;
          continue;
        }
        reason = 'bottom';
        break;
      }

      const beforeCount = map.size;
      const delta = Math.max(220, Math.floor((state.client || window.innerHeight || 800) * timing.step));
      scrollDownBy(target, delta);
      rounds++;
      await sleep(timing.poll);
      scanInto(map, platform, owner, { requireInViewport: false });

      if (isTwitter) {
        const issue = twitterStrongIssue();
        if (issue) {
          issueKind = issue.kind;
          reason = 'blocked';
          break;
        }
      }

      emitProgress({
        phase: 'collecting',
        count: map.size,
        total: reportedTotal !== null ? reportedTotal : undefined,
        message: '已采集 ' + map.size + ' 位' +
          (reportedTotal !== null && reportedTotal > map.size ? ' / 共 ' + reportedTotal + ' 位' : '') +
          '，正在滚动加载更多…'
      });

      if (map.size >= maxEntries) {
        reason = 'cap';
        break;
      }
      if (map.size === beforeCount) {
        stale++;
        // 如果这一步已经滚到列表底部，先交给下一轮的 settle 分支确认是否还有懒加载；
        // 否则最后一步恰好“无新增但到底”会被误判为未到末尾的 stale。
        if (stale >= timing.staleLimit && !isAtBottom(target)) {
          reason = 'stale';
          break;
        }
      } else {
        stale = 0;
      }
    }

    if (map.size >= maxEntries) reason = 'cap';

    const entries = finalizeEntries(map);
    let partial = false;
    let note = '';
    let errorKind = '';
    if (entries.length === 0) {
      if (isTwitter) {
        const zi = twitterZeroInfo(mode);
        errorKind = zi.kind;
        note = zi.note;
      } else {
        note = zeroNote(platform, page, mode);
      }
    } else if (reason === 'blocked') {
      partial = true;
      errorKind = issueKind || 'login';
      note = twitterIssueNote(errorKind, entries.length);
    } else if (reason === 'stale') {
      partial = true;
      note = '连续 ' + timing.staleLimit + ' 次滚动没有发现新用户，已按当前结果采集（可能未到列表末尾）。';
    } else if (reason === 'cap') {
      partial = true;
      note = '已达到采集上限（' + maxEntries + ' 位），仅同步已采集部分。';
    } else if (reason === 'rounds') {
      partial = true;
      note = '已达到最大滚动轮数（' + timing.maxRounds + ' 轮），结果可能不完整。';
    }

    const result = {
      ok: true,
      platform: platform,
      platform_label: page.platform_label,
      mode: mode,
      page_url: location.href,
      owner: owner,
      entries: entries,
      partial: partial,
      note: note
    };
    if (errorKind) result.error_kind = errorKind;
    if (reportedTotal !== null) result.reported_total = reportedTotal;
    return result;
  }

  /* ------------------------------------------------------------------ */
  /* API 平台：Pixiv / Bilibili                                          */
  /* ------------------------------------------------------------------ */

  function cursorKey(platform, page) {
    const owner = page.owner || {};
    const ownerKey = owner.user_id || owner.handle || page.owner_key || 'unknown';
    return 'ac_cursor_v1:' + platform + ':' + ownerKey;
  }

  function readCursor(key) {
    try {
      const raw = sessionStorage.getItem(key);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : null;
    } catch (err) {
      return null;
    }
  }

  function writeCursor(key, value) {
    try { sessionStorage.setItem(key, JSON.stringify(value)); } catch (err) { /* ignore */ }
  }

  function clearCursor(key) {
    try { sessionStorage.removeItem(key); } catch (err) { /* ignore */ }
  }

  async function fetchJson(url, label, timeoutMs) {
    const controller = new AbortController();
    const timer = setTimeout(function () { controller.abort(); }, timeoutMs || 15000);
    try {
      const res = await fetch(url, {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
        headers: { 'Accept': 'application/json' },
        signal: controller.signal
      });
      if (!res.ok) {
        throw new Error(label + ' 接口返回 HTTP ' + res.status + '，请稍后重试。');
      }
      let data;
      try {
        data = await res.json();
      } catch (err) {
        throw new Error(label + ' 接口返回的内容不是有效 JSON，请稍后重试。');
      }
      return data;
    } catch (err) {
      if (err && err.name === 'AbortError') {
        throw new Error(label + ' 接口请求超时（' + Math.round((timeoutMs || 15000) / 1000) + ' 秒），请检查网络后重试。');
      }
      if (err && err.name === 'TypeError') {
        throw new Error(label + ' 接口请求失败，请检查网络连接、登录状态后刷新页面再试。');
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  function pixivAvatar(u) {
    return normalizeAvatarUrl(u && (u.profileImageUrl || u.profileImageSmallUrl || ''));
  }

  async function fetchPixivPage(uid, offset) {
    const url = '/ajax/user/' + encodeURIComponent(uid) +
      '/following?offset=' + offset + '&limit=' + PIXIV_PAGE_SIZE + '&rest=show&lang=zh';
    const data = await fetchJson(url, 'Pixiv', 15000);
    const body = data && data.body;
    if (data && data.error) {
      const msg = body && body.message ? cleanText(body.message) : '';
      throw new Error('Pixiv：' + (msg || '请确认已登录 Pixiv 后重试。'));
    }
    const users = body && Array.isArray(body.users) ? body.users : [];
    const list = [];
    for (let i = 0; i < users.length; i++) {
      const u = users[i];
      if (!u || u.userId == null || u.userId === '') continue;
      const id = String(u.userId).trim();
      if (!/^\d+$/.test(id)) continue;
      const pixivId = cleanText(u.pixivId || '');
      list.push({
        user_id: id,
        handle: pixivId,
        name: cleanText(u.userName || '') || pixivId || id,
        profile_url: 'https://www.pixiv.net/users/' + id,
        avatar_url: pixivAvatar(u),
        bio: cleanText(u.userComment || '')
      });
    }
    const totalNum = body && body.total !== undefined && body.total !== null && body.total !== '' ? Number(body.total) : NaN;
    return {
      list: list,
      rawCount: users.length,
      total: Number.isFinite(totalNum) && totalNum >= 0 ? Math.floor(totalNum) : null
    };
  }

  async function fetchBilibiliPage(uid, pageNo) {
    const url = 'https://api.bilibili.com/x/relation/followings?vmid=' + encodeURIComponent(uid) +
      '&pn=' + pageNo + '&ps=' + BILIBILI_PAGE_SIZE + '&order=desc&order_type=attention';
    const data = await fetchJson(url, 'Bilibili', 15000);
    if (!data || typeof data.code !== 'number') {
      throw new Error('Bilibili 接口返回格式异常，请稍后重试。');
    }
    if (data.code !== 0) {
      const rawMsg = cleanText(data.message || '');
      let msg = rawMsg;
      if (data.code === -101) msg = '请先登录 Bilibili 后再采集' + (rawMsg ? '（' + rawMsg + '）' : '') + '。';
      throw new Error('Bilibili：' + (msg || '接口返回错误（code ' + data.code + '），请稍后重试。'));
    }
    const payload = data.data && typeof data.data === 'object' ? data.data : {};
    const rawList = Array.isArray(payload.list) ? payload.list : [];
    const list = [];
    for (let i = 0; i < rawList.length; i++) {
      const m = rawList[i];
      if (!m || m.mid == null || m.mid === '') continue;
      const id = String(m.mid).trim();
      if (!/^\d+$/.test(id)) continue;
      list.push({
        user_id: id,
        handle: '',
        name: cleanText(m.uname || '') || id,
        profile_url: 'https://space.bilibili.com/' + id,
        avatar_url: normalizeAvatarUrl(m.face || ''),
        bio: cleanText(m.sign || '')
      });
    }
    const totalNum = Number(payload.total);
    return {
      list: list,
      rawCount: rawList.length,
      total: Number.isFinite(totalNum) && totalNum >= 0 ? Math.floor(totalNum) : null
    };
  }

  function apiResult(page, mode, entries, extra) {
    return Object.assign({
      ok: true,
      platform: page.platform,
      platform_label: page.platform_label,
      mode: mode,
      page_url: location.href,
      owner: page.owner || {},
      entries: entries,
      partial: false,
      note: '',
      reported_total: null,
      dom_fallback: false
    }, extra || {});
  }

  /* Pixiv：offset 游标，每页 24。
   * total 只作进度/核对提示：Pixiv 的 total 可能滞后，不能作为提前停止的唯一依据。
   * 「本页」严格只读一页，按实际 rawCount 推进 offset；「全部」短页也继续，直到真正空页。
   * 「全部」遇到接口异常、重复页、空页缺口或 total 与实际不一致时，再用页面 DOM 兜底合并。 */
  function mergePixivFallback(apiEntries, domEntries, maxEntries) {
    const map = new Map();
    const cap = Math.max(0, Number(maxEntries) || PIXIV_MAX_ALL);
    for (let i = 0; i < apiEntries.length && map.size < cap; i++) {
      const entry = apiEntries[i];
      const id = entry && entry.user_id ? String(entry.user_id) : '';
      if (id && !map.has(id)) map.set(id, entry);
    }
    let added = 0;
    for (let i = 0; i < domEntries.length && map.size < cap; i++) {
      const entry = domEntries[i];
      const id = entry && entry.user_id ? String(entry.user_id) : '';
      if (id && !map.has(id)) {
        map.set(id, entry);
        added++;
      }
    }
    return { entries: Array.from(map.values()), added: added };
  }

  async function collectPixivApi(page, mode, timing) {
    const uid = page.owner && page.owner.user_id;
    if (!uid || !isAsciiDigits(uid)) {
      throw new Error('无法从当前地址识别 Pixiv 用户 uid，请重新打开你的关注列表页后再试。');
    }
    const key = cursorKey('pixiv', page);

    function recordExtra(extra) {
      return apiResult(page, mode, extra.entries, extra);
    }

    function progressPercent(count, total) {
      if (total === null || total <= 0) return null;
      return Math.min(99, Math.round(count / total * 100));
    }

    if (mode === 'all') {
      clearCursor(key);
      const collected = new Map();
      let pageNo = 0;
      let requestedOffset = 0;
      let fetchedRaw = 0;
      let total = null;
      let stopReason = '';
      let stopNote = '';
      let apiError = null;
      let noNewPages = 0;

      try {
        while (true) {
          if (pageNo >= PIXIV_MAX_PAGES) {
            stopReason = 'pages';
            break;
          }
          pageNo++;
          const shownBefore = Math.min(collected.size, PIXIV_MAX_ALL);
          emitProgress({
            phase: 'collecting',
            count: shownBefore,
            page: pageNo,
            total: total,
            reported_total: total,
            percent: progressPercent(shownBefore, total),
            message: '正在读取第 ' + pageNo + ' 页… 已采集 ' + shownBefore + ' 位' +
              (total !== null ? '（接口显示共 ' + total + ' 位）' : '')
          });

          let pageData;
          try {
            pageData = await fetchPixivPage(uid, requestedOffset);
          } catch (err) {
            apiError = err;
            if (pageNo === 1) {
              stopReason = 'first-error';
              break;
            }
            stopReason = 'error';
            stopNote = '已采集 ' + collected.size + ' 位，但在第 ' + pageNo + ' 页中断：' + friendlyError(err);
            break;
          }

          if (pageData.total !== null) total = pageData.total;
          fetchedRaw += pageData.rawCount;
          let added = 0;
          for (let i = 0; i < pageData.list.length; i++) {
            const entry = pageData.list[i];
            const id = entry && entry.user_id ? String(entry.user_id) : '';
            if (!id || collected.has(id) || collected.size >= PIXIV_MAX_ALL) continue;
            collected.set(id, entry);
            added++;
          }
          if (added > 0) noNewPages = 0;
          else noNewPages++;

          const shownAfter = Math.min(collected.size, PIXIV_MAX_ALL);
          emitProgress({
            phase: 'collecting',
            count: shownAfter,
            page: pageNo,
            total: total,
            reported_total: total,
            percent: progressPercent(shownAfter, total),
            message: '已读取第 ' + pageNo + ' 页… 已采集 ' + shownAfter + ' 位' +
              (pageData.rawCount === 0 ? '（接口返回空页）' : '')
          });

          if (collected.size >= PIXIV_MAX_ALL) {
            stopReason = 'cap';
            stopNote = '已达到采集上限（' + PIXIV_MAX_ALL + ' 位），仅同步已采集部分。';
            break;
          }
          if (pageData.rawCount === 0) {
            stopReason = 'empty';
            break;
          }
          if (noNewPages >= PIXIV_STALE_PAGES) {
            stopReason = 'duplicate';
            stopNote = '连续 ' + PIXIV_STALE_PAGES + ' 页没有发现新用户（接口可能重复返回或忽略了翻页参数），已停止继续翻页以避免死循环。';
            break;
          }

          // 关键：按接口实际返回的 rawCount 推进 offset；短页不提前停。
          requestedOffset += pageData.rawCount;
          if (timing.apiDelay > 0) await sleep(timing.apiDelay);
        }
      } catch (err) {
        clearCursor(key);
        throw err;
      }
      clearCursor(key);

      let entries = Array.from(collected.values()).slice(0, PIXIV_MAX_ALL);
      let domFallback = false;
      let domAdded = 0;
      let dom = null;
      const apiCount = entries.length;
      const gap = total !== null ? Math.max(0, total - apiCount) : 0;
      const mismatch = total !== null && apiCount > total;

      if (stopReason === 'first-error') {
        if (!apiError) apiError = new Error('Pixiv 接口首页读取失败。');
        try {
          dom = await collectDom('pixiv', page, 'all', timing);
        } catch (domErr) {
          dom = null;
        }
        const domEntries = dom && Array.isArray(dom.entries) ? dom.entries : [];
        if (domEntries.length > 0) {
          const merged = mergePixivFallback(entries, domEntries, PIXIV_MAX_ALL);
          const domPartial = !!dom.partial;
          return recordExtra({
            entries: merged.entries,
            partial: domPartial,
            note: 'Pixiv 接口首页读取失败（' + friendlyError(apiError) + '）；已改用页面 DOM 自动滚动兜底，采集到 ' +
              merged.entries.length + ' 位' + (domPartial ? '，' + friendlyError(dom.note || '页面可能未加载完，结果可能不完整') : '') + '。',
            reported_total: total,
            dom_fallback: true
          });
        }
        throw apiError;
      }

      const needsFallback = stopReason === 'error' || stopReason === 'duplicate' ||
        (stopReason === 'empty' && (gap > 0 || mismatch));
      if (needsFallback) {
        try {
          dom = await collectDom('pixiv', page, 'all', timing);
        } catch (domErr) {
          dom = { ok: false, entries: [], partial: true, note: '页面 DOM 兜底失败：' + friendlyError(domErr) };
        }
        const domEntries = dom && Array.isArray(dom.entries) ? dom.entries : [];
        if (domEntries.length > 0) {
          const merged = mergePixivFallback(entries, domEntries, PIXIV_MAX_ALL);
          domAdded = merged.added;
          entries = merged.entries;
          domFallback = domAdded > 0;
        }
      }

      const mergedCount = entries.length;
      const stillBelowTotal = total !== null && mergedCount < total;
      const coveredTotal = total !== null && mergedCount >= total;
      const domIncomplete = !!(dom && dom.partial);
      let partial = false;
      let note = '';

      if (stopReason === 'cap' || stopReason === 'pages') {
        partial = true;
        note = stopReason === 'cap'
          ? stopNote
          : '已达到最大分页数（' + PIXIV_MAX_PAGES + ' 页），仅同步已采集部分。';
      } else if (stopReason === 'empty') {
        if (!needsFallback) {
          partial = false;
          note = apiCount === 0 ? zeroNote('pixiv', page, mode) : '';
        } else if (gap === 0 && mismatch) {
          // 接口已到空页，但实际读到的用户多于它报告的 total：total 不可靠，用 DOM 做一次补充核对。
          if (domFallback) {
            partial = domIncomplete;
            note = '接口 total 显示 ' + total + ' 位，但翻页实际读到 ' + apiCount + ' 位（total 可能未及时更新）；已用页面 DOM 自动滚动补充 ' +
              domAdded + ' 位，合并去重后共 ' + mergedCount + ' 位' + (partial ? '，页面可能未加载完，结果可能不完整。' : '。');
          } else {
            partial = false;
            note = '接口 total 显示 ' + total + ' 位，但翻页实际读到 ' + apiCount + ' 位（total 可能未及时更新，以实际翻页结果为准）。';
          }
        } else {
          // 到空页时仍少于接口报告的 total：缺口需要 DOM 兜底。
          partial = stillBelowTotal || (domFallback && domIncomplete && !coveredTotal) ||
            (apiCount === 0 && !domFallback);
          if (domFallback) {
            note = '接口翻页到空页时仅采集到 ' + apiCount + ' 位（接口 total 为 ' + total + '）；已用页面 DOM 自动滚动兜底补充 ' +
              domAdded + ' 位，合并去重后共 ' + mergedCount + ' 位' +
              (partial ? '，仍可能遗漏（如已注销、不可见或懒加载未完成）。' : '，已覆盖接口报告的总数。');
          } else {
            const domFailure = dom && !dom.ok ? '（DOM 兜底失败：' + friendlyError(dom.note || dom.error || '未知错误') + '）' : '';
            note = '接口翻页到空页时仅采集到 ' + apiCount + ' 位，少于接口报告的 ' + total + ' 位' + domFailure +
              '；结果可能不完整（如已注销、不可见或接口限制）。';
          }
        }
      } else {
        // error：中途失败保留已采部分；duplicate：连续无新用户停止。
        partial = true;
        const baseNote = stopNote || ('已采集 ' + apiCount + ' 位，但接口翻页异常中断。');
        const totalText = total === null ? '未知' : String(total);
        if (domFallback) {
          partial = !(coveredTotal && dom && !domIncomplete);
          note = baseNote + '；已用页面 DOM 自动滚动兜底补充 ' + domAdded + ' 位，合并去重后共 ' + mergedCount +
            ' 位（接口 total 为 ' + totalText + '）' +
            (partial ? '，仍可能遗漏，请稍后重试「获取全部」。' : '，已覆盖接口总数。');
        } else {
          const domFailure = dom && !dom.ok ? ' DOM 兜底也失败：' + friendlyError(dom.note || dom.error || '未知错误') + '。' : ' 页面 DOM 兜底未补充到新的用户。';
          note = baseNote + domFailure + '结果可能不完整，请稍后重试。';
        }
      }

      if (entries.length === 0 && !note) note = zeroNote('pixiv', page, mode);
      return recordExtra({
        entries: entries,
        partial: partial,
        note: note,
        reported_total: total,
        dom_fallback: domFallback
      });
    }

    // mode === 'page'：严格只读下一未取页面（游标在 sessionStorage，刷新页/关闭 popup 仍在）。
    let cursor = readCursor(key);
    if (!cursor || !Number.isFinite(cursor.offset) || cursor.offset < 0) {
      cursor = { offset: 0, done: false, fetched: 0, pages: 0, total: null };
    }
    let savedTotal = null;
    if (cursor.total !== null && cursor.total !== undefined) {
      const saved = Number(cursor.total);
      if (Number.isFinite(saved) && saved >= 0) savedTotal = Math.floor(saved);
    }
    if (cursor.done) {
      const previous = cursor.fetched ? '（此前已通过本页获取采集 ' + cursor.fetched + ' 位）' : '';
      return recordExtra({
        entries: [],
        note: '已到关注列表末尾' + previous + '，没有更多页可获取了。可点击「获取全部」重新从头完整采集。',
        reported_total: savedTotal
      });
    }

    const pageNo = (Number(cursor.pages) || 0) + 1;
    emitProgress({
      phase: 'collecting',
      count: 0,
      page: pageNo,
      total: savedTotal,
      reported_total: savedTotal,
      percent: progressPercent(Number(cursor.offset) || 0, savedTotal),
      message: '正在读取第 ' + pageNo + ' 页… 已采集 0 位'
    });

    const pageData = await fetchPixivPage(uid, cursor.offset);
    const entries = pageData.list;
    const total = pageData.total !== null ? pageData.total : savedTotal;
    const nextOffset = cursor.offset + pageData.rawCount;
    const done = pageData.rawCount === 0 || (total !== null && nextOffset >= total);
    const fetched = (Number(cursor.fetched) || 0) + entries.length;
    writeCursor(key, {
      offset: nextOffset,
      done: done,
      fetched: fetched,
      pages: pageNo,
      total: total,
      at: nowIso()
    });
    emitProgress({
      phase: 'collecting',
      count: entries.length,
      page: pageNo,
      total: total,
      reported_total: total,
      percent: progressPercent(nextOffset, total),
      message: '已读取第 ' + pageNo + ' 页… 本页 ' + entries.length + ' 位'
    });

    let note = '';
    if (entries.length === 0) {
      if (done && total !== null && nextOffset < total) {
        note = '本页接口返回空结果，但接口显示共 ' + total + ' 位、当前仅读到 ' + nextOffset +
          ' 位；可能接口暂时限制或返回异常，建议点击「获取全部」重试或稍后再试。';
      } else {
        note = done
          ? '已到关注列表末尾，没有更多关注用户。'
          : '本页没有可采集的有效用户，可继续点击「获取本页」读取下一页。';
      }
    } else if (done) {
      note = '已到关注列表末尾。';
    } else if (total !== null && nextOffset < total && pageData.rawCount < PIXIV_PAGE_SIZE) {
      note = '本页接口仅返回 ' + pageData.rawCount + ' 位（接口显示共 ' + total + ' 位），可继续点击「获取本页」读取下一页。';
    }
    return recordExtra({
      entries: entries,
      note: note,
      reported_total: total
    });
  }

  /* Bilibili：页码游标，每页 20。total 作为完成目标；短页继续，空页停止；
   * 跨页按 user_id 去重，连续 2 页无新增时停止并标 partial；total 缺口也标 partial。
   * 与 Pixiv 不同，Bilibili 没有页面 DOM 兜底，因此缺口只提示可能不完整。 */
  async function collectBilibiliApi(page, mode, timing) {
    const uid = page.owner && page.owner.user_id;
    if (!uid || !/^\d+$/.test(uid)) {
      throw new Error('无法从当前地址识别 Bilibili 用户 uid，请打开个人空间的关注列表页后再试。');
    }
    const key = cursorKey('bilibili', page);
    const maxPages = Math.ceil(BILIBILI_MAX_ALL / BILIBILI_PAGE_SIZE) + 2;

    if (mode === 'all') {
      clearCursor(key);
      const entries = [];
      const seen = new Set();
      let partial = false;
      let note = '';
      let total = null;
      let pageNo = 0;
      let noNewPages = 0;
      try {
        while (true) {
          if (pageNo >= maxPages) {
            partial = true;
            note = '已达到最大分页数，仅同步已采集部分。';
            break;
          }
          pageNo++;
          emitProgress({
            phase: 'collecting',
            count: entries.length,
            page: pageNo,
            total: total,
            percent: total && total > 0 ? Math.min(99, Math.round(entries.length / total * 100)) : null,
            message: '正在读取第 ' + pageNo + ' 页… 已采集 ' + entries.length + ' 位'
          });
          let pageData;
          try {
            pageData = await fetchBilibiliPage(uid, pageNo);
          } catch (err) {
            if (entries.length === 0) throw err;
            partial = true;
            note = '已采集 ' + entries.length + ' 位，但在第 ' + pageNo + ' 页中断：' + friendlyError(err);
            break;
          }
          if (pageData.total !== null) total = pageData.total;
          let added = 0;
          for (let i = 0; i < pageData.list.length; i++) {
            const entry = pageData.list[i];
            const id = entry && entry.user_id ? String(entry.user_id) : '';
            if (!id || seen.has(id)) continue;
            seen.add(id);
            entries.push(entry);
            added++;
          }
          emitProgress({
            phase: 'collecting',
            count: entries.length,
            page: pageNo,
            total: total,
            percent: total && total > 0 ? Math.min(99, Math.round(entries.length / total * 100)) : null,
            message: '已读取第 ' + pageNo + ' 页… 已采集 ' + entries.length + ' 位'
          });
          if (entries.length >= BILIBILI_MAX_ALL) {
            partial = true;
            note = '已达到采集上限（' + BILIBILI_MAX_ALL + ' 位），仅同步已采集部分。';
            break;
          }
          if (total !== null && total > 0 && entries.length >= total) break;
          if (pageData.rawCount === 0) break;
          if (added === 0) {
            noNewPages++;
            if (noNewPages >= 2) {
              partial = true;
              note = '连续 2 页没有新增可采集用户，已按当前结果采集（可能未到列表末尾）。';
              break;
            }
          } else {
            noNewPages = 0;
          }
          if (timing.apiDelay > 0) await sleep(timing.apiDelay);
        }
      } catch (err) {
        clearCursor(key);
        throw err;
      }
      clearCursor(key);
      if (entries.length === 0) {
        if (total !== null && total > 0) {
          partial = true;
          note = '接口翻页到空页时未采集到关注用户，但接口报告共 ' + total + ' 位，结果可能不完整。';
        } else if (!note) {
          note = zeroNote('bilibili', page, 'all');
        }
      } else if (!partial && total !== null && total > 0 && entries.length < total) {
        partial = true;
        note = '接口翻页到空页时仅采集到 ' + entries.length + ' 位，少于接口报告的 ' + total + ' 位，结果可能不完整。';
      }
      return apiResult(page, mode, entries, {
        partial: partial,
        note: note
      });
    }

    // mode === 'page'
    let cursor = readCursor(key);
    if (!cursor || typeof cursor.page !== 'number') {
      cursor = { page: 1, done: false, fetched: 0, pages: 0, total: null };
    }
    if (cursor.done) {
      const extra = cursor.fetched ? '（此前已通过本页获取采集 ' + cursor.fetched + ' 位）' : '';
      return apiResult(page, mode, [], {
        note: '已到关注列表末尾' + extra + '，没有更多页可获取了。可点击「获取全部」重新从头完整采集。'
      });
    }

    const pageNo = cursor.page;
    emitProgress({
      phase: 'collecting',
      count: 0,
      page: pageNo,
      total: cursor.total,
      percent: cursor.total && cursor.total > 0 ? Math.min(99, Math.round((Number(cursor.fetched) || 0) / cursor.total * 100)) : null,
      message: '正在读取第 ' + pageNo + ' 页… 已采集 0 位'
    });
    const pageData = await fetchBilibiliPage(uid, pageNo);
    const seen = new Set();
    const entries = [];
    for (let i = 0; i < pageData.list.length; i++) {
      const entry = pageData.list[i];
      const id = entry && entry.user_id ? String(entry.user_id) : '';
      if (!id || seen.has(id)) continue;
      seen.add(id);
      entries.push(entry);
    }
    const total = pageData.total !== null ? pageData.total : cursor.total;
    const hasTotal = total !== null && total > 0;
    const fetched = (Number(cursor.fetched) || 0) + entries.length;
    const reachedByTotal = hasTotal && fetched >= total;
    const done = pageData.rawCount === 0 || reachedByTotal || (!hasTotal && pageData.rawCount < BILIBILI_PAGE_SIZE);
    writeCursor(key, {
      page: pageNo + 1,
      done: done,
      fetched: fetched,
      pages: (Number(cursor.pages) || 0) + 1,
      total: total,
      at: nowIso()
    });

    let note = '';
    let partial = false;
    if (entries.length === 0) {
      note = done
        ? '已到关注列表末尾，没有更多关注用户。'
        : '本页没有可采集的有效用户，可继续点击「获取本页」读取下一页。';
    } else if (done) {
      if (hasTotal && fetched < total) {
        partial = true;
        note = '已到关注列表末尾，但累计仅采集到 ' + fetched + ' 位，少于接口报告的 ' + total + ' 位，结果可能不完整。';
      } else {
        note = '已到关注列表末尾。';
      }
    } else if (pageData.rawCount < BILIBILI_PAGE_SIZE) {
      note = '本页仅返回 ' + entries.length + ' 位，可能还有下一页；可继续点击「获取本页」。';
    }
    return apiResult(page, mode, entries, { note: note, partial: partial });
  }

  /* ------------------------------------------------------------------ */
  /* 消息入口                                                            */
  /* ------------------------------------------------------------------ */

  let collecting = false;

  async function handleCollect(message) {
    const mode = message && message.mode === 'all' ? 'all' : 'page';
    activeRunId = message && typeof message.runId === 'string' ? message.runId : '';
    const timing = normalizeTiming(message && message.timing);
    const page = Sites.analyzePage(location.href);
    if (!page.supported) {
      throw new Error('当前站点暂不支持。支持 Pixiv、Twitter/X、Bilibili、小红书、微博、ArtStation 和米画师。');
    }
    if (!page.can_collect) {
      throw new Error(page.hint || '请先打开关注列表页，再点击采集。');
    }
    if (page.platform === 'pixiv' || page.platform === 'bilibili') {
      // 注意：必须由页面同源 context 直接 fetch（携带 SameSite Cookie），不要改走 background。
      return page.platform === 'pixiv'
        ? collectPixivApi(page, mode, timing)
        : collectBilibiliApi(page, mode, timing);
    }
    return collectDom(page.platform, page, mode, timing);
  }

  try {
    chrome.runtime.onMessage.addListener(function (message, sender, sendResponse) {
      if (!message || typeof message.type !== 'string') return false;

      if (message.type === 'AC_PING') {
        sendResponse({ ok: true, ready: true, version: VERSION });
        return false;
      }

      if (message.type === 'AC_COLLECT') {
        if (collecting) {
          sendResponse({ ok: false, error: '当前页面正在采集，请稍候。', entries: [], note: '' });
          return false;
        }
        collecting = true;
        handleCollect(message).then(function (result) {
          collecting = false;
          sendResponse(result);
        }).catch(function (err) {
          collecting = false;
          sendResponse({ ok: false, error: friendlyError(err), entries: [], note: '' });
        });
        return true;
      }

      return false;
    });
  } catch (err) {
    /* 非扩展环境（测试未装 chrome stub）下静默，允许直接注入进行纯函数测试。 */
  }
})();
