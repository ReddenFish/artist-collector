# -*- coding: utf-8 -*-
"""相册折叠字段隔离测试（不触碰真实 data / 真实 8788）。

覆盖：
- server.annotate_album_fields：旧 Pixiv works 的 _pN 归组、单页、声明/实际取大、
  ArtStation hash_id 优先与 project_id 回退、其他来源不带 album 字段；
- Pixiv _pixiv_detail / _crawl_pixiv_source：单页/多页 candidate 字段、每页展开、
  _public_work 保留 album 字段且剥离线私有字段；
- ArtStation crawl_artstation（mock 网络/下载）：assets_count=3 但只有 cover+1 图时
  album_count=max(声明,实际)=3、assets 多于声明、assets 缺失但 assets_count>1、
  仅图片资产、封面去重且排首图、candidate 落盘与 annotate 读回一致；
- 隔离副本 + 随机端口启动真实 server.py：GET /api/artists/<id> 的 crawler_works
  带 annotate 后字段，GET /api/artists 的 cover_works 按相册去重且取首图，
  API 读取不改写 curated / crawler works 磁盘字节。

运行： python -X utf8 tools/test_album_fields.py -v
"""
import copy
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
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import server  # noqa: E402
import crawler  # noqa: E402
import crawler_sites_art_bili as art  # noqa: E402


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _http(port, method, path, timeout=15):
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), method=method)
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
        self.log_path = self.data_dir / "test_album_server.log"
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
        self.proc = subprocess.Popen(
            cmd, cwd=str(ROOT), env=env, stdout=self._logf, stderr=subprocess.STDOUT
        )
        deadline = time.monotonic() + 40.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                code = self.proc.returncode
                tail = self.tail()
                self.stop()
                raise RuntimeError("隔离服务提前退出（exit=%s）：\n%s" % (code, tail))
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
        tail = self.tail()
        self.stop()
        raise RuntimeError("隔离服务未在 40s 内就绪：\n%s" % tail)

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


def _pixiv_work(wid, idx=0, count=1, image_dir="images/crawler/album_artist", **extra):
    base = re.sub(r"_p\d+$", "", wid)
    image_name = "pixiv_%s.jpg" % wid
    work = {
        "key": "pixiv_" + wid,
        "work_id": wid,
        "source": "pixiv",
        "title": "作品 " + wid,
        "url": "https://www.pixiv.net/artworks/" + base,
        "original_url": "https://i.pximg.net/original/" + wid + ".png",
        "author": "相册测试画师",
        "tags": ["插画"],
        "created_at": "2026-12-19T10:00:00+08:00",
        "rating": "all",
        "likes": 10,
        "bookmarks": 20,
        "width": 1200,
        "height": 1600,
        "page_count": count,
        "media_index": idx + 1,
        "image": image_dir + "/" + image_name,
        "thumb": image_dir + "/" + image_name,
    }
    work.update(extra)
    return work


def _art_work(wid, idx=0, assets_count=1, hash_id="AbC123", project_id="42",
              image_dir="images/crawler/album_artist", **extra):
    image_name = "art_%s.jpg" % wid
    work = {
        "key": "artstation_" + wid,
        "work_id": wid,
        "source": "artstation",
        "title": "项目",
        "url": "https://www.artstation.com/artwork/" + hash_id,
        "original_url": "https://cdnb.artstation.com/p/assets/images/images/001/a/large/cover.jpg",
        "author": "tester",
        "tags": [],
        "created_at": "2026-12-19T08:00:00+08:00",
        "rating": "safe",
        "width": 1000,
        "height": 1000,
        "page_count": 1,
        "media_index": idx + 1,
        "hash_id": hash_id,
        "project_id": project_id,
        "assets_count": assets_count,
        "image": image_dir + "/" + image_name,
        "thumb": image_dir + "/" + image_name,
    }
    work.update(extra)
    return work


