# -*- coding: utf-8 -*-
"""task-57 隔离测试：Chrome 登录态采集桥 + X/Pixiv 预览/完整爬虫接入。

不访问外网、不写真实 data、不重启真实 8788；所有网络调用均用 fake bridge/client。
运行： python -X utf8 tools/test_chrome_bridge.py -v
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import chrome_bridge  # noqa: E402
import crawler  # noqa: E402
import crawler_auth  # noqa: E402
import importers  # noqa: E402


def _sha256(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _real_snapshot():
    return {
        rel: _sha256(ROOT / rel)
        for rel in (
            "data/curated/artists.json", "data/imported/artists.json",
            "data/folders.json", "data/crawler_auth.json",
            "data/chrome_bridge_state.json", "data/chrome_bridge_cookies.json",
        )
    }


_REAL_BEFORE = None


def setUpModule():
    global _REAL_BEFORE
    _REAL_BEFORE = _real_snapshot()


def tearDownModule():
    after = _real_snapshot()
    if after != _REAL_BEFORE:
        # 真实服务器可能正被用户使用；仅提示外部变更，不把外部写盘误算成测试失败。
        print("\n[WARN] 真实 data 在测试期间被外部进程修改（本测试不写真实 data）")


def _http(port, method, path, body=None, timeout=15):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.getcode()
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except Exception:
        payload = raw.decode("utf-8", "replace")
    return status, payload, resp_headers


class TempServer:
    """在临时 data 副本上启动真实 app/server.py（--port 0），不碰真实 8788。"""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir / "test_server.log"
        self.proc = None
        self.port = None
        self._logf = None

    def start(self):
        env = os.environ.copy()
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "ARTIST_COLLECTOR_CRAWL_INTERVAL": "0"})
        cmd = [
            sys.executable, "-X", "utf8", "-u", str(APP_DIR / "server.py"),
            "--host", "127.0.0.1", "--port", "0", "--data-dir", str(self.data_dir),
            "--media-dir", str(self.data_dir / "images"), "--tools-dir", str(TOOLS_DIR), "--no-scheduler",
        ]
        self._logf = open(self.log_path, "wb")
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=self._logf, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 40.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                code = self.proc.returncode
                self.stop()
                raise RuntimeError("隔离服务提前退出（exit=%s）：\n%s" % (code, self.tail()))
            try:
                text = self.log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            match = __import__("re").search(r"http://127\.0\.0\.1:(\d+)/", text)
            if match:
                port = int(match.group(1))
                try:
                    status, payload, _ = _http(port, "GET", "/api/health", timeout=1.5)
                except Exception:
                    status, payload = 0, None
                if status == 200 and isinstance(payload, dict) and payload.get("ok"):
                    self.port = port
                    return port
            time.sleep(0.1)
        self.stop()
        raise RuntimeError("隔离服务未在 40s 内就绪：\n%s" % self.tail())

    def tail(self, limit=6000):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-limit:]
        except Exception:
            return ""

    def stop(self):
        proc = self.proc
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
            except Exception:
                pass
            self.proc = None
        if self._logf is not None:
            try:
                self._logf.close()
            except Exception:
                pass
            self._logf = None


class FakeBridge:
    def __init__(self, available=True, data=None, error=None):
        self.available = available
        self.data = data
        self.error = error
        self.calls = []
        self.cookie = "COOKIE=test-secret"

    def is_available(self):
        return self.available

    def get_cookie(self, platform):
        return self.cookie

    def collect(self, platform, target, **kwargs):
        self.calls.append((platform, target, kwargs))
        if self.error is not None:
            raise self.error
        return self.data


class ChromeBridgeUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="chrome-bridge-test-")
        self.root = Path(self.tmp.name)
        self._old_auth = crawler_auth.AUTH_FILE
        self._old_interval = os.environ.get("ARTIST_COLLECTOR_CRAWL_INTERVAL")
        os.environ["ARTIST_COLLECTOR_CRAWL_INTERVAL"] = "0"
        crawler_auth.AUTH_FILE = self.root / "crawler_auth.json"
        chrome_bridge.configure(data_dir=self.root)

    def tearDown(self):
        crawler_auth.AUTH_FILE = self._old_auth
        if self._old_interval is None:
            os.environ.pop("ARTIST_COLLECTOR_CRAWL_INTERVAL", None)
        else:
            os.environ["ARTIST_COLLECTOR_CRAWL_INTERVAL"] = self._old_interval
        chrome_bridge.configure(data_dir=self.root)
        self.tmp.cleanup()

    def test_01_heartbeat_cookie_status_and_persistence(self):
        self.assertFalse(chrome_bridge.is_connected())
        ret = chrome_bridge.heartbeat({
            "worker_id": "chrome-extension", "version": "1.2.3",
            "cookies": {"pixiv": "PHPSESSID=secret-pixiv-cookie", "twitter": "auth_token=secret-tw", "weibo": "SUB=secret-wb"},
        })
        self.assertTrue(ret.get("ok"))
        self.assertTrue(ret.get("connected"))
        self.assertEqual(ret.get("poll_after_ms"), chrome_bridge.POLL_AFTER_MS)
        self.assertTrue(chrome_bridge.is_available())
        st = chrome_bridge.status()
        self.assertTrue(st["connected"])
        self.assertEqual(st["worker_id"], "chrome-extension")
        self.assertEqual(st["version"], "1.2.3")
        self.assertEqual(st["cookie_platforms"], ["pixiv", "twitter", "weibo"])
        self.assertEqual(st["pending"], 0)
        self.assertNotIn("secret-pixiv-cookie", json.dumps(st, ensure_ascii=False))
        self.assertEqual(chrome_bridge.get_cookie("pixiv"), "PHPSESSID=secret-pixiv-cookie")
        self.assertEqual(chrome_bridge.get_cookie_headers("twitter"), {"Cookie": "auth_token=secret-tw"})
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "PHPSESSID=secret-pixiv-cookie")
        # 重新 configure 从文件恢复，Cookie 值不进 status、但可复用
        chrome_bridge.configure(data_dir=self.root)
        self.assertTrue(chrome_bridge.is_connected())
        self.assertEqual(chrome_bridge.get_cookie("pixiv"), "PHPSESSID=secret-pixiv-cookie")
        # 空串清除；控制字符/超长被忽略
        chrome_bridge.heartbeat({"worker_id": "chrome-extension", "cookies": {"pixiv": "", "twitter": "bad\nvalue"}})
        self.assertEqual(chrome_bridge.get_cookie("pixiv"), "")
        self.assertEqual(chrome_bridge.get_cookie("twitter"), "auth_token=secret-tw")
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "")

    def test_02_poll_roundtrip_fifo_single_inflight_error_and_timeout(self):
        chrome_bridge.heartbeat({"worker_id": "chrome-extension", "cookies": {"pixiv": "C=1"}})
        out = {}

        def worker():
            out["data"] = chrome_bridge.collect("pixiv", {"platform": "pixiv", "id": "12345"}, mode="preview", limit=6)

        th = threading.Thread(target=worker)
        th.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and chrome_bridge.status()["pending"] < 1:
            time.sleep(0.01)
        self.assertEqual(chrome_bridge.status()["pending"], 1)
        p1 = chrome_bridge.poll("chrome-extension")
        self.assertTrue(p1["ok"])
        job = p1["job"]
        self.assertEqual(job["platform"], "pixiv")
        self.assertEqual(job["mode"], "preview")
        self.assertEqual(job["limit"], 6)
        self.assertEqual(job["target"]["id"], "12345")
        self.assertEqual(job["target"]["profile_url"], "https://www.pixiv.net/users/12345")
        self.assertIn("id", job)
        self.assertIsNone(chrome_bridge.poll("chrome-extension")["job"])  # 单 inflight，不能重复派发
        res = chrome_bridge.result({"id": job["id"], "ok": True, "data": {"platform": "pixiv", "user": {}, "works": []}})
        self.assertTrue(res["ok"])
        th.join(5)
        self.assertFalse(th.is_alive())
        self.assertEqual(out["data"]["platform"], "pixiv")
        self.assertIsNone(chrome_bridge.poll("chrome-extension")["job"])
        # 错误结果 → ChromeBridgeError（不是超时）
        err_out = {}

        def worker2():
            try:
                chrome_bridge.collect("twitter", {"platform": "twitter", "id": "foo"}, mode="crawl", limit=3)
            except Exception as exc:
                err_out["exc"] = exc

        th2 = threading.Thread(target=worker2)
        th2.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not chrome_bridge.status()["pending"]:
            time.sleep(0.01)
        job2 = chrome_bridge.poll("chrome-extension")["job"]
        self.assertEqual(job2["mode"], "crawl")
        self.assertEqual(job2["target"]["profile_url"], "https://x.com/foo")
        chrome_bridge.result({"id": job2["id"], "ok": False, "error": "login_required"})
        th2.join(5)
        self.assertIsInstance(err_out.get("exc"), chrome_bridge.ChromeBridgeError)
        self.assertIn("login_required", str(err_out["exc"]))
        # 未连接 / 超时
        with chrome_bridge._lock:
            chrome_bridge._state["last_seen_ts"] = 0.0
        with self.assertRaises(chrome_bridge.ChromeBridgeUnavailable):
            chrome_bridge.collect("pixiv", {"platform": "pixiv", "id": "1"})
        chrome_bridge.heartbeat({"worker_id": "chrome-extension"})
        start = time.monotonic()
        with self.assertRaises(chrome_bridge.ChromeBridgeTimeout):
            chrome_bridge.collect("pixiv", {"platform": "pixiv", "id": "1"}, timeout=0.15)
        self.assertLess(time.monotonic() - start, 2.0)
        self.assertEqual(chrome_bridge.status()["pending"], 0)
        # 参数校验
        with self.assertRaises(chrome_bridge.ChromeBridgeError):
            chrome_bridge.result({"ok": True})
        with self.assertRaises(chrome_bridge.ChromeBridgeError):
            chrome_bridge.heartbeat({"worker_id": "x", "cookies": []})


class ChromeBridgeHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="chrome-bridge-http-")
        cls.data_dir = Path(cls.tmp.name)
        (cls.data_dir / "curated").mkdir(parents=True)
        shutil.copy2(ROOT / "data/curated/artists.json", cls.data_dir / "curated/artists.json")
        if (ROOT / "data/folders.json").exists():
            shutil.copy2(ROOT / "data/folders.json", cls.data_dir / "folders.json")
        cls.server = TempServer(cls.data_dir)
        cls.port = cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.tmp.cleanup()

    def test_03_http_chrome_bridge_routes_and_cors(self):
        status, body, _ = _http(self.port, "GET", "/api/chrome-bridge/status")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(body["connected"])
        for key in ("connected", "last_seen", "worker_id", "version", "pending", "inflight", "cookie_platforms", "cookie_sync_at"):
            self.assertIn(key, body)
        status, body, _ = _http(self.port, "POST", "/api/chrome-bridge/heartbeat", {
            "worker_id": "chrome-extension", "version": "test-1.0", "cookies": {"pixiv": "PHPSESSID=http-secret"},
        })
        self.assertEqual(status, 200, body)
        self.assertTrue(body["connected"])
        status, body, hdrs = _http(self.port, "GET", "/api/chrome-bridge/status")
        self.assertTrue(body["connected"])
        self.assertEqual(body["worker_id"], "chrome-extension")
        self.assertEqual(body["cookie_platforms"], ["pixiv"])
        self.assertNotIn("http-secret", json.dumps(body, ensure_ascii=False))
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")
        self.assertTrue((self.data_dir / "chrome_bridge_state.json").exists())
        self.assertTrue((self.data_dir / "chrome_bridge_cookies.json").exists())
        status, body, _ = _http(self.port, "GET", "/api/chrome-bridge/poll?worker_id=chrome-extension")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIsNone(body["job"])
        status, body, _ = _http(self.port, "POST", "/api/chrome-bridge/result", {"ok": True})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(body.get("error"), "invalid_bridge_result")
        status, body, _ = _http(self.port, "POST", "/api/chrome-bridge/heartbeat", {"worker_id": "x", "cookies": []})
        self.assertEqual(status, 400)
        self.assertEqual(body.get("error"), "invalid_bridge_heartbeat")
        status, body, hdrs = _http(self.port, "OPTIONS", "/api/chrome-bridge/status")
        self.assertEqual(status, 204)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")
        self.assertIn("POST", hdrs.get("access-control-allow-methods", ""))
        self.assertEqual(self.server.proc.poll(), None)
        # 测试不修改 curated
        self.assertEqual(_sha256(self.data_dir / "curated/artists.json"), _sha256(ROOT / "data/curated/artists.json"))


class ImporterChromeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="chrome-importer-test-")
        self.root = Path(self.tmp.name)
        self.media = self.root / "images"
        self.media.mkdir()
        self._old_bridge = importers._chrome_bridge
        self._old_download = importers._download_image
        self._old_pixiv = importers._fetch_pixiv
        self._old_twitter = importers._fetch_twitter
        self.downloads = []

        def fake_download(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
            self.downloads.append({"url": url, "base": base, "headers": dict(headers or {}), "referer": referer})
            dest = Path(dest_dir)
            dest.mkdir(parents=True, exist_ok=True)
            (dest / (base + ".jpg")).write_bytes(b"\xff\xd8\xff" + b"x" * 512)
            return "images/" + dest.name + "/" + base + ".jpg"

        importers._download_image = fake_download

    def tearDown(self):
        importers._chrome_bridge = self._old_bridge
        importers._download_image = self._old_download
        importers._fetch_pixiv = self._old_pixiv
        importers._fetch_twitter = self._old_twitter
        self.tmp.cleanup()

    def test_04_fetch_profile_pixiv_chrome_preferred(self):
        bridge = FakeBridge(data={
            "platform": "pixiv", "user": {"name": "测试画师", "bio": "人物插画 原创", "website": "https://x.com/example",
                                             "avatar": "https://i.pximg.net/avatar.jpg", "stats": {"followers": "12,345", "posted": 3}},
            "works": [
                {"work_id": "111", "title": "少女立绘", "image_url": "https://i.pximg.net/1.jpg", "page_count": 2, "album_index": 0, "tags": ["原创", "女の子"]},
                {"work_id": "112", "title": "R-18 测试", "image_url": "https://i.pximg.net/2.jpg", "xRestrict": 1, "tags": ["R-18"]},
                {"work_id": "113", "title": "第二张", "image_url": "https://i.pximg.net/3.jpg", "xRestrict": 0, "tags": ["人物"]},
            ],
            "partial": False, "errors": [], "note": "ok",
        })
        importers._chrome_bridge = bridge
        importers._fetch_pixiv = lambda *a, **k: self.fail("Chrome 在线时不得回退旧 Pixiv 直连")
        raw, info = importers.fetch_profile(
            {"platform": "pixiv", "key": "555", "artist_id": "pixiv_555", "profile_url": "https://www.pixiv.net/users/555"},
            self.media, safe_mode=True,
        )
        self.assertEqual(info["method"], "chrome_bridge")
        self.assertEqual(info["works"], 2)
        self.assertNotIn("fallback", info)
        self.assertEqual(raw["platform"], "pixiv")
        self.assertEqual(raw["id"], "pixiv_555")
        self.assertEqual(raw["pixiv_id"], "555")
        self.assertEqual(len(raw["representative_works"]), 2)
        self.assertEqual(raw["raw_import"]["method"], "chrome_bridge")
        self.assertEqual(raw["raw_import"]["selected_works"], 2)
        self.assertEqual(raw["raw_import"]["skipped_sensitive"], 1)
        self.assertTrue(any(x["label"] == "Twitter/X 链接" for x in raw["social_links"]))
        self.assertEqual(len(bridge.calls), 1)
        call = bridge.calls[0]
        self.assertEqual(call[0], "pixiv")
        self.assertEqual(call[1]["id"], "555")
        self.assertEqual(call[2]["mode"], "preview")
        self.assertEqual(call[2]["limit"], 6)
        self.assertTrue(all(d["headers"].get("Cookie") == "COOKIE=test-secret" for d in self.downloads))

    def test_05_fetch_profile_chrome_failure_does_not_fallback(self):
        importers._chrome_bridge = FakeBridge(error=chrome_bridge.ChromeBridgeError("扩展采集失败"))
        importers._fetch_pixiv = lambda *a, **k: self.fail("Chrome 已连接但失败时不得回退旧 Pixiv")
        importers._fetch_twitter = lambda *a, **k: self.fail("Chrome 已连接但失败时不得回退旧 Twitter")
        for platform, key, aid, url in (
            ("pixiv", "555", "pixiv_555", "https://www.pixiv.net/users/555"),
            ("twitter", "foo", "twitter_foo", "https://x.com/foo"),
        ):
            with self.assertRaises(importers.ImportFailure) as ctx:
                importers.fetch_profile({"platform": platform, "key": key, "artist_id": aid, "profile_url": url}, self.media)
            self.assertEqual(ctx.exception.code, "fetch_failed")
            self.assertIn("Chrome 登录态采集失败", ctx.exception.message)
        self.assertEqual(list((self.media / "imported").glob("*")) if (self.media / "imported").exists() else [], [])

    def test_06_fetch_profile_unavailable_falls_back_old_path(self):
        importers._chrome_bridge = FakeBridge(available=False)
        calls = []

        def old_pixiv(target, media_dir, timeout=(10, 25), safe_mode=None):
            calls.append("pixiv")
            return {"id": "pixiv_555", "platform": "pixiv"}, {"method": "pixiv_ajax"}

        importers._fetch_pixiv = old_pixiv
        raw, info = importers.fetch_profile({"platform": "pixiv", "key": "555", "artist_id": "pixiv_555"}, self.media)
        self.assertEqual(calls, ["pixiv"])
        self.assertEqual(info["fallback"], "chrome_bridge_unavailable")
        self.assertIn("Chrome 登录态采集通道未连接", info["note"])
        self.assertEqual(raw["id"], "pixiv_555")


class CrawlerChromeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="chrome-crawler-test-")
        self.root = Path(self.tmp.name)
        self.old_bridge = crawler._chrome_bridge
        self.old_download = crawler._download_candidates
        self.old_record = crawler._crawl_links.record_twitter_profile if getattr(crawler, "_crawl_links", None) is not None else None
        self.old_twitter_source = crawler._crawl_twitter_source
        self.old_pixiv_source = crawler._crawl_pixiv_source
        self.download_calls = []
        self.sidecar_calls = []

    def tearDown(self):
        crawler._chrome_bridge = self.old_bridge
        crawler._download_candidates = self.old_download
        if getattr(crawler, "_crawl_links", None) is not None and self.old_record is not None:
            crawler._crawl_links.record_twitter_profile = self.old_record
        crawler._crawl_twitter_source = self.old_twitter_source
        crawler._crawl_pixiv_source = self.old_pixiv_source
        self.tmp.cleanup()

    def test_07_chrome_source_candidates_download_serial_and_sidecar(self):
        bridge = FakeBridge(data={
            "platform": "twitter",
            "user": {"name": "@foo", "handle": "foo", "website": "https://pixiv.net/member.php?id=999", "bio": "人物插画"},
            "works": [
                {"tweet_id": "1900000000000000001", "id": "1900000000000000001", "title": "作品一", "image_url": "https://pbs.twimg.com/media/a.jpg",
                 "tags": ["原创", "人物"], "possibly_sensitive": False, "likes": 3, "media_index": 1},
                {"tweet_id": "1900000000000000002", "id": "1900000000000000002", "title": "R-18", "image_url": "https://pbs.twimg.com/media/b.jpg",
                 "possibly_sensitive": True, "tags": ["R-18"]},
                {"tweet_id": "1900000000000000003", "id": "1900000000000000003", "title": "视频", "image_url": "https://pbs.twimg.com/media/c.jpg",
                 "media_type": "video"},
            ],
            "partial": False, "errors": [], "note": "来自 Chrome 标签页",
        })
        crawler._chrome_bridge = bridge
        crawler._crawl_links.record_twitter_profile = lambda *a, **k: self.sidecar_calls.append((a, k))
        captured = {}

        def fake_download(client, candidates, artist_id, media_dir, label, platform, reporter):
            captured.update({"candidates": candidates, "artist_id": artist_id, "media_dir": media_dir, "platform": platform})
            return [{"key": c["key"], "title": c["title"], "image": "images/x.jpg"} for c in candidates], []

        crawler._download_candidates = fake_download
        works, errors, note, partial = crawler._crawl_chrome_source(
            client=object(), platform="twitter", configured=["@foo"], artist_id="twitter_foo",
            media_dir=self.root / "images", safe_mode=True, limit=10, reporter=crawler._Reporter(None), data_dir=self.root,
        )
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual(len(works), 1)
        self.assertEqual(len(captured["candidates"]), 1)
        cand = captured["candidates"][0]
        self.assertEqual(cand["key"], "twitter_1900000000000000001_1")
        self.assertEqual(cand["source"], "twitter")
        self.assertEqual(cand["_image_url"], "https://pbs.twimg.com/media/a.jpg")
        self.assertIn("Cookie", cand["_download_headers"])
        self.assertEqual(cand["title"], "作品一")
        self.assertEqual(cand["rating"], "safe")
        self.assertEqual(len(self.sidecar_calls), 1)
        self.assertEqual(bridge.calls[0][2]["mode"], "crawl")
        self.assertEqual(bridge.calls[0][2]["limit"], 10)
        self.assertTrue(bridge.calls[0][2]["include_r18"] is False)

    def test_08_chrome_failure_does_not_use_anonymous_source(self):
        crawler._chrome_bridge = FakeBridge(error=chrome_bridge.ChromeBridgeError("not_logged_in"))
        crawler._download_candidates = lambda *a, **k: ([], [])
        crawler._crawl_twitter_source = lambda *a, **k: self.fail("Chrome 已连接但失败时不得回退匿名 Twitter 来源")
        crawler._crawl_pixiv_source = lambda *a, **k: self.fail("Chrome 已连接但失败时不得回退匿名 Pixiv 来源")
        works, errors, note, partial = crawler._crawl_chrome_source(
            client=object(), platform="twitter", configured=["@foo"], artist_id="twitter_foo",
            media_dir=self.root / "images", safe_mode=True, limit=5, reporter=crawler._Reporter(None), data_dir=self.root,
        )
        self.assertEqual(works, [])
        self.assertTrue(partial)
        self.assertEqual(len(errors), 1)
        self.assertIn("Chrome 登录态采集失败", errors[0])
        # crawl_artist 在 Chrome 在线时也必须只走 Chrome 来源（不调用旧匿名来源）
        result = crawler.crawl_artist(
            "twitter_foo", {"twitter": ["foo"]}, data_dir=self.root / "data", media_dir=self.root / "images",
            max_works=5, use_chrome_bridge=None,
        )
        self.assertEqual(result.get("works"), [])
        self.assertTrue(result.get("errors"))
        self.assertFalse(any("回退匿名" in str(e) for e in result.get("errors", [])))


if __name__ == "__main__":
    unittest.main(verbosity=2)
