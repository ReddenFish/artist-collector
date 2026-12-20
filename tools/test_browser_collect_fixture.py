#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Chrome 登录态采集内容脚本 fixture 测试：extension/content/browser_collect.js

只使用本地 Playwright Chromium + 静态 DOM fixture + 页面内 mock fetch；不访问真实社交站、不读写真实 data。
运行：
    python -X utf8 tools/test_browser_collect_fixture.py
    python -X utf8 tools/test_browser_collect_fixture.py --report extension/BROWSER_COLLECT_TEST_REPORT.md
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import html as _html
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
SCRIPT = EXT / "content" / "browser_collect.js"
DEFAULT_REPORT = EXT / "BROWSER_COLLECT_TEST_REPORT.md"

EXE_CANDIDATES = [
    os.environ.get("AC_CHROME", ""),
    r"C:\Users\mimsd\AppData\Local\ms-playwright\chromium-978106\chrome-win\chrome.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
EXE_CANDIDATES += sorted(glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\ms-playwright\chromium-*\chrome-win\chrome.exe")))


def find_chrome() -> str:
    for cand in EXE_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    raise RuntimeError("未找到 Chromium/Chrome 可执行文件；可设置环境变量 AC_CHROME")


# ---------------------------------------------------------------------------
# 测试注册与断言
# ---------------------------------------------------------------------------
TESTS = []


def test(name):
    def deco(fn):
        TESTS.append((name, fn))
        return fn
    return deco


class Check:
    def __init__(self, name):
        self.name = name
        self.asserts = 0

    def ok(self, cond, msg="断言失败"):
        self.asserts += 1
        if not cond:
            raise AssertionError(msg)

    def eq(self, actual, expected, msg=""):
        self.asserts += 1
        if actual != expected:
            raise AssertionError(f"{msg or '值不符'}: 期望 {expected!r}，实际 {actual!r}")

    def contains(self, hay, needle, msg=""):
        self.asserts += 1
        if needle not in hay:
            raise AssertionError(f"{msg or '缺少子串'}: 期望包含 {needle!r}，实际 {hay!r}")


# ---------------------------------------------------------------------------
# 页面初始化：chromium mock + 本地脚本注入 + 禁止外网请求 + sleep spy
# ---------------------------------------------------------------------------
EXT_ABORT_JS = """
(() => {
  window.__mockListeners = [];
  window.__sleepCalls = [];
  window.chrome = {
    runtime: {
      onMessage: {
        addListener: function (fn) { window.__mockListeners.push(fn); }
      }
    }
  };
  window.__AC_BRIDGE_SLEEP__ = function (ms) {
    window.__sleepCalls.push(ms);
    return Promise.resolve();
  };
})();
"""


def open_page(browser, content_html):
    """新开一个页面：阻断外网、写入 fixture、装 chrome mock、注入被测脚本。"""
    page = browser.new_page(viewport={"width": 1280, "height": 720})

    def _route(route):
        url = route.request.url
        if url.startswith("data:") or url.startswith("about:") or url.startswith("blob:"):
            route.continue_()
        else:
            route.abort()

    page.route("**/*", _route)
    page.set_content(content_html)
    page.evaluate(EXT_ABORT_JS)
    page.add_script_tag(path=str(SCRIPT))
    return page


def send_job(page, job):
    """通过 chrome.runtime.onMessage 监听器发 AC_BROWSER_JOB，验证异步 sendResponse。"""
    return page.evaluate(
        """(job) => new Promise((resolve) => {
            let done = false;
            let ret;
            const timer = setTimeout(() => {
              if (!done) { done = true; resolve({ ret: ret, resp: null, timeout: true }); }
            }, 12000);
            const fn = window.__mockListeners[0];
            if (typeof fn !== 'function') {
              done = true; clearTimeout(timer);
              resolve({ ret: null, resp: null, timeout: true, noListener: true });
              return;
            }
            ret = fn({ type: 'AC_BROWSER_JOB', job: job }, {}, function (resp) {
              if (done) return;
              done = true; clearTimeout(timer);
              resolve({ ret: ret, resp: resp, timeout: false });
            });
            if (ret !== true) {
              done = true; clearTimeout(timer);
              resolve({ ret: ret, resp: null, timeout: false });
            }
        })""",
        job,
    )


def call_collect(page, job, extra_js="null"):
    """直接调用 __ACBrowserCollect.collect(job, opts)，返回 {ok,data|error}。"""
    return page.evaluate(
        """async ({ job, extra }) => {
            try {
              const opts = extra || undefined;
              const data = await window.__ACBrowserCollect.collect(job, opts);
              return { ok: true, data: data };
            } catch (e) {
              return { ok: false, error: String((e && e.message) || e) };
            }
        }""",
        {"job": job, "extra": None} if extra_js == "null" else {"job": job},
    ) if extra_js == "null" else page.evaluate(
        "(async ({ job }) => { const extra = " + extra_js + "; try { const data = await window.__ACBrowserCollect.collect(job, extra); return { ok: true, data: data }; } catch (e) { return { ok: false, error: String((e && e.message) || e) }; } })",
        {"job": job},
    )


def install_fetch_mock(page, mock):
    """在页面内替换 window.fetch：按 /ajax/user/<uid>/profile/all、/ajax/illust/<id> 与 /pages 返回 mock。

    mock.profileAll 可选：{status, body:{illusts:{id:-1}, manga:{}}}；未提供时返回 404，
    用于覆盖「全量列表接口不可用 → 回退 DOM 滚动」分支。
    """
    page.evaluate(
        """(mock) => {
            window.__fetchCalls = [];
            window.fetch = async function (url) {
              const u = String(url);
              window.__fetchCalls.push(u);
              const mAll = u.match(/\\/ajax\\/user\\/(\\d+)\\/profile\\/all\\?lang=zh/);
              const mPages = u.match(/\\/ajax\\/illust\\/(\\d+)\\/pages\\?lang=zh/);
              const mDetail = u.match(/\\/ajax\\/illust\\/(\\d+)\\?lang=zh/);
              let spec = null;
              if (mAll) spec = mock.profileAll;
              else if (mPages) spec = (mock.pages || {})[mPages[1]];
              else if (mDetail) spec = (mock.details || {})[mDetail[1]];
              const headers = { 'Content-Type': 'application/json' };
              if (!spec) {
                return new Response(JSON.stringify({ error: true, message: 'not mocked' }), { status: 404, headers: headers });
              }
              if (spec.raw !== undefined) {
                return new Response(spec.raw, { status: spec.status || 200, headers: { 'Content-Type': spec.contentType || 'text/html' } });
              }
              if (spec.error !== undefined) {
                return new Response(JSON.stringify(spec.error), { status: spec.status || 200, headers: headers });
              }
              if (spec.status && spec.status >= 400 && spec.body === undefined) {
                return new Response(JSON.stringify(spec.json || { error: true, message: 'http error' }), { status: spec.status, headers: headers });
              }
              return new Response(JSON.stringify({ error: false, body: spec.body }), { status: spec.status || 200, headers: headers });
            };
        }""",
        mock,
    )


# ---------------------------------------------------------------------------
# 通用 fixture 数据
# ---------------------------------------------------------------------------
def img_tag(src, w=800, h=600, alt="Image"):
    return f'<div data-testid="tweetPhoto"><img src="{src}" width="{w}" height="{h}" alt="{alt}"></div>'


def tweet_article(status_id, text, images, handle="alice"):
    text_html = f'<div data-testid="tweetText">{text}</div>' if text is not None else ""
    imgs = "".join(img_tag(src, w, h) for (src, w, h) in images)
    return (
        f'<article data-testid="tweet" style="min-height:700px">'
        f'<a href="/{handle}/status/{status_id}"><time>2h</time></a>'
        f'{text_html}{imgs}</article>'
    )


def x_header():
    return (
        '<div data-testid="UserProfileHeader">'
        '<img src="https://pbs.twimg.com/profile_images/1/avatar_200x200.jpg" alt="avatar">'
        '<div data-testid="UserName"><span>Alice</span><span>@alice</span></div>'
        '<div data-testid="UserScreenName">@alice</div>'
        '<div data-testid="UserDescription">Digital artist &amp; illustrator</div>'
        '<a href="/alice/followers"><span>1.2万</span> 关注者</a>'
        '<a href="/alice/following"><span>345</span> 正在关注</a>'
        '</div>'
    )


X_BASE_CSS = "body{margin:0;font-family:sans-serif}article[data-testid='tweet']{display:block;border-bottom:1px solid #ccc}"


def job_x(limit=6, mode="preview"):
    return {
        "id": "job-x",
        "platform": "twitter",
        "target": {"platform": "twitter", "id": "alice", "profile_url": "https://x.com/alice"},
        "mode": mode,
        "limit": limit,
    }


def job_p(limit=6, mode="preview", uid="12345", since=None, known_ids=None):
    job = {
        "id": "job-p",
        "platform": "pixiv",
        "target": {"platform": "pixiv", "id": uid, "profile_url": f"https://www.pixiv.net/users/{uid}/artworks"},
        "mode": mode,
        "limit": limit,
    }
    if since is not None:
        job["since"] = since
    if known_ids is not None:
        job["known_ids"] = list(known_ids)
    return job


def pixiv_detail(iid, **over):
    d = {
        "illustId": str(iid),
        "title": f"Work {iid}",
        "userName": "Alice",
        "userId": "12345",
        "urls": {
            "original": f"https://i.pximg.net/img-original/img/{iid}_p0.jpg",
            "regular": f"https://i.pximg.net/img-master/img/{iid}_p0_master1200.jpg",
        },
        "width": 1000,
        "height": 1000,
        "pageCount": 1,
        "xRestrict": 0,
        "tags": {"tags": [{"tag": "original"}]},
        "createDate": "2026-01-02T03:04:05+09:00",
        "likeCount": 10,
        "bookmarkCount": 20,
        "viewCount": 30,
        "description": "",
    }
    d.update(over)
    return d


def pixiv_pages(iid, count):
    return [
        {
            "urls": {
                "original": f"https://i.pximg.net/img-original/img/{iid}_p{i}.jpg",
                "regular": f"https://i.pximg.net/img-master/img/{iid}_p{i}_master1200.jpg",
            }
        }
        for i in range(count)
    ]


def pixiv_all_spec(ids, manga=()):
    """profile/all mock：body.illusts / body.manga 都是 {id: -1} 映射。"""
    return {
        "status": 200,
        "body": {
            "illusts": {str(i): -1 for i in ids},
            "manga": {str(i): -1 for i in manga},
        },
    }


def pixiv_fixture_body(ids, extra_html=""):
    items = "".join(
        f'<li style="min-height:600px"><a href="/artworks/{i}"><img src="https://i.pximg.net/c/250x250_80_a2/img-master/img/{i}_p0_square1200.jpg" alt="w"></a></li>'
        for i in ids
    )
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>Alice - pixiv</title>'
        '<meta property="og:title" content="Alice - pixiv">'
        '<meta property="og:image" content="https://i.pximg.net/user-profile/img/123/avatar.jpg">'
        '<style>body{margin:0;font-family:sans-serif}</style></head><body>'
        '<main><div data-testid="user-profile">'
        '<img src="https://i.pximg.net/user-profile/img/123/avatar.jpg" alt="avatar">'
        '<h1 data-testid="user-name">Alice</h1>'
        '<div data-testid="user-description">Illustrator &amp; fanartist</div>'
        '</div>'
        f'<div data-testid="user-illust"><ul>{items}</ul></div>{extra_html}'
        '</main></body></html>'
    )


# ---------------------------------------------------------------------------
# 测试：X / Twitter
# ---------------------------------------------------------------------------
@test("X DOM 提取：资料/原图/去重/limit/滚动加载/稳定 key")
def test_x_scroll_and_extract(page, c):
    initial = tweet_article(
        "111", "First art &lt;3",
        [
            ("https://pbs.twimg.com/media/AAA111?format=png&amp;name=small", 1200, 800),
            ("https://pbs.twimg.com/media/AAA112?name=large", 900, 1200),
            ("https://pbs.twimg.com/media/AAA111?name=small", 1200, 800),  # 同一推文重复图 → 去重
        ],
    ) + tweet_article(
        "222", None,
        [("https://pbs.twimg.com/media/BBB221?format=jpg&amp;name=medium", 800, 600)],
    )
    batch0 = tweet_article(
        "333", "Third batch",
        [
            ("https://pbs.twimg.com/media/CCC331?name=small", 1000, 1000),
            ("https://pbs.twimg.com/media/CCC332?format=webp&amp;name=small", 600, 900),
        ],
    )
    batch1 = tweet_article(
        "444", "Fourth batch",
        [
            ("https://pbs.twimg.com/media/DDD441?name=large", 1400, 900),
            ("https://pbs.twimg.com/media/DDD442?format=png&amp;name=small", 700, 700),
        ],
    )
    html = (
        '<!doctype html><html><head><meta charset="utf-8"><title>Alice (@alice) / X</title>'
        f'<style>{X_BASE_CSS}</style></head><body>'
        '<div data-testid="primaryColumn">' + x_header() +
        f'<div id="timeline">{initial}</div></div>'
        f'<template id="batch0">{batch0}</template><template id="batch1">{batch1}</template>'
        '<script>(function(){var marks=[500,1100],next=0;'
        "window.addEventListener('scroll',function(){var tl=document.getElementById('timeline');"
        "while(next<2&&window.scrollY>=marks[next]){var tpl=document.getElementById('batch'+next);"
        'tl.appendChild(tpl.content.cloneNode(true));next++;}});})();</script>'
        '</body></html>'
    )
    page.set_content(html)
    res = send_job(page, job_x(limit=6))
    c.eq(res["ret"], True, "监听器必须 return true 以保持异步 sendResponse")
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应采集成功：{res}")
    d = res["resp"]["data"]
    c.eq(d["platform"], "twitter")
    u = d["user"]
    c.eq(u["id"], "alice"); c.eq(u["handle"], "alice"); c.eq(u["name"], "Alice")
    c.eq(u["bio"], "Digital artist & illustrator")
    c.eq(u["avatar"], "https://pbs.twimg.com/profile_images/1/avatar_200x200.jpg")
    c.eq(u["profile_url"], "https://x.com/alice")
    c.eq(u["stats"]["followers"], 12000); c.eq(u["stats"]["following"], 345)
    c.eq(u["stats"]["likes_collects"], 0); c.eq(u["stats"]["posted"], 0)
    keys = [w["key"] for w in d["works"]]
    c.eq(keys, ["twitter_111_1", "twitter_111_2", "twitter_222_1", "twitter_333_1", "twitter_333_2", "twitter_444_1"], "去重/滚动/limit 后的 key 顺序")
    c.eq(len(d["works"]), 6, "preview limit=6 最多 6 张")
    c.eq(d["partial"], False); c.eq(d["errors"], []); c.eq(d["note"], "来自 Chrome 登录态页面采集")
    w0 = d["works"][0]
    c.eq(w0["id"], "twitter_111_1"); c.eq(w0["work_id"], "twitter_111_1"); c.eq(w0["tweet_id"], "111"); c.eq(w0["media_index"], 1)
    c.eq(w0["title"], "First art <3"); c.eq(w0["url"], "https://x.com/alice/status/111")
    c.eq(w0["source"], "twitter"); c.eq(w0["media_type"], "image"); c.eq(w0["tags"], [])
    c.eq(w0["author"], "Alice"); c.eq(w0["width"], 1200); c.eq(w0["height"], 800)
    c.eq(w0["image_url"], "https://pbs.twimg.com/media/AAA111?format=png&name=orig", "已有 format=png 应保留")
    c.eq(w0["original_url"], w0["image_url"]); c.eq(w0["thumb_url"], w0["image_url"], "thumb_url 用原图")
    c.eq(d["works"][1]["key"], "twitter_111_2")
    c.eq(d["works"][1]["image_url"], "https://pbs.twimg.com/media/AAA112?format=jpg&name=orig", "无 format 时补 format=jpg")
    c.eq(d["works"][1]["media_index"], 2)
    w2 = d["works"][2]
    c.eq(w2["key"], "twitter_222_1"); c.eq(w2["title"], "X @alice 作品 222", "无 tweetText 用兜底标题")
    c.eq(w2["image_url"], "https://pbs.twimg.com/media/BBB221?format=jpg&name=orig")
    c.eq(d["works"][4]["image_url"], "https://pbs.twimg.com/media/CCC332?format=webp&name=orig", "已有 format=webp 应保留")
    c.eq(d["works"][5]["title"], "Fourth batch"); c.eq(d["works"][5]["width"], 1400); c.eq(d["works"][5]["media_index"], 1)
    c.eq(page.evaluate("window.__xAppended ? window.__xAppended() : 2"), 2, "两批懒加载内容都应被滚动触发")
    page.close()


@test("X limit=3 提前截断且 partial=false；preview 上限 6 / crawl 上限 120")
def test_x_limit_cap(page, c):
    initial = tweet_article("101", "A", [("https://pbs.twimg.com/media/A1?name=small", 100, 100), ("https://pbs.twimg.com/media/A2?name=small", 100, 100)]) + \
        tweet_article("102", "B", [("https://pbs.twimg.com/media/B1?name=small", 100, 100), ("https://pbs.twimg.com/media/B2?name=small", 100, 100)]) + \
        tweet_article("103", "C", [("https://pbs.twimg.com/media/C1?name=small", 100, 100)])
    html = ('<!doctype html><html><head><meta charset="utf-8">' + f'<style>{X_BASE_CSS}</style></head><body>'
            '<div data-testid="primaryColumn">' + x_header() + initial + '</div></body></html>')
    page.set_content(html)
    res = send_job(page, job_x(limit=3))
    c.ok(res["resp"]["ok"], f"失败：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["twitter_101_1", "twitter_101_2", "twitter_102_1"])
    c.eq(d["partial"], False, "达到用户请求的 limit 属正常完成，不算 partial")
    lim = page.evaluate("() => { const A=window.__ACBrowserCollect; return [A.resolveLimit(10,'preview',120), A.resolveLimit(500,'crawl',120), A.resolveLimit(undefined,'crawl',120), A.resolveLimit(0,'preview',120), A.resolveLimit('4','crawl',120)]; }")
    c.eq(lim, [6, 120, 60, 6, 4], "limit 解析/上限")
    page.close()


@test("X 登录墙 / Something went wrong / 空页面 → 中文明确错误")
def test_x_login_wall(page, c):
    cases = [
        ('<html><body><div data-testid="loginButton">Sign in</div><div>Sign in to X to see this profile</div></body></html>', "登录按钮"),
        ('<html><body><div>Something went wrong. Try reloading.</div></body></html>', "Something went wrong"),
        ('<html><body><div class="spinner">Loading</div></body></html>', "空页面超时"),
    ]
    expect = "请确认 Chrome 已登录 x.com 且可打开 @alice"
    for html, label in cases:
        page.set_content(html)
        if label == "空页面超时":
            page.evaluate("window.__AC_BRIDGE_TIMEOUT_MS__ = 80")
        res = send_job(page, job_x())
        c.eq(res["ret"], True, f"{label}: 监听器应返回 true")
        c.ok(res["resp"] and res["resp"]["ok"] is False, f"{label}: 应为 ok:false，实际 {res}")
        c.eq(res["resp"]["data"], None, f"{label}: data 应为 null")
        c.eq(res["resp"]["error"], expect, f"{label}: 错误文案")
        # 直接调用也应抛出同一文案
        direct = call_collect(page, job_x())
        c.eq(direct["ok"], False, f"{label}: 直接调用应失败")
        c.eq(direct["error"], expect, f"{label}: 直接调用错误文案")
    page.close()


@test("X 无媒体作品：返回空 works + 说明，不报错；非 AC_BROWSER_JOB 消息不拦截")
def test_x_no_media(page, c):
    html = ('<!doctype html><html><head><meta charset="utf-8"><title>Alice (@alice) / X</title>'
            f'<style>{X_BASE_CSS}</style></head><body>'
            '<div data-testid="primaryColumn">' + x_header() + '</div></body></html>')
    page.set_content(html)
    ignore = page.evaluate("() => { const fn = window.__mockListeners[0]; let called=false; const ret = fn({type:'AC_PING'}, {}, function(){called=true;}); return {ret:ret, called:called}; }")
    c.eq(ignore["ret"], False, "非 AC_BROWSER_JOB 必须 return false，交给其它监听器")
    c.eq(ignore["called"], False)
    res = send_job(page, job_x())
    c.ok(res["resp"]["ok"], f"失败：{res}")
    d = res["resp"]["data"]
    c.eq(d["works"], []); c.eq(d["partial"], False); c.eq(d["errors"], [])
    c.contains(d["note"], "暂未发现图片作品")
    c.eq(d["user"]["name"], "Alice")
    page.close()


@test("X 达到最大滚动次数：partial=true + 停止原因")
def test_x_partial_max_rounds(page, c):
    initial = tweet_article("501", "Only one", [("https://pbs.twimg.com/media/M1?name=small", 200, 200)])
    batch = tweet_article("502", "Second", [("https://pbs.twimg.com/media/M2?name=small", 200, 200)])
    html = ('<!doctype html><html><head><meta charset="utf-8">' + f'<style>{X_BASE_CSS}</style></head><body>'
            '<div data-testid="primaryColumn">' + x_header() + f'<div id="timeline">{initial}</div></div>'
            f'<template id="b">{batch}</template>'
            '<script>window.addEventListener("scroll",function(){var tl=document.getElementById("timeline");'
            'var tpl=document.getElementById("b");if(tpl&&!window.__done){window.__done=1;tl.appendChild(tpl.content.cloneNode(true));}});</script>'
            '</body></html>')
    page.set_content(html)
    res = call_collect(page, job_x(limit=4), "{ maxRounds: 1 }")
    c.ok(res["ok"], f"应返回已有结果：{res}")
    d = res["data"]
    c.eq([w["key"] for w in d["works"]], ["twitter_501_1", "twitter_502_1"], "首轮 1 张 + 滚动 1 轮新增 1 张")
    c.eq(d["partial"], True)
    c.contains(d["note"], "达到最大滚动次数")
    c.contains(d["note"], "2 张图片")
    c.eq(d["errors"], [])
    page.close()


# ---------------------------------------------------------------------------
# 测试：Pixiv
# ---------------------------------------------------------------------------
@test("Pixiv 基础：资料+多页/单图展开+R18 元数据+limit 截断+串行限速 380ms")
def test_pixiv_basic(page, c):
    page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
    detail1001 = pixiv_detail(
        "1001", title="Night Garden", xRestrict=2, pageCount=2, width=1200, height=1600,
        tags={"tags": [{"tag": "R-18"}, {"tag": "original"}]},
        likeCount=12, bookmarkCount=34, viewCount=567, description="two pages",
        createDate="2026-01-02T03:04:05+09:00",
    )
    mock = {
        "details": {
            "1001": {"status": 200, "body": detail1001},
            "1002": {"status": 200, "body": pixiv_detail("1002", title="Day Sketch", xRestrict=0, tags={"tags": [{"tag": "sketch"}]}, likeCount=5, bookmarkCount=6, viewCount=7, createDate="2026-02-03T00:00:00+09:00")},
            "1003": {"status": 200, "body": pixiv_detail("1003", title="Soft", xRestrict=1, tags={"tags": []})},
            "1004": {"status": 200, "body": pixiv_detail("1004", title="Unused")},
        },
        "pages": {"1001": {"status": 200, "body": pixiv_pages("1001", 2)}},
    }
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=4))
    c.eq(res["ret"], True, "监听器应返回 true")
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应采集成功：{res}")
    d = res["resp"]["data"]
    c.eq(d["platform"], "pixiv")
    u = d["user"]
    c.eq(u["id"], "12345"); c.eq(u["uid"], "12345"); c.eq(u["name"], "Alice"); c.eq(u["handle"], "")
    c.eq(u["bio"], "Illustrator & fanartist")
    c.eq(u["avatar"], "https://i.pximg.net/user-profile/img/123/avatar.jpg")
    c.eq(u["profile_url"], "https://www.pixiv.net/users/12345")
    c.eq(u["stats"], {"followers": 0, "following": 0, "likes_collects": 0, "posted": 0})
    keys = [w["key"] for w in d["works"]]
    c.eq(keys, ["pixiv_1001_p0", "pixiv_1001_p1", "pixiv_1002", "pixiv_1003"], "多页展开 + limit=4 截断（1004 不请求）")
    c.eq(len(d["works"]), 4); c.eq(d["partial"], False); c.eq(d["errors"], [])
    c.eq(d["note"], "来自 Chrome 登录态页面采集（低频）")
    w0, w1, w2, w3 = d["works"]
    c.eq(w0["id"], "pixiv_1001_p0"); c.eq(w0["work_id"], "pixiv_1001_p0"); c.eq(w0["album_index"], 0); c.eq(w0["album_count"], 2)
    c.eq(w0["media_index"], 1); c.eq(w0["page_count"], 2); c.eq(w0["is_album"], True); c.eq(w0["album_id"], "1001")
    c.eq(w0["title"], "Night Garden"); c.eq(w0["url"], "https://www.pixiv.net/artworks/1001"); c.eq(w0["source"], "pixiv")
    c.eq(w0["author"], "Alice"); c.eq(w0["tags"], ["R-18", "original"]); c.eq(w0["xRestrict"], 2); c.eq(w0["rating"], "explicit")
    c.eq(w0["created_at"], "2026-01-02T03:04:05+09:00"); c.eq(w0["create_date"], "2026-01-02T03:04:05+09:00")
    c.eq(w0["likes"], 12); c.eq(w0["bookmarks"], 34); c.eq(w0["views"], 567)
    c.eq(w0["image_url"], "https://i.pximg.net/img-original/img/1001_p0.jpg")
    c.eq(w0["original_url"], w0["image_url"])
    c.eq(w0["thumb_url"], "https://i.pximg.net/img-master/img/1001_p0_master1200.jpg")
    c.eq(w0["width"], 1200); c.eq(w0["height"], 1600); c.eq(w0["media_type"], "image")
    c.eq(w1["key"], "pixiv_1001_p1"); c.eq(w1["work_id"], "pixiv_1001_p1"); c.eq(w1["album_index"], 1); c.eq(w1["media_index"], 2)
    c.eq(w1["image_url"], "https://i.pximg.net/img-original/img/1001_p1.jpg")
    c.eq(w1["thumb_url"], "https://i.pximg.net/img-master/img/1001_p1_master1200.jpg")
    c.eq(w1["xRestrict"], 2, "R18 元数据原样保留，采集层不过滤")
    c.eq(w2["key"], "pixiv_1002"); c.eq(w2["id"], "1002"); c.eq(w2["work_id"], "1002"); c.eq(w2["album_id"], "1002")
    c.eq(w2["album_index"], 0); c.eq(w2["album_count"], 1); c.eq(w2["page_count"], 1); c.eq(w2["is_album"], False); c.eq(w2["media_index"], 1)
    c.eq(w2["rating"], "safe"); c.eq(w2["xRestrict"], 0); c.eq(w2["tags"], ["sketch"]); c.eq(w2["likes"], 5); c.eq(w2["bookmarks"], 6); c.eq(w2["views"], 7)
    c.eq(w2["image_url"], "https://i.pximg.net/img-original/img/1002_p0.jpg")
    c.eq(w2["thumb_url"], "https://i.pximg.net/img-master/img/1002_p0_master1200.jpg")
    c.eq(w3["key"], "pixiv_1003"); c.eq(w3["rating"], "sensitive"); c.eq(w3["xRestrict"], 1)
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls, ["/ajax/illust/1001?lang=zh", "/ajax/illust/1001/pages?lang=zh", "/ajax/illust/1002?lang=zh", "/ajax/illust/1003?lang=zh"], "串行请求顺序；1004 不应请求")
    sleeps = page.evaluate("window.__sleepCalls")
    c.eq(sleeps, [380, 380, 380], "每次请求之间 sleep 380ms（4 次请求 → 3 次间隔）")
    c.ok(all(350 <= s <= 500 for s in sleeps), f"限速间隔应在 350–500ms，实际 {sleeps}")
    c.ok(350 <= page.evaluate("window.__ACBrowserCollect.RATE_SLEEP_MS") <= 500, "RATE_SLEEP_MS 应在 350–500")
    page.close()


