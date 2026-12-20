'use strict';

/* 画师收集器 · Chrome 登录态采集桥（task-56）
 *
 * 由 background.js 通过 importScripts 加载。职责：
 *  1. 读取当前 Chrome 登录态 Cookie，随心跳同步给本机后端（只存本机）；
 *  2. 后台轮询 /api/chrome-bridge/poll，领取 X / Pixiv 采集任务；
 *  3. 打开不可见标签页，注入 content/browser_collect.js 执行采集；
 *  4. 回传结果并关闭标签页。
 *
 * 说明：Cookie 仅在「扩展 → 本机 127.0.0.1」之间传递，不写日志、不发往第三方。
 */

const BRIDGE_WORKER = 'chrome-extension';
const BRIDGE_ENABLED_KEY = 'bridgeEnabled';
// 空闲节能：心跳 25 秒一次（< 后端 40 秒在线 TTL），Cookie 只在首次/每 3 分钟/每个任务前读取；
// 轮询从 1.5 秒逐步退避到 8 秒，任务执行期间保持快速轮询。
const BRIDGE_HEARTBEAT_MS = 25000;
const BRIDGE_COOKIE_REFRESH_MS = 180000;
const BRIDGE_POLL_ACTIVE_MS = 700;
const BRIDGE_POLL_IDLE_START_MS = 1500;
const BRIDGE_POLL_IDLE_MAX_MS = 8000;
// 页面加载 + 内容脚本预算必须小于后端超时（preview 90s / crawl 300s）。
// 内容脚本 preview 预算 45s、crawl 预算 240s；外层硬超时 preview 50s / crawl 250s。
const BRIDGE_TAB_TIMEOUT_MS = 28000;
// 外层硬超时：从 tabs.create 开始计时，到点必回传 result 并关闭标签页，
// 防止页面/接口挂起导致后端等待满 90s/300s 仍无结果。内容脚本预算略小于此值。
const BRIDGE_HARD_TIMEOUT_MS = { preview: 50000, crawl: 250000 };
const BRIDGE_API_TIMEOUT_MS = 8000;
const BRIDGE_RESULT_TIMEOUT_MS = 10000;

const BRIDGE_COOKIE_DOMAINS = {
  pixiv: ['pixiv.net'],
  twitter: ['x.com', 'twitter.com'],
  bilibili: ['bilibili.com'],
  weibo: ['weibo.com', 'weibo.cn'],
  xiaohongshu: ['xiaohongshu.com'],
  artstation: ['artstation.com'],
  mihuashi: ['mihuashi.com'],
  gelbooru: ['gelbooru.com'],
};

const bridgeRuntime = {
  started: false,
  enabled: true,
  prefLoaded: false,
  idlePolls: 0,
  lastCookieAt: 0,
  heartbeatTimer: null,
  pollTimer: null,
  polling: false,
  lastHeartbeatAt: 0,
  lastHeartbeatOk: false,
  lastError: '',
  lastJobAt: 0,
  lastJobId: '',
  lastJobPlatform: '',
  lastJobOk: null,
  lastResultText: '',
  cookiePlatforms: [],
  activeTabId: null,
};

function bridgeBaseUrl() {
  try {
    if (typeof baseUrl === 'string' && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(baseUrl)) {
      return baseUrl;
    }
  } catch (err) { /* ignore */ }
  return 'http://127.0.0.1:8788';
}

function bridgeFriendlyError(err, fallback) {
  const raw = err && err.message ? String(err.message) : String(err || '');
  if (/Failed to fetch|NetworkError|Load failed|network error/i.test(raw)) {
    return '无法连接本地服务，请确认画师收集器软件已启动。';
  }
  return raw || fallback || '操作失败';
}

