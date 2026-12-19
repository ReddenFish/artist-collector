# -*- coding: utf-8 -*-
"""动图/视频 → WebM 的离线回归测试。

运行：
    python -m unittest tools.test_animated_webm -v
    python tools/test_animated_webm.py

测试不访问外网、不写真实 data / Eagle；HTTP 与 FxTwitter 响应均为本机 fixture。
需要 ffmpeg 的用例在找不到 ffmpeg 或无法生成 fixture 时自动 skip，并写明原因。
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import crawler

FFMPEG = crawler._find_ffmpeg()
FIX: dict = {}


# ---------------------------------------------------------------------------
# 离线 fixture 生成
# ---------------------------------------------------------------------------


def _run_ffmpeg(args: list, timeout: int = 90):
    if not FFMPEG:
        return None
    try:
        return subprocess.run(
            [str(FFMPEG)] + [str(arg) for arg in args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _make_mp4(out: Path) -> bytes:
    if not FFMPEG:
        return b""
    prefix = [
        "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=0.8",
    ]
    codecs = (
        ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
        ["-c:v", "mpeg4", "-q:v", "5", "-pix_fmt", "yuv420p"],
    )
    for codec in codecs:
        try:
            out.unlink()
        except OSError:
            pass
        proc = _run_ffmpeg(prefix + codec + [out])
        if proc is not None and proc.returncode == 0 and out.is_file() and out.stat().st_size > 200:
            return out.read_bytes()
    return b""


def _make_gif(out: Path) -> bytes:
    if not FFMPEG:
        return b""
    proc = _run_ffmpeg(
        [
            "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=size=64x64:rate=8:duration=0.6",
            "-vf", "split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse",
            "-loop", "0", out,
        ]
    )
    if proc is not None and proc.returncode == 0 and out.is_file() and out.stat().st_size > 200:
        return out.read_bytes()
    return b""


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _png_bytes(width: int = 128, height: int = 128) -> bytes:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw.extend(((x * 3 + y * 5) % 256, (x * 7 + y * 2) % 256, (x + y * 11) % 256))
    compressed = zlib.compress(bytes(raw), 1)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


class _FixtureHTTP:
    """极简本机 HTTP 服务：记录每次请求路径/请求头，返回预设二进制。"""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        fixture = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                headers = {key.lower(): value for key, value in self.headers.items()}
                with fixture._lock:
                    fixture.requests.append(
                        {"path": parsed.path, "query": parsed.query, "headers": headers}
                    )
                route = fixture.routes.get(parsed.path)
                if route is None:
                    status, ctype, body = (404, "text/plain; charset=utf-8", b"not found")
                elif callable(route):
                    status, ctype, body = route(parsed, headers)
                else:
                    status, ctype, body = route
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    if body:
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, fmt, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="webm-fixture-http", daemon=True)
        self.thread.start()

    def close(self):
        try:
            self.server.shutdown()
        finally:
            self.server.server_close()
            self.thread.join(timeout=5)


def setUpModule():
    tmp = Path(tempfile.mkdtemp(prefix="animated-webm-test-"))
    FIX["tmp"] = tmp
    FIX["flaky_n"] = 0
    try:
        mp4 = _make_mp4(tmp / "fixture.mp4")
        gif = _make_gif(tmp / "fixture.gif")
        webm = b""
        if mp4:
            out, _err = crawler._convert_video_to_webm(tmp / "fixture.mp4", tmp)
            if out is not None and out.is_file():
                webm = out.read_bytes()
                try:
                    out.unlink()
                except OSError:
                    pass
        png = _png_bytes(128, 128)
        bad_html = (
            b"<!DOCTYPE html><html><head><title>blocked</title></head><body>"
            + b"not a media file " * 300
            + b"</body></html>"
        )

        def flaky(_parsed, _headers):
            FIX["flaky_n"] = FIX.get("flaky_n", 0) + 1
            if FIX["flaky_n"] <= 1:
                return (500, "text/plain; charset=utf-8", b"temporary error")
            return (200, "video/mp4", FIX.get("mp4") or b"")

        routes = {
            "/photo.png": (200, "image/png", png),
            "/vid.mp4": (200, "video/mp4", mp4),
            "/vid.webm": (200, "video/webm", webm),
            "/anim.gif": (200, "image/gif", gif),
            # 图片分支要求 ≥5KB；/anim.gif 保持小文件用于视频转码测试。
            "/large.gif": (200, "image/gif", gif + b"\x00" * 3000),
            "/bad-type.mp4": (200, "text/html; charset=utf-8", bad_html),
            "/bad-body.mp4": (200, "video/mp4", bad_html),
            "/tiny.mp4": (200, "video/mp4", b"\x00\x00\x00\x18ftypisom" + b"\x00" * 24),
            "/notfound.mp4": (404, "text/plain; charset=utf-8", b"not found"),
            "/flaky.mp4": flaky,
            "/gel/v1.mp4": (200, "video/mp4", mp4),
            "/gel/v2.webm": (200, "video/webm", webm),
            "/gel/v.webm": (200, "video/webm", webm),
            "/gel/img1.png": (200, "image/png", png),
            "/gel/a.png": (200, "image/png", png),
        }
        http = _FixtureHTTP(routes)
        FIX.update(
            mp4=mp4,
            gif=gif,
            webm=webm,
            png=png,
            bad_html=bad_html,
            http=http,
            url=http.url,
            requests=http.requests,
        )
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def tearDownModule():
    http = FIX.pop("http", None)
    if http is not None:
        http.close()
    tmp = FIX.pop("tmp", None)
    if tmp is not None:
        shutil.rmtree(tmp, ignore_errors=True)


def _tweet(
    tweet_id,
    text: str = "",
    *,
    screen: str = "DemoArtist",
    name: str = "Demo",
    media=None,
    **extra,
) -> dict:
    result = {
        "id": str(tweet_id),
        "url": "https://x.com/%s/status/%s" % (screen, tweet_id),
        "text": text,
        "author": {"screen_name": screen, "name": name},
        "possibly_sensitive": False,
        "likes": 12,
        "bookmarks": 3,
        "replies": 1,
        "reposts": 4,
        "views": 100,
        "created_at": "2026-12-19T08:00:00.000Z",
    }
    if media is not None:
        result["media"] = media
    result.update(extra)
    return result


class _MediaCase(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="case-", dir=str(FIX["tmp"])))
        self.data_dir = self.work / "data"
        self.media_dir = self.work / "images"
        self.dest = self.work / "dest"
        for path in (self.data_dir, self.media_dir, self.dest):
            path.mkdir(parents=True, exist_ok=True)
        self.client = crawler._HttpClient(proxies=None)

    def tearDown(self):
        local = getattr(self.client, "_local", None)
        session = getattr(local, "session", None) if local is not None else None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
        shutil.rmtree(self.work, ignore_errors=True)

    @property
    def base_url(self) -> str:
        return FIX["url"]

    def _need_mp4(self):
        if not FIX.get("mp4"):
            self.skipTest("ffmpeg 不可用或无法生成 mp4 fixture，跳过视频转码测试")

    def _need_gif(self):
        if not FIX.get("gif"):
            self.skipTest("ffmpeg 不可用或无法生成 gif fixture，跳过动图转码测试")

    def _need_webm(self):
        if not FIX.get("webm"):
            self.skipTest("ffmpeg 不可用或无法生成 webm fixture，跳过 webm 直下测试")

    def _reqs(self, path: str) -> list[dict]:
        return [item for item in FIX["requests"] if item["path"] == path]

    def _cand(self, key: str, path_or_url: str, **overrides) -> dict:
        url = path_or_url if path_or_url.startswith(("http://", "https://")) else self.base_url + path_or_url
        candidate = {
            "key": key,
            "source": "twitter",
            "_image_url": url,
            "_download_headers": dict(crawler._TW_VIDEO_DOWNLOAD_HEADERS),
        }
        candidate.update(overrides)
        return candidate

    def _download(self, key: str, path_or_url: str, **overrides):
        return crawler._download_candidate(self.client, self._cand(key, path_or_url, **overrides), self.dest)

    def _media_file(self, rel: str) -> Path:
        """crawl_artist 写入 works 的路径是 images/crawler/...，媒体根已由测试指定。"""
        parts = Path(rel).parts
        if parts and parts[0] == "images":
            parts = parts[1:]
        return self.media_dir.joinpath(*parts)


# ---------------------------------------------------------------------------
# 1. 魔数 / 候选判定 / 转码 / 校验
# ---------------------------------------------------------------------------


class VideoMagicPolicyTests(_MediaCase):
    def test_sniff_video_containers(self):
        self.assertEqual(crawler._sniff_video(b"\x1a\x45\xdf\xa3" + b"\x00" * 12 + b"webm"), "webm")
        self.assertEqual(crawler._sniff_video(b"\x1a\x45\xdf\xa3" + b"\x00" * 12 + b"matroska"), "mkv")
        self.assertEqual(crawler._sniff_video(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 12), "mp4")
        self.assertEqual(crawler._sniff_video(b"\x00\x00\x00\x18ftypM4V " + b"\x00" * 12), "mp4")
        self.assertEqual(crawler._sniff_video(b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 12), "mov")
        self.assertEqual(crawler._sniff_video(b"GIF89a" + b"\x00" * 20), "gif")
        self.assertEqual(crawler._sniff_video(b"GIF87a" + b"\x00" * 20), "gif")
        self.assertEqual(crawler._sniff_video(b"FLV\x01" + b"\x00" * 20), "flv")
        # ftyp 视频容器不能误判成 avif 图片
        self.assertEqual(crawler._sniff_video(b"\x00\x00\x00\x18ftypavif" + b"\x00" * 12), "")
        self.assertEqual(crawler._sniff_video(b"\x00\x00\x00\x18ftypavis" + b"\x00" * 12), "")
        self.assertEqual(crawler._sniff_video(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20), "")
        self.assertEqual(crawler._sniff_video(b"<html><body>nope</body></html>"), "")
        self.assertEqual(crawler._sniff_video(b""), "")

    def test_video_extensions_and_candidate_detection(self):
        self.assertEqual(crawler._video_ext_from_url("https://x.test/a.mp4?tag=12"), "mp4")
        self.assertEqual(crawler._video_ext_from_url("https://x.test/a.WEBM"), "webm")
        self.assertEqual(crawler._video_ext_from_url("https://x.test/a.gif"), "gif")
        self.assertEqual(crawler._video_ext_from_url("https://x.test/a.jpg"), "")
        self.assertTrue(crawler._is_video_candidate({"is_video": True, "_image_url": "https://x.test/a" + ".jpg"}))
        self.assertTrue(crawler._is_video_candidate({"media_type": "video", "_image_url": "https://x.test/a.jpg"}))
        self.assertTrue(crawler._is_video_candidate({"_image_url": "https://x.test/a.mp4?tag=1"}))
        self.assertTrue(crawler._is_video_candidate({"_image_url": "https://x.test/a.webm"}))
        self.assertFalse(crawler._is_video_candidate({"_image_url": "https://x.test/a.gif"}))
        self.assertFalse(crawler._is_video_candidate({"_image_url": "https://x.test/a.jpg"}))
        self.assertFalse(crawler._is_video_candidate({}))

    def test_webm_validation_and_probe(self):
        self._need_webm()
        good = self.dest / "good.webm"
        good.write_bytes(FIX["webm"])
        self.assertTrue(crawler._webm_file_ok(good))
        self.assertTrue(crawler._probe_video_ok(good))
        bad_html = self.dest / "bad.webm"
        bad_html.write_bytes(FIX["bad_html"])
        self.assertFalse(crawler._webm_file_ok(bad_html))
        if crawler._find_ffprobe():
            self.assertFalse(crawler._probe_video_ok(bad_html))
        truncated = self.dest / "truncated.webm"
        truncated.write_bytes(FIX["webm"][:100])
        self.assertFalse(crawler._webm_file_ok(truncated))
        empty = self.dest / "empty.webm"
        empty.write_bytes(b"")
        self.assertFalse(crawler._webm_file_ok(empty))
        missing = self.dest / "missing.webm"
        self.assertFalse(crawler._webm_file_ok(missing))
        if crawler._find_ffprobe():
            self.assertFalse(crawler._probe_video_ok(missing))

    def test_convert_mp4_and_gif_to_webm(self):
        self._need_mp4()
        self._need_gif()
        for label, data, suffix in (("mp4", FIX["mp4"], ".mp4"), ("gif", FIX["gif"], ".gif")):
            with self.subTest(kind=label):
                src = self.dest / ("source" + suffix)
                src.write_bytes(data)
                out, error = crawler._convert_video_to_webm(src, self.dest)
                self.assertIsNotNone(out, "转码失败：%s" % error)
                self.assertEqual(out.suffix, ".webm")
                self.assertTrue(out.is_file())
                raw = out.read_bytes()
                self.assertEqual(raw[:4], b"\x1a\x45\xdf\xa3")
                self.assertTrue(crawler._webm_file_ok(out))
                ffprobe = crawler._find_ffprobe()
                if ffprobe:
                    proc = subprocess.run(
                        [str(ffprobe), "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1",
                         str(out)],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False,
                    )
                    codec = proc.stdout.decode("utf-8", "replace").strip().casefold()
                    self.assertIn(codec, ("vp9", "vp8"), "WebM 应为 VP9/VP8 编码，实际 %r" % codec)
                    audio = subprocess.run(
                        [str(ffprobe), "-v", "error", "-select_streams", "a", "-show_entries",
                         "stream=index", "-of", "csv=p=0", str(out)],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False,
                    )
                    self.assertEqual(audio.stdout.decode("utf-8", "replace").strip(), "")
                # _convert_video_to_webm 返回临时 .conv-*.webm 由调用方原子替换；模拟保存后再检查残留。
                final = self.dest / "converted.webm"
                out.replace(final)
                self.assertTrue(crawler._webm_file_ok(final))
                leftovers = [p.name for p in self.dest.iterdir() if p.name.startswith(".conv-")]
                self.assertEqual(leftovers, [], "转码结果替换后不应遗留 .conv-* 临时文件")
                final.unlink()
                src.unlink()

    def test_convert_missing_ffmpeg_reports_error_without_damage(self):
        self._need_mp4()
        src = self.dest / "input.mp4"
        src.write_bytes(FIX["mp4"])
        with mock.patch.object(crawler, "_find_ffmpeg", return_value=None):
            out, error = crawler._convert_video_to_webm(src, self.dest)
        self.assertIsNone(out)
        self.assertIsNotNone(error)
        self.assertIn("ffmpeg", error.lower())
        self.assertFalse((self.dest / "input.webm").exists())
        self.assertEqual([p.name for p in self.dest.iterdir() if p.name.startswith(".conv-")], [])

    def test_convert_invalid_input_fails_cleanly(self):
        self._need_mp4()
        src = self.dest / "broken.mp4"
        src.write_bytes(FIX["bad_html"])
        out, error = crawler._convert_video_to_webm(src, self.dest)
        self.assertIsNone(out)
        self.assertTrue(error, "失败的转换必须返回错误说明")
        self.assertFalse((self.dest / "broken.webm").exists())
        self.assertEqual([p.name for p in self.dest.iterdir() if p.name.startswith(".conv-")], [])


# ---------------------------------------------------------------------------
# 2. Twitter/FxTwitter 候选解析（纯函数，无网络）
# ---------------------------------------------------------------------------


class TwitterVideoCandidateTests(_MediaCase):
    def test_pick_video_variant_prefers_highest_bitrate_mp4(self):
        variants = [
            {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/a.m3u8", "bitrate": 9999999},
            {"content_type": "video/mp4", "url": "https://video.twimg.com/a_832.mp4", "bitrate": 832000},
            {"content_type": "video/mp4", "url": "https://video.twimg.com/a_2176.mp4", "bitrate": 2176000},
            {"content_type": "video/webm", "url": "https://video.twimg.com/a_2176.webm", "bitrate": 2176000},
            {"content_type": "video/mp4", "url": "https://video.twimg.com/a_hls.m3u8?x=1", "bitrate": 5000000},
        ]
        url, bitrate = crawler._tw_pick_video_variant(variants)
        self.assertEqual(url, "https://video.twimg.com/a_2176.mp4")
        self.assertEqual(bitrate, 2176000)
        url2, bitrate2 = crawler._tw_pick_video_variant({"low": {"src": "https://video.twimg.com/low.mp4", "bitrate": "320000"}})
        self.assertEqual(url2, "https://video.twimg.com/low.mp4")
        self.assertEqual(bitrate2, 320000)
        url3, bitrate3 = crawler._tw_pick_video_variant(["https://video.twimg.com/x.m3u8", "https://video.twimg.com/x.webm"])
        self.assertEqual(url3, "https://video.twimg.com/x.webm")
        self.assertEqual(bitrate3, 0)
        self.assertEqual(crawler._tw_pick_video_variant([{"url": "https://video.twimg.com/x.m3u8"}]), ("", 0))
        self.assertEqual(crawler._tw_pick_video_variant(None), ("", 0))

    def test_collect_v2_videos_with_variants_all_and_dedup(self):
        result = {
            "id": "511",
            "author": {"screen_name": "DemoArtist", "name": "Demo"},
            "media": {
                "photos": [{"url": "https://pbs.twimg.com/media/photo1.jpg?name=small"}],
                "videos": [
                    {
                        "variants": [
                            {"url": "https://video.twimg.com/v/aaa.m3u8", "content_type": "application/x-mpegURL", "bitrate": 9999999},
                            {"url": "https://video.twimg.com/v/aaa_832.mp4", "content_type": "video/mp4", "bitrate": 832000},
                            {"url": "https://video.twimg.com/v/aaa_2176.mp4", "content_type": "video/mp4", "bitrate": 2176000},
                        ],
                        "thumbnail_url": "https://pbs.twimg.com/ext_tw_video_thumb/aaa.jpg",
                        "width": 1920,
                        "height": 1080,
                        "duration": 12,
                    },
                    {
                        "url": "https://video.twimg.com/v/direct.mp4?tag=12",
                        "thumbnail_url": "https://pbs.twimg.com/thumb_direct.jpg",
                        "width": 640,
                        "height": 360,
                        "duration": 7,
                        "format": "video/mp4",
                    },
                    {"url": "https://video.twimg.com/v/direct.mp4?tag=12"},
                ],
                "all": [
                    {"type": "photo", "url": "https://pbs.twimg.com/media/photo1.jpg?name=small"},
                    {"type": "video", "url": "https://video.twimg.com/v/direct.mp4?tag=12"},
                ],
            },
            "extended_entities": {
                "media": [
                    {
                        "type": "video",
                        "video_info": {
                            "variants": [
                                {"url": "https://video.twimg.com/v/aaa_2176.mp4", "content_type": "video/mp4", "bitrate": 2176000}
                            ]
                        },
                    }
                ]
            },
        }
        videos = crawler._tw_collect_video_descriptors(result)
        self.assertEqual(
            [item["url"] for item in videos],
            ["https://video.twimg.com/v/aaa_2176.mp4", "https://video.twimg.com/v/direct.mp4?tag=12"],
        )
        first, second = videos
        self.assertEqual(first["bitrate"], 2176000)
        self.assertEqual(first["width"], 1920)
        self.assertEqual(first["height"], 1080)
        self.assertEqual(first["duration"], 12)
        self.assertEqual(first["thumbnail_url"], "https://pbs.twimg.com/ext_tw_video_thumb/aaa.jpg")
        self.assertEqual(second["duration"], 7)
        self.assertEqual(second["width"], 640)
        self.assertEqual(second["thumbnail_url"], "https://pbs.twimg.com/thumb_direct.jpg")
        self.assertEqual(crawler._tw_count_media_items([result]), 3, "1 张照片 + 2 个去重后的视频")
        self.assertEqual(crawler._tw_count_media_tweets([result], "DemoArtist"), 1)

    def test_collect_legacy_extended_entities_nested_tweet_and_animated_mapping(self):
        result = {
            "tweet": {
                "extended_entities": {
                    "media": [
                        {
                            "type": "animated_gif",
                            "media_url_https": "https://pbs.twimg.com/tweet_video_thumb/g1.jpg",
                            "original_info": {"width": 480, "height": 270},
                            "video_info": {
                                "aspect_ratio": [16, 9],
                                "duration_millis": 3200,
                                "variants": [
                                    {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/tweet_video/g1.m3u8"},
                                    {"content_type": "video/mp4", "bitrate": 0, "url": "https://video.twimg.com/tweet_video/g1.mp4"},
                                ],
                            },
                        },
                        {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/still.jpg"},
                    ]
                },
                "media": {
                    "animated": [
                        {
                            "url": "https://video.twimg.com/tweet_video/anim.mp4",
                            "type": "animated_gif",
                            "duration": 2.2,
                            "width": 320,
                            "height": 240,
                            "thumbnail_url": "https://pbs.twimg.com/thumb_anim.jpg",
                        }
                    ]
                },
            },
            "media": {
                "videos": {
                    "main": {
                        "variants": [
                            {"content_type": "video/mp4", "bitrate": 1280000, "url": "https://video.twimg.com/v/main.mp4"}
                        ],
                        "width": 1280,
                        "height": 720,
                        "duration": 15,
                        "thumbnail_url": "https://pbs.twimg.com/thumb_main.jpg",
                    }
                }
            },
        }
        videos = crawler._tw_collect_video_descriptors(result)
        by_url = {item["url"]: item for item in videos}
        self.assertEqual(
            set(by_url),
            {
                "https://video.twimg.com/v/main.mp4",
                "https://video.twimg.com/tweet_video/anim.mp4",
                "https://video.twimg.com/tweet_video/g1.mp4",
            },
        )
        self.assertEqual(len(videos), 3)
        main = by_url["https://video.twimg.com/v/main.mp4"]
        self.assertEqual(main["bitrate"], 1280000)
        self.assertEqual(main["duration"], 15)
        anim = by_url["https://video.twimg.com/tweet_video/anim.mp4"]
        self.assertEqual(anim["duration"], 2)
        self.assertEqual(anim["width"], 320)
        self.assertEqual(anim["thumbnail_url"], "https://pbs.twimg.com/thumb_anim.jpg")
        gif = by_url["https://video.twimg.com/tweet_video/g1.mp4"]
        self.assertEqual(gif["duration"], 3)
        self.assertEqual(gif["bitrate"], 0)
        self.assertEqual(gif["width"], 480)
        self.assertEqual(gif["height"], 270)
        self.assertEqual(gif["thumbnail_url"], "https://pbs.twimg.com/tweet_video_thumb/g1.jpg")

    def test_count_media_tweets_and_items_includes_video_only_and_legacy_gif(self):
        photo_tweet = _tweet("1", "photo", media={"photos": [{"url": "https://pbs.twimg.com/media/a.jpg"}]})
        video_only = _tweet("2", "clip", media={"photos": [], "videos": [{"url": "https://video.twimg.com/v.mp4"}]})
        legacy_gif = _tweet(
            "3",
            "gif",
            extended_entities={
                "media": [
                    {
                        "type": "animated_gif",
                        "video_info": {
                            "variants": [
                                {"url": "https://video.twimg.com/g.mp4", "content_type": "video/mp4", "bitrate": 0}
                            ]
                        },
                    }
                ]
            },
        )
        mixed = _tweet(
            "6",
            "mixed",
            media={
                "photos": [{"url": "https://pbs.twimg.com/media/m.jpg"}],
                "videos": [{"url": "https://video.twimg.com/m.mp4"}],
            },
        )
        other = _tweet("4", "other", screen="SomeoneElse", media={"videos": [{"url": "https://video.twimg.com/o.mp4"}]})
        text_only = _tweet("5", "just words")
        results = [photo_tweet, video_only, legacy_gif, mixed, other, text_only]
        self.assertEqual(crawler._tw_count_media_tweets(results, "demoartist"), 4)
        self.assertEqual(crawler._tw_count_media_items(results), 1 + 1 + 1 + 2 + 1)
        self.assertEqual(crawler._tw_count_media_tweets([photo_tweet, text_only], "DemoArtist"), 1)

    def test_candidates_cover_video_only_mixed_and_legacy_animated_gif(self):
        base = self.base_url
        tweet1 = _tweet(
            "111",
            "Loop animation #test\nhttps://x.com/DemoArtist/status/111",
            media={
                "photos": [{"url": base + "/photo.png", "width": 800, "height": 600}],
                "videos": [
                    {
                        "variants": [
                            {"url": "https://video.twimg.com/l/111.m3u8", "content_type": "application/x-mpegURL", "bitrate": 999999},
                            {"url": base + "/vid.mp4", "content_type": "video/mp4", "bitrate": 2176000},
                            {"url": base + "/vid_low.mp4", "content_type": "video/mp4", "bitrate": 832000},
                        ],
                        "thumbnail_url": base + "/thumb1.jpg",
                        "width": 1280,
                        "height": 720,
                        "duration": 9.4,
                    }
                ],
            },
        )
        tweet2 = _tweet(
            "222",
            "Video only",
            media={
                "photos": [],
                "videos": [
                    {
                        "url": base + "/vid.webm",
                        "width": 640,
                        "height": 360,
                        "duration": 5,
                        "format": "video/webm",
                        "thumbnail_url": base + "/thumb2.jpg",
                    }
                ],
            },
        )
        tweet3 = _tweet(
            "333",
            "GIF loop",
            extended_entities={
                "media": [
                    {
                        "type": "animated_gif",
                        "media_url_https": base + "/thumb3.jpg",
                        "original_info": {"width": 480, "height": 270},
                        "video_info": {
                            "duration_millis": 2500,
                            "variants": [
                                {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/g/333.m3u8"},
                                {"content_type": "video/mp4", "bitrate": 832000, "url": base + "/vid3.mp4"},
                            ],
                        },
                    }
                ]
            },
        )
        tweet4 = _tweet("444", "text only, no media")
        tweet5 = _tweet("555", "wrong author video", screen="OtherGuy", media={"videos": [{"url": base + "/vid5.mp4"}]})
        tweet6 = _tweet("not-a-number", "bad id", media={"videos": [{"url": base + "/vid6.mp4"}]})
        tweet7 = _tweet(
            "777",
            "hls only",
            media={"videos": [{"variants": [{"url": "https://video.twimg.com/hls/only.m3u8", "content_type": "application/x-mpegURL"}]}]},
        )
        candidates, skipped = crawler._tw_results_to_candidates(
            [tweet1, tweet2, tweet3, tweet4, tweet5, tweet6, tweet7], "DemoArtist", False
        )
        self.assertEqual(skipped, 0)
        self.assertEqual(
            [c["key"] for c in candidates],
            ["twitter_demoartist_111_1", "twitter_demoartist_111_2", "twitter_demoartist_222_1", "twitter_demoartist_333_1"],
        )
        for candidate in candidates:
            self.assertEqual(candidate["source"], "twitter")
            self.assertIn("accept", {k.lower() for k in candidate["_download_headers"]})
            self.assertEqual(candidate["author"], "Demo")
            self.assertTrue(candidate["url"].startswith("https://x.com/"))

        photo_c = candidates[0]
        self.assertEqual(photo_c["original_url"], base + "/photo.png")
        self.assertEqual(photo_c["_image_url"], base + "/photo.png")
        self.assertNotIn("media_type", photo_c)
        self.assertNotIn("is_video", photo_c)
        self.assertEqual(photo_c["page_count"], 2)
        self.assertEqual(photo_c["title"], "Loop animation #test")
        self.assertEqual(photo_c["tweet_id"], "111")
        self.assertEqual(photo_c["media_index"], 1)

        video_c = candidates[1]
        self.assertEqual(video_c["media_type"], "video")
        self.assertIs(video_c["is_video"], True)
        self.assertEqual(video_c["original_url"], base + "/vid.mp4")
        self.assertEqual(video_c["_image_url"], base + "/vid.mp4")
        self.assertEqual(video_c["duration"], 9)
        self.assertEqual(video_c["bitrate"], 2176000)
        self.assertEqual(video_c["width"], 1280)
        self.assertEqual(video_c["page_count"], 2)
        self.assertEqual(video_c["tweet_id"], "111")
        self.assertEqual(video_c["media_index"], 2)
        self.assertEqual(candidates[2]["key"], "twitter_demoartist_222_1")
        self.assertEqual(candidates[2]["media_type"], "video")
        self.assertIs(candidates[2]["is_video"], True)
        self.assertEqual(candidates[2]["original_url"], base + "/vid.webm")
        self.assertEqual(candidates[2]["duration"], 5)
        self.assertEqual(candidates[2]["page_count"], 1)
        self.assertEqual(candidates[2]["media_index"], 1)
        self.assertNotIn("bitrate", candidates[2])

        gif_c = candidates[3]
        self.assertEqual(gif_c["key"], "twitter_demoartist_333_1")
        self.assertEqual(gif_c["media_type"], "video")
        self.assertIs(gif_c["is_video"], True)
        self.assertEqual(gif_c["original_url"], base + "/vid3.mp4")
        self.assertEqual(gif_c["duration"], 3)
        self.assertEqual(gif_c["bitrate"], 832000)
        self.assertEqual(gif_c["title"], "GIF loop")

    def test_safe_mode_filters_sensitive_videos_only_when_enabled(self):
        results = [
            _tweet("201", "normal loop #2girl", media={"videos": [{"url": self.base_url + "/vid.mp4"}]}),
            _tweet("202", "flagged", possibly_sensitive=True, media={"videos": [{"url": self.base_url + "/vid2.mp4"}]}),
            _tweet("203", "r18 loop #nsfw", media={"videos": [{"url": self.base_url + "/vid3.mp4"}]}),
        ]
        unsafe, skipped_unsafe = crawler._tw_results_to_candidates(results, "DemoArtist", False)
        self.assertEqual(skipped_unsafe, 0)
        self.assertEqual([c["key"] for c in unsafe], ["twitter_demoartist_201_1", "twitter_demoartist_202_1", "twitter_demoartist_203_1"])
        self.assertEqual([bool(c.get("is_video")) for c in unsafe], [True, True, True])
        self.assertEqual(unsafe[1]["rating"], "sensitive")
        sensitive, skipped_sensitive = crawler._tw_results_to_candidates(results, "DemoArtist", True)
        self.assertEqual(skipped_sensitive, 2)
        self.assertEqual([c["key"] for c in sensitive], ["twitter_demoartist_201_1"])


# ---------------------------------------------------------------------------
# 3. 下载 / 转码 / 复用 / 失败清理 / 清理未引用媒体
# ---------------------------------------------------------------------------


class VideoDownloadPipelineTests(_MediaCase):
    def test_mp4_download_converts_to_webm_and_public_work(self):
        self._need_mp4()
        before_mp4 = len(self._reqs("/vid.mp4"))
        candidate = self._cand(
            "twitter_demoartist_111_1",
            "/vid.mp4",
            work_id="111_1",
            source="twitter",
            title="loop",
            original_url=self.base_url + "/vid.mp4",
            media_type="video",
            is_video=True,
        )
        filename, error = crawler._download_candidate(self.client, candidate, self.dest)
        self.assertIsNone(error)
        self.assertEqual(filename, "twitter_demoartist_111_1.webm")
        target = self.dest / filename
        self.assertTrue(crawler._webm_file_ok(target))
        self.assertEqual(target.read_bytes()[:4], b"\x1a\x45\xdf\xa3")
        self.assertEqual([p.name for p in self.dest.iterdir()], [filename], "不应残留 mp4 / .dl-* / .conv-*")
        reqs = self._reqs("/vid.mp4")[before_mp4:]
        self.assertEqual(len(reqs), 1)
        headers = {k.lower(): v for k, v in reqs[0]["headers"].items()}
        self.assertIn("video/", headers.get("accept", ""))
        self.assertEqual(headers.get("referer"), "https://x.com/")
        work = crawler._public_work(candidate, "images/crawler/artist/" + filename)
        self.assertEqual(work["image"], "images/crawler/artist/" + filename)
        self.assertEqual(work["thumb"], work["image"])
        self.assertEqual(work["media_type"], "video")
        self.assertIs(work["is_video"], True)
        self.assertEqual(work["original_url"], self.base_url + "/vid.mp4")
        self.assertEqual(work["tweet" if "tweet" in work else "title"], "loop")
        self.assertFalse(any(key.startswith("_") for key in work))

    def test_direct_webm_download_reuses_existing_and_repairs_corrupt_cache(self):
        self._need_webm()
        before_webm = len(self._reqs("/vid.webm"))
        candidate = self._cand(
            "direct_video",
            "/vid.webm",
            media_type="video",
            is_video=True,
            original_url=self.base_url + "/vid.webm",
        )
        with mock.patch.object(crawler, "_find_ffmpeg", side_effect=AssertionError("webm 直下不应调用 ffmpeg")):
            filename, error = crawler._download_candidate(self.client, candidate, self.dest)
        self.assertIsNone(error)
        self.assertEqual(filename, "direct_video.webm")
        target = self.dest / filename
        self.assertEqual(target.read_bytes(), FIX["webm"])
        self.assertEqual(len(self._reqs("/vid.webm")) - before_webm, 1)
        # 第二次：有效文件直接复用，不再发请求
        filename2, error2 = crawler._download_candidate(self.client, candidate, self.dest)
        self.assertIsNone(error2)
        self.assertEqual(filename2, filename)
        self.assertEqual(len(self._reqs("/vid.webm")) - before_webm, 1)
        # 缓存变成 HTML 后必须重新下载并恢复
        target.write_bytes(FIX["bad_html"])
        filename3, error3 = crawler._download_candidate(self.client, candidate, self.dest)
        self.assertIsNone(error3)
        self.assertEqual(filename3, filename)
        self.assertEqual(target.read_bytes(), FIX["webm"])
        self.assertEqual(len(self._reqs("/vid.webm")) - before_webm, 2)
        self.assertEqual([p.name for p in self.dest.iterdir()], [filename])

    def test_gif_marked_video_is_converted_but_plain_gif_stays_image_candidate(self):
        self._need_gif()
        plain = self._cand("plain_gif", "/anim.gif")
        self.assertFalse(crawler._is_video_candidate(plain))
        video_gif = self._cand(
            "gif_animation",
            "/anim.gif",
            media_type="video",
            is_video=True,
            original_url=self.base_url + "/anim.gif",
        )
        filename, error = crawler._download_candidate(self.client, video_gif, self.dest)
        self.assertIsNone(error)
        self.assertEqual(filename, "gif_animation.webm")
        target = self.dest / filename
        self.assertTrue(crawler._webm_file_ok(target))
        self.assertEqual(target.read_bytes()[:4], b"\x1a\x45\xdf\xa3")
        self.assertEqual([p.name for p in self.dest.iterdir()], [filename])

    def test_retryable_500_then_success(self):
        self._need_mp4()
        FIX["flaky_n"] = 0
        before = len(self._reqs("/flaky.mp4"))
        candidate = self._cand("flaky", "/flaky.mp4", media_type="video", is_video=True)
        with mock.patch.object(crawler.time, "sleep", return_value=None):
            filename, error = crawler._download_candidate(self.client, candidate, self.dest)
        self.assertIsNone(error)
        self.assertEqual(filename, "flaky.webm")
        self.assertTrue(crawler._webm_file_ok(self.dest / filename))
        self.assertEqual(len(self._reqs("/flaky.mp4")) - before, 2)

    def test_html_disguised_as_video_is_rejected_after_retries_without_files(self):
        self._need_mp4()
        with mock.patch.object(crawler.time, "sleep", return_value=None):
            for path, expected_fragment in (
                ("/bad-type.mp4", "不是视频"),
                ("/bad-body.mp4", "不是有效视频"),
            ):
                with self.subTest(path=path):
                    before = len(self._reqs(path))
                    filename, error = self._download("bad_html", path, media_type="video", is_video=True)
                    self.assertIsNone(filename)
                    self.assertIsNotNone(error)
                    self.assertIn(expected_fragment, error)
                    self.assertEqual(len(self._reqs(path)) - before, 3, "可重试错误应尝试 3 次")
                    self.assertEqual(list(self.dest.iterdir()), [], "失败不能留下目标或临时文件")

    def test_tiny_404_missing_ffmpeg_and_hls_errors(self):
        filename, error = self._download("tiny", "/tiny.mp4", media_type="video", is_video=True)
        self.assertIsNone(filename)
        self.assertIn("过小", error or "")
        self.assertEqual(len(self._reqs("/tiny.mp4")), 1)

        filename, error = self._download("missing", "/notfound.mp4", media_type="video", is_video=True)
        self.assertIsNone(filename)
        self.assertIn("404", error or "")
        self.assertEqual(len(self._reqs("/notfound.mp4")), 1)

        self._need_mp4()
        with mock.patch.object(crawler, "_find_ffmpeg", return_value=None):
            filename, error = self._download("no-ffmpeg", "/vid.mp4", media_type="video", is_video=True)
        self.assertIsNone(filename)
        self.assertIn("ffmpeg", (error or "").lower())
        self.assertEqual(list(self.dest.iterdir()), [])

        before_total = len(FIX["requests"])
        filename, error = self._download("hls", self.base_url + "/stream/master.m3u8", media_type="video", is_video=True)
        self.assertIsNone(filename)
        self.assertIn("m3u8", (error or "").lower())
        self.assertEqual(len(FIX["requests"]), before_total, "m3u8/HLS 不应发起下载请求")

    def test_cleanup_unreferenced_images_keeps_video_files_in_both_fields(self):
        media_root = self.work / "media"
        artist_dir = media_root / "crawler" / "artist"
        artist_dir.mkdir(parents=True)
        names = [
            "keep.webm", "keep_thumb.webm", "pic.png",
            "old.jpg", "old.gif", "old.mp4", "old.webm",
            ".dl-abc.part", ".conv-xyz.webm", "note.tmp", "readme.txt",
        ]
        for name in names:
            (artist_dir / name).write_bytes(b"x")
        works = [
            {"image": "images/crawler/artist/keep.webm", "thumb": "images/crawler/artist/keep.webm"},
            {"image": "images/crawler/artist/pic.png", "thumb": "images/crawler/artist/pic.png"},
            {"image": "images/crawler/artist/other.png", "thumb": "images/crawler/artist/keep_thumb.webm"},
        ]
        errors = crawler._cleanup_unreferenced_images(media_root, "artist", works)
        self.assertEqual(errors, [])
        remaining = {p.name for p in artist_dir.iterdir()}
        self.assertEqual(remaining, {"keep.webm", "keep_thumb.webm", "pic.png", "readme.txt"})

    def test_plain_gif_download_still_goes_through_image_path(self):
        # 非视频候选的 .gif 不应被 ffmpeg 转码；走图片分支并保存为 .gif。
        self._need_gif()
        filename, error = self._download("plain_gif_work", "/large.gif")
        self.assertIsNone(error)
        self.assertEqual(filename, "plain_gif_work.gif")
        self.assertEqual((self.dest / filename).read_bytes(), FIX["gif"] + b"\x00" * 3000)
        self.assertFalse((self.dest / "plain_gif_work.webm").exists())


# ---------------------------------------------------------------------------
# 4. Gelbooru 列表 / 详情 / Grabber / legacy HTML
# ---------------------------------------------------------------------------


_GEL_LIST_HTML = """
<div id="content">
  <article class="thumbnail-preview">
    <a id="p5001" href="index.php?page=post&amp;s=view&amp;id=5001">
      <img src="https://img.gelbooru.com/thumbnails/50/01/thumbnail_5001.jpg" class="general" title="1girl solo rating:general score:7" alt="1girl solo">
    </a>
  </article>
  <article class="thumbnail-preview">
    <a id="p5002" href="index.php?page=post&amp;s=view&amp;id=5002">
      <img src="https://img.gelbooru.com/thumbnails/50/02/thumbnail_5002.jpg" class="webm" title="animated loop rating:general score:3" alt="animated loop">
    </a>
  </article>
  <article class="thumbnail-preview">
    <a id="p5003" href="index.php?page=post&amp;s=view&amp;id=5003">
      <img src="https://img.gelbooru.com/thumbnails/50/03/thumbnail_5003.jpg" class="general" title="nsfw explicit rating:explicit score:1" alt="nsfw explicit">
    </a>
  </article>
  <article class="thumbnail-preview">
    <a id="p5004" href="index.php?page=post&amp;s=view&amp;id=5004">
      <img src="https://img.gelbooru.com/thumbnails/50/04/thumbnail_5004.jpg" class="video" title="clip rating:general score:2" alt="clip">
    </a>
  </article>
  <article class="thumbnail-preview">
    <a id="p5001" href="index.php?page=post&amp;s=view&amp;id=5001">
      <img src="https://img.gelbooru.com/thumbnails/50/01/thumbnail_5001.jpg" class="general" title="duplicate rating:general" alt="duplicate">
    </a>
  </article>
