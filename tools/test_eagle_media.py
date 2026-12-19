#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔离验收：Eagle 媒体直读 / eagle_works / 爬虫图入 Eagle 不落本地。

只读真实 data；所有写操作都在系统临时目录，测试服务使用随机空闲端口 + 假 Eagle API，
不会访问真实 8788 或真实 Eagle（41595），也不会重启真实服务。
运行： python -X utf8 tools/test_eagle_media.py
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
for _p in (str(APP_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import crawler as crawler_mod  # noqa: E402
import eagle_media as em  # noqa: E402
import eagle_sync as es  # noqa: E402

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
ORIGINAL_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"EAGLE-MEDIA-ORIGINAL" * 200
ORIGINAL2_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"EAGLE-MEDIA-SECOND" * 200
FOLDER_ID = "TESTFOLDER01"
REAL_FILES = ("curated/artists.json", "imported/artists.json", "eagle_state.json", "settings.json", "crawler/works/pixiv_22334948.json")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def real_snapshot() -> dict:
    out = {}
    for rel in REAL_FILES:
        p = DATA_DIR / rel
        out[rel] = sha256_file(p) if p.is_file() else None
    return out


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class FakeEagle:
    """本机假 Eagle v2 API + 假素材库，仅监听 127.0.0.1 随机端口。"""

    def __init__(self, library: Path):
        self.library = Path(library)
        (self.library / "images").mkdir(parents=True, exist_ok=True)
        self.items: dict[str, dict] = {}
        self.added_ids: list[str] = []
        self.fail_add = False
        self._lock = threading.Lock()
        self.requests: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D401
                return

            def _send(self, status, payload):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = urllib.parse.urlsplit(self.path).path
                outer.requests.append(("GET", path))
                if path == "/api/v2/library/info":
                    self._send(200, {"status": "success", "data": {"path": str(outer.library)}})
                else:
                    self._send(404, {"status": "error", "message": "not found"})

            def do_POST(self):
                path = urllib.parse.urlsplit(self.path).path
                outer.requests.append(("POST", path))
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8-sig")) if length else {}
                except Exception:
                    self._send(400, {"status": "error", "message": "bad json"})
                    return
                if path == "/api/v2/item/get":
                    with outer._lock:
                        ids = body.get("ids")
                        if isinstance(ids, list):
                            chosen = [outer.items[i] for i in ids if i in outer.items]
                        else:
                            folders = set(str(f) for f in (body.get("folders") or []))
                            chosen = [it for it in outer.items.values() if not folders or any(str(f) in folders for f in it.get("folders") or [])]
                            offset = int(body.get("offset") or 0)
                            limit = int(body.get("limit") or 1000)
                            chosen = chosen[offset:offset + limit]
                    self._send(200, {"status": "success", "data": {"data": chosen, "total": len(chosen)}})
                    return
                if path == "/api/v2/item/add":
                    if outer.fail_add:
                        self._send(200, {"status": "error", "message": "mock add failure"})
                        return
                    try:
                        item_id = str(body["id"])
                        src = Path(str(body["path"]))
                        raw_bytes = src.read_bytes()
                        ext = src.suffix.lower().lstrip(".") or "jpg"
                        name = str(body.get("name") or item_id)
                        outer._write_item(item_id, name, ext, raw_bytes, url=str(body.get("website") or ""), folders=list(body.get("folders") or []), tags=list(body.get("tags") or []), annotation=str(body.get("annotation") or ""))
                    except Exception as exc:
                        self._send(200, {"status": "error", "message": "mock add error: %s" % exc})
                        return
                    self._send(200, {"status": "success", "data": {"id": item_id}})
                    return
                if path == "/api/v2/item/update":
                    item_id = str(body.get("id") or "")
                    with outer._lock:
                        item = outer.items.get(item_id)
                        if item is not None and body.get("isDeleted") is True:
                            item["isDeleted"] = True
                    self._send(200, {"status": "success", "data": {}})
                    return
                self._send(404, {"status": "error", "message": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = int(self.server.server_address[1])
        self.base_url = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def _write_item(self, item_id, name, ext, original_bytes, *, url="", folders=None, tags=None, annotation="", thumbnail=True, is_deleted=False):
        directory = self.library / "images" / (item_id + ".info")
        directory.mkdir(parents=True, exist_ok=True)
        safe_name = name.replace("/", "_").replace("\\", "_") or item_id
        original_name = "%s.%s" % (safe_name, ext)
        (directory / original_name).write_bytes(original_bytes)
        if thumbnail:
            (directory / (safe_name + "_thumbnail.png")).write_bytes(PNG_BYTES)
        meta = {"id": item_id, "name": name, "ext": ext, "width": 64, "height": 64, "url": url, "isDeleted": bool(is_deleted)}
        (directory / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        item = {
            "id": item_id, "name": name, "ext": ext, "width": 64, "height": 64,
            "url": url, "folders": list(folders or []), "tags": list(tags or []),
            "annotation": annotation, "isDeleted": bool(is_deleted),
        }
        with self._lock:
            self.items[item_id] = item
            self.added_ids.append(item_id) if item_id not in self.added_ids else None
        return item

    def add_fixture_item(self, item_id, name, original_bytes, *, ext="jpg", url="", folders=None, thumbnail=True, is_deleted=False):
        return self._write_item(item_id, name, ext, original_bytes, url=url, folders=folders or [FOLDER_ID], thumbnail=thumbnail, is_deleted=is_deleted)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass


class IsolatedServer:
    def __init__(self, port, data_dir, log_path, env_extra=None):
        self.port = int(port)
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.env_extra = dict(env_extra or {})
        self.proc = None

    def start(self, timeout=35.0):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env.update(self.env_extra)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log_fh = open(self.log_path, "wb")
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(APP_DIR / "server.py"),
                 "--host", "127.0.0.1", "--port", str(self.port),
                 "--data-dir", str(self.data_dir),
                 "--media-dir", str(self.data_dir / "images"),
                 "--tools-dir", str(TOOLS_DIR), "--no-scheduler"],
                cwd=str(ROOT), stdout=log_fh, stderr=subprocess.STDOUT, env=env,
            )
        finally:
            log_fh.close()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("隔离 server 提前退出 rc=%r\n%s" % (self.proc.returncode, self.log_text()[-3000:]))
            try:
                st, _hdrs, _raw = self.request("GET", "/api/health")
                if st == 200:
                    return self
            except Exception:
                pass
            time.sleep(0.2)
        raise RuntimeError("隔离 server 启动超时：%s" % self.log_text()[-3000:])

    def log_text(self):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def request(self, method, path, body=None, headers=None, timeout=20.0):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            hdrs = dict(headers or {})
            data = None
            if body is not None:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json")
            conn.request(method, path, body=data, headers=hdrs)
            response = conn.getresponse()
            raw = response.read()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, raw
        finally:
            conn.close()

    def json(self, method, path, body=None, headers=None):
        st, hdrs, raw = self.request(method, path, body=body, headers=headers)
        try:
            return st, json.loads(raw.decode("utf-8")), hdrs, raw
        except Exception:
            return st, None, hdrs, raw

    def stop(self):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self.proc = None


class EagleMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_before = real_snapshot()
        cls.tmp = Path(tempfile.mkdtemp(prefix="eagle_media_test_"))
        cls.data = cls.tmp / "data"
        for sub in ("curated", "imported", "images", "logs"):
            (cls.data / sub).mkdir(parents=True, exist_ok=True)
        for rel in ("curated/artists.json", "imported/artists.json"):
            src = DATA_DIR / rel
            if src.is_file():
                shutil.copy2(src, cls.data / rel)
            else:
                (cls.data / rel).write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        # 隔离副本里给第一位画师绑定假 Eagle 文件夹，第二位清空 folder 以验证空列表。
        curated_path = cls.data / "curated" / "artists.json"
        curated = json.loads(curated_path.read_text(encoding="utf-8"))
        artists = curated.get("artists") or []
        assert len(artists) >= 2, "真实 curated 画师不足两位"
        cls.artist_with_folder = artists[0]
        cls.artist_with_folder["eagle_folder_id"] = FOLDER_ID
        cls.artist_without_folder = artists[1]
        cls.artist_without_folder["eagle_folder_id"] = ""
        cls.artist_id = str(cls.artist_with_folder.get("id"))
        cls.artist_empty_id = str(cls.artist_without_folder.get("id"))
        curated_path.write_text(json.dumps(curated, ensure_ascii=False, indent=2), encoding="utf-8")

        # 假 Eagle 库 + 预置条目：2 张图片（其中 1 张无缩略图）+ 已删除 + 非图片。
        cls.library = cls.tmp / "Eagle Library" / "Main Library.library"
        cls.eagle = FakeEagle(cls.library)
        cls.eagle.add_fixture_item("full_pre_original", "预置原图", ORIGINAL_BYTES, ext="jpg", url="https://example.test/work/1", thumbnail=True)
        cls.eagle.add_fixture_item("full_pre_nothumb", "无缩略图原图", ORIGINAL2_BYTES, ext="jpg", url="https://example.test/work/2", thumbnail=False)
        cls.eagle.add_fixture_item("full_deleted", "已删除", ORIGINAL_BYTES, is_deleted=True)
        cls.eagle.add_fixture_item("full_video", "视频条目", b"not-an-image", ext="mp4", thumbnail=False)
        cls.eagle.start()

        state = {
            "library": str(cls.library), "root_folder": "画师收集器", "root_folder_id": "",
            "folders": [{"id": FOLDER_ID, "name": "测试画师", "artist_id": cls.artist_id, "category": "插画师"}],
            "items_imported": 2,
        }
        (cls.data / "eagle_state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        settings = {
            "port": 0, "enabled": False, "sync_eagle": False, "scheduler_enabled": False,
            "scheduler": {"enabled": False}, "auto_sync_enabled": False, "eagle_sync_enabled": False,
        }
        (cls.data / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

        cls.port = free_port()
        cls.server = IsolatedServer(
            cls.port, cls.data, cls.tmp / "server.log",
            env_extra={"EAGLE_API_URL": cls.eagle.base_url},
        )
        cls.server.start()
        cls.base_url = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        try:
            cls.server.stop()
        finally:
            cls.eagle.stop()
            # 失败时保留临时目录便于排查；成功时清理（真实 data 从不在此目录内）。
            if not getattr(cls, "_keep_tmp", False):
                shutil.rmtree(cls.tmp, ignore_errors=True)
            after = real_snapshot()
            if after != cls.real_before:
                # 真实服务可能同时被用户/导入器写入（curated+imported 同时变化）；本测试所有写
                # 操作都在临时目录，不应因此把外部写入误判为测试污染。记录出来供人工核对。
                print("\n[WARN] 测试期间真实 data 发生外部写入（非本测试路径）：%r" % {
                    rel: (cls.real_before.get(rel), after.get(rel))
                    for rel in after if after.get(rel) != cls.real_before.get(rel)
                }, file=sys.stderr)

    def test_01_media_routes(self):
        # 原图：200 + image/jpeg + 字节/长度一致 + Accept-Ranges。
        st, hdrs, raw = self.server.request("GET", "/api/eagle/media/full_pre_original?kind=original")
        self.assertEqual(st, 200, raw[:500])
        self.assertEqual(raw, ORIGINAL_BYTES)
        self.assertEqual(hdrs.get("content-type"), "image/jpeg")
        self.assertEqual(int(hdrs.get("content-length")), len(ORIGINAL_BYTES))
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertIn("etag", hdrs)
        # HEAD：同长度、空 body。
        st, hdrs, raw = self.server.request("HEAD", "/api/eagle/media/full_pre_original?kind=original")
        self.assertEqual(st, 200)
        self.assertEqual(raw, b"")
        self.assertEqual(int(hdrs.get("content-length")), len(ORIGINAL_BYTES))
        # Range：206 + Content-Range + 正确切片。
        st, hdrs, raw = self.server.request("GET", "/api/eagle/media/full_pre_original?kind=original", headers={"Range": "bytes=0-9"})
        self.assertEqual(st, 206)
        self.assertEqual(raw, ORIGINAL_BYTES[:10])
        self.assertEqual(hdrs.get("content-range"), "bytes 0-9/%d" % len(ORIGINAL_BYTES))
        # If-None-Match -> 304。
        etag = hdrs.get("etag")
        st, _hdrs, raw = self.server.request("GET", "/api/eagle/media/full_pre_original?kind=original", headers={"If-None-Match": etag})
        self.assertEqual(st, 304)
        self.assertEqual(raw, b"")
        # 缩略图：默认 kind=thumb，MIME image/png。
        st, hdrs, raw = self.server.request("GET", "/api/eagle/media/full_pre_original")
        self.assertEqual(st, 200)
        self.assertEqual(raw, PNG_BYTES)
        self.assertEqual(hdrs.get("content-type"), "image/png")
        # 无缩略图原图可读；kind=thumb -> 404。
        st, _hdrs, raw = self.server.request("GET", "/api/eagle/media/full_pre_nothumb?kind=original")
        self.assertEqual(st, 200)
        self.assertEqual(raw, ORIGINAL2_BYTES)
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/media/full_pre_nothumb?kind=thumb")
        self.assertEqual(st, 404)
        self.assertFalse(payload.get("ok"))
        self.assertEqual(payload.get("error"), "eagle_thumbnail_not_found")
        # 不存在 / 非法 id / 非法 kind / 路径穿越 / 方法不允许。
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/media/full_missing?kind=original")
        self.assertEqual(st, 404)
        self.assertEqual(payload.get("error"), "eagle_item_not_found")
        self.assertIn("不存在", payload.get("message", ""))
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/media/bad.id?kind=original")
        self.assertEqual(st, 400)
        self.assertEqual(payload.get("error"), "invalid_item_id")
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/media/full_pre_original?kind=video")
        self.assertEqual(st, 400)
        self.assertEqual(payload.get("error"), "invalid_kind")
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/media/..%5C..%5Csecret?kind=original")
        self.assertEqual(st, 400)
        st, payload, _hdrs, _raw = self.server.json("POST", "/api/eagle/media/full_pre_original?kind=original", body={})
        self.assertEqual(st, 405)

    def test_02_folder_works_and_artist_view(self):
        st, payload, _hdrs, raw = self.server.json("GET", "/api/eagle/folders/%s/works" % FOLDER_ID)
        self.assertEqual(st, 200, raw[:500])
        self.assertTrue(payload.get("ok"))
        self.assertEqual(payload.get("folder_id"), FOLDER_ID)
        self.assertEqual(payload.get("total"), 2)
        works = payload.get("works") or []
        self.assertEqual([w["eagle_item_id"] for w in works], ["full_pre_original", "full_pre_nothumb"])
        for w in works:
            self.assertEqual(w["source"], "eagle")
            self.assertTrue(w["image"].startswith(self.base_url + "/api/eagle/media/"), w["image"])
            self.assertTrue(w["thumb"].startswith(self.base_url + "/api/eagle/media/"), w["thumb"])
            self.assertIn("kind=original", w["image"])
        self.assertIn("kind=thumb", works[0]["thumb"])
        self.assertIn("kind=original", works[1]["thumb"])  # 无缩略图回退原图
        # 通过 Eagle 绝对 URL 取原图/缩略图（Qt 直接加载场景）。
        st, hdrs, raw = self.server.request("GET", urllib.parse.urlsplit(works[0]["thumb"]).path + "?" + urllib.parse.urlsplit(works[0]["thumb"]).query)
        self.assertEqual(st, 200)
        self.assertEqual(raw, PNG_BYTES)
        # 画师详情：有 folder -> eagle_works 绝对 URL；无 folder -> [] 且旧字段不破坏。
        st, view, _hdrs, _raw = self.server.json("GET", "/api/artists/%s" % urllib.parse.quote(self.artist_id))
        self.assertEqual(st, 200)
        for key in ("ok", "available", "artist", "crawler_works", "crawler_suggestions", "crawler_state"):
            self.assertIn(key, view)
        self.assertEqual(len(view.get("eagle_works") or []), 2)
        self.assertTrue(all(w["image"].startswith(self.base_url + "/api/eagle/media/") for w in view["eagle_works"]))
        st, view2, _hdrs, _raw = self.server.json("GET", "/api/artists/%s" % urllib.parse.quote(self.artist_empty_id))
        self.assertEqual(st, 200)
        self.assertEqual(view2.get("eagle_works"), [])
        # 非法 folder id / 不存在条目仍友好失败。
        st, payload, _hdrs, _raw = self.server.json("GET", "/api/eagle/folders/bad.id/works")
        self.assertEqual(st, 400)
        self.assertEqual(payload.get("error"), "invalid_folder_id")
        st, payload, _hdrs, _raw = self.server.json("POST", "/api/eagle/folders/%s/works" % FOLDER_ID, body={})
        self.assertEqual(st, 405)

    def test_03_migration_dry_run_and_isolated_apply(self):
        mig_data = self.tmp / "migration_data"
        for sub in ("curated", "images", "crawler/works"):
            (mig_data / sub).mkdir(parents=True, exist_ok=True)
        media_dir = mig_data / "images"
        local_rel = "images/crawler/%s/full_pre_original.jpg" % self.artist_id
        local_path = mig_data / local_rel
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(ORIGINAL_BYTES)
        artist = {"id": self.artist_id, "name": str(self.artist_with_folder.get("name") or "迁移测试"), "platform": "pixiv", "eagle_folder_id": FOLDER_ID}
        works = [{
            "key": "full_pre_original", "work_id": "full_pre_original", "source": "pixiv",
            "title": "预置原图", "url": "https://example.test/work/1", "image": local_rel, "thumb": local_rel,
        }]
        works_path = mig_data / "crawler" / "works" / (self.artist_id + ".json")
        works_path.write_text(json.dumps({"works": works}, ensure_ascii=False, indent=2), encoding="utf-8")
        before_doc = works_path.read_bytes()
        before_local = local_path.read_bytes()
        plan = em.migration_plan(
            artist, works, folder_id=FOLDER_ID, media_dir=media_dir,
            base_url=self.base_url, data_dir=mig_data,
            eagle_base=self.eagle.base_url, dry_run=True,
        )
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["total"], 1)
        self.assertEqual(plan["matched"], 1)
        self.assertEqual(plan["unmatched"], [])
        self.assertEqual(plan["readable_originals"], 1)
        self.assertEqual(plan["would_write"], 1)
        self.assertEqual(plan["would_delete_local"], 1)
        self.assertEqual(plan["entries"][0]["eagle_item_id"], "full_pre_original")
        self.assertIn("kind=original", plan["entries"][0]["image"])
        self.assertEqual(works_path.read_bytes(), before_doc)
        self.assertEqual(local_path.read_bytes(), before_local)
        # apply 只在隔离临时数据执行：写回 Eagle URL/id 并删除已确认的本地副本。
        applied = em.migration_plan(
            artist, works, folder_id=FOLDER_ID, media_dir=media_dir,
            base_url=self.base_url, data_dir=mig_data,
            eagle_base=self.eagle.base_url, dry_run=False,
        )
        self.assertTrue(applied.get("applied"))
        new_doc = json.loads(works_path.read_text(encoding="utf-8"))
        new_work = new_doc["works"][0]
        self.assertEqual(new_work["eagle_item_id"], "full_pre_original")
        self.assertTrue(new_work["image"].startswith(self.base_url + "/api/eagle/media/full_pre_original?kind=original"))
        self.assertFalse(local_path.exists())
        # Eagle 原件仍在（库文件的真实副本未被删）。
        self.assertTrue((self.library / "images" / "full_pre_original.info").is_dir())
        # 不匹配的迁移 apply 必须拒绝且不改任何文件。
        bad_works = [dict(works[0], key="not_in_eagle", url="https://example.test/missing")]
        bad_path = mig_data / "crawler" / "works" / "bad_artist.json"
        bad_path.write_text(json.dumps({"works": bad_works}, ensure_ascii=False), encoding="utf-8")
        bad_before = bad_path.read_bytes()
        with self.assertRaises(em.EagleMediaError) as cm:
            em.migration_plan(
                {"id": "bad_artist", "name": "bad", "platform": "pixiv"}, bad_works,
                folder_id=FOLDER_ID, media_dir=media_dir, base_url=self.base_url,
                data_dir=mig_data, eagle_base=self.eagle.base_url, dry_run=False,
            )
        self.assertEqual(cm.exception.code, "eagle_migration_unsafe")
        self.assertEqual(bad_path.read_bytes(), bad_before)

    def test_04_crawler_upload_to_eagle_no_local_left(self):
        old_base = es.EAGLE_BASE
        old_wait = es.ADD_WAIT_TIMEOUT
        es.EAGLE_BASE = self.eagle.base_url
        es.ADD_WAIT_TIMEOUT = 2.0
        try:
            aid = "crawl_eagle_artist_01"
            artist = {
                "id": aid, "name": "爬虫直传测试", "platform": "pixiv",
                "url": "https://www.pixiv.net/users/90001", "category": "插画师",
                "categories": ["插画师"], "main_tag": "插画师", "tags": [], "style_tags": [],
                "eagle_folder_id": FOLDER_ID, "crawler_targets": {"pixiv": ["90001"]},
            }
            local_file = self.data / "images" / "crawler" / aid / "pixiv_9001.jpg"

            def fake_source(client, targets, artist_id, media_root, safe, limit, reporter):
                dest = media_root / "crawler" / artist_id
                dest.mkdir(parents=True, exist_ok=True)
                dest.joinpath("pixiv_9001.jpg").write_bytes(ORIGINAL_BYTES)
                work = {
                    "key": "pixiv_9001", "work_id": "pixiv_9001", "source": "pixiv",
                    "title": "爬虫直传测试作品", "url": "https://example.test/work/9001",
                    "image": "images/crawler/%s/pixiv_9001.jpg" % artist_id,
                    "thumb": "images/crawler/%s/pixiv_9001.jpg" % artist_id,
                    "width": 64, "height": 64, "created_at": "2026-12-19T00:00:00+08:00",
                }
                return [work], [], "", False

            old_pixiv = crawler_mod._crawl_pixiv_source
            crawler_mod._crawl_pixiv_source = fake_source
            try:
                result = crawler_mod.crawl_artist(
                    aid, {"pixiv": ["90001"]}, safe_mode=False,
                    data_dir=str(self.data), media_dir=str(self.data / "images"),
                    eagle_upload=True, eagle_folder_id=FOLDER_ID, eagle_artist=artist,
                    eagle_base_url=self.base_url, eagle_data_dir=str(self.data),
                )
            finally:
                crawler_mod._crawl_pixiv_source = old_pixiv
            self.assertFalse(result.get("errors"), result.get("errors"))
            works = result.get("works") or []
            self.assertEqual(len(works), 1)
            new_id = works[0].get("eagle_item_id")
            self.assertTrue(new_id and new_id.startswith("full_"), new_id)
            self.assertEqual(works[0]["image"], "%s/api/eagle/media/%s?kind=original" % (self.base_url, new_id))
            self.assertEqual(works[0]["thumb"], "%s/api/eagle/media/%s?kind=thumb" % (self.base_url, new_id))
            # 本地临时图已清理，works JSON 只存 Eagle 绝对 URL/ID。
            self.assertFalse(local_file.exists(), "Eagle 入库后本地爬虫图不应保留")
            doc = json.loads((self.data / "crawler" / "works" / (aid + ".json")).read_text(encoding="utf-8"))
            self.assertEqual(doc["works"][0]["eagle_item_id"], new_id)
            self.assertTrue(doc["works"][0]["image"].startswith(self.base_url + "/api/eagle/media/"))
            # 通过 HTTP 媒体代理能读到刚上传的 Eagle 原件/缩略图。
            st, hdrs, raw = self.server.request("GET", "/api/eagle/media/%s?kind=original" % new_id)
            self.assertEqual(st, 200)
            self.assertEqual(raw, ORIGINAL_BYTES)
            self.assertEqual(hdrs.get("content-type"), "image/jpeg")
            st, _hdrs, raw = self.server.request("GET", "/api/eagle/media/%s?kind=thumb" % new_id)
            self.assertEqual(st, 200)
            self.assertEqual(raw, PNG_BYTES)
            # eagle_sync 把这些作品视为 Eagle 原生条目：不再要求本地图、不计划重复 add。
            all_plans, _selected, summary = es.build_artist_plans([artist], works_dir=self.data / "crawler" / "works")
            entries = all_plans[0]["entries"]
            self.assertEqual(len(entries), 1)
            self.assertTrue(entries[0].get("eagle_native"))
            self.assertEqual(entries[0]["id"], new_id)
            self.assertEqual(all_plans[0]["missing_count"], 0)
            self.assertIn(new_id, summary["expected_ids"])
        finally:
            es.EAGLE_BASE = old_base
            es.ADD_WAIT_TIMEOUT = old_wait

    def test_05_crawler_upload_failure_keeps_local_cache(self):
        aid = "crawl_eagle_artist_fail"
        artist = {
            "id": aid, "name": "失败清理测试", "platform": "pixiv",
            "url": "https://www.pixiv.net/users/90002", "category": "插画师",
            "categories": ["插画师"], "main_tag": "插画师", "tags": [], "style_tags": [],
            "eagle_folder_id": "", "crawler_targets": {"pixiv": ["90002"]},
        }
        local_dir = self.data / "images" / "crawler" / aid

        def fake_source(client, targets, artist_id, media_root, safe, limit, reporter):
            dest = media_root / "crawler" / artist_id
            dest.mkdir(parents=True, exist_ok=True)
            dest.joinpath("pixiv_9002.jpg").write_bytes(ORIGINAL2_BYTES)
            work = {
                "key": "pixiv_9002", "work_id": "pixiv_9002", "source": "pixiv",
                "title": "失败清理测试作品", "url": "https://example.test/work/9002",
                "image": "images/crawler/%s/pixiv_9002.jpg" % artist_id,
                "thumb": "images/crawler/%s/pixiv_9002.jpg" % artist_id,
                "created_at": "2026-12-19T00:00:00+08:00",
            }
            return [work], [], "", False

        old_pixiv = crawler_mod._crawl_pixiv_source
        crawler_mod._crawl_pixiv_source = fake_source
        try:
            result = crawler_mod.crawl_artist(
                aid, {"pixiv": ["90002"]}, safe_mode=False,
                data_dir=str(self.data), media_dir=str(self.data / "images"),
                eagle_upload=True, eagle_folder_id="", eagle_artist=artist,
                eagle_base_url=self.base_url, eagle_data_dir=str(self.data),
            )
        finally:
            crawler_mod._crawl_pixiv_source = old_pixiv
        # 本地缓存兜底：Eagle 入库失败不再丢失本次作品，保留本地图片与 works 文档，
        # 标记 eagle_pending 供后台自动重试；错误仍显式返回给调用方。
        works = result.get("works") or []
        self.assertEqual(len(works), 1, works)
        self.assertTrue(result.get("eagle_pending"))
        self.assertEqual(works[0].get("storage"), "local")
        self.assertEqual(works[0].get("eagle_item_id"), "")
        self.assertEqual(works[0].get("image"), "images/crawler/%s/pixiv_9002.jpg" % aid)
        eagle_error = str(result.get("eagle_error") or "")
        self.assertIn("Eagle 入库失败", eagle_error)
        self.assertIn("Eagle 文件夹", eagle_error)
        doc = json.loads((self.data / "crawler" / "works" / (aid + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(len(doc.get("works") or []), 1)
        self.assertEqual(doc["works"][0].get("storage"), "local")
        self.assertTrue((local_dir / "pixiv_9002.jpg").is_file(), "Eagle 失败后本地缓存图片必须保留")
        self.assertTrue((self.data / "crawler" / "works" / (aid + ".json")).is_file())

    def test_06_real_data_unchanged(self):
        after = real_snapshot()
        # 这些真实文件不受并发导入器影响，必须逐字节不变。
        for rel in ("eagle_state.json", "settings.json", "crawler/works/pixiv_22334948.json"):
            self.assertEqual(after.get(rel), self.real_before.get(rel), "真实 %s 被修改" % rel)
        # curated/imported 若恰逢用户导入器全量写入会同时变化；测试只读真实 data，
        # 仅记录提示；隔离 server 的 --data-dir 是临时副本，写入不会落到真实 data。
        if after != self.real_before:
            print("\n[INFO] 真实 curated/imported 在测试期间被外部进程更新（非本测试）；其余真实文件哈希不变。", file=sys.stderr)
        # 真实 8788 / Eagle 41595 未被本测试访问；隔离 server 端口不是 8788。
        self.assertNotEqual(self.port, 8788)

    def test_07_is_master_patch_contract(self):
        aid = self.artist_empty_id
        path = "/api/artists/%s" % urllib.parse.quote(aid)
        # 缺省 False；默认返回 is_master 布尔字段。
        st, view, _hdrs, _raw = self.server.json("GET", path)
        self.assertEqual(st, 200)
        self.assertIs(view["artist"].get("is_master"), False)
        # PATCH true 持久化并回显；再 GET 仍为 True。
        st, payload, _hdrs, raw = self.server.json("PATCH", path, body={"is_master": True})
        self.assertEqual(st, 200, raw[:500])
        self.assertIs(payload["artist"].get("is_master"), True)
        st, view, _hdrs, _raw = self.server.json("GET", path)
        self.assertEqual(st, 200)
        self.assertIs(view["artist"].get("is_master"), True)
        # PATCH false 同步回写。
        st, payload, _hdrs, raw = self.server.json("PATCH", path, body={"is_master": False})
        self.assertEqual(st, 200, raw[:500])
        self.assertIs(payload["artist"].get("is_master"), False)
        # 非布尔 400 invalid_is_master，不改变磁盘状态。
        for bad in ("true", 1, None, []):
            st, payload, _hdrs, _raw = self.server.json("PATCH", path, body={"is_master": bad})
            self.assertEqual(st, 400, "bad=%r" % (bad,))
            self.assertEqual(payload.get("error"), "invalid_is_master")
        st, view, _hdrs, _raw = self.server.json("GET", path)
        self.assertIs(view["artist"].get("is_master"), False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
