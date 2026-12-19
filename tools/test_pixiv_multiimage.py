#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-29 Pixiv 多图帖抓全回归测试（纯本地 mock HTTP，不访问外网、不写真实 data）。

覆盖：
* 页码改写：original/regular/... 的 ``_p0`` → ``_p1``/``_p2``，保留扩展名/查询串；
* ``_pixiv_detail``：多图生成逐页候选（key/work_id 唯一、media_index 1 基、page_count
  为总页数）、original 优先、original 缺失时逐页回退、R18 safe_mode 过滤；
* ``_crawl_pixiv_source``：本地 HTTP 抓取 profile → detail → 多页 original 下载，
  多图全部落盘、按页顺序、标题/作者/链接/元数据保留、Cookie/Referer 注入；
* 单页失败隔离：中间页 404 仅丢该页，其它页保留且错误计入返回值；
* 多帖/跨来源组/跨 target 按插画 ID 去重，不重复请求详情、不重复下载；
* 单图旧约定兼容：单页仍是 ``pixiv_<id>``、work_id 为数字 ID，旧文件复用；
* ``crawl_artist``：works JSON 持久化、sources.count/errors/partial、清理孤立旧文件、
  safe_mode=True/False 端到端切换。

运行：
    python -X utf8 tools/test_pixiv_multiimage.py
    python -X utf8 tools/test_pixiv_multiimage.py -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
for _p in (str(APP_DIR),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import crawler  # noqa: E402
import crawler_auth  # noqa: E402

REAL_AUTH_FILE = ROOT / "data" / "crawler_auth.json"


def _snapshot(path: Path) -> tuple[bool, bytes]:
    try:
        return True, path.read_bytes()
    except OSError:
        return False, b""


_REAL_AUTH_BEFORE = _snapshot(REAL_AUTH_FILE)
_DEFAULT_AUTH_FILE = crawler_auth.AUTH_FILE


def tearDownModule():  # noqa: N802 - unittest hook
    if _snapshot(REAL_AUTH_FILE) != _REAL_AUTH_BEFORE:
        crawler_auth.AUTH_FILE = _DEFAULT_AUTH_FILE
        raise AssertionError("Pixiv 多图测试改写了真实 data/crawler_auth.json")


# ---------------------------------------------------------------------------
# 通用 helper：Pixiv 图片/详情数据
# ---------------------------------------------------------------------------
def _image_bytes(marker: str, size: int = 6000) -> bytes:
    """大小超过 crawler 5KB 下限、带 JPEG 魔数的伪图片，内容按页/帖区分。"""
    head = b"\xff\xd8\xff\xe0" + marker.encode("ascii")
    if len(head) > size:
        raise ValueError("marker 过长")
    return head + b"\x00" * (size - len(head))


def _original_path(illust_id: str, page: int) -> str:
    return "/img-original/img/2025/02/03/04/05/06/%s_p%d.jpg" % (illust_id, page)


def _regular_path(illust_id: str, page: int) -> str:
    return "/img-master/img/2025/02/03/04/05/06/%s_p%d_master1200.jpg" % (illust_id, page)


def _detail_body(
    base: str,
    illust_id: str,
    page_count: int = 1,
    include_original: bool = True,
    x_restrict: int = 0,
    title: str = "",
    description: str = "",
    tags: list[str] | None = None,
) -> dict:
    tag_names = tags if tags is not None else ["イラスト", "テスト"]
    urls: dict[str, str] = {}
    if include_original:
        urls["original"] = base + _original_path(illust_id, 0)
    urls["regular"] = base + _regular_path(illust_id, 0)
    urls["small"] = (
        base + "/c/540x540_70" + _regular_path(illust_id, 0)
    )
    urls["thumb"] = (
        base + "/c/250x250_80_a2/img-master/img/2025/02/03/04/05/06/%s_p0_square1200.jpg" % illust_id
    )
    urls["mini"] = (
        base + "/c/48x48/img-master/img/2025/02/03/04/05/06/%s_p0_square1200.jpg" % illust_id
    )
    return {
        "illustId": str(illust_id),
        "id": str(illust_id),
        "xRestrict": x_restrict,
        "illustTitle": title or ("Pixiv 多图测试 %s" % illust_id),
        "description": description,
        "tags": [{"tag": name} for name in tag_names],
        "urls": urls,
        "userName": "测试作者",
        "createDate": "2025-02-03T04:05:06+09:00",
        "likeCount": 12,
        "bookmarkCount": 34,
        "viewCount": 56,
        "width": 1200,
        "height": 1600,
        "pageCount": page_count,
        "userIllusts": {},
    }


# ---------------------------------------------------------------------------
# 本地 fake Pixiv HTTP 服务
# ---------------------------------------------------------------------------
class _PixivState:
    def __init__(self) -> None:
        self.records: list[dict] = []
        self.profiles: dict[str, list[str]] = {}
        self.manga_extra: dict[str, list[str]] = {}
        self.details: dict[str, dict] = {}
        self.missing_details: set[str] = set()
        self.images: dict[str, bytes] = {}
        self.fail_images: dict[str, int] = {}

    def register_illust(
        self,
        base: str,
        illust_id: str,
        page_count: int = 1,
        include_original: bool = True,
        x_restrict: int = 0,
        title: str = "",
        description: str = "",
        tags: list[str] | None = None,
    ) -> dict:
        detail = _detail_body(
            base,
            illust_id,
            page_count=page_count,
            include_original=include_original,
            x_restrict=x_restrict,
            title=title,
            description=description,
            tags=tags,
        )
        self.details[str(illust_id)] = detail
        for page in range(page_count):
            if include_original:
                path = _original_path(str(illust_id), page)
            else:
                path = _regular_path(str(illust_id), page)
            self.images[path] = _image_bytes("IMG:%s:p%d" % (illust_id, page))
        return detail

    def records_matching(self, prefix: str) -> list[dict]:
        return [rec for rec in self.records if rec["path"].startswith(prefix)]


class _PixivHandler(BaseHTTPRequestHandler):
    server_version = "PixivMock/1.0"
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):  # noqa: A003 - 静默测试日志
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, data, "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 约定
        state: _PixivState = self.server.state  # type: ignore[attr-defined]
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        state.records.append(
            {
                "path": path,
                "raw": self.path,
                "query": parsed.query,
                "headers": {key: value for key, value in self.headers.items()},
            }
        )

        profile_match = None
        parts = path.strip("/").split("/")
        if len(parts) == 5 and parts[:2] == ["ajax", "user"] and parts[3:] == ["profile", "all"]:
            profile_match = parts[2]
        if profile_match is not None:
            illusts = state.profiles.get(profile_match, [])
            manga = state.manga_extra.get(profile_match, [])
            body = {
                "illusts": {str(iid): {"id": str(iid)} for iid in illusts},
                "manga": {str(iid): {"id": str(iid)} for iid in manga},
            }
            self._json(200, {"error": False, "body": body})
            return

        if len(parts) == 3 and parts[:2] == ["ajax", "illust"]:
            illust_id = parts[2]
            if illust_id in state.missing_details or illust_id not in state.details:
                self._json(404, {"error": True, "message": "作品不存在"})
                return
            self._json(200, {"error": False, "body": state.details[illust_id]})
            return

        if path in state.fail_images:
            status = int(state.fail_images[path])
            self._send(status, b"mock failure", "text/plain; charset=utf-8")
            return

        if path in state.images:
            data = state.images[path]
            self._send(200, data, "image/jpeg")
            return

        self._send(404, b"not found", "text/plain; charset=utf-8")


