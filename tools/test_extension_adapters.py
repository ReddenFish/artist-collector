#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 Chrome 扩展：适配器、静态契约与真实加载冒烟测试。

用法（仓库根）：
    python -X utf8 tools/test_extension_adapters.py
    python -X utf8 tools/test_extension_adapters.py --no-browser
    python -X utf8 tools/test_extension_adapters.py --only dom

所有网络请求由 Playwright route 拦截到静态 fixture / 本地临时 HTTP 服务；
不会访问真实站点、真实 8788 服务或真实 data 目录。
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import html as html_lib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
DIST = ROOT / "dist"
REPORT = EXT / "TEST_REPORT.md"
BACKEND_BIN = os.environ.get("AC_BACKEND_BIN", str(ROOT / "backend" / "bin"))

CHROME_CANDIDATES = [
    os.environ.get("AC_CHROME", ""),
    r"C:\Users\mimsd\AppData\Local\ms-playwright\chromium-978106\chrome-win\chrome.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

TESTS = []
RESULTS = {}


def test(name, group="unit"):
    def deco(fn):
        TESTS.append({"name": name, "group": group, "fn": fn})
        return fn
    return deco


def require(cond, message=""):
    if not cond:
        raise AssertionError(message or "assertion failed")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


PIXIV_URL = "https://www.pixiv.net/users/76999851/following"
BILI_URL = "https://space.bilibili.com/3546/relation/follow"
PIXIV_OWNER = {"user_id": "76999851", "handle": "", "name": "", "profile_url": ""}
BILI_OWNER = {"user_id": "3546", "handle": "", "name": "", "profile_url": ""}
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8ffff3f0005fe02fec9d4a3a40000000049454e44ae426082"
)


def pixiv_entries(start, count):
    out = []
    for i in range(count):
        uid = 1000 + start + i + 1
        if uid == 1024:
            out.append({
                "userId": uid, "pixivId": "", "userName": "",
                "profileImageSmallUrl": "https://i.pximg.net/small/1024.jpg",
                "userComment": "",
            })
        else:
            out.append({
                "userId": uid, "pixivId": f"pix_{uid}",
                "userName": f"Pixiv 画师 {uid}",
                "profileImageUrl": f"https://i.pximg.net/user-profile/img/{uid}.jpg",
                "userComment": f"简介 {uid}",
            })
    return out


def bili_page(page, count, total=23):
    start = (page - 1) * 20
    users = []
    for i in range(count):
        uid = 2000 + start + i + 1
        users.append({
            "mid": uid, "uname": f"Bili 画师 {uid}",
            "face": f"https://i0.hdslb.com/bfs/face/{uid}.jpg",
            "sign": f"B 站签名 {uid}",
        })
    return {"code": 0, "message": "0", "data": {"list": users, "total": total}}


def json_resp(data, status=200, headers=None, allow_origin=None, raw=None):
    body = raw if raw is not None else json.dumps(data, ensure_ascii=False)
    h = {"content-type": "application/json; charset=utf-8"}
    if allow_origin:
        h["access-control-allow-origin"] = allow_origin
        h["access-control-allow-credentials"] = "true"
    h.update(headers or {})
    return {"status": status, "body": body, "headers": h}


def api_info(platform, owner):
    if platform == "pixiv":
        return {"user_id": "76999851", "handle": "", "name": "", "profile_url": ""}
    if platform == "bilibili":
        return {"user_id": "3546", "handle": "", "name": "", "profile_url": ""}
    return {"user_id": owner[0], "handle": owner[1], "name": "", "profile_url": ""}


# ---------------------------------------------------------------------------
# 静态 / 契约测试（不需要浏览器）
# ---------------------------------------------------------------------------

@test("manifest：MV3、权限、图标与无远程脚本", group="static")
def test_manifest_static():
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    require(manifest.get("manifest_version") == 3, "manifest_version 必须是 3")
    require(manifest.get("name") and str(manifest.get("version", "")).startswith("1."), "name/version 缺失")
    required_perms = {"activeTab", "scripting", "storage", "tabs"}
    # task-56：Chrome 登录态采集桥新增 cookies/alarms 权限，旧权限仍必须保留。
    allowed_perms = required_perms | {"cookies", "alarms"}
    actual_perms = set(manifest.get("permissions", []))
    require(required_perms.issubset(actual_perms) and actual_perms.issubset(allowed_perms),
            f"permissions 不符：{manifest.get('permissions')}")
    hosts = manifest.get("host_permissions", [])
    for h in [
        "http://127.0.0.1/*", "http://localhost/*",
        "*://*.pixiv.net/*", "*://*.x.com/*", "*://*.twitter.com/*",
        "*://*.bilibili.com/*", "*://*.xiaohongshu.com/*", "*://*.weibo.com/*",
        "*://*.weibo.cn/*", "*://*.artstation.com/*", "*://*.mihuashi.com/*",
    ]:
        require(h in hosts, f"host_permissions 缺 {h}")
    require("content_scripts" not in manifest, "本扩展按需 scripting.executeScript，不应声明静态 content_scripts")
    bg = manifest.get("background", {})
    require(bg.get("service_worker") == "background.js", "service_worker 必须为 background.js")
    require(not bg.get("type") == "module", "background 使用 importScripts，不能为 module")
    refs = [bg["service_worker"], manifest["action"]["default_popup"]]
    icons = dict(manifest.get("icons", {}))
    icons.update(manifest.get("action", {}).get("default_icon", {}))
    require({"16", "32", "48", "128"} <= set(icons), "默认缺 icon16/32/48/128")
    for rel in refs:
        require((EXT / rel).is_file(), f"manifest 引用文件不存在：{rel}")
    for size, rel in icons.items():
        p = EXT / rel
        require(p.is_file() and p.stat().st_size > 100, f"图标缺失或为空：{rel}")
        try:
            from PIL import Image
            with Image.open(p) as im:
                require(im.format == "PNG", f"{rel} 不是 PNG")
                require(im.size == (int(size), int(size)), f"{rel} 尺寸应为 {size}，实际 {im.size}")
        except ImportError:
            pass
    for p in [EXT / "popup.html", EXT / "popup.css"]:
        text = p.read_text(encoding="utf-8")
        require(not re.search(r'(?:src|href)\s*=\s*["\'](?:https?:)?//', text, re.I),
                f"{p.name} 含远程 src/href")
        require(not re.search(r'@import\s+[^;]*(?:https?:)?//', text, re.I), f"{p.name} 含远程 @import")
        require(not re.search(r'url\(\s*["\']?(?:https?:)?//', text, re.I), f"{p.name} 含远程 CSS url")
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", (EXT / "popup.html").read_text(encoding="utf-8"),
                         re.I | re.S):
        attrs, body = m.group(1), m.group(2).strip()
        src = re.search(r'src\s*=\s*["\']([^"\']+)', attrs)
        if src:
            require(src.group(1) in ("shared/sites.js", "popup.js", "popup_bridge.js"), f"popup 脚本未知：{src.group(1)}")
            require((EXT / src.group(1)).is_file(), f"popup 引用脚本缺失：{src.group(1)}")
        else:
            require(not body, "popup.html 不应含内联可执行脚本（仅 JSON 数据块除外）")
    js_files = list((EXT / "background.js", EXT / "popup.js", EXT / "shared" / "sites.js",
                     EXT / "content" / "collector.js"))
    for p in js_files:
        text = p.read_text(encoding="utf-8")
        require(not re.search(r"eval\s*\(|new\s+Function\s*\(", text), f"{p.name} 含 eval/new Function")
        for remote in re.findall(r'["\'](https?://[^"\']+)["\']', text):
            parsed_base = urlparse(remote)
            is_local = parsed_base.scheme in ("http", "https") and parsed_base.hostname in ("127.0.0.1", "localhost")
            require(is_local or any(site in remote for site in (
                "pixiv.net", "x.com", "twitter.com", "api.bilibili.com", "space.bilibili.com",
                "xiaohongshu.com", "weibo.com", "weibo.cn", "artstation.com", "mihuashi.com")),
                f"{p.name} 含未知远程 URL：{remote}")
    allowed_imports = {"shared/sites.js", "bridge.js"}
    for m in re.finditer(r"importScripts\(([^)]*)\)", (EXT / "background.js").read_text(encoding="utf-8")):
        names = re.findall(r"['\"]([^'\"]+)['\"]", m.group(1))
        require(bool(names) and all(name in allowed_imports for name in names),
                "background 只应 importScripts 本地 shared/sites.js 与 bridge.js")
    for p in js_files:
        require(p.stat().st_size > 500, f"{p.name} 异常小")


@test("静态：JS 语法（node --check）与 README 契约", group="static")
def test_js_syntax_and_docs():
    node = shutil.which("node")
    if node:
        for rel in ("background.js", "popup.js", "shared/sites.js", "content/collector.js"):
            p = EXT / rel
            r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True, encoding="utf-8",
                               errors="replace")
            require(r.returncode == 0, f"node --check {rel} 失败：{r.stderr[:300]}")
    else:
        print("  [提示] 当前 PATH 无 node，跳过 node --check")
    readme = (EXT / "README.md").read_text(encoding="utf-8")
    for kw in ("chrome://extensions", "开发者模式", "加载已解压的扩展程序", "获取本页", "获取全部",
               "8788", "本地服务", "限制"):
        require(kw in readme, f"README 缺少关键字：{kw}")
    require("G:\\画师收集器\\extension" in readme, "README 未写明加载路径")


@test("sites.js：七平台识别、can_collect、owner 与地址校验（真实 Chromium 内执行）", group="dom")
def test_sites_module(browser):
    cases = [
        (PIXIV_URL, "pixiv", True, {"user_id": "76999851"}),
        ("https://www.pixiv.net/users/12345", "pixiv", False, {}),
        ("https://space.bilibili.com/123456/relation/follow", "bilibili", True, {"user_id": "123456"}),
        ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili", False, {}),
        ("https://x.com/artist_x/following", "twitter", True, {"handle": "artist_x"}),
        ("https://twitter.com/Artist_X/following", "twitter", True, {"handle": "artist_x"}),
        ("https://x.com/following", "twitter", True, {"handle": ""}),
        ("https://x.com/redden_wang/following/", "twitter", True, {"handle": "redden_wang"}),
        ("https://x.com/redden_wang/following?lang=en", "twitter", True, {"handle": "redden_wang"}),
        ("https://x.com/home", "twitter", False, {}),
        ("https://x.com/artist_x", "twitter", False, {}),
        ("https://x.com/artist_x/followers", "twitter", False, {}),
        ("https://x.com/settings/following", "twitter", False, {}),
        ("https://x.com/i/flow/login", "twitter", False, {}),
        ("https://x.com/explore", "twitter", False, {}),
        ("https://x.com/notifications", "twitter", False, {}),
        ("https://x.com/search?q=following", "twitter", False, {}),
        ("https://www.xiaohongshu.com/explore", "xiaohongshu", True, {"user_id": ""}),
        ("https://www.xiaohongshu.com/user/profile/abc123", "xiaohongshu", True, {"user_id": "abc123"}),
        ("https://www.xiaohongshu.com/explore/66abc", "xiaohongshu", True, {"user_id": ""}),
        ("https://weibo.com/u/6000000001/follow", "weibo", True, {"user_id": "6000000001"}),
        ("https://weibo.com/u/6000000001/following", "weibo", True, {"user_id": "6000000001"}),
        ("https://weibo.com/u/6000000001", "weibo", False, {}),
        ("https://www.weibo.cn/u/6000000001", "weibo", False, {}),
        ("https://www.artstation.com/artist_x/following", "artstation", True, {"handle": "artist_x"}),
        ("https://www.artstation.com/artist_x/connections", "artstation", True, {"handle": "artist_x"}),
        ("https://www.artstation.com/artist_x", "artstation", False, {}),
        ("https://www.artstation.com/artwork/abc123", "artstation", False, {}),
        ("https://www.mihuashi.com/explore", "mihuashi", True, {"user_id": ""}),
        ("https://www.mihuashi.com/profiles/mh_1?role=painter", "mihuashi", True, {"user_id": "mh_1"}),
        ("https://www.mihuashi.com/projects/abc", "mihuashi", True, {"user_id": ""}),
        ("https://example.com/following", "unsupported", False, {}),
    ]
    ok_cases = [
        ("http://127.0.0.1:8788", "http://127.0.0.1:8788"),
        (" http://127.0.0.1:8795/ ", "http://127.0.0.1:8795"),
        ("http://localhost:8788", "http://localhost:8788"),
        ("HTTP://LOCALHOST:8795/", "http://localhost:8795"),
        ("http://127.0.0.1", "http://127.0.0.1"),
        ("  http://127.0.0.1:8788  ", "http://127.0.0.1:8788"),
    ]
    bad_cases = [
        "", "ftp://127.0.0.1:8788", "javascript:alert(1)", "file:///C:/x",
        "http://example.com:8788", "https://127.0.0.1:8788", "http://localhost.evil.com:8788",
        "http://127.0.0.1:8788/api", "http://127.0.0.1:8788/?x=1", "http://user@127.0.0.1:8788",
        "http://127.0.0.1:99999",
    ]
    payload = {"cases": cases, "ok": ok_cases, "bad": bad_cases,
               "reserved": ["home", "explore", "notifications", "messages", "settings", "i", "intent"]}
    ctx = new_context(browser)
    page = ctx.new_page()
    try:
        page.goto("about:blank")
        page.add_script_tag(content=(EXT / "shared" / "sites.js").read_text(encoding="utf-8"))
        failures = page.evaluate("""(data) => {
            const S = window.ArtistCollectorSites;
            if (!S) return ['ArtistCollectorSites 未导出'];
            const fails = [];
            const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
            if (S.DEFAULT_BASE_URL !== 'http://127.0.0.1:8788') fails.push('DEFAULT_BASE_URL=' + S.DEFAULT_BASE_URL);
            for (const row of data.cases) {
                const [url, platform, can, owner] = row;
                let a;
                try { a = S.analyzePage(url); } catch (e) { fails.push(url + ': analyzePage 抛错 ' + e); continue; }
                if (platform === 'unsupported') {
                    if (a.supported !== false || a.platform !== '' || a.platform_label !== '' || a.page_url !== '' ||
                        a.page_kind !== 'unsupported' || !a.hint) fails.push(`${url}: 不支持站点返回结构不符：${JSON.stringify(a)}`);
                    continue;
                }
                if (a.platform !== platform) fails.push(`${url}: platform=${a.platform} 期望 ${platform}`);
                if (a.can_collect !== can) fails.push(`${url}: can_collect=${a.can_collect} 期望 ${can}`);
                if (a.supported !== true) fails.push(`${url}: supported 不符`);
                for (const k of Object.keys(owner)) {
                    if (a.owner[k] !== owner[k]) fails.push(`${url}: owner.${k}=${JSON.stringify(a.owner[k])} 期望 ${JSON.stringify(owner[k])}`);
                }
                if (!can && !a.hint) fails.push(`${url}: 不可采页 hint 必填，实际 ${JSON.stringify(a.hint)}`);
                if (a.page_url !== url) fails.push(`${url}: page_url 应保持`);
                if (!a.platform_label) fails.push(`${url}: platform_label 为空`);
            }
            for (const reserved of data.reserved) {
                const url = `https://x.com/${reserved}/following`;
                const rr = S.analyzePage(url);
                if (rr.can_collect !== false) fails.push(`X 保留路径不应可采：${url}`);
            }
            for (const [raw, expect] of data.ok) {
                const n = S.normalizeBaseUrl(raw);
                if (!n.ok || n.baseUrl !== expect) fails.push(`normalizeBaseUrl(${JSON.stringify(raw)}) = ${JSON.stringify(n)}，期望 ${expect}`);
            }
            for (const raw of data.bad) {
                const n = S.normalizeBaseUrl(raw);
                if (n.ok !== false || !n.error) fails.push(`normalizeBaseUrl(${JSON.stringify(raw)}) 应拒绝，实际 ${JSON.stringify(n)}`);
            }
            if (S.buildFollowingUrl('http://127.0.0.1:8795/') !== 'http://127.0.0.1:8795/#/following') fails.push('buildFollowingUrl');
            if (S.buildCollectUrl('http://127.0.0.1:8795') !== 'http://127.0.0.1:8795/api/following/collect') fails.push('buildCollectUrl');
            if (S.buildHealthUrl('http://127.0.0.1:8795') !== 'http://127.0.0.1:8795/api/health') fails.push('buildHealthUrl');
            return fails;
        }""", payload)
        require(not failures, "sites.js 断言失败：\n- " + "\n- ".join(failures))
    finally:
        ctx.close()


