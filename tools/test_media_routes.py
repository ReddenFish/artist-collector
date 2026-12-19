#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隔离验收：/api/eagle/repair-images、/media Range/206、.webm 静态服务。

只读真实 data；所有写操作发生在系统临时目录。主服务使用独立端口 8806（可用环境变量
MEDIA_ROUTES_TEST_PORT 覆盖），settings 全部关闭后台同步/调度；并用两个注入
meta-path stub 的隔离服务分别验证“模块不可用 → 503”和“修复异常/参数转发/并发不交错”。

运行：python -X utf8 tools/test_media_routes.py
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "app" / "server.py"
REAL_DATA = ROOT / "data"
PORT = int(os.environ.get("MEDIA_ROUTES_TEST_PORT", "8806"))
_NO_BODY = object()


# ---------------------------------------------------------------------------
# 小型测试工具
# ---------------------------------------------------------------------------
class Checks:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.failures = []

    def start(self, title):
        print("\n=== " + title + " ===", flush=True)

    def ok(self, cond, label, detail=None):
        cond = bool(cond)
        if cond:
            self.passed += 1
            line = "PASS " + label
            if detail is not None and detail != "":
                line += " [" + str(detail) + "]"
            print(line, flush=True)
        else:
            self.failed += 1
            msg = label + (" :: " + str(detail) if detail is not None else "")
            self.failures.append(msg)
            print("FAIL " + msg, flush=True)
        return cond

    def eq(self, got, want, label):
        if got == want:
            return self.ok(True, label)
        return self.ok(False, label, "got=%r want=%r" % (got, want))


CHECKS = Checks()


def png_bytes(w=64, h=64):
    """合法 RGB PNG（zlib 存储）；32x32 约 3KB，64x64 约 12KB。"""
    rows = []
    for y in range(h):
        rows.append(b"\x00" + b"".join(bytes(((30 + x) % 256, (80 + y) % 256, 160)) for x in range(w)))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 0))
        + chunk(b"IEND", b"")
    )


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def real_data_snapshot():
    """真实 curated/imported/关键 JSON 内容哈希 + 真实 images 元数据摘要。"""
    out = {}
    for sub in ("curated", "imported"):
        base = REAL_DATA / sub
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(ROOT).as_posix()
                    out[rel] = sha256_file(p)
    for rel in ("data/categories.json", "data/folders.json", "data/folders.json.bak", "data/settings.json", "data/classify_state.json"):
        p = ROOT / rel
        out[rel] = sha256_file(p) if p.is_file() else None
    entries = []
    images = REAL_DATA / "images"
    if images.is_dir():
        for p in sorted(images.rglob("*")):
            if p.is_file():
                try:
                    st = p.stat()
                except OSError:
                    continue
                entries.append("%s\t%d\t%d" % (p.relative_to(REAL_DATA).as_posix(), st.st_size, st.st_mtime_ns))
    out["<real-images-metadata>"] = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
    return out


def hash_diff(before, after):
    return [key for key in sorted(set(before) | set(after)) if before.get(key) != after.get(key)]


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def http_request(port, method, path, body=_NO_BODY, raw_body=_NO_BODY, headers=None, timeout=30.0):
    """返回 (status, parsed_json_or_None, lower_headers_dict, raw_bytes)。"""
    hdrs = dict(headers or {})
    data = None
    if raw_body is not _NO_BODY:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        if data is None:
            data = b""
    elif body is not _NO_BODY:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    hdrs.setdefault("Accept", "application/json")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        out_headers = {}
        for key, value in resp.getheaders():
            out_headers[key.lower()] = value
        parsed = None
        if raw:
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = None
        return resp.status, parsed, out_headers, raw
    finally:
        conn.close()


def api(method, path, body=_NO_BODY, raw_body=_NO_BODY, headers=None, port=None, timeout=30.0):
    return http_request(port if port is not None else PORT, method, path, body=body, raw_body=raw_body, headers=headers, timeout=timeout)


class ServerHandle:
    """启动隔离 server 子进程；支持注入 media_repair 测试 stub。"""

    def __init__(self, port, data_dir, log_path, extra_args=None, stub_file=None, stub_dir=None, stub_log=None, stub_overlap=None):
        self.port = int(port)
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.extra_args = list(extra_args or [])
        self.stub_file = Path(stub_file) if stub_file else None
        self.stub_dir = Path(stub_dir) if stub_dir else None
        self.stub_log = Path(stub_log) if stub_log else None
        self.stub_overlap = Path(stub_overlap) if stub_overlap else None
        self.proc = None

    def log_text(self):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def start(self, timeout=35.0):
        if not port_is_free(self.port):
            raise RuntimeError("测试端口 %d 已被占用，拒绝启动隔离 server" % self.port)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        if self.stub_file:
            # sitecustomize 把顶层 import media_repair 重定向到临时 stub（不修改 app/media_repair.py）。
            stub_site = self.stub_dir / "sitecustomize.py"
            stub_site.write_text(
                "import importlib.util, os, sys\n"
                "_stub = os.environ.get('MEDIA_REPAIR_TEST_STUB')\n"
                "if _stub:\n"
                "    class _StubFinder:\n"
                "        def find_spec(self, fullname, path=None, target=None):\n"
                "            if fullname == 'media_repair':\n"
                "                return importlib.util.spec_from_file_location('media_repair', _stub)\n"
                "            return None\n"
                "    sys.meta_path.insert(0, _StubFinder())\n",
                encoding="utf-8",
            )
            env["PYTHONPATH"] = str(self.stub_dir) + os.pathsep + env.get("PYTHONPATH", "")
            env["MEDIA_REPAIR_TEST_STUB"] = str(self.stub_file)
            if self.stub_log:
                env["MEDIA_REPAIR_TEST_STUB_LOG"] = str(self.stub_log)
            if self.stub_overlap:
                env["MEDIA_REPAIR_TEST_STUB_OVERLAP"] = str(self.stub_overlap)
        cmd = [
            sys.executable, "-X", "utf8", str(SERVER),
            "--host", "127.0.0.1", "--port", str(self.port),
            "--data-dir", str(self.data_dir), "--no-scheduler",
        ] + self.extra_args
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log_fh = open(self.log_path, "wb")
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=log_fh, stderr=subprocess.STDOUT, env=env)
        finally:
            log_fh.close()
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("隔离 server 提前退出 rc=%r\n%s" % (self.proc.returncode, self.log_text()[-3000:]))
            try:
                status, _payload, _headers, _raw = http_request(self.port, "GET", "/api/health", timeout=2.0)
                if status == 200:
                    return
                last_error = "health HTTP %d" % status
            except Exception as exc:
                last_error = "%s: %s" % (type(exc).__name__, exc)
            time.sleep(0.2)
        raise RuntimeError("隔离 server 启动超时（port=%d）：%s\n%s" % (self.port, last_error, self.log_text()[-3000:]))

    def stop(self, timeout=12.0):
        proc = self.proc
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            self.proc = None
        deadline = time.time() + 8
        while time.time() < deadline and not port_is_free(self.port):
            time.sleep(0.1)


