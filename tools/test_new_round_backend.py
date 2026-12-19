# -*- coding: utf-8 -*-
"""第三轮回归：DSH 手动优先保护 + 逐平台抓取 / 自由标签 / Eagle / 删除 API 契约。

全部运行在隔离 data 副本与临时端口 8813（避开真实 8788 及其它测试端口）；
不写真实 data / imported / folders / 设置，不调用真实 DSH、不访问真实爬虫或 Eagle API。
运行： python -X utf8 tools/test_new_round_backend.py -v
"""
import contextlib
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
APP_DIR = ROOT / "app"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import test_taxonomy_api as tax  # noqa: E402
import dsh_classify as dc  # noqa: E402

MOCK = str(TOOLS_DIR / "dsh_classify_mock.py")
PATCH = str(TOOLS_DIR / "dsh_classifier_patch.yml")
PORT_START = 8813
PORT_END = 8825

LAUNCHER_TEMPLATE = '''# -*- coding: utf-8 -*-
import sys, time
APP_DIR = __APP_DIR__
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)
import server

class FakeCrawler:
    def crawl_artist(self, artist_id, targets, safe_mode=True, data_dir="", media_dir="", progress=None, only_platform=None):
        time.sleep(1.2)
        if callable(progress):
            try:
                progress("fetch", 1, 1, "mock 抓取完成")
            except Exception:
                pass
        sources = {p: {"count": 1 if p == only_platform else 0} for p in server.CRAWLER_PLATFORMS}
        return {"works": [], "sources": sources, "errors": [], "mock": True}

server._crawler_module = lambda: FakeCrawler()
if __name__ == "__main__":
    raise SystemExit(server.main(sys.argv[1:]))
'''


def _copy_images(media_dir, src_images, names):
    for i, name in enumerate(names):
        shutil.copyfile(src_images[i % len(src_images)], str(media_dir / name))


def _make_artist(aid, main="未分类", img="a1.jpg", sub_tags=None, **extra):
    a = {
        "id": aid,
        "name": "夹具-" + aid,
        "bio": "测试夹具画师。" + aid,
        "tags": [],
        "style_tags": [],
        "representative_works": [
            {"image": "images/" + img, "title": "作品1-" + aid, "tags": ["原创", "插画"]},
            {"image": "images/" + img, "title": "作品2-" + aid, "tags": ["插画"]},
        ],
        "avatar": "images/" + img,
        "main_tag": main,
        "category": main,
        "categories": [main],
        "sub_tags": list(sub_tags or []),
    }
    a.update(extra)
    return a


def _img_files():
    found = []
    for pat in ("data/images/imported/*/work_*.jpg", "data/images/**/*.jpg", "data/images/**/*.png"):
        for p in sorted(glob.glob(str(ROOT / pat))):
            if os.path.isfile(p) and os.path.getsize(p) > 1000 and p not in found:
                found.append(p)
        if len(found) >= 10:
            break
    return found


class DshManualProtectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src_images = _img_files()
        assert cls.src_images, "找不到可用于夹具的真实图片（只读）"

    def setUp(self):
        dc.reset_config()
        self.base = Path(tempfile.mkdtemp(prefix="new_round_dsh_"))
        self.data = self.base / "data"
        self.media = self.data / "images"
        self.runs = self.base / "logs"
        self.media.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        self.curated = self.data / "curated"
        self.curated.mkdir(parents=True, exist_ok=True)
        self.artists_path = self.curated / "artists.json"
        _copy_images(self.media, self.src_images, ["a1.jpg", "a2.jpg", "a3.jpg", "a4.jpg"])
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            s = dc.status()
            if s.get("running"):
                dc.cancel()
                time.sleep(0.2)
        except Exception:
            pass
        dc.reset_config()
        for _ in range(10):
            try:
                shutil.rmtree(str(self.base))
                return
            except OSError:
                time.sleep(0.2)

    def _write_artists(self, artists):
        doc = {"artists": artists, "meta": {"source": "new-round-fixture", "version": 3}}
        self.artists_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    def _artists(self):
        doc = json.loads(self.artists_path.read_text(encoding="utf-8"))
        return {a["id"]: a for a in doc["artists"]}

    @contextlib.contextmanager
    def _env(self, plan):
        env = {
            "DSH_MOCK_SCENARIO": "valid",
            "DSH_MOCK_PLAN": json.dumps(plan, ensure_ascii=False),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("DSH_CLI_PATH", "DSH_CLI", "DSH_CLASSIFY_CLI"):
                os.environ.pop(k, None)
            yield

    def _run(self, mode, plan, ids=None, limit=None, dry_run=False):
        with self._env(plan):
            dc.configure(
                data_dir=str(self.data), media_dir=str(self.media), runs_dir=str(self.runs),
                cli_path=MOCK, patch_path=PATCH, batch_size=3, timeout=25,
                max_attempts=2, images_per_artist=1,
            )
            snap = dc.start(mode=mode, ids=ids, limit=limit, dry_run=dry_run)
            self.assertFalse(snap.get("conflict"), "不应冲突：%r" % (snap.get("message"),))
            deadline = time.monotonic() + 30.0
            last = None
            while time.monotonic() < deadline:
                last = dc.status()
                if last.get("state") in ("done", "error", "cancelled") and not last.get("running"):
                    return last
                time.sleep(0.05)
            self.fail("等待 DSH mock 任务终态超时：%r" % (last,))

    # ---------------- DSH 手动优先保护 ----------------
    def test_01_unclassified_skips_manual_and_custom(self):
        docs = [
            _make_artist("u_plain"),
            _make_artist("u_manual_tags", sub_tags=["原创", "日系"]),
            _make_artist("u_manual_custom", sub_tags=["原创", "日系", "赛博国风"]),
            _make_artist("u_custom_only", sub_tags=["自创画风"]),
            _make_artist("u_user_cb", classified_by="user"),
            _make_artist("u_outfit", main="穿搭", categories=["穿搭"]),
            _make_artist("u_manual_main_outfit", sub_tags=["原创", "日系"], main="穿搭", categories=["穿搭"]),
        ]
        self._write_artists(docs)
        before = self._artists()
        plan = {"u_plain": {"main_tag": "插画师", "sub_tags": ["人物场景", "厚涂"], "reason": "mock 人物场景"}}
        st = self._run("unclassified", plan)
        self.assertEqual(st.get("state"), "done", st.get("error") or st.get("message"))
        self.assertEqual([r["id"] for r in st.get("results", [])], ["u_plain"])
        self.assertEqual(set(st.get("manual_skipped") or []),
                         {"u_manual_tags", "u_manual_custom", "u_custom_only", "u_user_cb"})
        self.assertEqual((st["total"], st["processed"], st["skipped"], st["failed"], st["written"]), (5, 1, 4, 0, 1))
        now = self._artists()
        for aid in ("u_manual_tags", "u_manual_custom", "u_custom_only", "u_user_cb", "u_outfit", "u_manual_main_outfit"):
            self.assertEqual(now[aid], before[aid], "受保护/非候选画师不应被改写：" + aid)
        a = now["u_plain"]
        self.assertEqual(a["main_tag"], "插画师")
        self.assertEqual(a["category"], "插画师")
        self.assertEqual(a["categories"], ["插画师"])
        self.assertEqual(a["sub_tags"], ["人物场景", "厚涂"])
        self.assertEqual(a["classified_by"], "dsh")
        self.assertEqual(a["classification"]["mode"], "unclassified")
        self.assertEqual(a["classification"]["run_id"], st["run_id"])

    def test_02_missing_subtags_keeps_manual_empty_and_protects_nonempty(self):
        docs = [
            _make_artist("m_manual_empty", main="插画师", categories=["插画师", "我的旧分类"],
                         classified_by="manual", classified_at="2025-01-01T00:00:00+08:00",
                         classification={"reason": "人工旧理由", "human": True}),
            _make_artist("m_plain_empty", main="插画师", categories=["插画师", "保留分类"]),
            _make_artist("m_dsh_builtin", main="插画师", sub_tags=["原创", "日系"],
                         classified_by="dsh", classification={"run_id": "oldrun", "mode": "unclassified"}),
            _make_artist("m_dsh_custom", main="插画师", sub_tags=["人物插画", "日系", "国风插画"],
                         classified_by="dsh", classification={"run_id": "oldrun", "mode": "unclassified"}),
            _make_artist("m_manual_builtin", main="插画师", sub_tags=["人物立绘", "厚涂"],
                         classified_by="manual", classification={"human": True}),
            _make_artist("m_plain_outfit", main="穿搭", categories=["穿搭"]),
        ]
        self._write_artists(docs)
        before = self._artists()
        plan = {
            "m_manual_empty": {"main_tag": "插画师", "sub_tags": ["人物立绘", "赛璐璐/平涂"], "reason": "mock 补标1"},
            "m_plain_empty": {"main_tag": "插画师", "sub_tags": ["纯场景", "清新/治愈"], "reason": "mock 补标2"},
        }
        st = self._run("missing_subtags", plan)
        self.assertEqual(st.get("state"), "done", st.get("error") or st.get("message"))
        self.assertEqual({r["id"] for r in st.get("results", [])}, {"m_manual_empty", "m_plain_empty"})
        self.assertEqual(st.get("manual_skipped") or [], [])
        self.assertEqual((st["total"], st["processed"], st["skipped"], st["failed"], st["written"]), (2, 2, 0, 0, 2))
        now = self._artists()
        for aid in ("m_dsh_builtin", "m_dsh_custom", "m_manual_builtin", "m_plain_outfit"):
            self.assertEqual(now[aid], before[aid], "已有标签/非候选不应被改写：" + aid)
        a = now["m_manual_empty"]
        self.assertEqual((a["main_tag"], a["category"]), ("插画师", "插画师"), "补标不改 main/category")
        self.assertEqual(a["categories"], ["插画师", "我的旧分类"], "补标不改 categories")
        self.assertEqual(a["sub_tags"], ["人物立绘", "赛璐璐/平涂"])
        self.assertEqual(a["classified_by"], "dsh")
        self.assertEqual(a["classification"]["run_id"], st["run_id"])
        self.assertEqual(a["classification"]["mode"], "missing_subtags")
        b = now["m_plain_empty"]
        self.assertEqual(b["categories"], ["插画师", "保留分类"])
        self.assertEqual((b["main_tag"], b["category"]), ("插画师", "插画师"))
        self.assertEqual(b["sub_tags"], ["纯场景", "清新/治愈"])

    def test_03_ids_manual_priority_allows_auto_and_legacy_note(self):
        docs = [
            _make_artist("i_plain"),
            _make_artist("i_dsh_auto", main="插画师", sub_tags=["原创", "日系"],
                         classified_by="dsh", classification={"run_id": "oldrun", "mode": "unclassified"}),
            _make_artist("i_dsh_custom", main="插画师", sub_tags=["原创", "日系", "国风插画"],
                         classified_by="dsh", classification={"run_id": "oldrun", "mode": "unclassified"}),
            _make_artist("i_dsh_main_changed", main="穿搭", categories=["穿搭"], sub_tags=["日系"],
                         classified_by="dsh", classification={"run_id": "oldrun", "mode": "unclassified"}),
            _make_artist("i_manual", main="插画师", classified_by="manual", classification={"human": True}),
            _make_artist("i_manual_tags", sub_tags=["原创", "日系"]),
            _make_artist("i_user_cb", classified_by="user"),
            _make_artist("i_legacy", classification={"note": "旧备注", "old_score": 1}),
        ]
        self._write_artists(docs)
        before = self._artists()
        plan = {
            "i_plain": {"main_tag": "插画师", "sub_tags": ["Q版/萌系", "水彩/绘本"], "reason": "mock ids1"},
            "i_dsh_auto": {"main_tag": "插画师", "sub_tags": ["概念设计", "暗黑/哥特"], "reason": "mock ids2"},
            "i_legacy": {"main_tag": "插画师", "sub_tags": ["奇幻/怪兽", "厚涂"], "reason": "mock ids3"},
        }
        all_ids = [a["id"] for a in docs]
        st = self._run("ids", plan, ids=all_ids)
        self.assertEqual(st.get("state"), "done", st.get("error") or st.get("message"))
        self.assertEqual({r["id"] for r in st.get("results", [])}, {"i_plain", "i_dsh_auto", "i_legacy"})
        self.assertEqual(set(st.get("manual_skipped") or []),
                         {"i_dsh_custom", "i_dsh_main_changed", "i_manual", "i_manual_tags", "i_user_cb"})
        self.assertEqual((st["total"], st["processed"], st["skipped"], st["failed"], st["written"]), (8, 3, 5, 0, 3))
        now = self._artists()
        for aid in ("i_dsh_custom", "i_dsh_main_changed", "i_manual", "i_manual_tags", "i_user_cb"):
            self.assertEqual(now[aid], before[aid], "人工/自定义/改 main 不应被改写：" + aid)
        self.assertEqual(now["i_dsh_auto"]["sub_tags"], ["概念设计", "暗黑/哥特"])
        self.assertEqual(now["i_dsh_auto"]["main_tag"], "插画师")
        self.assertEqual(now["i_dsh_auto"]["classification"]["run_id"], st["run_id"])
        self.assertEqual(now["i_plain"]["sub_tags"], ["Q版/萌系", "水彩/绘本"])
        self.assertEqual(now["i_legacy"]["main_tag"], "插画师")
        self.assertEqual(now["i_legacy"]["sub_tags"], ["奇幻/怪兽", "厚涂"])
        self.assertEqual(now["i_legacy"]["classified_by"], "dsh")
        self.assertEqual(now["i_legacy"]["classification"]["run_id"], st["run_id"])

    def test_04_merge_guard_manual_locked_and_concurrent_priority(self):
        manual = _make_artist("g_manual", main="插画师", categories=["插画师", "人工保留"],
                              sub_tags=[], classified_by="manual", classification={"human": True})
        self._write_artists([manual])
        job = types.SimpleNamespace(
            run_id="guard-run-1", mode="ids", batch_index=1,
            paths={"artists_file": self.artists_path, "curated_dir": self.curated},
            lock=threading.Lock(), backup_files=[],
        )
        rec = {
            "id": "g_manual", "main_tag": "插画师", "sub_tags": ["人物插画", "日系"],
            "base_fp": dc._fingerprint(manual), "lock_main": False,
            "attempt": 1, "image_count": 1, "reason": "mock merge guard",
        }
        res = dc._merge_once(job, [rec])
        self.assertEqual(res.get("written_ids"), [])
        self.assertEqual(res.get("conflicts", {}).get("g_manual", {}).get("error"), "manual_locked")
        self.assertEqual(self._artists()["g_manual"], manual, "manual_locked 不应改档")
        self.assertEqual(job.backup_files, [], "manual_locked 不应生成备份")
        self.assertEqual(list(self.curated.glob("artists.json.bak-dsh-*")), [])

        changed = dict(manual)
        changed["sub_tags"] = ["人工补充"]
        self._write_artists([changed])
        res2 = dc._merge_once(job, [rec])
        self.assertEqual(res2.get("written_ids"), [])
        self.assertEqual(res2.get("conflicts", {}).get("g_manual", {}).get("error"), "concurrent_change",
                         "并发指纹变化应优先返回 concurrent_change")
        self.assertEqual(self._artists()["g_manual"], changed)

    def test_05_patch_builtin_tags_on_dsh_record_marks_manual_and_blocks_dsh(self):
        """人工把既有 DSH 记录改成另一套内置标签：来源改 manual，候选与写前均不可覆盖。"""
        edit_cls = {"run_id": "oldrun-edit", "mode": "unclassified", "reason": "旧自动记录"}
        other_cls = {"run_id": "oldrun-other", "mode": "unclassified"}
        main_cls = {"run_id": "oldrun-main", "mode": "unclassified"}
        docs = [
            _make_artist("dsh_edit", main="插画师", categories=["插画师"],
                         sub_tags=["人物插画", "日系"], classified_by="dsh",
                         classification=dict(edit_cls), style_tags=["厚涂"], notes_note="人工备注"),
            _make_artist("dsh_other", main="插画师", categories=["插画师"],
                         sub_tags=["原创", "日系"], classified_by="dsh",
                         classification=dict(other_cls)),
            _make_artist("dsh_main", main="插画师", categories=["插画师"],
                         sub_tags=["人物立绘", "厚涂"], classified_by="dsh",
                         classification=dict(main_cls)),
        ]
        self._write_artists(docs)
        # 隔离服务需要常规 data 副本里的 folders/mirror 基础文件。
        (self.data / "imported").mkdir(exist_ok=True)
        (self.data / "imported" / "artists.json").write_text(
            json.dumps({"artists": [], "meta": {}}, ensure_ascii=False), encoding="utf-8")
        src_folders = ROOT / "data" / "folders.json"
        if src_folders.is_file():
            shutil.copyfile(str(src_folders), str(self.data / "folders.json"))
        port = next((p for p in range(PORT_START, PORT_END) if tax.port_free(p)), None)
        self.assertIsNotNone(port, "8813–8824 没有空闲隔离端口")
        launcher = self.base / "new_round_launcher.py"
        launcher.write_text(LAUNCHER_TEMPLATE.replace("__APP_DIR__", repr(str(APP_DIR))), encoding="utf-8")
        srv = tax.ServerHandle(port, self.data, launcher, self.base / "calls.json", self.base / "server.log")
        srv.start()
        self.addCleanup(srv.stop)

        # 1) 只把 sub_tags 换成另一套内置标签：classified_by 记 manual，保留 classification 与其它字段。
        status, payload = tax.http(port, "PATCH", "/api/artists/dsh_edit",
                                   body={"sub_tags": ["人物场景", "暗黑/哥特"]}, timeout=10)
        self.assertEqual(status, 200, payload)
        artist = (payload or {}).get("artist") or {}
        self.assertEqual(artist.get("sub_tags"), ["人物场景", "暗黑/哥特"])
        self.assertEqual(artist.get("classified_by"), "manual")
        self.assertEqual(artist.get("classification"), edit_cls, "classification 历史应保留")
        self.assertEqual(artist.get("main_tag"), "插画师")
        self.assertEqual(artist.get("category"), "插画师")
        self.assertEqual(artist.get("categories"), ["插画师"])
        self.assertEqual(artist.get("style_tags"), ["厚涂"])
        self.assertEqual(artist.get("notes_note"), "人工备注")
        raw_after_edit = self._artists()["dsh_edit"]
        self.assertEqual(raw_after_edit.get("classified_by"), "manual")
        self.assertEqual(raw_after_edit.get("classification"), edit_cls)
        self.assertEqual(raw_after_edit.get("sub_tags"), ["人物场景", "暗黑/哥特"])
        self.assertEqual(raw_after_edit.get("style_tags"), ["厚涂"])
        self.assertEqual(raw_after_edit.get("notes_note"), "人工备注")

        # 2) 仅改无关字段（备注）不改变自动来源，也不算人工分类。
        status, payload = tax.http(port, "PATCH", "/api/artists/dsh_other",
                                   body={"notes_note": "仅改备注"}, timeout=10)
        self.assertEqual(status, 200, payload)
        untouched = (payload or {}).get("artist") or {}
        self.assertEqual(untouched.get("notes_note"), "仅改备注")
        self.assertEqual(untouched.get("classified_by"), "dsh")
        self.assertEqual(untouched.get("classification"), other_cls)
        raw_other_before_run = self._artists()["dsh_other"]

        # 3) 改 main_tag 时也记 manual，并保留旧 classification 与已有人工风格标签。
        status, payload = tax.http(port, "PATCH", "/api/artists/dsh_main",
                                   body={"main_tag": "穿搭"}, timeout=10)
        self.assertEqual(status, 200, payload)
        main_artist = (payload or {}).get("artist") or {}
        self.assertEqual((main_artist.get("main_tag"), main_artist.get("category")), ("穿搭", "穿搭"))
        self.assertEqual(main_artist.get("classified_by"), "manual")
        self.assertEqual(main_artist.get("classification"), main_cls)
        self.assertEqual(main_artist.get("sub_tags"), ["人物立绘", "厚涂"])
        raw_after_main = self._artists()["dsh_main"]
        self.assertEqual(raw_after_main.get("classified_by"), "manual")
        self.assertEqual(raw_after_main.get("classification"), main_cls)
        self.assertEqual(raw_after_main.get("sub_tags"), ["人物立绘", "厚涂"])

        # 4) 写前守卫：即使绕过候选选择，直接 merge 一条 stale dsh 记录也必须 manual_locked。
        job = types.SimpleNamespace(
            run_id="guard-after-patch", mode="ids", batch_index=1,
            paths={"artists_file": self.artists_path, "curated_dir": self.curated},
            lock=threading.Lock(), backup_files=[],
        )
        rec = {
            "id": "dsh_edit", "main_tag": "插画师", "sub_tags": ["纯场景", "日系"],
            "base_fp": dc._fingerprint(raw_after_edit), "lock_main": False,
            "attempt": 1, "image_count": 1, "reason": "模拟写前覆盖人工标签",
        }
        res = dc._merge_once(job, [rec])
        self.assertEqual(res.get("written_ids"), [])
        self.assertEqual(res.get("conflicts", {}).get("dsh_edit", {}).get("error"), "manual_locked")
        self.assertEqual(self._artists()["dsh_edit"], raw_after_edit, "manual_locked 不应改档")
        self.assertEqual(job.backup_files, [], "manual_locked 不应生成 DSH 备份")

        # 5) DSH mode=all：两条手工改过标签/主题的记录在候选阶段跳过，只自动处理仍为 dsh 的记录。
        plan = {
            "dsh_edit": {"main_tag": "插画师", "sub_tags": ["纯场景", "日系"], "reason": "不应覆盖人工标签"},
            "dsh_main": {"main_tag": "穿搭", "sub_tags": ["奇幻/怪兽", "厚涂"], "reason": "不应覆盖人工改 main"},
            "dsh_other": {"main_tag": "插画师", "sub_tags": ["Q版/萌系", "水彩/绘本"], "reason": "mock 自动补标"},
        }
        st = self._run("all", plan)
        self.assertEqual(st.get("state"), "done", st.get("error") or st.get("message"))
        self.assertEqual(set(st.get("manual_skipped") or []), {"dsh_edit", "dsh_main"})
        self.assertEqual([r["id"] for r in st.get("results", [])], ["dsh_other"])
        self.assertEqual((st["total"], st["processed"], st["skipped"], st["failed"], st["written"]),
                         (3, 1, 2, 0, 1))
        now = self._artists()
        self.assertEqual(now["dsh_edit"], raw_after_edit, "mode=all 不应覆盖 PATCH 后的内置标签")
        self.assertEqual(now["dsh_main"], raw_after_main, "mode=all 不应覆盖人工改 main 的记录")
        self.assertEqual(now["dsh_other"].get("classified_by"), "dsh",
                         "仅改备注的 DSH 记录仍应参与自动补标")
        self.assertEqual(now["dsh_other"].get("sub_tags"), ["Q版/萌系", "水彩/绘本"])
        self.assertEqual(now["dsh_other"].get("classification", {}).get("run_id"), st["run_id"])
        raw_after_edit = self._artists()["dsh_edit"]
        raw_after_main = self._artists()["dsh_main"]

        # 6) DSH mode=ids：即使显式请求人工改过的 id，也在候选阶段跳过，不调用、不改档。
        plan_ids = {"dsh_edit": {"main_tag": "插画师", "sub_tags": ["奇幻/怪兽", "厚涂"], "reason": "不应覆盖人工标签"}}
        st2 = self._run("ids", plan_ids, ids=["dsh_edit"])
        self.assertEqual(st2.get("state"), "done", st2.get("error") or st2.get("message"))
        self.assertEqual(st2.get("manual_skipped") or [], ["dsh_edit"])
        self.assertEqual(st2.get("results") or [], [])
        self.assertEqual((st2["total"], st2["processed"], st2["skipped"], st2["failed"], st2["written"]),
                         (1, 0, 1, 0, 0))
        now = self._artists()
        self.assertEqual(now["dsh_edit"], raw_after_edit, "mode=ids 不应覆盖 PATCH 后的内置标签")
        self.assertEqual(now["dsh_main"], raw_after_main)


class ApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src_images = _img_files()
        cls.real_before = tax.real_hashes()

    @classmethod
    def tearDownClass(cls):
        after = tax.real_hashes()
        cls.real_after = after
        if after != cls.real_before:
            changed = [k for k in after if after.get(k) != cls.real_before.get(k)]
            # 用户可能同时通过真实服务/导入器写入真实 curated/imported；本测试只写隔离副本，
            # 不能把外部并发写入误判为测试污染，记录后继续。
            print("[WARN] 真实 data 在测试期间被外部进程更新（非本测试写入）：%s" % changed, file=sys.stderr)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="new_round_api_"))
        self.data_dir = tax.build_isolated_data(self.tmp)
        _copy_images(self.data_dir / "images", self.src_images, ["a1.jpg", "a2.jpg"])
        self._strip_crawler_targets()
        doc = json.loads((self.data_dir / "curated" / "artists.json").read_text(encoding="utf-8"))
        artists = [a for a in doc.get("artists", []) if isinstance(a, dict) and a.get("id")]
        self.artist_id = next((a["id"] for a in artists if not a.get("eagle_folder_id")), artists[0]["id"])
        self.port = None
        for p in range(PORT_START, PORT_END):
            if tax.port_free(p):
                self.port = p
                break
        self.assertIsNotNone(self.port, "8813–8824 无空闲隔离端口")
        launcher = self.tmp / "new_round_launcher.py"
        launcher.write_text(LAUNCHER_TEMPLATE.replace("__APP_DIR__", repr(str(APP_DIR))), encoding="utf-8")
        self.server = tax.ServerHandle(
            self.port, self.data_dir, launcher,
            self.tmp / "taxonomy_stub_calls.json", self.tmp / "server.log",
        )
        self.server.start()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            self.server.stop()
        except Exception:
            pass
        for _ in range(10):
            try:
                shutil.rmtree(str(self.tmp))
                return
            except OSError:
                time.sleep(0.2)

    def _strip_crawler_targets(self):
        for sub in ("curated", "imported"):
            p = self.data_dir / sub / "artists.json"
            if not p.is_file():
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
            for a in doc.get("artists", []):
                if isinstance(a, dict):
                    a.pop("crawler_targets", None)
            p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    def _req(self, method, path, body=tax.UNSET, raw_body=None, timeout=30):
        return tax.http_full(self.port, method, path, body=body, raw_body=raw_body, timeout=timeout)

    def _assert_err(self, method, path, status, code, body=tax.UNSET, raw_body=None, msg_contains=None):
        st, payload, headers, raw = self._req(method, path, body=body, raw_body=raw_body)
        self.assertEqual(st, status, "HTTP %s %s -> %s payload=%r" % (method, path, st, payload))
        self.assertIsInstance(payload, dict, "期望 JSON 错误对象：%r" % (payload,))
        # 现有 ApiError 响应形状为 {ok:false, error:<code>, message:<中文>}；兼容后续加 code 字段。
        self.assertIn(code, (payload.get("code"), payload.get("error")), payload)
        self.assertFalse(payload.get("ok"), payload)
        self.assertTrue(payload.get("error") or payload.get("code"), payload)
        if msg_contains:
            self.assertIn(msg_contains, payload.get("message") or payload.get("error") or "", payload)
        return payload, headers

    def _wait_crawler(self, timeout=20.0):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            st, last = tax.http(self.port, "GET", "/api/crawler/status", timeout=10)
            self.assertEqual(st, 200, last)
            if not last.get("running"):
                return last
            time.sleep(0.1)
        self.fail("等待 mock 爬虫结束超时：%r" % (last,))

    def test_01_methods_and_validation_contracts(self):
        aid = self.artist_id
        # 方法/Allow 契约（405 在参数解析前返回）
        _payload, headers = self._assert_err("PATCH", "/api/crawler", 405, "method_not_allowed", body={})
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        _payload, headers = self._assert_err("POST", "/api/crawler/status", 405, "method_not_allowed", body={})
        self.assertEqual(headers.get("allow"), "GET, HEAD")
        _payload, headers = self._assert_err("GET", "/api/crawler/run", 405, "method_not_allowed")
        self.assertEqual(headers.get("allow"), "POST")
        _payload, headers = self._assert_err("GET", "/api/crawler/%s" % aid, 405, "method_not_allowed")
        self.assertEqual(headers.get("allow"), "DELETE")
        # 注意：server 只实现 GET/POST/PATCH/DELETE；PUT 会落到标准库 BaseHTTPRequestHandler 返回 501 HTML。
        # 因此 405/Allow 契约用已实现的方法在错误入口验证。
        _payload, headers = self._assert_err("PATCH", "/api/folders", 405, "method_not_allowed", body={})
        self.assertEqual(headers.get("allow"), "GET, HEAD, POST")
        _payload, headers = self._assert_err("PATCH", "/api/artists/%s/eagle-folder" % aid, 405, "method_not_allowed", body={})
        self.assertEqual(headers.get("allow"), "POST")
        _payload, headers = self._assert_err("POST", "/api/artists/%s" % aid, 405, "method_not_allowed", body={})
        self.assertEqual(headers.get("allow"), "GET, HEAD, PATCH, DELETE")
        self._assert_err("PATCH", "/api/artists", 405, "method_not_allowed", body={})

        # 初始 crawler 状态/队列
        st, payload = tax.http(self.port, "GET", "/api/crawler/status", timeout=10)
        self.assertEqual(st, 200, payload)
        self.assertIn("running", payload)
        self.assertIn("results", payload)
        self.assertFalse(payload.get("running"))
        st, payload = tax.http(self.port, "GET", "/api/crawler", timeout=10)
        self.assertEqual(st, 200, payload)
        self.assertEqual(payload.get("counts", {}).get("artists"), 0)
        self.assertEqual(payload.get("artists"), [])

        # POST /api/crawler 参数校验与错误码
        self._assert_err("POST", "/api/crawler", 400, "invalid_artist_id", body={}, msg_contains="artist_id")
        self._assert_err("POST", "/api/crawler", 400, "invalid_targets", body={"artist_id": aid, "targets": "bad"})
        self._assert_err("POST", "/api/crawler", 400, "empty_targets", body={"artist_id": aid, "targets": {}})
        self._assert_err("POST", "/api/crawler", 400, "invalid_platform",
                         body={"artist_id": aid, "targets": {"pixiv": ["123"]}, "platform": "bogus", "sync_eagle": False})
        self._assert_err("POST", "/api/crawler", 400, "empty_targets", msg_contains="Twitter",
                         body={"artist_id": aid, "targets": {"pixiv": ["123"]}, "platform": "twitter", "sync_eagle": False})
        self._assert_err("POST", "/api/crawler", 400, "invalid_sync_eagle",
                         body={"artist_id": aid, "targets": {"pixiv": ["123"]}, "sync_eagle": "false"})
        self._assert_err("POST", "/api/crawler", 404, "not_found",
                         body={"artist_id": "no_such_artist_xyz", "targets": {"pixiv": ["123"]}, "sync_eagle": False})

        # POST /api/crawler/run 参数校验（隔离副本已清空 targets，空队列不会启动）
        self._assert_err("POST", "/api/crawler/run", 400, "invalid_sync_eagle", body={"sync_eagle": "yes"})
        self._assert_err("POST", "/api/crawler/run", 400, "no_artists", body={"sync_eagle": False})
        self._assert_err("POST", "/api/crawler/run", 400, "invalid_platform", body={"sync_eagle": False, "platform": "bogus"})
        self._assert_err("POST", "/api/crawler/run", 404, "not_found", body={"sync_eagle": False, "artist_id": "no_such_artist_xyz"})
        self._assert_err("POST", "/api/crawler/run", 400, "no_targets", body={"sync_eagle": False, "artist_id": aid})

        # folders/eagle 的基本校验
        self._assert_err("POST", "/api/folders", 400, "invalid_json", raw_body="[]")
        self._assert_err("POST", "/api/artists/%s/eagle-folder" % aid, 400, "invalid_json", raw_body="[]")
        self._assert_err("POST", "/api/artists/%s/eagle-folder" % aid, 400, "invalid_folder_id", body={"folder_id": 123})

    def test_02_crawler_contract_and_mock_flow(self):
        aid = self.artist_id
        body = {"artist_id": aid, "targets": {"pixiv": ["123456"]}, "platform": "pixiv", "sync_eagle": False}
        st, payload = tax.http(self.port, "POST", "/api/crawler", body=body, timeout=20)
        self.assertEqual(st, 202, payload)
        self.assertTrue(payload.get("ok"))
        self.assertTrue(payload.get("started"))
        self.assertIsInstance(payload.get("job"), dict)
        self.assertIn("Pixiv", payload.get("message", ""))
        self.assertEqual(payload["artist"].get("crawler_targets", {}).get("pixiv"), ["123456"])

        # 运行中再 POST -> 409 crawler_busy（不排队、不重复写目标）
        self._assert_err("POST", "/api/crawler", 409, "crawler_busy",
                         body={"artist_id": aid, "targets": {"pixiv": ["999"]}, "sync_eagle": False})
        self._assert_err("POST", "/api/crawler/run", 409, "crawler_busy", body={"sync_eagle": False})
        status = self._wait_crawler()
        self.assertIn(aid, status.get("results") or {}, "完成后 results 应按画师 id 记录：%r" % (status,))
        entry = status["results"][aid]
        self.assertEqual(entry.get("status"), "ok", entry)
        self.assertEqual(entry.get("count"), 0, entry)
        self.assertIn("Pixiv", entry.get("message", ""), entry)

        st, idx = tax.http(self.port, "GET", "/api/crawler", timeout=10)
        self.assertEqual(st, 200, idx)
        self.assertEqual(idx.get("counts", {}).get("artists"), 1, idx.get("counts"))
        self.assertEqual([a["id"] for a in idx.get("artists", [])], [aid])
        self.assertTrue((idx["artists"][0].get("crawler_targets") or {}).get("pixiv"))

        # 按 artist_id 重抓指定平台
        st, payload = tax.http(self.port, "POST", "/api/crawler/run",
                               body={"sync_eagle": False, "artist_id": aid, "platform": "pixiv"}, timeout=20)
        self.assertEqual(st, 202, payload)
        self.assertTrue(payload.get("started"))
        self.assertEqual(payload.get("artists"), [aid])
        self.assertIn("Pixiv", payload.get("message", ""))
        status = self._wait_crawler()
        self.assertEqual(status["results"][aid].get("status"), "ok")
        self.assertIn("Pixiv", status["results"][aid].get("message", ""))

        # 已入爬虫列表但该画师没有 twitter 目标 -> no_targets
        self._assert_err("POST", "/api/crawler/run", 400, "no_targets",
                         body={"sync_eagle": False, "artist_id": aid, "platform": "twitter"})

        # 全队列重抓（only_platform=None）并验证运行中冲突（单任务）；FakeCrawler 不返回 works，
        # 因此全平台按作品总数计数为 0，契约状态应为 empty / “未找到作品”。
        st, payload = tax.http(self.port, "POST", "/api/crawler/run", body={"sync_eagle": False}, timeout=20)
        self.assertEqual(st, 202, payload)
        self.assertEqual(payload.get("artists"), [aid])
        self._assert_err("POST", "/api/crawler", 409, "crawler_busy",
                         body={"artist_id": aid, "targets": {"pixiv": ["777"]}, "sync_eagle": False})
        status = self._wait_crawler()
        self.assertEqual(status["results"][aid].get("status"), "empty")
        self.assertIn("未找到作品", status["results"][aid].get("message", ""))

        # 移出爬虫列表：保留画师档案、清空 targets；未知 id 404
        st, payload = tax.http(self.port, "DELETE", "/api/crawler/%s" % aid, timeout=15)
        self.assertEqual(st, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertIn("移出爬虫列表", payload.get("message", ""))
        self.assertFalse((payload.get("artist", {}).get("crawler_targets") or {}).get("pixiv"))
        st, idx = tax.http(self.port, "GET", "/api/crawler", timeout=10)
        self.assertEqual(st, 200, idx)
        self.assertEqual(idx.get("counts", {}).get("artists"), 0, idx.get("counts"))
        self._assert_err("DELETE", "/api/crawler/no_such_artist_xyz", 404, "not_found")

    def test_03_folders_and_eagle_folder_contract(self):
        aid = self.artist_id
        st, payload = tax.http(self.port, "GET", "/api/folders", timeout=10)
        self.assertEqual(st, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertIsInstance(payload.get("folders"), list)
        self.assertIsInstance(payload.get("tree"), list)
        root = next((f for f in payload["folders"] if not f.get("parent_id")), None)
        self.assertIsNotNone(root, "隔离 folders 应至少有顶层根")
        name = "自测子夹_" + uuid.uuid4().hex[:6]
        st, created = tax.http(self.port, "POST", "/api/folders", body={"name": name, "parent_id": root["id"]}, timeout=10)
        self.assertEqual(st, 201, created)
        self.assertTrue(created.get("ok"))
        folder = created.get("folder") or {}
        fid = folder.get("id")
        self.assertTrue(fid)
        self.assertEqual(folder.get("name"), name)
        self.assertEqual(folder.get("parent_id"), root["id"])
        self.assertIn(name, created.get("message", ""))
        self._assert_err("POST", "/api/folders", 409, "folder_exists", body={"name": name, "parent_id": root["id"]})
        self._assert_err("POST", "/api/folders", 400, "invalid_folder_name", body={"name": "   ", "parent_id": root["id"]})
        self._assert_err("POST", "/api/folders", 400, "parent_not_found", body={"name": "未知父_" + uuid.uuid4().hex[:5], "parent_id": "f_no_such"})

        st, got = tax.http(self.port, "GET", "/api/folders/%s" % fid, timeout=10)
        self.assertEqual(st, 200, got)
        self.assertEqual((got.get("folder") or {}).get("id"), fid)
        new_name = "自测改名_" + uuid.uuid4().hex[:6]
        st, renamed = tax.http(self.port, "PATCH", "/api/folders/%s" % fid, body={"name": new_name}, timeout=10)
        self.assertEqual(st, 200, renamed)
        self.assertEqual((renamed.get("folder") or {}).get("name"), new_name)
        self.assertEqual((renamed.get("folder") or {}).get("id"), fid)
        self.assertIn(new_name, renamed.get("message", ""))
        self._assert_err("PATCH", "/api/folders/f_no_such", 404, "folder_not_found", body={"name": "x"})
        self._assert_err("GET", "/api/folders/f_no_such", 404, "folder_not_found")
        self._assert_err("DELETE", "/api/folders/f_no_such", 404, "folder_not_found")
        st, deleted = tax.http(self.port, "DELETE", "/api/folders/%s" % fid, timeout=10)
        self.assertEqual(st, 200, deleted)
        self.assertTrue(deleted.get("ok"))
        self._assert_err("GET", "/api/folders/%s" % fid, 404, "folder_not_found")

        # Eagle 文件夹：本地解绑（folder_id=""）不访问真实 Eagle / 网络
        st, payload = tax.http(self.port, "POST", "/api/artists/%s/eagle-folder" % aid, body={"folder_id": ""}, timeout=15)
        self.assertEqual(st, 200, payload)
        self.assertTrue(payload.get("ok"))
        self.assertIn("解除", payload.get("message", ""))
        self.assertEqual(payload.get("binding", {}).get("folder_id") or "", "")
        self._assert_err("POST", "/api/artists/no_such_artist_xyz/eagle-folder", 404, "not_found", body={"folder_id": ""})
        # 以下需要真实 Eagle 网络/文件夹列举，隔离测试只验校验层，不伪造成功
        self._assert_err("POST", "/api/artists/%s/eagle-folder" % aid, 400, "invalid_folder_id",
                         body={"folder_id": {"bad": True}})

    def test_04_artist_delete_contract(self):
        aid = self.artist_id
        self._assert_err("DELETE", "/api/artists/no_such_artist_xyz", 404, "not_found")
        st, payload, _headers, _raw = tax.http_full(self.port, "GET", "/api/artists/%s" % aid, timeout=10)
        self.assertEqual(st, 200, payload)
        self.assertTrue(isinstance(payload, dict) and payload.get("ok", True))
        st, payload = tax.http(self.port, "DELETE", "/api/artists/%s" % aid, timeout=30)
        self.assertEqual(st, 200, payload)
        self.assertTrue(payload.get("ok"), payload)
        self.assertEqual((payload.get("deleted") or {}).get("artist_id"), aid)
        self.assertIsInstance(payload.get("warnings"), list)
        # 已从 curated / imported 持久移除
        for sub in ("curated", "imported"):
            doc = json.loads((self.data_dir / sub / "artists.json").read_text(encoding="utf-8"))
            self.assertFalse(any(isinstance(a, dict) and a.get("id") == aid for a in doc.get("artists", [])),
                             "%s 仍包含已删除画师" % sub)
        self._assert_err("GET", "/api/artists/%s" % aid, 404, "not_found")
        self._assert_err("DELETE", "/api/artists/%s" % aid, 404, "not_found")


class TargetParserTests(unittest.TestCase):
    """同源链接目标解析的纯函数回归（不启动服务、不读写真实 data）。"""

    def test_artstation_artist_profile_prefix(self):
        import server as backend_server

        parse = backend_server._artstation_target_value
        for url in (
            "https://www.artstation.com/artists/zoe",
            "https://www.artstation.com/artists/zoe/",
            "https://www.artstation.com/artists/zoe?tab=portfolio",
            "https://artstation.com/artists/zoe/artworks",
            "www.artstation.com/artists/zoe",
        ):
            self.assertEqual(parse(url), "zoe", "ArtStation 画师主页 /artists/<handle> 应解析为 handle：" + url)
        for url in (
            "https://www.artstation.com/zoe",
            "https://www.artstation.com/users/zoe",
            "https://www.artstation.com/user/zoe",
            "@zoe",
            "zoe",
        ):
            self.assertEqual(parse(url), "zoe", "既有合法写法应保持：" + url)
        for url in (
            "https://www.artstation.com/artists/",
            "https://www.artstation.com/artists",
            "https://www.artstation.com/artworks/123",
            "https://www.artstation.com/artists/artworks",
        ):
            self.assertEqual(parse(url), "", "非画师主页/非法输入应拒绝：" + url)


class CrawlerArtstationTargetTests(unittest.TestCase):
    """ArtStation /artists/<handle> 链接在两处爬虫解析器与 target 归一化中的回归。"""

    @classmethod
    def setUpClass(cls):
        import crawler
        import crawler_sites_art_bili as art_bili

        cls.crawler = crawler
        cls.art_bili = art_bili

    ACCEPTED = (
        "https://www.artstation.com/artists/zoe",
        "https://www.artstation.com/artists/zoe/",
        "https://www.artstation.com/artists/zoe?tab=portfolio",
        "https://www.artstation.com/artists/zoe/artworks",
        "https://www.artstation.com/artists/zoe/artworks?x=1",
        "https://artstation.com/artists/zoe",
        "www.artstation.com/artists/zoe",
        "http://www.artstation.com/artists/zoe",
        "https://www.artstation.com/users/zoe",
        "https://www.artstation.com/user/zoe",
        "https://www.artstation.com/zoe",
        "https://www.artstation.com/zoe?x=1",
        "@zoe",
        "zoe",
    )
    INVALID = (
        "https://www.artstation.com/artists/",
        "https://www.artstation.com/artists",
        "https://www.artstation.com/artists/artworks",
        "https://www.artstation.com/artworks/123",
        "https://example.com/artists/zoe",
    )

    def test_crawler_parse_artstation_target_handles_artists_prefix(self):
        parse = self.crawler._parse_artstation_target
        for url in self.ACCEPTED:
            self.assertEqual(parse(url), "zoe", "crawler._parse_artstation_target 应解析为 zoe：" + url)
        for url in self.INVALID:
            with self.assertRaises(ValueError, msg="crawler._parse_artstation_target 应拒绝：" + url):
                parse(url)

    def test_art_bili_parse_username_handles_artists_prefix(self):
        parse = self.art_bili._parse_artstation_username
        for url in self.ACCEPTED:
            self.assertEqual(parse(url), "zoe", "_parse_artstation_username 应解析为 zoe：" + url)
        for url in self.INVALID:
            with self.assertRaises(ValueError, msg="_parse_artstation_username 应拒绝：" + url):
                parse(url)
        # site 模块目标列表解析：重复的不同写法去重为同一 handle，非法项进 errors。
        usernames, errors = self.art_bili._parse_artstation_targets(
            [
                "https://www.artstation.com/artists/zoe",
                "https://www.artstation.com/users/ZOE/artworks",
                "https://www.artstation.com/artists/zoe?tab=1",
                "https://www.artstation.com/artists/",
            ]
        )
        self.assertEqual(usernames, ["zoe"])
        self.assertEqual(len(errors), 1)

    def test_normalize_targets_and_page_url_use_handle(self):
        normalized = self.crawler.normalize_targets(
            {
                "artstation": [
                    "https://www.artstation.com/artists/zoe",
                    "https://www.artstation.com/artists/zoe/artworks?tab=1",
                    "https://www.artstation.com/users/zoe",
                    "https://www.artstation.com/zoe",
                    "zoe",
                ]
            }
        )
        self.assertEqual(normalized["artstation"], ["zoe"])
        self.assertEqual(normalized["pixiv"], [])
        # 后续抓取用 handle 拼 API 地址，不能把 artists 当作用户名落到列表页。
        page_url = self.art_bili._artstation_page_url("zoe", 1)
        self.assertIn("/users/zoe/projects.json", page_url)
        self.assertNotIn("/users/artists/", page_url)
        # 仅 /artists 前缀路径无效，不能归一化成 artists。
        with self.assertRaises(ValueError):
            self.crawler.normalize_targets({"artstation": ["https://www.artstation.com/artists"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
