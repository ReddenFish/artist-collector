#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only, repeatable acceptance checks for the horizontal top navigation.

What it does
------------
Drives the *already running* real service (default http://127.0.0.1:8788) in
headless Microsoft Edge / Chromium (Playwright), with locale zh-CN:

* structure: #sidebar lives inside #topbar, old left aside is gone;
* routes: clicks 画师档案/关注列表/爬虫列表/Eagle 档案/设置, checks hash, unique
  active item (`is-active` + `aria-current=page`), rendered view root and title;
* interactions: brand -> #/artists, 添加画师 modal (Esc + ×), first artist card
  drawer (Esc + scrim), 设置 plugin card, refresh button (GET only + toast);
* responsive matrix: 14 widths, no page overflow, no overlapping/out-of-viewport
  fixed controls, untruncated nav labels, single/two-row geometry, mobile
  horizontal-scroll navigation with real pointer clicks on all five items;
* following empty state: verified in an isolated browser context where only
  GET /api/following is fulfilled with an empty payload (real data untouched);
  badge must disappear;
* errors: page errors, JS console errors, failed requests and HTTP errors are
  classified. Known, pre-existing user-import missing avatars (404 under
  /media/images/imported/*/avatar.*) and external image hosts are listed
  separately and never counted as navigation failures.

Safety: every non-GET/HEAD/OPTIONS request is aborted and recorded as a hard
failure; the script never saves settings, imports, crawls, deletes or syncs.
No files outside --out (default app/screenshots/nav) are written.

Usage:
    python -X utf8 tools/verify_nav.py
    python -X utf8 tools/verify_nav.py --out app/screenshots/nav
    python -X utf8 tools/verify_nav.py --base-url http://127.0.0.1:8788
    python -X utf8 tools/verify_nav.py --edge "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
Exit code: 0 when every required check PASSes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover
    print("ERROR: Python Playwright is not importable: %s" % exc, file=sys.stderr)
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "http://127.0.0.1:8788"
DEFAULT_OUT = ROOT / "app" / "screenshots" / "nav"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

ROUTE_ORDER = ["artists", "following", "crawler", "eagle", "settings"]
ROUTE_LABEL = {
    "home": "首页",
    "artists": "画师档案",
    "following": "关注列表",
    "crawler": "爬虫列表",
    "eagle": "Eagle 档案",
    "settings": "设置",
}
ROOT_SELECTOR = {
    "home": "#main .hm-view",
    "artists": "#main .av-view",
    "following": "#main .following-view",
    "crawler": "#main .crawler-page",
    "eagle": "#main .eg-view",
    "settings": "#main .st-view",
}
TITLE_TOKEN = {
    "home": "画师收集器",
    "artists": "画师档案",
    "following": "关注列表",
    "crawler": "爬虫列表",
    "eagle": "Eagle 档案",
    "settings": "设置",
}
WAIT_SELECTOR = {
    "home": "#main .hm-view",
    "artists": "#main .av-view",
    "following": "#main .following-view",
    "crawler": "#main .crawler-page",
    "eagle": "#main .eg-view",
    "settings": "#main .st-view",
}
# Extra readiness gates after the view root exists (real 8788 data).
READY_SELECTOR = {
    "home": "#main .hm-artist-card",
    "artists": "#main .artist-card",
    "following": '[data-testid="following-row"], [data-testid="following-empty"], [data-testid="following-error"]',
    "crawler": "#main .crawler-page .view-title",
    "eagle": "#main .eg-view",
    "settings": '<[data-testid="settings-extension-card"]>',  # replaced below
}
READY_SELECTOR["settings"] = '[data-testid="settings-extension-card"]'

# Widths requested by the lead + two extra desktop steps from the first matrix.
WIDTHS = [
    (1440, 900),
    (1280, 800),
    (1150, 800),
    (1121, 800),
    (1120, 800),
    (1024, 768),
    (960, 700),
    (900, 700),
    (861, 700),
    (860, 700),
    (800, 700),
    (762, 700),
    (760, 700),
    (390, 844),
]
# Home screenshots saved during the matrix pass.
HOME_SHOTS = {
    (1024, 768): "home-1024x768.png",
    (900, 700): "home-900x700.png",
    (860, 700): "home-860x700.png",
    (762, 700): "home-762x700.png",
    (390, 844): "home-390x844.png",
}
# Route screenshots saved during the responsive route sweeps.
ROUTE_SWEEP = [
    (1024, 768, ["home", "artists", "following", "crawler", "eagle", "settings"]),
    (900, 700, ["home", "following"]),
    (860, 700, ["home", "following"]),
    (762, 700, ["home", "artists", "following", "crawler", "eagle", "settings"]),
]
MOBILE_ROUTES = ["artists", "following", "crawler", "eagle", "settings"]
MOBILE_SHOTS = [("artists", "artists-390x844.png"), ("following", "following-390x844.png"),
                ("settings", "settings-390x844.png")]
MOBILE_NEEDS_SCROLL = {"eagle", "settings"}

EMPTY_FOLLOWING = {
    "ok": True,
    "updated_at": "2026-12-19 00:00:00",
    "total": 0,
    "new_count": 0,
    "archived_count": 0,
    "platforms": [],
    "entries": [],
}

RE_KNOWN_AVATAR = re.compile(r"^/media/images/imported/[^/]+/avatar(?:\.[A-Za-z0-9]+)?$")


# ---------------------------------------------------------------------------
# tiny reporting helpers
# ---------------------------------------------------------------------------
class Report:
    def __init__(self, verbose=True):
        self.rows = []
        self.observations = []
        self.verbose = verbose

    def check(self, ok, cid, group, detail):
        ok = bool(ok)
        self.rows.append({"id": cid, "group": group, "status": "PASS" if ok else "FAIL", "detail": detail})
        if self.verbose:
            print("  [%s] %-44s %s" % ("PASS" if ok else "FAIL", cid, detail))
        return ok

    def observe(self, key, detail):
        self.observations.append({"key": key, "detail": detail})
        if self.verbose:
            print("  [INFO] %s" % detail)

    def counts(self):
        c = Counter(r["status"] for r in self.rows)
        return {"PASS": c.get("PASS", 0), "FAIL": c.get("FAIL", 0), "total": len(self.rows)}

    def group_counts(self):
        g = defaultdict(lambda: {"PASS": 0, "FAIL": 0, "total": 0})
        for r in self.rows:
            g[r["group"]]["total"] += 1
            g[r["group"]][r["status"]] += 1
        return dict(g)

    def failures(self):
        return [r for r in self.rows if r["status"] == "FAIL"]


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def find_edge(explicit):
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p)
        raise FileNotFoundError("--edge not found: %s" % explicit)
    env = os.environ.get("NAV_QA_EDGE")
    if env and Path(env).is_file():
        return env
    for cand in EDGE_CANDIDATES:
        if Path(cand).is_file():
            return cand
    raise FileNotFoundError("No Edge/Chrome executable found; pass --edge PATH")


def txt(v):
    return "" if v is None else str(v)


# ---------------------------------------------------------------------------
# JavaScript snapshots (kept as strings to avoid Playwright's CSP-bearing eval
# string form; these are pure functions evaluated through CDP).
# ---------------------------------------------------------------------------
GEOM_JS = r"""
() => {
  const iw = window.innerWidth, ih = window.innerHeight;
  const q = (s, root) => (root || document).querySelector(s);
  const qa = (s, root) => Array.from((root || document).querySelectorAll(s));
  const round = n => Math.round(n * 10) / 10;
  const rect = el => {
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return {x: round(b.x), y: round(b.y), w: round(b.width), h: round(b.height), left: round(b.left), right: round(b.right), top: round(b.top), bottom: round(b.bottom), cx: round(b.left + b.width / 2), cy: round(b.top + b.height / 2)};
  };
  const visible = el => {
    if (!el) return false;
    const cs = getComputedStyle(el);
    const b = el.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden' && b.width > 0 && b.height > 0;
  };
  const topbar = document.getElementById('topbar');
  const nav = document.getElementById('sidebar');
  const main = document.getElementById('main');
  const brand = q('.brand', topbar);
  const add = q('.topbar-add-btn', topbar);
  const chip = q('.sync-chip', topbar);
  const refresh = q('.topbar-refresh', topbar);
  const topCS = topbar ? getComputedStyle(topbar) : null;
  const navCS = nav ? getComputedStyle(nav) : null;
  const items = qa('.nav-item', nav).map(el => {
    const label = q('.nav-label', el);
    const badge = q('.nav-badge, [data-following-badge]', el);
    const cs = getComputedStyle(el);
    const lc = label ? getComputedStyle(label) : null;
    return {
      nav: el.getAttribute('data-nav'), href: el.getAttribute('href'),
      text: (label ? label.textContent : el.innerText).trim(), innerText: el.innerText.trim(),
      rect: rect(el), labelRect: rect(label),
      labelSW: label ? label.scrollWidth : null, labelCW: label ? label.clientWidth : null,
      selfSW: el.scrollWidth, selfCW: el.clientWidth,
      display: cs.display, fontSize: cs.fontSize, lineHeight: cs.lineHeight,
      ariaCurrent: el.getAttribute('aria-current'), isActive: el.classList.contains('is-active'),
      tabIndex: el.tabIndex,
      badge: badge ? badge.textContent.trim() : '',
      badgeTitle: badge ? (badge.getAttribute('title') || '') : '',
      badgeClass: badge ? badge.className : ''
    };
  });
  const navRect = rect(nav);
  const inNav = i => !!(navRect && i.rect.left >= navRect.left - 0.5 && i.rect.right <= navRect.right + 0.5 && i.rect.top >= navRect.top - 0.5 && i.rect.bottom <= navRect.bottom + 0.5);
  const inViewport = i => i.rect.left >= -0.5 && i.rect.right <= iw + 0.5 && i.rect.top >= -0.5 && i.rect.bottom <= ih + 0.5;
  const fixed = {};
  [['brand', brand], ['add', add], ['chip', chip], ['refresh', refresh]].forEach(([k, el]) => {
    if (visible(el)) {
      fixed[k] = {rect: rect(el), text: el.innerText.trim(), title: el.getAttribute('title'), aria: el.getAttribute('aria-label'), disabled: !!el.disabled, sw: el.scrollWidth, cw: el.clientWidth, tag: el.tagName, href: el.getAttribute('href')};
    }
  });
  const leaf = [];
  Object.keys(fixed).forEach(k => leaf.push({name: k, rect: fixed[k].rect}));
  items.forEach(i => leaf.push({name: 'nav:' + i.nav, rect: i.rect}));
  const overlaps = [];
  for (let a = 0; a < leaf.length; a++) {
    for (let b = a + 1; b < leaf.length; b++) {
      const A = leaf[a].rect, B = leaf[b].rect;
      const ox = Math.min(A.right, B.right) - Math.max(A.left, B.left);
      const oy = Math.min(A.bottom, B.bottom) - Math.max(A.top, B.top);
      if (ox > 1 && oy > 1) overlaps.push({a: leaf[a].name, b: leaf[b].name, ox: round(ox), oy: round(oy)});
    }
  }
  const outFixed = Object.keys(fixed).filter(k => fixed[k].rect.left < -0.5 || fixed[k].rect.right > iw + 0.5 || fixed[k].rect.top < -0.5 || fixed[k].rect.bottom > ih + 0.5);
  const mainRect = rect(main);
  const mainCS = main ? getComputedStyle(main) : null;
  const allMainChildren = main ? qa(':scope > *', main).map(el => ({tag: el.tagName.toLowerCase(), id: el.id, cls: el.className, rect: rect(el), display: getComputedStyle(el).display})) : [];
  const view = main ? allMainChildren.find(el => el.id !== 'boot' && el.display !== 'none') : null;
  const viewEl = main ? qa(':scope > *', main).find(el => el.id !== 'boot' && getComputedStyle(el).display !== 'none') : null;
  const active = items.filter(i => i.isActive);
  const aria = items.filter(i => i.ariaCurrent === 'page');
  return {
    iw, ih, hash: location.hash, title: document.title, bodyRoute: document.body.getAttribute('data-route'),
    docSW: document.documentElement.scrollWidth, bodySW: document.body.scrollWidth,
    docCW: document.documentElement.clientWidth, docSH: document.documentElement.scrollHeight,
    topbar: topbar ? {rect: rect(topbar), tag: topbar.tagName.toLowerCase(), id: topbar.id, cls: topbar.className, position: topCS.position, display: topCS.display, flexWrap: topCS.flexWrap, alignItems: topCS.alignItems, overflowX: topCS.overflowX, overflowY: topCS.overflowY, padding: topCS.padding, gap: topCS.gap, zIndex: topCS.zIndex, bg: topCS.backgroundColor, borderBottom: topCS.borderBottomWidth + ' ' + topCS.borderBottomStyle + ' ' + topCS.borderBottomColor, boxShadow: topCS.boxShadow, backdropFilter: topCS.backdropFilter || topCS.webkitBackdropFilter} : null,
    nav: nav ? {tag: nav.tagName.toLowerCase(), id: nav.id, cls: nav.className, ariaLabel: nav.getAttribute('aria-label'), rect: navRect, sw: nav.scrollWidth, cw: nav.clientWidth, scrollLeft: nav.scrollLeft, canScroll: nav.scrollWidth > nav.clientWidth + 1, overflowX: navCS.overflowX, overflowY: navCS.overflowY, flexWrap: navCS.flexWrap, position: navCS.position, scrollbarWidth: navCS.scrollbarWidth, itemsCount: items.length, fullyInNav: items.filter(inNav).map(i => i.nav), fullyInViewport: items.filter(inViewport).map(i => i.nav), items} : null,
    fixed, outFixed, overlaps, leaf,
    brandScroll: brand ? {sw: brand.scrollWidth, cw: brand.clientWidth} : null,
    sidebarInsideTopbar: !!(nav && topbar && topbar.contains(nav)),
    isNavTag: !!(nav && nav.tagName.toLowerCase() === 'nav'),
    brandInsideTopbar: !!(brand && topbar && topbar.contains(brand)),
    addInsideTopbar: !!(add && topbar && topbar.contains(add)),
    chipInsideTopbar: !!(chip && topbar && topbar.contains(chip)),
    refreshInsideTopbar: !!(refresh && topbar && topbar.contains(refresh)),
    asideSidebarCount: document.querySelectorAll('aside.sidebar').length,
    allAsideCount: document.querySelectorAll('aside').length,
    oldMarkup: {sidebarInner: !!document.querySelector('.sidebar-inner'), sidebarFoot: !!document.querySelector('.sidebar-foot'), mobileMenuBtn: !!document.querySelector('.mobile-menu-btn'), topbarTitle: !!document.querySelector('.topbar-title'), topbarLeft: !!document.querySelector('.topbar-left'), sidebarScrim: !!(document.querySelector('#sidebarScrim') || document.querySelector('.sidebar-scrim'))},
    otherSidebarClassCount: Array.from(document.querySelectorAll('.sidebar')).filter(e => e.id !== 'sidebar').length,
    main: main ? {rect: mainRect, position: mainCS.position, paddingLeft: mainCS.paddingLeft, paddingRight: mainCS.paddingRight, marginLeft: mainCS.marginLeft, tabIndex: main.getAttribute('tabindex')} : null,
    view: view ? {tag: view.tag, id: view.id, cls: view.cls, rect: view.rect, text: viewEl ? viewEl.innerText.slice(0, 160) : ''} : null,
    allMainChildren,
    activeNavs: active.map(i => i.nav), activeAria: aria.map(i => i.nav),
    activeMatchesAria: active.length === 1 && aria.length === 1 && active[0] === aria[0]
  };
}
"""

ROUTE_JS = r"""
(route) => {
  const ROOTS = {home: '#main .hm-view', artists: '#main .av-view', following: '#main .following-view', crawler: '#main .crawler-page', eagle: '#main .eg-view', settings: '#main .st-view'};
  const round = n => Math.round(n * 10) / 10;
  const R = el => { if (!el) return null; const b = el.getBoundingClientRect(); return {x: round(b.x), y: round(b.y), w: round(b.width), h: round(b.height), left: round(b.left), right: round(b.right), top: round(b.top), bottom: round(b.bottom)}; };
  const main = document.querySelector('#main');
  const tb = R(document.querySelector('#topbar'));
  const mk = document.querySelector('#main > :not(#boot)');
  const kids = main ? Array.from(main.children).filter(el => el.id !== 'boot') : [];
  const root = document.querySelector(ROOTS[route]);
  const h = R(root);
  const items = Array.from(document.querySelectorAll('#sidebar .nav-item'));
  const act = items.filter(e => e.classList.contains('is-active'));
  const cur = items.filter(e => e.getAttribute('aria-current') === 'page');
  const badges = {};
  items.forEach(e => {
    const b = e.querySelector('.nav-badge, [data-following-badge]');
    badges[e.dataset.nav] = b ? {text: b.textContent.trim(), title: b.getAttribute('title') || '', cls: b.className} : null;
  });
  return {
    hash: location.hash, title: document.title, bodyRoute: document.body.getAttribute('data-route'),
    root: root ? {tag: root.tagName.toLowerCase(), id: root.id, cls: root.className, rect: h, visible: !!(root.getClientRects().length && h && h.w > 0 && h.h > 0), gapBelowTopbar: (h && tb) ? round(h.top - tb.bottom) : null} : null,
    mainChildren: kids.map(el => ({tag: el.tagName.toLowerCase(), id: el.id, cls: el.className, rect: R(el), display: getComputedStyle(el).display})),
    activeCount: act.length, activeNavs: act.map(e => e.dataset.nav), ariaCount: cur.length, ariaNavs: cur.map(e => e.dataset.nav),
    activeUniqueCorrect: act.length === 1 && cur.length === 1 && act[0] === cur[0] && act[0].dataset.nav === route,
    badges,
    h1: Array.from(document.querySelectorAll('#main h1')).map(e => e.innerText.trim().replace(/\s+/g, ' ')).slice(0, 3),
    h2: Array.from(document.querySelectorAll('#main h2')).map(e => e.innerText.trim().replace(/\s+/g, ' ')).slice(0, 4),
    rootText: root ? root.innerText.replace(/\s+/g, ' ').slice(0, 240) : '',
    mainRect: R(main), topbarRect: tb,
    artistCards: document.querySelectorAll('#main .artist-card').length,
    followingRows: document.querySelectorAll('[data-testid="following-row"]').length,
    drawerPresent: !!document.querySelector('#drawerRoot .drawer-layer'),
    modalPresent: !!document.querySelector('#modalRoot .modal-layer'),
    bodyOverflow: getComputedStyle(document.body).overflow,
    htmlOverflow: getComputedStyle(document.documentElement).overflow
  };
}
"""

MODAL_JS = r"""
() => {
  const layer = document.querySelector('#modalRoot .modal-layer');
  const modal = document.querySelector('#modalRoot .modal');
  const close = document.querySelector('#modalRoot .modal-close');
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect(); return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height)}; };
  return {
    present: !!layer, visible: !!(modal && modal.getClientRects().length && r(modal).w > 0),
    layerRole: layer ? layer.getAttribute('role') : null, ariaModal: layer ? layer.getAttribute('aria-modal') : null,
    title: modal ? (modal.querySelector('.modal-title') ? modal.querySelector('.modal-title').innerText.trim() : '') : '',
    rect: r(modal), closeExists: !!close, closeLabel: close ? (close.getAttribute('aria-label') || '') : '',
    closeRect: r(close), bodyOverflow: getComputedStyle(document.body).overflow
  };
}
"""

DRAWER_JS = r"""
() => {
  const layer = document.querySelector('#drawerRoot .drawer-layer');
  const drawer = document.querySelector('#drawerRoot .drawer');
  const scrim = document.querySelector('#drawerRoot .drawer-scrim');
  const close = document.querySelector('#drawerRoot .drawer-close');
  const name = document.querySelector('#drawerRoot .drawer-name');
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect(); return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height), right: Math.round(b.right), bottom: Math.round(b.bottom)}; };
  return {
    present: !!layer, visible: !!(drawer && drawer.getClientRects().length && r(drawer).w > 0),
    layerRole: layer ? layer.getAttribute('role') : null, ariaModal: layer ? layer.getAttribute('aria-modal') : null,
    name: name ? name.innerText.trim() : '', drawerRect: r(drawer), scrimRect: r(scrim), scrimTopElement: !!(scrim && document.elementFromPoint(8, Math.round(innerHeight / 2)) === scrim),
    closeExists: !!close, closeLabel: close ? (close.getAttribute('aria-label') || '') : '', closeRect: r(close),
    bodyOverflow: getComputedStyle(document.body).overflow
  };
}
"""

SCRIM_POINT_JS = r"""
() => {
  const s = document.querySelector('#drawerRoot .drawer-scrim');
  const d = document.querySelector('#drawerRoot .drawer');
  if (!s || !d) return null;
  const sr = s.getBoundingClientRect(), dr = d.getBoundingClientRect();
  for (let y = Math.max(4, sr.top + 4); y < Math.min(innerHeight - 4, sr.bottom); y += 12) {
    for (let x = 4; x < Math.min(innerWidth - 4, sr.right); x += 12) {
      if (x >= dr.left - 1 && x <= dr.right + 1 && y >= dr.top - 1 && y <= dr.bottom + 1) continue;
      const el = document.elementFromPoint(x, y);
      if (el === s || (el && el.classList && el.classList.contains('drawer-scrim'))) return {x: x, y: y, drawer: {x: Math.round(dr.x), y: Math.round(dr.y), w: Math.round(dr.width), h: Math.round(dr.height)}, vw: innerWidth, vh: innerHeight};
    }
  }
  return null;
}
"""

TOAST_JS = r"""
() => {
  const t = document.querySelector('#toastRoot .toast');
  if (!t) return null;
  return {text: t.innerText.trim(), cls: t.className, kind: t.getAttribute('data-toast-kind'), role: t.getAttribute('role')};
}
"""

EMPTY_JS = r"""
() => {
  const root = document.querySelector('#main .following-view');
  const empty = document.querySelector('[data-testid="following-empty"]');
  const title = document.querySelector('.fg-empty-title');
  const steps = document.querySelectorAll('[data-testid="following-empty-steps"] > li');
  const link = document.querySelector('[data-testid="following-empty-settings-link"]');
  const refresh = document.querySelector('[data-testid="following-empty-refresh"]');
  const nav = document.querySelector('.nav-item[data-nav="following"]');
  const badge = nav ? nav.querySelector('[data-following-badge], .nav-badge') : null;
  const r = el => { if (!el) return null; const b = el.getBoundingClientRect(); return {x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height)}; };
  return {
    hash: location.hash, title: document.title, viewPresent: !!root, emptyPresent: !!empty, emptyVisible: !!(empty && empty.getClientRects().length && r(empty).w > 0),
    emptyTitle: title ? title.innerText.trim() : '', steps: steps.length, emptyRect: r(empty), emptyScreenshotText: empty ? empty.innerText.replace(/\s+/g, ' ').slice(0, 200) : '',
    settingsLinkHref: link ? link.getAttribute('href') : null, settingsLinkExists: !!link, refreshButtonExists: !!refresh,
    navExists: !!nav, badgeExists: !!badge, badgeText: badge ? badge.textContent.trim() : null, badgeCountInNav: document.querySelectorAll('.nav-item[data-nav="following"] .nav-badge, .nav-item[data-nav="following"] [data-following-badge]').length,
    rowCount: document.querySelectorAll('[data-testid="following-row"]').length,
    docSW: document.documentElement.scrollWidth, bodySW: document.body.scrollWidth, iw: innerWidth,
    activeNavs: Array.from(document.querySelectorAll('#sidebar .nav-item.is-active')).map(e => e.dataset.nav),
    ariaNavs: Array.from(document.querySelectorAll('#sidebar .nav-item[aria-current="page"]')).map(e => e.dataset.nav)
  };
}
"""

NAV_SCROLL_JS = r"""
(navName) => {
  const nav = document.querySelector('#sidebar');
  const item = document.querySelector('#sidebar .nav-item[data-nav="' + navName + '"]');
  const nr = nav ? nav.getBoundingClientRect() : null, ir = item ? item.getBoundingClientRect() : null;
  const round = n => Math.round(n * 10) / 10;
  const R = b => b ? {x: round(b.x), y: round(b.y), w: round(b.width), h: round(b.height), left: round(b.left), right: round(b.right), top: round(b.top), bottom: round(b.bottom)} : null;
  return {
    nav: nr ? {rect: R(nr), sw: nav.scrollWidth, cw: nav.clientWidth, scrollLeft: round(nav.scrollLeft), maxScroll: Math.max(0, nav.scrollWidth - nav.clientWidth), overflowX: getComputedStyle(nav).overflowX} : null,
    item: ir ? {rect: R(ir), fullyInNav: ir.left >= nr.left - 0.5 && ir.right <= nr.right + 0.5 && ir.top >= nr.top - 0.5 && ir.bottom <= nr.bottom + 0.5, fullyInViewport: ir.left >= -0.5 && ir.right <= innerWidth + 0.5 && ir.top >= -0.5 && ir.bottom <= innerHeight + 0.5, text: item.innerText.trim(), active: item.classList.contains('is-active')} : null
  };
}
"""


# ---------------------------------------------------------------------------
# Event capture and classification
# ---------------------------------------------------------------------------
class PageState:
    def __init__(self, tag, mock_following=False):
        self.tag = tag
        self.mock_following = mock_following
        self.phase = {"name": "boot", "route": "-"}
        self.events = []
        self.requests = []
        self.blocked_writes = []

    def set_phase(self, name, route="-"):
        self.phase = {"name": name, "route": route}


def _url_path(url):
    try:
        return urlparse(url).path or "/"
    except Exception:
        return url or ""


def _is_local(url, base_host, base_port):
    try:
        u = urlparse(url)
        return (u.hostname or "").lower() in (base_host, "localhost", "127.0.0.1") and (u.port or (443 if u.scheme == "https" else 80)) == base_port
    except Exception:
        return False


def attach_state(page, state, base_url):
    base = urlparse(base_url)
    base_host = (base.hostname or "127.0.0.1").lower()
    base_port = base.port or (443 if base.scheme == "https" else 80)

    def on_console(msg):
        if msg.type != "error":
            return
        loc = msg.location or {}
        state.events.append({"kind": "console_error", "phase": state.phase["name"], "route": state.phase["route"], "text": msg.text, "location_url": loc.get("url", ""), "line": loc.get("lineNumber"), "col": loc.get("columnNumber")})

    def on_pageerror(err):
        state.events.append({"kind": "pageerror", "phase": state.phase["name"], "route": state.phase["route"], "text": str(err)[:1000], "stack": (getattr(err, "stack", "") or "")[:1500]})

    def on_response(resp):
        if resp.status >= 400:
            req = resp.request
            state.events.append({"kind": "http_error", "phase": state.phase["name"], "route": state.phase["route"], "status": resp.status, "url": resp.url, "method": req.method})

    def on_requestfailed(req):
        if req.method not in ("GET", "HEAD", "OPTIONS"):
            return  # guard-blocked write; already recorded in blocked_writes
        state.events.append({"kind": "request_failed", "phase": state.phase["name"], "route": state.phase["route"], "url": req.url, "method": req.method, "failure": req.failure or ""})

    def on_request(req):
        state.requests.append({"method": req.method, "url": req.url, "resource_type": req.resource_type, "at": time.time()})

    def handler(route, request):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            state.blocked_writes.append({"method": request.method, "url": request.url, "phase": state.phase["name"], "route": state.phase["route"]})
            route.abort("blockedbyclient")
            return
        if state.mock_following and request.method == "GET" and _url_path(request.url) == "/api/following":
            route.fulfill(status=200, headers={"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}, body=json.dumps(EMPTY_FOLLOWING, ensure_ascii=False))
            return
        route.continue_()

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("response", on_response)
    page.on("requestfailed", on_requestfailed)
    page.on("request", on_request)
    page.route("**/*", handler)


def classify_events(states, base_url):
    base = urlparse(base_url)
    host = (base.hostname or "127.0.0.1").lower()
    port = base.port or (443 if base.scheme == "https" else 80)
    known_404 = set()
    for st in states:
        for ev in st.events:
            if ev["kind"] == "http_error" and ev["status"] == 404 and _is_local(ev["url"], host, port) and RE_KNOWN_AVATAR.match(_url_path(ev["url"])):
                known_404.add(ev["url"])
    known_paths = set(_url_path(u) for u in known_404)
    classified = []
    for st in states:
        for ev in st.events:
            e = dict(ev)
            e["tag"] = st.tag
            loc = e.get("location_url", "")
            if e["kind"] == "console_error":
                t = e.get("text", "")
                generic404 = t.startswith("Failed to load resource") and "404" in t
                if generic404 and _is_local(loc, host, port):
                    e["class"] = "known_console_404" if _url_path(loc) in known_paths else "unexpected_console"
                elif generic404 and loc and not _is_local(loc, host, port):
                    e["class"] = "external_console"
                elif generic404 and not loc and known_paths:
                    e["class"] = "known_console_404"
                else:
                    e["class"] = "unexpected_console"
            elif e["kind"] == "pageerror":
                e["class"] = "unexpected_pageerror"
            elif e["kind"] == "http_error":
                if _is_local(e["url"], host, port):
                    if e["status"] == 404 and RE_KNOWN_AVATAR.match(_url_path(e["url"])):
                        e["class"] = "known_avatar_404"
                    else:
                        e["class"] = "unexpected_http"
                else:
                    e["class"] = "external_http"
            elif e["kind"] == "request_failed":
                failure = e.get("failure", "")
                if _is_local(e["url"], host, port):
                    e["class"] = "unexpected_request_failed"
                else:
                    e["class"] = "external_aborted" if "ERR_ABORTED" in failure else "external_request_failed"
            else:
                e["class"] = "unexpected_unknown"
            classified.append(e)
    return classified, known_404


def unexpected_events(classified):
    allowed_ok = {"known_console_404", "known_avatar_404", "external_console", "external_http", "external_aborted", "external_request_failed"}
    return [e for e in classified if e["class"] not in allowed_ok]


# ---------------------------------------------------------------------------
# Browser interaction helpers
# ---------------------------------------------------------------------------
def app_ready(page, base_url, route):
    """Wait for the boot chrome and the route's view root/loaded state."""
    page.wait_for_selector("#sidebar .nav-item", state="visible", timeout=30000)
    page.wait_for_selector(ROOT_SELECTOR[route], state="visible", timeout=25000)
    extra = READY_SELECTOR.get(route)
    if extra:
        try:
            page.wait_for_selector(extra, state="visible", timeout=25000)
        except PlaywrightError:
            # Do not abort here: the route checks below report what is missing.
            pass
    page.wait_for_timeout(250)


def wait_hash(page, route, timeout=10000):
    page.wait_for_function("(h) => location.hash === h", arg="#/" + route, timeout=timeout)


def click_nav(page, state, route, settle_ms=250):
    state.set_phase("route:" + route, route)
    loc = page.locator('#sidebar .nav-item[data-nav="%s"]' % route)
    loc.click(timeout=8000)
    wait_hash(page, route)
    app_ready(page, "", route)
    if settle_ms:
        page.wait_for_timeout(settle_ms)


def snap(page, out_dir, shots, name, caption, route="-", clip=None, wait_ms=0, full_page=False):
    if wait_ms:
        page.wait_for_timeout(wait_ms)
    try:
        page.evaluate("() => (document.fonts && document.fonts.ready) ? document.fonts.ready.then(() => true) : true")
    except Exception:
        pass
    path = out_dir / name
    kwargs = {"path": str(path)}
    if clip:
        kwargs["clip"] = clip
    if full_page:
        kwargs["full_page"] = True
    page.screenshot(**kwargs)
    shots.append({"file": name, "path": str(path), "caption": caption, "route": route, "clip": clip, "full_page": full_page})
    return name


def geom(page):
    return page.evaluate(GEOM_JS)


def route_snapshot(page, route):
    return page.evaluate(ROUTE_JS, route)


def check_route(report, rs, route, prefix="", width_label=""):
    """Common route assertions. Returns bool."""
    ok_all = True
    sfx = (prefix + "-" if prefix else "") + route
    ok = report.check(rs["hash"] == "#/" + route, sfx + "-hash", "路由/激活", "hash=%s expected=#/%s" % (rs["hash"], route))
    ok_all = ok_all and ok
    root = rs.get("root")
    ok = report.check(bool(root and root.get("visible")), sfx + "-root-rendered", "路由/激活", "root=%s visible=%s rect=%s" % ((root or {}).get("cls"), (root or {}).get("visible"), (root or {}).get("rect")))
    ok_all = ok_all and ok
    title_blob = (rs.get("title") or "") + " " + " ".join(rs.get("h1") or []) + " " + " ".join(rs.get("h2") or [])
    tok = TITLE_TOKEN.get(route, ROUTE_LABEL.get(route, ""))
    ok = report.check(tok in title_blob, sfx + "-title", "路由/激活", "title=%s h1=%s h2=%s; token=%s" % (rs.get("title"), rs.get("h1"), rs.get("h2"), tok))
    ok_all = ok_all and ok
    if route == "home":
        ok = report.check(rs["activeCount"] == 0 and rs["ariaCount"] == 0, sfx + "-no-forced-active", "路由/激活", "home active=%s aria=%s (首页不在 5 项菜单中，不应强制高亮)" % (rs["activeNavs"], rs["ariaNavs"]))
    else:
        ok = report.check(rs["activeUniqueCorrect"], sfx + "-unique-active", "路由/激活", "is-active=%s aria-current=%s (仅 1 项且正确)" % (rs["activeNavs"], rs["ariaNavs"]))
    ok_all = ok_all and ok
    visible_kids = [k for k in rs.get("mainChildren", []) if k.get("display") != "none" and (k.get("rect") or {}).get("h", 0) > 0]
    root_cls = (root or {}).get("cls", "")
    ok = report.check(len(visible_kids) == 1 and visible_kids[0].get("cls") == root_cls, sfx + "-single-view-root", "路由/激活", "visible main children=%s; root cls=%s" % ([k.get("cls") for k in visible_kids], root_cls))
    ok_all = ok_all and ok
    gap = root.get("gapBelowTopbar") if root else None
    main_rect = rs.get("mainRect") or {}
    tb_rect = rs.get("topbarRect") or {}
    ok = report.check(gap is not None and gap >= -0.5 and main_rect.get("x", 0) >= -0.5 and abs(main_rect.get("w", 0) - tb_rect.get("w", 0)) <= 1, sfx + "-below-topbar", "路由/激活", "view.top-topbar.bottom=%s main.x=%s main.w=%s topbar.w=%s" % (gap, main_rect.get("x"), main_rect.get("w"), tb_rect.get("w")))
    ok_all = ok_all and ok
    return ok_all


def print_header(title):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


# ---------------------------------------------------------------------------
# Main verification run
# ---------------------------------------------------------------------------
def run(args, report, out_dir, edge_path, states, shots, artifacts):
    base_url = args.base_url.rstrip("/")
    base_host = (urlparse(base_url).hostname or "127.0.0.1").lower()
    base_port = urlparse(base_url).port or (443 if urlparse(base_url).scheme == "https" else 80)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=edge_path, args=["--disable-background-networking", "--disable-component-update"])
        browser_version = browser.version

        # ==================================================================
        # A. Desktop 1440x900: structure, interactions, all routes
        # ==================================================================
        ctx = browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page = ctx.new_page()
        st = PageState("real-8788")
        states.append(st)
        attach_state(page, st, base_url)
        st.set_phase("desktop-home", "home")
        page.goto(base_url + "/", wait_until="domcontentloaded")
        page.wait_for_selector("#sidebar .nav-item", state="visible", timeout=30000)
        page.wait_for_selector("#app:not(.is-booting)", state="attached", timeout=15000)
        app_ready(page, base_url, "home")
        g0 = geom(page)
        page.wait_for_timeout(350)

        print_header("A1. 结构与 1440×900 桌面几何")
        nv = g0.get("nav") or {}
        tb = g0.get("topbar") or {}
        items = nv.get("items", [])
        brand_rect = (g0.get("fixed", {}).get("brand") or {}).get("rect")
        report.check(g0["hash"] == "#/home", "struct-initial-home", "结构与几何", "GET / -> hash=%s title=%s" % (g0["hash"], g0["title"]))
        report.check(g0["sidebarInsideTopbar"], "struct-sidebar-in-topbar", "结构与几何", "#sidebar parent=%s inside #topbar=%s; topbar tag/class=%s#%s.%s" % ("nav (inferred)" if nv else "missing", g0["sidebarInsideTopbar"], tb.get("tag"), tb.get("id"), tb.get("cls")))
        report.check(g0["sidebarInsideTopbar"] and g0["isNavTag"] and nv.get("position") not in ("fixed", "absolute"), "struct-sidebar-not-fixed-aside", "结构与几何", "#sidebar tag=%s position=%s rect=%s; aspect=inside topbar" % (nv.get("tag"), nv.get("position"), nv.get("rect")))
        report.check(g0["asideSidebarCount"] == 0 and g0["otherSidebarClassCount"] == 0, "struct-no-old-aside", "结构与几何", "aside.sidebar=%d; other .sidebar(excl #sidebar)=%d; aside total on home=%d" % (g0["asideSidebarCount"], g0["otherSidebarClassCount"], g0["allAsideCount"]))
        old_rem = [k for k, v in (g0.get("oldMarkup") or {}).items() if v]
        report.check(not old_rem, "struct-old-markup-gone", "结构与几何", "old sidebar markup remaining=%s" % old_rem)
        report.check(g0["brandInsideTopbar"] and g0["addInsideTopbar"] and g0["chipInsideTopbar"] and g0["refreshInsideTopbar"], "struct-controls-in-topbar", "结构与几何", "brand=%s add=%s sync-chip=%s refresh=%s all inside #topbar" % (g0["brandInsideTopbar"], g0["addInsideTopbar"], g0["chipInsideTopbar"], g0["refreshInsideTopbar"]))
        report.check(g0["brandInsideTopbar"] and bool(brand_rect) and g0.get("brandScroll", {}).get("sw", 0) <= g0.get("brandScroll", {}).get("cw", 0) + 1, "struct-brand-readable", "结构与几何", "brand text='%s' rect=%s scroll=%s/%s" % ((g0["fixed"].get("brand") or {}).get("text"), brand_rect, g0.get("brandScroll", {}).get("sw"), g0.get("brandScroll", {}).get("cw")))
        report.check([i.get("nav") for i in items] == ROUTE_ORDER and len(items) == 5, "struct-five-nav-items", "结构与几何", "nav-item count=%d order=%s hrefs=%s" % (len(items), [i.get("nav") for i in items], [i.get("href") for i in items]))
        report.check(all(i.get("tabIndex", -1) >= 0 for i in items), "struct-nav-keyboard-focusable", "结构与几何", "all 5 anchors tabIndex>=0")
        report.check(len(g0.get("allMainChildren", [])) == 1 and g0["allMainChildren"][0].get("cls") == g0["view"]["cls"] if g0.get("view") else False, "struct-main-single-view", "结构与几何", "main children=%s" % [(c.get("tag"), c.get("cls")) for c in g0.get("allMainChildren", [])])
        vrect = (g0.get("view") or {}).get("rect") or {}
        main_rect = (g0.get("main") or {}).get("rect") or {}
        pad_l = float(txt((g0.get("main") or {}).get("paddingLeft")).replace("px", "") or 0)
        report.check(main_rect.get("x") == 0 and abs(main_rect.get("w", 0) - 1440) <= 1 and vrect.get("left", 999) >= 0 and vrect.get("left", 999) <= pad_l + 2, "struct-main-no-old-sidebar-gap", "结构与几何", "main rect=%s paddingLeft=%s; first view=%s rect=%s (starts at main.left+padding, 24px)" % (main_rect, (g0.get("main") or {}).get("paddingLeft"), (g0.get("view") or {}).get("cls"), vrect))
        report.check((tb.get("position") in ("sticky", "relative", "static")) and tb.get("rect", {}).get("h") == 56 and tb.get("rect", {}).get("w") == 1440 and tb.get("rect", {}).get("x") == 0, "struct-topbar-sticky-56", "结构与几何", "topbar pos=%s rect=%s bg=%s z=%s" % (tb.get("position"), tb.get("rect"), tb.get("bg"), tb.get("zIndex")))

        # nav labels: complete, horizontal, same row, hit area
        label_trunc = [i.get("nav") for i in items if i.get("labelSW") is None or i.get("labelCW") is None or i["labelSW"] > i["labelCW"] + 1]
        self_trunc = [i.get("nav") for i in items if i.get("selfSW", 0) > i.get("selfCW", 0) + 1]
        ys = [i["rect"]["y"] for i in items]
        same_row = max(ys) - min(ys) <= 1.0 if ys else False
        hs = [i["rect"]["h"] for i in items]
        ws = [i["rect"]["w"] for i in items]
        cy = [(i["rect"]["y"] + i["rect"]["h"] / 2) for i in items]
        brand_cy = (brand_rect["y"] + brand_rect["h"] / 2) if brand_rect else -1
        report.check(same_row and all(abs(c - brand_cy) <= 2 for c in cy), "geom-1440-nav-single-row", "结构与几何", "item y=%s centers=%s brandCenter=%s -> single row centered in 56px" % (sorted(set(ys)), [round(c, 1) for c in cy], round(brand_cy, 1)))
        report.check(not label_trunc and not self_trunc, "geom-1440-labels-untruncated", "结构与几何", "label.sw<=label.cw+1: %s; item.sw<=item.cw+1: %s; widths=%s heights=%s" % (not label_trunc, not self_trunc, ws, hs))
        report.check(ws and min(ws) >= 36 and min(hs) >= 34, "geom-1440-nav-targets", "结构与几何", "nav target min width=%spx, height=%spx; per-item H=%s" % (min(ws) if ws else None, min(hs) if hs else None, hs))
        report.check(not g0.get("outFixed") and not g0.get("overlaps"), "geom-1440-fixed-controls-in-view-no-overlap", "结构与几何", "fixed=%s; out=%s; overlaps=%s; X: brand=%s add=%s chip=%s refresh=%s" % ({k: v.get("rect") for k, v in g0.get("fixed", {}).items()}, g0.get("outFixed"), g0.get("overlaps"), brand_rect and brand_rect.get("x"), (g0["fixed"].get("add") or {}).get("rect", {}).get("x"), (g0["fixed"].get("chip") or {}).get("rect", {}).get("x"), (g0["fixed"].get("refresh") or {}).get("rect", {}).get("x")))
        fixture_fixed = {k: (v.get("rect"), v.get("text")) for k, v in g0.get("fixed", {}).items()}
        artifacts["desktop_structure"] = {
            "topbar": tb, "nav": {k: nv.get(k) for k in ("tag", "id", "cls", "rect", "sw", "cw", "overflowX", "flexWrap", "position", "itemsCount")},
            "items": [{k: i.get(k) for k in ("nav", "text", "href", "rect", "labelSW", "labelCW", "selfSW", "selfCW", "badge", "badgeTitle", "ariaCurrent", "isActive")} for i in items],
            "fixed": {k: {"rect": v[0], "text": v[1]} for k, v in fixture_fixed.items()},
            "main": g0.get("main"), "view": g0.get("view"), "asideSidebarCount": g0["asideSidebarCount"], "allAsideCount": g0["allAsideCount"],
        }
        report.observe("desktop-targets", "1440 点击目标实测：nav-item 高=%spx（宽 %s px），brand=%s，add=%s，sync-chip=%s，refresh=%s；36px 检查按 ≤860 移动导航项/右侧控件执行，桌面值单列记录。" % (sorted(set(hs)), ws, (g0["fixed"].get("brand") or {}).get("rect", {}).get("h"), (g0["fixed"].get("add") or {}).get("rect", {}).get("h"), (g0["fixed"].get("chip") or {}).get("rect", {}).get("h"), (g0["fixed"].get("refresh") or {}).get("rect", {}).get("h")))

        snap(page, out_dir, shots, "home-1440x900.png", "1440×900 首页（初始，顶栏横排、无弹层）", route="home", wait_ms=350)

        # ---------------- 添加画师 modal: Esc then close button ----------------
        print_header("A2. 交互：添加画师弹窗（Esc / 关闭按钮）")
        st.set_phase("interaction:modal-esc", "home")
        page.locator("#topbar .topbar-add-btn").click(timeout=8000)
        page.wait_for_selector("#modalRoot .modal-layer", state="visible", timeout=8000)
        page.wait_for_selector("#modalRoot .modal", state="visible", timeout=5000)
        page.wait_for_timeout(250)
        mobj = page.evaluate(MODAL_JS)
        report.check(mobj["present"] and mobj["visible"] and mobj["title"] == "导入一位新画师", "modal-open-title", "交互：弹窗", "topbar-add-btn click -> title='%s' role=%s aria-modal=%s rect=%s" % (mobj["title"], mobj["layerRole"], mobj["ariaModal"], mobj["rect"]))
        report.check(mobj["closeExists"] and "关闭" in (mobj["closeLabel"] or ""), "modal-close-affordance", "交互：弹窗", "modal-close aria-label='%s' rect=%s; bodyOverflow=%s" % (mobj["closeLabel"], mobj["closeRect"], mobj["bodyOverflow"]))
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#modalRoot .modal-layer')", timeout=5000)
        page.wait_for_timeout(200)
        m_closed1 = page.evaluate(MODAL_JS)
        rs = route_snapshot(page, "home")
        report.check((not m_closed1["present"]) and rs["hash"] == "#/home" and not rs["modalPresent"], "modal-esc-closes", "交互：弹窗", "Escape -> modal present=%s hash=%s bodyOverflow=%s" % (m_closed1["present"], rs["hash"], rs["bodyOverflow"]))
        st.set_phase("interaction:modal-close-btn", "home")
        page.locator("#topbar .topbar-add-btn").click(timeout=8000)
        page.wait_for_selector("#modalRoot .modal-layer", state="visible", timeout=8000)
        page.wait_for_timeout(200)
        m2 = page.evaluate(MODAL_JS)
        page.locator('#modalRoot .modal-close[data-action="close-modal"]').click(timeout=5000)
        page.wait_for_function("() => !document.querySelector('#modalRoot .modal-layer')", timeout=5000)
        page.wait_for_timeout(200)
        m_closed2 = page.evaluate(MODAL_JS)
        rs = route_snapshot(page, "home")
        report.check(m2["present"] and (not m_closed2["present"]) and rs["hash"] == "#/home", "modal-close-button-closes", "交互：弹窗", "reopen title='%s'; click × -> present=%s hash=%s" % (m2["title"], m_closed2["present"], rs["hash"]))

        # ---------------- 顶栏刷新：GET-only + toast ----------------
        print_header("A3. 交互：顶栏刷新按钮（只读 GET / toast）")
        st.set_phase("interaction:refresh", "home")
        req_mark = len(st.requests)
        btn0 = page.locator("#topbar .topbar-refresh")
        btn0_exists = btn0.count() > 0
        btn0_disabled = btn0.is_disabled() if btn0_exists else None
        btn0.click(timeout=8000)
        try:
            page.wait_for_function("() => { const t = document.querySelector('#toastRoot .toast'); return !!(t && /已刷新|失败|错误|not defined|undefined/.test(t.innerText)); }", timeout=20000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(250)
        toast = page.evaluate(TOAST_JS)
        try:
            page.wait_for_selector("#topbar .topbar-refresh:not([disabled])", state="visible", timeout=15000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(350)
        btn1 = page.locator("#topbar .topbar-refresh")
        btn1_exists = btn1.count() > 0
        btn1_disabled = btn1.is_disabled() if btn1_exists else None
        rq = [r for r in st.requests[req_mark:] if "/api/" in r["url"]]
        api_calls = [(r["method"], _url_path(r["url"])) for r in rq]
        get_calls = [r for r in rq if r["method"] in ("GET", "HEAD", "OPTIONS")]
        bad_methods = [r for r in rq if r["method"] not in ("GET", "HEAD", "OPTIONS")]
        paths = set(p for _, p in api_calls)
        need_paths = {"/api/artists", "/api/settings", "/api/sync/status", "/api/eagle/status", "/api/crawler/status"}
        report.check(btn0_exists and btn0_disabled is False, "refresh-button-present-enabled", "交互：刷新", "button exists=%s enabled=%s aria-label=%s title=%s" % (btn0_exists, btn0_disabled is False, (g0["fixed"].get("refresh") or {}).get("aria"), (g0["fixed"].get("refresh") or {}).get("title")))
        report.check(toast is not None and toast.get("kind") == "ok" and "已刷新" in (toast.get("text") or "") and not any(k in (toast or {}).get("text", "") for k in ("失败", "错误", "undefined", "not defined")), "refresh-toast-ok", "交互：刷新", "toast=%s" % toast)
        report.check(need_paths.issubset(paths) and len([r for r in rq if r["method"] == "GET"]) >= 5, "refresh-triggered-get-requests", "交互：刷新", "after click API calls=%s; required subset ok=%s" % (api_calls, need_paths.issubset(paths)))
        report.check(len(bad_methods) == 0 and len(st.blocked_writes) == 0, "refresh-no-non-get", "交互：刷新", "non-GET API calls=%s; blocked non-GET requests (all phases so far)=%s" % (bad_methods, st.blocked_writes))
        report.check(btn1_exists and btn1_disabled is False, "refresh-button-reenabled", "交互：刷新", "after complete: exists=%s disabled=%s; refresh icon spin not required when idle" % (btn1_exists, btn1_disabled))
        g_after_refresh = geom(page)
        rs = route_snapshot(page, "home")
        report.check(g_after_refresh["nav"]["itemsCount"] == 5 and rs["hash"] == "#/home" and rs["root"] and rs["root"]["visible"], "refresh-preserves-chrome-and-view", "交互：刷新", "after refresh nav items=%d hash=%s rootVisible=%s active=%s" % (g_after_refresh["nav"]["itemsCount"], rs["hash"], rs["root"]["visible"], rs["activeNavs"]))
        artifacts["refresh"] = {"toast": toast, "api_calls": api_calls, "get_count": len(get_calls), "bad_methods": bad_methods, "blocked_writes": list(st.blocked_writes)}
        # let the success toast auto-dismiss (3.6s) if it is still there; not required for next checks
        try:
            page.wait_for_function("() => !document.querySelector('#toastRoot .toast')", timeout=6000)
        except PlaywrightError:
            pass

        # ---------------- Route 1: 画师档案 (+ drawer Esc/scrim) ----------------
        print_header("A4. 路由点击 + 画师档案抽屉（Esc / 遮罩）")
        routes_log = {}
        click_nav(page, st, "artists")
        rs = route_snapshot(page, "artists")
        routes_log["artists"] = rs
        check_route(report, rs, "artists")
        report.check(len(rs["h1"]) > 0 and "画师档案" in " ".join(rs["h1"]) and rs["artistCards"] > 0, "artists-content", "各页基本渲染", "h1=%s cards=%d title=%s" % (rs["h1"], rs["artistCards"], rs["title"]))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(250)
        snap(page, out_dir, shots, "artists-1440x900.png", "1440×900 画师档案（横排顶栏 + 档案页）", route="artists", wait_ms=250)

        # drawer via first card, close via Escape
        st.set_phase("interaction:drawer-esc", "artists")
        first_card = page.locator("#main .av-view .artist-card").first
        card_count = page.locator("#main .av-view .artist-card").count()
        first_name = (first_card.get_attribute("aria-label") or "").strip()
        first_card.click(timeout=8000)
        page.wait_for_selector("#drawerRoot .drawer-layer", state="visible", timeout=8000)
        try:
            page.wait_for_selector("#drawerRoot .drawer-name", state="visible", timeout=15000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(300)
        dobj = page.evaluate(DRAWER_JS)
        report.check(dobj["present"] and dobj["visible"] and bool(dobj["name"]), "drawer-open-from-first-card", "交互：抽屉", "cards=%d; click first aria-label='%s' -> drawer name='%s' role=%s aria-modal=%s rect=%s close=%s bodyOverflow=%s" % (card_count, first_name, dobj["name"], dobj["layerRole"], dobj["ariaModal"], dobj["drawerRect"], dobj["closeLabel"], dobj["bodyOverflow"]))
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=5000)
        page.wait_for_timeout(200)
        after_esc = page.evaluate(DRAWER_JS)
        rs = route_snapshot(page, "artists")
        report.check((not after_esc["present"]) and rs["hash"] == "#/artists" and rs["activeUniqueCorrect"] and not rs["drawerPresent"], "drawer-esc-closes", "交互：抽屉", "Escape -> drawer present=%s hash=%s active=%s bodyOverflow=%s" % (after_esc["present"], rs["hash"], rs["activeNavs"], rs["bodyOverflow"]))

        # reopen -> click real scrim point
        st.set_phase("interaction:drawer-scrim", "artists")
        page.locator("#main .av-view .artist-card").first.click(timeout=8000)
        page.wait_for_selector("#drawerRoot .drawer-layer", state="visible", timeout=8000)
        try:
            page.wait_for_selector("#drawerRoot .drawer-name", state="visible", timeout=15000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(350)
        pt = page.evaluate(SCRIM_POINT_JS)
        scrim_clicked = False
        if pt:
            page.mouse.click(pt["x"], pt["y"])
            scrim_clicked = True
            try:
                page.wait_for_function("() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=5000)
            except PlaywrightError:
                pass
            page.wait_for_timeout(250)
        after_scrim = page.evaluate(DRAWER_JS)
        rs = route_snapshot(page, "artists")
        report.check(bool(pt) and scrim_clicked and (not after_scrim["present"]) and rs["hash"] == "#/artists" and rs["activeUniqueCorrect"], "drawer-scrim-closes", "交互：抽屉", "reopen -> scrim point=%s real mouse click -> drawer present=%s hash=%s active=%s bodyOverflow=%s" % (pt, after_scrim["present"], rs["hash"], rs["activeNavs"], rs["bodyOverflow"]))
        artifacts["drawer"] = {"first_card": first_name, "open_name": dobj["name"], "open_rect": dobj["drawerRect"], "scrim_point": pt}

        # ---------------- Route 2: 关注列表 ----------------
        print_header("A5. 路由：关注列表（真实收件箱）")
        click_nav(page, st, "following", settle_ms=400)
        try:
            page.wait_for_selector('[data-testid="following-row"]', state="visible", timeout=20000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(500)
        rs = route_snapshot(page, "following")
        routes_log["following"] = rs
        check_route(report, rs, "following")
        fb = rs["badges"].get("following")
        rows_n = rs["followingRows"]
        report.check(rs["root"] and "关注列表" in (rs["title"] + " " + " ".join(rs["h1"]) + " " + " ".join(rs["h2"])) and rows_n > 0, "following-content", "各页基本渲染", "title=%s h1=%s rows=%d root.h=%s" % (rs["title"], rs["h1"], rows_n, (rs["root"] or {}).get("rect", {}).get("h")))
        report.check(bool(fb) and fb.get("text") == "99+" and bool(fb.get("title")) and "尚未加入档案" in fb.get("title", ""), "following-badge-real", "交互：关注 badge", ".nav-item[data-nav=following] badge=%s (title='%s'); rows=%d" % (fb, fb.get("title") if fb else None, rows_n))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        snap(page, out_dir, shots, "following-1440x900.png", "1440×900 关注列表（真实 215 条、badge 99+）", route="following", wait_ms=350)

        # ---------------- Route 3: 爬虫列表 ----------------
        print_header("A6. 路由：爬虫列表")
        click_nav(page, st, "crawler", settle_ms=400)
        rs = route_snapshot(page, "crawler")
        routes_log["crawler"] = rs
        check_route(report, rs, "crawler")
        cb = rs["badges"].get("crawler")
        report.check(bool(rs["root"]) and rs["root"]["visible"] and "爬虫列表" in " ".join(rs["h1"]), "crawler-content", "各页基本渲染", "h1=%s root rect=%s crawler badge=%s" % (rs["h1"], (rs["root"] or {}).get("rect"), cb))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(250)
        snap(page, out_dir, shots, "crawler-1440x900.png", "1440×900 爬虫列表", route="crawler", wait_ms=250)

        # ---------------- Route 4: Eagle 档案 ----------------
        print_header("A7. 路由：Eagle 档案")
        click_nav(page, st, "eagle", settle_ms=500)
        rs = route_snapshot(page, "eagle")
        routes_log["eagle"] = rs
        check_route(report, rs, "eagle")
        report.check(bool(rs["root"]) and rs["root"]["visible"] and ("Eagle" in " ".join(rs["h1"]) or "Eagle" in rs["title"]), "eagle-content", "各页基本渲染", "title=%s h1=%s root rect=%s" % (rs["title"], rs["h1"], (rs["root"] or {}).get("rect")))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        snap(page, out_dir, shots, "eagle-1440x900.png", "1440×900 Eagle 档案", route="eagle", wait_ms=300)

        # ---------------- Route 5: 设置 + plugin card ----------------
        print_header("A8. 路由：设置（插件卡）")
        click_nav(page, st, "settings", settle_ms=500)
        rs = route_snapshot(page, "settings")
        routes_log["settings"] = rs
        check_route(report, rs, "settings")
        ext = page.evaluate("""() => {
          const card = document.querySelector('[data-testid="settings-extension-card"]');
          const title = card ? card.querySelector('.st-ext-title') : null;
          const steps = card ? card.querySelectorAll('.st-ext-step').length : 0;
          const r = card ? card.getBoundingClientRect() : null;
          return {exists: !!card, visible: !!(card && card.getClientRects().length && r && r.width > 0), title: title ? title.innerText.trim() : '', steps: steps, rect: r ? {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)} : null, h1: Array.from(document.querySelectorAll('#main h1')).map(e => e.innerText.trim())};
        }""")
        report.check(bool(rs["root"]) and rs["root"]["visible"] and "设置" in " ".join(rs["h1"]), "settings-content", "各页基本渲染", "h1=%s root rect=%s" % (rs["h1"], (rs["root"] or {}).get("rect")))
        report.check(ext["exists"] and ext["visible"] and ext["title"] == "Chrome 关注采集插件" and ext["steps"] == 4, "settings-plugin-card", "各页基本渲染", "card[data-testid=settings-extension-card] visible=%s title='%s' steps=%d rect=%s" % (ext["visible"], ext["title"], ext["steps"], ext["rect"]))
        artifacts["settings_ext"] = ext
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        snap(page, out_dir, shots, "settings-1440x900.png", "1440×900 设置页（含插件安装卡）", route="settings", wait_ms=300)

        # ---------------- brand -> #/artists ----------------
        print_header("A9. 交互：brand 点击 -> #/artists")
        st.set_phase("interaction:brand", "settings")
        hash_before = page.evaluate("() => location.hash")
        page.locator("#topbar .brand").click(timeout=8000)
        wait_hash(page, "artists")
        app_ready(page, base_url, "artists")
        rs = route_snapshot(page, "artists")
        check_route(report, rs, "artists", prefix="brand-click")
        report.check(hash_before == "#/settings" and rs["hash"] == "#/artists" and rs["activeUniqueCorrect"], "brand-to-artists", "交互：brand", "from hash=%s click .brand -> hash=%s active=%s aria=%s" % (hash_before, rs["hash"], rs["activeNavs"], rs["ariaNavs"]))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)

        # ---------------- topbar close-up (1440) ----------------
        print_header("A10. 顶栏特写截图（1440×900) ")
        g_now = geom(page)
        th = int(round(g_now["topbar"]["rect"]["h"]))
        clip = {"x": 0, "y": 0, "width": 1440, "height": th}
        snap(page, out_dir, shots, "topbar-1440x900.png", "1440×900 顶栏特写（clip 0,%d,1440x%d；画师档案激活）" % (0, th), route="artists", clip=clip, wait_ms=250)
        artifacts["topbar_clip_1440"] = {"clip": clip, "topbar": g_now["topbar"]}

        # ==================================================================
        # B. Isolated empty-inbox context (mock only GET /api/following)
        # ==================================================================
        print_header("B1. 关注页空态 + 空收件箱 badge 逻辑（隔离上下文，仅 mock GET /api/following）")
        ctx2 = browser.new_context(locale="zh-CN", viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        page2 = ctx2.new_page()
        st2 = PageState("mock-empty-following", mock_following=True)
        states.append(st2)
        attach_state(page2, st2, base_url)
        st2.set_phase("mock-following", "following")
        page2.goto(base_url + "/#/following", wait_until="domcontentloaded")
        try:
            page2.wait_for_selector("[data-testid=\"following-empty\"]", state="visible", timeout=25000)
        except PlaywrightError:
            pass
        page2.wait_for_timeout(500)
        eo = page2.evaluate(EMPTY_JS)
        e_rs = route_snapshot(page2, "following")
        report.check(eo["hash"] == "#/following" and eo["viewPresent"] and eo["emptyVisible"] and eo["rowCount"] == 0, "empty-view-rendered", "关注空态/badge", "hash=%s following-view=%s empty visible=%s rows=%d title=%s" % (eo["hash"], eo["viewPresent"], eo["emptyVisible"], eo["rowCount"], eo["emptyTitle"]))
        report.check(eo["emptyTitle"] == "关注列表还是空的" and eo["steps"] == 4, "empty-content", "关注空态/badge", "title='%s' steps=%d rect=%s; text='%s'" % (eo["emptyTitle"], eo["steps"], eo["emptyRect"], eo["emptyScreenshotText"]))
        report.check(e_rs["activeUniqueCorrect"] and e_rs["activeNavs"] == ["following"] and eo["navExists"], "empty-route-active", "关注空态/badge", "active=%s aria=%s; .nav-item[data-nav=following] exists=%s" % (e_rs["activeNavs"], e_rs["ariaNavs"], eo["navExists"]))
        report.check(eo["settingsLinkExists"] and eo["settingsLinkHref"] == "#/settings" and eo["refreshButtonExists"], "empty-actions-present", "关注空态/badge", "settings-link=%s refresh-button-exists=%s" % (eo["settingsLinkHref"], eo["refreshButtonExists"]))
        report.check((not eo["badgeExists"]) and eo["badgeCountInNav"] == 0 and eo["badgeText"] is None, "empty-following-no-badge", "关注空态/badge", ".nav-item[data-nav=following] badgeExists=%s badgeCount=%d badgeText=%s (new_count=0 -> badgeHTML '')" % (eo["badgeExists"], eo["badgeCountInNav"], eo["badgeText"]))
        report.check(not st2.blocked_writes, "empty-context-read-only", "关注空态/badge", "mock context non-GET requests=%s; GET /api/following fulfilled empty only" % st2.blocked_writes)
        snap(page2, out_dir, shots, "following-empty-mock-1440x900.png", "1440×900 关注空态（隔离上下文 mock 空收件箱；badge 消失）", route="following", wait_ms=250)
        artifacts["empty_1440"] = eo

        # empty-state -> settings link -> plugin card
        st2.set_phase("mock-following-settings", "settings")
        page2.locator('[data-testid="following-empty-settings-link"]').click(timeout=8000)
        wait_hash(page2, "settings")
        app_ready(page2, base_url, "settings")
        ext2 = page2.evaluate("""() => { const c = document.querySelector('[data-testid="settings-extension-card"]'); const t = c ? c.querySelector('.st-ext-title') : null; const r = c ? c.getBoundingClientRect() : null; return {exists: !!c, visible: !!(c && c.getClientRects().length && r && r.width > 0), title: t ? t.innerText.trim() : '', h1: Array.from(document.querySelectorAll('#main h1')).map(e => e.innerText.trim())}; }""")
        rs2 = route_snapshot(page2, "settings")
        report.check(rs2["hash"] == "#/settings" and rs2["root"] and rs2["root"]["visible"] and ext2["exists"] and ext2["visible"] and ext2["title"] == "Chrome 关注采集插件" and rs2["activeUniqueCorrect"], "empty-to-settings-plugin-card", "关注空态/badge", "click empty-state settings link -> hash=%s active=%s pluginCard='%s' visible=%s" % (rs2["hash"], rs2["activeNavs"], ext2["title"], ext2["visible"]))
        artifacts["empty_settings"] = ext2

        # mobile empty-state screenshot + overflow
        st2.set_phase("mock-following-390", "following")
        page2.set_viewport_size({"width": 390, "height": 844})
        page2.goto(base_url + "/#/following", wait_until="domcontentloaded")
        try:
            page2.wait_for_selector("[data-testid=\"following-empty\"]", state="visible", timeout=25000)
        except PlaywrightError:
            pass
        page2.wait_for_timeout(500)
        eo390 = page2.evaluate(EMPTY_JS)
        g390m = geom(page2)
        report.check(eo390["emptyVisible"] and eo390["docSW"] <= 390 and eo390["bodySW"] <= 390 and not eo390["badgeExists"], "empty-390-layout", "关注空态/badge", "390×844 mock empty: emptyVisible=%s docSW=%d bodySW=%d badgeExists=%s iw=%d" % (eo390["emptyVisible"], eo390["docSW"], eo390["bodySW"], eo390["badgeExists"], eo390["iw"]))
        snap(page2, out_dir, shots, "following-empty-mock-390x844.png", "390×844 关注空态（隔离上下文 mock；两行顶栏，badge 消失）", route="following", wait_ms=250)
        artifacts["empty_390"] = {"empty": eo390, "docSW": g390m["docSW"], "bodySW": g390m["bodySW"], "topbarH": g390m["topbar"]["rect"]["h"]}
        ctx2.close()

        # ==================================================================
        # C. Width matrix on real home, screenshots for representative widths
        # ==================================================================
        print_header("C. 宽度矩阵（真实首页 /，只读；只允许横向滚动在导航容器内部）")
        st.set_phase("matrix-boot", "home")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(base_url + "/#/home", wait_until="domcontentloaded")
        page.wait_for_selector("#app:not(.is-booting)", state="attached", timeout=15000)
        app_ready(page, base_url, "home")
        page.wait_for_timeout(500)
        initial_matrix_hash = page.evaluate("() => location.hash")
        report.check(initial_matrix_hash == "#/home", "matrix-home-hash", "响应式矩阵", "goto /#/home -> hash=%s" % initial_matrix_hash)

        matrix_rows = []
        for (w, h) in WIDTHS:
            wl = "%dx%d" % (w, h)
            st.set_phase("matrix:" + wl, "home")
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(420)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(80)
            g = geom(page)
            tb = g["topbar"] or {}
            nv = g["nav"] or {}
            items = nv.get("items", [])
            fixed = g.get("fixed", {})
            ys = [i["rect"]["y"] for i in items]
            hs = [i["rect"]["h"] for i in items]
            ws = [i["rect"]["w"] for i in items]
            cys = [(i["rect"]["y"] + i["rect"]["h"] / 2) for i in items]
            brand = (fixed.get("brand") or {}).get("rect") or {}
            brand_cy = brand.get("y", 0) + brand.get("h", 0) / 2
            brand_bottom = brand.get("bottom", 0)
            row = {
                "width": w, "height": h, "hash": g["hash"], "title": g["title"],
                "iw": g["iw"], "ih": g["ih"], "docSW": g["docSW"], "bodySW": g["bodySW"], "docCW": g["docCW"],
                "topbar": {"h": tb.get("rect", {}).get("h"), "w": tb.get("rect", {}).get("w"), "x": tb.get("rect", {}).get("x"), "position": tb.get("position"), "flexWrap": tb.get("flexWrap"), "padding": tb.get("padding"), "gap": tb.get("gap"), "childrenY": sorted(set(round((c.get("rect") or {}).get("y", 0), 1) for c in (tb.get("children") or []) if c.get("visible")))},
                "nav": {"rect": nv.get("rect"), "sw": nv.get("sw"), "cw": nv.get("cw"), "canScroll": nv.get("canScroll"), "overflowX": nv.get("overflowX"), "fullyInNav": nv.get("fullyInNav"), "fullyInViewport": nv.get("fullyInViewport")},
                "items": [{"nav": i.get("nav"), "rect": i.get("rect"), "labelSW": i.get("labelSW"), "labelCW": i.get("labelCW"), "badge": i.get("badge")} for i in items],
                "fixed": {k: {"rect": v.get("rect"), "text": v.get("text")} for k, v in fixed.items()},
                "outFixed": g.get("outFixed"), "overlaps": g.get("overlaps"),
                "main": {"rect": (g.get("main") or {}).get("rect"), "paddingLeft": (g.get("main") or {}).get("paddingLeft"), "paddingRight": (g.get("main") or {}).get("paddingRight")},
                "view": {"cls": (g.get("view") or {}).get("cls"), "rect": (g.get("view") or {}).get("rect")},
            }
            matrix_rows.append(row)

            # 1) page-level overflow
            ok = g["docSW"] <= w and g["bodySW"] <= w
            report.check(ok, "m-%s-no-page-overflow" % wl, "响应式矩阵", "[%s] docSW=%d bodySW=%d innerWidth=%d docCW=%d" % (wl, g["docSW"], g["bodySW"], g["iw"], g["docCW"]))
            # 2) topbar/fixed controls inside viewport, no polygons overlap
            tbIn = tb.get("rect") and tb["rect"]["x"] >= -0.5 and tb["rect"]["right"] <= w + 0.5 and abs(tb["rect"]["w"] - w) <= 1
            ok = bool(tbIn) and g["outFixed"] == [] and g["overlaps"] == []
            report.check(ok, "m-%s-topbar-in-view-no-overlap" % wl, "响应式矩阵", "[%s] topbar=%s h=%s; outFixed=%s; overlaps=%s; fixed=%s" % (wl, tb.get("rect"), tb.get("rect", {}).get("h"), g["outFixed"], g["overlaps"], {k: (v.get("rect", {}).get("x"), v.get("rect", {}).get("w"), v.get("rect", {}).get("h")) for k, v in fixed.items()}))
            # 3) labels complete
            bad_lbl = [i.get("nav") for i in items if i.get("labelSW") is None or i.get("labelCW") is None or i["labelSW"] > i["labelCW"] + 1]
            bad_self = [i.get("nav") for i in items if i.get("selfSW", 0) > i.get("selfCW", 0) + 1]
            ok = len(items) == 5 and not bad_lbl and not bad_self
            report.check(ok, "m-%s-labels-untruncated" % wl, "响应式矩阵", "[%s] labels=%s sw/cw=%s; item clipped=%s; item heights=%s widths=%s" % (wl, [i.get("text") for i in items], [(i.get("labelSW"), i.get("labelCW")) for i in items], bad_self, hs, ws))
            # 4) layout rows + target sizes
            single = (tb.get("rect", {}).get("h", 0) <= 60 and max(ys) - min(ys) <= 1.0 and all(abs(c - brand_cy) <= 2 for c in cys)) if ys else False
            two = (tb.get("rect", {}).get("h", 0) >= 85 and max(ys) - min(ys) <= 1.0 and min(ys) >= brand_bottom - 1.0 and nv.get("overflowX") in ("auto", "scroll")) if ys else False
            if w <= 860:
                report.check(two, "m-%s-two-rows" % wl, "响应式矩阵", "[%s] topbarH=%s itemY=%s brandBottom=%s brandCenter=%s; nav.overflowX=%s -> 两行(第二行导航)" % (wl, tb.get("rect", {}).get("h"), sorted(set(ys)), brand_bottom, round(brand_cy, 1), nv.get("overflowX")))
                minh = min(hs) if hs else 0
                minw = min(ws) if ws else 0
                report.check(minh >= 36 and minw >= 36, "m-%s-nav-targets-ge36" % wl, "响应式矩阵", "[%s] nav-item minW=%spx minH=%spx (all H=%s), add=%sx%s chip=%sx%s refresh=%sx%s" % (wl, minw, minh, sorted(set(hs)), fixed.get("add", {}).get("rect", {}).get("w"), fixed.get("add", {}).get("rect", {}).get("h"), fixed.get("chip", {}).get("rect", {}).get("w"), fixed.get("chip", {}).get("rect", {}).get("h"), fixed.get("refresh", {}).get("rect", {}).get("w"), fixed.get("refresh", {}).get("rect", {}).get("h")))
            else:
                report.check(single, "m-%s-single-row" % wl, "响应式矩阵", "[%s] topbarH=%s itemY=%s brandCenter=%s itemCenters=%s -> 单行" % (wl, tb.get("rect", {}).get("h"), sorted(set(ys)), round(brand_cy, 1), [round(c, 1) for c in cys]))
                report.observe("matrix-%s-targets" % wl, "[%s] 单行点击目标：nav H=%spx W=%s；add=%sx%s、chip=%sx%s、refresh=%sx%s（36px 仅按 ≤860 约束验收，此为非阻断实测）" % (wl, sorted(set(hs)), ws, fixed.get("add", {}).get("rect", {}).get("w"), fixed.get("add", {}).get("rect", {}).get("h"), fixed.get("chip", {}).get("rect", {}).get("w"), fixed.get("chip", {}).get("rect", {}).get("h"), fixed.get("refresh", {}).get("rect", {}).get("w"), fixed.get("refresh", {}).get("rect", {}).get("h")))
            # 5) nav reachability/overflow
            if w <= 860:
                allin = len(set(nv.get("fullyInNav", []))) == 5
                if nv.get("canScroll"):
                    report.check(nv.get("overflowX") in ("auto", "scroll"), "m-%s-nav-horizontal-scrollable" % wl, "响应式矩阵", "[%s] nav sw=%s cw=%s maxScroll=%s overflowX=%s; 初始完整可见=%s；待真实 pointer 滑到点击验证" % (wl, nv.get("sw"), nv.get("cw"), (nv.get("sw", 0) - nv.get("cw", 0)), nv.get("overflowX"), nv.get("fullyInViewport")))
                else:
                    report.check(allin and nv.get("overflowX") in ("auto", "scroll"), "m-%s-nav-all-items-visible" % wl, "响应式矩阵", "[%s] nav sw==cw=%s，无需滚动；5 项完整在容器内=%s; overflowX=%s" % (wl, nv.get("cw"), allin, nv.get("overflowX")))
            else:
                allin = len(set(nv.get("fullyInNav", []))) == 5
                # Desktop/compact single row: all five must be fully visible in one row (no scrolling).
                report.check(allin and not nv.get("canScroll"), "m-%s-nav-all-items-visible" % wl, "响应式矩阵", "[%s] nav sw=%s cw=%s canScroll=%s; 5 项完整可见=%s" % (wl, nv.get("sw"), nv.get("cw"), nv.get("canScroll"), allin))
            # 6) main left / home view start / gap
            mr = (row["main"]["rect"] or {})
            vr = (row["view"]["rect"] or {})
            pad_l = float(txt(row["main"]["paddingLeft"]).replace("px", "") or 0)
            ok = mr.get("x") == 0 and abs(mr.get("w", 0) - w) <= 1 and vr.get("left", 999) >= 0 and vr.get("left", 999) <= pad_l + 2 and vr.get("right", 9999) <= w + 0.5
            report.check(ok, "m-%s-main-no-old-sidebar-gap" % wl, "响应式矩阵", "[%s] main.x=%s main.w=%s paddingLeft=%s right=%s; firstView(%s).left=%s w=%s -> 无旧 sidebar 宽度留白" % (wl, mr.get("x"), mr.get("w"), row["main"]["paddingLeft"], row["main"]["paddingRight"], row["view"]["cls"], vr.get("left"), vr.get("w")))

            # Representative screenshots
            if (w, h) in HOME_SHOTS:
                snap(page, out_dir, shots, HOME_SHOTS[(w, h)], "%s×%s 首页（真实 /，矩阵宽度）" % (w, h), route="home", wait_ms=200)
                if (w, h) == (390, 844):
                    th = int(round(tb.get("rect", {}).get("h", 56)))
                    snap(page, out_dir, shots, "topbar-390x844.png", "390×844 顶栏特写（clip 0,0,390×%d；两行）" % th, route="home", clip={"x": 0, "y": 0, "width": 390, "height": th}, wait_ms=150)
                    artifacts["topbar_clip_390"] = {"clip": {"x": 0, "y": 0, "width": 390, "height": th}, "topbar": tb}

        artifacts["matrix"] = matrix_rows

        # ==================================================================
        # D. 390×844 mobile: real pointer navigation with horizontal scroll
        # ==================================================================
        print_header("D. 390×844 移动导航：真实 pointer 滑到并点击全部 5 项（第二行横向滚动）")
        mobile_rows = []
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(450)
        page.evaluate("() => window.scrollTo(0, 0)")
        # ensure we start from home
        if page.evaluate("() => location.hash") != "#/home":
            page.goto(base_url + "/#/home", wait_until="domcontentloaded")
            app_ready(page, base_url, "home")
            page.wait_for_timeout(400)
        for route in MOBILE_ROUTES:
            st.set_phase("mobile-nav:" + route, route)
            # Start each measurement from the real initial scroll position (0) so
            # every item's reachability is demonstrated independently of the
            # previous item's auto-scroll.
            page.evaluate("() => { const n = document.querySelector('#sidebar'); if (n) n.scrollLeft = 0; }")
            page.wait_for_timeout(150)
            nav0 = page.evaluate(NAV_SCROLL_JS, route)
            item = page.locator('#sidebar .nav-item[data-nav="%s"]' % route)
            needed = not (nav0["item"] and nav0["item"]["fullyInNav"])
            if needed:
                item.scroll_into_view_if_needed(timeout=6000)
                page.wait_for_timeout(220)
            nav1 = page.evaluate(NAV_SCROLL_JS, route)
            in_nav_after_prep = bool(nav1["item"] and nav1["item"]["fullyInNav"])
            in_viewport_after_prep = bool(nav1["item"] and nav1["item"]["fullyInViewport"])
            # Real pointer click at the item's current position (Playwright hit-tests
            # with actual mouse input; it must be reachable inside the scrolled row).
            item.click(timeout=8000)
            wait_hash(page, route)
            app_ready(page, base_url, route)
            if route == "following":
                try:
                    page.wait_for_selector('[data-testid="following-row"]', state="visible", timeout=20000)
                except PlaywrightError:
                    pass
                page.wait_for_timeout(450)
            else:
                page.wait_for_timeout(350)
            rs = route_snapshot(page, route)
            g = geom(page)
            nav2 = page.evaluate(NAV_SCROLL_JS, route)
            rects_ok = bool(nav1["item"] and nav1["item"]["rect"]["w"] >= 36 and nav1["item"]["rect"]["h"] >= 36)
            active_in_nav = bool(nav2["item"] and nav2["item"]["fullyInNav"])
            no_overflow = g["docSW"] <= 390 and g["bodySW"] <= 390
            root_in = bool(rs["root"] and rs["root"]["rect"]["left"] >= -0.5 and rs["root"]["rect"]["right"] <= 390.5)
            mobile_rows.append({"route": route, "needed_scroll": needed, "scrollLeft_before": nav0["nav"]["scrollLeft"], "scrollLeft_after_prep": nav1["nav"]["scrollLeft"], "scrollLeft_after_route": nav2["nav"]["scrollLeft"], "rect_after_prep": nav1["item"]["rect"] if nav1["item"] else None, "in_nav_after_prep": in_nav_after_prep, "height": nav1["item"]["rect"]["h"] if nav1["item"] else None, "width": nav1["item"]["rect"]["w"] if nav1["item"] else None, "hash": rs["hash"], "active": rs["activeNavs"], "aria": rs["ariaNavs"], "active_in_nav_after_click": active_in_nav, "docSW": g["docSW"], "bodySW": g["bodySW"]})
            report.check(rs["hash"] == "#/" + route and rs["root"] and rs["root"]["visible"] and rs["activeUniqueCorrect"], "mobile-%s-reachable-click-active" % route, "390 移动导航", "[%s] scrollIntoView needed=%s; nav.scrollLeft %s->%s; item rect=%s fullyInNav=%s; click -> hash=%s active=%s aria=%s rootVisible=%s" % (route, needed, nav0["nav"]["scrollLeft"], nav1["nav"]["scrollLeft"], nav1["item"]["rect"] if nav1["item"] else None, in_nav_after_prep, rs["hash"], rs["activeNavs"], rs["ariaNavs"], (rs["root"] or {}).get("visible")))
            report.check(in_nav_after_prep and in_viewport_after_prep and rects_ok, "mobile-%s-item-in-scrollport-ge36" % route, "390 移动导航", "[%s] after scrollIntoView: fullyInNav=%s fullyInViewport=%s size=%sx%s (>=36)" % (route, in_nav_after_prep, in_viewport_after_prep, nav1["item"]["rect"]["w"] if nav1["item"] else None, nav1["item"]["rect"]["h"] if nav1["item"] else None))
            report.check(no_overflow and root_in and (rs["mainRect"]["x"] == 0), "mobile-%s-no-page-overflow" % route, "390 移动导航", "[%s] docSW=%d bodySW=%d innerW=%d; root rect=%s; main.x=%s" % (route, g["docSW"], g["bodySW"], g["iw"], (rs["root"] or {}).get("rect"), (rs["mainRect"] or {}).get("x")))
            if route == "following":
                fbn = rs["badges"].get("following")
                report.check(rs["followingRows"] > 0 and bool(fbn) and fbn.get("text") == "99+", "mobile-following-content-badge", "390 移动导航", "[following] rows=%d badge=%s title=%s" % (rs["followingRows"], fbn, (fbn or {}).get("title")))
            # screenshots at 390
            for shot_route, shot_name in MOBILE_SHOTS:
                if shot_route == route:
                    page.evaluate("() => window.scrollTo(0, 0)")
                    page.wait_for_timeout(250)
                    snap(page, out_dir, shots, shot_name, "390×844 %s（真实 8788，移动两行顶栏）" % ROUTE_LABEL[route], route=route, wait_ms=200)
                    if route == "settings":
                        artifacts["mobile_active_settings"] = {"nav": nav2, "active": rs["activeNavs"], "aria": rs["ariaNavs"]}
        # explicit horizontal scroll evidence: eagle/settings must need and change scrollLeft
        scroll_moved = [r for r in mobile_rows if r["needed_scroll"] and r["scrollLeft_after_prep"] > r["scrollLeft_before"]]
        report.check(all(r["needed_scroll"] for r in mobile_rows if r["route"] in MOBILE_NEEDS_SCROLL) and len(scroll_moved) >= 2, "mobile-horizontal-scroll-moves", "390 移动导航", "reset scrollLeft=0 each round; needed_scroll routes=%s; scrollLeft changes=%s" % ([r["route"] for r in mobile_rows if r["needed_scroll"]], [(r["route"], r["scrollLeft_before"], r["scrollLeft_after_prep"]) for r in mobile_rows]))
        report.check(all(r["active_in_nav_after_click"] for r in mobile_rows), "mobile-active-auto-scrolled-into-view", "390 移动导航", "after each route render active item fully in nav scrollport: %s" % [(r["route"], r["active_in_nav_after_click"], r["scrollLeft_after_route"]) for r in mobile_rows])
        artifacts["mobile390"] = mobile_rows

        # Mobile brand click -> artists
        st.set_phase("mobile-brand", "settings")
        page.locator("#topbar .brand").click(timeout=8000)
        wait_hash(page, "artists")
        app_ready(page, base_url, "artists")
        page.wait_for_timeout(350)
        rs = route_snapshot(page, "artists")
        nav_after_brand = page.evaluate(NAV_SCROLL_JS, "artists")
        report.check(rs["hash"] == "#/artists" and rs["activeUniqueCorrect"] and bool(nav_after_brand["item"] and nav_after_brand["item"]["fullyInNav"]), "mobile-brand-to-artists", "390 移动导航", "390 .brand click -> hash=%s active=%s aria=%s active fully in nav=%s" % (rs["hash"], rs["activeNavs"], rs["ariaNavs"], nav_after_brand["item"]["fullyInNav"] if nav_after_brand["item"] else None))

        # ==================================================================
        # E. Route overflow sweep at 1024/900/860/762 (real pointer clicks)
        # ==================================================================
        print_header("E. 各路由响应式扫描（1024×768 / 900×700 / 860×700 / 762×700）")
        sweep_rows = []
        for (w, h, route_list) in ROUTE_SWEEP:
            wl = "%dx%d" % (w, h)
            st.set_phase("sweep-boot:" + wl, "home")
            page.set_viewport_size({"width": w, "height": h})
            page.goto(base_url + "/#/home", wait_until="domcontentloaded")
            page.wait_for_selector("#app:not(.is-booting)", state="attached", timeout=15000)
            app_ready(page, base_url, "home")
            page.wait_for_timeout(400)
            for route in route_list:
                if route == "home":
                    st.set_phase("sweep:%s:%s" % (wl, route), route)
                    page.wait_for_timeout(250)
                else:
                    st.set_phase("sweep:%s:%s" % (wl, route), route)
                    page.locator('#sidebar .nav-item[data-nav="%s"]' % route).click(timeout=8000)
                    wait_hash(page, route)
                    app_ready(page, base_url, route)
                    if route == "following":
                        try:
                            page.wait_for_selector('[data-testid="following-row"]', state="visible", timeout=20000)
                        except PlaywrightError:
                            pass
                    page.wait_for_timeout(350)
                rs = route_snapshot(page, route)
                g = geom(page)
                mr = rs["mainRect"] or {}
                rr = (rs["root"] or {}).get("rect") or {}
                ok_route = (rs["hash"] == "#/" + route and rs["root"] and rs["root"]["visible"] and (rs["activeUniqueCorrect"] if route != "home" else (rs["activeCount"] == 0 and rs["ariaCount"] == 0)))
                fits = g["docSW"] <= w and g["bodySW"] <= w and rr.get("left", -1) >= -0.5 and rr.get("right", 99999) <= w + 0.5 and mr.get("x") == 0 and abs(mr.get("w", 0) - w) <= 1
                top_ok = g["outFixed"] == [] and g["overlaps"] == [] and (g["topbar"]["rect"]["right"] <= w + 0.5)
                sweep_rows.append({"width": w, "height": h, "route": route, "hash": rs["hash"], "active": rs["activeNavs"], "aria": rs["ariaNavs"], "docSW": g["docSW"], "bodySW": g["bodySW"], "rootRect": rr, "mainRect": mr, "rootCls": (rs["root"] or {}).get("cls"), "title": rs["title"]})
                report.check(ok_route and fits and top_ok, "sweep-%s-%s-layout" % (wl, route), "响应式路由扫描", "[%s %s] hash=%s active=%s; docSW=%d bodySW=%d root=%s; main.x=%s w=%s; outFixed=%s overlaps=%s" % (wl, route, rs["hash"], rs["activeNavs"], g["docSW"], g["bodySW"], rr, mr.get("x"), mr.get("w"), g["outFixed"], g["overlaps"]))
                # screenshots: all non-home at 1024 & 762; following at 900/860; home at 900/860
                if route == "home":
                    if (w, h) in [(900, 700), (860, 700)]:
                        snap(page, out_dir, shots, "home-%dx%d.png" % (w, h), "%s×%s 首页（响应式扫描，真实 /）" % (w, h), route="home", wait_ms=200)
                elif (w, h) in [(1024, 768), (762, 700), (900, 700), (860, 700)]:
                    snap(page, out_dir, shots, "%s-%dx%d.png" % (route, w, h), "%s×%s %s（响应式路由扫描）" % (w, h, ROUTE_LABEL[route]), route=route, wait_ms=200)
        artifacts["sweep"] = sweep_rows

        # ==================================================================
        # F. Real data snapshot (read-only GET from the page) + final event checks
        # ==================================================================
        print_header("F. 真实数据动态计数（只读 GET）与事件分类")
        st.set_phase("final-readonly-api", "-")
        real_api = page.evaluate("""async () => {
          const get = async (u) => { try { const r = await fetch(u, {cache: 'no-store'}); return r.ok ? await r.json() : {error: r.status}; } catch (e) { return {error: String(e)}; } };
          const [a, f, e] = await Promise.all([get('/api/artists'), get('/api/following'), get('/api/eagle/status')]);
          const st = (e && e.state) || {};
          return {artists_total: a.total != null ? a.total : null, total_works: a.stats && a.stats.total_works != null ? a.stats.total_works : null, total_artists_stat: a.stats && a.stats.artists != null ? a.stats.artists : null, following_total: f.total != null ? f.total : null, following_new: f.new_count != null ? f.new_count : null, following_archived: f.archived_count != null ? f.archived_count : null, following_updated_at: f.updated_at || null, eagle_items_imported: st.items_imported != null ? st.items_imported : null, eagle_folders: st.folders != null ? (Array.isArray(st.folders) ? st.folders.length : st.folders) : null, crawler_artists: st.crawler_artists != null ? st.crawler_artists : null, crawler_folders: st.folders_imported != null ? st.folders_imported : null};
        }""")
        artifacts["real_api"] = real_api
        report.observe("real-api", "只读 GET 快照：artists.total=%s、total_works=%s、crawler_artists=%s、eagle.items_imported=%s、following.total=%s、new_count=%s、archived_count=%s；页面 DOM 计数见下。" % (real_api.get("artists_total"), real_api.get("total_works"), real_api.get("crawler_artists"), real_api.get("eagle_items_imported"), real_api.get("following_total"), real_api.get("following_new"), real_api.get("following_archived")))
        # DOM counts from screenshots/pages collected above
        dom_artists_badge = next((i.get("badge") for i in (g0["nav"]["items"]) if i.get("nav") == "artists"), None)
        dom_crawl_badge = (routes_log.get("crawler", {}).get("badges", {}) or {}).get("crawler", {})
        dom_follow_badge = (routes_log.get("following", {}).get("badges", {}) or {}).get("following", {})
        real_dom = {"artists_badge": dom_artists_badge, "following_badge": dom_follow_badge, "following_rows": routes_log.get("following", {}).get("followingRows"), "crawler_badge": dom_crawl_badge}
        artifacts["real_dom"] = real_dom
        report.check(str(dom_artists_badge) == str(real_api.get("artists_total")), "real-artists-badge-matches-api", "真实数据", "画师档案 badge='%s' vs /api/artists total=%s" % (dom_artists_badge, real_api.get("artists_total")))
        report.check(real_api.get("following_total") == routes_log.get("following", {}).get("followingRows") and (dom_follow_badge.get("text") == "99+" if real_api.get("following_new", 0) > 99 else True), "real-following-counts", "真实数据", "/api/following total=%s rows=%s new=%s archived=%s; badge=%s title='%s'" % (real_api.get("following_total"), routes_log.get("following", {}).get("followingRows"), real_api.get("following_new"), real_api.get("following_archived"), dom_follow_badge.get("text"), dom_follow_badge.get("title")))
        if dom_crawl_badge:
            report.check(str(dom_crawl_badge.get("text")) == str(real_api.get("crawler_artists")), "real-crawler-badge-matches-api", "真实数据", "爬虫 badge='%s' vs /api/eagle/status crawler_artists=%s" % (dom_crawl_badge.get("text"), real_api.get("crawler_artists")))
        # Wait briefly so any late console/resource events from polling/images are captured, then classify.
        page.wait_for_timeout(600)
        st.set_phase("final-events", "-")
        classified, known404 = classify_events(states, base_url)
        unexpected = unexpected_events(classified)
        blocked_all = []
        for s in states:
            for b in s.blocked_writes:
                bb = dict(b)
                bb["tag"] = s.tag
                blocked_all.append(bb)
        by_class = Counter(e["class"] for e in classified)
        unexpected_console = [e for e in classified if e["class"] == "unexpected_console"]
        pageerrors = [e for e in classified if e["class"] == "unexpected_pageerror"]
        unexpected_http = [e for e in classified if e["class"] == "unexpected_http"]
        unexpected_failed = [e for e in classified if e["class"] == "unexpected_request_failed"]
        external_failed = [e for e in classified if e["class"] in ("external_request_failed", "external_http", "external_console", "external_aborted")]
        known_console = [e for e in classified if e["class"] == "known_console_404"]
        report.check(not pageerrors, "events-no-pageerror", "错误分类", "unexpected pageerror=%d; all pageerrors=%s" % (len(pageerrors), [e.get("text") for e in pageerrors[:5]]))
        report.check(not unexpected_console, "events-no-unexpected-console-error", "错误分类", "unexpected console.error=%d; known 404 resource console=%d; external console=%d; details=%s" % (len(unexpected_console), len(known_console), by_class.get("external_console", 0), [(e.get("text"), e.get("location_url")) for e in unexpected_console[:5]]))
        report.check(not unexpected_http, "events-no-unexpected-http-error", "错误分类", "unexpected HTTP>=400=%d; known user-import avatar 404 unique URLs=%d; external HTTP=%d; details=%s" % (len(unexpected_http), len(known404), by_class.get("external_http", 0), [(e.get("status"), e.get("url")) for e in unexpected_http[:8]]))
        report.check(not unexpected_failed, "events-no-unexpected-request-failed", "错误分类", "unexpected failed requests=%d; external failed=%d; details=%s" % (len(unexpected_failed), len(external_failed), [(e.get("url"), e.get("failure")) for e in unexpected_failed[:8]]))
        report.check(not blocked_all, "events-no-non-get-attempts", "错误分类", "blocked non-GET requests=%d (must be 0; guard aborts them): %s" % (len(blocked_all), blocked_all[:8]))
        host_counts = Counter(urlparse(e.get("url", "")).hostname or "?" for e in external_failed)
        known_list = sorted(known404)
        artifacts["events"] = {
            "by_class": dict(by_class), "known_404_unique": known_list, "known_404_count": len(known_list),
            "known_console_404_count": len(known_console), "external_failed_count": len(external_failed),
            "external_failed_hosts": dict(host_counts), "external_failed_samples": [{"url": e.get("url"), "failure": e.get("failure"), "class": e.get("class")} for e in external_failed[:12]],
            "unexpected": unexpected[:20], "unexpected_count": len(unexpected),
            "blocked_non_get": blocked_all, "raw_event_count": len(classified),
            "pageerror_count": len([e for e in classified if e["kind"] == "pageerror" and e["class"] != "known"]),
        }
        if known_list:
            report.observe("known-404", "既有用户导入头像缺失 404（单列，不计导航失败）：%d 个唯一 URL，响应/控制台错误成对出现（已知 404 console=%d）：%s" % (len(known_list), len(known_console), known_list))
        if external_failed:
            report.observe("external-failed", "外部图片主机失败（不计导航失败）：%d 条，hosts=%s；示例=%s" % (len(external_failed), dict(host_counts), [(e.get("url", "")[:120], e.get("failure", "")[:60], e.get("class")) for e in external_failed[:4]]))

        browser.close()
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only acceptance for horizontal top navigation (real 8788, headless Edge).")
    ap.add_argument("--base-url", default=DEFAULT_BASE, help="running service base URL (default %(default)s)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="screenshot / JSON output dir (default app/screenshots/nav)")
    ap.add_argument("--edge", default=None, help="explicit Edge/Chromium executable path")
    ap.add_argument("--quiet", action="store_true", help="only print final summary and failures")
    args = ap.parse_args(argv)
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = Report(verbose=not args.quiet)
    states, shots, artifacts = [], [], {}
    started = time.time()
    edge_path = find_edge(args.edge)
    run_error = None
    try:
        run(args, report, out_dir, edge_path, states, shots, artifacts)
    except Exception as exc:
        run_error = "%s: %s" % (type(exc).__name__, exc)
        report.check(False, "run-completed", "运行", "exception=%s" % run_error)
        if not args.quiet:
            traceback.print_exc()
    counts = report.counts()
    duration = round(time.time() - started, 1)
    doc = {
        "tool": "tools/verify_nav.py",
        "generated_at": now_iso(),
        "base_url": args.base_url.rstrip("/"),
        "edge": edge_path,
        "locale": "zh-CN",
        "headless": True,
        "duration_seconds": duration,
        "pass": counts["PASS"], "fail": counts["FAIL"], "total": counts["total"],
        "counts_by_group": report.group_counts(),
        "checks": report.rows,
        "failures": report.failures(),
        "observations": report.observations,
        "screenshots": shots,
        "artifacts": artifacts,
        "real_api": artifacts.get("real_api"),
        "real_dom": artifacts.get("real_dom"),
        "events": artifacts.get("events"),
        "mock_following": {"mode": "isolated browser context; only GET /api/following fulfilled with total=0/new_count=0/entries=[]", "empty_1440": artifacts.get("empty_1440"), "empty_390": artifacts.get("empty_390")},
        "run_error": run_error,
        "notes": [
            "Read-only: all non-GET/HEAD/OPTIONS requests are aborted by route guard and counted as FAIL; the script never saves settings/imports/crawls/deletes/syncs.",
            "Known user-import missing avatars (404 /media/images/imported/*/avatar.*) and external image-host failures are classified separately and are not navigation FAILs.",
            "Empty-inbox behavior is verified with an isolated browser context fulfilling only GET /api/following; real data is never modified.",
            "Visual quality (spacing/hierarchy/active line/discoverability) is reviewed manually with read_image; this script measures geometry and interaction only.",
        ],
    }
    json_path = out_dir / "verify_nav.json"
    json_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 78)
    print("NAV VERIFICATION SUMMARY")
    print("=" * 78)
    for grp, gc in report.group_counts().items():
        print("  %-26s PASS=%d FAIL=%d total=%d" % (grp, gc["PASS"], gc["FAIL"], gc["total"]))
    print("  TOTAL: PASS=%d FAIL=%d total=%d; duration=%ss" % (counts["PASS"], counts["FAIL"], counts["total"], duration))
    print("  JSON: %s" % json_path)
    print("  screenshots: %d in %s" % (len(shots), out_dir))
    for r in report.failures():
        print("  FAIL %s: %s" % (r["id"], r["detail"]))
    if run_error:
        print("  RUN ERROR: %s" % run_error)
    return 0 if counts["FAIL"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