</div>
"""

_GEL_VIEW_VIDEO = """
<html><head>
<meta name="rating" content="general">
<meta property="og:image" content="https://img.gelbooru.com/images/50/02/poster.jpg">
</head><body>
<div id="image">
  <video data-width="1280" data-height="720" poster="https://img.gelbooru.com/images/50/02/poster.jpg" controls>
    <source src="https://img.gelbooru.com/images/50/02/video.mp4" type="video/mp4">
    <source src="https://img.gelbooru.com/images/50/02/video.webm" type="video/webm">
  </video>
</div>
<ul id="tag-sidebar">
  <li class="tag-type-general"><a href="?tags=1girl">1girl</a><a href="?tags=animated">animated</a></li>
  <li class="tag-type-metadata"><a href="?tags=sound">sound</a></li>
</ul>
<div id="content"><li>Posted: 2026-12-19 08:00</li></div>
</body></html>
"""

_GEL_VIEW_IMAGE = """
<html><head>
<meta name="rating" content="questionable">
<meta property="og:image" content="https://img.gelbooru.com/images/50/01/preview.jpg">
</head><body>
<div id="image">
  <img id="image" src="https://img.gelbooru.com/images/50/01/original_5001.jpg" width="800" height="600" alt="1girl">
</div>
<ul id="tag-sidebar">
  <li class="tag-type-general"><a href="?tags=1girl">1girl</a></li>
