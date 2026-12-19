#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""插画师二级分类 / 标注 / DSH 自动分类按钮 —— 隔离副本 UI 行为测试。

不会读写真实 data，不会触碰 8788 / 8787 的真实服务：
  * 把 tools/_subcats_ui_debug/data 复制到 tools/_subcats_ui_debug/final_run_data
  * 用 python app/server.py --port 8807 --data-dir <副本> ... 启动临时后端
  * Playwright + Edge headless 打开 http://127.0.0.1:8807/#/artists
  * DSH 接口全部用 page.route('**/api/classify/**') mock；mock 在隔离副本里
    通过真实 PATCH /api/artists/<id> 改夹具数据，再由前端 refreshAfterRun 拉回计数
  * 截图输出到 app/screenshots/subcats/

用法：
  python tools/test_subcats_ui.py                 # 自建 8807 隔离服务并跑全部场景
  python tools/test_subcats_ui.py --port 8809     # 换独立端口
  python tools/test_subcats_ui.py --shots-only    # 仅保留当前截图逻辑（同全流程）
  python tools/test_subcats_ui.py --keep-server   # 调试时保留子进程（脚本结束不杀）
  python tools/test_subcats_ui.py --server-url http://127.0.0.1:8807
      # 连接已启动的隔离副本（仍需 --allow-existing 才允许写其 data；
      # 默认会拒绝，以免误把测试写到真实 data）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import traceback
from collections import Counter
from pathlib import Path
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DEBUG_SRC = ROOT / "tools" / "_subcats_ui_debug" / "data"
RUN_DIR = ROOT / "tools" / "_subcats_ui_debug"
RUN_DATA = RUN_DIR / "final_run_data"
RUN_LOG = RUN_DIR / "final_run_server.log"
SHOTS = ROOT / "app" / "screenshots" / "subcats"
EDGE_PATH = Path(
    os.environ.get(
        "SUBCATS_UI_BROWSER",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    )
)

# 夹具里 6 位有 sub_tags 的插画师；其余 8 位插画师为空（missing_subtags=8）。
SEED = {
    "pixiv_31874437": ["人物插画", "日系"],
    "pixiv_43955344": ["人物立绘", "厚涂"],
    "pixiv_9155411": ["人物场景", "清新/治愈"],
    "pixiv_59250885": ["Q版/萌系", "赛璐璐/平涂"],
    "pixiv_56048156": ["同人", "水彩/绘本"],
    "xhs_65c3bf18000000001101456c": ["原创", "厚涂"],
}
SUBJECT = [
    "人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
    "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜",
]
STYLE = [
    "日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
    "复古/怀旧", "时尚/潮流", "清新/治愈", "写实",
]
BUILTIN = set(SUBJECT + STYLE)
XSS_PAYLOAD = '"><img src=x>'


# ---------------------------------------------------------------------------
# 基础断言 / 等待
# ---------------------------------------------------------------------------
def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def check_eq(actual, expected, msg):
    if actual != expected:
        raise AssertionError(f"{msg}：期望 {expected!r}，实际 {actual!r}")


def wait_js(page, expression, arg=None, timeout=8000, msg="页面条件"):
    try:
        page.wait_for_function(expression, arg=arg, timeout=timeout)
    except Exception as exc:  # playwright TimeoutError
        raise AssertionError(f"等待超时（{timeout}ms）：{msg}") from exc


def wait_count(page, expected, timeout=9000):
    try:
        wait_js(
            page,
            "(n) => { const el = document.getElementById('artistsCount');"
            " return !!el && el.textContent.trim() === String(n); }",
            arg=expected,
            timeout=timeout,
            msg=f"#artistsCount 期望 {expected}",
        )
    except AssertionError as exc:
        actual = (
            page.locator("#artistsCount").inner_text().strip()
            if page.locator("#artistsCount").count()
            else "<missing>"
        )
        raise AssertionError(f"结果计数不符：期望 {expected}，实际 {actual!r}") from exc


# ---------------------------------------------------------------------------
# HTTP（仅访问隔离后端）
# ---------------------------------------------------------------------------
def call_api(base, method, path, body=None, timeout=20):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urlrequest.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urlerror.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = raw
        return exc.code, payload


def artist_from_detail(payload):
    if isinstance(payload, dict):
        for key in ("artist", "data", "item"):
            if isinstance(payload.get(key), dict):
                return payload[key]
    return payload


def fetch_artists(base):
    code, payload = call_api(base, "GET", "/api/artists?limit=500&offset=0")
    check(code == 200, f"GET /api/artists HTTP {code}: {payload}")
    check(isinstance(payload, dict) and isinstance(payload.get("artists"), list),
          f"GET /api/artists 响应格式异常：{payload!r}")
    return payload


def fetch_categories(base):
    code, payload = call_api(base, "GET", "/api/categories")
    check(code == 200, f"GET /api/categories HTTP {code}: {payload}")
    check(isinstance(payload, dict) and payload.get("ok") is True and "groups" in payload,
          f"GET /api/categories 响应格式异常：{payload!r}")
    return payload


def patch_artist(base, artist_id, fields):
    code, res = call_api(
        base, "PATCH", "/api/artists/" + urlparse.quote(str(artist_id), safe=""), fields
    )
    check(code == 200 and isinstance(res, dict) and res.get("ok") is True,
          f"PATCH /api/artists/{artist_id} 失败：HTTP {code} {res!r}")
    return res


def seed_baseline(base, extra_clear=()):
    """把调试副本恢复成确定的基线：6 位种子插画师有标签，其余插画师为空；
    非插画师的自定义/残留 sub_tags 清空。返回基线快照。
    """
    payload = fetch_artists(base)
    artists = payload["artists"]
    ids = {a["id"] for a in artists}
    missing = [aid for aid in SEED if aid not in ids]
    check(not missing, f"夹具缺少种子画师：{missing}")
    clear_ids = set(extra_clear)
    for a in artists:
        sub = list(a.get("sub_tags") or [])
        nonbuiltin = [t for t in sub if t not in BUILTIN]
        if a.get("main_tag") != "插画师" and nonbuiltin:
            clear_ids.add(a["id"])
    changed = 0
    for a in artists:
        sub = list(a.get("sub_tags") or [])
        if a["id"] in clear_ids:
            target = []
        elif a.get("main_tag") == "插画师":
            target = list(SEED.get(a["id"], []))
        else:
            target = []
        if sub != target:
            patch_artist(base, a["id"], {"sub_tags": target})
            changed += 1
    payload = fetch_artists(base)
    artists = payload["artists"]
    illustrators = [a["id"] for a in artists if a.get("main_tag") == "插画师"]
    # 调试夹具共 14 位插画师：6 位有标签（SEED）+ 8 位待补标。
    check_eq(len(illustrators), 14, "基线插画师数量")
    for a in illustrators:
        got = list(next(x for x in artists if x["id"] == a).get("sub_tags") or [])
        if a in SEED:
            check_eq(got, SEED[a], f"基线插画师 {a} 的 sub_tags")
        else:
            check_eq(got, [], f"基线空标签插画师 {a} 的 sub_tags")
    expected_counts = {t: 0 for t in BUILTIN}
    for tags in SEED.values():
        for t in tags:
            expected_counts[t] += 1
    cat = fetch_categories(base)
    for tag, n in expected_counts.items():
        check_eq(cat["counts"].get(tag, 0), n, f"基线 /api/categories counts[{tag}]")
    check_eq(cat.get("custom_items"), [], "基线 custom_items 应为空")
    unclassified = sum(1 for a in artists if a.get("main_tag") == "未分类")
    missing_sub = sum(
        1 for a in artists
        if a.get("main_tag") == "插画师" and not (a.get("sub_tags") or [])
    )
    check_eq(cat.get("unclassified"), unclassified, "基线 unclassified 与列表一致")
    check_eq(cat.get("missing_subtags"), missing_sub, "基线 missing_subtags")
    check_eq(cat.get("with_subtags"), sum(1 for a in artists if a.get("sub_tags")), "基线 with_subtags")
    check_eq(cat.get("total_artists"), len(artists), "基线 total_artists")
    check_eq([g["key"] for g in cat["groups"]], ["subject", "style"], "基线分类分组")
    # API groups[].items 是标签字符串数组（[{key,label,items:[str,...]}]）
    check_eq(list(cat["groups"][0]["items"]), SUBJECT, "内容题材定义")
    check_eq(list(cat["groups"][1]["items"]), STYLE, "画风定义")
    print(
        "  [fixture] 基线就绪：总画师 {total}，插画师 {illus}，未分类 {uncls}，"
        "missing_subtags {miss}，with_subtags {withs}，本轮重置 {changed} 条".format(
            total=len(artists), illus=len(illustrators), uncls=unclassified,
            miss=missing_sub, withs=cat.get("with_subtags"), changed=changed,
        ),
        flush=True,
    )
    return {
        "artists": artists,
        "illustrators": illustrators,
        "cat": cat,
        "total": len(artists),
        "unclassified": unclassified,
        "counts": expected_counts,
    }


# ---------------------------------------------------------------------------
# 浏览器辅助
# ---------------------------------------------------------------------------
def attach_diag(page, name, diags):
    d = {"pageerrors": [], "console_errors": [], "console_error_kinds": {}, "responses_5xx": [], "requests": []}
    diags[name] = d
    page.on("pageerror", lambda err, d=d: d["pageerrors"].append(str(err)))

    def _on_console(msg, d=d):
        if msg.type != "error":
            return
        text = msg.text
        d["console_errors"].append(text)
        # 浏览器对 404/500 资源自动打的错误行没有 URL，合并为一类；其他错误保留原文便于定位。
        kind = "浏览器资源加载失败(4xx/预期5xx)" if text.startswith("Failed to load resource") else text[:120]
        d["console_error_kinds"][kind] = d["console_error_kinds"].get(kind, 0) + 1

    page.on("console", _on_console)
    page.on("response", lambda resp, d=d: d["responses_5xx"].append(f"{resp.status} {resp.request.method} {resp.url}") if resp.status >= 500 else None)
    page.on("request", lambda req, d=d: d["requests"].append(req.url))
    return d


def assert_diag(diag, label):
    check(not diag["pageerrors"], f"[{label}] 出现 pageerror：{diag['pageerrors']}")
    allowed_fragments = ("Failed to load resource", "net::ERR_ABORTED")
    unexpected = [m for m in diag["console_errors"] if not any(x in m for x in allowed_fragments)]
    check(not unexpected, f"[{label}] 出现非预期 console.error：{unexpected}")
    print(
        f"  [diag:{label}] pageerror=0，console.error={len(diag['console_errors'])}"
        f"（仅浏览器资源错误行；按类型：{diag['console_error_kinds']}），预期 5xx 响应={diag['responses_5xx']}",
        flush=True,
    )