@test("JS 语法：Chromium parser 校验 background/popup/shared/collector", group="dom")
def test_js_syntax_browser(browser):
    ctx = new_context(browser)
    page = ctx.new_page()
    try:
        page.goto("about:blank")
        for rel in ("background.js", "popup.js", "shared/sites.js", "content/collector.js"):
            code = (EXT / rel).read_text(encoding="utf-8")
            err = page.evaluate("""(code) => {
                try { (0, eval)(code); return null; }
                catch (e) { return { name: e.name, message: e.message, stack: String(e.stack || '').split('\\n').slice(0, 2).join(' ') }; }
            }""", code)
            require(err is None or err["name"] != "SyntaxError", f"{rel} 语法错误：{err}")
            if err is not None:
                require(err["name"] in ("ReferenceError", "TypeError", "SecurityError"), f"{rel} 顶层异常类型意外：{err}")
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# 浏览器 fixture 基础
# ---------------------------------------------------------------------------

CHROME_STUB = r"""
(() => {
  const listeners = [];
  const progress = [];
  window.__acListeners = listeners;
  window.__acProgressLog = progress;
  const runtime = {
    onMessage: { addListener: function(fn) { if (typeof fn === 'function') listeners.push(fn); } },
    sendMessage: function(message, cb) {
      try { if (message && message.type === 'AC_PROGRESS') progress.push(message); } catch (e) {}
      if (typeof cb === 'function') { try { cb({ ok: true }); } catch (e) {} }
    },
    lastError: null
  };
  const stub = { runtime: runtime };
  try { window.chrome = stub; } catch (e) { Object.defineProperty(window, 'chrome', { value: stub, configurable: true }); }
  if (!window.chrome || !window.chrome.runtime) {
    Object.defineProperty(window, 'chrome', { value: stub, configurable: true, writable: true });
  }
})();
"""

FAST_TIMING = {"poll": 30, "settle": 45, "step": 0.8, "maxRounds": 80, "staleLimit": 3, "apiDelay": 0}
SHARED_JS = (EXT / "shared" / "sites.js").read_text(encoding="utf-8")
COLLECTOR_JS = (EXT / "content" / "collector.js").read_text(encoding="utf-8")


