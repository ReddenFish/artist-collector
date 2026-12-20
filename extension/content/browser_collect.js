/* 画师收集器 · Chrome 登录态采集桥：内容脚本（X / Pixiv，其余站点通用封面兜底）
 *
 * 由 background service worker 通过 chrome.scripting.executeScript 注入到「非激活的临时标签页」，
 * 只响应 {type:"AC_BROWSER_JOB", job} 消息，不依赖 shared/sites.js 的任何全局符号。
 *
 * 隐私：本文件不读取、不打印、不存储 Cookie。Pixiv 详情请求只在本机已登录的 pixiv.net 页面上下文里
 * 发起同源 fetch（credentials:"include"），Cookie 由 Chrome 自动携带，脚本本身接触不到 Cookie 值。
 *
 * 消息应答：{ok:true, data, error:""} / {ok:false, data:null, error:"中文错误"}。
 * 供 fixture 测试的开关（生产不设置即为默认值）：
 *   window.__AC_BRIDGE_SLEEP__        function(ms) -> Promise，或数字 0 表示零等待
 *   window.__AC_BRIDGE_TIMEOUT_MS__   等待页面就绪的超时（默认 45000）
 *   window.__AC_BRIDGE_SCROLL_MS__    每轮滚动后的等待（默认 900）
 *   window.__AC_BRIDGE_SETTLE_MS__    X 就绪后的短暂稳定等待（默认 300）
 *   window.__AC_BRIDGE_TIME_BUDGET_MS__ 总时限（默认 crawl 240000 / preview 45000）
 *   window.__AC_BRIDGE_FETCH_TIMEOUT_MS__ 单次 Pixiv fetch 超时（默认 20000）
 *   window.__AC_BRIDGE_NOW__          function() -> 毫秒时钟（默认 Date.now）
 */
