# -*- coding: utf-8 -*-
"""目录带颜色：文件夹调色板隔离测试（不写真实 data、不重启真实 8788）。

覆盖：
- folders.py 纯逻辑：8 色白名单 / 空串清除 / 非法类型与未知颜色 invalid_color；
  plan_update_folder 的 color（单改、清除、与 name 同改、保留其他字段、原列表不变）；
  旧文件夹（无 color）读入按 ""、build_payload（folders 与 tree）均带 color；
- 隔离临时 data + 随机独立端口启动真实 app/server.py：
  GET /api/folders 旧数据全部 color="" 且不写盘；
  8 色逐一 PATCH -> GET 持久化；清除颜色；内置根/自建根/子目录均能上色；
  与 rename 同一 PATCH；非法值/None/未知值 400 invalid_color 且不落盘；
  未知 folder 404、空 PATCH 400 empty_patch、多字段中任一非法整体拒绝；
  原子写备份 folders.json.bak、curated 共享锁文件存在、curated artists 字节不变；
  重启隔离服务后颜色仍在；测试前后真实 data/folders.json 字节不变。

运行： python -X utf8 tools/test_folder_color.py -v
"""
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
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import folders as fmod  # noqa: E402

COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "gray")
REAL_FOLDERS = ROOT / "data" / "folders.json"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _http(port, method, path, body=None, raw_body=None, timeout=15):
    data = None
    headers = {}
    if raw_body is not None:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (port, path), data=data, headers=headers, method=method)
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


def _tree_nodes(tree):
    out = []
    for node in tree or []:
        out.append(node)
        out.extend(_tree_nodes(node.get("children")))
    return out


class TempServer:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir.parent / ("folder_color_server_%d.log" % int(time.time() * 1000))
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
        self._logf = open(self.log_path, "wb")
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=self._logf, stderr=subprocess.STDOUT)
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

    def tail(self, limit=5000):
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