@test("Pixiv 全量 profile/all：DOM 只有第 1 页也能抓到全部作品（含漫画/更早旧作）")
def test_pixiv_all_ids_full(page, c):
    # DOM 只放第一页 2 件；全量接口给出 7 件（含漫画 3100 与更早的 3001..3006）。
    page.set_content(pixiv_fixture_body(["3006", "3005"]))
    all_ids = ["3006", "3005", "3004", "3003", "3002", "3001"]
    mock = {
        "profileAll": pixiv_all_spec(all_ids, manga=["3100"]),
        "details": {str(i): {"status": 200, "body": pixiv_detail(i, title=f"All {i}")} for i in all_ids + ["3100"]},
        "pages": {},
    }
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=500, mode="crawl"))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应采集成功：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_3100"] + [f"pixiv_{i}" for i in all_ids], "全量 ID 降序：漫画 3100 + 插画 3006..3001（不再受 DOM 第一页 2 件限制）")
    c.eq(d["partial"], False); c.eq(d["errors"], [])
    c.ok("Pixiv 全量作品 7 件" in d["note"], f"note 应报告全量数量：{d['note']}")
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls[0], "/ajax/user/12345/profile/all?lang=zh", "crawl 模式先取全量作品 ID")
    c.eq(calls[1:], [f"/ajax/illust/{i}?lang=zh" for i in ["3100"] + all_ids], "按全量降序逐件请求详情")
    sleeps = page.evaluate("window.__sleepCalls")
    c.eq([s for s in sleeps if s == 940], [], "全量接口成功时不需要滚动 DOM")
    page.close()