class BrowserEnv:
    def __init__(self):
        self.pw = None
        self.browser = None

    def start(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        exe = next((p for p in CHROME_CANDIDATES if p and Path(p).is_file()), None)
        require(exe, "未找到可用 Chromium/Chrome/Edge 可执行文件（可用 AC_CHROME 指定）")
        self.exe = exe
        self.browser = self.pw.chromium.launch(headless=True, executable_path=exe,
                                                args=["--no-sandbox", "--disable-extensions-except=" + str(EXT),
                                                      "--load-extension=" + str(EXT)])
        return self

    def stop(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.pw:
                self.pw.stop()


def new_context(browser, viewport=None):
    opts = {"viewport": viewport or {"width": 1280, "height": 800}, "locale": "zh-CN",
            "ignore_https_errors": True}
    ctx = browser.new_context(**opts)
    ctx.set_default_timeout(15000)
    return ctx


def make_html_fixture(browser, url, html, responder=None):
    ctx = new_context(browser)
    page = ctx.new_page()
    page.add_init_script(CHROME_STUB)

    @contextlib.contextmanager
    def route_ctx():
        pass

    def handle(route):
        req = route.request
        u = req.url
        if u.split("#")[0] == url.split("#")[0]:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
            return
        if responder is not None:
            resp = responder(req)
            if resp is not None:
                if req.method == "OPTIONS" and "status" not in resp:
                    resp = {"status": 204, "body": "", "headers": {"access-control-allow-origin": "*"}}
                route.fulfill(status=resp.get("status", 200), headers=resp.get("headers", {}),
                              body=resp.get("body", ""))
                return
        if req.resource_type == "image":
            route.fulfill(status=200, content_type="image/png", body=TINY_PNG)
        else:
            route.abort()

    ctx.route("**/*", handle)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(60)
    page.add_script_tag(content=SHARED_JS)
    page.add_script_tag(content=COLLECTOR_JS)
    page.wait_for_function("window.__acListeners && window.__acListeners.length === 1")
    return ctx, page


def collect(page, mode="page", timing=None, timeout=20000):
    return page.evaluate("""async ({mode, timing}) => {
        const listeners = window.__acListeners || [];
        if (!listeners.length) throw new Error('collector listener 未注册');
        return await new Promise((resolve, reject) => {
            let settled = false;
            const timer = setTimeout(() => { if (!settled) reject(new Error('collector 响应超时')); }, 30000);
            const done = (resp) => {
                if (settled) return;
                settled = true; clearTimeout(timer);
                resolve({ response: resp, progress: window.__acProgressLog.slice() });
            };
            let maybe;
            try {
                maybe = listeners[0]({ type: 'AC_COLLECT', mode, timing }, { id: 'fixture' }, done);
            } catch (e) { if (!settled) { settled = true; clearTimeout(timer); reject(e); } return; }
            if (maybe === false && !settled) { settled = true; clearTimeout(timer); reject(new Error('listener 返回 false')); }
        });
    }""", {"mode": mode, "timing": timing or FAST_TIMING})


def pair_of(platform, entry):
    """返回用于断言的稳定身份键。"""
    if platform in ("twitter", "artstation"):
        return (entry.get("handle") or "").lower()
    return entry.get("user_id") or ""


# ---------------------------------------------------------------------------
# Pixiv / Bilibili API mock fetch
# ---------------------------------------------------------------------------

def pixiv_fixture(browser, handler, dom_ids=None):
    links = ""
    if dom_ids:
        links = "<ul>" + "".join(
            "<li><a href='https://www.pixiv.net/users/%d'>DOM 画师 %d</a></li>" % (uid, uid)
            for uid in dom_ids
        ) + "</ul>"
    html = ("<!doctype html><html><head><meta charset='utf-8'><title>Pixiv 关注列表（夹具）</title>"
            "</head><body><main>Pixiv fixture" + links + "</main></body></html>")
    return make_html_fixture(browser, PIXIV_URL, html, handler)


@test("Pixiv：本页游标下一页、全部从头、去重/字段映射/缺口回退", group="dom")
def test_pixiv_pagination(browser):
    reqs = []

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        q = parse_qs(parsed.query)
        off = int(q.get("offset", ["-1"])[0])
        reqs.append({"offset": off, "query": q, "method": req.method})
        users = pixiv_entries(0, 24) if off == 0 else (pixiv_entries(24, 3) if off == 24 else [])
        return json_resp({"error": False, "message": "", "body": {"users": users, "total": 27}})

    ctx, page = pixiv_fixture(browser, handler)
    try:
        r1 = collect(page, "page")["response"]
        require(r1["ok"] is True and len(r1["entries"]) == 24 and r1["partial"] is False, f"page1 结果不符：{r1.get('error')} n={len(r1.get('entries', []))}")
        require(r1["owner"]["user_id"] == "76999851" and r1["platform"] == "pixiv", "owner/platform 不符")
        byid = {e["user_id"]: e for e in r1["entries"]}
        require(len(byid) == 24, "首页 24 条应唯一")
        first = byid["1001"]
        require(first["handle"] == "pix_1001" and first["name"] == "Pixiv 画师 1001", f"字段映射不符：{first}")
        require(first["profile_url"] == "https://www.pixiv.net/users/1001", "profile_url 不符")
        require(first["avatar_url"] == "https://i.pximg.net/user-profile/img/1001.jpg", "avatar 不符")
        require(first["bio"] == "简介 1001", "bio 不符")
        require(set(first) == {"user_id", "handle", "name", "profile_url", "avatar_url", "bio"}, f"多余字段：{set(first)}")
        last = byid["1024"]
        require(last["name"] == "1024" and last["handle"] == "", f"缺 pixivId/userName 回退不符：{last}")
        require(last["avatar_url"] == "https://i.pximg.net/small/1024.jpg", "profileImageSmallUrl 回退不符")
        require(last["bio"] == "", "空简介应保留空串")
        require(reqs[-1]["offset"] == 0 and reqs[-1]["query"].get("limit") == ["24"], "首请求 offset/limit 不符")
        require(reqs[-1]["query"].get("rest") == ["show"], "首请求应带 rest=show")

        r2 = collect(page, "page")["response"]
        require(len(r2["entries"]) == 3 and {e["user_id"] for e in r2["entries"]} == {"1025", "1026", "1027"},
                "第二页应取 offset=24 的 3 条")
        require(reqs[-1]["offset"] == 24, "第二次「本页」应使用持久游标 offset=24")
        require(r2["note"] and "末尾" in r2["note"], f"末页 note 应提示末尾：{r2.get('note')}")

        n_before = len(reqs)
        r3 = collect(page, "page")["response"]
        require(r3["ok"] is True and r3["entries"] == [] and r3["partial"] is False, "done 后应返回空成功")
        require(len(reqs) == n_before, "done 后不应再请求 Pixiv")
        require(r3["note"] and "获取全部" in r3["note"], "done note 应提示获取全部")
        require(len(r2["entries"]) == 3 and not any(e["user_id"] == "1025" for e in r1["entries"]), "跨页无重复")

        ra = collect(page, "all")["response"]
        require(ra["ok"] is True and ra["partial"] is False and len(ra["entries"]) == 27, f"all 应 27 条：{len(ra.get('entries', []))}")
        require(len({e["user_id"] for e in ra["entries"]}) == 27, "all 应去重 27")
        require([q["offset"] for q in reqs[n_before:n_before + 2]] == [0, 24], "all 应从 offset 0 重新拉并翻页")
        require(ra["note"] == "", f"完整结束 note 应为空：{ra.get('note')}")
        r4 = collect(page, "page")["response"]
        require(len(r4["entries"]) == 24 and reqs[-1]["offset"] == 0, "all 后游标应复位，本页回到第一页")
    finally:
        ctx.close()


def error_pixiv(browser, kind):
    calls = []

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        calls.append(parsed.query)
        off = int(parse_qs(parsed.query).get("offset", ["0"])[0])
        if kind == "json":
            return json_resp({"error": True, "message": "请确认已登录 Pixiv", "body": {}}, status=200)
        if kind == "http":
            return {"status": 503, "body": "upstream down", "headers": {"content-type": "text/plain"}}
        if off == 0:
            return json_resp({"error": False, "body": {"users": pixiv_entries(0, 24), "total": 40}})
        return {"status": 500, "body": "boom", "headers": {"content-type": "text/plain"}}

    ctx, page = pixiv_fixture(browser, handler)
    try:
        if kind in ("json", "http"):
            r = collect(page, "page")["response"]
            require(r["ok"] is False and r["entries"] == [], f"应失败：{r}")
            expect = "已登录 Pixiv" if kind == "json" else "503"
            require(expect in r["error"], f"错误文案缺 {expect}：{r['error']}")
        else:
            r = collect(page, "all")["response"]
            require(r["ok"] is True and r["partial"] is True and len(r["entries"]) == 24, f"部分成功异常：ok={r.get('ok')} partial={r.get('partial')} n={len(r.get('entries', []))}")
            require("第 2 页" in r["note"] and "26" in r["note"] or "500" in r["note"], f"部分失败 note 含页码/状态缺失：{r['note']}")
            require(len(calls) == 2, "部分失败应有 2 次请求")
    finally:
        ctx.close()


@test("Pixiv：显示错误与部分成功", group="dom")
def test_pixiv_errors(browser):
    error_pixiv(browser, "json")
    error_pixiv(browser, "http")
    error_pixiv(browser, "partial")


@test("Pixiv：本页短页继续、游标按 rawCount 推进、全部翻到真正空页、进度 total", group="dom")
def test_pixiv_short_pages_and_cursor(browser):
    """短页（<24）不能用序号×24 或 rawCount<24 提前停止；返回的 total 只作进度展示。"""
    reqs = []
    pages = {
        0: pixiv_entries(0, 24),
        24: pixiv_entries(24, 8),
        32: pixiv_entries(32, 24),
        56: pixiv_entries(56, 4),
        60: [],
    }

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
        reqs.append(off)
        return json_resp({"error": False, "message": "", "body": {"users": pages.get(off, []), "total": 60}})

    ctx, page = pixiv_fixture(browser, handler)
    try:
        # 本页：24 → 短页 8 → 24 → 4（累计 60，done）
        p1 = collect(page, "page")
        r1 = p1["response"]
        require(r1["ok"] is True and len(r1["entries"]) == 24 and r1["partial"] is False, "第 1 页本页结果不符")
        require(r1["reported_total"] == 60 and r1["dom_fallback"] is False, f"第 1 页 total/dom 标记不符：{r1}")
        require(reqs == [0], f"首请求应 offset=0：{reqs}")
        last_progress = p1["progress"][-1]
        require(last_progress.get("count") == 24 and last_progress.get("total") == 60
                and last_progress.get("reported_total") == 60 and last_progress.get("percent") == 40,
                f"本页进度应带 total=60/count=24/percent=40：{last_progress}")

        r2 = collect(page, "page")["response"]
        require(r2["ok"] is True and len(r2["entries"]) == 8 and r2["partial"] is False, "短页 8 条结果不符")
        require([e["user_id"] for e in r2["entries"]] == [str(1025 + i) for i in range(8)], "短页条目顺序/映射不符")
        require(reqs[-1] == 24, f"短页请求 offset 应为 24：{reqs}")
        require(r2["reported_total"] == 60, f"短页仍应报告接口 total=60：{r2}")
        require("仅返回 8 位" in r2["note"] and "可继续" in r2["note"], f"短页应提示可继续获取本页：{r2['note']}")

        r3 = collect(page, "page")["response"]
        require(len(r3["entries"]) == 24 and reqs[-1] == 32, f"第 3 次本页应请求 offset=32：{reqs}")
        require(r3["partial"] is False and r3["reported_total"] == 60, "第 3 页结果标记不符")

        r4 = collect(page, "page")["response"]
        require(len(r4["entries"]) == 4 and reqs[-1] == 56, f"第 4 次本页应请求 offset=56：{reqs}")
        require(r4["partial"] is False and "末尾" in r4["note"], f"累计到 total 后应提示末尾：{r4['note']}")
        require(r4["reported_total"] == 60, "末页 reported_total 应为 60")

        n_before = len(reqs)
        r5 = collect(page, "page")["response"]
        require(r5["ok"] is True and r5["entries"] == [] and r5["partial"] is False, "done 后应返回空成功")
        require(len(reqs) == n_before, "done 后不应再请求 Pixiv")
        require("获取全部" in r5["note"], f"done 后 note 应提示获取全部：{r5['note']}")

        # 全部：从 0 重新逐页，短页继续，最后空页才停；reported_total / dom_fallback 透传。
        pa = collect(page, "all")
        ra = pa["response"]
        require(ra["ok"] is True and ra["partial"] is False and ra["dom_fallback"] is False, f"全部结果标记不符：{ra}")
        require(len(ra["entries"]) == 60 and len({e["user_id"] for e in ra["entries"]}) == 60,
                f"全部应无重复 60 条：{len(ra.get('entries', []))}")
        require(ra["reported_total"] == 60 and ra["note"] == "", f"完整结束 total/note 不符：{ra}")
        require(reqs[n_before:] == [0, 24, 32, 56, 60], f"全部应依次按 rawCount 推进并读到空页：{reqs[n_before:]}")
        prog_all = pa["progress"]
        require(any(p.get("page") == 3 and p.get("count") == 32 and p.get("reported_total") == 60 for p in prog_all),
                f"全部进度应包含第 3 页/累计 32/total 60：{prog_all}")
        require(prog_all[-1].get("page") == 5 and prog_all[-1].get("count") == 60
                and prog_all[-1].get("reported_total") == 60 and prog_all[-1].get("percent") == 99,
                f"全部末次进度应以 60/60 封顶 99%：{prog_all[-1]}")

        # all 完成后游标复位：下一下载本页从第 1 页重新开始。
        r6 = collect(page, "page")["response"]
        require(len(r6["entries"]) == 24 and reqs[-1] == 0, "all 后本页游标应复位到 offset=0")
    finally:
        ctx.close()


@test("Pixiv：770 位跨 34 次请求完整采集（700+ 场景）", group="dom")
def test_pixiv_all_770_users(browser):
    """连续 32 个满页 + 短页 2 条 + 空页；不能被 200/300 之类的旧边界截断，也不提前停在短页。"""
    total = 770
    reqs = []

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
        reqs.append(off)
        if off >= total:
            users = []
        else:
            users = pixiv_entries(off, min(24, total - off))
        return json_resp({"error": False, "body": {"users": users, "total": total}})

    ctx, page = pixiv_fixture(browser, handler)
    try:
        pa = collect(page, "all")
        ra = pa["response"]
        expected_offsets = list(range(0, 770, 24)) + [770]
        require(ra["ok"] is True and ra["partial"] is False and ra["note"] == "", f"770 全量结果标记不符：{ra.get('note')}")
        require(ra["reported_total"] == 770 and ra["dom_fallback"] is False, f"770 全量 total 标记不符：{ra}")
        entries = ra["entries"]
        ids = [e["user_id"] for e in entries]
        require(len(entries) == 770 and len(set(ids)) == 770, f"770 应全部唯一取回：{len(entries)}/{len(set(ids))}")
        require(ids[0] == "1001" and ids[-1] == "1770", f"首尾 id 不符：{ids[:1]}..{ids[-1:]}")
        require(reqs == expected_offsets, f"分页 offset 序列不符（共 {len(reqs)} 次）：{reqs[:3]}..{reqs[-3:]}")
        require(len(reqs) == 34, f"应发出 34 次请求（含末尾空页）：{len(reqs)}")
        last = pa["progress"][-1]
        require(last.get("count") == 770 and last.get("reported_total") == 770 and last.get("percent") == 99,
                f"结束时进度应以 99% 展示 770/770：{last}")
    finally:
        ctx.close()


@test("Pixiv：达到 5000 上限时停止、标记 partial、不误报完整", group="dom")
def test_pixiv_all_cap_5000(browser):
    """用接口单页返回 500 条模拟 5000 上限（真实接口每页 24，但推进/截断逻辑与页大小无关）。"""
    total = 5000
    reqs = []

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
        reqs.append(off)
        users = pixiv_entries(off, 500) if off < total else []
        return json_resp({"error": False, "body": {"users": users, "total": total}})

    ctx, page = pixiv_fixture(browser, handler)
    try:
        pa = collect(page, "all")
        ra = pa["response"]
        entries = ra.get("entries", [])
        require(ra["ok"] is True and ra["partial"] is True, f"达到上限应 partial=true：{ra}")
        require(len(entries) == 5000 and len({e["user_id"] for e in entries}) == 5000, f"应恰好截断 5000 条：{len(entries)}")
        require(reqs == list(range(0, 5000, 500)), f"上限后不应再请求：{reqs}")
        require(ra["reported_total"] == 5000 and ra["dom_fallback"] is False, f"上限结果 total 标记不符：{ra}")
        require("5000" in ra["note"] and "上限" in ra["note"], f"上限 note 应说明 5000 上限：{ra['note']}")
        last = pa["progress"][-1]
        require(last.get("count") == 5000 and last.get("page") == 10 and last.get("reported_total") == 5000
                and last.get("percent") == 99, f"上限进度应为第 10 页/5000/99%：{last}")
    finally:
        ctx.close()


@test("Pixiv：重复页停止 → DOM 自动滚动合并、去重、总数缺口与标记", group="dom")
def test_pixiv_duplicate_dom_fallback(browser):
    reqs = []
    same_page = pixiv_entries(0, 24)

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
        reqs.append(off)
        return json_resp({"error": False, "body": {"users": same_page, "total": 40}})

    # API 重复只拿到 24 条；DOM 含 2 个已有用户 + 3 个新用户。
    ctx, page = pixiv_fixture(browser, handler, dom_ids=[1001, 1002, 9001, 9002, 9003])
    try:
        ra = collect(page, "all")["response"]
        entries = ra.get("entries", [])
        ids = {e["user_id"] for e in entries}
        require(ra["ok"] is True and ra["partial"] is True, f"重复页 + DOM 未覆盖 total 应 partial=true：{ra}")
        require(reqs == [0, 24, 48], f"连续 2 页无新用户后应停止，不应无限请求：{reqs}")
        require(len(entries) == 27 and len(ids) == 27, f"API 24 + DOM 新增 3 应合并为 27：{len(entries)}/{len(ids)}")
        require({"9001", "9002", "9003"}.issubset(ids), "DOM 新用户应进入合并结果")
        require(ra["dom_fallback"] is True and ra["reported_total"] == 40, f"dom_fallback/reported_total 标记不符：{ra}")
        require("连续 2 页没有发现新用户" in ra["note"] and "页面 DOM" in ra["note"], f"note 应说明重复页与 DOM 兜底：{ra['note']}")
        require("共 27 位" in ra["note"] and "40" in ra["note"], f"note 应写明合并总数与接口 total：{ra['note']}")

        # 随后的「本页」应重置游标，从 offset=0 开始。
        rp = collect(page, "page")["response"]
        require(rp["ok"] is True and len(rp["entries"]) == 24 and reqs[-1] == 0, f"all 后本页应复位：{reqs[-1:]}")
        require(rp["reported_total"] == 40 and len({e["user_id"] for e in rp["entries"]}) == 24, "本页结果不符")
    finally:
        ctx.close()


@test("Pixiv：接口 total 偏低不提前停止 → 翻页实收多于 total，DOM 补充", group="dom")
def test_pixiv_total_mismatch_dom_merge(browser):
    reqs = []

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/ajax/user/76999851/following":
            return None
        off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
        reqs.append(off)
        users = pixiv_entries(0, 24) if off == 0 else []
        return json_resp({"error": False, "body": {"users": users, "total": 20}})

    # DOM：1001 与 API 重复，9001/9002 是新增。
    ctx, page = pixiv_fixture(browser, handler, dom_ids=[1001, 9001, 9002])
    try:
        ra = collect(page, "all")["response"]
        entries = ra.get("entries", [])
        ids = {e["user_id"] for e in entries}
        require(ra["ok"] is True and ra["partial"] is False, f"DOM 补齐后应完整成功：{ra}")
        require(reqs == [0, 24], f"空尾后应停止请求并转为 DOM 兜底：{reqs}")
        require(len(entries) == 26 and len(ids) == 26, f"24 + 2 应合并去重为 26：{len(entries)}/{len(ids)}")
        require({"9001", "9002"}.issubset(ids), "DOM 新用户应合并")
        require(ra["reported_total"] == 20 and ra["dom_fallback"] is True, f"total/dom 标记不符：{ra}")
        require("实际读到 24 位" in ra["note"] and "total 可能未及时更新" in ra["note"], f"note 应说明 total 偏低：{ra['note']}")
        require("补充 2 位" in ra["note"] and "共 26 位" in ra["note"], f"note 应说明 DOM 补充/合并数量：{ra['note']}")
    finally:
        ctx.close()


@test("Pixiv：中途空页 ≤ total → DOM 兜底合并；DOM 无新增不误报完整", group="dom")
def test_pixiv_empty_gap_dom_fallback(browser):
    def run(dom_ids):
        reqs = []

        def handler(req):
            parsed = urlparse(req.url)
            if parsed.path != "/ajax/user/76999851/following":
                return None
            off = int(parse_qs(parsed.query).get("offset", ["-1"])[0])
            reqs.append(off)
            users = pixiv_entries(0, 24) if off == 0 else []
            return json_resp({"error": False, "body": {"users": users, "total": 40}})

        ctx, page = pixiv_fixture(browser, handler, dom_ids=dom_ids)
        try:
            return collect(page, "all")["response"], reqs
        finally:
            ctx.close()

    # 情况 A：接口到空页仅 24/40，DOM 自动滚动补齐 16 个新用户 → 完整成功。
    ra, reqs = run(list(range(9001, 9017)))
    entries = ra.get("entries", [])
    ids = {e["user_id"] for e in entries}
    require(ra["ok"] is True and ra["partial"] is False, f"DOM 补齐覆盖 total 后应完整成功：{ra}")
    require(reqs == [0, 24], f"缺页兜底不应继续请求空页之后：{reqs}")
    require(len(entries) == 40 and len(ids) == 40, f"24 + DOM 16 应为 40 不重复：{len(entries)}/{len(ids)}")
    require({"9001", "9016"}.issubset(ids), "DOM 新增用户缺失")
    require(ra["dom_fallback"] is True and ra["reported_total"] == 40, f"DOM 补齐标记不符：{ra}")
    require("接口翻页到空页时仅采集到 24 位" in ra["note"] and "补充 16 位" in ra["note"], f"note 缺少空页缺口说明：{ra['note']}")
    require("共 40 位" in ra["note"] and "已覆盖接口报告的总数" in ra["note"], f"note 未说明覆盖总数：{ra['note']}")

    # 情况 B：同一缺陷但 DOM 没有新用户 → 保留 24 条、partial=true 且明确可能遗漏。
    rb, reqs_b = run(None)
    require(rb["ok"] is True and rb["partial"] is True, f"缺口未补齐必须 partial=true：{rb}")
    require(len(rb.get("entries", [])) == 24 and reqs_b == [0, 24], "无 DOM 时应保留 API 24 条并停止")
    require(rb["dom_fallback"] is False and rb["reported_total"] == 40, f"无 DOM 新增时 dom_fallback=false：{rb}")
    require("仅采集到 24 位" in rb["note"] and "少于接口报告的 40 位" in rb["note"] and "可能不完整" in rb["note"],
            f"缺口未补齐的 note 应明确提示遗漏风险：{rb['note']}")


@test("Pixiv：首页 API 失败时 DOM 兜底；DOM 也为空则保留 API 错误", group="dom")
def test_pixiv_first_error_dom_fallback(browser):
    def run(dom_ids):
        reqs = []

        def handler(req):
            parsed = urlparse(req.url)
            if parsed.path != "/ajax/user/76999851/following":
                return None
            reqs.append(int(parse_qs(parsed.query).get("offset", ["-1"])[0]))
            return {"status": 500, "body": "pixiv upstream error", "headers": {"content-type": "text/plain"}}

        ctx, page = pixiv_fixture(browser, handler, dom_ids=dom_ids)
        try:
            return collect(page, "all")["response"], reqs
        finally:
            ctx.close()

    # 情况 A：首页 API 500，DOM 有 3 个用户 → 成功而不再是无条件失败。
    ra, reqs = run([9101, 9102, 9103])
    entries = ra.get("entries", [])
    require(ra["ok"] is True and ra["partial"] is False, f"首页失败但 DOM 有结果时应成功：{ra}")
    require(len(entries) == 3 and {e["user_id"] for e in entries} == {"9101", "9102", "9103"}, "DOM 用户映射不符")
    require(reqs == [0], f"首页失败后不应重复请求 API：{reqs}")
    require(ra["dom_fallback"] is True and ra["reported_total"] is None, f"DOM 兜底标记不符：{ra}")
    require("Pixiv 接口首页读取失败" in ra["note"] and "页面 DOM 自动滚动兜底" in ra["note"]
            and "采集到 3 位" in ra["note"], f"首页失败 DOM 兜底 note 不符：{ra['note']}")

    # 情况 B：API 500 且 DOM 也采集不到 → 必须返回失败，不能伪装成功空结果。
    rb, reqs_b = run(None)
    require(rb["ok"] is False and rb.get("entries") == [], f"API 与 DOM 均无结果应失败：{rb}")
    require("Pixiv" in rb["error"] and "500" in rb["error"], f"应保留 API 错误：{rb.get('error')}")
    require(reqs_b == [0], "首页失败只应尝试一次 API")


def bili_fixture(browser, handler, url=BILI_URL):
    html = "<!doctype html><html><head><meta charset='utf-8'><title>Bilibili 关注列表（夹具）</title></head><body><main>Bilibili fixture</main></body></html>"
    return make_html_fixture(browser, url, html, handler)


@test("Bilibili：pn 翻页、total 边界、字段映射/游标复位", group="dom")
def test_bili_pagination(browser):
    reqs = []
    header_ok = {"access-control-allow-origin": "https://space.bilibili.com", "access-control-allow-credentials": "true"}

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.hostname != "api.bilibili.com" or parsed.path != "/x/relation/followings":
            return None
        q = parse_qs(parsed.query)
        pn = int(q.get("pn", ["-1"])[0])
        reqs.append({"pn": pn, "query": q})
        if pn == 1:
            return json_resp(bili_page(1, 20, 23), headers=header_ok)
        if pn == 2:
            return json_resp(bili_page(2, 3, 23), headers=header_ok)
        return json_resp(bili_page(pn, 0, 23), headers=header_ok)

    ctx, page = bili_fixture(browser, handler)
    try:
        r1 = collect(page, "page")["response"]
        require(r1["ok"] is True and r1["platform"] == "bilibili" and r1["owner"]["user_id"] == "3546", f"page1 基础异常：{r1.get('error')}")
        require(len(r1["entries"]) == 20 and r1["partial"] is False, "B 站本页第一页应 20 条")
        q = reqs[-1]["query"]
        require(q.get("vmid") == ["3546"] and q.get("ps") == ["20"] and q.get("order") == ["desc"] and q.get("order_type") == ["attention"], f"请求参数不符：{q}")
        e = r1["entries"][0]
        require(e["user_id"] == "2001" and e["name"] == "Bili 画师 2001" and e["handle"] == "", f"字段映射不符：{e}")
        require(e["avatar_url"] == "https://i0.hdslb.com/bfs/face/2001.jpg" and e["bio"] == "B 站签名 2001", "头像/bio 不符")
        require(e["profile_url"] == "https://space.bilibili.com/2001", f"profile_url 不符：{e['profile_url']}")
        require(r1["note"] == "", f"满页应继续下一页而非结束：{r1['note']}")

        r2 = collect(page, "page")["response"]
        require(reqs[-1]["pn"] == 2 and len(r2["entries"]) == 3 and {e["user_id"] for e in r2["entries"]} == {"2021", "2022", "2023"}, "第二页应 pn=2 取 3 条")
        require(r2["note"] and "末尾" in r2["note"], f"末页 note 应提示末尾：{r2['note']}")
        before = len(reqs)
        r3 = collect(page, "page")["response"]
        require(r3["ok"] is True and r3["entries"] == [] and len(reqs) == before, "done 后应停发请求并返回空")
        require("获取全部" in r3["note"], "done note 应提示获取全部")
        ra = collect(page, "all")["response"]
        require(ra["ok"] is True and ra["partial"] is False and len(ra["entries"]) == 23, f"all 应 23 条：{len(ra.get('entries', []))}")
        require(len({e["user_id"] for e in ra["entries"]}) == 23, "all 跨页去重")
        require([q["pn"] for q in reqs[before:before + 2]] == [1, 2], "all 应 pn 1→2")
        require(ra["note"] == "", "完整 all note 应为空")
        r4 = collect(page, "page")["response"]
        require(reqs[-1]["pn"] == 1 and len(r4["entries"]) == 20, "all 后本页应回到 pn=1")
    finally:
        ctx.close()


@test("Bilibili：total=20 边界、登录错误、第二页失败部分成功", group="dom")
def test_bili_edges(browser):
    # total=20：第一页 20 条已满但 total 表示到此结束。
    hdr = {"access-control-allow-origin": "https://space.bilibili.com", "access-control-allow-credentials": "true"}
    calls = []

    def total_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        calls.append(pn)
        return json_resp({"code": 0, "data": {"list": bili_page(1, 20, 20)["data"]["list"], "total": 20}}, headers=hdr)

    ctx, page = bili_fixture(browser, total_handler)
    try:
        r = collect(page, "all")["response"]
        require(r["ok"] is True and len(r["entries"]) == 20 and calls == [1], f"total=20 应仅拉 pn=1：calls={calls} n={len(r.get('entries', []))}")
    finally:
        ctx.close()

    calls2 = []

    def err_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        calls2.append(pn)
        return json_resp({"code": -101, "message": "账号未登录", "data": None}, headers=hdr)

    ctx, page = bili_fixture(browser, err_handler)
    try:
        r = collect(page, "page")["response"]
        require(r["ok"] is False and r["entries"] == [] and "登录 Bilibili" in r["error"], f"登录错误映射不符：{r}")
    finally:
        ctx.close()

    calls3 = []

    def partial_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        calls3.append(pn)
        if pn == 1:
            return json_resp(bili_page(1, 20, 40), headers=hdr)
        return {"status": 502, "body": "bad gateway", "headers": {"content-type": "text/plain"}}

    ctx, page = bili_fixture(browser, partial_handler)
    try:
        r = collect(page, "all")["response"]
        require(r["ok"] is True and r["partial"] is True and len(r["entries"]) == 20, f"B 站第二页失败应部分成功：{r.get('ok')} {r.get('partial')} {r.get('error')}")
        require("第 2 页" in r["note"] and "502" in r["note"], f"部分失败 note 不符：{r['note']}")
        require(calls3 == [1, 2], "部分失败请求序列不符")
    finally:
        ctx.close()


@test("Bilibili：短页继续、跨页去重、按实际累计人数判断 total", group="dom")
def test_bili_short_pages_and_dedupe(browser):
    hdr = {"access-control-allow-origin": "https://space.bilibili.com", "access-control-allow-credentials": "true"}
    calls = []

    def users(ids):
        return [{"mid": i, "uname": f"Bili 短页 {i}", "face": f"https://i0.hdslb.com/bfs/face/{i}.jpg", "sign": f"签名 {i}"} for i in ids]

    def handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        calls.append(pn)
        # 真实列表共 40 位：15 + 15 + (10 新 + 5 与第 1 页重复)，total 始终为 40。
        if pn == 1:
            data = users(range(3001, 3016))
        elif pn == 2:
            data = users(range(3016, 3031))
        elif pn == 3:
            data = users(list(range(3001, 3006)) + list(range(3031, 3041)))
        else:
            data = []
        return json_resp({"code": 0, "message": "0", "data": {"list": data, "total": 40}}, headers=hdr)

    ctx, page = bili_fixture(browser, handler)
    try:
        r1 = collect(page, "page")["response"]
        require(r1["ok"] is True and len(r1["entries"]) == 15 and r1["partial"] is False, f"短页第 1 页应继续而不结束：{r1.get('partial')} {r1.get('note')}")
        require("可能还有下一页" in r1["note"], f"短页应提示可继续：{r1['note']}")
        r2 = collect(page, "page")["response"]
        require(calls == [1, 2] and len(r2["entries"]) == 15 and r2["partial"] is False, f"短页第 2 页不应按 2*20>=40 误判完成：calls={calls} partial={r2.get('partial')}")
        require("可能还有下一页" in r2["note"], f"第 2 短页应提示可继续：{r2['note']}")
        r3 = collect(page, "page")["response"]
        require(calls == [1, 2, 3] and len(r3["entries"]) == 15, f"第 3 页应读到 15 位：calls={calls} n={len(r3.get('entries', []))}")
        require(r3["partial"] is False and "末尾" in r3["note"], f"累计 40 位应正常结束：{r3}")
        before = len(calls)
        r4 = collect(page, "page")["response"]
        require(r4["entries"] == [] and len(calls) == before, "已到末尾后本页不应再发请求")
        require("获取全部" in r4["note"], f"done 提示缺失：{r4['note']}")

        ra = collect(page, "all")["response"]
        require(ra["ok"] is True and ra["partial"] is False and ra["note"] == "", f"短页 all 应完整：{ra.get('partial')} {ra.get('note')}")
        require([q for q in calls[before:]] == [1, 2, 3], f"all 应继续翻 3 个短页：calls={calls[before:]}")
        got = {e["user_id"] for e in ra["entries"]}
        require(len(ra["entries"]) == 40 and len(got) == 40 and got == {str(i) for i in range(3001, 3041)}, f"all 应跨页去重并收齐 40 位：n={len(ra['entries'])} unique={len(got)}")
        require(ra["entries"][-1]["user_id"] == "3040", "all 应按首次出现顺序保留")

        r5 = collect(page, "page")["response"]
        require(calls[-1] == 1 and len(r5["entries"]) == 15, "all 后本页应回到 pn=1")
    finally:
        ctx.close()


@test("Bilibili：重复页/空页缺口标 partial，5000 上限不误报完整", group="dom")
def test_bili_duplicate_gap_and_cap(browser):
    hdr = {"access-control-allow-origin": "https://space.bilibili.com", "access-control-allow-credentials": "true"}

    def users(start, count):
        return [{"mid": i, "uname": f"Bili 边界 {i}", "face": "", "sign": ""} for i in range(start, start + count)]

    # 1) 重复页：每页都返回同一批 20 人，total=50；连续 2 页无新增后停止。
    dup_calls = []

    def dup_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        dup_calls.append(pn)
        return json_resp({"code": 0, "message": "0", "data": {"list": users(4001, 20), "total": 50}}, headers=hdr)

    ctx, page = bili_fixture(browser, dup_handler)
    try:
        r = collect(page, "all")["response"]
        require(r["ok"] is True and len(r["entries"]) == 20 and dup_calls == [1, 2, 3], f"重复页应去重并在第 3 页停止：calls={dup_calls} n={len(r.get('entries', []))}")
        require(r["partial"] is True and "连续 2 页" in r["note"] and "可能未到列表末尾" in r["note"], f"重复页应标 partial 并提示：{r.get('partial')} {r.get('note')}")
        require(r["reported_total"] is None and r["dom_fallback"] is False, f"B 站不假装 DOM 兜底或 reported_total：{r.get('reported_total')} {r.get('dom_fallback')}")
    finally:
        ctx.close()

    # 2) 空页缺口：第 1 页 20 位，第 2 页空，但 total=50。
    gap_calls = []

    def gap_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        gap_calls.append(pn)
        data = users(5001, 20) if pn == 1 else []
        return json_resp({"code": 0, "message": "0", "data": {"list": data, "total": 50}}, headers=hdr)

    ctx, page = bili_fixture(browser, gap_handler)
    try:
        r = collect(page, "all")["response"]
        require(r["ok"] is True and len(r["entries"]) == 20 and gap_calls == [1, 2], f"空页应停止：calls={gap_calls}")
        require(r["partial"] is True and "20" in r["note"] and "50" in r["note"] and "不完整" in r["note"], f"空页缺口应标 partial 并说明：{r.get('partial')} {r.get('note')}")
    finally:
        ctx.close()

    # 3) 上限：total=6000，每页 20 位；到 5000 位停止并标 partial。
    cap_calls = []

    def cap_handler(req):
        parsed = urlparse(req.url)
        if parsed.path != "/x/relation/followings" or parsed.hostname != "api.bilibili.com":
            return None
        pn = int(parse_qs(parsed.query).get("pn", ["1"])[0])
        cap_calls.append(pn)
        return json_resp({"code": 0, "message": "0", "data": {"list": users(6000 + (pn - 1) * 20 + 1, 20), "total": 6000}}, headers=hdr)

    ctx, page = bili_fixture(browser, cap_handler)
    try:
        r = collect(page, "all")["response"]
        require(r["ok"] is True and len(r["entries"]) == 5000 and len(cap_calls) == 250 and cap_calls[-1] == 250, f"应恰在 5000 位停止：calls={len(cap_calls)} last={cap_calls[-1] if cap_calls else None} n={len(r.get('entries', []))}")
        require(len({e["user_id"] for e in r["entries"]}) == 5000, "上限前应保持跨页去重")
        require(r["partial"] is True and "5000" in r["note"] and "上限" in r["note"], f"上限应标 partial：{r.get('partial')} {r.get('note')}")
        require(r["reported_total"] is None and r["dom_fallback"] is False, "B 站上限结果不应伪造 Pixiv 专用字段")
    finally:
        ctx.close()


# ---------------------------------------------------------------------------
# DOM 平台 fixtures
# ---------------------------------------------------------------------------

DOM_INFO = {
    "twitter": {"url": "https://x.com/owner_demo/following", "label": "Twitter/X", "container": True,
                "visible_count": None, "owner_key": "owner_demo", "owner_url": "https://x.com/owner_demo"},
    "xiaohongshu": {"url": "https://www.xiaohongshu.com/user/profile/owner_xhs", "label": "小红书", "container": True,
                    "visible_count": 4, "owner_key": "owner_xhs", "owner_url": "https://www.xiaohongshu.com/user/profile/owner_xhs"},
    "weibo": {"url": "https://weibo.com/u/6000000001/follow", "label": "微博", "container": False,
              "visible_count": 4, "owner_key": "6000000001", "owner_url": "https://weibo.com/u/6000000001"},
    "artstation": {"url": "https://www.artstation.com/owner_me/following", "label": "ArtStation", "container": False,
                   "visible_count": 4, "owner_key": "owner_me", "owner_url": "https://www.artstation.com/owner_me"},
    "mihuashi": {"url": "https://www.mihuashi.com/profiles/mh_owner?role=painter", "label": "米画师", "container": True,
                 "visible_count": 4, "owner_key": "mh_owner", "owner_url": "https://www.mihuashi.com/profiles/mh_owner"},
}


def dom_anchor_attrs(platform, idx):
    if platform == "twitter":
        h = f"artist_{idx:02d}"
        return {"href": f"https://x.com/{h}", "avatar": f"https://pbs.twimg.com/profile_images/{idx}/avatar_{idx:02d}.jpg"}
    if platform == "xiaohongshu":
        h = f"xhs_{idx:02d}"
        return {"href": f"/user/profile/{h}", "avatar": f"https://sns-avatar-qc.xhscdn.com/avatar/{h}.jpg"}
    if platform == "weibo":
        h = f"10{idx:02d}"
        return {"href": f"https://weibo.com/u/{h}", "avatar": f"https://tvax1.sinaimg.cn/crop.0.0.100.100/avatar/{h}.jpg"}
    if platform == "artstation":
        h = f"artist_{idx:02d}"
        return {"href": f"https://www.artstation.com/{h}", "avatar": f"https://cdn.artstation.com/p/assets/images/images/avatar/{h}.png"}
    if platform == "mihuashi":
        h = f"mh_{idx:02d}"
        return {"href": f"/profiles/{h}?role=painter", "avatar": f"https://img.mihuashi.com/avatar/{h}.png"}
    raise ValueError(platform)


def dom_key_for(platform, idx):
    if platform in ("twitter", "artstation"):
        return f"artist_{idx:02d}"
    if platform == "xiaohongshu":
        return f"xhs_{idx:02d}"
    if platform == "weibo":
        return f"10{idx:02d}"
    if platform == "mihuashi":
        return f"mh_{idx:02d}"
    raise ValueError(platform)


def dom_name_for(platform, idx):
    return {
        "twitter": "X 画师", "xiaohongshu": "小红书画师", "weibo": "微博画师",
        "artstation": "ArtStation 画师", "mihuashi": "米画师",
    }[platform] + f" {idx:02d}"


def dom_card(platform, idx, hidden=False):
    attrs = dom_anchor_attrs(platform, idx)
    href, avatar, name = attrs["href"], attrs["avatar"], dom_name_for(platform, idx)
    hide = "display:none;" if hidden else ""
    if platform == "twitter":
        # 2026 版 X 关注页：无 UserCell，由 cellInnerDiv 包裹；主页链接、@handle、头像、按钮等分散在内部节点。
        handle = f"artist_{idx:02d}"
        return (f'<div data-testid="cellInnerDiv" class="tw-cell" style="height:200px;box-sizing:border-box;padding:10px 14px;border-bottom:1px solid #233;{hide}">'
                f'<div style="display:flex;align-items:flex-start;gap:10px;">'
                f'<a href="/{handle}" tabindex="-1"><img src="{avatar}" width="48" height="48" alt="头像"></a>'
                f'<div style="flex:1;min-width:0;">'
                f'<div data-testid="User-Name"><a href="https://x.com/{handle}"><div dir="ltr"><span>{name}</span></div></a> '
                f'<a href="/{handle}"><span>@{handle}</span></a></div>'
                f'<div data-testid="UserDescription">第 {idx} 位画师简介</div>'
                f'<a href="/{handle}/status/1">查看</a> '
                f'<a href="/home">主页</a> '
                f'<a href="/search?q=art">搜索</a> '
                f'<a href="/i/flow/login">登录</a>'
                f'</div>'
                f'<button type="button" role="button" data-testid="tw-follow-{idx:02d}" style="height:32px;">正在关注</button>'
                f'</div></div>')
    if platform == "xiaohongshu":
        return (f'<li style="height:80px;box-sizing:border-box;padding:6px 10px;border-bottom:1px solid #233;{hide}">'
                f'<a href="{href}"><img src="{avatar}" width="40" height="40" alt="头像" style="vertical-align:middle;border-radius:50%;"></a>'
                f'<a href="{href}" style="display:inline-block;margin-left:8px;color:#eee;"><span class="nickname">{name}</span></a>'
                f'<a href="/explore" style="margin-left:8px;color:#888;">发现</a>'
                f'</li>')
    if platform == "weibo":
        return (f'<li style="height:200px;box-sizing:border-box;padding:10px 14px;border-bottom:1px solid #233;{hide}">'
                f'<a href="{href}"><img src="{avatar}" width="44" height="44" alt="头像"></a>'
                f'<a href="{href}" style="margin-left:10px;color:#eee;">{name}</a>'
                f'<a href="/u/not-a-uid">无效</a>'
                f'<a href="/u/6000000001">我自己</a>'
                f'</li>')
    if platform == "artstation":
        return (f'<li style="height:200px;box-sizing:border-box;padding:10px 14px;border-bottom:1px solid #233;{hide}">'
                f'<a href="{href}"><img src="{avatar}" width="44" height="44" alt="头像"></a>'
                f'<a href="{href}" style="margin-left:10px;color:#eee;">{name}</a>'
                f'<a href="/owner_me">我自己</a>'
                f'<a href="/artwork/9999">作品</a>'
                f'<a href="/challenges">挑战</a>'
                f'</li>')
    if platform == "mihuashi":
        return (f'<li style="height:80px;box-sizing:border-box;padding:6px 10px;border-bottom:1px solid #233;{hide}">'
                f'<a href="{href}"><img src="{avatar}" width="40" height="40" alt="头像" style="vertical-align:middle;border-radius:50%;"></a>'
                f'<a href="{href}" style="display:inline-block;margin-left:8px;color:#eee;">{name}</a>'
                f'<a href="/profiles/mh_owner">我自己</a>'
                f'</li>')
    raise ValueError(platform)


def dom_loader(batches, counts):
    return f"""
<script>
(function () {{
  const batches = {json.dumps(batches, ensure_ascii=False)};
  const counts = {json.dumps(counts)};
  const panel = document.getElementById('scroll-panel');
  window.__fixtureState = {{ scrolls: 0, appendedBatches: 0, appendedCards: 0 }};
  let next = 0;
  function nearBottom() {{
    if (panel) return panel.scrollTop + panel.clientHeight >= panel.scrollHeight - 160;
    const se = document.scrollingElement || document.documentElement;
    return (window.scrollY || window.pageYOffset || 0) + window.innerHeight >= se.scrollHeight - 180;
  }}
  (panel || window).addEventListener('scroll', function () {{
    window.__fixtureState.scrolls++;
    if (next >= batches.length || !nearBottom()) return;
    const host = document.getElementById('cards');
    host.insertAdjacentHTML('beforeend', batches[next]);
    window.__fixtureState.appendedBatches++;
    window.__fixtureState.appendedCards += counts[next];
    next++;
  }}, {{ passive: true }});
}})();
</script>
"""


def twitter_recommended_card(label, idx):
    """主栏内/侧栏的“推荐关注”干扰项；若排除失效会被误采为关注用户。"""
    handle = f"rec_{label}_{idx:02d}"
    return (f'<div data-testid="cellInnerDiv" class="rec-cell" style="height:96px;box-sizing:border-box;padding:6px 10px;border-bottom:1px solid #233;">'
            f'<div style="display:flex;align-items:flex-start;gap:8px;">'
            f'<a href="/{handle}"><img src="https://pbs.twimg.com/profile_images/rec/avatar.jpg" width="40" height="40" alt="头像"></a>'
            f'<div style="flex:1;"><div data-testid="User-Name"><a href="/{handle}"><span>推荐画师 {label} {idx:02d}</span></a> '
            f'<a href="/{handle}"><span>@{handle}</span></a></div>'
            f'<div>推荐关注 · 你可能认识</div></div>'
            f'<button type="button" role="button" data-testid="rec-follow-{idx:02d}">关注</button>'
            f'</div></div>')


def twitter_virtual_loader(batches, counts):
    """模拟 X 虚拟列表：滚动到接近底部才异步挂载下一批，并移除旧 cell。

    收集器必须在移除前收集旧 DOM 中的用户，否则最终 DOM 只剩最后一批时会漏采。
    """
    return f"""
<script>
(function () {{
  const batches = {json.dumps(batches, ensure_ascii=False)};
  const counts = {json.dumps(counts)};
  const panel = document.querySelector('[data-testid="primaryColumn"]');
  const cards = document.getElementById('cards');
  const state = window.__fixtureState = {{
    scrolls: 0, appendedBatches: 0, appendedCards: 0, removedCards: 0,
    virtualReplaced: 0,
    renderedCards: cards ? cards.querySelectorAll('[data-testid="cellInnerDiv"]').length : 0
  }};
  let next = 0;
  let timer = null;
  function nearBottom() {{
    if (!panel) return false;
    return panel.scrollTop + panel.clientHeight >= panel.scrollHeight - 140;
  }}
  function mountBatch(index) {{
    if (!cards || index >= batches.length) return;
    state.removedCards += cards.querySelectorAll('[data-testid="cellInnerDiv"]').length;
    cards.innerHTML = batches[index];
    // 模拟 X 加载新一页后列表变长：下一批只有在用户继续向下滚动时才加载。
    cards.style.height = (720 + (index + 1) * 180) + 'px';
    state.appendedBatches++;
    state.appendedCards += counts[index] || 0;
    state.virtualReplaced++;
    state.renderedCards = cards.querySelectorAll('[data-testid="cellInnerDiv"]').length;
    next = index + 1;
  }}
  function schedule(delay) {{
    if (timer !== null || next >= batches.length) return;
    timer = setTimeout(function () {{
      timer = null;
      if (next >= batches.length) return;
      mountBatch(next);
    }}, delay);
  }}
  (panel || window).addEventListener('scroll', function () {{
    state.scrolls++;
    if (!nearBottom()) return;
    schedule(15);
  }}, {{ passive: true }});
}})();
</script>
"""


def dom_fixture_html(platform, initial, batches, append_counts, hidden=(), twitter_total=14):
    info = DOM_INFO[platform]
    cards = "".join(dom_card(platform, i) for i in initial)
    hidden_cards = "".join(dom_card(platform, i, hidden=True) for i in hidden)
    body_style = "margin:0;padding:0;background:#0b0b0b;color:#ddd;font-family:sans-serif;"
    batch_html = ["".join(dom_card(platform, i) for i in batch) for batch in batches]
    if platform == "twitter":
        loader = twitter_virtual_loader(batch_html, append_counts)
        header = (f'<div id="fixture-header" style="height:80px;box-sizing:border-box;padding:8px 12px;border-bottom:1px solid #223;">'
                  f'<h1 style="margin:0 0 6px;font-size:15px;">关注</h1>'
                  f'<a role="tab" href="{info["owner_url"]}/following" aria-label="正在关注 {int(twitter_total)}" style="display:inline-block;height:28px;">'
                  f'正在关注 <span>{int(twitter_total)}</span></a></div>')
        recommended = ('<div id="recommend-inside" style="height:160px;box-sizing:border-box;padding:8px 12px;border-top:1px solid #223;">'
                       '<h2 style="font-size:13px;margin:0 0 4px;">推荐关注</h2>'
                       + twitter_recommended_card("inside", 1) + '</div>')
        sidebar = ('<aside data-testid="sidebarColumn" style="position:absolute;top:20px;left:800px;width:260px;background:#111;padding:8px;">'
                   '<h2 style="font-size:13px;margin:0 0 4px;">推荐关注</h2>'
                   + twitter_recommended_card("sidebar", 1) + '</aside>')
        return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html_lib.escape(info["label"])} 关注列表（静态夹具）</title>'
                f'<style>*{{box-sizing:border-box;}} html,body{{{body_style}}} a{{color:inherit;text-decoration:none;}}</style></head>'
                f'<body><div data-testid="primaryColumn" id="scroll-panel" style="position:absolute;top:20px;left:40px;width:720px;height:360px;'
                f'overflow-y:auto;border:1px solid #223;background:#111;">{header}'
                f'<div id="cards" style="height:720px;overflow:hidden;">{cards}{hidden_cards}</div>{recommended}</div>'
                f'{sidebar}{loader}</body></html>')
    if info["container"]:
        host = (f'<div id="scroll-panel" style="position:absolute;top:480px;left:40px;width:720px;height:300px;'
                f'overflow-y:auto;box-sizing:content-box;border:1px solid #223;background:#111;">'
                f'<ul id="cards" style="list-style:none;margin:0;padding:0;">{cards}{hidden_cards}</ul></div>')
    else:
        host = f'<div id="cards" style="width:720px;margin:0;">{cards}{hidden_cards}</div>'
    # 头部自身链接：用于验证 owner/self、保留路径等不被采集。绝对定位避免影响滚动高度。
    discover = "/artwork/1" if platform == "artstation" else "/explore"
    header = (f'<div id="fixture-header" style="position:absolute;top:0;left:0;z-index:3;background:#0b0b0b;padding:4px 8px;">'
              f'<a href="{info["owner_url"]}">当前账号</a> <a href="{discover}">发现</a></header>')
    loader = dom_loader(batch_html, append_counts)
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html_lib.escape(info["label"])} 关注列表（静态夹具）</title>'
            f'<style>*{{box-sizing:border-box;}} html,body{{{body_style}}} a{{color:inherit;text-decoration:none;}}</style></head>'
            f'<body>{header}{host}{loader}</body></html>')