class _PixivMockServer:
    def __init__(self, state: _PixivState) -> None:
        self.state = state
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.base = ""

    def __enter__(self) -> "_PixivMockServer":
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _PixivHandler)
        self.httpd.daemon_threads = True
        self.httpd.state = self.state  # type: ignore[attr-defined]
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            if self.httpd is not None:
                self.httpd.shutdown()
                self.httpd.server_close()
        finally:
            if self.thread is not None:
                self.thread.join(timeout=5)
        return False


def _hdr(record: dict, name: str):
    for key, value in (record.get("headers") or {}).items():
        if key.lower() == name.lower():
            return value
    return None


# ---------------------------------------------------------------------------
# 1) 纯函数：i_p0 → i_pX / original 优先
# ---------------------------------------------------------------------------
class PixivPageUrlTests(unittest.TestCase):
    def test_page_url_rewrites_p0_token_variants(self):
        original = "https://i.pximg.net/img-original/img/2025/02/03/04/05/06/123_p0.jpg"
        self.assertEqual(crawler._pixiv_page_url(original, 0), original)
        self.assertEqual(
            crawler._pixiv_page_url(original, 1),
            "https://i.pximg.net/img-original/img/2025/02/03/04/05/06/123_p1.jpg",
        )
        self.assertEqual(
            crawler._pixiv_page_url(original, 2),
            "https://i.pximg.net/img-original/img/2025/02/03/04/05/06/123_p2.jpg",
        )
        master = "https://i.pximg.net/img-master/img/2025/02/03/04/05/06/123_p0_master1200.jpg"
        self.assertEqual(
            crawler._pixiv_page_url(master, 3),
            "https://i.pximg.net/img-master/img/2025/02/03/04/05/06/123_p3_master1200.jpg",
        )
        square = "https://i.pximg.net/c/250x250_80_a2/img-master/img/2025/02/03/04/05/06/123_p0_square1200.jpg"
        self.assertEqual(
            crawler._pixiv_page_url(square, 1),
            "https://i.pximg.net/c/250x250_80_a2/img-master/img/2025/02/03/04/05/06/123_p1_square1200.jpg",
        )
        png_query = "https://i.pximg.net/img-original/img/2025/02/03/04/05/06/123_p0.png?foo=1"
        self.assertEqual(
            crawler._pixiv_page_url(png_query, 4),
            "https://i.pximg.net/img-original/img/2025/02/03/04/05/06/123_p4.png?foo=1",
        )
        upper = "https://i.pximg.net/img-original/123_P0.JPG"
        self.assertEqual(crawler._pixiv_page_url(upper, 1), "https://i.pximg.net/img-original/123_P1.JPG")

    def test_page_url_without_token_is_not_misconstructed(self):
        url = "https://i.pximg.net/img-original/12345.jpg"
        self.assertEqual(crawler._pixiv_page_url(url, 0), url)
        self.assertEqual(crawler._pixiv_page_url(url, 1), "")
        self.assertEqual(crawler._pixiv_page_url("", 2), "")

    def test_variant_urls_prefer_original_per_page(self):
        base = "https://i.pximg.net"
        urls = {
            "mini": base + "/mini_p0.jpg",
            "thumb": base + "/thumb_p0.jpg",
            "small": base + "/small_p0.jpg",
            "regular": base + "/img-master/123_p0_master1200.jpg",
            "original": base + "/img-original/123_p0.png?x=1",
        }
        selected, original = crawler._pixiv_page_variant_urls(urls, 0)
        self.assertEqual(selected, base + "/img-original/123_p0.png?x=1")
        self.assertEqual(original, selected)
        selected, original = crawler._pixiv_page_variant_urls(urls, 2)
        self.assertEqual(selected, base + "/img-original/123_p2.png?x=1")
        self.assertEqual(original, selected)

    def test_variant_urls_fallback_derives_regular_pages(self):
        base = "https://i.pximg.net"
        urls = {
            "mini": base + "/img-master/123_p0_square1200.jpg",
            "thumb": base + "/c/250x250/img-master/123_p0_square1200.jpg",
            "small": base + "/c/540x540/img-master/123_p0_master1200.jpg",
            "regular": base + "/img-master/123_p0_master1200.jpg",
        }
        selected, original = crawler._pixiv_page_variant_urls(urls, 1)
        self.assertEqual(selected, base + "/img-master/123_p1_master1200.jpg")
        self.assertEqual(original, selected)  # 没有 original 时 original_url 退回所选页
        # 原始档位存在但无法改页码（无 _p0 标记）时，逐页回退到 regular
        mixed = {
            "original": base + "/generic-original.jpg",
            "regular": base + "/img-master/123_p0_master1200.jpg",
        }
        selected, original = crawler._pixiv_page_variant_urls(mixed, 1)
        self.assertEqual(selected, base + "/img-master/123_p1_master1200.jpg")
        self.assertEqual(original, selected)


