/* 画师收集器 · 关注采集 —— popup 交互
 *
 * 职责边界：popup 不直接访问平台或本地服务。
 * 所有采集、注入、同步、健康检查和 lastRun 持久化都在 background service worker 中完成；
 * 这里只渲染状态、发起后台消息、接收 AC_RUN_UPDATE 推送。popup 关闭不会中断采集。
 */
(function () {
  'use strict';

  const Sites = window.ArtistCollectorSites || null;
  const DEFAULT_BASE_URL = (Sites && Sites.DEFAULT_BASE_URL) || 'http://127.0.0.1:8788';
  const POLL_MS = 15000;

  const PLATFORM_GLYPHS = {
    pixiv: 'P',
    twitter: 'X',
    bilibili: 'B',
    xiaohongshu: '小',
    weibo: '微',
    artstation: 'A',
    mihuashi: '米'
  };

  const PLATFORM_COLORS = {
    pixiv: '#7fb2ff',
    twitter: '#f0f0ee',
    bilibili: '#ff9db8',
    xiaohongshu: '#ff8b97',
    weibo: '#ffab6b',
    artstation: '#7ac9ff',
    mihuashi: '#f0c27a'
  };

  const PHASE_LABELS = {
    preparing: '准备采集',
    collecting: '正在采集',
    syncing: '正在同步'
  };

  const ELEMENT_IDS = [
    'connectionPill', 'connectionText',
    'pageCard', 'platformBadge', 'platformGlyph', 'platformName', 'pageTitle', 'pageStatusChip', 'pageHint',
    'pageOwner', 'pageOwnerText',
    'btnPage', 'btnAll', 'actionError',
    'progressPanel', 'progressPhase', 'progressCount', 'progressTrack', 'progressBarInner', 'progressText',
    'progressPage',
    'resultPanel', 'resultTitle', 'resultBadge', 'resultMessage', 'resultStats', 'statAdded', 'statUpdated',
    'statSkipped', 'statTotal', 'resultBreakdown', 'resultNote', 'resultNoteText', 'resultNoteIcon',
    'resultError', 'resultErrorText',
    'resultMeta', 'btnOpenFollowing', 'openError',
    'btnSettings', 'settingsPanel', 'basePreview', 'baseInput', 'btnSaveBase', 'btnResetBase', 'settingsMsg',
    'versionLabel'
  ];

  const els = {};

  const state = {
    initialized: false,
    bootstrapError: '',
    baseUrl: DEFAULT_BASE_URL,
    page: null,
    hasTab: false,
    current: null,
    lastRun: null,
    running: false,
    localStarting: false,
    localError: '',
    startToken: 0,
    connection: 'checking',
    connectionError: '',
    connectionInfo: null,
    checking: false,
    checkSeq: 0,
    inputDirty: false,
    settingsOpen: false,
    saving: false,
    settingsMsg: null,
    opening: false,
    pollTimer: null
  };

  /* ------------------------------ 小工具 ------------------------------ */

  function toCount(value) {
    if (value === null || value === undefined || value === '') return null;
    const n = Number(value);
    if (!isFinite(n) || n < 0) return null;
    return Math.floor(n);
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function prettyBase(base) {
    return String(base || '').replace(/^https?:\/\//i, '');
  }

  function formatTime(value) {
    if (!value) return '';
    const date = new Date(value);
    if (isNaN(date.getTime())) return '';
    function pad(n) { return String(n).padStart(2, '0'); }
    return (
      date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()) +
      ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes())
    );
  }

  function statusOfNumber(value) {
    const n = toCount(value);
    return n === null ? '—' : String(n);
  }

  function ownerLabel(owner) {
    if (!owner || typeof owner !== 'object') return '';
    const name = String(owner.name || '').trim();
    const handle = String(owner.handle || '').trim().replace(/^@+/, '');
    const uid = String(owner.user_id || '').trim();
    let label = '';
    if (name && handle) label = name + '（@' + handle + '）';
    else if (handle) label = '@' + handle;
    else if (name) label = name;
    else if (uid) label = 'UID ' + uid;
    return label ? '当前主页：' + label : '';
  }

  /**
   * 通过 background 发消息。回调式 sendMessage 可可靠读取 lastError；
   * 后台不可用、SW 暂时无响应或没有返回值时统一转成中文可展示错误。
   */
  function sendMessage(message) {
    return new Promise(function (resolve) {
      let settled = false;
      function done(value) {
        if (settled) return;
        settled = true;
        resolve(value);
      }
      try {
        if (typeof chrome === 'undefined' || !chrome.runtime || !chrome.runtime.sendMessage) {
          done({ ok: false, error: '扩展后台不可用，请重新打开插件面板。' });
          return;
        }
        chrome.runtime.sendMessage(message, function (response) {
          void chrome.runtime.lastError;
          if (!response) {
            done({ ok: false, error: '扩展后台没有响应，请关闭面板后重新打开。' });
            return;
          }
          done(response);
        });
      } catch (err) {
        done({ ok: false, error: '无法连接扩展后台，请关闭面板后重新打开。' });
      }
    });
  }

  /* ------------------------------ 渲染：连接状态 ------------------------------ */

  function renderConnection() {
    const pill = els.connectionPill;
    if (!pill) return;
    pill.classList.remove('is-connected', 'is-disconnected', 'is-checking');
    let text = '服务未连接';
    let title = '点击重新检测本地服务连接';
    if (state.connection === 'connected') {
      pill.classList.add('is-connected');
      text = '服务已连接';
      const info = state.connectionInfo || {};
      const details = [];
      if (info.service) details.push(String(info.service));
      if (info.version) details.push('v' + String(info.version));
      title = '已连接 ' + state.baseUrl + (details.length ? '（' + details.join(' · ') + '）' : '') + '，点击重新检测';
    } else if (state.connection === 'checking') {
      pill.classList.add('is-checking');
      text = '检测连接中';
      title = '正在检测本地服务连接…';
    } else {
      pill.classList.add('is-disconnected');
      text = '服务未连接';
      title = (state.connectionError ? state.connectionError + ' ' : '') + '点击重新检测本地服务连接';
    }
    pill.dataset.state = state.connection;
    pill.setAttribute('aria-label', '本地服务连接状态：' + text + '，点击重新检测');
    pill.setAttribute('aria-busy', state.connection === 'checking' ? 'true' : 'false');
    pill.title = title;
    els.connectionText.textContent = text;
  }

  /* ------------------------------ 渲染：当前页面 ------------------------------ */

  function paintPlatform(glyph, name, color) {
    els.platformGlyph.textContent = glyph || '·';
    els.platformName.textContent = name || '未识别站点';
    if (color) els.platformBadge.style.setProperty('--platform-color', color);
    else els.platformBadge.style.removeProperty('--platform-color');
  }

  function paintPageMuted(title, chip, hint) {
    els.pageCard.dataset.state = 'muted';
    els.pageCard.dataset.platform = '';
    els.pageTitle.textContent = title;
    els.pageStatusChip.textContent = chip;
    els.pageStatusChip.className = 'page-status is-muted';
    els.pageHint.textContent = hint;
    els.pageOwner.hidden = true;
    els.pageOwnerText.textContent = '';
  }

  function renderPage() {
    if (!els.pageCard) return;

    if (!state.initialized && !state.bootstrapError) {
      paintPlatform('·', '识别中…', '');
      els.pageTitle.textContent = '正在识别当前网页…';
      els.pageStatusChip.textContent = '识别中';
      els.pageStatusChip.className = 'page-status is-muted';
      els.pageHint.textContent = '正在读取当前标签页与站点信息…';
      els.pageCard.dataset.state = 'muted';
      els.pageCard.dataset.platform = '';
      els.pageOwner.hidden = true;
      return;
    }

    if (state.bootstrapError) {
      paintPlatform('·', '未识别站点', '');
      paintPageMuted('暂时无法读取当前页面', '读取失败', state.bootstrapError);
      return;
    }

    const page = state.page;
    if (!page || !state.hasTab || !page.supported) {
      paintPlatform('·', '未识别站点', '');
      if (!page) {
        paintPageMuted('未找到可采集的网页', '未找到网页', '请切换到支持平台的关注列表页，然后重新打开插件面板。');
      } else {
        paintPageMuted(
          page.title || '当前站点暂不支持',
          page.status_label || '暂不支持',
          page.hint || '请先打开 Pixiv、Twitter/X、Bilibili、小红书、微博、ArtStation 或米画师的关注列表页，再点击采集。'
        );
      }
      return;
    }

    const platform = page.platform || '';
    paintPlatform(PLATFORM_GLYPHS[platform] || '·', page.platform_label || '支持平台', PLATFORM_COLORS[platform] || '');
    els.pageCard.dataset.platform = platform;

    const collectable = !!page.can_collect;
    els.pageCard.dataset.state = collectable ? 'ready' : 'muted';
    els.pageTitle.textContent = page.title || (page.platform_label || '') + ' · 关注列表';
    let chip = page.status_label || '';
    if (!chip) chip = collectable ? (page.is_following ? '关注列表' : '可采集') : '请先打开关注列表页';
    els.pageStatusChip.textContent = chip;
    els.pageStatusChip.className = 'page-status ' + (collectable ? 'is-ok' : 'is-muted');
    els.pageHint.textContent = page.hint || (collectable
      ? '已识别关注列表页，可直接点击「获取本页」或「获取全部」。'
      : '请先打开该平台的关注列表页，再点击采集。');

    const owner = ownerLabel(page.owner);
    els.pageOwner.hidden = !owner;
    els.pageOwnerText.textContent = owner;
  }

  /* ------------------------------ 渲染：操作区 ------------------------------ */

  function blockReason() {
    if (state.bootstrapError) return '扩展状态暂不可用，请关闭面板后重新打开。';
    if (state.running || state.localStarting) return '采集进行中，请稍候。';
    if (!state.page) return '请先打开支持平台的关注列表页。';
    if (!state.page.supported) return state.page.hint || '当前站点暂不支持采集。';
    if (!state.page.can_collect) return state.page.hint || '请先打开该平台的关注列表页。';
    return '';
  }

  function renderActions() {
    if (!els.btnPage) return;
    const collectable = !!(state.page && state.page.supported && state.page.can_collect);
    const busy = !state.initialized || state.running || state.localStarting;
    const disabled = !collectable || busy;
    els.btnPage.disabled = disabled;
    els.btnAll.disabled = disabled;

    if (disabled) {
      const reason = blockReason() || '请先打开支持平台的关注列表页，再点击采集。';
      els.btnPage.title = reason;
      els.btnAll.title = reason;
    } else {
      els.btnPage.title = '读取当前页已加载的用户，不滚动、不翻页。';
      els.btnAll.title = '按平台能力翻页或自动滚动到列表末尾，并自动去重。';
    }

    let errorText = '';
    if (state.localError) errorText = state.localError;
    else if (state.bootstrapError) errorText = '无法读取扩展状态：' + state.bootstrapError;
    els.actionError.hidden = !errorText;
    els.actionError.textContent = errorText;
  }

  /* ------------------------------ 渲染：进度 ------------------------------ */

  function renderProgress() {
    if (!els.progressPanel) return;
    const cur = state.current;
    const active = !!(cur && cur.running) || state.localStarting;
    els.progressPanel.hidden = !active;
    if (!active) return;

    let phase = '准备采集';
    let count = 0;
    let text = '正在启动采集…';
    let percent = null;

    if (cur && cur.running) {
      phase = PHASE_LABELS[cur.phase] || '正在采集';
      const parsedCount = toCount(cur.count);
      count = parsedCount === null ? 0 : parsedCount;
      text = typeof cur.progressText === 'string' && cur.progressText.trim()
        ? cur.progressText.trim()
        : (cur.phase === 'syncing'
          ? '正在同步到画师收集器…'
          : cur.phase === 'preparing'
            ? '正在准备采集…'
            : '正在采集，请保持关注列表页打开。');
      if (cur.percent !== null && cur.percent !== undefined && cur.percent !== '') {
        const n = Number(cur.percent);
        if (isFinite(n)) percent = clamp(n, 0, 100);
      }
      if (cur.phase === 'syncing' && percent === null) percent = 100;
    }

    els.progressPhase.textContent = phase;
    els.progressCount.textContent = '已采集 ' + count + ' 位';
    els.progressText.textContent = text;
    els.progressTrack.setAttribute('aria-valuetext', text);

    // 分页平台会带当前页码；滚动型平台没有页码，仅显示采集数量。
    const pageNo = cur && cur.running && cur.phase !== 'syncing' ? toCount(cur.page) : null;
    if (els.progressPage) {
      if (pageNo !== null && pageNo > 0) {
        els.progressPage.hidden = false;
        els.progressPage.textContent = '第 ' + pageNo + ' 页';
      } else {
        els.progressPage.hidden = true;
        els.progressPage.textContent = '';
      }
    }

    if (percent === null) {
      els.progressBarInner.classList.add('is-indeterminate');
      els.progressBarInner.style.width = '';
      els.progressTrack.removeAttribute('aria-valuenow');
    } else {
      els.progressBarInner.classList.remove('is-indeterminate');
      els.progressBarInner.style.width = Math.round(percent) + '%';
      els.progressTrack.setAttribute('aria-valuenow', String(Math.round(percent)));
    }
  }

  /* ------------------------------ 渲染：结果 ------------------------------ */

  function setBadge(text, tone) {
    els.resultBadge.hidden = false;
    els.resultBadge.className = 'result-badge is-' + tone;
    els.resultBadge.dataset.tone = tone;
    els.resultBadge.textContent = text;
  }

  function setResultNote(text, tone) {
    const value = typeof text === 'string' ? text.trim() : '';
    const resolvedTone = tone === 'warn' ? 'warn' : 'info';
    els.resultNote.hidden = !value;
    els.resultNote.dataset.tone = resolvedTone;
    els.resultNoteText.textContent = value;
    if (els.resultNoteIcon) {
      els.resultNoteIcon.setAttribute('href', resolvedTone === 'warn' ? '#i-alert' : '#i-info');
    }
  }

  // 备注里出现这些词，说明结果不完整或存在限制，用琥珀色提示而不是普通信息色。
  function looksLikeWarning(text) {
    return /遗漏|部分|上限|中断|失败|不完整|未完整|仅同步|风险|受限|限制/.test(String(text || ''));
  }

  function setResultError(text) {
    const value = typeof text === 'string' ? text.trim() : '';
    els.resultError.hidden = !value;
    els.resultErrorText.textContent = value;
  }

  function buildBreakdown(run) {
    const pieces = [];
    const count = toCount(run.count);
    const received = toCount(run.received);
    const skipped = toCount(run.skipped);
    const platformTotal = toCount(run.platform_total);
    const total = toCount(run.total);

    if (received !== null) pieces.push('本次送达 ' + received + ' 位');
    else if (count !== null) pieces.push('识别 ' + count + ' 位');
    if (skipped !== null && skipped > 0) pieces.push('服务端忽略无效条目 ' + skipped + ' 条');
    if (platformTotal !== null) pieces.push('该平台共 ' + platformTotal + ' 位');
    if (total !== null) pieces.push('软件内合计 ' + total + ' 位（含各平台）');
    return pieces.join(' · ');
  }

  function resetResultPanels() {
    els.resultStats.hidden = true;
    els.resultBreakdown.hidden = true;
    els.resultBreakdown.textContent = '';
    els.resultNote.hidden = true;
    els.resultNoteText.textContent = '';
    els.resultError.hidden = true;
    els.resultErrorText.textContent = '';
    els.resultMeta.hidden = true;
    els.resultMeta.textContent = '';
    els.openError.hidden = true;
    els.openError.textContent = '';
  }

  function renderResult() {
    if (!els.resultPanel) return;
    const active = !!(state.current && state.current.running) || state.localStarting;
    els.resultPanel.hidden = active;
    if (active) return;

    resetResultPanels();
    const run = state.lastRun;

    if (!run || typeof run !== 'object') {
      els.resultPanel.hidden = false;
      els.resultBadge.hidden = true;
      els.resultBadge.removeAttribute('data-tone');
      els.resultTitle.textContent = '等待第一次采集';
      els.resultMessage.textContent = '打开任一平台的关注列表页，选择「获取本页」或「获取全部」。';
      els.resultMessage.classList.add('is-idle');
      return;
    }

    els.resultPanel.hidden = false;
    els.resultMessage.classList.remove('is-idle');

    const count = toCount(run.count) || 0;
    const modeText = run.mode === 'all' ? '全部采集' : '本页采集';
    const timeText = formatTime(run.at);
    const metaParts = [];
    if (run.platform_label) metaParts.push(String(run.platform_label));
    metaParts.push(modeText);
    if (timeText) metaParts.push(timeText);
    els.resultMeta.textContent = '上次采集 · ' + metaParts.join(' · ');
    els.resultMeta.hidden = false;

    const note = typeof run.note === 'string' ? run.note.trim() : '';
    const error = typeof run.error === 'string' ? run.error.trim() : '';

    if (run.ok && run.synced) {
      const partial = !!run.partial;
      els.resultTitle.textContent = partial ? '采集完成，已同步部分结果' : '采集完成，已同步';
      setBadge(partial ? '部分同步' : '已同步', partial ? 'warn' : 'success');

      const serverMessage = typeof run.server_message === 'string' ? run.server_message.trim() : '';
      els.resultMessage.textContent = serverMessage || ('已同步 ' + count + ' 位关注。');

      els.resultStats.hidden = false;
      els.statAdded.textContent = statusOfNumber(run.added);
      els.statUpdated.textContent = statusOfNumber(run.updated);
      const skipped = toCount(run.skipped);
      els.statSkipped.textContent = statusOfNumber(run.skipped);
      if (els.statSkipped) els.statSkipped.classList.toggle('has-warning', skipped !== null && skipped > 0);
      els.statTotal.textContent = statusOfNumber(run.total);

      const breakdown = buildBreakdown(run);
      els.resultBreakdown.textContent = breakdown;
      els.resultBreakdown.hidden = !breakdown;

      // 部分成功时即使后端没有附带备注，也要明确提示“可能有遗漏”。
      const warnNote = partial || looksLikeWarning(note);
      const noteText = note || (partial ? '本次仅同步了已采集部分，结果可能有遗漏。' : '');
      setResultNote(noteText, warnNote ? 'warn' : 'info');
      if (error) setResultError(error);
      return;
    }

    if (run.ok) {
      // 采集流程正常结束，但页面没有可同步的条目（不 POST 到本地服务）。
      // 页面未登录、登录失效或关注列表未展开时，把可能原因直接写在标题里。
      const loginHint = /登录|login|sign[\s-]?in/i.test(note + ' ' + error);
      els.resultTitle.textContent = loginHint ? '可能未登录，或关注列表未展开' : '本次没有采集到关注';
      setBadge(loginHint ? '需确认' : '无结果', 'empty');
      els.resultMessage.textContent = note || (count > 0
        ? '已采集 ' + count + ' 位，但没有可同步的有效数据。'
        : '当前页面没有发现可采集的关注用户。请先登录对应平台并打开关注列表，等待页面加载后再试；也可点击「获取全部」。');
      if (note && error) setResultNote(note, looksLikeWarning(note) ? 'warn' : 'info');
      if (error) setResultError(error);
      return;
    }

    els.resultTitle.textContent = count > 0 ? '已采集，但未完成同步' : '采集未完成';
    setBadge('未完成', 'error');
    els.resultMessage.textContent = count > 0
      ? '已从页面采集 ' + count + ' 位，但未能同步到画师收集器。'
      : '本次采集或同步没有完成。';
    setResultNote(note, looksLikeWarning(note) ? 'warn' : 'info');
    setResultError(error || '采集或同步失败，请稍后重试。');
  }

  /* ------------------------------ 渲染：设置区与整体 ------------------------------ */

  function renderBaseDisplay() {
    if (!els.basePreview) return;
    els.basePreview.textContent = prettyBase(state.baseUrl);
    els.basePreview.title = '本地服务地址：' + state.baseUrl;
  }

  function renderSettingsBusy() {
    if (!els.btnSaveBase) return;
    const label = els.btnSaveBase.querySelector('span');
    if (label) label.textContent = state.saving ? '保存中…' : '保存并检测';
    els.btnSaveBase.disabled = state.saving;
    els.btnResetBase.disabled = state.saving;
    els.btnSaveBase.setAttribute('aria-busy', state.saving ? 'true' : 'false');
  }

  function renderAll() {
    renderConnection();
    renderPage();
    renderActions();
    renderProgress();
    renderResult();
    renderBaseDisplay();
    renderSettingsBusy();
  }

  /* ------------------------------ 连接检测 ------------------------------ */

  async function checkConnection(options) {
    const opts = options || {};
    if (!opts.force && (state.saving || state.checking)) return null;
    const seq = ++state.checkSeq;
    state.checking = true;
    if (!opts.quiet) {
      state.connection = 'checking';
      state.connectionError = '';
      renderConnection();
    }

    let result = null;
    try {
      result = await sendMessage({ type: 'AC_CHECK_CONNECTION', baseUrl: opts.baseUrl || state.baseUrl });
    } catch (err) {
      result = { ok: false, error: '检测本地服务时出现异常，请重试。' };
    }

    if (seq !== state.checkSeq) return result;
    state.checking = false;

    if (result && result.ok && result.connected) {
      state.connection = 'connected';
      state.connectionError = '';
      state.connectionInfo = result;
      if (typeof result.baseUrl === 'string' && result.baseUrl) {
        state.baseUrl = result.baseUrl;
        if (!state.inputDirty && document.activeElement !== els.baseInput) {
          els.baseInput.value = result.baseUrl;
        }
        renderBaseDisplay();
      }
    } else {
      state.connection = 'disconnected';
      state.connectionInfo = null;
      state.connectionError = (result && result.error) || '未连接到本地服务，请先打开画师收集器软件。';
    }
    renderConnection();
    return result;
  }

  async function manualCheckConnection() {
    if (state.saving || state.checking) return;
    await checkConnection({ manual: true });
  }

  /* ------------------------------ 设置：折叠与保存 ------------------------------ */

  function setSettingsMsg(text, tone) {
    const value = typeof text === 'string' ? text.trim() : '';
    state.settingsMsg = value ? { text: value, tone: tone || 'info' } : null;
    if (!els.settingsMsg) return;
    if (!value) {
      els.settingsMsg.hidden = true;
      els.settingsMsg.textContent = '';
      els.settingsMsg.removeAttribute('data-tone');
      return;
    }
    els.settingsMsg.hidden = false;
    els.settingsMsg.dataset.tone = tone || 'info';
    els.settingsMsg.textContent = value;
  }

  function toggleSettings(forceOpen) {
    if (forceOpen === undefined) state.settingsOpen = !state.settingsOpen;
    else state.settingsOpen = !!forceOpen;
    els.settingsPanel.hidden = !state.settingsOpen;
    els.btnSettings.setAttribute('aria-expanded', state.settingsOpen ? 'true' : 'false');
    if (state.settingsOpen) {
      if (!state.inputDirty) els.baseInput.value = state.baseUrl;
      els.baseInput.classList.remove('is-invalid');
      try { els.baseInput.focus(); } catch (err) { /* ignore */ }
    } else {
      try { els.btnSettings.focus(); } catch (err) { /* ignore */ }
    }
  }

  async function persistBase(raw, options) {
    const opts = options || {};
    if (state.saving) return;

    const trimmed = String(raw == null ? '' : raw).trim();
    let candidate = trimmed;
    if (Sites && typeof Sites.normalizeBaseUrl === 'function') {
      const checked = Sites.normalizeBaseUrl(trimmed);
      if (!checked.ok) {
        state.inputDirty = true;
        els.baseInput.classList.add('is-invalid');
        setSettingsMsg(checked.error, 'error');
        return;
      }
      candidate = checked.baseUrl;
    }

    state.saving = true;
    state.inputDirty = true;
    els.baseInput.classList.remove('is-invalid');
    setSettingsMsg(opts.reset ? '正在恢复默认地址并检测连接…' : '正在保存并检测连接…', 'info');
    renderSettingsBusy();

    const saved = await sendMessage({ type: 'AC_SAVE_BASE', baseUrl: candidate });
    if (!saved || !saved.ok) {
      state.saving = false;
      setSettingsMsg((saved && saved.error) || '保存地址失败，请稍后重试。', 'error');
      renderSettingsBusy();
      return;
    }

    state.baseUrl = saved.baseUrl || candidate;
    state.inputDirty = false;
    els.baseInput.value = state.baseUrl;
    els.basePreview.textContent = prettyBase(state.baseUrl);
    els.basePreview.title = '本地服务地址：' + state.baseUrl;

    // 保存成功后才检测新地址；期间保留保存中状态，阻止并发检测/重复保存。
    state.connection = 'checking';
    state.connectionError = '';
    renderConnection();
    const connection = await checkConnection({ force: true, quiet: true, baseUrl: state.baseUrl });

    state.saving = false;
    if (connection && connection.ok && connection.connected) {
      setSettingsMsg(opts.reset ? '已恢复默认地址，服务连接正常。' : '地址已保存，服务连接正常。', 'ok');
    } else {
      setSettingsMsg(
        (opts.reset ? '已恢复默认地址' : '地址已保存') + '，但暂时未连接到本地服务。请启动画师收集器后，点击右上角状态重新检测。',
        'warn'
      );
    }
    renderAll();
  }

  function saveBaseFromInput() {
    return persistBase(els.baseInput.value, { reset: false });
  }

  function resetBase() {
    if (state.saving) return;
    els.baseInput.value = DEFAULT_BASE_URL;
    state.inputDirty = true;
    els.baseInput.classList.remove('is-invalid');
    return persistBase(DEFAULT_BASE_URL, { reset: true });
  }

  /* ------------------------------ 采集启动与进度推送 ------------------------------ */

  async function startRun(mode) {
    if (state.localStarting || state.running || state.saving) return;
    if (!state.page || !state.page.can_collect) return;

    const token = ++state.startToken;
    state.localStarting = true;
    state.localError = '';
    els.actionError.hidden = true;
    els.actionError.textContent = '';
    renderAll();

    let result = null;
    try {
      result = await sendMessage({ type: 'AC_START_RUN', mode: mode === 'all' ? 'all' : 'page' });
    } catch (err) {
      result = { ok: false, error: '启动采集时出现异常，请重试。' };
    }

    // 若在等待响应期间已收到任何 AC_RUN_UPDATE，以推送为准，不再用较旧的响应覆盖。
    if (state.startToken !== token) return;
    state.startToken = 0;
    state.localStarting = false;

    if (!result || !result.ok) {
      state.localError = (result && result.error) || '未能开始采集，请稍后重试。';
      renderAll();
      return;
    }

    state.current = result.current || {
      running: true,
      phase: 'preparing',
      progressText: '正在准备采集…',
      count: 0,
      percent: null,
      mode: mode === 'all' ? 'all' : 'page',
      platform: state.page.platform,
      platform_label: state.page.platform_label
    };
    state.running = !!(state.current && state.current.running);
    state.localError = '';
    renderAll();
  }

  function applyRunUpdate(message) {
    if (!message || message.type !== 'AC_RUN_UPDATE') return;
    // 收到后台推送（无论进行中还是已结束），作废尚未返回的启动响应。
    state.startToken = 0;
    state.localStarting = false;

    if (Object.prototype.hasOwnProperty.call(message, 'current')) {
      state.current = message.current || null;
    }
    state.running = !!(state.current && state.current.running);
    if (Object.prototype.hasOwnProperty.call(message, 'lastRun')) {
      state.lastRun = message.lastRun || null;
    }
    if (typeof message.baseUrl === 'string' && message.baseUrl && message.baseUrl !== state.baseUrl) {
      state.baseUrl = message.baseUrl;
      if (!state.inputDirty && document.activeElement !== els.baseInput) {
        els.baseInput.value = message.baseUrl;
      }
    }
    renderAll();
  }

  function onRuntimeMessage(message) {
    if (message && message.type === 'AC_RUN_UPDATE') {
      applyRunUpdate(message);
    }
    return false;
  }

  /* ------------------------------ 打开关注列表 ------------------------------ */

  async function openFollowing() {
    if (state.opening) return;
    state.opening = true;
    els.openError.hidden = true;
    els.openError.textContent = '';
    els.btnOpenFollowing.setAttribute('aria-busy', 'true');
    let result = null;
    try {
      result = await sendMessage({ type: 'AC_OPEN_FOLLOWING', baseUrl: state.baseUrl });
    } catch (err) {
      result = { ok: false, error: '打开关注列表时出现异常，请重试。' };
    }
    state.opening = false;
    els.btnOpenFollowing.removeAttribute('aria-busy');
    if (!result || !result.ok) {
      els.openError.textContent = (result && result.error) || '打开关注列表失败，请确认本地服务已启动。';
      els.openError.hidden = false;
    }
  }

  /* ------------------------------ 初始化与事件绑定 ------------------------------ */

  function applyStateResponse(response) {
    if (typeof response.baseUrl === 'string' && response.baseUrl) {
      state.baseUrl = response.baseUrl;
      if (!state.inputDirty && document.activeElement !== els.baseInput) {
        els.baseInput.value = response.baseUrl;
      }
    }
    state.page = response.page || null;
    state.hasTab = !!response.has_tab;
    state.current = response.current || null;
    state.running = !!response.running || !!(state.current && state.current.running);
    state.lastRun = response.lastRun || null;
  }

  async function bootstrap() {
    let response = null;
    for (let attempt = 0; attempt < 2; attempt++) {
      if (attempt > 0) await new Promise(function (resolve) { setTimeout(resolve, 260); });
      response = await sendMessage({ type: 'AC_GET_STATE' });
      if (response && response.ok) break;
    }

    if (!response || !response.ok) {
      state.initialized = true;
      state.bootstrapError = (response && response.error) || '扩展后台没有响应，请关闭面板后重新打开。';
      state.connection = 'disconnected';
      state.connectionError = state.bootstrapError;
      renderAll();
      return;
    }

    state.bootstrapError = '';
    state.initialized = true;
    applyStateResponse(response);
    renderAll();
    await checkConnection({ initial: true });
  }

  function bindEvents() {
    els.btnPage.addEventListener('click', function () { startRun('page'); });
    els.btnAll.addEventListener('click', function () { startRun('all'); });
    els.connectionPill.addEventListener('click', function () { manualCheckConnection(); });
    els.btnOpenFollowing.addEventListener('click', function () { openFollowing(); });
    els.btnSettings.addEventListener('click', function () { toggleSettings(); });
    els.btnSaveBase.addEventListener('click', function () { saveBaseFromInput(); });
    els.btnResetBase.addEventListener('click', function () { resetBase(); });

    els.baseInput.addEventListener('input', function () {
      state.inputDirty = true;
      els.baseInput.classList.remove('is-invalid');
      setSettingsMsg('', 'info');
    });
    els.baseInput.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        saveBaseFromInput();
      } else if (event.key === 'Escape' && state.settingsOpen) {
        event.preventDefault();
        toggleSettings(false);
      }
    });
  }

  function readVersion() {
    try {
      if (typeof chrome !== 'undefined' && chrome.runtime && typeof chrome.runtime.getManifest === 'function') {
        const manifest = chrome.runtime.getManifest();
        if (manifest && manifest.version) return String(manifest.version);
      }
    } catch (err) { /* ignore */ }
    return '1.0.0';
  }

  function init() {
    ELEMENT_IDS.forEach(function (id) { els[id] = document.getElementById(id); });
    if (!els.btnPage) return;

    els.versionLabel.textContent = 'v' + readVersion();
    els.basePreview.textContent = prettyBase(state.baseUrl);
    els.basePreview.title = '本地服务地址：' + state.baseUrl;
    els.baseInput.value = state.baseUrl;
    els.btnSettings.setAttribute('aria-expanded', 'false');
    els.settingsPanel.hidden = true;

    bindEvents();
    if (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.onMessage && chrome.runtime.onMessage.addListener) {
      chrome.runtime.onMessage.addListener(onRuntimeMessage);
    }

    state.connection = 'checking';
    renderAll();
    bootstrap();

    // 面板保持打开时低频刷新连接状态（后台服务启停后能自动反映）。
    state.pollTimer = setInterval(function () {
      if (document.hidden) return;
      if (!state.initialized || state.saving || state.checking) return;
      if (state.connection === 'checking') return;
      checkConnection({ silent: true });
    }, POLL_MS);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
