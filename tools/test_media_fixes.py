#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-6 媒体/抓取修复回归测试（纯离线 mock；不抓外网、不写真实 data/）。

覆盖：
* Pixiv 原图优先：crawler._pixiv_detail / importers._fetch_pixiv_work 及 _fetch_pixiv 选择；
* crawler_auth：原子写、权限尝试、strip/长度/控制字符、清除、损坏容错、handle_get/post；
* Cookie 注入：crawler._pixiv_detail / _download_candidate 本地 HTTP mock，
  importers._pixiv_json / _fetch_pixiv_work / _download_image（假 session）；
* safe_mode：crawler/importers 的 R18/敏感过滤、显式参数优先、settings.json 默认读取，
  following._refresh_crawler / _refresh_importers 从 ctx.settings 或 ctx.repo.settings 传入；
* Twitter FxTwitter name=orig 规范化、safe_mode 过滤；
* ArtStation large 升级、Bilibili pic.url、米画师去裁切后缀、XHS 原图字段优先。

运行：
    python -X utf8 tools/test_media_fixes.py
    python -X utf8 tools/test_media_fixes.py -v

测试开始即把所有模块写入指向临时目录；结尾校验真实 data/crawler_auth.json 未被改动。
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = Path(__file__).resolve().parent
for _p in (str(APP_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import crawler  # noqa: E402
import crawler_auth  # noqa: E402
import crawler_sites_art_bili as art_bili  # noqa: E402
import crawler_sites_mihuashi_weibo as mihua_weibo  # noqa: E402
import crawler_sites_xhs as xhs_site  # noqa: E402
import following  # noqa: E402
import importers  # noqa: E402

REAL_AUTH_FILE = ROOT / "data" / "crawler_auth.json"
REAL_SETTINGS_FILE = ROOT / "data" / "settings.json"


def _snapshot(path: Path) -> tuple[bool, bytes]:
    try:
        data = path.read_bytes()
    except OSError:
        return False, b""
    return True, data


_REAL_AUTH_BEFORE = _snapshot(REAL_AUTH_FILE)
_REAL_SETTINGS_BEFORE = _snapshot(REAL_SETTINGS_FILE)
_DEFAULT_AUTH_FILE = crawler_auth.AUTH_FILE
_DEFAULT_SETTINGS_FILE = importers._SETTINGS_FILE


def tearDownModule():  # noqa: N802 - unittest hook
    """任何测试都不应写真实数据；若意外改动则还原并让整轮测试失败。"""
    problems = []
    for path, before, label in (
        (REAL_AUTH_FILE, _REAL_AUTH_BEFORE, "data/crawler_auth.json"),
        (REAL_SETTINGS_FILE, _REAL_SETTINGS_BEFORE, "data/settings.json"),
    ):
        now = _snapshot(path)
        if now != before:
            problems.append(label)
            if before[0]:
                path.write_bytes(before[1])
            else:
                try:
                    path.unlink()
                except OSError:
                    pass
    # 恢复模块默认，避免测试影响同进程后续代码。
    crawler_auth.AUTH_FILE = _DEFAULT_AUTH_FILE
    importers._SETTINGS_FILE = _DEFAULT_SETTINGS_FILE
    if problems:
        raise AssertionError("测试污染了真实数据文件：%s" % ", ".join(problems))


def _hdr(record: dict, name: str):
    """大小写不敏感取 header。"""
    for key, value in (record.get("headers") or {}).items():
        if key.lower() == name.lower():
            return value
    return None


def _jpeg_bytes(size: int = 6000) -> bytes:
    return b"\xff\xd8\xff\xe0" + b"\x00" * max(0, size - 4)


# ---------------------------------------------------------------------------
# 临时 auth 文件 / settings 文件 fixture
# ---------------------------------------------------------------------------
class AuthTempCase(unittest.TestCase):
    """把 crawler_auth.AUTH_FILE 与 importers._SETTINGS_FILE 指到临时目录。"""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory(prefix="crawler-media-test-")
        self.tmp = Path(self._tmpdir.name)
        self.data_dir = self.tmp / "data"
        self.auth_file = self.data_dir / "crawler_auth.json"
        self._orig_auth_file = crawler_auth.AUTH_FILE
        self._orig_settings_file = importers._SETTINGS_FILE
        crawler_auth.AUTH_FILE = self.auth_file
        importers._SETTINGS_FILE = self.data_dir / "settings.json"
        self.media = self.tmp / "media"
        self.media.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        crawler_auth.AUTH_FILE = self._orig_auth_file
        importers._SETTINGS_FILE = self._orig_settings_file
        self._tmpdir.cleanup()

    def write_settings(self, data):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = importers._SETTINGS_FILE
        if isinstance(data, (bytes, bytearray)):
            path.write_bytes(bytes(data))
        elif isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# (b) crawler_auth 存储
# ---------------------------------------------------------------------------
class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        try:
            self.records.append(self.format(record))
        except Exception:
            pass


class CrawlerAuthTests(AuthTempCase):
    def test_initial_status_shape_and_empty_headers(self):
        st = crawler_auth.status()
        self.assertEqual(list(st.keys()), ["pixiv", "twitter", "weibo"])
        for platform in ("pixiv", "twitter", "weibo"):
            self.assertEqual(st[platform], {"configured": False, "updated_at": ""})
            self.assertEqual(crawler_auth.get_cookie(platform), "")
            self.assertEqual(crawler_auth.get_headers(platform), {})
        self.assertEqual(crawler_auth.get_cookie("unknown"), "")
        self.assertEqual(crawler_auth.get_headers("unknown", {"X": "1"}), {"X": "1"})
        self.assertFalse(self.auth_file.exists())

    def test_save_roundtrip_status_headers_and_file_structure(self):
        cookie = "PHPSESSID=abc123; id=42; __Secure-1=yes"
        saved = crawler_auth.save({"pixiv": "  %s  " % cookie, "twitter": "auth_token=xyz"})
        self.assertTrue(saved["pixiv"]["configured"])
        self.assertTrue(saved["twitter"]["configured"])
        self.assertFalse(saved["weibo"]["configured"])
        self.assertRegex(saved["pixiv"]["updated_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(saved["pixiv"]["updated_at"], saved["twitter"]["updated_at"])
        # status 不回传 Cookie 原文
        self.assertNotIn("PHPSESSID", json.dumps(saved))
        self.assertEqual(crawler_auth.get_cookie("pixiv"), cookie)
        self.assertEqual(crawler_auth.get_headers("pixiv"), {"Cookie": cookie})
        merged = crawler_auth.get_headers("pixiv", {"Referer": "https://www.pixiv.net/", "X-Extra": "1"})
        self.assertEqual(
            merged,
            {"Cookie": cookie, "Referer": "https://www.pixiv.net/", "X-Extra": "1"},
        )
        # extra 中同名键按文档覆盖；None 值忽略
        merged2 = crawler_auth.get_headers("pixiv", {"Cookie": "OTHER=1", "Skip": None})
        self.assertEqual(merged2, {"Cookie": "OTHER=1"})
        self.assertEqual(
            crawler_auth.get_headers("twitter", {"User-Agent": "UA"}),
            {"Cookie": "auth_token=xyz", "User-Agent": "UA"},
        )
        self.auth_file.exists()
        raw = json.loads(self.auth_file.read_text(encoding="utf-8"))
        self.assertEqual(list(raw.keys()), ["pixiv", "twitter"])
        self.assertEqual(set(raw["pixiv"].keys()), {"cookie", "updated_at"})
        self.assertEqual(raw["pixiv"]["cookie"], cookie)
        self.assertEqual(raw["pixiv"]["updated_at"], saved["pixiv"]["updated_at"])
        self.assertEqual(raw["twitter"]["cookie"], "auth_token=xyz")
        self.assertEqual(crawler_auth.status(), saved)

    def test_atomic_write_calls_chmod_and_survives_chmod_denial(self):
        modes = []
        real_chmod = os.chmod

        def recording_chmod(path, mode, *args, **kwargs):
            modes.append(mode)
            return real_chmod(path, mode, *args, **kwargs)

        with mock.patch.object(crawler_auth.os, "chmod", side_effect=recording_chmod):
            crawler_auth.save({"pixiv": "S=1"})
        self.assertIn(0o600, modes, "文件应尝试设为 0600")
        self.assertIn(0o700, modes, "父目录应尝试收紧为 0700")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.auth_file.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.auth_file.parent.stat().st_mode), 0o700)
        # chmod 全部失败（Windows 常见）不应影响保存与读取
        with mock.patch.object(crawler_auth.os, "chmod", side_effect=OSError("denied")):
            saved = crawler_auth.save({"weibo": "SUB=1"})
        self.assertTrue(saved["weibo"]["configured"])
        self.assertEqual(crawler_auth.get_cookie("weibo"), "SUB=1")

    def test_failed_replace_keeps_old_file_and_cleans_temp(self):
        crawler_auth.save({"pixiv": "OLD=1"})
        before = self.auth_file.read_bytes()
        with mock.patch.object(crawler_auth.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                crawler_auth.save({"pixiv": "NEW=1"})
        self.assertEqual(self.auth_file.read_bytes(), before)
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "OLD=1")
        leftovers = sorted(p.name for p in self.auth_file.parent.glob(".crawler_auth.*.tmp"))
        self.assertEqual(leftovers, [], "失败时不应遗留临时文件")

    def test_empty_values_delete_platform_keys(self):
        crawler_auth.save({"pixiv": "P=1", "twitter": "T=1", "weibo": "W=1"})
        st = crawler_auth.save({"pixiv": "   "})
        self.assertFalse(st["pixiv"]["configured"])
        self.assertEqual(st["pixiv"]["updated_at"], "")
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "")
        self.assertTrue(st["twitter"]["configured"])
        self.assertTrue(st["weibo"]["configured"])
        raw = json.loads(self.auth_file.read_text(encoding="utf-8"))
        self.assertEqual(set(raw.keys()), {"twitter", "weibo"})
        st = crawler_auth.save({"twitter": None})
        raw = json.loads(self.auth_file.read_text(encoding="utf-8"))
        self.assertEqual(set(raw.keys()), {"weibo"})
        self.assertFalse(st["twitter"]["configured"])
        st = crawler_auth.save({"weibo": "\t \n"})
        raw = json.loads(self.auth_file.read_text(encoding="utf-8"))
        self.assertEqual(raw, {})
        self.assertEqual(st, crawler_auth.status())
        self.assertTrue(all(not st[p]["configured"] and st[p]["updated_at"] == "" for p in ("pixiv", "twitter", "weibo")))
        # clear() 与空值等价
        crawler_auth.save({"pixiv": "P=2"})
        cleared = crawler_auth.clear("pixiv")
        self.assertFalse(cleared["pixiv"]["configured"])
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "")

    def test_strip_and_length_limit(self):
        max_len = crawler_auth.MAX_COOKIE_LENGTH
        self.assertEqual(max_len, 8192)
        crawler_auth.save({"pixiv": "  a=1  "})
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "a=1")
        long_ok = "x" * max_len
        st = crawler_auth.save({"pixiv": "  " + long_ok + "  "})
        self.assertTrue(st["pixiv"]["configured"])
        self.assertEqual(crawler_auth.get_cookie("pixiv"), long_ok)
        with self.assertRaises(ValueError) as cm:
            crawler_auth.save({"pixiv": "y" * (max_len + 1)})
        self.assertIn("过长", str(cm.exception))
        self.assertEqual(crawler_auth.get_cookie("pixiv"), long_ok, "超长拒绝后不应改动旧值")
        with self.assertRaises(ValueError):
            crawler_auth.save({"twitter": 123})
        with self.assertRaises(ValueError):
            crawler_auth.save("not-a-mapping")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            crawler_auth.save({"instagram": "x"})
        self.assertEqual(crawler_auth.get_cookie("twitter"), "")

    def test_control_characters_rejected_without_overwrite(self):
        crawler_auth.save({"pixiv": "VALID=1"})
        before = self.auth_file.read_bytes()
        bad_values = [
            "a=1\nb=2", "a=1\r\nb=2", "a=1\rb=2", "a=1\tb=2", "a=1\x00b=2",
            "a=1\x1fb=2", "a=1\x7fb=2", "\x08x", "id=1; x=\x0bY",
        ]
        for bad in bad_values:
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError) as cm:
                    crawler_auth.save({"pixiv": bad})
                self.assertIn("控制字符", str(cm.exception))
                self.assertEqual(crawler_auth.get_cookie("pixiv"), "VALID=1")
                self.assertEqual(self.auth_file.read_bytes(), before)
        # 仅首尾空白/制表符/换行不算控制字符：先 strip 后为空 → 清除
        crawler_auth.save({"pixiv": "VALID=1"})
        st = crawler_auth.save({"pixiv": " \t\n "})
        self.assertFalse(st["pixiv"]["configured"])

    def test_corrupt_or_malformed_file_tolerated(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        bad_contents = [
            "{not json",
            "",
            "[1, 2, 3]",
            '"a string"',
            b"\xff\xfe\x00bad",
            json.dumps({"pixiv": "raw-cookie-string"}).encode("utf-8"),
            json.dumps({"pixiv": {"cookie": 123, "updated_at": "x"}}).encode("utf-8"),
            json.dumps({"pixiv": {"cookie": "ok\nbad", "updated_at": "x"}}).encode("utf-8"),
            json.dumps({"pixiv": {"cookie": "x" * 9000}}).encode("utf-8"),
            json.dumps({"pixiv": {"cookie": "   "}}).encode("utf-8"),
        ]
        for content in bad_contents:
            with self.subTest(content=repr(content)[:50]):
                if isinstance(content, str):
                    self.auth_file.write_text(content, encoding="utf-8")
                else:
                    self.auth_file.write_bytes(content)
                st = crawler_auth.status()
                self.assertEqual(
                    st,
                    {p: {"configured": False, "updated_at": ""} for p in ("pixiv", "twitter", "weibo")},
                )
                self.assertEqual(crawler_auth.get_cookie("pixiv"), "")
                self.assertEqual(crawler_auth.get_headers("pixiv"), {})
        # 单平台损坏/非法不影响另一个平台；未知平台被忽略
        self.auth_file.write_text(
            json.dumps(
                {
                    "pixiv": {"cookie": "GOOD=1", "updated_at": "2026-01-02 03:04:05"},
                    "twitter": {"cookie": 5},
                    "weibo": "not-a-dict",
                    "instagram": {"cookie": "ignored"},
                }
            ),
            encoding="utf-8",
        )
        st = crawler_auth.status()
        self.assertTrue(st["pixiv"]["configured"])
        self.assertEqual(st["pixiv"]["updated_at"], "2026-01-02 03:04:05")
        self.assertFalse(st["twitter"]["configured"])
        self.assertFalse(st["weibo"]["configured"])
        self.assertEqual(set(st.keys()), {"pixiv", "twitter", "weibo"})
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "GOOD=1")
        # 损坏文件可被 save 修复覆盖
        self.auth_file.write_text("{broken", encoding="utf-8")
        saved = crawler_auth.save({"weibo": "SUB=2"})
        self.assertTrue(saved["weibo"]["configured"])
        self.assertRegex(saved["weibo"]["updated_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(saved["pixiv"], {"configured": False, "updated_at": ""})
        self.assertEqual(crawler_auth.get_cookie("weibo"), "SUB=2")
        self.assertFalse(crawler_auth.status()["pixiv"]["configured"])

    def test_missing_updated_at_is_tolerated(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.auth_file.write_text(json.dumps({"pixiv": {"cookie": "P=1"}}), encoding="utf-8")
        st = crawler_auth.status()
        self.assertEqual(st["pixiv"], {"configured": True, "updated_at": ""})
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "P=1")

    def test_handle_get_post_single_batch_and_clear(self):
        self.assertEqual(crawler_auth.handle_get(), crawler_auth.status())
        st = crawler_auth.handle_post({"platform": "pixiv", "cookie": " P=1 "})
        self.assertTrue(st["pixiv"]["configured"])
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "P=1")
        st = crawler_auth.handle_post({"updates": {"twitter": "T=1"}})
        self.assertTrue(st["twitter"]["configured"])
        st = crawler_auth.handle_post({"pixiv": "P=2", "weibo": "W=1"})
        self.assertEqual(crawler_auth.get_cookie("pixiv"), "P=2")
        self.assertEqual(crawler_auth.get_cookie("weibo"), "W=1")
        # clear:true
        st = crawler_auth.handle_post({"platform": "pixiv", "clear": True})
        self.assertFalse(st["pixiv"]["configured"])
        self.assertTrue(st["weibo"]["configured"])
        # 空 cookie 清除
        st = crawler_auth.handle_post({"platform": "weibo", "cookie": "   "})
        self.assertFalse(st["weibo"]["configured"])
        self.assertTrue(st["twitter"]["configured"])
        # 批量清空
        st = crawler_auth.handle_post({"updates": {"twitter": ""}})
        self.assertFalse(st["twitter"]["configured"])
        # 非法请求
        for payload in (
            None,
            [],
            "x",
            {"foo": "bar"},
            {"platform": "unknown", "cookie": "x"},
            {"platform": "unknown", "clear": True},
            {"platform": "pixiv", "cookie": 123},
            {"platform": "pixiv", "cookie": "a\nb"},
            {"updates": {"pixiv": "a\nb"}},
            {"updates": "not-a-dict"},
            {"pixiv": 123},
        ):
            with self.subTest(payload=repr(payload)):
                with self.assertRaises(ValueError):
                    crawler_auth.handle_post(payload)
        self.assertTrue(crawler_auth.get_cookie("pixiv") == "")

    def test_cookie_never_logged(self):
        secret = "PHPSESSID=super-secret-cookie-value; id=999"
        handler = _ListHandler()
        root_logger = logging.getLogger()
        old_level = root_logger.level
        root_logger.addHandler(handler)
        try:
            root_logger.setLevel(logging.DEBUG)
            saved = crawler_auth.save({"pixiv": secret})
            crawler_auth.status()
            crawler_auth.get_cookie("pixiv")
            crawler_auth.get_headers("pixiv", {"Referer": "https://www.pixiv.net/"})
            crawler_auth.handle_get()
        finally:
            root_logger.removeHandler(handler)
            root_logger.setLevel(old_level)
        self.assertNotIn("super-secret-cookie-value", "\n".join(handler.records))
        self.assertNotIn("super-secret-cookie-value", json.dumps(saved))
        self.assertNotIn(secret, self.auth_file.read_text(encoding="utf-8").split('"cookie":')[0])


# ---------------------------------------------------------------------------
# 本地 Pixiv mock（验证 _HttpClient / _get_json / _download_candidate 的 Cookie 头）
# ---------------------------------------------------------------------------
class _MockPixivHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静默测试输出
        pass

    def do_GET(self):  # noqa: N802
        server = self.server
        server.records.append(
            {
                "path": self.path,
                "headers": {key: value for key, value in self.headers.items()},
            }
        )
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path.startswith("/ajax/illust/"):
            payload = {"error": False, "body": server.illust_body}
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            status = 200
            ctype = "application/json; charset=utf-8"
        elif parsed.path in ("/img", "/tw.jpg"):
            data = server.image_bytes
            status = 200
            ctype = "image/jpeg"
        else:
            data = b"not found"
            status = 404
            ctype = "text/plain; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class _MockPixivServer:
    def __init__(self):
        self.records = []
        self.illust_body = {}
        self.image_bytes = _jpeg_bytes(6000)
        self.httpd = None
        self.thread = None
        self.base = ""

    def __enter__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MockPixivHandler)
        self.httpd.records = self.records
        self.httpd.illust_body = self.illust_body
        self.httpd.image_bytes = self.image_bytes
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        finally:
            if self.thread is not None:
                self.thread.join(timeout=5)
        return False