# ---------------------------------------------------------------------------
# 2) _pixiv_detail（mock _get_json）：多页候选、兼容单页、safe_mode
# ---------------------------------------------------------------------------
class PixivDetailMultiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pixiv-multi-detail-")
        self.tmp = Path(self._tmp.name)
        self._orig_auth = crawler_auth.AUTH_FILE
        crawler_auth.AUTH_FILE = self.tmp / "data" / "crawler_auth.json"
        self.base = "https://www.pixiv.example"

    def tearDown(self):
        try:
            (self.tmp / "data" / "crawler_auth.json").unlink()
        except OSError:
            pass
        crawler_auth.AUTH_FILE = self._orig_auth
        self._tmp.cleanup()

    def _detail(self, illust_id="100", safe_mode=False, **kwargs):
        body = _detail_body(self.base, illust_id, **kwargs)
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
            return crawler._pixiv_detail(object(), str(illust_id), safe_mode), body

    def test_multi_page_detail_builds_unique_metadata_for_every_page(self):
        crawler_auth.save({"pixiv": "PHPSESSID=multi-cookie; id=7"})
        cand, body = self._detail("100", page_count=3, title="三页测试")
        self.assertIsInstance(cand, dict)
        self.assertEqual(cand["key"], "pixiv_100_p0")
        self.assertEqual(cand["work_id"], "100_p0")
        self.assertEqual(cand["media_index"], 1)
        self.assertEqual(cand["page_count"], 3)
        self.assertEqual(cand["_image_url"], body["urls"]["original"])
        self.assertEqual(cand["original_url"], body["urls"]["original"])
        self.assertEqual(cand["title"], "三页测试")
        self.assertEqual(cand["author"], "测试作者")
        self.assertEqual(cand["url"], crawler._PIXIV_BASE + "/artworks/100")
        self.assertEqual(cand["tags"], ["イラスト", "テスト"])
        self.assertEqual(cand["rating"], "safe")
        self.assertEqual(cand["likes"], 12)
        self.assertEqual(cand["bookmarks"], 34)
        self.assertEqual(cand["views"], 56)
        self.assertEqual(cand["width"], 1200)
        self.assertEqual(cand["height"], 1600)
        self.assertEqual(cand["created_at"], "2025-02-02 19:05:06")
        self.assertEqual(cand["_download_headers"]["User-Agent"], crawler._UA)
        self.assertEqual(cand["_download_headers"]["Referer"], crawler._PIXIV_BASE + "/")
        self.assertIn("Accept", cand["_download_headers"])

        pages = cand["_page_candidates"]
        self.assertEqual(len(pages), 3)
        base_path = _original_path("100", 0)[: -len("100_p0.jpg")]
        expected_keys = ["pixiv_100_p0", "pixiv_100_p1", "pixiv_100_p2"]
        expected_urls = [self.base + base_path + "100_p%d.jpg" % page for page in range(3)]
        for index, page in enumerate(pages):
            self.assertEqual(page["key"], expected_keys[index])
            self.assertEqual(page["work_id"], "100_p%d" % index)
            self.assertEqual(page["media_index"], index + 1)
            self.assertEqual(page["page_count"], 3)
            self.assertEqual(page["_image_url"], expected_urls[index])
            self.assertEqual(page["original_url"], expected_urls[index])
            self.assertEqual(page["title"], "三页测试")
            self.assertEqual(page["url"], crawler._PIXIV_BASE + "/artworks/100")
            self.assertEqual(page["tags"], ["イラスト", "テスト"])
            self.assertEqual(page["_download_headers"]["Referer"], crawler._PIXIV_BASE + "/")
        self.assertEqual(len({p["key"] for p in pages}), 3)
        self.assertEqual(len({p["work_id"] for p in pages}), 3)
        self.assertEqual(len({p["_image_url"] for p in pages}), 3)

        # _public_work 去掉内部字段；每个 work 只保留自己的 original_url/image
        public = crawler._public_work(cand, "images/crawler/a/pixiv_100_p0.jpg")
        self.assertFalse([k for k in public if k.startswith("_")])
        self.assertEqual(public["original_url"], expected_urls[0])
        self.assertEqual(public["page_count"], 3)
        self.assertEqual(public["media_index"], 1)
        # 私有字段只挂在返回的首页 dict 上，逐页候选自身不应递归携带
        self.assertNotIn("_page_candidates", pages[0])

    def test_single_page_keeps_legacy_key_work_id_and_shape(self):
        cand, body = self._detail("200", page_count=1)
        self.assertEqual(cand["key"], "pixiv_200")
        self.assertEqual(cand["work_id"], "200")
        self.assertEqual(cand["source"], "pixiv")
        self.assertEqual(cand["page_count"], 1)
        self.assertEqual(cand["_image_url"], body["urls"]["original"])
        self.assertEqual(cand["original_url"], body["urls"]["original"])
        self.assertNotIn("_page_candidates", cand)
        self.assertNotIn("media_index", cand)
        public = crawler._public_work(cand, "images/crawler/a/pixiv_200.jpg")
        self.assertEqual(public["key"], "pixiv_200")
        self.assertEqual(public["work_id"], "200")
        self.assertFalse([k for k in public if k.startswith("_")])

    def test_single_page_defaults_when_page_count_missing(self):
        body = _detail_body(self.base, "201", page_count=1)
        body.pop("pageCount")
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
            cand = crawler._pixiv_detail(object(), "201", False)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["key"], "pixiv_201")
        self.assertEqual(cand["page_count"], 1)
        self.assertEqual(len(cand.get("_page_candidates") or []), 0)

    def test_page_count_is_clamped_for_abnormal_payload(self):
        body = _detail_body(self.base, "202", page_count=9999)
        with mock.patch.object(crawler, "_get_json", return_value={"error": False, "body": body}):
            cand = crawler._pixiv_detail(object(), "202", False)
        self.assertIsNotNone(cand)
        self.assertEqual(cand["page_count"], crawler._PIXIV_MAX_PAGES)
        pages = cand["_page_candidates"]
        self.assertEqual(len(pages), crawler._PIXIV_MAX_PAGES)
        self.assertEqual(pages[-1]["key"], "pixiv_202_p%d" % (crawler._PIXIV_MAX_PAGES - 1))

    def test_multi_page_fallback_without_original_uses_regular_per_page(self):
        cand, body = self._detail("300", page_count=2, include_original=False)
        self.assertNotIn("original", body["urls"])
        self.assertEqual(cand["page_count"], 2)
        self.assertEqual(cand["media_index"], 1)
        pages = cand["_page_candidates"]
        self.assertEqual(len(pages), 2)
        expected = [
            self.base + _regular_path("300", 0),
            self.base + _regular_path("300", 1),
        ]
        for index, page in enumerate(pages):
            self.assertEqual(page["_image_url"], expected[index])
            self.assertEqual(page["original_url"], expected[index])

    def test_safe_mode_true_filters_r18_multi_page_post(self):
        cand, _ = self._detail(
            "400",
            safe_mode=True,
            page_count=3,
            x_restrict=2,
            title="健全タイトル",
            description="",
            tags=["イラスト"],
        )
        self.assertIsNone(cand)
        # 全年龄多图作品在 safe_mode=True 下仍应返回全部页
        cand, _ = self._detail("401", safe_mode=True, page_count=2, title="健全な作品", tags=["イラスト"])
        self.assertIsNotNone(cand)
        self.assertEqual(cand["page_count"], 2)
        self.assertEqual(len(cand["_page_candidates"]), 2)

    def test_safe_mode_false_keeps_r18_pages_and_rating(self):
        for restrict, expected_rating in ((1, "sensitive"), (2, "explicit")):
            with self.subTest(restrict=restrict):
                cand, body = self._detail(
                    "500",
                    safe_mode=False,
                    page_count=3,
                    x_restrict=restrict,
                    title="R-18 テスト",
                    tags=["R-18"],
                )
                self.assertIsNotNone(cand)
                self.assertEqual(cand["rating"], expected_rating)
                self.assertEqual(cand["page_count"], 3)
                self.assertEqual(len(cand["_page_candidates"]), 3)
                for index, page in enumerate(cand["_page_candidates"]):
                    self.assertEqual(page["_image_url"], self.base + _original_path("500", index))
                    self.assertEqual(page["original_url"], self.base + _original_path("500", index))
                    self.assertEqual(page["rating"], expected_rating)


