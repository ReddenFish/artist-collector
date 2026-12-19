'use strict';

/* 画师收集器 · 关注采集 —— MV3 Service Worker
 *
 * 职责：
 *  1. 识别当前标签页与关注页状态；
 *  2. 通过 chrome.scripting.executeScript 注入 shared/sites.js + content/collector.js；
 *  3. 用 tabs.sendMessage 下发长任务（本页 / 全部），接收 content 的进度消息；
 *  4. 把采集结果 POST 到本机软件 /api/following/collect；
 *  5. 把进行中的任务与上次结果写入 chrome.storage.local，popup 关闭或 SW 被回收后仍可恢复展示。
 *
 * 注意：平台 API 的 fetch 始终在页面 content script 内完成（保持同源与 Cookie），本文件只负责本地服务请求。
 */

importScripts('shared/sites.js');

const Sites = self.ArtistCollectorSites;
const DEFAULT_BASE_URL = Sites.DEFAULT_BASE_URL;
const CONNECT_TIMEOUT_MS = 2800;
const SYNC_TIMEOUT_MS = 40000;

let baseUrl = DEFAULT_BASE_URL;
let current = null; // 本次正在运行的任务（内存 + storage.activeRun）
let lastRun = null; // 最近一次结束的任务（storage.lastRun）
let runLock = false;
let persistChain = Promise.resolve();

const initPromise = initialize();

// task-56：Chrome 登录态采集桥（Cookie 同步 + 后台轮询采集任务）。
importScripts('bridge.js');

/* ------------------------------ 基础工具 ------------------------------ */

function nowIso() {
  return new Date().toISOString();
}

function clone(value) {
  return value == null ? value : JSON.parse(JSON.stringify(value));
}

function sleep(ms) {
  return new Promise(function (resolve) {
    setTimeout(resolve, ms);
  });
}

function toCount(value) {
  const number = Number(value);
  if (!Number.isFinite(number) || number < 0) return 0;
  return Math.floor(number);
}

function toOptionalCount(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  if (!Number.isFinite(number) || number < 0) return null;
  return Math.floor(number);
}

function cleanMessage(value, limit) {
  return String(value == null ? '' : value).replace(/\s+/g, ' ').trim().slice(0, limit || 320);
}

/** 从成功的 message 或失败的 error/message/detail 中取出一条人能读懂的文本。 */
function extractMessage(data) {
  if (!data) return '';
  if (typeof data === 'string') return cleanMessage(data);
  if (typeof data !== 'object') return '';
  const direct = [data.error, data.message, data.detail, data.msg];
  for (let i = 0; i < direct.length; i++) {
    const item = direct[i];
    if (typeof item === 'string' && item.trim()) return cleanMessage(item);
    if (item && typeof item === 'object') {
      const nested = [item.message, item.error, item.detail, item.msg];
      for (let j = 0; j < nested.length; j++) {
        if (typeof nested[j] === 'string' && nested[j].trim()) return cleanMessage(nested[j]);
      }
    }
  }
  return '';
}

function friendlyError(err) {
  if (!err) return '未知错误，请稍后重试。';
  if (err.userFacing) return cleanMessage(err.message || '操作失败，请稍后重试。');
  const raw = err && err.message ? String(err.message) : String(err);
  if (/Failed to fetch|NetworkError|Load failed|network error/i.test(raw)) {
    return '无法连接本地服务，请确认画师收集器软件已启动，并检查连接设置中的地址。';
  }
  if (/Extension context invalidated/i.test(raw)) {
    return '扩展刚刚被重新加载，请关闭并重新打开弹窗后重试。';
  }
  return cleanMessage(raw || '操作失败，请稍后重试。');
}

/* ------------------------------ 启动恢复 ------------------------------ */