class FolderColorLogicTests(unittest.TestCase):
    def test_whitelist_and_invalid_values(self):
        self.assertEqual(tuple(fmod.FOLDER_COLORS), COLORS)
        for color in COLORS:
            self.assertEqual(fmod.normalize_folder_color(color), color)
        self.assertEqual(fmod.normalize_folder_color(""), "")
        for bad in (None, 123, 1.5, True, [], {}, "cyan", "RED", " red ", "blue ", "红色"):
            with self.assertRaises(fmod.FolderError, msg=repr(bad)) as ctx:
                fmod.normalize_folder_color(bad)
            exc = ctx.exception
            self.assertEqual(exc.status, 400, bad)
            self.assertEqual(exc.code, "invalid_color", bad)
            self.assertIsInstance(exc.message, str)
            self.assertTrue(exc.message.strip(), bad)
            self.assertIn("color", exc.message, bad)
        with self.assertRaises(fmod.FolderError) as ctx:
            fmod.normalize_folder_color(None)
        self.assertIn("null", ctx.exception.message)
        self.assertIn("空字符串", ctx.exception.message)

    def test_old_folders_without_color_default_empty_and_read_only(self):
        old = [
            {"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0},
            {"id": "f_old_child", "name": "旧子目录", "parent_id": "f_root_artist", "order": 0},
        ]
        snapshot = json.dumps(old, ensure_ascii=False, sort_keys=True)
        payload = fmod.build_payload(old, [])
        self.assertEqual(json.dumps(old, ensure_ascii=False, sort_keys=True), snapshot)
        for node in payload["folders"]:
            self.assertEqual(node["color"], "")
        tree = _tree_nodes(payload["tree"])
        self.assertEqual(len(tree), 2)
        for node in tree:
            self.assertEqual(node["color"], "")
        with tempfile.TemporaryDirectory(prefix="folder_color_unit_") as tmp:
            data_dir = Path(tmp)
            doc_path = data_dir / "folders.json"
            doc_path.write_text(json.dumps({"version": 1, "folders": old}, ensure_ascii=False), encoding="utf-8")
            before = doc_path.read_bytes()
            folders, seeded = fmod.FolderStore(data_dir).read()
            self.assertFalse(seeded)
            self.assertEqual(doc_path.read_bytes(), before, "只读 GET/read 不得改写旧 folders.json")
            self.assertEqual([f["color"] for f in folders], ["", ""])

    def test_plan_update_color_preserves_fields_and_validates(self):
        folders = [
            {"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0, "color": ""},
            {"id": "f_child", "name": "人物", "parent_id": "f_root_artist", "order": 0, "color": "blue"},
        ]
        before = json.dumps(folders, ensure_ascii=False, sort_keys=True)
        new_folders, updated = fmod.plan_update_folder(folders, "f_child", color="green")
        self.assertEqual(updated["color"], "green")
        self.assertEqual((updated["id"], updated["name"], updated["parent_id"], updated["order"]),
                         ("f_child", "人物", "f_root_artist", 0))
        self.assertEqual(new_folders[1]["color"], "green")
        self.assertEqual(new_folders[0]["color"], "")
        self.assertEqual(json.dumps(folders, ensure_ascii=False, sort_keys=True), before, "plan 不修改入参")

        cleared, updated2 = fmod.plan_update_folder(new_folders, "f_child", color="")
        self.assertEqual(updated2["color"], "")

        kept, updated3 = fmod.plan_update_folder(folders, "f_child", name="人物-新")
        self.assertEqual((updated3["name"], updated3["color"]), ("人物-新", "blue"))

        both, updated4 = fmod.plan_update_folder(folders, "f_root_artist", name="画师-新", color="purple")
        self.assertEqual((updated4["name"], updated4["color"]), ("画师-新", "purple"))
        self.assertEqual(both[1]["color"], "blue", "同级未改名/未改色节点不受影响")

        for bad in (None, 123, "cyan", "RED"):
            with self.assertRaises(fmod.FolderError) as ctx:
                fmod.plan_update_folder(folders, "f_child", color=bad)
            self.assertEqual(ctx.exception.code, "invalid_color")

    def test_plan_create_and_rename_keep_color_field(self):
        folders = [{"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0, "color": "red"}]
        created_folders, created = fmod.plan_create_folder(folders, "新目录", "f_root_artist")
        self.assertEqual(created["color"], "")
        self.assertEqual(created_folders[0]["color"], "red")
        renamed_folders, renamed = fmod.plan_rename_folder(folders, "f_root_artist", "画师改名")
        self.assertEqual((renamed["name"], renamed["color"]), ("画师改名", "red"))
        self.assertEqual(fmod.build_payload(renamed_folders, [])["folders"][0]["color"], "red")


class FolderColorHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_folders_sha = _sha(REAL_FOLDERS)
        cls.real_folders_bytes = REAL_FOLDERS.read_bytes()
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="folder_color_http_"))
        cls.data_dir = cls.tmpdir / "data"
        cls.folders_path = cls.data_dir / "folders.json"
        cls.curated_path = cls.data_dir / "curated" / "artists.json"
        cls.lock_path = cls.data_dir / "curated" / "artists.json.lock"
        cls.backup_path = cls.data_dir / "folders.json.bak"
        # 旧格式 folders.json：所有节点都没有 color 字段。
        cls.old_folders_doc = {
            "version": 1,
            "folders": [
                {"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0},
                {"id": "f_child_a", "name": "人物插画", "parent_id": "f_root_artist", "order": 0},
                {"id": "f_child_b", "name": "场景", "parent_id": "f_root_artist", "order": 1},
                {"id": "f_root_outfit", "name": "穿搭", "parent_id": "", "order": 1},
                {"id": "f_custom_root", "name": "自建根", "parent_id": "", "order": 2},
                {"id": "f_custom_child", "name": "子目录", "parent_id": "f_custom_root", "order": 0},
            ],
        }
        _write_json(cls.folders_path, cls.old_folders_doc)
        cls.old_folders_bytes = cls.folders_path.read_bytes()
        _write_json(cls.curated_path, {
            "version": 2, "generated_at": "2026-12-19 10:00:00",
            "artists": [{
                "id": "folder_artist_1", "name": "目录测试画师", "platform": "pixiv",
                "platform_label": "Pixiv", "source": "url_import",
                "profile_url": "https://www.pixiv.net/users/1", "bio": "",
                "main_tag": "插画师", "category": "插画师", "categories": ["插画师"],
                "sub_tags": [], "folder_id": "f_root_artist", "following_order": 1,
                "stats": {"followers": 1, "following": 2, "likes_collects": 3, "posted": 4},
                "representative_works": [], "tags": [], "is_favorite": False, "is_pinned": False,
            }],
        })
        cls.curated_bytes = cls.curated_path.read_bytes()
        cls.server = TempServer(cls.data_dir)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _get_folders(self):
        status, payload = _http(self.server.port, "GET", "/api/folders")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("ok"))
        return payload

    def _assert_all_color(self, expected_color, fid):
        payload = self._get_folders()
        view = next(f for f in payload["folders"] if f["id"] == fid)
        self.assertEqual(view["color"], expected_color, "views[%s]" % fid)
        tree_node = next(n for n in _tree_nodes(payload["tree"]) if n["id"] == fid)
        self.assertEqual(tree_node["color"], expected_color, "tree[%s]" % fid)
        status, one = _http(self.server.port, "GET", "/api/folders/" + fid)
        self.assertEqual(status, 200, one)
        self.assertEqual(one["folder"]["color"], expected_color, "GET /api/folders/<id>")
        return payload

    def _disk_node(self, fid):
        doc = json.loads(self.folders_path.read_text(encoding="utf-8"))
        return next(f for f in doc["folders"] if f["id"] == fid)

    def _assert_error(self, status, payload, http_status, code, label):
        self.assertEqual(status, http_status, "%s: %r" % (label, payload))
        self.assertIsInstance(payload, dict, label)
        self.assertEqual(payload.get("error"), code, label)
        msg = payload.get("message")
        self.assertIsInstance(msg, str, label)
        self.assertTrue(msg.strip(), label)
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in msg), "%s 中文错误: %r" % (label, msg))

    def test_01_old_data_without_color_reads_empty_and_does_not_write(self):
        payload = self._get_folders()
        self.assertEqual(len(payload["folders"]), 6)
        for node in payload["folders"]:
            self.assertEqual(node["color"], "", node["id"])
            for key in ("id", "name", "parent_id", "order", "path", "depth", "item_count", "descendant_count"):
                self.assertIn(key, node)
        tree_nodes = _tree_nodes(payload["tree"])
        self.assertEqual(len(tree_nodes), 6)
        for node in tree_nodes:
            self.assertEqual(node["color"], "", node["id"])
        self.assertEqual(self.folders_path.read_bytes(), self.old_folders_bytes, "GET 旧数据不得写盘")
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)
        self.assertFalse(self.backup_path.exists(), "只读 GET 不应生成备份")
        # 旧 doc 原样不含 color；内存返回补 "" 不改变磁盘格式。
        self.assertNotIn("color", self.folders_path.read_text(encoding="utf-8"))

    def test_02_all_eight_colors_patch_get_persist(self):
        for color in COLORS:
            status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a", body={"color": color})
            self.assertEqual(status, 200, (color, payload))
            self.assertTrue(payload.get("ok"), payload)
            self.assertEqual(payload["folder"]["id"], "f_child_a")
            self.assertEqual(payload["folder"]["color"], color)
            self.assertEqual(next(f for f in payload["folders"] if f["id"] == "f_child_a")["color"], color)
            self.assertEqual(next(n for n in _tree_nodes(payload["tree"]) if n["id"] == "f_child_a")["color"], color)
            self._assert_all_color(color, "f_child_a")
            self.assertEqual(self._disk_node("f_child_a")["color"], color, "磁盘持久化 " + color)
            self.assertEqual(self._disk_node("f_child_a")["name"], "人物插画")
            self.assertEqual(self._disk_node("f_child_a")["parent_id"], "f_root_artist")
            self.assertEqual(self._disk_node("f_root_artist")["color"], "", "未指定节点保持无颜色")
        self.assertTrue(self.backup_path.is_file(), "原子写备份 folders.json.bak 应存在")
        self.assertTrue(self.lock_path.is_file(), "写入应经过 curated 共享锁（锁文件保留）")
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes, "文件夹调色不得改 curated 画师数据")

    def test_03_clear_color_with_empty_string(self):
        # 上一测试结束时目标为最后一个颜色 gray。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a", body={"color": ""})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["folder"]["color"], "")
        self._assert_all_color("", "f_child_a")
        self.assertEqual(self._disk_node("f_child_a")["color"], "")
        backup = json.loads(self.backup_path.read_text(encoding="utf-8"))
        old_node = next(f for f in backup["folders"] if f["id"] == "f_child_a")
        self.assertEqual(old_node["color"], "gray", "清除前备份应保留旧颜色")
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)

    def test_04_invalid_values_types_and_unknown_colors_rejected_without_write(self):
        before_bytes = self.folders_path.read_bytes()
        for bad in (None, 123, 1.5, True, False, [], ["red"], {}, "cyan", "chartreuse", "RED", " red ", "blue ", "红色"):
            status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a", body={"color": bad})
            self._assert_error(status, payload, 400, "invalid_color", "color=%r" % (bad,))
            self.assertIn("color", payload["message"])
            self.assertEqual(self.folders_path.read_bytes(), before_bytes, "非法 color 不写盘: %r" % (bad,))
            self._assert_all_color("", "f_child_a")
        # 与 name 同时提交时任一校验失败应整体拒绝。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a",
                                body={"name": "不应改名", "color": "not-a-color"})
        self._assert_error(status, payload, 400, "invalid_color", "合法 name + 非法 color")
        self.assertEqual(self.folders_path.read_bytes(), before_bytes)
        self.assertEqual(self._disk_node("f_child_a")["name"], "人物插画")
        # 非法 name + 合法 color 同样整体拒绝且不改色。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a",
                                body={"name": " ", "color": "red"})
        self._assert_error(status, payload, 400, "invalid_folder_name", "非法 name + 合法 color")
        self.assertEqual(self.folders_path.read_bytes(), before_bytes)
        self._assert_all_color("", "f_child_a")
        # 空 body、未知 folder 保持既有语义。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a", body={})
        self._assert_error(status, payload, 400, "empty_patch", "空 PATCH")
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_no_such", body={"color": "red"})
        self._assert_error(status, payload, 404, "folder_not_found", "未知 folder")
        self.assertEqual(self.folders_path.read_bytes(), before_bytes)
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)

    def test_05_builtin_roots_and_custom_roots_can_be_colored(self):
        for fid, color in (("f_root_artist", "red"), ("f_root_outfit", "orange"),
                           ("f_custom_root", "purple"), ("f_custom_child", "yellow")):
            status, payload = _http(self.server.port, "PATCH", "/api/folders/" + fid, body={"color": color})
            self.assertEqual(status, 200, (fid, payload))
            self.assertEqual(payload["folder"]["color"], color)
            self._assert_all_color(color, fid)
            self.assertEqual(self._disk_node(fid)["color"], color)
        # 清除内置根颜色仍保留其他节点颜色与原有目录字段。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_root_artist", body={"color": ""})
        self.assertEqual(status, 200, payload)
        self._assert_all_color("", "f_root_artist")
        self._assert_all_color("orange", "f_root_outfit")
        self._assert_all_color("purple", "f_custom_root")
        self._assert_all_color("yellow", "f_custom_child")
        self.assertEqual(self._disk_node("f_root_artist")["name"], "画师", "内置根上色/清色不改名称")
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)

    def test_06_combined_rename_and_color(self):
        old_name = self._disk_node("f_child_a")["name"]
        old_color = self._disk_node("f_child_a")["color"]
        self.assertEqual((old_name, old_color), ("人物插画", ""))
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_child_a",
                                body={"name": "人物插画-改名", "color": "green"})
        self.assertEqual(status, 200, payload)
        folder = payload["folder"]
        self.assertEqual((folder["id"], folder["name"], folder["color"], folder["parent_id"]),
                         ("f_child_a", "人物插画-改名", "green", "f_root_artist"))
        self.assertEqual(folder["path"], "画师/人物插画-改名")
        self.assertTrue(payload.get("message"))
        self._assert_all_color("green", "f_child_a")
        self.assertEqual(self._disk_node("f_child_a")["name"], "人物插画-改名")
        self.assertEqual(self._disk_node("f_child_a")["color"], "green")
        self.assertEqual(self._disk_node("f_child_b")["name"], "场景", "兄弟目录不受影响")
        backup = json.loads(self.backup_path.read_text(encoding="utf-8"))
        old_node = next(f for f in backup["folders"] if f["id"] == "f_child_a")
        self.assertEqual((old_node["name"], old_node["color"]), ("人物插画", ""))
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)

    def test_07_rename_only_keeps_existing_color(self):
        # f_custom_child 在 test_05 设为 yellow；仅改名不得清掉颜色。
        status, payload = _http(self.server.port, "PATCH", "/api/folders/f_custom_child", body={"name": "子目录-新"})
        self.assertEqual(status, 200, payload)
        self.assertEqual((payload["folder"]["name"], payload["folder"]["color"]), ("子目录-新", "yellow"))
        self.assertIn("重命名", payload.get("message", ""))
        self._assert_all_color("yellow", "f_custom_child")
        self.assertEqual(self._disk_node("f_custom_child")["name"], "子目录-新")
        self.assertEqual(self._disk_node("f_custom_child")["color"], "yellow")

    def test_08_restart_preserves_colors_and_real_data_untouched(self):
        before = self._get_folders()
        before_map = {f["id"]: f["color"] for f in before["folders"]}
        before_bytes = self.folders_path.read_bytes()
        self.server.stop()
        # 必须写回类属性，tearDownClass 才会清理重启后的这个进程。
        self.__class__.server = TempServer(self.data_dir)
        self.__class__.server.start()
        after = self._get_folders()
        after_map = {f["id"]: f["color"] for f in after["folders"]}
        self.assertEqual(after_map, before_map)
        self.assertEqual(after_map["f_root_outfit"], "orange")
        self.assertEqual(after_map["f_custom_root"], "purple")
        self.assertEqual(after_map["f_custom_child"], "yellow")
        self.assertEqual(after_map["f_child_a"], "green")
        self.assertEqual(after_map["f_root_artist"], "")
        self.assertEqual(after_map["f_child_b"], "")
        self.assertTrue(all(n.get("color") == after_map[n["id"]] for n in _tree_nodes(after["tree"])))
        self.assertEqual(self.folders_path.read_bytes(), before_bytes)
        self.assertEqual(self.curated_path.read_bytes(), self.curated_bytes)

    def test_zz_real_data_folders_unchanged(self):
        self.assertEqual(_sha(REAL_FOLDERS), self.real_folders_sha)
        self.assertEqual(REAL_FOLDERS.read_bytes(), self.real_folders_bytes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