# ---------------------------------------------------------------------------
# 3) 本地 HTTP 端到端：_crawl_pixiv_source / crawl_artist
# ---------------------------------------------------------------------------
class _PixivHttpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pixiv-multi-http-")
        self.tmp = Path(self._tmp.name)
        self._orig_auth = crawler_auth.AUTH_FILE
        self.auth_file = self.tmp / "data" / "crawler_auth.json"
        crawler_auth.AUTH_FILE = self.auth_file
        self.state = _PixivState()
        self.server = _PixivMockServer(self.state)
        self.server.__enter__()
        self.base = self.server.base
        self._base_patch = mock.patch.object(crawler, "_PIXIV_BASE", self.base)
        self._base_patch.start()
        self.client = crawler._HttpClient(proxies={}, timeout=(3, 8))

    def tearDown(self):
        self._base_patch.stop()
        try:
            self.auth_file.unlink()
        except OSError:
            pass
        crawler_auth.AUTH_FILE = self._orig_auth
        try:
            self.server.__exit__(None, None, None)
        finally:
            self._tmp.cleanup()

    def _reporter(self):
        return crawler._Reporter(None)

    def _crawl_source(self, targets, artist_id, limit=12, safe_mode=False, media_dir=None):
        media = Path(media_dir) if media_dir else self.tmp / "media"
        return crawler._crawl_pixiv_source(
            self.client,
            list(targets),
            artist_id,
            media,
            safe_mode,
            limit,
            self._reporter(),
        )

    def _crawl_artist(self, artist_id, targets, max_works=6, safe_mode=False, data_dir=None):
        data_root = Path(data_dir) if data_dir else self.tmp / "data"
        media_root = data_root / "images"
        with mock.patch.object(crawler, "_HttpClient", return_value=self.client):
            result = crawler.crawl_artist(
                artist_id,
                {"pixiv": list(targets)},
                safe_mode=safe_mode,
                data_dir=data_root,
                media_dir=media_root,
                progress=None,
                max_works=max_works,
                only_platform="pixiv",
            )
        return result, data_root, media_root