class AlbumAnnotationTests(unittest.TestCase):
    """直接调用 server.annotate_album_fields，不写任何文件。"""

    def test_pixiv_legacy_pages_grouped_with_index_and_contiguous_groups(self):
        works = [
            _pixiv_work("153165596_p0", 0, 3), _pixiv_work("153165596_p1", 1, 3),
            _pixiv_work("153165596_p2", 2, 3),
            _pixiv_work("9001", 0, 1),
            _pixiv_work("8001_p0", 0, 2), _pixiv_work("8001_p1", 1, 2),
        ]
        original_order = [w["work_id"] for w in works]
        server.annotate_album_fields(works)
        # annotate 不重排 works；正常来源顺序下同组连续。
        self.assertEqual([w["work_id"] for w in works], original_order)
        group = works[0:3]
        self.assertEqual([w["album_index"] for w in group], [0, 1, 2])
        self.assertEqual([w["album_id"] for w in group], ["153165596"] * 3)
        self.assertEqual([w["album_count"] for w in group], [3, 3, 3])
        self.assertEqual([w["is_album"] for w in group], [True, True, True])
        single = works[3]
        self.assertEqual(single["album_id"], "9001")
        self.assertEqual(single["album_index"], 0)
        self.assertEqual(single["album_count"], 1)
        self.assertFalse(single["is_album"])
        self.assertEqual([w["album_index"] for w in works[4:6]], [0, 1])
        self.assertEqual([w["album_count"] for w in works[4:6]], [2, 2])
        self.assertEqual([w["is_album"] for w in works[4:6]], [True, True])
        # 每组内部按 album_index 排序后连续 0..n-1（已抓到的页）。
        groups = {}
        for work in works:
            groups.setdefault((work["source"], work["album_id"]), []).append(work["album_index"])
        for key, indexes in groups.items():
            self.assertEqual(sorted(indexes), list(range(len(indexes))), key)

    def test_pixiv_group_count_is_max_of_declared_and_actual(self):
        declared_more = [_pixiv_work("7001_p0", 0, 4), _pixiv_work("7001_p1", 1, 4)]
        server.annotate_album_fields(declared_more)
        self.assertEqual([w["album_count"] for w in declared_more], [4, 4])
        self.assertTrue(all(w["is_album"] for w in declared_more))
        self.assertEqual([w["album_index"] for w in declared_more], [0, 1])

        actual_more = [
            _pixiv_work("7002_p0", 0, 2), _pixiv_work("7002_p1", 1, 2),
            _pixiv_work("7002_p2", 2, 2),
        ]
        server.annotate_album_fields(actual_more)
        self.assertEqual([w["album_count"] for w in actual_more], [3, 3, 3])
        self.assertEqual([w["album_index"] for w in actual_more], [0, 1, 2])

    def test_legacy_page_count_missing_still_groups_two_pages(self):
        works = [
            _pixiv_work("6001_p0", image_dir="images/crawler/album_artist"),
            _pixiv_work("6001_p1", image_dir="images/crawler/album_artist"),
        ]
        for work in works:
            work.pop("page_count", None)
        server.annotate_album_fields(works)
        self.assertEqual([w["album_count"] for w in works], [2, 2])
        self.assertEqual([w["album_index"] for w in works], [0, 1])
        self.assertEqual([w["is_album"] for w in works], [True, True])

    def test_artstation_legacy_uses_hash_id_and_falls_back_to_project_id(self):
        works = [
            _art_work("AbC123_p0", 0, 3, hash_id="AbC123", project_id="42"),
            _art_work("AbC123_p1", 1, 3, hash_id="AbC123", project_id="42"),
        ]
        server.annotate_album_fields(works)
        # hash_id 与 crawler candidate album_id=hash_raw 一致，不被数字 project_id 抢走。
        self.assertEqual([w["album_id"] for w in works], ["AbC123", "AbC123"])
        self.assertEqual([w["album_index"] for w in works], [0, 1])
        self.assertEqual([w["album_count"] for w in works], [3, 3])
        self.assertEqual([w["is_album"] for w in works], [True, True])

        fallback = [
            _art_work("XYZ789_p0", 0, 2, hash_id="", project_id="42"),
            _art_work("XYZ789_p1", 1, 2, hash_id="", project_id="42"),
        ]
        server.annotate_album_fields(fallback)
        self.assertEqual([w["album_id"] for w in fallback], ["42", "42"])
        self.assertEqual([w["album_count"] for w in fallback], [2, 2])
        self.assertEqual([w["album_index"] for w in fallback], [0, 1])

    def test_artstation_single_cover_with_declared_multi_count(self):
        work = _art_work("SingleHash", 0, 3, hash_id="SingleHash", project_id="42")
        work["work_id"] = "SingleHash"
        work["key"] = "artstation_SingleHash"
        work["media_index"] = 1
        server.annotate_album_fields([work])
        self.assertEqual(work["album_id"], "SingleHash")
        self.assertEqual(work["album_index"], 0)
        self.assertEqual(work["album_count"], 3)
        self.assertTrue(work["is_album"])

    def test_other_sources_get_no_album_fields(self):
        works = [
            {"source": "bilibili", "work_id": "bili_123_1", "page_count": 3, "media_index": 1},
            {"source": "twitter", "work_id": "tw_456_1", "page_count": 2, "media_index": 1},
            {"source": "weibo", "work_id": "wb_789", "page_count": 1, "media_index": 1},
            {"source": "xiaohongshu", "work_id": "xhs_1", "page_count": 4, "media_index": 1},
        ]
        before = copy.deepcopy(works)
        server.annotate_album_fields(works)
        self.assertEqual(works, before)
        for work in works:
            for key in ("album_id", "album_index", "album_count", "is_album"):
                self.assertNotIn(key, work, work["source"])

    def test_invalid_inputs_are_safe(self):
        works = [None, "x", {"source": "unknown"}]
        self.assertIs(server.annotate_album_fields(None), None)
        self.assertEqual(server.annotate_album_fields({"a": 1}), {"a": 1})
        self.assertIs(server.annotate_album_fields(works), works)
        self.assertEqual(works[2], {"source": "unknown"})