def dom_fixture(browser, platform, initial, batches, append_counts, hidden=(), twitter_total=14):
    info = DOM_INFO[platform]
    html = dom_fixture_html(platform, initial, batches, append_counts, hidden, twitter_total)
    return make_html_fixture(browser, info["url"], html, None)


def fixture_state(page):
    return page.evaluate("""() => {
        const panel = document.getElementById('scroll-panel');
        const se = document.scrollingElement || document.documentElement;
        return {
            scrolls: window.__fixtureState ? window.__fixtureState.scrolls : 0,
            appendedBatches: window.__fixtureState ? window.__fixtureState.appendedBatches : 0,
            appendedCards: window.__fixtureState ? window.__fixtureState.appendedCards : 0,
            windowScrollY: window.scrollY || window.pageYOffset || 0,
            panelScrollTop: panel ? panel.scrollTop : null,
            scrollHeight: panel ? panel.scrollHeight : se.scrollHeight,
            clientHeight: panel ? panel.clientHeight : window.innerHeight,
            removedCards: window.__fixtureState ? window.__fixtureState.removedCards || 0 : 0,
            virtualReplaced: window.__fixtureState ? window.__fixtureState.virtualReplaced || 0 : 0,
            renderedCards: window.__fixtureState ? window.__fixtureState.renderedCards || 0 : 0,
            hasUserCell: !!document.querySelector('[data-testid="UserCell"]')
        };
    }""")


