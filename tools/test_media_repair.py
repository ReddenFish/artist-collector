#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""媒体破图检测/修复（app/media_repair.py）隔离测试。

全部使用临时目录与本机 127.0.0.1 临时 HTTP 服务，不读写真实 data/、不访问外网。
覆盖：
* missing / 0 字节 / 文本伪图 / 32x32 小 PNG / 健康图片，按唯一文件计数与 image/thumb 去重；
* dry_run 不下载、不落盘、不写 .bak；非法路径不越界且按 raw 去重；
* 真实执行：crawler 图片下载（小图 lenient 兜底）、HTML 伪图失败、无 original_url 失败、.bak；
* 注入 downloader：旧 .mp4 → .webm 迁移并同步更新 image/thumb；
* 真实 HTTP + ffmpeg：mp4 → webm、旧 .mp4 名迁移、缺失 .webm 重新生成；
* 损坏 works JSON：dry_run 仅记 scan_errors（ok=True/failed=0）；真实执行 failed=-1 且不误报全部健康；
* 下载失败不残留 .repair-tmp-/.dl-/.part，固定失败项与重扫 healthy。

运行：
    python -m unittest tools.test_media_repair -v
    python tools/test_media_repair.py
"""
from __future__ import annotations

import http.server
import io
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = str(ROOT / "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import crawler  # noqa: E402
import media_repair  # noqa: E402

try:
    from PIL import Image as _PILImage
except Exception:  # pragma: no cover
    _PILImage = None

FFMPEG = crawler._find_ffmpeg() if hasattr(crawler, "_find_ffmpeg") else None


def png_bytes(w: int = 32, h: int = 32) -> bytes:
    """生成合法的 RGB PNG（zlib 存储模式，32x32 约 3KB，低于 crawler 正常 5KB 下限）。"""
    rows = []
    for y in range(h):
        row = b"\x00" + b"".join(bytes(((30 + x) % 256, (80 + y) % 256, 160)) for x in range(w))
        rows.append(row)
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 0))
        + chunk(b"IEND", b"")
    )


def make_gif_bytes() -> bytes:
    """用 Pillow 生成 3 帧 32x32 动图；无 Pillow 返回 b""。"""
    if _PILImage is None:
        return b""
    frames = []
    for i in range(3):
        img = _PILImage.new("RGB", (32, 32), (40 + 70 * i, 110, 170))
        frames.append(img)
    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=120, loop=0)
    return buf.getvalue()


def make_mp4_bytes(dest: Path) -> bytes:
    """ffmpeg 生成 0.8 秒 64x64 极小 mp4；不可用/失败返回 b""。"""
    if not FFMPEG:
        return b""
    base = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
            "-i", "testsrc=size=64x64:rate=10:duration=0.8", "-pix_fmt", "yuv420p"]
    attempts = [
        ["-c:v", "libx264", "-preset", "ultrafast", "-movflags", "+faststart"],
        ["-c:v", "mpeg4", "-q:v", "5"],
    ]
    for codec in attempts:
        try:
            completed = subprocess.run(
                base + codec + [str(dest)],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            return b""
        if completed.returncode == 0 and dest.is_file() and dest.stat().st_size > 0:
            data = dest.read_bytes()
            try:
                dest.unlink()
            except OSError:
                pass
            return data
    return b""


class _FixtureHTTP:
    """本机临时 HTTP 服务；routes: path -> (status, content_type, body)。记录请求头。"""

    def __init__(self, routes: dict[str, tuple[int, str, bytes]]):
        self.routes = routes
        self.requests: list[dict[str, object]] = []

        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):  # noqa: N802
                parsed = urllib.parse.urlsplit(self.path)
                route = outer.routes.get(parsed.path)
                outer.requests.append({"path": parsed.path, "query": parsed.query, "headers": dict(self.headers)})
                if route is None:
                    body = b"not found"
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                status, ctype, body = route
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, fmt, *args):  # noqa: A003 - 静默测试日志
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        host, port = self._server.server_address[:2]
        self.base_url = "http://%s:%d" % (host, port)

    def close(self) -> None:
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass
        self._thread.join(timeout=3)


class RepairFixtureBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_fixture = Path(tempfile.mkdtemp(prefix="media-repair-fixture-"))
        cls.small_png = png_bytes(32, 32)
        cls.large_png = png_bytes(128, 128)
        cls.gif = make_gif_bytes()
        cls.mp4 = make_mp4_bytes(cls.tmp_fixture / "fixture.mp4")
        cls.webm = b""
        if cls.mp4:
            try:
                src = cls.tmp_fixture / "src.mp4"
                src.write_bytes(cls.mp4)
                converted, conv_err = crawler._convert_video_to_webm(src, cls.tmp_fixture)
                if converted is not None:
                    cls.webm = Path(converted).read_bytes()
                    try:
                        Path(converted).unlink()
                    except OSError:
                        pass
                else:  # pragma: no cover - 仅 ffmpeg 异常时
                    print("fixture webm conversion failed:", conv_err, file=sys.stderr)
            except Exception as exc:  # pragma: no cover
                print("fixture webm conversion error:", exc, file=sys.stderr)
        routes = {
            "/small.png": (200, "image/png", cls.small_png),
            "/large.png": (200, "image/png", cls.large_png),
            "/tiny.mp4": (200, "video/mp4", cls.mp4),
            "/tiny.webm": (200, "video/webm", cls.webm),
            "/tiny.gif": (200, "image/gif", cls.gif),
            "/bad.png": (200, "text/html; charset=utf-8", b"<html><body>not an image</body></html>"),
            "/bad.mp4": (200, "text/html; charset=utf-8", b"<html><body>not a video</body></html>"),
            "/notfound.png": (404, "text/plain; charset=utf-8", b"missing"),
        }
        cls.http = _FixtureHTTP(routes)

    @classmethod
    def tearDownClass(cls):
        cls.http.close()
        shutil.rmtree(cls.tmp_fixture, ignore_errors=True)

    def setUp(self):
        self.http.requests.clear()
        self.base = self.http.base_url

    # ---- fixture helpers -------------------------------------------------
    def make_data(self, artist: str, works: list[dict], files: dict[str, bytes] | None = None):
        data_dir = Path(tempfile.mkdtemp(prefix="media-repair-data-"))
        self.addCleanup(shutil.rmtree, data_dir, True)
        images = data_dir / "images"
        (images / "crawler" / artist).mkdir(parents=True, exist_ok=True)
        works_dir = data_dir / "crawler" / "works"
        works_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "artist_id": artist,
            "works": works,
            "sources": {},
            "crawler_last": "2026-01-01T00:00:00+08:00",
            "safe_mode": False,
        }
        works_file = works_dir / (artist + ".json")
        works_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        for rel, content in (files or {}).items():
            target = data_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        return data_dir

    @staticmethod
    def rel(artist: str, name: str) -> str:
        return "images/crawler/%s/%s" % (artist, name)

    def work(self, key: str, image: str, **extra):
        work = {
            "key": key,
            "work_id": key,
            "source": "twitter",
            "title": key,
            "url": "https://example.invalid/status/%s" % key,
            "author": "demo",
            "tags": [],
            "created_at": "2026-01-01T00:00:00+00:00",
            "rating": "safe",
            "width": 32,
            "height": 32,
            "page_count": 1,
            "image": image,
            "thumb": image,
        }
        work.update(extra)
        return work

    def staging_leftovers(self, data_dir: Path) -> list[Path]:
        found = []
        for path in data_dir.rglob("*"):
            name = path.name
            if name.startswith(".repair-tmp-") or name.startswith(".dl-") or name.startswith(".conv-") or name.endswith(".part"):
                found.append(path)
        return found


class RepairScanTests(RepairFixtureBase):
    def test_dry_run_detects_unique_files_without_writing(self):
        a = "a"
        data = self.make_data(
            a,
            [
                self.work("ok", self.rel(a, "ok.png"), thumb=self.rel(a, "ok.png"),
                          original_url=self.base + "/large.png"),
                self.work("gone", self.rel(a, "gone.png"), original_url=self.base + "/small.png"),
                self.work("zero", self.rel(a, "zero.png"), original_url=self.base + "/small.png"),
                self.work("fake", self.rel(a, "fake.png"), original_url=self.base + "/small.png"),
                self.work("nourl", self.rel(a, "nourl.png")),
                self.work("escape", "../escape.png"),
            ],
            files={
                self.rel(a, "ok.png"): self.small_png,
                self.rel(a, "zero.png"): b"",
                self.rel(a, "fake.png"): b"<html>not image</html>" + b"x" * 300,
            },
        )
        ws_before = (data / "crawler" / "works" / "a.json").read_bytes()

        result = media_repair.repair_images(data_dir=str(data), dry_run=True)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["repaired"], 0)
        self.assertEqual(result["checked"], 6)  # ok(1 个文件，被 image/thumb 引用两次)、gone、zero、fake、nourl、escape
        self.assertEqual(result["healthy"], 1)
        self.assertEqual(result["broken"], 5)
        self.assertEqual(result["would_repair"], 3)  # gone / zero / fake 可重下；nourl、escape 不可
        self.assertEqual(result["broken"], result["healthy"] + result["broken"] - result["healthy"])
        self.assertEqual(len(result["items"]), 5)  # 非法路径 image/thumb 合并为 1 条
        by_key = {item["key"]: item for item in result["items"]}
        self.assertEqual(by_key["gone"]["status"], "broken")
        self.assertTrue(by_key["gone"]["repairable"])
        self.assertEqual(by_key["nourl"]["repairable"], False)
        self.assertEqual(by_key["escape"]["repairable"], False)
        self.assertEqual(by_key["escape"]["status"], "broken")
        self.assertEqual(len(by_key["escape"]["paths"]), 2)
        self.assertEqual(len(by_key["escape"]["fields"]), 2)
        self.assertTrue(all(item["status"] == "broken" for item in result["items"]))
        self.assertIn("可重下 3 个", result["message"])
        self.assertIn("不可重下 2 个", result["message"])
        self.assertIn("未修改任何文件", result["message"])
        self.assertEqual(result["scan_errors"], [])
        # dry_run 不落盘、不发请求、不碰越界文件。
        self.assertEqual(self.http.requests, [])
        self.assertEqual((data / "crawler" / "works" / "a.json").read_bytes(), ws_before)
        self.assertFalse((data / "crawler" / "works" / "a.json.bak").exists())
        self.assertFalse((data / "escape.png").exists())

    def test_real_repair_small_png_html_failure_and_no_url(self):
        b = "b"
        data = self.make_data(
            b,
            [
                self.work("fixed", self.rel(b, "fixed.png"), original_url=self.base + "/small.png"),
                self.work("badimg", self.rel(b, "badimg.png"), original_url=self.base + "/bad.png"),
                self.work("nourl", self.rel(b, "nourl.png")),
                self.work("healthy", self.rel(b, "healthy.png"), original_url=self.base + "/large.png"),
            ],
            files={self.rel(b, "healthy.png"): self.small_png},
        )
        original_works = (data / "crawler" / "works" / "b.json").read_bytes()

        result = media_repair.repair_images(data_dir=str(data))

        self.assertFalse(result["ok"])
        self.assertEqual(result["checked"], 4)
        self.assertEqual(result["healthy"], 1)
        self.assertEqual(result["broken"], 3)
        self.assertEqual(result["repaired"], 1)
        self.assertEqual(result["failed"], 2)
        self.assertEqual(result["broken"], result["repaired"] + result["failed"])
        self.assertEqual(len(result["items"]), 3)
        by_key = {item["key"]: item for item in result["items"]}
        self.assertEqual(by_key["fixed"]["status"], "repaired")
        self.assertEqual(by_key["fixed"]["error"], "")
        self.assertEqual(by_key["badimg"]["status"], "failed")
        self.assertTrue(by_key["badimg"]["error"])
        self.assertEqual(by_key["nourl"]["status"], "failed")
        self.assertFalse(by_key["nourl"]["repairable"])
        self.assertIn("original_url", by_key["nourl"]["error"])
        # 小 PNG 被 lenient 兜底接受并修好；HTML 伪图与无 URL 不生成目标。
        fixed_file = data / self.rel(b, "fixed.png")
        self.assertTrue(fixed_file.is_file())
        self.assertEqual(fixed_file.read_bytes(), self.small_png)
        self.assertTrue(media_repair._inspect_media(fixed_file)[0])
        self.assertFalse((data / self.rel(b, "badimg.png")).exists())
        self.assertFalse((data / self.rel(b, "nourl.png")).exists())
        # 无残留临时目录/文件。
        self.assertEqual(self.staging_leftovers(data), [])
        # .bak 为原始 works 字节；本轮无后缀变更，索引未重写。
        bak = data / "crawler" / "works" / "b.json.bak"
        self.assertTrue(bak.is_file())
        self.assertEqual(bak.read_bytes(), original_works)
        self.assertEqual((data / "crawler" / "works" / "b.json").read_bytes(), original_works)
        # 小图请求至少 4 次（crawler 重试 3 次 + lenient 一次）；HTML 也确被请求过。
        paths = [r["path"] for r in self.http.requests]
        self.assertGreaterEqual(paths.count("/small.png"), 4)
        self.assertIn("/bad.png", paths)
        # 本地 twitter 候选请求带 UA、不带 Cookie（不向 mock 泄漏登录态）。
        headers = next(r["headers"] for r in self.http.requests if r["path"] == "/small.png")
        lowered = {k.casefold(): v for k, v in headers.items()}
        self.assertIn("user-agent", lowered)
        self.assertNotIn("cookie", lowered)

    def test_real_repair_then_rerun_all_healthy_keeps_bak(self):
        c = "c"
        data = self.make_data(
            c,
            [
                self.work("ok", self.rel(c, "ok.png")),
                self.work("fill", self.rel(c, "fill.png"), original_url=self.base + "/small.png"),
            ],
            files={self.rel(c, "ok.png"): self.small_png},
        )
        first = media_repair.repair_images(data_dir=str(data))
        self.assertTrue(first["ok"], first)
        self.assertEqual((first["checked"], first["healthy"], first["broken"], first["repaired"], first["failed"]), (2, 1, 1, 1, 0))
        self.assertEqual(first["items"][0]["status"], "repaired")
        self.assertTrue((data / self.rel(c, "fill.png")).is_file())
        bak = data / "crawler" / "works" / "c.json.bak"
        self.assertTrue(bak.is_file())

        self.http.requests.clear()
        second = media_repair.repair_images(data_dir=str(data))
        self.assertTrue(second["ok"])
        self.assertEqual((second["checked"], second["healthy"], second["broken"], second["repaired"], second["failed"]), (2, 2, 0, 0, 0))
        self.assertEqual(second["items"], [])
        self.assertIn("全部健康", second["message"])
        self.assertTrue(bak.is_file())
        self.assertEqual(self.http.requests, [])  # 全部健康后不再请求任何 URL

        dry = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual((dry["checked"], dry["healthy"], dry["broken"], dry["would_repair"], dry["failed"]), (2, 2, 0, 0, 0))
        self.assertEqual(dry["items"], [])

    def test_injected_downloader_old_mp4_to_webm_updates_image_and_thumb(self):
        if not self.webm:
            self.skipTest("ffmpeg 不可用，无法生成有效 WebM fixture")
        d = "d"
        old_rel = self.rel(d, "old.mp4")
        data = self.make_data(
            d,
            [self.work("old", old_rel, original_url=self.base + "/unused.mp4", is_video=True, media_type="video")],
            files={old_rel: b"not a real video" * 100},
        )
        calls: list[dict] = []

        def fake_downloader(client, candidate, staging):
            calls.append(dict(candidate))
            out = Path(staging) / ("%s.webm" % candidate.get("key", "out"))
            out.write_bytes(self.webm)
            return out.name, None

        result = media_repair.repair_images(data_dir=str(data), downloader=fake_downloader)

        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["healthy"], result["broken"], result["repaired"], result["failed"]), (1, 0, 1, 1, 0))
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].get("is_video"))
        self.assertEqual(calls[0]["source"], "twitter")
        self.assertEqual(self.http.requests, [])
        old_webm = data / self.rel(d, "old.webm")
        self.assertTrue(old_webm.is_file())
        self.assertEqual(old_webm.read_bytes(), self.webm)
        self.assertFalse((data / old_rel).exists())
        payload = json.loads((data / "crawler" / "works" / "d.json").read_text(encoding="utf-8"))
        work = payload["works"][0]
        self.assertEqual(work["image"], self.rel(d, "old.webm"))
        self.assertEqual(work["thumb"], self.rel(d, "old.webm"))
        self.assertTrue(work.get("is_video"))
        self.assertTrue(crawler._probe_video_ok(old_webm))
        bak_payload = json.loads((data / "crawler" / "works" / "d.json.bak").read_text(encoding="utf-8"))
        self.assertEqual(bak_payload["works"][0]["image"], old_rel)
        self.assertEqual(bak_payload["works"][0]["thumb"], old_rel)
        self.assertEqual(bak_payload["works"][0]["original_url"], self.base + "/unused.mp4")
        # 重扫健康，不再下载。
        again = media_repair.repair_images(data_dir=str(data), dry_run=True, downloader=fake_downloader)
        self.assertTrue(again["ok"])
        self.assertEqual((again["checked"], again["healthy"], again["broken"], again["would_repair"]), (1, 1, 0, 0))
        self.assertEqual(len(calls), 1)

    def test_injected_downloader_failure_no_partial_and_bak(self):
        h = "h"
        data = self.make_data(
            h,
            [self.work("fail", self.rel(h, "fail.png"), original_url=self.base + "/small.png")],
        )

        def bad_downloader(client, candidate, staging):
            (Path(staging) / "partial.png").write_bytes(b"partial garbage")
            return None, "mock 下载失败"

        result = media_repair.repair_images(data_dir=str(data), downloader=bad_downloader)

        self.assertFalse(result["ok"])
        self.assertEqual((result["checked"], result["healthy"], result["broken"], result["repaired"], result["failed"]), (1, 0, 1, 0, 1))
        self.assertEqual(result["broken"], result["repaired"] + result["failed"])
        item = result["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertEqual(item["error"], "mock 下载失败")
        self.assertFalse((data / self.rel(h, "fail.png")).exists())
        self.assertEqual(self.staging_leftovers(data), [])
        self.assertTrue((data / "crawler" / "works" / "h.json.bak").is_file())

    def test_downloader_returning_invalid_bytes_is_rejected(self):
        i = "i"
        data = self.make_data(
            i,
            [self.work("fakevid", self.rel(i, "fakevid.mp4"), original_url=self.base + "/unused.mp4", is_video=True)],
            files={self.rel(i, "fakevid.mp4"): b"broken"},
        )

        def bad_bytes_downloader(client, candidate, staging):
            out = Path(staging) / "fakevid.webm"
            out.write_bytes(b"<html>not a video</html>" + b"x" * 700)
            return out.name, None

        result = media_repair.repair_images(data_dir=str(data), downloader=bad_bytes_downloader)
        self.assertFalse(result["ok"])
        self.assertEqual((result["repaired"], result["failed"], result["broken"]), (0, 1, 1))
        self.assertEqual(result["items"][0]["status"], "failed")
        self.assertIn("校验失败", result["items"][0]["error"])
        self.assertFalse((data / self.rel(i, "fakevid.webm")).exists())
        self.assertTrue((data / self.rel(i, "fakevid.mp4")).exists())  # 失败不动旧文件
        self.assertEqual(self.staging_leftovers(data), [])


class RepairVideoAndIndexTests(RepairFixtureBase):
    def test_real_http_mp4_to_webm_migrates_old_name_and_regenerates_missing_webm(self):
        if not (self.mp4 and self.webm):
            self.skipTest("ffmpeg 不可用，无法完成 mp4→WebM 真实转换")
        e = "e"
        old_rel = self.rel(e, "old.mp4")
        fresh_rel = self.rel(e, "fresh.webm")
        data = self.make_data(
            e,
            [
                self.work("old", old_rel, original_url=self.base + "/tiny.mp4", is_video=True, media_type="video"),
                # 无 is_video/media_type，只有旧 .webm 引用与 mp4 原 URL，也应识别为视频。
                self.work("fresh", fresh_rel, original_url=self.base + "/tiny.mp4"),
            ],
        )
        result = media_repair.repair_images(data_dir=str(data))

        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["healthy"], result["broken"], result["repaired"], result["failed"]), (2, 0, 2, 2, 0))
        self.assertEqual(result["broken"], result["repaired"] + result["failed"])
        old_webm = data / self.rel(e, "old.webm")
        fresh_webm = data / self.rel(e, "fresh.webm")
        for path in (old_webm, fresh_webm):
            self.assertTrue(path.is_file(), path)
            self.assertTrue(crawler._webm_file_ok(path), path)
            self.assertTrue(crawler._probe_video_ok(path), path)
            self.assertNotEqual(path.read_bytes(), self.mp4)
        self.assertFalse((data / old_rel).exists())
        payload = json.loads((data / "crawler" / "works" / "e.json").read_text(encoding="utf-8"))
        by_key = {w["key"]: w for w in payload["works"]}
        self.assertEqual(by_key["old"]["image"], self.rel(e, "old.webm"))
        self.assertEqual(by_key["old"]["thumb"], self.rel(e, "old.webm"))
        self.assertEqual(by_key["fresh"]["image"], fresh_rel)
        self.assertEqual(by_key["fresh"]["thumb"], fresh_rel)
        bak = data / "crawler" / "works" / "e.json.bak"
        bak_works = {w["key"]: w for w in json.loads(bak.read_text(encoding="utf-8"))["works"]}
        self.assertEqual(bak_works["old"]["image"], old_rel)
        self.assertEqual(bak_works["old"]["thumb"], old_rel)
        self.assertEqual(bak_works["fresh"]["image"], fresh_rel)
        self.assertEqual(self.staging_leftovers(data), [])
        self.assertEqual([r["path"] for r in self.http.requests], ["/tiny.mp4", "/tiny.mp4"])
        headers = {k.casefold(): v for k, v in self.http.requests[0]["headers"].items()}
        self.assertIn("user-agent", headers)
        self.assertNotIn("cookie", headers)

        again = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(again["ok"])
        self.assertEqual((again["checked"], again["healthy"], again["broken"], again["would_repair"]), (2, 2, 0, 0))
        self.assertEqual(again["items"], [])

    def test_corrupt_works_index_dry_run_ok_and_real_message(self):
        g = "g"
        data = self.make_data(
            g,
            [self.work("g1", self.rel(g, "g1.png"), original_url=self.base + "/small.png")],
        )
        bad_json = data / "crawler" / "works" / "bad.json"
        bad_json.write_bytes(b"{not valid json")
        bad_before = bad_json.read_bytes()

        dry = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(dry["ok"], dry)
        self.assertEqual((dry["failed"], dry["checked"], dry["healthy"], dry["broken"], dry["would_repair"]), (0, 1, 0, 1, 1))
        self.assertEqual(len(dry["scan_errors"]), 1)
        self.assertIn("作品索引读取失败", dry["scan_errors"][0])
        self.assertIn("另有 1 个作品索引无法读取", dry["message"])
        dry_items = dry["items"]
        self.assertEqual(len(dry_items), 2)
        bad_items = [item for item in dry_items if item.get("scan_error")]
        self.assertEqual(len(bad_items), 1)
        self.assertEqual(bad_items[0]["status"], "failed")
        self.assertIn("作品索引读取失败", bad_items[0]["reason"])
        self.assertFalse((data / "crawler" / "works" / "g.json.bak").exists())
        self.assertEqual(bad_json.read_bytes(), bad_before)
        self.assertFalse((data / self.rel(g, "g1.png")).exists())
        self.assertEqual(self.http.requests, [])

        real = media_repair.repair_images(data_dir=str(data))
        self.assertFalse(real["ok"])
        self.assertEqual((real["failed"], real["checked"], real["healthy"], real["broken"], real["repaired"]), (1, 1, 0, 1, 1))
        self.assertEqual(len(real["scan_errors"]), 1)
        self.assertNotIn("全部健康", real["message"])
        self.assertIn("无法读取的作品索引", real["message"])
        self.assertTrue(any(item.get("scan_error") and item["status"] == "failed" for item in real["items"]))
        self.assertTrue((data / self.rel(g, "g1.png")).is_file())
        self.assertTrue((data / "crawler" / "works" / "g.json.bak").is_file())
        self.assertEqual(bad_json.read_bytes(), bad_before)

    def test_artist_filter_limits_scan(self):
        data = self.make_data(
            "x",
            [self.work("x1", self.rel("x", "x1.png"), original_url=self.base + "/small.png")],
        )
        (data / "crawler" / "works" / "y.json").write_text(
            json.dumps({"artist_id": "y", "works": [self.work("y1", self.rel("y", "y1.png"), original_url=self.base + "/small.png")]}, ensure_ascii=False),
            encoding="utf-8",
        )
        only_x = media_repair.repair_images(data_dir=str(data), artist_id="x", dry_run=True)
        self.assertTrue(only_x["ok"])
        self.assertEqual((only_x["checked"], only_x["healthy"], only_x["broken"], only_x["would_repair"]), (1, 0, 1, 1))
        self.assertEqual({item["key"] for item in only_x["items"]}, {"x1"})
        self.assertEqual(self.http.requests, [])

        missing = media_repair.repair_images(data_dir=str(data), artist_id="nobody", dry_run=True)
        self.assertTrue(missing["ok"])
        self.assertEqual((missing["checked"], missing["broken"]), (0, 0))
        self.assertEqual(missing["items"], [])


class ProfileMediaRepairTests(RepairFixtureBase):
    """task-23：curated/imported 画师 representative_works 本地预览媒体的覆盖与安全边界。"""

    @staticmethod
    def prel(artist: str, name: str) -> str:
        return "images/imported/%s/%s" % (artist, name)

    def preview_work(self, work_id: str, image: str, thumb: str | None = None, original_url: str | None = None):
        work = {
            "work_id": work_id,
            "title": work_id,
            "url": "https://example.invalid/works/%s" % work_id,
            "source": "pixiv",
            "image": image,
            "thumb": image if thumb is None else thumb,
        }
        if original_url is not None:
            work["original_url"] = original_url
        return work

    def profile_artist(self, artist_id: str, works: list[dict], avatar: str | None = None):
        artist = {
            "id": artist_id,
            "name": "Artist " + artist_id,
            "representative_works": works,
        }
        if avatar is not None:
            artist["avatar"] = avatar
        return artist

    def make_profiles(
        self,
        curated: list[dict] | None = None,
        imported: list[dict] | None = None,
        files: dict[str, bytes] | None = None,
        crawler: dict[str, list[dict]] | None = None,
    ):
        """只建临时 data：画师档案、预览图与可选的 crawler works；不触碰真实数据。"""
        data_dir = Path(tempfile.mkdtemp(prefix="media-repair-profiles-"))
        self.addCleanup(shutil.rmtree, data_dir, True)
        for kind, artists in (("curated", curated), ("imported", imported)):
            if artists is None:
                continue
            path = data_dir / kind / "artists.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"artists": artists, "generated_at": "2026-01-01T00:00:00+00:00"}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        for artist, works in (crawler or {}).items():
            works_dir = data_dir / "crawler" / "works"
            works_dir.mkdir(parents=True, exist_ok=True)
            (works_dir / (artist + ".json")).write_text(
                json.dumps({"artist_id": artist, "works": works, "sources": {}}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        for rel, content in (files or {}).items():
            target = data_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        return data_dir

    def test_profile_dry_run_dedups_curated_imported_ignores_avatar_and_combines_crawler(self):
        a = "pixiv_111"
        p1 = self.prel(a, "p1.png")
        p2 = self.prel(a, "missing.png")
        p3 = self.prel(a, "broken.png")
        avatar_bad = self.prel(a, "avatar-broken.png")
        avatar_missing = self.prel(a, "avatar-missing.png")
        c_rel = self.rel("cx", "c1.png")
        curated = [self.profile_artist(a, [
            self.preview_work("w1", p1, p1),
            self.preview_work("w2", p2, p2, self.base + "/small.png"),
            self.preview_work("w3", p3, p3, self.base + "/large.png"),
        ], avatar=avatar_missing)]
        # imported 与 curated 引用同一批预览文件；只有 curated 带 original_url。
        # 其 avatar 指向一个存在的损坏文件，也必须完全不被扫描/计入。
        imported = [self.profile_artist(a, [
            self.preview_work("w2", p2, p2),
            self.preview_work("w3", p3, p3),
        ], avatar=avatar_bad)]
        data = self.make_profiles(
            curated=curated,
            imported=imported,
            crawler={"cx": [self.work("c1", c_rel)]},
            files={
                p1: self.small_png,
                p3: b"not an image" * 80,
                avatar_bad: b"not an avatar" * 30,
                c_rel: self.small_png,
            },
        )
        curated_before = (data / "curated" / "artists.json").read_bytes()
        imported_before = (data / "imported" / "artists.json").read_bytes()

        result = media_repair.repair_images(data_dir=str(data), dry_run=True)

        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["healthy"], result["broken"], result["would_repair"], result["repaired"], result["failed"]), (4, 2, 2, 2, 0, 0))
        self.assertEqual({item["key"] for item in result["items"]}, {"w2", "w3"})
        for item in result["items"]:
            self.assertEqual(item["status"], "broken")
            self.assertTrue(item["repairable"])
            self.assertTrue(item["would_repair"])
            self.assertEqual(item["artist_id"], a)
            self.assertEqual(item["bucket"], "profiles")
            self.assertEqual(item["works_file"], str(data / "curated" / "artists.json"))
        self.assertEqual(result["counts_by_source"]["crawler"], {"checked": 1, "healthy": 1, "broken": 0, "repaired": 0, "failed": 0, "would_repair": 0})
        self.assertEqual(result["counts_by_source"]["profiles"], {"checked": 3, "healthy": 1, "broken": 2, "repaired": 0, "failed": 0, "would_repair": 2})
        self.assertIn("Eagle", result["coverage_note"])
        self.assertEqual(result["scan_errors"], [])
        self.assertEqual(self.http.requests, [])
        # dry_run 完全不写：档案、预览文件不变，无备份/临时残留；损坏头像与缺省头像不计入。
        self.assertEqual((data / "curated" / "artists.json").read_bytes(), curated_before)
        self.assertEqual((data / "imported" / "artists.json").read_bytes(), imported_before)
        self.assertEqual((data / p3).read_bytes(), b"not an image" * 80)
        self.assertFalse((data / p2).exists())
        self.assertFalse((data / "curated" / "artists.json.bak").exists())
        self.assertFalse((data / "imported" / "artists.json.bak").exists())
        self.assertEqual(self.staging_leftovers(data), [])
        self.assertNotIn("avatar", json.dumps(result["items"], ensure_ascii=False))

    def test_profile_real_repair_shared_file_with_curated_url_updates_health_and_keeps_bak(self):
        a = "pixiv_200"
        shared = self.prel(a, "shared.png")
        curated = [self.profile_artist(a, [
            self.preview_work("shared", shared, shared, self.base + "/small.png"),
        ])]
        imported = [self.profile_artist(a, [
            self.preview_work("shared", shared, shared),  # 无 URL 的导入副本共用同一文件
        ])]
        data = self.make_profiles(curated=curated, imported=imported, files={shared: b"bad preview bytes" * 120})
        original_bytes = (data / shared).read_bytes()
        curated_before = (data / "curated" / "artists.json").read_bytes()
        imported_before = (data / "imported" / "artists.json").read_bytes()

        result = media_repair.repair_images(data_dir=str(data))

        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["healthy"], result["broken"], result["repaired"], result["failed"]), (1, 0, 1, 1, 0))
        self.assertEqual(result["counts_by_source"]["profiles"], {"checked": 1, "healthy": 0, "broken": 1, "repaired": 1, "failed": 0, "would_repair": 0})
        self.assertEqual(result["counts_by_source"]["crawler"], {"checked": 0, "healthy": 0, "broken": 0, "repaired": 0, "failed": 0, "would_repair": 0})
        self.assertEqual((data / shared).read_bytes(), self.small_png)
        self.assertTrue(media_repair._inspect_media(data / shared)[0])
        paths = [r["path"] for r in self.http.requests]
        self.assertGreaterEqual(paths.count("/small.png"), 4)
        # 两个档案都先备份原始字节（即使导入副本自己没有 URL）；路径未变，JSON 不被重写。
        for kind, before in (("curated", curated_before), ("imported", imported_before)):
            path = data / kind / "artists.json"
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual((data / kind / "artists.json.bak").read_bytes(), before)
            self.assertTrue(result["backup"].__contains__(str(data / kind / "artists.json.bak")))
        self.assertEqual(self.staging_leftovers(data), [])

        again = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(again["ok"])
        self.assertEqual((again["checked"], again["healthy"], again["broken"], again["would_repair"]), (1, 1, 0, 0))
        self.assertEqual(again["items"], [])
        # 已修复后的 .bak 保留。
        self.assertTrue((data / "curated" / "artists.json.bak").is_file())
        self.assertTrue((data / "imported" / "artists.json.bak").is_file())

    def test_profile_real_failure_and_unrepairable_keep_original_and_backup(self):
        a = "pixiv_301"
        good = self.prel(a, "good.png")
        bad_dl = self.prel(a, "bad-download.png")
        nourl = self.prel("pixiv_302", "no-url.png")
        original_nourl = b"corrupt preview" * 100
        curated = [
            self.profile_artist(a, [
                self.preview_work("good", good, good),
                self.preview_work("bad-download", bad_dl, bad_dl, self.base + "/bad.png"),
            ]),
            self.profile_artist("pixiv_302", [self.preview_work("no-url", nourl, nourl)]),
        ]
        data = self.make_profiles(curated=curated, files={good: self.small_png, nourl: original_nourl})
        before = (data / "curated" / "artists.json").read_bytes()

        dry = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual((dry["checked"], dry["healthy"], dry["broken"], dry["would_repair"], dry["failed"]), (3, 1, 2, 1, 0))
        by_key = {item["key"]: item for item in dry["items"]}
        self.assertTrue(by_key["bad-download"]["repairable"])
        self.assertFalse(by_key["no-url"]["repairable"])
        self.assertEqual(self.http.requests, [])
        self.assertFalse((data / "curated" / "artists.json.bak").exists())

        real = media_repair.repair_images(data_dir=str(data))
        self.assertFalse(real["ok"])
        self.assertEqual((real["checked"], real["healthy"], real["broken"], real["repaired"], real["failed"]), (3, 1, 2, 0, 2))
        self.assertEqual(real["broken"], real["repaired"] + real["failed"])
        real_by_key = {item["key"]: item for item in real["items"]}
        self.assertEqual(real_by_key["bad-download"]["status"], "failed")
        self.assertEqual(real_by_key["no-url"]["status"], "failed")
        self.assertIn("original_url", real_by_key["no-url"]["error"])
        paths = [r["path"] for r in self.http.requests]
        self.assertIn("/bad.png", paths)
        self.assertNotIn("/small.png", paths)
        self.assertFalse((data / bad_dl).exists())  # HTML 伪图失败后不生成目标
        self.assertEqual((data / nourl).read_bytes(), original_nourl)
        self.assertEqual((data / "curated" / "artists.json").read_bytes(), before)
        self.assertEqual((data / "curated" / "artists.json.bak").read_bytes(), before)
        self.assertEqual(self.staging_leftovers(data), [])

    def test_profile_artist_filter_limits_profile_scan(self):
        a = "pixiv_a"
        b = "pixiv_b"
        pa = self.prel(a, "a.png")
        pb = self.prel(b, "b.png")
        curated = [
            self.profile_artist(a, [self.preview_work("wa", pa, pa, self.base + "/small.png")]),
            self.profile_artist(b, [self.preview_work("wb", pb, pb, self.base + "/small.png")]),
        ]
        data = self.make_profiles(curated=curated, files={pb: b"broken" * 100})
        only_a = media_repair.repair_images(data_dir=str(data), artist_id=a, dry_run=True)
        self.assertTrue(only_a["ok"])
        self.assertEqual((only_a["checked"], only_a["healthy"], only_a["broken"], only_a["would_repair"]), (1, 0, 1, 1))
        self.assertEqual({item["key"] for item in only_a["items"]}, {"wa"})
        self.assertEqual(only_a["counts_by_source"]["profiles"]["checked"], 1)
        self.assertEqual(self.http.requests, [])

        nobody = media_repair.repair_images(data_dir=str(data), artist_id="nobody", dry_run=True)
        self.assertTrue(nobody["ok"])
        self.assertEqual((nobody["checked"], nobody["broken"]), (0, 0))
        self.assertEqual(nobody["items"], [])

    def test_corrupt_profile_json_reported_without_breaking_other_sources_or_writes(self):
        a = "pixiv_401"
        good = self.prel(a, "good.png")
        imported = [self.profile_artist("pixiv_402", [self.preview_work("ok", self.prel("pixiv_402", "ok.png"))])]
        # 用一个健康导入预览让总 checked>0；同时故意破坏 curated 档案 JSON。
        data = self.make_profiles(
            curated=[],
            imported=imported,
            files={self.prel("pixiv_402", "ok.png"): self.small_png, good: self.small_png},
        )
        curated_file = data / "curated" / "artists.json"
        curated_file.write_bytes(b"{broken profile json")
        bad_before = curated_file.read_bytes()

        dry = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(dry["ok"], dry)
        self.assertEqual((dry["failed"], dry["checked"], dry["healthy"], dry["broken"]), (0, 1, 1, 0))
        self.assertEqual(len(dry["scan_errors"]), 1)
        self.assertIn("画师档案读取失败", dry["scan_errors"][0])
        self.assertIn("另有 1 个画师档案无法读取", dry["message"])
        self.assertTrue(any(item.get("scan_error") and item.get("owner") == "profile" for item in dry["items"]))
        self.assertFalse((data / "curated" / "artists.json.bak").exists())
        self.assertEqual(curated_file.read_bytes(), bad_before)

        real = media_repair.repair_images(data_dir=str(data))
        self.assertFalse(real["ok"])
        self.assertEqual((real["failed"], real["checked"], real["healthy"], real["broken"]), (1, 1, 1, 0))
        self.assertEqual(len(real["scan_errors"]), 1)
        self.assertIn("画师档案无法读取", real["message"])
        self.assertFalse((data / "curated" / "artists.json.bak").exists())
        self.assertEqual(curated_file.read_bytes(), bad_before)
        self.assertEqual(self.http.requests, [])

    def test_video_original_url_on_profile_preview_does_not_migrate_preview_to_webm(self):
        a = "pixiv_501"
        preview = self.prel(a, "preview.png")
        curated = [self.profile_artist(a, [
            self.preview_work("clip-preview", preview, preview, self.base + "/clip.mp4"),
        ])]
        data = self.make_profiles(curated=curated, files={preview: b"not a preview" * 100})
        before = (data / "curated" / "artists.json").read_bytes()
        self.http.routes["/clip.mp4"] = (200, "image/png", self.small_png)
        self.addCleanup(lambda: self.http.routes.pop("/clip.mp4", None))

        dry = media_repair.repair_images(data_dir=str(data), dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual((dry["checked"], dry["broken"], dry["would_repair"]), (1, 1, 1))
        self.assertEqual(dry["items"][0]["status"], "broken")
        self.assertFalse(dry["items"][0]["video"])
        self.assertTrue(dry["items"][0]["target"].endswith("preview.png"))

        result = media_repair.repair_images(data_dir=str(data))
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["repaired"], result["failed"]), (1, 1, 0))
        self.assertEqual((data / preview).read_bytes(), self.small_png)
        self.assertFalse((data / self.prel(a, "preview.webm")).exists())
        self.assertEqual((data / "curated" / "artists.json").read_bytes(), before)
        self.assertEqual((data / "curated" / "artists.json.bak").read_bytes(), before)
        self.assertIn("/clip.mp4", [r["path"] for r in self.http.requests])

    def test_injected_profile_video_migration_updates_curated_and_imported_refs(self):
        if not self.webm:
            self.skipTest("ffmpeg 不可用，无法生成有效 WebM fixture")
        a = "pixiv_502"
        old_rel = self.prel(a, "old.mp4")
        curated = [self.profile_artist(a, [
            self.preview_work("old", old_rel, old_rel, self.base + "/unused.mp4"),
        ])]
        imported = [self.profile_artist(a, [
            self.preview_work("old", old_rel, old_rel),
        ])]
        data = self.make_profiles(curated=curated, imported=imported, files={old_rel: b"not a real video" * 100})
        original_curated = (data / "curated" / "artists.json").read_bytes()
        original_imported = (data / "imported" / "artists.json").read_bytes()
        calls: list[dict] = []

        def fake_downloader(client, candidate, staging):
            calls.append(dict(candidate))
            out = Path(staging) / ("%s.webm" % candidate.get("key", "out"))
            out.write_bytes(self.webm)
            return out.name, None

        result = media_repair.repair_images(data_dir=str(data), downloader=fake_downloader)

        self.assertTrue(result["ok"], result)
        self.assertEqual((result["checked"], result["broken"], result["repaired"], result["failed"]), (1, 1, 1, 0))
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].get("is_video"))
        self.assertEqual(self.http.requests, [])
        new_rel = self.prel(a, "old.webm")
        self.assertTrue((data / new_rel).is_file())
        self.assertEqual((data / new_rel).read_bytes(), self.webm)
        self.assertFalse((data / old_rel).exists())
        for kind, original in (("curated", original_curated), ("imported", original_imported)):
            payload = json.loads((data / kind / "artists.json").read_text(encoding="utf-8"))
            work = payload["artists"][0]["representative_works"][0]
            self.assertEqual(work["image"], new_rel)
            self.assertEqual(work["thumb"], new_rel)
            bak = data / kind / "artists.json.bak"
            self.assertEqual(bak.read_bytes(), original)
            bak_payload = json.loads(bak.read_text(encoding="utf-8"))
            self.assertEqual(bak_payload["artists"][0]["representative_works"][0]["image"], old_rel)
            self.assertEqual(bak_payload["artists"][0]["representative_works"][0]["thumb"], old_rel)
        self.assertEqual(self.staging_leftovers(data), [])
        again = media_repair.repair_images(data_dir=str(data), dry_run=True, downloader=fake_downloader)
        self.assertTrue(again["ok"])
        self.assertEqual((again["checked"], again["healthy"], again["broken"]), (1, 1, 0))
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
