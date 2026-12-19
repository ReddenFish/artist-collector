# -*- coding: utf-8 -*-
"""task-55 隔离测试：全站限速/串行 + X 资料关联链接采集（不改真实 data/8788）。

覆盖：
- crawl_policy：默认 2.0s、环境变量覆盖/关闭、loopback 免等待、注入假时钟验证最小间隔、
  `_HttpClient.get` 每次重试前都调用 wait_for_slot、`_parallel` 强制串行、各站点 worker 常量/无并发池；
- crawl_links：`member.php?id=N`→pixiv target/canonical、website/url/entities/description 多来源、
  t.co 包装与 status/自身 handle 过滤、平台识别、去重、sidecar 原子合并/保留旧字段/自定义 link 合并、
  损坏兜底/路径穿越拒绝；
- 隔离 server（临时 data 副本 + 随机端口）：GET /api/artists/<id> 返回 linked_accounts（无/有/损坏），
  只读不改 curated、不测试真实 8788、真实 data 哈希前后不变。

运行： python -X utf8 tools/test_crawl_policy_links.py -v
"""
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import crawl_links  # noqa: E402
import crawl_policy  # noqa: E402
import crawler  # noqa: E402
import importers  # noqa: E402
import crawler_sites_mihuashi_weibo as mihuashi_weibo  # noqa: E402
import server  # noqa: E402


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _real_snapshot():
    """只读记录真实 data 关键文件 + crawler/profiles 目录哈希/条目。"""
    snap = {}
    for rel in ("data/curated/artists.json", "data/imported/artists.json", "data/folders.json"):
        path = ROOT / rel
        snap[rel] = _sha256(path) if path.exists() else None
    profiles = ROOT / "data/crawler/profiles"
    entries = {}
    if profiles.is_dir():
        for item in sorted(profiles.iterdir()):
            if item.is_file():
                entries[item.name] = _sha256(item)
    snap["profiles"] = entries
    return snap


def _http(port, method, path, timeout=15):
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.getcode()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except Exception:
        payload = raw.decode("utf-8", "replace")
    return status, payload


class TempServer:
    """在临时 data 副本上启动真实 app/server.py（--port 0，不碰真实 8788）。"""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir / "test_server.log"
        self.proc = None
        self.port = None
        self._logf = None

    def start(self):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["ARTIST_COLLECTOR_CRAWL_INTERVAL"] = "0"
        cmd = [
            sys.executable, "-X", "utf8", "-u", str(APP_DIR / "server.py"),
            "--host", "127.0.0.1", "--port", "0",
            "--data-dir", str(self.data_dir),
            "--media-dir", str(self.data_dir / "images"),
            "--tools-dir", str(TOOLS_DIR),
            "--no-scheduler",
        ]
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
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
            match = re.search(r"http://127\.0\.0\.1:(\d+)/", text)
            if match:
                port = int(match.group(1))
                try:
                    status, payload = _http(port, "GET", "/api/health", timeout=1.5)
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