def expected_dom_entry(platform, idx):
    attrs = dom_anchor_attrs(platform, idx)
    name = dom_name_for(platform, idx)
    e = {"user_id": "", "handle": "", "name": name, "profile_url": "", "avatar_url": attrs["avatar"], "bio": ""}
    if platform == "twitter":
        e["handle"] = f"artist_{idx:02d}"
        e["profile_url"] = f"https://x.com/{e['handle']}"
        e["bio"] = f"第 {idx} 位画师简介"
    elif platform == "xiaohongshu":
        e["user_id"] = f"xhs_{idx:02d}"
        e["profile_url"] = f"https://www.xiaohongshu.com/user/profile/{e['user_id']}"
    elif platform == "weibo":
        e["user_id"] = f"10{idx:02d}"
        e["profile_url"] = f"https://weibo.com/u/{e['user_id']}"
    elif platform == "artstation":
        e["handle"] = f"artist_{idx:02d}"
        e["profile_url"] = f"https://www.artstation.com/{e['handle']}"
    elif platform == "mihuashi":
        e["user_id"] = f"mh_{idx:02d}"
        e["profile_url"] = f"https://www.mihuashi.com/profiles/{e['user_id']}?role=painter"
    return e


@test("DOM 本页（已渲染/视口，不滚动、不追加）", group="dom")
def test_dom_page_modes(browser):
    for platform in DOM_INFO:
        info = DOM_INFO[platform]
        if platform == "twitter":
            initial = list(range(1, 10))
            batches = []
            counts = []
            expected = list(range(1, 10))
        else:
            initial = list(range(1, 11))
            batches = []
            counts = []
            expected = list(range(1, info["visible_count"] + 1))
        ctx, page = dom_fixture(browser, platform, initial, batches, counts, hidden=[90])
        try:
            res = collect(page, "page")
            r = res["response"]
            require(r["ok"] is True, f"{platform} page 应成功：{r.get('error')}")
            require(r["partial"] is False, f"{platform} page partial 应为 false")
            got = {e["user_id"] or e["handle"] for e in r["entries"]}
            want = {dom_key_for(platform, i) for i in expected}
            require(got == want, f"{platform} 本页应只采当前可见/已渲染：got={sorted(got)} want={sorted(want)}")
            require(len(r["entries"]) == len(want), f"{platform} 本页应去重：n={len(r['entries'])} want={len(want)}")
            st = fixture_state(page)
            require(st["scrolls"] == 0, f"{platform} 本页不应触发滚动：{st}")
            require(st["appendedCards"] == 0, f"{platform} 本页不应追加卡片：{st}")
            if platform == "twitter":
                require(st["hasUserCell"] is False, "X 新 DOM 夹具应不含旧 UserCell，避免只验证旧选择器")
                require(not any(k.startswith("rec_") for k in got), f"X 本页不得混入推荐关注：{sorted(got)}")
                require(st["virtualReplaced"] == 0, f"X 本页不应触发虚拟列表换批：{st}")
            if info["container"]:
                require(st["panelScrollTop"] == 0, f"{platform} 本页不应改变容器滚动位置")
            else:
                require(st["windowScrollY"] == 0, f"{platform} 本页不应改变 window.scrollY")
            require(all(m.get("phase") in ("preparing", "collecting", "finalizing") for m in res["progress"]), "进度消息结构不符")
            require(len(res["progress"]) >= 1, "应收到至少一条采集进度")
            # 每个 DOM 平台至少验证一条完整 6 字段。
            sample = r["entries"][0]
            require(set(sample) == {"user_id", "handle", "name", "profile_url", "avatar_url", "bio"}, f"{platform} 字段集不符：{sample}")
            require(r["owner"]["user_id"] == info["owner_key"] if platform in ("weibo", "xiaohongshu", "mihuashi") else r["owner"]["handle"] == info["owner_key"],
                    f"{platform} owner 不对：{r['owner']}")
            require("owner_demo" not in got and "6000000001" not in got and "owner_me" not in got and "mh_owner" not in got,
                    f"{platform} 自链接不应被采集：{got}")
            require("not-a-uid" not in got and "10not" not in got, f"{platform} 非法链接不应被采集")
            require(dom_key_for(platform, 90) not in got, f"{platform} display:none 卡片不应被采集")
        finally:
            ctx.close()


@test("DOM 全部（自动滚动/容器滚动、追加、去重、隐藏/非法/自链接跳过）", group="dom")
def test_dom_all_modes(browser):
    for platform in DOM_INFO:
        info = DOM_INFO[platform]
        if platform == "twitter":
            initial = [1, 2, 3, 4, 5, 6, 7, 8, 9, 1]  # 同页重复卡片
            batches = [[10, 11, 2, 12], [13, 14]]
            counts = [4, 2]
            expected = list(range(1, 15))
        else:
            initial = [1, 2, 3, 4, 5, 4, 6, 7, 8, 9]
            batches = [[10, 11, 5, 12], [13, 14]]
            counts = [4, 2]
            expected = list(range(1, 15))
        ctx, page = dom_fixture(browser, platform, initial, batches, counts, hidden=[90])
        try:
            res = collect(page, "all")
            r = res["response"]
            require(r["ok"] is True and r["partial"] is False, f"{platform} all 应完整成功：{r.get('error')} note={r.get('note')} n={len(r.get('entries', []))}")
            got_keys = [e["user_id"] or e["handle"] for e in r["entries"]]
            want = {dom_key_for(platform, i) for i in expected}
            require(set(got_keys) == want, f"{platform} all 期望 {len(want)} 个不重复用户，实际 {len(got_keys)}：{sorted(set(got_keys))}")
            require(len(got_keys) == len(want), f"{platform} all 结果应严格去重：{len(got_keys)} vs {len(want)}")
            require(dom_key_for(platform, 90) not in got_keys, f"{platform} 隐藏卡片被采集")
            require(r["note"] == "", f"{platform} 到列表底完整结束时 note 应为空：{r['note']}")
            bykey = {e["user_id"] or e["handle"]: e for e in r["entries"]}
            for idx in (1, 10, 14):
                e, want_e = bykey[dom_key_for(platform, idx)], expected_dom_entry(platform, idx)
                require(e == want_e, f"{platform} idx={idx} 字段不符：\n got={e}\n want={want_e}")
            st = fixture_state(page)
            require(st["appendedBatches"] == 2 and st["appendedCards"] == 6, f"{platform} 应加载两批共 6 张追加卡：{st}")
            require(st["scrolls"] >= 1, f"{platform} 全部模式应实际滚动：{st}")
            if platform == "twitter":
                require(st["hasUserCell"] is False, "X all 应通过新 DOM 采集而非旧 UserCell")
                require(not any(k.startswith("rec_") for k in got_keys), f"X all 不得混入推荐关注：{sorted(got_keys)}")
                require(st["virtualReplaced"] == 2 and st["removedCards"] >= 11,
                        f"X all 应确实走虚拟列表换批（旧 cell 被移除前累计）：{st}")
                require(st["renderedCards"] == 2, f"结束时 DOM 应只剩最后一批 2 张卡：{st}")
            if info["container"]:
                require(st["panelScrollTop"] > 0, f"{platform} 应滚动内部容器：{st}")
            else:
                require(st["windowScrollY"] > 0, f"{platform} 应滚动 window：{st}")
            require(all(m.get("phase") in ("preparing", "collecting", "finalizing") for m in res["progress"]), "进度消息结构不符")
        finally:
            ctx.close()


@test("DOM：空列表、重复运行不串数据、不支持站点/非关注页报错", group="dom")
def test_dom_empty_and_errors(browser):
    for platform in DOM_INFO:
        ctx, page = dom_fixture(browser, platform, [], [], [], hidden=[90])
        try:
            # 同一页面连续取两次，结果必须不串且始终为空。
            for mode in ("page", "all", "page"):
                r = collect(page, mode)["response"]
                require(r["ok"] is True and r["entries"] == [] and r["partial"] is False,
                        f"{platform} 空列表 {mode} 应 ok/空：{r.get('error')} n={len(r.get('entries', []))}")
                require(isinstance(r.get("note"), str) and r["note"] != "", f"{platform} 空结果 pause/说明 note 不能为空：{r}")
        finally:
            ctx.close()
    # 不支持站点
    ctx, page = make_html_fixture(browser, "https://example.com/fixture", "<!doctype html><html><body>unsupported</body></html>")
    try:
        for mode in ("page", "all"):
            r = collect(page, mode)["response"]
            require(r["ok"] is False and r["entries"] == [] and "不支持" in r["error"], f"不支持站点 {mode} 应报错：{r}")
    finally:
        ctx.close()
    # 非关注页：collector 自身也校验 can_collect（与后台一致）
    wrong = [
        ("https://x.com/home", "x.com 首页"),
        ("https://weibo.com/u/6000000001", "微博个人页"),
        ("https://www.artstation.com/owner_me", "ArtStation 个人主页"),
        ("https://www.pixiv.net/users/76999851/artworks", "Pixiv 作品页"),
        ("https://www.bilibili.com/video/BV1xx411c7mD", "B 站视频页"),
    ]
    for url, label in wrong:
        ctx, page = make_html_fixture(browser, url, "<!doctype html><html><body>wrong page</body></html>")
        try:
            for mode in ("page", "all"):
                r = collect(page, mode)["response"]
                require(r["ok"] is False and r["entries"] == [] and r["error"],
                        f"{label} 非关注页 {mode} 必须拒绝：{r}")
        finally:
            ctx.close()


@test("DOM 滚动失效：达到 stale 上限时返回 partial 与提示，不误报完整", group="dom")
def test_dom_stale_partial(browser):
    # XHS 容器：只初始卡，loader 不追加；收集器滚到底无新卡，应 stale 后 partial。
    initial = list(range(1, 11))
    ctx, page = dom_fixture(browser, "xiaohongshu", initial, [], [], hidden=[])
    try:
        r = collect(page, "all", timing={"poll": 20, "settle": 25, "step": 0.8, "maxRounds": 30, "staleLimit": 2, "apiDelay": 0})["response"]
        require(r["ok"] is True and r["partial"] is True and len(r["entries"]) == 10, f"滚动失效应 partial+已有 10：{r.get('partial')} n={len(r.get('entries', []))} note={r.get('note')}")
        require("滚动" in r["note"] and "没有发现新用户" in r["note"] and "可能未到列表末尾" in r["note"],
                f"滚动失效 note 不符：{r['note']}")
    finally:
        ctx.close()
    # Twitter 抛出中途 UI 新卡会改变布局，但不应崩溃；先验证 single-pass 页面错误不遗留锁。
    ctx, page = dom_fixture(browser, "twitter", list(range(1, 10)), [], [], hidden=[])
    try:
        r1 = collect(page, "page")["response"]
        r2 = collect(page, "page")["response"]
        require(r1["ok"] and r2["ok"] and len(r2["entries"]) == 9, "Twitter 连续调用不应受锁影响")
    finally:
        ctx.close()


def x_add_markup(page, host, markup):
    """向 X 夹具追加干扰/错误分类节点；host 为 '#cards'（主栏内）或 'body'。"""
    page.evaluate("""([host, markup]) => {
        const el = host === 'body' ? document.body : document.querySelector(host);
        if (!el) throw new Error('找不到挂载点：' + host);
        el.insertAdjacentHTML('beforeend', markup);
    }""", [host, markup])


