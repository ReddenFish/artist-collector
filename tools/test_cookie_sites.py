# -*- coding: utf-8 -*-
"""task-60 隔离测试：ArtStation/Bilibili/Weibo/Mihuashi/XHS 消费 Chrome Cookie。

全程不联网、不启动真实浏览器、不读写真实 data：
- crawler_auth 站点 Cookie 只读 helper 的优先级/回退/域名白名单/请求头；
- ArtStation / Bilibili：mock `_get_json` 与下载，断言 API 请求头带 Cookie、
  下载候选头不带 Cookie、无 Cookie 时匿名且 note 明示；
- Xiaohongshu：mock requests.Session（连接错误即可），断言页面请求头带 Cookie、
  note 标注；xhslink 首跳与图片 CDN 不带 Cookie；
- Mihuashi：CDP Network.setCookie 仅 www.mihuashi.com host-only；
- Weibo：mock Playwright/requests，断言 Chrome Cookie 写入 m.weibo.cn 上下文、
  接口头合并 Context Cookie、不把 Cookie 值泄漏到 notes/errors。

运行：python -X utf8 tools/test_cookie_sites.py -v
"""
import copy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import chrome_bridge  # noqa: E402
import crawler_auth as auth  # noqa: E402
import crawler_sites_art_bili as art  # noqa: E402
import crawler_sites_mihuashi_weibo as mw  # noqa: E402
import crawler_sites_xhs as xhs  # noqa: E402


class SiteCookieHelperTests(unittest.TestCase):
    def test_bridge_cookie_preferred_and_fallback_label(self):
        with patch.object(chrome_bridge, "_cookies", {"artstation": "A=1; B=2"}), \
                patch.object(chrome_bridge, "get_cookie", side_effect=lambda n: "A=1; B=2" if n == "artstation" else ""), \
                patch.object(auth, "get_cookie", side_effect=lambda n: "SUB=old" if n == "weibo" else ""):
            self.assertEqual(auth.get_site_cookie("artstation"), ("A=1; B=2", "chrome"))
            cookie, source, label = auth.site_cookie_mode("artstation")
            self.assertEqual((cookie, source, label), ("A=1; B=2", "chrome", "Chrome 登录态 Cookie"))
            # 旧 weibo 回退
            self.assertEqual(auth.get_site_cookie("weibo"), ("SUB=old", "crawler_auth"))
            self.assertIn("回退", auth.site_cookie_mode("weibo")[2])
            # 其余站点无 Cookie
            self.assertEqual(auth.get_site_cookie("bilibili"), ("", ""))
            self.assertIn("匿名回退", auth.site_cookie_mode("bilibili")[2])

    def test_cookie_only_attached_to_exact_site_hosts(self):
        with patch.object(auth, "get_site_cookie", return_value=("S=secret", "chrome")):
            for platform, api_url, cdn_url in (
                ("artstation", "https://www.artstation.com/users/x/projects.json?page=1", "https://cdna.artstation.com/p/x.jpg"),
                ("bilibili", "https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/feed/space", "https://i0.hdslb.com/bfs/a.jpg"),
                ("weibo", "https://m.weibo.cn/api/container/getIndex?type=uid&value=1", "https://wx1.sinaimg.cn/a.jpg"),
                ("xiaohongshu", "https://www.xiaohongshu.com/explore/abc", "https://sns-img-qc.xhscdn.com/a.jpg"),
                ("mihuashi", "https://www.mihuashi.com/artworks/1", "https://image.mihuashi.com/a.jpg"),
            ):
                api_headers = auth.site_request_headers(platform, api_url, {"X-Test": "1"})
                self.assertEqual(api_headers.get("Cookie"), "S=secret", platform)
                self.assertEqual(api_headers.get("X-Test"), "1")
                cdn_headers = auth.site_request_headers(platform, cdn_url, {"X-Test": "1"})
                self.assertNotIn("Cookie", cdn_headers, platform)
                self.assertFalse(auth.site_url_allowed(platform, cdn_url), platform)
            # 子域伪装/相似域不匹配
            self.assertFalse(auth.site_url_allowed("artstation", "https://www.artstation.com.evil.test/x"))
            self.assertFalse(auth.site_url_allowed("weibo", "https://m.weibo.cn.evil.test/x"))
            self.assertFalse(auth.site_url_allowed("xiaohongshu", "https://xhslink.com/a"))
        self.assertFalse(hasattr(auth, "site_status_payload"))  # 没有把 Cookie 暴露到状态接口

    def test_no_cookie_keeps_anonymous_request_headers(self):
        with patch.object(auth, "get_site_cookie", return_value=("", "")):
            headers = auth.site_request_headers("artstation", "https://www.artstation.com/x", {"A": "B"})
            self.assertEqual(headers, {"A": "B"})


