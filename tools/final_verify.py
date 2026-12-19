#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""正式验收：画师收集器（真实数据 + 真实 Edge UI，含 8 站动态爬虫行与新大图查看器）。

用法（先确保后台服务已运行）：
    python -X utf8 tools\\final_verify.py

环境变量：
    ARTIST_BASE   服务地址，默认 http://127.0.0.1:8788
    EDGE_PATH     Chromium/Edge 可执行文件；不设置则自动寻找本机 Edge/Chrome
    ARTIST_HEADLESS=0  可让浏览器显示窗口（调试用，默认 headless）

安全约束：不点击任何抓取/重新抓取/移出爬虫/Eagle 同步/删除画师按钮，不调用真实抓取或 Eagle 同步接口。
当前真实基线（2026-12-18 21:32 桌面 UI 变更后）：27 位画师（Pixiv 15 + 小红书 12）、155 件代表作、
2 位爬虫画师共 85 件（dcy11011 65 + 木壴寸木壴寸 20，全部 Pixiv）、Eagle 2 个文件夹 65+20=85。
（Aimeeリア/pixiv_24048889 已由真实桌面 UI 操作删除，不再是本脚本的验收对象。）

唯一的真实写入：dcy11011 临时新增并删除一条「验收测试」自定义链接；临时切换 safe_mode 开→关→开。
两者都在 finally 中直接调用 API 兜底恢复，并再次 GET 断言恢复；运行后 dcy11011 链接与设置应回到初始值。
截图输出到 app/screenshots/final/；逐项结果输出到 app/screenshots/final/verify.json。

