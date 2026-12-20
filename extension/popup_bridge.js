'use strict';

/* task-56：popup 内的 Chrome 登录态采集桥状态指示。 */
(function () {
  let timer = null;
  let checking = false;

  function el(id) { return document.getElementById(id); }

  function render(result) {
    const dot = el('bridgeDot');
    const title = el('bridgeTitle');
    const detail = el('bridgeDetail');
    const toggle = el('bridgeEnabled');
    if (!dot || !title || !detail) return;
    const enabled = !(result && result.enabled === false);
    if (toggle && toggle.dataset.busy !== '1') toggle.checked = enabled;
    const connected = !!(result && result.connected);
    const server = (result && result.server) || {};
    const ext = (result && result.extension) || {};
    dot.classList.toggle('is-on', enabled && connected);
    dot.classList.toggle('is-warn', enabled && !connected);
    dot.classList.toggle('is-off', !enabled);
    if (!enabled) {
      title.textContent = 'Chrome 登录态采集桥 · 已暂停';
      const why = '后台心跳与轮询已停止（不占资源）；打开右侧开关后恢复采集';
      detail.textContent = why;
      detail.title = why;
      return;
    }
    if (connected) {
      title.textContent = 'Chrome 登录态采集桥 · 已连接';
      const cookies = Array.isArray(server.cookie_platforms) ? server.cookie_platforms : [];
      const labels = { pixiv: 'Pixiv', twitter: 'X', bilibili: 'B站', weibo: '微博', xiaohongshu: '小红书', artstation: 'ArtStation', mihuashi: '米画师', gelbooru: 'Gelbooru' };
      const names = cookies.map(function (p) { return labels[p] || p; });
      const idle = '空闲每 8 秒检查一次任务';
      detail.textContent = '登录 Cookie 已同步：' + (names.length ? names.join('、') : '暂无') + ' · ' + idle + ' · 有任务时自动加速';
    } else {
      title.textContent = 'Chrome 登录态采集桥 · 未连接';
      let why = '请确认画师收集器软件已启动，然后点右侧「检测」';
      if (server.pending || ext.last_error) {
        why = ext.last_error ? String(ext.last_error).slice(0, 90) : '等待扩展心跳…';
      }
      detail.textContent = why;
      detail.title = why;
    }
  }

  async function check(force) {
    if (checking) return;
    checking = true;
    try {
      const result = await chrome.runtime.sendMessage({ type: force ? 'AC_ENSURE_BRIDGE' : 'AC_BRIDGE_STATUS' });
      render(result || {});
    } catch (err) {
      render({ connected: false, server: {}, extension: { last_error: '扩展刚重载，请重新打开弹窗' } });
    } finally {
      checking = false;
    }
  }

  function start() {
    const btn = el('bridgeRetry');
    const toggle = el('bridgeEnabled');
    if (btn) btn.addEventListener('click', function () { check(true); });
    if (toggle) {
      toggle.addEventListener('change', async function () {
        const wanted = !!toggle.checked;
        toggle.dataset.busy = '1';
        try {
          const result = await chrome.runtime.sendMessage({ type: 'AC_SET_BRIDGE_ENABLED', enabled: wanted });
          render(result || { enabled: wanted });
        } catch (err) {
          toggle.checked = !wanted;
        } finally {
          delete toggle.dataset.busy;
        }
      });
    }
    check(false);
    timer = setInterval(function () { check(false); }, 2500);
    window.addEventListener('pagehide', function () { if (timer) clearInterval(timer); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