class ArtBiliHeaderTests(unittest.TestCase):
    def _art_run(self, cookie):
        calls = []
        seen = []

        def fake_get(url, headers):
            calls.append((url, dict(headers)))
            return {
                "data": [{
                    "hash_id": "AbC123",
                    "id": 42,
                    "title": "t",
                    "permalink": "https://www.artstation.com/artwork/AbC123",
                    "cover": {"large_url": "https://cdna.artstation.com/p/a.jpg"},
                    "user": {"username": "tester"},
                }],
                "total_count": 1,
            }, 200, "", "application/json"

        def fake_download(candidates, *a, **kw):
            seen.extend(copy.deepcopy(candidates))
            return [], []

        with tempfile.TemporaryDirectory(prefix="cookie_art_") as tmp:
            with patch.object(art, "_get_json", side_effect=fake_get), \
                    patch.object(art, "_download_candidates", side_effect=fake_download), \
                    patch.object(auth, "get_site_cookie", return_value=(cookie, "chrome" if cookie else "")):
                works, errors, note, partial = art.crawl_artstation(
                    None, ["tester"], "art_cookie", Path(tmp), True, 5, None,
                )
        self.assertTrue(calls)
        return calls, seen, works, errors, note

    def test_artstation_api_gets_cookie_but_download_does_not(self):
        calls, seen, works, errors, note = self._art_run("ART=secret")
        self.assertEqual(errors, [])
        self.assertEqual(works, [])
        for url, headers in calls:
            self.assertEqual(headers.get("Cookie"), "ART=secret")
            self.assertNotIn("ART=secret", note)
        self.assertTrue(seen)
        for candidate in seen:
            self.assertNotIn("Cookie", candidate.get("_download_headers") or {})
            self.assertTrue(candidate["_image_url"].startswith("https://cdna.artstation.com/"))
        self.assertIn("Chrome 登录态 Cookie", note)
        self.assertIn("CDN 下载保持匿名", note)

    def test_artstation_without_cookie_is_anonymous(self):
        calls, seen, works, errors, note = self._art_run("")
        self.assertEqual(errors, [])
        for _url, headers in calls:
            self.assertNotIn("Cookie", headers)
        self.assertIn("匿名回退", note)

    def _bili_run(self, cookie):
        calls = []
        seen = []

        def fake_get(url, headers):
            calls.append((url, dict(headers)))
            if "/detail" in url:
                return {
                    "code": 0,
                    "data": {"item": {
                        "modules": {
                            "module_author": {"name": "n", "mid": "42", "pub_ts": 1700000000},
                            "module_dynamic": {"major": {"opus": {
                                "title": "t", "summary": {"text": "s"},
                                "pics": [{"url": "https://i0.hdslb.com/bfs/a.jpg", "width": 10, "height": 20}],
                                "tags": [],
                            }}},
                            "module_stat": None,
                        },
                        "basic": {"jump_url": "https://www.bilibili.com/opus/123456"},
                        "visible": True,
                    }},
                }, 200, "", "application/json"
            return {"code": 0, "data": {"items": [{"opus_id": "123456", "jump_url": "https://www.bilibili.com/opus/123456"}], "has_more": False}}, 200, "", "application/json"

        def fake_download(candidates, *a, **kw):
            seen.extend(copy.deepcopy(candidates))
            return [], []

        with tempfile.TemporaryDirectory(prefix="cookie_bili_") as tmp:
            with patch.object(art, "_get_json", side_effect=fake_get), \
                    patch.object(art, "_download_candidates", side_effect=fake_download), \
                    patch.object(auth, "get_site_cookie", return_value=(cookie, "chrome" if cookie else "")):
                works, errors, note, partial = art.crawl_bilibili(
                    None, ["42"], "bili_cookie", Path(tmp), True, 5, None,
                )
        return calls, seen, works, errors, note

    def test_bilibili_feed_and_detail_get_cookie_but_download_does_not(self):
        calls, seen, works, errors, note = self._bili_run("BILI=secret")
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 2)
        for url, headers in calls:
            self.assertEqual(headers.get("Cookie"), "BILI=secret")
            self.assertTrue(url.startswith("https://api.bilibili.com/"))
        self.assertTrue(seen)
        for candidate in seen:
            dl = candidate.get("_download_headers") or {}
            self.assertNotIn("Cookie", dl)
        self.assertIn("Chrome 登录态 Cookie", note)
        self.assertIn("图片 CDN 下载保持匿名", note)

    def test_bilibili_without_cookie_is_anonymous(self):
        calls, seen, works, errors, note = self._bili_run("")
        self.assertEqual(errors, [])
        for _url, headers in calls:
            self.assertNotIn("Cookie", headers)
        self.assertIn("匿名回退", note)