def goto_artists(page, base):
    page.goto(base + "/#/artists", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_selector('.av-rail-item[data-action="set-artist-main"][data-value="插画师"]', timeout=30000)
    wait_js(
        page,
        "() => !!(window.Subcats && window.Subcats.getState && window.Subcats.getState().loaded === true)",
        timeout=30000,
        msg="Subcats 分类数据加载完成",
    )
    page.wait_for_selector("#artistsResults .artist-card", timeout=30000)
    page.wait_for_timeout(300)


def rail(page, value):
    return page.locator(f'.av-rail-item[data-action="set-artist-main"][data-value="{value}"]')


def wait_panel_open(page, timeout=10000):
    page.wait_for_selector('#artistSubpanel[data-testid="artist-subpanel"]', timeout=timeout)
    wait_js(
        page,
        """() => !!document.querySelector('#avDshClassifyBtn')
            && document.querySelectorAll('#artistSubpanel [data-action="toggle-subtag"]').length >= 21""",
        timeout=timeout,
        msg="子面板内置 chips + DSH 按钮渲染完成",
    )


def ensure_illustrator_panel(page):
    if page.locator("#artistSubpanel").count() == 0:
        rail(page, "插画师").click()
    wait_panel_open(page)


def panel_chip(page, tag):
    return page.locator(f'#artistSubpanel [data-action="toggle-subtag"][data-subtag="{tag}"]')


def drawer_chip(page, tag):
    return page.locator(f'[data-drawer-subtags] [data-action="drawer-toggle-subtag"][data-subtag="{tag}"]')


def card_ids(page):
    return page.eval_on_selector_all(
        "#artistsResults .artist-card", "els => els.map(e => e.getAttribute('data-id'))"
    )


def card_names(page):
    return page.eval_on_selector_all(
        "#artistsResults .artist-card .artist-name", "els => els.map(e => e.textContent.trim())"
    )


def ui_count(page):
    txt = page.locator("#artistsCount").inner_text().strip().replace(",", "")
    return int(txt)


def active_tags(page):
    return page.eval_on_selector_all(
        '[data-testid="active-subtags"] .av-active-subtag', "els => els.map(e => e.getAttribute('data-subtag'))"
    )


def subtags_on_card(page, artist_id):
    return page.eval_on_selector_all(
        f'.artist-card[data-id="{artist_id}"] .artist-subtags .artist-subtag',
        "els => els.map(e => e.textContent.trim())",
    )


def style_pills_on_card(page, artist_id):
    return page.eval_on_selector_all(
        f'.artist-card[data-id="{artist_id}"] .style-pill',
        "els => els.map(e => e.textContent.trim())",
    )


def panel_count(page, tag):
    return page.locator(
        f'#artistSubpanel [data-action="toggle-subtag"][data-subtag="{tag}"] .av-subchip-count'
    ).inner_text().strip()


def scroll_to(page, selector, offset=100):
    page.evaluate(
        """([sel, off]) => {
            const el = document.querySelector(sel);
            if (!el) return;
            const y = window.scrollY + el.getBoundingClientRect().top - off;
            window.scrollTo(0, Math.max(0, y));
        }""",
        [selector, offset],
    )
    page.wait_for_timeout(260)


def shot(page, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / name
    page.screenshot(path=str(path))
    print(f"  [shot] {path.relative_to(ROOT).as_posix()}", flush=True)


def overflow_report(page):
    return page.evaluate(
        """() => {
            const de = document.documentElement, b = document.body;
            const vw = window.innerWidth;
            const offenders = [];
            for (const el of document.querySelectorAll('body *')) {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden') continue;
                const r = el.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                if (r.right > vw + 1 && r.left < vw) {
                    offenders.push({tag: el.tagName, cls: String(el.className || '').slice(0, 60), right: Math.round(r.right)});
                    if (offenders.length >= 6) break;
                }
            }
            return {vw, docScroll: de.scrollWidth, bodyScroll: b.scrollWidth, offenders,
                    bodyOverflowX: getComputedStyle(b).overflowX, docOverflowX: getComputedStyle(de).overflowX};
        }"""
    )


def assert_no_overflow(page, label):
    rep = overflow_report(page)
    check_eq(rep["vw"], 390, f"[{label}] viewport 宽度")
    check(rep["docScroll"] <= 390 and rep["bodyScroll"] <= 390,
          f"[{label}] 390 视口出现横向溢出：{rep}")
    print(f"  [overflow:{label}] innerWidth={rep['vw']} docScrollWidth={rep['docScroll']} bodyScrollWidth={rep['bodyScroll']} (<=390 通过)", flush=True)


def open_drawer(page, artist_id):
    page.locator(f'.artist-card[data-id="{artist_id}"] .artist-name').click()
    page.wait_for_selector("#drawerRoot .drawer-layer", timeout=10000)


def close_drawer(page):
    page.locator("#drawerRoot .drawer-close").first.click()
    wait_js(page, "() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=8000, msg="关闭抽屉")
    page.wait_for_timeout(120)


def wait_drawer_view(page, expected_len=None):
    page.wait_for_selector('[data-testid="drawer-subtags-view"]', timeout=10000)
    if expected_len is not None:
        wait_js(
            page,
            "(n) => { const v = document.querySelector('[data-testid=\"drawer-subtags-view\"]');"
            " return !!v && v.querySelectorAll('.av-view-subtag').length === n; }",
            arg=expected_len,
            timeout=8000,
            msg=f"抽屉视图徽标数量 {expected_len}",
        )


def drawer_view_tags(page):
    return page.eval_on_selector_all(
        '[data-testid="drawer-subtags-view"] .av-view-subtag', "els => els.map(e => e.textContent.trim())"
    )


# ---------------------------------------------------------------------------
# 场景一：桌面 1440×1000 —— 左栏子面板 / 过滤 / 标注持久化 / XSS
# ---------------------------------------------------------------------------
def run_desktop(browser, base, fx, diags):
    print("\n=== 场景一：桌面 1440×1000 左栏二级分类 + 标注 + XSS ===", flush=True)
    cat = fx["cat"]
    total = fx["total"]
    illus = fx["illustrators"]
    expected_set = lambda tags: {a for a, ts in SEED.items() if set(ts) & set(tags)}

    ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    page = ctx.new_page()
    page.set_default_timeout(15000)
    diag = attach_diag(page, "desktop", diags)
    try:
        goto_artists(page, base)
        check_eq(ui_count(page), total, "初始全部画师数")
        check_eq(page.locator("#artistSubpanel").count(), 0, "初始不应渲染子面板")
        check_eq(rail(page, "插画师").get_attribute("aria-expanded"), "false", "初始插画师 aria-expanded")
        check_eq(rail(page, "插画师").get_attribute("aria-pressed"), "false", "初始插画师 aria-pressed")
        check_eq(rail(page, "插画师").evaluate("e => e.tagName"), "BUTTON", "主标签应为原生 button")
        print("PASS 初始态：全部画师 %d 位、子面板未展开、插画师 aria-expanded=false" % total, flush=True)

        # --- 1. 点击展开：分组、计数、aria、DSH 按钮 ---
        rail(page, "插画师").click()
        wait_panel_open(page)
        panel = page.locator('#artistSubpanel[data-testid="artist-subpanel"]')
        check(panel.is_visible(), "点击插画师后子面板应可见")
        check_eq(ui_count(page), len(illus), "点击插画师仅筛选插画师")
        check_eq(rail(page, "插画师").get_attribute("aria-expanded"), "true", "展开后 aria-expanded")
        check_eq(rail(page, "插画师").get_attribute("aria-pressed"), "true", "展开后 aria-pressed")
        check_eq(rail(page, "插画师").get_attribute("aria-controls"), "artistSubpanel", "aria-controls 指向子面板")
        check_eq(panel.locator(".av-subpanel-title").inner_text().strip(), "插画师细分", "子面板标题")
        subj = panel.locator('.av-subgroup[data-group="subject"]')
        style = panel.locator('.av-subgroup[data-group="style"]')
        check_eq(subj.locator(".av-subgroup-title").inner_text().strip(), "内容题材", "内容题材组标题")
        check_eq(style.locator(".av-subgroup-title").inner_text().strip(), "画风", "画风组标题")
        check_eq(subj.locator(".av-subchip").count(), 11, "内容题材 chip 数")
        check_eq(style.locator(".av-subchip").count(), 10, "画风 chip 数")
        all_chips = page.eval_on_selector_all(
            '#artistSubpanel [data-action="toggle-subtag"]',
            """els => els.map(e => ({
                tag: e.getAttribute('data-subtag'), group: e.getAttribute('data-subgroup'),
                pressed: e.getAttribute('aria-pressed'), name: e.getAttribute('aria-label') || '',
                tagName: e.tagName,
                nameText: ((e.querySelector('.av-subchip-name') || {}).textContent || '').trim(),
                countText: ((e.querySelector('.av-subchip-count') || {}).textContent || '').trim()
            }))""",
        )
        check_eq(len(all_chips), 21, "内置二级分类 chip 总数 11+10")
        for gkey, expected_order in (("subject", SUBJECT), ("style", STYLE)):
            got_group = [c for c in all_chips if c["group"] == gkey]
            check_eq([c["tag"] for c in got_group], expected_order, f"{gkey} chip 顺序/标签与 taxonomy 一致")
            for c in got_group:
                check_eq(c["tagName"], "BUTTON", f"chip {c['tag']} 应为原生 button")
                check_eq(c["nameText"], c["tag"], f"chip {c['tag']} 名称文本")
                check_eq(c["countText"], str(cat["counts"].get(c["tag"], 0)), f"chip {c['tag']} 数量显示")
                check_eq(c["pressed"], "false", f"初始 chip {c['tag']} aria-pressed")
        dsh_btn = panel.locator("#avDshClassifyBtn")
        dsh_missing = panel.locator("#avDshClassifyMissingBtn")
        dsh_status = panel.locator("#avDshClassifyStatus")
        check_eq(dsh_btn.get_attribute("data-testid"), "dsh-classify-btn", "主 DSH 按钮 data-testid")
        check_eq(dsh_btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{cat['unclassified']}）", "主 DSH 按钮文案含未分类数")
        check(dsh_btn.is_enabled(), "idle 时主 DSH 按钮应可用")
        check_eq(dsh_missing.count(), 1, "missing_subtags>0 时应显示补标按钮")
        check(dsh_missing.is_visible(), "补标按钮应可见")
        check_eq(dsh_missing.get_attribute("data-testid"), "dsh-classify-missing-btn", "补标按钮 data-testid")
        check_eq(dsh_missing.inner_text().strip(), f"自动补标次分类（{cat['missing_subtags']}）", "补标按钮文案含 missing_subtags")
        check(dsh_missing.is_enabled(), "idle 时补标按钮应可用")
        check_eq(dsh_status.get_attribute("data-state"), "idle", "初始 DSH 状态 data-state")
        check(not dsh_status.is_visible(), "idle 时 DSH 状态区应隐藏")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "01-desktop-panel-expanded.png")
        print("PASS 展开：两组标题/21 chips/数量与 API 一致、aria-expanded=true、补标按钮按 missing_subtags 显示", flush=True)

        # --- 2. 收起 / 重开 / 切主标签自动收起 ---
        rail(page, "插画师").click()
        wait_js(page, "() => !document.querySelector('#artistSubpanel')", msg="再次点击插画师收起子面板")
        check_eq(rail(page, "插画师").get_attribute("aria-expanded"), "false", "收起后 aria-expanded")
        check_eq(rail(page, "插画师").get_attribute("aria-pressed"), "true", "收起后仍选中插画师")
        wait_count(page, len(illus))
        check_eq(set(card_ids(page)), set(illus), "收起后列表仍为插画师")
        print("PASS 再次点击插画师：子面板收起，主标签仍为插画师", flush=True)

        rail(page, "插画师").click()
        wait_panel_open(page)
        rail(page, "全部").click()
        wait_js(page, "() => !document.querySelector('#artistSubpanel')", msg="切到全部主标签自动收起")
        check_eq(rail(page, "插画师").get_attribute("aria-expanded"), "false", "切换其他主标签后 aria-expanded")
        wait_count(page, total)
        check_eq(set(card_ids(page)), {a["id"] for a in fx["artists"]}, "切回全部列表")
        print("PASS 切到其他主标签：子面板自动收起，列表恢复全部", flush=True)

        rail(page, "插画师").click()
        wait_panel_open(page)
        wait_count(page, len(illus))

        # --- 3. 键盘可达：Tab 可聚焦 + Enter 切换；纯场景空态 ---
        chip = panel_chip(page, "纯场景")
        chip.focus()
        check_eq(
            page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-subtag')"),
            "纯场景", "chip 应可获得键盘焦点",
        )
        page.keyboard.press("Enter")
        wait_js(
            page,
            "() => { const c = document.querySelector('#artistSubpanel [data-subtag=\"纯场景\"]');"
            " return !!c && c.getAttribute('aria-pressed') === 'true'; }",
            msg="Enter 选中纯场景",
        )
        wait_count(page, 0)
        check(page.locator("#artistsEmpty").is_visible(), "纯场景无匹配时应展示空态")
        check("没有符合条件的画师" in page.locator("#artistsEmpty").inner_text(), "空态中文案")
        check_eq(len(card_ids(page)), 0, "空态时卡片数为 0")
        check_eq(active_tags(page), ["纯场景"], "空态时仍显示已选 active subtag")
        check_eq(
            page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-subtag')"),
            "纯场景", "Enter 切换后焦点应保留在原 chip",
        )
        page.keyboard.press("Enter")
        wait_js(
            page,
            "() => { const c = document.querySelector('#artistSubpanel [data-subtag=\"纯场景\"]');"
            " return !!c && c.getAttribute('aria-pressed') === 'false'; }",
            msg="再次 Enter 取消纯场景",
        )
        wait_count(page, len(illus))
        check_eq(page.locator("#artistsEmpty").count(), 0, "取消后空态消失")
        check_eq(len(active_tags(page)), 0, "取消后 active summary 消失")
        print("PASS 键盘 Enter：纯场景→0 结果/空态；再次 Enter 取消→恢复 14；chip 焦点保留", flush=True)

        # --- 4. 多选 OR（同组 + 跨组）、移除单个、清除、面板清除 ---
        panel_chip(page, "人物插画").click()
        wait_count(page, 1)
        wait_js(page, "() => document.querySelector('#artistSubpanel [data-subtag=\"人物插画\"]').getAttribute('aria-pressed') === 'true'", msg="选中人物插画 aria")
        check_eq(card_ids(page), ["pixiv_31874437"], "人物插画过滤结果")
        check_eq(active_tags(page), ["人物插画"], "active subtags 显示人物插画")
        note = page.locator("#artistsResultNote").inner_text()
        check("二级分类" in note and "人物插画" in note, f"结果说明应包含二级分类：{note!r}")
        check_eq(panel_count(page, "人物插画"), "1", "选中人物插画后计数仍为 1")

        panel_chip(page, "厚涂").click()
        wait_count(page, 3)
        exp_thickness = expected_set({"厚涂"})
        check_eq(set(card_ids(page)), {"pixiv_31874437", "pixiv_43955344", "xhs_65c3bf18000000001101456c"}, "人物插画 OR 厚涂（跨组 OR）")
        check_eq(set(active_tags(page)), {"人物插画", "厚涂"}, "active subtags 两项")
        check_eq(panel_chip(page, "厚涂").get_attribute("aria-pressed"), "true", "厚涂 aria-pressed=true")
        check_eq(ui_count(page), 3, "OR 多选结果数")
        check_eq(panel_count(page, "厚涂"), "2", "API counts 厚涂仍为总数 2（不随选中变化）")

        panel_chip(page, "Q版/萌系").click()
        wait_count(page, 4)
        exp_q = expected_set({"人物插画", "厚涂", "Q版/萌系"})
        check_eq(set(card_ids(page)), exp_q, "三选 OR 结果集")
        check_eq(set(active_tags(page)), {"人物插画", "厚涂", "Q版/萌系"}, "active summary 三项")
        note = page.locator("#artistsResultNote").inner_text()
        for t in ("人物插画", "厚涂", "Q版/萌系"):
            check(t in note, f"结果说明缺少 {t}: {note!r}")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "02-desktop-filter-selected.png")
        print("PASS 多选 OR：人物插画→1，+厚涂→3，+Q版/萌系→4；结果计数/说明/aria 同步", flush=True)

        # 从 active summary 移除单个标签
        page.locator('[data-testid="active-subtags"] .av-active-subtag[data-subtag="人物插画"]').click()
        wait_count(page, 3)
        check_eq(set(card_ids(page)), expected_set({"厚涂", "Q版/萌系"}), "移除人物插画后 OR 结果")
        check_eq(panel_chip(page, "人物插画").get_attribute("aria-pressed"), "false", "人物插画 aria=false")
        check_eq(panel_chip(page, "厚涂").get_attribute("aria-pressed"), "true", "厚涂仍选中")
        check_eq(panel_chip(page, "Q版/萌系").get_attribute("aria-pressed"), "true", "Q版仍选中")

        page.locator('[data-testid="active-subtags-clear"]').click()
        wait_count(page, len(illus))
        check_eq(active_tags(page), [], "active summary 清除后为空")
        check_eq(panel_chip(page, "厚涂").get_attribute("aria-pressed"), "false", "清除后厚涂未选")
        check_eq(panel_chip(page, "Q版/萌系").get_attribute("aria-pressed"), "false", "清除后 Q版未选")
        check_eq(set(card_ids(page)), set(illus), "清除后恢复全部插画师")
        print("PASS 移除单个 active subtag 与清除全部：aria/count/列表同步恢复", flush=True)

        panel_chip(page, "纯场景").click()
        wait_count(page, 0)
        check(page.locator("#artistsEmpty").is_visible(), "纯场景空态")
        page.locator('#artistSubpanel [data-testid="subtags-clear"]').click()
        wait_count(page, len(illus))
        check_eq(active_tags(page), [], "面板清除细分后 active 为空")
        check_eq(panel_chip(page, "纯场景").get_attribute("aria-pressed"), "false", "面板清除后纯场景未选")
        check_eq(page.locator("#artistsEmpty").count(), 0, "面板清除后空态消失")
        print("PASS 面板底部「清除细分」：纯场景空态→清除恢复 14", flush=True)

        # --- 5. 与平台 / 搜索 / 排序共同生效 ---
        panel_chip(page, "厚涂").click()
        wait_count(page, 2)
        check_eq(set(card_ids(page)), expected_set({"厚涂"}), "厚涂基线 2 人")
        check_eq(card_ids(page), [a for a in illus if "厚涂" in SEED.get(a, [])], "默认排序按 API 顺序")
        page.select_option("#artistsPlatform", "xiaohongshu")
        wait_count(page, 1)
        check_eq(card_ids(page), ["xhs_65c3bf18000000001101456c"], "厚涂 + 平台小红书")
        note = page.locator("#artistsResultNote").inner_text()
        # 结果说明里平台沿用既有实现（显示平台 raw value xiaohongshu，而不是中文标签）
        check(("xiaohongshu" in note or "小红书" in note) and "厚涂" in note, f"平台+二级分类说明：{note!r}")
        page.fill("#artistsSearch", "不存在")
        wait_count(page, 0)
        check(page.locator("#artistsEmpty").is_visible(), "平台+厚涂+不匹配搜索空态")
        page.fill("#artistsSearch", "天乐")
        wait_count(page, 1)
        check_eq(card_ids(page), ["xhs_65c3bf18000000001101456c"], "厚涂 + 小红书 + 搜索天乐")
        page.select_option("#artistsPlatform", "全部")
        wait_count(page, 1)
        check_eq(card_ids(page), ["xhs_65c3bf18000000001101456c"], "厚涂 + 搜索天乐（平台全部）")
        page.fill("#artistsSearch", "")
        wait_count(page, 2)
        check_eq(card_ids(page), [a for a in illus if "厚涂" in SEED.get(a, [])], "清空搜索后厚涂 2 人")
        print("PASS 组合筛选：厚涂 2 → +小红书 1 → +不匹配搜索 0/空态 → +天乐 1 → 恢复", flush=True)

        clear_btn = page.locator('#artistSubpanel [data-testid="subtags-clear"]')
        clear_btn.click()
        wait_count(page, len(illus))
        check_eq(active_tags(page), [], "清掉厚涂后无 active subtags")
        default_order_names = card_names(page)
        page.select_option("#artistsSort", "name")
        wait_js(
            page,
            """() => {
                const names = [...document.querySelectorAll('#artistsResults .artist-card .artist-name')].map(e => e.textContent.trim());
                if (names.length !== 14) return false;
                const sorted = names.slice().sort((a, b) => a.localeCompare(b, 'zh-Hans-CN', {numeric: true, sensitivity: 'base'}));
                return names.every((n, i) => n === sorted[i]);
            }""",
            timeout=8000,
            msg="按名称排序生效",
        )
        sorted_names = card_names(page)
        expected_name_order = page.evaluate(
            """(names) => names.slice().sort((a, b) => a.localeCompare(b, 'zh-Hans-CN', {numeric: true, sensitivity: 'base'}))""",
            default_order_names,
        )
        check_eq(sorted_names, expected_name_order, "按名称升序排序结果（localeCompare zh-Hans-CN numeric base）")
        print(f"  [sort] 默认顺序前3={default_order_names[:3]}；按名称顺序前3={sorted_names[:3]}；顺序变化={sorted_names != default_order_names}", flush=True)
        page.select_option("#artistsSort", "order")
        wait_js(
            page,
            """(ids) => JSON.stringify([...document.querySelectorAll('#artistsResults .artist-card')].map(e => e.getAttribute('data-id'))) === JSON.stringify(ids)""",
            arg=illus,
            timeout=8000,
            msg="恢复默认排序",
        )
        check_eq(card_names(page), default_order_names, "切回默认排序恢复 API 顺序")
        check_eq(ui_count(page), 14, "排序后结果数仍为 14")
        print("PASS 排序共同生效：按名称升序=localeCompare(zh-Hans-CN,numeric,base)，切回默认 order 恢复 API 顺序", flush=True)

        # --- 6. 抽屉内手动标注：500 失败回滚/保留草稿 → 成功保存 → 刷新持久化 ---
        aid = "pixiv_31874437"
        code, before_detail = call_api(base, "GET", f"/api/artists/{aid}")
        check_eq(code, 200, "读取种子画师详情")
        before = artist_from_detail(before_detail)
        orig_style = list(before.get("style_tags") or [])
        check_eq(list(before.get("sub_tags") or []), ["人物插画", "日系"], "手动标注前 sub_tags")
        before_pills = style_pills_on_card(page, aid)
        open_drawer(page, aid)
        wait_drawer_view(page, expected_len=2)
        check_eq(drawer_view_tags(page), ["人物插画", "日系"], "抽屉视图展示已保存的 sub_tags")
        check(page.locator('[data-testid="drawer-subtags-view"] [data-testid="drawer-subtags-hint"]').count() == 0,
              "插画师抽屉不应显示非插画师提示")
        page.locator('#drawerRoot .drawer-action-btn[data-action="edit-artist"]').first.click()
        page.wait_for_selector("[data-drawer-subtags]", timeout=10000)
        dr = page.locator("[data-drawer-subtags]")
        check_eq(dr.locator('.av-dr-group[data-group="subject"] [data-action="drawer-toggle-subtag"]').count(), 11, "抽屉内容题材 chips 数")
        check_eq(dr.locator('.av-dr-group[data-group="style"] [data-action="drawer-toggle-subtag"]').count(), 10, "抽屉画风 chips 数")
        check_eq(dr.locator("[data-subtag-count]").inner_text().strip(), "已选 2 / 10", "抽屉初始已选计数")
        check_eq(drawer_chip(page, "人物插画").get_attribute("aria-pressed"), "true", "抽屉初始人物插画选中")
        check_eq(drawer_chip(page, "日系").get_attribute("aria-pressed"), "true", "抽屉初始日系选中")
        check_eq(drawer_chip(page, "厚涂").get_attribute("aria-pressed"), "false", "抽屉初始厚涂未选")
        check_eq(dr.locator('.av-dr-group[data-group="custom"]').count(), 0, "基线不应有自定义分组")

        drawer_chip(page, "厚涂").click()
        wait_js(
            page,
            """() => { const c = document.querySelector('[data-drawer-subtags] [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]');
                const cnt = document.querySelector('[data-drawer-subtags] [data-subtag-count]');
                return c && c.getAttribute('aria-pressed') === 'true' && cnt && cnt.textContent.trim() === '已选 3 / 10'; }""",
            msg="抽屉选中厚涂",
        )
        drawer_chip(page, "日系").click()
        wait_js(
            page,
            """() => { const c = document.querySelector('[data-drawer-subtags] [data-action="drawer-toggle-subtag"][data-subtag="日系"]');
                const cnt = document.querySelector('[data-drawer-subtags] [data-subtag-count]');
                return c && c.getAttribute('aria-pressed') === 'false' && cnt && cnt.textContent.trim() === '已选 2 / 10'; }""",
            msg="抽屉取消日系",
        )
        check_eq(drawer_chip(page, "人物插画").get_attribute("aria-pressed"), "true", "草稿保留人物插画")
        check_eq(drawer_chip(page, "厚涂").get_attribute("aria-pressed"), "true", "草稿选中厚涂")
        page.locator("[data-drawer-subtags]").scroll_into_view_if_needed()
        page.wait_for_timeout(260)
        shot(page, "03-desktop-drawer-edit.png")
        print("PASS 抽屉编辑区：两组 11+10 chips，已选 2/10 → 选厚涂 3/10 → 取消日系 2/10，草稿=['人物插画','厚涂']", flush=True)

        # 注入 500：草稿/错误提示/回滚
        inject = {"used": 0, "payload": None}
        patch_pattern = "**/api/artists/*"

        def inject_patch(route):
            req = route.request
            if req.method == "PATCH" and inject["used"] == 0:
                inject["used"] += 1
                inject["payload"] = req.post_data_json
                route.fulfill(
                    status=500,
                    content_type="application/json; charset=utf-8",
                    body=json.dumps(
                        {"ok": False, "error": "test_injected", "message": "保存失败（测试注入），请重试"},
                        ensure_ascii=False,
                    ),
                )
            else:
                route.continue_()

        page.route(patch_pattern, inject_patch)
        check_eq(page.locator("#drawerSaveBtn").get_attribute("data-testid"), "drawer-subtags-save", "保存按钮 data-testid")
        check(page.locator("#drawerSaveBtn").is_enabled(), "修改后保存按钮应可点")
        page.locator("#drawerSaveBtn").click()
        wait_js(
            page,
            """() => {
                const e = document.getElementById('drawerEditError');
                const t = document.getElementById('toastRoot');
                return !!e && !e.classList.contains('is-hidden') && e.textContent.includes('保存失败（测试注入）')
                    && !!t && t.textContent.includes('保存失败（测试注入）');
            }""",
            timeout=8000,
            msg="保存 500 后错误提示与 toast",
        )
        wait_js(
            page,
            "() => { const b = document.getElementById('drawerSaveBtn'); return !!b && !b.disabled; }",
            msg="保存失败后按钮恢复可重试",
        )
        check_eq(inject["used"], 1, "应只注入一次 PATCH 500")
        check_eq((inject["payload"] or {}).get("sub_tags"), ["人物插画", "厚涂"], "失败请求仍发送草稿 sub_tags")
        check("style_tags" not in (inject["payload"] or {}), "PATCH 不得携带 style_tags")
        check_eq(page.locator("[data-drawer-subtags]").count(), 1, "失败后仍留在编辑态")
        check_eq(drawer_chip(page, "厚涂").get_attribute("aria-pressed"), "true", "失败后草稿保留厚涂")
        check_eq(drawer_chip(page, "日系").get_attribute("aria-pressed"), "false", "失败后草稿保留取消日系")
        check_eq(page.locator("[data-drawer-subtags] [data-subtag-count]").inner_text().strip(), "已选 2 / 10", "失败后还显示已选 2/10")
        code, after_fail = call_api(base, "GET", f"/api/artists/{aid}")
        af = artist_from_detail(after_fail)
        check_eq(list(af.get("sub_tags") or []), ["人物插画", "日系"], "500 失败后服务端 sub_tags 未变（回滚）")
        check_eq(list(af.get("style_tags") or []), orig_style, "500 失败后服务端 style_tags 未变")
        print("PASS 手动标注失败回滚：注入 PATCH 500 → 编辑区报红/toast/按钮恢复可重试/草稿保留/服务端不变", flush=True)
        page.unroute(patch_pattern, inject_patch)

        # 等失败 toast 自动消失（error ttl 5600ms + 淡出 320ms），避免成功态截图残留旧错误提示
        wait_js(
            page,
            "() => { const t = document.getElementById('toastRoot'); return !!t && !t.querySelector('.toast'); }",
            timeout=12000,
            msg="等待 PATCH 500 的失败 toast 自动消失",
        )

        # 重试保存成功
        with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.request.url.endswith("/api/artists/" + aid), timeout=12000
        ) as resp_info:
            page.locator("#drawerSaveBtn").click()
        resp = resp_info.value
        check_eq(resp.status, 200, "保存 PATCH HTTP 状态")
        sent = resp.request.post_data_json or {}
        check_eq(sent.get("sub_tags"), ["人物插画", "厚涂"], "成功 PATCH 的 sub_tags")
        check("style_tags" not in sent, "成功 PATCH 也不得改 style_tags")
        wait_js(
            page,
            """() => !document.querySelector('[data-drawer-subtags]') && !!document.querySelector('[data-testid="drawer-subtags-view"]')""",
            timeout=10000,
            msg="保存成功后退出编辑态回视图",
        )
        wait_js(
            page,
            "() => { const t = document.getElementById('toastRoot'); return !!t && !!t.querySelector('.toast-ok'); }",
            timeout=5000,
            msg="保存成功 toast",
        )
        check_eq(drawer_view_tags(page), ["人物插画", "厚涂"], "保存后抽屉视图显示新 sub_tags")
        wait_js(
            page,
            """() => { const c = document.querySelector('.artist-card[data-id="pixiv_31874437"] .artist-subtags');
                return !!c && c.querySelectorAll('.artist-subtag').length === 2 && c.textContent.includes('厚涂'); }""",
            timeout=10000,
            msg="保存后卡片徽标更新",
        )
        check_eq(subtags_on_card(page, aid), ["人物插画", "厚涂"], "保存后卡片徽标 .artist-subtag")
        check_eq(style_pills_on_card(page, aid), before_pills, "保存后卡片旧 style_tags 徽标不变")
        wait_js(
            page,
            """() => {
                const a = document.querySelector('#artistSubpanel [data-subtag="厚涂"] .av-subchip-count');
                const b = document.querySelector('#artistSubpanel [data-subtag="日系"] .av-subchip-count');
                return !!a && !!b && a.textContent.trim() === '3' && b.textContent.trim() === '0';
            }""",
            timeout=10000,
            msg="保存后左栏计数刷新（厚涂 2→3，日系 1→0）",
        )
        code, after_save = call_api(base, "GET", f"/api/artists/{aid}")
        asv = artist_from_detail(after_save)
        check_eq(list(asv.get("sub_tags") or []), ["人物插画", "厚涂"], "保存后服务端 sub_tags")
        check_eq(list(asv.get("style_tags") or []), orig_style, "保存后服务端 style_tags 不变")
        page.locator('[data-testid="drawer-subtags-view"]').scroll_into_view_if_needed()
        page.wait_for_timeout(260)
        shot(page, "04-desktop-drawer-saved.png")
        close_drawer(page)
        print("PASS 手动标注保存：视图/卡片徽标/左栏计数(厚涂 3、日系 0)刷新，style_tags 原样不变", flush=True)

        # 刷新后保持
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#artistsResults .artist-card", timeout=30000)
        wait_js(
            page,
            "() => !!(window.Subcats && window.Subcats.getState && window.Subcats.getState().loaded === true)",
            timeout=30000,
            msg="刷新后 Subcats 加载完成",
        )
        page.wait_for_timeout(400)
        check_eq(ui_count(page), total, "刷新后默认全部列表总数")
        wait_js(
            page,
            """() => { const c = document.querySelector('.artist-card[data-id="pixiv_31874437"] .artist-subtags');
                return !!c && c.querySelectorAll('.artist-subtag').length === 2; }""",
            timeout=10000,
            msg="刷新后全列表卡片徽标保持",
        )
        check_eq(subtags_on_card(page, aid), ["人物插画", "厚涂"], "刷新后卡片徽标保持")
        check_eq(style_pills_on_card(page, aid), before_pills, "刷新后旧 style_tags 徽标仍不变")
        ensure_illustrator_panel(page)
        wait_count(page, len(illus))
        check_eq(panel_count(page, "厚涂"), "3", "刷新后厚涂计数 3")
        check_eq(panel_count(page, "日系"), "0", "刷新后日系计数 0")
        check_eq(subtags_on_card(page, aid), ["人物插画", "厚涂"], "刷新后插画师列表卡片徽标保持")
        open_drawer(page, aid)
        wait_drawer_view(page, expected_len=2)
        check_eq(drawer_view_tags(page), ["人物插画", "厚涂"], "刷新后抽屉视图仍为 ['人物插画','厚涂']")
        close_drawer(page)
        print("PASS 刷新持久化：重载后卡片徽标、左栏计数、抽屉视图仍保持人物插画+厚涂；style_tags 未受影响", flush=True)

        # --- 7. 无 XSS：自定义标签 '"><img src=x>' 在抽屉(任意主标签)与面板/卡片仅作为文本 ---
        rail(page, "全部").click()
        wait_js(page, "() => !document.querySelector('#artistSubpanel')", msg="XSS 前切到全部")
        wait_count(page, total)
        name_counts = Counter(a.get("name", "") for a in fx["artists"])
        candidates = [
            a for a in fx["artists"]
            if a.get("main_tag") == "未分类" and not (a.get("sub_tags") or [])
            and name_counts[a.get("name", "")] == 1
            and 1 <= len(a.get("name", "")) <= 14
            and all(ch not in a["name"] for ch in '"\\')
            and all(ch.isalnum() or ch in " _-·." for ch in a["id"])
        ]
        candidates.sort(key=lambda a: (len(a["name"]), a["name"]))
        xss_artist = None
        for cand in candidates[:25]:
            page.fill("#artistsSearch", cand["name"])
            try:
                wait_js(
                    page,
                    """(id) => { const el = document.getElementById('artistsCount');
                        const cards = document.querySelectorAll('#artistsResults .artist-card');
                        return !!el && el.textContent.trim() === '1' && cards.length === 1 && cards[0].getAttribute('data-id') === id; }""",
                    arg=cand["id"], timeout=2500, msg="唯一定位 XSS 候选画师",
                )
                xss_artist = cand
                break
            except AssertionError:
                continue
        check(xss_artist is not None, "找不到可通过搜索唯一定位的未分类候选画师用于 XSS 测试")
        xid = xss_artist["id"]
        print(f"  [xss] 使用未分类候选：name={xss_artist['name']!r} id={xid}", flush=True)
        code, x0 = call_api(base, "GET", f"/api/artists/{xid}")
        check_eq(code, 200, "XSS 候选画师详情")
        x0d = artist_from_detail(x0)
        xss_orig_style = list(x0d.get("style_tags") or [])
        check_eq(list(x0d.get("sub_tags") or []), [], "XSS 候选初始无 sub_tags")
        open_drawer(page, xid)
        wait_drawer_view(page, expected_len=0)
        hint = page.locator('[data-testid="drawer-subtags-view"] [data-testid="drawer-subtags-hint"]')
        check_eq(hint.count(), 1, "非插画师抽屉应有提示")
        check(hint.is_visible() and "不是插画师" in hint.inner_text(), "非插画师提示文案应清晰可见")
        check_eq(drawer_view_tags(page), [], "无 sub_tags 时视图为空占位、不显示标签")
        page.locator('#drawerRoot .drawer-action-btn[data-action="edit-artist"]').first.click()
        page.wait_for_selector("[data-drawer-subtags]", timeout=10000)
        check_eq(page.locator("#drawerSubtagCustomInput").get_attribute("maxlength"), "16", "自定义标签输入 maxlength=16")
        page.fill("#drawerSubtagCustomInput", XSS_PAYLOAD)
        page.locator('[data-testid="drawer-subtag-add"]').click()
        wait_js(
            page,
            """() => { const g = document.querySelector('[data-drawer-subtags] .av-dr-group[data-group="custom"]');
                return !!g && g.querySelectorAll('[data-action="drawer-toggle-subtag"]').length === 1; }""",
            timeout=6000,
            msg="添加自定义 XSS 标签到抽屉草稿",
        )
        custom_chip = page.locator('[data-drawer-subtags] .av-dr-group[data-group="custom"] [data-action="drawer-toggle-subtag"]')
        check_eq(custom_chip.count(), 1, "自定义分组应只有 1 个 chip")
        check_eq(custom_chip.get_attribute("data-subtag"), XSS_PAYLOAD, "自定义 chip data-subtag 应为原始文本")
        check_eq(custom_chip.get_attribute("aria-pressed"), "true", "新增自定义 chip 应选中")
        check_eq(page.locator("[data-drawer-subtags] [data-subtag-count]").inner_text().strip(), "已选 1 / 10", "添加自定义后已选 1/10")
        check_eq(page.locator("[data-drawer-subtags] img, [data-drawer-subtags] script").count(), 0, "自定义标签在编辑区不得生成 img/script 节点")
        check_eq(ui_count(page), 1, "未保存前搜索列表计数仍为 1")

        with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.request.url.endswith("/api/artists/" + xid), timeout=12000
        ) as xresp_info:
            page.locator("#drawerSaveBtn").click()
        xresp = xresp_info.value
        check_eq(xresp.status, 200, "XSS 标签保存 HTTP 状态")
        xpayload = xresp.request.post_data_json or {}
        check_eq(xpayload.get("sub_tags"), [XSS_PAYLOAD], "XSS 标签按原文保存到 sub_tags")
        check("style_tags" not in xpayload, "XSS 保存请求不得带 style_tags")
        wait_js(
            page,
            """() => !document.querySelector('[data-drawer-subtags]') && !!document.querySelector('[data-testid="drawer-subtags-view"]')""",
            timeout=10000,
            msg="XSS 标签保存后退出编辑态",
        )
        check_eq(drawer_view_tags(page), [XSS_PAYLOAD], "抽屉视图以文本展示 XSS 标签（textContent 原文）")
        hint = page.locator('[data-testid="drawer-subtags-view"] [data-testid="drawer-subtags-hint"]')
        check(hint.count() == 1 and hint.is_visible(), "非插画师保存后仍显示提示")
        check_eq(page.locator('[data-testid="drawer-subtags-view"] img, [data-testid="drawer-subtags-view"] script').count(), 0,
                 "抽屉视图不得生成 img/script 节点")
        check_eq(page.locator('img[src="x"]').count(), 0, "全页不得出现 img[src=x] 注入节点")
        code, x1 = call_api(base, "GET", f"/api/artists/{xid}")
        x1d = artist_from_detail(x1)
        check_eq(list(x1d.get("sub_tags") or []), [XSS_PAYLOAD], "XSS 标签服务端持久化原文")
        check_eq(list(x1d.get("style_tags") or []), xss_orig_style, "XSS 候选 style_tags 不变")
        page.locator('[data-testid="drawer-subtags-view"]').scroll_into_view_if_needed()
        page.wait_for_timeout(260)
        shot(page, "05-desktop-drawer-xss-saved.png")
        close_drawer(page)

        wait_js(
            page,
            """() => { const c = document.querySelector('.artist-card[data-id="__XID__"] .artist-subtags');
                return !!c && c.querySelectorAll('.artist-subtag').length === 1; }""".replace("__XID__", xid),
            timeout=10000,
            msg="保存后卡片徽标出现",
        )
        card_badge = subtags_on_card(page, xid)
        check_eq(card_badge, [XSS_PAYLOAD], "卡片徽标 .artist-subtag 以纯文本展示 XSS 标签")
        check_eq(
            page.locator(f'.artist-card[data-id="{xid}"] .artist-subtags img, .artist-card[data-id="{xid}"] .artist-subtags script').count(),
            0, "卡片徽标内不得生成 img/script 节点",
        )
        check_eq(page.locator('img[src="x"]').count(), 0, "全页仍不得出现 img[src=x]")

        # 面板自定义分组（未分类画师的自定义标签仍计入 custom_items）
        page.fill("#artistsSearch", "")
        page.wait_for_timeout(350)
        rail(page, "插画师").click()
        wait_panel_open(page)
        wait_js(
            page,
            """() => { const g = document.querySelector('#artistSubpanel [data-testid="subtag-chips-custom"]');
                return !!g && g.querySelectorAll('[data-action="toggle-subtag"]').length === 1; }""",
            timeout=10000,
            msg="左栏自定义分组出现",
        )
        # 注意：XSS 标签含引号，不能拼进 CSS 选择器；自定义分组里只有这一个 chip，直接用分组定位后断言属性/文本。
        custom_panel = page.locator('#artistSubpanel [data-testid="subtag-chips-custom"] [data-action="toggle-subtag"]')
        check_eq(custom_panel.count(), 1, "左栏应渲染 1 个自定义 XSS chip")
        check_eq(custom_panel.get_attribute("data-subtag"), XSS_PAYLOAD, "左栏自定义 chip data-subtag 为原始文本")
        check_eq(custom_panel.locator(".av-subchip-name").inner_text().strip(), XSS_PAYLOAD, "左栏自定义 chip 名称以纯文本展示 XSS 标签")
        check_eq(custom_panel.get_attribute("aria-pressed"), "false", "自定义 chip 初始 aria-pressed=false")
        check_eq(page.locator("#artistSubpanel img, #artistSubpanel script").count(), 0, "左栏面板不得生成 img/script 节点")
        check_eq(page.locator('img[src="x"]').count(), 0, "全页仍不得出现 img[src=x]")
        scroll_to(page, '#artistSubpanel [data-testid="subtag-chips-custom"]', 260)
        page.wait_for_timeout(200)
        shot(page, "06-desktop-custom-tag-panel.png")
        print("PASS 无 XSS：自定义标签 %r 在抽屉编辑/视图、卡片徽标、左栏自定义分组均为纯文本，未生成 img/script；非插画师提示可见" % XSS_PAYLOAD, flush=True)

        # 清理隔离副本里的 XSS 数据
        patch_artist(base, xid, {"sub_tags": []})
        code, x2 = call_api(base, "GET", f"/api/artists/{xid}")
        x2d = artist_from_detail(x2)
        check_eq(list(x2d.get("sub_tags") or []), [], "清理后 XSS 候选 sub_tags 为空")
        check_eq(list(x2d.get("style_tags") or []), xss_orig_style, "清理后 XSS 候选 style_tags 不变")
        cat_clean = fetch_categories(base)
        check_eq(cat_clean.get("custom_items"), [], "清理后 custom_items 为空")
        print("PASS XSS 测试数据已通过 API 清理（隔离副本）", flush=True)

        assert_diag(diag, "desktop")
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 场景二：移动 390×844
# ---------------------------------------------------------------------------
def run_mobile(browser, base, fx, diags):
    print("\n=== 场景二：移动 390×844 子面板、过滤列表、抽屉标注区、无横向溢出 ===", flush=True)
    cat = fx["cat"]
    total = fx["total"]
    illus = fx["illustrators"]
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=1,
        is_mobile=True, has_touch=True, locale="zh-CN",
    )
    page = ctx.new_page()
    page.set_default_timeout(15000)
    diag = attach_diag(page, "mobile", diags)
    try:
        goto_artists(page, base)
        check_eq(ui_count(page), total, "移动端初始全部画师数")
        assert_no_overflow(page, "mobile-initial")

        ensure_illustrator_panel(page)
        wait_count(page, len(illus))
        check_eq(panel_count(page, "厚涂"), "2", "移动端子面板厚涂计数")
        check_eq(panel_count(page, "日系"), "1", "移动端子面板日系计数")
        check_eq(page.locator('#artistSubpanel .av-subchip').count(), 21, "移动端 21 个内置 chips 渲染")
        scroll_to(page, "#artistSubpanel", 112)
        shot(page, "07-mobile-panel-expanded.png")
        assert_no_overflow(page, "mobile-panel-open")
        print("PASS 移动端展开：21 chips、计数准确，无横向溢出", flush=True)

        panel_chip(page, "厚涂").click()
        wait_count(page, 2)
        check_eq(set(card_ids(page)), {"pixiv_43955344", "xhs_65c3bf18000000001101456c"}, "移动端厚涂过滤 2 人")
        check_eq(set(active_tags(page)), {"厚涂"}, "移动端 active subtags")
        check_eq(page.locator("#artistSubpanel").count(), 1, "移动端选中子分类后仍可切换其他子分类")
        scroll_to(page, "#artistsCount", 235)
        page.wait_for_timeout(260)
        shot(page, "08-mobile-filter-selected.png")
        assert_no_overflow(page, "mobile-filter-selected")
        print("PASS 移动端厚涂过滤：2 人、active subtag 显示、无横向溢出", flush=True)

        # 清除选择，打开抽屉标注区（移动端）
        page.locator('[data-testid="active-subtags-clear"]').click()
        wait_count(page, len(illus))
        check_eq(active_tags(page), [], "移动端清除后 active 为空")
        check_eq(panel_chip(page, "厚涂").get_attribute("aria-pressed"), "false", "移动端清除后厚涂未选")
        open_drawer(page, "pixiv_43955344")
        wait_drawer_view(page, expected_len=2)
        page.locator('#drawerRoot .drawer-action-btn[data-action="edit-artist"]').first.click()
        page.wait_for_selector("[data-drawer-subtags]", timeout=10000)
        check_eq(drawer_chip(page, "厚涂").get_attribute("aria-pressed"), "true", "移动端抽屉初始厚涂选中")
        check_eq(drawer_chip(page, "人物立绘").get_attribute("aria-pressed"), "true", "移动端抽屉初始人物立绘选中")
        page.locator("[data-drawer-subtags]").scroll_into_view_if_needed()
        page.wait_for_timeout(320)
        shot(page, "09-mobile-drawer-edit.png")
        assert_no_overflow(page, "mobile-drawer-edit")
        assert page.locator("[data-drawer-subtags]").is_visible(), "移动端抽屉标注区应可见"
        page.locator("#drawerRoot .drawer-close").first.click()
        wait_js(page, "() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=8000, msg="移动端关闭抽屉")
        page.wait_for_timeout(180)
        assert_no_overflow(page, "mobile-drawer-closed")
        print("PASS 移动端抽屉：标注区可见且可操作，打开/关闭均无横向溢出", flush=True)

        assert_diag(diag, "mobile")
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 场景三：DSH 按钮 —— mock 成功 / 取消 / 补标 / 503 / 重试 / idle / 恢复
# ---------------------------------------------------------------------------
class DshMock:
    """只 mock /api/classify/*；/api/artists 仍走隔离副本的真实后端。"""

    def __init__(self, base, promotions, missing_targets):
        self.base = base
        self.promotions = promotions              # [{'id':..., 'patch':{'main_tag':'插画师','sub_tags':[...]}}]
        self.missing_targets = missing_targets    # [{'id':..., 'patch':{'sub_tags':[...]}}]
        self.phase = "success"
        self.mode = None
        self.posts = []
        self.status_gets = 0
        self.get_calls = 0
        self.cancel_calls = 0
        self.recover_gets = 0
        self.promoted = False
        self.missing_applied = False
        self.last_current = ""
        self.current1 = "测试画师B"
        self.current2 = "测试画师C"
        self.recover_artist = "恢复测试画师"
        # 初始页面加载会 GET /status（用于恢复运行中任务）；真实后端在尚未 run 时返回 idle。
        # 只有本 mock 收到 POST /run 后才进入各 phase 的状态机。
        self.started = False

    def _patch(self, aid, fields):
        patch_artist(self.base, aid, fields)

    def _apply_promotions(self):
        if self.promoted:
            return
        for item in self.promotions:
            self._patch(item["id"], item["patch"])
        self.promoted = True
        print(f"  [mock] 已将 {len(self.promotions)} 位未分类画师在隔离副本中 PATCH 为插画师并写入 sub_tags", flush=True)

    def _apply_missing(self):
        if self.missing_applied:
            return
        for item in self.missing_targets:
            self._patch(item["id"], item["patch"])
        self.missing_applied = True
        print(f"  [mock] 已为 {len(self.missing_targets)} 位插画师在隔离副本中 PATCH sub_tags（main_tag 不变）", flush=True)

    @staticmethod
    def _running(processed, current, total, mode="unclassified"):
        return {
            "ok": True, "state": "running", "running": True, "mode": mode,
            "total": total, "processed": processed, "failed": 0, "skipped": 0,
            "current": current,
        }

    def handle(self, route):
        req = route.request
        path = urlparse.urlparse(req.url).path

        def send(status, payload):
            route.fulfill(status=status, content_type="application/json; charset=utf-8",
                          body=json.dumps(payload, ensure_ascii=False))

        if req.method == "POST" and path == "/api/classify/run":
            body = req.post_data_json or {}
            self.posts.append({"phase": self.phase, "body": body})
            self.started = True
            self.mode = body.get("mode", "unclassified")
            self.get_calls = 0
            ph = self.phase
            if ph == "success":
                send(200, self._running(0, "", 3, "unclassified"))
            elif ph == "cancel":
                send(200, self._running(0, "", 3, "unclassified"))
            elif ph == "missing":
                self._apply_missing()
                send(200, {
                    "ok": True, "state": "done", "running": False, "mode": "missing_subtags",
                    "total": 2, "processed": 2, "failed": 0, "skipped": 0,
                    "message": "已为 2 位插画师补标次分类",
                })
            elif ph == "error503":
                send(503, {
                    "ok": False, "code": "dsh_unavailable", "error": "dsh_unavailable",
                    "message": "DSH 自动分类暂不可用：未找到 DSH 分类模块（app/dsh_classify.py）或 DSH 尚未配置。",
                })
            elif ph == "retry_done":
                send(200, {
                    "ok": True, "state": "done", "running": False, "mode": "unclassified",
                    "total": 1, "processed": 1, "failed": 0, "skipped": 0, "message": "重试完成",
                })
            elif ph == "idle_ok":
                send(200, {
                    "ok": True, "state": "idle", "running": False, "mode": "unclassified",
                    "total": 0, "processed": 0, "failed": 0, "skipped": 0,
                })
            else:
                send(500, {"ok": False, "error": "unexpected_mock_phase", "message": f"mock 未处理 phase={ph}"})
            return

        if req.method == "GET" and path == "/api/classify/status":
            self.status_gets += 1
            ph = self.phase
            if not self.started:
                send(200, {
                    "ok": True, "state": "idle", "running": False, "mode": "unclassified",
                    "total": 0, "processed": 0, "failed": 0, "skipped": 0,
                })
            elif ph == "success":
                self.get_calls += 1
                if self.get_calls == 1:
                    self._apply_promotions()
                    self.last_current = self.current1
                    send(200, self._running(1, self.current1, 3))
                elif self.get_calls == 2:
                    self.last_current = self.current2
                    send(200, self._running(2, self.current2, 3))
                else:
                    send(200, {
                        "ok": True, "state": "done", "running": False, "mode": "unclassified",
                        "total": 3, "processed": 3, "failed": 0, "skipped": 0,
                        "message": "已分类 3 位画师",
                    })
            elif ph == "cancel":
                self.get_calls += 1
                if self.get_calls == 1:
                    send(200, self._running(1, "取消测试画师", 3))
                elif self.cancel_calls >= 1:
                    send(200, {
                        "ok": True, "state": "cancelled", "running": False, "cancelled": True,
                        "mode": "unclassified", "total": 3, "processed": 1, "failed": 0,
                        "skipped": 2, "message": "已停止",
                    })
                else:
                    send(200, self._running(1, "取消测试画师", 3))
            elif ph == "missing":
                send(200, {
                    "ok": True, "state": "done", "running": False, "mode": "missing_subtags",
                    "total": 2, "processed": 2, "failed": 0, "skipped": 0,
                    "message": "已为 2 位插画师补标次分类",
                })
            elif ph == "recover_running":
                self.recover_gets += 1
                if self.recover_gets == 1:
                    send(200, self._running(2, self.recover_artist, 3))
                elif self.recover_gets == 2:
                    send(200, self._running(3, "", 3))
                else:
                    send(200, {
                        "ok": True, "state": "done", "running": False, "mode": "unclassified",
                        "total": 3, "processed": 3, "failed": 0, "skipped": 0,
                        "message": "恢复后完成",
                    })
            elif ph == "recover_idle":
                self.recover_gets += 1
                send(200, {
                    "ok": True, "state": "idle", "running": False, "mode": "unclassified",
                    "total": 0, "processed": 0, "failed": 0, "skipped": 0,
                })
            else:
                send(200, {"ok": True, "state": "idle", "running": False, "total": 0, "processed": 0})
            return

        if req.method == "POST" and path == "/api/classify/cancel":
            self.cancel_calls += 1
            if self.phase == "cancel":
                send(200, {
                    "ok": True, "state": "cancelling", "running": True, "cancelled": False,
                    "mode": "unclassified", "total": 3, "processed": 1, "failed": 0, "skipped": 0,
                })
            else:
                send(409, {"ok": False, "error": "no_running_task", "message": "当前没有正在运行的 DSH 分类任务。"})
            return

        send(404, {"ok": False, "error": "mock_unhandled", "message": f"mock 未处理 {req.method} {path}"})


def expect_status_state(page, expected, timeout=10000):
    wait_js(
        page,
        """(st) => { const el = document.querySelector('#avDshClassifyStatus');
            return !!el && el.getAttribute('data-state') === st; }""",
        arg=expected, timeout=timeout, msg=f"DSH 状态 data-state={expected}",
    )


def expect_dsh_count(page, key, value, timeout=10000):
    wait_js(
        page,
        """([key, value]) => { const el = document.querySelector('#avDshClassifyStatus [data-dsh-count="' + key + '"]');
            return !!el && el.textContent.trim() === String(value); }""",
        arg=[key, value], timeout=timeout, msg=f"DSH 计数 {key}={value}",
    )


def run_dsh(browser, base, fx, diags):
    print("\n=== 场景三：DSH 自动分类（mock /api/classify/**，真实隔离副本数据刷新） ===", flush=True)
    cat = fx["cat"]
    base_counts = dict(cat["counts"])
    base_unclassified = fx["unclassified"]
    base_illustrators = len(fx["illustrators"])
    base_missing = cat["missing_subtags"]
    base_with_subtags = cat["with_subtags"]

    # 3 位未分类候选（对象安全、无 sub_tags）；2 位空标签插画师作为补标候选
    candidates = [a for a in fx["artists"] if a.get("main_tag") == "未分类" and not (a.get("sub_tags") or [])]
    safe = lambda a: all(ch.isalnum() or ch in "_-" for ch in a["id"]) and 1 <= len(a["name"]) <= 12
    candidates = [a for a in candidates if safe(a)]
    check(len(candidates) >= 3, "隔离夹具至少需要 3 位未分类候选画师")
    promo_tags = [
        ["人物插画", "日系"],
        ["人物场景", "厚涂"],
        ["原创", "清新/治愈"],
    ]
    promotions = [
        {"id": candidates[i]["id"], "patch": {"main_tag": "插画师", "sub_tags": promo_tags[i]}}
        for i in range(3)
    ]
    missing_candidates = [aid for aid in fx["illustrators"] if not SEED.get(aid)]
    check(len(missing_candidates) >= 2, "隔离夹具至少需要 2 位 missing_subtags 插画师")
    missing_tags = [["纯场景", "写实"], ["概念设计", "极简/线稿"]]
    missing_targets = [
        {"id": missing_candidates[i], "patch": {"sub_tags": missing_tags[i]}}
        for i in range(2)
    ]

    mock = DshMock(base, promotions, missing_targets)
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    page = ctx.new_page()
    page.set_default_timeout(15000)
    diag = attach_diag(page, "dsh", diags)
    page.route("**/api/classify/**", mock.handle)
    try:
        goto_artists(page, base)
        ensure_illustrator_panel(page)
        wait_count(page, base_illustrators)
        panel = page.locator("#artistSubpanel")
        btn = page.locator("#avDshClassifyBtn")
        miss_btn = page.locator("#avDshClassifyMissingBtn")
        status = page.locator("#avDshClassifyStatus")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{base_unclassified}）", "DSH 主按钮初始文案")
        check_eq(miss_btn.inner_text().strip(), f"自动补标次分类（{base_missing}）", "DSH 补标按钮初始文案")
        check_eq(status.get_attribute("data-state"), "idle", "DSH 初始 idle 状态")
        check(not status.is_visible(), "DSH 初始状态区隐藏")
        check_eq(mock.status_gets, 1, "页面加载时 init 恢复调用 GET /status 一次")
        print("PASS DSH 初始：主按钮 218、补标按钮 8、状态区 idle 隐藏", flush=True)

        # ---------------- A. 主按钮成功流程 ----------------
        print("--- A. 主按钮：运行中 → 轮询进度 → 完成 → 刷新计数 ---", flush=True)
        mock.phase = "success"
        btn.click()
        expect_status_state(page, "running", timeout=8000)
        checks_status_gets_initial = mock.status_gets
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                const p = s && s.querySelector('[data-dsh-count="processed"]');
                return !!s && s.getAttribute('data-state') === 'running' && !!p && p.textContent.trim() === '1'; }""",
            timeout=8000, msg="首次轮询 processed=1",
        )
        check_eq(mock.posts[-1]["body"], {"mode": "unclassified"}, "POST /run 默认 unclassified body")
        check_eq(mock.get_calls, 1, "首次轮询调用次数")
        check(not btn.is_enabled(), "运行中主按钮应禁用")
        check_eq(btn.inner_text().strip(), "DSH 分类中…", "运行中主按钮文案")
        check(not miss_btn.is_enabled(), "运行中补标按钮也应禁用")
        check_eq(miss_btn.inner_text().strip(), f"自动补标次分类（{base_missing}）", "运行中补标按钮仍独立显示原 N")
        expect_dsh_count(page, "total", 3)
        expect_dsh_count(page, "failed", 0)
        pb = status.locator(".av-dsh-progress")
        check_eq(pb.get_attribute("role"), "progressbar", "进度条 role")
        check_eq(pb.get_attribute("aria-valuenow"), "1", "进度条 aria-valuenow=1")
        check_eq(pb.get_attribute("aria-valuemax"), "3", "进度条 aria-valuemax=3")
        counts_text = status.locator(".av-dsh-counts").inner_text()
        check("已处理 1 / 3" in counts_text and "失败 0" in counts_text, f"状态进度中文文案：{counts_text!r}")
        cur = status.locator('[data-dsh-count="current"]')
        check_eq(cur.inner_text().strip(), mock.current1, "当前画师显示")
        cancel_btn = page.locator("#avDshClassifyCancelBtn")
        check_eq(cancel_btn.count(), 1, "运行中应显示停止按钮")
        check(cancel_btn.is_enabled(), "运行中停止按钮应可用")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "10-desktop-dsh-running.png")
        print("PASS DSH 运行态：processed=1/3 当前画师显示、progressbar aria 1/3、主/补标按钮禁用、停止按钮可用", flush=True)

        # 等待完成（后续轮询 2/3 → done）；完成前先在第二个轮询点做一次进度检查
        expect_dsh_count(page, "processed", 3, timeout=15000)
        expect_status_state(page, "done", timeout=6000)
        expected_un_after_a = base_unclassified - len(promotions)
        expected_illus_after_a = base_illustrators + len(promotions)
        wait_js(
            page,
            """([un, illus]) => {
                const b = document.querySelector('#avDshClassifyBtn');
                const c = document.getElementById('artistsCount');
                return !!b && b.textContent.includes('（' + un + '）') && !!c && c.textContent.trim() === String(illus);
            }""",
            arg=[expected_un_after_a, expected_illus_after_a], timeout=15000,
            msg="DSH 完成后按钮计数与插画师列表计数刷新",
        )
        check(status.is_visible() and status.get_attribute("data-state") == "done", "完成状态应可见 data-state=done")
        check_eq(status.locator(".dsh-status-text").inner_text().strip(), "分类完成", "完成状态主文案")
        check_eq(status.locator('[data-testid="dsh-classify-done"]').count(), 1, "完成态块存在")
        check_eq(status.locator('[data-dsh-count="processed"]').inner_text().strip(), "3", "完成态 processed=3")
        check_eq(status.locator('[data-dsh-count="total"]').inner_text().strip(), "3", "完成态 total=3")
        check_eq(status.locator('[data-dsh-count="failed"]').inner_text().strip(), "0", "完成态 failed=0")
        check(btn.is_enabled(), "完成后主按钮恢复可点")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "完成后主按钮计数刷新")
        check(miss_btn.is_enabled(), "完成后补标按钮恢复可点")
        check_eq(miss_btn.inner_text().strip(), f"自动补标次分类（{base_missing}）", "主流程完成后补标按钮仍显示且计数不变")
        check_eq(page.locator("#avDshClassifyCancelBtn").count(), 0, "完成后停止按钮消失")
        toast_ok = page.locator("#toastRoot .toast-ok")
        check(toast_ok.count() >= 1, "完成后应有成功 toast")
        toast_text = toast_ok.last.inner_text()
        check("DSH 自动分类完成" in toast_text and "已处理 3 位画师" in toast_text, f"完成 toast 文案：{toast_text!r}")
        # 真实隔离副本计数
        cat_after_a = fetch_categories(base)
        exp_counts_a = dict(base_counts)
        for tags in promo_tags:
            for t in tags:
                exp_counts_a[t] += 1
        for t, n in exp_counts_a.items():
            check_eq(cat_after_a["counts"].get(t, 0), n, f"主流程后 counts[{t}]")
        check_eq(cat_after_a["unclassified"], expected_un_after_a, "主流程后 unclassified")
        check_eq(cat_after_a["with_subtags"], base_with_subtags + 3, "主流程后 with_subtags")
        check_eq(cat_after_a["missing_subtags"], base_missing, "主流程后 missing_subtags 仍为 8")
        # 卡片列表增加 3 位、徽标同步
        wait_js(
            page,
            "(ids) => { const got = [...document.querySelectorAll('#artistsResults .artist-card')].map(e => e.getAttribute('data-id')); return ids.every(id => got.includes(id)) && got.length === 17; }",
            arg=[p["id"] for p in promotions], timeout=10000, msg="刷新后新分类 3 人进入插画师列表",
        )
        for item in promotions:
            check(set(card_ids(page)) >= {item["id"]}, f"新分类画师 {item['id']} 应在列表")
            check_eq(subtags_on_card(page, item["id"]), item["patch"]["sub_tags"], f"新分类画师 {item['id']} 卡片徽标")
        wait_js(
            page,
            """() => { const a = document.querySelector('#artistSubpanel [data-subtag="厚涂"] .av-subchip-count');
                const b = document.querySelector('#artistSubpanel [data-subtag="原创"] .av-subchip-count');
                return !!a && !!b && a.textContent.trim() === '3' && b.textContent.trim() === '2'; }""",
            timeout=8000, msg="主流程后左栏 chips 计数刷新（厚涂 3、原创 2）",
        )
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "11-desktop-dsh-done.png")
        status_gets_after_a = mock.status_gets
        page.wait_for_timeout(2100)
        check_eq(mock.status_gets, status_gets_after_a, "完成后应停止轮询 GET /status")
        print(f"PASS DSH 完成：3/3、失败 0、toast、主按钮计数 {expected_un_after_a}、列表 {expected_illus_after_a} 人、计数与徽标刷新；完成后轮询停止", flush=True)

        # ---------------- B. 取消流程 ----------------
        print("--- B. 主按钮：运行中 → 停止 → 已停止 ---", flush=True)
        mock.phase = "cancel"
        btn.click()
        expect_status_state(page, "running", timeout=8000)
        expect_dsh_count(page, "processed", 1, timeout=8000)
        cancel_btn = page.locator("#avDshClassifyCancelBtn")
        check(cancel_btn.count() == 1 and cancel_btn.is_enabled(), "取消前停止按钮可用")
        cancel_btn.click()
        wait_js(
            page,
            """() => { const b = document.querySelector('#avDshClassifyCancelBtn');
                return !!b && b.disabled && b.textContent.includes('停止中'); }""",
            timeout=5000, msg="点击停止后按钮禁用并显示停止中…",
        )
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                return !!s && s.getAttribute('data-state') === 'running' && s.textContent.includes('正在停止'); }""",
            timeout=5000, msg="停止请求返回 running 后显示正在停止…",
        )
        check_eq(mock.cancel_calls, 1, "POST /api/classify/cancel 调用一次")
        expect_status_state(page, "done", timeout=9000)
        check_eq(status.get_attribute("data-state"), "done", "取消完成后 data-state=done")
        check_eq(status.locator(".dsh-status-text").inner_text().strip(), "已停止", "取消完成文案")
        done_el = status.locator('[data-testid="dsh-classify-done"]')
        check(done_el.count() == 1 and "is-cancelled" in (done_el.get_attribute("class") or ""), "取消态完成块带 is-cancelled")
        check_eq(status.locator('[data-dsh-count="processed"]').inner_text().strip(), "1", "取消态 processed=1")
        check_eq(status.locator('[data-dsh-count="total"]').inner_text().strip(), "3", "取消态 total=3")
        check_eq(status.locator('[data-dsh-count="failed"]').inner_text().strip(), "0", "取消态 failed=0")
        info_toast = page.locator("#toastRoot .toast-info")
        check(info_toast.count() >= 1, "取消后应有 info toast")
        info_text = info_toast.last.inner_text()
        check("DSH 分类已停止" in info_text and "已处理 1 / 3" in info_text, f"取消 toast 文案：{info_text!r}")
        check(btn.is_enabled(), "取消后主按钮恢复可点")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "取消后主按钮计数仍为 215")
        check_eq(status.locator('[data-testid="dsh-classify-error"]').count(), 0, "取消态不应显示错误块")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "12-desktop-dsh-cancelled.png")
        gets_after_cancel = mock.status_gets
        page.wait_for_timeout(2100)
        check_eq(mock.status_gets, gets_after_cancel, "取消完成后应停止轮询")
        print("PASS DSH 停止：停止中禁用态 → 已停止(is-cancelled)、1/3、info toast、按钮恢复、轮询停止", flush=True)

        # ---------------- C. 补标按钮独立流程 ----------------
        print("--- C. 补标按钮：自动补标次分类（缺次分类插画师） ---", flush=True)
        mock.phase = "missing"
        miss_btn.click()
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                const d = s && s.querySelector('[data-testid="dsh-classify-done"]');
                return !!s && s.getAttribute('data-state') === 'done' && !!d && s.querySelector('.dsh-status-text').textContent.trim() === '补标完成'; }""",
            timeout=10000, msg="补标完成态文案「补标完成」",
        )
        check_eq(mock.posts[-1]["body"], {"mode": "missing_subtags"}, "补标 POST /run body mode=missing_subtags")
        expect_dsh_count(page, "processed", 2)
        expect_dsh_count(page, "total", 2)
        expect_dsh_count(page, "failed", 0)
        check_eq(status.locator(".dsh-status-text").inner_text().strip(), "补标完成", "补标完成主文案")
        missing_after = base_missing - len(missing_targets)
        wait_js(
            page,
            """(n) => { const b = document.querySelector('#avDshClassifyMissingBtn');
                return !!b && b.textContent.includes('（' + n + '）'); }""",
            arg=missing_after, timeout=12000, msg="补标完成后补标按钮计数刷新为 6",
        )
        check_eq(miss_btn.inner_text().strip(), f"自动补标次分类（{missing_after}）", "补标按钮完成后文案")
        check(btn.is_enabled(), "补标完成后主按钮仍可用")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "补标不应改变未分类数/主按钮文案")
        miss_ok = page.locator("#toastRoot .toast-ok")
        miss_toast = miss_ok.last.inner_text() if miss_ok.count() else ""
        check("DSH 自动补标完成" in miss_toast and "已处理 2 位画师" in miss_toast, f"补标完成 toast 文案：{miss_toast!r}")
        cat_after_c = fetch_categories(base)
        check_eq(cat_after_c["missing_subtags"], missing_after, "补标后 missing_subtags=6")
        check_eq(cat_after_c["unclassified"], expected_un_after_a, "补标后 unclassified 仍 215")
        check_eq(cat_after_c["with_subtags"], base_with_subtags + 3 + 2, "补标后 with_subtags=11")
        exp_counts_c = dict(exp_counts_a)
        for tags in missing_tags:
            for t in tags:
                exp_counts_c[t] += 1
        for t, n in exp_counts_c.items():
            check_eq(cat_after_c["counts"].get(t, 0), n, f"补标后 counts[{t}]")
        for item in missing_targets:
            check_eq(subtags_on_card(page, item["id"]), item["patch"]["sub_tags"], f"补标画师 {item['id']} 卡片徽标更新")
        wait_js(
            page,
            """() => { const a = document.querySelector('#artistSubpanel [data-subtag="纯场景"] .av-subchip-count');
                const b = document.querySelector('#artistSubpanel [data-subtag="概念设计"] .av-subchip-count');
                return !!a && !!b && a.textContent.trim() === '1' && b.textContent.trim() === '1'; }""",
            timeout=8000, msg="补标后左栏纯场景/概念设计计数更新",
        )
        # 补标完成后再等两秒确认 missing 状态未被主流程覆盖、轮询停止
        c_gets = mock.status_gets
        page.wait_for_timeout(2000)
        check_eq(mock.status_gets, c_gets, "补标完成后不应继续轮询")
        print("PASS DSH 补标：独立按钮 POST mode=missing_subtags、补标完成 2/2、toast、missing 8→6、主任务按钮 215 不变", flush=True)

        # ---------------- D. 503 DSH 未配置 → 清晰中文错误、按钮恢复可重试 ----------------
        print("--- D. 主按钮 503：DSH 未配置/不可用 → 错误中文提示、可重试 ---", flush=True)
        # 等上一步补标成功 toast 自动消失，避免 503 截图里新旧 toast 重叠
        wait_js(
            page,
            "() => { const t = document.getElementById('toastRoot'); return !!t && !t.querySelector('.toast'); }",
            timeout=12000,
            msg="等待补标成功 toast 自动消失后再触发 503",
        )
        mock.phase = "error503"
        gets_before_err = mock.status_gets
        posts_before_err = len(mock.posts)
        btn.click()
        expect_status_state(page, "error", timeout=8000)
        err_el = status.locator('[data-testid="dsh-classify-error"]')
        wait_js(page, "() => !!document.querySelector('#avDshClassifyStatus [data-testid=\"dsh-classify-error\"]')", timeout=5000, msg="错误块出现")
        err_text = err_el.inner_text().strip()
        check("DSH" in err_text and ("未配置" in err_text or "暂不可用" in err_text), f"503 错误中文文案：{err_text!r}")
        check_eq(err_el.get_attribute("role"), "alert", "错误块 role=alert")
        err_toast = page.locator("#toastRoot .toast-error")
        check(err_toast.count() >= 1, "503 应有 error toast")
        toast_err_text = err_toast.last.inner_text()
        check("DSH" in toast_err_text and ("未配置" in toast_err_text or "暂不可用" in toast_err_text), f"503 error toast：{toast_err_text!r}")
        check(btn.is_enabled(), "503 后主按钮恢复可重试")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "503 后主按钮恢复原文案")
        check_eq(len(mock.posts), posts_before_err + 1, "503 只发一次 POST /run")
        check_eq(mock.status_gets, gets_before_err, "503 不应启动状态轮询")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "13-desktop-dsh-503-error.png")
        print(f"PASS DSH 503：错误块/toast 文案清晰中文（{err_text[:56]}…）、按钮可重试、无轮询", flush=True)

        # 重试成功（POST 直接 done）
        mock.phase = "retry_done"
        btn.click()
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                return !!s && s.getAttribute('data-state') === 'done' && s.querySelector('.dsh-status-text').textContent.trim() === '分类完成'; }""",
            timeout=8000, msg="重试后直接完成",
        )
        expect_dsh_count(page, "processed", 1)
        expect_dsh_count(page, "total", 1)
        check(btn.is_enabled(), "重试完成后按钮可用")
        retry_ok = page.locator("#toastRoot .toast-ok")
        retry_text = retry_ok.last.inner_text() if retry_ok.count() else ""
        check("DSH 自动分类完成" in retry_text and "已处理 1 位画师" in retry_text, f"重试完成 toast：{retry_text!r}")
        print("PASS DSH 重试：503 后再次点击成功（POST 返回 done 1/1），错误块消失、toast/完成态正确", flush=True)

        # ---------------- E. idle mode 容错（POST /run 返回 idle 0/0） ----------------
        print("--- E. idle mode 容错：POST /run 返回 idle 0/0 ---", flush=True)
        mock.phase = "idle_ok"
        btn.click()
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                return !!s && s.getAttribute('data-state') === 'idle' && s.hidden === true && !s.textContent.trim(); }""",
            timeout=6000, msg="POST 返回 idle 后状态区回到 idle 并隐藏",
        )
        check(btn.is_enabled(), "idle 容错后主按钮可用")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "idle 容错后主按钮文案恢复")
        check_eq(status.locator('[data-testid="dsh-classify-error"]').count(), 0, "idle 容错不应显示错误块")
        check_eq(mock.status_gets, c_gets, "idle 响应后不应继续轮询")
        print("PASS idle mode 容错：均值的 0/0 idle 响应不进入假运行/假完成/错误态，状态区隐藏、按钮恢复", flush=True)

        # ---------------- F. 重新打开页面恢复运行中任务（GET /status running） ----------------
        print("--- F. 重新打开页面恢复：GET /status running → 轮询完成 ---", flush=True)
        mock.phase = "recover_running"
        mock.recover_gets = 0
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#artistsResults .artist-card", timeout=30000)
        wait_js(
            page,
            "() => !!(window.Subcats && window.Subcats.getState && window.Subcats.getState().loaded === true)",
            timeout=30000, msg="恢复场景刷新后 Subcats 加载",
        )
        page.wait_for_timeout(250)
        ensure_illustrator_panel(page)
        wait_count(page, expected_illus_after_a)
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                const b = document.querySelector('#avDshClassifyBtn');
                return !!s && s.getAttribute('data-state') === 'running' && !!b && b.disabled; }""",
            timeout=5000, msg="刷新后打开插画师面板应恢复 running 状态",
        )
        expect_dsh_count(page, "processed", 2, timeout=5000)
        expect_dsh_count(page, "total", 3)
        check_eq(status.locator('[data-dsh-count="current"]').inner_text().strip(), mock.recover_artist, "恢复运行态当前画师")
        check_eq(btn.inner_text().strip(), "DSH 分类中…", "恢复运行态按钮文案")
        check_eq(mock.recover_gets, 1, "恢复态首个 GET /status 来自 init 恢复调用")
        scroll_to(page, "#artistSubpanel", 92)
        shot(page, "14-desktop-dsh-resumed-running.png")
        expect_status_state(page, "done", timeout=12000)
        wait_js(
            page,
            """() => { const s = document.querySelector('#avDshClassifyStatus');
                const b = document.querySelector('#avDshClassifyBtn');
                return !!s && s.getAttribute('data-state') === 'done' && !!b && !b.disabled && b.textContent.includes('（215）'); }""",
            timeout=12000, msg="恢复任务完成后 done + 按钮可用 + 计数刷新",
        )
        check_eq(status.locator(".dsh-status-text").inner_text().strip(), "分类完成", "恢复后完成主文案")
        expect_dsh_count(page, "processed", 3)
        expect_dsh_count(page, "total", 3)
        check_eq(status.locator('[data-dsh-count="failed"]').inner_text().strip(), "0", "恢复完成 failed=0")
        wait_js(
            page,
            "() => { const t = document.getElementById('toastRoot'); return !!t && !!t.querySelector('.toast-ok') && t.textContent.includes('DSH 自动分类完成'); }",
            timeout=5000, msg="恢复完成 toast",
        )
        rec_gets = mock.status_gets
        page.wait_for_timeout(2100)
        check_eq(mock.status_gets, rec_gets, "恢复任务完成后停止轮询")
        print("PASS 页面恢复：刷新后 GET /status running → 面板显示 2/3 运行态 + 按钮禁用 → 轮询完成 3/3 + toast + 按钮恢复；轮询停止", flush=True)

        # ---------------- G. 重新打开页面 GET /status idle 容错 ----------------
        print("--- G. 重新打开页面 GET /status idle 容错 ---", flush=True)
        mock.phase = "recover_idle"
        mock.recover_gets = 0
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#artistsResults .artist-card", timeout=30000)
        wait_js(
            page,
            "() => !!(window.Subcats && window.Subcats.getState && window.Subcats.getState().loaded === true)",
            timeout=30000, msg="idle 恢复场景加载",
        )
        page.wait_for_timeout(300)
        ensure_illustrator_panel(page)
        wait_count(page, expected_illus_after_a)
        expect_status_state(page, "idle", timeout=5000)
        check_eq(mock.recover_gets, 1, "idle 恢复场景 GET /status 只由 init 调用一次")
        check(not status.is_visible(), "GET idle 后状态区保持隐藏")
        check_eq(status.locator('[data-testid="dsh-classify-error"]').count(), 0, "GET idle 不显示错误")
        check(btn.is_enabled(), "GET idle 后主按钮可用")
        check_eq(btn.inner_text().strip(), f"用 DSH 自动分类未分类画师（{expected_un_after_a}）", "GET idle 后主按钮文案")
        check_eq(miss_btn.inner_text().strip(), f"自动补标次分类（{missing_after}）", "GET idle 后补标按钮仍按 missing=6 显示")
        page.wait_for_timeout(2100)
        check_eq(mock.recover_gets, 1, "GET idle 不应触发轮询")
        print("PASS GET /status idle 容错：刷新后保持 idle 隐藏、无错误/无轮询、按钮与补标计数正常", flush=True)

        # 最终夹具数据核对
        final_cat = fetch_categories(base)
        check_eq(final_cat["unclassified"], expected_un_after_a, "最终 unclassified=215")
        check_eq(final_cat["missing_subtags"], missing_after, "最终 missing_subtags=6")
        check_eq(final_cat["with_subtags"], base_with_subtags + 5, "最终 with_subtags=11")
        check_eq(final_cat["custom_items"], [], "最终 custom_items 为空")
        assert_diag(diag, "dsh")
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 主程序
# ---------------------------------------------------------------------------
def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) != 0