class PixivSourceIntegrationTests(_PixivHttpCase):
    def test_crawls_every_original_page_with_metadata_and_cookie(self):
        crawler_auth.save({"pixiv": "PHPSESSID=pixiv-multi; id=42"})
        # 100：三页；200：单页（已有旧文件，应复用）；300：两页；400 超出 limit 不应被请求。
        self.state.register_illust(self.base, "100", page_count=3, title="三页画")
        self.state.register_illust(self.base, "200", page_count=1, title="单页画")
        self.state.register_illust(self.base, "300", page_count=2, title="两页画")
        self.state.register_illust(self.base, "400", page_count=2, title="超出 limit")
        self.state.profiles["42"] = ["100", "200", "300", "400"]
        self.state.manga_extra["42"] = ["100", "300"]  # 重复 ID 必须去重

        media = self.tmp / "media"
        dest = media / "crawler" / "pixiv_fan"
        dest.mkdir(parents=True)
        old_single = _image_bytes("OLD-SINGLE-200")
        (dest / "pixiv_200.jpg").write_bytes(old_single)

        works, errors, note, partial = self._crawl_source(["42"], "pixiv_fan", limit=3)
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual(note, "")
        expected_keys = [
            "pixiv_100_p0", "pixiv_100_p1", "pixiv_100_p2",
            "pixiv_200",
            "pixiv_300_p0", "pixiv_300_p1",
        ]
        self.assertEqual([work["key"] for work in works], expected_keys)
        self.assertEqual(len({work["key"] for work in works}), len(works))
        self.assertEqual(len({work["work_id"] for work in works}), len(works))
        self.assertEqual(len({work["image"] for work in works}), len(works))

        by_key = {work["key"]: work for work in works}
        for key in ("pixiv_100_p0", "pixiv_100_p1", "pixiv_100_p2"):
            work = by_key[key]
            self.assertEqual(work["page_count"], 3)
            self.assertEqual(work["title"], "三页画")
            self.assertEqual(work["author"], "测试作者")
            self.assertEqual(work["url"], self.base + "/artworks/100")
            self.assertEqual(work["source"], "pixiv")
            self.assertEqual(work["rating"], "safe")
            self.assertEqual(work["tags"], ["イラスト", "テスト"])
            self.assertEqual(work["created_at"], "2025-02-02 19:05:06")
            self.assertEqual(work["width"], 1200)
            self.assertEqual(work["height"], 1600)
            self.assertFalse([k for k in work if k.startswith("_")])
            self.assertEqual(work["thumb"], work["image"])
        self.assertEqual(
            [by_key[key]["media_index"] for key in ("pixiv_100_p0", "pixiv_100_p1", "pixiv_100_p2")],
            [1, 2, 3],
        )
        self.assertEqual(
            [by_key[key]["work_id"] for key in ("pixiv_100_p0", "pixiv_100_p1", "pixiv_100_p2")],
            ["100_p0", "100_p1", "100_p2"],
        )
        # 单页作品保持旧 key/work_id，且不掺杂多图字段
        self.assertEqual(by_key["pixiv_200"]["work_id"], "200")
        self.assertEqual(by_key["pixiv_200"]["page_count"], 1)
        self.assertNotIn("media_index", by_key["pixiv_200"])
        # 两页作品
        self.assertEqual([by_key[k]["media_index"] for k in ("pixiv_300_p0", "pixiv_300_p1")], [1, 2])
        self.assertEqual(by_key["pixiv_300_p0"]["page_count"], 2)
        self.assertEqual(by_key["pixiv_300_p1"]["page_count"], 2)

        # 每个 work 的 original_url 指向对应页 original；下载文件真实存在且内容匹配
        expected_rel = {
            "pixiv_100_p0": "images/crawler/pixiv_fan/pixiv_100_p0.jpg",
            "pixiv_100_p1": "images/crawler/pixiv_fan/pixiv_100_p1.jpg",
            "pixiv_100_p2": "images/crawler/pixiv_fan/pixiv_100_p2.jpg",
            "pixiv_200": "images/crawler/pixiv_fan/pixiv_200.jpg",
            "pixiv_300_p0": "images/crawler/pixiv_fan/pixiv_300_p0.jpg",
            "pixiv_300_p1": "images/crawler/pixiv_fan/pixiv_300_p1.jpg",
        }
        for key, rel in expected_rel.items():
            self.assertEqual(by_key[key]["image"], rel)
            self.assertEqual(by_key[key]["thumb"], rel)
        for iid, page_count in (("100", 3), ("300", 2)):
            for page in range(page_count):
                work = by_key["pixiv_%s_p%d" % (iid, page)]
                self.assertEqual(work["original_url"], self.base + _original_path(iid, page))
                self.assertEqual(
                    (media / "crawler" / "pixiv_fan" / ("pixiv_%s_p%d.jpg" % (iid, page))).read_bytes(),
                    self.state.images[_original_path(iid, page)],
                )
        # 已有单页旧文件被复用，不重复下载，也不被清理
        self.assertEqual((dest / "pixiv_200.jpg").read_bytes(), old_single)
        self.assertEqual(by_key["pixiv_200"]["original_url"], self.base + _original_path("200", 0))
        image_records = [r for r in self.state.records if r["path"].startswith("/img-")]
        fetched_paths = [r["path"] for r in image_records]
        self.assertNotIn(_original_path("200", 0), fetched_paths)
        self.assertEqual(
            sorted(fetched_paths),
            sorted(
                [_original_path("100", p) for p in range(3)]
                + [_original_path("300", p) for p in range(2)]
            ),
        )
        # 全部走 original，没有回退到 regular/small/thumb，也没有请求超出 limit 的 400
        self.assertTrue(all("/img-original/" in path for path in fetched_paths))
        self.assertFalse([r for r in self.state.records if "/ajax/illust/400" in r["path"]])

        # 详情与 profile 请求：100/200/300 各一次，120? 重复组/重复目标不重复请求
        detail_records = [r for r in self.state.records if r["path"].startswith("/ajax/illust/")]
        self.assertEqual(
            sorted(r["path"] for r in detail_records),
            ["/ajax/illust/100", "/ajax/illust/200", "/ajax/illust/300"],
        )
        profile_records = [r for r in self.state.records if "/profile/all" in r["path"]]
        self.assertEqual(len(profile_records), 1)
        self.assertEqual(profile_records[0]["path"], "/ajax/user/42/profile/all")

        # Cookie + 原有 UA/Referer/Accept：JSON 接口和图片下载都注入
        for rec in detail_records + profile_records:
            self.assertEqual(_hdr(rec, "Cookie"), "PHPSESSID=pixiv-multi; id=42")
            self.assertEqual(_hdr(rec, "User-Agent"), crawler._UA)
            self.assertEqual(_hdr(rec, "Referer"), "https://www.pixiv.net/")
        for rec in image_records:
            self.assertEqual(_hdr(rec, "Cookie"), "PHPSESSID=pixiv-multi; id=42")
            self.assertEqual(_hdr(rec, "User-Agent"), crawler._UA)
            self.assertEqual(_hdr(rec, "Referer"), self.base + "/")

    def test_dedupes_illust_ids_across_groups_and_targets(self):
        self.state.register_illust(self.base, "600", page_count=2)
        self.state.register_illust(self.base, "700", page_count=1)
        self.state.profiles["d1"] = ["600"]
        self.state.manga_extra["d1"] = ["600"]
        self.state.profiles["d2"] = ["600", "700"]
        works, errors, note, partial = self._crawl_source(["d1", "d2"], "dedupe", limit=5)
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual(
            [work["key"] for work in works],
            ["pixiv_600_p0", "pixiv_600_p1", "pixiv_700"],
        )
        detail_100 = self.state.records_matching("/ajax/illust/600")
        self.assertEqual(len(detail_100), 1)
        self.assertEqual(len(self.state.records_matching("/ajax/illust/700")), 1)
        profiles = self.state.records_matching("/ajax/user/")
        self.assertEqual([r["path"] for r in profiles], ["/ajax/user/d1/profile/all", "/ajax/user/d2/profile/all"])
        image_records = self.state.records_matching("/img-")
        self.assertEqual(len(image_records), 3)
        self.assertEqual(len({work["image"] for work in works}), 3)

    def test_single_page_failure_isolated_real_profile(self):
        self.state.register_illust(self.base, "801", page_count=3, title="中间页失败")
        self.state.fail_images[_original_path("801", 1)] = 404
        self.state.profiles["fail"] = ["801"]
        media = self.tmp / "media"
        works, errors, note, partial = self._crawl_source(["fail"], "fail_fan", limit=3, media_dir=media)
        self.assertEqual([work["key"] for work in works], ["pixiv_801_p0", "pixiv_801_p2"])
        self.assertTrue(partial)
        self.assertEqual(note, "")
        self.assertEqual(len(errors), 1)
        self.assertIn("图片下载失败 1 件", errors[0])
        self.assertIn("pixiv_801_p1", errors[0])
        self.assertIn("HTTP 404", errors[0])
        self.assertEqual([work["media_index"] for work in works], [1, 3])
        for work in works:
            self.assertEqual(work["page_count"], 3)
        dest = media / "crawler" / "fail_fan"
        self.assertTrue((dest / "pixiv_801_p0.jpg").is_file())
        self.assertTrue((dest / "pixiv_801_p2.jpg").is_file())
        self.assertFalse((dest / "pixiv_801_p1.jpg").exists())
        self.assertFalse([p.name for p in dest.iterdir() if p.name.startswith(".dl-") or p.name.endswith(".part")])
        # p1 只请求一次且返回 404 后不重试（404 不在重试状态表）
        self.assertEqual(
            [r["path"] for r in self.state.records_matching("/img-original/")].count(_original_path("801", 1)),
            1,
        )
        self.assertEqual(len(self.state.records_matching("/img-original/")), 3)

    def test_first_page_failure_still_keeps_remaining_pages(self):
        self.state.register_illust(self.base, "802", page_count=3, title="首页失败")
        self.state.fail_images[_original_path("802", 0)] = 404
        self.state.profiles["firstfail"] = ["802"]
        media = self.tmp / "media"
        works, errors, note, partial = self._crawl_source(
            ["firstfail"], "firstfail_fan", limit=3, media_dir=media
        )
        self.assertEqual([work["key"] for work in works], ["pixiv_802_p1", "pixiv_802_p2"])
        self.assertEqual([work["media_index"] for work in works], [2, 3])
        self.assertEqual([work["page_count"] for work in works], [3, 3])
        self.assertTrue(partial)
        self.assertEqual(len(errors), 1)
        self.assertIn("pixiv_802_p0", errors[0])
        self.assertIn("HTTP 404", errors[0])
        dest = media / "crawler" / "firstfail_fan"
        self.assertFalse((dest / "pixiv_802_p0.jpg").exists())
        self.assertTrue((dest / "pixiv_802_p1.jpg").is_file())
        self.assertTrue((dest / "pixiv_802_p2.jpg").is_file())
        self.assertEqual(len(self.state.records_matching("/img-original/")), 3)
        for work in works:
            self.assertEqual(work["original_url"], self.base + _original_path("802", work["media_index"] - 1))

    def test_detail_failure_does_not_drop_other_posts_pages(self):
        self.state.profiles["bad"] = ["900", "901"]
        self.state.missing_details.add("900")
        self.state.register_illust(self.base, "901", page_count=2)
        media = self.tmp / "media"
        works, errors, note, partial = self._crawl_source(["bad"], "bad_fan", limit=3, media_dir=media)
        self.assertEqual([work["key"] for work in works], ["pixiv_901_p0", "pixiv_901_p1"])
        self.assertTrue(partial)
        self.assertEqual(len(errors), 1)
        self.assertIn("900", errors[0])
        self.assertIn("作品详情获取失败", errors[0])
        self.assertEqual(
            (media / "crawler" / "bad_fan" / "pixiv_901_p1.jpg").read_bytes(),
            self.state.images[_original_path("901", 1)],
        )

    def test_crawl_artist_persists_all_pages_errors_and_cleans_stale(self):
        self.state.profiles["777001"] = ["1001", "1002", "1003"]
        self.state.register_illust(self.base, "1001", page_count=3, title="三页作品")
        self.state.register_illust(self.base, "1002", page_count=2, title="两页作品")
        self.state.register_illust(self.base, "1003", page_count=1, title="旧单页作品")
        self.state.fail_images[_original_path("1001", 1)] = 404
        crawler_auth.save({"pixiv": "PHPSESSID=artist-cookie; id=art"})

        data_root = self.tmp / "data"
        media_root = data_root / "images"
        dest = media_root / "crawler" / "pixiv_artist"
        dest.mkdir(parents=True)
        old_single = _image_bytes("OLD-SINGLE-1003")
        (dest / "pixiv_1003.jpg").write_bytes(old_single)
        stale = dest / "stale_unreferenced.jpg"
        stale.write_bytes(_image_bytes("STALE"))

        result, _, _ = self._crawl_artist("pixiv_artist", ["777001"], max_works=3)

        works = result["works"]
        self.assertEqual(
            [work["key"] for work in works],
            [
                "pixiv_1001_p0", "pixiv_1001_p2",
                "pixiv_1002_p0", "pixiv_1002_p1",
                "pixiv_1003",
            ],
        )
        self.assertEqual(result["sources"]["pixiv"]["count"], 5)
        self.assertTrue(result["sources"]["pixiv"]["partial"])
        self.assertEqual(result["sources"]["pixiv"]["targets"], ["777001"])
        errors = result["sources"]["pixiv"]["errors"]
        self.assertEqual(len(errors), 1)
        self.assertIn("pixiv_1001_p1", errors[0])
        self.assertIn("HTTP 404", errors[0])
        self.assertTrue(result.get("errors"))
        self.assertTrue(any("pixiv_1001_p1" in err for err in result["errors"]))
        self.assertEqual(result["safe_mode"], False)

        # works JSON 持久化：每页一个独立 work，无内部字段；页面图片都落盘且未被清理
        saved = json.loads((data_root / "crawler" / "works" / "pixiv_artist.json").read_text(encoding="utf-8"))
        self.assertEqual([w["key"] for w in saved["works"]], [w["key"] for w in works])
        self.assertEqual(saved["sources"]["pixiv"]["count"], 5)
        self.assertEqual(saved["sources"]["pixiv"]["errors"], errors)
        for work in saved["works"]:
            self.assertFalse([k for k in work if k.startswith("_")])
            self.assertTrue((data_root / work["image"]).is_file(), work["image"])
            self.assertEqual(work["image"], work["thumb"])
            self.assertEqual(work["source"], "pixiv")
            self.assertEqual(work["author"], "测试作者")
            self.assertEqual(work["url"], self.base + "/artworks/%s" % work["work_id"].split("_")[0])
        by_key = {w["key"]: w for w in saved["works"]}
        self.assertEqual(by_key["pixiv_1001_p0"]["page_count"], 3)
        self.assertEqual(by_key["pixiv_1001_p2"]["page_count"], 3)
        self.assertEqual(by_key["pixiv_1001_p2"]["media_index"], 3)
        self.assertEqual(by_key["pixiv_1002_p1"]["media_index"], 2)
        self.assertEqual(by_key["pixiv_1003"]["page_count"], 1)
        self.assertNotIn("media_index", by_key["pixiv_1003"])
        self.assertEqual(
            (dest / "pixiv_1001_p2.jpg").read_bytes(),
            self.state.images[_original_path("1001", 2)],
        )
        self.assertEqual((dest / "pixiv_1002_p1.jpg").read_bytes(), self.state.images[_original_path("1002", 1)])
        # 旧单页文件被复用；孤立旧图被清理但所有被引用页文件保留
        self.assertEqual((dest / "pixiv_1003.jpg").read_bytes(), old_single)
        self.assertFalse(stale.exists())
        self.assertFalse((dest / "pixiv_1001_p1.jpg").exists())
        self.assertEqual(len(list(dest.glob("*.jpg"))), 5)
        self.assertNotIn(_original_path("1003", 0), [r["path"] for r in self.state.records_matching("/img-")])
        # Cookie 也已注入图片下载，Referer 按本地 base 保留
        image_records = [r for r in self.state.records_matching("/img-") if r["path"] == _original_path("1001", 2)]
        self.assertEqual(len(image_records), 1)
        self.assertEqual(_hdr(image_records[0], "Cookie"), "PHPSESSID=artist-cookie; id=art")
        self.assertEqual(_hdr(image_records[0], "Referer"), self.base + "/")

    def test_crawl_artist_safe_mode_switch_filters_or_keeps_r18_multi_post(self):
        self.state.profiles["777002"] = ["1101", "1102"]
        self.state.register_illust(
            self.base,
            "1101",
            page_count=3,
            x_restrict=2,
            title="R-18 多图",
            tags=["R-18", "nsfw"],
        )
        self.state.register_illust(self.base, "1102", page_count=1, title="全年龄单图", tags=["イラスト"])

        safe_result, safe_data, _ = self._crawl_artist(
            "safe_artist", ["777002"], max_works=4, safe_mode=True, data_dir=self.tmp / "data_safe"
        )
        self.assertEqual([w["key"] for w in safe_result["works"]], ["pixiv_1102"])
        self.assertFalse([w for w in safe_result["works"] if w["key"].startswith("pixiv_1101")])
        self.assertFalse([r for r in self.state.records if "1101_p" in r["path"]])
        self.assertEqual(safe_result["safe_mode"], True)
        self.assertEqual(safe_result["sources"]["pixiv"]["count"], 1)

        self.state.records.clear()
        unsafe_result, unsafe_data, _ = self._crawl_artist(
            "unsafe_artist", ["777002"], max_works=4, safe_mode=False, data_dir=self.tmp / "data_unsafe"
        )
        self.assertEqual(
            [w["key"] for w in unsafe_result["works"]],
            ["pixiv_1101_p0", "pixiv_1101_p1", "pixiv_1101_p2", "pixiv_1102"],
        )
        r18 = [w for w in unsafe_result["works"] if w["key"].startswith("pixiv_1101")]
        self.assertEqual(len(r18), 3)
        for work in r18:
            self.assertEqual(work["rating"], "explicit")
            self.assertEqual(work["page_count"], 3)
            self.assertTrue((unsafe_data / work["image"]).is_file())
        for page in range(3):
            self.assertTrue((unsafe_data / "images" / "crawler" / "unsafe_artist" / ("pixiv_1101_p%d.jpg" % page)).is_file())
            self.assertIn(_original_path("1101", page), [r["path"] for r in self.state.records_matching("/img-")])
        self.assertEqual(unsafe_result["sources"]["pixiv"]["count"], 4)
        self.assertFalse(unsafe_result["sources"]["pixiv"].get("partial", False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