class XhsCookieHeaderTests(unittest.TestCase):
    NOTE_URL = "https://www.xiaohongshu.com/explore/64a1b2c3d4e5f6a7b8c9d0e1?xsec_token=abc"

    def _run(self, cookie, page_cookie):
        seen = {"headers": None}

        class FakeSession:
            def __init__(self):
                self.cookies = types.SimpleNamespace(clear=lambda: None)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get(self, url, headers=None, **kwargs):
                seen["headers"] = (url, dict(headers or {}))
                raise requests.ConnectionError("fake offline")

        real_session = xhs.requests.Session
        xhs.requests.Session = FakeSession
        try:
            with tempfile.TemporaryDirectory(prefix="cookie_xhs_") as tmp, \
                    patch.object(auth, "get_site_cookie", return_value=(cookie, "chrome" if cookie else "")):
                works, errors, note, partial = xhs.crawl_xiaohongshu(
                    None, [self.NOTE_URL], "xhs_cookie", Path(tmp), True, 1, None,
                )
        finally:
            xhs.requests.Session = real_session
        return seen["headers"], works, errors, note

    def test_xhs_page_request_gets_cookie_and_note(self):
        hdr, works, errors, note = self._run("XHS=secret", "ignored")
        self.assertTrue(errors)
        self.assertEqual(works, [])
        url, headers = hdr
        self.assertEqual(headers.get("Cookie"), "XHS=secret")
        self.assertEqual(headers.get("Host"), None)
        self.assertIn("Chrome 登录态 Cookie", note)
        self.assertIn("xhslink.com 短链首跳与图片 CDN 保持匿名", note)

    def test_xhs_without_cookie_is_anonymous_and_cdn_headers_have_no_cookie(self):
        hdr, works, errors, note = self._run("", "")
        _url, headers = hdr
        self.assertNotIn("Cookie", headers)
        self.assertIn("匿名回退", note)
        self.assertNotIn("Cookie", xhs._IMAGE_HEADERS)
        self.assertNotIn("Cookie", xhs._HTML_HEADERS)


class MihuashiCookieTests(unittest.TestCase):
    def test_cdp_set_cookie_is_host_only_for_mihuashi(self):
        calls = []

        class FakeCdp:
            def call(self, method, params=None, timeout=None):
                calls.append((method, params))
                return {}

        header = "A=1; bad; B=two=2; C=bad\nvalue; D="
        applied = mw._mihuashi_apply_cookies(FakeCdp(), header)
        self.assertEqual(applied, 3)  # A, B, D；bad 缺等号、C 含控制字符跳过
        self.assertEqual(len(calls), 3)
        for method, params in calls:
            self.assertEqual(method, "Network.setCookie")
            self.assertEqual(params.get("url"), "https://www.mihuashi.com/")
            self.assertEqual(params.get("path"), "/")
            self.assertNotIn("domain", params)
        names = [params["name"] for _m, params in calls]
        self.assertEqual(names, ["A", "B", "D"])
        self.assertNotIn("A=1", repr(calls))  # helper 自身不记录值

    def test_crawl_mihuashi_failure_mentions_cookie_mode_without_leaking(self):
        with tempfile.TemporaryDirectory(prefix="cookie_mhs_") as tmp, \
                patch.object(auth, "get_site_cookie", return_value=("MHS=secret", "chrome")), \
                patch.object(mw, "_find_browser", return_value=None):
            works, errors, note, partial = mw.crawl_mihuashi(
                None, ["123"], "mhs_cookie", Path(tmp), True, 2, None,
            )
        self.assertEqual(works, [])
        self.assertTrue(errors)
        self.assertIn("Chrome 登录态 Cookie", errors[0])
        self.assertNotIn("secret", errors[0] + note)