def _detail_payload(iid="153165596", pages=3, title="多页作品"):
    return {
        "error": False,
        "body": {
            "illustId": iid,
            "pageCount": pages,
            "urls": {
                "original": "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/%s_p0.png" % iid,
                "regular": "https://i.pximg.net/img-master/img/2026/01/01/00/00/00/%s_p0_master1200.png" % iid,
            },
            "illustTitle": title,
            "description": "",
            "tags": [{"tag": "插画"}],
            "xRestrict": 0,
            "userName": "画师",
            "createDate": "2026-01-01T00:00:00+09:00",
            "likeCount": 1,
            "bookmarkCount": 2,
            "viewCount": 3,
            "width": 100,
            "height": 200,
        },
    }


class PixivAlbumCandidateTests(unittest.TestCase):
    """mock _get_json/_download_candidates，不访问网络、不写文件。"""

    def test_multi_page_detail_candidates_and_public_work(self):
        with patch.object(crawler, "_get_json", return_value=_detail_payload("153165596", 3)):
            primary = crawler._pixiv_detail(None, "153165596", True)
        self.assertIsNotNone(primary)
        self.assertEqual(primary["work_id"], "153165596_p0")
        self.assertEqual(primary["key"], "pixiv_153165596_p0")
        self.assertEqual(primary["album_id"], "153165596")
        self.assertEqual(primary["album_index"], 0)
        self.assertEqual(primary["album_count"], 3)
        self.assertTrue(primary["is_album"])
        pages = primary.get("_page_candidates")
        self.assertIsInstance(pages, list)
        self.assertEqual(len(pages), 3)
        self.assertEqual([p["work_id"] for p in pages], ["153165596_p0", "153165596_p1", "153165596_p2"])
        self.assertEqual([p["key"] for p in pages], ["pixiv_153165596_p0", "pixiv_153165596_p1", "pixiv_153165596_p2"])
        self.assertEqual([p["album_id"] for p in pages], ["153165596"] * 3)
        self.assertEqual([p["album_index"] for p in pages], [0, 1, 2])
        self.assertEqual([p["album_count"] for p in pages], [3, 3, 3])
        self.assertEqual([p["is_album"] for p in pages], [True, True, True])
        self.assertEqual(pages[0]["original_url"], "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/153165596_p0.png")
        self.assertEqual(pages[1]["original_url"], "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/153165596_p1.png")
        self.assertEqual(pages[2]["original_url"], "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/153165596_p2.png")
        # 落盘/公开 output 经 _public_work 剥离线私有字段，但保留 album_*。
        for page in pages:
            public = crawler._public_work(page, "images/crawler/album_artist/%s.jpg" % page["key"])
            self.assertFalse(any(str(k).startswith("_") for k in public))
            self.assertEqual(public["album_id"], "153165596")
            self.assertEqual(public["album_count"], 3)
            self.assertEqual(public["album_index"], page["album_index"])
            self.assertTrue(public["is_album"])
            self.assertEqual(public["image"], "images/crawler/album_artist/%s.jpg" % page["key"])

    def test_single_page_detail_keeps_raw_work_id_and_count_one(self):
        with patch.object(crawler, "_get_json", return_value=_detail_payload("9001", 1, "单页作品")):
            result = crawler._pixiv_detail(None, "9001", True)
        self.assertIsNotNone(result)
        self.assertEqual(result["work_id"], "9001")
        self.assertEqual(result["key"], "pixiv_9001")
        self.assertEqual(result["album_id"], "9001")
        self.assertEqual(result["album_index"], 0)
        self.assertEqual(result["album_count"], 1)
        self.assertFalse(result["is_album"])
        self.assertNotIn("_page_candidates", result)
        public = crawler._public_work(result, "images/crawler/album_artist/pixiv_9001.jpg")
        self.assertFalse(any(str(k).startswith("_") for k in public))
        for key in ("album_id", "album_index", "album_count", "is_album"):
            self.assertIn(key, public)
        self.assertEqual(public["album_count"], 1)
        self.assertFalse(public["is_album"])

    def test_pixiv_source_expands_all_pages_before_download(self):
        def fake_get(client, url, **kwargs):
            if "/ajax/user/" in url:
                return {"error": False, "body": {"illusts": {
                    "153165596": {"id": "153165596"}, "9001": {"id": "9001"},
                }, "manga": {}}}
            if "/ajax/illust/153165596" in url:
                return _detail_payload("153165596", 3, "多页作品")
            if "/ajax/illust/9001" in url:
                return _detail_payload("9001", 1, "单页作品")
            raise AssertionError("unexpected URL: " + url)

        seen = {}

        def fake_download(client, candidates, artist_id, media_dir, *args, **kwargs):
            seen["candidates"] = copy.deepcopy(candidates)
            works = []
            for candidate in candidates:
                ref = "images/crawler/%s/%s.jpg" % (artist_id, candidate["key"])
                works.append(crawler._public_work(candidate, ref))
            return works, []

        with tempfile.TemporaryDirectory(prefix="album_pixiv_unit_") as tmp:
            with patch.object(crawler, "_get_json", side_effect=fake_get), \
                    patch.object(crawler, "_download_candidates", side_effect=fake_download):
                works, errors, note, partial = crawler._crawl_pixiv_source(
                    None, ["123"], "artist_pix", Path(tmp), True, 10, crawler._Reporter(None)
                )
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual(len(works), 4, [w.get("work_id") for w in works])
        self.assertEqual(len(seen["candidates"]), 4)
        self.assertTrue(all("_image_url" in c for c in seen["candidates"]))
        by_id = {w["work_id"]: w for w in works}
        self.assertEqual(set(by_id), {"153165596_p0", "153165596_p1", "153165596_p2", "9001"})
        for idx in range(3):
            work = by_id["153165596_p%d" % idx]
            self.assertEqual(work["key"], "pixiv_153165596_p%d" % idx)
            self.assertEqual(work["album_id"], "153165596")
            self.assertEqual(work["album_index"], idx)
            self.assertEqual(work["album_count"], 3)
            self.assertTrue(work["is_album"])
            self.assertFalse(any(str(k).startswith("_") for k in work))
        single = by_id["9001"]
        self.assertEqual(single["key"], "pixiv_9001")
        self.assertEqual(single["album_id"], "9001")
        self.assertEqual(single["album_index"], 0)
        self.assertEqual(single["album_count"], 1)
        self.assertFalse(single["is_album"])
        self.assertFalse(any(str(k).startswith("_") for k in single))