async function initialize() {
  try {
    const stored = await chrome.storage.local.get(['lastRun', 'baseUrl', 'activeRun']);
    lastRun = stored.lastRun && typeof stored.lastRun === 'object' ? stored.lastRun : null;

    if (stored.baseUrl) {
      const normalized = Sites.normalizeBaseUrl(stored.baseUrl);
      if (normalized.ok) baseUrl = normalized.baseUrl;
    }

    const active = stored.activeRun;
    if (active && typeof active === 'object') {
      if (active.running) {
        // Service Worker 在长任务中途被浏览器回收 / 扩展被重载：不能假装还活着，写入一条可解释的失败记录。
        const interrupted = {
          ok: false,
          platform: typeof active.platform === 'string' ? active.platform : '',
          platform_label: typeof active.platform_label === 'string' ? active.platform_label : '',
          mode: active.mode === 'all' ? 'all' : 'page',
          count: toCount(active.count),
          partial: false,
          note: typeof active.note === 'string' ? active.note : '',
          server_message: '',
          error: '上一次采集被浏览器中断，请重新采集。',
          at: nowIso(),
          synced: false,
          page_url: typeof active.page_url === 'string' ? active.page_url : '',
          owner: active.owner && typeof active.owner === 'object' ? active.owner : {},
          interrupted: true
        };
        lastRun = interrupted;
        await chrome.storage.local.set({ lastRun: interrupted, activeRun: null });
      } else {
        await chrome.storage.local.set({ activeRun: null });
      }
    }
  } catch (err) {
    console.warn('[画师收集器] 恢复本地状态失败：', err);
  }
}

/* ------------------------------ 标签页与页面识别 ------------------------------ */

async function getActiveTab() {
  let tab = null;
  try {
    const activeTabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    tab = activeTabs && activeTabs[0] ? activeTabs[0] : null;
  } catch (err) {
    tab = null;
  }

  // 在扩展自己的页面（例如把 popup.html 当普通标签页打开、或自动化冒烟）里点采集时，
  // active tab 是 chrome-extension:// 页面；此时退回到最近访问的普通网页标签。
  if (tab && /^chrome-extension:\/\//i.test(tab.url || '')) {
    try {
      const tabs = await chrome.tabs.query({ lastFocusedWindow: true });
      const normalTabs = tabs
        .filter(function (item) {
          return item && item.id !== tab.id && /^https?:\/\//i.test(item.url || '');
        })
        .sort(function (a, b) {
          return (b.lastAccessed || 0) - (a.lastAccessed || 0);
        });
      if (normalTabs.length > 0) tab = normalTabs[0];
    } catch (err) {
      // 保留原来的 active tab
    }
  }
  return tab;
}

async function resolveTab(message) {
  if (message && Number.isInteger(message.tabId)) {
    try {
      return await chrome.tabs.get(message.tabId);
    } catch (err) {
      return null;
    }
  }
  return getActiveTab();
}

function pageForTab(tab) {
  const url = tab && typeof tab.url === 'string' ? tab.url : '';
  const info = Sites.analyzePage(url);
  return Object.assign(
    {
      tabId: tab && Number.isInteger(tab.id) ? tab.id : null,
      tab_url: url,
      tab_title: tab && typeof tab.title === 'string' ? tab.title : ''
    },
    info
  );
}

function stateForTab(tab) {
  return {
    ok: true,
    page: pageForTab(tab),
    current: current ? clone(current) : null,
    lastRun: lastRun ? clone(lastRun) : null,
    baseUrl: baseUrl,
    running: !!(current && current.running),
    has_tab: !!(tab && Number.isInteger(tab.id))
  };
}

/* ------------------------------ 本地服务 ------------------------------ */

