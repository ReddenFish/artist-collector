# -*- coding: utf-8 -*-
"""本地优先 + Eagle 后台入库 + 不回滚 + 画廊合并 回归测试（离线、临时目录）。"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import crawler  # noqa: E402
import eagle_media  # noqa: E402
import server  # noqa: E402


class LocalFirstTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="local_first_", dir=str(ROOT / "data" / "logs")))
        self.data = self.tmp / "data"
        self.media = self.tmp / "media"
        (self.data / "crawler" / "works").mkdir(parents=True)
        self.media.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _work(self, key, ident, title):
        return {
            "key": key, "work_id": ident, "source": "pixiv", "title": title,
            "url": "https://www.pixiv.net/artworks/%s" % ident,
            "image": "%s.jpg" % key, "thumb": "%s.jpg" % key,
            "created_at": "2026-12-20 10:00:00",
        }

    # 1) 抓取阶段 deferred：不调用 Eagle 上传，立即可用本地缓存
    def test_crawl_deferred_writes_local_without_eagle(self):
        works = [self._work("a", "111", "A"), self._work("b", "222", "B")]
        called = {"upload": 0}
        messages = []
        def fake_source(*args, **kwargs):
            return works, [], "", ""
        def fake_progress(*args):
            if args:
                messages.append(str(args[-1]))
        def boom_upload(*args, **kwargs):
            called["upload"] += 1
            raise AssertionError("deferred 不应调用 upload_crawler_works")
        with mock.patch.object(crawler, "_crawl_pixiv_source", fake_source), \
             mock.patch.object(crawler, "crawl_artist_upload" if False else "_cleanup_unreferenced_images", return_value=[]), \
             mock.patch.object(eagle_media, "upload_crawler_works", boom_upload):
            result = crawler.crawl_artist(
                "pixiv_def1", {"pixiv": ["123"]}, safe_mode=False,
                data_dir=str(self.data), media_dir=str(self.media),
                incremental=False, eagle_upload=True, eagle_deferred=True,
                use_chrome_bridge=False, progress=fake_progress,
            )
        self.assertEqual(called["upload"], 0)
        self.assertTrue(result.get("eagle_pending"))
        self.assertTrue(result.get("eagle_deferred"))
        self.assertTrue(any("Eagle 后台入库中" in m for m in messages), messages)
        self.assertTrue(all(w.get("storage") == "local" for w in result["works"]))
        self.assertTrue(all(not w.get("eagle_item_id") for w in result["works"]))
        saved = json.loads((self.data / "crawler" / "works" / "pixiv_def1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(saved["works"]), 2)
        self.assertEqual(saved["eagle_pending"], True)

    # 2) best_effort：单件失败不回收已成功条目，也不丢失本地缓存；失败只记录、继续其余
    def test_best_effort_no_rollback(self):
        works = [self._work("a", "111", "A"), self._work("b", "222", "B c"), self._work("c", "333", "C")]
        (self.media / "a.jpg").write_bytes(b"aa")
        (self.media / "b.jpg").write_bytes(b"bb")
        (self.media / "c.jpg").write_bytes(b"cc")
        recycled = []
        errors = []
        calls = []
        fake_es = mock.Mock()
        fake_es.build_item.side_effect = lambda artist, work, **kw: {
            "id": "full_test_%s" % work["key"], "url": work.get("url", ""),
        }
        def fake_add(artist, work, path, folder_id, **kw):
            calls.append(work["key"])
            if work["key"] == "b":
                raise eagle_media.EagleMediaError(504, "eagle_timeout", "模拟入库超时")
            return {"item_id": "full_test_%s" % work["key"], "reused": False}
        with mock.patch.object(eagle_media, "_eagle_sync_module", return_value=fake_es), \
             mock.patch.object(eagle_media, "list_folder_items", return_value=[]), \
             mock.patch.object(eagle_media, "add_local_work_to_eagle", side_effect=fake_add), \
             mock.patch.object(eagle_media, "_recycle_broken_item", side_effect=lambda *a, **k: recycled.append(a[0])), \
             mock.patch.object(eagle_media, "has_thumbnail", return_value=False):
            out = eagle_media.upload_crawler_works(
                {"id": "pixiv_t", "name": "T", "platform": "pixiv"}, works, self.media,
                folder_id="MXFOLDER", base_url="http://127.0.0.1:8788",
                data_dir=self.data, best_effort=True, errors_out=errors,
            )
        self.assertEqual(calls, ["a", "b", "c"], "失败后应继续处理后续作品")
        self.assertEqual(recycled, [], "不得回收已成功的条目")
        self.assertEqual(len(out), 3)
        by_key = {w["key"]: w for w in out}
        self.assertTrue(by_key["a"]["image"].startswith("http://127.0.0.1:8788/api/eagle/media/full_test_a"))
        self.assertTrue(by_key["c"]["image"].startswith("http://"))
        self.assertEqual(by_key["b"]["image"], "b.jpg", "失败作品应保留本地路径")
        self.assertFalse(by_key["b"].get("eagle_item_id"))
        self.assertEqual(len(errors), 1)
        self.assertIn("模拟入库超时", errors[0])

    # 3) 非 best_effort：抛异常但同样不回收已成功条目
    def test_strict_failure_no_rollback(self):
        works = [self._work("a", "111", "A"), self._work("b", "222", "B")]
        (self.media / "a.jpg").write_bytes(b"aa")
        (self.media / "b.jpg").write_bytes(b"bb")
        recycled = []
        fake_es = mock.Mock()
        fake_es.build_item.side_effect = lambda artist, work, **kw: {"id": "full_test_%s" % work["key"]}
        def fake_add(artist, work, path, folder_id, **kw):
            if work["key"] == "b":
                raise eagle_media.EagleMediaError(504, "eagle_timeout", "超时")
            return {"item_id": "full_test_a", "reused": False}
        with mock.patch.object(eagle_media, "_eagle_sync_module", return_value=fake_es), \
             mock.patch.object(eagle_media, "list_folder_items", return_value=[]), \
             mock.patch.object(eagle_media, "add_local_work_to_eagle", side_effect=fake_add), \
             mock.patch.object(eagle_media, "_recycle_broken_item", side_effect=lambda *a, **k: recycled.append(a[0])):
            with self.assertRaises(eagle_media.EagleMediaError):
                eagle_media.upload_crawler_works(
                    {"id": "pixiv_t", "name": "T", "platform": "pixiv"}, works, self.media,
                    folder_id="MXFOLDER", base_url="http://127.0.0.1:8788",
                    data_dir=self.data, best_effort=False,
                )
        self.assertEqual(recycled, [])

    # 4) 画廊合并：Eagle 已有作品 + 本地待入库（eid 空） + Eagle 索引漏掉但磁盘可读的作品
    def test_annotate_gallery_merges_local_and_disk(self):
        eagle_items = [{"key": "e1", "eagle_item_id": "e1", "title": "Eagle 1", "url": "https://www.pixiv.net/artworks/1", "source": "eagle"}]
        crawler_works = [
            {"key": "p0", "eagle_item_id": "e1", "source": "pixiv", "url": "https://www.pixiv.net/artworks/1",
             "album_id": "pixiv_1", "album_index": 0, "album_count": 2, "is_album": True, "title": "1"},
            {"key": "p1", "eagle_item_id": "e2", "source": "pixiv", "url": "https://www.pixiv.net/artworks/1",
             "album_id": "pixiv_1", "album_index": 1, "album_count": 2, "is_album": True, "title": "1"},
            {"key": "p2", "eagle_item_id": "", "source": "pixiv", "url": "https://www.pixiv.net/artworks/2",
             "title": "本地待入库", "image": "images/crawler/pixiv_x/p2.png", "thumb": "images/crawler/pixiv_x/p2.png", "width": 10, "height": 20},
        ]
        fake_api = mock.Mock()
        fake_api.local_fallback_media.return_value = None
        def resolve(eid, kind, data_dir=None):
            return Path("x") if eid == "e2" else None
        fake_api.resolve_media_file.side_effect = resolve
        fake_api.media_url.side_effect = lambda eid, kind, base: "http://h/api/eagle/media/%s?kind=%s" % (eid, kind)
        fake_api.has_thumbnail.return_value = False
        with mock.patch.object(server, "eagle_media_api", fake_api):
            out = server.annotate_eagle_gallery(eagle_items, crawler_works, data_dir=self.data, base_url="http://h")
        keys = [w.get("key") for w in out]
        self.assertIn("e2", keys, "Eagle 索引漏掉但磁盘可读的作品应补回")
        self.assertIn("p2", keys, "本地待入库作品应出现在 Eagle 画廊")
        by_key = {w["key"]: w for w in out}
        self.assertEqual(by_key["e2"]["from_local_cache"], True)
        self.assertIn("pixiv_1", by_key["e2"].get("album_id", ""))
        self.assertEqual(by_key["p2"]["image"], "images/crawler/pixiv_x/p2.png")
        self.assertEqual(by_key["p2"]["storage"], "local")

    # 5) server retry 部分成功：1 件入 Eagle、1 件失败 → pending 保留，不丢成功项
    def test_retry_partial_success_keeps_pending(self):
        # 直接测试 upload_crawler_works 部分成功输出 + 本地/远程判定逻辑（与 _retry_one_eagle 一致）
        works = [self._work("a", "111", "A"), self._work("b", "222", "B")]
        (self.media / "a.jpg").write_bytes(b"aa")
        (self.media / "b.jpg").write_bytes(b"bb")
        fake_es = mock.Mock()
        fake_es.build_item.side_effect = lambda artist, work, **kw: {"id": "full_test_%s" % work["key"]}
        def fake_add(artist, work, path, folder_id, **kw):
            if work["key"] == "b":
                raise eagle_media.EagleMediaError(504, "eagle_timeout", "超时")
            return {"item_id": "full_test_a", "reused": False}
        errs = []
        with mock.patch.object(eagle_media, "_eagle_sync_module", return_value=fake_es), \
             mock.patch.object(eagle_media, "list_folder_items", return_value=[]), \
             mock.patch.object(eagle_media, "add_local_work_to_eagle", side_effect=fake_add), \
             mock.patch.object(eagle_media, "_recycle_broken_item") as recycle, \
             mock.patch.object(eagle_media, "has_thumbnail", return_value=False):
            out = eagle_media.upload_crawler_works(
                {"id": "pixiv_t", "name": "T", "platform": "pixiv"}, works, self.media,
                folder_id="MXFOLDER", base_url="http://127.0.0.1:8788",
                data_dir=self.data, best_effort=True, errors_out=errs,
            )
        pending = [w for w in out if not str(w.get("image", "")).startswith(("http://", "https://"))]
        done = [w for w in out if str(w.get("image", "")).startswith(("http://", "https://"))]
        self.assertEqual(len(pending), 1)
        self.assertEqual(len(done), 1)
        self.assertEqual(errs[0].count("超时"), 1)
        recycle.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
