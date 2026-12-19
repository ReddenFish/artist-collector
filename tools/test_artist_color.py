# -*- coding: utf-8 -*-
"""画师持久化颜色标签 color 隔离测试（不触碰真实 data / 真实 8788）。

契约：
- color 仅允许 ""（无颜色，清除）或 8 个小写颜色键：
  red / orange / yellow / green / blue / purple / pink / gray；
- PATCH /api/artists/<id> 其它值返回 400 invalid_color（中文错误），且不产生任何写入；
- GET /api/artists 列表每项与 GET /api/artists/<id> 详情均返回 color；历史数据缺失、
  null、非字符串或非 8 色键按 "" 归一化，且 GET 不回写磁盘；
- PATCH 为 read-modify-write：只提交 color 不清除其它字段；提交其它字段（收藏/置顶/
  folder/main_tag/sub_tags/tags/备注/简介等）也不清除已有 color；
- 成功写入 curated/artists.json、保留原 .bak 备份与其它字段，并同步 imported 镜像；
- tools/curate.py 的 _preserve_existing / build_imported / 全量重建均保留 color。

运行： python -X utf8 tools/test_artist_color.py -v
"""
import copy
import hashlib
import importlib.util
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

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import server  # noqa: E402

COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "gray")


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _http(port, method, path, body=None, raw_body=None, timeout=10):
    data = None
    headers = {}
    if raw_body is not None:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        headers["Content-Type"] = "application/json"
    elif body is not None:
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


def _artist(aid, name, order, **extra):
    base = {
        "id": aid,
        "name": name,
        "nickname": name,
        "platform": "twitter",
        "platform_label": "Twitter/X",
        "source": "url_import",
        "profile_url": "https://x.com/" + aid,
        "avatar": "images/imported/%s/avatar.png" % aid,
        "bio": "简介原文-" + aid,
        "main_tag": "插画师",
        "category": "插画师",
        "categories": ["插画师"],
        "sub_tags": ["日系"],
        "tags": ["标签A", "标签B"],
        "style_tags": ["日系"],
        "notes_note": "备注原文-" + aid,
        "folder_id": "f_root_artist",
        "is_artist": True,
        "is_favorite": True,
        "is_pinned": False,
        "following_order": order,
        "stats": {"followers": 100, "following": 50, "likes_collects": 30, "posted": 20},
        "representative_works": [
            {"image": "images/imported/%s/work1.png" % aid, "title": "代表作1", "likes": 11, "url": "https://x.com/%s/status/1" % aid},
        ],
        "raw_import": {"imported_via": "url"},
    }
    base.update(extra)
    return base