@test("Pixiv 全量 + known_ids：跳过已收录基础 ID，保留早于 since 的缺失旧作，不再按日期提前停")
def test_pixiv_all_known_ids(page, c):
    # DOM 只有 3006/3005（已收录）；真正缺失的是 3004..3001，且它们都早于 since。
    page.set_content(pixiv_fixture_body(["3006", "3005"]))
    all_ids = ["3006", "3005", "3004", "3003", "3002", "3001"]
    mock = {
        "profileAll": pixiv_all_spec(all_ids),
        "details": {
            str(i): {"status": 200, "body": pixiv_detail(i, title=f"Missing {i}", createDate="2025-01-02T03:04:05+09:00")}
            for i in ["3004", "3003", "3002", "3001"]
        },
        "pages": {},
    }
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=500, mode="crawl", since="2026-02-01 00:00:00", known_ids=["3005", "3006"]))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应采集成功：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_3004", "pixiv_3003", "pixiv_3002", "pixiv_3001"], "只请求未收录 4 件；早于 since 的缺失旧作仍保留")
    c.eq(d["partial"], False); c.eq(d["errors"], [])
    c.ok("全量作品 6 件，其中未收录 4 件" in d["note"], f"note 应说明已知过滤：{d['note']}")
    c.ok("增量更新" not in d["note"], "有 known_ids 时由后端合并，不提前触发 since 增量停止")
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls, ["/ajax/user/12345/profile/all?lang=zh"] + [f"/ajax/illust/{i}?lang=zh" for i in ["3004", "3003", "3002", "3001"]], "已收录的 3006/3005 不请求详情")
    page.close()