</ul>
<div id="content"><li>Posted: 2026-12-19 07:30</li></div>
</body></html>
"""

_GEL_VIEW_POSTER_ONLY = """
<html><head><meta name="rating" content="general"></head><body>
<div id="image">
  <video data-width="640" data-height="360" poster="https://img.gelbooru.com/images/50/02/poster.jpg">
  </video>
  <img id="image" src="https://img.gelbooru.com/images/50/02/poster.jpg">
</div>
<ul id="tag-sidebar"><li class="tag-type-general"><a>1girl</a></li></ul>
<div id="content"><li>Posted: 2026-12-19 07:45</li></div>
</body></html>
"""


class GelbooruMediaTests(_MediaCase):
    def test_parse_list_detects_video_classes_and_dedups(self):
        items = crawler._gel_parse_list(_GEL_LIST_HTML)
        self.assertEqual([item["id"] for item in items], ["5001", "5002", "5003", "5004"])
        self.assertEqual([item["is_video"] for item in items], [False, True, False, True])
        self.assertEqual(items[0]["thumbnail_url"], "https://img.gelbooru.com/thumbnails/50/01/thumbnail_5001.jpg")
        self.assertEqual(items[0]["raw_title"], "1girl solo rating:general score:7")
        self.assertEqual(items[0]["alt"], "1girl solo")
        self.assertEqual(items[1]["raw_title"], "animated loop rating:general score:3")

    def test_title_rating_helpers(self):
        rating_token, tags, score = crawler._gel_parse_title("1girl solo animated rating:general score:7")
        self.assertEqual(rating_token, "general")
        self.assertEqual(tags, ["1girl", "solo", "animated"])
        self.assertEqual(score, 7)
        self.assertEqual(crawler._gel_rating_enum("general"), "safe")
        self.assertEqual(crawler._gel_rating_enum("safe"), "safe")
        self.assertEqual(crawler._gel_rating_enum("explicit"), "explicit")
        self.assertEqual(crawler._gel_rating_enum("questionable"), "questionable")
        self.assertEqual(crawler._gel_rating_enum("nonsense"), "unknown")

    def test_parse_view_prefers_webm_and_extracts_metadata(self):
        info = crawler._parse_gel_view(_GEL_VIEW_VIDEO)
        self.assertTrue(info["is_video"])
        self.assertEqual(info["video_url"], "https://img.gelbooru.com/images/50/02/video.webm")
        self.assertEqual(info["image_url"], "https://img.gelbooru.com/images/50/02/video.webm")
        self.assertEqual(info["rating_token"], "general")
        self.assertEqual(info["width"], 1280)
        self.assertEqual(info["height"], 720)
        self.assertEqual(info["posted"], "2026-12-19 08:00:00")
        self.assertIn("1girl", info["tags"])
        self.assertIn("animated", info["tags"])
        self.assertIn("sound", info["tags"])

    def test_parse_view_image_only_and_poster_only(self):
        image_info = crawler._parse_gel_view(_GEL_VIEW_IMAGE)
        self.assertFalse(image_info["is_video"])
        self.assertEqual(image_info["image_url"], "https://img.gelbooru.com/images/50/01/original_5001.jpg")
        self.assertEqual(image_info["video_url"], "")
        self.assertEqual(image_info["rating_token"], "questionable")
        self.assertEqual((image_info["width"], image_info["height"]), (800, 600))
        self.assertEqual(image_info["posted"], "2026-12-19 07:30:00")
        self.assertEqual(image_info["tags"], ["1girl"])

        poster_info = crawler._parse_gel_view(_GEL_VIEW_POSTER_ONLY)
        self.assertFalse(poster_info["is_video"], "只有 poster 的 <video> 不是可下载视频")
        self.assertEqual(poster_info["video_url"], "")
        self.assertIn(".jpg", poster_info["image_url"])

    def test_grabber_entry_media_flags_and_fallbacks(self):
        media, is_video = crawler._grabber_entry_media(
            {"url_original": "https://img.gelbooru.com/images/1/original.jpg", "url_file": "https://img.gelbooru.com/images/1/file.jpg", "isVideo": False}
        )
        self.assertEqual(media, "https://img.gelbooru.com/images/1/original.jpg")
        self.assertFalse(is_video)
        media, is_video = crawler._grabber_entry_media(
            {"url_original": "https://img.gelbooru.com/images/1/clip.webm", "url_file": "https://img.gelbooru.com/images/1/file.jpg"}
        )
        self.assertEqual(media, "https://img.gelbooru.com/images/1/clip.webm")
        self.assertTrue(is_video)
        for flag in (True, 1, "true", "yes", "on"):
            media, is_video = crawler._grabber_entry_media(
                {
                    "isVideo": flag,
                    "url_original": "https://img.gelbooru.com/images/1/clip.mp4",
                    "url_file": "https://img.gelbooru.com/images/1/clip.webm",
                    "url_sample": "https://img.gelbooru.com/images/1/sample.jpg",
                }
            )
            self.assertEqual(media, "https://img.gelbooru.com/images/1/clip.mp4", "flag=%r" % (flag,))
            self.assertTrue(is_video)
            media, is_video = crawler._grabber_entry_media(
                {
                    "isVideo": flag,
                    "url_original": "https://img.gelbooru.com/images/1/original.jpg",
                    "url_file": "https://img.gelbooru.com/images/1/clip.webm",
                }
            )
            self.assertEqual(media, "https://img.gelbooru.com/images/1/clip.webm", "flag=%r fallback" % (flag,))
            self.assertTrue(is_video)
            media, is_video = crawler._grabber_entry_media(
                {"is_video": flag, "url_original": "https://img.gelbooru.com/images/1/clip.mp4"}
            )
            self.assertEqual(media, "https://img.gelbooru.com/images/1/clip.mp4")
            self.assertTrue(is_video)
        # 标为视频但所有字段都只是图片：必须失败（返回空 URL），不能回退封面图
        media, is_video = crawler._grabber_entry_media(
            {"isVideo": True, "url_original": "https://img.gelbooru.com/images/1/original.jpg", "url_file": "https://img.gelbooru.com/images/1/file.png"}
        )
        self.assertEqual(media, "")
        self.assertTrue(is_video)
        media, is_video = crawler._grabber_entry_media(
            {"isVideo": False, "url_original": "https://img.gelbooru.com/images/1/original.jpg", "url_file": "https://img.gelbooru.com/images/1/file.jpg"}
        )
        self.assertEqual(media, "https://img.gelbooru.com/images/1/original.jpg")
        self.assertFalse(is_video)
        media, is_video = crawler._grabber_entry_media({"isVideo": True})
        self.assertEqual(media, "")
        self.assertTrue(is_video)

    def _grabber_entries(self):
        base = self.base_url
        return [
            {
                "id": 7001, "isVideo": True, "isGallery": False,
                "url_original": base + "/gel/v1.mp4", "url_file": base + "/gel/v1.mp4",
                "url_page": base + "/index.php?page=post&s=view&id=7001",
                "rating": "general", "tags": ["animated", "loop"], "width": 1280, "height": 720, "score": 8,
            },
            {
                "id": 7002, "isVideo": False, "isGallery": False,
                "url_original": base + "/gel/img1.png", "url_file": base + "/gel/img1.png",
                "url_page": base + "/index.php?page=post&s=view&id=7002",
                "rating": "general", "tags": ["1girl", "solo"], "width": 800, "height": 600, "score": 4,
            },
            {
                "id": 7003, "isVideo": False, "isGallery": True,
                "url_original": base + "/gel/img1.png", "url_file": base + "/gel/img1.png",
                "url_page": base + "/index.php?page=post&s=view&id=7003",
                "rating": "general", "tags": ["1girl"],
            },
            {
                "id": 7004, "isVideo": True, "isGallery": False,
                "url_original": base + "/gel/v2.webm", "url_file": base + "/gel/v2.webm",
                "url_page": base + "/index.php?page=post&s=view&id=7004",
                "rating": "explicit", "tags": ["nsfw", "animated"], "width": 1920, "height": 1080, "score": 1,
            },
        ]

    def test_grabber_crawl_video_and_image_with_safe_mode_and_cleanup(self):
        self._need_mp4()
        self._need_webm()
        calls: list[dict] = []

        def fake_search(query, limit, proxy):
            calls.append({"query": query, "limit": limit, "proxy": proxy})
            return self._grabber_entries()

        with mock.patch.object(crawler, "_HttpClient", return_value=self.client):
            with mock.patch.object(crawler, "_grabber_search_gelbooru", side_effect=fake_search):
                result = crawler.crawl_artist(
                    "gel-artist", {"gelbooru": ["1girl"]}, safe_mode=False,
                    data_dir=self.data_dir, media_dir=self.media_dir, max_works=6, only_platform="gelbooru",
                )
        works = result.get("works") or []
        keys = {item["key"]: item for item in works}
        self.assertEqual(set(keys), {"gelbooru_7001", "gelbooru_7002", "gelbooru_7004"})
        self.assertFalse(result.get("errors"))
        video = keys["gelbooru_7001"]
        self.assertEqual(video.get("media_type"), "video")
        self.assertIs(video.get("is_video"), True)
        self.assertTrue(video["image"].endswith(".webm"))
        self.assertTrue(video["original_url"].endswith("/gel/v1.mp4"))
        video_path = self._media_file(video["image"])
        self.assertTrue(crawler._webm_file_ok(video_path))
        image = keys["gelbooru_7002"]
        self.assertNotIn("media_type", image)
        self.assertFalse(image.get("is_video"))
        self.assertTrue(image["image"].endswith(".png"))
        self.assertTrue(self._media_file(image["image"]).is_file())
        webm = keys["gelbooru_7004"]
        self.assertEqual(webm.get("media_type"), "video")
        self.assertEqual(self._media_file(webm["image"]).read_bytes(), FIX["webm"])
        self.assertEqual(webm.get("rating"), "explicit")
        works_path = self.data_dir / "crawler" / "works" / "gel-artist.json"
        self.assertTrue(works_path.is_file())
        payload = json.loads(works_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["sources"]["gelbooru"]["count"], 3)
        self.assertEqual(payload["works"][0]["key"], "gelbooru_7001")
        self.assertEqual(calls[0]["query"], "1girl")
        req_paths = {item["path"] for item in FIX["requests"]}
        self.assertIn("/gel/v1.mp4", req_paths)
        self.assertIn("/gel/v2.webm", req_paths)
        self.assertIn("/gel/img1.png", req_paths)

        calls.clear()
        with mock.patch.object(crawler, "_HttpClient", return_value=self.client):
            with mock.patch.object(crawler, "_grabber_search_gelbooru", side_effect=fake_search):
                safe_result = crawler.crawl_artist(
                    "gel-artist", {"gelbooru": ["1girl"]}, safe_mode=True,
                    data_dir=self.data_dir, media_dir=self.media_dir, max_works=6, only_platform="gelbooru",
                )
        safe_keys = {item["key"] for item in safe_result.get("works") or []}
        self.assertEqual(safe_keys, {"gelbooru_7001", "gelbooru_7002"})
        self.assertEqual(calls[0]["query"], "1girl rating:general")
        self.assertFalse(safe_result.get("errors"))
        remaining = {p.name for p in (self.media_dir / "crawler" / "gel-artist").iterdir()}
        self.assertNotIn(Path(webm["image"]).name, remaining)
        self.assertIn(Path(video["image"]).name, remaining)
        self.assertIn(Path(image["image"]).name, remaining)
        payload2 = json.loads(works_path.read_text(encoding="utf-8"))
        self.assertEqual(payload2["sources"]["gelbooru"]["count"], 2)
        self.assertTrue(payload2.get("safe_mode"))

    def test_legacy_crawl_video_and_poster_only_failure(self):
        self._need_mp4()
        self._need_webm()
        base = self.base_url
        views = {
            "5001": {
                "image_url": base + "/gel/a.png", "video_url": "", "is_video": False,
                "rating_token": "general", "tags": ["1girl", "solo"], "posted": "2026-12-19 07:30",
                "width": 800, "height": 600,
            },
            "5002": {
                "image_url": base + "/gel/v.webm", "video_url": base + "/gel/v.webm", "is_video": True,
                "rating_token": "general", "tags": ["animated", "loop"], "posted": "2026-12-19 08:00",
                "width": 1280, "height": 720,
            },
        }
        list_html = _GEL_LIST_HTML
        with mock.patch.object(crawler, "_gel_fetch_list_page", return_value=list_html) as fetch_mock:
            with mock.patch.object(crawler, "_gel_view", side_effect=lambda client, post_id: views[post_id]):
                works, errors, _note, partial = crawler._crawl_gelbooru_legacy_html_source(
                    self.client, ["1girl"], "legacy-artist", self.media_dir, False, 2, crawler._Reporter(None)
                )
        self.assertEqual(errors, [])
        self.assertFalse(partial)
        self.assertEqual([item["key"] for item in works], ["gelbooru_5001", "gelbooru_5002"])
        image_work, video_work = works
        self.assertNotIn("media_type", image_work)
        self.assertFalse(image_work.get("is_video"))
        self.assertTrue(image_work["image"].endswith(".png"))
        self.assertTrue(self._media_file(image_work["image"]).is_file())
        self.assertEqual(video_work.get("media_type"), "video")
        self.assertIs(video_work.get("is_video"), True)
        self.assertTrue(video_work["image"].endswith(".webm"))
        self.assertEqual(self._media_file(video_work["image"]).read_bytes(), FIX["webm"])
        self.assertTrue(fetch_mock.called)
        # 列表 5003/5004 在 limit=2 之外，不应读取详情或下载。
        self.assertEqual({r["path"] for r in self._reqs("/gel/v.webm")}, {"/gel/v.webm"})
        v_req = self._reqs("/gel/v.webm")
        self.assertEqual(len(v_req), 1)
        self.assertEqual(v_req[0]["headers"].get("referer"), "https://gelbooru.com/")

    def test_legacy_poster_only_video_fails_without_downloading_cover(self):
        base = self.base_url
        poster_views = {
            "5002": {
                "image_url": base + "/gel/a.png", "video_url": "", "is_video": False,
                "rating_token": "general", "tags": ["animated"], "posted": "2026-12-19 08:00",
                "width": 640, "height": 360,
            },
        }
        single_html = _GEL_LIST_HTML.split('<article class="thumbnail-preview">')[2]
        single_html = '<article class="thumbnail-preview">' + single_html.split("</article>")[0] + "</article>"
        before_images = len(self._reqs("/gel/a.png"))
        with mock.patch.object(crawler, "_gel_fetch_list_page", return_value=single_html):
            with mock.patch.object(crawler, "_gel_view", side_effect=lambda client, post_id: poster_views[post_id]):
                works, errors, _note, partial = crawler._crawl_gelbooru_legacy_html_source(
                    self.client, ["1girl"], "legacy-poster", self.media_dir, False, 5, crawler._Reporter(None)
                )
        self.assertEqual(works, [])
        self.assertTrue(partial)
        self.assertTrue(any("视频" in err or "封面" in err for err in errors), errors)
        self.assertEqual(len(self._reqs("/gel/a.png")), before_images, "poster-only 视频不能把封面图当作品下载")


# ---------------------------------------------------------------------------
# 5. 端到端 crawl_artist（Twitter 媒体时间线 → webm/图片写入 works，清理旧文件）
# ---------------------------------------------------------------------------


class EndToEndCrawlTests(_MediaCase):
    def test_twitter_crawl_saves_video_webm_photo_and_cleans_old_media(self):
        self._need_mp4()
        self._need_webm()
        base = self.base_url
        tweet1 = _tweet(
            "9001",
            "Mixed media #test",
            media={
                "photos": [{"url": base + "/photo.png", "width": 1280, "height": 720}],
                "videos": [
                    {
                        "variants": [
                            {"url": "https://video.twimg.com/x.m3u8", "content_type": "application/x-mpegURL", "bitrate": 9999999},
                            {"url": base + "/vid.mp4", "content_type": "video/mp4", "bitrate": 2176000},
                        ],
                        "width": 1280,
                        "height": 720,
                        "duration": 9,
                        "thumbnail_url": base + "/thumb.jpg",
                    }
                ],
            },
        )
        tweet2 = _tweet(
            "9002",
            "Direct webm loop",
            media={
                "photos": [],
                "videos": [
                    {"url": base + "/vid.webm", "width": 640, "height": 360, "duration": 4, "format": "video/webm"}
                ],
            },
        )
        # 预置过期媒体，成功抓取后应被清理；非媒体文件保留。
        old_dir = self.media_dir / "crawler" / "tw-artist"
        old_dir.mkdir(parents=True, exist_ok=True)
        for name in ("old.jpg", "old.mp4", "old.webm"):
            (old_dir / name).write_bytes(b"stale")
        (old_dir / "keep.txt").write_text("keep", encoding="utf-8")
        before_requests = len(FIX["requests"])
        with mock.patch.object(crawler, "_HttpClient", return_value=self.client):
            with mock.patch.object(
                crawler, "_tw_profile",
                return_value=({"screen_name": "DemoArtist", "media_count": 2, "statuses": 10, "protected": False}, None, []),
            ):
                with mock.patch.object(
                    crawler, "_tw_try_chain",
                    side_effect=lambda client, handle, endpoint, count, specs: (True, [tweet1, tweet2], 2, [], None),
                ) as chain:
                    result = crawler.crawl_artist(
                        "tw-artist", {"twitter": ["DemoArtist"]}, safe_mode=False,
                        data_dir=self.data_dir, media_dir=self.media_dir, max_works=10, only_platform="twitter",
                    )
        self.assertEqual(chain.call_count, 1, "媒体推文数等于 media_count，不应再请求 /media")
        self.assertFalse(result.get("errors"))
        works = result.get("works") or []
        keys = {item["key"]: item for item in works}
        self.assertEqual(
            set(keys),
            {"twitter_demoartist_9001_1", "twitter_demoartist_9001_2", "twitter_demoartist_9002_1"},
        )
        photo = keys["twitter_demoartist_9001_1"]
        self.assertNotIn("media_type", photo)
        self.assertNotIn("is_video", photo)
        self.assertTrue(photo["image"].endswith(".png"))
        photo_path = self._media_file(photo["image"])
        self.assertTrue(photo_path.is_file())
        self.assertEqual(photo_path.read_bytes(), FIX["png"])
        self.assertEqual(photo["image"], photo["thumb"])

        mp4_video = keys["twitter_demoartist_9001_2"]
        self.assertEqual(mp4_video.get("media_type"), "video")
        self.assertIs(mp4_video.get("is_video"), True)
        self.assertTrue(mp4_video["image"].endswith(".webm"))
        self.assertEqual(mp4_video["original_url"], base + "/vid.mp4")
        mp4_path = self._media_file(mp4_video["image"])
        self.assertTrue(crawler._webm_file_ok(mp4_path))
        self.assertEqual(mp4_path.read_bytes()[:4], b"\x1a\x45\xdf\xa3")
        self.assertEqual(mp4_video["image"], mp4_video["thumb"])
        self.assertEqual(mp4_video["bitrate"], 2176000)

        webm_video = keys["twitter_demoartist_9002_1"]
        self.assertEqual(webm_video.get("media_type"), "video")
        self.assertTrue(webm_video["image"].endswith(".webm"))
        self.assertEqual(self._media_file(webm_video["image"]).read_bytes(), FIX["webm"])

        payload = json.loads((self.data_dir / "crawler" / "works" / "tw-artist.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["sources"]["twitter"]["count"], 3)
        self.assertFalse(payload.get("errors"))
        self.assertEqual([item["key"] for item in payload["works"]], list(keys))
        remaining = {p.name for p in old_dir.iterdir()}
        self.assertEqual(
            remaining,
            {Path(photo["image"]).name, Path(mp4_video["image"]).name, Path(webm_video["image"]).name, "keep.txt"},
        )
        new_reqs = FIX["requests"][before_requests:]
        self.assertIn("/vid.mp4", {r["path"] for r in new_reqs})
        self.assertIn("/photo.png", {r["path"] for r in new_reqs})
        mp4_req = [r for r in new_reqs if r["path"] == "/vid.mp4"][0]
        self.assertIn("video/", mp4_req["headers"].get("accept", ""))
        self.assertEqual(mp4_req["headers"].get("referer"), "https://x.com/")
        photo_req = [r for r in new_reqs if r["path"] == "/photo.png"][0]
        self.assertIn("image/", photo_req["headers"].get("accept", ""))
        self.assertEqual(photo_req["headers"].get("referer"), "https://x.com/")
        self.assertNotIn("old.webm", remaining)


if __name__ == "__main__":
    unittest.main(verbosity=2)