class CurateColorHelperTests(unittest.TestCase):
    """tools/curate.py 重建/镜像函数对 color 的保留（独立临时目录，不改真实 data）。"""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="artist_color_curate_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        spec = importlib.util.spec_from_file_location("curate_color_test_mod", str(TOOLS_DIR / "curate.py"))
        self.curate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.curate)
        self.curate.configure_data_dir(str(self.tmpdir))

    def test_preserve_existing_keeps_color_including_clear(self):
        target = {"id": "a", "name": "新名字", "color": "red"}
        old = {"id": "a", "name": "旧名字", "color": "green", "is_favorite": True, "folder_id": "f_root_artist"}
        self.curate._preserve_existing(target, old, editable=set())
        self.assertEqual(target["color"], "green")
        self.assertEqual(target["name"], "新名字")
        self.assertTrue(target["is_favorite"])
        self.assertEqual(target["folder_id"], "f_root_artist")

        # 即使候选新值为 ""/缺失，旧颜色也必须无条件保留。
        for candidate_color in ("", None):
            target = {"id": "a", "name": "新名字"}
            if candidate_color is None:
                target["color"] = None
            else:
                target["color"] = candidate_color
            self.curate._preserve_existing(target, {"id": "a", "color": "purple"}, editable=set())
            self.assertEqual(target["color"], "purple")
        # 旧档案没有 color 字段时，不凭空覆盖候选值。
        target = {"id": "a", "color": "blue"}
        self.curate._preserve_existing(target, {"id": "a", "name": "旧"}, editable=set())
        self.assertEqual(target["color"], "blue")

    def test_build_imported_color_from_mirror_and_existing_override(self):
        mirror_artists = [
            {"id": "mirror_new_twitter", "name": "镜像新画师", "platform": "twitter", "color": "blue"},
            {"id": "mirror_following_override", "name": "关注旧色优先", "platform": "pixiv",
             "raw_import": {"imported_via": "following"}, "color": "blue"},
            {"id": "mirror_following_nonstring", "name": "非法类型按空", "platform": "pixiv",
             "raw_import": {"imported_via": "following"}, "color": 123},
            {"id": "mirror_nonstring", "name": "非字符串按空", "platform": "twitter", "color": ["red"]},
            {"id": "mirror_following_clear", "name": "旧色保留", "platform": "pixiv",
             "raw_import": {"imported_via": "following"}, "color": ""},
        ]
        _write_json(self.tmpdir / "imported" / "artists.json", {"version": 1, "artists": mirror_artists})
        existing_by_id = {
            "mirror_following_override": {"id": "mirror_following_override", "name": "旧", "platform": "pixiv",
                                         "source": "curated", "color": "green", "folder_id": "f_root_artist"},
            "mirror_following_nonstring": {"id": "mirror_following_nonstring", "name": "旧", "platform": "pixiv",
                                          "source": "curated"},
            "mirror_following_clear": {"id": "mirror_following_clear", "name": "旧", "platform": "pixiv",
                                      "source": "curated", "color": "purple"},
            "existing_url_import": {"id": "existing_url_import", "name": "已有导入", "platform": "twitter",
                                    "source": "url_import", "color": "pink"},
        }
        out = self.curate.build_imported(existing_by_id, "2026-12-19 12:00:00")
        by_id = {a["id"]: a for a in out}
        self.assertEqual(by_id["mirror_new_twitter"]["color"], "blue", "镜像新画师 color 应带入重建档案")
        self.assertEqual(by_id["mirror_following_override"]["color"], "green", "旧 curated color 必须覆盖镜像候选值")
        self.assertEqual(by_id["mirror_following_override"]["folder_id"], "f_root_artist")
        self.assertEqual(by_id["mirror_following_nonstring"]["color"], "", "镜像非字符串 color 应归一为 ''")
        self.assertEqual(by_id["mirror_nonstring"]["color"], "", "镜像非字符串 color 应归一为 ''")
        self.assertEqual(by_id["mirror_following_clear"]["color"], "purple", "旧 color 不应被镜像空值清除")
        self.assertEqual(by_id["existing_url_import"]["color"], "pink", "已导入画师深拷贝保留 color")


