# -*- coding: utf-8 -*-
"""列表封面 cover_works 隔离测试（不触碰真实 data / 真实 8788）。

覆盖：
- build_cover_works：最新不同作品首页、多页去重、≤6、不足返回实际数量、无图跳过、
  单页/多页 work_id、image/thumb 回退与 norm_image_ref 规范化、不修改源数据；
- 隔离临时 data + 随机端口（--port 0）启动 app/server.py：
  GET /api/artists 列表每项附加 cover_works，顺序/字段/图片引用与源作品一致；
  GET /api/artists/<id> 详情不带 cover_works、crawler_works 保留全部作品并补相册标注（磁盘原文不变）；
  列表/详情不改写 curated / crawler works 磁盘字节；
  works 文件变化后缓存失效、损坏/缺失时安全返回 []。

运行： python -X utf8 tools/test_artist_cover.py -v
"""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
import server  # noqa: E402


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _http(port, method, path, body=None, timeout=10):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.getcode()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    parsed = None
    if raw:
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = raw.decode("utf-8", "replace")
    return status, parsed


class TempServer:
    """在隔离 data 副本上以随机端口启动真实 server.py（仅本测试使用）。"""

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
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
            except Exception:
                pass
            self.proc = None
        if self._logf is not None:
            try:
                self._logf.close()
            except Exception:
                pass
            self._logf = None


def _work(work_id, image_dir="images/crawler/artist_multi", **extra):
    raw_id = re.sub(r"_p\d+$", "", work_id)
    work = {
        "key": work_id,
        "work_id": work_id,
        "source": "pixiv",
        "title": "作品 " + work_id,
        "url": "https://www.pixiv.net/artworks/" + raw_id,
        "original_url": "https://i.pximg.net/original/" + work_id + ".png",
        "author": "多作品画师",
        "tags": ["插画"],
        "created_at": "2026-11-01 10:00:00",
        "rating": "all",
        "likes": 10,
        "bookmarks": 20,
        "replies": 1,
        "reposts": 2,
        "views": 300,
        "width": 1200,
        "height": 1600,
        "page_count": 1,
        "media_index": 0,
        "image": image_dir + "/" + work_id + ".png",
        "thumb": image_dir + "/" + work_id + "_thumb.png",
    }
    work.update(extra)
    return work


def _multi_works():
    """按时间降序：8 个不同作品，其中 9001/9003/9004 为多页（同作品多页连续）。"""
    return [
        _work("9001_p0", title="最新作品9001", page_count=3, media_index=0, likes=901),
        _work("9001_p1", title="最新作品9001", page_count=3, media_index=1),
        _work("9001_p2", title="最新作品9001", page_count=3, media_index=2),
        _work("9002", title="单页作品9002", page_count=1, likes=902),
        _work("9003_p0", page_count=2, media_index=0),
        _work("9003_p1", page_count=2, media_index=1),
        _work("9004_p0", page_count=2, media_index=0),
        _work("9004_p1", page_count=2, media_index=1),
        _work("9005"),
        _work("9006"),
        _work("9007"),
        _work("9008"),
    ]


def _single_works():
    return [
        _work("500_p0", image_dir="images/crawler/artist_single", page_count=2, media_index=0, title="单作品首页"),
        _work("500_p1", image_dir="images/crawler/artist_single", page_count=2, media_index=1, title="单作品次页"),
    ]


EXPECTED_MULTI_IMAGES = [
    "images/crawler/artist_multi/9001_p0.png",
    "images/crawler/artist_multi/9002.png",
    "images/crawler/artist_multi/9003_p0.png",
    "images/crawler/artist_multi/9004_p0.png",
    "images/crawler/artist_multi/9005.png",
    "images/crawler/artist_multi/9006.png",
]
EXPECTED_MULTI_IDS = ["9001", "9002", "9003", "9004", "9005", "9006"]