async function checkConnection(candidateBase, timeoutMs) {
  let base = baseUrl;
  if (candidateBase !== undefined && candidateBase !== null) {
    const normalized = Sites.normalizeBaseUrl(candidateBase);
    if (!normalized.ok) {
      return { ok: false, connected: false, baseUrl: '', error: normalized.error };
    }
    base = normalized.baseUrl;
  }

  const controller = new AbortController();
  const timer = setTimeout(function () {
    controller.abort();
  }, timeoutMs || CONNECT_TIMEOUT_MS);

  try {
    const response = await fetch(Sites.buildHealthUrl(base), {
      method: 'GET',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
      signal: controller.signal
    });

    if (!response.ok) {
      return {
        ok: true,
        connected: false,
        baseUrl: base,
        status: response.status,
        error: '本地服务有响应，但健康检查返回 HTTP ' + response.status + '，请确认软件版本。'
      };
    }

    let info = null;
    try {
      info = await response.json();
    } catch (err) {
      info = null;
    }

    const isObject = !!(info && typeof info === 'object' && !Array.isArray(info));
    if (!isObject) {
      return {
        ok: true,
        connected: false,
        baseUrl: base,
        status: response.status,
        error: '该地址有响应，但不是画师收集器本地服务。'
      };
    }
    if (info.ok === false || info.status === 'error') {
      return {
        ok: true,
        connected: false,
        baseUrl: base,
        status: response.status,
        error: extractMessage(info) || '本地服务健康检查未通过，请重启画师收集器后再试。'
      };
    }

    const looksLikeCollector =
      info.ok === true || info.status === 'ok' || !!(info.service || info.app || info.name);
    if (!looksLikeCollector) {
      return {
        ok: true,
        connected: false,
        baseUrl: base,
        status: response.status,
        error: '该地址有响应，但不是画师收集器本地服务。'
      };
    }

    return {
      ok: true,
      connected: true,
      baseUrl: base,
      status: response.status,
      service: cleanMessage(info.service || info.app || info.name || '画师收集器', 80),
      version: cleanMessage(info.version || '', 40)
    };
  } catch (err) {
    const aborted = !!(err && err.name === 'AbortError');
    return {
      ok: true,
      connected: false,
      baseUrl: base,
      error: aborted ? '连接本地服务超时，请确认画师收集器已启动。' : '未连接到本地服务，请先打开画师收集器软件。'
    };
  } finally {
    clearTimeout(timer);
  }
}

async function saveBase(rawBase) {
  const normalized = Sites.normalizeBaseUrl(rawBase);
  if (!normalized.ok) return { ok: false, error: normalized.error };
  baseUrl = normalized.baseUrl;
  try {
    await chrome.storage.local.set({ baseUrl: baseUrl });
  } catch (err) {
    return { ok: false, error: '保存本地服务地址失败，请检查浏览器存储权限。' };
  }
  return { ok: true, baseUrl: baseUrl };
}