class CrawlPolicyTests(unittest.TestCase):
    def setUp(self):
        self._old_env = os.environ.pop(crawl_policy.ENV_NAME, None)

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop(crawl_policy.ENV_NAME, None)
        else:
            os.environ[crawl_policy.ENV_NAME] = self._old_env

    def test_default_interval_and_env_override(self):
        self.assertEqual(crawl_policy.get_configured_interval(), 2.0)
        os.environ[crawl_policy.ENV_NAME] = "0.25"
        self.assertEqual(crawl_policy.get_configured_interval(), 0.25)
        os.environ[crawl_policy.ENV_NAME] = "0"
        self.assertEqual(crawl_policy.get_configured_interval(), 0.0)
        os.environ[crawl_policy.ENV_NAME] = "-3"
        self.assertEqual(crawl_policy.get_configured_interval(), 0.0)
        os.environ[crawl_policy.ENV_NAME] = "not-a-number"
        self.assertEqual(crawl_policy.get_configured_interval(), 2.0)

    def test_fake_clock_min_interval_and_loopback(self):
        now = [100.0]
        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(round(seconds, 6))
            now[0] += seconds

        limiter = crawl_policy.CrawlRateLimiter(interval=2.0, sleep=fake_sleep, clock=lambda: now[0])
        self.assertEqual(limiter.wait_if_needed("https://www.pixiv.net/users/1"), 0.0)
        self.assertEqual(sleeps, [])
        self.assertEqual(limiter.wait_if_needed("https://api.fxtwitter.com/x"), 2.0)
        self.assertEqual(sleeps, [2.0])
        self.assertEqual(limiter.wait_if_needed("https://example.com/a"), 2.0)
        self.assertEqual(sleeps, [2.0, 2.0])
        # 满间隔后不再等待。
        now[0] += 2.0
        self.assertEqual(limiter.wait_if_needed("https://example.com/b"), 0.0)
        # loopback 不等待、不消耗全局间隔。
        before = list(sleeps)
        for url in ("http://127.0.0.1:8788/api/health", "http://localhost:1234/a",
                    "http://[::1]:8806/x", "https://foo.localhost/x"):
            self.assertTrue(crawl_policy.is_loopback_url(url), url)
            self.assertEqual(limiter.wait_if_needed(url), 0.0)
        self.assertEqual(sleeps, before)
        # 间隔关闭时不等待。
        off = crawl_policy.CrawlRateLimiter(interval=0, sleep=fake_sleep, clock=lambda: now[0])
        self.assertEqual(off.wait_if_needed("https://example.com/c"), 0.0)
        self.assertEqual(off.wait_if_needed("https://example.com/d"), 0.0)

    def test_http_client_waits_before_every_attempt(self):
        class FakeResponse:
            def __init__(self, status):
                self.status_code = status
                self.closed = False

            def close(self):
                self.closed = True

        responses = [FakeResponse(503), FakeResponse(503), FakeResponse(200)]

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, **kwargs):
                self.calls.append((url, kwargs))
                return responses.pop(0)

        fake = FakeSession()
        first_response, second_response, last_response = responses
        client = crawler._HttpClient(proxies=None, timeout=(1, 1))
        client._local.session = fake
        waits = []
        original = crawler._crawl_policy.wait_for_slot
        crawler._crawl_policy.wait_for_slot = lambda url="": waits.append(url) or 0.0
        try:
            result = client.get("https://www.pixiv.net/ajax/test", retries=2, backoff=0)
        finally:
            crawler._crawl_policy.wait_for_slot = original
        self.assertIs(result, last_response)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(waits, ["https://www.pixiv.net/ajax/test"] * 3)
        self.assertEqual(len(fake.calls), 3)
        self.assertTrue(first_response.closed and second_response.closed)

    def test_serial_enforcement_in_parallel_and_importers(self):
        state = {"active": 0, "max_active": 0}
        lock = threading.Lock()
        done = []

        def make_task(index):
            def task():
                with lock:
                    state["active"] += 1
                    state["max_active"] = max(state["max_active"], state["active"])
                time.sleep(0.02)
                with lock:
                    state["active"] -= 1
                return index * 10
            return task

        results = crawler._parallel([make_task(i) for i in range(4)], workers=8,
                                    on_done=lambda done_n, total, index: done.append((done_n, total, index)))
        self.assertEqual([item[0] for item in results], ["ok"] * 4)
        self.assertEqual([item[1] for item in results], [0, 10, 20, 30])
        self.assertEqual(state["max_active"], 1, "_parallel 必须强制 worker_count=1")
        self.assertEqual(sorted(i for _, _, i in done), [0, 1, 2, 3])
        self.assertEqual(mihuashi_weibo._DOWNLOAD_WORKERS, 1)
        self.assertNotIn("ThreadPoolExecutor", inspect.getsource(importers))
        self.assertNotIn("as_completed", inspect.getsource(importers))
        pixiv_src = inspect.getsource(importers._fetch_pixiv)
        self.assertIn("for work_id in ids:", pixiv_src)
        self.assertIn("_fetch_pixiv_work(session, work_id", pixiv_src)
        self.assertIn("crawl_policy.wait_for_slot", inspect.getsource(importers._fetch_pixiv_work))
        self.assertIn("crawl_policy.wait_for_slot", inspect.getsource(importers._download_image))
        self.assertIn("worker_count = 1", inspect.getsource(crawler._parallel))