class CoverWorksHelperTests(unittest.TestCase):
    """直接调用纯函数 build_cover_works，不写任何文件。"""

    def test_order_dedupe_limit_and_display_order(self):
        works = _multi_works() + [
            # 即使同作品页再次出现（乱序/重复），也仍按首次出现顺序去重。
            _work("9001_p1", title="重复页", page_count=3, media_index=1),
            _work("9002", title="重复单页"),
        ]
        before = copy.deepcopy(works)
        covers = server.build_cover_works(works)
        self.assertEqual(works, before, "build_cover_works 不得修改输入源数据")
        self.assertEqual(len(covers), 6)
        self.assertEqual([item["image"] for item in covers], EXPECTED_MULTI_IMAGES)
        self.assertEqual([item["id"] for item in covers], EXPECTED_MULTI_IDS)
        self.assertEqual([item["work_id"] for item in covers], EXPECTED_MULTI_IDS)
        self.assertEqual(covers[0]["title"], "最新作品9001")
        self.assertEqual(covers[1]["title"], "单页作品9002")
        # 每项都是完整作品摘要，字段与 representative_works 风格一致，前端可直接渲染 3×2。
        for item in covers:
            self.assertIsInstance(item, dict)
            self.assertTrue(item["image"].startswith("images/crawler/artist_multi/"))
            self.assertNotIn("_p1.png", item["image"])
            for key in ("image", "thumb", "title", "likes", "bookmarks", "url", "page_url",
                        "original_url", "source", "author", "create_date", "id", "work_id"):
                self.assertIn(key, item)
        # 第一项保留首页自身字段；同作品第二页/第三页从未入选。
        self.assertEqual(covers[0]["likes"], 901)
        self.assertEqual(covers[0]["thumb"], "images/crawler/artist_multi/9001_p0_thumb.png")
        self.assertEqual(covers[0]["url"], "https://www.pixiv.net/artworks/9001")
        self.assertEqual(covers[0]["page_url"], covers[0]["url"])
        self.assertEqual(covers[0]["original_url"], "https://i.pximg.net/original/9001_p0.png")
        self.assertEqual(covers[0]["create_date"], "2026-11-01 10:00:00")
        self.assertEqual(covers[0]["source"], "pixiv")
        # 返回项深拷贝：修改结果不影响源数据。
        covers[0]["title"] = "被修改"
        covers[0]["tags"].append("新标签")
        self.assertEqual(works, before)

    def test_fewer_than_six_returns_actual_count(self):
        single = _single_works()
        covers = server.build_cover_works(single)
        self.assertEqual(len(covers), 1)
        self.assertEqual(covers[0]["id"], "500")
        self.assertEqual(covers[0]["work_id"], "500")
        self.assertEqual(covers[0]["image"], "images/crawler/artist_single/500_p0.png")
        self.assertEqual(covers[0]["title"], "单作品首页")

        three = [
            _work("10_p0", page_count=3, media_index=0),
            _work("10_p1", page_count=3, media_index=1),
            _work("10_p2", page_count=3, media_index=2),
            _work("20_p0", page_count=2, media_index=0),
            _work("20_p1", page_count=2, media_index=1),
            _work("30"),
        ]
        covers = server.build_cover_works(three)
        self.assertEqual([c["image"] for c in covers], [
            "images/crawler/artist_multi/10_p0.png",
            "images/crawler/artist_multi/20_p0.png",
            "images/crawler/artist_multi/30.png",
        ])
        self.assertEqual([c["id"] for c in covers], ["10", "20", "30"])

    def test_no_works_and_limit_edge_cases(self):
        self.assertEqual(server.build_cover_works([]), [])
        self.assertEqual(server.build_cover_works(None), [])
        self.assertEqual(server.build_cover_works([], limit=0), [])
        works = [_work("1", image_dir="images/crawler/x"), _work("2", image_dir="images/crawler/x"),
                 _work("3", image_dir="images/crawler/x")]
        self.assertEqual([c["id"] for c in server.build_cover_works(works, limit=2)], ["1", "2"])
        self.assertEqual([c["id"] for c in server.build_cover_works(works, limit=99)], ["1", "2", "3"])

    def test_first_page_only_and_image_thumb_fallback(self):
        works = [
            # 首页 image 缺失 -> 用首页 thumb；不能跳到第二页。
            _work("40_p0", page_count=2, image="", thumb="images/crawler/artist_multi/40_p0_thumb.png"),
            _work("40_p1", page_count=2, image="images/crawler/artist_multi/40_p1.png"),
            # 首页 thumb 缺失 -> thumb 回退为 image。
            _work("50", thumb=""),
            # 首页 image/thumb 均缺失 -> 该作品跳过；第二页有图也不顶替。
            _work("60_p0", page_count=2, image="", thumb=""),
            _work("60_p1", page_count=2, image="images/crawler/artist_multi/60_p1.png"),
            # 后续作品正常补位。
            _work("70"),
        ]
        covers = server.build_cover_works(works)
        self.assertEqual([c["id"] for c in covers], ["40", "50", "70"])
        self.assertEqual(covers[0]["image"], "images/crawler/artist_multi/40_p0_thumb.png")
        self.assertEqual(covers[0]["thumb"], "images/crawler/artist_multi/40_p0_thumb.png")
        self.assertEqual(covers[1]["image"], "images/crawler/artist_multi/50.png")
        self.assertEqual(covers[1]["thumb"], "images/crawler/artist_multi/50.png")

    def test_image_ref_normalization_matches_representative_contract(self):
        abs_path = str(ROOT / "data" / "images" / "crawler" / "artist_multi" / "81_p0.png")
        works = [
            _work("81_p0", page_count=2, image=abs_path, thumb="data\\images\\crawler\\artist_multi\\81_p0_thumb.png"),
            _work("82", image="images\\crawler\\artist_multi\\82.png",
                  thumb="https://cdn.example.com/thumb/82.png"),
            _work("83", image="data/images/crawler/artist_multi/83.png"),
        ]
        covers = server.build_cover_works(works)
        self.assertEqual([c["image"] for c in covers], [
            "images/crawler/artist_multi/81_p0.png",
            "images/crawler/artist_multi/82.png",
            "images/crawler/artist_multi/83.png",
        ])
        self.assertEqual(covers[0]["thumb"], "images/crawler/artist_multi/81_p0_thumb.png")
        self.assertEqual(covers[1]["thumb"], "https://cdn.example.com/thumb/82.png")
        self.assertEqual(covers[2]["thumb"], "images/crawler/artist_multi/83_thumb.png")
        # 与 representative_works[].image 使用同一 normalize：images/... 可被 /media/ 直接解析。
        self.assertEqual(covers[0]["image"], server.norm_image_ref(abs_path))

    def test_field_fallbacks_and_internal_keys(self):
        works = [{
            "work_id": "90_p0", "name": "无 title 字段", "liked_count": 12, "bookmark_count": 34,
            "page_url": "https://example.com/p/90", "created_at": "2026-10-02 08:00:00",
            "image": "images/crawler/artist_multi/90_p0.png", "_internal": "不应泄漏",
            "tags": ["a"],
        }]
        covers = server.build_cover_works(works)
        self.assertEqual(len(covers), 1)
        item = covers[0]
        self.assertEqual(item["title"], "无 title 字段")
        self.assertEqual(item["likes"], 12)
        self.assertEqual(item["bookmarks"], 34)
        self.assertEqual(item["url"], "https://example.com/p/90")
        self.assertEqual(item["page_url"], "https://example.com/p/90")
        self.assertEqual(item["create_date"], "2026-10-02 08:00:00")
        self.assertEqual(item["thumb"], "images/crawler/artist_multi/90_p0.png")
        self.assertNotIn("_internal", item)

    def test_social_multi_image_vs_single_page_suffixes(self):
        works = [
            _work("777_1", image_dir="images/crawler/x", page_count=2, media_index=0, url="https://x.com/a/status/777"),
            _work("777_2", image_dir="images/crawler/x", page_count=2, media_index=1, url="https://x.com/a/status/777"),
            _work("88_1", image_dir="images/crawler/x", page_count=1, url="https://x.com/a/status/88"),
            _work("88_2", image_dir="images/crawler/x", page_count=1, url="https://x.com/a/status/89"),
        ]
        covers = server.build_cover_works(works)
        self.assertEqual([c["work_id"] for c in covers], ["777", "88_1", "88_2"])
        self.assertEqual([c["image"] for c in covers], [
            "images/crawler/x/777_1.png", "images/crawler/x/88_1.png", "images/crawler/x/88_2.png",
        ])

    def test_missing_work_id_falls_back_to_url_for_dedupe(self):
        works = [
            {"url": "https://example.com/art/1", "image": "images/crawler/x/a.png"},
            {"url": "https://example.com/art/1", "image": "images/crawler/x/a2.png"},
            {"url": "https://example.com/art/2", "image": "images/crawler/x/b.png"},
        ]
        covers = server.build_cover_works(works)
        self.assertEqual([c["image"] for c in covers], ["images/crawler/x/a.png", "images/crawler/x/b.png"])
        self.assertEqual(covers[0]["work_id"], "url:https://example.com/art/1")
        self.assertEqual(covers[1]["work_id"], "url:https://example.com/art/2")