def prepare_fixture():
    check(DEBUG_SRC.is_dir(), f"缺少隔离调试夹具：{DEBUG_SRC}")
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if RUN_DATA.exists():
        shutil.rmtree(RUN_DATA)
    shutil.copytree(DEBUG_SRC, RUN_DATA)
    for p in RUN_DATA.glob("classify_state*"):
        p.unlink()
    print(f"[fixture] 已复制隔离数据 → {RUN_DATA.relative_to(ROOT).as_posix()}（真实 data 未触碰）", flush=True)


def start_server(port):
    check(EDGE_PATH.exists(), f"找不到 Edge 可执行文件 {EDGE_PATH}；可用 SUBCATS_UI_BROWSER 环境变量指定")
    check(port_free(port), f"端口 {port} 已有进程占用，请换 --port 或先停掉旧隔离服务")
    logf = open(RUN_LOG, "w", encoding="utf-8", errors="replace")
    cmd = [
        sys.executable, str(ROOT / "app" / "server.py"),
        "--host", "127.0.0.1", "--port", str(port),
        "--data-dir", str(RUN_DATA),
        "--media-dir", str(ROOT / "data" / "images"),
        "--tools-dir", str(ROOT / "tools"),
        "--no-scheduler",
    ]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=logf, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            logf.flush()
            tail = RUN_LOG.read_text(encoding="utf-8", errors="replace")[-1800:]
            raise RuntimeError(f"隔离服务提前退出 exit={proc.returncode}；日志尾部：\n{tail}")
        try:
            code, payload = call_api(base, "GET", "/api/categories", timeout=3)
            if code == 200 and isinstance(payload, dict) and payload.get("ok"):
                print(f"[server] 隔离服务已启动 {base} (pid={proc.pid})，日志 {RUN_LOG.relative_to(ROOT).as_posix()}", flush=True)
                return proc, logf, base
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"等待隔离服务 {base} 超时；日志尾部：\n{RUN_LOG.read_text(encoding='utf-8', errors='replace')[-1800:]}")