_ART_COVER = "https://cdnb.artstation.com/p/assets/images/images/001/a/large/cover.jpg"
_ART_EXTRA1 = "https://cdnb.artstation.com/p/assets/images/images/001/b/large/b.jpg"
_ART_EXTRA2 = "https://cdnb.artstation.com/p/assets/images/images/001/c/large/c.jpg"
_ART_VIDEO = "https://cdnb.artstation.com/p/assets/images/images/001/d/large/video.jpg"


def _art_project(**overrides):
    project = {
        "hash_id": "AbC123",
        "id": 42,
        "title": "项目",
        "permalink": "https://www.artstation.com/artwork/AbC123",
        "created_at": "2026-01-01T00:00:00Z",
        "cover": {"large_url": _ART_COVER},
        "user": {"username": "tester"},
    }
    project.update(overrides)
    return project


class ArtStationAlbumCandidateTests(unittest.TestCase):
    """mock ArtStation 网络/下载，验证多资产展开与 album_count=max(声明,实际)。"""

    def _run(self, project, limit=10):
        downloads = []
        calls = []

        def fake_get(url, headers):
            calls.append(url)
            if len(calls) == 1:
                return {"data": [project], "total_count": 1}, 200, None, "application/json"
            return {"data": [], "total_count": 1}, 200, None, "application/json"

        def fake_download(url, dest, stem, headers):
            downloads.append((stem, url))
            return stem + ".jpg", None

        with tempfile.TemporaryDirectory(prefix="album_art_unit_") as tmp:
            with patch.object(art, "_get_json", side_effect=fake_get), \
                    patch.object(art, "_download_image", side_effect=fake_download):
                works, errors, note, partial = art.crawl_artstation(
                    None, ["tester"], "art_album", Path(tmp) / "images", True, limit, None
                )
        return works, errors, partial, downloads

    def test_assets_count_3_actual_2_images_album_count_is_3_and_readback_consistent(self):
        project = _art_project(
            assets_count=3,
            assets=[{"asset_type": "image", "image_url": _ART_EXTRA1}],
        )
        works, errors, partial, downloads = self._run(project)
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual(len(works), 2, [w.get("work_id") for w in works])
        self.assertEqual([w["work_id"] for w in works], ["AbC123_p0", "AbC123_p1"])
        self.assertEqual([w["key"] for w in works], ["artstation_AbC123_p0", "artstation_AbC123_p1"])
        self.assertEqual([w["album_id"] for w in works], ["AbC123", "AbC123"])
        self.assertEqual([w["album_index"] for w in works], [0, 1])
        self.assertEqual([w["album_count"] for w in works], [3, 3])
        self.assertEqual([w["is_album"] for w in works], [True, True])
        self.assertEqual([w["original_url"] for w in works], [_ART_COVER, _ART_EXTRA1])
        self.assertEqual([url for _, url in downloads], [_ART_COVER, _ART_EXTRA1])
        for work in works:
            self.assertFalse(any(str(k).startswith("_") for k in work))
            self.assertEqual(work["source"], "artstation")
            self.assertEqual(work["hash_id"], "AbC123")
            self.assertEqual(work["project_id"], "42")
        # 落盘 candidate 与 server.annotate_album_fields 读回值必须一致（含 hash_id 优先）。
        annotated = server.annotate_album_fields(copy.deepcopy(works))
        for work in annotated:
            self.assertEqual(work["album_id"], "AbC123")
            self.assertEqual(work["album_count"], 3)
            self.assertEqual(work["is_album"], True)
        self.assertEqual([w["album_index"] for w in annotated], [0, 1])

    def test_actual_images_more_than_declared_uses_actual_count(self):
        project = _art_project(
            assets_count=2,
            assets=[
                {"asset_type": "image", "image_url": _ART_EXTRA1},
                {"asset_type": "image", "image_url": _ART_EXTRA2},
            ],
        )
        works, errors, partial, downloads = self._run(project)
        self.assertEqual(errors, [])
        self.assertEqual(len(works), 3)
        self.assertEqual([w["work_id"] for w in works], ["AbC123_p0", "AbC123_p1", "AbC123_p2"])
        self.assertEqual([w["album_index"] for w in works], [0, 1, 2])
        self.assertEqual([w["album_count"] for w in works], [3, 3, 3])
        self.assertTrue(all(w["is_album"] for w in works))
        self.assertEqual([w["original_url"] for w in works], [_ART_COVER, _ART_EXTRA1, _ART_EXTRA2])
        self.assertEqual([url for _, url in downloads], [_ART_COVER, _ART_EXTRA1, _ART_EXTRA2])

    def test_assets_missing_or_only_video_keeps_single_cover_with_declared_count(self):
        for assets in (None, [{"asset_type": "video", "image_url": _ART_VIDEO}]):
            project = _art_project(assets_count=3)
            if assets is not None:
                project["assets"] = assets
            works, errors, partial, downloads = self._run(project)
            self.assertEqual(errors, [], assets)
            self.assertEqual(len(works), 1, assets)
            work = works[0]
            self.assertEqual(work["work_id"], "AbC123")
            self.assertEqual(work["key"], "artstation_AbC123")
            self.assertEqual(work["album_id"], "AbC123")
            self.assertEqual(work["album_index"], 0)
            self.assertEqual(work["album_count"], 3)
            self.assertTrue(work["is_album"])
            self.assertEqual(work["original_url"], _ART_COVER)
            self.assertEqual([url for _, url in downloads], [_ART_COVER])
            readback = server.annotate_album_fields(copy.deepcopy(works))
            self.assertEqual(readback[0]["album_id"], "AbC123")
            self.assertEqual(readback[0]["album_count"], 3)
            self.assertEqual(readback[0]["album_index"], 0)
            self.assertTrue(readback[0]["is_album"])

    def test_single_image_project_is_not_album(self):
        works, errors, partial, downloads = self._run(_art_project(assets_count=1))
        self.assertEqual(errors, [])
        self.assertEqual(len(works), 1)
        work = works[0]
        self.assertEqual(work["work_id"], "AbC123")
        self.assertEqual(work["album_id"], "AbC123")
        self.assertEqual(work["album_index"], 0)
        self.assertEqual(work["album_count"], 1)
        self.assertFalse(work["is_album"])
        self.assertFalse(any(str(k).startswith("_") for k in work))

    def test_assets_dedupe_cover_first_and_ignore_non_image(self):
        project = _art_project(
            assets_count=2,
            assets=[
                {"asset_type": "image", "image_url": _ART_COVER},  # 与 cover 相同，应去重
                {"asset_type": "video", "image_url": _ART_VIDEO},  # 非图片资产，应忽略
                {"asset_type": "image", "image_url": _ART_EXTRA1},
                {"asset_type": "image", "image_url": _ART_EXTRA1},  # 重复资产，应去重
            ],
        )
        works, errors, partial, downloads = self._run(project)
        self.assertEqual(errors, [])
        self.assertEqual(len(works), 2)
        self.assertEqual([w["original_url"] for w in works], [_ART_COVER, _ART_EXTRA1])
        self.assertEqual([w["album_index"] for w in works], [0, 1])
        self.assertEqual([w["album_count"] for w in works], [2, 2])
        self.assertEqual([url for _, url in downloads], [_ART_COVER, _ART_EXTRA1])