class ArtistColorHttpTests(unittest.TestCase):
    """隔离副本 + 随机端口启动真实 server.py，验证 GET/PATCH/持久化/镜像/重建。"""

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="artist_color_test_"))
        cls.data_dir = cls.tmpdir / "data"
        cls.curated_path = cls.data_dir / "curated" / "artists.json"
        cls.mirror_path = cls.data_dir / "imported" / "artists.json"
        cls.bak_path = cls.data_dir / "curated" / "artists.json.bak"
        cls.color_artist = _artist("color_artist", "颜色测试画师", 1)
        cls.legacy_artist = _artist("legacy_artist", "历史十六进制画师", 2, color="#ff0000")
        cls.plain_artist = _artist("plain_artist", "无颜色字段画师", 3)
        cls.raw_by_id = {a["id"]: a for a in (cls.color_artist, cls.legacy_artist, cls.plain_artist)}
        _write_json(cls.curated_path, {
            "version": 2, "generated_at": "2026-12-19 10:00:00",
            "artists": [copy.deepcopy(cls.color_artist), copy.deepcopy(cls.legacy_artist), copy.deepcopy(cls.plain_artist)],
        })
        _write_json(cls.mirror_path, {
            "version": 1, "updated_at": "2026-12-19 10:00:00",
            "artists": [copy.deepcopy(cls.color_artist), copy.deepcopy(cls.legacy_artist), copy.deepcopy(cls.plain_artist)],
        })
        # curate 全量重建依赖 raw 采集文件；临时副本提供空数据，仅重建 imported/镜像部分。
        raw_dir = cls.data_dir / "raw"
        _write_json(raw_dir / "xhs_profiles.json", {"users": []})
        _write_json(raw_dir / "pixiv_profiles.json", {"users": []})
        _write_json(raw_dir / "pixiv_extra_profiles.json", {"users": []})
        cls.server = TempServer(cls.data_dir)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)

    # -- 基础辅助 ---------------------------------------------------------
    def _get_list(self):
        status, payload = _http(self.server.port, "GET", "/api/artists")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        return payload

    def _get_detail(self, aid):
        status, payload = _http(self.server.port, "GET", "/api/artists/" + aid)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        return payload

    def _patch(self, aid, body, expect=200):
        status, payload = _http(self.server.port, "PATCH", "/api/artists/" + aid, body=body)
        self.assertEqual(status, expect, "PATCH %r -> %s %r" % (body, status, payload))
        return payload

    def _disk_artist(self, aid, path=None):
        raw = _read_json(path or self.curated_path)
        for item in raw.get("artists") or []:
            if item.get("id") == aid:
                return item
        self.fail("磁盘中未找到画师 %s" % aid)

    def _mirror_artist(self, aid):
        return self._disk_artist(aid, self.mirror_path)

    def _assert_color_everywhere(self, aid, expected):
        listed = {a["id"]: a for a in self._get_list()["artists"]}
        self.assertEqual(listed[aid]["color"], expected, "列表 color")
        self.assertEqual(self._get_detail(aid)["artist"]["color"], expected, "详情 color")
        # 磁盘允许保留历史非法值或缺失字段；按 GET 契约归一化后必须等于 expected。
        disk_color = self._disk_artist(aid).get("color")
        self.assertEqual(disk_color if disk_color in COLORS else "", expected, "curated 磁盘 color（归一化）")
        mirror_color = self._mirror_artist(aid).get("color")
        self.assertEqual(mirror_color if mirror_color in COLORS else "", expected, "imported 镜像 color（归一化）")

    # -- 测试 -------------------------------------------------------------
    def test_01_get_defaults_legacy_normalize_without_disk_write(self):
        curated_before = _sha256(self.curated_path)
        mirror_before = _sha256(self.mirror_path)
        payload = self._get_list()
        self.assertEqual(payload.get("total"), 3)
        by_id = {a["id"]: a for a in payload["artists"]}
        for aid in ("color_artist", "legacy_artist", "plain_artist"):
            self.assertIn("color", by_id[aid], "列表每项必须包含 color")
            self.assertEqual(by_id[aid]["color"], "", aid)
        self.assertEqual(self._get_detail("color_artist")["artist"]["color"], "")
        self.assertEqual(self._get_detail("legacy_artist")["artist"]["color"], "", "历史 #ff0000 非 8 色键应归一为 ''")
        self.assertEqual(self._get_detail("plain_artist")["artist"]["color"], "", "缺失 color 应归一为 ''")
        # GET 不得回写：历史 #ff0000 原样保留在磁盘，plain 仍无 color 字段。
        self.assertEqual(_sha256(self.curated_path), curated_before, "GET 不得改写 curated")
        self.assertEqual(_sha256(self.mirror_path), mirror_before, "GET 不得改写 imported 镜像")
        self.assertEqual(self._disk_artist("legacy_artist")["color"], "#ff0000")
        self.assertNotIn("color", self._disk_artist("plain_artist"))

    def test_02_set_and_clear_color_persists_curated_mirror_backup(self):
        pre_raw = _read_json(self.curated_path)
        pre_artist = copy.deepcopy(self._disk_artist("color_artist"))
        self.assertNotIn("color", pre_artist)
        # 首次设置：只提交 color，其它字段必须原样保留。
        resp = self._patch("color_artist", {"color": "red"})
        self.assertEqual(resp["artist"]["color"], "red")
        self.assertTrue(resp.get("backup"))
        for key, value in pre_artist.items():
            self.assertEqual(resp["artist"].get(key), value, "仅 PATCH color 不得改变字段 %s" % key)
        self.assertEqual(resp["artist"]["is_favorite"], True)
        self.assertEqual(resp["artist"]["is_pinned"], False)
        self.assertEqual(resp["artist"]["main_tag"], "插画师")
        self.assertEqual(resp["artist"]["sub_tags"], ["日系"])
        self.assertEqual(resp["artist"]["tags"], ["标签A", "标签B"])
        self.assertEqual(resp["artist"]["folder_id"], "f_root_artist")
        # 旧备份逻辑：.bak 为 PATCH 前的完整文档。
        self.assertTrue(self.bak_path.is_file(), "PATCH 应生成 curated/artists.json.bak")
        self.assertEqual(_read_json(self.bak_path), pre_raw)
        disk = self._disk_artist("color_artist")
        self.assertEqual(disk["color"], "red")
        for key, value in pre_artist.items():
            self.assertEqual(disk.get(key), value, "持久化后字段 %s 被意外改变" % key)
        self.assertEqual(self._mirror_artist("color_artist")["color"], "red", "PATCH 后应同步 imported 镜像")
        self.assertEqual(self._mirror_artist("color_artist")["name"], "颜色测试画师")
        self.assertEqual(self._mirror_artist("color_artist")["is_favorite"], True)
        self._assert_color_everywhere("color_artist", "red")
        # 未受影响的其它画师不丢字段/不被加 color。
        self.assertNotIn("color", self._disk_artist("plain_artist"))

        # 清除：传空字符串，仍保留其它字段与镜像同步，.bak 为上一次（red）状态。
        red_raw = _read_json(self.curated_path)
        resp = self._patch("color_artist", {"color": ""})
        self.assertEqual(resp["artist"]["color"], "")
        self.assertEqual(_read_json(self.bak_path), red_raw)
        disk = self._disk_artist("color_artist")
        self.assertEqual(disk["color"], "")
        for key, value in pre_artist.items():
            self.assertEqual(disk.get(key), value, "清除 color 后字段 %s 被意外改变" % key)
        self.assertEqual(self._mirror_artist("color_artist")["color"], "")
        self._assert_color_everywhere("color_artist", "")

    def test_03_all_eight_colors_accepted_and_rendered(self):
        self.assertEqual(COLORS, server.ARTIST_COLORS)
        for color in COLORS:
            resp = self._patch("color_artist", {"color": color})
            self.assertEqual(resp["artist"]["color"], color)
            self._assert_color_everywhere("color_artist", color)
            # 每次 PATCH 都在隔离副本内正确备份上一状态。
            self.assertEqual(_read_json(self.bak_path)["artists"][0].get("color"),
                             COLORS[COLORS.index(color) - 1] if COLORS.index(color) > 0 else "")
        # 恢复无颜色，避免影响后续测试的基线假设。
        resp = self._patch("color_artist", {"color": ""})
        self.assertEqual(resp["artist"]["color"], "")
        self._assert_color_everywhere("color_artist", "")

    def test_04_invalid_colors_rejected_400_and_atomic(self):
        self._patch("color_artist", {"color": "green"})
        curated_before = _sha256(self.curated_path)
        mirror_before = _sha256(self.mirror_path)
        raw_before = self._disk_artist("color_artist")
        invalid_values = [
            "#ff0000", "#FF0000", "#ff0000ff", "#f00", "Red", "RED", " red", "red ", "red\n",
            "red,blue", "teal", "grey", "rainbow", "透明", "0", None, 123, 1.5, True, False,
            ["red"], {"color": "red"}, "red/blue", "color-red",
        ]
        for value in invalid_values:
            payload = self._patch("color_artist", {"color": value}, expect=400)
            self.assertIsInstance(payload, dict, value)
            self.assertFalse(payload.get("ok"), value)
            self.assertEqual(payload.get("error"), "invalid_color", "非法值 %r 应返回 invalid_color：%r" % (value, payload))
            message = payload.get("message") or ""
            self.assertIn("color", message, "错误信息应说明 color 字段：%r" % message)
            self.assertRegex(message, r"[\u4e00-\u9fff]", "错误信息应为中文：%r" % message)
            self.assertIn("red", message)
            self.assertIn("gray", message)
        # 非法值（含与合法字段混合）必须原子拒绝：磁盘/镜像/GET 状态完全不变。
        for body in (
            {"color": "#123456", "name": "不应被写入"},
            {"name": "不应被写入2", "color": "teal"},
            {"color": "orange", "is_favorite": False, "note_unknown": 1},
            {"color": "orange", "is_favorite": "not-bool", "is_pinned": "bad"},
        ):
            payload = self._patch("color_artist", body, expect=400)
            self.assertFalse(payload.get("ok"))
            self.assertIn(payload.get("error"), ("invalid_color", "field_not_allowed", "invalid_is_favorite", "invalid_is_pinned"), payload)
        self.assertEqual(_sha256(self.curated_path), curated_before, "400 不得改写 curated")
        self.assertEqual(_sha256(self.mirror_path), mirror_before, "400 不得改写 imported 镜像")
        self.assertEqual(self._disk_artist("color_artist"), raw_before)
        self.assertEqual(self._disk_artist("color_artist")["name"], "颜色测试画师")
        self.assertEqual(self._disk_artist("color_artist")["is_favorite"], True)
        self._assert_color_everywhere("color_artist", "green")
        # 空 PATCH 保持既有 400 empty_patch；纯未知字段保持 400 field_not_allowed。
        payload = self._patch("color_artist", {}, expect=400)
        self.assertEqual(payload.get("error"), "empty_patch")
        payload = self._patch("color_artist", {"colour": "red"}, expect=400)
        self.assertEqual(payload.get("error"), "field_not_allowed")
        self.assertIn("color", payload.get("message") or "")
        # 非 JSON 对象请求体同样 400 且不写入。
        payload = self._patch("color_artist", ["color", "red"], expect=400)
        self.assertFalse(payload.get("ok"))
        self.assertEqual(_sha256(self.curated_path), curated_before)
        self._assert_color_everywhere("color_artist", "green")
        self._patch("color_artist", {"color": ""})

    def test_05_other_patch_fields_never_clear_or_lose_color(self):
        resp = self._patch("color_artist", {"color": "purple"})
        self.assertEqual(resp["artist"]["color"], "purple")
        steps = [
            ({"is_favorite": False}, lambda a: self.assertEqual(a["is_favorite"], False)),
            ({"is_pinned": True}, lambda a: self.assertEqual(a["is_pinned"], True)),
            ({"folder_id": "f_root_outfit"}, lambda a: self.assertEqual(a["folder_id"], "f_root_outfit")),
            ({"main_tag": "插画师"}, lambda a: self.assertEqual(a["main_tag"], "插画师")),
            ({"folder_id": "f_root_artist"}, lambda a: self.assertEqual(a["folder_id"], "f_root_artist")),
            ({"sub_tags": []}, lambda a: self.assertEqual(a["sub_tags"], [])),
            ({"sub_tags": ["日系", "人物插画"]}, lambda a: self.assertEqual(a["sub_tags"], ["日系", "人物插画"])),
            ({"tags": ["新标签", "标签C"]}, lambda a: self.assertEqual(a["tags"], ["新标签", "标签C"])),
            ({"notes_note": "新备注"}, lambda a: self.assertEqual(a["notes_note"], "新备注")),
            ({"bio": "新简介", "name": "改名后的画师"}, lambda a: (self.assertEqual(a["bio"], "新简介"),
                                                                    self.assertEqual(a["name"], "改名后的画师"))),
            ({"profile_url": "https://x.com/color_artist_new"},
             lambda a: self.assertEqual(a["profile_url"], "https://x.com/color_artist_new")),
            ({"style_tags": ["厚涂"]}, lambda a: self.assertEqual(a["style_tags"], ["厚涂"])),
            ({"is_favorite": True}, lambda a: self.assertEqual(a["is_favorite"], True)),
            ({"is_pinned": False}, lambda a: self.assertEqual(a["is_pinned"], False)),
        ]
        for body, check in steps:
            resp = self._patch("color_artist", body)
            artist = resp["artist"]
            self.assertEqual(artist["color"], "purple", "PATCH %r 后响应 color 丢失" % (body,))
            check(artist)
            disk = self._disk_artist("color_artist")
            self.assertEqual(disk.get("color"), "purple", "PATCH %r 后磁盘 color 丢失" % (body,))
            self.assertEqual(self._mirror_artist("color_artist").get("color"), "purple",
                             "PATCH %r 后镜像 color 丢失" % (body,))
            listed = {a["id"]: a for a in self._get_list()["artists"]}
            self.assertEqual(listed["color_artist"]["color"], "purple", "PATCH %r 后列表 color 丢失" % (body,))
            self.assertEqual(self._get_detail("color_artist")["artist"]["color"], "purple")
        # 连续各种 PATCH 之后，之前写入的其它字段也都还在（read-modify-write 无覆盖）。
        final = self._disk_artist("color_artist")
        self.assertEqual(final["color"], "purple")
        self.assertEqual(final["name"], "改名后的画师")
        self.assertEqual(final["bio"], "新简介")
        self.assertEqual(final["notes_note"], "新备注")
        self.assertEqual(final["tags"], ["新标签", "标签C"])
        self.assertEqual(final["sub_tags"], ["日系", "人物插画"])
        self.assertEqual(final["style_tags"], ["厚涂"])
        self.assertEqual(final["is_favorite"], True)
        self.assertEqual(final["is_pinned"], False)
        self.assertEqual(final["folder_id"], "f_root_artist")
        self.assertEqual(final["profile_url"], "https://x.com/color_artist_new")
        # 同一次 PATCH 同时提交 color 与其它字段：两者都生效且互不覆盖。
        resp = self._patch("color_artist", {"color": "orange", "is_favorite": False, "tags": ["组合标签"]})
        self.assertEqual(resp["artist"]["color"], "orange")
        self.assertEqual(resp["artist"]["is_favorite"], False)
        self.assertEqual(resp["artist"]["tags"], ["组合标签"])
        self.assertEqual(resp["artist"]["is_pinned"], False)
        self.assertEqual(resp["artist"]["name"], "改名后的画师")
        self._assert_color_everywhere("color_artist", "orange")
        self._patch("color_artist", {"color": ""})

    def test_06_plain_and_legacy_artists_preserve_existing_raw_on_unrelated_patch(self):
        # plain：完全无 color 字段；无关 PATCH 后仍缺失（GET 归一化 ""），再只 PATCH color 也能写入。
        self.assertNotIn("color", self._disk_artist("plain_artist"))
        resp = self._patch("plain_artist", {"is_favorite": False})
        self.assertEqual(resp["artist"]["color"], "")
        self.assertEqual(resp["artist"]["is_favorite"], False)
        self.assertNotIn("color", self._disk_artist("plain_artist"))
        self._assert_color_everywhere("plain_artist", "")
        resp = self._patch("plain_artist", {"color": "blue"})
        self.assertEqual(resp["artist"]["color"], "blue")
        self.assertEqual(self._disk_artist("plain_artist")["is_favorite"], False)
        self._assert_color_everywhere("plain_artist", "blue")
        self._patch("plain_artist", {"color": ""})
        self._assert_color_everywhere("plain_artist", "")

        # legacy：历史非法十六进制原值保留在磁盘（不回写/不丢历史），GET 始终归一化为 ""。
        self.assertEqual(self._disk_artist("legacy_artist")["color"], "#ff0000")
        self.assertEqual(self._get_detail("legacy_artist")["artist"]["color"], "")
        resp = self._patch("legacy_artist", {"notes_note": "历史档案无关修改"})
        self.assertEqual(resp["artist"]["color"], "")
        self.assertEqual(resp["artist"]["notes_note"], "历史档案无关修改")
        self.assertEqual(self._disk_artist("legacy_artist")["color"], "#ff0000", "无关 PATCH 不得丢弃历史原值")
        self.assertEqual(self._mirror_artist("legacy_artist")["color"], "#ff0000")
        self._assert_color_everywhere("legacy_artist", "")
        # 显式设置合法颜色后旧值被替换，GET 返回新颜色。
        resp = self._patch("legacy_artist", {"color": "gray"})
        self.assertEqual(resp["artist"]["color"], "gray")
        self._assert_color_everywhere("legacy_artist", "gray")

    def test_07_curate_full_rebuild_preserves_color_and_mirror_fallback(self):
        # 本测试自身保证状态，不依赖前面测试执行顺序。
        self._patch("color_artist", {"color": "green"})
        self._patch("legacy_artist", {"color": "pink"})
        self._patch("plain_artist", {"color": "blue"})
        curated_before = _read_json(self.curated_path)
        color_before = {a["id"]: a.get("color") for a in curated_before["artists"]}
        # 镜像中追加一个仅存在于 imported 的画师（模拟 URL 导入镜像待重建），验证 build_imported color 字段。
        mirror = _read_json(self.mirror_path)
        mirror_ids = [a.get("id") for a in mirror["artists"]]
        self.assertNotIn("mirror_only_artist", mirror_ids)
        mirror["artists"].append({
            "id": "mirror_only_artist", "name": "仅镜像画师", "platform": "twitter",
            "platform_label": "Twitter/X", "source": "url_import", "color": "orange",
            "is_artist": True, "is_favorite": False, "is_pinned": False,
            "main_tag": "插画师", "category": "插画师", "categories": ["插画师"],
            "bio": "来自镜像", "avatar": "", "following_order": 9,
            "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
            "representative_works": [],
        })
        _write_json(self.mirror_path, mirror)

        spec = importlib.util.spec_from_file_location("curate_full_rebuild_test_mod", str(TOOLS_DIR / "curate.py"))
        curate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(curate)
        # 先导入再切换数据目录，确保模块默认目录指向临时副本而非真实 data。
        curate.configure_data_dir(str(self.data_dir))
        self.assertEqual(curate.CURATED.resolve(), self.curated_path.resolve())
        self.assertEqual(curate.MIRROR.resolve(), self.mirror_path.resolve())
        rc = curate.main(["--data-dir", str(self.data_dir), "--quiet"])
        self.assertEqual(rc, 0, "隔离副本上的 curate 重建应成功")

        rebuilt = _read_json(self.curated_path)
        by_id = {a["id"]: a for a in rebuilt["artists"]}
        self.assertIn("mirror_only_artist", by_id)
        self.assertEqual(by_id["mirror_only_artist"]["color"], "orange")
        for aid, expected in color_before.items():
            self.assertIn(aid, by_id, "curate 重建不得丢失画师 %s" % aid)
            self.assertEqual(by_id[aid].get("color"), expected, "curate 重建后画师 %s 的 color 丢失" % aid)
        # 重建后重新 GET：颜色仍可见，且历史非法值仍按 "" 暴露。
        listed = {a["id"]: a for a in self._get_list()["artists"]}
        self.assertEqual(listed["color_artist"]["color"], "green")
        self.assertEqual(listed["legacy_artist"]["color"], "pink")
        self.assertEqual(listed["plain_artist"]["color"], "blue")
        self.assertEqual(listed["mirror_only_artist"]["color"], "orange")
        self.assertEqual(self._get_detail("mirror_only_artist")["artist"]["color"], "orange")
        self.assertEqual(self._get_detail("color_artist")["artist"]["color"], "green")
        # 隔离副本的镜像未因 curate 丢失颜色；真实 data 未参与（临时根目录断言）。
        mirror_after = {a["id"]: a for a in _read_json(self.mirror_path)["artists"]}
        self.assertEqual(mirror_after["color_artist"]["color"], "green")
        self.assertEqual(mirror_after["mirror_only_artist"]["color"], "orange")


if __name__ == "__main__":
    unittest.main(verbosity=2)