// 本机桥接接口统一带 AbortController 超时：避免后端无响应时心跳/轮询/回传永久挂起。
async function bridgeFetch(url, init, timeoutMs) {
  const ms = Math.max(500, Number(timeoutMs) || BRIDGE_API_TIMEOUT_MS);
  const controller = (typeof AbortController !== 'undefined') ? new AbortController() : null;
  const reqInit = Object.assign({}, init || {});
  if (controller) reqInit.signal = controller.signal;
  let timer = null;
  try {
    return await Promise.race([
      fetch(url, reqInit),
      new Promise(function (_, reject) {
        timer = setTimeout(function () {
          try { if (controller) controller.abort(); } catch (e) { /* ignore */ }
          reject(new Error('本机服务请求超时（' + Math.round(ms / 1000) + ' 秒未响应）'));
        }, ms);
      }),
    ]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function bridgeGetCookies(platform) {
  const domains = BRIDGE_COOKIE_DOMAINS[platform] || [];
  if (!domains.length || !chrome.cookies || !chrome.cookies.getAll) return '';
  const seen = Object.create(null);
  const pairs = [];
  for (const domain of domains) {
    let list = [];
    try {
      list = await chrome.cookies.getAll({ domain: domain });
    } catch (err) {
      continue;
    }
    for (const cookie of list || []) {
      if (!cookie || !cookie.name) continue;
      // 同名 Cookie 只保留第一个域（X 先读 x.com 再读 twitter.com，避免
      // 同一请求里出现两个 auth_token / ct0，导致服务端取到旧值）。
      if (seen[cookie.name]) continue;
      if (cookie.expirationDate && cookie.expirationDate * 1000 < Date.now()) continue;
      const value = String(cookie.value == null ? '' : cookie.value);
      if (/[\u0000-\u001f\u007f]/.test(value) || /[\u0000-\u001f\u007f]/.test(cookie.name)) continue;
      seen[cookie.name] = true;
      pairs.push(cookie.name + '=' + value);
    }
  }
  const joined = pairs.join('; ');
  // 后端单平台 Cookie 上限 60KB；异常大时不发送，避免心跳失败。
  if (!joined || joined.length > 60 * 1024) return '';
  return joined;
}

async function bridgeCollectCookies() {
  const out = {};
  for (const platform of Object.keys(BRIDGE_COOKIE_DOMAINS)) {
    try {
      const cookie = await bridgeGetCookies(platform);
      if (cookie) out[platform] = cookie;
    } catch (err) { /* 单平台忽略 */ }
  }
  return out;
}

async function bridgeHeartbeat(forceCookies) {
  let cookies = null;
  const now = Date.now();
  if (forceCookies || !bridgeRuntime.lastCookieAt || (now - bridgeRuntime.lastCookieAt) > BRIDGE_COOKIE_REFRESH_MS) {
    cookies = {};
    try {
      cookies = await bridgeCollectCookies();
    } catch (err) { /* ignore */ }
    bridgeRuntime.cookiePlatforms = Object.keys(cookies);
    bridgeRuntime.lastCookieAt = now;
  }
  const body = {
    worker_id: BRIDGE_WORKER,
    version: (chrome.runtime.getManifest && chrome.runtime.getManifest().version) || '1.2.0',
  };
  if (cookies !== null) body.cookies = cookies;
  const response = await bridgeFetch(bridgeBaseUrl() + '/api/chrome-bridge/heartbeat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }, BRIDGE_API_TIMEOUT_MS);
  if (!response.ok) throw new Error('heartbeat HTTP ' + response.status);
  const payload = await response.json();
  if (!payload || payload.ok !== true) throw new Error('heartbeat rejected');
  bridgeRuntime.lastHeartbeatAt = Date.now();
  bridgeRuntime.lastHeartbeatOk = true;
  bridgeRuntime.lastError = '';
  return payload;
}

async function bridgeWaitTabComplete(tabId, deadline) {
  while (Date.now() < deadline) {
    let tab = null;
    try {
      tab = await chrome.tabs.get(tabId);
    } catch (err) {
      throw new Error('采集标签页已关闭');
    }
    if (tab && tab.status === 'complete' && tab.url && !/^chrome:\/\/|^edge:\/\/|^about:/.test(tab.url)) {
      return tab;
    }
    await new Promise(function (resolve) { setTimeout(resolve, 350); });
  }
  throw new Error('页面加载超时，请确认 Chrome 已登录对应站点后重试');
}

function bridgeJobMode(job) {
  return (job && job.mode === 'crawl') ? 'crawl' : 'preview';
}

function bridgeTimeoutMessage(mode, hardMs) {
  const sec = Math.round(hardMs / 1000);
  const label = mode === 'crawl' ? '采集' : '预览';
  return 'Chrome 采集超时（' + label + ' ' + sec + ' 秒内未返回结果），已关闭采集标签页，请稍后重试';
}

// options 仅供扩展内部/自动化测试注入更短的 hardTimeoutMs；生产不传，按 preview 50s / crawl 250s。
// 关键保证：
//  1) 不论页面加载、脚本注入、sendMessage 还是内容脚本内 fetch 卡住，到硬 deadline 一定 reject；
//  2) 任何路径（成功/失败/超时）都会在 finally 里移除本次创建的采集标签；
//  3) 不会向用户当前标签页注入脚本（只操作本次 tabs.create 返回的 tabId）。
async function bridgeExecuteJob(job, options) {
  const platform = String((job && job.platform) || (job && job.target && job.target.platform) || '').toLowerCase();
  const target = (job && job.target) || {};
  let url = '';
  if (platform === 'twitter') {
    const handle = String(target.id || '').replace(/^@+/, '').trim();
    if (!/^[A-Za-z0-9_]{1,30}$/.test(handle)) throw new Error('X 目标 handle 无效');
    url = 'https://x.com/' + encodeURIComponent(handle) + '/media';
  } else if (platform === 'pixiv') {
    const uid = String(target.id || '').trim();
    if (!/^\d+$/.test(uid)) throw new Error('Pixiv 目标 uid 无效');
    url = 'https://www.pixiv.net/users/' + encodeURIComponent(uid) + '/artworks';
    if (job.include_r18 !== false) url += '?r18=1';
  } else {
    throw new Error('当前 Chrome 登录态采集仅支持 X (Twitter) 与 Pixiv；其他平台使用 Chrome 同步的登录 Cookie 直连。');
  }

  const mode = bridgeJobMode(job);
  const hardMs = (options && Number(options.hardTimeoutMs) > 0)
    ? Number(options.hardTimeoutMs)
    : (BRIDGE_HARD_TIMEOUT_MS[mode] || BRIDGE_HARD_TIMEOUT_MS.preview);
  const startedAt = Date.now();
  const hardDeadline = startedAt + hardMs;
  const timeoutMessage = bridgeTimeoutMessage(mode, hardMs);
  const state = { tabId: null };

  function removeTab() {
    const id = state.tabId;
    state.tabId = null;
    if (id == null) return Promise.resolve();
    try {
      return Promise.resolve(chrome.tabs.remove(id)).catch(function () { /* 标签已关闭 */ });
    } catch (err) {
      return Promise.resolve();
    }
  }

  async function runInner() {
    try {
      const tab = await chrome.tabs.create({ url: url, active: false });
      const tabId = tab && tab.id;
      if (tabId == null) throw new Error('无法打开采集标签页');
      state.tabId = tabId;
      bridgeRuntime.activeTabId = tabId;
      // 标签加载最多等 28s，同时为后续内容采集保留时间。
      const loadDeadline = Math.min(Date.now() + BRIDGE_TAB_TIMEOUT_MS, hardDeadline - 1000);
      if (loadDeadline <= Date.now()) throw new Error(timeoutMessage);
      await bridgeWaitTabComplete(tabId, loadDeadline);

      // 等 SPA 内容渲染：由 browser_collect.js 内部等待就绪并处理滚动/接口读取。
      let injected = false;
      let lastInjectError = null;
      for (let attempt = 0; attempt < 4 && !injected; attempt++) {
        if (Date.now() >= hardDeadline) throw new Error(timeoutMessage);
        try {
          await chrome.scripting.executeScript({ target: { tabId: tabId }, files: ['content/browser_collect.js'] });
          injected = true;
        } catch (err) {
          lastInjectError = err;
          const wait = Math.min(500, Math.max(0, hardDeadline - Date.now()));
          if (wait > 0) await new Promise(function (resolve) { setTimeout(resolve, wait); });
        }
      }
      if (!injected) throw new Error('注入采集脚本失败：' + bridgeFriendlyError(lastInjectError, '页面可能禁止脚本注入'));

      let response = null;
      let lastSendError = null;
      for (let attempt = 0; attempt < 8; attempt++) {
        if (Date.now() >= hardDeadline) throw new Error(timeoutMessage);
        try {
          response = await chrome.tabs.sendMessage(tabId, { type: 'AC_BROWSER_JOB', job: job });
          if (response && typeof response === 'object') break;
        } catch (err) {
          lastSendError = err;
        }
        if (response && typeof response === 'object') break;
        if (Date.now() >= hardDeadline) throw new Error(timeoutMessage);
        await new Promise(function (resolve) { setTimeout(resolve, 350); });
      }
      if (!response || typeof response !== 'object') {
        throw new Error('采集脚本未响应：' + bridgeFriendlyError(lastSendError, '请稍后重试'));
      }
      if (response.ok === false) throw new Error(String(response.error || 'Chrome 登录态采集失败'));
      const data = response.data;
      if (!data || typeof data !== 'object') throw new Error('采集脚本未返回有效数据');
      return data;
    } finally {
      await removeTab();
      bridgeRuntime.activeTabId = null;
    }
  }

  let hardTimer = null;
  const hardTimerPromise = new Promise(function (_, reject) {
    hardTimer = setTimeout(function () { reject(new Error(timeoutMessage)); }, hardMs);
  });
  const inner = runInner();
  // 超时后 inner 可能迟到 reject（例如 sendMessage 随后失败）：提前挂 catch，避免未处理异常。
  inner.catch(function () {});
  try {
    return await Promise.race([inner, hardTimerPromise]);
  } finally {
    if (hardTimer) clearTimeout(hardTimer);
    // 硬超时路径下 inner 可能仍挂在 sendMessage 上，这里先移除标签并清空 tabId；
    // inner 迟到的 finally 看到 tabId 已清空，不会重复移除。
    await removeTab();
    bridgeRuntime.activeTabId = null;
  }
}

async function bridgePostResult(job, ok, data, error) {
  const body = {
    id: String((job && job.id) || ''),
    ok: !!ok,
    data: ok ? data : null,
    error: ok ? '' : String(error || 'Chrome 登录态采集失败').slice(0, 500),
  };
  const payload = JSON.stringify(body);
  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt++) {
    let response = null;
    try {
      response = await bridgeFetch(bridgeBaseUrl() + '/api/chrome-bridge/result', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
      }, BRIDGE_RESULT_TIMEOUT_MS);
    } catch (err) {
      lastError = err;
      if (attempt < 2) await new Promise(function (resolve) { setTimeout(resolve, 700 * (attempt + 1)); });
      continue;
    }
    if (response.ok) return;
    lastError = new Error('result HTTP ' + response.status);
    // 413 表示后端请求体上限太小，重试也不会成功；5xx/408/429 才重试。
    if (response.status === 413 || response.status === 400 || response.status < 500 && response.status !== 408 && response.status !== 429) {
      break;
    }
    if (attempt < 2) await new Promise(function (resolve) { setTimeout(resolve, 700 * (attempt + 1)); });
  }
  throw lastError || new Error('result HTTP 回传失败');
}

async function bridgeRunOneJob(job) {
  bridgeRuntime.lastJobAt = Date.now();
  bridgeRuntime.lastJobId = String(job.id || '');
  bridgeRuntime.lastJobPlatform = String(job.platform || '');
  // 任务开始前刷新一次 Cookie 心跳，确保后端下载受限图片时用的是当前登录态。
  try { await bridgeHeartbeat(true); } catch (err) { /* 不阻塞任务 */ }
  let ok = false;
  let data = null;
  let error = '';
  try {
    data = await bridgeExecuteJob(job);
    ok = true;
    bridgeRuntime.lastResultText = '完成';
  } catch (err) {
    error = bridgeFriendlyError(err, 'Chrome 登录态采集失败');
    bridgeRuntime.lastResultText = '失败：' + error.slice(0, 160);
  }
  // 回传结果做短退避重试：瞬时网络抖动/本机服务短暂重启时不让后端白等到 TTL 超时。
  // 总耗时上限约 8s+0.5s+8s+1.2s+8s ≈ 26s，仍在后端 preview 90s / crawl 300s 预算内
  // （硬超时 preview 50s / crawl 250s）。
  const retryDelays = [500, 1200];
  let posted = false;
  let lastPostError = null;
  for (let attempt = 0; attempt <= retryDelays.length; attempt++) {
    try {
      await bridgePostResult(job, ok, data, error);
      posted = true;
      break;
    } catch (err) {
      lastPostError = err;
      if (attempt < retryDelays.length) {
        await new Promise(function (resolve) { setTimeout(resolve, retryDelays[attempt]); });
      }
    }
  }
  if (posted) {
    bridgeRuntime.lastJobOk = ok;
    bridgeRuntime.lastResultText = (ok ? '完成' : '失败：' + error.slice(0, 160)) + '（已回传）';
  } else {
    bridgeRuntime.lastJobOk = false;
    bridgeRuntime.lastError = '回传结果失败：' + bridgeFriendlyError(lastPostError, '');
    bridgeRuntime.lastResultText = '结果回传失败（已重试 ' + retryDelays.length + ' 次）：' + error.slice(0, 120);
  }
}

async function bridgePollOnce() {
  if (bridgeRuntime.polling || !bridgeRuntime.started || !bridgeRuntime.enabled) return;
  bridgeRuntime.polling = true;
  let hadJob = false;
  let pollOk = true;
  try {
    const response = await bridgeFetch(bridgeBaseUrl() + '/api/chrome-bridge/poll?worker_id=' + encodeURIComponent(BRIDGE_WORKER), {}, BRIDGE_API_TIMEOUT_MS);
    if (!response.ok) throw new Error('poll HTTP ' + response.status);
    const payload = await response.json();
    if (payload && payload.ok && payload.job) {
      hadJob = true;
      await bridgeRunOneJob(payload.job);
    }
  } catch (err) {
    pollOk = false;
    bridgeRuntime.lastError = bridgeFriendlyError(err, '轮询本地服务失败');
  } finally {
    bridgeRuntime.polling = false;
    if (bridgeRuntime.started && bridgeRuntime.enabled) {
      if (hadJob) {
        bridgeRuntime.idlePolls = 0;
      } else {
        bridgeRuntime.idlePolls = Math.min(5, bridgeRuntime.idlePolls + 1);
      }
      let delay;
      if (hadJob) {
        delay = BRIDGE_POLL_ACTIVE_MS;
      } else {
        const step = Math.max(0, bridgeRuntime.idlePolls - 1);
        delay = Math.min(BRIDGE_POLL_IDLE_MAX_MS, BRIDGE_POLL_IDLE_START_MS * Math.pow(2, Math.min(step, 3)));
      }
      if (!pollOk) delay = Math.max(delay, 3000);
      clearTimeout(bridgeRuntime.pollTimer);
      bridgeRuntime.pollTimer = setTimeout(function () { bridgePollOnce(); }, delay);
    }
  }
}

function bridgeLoadPref() {
  if (bridgeRuntime.prefLoaded) return Promise.resolve(bridgeRuntime.enabled);
  if (!bridgeRuntime.prefPromise) {
    bridgeRuntime.prefPromise = new Promise(function (resolve) {
      let settled = false;
      function finish(value) {
        if (settled) return;
        settled = true;
        bridgeRuntime.prefLoaded = true;
        bridgeRuntime.enabled = (value !== false);
        resolve(bridgeRuntime.enabled);
      }
      try {
        if (chrome.storage && chrome.storage.local && chrome.storage.local.get) {
          chrome.storage.local.get([BRIDGE_ENABLED_KEY], function (res) {
            const err = chrome.runtime && chrome.runtime.lastError;
            finish(err ? true : (res ? res[BRIDGE_ENABLED_KEY] : undefined));
          });
          setTimeout(function () { finish(true); }, 1200);
        } else {
          finish(true);
        }
      } catch (err) {
        finish(true);
      }
    });
  }
  return bridgeRuntime.prefPromise;
}

function bridgeClearTimers() {
  if (bridgeRuntime.heartbeatTimer) clearInterval(bridgeRuntime.heartbeatTimer);
  if (bridgeRuntime.pollTimer) clearTimeout(bridgeRuntime.pollTimer);
  bridgeRuntime.heartbeatTimer = null;
  bridgeRuntime.pollTimer = null;
}

function bridgeStop() {
  bridgeRuntime.started = false;
  bridgeRuntime.idlePolls = 0;
  bridgeClearTimers();
  try { chrome.alarms.clear('ac-bridge-keepalive'); } catch (err) { /* ignore */ }
  bridgeRuntime.lastHeartbeatOk = false;
  bridgeRuntime.lastError = '';
}

async function bridgeSetEnabled(enabled) {
  const on = !!enabled;
  bridgeRuntime.enabled = on;
  bridgeRuntime.prefLoaded = true;
  bridgeRuntime.prefPromise = Promise.resolve(on);
  try {
    if (chrome.storage && chrome.storage.local && chrome.storage.local.set) {
      chrome.storage.local.set({ bridgeEnabled: on });
    }
  } catch (err) { /* ignore */ }
  if (!on) {
    bridgeStop();
    return false;
  }
  ensureBridge();
  return true;
}

async function bridgeStart() {
  await bridgeLoadPref();
  if (!bridgeRuntime.enabled || bridgeRuntime.started) return;
  bridgeRuntime.started = true;
  bridgeRuntime.idlePolls = 0;
  try {
    await bridgeHeartbeat(true);
  } catch (err) {
    bridgeRuntime.lastHeartbeatOk = false;
    bridgeRuntime.lastError = bridgeFriendlyError(err, '连接本地服务失败');
  }
  clearInterval(bridgeRuntime.heartbeatTimer);
  bridgeRuntime.heartbeatTimer = setInterval(function () {
    bridgeHeartbeat().catch(function (err) {
      bridgeRuntime.lastHeartbeatOk = false;
      bridgeRuntime.lastError = bridgeFriendlyError(err, '心跳失败');
    });
  }, BRIDGE_HEARTBEAT_MS);
  bridgePollOnce();
}

function ensureBridge() {
  bridgeLoadPref().then(function (enabled) {
    if (!enabled) return;
    bridgeStart().catch(function () {});
    try {
      chrome.alarms.create('ac-bridge-keepalive', { periodInMinutes: 0.5 });
    } catch (err) { /* alarms 不可用时依赖当前 SW 生命周期 */ }
  }).catch(function () {});
}

async function bridgeNudge(forceCookies) {
  const enabled = await bridgeLoadPref();
  if (!enabled) return;
  bridgeRuntime.idlePolls = 0;
  if (!bridgeRuntime.started) {
    ensureBridge();
    return;
  }
  try {
    await bridgeHeartbeat(!!forceCookies);
  } catch (err) {
    bridgeRuntime.lastHeartbeatOk = false;
    bridgeRuntime.lastError = bridgeFriendlyError(err, '心跳失败');
  }
  if (bridgeRuntime.started && bridgeRuntime.enabled) {
    clearTimeout(bridgeRuntime.pollTimer);
    bridgeRuntime.pollTimer = setTimeout(function () { bridgePollOnce(); }, 80);
  }
}

async function bridgeStatusForPopup() {
  const enabled = await bridgeLoadPref();
  if (!enabled) {
    return {
      ok: true,
      enabled: false,
      connected: false,
      server: null,
      extension: {
        enabled: false,
        base_url: bridgeBaseUrl(),
        heartbeat_ok: false,
        heartbeat_at: bridgeRuntime.lastHeartbeatAt,
        last_error: '',
        last_job_platform: bridgeRuntime.lastJobPlatform,
        last_job_at: bridgeRuntime.lastJobAt,
        last_result: bridgeRuntime.lastResultText,
        heartbeat_interval_ms: BRIDGE_HEARTBEAT_MS,
        idle_poll_max_ms: BRIDGE_POLL_IDLE_MAX_MS,
        cookie_refresh_ms: BRIDGE_COOKIE_REFRESH_MS,
      },
    };
  }
  ensureBridge();
  let server = null;
  try {
    const response = await bridgeFetch(bridgeBaseUrl() + '/api/chrome-bridge/status', {}, 4000);
    if (response.ok) server = await response.json();
  } catch (err) { /* 本地服务未启动 */ }
  const serverConnected = !!(server && server.connected);
  return {
    ok: true,
    enabled: enabled,
    connected: enabled && serverConnected,
    server: server || null,
    extension: {
      enabled: enabled,
      base_url: bridgeBaseUrl(),
      heartbeat_ok: bridgeRuntime.lastHeartbeatOk,
      heartbeat_at: bridgeRuntime.lastHeartbeatAt,
      last_error: bridgeRuntime.lastError,
      last_job_platform: bridgeRuntime.lastJobPlatform,
      last_job_at: bridgeRuntime.lastJobAt,
      last_result: bridgeRuntime.lastResultText,
      heartbeat_interval_ms: BRIDGE_HEARTBEAT_MS,
      idle_poll_max_ms: BRIDGE_POLL_IDLE_MAX_MS,
      cookie_refresh_ms: BRIDGE_COOKIE_REFRESH_MS,
    },
  };
}

chrome.runtime.onMessage.addListener(function (message, sender, sendResponse) {
  if (!message || typeof message.type !== 'string') return false;
  if (message.type === 'AC_SET_BRIDGE_ENABLED') {
    const wanted = message.enabled !== false;
    Promise.resolve()
      .then(function () { return bridgeSetEnabled(wanted); })
      .then(function (on) {
        if (!on) return null;
        return bridgeNudge(true);
      })
      .then(function () { return bridgeStatusForPopup(); })
      .then(function (result) { sendResponse(result); })
      .catch(function (err) { sendResponse({ ok: false, connected: false, error: bridgeFriendlyError(err, '') }); });
    return true;
  }
  if (message.type === 'AC_BRIDGE_STATUS') {
    bridgeStatusForPopup()
      .then(function (result) { sendResponse(result); })
      .catch(function (err) { sendResponse({ ok: false, connected: false, error: bridgeFriendlyError(err, '') }); });
    return true;
  }
  if (message.type === 'AC_ENSURE_BRIDGE') {
    Promise.resolve()
      .then(function () { return bridgeNudge(true); })
      .then(function () { return bridgeStatusForPopup(); })
      .then(function (result) { sendResponse(result); })
      .catch(function (err) { sendResponse({ ok: false, connected: false, error: bridgeFriendlyError(err, '') }); });
    return true;
  }
  return false;
});

chrome.alarms.onAlarm.addListener(function (alarm) {
  if (alarm && alarm.name === 'ac-bridge-keepalive') {
    bridgeLoadPref().then(function (enabled) {
      if (!enabled) return;
      ensureBridge();
      if (bridgeRuntime.started && !bridgeRuntime.polling) {
        clearTimeout(bridgeRuntime.pollTimer);
        bridgePollOnce();
      }
    }).catch(function () {});
  }
});

chrome.runtime.onInstalled.addListener(function () { ensureBridge(); });
chrome.runtime.onStartup.addListener(function () { ensureBridge(); });

// background.js 的 initialize() 完成后会调用 ensureBridge；此处兜底等待 baseUrl 读取。
if (typeof initPromise !== 'undefined' && initPromise && typeof initPromise.then === 'function') {
  initPromise.then(function () { ensureBridge(); }).catch(function () { ensureBridge(); });
} else {
  ensureBridge();
}
