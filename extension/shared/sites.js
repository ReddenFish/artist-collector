/*
 * 画师收集器 · 关注采集插件 —— 站点与页面识别（共享模块）
 *
 * 这个文件同时被三处加载：
 *   1. popup.html（普通 <script>）
 *   2. background.js（importScripts）
 *   3. content/collector.js（由 chrome.scripting 与 collector 一起注入）
 *
 * 约束：不依赖 DOM / chrome API，方便在静态夹具测试和 Node 中直接求值。
 */
(function (root) {
  'use strict';

  const DEFAULT_BASE_URL = 'http://127.0.0.1:8788';

  const PLATFORM_ORDER = [
    'pixiv',
    'twitter',
    'bilibili',
    'xiaohongshu',
    'weibo',
    'artstation',
    'mihuashi'
  ];

  const PLATFORMS = {
    pixiv: {
      key: 'pixiv',
      label: 'Pixiv',
      mode: 'api',
      page_size: 24,
      max_all: 5000,
      following_example: 'https://www.pixiv.net/users/<你的 uid>/following'
    },
    twitter: {
      key: 'twitter',
      label: 'Twitter/X',
      mode: 'dom',
      max_all: 3000,
      following_example: 'https://x.com/<handle>/following'
    },
    bilibili: {
      key: 'bilibili',
      label: 'Bilibili',
      mode: 'api',
      page_size: 20,
      max_all: 5000,
      following_example: 'https://space.bilibili.com/<你的 uid>/relation/follow'
    },
    xiaohongshu: {
      key: 'xiaohongshu',
      label: '小红书',
      mode: 'dom',
      max_all: 2000,
      following_example: '任意小红书页面（先打开「关注」列表浮层）'
    },
    weibo: {
      key: 'weibo',
      label: '微博',
      mode: 'dom',
      max_all: 5000,
      following_example: 'https://weibo.com/<你的 uid>/follow'
    },
    artstation: {
      key: 'artstation',
      label: 'ArtStation',
      mode: 'dom',
      max_all: 5000,
      following_example: 'https://www.artstation.com/<你的用户名>/following'
    },
    mihuashi: {
      key: 'mihuashi',
      label: '米画师',
      mode: 'dom',
      max_all: 5000,
      following_example: '任意米画师页面（先打开关注列表）'
    }
  };

  /* Twitter/X 单段路径中不能当作 handle 的保留词。 */
  const TWITTER_RESERVED = new Set([
    'home', 'explore', 'search', 'notifications', 'i', 'settings', 'messages',
    'compose', 'login', 'logout', 'signup', 'tos', 'privacy', 'bookmarks',
    'lists', 'communities', 'jobs', 'premium', 'verified', 'en', 'intent',
    'share', 'hashtag', 'following', 'followers', 'status', 'twitter', 'x',
    'account', 'help', 'download', 'about', 'careers', 'brand', 'security',
    'developers', 'pricing', 'resources', 'business', 'ads', 'creators',
    'connected', 'session', 'oauth', 'authorize'
  ]);

  /* ArtStation 单段站内路由中不能当作用户名的保留词。 */
  const ARTSTATION_RESERVED = new Set([
    'artstation', 'artwork', 'artworks', 'jobs', 'challenges', 'prints',
    'assets', 'about', 'login', 'signup', 'following', 'followers', 'search',
    'settings', 'projects', 'marketplace', 'studios', 'learn', 'plus',
    'contests', 'blog', 'help', 'terms', 'privacy', 'users', 'collections',
    'series', 'courses', 'pro', 'sale', 'shop', 'magazine', 'news', 'careers',
    'support', 'contact', 'account', 'notifications', 'bookmarks', 'likes',
    'guides', 'tutorials', 'festival', 'schools', 'classrooms', 'stories',
    'briefs', 'business', 'enterprise', 'profile', 'activity', 'messages',
    'new', 'upload', 'api', 'apps', 'community', 'events', 'podcast', 'store'
  ]);

  function normalizeHost(hostname) {
    return String(hostname || '').toLowerCase().replace(/\.$/, '');
  }

  /* hostname → 平台 key；不在七个平台内返回空字符串。 */
  function platformForHost(hostname) {
    const host = normalizeHost(hostname);
    if (!host) return '';
    if (host === 'pixiv.net' || host.endsWith('.pixiv.net')) return 'pixiv';
    if (host === 'x.com' || host.endsWith('.x.com') ||
        host === 'twitter.com' || host.endsWith('.twitter.com')) return 'twitter';
    if (host === 'bilibili.com' || host.endsWith('.bilibili.com')) return 'bilibili';
    if (host === 'xiaohongshu.com' || host.endsWith('.xiaohongshu.com')) return 'xiaohongshu';
    if (host === 'weibo.com' || host.endsWith('.weibo.com') ||
        host === 'weibo.cn' || host.endsWith('.weibo.cn')) return 'weibo';
    if (host === 'artstation.com' || host.endsWith('.artstation.com')) return 'artstation';
    if (host === 'mihuashi.com' || host.endsWith('.mihuashi.com')) return 'mihuashi';
    return '';
  }

  function emptyOwner() {
    return { user_id: '', handle: '', name: '', profile_url: '' };
  }

  function makeOwner(parts) {
    const p = parts || {};
    return {
      user_id: String(p.user_id || ''),
      handle: String(p.handle || ''),
      name: String(p.name || ''),
      profile_url: String(p.profile_url || '')
    };
  }

  function pixelOwner(uid) {
    return makeOwner({
      user_id: uid,
      profile_url: 'https://www.pixiv.net/users/' + uid
    });
  }

  function bilibiliOwner(uid) {
    return makeOwner({
      user_id: uid,
      profile_url: 'https://space.bilibili.com/' + uid
    });
  }

  function twitterOwner(handle) {
    const lower = String(handle || '').toLowerCase();
    return makeOwner({
      handle: lower,
      profile_url: lower ? 'https://x.com/' + lower : ''
    });
  }

  function weiboOwner(uid) {
    return makeOwner({
      user_id: uid || '',
      profile_url: uid ? 'https://weibo.com/u/' + uid : ''
    });
  }

  function xhsOwner(uid) {
    return makeOwner({
      user_id: uid || '',
      profile_url: uid ? 'https://www.xiaohongshu.com/user/profile/' + uid : ''
    });
  }

  function artstationOwner(handle) {
    const lower = String(handle || '').toLowerCase();
    return makeOwner({
      handle: lower,
      profile_url: lower ? 'https://www.artstation.com/' + lower : ''
    });
  }

  function mihuashiOwner(uid) {
    return makeOwner({
      user_id: uid || '',
      profile_url: uid ? 'https://www.mihuashi.com/profiles/' + uid + '?role=painter' : ''
    });
  }

  function unsupportedPage(hint) {
    return {
      supported: false,
      platform: '',
      platform_label: '',
      is_following: false,
      can_collect: false,
      page_kind: 'unsupported',
      status_label: '当前站点暂不支持',
      title: '当前站点暂不支持',
      hint: hint || '请先打开 Pixiv、Twitter/X、Bilibili、小红书、微博、ArtStation 或米画师的关注列表页，再点击插件。',
      owner: emptyOwner(),
      owner_key: '',
      page_url: ''
    };
  }

  /**
   * 识别当前标签页。
   * 返回：
   *   supported / platform / platform_label / is_following / can_collect
   *   page_kind: following | ready | wrong-page | unsupported
   *   title: 用于 popup 的“当前页面”主文案
   *   hint: 页面不可采集时的原因或通用页面采集的使用提示
   *   owner: 规范化的当前主页主人（可缺省为空字段）
   */
  function analyzePage(rawUrl) {
    let url;
    try {
      url = new URL(String(rawUrl || ''));
    } catch (err) {
      return unsupportedPage('没有读到当前网页地址。请先打开支持平台的关注列表页。');
    }
    if (url.protocol !== 'http:' && url.protocol !== 'https:') {
      return unsupportedPage('当前页面不是网页，插件无法读取。请打开支持平台的关注列表页。');
    }

    const host = normalizeHost(url.hostname);
    const platform = platformForHost(host);
    if (!platform) {
      return unsupportedPage('当前站点暂不支持。支持 Pixiv、Twitter/X、Bilibili、小红书、微博、ArtStation、米画师。');
    }

    const meta = PLATFORMS[platform];
    const path = url.pathname || '/';
    let following = false;
    let owner = emptyOwner();
    let hint = '';
    let pageKind = 'wrong-page';

    if (platform === 'pixiv') {
      const m = path.match(/^\/users\/(\d+)\/following\/?$/i);
      if (m) {
        following = true;
        owner = pixelOwner(m[1]);
      } else {
        hint = '请先在 Pixiv 打开「关注列表」页（' + meta.following_example + '），再点击采集。';
      }
    } else if (platform === 'bilibili') {
      const m = host === 'space.bilibili.com' ? path.match(/^\/(\d+)\/relation\/follow\/?$/i) : null;
      if (m) {
        following = true;
        owner = bilibiliOwner(m[1]);
      } else {
        hint = '请在 Bilibili 个人空间打开「关注」列表页（' + meta.following_example + '），再点击采集。';
      }
    } else if (platform === 'twitter') {
      // 关注页路径：/<handle>/following 或登录态下的 /following（两者都识别）；
      // 路径中的保留字（home、explore、i、settings 等）不能当作用户名。
      const m = path.match(/^\/(?:([A-Za-z0-9_]{1,15})\/)?following\/?$/i);
      if (m && (!m[1] || !TWITTER_RESERVED.has(m[1].toLowerCase()))) {
        following = true;
        owner = m[1] ? twitterOwner(m[1]) : emptyOwner();
      } else {
        hint = '请先打开 X / Twitter 的「正在关注」列表页（' + meta.following_example + '），再点击采集。';
      }
    } else if (platform === 'xiaohongshu') {
      const m = path.match(/^\/user\/profile\/([A-Za-z0-9_-]+)\/?$/);
      if (m) owner = xhsOwner(m[1]);
      // 小红书任意页面都可尝试采集，但只读取当前已加载的用户卡片。
      return {
        supported: true,
        platform: platform,
        platform_label: meta.label,
        is_following: false,
        can_collect: true,
        page_kind: 'ready',
        status_label: '当前已加载用户可采集',
        title: meta.label + ' · 当前已加载用户',
        hint: '请先在小红书页面点开「关注」列表浮层，等用户卡片加载后再点采集；本页只读取当前已加载的用户（不会自动打开关注列表）。',
        owner: owner,
        owner_key: owner.user_id || '',
        page_url: url.href
      };
    } else if (platform === 'weibo') {
      const isFollowPath = /\/follow(?:ing)?(?:\/|$)/i.test(path);
      if (isFollowPath) {
        following = true;
        const m = path.match(/^\/(?:u\/|n\/)?([^/]+)\/(?:follow|following)\/?$/i);
        let uid = '';
        if (m && /^\d+$/.test(m[1])) uid = m[1];
        owner = weiboOwner(uid);
      } else {
        hint = '请打开微博「关注」列表页（例如 https://weibo.com/<你的 uid>/follow 或 https://weibo.com/u/<你的 uid>/follow），再点击采集。';
      }
    } else if (platform === 'artstation') {
      // ArtStation 历史上关注/连接列表可能位于 /<username>/following、
      // /<username>/connections，或登录态下的 /following、/connections。
      // 只要路径段含 following / connections 就视为可采集的关注/连接列表页。
      const segments = path.split('/').filter(Boolean);
      const lowerSegments = segments.map(function (s) { return s.toLowerCase(); });
      const routeIndex = lowerSegments.findIndex(function (s) {
        return s === 'following' || s === 'connections';
      });
      if (routeIndex !== -1) {
        following = true;
        let username = '';
        if (segments.length >= 2) {
          const first = segments[0];
          if (!ARTSTATION_RESERVED.has(first.toLowerCase()) && /^[A-Za-z0-9_.-]+$/.test(first)) {
            username = first;
          } else if (lowerSegments[0] === 'users' && segments[1] && /^[A-Za-z0-9_.-]+$/.test(segments[1])) {
            username = segments[1];
          }
        }
        owner = artstationOwner(username);
      } else {
        hint = '请打开 ArtStation 的 Following / Connections 页面（例如 ' + meta.following_example + ' 或 /<用户名>/connections），再点击采集。';
      }
    } else if (platform === 'mihuashi') {
      const m = path.match(/^\/profiles\/([A-Za-z0-9_-]+)\/?$/);
      if (m) owner = mihuashiOwner(m[1]);
      return {
        supported: true,
        platform: platform,
        platform_label: meta.label,
        is_following: false,
        can_collect: true,
        page_kind: 'ready',
        status_label: '当前已加载用户可采集',
        title: meta.label + ' · 当前已加载用户',
        hint: '请先在米画师页面打开关注列表，等用户卡片加载后再点采集；本页只读取当前已加载的用户（不会自动打开关注列表）。',
        owner: owner,
        owner_key: owner.user_id || '',
        page_url: url.href
      };
    }

    if (following) {
      return {
        supported: true,
        platform: platform,
        platform_label: meta.label,
        is_following: true,
        can_collect: true,
        page_kind: 'following',
        status_label: '关注列表',
        title: meta.label + ' · 关注列表',
        hint: '已识别关注列表页，可直接点击「获取本页」或「获取全部」。',
        owner: owner,
        owner_key: owner.user_id || owner.handle || '',
        page_url: url.href
      };
    }

    return {
      supported: true,
      platform: platform,
      platform_label: meta.label,
      is_following: false,
      can_collect: false,
      page_kind: 'wrong-page',
      status_label: '请先打开关注列表页',
      title: meta.label + ' · 请先打开关注列表页',
      hint: hint || ('请先打开 ' + meta.label + ' 的关注列表页，再点击采集。'),
      owner: emptyOwner(),
      owner_key: '',
      page_url: url.href
    };
  }

  /**
   * 校验并规范化本地服务地址。
   * 只允许 http://127.0.0.1[:端口] 或 http://localhost[:端口]，不允许附加路径 / 查询 / 账号。
   */
  function normalizeBaseUrl(raw) {
    let text = String(raw == null ? '' : raw).trim();
    if (!text) {
      return { ok: false, error: '请输入本地服务地址，例如 http://127.0.0.1:8788。' };
    }
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = 'http://' + text;
    let url;
    try {
      url = new URL(text);
    } catch (err) {
      return { ok: false, error: '地址格式不正确，请填写例如 http://127.0.0.1:8788。' };
    }
    if (url.protocol !== 'http:') {
      return { ok: false, error: '本地服务地址仅支持 http://127.0.0.1 或 http://localhost。' };
    }
    if (url.username || url.password) {
      return { ok: false, error: '地址中不能包含账号或密码。' };
    }
    const host = url.hostname.toLowerCase();
    if (host !== '127.0.0.1' && host !== 'localhost') {
      return { ok: false, error: '仅允许连接本机地址（127.0.0.1 或 localhost），请勿填写其他主机。' };
    }
    if (url.pathname && url.pathname !== '/') {
      return { ok: false, error: '只填写本机地址和端口即可，不要附加路径。' };
    }
    if (url.search || url.hash) {
      return { ok: false, error: '地址中不要包含 ? 查询参数或 # 片段。' };
    }
    const baseUrl = 'http://' + host + (url.port ? ':' + url.port : '');
    return { ok: true, baseUrl: baseUrl };
  }

  function safeBase(raw) {
    const checked = normalizeBaseUrl(raw);
    return checked.ok ? checked.baseUrl : DEFAULT_BASE_URL;
  }

  function buildFollowingUrl(base) {
    return safeBase(base) + '/#/following';
  }

  function buildCollectUrl(base) {
    return safeBase(base) + '/api/following/collect';
  }

  function buildHealthUrl(base) {
    return safeBase(base) + '/api/health';
  }

  const api = {
    DEFAULT_BASE_URL: DEFAULT_BASE_URL,
    PLATFORM_ORDER: PLATFORM_ORDER,
    PLATFORMS: PLATFORMS,
    TWITTER_RESERVED: TWITTER_RESERVED,
    ARTSTATION_RESERVED: ARTSTATION_RESERVED,
    normalizeHost: normalizeHost,
    platformForHost: platformForHost,
    analyzePage: analyzePage,
    normalizeBaseUrl: normalizeBaseUrl,
    buildFollowingUrl: buildFollowingUrl,
    buildCollectUrl: buildCollectUrl,
    buildHealthUrl: buildHealthUrl
  };

  root.ArtistCollectorSites = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