class WeiboCookieTests(unittest.TestCase):
    def test_seed_and_merge_helpers(self):
        added = []

        class FakeCtx:
            def add_cookies(self, items):
                added.extend(items)

        self.assertEqual(mw._weibo_seed_cookies(FakeCtx(), "SUB=secret; _T_WM=1"), 2)
        self.assertTrue(all(i["url"] == "https://m.weibo.cn/" for i in added))
        self.assertTrue(all("domain" not in i for i in added))
        merged = mw._weibo_merge_cookie_headers(
            "SUB=chrome; X=1",
            [
                {"name": "SUB", "value": "ctx", "domain": ".weibo.cn"},
                {"name": "_T_WM", "value": "visitor", "domain": ".weibo.cn"},
                {"name": "evil", "value": "y", "domain": ".evil.test"},
            ],
        )
        self.assertEqual(merged, "SUB=chrome; X=1; _T_WM=visitor")
        # 注入全部失败返回 0，不抛异常
        class RejectCtx:
            def add_cookies(self, items):
                raise RuntimeError("reject")

        self.assertEqual(mw._weibo_seed_cookies(RejectCtx(), "A=1"), 0)

    def test_weibo_crawl_injects_cookie_into_context_and_api_header(self):
        calls = {"requests_headers": [], "added": [], "goto": []}

        class FakePage:
            url = "https://m.weibo.cn/"

            def goto(self, url, **kwargs):
                calls["goto"].append(url)

            def wait_for_timeout(self, ms):
                pass

        class FakeCtx:
            pages = [FakePage()]

            def add_cookies(self, items):
                calls["added"].extend(copy.deepcopy(items))

            def cookies(self):
                return [
                    {"name": "_T_WM", "value": "auto", "domain": ".weibo.cn"},
                    {"name": "SUB", "value": "ctx", "domain": ".weibo.cn"},
                ]

            def close(self):
                pass

        class FakeChromium:
            def launch_persistent_context(self, *a, **kw):
                return FakeCtx()

        class FakePw:
            chromium = FakeChromium()

        class FakeManager:
            def __enter__(self):
                return FakePw()

            def __exit__(self, *a):
                return False

        fake_api = types.ModuleType("playwright.sync_api")
        fake_api.sync_playwright = lambda: FakeManager()
        fake_parent = types.ModuleType("playwright")
        fake_parent.sync_api = fake_api

        class FakeResponse:
            status_code = 200
            headers = {"Content-Type": "application/json; charset=utf-8"}

            def json(self):
                return {"ok": 1, "data": {"cards": []}}

        def fake_requests_get(url, headers=None, **kwargs):
            calls["requests_headers"].append((url, dict(headers or {})))
            return FakeResponse()

        with tempfile.TemporaryDirectory(prefix="cookie_weibo_") as tmp, \
                patch.object(auth, "get_site_cookie", return_value=("SUB=secret; X=1", "chrome")), \
                patch.object(mw, "_find_browser", return_value="C:/fake/chrome.exe"), \
                patch.object(mw.requests, "get", side_effect=fake_requests_get), \
                patch.dict(sys.modules, {"playwright": fake_parent, "playwright.sync_api": fake_api}):
            works, errors, note, partial = mw.crawl_weibo(
                None, ["123456"], "weibo_cookie", Path(tmp), True, 2, None,
            )
        self.assertEqual(works, [])
        self.assertEqual(errors, [])
        # 注入到 m.weibo.cn host-only 上下文
        self.assertEqual(len(calls["added"]), 2)
        self.assertTrue(all(i["url"] == "https://m.weibo.cn/" for i in calls["added"]))
        # API 请求头：Chrome 优先 + 上下文 _T_WM 合并
        self.assertEqual(len(calls["requests_headers"]), 1)
        api_url, api_hdr = calls["requests_headers"][0]
        self.assertTrue(api_url.startswith("https://m.weibo.cn/api/container/getIndex"))
        self.assertEqual(api_hdr.get("Cookie"), "SUB=secret; X=1; _T_WM=auto")
        self.assertIn("Chrome 登录态 Cookie", note)
        self.assertNotIn("secret", note)
        self.assertNotIn("secret", " ".join(errors))


if __name__ == "__main__":
    unittest.main(verbosity=2)