def stop_server(proc, logf):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    if logf is not None:
        try:
            logf.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser(description="隔离副本上的插画师二级分类/DSH UI 行为测试（Playwright + Edge headless）")
    parser.add_argument("--port", type=int, default=8807, help="隔离后端端口（默认 8807）")
    parser.add_argument("--keep-server", action="store_true", help="调试用：结束后保留隔离服务")
    parser.add_argument("--shots-only", action="store_true", help="兼容开关：当前截图与断言同全流程执行，不跳过任何场景")
    parser.add_argument("--server-url", default=None, help="连接已启动的隔离服务；默认拒绝以免写真实 data")
    parser.add_argument("--allow-existing", action="store_true", help="明确允许重置 --server-url 指向的隔离副本夹具数据")
    args = parser.parse_args()

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    SHOTS.mkdir(parents=True, exist_ok=True)
    for old in SHOTS.glob("*.png"):
        old.unlink()

    proc = None
    logf = None
    base = args.server_url.rstrip("/") if args.server_url else None
    diags = {}
    started = time.time()
    try:
        if base:
            if not args.allow_existing:
                raise SystemExit("--server-url 需要同时传 --allow-existing（会重置该隔离副本的夹具 sub_tags）；真实 8788/8787 禁止使用本测试。")
            parsed = urlparse.urlparse(base)
            if parsed.port in (8788, 8787):
                raise SystemExit("拒绝连接真实服务端口 8788/8787；请使用隔离端口（8807/8809 等）。")
            print(f"[server] 使用已启动的隔离服务 {base}（不负责启停）", flush=True)
            call_api(base, "GET", "/api/categories", timeout=5)
        else:
            check((ROOT / "app" / "server.py").is_file(), "找不到 app/server.py")
            prepare_fixture()
            proc, logf, base = start_server(args.port)

        fx0 = seed_baseline(base)
        with sync_playwright() as pw:
            check(EDGE_PATH.exists(), f"找不到 Edge：{EDGE_PATH}")
            browser = pw.chromium.launch(headless=True, executable_path=str(EDGE_PATH), args=["--disable-gpu"])
            try:
                run_desktop(browser, base, fx0, diags)
                fx1 = seed_baseline(base)
                run_mobile(browser, base, fx1, diags)
                fx2 = seed_baseline(base)
                run_dsh(browser, base, fx2, diags)
            finally:
                browser.close()

        print("\n=== 全部场景通过 ===", flush=True)
        print(f"python={sys.executable} edge={EDGE_PATH} base={base} elapsed={time.time() - started:.1f}s", flush=True)
        print("截图：")
        for p in sorted(SHOTS.glob("*.png")):
            print("  " + p.relative_to(ROOT).as_posix())
        return 0
    except AssertionError as exc:
        print(f"\n[FAIL] {exc}", file=sys.stderr, flush=True)
        traceback.print_exc()
        return 1
    except Exception as exc:
        print(f"\n[ERROR] {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        traceback.print_exc()
        return 2
    finally:
        if not args.keep_server:
            stop_server(proc, logf)
        else:
            print(f"[server] --keep-server：保留隔离服务 pid={proc.pid if proc else None}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