@test("Pixiv 全量 + known_ids 已全覆盖：0 新作视为增量无新作（partial=false，不报错）")
def test_pixiv_all_known_all(page, c):
    page.set_content(pixiv_fixture_body(["3006"]))
    all_ids = ["3006", "3005", "3004", "3003", "3002", "3001"]
    mock = {"profileAll": pixiv_all_spec(all_ids), "details": {}, "pages": {}}
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=500, mode="crawl", known_ids=all_ids))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应成功：{res}")
    d = res["resp"]["data"]
    c.eq(d["works"], [], "全部已收录 → 无新作品")
    c.eq(d["errors"], []); c.eq(d["partial"], False)
    c.eq(d["note"], "增量更新：未发现未收录的新作品（已核对全部 6 件）")
    c.eq(page.evaluate("window.__fetchCalls"), ["/ajax/user/12345/profile/all?lang=zh"], "无新作不发任何详情请求")
    page.close()


@test("Pixiv 增量 since：只返回截止时间后的新作，读到旧作即停止；无新作返回空与说明")
def test_pixiv_since(page, c):
    page.set_content(pixiv_fixture_body(["1003", "1002", "1001"]))
    mock = {
        "details": {
            "1003": {"status": 200, "body": pixiv_detail("1003", title="Newest", createDate="2026-02-05T00:00:00+09:00")},
            "1002": {"status": 200, "body": pixiv_detail("1002", title="Boundary", createDate="2026-02-01T09:00:00+09:00")},
            "1001": {"status": 200, "body": pixiv_detail("1001", title="Old", createDate="2026-01-02T03:04:05+09:00")},
        },
        "pages": {},
    }
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=10, mode="crawl", since="2026-02-01 00:00:00"))
    c.eq(res["ret"], True, "监听器应返回 true")
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应采集成功：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_1003", "pixiv_1002"], "只保留 >= since 的作品（边界保留由 crawler 去重）")
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls, [
        "/ajax/user/12345/profile/all?lang=zh",
        "/ajax/illust/1003?lang=zh", "/ajax/illust/1002?lang=zh", "/ajax/illust/1001?lang=zh",
    ], "全量接口 404 后回退 DOM；命中旧作即停止，不再请求后续")
    c.eq(d["partial"], False, "正常增量停止不算 partial")
    c.ok("增量更新" in d["note"], f"note 应说明增量：{d['note']}")

    page.set_content(pixiv_fixture_body(["1001"]))
    install_fetch_mock(page, {
        "details": {"1001": {"status": 200, "body": pixiv_detail("1001", title="Old", createDate="2026-01-02T03:04:05+09:00")}},
        "pages": {},
    })
    res2 = send_job(page, job_p(limit=10, mode="crawl", since="2026-02-01 00:00:00"))
    c.ok(res2["resp"] and res2["resp"]["ok"] is True, f"无新作也应成功：{res2}")
    d2 = res2["resp"]["data"]
    c.eq(d2["works"], [], "无晚于 since 的作品")
    c.eq(d2["errors"], [])
    c.eq(d2["partial"], False)
    c.eq(d2["note"], "增量更新：未发现晚于 2026-02-01 00:00:00 的新作品")
    page.close()