class _RouteHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class FixtureHTTP:
    """本机原图下载 fixture；只监听 127.0.0.1 的随机端口。"""

    def __init__(self, routes):
        self.routes = dict(routes)
        self.requests = []
        self._server = None
        self._thread = None

    def start(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                path = urllib.parse.urlsplit(self.path).path
                outer.requests.append({"path": path, "headers": {k.lower(): v for k, v in self.headers.items()}})
                route = outer.routes.get(path)
                if route is None:
                    body = b"not found"
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                status, ctype, body = route
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        self._server = _RouteHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % self.port
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def close(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None


# ---------------------------------------------------------------------------
# 隔离 fixture 构造
# ---------------------------------------------------------------------------
SMALL_PNG = png_bytes(32, 32)
LARGE_PNG = png_bytes(64, 64)
WEBM_BYTES = b"\x1a\x45\xdf\xa3" + b"webm-range-test-payload-" * 64  # 1.5KB 左右，内容只用于字节比对


def rel(artist, name):
    return "images/crawler/%s/%s" % (artist, name)


def work(key, image_rel, **extra):
    item = {
        "key": key,
        "work_id": key,
        "source": "twitter",
        "title": key,
        "url": "https://example.invalid/status/%s" % key,
        "author": "demo",
        "tags": [],
        "created_at": "2026-01-01T00:00:00+00:00",
        "rating": "safe",
        "width": 64,
        "height": 64,
        "page_count": 1,
        "image": image_rel,
        "thumb": image_rel,
    }
    item.update(extra)
    return item


def write_works(data_dir, artist, works):
    target = Path(data_dir) / "crawler" / "works" / (artist + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "artist_id": artist,
        "works": works,
        "sources": {},
        "crawler_last": "2026-01-01T00:00:00+08:00",
        "safe_mode": False,
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def strip_profile_previews(path):
    """隔离副本中清空画师档案的 representative_works 预览引用。

    task-23 起 media_repair 也扫描 curated/imported 画师的 representative_works；
    本路由测试只复制两份 JSON、不复制真实 images 树，因此默认全量实际修复若保留真实
    预览引用，会把 2000+ 个缺失预览误当坏图并尝试走外网重下。本函数只修改隔离副本，
    让本文件继续专注验证 crawler works fixture 的路由行为；画师档案预览扫描由
    tools/test_media_repair.py 的受控 profile fixture 单独覆盖。
    """
    doc = json.loads(path.read_text(encoding="utf-8"))
    artists = doc.get("artists") if isinstance(doc, dict) else None
    stripped = 0
    if isinstance(artists, list):
        for artist in artists:
            if isinstance(artist, dict) and isinstance(artist.get("representative_works"), list):
                artist["representative_works"] = []
                stripped += 1
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return stripped


def staging_leftovers(data_dir):
    found = []
    for p in Path(data_dir).rglob("*"):
        name = p.name
        if name.startswith(".repair-tmp-") or name.startswith(".dl-") or name.startswith(".conv-") or name.endswith(".part"):
            found.append(str(p))
    return found


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def expect_error(status, payload, expected_status, expected_code, label):
    data = payload if isinstance(payload, dict) else {}
    CHECKS.eq(status, expected_status, label + " HTTP")
    CHECKS.eq(data.get("error"), expected_code, label + " error")
    CHECKS.ok(isinstance(data.get("message"), str) and bool(data["message"].strip()), label + " 有中文 message")
    return data


def expect_no_side_effect(data_dir, artist, guard_file, request_list, label):
    """参数错误/只读 dry-run 后：无目标文件、无 bak、无 fixture 请求、无 staging 残留。"""
    bak = Path(data_dir) / "crawler" / "works" / (artist + ".json.bak")
    CHECKS.ok(not (Path(data_dir) / guard_file).exists(), label + "：未生成目标文件")
    CHECKS.ok(not bak.exists(), label + "：未生成 .bak")
    CHECKS.eq(list(request_list), [], label + "：未请求原图")
    CHECKS.eq(staging_leftovers(data_dir), [], label + "：无 staging 残留")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    CHECKS.start("0. 环境与真实 data 只读基线")
    if not SERVER.is_file():
        raise SystemExit("缺少 app/server.py")
    real_before = real_data_snapshot()
    CHECKS.ok(len(real_before) > 10, "真实 data 哈希/元数据基线已采集", "entries=%d" % len(real_before))
    CHECKS.ok(port_is_free(PORT), "隔离测试端口 %d 可用" % PORT)
    real_settings_before = None
    try:
        real_settings_before = load_json(REAL_DATA / "settings.json")
    except Exception:
        pass
    CHECKS.ok(real_settings_before is None or real_settings_before.get("port", 8788) == 8788, "真实 settings.port 未变（8788）")

    tmp_root = Path(tempfile.mkdtemp(prefix="media_routes_test_"))
    data_dir = tmp_root / "data"
    server = None
    fixture = None
    stub_servers = []
    try:
        CHECKS.start("1. 构造轻量隔离 data + 原图下载 fixture")
        for sub in ("curated", "imported", "images", "logs", "crawler/works"):
            (data_dir / sub).mkdir(parents=True, exist_ok=True)
        for sub, name in (("curated", "artists.json"), ("imported", "artists.json")):
            src_file = REAL_DATA / sub / name
            if src_file.is_file():
                shutil.copy2(src_file, data_dir / sub / name)
                strip_profile_previews(data_dir / sub / name)
            else:
                (data_dir / sub / name).write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        settings = dict(real_settings_before or {})
        settings.update({
            "port": PORT, "enabled": False, "sync_eagle": False,
            "scheduler_enabled": False, "scheduler": {"enabled": False},
            "auto_sync_enabled": False, "eagle_sync_enabled": False,
        })
        (data_dir / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        CHECKS.ok((data_dir / "curated" / "artists.json").stat().st_size > 0, "隔离 curated/artists.json 已复制")

        fixture = FixtureHTTP({
            "/small.png": (200, "image/png", SMALL_PNG),
            "/large.png": (200, "image/png", LARGE_PNG),
            "/bad.png": (200, "text/html; charset=utf-8", b"<!doctype html><html><body>not an image</body></html>"),
            "/video.webm": (200, "video/webm", WEBM_BYTES),
        }).start()
        base = fixture.base_url
        CHECKS.ok(fixture.port > 0, "原图 fixture 已启动（仅 127.0.0.1）", "port=%d" % fixture.port)

        # 媒体 fixture：Range 目标 (.webm/.png)、非白名单文件、未列目录的图片。
        media_files = {
            rel("range_demo", "clip.webm"): WEBM_BYTES,
            rel("range_demo", "preview.png"): SMALL_PNG,
            rel("range_demo", "secret.txt"): b"TOP-SECRET-TEXT-MUST-NOT-BE-SERVED",
            rel("dry_demo", "healthy.png"): SMALL_PNG,
            rel("override_demo", "healthy.png"): SMALL_PNG,
            rel("fail_demo", "healthy.png"): SMALL_PNG,
        }
        for image_rel, content in media_files.items():
            target = data_dir / image_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        # 场景 1：dry-run（body 优先、unknown 字段忽略、不写盘/不请求）。
        dry_works = write_works(data_dir, "dry_demo", [
            work("healthy", rel("dry_demo", "healthy.png"), original_url=base + "/large.png"),
            work("missing", rel("dry_demo", "missing.png"), original_url=base + "/large.png"),
        ])
        # 场景 2：body 覆盖 query（query 指向另一个画师），实际修复 + .bak + 原字节保留。
        override_works = write_works(data_dir, "override_demo", [
            work("healthy", rel("override_demo", "healthy.png"), original_url=base + "/large.png"),
            work("fill", rel("override_demo", "fill.png"), original_url=base + "/large.png"),
        ])
        # 场景 3：仅 query 参数（空 body），先 dry_run=true 再 dry_run=0。
        query_works = write_works(data_dir, "query_demo", [
            work("fill", rel("query_demo", "fill.png"), original_url=base + "/large.png"),
        ])
        # 场景 4：业务 ok=false（HTML 伪图 + 无原图 URL）仍 HTTP 200，逐项失败。
        fail_works = write_works(data_dir, "fail_demo", [
            work("healthy", rel("fail_demo", "healthy.png"), original_url=base + "/large.png"),
            work("badimg", rel("fail_demo", "badimg.png"), original_url=base + "/bad.png"),
            work("nourl", rel("fail_demo", "nourl.png")),
        ])
        # 场景 5：空 body 默认实际修复（全部画师）。
        all_works = write_works(data_dir, "all_demo", [
            work("fill", rel("all_demo", "fill.png"), original_url=base + "/large.png"),
        ])
        CHECKS.ok(all(p.is_file() for p in (dry_works, override_works, query_works, fail_works, all_works)), "五组隔离 works fixture 已创建（guard 稍后按需加入）")

        server = ServerHandle(PORT, data_dir, tmp_root / "server.log")
        server.start()
        CHECKS.ok(port_is_free(PORT) is False, "隔离 server 已在 %d 监听" % PORT)
        CHECKS.start("2. 基线接口与真实静态回归")
        status, health, _hdrs, _raw = api("GET", "/api/health")
        CHECKS.eq(status, 200, "GET /api/health 200")
        CHECKS.ok(isinstance(health, dict) and health.get("ok") is True, "health ok=true", health)
        status, artists_payload, _hdrs, _raw = api("GET", "/api/artists?limit=500")
        CHECKS.eq(status, 200, "GET /api/artists 200")
        CHECKS.ok(isinstance(artists_payload, dict) and isinstance(artists_payload.get("artists"), list), "GET /api/artists 保持原响应结构")
        status, categories_payload, _hdrs, _raw = api("GET", "/api/categories")
        CHECKS.eq(status, 200, "GET /api/categories 200")
        CHECKS.ok(isinstance(categories_payload, dict) and categories_payload.get("ok") is True, "GET /api/categories 保持 ok=true")
        status, _p, hdrs, raw = api("GET", "/")
        CHECKS.eq(status, 200, "GET / 静态首页 200")
        CHECKS.ok("content-security-policy" in hdrs, "首页仍有 CSP 响应头")
        CHECKS.eq(real_settings_before.get("port", 8788) if real_settings_before else 8788, 8788, "隔离启动期间真实 settings.port 仍 8788")

        # ---------------- PATCH route positive scenarios ----------------
        CHECKS.start("3. POST /api/eagle/repair-images：dry-run / body 优先 / query / 实际修复")
        fixture.requests.clear()
        dry_works_before = dry_works.read_bytes()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "dry_demo", "dry_run": True, "ignored_field": {"x": 1}})
        CHECKS.eq(status, 200, "dry-run body HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True, "dry-run ok=true")
        CHECKS.eq(payload.get("dry_run") if isinstance(payload, dict) else None, True, "dry-run 回显 dry_run=true")
        CHECKS.eq((payload or {}).get("checked"), 2, "dry-run checked=2")
        CHECKS.eq((payload or {}).get("healthy"), 1, "dry-run healthy=1")
        CHECKS.eq((payload or {}).get("broken"), 1, "dry-run broken=1")
        CHECKS.eq((payload or {}).get("would_repair"), 1, "dry-run would_repair=1")
        CHECKS.eq((payload or {}).get("repaired"), 0, "dry-run repaired=0")
        CHECKS.eq((payload or {}).get("failed"), 0, "dry-run failed=0")
        dry_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.eq(len(dry_items), 1, "dry-run 只列 1 个待修项")
        CHECKS.ok(bool(dry_items) and dry_items[0].get("key") == "missing" and dry_items[0].get("status") == "broken", "dry-run item=missing/broken")
        CHECKS.eq(Path((payload or {}).get("data_dir", "")).resolve() if isinstance(payload, dict) and (payload or {}).get("data_dir") else None, data_dir.resolve(), "响应 data_dir 指向隔离 data")
        CHECKS.eq(Path((payload or {}).get("media_dir", "")).resolve() if isinstance(payload, dict) and (payload or {}).get("media_dir") else None, (data_dir / "images").resolve(), "响应 media_dir 指向隔离 images")
        expect_no_side_effect(data_dir, "dry_demo", rel("dry_demo", "missing.png"), fixture.requests, "dry-run")
        CHECKS.eq(dry_works.read_bytes(), dry_works_before, "dry-run works 原字节不变")
        # dry_demo 仅作 dry-run 场景；移出索引，避免污染后续全量扫描。
        dry_works.unlink()

        # body 的 dry_run/artist_id 优先级高于 query：query 指向 query_demo 且 dry_run=true，
        # body 明确 override_demo + dry_run=false => 必须实际修复 override，query_demo 不受影响。
        fixture.requests.clear()
        override_works_before = override_works.read_bytes()
        query_target_before = data_dir / rel("query_demo", "fill.png")
        status, payload, _hdrs, raw = api(
            "POST", "/api/eagle/repair-images?dry_run=true&artist_id=query_demo",
            body={"dry_run": False, "artist_id": "override_demo", "extra": "ignored"},
        )
        CHECKS.eq(status, 200, "body 优先实际修复 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True, "override 修复 ok=true")
        CHECKS.eq((payload or {}).get("dry_run"), False, "body dry_run=true 被 body=false 覆盖")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("healthy"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (2, 1, 1, 1, 0), "override 计数 (2,1,1,1,0)")
        o_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.eq(len(o_items), 1, "override items 只 1 条")
        CHECKS.ok(bool(o_items) and o_items[0].get("key") == "fill" and o_items[0].get("status") == "repaired", "override item fill=repaired")
        override_target = data_dir / rel("override_demo", "fill.png")
        CHECKS.ok(override_target.is_file() and override_target.read_bytes() == LARGE_PNG, "override 目标文件下载并写入 LARGE_PNG 字节")
        o_bak = data_dir / "crawler" / "works" / "override_demo.json.bak"
        CHECKS.ok(o_bak.is_file() and o_bak.read_bytes() == override_works_before, "override .bak 保存修复前 works 原字节")
        CHECKS.eq(override_works.read_bytes(), override_works_before, "override works 索引未被重写（无后缀变更）")
        CHECKS.ok(not query_target_before.exists(), "query 参数中的 artist_id 被 body 覆盖：query_demo 未被修复")
        CHECKS.ok(not (data_dir / "crawler" / "works" / "query_demo.json.bak").exists(), "query_demo 无 .bak 副作用")
        paths = [r["path"] for r in fixture.requests]
        CHECKS.ok("/large.png" in paths and "/small.png" not in paths, "只向 fixture 请求 /large.png", paths)
        CHECKS.eq(paths.count("/large.png"), 1, "健康图与已修文件不重复下载（/large.png 仅 1 次）")
        CHECKS.eq(staging_leftovers(data_dir), [], "override 实际修复后无 staging 残留")
        fixture.requests.clear()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "override_demo", "dry_run": True})
        CHECKS.eq(status, 200, "override 复检 dry-run HTTP 200")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("healthy"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (2, 2, 0, 0, 0), "override 复检全健康 (2,2,0,0,0)")
        CHECKS.eq((payload or {}).get("items"), [], "全健康时 items 为空")
        CHECKS.eq(fixture.requests, [], "全健康 dry-run 不再请求原图")
        CHECKS.ok(o_bak.is_file(), "全健康后保留 .bak")

        # query-only：无 body，dry_run=true 只预览；dry_run=0 真实执行。
        fixture.requests.clear()
        query_works_before = query_works.read_bytes()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images?dry_run=true&artist_id=query_demo")
        CHECKS.eq(status, 200, "空 body + query dry_run=true HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("dry_run") is True, "query dry-run ok=true/dry_run=true")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("broken"), (payload or {}).get("would_repair"), (payload or {}).get("repaired")), (1, 1, 1, 0), "query dry-run 计数 (1,1,1,0)")
        q_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.ok(bool(q_items) and q_items[0].get("key") == "fill" and q_items[0].get("status") == "broken", "query dry-run item fill=broken")
        q_target = data_dir / rel("query_demo", "fill.png")
        expect_no_side_effect(data_dir, "query_demo", rel("query_demo", "fill.png"), fixture.requests, "query dry-run")
        CHECKS.eq(query_works.read_bytes(), query_works_before, "query dry-run works 原字节不变")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images?dry_run=0&artist_id=query_demo")
        CHECKS.eq(status, 200, "空 body + query dry_run=0 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("dry_run") is False, "query dry_run=0 解析为实际修复")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (1, 1, 1, 0), "query 实际修复计数 (1,1,1,0)")
        CHECKS.ok(q_target.is_file() and q_target.read_bytes() == LARGE_PNG, "query 实际修复目标文件写入 LARGE_PNG")
        q_bak = data_dir / "crawler" / "works" / "query_demo.json.bak"
        CHECKS.ok(q_bak.is_file() and q_bak.read_bytes() == query_works_before, "query .bak 保存原字节")
        CHECKS.ok([r["path"] for r in fixture.requests].count("/large.png") >= 1, "query 实际修复下载了 /large.png")
        CHECKS.eq(staging_leftovers(data_dir), [], "query 实际修复后无 staging 残留")

        # 业务 ok=false：HTTP 仍 200；逐项失败保留；不留下坏目标。
        fixture.requests.clear()
        fail_works_before = fail_works.read_bytes()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "fail_demo"})
        CHECKS.eq(status, 200, "业务失败 ok=false 仍 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is False, "业务失败响应 ok=false")
        CHECKS.eq((payload or {}).get("dry_run"), False, "未传 dry_run 默认实际修复")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("healthy"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (3, 1, 2, 0, 2), "fail_demo 计数 (3,1,2,0,2)")
        f_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.eq(len(f_items), 2, "fail_demo 列出 2 个失败项")
        f_by_key = {item.get("key"): item for item in f_items if isinstance(item, dict)}
        CHECKS.eq(sorted(f_by_key), ["badimg", "nourl"], "fail_demo 失败项为 badimg/nourl")
        CHECKS.ok(all(item.get("status") == "failed" and bool(item.get("error")) for item in f_by_key.values()), "失败项 status=failed 且带 error 原因")
        CHECKS.eq((payload or {}).get("would_repair"), 0, "实际修复失败响应 would_repair=0")
        CHECKS.ok(not (data_dir / rel("fail_demo", "badimg.png")).exists(), "HTML 伪图未写成目标文件")
        CHECKS.ok(not (data_dir / rel("fail_demo", "nourl.png")).exists(), "无 original_url 未生成目标文件")
        CHECKS.eq(staging_leftovers(data_dir), [], "fail_demo 后无 staging 残留")
        CHECKS.ok((data_dir / rel("fail_demo", "healthy.png")).read_bytes() == SMALL_PNG, "fail_demo 健康文件未被改动")
        CHECKS.ok("/bad.png" in [r["path"] for r in fixture.requests], "确实尝试下载了 /bad.png")
        # 移出失败索引，避免污染全量默认扫描。
        fail_works.unlink()
        fail_bak = data_dir / "crawler" / "works" / "fail_demo.json.bak"
        if fail_bak.exists():
            fail_bak.unlink()

        # 空 body（无 Content-Type / 无 JSON）默认实际修复全部画师。
        fixture.requests.clear()
        all_works_before = all_works.read_bytes()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images")
        CHECKS.eq(status, 200, "空 body POST 默认实际修复 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("dry_run") is False, "空 body 等价 dry_run=false 全量")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("healthy"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (4, 3, 1, 1, 0), "全量默认扫描 override2+query1+all1 计数 (4,3,1,1,0)")
        a_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.ok(len(a_items) == 1 and a_items[0].get("key") == "fill" and a_items[0].get("status") == "repaired", "全量响应包含 all_demo/fill=repaired")
        all_target = data_dir / rel("all_demo", "fill.png")
        CHECKS.ok(all_target.is_file() and all_target.read_bytes() == LARGE_PNG, "全量默认修复写入 all_demo/fill.png")
        all_bak = data_dir / "crawler" / "works" / "all_demo.json.bak"
        CHECKS.ok(all_bak.is_file() and all_bak.read_bytes() == all_works_before, "all_demo .bak 保存原字节")
        CHECKS.eq(all_works.read_bytes(), all_works_before, "all_demo works 原字节不变")
        CHECKS.eq([r["path"] for r in fixture.requests].count("/large.png"), 1, "全量扫描仅下载 1 次 /large.png")
        CHECKS.eq(staging_leftovers(data_dir), [], "全量默认修复后无 staging 残留")

        # ---------------- validation guard ----------------
        CHECKS.start("4. POST /api/eagle/repair-images：方法/JSON/字段校验（不产生副作用）")
        fixture.requests.clear()
        # 全量默认扫描之后再加入 guard fixture，确保它不会被前面的空 body 默认扫描提前修好。
        guard_works = write_works(data_dir, "guard_demo", [
            work("fill", rel("guard_demo", "fill.png"), original_url=base + "/large.png"),
        ])
        guard_works_before = guard_works.read_bytes()
        status, payload, hdrs, raw = api("GET", "/api/eagle/repair-images")
        expect_error(status, payload, 405, "method_not_allowed", "GET repair-images")
        CHECKS.ok("POST" in hdrs.get("allow", ""), "405 Allow 含 POST", hdrs.get("allow"))
        expect_no_side_effect(data_dir, "guard_demo", rel("guard_demo", "fill.png"), fixture.requests, "GET 405")

        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", raw_body=b'{"dry_run": true}', headers={"Content-Type": "text/plain"})
        expect_error(status, payload, 415, "unsupported_media_type", "text/plain JSON 体")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", raw_body=b"{bad json", headers={"Content-Type": "application/json"})
        expect_error(status, payload, 400, "invalid_json", "畸形 JSON body")
        for raw_text in (b"[]", b'"str"', b"null", b"123"):
            status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", raw_body=raw_text, headers={"Content-Type": "application/json"})
            expect_error(status, payload, 400, "invalid_json", "非 object JSON %s" % raw_text.decode("utf-8"))
        for bad_dry, label in (("true", "字符串 true"), (1, "整数 1"), ([], "数组 []")):
            status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": bad_dry, "artist_id": "guard_demo"})
            expect_error(status, payload, 400, "invalid_dry_run", "dry_run=%s" % label)
        for bad_id, label in ((123, "整数"), (["guard_demo"], "数组"), ({"id": "guard_demo"}, "对象"), (True, "布尔"), ("guard_demo\x00x", "NUL 控制字符"), ("guard_demo\nx", "换行控制字符"), ("g" * 201, "201 字符")):
            status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True, "artist_id": bad_id})
            data = expect_error(status, payload, 400, "invalid_artist_id", "artist_id=%s" % label)
            if label in ("201 字符", "NUL 控制字符", "换行控制字符"):
                CHECKS.ok(isinstance(data.get("message"), str) and len(data["message"]) > 0, "非法 artist_id 有可读中文原因")
            if label == "201 字符":
                CHECKS.ok("200" in str(data.get("message", "")), "超长 artist_id 消息标明上限 200")
        expect_no_side_effect(data_dir, "guard_demo", rel("guard_demo", "fill.png"), fixture.requests, "body 校验失败")

        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images?dry_run=maybe&artist_id=guard_demo")
        expect_error(status, payload, 400, "invalid_query", "query dry_run=maybe")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images?dry_run=true&artist_id=guard_demo%00x")
        expect_error(status, payload, 400, "invalid_artist_id", "query artist_id=%00")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images?dry_run=true&artist_id=" + "g" * 201)
        expect_error(status, payload, 400, "invalid_artist_id", "query artist_id 超长")
        expect_no_side_effect(data_dir, "guard_demo", rel("guard_demo", "fill.png"), fixture.requests, "query 校验失败")

        # 正向：空白 artist_id 去除；未知画师也返回 ok=true、checked=0。
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True, "artist_id": "nobody_here"})
        CHECKS.eq(status, 200, "未知 artist_id HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("checked") == 0 and payload.get("items") == [], "未知 artist_id：ok=true, checked=0, items=[]")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True, "artist_id": "  guard_demo  "})
        CHECKS.eq(status, 200, "带首尾空白 artist_id HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("would_repair") == 1, "artist_id 去空白后命中 guard_demo（would_repair=1）")
        g_items = (payload or {}).get("items") if isinstance((payload or {}).get("items"), list) else []
        CHECKS.ok(bool(g_items) and g_items[0].get("key") == "fill" and g_items[0].get("status") == "broken", "guard dry-run item fill=broken")
        expect_no_side_effect(data_dir, "guard_demo", rel("guard_demo", "fill.png"), fixture.requests, "guard 正向 dry-run")
        CHECKS.eq(guard_works.read_bytes(), guard_works_before, "guard dry-run works 原字节不变")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": " guard_demo ", "dry_run": False})
        CHECKS.eq(status, 200, "guard 实际修复 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("repaired") == 1 and payload.get("failed") == 0, "guard 实际修复 ok=true, repaired=1, failed=0")
        CHECKS.ok((data_dir / rel("guard_demo", "fill.png")).read_bytes() == LARGE_PNG, "guard 目标写入 LARGE_PNG")
        CHECKS.ok((data_dir / "crawler" / "works" / "guard_demo.json.bak").read_bytes() == guard_works_before, "guard .bak 保存原字节")
        CHECKS.eq([r["path"] for r in fixture.requests].count("/large.png"), 1, "guard 实际修复只下载 1 次")
        CHECKS.eq(staging_leftovers(data_dir), [], "guard 实际修复后无 staging 残留")

        fixture.requests.clear()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True, "artist_id": ""})
        CHECKS.eq(status, 200, "artist_id 空字符串 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("dry_run") is True, "空 artist_id + dry_run=true ok=true")
        CHECKS.eq(((payload or {}).get("checked"), (payload or {}).get("healthy"), (payload or {}).get("broken"), (payload or {}).get("repaired"), (payload or {}).get("failed")), (5, 5, 0, 0, 0), "全部画师复检 5 文件全健康 (5,5,0,0,0)")
        CHECKS.eq((payload or {}).get("items"), [], "全部健康 items=[]")
        CHECKS.eq(fixture.requests, [], "全部健康无原图请求")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": None, "dry_run": True})
        CHECKS.eq(status, 200, "artist_id=null HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("checked") == 5, "artist_id=null 等价全部画师")

        # ---------------- Range / .webm / 静态安全 ----------------
        CHECKS.start("5. /media Range/206/416、If-Range/304、.webm MIME 与路径安全")
        clip_path = "/media/crawler/range_demo/clip.webm"
        png_path = "/media/crawler/range_demo/preview.png"
        n = len(WEBM_BYTES)
        status, _p, hdrs, raw = api("GET", clip_path)
        CHECKS.eq(status, 200, "GET .webm 整文件 200")
        CHECKS.eq(hdrs.get("content-type"), "video/webm", ".webm Content-Type=video/webm")
        CHECKS.eq(hdrs.get("content-length"), str(n), ".webm Content-Length 正确")
        CHECKS.eq(hdrs.get("accept-ranges"), "bytes", ".webm 声明 Accept-Ranges: bytes")
        CHECKS.ok("etag" in hdrs and hdrs.get("cache-control") == "public, max-age=3600", ".webm 带 ETag 与媒体缓存头")
        CHECKS.eq(raw, WEBM_BYTES, ".webm 整文件字节完全一致")
        etag = hdrs.get("etag", "")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=0-3"})
        CHECKS.eq(status, 206, "Range bytes=0-3 → 206")
        CHECKS.eq(hdrs.get("content-range"), "bytes 0-3/%d" % n, "Range 0-3 Content-Range")
        CHECKS.eq(hdrs.get("content-length"), "4", "Range 0-3 Content-Length=4")
        CHECKS.eq(raw, WEBM_BYTES[:4], "Range 0-3 返回精确前缀字节")
        CHECKS.eq(hdrs.get("content-type"), "video/webm", "206 保持 video/webm")
        CHECKS.eq(hdrs.get("etag"), etag, "206 与完整 GET ETag 一致")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=4-9"})
        CHECKS.eq(status, 206, "Range bytes=4-9 → 206")
        CHECKS.eq(raw, WEBM_BYTES[4:10], "Range 4-9 返回精确中间字节")
        CHECKS.eq(hdrs.get("content-range"), "bytes 4-9/%d" % n, "Range 4-9 Content-Range")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=10-"})
        CHECKS.eq(status, 206, "Range bytes=10- → 206")
        CHECKS.eq(raw, WEBM_BYTES[10:], "Range 10- 返回其余全部字节")
        CHECKS.eq(hdrs.get("content-range"), "bytes 10-%d/%d" % (n - 1, n), "Range 10- Content-Range")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=-16"})
        CHECKS.eq(status, 206, "Range bytes=-16 → 206")
        CHECKS.eq(raw, WEBM_BYTES[-16:], "后缀范围返回最后 16 字节")
        CHECKS.eq(hdrs.get("content-range"), "bytes %d-%d/%d" % (n - 16, n - 1, n), "后缀范围 Content-Range")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=-999999"})
        CHECKS.eq(status, 206, "超大后缀范围 → 206 整文件")
        CHECKS.eq(raw, WEBM_BYTES, "超大后缀返回全部字节")
        CHECKS.eq(hdrs.get("content-range"), "bytes 0-%d/%d" % (n - 1, n), "超大后缀 Content-Range 收敛到 0..N-1")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=5-999999"})
        CHECKS.eq(status, 206, "end 超界 → 206")
        CHECKS.eq(raw, WEBM_BYTES[5:], "end 超界截到文件末尾")
        CHECKS.eq(hdrs.get("content-range"), "bytes 5-%d/%d" % (n - 1, n), "end 超界 Content-Range 被截断")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=N-END"})
        CHECKS.eq(status, 200, "非法 Range 语法被忽略 → 200 整文件")
        CHECKS.eq(raw, WEBM_BYTES, "非法 Range 返回完整内容")
        CHECKS.ok("content-range" not in hdrs, "忽略 Range 的 200 响应无 Content-Range")
        CHECKS.eq(len(raw), n, "忽略 Range 响应长度完整")

        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=%d-" % n})
        CHECKS.eq(status, 416, "start==size → 416")
        CHECKS.eq(hdrs.get("content-range"), "bytes */%d" % n, "416 Content-Range: bytes */size")
        CHECKS.eq(hdrs.get("accept-ranges"), "bytes", "416 仍声明 Accept-Ranges")
        CHECKS.ok("字节范围" in raw.decode("utf-8", "replace"), "416 响应含中文原因")
        for spec in ("bytes=%d-999999" % n, "bytes=%d-999999" % (n + 1), "bytes=7-3", "bytes=-0"):
            status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": spec})
            CHECKS.eq(status, 416, "%s → 416" % spec)
            CHECKS.eq(hdrs.get("content-range"), "bytes */%d" % n, "%s 的 416 Content-Range" % spec)
        for spec in ("bytes=0-1,4-5", "bytes=abc", "bytes=abc-def", "items=0-3", "bytes=1-2-3", "bytes=-"):
            status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": spec})
            CHECKS.ok(status == 200 and raw == WEBM_BYTES and "content-range" not in hdrs, "忽略 Range %s → 200 完整内容" % spec, "status=%d len=%d" % (status, len(raw)))

        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=0-3", "If-Range": etag})
        CHECKS.ok(status == 206 and raw == WEBM_BYTES[:4], "If-Range 匹配 ETag → 206 片段")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"Range": "bytes=0-3", "If-Range": '"stale-etag"'})
        CHECKS.ok(status == 200 and raw == WEBM_BYTES and "content-range" not in hdrs, "If-Range 不匹配 → 200 完整文件")
        status, _p, hdrs, raw = api("GET", clip_path, headers={"If-None-Match": etag})
        CHECKS.ok(status == 304 and raw == b"", "If-None-Match 匹配 → 304 空 body")
        status, _p, hdrs, raw = api("HEAD", clip_path, headers={"Range": "bytes=0-3"})
        CHECKS.ok(status == 206 and raw == b"" and hdrs.get("content-length") == "4" and hdrs.get("content-range") == "bytes 0-3/%d" % n, "HEAD + Range → 206 头部、空 body")

        status, _p, hdrs, raw = api("GET", png_path, headers={"Range": "bytes=0-7"})
        CHECKS.ok(status == 206 and raw == SMALL_PNG[:8] and hdrs.get("content-type") == "image/png", "图片 Range bytes=0-7 → 206 PNG 签名")
        status, _p, hdrs, raw = api("GET", png_path)
        CHECKS.ok(status == 200 and raw == SMALL_PNG and hdrs.get("accept-ranges") == "bytes", "图片完整 GET 200 + Accept-Ranges")
        status, _p, hdrs, raw = api("GET", "/media/images/crawler/range_demo/clip.webm")
        CHECKS.ok(status == 200 and raw == WEBM_BYTES and hdrs.get("content-type") == "video/webm", "/media/images/... 旧前缀兼容 .webm")
        status, _p, hdrs, raw = api("GET", "/media/crawler/range_demo/secret.txt")
        CHECKS.eq(status, 404, "非白名单 .txt 在 /media 下 404")
        CHECKS.ok(b"TOP-SECRET" not in raw, ".txt 内容未泄漏")
        status, _p, hdrs, raw = api("GET", "/media/crawler/range_demo/missing.webm")
        CHECKS.eq(status, 404, "不存在的 .webm → 404")

        # 静态 Range 仍被忽略（只对本地媒体支持），以及路径穿越拒绝。
        status, _p, hdrs, raw = api("GET", "/static/app.js", headers={"Range": "bytes=0-3"})
        CHECKS.eq(status, 200, "静态 app.js 带 Range 仍 200")
        CHECKS.ok(len(raw) > 100 and hdrs.get("content-length") == str(len(raw)) and "content-range" not in hdrs, "静态资源忽略 Range 返回完整内容")
        for bad_path in (
            "/media/../curated/artists.json",
            "/media/..%2fcurated%2fartists.json",
            "/media/crawler/%2e%2e/range_demo/clip.webm",
            "/media/crawler/range_demo/clip.webm%00.png",
            "/media/%252e%252e/curated/artists.json",
        ):
            status, _p, hdrs, raw = api("GET", bad_path)
            CHECKS.ok(status == 404 and b"\"artists\"" not in raw, "路径穿越/非法编码被拒绝: %s" % bad_path, "status=%d" % status)

        # 停主服务。
        server.stop()
        CHECKS.ok(port_is_free(PORT), "主隔离 server 已停止，端口释放")
        server = None

        # ---------------- stub：模块不可用 → 503 ----------------
        CHECKS.start("6. media_repair 导入失败：503 中文错误、其余接口不受影响")
        blocked_root = tmp_root / "blocked"
        blocked_data = blocked_root / "data"
        for sub in ("curated", "imported", "images", "logs"):
            (blocked_data / sub).mkdir(parents=True, exist_ok=True)
        (blocked_data / "curated" / "artists.json").write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        (blocked_data / "imported" / "artists.json").write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        blocked_settings = dict(settings)
        blocked_settings["port"] = 0
        (blocked_data / "settings.json").write_text(json.dumps(blocked_settings, ensure_ascii=False, indent=2), encoding="utf-8")
        blocked_stub_dir = blocked_root / "stub"
        blocked_stub_dir.mkdir(parents=True, exist_ok=True)
        blocked_stub_file = blocked_stub_dir / "media_repair.py"
        blocked_stub_file.write_text("raise ImportError('blocked media_repair for test')\n", encoding="utf-8")
        blocked_port = find_free_port()
        blocked_server = ServerHandle(blocked_port, blocked_data, blocked_root / "server.log", stub_file=blocked_stub_file, stub_dir=blocked_stub_dir)
        stub_servers.append(blocked_server)
        blocked_server.start()
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True}, port=blocked_port)
        CHECKS.eq(status, 503, "模块不可用 POST repair-images → 503")
        expect_error(status, payload, 503, "media_repair_unavailable", "模块不可用")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is False, "503 响应 ok=false")
        CHECKS.ok("不可用" in str((payload or {}).get("message", "")), "503 message 中文说明模块不可用")
        status, health, _hdrs, raw = api("GET", "/api/health", port=blocked_port)
        CHECKS.ok(status == 200 and isinstance(health, dict) and health.get("ok") is True, "模块不可用不影响 /api/health")
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"dry_run": True}, port=blocked_port)
        CHECKS.eq(status, 503, "重复请求仍 503（服务未崩溃）")
        blocked_server.stop()
        stub_servers.remove(blocked_server)
        CHECKS.ok(port_is_free(blocked_port), "503 隔离 server 已停止")

        # ---------------- stub：500 / 参数转发 / 业务 ok=false / 并发 / 非阻塞 ----------------
        CHECKS.start("7. 注入 stub：500 不泄漏敏感信息、参数转发、业务 ok=false、并发串行、非阻塞")
        stub_root = tmp_root / "fake"
        stub_data = stub_root / "data"
        stub_media = stub_root / "override_media"
        for sub in ("curated", "imported", "images", "logs"):
            (stub_data / sub).mkdir(parents=True, exist_ok=True)
        stub_media.mkdir(parents=True, exist_ok=True)
        (stub_media / "keep.txt").write_text("override-media", encoding="utf-8")
        (stub_data / "curated" / "artists.json").write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        (stub_data / "imported" / "artists.json").write_text(json.dumps({"artists": []}, ensure_ascii=False), encoding="utf-8")
        stub_settings = dict(settings)
        stub_settings["port"] = 0
        (stub_data / "settings.json").write_text(json.dumps(stub_settings, ensure_ascii=False, indent=2), encoding="utf-8")
        stub_dir = stub_root / "stub"
        stub_dir.mkdir(parents=True, exist_ok=True)
        stub_file = stub_dir / "media_repair.py"
        stub_log = stub_root / "stub_calls.jsonl"
        stub_overlap = stub_root / "stub_overlap.flag"
        stub_file.write_text(
            "import json, os, threading, time\n"
            "_lock = threading.Lock()\n"
            "_active = 0\n"
            "def repair_images(**kwargs):\n"
            "    global _active\n"
            "    with _lock:\n"
            "        _active += 1\n"
            "        active_now = _active\n"
            "        if _active > 1:\n"
            "            try:\n"
            "                open(os.environ['MEDIA_REPAIR_TEST_STUB_OVERLAP'], 'w', encoding='utf-8').write('overlap')\n"
            "            except OSError:\n"
            "                pass\n"
            "    try:\n"
            "        event = {'kwargs': dict(kwargs), 'active': active_now}\n"
            "        try:\n"
            "            with open(os.environ['MEDIA_REPAIR_TEST_STUB_LOG'], 'a', encoding='utf-8') as fh:\n"
            "                fh.write(json.dumps(event, ensure_ascii=False, default=str) + '\\n')\n"
            "        except OSError:\n"
            "            pass\n"
            "        aid = kwargs.get('artist_id')\n"
            "        if aid == 'boom':\n"
            "            raise RuntimeError('secret-token=SHOULD_NOT_LEAK original_url=https://example.invalid/?token=TOPSECRET')\n"
            "        if aid == 'slow':\n"
            "            time.sleep(1.0)\n"
            "        if aid == 'overlap':\n"
            "            time.sleep(0.35)\n"
            "        if aid == 'badret':\n"
            "            return ['not', 'a', 'dict']\n"
            "        result = {'checked': 0, 'healthy': 0, 'broken': 0, 'repaired': 0, 'failed': 0, 'ok': True, 'message': 'stub 正常', 'items': []}\n"
            "        if aid == 'ret_false':\n"
            "            result = {'checked': 1, 'healthy': 0, 'broken': 1, 'repaired': 0, 'failed': 1, 'ok': False, 'message': 'stub 业务失败', 'items': [{'status': 'failed', 'error': '演示失败'}]}\n"
            "        result['echo'] = dict(kwargs)\n"
            "        return result\n"
            "    finally:\n"
            "        with _lock:\n"
            "            _active -= 1\n",
            encoding="utf-8",
        )
        fake_port = find_free_port()
        fake_server = ServerHandle(
            fake_port, stub_data, stub_root / "server.log",
            extra_args=["--media-dir", str(stub_media)],
            stub_file=stub_file, stub_dir=stub_dir, stub_log=stub_log, stub_overlap=stub_overlap,
        )
        stub_servers.append(fake_server)
        fake_server.start()
        CHECKS.ok(fake_server.log_text().find("Traceback") < 0, "stub server 启动无 traceback", fake_server.log_text()[-400:])

        # 500：异常吞为中文通用错误，响应/日志均不含密钥。
        status, payload, hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "boom", "dry_run": True}, port=fake_port)
        CHECKS.eq(status, 500, "stub 抛异常 → 500")
        data = expect_error(status, payload, 500, "media_repair_failed", "stub 异常")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is False, "500 响应 ok=false")
        CHECKS.ok("失败" in str(data.get("message", "")) and "secret-token" not in str(data.get("message", "")), "500 message 为中文通用错误")
        CHECKS.ok(b"SHOULD_NOT_LEAK" not in raw and b"TOPSECRET" not in raw, "500 响应体不泄漏异常中的 token")
        log_wait = time.time() + 2
        while time.time() < log_wait and "repair-images" not in fake_server.log_text():
            time.sleep(0.05)
        log_text = fake_server.log_text()
        CHECKS.ok("图片修复异常：RuntimeError" in log_text, "stub 异常类型写入服务日志", log_text[-500:])
        CHECKS.ok("SHOULD_NOT_LEAK" not in log_text and "TOPSECRET" not in log_text, "服务日志不含异常消息/token")
        CHECKS.ok("Traceback" not in log_text, "服务日志不含 traceback（不输出原始调用栈/URL）")

        # 参数转发：data_dir 来自 --data-dir、media_dir 来自 --media-dir 覆盖值。
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "echo", "dry_run": True}, port=fake_port)
        CHECKS.eq(status, 200, "stub 正常返回 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and payload.get("message") == "stub 正常", "stub 响应正常合并")
        echo = (payload or {}).get("echo") if isinstance(payload, dict) else None
        CHECKS.ok(isinstance(echo, dict), "stub 收到关键字参数并回显")
        echo = echo if isinstance(echo, dict) else {}
        CHECKS.eq(Path(echo.get("data_dir", "/__missing__")).resolve(), stub_data.resolve(), "转发 data_dir=实际 --data-dir 路径")
        CHECKS.eq(Path(echo.get("media_dir", "/__missing__")).resolve(), stub_media.resolve(), "转发 media_dir=实际 --media-dir 覆盖路径")
        CHECKS.ok(Path(echo.get("media_dir", "")) != (stub_data / "images").resolve(), "media_dir 未被硬编码为 data/images")
        CHECKS.eq(echo.get("artist_id"), "echo", "转发 artist_id")
        CHECKS.eq(echo.get("dry_run"), True, "转发 dry_run 布尔值")

        # 业务 ok=false 原样保留（HTTP 200）。
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "ret_false", "dry_run": False}, port=fake_port)
        CHECKS.eq(status, 200, "stub 业务 ok=false 仍 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is False and payload.get("failed") == 1, "stub 业务 ok=false 未被路由改写")
        CHECKS.ok(isinstance(payload, dict) and payload.get("items") == [{"status": "failed", "error": "演示失败"}], "stub 业务 items 原样透传")

        # 非 dict 返回值 → 500 media_repair_failed（不崩溃）。
        status, payload, _hdrs, raw = api("POST", "/api/eagle/repair-images", body={"artist_id": "badret", "dry_run": True}, port=fake_port)
        expect_error(status, payload, 500, "media_repair_failed", "stub 返回非 dict")
        CHECKS.ok("预期为对象" in str((payload or {}).get("message", "")), "非 dict 返回有清晰中文说明")

        # 非阻塞：慢修复进行中，/api/health 仍立即响应（路由不持 repo 锁，也不阻塞请求线程）。
        slow_result = {}
        th = threading.Thread(target=lambda: slow_result.setdefault("call", api("POST", "/api/eagle/repair-images", body={"artist_id": "slow", "dry_run": True}, port=fake_port)), daemon=True)
        t0 = time.monotonic()
        th.start()
        deadline = time.time() + 3
        entered = False
        while time.time() < deadline:
            try:
                entered = any(json.loads(line).get("kwargs", {}).get("artist_id") == "slow" for line in stub_log.read_text(encoding="utf-8").splitlines() if line.strip())
            except (OSError, ValueError):
                entered = False
            if entered:
                break
            time.sleep(0.03)
        CHECKS.ok(entered, "stub 已进入慢修复（slow sleep 1s）")
        health_start = time.monotonic()
        status, health, _hdrs, raw = api("GET", "/api/health", port=fake_port, timeout=5.0)
        health_latency = time.monotonic() - health_start
        CHECKS.ok(status == 200 and isinstance(health, dict) and health.get("ok") is True, "慢修复期间 /api/health 仍 200")
        CHECKS.ok(health_latency < 0.75, "慢修复期间 /api/health 不被阻塞", "latency=%.3fs" % health_latency)
        CHECKS.ok(th.is_alive() or time.monotonic() - t0 >= 1.0, "健康检查完成时慢修复仍在进行")
        th.join(timeout=8)
        elapsed = time.monotonic() - t0
        status, payload, _hdrs, raw = slow_result.get("call", (0, None, {}, b""))
        CHECKS.eq(status, 200, "慢修复请求完成 HTTP 200")
        CHECKS.ok(isinstance(payload, dict) and payload.get("ok") is True and (payload.get("echo") or {}).get("artist_id") == "slow", "慢修复响应正常")
        CHECKS.ok(elapsed >= 0.9, "慢修复确实占用约 1s（非阻塞并非跳过执行）", "elapsed=%.2fs" % elapsed)

        # 并发串行：两个 POST 同时打到 stub，stub 内部 active 必须始终为 1（_MEDIA_REPAIR_LOCK 生效）。
        try:
            stub_log.unlink()
        except OSError:
            pass
        try:
            stub_overlap.unlink()
        except OSError:
            pass
        results = {}
        barrier = threading.Barrier(3)

        def overlap_call(tag):
            try:
                barrier.wait(timeout=5)
                results[tag] = api("POST", "/api/eagle/repair-images", body={"artist_id": "overlap", "dry_run": True}, port=fake_port)
            except Exception as exc:
                results[tag] = ("exc", exc, {}, b"")

        threads = [threading.Thread(target=overlap_call, args=(tag,), daemon=True) for tag in ("a", "b")]
        for t in threads:
            t.start()
        barrier.wait(timeout=5)
        for t in threads:
            t.join(timeout=8)
        CHECKS.ok(all(tag in results and results[tag][0] == 200 for tag in ("a", "b")), "两个并发 POST 均完成 HTTP 200")
        CHECKS.ok(all(isinstance(results[tag][1], dict) and results[tag][1].get("ok") is True for tag in ("a", "b") if tag in results), "两个并发 POST 响应均 ok=true")
        CHECKS.ok(not stub_overlap.exists(), "并发 POST 在 stub 中 active 从未 >1（修复被串行化）")
        try:
            calls = [json.loads(line) for line in stub_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, ValueError):
            calls = []
        CHECKS.eq(len([c for c in calls if c.get("kwargs", {}).get("artist_id") == "overlap"]), 2, "stub 收到恰好 2 次并发修复调用")
        CHECKS.ok(all(c.get("active") == 1 for c in calls if c.get("kwargs", {}).get("artist_id") == "overlap"), "两次并发调用均以 active=1 串行进入")

        fake_server.stop()
        stub_servers.remove(fake_server)
        CHECKS.ok(port_is_free(fake_port), "stub 隔离 server 已停止")

        # ---------------- real data guard + cleanup ----------------
        CHECKS.start("8. 真实 data 前后哈希不变 + 清理")
        fixture.close()
        fixture = None
        for srv in list(stub_servers):
            srv.stop()
        stub_servers.clear()
        real_after = real_data_snapshot()
        diffs = hash_diff(real_before, real_after)
        CHECKS.eq(diffs, [], "真实 data（curated/imported/关键 JSON/images 元数据）前后一致")
        CHECKS.eq(len(real_before), len(real_after), "真实 data 快照条目数一致")
        CHECKS.ok(load_json(REAL_DATA / "settings.json").get("port", 8788) == 8788 if (REAL_DATA / "settings.json").is_file() else True, "真实 settings.port 仍为 8788（未重启/未改写）")
        CHECKS.ok(not server and not stub_servers, "所有隔离 server 已停止")
    except Exception as exc:
        CHECKS.ok(False, "测试流程未抛异常", "%s: %s" % (type(exc).__name__, exc))
        traceback.print_exc()
        if server is not None:
            tail = server.log_text()[-3000:]
            print("--- main server log tail ---\n" + tail, flush=True)
    finally:
        try:
            if fixture is not None:
                fixture.close()
        except Exception:
            pass
        for srv in stub_servers:
            try:
                srv.stop()
            except Exception:
                pass
        if server is not None:
            try:
                if CHECKS.failed:
                    tail = server.log_text()[-4000:]
                    print("--- main server log tail ---\n" + tail, flush=True)
                server.stop()
            except Exception:
                pass
        if os.environ.get("MEDIA_ROUTES_TEST_KEEP") == "1":
            print("KEEP temp dir: %s" % tmp_root, flush=True)
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)

    CHECKS.start("RESULT")
    print("PASSED=%d FAILED=%d TOTAL=%d" % (CHECKS.passed, CHECKS.failed, CHECKS.passed + CHECKS.failed), flush=True)
    if CHECKS.failures:
        print("FAILURES:", flush=True)
        for failure in CHECKS.failures:
            print("  - " + failure, flush=True)
    return 0 if CHECKS.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