def _illust_body(illust_id="900", **overrides):
    body = {
        "illustId": str(illust_id),
        "id": str(illust_id),
        "xRestrict": 0,
        "illustTitle": "通常イラスト",
        "description": "",
        "tags": [{"tag": "イラスト"}],
        "urls": {
            "original": "https://i.pximg.net/img-original/img/2024/01/02/03/04/05/%s_p0.jpg" % illust_id,
            "regular": "https://i.pximg.net/img-master/img/2024/01/02/03/04/05/%s_p0_master1200.jpg" % illust_id,
            "small": "https://i.pximg.net/c/540x540_70/img-master/img/2024/01/02/03/04/05/%s_p0_master1200.jpg" % illust_id,
            "thumb": "https://i.pximg.net/c/250x250_80_a2/img-master/img/2024/01/02/03/04/05/%s_p0_square1200.jpg" % illust_id,
            "mini": "https://i.pximg.net/c/48x48/img-master/img/2024/01/02/03/04/05/%s_p0_square1200.jpg" % illust_id,
        },
        "userName": "Test Artist",
        "createDate": "2024-01-02T03:04:05+09:00",
        "likeCount": 12,
        "bookmarkCount": 34,
        "viewCount": 56,
        "width": 1200,
        "height": 1600,
        "pageCount": 1,
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------------------
# (a) crawler._pixiv_detail 原图优先 / R18 过滤
# ---------------------------------------------------------------------------
class CrawlerPixivDetailTests(AuthTempCase):
    def test_prefers_original_and_keeps_original_url(self):
        body = _illust_body("12345")
        urls = body["urls"]
        original = urls["original"]
        crawler_auth.save({"pixiv": "PHPSESSID=json-cookie; id=7"})
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}) as gj:
            cand = crawler._pixiv_detail(object(), "12345", False)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["_image_url"], original)
        self.assertEqual(cand["original_url"], original)
        self.assertEqual(cand["_image_url"], urls["original"])
        self.assertEqual(cand["key"], "pixiv_12345")
        self.assertEqual(cand["source"], "pixiv")
        self.assertEqual(cand["rating"], "safe")
        self.assertEqual(cand["width"], 1200)
        self.assertEqual(cand["height"], 1600)
        # JSON 请求带 Cookie，同时保留 UA/Referer/Accept
        self.assertEqual(gj.call_count, 1)
        args, kwargs = gj.call_args
        self.assertTrue(args[1].endswith("/ajax/illust/12345"))
        self.assertEqual(kwargs.get("params"), {"lang": "zh"})
        headers = kwargs.get("headers") or {}
        self.assertEqual(headers.get("Cookie"), "PHPSESSID=json-cookie; id=7")
        self.assertEqual(headers.get("Referer"), "https://www.pixiv.net/")
        self.assertEqual(headers.get("User-Agent"), crawler._UA)
        self.assertIn("Accept", headers)
        # 下载候选头保留 UA/Referer/Accept；_public_work 保留 original_url 并去掉内部字段
        dl_headers = cand["_download_headers"]
        self.assertEqual(dl_headers.get("User-Agent"), crawler._UA)
        self.assertEqual(dl_headers.get("Referer"), "https://www.pixiv.net/")
        self.assertIn("Accept", dl_headers)
        public = crawler._public_work(cand, "images/crawler/pixiv_12345/pixiv_12345.jpg")
        self.assertEqual(public["original_url"], original)
        self.assertEqual(public["image"], "images/crawler/pixiv_12345/pixiv_12345.jpg")
        self.assertEqual(public["thumb"], public["image"])
        self.assertFalse(any(k.startswith("_") for k in public.keys()))

    def test_key_order_irrelevant_original_still_wins(self):
        urls = {
            "mini": "https://i.pximg.net/mini.jpg",
            "thumb": "https://i.pximg.net/thumb.jpg",
            "small": "https://i.pximg.net/small.jpg",
            "regular": "https://i.pximg.net/regular.jpg",
            "original": "https://i.pximg.net/original.jpg?name=orig",
        }
        body = _illust_body("2", urls=urls)
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
            cand = crawler._pixiv_detail(object(), "2", False)
        self.assertEqual(cand["_image_url"], urls["original"])
        self.assertEqual(cand["original_url"], urls["original"])

    def test_fallback_order_when_original_missing(self):
        u_r = "https://i.pximg.net/regular.jpg"
        u_s = "https://i.pximg.net/small.jpg"
        u_t = "https://i.pximg.net/thumb.jpg"
        u_m = "https://i.pximg.net/mini.jpg"
        cases = [
            ({"regular": u_r, "small": u_s, "thumb": u_t, "mini": u_m}, u_r),
            ({"small": u_s, "thumb": u_t, "mini": u_m}, u_s),
            ({"thumb": u_t, "mini": u_m}, u_t),
            ({"mini": u_m}, u_m),
        ]
        for urls, expected in cases:
            with self.subTest(keys=list(urls.keys())):
                body = _illust_body("3", urls=urls)
                with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
                    cand = crawler._pixiv_detail(object(), "3", False)
                self.assertIsNotNone(cand)
                self.assertEqual(cand["_image_url"], expected)
                self.assertEqual(cand["original_url"], expected)

    def test_safe_mode_true_filters_r18_and_sensitive(self):
        cases = [
            {"xRestrict": 1, "illustTitle": "健全タイトル"},
            {"xRestrict": 2, "illustTitle": "健全タイトル"},
            {"xRestrict": 0, "illustTitle": "nsfw 新作"},
            {"xRestrict": 0, "illustTitle": "通常", "description": "R-18 描写あり"},
            {"xRestrict": 0, "illustTitle": "通常", "tags": [{"tag": "R-18"}]},
            {"xRestrict": 0, "illustTitle": "通常", "tags": [{"tag": "nsfw"}]},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                body = _illust_body("4", **overrides)
                with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
                    self.assertIsNone(crawler._pixiv_detail(object(), "4", True))
        # 正常全年龄作品在 safe_mode=True 下仍保留
        normal = _illust_body("5", illustTitle="健全なイラスト", tags=[{"tag": "イラスト"}])
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": normal}):
            cand = crawler._pixiv_detail(object(), "5", True)
        self.assertIsNotNone(cand)

    def test_safe_mode_false_keeps_r18_and_sensitive_with_rating(self):
        cases = [
            ({"xRestrict": 1, "illustTitle": "健全タイトル", "description": ""}, "sensitive"),
            ({"xRestrict": 2, "illustTitle": "健全タイトル", "description": ""}, "explicit"),
            ({"xRestrict": 0, "illustTitle": "nsfw 新作", "description": ""}, "safe"),
            ({"xRestrict": 0, "illustTitle": "通常", "description": "R-18 描写あり"}, "safe"),
            ({"xRestrict": 0, "illustTitle": "通常", "tags": [{"tag": "R-18"}]}, "safe"),
        ]
        for overrides, expected_rating in cases:
            with self.subTest(overrides=overrides):
                body = _illust_body("6", **overrides)
                with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
                    cand = crawler._pixiv_detail(object(), "6", False)
                self.assertIsNotNone(cand, "safe_mode=False 不应过滤 R18/敏感作品")
                self.assertEqual(cand["rating"], expected_rating)
                # 无论 rating 如何，均选择 original
                self.assertEqual(cand["_image_url"], body["urls"]["original"])

    def test_detail_end_to_end_local_http_cookie_injection(self):
        urls = _illust_body("777")["urls"]
        original = urls["original"]
        with _MockPixivServer() as srv:
            srv.httpd.illust_body = _illust_body("777")
            crawler_auth.save({"pixiv": "PHPSESSID=e2e; id=777"})
            with mock.patch.object(crawler, "_PIXIV_BASE", srv.base):
                client = crawler._HttpClient(proxies={}, timeout=(3, 8))
                cand = crawler._pixiv_detail(client, "777", False)
            self.assertEqual(len(srv.records), 1)
            rec = srv.records[0]
            self.assertTrue(rec["path"].startswith("/ajax/illust/777"))
            self.assertIn("lang=zh", rec["path"])
            self.assertEqual(_hdr(rec, "Cookie"), "PHPSESSID=e2e; id=777")
            self.assertEqual(_hdr(rec, "User-Agent"), crawler._UA)
            # JSON headers 来自模块级 _PIXIV_HEADERS（Referer 固定 pixiv.net）；
            # 下载候选的 Referer 用运行时 _PIXIV_BASE 拼接，所以测试 patch 后是本地 base。
            self.assertEqual(_hdr(rec, "Referer"), "https://www.pixiv.net/")
            self.assertEqual(cand["_image_url"], original)
            self.assertEqual(cand["original_url"], original)
            self.assertEqual(cand["_download_headers"]["User-Agent"], crawler._UA)
            self.assertEqual(cand["_download_headers"]["Referer"], srv.base + "/")

    def test_headers_helpers_without_cookie(self):
        h = crawler._pixiv_json_headers()
        self.assertNotIn("Cookie", h)
        self.assertEqual(h.get("User-Agent"), crawler._UA)
        self.assertEqual(h.get("Referer"), "https://www.pixiv.net/")
        d = crawler._pixiv_download_headers({"User-Agent": "UA-Custom", "Referer": "https://www.pixiv.net/artworks/1"})
        self.assertEqual(d, {"User-Agent": "UA-Custom", "Referer": "https://www.pixiv.net/artworks/1"})
        self.assertNotIn("Cookie", d)
        self.assertEqual(d["User-Agent"], "UA-Custom")
        self.assertEqual(d["Referer"], "https://www.pixiv.net/artworks/1")

    def test_headers_helpers_with_cookie_preserve_existing(self):
        crawler_auth.save({"pixiv": "PHPSESSID=helper; id=1"})
        h = crawler._pixiv_json_headers()
        self.assertEqual(h.get("Cookie"), "PHPSESSID=helper; id=1")
        self.assertEqual(h.get("User-Agent"), crawler._UA)
        self.assertEqual(h.get("Referer"), "https://www.pixiv.net/")
        d = crawler._pixiv_download_headers({"User-Agent": "UA-Custom", "Referer": "https://www.pixiv.net/artworks/1"})
        self.assertEqual(d.get("Cookie"), "PHPSESSID=helper; id=1")
        self.assertEqual(d.get("User-Agent"), "UA-Custom")
        self.assertEqual(d.get("Referer"), "https://www.pixiv.net/artworks/1")
        # 候选没有 headers 时：默认 UA/Referer 仍可用
        empty = crawler._pixiv_download_headers(None)
        self.assertEqual(empty.get("Cookie"), "PHPSESSID=helper; id=1")
        self.assertEqual(empty.get("Referer"), "https://www.pixiv.net/")


# ---------------------------------------------------------------------------
# (c) crawler._download_candidate Cookie 注入（本地 mock server）
# ---------------------------------------------------------------------------
class CrawlerDownloadTests(AuthTempCase):
    def test_pixiv_candidate_injects_cookie_and_keeps_headers(self):
        with _MockPixivServer() as srv:
            crawler_auth.save({"pixiv": "PHPSESSID=dl; id=99"})
            client = crawler._HttpClient(proxies={}, timeout=(3, 8))
            dest = self.tmp / "dl"
            dest.mkdir()
            orig_url = srv.base + "/img?orig=1"
            candidate = {
                "key": "pixiv_900",
                "source": "pixiv",
                "original_url": orig_url,
                "_image_url": orig_url,
                "_download_headers": {
                    "User-Agent": "CustomPixivUA",
                    "Referer": "https://www.pixiv.net/",
                    "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
                },
            }
            name, err = crawler._download_candidate(client, candidate, dest)
            self.assertIsNone(err)
            self.assertIsNotNone(name)
            self.assertTrue(name.endswith(".jpg"), name)
            self.assertEqual(len(srv.records), 1)
            rec = srv.records[0]
            self.assertEqual(rec["path"], "/img?orig=1")
            self.assertEqual(_hdr(rec, "Cookie"), "PHPSESSID=dl; id=99")
            self.assertEqual(_hdr(rec, "User-Agent"), "CustomPixivUA")
            self.assertEqual(_hdr(rec, "Referer"), "https://www.pixiv.net/")
            self.assertIn("image/", _hdr(rec, "Accept") or "")
            saved = dest / name
            self.assertTrue(saved.is_file())
            self.assertGreaterEqual(saved.stat().st_size, 5 * 1024)
            self.assertTrue(saved.read_bytes().startswith(b"\xff\xd8\xff"))
            self.assertEqual(list(dest.glob(".dl-*")), [])

    def test_non_pixiv_candidate_gets_no_pixiv_cookie(self):
        with _MockPixivServer() as srv:
            crawler_auth.save({"pixiv": "PHPSESSID=must-not-leak; id=99"})
            client = crawler._HttpClient(proxies={}, timeout=(3, 8))
            dest = self.tmp / "dl2"
            dest.mkdir()
            orig_url = srv.base + "/tw.jpg"
            candidate = {
                "key": "twitter_artist_1_1",
                "source": "twitter",
                "original_url": orig_url,
                "_image_url": orig_url,
                "_download_headers": {
                    "User-Agent": "FxTwitter/1.0",
                    "Referer": "https://pbs.twimg.com/",
                },
            }
            name, err = crawler._download_candidate(client, candidate, dest)
            self.assertIsNone(err)
            self.assertIsNotNone(name)
            rec = srv.records[0]
            self.assertIsNone(_hdr(rec, "Cookie"), "非 Pixiv 下载不应携带 Pixiv Cookie")
            self.assertEqual(_hdr(rec, "User-Agent"), "FxTwitter/1.0")
            self.assertEqual(_hdr(rec, "Referer"), "https://pbs.twimg.com/")
            self.assertTrue((dest / name).is_file())

    def test_pixiv_candidate_without_cookie_has_no_cookie_header(self):
        with _MockPixivServer() as srv:
            client = crawler._HttpClient(proxies={}, timeout=(3, 8))
            dest = self.tmp / "dl3"
            dest.mkdir()
            orig_url = srv.base + "/img"
            candidate = {
                "key": "pixiv_901",
                "source": "pixiv",
                "original_url": orig_url,
                "_image_url": orig_url,
                "_download_headers": {"User-Agent": "UA", "Referer": "https://www.pixiv.net/"},
            }
            name, err = crawler._download_candidate(client, candidate, dest)
            self.assertIsNone(err)
            rec = srv.records[0]
            self.assertIsNone(_hdr(rec, "Cookie"))
            self.assertEqual(_hdr(rec, "Referer"), "https://www.pixiv.net/")
            self.assertTrue((dest / name).is_file())


# ---------------------------------------------------------------------------
# (f) Twitter FxTwitter name=orig + safe_mode
# ---------------------------------------------------------------------------
class CrawlerTwitterTests(AuthTempCase):
    def _result(self, tweet_id="1234567890", handle="Artist", photos=None, text="Hello #art", sensitive=False, author=None):
        return {
            "id": tweet_id,
            "url": "https://x.com/%s/status/%s" % (handle, tweet_id),
            "text": text,
            "possibly_sensitive": sensitive,
            "author": author if author is not None else {"screen_name": handle, "name": "Artist Name"},
            "media": {"photos": photos if photos is not None else [{"url": "https://pbs.twimg.com/media/AAA.jpg", "width": 100, "height": 200}]},
            "likes": 5,
            "replies": 1,
            "reposts": 2,
            "bookmarks": 3,
            "views": 10,
            "created_at": "2024-01-02T03:04:05+00:00",
        }

    def test_original_url_normalization(self):
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/media/AAA.jpg"), "https://pbs.twimg.com/media/AAA.jpg?name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/media/BBB.jpg?name=orig"), "https://pbs.twimg.com/media/BBB.jpg?name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/media/CCC.jpg?name=small"), "https://pbs.twimg.com/media/CCC.jpg?name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/media/DDD.jpg?format=png&name=small"), "https://pbs.twimg.com/media/DDD.jpg?format=png&name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/media/EEE.jpg?format=jpg"), "https://pbs.twimg.com/media/EEE.jpg?format=jpg&name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://pbs.twimg.com/ext_tw_video_thumb/1/pu/img/F.jpg"), "https://pbs.twimg.com/ext_tw_video_thumb/1/pu/img/F.jpg?name=orig")
        self.assertEqual(crawler._tw_original_image_url("https://example.com/pic.jpg"), "https://example.com/pic.jpg")
        self.assertEqual(crawler._tw_original_image_url("https://example.com/pic.jpg?name=small"), "https://example.com/pic.jpg?name=small")
        self.assertEqual(crawler._tw_original_image_url(""), "")
        self.assertEqual(crawler._tw_original_image_url("http://pbs.twimg.com/media/G.jpg?name=orig"), "http://pbs.twimg.com/media/G.jpg?name=orig")

    def test_results_to_candidates_normalizes_every_photo(self):
        photos = [
            {"url": "https://pbs.twimg.com/media/AAA.jpg", "width": 100, "height": 200},
            {"url": "https://pbs.twimg.com/media/BBB.jpg?name=orig", "width": 100, "height": 200},
            {"url": "https://pbs.twimg.com/media/CCC.jpg?name=small", "width": 100, "height": 200},
            {"url": "https://pbs.twimg.com/media/DDD.jpg?format=png", "width": 100, "height": 200},
            {"url": "https://example.com/pic.jpg?name=small", "width": 100, "height": 200},
        ]
        cands, skipped = crawler._tw_results_to_candidates([self._result(photos=photos)], "Artist", False)
        self.assertEqual(skipped, 0)
        self.assertEqual(len(cands), 5)
        expected = [
            "https://pbs.twimg.com/media/AAA.jpg?name=orig",
            "https://pbs.twimg.com/media/BBB.jpg?name=orig",
            "https://pbs.twimg.com/media/CCC.jpg?name=orig",
            "https://pbs.twimg.com/media/DDD.jpg?format=png&name=orig",
            "https://example.com/pic.jpg?name=small",
        ]
        for cand, url in zip(cands, expected):
            with self.subTest(url=url):
                self.assertEqual(cand["original_url"], url)
                self.assertEqual(cand["_image_url"], url)
                self.assertEqual(cand["source"], "twitter")
                self.assertEqual(cand["_download_headers"], crawler._TW_PHOTO_DOWNLOAD_HEADERS)
        self.assertEqual([c["media_index"] for c in cands], [1, 2, 3, 4, 5])
        self.assertEqual(cands[0]["key"], "twitter_artist_1234567890_1")
        self.assertEqual(cands[0]["url"], "https://x.com/Artist/status/1234567890")
        self.assertEqual(cands[0]["page_count"], 5)
        self.assertEqual(cands[0]["rating"], "safe")

    def test_safe_mode_filtering_on_twitter_results(self):
        results = [
            self._result("1001", photos=[{"url": "https://pbs.twimg.com/media/safe.jpg"}], text="通常のイラスト"),
            self._result("1002", photos=[{"url": "https://pbs.twimg.com/media/sens.jpg"}], text="通常のイラスト", sensitive=True),
            self._result("1003", photos=[{"url": "https://pbs.twimg.com/media/nsfw.jpg"}], text="nsfw sketch"),
            self._result("1004", photos=[{"url": "https://pbs.twimg.com/media/safe2.jpg"}], text="R-18 新作"),
        ]
        cands, skipped = crawler._tw_results_to_candidates(results, "artist", True)
        self.assertEqual([c["tweet_id"] for c in cands], ["1001"])
        self.assertEqual(skipped, 3)
        self.assertEqual(cands[0]["_image_url"], "https://pbs.twimg.com/media/safe.jpg?name=orig")
        all_cands, skipped_all = crawler._tw_results_to_candidates(results, "artist", False)
        self.assertEqual([c["tweet_id"] for c in all_cands], ["1001", "1002", "1003", "1004"])
        self.assertEqual(skipped_all, 0)
        self.assertEqual([c["rating"] for c in all_cands], ["safe", "sensitive", "safe", "safe"])
        for cand in all_cands:
            self.assertTrue(cand["_image_url"].endswith("name=orig"))

    def test_invalid_or_other_author_results_skipped(self):
        results = [
            self._result("1001", author={"screen_name": "SomeoneElse"}),
            self._result("not-digits"),
            self._result("1002", photos=[]),
            {"id": "1003", "author": None, "media": {"photos": [{"url": "https://pbs.twimg.com/media/a.jpg"}]}},
            self._result("1004"),
        ]
        cands, skipped = crawler._tw_results_to_candidates(results, "Artist", False)
        self.assertEqual([c["tweet_id"] for c in cands], ["1004"])
        self.assertEqual(skipped, 0)


# ---------------------------------------------------------------------------
# 假 requests session（离线记录 headers / 返回假响应）
# ---------------------------------------------------------------------------
class _FakeResponse:
    def __init__(self, status=200, payload=None, content=b"", headers=None, json_error=False):
        self.status_code = status
        self._payload = payload
        self._content = content
        self.headers = dict(headers or {})
        self._json_error = json_error
        self.closed = False

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload

    def iter_content(self, chunk_size=64 * 1024):
        if self._content:
            yield self._content

    def close(self):
        self.closed = True


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def get(self, url, **kwargs):
        self.calls.append({"url": url, "kwargs": kwargs})
        if not self.responses:
            raise AssertionError("unexpected extra HTTP call: %s" % url)
        return self.responses.pop(0)

    def close(self):
        self.closed = True


# ---------------------------------------------------------------------------
# (c)(d) importers Cookie 注入与 safe_mode 过滤
# ---------------------------------------------------------------------------
class ImportersAuthInjectionTests(AuthTempCase):
    def test_pixiv_json_injects_cookie_header(self):
        crawler_auth.save({"pixiv": "PHPSESSID=json-cookie; id=7"})
        sess = _FakeSession([_FakeResponse(payload={"error": False, "body": {"name": "A", "userId": "7"}})])
        url = "https://www.pixiv.net/ajax/user/7?full=1&lang=zh"
        body = importers._pixiv_json(sess, url, timeout=(2, 5))
        self.assertEqual(body, {"name": "A", "userId": "7"})
        call = sess.calls[0]
        self.assertEqual(call["url"], url)
        self.assertEqual(call["kwargs"].get("timeout"), (2, 5))
        headers = call["kwargs"].get("headers") or {}
        self.assertEqual(headers.get("Cookie"), "PHPSESSID=json-cookie; id=7")
        self.assertNotIn("User-Agent", headers, "session 级 UA/Referer 由 requests 合并，不重复塞入")

    def test_pixiv_json_without_cookie_has_no_cookie_header(self):
        crawler_auth.save({"twitter": "T=1"})
        sess = _FakeSession([_FakeResponse(payload={"error": False, "body": {"name": "A"}})])
        body = importers._pixiv_json(sess, "https://www.pixiv.net/ajax/user/7")
        self.assertEqual(body, {"name": "A"})
        headers = sess.calls[0]["kwargs"].get("headers") or {}
        self.assertNotIn("Cookie", headers)

    def test_pixiv_json_errors_unchanged(self):
        sess = _FakeSession([_FakeResponse(status=404)])
        with self.assertRaises(importers.ImportFailure) as cm:
            importers._pixiv_json(sess, "https://www.pixiv.net/ajax/user/404")
        self.assertEqual(cm.exception.code, "not_found")
        self.assertEqual(cm.exception.status, 404)
        sess = _FakeSession([_FakeResponse(status=403)])
        with self.assertRaises(importers.ImportFailure) as cm:
            importers._pixiv_json(sess, "https://www.pixiv.net/ajax/user/7")
        self.assertEqual(cm.exception.code, "fetch_failed")
        self.assertEqual(cm.exception.status, 422)

    def test_fetch_pixiv_work_injects_cookie_and_extra_headers(self):
        crawler_auth.save({"pixiv": "PHPSESSID=work-cookie; id=8"})
        payload = {"error": False, "body": {"illustId": "123", "xRestrict": 1, "title": "R-18"}}
        sess = _FakeSession([_FakeResponse(payload=payload)])
        body = importers._fetch_pixiv_work(
            sess, "123", timeout=(3, 4), headers={"Referer": "https://www.pixiv.net/artworks/123"}
        )
        self.assertEqual(body, payload["body"])
        call = sess.calls[0]
        self.assertEqual(call["url"], "https://www.pixiv.net/ajax/illust/123?lang=zh")
        self.assertEqual(call["kwargs"].get("timeout"), (3, 4))
        headers = call["kwargs"].get("headers") or {}
        self.assertEqual(headers.get("Cookie"), "PHPSESSID=work-cookie; id=8")
        self.assertEqual(headers.get("Referer"), "https://www.pixiv.net/artworks/123")

    def test_fetch_pixiv_work_without_cookie_still_sends_extra(self):
        sess = _FakeSession([_FakeResponse(payload={"error": False, "body": {"illustId": "123"}})])
        body = importers._fetch_pixiv_work(sess, "123", headers={"Referer": "https://www.pixiv.net/"})
        self.assertEqual(body, {"illustId": "123"})
        headers = sess.calls[0]["kwargs"].get("headers") or {}
        self.assertEqual(headers, {"Referer": "https://www.pixiv.net/"})
        self.assertNotIn("Cookie", headers)

    def test_fetch_pixiv_work_errors_return_none(self):
        for response in (
            _FakeResponse(status=403, payload={}),
            _FakeResponse(payload={"error": True, "message": "denied"}),
            _FakeResponse(payload={"error": False, "body": []}),
            _FakeResponse(payload={}, json_error=True),
        ):
            with self.subTest(status=response.status_code):
                sess = _FakeSession([response])
                self.assertIsNone(importers._fetch_pixiv_work(sess, "123"))

    def test_download_image_pixiv_injects_cookie_with_referer_and_custom_headers(self):
        crawler_auth.save({"pixiv": "PHPSESSID=img-cookie; id=5"})
        raw = _jpeg_bytes(3000)
        sess = _FakeSession([_FakeResponse(content=raw, headers={"Content-Type": "image/jpeg"})])
        ref = importers._download_image(
            sess,
            "https://i.pximg.net/img-original/img/2024/01/01/1_1.jpg",
            self.media / "imported" / "pixiv_123",
            "work_1",
            self.media,
            referer="https://www.pixiv.net/",
            headers={"X-Custom": "yes"},
        )
        self.assertEqual(ref, "images/imported/pixiv_123/work_1.jpg")
        self.assertEqual((self.media / "imported" / "pixiv_123" / "work_1.jpg").read_bytes(), raw)
        call = sess.calls[0]
        self.assertEqual(call["kwargs"].get("timeout"), (8, 30))
        self.assertIs(call["kwargs"].get("stream"), True)
        self.assertIs(call["kwargs"].get("allow_redirects"), True)
        headers = call["kwargs"].get("headers") or {}
        self.assertEqual(headers.get("Cookie"), "PHPSESSID=img-cookie; id=5")
        self.assertEqual(headers.get("Referer"), "https://www.pixiv.net/")
        self.assertEqual(headers.get("X-Custom"), "yes")
        self.assertEqual(headers.get("User-Agent"), importers.BASE_HEADERS["User-Agent"])
        self.assertTrue(str(headers.get("Accept") or "").startswith("image/"))

    def test_download_image_pixiv_host_without_referer_still_injects_cookie(self):
        crawler_auth.save({"pixiv": "PHPSESSID=host-cookie"})
        sess = _FakeSession([_FakeResponse(content=_jpeg_bytes(500), headers={"Content-Type": "image/jpeg"})])
        ref = importers._download_image(
            sess, "https://i.pximg.net/img-original/img/x.jpg", self.media / "imported" / "pixiv_1", "work_1", self.media
        )
        self.assertEqual(ref, "images/imported/pixiv_1/work_1.jpg")
        headers = sess.calls[0]["kwargs"].get("headers") or {}
        self.assertEqual(headers.get("Cookie"), "PHPSESSID=host-cookie")
        self.assertEqual(headers.get("Referer"), "https://i.pximg.net/")

    def test_download_image_other_sites_do_not_get_pixiv_cookie(self):
        crawler_auth.save({"pixiv": "PHPSESSID=must-not-leak"})
        sess = _FakeSession([_FakeResponse(content=_jpeg_bytes(500), headers={"Content-Type": "image/jpeg"})])
        ref = importers._download_image(
            sess,
            "https://cdn.example.com/art/abc.jpg",
            self.media / "imported" / "artstation_1",
            "work_1",
            self.media,
            headers={"User-Agent": "ArtStationUA"},
        )
        self.assertEqual(ref, "images/imported/artstation_1/work_1.jpg")
        headers = sess.calls[0]["kwargs"].get("headers") or {}
        self.assertNotIn("Cookie", headers)
        self.assertEqual(headers.get("Referer"), "https://cdn.example.com/")
        self.assertEqual(headers.get("User-Agent"), "ArtStationUA")

    def test_download_image_pixiv_without_cookie_has_no_cookie_header(self):
        sess = _FakeSession([_FakeResponse(content=_jpeg_bytes(500), headers={"Content-Type": "image/jpeg"})])
        importers._download_image(
            sess,
            "https://i.pximg.net/img-original/img/x.jpg",
            self.media / "imported" / "pixiv_1",
            "work_1",
            self.media,
            referer="https://www.pixiv.net/",
        )
        headers = sess.calls[0]["kwargs"].get("headers") or {}
        self.assertNotIn("Cookie", headers)
        self.assertEqual(headers.get("Referer"), "https://www.pixiv.net/")

    def test_twitter_original_helper_in_importers(self):
        f = importers._twitter_original_image_url
        self.assertEqual(f("https://pbs.twimg.com/media/a.jpg"), "https://pbs.twimg.com/media/a.jpg?name=orig")
        self.assertEqual(f("https://pbs.twimg.com/media/b.jpg?name=orig"), "https://pbs.twimg.com/media/b.jpg?name=orig")
        self.assertEqual(f("https://pbs.twimg.com/media/c.jpg?format=png&name=small"), "https://pbs.twimg.com/media/c.jpg?format=png&name=orig")
        self.assertEqual(f("https://pbs.twimg.com/media/d.jpg?format=jpg"), "https://pbs.twimg.com/media/d.jpg?format=jpg&name=orig")
        self.assertEqual(f("https://example.com/pic.jpg"), "https://example.com/pic.jpg")
        self.assertEqual(f(""), "")


class ImportersPixivFlowTests(AuthTempCase):
    """_fetch_pixiv / fetch_profile：原图选择 + safe_mode 过滤 + 参数透传（全 mock）。"""

    def _bodies(self):
        def full(wid):
            return {
                "original": "https://i.pximg.net/img-original/%s.jpg" % wid,
                "regular": "https://i.pximg.net/img-master/%s_master1200.jpg" % wid,
                "small": "https://i.pximg.net/c/540x540_70/%s.jpg" % wid,
                "thumb": "https://i.pximg.net/c/250x250_80_a2/%s.jpg" % wid,
            }

        def body(wid, x_restrict, title, desc="", tags=None, urls=None, bookmarks=0, likes=0):
            return {
                "illustId": wid,
                "id": wid,
                "xRestrict": x_restrict,
                "illustTitle": title,
                "description": desc,
                "tags": [{"tag": t} for t in (tags or ["イラスト"])],
                "urls": full(wid) if urls is None else urls,
                "userName": "Test Artist",
                "createDate": "2024-01-02T03:04:05+09:00",
                "likeCount": likes,
                "bookmarkCount": bookmarks,
                "pageCount": 1,
                "width": 1000,
                "height": 800,
            }

        return [
            body("101", 1, "R-18 原画", tags=["R-18", "original"], bookmarks=100, likes=5),
            body(
                "102", 0, "通常作品", tags=["イラスト"], bookmarks=50, likes=4,
                urls={
                    "regular": "https://i.pximg.net/img-master/102_master1200.jpg",
                    "small": "https://i.pximg.net/c/540x540_70/102.jpg",
                    "thumb": "https://i.pximg.net/c/250x250_80_a2/102.jpg",
                },
            ),
            body("103", 0, "nsfw sketch", tags=["nsfw"], bookmarks=200, likes=6),
            body("105", 0, "健全なイラスト", tags=["イラスト"], bookmarks=25, likes=30),
            body(
                "104", 2, "成人向け", desc="R-18 作品", tags=["ロリ"], bookmarks=10, likes=2,
                urls={
                    "original": "https://i.pximg.net/img-original/104.jpg?name=orig",
                    "regular": "https://i.pximg.net/img-master/104_master1200.jpg",
                    "small": "https://i.pximg.net/c/540x540_70/104.jpg",
                },
            ),
        ]

    def _run_flow(self, bodies, safe_mode, settings=None):
        """调用真实 _fetch_pixiv，只 mock 三个网络边界；返回 (raw, downloads, json_calls, work_calls)。"""
        if settings is not None:
            self.write_settings(settings)
        target = importers.parse_target("https://www.pixiv.net/users/123")
        by_id = {str(b["illustId"]): b for b in bodies}
        downloads = []
        json_calls = []
        work_calls = []

        def fake_json(session, url, timeout=(10, 25)):
            json_calls.append({"url": url, "timeout": timeout})
            if "profile/all" in url:
                return {"illusts": {wid: True for wid in by_id}, "manga": {}}
            return {"name": "Test Artist", "userId": "123", "imageBig": "", "image": ""}

        def fake_work(session, illust_id, timeout=(8, 22)):
            work_calls.append({"id": str(illust_id), "timeout": timeout})
            return by_id[str(illust_id)]

        def fake_download(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
            downloads.append(
                {
                    "url": url,
                    "dest_dir": str(dest_dir),
                    "base": base,
                    "media_dir": str(media_dir),
                    "referer": referer,
                    "headers": headers,
                    "timeout": timeout,
                }
            )
            return "images/imported/pixiv_123/%s.jpg" % base

        with mock.patch.object(importers, "_pixiv_json", side_effect=fake_json), \
                mock.patch.object(importers, "_fetch_pixiv_work", side_effect=fake_work), \
                mock.patch.object(importers, "_download_image", side_effect=fake_download):
            raw, info = importers._fetch_pixiv(
                target, self.media, timeout=(1, 2), safe_mode=safe_mode
            )
        return raw, info, downloads, json_calls, work_calls

    def _assert_original_flow(self, raw, info, downloads, json_calls, work_calls):
        # safe_mode=False：R18、敏感标题/标签全部保留，不受 safe_mode 过滤影响。
        works = {w["work_id"]: w for w in raw["representative_works"]}
        self.assertEqual(sorted(works.keys()), ["101", "102", "103", "104", "105"])
        self.assertEqual([w["work_id"] for w in raw["representative_works"]], ["103", "101", "102", "105", "104"])
        # original 优先；102 没有 original 时退回 regular（不是 small/thumb）。
        self.assertEqual(works["101"]["original_url"], "https://i.pximg.net/img-original/101.jpg")
        self.assertEqual(works["103"]["original_url"], "https://i.pximg.net/img-original/103.jpg")
        self.assertEqual(works["105"]["original_url"], "https://i.pximg.net/img-original/105.jpg")
        self.assertEqual(works["104"]["original_url"], "https://i.pximg.net/img-original/104.jpg?name=orig")
        self.assertEqual(works["102"]["original_url"], "https://i.pximg.net/img-master/102_master1200.jpg")
        self.assertNotIn("small", works["102"]["original_url"])
        self.assertNotIn("thumb", works["102"]["original_url"])
        # _download_image 收到的是原始（或 regular 回退）URL，并带 Pixiv Referer。
        urls_by_base = {d["base"]: d["url"] for d in downloads}
        self.assertEqual(
            [urls_by_base["work_%d" % i] for i in (1, 2, 3, 4, 5)],
            [
                "https://i.pximg.net/img-original/103.jpg",
                "https://i.pximg.net/img-original/101.jpg",
                "https://i.pximg.net/img-master/102_master1200.jpg",
                "https://i.pximg.net/img-original/105.jpg",
                "https://i.pximg.net/img-original/104.jpg?name=orig",
            ],
        )
        self.assertTrue(all(d["referer"] == "https://www.pixiv.net/" for d in downloads))
        self.assertTrue(all(d["dest_dir"].endswith("imported\\pixiv_123") or d["dest_dir"].endswith("imported/pixiv_123") for d in downloads))
        self.assertEqual(works["101"]["xRestrict"], 1)
        self.assertEqual(works["104"]["xRestrict"], 2)
        self.assertEqual(works["103"]["xRestrict"], 0)
        # 暗含 R18 的字段确实被保留（safe_mode=False），且 original 是下载目标
        self.assertIn("R-18", " ".join(works["101"]["tags"]))
        self.assertIn("nsfw", " ".join(works["103"]["tags"]).casefold())
        self.assertEqual(len(json_calls), 2)
        self.assertTrue(json_calls[0]["url"].startswith("https://www.pixiv.net/ajax/user/123?"))
        self.assertIn("profile/all", json_calls[1]["url"])
        self.assertEqual(len(work_calls), 5)
        self.assertEqual(info["platform"], "pixiv")
        self.assertEqual(info["works"], 5)
        self.assertEqual(raw["platform"], "pixiv")
        self.assertEqual(raw["avatar"], "")

    def test_safe_mode_false_downloads_original_including_r18_and_sensitive(self):
        bodies = self._bodies()
        raw, info, downloads, json_calls, work_calls = self._run_flow(bodies, safe_mode=False)
        self._assert_original_flow(raw, info, downloads, json_calls, work_calls)

    def test_safe_mode_true_keeps_only_safe_and_still_prefers_original(self):
        bodies = self._bodies()
        raw, info, downloads, json_calls, work_calls = self._run_flow(bodies, safe_mode=True)
        works = {w["work_id"]: w for w in raw["representative_works"]}
        self.assertEqual(sorted(works.keys()), ["102", "105"])
        self.assertEqual([w["work_id"] for w in raw["representative_works"]], ["102", "105"])
        urls = [d["url"] for d in downloads]
        self.assertEqual(
            urls,
            [
                "https://i.pximg.net/img-master/102_master1200.jpg",
                "https://i.pximg.net/img-original/105.jpg",
            ],
        )
        for excluded in ("101", "103", "104"):
            self.assertNotIn(excluded, works)
        self.assertTrue(all("i.pximg.net/img-original" in u or "img-master" in u for u in urls))
        self.assertEqual([b for b in works["105"]["original_url"].split("/") if b][-1], "105.jpg")
        self.assertTrue(all(d["referer"] == "https://www.pixiv.net/" for d in downloads))
        # 敏感标题/标签/R18 作品都没有触发下载
        self.assertNotIn("R-18", " ".join(t for w in works.values() for t in w["tags"]))
        self.assertNotIn("nsfw", " ".join(t for w in works.values() for t in w["tags"]).casefold())

    def test_resolve_safe_mode_reads_settings_file_and_explicit_wins(self):
        self.assertFalse(importers._resolve_safe_mode(None), "settings 缺失时默认 False")
        self.write_settings({"safe_mode": True})
        self.assertTrue(importers._resolve_safe_mode(None))
        self.assertFalse(importers._resolve_safe_mode(False), "显式 False 应优先于 settings=True")
        self.write_settings({"safe_mode": False})
        self.assertFalse(importers._resolve_safe_mode(None))
        self.assertTrue(importers._resolve_safe_mode(True), "显式 True 应优先于 settings=False")
        # 缺失键 / 非字典 / 损坏文件都按 False
        for bad in ({}, [], "false", "true", 1, "{bad", b"\xff\xfe"):
            with self.subTest(bad=repr(bad)):
                self.write_settings(bad)
                self.assertFalse(importers._resolve_safe_mode(None))

    def test_fetch_pixiv_safe_mode_none_uses_settings_file(self):
        bodies = self._bodies()
        # settings=True → 自动安全过滤
        raw, _info, downloads, _jc, _wc = self._run_flow(bodies, safe_mode=None, settings={"safe_mode": True})
        self.assertEqual(sorted(w["work_id"] for w in raw["representative_works"]), ["102", "105"])
        self.assertEqual(len(downloads), 2)
        # settings=False → 不过滤
        raw, _info, downloads, _jc, _wc = self._run_flow(bodies, safe_mode=None, settings={"safe_mode": False})
        self.assertEqual(sorted(w["work_id"] for w in raw["representative_works"]), ["101", "102", "103", "104", "105"])
        self.assertEqual(len(downloads), 5)

    def test_fetch_pixiv_explicit_safe_mode_overrides_settings(self):
        bodies = self._bodies()
        # 文件写 True，但显式 False → 仍抓 R18/敏感
        raw, _info, downloads, _jc, _wc = self._run_flow(bodies, safe_mode=False, settings={"safe_mode": True})
        self.assertEqual(len(downloads), 5)
        self.assertEqual(len(raw["representative_works"]), 5)
        # 文件写 False，但显式 True → 过滤
        raw, _info, downloads, _jc, _wc = self._run_flow(bodies, safe_mode=True, settings={"safe_mode": False})
        self.assertEqual(sorted(w["work_id"] for w in raw["representative_works"]), ["102", "105"])
        self.assertEqual(len(downloads), 2)

    def test_safe_mode_true_all_r18_raises_no_preview_and_no_download(self):
        bodies = [self._bodies()[0], self._bodies()[2], self._bodies()[4]]
        with self.assertRaises(importers.ImportFailure) as cm:
            self._run_flow(bodies, safe_mode=True)
        self.assertEqual(cm.exception.code, "no_preview")
        self.assertEqual(cm.exception.status, 422)
        self.assertIn("限制级", str(cm.exception))
        # media 目录内不应有图片文件落盘
        self.assertEqual([p for p in self.media.rglob("*") if p.is_file()], [])
        # safe_mode=False 时同一批仍可抓取（xRestrict 1/2 + nsfw）
        raw, _info, downloads, _jc, _wc = self._run_flow(bodies, safe_mode=False)
        self.assertEqual(len(downloads), 3)
        self.assertEqual(len(raw["representative_works"]), 3)

    def test_fetch_profile_forwards_safe_mode_and_timeout(self):
        target = importers.parse_target("https://www.pixiv.net/users/123")
        calls = []

        def fake_fetch(t, media_dir, timeout=(10, 25), safe_mode=None):
            calls.append({"target": t, "media_dir": media_dir, "timeout": timeout, "safe_mode": safe_mode})
            return {"name": "x"}, {"works": 0}

        with mock.patch.object(importers, "_fetch_pixiv", side_effect=fake_fetch):
            importers.fetch_profile(target, self.media, timeout=(3, 4), safe_mode=True)
            importers.fetch_profile(target, self.media, timeout=(3, 4), safe_mode=False)
            importers.fetch_profile(target, self.media, timeout=(3, 4))
            importers.fetch_profile(target, self.media)
            importers.fetch_profile(target, self.media, (5, 6), True)
        self.assertEqual([c["safe_mode"] for c in calls], [True, False, None, None, True])
        self.assertEqual([c["timeout"] for c in calls], [(3, 4), (3, 4), (3, 4), (10, 25), (5, 6)])
        self.assertTrue(all(c["target"] == target and c["media_dir"] == self.media for c in calls))
        # 旧式仅传 target/media_dir 的调用仍然兼容
        tw_target = {"platform": "twitter", "key": "artist", "artist_id": "twitter_artist", "profile_url": "https://x.com/artist"}
        with mock.patch.object(importers, "_fetch_twitter", return_value=({"platform": "twitter"}, {"works": 0})) as ft:
            raw, info = importers.fetch_profile(tw_target, self.media, timeout=(7, 8))
        self.assertEqual(raw, {"platform": "twitter"})
        ft.assert_called_once_with(tw_target, self.media, timeout=(7, 8))


# ---------------------------------------------------------------------------
# (e) following 从 ctx.settings / ctx.repo.settings 读取 safe_mode
# ---------------------------------------------------------------------------
class _SettingsStore:
    def __init__(self, data):
        self._data = data
        self.calls = 0

    def get(self):
        self.calls += 1
        return dict(self._data)


class _RaisingSettings:
    def get(self):
        raise RuntimeError("settings unreadable")


class FollowingSafeModeTests(AuthTempCase):
    def _ctx(self, settings=None, repo=None):
        ctx = types.SimpleNamespace(cfg=types.SimpleNamespace(media_dir=str(self.media)))
        if settings is not None:
            ctx.settings = settings
        else:
            ctx.settings = None
        if repo is not None:
            ctx.repo = repo
        else:
            ctx.repo = None
        return ctx

    def test_safe_mode_from_ctx_matrix(self):
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings={})))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings={"safe_mode": False})))
        self.assertTrue(following._safe_mode_from_ctx(self._ctx(settings={"safe_mode": True})))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings=None)))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings="not-a-mapping")))
        store = _SettingsStore({"safe_mode": True})
        self.assertTrue(following._safe_mode_from_ctx(self._ctx(settings=store)))
        self.assertEqual(store.calls, 1)
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings=_SettingsStore({}))))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings=_RaisingSettings())))
        # settings 缺失时回退 ctx.repo.settings
        repo_mapping = {"settings": {"safe_mode": True}}
        self.assertTrue(following._safe_mode_from_ctx(self._ctx(settings=None, repo=repo_mapping)))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings=None, repo={"settings": {"safe_mode": False}})))
        self.assertFalse(following._safe_mode_from_ctx(self._ctx(settings=None, repo={"settings": {}})))
        repo_obj = types.SimpleNamespace(settings={"safe_mode": True})
        self.assertTrue(following._safe_mode_from_ctx(self._ctx(settings=None, repo=repo_obj)))
        repo_store = types.SimpleNamespace(settings=_SettingsStore({"safe_mode": True}))
        self.assertTrue(following._safe_mode_from_ctx(self._ctx(settings=None, repo=repo_store)))
        self.assertFalse(
            following._safe_mode_from_ctx(self._ctx(settings=None, repo=types.SimpleNamespace(settings=None)))
        )
        # ctx.settings 存在时优先于 ctx.repo.settings
        self.assertFalse(
            following._safe_mode_from_ctx(
                self._ctx(settings={"safe_mode": False}, repo={"settings": {"safe_mode": True}})
            )
        )

    def _capture_crawler_call(self, settings=None, repo=None, platform="artstation"):
        ctx = self._ctx(settings=settings, repo=repo)
        captured = []

        def fake_crawl(client, targets, artist_id, media_dir, **kwargs):
            captured.append(
                {
                    "client": client,
                    "targets": targets,
                    "artist_id": artist_id,
                    "media_dir": media_dir,
                    "kwargs": kwargs,
                }
            )
            raise RuntimeError("stop-after-capture")

        if platform in ("artstation", "bilibili"):
            module = following.art_bili
            fn_name = "crawl_" + platform
        elif platform in ("mihuashi", "weibo"):
            module = following.mihua_weibo
            fn_name = "crawl_" + platform
        else:
            raise AssertionError(platform)
        profile_url = "https://example.com/profile/%s" % platform
        artist = {"id": "artist_42", "platform": platform, "profile_url": profile_url}
        entry = {"platform": platform, "profile_url": profile_url}
        with mock.patch.object(module, fn_name, side_effect=fake_crawl):
            with self.assertRaises(following.RefreshFailure) as cm:
                following._refresh_crawler(ctx, artist, entry)
        self.assertIn("stop-after-capture", str(cm.exception))
        self.assertEqual(len(captured), 1)
        call = captured[0]
        self.assertIsNone(call["client"])
        self.assertEqual(call["targets"], [profile_url])
        self.assertEqual(call["artist_id"], "artist_42")
        self.assertEqual(call["media_dir"], Path(self.media))
        self.assertEqual(call["kwargs"].get("limit"), 6)
        self.assertIsNone(call["kwargs"].get("reporter"))
        return call["kwargs"].get("safe_mode")

    def test_refresh_crawler_passes_safe_mode_false_not_hardcoded_true(self):
        # 回归：旧代码 safe_mode=True 写死；settings 为 False/缺失时必须传 False。
        self.assertIs(self._capture_crawler_call(settings={"safe_mode": False}), False)
        self.assertIs(self._capture_crawler_call(settings={}), False)
        self.assertIs(self._capture_crawler_call(settings=None, repo=None), False)

    def test_refresh_crawler_passes_safe_mode_true_and_store_values(self):
        self.assertIs(self._capture_crawler_call(settings={"safe_mode": True}), True)
        self.assertIs(self._capture_crawler_call(settings=_SettingsStore({"safe_mode": True})), True)
        self.assertIs(self._capture_crawler_call(settings=_SettingsStore({"safe_mode": False})), False)
        self.assertIs(
            self._capture_crawler_call(settings=None, repo={"settings": {"safe_mode": True}}), True
        )
        self.assertIs(
            self._capture_crawler_call(settings=None, repo=types.SimpleNamespace(settings=_SettingsStore({"safe_mode": False}))),
            False,
        )

    def test_refresh_crawler_passes_safe_mode_for_bilibili_and_weibo_too(self):
        for platform in ("bilibili", "weibo", "mihuashi"):
            with self.subTest(platform=platform):
                self.assertIs(self._capture_crawler_call(settings={"safe_mode": False}, platform=platform), False)
                self.assertIs(self._capture_crawler_call(settings={"safe_mode": True}, platform=platform), True)

    def _capture_importers_call(self, settings=None, repo=None):
        ctx = self._ctx(settings=settings, repo=repo)
        captured = []

        def fake_fetch(target, media_dir, **kwargs):
            captured.append({"target": target, "media_dir": media_dir, "kwargs": kwargs})
            raise RuntimeError("stop-import-after-capture")

        artist = {"id": "pixiv_123", "platform": "pixiv"}
        entry = {"platform": "pixiv", "profile_url": "https://www.pixiv.net/users/123"}
        with mock.patch.object(following.url_importers, "fetch_profile", side_effect=fake_fetch):
            with self.assertRaises(following.RefreshFailure) as cm:
                following._refresh_importers(ctx, artist, entry)
        self.assertIn("stop-import-after-capture", str(cm.exception))
        self.assertEqual(len(captured), 1)
        call = captured[0]
        self.assertEqual(call["target"]["platform"], "pixiv")
        self.assertEqual(call["target"]["key"], "123")
        self.assertEqual(call["media_dir"], Path(self.media))
        return call["kwargs"].get("safe_mode")

    def test_refresh_importers_forwards_ctx_safe_mode(self):
        self.assertIs(self._capture_importers_call(settings={"safe_mode": False}), False)
        self.assertIs(self._capture_importers_call(settings={"safe_mode": True}), True)
        self.assertIs(self._capture_importers_call(settings={}), False)
        self.assertIs(self._capture_importers_call(settings=_SettingsStore({"safe_mode": True})), True)
        self.assertIs(self._capture_importers_call(settings=None, repo={"settings": {"safe_mode": False}}), False)
        self.assertIs(self._capture_importers_call(settings=None, repo=None), False)