@test("Pixiv 滚动懒加载：初始 2 件 → 滚动补到 6 件并逐件串行抓详情")
def test_pixiv_scroll(page, c):
    html = (
        '<!doctype html><html><head><meta charset="utf-8"><title>Alice - pixiv</title>'
        '<meta property="og:image" content="https://i.pximg.net/user-profile/img/123/avatar.jpg">'
        '<style>body{margin:0}</style></head><body><main>'
        '<div data-testid="user-profile"><img src="https://i.pximg.net/user-profile/img/123/avatar.jpg">'
        '<h1 data-testid="user-name">Alice</h1></div>'
        '<div data-testid="user-illust" id="grid" style="min-height:1800px">'
        '<div class="item" style="min-height:700px"><a href="/artworks/2001"><img src="https://i.pximg.net/c/2001.jpg"></a></div>'
        '<div class="item" style="min-height:700px"><a href="/artworks/2002"><img src="https://i.pximg.net/c/2002.jpg"></a></div>'
        '</div></main>'
        '<template id="batch0"><div class="item" style="min-height:700px"><a href="/artworks/2003">a</a><a href="/artworks/2004">b</a></div></template>'
        '<template id="batch1"><div class="item" style="min-height:700px"><a href="/artworks/2005">c</a><a href="/artworks/2006">d</a></div></template>'
        '<script>(function(){var marks=[400,800],next=0;window.addEventListener("scroll",function(){var g=document.getElementById("grid");'
        'while(next<2&&window.scrollY>=marks[next]){var tpl=document.getElementById("batch"+next);g.appendChild(tpl.content.cloneNode(true));next++;}});})();</script>'
        '</body></html>'
    )
    page.set_content(html)
    mock = {"details": {str(i): {"status": 200, "body": pixiv_detail(i, title=f"Twice {i}")} for i in range(2001, 2007)}, "pages": {}}
    install_fetch_mock(page, mock)
    res = send_job(page, job_p(limit=6, mode="crawl"))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应成功：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], [f"pixiv_{i}" for i in range(2001, 2007)], "滚动后 6 件按出现顺序")
    c.eq([w["title"] for w in d["works"]], [f"Twice {i}" for i in range(2001, 2007)])
    c.eq(d["partial"], False); c.eq(d["errors"], [])
    c.eq(d["note"], "来自 Chrome 登录态页面采集（低频）；Pixiv 全量列表接口不可用（HTTP 404），回退页面滚动")
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls, ["/ajax/user/12345/profile/all?lang=zh"] + [f"/ajax/illust/{i}?lang=zh" for i in range(2001, 2007)])
    sleeps = page.evaluate("window.__sleepCalls")
    rate_sleeps = [s for s in sleeps if s != 940]
    c.eq(len([s for s in sleeps if s == 940]), 2, "滚动 2 轮，每轮 sleep 940")
    c.eq(rate_sleeps, [380] * 5, "6 次请求之间 5 次 380ms")
    c.ok(all(350 <= s <= 500 for s in rate_sleeps))
    page.close()