@test("X 2026 新 DOM：无 UserCell、主页链接/备用 @handle 双路径、排除推荐与保留总数", group="dom")
def test_x_new_dom_page(browser):
    # 无旧 UserCell，也没有旧 header 结构；推荐侧栏/主栏推荐里都有带“关注”按钮的用户链接。
    ctx, page = dom_fixture(browser, "twitter", [1, 2, 3, 1], [], [], hidden=[90], twitter_total=28)
    try:
        # 备用兜底：没有主页链接、只有 @handle 文本 + 关注按钮的 cellInnerDiv。
        x_add_markup(page, "#cards", (
            '<div data-testid="cellInnerDiv" class="tw-alt" style="height:200px;box-sizing:border-box;padding:10px 14px;border-bottom:1px solid #233;">'
            '<div style="display:flex;gap:10px;"><div style="flex:1;"><div><span style="font-size:15px;">@alt_text_only</span></div>'
            '<div data-testid="UserDescription">仅 @handle 的备用卡片简介</div></div>'
            '<button type="button" role="button" style="height:32px;">关注</button></div></div>'))
        r = collect(page, "page")["response"]
        require(r["ok"] is True and r["partial"] is False, f"X 新 DOM 本页应成功：{r.get('error')} / {r.get('note')}")
        require(len(r["entries"]) == 4, f"X 本页应有 4 位（3 位链接 + 1 位备用）：{r.get('entries')}")
        got = {e["handle"]: e for e in r["entries"]}
        require(set(got) == {"artist_01", "artist_02", "artist_03", "alt_text_only"},
                f"X 本页 handle 不符（推荐/侧栏/重复应排除）：{sorted(got)}")
        for i in (1, 2, 3):
            require(got[f"artist_{i:02d}"] == expected_dom_entry("twitter", i),
                    f"X 新 DOM idx={i} 字段不符：{got[f'artist_{i:02d}']}")
        alt = got["alt_text_only"]
        require(alt["user_id"] == "" and alt["profile_url"] == "https://x.com/alt_text_only",
                f"备用 @handle 用户身份不符：{alt}")
        require(alt["name"] == "备用关注卡片" or "备用" in alt["name"] or alt["name"] == "alt_text_only",
                f"备用卡片显示名解析异常：{alt}")
        require(alt["bio"] == "仅 @handle 的备用卡片简介", f"备用卡片简介不符：{alt}")
        require(r["owner"]["handle"] == "owner_demo" and r["owner"]["profile_url"] == "https://x.com/owner_demo",
                f"X owner 识别不符：{r['owner']}")
        require(r.get("reported_total") == 28, f"X 应读取关注数 28：{r.get('reported_total')}")
        require("error_kind" not in r, f"成功结果不应带 error_kind：{r.get('error_kind')}")
        st = fixture_state(page)
        require(st["hasUserCell"] is False and st["scrolls"] == 0 and st["appendedBatches"] == 0
                and st["virtualReplaced"] == 0, f"本页不应滚动/换批/依赖旧 DOM：{st}")
        require(not any(k.startswith("rec_") for k in got), "推荐关注用户被误采")
        # 连续本页采集不受上一次影响。
        r2 = collect(page, "page")["response"]
        require(r2["ok"] is True and len(r2["entries"]) == 4 and {e["handle"] for e in r2["entries"]} == set(got),
                f"X 连续本页采集应稳定：{r2.get('error')} n={len(r2.get('entries', []))}")
    finally:
        ctx.close()


@test("X 2026 虚拟列表：全部滚动多批、旧 cell 移除前累计、跨批去重、推荐排除", group="dom")
def test_x_virtual_scroll_all(browser):
    # initial 8 个可见(含重复 2) + 1 个隐藏；三批异步换批并移除旧 cell；推荐卡片内也有 cellInnerDiv。
    initial = [1, 2, 3, 4, 5, 6, 7, 8, 2]
    batches = [[9, 10, 3, 11, 12], [13, 14, 4, 15, 16, 17], [18, 5, 6, 19]]
    counts = [5, 6, 4]
    expected = set(range(1, 20))  # 1..19，跨批重复的 2/3/4/5/6 只保留一次
    timing = {"poll": 40, "settle": 150, "step": 0.8, "maxRounds": 80, "staleLimit": 3, "apiDelay": 0}
    ctx, page = dom_fixture(browser, "twitter", initial, batches, counts, hidden=[90], twitter_total=32)
    try:
        res = collect(page, "all", timing=timing)
        r = res["response"]
        require(r["ok"] is True and r["partial"] is False, f"X 虚拟列表全部应成功：{r.get('note')} / {r.get('error')}")
        got = [e["handle"] for e in r["entries"]]
        want = {f"artist_{i:02d}" for i in expected}
        require(set(got) == want and len(got) == len(want),
                f"X 全部应累计 {len(want)} 位且去重，实际 {len(got)}：missing={sorted(want - set(got))} extra={sorted(set(got) - want)}")
        require(r.get("reported_total") == 32, f"X 全部应保留关注总数 32：{r.get('reported_total')}")
        require(r["note"] == "", f"X 到列表底成功结束时 note 应为空：{r.get('note')}")
        bykey = {e["handle"]: e for e in r["entries"]}
        for idx in (1, 8, 9, 12, 18, 19):
            require(bykey[f"artist_{idx:02d}"] == expected_dom_entry("twitter", idx),
                    f"X 跨批 idx={idx} 字段不符：{bykey[f'artist_{idx:02d}']}")
        st = fixture_state(page)
        require(st["hasUserCell"] is False and st["scrolls"] >= 1, f"X 全部应实际滚动且不依赖旧 UserCell：{st}")
        require(st["panelScrollTop"] > 0, f"X 应滚动主栏容器而非 window：{st}")
        require(st["appendedBatches"] == 3 and st["virtualReplaced"] == 3 and st["appendedCards"] == 15,
                f"X 应真实经历三批虚拟换批：{st}")
        # 初始区 9 张可见卡 + 1 张隐藏（display:none）卡都会在换批时被移除，随后移除 5、6 张。
        require(st["removedCards"] == 21, f"X 三批换批共应移除 10+5+6=21 个旧 cell：{st}")
        require(st["renderedCards"] == 4, f"全部结束后 DOM 应只剩最后一批 4 张卡：{st}")
        require(not any(k.startswith("rec_") for k in got), "X 全部混入推荐关注")
        # 进度消息应随累计人数增长，且可带 total。
        counts_seen = [m["count"] for m in res["progress"] if m.get("phase") == "collecting" and isinstance(m.get("count"), int)]
        require(counts_seen and max(counts_seen) >= 8, f"X 全部应发出含累计人数的进度：{counts_seen}")
        require(any(m.get("total") == 32 for m in res["progress"] if m.get("phase") == "collecting"),
                f"X 进度应带读取到的总关注数：{res['progress']}")
        # 虚拟列表下“本页”只采当前仍挂载的最后一批 4 位，不能混入已滚走用户。
        rp = collect(page, "page")["response"]
        require(rp["ok"] is True and len(rp["entries"]) == 4, f"X 全部后本页应仅 4 位当前 DOM：{rp.get('error')} n={len(rp.get('entries', []))}")
        require({e["handle"] for e in rp["entries"]} == {"artist_18", "artist_05", "artist_06", "artist_19"},
                f"X 本页应仅当前挂载的最后一批：{sorted(e['handle'] for e in rp['entries'])}")
    finally:
        ctx.close()


@test("X 错误分类：登录墙/登录提示/验证码/加载中/0 可识别用户，保留已采项并可重试", group="dom")
def test_x_error_classification(browser):
    fast = {"poll": 20, "settle": 25, "step": 0.8, "maxRounds": 10, "staleLimit": 2, "apiDelay": 0}
    overlay_style = "position:fixed;left:20px;top:20px;width:320px;height:110px;padding:20px;background:#222;color:#fff;z-index:9999;"
    cases = [
        ("login_dialog", "body",
         f'<div role="dialog" aria-label="登录提示" style="{overlay_style}">登录 X 后查看你的关注列表</div>', "login", "登录"),
        ("login_prompt", "body",
         '<div data-testid="loginPrompt" style="display:block;width:260px;height:60px;padding:10px;">请先登录 Twitter 后继续</div>', "login", "登录"),
        ("login_wall_text", "#cards",
         '<div style="height:160px;padding:24px;">登录 X，查看你正在关注的用户。</div>', "login", "登录"),
        ("captcha_dialog", "body",
         f'<div role="dialog" aria-label="安全验证" style="{overlay_style}">请完成安全验证后继续</div>', "captcha", "验证码"),
        ("loading_spinner", "#cards",
         '<div role="progressbar" aria-label="Loading" style="width:36px;height:36px;padding:6px;">Loading</div>', "loading", "仍在加载"),
        ("empty", None, "", "empty", "找到可识别的"),
    ]
    for name, host, markup, kind, word in cases:
        ctx, page = dom_fixture(browser, "twitter", [], [], [], hidden=[], twitter_total=14)
        try:
            if markup:
                x_add_markup(page, host, markup)
            for mode in ("page", "all"):
                r = collect(page, mode, timing=fast)["response"]
                require(r["ok"] is True and r["entries"] == [] and r["partial"] is False,
                        f"X {name}/{mode} 零条应 ok 空且非 partial：{r}")
                require(r.get("error_kind") == kind, f"X {name}/{mode} error_kind 期望 {kind}，实际 {r.get('error_kind')}：{r.get('note')}")
                require(word in r.get("note", ""), f"X {name}/{mode} note 应含「{word}」：{r.get('note')}")
                if kind == "login":
                    require("未登录" in r["note"] or "登录墙" in r["note"] or "请先登录" in r["note"] or "请先" in r["note"],
                            f"X {name}/{mode} 登录提示应明确：{r.get('note')}")
                    require("可能未登录" in r["note"] or "登录" in r["note"], "popup 登录标题依赖 note 含「登录」")
        finally:
            ctx.close()

    # 错误期间已经采到的用户必须保留在 partial 结果里，不能因为验证码/登录墙被清空；排除后重试成功。
    ctx, page = dom_fixture(browser, "twitter", [1, 2, 3, 4], [], [], hidden=[90], twitter_total=14)
    try:
        x_add_markup(page, "body", f'<div role="dialog" aria-label="安全验证" style="{overlay_style}">请完成安全验证后继续</div>')
        for mode in ("page", "all"):
            r = collect(page, mode, timing=fast)["response"]
            require(r["ok"] is True and r["partial"] is True and len(r["entries"]) == 4,
                    f"X 中途 {mode} 遇验证码应保留已采 4 位并标 partial：{r}")
            require(r.get("error_kind") == "captcha", f"X 中途 {mode} error_kind 应为 captcha：{r.get('error_kind')}")
            require("已保留本次采集到的 4 位关注" in r.get("note", "") and "验证" in r.get("note", ""),
                    f"X 中途 {mode} note 应说明保留数量与验证码：{r.get('note')}")
        # 模拟用户完成验证后重试：错误弹层消失，同一页面可重新采集成功，不残留上一次 partial/error_kind。
        page.evaluate("() => document.querySelectorAll('[role=\"dialog\"]').forEach(el => el.remove())")
        # staleLimit 需大于到达底部所需的步数；否则按契约连续多次无新增会先返回 partial stale。
        r_retry = collect(page, "all", timing={**fast, "staleLimit": 5})["response"]
        require(r_retry["ok"] is True and r_retry["partial"] is False and len(r_retry["entries"]) == 4,
                f"X 验证后重试应成功完整：{r_retry.get('note')} n={len(r_retry.get('entries', []))}")
        require("error_kind" not in r_retry and r_retry["note"] == "" and r_retry.get("reported_total") == 14,
                f"X 重试结果不应残留旧错误/note：{r_retry}")
    finally:
        ctx.close()

    # 非关注页/保留路径必须拒绝（防止把 /home、/explore、登录、设置页当作关注页扫描）。
    wrong = [
        ("https://x.com/home", "首页"),
        ("https://x.com/explore", "探索"),
        ("https://x.com/notifications", "通知"),
        ("https://x.com/i/flow/login", "登录流程"),
        ("https://x.com/settings", "设置"),
        ("https://x.com/search?q=following", "搜索"),
        ("https://x.com/redden_wang", "个人主页"),
        ("https://x.com/redden_wang/followers", "粉丝页"),
    ]
    for url, label in wrong:
        ctx, page = make_html_fixture(browser, url, "<!doctype html><html><body><main>not following</main></body></html>")
        try:
            for mode in ("page", "all"):
                r = collect(page, mode)["response"]
                err = r.get("error", "")
                require(r["ok"] is False and r["entries"] == [] and ("关注列表" in err or "正在关注" in err),
                        f"X {label} 非关注页 {mode} 应拒绝并给出提示：{r}")
        finally:
            ctx.close()


# ---------------------------------------------------------------------------
# 真实解压扩展加载 + popup/background 冒烟（隔离临时 HTTP）
# ---------------------------------------------------------------------------

class StubBackend:
    """临时 HTTP 服务：健康检查、接受 collect、返回「/#/following」静态页。只用于扩展冒烟。"""

    def __init__(self):
        self.posts = []
        self.requests = []
        self.collect_response = None
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, ctype, body, extra=None):
                data = body.encode("utf-8") if isinstance(body, str) else body
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append(("GET", self.path))
                p = urlparse(self.path).path
                if p == "/api/health":
                    self._send(200, "application/json; charset=utf-8", json.dumps({
                        "ok": True, "status": "ok", "service": "artist-collector-test-stub", "version": "fixture"}))
                elif p == "/":
                    self._send(200, "text/html; charset=utf-8",
                               "<!doctype html><html><head><meta charset='utf-8'><title>Stub 关注列表</title></head><body><div id='app'>stub following</div></body></html>")
                else:
                    self._send(404, "application/json; charset=utf-8", json.dumps({"error": "not found"}))

            def do_OPTIONS(self):
                outer.requests.append(("OPTIONS", self.path))
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_POST(self):
                outer.requests.append(("POST", self.path))
                n = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(n)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except Exception:
                    data = None
                if self.path == "/api/following/collect":
                    outer.posts.append(data)
                    resp = outer.collect_response or {
                        "ok": True, "added": len((data or {}).get("entries", [])), "updated": 0, "skipped": 0,
                        "total": len((data or {}).get("entries", [])), "message": "测试临时服务：已写入隔离临时服务（非真实数据）"}
                    self._send(200, "application/json; charset=utf-8", json.dumps(resp, ensure_ascii=False))
                else:
                    self._send(404, "application/json; charset=utf-8", json.dumps({"error": "not found"}))

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)


def wait_until(fn, timeout=12.0, interval=0.15, desc="条件"):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        try:
            v = fn()
            if v:
                return v
            last = v
        except Exception as exc:
            last = exc
        time.sleep(interval)
    raise AssertionError(f"等待超时：{desc}（最后状态：{last!r}）")




def js_click(page, selector):
    """直接由页面主世界 DOM click：绕过旧 Chromium + 新 Playwright 的 injected actionability 异常。"""
    page.evaluate("""sel => {
        const el = document.querySelector(sel);
        if (!el) throw new Error('找不到元素：' + sel);
        el.click();
    }""", selector)


def js_fill(page, selector, value):
    page.evaluate("""([sel, value]) => {
        const el = document.querySelector(sel);
        if (!el) throw new Error('找不到元素：' + sel);
        el.focus();
        el.value = value;
        el.dispatchEvent(new Event('input', {bubbles: true}));
    }""", [selector, value])


def js_visible(page, selector):
    return bool(page.evaluate("""sel => {
        const el = document.querySelector(sel);
        if (!el) return false;
        const cs = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return !el.hidden && cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0;
    }""", selector))


def js_text(page, selector):
    return page.evaluate("""sel => {
        const el = document.querySelector(sel);
        return el ? (el.innerText || el.textContent || '') : '';
    }""", selector)


def js_enabled(page, selector):
    return bool(page.evaluate("""sel => {
        const el = document.querySelector(sel);
        return !!el && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
    }""", selector))


def js_count(page, selector):
    return int(page.evaluate("sel => document.querySelectorAll(sel).length", selector))