# ---------------------------------------------------------------------------
# (g) 其他站点原图选择最小断言
# ---------------------------------------------------------------------------
class OtherSitesTests(unittest.TestCase):
    def test_artstation_upgrade_thumbnail_size_directory_to_large(self):
        base = "https://cdna.artstation.com/p/assets/images/images/012/345/678/%s/artist-name-work.jpg?1768785436"
        for size in ("small_square", "smaller_square", "micro_square", "micro_square_image", "thumb", "thumbnail", "small", "medium"):
            with self.subTest(size=size):
                url = base % size
                self.assertEqual(
                    art_bili._artstation_upgrade_cover_url(url),
                    base % "large",
                )
        # 已经是 large / original：原样保留
        large = base % "large"
        orig = base % "original"
        self.assertEqual(art_bili._artstation_upgrade_cover_url(large), large)
        self.assertEqual(art_bili._artstation_upgrade_cover_url(orig), orig)
        # 非 ArtStation CDN 或非 /p/assets/ 路径：不改写
        self.assertEqual(
            art_bili._artstation_upgrade_cover_url("https://example.com/p/assets/images/images/1/small_square/a.jpg"),
            "https://example.com/p/assets/images/images/1/small_square/a.jpg",
        )
        self.assertEqual(
            art_bili._artstation_upgrade_cover_url("https://cdna.artstation.com/other/small/a.jpg"),
            "https://cdna.artstation.com/other/small/a.jpg",
        )
        # 保留 query / fragment
        self.assertEqual(
            art_bili._artstation_upgrade_cover_url("https://mir-s3-cdn-cf.artstation.com/p/assets/covers/images/095/515/171/thumb/a.jpg?x=1#f"),
            "https://mir-s3-cdn-cf.artstation.com/p/assets/covers/images/095/515/171/large/a.jpg?x=1#f",
        )
        self.assertEqual(art_bili._artstation_upgrade_cover_url("not a url"), "not a url")
        self.assertEqual(art_bili._artstation_upgrade_cover_url(""), "")

    def test_artstation_cover_url_prefers_large_fields_and_upgrades_thumbnails(self):
        f = art_bili._artstation_cover_url
        # 只有列表常见缩略图 → 升级到 large（同文件名）
        proj = {
            "cover": {
                "thumb_url": "https://cdna.artstation.com/p/assets/images/images/1/thumb/a.jpg",
                "small_square_url": "https://cdna.artstation.com/p/assets/images/images/1/small_square/a.jpg?9",
            }
        }
        self.assertEqual(
            f(proj),
            "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg?9",
            "应优先 small_square_url（非更小 thumb）并升级为 large",
        )
        # 显式大图字段优先，且 medium/small 也会升级为 large
        self.assertEqual(
            f({"cover": {"small_square_url": "https://cdna.artstation.com/p/assets/images/images/1/small_square/a.jpg", "large_image_url": "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg"}}),
            "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg",
        )
        self.assertEqual(
            f({"cover": {"medium_image_url": "https://cdna.artstation.com/p/assets/images/images/1/medium/a.jpg"}}),
            "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg",
        )
        self.assertEqual(
            f({"cover": {"original_url": "https://cdna.artstation.com/p/assets/images/images/1/original/a.jpg"}}),
            "https://cdna.artstation.com/p/assets/images/images/1/original/a.jpg",
            "显式 original/original_image_url 已是最大图，应保留",
        )
        # 协议相对地址补 https
        self.assertEqual(
            f({"cover": {"small_square_url": "//cdna.artstation.com/p/assets/images/images/1/small_square/a.jpg"}}),
            "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg",
        )
        # 只有 thumb_url / micro_square_image_url 时也升级
        self.assertEqual(
            f({"cover": {"thumb_url": "https://cdna.artstation.com/p/assets/images/images/1/thumb/a.jpg"}}),
            "https://cdna.artstation.com/p/assets/images/images/1/large/a.jpg",
        )
        self.assertEqual(f({"cover": None}), "")
        self.assertEqual(f({}), "")
        self.assertEqual(f({"cover": {"small_square_url": "javascript:alert(1)"}}), "")

    def test_bilibili_pic_url_kept_as_original(self):
        item = {
            "modules": {
                "module_author": {"name": "UP主", "mid": 42, "pub_ts": 1700000000},
                "module_dynamic": {
                    "major": {
                        "opus": {
                            "pics": [
                                {"url": "//i0.hdslb.com/bfs/article/abc123.jpg", "width": 1200, "height": 1600},
                                {"url": "https://i0.hdslb.com/bfs/article/def456.png", "width": 800, "height": 600},
                            ],
                            "title": "测试图文",
                            "summary": {"text": "summary"},
                        }
                    }
                },
            },
            "basic": {},
        }
        out = art_bili._bilibili_parse_detail(item, {"content": "fallback"}, "opus_1", "42")
        self.assertEqual(
            [p["url"] for p in out["pics"]],
            [
                "https://i0.hdslb.com/bfs/article/abc123.jpg",
                "https://i0.hdslb.com/bfs/article/def456.png",
            ],
            "Bilibili opus 的 pic.url 已是原图，不应改写为缩略图",
        )
        self.assertFalse(out["restricted"])

    def test_mihuashi_suffix_stripped_to_original(self):
        f = mihua_weibo._strip_mihuashi_suffix
        self.assertEqual(
            f("https://image.mihuashi.com/art/abc.png!artwork.square.webp"),
            "https://image.mihuashi.com/art/abc.png",
        )
        self.assertEqual(
            f("//image.mihuashi.com/art/abc.jpg!artwork.square"),
            "https://image.mihuashi.com/art/abc.jpg",
        )
        self.assertEqual(
            f("https://image.mihuashi.com/art/abc.jpg"),
            "https://image.mihuashi.com/art/abc.jpg",
        )

    def test_xhs_pick_image_url_prefers_explicit_original_fields(self):
        f = xhs_site._pick_image_url
        self.assertEqual(
            f(
                {
                    "urlDefault": "https://sns-img.xhscdn.com/default.jpg",
                    "urlPre": "https://sns-img.xhscdn.com/preview.jpg",
                    "urlOriginal": "//sns-img.xhscdn.com/original.jpg",
                    "infoList": [{"imageScene": "WB_DFT", "url": "https://sns-img.xhscdn.com/wb.jpg"}],
                }
            ),
            "https://sns-img.xhscdn.com/original.jpg",
        )
        self.assertEqual(
            f(
                {
                    "urlDefault": "https://sns-img.xhscdn.com/default.jpg",
                    "url_original": "https://sns-img.xhscdn.com/orig2.jpg",
                }
            ),
            "https://sns-img.xhscdn.com/orig2.jpg",
        )
        self.assertEqual(
            f({"originalUrl": "https://sns-img.xhscdn.com/orig3.jpg", "urlDefault": "https://sns-img.xhscdn.com/default.jpg"}),
            "https://sns-img.xhscdn.com/orig3.jpg",
        )
        # 无显式原始字段：保持默认展示质量 urlDefault > url > urlPre（不主动选预览）
        self.assertEqual(
            f(
                {
                    "urlDefault": "https://sns-img.xhscdn.com/default.jpg",
                    "url": "https://sns-img.xhscdn.com/url.jpg",
                    "urlPre": "https://sns-img.xhscdn.com/preview.jpg",
                }
            ),
            "https://sns-img.xhscdn.com/default.jpg",
        )
        self.assertEqual(
            f(
                {
                    "urlDefault": "",
                    "url": "https://sns-img.xhscdn.com/url.jpg",
                    "urlPre": "https://sns-img.xhscdn.com/preview.jpg",
                }
            ),
            "https://sns-img.xhscdn.com/url.jpg",
        )
        self.assertEqual(
            f({"urlPre": "https://sns-img.xhscdn.com/preview.jpg"}),
            "https://sns-img.xhscdn.com/preview.jpg",
        )
        # urlPre 缺失时 infoList 先 WB_DFT 再 WB_PRV，最后任意兜底
        self.assertEqual(
            f(
                {
                    "urlDefault": "",
                    "infoList": [
                        {"imageScene": "WB_PRV", "url": "https://sns-img.xhscdn.com/prv.jpg"},
                        {"imageScene": "WB_DFT", "url": "https://sns-img.xhscdn.com/dft.jpg"},
                    ],
                }
            ),
            "https://sns-img.xhscdn.com/dft.jpg",
        )
        self.assertEqual(
            f({"infoList": [{"imageScene": "OTHER", "url": "https://sns-img.xhscdn.com/other.jpg"}]}),
            "https://sns-img.xhscdn.com/other.jpg",
        )
        self.assertEqual(f({}), "")
        self.assertEqual(f({"urlOriginal": "javascript:alert(1)", "urlDefault": "https://sns-img.xhscdn.com/default.jpg"}), "https://sns-img.xhscdn.com/default.jpg")


if __name__ == "__main__":
    unittest.main(verbosity=2)