class AlbumHttpReadOnlyTests(unittest.TestCase):
    """隔离副本 + 随机端口启动真实 server.py，验证 API 读回与磁盘只读。"""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="album_fields_http_"))
        cls.data_dir = cls.tmpdir / "data"
        cls.curated_path = cls.data_dir / "curated" / "artists.json"
        cls.works_path = cls.data_dir / "crawler" / "works" / "album_artist.json"
        artist = {
            "id": "album_artist",
            "name": "相册测试画师",
            "platform": "pixiv",
            "platform_label": "Pixiv",
            "source": "url_import",
            "profile_url": "https://www.pixiv.net/users/123",
            "bio": "相册测试",
            "main_tag": "插画师",
            "category": "插画师",
            "categories": ["插画师"],
            "sub_tags": ["人物插画"],
            "following_order": 1,
            "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
            "representative_works": [],
            "tags": ["插画"],
            "is_favorite": False,
            "is_pinned": False,
        }
        _write_json(cls.curated_path, {
            "version": 2, "generated_at": "2026-12-19 10:00:00", "artists": [artist],
        })
        works = [
            _pixiv_work("153165596_p0", 0, 3, created_at="2026-12-19T10:00:00+08:00"),
            _pixiv_work("153165596_p1", 1, 3, created_at="2026-12-19T10:00:00+08:00"),
            _pixiv_work("153165596_p2", 2, 3, created_at="2026-12-19T10:00:00+08:00"),
            _pixiv_work("9001", 0, 1, created_at="2026-12-19T09:00:00+08:00"),
            _art_work("AbC123_p0", 0, 3, hash_id="AbC123", project_id="42",
                      created_at="2026-12-19T08:00:00+08:00"),
            _art_work("AbC123_p1", 1, 3, hash_id="AbC123", project_id="42",
                      created_at="2026-12-19T08:00:00+08:00"),
            {
                "key": "bilibili_777_1",
                "work_id": "bilibili_777_1",
                "source": "bilibili",
                "title": "B站作品",
                "url": "https://t.bilibili.com/1",
                "created_at": "2026-12-19T07:00:00+08:00",
                "page_count": 2,
                "media_index": 1,
                "image": "images/crawler/album_artist/bili_777_1.jpg",
                "thumb": "images/crawler/album_artist/bili_777_1.jpg",
            },
        ]
        _write_json(cls.works_path, {
            "artist_id": "album_artist", "source": "pixiv",
            "updated_at": "2026-12-19 10:00:00", "works": works,
        })
        cls.curated_bytes = cls.curated_path.read_bytes()
        cls.works_bytes = cls.works_path.read_bytes()
        cls.server = TempServer(cls.data_dir)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_01_detail_crawler_works_have_album_fields(self):
        status, payload = _http(self.server.port, "GET", "/api/artists/album_artist")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        works = payload.get("crawler_works")
        self.assertIsInstance(works, list)
        self.assertEqual(len(works), 7)
        by_id = {w["work_id"]: w for w in works}
        self.assertEqual(set(by_id), {
            "153165596_p0", "153165596_p1", "153165596_p2", "9001",
            "AbC123_p0", "AbC123_p1", "bilibili_777_1",
        })
        for idx in range(3):
            work = by_id["153165596_p%d" % idx]
            self.assertEqual(work["album_id"], "153165596")
            self.assertEqual(work["album_index"], idx)
            self.assertEqual(work["album_count"], 3)
            self.assertTrue(work["is_album"])
        single = by_id["9001"]
        self.assertEqual(single["album_id"], "9001")
        self.assertEqual(single["album_index"], 0)
        self.assertEqual(single["album_count"], 1)
        self.assertFalse(single["is_album"])
        # ArtStation：assets_count=3 实际只有 2 页；hash_id 优先，project_id 不抢占 album_id。
        for idx in range(2):
            work = by_id["AbC123_p%d" % idx]
            self.assertEqual(work["album_id"], "AbC123")
            self.assertEqual(work["album_index"], idx)
            self.assertEqual(work["album_count"], 3)
            self.assertTrue(work["is_album"])
            self.assertEqual(work["project_id"], "42")
        # 非 Pixiv/ArtStation 来源不被注入任何 album 字段。
        for key in ("album_id", "album_index", "album_count", "is_album"):
            self.assertNotIn(key, by_id["bilibili_777_1"])
        self.assertFalse(any(str(k).startswith("_") for w in works for k in w))

    def test_02_list_cover_works_dedupe_album_and_cover_first(self):
        status, payload = _http(self.server.port, "GET", "/api/artists")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        item = next(a for a in payload["artists"] if a["id"] == "album_artist")
        covers = item.get("cover_works")
        self.assertIsInstance(covers, list)
        self.assertEqual(len(covers), 4, [c.get("work_id") for c in covers])
        self.assertEqual([c["work_id"] for c in covers],
                         ["153165596", "9001", "AbC123", "bilibili_777"])
        self.assertEqual([c["image"] for c in covers], [
            "images/crawler/album_artist/pixiv_153165596_p0.jpg",
            "images/crawler/album_artist/pixiv_9001.jpg",
            "images/crawler/album_artist/art_AbC123_p0.jpg",
            "images/crawler/album_artist/bili_777_1.jpg",
        ])
        # 相册只占一个封面（取首页）：第二页不得出现。
        flat = json.dumps(covers, ensure_ascii=False)
        for excluded in ("pixiv_153165596_p1", "pixiv_153165596_p2",
                         "art_AbC123_p1", "AbC123_p1"):
            self.assertNotIn(excluded, flat)
        # 首页原始顺序与代表作品字段不被破坏。
        self.assertEqual(item["representative_works"], [])
        self.assertEqual(item["id"], "album_artist")

    def test_03_reads_do_not_modify_disk_bytes(self):
        s1, _ = _http(self.server.port, "GET", "/api/artists")
        s2, _ = _http(self.server.port, "GET", "/api/artists/album_artist")
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)
        self.assertEqual(self.works_path.read_bytes(), self.works_bytes)
        self.assertNotIn("album_count", self.works_bytes.decode("utf-8"))
        self.assertNotIn("album_id", self.works_bytes.decode("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