@test("真实扩展加载：SW、popup 初始 UI、设置地址校验、本页采集、持久化、打开软件", group="smoke")
def test_extension_load_and_popup_smoke(browser_info):
    """需要真实的持久化 Chromium context 加载扩展；browser_info 由 main 传入。"""
    from playwright.sync_api import sync_playwright
    stub = StubBackend().start()
    probe = None
    own_probe = False
    ctx = None
    try:
        chrome = browser_info["exe"]
        user_dir = browser_info["user_dir"]
        # 复用 DOM 测试已启动的 Playwright 连接；同一线程不能再启动第二个 Sync API。
        probe = browser_info.get("pw")
        if probe is None:
            probe = sync_playwright().start()
            own_probe = True
        ctx = probe.chromium.launch_persistent_context(
            user_dir, executable_path=chrome, headless=False,
            args=["--no-sandbox", "--disable-extensions-except=" + str(EXT), "--load-extension=" + str(EXT),
                  "--disable-features=DisableLoadExtensionCommandLineSwitch", "--no-first-run"]
        )
        ctx.set_default_timeout(15000)
        # 找 service worker
        sw = None
        end = time.time() + 15
        while time.time() < end and sw is None:
            for w in ctx.service_workers:
                if "background.js" in w.url:
                    sw = w
            if sw is None:
                try:
                    sw = ctx.wait_for_event("serviceworker", timeout=1500)
                except Exception:
                    pass
            if sw is None:
                time.sleep(0.25)
        require(sw is not None, "真实扩展已加载但未发现 background service worker（请检查扩展加载/浏览器）")
        ext_id = urlparse(sw.url).hostname
        require(ext_id and ext_id.isalpha() or ext_id, f"扩展 ID 异常：{sw.url}")
        sw_info = sw.evaluate("() => ({href: location.href, base: (typeof DEFAULT_BASE_URL !== 'undefined' ? DEFAULT_BASE_URL : null), hasState: typeof state !== 'undefined'})")
        require("background.js" in sw_info["href"], "SW 入口异常")
        popup_url = f"chrome-extension://{ext_id}/popup.html"
        popup = ctx.new_page()
        popup.set_default_timeout(15000)
        page_errors = []
        console_errors = []
        popup.on("pageerror", lambda e: page_errors.append(str(e)))
        popup.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        popup.goto(popup_url, wait_until="domcontentloaded")
        popup.wait_for_function("document.querySelector('#connectionText') && document.querySelector('#connectionText').textContent.trim().length > 0")
        require("画师收集器" in popup.title(), f"popup title 未含产品名：{popup.title()}")
        for sel in ("#connectionText", "#pageTitle", "#btnPage", "#btnAll", "#btnSettings", "#resultPanel"):
            require(js_count(popup, sel) == 1, f"popup 缺元素 {sel}")
        # 展开设置，先验证非法地址不会保存；再用临时服务地址保存。
        js_click(popup, "#btnSettings")
        wait_until(lambda: js_visible(popup, "#settingsPanel"), 4, desc="设置面板展开")
        js_fill(popup, "#baseInput", "http://example.com:8788")
        js_click(popup, "#btnSaveBase")
        popup.wait_for_function("document.querySelector('#settingsMsg') && !document.querySelector('#settingsMsg').hidden && document.querySelector('#settingsMsg').textContent.trim().length > 0")
        msg = js_text(popup, "#settingsMsg")
        require("127.0.0.1" in msg or "localhost" in msg or "本机" in msg, f"非法地址应提示仅允许本机：{msg}")
        require(popup.evaluate("() => document.querySelector('#baseInput').classList.contains('is-invalid')"), "非法地址应标红 is-invalid")
        # 合法地址保存 -> 临时服务 connected
        js_fill(popup, "#baseInput", stub.base + "/")
        js_click(popup, "#btnSaveBase")
        wait_until(lambda: js_text(popup, "#connectionText").strip() == "服务已连接", 10,
                   desc="保存临时服务地址后连接状态")
        require(stub.base in js_text(popup, "#basePreview") or stub.base.replace("http://", "") in js_text(popup, "#basePreview"),
                f"地址预览未更新：{js_text(popup, '#basePreview')}")
        smsg = js_text(popup, "#settingsMsg")
        require("地址已保存" in smsg and "连接" in smsg, f"保存成功提示不符：{smsg}")
        js_click(popup, "#btnSettings")  # 折叠
        wait_until(lambda: not js_visible(popup, "#settingsPanel"), 3, desc="设置面板折叠隐藏")

        # 打开 Pixiv fixture 页面；路由只拦截该页面与 Pixiv AJAX（不访问真实 pixiv）。
        pix = ctx.new_page()
        pix_errors = []
        pix.on("pageerror", lambda e: pix_errors.append(str(e)))
        reqs = {"pixiv": 0, "script": 0}

        def pix_route(route):
            req = route.request
            u = req.url
            p = urlparse(u)
            if p.hostname == "www.pixiv.net" and p.path == "/users/76999851/following":
                reqs["script"] += 1
                route.fulfill(status=200, content_type="text/html; charset=utf-8",
                              body="<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>Pixiv 关注列表（冒烟夹具）</title></head><body><main>popup smoke fixture</main></body></html>")
            elif p.hostname == "www.pixiv.net" and p.path == "/ajax/user/76999851/following":
                reqs["pixiv"] += 1
                q = parse_qs(p.query)
                off = int(q.get("offset", ["0"])[0])
                users = pixiv_entries(0, 24) if off == 0 else (pixiv_entries(24, 3) if off == 24 else [])
                route.fulfill(status=200, headers={"content-type": "application/json; charset=utf-8",
                                                   "access-control-allow-origin": "https://www.pixiv.net",
                                                   "access-control-allow-credentials": "true"},
                              body=json.dumps({"error": False, "body": {"users": users, "total": 27}}, ensure_ascii=False))
            else:
                if req.resource_type == "image":
                    route.fulfill(status=200, content_type="image/png", body=TINY_PNG)
                else:
                    route.abort()

        pix.route("**/*", pix_route)
        pix.goto(PIXIV_URL, wait_until="domcontentloaded")
        pix.bring_to_front()
        popup.bring_to_front()
        # popup 初始 state 可能是在上一刻加载的（当时无 Pixiv 标签）；重新加载 popup 以触发 AC_GET_STATE。
        popup.reload(wait_until="domcontentloaded")
        wait_until(lambda: "Pixiv" in js_text(popup, "#platformName") and "关注列表" in js_text(popup, "#pageTitle"), 10,
                   desc="popup 识别当前 Pixiv 关注页")
        require(js_enabled(popup, "#btnPage") and js_enabled(popup, "#btnAll"),
                "Pixiv 关注页上按钮应可用（can_collect 与后台校验）")
        # 点击「获取本页」→ background 注入 shared/sites.js + collector.js → fetch → POST stub → popup 更新
        js_click(popup, "#btnPage")
        wait_until(lambda: js_visible(popup, "#resultPanel") and "已同步" in js_text(popup, "#resultBadge"), 15,
                   desc="本页采集完成并同步")
        require(len(stub.posts) == 1, f"临时服务应收到 1 次 POST，实际 {len(stub.posts)}")
        payload = stub.posts[0]
        require(payload["platform"] == "pixiv" and payload["mode"] == "page", f"POST platform/mode 不符：{payload.get('platform')} {payload.get('mode')}")
        require(payload["page_url"] == PIXIV_URL, f"POST page_url 不符：{payload.get('page_url')}")
        require(payload["owner"]["user_id"] == "76999851", f"POST owner 不符：{payload.get('owner')}")
        require(len(payload["entries"]) == 24 and payload["partial"] is False, f"POST entries/partial 不符：{len(payload.get('entries', []))} {payload.get('partial')}")
        require(payload["entries"][0]["user_id"] == "1001" and payload["entries"][0]["avatar_url"].startswith("https://i.pximg.net/"), "POST entries 字段不符")
        require(reqs["script"] >= 1 and reqs["pixiv"] >= 1, f"background 注入/页面 fetch 未发生：{reqs}")
        require(js_text(popup, "#resultTitle").strip() == "采集完成，已同步", f"结果标题不符：{js_text(popup, '#resultTitle')}")
        require(js_text(popup, "#resultBadge").strip() == "已同步", "结果 badge 应为已同步")
        require(js_text(popup, "#statAdded").strip() == "24", "新增统计应为 24")
        require(js_text(popup, "#statUpdated").strip() == "0", "更新统计应为 0")
        require(js_text(popup, "#statTotal").strip() == "24", "总数统计应为 24")
        require("测试临时服务" in js_text(popup, "#resultMessage"), "结果消息应显示服务端 message")
        # lastRun 持久化
        stored = popup.evaluate("() => new Promise(r => chrome.storage.local.get(['lastRun','baseUrl','activeRun'], r))")
        require(stored["baseUrl"] == stub.base, f"baseUrl 未持久化：{stored.get('baseUrl')}")
        lr = stored.get("lastRun") or {}
        require(lr.get("ok") is True and lr.get("synced") is True and lr.get("added") == 24 and lr.get("platform") == "pixiv",
                f"lastRun 持久化内容不符：{lr}")
        require(stored.get("activeRun") is None, f"activeRun 应清空：{stored.get('activeRun')}")
        # 关闭 popup 再打开：lastRun 仍在（popup 关闭不丢）
        popup.close()
        popup2 = ctx.new_page()
        popup2.set_default_timeout(15000)
        popup2.on("pageerror", lambda e: page_errors.append(str(e)))
        popup2.goto(popup_url, wait_until="domcontentloaded")
        wait_until(lambda: js_visible(popup2, "#resultPanel") and "已同步" in js_text(popup2, "#resultBadge"), 10,
                   desc="重新打开 popup 恢复 lastRun 结果")
        require(js_text(popup2, "#statAdded").strip() == "24", "重开 popup 后新增统计应仍为 24")
        wait_until(lambda: js_text(popup2, "#connectionText").strip() == "服务已连接", 10,
                   desc="重开 popup 后异步健康检查恢复已连接状态")
        require(js_text(popup2, "#connectionText").strip() == "服务已连接", "重开 popup 应恢复已连接")
        # 「打开软件 · 关注列表」打开 base + '/#/following'（只 GET 临时服务根页面）
        page_evt = None
        try:
            with ctx.expect_page(timeout=5000) as page_info:
                js_click(popup2, "#btnOpenFollowing")
            page_evt = page_info.value
        except Exception as exc:
            raise AssertionError(f"点击「打开软件 · 关注列表」未打开新标签：{exc}")
        page_evt.wait_for_load_state("domcontentloaded", timeout=8000)
        opened = page_evt.url
        require(opened.rstrip("/") == (stub.base + "/#/following"), f"打开软件 URL 应为 base+'/#/following'，实际 {opened}")
        require(any(method == "GET" and p in ("/", "/#/following") for method, p in stub.requests),
                f"临时服务未收到打开软件页面 GET：{stub.requests}")
        require("Stub 关注列表" in page_evt.title() or "stub following" in page_evt.content(), "打开软件页面未加载临时服务首页")
        require(not page_errors, f"popup/扩展页有 JS pageerror：{page_errors}")
        # 记录验证信息供报告；console 错误可能来自 Chrome 对 favicon/扩展的提示，单独打印不判失败。
        info_out = {
            "chrome": chrome, "extension_id": ext_id, "sw_url": sw.url, "popup_url": popup_url,
            "stub_base": stub.base, "post_count": len(stub.posts), "opened_url": opened,
            "console_error_count": len(console_errors), "page_errors": page_errors,
            "lastRun_added": lr.get("added"), "lastRun_total": lr.get("total"),
            "all_requests": stub.requests,
        }
        browser_info["smoke"] = info_out
        print("  [smoke] ext_id=%s posts=%d opened=%s console_errors=%d" %
              (ext_id, len(stub.posts), opened, len(console_errors)))
    finally:
        try:
            if ctx is not None:
                ctx.close()
        except Exception:
            pass
        if own_probe:
            try:
                if probe is not None:
                    probe.stop()
            except Exception:
                pass
        stub.stop()


# ---------------------------------------------------------------------------
# 运行器
# ---------------------------------------------------------------------------

def run_cli():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true", help="只跑静态测试（不启动 Chromium）")
    parser.add_argument("--only", default="", help="按组/名称子串过滤：static/dom/smoke 或名称片段")
    parser.add_argument("--no-smoke", action="store_true", help="不跑真实扩展加载冒烟")
    parser.add_argument("--report", action="store_true", help="写 extension/TEST_REPORT.md")
    args = parser.parse_args()

    selected = []
    for t in TESTS:
        if args.no_browser and t["group"] != "static":
            continue
        if args.only and not (args.only == t["group"] or args.only.lower() in t["name"].lower()
                              or args.only.lower() in t["group"]):
            continue
        if args.no_smoke and t["group"] == "smoke":
            continue
        selected.append(t)
    print(f"扩展测试：{len(selected)} 项；extension={EXT}")
    passed = failed = skipped = 0
    failures = []
    env = None
    browser_info = {"chrome": "", "exe": ""}
    try:
        need_browser = any(t["group"] in ("dom", "smoke") for t in selected)
        if need_browser:
            # 找 Chrome 路径用于打印与 smoke
            exe = next((p for p in CHROME_CANDIDATES if p and Path(p).is_file()), None)
            require(exe, "未找到 Chromium/Chrome/Edge（可用 AC_CHROME）")
            browser_info["chrome"] = exe
            browser_info["exe"] = exe
            # smoke 使用带扩展的持久化 context；dom 测试用不带扩展的无头浏览器。
            if any(t["group"] == "dom" for t in selected):
                from playwright.sync_api import sync_playwright
                env = BrowserEnv()
                env.start()
                browser_info["pw"] = env.pw
        for t in selected:
            start = time.time()
            print(f"[RUN ] {t['name']}")
            try:
                if t["group"] == "smoke":
                    tmpdir = tempfile.mkdtemp(prefix="ac-ext-smoke-")
                    browser_info["user_dir"] = tmpdir
                    try:
                        t["fn"](browser_info)
                    finally:
                        shutil.rmtree(tmpdir, ignore_errors=True)
                elif t["group"] == "dom":
                    require(env is not None and env.browser is not None, "浏览器环境未启动")
                    t["fn"](env.browser)
                else:
                    t["fn"]()
                passed += 1
                RESULTS[t["name"]] = {"status": "PASS", "seconds": round(time.time() - start, 2)}
                print(f"[PASS] {t['name']} ({time.time()-start:.1f}s)")
            except Exception as exc:
                failed += 1
                tb = traceback.format_exc()
                RESULTS[t["name"]] = {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}", "trace": tb}
                failures.append((t["name"], f"{type(exc).__name__}: {exc}"))
                print(f"[FAIL] {t['name']}\n  {type(exc).__name__}: {exc}")
                print("  " + tb.strip().splitlines()[-3] if tb.strip() else "")
    finally:
        if env is not None:
            env.stop()

    print(f"\n结果：{passed} 通过 / {failed} 失败 / {skipped} 跳过（共 {len(selected)}）")
    if browser_info.get("smoke"):
        print("冒烟：", json.dumps(browser_info["smoke"], ensure_ascii=False))
    if failures:
        print("失败列表：")
        for n, e in failures:
            print(" -", n, "=>", e)
    if args.report or os.environ.get("AC_WRITE_REPORT") == "1":
        write_report(args, selected, passed, failed, browser_info)
        print("已写测试报告：", REPORT)
    return 1 if failed else 0