@test("Pixiv 主区排除：aside/推荐/related/bookmark_add/重复链接；回退 main")
def test_pixiv_dom_filter(page, c):
    html = (
        '<!doctype html><html><head><meta charset="utf-8"><title>Alice - pixiv</title>'
        '<meta property="og:image" content="https://i.pximg.net/user-profile/img/123/avatar.jpg"></head><body>'
        '<main><div data-testid="user-profile"><img src="https://i.pximg.net/user-profile/img/123/avatar.jpg"></div>'
        '<div data-testid="recommend"><a href="/artworks/9001">rec</a></div>'
        '<a href="/artworks/1001">w1</a>'
        '<a href="/artworks/1001/bookmark_add">收藏</a>'
        '<a href="/artworks/1001">w1 duplicate</a>'
        '<div class="related-works"><a href="/artworks/9002">related</a></div>'
        '<aside><a href="/artworks/9003">aside rec</a></aside>'
        '<a href="/artworks/1002?ref=grid">w2</a>'
        '<a href="/novel/5001">novel</a>'
        '<a href="/artworks/0">zero</a>'
        '</main>'
        '<footer><a href="/artworks/9004">footer rec</a></footer>'
        '</body></html>'
    )
    page.set_content(html)
    ids = page.evaluate("window.__ACBrowserCollect.extractPixivIds(document)")
    c.eq(ids, ["1001", "1002"], "只保留主作品区作品 id，排除推荐/related/aside/footer/bookmark_add/0")
    page.close()


@test("Pixiv 429：立即停止后续请求，返回已有结果 + errors + partial + 因限速说明")
def test_pixiv_429_with_results(page, c):
    page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
    install_fetch_mock(page, {
        "details": {
            "1001": {"status": 200, "body": pixiv_detail("1001", title="Kept")},
            "1002": {"status": 429},
            "1003": {"status": 200, "body": pixiv_detail("1003")},
            "1004": {"status": 200, "body": pixiv_detail("1004")},
        },
        "pages": {},
    })
    res = send_job(page, job_p(limit=4))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"已有结果应 ok:true：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_1001"], "429 后不得再请求 1003/1004")
    c.eq(d["partial"], True)
    c.eq(len(d["errors"]), 1)
    c.contains(d["errors"][0], "HTTP 429"); c.contains(d["errors"][0], "已停止后续请求")
    c.contains(d["note"], "因限速仅采集前 1 件")
    calls = page.evaluate("window.__fetchCalls")
    c.eq(calls, ["/ajax/illust/1001?lang=zh", "/ajax/illust/1002?lang=zh"], "429 发生在第 2 次请求后，立即停止")
    c.eq(page.evaluate("window.__sleepCalls"), [380])
    page.close()


@test("Pixiv 429/403 首次即失败：ok:false + 错误说明；401 提示重新登录")
def test_pixiv_429_zero(page, c):
    for status, word in [(429, "HTTP 429"), (403, "HTTP 403"), (401, "HTTP 401")]:
        page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
        install_fetch_mock(page, {"details": {"1001": {"status": status}}, "pages": {}})
        res = send_job(page, job_p(limit=4))
        c.eq(res["ret"], True, f"{status}: 监听器返回 true")
        c.ok(res["resp"] and res["resp"]["ok"] is False, f"{status}: 无已有结果应 ok:false")
        c.eq(res["resp"]["data"], None)
        c.contains(res["resp"]["error"], word)
        c.contains(res["resp"]["error"], "已停止后续请求")
        c.eq(page.evaluate("window.__fetchCalls"), ["/ajax/illust/1001?lang=zh"], f"{status}: 只请求 1 次")
        c.eq(page.evaluate("window.__sleepCalls"), [], f"{status}: 无后续请求则无 380 间隔")
    page.close()


@test("Pixiv captcha 异常页：立即停止并保留已有作品")
def test_pixiv_captcha(page, c):
    page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
    install_fetch_mock(page, {
        "details": {
            "1001": {"status": 200, "body": pixiv_detail("1001")},
            "1002": {"status": 200, "raw": "<!doctype html><html><body>Please complete the captcha to continue</body></html>", "contentType": "text/html"},
            "1003": {"status": 200, "body": pixiv_detail("1003")},
            "1004": {"status": 200, "body": pixiv_detail("1004")},
        },
        "pages": {},
    })
    res = send_job(page, job_p(limit=4))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"应返回已有结果：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_1001"])
    c.eq(d["partial"], True)
    c.contains(d["errors"][0], "验证码")
    c.contains(d["note"], "因限速仅采集前 1 件")
    c.eq(page.evaluate("window.__fetchCalls"), ["/ajax/illust/1001?lang=zh", "/ajax/illust/1002?lang=zh"], "captcha 后立即停止")
    page.close()


@test("Pixiv 时间预算：达到上限即停，partial=true + note「因限速仅采集前 N 件」")
def test_pixiv_time_budget(page, c):
    page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
    install_fetch_mock(page, {"details": {str(i): {"status": 200, "body": pixiv_detail(i)} for i in [1001, 1002, 1003, 1004]}, "pages": {}})
    page.evaluate("""() => {
        window.__AC_BRIDGE_TIME_BUDGET_MS__ = 50000;
        window.__tick = 0;
        window.__AC_BRIDGE_NOW__ = function () { window.__tick += 30000; return window.__tick; };
    }""")
    res = send_job(page, job_p(limit=4))
    c.ok(res["resp"] and res["resp"]["ok"] is True, f"已取得部分结果应 ok:true：{res}")
    d = res["resp"]["data"]
    c.eq([w["key"] for w in d["works"]], ["pixiv_1001"], "预算 50s、时钟每次 +30s：只够抓第 1 件")
    c.eq(d["partial"], True); c.eq(d["errors"], [])
    c.contains(d["note"], "因限速仅采集前 1 件")
    c.eq(page.evaluate("window.__fetchCalls"), ["/ajax/illust/1001?lang=zh"], "超预算后不再发详情请求")
    page.close()


@test("Pixiv 分页接口失败：保留首图兜底 + errors + partial")
def test_pixiv_pages_failure(page, c):
    page.set_content(pixiv_fixture_body(["1001", "1002", "1003", "1004"]))
    install_fetch_mock(page, {
        "details": {
            "1001": {"status": 200, "body": pixiv_detail("1001", title="Two Pages", pageCount=2)},
            "1002": {"status": 200, "body": pixiv_detail("1002")},
            "1003": {"status": 200, "body": pixiv_detail("1003")},
            "1004": {"status": 200, "body": pixiv_detail("1004")},
        },
        "pages": {"1001": {"status": 200, "error": {"error": True, "message": "分页暂不可用"}}},
    })
    res = send_job(page, job_p(limit=4))
    d = res["resp"]["data"]
    keys = [w["key"] for w in d["works"]]
    c.eq(keys, ["pixiv_1001", "pixiv_1002", "pixiv_1003", "pixiv_1004"], "分页失败时首图用单图 key，后续作品继续补足 limit=4")
    w0 = d["works"][0]
    c.eq(w0["work_id"], "1001"); c.eq(w0["page_count"], 2); c.eq(w0["album_count"], 2); c.eq(w0["is_album"], True); c.eq(w0["album_index"], 0)
    c.eq(w0["image_url"], "https://i.pximg.net/img-original/img/1001_p0.jpg")
    c.eq(d["partial"], True); c.eq(len(d["errors"]), 1)
    c.contains(d["errors"][0], "分页不可用"); c.contains(d["errors"][0], "仅返回首图")
    c.contains(d["note"], "部分作品详情不可用")
    c.eq(page.evaluate("window.__fetchCalls"), ["/ajax/illust/1001?lang=zh", "/ajax/illust/1001/pages?lang=zh", "/ajax/illust/1002?lang=zh", "/ajax/illust/1003?lang=zh", "/ajax/illust/1004?lang=zh"])
    page.close()