class CoverWorksHttpTests(unittest.TestCase):
    """隔离副本 + 随机端口启动真实 server.py，验证列表/详情/缓存/磁盘不变。"""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="artist_cover_test_"))
        cls.data_dir = cls.tmpdir / "data"
        cls.curated_path = cls.data_dir / "curated" / "artists.json"
        cls.works_dir = cls.data_dir / "crawler" / "works"
        cls.works_paths = {
            "artist_multi": cls.works_dir / "artist_multi.json",
            "artist_single": cls.works_dir / "artist_single.json",
            "artist_none": cls.works_dir / "artist_none.json",
        }
        rep_multi = [
            {"image": "images/imported/artist_multi/rep1.png", "title": "代表作品1", "likes": 5},
            {"image": "images/imported/artist_multi/rep2.png", "title": "代表作品2", "likes": 6},
        ]
        rep_single = [{"image": "images/crawler/artist_single/500_p0.png", "title": "代表作品"}]
        artists = [
            {
                "id": "artist_multi", "name": "多作品画师", "platform": "pixiv", "platform_label": "Pixiv",
                "source": "url_import", "profile_url": "https://www.pixiv.net/users/1", "bio": "多作品",
                "main_tag": "插画师", "category": "插画师", "categories": ["插画师"],
                "following_order": 1, "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
                "representative_works": rep_multi, "tags": ["插画"], "is_favorite": False, "is_pinned": False,
            },
            {
                "id": "artist_single", "name": "单作品画师", "platform": "pixiv", "platform_label": "Pixiv",
                "source": "url_import", "profile_url": "https://www.pixiv.net/users/2", "bio": "单作品",
                "main_tag": "插画师", "category": "插画师", "categories": ["插画师"],
                "following_order": 2, "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
                "representative_works": rep_single, "tags": ["插画"], "is_favorite": False, "is_pinned": False,
            },
            {
                "id": "artist_none", "name": "无爬虫作品画师", "platform": "pixiv", "platform_label": "Pixiv",
                "source": "url_import", "profile_url": "https://www.pixiv.net/users/3", "bio": "无爬虫作品",
                "main_tag": "插画师", "category": "插画师", "categories": ["插画师"],
                "following_order": 3, "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
                "representative_works": [], "tags": ["插画"], "is_favorite": False, "is_pinned": False,
            },
        ]
        _write_json(cls.curated_path, {"version": 2, "generated_at": "2026-12-19 10:00:00", "artists": artists})
        cls.raw_by_id = {a["id"]: a for a in artists}
        _write_json(cls.works_paths["artist_multi"], {
            "artist_id": "artist_multi", "source": "pixiv", "updated_at": "2026-12-19 10:00:00",
            "works": _multi_works(),
        })
        _write_json(cls.works_paths["artist_single"], {
            "artist_id": "artist_single", "source": "pixiv", "updated_at": "2026-12-19 10:00:00",
            "works": _single_works(),
        })
        cls.original_multi_bytes = cls.works_paths["artist_multi"].read_bytes()
        cls.server = TempServer(cls.data_dir)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _get_list(self, query=""):
        status, payload = _http(self.server.port, "GET", "/api/artists" + query)
        self.assertEqual(status, 200, payload)
        self.assertIsInstance(payload, dict)
        self.assertTrue(payload.get("ok"))
        return payload

    def test_01_http_list_cover_works_order_dedupe_and_empties(self):
        payload = self._get_list()
        self.assertTrue(payload.get("available"))
        self.assertEqual(payload.get("total"), 3)
        by_id = {a["id"]: a for a in payload["artists"]}
        self.assertEqual(set(by_id), {"artist_multi", "artist_single", "artist_none"})

        multi = by_id["artist_multi"]
        covers = multi["cover_works"]
        self.assertIsInstance(covers, list)
        self.assertEqual(len(covers), 6)
        self.assertEqual([c["image"] for c in covers], EXPECTED_MULTI_IMAGES)
        self.assertEqual([c["id"] for c in covers], EXPECTED_MULTI_IDS)
        self.assertEqual([c["work_id"] for c in covers], EXPECTED_MULTI_IDS)
        # image 引用为 images/... 相对路径，可直接拼 /media/<ref>；与 representative_works 格式同源。
        for c in covers:
            self.assertRegex(c["image"], r"^images/crawler/artist_multi/[^/]+\.png$")
            self.assertEqual(c["image"], server.norm_image_ref(c["image"]))
            self.assertEqual(c["page_url"], c["url"])
            self.assertTrue(c["page_url"].startswith("https://www.pixiv.net/artworks/"))
        # 返回顺序即作品时间降序：9001(3页) → 9002 → 9003(2页) → 9004(2页) → 9005 → 9006；
        # 9007/9008 超出 6 张不返回；多页作品的 _p1/_p2 不得出现在封面里。
        flat = json.dumps(covers, ensure_ascii=False)
        for excluded in ("9007", "9008", "9001_p1", "9001_p2", "9003_p1", "9004_p1"):
            self.assertNotIn(excluded, flat)
        self.assertEqual(covers[0]["title"], "最新作品9001")
        self.assertEqual(covers[1]["title"], "单页作品9002")
        # 列表同时保留原有 representative_works，不被 cover_works 替换或改写。
        self.assertEqual([w["image"] for w in by_id["artist_multi"]["representative_works"]],
                         ["images/imported/artist_multi/rep1.png", "images/imported/artist_multi/rep2.png"])
        self.assertEqual([w["title"] for w in by_id["artist_multi"]["representative_works"]],
                         ["代表作品1", "代表作品2"])

        single = by_id["artist_single"]
        self.assertEqual(len(single["cover_works"]), 1)
        self.assertEqual(single["cover_works"][0]["image"], "images/crawler/artist_single/500_p0.png")
        self.assertEqual(single["cover_works"][0]["id"], "500")
        self.assertEqual(single["cover_works"][0]["title"], "单作品首页")

        none = by_id["artist_none"]
        self.assertEqual(none["cover_works"], [])

    def test_02_list_filters_and_pagination_keep_cover_works(self):
        payload = self._get_list("?q=" + urllib.parse.quote("多作品"))
        ids = [a["id"] for a in payload["artists"]]
        self.assertEqual(ids, ["artist_multi"])
        self.assertEqual([c["image"] for c in payload["artists"][0]["cover_works"]], EXPECTED_MULTI_IMAGES)

        payload = self._get_list("?limit=2&offset=0")
        self.assertEqual(payload["count"], 2)
        self.assertEqual(len(payload["artists"]), 2)
        for artist in payload["artists"]:
            self.assertIn("cover_works", artist)
            self.assertIsInstance(artist["cover_works"], list)
            if artist["id"] == "artist_multi":
                self.assertEqual(len(artist["cover_works"]), 6)
            elif artist["id"] == "artist_single":
                self.assertEqual(len(artist["cover_works"]), 1)

        payload = self._get_list("?limit=1&offset=2")
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["artists"][0]["id"], "artist_none")
        self.assertEqual(payload["artists"][0]["cover_works"], [])

    def test_03_detail_has_no_cover_works_and_crawler_works_keep_all_pages(self):
        status, detail = _http(self.server.port, "GET", "/api/artists/artist_multi")
        self.assertEqual(status, 200, detail)
        self.assertTrue(detail.get("ok"))
        self.assertNotIn("cover_works", detail, "详情顶层不应新增 cover_works")
        self.assertNotIn("cover_works", detail["artist"], "详情 artist 不应被列表字段污染")
        raw_works = json.loads(self.original_multi_bytes.decode("utf-8"))["works"]
        # 详情保留全部多页与 >6 后作品；新相册契约要求返回前补 album_* 标注（磁盘原文仍不变，见 test_04）。
        expected = copy.deepcopy(raw_works)
        server.annotate_album_fields(expected)
        self.assertEqual(detail["crawler_works"], expected,
                         "详情 crawler_works 必须包含全部多页并带相册标注")
        self.assertEqual([w["work_id"] for w in detail["crawler_works"]],
                         [w["work_id"] for w in raw_works])
        self.assertEqual(len(detail["crawler_works"]), 12)
        # 列表与详情的 representative_works/artist 其它字段一致，不被 cover_works 改写。
        listed = {a["id"]: a for a in self._get_list()["artists"]}["artist_multi"]
        self.assertEqual(listed["representative_works"], detail["artist"]["representative_works"])
        for key in ("id", "name", "bio", "main_tag", "category", "categories", "is_favorite", "is_pinned", "tags"):
            self.assertEqual(listed[key], detail["artist"][key], key)
        self.assertEqual([w["image"] for w in listed["representative_works"]],
                         ["images/imported/artist_multi/rep1.png", "images/imported/artist_multi/rep2.png"])

    def test_04_reads_do_not_write_curated_or_crawler_files(self):
        curated_before = _sha256(self.curated_path)
        multi_before = _sha256(self.works_paths["artist_multi"])
        single_before = _sha256(self.works_paths["artist_single"])
        self.assertEqual(curated_before, _sha256(self.curated_path))
        self._get_list()
        self._get_list("?limit=2&offset=1")
        _http(self.server.port, "GET", "/api/artists/artist_single")
        _http(self.server.port, "GET", "/api/artists/artist_none")
        self.assertEqual(_sha256(self.curated_path), curated_before, "GET 列表/详情不得改写 curated")
        self.assertEqual(_sha256(self.works_paths["artist_multi"]), multi_before, "GET 不得改写 crawler works")
        self.assertEqual(_sha256(self.works_paths["artist_single"]), single_before)
        raw_doc = json.loads(self.curated_path.read_text(encoding="utf-8"))
        self.assertNotIn("cover_works", json.dumps(raw_doc, ensure_ascii=False), "cover_works 只能运行时生成，不落盘")
        self.assertEqual(self.raw_by_id["artist_multi"]["representative_works"], raw_doc["artists"][0]["representative_works"])

    def test_05_cache_invalidates_when_works_file_changes_or_breaks(self):
        path = self.works_paths["artist_multi"]
        try:
            first = {a["id"]: a for a in self._get_list()["artists"]}["artist_multi"]["cover_works"]
            self.assertEqual([c["image"] for c in first], EXPECTED_MULTI_IMAGES)

            # 改写为 2 个不同作品：缓存必须按文件变更失效，返回新顺序/新数量。
            changed = [_work("9501_p0", page_count=2, media_index=0), _work("9501_p1", page_count=2, media_index=1),
                       _work("9502", title="新作品9502")]
            _write_json(path, {"artist_id": "artist_multi", "works": changed})
            second = {a["id"]: a for a in self._get_list()["artists"]}["artist_multi"]["cover_works"]
            self.assertEqual([c["image"] for c in second], [
                "images/crawler/artist_multi/9501_p0.png", "images/crawler/artist_multi/9502.png",
            ])
            self.assertEqual([c["id"] for c in second], ["9501", "9502"])

            # 文件损坏：不拖垮列表接口，该画师 cover_works 安全降级为 []。
            path.write_text("{broken json", encoding="utf-8")
            payload = self._get_list()
            third = {a["id"]: a for a in payload["artists"]}
            self.assertEqual(third["artist_multi"]["cover_works"], [])
            self.assertEqual(third["artist_single"]["cover_works"][0]["id"], "500")

            # 文件缺失：同样返回 []，不报错。
            path.unlink()
            fourth = {a["id"]: a for a in self._get_list()["artists"]}["artist_multi"]["cover_works"]
            self.assertEqual(fourth, [])
        finally:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.original_multi_bytes)
        restored = {a["id"]: a for a in self._get_list()["artists"]}["artist_multi"]["cover_works"]
        self.assertEqual([c["image"] for c in restored], EXPECTED_MULTI_IMAGES)

    def test_06_repo_direct_list_has_cover_works_and_snapshot_does_not(self):
        cfg = server.Config(root=ROOT, data_dir=self.data_dir, media_dir=self.data_dir / "images", tools_dir=TOOLS_DIR)
        repo = server.Repo(cfg)
        available, warning, doc, artists = repo.snapshot()
        self.assertTrue(available, warning)
        for artist in artists:
            self.assertNotIn("cover_works", artist, "snapshot()/normalize_artist 不应携带 cover_works")
        payload = repo.list_view()
        by_id = {a["id"]: a for a in payload["artists"]}
        self.assertEqual([c["image"] for c in by_id["artist_multi"]["cover_works"]], EXPECTED_MULTI_IMAGES)
        self.assertEqual(len(by_id["artist_single"]["cover_works"]), 1)
        self.assertEqual(by_id["artist_none"]["cover_works"], [])
        # 缓存返回深拷贝：调用方修改不会污染下一次列表结果。
        by_id["artist_multi"]["cover_works"][0]["image"] = "被篡改"
        again = {a["id"]: a for a in repo.list_view()["artists"]}
        self.assertEqual(again["artist_multi"]["cover_works"][0]["image"], EXPECTED_MULTI_IMAGES[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