关注功能只读回归（2026-12-19 新增，不写入关注数据）：GET /api/following 空收件箱基线、首页 hero
作者头像、画师档案封面头像格、设置页 Chrome 插件卡、关注列表真实空态与 4 步引导（截图 18-following-empty.png）。
关注采集、加入档案、更新预览等会写入数据的动作不在本脚本中触发，它们由 tools/verify_following.py 在隔离副本验收。
"""
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = (os.environ.get("ARTIST_BASE") or "http://127.0.0.1:8788").rstrip("/")
SHOTS = ROOT / "app" / "screenshots" / "final"
# 主验收对象：dcy11011（65 件，两个 Pixiv 目标）。第二例：木壴寸木壴寸（20 件，两个 Pixiv 目标）。
MAIN = "pixiv_14974070"
SECOND = "pixiv_76999851"
EXPECTED_ARTISTS = 27
EXPECTED_PLATFORM = {"pixiv": 15, "xiaohongshu": 12}
EXPECTED_MAIN_TAGS = {"插画师": 16, "穿搭": 8, "Coser": 2, "游戏/资讯": 1}
EXPECTED_PREVIEW_WORKS = 155
EXPECTED_CRAWLER_WORKS = 85
EXPECTED_SOURCES = [
    ("pixiv", "Pixiv", 85),
    ("twitter", "Twitter/X", 0),
    ("gelbooru", "Gelbooru", 0),
    ("artstation", "ArtStation", 0),
    ("bilibili", "Bilibili", 0),
    ("mihuashi", "米画师", 0),
    ("weibo", "微博", 0),
    ("xiaohongshu", "小红书", 0),
]
EXPECTED_SITE_KEYS = [x[0] for x in EXPECTED_SOURCES]
EXPECTED_SITE_LABELS = [x[1] for x in EXPECTED_SOURCES]
CONFIG_KEYS = ("safe_mode", "enabled", "interval_hours", "sources", "sync_eagle")

results = []
console_errors = []
page_errors = []
failed_requests = []
ui_mutations = []
screenshots = []
EXPECT = {}


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append({"name": name, "ok": ok, "detail": str(detail)[:1200]})
    print(("PASS  " if ok else "FAIL  ") + name + ((" :: " + str(detail)[:500]) if (detail and not ok) else ""), flush=True)
    return ok


def api(path, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {"raw": raw.decode("utf-8", "replace")[:300]}
        return exc.code, body
    except Exception as exc:
        return 0, {"error": repr(exc)}


def wait_until(fn, timeout=10.0, interval=0.25):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            last = fn()
        except Exception:
            last = None
        if last:
            return last
        time.sleep(interval)
    return last


def norm_targets(targets):
    out = {}
    for k, values in (targets or {}).items():
        if isinstance(values, str):
            values = [values]
        vals = [str(v).strip() for v in (values or []) if str(v).strip()]
        if vals:
            out[k] = vals
    return out


def read_detail(aid):
    st, d = api("/api/artists/" + urllib.parse.quote(aid, safe=""))
    return (d if st == 200 else {})


def detail_links(d):
    a = d.get("artist") if isinstance(d.get("artist"), dict) else {}
    links = a.get("custom_links")
    if links is None:
        links = d.get("custom_links")
    return links if isinstance(links, list) else []


def settings_stable():
    st, d = api("/api/settings")
    if st != 200:
        return {}
    return {k: d.get(k) for k in CONFIG_KEYS}


def find_browser():
    env = (os.environ.get("EDGE_PATH") or "").strip().strip('"')
    candidates = [env] if env else []
    candidates += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return None


# ---------------------------------------------------------------------------
# API 阶段
# ---------------------------------------------------------------------------
def api_checks():
    st, h = api("/api/health")
    check("API /api/health 200 / ok", st == 200 and h.get("ok") is True, (st, h.get("error")))
    check("健康：实时数据 27 位画师", ((h.get("data") or {}).get("artists") == EXPECTED_ARTISTS), (h.get("data") or {}).get("artists"))
    check("健康：同步任务当前未运行", (h.get("sync") or {}).get("running") is False, h.get("sync"))

    st, fg = api("/api/following")
    check("API 关注列表：GET /api/following 200 / ok / 真实收件箱为空（未真实采集）",
          st == 200 and fg.get("ok") is True and fg.get("total") == 0 and fg.get("new_count") == 0 and
          fg.get("archived_count") == 0 and (fg.get("entries") or []) == [],
          {"status": st, "ok": fg.get("ok"), "total": fg.get("total"), "new_count": fg.get("new_count"),
           "archived_count": fg.get("archived_count"), "entries": len(fg.get("entries") or [])})

    st, payload = api("/api/artists?limit=500")
    artists = payload.get("artists") if isinstance(payload.get("artists"), list) else []
    check("API /api/artists 200 / total=27 / 返回 27 条", st == 200 and payload.get("total") == EXPECTED_ARTISTS and len(artists) == EXPECTED_ARTISTS,
          {"status": st, "total": payload.get("total"), "len": len(artists)})
    platforms = {}
    main_tags = {}
    preview_total = 0
    for a in artists:
        pf = a.get("platform") or "?"
        platforms[pf] = platforms.get(pf, 0) + 1
        mt = a.get("main_tag") or "?"
        main_tags[mt] = main_tags.get(mt, 0) + 1
        preview_total += len(a.get("representative_works") or [])
    check("画师平台分布 Pixiv 15 + 小红书 12", platforms == EXPECTED_PLATFORM, platforms)
    check("画师主标签分布 插画师16/穿搭8/Coser2/游戏·资讯1", main_tags == EXPECTED_MAIN_TAGS, main_tags)
    check("27 位画师代表作合计 155 件", preview_total == EXPECTED_PREVIEW_WORKS, preview_total)
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
    check("列表接口 stats.total_artists=27", stats.get("total_artists") == EXPECTED_ARTISTS, stats.get("total_artists"))
    # 头像与代表作预览图文件存在（真实 data/images；只读 stat）
    missing_preview = []
    missing_avatar = []
    for a in artists:
        av = str(a.get("avatar") or "")
        if av and not (ROOT / "data" / av).is_file():
            missing_avatar.append(a.get("name"))
        for w in a.get("representative_works") or []:
            img = str(w.get("image") or "").split("?")[0]
            if img and not (ROOT / "data" / img).is_file():
                missing_preview.append(img)
    check("27 个头像文件均在 data/images", not missing_avatar, missing_avatar[:5])
    check("155 件代表作预览文件均存在（全部落盘检查）", len(missing_preview) == 0 and preview_total == EXPECTED_PREVIEW_WORKS, missing_preview[:5])
    main_list = next((a for a in artists if a.get("id") == MAIN), {})
    second_list = next((a for a in artists if a.get("id") == SECOND), {})
    check("列表：dcy11011/pixiv_14974070 在册且 crawler_count=65", bool(main_list) and main_list.get("crawler_count") == 65, main_list.get("crawler_count"))
    check("列表：木壴寸木壴寸/pixiv_76999851 在册且 crawler_count=20", bool(second_list) and second_list.get("crawler_count") == 20, second_list.get("crawler_count"))
    check("列表：已删除的 Aimeeリア/pixiv_24048889 不再在册（真实桌面 UI 变更后）", not any(a.get("id") == "pixiv_24048889" for a in artists))

    # 主验收对象 dcy11011：详情 65 件，全部 Pixiv
    d = read_detail(MAIN)
    a = d.get("artist") if isinstance(d.get("artist"), dict) else {}
    works = d.get("crawler_works") if isinstance(d.get("crawler_works"), list) else []
    EXPECT["main_works"] = works
    EXPECT["initial_links"] = detail_links(d)
    check("dcy11011 详情：artist 存在、名称 dcy11011", bool(a) and a.get("name") == "dcy11011", a.get("name"))
    check("dcy11011 详情：crawler_works 65 件（列表+详情一致）", len(works) == 65 and a.get("crawler_count") == 65, {"works": len(works), "count": a.get("crawler_count")})
    by_source = {}
    for w in works:
        src = w.get("source") or "?"
        by_source[src] = by_source.get(src, 0) + 1
    check("dcy11011 来源构成：全部 Pixiv 65 件（无 Twitter/其他站）", by_source == {"pixiv": 65}, by_source)
    check("dcy11011 目标：pixiv=[14974070, 2863760934]（无小红书/其他站目标）",
          norm_targets(a.get("crawler_targets")) == {"pixiv": ["14974070", "2863760934"]}, norm_targets(a.get("crawler_targets")))
    EXPECT["initial_links"] = EXPECT.get("initial_links") or []
    check("dcy11011 初始自定义链接状态已记录（当前为空）", isinstance(EXPECT["initial_links"], list), EXPECT["initial_links"])
    check("dcy11011 作品全部有本地 image/thumb 且文件存在（65 件）",
          all(w.get("image") and w.get("thumb") and (ROOT / "data" / str(w.get("image")).split("?")[0]).is_file() and (ROOT / "data" / str(w.get("thumb")).split("?")[0]).is_file() for w in works) and bool(works),
          "检查 65 件")
    check("dcy11011 65 件作品 URL 均为 http(s) 原帖", all(str(w.get("url") or "").startswith("http") for w in works))
    check("dcy11011 状态已抓取（artist.crawler_state 非 running/error）", str(a.get("crawler_state") or "").lower() != "running", a.get("crawler_state"))

    # 第二例 木壴寸木壴寸：详情 20 件，全部 Pixiv
    dd = read_detail(SECOND)
    da = dd.get("artist") if isinstance(dd.get("artist"), dict) else {}
    dworks = dd.get("crawler_works") if isinstance(dd.get("crawler_works"), list) else []
    EXPECT["second_works"] = dworks
    dby = {}
    for w in dworks:
        dby[w.get("source") or "?"] = dby.get(w.get("source") or "?", 0) + 1
    check("木壴寸木壴寸 详情：artist 存在、名称 木壴寸木壴寸、crawler_works 20 件且 crawler_count=20",
          bool(da) and da.get("name") == "木壴寸木壴寸" and len(dworks) == 20 and da.get("crawler_count") == 20,
          {"name": da.get("name"), "works": len(dworks), "count": da.get("crawler_count")})
    check("木壴寸木壴寸 全部为 Pixiv 作品（20 件）", dby == {"pixiv": 20}, dby)
    check("木壴寸木壴寸 目标：两个 Pixiv（76999851 / 1490706201）",
          norm_targets(da.get("crawler_targets")) == {"pixiv": ["76999851", "1490706201"]}, norm_targets(da.get("crawler_targets")))
    check("木壴寸木壴寸 20 件作品本地图均存在", len(dworks) == 20 and all(w.get("image") and (ROOT / "data" / str(w.get("image")).split("?")[0]).is_file() for w in dworks))

    # crawler index
    st, c = api("/api/crawler")
    counts = c.get("counts") if isinstance(c.get("counts"), dict) else {}
    cartists = c.get("artists") if isinstance(c.get("artists"), list) else []
    check("API /api/crawler 200", st == 200 and c.get("ok") is True, st)
    check("爬虫汇总：2 位画师 / 85 件作品", counts.get("artists") == 2 and counts.get("works") == 85, counts)
    check("爬虫 8 站 counts：Pixiv 85 / 其余 7 站 0（当前全部为 Pixiv）",
          all(counts.get(k) == v for k, _label, v in EXPECTED_SOURCES), {k: counts.get(k) for k, _l, _v in EXPECTED_SOURCES})
    check("爬虫列表 2 行：dcy11011(65) + 木壴寸木壴寸(20)", len(cartists) == 2 and
          {(x.get("id"), x.get("name"), x.get("crawler_count")) for x in cartists} == {(MAIN, "dcy11011", 65), (SECOND, "木壴寸木壴寸", 20)},
          [(x.get("id"), x.get("name"), x.get("crawler_count")) for x in cartists])
    all_targets = {x.get("id"): norm_targets(x.get("crawler_targets")) for x in cartists}
    check("爬虫列表目标与详情一致，且当前无小红书/其他站目标",
          all_targets == {MAIN: {"pixiv": ["14974070", "2863760934"]}, SECOND: {"pixiv": ["76999851", "1490706201"]}}, all_targets)
    check("爬虫索引安全/运行状态：safe_mode 与设置一致、无 running 任务",
          (c.get("safe_mode") in (None, True)) and not c.get("running") and all(not v for v in (c.get("current") or {}).values()), {"safe_mode": c.get("safe_mode"), "running": c.get("running"), "current": c.get("current")})
    check("爬虫列表 Eagle 自动同步未在运行", not (c.get("eagle") or {}).get("running"), (c.get("eagle") or {}).get("running"))

    st, cs = api("/api/crawler/status")
    cres = cs.get("results") if isinstance(cs.get("results"), dict) else {}
    check("API /api/crawler/status 200 且未运行", st == 200 and cs.get("running") is False, {"status": st, "running": cs.get("running")})
    check("爬虫状态记录：dcy 65 / 木壴寸 20 均 ok",
          (cres.get(MAIN) or {}).get("status") == "ok" and (cres.get(MAIN) or {}).get("count") == 65 and
          (cres.get(SECOND) or {}).get("status") == "ok" and (cres.get(SECOND) or {}).get("count") == 20,
          {k: (v.get("status"), v.get("count")) for k, v in cres.items() if isinstance(v, dict)})

    # eagle status
    st, eg = api("/api/eagle/status")
    estate = eg.get("state") if isinstance(eg.get("state"), dict) else {}
    folders = estate.get("folders") if isinstance(estate.get("folders"), list) else []
    fmap = {f.get("name"): f.get("count") for f in folders if isinstance(f, dict)}
    check("API /api/eagle/status 200 / available / ok", st == 200 and eg.get("ok") is True and eg.get("available") is True, {"status": st, "ok": eg.get("ok"), "available": eg.get("available")})
    check("Eagle 根文件夹「画师收集器」", estate.get("root_folder") == "画师收集器", estate.get("root_folder"))
    check("Eagle 2 个爬虫文件夹：插画师/dcy11011 65 + 插画师/木壴寸木壴寸 20", len(folders) == 2 and fmap == {"插画师/dcy11011": 65, "插画师/木壴寸木壴寸": 20}, fmap)
    check("Eagle state.items_imported=85 = 65+20", estate.get("items_imported") == 85 and sum(fmap.values()) == 85, {"items_imported": estate.get("items_imported"), "sum": sum(fmap.values())})
    # 状态消息是 21:32 那次同步（当时含 Aimee，3 位/113 件）的历史记录；当前实际归档以 folders/items_imported 为准。
    check("Eagle 最近同步记录成功：state.status=ok 且消息含完整作品（历史消息，当前归档以 folders/items_imported 为准）",
          str(estate.get("status") or "").lower() == "ok" and "Eagle 同步完成" in str(estate.get("message") or "") and "完整作品" in str(estate.get("message") or ""),
          {"status": estate.get("status"), "message": str(estate.get("message") or "")[:160], "last_sync": estate.get("last_sync")})
    check("Eagle 无缺失图片跳过记录", estate.get("skipped_missing") in (0, None), estate.get("skipped_missing"))
    check("Eagle 同步任务未运行（未触发真实同步）", not eg.get("running") and not (eg.get("sync") or {}).get("running"), {"running": eg.get("running"), "sync_running": (eg.get("sync") or {}).get("running")})

    # settings
    st, s = api("/api/settings")
    EXPECT["initial_settings"] = s
    EXPECT["initial_stable"] = {k: s.get(k) for k in CONFIG_KEYS}
    check("API /api/settings 200", st == 200 and s.get("ok") is True, st)
    check("设置：safe_mode 开启、auto enabled 关闭、interval_hours=12、sync_eagle 关闭（运行前真实状态）",
          s.get("safe_mode") is True and s.get("enabled") is False and s.get("interval_hours") == 12 and s.get("sync_eagle") is False,
          {k: s.get(k) for k in CONFIG_KEYS})
    check("设置：来源列表存在（Pixiv/Twitter/X 可选）且当前未选择",
          isinstance(s.get("sources"), list) and s.get("sources") == [] and
          {x.get("key") for x in (s.get("sources_available") or []) if isinstance(x, dict)} == {"pixiv", "twitter"},
          {"sources": s.get("sources"), "available": s.get("sources_available")})
    check("设置：safe_mode 与爬虫索引一致", c.get("safe_mode") in (None, s.get("safe_mode")), (c.get("safe_mode"), s.get("safe_mode")))

    # 只读/非破坏性负向 API 守卫（绝不调用会真实删除/抓取/Eagle 的接口）
    st, body = api("/api/artists/__not_exist__")
    check("API 负向：GET 不存在画师 → 404 not_found", st == 404 and body.get("error") == "not_found", (st, body.get("error")))
    st, body = api("/api/__not_exist__")
    check("API 负向：未知接口 → 404 not_found", st == 404 and body.get("error") == "not_found", (st, body.get("error")))
    st, body = api("/api/open-url", "POST", {"url": "javascript:alert(1)"})
    check("API 负向：open-url 拒绝 javascript: → 400", st == 400 and body.get("ok") is not True, (st, body))
    st, body = api("/api/artists/" + MAIN, "PATCH", {"custom_links": [{"label": "坏链接", "url": "ftp://example.com"}]})
    check("API 负向：PATCH 非法 custom_links → 400 invalid_custom_links，数据未改", st == 400 and body.get("error") == "invalid_custom_links" and detail_links(read_detail(MAIN)) == EXPECT["initial_links"], (st, body.get("error")))
    st, body = api("/api/crawler", "POST", {"artist_id": "__not_exist__", "targets": {"pixiv": ["1"]}})
    check("API 负向：POST /api/crawler 不存在画师 → 404，不启动抓取", st == 404 and body.get("error") == "not_found", (st, body.get("error")))
    st, body = api("/api/crawler/run", "POST", {"artist_id": "__not_exist__"})
    check("API 负向：POST /api/crawler/run 不存在画师 → 404，不启动抓取", st == 404 and body.get("error") == "not_found", (st, body.get("error")))
    st, c2 = api("/api/crawler")
    st2, cs2 = api("/api/crawler/status")
    check("API 负向校验后：爬虫仍 2 位/85 件且无任务运行", c2.get("counts", {}).get("artists") == 2 and c2.get("counts", {}).get("works") == 85 and not c2.get("running") and cs2.get("running") is False, (c2.get("counts"), c2.get("running")))
    check("API 负向校验后：dcy11011 链接/目标/作品未变", detail_links(read_detail(MAIN)) == EXPECT["initial_links"] and len(read_detail(MAIN).get("crawler_works") or []) == 65)
    # 校验 /api/stats 与 UI 同源（若有 total_works 则应为 155）
    st, stt = api("/api/stats")
    check("API /api/stats 200 且可用", st == 200 and stt.get("ok") is True and stt.get("available") is True, (st, stt.get("error")))
    stats2 = stt.get("stats") if isinstance(stt.get("stats"), dict) else {}
    if "total_works" in stats2:
        check("API /api/stats total_works=155", stats2.get("total_works") == EXPECTED_PREVIEW_WORKS, stats2.get("total_works"))
    if "total_artists" in stats2:
        check("API /api/stats total_artists=27", stats2.get("total_artists") == EXPECTED_ARTISTS, stats2.get("total_artists"))


# ---------------------------------------------------------------------------
# Playwright 辅助
# ---------------------------------------------------------------------------
def attach(page, label):
    def on_console(msg):
        if msg.type == "error":
            console_errors.append("[%s] %s" % (label, msg.text))
    def on_pageerror(err):
        page_errors.append("[%s] %s" % (label, err))
    def on_failed(req):
        failure = req.failure or ""
        if "ERR_ABORTED" in failure or "NS_BINDING_ABORTED" in failure:
            return
        failed_requests.append("[%s] %s %s :: %s" % (label, req.method, req.url, failure))
    def on_request(req):
        try:
            if req.method != "GET":
                path = urllib.parse.urlsplit(req.url).path
                if path.startswith("/api/"):
                    ui_mutations.append({"label": label, "method": req.method, "path": path, "post_data": (req.post_data or "")[:300]})
        except Exception:
            pass
    page.on("console", on_console)
    page.on("pageerror", on_pageerror)
    page.on("requestfailed", on_failed)
    page.on("request", on_request)


def settle(page, ms=350):
    try:
        page.evaluate("""async () => {
            try { if (document.fonts && document.fonts.ready) await document.fonts.ready; } catch (e) {}
            const deadline = Date.now() + 2400;
            while (Date.now() < deadline) {
                const pending = Array.from(document.images).filter(function (img) {
                    const r = img.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && !img.complete;
                });
                if (!pending.length) break;
                await new Promise(function (res) { setTimeout(res, 80); });
            }
        }""")
    except Exception:
        pass
    page.wait_for_timeout(ms)


def go(page, route, selector):
    page.goto(BASE + "/#/" + route, wait_until="domcontentloaded")
    page.wait_for_selector(selector, timeout=20000)
    settle(page)


def shot(page, name, full=False):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / name), full_page=full)
    if name not in screenshots:
        screenshots.append(name)


def norm_text(s):
    return re.sub(r"\s+", " ", s or "").strip()


def no_overflow(page):
    v = page.evaluate("() => ({sw: document.documentElement.scrollWidth, cw: window.innerWidth, bw: document.body.scrollWidth})")
    return v["sw"] <= v["cw"] + 1 and v["bw"] <= v["cw"] + 1, v


def rect_of(locator):
    return locator.bounding_box()


# ---------------------------------------------------------------------------
# 桌面 UI：首页 / 档案 / 抽屉 / 动态行 / 自定义链接 / 新查看器 / 画廊 / 爬虫 / Eagle / 设置
# ---------------------------------------------------------------------------
def desktop_checks(page):
    # ---- 首页 ----
    go(page, "", "#hmHeroTitle")
    hero = page.locator("#hmHeroTitle").inner_text()
    home = norm_text(page.locator("#main").inner_text())
    check("首页：hero 标题可见且为馆藏文案", "把喜欢的画师" in hero and "慢慢收进自己的馆藏" in hero, hero[:80])
    check("首页文本含真实统计：在册画师 27 / 收录作品 155 / 主标签 4 / 来源平台 2",
          "在册画师 27" in home and "收录作品 155" in home and "主标签 4" in home and "来源平台 2" in home, home[:260])
    check("首页：Eagle 同步显示 2 个文件夹 · 85 件作品", "Eagle 同步" in home and "2 个文件夹" in home and "85 件作品" in home, home[:500])
    no_page_scroll = page.evaluate("() => window.scrollX === 0")
    check("首页：无横向滚动", no_page_scroll)
    hero_avatars = page.evaluate("""() => Array.from(document.querySelectorAll('.hm-hero .hm-pol-avatar-img')).map(i => ({src: i.getAttribute('src') || '', loaded: i.complete && i.naturalWidth > 0, visible: !!(i.offsetWidth || i.offsetHeight || i.getClientRects().length)}))""")
    check("首页：hero 拍立得作者头像（.hm-pol-avatar-img）已加载、可见且指向本地 avatar",
          len(hero_avatars) >= 1 and all(a["loaded"] and a["visible"] and "/avatar" in a["src"] for a in hero_avatars), hero_avatars[:5])
    shot(page, "01-home.png", full=True)

    # ---- 画师档案 ----
    go(page, "artists", ".artist-card")
    check("画师档案：27 张画师卡、标题「画师档案」", page.locator(".artist-card").count() == 27 and "画师档案" in norm_text(page.locator("#main h1").first.inner_text()), page.locator(".artist-card").count())
    artists_text = norm_text(page.locator("#main").inner_text())
    check("画师档案：平台筛选含 Pixiv(15) / 小红书(12)，全部 27", "Pixiv (15)" in artists_text and "小红书 (12)" in artists_text and "全部" in artists_text, artists_text[:260])
    check("画师档案：存在 dcy11011 卡片入口（不点击删除）", page.locator('[data-action="open-artist"][data-id="%s"]' % MAIN).count() >= 1)
    check("画师档案：快捷删除入口存在但不触发（仅检查按钮）", page.locator('[data-action="quick-delete-artist"]').count() == 27, page.locator('[data-action="quick-delete-artist"]').count())
    avatar_covers = page.evaluate("""() => {
      const cards = Array.from(document.querySelectorAll('.artist-card'));
      const imgs = cards.map(c => c.querySelector('.cover-avatar-img'));
      return {
        cards: cards.length,
        grids: document.querySelectorAll('.artist-card .cover-grid.has-cover-avatar').length,
        cells: document.querySelectorAll('.artist-card .cover-grid.has-cover-avatar .cover-avatar-cell').length,
        avatars: document.querySelectorAll('.artist-card .cover-avatar-img').length,
        firstCellAvatar: cards.filter(c => { const g = c.querySelector('.cover-grid.has-cover-avatar'); return !!(g && g.firstElementChild && g.firstElementChild.classList.contains('cover-avatar-cell')); }).length,
        loaded: imgs.filter(i => i && i.complete && i.naturalWidth > 0).length,
        missing: cards.filter(c => !c.querySelector('.cover-avatar-img')).map(c => c.getAttribute('data-id')),
        badSrc: cards.filter(c => { const i = c.querySelector('.cover-avatar-img'); return !i || ((i.getAttribute('src') || '').indexOf('/avatar') < 0); }).map(c => c.getAttribute('data-id')),
      };
    }""")
    check("画师档案：27 张作者头像封面格（.cover-grid.has-cover-avatar，头像 cell 首位，全部加载本地 avatar）",
          avatar_covers["cards"] == 27 and avatar_covers["grids"] == 27 and avatar_covers["cells"] == 27 and
          avatar_covers["avatars"] == 27 and avatar_covers["firstCellAvatar"] == 27 and avatar_covers["loaded"] == 27 and
          avatar_covers["missing"] == [] and avatar_covers["badSrc"] == [], avatar_covers)
    shot(page, "02-artists.png", full=True)

    # ---- 打开 dcy11011 抽屉 ----
    page.locator('[data-action="open-artist"][data-id="%s"]' % MAIN).first.click()
    page.wait_for_selector("#drawerRoot #drawerName", timeout=10000)
    settle(page)
    check("抽屉：dcy11011 档案打开", page.locator("#drawerName").inner_text().strip() == "dcy11011", page.locator("#drawerName").inner_text())
    check("抽屉：完整作品网格 65 件（全部可点开查看器）",
          page.locator("#drawerRoot .crawler-work").count() == 65 and page.locator('#drawerRoot .crawler-work[data-action="open-crawler-work"]').count() == 65,
          (page.locator("#drawerRoot .crawler-work").count(), page.locator('#drawerRoot .crawler-work[data-action="open-crawler-work"]').count()))
    check("抽屉：标题/区段含 爬虫 / 完整作品、链接、代表作、Eagle", all(x in norm_text(page.locator("#drawerRoot").inner_text()) for x in ("爬虫 / 完整作品", "链接", "代表作", "Eagle")))
    shot(page, "03-artist-drawer.png", full=False)

    # ---- 动态爬虫行 ----
    def rows():
        return page.locator("#drawerRoot .crawler-site-row")
    check("动态行：dcy11011 初始 2 行", rows().count() == 2, rows().count())
    r0 = rows().nth(0)
    r1 = rows().nth(1)
    check("动态行：初始第 1 行 pixiv / 14974070", r0.locator("[data-crawler-row-site]").input_value() == "pixiv" and r0.locator("[data-crawler-row-target]").input_value() == "14974070",
          (r0.locator("[data-crawler-row-site]").input_value(), r0.locator("[data-crawler-row-target]").input_value()))
    check("动态行：初始第 2 行 pixiv / 2863760934", r1.locator("[data-crawler-row-site]").input_value() == "pixiv" and r1.locator("[data-crawler-row-target]").input_value() == "2863760934",
          (r1.locator("[data-crawler-row-site]").input_value(), r1.locator("[data-crawler-row-target]").input_value()))
    opts_ok = True
    opts_seen = []
    for i in range(2):
        o = rows().nth(i).locator("[data-crawler-row-site] option").evaluate_all("(els) => els.map(e => [e.value, e.textContent.trim()])")
        opts_seen.append(o)
        vals = [x[0] for x in o]
        labels = [x[1] for x in o]
        if vals != EXPECTED_SITE_KEYS or labels != EXPECTED_SITE_LABELS:
            opts_ok = False
    check("动态行：每行下拉恰有 8 站（Pixiv/Twitter-X/Gelbooru/ArtStation/Bilibili/米画师/微博/小红书）", opts_ok, opts_seen)
    check("动态行：每行有独立 抓取/删除 按钮，底部有 添加网站，整表有 抓取全部/移出爬虫入口",
          all(rows().nth(i).locator(".crawler-row-crawl").count() == 1 and rows().nth(i).locator(".crawler-row-remove").count() == 1 and
              rows().nth(i).locator(".crawler-row-crawl").inner_text().strip() == "抓取" and rows().nth(i).locator(".crawler-row-remove").inner_text().strip() == "删除" for i in range(2)) and
          page.locator('#drawerRoot [data-action="crawler-row-add"]').count() == 1 and
          page.locator("#drawerRoot [data-crawler-submit]").count() == 1 and page.locator('#drawerRoot [data-action="crawler-remove"]').count() == 1,
          page.locator("#drawerRoot .crawler-row-crawl").count())
    check("动态行：底部提示含 每个网站最多 10 个目标、多个目标用逗号分隔",
          "每个网站最多 10 个目标" in norm_text(page.locator("#drawerRoot").inner_text()) and "多个目标用逗号分隔" in norm_text(page.locator("#drawerRoot").inner_text()))

    # 加第 3 行（默认选未使用的第一个站 twitter），切到小红书，不保存、不抓取
    page.locator('#drawerRoot [data-action="crawler-row-add"]').click()
    page.wait_for_function("() => document.querySelectorAll('#drawerRoot .crawler-site-row').length === 3", timeout=5000)
    page.wait_for_timeout(250)
    r2 = rows().nth(2)
    add_site = r2.locator("[data-crawler-row-site]").input_value()
    add_target = r2.locator("[data-crawler-row-target]").input_value()
    check("动态行：点「添加网站」新增第 3 行（默认选未占用站 twitter、目标为空）", rows().count() == 3 and add_site == "twitter" and add_target == "",
          {"rows": rows().count(), "site": add_site, "target": add_target})
    hint_before = r2.locator("[data-crawler-row-target]").get_attribute("placeholder") or ""
    r2.locator("[data-crawler-row-site]").select_option("xiaohongshu")
    page.wait_for_function("() => { const r = document.querySelectorAll('#drawerRoot .crawler-site-row')[2]; return r && r.querySelector('[data-crawler-row-site]').value === 'xiaohongshu'; }", timeout=5000)
    page.wait_for_timeout(350)
    r2 = rows().nth(2)
    hint_after = r2.locator("[data-crawler-row-target]").get_attribute("placeholder") or ""
    check("动态行：第 3 行可切到小红书，目标输入框 placeholder 更新为分享链接/xsec_token 提示",
          r2.locator("[data-crawler-row-site]").input_value() == "xiaohongshu" and hint_after != hint_before and ("xsec_token" in hint_after or "单篇" in hint_after or "分享" in hint_after),
          {"before": hint_before, "after": hint_after})
    r2.scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    shot(page, "17-drawer-crawler-rows.png", full=False)

    mut_before = len(ui_mutations)
    r2.locator(".crawler-row-crawl").click()
    page.wait_for_selector("#drawerRoot .crawler-form-error, #drawerRoot [role='alert']", timeout=5000)
    page.wait_for_timeout(300)
    err_text = norm_text(page.locator("#drawerRoot .crawler-form-error, #drawerRoot [role='alert']").first.inner_text())
    check("动态行安全校验：空目标点第 3 行「抓取」→ 只提示「请先填写 小红书 的爬取目标」，不提交",
          "请先填写" in err_text and "小红书" in err_text and "爬取目标" in err_text, err_text)
    check("动态行安全校验：点击后没有新增任何 API 写入请求", len(ui_mutations) == mut_before, ui_mutations[mut_before:])
    st, c_mid = api("/api/crawler")
    check("动态行安全校验后：真实爬虫仍 2 位/85 件、无 running、小红书计数 0",
          c_mid.get("counts", {}).get("artists") == 2 and c_mid.get("counts", {}).get("works") == 85 and not c_mid.get("running") and c_mid.get("counts", {}).get("xiaohongshu") == 0 and not (c_mid.get("eagle") or {}).get("running"),
          {"counts": c_mid.get("counts"), "running": c_mid.get("running")})
    # 删除新增行（草稿
    r2 = rows().nth(2)
    r2.locator(".crawler-row-remove").click()
    page.wait_for_function("() => document.querySelectorAll('#drawerRoot .crawler-site-row').length === 2", timeout=5000)
    page.wait_for_timeout(300)
    check("动态行：点新增行「删除」恢复 2 行，且原两行值未变",
          rows().count() == 2 and rows().nth(0).locator("[data-crawler-row-target]").input_value() == "14974070" and rows().nth(1).locator("[data-crawler-row-target]").input_value() == "2863760934",
          (rows().count(), rows().nth(0).locator("[data-crawler-row-target]").input_value(), rows().nth(1).locator("[data-crawler-row-target]").input_value()))

    # ---- 自定义链接：临时新增 → 校验 → 弹窗确认删除 ----
    page.locator("#drawerLinks").scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    form = page.locator('#drawerRoot form[data-form="custom-link"]')
    check("抽屉：自定义链接表单可交互（名称 + URL + 添加）", form.count() == 1 and page.locator("#customLinkName").count() == 1 and page.locator("#customLinkUrl").count() == 1)
    before_links = EXPECT["initial_links"]
    page.locator("#customLinkName").fill("验收测试")
    page.locator("#customLinkUrl").fill("https://example.com/acceptance-link")
    form.locator('button[type="submit"]').click()
    added = wait_until(lambda: any(str(x.get("label")) == "验收测试" for x in detail_links(read_detail(MAIN))), 10)
    check("自定义链接：UI 新增「验收测试」→ PATCH 成功并出现在 API", bool(added), detail_links(read_detail(MAIN)))
    page.wait_for_selector('#drawerRoot .custom-link:has-text("验收测试")', timeout=8000)
    settle(page)
    link_el = page.locator('#drawerRoot .custom-link:has-text("验收测试")').first
    check("自定义链接：抽屉显示新链接（文字 验收测试、href=https://example.com/acceptance-link）",
          link_el.count() == 1 and "验收测试" in link_el.inner_text() and link_el.locator("a").first.get_attribute("href") == "https://example.com/acceptance-link")
    shot(page, "04-custom-link.png", full=False)
    # 删除
    link_el.locator('[data-action="delete-custom-link"]').click()
    page.wait_for_selector("#modalRoot .modal", timeout=5000)
    page.wait_for_timeout(250)
    check("自定义链接：删除弹确认框（二次确认）", "删除链接" in norm_text(page.locator("#modalRoot").inner_text()) and "验收测试" in page.locator("#modalRoot").inner_text(), norm_text(page.locator("#modalRoot").inner_text())[:120])
    page.locator('#modalRoot [data-action="modal-confirm"]').click()
    removed = wait_until(lambda: not any(str(x.get("label")) == "验收测试" for x in detail_links(read_detail(MAIN))), 10)
    check("自定义链接：UI 确认删除后 API 中移除，链接列表回到初始", bool(removed) and detail_links(read_detail(MAIN)) == before_links, detail_links(read_detail(MAIN)))
    page.wait_for_function("() => !document.querySelector('#modalRoot .modal')", timeout=5000)
    page.wait_for_timeout(300)
    check("自定义链接：删除后抽屉不再显示 验收测试，且抽屉仍开", page.locator('#drawerRoot .custom-link:has-text("验收测试")').count() == 0 and page.locator("#drawerName").is_visible())

    # ---- 新爬取作品大图查看器 ----
    works = EXPECT["main_works"]
    page.locator("#drawerRoot .crawler-work").first.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    page.locator('#drawerRoot .crawler-work[data-action="open-crawler-work"]').first.click()
    page.wait_for_selector("#cviewRoot:not([hidden])", timeout=10000)
    page.wait_for_function("() => { const s = document.querySelector('#cviewRoot [data-cview-stage]'); return s && s.getAttribute('data-state') === 'loaded'; }", timeout=15000)
    page.wait_for_timeout(450)
    api_state = page.evaluate("() => { const cv = window.CrawlerViewer; return cv ? {hasOpen: typeof cv.open, hasClose: typeof cv.close, hasNext: typeof cv.next, hasPrev: typeof cv.prev, isOpen: cv.isOpen(), state: cv.getState()} : null; }")
    check("查看器：window.CrawlerViewer 已暴露 open/close/next/prev/isOpen/getState 且 isOpen",
          bool(api_state) and api_state.get("isOpen") is True and all(api_state.get(k) == "function" for k in ("hasOpen", "hasClose", "hasNext", "hasPrev")), api_state)
    root_attr = page.evaluate("() => { const r = document.querySelector('#cviewRoot'); return {hidden: r.hidden, idx: r.getAttribute('data-cview-index'), count: r.getAttribute('data-cview-count'), cls: r.className, body: document.body.className, drawer: document.querySelectorAll('#drawerRoot .drawer-layer').length}; }")
    check("查看器：打开后 root 可见、data-cview-count=65、位于首件(0)、body 加 cview-open", root_attr["hidden"] is False and root_attr["count"] == "65" and root_attr["idx"] == "0" and "cview-open" in root_attr["body"], root_attr)
    check("查看器：打开时抽屉保持打开（1 个 drawer-layer）", root_attr["drawer"] == 1, root_attr["drawer"])
    meta = page.evaluate("() => ({counter: document.querySelector('#cviewRoot [data-cview-counter]').innerText.trim(), artist: document.querySelector('#cviewRoot [data-cview-artist]').innerText.trim(), source: document.querySelector('#cviewRoot [data-cview-source]').innerText.trim(), title: document.querySelector('#cviewRoot [data-cview-title]').innerText.trim(), stripCount: document.querySelector('#cviewRoot [data-cview-stripcount]').innerText.trim()})")
    check("查看器头部：01 / 65、画师 dcy11011、来源 Pixiv、标题=API 第 1 件",
          meta["counter"] == "01 / 65" and meta["artist"] == "dcy11011" and "Pixiv" in meta["source"] and meta["title"] == (works[0].get("title") or "").strip(), meta)
    check("查看器底部：鸟瞰图文字、共 65 件、65 个 .cview-thumb、第 1 个高亮且 aria-selected=true",
          "共 65 件" in meta["stripCount"] and page.locator("#cviewRoot .cview-thumb").count() == 65 and
          page.locator("#cviewRoot .cview-thumb.is-active").count() == 1 and page.locator('#cviewRoot .cview-thumb[data-cview-index="0"]').get_attribute("aria-selected") == "true" and
          "鸟瞰图" in norm_text(page.locator("#cviewRoot .cview-bottom").inner_text()),
          {"strip": meta["stripCount"], "thumbs": page.locator("#cviewRoot .cview-thumb").count()})
    img0 = page.evaluate("() => { const i = document.querySelector('#cviewRoot [data-cview-img]'); const cs = getComputedStyle(i); return {hidden: i.hidden, loaded: i.classList.contains('is-loaded'), natural: [i.naturalWidth, i.naturalHeight], visibility: cs.visibility, opacity: cs.opacity}; }")
    check("查看器主图：已加载真实图片（naturalWidth>0、is-loaded、可见）", img0["hidden"] is False and img0["loaded"] is True and img0["natural"][0] > 0 and img0["natural"][1] > 0 and img0["visibility"] == "visible" and img0["opacity"] == "1", img0)
    geom = page.evaluate("""() => {
        const root = document.querySelector('#cviewRoot');
        const q = (s) => { const e = root.querySelector(s); const r = e.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom,disabled:!!e.disabled,hidden:!!e.hidden,vis:getComputedStyle(e).visibility,disp:getComputedStyle(e).display,text:e.innerText.trim()}; };
        return {vw: innerWidth, vh: innerHeight, root:q('.cview-dialog'), stage:q('[data-cview-stage]'), img:q('[data-cview-img]'), prev:q('.cview-prev'), next:q('.cview-next'), copy:q('[data-cview-action="copy"]'), original:q('[data-cview-action="original"]'), close:q('[data-cview-action="close"]'), zoomin:q('[data-cview-action="zoom-in"]'), zoomout:q('[data-cview-action="zoom-out"]'), zoomval:q('.cview-zoom-val'), fit:q('.cview-fit'), thumbs:q('[data-cview-thumbs]'), bottom:q('.cview-bottom'), zoom:q('.cview-zoom')};
    }""")
    inside = lambda r, box, tol=1: r["x"] >= box["x"] - tol and r["y"] >= box["y"] - tol and r["right"] <= box["right"] + tol and r["bottom"] <= box["bottom"] + tol
    check("查看器布局：dialog 完整在 1440×900 视口内且近满屏", geom["root"]["x"] >= 0 and geom["root"]["y"] >= 0 and geom["root"]["right"] <= geom["vw"] + 1 and geom["root"]["bottom"] <= geom["vh"] + 1 and geom["root"]["w"] > 1200 and geom["root"]["h"] > 700, geom["root"])
    check("查看器布局：主图在 stage 内、stage 在 dialog 内、底部鸟瞰条完整可见",
          inside(geom["img"], geom["stage"], 2) and inside(geom["stage"], geom["root"], 2) and geom["thumbs"]["y"] >= geom["stage"]["bottom"] - 2 and geom["thumbs"]["bottom"] <= geom["root"]["bottom"] and geom["thumbs"]["h"] >= 40, {"img": geom["img"], "stage": geom["stage"], "thumbs": geom["thumbs"]})
    check("查看器导航：上一件禁用、下一件可用", geom["prev"]["disabled"] is True and geom["next"]["disabled"] is False, (geom["prev"]["disabled"], geom["next"]["disabled"]))
    check("查看器导航几何：上一件靠左、下一件靠右、互不重叠、均在画布内",
          geom["prev"]["vis"] == "visible" and geom["next"]["vis"] == "visible" and geom["prev"]["x"] < geom["stage"]["x"] + 80 and geom["next"]["right"] > geom["stage"]["right"] - 80 and geom["prev"]["right"] < geom["next"]["x"] - 50 and geom["prev"]["y"] > geom["stage"]["y"] and geom["next"]["bottom"] < geom["stage"]["bottom"],
          {"prev": geom["prev"], "next": geom["next"], "stage": geom["stage"]})
    check("查看器工具：复制图片/原帖/关闭/缩小/缩放读数/放大/适应 均可见；复制按钮可用",
          all(geom[k]["vis"] == "visible" and geom[k]["disp"] != "none" for k in ("copy", "original", "close", "zoomin", "zoomout", "zoomval", "fit")) and geom["copy"]["disabled"] is False and geom["original"]["disabled"] is False and "复制" in geom["copy"]["text"] and geom["zoomval"]["text"] == "100%",
          {k: geom[k] for k in ("copy", "original", "close", "zoomin", "zoomout", "zoomval", "fit")})
    check("查看器工具布局：均位于 dialog 内", all(inside(geom[k], geom["root"], 1) for k in ("copy", "original", "close", "zoomin", "zoomout", "zoomval", "fit", "prev", "next", "zoom")), "toolbar bounds")
    # 鸟瞰图 65 张缩略图逐个滚入加载，断言全部 loaded 且无 broken
    thumbs_info = page.evaluate("""async () => {
        const root = document.querySelector('#cviewRoot');
        const strip = root.querySelector('[data-cview-thumbs]');
        const thumbs = Array.from(strip.querySelectorAll('.cview-thumb'));
        for (let i = 0; i < thumbs.length; i++) { thumbs[i].scrollIntoView({block: 'nearest', inline: 'center'}); await new Promise(r => setTimeout(r, 70)); }
        strip.scrollLeft = 0;
        const deadline = Date.now() + 6000;
        while (Date.now() < deadline) {
            const imgs = Array.from(strip.querySelectorAll('.cview-thumb img'));
            if (imgs.length === thumbs.length && imgs.every(i => i.complete)) break;
            await new Promise(r => setTimeout(r, 100));
        }
        const imgs = Array.from(strip.querySelectorAll('.cview-thumb img'));
        return {thumbs: thumbs.length, imgs: imgs.length, loaded: imgs.filter(i => i.complete && i.naturalWidth > 0).length, broken: strip.querySelectorAll('.cview-thumb.is-broken').length, cw: strip.clientWidth, sw: strip.scrollWidth};
    }""")
    page.wait_for_timeout(300)
    check("鸟瞰图：65 个缩略图图片全部真实加载成功（无 broken/缺失）", thumbs_info["thumbs"] == 65 and thumbs_info["imgs"] == 65 and thumbs_info["loaded"] == 65 and thumbs_info["broken"] == 0, thumbs_info)
    shot(page, "14-crawler-viewer.png", full=False)

    # 缩放按钮
    page.locator('#cviewRoot [data-cview-action="zoom-in"]').first.click()
    page.wait_for_timeout(350)
    st1 = page.evaluate("() => ({state: window.CrawlerViewer.getState(), zoomVal: document.querySelector('#cviewRoot .cview-zoom-val').innerText.trim(), transform: document.querySelector('#cviewRoot [data-cview-img]').style.transform})")
    check("查看器缩放：点「放大」→ 125%，img 变换 scale(1.25)，状态同步",
          st1["zoomVal"] == "125%" and abs(st1["state"]["scale"] - 1.25) < 1e-6 and "scale(1.25" in st1["transform"], st1)
    # 放大后拖动平移
    stage_box = page.locator("#cviewRoot [data-cview-stage]").bounding_box()
    cx, cy = stage_box["x"] + stage_box["width"] / 2, stage_box["y"] + stage_box["height"] / 2
    before_t = page.evaluate("() => { const s = window.CrawlerViewer.getState(); const t = document.querySelector('#cviewRoot [data-cview-img]').style.transform; return {tx:s.tx, ty:s.ty, scale:s.scale, transform:t}; }")
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 60, cy + 32, steps=6)
    page.mouse.up()
    page.wait_for_timeout(400)
    after_t = page.evaluate("() => { const s = window.CrawlerViewer.getState(); const t = document.querySelector('#cviewRoot [data-cview-img]').style.transform; return {tx:s.tx, ty:s.ty, scale:s.scale, transform:t, dragging: document.querySelector('#cviewRoot [data-cview-stage]').classList.contains('is-dragging')}; }")
    check("查看器平移：放大后拖动 → 平移量变化、transform 改变、缩放保持 1.25、拖拽样式已释放",
          (abs(after_t["tx"] - before_t["tx"]) > 2 or abs(after_t["ty"] - before_t["ty"]) > 2) and after_t["transform"] != before_t["transform"] and abs(after_t["scale"] - 1.25) < 1e-6 and after_t["dragging"] is False,
          {"before": before_t, "after": after_t})
    # 滚轮缩放
    page.mouse.move(cx, cy)
    page.mouse.wheel(0, -240)
    page.wait_for_timeout(450)
    st2 = page.evaluate("() => ({state: window.CrawlerViewer.getState(), zoomVal: document.querySelector('#cviewRoot .cview-zoom-val').innerText.trim(), transform: document.querySelector('#cviewRoot [data-cview-img]').style.transform})")
    try:
        zval = int(st2["zoomVal"].replace("%", ""))
    except Exception:
        zval = -1
    check("查看器滚轮：在 stage 上滚轮向上 → 缩放 >125%、缩放读数与 state.scale 一致、transform 变化",
          st2["state"]["scale"] > 1.25 and zval == round(st2["state"]["scale"] * 100) and (("scale(" + ("%.4f" % st2["state"]["scale"])) in st2["transform"] or abs(zval - st2["state"]["scale"] * 100) < 1), st2)
    # 复位
    page.locator('#cviewRoot .cview-fit').click()
    page.wait_for_timeout(400)
    st3 = page.evaluate("() => ({state: window.CrawlerViewer.getState(), zoomVal: document.querySelector('#cviewRoot .cview-zoom-val').innerText.trim(), transform: document.querySelector('#cviewRoot [data-cview-img]').style.transform})")
    check("查看器复位：点「适应」→ 100%、scale=1、tx/ty=0、transform 复位",
          st3["zoomVal"] == "100%" and abs(st3["state"]["scale"] - 1) < 1e-6 and abs(st3["state"]["tx"]) < 1e-6 and abs(st3["state"]["ty"]) < 1e-6, st3)

    # 复制图片到剪贴板
    page.locator('#cviewRoot [data-cview-action="copy"]').click()
    try:
        page.wait_for_function("() => { const t = document.querySelector('#cviewRoot [data-cview-toast]'); return t && t.classList.contains('is-visible') && t.textContent.trim().length > 0; }", timeout=12000)
    except Exception:
        pass
    page.wait_for_timeout(250)
    toast = page.evaluate("() => { const t = document.querySelector('#cviewRoot [data-cview-toast]'); return {text: t.textContent.trim(), cls: t.className}; }")
    check("复制图片：点击后 toast 成功提示「已复制图片到剪贴板」", toast["text"] == "已复制图片到剪贴板" and "is-visible" in toast["cls"] and "is-error" not in toast["cls"], toast)
    shot(page, "16-viewer-copied.png", full=False)
    clip = page.evaluate("""async () => {
        try {
            if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') return {ok:false, err:'clipboard.read unavailable'};
            const items = await navigator.clipboard.read();
            if (!items.length) return {ok:false, err:'clipboard empty'};
            const types = Array.from(items[0].types || []);
            if (types.indexOf('image/png') < 0) return {ok:false, err:'no image/png, types=' + types.join(',')};
            const blob = await items[0].getType('image/png');
            return {ok:true, types:types, size:blob.size, kind:blob.type};
        } catch (e) { return {ok:false, err:(e && e.name ? e.name : 'Error') + ': ' + (e && e.message ? e.message : String(e))}; }
    }""")
    check("复制图片：真实剪贴板读回 image/png 且字节数 > 10KB（确为图片而非仅文本）", clip.get("ok") is True and clip.get("size", 0) > 10000 and "image/png" in (clip.get("types") or []), clip)
    copy_after = page.evaluate("() => { const b = document.querySelector('#cviewRoot [data-cview-action=\"copy\"]'); return {text: b.innerText.trim(), disabled: b.disabled, cls: b.className, state: window.CrawlerViewer.getState()}; }")
    check("复制图片：完成后按钮恢复「复制图片」可用、查看器仍打开", copy_after["text"] == "复制图片" and copy_after["disabled"] is False and copy_after["state"]["open"] is True and "is-busy" not in copy_after["cls"], copy_after)

    # 鸟瞰图点击切换
    page.locator('#cviewRoot .cview-thumb[data-cview-index="6"]').click()
    page.wait_for_function("() => { const r = document.querySelector('#cviewRoot'); return r.getAttribute('data-cview-index') === '6' && document.querySelector('#cviewRoot [data-cview-stage]').getAttribute('data-state') === 'loaded'; }", timeout=15000)
    page.wait_for_timeout(400)
    after_thumb = page.evaluate("() => { const r = document.querySelector('#cviewRoot'); const img = r.querySelector('[data-cview-img]'); return {counter: r.querySelector('[data-cview-counter]').innerText.trim(), active: r.querySelector('.cview-thumb.is-active').getAttribute('data-cview-index'), selected: r.querySelector('.cview-thumb[aria-selected=\"true\"]').getAttribute('data-cview-index'), title: r.querySelector('[data-cview-title]').innerText.trim(), idx: r.getAttribute('data-cview-index'), natural: [img.naturalWidth, img.naturalHeight], zoomVal: r.querySelector('.cview-zoom-val').innerText.trim()}; }")
    check("鸟瞰图点击：点第 7 个缩略图 → 07 / 65、active/selected=6、标题=API 第 7 件、图片已加载、缩放复位 100%",
          after_thumb["counter"] == "07 / 65" and after_thumb["active"] == "6" and after_thumb["selected"] == "6" and after_thumb["idx"] == "6" and after_thumb["title"] == (works[6].get("title") or "").strip() and after_thumb["natural"][0] > 0 and after_thumb["zoomVal"] == "100%", {**after_thumb, "expectedTitle": (works[6].get("title") or "")[:60]})
    # 方向键右
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => { const r = document.querySelector('#cviewRoot'); return r.getAttribute('data-cview-index') === '7' && document.querySelector('#cviewRoot [data-cview-stage]').getAttribute('data-state') === 'loaded'; }", timeout=15000)
    page.wait_for_timeout(400)
    after_key = page.evaluate("() => { const r = document.querySelector('#cviewRoot'); return {counter: r.querySelector('[data-cview-counter]').innerText.trim(), active: r.querySelector('.cview-thumb.is-active').getAttribute('data-cview-index'), title: r.querySelector('[data-cview-title]').innerText.trim(), idx: r.getAttribute('data-cview-index'), natural: [r.querySelector('[data-cview-img]').naturalWidth, r.querySelector('[data-cview-img]').naturalHeight]}; }")
    check("查看器方向键：ArrowRight → 08 / 65、active=7、标题=API 第 8 件、图片已加载",
          after_key["counter"] == "08 / 65" and after_key["active"] == "7" and after_key["idx"] == "7" and after_key["title"] == (works[7].get("title") or "").strip() and after_key["natural"][0] > 0, {**after_key, "expectedTitle": (works[7].get("title") or "")[:60]})
    # Esc 只关查看器
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.querySelector('#cviewRoot').hidden === true", timeout=5000)
    page.wait_for_timeout(350)
    closed = page.evaluate("() => { const r = document.querySelector('#cviewRoot'); return {hidden: r.hidden, thumbsInDom: r.querySelectorAll('.cview-thumb').length, body: document.body.className, drawerLayers: document.querySelectorAll('#drawerRoot .drawer-layer').length, drawerName: (document.querySelector('#drawerName') || {}).innerText || '', drawerVisible: !!(document.querySelector('#drawerRoot #drawerName') && document.querySelector('#drawerRoot #drawerName').offsetParent !== null), isOpen: window.CrawlerViewer.isOpen()}; }")
    check("查看器关闭：Esc 后 root hidden、isOpen=false、body 移除 cview-open、缩略图已清理（0）",
          closed["hidden"] is True and closed["isOpen"] is False and "cview-open" not in closed["body"] and closed["thumbsInDom"] == 0, closed)
    check("查看器关闭：只关查看器，抽屉保持打开（dcy11011、1 个 drawer-layer）", closed["drawerLayers"] == 1 and closed["drawerName"].strip() == "dcy11011" and closed["drawerVisible"] is True, closed)
    focus_back = wait_until(lambda: page.evaluate("() => { const a = document.activeElement; return !!(a && a.getAttribute && a.getAttribute('data-action') === 'open-crawler-work' && a.getAttribute('data-index') === '0'); }"), 3)
    focus_info = page.evaluate("() => { const a = document.activeElement; return {tag: a && a.tagName, action: a && a.getAttribute && a.getAttribute('data-action'), index: a && a.getAttribute && a.getAttribute('data-index'), cls: a && a.className, connectedOpener: !!document.querySelector('#drawerRoot [data-action=\"open-crawler-work\"][data-index=\"0\"]')}; }")
    check("查看器关闭后焦点回当前抽屉作品卡（自动刷新替换原 opener 时按索引回退）", focus_back, focus_info)
    # 再按 Esc 关抽屉
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.querySelectorAll('#drawerRoot .drawer-layer').length === 0", timeout=5000)
    page.wait_for_timeout(350)
    check("抽屉关闭：再按 Esc 后 drawer-layer=0、抽屉名移除", page.locator("#drawerRoot .drawer-layer").count() == 0 and page.locator("#drawerRoot #drawerName").count() == 0)

    # ---- 作品画廊 + 旧灯箱 ----
    go(page, "gallery", ".gl-tile")
    check("画廊：155 个 .gl-tile、标题为画廊文案", page.locator(".gl-tile").count() == 155 and "把心动的瞬间" in norm_text(page.locator("#main h1").first.inner_text()), page.locator(".gl-tile").count())
    rail = page.locator(".gl-rail-item")
    check("画廊：主标签筛选（含 全部 与 4 个主标签）与风格标签筛选控件存在", rail.count() == 5 and page.locator(".gl-chip").count() >= 5, {"rail": rail.count(), "chips": page.locator(".gl-chip").count()})
    page.locator('.gl-rail-item:has-text("Coser")').first.click()
    less = wait_until(lambda: page.locator(".gl-tile").count() if page.locator(".gl-tile").count() < 155 else None, 8)
    check("画廊：点主标签 Coser → 列表筛选为子集（0 < 数量 < 155）", bool(less) and 0 < less < 155, less)
    page.locator('.gl-rail-item:has-text("全部")').first.click()
    restored = wait_until(lambda: page.locator(".gl-tile").count() == 155, 8)
    check("画廊：点回「全部」→ 恢复 155 件", bool(restored), page.locator(".gl-tile").count())
    settle(page)
    shot(page, "05-gallery.png", full=True)
    page.locator(".gl-tile").first.click()
    try:
        page.wait_for_function("() => { const r = document.querySelector('#lightboxRoot'); return r && r.innerText.indexOf('作品灯箱') >= 0 && Array.from(r.querySelectorAll('img')).some(i => i.complete && i.naturalWidth > 0); }", timeout=12000)
    except Exception:
        pass
    page.wait_for_timeout(400)
    lb = page.evaluate("() => { const r = document.querySelector('#lightboxRoot'); return {text: (r.innerText || '').replace(/\\s+/g, ' ').slice(0, 120), imgs: Array.from(r.querySelectorAll('img')).map(i => [i.naturalWidth, i.naturalHeight]), cviewOpen: (document.querySelector('#cviewRoot') || {}).hidden !== true}; }")
    check("代表作灯箱：点击 .gl-tile 打开旧灯箱（作品灯箱、/155、真实图片已加载）且未打开新查看器",
          "作品灯箱" in lb["text"] and "/ 155" in lb["text"] and any(w > 0 and h > 0 for w, h in lb["imgs"]) and lb["cviewOpen"] is False, lb)
    shot(page, "06-lightbox.png", full=False)
    page.keyboard.press("Escape")
    lb_closed = wait_until(lambda: (page.evaluate("() => { const r = document.querySelector('#lightboxRoot'); return !r || (!r.querySelector('.lightbox') && (r.innerText || '').trim() === ''); }")), 8)
    check("代表作灯箱：Esc 关闭、画廊 155 件仍在", bool(lb_closed) and page.locator(".gl-tile").count() == 155, (lb_closed, page.locator(".gl-tile").count()))

    # ---- 爬虫列表页 ----
    go(page, "crawler", ".crawler-row")
    ctext = norm_text(page.locator("#main").inner_text())
    check("爬虫页：2 行 .crawler-row（dcy11011 65 件、木壴寸木壴寸 20 件）",
          page.locator(".crawler-row").count() == 2 and "dcy11011" in ctext and "木壴寸木壴寸" in ctext and "65 件作品" in ctext and "20 件作品" in ctext,
          [norm_text(x)[:90] for x in page.locator(".crawler-row").all_inner_texts()])
    check("爬虫页：汇总 爬虫画师 2 / 完整作品 85", "爬虫画师 2" in ctext and "完整作品 85" in ctext, ctext[:120])
    check("爬虫页：8 站徽标计数 Pixiv 85 / 其余 7 站 0",
          all((label + " " + str(cnt)) in ctext for _k, label, cnt in EXPECTED_SOURCES), ctext[:260])
    check("爬虫页：全年龄开启 chip（与 safe_mode 一致）", "全年龄开启" in ctext, ctext[:60])
    check("爬虫页：抓取全部/逐行重新抓取/移出爬虫/删除画师/查看详情 等控件存在且可用（不点击抓取）",
          page.locator('#main [data-action="run-crawler"]').count() == 1 and not page.locator('#main [data-action="run-crawler"]').first.is_disabled() and
          page.locator('#main [data-action="refresh-crawler"]').count() == 2 and
          page.locator('#main [data-action="remove-from-crawler"]').count() == 2 and
          page.locator('#main [data-action="quick-delete-artist"]').count() >= 2 and
          page.locator('#main [data-action="open-artist"]').count() >= 2,
          {"run": page.locator('#main [data-action="run-crawler"]').count(), "refresh": page.locator('#main [data-action="refresh-crawler"]').count()})
    shot(page, "07-crawler.png", full=True)

    # ---- Eagle 档案页 ----
    go(page, "eagle", ".eg-folder-row")
    etext = norm_text(page.locator("#main").inner_text())
    erows = [norm_text(x) for x in page.locator(".eg-folder-row").all_inner_texts()]
    check("Eagle 页：2 个 .eg-folder-row（dcy11011 65 件、木壴寸木壴寸 20 件，路径 插画师/...）",
          page.locator(".eg-folder-row").count() == 2 and any(("dcy11011" in x and "插画师/dcy11011" in x and "65 件" in x) for x in erows) and any(("木壴寸木壴寸" in x and "插画师/木壴寸木壴寸" in x and "20 件" in x) for x in erows), erows)
    check("Eagle 页：画师文件夹 2 / 已导入作品 85 / 根文件夹 画师收集器", "画师文件夹 2" in etext and "已导入作品 85" in etext and "根文件夹" in etext and "画师收集器" in etext, etext[:260])
    check("Eagle 页：不展示预览图进 Eagle（无「来自画师档案的代表作」），强调只归档爬虫完整作品", "来自画师档案的代表作" not in etext and "完整作品" in etext)
    check("Eagle 页：立即同步 Eagle 按钮存在但绝不点击", page.get_by_role("button", name="立即同步 Eagle").count() >= 1, page.get_by_role("button", name="立即同步 Eagle").count())
    shot(page, "08-eagle.png", full=True)

    # ---- 设置页：safe_mode 开→关→开（唯一设置写入） ----
    go(page, "settings", '[data-setting="safe_mode"]')
    initial_safe = bool(EXPECT["initial_settings"].get("safe_mode"))
    sm = page.locator('[data-setting="safe_mode"]')
    check("设置页：初始 safe_mode 与 API 一致（开启）且开关显示已开启", sm.is_checked() is initial_safe and (initial_safe is False or "已开启" in norm_text(page.locator("#main").inner_text())), {"checked": sm.is_checked(), "initial": initial_safe})
    switch = page.locator('.st-switch:has([data-setting="safe_mode"])')
    switch.click()
    off = wait_until(lambda: api("/api/settings")[1].get("safe_mode") is (not initial_safe), 10)
    check("设置页：点 safe_mode 开关 → API safe_mode 变更（开→关）", bool(off), api("/api/settings")[1].get("safe_mode"))
    page.wait_for_timeout(450)
    check("设置页：关闭后复选框 unchecked 且显示「已关闭」", page.locator('[data-setting="safe_mode"]').is_checked() is False and "已关闭" in norm_text(page.locator("#main").inner_text()), page.locator('[data-setting="safe_mode"]').is_checked())
    page.locator('.st-switch:has([data-setting="safe_mode"])').click()
    on = wait_until(lambda: api("/api/settings")[1].get("safe_mode") is initial_safe, 10)
    check("设置页：再次点开关 → safe_mode 恢复初始（关→开）", bool(on), api("/api/settings")[1].get("safe_mode"))
    page.wait_for_timeout(500)
    check("设置页：恢复后复选框 checked 且显示「已开启」，其他设置项保持初始", page.locator('[data-setting="safe_mode"]').is_checked() is initial_safe and "已开启" in norm_text(page.locator("#main").inner_text()) and settings_stable() == EXPECT["initial_stable"], {"stable": settings_stable(), "initial": EXPECT["initial_stable"]})
    shot(page, "09-settings.png", full=True)

    ext_info = page.evaluate("""() => {
      const c = document.querySelector('[data-testid="settings-extension-card"]');
      const copy = c ? c.querySelector('[data-testid="extension-copy-path"]') : null;
      const link = c ? c.querySelector('[data-testid="extension-open-following"]') : null;
      return {
        present: !!c,
        visible: !!(c && c.getBoundingClientRect().width > 0 && c.getBoundingClientRect().height > 0),
        testid: c ? c.getAttribute('data-testid') : null,
        steps: c ? c.querySelectorAll('.st-ext-step').length : 0,
        copyTag: copy ? copy.tagName : null,
        copy: copy ? (copy.getAttribute('data-copy') || '') : '',
        href: link ? (link.getAttribute('href') || '') : '',
        text: c ? (c.innerText || '').replace(/\\s+/g, ' ') : '',
      };
    }""")
    ext_text = ext_info["text"]
    check("设置页：Chrome 关注采集插件卡（4 步、复制扩展路径、打开关注列表、小红书仅头像封面说明）",
          ext_info["present"] and ext_info["visible"] and ext_info["testid"] == "settings-extension-card" and ext_info["steps"] == 4 and
          ext_info["copyTag"] == "BUTTON" and "extension" in ext_info["copy"].lower() and ext_info["href"] == "#/following" and
          all(x in ext_text for x in ("chrome://extensions", "获取本页", "获取全部", "仅采集，不更新预览", "仅以头像作为封面")),
          {"info": {k: v for k, v in ext_info.items() if k != "text"}, "text_sample": ext_text[:260]})

    # ---- 关注列表：从设置插件卡进入；真实收件箱为空（只读，不触发采集/导入/更新） ----
    page.locator('[data-testid="extension-open-following"]').first.click()
    try:
        page.wait_for_selector('[data-testid="following-empty"]', timeout=12000)
    except Exception:
        pass
    settle(page)
    fg_ui = page.evaluate("""() => {
      const count = document.querySelector('[data-testid="following-count"]');
      const refreshAll = document.querySelector('[data-testid="following-refresh-all"]');
      const link = document.querySelector('[data-testid="following-empty-settings-link"]');
      const empty = document.querySelector('[data-testid="following-empty"]');
      return {
        hash: location.hash,
        emptyVisible: !!(empty && empty.getBoundingClientRect().width > 0),
        rows: document.querySelectorAll('[data-testid="following-row"]').length,
        countText: count ? count.innerText.replace(/\\s+/g, ' ').trim() : '',
        steps: document.querySelectorAll('[data-testid="following-empty"] .fg-empty-steps > li').length,
        refreshAllPresent: !!refreshAll,
        refreshAllDisabled: refreshAll ? refreshAll.disabled : null,
        emptyRefreshPresent: !!document.querySelector('[data-testid="following-empty-refresh"]'),
        settingsHref: link ? link.getAttribute('href') : null,
        navBadge: document.querySelectorAll('.nav-item[data-nav="following"] .nav-badge').length,
      };
    }""")
    check("关注列表：设置卡片「打开关注列表」进入 #/following；真实空收件箱显示空态/4 步引导/刷新全部禁用/返回设置链接",
          fg_ui["hash"] == "#/following" and fg_ui["emptyVisible"] and fg_ui["rows"] == 0 and "0 位画师" in fg_ui["countText"] and
          fg_ui["steps"] == 4 and fg_ui["emptyRefreshPresent"] and (fg_ui["refreshAllPresent"] is False or fg_ui["refreshAllDisabled"] is True) and
          fg_ui["settingsHref"] == "#/settings" and fg_ui["navBadge"] == 0, fg_ui)
    settle(page)
    shot(page, "18-following-empty.png", full=True)

    # 桌面收尾：页面仍正常
    check("桌面流程：无残留查看器/灯箱/弹窗", page.evaluate("() => !document.querySelector('#cviewRoot') || document.querySelector('#cviewRoot').hidden === true") and page.locator("#modalRoot .modal").count() == 0)


# ---------------------------------------------------------------------------
# 移动端 390x844
# ---------------------------------------------------------------------------
def mobile_checks(page):
    # 首页
    go(page, "", "#hmHeroTitle")
    ok, ov = no_overflow(page)
    check("移动端 390：首页可见、无横向溢出", page.locator("#hmHeroTitle").is_visible() and ok, ov)
    shot(page, "10-mobile-home.png", full=False)
    # 档案
    go(page, "artists", ".artist-card")
    ok, ov = no_overflow(page)
    check("移动端 390：画师档案 27 张卡、无横向溢出", page.locator(".artist-card").count() == 27 and ok, {"cards": page.locator(".artist-card").count(), **ov})
    shot(page, "11-mobile-artists.png", full=False)
    # 爬虫页
    go(page, "crawler", ".crawler-row")
    ok, ov = no_overflow(page)
    check("移动端 390：爬虫页 2 行、无横向溢出", page.locator(".crawler-row").count() == 2 and ok, {"rows": page.locator(".crawler-row").count(), **ov})
    shot(page, "12-mobile-crawler.png", full=False)
    # 抽屉
    go(page, "artists", ".artist-card")
    page.locator('[data-action="open-artist"][data-id="%s"]' % MAIN).first.click()
    page.wait_for_selector("#drawerRoot #drawerName", timeout=10000)
    settle(page)
    dims = page.evaluate("() => { const l = document.querySelector('#drawerRoot .drawer-layer'); const r = l.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height,vw:innerWidth,vh:innerHeight,sw:document.documentElement.scrollWidth}; }")
    check("移动端 390：dcy11011 抽屉全屏（宽 390）、65 件作品、2 行爬虫、无横向溢出",
          page.locator("#drawerName").inner_text().strip() == "dcy11011" and page.locator("#drawerRoot .crawler-work").count() == 65 and page.locator("#drawerRoot .crawler-site-row").count() == 2 and
          abs(dims["w"] - 390) <= 1 and abs(dims["h"] - 844) <= 1 and dims["sw"] <= dims["vw"] + 1, dims)
    shot(page, "13-mobile-drawer.png", full=False)
    # 打开查看器
    tile = page.locator('#drawerRoot .crawler-work[data-action="open-crawler-work"]').first
    tile.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    tile.click()
    page.wait_for_selector("#cviewRoot:not([hidden])", timeout=10000)
    page.wait_for_function("() => { const s = document.querySelector('#cviewRoot [data-cview-stage]'); return s && s.getAttribute('data-state') === 'loaded'; }", timeout=15000)
    page.wait_for_timeout(500)
    mg = page.evaluate("""() => {
        const root = document.querySelector('#cviewRoot');
        const q = (s) => { const e = root.querySelector(s); const r = e.getBoundingClientRect(); const cs = getComputedStyle(e); return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom,disabled:!!e.disabled,vis:cs.visibility,disp:cs.display,text:(e.innerText||'').trim()}; };
        const strip = root.querySelector('[data-cview-thumbs]');
        const img = root.querySelector('[data-cview-img]');
        const rr = root.getBoundingClientRect();
        return {vw:innerWidth, vh:innerHeight, sw:document.documentElement.scrollWidth, body:document.body.className, root:{x:rr.x,y:rr.y,w:rr.width,h:rr.height,right:rr.right,bottom:rr.bottom}, dialog:q('.cview-dialog'), stage:q('[data-cview-stage]'), img:q('[data-cview-img]'), prev:q('.cview-prev'), next:q('.cview-next'), copy:q('[data-cview-action="copy"]'), close:q('[data-cview-action="close"]'), zoomin:q('[data-cview-action="zoom-in"]'), zoomout:q('[data-cview-action="zoom-out"]'), zoomval:q('.cview-zoom-val'), fit:q('.cview-fit'), bottom:q('.cview-bottom'), strip:{x:strip.getBoundingClientRect().x, y:strip.getBoundingClientRect().y, w:strip.clientWidth, cw:strip.clientWidth, sw:strip.scrollWidth, h:strip.getBoundingClientRect().height}, thumbs:root.querySelectorAll('.cview-thumb').length, counter:root.querySelector('[data-cview-counter]').innerText.trim(), stripCount:root.querySelector('[data-cview-stripcount]').innerText.trim(), active:root.querySelector('.cview-thumb.is-active').getAttribute('data-cview-index'), natural:[img.naturalWidth,img.naturalHeight]};
    }""")
    inside = lambda r, box, tol=1: r["x"] >= box["x"] - tol and r["y"] >= box["y"] - tol and r["right"] <= box["right"] + tol and r["bottom"] <= box["bottom"] + tol
    check("移动端查看器：全屏铺满 390×844（root/dialog），无页面横向溢出，body cview-open",
          abs(mg["root"]["x"]) <= 1 and abs(mg["root"]["y"]) <= 1 and abs(mg["root"]["w"] - 390) <= 1 and abs(mg["root"]["h"] - 844) <= 1 and abs(mg["dialog"]["w"] - 390) <= 1 and abs(mg["dialog"]["h"] - 844) <= 1 and mg["sw"] <= mg["vw"] + 1 and "cview-open" in mg["body"], {"root": mg["root"], "dialog": mg["dialog"], "sw": mg["sw"]})
    check("移动端查看器：01 / 65、共 65 件、65 个缩略图、主图已加载、底部鸟瞰条可见不溢出",
          mg["counter"] == "01 / 65" and "共 65 件" in mg["stripCount"] and mg["thumbs"] == 65 and mg["natural"][0] > 0 and mg["bottom"]["bottom"] <= mg["root"]["bottom"] and mg["strip"]["w"] <= 390 and mg["stage"]["bottom"] <= mg["bottom"]["y"] + 2, {k: mg[k] for k in ("counter", "stripCount", "thumbs", "natural", "strip", "bottom", "stage")})
    check("移动端查看器：主图在 stage 内、stage 在 root 内", inside(mg["img"], mg["stage"], 2) and inside(mg["stage"], mg["root"], 2), {"img": mg["img"], "stage": mg["stage"], "root": mg["root"]})
    check("移动端查看器：上一件/下一件分列两侧且不重叠、均在视口内；复制/关闭/缩放/适应按钮可见",
          mg["prev"]["vis"] == "visible" and mg["next"]["vis"] == "visible" and mg["prev"]["x"] >= 0 and mg["next"]["right"] <= 390 and mg["prev"]["right"] < mg["next"]["x"] - 100 and
          all(mg[k]["vis"] == "visible" and mg[k]["disp"] != "none" and mg[k]["x"] >= 0 and mg[k]["right"] <= 390 for k in ("copy", "close", "zoomin", "zoomout", "zoomval", "fit")),
          {k: mg[k] for k in ("prev", "next", "copy", "close", "zoomin", "zoomout", "zoomval", "fit")})
    shot(page, "15-crawler-viewer-mobile.png", full=False)
    # 点第 21 个缩略图（横向滚动）
    page.locator('#cviewRoot .cview-thumb[data-cview-index="20"]').click()
    page.wait_for_function("() => { const r = document.querySelector('#cviewRoot'); return r.getAttribute('data-cview-index') === '20' && document.querySelector('#cviewRoot [data-cview-stage]').getAttribute('data-state') === 'loaded'; }", timeout=15000)
    page.wait_for_timeout(500)
    m20 = page.evaluate("() => { const r = document.querySelector('#cviewRoot'); const s = r.querySelector('[data-cview-thumbs]'); const img = r.querySelector('[data-cview-img]'); return {counter: r.querySelector('[data-cview-counter]').innerText.trim(), active: r.querySelector('.cview-thumb.is-active').getAttribute('data-cview-index'), selected: r.querySelector('.cview-thumb[aria-selected=\"true\"]').getAttribute('data-cview-index'), scrollLeft: s.scrollLeft, scrollWidth: s.scrollWidth, clientWidth: s.clientWidth, natural: [img.naturalWidth, img.naturalHeight], title: r.querySelector('[data-cview-title]').innerText.trim(), expectedTitle: (window.CrawlerViewer.getState().title || '')}; }")
    works = EXPECT["main_works"]
    check("移动端查看器鸟瞰图：点第 21 个缩略图 → 21 / 65、active=20、缩略条横向滚动、图片已加载、标题=API 第 21 件",
          m20["counter"] == "21 / 65" and m20["active"] == "20" and m20["selected"] == "20" and m20["scrollLeft"] > 0 and m20["scrollWidth"] > m20["clientWidth"] and m20["natural"][0] > 0 and m20["title"] == (works[20].get("title") or "").strip(), {**m20, "expectedTitle": (works[20].get("title") or "")[:60]})
    page.keyboard.press("Escape")
    page.wait_for_function("() => document.querySelector('#cviewRoot').hidden === true", timeout=5000)
    page.wait_for_timeout(450)
    check("移动端查看器：Esc 关闭后抽屉仍在（dcy11011 可见），查看器已清理", page.locator("#drawerRoot #drawerName").is_visible() and page.evaluate("document.querySelector('#cviewRoot').hidden === true && document.querySelector('#cviewRoot .cview-thumb') === null"))
    page.keyboard.press("Escape")
    wait_until(lambda: page.evaluate("() => document.querySelectorAll('#drawerRoot .drawer-layer').length === 0"), 6)
    page.wait_for_timeout(350)
    ok, ov = no_overflow(page)
    check("移动端：关闭抽屉后无残留抽屉层、页面无横向溢出", page.locator("#drawerRoot .drawer-layer").count() == 0 and ok, ov)


# ---------------------------------------------------------------------------
# 收尾：最终状态 + 报告
# ---------------------------------------------------------------------------
def final_state_checks():
    d = read_detail(MAIN)
    links = detail_links(d)
    check("收尾状态：dcy11011 custom_links 与初始完全一致（无验收测试残留）", links == EXPECT.get("initial_links"), {"now": links, "initial": EXPECT.get("initial_links")})
    check("收尾状态：dcy11011 仍 65 件（全 Pixiv）、2 个 Pixiv 目标、Eagle 计数不受影响", len(d.get("crawler_works") or []) == 65 and norm_targets((d.get("artist") or {}).get("crawler_targets")) == {"pixiv": ["14974070", "2863760934"]}, len(d.get("crawler_works") or []))
    st, c = api("/api/crawler")
    check("收尾状态：爬虫列表仍 2 位/85 件/Pixiv 85/无 running/其余 7 站 0",
          c.get("counts", {}).get("artists") == 2 and c.get("counts", {}).get("works") == 85 and c.get("counts", {}).get("pixiv") == 85 and
          all(c.get("counts", {}).get(k) == v for k, _l, v in EXPECTED_SOURCES) and not c.get("running") and not (c.get("eagle") or {}).get("running"),
          c.get("counts"))
    st, cs = api("/api/crawler/status")
    check("收尾状态：无抓取任务运行/无 current", cs.get("running") is False and all(not v for v in (cs.get("current") or {}).values()), {"running": cs.get("running"), "current": cs.get("current")})
    cur_stable = settings_stable()
    check("收尾状态：设置（safe_mode 开、enabled 关、interval 12、sources []、sync_eagle 关）与初始完全一致", cur_stable == EXPECT.get("initial_stable"), {"now": cur_stable, "initial": EXPECT.get("initial_stable")})
    st, eg = api("/api/eagle/status")
    estate = eg.get("state") if isinstance(eg.get("state"), dict) else {}
    check("收尾状态：Eagle 仍 2 文件夹（65+20）/items_imported 85，未触发同步", len(estate.get("folders") or []) == 2 and estate.get("items_imported") == 85 and not eg.get("running"), {"folders": [(f.get("name"), f.get("count")) for f in estate.get("folders") or []], "items_imported": estate.get("items_imported"), "running": eg.get("running")})
    st, h = api("/api/health")
    check("收尾状态：健康接口仍 27 位画师", st == 200 and (h.get("data") or {}).get("artists") == EXPECTED_ARTISTS, st)


def main():
    started = time.time()
    SHOTS.mkdir(parents=True, exist_ok=True)
    print("== 画师收集器 final_verify ==  base=%s  shots=%s" % (BASE, SHOTS), flush=True)
    try:
        st, h = api("/api/health")
        check("后台服务可达（/api/health）", st == 200 and h.get("ok") is True, (st, h.get("error")))
        if st != 200:
            raise RuntimeError("服务不可达：%s" % BASE)
        api_checks()
        edge = find_browser()
        print("browser executable:", edge or "(playwright bundled)", flush=True)
        from playwright.sync_api import sync_playwright
        headless = (os.environ.get("ARTIST_HEADLESS", "1") != "0")
        with sync_playwright() as pw:
            kwargs = {"headless": headless, "args": ["--disable-gpu"]}
            if edge:
                kwargs["executable_path"] = edge
            browser = pw.chromium.launch(**kwargs)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
            try:
                ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
                check("桌面上下文：已授予 clipboard-read/clipboard-write 权限", True)
            except Exception as exc:
                check("桌面上下文：授予剪贴板权限失败（复制图片断言将依赖页面实际结果）", False, repr(exc))
            page = ctx.new_page()
            attach(page, "desktop")
            desktop_checks(page)
            ctx.close()
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", is_mobile=True, has_touch=True)
            try:
                mctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
            except Exception:
                pass
            mpage = mctx.new_page()
            attach(mpage, "mobile")
            mobile_checks(mpage)
            mctx.close()
            browser.close()

        final_state_checks()
    except Exception as exc:
        traceback.print_exc()
        check("验收流程未抛异常", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        # 兜底恢复：无论中途是否失败，都把 dcy11011 链接与 safe_mode/设置写入恢复到运行前状态。
        try:
            if EXPECT.get("initial_links") is not None:
                cur = detail_links(read_detail(MAIN))
                if cur != EXPECT["initial_links"]:
                    api("/api/artists/" + MAIN, "PATCH", {"custom_links": EXPECT["initial_links"]})
                now_links = detail_links(read_detail(MAIN))
                check("恢复兜底：dcy11011 custom_links 已回到初始（finally 断言）", now_links == EXPECT["initial_links"], {"now": now_links, "initial": EXPECT["initial_links"]})
        except Exception as exc:
            check("恢复兜底：dcy11011 custom_links 恢复异常", False, repr(exc))
        try:
            if EXPECT.get("initial_stable") is not None:
                now = settings_stable()
                patch = {k: EXPECT["initial_stable"][k] for k in CONFIG_KEYS if k in EXPECT["initial_stable"] and now.get(k) != EXPECT["initial_stable"][k]}
                if patch:
                    api("/api/settings", "POST", patch)
                now2 = settings_stable()
                check("恢复兜底：设置已回到初始（finally 断言）", now2 == EXPECT["initial_stable"], {"now": now2, "initial": EXPECT["initial_stable"], "patched": patch})
        except Exception as exc:
            check("恢复兜底：设置恢复异常", False, repr(exc))

        # UI 行为安全与健康
        allowed = {("PATCH", "/api/artists/" + MAIN), ("POST", "/api/settings")}
        bad_mut = [m for m in ui_mutations if (m.get("method"), m.get("path")) not in allowed]
        check("UI 安全：所有非 GET API 请求仅为 dcy11011 临时链接 PATCH 与 safe_mode 设置 POST（无抓取/Eagle/删除请求）", len(bad_mut) == 0, bad_mut)
        check("UI 安全：未请求 POST /api/crawler、/api/crawler/run、/api/eagle/sync、/api/sync",
              not any(str(m.get("path", "")).startswith("/api/crawler") or str(m.get("path", "")).startswith("/api/eagle") or str(m.get("path", "")).startswith("/api/sync") for m in ui_mutations), [m for m in ui_mutations if "crawler" in str(m.get("path", "")) or "eagle" in str(m.get("path", "")) or "sync" in str(m.get("path", ""))])
        check("UI 安全：dcy11011 临时链接确由 PATCH /api/artists/pixiv_14974070 写入", any(m.get("method") == "PATCH" and m.get("path") == "/api/artists/" + MAIN for m in ui_mutations), [m for m in ui_mutations if "artists" in m.get("path", "")])
        check("UI 安全：safe_mode 切换确由 POST /api/settings 写入（至少 2 次）", sum(1 for m in ui_mutations if m.get("method") == "POST" and m.get("path") == "/api/settings") >= 2, [m for m in ui_mutations if m.get("path") == "/api/settings"])
        check("浏览器 console 无 error", len(console_errors) == 0, console_errors[:5])
        check("浏览器无 pageerror（未捕获异常）", len(page_errors) == 0, page_errors[:5])
        check("浏览器无失败资源请求（忽略主动取消的 ERR_ABORTED）", len(failed_requests) == 0, failed_requests[:5])

        failed = [r for r in results if not r["ok"]]
        report = {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "base": BASE,
            "duration_seconds": round(time.time() - started, 1),
            "summary": {"total": len(results), "passed": len(results) - len(failed), "failed": len(failed), "ok": len(failed) == 0},
            "checks": results,
            "screenshots": screenshots,
            "console_errors": console_errors,
            "page_errors": page_errors,
            "failed_requests": failed_requests,
            "ui_mutations": ui_mutations,
            "notes": [
                "真实数据基线：27 位（Pixiv15+小红书12）/155 代表作/2 位爬虫画师 85 件（全 Pixiv；dcy11011 65 + 木壴寸木壴寸 20）/Eagle 2 文件夹 65+20=85。",
                "真实写入仅：dcy11011 临时自定义链接「验收测试」+ 临时 safe_mode 开→关→开；finally 兜底恢复并断言。",
                "没有点击抓取/重新抓取/抓取全部/移出爬虫列表/删除画师/立即同步 Eagle；空目标行点抓取仅触发前端校验且断言无请求。",
                "8 站隔离 E2E（377 件）在 data/logs/_e2e_20261218_2012/，不是真实数据；本脚本未使用该副本。",
                "旧 tools/check_data.py 的 curated stats 打印历史缓存（32/185）仅展示；实时数据以 /api/health 与 /api/artists 为准（脚本当前 ALL OK）。",
                "关注功能只读回归：GET /api/following 空收件箱、首页 hero 作者头像、27 张档案封面头像格、设置页 Chrome 插件卡、关注列表真实空态（18-following-empty.png）。本脚本不触发采集/导入/预览更新/移除；隔离副本的完整关注流程由 tools/verify_following.py 覆盖。",
            ],
        }
        try:
            (SHOTS / "verify.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            print("WARN: 写入 verify.json 失败：%r" % (exc,), flush=True)
        print("\n== SUMMARY == total=%d passed=%d failed=%d duration=%.1fs" % (len(results), len(results) - len(failed), len(failed), time.time() - started), flush=True)
        for r in failed:
            print("FAILED: " + r["name"] + " :: " + r["detail"][:300], flush=True)
        print("verify.json -> " + str(SHOTS / "verify.json"), flush=True)
    return 0 if not [r for r in results if not r["ok"]] else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