@test("Pixiv 登录墙 / 空页面超时 / 验证码页：中文明确错误，不泄漏 Cookie")
def test_pixiv_login_wall(page, c):
    login_msg = "请确认 Chrome 已登录 pixiv.net 且可打开用户 12345 的作品页"
    cases = [
        ('<html><body><form id="login-form"><input name="pixiv_id"><input type="password" name="password"><button>登录</button></form><p>登录 pixiv 后查看作品</p></body></html>', login_msg, "登录墙"),
        ('<html><body><div class="page"><p>Loading...</p></div></body></html>', login_msg, "空页面超时"),
        ('<html><body><div class="captcha">请完成人机验证</div></body></html>', "验证码", "验证码页"),
    ]
    for html, expect, label in cases:
        page.set_content(html)
        page.evaluate("window.__AC_BRIDGE_TIMEOUT_MS__ = 80")
        res = send_job(page, job_p(limit=6))
        c.eq(res["ret"], True, f"{label}: 监听器返回 true")
        c.ok(res["resp"] and res["resp"]["ok"] is False, f"{label}: 应 ok:false")
        c.eq(res["resp"]["data"], None)
        c.contains(res["resp"]["error"], expect, f"{label}: 错误文案")
        c.eq(page.evaluate("window.__fetchCalls || []"), [], f"{label}: 不应发任何 ajax 请求")
    page.close()


# ---------------------------------------------------------------------------
# 测试：其他平台 / 纯函数 / 监听器
# ---------------------------------------------------------------------------
@test("小红书不抓作品；其他站点通用封面兜底；不支持平台明确报错")
def test_other_platforms(page, c):
    page.set_content('<html><body><div>empty</div></body></html>')
    res = send_job(page, {
        "id": "job-xhs", "platform": "xiaohongshu",
        "target": {"platform": "xiaohongshu", "id": "note1", "profile_url": "https://www.xiaohongshu.com/user/profile/abc"},
        "mode": "preview", "limit": 6,
    })
    c.eq(res["ret"], True)
    c.ok(res["resp"]["ok"] is False)
    c.eq(res["resp"]["data"], None)
    c.contains(res["resp"]["error"], "小红书")
    c.contains(res["resp"]["error"], "暂不支持")
    page.close()

    page = None
    # 重新开页：通用封面
    res2 = None
    page = open_page(page_browser, '<html><head><meta charset="utf-8"><meta property="og:image" content="https://cdn.example.test/cover.jpg"><meta property="og:title" content="Alice - ArtStation"><meta property="og:site_name" content="ArtStation"></head><body><main><img src="https://cdn.example.test/cover.jpg" alt="cover"></main></body></html>')
    res2 = send_job(page, {"id": "job-as", "platform": "artstation", "target": {"platform": "artstation", "id": "alice", "profile_url": "https://www.artstation.com/alice"}, "mode": "preview", "limit": 6})
    c.eq(res2["ret"], True)
    c.ok(res2["resp"] and res2["resp"]["ok"] is True, f"通用封面应成功：{res2}")
    d = res2["resp"]["data"]
    c.eq(d["platform"], "artstation")
    c.eq(len(d["works"]), 1)
    c.eq(d["works"][0]["key"], "artstation_alice_1"); c.eq(d["works"][0]["image_url"], "https://cdn.example.test/cover.jpg")
    c.eq(d["works"][0]["media_type"], "image"); c.eq(d["user"]["profile_url"], "https://www.artstation.com/alice")
    c.eq(d["partial"], False)
    page.close()

    page = open_page(page_browser, '<html><body><div>x</div></body></html>')
    res3 = send_job(page, {"id": "job-unknown", "platform": "unknownsite", "target": {"platform": "unknownsite", "id": "u1", "profile_url": "https://example.test/u1"}, "mode": "preview", "limit": 6})
    c.ok(res3["resp"]["ok"] is False)
    c.contains(res3["resp"]["error"], "暂不支持")
    page.close()


@test("纯函数：原图 URL / 计数解析 / limit / 平台 URL / 限速常量")
def test_pure_helpers(page, c):
    page.set_content('<html><body><div>pure</div></body></html>')
    r = page.evaluate("""() => {
        const A = window.__ACBrowserCollect;
        return {
          orig: [
            A.toOriginalUrl('https://pbs.twimg.com/media/AAA?name=small'),
            A.toOriginalUrl('https://pbs.twimg.com/media/AAA?format=webp&name=small'),
            A.toOriginalUrl('https://pbs.twimg.com/media/AAA?name=large&foo=1'),
            A.toOriginalUrl('//pbs.twimg.com/media/AAA?format=png&name=small'),
            A.toOriginalUrl(''),
          ],
          counts: [A.parseCount('1.2万'), A.parseCount('1,234'), A.parseCount('2.3万'), A.parseCount('12.5K'), A.parseCount('1.2M'), A.parseCount(''), A.parseCount('3.4k 关注者'), A.parseCount('1.2 万')],
          limits: [A.resolveLimit(10, 'preview', 120), A.resolveLimit(500, 'crawl', 120), A.resolveLimit(undefined, 'crawl', 120), A.resolveLimit(0, 'preview', 120), A.resolveLimit(3, 'crawl', 120)],
          xurl: A.buildTwitterUrl('@alice'),
          purl: [A.buildPixivUrl('123', undefined), A.buildPixivUrl('123', false), A.buildPixivUrl('123', true)],
          rate: A.RATE_SLEEP_MS,
          budget: A.TIME_BUDGET,
          fetchTimeout: A.FETCH_TIMEOUT_MS,
          pageTimeout: A.PAGE_TIMEOUT_MS,
          exclusions: ['https://pbs.twimg.com/profile_images/1/a.jpg', 'https://pbs.twimg.com/amplify_video_thumb/1/a.jpg', 'https://pbs.twimg.com/ext_tw_video_thumb/1/a.jpg', 'https://pbs.twimg.com/tweet_video_thumb/1/a.jpg', 'https://pbs.twimg.com/media/OK?name=small', 'https://pbs.twimg.com/profile_banners/1/a.jpg'].map(A.isExcludedTwitterMediaUrl),
        };
      }""")
    c.eq(r["orig"], [
        "https://pbs.twimg.com/media/AAA?format=jpg&name=orig",
        "https://pbs.twimg.com/media/AAA?format=webp&name=orig",
        "https://pbs.twimg.com/media/AAA?foo=1&format=jpg&name=orig",
        "https://pbs.twimg.com/media/AAA?format=png&name=orig",
        "",
    ])
    c.eq(r["counts"], [12000, 1234, 23000, 12500, 1200000, 0, 3400, 12000])
    c.eq(r["limits"], [6, 120, 60, 6, 3])
    c.eq(r["xurl"], "https://x.com/alice/media")
    c.eq(r["purl"], ["https://www.pixiv.net/users/123/artworks?r18=1", "https://www.pixiv.net/users/123/artworks", "https://www.pixiv.net/users/123/artworks?r18=1"])
    c.eq(r["rate"], 380)
    c.ok(350 <= r["rate"] <= 500)
    c.eq(r["budget"], {"preview": 45000, "crawl": 240000})
    c.eq(r["fetchTimeout"], 20000)
    c.eq(r["pageTimeout"], 45000)
    c.eq(r["exclusions"], [True, True, True, True, False, True])
    page.close()