(function () {
  'use strict';

  var VERSION = '1.2.0';
  var DEFAULT_WAIT_MS = 45000;
  var RATE_SLEEP_MS = 380;              // Pixiv 每次请求之间 350–500ms，取 380ms 低频访问
  var FETCH_TIMEOUT_MS = 20000;         // 单次 fetch 最多 20s，防止 /ajax/illust 永久挂起
  var PREVIEW_TIME_BUDGET_MS = 45000;   // 硬超时 preview 50s，留 5s 回传
  var CRAWL_TIME_BUDGET_MS = 240000;    // 契约：crawl 总时长控制在 240s 内（bridge 硬超时 250s）
  var MAX_SCROLL_ROUNDS = 30;
  var STALE_ROUNDS = 3;
  var POLL_STEP_MS = 250;

  // ---------------------------------------------------------------------------
  // 基础小工具
  // ---------------------------------------------------------------------------
  function isObj(x) { return !!x && typeof x === 'object'; }
  function cleanText(v) { return String(v == null ? '' : v).replace(/\s+/g, ' ').trim(); }
  function toInt(v, d) {
    var n = parseInt(v, 10);
    return isFinite(n) ? n : (d == null ? 0 : d);
  }
  function clampInt(v, lo, hi, d) {
    var n = parseInt(v, 10);
    if (!isFinite(n)) n = d;
    return Math.max(lo, Math.min(hi, n));
  }
  function numOr(v, wv, d) {
    if (typeof v === 'number' && isFinite(v) && v >= 0) return v;
    if (typeof wv === 'number' && isFinite(wv) && wv >= 0) return wv;
    return d;
  }
  function getWin() { return (typeof window !== 'undefined' && window) ? window : {}; }
  function realSleep(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  function normalizeUrl(src, base) {
    var raw = String(src == null ? '' : src).trim();
    if (!raw) return '';
    if (raw.indexOf('//') === 0) raw = 'https:' + raw;
    try { return new URL(raw, base || undefined).href; } catch (e) { return raw; }
  }
  function cleanHandle(value) {
    var s = String(value == null ? '' : value).trim();
    if (!s) return '';
    s = s.replace(/^https?:\/\/(?:www\.)?(?:x|twitter)\.com\//i, '');
    s = s.replace(/^@+/, '');
    s = s.split(/[\/?#]/)[0];
    return s.trim();
  }
  function resolveLimit(raw, mode, max) {
    var preview = mode !== 'crawl';
    var cap = preview ? Math.min(6, max) : max;
    var def = preview ? 6 : 60;
    var n = parseInt(raw, 10);
    if (!isFinite(n) || n <= 0) n = def;
    return Math.max(1, Math.min(cap, n));
  }

  // 测试/外部注入：sleep、时钟、文档、fetch、超时等
  function resolveTiming(opts) {
    opts = opts || {};
    var w = getWin();
    var inj = w.__AC_BRIDGE_SLEEP__;
    var custom = opts.sleep || (typeof inj === 'function' ? inj : (typeof inj === 'number' ? function () { return Promise.resolve(); } : null));
    var sleep = custom
      ? function (ms) { try { return Promise.resolve(custom(ms)); } catch (e) { return Promise.reject(e); } }
      : realSleep;
    var rawNow = (typeof opts.now === 'function') ? opts.now : ((typeof w.__AC_BRIDGE_NOW__ === 'function') ? w.__AC_BRIDGE_NOW__ : Date.now);
    return {
      sleep: sleep,
      now: function () { var n = Number(rawNow()); return isFinite(n) ? n : Date.now(); },
      doc: opts.doc || (typeof document !== 'undefined' ? document : null),
      win: opts.win || w,
      fetch: (typeof opts.fetch === 'function') ? opts.fetch : null,
      waitTimeoutMs: numOr(opts.waitTimeoutMs, w.__AC_BRIDGE_TIMEOUT_MS__, DEFAULT_WAIT_MS),
      scrollMs: numOr(opts.scrollMs, w.__AC_BRIDGE_SCROLL_MS__, 940),
      settleMs: numOr(opts.settleMs, w.__AC_BRIDGE_SETTLE_MS__, 300),
      budgetMs: numOr(opts.timeBudgetMs, w.__AC_BRIDGE_TIME_BUDGET_MS__, null),
      fetchTimeoutMs: numOr(opts.fetchTimeoutMs, w.__AC_BRIDGE_FETCH_TIMEOUT_MS__, FETCH_TIMEOUT_MS),
      maxRounds: Math.max(1, toInt(opts.maxRounds, MAX_SCROLL_ROUNDS)),
      staleRounds: Math.max(1, toInt(opts.staleRounds, STALE_ROUNDS))
    };
  }

  function timeoutText(ms) {
    return ms >= 1000 ? Math.round(ms / 1000) + ' 秒' : Math.round(ms) + ' 毫秒';
  }

  function pageFetch(t, url, init) {
    var timeoutMs = (t && t.fetchTimeoutMs != null) ? t.fetchTimeoutMs : FETCH_TIMEOUT_MS;
    return new Promise(function (resolve, reject) {
      var settled = false;
      var timer = null;
      var controller = null;
      var reqInit = init ? Object.assign({}, init) : {};
      function finish(fn, value) {
        if (settled) return;
        settled = true;
        if (timer) { try { clearTimeout(timer); } catch (e) {} timer = null; }
        fn(value);
      }
      try {
        if (typeof AbortController === 'function' && !reqInit.signal) {
          controller = new AbortController();
          reqInit.signal = controller.signal;
        }
      } catch (e0) {}
      if (timeoutMs > 0) {
        timer = setTimeout(function () {
          try { if (controller) controller.abort(); } catch (e1) {}
          finish(reject, new Error('接口请求超时（' + timeoutText(timeoutMs) + '未响应），已中止本次请求'));
        }, timeoutMs);
      }
      var p;
      try {
        if (t && typeof t.fetch === 'function') p = t.fetch(url, reqInit);
        else {
          var w = getWin();
          if (w && typeof w.fetch === 'function') p = w.fetch(url, reqInit);
          else p = Promise.reject(new Error('页面 fetch 不可用'));
        }
      } catch (e2) {
        finish(reject, e2);
        return;
      }
      Promise.resolve(p).then(function (resp) { finish(resolve, resp); }, function (err) { finish(reject, err); });
    });
  }

  function bodyText(doc) {
    var b = doc && doc.body;
    if (!b) return '';
    try {
      if (typeof b.innerText === 'string' && b.innerText) return b.innerText;
    } catch (e) {}
    return b.textContent || '';
  }

  // ---------------------------------------------------------------------------
  // 通用滚动（X / Pixiv 都不直接改地址栏，只滚动已打开的临时标签页）
  // ---------------------------------------------------------------------------
  function findScrollContainers(doc, win) {
    var out = [];
    if (!doc || !doc.querySelector || !win || typeof win.getComputedStyle !== 'function') return out;
    var scope = doc.querySelector('[data-testid="primaryColumn"]');
    if (!scope) return out;
    var all;
    try { all = scope.querySelectorAll('div, section, main'); } catch (e) { return out; }
    for (var i = 0; i < all.length && out.length < 3; i++) {
      var el = all[i];
      try {
        if (el.scrollHeight <= el.clientHeight + 80 || el.clientHeight < 120) continue;
        var st = win.getComputedStyle(el);
        if (st && (st.overflowY === 'auto' || st.overflowY === 'scroll')) out.push(el);
      } catch (e2) {}
    }
    return out;
  }

  function pageScrollHeight(doc, win) {
    var el = (doc && (doc.scrollingElement || doc.documentElement || doc.body)) || null;
    var h = el ? (el.scrollHeight || 0) : 0;
    var boxes = findScrollContainers(doc, win);
    for (var i = 0; i < boxes.length; i++) h = Math.max(h, boxes[i].scrollHeight || 0);
    return h;
  }

  function isAtBottom(doc, win, includeContainers) {
    var el = (doc && (doc.scrollingElement || doc.documentElement || doc.body)) || null;
    var viewport = (win && win.innerHeight) || 720;
    var y = (win && typeof win.scrollY === 'number') ? win.scrollY : (el ? (el.scrollTop || 0) : 0);
    var winBottom = !el || (y + viewport >= (el.scrollHeight || 0) - 8);
    if (!includeContainers) return winBottom;
    var boxes = findScrollContainers(doc, win);
    if (!boxes.length) return winBottom;
    for (var i = 0; i < boxes.length; i++) {
      if (boxes[i].scrollTop + boxes[i].clientHeight < (boxes[i].scrollHeight || 0) - 8) return false;
    }
    return true;
  }

  // 渐进滚动（每次约 0.85 屏），避免一步跳到底导致 X 虚拟列表跳过中间内容；
  // 同时兼容内层滚动容器与 window 滚动。手动派发 scroll 事件，配合站点懒加载。
  function scrollPageStep(doc, win, includeContainers) {
    var el = (doc && (doc.scrollingElement || doc.documentElement || doc.body)) || null;
    var viewport = (win && win.innerHeight) || 720;
    var beforeY = (win && typeof win.scrollY === 'number') ? win.scrollY : (el ? (el.scrollTop || 0) : 0);
    var maxY = Math.max(0, ((el && el.scrollHeight) || 0) - viewport);
    var step = Math.max(280, Math.round(viewport * 0.85));
    var targetY = Math.min(maxY, beforeY + step);
    try {
      if (win && typeof win.scrollTo === 'function') {
        try { win.scrollTo({ top: targetY, left: 0, behavior: 'instant' }); }
        catch (e1) { win.scrollTo(0, targetY); }
      }
    } catch (e) {}
    if (includeContainers) {
      var boxes = findScrollContainers(doc, win);
      for (var i = 0; i < boxes.length; i++) {
        try {
          var box = boxes[i];
          var b = box.scrollTop || 0;
          box.scrollTop = Math.min(box.scrollHeight || 0, b + Math.max(280, Math.round((box.clientHeight || 600) * 0.85)));
          box.dispatchEvent(new Event('scroll'));
        } catch (e2) {}
      }
    }
    try { if (win && typeof win.dispatchEvent === 'function') win.dispatchEvent(new Event('scroll')); } catch (e3) {}
    return true;
  }

  // ---------------------------------------------------------------------------
  // X / Twitter
  // ---------------------------------------------------------------------------
  function cleanXHandle(value) { return cleanHandle(value); }

  function buildTwitterUrl(handle) {
    var h = cleanHandle(handle);
    if (!/^[A-Za-z0-9_]{1,30}$/.test(h)) throw new Error('X 采集目标缺少有效的 handle（应为 x.com 用户名）。');
    return 'https://x.com/' + h + '/media';
  }

  function twitterRoot(doc) {
    return (doc && doc.querySelector && doc.querySelector('[data-testid="primaryColumn"]')) || doc;
  }

  function parseStatusHref(href) {
    if (!href) return null;
    var s = String(href);
    var m = s.match(/\/(?:([A-Za-z0-9_]{1,30})\/)?status\/(\d+)(?:\/(?:photo|video)\/(\d+))?/);
    if (m) return { id: m[2], author: m[1] || '', photo: m[3] ? parseInt(m[3], 10) : 0, video: /\/video\/\d+/.test(s) };
    m = s.match(/\/status(?:es)?\/(\d+)/);
    if (m) return { id: m[1], author: '', photo: 0, video: false };
    return null;
  }

  // X 2026 /media 照片网格：img 直接包在 <a href="/<handle>/status/<id>/photo/<n>"> 里，
  // 没有 tweetPhoto / article / primaryColumn。这里统一识别「pbs.twimg.com/media/」原图候选，
  // 排除头像、横幅、视频缩略图；src 无 query 时优先取 srcset 里带 format 的地址以保留原始格式。
  function isExcludedTwitterMediaUrl(url) {
    var u = String(url || '');
    if (!/pbs\.twimg\.com\/media\//i.test(u)) return true;
    return /profile_images|profile_banners|amplify_video_thumb|ext_tw_video_thumb|tweet_video_thumb|video_thumb|emoji|\/card_img\//i.test(u);
  }

  function firstSrcsetUrl(img) {
    var raw = '';
    try { raw = img.getAttribute('srcset') || img.getAttribute('data-srcset') || ''; } catch (e) {}
    if (!raw) return '';
    var first = String(raw).split(',')[0].trim().split(/\s+/)[0] || '';
    return first ? normalizeUrl(first, 'https://x.com/') : '';
  }

  // 从 <img> 的所有懒加载/响应式来源里挑一个 pbs media 地址：
  // currentSrc / src / data-src / srcset 首项；若同时存在带 ?format= 的候选，优先选它（保留原始格式）。
  function pickTwitterMediaSrc(img) {
    if (!img || !img.getAttribute) return '';
    var cands = [];
    try { if (img.currentSrc) cands.push(String(img.currentSrc)); } catch (e0) {}
    ['src', 'data-src', 'data-original'].forEach(function (name) {
      try {
        var v = img.getAttribute(name);
        if (v && !/^data:/i.test(String(v).trim())) cands.push(String(v));
      } catch (e1) {}
    });
    try {
      var rawSet = img.getAttribute('srcset') || img.getAttribute('data-srcset') || '';
      if (rawSet) {
        String(rawSet).split(',').forEach(function (part) {
          var u = part.trim().split(/\s+/)[0];
          if (u) cands.push(u);
        });
      }
    } catch (e2) {}
    var media = [];
    for (var i = 0; i < cands.length; i++) {
      var c = String(cands[i] || '').trim();
      if (!/pbs\.twimg\.com\/media\//i.test(c)) continue;
      if (c.indexOf('//') === 0) c = 'https:' + c;
      if (!/^https?:\/\//i.test(c)) continue;
      if (isExcludedTwitterMediaUrl(c)) continue;
      if (media.indexOf(c) === -1) media.push(c);
    }
    if (!media.length) return '';
    for (var j = 0; j < media.length; j++) {
      if (/[?&]format=/i.test(media[j])) return normalizeUrl(media[j], 'https://x.com/');
    }
    return normalizeUrl(media[0], 'https://x.com/');
  }

  function twitterMediaImgSelector() {
    return '[data-testid="tweetPhoto"] img, img[data-testid="tweetPhoto"], ' +
      'img[src*="pbs.twimg.com/media/"], img[srcset*="pbs.twimg.com/media/"], img[data-src*="pbs.twimg.com/media/"]';
  }

  function twitterHasContent(doc) {
    if (!doc || !doc.querySelector) return false;
    var root = twitterRoot(doc);
    if (!root || !root.querySelector) return false;
    return !!(root.querySelector('[data-testid="UserName"]') ||
      root.querySelector('[data-testid="UserDescription"]') ||
      root.querySelector('img[src*="profile_images"]') ||
      root.querySelector('[data-testid="tweetPhoto"] img, img[data-testid="tweetPhoto"]') ||
      root.querySelector('img[srcset*="pbs.twimg.com/media/"], img[data-src*="pbs.twimg.com/media/"]') ||
      root.querySelector('article[data-testid="tweet"]') ||
      root.querySelector('a[href*="/status/"]'));
  }

  function twitterBlockedHit(doc) {
    if (!doc || !doc.querySelector) return '';
    if (twitterHasContent(doc)) return '';
    var sels = [
      '[data-testid="loginButton"]', 'a[href="/login"]', 'a[href*="/i/flow/login"]',
      'a[href*="/i/flow/signup"]', 'input[name="text"][autocomplete="username"]',
      'form[action*="login"]'
    ];
    for (var i = 0; i < sels.length; i++) {
      try { if (doc.querySelector(sels[i])) return 'selector:' + sels[i]; } catch (e) {}
    }
    var text = bodyText(doc).slice(0, 6000);
    var m = text.match(/Sign in to X|Log in to X|Sign in to Twitter|Log in to Twitter|登录\s*X|登录 Twitter|登入\s*X|加入\s*X|Join X|创建账号|Create account|Something went wrong|出错了|发生错误|This account doesn['’]t exist|Account suspended|此账号不存在|该账号不存在|账号已被冻结|账号已冻结|请先登录|请登录后|Log in|Sign in|Sign up/i);
    return m ? ('text:' + String(m[0]).slice(0, 40)) : '';
  }

  function twitterBlocked(doc) {
    return !!twitterBlockedHit(doc);
  }

  async function waitForTwitter(t, handle) {
    var attempts = Math.max(1, Math.ceil(t.waitTimeoutMs / POLL_STEP_MS));
    var msg = '请确认 Chrome 已登录 x.com 且可打开 @' + handle;
    for (var i = 0; i < attempts; i++) {
      if (twitterHasContent(t.doc)) return true;
      if (twitterBlocked(t.doc)) throw new Error(msg);
      if (i < attempts - 1) await t.sleep(POLL_STEP_MS);
    }
    if (twitterHasContent(t.doc)) return true;
    throw new Error(msg);
  }

  function parseCount(value) {
    if (typeof value === 'number') return (isFinite(value) && value > 0) ? Math.floor(value) : 0;
    var text = String(value == null ? '' : value).replace(/,/g, '').replace(/\s+/g, '');
    var m = text.match(/(\d+(?:\.\d+)?)(万|亿|[kKmMwW])?/);
    if (!m) return 0;
    var n = parseFloat(m[1]);
    if (!isFinite(n) || n <= 0) return 0;
    var unit = (m[2] || '').toLowerCase();
    var mult = 1;
    if (unit === '万' || unit === 'w') mult = 10000;
    else if (unit === '亿') mult = 100000000;
    else if (unit === 'k') mult = 1000;
    else if (unit === 'm') mult = 1000000;
    return Math.max(0, Math.round(n * mult));
  }

  function extractTwitterProfile(doc, handle) {
    var root = twitterRoot(doc) || doc;
    var jobHandle = cleanHandle(handle);
    var name = '';
    var userNameEl = root.querySelector ? root.querySelector('[data-testid="UserName"]') : null;
    if (userNameEl) {
      var spans = userNameEl.querySelectorAll('span');
      for (var i = 0; i < spans.length; i++) {
        var t = cleanText(spans[i].textContent);
        if (!t || t.charAt(0) === '@' || /^(Verified|已认证)/i.test(t)) continue;
        name = t;
        break;
      }
      if (!name) {
        var raw = cleanText(userNameEl.textContent);
        name = raw.replace(/@[A-Za-z0-9_]{1,30}/g, ' ').trim();
      }
    }
    if (!name && doc.querySelector) {
      var og = doc.querySelector('meta[property="og:title"]');
      if (og) {
        var c = cleanText(og.getAttribute('content'));
        c = c.replace(/^X\s*上的\s*/i, '');
        c = c.replace(/\s*\/\s*X\s*$/i, '').replace(/\s+on\s+X\s*$/i, '').replace(/\s*\(@[A-Za-z0-9_]+\)\s*/g, ' ').trim();
        c = c.replace(/^X\s*上的\s*/i, '').trim();
        name = c;
      }
    }
    if (!name) {
      var title = cleanText(doc.title || '');
      title = title.replace(/^\(\d+\)\s*/, '').replace(/^X\s*上的\s*/i, '')
        .replace(/\s*的(?:照片|媒体|相片|图片|视频)(?:和视频)?\s*\/\s*X\s*$/i, '')
        .replace(/\s*\/\s*X\s*$/i, '').replace(/\s*\(@[A-Za-z0-9_]+\)\s*/g, ' ').trim();
      if (title && !/^X$/i.test(title)) name = title;
    }
    var pageHandle = '';
    var screen = root.querySelector ? root.querySelector('[data-testid="UserScreenName"]') : null;
    if (screen) {
      var hm = cleanText(screen.textContent).match(/@?([A-Za-z0-9_]{1,30})/);
      if (hm) pageHandle = hm[1];
    }
    var bioEl = root.querySelector ? root.querySelector('[data-testid="UserDescription"]') : null;
    var bio = bioEl ? cleanText(bioEl.textContent) : '';
    var avatar = '';
    var avatarEl = (root.querySelector && root.querySelector('img[src*="profile_images"]')) ||
      (doc.querySelector && doc.querySelector('img[src*="profile_images"]'));
    var ogImg = doc.querySelector ? doc.querySelector('meta[property="og:image"]') : null;
    var ogImgContent = ogImg ? normalizeUrl(ogImg.getAttribute('content') || '', 'https://x.com/') : '';
    // /media 网格页的 og:image 是 400x400 头像，比页面里的 48px 小头像更清晰；旧版资料页无 og:image 时仍用 img。
    if (ogImgContent && /profile_images/i.test(ogImgContent)) avatar = ogImgContent;
    if (!avatar && avatarEl) avatar = normalizeUrl(avatarEl.currentSrc || avatarEl.getAttribute('src') || avatarEl.src || '', 'https://x.com/');
    if (!avatar && ogImgContent) avatar = ogImgContent;
    if (!avatar && doc.querySelector) {
      var ogImg2 = doc.querySelector('meta[property="og:image"]');
      if (ogImg2) avatar = normalizeUrl(ogImg2.getAttribute('content') || '', 'https://x.com/');
    }
    var followers = 0, following = 0;
    var anchors = root.querySelectorAll ? root.querySelectorAll('a[href]') : [];
    for (var j = 0; j < anchors.length; j++) {
      var a = anchors[j];
      var href = String(a.getAttribute('href') || '').split('?')[0].split('#')[0];
      var txt = cleanText(a.textContent || a.getAttribute('aria-label') || '');
      if (!followers && (/\/followers\/?$/.test(href) || /\/verified_followers\/?$/.test(href))) followers = parseCount(txt);
      if (!following && /\/following\/?$/.test(href)) following = parseCount(txt);
    }
    // 2026 /media 网格页没有 followers/following 链接，数字在 og:description 或正文文本里：
    // 例："214,054 关注者 · 1,125 正在关注。 已加入 2016年1月。" / "1,125 正在关注 21.4万 关注者"
    if (!followers || !following) {
      var statText = '';
      var ogDesc = doc.querySelector ? doc.querySelector('meta[property="og:description"]') : null;
      if (ogDesc) statText += ' ' + cleanText(ogDesc.getAttribute('content') || '');
      statText += ' ' + cleanText(bodyText(doc).slice(0, 4000));
      if (!followers) {
        var fm = statText.match(/([\d.,]+(?:\s*[万亿kKmM])?)\s*(?:位)?\s*(?:关注者|粉丝|Followers?)/i);
        if (fm) followers = parseCount(fm[1]);
      }
      if (!following) {
        var gm = statText.match(/([\d.,]+(?:\s*[万亿kKmM])?)\s*(?:正在关注|关注中|Following)/i);
        if (gm) following = parseCount(gm[1]);
      }
    }
    return {
      name: name,
      handle: pageHandle || jobHandle,
      bio: bio,
      avatar: avatar,
      followers: followers,
      following: following
    };
  }

  // 把 pbs.twimg.com 的缩略图地址改成原图：保留已有 format，没有则 format=jpg，name=orig。
  function toOriginalUrl(src) {
    var raw = String(src == null ? '' : src).trim();
    if (!raw) return '';
    if (raw.indexOf('//') === 0) raw = 'https:' + raw;
    var u;
    try { u = new URL(raw, 'https://x.com/'); } catch (e) { return raw; }
    if (u.protocol === 'http:') u.protocol = 'https:';
    var format = u.searchParams.get('format') || '';
    var others = [];
    u.searchParams.forEach(function (value, key) {
      if (key === 'name' || key === 'format') return;
      others.push([key, value]);
    });
    var q = new URLSearchParams();
    for (var i = 0; i < others.length; i++) q.append(others[i][0], others[i][1]);
    q.set('format', format || 'jpg');
    q.set('name', 'orig');
    u.search = q.toString();
    u.hash = '';
    return u.href;
  }

  function findStatusForImage(img, doc) {
    var el = img;
    for (var depth = 0; depth < 10 && el && el !== doc.body && el !== doc.documentElement; depth++, el = el.parentElement) {
      try {
        if (el.matches && el.matches('a[href*="/status/"]')) {
          var own = parseStatusHref(el.getAttribute('href'));
          if (own) return { id: own.id, anchor: el, photo: own.photo || 0, video: !!own.video, href: String(el.getAttribute('href') || '') };
        }
        if (el.querySelectorAll) {
          var anchors = el.querySelectorAll('a[href*="/status/"]');
          for (var k = 0; k < anchors.length; k++) {
            var p = parseStatusHref(anchors[k].getAttribute('href'));
            if (p) return { id: p.id, anchor: anchors[k], photo: p.photo || 0, video: !!p.video, href: String(anchors[k].getAttribute('href') || '') };
          }
        }
      } catch (e) {}
    }
    return null;
  }

  function extractTweetTitle(img, anchor) {
    var scope = null;
    try {
      scope = img.closest ? img.closest('article[data-testid="tweet"], article, [data-testid="cellInnerDiv"]') : null;
    } catch (e) {}
    if (!scope && anchor) {
      try { scope = anchor.closest ? anchor.closest('article[data-testid="tweet"], article, [data-testid="cellInnerDiv"]') : null; } catch (e2) {}
    }
    if (!scope) return '';
    var nodes = scope.querySelectorAll('[data-testid="tweetText"]');
    for (var i = 0; i < nodes.length; i++) {
      var t = cleanText(nodes[i].innerText || nodes[i].textContent || '');
      if (t) return t.length > 200 ? (t.slice(0, 199) + '…') : t;
    }
    return '';
  }

  // 提取 X 图片作品。state.tweetMedia 跨轮保留，保证同一条推文的 media_index 稳定、图片去重。
  // 兼容两类 DOM：
  //   A) 2026 /media 照片网格：<a href="/handle/status/<id>/photo/<n>"><img src=".../media/XXX" srcset="...?format=png&name=small ..."></a>
  //      无 primaryColumn / tweetPhoto / article；直接从图片自身或祖先的 status 链接取 tweet id 与 photo 序号。
  //   B) 旧版时间线 / 详情页：article[data-testid="tweet"] 内的 tweetPhoto img（保留快速路径）。
  // 找不到 status 链接时用图片 basename 生成稳定 id（key=twitter_<basename>_1），不丢弃可用媒体图。
  function extractTwitterWorks(doc, handle, state, profile) {
    if (!doc || !doc.querySelectorAll) return [];
    state = state || {};
    if (!state.tweetMedia) state.tweetMedia = {};
    var jobHandle = cleanHandle(handle);
    var scope = twitterRoot(doc) || doc;
    var sel = twitterMediaImgSelector();
    var imgs = [];
    try { imgs = scope.querySelectorAll(sel); } catch (e) {}
    if ((!imgs || !imgs.length) && scope !== doc) {
      try { imgs = doc.querySelectorAll(sel); } catch (e2) { imgs = []; }
    }
    var seenImgs = [];
    var works = [];
    for (var i = 0; i < imgs.length; i++) {
      var img = imgs[i];
      if (!img || seenImgs.indexOf(img) !== -1) continue;
      seenImgs.push(img);
      var src = pickTwitterMediaSrc(img);
      if (!src || isExcludedTwitterMediaUrl(src)) continue;
      var orig = toOriginalUrl(src);
      var base = orig.split('?')[0];
      var st = findStatusForImage(img, doc);
      if (st && st.video) continue; // 视频单元格的封面图不计入图片作品
      var sid = '';
      var fallback = false;
      var url = '';
      if (st && st.id) {
        sid = st.id;
        url = 'https://x.com/' + jobHandle + '/status/' + sid;
      } else {
        var bm = base.match(/\/media\/([^\/?#]+)/);
        if (!bm || !bm[1]) continue;
        sid = String(bm[1]).replace(/[^A-Za-z0-9_]/g, '');
        if (!sid) continue;
        fallback = true;
        url = 'https://x.com/' + jobHandle;
      }
      var bucket = state.tweetMedia[sid];
      if (!bucket || Array.isArray(bucket) || !bucket.bases) bucket = state.tweetMedia[sid] = { bases: {}, used: {}, next: 1 };
      if (bucket.bases[base]) continue;
      var mediaIndex = 0;
      if (!fallback && st && st.photo > 0 && !bucket.used[st.photo]) mediaIndex = st.photo;
      if (!mediaIndex) {
        mediaIndex = bucket.next || 1;
        while (bucket.used[mediaIndex]) mediaIndex++;
      }
      bucket.used[mediaIndex] = true;
      bucket.bases[base] = mediaIndex;
      bucket.next = Math.max(bucket.next || 1, mediaIndex + 1);
      var key = 'twitter_' + sid + '_' + mediaIndex;
      var title = extractTweetTitle(img, st ? st.anchor : null);
      if (!title) title = 'X @' + jobHandle + ' 作品 ' + sid;
      var w = toInt(img.naturalWidth, 0) || toInt(img.getAttribute('width'), 0) || toInt(img.getAttribute('data-width'), 0) || 0;
      var h = toInt(img.naturalHeight, 0) || toInt(img.getAttribute('height'), 0) || toInt(img.getAttribute('data-height'), 0) || 0;
      works.push({
        id: key,
        work_id: key,
        key: key,
        tweet_id: sid,
        media_index: mediaIndex,
        title: title,
        url: url,
        source: 'twitter',
        image_url: orig,
        thumb_url: orig,
        original_url: orig,
        width: w,
        height: h,
        author: (profile && profile.name) ? profile.name : ('@' + jobHandle),
        tags: [],
        media_type: 'image'
      });
    }
    return works;
  }

  // 安全诊断：只含计数/布尔/短标题/短命中片段，不包含 Cookie、HTML、正文全文，供 0 件定位与排障。
  function twitterDiagnostics(doc, t, handle) {
    var out = {
      finalUrl: '',
      title: '',
      readyState: '',
      primaryColumn: false,
      mediaImages: 0,
      mediaImagesInPrimary: 0,
      tweetPhotoCount: 0,
      statusLinkCount: 0,
      hasContent: false,
      blocked: false,
      blockedHit: '',
      bodyTextLength: 0
    };
    if (!doc || !doc.querySelectorAll) return out;
    try {
      var w = (t && t.win) || (typeof window !== 'undefined' ? window : null);
      out.finalUrl = String((w && w.location && w.location.href) || (doc.location && doc.location.href) || '');
    } catch (e0) {}
    try { out.title = cleanText(doc.title || '').slice(0, 160); } catch (e1) {}
    try { out.readyState = String(doc.readyState || ''); } catch (e2) {}
    try { out.primaryColumn = !!doc.querySelector('[data-testid="primaryColumn"]'); } catch (e3) {}
    try {
      var primary = doc.querySelector('[data-testid="primaryColumn"]');
      var all = doc.querySelectorAll('img');
      for (var i = 0; i < all.length; i++) {
        var s = pickTwitterMediaSrc(all[i]);
        if (!s || isExcludedTwitterMediaUrl(s)) continue;
        out.mediaImages++;
        if (primary && primary.contains(all[i])) out.mediaImagesInPrimary++;
      }
      out.tweetPhotoCount = doc.querySelectorAll('[data-testid="tweetPhoto"] img, img[data-testid="tweetPhoto"]').length;
      out.statusLinkCount = doc.querySelectorAll('a[href*="/status/"]').length;
    } catch (e4) {}
    try { out.hasContent = twitterHasContent(doc); } catch (e5) {}
    try {
      var hit = twitterBlockedHit(doc);
      out.blocked = !!hit;
      out.blockedHit = hit ? String(hit).slice(0, 80) : '';
    } catch (e6) {}
    try { out.bodyTextLength = bodyText(doc).length; } catch (e7) {}
    return out;
  }

  function twitterDiagnosticText(d) {
    return '诊断：primaryColumn=' + (d.primaryColumn ? '有' : '无') +
      '，媒体图=' + d.mediaImages +
      '，tweetPhoto=' + d.tweetPhotoCount +
      '，status 链接=' + d.statusLinkCount +
      '，hasContent=' + (d.hasContent ? '是' : '否') +
      '，登录墙=' + (d.blocked ? '是' : '否') +
      (d.blockedHit ? '（命中 ' + d.blockedHit + '）' : '');
  }

  async function collectTwitter(job, opts) {
    var target = (job && job.target) || {};
    var handle = cleanXHandle(target.id || target.handle || '');
    if (!handle) handle = cleanXHandle(target.profile_url || '');
    if (!/^[A-Za-z0-9_]{1,30}$/.test(handle)) throw new Error('X 采集目标缺少有效的 handle（应为 x.com 用户名）。');
    var mode = (job && job.mode === 'crawl') ? 'crawl' : 'preview';
    var limit = resolveLimit(job && job.limit, mode, 500);
    var t = resolveTiming(opts);
    var doc = t.doc;
    if (!doc) throw new Error('页面尚未就绪，无法采集 X 内容。');
    var startedAt = t.now();
    var budgetMs = (t.budgetMs != null) ? t.budgetMs : (mode === 'crawl' ? CRAWL_TIME_BUDGET_MS : PREVIEW_TIME_BUDGET_MS);

    await waitForTwitter(t, handle);
    if (t.settleMs > 0) await t.sleep(t.settleMs);

    var state = { tweetMedia: {} };
    var works = [];
    var profile = extractTwitterProfile(doc, handle);

    function accumulate() {
      profile = extractTwitterProfile(doc, handle) || profile;
      var batch = extractTwitterWorks(doc, handle, state, profile);
      var added = 0;
      for (var i = 0; i < batch.length && works.length < limit; i++) {
        works.push(batch[i]);
        added++;
      }
      return added;
    }

    accumulate();
    var rounds = 0, stale = 0, partial = false, stopReason = '';
    while (works.length < limit) {
      if (rounds >= t.maxRounds) {
        partial = true;
        stopReason = '达到最大滚动次数，仅采集到前 ' + works.length + ' 张图片';
        break;
      }
      if (t.now() - startedAt > budgetMs) {
        partial = true;
        stopReason = '达到采集时间上限，仅采集到前 ' + works.length + ' 张图片';
        break;
      }
      rounds++;
      var beforeHeight = pageScrollHeight(doc, t.win);
      scrollPageStep(doc, t.win, true);
      await t.sleep(t.scrollMs);
      var added = accumulate();
      if (added > 0) { stale = 0; continue; }
      stale++;
      if (stale >= t.staleRounds) {
        var bottom = isAtBottom(doc, t.win, true);
        var grew = pageScrollHeight(doc, t.win) > beforeHeight + 8;
        if (!bottom || grew) {
          partial = true;
          stopReason = '页面停止加载，可能仅采集到前 ' + works.length + ' 张图片';
        }
        break;
      }
    }

    for (var w = 0; w < works.length; w++) works[w].author = profile.name || ('@' + handle);
    var note = '来自 Chrome 登录态页面采集';
    if (partial && stopReason) note += '；' + stopReason;
    var diag = twitterDiagnostics(doc, t, handle);
    if (works.length === 0) {
      note += '；该用户媒体页暂未发现图片作品';
      note += '；' + twitterDiagnosticText(diag);
      if (diag.blocked && diag.blockedHit && diag.blockedHit.indexOf('text:') === 0) {
        var hitText = diag.blockedHit.slice(5);
        if (/登录|Sign|Log|Join|Create|账号|出错了|Something|此账号|该账号/.test(hitText)) {
          note += '；页面提示「' + hitText + '」，请确认 Chrome 已登录 x.com 且可打开 @' + handle;
        }
      }
      if (diag.finalUrl && /^https?:/i.test(diag.finalUrl) && !new RegExp('/' + handle + '(/|$)', 'i').test(diag.finalUrl)) {
        note += '；当前页面地址 ' + diag.finalUrl + '（可能被重定向）';
      }
    }
    return {
      platform: 'twitter',
      user: {
        id: handle,
        name: profile.name || ('@' + handle),
        handle: handle,
        bio: profile.bio || '',
        avatar: profile.avatar || '',
        profile_url: 'https://x.com/' + handle,
        stats: {
          followers: profile.followers || 0,
          following: profile.following || 0,
          likes_collects: 0,
          posted: 0
        }
      },
      works: works,
      partial: partial,
      errors: [],
      note: note,
      // 安全排障信息：只含计数/布尔/短标题/短命中片段，不含 Cookie、HTML、正文全文。
      debug: diag
    };
  }

  // ---------------------------------------------------------------------------
  // Pixiv
  // ---------------------------------------------------------------------------
  function buildPixivUrl(uid, includeR18) {
    var u = String(uid == null ? '' : uid).trim();
    if (!/^\d+$/.test(u)) throw new Error('Pixiv 采集目标缺少有效的数字 uid。');
    // include_r18 默认 true 时加 ?r18=1；若后台 safe_mode 传 false 则用默认页。
    // 作品详情始终走 /ajax/illust/<id>，R18 元数据原样保留，由后端 safe_mode 过滤。
    return 'https://www.pixiv.net/users/' + u + '/artworks' + (includeR18 === false ? '' : '?r18=1');
  }

  function resolvePixivUid(job) {
    var target = (job && job.target) || {};
    var raw = (target.id != null && target.id !== '') ? target.id : (target.uid != null ? target.uid : '');
    var uid = String(raw == null ? '' : raw).trim();
    if (!/^\d+$/.test(uid)) uid = '';
    if (!uid) {
      var m = String(target.profile_url || '').match(/\/users\/(\d+)/);
      if (m) uid = m[1];
    }
    return uid;
  }

  function pixivProfileReady(doc) {
    if (!doc || !doc.querySelector) return false;
    if (doc.querySelector('img[src*="user-profile"]')) return true;
    var og = doc.querySelector('meta[property="og:image"]');
    if (og && /user-profile/i.test(og.getAttribute('content') || '')) return true;
    if (doc.querySelector('[data-testid="user-profile"]')) return true;
    return false;
  }

  function pixivCaptcha(doc) {
    if (!doc || !doc.querySelector) return false;
    try {
      if (doc.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="challenges.cloudflare"], [class*="captcha" i], [id*="captcha" i]')) return true;
    } catch (e) {}
    if (pixivProfileReady(doc) || extractPixivIds(doc).length > 0) return false;
    var text = bodyText(doc).slice(0, 4000);
    return /验证码|人机验证|人机身份验证|CAPTCHA|captcha|Cloudflare|Just a moment|Checking your browser/i.test(text);
  }

  function pixivLoginWall(doc) {
    if (!doc || !doc.querySelector) return false;
    var href = '';
    try { href = (doc.location && doc.location.href) || (typeof location !== 'undefined' && location.href) || ''; } catch (e) {}
    if (/\/login(?:[\/?#]|$)/i.test(href) && extractPixivIds(doc).length === 0) return true;
    try {
      if (doc.querySelector('#login-form, form[action*="/login"], input[name="pixiv_id"], input[name="password"][autocomplete="current-password"]')) return true;
    } catch (e2) {}
    if (!pixivProfileReady(doc) && extractPixivIds(doc).length === 0) {
      var text = bodyText(doc).slice(0, 4000);
      if (/ログイン|登录|登入|Sign in|Log in/i.test(text) && /pixiv/i.test(text + ' ' + href)) {
        if (!/イラスト|artworks/i.test(text)) return true;
      }
    }
    return false;
  }

  function isExcludedPixivAnchor(a, doc) {
    var el = a;
    for (var depth = 0; depth < 10 && el && el.nodeType === 1; depth++, el = el.parentElement) {
      if (el === doc.body || el === doc.documentElement) break;
      var tag = String(el.tagName || '').toUpperCase();
      if (tag === 'ASIDE' || tag === 'NAV' || tag === 'FOOTER') return true;
      var attrs = ['data-testid', 'data-gtm-value', 'class', 'id'];
      for (var i = 0; i < attrs.length; i++) {
        var v = el.getAttribute ? (el.getAttribute(attrs[i]) || '') : '';
        if (v && /recommend|related|ranking|pickup|おすすめ|関連/i.test(v)) return true;
      }
    }
    return false;
  }

  function collectPixivIdsFrom(root, doc, out, seen) {
    if (!root || !root.querySelectorAll) return;
    var anchors = root.querySelectorAll('a[href*="/artworks/"]');
    for (var i = 0; i < anchors.length; i++) {
      var a = anchors[i];
      if (isExcludedPixivAnchor(a, doc)) continue;
      var href = a.getAttribute('href') || '';
      var path = '';
      try { path = new URL(href, 'https://www.pixiv.net').pathname; } catch (e) { continue; }
      if (/\/bookmark_add(?:\/|$)/i.test(path)) continue;
      var m = path.match(/^\/artworks\/(\d+)\/?$/);
      if (!m) continue;
      var id = m[1];
      if (!id || id === '0' || seen[id]) continue;
      seen[id] = true;
      out.push(id);
    }
  }

  // 优先主作品区容器（[data-testid="user-illust"] → main → section），最后才回退全页；
  // 排除 aside/nav/footer 与推荐/相关作品区域，以及 /artworks/<id>/bookmark_add 链接。
  function extractPixivIds(doc) {
    if (!doc || !doc.querySelector) return [];
    var out = [], seen = {};
    var primary = doc.querySelector('[data-testid="user-illust"]');
    if (primary) {
      collectPixivIdsFrom(primary, doc, out, seen);
      if (out.length) return out;
      out = []; seen = {};
    }
    var main = doc.querySelector('main');
    if (main) {
      collectPixivIdsFrom(main, doc, out, seen);
      if (out.length) return out;
      out = []; seen = {};
    }
    var sections = doc.querySelectorAll('section');
    for (var s = 0; s < sections.length; s++) {
      var sec = sections[s];
      try { if (sec.closest && sec.closest('aside, nav, footer')) continue; } catch (e) {}
      var tmp = [];
      collectPixivIdsFrom(sec, doc, tmp, {});
      if (tmp.length > out.length) out = tmp;
    }
    if (out.length) return out;
    out = []; seen = {};
    collectPixivIdsFrom(doc, doc, out, seen);
    return out;
  }

  // Pixiv 作品列表在第 2 页及之后是前端分页，DOM 滚动拿不到；登录态下用同源
  // `/ajax/user/<uid>/profile/all` 可一次性拿到该用户全部插画/漫画 ID（含旧作）。
  function comparePixivIdDesc(a, b) {
    if (a.length !== b.length) return b.length - a.length;
    return a < b ? 1 : (a > b ? -1 : 0);
  }

  function buildPixivAllIds(body) {
    var ids = [], seen = {};
    body = body || {};
    function add(bucket) {
      if (!bucket || typeof bucket !== 'object') return;
      for (var k in bucket) {
        if (Object.prototype.hasOwnProperty.call(bucket, k) && /^\d+$/.test(String(k)) && !seen[k]) {
          seen[k] = true;
          ids.push(String(k));
        }
      }
    }
    add(body.illusts);
    add(body.manga);
    ids.sort(comparePixivIdDesc);
    return ids;
  }

  function pixivHasPagination(doc) {
    if (!doc || !doc.querySelector) return false;
    try {
      if (doc.querySelector('a[href*="?p=2"], a[href*="&p=2"], a[href*="?p=2&"], [data-testid="pagination"] a, nav[aria-label*="page" i] a')) return true;
      var links = doc.querySelectorAll('a[href]');
      for (var i = 0; i < links.length; i++) {
        var href = String(links[i].getAttribute('href') || '');
        if (/[?&]p=2(?:&|$)/.test(href) && /\/users\/\d+\/artworks/.test(href)) return true;
      }
    } catch (e) {}
    return false;
  }

  async function fetchPixivAllIds(t, uid) {
    var url = '/ajax/user/' + encodeURIComponent(uid) + '/profile/all?lang=zh';
    var resp;
    try {
      resp = await pageFetch(t, url, {
        credentials: 'include',
        headers: { Accept: 'application/json, text/plain, */*' },
        cache: 'no-store'
      });
    } catch (e) {
      return { ids: [], error: '网络错误' };
    }
    var status = (resp && typeof resp.status === 'number') ? resp.status : 0;
    if (status === 401 || status === 403 || status === 429) return { ids: [], error: 'HTTP ' + status };
    if (resp && resp.ok === false) return { ids: [], error: 'HTTP ' + (status || '?') };
    if (status >= 400) return { ids: [], error: 'HTTP ' + status };
    var text = '';
    try {
      if (resp && typeof resp.text === 'function') text = await resp.text();
      else if (resp && typeof resp.json === 'function') text = JSON.stringify(await resp.json());
    } catch (e2) {
      return { ids: [], error: '读取响应失败' };
    }
    if (text && /^\s*</.test(text)) {
      if (/captcha|recaptcha|hcaptcha|人机验证|验证码|Cloudflare|Just a moment/i.test(text)) return { ids: [], error: '触发验证码/风控' };
      return { ids: [], error: '返回内容不是 JSON' };
    }
    var json = null;
    try { json = JSON.parse(text); } catch (e3) { return { ids: [], error: '响应解析失败' }; }
    if (!json || typeof json !== 'object' || json.error === true || json.error === 'true' || json.error === 1) {
      return { ids: [], error: cleanText((json && json.message) || '接口返回错误') };
    }
    if (!isObj(json.body)) return { ids: [], error: '接口未返回作品列表' };
    return { ids: buildPixivAllIds(json.body), error: '' };
  }

  function stripPixivTitle(raw) {
    var t = cleanText(raw || '');
    t = t.replace(/\s*[-–—|｜]\s*Pixiv.*$/i, '');
    t = t.replace(/の作品一覧.*$/i, '').replace(/のイラスト.*$/i, '').replace(/の小説.*$/i, '');
    t = t.replace(/\s*\(@[^)]+\)\s*/g, ' ').trim();
    return t;
  }

  function extractPixivProfile(doc, uid) {
    var avatar = '';
    var av = doc.querySelector ? doc.querySelector('img[src*="i.pximg.net/user-profile"], img[src*="user-profile"]') : null;
    if (av) avatar = normalizeUrl(av.currentSrc || av.getAttribute('src') || av.src || '', 'https://www.pixiv.net/');
    if (!avatar && doc.querySelector) {
      var ogi = doc.querySelector('meta[property="og:image"]');
      if (ogi) avatar = normalizeUrl(ogi.getAttribute('content') || '', 'https://www.pixiv.net/');
    }
    var name = '';
    var nameEl = doc.querySelector ? doc.querySelector('[data-testid="user-name"], h1.user-name, .user-name') : null;
    if (nameEl) name = stripPixivTitle(nameEl.innerText || nameEl.textContent || '');
    if (!name && doc.querySelector) {
      var ogt = doc.querySelector('meta[property="og:title"]');
      if (ogt) name = stripPixivTitle(ogt.getAttribute('content') || '');
    }
    if (!name) name = stripPixivTitle(doc.title || '');
    var bio = '';
    var bioEl = doc.querySelector ? doc.querySelector('[data-testid="user-description"]') : null;
    if (bioEl) bio = cleanText(bioEl.innerText || bioEl.textContent || '');
    if (!bio && doc.querySelector) {
      var md = doc.querySelector('meta[name="description"]');
      if (md) {
        var c = cleanText(md.getAttribute('content') || '');
        if (c && !/pixiv is|pixivは|イラストコミュニケーション|pixiv公式/i.test(c)) bio = c;
      }
    }
    return { id: String(uid || ''), name: name, bio: bio, avatar: avatar };
  }

  // 把 /ajax/illust/<id> body（+ 可选的 /pages body 数组）展开为 works。
  // 多页：key=pixiv_<id>_p<idx>，work_id=key；单图：work_id=<id>，key=pixiv_<id>。
  // R18 信息保留在 xRestrict / rating / tags 中，不在采集层过滤。
  function buildPixivWorks(body, pages, fallbackId, ctx) {
    ctx = ctx || {};
    body = body || {};
    var id = String(body.illustId != null ? body.illustId : (body.id != null ? body.id : fallbackId));
    var urls = body.urls || {};
    var original = urls.original || urls.regular || '';
    var regular = urls.regular || original;
    var title = cleanText(body.title) || ('Pixiv 作品 ' + id);
    var author = cleanText(body.userName) || cleanText(ctx.authorName) || ('Pixiv 用户 ' + (body.userId != null ? body.userId : (ctx.uid || '')));
    var tagList = [];
    if (body.tags && Array.isArray(body.tags.tags)) {
      for (var i = 0; i < body.tags.tags.length; i++) {
        var tg = body.tags.tags[i];
        var s = cleanText(tg && typeof tg === 'object' ? (tg.tag || '') : tg);
        if (s) tagList.push(s);
      }
    } else if (Array.isArray(body.tags)) {
      for (var j = 0; j < body.tags.length; j++) {
        var s2 = cleanText(body.tags[j] && typeof body.tags[j] === 'object' ? (body.tags[j].tag || '') : body.tags[j]);
        if (s2) tagList.push(s2);
      }
    }
    var xRestrict = toInt(body.xRestrict, 0);
    var rating = xRestrict >= 2 ? 'explicit' : (xRestrict === 1 ? 'sensitive' : 'safe');
    var createdAt = String(body.createDate || body.create_date || '');
    var pageCount = Math.max(1, toInt(body.pageCount, 1));
    var likes = toInt(body.likeCount, 0);
    var bookmarks = toInt(body.bookmarkCount, 0);
    var views = toInt(body.viewCount, 0);
    var width = toInt(body.width, 0);
    var height = toInt(body.height, 0);
    var desc = cleanText(body.description || '');
    var base = {
      title: title,
      url: 'https://www.pixiv.net/artworks/' + id,
      source: 'pixiv',
      author: author,
      tags: tagList,
      created_at: createdAt,
      create_date: createdAt,
      xRestrict: xRestrict,
      rating: rating,
      likes: likes,
      bookmarks: bookmarks,
      views: views,
      media_type: 'image'
    };
    if (desc) base.description = desc;
    var usePages = Array.isArray(pages) && pages.length > 1;
    var count = usePages ? pages.length : 1;
    var works = [];
    if (usePages) {
      for (var p = 0; p < count; p++) {
        var pu = (pages[p] && pages[p].urls) || {};
        var pOrig = pu.original || original;
        var pReg = pu.regular || regular || pOrig;
        var key = 'pixiv_' + id + '_p' + p;
        works.push(Object.assign({}, base, {
          id: key,
          work_id: key,
          key: key,
          image_url: pOrig,
          thumb_url: pReg,
          original_url: pOrig,
          width: toInt(pu.width, width),
          height: toInt(pu.height, height),
          page_count: pageCount,
          album_id: id,
          album_index: p,
          album_count: count,
          is_album: true,
          media_index: p + 1
        }));
      }
    } else {
      var key1 = 'pixiv_' + id;
      works.push(Object.assign({}, base, {
        id: id,
        work_id: id,
        key: key1,
        image_url: original,
        thumb_url: regular || original,
        original_url: original,
        width: width,
        height: height,
        page_count: pageCount,
        album_id: id,
        album_index: 0,
        album_count: pageCount,
        is_album: pageCount > 1,
        media_index: 1
      }));
    }
    return works;
  }

  function pixivErrorText(info) {
    if (!info) return 'Pixiv 请求失败';
    if (info.stop === 401) return 'Pixiv 返回 HTTP 401（登录已失效），已停止后续请求，请先在 Chrome 重新登录 pixiv.net';
    if (info.stop === 403) return 'Pixiv 返回 HTTP 403（访问受限），已停止后续请求，请确认 Chrome 已登录且可访问该用户主页';
    if (info.stop === 429) return 'Pixiv 返回 HTTP 429（访问频率受限），已停止后续请求，请稍后重试';
    if (info.captcha) return 'Pixiv 触发验证码/人机验证，已停止后续请求，请在 Chrome 打开 pixiv.net 完成验证后重试';
    if (info.networkError) return 'Pixiv 详情请求失败（' + info.networkError + '），已停止后续请求';
    if (info.bad) return 'Pixiv 返回了异常页面（HTTP ' + (info.status || '?') + '，可能触发风控），已停止后续请求';
    return 'Pixiv 请求被中止';
  }

  async function collectPixiv(job, opts) {
    var uid = resolvePixivUid(job);
    if (!uid) throw new Error('Pixiv 采集目标缺少有效的数字 uid。');
    var mode = (job && job.mode === 'crawl') ? 'crawl' : 'preview';
    var limit = resolveLimit(job && job.limit, mode, 120);
    var t = resolveTiming(opts);
    var doc = t.doc;
    if (!doc) throw new Error('页面尚未就绪，无法采集 Pixiv 内容。');
    var startedAt = t.now();
    var budgetMs = (t.budgetMs != null) ? t.budgetMs : (mode === 'crawl' ? CRAWL_TIME_BUDGET_MS : PREVIEW_TIME_BUDGET_MS);
    var loginErr = '请确认 Chrome 已登录 pixiv.net 且可打开用户 ' + uid + ' 的作品页';
    // 增量更新：since 为 UTC "YYYY-MM-DD HH:MM:SS"（旧作品最新日期）；Pixiv 作品页按新→旧排列，
    // 命中早于 since 的作品即可停止继续读取详情/分页，既省时间也避免更新时重复请求旧作触发限流。
    var sinceMs = NaN;
    if (mode === 'crawl' && job && job.since) {
      var sm = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$/.exec(String(job.since).trim());
      if (sm) sinceMs = Date.UTC(+sm[1], +sm[2] - 1, +sm[3], +sm[4], +sm[5], +sm[6]);
    }
    // 增量：后端传入旧作品的基础作品 ID（Pixiv 账号内唯一），全量列表里跳过它们。
    var knownIds = {}, knownCount = 0;
    if (mode === 'crawl' && job && Array.isArray(job.known_ids)) {
      for (var ki = 0; ki < job.known_ids.length; ki++) {
        var kv = String(job.known_ids[ki] || '').trim();
        if (/^\d+$/.test(kv) && !knownIds[kv]) { knownIds[kv] = true; knownCount++; }
      }
    }

    // 1) 等作品链接或头像出现；登录墙/验证码提前失败
    var attempts = Math.max(1, Math.ceil(t.waitTimeoutMs / POLL_STEP_MS));
    var ready = false;
    for (var a = 0; a < attempts; a++) {
      if (extractPixivIds(doc).length > 0 || pixivProfileReady(doc)) { ready = true; break; }
      if (pixivCaptcha(doc)) throw new Error('Pixiv 触发验证码/风控，请在 Chrome 中打开 pixiv.net 完成验证后重试');
      if (pixivLoginWall(doc)) throw new Error(loginErr);
      if (a < attempts - 1) await t.sleep(POLL_STEP_MS);
    }
    if (!ready) {
      if (pixivCaptcha(doc)) throw new Error('Pixiv 触发验证码/风控，请在 Chrome 中打开 pixiv.net 完成验证后重试');
      throw new Error(loginErr);
    }

    // 2) 作品 ID：全量抓取优先同源 profile/all（含第 2 页及更早全部作品）；
    //    接口不可用时回退 DOM 滚动（只覆盖当前已加载页，会标记 partial）。
    var profile = extractPixivProfile(doc, uid);
    var ids = [];
    var usedAllApi = false;
    var apiAllCount = 0;
    var apiNote = '';
    if (mode === 'crawl') {
      var allInfo = await fetchPixivAllIds(t, uid);
      if (allInfo.ids && allInfo.ids.length) {
        usedAllApi = true;
        apiAllCount = allInfo.ids.length;
        var allIds = allInfo.ids;
        if (knownCount) {
          for (var ai = 0; ai < allIds.length; ai++) {
            if (!knownIds[allIds[ai]]) ids.push(allIds[ai]);
          }
          apiNote = 'Pixiv 全量作品 ' + apiAllCount + ' 件，其中未收录 ' + ids.length + ' 件';
        } else {
          ids = allIds.slice();
          apiNote = 'Pixiv 全量作品 ' + apiAllCount + ' 件';
        }
        if (ids.length > limit) ids = ids.slice(0, limit);
        if (ids.length > 0) await t.sleep(RATE_SLEEP_MS);
      } else {
        apiNote = 'Pixiv 全量列表接口不可用（' + (allInfo.error || '无数据') + '），回退页面滚动';
      }
    }
    var rounds = 0, stale = 0, scrollTruncated = false, scrollReason = '';
    if (!usedAllApi) {
      var pagerDetected = mode === 'crawl' && pixivHasPagination(doc);
      ids = extractPixivIds(doc);
      while (ids.length < limit) {
        if (rounds >= t.maxRounds) {
          scrollTruncated = true;
          scrollReason = '达到最大滚动次数';
          break;
        }
        if (t.now() - startedAt > budgetMs) {
          scrollTruncated = true;
          scrollReason = '达到采集时间上限';
          break;
        }
        rounds++;
        var beforeHeight = pageScrollHeight(doc, t.win);
        scrollPageStep(doc, t.win, false);
        await t.sleep(t.scrollMs);
        var nextIds = extractPixivIds(doc);
        var addedIds = 0;
        for (var n = 0; n < nextIds.length; n++) {
          if (ids.indexOf(nextIds[n]) === -1) { ids.push(nextIds[n]); addedIds++; }
        }
        if (addedIds > 0) { stale = 0; continue; }
        stale++;
        if (stale >= t.staleRounds) {
          var bottom = isAtBottom(doc, t.win, false);
          var grew = pageScrollHeight(doc, t.win) > beforeHeight + 8;
          if (!bottom || grew) {
            scrollTruncated = true;
            scrollReason = '页面停止加载';
          }
          break;
        }
      }
      if (ids.length > limit) ids = ids.slice(0, limit);
      if (knownCount) {
        var filteredIds = [];
        for (var fi = 0; fi < ids.length; fi++) {
          if (!knownIds[ids[fi]]) filteredIds.push(ids[fi]);
        }
        ids = filteredIds;
      }
      if (mode === 'crawl' && pagerDetected && !scrollTruncated) {
        scrollTruncated = true;
        scrollReason = '页面有多页作品但全量列表接口不可用，滚动仅拿到当前页';
      }
    } else if (apiAllCount > limit) {
      scrollTruncated = true;
      scrollReason = '达到本次作品数上限 ' + limit;
    }

    // 3) 串行获取详情（每次请求间 sleep 380ms，绝不再并发）
    var works = [];
    var errors = [];
    var requestCount = 0;
    var partial = scrollTruncated;
    var rateStop = false;
    var budgetHit = false;
    var incrementalStop = false;

    async function requestJson(url) {
      if (requestCount > 0) await t.sleep(RATE_SLEEP_MS);
      requestCount++;
      var resp;
      try {
        resp = await pageFetch(t, url, {
          credentials: 'include',
          headers: { Accept: 'application/json, text/plain, */*' },
          cache: 'no-store'
        });
      } catch (e) {
        return { networkError: String((e && e.message) || e || '网络错误') };
      }
      var status = (resp && typeof resp.status === 'number') ? resp.status : 0;
      if (status === 401 || status === 403 || status === 429) return { stop: status };
      if (status >= 400) return { bad: true, status: status };
      var text = '';
      var json = null;
      try {
        if (resp && typeof resp.text === 'function') text = await resp.text();
        else if (resp && typeof resp.json === 'function') { json = await resp.json(); text = JSON.stringify(json); }
      } catch (e2) {
        return { bad: true, status: status };
      }
      if (resp && resp.ok === false) return { bad: true, status: status };
      if (text && /^\s*</.test(text)) {
        if (/captcha|recaptcha|hcaptcha|人机验证|验证码|Cloudflare|Just a moment|challenges\.cloudflare/i.test(text)) return { captcha: true, status: status };
        return { bad: true, status: status };
      }
      if (json == null) {
        try { json = JSON.parse(text); } catch (e3) { return { bad: true, status: status }; }
      }
      if (!json || typeof json !== 'object') return { bad: true, status: status };
      if (json.error === true || json.error === 'true' || json.error === 1) {
        return { apiError: cleanText(json.message || '接口返回错误'), status: status };
      }
      if (json.body == null) return { apiError: cleanText(json.message || '接口未返回数据'), status: status };
      return { json: json, status: status };
    }

    function stopWith(info) {
      rateStop = true;
      partial = true;
      errors.push(pixivErrorText(info));
    }

    for (var idx = 0; idx < ids.length; idx++) {
      if (works.length >= limit) break;
      if (t.now() - startedAt > budgetMs) { budgetHit = true; partial = true; break; }
      var id = ids[idx];
      var detail = await requestJson('/ajax/illust/' + encodeURIComponent(id) + '?lang=zh');
      if (detail.stop !== undefined) { stopWith(detail); break; }
      if (detail.captcha || detail.bad || detail.networkError) { stopWith(detail); break; }
      if (detail.apiError) {
        errors.push('作品 ' + id + ' 详情不可用：' + detail.apiError);
        partial = true;
        continue;
      }
      var body = detail.json.body;
      if (!isObj(body)) {
        errors.push('作品 ' + id + ' 详情为空');
        partial = true;
        continue;
      }
      if (isFinite(sinceMs) && !(usedAllApi && knownCount > 0)) {
        var createdRaw = String(body.createDate || body.create_date || '');
        var createdMs = createdRaw ? Date.parse(createdRaw) : NaN;
        if (isFinite(createdMs) && createdMs < sinceMs) {
          incrementalStop = true;
          break;
        }
      }
      var pageCount = Math.max(1, toInt(body.pageCount, 1));
      var pages = null;
      var budgetBreak = false;
      if (pageCount > 1) {
        if (t.now() - startedAt > budgetMs) {
          budgetHit = true;
          partial = true;
          errors.push('作品 ' + id + ' 分页未获取（达到采集时间上限），仅返回首图');
          budgetBreak = true;
        } else {
          var pg = await requestJson('/ajax/illust/' + encodeURIComponent(id) + '/pages?lang=zh');
          if (pg.stop !== undefined) { stopWith(pg); break; }
          if (pg.captcha || pg.bad || pg.networkError) { stopWith(pg); break; }
          if (pg.apiError) {
            errors.push('作品 ' + id + ' 分页不可用：' + pg.apiError + '（仅返回首图）');
            partial = true;
          } else if (Array.isArray(pg.json.body) && pg.json.body.length > 1) {
            pages = pg.json.body;
          } else if (Array.isArray(pg.json.body) && pg.json.body.length === 1) {
            pages = null; // 实际只有一页，按单图返回
          } else {
            errors.push('作品 ' + id + ' 分页数据为空（仅返回首图）');
            partial = true;
          }
        }
      }
      var built = buildPixivWorks(body, pages, id, { authorName: profile.name, uid: uid });
      var remaining = limit - works.length;
      if (built.length > remaining) built = built.slice(0, remaining);
      for (var b = 0; b < built.length; b++) works.push(built[b]);
      if (budgetBreak) break;
    }

    if (works.length === 0 && usedAllApi && knownCount > 0 && errors.length === 0) {
      // 全量列表已核对且没有未收录作品：属于「增量无新作」，不是抓取失败。
      incrementalStop = true;
    }
    if (works.length === 0) {
      if (errors.length > 0 && !incrementalStop) throw new Error(errors.join('；'));
      if (budgetHit) throw new Error('Pixiv 采集超时（' + Math.round(budgetMs / 1000) + ' 秒内未能采集到作品），请稍后重试。');
      if (incrementalStop) {
        return {
          platform: 'pixiv',
          user: {
            id: uid, uid: uid, name: profile.name || ('Pixiv 用户 ' + uid), handle: '',
            bio: profile.bio || '', avatar: profile.avatar || '',
            profile_url: 'https://www.pixiv.net/users/' + uid,
            stats: { followers: 0, following: 0, likes_collects: 0, posted: 0 }
          },
          works: [],
          partial: partial,
          errors: [],
          note: usedAllApi
            ? '增量更新：未发现未收录的新作品（已核对全部 ' + apiAllCount + ' 件）'
            : ('增量更新：未发现晚于 ' + String(job.since) + ' 的新作品')
        };
      }
      return {
        platform: 'pixiv',
        user: {
          id: uid, uid: uid, name: profile.name || ('Pixiv 用户 ' + uid), handle: '',
          bio: profile.bio || '', avatar: profile.avatar || '',
          profile_url: 'https://www.pixiv.net/users/' + uid,
          stats: { followers: 0, following: 0, likes_collects: 0, posted: 0 }
        },
        works: [],
        partial: partial,
        errors: errors,
        note: '来自 Chrome 登录态页面采集（低频）；该用户作品页暂未发现公开作品'
      };
    }

    var note = '来自 Chrome 登录态页面采集（低频）';
    if (apiNote) note += '；' + apiNote;
    if (incrementalStop) note += '；增量更新：已到上次更新日期，停止继续读取旧作';
    if (partial) {
      if (budgetHit || rateStop) note += '；因限速仅采集前 ' + works.length + ' 件';
      else if (scrollTruncated) note += '；' + (scrollReason || '页面未完全加载') + '，仅采集前 ' + works.length + ' 件';
      else note += '；部分作品详情不可用，仅采集前 ' + works.length + ' 件';
    }
    return {
      platform: 'pixiv',
      user: {
        id: uid, uid: uid, name: profile.name || ('Pixiv 用户 ' + uid), handle: '',
        bio: profile.bio || '', avatar: profile.avatar || '',
        profile_url: 'https://www.pixiv.net/users/' + uid,
        stats: { followers: 0, following: 0, likes_collects: 0, posted: 0 }
      },
      works: works,
      partial: partial,
      errors: errors,
      note: note
    };
  }

  // ---------------------------------------------------------------------------
  // 其他站点：仅通用封面兜底（不滚动、不抓列表）；小红书不抓作品。
  // ---------------------------------------------------------------------------
  async function collectGeneric(job, opts) {
    var platform = String((job && job.platform) || '').toLowerCase();
    var t = resolveTiming(opts);
    var doc = t.doc;
    if (!doc) throw new Error('页面尚未就绪。');
    var attempts = Math.max(1, Math.ceil(t.waitTimeoutMs / POLL_STEP_MS));
    for (var i = 0; i < attempts; i++) {
      if (doc.querySelector('meta[property="og:image"], meta[name="twitter:image"], img')) break;
      if (i < attempts - 1) await t.sleep(POLL_STEP_MS);
    }
    var target = (job && job.target) || {};
    var profileUrl = String(target.profile_url || '');
    var meta = doc.querySelector('meta[property="og:image"]') || doc.querySelector('meta[name="twitter:image"]');
    var img = meta ? (meta.getAttribute('content') || '') : '';
    if (!img) {
      var im = doc.querySelector('article img, main img, img');
      if (im) img = im.currentSrc || im.getAttribute('src') || im.src || '';
    }
    img = normalizeUrl(img, profileUrl || ((typeof location !== 'undefined' && location.href) || ''));
    var titleMeta = doc.querySelector('meta[property="og:title"], meta[name="twitter:title"]');
    var title = cleanText(titleMeta ? titleMeta.getAttribute('content') : (doc.title || ''));
    var siteMeta = doc.querySelector('meta[property="og:site_name"]');
    var author = cleanText(siteMeta ? siteMeta.getAttribute('content') : '') || platform;
    var works = [];
    var errors = [];
    if (img) {
      var id = String(target.id || '0');
      var key = platform + '_' + id + '_1';
      works.push({
        id: key, work_id: key, key: key,
        title: title || (platform + ' 作品 ' + id),
        url: profileUrl || '', source: platform,
        image_url: img, thumb_url: img, original_url: img,
        width: 0, height: 0, author: author, tags: [], media_type: 'image'
      });
    } else {
      errors.push('未在页面中找到可采集的图片');
    }
    return {
      platform: platform,
      user: {
        id: String(target.id || ''), name: author, handle: '', bio: '', avatar: '',
        profile_url: profileUrl,
        stats: { followers: 0, following: 0, likes_collects: 0, posted: 0 }
      },
      works: works,
      partial: false,
      errors: errors,
      note: '来自 Chrome 登录态页面采集（通用封面）'
    };
  }

  // ---------------------------------------------------------------------------
  // 任务入口 + 消息监听
  // ---------------------------------------------------------------------------
  async function runJob(job, opts) {
    if (!job || typeof job !== 'object') throw new Error('Chrome 采集任务无效（缺少 job）。');
    var platform = String(job.platform || (job.target && job.target.platform) || '').toLowerCase().trim();
    if (!platform) throw new Error('Chrome 采集任务缺少平台。');
    if (platform === 'twitter' || platform === 'x') return collectTwitter(job, opts);
    if (platform === 'pixiv') return collectPixiv(job, opts);
    if (platform === 'xiaohongshu' || platform === 'xhs') {
      throw new Error('小红书暂不支持 Chrome 登录态自动采集作品，请沿用现有采集方式。');
    }
    if (platform === 'bilibili' || platform === 'weibo' || platform === 'artstation' || platform === 'mihuashi' || platform === 'gelbooru') {
      return collectGeneric(job, opts);
    }
    throw new Error('暂不支持通过 Chrome 登录态自动采集该平台（' + platform + '）。');
  }

  function handleRuntimeMessage(message, sender, sendResponse) {
    if (!message || message.type !== 'AC_BROWSER_JOB') return false;
    Promise.resolve()
      .then(function () { return runJob(message.job); })
      .then(function (data) {
        try { sendResponse({ ok: true, data: data, error: '' }); } catch (e) {}
      }, function (err) {
        var msg = '';
        if (err && typeof err === 'object') msg = String(err.message || '');
        else msg = String(err || '');
        if (!msg) msg = 'Chrome 登录态采集失败';
        try { sendResponse({ ok: false, data: null, error: msg }); } catch (e2) {}
      });
    return true;
  }

  try {
    if (typeof chrome !== 'undefined' && chrome && chrome.runtime && chrome.runtime.onMessage &&
        typeof chrome.runtime.onMessage.addListener === 'function') {
      if (!globalThis.__AC_BROWSER_COLLECT_LISTENER__) {
        chrome.runtime.onMessage.addListener(handleRuntimeMessage);
        globalThis.__AC_BROWSER_COLLECT_LISTENER__ = true;
      }
    }
  } catch (e) {}

  globalThis.__ACBrowserCollect = {
    version: VERSION,
    collect: runJob,
    runJob: runJob,
    handleMessage: handleRuntimeMessage,
    handleRuntimeMessage: handleRuntimeMessage,
    buildTwitterUrl: buildTwitterUrl,
    buildPixivUrl: buildPixivUrl,
    toOriginalUrl: toOriginalUrl,
    parseCount: parseCount,
    cleanHandle: cleanXHandle,
    extractTwitterProfile: extractTwitterProfile,
    extractTwitterWorks: extractTwitterWorks,
    findStatusForImage: findStatusForImage,
    twitterDiagnostics: twitterDiagnostics,
    twitterMediaImgSelector: twitterMediaImgSelector,
    pickTwitterMediaSrc: pickTwitterMediaSrc,
    isExcludedTwitterMediaUrl: isExcludedTwitterMediaUrl,
    extractPixivIds: extractPixivIds,
    extractPixivProfile: extractPixivProfile,
    buildPixivWorks: buildPixivWorks,
    resolveLimit: resolveLimit,
    RATE_SLEEP_MS: RATE_SLEEP_MS,
    FETCH_TIMEOUT_MS: FETCH_TIMEOUT_MS,
    PAGE_TIMEOUT_MS: PREVIEW_TIME_BUDGET_MS,
    TIME_BUDGET: { preview: PREVIEW_TIME_BUDGET_MS, crawl: CRAWL_TIME_BUDGET_MS }
  };
})();