async function postCollect(base, payload) {
  const controller = new AbortController();
  const timer = setTimeout(function () {
    controller.abort();
  }, SYNC_TIMEOUT_MS);

  try {
    let response;
    try {
      response = await fetch(Sites.buildCollectUrl(base), {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal
      });
    } catch (err) {
      if (err && err.name === 'AbortError') {
        throw new Error('同步超时（40 秒），本地服务没有响应，请稍后重试。');
      }
      throw new Error('无法连接本地服务，请确认画师收集器软件已启动，并检查连接设置中的地址。');
    }

    let data = null;
    try {
      data = await response.json();
    } catch (err) {
      data = null;
    }

    if (!response.ok) {
      const message = extractMessage(data) || ('同步失败：本地服务返回 HTTP ' + response.status + '。');
      throw new Error(message);
    }
    if (!data || typeof data !== 'object') {
      throw new Error('同步失败：本地服务未返回有效结果。');
    }
    if (data.ok === false) {
      throw new Error(extractMessage(data) || '同步失败：本地服务未确认写入。');
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

/* ------------------------------ 状态写入与推送 ------------------------------ */

function broadcastState() {
  const payload = {
    type: 'AC_RUN_UPDATE',
    current: current ? clone(current) : null,
    lastRun: lastRun ? clone(lastRun) : null,
    baseUrl: baseUrl
  };
  try {
    chrome.runtime.sendMessage(payload, function () {
      // 没有打开的 popup 时会报 “Receiving end does not exist”，读取 lastError 即可，不是错误。
      void chrome.runtime.lastError;
    });
  } catch (err) {
    // 扩展正在卸载 / 上下文失效时忽略。
  }
}

function queuePersistActive(snapshot) {
  persistChain = persistChain
    .catch(function () {})
    .then(function () {
      return chrome.storage.local.set({ activeRun: snapshot });
    })
    .catch(function (err) {
      console.warn('[画师收集器] 保存采集进度失败：', err);
    });
  return persistChain;
}

function updateCurrent(patch) {
  if (!current) return persistChain;
  Object.assign(current, patch, { updatedAt: nowIso() });
  const snapshot = clone(current);
  const chain = queuePersistActive(snapshot);
  broadcastState();
  return chain;
}

async function finishRun(run) {
  try {
    await persistChain;
  } catch (err) {
    // ignore
  }
  current = null;
  runLock = false;
  lastRun = run;
  try {
    await chrome.storage.local.set({ lastRun: run, activeRun: null });
  } catch (err) {
    console.warn('[画师收集器] 保存上次结果失败：', err);
  }
  broadcastState();
}

/* ------------------------------ 向页面注入 & 发长任务 ------------------------------ */

function rawErrorText(err) {
  return err && err.message ? String(err.message) : String(err || '');
}

function isNoReceiverError(err) {
  return /Receiving end does not exist|Could not establish connection/i.test(rawErrorText(err));
}

function mapTransportError(err) {
  if (err && err.userFacing) return err;
  const raw = rawErrorText(err);
  if (/message port closed|The tab was closed|Frame was removed|No tab with id|frame.*removed/i.test(raw)) {
    return Object.assign(new Error('采集过程中页面已刷新、跳转或关闭，请回到关注列表页重新采集。'), { userFacing: true });
  }
  if (/Receiving end does not exist|Could not establish connection/i.test(raw)) {
    return Object.assign(new Error('无法与页面采集脚本通信，请刷新页面后重试。'), { userFacing: true });
  }
  return Object.assign(new Error('页面通信失败，请刷新页面后重试。'), { userFacing: true });
}

async function injectCollector(tabId) {
  try {
    await chrome.scripting.executeScript({
      target: { tabId: tabId },
      files: ['shared/sites.js', 'content/collector.js']
    });
  } catch (err) {
    const raw = rawErrorText(err);
    if (/No tab with id|The tab was closed|Frame was removed|frame.*removed/i.test(raw)) {
      throw Object.assign(new Error('页面已关闭或跳转，请打开关注列表页后重试。'), { userFacing: true });
    }
    if (
      /Cannot access contents of|Cannot access a chrome|chrome:\/\/|extension gallery|Missing host permission|extensions gallery cannot be scripted|Cannot access contents of url/i.test(
        raw
      )
    ) {
      throw Object.assign(
        new Error('当前页面不允许插件读取。请打开支持平台的关注列表网页（不要使用 Chrome 内置页、扩展商店或 PDF），刷新后再试。'),
        { userFacing: true }
      );
    }
    throw Object.assign(new Error('无法在页面中启动采集脚本，请刷新页面后重试。'), { userFacing: true });
  }
}

async function waitForCollector(tabId) {
  for (let attempt = 0; attempt < 6; attempt++) {
    if (attempt > 0) await sleep(60 * attempt);
    try {
      const pong = await chrome.tabs.sendMessage(tabId, { type: 'AC_PING' });
      if (pong && pong.ok) return;
    } catch (err) {
      if (!isNoReceiverError(err)) throw mapTransportError(err);
    }
  }
  throw Object.assign(new Error('采集脚本未能就绪，请刷新页面后重试。'), { userFacing: true });
}

/**
 * 先直接向已存在的 content script 发长任务；只有接收端不存在时才注入
 * shared/sites.js + content/collector.js 后重试。
 */
async function sendCollectWithRetry(tabId, mode, runId) {
  const task = { type: 'AC_COLLECT', mode: mode, runId: runId };

  try {
    const first = await chrome.tabs.sendMessage(tabId, task);
    if (first) return first;
    throw Object.assign(new Error('页面采集脚本没有返回结果，请刷新页面后重试。'), { userFacing: true });
  } catch (err) {
    if (!isNoReceiverError(err)) throw mapTransportError(err);
  }

  await injectCollector(tabId);
  await waitForCollector(tabId);

  try {
    const second = await chrome.tabs.sendMessage(tabId, task);
    if (second) return second;
    throw Object.assign(new Error('页面采集脚本没有返回结果，请刷新页面后重试。'), { userFacing: true });
  } catch (err) {
    throw mapTransportError(err);
  }
}

/* ------------------------------ 进度 ------------------------------ */

function handleProgress(message, sender) {
  if (!current || !current.running) return;
  if (current.phase === 'syncing') return; // 已进入同步阶段，不再让迟到进度覆盖
  if (message.runId && message.runId !== current.runId) return;
  if (sender && sender.tab && Number.isInteger(sender.tab.id) && current.tabId !== sender.tab.id) return;

  const patch = {};
  if (typeof message.message === 'string' && message.message.trim()) {
    patch.progressText = cleanMessage(message.message, 160);
  }
  const count = Number(message.count);
  if (Number.isFinite(count) && count >= 0) patch.count = Math.floor(count);
  if (message.percent === null) {
    patch.percent = null;
  } else {
    const percent = Number(message.percent);
    if (Number.isFinite(percent)) patch.percent = Math.max(0, Math.min(100, Math.round(percent)));
  }
  const page = Number(message.page);
  if (Number.isFinite(page) && page >= 0) patch.page = Math.floor(page);
  const total = Number(message.total);
  if (Number.isFinite(total) && total >= 0) patch.total = Math.floor(total);
  const reportedTotal = toOptionalCount(message.reported_total);
  if (reportedTotal !== null) patch.reported_total = reportedTotal;
  if (typeof message.dom_fallback === 'boolean') patch.dom_fallback = message.dom_fallback;
  if (message.phase === 'collecting' && current.phase !== 'syncing') patch.phase = 'collecting';
  if (Object.keys(patch).length > 0) {
    patch.updatedAt = nowIso();
    updateCurrent(patch);
  }
}

/* ------------------------------ 采集主流程 ------------------------------ */

function makeRun(ctx, fields) {
  const f = fields || {};
  const run = {
    ok: !!f.ok,
    platform: ctx.page.platform,
    platform_label: ctx.page.platform_label,
    mode: ctx.mode,
    count: toCount(f.count),
    partial: !!f.partial,
    note: typeof f.note === 'string' ? f.note : '',
    server_message: typeof f.server_message === 'string' ? f.server_message : '',
    error: typeof f.error === 'string' ? f.error : '',
    error_kind: typeof f.error_kind === 'string' ? f.error_kind : '',
    at: f.at || nowIso(),
    synced: !!f.synced,
    page_url: f.page_url || (ctx.tab && ctx.tab.url) || ctx.page.page_url || '',
    owner: f.owner || ctx.page.owner || {},
    reported_total: toOptionalCount(f.reported_total),
    dom_fallback: !!f.dom_fallback
  };
  if (f.synced) {
    run.added = toCount(f.added);
    run.updated = toCount(f.updated);
    run.skipped = toCount(f.skipped);
    run.total = toOptionalCount(f.total);
    run.platform_total = toOptionalCount(f.platform_total);
    run.received = toOptionalCount(f.received);
  }
  return run;
}

async function executeRun(ctx) {
  let collectedCount = 0;
  let partial = false;
  let collectionNote = '';
  let owner = ctx.page.owner || {};
  let pageUrl = (ctx.tab && ctx.tab.url) || ctx.page.page_url || '';
  let reportedTotal = null;
  let domFallback = false;
  let errorKind = '';

  try {
    await updateCurrent({
      phase: 'preparing',
      progressText: '正在检查本地服务连接…',
      percent: null,
      count: 0
    });
    const health = await checkConnection(ctx.baseUrl, CONNECT_TIMEOUT_MS);
    if (!health.connected) {
      throw new Error(health.error || '未连接到本地服务，请先打开画师收集器软件。');
    }

    await updateCurrent({
      phase: 'collecting',
      progressText: ctx.mode === 'all' ? '正在准备采集全部关注…' : '正在采集本页关注…',
      count: 0,
      percent: null
    });

    const response = await sendCollectWithRetry(ctx.tab.id, ctx.mode, ctx.runId);
    if (!response || typeof response !== 'object') {
      throw new Error('页面采集脚本没有返回有效结果，请刷新页面后重试。');
    }

    if (response.owner && typeof response.owner === 'object') owner = response.owner;
    if (typeof response.page_url === 'string' && response.page_url) pageUrl = response.page_url;
    reportedTotal = toOptionalCount(response.reported_total);
    domFallback = !!response.dom_fallback;
    errorKind = typeof response.error_kind === 'string' ? response.error_kind : '';

    const entries = Array.isArray(response.entries) ? response.entries : [];
    collectedCount = entries.length;
    partial = !!response.partial;
    collectionNote = typeof response.note === 'string' ? response.note : '';

    if (response.ok === false) {
      const message = cleanMessage(response.error || response.note || '页面采集失败，请稍后重试。');
      if (entries.length === 0) throw Object.assign(new Error(message), { errorKind: errorKind });
      partial = true;
      collectionNote = collectionNote || message;
    }

    await updateCurrent({
      phase: 'collecting',
      count: collectedCount,
      partial: partial,
      note: collectionNote,
      error_kind: errorKind,
      reported_total: reportedTotal,
      dom_fallback: domFallback,
      progressText: partial
        ? '已采集 ' + collectedCount + ' 位关注，继续处理…'
        : '已采集 ' + collectedCount + ' 位关注用户',
      updatedAt: nowIso()
    });

    // 空结果：成功采集但页面上没有可采用户（未登录、非关注页、懒加载未完成、被风控等）。
    if (collectedCount === 0) {
      const note = collectionNote || '未采集到关注用户。';
      await finishRun(
        makeRun(ctx, {
          ok: true,
          count: 0,
          partial: false,
          note: note,
          error_kind: errorKind,
          synced: false,
          page_url: pageUrl,
          owner: owner,
          reported_total: reportedTotal,
          dom_fallback: domFallback
        })
      );
      return;
    }

    await updateCurrent({
      phase: 'syncing',
      count: collectedCount,
      partial: partial,
      note: collectionNote,
      error_kind: errorKind,
      progressText: '正在同步 ' + collectedCount + ' 位关注到画师收集器…',
      percent: 100,
      updatedAt: nowIso()
    });

    const payload = {
      platform: ctx.page.platform,
      mode: ctx.mode,
      page_url: pageUrl || (ctx.tab && ctx.tab.url) || '',
      owner: owner || {},
      entries: entries,
      note: collectionNote,
      partial: partial
    };

    let syncData;
    try {
      syncData = await postCollect(ctx.baseUrl, payload);
    } catch (err) {
      await finishRun(
        makeRun(ctx, {
          ok: false,
          count: collectedCount,
          partial: partial,
          note: collectionNote,
          error_kind: errorKind,
          error: friendlyError(err),
          synced: false,
          page_url: pageUrl,
          owner: owner,
          reported_total: reportedTotal,
          dom_fallback: domFallback
        })
      );
      return;
    }

    const serverMessage = extractMessage(syncData) || ('已同步 ' + collectedCount + ' 位关注。');
    await finishRun(
      makeRun(ctx, {
        ok: true,
        count: collectedCount,
        partial: partial,
        note: collectionNote,
        error_kind: errorKind,
        server_message: serverMessage,
        synced: true,
        added: syncData.added,
        updated: syncData.updated,
        skipped: syncData.skipped,
        total: syncData.total,
        platform_total: syncData.platform_total,
        received: syncData.received,
        page_url: pageUrl,
        owner: owner,
        reported_total: reportedTotal,
        dom_fallback: domFallback
      })
    );
  } catch (err) {
    await finishRun(
      makeRun(ctx, {
        ok: false,
        count: collectedCount,
        partial: partial,
        note: collectionNote,
        error_kind: errorKind,
        error: friendlyError(err),
        synced: false,
        page_url: pageUrl,
        owner: owner,
        reported_total: reportedTotal,
        dom_fallback: domFallback
      })
    );
  }
}

async function startRun(message) {
  await initPromise;

  if (runLock || (current && current.running)) {
    return { ok: false, error: '已有采集任务正在进行，请等待完成后再试。' };
  }

  const tab = await resolveTab(message);
  if (!tab || !Number.isInteger(tab.id)) {
    return { ok: false, error: '没有找到可采集的标签页，请先打开关注列表页。' };
  }

  const page = Sites.analyzePage(tab.url || '');
  if (!page.supported) {
    return { ok: false, error: page.hint || '当前站点暂不支持采集，请打开七大平台的关注列表页。' };
  }
  if (!page.can_collect) {
    return { ok: false, error: page.hint || '请先在支持平台打开关注列表页，再使用「获取本页」或「获取全部」。' };
  }

  const mode = message.mode === 'all' ? 'all' : 'page';
  runLock = true;

  const runId = 'run-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  current = {
    running: true,
    runId: runId,
    phase: 'preparing',
    platform: page.platform,
    platform_label: page.platform_label,
    mode: mode,
    tabId: tab.id,
    page_url: tab.url || page.page_url || '',
    owner: page.owner || {},
    progressText: '正在准备采集…',
    percent: null,
    count: 0,
    total: null,
    reported_total: null,
    dom_fallback: false,
    partial: false,
    note: '',
    startedAt: nowIso(),
    updatedAt: nowIso()
  };

  await queuePersistActive(clone(current));
  broadcastState();

  const ctx = {
    tab: tab,
    page: page,
    mode: mode,
    runId: runId,
    baseUrl: baseUrl
  };

  // 后台继续执行长任务；popup 立即拿到 runId，关闭或重新打开后从 storage/消息恢复进度。
  executeRun(ctx).catch(function (err) {
    console.error('[画师收集器] 采集流程异常：', err);
    if (current && current.runId === runId) {
      finishRun(
        makeRun(ctx, {
          ok: false,
          count: current ? toCount(current.count) : 0,
          note: current ? current.note || '' : '',
          error: friendlyError(err),
          synced: false
        })
      ).catch(function () {});
    }
  });

  return { ok: true, runId: runId, current: clone(current) };
}

/* ------------------------------ 消息路由 ------------------------------ */

async function handleMessage(message, sender) {
  switch (message.type) {
    case 'AC_GET_STATE': {
      await initPromise;
      const tab = await resolveTab(message);
      return stateForTab(tab);
    }
    case 'AC_CHECK_CONNECTION': {
      await initPromise;
      const candidate = typeof message.baseUrl === 'string' ? message.baseUrl : null;
      return await checkConnection(candidate, message.timeoutMs);
    }
    case 'AC_SAVE_BASE': {
      await initPromise;
      return await saveBase(message.baseUrl);
    }
    case 'AC_OPEN_FOLLOWING': {
      await initPromise;
      let targetBase = baseUrl;
      if (message && typeof message.baseUrl === 'string') {
        const normalized = Sites.normalizeBaseUrl(message.baseUrl);
        if (!normalized.ok) return { ok: false, error: normalized.error };
        targetBase = normalized.baseUrl;
      }
      const url = Sites.buildFollowingUrl(targetBase);
      try {
        await chrome.tabs.create({ url: url });
      } catch (err) {
        return { ok: false, error: friendlyError(err) };
      }
      return { ok: true, url: url };
    }
    case 'AC_START_RUN':
      return await startRun(message);
    default:
      return { ok: false, error: '未知的请求类型。' };
  }
}

chrome.runtime.onMessage.addListener(function (message, sender, sendResponse) {
  if (!message || typeof message.type !== 'string') return false;

  if (message.type === 'AC_PROGRESS') {
    handleProgress(message, sender);
    return false;
  }

  const supported = ['AC_GET_STATE', 'AC_CHECK_CONNECTION', 'AC_SAVE_BASE', 'AC_OPEN_FOLLOWING', 'AC_START_RUN'];
  if (supported.indexOf(message.type) === -1) return false;

  handleMessage(message, sender)
    .then(function (result) {
      sendResponse(result);
    })
    .catch(function (err) {
      sendResponse({ ok: false, error: friendlyError(err) });
    });
  return true; // 异步响应
});
