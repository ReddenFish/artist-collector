# -*- coding: utf-8 -*-
"""DSH 自动分类 runner 的离线回归测试（mock CLI，不调用真实模型/不碰真实 data）。

运行：  python -X utf8 tools/test_dsh_classify.py -v
全部夹具在 data/logs/_dsh_selftest_* 下，测试结束自动清理。
真实 DSH 隔离 pilot 见 tools/dsh_classify_pilot.py（不在此文件内，避免测试误花额度）。
"""
import contextlib
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))
import dsh_classify as dc  # noqa: E402
sys.path.insert(0, str(ROOT / "app"))
from curated_lock import acquire as acquire_curated_lock  # noqa: E402

MOCK = str(HERE / "dsh_classify_mock.py")
RUNNER = str(HERE / "dsh_classify_run.py")
PATCH = str(HERE / "dsh_classifier_patch.yml")

PLAN = {
    "t_illu_a": {"main_tag": "插画师", "sub_tags": ["人物插画", "日系", "清新/治愈"],
                 "reason": "AI 动漫人物插画，日系清新"},
    "t_cost": {"main_tag": "穿搭", "sub_tags": ["人物插画", "日系"], "reason": "OOTD 穿搭分享"},
    "t_cos": {"main_tag": "Coser", "sub_tags": [], "reason": "Cosplay 出镜"},
    "t_game": {"main_tag": "游戏/资讯", "sub_tags": [], "reason": "游戏资讯攻略"},
    "t_unknown": {"main_tag": "未分类", "sub_tags": [], "reason": "资料不足"},
    "t_existing": {"main_tag": "插画师", "sub_tags": ["人物立绘", "厚涂", "暗黑/哥特"],
                   "reason": "原创角色厚涂立绘"},
}


def _artist(aid, name, bio, works, main="未分类", **extra):
    a = {
        "id": aid, "name": name, "bio": bio, "tags": [], "style_tags": [],
        "representative_works": [
            {"image": "images/" + fn, "title": title, "tags": tags} for fn, title, tags in works
        ],
        "avatar": ("images/" + works[0][0]) if works else "",
        "main_tag": main, "category": main, "categories": [main], "sub_tags": [],
    }
    a.update(extra)
    return a


class DshClassifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src_images = []
        for pat in ("data/images/imported/*/work_*.jpg", "data/images/**/*.jpg", "data/images/**/*.png"):
            for p in sorted(glob.glob(str(ROOT / pat))):
                if os.path.isfile(p) and os.path.getsize(p) > 1000:
                    cls.src_images.append(p)
            if len(cls.src_images) >= 10:
                break
        assert cls.src_images, "找不到可用于夹具的真实图片"

    def setUp(self):
        dc.reset_config()
        self.base = ROOT / "data" / "logs" / ("_dsh_selftest_%s_%s" % (uuid.uuid4().hex[:8], int(time.time())))
        self.data = self.base / "data"
        self.media = self.data / "images"
        self.runs = self.base / "logs"
        self.media.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        curated = self.data / "curated"
        curated.mkdir(parents=True, exist_ok=True)
        self.curated = curated
        self.artists_path = curated / "artists.json"
        self.state_path = self.data / "classify_state.json"
        for i, nm in enumerate(["a1.jpg", "a2.jpg", "b1.jpg", "b2.jpg", "c1.jpg", "c2.jpg",
                                "d1.jpg", "d2.jpg", "e1.jpg", "e2.jpg"]):
            shutil.copyfile(self.src_images[i % len(self.src_images)], str(self.media / nm))
        artists = [
            _artist("t_illu_a", "插画甲", "随缘更新，画风多变。所有图片均由 AI 生成，仅个人兴趣向。",
                    [("a1.jpg", "雫", ["原创", "少女"]), ("a2.jpg", "智乃", ["同人", "少女"])],
                    categories=["未分类", "特别关注"], keep_me={"x": 1}, some_legacy="keep",
                    classification={"note": "旧备注", "old_score": 1}),
            _artist("t_cost", "穿搭乙", "每天分享 OOTD 穿搭，主推通勤穿搭与配饰。",
                    [("b1.jpg", "今日穿搭", ["OOTD"]), ("b2.jpg", "冬季搭配", ["穿搭"])],
                    categories=["未分类", "手作分享"]),
            _artist("t_cos", "Coser丙", "Coser，平时出 Cosplay 正片和漫展返图。",
                    [("c1.jpg", "角色扮演", ["Cosplay"]), ("c2.jpg", "漫展返图", ["Cosplay"])]),
            _artist("t_game", "资讯丁", "游戏资讯攻略博主，分享新游评测和活动资讯。",
                    [("d1.jpg", "新游评测", ["游戏资讯"]), ("d2.jpg", "活动攻略", ["攻略"])]),
            _artist("t_unknown", "未知戊", "", []),
            _artist("t_existing", "原插画己", "主要画原创角色立绘，厚涂奇幻风。",
                    [("e1.jpg", "龙骑士", ["原创", "角色"]), ("e2.jpg", "魔法师", ["原创", "角色"])],
                    main="插画师", categories=["插画师", "我的自定义分类"],
                    classified_by="manual", classified_at="2025-01-01T00:00:00+08:00",
                    classification={"reason": "人工旧理由", "human": True}),
        ]
        self.doc = {"artists": artists, "meta": {"source": "fixture", "version": 3}}
        self.artists_path.write_text(json.dumps(self.doc, ensure_ascii=False, indent=2), encoding="utf-8")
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
        for _ in range(8):
            try:
                shutil.rmtree(str(self.base))
                return
            except OSError:
                time.sleep(0.25)

    # ---------------- helpers ----------------
    def _config(self, **over):
        kw = dict(data_dir=str(self.data), media_dir=str(self.media), runs_dir=str(self.runs),
                  cli_path=MOCK, patch_path=PATCH, batch_size=3, timeout=20,
                  max_attempts=2, images_per_artist=2)
        kw.update(over)
        dc.configure(**kw)

    @contextlib.contextmanager
    def _env(self, scenario="valid", plan=None, extra=None):
        env = {"DSH_MOCK_SCENARIO": scenario,
               "DSH_MOCK_PLAN": json.dumps(PLAN if plan is None else plan, ensure_ascii=False)}
        if extra:
            env.update(extra)
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("DSH_CLI_PATH", "DSH_CLI", "DSH_CLASSIFY_CLI"):
                os.environ.pop(k, None)
            yield

    def _wait(self, run_id=None, timeout=25.0):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = dc.status()
            if last.get("state") in ("done", "error", "cancelled") and not last.get("running"):
                if run_id is None or last.get("run_id") == run_id:
                    return last
            time.sleep(0.05)
        self.fail("等待任务终态超时：%r" % (last,))

    def _run(self, scenario="valid", plan=None, mode="ids", ids=None, limit=None, dry_run=False,
             extra=None, **cfg):
        with self._env(scenario, plan, extra):
            self._config(**cfg)
            snap = dc.start(mode=mode, ids=ids, limit=limit, dry_run=dry_run)
            self.assertFalse(snap.get("conflict"), "不应冲突：%r" % (snap.get("message"),))
            return self._wait(snap.get("run_id"))

    def _artists(self, path=None):
        doc = json.loads(Path(path or self.artists_path).read_text(encoding="utf-8"))
        return {a["id"]: a for a in doc["artists"]}, doc

    def _backups(self):
        return sorted(self.curated.glob("artists.json.bak-dsh-*"), key=lambda p: p.stat().st_mtime_ns)

    def _by_id(self, results):
        return {r["id"]: r for r in results}

    # ---------------- tests ----------------
    def test_01_missing_cli_errors(self):
        with mock.patch.object(dc.shutil, "which", return_value=None), \
                mock.patch.object(dc, "KNOWN_DSH_CLI", ()):
            with self._env("valid", {}):
                for k in ("DSH_CLI_PATH", "DSH_CLI"):
                    os.environ.pop(k, None)
                self._config(cli_path=str(self.base / "no_such_dsh.exe"))
                with self.assertRaises(dc.DshUnavailableError) as cm:
                    dc.start(mode="ids", ids=["t_illu_a"])
                self.assertIn("未找到 DSH CLI", str(cm.exception))
                self.assertEqual(cm.exception.code, "dsh_unavailable")
                s = dc.status()
                self.assertFalse(s.get("running"))
                self.assertIn("未找到 DSH CLI", s.get("error") or s.get("message") or "")
        self.assertFalse(self.artists_path.read_text(encoding="utf-8") != json.dumps(self.doc, ensure_ascii=False, indent=2))

    def test_02_pilot_ids_full_write_and_backups(self):
        ids = ["t_illu_a", "t_cost", "t_cos", "t_game", "t_unknown"]
        before = self.artists_path.read_bytes()
        snap = self._run("valid", ids=ids, batch_size=3, timeout=20)
        self.assertEqual(snap["state"], "done", snap.get("error") or snap)
        self.assertFalse(snap["running"])
        self.assertEqual(snap["mode"], "ids")
        self.assertEqual((snap["total"], snap["processed"], snap["failed"], snap["skipped"]), (5, 5, 0, 0))
        self.assertEqual(snap["written"], 4)
        self.assertEqual(snap["unclassified_kept"], 1)
        self.assertEqual(snap["batch_index"], 2)
        self.assertEqual(snap["batch_total"], 2)
        self.assertEqual(snap["images_checked"], 8, "3*2 + 2 + 0 张缩略图全部被 read_image 读取")
        self.assertEqual(snap["read_failures"], 0)
        self.assertEqual(snap["model"], "deepseek/deepseek-v4.1-flash")
        self.assertEqual(snap["data_dir"], str(self.data))
        self.assertTrue(snap["finished_at"])
        self.assertGreater(float(snap["elapsed_seconds"]), 0)
        self.assertEqual(len(snap["results"]), 5)
        r = self._by_id(snap["results"])
        self.assertTrue(all(x["ok"] for x in snap["results"]))
        self.assertEqual(r["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(r["t_illu_a"]["sub_tags"], ["人物插画", "日系", "清新/治愈"])
        self.assertEqual(r["t_illu_a"]["image_count"], 2)
        self.assertEqual(r["t_illu_a"]["attempt"], 1)
        self.assertIn("reason", r["t_illu_a"])
        self.assertEqual(r["t_cost"]["main_tag"], "穿搭")
        self.assertEqual(r["t_cost"]["sub_tags"], [], "非插画师即使模型多填 sub_tags 也必须清空")
        self.assertEqual(r["t_cos"]["main_tag"], "Coser")
        self.assertEqual(r["t_game"]["main_tag"], "游戏/资讯")
        self.assertEqual(r["t_unknown"]["main_tag"], "未分类")
        self.assertEqual(r["t_unknown"]["sub_tags"], [])
        self.assertTrue(r["t_unknown"].get("retained_unclassified"))
        # 状态持久化
        st = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["run_id"], snap["run_id"])
        self.assertEqual(st["processed"], 5)
        self.assertEqual(len(st["results"]), 5)
        self.assertNotIn("COMMANDCODE_API_KEY", self.state_path.read_text(encoding="utf-8"))
        # 写回落盘
        artists, doc = self._artists()
        self.assertEqual(doc["meta"], {"source": "fixture", "version": 3})
        self.assertEqual(len(doc["artists"]), 6)
        a = artists["t_illu_a"]
        self.assertEqual(a["main_tag"], "插画师")
        self.assertEqual(a["category"], "插画师")
        self.assertEqual(a["categories"], ["插画师", "特别关注"])
        self.assertEqual(a["sub_tags"], ["人物插画", "日系", "清新/治愈"])
        self.assertEqual(a["classified_by"], "dsh")
        self.assertTrue(a["classified_at"])
        self.assertEqual(a["keep_me"], {"x": 1})
        self.assertEqual(a["some_legacy"], "keep")
        self.assertEqual(a["classification"]["note"], "旧备注")
        self.assertEqual(a["classification"]["old_score"], 1)
        self.assertEqual(a["classification"]["reason"], PLAN["t_illu_a"]["reason"])
        self.assertEqual(a["classification"]["model"], "deepseek/deepseek-v4.1-flash")
        self.assertEqual(a["classification"]["provider"], "commandcode")
        self.assertEqual(a["classification"]["via"], "dsh-headless")
        self.assertEqual(a["classification"]["run_id"], snap["run_id"])
        self.assertEqual(a["classification"]["attempts"], 1)
        self.assertEqual(a["classification"]["image_count"], 2)
        self.assertEqual(a["classification"]["mode"], "ids")
        self.assertEqual(a["name"], "插画甲")
        self.assertEqual(a["bio"], "随缘更新，画风多变。所有图片均由 AI 生成，仅个人兴趣向。")
        self.assertEqual(len(a["representative_works"]), 2)
        b = artists["t_cost"]
        self.assertEqual((b["main_tag"], b["category"]), ("穿搭", "穿搭"))
        self.assertEqual(b["categories"], ["穿搭", "手作分享"])
        self.assertEqual(b["sub_tags"], [])
        self.assertEqual(b["classified_by"], "dsh")
        c = artists["t_cos"]
        self.assertEqual((c["main_tag"], c["category"], c["categories"], c["sub_tags"]),
                         ("Coser", "Coser", ["Coser"], []))
        d = artists["t_game"]
        self.assertEqual(d["main_tag"], "游戏/资讯")
        u = artists["t_unknown"]
        self.assertEqual(u["main_tag"], "未分类")
        self.assertNotIn("classified_by", u)
        self.assertEqual(u["categories"], ["未分类"])
        self.assertEqual(u["sub_tags"], [])
        self.assertNotIn("classification", u)
        # 备份：start 时先做一份初始安全备份，之后每批写回前各备份一次（合计 3 份）。
        # 初始/第一批的备份均为原始内容；最后一份含第一批写回、第二批尚未写。
        backups = self._backups()
        self.assertEqual(len(backups), 3)
        self.assertEqual(len(snap["backup_files"]), 3)
        for bp in backups:
            self.assertTrue(os.path.isfile(bp))
            self.assertEqual(json.loads(bp.read_text(encoding="utf-8"))["meta"]["version"], 3)
        b0, _ = self._artists(backups[0])
        self.assertEqual(b0["t_illu_a"]["main_tag"], "未分类")
        self.assertNotIn("classified_by", b0["t_illu_a"])
        b1a, _ = self._artists(backups[1])
        self.assertEqual(b1a["t_illu_a"]["main_tag"], "未分类", "第二份是 start 初始备份或每批写前备份：第一批写回前仍为原始")
        b1, _ = self._artists(backups[-1])
        self.assertEqual(b1["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(b1["t_game"]["main_tag"], "未分类")
        # 运行日志/事件流/prompt
        run_dir = self.runs / snap["run_id"]
        self.assertTrue((run_dir / "result.json").is_file())
        self.assertTrue((run_dir / "prompt_batch_01_attempt1.txt").is_file())
        self.assertTrue((run_dir / "prompt_batch_02_attempt1.txt").is_file())
        ev1 = [json.loads(x) for x in (run_dir / "events_batch_01_attempt1.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        reads = [e for e in ev1 if e.get("type") == "tool_call" and e.get("tool") == "read_image"]
        self.assertEqual(len(reads), 6)
        self.assertTrue(any(e.get("type") == "final" for e in ev1))
        # 原始字节确有变化，且不是整文件覆写掉未知字段
        self.assertNotEqual(self.artists_path.read_bytes(), before)

    def test_03_dry_run_writes_nothing(self):
        before = self.artists_path.read_bytes()
        snap = self._run("valid", ids=["t_illu_a", "t_cost", "t_cos"], dry_run=True, batch_size=2)
        self.assertEqual(snap["state"], "done")
        self.assertTrue(snap["dry_run"])
        self.assertEqual((snap["total"], snap["processed"], snap["failed"], snap["skipped"]), (3, 3, 0, 0))
        self.assertEqual((snap["written"], snap["unclassified_kept"]), (0, 0))
        r = self._by_id(snap["results"])
        self.assertTrue(r["t_illu_a"]["dry_run"])
        self.assertEqual(r["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(r["t_cost"]["main_tag"], "穿搭")
        self.assertEqual(self.artists_path.read_bytes(), before)
        self.assertEqual(self._backups(), [])
        st = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "done")
        self.assertTrue(st["dry_run"])
        self.assertEqual(st["written"], 0)

    def test_04_invalid_once_repaired(self):
        snap = self._run("invalid_once", ids=["t_illu_a", "t_cost"], batch_size=2, max_attempts=2)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["processed"], snap["failed"], snap["written"]), (2, 0, 2))
        r = self._by_id(snap["results"])
        for aid in ("t_illu_a", "t_cost"):
            self.assertTrue(r[aid]["ok"])
            self.assertEqual(r[aid]["attempt"], 2)
        self.assertEqual(r["t_illu_a"]["sub_tags"], ["人物插画", "日系", "清新/治愈"])
        run_dir = self.runs / snap["run_id"]
        p1 = (run_dir / "prompt_batch_01_attempt1.txt").read_text(encoding="utf-8")
        p2 = (run_dir / "prompt_batch_01_attempt2.txt").read_text(encoding="utf-8")
        self.assertNotIn("上一次输出存在的问题", p1)
        self.assertIn("上一次输出存在的问题", p2)
        self.assertIn("t_illu_a", p2.split("上一次输出存在的问题")[1])
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["classification"]["attempts"], 2)
        self.assertEqual(artists["t_cost"]["classification"]["attempts"], 2)

    def test_05_garbage_twice_fails_without_write(self):
        before = self.artists_path.read_bytes()
        snap = self._run("garbage_always", ids=["t_illu_a", "t_cost", "t_unknown"], batch_size=3, max_attempts=2, timeout=10)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["total"], snap["processed"], snap["failed"], snap["skipped"]), (3, 0, 3, 0))
        self.assertEqual((snap["written"], snap["unclassified_kept"]), (0, 0))
        self.assertEqual(len(snap["results"]), 3)
        for e in snap["results"]:
            self.assertFalse(e["ok"])
            self.assertEqual(e["main_tag"], "未分类")
            self.assertEqual(e["sub_tags"], [])
            self.assertTrue(e["error"])
            self.assertIn("JSON", e["error"])
        self.assertEqual(self.artists_path.read_bytes(), before)
        backups = self._backups()
        self.assertEqual(len(backups), 1, "失败重试全程只有 start 时的初始安全备份")
        self.assertEqual(backups[0].read_bytes(), before)
        run_dir = self.runs / snap["run_id"]
        self.assertTrue((run_dir / "prompt_batch_01_attempt2.txt").is_file())
        self.assertTrue((run_dir / "prompt_batch_01_attempt3.txt").exists() is False)

    def test_06_missing_id_once_repaired(self):
        snap = self._run("missing_once", ids=["t_illu_a", "t_cost"], batch_size=2, max_attempts=2)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["processed"], snap["failed"], snap["written"]), (2, 0, 2))
        r = self._by_id(snap["results"])
        self.assertTrue(r["t_illu_a"]["ok"])
        self.assertEqual(r["t_illu_a"]["attempt"], 2)
        self.assertTrue(r["t_cost"]["ok"])
        self.assertEqual(r["t_cost"]["attempt"], 1, "首轮已通过校验的 t_cost 不需要在修复轮重跑")

    def test_07_fenced_json_parsed(self):
        snap = self._run("fenced", ids=["t_illu_a", "t_cost"], batch_size=2, max_attempts=1)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["processed"], snap["failed"], snap["written"]), (2, 0, 2))
        r = self._by_id(snap["results"])
        self.assertTrue(r["t_illu_a"]["ok"])
        self.assertEqual(r["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(r["t_cost"]["main_tag"], "穿搭")

    def test_08_invalid_taxonomy_never_written(self):
        bad = dict(PLAN)
        bad["t_illu_a"] = {"main_tag": "插画师", "sub_tags": ["人物插画", "赛博朋克"], "reason": "自造画风"}
        before = self.artists_path.read_bytes()
        snap = self._run("valid", plan=bad, ids=["t_illu_a"], batch_size=1, max_attempts=2, timeout=10)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["processed"], snap["failed"], snap["written"]), (0, 1, 0))
        e = snap["results"][0]
        self.assertFalse(e["ok"])
        self.assertIn("赛博朋克", e["error"])
        self.assertEqual(self.artists_path.read_bytes(), before)
        backups = self._backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)
        self.assertTrue((self.runs / snap["run_id"] / "prompt_batch_01_attempt2.txt").is_file())

    def test_09_missing_subtags_locks_main_tag(self):
        snap = self._run("valid", mode="missing_subtags", batch_size=3, max_attempts=2)
        self.assertEqual(snap["state"], "done")
        self.assertEqual(snap["mode"], "missing_subtags")
        self.assertEqual((snap["total"], snap["processed"], snap["failed"], snap["written"]), (1, 1, 0, 1))
        r = snap["results"][0]
        self.assertEqual(r["id"], "t_existing")
        self.assertTrue(r["ok"])
        self.assertEqual(r["main_tag"], "插画师")
        self.assertEqual(r["sub_tags"], ["人物立绘", "厚涂", "暗黑/哥特"])
        artists, doc = self._artists()
        a = artists["t_existing"]
        self.assertEqual(a["main_tag"], "插画师", "补标不得改 main_tag")
        self.assertEqual(a["category"], "插画师")
        self.assertEqual(a["categories"], ["插画师", "我的自定义分类"], "补标不得改 categories")
        self.assertEqual(a["sub_tags"], ["人物立绘", "厚涂", "暗黑/哥特"])
        self.assertEqual(a["classified_by"], "dsh")
        self.assertTrue(a["classified_at"])
        self.assertEqual(a["classification"]["mode"], "missing_subtags")
        self.assertEqual(a["classification"]["reason"], PLAN["t_existing"]["reason"])
        self.assertEqual(a["classification"]["human"], True, "旧 classification 其它键保留")
        self.assertEqual(a["classification"]["run_id"], snap["run_id"])
        # 其他未分类画师不受影响
        self.assertEqual(artists["t_illu_a"]["main_tag"], "未分类")
        self.assertNotIn("classified_by", artists["t_illu_a"])
        # prompt 明确锁定
        p = (self.runs / snap["run_id"] / "prompt_batch_01_attempt1.txt").read_text(encoding="utf-8")
        self.assertIn("主标签已锁定", p)
        self.assertIn("禁止改判", p)
        self.assertNotIn("未分类：信息不足", p)
        # 已有次分类的插画师不再进入候选；无候选 → 同步 done、不再备份
        backups_before = len(self._backups())
        with self._env("valid"):
            snap2 = dc.start(mode="missing_subtags")
            self.assertEqual(snap2["state"], "done")
            self.assertEqual(snap2["total"], 0)
            self.assertFalse(snap2["running"])
        # 同步 done 的分支必须自己释放文件锁（否则后续任务拿不到锁、目录无法清理）
        probe_lock = dc._FileLock(self.data / "logs" / "dsh_classify.lock")
        self.assertTrue(probe_lock.acquire(), "无候选同步返回后文件锁仍被占用")
        probe_lock.release()
        self.assertEqual(len(self._backups()), backups_before)
        artists2, _ = self._artists()
        self.assertEqual(artists2["t_existing"]["sub_tags"], ["人物立绘", "厚涂", "暗黑/哥特"])

    def test_10_missing_subtags_non_illustrator_fails_no_write(self):
        bad = dict(PLAN)
        bad["t_existing"] = {"main_tag": "穿搭", "sub_tags": [], "reason": "模型想改判"}
        before = self.artists_path.read_bytes()
        snap = self._run("valid", plan=bad, mode="missing_subtags", batch_size=3, max_attempts=2, timeout=10)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["total"], snap["processed"], snap["failed"], snap["written"]), (1, 0, 1, 0))
        e = snap["results"][0]
        self.assertEqual(e["id"], "t_existing")
        self.assertFalse(e["ok"])
        self.assertEqual(e["main_tag"], "未分类")
        self.assertEqual(e["sub_tags"], [])
        self.assertIn("本模式要求 main_tag 保持「插画师」", e["error"])
        self.assertEqual(self.artists_path.read_bytes(), before, "非插画师结果不得改动档案")
        backups = self._backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)
        p = (self.runs / snap["run_id"] / "prompt_batch_01_attempt2.txt").read_text(encoding="utf-8")
        self.assertIn("上一次输出存在的问题", p)
        self.assertIn("主标签已锁定", p)

    def test_11_concurrent_change_not_overwritten(self):
        before_doc = json.loads(self.artists_path.read_text(encoding="utf-8"))
        orig = dc._merge_once
        calls = {"n": 0}

        def racing(job, records):
            calls["n"] += 1
            doc = json.loads(self.artists_path.read_text(encoding="utf-8"))
            for a in doc["artists"]:
                if a["id"] == "t_cost":
                    a["main_tag"] = "穿搭"
                    a["category"] = "穿搭"
                    a["categories"] = ["穿搭", "用户并发"]
                    a["classified_by"] = "user"
                    a["classified_at"] = "2026-01-01T00:00:00+08:00"
            self.artists_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            return orig(job, records)

        with mock.patch.object(dc, "_merge_once", side_effect=racing):
            snap = self._run("valid", ids=["t_illu_a", "t_cost"], batch_size=2, timeout=20)
        self.assertGreaterEqual(calls["n"], 1)
        self.assertEqual(snap["state"], "done", snap.get("error") or snap)
        self.assertEqual(snap["written"], 1)
        self.assertEqual(snap["failed"], 0)
        self.assertEqual(snap["skipped"], 1)
        self.assertEqual(snap["conflicts"], ["t_cost"])
        self.assertIn("t_cost", snap["skipped_ids"])
        r = self._by_id(snap["results"])
        self.assertTrue(r["t_illu_a"]["ok"])
        self.assertEqual(r["t_illu_a"]["main_tag"], "插画师")
        self.assertFalse(r["t_cost"]["ok"])
        self.assertEqual(r["t_cost"]["error"], "concurrent_change")
        self.assertIn("并发", r["t_cost"]["reason"])
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(artists["t_cost"]["main_tag"], "穿搭", "用户的并发分类必须保留")
        self.assertEqual(artists["t_cost"]["categories"], ["穿搭", "用户并发"])
        self.assertEqual(artists["t_cost"]["classified_by"], "user")
        self.assertEqual(artists["t_cost"]["classified_at"], "2026-01-01T00:00:00+08:00")
        # 备份保留并发后的状态；原 t_illu_a 仍是未分类
        backups = self._backups()
        self.assertEqual(len(backups), 2, "start 初始安全备份 + 批次写回前的并发后备份")
        first, _ = self._artists(backups[0])
        self.assertEqual(first["t_cost"]["main_tag"], "未分类", "初始备份是任务启动时的原始内容")
        self.assertNotIn("classified_by", first["t_cost"])
        self.assertEqual(first["t_illu_a"]["main_tag"], "未分类")
        b, _ = self._artists(backups[-1])
        self.assertEqual(b["t_cost"]["classified_by"], "user")
        self.assertEqual(b["t_cost"]["main_tag"], "穿搭")
        self.assertEqual(b["t_illu_a"]["main_tag"], "未分类")
        self.assertEqual(len(before_doc["artists"]), 6)

    def test_12_cancel_kills_child_and_reports_cancelled(self):
        mock_state = self.base / "mock_state"
        self._config(batch_size=2, timeout=60, max_attempts=2)
        with self._env("slow", extra={"DSH_MOCK_DELAY": "30", "DSH_MOCK_STATE_DIR": str(mock_state)}):
            t0 = time.monotonic()
            snap = dc.start(mode="ids", ids=["t_illu_a", "t_cost"])
            dt = time.monotonic() - t0
            self.assertLess(dt, 2.5, "start 必须后台快速返回")
            self.assertTrue(snap["running"])
            self.assertEqual(snap["state"], "running")
            self.assertEqual(snap["total"], 2)
            first_run_id = snap["run_id"]
            # 运行中再 start → conflict 快照（同一 run）
            snap2 = dc.start(mode="unclassified")
            self.assertTrue(snap2.get("conflict"))
            self.assertEqual(snap2["run_id"], first_run_id)
            self.assertIsNone(snap2.get("error"))
            # 等子进程真正起来
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and not (mock_state / "mock_pids.txt").is_file():
                time.sleep(0.05)
            self.assertTrue((mock_state / "mock_pids.txt").is_file(), "mock 子进程未启动")
            pid = int((mock_state / "mock_pids.txt").read_text(encoding="utf-8").split()[0])
            s = dc.status()
            self.assertTrue(s["running"])
            self.assertTrue(s.get("current") is not None)
            cancelled = dc.cancel()
            # cancel 最多等 3s；若刚好未收尾则轮询到终态
            if cancelled.get("running"):
                cancelled = self._wait(first_run_id, timeout=8)
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertFalse(cancelled["running"])
            self.assertTrue(cancelled["run_id"])
            self.assertTrue(cancelled["finished_at"])
            self.assertTrue(cancelled["cancel_requested"])
            self.assertEqual(cancelled["written"], 0)
            self.assertEqual(cancelled["results"], [])
            # 子进程确实被杀
            time.sleep(0.6)
            tl = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True)
            self.assertNotIn(str(pid), tl.stdout or "", "被取消的 mock 子进程仍存活: %r" % (tl.stdout,))
            # 终态持久化，稍后不被旧线程覆盖
            time.sleep(1.2)
            s2 = dc.status()
            self.assertEqual(s2["state"], "cancelled")
            self.assertEqual(s2["run_id"], first_run_id)
            self.assertFalse(s2["running"])
            st = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.assertEqual((st["state"], st["running"]), ("cancelled", False))
        backups = self._backups()
        self.assertEqual(len(backups), 1, "取消前 start 已做初始安全备份")
        self.assertEqual(backups[0].read_text(encoding="utf-8"), json.dumps(self.doc, ensure_ascii=False, indent=2))
        self.assertEqual(self.artists_path.read_text(encoding="utf-8"), json.dumps(self.doc, ensure_ascii=False, indent=2))
        # 取消后可以重新发起新任务
        snap3 = self._run("valid", ids=["t_illu_a"], batch_size=1)
        self.assertEqual(snap3["state"], "done")
        self.assertNotEqual(snap3["run_id"], first_run_id)
        self.assertEqual(snap3["written"], 1)

    def test_13_timeout_then_fail_no_write(self):
        before = self.artists_path.read_bytes()
        self._config(batch_size=1, timeout=0.8, max_attempts=2)
        t0 = time.monotonic()
        with self._env("slow", extra={"DSH_MOCK_DELAY": "10"}):
            snap = dc.start(mode="ids", ids=["t_illu_a"])
            self.assertTrue(snap["running"])
            final = self._wait(snap["run_id"], timeout=20)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 9.0, "超时后应终止子进程并重试，不应等待 mock 睡满 10s")
        self.assertEqual(final["state"], "done")
        self.assertEqual((final["total"], final["processed"], final["failed"], final["skipped"]), (1, 0, 1, 0))
        self.assertEqual(final["written"], 0)
        e = final["results"][0]
        self.assertFalse(e["ok"])
        self.assertIn("超时", e["error"])
        self.assertEqual(self.artists_path.read_bytes(), before)
        backups = self._backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)
        self.assertTrue((self.runs / final["run_id"] / "prompt_batch_01_attempt2.txt").is_file())
        self.assertTrue((self.runs / final["run_id"] / "events_batch_01_attempt2.jsonl").is_file())

    def test_14_fatal_provider_error_sets_error_state(self):
        before = self.artists_path.read_bytes()
        with self._env("fatal", plan=PLAN):
            self._config(batch_size=1, timeout=15, max_attempts=2)
            snap = dc.start(mode="ids", ids=["t_illu_a"])
            self.assertTrue(snap["running"])
            final = self._wait(snap["run_id"], timeout=15)
            self.assertEqual(final["state"], "error")
            self.assertFalse(final["running"])
            self.assertTrue(final["finished_at"])
            self.assertIn("DSH 自动分类暂不可用", final.get("error") or "")
            self.assertIn("MISSING_CREDENTIAL", final.get("error") or "")
            self.assertEqual(final["written"], 0)
        self.assertEqual(self.artists_path.read_bytes(), before)
        st = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["state"], "error")
        self.assertFalse(st["running"])

    def test_15_ids_skip_and_limit(self):
        snap = self._run("valid", ids=["no_such_id", "t_illu_a", "t_cost"], limit=1, batch_size=3)
        self.assertEqual(snap["state"], "done")
        self.assertEqual(snap["total"], 2, "1 个缺失 id + 1 个 limit 内候选")
        self.assertEqual((snap["processed"], snap["written"], snap["failed"]), (1, 1, 0))
        self.assertEqual(snap["skipped"], 1)
        self.assertIn("no_such_id", snap["skipped_ids"])
        self.assertEqual([x["id"] for x in snap["results"]], ["t_illu_a"])
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(artists["t_cost"]["main_tag"], "未分类", "limit=1 不应处理第二位")

    def test_16_cli_runner_status_and_logs(self):
        env = dict(os.environ)
        env.update({"DSH_MOCK_SCENARIO": "valid",
                    "DSH_MOCK_PLAN": json.dumps(PLAN, ensure_ascii=False)})
        for k in ("DSH_CLI_PATH", "DSH_CLI", "DSH_CLASSIFY_CLI"):
            env.pop(k, None)
        base_cmd = [sys.executable, "-X", "utf8", RUNNER,
                    "--data-dir", str(self.data), "--media-dir", str(self.media),
                    "--log-dir", str(self.runs), "--cli", MOCK, "--patch", PATCH]
        run_cmd = base_cmd + ["--batch-size", "3", "--timeout", "20", "--max-attempts", "2", "--max-images", "2",
                              "run", "--mode", "ids", "--ids", "t_illu_a,t_cost"]
        p = subprocess.run(run_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=40)
        self.assertEqual(p.returncode, 0, "CLI run 失败: %s\n%s" % (p.stdout[-2000:], p.stderr[-2000:]))
        snap = json.loads(p.stdout)
        self.assertEqual(snap["state"], "done")
        self.assertEqual((snap["processed"], snap["written"], snap["failed"]), (2, 2, 0))
        self.assertIn("processed=", p.stderr)
        self.assertTrue((self.runs / snap["run_id"] / "prompt_batch_01_attempt1.txt").is_file())
        # status 子命令（读持久化）
        p2 = subprocess.run(base_cmd + ["status"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=20)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        st = json.loads(p2.stdout)
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["written"], 2)
        self.assertEqual(st["run_id"], snap["run_id"])
        # cancel 子命令在空闲时安全返回终态快照
        p3 = subprocess.run(base_cmd + ["cancel"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=20)
        self.assertEqual(p3.returncode, 0, p3.stderr)
        self.assertEqual(json.loads(p3.stdout)["state"], "done")
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(artists["t_cost"]["main_tag"], "穿搭")
        # 只读核查补丁文件：不含密钥值，仅凭据引用名
        ptxt = Path(PATCH).read_text(encoding="utf-8")
        self.assertIn("apiKeyEnv: COMMANDCODE_API_KEY", ptxt)
        self.assertIn("input: [text, image]", ptxt)
        for marker in ("sk-", "COMMANDCODE_API_KEY=", "Bearer "):
            self.assertNotIn(marker, ptxt)

    def test_17_shared_lock_blocks_writer_until_release(self):
        """sync/curate/其它写者持有 curated 共享锁时，DSH 写回必须等待，不得抢写。"""
        before = self.artists_path.read_bytes()
        lock = acquire_curated_lock(curated_file=self.artists_path, timeout=2.0)
        try:
            with self._env("valid", plan=PLAN):
                self._config(curated_lock_timeout=8.0, batch_size=3)
                snap = dc.start(mode="ids", ids=["t_illu_a", "t_cost"])
                self.assertFalse(snap.get("conflict"))
                # 给 mock CLI 足够时间完成推理并到达写回阶段；共享锁仍被占用。
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline:
                    st = dc.status()
                    if st.get("processed", 0) >= 2 or not st.get("running"):
                        break
                    time.sleep(0.05)
                time.sleep(0.8)
                mid = dc.status()
                self.assertTrue(mid.get("running"), "共享锁未释放时 runner 应仍在等待写回：%r" % (mid.get("state"),))
                self.assertEqual(mid.get("written"), 0)
                self.assertEqual(mid.get("state"), "running")
                backups_mid = self._backups()
                self.assertEqual(len(backups_mid), 1, "等待锁期间只能有 start 初始安全备份，不应产生写回备份")
                self.assertEqual(backups_mid[0].read_bytes(), before)
                artists_mid, _ = self._artists()
                self.assertEqual(artists_mid["t_illu_a"]["main_tag"], "未分类")
                self.assertEqual(artists_mid["t_cost"]["main_tag"], "未分类")
        finally:
            lock.release()
        done = self._wait(snap["run_id"], timeout=25.0)
        self.assertEqual(done["state"], "done", done)
        self.assertEqual((done["processed"], done["written"], done["failed"]), (2, 2, 0))
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["main_tag"], "插画师")
        self.assertEqual(artists["t_cost"]["main_tag"], "穿搭")
        self.assertEqual(len(self._backups()), 2, "start 初始安全备份 + 1 次写回前备份")
        self.assertEqual(self._backups()[0].read_bytes(), before)

    def test_18_shared_lock_timeout_sets_error_and_no_write(self):
        """共享锁等待超时：终态必须是 error（保留原因），不得静默 done、不得写盘。"""
        before = self.artists_path.read_bytes()
        lock = acquire_curated_lock(curated_file=self.artists_path, timeout=2.0)
        try:
            with self._env("valid", plan=PLAN):
                self._config(curated_lock_timeout=0.4, batch_size=3)
                snap = dc.start(mode="ids", ids=["t_illu_a", "t_cost"])
                self.assertFalse(snap.get("conflict"))
                done = self._wait(snap["run_id"], timeout=15.0)
        finally:
            lock.release()
        self.assertEqual(done["state"], "error", done)
        self.assertFalse(done["running"])
        self.assertEqual(done["written"], 0)
        backups = self._backups()
        self.assertEqual(len(backups), 1, "锁超时错误路径只保留 start 初始安全备份，不应写盘/写回备份")
        self.assertEqual(backups[0].read_bytes(), before)
        artists, _ = self._artists()
        self.assertEqual(artists["t_illu_a"]["main_tag"], "未分类")
        self.assertEqual(artists["t_cost"]["main_tag"], "未分类")
        self.assertIn("写回中止", done.get("error") or "")
        self.assertTrue(done.get("finished_at"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