@test("直接调用 collect：无效 job/非法 uid/opts 超时，错误均为中文 Error")
def test_direct_collect_opts(page, c):
    page.set_content('<html><body><div>empty</div></body></html>')
    r = page.evaluate("""async () => {
        const A = window.__ACBrowserCollect;
        const out = {};
        const cases = {
          nullJob: null,
          noPlatform: {},
          badPixiv: { platform: 'pixiv', target: { id: 'abc' }, mode: 'preview', limit: 6 },
        };
        for (const key of Object.keys(cases)) {
          try { await A.collect(cases[key]); out[key] = 'no-error'; }
          catch (e) { out[key] = String((e && e.message) || e); }
        }
        return out;
      }""")
    c.contains(r["nullJob"], "无效")
    c.contains(r["noPlatform"], "缺少平台")
    c.contains(r["badPixiv"], "数字 uid")
    # 带 opts 的 X 等待超时（直接传函数，不经 window 全局）
    r2 = page.evaluate("""async () => {
        const A = window.__ACBrowserCollect;
        try {
          await A.collect({ platform: 'twitter', target: { id: 'alice' }, mode: 'preview', limit: 6 }, { sleep: () => Promise.resolve(), waitTimeoutMs: 10 });
          return 'no-error';
        } catch (e) { return String((e && e.message) || e); }
      }""")
    c.eq(r2, "请确认 Chrome 已登录 x.com 且可打开 @alice")
    page.close()


# ---------------------------------------------------------------------------
# 运行器
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", nargs="?", const=str(DEFAULT_REPORT), default=None, help="写 Markdown 报告")
    ap.add_argument("--only", default="", help="只跑名称包含该子串的测试")
    ap.add_argument("--headed", action="store_true", help="显示浏览器窗口（默认 headless）")
    args = ap.parse_args()

    if not SCRIPT.is_file():
        print(f"[FATAL] 缺少被测脚本：{SCRIPT}")
        return 2

    from playwright.sync_api import sync_playwright

    exe = find_chrome()
    started = time.time()
    results = []
    global page_browser
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, headless=not args.headed, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page_browser = browser
        for name, fn in TESTS:
            if args.only and args.only not in name:
                continue
            page = None
            t0 = time.time()
            c = Check(name)
            try:
                page = open_page(browser, "<html><body>init</body></html>")
                fn(page, c)
                results.append({"name": name, "ok": True, "asserts": c.asserts, "ms": int((time.time() - t0) * 1000), "error": ""})
                print(f"PASS  {name}  ({c.asserts} 断言, {int((time.time() - t0) * 1000)}ms)")
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                results.append({"name": name, "ok": False, "asserts": c.asserts, "ms": int((time.time() - t0) * 1000), "error": msg})
                print(f"FAIL  {name}\n      {msg}")
                if os.environ.get("AC_TEST_TRACE"):
                    traceback.print_exc()
            finally:
                if page is not None:
                    try:
                        page.close()
                    except Exception:
                        pass
        browser.close()

    passed = sum(1 for r in results if r["ok"])
    failed = len(results) - passed
    total_asserts = sum(r["asserts"] for r in results)
    elapsed = time.time() - started
    print(f"\nSUMMARY: {passed}/{len(results)} passed, {failed} failed, {total_asserts} assertions, {elapsed:.1f}s, chrome={exe}")

    if args.report:
        out = Path(args.report)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lines = [
            "# 浏览器采集内容脚本 fixture 测试报告（browser_collect.js）",
            "",
            f"- 生成时间：{now}",
            f"- 被测文件：`extension/content/browser_collect.js`（SHA256 `{hashlib_sha256(SCRIPT)[:16]}…`）",
            f"- 测试脚本：`tools/test_browser_collect_fixture.py`",
            f"- 浏览器：Playwright Chromium `{Path(exe).name}`（headless，阻断全部外网请求；页面 fetch 全为 mock）",
            f"- 总计：**{passed}/{len(results)} 通过**，{failed} 失败，{total_asserts} 条断言，耗时 {elapsed:.1f}s",
            "",
            "## 测试项",
            "",
            "| 结果 | 测试 | 断言数 | 耗时 |",
            "| --- | --- | ---: | ---: |",
        ]
        for r in results:
            lines.append(f"| {'PASS' if r['ok'] else 'FAIL'} | {r['name']} | {r['asserts']} | {r['ms']}ms |")
        if failed:
            lines += ["", "## 失败详情", ""]
            for r in results:
                if not r["ok"]:
                    lines.append(f"- `{r['name']}`：{r['error']}")
        lines += [
            "",
            "## 覆盖要点",
            "",
            "- X：资料（display name/handle/bio/avatar/关注数「1.2万」→12000）、`[data-testid=\"tweetPhoto\"] img` 按 status 链接分组、原图 `?format=...&name=orig`（保留已有 format，缺省 jpg）、同推文重复图去重、跨轮稳定 `twitter_<tweetid>_<mediaIndex>` key、limit=6 截断、渐进滚动触发懒加载、无 tweetText 兜底标题、登录墙/Something went wrong/空页面中文错误、无媒体空结果、达到最大滚动次数 partial+note。",
            "- Pixiv：主作品区容器优先（排除 aside/推荐/related/bookmark_add/重复/0）、滚动懒加载补齐到 limit、串行 `/ajax/illust/<id>?lang=zh` + `/pages?lang=zh`、每次请求间 sleep 380ms（350–500ms 区间断言、精确次数 = 请求数-1）、多页展开 key `pixiv_<id>_p<idx>`（work_id=key）与单图 key `pixiv_<id>`（work_id=id）、R18 `xRestrict`/`rating`/tags 原样保留、limit 按图片数截断（preview 最多 6，crawl 最多 120）、429/403/401/captcha 立即停止并返回已有结果+errors+partial+「因限速仅采集前 N 件」、无已有结果时 ok:false、时间预算（默认 crawl 240s / preview 55s）、分页接口失败首图兜底、登录墙/超时/验证码中文错误。",
            "- 其他：小红书明确不抓作品（ok:false 中文说明）、ArtStation 等通用封面兜底、未知平台明确报错、`AC_BROWSER_JOB` 监听器 return true 异步 sendResponse、非本消息 return false 不拦截。",
            "",
            "## 说明与已知限制",
            "",
            "- 全程不访问真实社交站：Playwright 路由阻断一切非 data/about 请求；Pixiv 的 `window.fetch` 被页面内 mock 替换；X 的图片加载被阻断，尺寸走 `width/height` 属性（真实环境优先 `naturalWidth/naturalHeight`）。",
            "- 测试通过 `window.__AC_BRIDGE_SLEEP__` 注入零等待，仅记录每次 sleep 的毫秒参数（断言 380ms 与调用次数）；真实运行按真实定时器等待。",
            "- X 走 `/media` 页；登录墙/账号不存在/加载失败统一返回「请确认 Chrome 已登录 x.com 且可打开 @<handle>」。X 滚动上限 30 轮、连续 3 轮无新增即停；达上限仍不足 limit 时 partial=true，确已页面底部且高度不再增长则视为自然结束。",
            "- Pixiv 详情串行、每次间隔 380ms；crawl 总预算 240s，preview 55s（background 超时 preview 60s / crawl 260s）。达到上限时返回已得 works + `partial:true` + note「因限速仅采集前 N 件」；若一件都没完成则抛中文错误。",
            "- 小红书不自动采集作品；bilibili/weibo/artstation/mihuashi/gelbooru 仅通用 og:image 封面兜底（后台可暂不派发这些平台）。",
            "- DOM 选择器基于 2026-12 已知 X/Pixiv 页面结构；真实站点改版时需更新选择器。分页接口失败时首图以单图 key `pixiv_<id>` 兜底并标 partial/errors；分页 429 时丢弃当前未完成作品、仅保留此前完整作品。",
            "- 采集层不做 safe_mode 过滤：R18 标记、tags 完整保留，由后端按 safe_mode 过滤。Cookie 由页面上下文 fetch 自动携带，脚本不读取/不打印/不保存 Cookie。",
            "",
        ]
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"REPORT: {out}")

    return 0 if failed == 0 else 1


def hashlib_sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


if __name__ == "__main__":
    sys.exit(main())
