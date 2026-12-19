# -*- coding: utf-8 -*-
"""共享写锁 + 三路字段合并 + curate 保留分类字段 的隔离回归测试。

运行： python -X utf8 tools/test_curated_lock.py -v
不访问网络、不调用 DSH、不碰真实 data（sync/curate 集成用例都在临时目录副本上）。
"""
import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(ROOT / "app"), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from curated_lock import (  # noqa: E402
    CuratedLock,
    CuratedLockCancelled,
    CuratedLockTimeout,
    acquire,
)
import curate  # noqa: E402
import sync_all  # noqa: E402


def _rmtree(path):
    for _ in range(8):
        try:
            shutil.rmtree(str(path))
            return
        except OSError:
            time.sleep(0.15)


class CuratedLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="artist_lock_test_"))
        self.addCleanup(_rmtree, self.tmp)
        self.target = self.tmp / "curated" / "artists.json"
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_text('{"artists": []}', encoding="utf-8")

    def test_reentrant_and_cross_thread_mutex(self):
        lock1 = acquire(curated_file=self.target, timeout=2.0)
        lock2 = acquire(curated_file=self.target, timeout=0.2)  # 同线程可重入
        self.assertTrue(lock1.held and lock2.held)
        result = {}

        def worker():
            t0 = time.monotonic()
            try:
                lk = acquire(curated_file=self.target, timeout=2.0)
                result["elapsed"] = time.monotonic() - t0
                result["ok"] = True
                lk.release()
            except Exception as exc:  # pragma: no cover
                result["error"] = repr(exc)

        th = threading.Thread(target=worker)
        th.start()
        time.sleep(0.28)
        self.assertNotIn("ok", result, "同进程其它线程不得越过共享锁")
        lock2.release()  # 只释放一层，仍持有
        time.sleep(0.15)
        self.assertNotIn("ok", result, "重入计数未归零时锁应仍被持有")
        lock1.release()
        th.join(3.0)
        self.assertFalse(th.is_alive())
        self.assertTrue(result.get("ok"), result)
        self.assertGreaterEqual(result.get("elapsed", 0), 0.35)
        # 释放后可再次获取
        lk3 = acquire(curated_file=self.target, timeout=0.5)
        self.assertTrue(lk3.held)
        lk3.release()

    def test_timeout_and_cancel(self):
        holder = acquire(curated_file=self.target, timeout=2.0)
        holder_ready = threading.Event()
        # 占住锁的线程本身不用；由主线程持有时子线程 acquire 会阻塞。
        result = {}

        def waiter():
            try:
                acquire(curated_file=self.target, timeout=0.2)
                result["got"] = True
            except CuratedLockTimeout:
                result["timeout"] = True

        th = threading.Thread(target=waiter)
        th.start()
        th.join(2.0)
        self.assertTrue(result.get("timeout"), result)
        lk = CuratedLock(curated_file=self.target)
        self.assertFalse(lk.acquire(timeout=0.3, cancel=lambda: True))
        with self.assertRaises(CuratedLockCancelled):
            acquire(curated_file=self.target, timeout=1.0, cancel=lambda: True)
        timed_out = {}

        def timeout_waiter():
            try:
                acquire(curated_file=self.target, timeout=0.15)
                timed_out["got"] = True
            except CuratedLockTimeout:
                timed_out["timeout"] = True

        th2 = threading.Thread(target=timeout_waiter)
        th2.start()
        th2.join(2.0)
        self.assertTrue(timed_out.get("timeout"), timed_out)
        holder.release()
        got = acquire(curated_file=self.target, timeout=0.5)
        got.release()
        self.assertFalse(holder_ready.is_set())

    def test_cross_process_mutex(self):
        code = (
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "from curated_lock import acquire, CuratedLockTimeout\n"
            "try:\n"
            "    lk = acquire(curated_file=%r, timeout=0.25)\n"
            "    print('ACQUIRED')\n"
            "    lk.release()\n"
            "except CuratedLockTimeout:\n"
            "    print('TIMEOUT')\n"
        ) % (str(ROOT / "app"), str(self.target))
        holder = acquire(curated_file=self.target, timeout=2.0)
        p1 = subprocess.run([sys.executable, "-X", "utf8", "-c", code],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual(p1.stdout.strip(), "TIMEOUT", p1.stderr)
        holder.release()
        p2 = subprocess.run([sys.executable, "-X", "utf8", "-c", code],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual(p2.stdout.strip(), "ACQUIRED", p2.stderr)
        # 子进程退出后锁目录保留锁文件，但不残留占用
        again = acquire(curated_file=self.target, timeout=0.5)
        again.release()


class SyncMergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sync_merge_test_"))
        self.addCleanup(_rmtree, self.tmp)
        self.curated = self.tmp / "curated" / "artists.json"
        self.mirror = self.tmp / "imported" / "artists.json"
        self.curated.parent.mkdir(parents=True, exist_ok=True)
        self.mirror.parent.mkdir(parents=True, exist_ok=True)

    def _base_artists(self):
        return [
            {
                "id": "a", "name": "A", "bio": "旧简介", "avatar": "old_a.jpg",
                "location": "旧地", "main_tag": "未分类", "category": "未分类",
                "categories": ["未分类"], "sub_tags": [], "tags": ["旧标签"],
                "style_tags": ["旧风格"], "notes_note": "旧备注", "eagle_folder_id": "F0",
                "stats": {"following": 1},
                "representative_works": [{"image": "a1.jpg", "title": "旧标题", "likes": 1, "eagle_item_id": "E1"}],
                "last_updated": "t0",
            },
            {
                "id": "b", "name": "B", "bio": "B旧简介", "avatar": "old_b.jpg",
                "location": "B旧地", "main_tag": "未分类", "category": "未分类",
                "categories": ["未分类"], "sub_tags": [], "tags": ["B旧"], "stats": {"following": 1},
                "representative_works": [{"image": "b1.jpg", "title": "B旧作", "likes": 1}],
                "last_updated": "t0",
            },
            {
                "id": "c", "name": "C", "bio": "C旧简介", "avatar": "old_c.jpg",
                "main_tag": "未分类", "category": "未分类", "categories": ["未分类"],
                "sub_tags": [], "stats": {"following": 1}, "last_updated": "t0",
            },
            {
                "id": "d", "name": "D", "bio": "D旧简介", "avatar": "old_d.jpg",
                "main_tag": "插画师", "category": "插画师", "categories": ["插画师", "自定义"],
                "sub_tags": ["原创", "日系"], "classified_by": "dsh", "classified_at": "2026-12-19T00:00:00+08:00",
                "classification": {"run_id": "old", "reason": "旧"}, "folder_id": "F-D",
                "stats": {"following": 1}, "last_updated": "t0",
            },
        ]

    def _refreshed(self, base):
        out = {}
        for a in base:
            r = copy.deepcopy(a)
            r["bio"] = "刷新简介-" + r["id"]
            r["avatar"] = "new_" + r["id"] + ".jpg"
            r["location"] = "新地-" + r["id"]
            r["stats"] = {"following": 2}
            r["last_updated"] = "t1"
            if r["id"] == "d":
                continue  # d 本次未刷新，用于验证未刷新记录原样保留
            if r["id"] == "a":
                r["tags"] = ["刷新标签"]
                r["style_tags"] = ["刷新风格"]
                r["notes_note"] = "刷新备注"
                r["main_tag"] = "插画师"
                r["representative_works"] = [{"image": "a1.jpg", "title": "新标题", "likes": 99, "eagle_item_id": "E1"}]
                r["raw_import"] = {"xsec_token": "new-token"}
            out[r["id"]] = r
        return out

    def test_merge_fields_preserves_concurrent_and_deleted(self):
        base = self._base_artists()
        baseline_by_id = {a["id"]: copy.deepcopy(a) for a in base}
        refreshed = self._refreshed(base)
        # 并发写者：DSH 分类了 a；用户改了 a 的 location/notes/folder/作品、b 的 bio/收藏；
        # 删除了 c；新增了 e。
        latest_a = copy.deepcopy(base[0])
        latest_a.update({
            "location": "用户改的地",
            "notes_note": "用户新备注",
            "folder_id": "F-A",
            "eagle_folder_id": "EF-A",
            "main_tag": "插画师", "category": "插画师",
            "categories": ["插画师", "我的自定义分类"],
            "sub_tags": ["原创", "日系"],
            "classified_by": "dsh", "classified_at": "2026-12-19T10:00:00+08:00",
            "classification": {"run_id": "run-x", "reason": "并发分类", "custom": 1},
            "representative_works": [{"image": "a1.jpg", "title": "用户改的标题", "likes": 5, "eagle_item_id": "E1"}],
        })
        latest_b = copy.deepcopy(base[1])
        latest_b.update({
            "bio": "用户并发改的B简介", "is_favorite": True, "notes_note": "B用户备注",
            "main_tag": "穿搭", "category": "穿搭", "categories": ["穿搭", "手作分享"],
            "sub_tags": [], "classified_by": "manual", "classified_at": "2026-12-19T09:00:00+08:00",
        })
        latest_d = copy.deepcopy(base[3])
        new_e = {"id": "e", "name": "E并发新增", "bio": "new", "main_tag": "未分类", "category": "未分类",
                 "categories": ["未分类"], "sub_tags": [], "stats": {"following": 0}, "last_updated": "tE"}
        latest_doc = {"meta": {"version": 7, "keep": "meta"}, "artists": [latest_a, latest_b, latest_d, new_e]}
        before_latest = copy.deepcopy(latest_doc)
        before_base = copy.deepcopy(baseline_by_id)
        before_ref = copy.deepcopy(refreshed)
        before_latest_doc = latest_doc

        merged, stats = sync_all.merge_refresh_into_latest(latest_doc, baseline_by_id, refreshed)

        # 输入对象未被修改
        self.assertEqual(latest_doc, before_latest_doc)
        self.assertEqual(baseline_by_id, before_base)
        self.assertEqual(refreshed, before_ref)
        by = {a["id"]: a for a in merged["artists"]}
        self.assertEqual([a["id"] for a in merged["artists"]], ["a", "b", "d", "e"])
        self.assertNotIn("c", by, "同步期间被删除的 c 不得复活")
        self.assertEqual(merged["meta"], {"version": 7, "keep": "meta"}, "其它顶层字段保留")
        self.assertEqual(stats["deleted_ids"], ["c"])
        self.assertEqual(stats["merged_ids"], ["a", "b"])

        a = by["a"]
        # DSH 分类字段、分类元数据、用户并发字段全部保留
        self.assertEqual(a["main_tag"], "插画师")
        self.assertEqual(a["category"], "插画师")
        self.assertEqual(a["categories"], ["插画师", "我的自定义分类"])
        self.assertEqual(a["sub_tags"], ["原创", "日系"])
        self.assertEqual(a["classified_by"], "dsh")
        self.assertEqual(a["classification"], {"run_id": "run-x", "reason": "并发分类", "custom": 1})
        self.assertEqual(a["notes_note"], "用户新备注")
        self.assertEqual(a["folder_id"], "F-A")
        self.assertEqual(a["eagle_folder_id"], "EF-A")
        self.assertEqual(a["location"], "用户改的地")
        self.assertEqual(a["representative_works"], [{"image": "a1.jpg", "title": "用户改的标题", "likes": 5, "eagle_item_id": "E1"}])
        # 刷新字段应用（最新盘仍等于基线）
        self.assertEqual(a["bio"], "刷新简介-a")
        self.assertEqual(a["avatar"], "new_a.jpg")
        self.assertEqual(a["stats"], {"following": 2})
        self.assertEqual(a["last_updated"], "t1")
        self.assertEqual(a.get("raw_import"), {"xsec_token": "new-token"})
        # 受保护的 tags/style_tags 不被刷新覆盖
        self.assertEqual(a["tags"], ["旧标签"])
        self.assertEqual(a["style_tags"], ["旧风格"])
        # 非受保护字段被用户并发改过 → 保留最新值并记录
        self.assertEqual(a["location"], "用户改的地")
        self.assertIn("a.location", stats["kept_user_fields"])

        b = by["b"]
        self.assertEqual(b["bio"], "用户并发改的B简介", "非受保护字段被并发改动时不得覆盖")
        self.assertIn("b.bio", stats["kept_user_fields"])
        self.assertEqual(b["main_tag"], "穿搭")
        self.assertEqual(b["category"], "穿搭")
        self.assertEqual(b["categories"], ["穿搭", "手作分享"])
        self.assertEqual(b["is_favorite"], True)
        self.assertEqual(b["notes_note"], "B用户备注")
        self.assertEqual(b["classified_by"], "manual")
        self.assertEqual(b["stats"], {"following": 2})
        self.assertEqual(b["avatar"], "new_b.jpg")
        self.assertEqual(b["last_updated"], "t1")

        d = by["d"]
        self.assertEqual(d["main_tag"], "插画师")
        self.assertEqual(d["sub_tags"], ["原创", "日系"])
        self.assertEqual(d["classified_by"], "dsh")
        self.assertEqual(d["folder_id"], "F-D")
        self.assertEqual(d["bio"], "D旧简介", "本次未成功刷新的 d 应保持原样")
        self.assertEqual(by["e"]["bio"], "new", "并发新增的 e 保留")

        # 镜像：a/b 替换为合并后的 curated 记录，c 删除，f 保留；原 mirror 不被修改。
        mirror_doc = {"updated_at": "old", "meta": {"m": 1}, "artists": [
            {"id": "a", "name": "mirror-a"}, {"id": "b", "name": "mirror-b"},
            {"id": "c", "name": "mirror-c"}, {"id": "f", "name": "mirror-f"},
        ]}
        before_mirror = copy.deepcopy(mirror_doc)
        new_mirror, changed = sync_all.merge_refresh_into_mirror(
            mirror_doc, merged["artists"], refreshed_ids=list(refreshed), deleted_ids=stats["deleted_ids"]
        )
        self.assertTrue(changed)
        self.assertEqual(mirror_doc, before_mirror)
        self.assertEqual(new_mirror["meta"], {"m": 1})
        mids = [x["id"] for x in new_mirror["artists"]]
        self.assertEqual(mids, ["a", "b", "f"])
        self.assertEqual(new_mirror["artists"][0]["main_tag"], "插画师")
        self.assertEqual(new_mirror["artists"][0]["bio"], "刷新简介-a")
        self.assertEqual(new_mirror["artists"][1]["bio"], "用户并发改的B简介")
        self.assertEqual(new_mirror["artists"][2], {"id": "f", "name": "mirror-f"})

        # 幂等：再次用同一份（已应用）结果合并，不会把已应用的刷新字段当作冲突覆盖。
        merged2, stats2 = sync_all.merge_refresh_into_latest(merged, baseline_by_id, refreshed)
        by2 = {a["id"]: a for a in merged2["artists"]}
        self.assertEqual(by2["a"]["bio"], "刷新简介-a")
        self.assertEqual(by2["a"]["location"], "用户改的地")
        self.assertEqual(by2["b"]["bio"], "用户并发改的B简介")
        self.assertEqual(by2["a"]["main_tag"], "插画师")

    def test_sync_main_end_to_end_and_mirror(self):
        base = self._base_artists()
        for a in base:
            a["platform"] = "pixiv"
            a["profile_url"] = "https://www.pixiv.net/users/" + a["id"]
        self.curated.write_text(json.dumps({"meta": {"version": 1}, "artists": base}, ensure_ascii=False, indent=2), encoding="utf-8")
        mirror_init = {"updated_at": "old", "artists": [
            {"id": "a", "name": "m-a"}, {"id": "b", "name": "m-b"},
            {"id": "c", "name": "m-c"}, {"id": "f", "name": "m-f"},
        ]}
        self.mirror.write_text(json.dumps(mirror_init, ensure_ascii=False, indent=2), encoding="utf-8")
        refreshed = self._refreshed(base)
        fallback = {a["id"]: a for a in base}
        concurrent_done = {"flag": False}
        pipeline = {}

        def fake_refresh(artist, source):
            aid = artist["id"]
            pipeline.setdefault("ids", []).append(aid)
            if aid == "b" and not concurrent_done["flag"]:
                concurrent_done["flag"] = True
                # 模拟用户/DSH 在抓取期间写 curated：分类 b、改 b 简介、删 c、新增 e。
                latest = json.loads(self.curated.read_text(encoding="utf-8"))
                la = {x["id"]: x for x in latest["artists"]}
                la["b"].update({"bio": "用户并发B简介", "main_tag": "插画师", "category": "插画师",
                                "categories": ["插画师", "自定义"], "sub_tags": ["原创", "日系"],
                                "classified_by": "dsh", "classified_at": "2026-12-19T11:00:00+08:00",
                                "classification": {"run_id": "concurrent-1", "reason": "并发分类"}})
                latest["artists"] = [x for x in latest["artists"] if x["id"] != "c"]
                latest["artists"].append({"id": "e", "name": "并发新增", "bio": "new", "platform": "pixiv",
                                          "main_tag": "未分类", "category": "未分类", "categories": ["未分类"],
                                          "sub_tags": [], "stats": {"following": 0}})
                self.curated.write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8")
            return copy.deepcopy(refreshed.get(aid, fallback[aid]))

        fake_importers = types.SimpleNamespace(ImportFailure=type("ImportFailure", (Exception,), {}))

        out = io.StringIO()
        with mock.patch.object(sync_all, "CURATED_FILE", self.curated), \
                mock.patch.object(sync_all, "MIRROR_FILE", self.mirror), \
                mock.patch.object(sync_all, "MEDIA_DIR", self.tmp / "images"), \
                mock.patch.object(sync_all, "importers", fake_importers), \
                mock.patch.object(sync_all, "refresh_artist", fake_refresh), \
                mock.patch.object(sync_all, "PIXIV_DELAY_SECONDS", 0.0), \
                mock.patch.object(sync_all, "TWITTER_DELAY_SECONDS", 0.0), \
                contextlib.redirect_stdout(out):
            rc = sync_all.main(["--source", "pixiv"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(pipeline.get("ids"), ["a", "b", "c", "d"])
        doc = json.loads(self.curated.read_text(encoding="utf-8"))
        by = {a["id"]: a for a in doc["artists"]}
        self.assertEqual(sorted(by), ["a", "b", "d", "e"], "c 不得复活，d/e 保留")
        self.assertEqual(by["a"]["bio"], "刷新简介-a")
        self.assertEqual(by["a"]["avatar"], "new_a.jpg")
        self.assertEqual(by["a"]["main_tag"], "未分类", "未分类且未刷新的分类字段不动")
        # b 的用户并发分类与简介保留；刷新字段 stats/avatar 应用
        self.assertEqual(by["b"]["bio"], "用户并发B简介")
        self.assertEqual(by["b"]["main_tag"], "插画师")
        self.assertEqual(by["b"]["sub_tags"], ["原创", "日系"])
        self.assertEqual(by["b"]["classification"]["run_id"], "concurrent-1")
        self.assertEqual(by["b"]["stats"], {"following": 2})
        self.assertEqual(by["b"]["avatar"], "new_b.jpg")
        # 被删 c 不复活；d 未刷新保持；e 新增保留
        self.assertNotIn("c", by)
        self.assertEqual(by["d"]["main_tag"], "插画师")
        self.assertEqual(by["d"]["folder_id"], "F-D")
        self.assertEqual(by["d"]["bio"], "D旧简介")
        self.assertEqual(by["e"]["bio"], "new")
        # 镜像更新为合并后的 curated，c 移除，f 保留
        mir = json.loads(self.mirror.read_text(encoding="utf-8"))
        mby = {x["id"]: x for x in mir["artists"]}
        self.assertEqual(sorted(mby), ["a", "b", "f"])
        self.assertEqual(mby["a"]["bio"], "刷新简介-a")
        self.assertEqual(mby["b"]["bio"], "用户并发B简介")
        self.assertEqual(mby["b"]["main_tag"], "插画师")
        self.assertEqual(mby["f"], {"id": "f", "name": "m-f"})
        # 备份/锁文件在临时目录，不碰真实 data
        self.assertTrue((self.curated.parent / "artists.json.bak").is_file())
        self.assertIn("写回合并", out.getvalue())

    def test_sync_main_lock_timeout_no_write(self):
        base = self._base_artists()
        for a in base:
            a["platform"] = "pixiv"
            a["profile_url"] = "https://www.pixiv.net/users/" + a["id"]
        self.curated.write_text(json.dumps({"meta": {"version": 1}, "artists": base}, ensure_ascii=False, indent=2), encoding="utf-8")
        self.mirror.write_text(json.dumps({"updated_at": "old", "artists": [{"id": "a", "name": "m-a"}]}, ensure_ascii=False, indent=2), encoding="utf-8")
        refreshed = self._refreshed(base)
        fallback = {a["id"]: a for a in base}
        before_cur = self.curated.read_bytes()
        before_mir = self.mirror.read_bytes()
        acquired = threading.Event()
        release = threading.Event()
        holder = {}

        def hold_lock():
            lk = acquire(curated_file=self.curated, timeout=2.0)
            holder["lock"] = lk
            acquired.set()
            release.wait(10.0)
            lk.release()

        th = threading.Thread(target=hold_lock)
        th.start()
        self.assertTrue(acquired.wait(2.0))

        def fake_refresh(artist, source):
            return copy.deepcopy(refreshed.get(artist["id"], fallback[artist["id"]]))

        fake_importers = types.SimpleNamespace(ImportFailure=type("ImportFailure", (Exception,), {}))

        out = io.StringIO()
        try:
            with mock.patch.object(sync_all, "CURATED_FILE", self.curated), \
                    mock.patch.object(sync_all, "MIRROR_FILE", self.mirror), \
                    mock.patch.object(sync_all, "MEDIA_DIR", self.tmp / "images"), \
                    mock.patch.object(sync_all, "importers", fake_importers), \
                    mock.patch.object(sync_all, "refresh_artist", fake_refresh), \
                    mock.patch.object(sync_all, "PIXIV_DELAY_SECONDS", 0.0), \
                    mock.patch.object(sync_all, "TWITTER_DELAY_SECONDS", 0.0), \
                    mock.patch.object(sync_all, "SYNC_CURATED_LOCK_TIMEOUT", 0.3), \
                    contextlib.redirect_stdout(out):
                rc = sync_all.main(["--source", "pixiv"])
        finally:
            release.set()
            th.join(3.0)
        self.assertEqual(rc, 1, out.getvalue())
        self.assertEqual(self.curated.read_bytes(), before_cur, "持锁超时不得写 curated")
        self.assertEqual(self.mirror.read_bytes(), before_mir, "持锁超时不得写镜像")
        self.assertIn("超时", out.getvalue())


class CurateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="curate_test_"))
        self.addCleanup(_rmtree, self.tmp)
        self.data = self.tmp / "data"
        (self.data / "curated").mkdir(parents=True, exist_ok=True)
        (self.data / "imported").mkdir(parents=True, exist_ok=True)

    def test_preserve_existing_fields_unit(self):
        old = {
            "id": "x", "main_tag": "插画师", "category": "插画师",
            "categories": ["插画师", "自定义分类"], "sub_tags": ["原创", "日系"],
            "classified_by": "dsh", "classified_at": "2026-12-19T10:00:00+08:00",
            "classification": {"run_id": "r1", "reason": "理由", "confidence": 0.9},
            "notes_note": "用户备注", "folder_id": "F1", "is_favorite": True, "is_pinned": False,
            "eagle_folder_id": "EF1", "crawler_targets": [], "custom_links": [],
            "tags": ["人工标签"], "style_tags": ["人工风格"],
        }
        new = {"id": "x", "main_tag": "未分类", "category": "未分类", "categories": ["未分类"],
               "sub_tags": [], "tags": [], "style_tags": []}
        curate._preserve_existing(new, old, editable={"tags", "style_tags", "main_tag", "notes_note", "category", "categories", "eagle_folder_id"})
        self.assertEqual(new["main_tag"], "插画师")
        self.assertEqual(new["category"], "插画师")
        self.assertEqual(new["categories"], ["插画师", "自定义分类"])
        self.assertEqual(new["sub_tags"], ["原创", "日系"])
        self.assertEqual(new["classified_by"], "dsh")
        self.assertEqual(new["classified_at"], "2026-12-19T10:00:00+08:00")
        self.assertEqual(new["classification"], {"run_id": "r1", "reason": "理由", "confidence": 0.9})
        self.assertEqual(new["notes_note"], "用户备注")
        self.assertEqual(new["folder_id"], "F1")
        self.assertEqual(new["is_favorite"], True)
        self.assertEqual(new["is_pinned"], False)
        self.assertEqual(new["eagle_folder_id"], "EF1")
        self.assertEqual(new["tags"], ["人工标签"])
        self.assertEqual(new["style_tags"], ["人工风格"])

        # 空 sub_tags 也是有效的人工/DSH值（如非插画师 / 待补标），必须保留。
        old2 = {"id": "y", "main_tag": "穿搭", "category": "穿搭", "categories": ["穿搭"],
                "sub_tags": [], "classified_by": "dsh", "classified_at": "t", "classification": {"run_id": "r2"}}
        new2 = {"id": "y", "main_tag": "未分类", "category": "未分类", "categories": ["未分类"], "sub_tags": []}
        curate._preserve_existing(new2, old2, editable={"main_tag", "category", "categories"})
        self.assertEqual(new2["main_tag"], "穿搭")
        self.assertEqual(new2["category"], "穿搭")
        self.assertEqual(new2["categories"], ["穿搭"])
        self.assertEqual(new2["sub_tags"], [])
        self.assertEqual(new2["classified_by"], "dsh")
        self.assertEqual(new2["classified_at"], "t")
        self.assertEqual(new2["classification"], {"run_id": "r2"})

    def test_curate_rebuild_preserves_dsh_fields_and_lock_timeout(self):
        # 复制 raw + curated + mirror 到临时目录；在副本里模拟 2 位已分类画师。
        shutil.copytree(ROOT / "data" / "raw", self.data / "raw")
        src_cur = ROOT / "data" / "curated" / "artists.json"
        doc = json.loads(src_cur.read_text(encoding="utf-8"))
        before_map = {a["id"]: a for a in doc["artists"] if isinstance(a, dict)}
        targets = ["pixiv_31874437", "xhs_65c3bf18000000001101456c"]
        for aid in targets:
            artist = before_map.get(aid)
            if artist is None:
                self.skipTest("当前 curated 缺少预期初始画师 %s" % aid)
            artist.update({
                "main_tag": "插画师", "category": "插画师",
                "categories": ["插画师", "特别关注"],
                "sub_tags": ["原创", "日系", "厚涂"],
                "classified_by": "dsh", "classified_at": "2026-12-19T12:00:00+08:00",
                "classification": {"run_id": "curate-test", "reason": "保留测试", "confidence": 0.8},
                "notes_note": "用户保留备注", "folder_id": "F-KEEP",
            })
        expected = {aid: copy.deepcopy(before_map[aid]) for aid in targets}
        (self.data / "curated" / "artists.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        if (ROOT / "data" / "imported" / "artists.json").is_file():
            shutil.copyfile(ROOT / "data" / "imported" / "artists.json", self.data / "imported" / "artists.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = curate.main(["--data-dir", str(self.data), "--quiet"])
        self.assertEqual(rc, 0, out.getvalue()[-2000:])
        rebuilt = json.loads((self.data / "curated" / "artists.json").read_text(encoding="utf-8"))
        after = {a["id"]: a for a in rebuilt["artists"]}
        for aid in targets:
            self.assertIn(aid, after, "初始画师重建后应仍存在")
            for key in ("main_tag", "category", "categories", "sub_tags", "classified_by",
                        "classified_at", "classification", "notes_note", "folder_id"):
                self.assertEqual(after[aid].get(key), expected[aid].get(key),
                                 "%s 的 %s 未被 curate 保留" % (aid, key))

        # 持共享锁时 curate 等待超时 → 返回 1 且不写 curated。
        before_bytes = (self.data / "curated" / "artists.json").read_bytes()
        acquired = threading.Event()
        release = threading.Event()
        holder = {}

        def hold():
            lk = acquire(curated_file=curate.CURATED, timeout=2.0)
            holder["lock"] = lk
            acquired.set()
            release.wait(10.0)
            lk.release()

        th = threading.Thread(target=hold)
        th.start()
        self.assertTrue(acquired.wait(2.0))
        out2 = io.StringIO()
        old_timeout = curate.CURATE_LOCK_TIMEOUT
        try:
            curate.CURATE_LOCK_TIMEOUT = 0.3
            with contextlib.redirect_stdout(out2):
                rc2 = curate.main(["--data-dir", str(self.data), "--quiet"])
        finally:
            curate.CURATE_LOCK_TIMEOUT = old_timeout
            release.set()
            th.join(3.0)
        self.assertEqual(rc2, 1, out2.getvalue())
        self.assertEqual((self.data / "curated" / "artists.json").read_bytes(), before_bytes, "持锁超时不得写 curated")
        self.assertIn("超时", out2.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