class LinkedAccountParsingTests(unittest.TestCase):
    def test_normalize_pixiv_member_php_and_users(self):
        old = crawl_links.normalize_pixiv_url("https://pixiv.net/member.php?id=12345")
        self.assertEqual(old, {"target": "12345",
                               "canonical_url": "https://www.pixiv.net/users/12345"})
        self.assertEqual(
            crawl_links.normalize_pixiv_url("http://www.pixiv.net/en/users/12345/artworks"),
            {"target": "12345", "canonical_url": "https://www.pixiv.net/users/12345"})
        self.assertIsNone(crawl_links.normalize_pixiv_url("https://www.pixiv.net/artworks/999"))
        self.assertIsNone(crawl_links.normalize_pixiv_url("https://x.com/alice/status/1"))

    def test_extract_all_sources_entities_and_filters(self):
        profile = {
            "screen_name": "alice",
            "name": "Alice",
            "description": ("官网 https://www.pixiv.net/member.php?id=12345 ，"
                            "企划 https://t.co/wrapme ，旧推 https://x.com/alice/status/999"),
            "website": {"url": "https://t.co/abc",
                        "expanded_url": "https://www.pixiv.net/member.php?id=12345"},
            "url": "https://t.co/abc",
            "entities": {
                "url": {"urls": [
                    {"url": "https://t.co/abc", "expanded_url": "https://www.pixiv.net/users/12345"},
                    {"url": "https://www.pixiv.net/users/12345", "expanded_url": "https://www.pixiv.net/users/12345"},
                ]},
                "description": {"urls": [
                    {"url": "https://space.bilibili.com/777", "expanded_url": "https://space.bilibili.com/777"},
                    {"url": "https://x.com/otherguy", "expanded_url": "https://x.com/otherguy"},
                    {"url": "https://x.com/alice", "expanded_url": "https://x.com/alice"},
                    {"url": "https://x.com/alice/status/999", "expanded_url": "https://x.com/alice/status/999"},
                    {"url": "https://www.weibo.com/u/12345", "expanded_url": "https://www.weibo.com/u/12345"},
                    {"url": "https://www.artstation.com/bob", "expanded_url": "https://www.artstation.com/bob"},
                    {"url": "https://www.mihuashi.com/users/888", "expanded_url": "https://www.mihuashi.com/users/888"},
                    {"url": "https://t.co/hidden", "expanded_url": "https://t.co/hidden"},
                ]},
            },
        }
        links = crawl_links.extract_linked_accounts(profile, owner_handle="alice")
        self.assertEqual(crawl_links.parse_profile_links, crawl_links.extract_linked_accounts)
        self.assertEqual(crawl_links.extract_profile_links, crawl_links.extract_linked_accounts)
        by_key = {(item["platform"], item["target"]): item for item in links}
        self.assertEqual(len(links), 6, json.dumps(links, ensure_ascii=False, indent=2))
        self.assertEqual(set(by_key), {
            ("pixiv", "12345"), ("bilibili", "777"), ("twitter", "otherguy"),
            ("weibo", "12345"), ("artstation", "bob"), ("mihuashi", "888"),
        })
        pixiv = by_key[("pixiv", "12345")]
        self.assertEqual(pixiv["url"], "https://www.pixiv.net/member.php?id=12345")
        self.assertEqual(pixiv["host"], "www.pixiv.net")
        self.assertEqual(pixiv["domain"], "pixiv.net")
        self.assertEqual(pixiv["canonical_url"], "https://www.pixiv.net/users/12345")
        for item in links:
            self.assertTrue(item["url"].startswith("https://"), item)
            self.assertNotIn("t.co", item["url"])
            self.assertNotIn("/status/", item["url"])
            self.assertNotEqual(item.get("target"), "alice")
            for key in ("url", "host", "domain", "platform", "target", "canonical_url", "source"):
                self.assertIn(key, item)
        # t.co/status/自身主页全部被过滤；相同 pixiv 链接在不同来源只保留一条。
        flat = json.dumps(links, ensure_ascii=False)
        self.assertNotIn("t.co", flat)
        self.assertNotIn("/status/", flat)
        self.assertNotIn("x.com/alice", flat)

    def test_description_text_urls_and_dedupe(self):
        profile = {
            "screen_name": "bob",
            "description": ("contact: https://www.pixiv.net/member.php?id=42 and "
                            "https://www.pixiv.net/users/42 and https://x.com/bob/status/7"),
            "entities": {"description": {"urls": [
                {"url": "https://www.pixiv.net/member.php?id=42", "expanded_url": "https://www.pixiv.net/member.php?id=42"},
            ]}},
        }
        links = crawl_links.extract_linked_accounts(profile, owner_handle="@bob")
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["platform"], "pixiv")
        self.assertEqual(links[0]["target"], "42")
        self.assertEqual(links[0]["canonical_url"], "https://www.pixiv.net/users/42")
        # 非字符串/空输入安全。
        self.assertEqual(crawl_links.extract_linked_accounts(None), [])
        self.assertEqual(crawl_links.extract_linked_accounts({"description": None, "website": {"x": 1}}), [])


class SidecarTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="cate_crawl_links_sidecar_")
        self.data_dir = Path(self.tmpdir) / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_sidecar_merge_preserves_existing_and_dedupes(self):
        aid = "artist_sidecar_01"
        path = crawl_links.sidecar_path(self.data_dir, aid)
        _write_json(path, {
            "schema": 1, "artist_id": aid, "custom_field": {"keep": True},
            "profiles": {"old": {"handle": "old", "linked_accounts": [
                {"url": "https://x.com/old", "host": "x.com", "domain": "x.com",
                 "platform": "twitter", "target": "old", "canonical_url": "https://x.com/old",
                 "source": "website", "source_handle": "old"},
            ]}},
            "linked_accounts": [
                {"url": "https://x.com/old", "host": "x.com", "domain": "x.com",
                 "platform": "twitter", "target": "old", "canonical_url": "https://x.com/old",
                 "source": "website", "source_handle": "old"},
                {"url": "https://www.pixiv.net/member.php?id=555", "host": "www.pixiv.net", "domain": "pixiv.net",
                 "platform": "pixiv", "target": "555", "canonical_url": "https://www.pixiv.net/users/555",
                 "source": "website", "source_handle": "old"},
            ],
        })
        profile = {
            "screen_name": "new_handle", "name": "新账号",
            "description": "pixiv: https://www.pixiv.net/member.php?id=555 和 https://space.bilibili.com/999",
            "entities": {"url": {"urls": [
                {"url": "https://t.co/z", "expanded_url": "https://www.pixiv.net/member.php?id=555"},
            ]}},
        }
        doc = crawl_links.record_twitter_profile(
            self.data_dir, aid, "new_handle", profile, fetched_at="2026-12-19T22:00:00+08:00")
        self.assertEqual(doc["custom_field"], {"keep": True})
        self.assertEqual(set(doc["profiles"]), {"old", "new_handle"})
        self.assertEqual(doc["profiles"]["new_handle"]["screen_name"], "new_handle")
        self.assertEqual(doc["profiles"]["new_handle"]["fetched_at"], "2026-12-19T22:00:00+08:00")
        links = doc["linked_accounts"]
        # 旧 twitter + 新 bilibili + 合并后的 pixiv（旧记录保留 source_handle=old）。
        self.assertEqual(len(links), 3, json.dumps(links, ensure_ascii=False, indent=2))
        self.assertEqual({(l["platform"], l["target"]) for l in links}, {
            ("twitter", "old"), ("bilibili", "999"), ("pixiv", "555")})
        pixiv = [l for l in links if l["platform"] == "pixiv"][0]
        self.assertEqual(pixiv["canonical_url"], "https://www.pixiv.net/users/555")
        self.assertEqual(pixiv["source_handle"], "old")
        bili = [l for l in links if l["platform"] == "bilibili"][0]
        self.assertEqual(bili["source_handle"], "new_handle")
        # 读回一致；第二次合并不同 handle 不产生重复。
        self.assertEqual(crawl_links.read_linked_accounts(self.data_dir, aid), links)
        doc2 = crawl_links.record_twitter_profile(
            self.data_dir, aid, "third_handle",
            {"screen_name": "third_handle", "description": "https://www.pixiv.net/users/555"},
            fetched_at="2026-12-19T22:01:00+08:00")
        self.assertEqual(len(doc2["profiles"]), 3)
        self.assertEqual(len(doc2["linked_accounts"]), 3)
        self.assertEqual(doc2["custom_field"], {"keep": True})
        # 无临时文件残留，sidecar 为合法 JSON。
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])
        json.loads(path.read_text(encoding="utf-8"))

    def test_sidecar_corrupt_missing_and_path_validation(self):
        aid = "artist_sidecar_02"
        self.assertEqual(crawl_links.read_linked_accounts(self.data_dir, aid), [])
        path = crawl_links.sidecar_path(self.data_dir, aid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{broken json", encoding="utf-8")
        self.assertEqual(crawl_links.read_linked_accounts(self.data_dir, aid), [])
        self.assertEqual(crawl_links.load_profile_sidecar(self.data_dir, aid), {})
        with self.assertRaises(ValueError):
            crawl_links.sidecar_path(self.data_dir, "../evil")
        with self.assertRaises(ValueError):
            crawl_links.sidecar_path(self.data_dir, "a/b")
        with self.assertRaises(ValueError):
            crawl_links.record_twitter_profile(self.data_dir, aid, "", {"description": "x"})

    def test_record_profile_failure_does_not_overwrite_existing(self):
        aid = "artist_sidecar_03"
        path = crawl_links.sidecar_path(self.data_dir, aid)
        _write_json(path, {"custom": 1, "profiles": {"a": {"handle": "a"}}, "linked_accounts": []})
        before = _sha256(path)
        with self.assertRaises(ValueError):
            crawl_links.record_twitter_profile(self.data_dir, aid, "", {"description": "x"})
        self.assertEqual(_sha256(path), before)


class IsolatedServerLinkedAccountsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="cate_crawl_links_server_")
        cls.data_dir = Path(cls.tmpdir) / "data"
        (cls.data_dir / "curated").mkdir(parents=True, exist_ok=True)
        (cls.data_dir / "imported").mkdir(parents=True, exist_ok=True)
        for rel in ("data/curated/artists.json", "data/imported/artists.json", "data/folders.json"):
            src = ROOT / rel
            if src.exists():
                shutil.copy2(src, cls.data_dir / rel.split("/", 1)[1])
        doc = json.loads((cls.data_dir / "curated/artists.json").read_text(encoding="utf-8"))
        cls.artists = doc["artists"]
        cls.aid = str(cls.artists[0]["id"])
        cls.other_id = str(cls.artists[1]["id"]) if len(cls.artists) > 1 else cls.aid + "_other"
        cls.sidecar = {
            "schema": 1, "artist_id": cls.aid,
            "profiles": {"alice": {"handle": "alice", "linked_accounts": []}},
            "linked_accounts": [
                {"url": "https://www.pixiv.net/member.php?id=12345", "host": "www.pixiv.net",
                 "domain": "pixiv.net", "platform": "pixiv", "target": "12345",
                 "canonical_url": "https://www.pixiv.net/users/12345", "source": "website",
                 "source_handle": "alice"},
                {"url": "https://space.bilibili.com/777", "host": "space.bilibili.com",
                 "domain": "space.bilibili.com", "platform": "bilibili", "target": "777",
                 "canonical_url": "https://space.bilibili.com/777",
                 "source": "entities.description.urls", "source_handle": "alice"},
            ],
        }
        _write_json(crawl_links.sidecar_path(cls.data_dir, cls.aid), cls.sidecar)
        cls.real_before = _real_snapshot()
        cls.server = TempServer(cls.data_dir)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_01_detail_includes_sidecar_linked_accounts(self):
        sidecar_path = crawl_links.sidecar_path(self.data_dir, self.aid)
        sidecar_before = _sha256(sidecar_path)
        curated_path = self.data_dir / "curated/artists.json"
        curated_before = _sha256(curated_path)
        status, payload = _http(self.server.port, "GET", "/api/artists/" + urllib.parse.quote(self.aid))
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("linked_accounts"), self.sidecar["linked_accounts"])
        self.assertEqual(_sha256(sidecar_path), sidecar_before, "GET 不应改写 sidecar")
        self.assertEqual(_sha256(curated_path), curated_before, "GET 不应改写 curated")
        raw = json.loads(curated_path.read_text(encoding="utf-8"))
        self.assertNotIn("linked_accounts", json.dumps(raw, ensure_ascii=False),
                         "linked_accounts 不得写回 curated")

    def test_02_detail_without_sidecar_returns_empty_list(self):
        if self.other_id == self.aid:
            self.skipTest("fixture 只有一个 artist")
        status, payload = _http(self.server.port, "GET", "/api/artists/" + urllib.parse.quote(self.other_id))
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("linked_accounts"), [])
        self.assertFalse(crawl_links.sidecar_path(self.data_dir, self.other_id).exists())

    def test_03_detail_with_corrupt_sidecar_is_resilient(self):
        if self.other_id == self.aid:
            self.skipTest("fixture 只有一个 artist")
        path = crawl_links.sidecar_path(self.data_dir, self.other_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{corrupt", encoding="utf-8")
        status, payload = _http(self.server.port, "GET", "/api/artists/" + urllib.parse.quote(self.other_id))
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("linked_accounts"), [])

    def test_04_real_data_untouched(self):
        after = _real_snapshot()
        self.assertEqual(after, self.real_before,
                         "测试期间真实 data 关键文件或 crawler/profiles 发生变化（应只读）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