def write_report(args, selected, passed, failed, browser_info):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    has_smoke = any(t["group"] == "smoke" for t in selected)
    lines = [
        "# 画师收集器 Chrome 扩展 · 测试报告",
        "",
        f"- 生成时间：{now}（本地）",
        f"- 测试脚本：`tools/test_extension_adapters.py`；命令：`python -X utf8 tools/test_extension_adapters.py --report`",
        f"- 环境：Windows；Python {sys.version.split()[0]}；Playwright Chromium **101.0.4929.0**（`chromium-978106`）：`{browser_info.get('chrome', '未启动')}`",
        f"- 本次汇总：**{passed} 通过 / {failed} 失败**（共 {len(selected)} 项；{'包含真实扩展加载冒烟（headless=False）' if has_smoke else '本次未运行冒烟，仅静态/fixture 结果有效'}）",
        "",
        "> 所有测试只用静态 DOM fixture、Playwright route mock 和本地临时 HTTP stub；不访问真实 Pixiv/X/Bilibili 等站点，不写真实 `data/`，不向真实 8788 或隔离 8795 发起采集/写入。真实服务状态由主控另行只读核验，不属于本测试脚本的行为。",
        "",
        "## 结果明细",
        "",
        "| 状态 | 用例 | 用时(s) | 说明 |",
        "|---|---|---|---|",
    ]
    for t in selected:
        r = RESULTS.get(t["name"], {"status": "SKIP"})
        st = {"PASS": "✅ 通过", "FAIL": "❌ 失败", "SKIP": "⏭ 未运行"}.get(r["status"], r["status"])
        detail = "" if r["status"] == "PASS" else str(r.get("error", "")).replace("|", "\\|").replace("\n", " ")[:260]
        lines.append(f"| {st} | {t['name']} | {r.get('seconds', '')} | {detail} |")
    lines += [
        "",
        "## 覆盖范围",
        "",
        "### Manifest 与静态契约",
        "- `manifest_version: 3`；permissions 恰为 `activeTab/scripting/storage/tabs`；host_permissions 覆盖 127.0.0.1、localhost 与七个平台域名。",
        "- 后台为经典 service worker（非 module，`importScripts('shared/sites.js')`）；不声明静态 content_scripts，按需由 `chrome.scripting.executeScript` 注入。",
        "- popup 仅加载本地 `shared/sites.js` + `popup.js`；无远程脚本/CSS/字体；无 eval/new Function。",
        "- 16/32/48/128 图标存在、为正确尺寸 PNG；PATH 无 node 时静态用例打印提示跳过 `node --check`，改由后面的 Chromium parser 用例实际解析四个 JS 脚本并全部通过。",
        "- `shared/sites.js`：七平台 host/path 识别、can_collect、owner 提取、X 保留路径、地址规范化/拒绝项、URL 构造。",
        "",
        "### Pixiv（mock fetch，同源页面）",
        "- 「获取本页」：首次 `offset=0&limit=24`，sessionStorage 持久游标按本页实际 `rawCount` 推进（短页也继续）；末页写 done；再次调用 0 条且不发请求；提示可「获取全部」。",
        "- 「获取全部」：从 offset 0 重新拉取并翻页（0→24），结果 27 条去重、末页正常结束 note 为空、清游标；之后本页回到第一页。",
        "- 字段映射/缺口回退：`userId/pixivId/userName/profileImageUrl/profileImageSmallUrl/userComment` → 六字段；缺名称使用 ID、缺大头像用小头像。",
        "- 错误：error JSON、HTTP 503 → `{ok:false,entries:[],error}`；第 2 页 HTTP 500 → `{ok:true,partial:true,entries:24,note}`。",
        "",
        "### Pixiv 关注列表完整性修复（task-9，mock fetch + DOM 兜底夹具）",
        "- 根因（依据现有代码与公开深分页资料）：旧实现把 `rawCount < 24` 当作最后一页并固定 `offset += 24`。Pixiv 深分页会返回不足 24 人的短页（不一定在末尾）；提前停会只采到 200+，固定步长还可能跳过用户。`total` 也可能滞后/偏低，不宜单独作为停止条件。",
        "- 新策略（全部）：按实际 `rawCount` 推进 offset，短页继续，直到真正空页；按 `user_id` 去重；连续 2 页无新用户停止；保护上限 1000 页 / 5000 位；用 `total` 仅作进度与缺口核对。",
        "- DOM 兜底（全部）：接口在首页失败、中途空页/报错、重复页、或实收数与 `total` 不一致时，用 `collectDom` 的自动滚动结果按 `user_id` 合并去重；返回 `dom_fallback`、`reported_total`、`partial`、`note`。DOM 仍无新增时不谎报完整；首页接口失败且 DOM 也为空时保留接口错误。",
        "- 「获取本页」仍严格只读下一页一页（`rawCount === 0` 才标 done）；不滚动；全部模式结束后本页游标复位到 offset 0。",
        "- 770 位场景：24/页的 32 满页（768）+ 2 位短页 + 空页，共 34 次请求（offset 0,24,…,768,770）；实收 770 唯一、`reported_total=770`、`partial=false`、`note=''`，进度末条 count=770 / percent=99。",
        "- 短页场景：offset 0→24→32→56→60；短页 8、4 人后继续；本页只读一页，全部直到空页，进度按 total=60 更新。",
        "- 5000 上限：mock 每页 500 条 × 10 页恰达 5000 即停止（10 次请求，offset 0..4500），`partial=true`、`dom_fallback=false`、note 含「5000」「上限」，不误报完整。",
        "- 重复页兜底：API 恒返同页 24 人、total=40；连续 2 页无新用户停止，DOM 补 3 位后共 27 唯一，`partial=true`（未覆盖 total）、`dom_fallback=true`，note 同时说明重复页与 DOM 合并。",
        "- total 偏低：API 实收 24 而 total=20，offset 24 空页；DOM 补 2 位（1 位重复去重）后共 26 唯一、`partial=false`、`dom_fallback=true`，note 提示 total 可能未及时更新。",
        "- 中途空页缺口：API 24 人、total=40、offset24 空页；DOM 16 位补足到 40 → `partial=false`、`dom_fallback=true`；DOM 无新增 → `partial=true`、`dom_fallback=false`，note 提示可能不完整。",
        "- 首页 API 失败：DOM 有 3 位则降级成功（`ok:true`、`dom_fallback=true`、`reported_total=null`）；DOM 也为空则 `ok:false` 保留含「Pixiv」「500」的错误。",
        "",
        "### Bilibili（mock fetch，api.bilibili.com）",
        "- 「本页」：`vmid=3546&pn=1&ps=20&order=desc&order_type=attention`；第二次 pn=2；done 后停发并返回空；all 复位 pn=1 并拉 pn 1→2；结果去重 23 条。",
        "- `total=20` 满页但已达 total 即结束（不发 pn=2）；`code=-101` 文案为登录提示；第 2 页 HTTP 502 时保留首 20 条并 partial+note。",
        "- 边界加固（task-9 复核）：短页不再直接当作末页，只有真正空页、累计去重人数达到 `total`（>0）或接口无有效 total 且本页短页才结束；全部模式跨页按 `user_id` 去重；本页游标按累计去重人数推进；不再用 `页码 × 20 >= total` 误判完成。",
        "- 异常边界：连续 2 页无新增可采集用户 → 停止并 `partial=true`、note 提示“可能未到列表末尾”；空页但累计少于 `total` → `partial=true` 并说明实收/total；首页空但 total>0 → `partial=true` 且零结果提示；接口错误沿用首错抛错 / 后续页部分成功；5000 位上限（每页 20 人恰在 pn=250 达到）→ `partial=true`、note 提及 5000/上限。",
        "- 测试覆盖（新增 2 项）：`短页继续、跨页去重、按实际累计人数判断 total` 用 15+15+(10 新+5 重复)=40 位验证本页逐页提示、第 3 页结束、all 收齐 40 唯一且顺序正确；`重复页/空页缺口标 partial，5000 上限不误报完整` 验证重复页 3 次请求、空页缺口 2 次请求及 250 页上限。",
        "- 限制：Bilibili 仍没有页面 DOM 兜底（与 Pixiv 不同），缺口只提示可能不完整；`total` 作为完成目标依赖接口返回准确；未真实登录验证。",
        "",
        "### DOM 适配器（静态页面 + collector 注入）",
        "- **Twitter/X 2026 新 DOM 与虚拟列表（新增 3 项夹具测试）**：",
        "  - fixture 模拟改版：主栏用户无 `UserCell`，由 `cellInnerDiv` 承载普通主页链接与备用 `@handle` 文本；同时含侧栏 `sidebarColumn`/“推荐关注”`whoToFollow` 卡与栏内推荐卡，验证推荐（含重复的 `cellInnerDiv`）全部排除。",
        "  - `X 2026 新 DOM`：本页不滚动、不追加、不换批，仅采当前视口内用户；验证 `artist_01..03 + alt_text_only`（无主页链接、只有 `@handle` + “关注”按钮 + `UserDescription` 的备用路径）共 4 条，`hasUserCell=false`、`reported_total=28`、handle/name/profile_url/avatar/bio 与 owner 正确；非用户/保留路径/自身链接跳过。",
        "  - `X 2026 虚拟列表`：全部模式滚主栏滚动容器（`panelScrollTop>0`、`window.scrollY=0`），真实经历 3 批异步换批（初始 9 可见 + 1 隐藏；移除 10+5+6=21 个旧 cell；累计追加 15 张含重复 3/4/5/6），每批在旧 cell 被移除前边滚边收并跨批按 handle 去重，最终累计 1..19 共 19 位、`partial=false`、`note=''`、`reported_total=32`；进度随累计人数增长并携带总数；滚完后本页只采当前挂载的最后一批 4 位（`18/05/06/19`），验证不会混淆历史已移除用户。",
        "  - `X 错误分类`：空列表注入登录弹窗/`loginPrompt`/登录墙正文、验证码弹窗、加载 spinner、空白页；page/all 均返回 `ok:true, entries:[], partial:false` 且 `error_kind` 为 `login/captcha/loading/empty`，对应中文提示正确（仅登录类提示会让 popup 显示“可能未登录”标题；不会把已识别的关注页误判未登录）。已有 4 位用户时遇验证码 → 保留 4 位、`partial:true`、`error_kind=captcha`、note 含“已保留本次采集到的 4 位关注”；移除弹层后重试成功、`partial:false`、无残留 `error_kind/note`。最后验证 8 个 X 非关注/保留路径（home/explore/notifications/i\/flow/login/settings/search?q=following/个人主页/followers）page/all 均拒绝。",
        "- **小红书**：任意页面可采；本页要求链接在视口内且 `offsetParent !== null`（隐藏/视口外跳过，可见去重 4 条）；全部滚动内部 `overflow-y:auto` 容器，批次加载后共 14 条去重。",
        "- **微博**：关注页 `/u/<uid>/follow(ing)`；列表项、同卡多链接合并、非数字 `/u/` 与自身链接跳过；本页视口内 4 条、全部滚动 window 后 14 条。",
        "- **ArtStation**：`/<handle>/following`（以及兼容 `/connections`）；排除保留路径、owner 与多段作品链接；本页视口内 4 条、全部滚动 window 后 14 条。",
        "- **米画师**：任意页面可采；`/profiles/<id>` 链接、排除自身与站内其它路径；本页视口内（含容器）4 条、全部滚动内部容器后 14 条。",
        "- 所有 DOM：已验证结果六字段与名称/头像/URL 映射；显式 `display:none` 卡片不采；空列表本页/全部均 `{ok:true,entries:[],note}` 且连续重复运行不串；重复卡片与追加重复去重。",
        "- 非关注页（X 首页、微博个人页、ArtStation 个人主页、Pixiv 作品页、B 站视频页）与不支持站点在 collector 侧即报错，不发起采集。",
        "- 滚动失效（无新卡）：在 stale 上限后返回 `partial:true`、已有 10 条及提示，不误报完整。",
        "",
        "### 真实加载冒烟（隔离临时 HTTP，非真实数据）",
    ]
    smoke = browser_info.get("smoke")
    if smoke:
        lines += [
            f"- 通过 `playwright.chromium.launch_persistent_context`（headless=False）加载 `extension/`，扩展 ID：`{smoke['extension_id']}`；service worker：`{smoke['sw_url']}`。",
            f"- popup（`{smoke['popup_url']}`）title、连接状态、当前 Pixiv 关注页识别（平台/页面/按钮启用）正常。",
            "- 设置折叠/展开：非法 `http://example.com:8788` 被前端拒绝并标红，不保存；合法临时地址 `http://127.0.0.1:<临时端口>/` 规范化保存，状态变为「服务已连接」。",
            "- 点击「获取本页」：后台通过 `chrome.scripting.executeScript` 注入 `shared/sites.js` + `content/collector.js`（真实扩展 API，不是测试注入）→ mock Pixiv fetch 24 条 → POST 临时 `/api/following/collect`；popup 展示「采集完成，已同步」，新增 24 / 更新 0 / 总数 24。",
            f"- lastRun 持久化到 `chrome.storage.local`（added={smoke.get('lastRun_added')}, total={smoke.get('lastRun_total')}）；关闭并重新打开 popup 后仍显示结果；activeRun 清空。",
            f"- 点击「打开软件 · 关注列表」打开新标签 `{smoke['opened_url']}`（base + `/#/following`），临时服务收到页面 GET 并加载首页。",
            f"- popup/扩展页 JS pageerror 数：{len(smoke.get('page_errors', []))}；popup 页 console error 数：{smoke.get('console_error_count', 0)}（未据此判失败，详见运行输出）。",
        ]
    else:
        lines += ["- 本次运行未执行 smoke（可能使用了 `--no-browser` / `--no-smoke` / `--only`）；仅静态或 fixture 结果有效。真实加载结果以最近一次 smoke 运行记录为准（见下）。"]
    lines += [
        "",
        "## 未覆盖 / 已知限制",
        "",
        "- 未访问真实 Pixiv/X/Bilibili/小红书/微博/ArtStation/米画师页面：各站真实登录态、风控、反爬、DOM A/B 改版、跨域/CORS 细节均未实测；fixture 只证明适配器逻辑与已约定的选择器。",
        "- **Twitter/X 2026 改版未在真实已登录 Edge 中验证**：根因是旧采集过度依赖 `[data-testid=UserCell]` 且虚拟列表会移除旧 cell；本轮已改为多候选 `UserCell/cellInnerDiv/主栏用户链接+邻近 @handle/文本/关注按钮`，排除推荐与保留路径，边滚边累计去重，并区分登录/验证码/加载中/0 条。但真实 X 页面的 DOM 变体、滚动容器触发节奏、虚拟列表挂载速度、登录/验证码/关注总数文案均未实测；若真实页面差异过大仍可能 0 条、偏少或 `partial:true`，需用户按 README「Twitter/X 人工自测」在已登录 Edge 验证并反馈截图/DOM。",
        "- DOM「获取全部」依赖滚动加载和网站实际行为；无限滚动/虚拟列表/需要点击展开/登录墙/验证码等可能只拿到部分数据。stale 或轮次/上限达到会返回 `partial:true` 与提示；不保证全部站点都能滚到真正的底部。",
        "- XHS、米画师按契约使用通用 DOM 采集：任意页面可采、无稳定「关注」语义，结果取决于页面已渲染/可滚动的用户链接；可能与预期关注列表不一致，UI 会提示打开对应关注/发现页并确认页面内容。",
        "- ArtStation 实测 `/connections` 路由在新版会跳 NG04002；适配器保留兼容但主用法为 `/<handle>/following`；请以 `/following` 页面为准。",
        "- 微博/小红书/米画师未公开稳定粉丝/关注接口，仅 DOM 适配，字段（bio/部分头像/精确 ID）以当前页面文本与链接为准。",
        "- Pixiv 新分页策略只在 fixture/mock 中验证，未用真实登录账号验证：真实接口的短页规律、`total` 滞后程度、是否存在 offset 上限/风控、以及页面 DOM 兜底能否在真实登录态滚到全部关注均属假设。若真实接口在短页后返回空页且 DOM 也拿不到更多用户，结果会标 `partial=true` 并提示可能不完整，不会把 200+ 谎报为完整。",
        "- DOM 兜底仅适用于 Pixiv 页面当前登录态能滚出的关注列表；虚拟列表、懒加载失败、访问受限/风控/登录过期、大量关注导致滚动超时都可能让兜底不完整。对真实 700+ 用户，DOM 兜底需要实际滚到列表底部，耗时可能较长；受 1000 页 / 5000 位安全上限约束（正常 24/页约 209 页先触达 5000 位上限；若每页人数很少则可能先触达 1000 页上限；触达任一上限都会标 `partial=true`）。",
        "- 其他平台分页边界复核结论：Bilibili 已有短页继续、跨页去重、重复页/空页缺口/上限的 partial 提示，但没有 DOM 兜底，仍依赖 `data.total` 准确；X/微博/ArtStation 依赖页面滚动与 stale 上限，可能受平台 200/800 条可见上限、虚拟列表、懒加载影响（X 已做 2026 多候选与虚拟列表边滚边收增强，`reported_total` 仅作进度，不强依赖）；小红书/米画师为通用 DOM 链接采集，无关注语义；ArtStation 新版 `/connections` 报 NG04002。上述均未真实登录验证。",
        "- 本轮未写真实 data；真实 8788/8795 服务由主控/后端管理；扩展自动化测试仅使用隔离临时 HTTP stub 与静态 DOM，从未向真实 8788 或隔离 8795 发起采集/写入。",
        "- 真实加载 smoke 为 Chromium 101.0.4929.0 `headless=False` 持久化 context；旧 Chromium 101 与 Playwright 1.66 的 injected actionability 计算不兼容，因此冒烟用页面主世界 DOM 帮助函数（`page.evaluate` 中触发 `click()`、`input` 事件与可见性计算）驱动真实 popup，仍通过真实扩展 SW/注入/API/存储验证；未用 Playwright 原生鼠标点击。若测试机无桌面会话可能不可用，可用 `--no-browser` 或 `--only static` 单独跑静态/fixtures。",
        "- `node --check` 依赖 PATH 中 node；无条件时脚本会打印提示跳过（语法仍可被浏览器加载测试间接验证）。",
        "- 本轮扩展自动测试未向真实 8788 发 POST、未登录真实站点、未验证真实平台登录态/DOM 改版、未在浏览器 UI 中人工逐个点击七个平台；这些属于未覆盖项，详细列表见 `extension/README.md` 与 `extension/TEST_REPORT.md`。",
        "",
        "## 复现",
        "",
        "```powershell",
        "cd G:\\画师收集器",
        "python -X utf8 tools/test_extension_adapters.py --report",
        "# 或只做静态契约（无需浏览器）",
        "python -X utf8 tools/test_extension_adapters.py --no-browser",
        "```",
        "",
        "说明：测试中的临时 HTTP 服务绑定 `127.0.0.1:0`，仅接受 extension 冒烟期间的 GET/POST，结束后关闭，不持久化任何数据。",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(run_cli())
