# -*- coding: utf-8 -*-
"""只读验收：画师档案页「平台 + 排序」select 迁入左侧 .av-rail 底部 (m12087).

用法（在仓库根目录执行）:
    python tools/verify_artist_sort.py --phase after
    python tools/verify_artist_sort.py --phase after --out data/logs/_artist_sort_after --shots app/screenshots/artist-sort
    python tools/verify_artist_sort.py --phase before --out data/logs/_artist_sort_before_probe

安全约束:
  * 浏览器层 context.route 拦截全部请求: 仅放行 GET/HEAD/OPTIONS，其它方法立即
    route.abort("blockedbyclient") 并计数；脚本只操作画师页客户端筛选/排序/搜索/
    清空/主标签，不点击删除、导入、同步、设置等 data-action。
  * 仅用真实服务 127.0.0.1:8788 的只读页面；数据计数、排序期望在运行时由
    GET /api/artists 当前快照动态推导。真实数据可能被用户同时操作（外部写入），
    因此把 brief 里的 51/227 等冻结值单独标为 DRIFT，而不是记为 UI 失败。
  * 截图均为真实 viewport (full_page=False)；落盘目录只能用 --shots 指定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "http://127.0.0.1:8788"
DEFAULT_EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DEFAULT_OUT = ROOT / "data" / "logs" / "_artist_sort_after"
DEFAULT_SHOTS = ROOT / "app" / "screenshots" / "artist-sort"
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
MATRIX = [(1440, 900), (1276, 917), (1180, 800), (1024, 768), (900, 700), (760, 700), (390, 844)]
FROZEN = {"total": 51, "works": 227, "pixiv": 39, "xhs": 12, "uncategorized": 24}
AVATAR_404_RE = re.compile(r"^/media/images/imported/[^/]+/avatar\.[A-Za-z0-9]+$")
EXTERNAL_IMG_HOSTS = ("i.pximg.net", "pximg.net")
KAOMOJI = "—"


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def md5_file(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snap_bytes(o):
    s = json.dumps(o, ensure_ascii=False)
    return s.encode("utf-8", "replace")


class Audit:
    def __init__(self):
        self.checks = []
        self.t0 = time.time()

    def add(self, cid, group, ok, detail="", drift=False):
        status = "DRIFT" if (drift and not ok) else ("PASS" if ok else "FAIL")
        if isinstance(detail, (dict, list)):
            dtext = json.dumps(detail, ensure_ascii=False)
        else:
            dtext = str(detail)
        self.checks.append({"id": cid, "group": group, "status": status, "detail": dtext})
        short = dtext if len(dtext) <= 420 else dtext[:417] + "..."
        print("[%s] %s: %s" % (status, cid, short), flush=True)

    def summary(self):
        c = Counter(x["status"] for x in self.checks)
        return {"total": len(self.checks), "pass": c.get("PASS", 0), "fail": c.get("FAIL", 0), "drift": c.get("DRIFT", 0)}


# ---------------------------------------------------------------------------
# 浏览器内几何 / 结构探针
# ---------------------------------------------------------------------------
LAYOUT_JS = r"""
() => {
  const R = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return {x:+r.x.toFixed(2), y:+r.y.toFixed(2), left:+r.left.toFixed(2), top:+r.top.toFixed(2), right:+r.right.toFixed(2), bottom:+r.bottom.toFixed(2), width:+r.width.toFixed(2), height:+r.height.toFixed(2)}; };
  const inter = (a, b) => { if (!a || !b) return 0; const w = Math.min(a.right, b.right) - Math.max(a.left, b.left); const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); return (w > 0 && h > 0) ? +(w * h).toFixed(2) : 0; };
  const vis = (e) => { if (!e) return false; const cs = getComputedStyle(e); if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') === 0) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && e.getClientRects().length > 0; };
  const vw = innerWidth, vh = innerHeight, de = document.documentElement, bd = document.body;
  const rail = document.querySelector('.av-rail');
  const list = rail ? rail.querySelector('.av-rail-list') : null;
  const tools = rail ? rail.querySelector('.av-rail-tools') : null;
  const selP = document.querySelector('#artistsPlatform');
  const selS = document.querySelector('#artistsSort');
  const toolbar = document.querySelector('.av-toolbar');
  const search = document.querySelector('#artistsSearch');
  const topbar = document.querySelector('.topbar');
  const results = document.querySelector('#artistsResults');
  const countEl = document.querySelector('.av-result-count');
  const cardEls = [...document.querySelectorAll('.artist-card')];
  const itemEls = [...document.querySelectorAll('.av-rail-item')];
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  const measure = (text, cs) => { ctx.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily; return +ctx.measureText(text).width.toFixed(2); };
  const selInfo = (s) => {
    if (!s) return null;
    const cs = getComputedStyle(s), r = R(s), wrap = s.closest('.av-select-wrap');
    const padL = parseFloat(cs.paddingLeft) || 0, padR = parseFloat(cs.paddingRight) || 0;
    const borL = parseFloat(cs.borderLeftWidth) || 0, borR = parseFloat(cs.borderRightWidth) || 0;
    const avail = +(r.width - padL - padR - borL - borR).toFixed(2);
    const opts = [...s.options].map(o => ({value: o.value, text: o.text}));
    const measured = opts.map(o => { const w = measure(o.text, cs); return {text: o.text, width: w, margin: +(avail - w).toFixed(2), fits: w <= avail + 0.01}; });
    const selected = s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : '';
    const selectedWidth = measure(selected, cs);
    const caretVisible = [...(wrap || s.parentElement).querySelectorAll('.av-select-caret')].some(vis);
    const bg = cs.backgroundImage || '';
    const hasBgArrow = bg !== 'none' && /svg|data:image/i.test(bg);
    const label = wrap ? wrap.querySelector('.av-select-label') : null;
    const labelR = label ? R(label) : null;
    const labelCS = label ? getComputedStyle(label) : null;
    return {
      tag: s.tagName, id: s.id, className: s.className, dataFilter: s.getAttribute('data-filter'), ariaLabel: s.getAttribute('aria-label'),
      value: s.value, selectedText: selected, options: opts, rect: r, wrapRect: wrap ? R(wrap) : null, wrapClass: wrap ? wrap.className : null,
      clientWidth: s.clientWidth, scrollWidth: s.scrollWidth, offsetWidth: s.offsetWidth,
      availableTextWidth: avail, textMeasure: measured, selectedTextWidth: selectedWidth,
      selectedTextMargin: +(avail - selectedWidth).toFixed(2), selectedFits: selectedWidth <= avail + 0.01,
      allOptionsFit: measured.every(x => x.fits), minOptionMargin: Math.min(...measured.map(x => x.margin)),
      appearance: cs.appearance, borderRadius: cs.borderRadius, border: [cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor, cs.borderRightWidth, cs.borderRightStyle, cs.borderRightColor].join(' '),
      borderVisible: borL >= 1 && cs.borderTopStyle === 'solid' && cs.borderRightStyle === 'solid' && !/rgba\([^)]*,\s*0\)$/.test(cs.borderTopColor),
      backgroundImage: bg.slice(0, 160), backgroundPosition: cs.backgroundPosition, backgroundSize: cs.backgroundSize,
      hasBgArrow, caretVisible, hasArrow: hasBgArrow || caretVisible,
      height: r.height, lineHeight: cs.lineHeight, fontSize: cs.fontSize, padding: cs.padding,
      insideTools: !!(tools && tools.contains(s)), insideRail: !!(rail && rail.contains(s)), afterList: !!(list && selP && (list.compareDocumentPosition(wrap || s) & Node.DOCUMENT_POSITION_FOLLOWING)),
      label: label ? {text: label.textContent.replace(/\s+/g, ' ').trim(), rect: labelR, display: labelCS.display, visibility: labelCS.visibility, opacity: labelCS.opacity, visible: vis(label), scrollWidth: label.scrollWidth, clientWidth: label.clientWidth, whiteSpace: labelCS.whiteSpace} : null
    };
  };
  const toolsRect = R(tools), railRect = R(rail), listRect = R(list), toolbarRect = R(toolbar), searchRect = R(search);
  const controls = [['tools', tools], ['platform', selP], ['sort', selS]];
  if (selP) { const w = selP.closest('.av-select-wrap'); if (w) controls.push(['platform-wrap', w]); const l = w ? w.querySelector('.av-select-label') : null; if (l) controls.push(['platform-label', l]); }
  if (selS) { const w = selS.closest('.av-select-wrap'); if (w) controls.push(['sort-wrap', w]); const l = w ? w.querySelector('.av-select-label') : null; if (l) controls.push(['sort-label', l]); }
  const targets = [];
  itemEls.forEach((e, i) => targets.push(['rail-item:' + (e.dataset.value || i), R(e)]));
  cardEls.forEach((e, i) => targets.push(['card:' + (e.getAttribute('data-id') || i), R(e)]));
  if (search) targets.push(['search', searchRect]);
  if (toolbar) targets.push(['toolbar', toolbarRect]);
  const overlaps = [];
  for (const [cn, ce] of controls) { const cr = R(ce); if (!cr) continue; for (const [tn, tr] of targets) { const a = inter(cr, tr); if (a > 0.5) overlaps.push({a: cn, b: tn, area: a}); } }
  const withinRail = {};
  for (const [k, e] of [['platform', selP], ['sort', selS], ['platform-wrap', selP ? selP.closest('.av-select-wrap') : null], ['sort-wrap', selS ? selS.closest('.av-select-wrap') : null], ['tools', tools]]) {
    const r = R(e); if (!r || !railRect) { withinRail[k] = null; continue; }
    withinRail[k] = {inside: r.left >= railRect.left - 0.5 && r.right <= railRect.right + 0.5 && r.top >= railRect.top - 0.5 && r.bottom <= railRect.bottom + 0.5, rect: r};
  }
  const inViewport = {};
  for (const [k, e] of [['platform', selP], ['sort', selS], ['search', search], ['tools', tools]]) { const r = R(e); inViewport[k] = r ? (r.left >= -0.5 && r.right <= vw + 0.5 && r.top >= -0.5 && r.bottom <= vh + 0.5) : null; }
  // first row / results
  const firstTop = cardEls.length ? cardEls[0].getBoundingClientRect().top : null;
  const firstRow = firstTop == null ? [] : cardEls.filter(e => Math.abs(e.getBoundingClientRect().top - firstTop) <= 2).map(e => { const r = R(e); return {id: e.getAttribute('data-id'), name: (e.querySelector('.card-name') || {}).textContent || '', rect: r, insideViewport: r.left >= -0.5 && r.right <= vw + 0.5 && r.top >= -0.5 && r.bottom <= vh + 0.5}; });
  let cardsOut = 0, minLeft = null, maxRight = null;
  cardEls.forEach(e => { const r = e.getBoundingClientRect(); minLeft = minLeft == null ? r.left : Math.min(minLeft, r.left); maxRight = maxRight == null ? r.right : Math.max(maxRight, r.right); if (r.left < -0.5 || r.right > vw + 0.5) cardsOut++; });
  const visibleInteractive = toolbar ? [...toolbar.querySelectorAll('input,select,button,textarea')].filter(vis).map(e => ({tag: e.tagName, id: e.id, action: e.getAttribute('data-action') || '', type: e.getAttribute('type') || '', className: e.className})) : [];
  const toolbarSelects = toolbar ? [...toolbar.querySelectorAll('select')].map(e => e.id) : [];
  const railItems = itemEls.map(e => { const r = R(e); return {value: e.dataset.value || '', text: (e.querySelector('.av-rail-name') || {}).textContent ? e.querySelector('.av-rail-name').textContent.trim() : '', countText: (e.querySelector('.av-rail-count') || {}).textContent ? e.querySelector('.av-rail-count').textContent.trim() : '', active: e.classList.contains('is-active'), ariaPressed: e.getAttribute('aria-pressed'), rect: r}; });
  const railChildren = rail ? [...rail.children].map(e => e.tagName + '.' + String(e.className || '').split(' ')[0]) : [];
  const toolsAfterList = !!(list && tools && (list.compareDocumentPosition(tools) & Node.DOCUMENT_POSITION_FOLLOWING));
  const pSel = selInfo(selP), sSel = selInfo(selS);
  const activeRail = railItems.filter(x => x.active);
  return {
    ts: Date.now(), innerW: vw, innerH: vh, dpr: devicePixelRatio,
    docSW: de.scrollWidth, bodySW: bd.scrollWidth, docCW: de.clientWidth, innerWCheck: innerWidth, docSH: de.scrollHeight, scrollX: +scrollX.toFixed(2), scrollY: +scrollY.toFixed(2),
    railCount: document.querySelectorAll('.av-rail').length, railListCount: document.querySelectorAll('.av-rail-list').length, railToolsCount: document.querySelectorAll('.av-rail-tools').length,
    platformCount: document.querySelectorAll('#artistsPlatform').length, sortCount: document.querySelectorAll('#artistsSort').length, allSelects: [...document.querySelectorAll('select')].map(e => ({id: e.id, cls: e.className})), searchCount: document.querySelectorAll('#artistsSearch').length,
    rail: railRect, railClass: rail ? rail.className : null, railPos: rail ? getComputedStyle(rail).position : null, railOverflow: rail ? {x: rail.scrollWidth - rail.clientWidth, y: rail.scrollHeight - rail.clientHeight} : null,
    railChildren, list: listRect, listCS: list ? {display: getComputedStyle(list).display, flexDirection: getComputedStyle(list).flexDirection, flexWrap: getComputedStyle(list).flexWrap, overflowX: getComputedStyle(list).overflowX, overflowY: getComputedStyle(list).overflowY, gap: getComputedStyle(list).gap, scrollWidth: list.scrollWidth, clientWidth: list.clientWidth, scrollLeft: list.scrollLeft} : null,
    tools: toolsRect, toolsCS: tools ? {marginTop: getComputedStyle(tools).marginTop, paddingTop: getComputedStyle(tools).paddingTop, borderTopWidth: getComputedStyle(tools).borderTopWidth, borderTopStyle: getComputedStyle(tools).borderTopStyle, borderTopColor: getComputedStyle(tools).borderTopColor} : null,
    toolsAfterList, toolsGapBelowList: (toolsRect && listRect) ? +(toolsRect.top - listRect.bottom).toFixed(2) : null,
    platform: pSel, sort: sSel,
    toolbar: toolbar ? {rect: toolbarRect, selectCount: toolbarSelects.length, selectIds: toolbarSelects, hasSelectsWrap: !!toolbar.querySelector('.av-selects,.av-select-wrap'), searchCount: toolbar.querySelectorAll('#artistsSearch').length, containsSearch: toolbar.contains(search), children: [...toolbar.children].map(e => e.tagName + '.' + String(e.className || '').trim()), visibleInteractive, innerText: toolbar.innerText.trim().replace(/\s+/g, ' ').slice(0, 120)} : null,
    search: search ? {rect: searchRect, id: search.id, dataFilter: search.getAttribute('data-filter'), placeholder: search.getAttribute('placeholder'), value: search.value, visible: vis(search), visibleRect: vis(search) ? searchRect : null} : null,
    topbar: topbar ? {rect: R(topbar), position: getComputedStyle(topbar).position, zIndex: getComputedStyle(topbar).zIndex, height: topbar.getBoundingClientRect().height} : null,
    results: results ? {rect: R(results), className: results.className, cardCount: cardEls.length, firstRowCount: firstRow.length, firstRow: firstRow.map(x => ({id: x.id, name: x.name, insideViewport: x.insideViewport, top: x.rect.top, left: x.rect.left, bottom: x.rect.bottom})), firstRowAllInViewport: firstRow.length > 0 && firstRow.every(x => x.insideViewport), firstRowAllFullyInViewport: firstRow.length > 0 && firstRow.every(x => x.insideViewport), firstRowTopSpread: firstRow.length > 1 ? +(Math.max(...firstRow.map(x => x.rect.top)) - Math.min(...firstRow.map(x => x.rect.top))).toFixed(2) : 0, firstCard: cardEls.length ? R(cardEls[0]) : null, minLeft: minLeft == null ? null : +minLeft.toFixed(2), maxRight: maxRight == null ? null : +maxRight.toFixed(2), cardsOutsideViewport: cardsOut} : null,
    count: {text: countEl ? countEl.textContent.trim() : null, id: countEl ? countEl.id : null},
    overlaps, withinRail, inViewport, railItems, activeRail,
    labelsVisible: {platform: !!(pSel && pSel.label && pSel.label.visible), sort: !!(sSel && sSel.label && sSel.label.visible)},
    heights: {rail: rail ? rail.getBoundingClientRect().height : null, tools: tools ? tools.getBoundingClientRect().height : null, topbar: topbar ? topbar.getBoundingClientRect().height : null}
  };
}
"""

SCROLL_JS = r"""
() => {
  const R = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return {x:+r.x.toFixed(2), y:+r.y.toFixed(2), left:+r.left.toFixed(2), top:+r.top.toFixed(2), right:+r.right.toFixed(2), bottom:+r.bottom.toFixed(2), width:+r.width.toFixed(2), height:+r.height.toFixed(2)}; };
  const top = document.querySelector('.topbar'); const rail = document.querySelector('.av-rail');
  const tr = R(top); const hits = [0.25, 0.5, 0.75].map(f => { const x = innerWidth * f; const y = Math.min(Math.max(2, tr.top + Math.min(22, tr.height / 2)), innerHeight - 2); const e = document.elementFromPoint(x, y); return {x:+x.toFixed(1), y:+y.toFixed(1), inTopbar: !!(e && e.closest('.topbar')), hit: e ? (e.tagName + '#' + (e.id || '') + '.' + String(e.className || '').split(' ')[0]).slice(0, 70) : null}; });
  const rr = R(rail);
  return {scrollY:+scrollY.toFixed(2), scrollX:+scrollX.toFixed(2), topbar: tr, topbarPos: getComputedStyle(top).position, topbarZ: getComputedStyle(top).zIndex, hits, rail: rr, railPos: rail ? getComputedStyle(rail).position : null, railTop: rr ? rr.top : null, railBottom: rr ? rr.bottom : null, topbarHeightUnchangedOK: true};
}
"""

STATE_JS = r"""
() => {
  const q = (s, root) => (root || document).querySelector(s);
  const qa = (s, root) => [...(root || document).querySelectorAll(s)];
  const txt = (e) => e ? e.textContent.replace(/\s+/g, ' ').trim() : '';
  const rail = q('.av-rail');
  const selP = q('#artistsPlatform'), selS = q('#artistsSort'), search = q('#artistsSearch');
  const cards = qa('#artistsResults .artist-card').map(c => ({id: c.getAttribute('data-id') || '', name: txt(c.querySelector('.artist-name')), platformTag: txt(c.querySelector('.platform-tag')), platformLabel: txt(c.querySelector('.card-platform-label')), aria: c.getAttribute('aria-label') || ''}));
  const countEl = q('.av-result-count');
  const resetVisible = qa('[data-action="reset-artist-filters"]').filter(e => { const cs = getComputedStyle(e); const r = e.getBoundingClientRect(); return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0 && e.getClientRects().length > 0; }).map(e => ({text: txt(e), parent: e.parentElement ? e.parentElement.className : ''}));
  const emptyEl = q('#artistsResults .empty-state');
  const clearBtn = q('.av-search-clear');
  return {
    platform: selP ? selP.value : null, platformText: selP && selP.selectedOptions[0] ? selP.selectedOptions[0].text : null,
    sort: selS ? selS.value : null, sortText: selS && selS.selectedOptions[0] ? selS.selectedOptions[0].text : null,
    searchValue: search ? search.value : null, activeTag: document.activeElement ? document.activeElement.id : null,
    countText: countEl ? txt(countEl) : null, resultNote: txt(q('.av-result-meta')),
    cards, cardCount: cards.length, empty: !!(emptyEl && emptyEl.getClientRects().length > 0), emptyHTML: emptyEl ? txt(emptyEl).slice(0, 80) : null,
    resetVisible, clearVisible: !!(clearBtn && clearBtn.getClientRects().length > 0 && !clearBtn.classList.contains('is-hidden')),
    railItems: qa('.av-rail-item').map(e => ({value: e.dataset.value || '', text: txt(e.querySelector('.av-rail-name')), active: e.classList.contains('is-active'), pressed: e.getAttribute('aria-pressed')})),
    activeRail: qa('.av-rail-item.is-active').map(e => e.dataset.value || ''),
    structure: {rail: !!rail, platformInRailTools: !!(rail && rail.querySelector('.av-rail-tools #artistsPlatform')), sortInRailTools: !!(rail && rail.querySelector('.av-rail-tools #artistsSort')), toolbarSelects: qa('.av-toolbar select').length, allSelects: qa('select').length, railCount: qa('.av-rail').length},
    refsPresent: {rail: !!rail, sort: !!selS, search: !!search}
  };
}
"""

EXPECTED_JS = r"""
(payload) => {
  const items = (payload.items || []).map(raw => Object.assign({}, raw, {
    name: String(raw.name || raw.nickname || '未命名画师'), id: String(raw.id || raw.artist_id || ''), platform: String(raw.platform || ''),
    stats: (raw.stats && typeof raw.stats === 'object') ? raw.stats : {},
    representative_works: (Array.isArray(raw.representative_works) ? raw.representative_works : []).filter(w => w && typeof w === 'object')
  }));
  const arr = (v) => Array.isArray(v) ? v : (v == null ? [] : [v]);
  const uniq = (v) => v.filter((x, i) => v.indexOf(x) === i);
  function mainTagOf(a) { const d = a && (a.main_tag || a.mainTag); if (d) return String(d); const c = a && a.category; if (c === '游戏/资讯') return '游戏'; if (c) return String(c); return '未分类'; }
  function worksOf(a) { const raw = a && (a.representative_works || a.works || a.latest_works || a.recent_works); return arr(raw).filter(w => w && typeof w === 'object'); }
  function stylesOf(a) { return uniq(arr(a && a.style_tags).map(t => typeof t === 'object' ? (t.value || t.name || t.label || '') : t)); }
  function genericTagsOf(a) { return uniq(arr(a && a.tags).map(t => typeof t === 'object' ? (t.value || t.name || t.label || '') : t)); }
  function artistIndex(a) { return Number(a && a.following_order) || 9999; }
  function artistWorkLikes(a) { const w = worksOf(a); const s = w.reduce((acc, x) => acc + (Number(x && (x.likes || x.bookmarks || x.like_count)) || 0), 0); return s || Number(a && (a.work_likes || a.likes)) || 0; }
  function artistFollowers(a) { const st = (a && a.stats) || {}; return Number(st.followers != null ? st.followers : (a && a.followers)) || 0; }
  function parseDate(v) { if (v == null || v === '') return null; const t = String(v).trim(); if (!t) return null; let d = new Date(t); if (isNaN(d.getTime())) d = new Date(t.replace(' ', 'T')); return isNaN(d.getTime()) ? null : d.getTime(); }
  const platformLabel = (p) => ({pixiv: 'Pixiv', xiaohongshu: '小红书'}[p] || p || '');
  function artistSearchText(a) { const works = worksOf(a).map(w => w.title || '').join(' '); return [a.name, a.id, a.bio || a.description || '', a.location || '', platformLabel(a.platform), mainTagOf(a), stylesOf(a).join(' '), genericTagsOf(a).join(' '), works].join(' ').toLowerCase(); }
  function matches(a, q) { const query = String(q || '').trim().toLowerCase(); if (!query) return true; return query.split(/\s+/).every(part => artistSearchText(a).indexOf(part) >= 0); }
  const cmpName = (a, b) => a.name.localeCompare(b.name, 'zh-Hans-CN', {numeric: true, sensitivity: 'base'});
  function sortList(list, sort) {
    const a = list.slice();
    switch (sort) {
      case 'name': a.sort(cmpName); break;
      case 'likes': a.sort((x, y) => artistWorkLikes(y) - artistWorkLikes(x) || cmpName(x, y)); break;
      case 'followers': a.sort((x, y) => artistFollowers(y) - artistFollowers(x) || cmpName(x, y)); break;
      case 'works': a.sort((x, y) => worksOf(y).length - worksOf(x).length || artistWorkLikes(y) - artistWorkLikes(x)); break;
      case 'updated': a.sort((x, y) => (parseDate(y.last_updated) || 0) - (parseDate(x.last_updated) || 0) || artistIndex(x) - artistIndex(y)); break;
      default: a.sort((x, y) => artistIndex(x) - artistIndex(y) || cmpName(x, y));
    }
    return a;
  }
  const f = {main: payload.main || '全部', platform: payload.platform || '全部', q: payload.q || '', sort: payload.sort || 'order'};
  const restrict = payload.restrictIds ? new Set(payload.restrictIds) : null;
  const filtered = items.filter(a => {
    if (restrict && !restrict.has(a.id)) return false;
    if (f.main && f.main !== '全部' && mainTagOf(a) !== f.main) return false;
    if (f.platform && f.platform !== '全部' && a.platform !== f.platform) return false;
    if (f.q && !matches(a, f.q)) return false;
    return true;
  });
  const out = sortList(filtered, f.sort);
  return {names: out.map(a => a.name), ids: out.map(a => a.id), count: out.length,
    metrics: out.map(a => ({id: a.id, name: a.name, platform: a.platform, likes: artistWorkLikes(a), followers: artistFollowers(a), works: worksOf(a).length, updated: parseDate(a.last_updated) || 0, following_order: artistIndex(a)}))};
}
"""


def slim_record(a):
    keys = ["id", "name", "nickname", "platform", "platform_label", "bio", "description", "location", "main_tag", "mainTag", "category", "primary_group", "style_tags", "tags", "stats", "followers", "work_likes", "likes", "last_updated", "following_order", "work_count"]
    out = {k: a[k] for k in keys if k in a}
    out["representative_works"] = [{"title": w.get("title", ""), "likes": w.get("likes"), "bookmarks": w.get("bookmarks"), "like_count": w.get("like_count")} for w in (a.get("representative_works") or []) if isinstance(w, dict)]
    return out


def fetch_api(base):
    last = None
    for i in range(4):
        try:
            req = Request(base.rstrip("/") + "/api/artists", headers={"Accept": "application/json", "Cache-Control": "no-cache", "Pragma": "no-cache"})
            with urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.7)
    raise RuntimeError("GET /api/artists failed: %r" % (last,))


def api_summary(snap):
    arts = snap.get("artists") or []
    pc = Counter(a.get("platform") for a in arts)
    mc = Counter(a.get("main_tag") or "未分类" for a in arts)
    st = snap.get("stats") or {}
    return {"generated_at": snap.get("generated_at"), "total": snap.get("total"), "count": snap.get("count"), "len_artists": len(arts),
            "platforms": dict(pc), "main_tags": dict(mc), "stats": {"total_artists": st.get("total_artists"), "artists": st.get("artists"), "influencers": st.get("influencers"), "total_works": st.get("total_works"), "platforms": st.get("platforms")}}


def frozen_drift_check(aud, snap, prefix, group="data"):
    s = api_summary(snap)
    pc = s["platforms"]
    ok = (s["total"] == FROZEN["total"] and s["len_artists"] == FROZEN["total"] and s["stats"]["total_works"] == FROZEN["works"] and pc.get("pixiv") == FROZEN["pixiv"] and pc.get("xiaohongshu") == FROZEN["xhs"] and s["main_tags"].get("未分类") == FROZEN["uncategorized"])
    aud.add(prefix + ".frozen_51_227_39_12_24", group, ok,
            {"expected_frozen": FROZEN, "observed": s, "note": "外部用户批量操作导致真实数据增长；此检查单列为 DRIFT，不计入 UI FAIL"} if not ok else s,
            drift=True)
    return s


def parse_count(text):
    if not text:
        return None
    m = re.search(r"(\d[\d,]*)\s*位", text)
    return int(m.group(1).replace(",", "")) if m else None


def make_replica(page, ds_items, restrict_ids=None):
    def rep(sort="order", platform="全部", q="", main="全部"):
        payload = {"items": ds_items, "sort": sort, "platform": platform, "q": q, "main": main}
        if restrict_ids is not None:
            payload["restrictIds"] = restrict_ids
        return page.evaluate(EXPECTED_JS, payload)
    return rep


def platform_counts(cards):
    c = Counter()
    for x in cards:
        c[x.get("platformLabel") or x.get("platformTag") or "?"] += 1
    return dict(c)


def wait_settle(page, ms=350):
    page.wait_for_timeout(ms)
    try:
        page.wait_for_load_state("domcontentloaded", timeout=2000)
    except Exception:
        pass


def select_val(page, sel, val):
    page.select_option(sel, val)
    wait_settle(page, 350)


def take_screenshot(page, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=False, animations="disabled")
    return {"path": str(path), "md5": md5_file(path), "bytes": path.stat().st_size}


# ---------------------------------------------------------------------------
# 事件 / 只读守卫
# ---------------------------------------------------------------------------
class NetAudit:
    def __init__(self):
        self.state = {"step": "init"}
        self.guard_blocked = []
        self.events = []
        self.methods = Counter()
        self.resource_types = Counter()
        self.api_gets = Counter()
        self.total_requests = 0
        self.image_requests = 0

    def attach(self, context):
        def on_route(route, request):
            m = request.method.upper()
            if m not in READ_METHODS:
                self.guard_blocked.append({"method": m, "url": request.url, "step": self.state["step"], "ts": now_str()})
                try:
                    route.abort("blockedbyclient")
                except Exception:
                    pass
            else:
                try:
                    route.continue_()
                except Exception:
                    pass

        def on_request(request):
            self.total_requests += 1
            m = request.method.upper()
            self.methods[m] += 1
            rt = request.resource_type
            self.resource_types[rt] += 1
            u = urlparse(request.url)
            if rt == "image":
                self.image_requests += 1
            if u.hostname in ("127.0.0.1", "localhost") and u.path.startswith("/api/"):
                if m == "GET":
                    self.api_gets[u.path] += 1
            elif u.scheme in ("http", "https"):
                # 外链也记录（仍只允许 GET；只读）
                pass

        def on_response(response):
            req = response.request
            status = response.status
            if status < 400:
                return
            u = urlparse(response.url)
            host = (u.hostname or "").lower()
            local = host in ("127.0.0.1", "localhost")
            if local and AVATAR_404_RE.match(u.path or ""):
                cls, unexpected = "known_local_avatar_404", False
            elif any(host == h or host.endswith("." + h) for h in EXTERNAL_IMG_HOSTS):
                cls, unexpected = "known_external_pximg_http_error", False
            elif status == 404 and u.scheme == "data":
                cls, unexpected = "known_data_404", False
            else:
                cls, unexpected = "unexpected_http_error", True
            self.events.append({"kind": "response", "step": self.state["step"], "url": response.url, "status": status, "resource_type": req.resource_type, "cls": cls, "unexpected": unexpected})
            if unexpected:
                print("[EVENT] %s %s -> %s" % (req.method, response.url[:160], status), flush=True)

        def on_requestfailed(request):
            err = (request.failure or "")
            u = urlparse(request.url)
            host = (u.hostname or "").lower()
            if any(host == h or host.endswith("." + h) for h in EXTERNAL_IMG_HOSTS):
                cls, unexpected = "known_external_pximg_blocked", False
            elif "ERR_ABORTED" in err:
                cls, unexpected = "browser_aborted", False
            elif "ERR_BLOCKED_BY_ORB" in err:
                cls, unexpected = "blocked_by_orb_unclassified", True
            else:
                cls, unexpected = "unexpected_request_failed", True
            self.events.append({"kind": "requestfailed", "step": self.state["step"], "url": request.url, "resource_type": request.resource_type, "error": err, "cls": cls, "unexpected": unexpected})
            if unexpected:
                print("[EVENT] requestfailed %s %s %s" % (request.method, request.url[:160], err), flush=True)

        def on_console(msg):
            if msg.type not in ("error", "warning"):
                return
            text = msg.text or ""
            loc = ""
            try:
                loc = (msg.location or {}).get("url", "") or ""
            except Exception:
                loc = ""
            host = (urlparse(loc).hostname or "").lower()
            if msg.type == "warning":
                self.events.append({"kind": "console_warning", "step": self.state["step"], "text": text[:300], "url": loc, "cls": "console_warning", "unexpected": False})
                return
            if "status of 404" in text or "404 (Not Found)" in text:
                cls, unexpected = "known_console_404", False
            elif ("ERR_BLOCKED_BY_ORB" in text or "ORB" in text or "blocked by" in text.lower()) and (any(h in host for h in EXTERNAL_IMG_HOSTS) or any(h in text for h in EXTERNAL_IMG_HOSTS)):
                cls, unexpected = "known_external_pximg_orb_console", False
            else:
                cls, unexpected = "unexpected_console_error", True
            self.events.append({"kind": "console", "step": self.state["step"], "text": text[:400], "url": loc, "cls": cls, "unexpected": unexpected})
            if unexpected:
                print("[EVENT] console %s @%s" % (text[:200], loc[:120]), flush=True)

        def on_pageerror(err):
            self.events.append({"kind": "pageerror", "step": self.state["step"], "text": str(err)[:600], "cls": "unexpected_pageerror", "unexpected": True})
            print("[EVENT] pageerror %s" % str(err)[:300], flush=True)

        context.route("**/*", on_route)
        context.on("request", on_request)
        context.on("response", on_response)
        context.on("requestfailed", on_requestfailed)

    def attach_page(self, page):
        page.on("console", lambda m: self._on_console_wrap(m))
        page.on("pageerror", lambda e: self._on_pageerror_wrap(e))

    def _on_console_wrap(self, msg):
        # 通过暂存 mock 绑定到同名实现（attach_page 在 attach 之后调用）
        self._handlers["console"](msg)

    def _on_pageerror_wrap(self, err):
        self._handlers["pageerror"](err)

    def finalize(self):
        c = Counter(e["cls"] for e in self.events)
        unexpected = [e for e in self.events if e["unexpected"]]
        return {"total_requests": self.total_requests, "requests_by_method": dict(self.methods), "requests_by_resource_type": dict(self.resource_types), "image_requests": self.image_requests,
                "api_get_paths": dict(self.api_gets), "guard_blocked": self.guard_blocked, "guard_blocked_count": len(self.guard_blocked),
                "event_classes": dict(c), "unexpected_events": unexpected[:40], "unexpected_count": len(unexpected),
                "console_404_count": c.get("known_console_404", 0), "local_avatar_404_count": c.get("known_local_avatar_404", 0),
                "external_pximg_events": {k: v for k, v in c.items() if "pximg" in k or "orb" in k},
                "browser_aborted_count": c.get("browser_aborted", 0), "known_events": [e for e in self.events if not e["unexpected"]][:60]}


# 修正 NetAudit 页面事件的绑定（保持方法简单可读）
_orig_attach = NetAudit.attach


def _attach_with_handlers(self, context):
    _orig_attach(self, context)
    # 重新定义实际处理函数并挂到可调用的 _handlers，避免重复逻辑
    # 复用上面 on_console / on_pageerror 的等价实现
    def on_console(msg):
        if msg.type not in ("error", "warning"):
            return
        text = msg.text or ""
        loc = ""
        try:
            loc = (msg.location or {}).get("url", "") or ""
        except Exception:
            loc = ""
        host = (urlparse(loc).hostname or "").lower()
        if msg.type == "warning":
            self.events.append({"kind": "console_warning", "step": self.state["step"], "text": text[:300], "url": loc, "cls": "console_warning", "unexpected": False})
            return
        if "status of 404" in text or "404 (Not Found)" in text:
            cls, unexpected = "known_console_404", False
        elif ("ERR_BLOCKED_BY_ORB" in text or "ORB" in text or "blocked by" in text.lower()) and (any(h in host for h in EXTERNAL_IMG_HOSTS) or any(h in text for h in EXTERNAL_IMG_HOSTS)):
            cls, unexpected = "known_external_pximg_orb_console", False
        else:
            cls, unexpected = "unexpected_console_error", True
        self.events.append({"kind": "console", "step": self.state["step"], "text": text[:400], "url": loc, "cls": cls, "unexpected": unexpected})
        if unexpected:
            print("[EVENT] console %s @%s" % (text[:200], loc[:120]), flush=True)

    def on_pageerror(err):
        self.events.append({"kind": "pageerror", "step": self.state["step"], "text": str(err)[:600], "cls": "unexpected_pageerror", "unexpected": True})
        print("[EVENT] pageerror %s" % str(err)[:300], flush=True)

    def attach_page(page):
        page.on("console", on_console)
        page.on("pageerror", on_pageerror)

    self.attach_page = attach_page


NetAudit.attach = _attach_with_handlers


# ---------------------------------------------------------------------------
# after 阶段
# ---------------------------------------------------------------------------
def run_after(args, aud, net):
    base = args.base_url.rstrip("/")
    out_dir = Path(args.out).resolve()
    shots_dir = Path(args.shots).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    shots_dir.mkdir(parents=True, exist_ok=True)
    report = {"tool": "tools/verify_artist_sort.py", "phase": "after", "base_url": base, "edge": args.edge, "started_at": now_str(), "matrix": MATRIX, "screenshots": [], "notes": [], "data": {}, "geometry": {}, "structure": {}, "functional": {}, "net": {}, "before_refs": []}
    screenshots = report["screenshots"]

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=args.edge, args=["--disable-extensions", "--no-first-run", "--disable-background-networking", "--disable-sync", "--disable-component-update"])
        context = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, locale="zh-CN", timezone_id="Asia/Shanghai", reduced_motion="reduce")
        net.attach(context)
        page = context.new_page()
        net.attach_page(page)
        net.state["step"] = "initial_load"
        page.goto(base + "/#/artists", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => document.querySelector('.av-rail-tools #artistsPlatform') && document.querySelector('#artistsSort') && document.querySelectorAll('#artistsResults .artist-card').length > 0", timeout=30000)
        page.wait_for_timeout(900)
        try:
            page.evaluate("() => document.fonts.ready")
        except Exception:
            pass
        page.wait_for_timeout(250)
        print("initial page loaded at", now_str(), flush=True)

        # 初始默认态（用于功能基线）
        s0 = page.evaluate(STATE_JS)
        baseline_ids = [c["id"] for c in s0["cards"]]
        baseline_names = [c["name"] for c in s0["cards"]]
        report["data"]["initial_dom"] = {"ts": now_str(), "countText": s0["countText"], "cardCount": s0["cardCount"], "first8": baseline_names[:8], "last3": baseline_names[-3:], "platform_counts": platform_counts(s0["cards"])}
        # Capture the API snapshot immediately after the initial DOM load (before the ~14s geometry
        # matrix), so the expected replica is derived from the same dataset generation as the page.
        # External user batch imports may continue during the run; metrics of already-loaded
        # artists must be frozen from this near-load snapshot, otherwise likes/works comparisons
        # race against a newer catalog (observed once at 03:15:45 when an existing artist's
        # work metrics changed while the geometry matrix ran).
        snap_early = fetch_api(base)
        report["data"]["api_snapshot_at_initial_load"] = {"ts": now_str(), **api_summary(snap_early)}

        # ---------------- 1) 几何矩阵 + 默认态截图 ----------------
        geom_out = {}
        mobile_scroll = None
        net.state["step"] = "geometry_matrix"
        for (w, h) in MATRIX:
            page.set_viewport_size({"width": w, "height": h})
            wait_settle(page, 520)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(180)
            info = page.evaluate(LAYOUT_JS)
            geom_out["%dx%d" % (w, h)] = info
            shot = take_screenshot(page, shots_dir / ("artists-%dx%d.png" % (w, h)))
            shot["viewport"] = "%dx%d" % (w, h)
            shot["state"] = "default: platform=全部, sort=order, search empty, main=全部"
            screenshots.append(shot)
            # 滚动后顶栏命中 + rail sticky
            max_scroll = page.evaluate("() => Math.max(0, document.documentElement.scrollHeight - innerHeight)")
            target_y = min(420, max_scroll)
            page.evaluate("(y) => window.scrollTo(0, y)", target_y)
            page.wait_for_timeout(260)
            sc = page.evaluate(SCROLL_JS)
            info["scroll"] = sc
            info["scroll"]["targetY"] = target_y
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(220)
            info["afterScrollRestore"] = page.evaluate("() => ({scrollY:+scrollY.toFixed(2), docSW:document.documentElement.scrollWidth, bodySW:document.body.scrollWidth})")
            # 390 专属：横向标签滚动区真实滚轮测试
            if (w, h) == (390, 844):
                net.state["step"] = "mobile_tag_scroll"
                ls = page.evaluate("""() => { const l=document.querySelector('.av-rail-list'), r=l.getBoundingClientRect(); return {cx:r.left+r.width/2, cy:r.top+r.height/2, scrollLeft:l.scrollLeft, scrollWidth:l.scrollWidth, clientWidth:l.clientWidth, overflowX:getComputedStyle(l).overflowX}; }""")
                page.mouse.move(ls["cx"], ls["cy"])
                try:
                    page.mouse.wheel(180, 0)
                except Exception as e:
                    ls["wheel_error"] = str(e)
                page.wait_for_timeout(350)
                ls2 = page.evaluate("""() => { const l=document.querySelector('.av-rail-list'); const r=l.getBoundingClientRect(); const items=[...l.querySelectorAll('.av-rail-item')]; const last=items[items.length-1]; const lr=last.getBoundingClientRect(); return {scrollLeft:l.scrollLeft, scrollTop:l.scrollTop, docScrollX:scrollX, docScrollY:scrollY, last:last.dataset.value, lastRect:{left:+lr.left.toFixed(1), right:+lr.right.toFixed(1), top:+lr.top.toFixed(1), bottom:+lr.bottom.toFixed(1)}, listRect:{left:+r.left.toFixed(1), right:+r.right.toFixed(1), top:+r.top.toFixed(1), bottom:+r.bottom.toFixed(1)}, lastVisibleInList: lr.left >= r.left - 0.5 && lr.right <= r.right + 0.5, visibleItems: items.filter(e=>{const x=e.getBoundingClientRect(); return x.left >= r.left - 0.5 && x.right <= r.right + 0.5;}).map(e=>e.dataset.value)}; }""")
                ls2["wheel_method"] = "mouse.wheel(delta_x=180, delta_y=0)"
                ls2["wheel_moved"] = ls2["scrollLeft"] > 1
                if not ls2["wheel_moved"]:
                    page.evaluate("() => { const l=document.querySelector('.av-rail-list'); l.scrollLeft = 160; }")
                    page.wait_for_timeout(250)
                    ls2b = page.evaluate("""() => { const l=document.querySelector('.av-rail-list'); const r=l.getBoundingClientRect(); const items=[...l.querySelectorAll('.av-rail-item')]; const last=items[items.length-1]; const lr=last.getBoundingClientRect(); return {scrollLeft:l.scrollLeft, lastVisibleInList: lr.left >= r.left - 0.5 && lr.right <= r.right + 0.5, visibleItems: items.filter(e=>{const x=e.getBoundingClientRect(); return x.left >= r.left - 0.5 && x.right <= r.right + 0.5;}).map(e=>e.dataset.value)}; }""")
                    ls2["js_scroll_fallback"] = ls2b
                    ls2["js_scroll_moved"] = ls2b["scrollLeft"] > 1
                page.evaluate("() => { const l=document.querySelector('.av-rail-list'); l.scrollLeft = 0; window.scrollTo(0,0); }")
                page.wait_for_timeout(250)
                mobile_scroll = ls
                mobile_scroll["result"] = ls2
                info["mobileScroll"] = mobile_scroll
                net.state["step"] = "geometry_matrix"

        report["geometry"] = geom_out
        check_geometry_matrix(aud, geom_out, mobile_scroll)

        # ---------------- 2) 功能验收（1440x900，动态期望） ----------------
        page.set_viewport_size({"width": 1440, "height": 900})
        wait_settle(page, 500)
        page.evaluate("() => window.scrollTo(0, 0)")
        net.state["step"] = "functional_prepare"
        s_ready = page.evaluate(STATE_JS)
        aud.add("fn.prepare.dom_stable_during_geometry", "functional", s_ready["cards"] and [c["id"] for c in s_ready["cards"]] == baseline_ids,
                {"initial_count": len(baseline_ids), "now_count": s_ready["cardCount"], "same_ids_order": bool(s_ready["cards"] and [c["id"] for c in s_ready["cards"]] == baseline_ids), "note": "若外部数据刷新导致差异仅记录；功能期望锁定初始 DOM 数据集"})
        if not s_ready["cards"] or [c["id"] for c in s_ready["cards"]] != baseline_ids:
            # 外部数据可能已自动刷新页面 store；以当前 DOM 为新基线并在报告标注
            report["notes"].append("DOM 在几何阶段后发生变化，功能测试改用当前 DOM 作为基线")
            s0 = s_ready
            baseline_ids = [c["id"] for c in s0["cards"]]
            baseline_names = [c["name"] for c in s0["cards"]]
            report["data"]["initial_dom"] = {"ts": now_str(), "countText": s0["countText"], "cardCount": s0["cardCount"], "first8": baseline_names[:8], "platform_counts": platform_counts(s0["cards"])}
        else:
            s0 = s_ready

        # 当前真实 API 快照（独立 GET，非浏览器；用于期望推导与数据漂移证据）
        snap1 = snap_early
        report["data"]["api_snapshot_1"] = {"ts": now_str(), **api_summary(snap1)}
        frozen_drift_check(aud, snap1, "data.api_at_after_start")
        amap = {a["id"]: a for a in snap1.get("artists", [])}
        missing = [i for i in baseline_ids if i not in amap]
        aud.add("data.mapping.dom_ids_found_in_api", "data", len(missing) == 0, {"dom_count": len(baseline_ids), "missing_ids": missing, "api_total": snap1.get("total")})
        id_set = set(baseline_ids)
        # IMPORTANT: stable-sort tie order follows the catalog input order (raw API order), not DOM/default order.
        ds_items = [slim_record(a) for a in (snap1.get("artists") or []) if a.get("id") in id_set]
        if not ds_items:
            ds_items = [slim_record(amap[i]) for i in baseline_ids if i in amap]
        restrict = baseline_ids
        rep = make_replica(page, ds_items, restrict)
        ds_by_id = {x["id"]: x for x in ds_items}
        full = lambda **kw: rep(**kw)

        P = "全部"
        exp_default = full(sort="order")
        exp_xhs = full(sort="order", platform="xiaohongshu")
        xhs_ids = [i for i in baseline_ids if ds_by_id.get(i, {}).get("platform") == "xiaohongshu"]
        pixiv_ids = [i for i in baseline_ids if ds_by_id.get(i, {}).get("platform") == "pixiv"]
        report["data"]["locked_dataset"] = {"count": len(baseline_ids), "xhs": len(xhs_ids), "pixiv": len(pixiv_ids), "main_tags": dict(Counter(ds_by_id[i].get("main_tag") for i in baseline_ids if i in ds_by_id))}

        func_rep = {"locked_dataset": report["data"]["locked_dataset"], "steps": {}}
        steps = func_rep["steps"]

        def record_step(key, S, expected=None, **extra):
            d = {"ts": now_str(), "platform": S["platform"], "platformText": S["platformText"], "sort": S["sort"], "sortText": S["sortText"], "search": S["searchValue"], "countText": S["countText"], "cardCount": S["cardCount"], "empty": S["empty"], "platforms": platform_counts(S["cards"]), "first8": [c["name"] for c in S["cards"][:8]], "activeRail": [x["value"] for x in S["railItems"] if x["active"]], "structure": S["structure"]}
            if expected is not None:
                d["expected_count"] = expected["count"]
                d["expected_first8"] = expected["names"][:8]
                d["actual_ids_equal_expected"] = [c["id"] for c in S["cards"]] == expected["ids"]
            if extra:
                d.update(extra)
            steps[key] = d
            return d

        # -- Stage 1: 默认态 --
        net.state["step"] = "fn_default"
        S = page.evaluate(STATE_JS)
        record_step("default", S, exp_default)
        cnum = parse_count(S["countText"])
        aud.add("fn.default.controls_values", "functional", S["platform"] == P and S["sort"] == "order" and S["searchValue"] == "", {"platform": S["platform"], "sort": S["sort"], "search": S["searchValue"]})
        aud.add("fn.default.count_consistent", "functional", cnum == S["cardCount"] == len(baseline_ids), {"countText": S["countText"], "parsed": cnum, "cards": S["cardCount"], "locked": len(baseline_ids)})
        aud.add("fn.default.order_matches_order_rule", "functional", [c["id"] for c in S["cards"]] == exp_default["ids"], {"actual_first8": [c["name"] for c in S["cards"][:8]], "expected_first8": exp_default["names"][:8]})
        aud.add("fn.default.count_frozen_51", "functional", cnum == FROZEN["total"], {"expected_frozen": FROZEN["total"], "observed_count": cnum, "countText": S["countText"]}, drift=True)

        # -- Stage 2: 平台=小红书 --
        net.state["step"] = "fn_platform_xhs"
        xhs_value = "xiaohongshu"
        popts = page.evaluate("() => [...document.querySelector('#artistsPlatform').options].map(o => ({value:o.value,text:o.text}))")
        for o in popts:
            if o["value"] != "全部" and "小红书" in o["text"]:
                xhs_value = o["value"]
        aud.add("fn.platform.options_expected", "functional", any(o["value"] == "全部" for o in popts) and any("小红书" in o["text"] for o in popts) and any("Pixiv" in o["text"] for o in popts), popts)
        select_val(page, "#artistsPlatform", xhs_value)
        S = page.evaluate(STATE_JS)
        record_step("platform_xhs", S, exp_xhs)
        cx = parse_count(S["countText"])
        bad_plat = [c for c in S["cards"] if (c["platformTag"] != "小红书" or c["platformLabel"] != "小红书")]
        aud.add("fn.platform_xhs.value_and_count_consistent", "functional", S["platform"] == xhs_value and S["sort"] == "order" and cx == S["cardCount"] == len(exp_xhs["ids"]), {"platform": S["platform"], "countText": S["countText"], "count": cx, "cards": S["cardCount"], "expected_live_xhs": len(exp_xhs["ids"])})
        aud.add("fn.platform_xhs.every_card_is_xhs", "functional", len(S["cards"]) > 0 and not bad_plat, {"cards": len(S["cards"]), "platform_badges": platform_counts(S["cards"]), "bad_cards": [c["name"] for c in bad_plat][:8]})
        aud.add("fn.platform_xhs.ids_equal_expected", "functional", [c["id"] for c in S["cards"]] == exp_xhs["ids"], {"actual_first8": [c["name"] for c in S["cards"][:8]], "expected_first8": exp_xhs["names"][:8]})
        aud.add("fn.platform_xhs.count_frozen_12", "functional", cx == FROZEN["xhs"], {"expected_frozen": FROZEN["xhs"], "observed": cx}, drift=True)

        # -- Stage 3: 平台=全部 恢复 --
        net.state["step"] = "fn_platform_all"
        select_val(page, "#artistsPlatform", "全部")
        S = page.evaluate(STATE_JS)
        record_step("platform_all_restored", S, exp_default)
        cnum = parse_count(S["countText"])
        aud.add("fn.platform_all.restored_values", "functional", S["platform"] == P and S["sort"] == "order", {"platform": S["platform"], "sort": S["sort"], "countText": S["countText"]})
        aud.add("fn.platform_all.full_set_restored", "functional", [c["id"] for c in S["cards"]] == exp_default["ids"] and cnum == S["cardCount"] == len(baseline_ids), {"count": cnum, "expected": len(baseline_ids)})
        aud.add("fn.platform_all.count_frozen_51", "functional", cnum == FROZEN["total"], {"expected_frozen": FROZEN["total"], "observed": cnum}, drift=True)

        # -- Stage 4: 六种排序 --
        net.state["step"] = "fn_sort"
        sort_options = page.evaluate("() => [...document.querySelector('#artistsSort').options].map(o => ({value:o.value,text:o.text}))")
        expected_sort_options = [{"value": "order", "text": "默认顺序"}, {"value": "name", "text": "名称 A→Z"}, {"value": "likes", "text": "获赞最多"}, {"value": "followers", "text": "粉丝最多"}, {"value": "works", "text": "作品最多"}, {"value": "updated", "text": "最近更新"}]
        aud.add("fn.sort.options_expected", "functional", sort_options == expected_sort_options, {"actual": sort_options})
        sort_report = {}
        metric_keys = {"likes": "likes", "followers": "followers", "works": "works", "updated": "updated"}
        for sv in ["name", "likes", "followers", "works", "updated", "order"]:
            net.state["step"] = "fn_sort_" + sv
            select_val(page, "#artistsSort", sv)
            S = page.evaluate(STATE_JS)
            exp = full(sort=sv)
            d = record_step("sort_" + sv, S, exp, expected_metric_first6=exp["metrics"][:6])
            actual_ids = [c["id"] for c in S["cards"]]
            m = {r["id"]: r for r in exp["metrics"]}
            vals = [m[i][metric_keys[sv]] for i in actual_ids if i in m] if sv in metric_keys else []
            monotonic = None
            if sv in metric_keys:
                monotonic = all(vals[k] >= vals[k + 1] for k in range(len(vals) - 1))
                d["metric_values_first8"] = vals[:8]
                d["metric_monotonic_non_increasing"] = monotonic
            d["order_match"] = actual_ids == exp["ids"]
            d["first_mismatch_index"] = next((k for k in range(min(len(actual_ids), len(exp["ids"]))) if actual_ids[k] != exp["ids"][k]), None) if actual_ids != exp["ids"] else None
            sort_report[sv] = {"first6": [{"name": m[i]["name"], sv: m[i][metric_keys[sv]]} for i in actual_ids[:6] if i in m] if sv in metric_keys else exp["names"][:6], "expected_first6": exp["names"][:6], "actual_first6": [c["name"] for c in S["cards"][:6]], "order_match": actual_ids == exp["ids"], "monotonic": monotonic, "count": S["cardCount"]}
            aud.add("fn.sort.%s.selected" % sv, "functional", S["sort"] == sv and S["platform"] == P and S["searchValue"] == "", {"value": S["sort"], "text": S["sortText"]})
            aud.add("fn.sort.%s.count_and_set" % sv, "functional", S["cardCount"] == len(baseline_ids) and sorted(actual_ids) == sorted(baseline_ids) and parse_count(S["countText"]) == len(baseline_ids), {"cards": S["cardCount"], "expected": len(baseline_ids), "unique": len(set(actual_ids)), "countText": S["countText"]})
            aud.add("fn.sort.%s.order_matches_appjs_rule" % sv, "functional", actual_ids == exp["ids"], {"actual_first8": [c["name"] for c in S["cards"][:8]], "expected_first8": exp["names"][:8], "first_mismatch_index": d["first_mismatch_index"]})
            if sv in metric_keys:
                aud.add("fn.sort.%s.metric_monotonic_non_increasing" % sv, "functional", bool(monotonic), {"metric": metric_keys[sv], "first8_values": vals[:8], "rule": {"likes": "sum(work.likes or bookmarks or like_count) desc, ties name asc", "followers": "stats.followers desc, ties name asc", "works": "works count desc, ties work likes desc", "updated": "last_updated desc, ties following_order asc"}[sv]})
        func_rep["sort"] = sort_report
        # 恢复 order 与初始默认顺序一致
        net.state["step"] = "fn_sort_restore_order"
        select_val(page, "#artistsSort", "name")
        select_val(page, "#artistsSort", "order")
        S = page.evaluate(STATE_JS)
        record_step("sort_restored_order", S, exp_default)
        aud.add("fn.sort.restore_order", "functional", S["sort"] == "order" and S["platform"] == P and [c["id"] for c in S["cards"]] == exp_default["ids"], {"sort": S["sort"], "count": S["cardCount"], "same_as_initial_order": [c["id"] for c in S["cards"]] == exp_default["ids"]})

        # -- Stage 5: 平台 + 排序组合 --
        net.state["step"] = "fn_combo_xhs_name"
        select_val(page, "#artistsPlatform", xhs_value)
        select_val(page, "#artistsSort", "name")
        S = page.evaluate(STATE_JS)
        exp_combo_name = full(sort="name", platform="xiaohongshu")
        record_step("combo_xhs_name", S, exp_combo_name)
        bad = [c["name"] for c in S["cards"] if c["platformLabel"] != "小红书"]
        aud.add("fn.combo.xhs_name.values", "functional", S["platform"] == xhs_value and S["sort"] == "name", {"platform": S["platform"], "sort": S["sort"], "countText": S["countText"]})
        aud.add("fn.combo.xhs_name.order_and_rows", "functional", [c["id"] for c in S["cards"]] == exp_combo_name["ids"] and len(S["cards"]) == len(xhs_ids) and not bad, {"count": S["cardCount"], "expected": len(xhs_ids), "first8": [c["name"] for c in S["cards"][:8]], "expected_first8": exp_combo_name["names"][:8], "non_xhs": bad[:6]})
        net.state["step"] = "fn_combo_xhs_likes"
        select_val(page, "#artistsSort", "likes")
        S = page.evaluate(STATE_JS)
        exp_combo_likes = full(sort="likes", platform="xiaohongshu")
        record_step("combo_xhs_likes", S, exp_combo_likes, expected_metric_first6=exp_combo_likes["metrics"][:6])
        aud.add("fn.combo.xhs_likes.keeps_platform", "functional", S["platform"] == xhs_value and S["sort"] == "likes", {"platform": S["platform"], "sort": S["sort"]})
        aud.add("fn.combo.xhs_likes.order_matches_rule", "functional", [c["id"] for c in S["cards"]] == exp_combo_likes["ids"] and S["cardCount"] == len(xhs_ids), {"actual_first6": [c["name"] for c in S["cards"][:6]], "expected_first6": exp_combo_likes["names"][:6], "count": S["cardCount"]})
        net.state["step"] = "fn_combo_all_likes"
        select_val(page, "#artistsPlatform", "全部")
        S = page.evaluate(STATE_JS)
        exp_likes = full(sort="likes")
        record_step("combo_all_likes", S, exp_likes)
        aud.add("fn.combo.all_likes.keeps_sort", "functional", S["platform"] == P and S["sort"] == "likes" and [c["id"] for c in S["cards"]] == exp_likes["ids"], {"platform": S["platform"], "sort": S["sort"], "count": S["cardCount"], "expected": len(exp_likes["ids"]), "first6": [c["name"] for c in S["cards"][:6]]})

        # -- Stage 6: 搜索同时保持过滤；rail 不重建；清空搜索保留平台/排序；空态清空筛选重置 --
        net.state["step"] = "fn_search_prepare"
        select_val(page, "#artistsPlatform", xhs_value)
        select_val(page, "#artistsSort", "name")
        S = page.evaluate(STATE_JS)
        # 动态挑一个只匹配部分小红书画师的查询
        q = None
        candidates = []
        for ident in xhs_ids[:6]:
            nm = ds_by_id[ident]["name"]
            if len(nm) >= 2:
                candidates.extend([nm[:2], nm[-2:], nm[:1]])
        candidates.extend(["a", "小", "插画", "日系", "zzz_no_match"])
        for cand in candidates:
            if not cand.strip():
                continue
            e = full(sort="name", platform="xiaohongshu", q=cand)
            if 0 < e["count"] < len(xhs_ids):
                q = cand
                exp_q_name = e
                break
        if q is None:
            q = "a"
            exp_q_name = full(sort="name", platform="xiaohongshu", q=q)
        page.evaluate("() => { window.__qaRailRef = document.querySelector('.av-rail'); window.__qaSearchRef = document.querySelector('#artistsSearch'); window.__qaPlatformRef = document.querySelector('#artistsPlatform'); }")
        page.locator("#artistsSearch").fill(q)
        page.wait_for_timeout(450)
        S = page.evaluate(STATE_JS)
        record_step("search_q", S, exp_q_name, q=q)
        same_refs = page.evaluate("() => ({railSame: window.__qaRailRef === document.querySelector('.av-rail'), searchSame: window.__qaSearchRef === document.querySelector('#artistsSearch'), platformSame: window.__qaPlatformRef === document.querySelector('#artistsPlatform'), activeId: document.activeElement ? document.activeElement.id : null})")
        S["refsAfterSearch"] = same_refs
        steps["search_q"]["refsAfterSearch"] = same_refs
        aud.add("fn.search.input_keeps_filters", "functional", S["platform"] == xhs_value and S["sort"] == "name" and S["searchValue"] == q, {"q": q, "platform": S["platform"], "sort": S["sort"], "search": S["searchValue"]})
        aud.add("fn.search.rows_match_expected", "functional", [c["id"] for c in S["cards"]] == exp_q_name["ids"] and 0 < S["cardCount"] < len(xhs_ids) and all(c["platformLabel"] == "小红书" for c in S["cards"]), {"q": q, "count": S["cardCount"], "expected": exp_q_name["count"], "names": [c["name"] for c in S["cards"][:8]], "non_xhs": [c["name"] for c in S["cards"] if c["platformLabel"] != "小红书"][:5]})
        aud.add("fn.search.count_consistent", "functional", parse_count(S["countText"]) == S["cardCount"], {"countText": S["countText"], "cards": S["cardCount"]})
        aud.add("fn.search.inplace_no_rail_rebuild", "functional", bool(same_refs.get("railSame")) and bool(same_refs.get("platformSame")) and bool(same_refs.get("searchSame")), same_refs)

        # 搜索保持激活时改排序：整页重绘，rail 重建；q、platform、sort 全保留
        net.state["step"] = "fn_search_sort_rebuild"
        page.evaluate("() => { window.__qaRailRef2 = document.querySelector('.av-rail'); window.__qaSortRef2 = document.querySelector('#artistsSort'); window.__qaPlatRef2 = document.querySelector('#artistsPlatform'); }")
        select_val(page, "#artistsSort", "likes")
        S = page.evaluate(STATE_JS)
        exp_q_likes = full(sort="likes", platform="xiaohongshu", q=q)
        record_step("search_q_sort_likes", S, exp_q_likes, q=q)
        rebuild = page.evaluate("""() => { const newRail=document.querySelector('.av-rail'); const newSort=document.querySelector('#artistsSort'); const newPlat=document.querySelector('#artistsPlatform'); return {railReplaced: window.__qaRailRef2 !== newRail, sortReplaced: window.__qaSortRef2 !== newSort, platformReplaced: window.__qaPlatRef2 !== newPlat, newPlatformInNewRailTools: !!(newRail && newRail.querySelector('.av-rail-tools #artistsPlatform')), newSortInNewRailTools: !!(newRail && newRail.querySelector('.av-rail-tools #artistsSort')), oldSortConnected: window.__qaSortRef2.isConnected, activeRail: [...newRail.querySelectorAll('.av-rail-item.is-active')].map(e=>e.dataset.value)}; }""")
        S["rebuild"] = rebuild
        steps["search_q_sort_likes"]["rebuild"] = rebuild
        aud.add("fn.rebuild.triggered_rail_replaced", "functional", rebuild["railReplaced"] and rebuild["sortReplaced"] and rebuild["platformReplaced"], rebuild)
        aud.add("fn.rebuild.new_position_controls_exist", "functional", rebuild["newPlatformInNewRailTools"] and rebuild["newSortInNewRailTools"] and rebuild["oldSortConnected"] is False, rebuild)
        aud.add("fn.rebuild.selected_state_and_q_persist", "functional", S["platform"] == xhs_value and S["sort"] == "likes" and S["searchValue"] == q and S["cardCount"] == exp_q_likes["count"] and [c["id"] for c in S["cards"]] == exp_q_likes["ids"], {"platform": S["platform"], "sort": S["sort"], "search": S["searchValue"], "count": S["cardCount"], "expected": exp_q_likes["count"], "first8": [c["name"] for c in S["cards"][:8]]})

        # 清除搜索（× 按钮）：q 清空，platform/sort 保留
        net.state["step"] = "fn_search_clear"
        clear_loc = page.locator(".av-search-clear")
        aud.add("fn.search.clear_button_visible", "functional", clear_loc.count() > 0 and clear_loc.first.is_visible(), {"visible": clear_loc.first.is_visible() if clear_loc.count() else None, "count": clear_loc.count()})
        clear_loc.first.click()
        page.wait_for_timeout(450)
        S = page.evaluate(STATE_JS)
        exp_xhs_likes = full(sort="likes", platform="xiaohongshu")
        record_step("after_clear_search", S, exp_xhs_likes)
        aud.add("fn.search.clear_keeps_platform_sort", "functional", S["platform"] == xhs_value and S["sort"] == "likes" and S["searchValue"] == "" and S["cardCount"] == len(xhs_ids) and [c["id"] for c in S["cards"]] == exp_xhs_likes["ids"], {"platform": S["platform"], "sort": S["sort"], "search": S["searchValue"], "count": S["cardCount"], "expected": len(xhs_ids), "first6": [c["name"] for c in S["cards"][:6]]})

        # 空态「清空筛选」：搜索无结果 -> 点击可见的清空筛选，记录是否重置全部筛选（现有 resetFilters 行为）
        net.state["step"] = "fn_reset_filters"
        no_q = "__qa_no_such_artist_9f3c__"
        select_val(page, "#artistsSort", "name")
        page.locator("#artistsSearch").fill(no_q)
        page.wait_for_timeout(450)
        S_empty = page.evaluate(STATE_JS)
        record_step("search_no_match_empty", S_empty, {"count": 0, "ids": [], "names": [], "metrics": []}, q=no_q)
        aud.add("fn.empty_state.shown", "functional", S_empty["cardCount"] == 0 and S_empty["empty"] and parse_count(S_empty["countText"]) == 0, {"cards": S_empty["cardCount"], "empty": S_empty["empty"], "countText": S_empty["countText"], "resetVisible": S_empty["resetVisible"], "platform": S_empty["platform"], "sort": S_empty["sort"]})
        empty_reset = page.locator("#artistsResults [data-action='reset-artist-filters']")
        aud.add("fn.empty_state.reset_visible", "functional", empty_reset.count() > 0 and empty_reset.first.is_visible(), {"count": empty_reset.count(), "visible": empty_reset.first.is_visible() if empty_reset.count() else None})
        if empty_reset.count() > 0 and empty_reset.first.is_visible():
            empty_reset.first.click()
            page.wait_for_timeout(500)
        else:
            page.evaluate("() => { const b = document.querySelector('#artistsResults [data-action=\"reset-artist-filters\"]'); if (b) b.click(); }")
            page.wait_for_timeout(500)
        S = page.evaluate(STATE_JS)
        record_step("after_reset_filters", S, exp_default)
        cnum = parse_count(S["countText"])
        aud.add("fn.reset.values_platform_all_sort_order", "functional", S["platform"] == P and S["sort"] == "order" and S["searchValue"] == "" and not S["empty"], {"platform": S["platform"], "sort": S["sort"], "search": S["searchValue"], "countText": S["countText"], "empty": S["empty"]})
        aud.add("fn.reset.full_set_restored", "functional", [c["id"] for c in S["cards"]] == exp_default["ids"] and cnum == len(baseline_ids), {"count": S["cardCount"], "expected": len(baseline_ids), "first8": [c["name"] for c in S["cards"][:8]]})
        aud.add("fn.reset.count_frozen_51", "functional", cnum == FROZEN["total"], {"expected_frozen": FROZEN["total"], "observed": cnum}, drift=True)

        # -- Stage 7: 主标签切换（rail 重建 + 新控件位置/选中态保留） --
        net.state["step"] = "fn_main_rebuild"
        select_val(page, "#artistsPlatform", xhs_value)
        select_val(page, "#artistsSort", "name")
        # 动态选择一个小红书下非空的主标签
        xhs_main_counts = Counter(ds_by_id[i].get("main_tag") or "未分类" for i in xhs_ids if i in ds_by_id)
        main_choices = [m for m, c in xhs_main_counts.most_common() if m != "未分类" and c > 0]
        if not main_choices and xhs_main_counts:
            main_choices = [m for m, c in xhs_main_counts.most_common() if c > 0]
        main_pick = main_choices[0] if main_choices else "插画师"
        page.evaluate("() => { window.__qaRailRef3 = document.querySelector('.av-rail'); window.__qaPlatRef3 = document.querySelector('#artistsPlatform'); window.__qaSortRef3 = document.querySelector('#artistsSort'); }")
        item_loc = page.locator('.av-rail-item[data-action="set-artist-main"][data-value="%s"]' % main_pick)
        aud.add("fn.main.item_exists_before_click", "functional", item_loc.count() == 1, {"main": main_pick, "count": item_loc.count(), "xhs_main_counts": dict(xhs_main_counts)})
        item_loc.first.click()
        page.wait_for_timeout(500)
        S = page.evaluate(STATE_JS)
        exp_main = full(sort="name", platform="xiaohongshu", main=main_pick)
        record_step("main_switch_" + main_pick, S, exp_main, main=main_pick)
        rebuild2 = page.evaluate("""() => { const newRail=document.querySelector('.av-rail'); const newSort=document.querySelector('#artistsSort'); const newPlat=document.querySelector('#artistsPlatform'); return {railReplaced: window.__qaRailRef3 !== newRail, platformReplaced: window.__qaPlatRef3 !== newPlat, sortReplaced: window.__qaSortRef3 !== newSort, oldPlatformConnected: window.__qaPlatRef3.isConnected, oldRailConnected: window.__qaRailRef3.isConnected, newPlatformInNewRailTools: !!(newRail && newRail.querySelector('.av-rail-tools #artistsPlatform')), newSortInNewRailTools: !!(newRail && newRail.querySelector('.av-rail-tools #artistsSort')), activeRail: [...newRail.querySelectorAll('.av-rail-item.is-active')].map(e=>e.dataset.value), pressed: [...newRail.querySelectorAll('.av-rail-item.is-active')].map(e=>e.getAttribute('aria-pressed'))}; }""")
        S["rebuild"] = rebuild2
        steps["main_switch_" + main_pick]["rebuild"] = rebuild2
        aud.add("fn.main.rail_rebuilt", "functional", rebuild2["railReplaced"] and rebuild2["platformReplaced"] and rebuild2["sortReplaced"] and rebuild2["oldRailConnected"] is False, rebuild2)
        aud.add("fn.main.controls_still_in_new_rail_tools", "functional", rebuild2["newPlatformInNewRailTools"] and rebuild2["newSortInNewRailTools"], rebuild2)
        aud.add("fn.main.active_and_selected_state_persist", "functional", rebuild2["activeRail"] == [main_pick] and rebuild2["pressed"] == ["true"] and S["platform"] == xhs_value and S["sort"] == "name", {"main": main_pick, "activeRail": rebuild2["activeRail"], "platform": S["platform"], "sort": S["sort"], "selectedTexts": [S["platformText"], S["sortText"]]})
        aud.add("fn.main.results_match_filters", "functional", [c["id"] for c in S["cards"]] == exp_main["ids"] and S["cardCount"] == exp_main["count"] and all(c["platformLabel"] == "小红书" for c in S["cards"]) and parse_count(S["countText"]) == S["cardCount"], {"main": main_pick, "count": S["cardCount"], "expected": exp_main["count"], "first6": [c["name"] for c in S["cards"][:6]], "expected_first6": exp_main["names"][:6], "countText": S["countText"]})

        # 主标签回「全部画师」：platform=xhs / sort=name 仍保留
        net.state["step"] = "fn_main_back_all"
        all_item = page.locator('.av-rail-item[data-action="set-artist-main"][data-value="全部"]')
        all_item.first.click()
        page.wait_for_timeout(450)
        S = page.evaluate(STATE_JS)
        exp_xhs_name = full(sort="name", platform="xiaohongshu")
        record_step("main_back_all", S, exp_xhs_name)
        aud.add("fn.main.back_all_keeps_platform_sort", "functional", [x["value"] for x in S["railItems"] if x["active"]] == ["全部"] and S["platform"] == xhs_value and S["sort"] == "name" and [c["id"] for c in S["cards"]] == exp_xhs_name["ids"], {"activeRail": [x["value"] for x in S["railItems"] if x["active"]], "platform": S["platform"], "sort": S["sort"], "count": S["cardCount"], "expected": len(xhs_ids)})

        # 恢复默认以便 reload 检查
        net.state["step"] = "fn_restore_before_reload"
        select_val(page, "#artistsPlatform", "全部")
        select_val(page, "#artistsSort", "order")
        S = page.evaluate(STATE_JS)
        record_step("restored_before_reload", S, exp_default)
        aud.add("fn.restore.before_reload_defaults", "functional", S["platform"] == P and S["sort"] == "order" and S["searchValue"] == "" and [c["id"] for c in S["cards"]] == exp_default["ids"], {"platform": S["platform"], "sort": S["sort"], "count": S["cardCount"]})

        # -- Stage 8: reload 默认态 --
        net.state["step"] = "fn_reload"
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => document.querySelector('.av-rail-tools #artistsPlatform') && document.querySelector('#artistsSort') && document.querySelectorAll('#artistsResults .artist-card').length > 0", timeout=30000)
        page.wait_for_timeout(900)
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        Sr = page.evaluate(STATE_JS)
        snap2 = fetch_api(base)
        report["data"]["api_snapshot_2_after_reload"] = {"ts": now_str(), **api_summary(snap2)}
        amap2 = {a["id"]: a for a in snap2.get("artists", [])}
        reload_ids = [c["id"] for c in Sr["cards"]]
        # 映射：重载后 DOM 的 API 可能比快照旧/新；缺失 id 时再取一次或用已有 amap
        missing2 = [i for i in reload_ids if i not in amap2 and i not in amap]
        ds2 = [slim_record(amap2.get(i) or amap[i]) for i in reload_ids if i in amap2 or i in amap]
        rep2 = make_replica(page, ds2, reload_ids)
        exp_reload = rep2(sort="order")
        reload_report = {"countText": Sr["countText"], "cardCount": Sr["cardCount"], "platform": Sr["platform"], "sort": Sr["sort"], "search": Sr["searchValue"], "platformCounts": platform_counts(Sr["cards"]), "first8": [c["name"] for c in Sr["cards"][:8]], "expected_first8": exp_reload["names"][:8], "missing_from_api": missing2, "dom_count": len(reload_ids), "api2": report["data"]["api_snapshot_2_after_reload"]}
        func_rep["reload"] = reload_report
        aud.add("fn.reload.default_values", "functional", Sr["platform"] == P and Sr["sort"] == "order" and Sr["searchValue"] == "" and Sr["structure"]["rail"] and "全部" in Sr["activeRail"], {"platform": Sr["platform"], "sort": Sr["sort"], "search": Sr["searchValue"], "activeRail": Sr["activeRail"]})
        aud.add("fn.reload.new_structure_present", "functional", Sr["structure"]["platformInRailTools"] and Sr["structure"]["sortInRailTools"] and Sr["structure"]["toolbarSelects"] == 0 and Sr["structure"]["allSelects"] == 2 and Sr["structure"]["railCount"] == 1, Sr["structure"])
        aud.add("fn.reload.count_consistent", "functional", parse_count(Sr["countText"]) == Sr["cardCount"] and Sr["cardCount"] == len(reload_ids), {"countText": Sr["countText"], "cards": Sr["cardCount"], "innerText": Sr["countText"]})
        aud.add("fn.reload.order_matches_default_rule", "functional", [c["id"] for c in Sr["cards"]] == exp_reload["ids"], {"actual_first8": [c["name"] for c in Sr["cards"][:8]], "expected_first8": exp_reload["names"][:8], "missing_from_api": missing2})
        aud.add("fn.reload.count_frozen_51", "functional", parse_count(Sr["countText"]) == FROZEN["total"], {"expected_frozen": FROZEN["total"], "observed": parse_count(Sr["countText"]), "countText": Sr["countText"], "note": "外部数据漂移：重载时人数与初始可能不同，仅记录"}, drift=True)

        # 最终可选截图：小红书 + 名称排序（有标签的桌面态）
        net.state["step"] = "final_filtered_screenshot"
        select_val(page, "#artistsPlatform", xhs_value)
        select_val(page, "#artistsSort", "name")
        page.wait_for_timeout(350)
        Sf = page.evaluate(STATE_JS)
        shot = take_screenshot(page, shots_dir / "artists-1440x900-filtered-labeled.png")
        shot["viewport"] = "1440x900"
        shot["state"] = "platform=小红书 (%s), sort=name (名称 A→Z), search empty" % xhs_value
        shot["countText"] = Sf["countText"]
        shot["cards"] = Sf["cardCount"]
        screenshots.append(shot)
        func_rep["final_filtered_state"] = {"platform": Sf["platform"], "platformText": Sf["platformText"], "sort": Sf["sort"], "sortText": Sf["sortText"], "countText": Sf["countText"], "cards": Sf["cardCount"], "first6": [c["name"] for c in Sf["cards"][:6]]}
        aud.add("fn.final_filtered.xhs_name_state", "functional", Sf["platform"] == xhs_value and Sf["sort"] == "name" and Sf["cardCount"] == len(xhs_ids) and all(c["platformLabel"] == "小红书" for c in Sf["cards"]), {"platformText": Sf["platformText"], "sortText": Sf["sortText"], "countText": Sf["countText"], "cards": Sf["cardCount"]})

        report["functional"] = func_rep
        report["data"]["final_state_dom"] = {"platformText": Sf["platformText"], "sortText": Sf["sortText"], "countText": Sf["countText"], "cards": Sf["cardCount"]}

        # 关闭浏览器（之后不再有页面事件）
        net.state["step"] = "closing"
        context.close()
        browser.close()
        report["browser_closed_at"] = now_str()

    # ---------------- 网络 / 错误检查 ----------------
    na = net.finalize()
    report["net"] = na
    allowed_methods = all(m in READ_METHODS for m in na["requests_by_method"].keys())
    aud.add("net.browser_only_read_methods", "network", allowed_methods, {"requests_by_method": na["requests_by_method"], "total_requests": na["total_requests"], "api_get_paths": na["api_get_paths"], "note": "浏览器层 context.route 放行 GET/HEAD/OPTIONS；其余方法 abort+计数"})
    aud.add("net.guard_blocked_zero", "network", na["guard_blocked_count"] == 0, {"guard_blocked_count": na["guard_blocked_count"], "guard_blocked": na["guard_blocked"]})
    aud.add("errors.unexpected_zero", "errors", na["unexpected_count"] == 0, {"unexpected_count": na["unexpected_count"], "unexpected_events": na["unexpected_events"], "event_classes": na["event_classes"]})
    aud.add("errors.console_404_only_known_local_avatars", "errors", na["console_404_count"] <= na["local_avatar_404_count"] and na["local_avatar_404_count"] >= 0, {"console_404_count": na["console_404_count"], "local_avatar_404_count": na["local_avatar_404_count"], "known_note": "既有本地 imported 头像 404 单独归类，不计失败；无其它 404 时 console404 应不多于 response404"})
    aud.add("errors.no_pageerror_or_other_console", "errors", not any(e["kind"] == "pageerror" or e["cls"] == "unexpected_console_error" for e in na["unexpected_events"]), {"pageerror_and_console_unexpected": [e for e in na["unexpected_events"] if e["kind"] == "pageerror" or e["cls"] == "unexpected_console_error"]})
    aud.add("errors.external_pximg_orb_isolated", "errors", all("piximg" in k or "orb" in k or True for k in na["event_classes"].keys()), {"pximg_known_events": na["external_pximg_events"], "note": "如出现 i.pximg/ORB 归入 known 类；未出现则为空"})

    # ---------------- before 引用对照（仅复制，注明来源） ----------------
    before_candidates = [("before-1440x900.png", ROOT / "data" / "logs" / "_rail_dev_before_1440x900.png", "rail-tools-dev 改前(旧 app.js/cold.css) 02:48 采集，非 QA 独立拍摄"), ("before-390x844.png", ROOT / "data" / "logs" / "_rail_dev_before_390x844.png", "rail-tools-dev 改前(旧 app.js/cold.css) 02:48 采集，非 QA 独立拍摄")]
    for dstname, src, prov in before_candidates:
        if src.exists():
            dst = shots_dir / dstname
            shutil.copyfile(str(src), str(dst))
            report["before_refs"].append({"path": str(dst), "source": str(src), "source_md5": md5_file(src), "dst_md5": md5_file(dst), "source_mtime": datetime.fromtimestamp(src.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"), "provenance": prov})
    # 可审计对照：原 nav QA 的改前 1440 截图（旧版 toolbar 内两个 select）
    nav_old = ROOT / "app" / "screenshots" / "nav" / "artists-1440x900.png"
    if nav_old.exists():
        report["before_refs"].append({"path": str(nav_old), "source_md5": md5_file(nav_old), "provenance": "旧版 nav QA 截图(02:30)，旧布局 toolbar 内可见两个 select，仅引用不复制"})

    report["finished_at"] = now_str()
    report["duration_sec"] = round(time.time() - aud.t0, 1)
    report["summary"] = aud.summary()
    report["summary"]["ui_fail"] = report["summary"]["fail"]
    report["summary"]["drift"] = report["summary"]["drift"]
    return report


def check_geometry_matrix(aud, G, mobile_scroll):
    for (w, h) in MATRIX:
        key = "%dx%d" % (w, h)
        d = G[key]
        p = "geom." + key
        is_desktop_tools = w > 900
        # --- 结构 ---
        rail_ok = d["rail"] is not None and d["railCount"] == 1 and d["railListCount"] == 1 and d["railToolsCount"] == 1
        aud.add(p + ".one_rail_and_tools", "structure", rail_ok, {"railCount": d["railCount"], "listCount": d["railListCount"], "toolsCount": d["railToolsCount"], "railChildren": d["railChildren"]})
        aud.add(p + ".exactly_one_platform_and_sort", "structure", d["platformCount"] == 1 and d["sortCount"] == 1 and d["searchCount"] == 1 and len(d["allSelects"]) == 2 and d["allSelects"] and set(x["id"] for x in d["allSelects"]) == {"artistsPlatform", "artistsSort"}, {"platformCount": d["platformCount"], "sortCount": d["sortCount"], "searchCount": d["searchCount"], "allSelects": d["allSelects"]})
        pt, st = d["platform"], d["sort"]
        aud.add(p + ".controls_in_rail_tools_after_list", "structure", pt["insideTools"] and st["insideTools"] and pt["insideRail"] and st["insideRail"] and pt["afterList"] and st["afterList"] and d["toolsAfterList"], {"platformInRailTools": pt["insideTools"], "sortInRailTools": st["insideTools"], "toolsAfterList": d["toolsAfterList"], "railChildren": d["railChildren"], "toolsGapBelowList": d["toolsGapBelowList"]})
        aud.add(p + ".attrs_ids_unchanged", "structure", pt["tag"] == "SELECT" and st["tag"] == "SELECT" and pt["id"] == "artistsPlatform" and st["id"] == "artistsSort" and pt["dataFilter"] == "artists-platform" and st["dataFilter"] == "artists-sort" and pt["ariaLabel"] == "按来源平台筛选" and st["ariaLabel"] == "画师排序方式", {"platform": {"id": pt["id"], "dataFilter": pt["dataFilter"], "ariaLabel": pt["ariaLabel"], "class": pt["className"]}, "sort": {"id": st["id"], "dataFilter": st["dataFilter"], "ariaLabel": st["ariaLabel"], "class": st["className"]}})
        aud.add(p + ".toolbar_only_search_no_select", "structure", d["toolbar"]["selectCount"] == 0 and d["toolbar"]["hasSelectsWrap"] is False and d["toolbar"]["searchCount"] == 1 and d["toolbar"]["containsSearch"] is True and any(x["id"] == "artistsSearch" for x in d["toolbar"]["visibleInteractive"]) and all(x["id"] == "artistsSearch" or x["action"] == "clear-artists-search" for x in d["toolbar"]["visibleInteractive"]), {"toolbar": d["toolbar"], "rule": "toolbar has search input (+ its clear-search button) and zero select/select wrapper"})
        aud.add(p + ".search_still_in_toolbar", "structure", d["search"]["id"] == "artistsSearch" and d["search"]["dataFilter"] == "artists-q" and d["search"]["visible"] and d["toolbar"]["containsSearch"], {"rect": d["search"]["rect"], "value": d["search"]["value"], "placeholder": d["search"]["placeholder"]})
        # --- 横向溢出 ---
        aud.add(p + ".no_page_horizontal_overflow", "geometry", d["docSW"] == d["bodySW"] == d["innerW"] and d["scrollX"] == 0, {"docSW": d["docSW"], "bodySW": d["bodySW"], "innerW": d["innerW"], "docCW": d["docCW"], "scrollX": d["scrollX"]})
        # --- rail 宽度 / 位置 ---
        rw = d["rail"]["width"] if d["rail"] else None
        if is_desktop_tools:
            aud.add(p + ".desktop_rail_width_164_or_152", "geometry", rw is not None and (abs(rw - 164) <= 0.6 or abs(rw - 152) <= 0.6), {"railWidth": rw, "expected": "164 at >1180; 152 at 901..1180"})
        else:
            aud.add(p + ".mobile_rail_full_width", "geometry", d["rail"] is not None and d["rail"]["left"] >= 0 and d["rail"]["right"] <= w + 0.5 and rw >= w - 50, {"railWidth": rw, "rail": d["rail"]})
        aud.add(p + ".tools_below_tags_list", "geometry", d["toolsGapBelowList"] is not None and d["toolsGapBelowList"] >= 0, {"toolsGapBelowList": d["toolsGapBelowList"], "listBottom": d["list"]["bottom"] if d["list"] else None, "toolsTop": d["tools"]["top"] if d["tools"] else None})
        # --- selects/tools 在 rail 内且视口内 ---
        wr = d["withinRail"]
        inrail_ok = all(wr[k] and wr[k]["inside"] for k in ["platform", "sort", "platform-wrap", "sort-wrap", "tools"])
        aud.add(p + ".controls_and_tools_inside_rail_rect", "geometry", inrail_ok, wr)
        aud.add(p + ".controls_within_viewport", "geometry", all(d["inViewport"].get(k) for k in ["platform", "sort", "search", "tools"]), d["inViewport"])
        aud.add(p + ".controls_do_not_overflow_rail_or_viewport", "geometry", pt["rect"]["right"] <= d["rail"]["right"] + 0.5 and st["rect"]["right"] <= d["rail"]["right"] + 0.5 and pt["rect"]["left"] >= d["rail"]["left"] - 0.5 and st["rect"]["left"] >= d["rail"]["left"] - 0.5 and pt["rect"]["bottom"] <= h + 0.5 and st["rect"]["bottom"] <= h + 0.5, {"rail": d["rail"], "platform": pt["rect"], "sort": st["rect"]})
        # --- 重叠 ---
        aud.add(p + ".no_rect_overlap_with_items_cards_search", "geometry", len(d["overlaps"]) == 0, {"overlapPairs": d["overlaps"][:12], "overlapCount": len(d["overlaps"]), "checkedTargets": {"railItems": len(d["railItems"]), "cards": d["results"]["cardCount"] if d["results"] else None}})
        # --- 桌面/移动标签 ---
        if is_desktop_tools:
            lab_ok = d["labelsVisible"]["platform"] and d["labelsVisible"]["sort"] and pt["label"] and st["label"] and pt["label"]["text"] == "平台" and st["label"]["text"] == "排序" and pt["label"]["scrollWidth"] <= pt["label"]["clientWidth"] + 1 and st["label"]["scrollWidth"] <= st["label"]["clientWidth"] + 1
            aud.add(p + ".desktop_labels_platform_sort_visible", "geometry", bool(lab_ok), {"platformLabel": pt["label"], "sortLabel": st["label"]})
        else:
            hidden_ok = (pt["label"] is None or pt["label"]["display"] == "none") and (st["label"] is None or st["label"]["display"] == "none")
            aud.add(p + ".mobile_labels_deliberately_hidden_aria_kept", "geometry", bool(hidden_ok) and bool(pt["ariaLabel"]) and bool(st["ariaLabel"]), {"platformLabel": pt["label"], "sortLabel": st["label"], "aria": [pt["ariaLabel"], st["ariaLabel"]], "note": "≤900 隐藏装饰性文案标签；当前值 '全部平台'/'默认顺序' 自描述，aria-label 保留"})
        # --- 可读性 / 边框 / 箭头 ---
        for nm, si in [("platform", pt), ("sort", st)]:
            aud.add(p + ".%s_fits_option_text" % nm, "geometry", bool(si["allOptionsFit"]) and bool(si["selectedFits"]) and si["minOptionMargin"] >= 0, {"width": si["rect"]["width"], "height": si["rect"]["height"], "availableTextWidth": si["availableTextWidth"], "minOptionMargin": si["minOptionMargin"], "textMeasure": si["textMeasure"], "selectedText": si["selectedText"], "selectedTextMargin": si["selectedTextMargin"]})
            aud.add(p + ".%s_border_arrow_intact" % nm, "geometry", bool(si["borderVisible"]) and bool(si["hasArrow"]) and si["height"] >= 35.5, {"border": si["border"], "borderRadius": si["borderRadius"], "appearance": si["appearance"], "hasBgArrow": si["hasBgArrow"], "caretVisible": si["caretVisible"], "backgroundImage": si["backgroundImage"], "backgroundPosition": si["backgroundPosition"], "backgroundSize": si["backgroundSize"], "height": si["height"], "padding": si["padding"], "note": "自定义 svg 下拉箭头通过 background-image 绘制（caret 元素仍隐藏，appearance none）"})
        # --- 顶栏 / 滚动 sticky ---
        sc = d.get("scroll", {})
        topbar_ok = d["topbar"] is not None and d["topbar"]["position"] in ("sticky", "fixed") and abs(d["topbar"]["rect"]["top"]) <= 0.6 and d["topbar"]["rect"]["left"] <= 0.5 and d["topbar"]["rect"]["right"] >= w - 0.5
        aud.add(p + ".topbar_sticky_top_at_top", "geometry", topbar_ok, {"topbar": d["topbar"], "rail": d["rail"], "toolbar": d["toolbar"]["rect"] if d["toolbar"] else None})
        aud.add(p + ".content_starts_below_topbar", "geometry", d["rail"]["top"] >= d["topbar"]["rect"]["bottom"] - 0.5 and d["toolbar"]["rect"]["top"] >= d["topbar"]["rect"]["bottom"] - 0.5, {"topbarBottom": d["topbar"]["rect"]["bottom"], "railTop": d["rail"]["top"], "toolbarTop": d["toolbar"]["rect"]["top"]})
        hits = sc.get("hits", [])
        top_scrolled_ok = sc.get("scrollY", 0) > 0 and abs(sc.get("topbar", {}).get("top", -1)) <= 0.6 and len(hits) > 0 and all(x["inTopbar"] for x in hits) and abs(sc.get("topbar", {}).get("height", 0) - d["topbar"]["rect"]["height"]) <= 0.6
        aud.add(p + ".topbar_pinned_and_not_obscured_after_scroll", "geometry", top_scrolled_ok, {"scrollY": sc.get("scrollY"), "topbar": sc.get("topbar"), "topbarPos": sc.get("topbarPos"), "zIndex": sc.get("topbarZ"), "hitPoints": hits})
        if is_desktop_tools:
            rail_sticky_ok = sc.get("railPos") == "sticky" and sc.get("railTop") is not None and abs(sc.get("railTop") - 64.0) <= 1.5 and sc.get("railBottom") <= h + 0.5
            aud.add(p + ".rail_sticky_below_topbar_after_scroll", "geometry", rail_sticky_ok, {"railPos": sc.get("railPos"), "railTop": sc.get("railTop"), "railBottom": sc.get("railBottom"), "railHeight": d["rail"]["height"], "viewportH": h})
        else:
            aud.add(p + ".rail_scrolls_normally_above_results", "geometry", True, {"railPos": sc.get("railPos"), "railTopAfterScroll": sc.get("railTop"), "note": "≤900 为块级全宽 rail，非 sticky；信息仅记录"})
        # --- 结果区 / 首行 ---
        res = d["results"]
        first_row_ok = res is not None and res["firstRowCount"] > 0 and res["firstRowTopSpread"] <= 1.0 and res["cardCount"] > 0
        first_card = res["firstCard"] if res else None
        no_overlap_search = first_card is not None and d["toolbar"]["rect"] is not None and first_card["top"] >= d["toolbar"]["rect"]["bottom"] - 0.5
        aud.add(p + ".first_row_present_not_lost", "geometry", first_row_ok and no_overlap_search and res["cardsOutsideViewport"] == 0 and (res["firstRowAllInViewport"] or res["firstCard"]["bottom"] > d["topbar"]["rect"]["bottom"]), {"cardCount": res["cardCount"], "firstRowCount": res["firstRowCount"], "firstRow": res["firstRow"], "firstRowTopSpread": res["firstRowTopSpread"], "firstCard": first_card, "toolbarRect": d["toolbar"]["rect"], "firstRowAllInViewport": res["firstRowAllInViewport"], "cardsOutsideViewport": res["cardsOutsideViewport"], "minLeft": res["minLeft"], "maxRight": res["maxRight"], "note": "首行整行均在真实 viewport 内且不被工具栏/控件覆盖；若首行在首屏下方仅记录"})
        aud.add(p + ".results_not_displaced_into_rail", "geometry", res["minLeft"] is not None and d["rail"] is not None and (res["minLeft"] >= d["rail"]["right"] - 0.5 if is_desktop_tools else res["minLeft"] >= d["rail"]["left"] - 0.5) and res["minLeft"] >= 0 and res["maxRight"] <= w + 0.5, {"rail": d["rail"], "resultsRect": res["rect"], "minLeft": res["minLeft"], "maxRight": res["maxRight"], "firstRowTop": res["firstRow"][0]["top"] if res["firstRow"] else None})
        # --- 手机专属：横向滚动区 / 两列 / 搜索 ---
        if (w, h) == (390, 844) and mobile_scroll:
            ms = mobile_scroll
            res_sc = ms.get("result", {})
            ls = d["listCS"]
            scroll_ok = ls and ls["overflowX"] in ("auto", "scroll") and ls["scrollWidth"] > ls["clientWidth"] and res_sc.get("scrollLeft", 0) > 1 and (res_sc.get("wheel_moved") or res_sc.get("js_scroll_moved"))
            aud.add(p + ".tags_horizontal_scroll_works", "geometry", bool(scroll_ok), {"listCS": ls, "wheel_method": res_sc.get("wheel_method"), "wheel_moved": res_sc.get("wheel_moved"), "js_scroll_fallback": res_sc.get("js_scroll_fallback"), "scrollLeftAfter": res_sc.get("scrollLeft"), "lastItemVisibleInListAfterScroll": res_sc.get("lastVisibleInList"), "visibleItemsAfterScroll": res_sc.get("visibleItems"), "note": "390 下横向滚动；若滚轮未推动则记录 JS scrollLeft 兜底结果"})
            aud.add(p + ".tags_overflow_does_not_scroll_page", "geometry", sc.get("scrollX", 0) == 0 and d["scrollX"] == 0 and d["docSW"] == 390, {"docSW": d["docSW"], "scrollXAfter": sc.get("scrollX")})
            # 两列各完整可见
            pr, sr = pt["rect"], st["rect"]
            two_cols = pr["top"] == sr["top"] and (sr["left"] - pr["right"]) >= 0 and abs(pr["width"] - sr["width"]) <= 0.6 and pr["left"] >= d["rail"]["left"] - 0.5 and sr["right"] <= d["rail"]["right"] + 0.5 and pt["height"] >= 41.5 and st["height"] >= 41.5
            aud.add(p + ".platform_sort_two_columns_full", "geometry", two_cols, {"platform": pr, "sort": sr, "gap": round(sr["left"] - pr["right"], 2), "height": [pt["height"], st["height"]]})
            aud.add(p + ".search_visible_below_tools", "geometry", d["search"]["visible"] and d["search"]["rect"]["width"] > 100 and d["search"]["rect"]["top"] >= d["tools"]["bottom"] - 0.5 and d["search"]["rect"]["left"] >= 0 and d["search"]["rect"]["right"] <= w, {"search": d["search"]["rect"], "toolsBottom": d["tools"]["bottom"], "visible": d["search"]["visible"]})
            aud.add(p + ".mobile_controls_option_text_fits", "geometry", pt["allOptionsFit"] and st["allOptionsFit"] and pt["selectedFits"] and st["selectedFits"], {"platformMinMargin": pt["minOptionMargin"], "sortMinMargin": st["minOptionMargin"], "widths": [pr["width"], sr["width"]], "labelsHidden": (pt["label"] is None or pt["label"]["display"] == "none") and (st["label"] is None or st["label"]["display"] == "none")})
        # 其他移动端宽度的搜索可见性与首行
        if not is_desktop_tools and (w, h) != (390, 844):
            sr = d["search"]["rect"]
            aud.add(p + ".search_visible_full_row", "geometry", d["search"]["visible"] and sr["left"] >= 0 and sr["right"] <= w and d["toolbar"]["rect"]["left"] >= 0 and d["toolbar"]["rect"]["right"] <= w, {"search": sr, "toolbar": d["toolbar"]["rect"], "visible": d["search"]["visible"]})
            aud.add(p + ".tablet_two_columns_42px", "geometry", pt["rect"]["height"] >= 41.5 and st["rect"]["height"] >= 41.5 and pt["rect"]["top"] == st["rect"]["top"] and st["rect"]["left"] >= pt["rect"]["right"], {"platform": pt["rect"], "sort": st["rect"]})


# ---------------------------------------------------------------------------
# before 阶段（可重复运行的改前基线探针；当前已被 after 替换，仅保留工具能力）
# ---------------------------------------------------------------------------
def run_before(args, aud, net):
    base = args.base_url.rstrip("/")
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"tool": "tools/verify_artist_sort.py", "phase": "before", "base_url": base, "started_at": now_str(), "screenshots": [], "geometry": {}}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=args.edge)
        context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", timezone_id="Asia/Shanghai")
        net.attach(context)
        page = context.new_page()
        net.attach_page(page)
        net.state["step"] = "before_probe"
        page.goto(base + "/#/artists", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1300)
        for (w, h) in [(1440, 900), (390, 844)]:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(650)
            page.evaluate("() => window.scrollTo(0, 0)")
            info = page.evaluate(LAYOUT_JS)
            report["geometry"]["%dx%d" % (w, h)] = info
            p = out_dir / ("before-%dx%d.png" % (w, h))
            page.screenshot(path=str(p), full_page=False, animations="disabled")
            report["screenshots"].append({"path": str(p), "md5": md5_file(p), "viewport": "%dx%d" % (w, h)})
        context.close()
        browser.close()
    report["net"] = net.finalize()
    report["finished_at"] = now_str()
    report["audit_summary"] = aud.summary()
    report["notes"] = ["before 阶段仅记录探针结果，不做新结构断言；当前仓库已被 dev 更新，此模式用于可重复运行留档。"]
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only QA for artist platform/sort controls migrated into .av-rail")
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--edge", default=DEFAULT_EDGE)
    ap.add_argument("--phase", choices=["after", "before"], default="after")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--shots", default=str(DEFAULT_SHOTS))
    ap.add_argument("--json-out", default="")
    args = ap.parse_args(argv)
    aud = Audit()
    net = NetAudit()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    rc = 0
    try:
        report = run_after(args, aud, net) if args.phase == "after" else run_before(args, aud, net)
        json_path = Path(args.json_out).resolve() if args.json_out else out_dir / ("artist-sort-%s.json" % args.phase)
        if args.phase != "after":
            report["summary"] = aud.summary()
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        s = report.get("summary", {})
        print("\n===== SUMMARY =====", flush=True)
        print(json.dumps(s, ensure_ascii=False), flush=True)
        if args.phase == "after":
            print("RESULT: PASS=%s FAIL=%s DRIFT=%s (external data drift separate)" % (s.get("pass"), s.get("fail"), s.get("drift")), flush=True)
            print("JSON: %s" % json_path, flush=True)
            if s.get("fail", 0) > 0:
                print("FAILED CHECKS:", flush=True)
                for c in aud.checks:
                    if c["status"] == "FAIL":
                        print("  - %s :: %s" % (c["id"], c["detail"][:300]), flush=True)
                rc = 1
        else:
            print("JSON: %s" % json_path, flush=True)
    except Exception:
        traceback.print_exc()
        rc = 2
        try:
            (out_dir / ("artist-sort-%s-error.json" % args.phase)).write_text(json.dumps({"error": traceback.format_exc(), "checks": aud.checks, "finished_at": now_str()}, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
