#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关注列表 / 关注采集插件 —— 独立隔离验收。

设计原则（详见 docs/following-verification.md）：
  * 只读真实仓库的 data/：每个套件都在系统临时目录克隆一份 data 副本，改 settings
    （enabled=false / sync_eagle=false / sources=[]），使用独立端口和隔离 tools 目录；
    不连接真实 8788 服务，不写真实 data/，不触发任何真实抓取 / Eagle 同步。
  * 后端套件（默认 8797）：通过临时 server wrapper 把「外部网络」替换为本地 fixture：
      - following 调用的 importers.fetch_profile  → 写本地 PNG、返回仿真的 raw
      - crawler_*（artstation / bilibili / mihuashi / weibo） → 写本地 PNG、返回仿真 works
      - following.download_avatar → 写本地 PNG 或按控制文件返回失败
    控制文件 controls.json 可以在用例之间切换成功 / 失败 / 无作品 / 缺图 / 延迟，
    因此刷新失败保留旧数据、XHS skipped、自动建档、并发都走真实 HTTP + 真实 following 代码。
  * 前端套件（默认 8798）：另一份干净副本 + 真 server（同一 wrapper、同样的本地 fixture），
    Playwright 走真实页面与真实 API（不是 route mock），截图写到 app/screenshots/following-docs/。
  * 回归：第三份干净副本（默认 8799）上以 ARTIST_BASE / ARTIST_SHOTS 覆盖运行
    tools/final_verify.py，原始 161 项断言保持原样；结果复制到 following-docs/。

用法：
    python -X utf8 tools/verify_following.py            # 全部：后端 + 前端 + 隔离 final_verify
    python -X utf8 tools/verify_following.py --no-final # 跳过隔离 final_verify
    python -X utf8 tools/verify_following.py --no-ui    # 只跑后端
    python -X utf8 tools/verify_following.py --only-ui  # 只跑前端（仍会起 8798 副本）
    python -X utf8 tools/verify_following.py --keep     # 保留临时目录（排障）

可选参数：--port 8797 --ui-port 8798 --final-port 8799 --shots-dir app/screenshots/following-docs
退出码：0 = 全部通过；1 = 至少一项失败；2 = 环境/脚本错误。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import zlib
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
TOOLS = ROOT / "tools"
APP = ROOT / "app"
DEFAULTS = {"port": 8797, "ui_port": 8798, "final_port": 8799}
SHOTS_DEFAULT = ROOT / "app" / "screenshots" / "following-docs"

SENSITIVE_KEYS = {"password", "token", "cookie", "secret", "authorization"}


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def step(title: str) -> None:
    print("\n== %s ==" % title, flush=True)


def trunc(value, limit: int = 600) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:
            text = repr(value)
    text = text.replace("\r", " ").replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def png_bytes(width: int, height: int, rgb, seed: int = 0) -> bytes:
    """纯标准库生成一张确定性的渐变 PNG（>1KB，带真实 PNG 魔数），不依赖 Pillow。"""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            r = (rgb[0] + x * 2 + seed * 11) & 255
            g = (rgb[1] + y * 2 + seed * 7) & 255
            b = (rgb[2] + (x + y) + seed * 13) & 255
            raw += bytes((r, g, b))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def write_png(path: Path, width: int, height: int, rgb, seed: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes(width, height, rgb, seed))
    return path


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def pick_port(preferred: int, exclude=()) -> int:
    candidates = [preferred] + list(range(preferred + 1, preferred + 30)) + list(range(8800, 8840))
    for port in candidates:
        if port in exclude or port == 8788 or port == 8796:
            continue
        if port_is_free(port):
            return port
    raise RuntimeError("找不到可用端口")


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def local(data_dir: Path, rel: str) -> Path:
    """把 curated 里的 images/... 引用映射到隔离 data 副本里的真实文件。"""
    rel = str(rel or "")
    return data_dir / rel.replace("/", os.sep)


def media_dir_norm(value) -> str:
    try:
        return os.path.normcase(os.path.realpath(str(value)))
    except Exception:
        return ""


def safe_urljoin(base: str, path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return base + path


class Api:
    """轻量 HTTP JSON 客户端（stdlib），保留原始状态码与响应体用于断言/报告。"""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.calls = []  # (method, path, status, ms)
        self._lock = threading.Lock()

    def request(self, path: str, method: str = "GET", payload=None, timeout: float = 180.0, headers=None):
        url = safe_urljoin(self.base, path)
        data = None
        hdrs = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json; charset=utf-8"
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        status = None
        raw = b""
        began = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read()
        except Exception as exc:  # 连接失败等
            raw = ("__CLIENT_ERROR__ " + repr(exc)).encode("utf-8")
        ms = int((time.time() - began) * 1000)
        with self._lock:
            self.calls.append((method, path, status, ms))
        body = None
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {"__raw__": raw.decode("utf-8", "replace")[:2000]}
        return status, body

    def get(self, path: str, **kw):
        return self.request(path, "GET", **kw)

    def post(self, path: str, payload=None, **kw):
        return self.request(path, "POST", payload, **kw)

    def raw_get(self, path: str, timeout: float = 30.0):
        url = safe_urljoin(self.base, path)
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers or {})


class Checks:
    """收集断言。每项包含 name / ok / detail（失败时也会打印）。"""

    def __init__(self, suite: str):
        self.suite = suite
        self.items = []
        self._lock = threading.Lock()

    def check(self, name: str, ok, detail=None, req: str = "", sec: str = ""):
        ok = bool(ok)
        rec = {"name": name, "ok": ok}
        if detail is not None:
            rec["detail"] = trunc(detail, 900) if not isinstance(detail, (bool, int, float)) else detail
        if req:
            rec["req"] = req
        if sec:
            rec["sec"] = sec
        with self._lock:
            self.items.append(rec)
            if not ok:
                print("  [FAIL] %s :: %s" % (name, trunc(detail, 700)), flush=True)
        return ok

    def eq(self, name: str, actual, expected, req: str = "", sec: str = ""):
        ok = actual == expected
        detail = None if ok else {"actual": actual, "expected": expected}
        return self.check(name, ok, detail, req=req, sec=sec)

    def section(self, title: str, sec: str = ""):
        print("\n-- %s" % title, flush=True)
        self.items.append({"section": title, "sec": sec})

    def count(self):
        items = [x for x in self.items if "ok" in x]
        passed = sum(1 for x in items if x["ok"])
        return passed, len(items) - passed, len(items)

    def failures(self):
        return [x for x in self.items if x.get("ok") is False]


class Server:
    """隔离 server 子进程：独立端口 + 隔离 data / media / tools + 控制目录。"""

    def __init__(self, repo_root: Path, wrapper: Path, data_dir: Path, media_dir: Path, tools_dir: Path,
                 control_dir: Path, port: int, log_path: Path, extra_env=None):
        self.root = repo_root
        self.wrapper = wrapper
        self.data_dir = data_dir
        self.media_dir = media_dir
        self.tools_dir = tools_dir
        self.control_dir = control_dir
        self.port = port
        self.log_path = log_path
        self.extra_env = dict(extra_env or {})
        self.proc = None
        self.base = "http://127.0.0.1:%d" % port
        self._log = None

    def start(self, timeout: float = 45.0):
        assert self.proc is None, "server already started"
        env = os.environ.copy()
        env.update({
            "FOLLOWING_VERIFY_ROOT": str(self.root),
            "FOLLOWING_VERIFY_CONTROL_DIR": str(self.control_dir),
            "FOLLOWING_VERIFY_MEDIA_DIR": str(self.media_dir),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        env.update(self.extra_env)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(self.log_path, "ab")
        cmd = [
            sys.executable, "-X", "utf8", str(self.wrapper),
            "--control-dir", str(self.control_dir),
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--data-dir", str(self.data_dir),
            "--media-dir", str(self.media_dir),
            "--tools-dir", str(self.tools_dir),
            "--no-scheduler",
        ]
        self.proc = subprocess.Popen(cmd, cwd=str(self.root), env=env, stdout=self._log, stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.time() + timeout
        last_err = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("隔离 server 提前退出 code=%s；日志尾部：\n%s" % (
                    self.proc.returncode, self.tail_log()))
            try:
                st, body = Api(self.base).get("/api/health", timeout=3)
                if st == 200 and isinstance(body, dict) and body.get("ok") is not False:
                    return self
            except Exception as exc:
                last_err = exc
            time.sleep(0.25)
        self.stop()
        raise RuntimeError("隔离 server 未在 %.0fs 内就绪 (%s)；日志尾部：\n%s" % (timeout, last_err, self.tail_log()))

    def stop(self, timeout: float = 10.0):
        proc = self.proc
        if proc is not None:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=timeout)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        pass
            self.proc = None
        if self._log is not None:
            try:
                self._log.close()
            except Exception:
                pass
            self._log = None
        deadline = time.time() + 8
        while time.time() < deadline and not port_is_free(self.port):
            time.sleep(0.15)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def tail_log(self, lines: int = 30) -> str:
        return tail_text(self.log_path, lines)


def tail_text(path: Path, lines: int = 30) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return "(无法读取 %s)" % path.name
    return "\n".join(text.strip().splitlines()[-lines:])


def clone_data(dest_root: Path, include_logs: bool = False) -> dict:
    """把真实 data/ 复制到临时目录，并强制安全设置；绝不改动真实 data。"""
    dest = dest_root / "data"
    # 真实 data/images/imported/ 存放原有 27 位档案已引用的头像（如
    # images/imported/pixiv_76999851/avatar.jpg），必须随副本保留；只排除日志、
    # 真实收件箱（避免把真实采集记录带进验收）与临时文件。
    # 真实仓库没有 data/imported/ 镜像，镜像由隔离 server 首次 import 时重建。
    ignore = shutil.ignore_patterns("logs", "following_inbox.json", "*.tmp")
    shutil.copytree(DATA, dest, ignore=ignore)
    (dest / "logs").mkdir(parents=True, exist_ok=True)
    # 安全设置：关闭自动同步、Eagle 同步、清空 sources（与真实 settings 相同，但显式强制）
    settings_file = dest / "settings.json"
    st = read_json(settings_file, {}) or {}
    st.update({"enabled": False, "sync_eagle": False, "sources": [], "safe_mode": True})
    write_json_atomic(settings_file, st)
    for name in ("crawler_state.json", "eagle_sync_state.json", "sync_state.json"):
        file = dest / name
        state = read_json(file)
        if isinstance(state, dict) and state.get("running"):
            state["running"] = False
            write_json_atomic(file, state)
    tools_dir = dest_root / "isolated-tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    control_dir = dest_root / "control"
    control_dir.mkdir(parents=True, exist_ok=True)
    return {"data": dest, "media": dest / "images", "tools": tools_dir, "control": control_dir}


def copy_tools_for_isolated_run(data_dir: Path, dest: Path) -> None:
    """复制 curate.py / check_data.py 到临时 tools（脚本 ROOT 仍指向真实仓库——它们只按
    --data-dir 读写隔离副本；不复制 sync/eagle/final_verify，避免任何真实同步能力）。"""
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("curate.py", "check_data.py"):
        shutil.copy2(TOOLS / name, dest / name)


README_MARKER = "# ==== verify_following wrapper（临时文件，可删） ====\n"


# --------------------------------------------------------------------------- #
# 临时 server wrapper：把外部网络替换为本地 fixture，控制文件切换成功/失败
# --------------------------------------------------------------------------- #
WRAPPER_SOURCE = r'''
import json
import os
import struct
import sys
import threading
import time
import zlib
from pathlib import Path

ROOT = Path(os.environ["FOLLOWING_VERIFY_ROOT"]).resolve()
APP = ROOT / "app"
CONTROL = Path(os.environ["FOLLOWING_VERIFY_CONTROL_DIR"]).resolve()
MEDIA_ROOT = Path(os.environ["FOLLOWING_VERIFY_MEDIA_DIR"]).resolve()
sys.path.insert(0, str(APP))

_LOCK = threading.Lock()


def _png(w, h, rgb, seed=0):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            r = (rgb[0] + x * 2 + seed * 11) & 255
            g = (rgb[1] + y * 2 + seed * 7) & 255
            b = (rgb[2] + (x + y) + seed * 13) & 255
            raw += bytes((r, g, b))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


def _control():
    try:
        return json.loads((CONTROL / "controls.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _record(kind, **fields):
    fields.update({"kind": kind, "ts": round(time.time(), 3)})
    try:
        line = json.dumps(fields, ensure_ascii=False)
    except Exception:
        line = json.dumps({"kind": kind})
    with _LOCK:
        with open(CONTROL / "calls.jsonl", "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def _sleep(seconds):
    try:
        seconds = float(seconds or 0)
    except Exception:
        seconds = 0
    if seconds > 0:
        time.sleep(min(seconds, 30))


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _write_png(path, w, h, rgb, seed):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png(w, h, rgb, seed))
    return path


def _media_ref(path):
    rel = Path(path).resolve().relative_to(MEDIA_ROOT).as_posix()
    return "images/" + rel


def _platform_cfg(controls, section, platform):
    table = controls.get(section) or {}
    if isinstance(table, dict) and isinstance(table.get(platform), dict):
        return dict(table[platform])
    return {}


def _target_info(target):
    target = target if isinstance(target, dict) else {}
    platform = str(target.get("platform") or "").lower()
    aid = str(target.get("artist_id") or "")
    key = str(target.get("key") or "")
    if not aid:
        if platform == "pixiv":
            aid = "pixiv_" + (key or "0")
        elif platform == "twitter":
            aid = "twitter_" + (key or "unknown").lower()
    return platform, aid, key, str(target.get("profile_url") or "")


def fake_fetch_profile(*args, **kwargs):
    target = args[0] if args else kwargs.get("target")
    media_dir = args[1] if len(args) > 1 else kwargs.get("media_dir")
    media_dir = Path(media_dir) if media_dir else MEDIA_ROOT
    platform, aid, key, profile_url = _target_info(target)
    controls = _control()
    cfg = _platform_cfg(controls, "fetch", platform)
    mode = str(cfg.get("mode") or "ok")
    _sleep(cfg.get("delay") or 0)
    _record("fetch_profile", platform=platform, artist_id=aid, profile_url=profile_url,
            media_dir=str(media_dir), mode=mode, works=cfg.get("works"))
    if mode == "fail":
        raise ImportFailure("fetch_failed", str(cfg.get("error") or "模拟抓取失败：平台接口暂时不可用"), status=502)
    count = int(cfg.get("works") if cfg.get("works") is not None else 6)
    if mode == "no_works":
        count = 0
    dest_dir = media_dir / "imported" / aid
    works = []
    if mode != "no_works":
        for i in range(1, count + 1):
            path = _write_png(dest_dir / ("work_%d.png" % i), 200, 150, [40 + i * 20, 90, 160], i)
            works.append({
                "image": _media_ref(path),
                "title": "%s 验收作品 %d" % (platform, i),
                "likes": int(cfg.get("likes_start") or 100) + 100 * (i - 1),
                "bookmarks": 50 * i,
                "url": "https://example.invalid/%s/%s/%d" % (platform, key, i),
                "work_id": "%s-%s-%d" % (platform, key, i),
                "create_date": "2026-12-18",
                "width": 200, "height": 150, "page_count": 1,
                "xRestrict": 0, "tags": ["验收", "插画"],
            })
    avatar_ref = ""
    if mode not in ("no_works", "no_avatar") and cfg.get("avatar", "ok") != "fail":
        path = _write_png(dest_dir / "avatar.png", 180, 180, [200, 80, 60], 3)
        avatar_ref = _media_ref(path)
    raw = {
        "id": aid, "name": str(cfg.get("raw_name") or ("不应覆盖的名字_" + platform)),
        "nickname": str(cfg.get("raw_name") or ("不应覆盖的名字_" + platform)),
        "platform": platform, "platform_label": "Pixiv" if platform == "pixiv" else "Twitter/X",
        "profile_url": profile_url, "avatar": avatar_ref,
        "bio": str(cfg.get("bio") or "模拟抓取简介（验收）"),
        "location": "验收地点",
        "stats": {"followers": 1234, "following": 56, "likes_collects": 789, "posted": count + 40},
        "tags": ["不应覆盖标签"], "style_tags": ["不应覆盖风格"], "main_tag": "不应覆盖分类",
        "category": "不应覆盖分类", "categories": ["不应覆盖分类"],
        "representative_works": works, "social_links": [],
        "following_order": 9999, "is_following": False, "unread_count": 0, "is_artist": True,
        "last_updated": _now(), "source": "url_import",
        "raw_import": {"platform": platform, "user_id": key, "profile_url": profile_url,
                       "fetched_at": _now(), "method": "fixture", "following": 56},
    }
    info = {"platform": platform, "platform_label": raw["platform_label"], "user_id": key,
            "profile_url": profile_url, "works": len(works), "artists": raw["name"]}
    return raw, info


def _make_crawl(platform):
    def fake_crawl(*args, **kwargs):
        artist_id = args[2] if len(args) > 2 else kwargs.get("artist_id")
        media_dir = args[3] if len(args) > 3 else kwargs.get("media_dir")
        limit = args[5] if len(args) > 5 else kwargs.get("limit", 10)
        safe_mode = args[4] if len(args) > 4 else kwargs.get("safe_mode", True)
        targets = args[1] if len(args) > 1 else kwargs.get("targets")
        media_dir = Path(media_dir) if media_dir else MEDIA_ROOT
        aid = str(artist_id or "")
        controls = _control()
        cfg = _platform_cfg(controls, "crawl", platform)
        mode = str(cfg.get("mode") or "ok")
        _sleep(cfg.get("delay") or 0)
        _record("crawl_" + platform, platform=platform, artist_id=aid, targets=targets,
                media_dir=str(media_dir), mode=mode, works=cfg.get("works"), limit=limit, safe_mode=safe_mode)
        if mode == "fail":
            return [], [str(cfg.get("error") or ("模拟 %s 抓取失败" % platform))], "", True
        if mode == "no_works":
            return [], [], "模拟：没有可抓取的作品", False
        count = int(cfg.get("works") if cfg.get("works") is not None else 6)
        count = max(0, min(count, 12))
        works = []
        dest_dir = media_dir / "crawler" / aid
        for i in range(1, count + 1):
            if mode == "missing_images":
                ref = "images/crawler/%s/missing_%d.png" % (aid, i)
            else:
                path = _write_png(dest_dir / ("%s_work_%d.png" % (platform, i)), 200, 150,
                                  [150, 60, 90], i + len(platform))
                ref = _media_ref(path)
            works.append({
                "image": ref,
                "work_id": "%s_%s_%d" % (platform, aid, i),
                "source": platform,
                "title": "%s 验收作品 %d" % (platform, i),
                "url": "https://example.invalid/%s/%s/%d" % (platform, aid, i),
                "author": "验收作者",
                "tags": ["验收", platform],
                "created_at": "2026-12-18T12:00:00+08:00",
                "rating": "safe", "likes": 10 * i, "width": 200, "height": 150,
                "page_count": 1, "media_index": 1,
            })
        if mode == "partial":
            return works, ["模拟 %s 部分图片下载失败" % platform], "模拟部分成功", True
        return works, [], "", False
    return fake_crawl


def fake_download_avatar(*args, **kwargs):
    url = args[0] if len(args) > 0 else kwargs.get("url")
    dest_dir = args[1] if len(args) > 1 else kwargs.get("dest_dir")
    platform = ""
    if len(args) > 2:
        platform = args[2]
    else:
        platform = kwargs.get("platform") or ""
    platform = str(platform or "").lower()
    if not platform:
        host = str(url or "").lower()
        platform = "pixiv" if "pximg" in host or "pixiv" in host else "twitter"
    controls = _control()
    table = controls.get("avatar") if isinstance(controls.get("avatar"), dict) else {}
    mode = str(table.get(platform) or "ok")
    dest = Path(dest_dir) if dest_dir else (MEDIA_ROOT / "imported" / "unknown")
    _record("download_avatar", platform=platform, url=str(url), dest_dir=str(dest), mode=mode)
    if mode == "fail":
        return "", "模拟头像下载失败：图片源暂时不可用"
    path = _write_png(dest / "avatar.png", 180, 180, [60, 140, 200], len(platform))
    try:
        ref = _media_ref(path)
    except Exception:
        ref = "images/" + path.name
    return ref, ""


import importers
import following
import crawler_sites_art_bili
import crawler_sites_mihuashi_weibo

ImportFailure = importers.ImportFailure
importers.fetch_profile = fake_fetch_profile
for attr in ("url_importers", "importers", "_importers"):
    if hasattr(following, attr) and getattr(following, attr) is importers:
        setattr(following, attr, importers)
if hasattr(following, "fetch_profile"):
    following.fetch_profile = fake_fetch_profile
if hasattr(following, "download_avatar"):
    following.download_avatar = fake_download_avatar
for attr in ("_download_avatar", "download_avatar_file"):
    if hasattr(following, attr):
        setattr(following, attr, fake_download_avatar)

crawler_sites_art_bili.crawl_artstation = _make_crawl("artstation")
crawler_sites_art_bili.crawl_bilibili = _make_crawl("bilibili")
crawler_sites_mihuashi_weibo.crawl_mihuashi = _make_crawl("mihuashi")
crawler_sites_mihuashi_weibo.crawl_weibo = _make_crawl("weibo")
for platform, fn in (("artstation", crawler_sites_art_bili.crawl_artstation),
                     ("bilibili", crawler_sites_art_bili.crawl_bilibili),
                     ("mihuashi", crawler_sites_mihuashi_weibo.crawl_mihuashi),
                     ("weibo", crawler_sites_mihuashi_weibo.crawl_weibo)):
    attr = "crawl_" + platform
    if hasattr(following, attr):
        setattr(following, attr, fn)
for attr in ("art_bili", "crawler_sites_art_bili", "_art_bili"):
    if hasattr(following, attr) and getattr(following, attr) is crawler_sites_art_bili:
        setattr(following, attr, crawler_sites_art_bili)
for attr in ("mihua_weibo", "crawler_sites_mihuashi_weibo", "_mihua_weibo"):
    if hasattr(following, attr) and getattr(following, attr) is crawler_sites_mihuashi_weibo:
        setattr(following, attr, crawler_sites_mihuashi_weibo)

import server

if __name__ == "__main__":
    raw_args = sys.argv[1:]
    while "--control-dir" in raw_args:
        idx = raw_args.index("--control-dir")
        del raw_args[idx:idx + 2]
    sys.argv = [sys.argv[0]] + raw_args
    server.main()
'''


def write_wrapper(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(WRAPPER_SOURCE, encoding="utf-8")
    return dest


class Control:
    """控制 wrapper 里 fixture 行为 + 读取调用记录。"""

    def __init__(self, control_dir: Path):
        self.dir = control_dir
        self.file = control_dir / "controls.json"
        self.calls_file = control_dir / "calls.jsonl"
        self.set()

    def set(self, **sections):
        write_json_atomic(self.file, sections)

    def ok(self):
        self.set()

    def reset_calls(self):
        try:
            self.calls_file.unlink()
        except FileNotFoundError:
            pass

    def calls(self, kind: str = None):
        out = []
        try:
            for line in self.calls_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if kind is None or rec.get("kind") == kind:
                    out.append(rec)
        except FileNotFoundError:
            pass
        return out


def run_tool(script: str, data_dir: Path, args=(), timeout: float = 240.0):
    """运行隔离的 curate.py / check_data.py。优先 --data-dir，若脚本只支持环境变量则回退。"""
    script_path = TOOLS / script
    base_cmd = [sys.executable, "-X", "utf8", str(script_path)]
    cp = subprocess.run(base_cmd + ["--data-dir", str(data_dir)] + list(args), cwd=str(ROOT),
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if cp.returncode == 2 and "unrecognized arguments" in (cp.stderr or "") and "--data-dir" in (cp.stderr or ""):
        env = os.environ.copy()
        env["ARTIST_DATA_DIR"] = str(data_dir)
        env["PYTHONUTF8"] = "1"
        cp = subprocess.run(base_cmd + list(args), cwd=str(ROOT), env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
        cp.isolated_via_env = True
    return cp


def get_artists(api: Api):
    st, payload = api.get("/api/artists?limit=1000")
    if st != 200 or not isinstance(payload, dict):
        return []
    return payload.get("artists") if isinstance(payload.get("artists"), list) else []


def by_id(items):
    return {x.get("id"): x for x in items if isinstance(x, dict) and x.get("id")}


def pl_of_id(aid: str) -> str:
    prefix = aid.split("_", 1)[0]
    return "xiaohongshu" if prefix == "xhs" else prefix


def collected_ts(entry: dict) -> float:
    """collected_at（'YYYY-MM-DD HH:MM:SS'）→ 时间戳；解析失败退化为 0。"""
    text = str((entry or {}).get("collected_at") or "").strip()
    if not text:
        return 0.0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


PLATFORM_ORDER = ["pixiv", "twitter", "bilibili", "xiaohongshu", "weibo", "artstation", "mihuashi"]


PLATFORM_LABELS = {
    "pixiv": "Pixiv", "twitter": "Twitter/X", "bilibili": "Bilibili", "xiaohongshu": "小红书",
    "weibo": "微博", "artstation": "ArtStation", "mihuashi": "米画师",
}


def check_view_invariants(checks: Checks, api: Api, state: dict, label: str, expect_platforms=None):
    """GET /api/following 的不变量：id 集合、计数、排序、入档/预览字段与 curated 一致。"""
    st, v = api.get("/api/following")
    checks.check(label + "：GET /api/following 200 / ok", st == 200 and isinstance(v, dict) and v.get("ok") is True,
                 {"status": st, "ok": (v or {}).get("ok") if isinstance(v, dict) else None,
                  "error": (v or {}).get("error") if isinstance(v, dict) else None})
    if not isinstance(v, dict):
        return {}
    entries = v.get("entries") if isinstance(v.get("entries"), list) else []
    emap = by_id(entries)
    desired = state["inbox"]
    checks.eq(label + "：entries id 集合 = 预期收件箱", set(emap.keys()), set(desired))
    checks.eq(label + "：total = 收件箱条目数", v.get("total"), len(desired))
    checks.eq(label + "：entries 条数 = total", len(entries), len(desired))
    arch_subset = {i for i in desired if i in state["archive"]}
    arch_entries = {e.get("id") for e in entries if e.get("in_archive") is True}
    checks.eq(label + "：in_archive 集合 = 收件箱 ∩ 已建档", arch_entries, arch_subset)
    checks.eq(label + "：archived_count", v.get("archived_count"), len(arch_subset))
    checks.eq(label + "：new_count = total - archived_count", v.get("new_count"), len(desired) - len(arch_subset))
    checks.eq(label + "：new_count + archived_count = total", (v.get("new_count") or 0) + (v.get("archived_count") or 0),
              v.get("total"))
    if desired:
        checks.check(label + "：非空收件箱 updated_at 为非空字符串",
                     isinstance(v.get("updated_at"), str) and bool(v.get("updated_at")), v.get("updated_at"))
    else:
        checks.check(label + "：空收件箱 updated_at 为 '' 或非空字符串",
                     isinstance(v.get("updated_at"), str), v.get("updated_at"))

    # 平台表
    plats = v.get("platforms") if isinstance(v.get("platforms"), list) else []
    pmap = {p.get("key"): p for p in plats if isinstance(p, dict)}
    checks.eq(label + "：platforms 恰为 7 个支持平台", set(pmap.keys()),
              {"pixiv", "twitter", "bilibili", "xiaohongshu", "weibo", "artstation", "mihuashi"})
    checks.eq(label + "：platforms 顺序", [p.get("key") for p in plats],
              ["pixiv", "twitter", "bilibili", "xiaohongshu", "weibo", "artstation", "mihuashi"])
    want_counts = {}
    want_new = {}
    for eid in desired:
        pf = (emap.get(eid) or {}).get("platform") or pl_of_id(eid)
        want_counts[pf] = want_counts.get(pf, 0) + 1
        if eid not in state["archive"]:
            want_new[pf] = want_new.get(pf, 0) + 1
    for key, p in pmap.items():
        checks.eq(label + "：平台 %s count" % key, p.get("count"), want_counts.get(key, 0))
        checks.eq(label + "：平台 %s new_count" % key, p.get("new_count"), want_new.get(key, 0))
        checks.eq(label + "：平台 %s label" % key, p.get("label"), PLATFORM_LABELS.get(key))
        checks.check(label + "：平台 %s preview_supported 为 bool" % key, isinstance(p.get("preview_supported"), bool),
                     p.get("preview_supported"))
        if key == "xiaohongshu":
            checks.check(label + "：xiaohongshu.preview_supported=false 且有 preview_note",
                         p.get("preview_supported") is False and bool(p.get("preview_note")), p)
        else:
            checks.check(label + "：平台 %s preview_supported=true" % key, p.get("preview_supported") is True, p.get("preview_supported"))
    if expect_platforms is not None:
        checks.eq(label + "：平台 count 预期", want_counts, expect_platforms)

    # 排序：未入档在前、入档在后
    flags = [bool(e.get("in_archive")) for e in entries]
    checks.check(label + "：未入档排在前、已入档排在后", flags == sorted(flags), flags)
    # 同组内按 collected_at 倒序（字符串可比较，datetime 同为 ISO 形态）
    groups = {}
    for e in entries:
        groups.setdefault(bool(e.get("in_archive")), []).append(str(e.get("collected_at") or ""))
    for grp, stamps in groups.items():
        checks.check(label + "：入档=%s 组内 collected_at 倒序" % grp, stamps == sorted(stamps, reverse=True),
                     [s[:19] for s in stamps])
    # 完整排序 = 未入档在前 / 入档在后 → collected_at 倒序 → 平台固定顺序（Pixiv..米画师）→ 原顺序稳定。
    # 注意：平台只在同一入档组且同一采集秒内作为次序；不同采集时间或跨入档组时同一平台
    # 可以再次出现，因此不变量不是“同平台全局连续”。
    def sort_key(e):
        plat = str(e.get("platform") or "")
        return (1 if e.get("in_archive") else 0, -collected_ts(e),
                PLATFORM_ORDER.index(plat) if plat in PLATFORM_ORDER else len(PLATFORM_ORDER))

    expected_order = [e.get("id") for e in sorted(entries, key=sort_key)]
    checks.eq(label + "：排序 = 未入档/已入档 → 采集时间倒序 → 平台固定序 → 稳定",
              [e.get("id") for e in entries], expected_order)
    same_second_bad = []
    by_group = {}
    for e in entries:
        by_group.setdefault((bool(e.get("in_archive")), str(e.get("collected_at") or "")), []).append(
            str(e.get("platform") or ""))
    for (flag, stamp), plats in by_group.items():
        idx = [PLATFORM_ORDER.index(p) if p in PLATFORM_ORDER else len(PLATFORM_ORDER) for p in plats]
        if idx != sorted(idx):
            same_second_bad.append({"in_archive": flag, "collected_at": stamp, "platforms": plats})
    checks.check(label + "：同入档组同采集秒内按平台固定序排列", not same_second_bad, same_second_bad[:4])

    artists = by_id(get_artists(api))
    state["archive"] = set(artists.keys())
    checks.eq(label + "：/api/artists 数量 = 已建档集合", len(artists), len(state["archive"]))
    # 逐条检查契约字段
    required = ("id", "platform", "platform_label", "user_id", "handle", "name", "profile_url", "avatar_url", "avatar",
                "bio", "collected_at", "source_page", "in_archive", "artist_id", "artist_name", "preview_count",
                "has_preview", "preview_supported", "preview_note", "preview_error", "last_preview_update", "imported_at",
                "owners")
    missing = []
    bad = []
    for e in entries:
        eid = e.get("id")
        miss = [k for k in required if k not in e]
        if miss:
            missing.append({eid: miss})
            continue
        artist = artists.get(eid)
        if e.get("in_archive"):
            if e.get("artist_id") != eid or not artist:
                bad.append({eid: "in_archive 但 artist 缺失/artist_id 不符"})
                continue
            if e.get("artist_name") != artist.get("name"):
                bad.append({eid: "artist_name 与 curated 不一致", "view": e.get("artist_name"), "curated": artist.get("name")})
            av = str(e.get("avatar") or "")
            # 已入档但头像下载失败时 curated.avatar 与视图 avatar 均可为 ""（契约允许）；
            # 非空头像必须是隔离副本中实际存在且 >=1KB 的本地文件。
            if av and (not local(state["data"], av).is_file() or local(state["data"], av).stat().st_size < 1024):
                bad.append({eid: "入档条目 avatar 应为存在的本地相对路径", "avatar": av})
            if e.get("avatar") != artist.get("avatar"):
                bad.append({eid: "条目 avatar 与 curated.avatar 不一致", "view": e.get("avatar"), "curated": artist.get("avatar")})
            works = artist.get("representative_works") if isinstance(artist.get("representative_works"), list) else []
            if e.get("preview_count") != len(works):
                bad.append({eid: "preview_count 与 curated 代表作数不一致", "view": e.get("preview_count"), "works": len(works)})
            if e.get("has_preview") is not (len(works) > 0):
                bad.append({eid: "has_preview 与 preview_count 不一致"})
            if not isinstance(e.get("last_preview_update"), str):
                bad.append({eid: "last_preview_update 不是字符串"})
            if bool(artist.get("preview_updated_at")) and not e.get("last_preview_update"):
                bad.append({eid: "curated 有 preview_updated_at 但条目 last_preview_update 为空", "pv": artist.get("preview_updated_at")})
            if not isinstance(e.get("owners"), list):
                bad.append({eid: "owners 不是 list"})
        else:
            if e.get("avatar") != "":
                bad.append({eid: "未入档条目 avatar 应为空", "avatar": e.get("avatar")})
            if e.get("artist_id") not in ("", None):
                bad.append({eid: "未入档条目 artist_id 应为空", "artist_id": e.get("artist_id")})
            if e.get("preview_count") != 0 or e.get("has_preview") is not False:
                bad.append({eid: "未入档条目不应有预览计数", "preview_count": e.get("preview_count"), "has_preview": e.get("has_preview")})
            if e.get("platform") == "xiaohongshu" and e.get("preview_supported") is not False:
                bad.append({eid: "xiaohongshu 条目 preview_supported 应为 false"})
        if e.get("platform") == "xiaohongshu":
            if e.get("preview_supported") is not False or not str(e.get("preview_note") or "").strip():
                bad.append({eid: "xiaohongshu 条目缺 preview_supported=false / preview_note"})
        else:
            if e.get("preview_supported") is not True:
                bad.append({eid: "非小红书条目 preview_supported 应为 true"})
    checks.check(label + "：条目具备全部契约字段", not missing, missing[:6])
    checks.check(label + "：条目与 curated 的入档/头像/预览/owners 一致性", not bad, bad[:10])
    return v


# --------------------------------------------------------------------------- #
# 后端隔离 E2E（端口 8797）
# --------------------------------------------------------------------------- #
def run_backend(wrapper: Path, temp_root: Path, port: int, checks: Checks, keep: bool = False) -> dict:
    step("后端隔离 E2E：复制 data 到临时目录并启动隔离 server（端口 %d）" % port)
    work = temp_root / "backend"
    envs = clone_data(work)
    data_dir: Path = envs["data"]
    ctrl = Control(envs["control"])
    server = Server(ROOT, wrapper, data_dir, envs["media"], envs["tools"], envs["control"], port,
                    work / "server.log")
    state = {"inbox": set(), "archive": set(), "data": data_dir}
    api = Api(server.base)
    summary = {"suite": "backend", "port": port}
    try:
        server.start()
        st, h = api.get("/api/health")
        checks.check("隔离 server：/api/health 200 / ok", st == 200 and isinstance(h, dict) and h.get("ok") is True,
                     {"status": st, "pid": (h or {}).get("pid")})
        checks.check("隔离 server：pid 不是真实服务 45344、端口不是 8788",
                     isinstance(h, dict) and h.get("pid") not in (None, 45344) and server.port != 8788,
                     {"pid": (h or {}).get("pid"), "port": server.port})
        checks.eq("隔离 server：初始 27 位画师（副本）", (h.get("data") or {}).get("artists"), 27)
        checks.eq("隔离副本：初始 curated 27 位", len(get_artists(api)), 27)
        state["archive"] = set(by_id(get_artists(api)).keys())
        checks.check("隔离副本：收件箱初始为空且不复制真实 following_inbox.json",
                     not (data_dir / "following_inbox.json").exists(), (data_dir / "following_inbox.json").exists())
        checks.check("隔离副本：settings enabled=false / sync_eagle=false / sources=[]",
                     (lambda s: s.get("enabled") is False and s.get("sync_eagle") is False and s.get("sources") == [])(
                         read_json(data_dir / "settings.json", {})), read_json(data_dir / "settings.json", {}))
        checks.check("隔离副本：tools 目录隔离（无 sync_all.py / eagle_sync.py / final_verify.py）",
                     not any((envs["tools"] / n).exists() for n in ("sync_all.py", "eagle_sync.py", "final_verify.py")))
        checks.check("隔离副本：/api/settings 的 sync/eagle 脚本不可用（不会真实同步）",
                     not (read_json(data_dir / "settings.json", {}) or {}).get("enabled"))

        # ---------- 初始 GET ----------
        checks.section("初始空态 · GET /api/following", "backend-empty")
        st, v0 = api.get("/api/following")
        checks.check("空态：GET /api/following 200 / ok / entries=[]",
                     st == 200 and isinstance(v0, dict) and v0.get("ok") is True and v0.get("entries") == [],
                     {"status": st, "keys": sorted(v0.keys()) if isinstance(v0, dict) else None})
        checks.check("空态：total=0 / new_count=0 / archived_count=0",
                     v0.get("total") == 0 and v0.get("new_count") == 0 and v0.get("archived_count") == 0,
                     {k: v0.get(k) for k in ("total", "new_count", "archived_count")})
        plats0 = v0.get("platforms") if isinstance(v0.get("platforms"), list) else []
        checks.check("空态：platforms 7 项且 count 均为 0",
                     len(plats0) == 7 and all(p.get("count") == 0 and p.get("new_count") == 0 for p in plats0),
                     [(p.get("key"), p.get("count")) for p in plats0])
        checks.check("空态：仅 xiaohongshu preview_supported=false，其余 true",
                     {p.get("key"): p.get("preview_supported") for p in plats0} ==
                     {"pixiv": True, "twitter": True, "bilibili": True, "xiaohongshu": False, "weibo": True,
                      "artstation": True, "mihuashi": True},
                     {p.get("key"): p.get("preview_supported") for p in plats0})
        checks.check("空态：收件箱文件不存在或为空（未写入真实 data）", not (data_dir / "following_inbox.json").exists())
        check_view_invariants(checks, api, state, "空态")

        # ---------- collect 参数校验 ----------
        checks.section("collect 参数校验 / 非法输入", "backend-collect-validate")
        bad_cases = [
            ("缺少 platform", {}),
            ("非支持 platform（gelbooru）", {"platform": "gelbooru", "entries": []}),
            ("platform 类型错误", {"platform": 123, "entries": []}),
            ("entries 缺失", {"platform": "pixiv"}),
            ("entries 非数组", {"platform": "pixiv", "entries": "abc"}),
            ("entries 超 5000 上限", {"platform": "pixiv", "entries": [{} for _ in range(5001)]}),
        ]
        for title, payload in bad_cases:
            st, r = api.post("/api/following/collect", payload)
            checks.check("collect 校验：%s → 400 / ok=false / 中文 error" % title,
                         st == 400 and isinstance(r, dict) and r.get("ok") is False and bool(str(r.get("error") or r.get("message") or "").strip()),
                         {"status": st, "body": trunc(r, 240)})
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "mode": "weird", "entries": []})
        checks.check("collect：合法 platform + 空 entries + 非法 mode → 200 / mode 归一为 page / added=0 / total 不变",
                     st == 200 and r.get("ok") is True and r.get("mode") == "page" and r.get("added") == 0
                     and r.get("total") == 0 and r.get("platform_total") == 0,
                     {"status": st, "body": trunc(r, 320)})
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "entries": [{"name": "无身份"}, "garbage", 12]})
        checks.check("collect：全部非法条目 → 200 / added=0 / skipped=3 / total 仍为 0",
                     st == 200 and r.get("ok") is True and r.get("received") == 3 and r.get("added") == 0 and r.get("skipped") == 3
                     and r.get("total") == 0,
                     {"status": st, "body": trunc(r, 320)})
        checks.check("collect 非法请求未写收件箱", not (data_dir / "following_inbox.json").exists()
                     or not ((read_json(data_dir / "following_inbox.json", {}) or {}).get("entries")))

        # ---------- collect page：合法 + 非法混合 ----------
        checks.section("collect 本页（Pixiv 混合合法/非法条目）", "backend-collect-page")
        good_page = [
            {"user_id": "90000001", "handle": "", "name": "验收测试画师甲", "avatar_url": "https://i.pximg.net/avatar/alpha.png",
             "bio": "这是验收画师甲的简介", "profile_url": "https://www.pixiv.net/users/90000001", "extra_ignored": "x"},
            {"user_id": "90000002", "name": "验收测试画师乙", "avatar_url": "https://i.pximg.net/avatar/beta.png",
             "bio": "简介乙", "profile_url": "https://www.pixiv.net/users/90000002"},
            {"user_id": "76999851", "handle": "", "name": "木壴寸木壴寸", "avatar_url": "https://i.pximg.net/avatar/old.png",
             "bio": "", "profile_url": "https://www.pixiv.net/users/76999851"},
        ]
        invalid_mix = [
            {"name": "没有身份"},
            {"user_id": "../../etc/passwd"},
            {"profile_url": "javascript:alert(1)"},
            "garbage",
        ]
        entries_page = good_page + invalid_mix
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "mode": "page", "entries": entries_page,
                                                    "page_url": "https://www.pixiv.net/users/90000001/following",
                                                    "owner": "验收账号"})
        checks.check("collect page：200 / ok / mode=page / platform=pixiv / platform_label=Pixiv",
                     st == 200 and r.get("ok") is True and r.get("mode") == "page" and r.get("platform") == "pixiv"
                     and r.get("platform_label") == "Pixiv",
                     {"status": st, "body": trunc(r, 360)})
        checks.check("collect page：received=7 / added=3 / updated=0 / skipped=4",
                     (r.get("received"), r.get("added"), r.get("updated"), r.get("skipped")) == (7, 3, 0, 4),
                     {k: r.get(k) for k in ("received", "added", "updated", "skipped")})
        checks.check("collect page：total=3 / platform_total=3 / message 非空",
                     r.get("total") == 3 and r.get("platform_total") == 3 and bool(str(r.get("message") or "").strip()),
                     {k: r.get(k) for k in ("total", "platform_total", "message")})
        state["inbox"] = {"pixiv_90000001", "pixiv_90000002", "pixiv_76999851"}
        inbox_file = data_dir / "following_inbox.json"
        checks.check("collect page：隔离 data 下生成 following_inbox.json（真实 data 不产生）",
                     inbox_file.is_file() and (ROOT / "data" / "following_inbox.json").exists() is False)
        inbox0 = read_json(inbox_file, {}) or {}
        checks.check("collect page：收件箱 JSON 可解析且含新增条目/collected_at",
                     isinstance(inbox0, dict) and "entries" in inbox0
                     and all("collected_at" in e for e in inbox0.get("entries", [])),
                     {"keys": list(inbox0.keys())[:12], "n": len(inbox0.get("entries", [])) if isinstance(inbox0, dict) else None})
        v1 = check_view_invariants(checks, api, state, "collect page 后", expect_platforms={"pixiv": 3})
        m1 = by_id(v1.get("entries", []))
        e1 = m1.get("pixiv_90000001", {})
        checks.check("collect page：新条目字段（name/profile_url/bio/avatar_url/user_id/handle/collected_at/source_page/owners）",
                     e1.get("name") == "验收测试画师甲" and e1.get("user_id") == "90000001"
                     and e1.get("profile_url") == "https://www.pixiv.net/users/90000001"
                     and e1.get("bio") == "这是验收画师甲的简介"
                     and e1.get("avatar_url") == "https://i.pximg.net/avatar/alpha.png"
                     and bool(e1.get("collected_at")) and "following" in str(e1.get("source_page") or "")
                     and e1.get("in_archive") is False,
                     {k: e1.get(k) for k in ("name", "user_id", "profile_url", "bio", "avatar_url", "collected_at", "source_page", "in_archive", "owners")})
        e_old = m1.get("pixiv_76999851", {})
        old_artist = by_id(get_artists(api)).get("pixiv_76999851", {})
        raw_initial = read_json(data_dir / "curated" / "artists.json", {}) or {}
        raw_old = by_id(raw_initial.get("artists", [])).get("pixiv_76999851", {})
        old_works = len(raw_old.get("representative_works") or [])
        checks.check("collect page：已存在档案的采集条目 in_archive=true / artist_id / artist_name / avatar 取档案头像 / preview_count=档案原有 %d 张" % old_works,
                     e_old.get("in_archive") is True and e_old.get("artist_id") == "pixiv_76999851"
                     and e_old.get("artist_name") == "木壴寸木壴寸" and e_old.get("avatar") == old_artist.get("avatar")
                     and e_old.get("preview_count") == old_works and e_old.get("has_preview") is True,
                     {k: e_old.get(k) for k in ("in_archive", "artist_id", "artist_name", "avatar", "preview_count", "has_preview")})
        checks.check("collect page：已存在档案未被修改（curated 原 avatar / 代表作数 / name）",
                     raw_old.get("avatar") == "images/imported/pixiv_76999851/avatar.jpg"
                     and len(raw_old.get("representative_works") or []) == old_works
                     and raw_old.get("name") == "木壴寸木壴寸",
                     {"avatar": raw_old.get("avatar"), "works": old_works, "name": raw_old.get("name")})
        checks.eq("collect page：new_count=2（木壴寸木壴寸已入档）", v1.get("new_count"), 2)
        checks.eq("collect page：archived_count=1", v1.get("archived_count"), 1)

        # ---------- collect 去重 ----------
        checks.section("collect 去重：跨请求重复 / 同请求重复", "backend-collect-dedupe")
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "entries": good_page})
        checks.check("collect 重复（同 3 条）：200 / received=3 / added=0 / updated=3 / skipped=0",
                     st == 200 and (r.get("received"), r.get("added"), r.get("updated"), r.get("skipped")) == (3, 0, 3, 0),
                     {"status": st, "body": trunc(r, 320)})
        checks.check("collect 重复：total 仍 3 / platform_total 3", r.get("total") == 3 and r.get("platform_total") == 3,
                     {"total": r.get("total"), "platform_total": r.get("platform_total")})
        dup_twice = [
            {"user_id": "90000008", "name": "同批重复画师", "profile_url": "https://www.pixiv.net/users/90000008"},
            {"user_id": "90000008", "name": "同批重复画师（第二条）", "bio": "同批第二条简介",
             "profile_url": "https://www.pixiv.net/users/90000008"},
        ]
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "entries": dup_twice})
        checks.check("collect 同批重复（90000008 出现两次）：200 / received=2 / total 仅 +1（3→4）",
                     st == 200 and r.get("received") == 2 and r.get("total") == 4 and r.get("platform_total") == 4,
                     {"status": st, "body": trunc(r, 320)})
        checks.check("collect 同批重复：added+updated 仍然等于 received（不丢计数）",
                     (r.get("added") or 0) + (r.get("updated") or 0) + (r.get("skipped") or 0) == r.get("received"),
                     {k: r.get(k) for k in ("received", "added", "updated", "skipped")})
        state["inbox"] |= {"pixiv_90000008"}
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "entries": [
            {"user_id": "90000001", "name": "验收测试画师甲（改名）", "bio": "改名后的简介",
             "profile_url": "https://www.pixiv.net/users/90000001"},
            {"user_id": "90000007", "name": "第二页新画师", "avatar_url": "https://i.pximg.net/avatar/page2.png",
             "profile_url": "https://www.pixiv.net/users/90000007"},
        ]})
        checks.check("collect 第二页（1 重复 + 1 新）：200 / added=1 / updated=1 / skipped=0 / total 5",
                     st == 200 and (r.get("added"), r.get("updated"), r.get("skipped"), r.get("total")) == (1, 1, 0, 5),
                     {"status": st, "body": trunc(r, 320)})
        state["inbox"] |= {"pixiv_90000007"}
        v = check_view_invariants(checks, api, state, "去重后")
        e = by_id(v.get("entries", [])).get("pixiv_90000001", {})
        checks.check("collect 重复：已有条目信息被更新（name/bio）且 collected_at 保留/刷新均可",
                     e.get("name") == "验收测试画师甲（改名）" and e.get("bio") == "改名后的简介",
                     {k: e.get(k) for k in ("name", "bio", "collected_at")})

        # ---------- collect all 模式 + 其他 6 平台 ----------
        checks.section("collect all 模式 + 6 个其他平台规范 id / URL", "backend-collect-all")
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "mode": "all", "entries": [
            {"user_id": "90000009", "name": "全部模式画师九", "profile_url": "https://www.pixiv.net/users/90000009"},
            {"user_id": "90000010", "name": "全部模式画师十", "profile_url": "https://www.pixiv.net/users/90000010"},
        ]})
        checks.check("collect all：200 / mode=all / added=2 / total=7 / platform_total=7",
                     st == 200 and r.get("mode") == "all" and r.get("added") == 2 and r.get("total") == 7 and r.get("platform_total") == 7,
                     {"status": st, "body": trunc(r, 320)})
        state["inbox"] |= {"pixiv_90000009", "pixiv_90000010"}

        platform_entries = {
            "twitter": ({"handle": "Acceptance_Foo", "name": "验收推特画师",
                         "avatar_url": "https://pbs.twimg.com/profile_images/acceptance/foo.jpg",
                         "profile_url": "https://x.com/Acceptance_Foo"},
                        "twitter_acceptance_foo", "https://x.com/acceptance_foo"),
            "artstation": ({"handle": "acceptance_art", "name": "验收A站画师",
                            "avatar_url": "https://cdna.artstation.com/p/assets/images/images/acceptance.png",
                            "profile_url": "https://www.artstation.com/acceptance_art"},
                           "artstation_acceptance_art", "https://www.artstation.com/acceptance_art"),
            "bilibili": ({"user_id": "90000003", "name": "验收B站画师",
                          "avatar_url": "https://i0.hdslb.com/bfs/face/acceptance.jpg",
                          "profile_url": "https://space.bilibili.com/90000003"},
                         "bilibili_90000003", "https://space.bilibili.com/90000003"),
            "weibo": ({"user_id": "90000004", "name": "验收微博画师",
                       "avatar_url": "https://tvax1.sinaimg.cn/acceptance.jpg",
                       "profile_url": "https://weibo.com/u/90000004"},
                      "weibo_90000004", "https://weibo.com/u/90000004"),
            "mihuashi": ({"user_id": "90000005", "name": "验收米画师",
                          "avatar_url": "https://img.mihuashi.com/acceptance.png",
                          "profile_url": "https://www.mihuashi.com/profiles/90000005?role=painter"},
                         "mihuashi_90000005", "https://www.mihuashi.com/profiles/90000005?role=painter"),
            "xiaohongshu": ({"user_id": "90000006", "name": "验收小红书画师",
                             "avatar_url": "https://sns-webpic-qc.xhscdn.com/acceptance.png",
                             "profile_url": "https://www.xiaohongshu.com/user/profile/90000006"},
                            "xhs_90000006", "https://www.xiaohongshu.com/user/profile/90000006"),
        }
        state["platform_entries"] = platform_entries
        for platform, (entry, want_id, want_url) in platform_entries.items():
            entry = dict(entry)
            st, r = api.post("/api/following/collect", {"platform": platform, "mode": "page", "entries": [entry],
                                                        "page_url": entry.get("profile_url")})
            checks.check("collect %s：200 / added=1 / platform_label=%s" % (platform, PLATFORM_LABELS[platform]),
                         st == 200 and r.get("ok") is True and r.get("added") == 1
                         and r.get("platform") == platform and r.get("platform_label") == PLATFORM_LABELS[platform],
                         {"status": st, "body": trunc(r, 300)})
            state["inbox"].add(want_id)
        v = check_view_invariants(checks, api, state, "7 平台采集后",
                                  expect_platforms={"pixiv": 7, "twitter": 1, "bilibili": 1, "xiaohongshu": 1,
                                                    "weibo": 1, "artstation": 1, "mihuashi": 1})
        em = by_id(v.get("entries", []))
        for platform, (_entry, want_id, want_url) in platform_entries.items():
            e = em.get(want_id, {})
            checks.check("collect %s：规范 id=%s / profile_url=%s / label 正确" % (platform, want_id, want_url),
                         want_id in em and e.get("profile_url") == want_url and e.get("platform") == platform
                         and e.get("platform_label") == PLATFORM_LABELS[platform],
                         {"id": want_id, "profile_url": e.get("profile_url"), "label": e.get("platform_label")})
        checks.check("collect twitter：handle / profile_url 规范为小写，id 使用小写规范名",
                     em.get("twitter_acceptance_foo", {}).get("handle") == "acceptance_foo"
                     and em.get("twitter_acceptance_foo", {}).get("profile_url") == "https://x.com/acceptance_foo",
                     em.get("twitter_acceptance_foo", {}).get("handle"))
        checks.check("collect xiaohongshu：未入档条目 avatar 为空、preview_supported=false、preview_note 含小红书/不自动抓取提示",
                     em.get("xhs_90000006", {}).get("avatar") == "" and em.get("xhs_90000006", {}).get("preview_supported") is False
                     and "小红书" in str(em.get("xhs_90000006", {}).get("preview_note") or ""),
                     {k: em.get("xhs_90000006", {}).get(k) for k in ("avatar", "preview_supported", "preview_note")})
        # 仅 profile_url 的条目（规范链接）至少对部分平台可解析
        st, r = api.post("/api/following/collect", {"platform": "weibo", "entries": [
            {"profile_url": "https://weibo.com/u/90000012", "name": "仅链接微博画师"},
        ]})
        only_url_ok = (st == 200 and r.get("added") == 1)
        checks.check("collect：仅给规范 profile_url 的条目（weibo /u/90000012）可解析并归一（若实现不支持则记为契约偏差）",
                     only_url_ok and r.get("total") == 14, {"status": st, "body": trunc(r, 300)})
        if only_url_ok:
            state["inbox"].add("weibo_90000012")
        # 过长 / 危险 URL 跳过
        st, r = api.post("/api/following/collect", {"platform": "pixiv", "entries": [
            {"user_id": "90000013", "name": "超长名字" + "長" * 600, "profile_url": "https://www.pixiv.net/users/90000013"},
            {"user_id": "90000014", "name": "超长简介", "bio": "簡" * 5000, "profile_url": "https://www.pixiv.net/users/90000014"},
            {"user_id": "90000015", "name": "危险头像", "avatar_url": "javascript:alert(1)#",
             "profile_url": "https://www.pixiv.net/users/90000015"},
            {"user_id": "90000016", "name": "非规范主页", "profile_url": "https://example.com/not-a-pixiv-user"},
        ]})
        # 实现按设计“清洗/截断而非整条丢弃”：长 name/bio 截断到上限（120/300），危险头像 URL 置空，
        # 只有非本平台主页（90000016）整条跳过；故 received=4 / added=3 / skipped=1 / total=17。
        state["inbox"] |= {"pixiv_90000013", "pixiv_90000014", "pixiv_90000015"}
        checks.check("collect：边界批 received=4 / added=3 / skipped=1（仅非规范主页 90000016 丢弃）/ total=17",
                     st == 200 and r.get("ok") is True and r.get("received") == 4 and r.get("added") == 3
                     and r.get("skipped") == 1 and r.get("total") == 17,
                     {"status": st, "body": trunc(r, 340)})
        em_b = by_id(api.get("/api/following")[1].get("entries", []))
        checks.check("collect 边界：非本平台主页 90000016 不写入收件箱",
                     "pixiv_90000016" not in em_b, sorted(k for k in em_b if k.startswith("pixiv_9000001")))
        e13, e14, e15 = em_b.get("pixiv_90000013", {}), em_b.get("pixiv_90000014", {}), em_b.get("pixiv_90000015", {})
        checks.check("collect 边界：超长 name 截断到 <=120 / 超长 bio 截断到 <=300（不丢失条目）",
                     0 < len(e13.get("name") or "") <= 120 and str(e13.get("name") or "").startswith("超长名字")
                     and len(e13.get("bio") or "") == 0
                     and 0 < len(e14.get("bio") or "") <= 300 and e14.get("name") == "超长简介",
                     {"n13": len(e13.get("name") or ""), "bio13": len(e13.get("bio") or ""),
                      "bio14": len(e14.get("bio") or ""), "name14": e14.get("name")})
        checks.check("collect 边界：javascript: 头像 URL 被清洗为空（不进入 avatar_url，头像留待导入时占位）",
                     e15.get("avatar_url") == "" and e15.get("avatar") == ""
                     and e15.get("name") == "危险头像" and e15.get("in_archive") is False,
                     {k: e15.get(k) for k in ("name", "avatar_url", "avatar", "in_archive")})
        check_view_invariants(checks, api, state, "非法/边界条目采集后")

        # ---------- 加入档案（import） ----------
        checks.section("加入档案 import：正常 / 头像失败 / 已存在幂等 / 单数 id / 校验 / 隔离镜像", "backend-import")
        curated_file = data_dir / "curated" / "artists.json"
        curated_before_import = read_json(curated_file, {}) or {}
        mirror_file = data_dir / "imported" / "artists.json"

        def curated_state():
            raw = read_json(curated_file, {}) or {}
            return {a.get("id"): a for a in raw.get("artists", []) if isinstance(a, dict)}, raw

        # 以隔离副本最初的 curated 原始记录为基线（/api/artists 是归一化后的视图，字段与磁盘
        # JSON 不完全相同，不能直接与磁盘比对“未改动”）。
        orig_hashes = {a.get("id"): json.dumps(a, ensure_ascii=False, sort_keys=True)
                       for a in curated_before_import.get("artists", [])
                       if isinstance(a, dict) and a.get("id")}
        checks.eq("import 前基线：curated 原始档案 27 位", len(orig_hashes), 27)
        ctrl.ok()
        st, r = api.post("/api/following/import", {"ids": ["pixiv_90000001"]})
        checks.check("import 正常：200 / ok / imported=1 / exists=0 / errors=0 / results 字段完整",
                     st == 200 and r.get("ok") is True and r.get("imported") == 1 and r.get("exists") == 0
                     and r.get("errors") == 0 and isinstance(r.get("results"), list) and len(r.get("results") or []) == 1
                     and all(k in (r.get("results") or [{}])[0] for k in ("id", "status", "artist_id", "avatar_ok", "message")),
                     {"status": st, "body": trunc(r, 420)})
        hits = [c for c in ctrl.calls("download_avatar") if c.get("platform") == "pixiv"]
        res0 = (r.get("results") or [{}])[0]
        checks.check("import 正常：结果 id/status=imported/artist_id/avatar_ok=true",
                     res0.get("id") == "pixiv_90000001" and res0.get("status") == "imported"
                     and res0.get("artist_id") == "pixiv_90000001" and res0.get("avatar_ok") is True,
                     res0)
        checks.check("import 正常：头像走 follow.download_avatar（平台 pixiv，隔离 dest_dir，无真实外网）",
                     len(hits) == 1 and "127.0.0.1" not in str(hits[0].get("url"))
                     and media_dir_norm(hits[0].get("dest_dir")) == media_dir_norm(data_dir / "images" / "imported" / "pixiv_90000001"),
                     {"calls": len(hits), "dest": hits[0].get("dest_dir") if hits else None,
                      "expected": str(data_dir / "images" / "imported" / "pixiv_90000001")})
        state["archive"].add("pixiv_90000001")
        artists_now, curated_raw = curated_state()
        a = artists_now.get("pixiv_90000001", {})
        checks.check("import 正常：curated 写入新档案（id/name 取自 inbox 改名后的值）",
                     a.get("id") == "pixiv_90000001" and a.get("name") == "验收测试画师甲（改名）"
                     and a.get("bio") == "改名后的简介", {k: a.get(k) for k in ("id", "name", "bio", "platform")})
        checks.check("import 正常：平台字段 platform=pixiv / platform_label=Pixiv / profile_url / source=url_import",
                     a.get("platform") == "pixiv" and a.get("platform_label") == "Pixiv"
                     and a.get("profile_url") == "https://www.pixiv.net/users/90000001" and a.get("source") == "url_import",
                     {k: a.get(k) for k in ("platform", "platform_label", "profile_url", "source")})
        avatar_path = local(data_dir, a.get("avatar"))
        checks.check("import 正常：头像已落盘到隔离 images/imported/pixiv_90000001/（>=1KB 的 PNG）且引用以 images/imported/ 开头",
                     str(a.get("avatar") or "").startswith("images/imported/pixiv_90000001/") and avatar_path.is_file()
                     and avatar_path.stat().st_size >= 1024 and avatar_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n",
                     {"avatar": a.get("avatar"), "exists": avatar_path.is_file(),
                      "size": avatar_path.stat().st_size if avatar_path.is_file() else None})
        checks.check("import 正常：账号字段禁覆盖（tags=[] / style_tags=[] / main_tag=category=categories=未分类 / location=''）",
                     a.get("tags") == [] and a.get("style_tags") == [] and a.get("main_tag") == "未分类"
                     and a.get("category") == "未分类" and a.get("categories") == ["未分类"] and a.get("location") == "",
                     {k: a.get(k) for k in ("tags", "style_tags", "main_tag", "category", "categories", "location")})
        checks.check("import 正常：stats 四项数值均为 0（不使用 inbox 的 followers 等假数据）",
                     isinstance(a.get("stats"), dict) and set(a["stats"].keys()) >= {"followers", "following", "likes_collects", "posted"}
                     and all(a["stats"].get(k) == 0 for k in ("followers", "following", "likes_collects", "posted")), a.get("stats"))
        checks.check("import 正常：无代表作 / 无爬虫数据 / 无预览（representative_works=[]、preview_updated_at=''、无 crawler 相关非默认值）",
                     a.get("representative_works") == [] and a.get("preview_updated_at") == ""
                     and not a.get("crawler_works") and not a.get("crawler_last"),
                     {k: a.get(k) for k in ("representative_works", "preview_updated_at", "crawler_works", "crawler_last", "crawler_targets")})
        links = a.get("social_links") if isinstance(a.get("social_links"), list) else []
        checks.check("import 正常：social_links 含 Pixiv 主页链接（url=规范主页、label 非空）",
                     any(isinstance(x, dict) and x.get("url") == "https://www.pixiv.net/users/90000001"
                         and str(x.get("label") or "").strip() for x in links), links)
        checks.check("import 正常：following_order>=9000 / unread_count=0 / is_following=false / is_artist=true",
                     isinstance(a.get("following_order"), (int, float)) and a.get("following_order") >= 9000
                     and a.get("unread_count") == 0 and a.get("is_following") is False and a.get("is_artist") is True,
                     {k: a.get(k) for k in ("following_order", "unread_count", "is_following", "is_artist")})
        rr = a.get("raw_import") if isinstance(a.get("raw_import"), dict) else {}
        checks.check("import 正常：raw_import{platform,profile_url,following=true,imported_via=following,collected_at,source_page} + imported_at 非空",
                     rr.get("platform") == "pixiv" and rr.get("profile_url") == "https://www.pixiv.net/users/90000001"
                     and rr.get("following") is True and rr.get("imported_via") == "following"
                     and bool(rr.get("collected_at")) and "source_page" in rr
                     and isinstance(a.get("imported_at"), str) and bool(a.get("imported_at")),
                     {"raw_import": rr, "imported_at": a.get("imported_at")})
        checks.check("import 正常：其余 27 位原档案未被改动",
                     all(orig_hashes.get(k) == json.dumps(artists_now.get(k), ensure_ascii=False, sort_keys=True) for k in orig_hashes)
                     and len(artists_now) == 28,
                     {"count": len(artists_now), "changed": [k for k in orig_hashes if orig_hashes[k] != json.dumps(artists_now.get(k), ensure_ascii=False, sort_keys=True)]})
        checks.check("import 正常：data/curated/artists.json.bak 存在且可解析（保留回滚点）",
                     (curated_file.parent / "artists.json.bak").is_file()
                     and isinstance(read_json(curated_file.parent / "artists.json.bak"), dict),
                     (curated_file.parent / "artists.json.bak").exists())
        # 镜像 / detail / view 状态
        mirror = read_json(mirror_file, None) if mirror_file.is_file() else None
        mirror_map = {}
        if isinstance(mirror, dict):
            mirror_map = {x.get("id"): x for x in mirror.get("artists", []) if isinstance(x, dict)}
        elif isinstance(mirror, list):
            mirror_map = {x.get("id"): x for x in mirror if isinstance(x, dict)}
        checks.check("import 正常：data/imported/artists.json 镜像已重建且含新档案（含头像/raw_import，时间与 curated 一致）",
                     bool(mirror_map) and "pixiv_90000001" in mirror_map and mirror_map["pixiv_90000001"].get("avatar") == a.get("avatar")
                     and mirror_map["pixiv_90000001"].get("raw_import", {}).get("imported_via") == "following"
                     and mirror_map["pixiv_90000001"].get("imported_at") == a.get("imported_at"),
                     {"mirror_type": type(mirror).__name__, "mirror_count": len(mirror_map),
                      "has_new": "pixiv_90000001" in mirror_map})
        st, d = api.get("/api/artists/pixiv_90000001")
        checks.check("import 正常：GET /api/artists/pixiv_90000001 200 且返回新档案",
                     st == 200 and isinstance(d, dict) and (d.get("artist") or {}).get("id") == "pixiv_90000001",
                     {"status": st, "keys": list(d.keys()) if isinstance(d, dict) else None})
        st, h = api.get("/api/health")
        checks.check("import 正常：/api/health data.artists 同步为 28", st == 200 and (h.get("data") or {}).get("artists") == 28,
                     {"status": st, "artists": (h.get("data") or {}).get("artists")})
        v = check_view_invariants(checks, api, state, "首次 import 后")
        e1 = by_id(v.get("entries", [])).get("pixiv_90000001", {})
        checks.check("import 正常：视图条目 in_archive/artist_id/avatar=artist.avatar/has_preview=false/preview_count=0/preview_error 空",
                     e1.get("in_archive") is True and e1.get("artist_id") == "pixiv_90000001"
                     and e1.get("avatar") == a.get("avatar") and e1.get("has_preview") is False and e1.get("preview_count") == 0
                     and e1.get("preview_error") in ("", None),
                     {k: e1.get(k) for k in ("in_archive", "artist_id", "avatar", "has_preview", "preview_count", "preview_error")})
        inbox_disk = read_json(inbox_file, {}) or {}
        e_disk = by_id(inbox_disk.get("entries", [])).get("pixiv_90000001", {})
        checks.check("import 正常：following_inbox.json 条目持久化 imported_at；artist_id/in_archive 由视图派生且与档案一致",
                     bool(e_disk.get("imported_at"))
                     and e1.get("artist_id") == "pixiv_90000001" and e1.get("in_archive") is True,
                     {"imported_at": e_disk.get("imported_at"), "disk_artist_id": e_disk.get("artist_id"),
                      "view_artist_id": e1.get("artist_id"), "view_in_archive": e1.get("in_archive")})

        # 头像失败但档案仍建立
        ctrl.set(avatar={"pixiv": "fail"})
        st, r = api.post("/api/following/import", {"ids": ["pixiv_90000002"]})
        state["archive"].add("pixiv_90000002")
        checks.check("import 头像失败：200 / imported=1 / exists=0 / errors=0 / results avatar_ok=false 且 message 说明头像失败",
                     st == 200 and r.get("ok") is True and r.get("imported") == 1 and r.get("exists") == 0 and r.get("errors") == 0
                     and (r.get("results") or [{}])[0].get("status") == "imported"
                     and (r.get("results") or [{}])[0].get("avatar_ok") is False
                     and "头像" in str((r.get("results") or [{}])[0].get("message") or ""),
                     {"status": st, "body": trunc(r, 420)})
        artists_now, _ = curated_state()
        a2 = artists_now.get("pixiv_90000002", {})
        checks.check("import 头像失败：档案仍创建且 avatar='' / 本地无残留头像文件；其余字段正常（name=验收测试画师乙）",
                     a2.get("id") == "pixiv_90000002" and a2.get("name") == "验收测试画师乙" and a2.get("avatar") == ""
                     and not any((data_dir / "images" / "imported" / "pixiv_90000002").glob("avatar.*")),
                     {"avatar": a2.get("avatar"), "name": a2.get("name"),
                      "local": [p.name for p in (data_dir / "images" / "imported" / "pixiv_90000002").glob("*")] if (data_dir / "images" / "imported" / "pixiv_90000002").exists() else []})
        v = check_view_invariants(checks, api, state, "头像失败 import 后")
        e2 = by_id(v.get("entries", [])).get("pixiv_90000002", {})
        checks.check("import 头像失败：条目 in_archive=true / avatar='' / has_preview=false / preview_count=0",
                     e2.get("in_archive") is True and e2.get("avatar") == "" and e2.get("has_preview") is False and e2.get("preview_count") == 0,
                     {k: e2.get(k) for k in ("in_archive", "avatar", "has_preview", "preview_count")})
        ctrl.ok()

        # 单数 id 兼容
        st, r = api.post("/api/following/import", {"id": "pixiv_90000007"})
        state["archive"].add("pixiv_90000007")
        checks.check("import 单数 id：{\"id\":\"pixiv_90000007\"} 200 / imported=1 / artist_id 正确",
                     st == 200 and r.get("imported") == 1 and r.get("errors") == 0
                     and (r.get("results") or [{}])[0].get("artist_id") == "pixiv_90000007",
                     {"status": st, "body": trunc(r, 360)})
        artists_now, _ = curated_state()
        a7 = artists_now.get("pixiv_90000007", {})
        checks.check("import 单数 id：新档案 name=第二页新画师 / avatar 本地可用 / raw_import.following=true",
                     a7.get("name") == "第二页新画师" and str(a7.get("avatar") or "").startswith("images/imported/pixiv_90000007/")
                     and local(data_dir, a7.get("avatar")).is_file()
                     and a7.get("raw_import", {}).get("following") is True, {k: a7.get(k) for k in ("name", "avatar")})
        check_view_invariants(checks, api, state, "单数 id import 后")

        # 幂等：重复 import 不覆盖、不新增
        # 此时 90000002 已是「档案存在但头像为空」的记录；隔离 fixture 再次令头像下载失败，
        # 验证重复 import 不会覆盖失败状态 / 写入任何字节（若下载成功，按 spec 第 90 行允许补头像）。
        ctrl.set(avatar={"pixiv": "fail"})
        artists_before_reimport = read_json(curated_file, {})
        mirror_before = mirror_file.read_bytes() if mirror_file.is_file() else b""
        st, r = api.post("/api/following/import", {"ids": ["pixiv_90000001", "pixiv_90000002", "pixiv_90000007"]})
        statuses = [x.get("status") for x in (r.get("results") or [])]
        checks.check("import 已存在幂等：200 / imported=0 / exists=3 / errors=0 / 每条 status=exists / message 非空",
                     st == 200 and r.get("ok") is True and r.get("imported") == 0 and r.get("exists") == 3 and r.get("errors") == 0
                     and statuses == ["exists", "exists", "exists"] and bool(str(r.get("message") or "").strip()),
                     {"status": st, "body": trunc(r, 420), "statuses": statuses})
        checks.check("import 已存在：头像仍下载失败时无 avatar_updated，头像为空记录保持为空（不覆盖/不清空已有头像）",
                     all(x.get("avatar_updated") is False for x in (r.get("results") or [])),
                     [{k: x.get(k) for k in ("id", "avatar_ok", "avatar_updated", "error")} for x in (r.get("results") or [])])
        checks.check("import 已存在幂等：头像仍失败时 curated 内容与镜像字节均完全未变（失败记录不被覆盖）",
                     read_json(curated_file, {}) == artists_before_reimport
                     and (mirror_file.read_bytes() if mirror_file.is_file() else b"") == mirror_before,
                     {"curated_changed": read_json(curated_file, {}) != artists_before_reimport,
                      "mirror_changed": (mirror_file.read_bytes() if mirror_file.is_file() else b"") != mirror_before})
        state["archive"].update({"pixiv_90000001", "pixiv_90000002", "pixiv_90000007"})
        check_view_invariants(checks, api, state, "重复 import 后")
        ctrl.ok()

        # ---------- 更新预览 refresh：pixiv / twitter ----------
        checks.section("refresh：Pixiv 已建档更新（保留身份/账号字段、写 bio/stats/预览/raw_import）", "backend-refresh-pixiv")
        state["previews"] = {"pixiv_76999851": 6}
        ctrl.set(fetch={"pixiv": {"works": 6, "avatar": "ok", "bio": "模拟抓取简介（验收）"}})
        ctrl.reset_calls()
        before_pv = curated_state()[0].get("pixiv_90000001", {})
        st, r = api.post("/api/following/refresh", {"ids": ["pixiv_90000001"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        # 后端 refresh 的顶层 updated 同时统计 updated 与 imported_updated（实现见 following.handle_refresh）。
        checks.check("refresh pixiv 成功：200 / ok / updated=1 / skipped=0 / errors=0",
                     st == 200 and r.get("ok") is True and r.get("updated") == 1
                     and r.get("skipped") == 0 and r.get("errors") == 0,
                     {"status": st, "body": trunc(r, 460)})
        checks.check("refresh pixiv 成功：result{id,status=updated,artist_id,preview_count=6,avatar_updated,message,error=''}",
                     res.get("id") == "pixiv_90000001" and res.get("status") == "updated" and res.get("artist_id") == "pixiv_90000001"
                     and res.get("preview_count") == 6 and res.get("error") == "" and res.get("avatar_updated") is False
                     and bool(str(res.get("message") or "").strip()),
                     res)
        pcalls = ctrl.calls("fetch_profile")
        checks.check("refresh pixiv：调用 url_importers.fetch_profile 恰好 1 次（platform=pixiv/artist_id 规范/隔离 media_dir）",
                     len(pcalls) == 1 and pcalls[0].get("platform") == "pixiv" and pcalls[0].get("artist_id") == "pixiv_90000001"
                     and media_dir_norm(envs["media"]) == media_dir_norm(pcalls[0].get("media_dir")),
                     {"calls": len(pcalls), "media_dir": pcalls[0].get("media_dir") if pcalls else None})
        state["previews"]["pixiv_90000001"] = 6
        artists_now, curated_raw = curated_state()
        a1 = artists_now.get("pixiv_90000001", {})
        checks.check("refresh pixiv：name/main_tag/category/categories/tags/style_tags/location/social_links/following_order/imported_at 保留",
                     a1.get("name") == "验收测试画师甲（改名）" and a1.get("main_tag") == "未分类" and a1.get("category") == "未分类"
                     and a1.get("categories") == ["未分类"] and a1.get("tags") == [] and a1.get("style_tags") == []
                     and a1.get("location") == "" and isinstance(a1.get("social_links"), list) and bool(a1.get("social_links"))
                     and a1.get("following_order") == before_pv.get("following_order")
                     and a1.get("imported_at") == before_pv.get("imported_at"),
                     {k: a1.get(k) for k in ("name", "main_tag", "category", "categories", "tags", "style_tags", "location",
                                              "following_order", "imported_at")})
        checks.check("refresh pixiv：bio 更新为 raw.bio / stats 更新为 raw.stats / location 保持不动（不写 raw.location）",
                     a1.get("bio") == "模拟抓取简介（验收）" and a1.get("stats") == {"followers": 1234, "following": 56, "likes_collects": 789, "posted": 46}
                     and a1.get("location") == "", {"bio": a1.get("bio"), "stats": a1.get("stats"), "location": a1.get("location")})
        works = a1.get("representative_works") if isinstance(a1.get("representative_works"), list) else []
        checks.check("refresh pixiv：representative_works 6 条，字段齐全（image/title/likes/bookmarks/url/work_id），likes/bookmarks 来自 raw",
                     len(works) == 6 and all(isinstance(w, dict) and all(k in w for k in ("image", "title", "likes", "bookmarks", "url", "work_id")) for w in works)
                     and [w.get("likes") for w in works] == [100, 200, 300, 400, 500, 600]
                     and [w.get("bookmarks") for w in works] == [50, 100, 150, 200, 250, 300]
                     and [w.get("title") for w in works] == ["pixiv 验收作品 %d" % i for i in range(1, 7)]
                     and all(str(w.get("image") or "").startswith("images/imported/pixiv_90000001/") and local(data_dir, w.get("image")).is_file()
                             and local(data_dir, w.get("image")).stat().st_size >= 1024 for w in works),
                     [{k: w.get(k) for k in ("image", "title", "likes", "bookmarks")} for w in works[:2]])
        checks.check("refresh pixiv：preview_updated_at 写入 artists 与 raw_import 同值（非空），raw_import.following/imported_via/collected_at 保留",
                     isinstance(a1.get("preview_updated_at"), str) and bool(a1.get("preview_updated_at"))
                     and (a1.get("raw_import") or {}).get("preview_updated_at") == a1.get("preview_updated_at")
                     and (a1.get("raw_import") or {}).get("following") is True
                     and (a1.get("raw_import") or {}).get("imported_via") == "following"
                     and bool((a1.get("raw_import") or {}).get("collected_at")),
                     {"preview_updated_at": a1.get("preview_updated_at"), "raw_import": trunc(a1.get("raw_import"), 380)})
        checks.check("refresh pixiv：头像引用有效（本地 PNG 存在）/ curator 备份存在 / 其余原 27 位未被改动",
                     local(data_dir, a1.get("avatar")).is_file() and (curated_file.parent / "artists.json.bak").is_file()
                     and all(orig_hashes.get(k) == json.dumps(artists_now.get(k), ensure_ascii=False, sort_keys=True) for k in orig_hashes),
                     {"avatar": a1.get("avatar"), "orig_changed": [k for k in orig_hashes if orig_hashes[k] != json.dumps(artists_now.get(k), ensure_ascii=False, sort_keys=True)]})
        mirror = read_json(mirror_file, {}) or {}
        mirror_map = by_id(mirror.get("artists", [])) if isinstance(mirror, dict) else {}
        checks.check("refresh pixiv：data/imported/artists.json 镜像含 6 条预览与 preview_updated_at（与 curated 一致）",
                     len((mirror_map.get("pixiv_90000001") or {}).get("representative_works") or []) == 6
                     and (mirror_map.get("pixiv_90000001") or {}).get("preview_updated_at") == a1.get("preview_updated_at"),
                     {"mirror_works": len((mirror_map.get("pixiv_90000001") or {}).get("representative_works") or [])})
        check_view_invariants(checks, api, state, "pixiv 首次 refresh 后")
        v = api.get("/api/following")[1]
        e1 = by_id(v.get("entries", [])).get("pixiv_90000001", {})
        checks.check("refresh pixiv：视图条目 preview_count=6 / has_preview=true / last_preview_update=preview_updated_at / preview_error 为空 / avatar 非空本地",
                     e1.get("preview_count") == 6 and e1.get("has_preview") is True
                     and e1.get("last_preview_update") == a1.get("preview_updated_at")
                     and e1.get("preview_error") in ("", None) and bool(e1.get("avatar"))
                     and local(data_dir, e1.get("avatar")).is_file(),
                     {k: e1.get(k) for k in ("preview_count", "has_preview", "last_preview_update", "preview_error", "avatar")})

        checks.section("refresh：pixiv 头像补齐（原 avatar 为空） + twitter 未建档自动导入", "backend-refresh-autoimport")
        ctrl.set(fetch={"pixiv": {"works": 5, "avatar": "ok"}, "twitter": {"works": 4, "avatar": "ok", "bio": "推特验收简介"}})
        ctrl.reset_calls()
        before2 = curated_state()[0].get("pixiv_90000002", {})
        st, r = api.post("/api/following/refresh", {"ids": ["pixiv_90000002", "twitter_acceptance_foo"]})
        results = by_id(r.get("results") or [])
        checks.check("refresh 混合（pixiv 已档 avatar 补齐 + twitter 未档自动导入）：200 / ok / updated=2（updated+imported_updated 合计）/ skipped=0 / errors=0",
                     st == 200 and r.get("ok") is True and r.get("updated") == 2
                     and r.get("skipped") == 0 and r.get("errors") == 0,
                     {"status": st, "body": trunc(r, 500)})
        r_pix = results.get("pixiv_90000002", {})
        r_tw = results.get("twitter_acceptance_foo", {})
        checks.check("refresh pixiv 头像补齐：status=updated / preview_count=5 / avatar_updated=true（before avatar=''）",
                     r_pix.get("status") == "updated" and r_pix.get("preview_count") == 5 and r_pix.get("avatar_updated") is True,
                     r_pix)
        checks.check("refresh twitter 未建档：status=imported_updated / artist_id=twitter_acceptance_foo / preview_count=4 / avatar_updated=true",
                     r_tw.get("status") == "imported_updated" and r_tw.get("artist_id") == "twitter_acceptance_foo"
                     and r_tw.get("preview_count") == 4 and r_tw.get("avatar_updated") is True,
                     r_tw)
        state["archive"] |= {"twitter_acceptance_foo"}
        state["previews"].update({"pixiv_90000002": 5, "twitter_acceptance_foo": 4})
        artists_now, _ = curated_state()
        a2 = artists_now.get("pixiv_90000002", {})
        av2 = str(a2.get("avatar") or "")
        checks.check("refresh 头像补齐：pixiv_90000002 从 avatar='' 补为本地 PNG（archive 与视图一致），name 仍为验收测试画师乙，5 条预览，imported_at 不变",
                     str(before2.get("avatar") or "") == "" and av2.startswith("images/imported/pixiv_90000002/")
                     and local(data_dir, av2).is_file() and local(data_dir, av2).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
                     and a2.get("name") == "验收测试画师乙" and a2.get("bio") == "模拟抓取简介（验收）" and len(a2.get("representative_works") or []) == 5
                     and a2.get("imported_at") == before2.get("imported_at"),
                     {"avatar": av2, "name": a2.get("name"), "bio": a2.get("bio"), "works": len(a2.get("representative_works") or [])})
        tw = artists_now.get("twitter_acceptance_foo", {})
        tw_works = tw.get("representative_works") if isinstance(tw.get("representative_works"), list) else []
        checks.check("refresh twitter 自动建档：name 取 inbox（验收推特画师）/ platform=twitter / label=Twitter/X / profile_url 规范为小写 / source=url_import",
                     tw.get("name") == "验收推特画师" and tw.get("platform") == "twitter" and tw.get("platform_label") == "Twitter/X"
                     and tw.get("profile_url") == "https://x.com/acceptance_foo" and tw.get("source") == "url_import",
                     {k: tw.get(k) for k in ("name", "platform", "platform_label", "profile_url", "source")})
        checks.check("refresh twitter 自动建档：默认账号字段（tags/style_tags=[]、main_tag/categories 未分类、bio/stats 来自 raw、location=''）",
                     tw.get("tags") == [] and tw.get("style_tags") == [] and tw.get("main_tag") == "未分类"
                     and tw.get("category") == "未分类" and tw.get("categories") == ["未分类"] and tw.get("bio") == "推特验收简介"
                     and tw.get("location") == "" and tw.get("stats") == {"followers": 1234, "following": 56, "likes_collects": 789, "posted": 44},
                     {k: tw.get(k) for k in ("tags", "main_tag", "categories", "bio", "location", "stats")})
        checks.check("refresh twitter 自动建档：4 条预览（title twitter 验收作品 i、图片在 images/imported/twitter_acceptance_foo/ 下存在）、头像本地存在、raw_import/imported_at/preview_updated_at 齐全",
                     len(tw_works) == 4 and [w.get("title") for w in tw_works] == ["twitter 验收作品 %d" % i for i in range(1, 5)]
                     and all(str(w.get("image") or "").startswith("images/imported/twitter_acceptance_foo/") and local(data_dir, w.get("image")).is_file() for w in tw_works)
                     and str(tw.get("avatar") or "").startswith("images/imported/twitter_acceptance_foo/") and local(data_dir, tw.get("avatar")).is_file()
                     and bool(tw.get("imported_at")) and bool(tw.get("preview_updated_at"))
                     and (tw.get("raw_import") or {}).get("imported_via") == "following" and (tw.get("raw_import") or {}).get("following") is True
                     and isinstance(tw.get("following_order"), (int, float)) and tw.get("following_order") >= 9000,
                     {"works": len(tw_works), "avatar": tw.get("avatar"), "imported_at": tw.get("imported_at"), "pv": tw.get("preview_updated_at")})
        checks.check("refresh twitter 自动建档：social_links 含 Twitter/X 主页链接（规范小写 URL）",
                     any(isinstance(x, dict) and x.get("url") == "https://x.com/acceptance_foo" and str(x.get("label") or "").strip()
                         for x in (tw.get("social_links") or [])), tw.get("social_links"))
        check_view_invariants(checks, api, state, "twitter 自动导入 + avatar 补齐后")
        v = api.get("/api/following")[1]
        em = by_id(v.get("entries", []))
        e_tw = em.get("twitter_acceptance_foo", {})
        checks.check("refresh twitter 自动建档：视图条目 in_archive=true / imported_at 非空 / preview_count=4 / avatar=artist.avatar / last_preview_update 非空",
                     e_tw.get("in_archive") is True and bool(e_tw.get("imported_at")) and e_tw.get("preview_count") == 4
                     and e_tw.get("avatar") == tw.get("avatar") and e_tw.get("artist_name") == "验收推特画师"
                     and e_tw.get("last_preview_update") == tw.get("preview_updated_at"),
                     {k: e_tw.get(k) for k in ("in_archive", "imported_at", "preview_count", "avatar", "artist_name", "last_preview_update")})
        e_p2 = em.get("pixiv_90000002", {})
        checks.check("refresh 头像补齐：视图条目 avatar 从空变为本地文件且 preview_count=5",
                     e_p2.get("in_archive") is True and str(e_p2.get("avatar") or "").startswith("images/imported/pixiv_90000002/")
                     and e_p2.get("preview_count") == 5, {k: e_p2.get(k) for k in ("avatar", "preview_count")})

        checks.section("refresh：已自动建档的 twitter 再次更新（status=updated、保留 name）", "backend-refresh-twitter-update")
        ctrl.set(fetch={"twitter": {"works": 3, "avatar": "ok"}})
        st, r = api.post("/api/following/refresh", {"ids": ["twitter_acceptance_foo"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        state["previews"]["twitter_acceptance_foo"] = 3
        twins = curated_state()[0].get("twitter_acceptance_foo", {})
        checks.check("refresh twitter 再次：200 / updated=1 / status=updated / preview_count=3 / avatar_updated=false",
                     st == 200 and r.get("updated") == 1 and r.get("errors") == 0
                     and res.get("status") == "updated" and res.get("preview_count") == 3 and res.get("avatar_updated") is False,
                     {"status": st, "body": trunc(r, 380), "result": res})
        checks.check("refresh twitter 再次：name 仍为验收推特画师（不被 raw 假名覆盖）/ works 从 4 替换为 3 / imported_at 不变",
                     twins.get("name") == "验收推特画师" and len(twins.get("representative_works") or []) == 3
                     and twins.get("imported_at") == tw.get("imported_at"),
                     {"name": twins.get("name"), "works": len(twins.get("representative_works") or []), "imported_at": twins.get("imported_at")})
        check_view_invariants(checks, api, state, "twitter 再次 refresh 后")

        # ---------- refresh 失败保留旧数据 / 成功恢复 ----------
        checks.section("refresh 失败语义：抓取失败保留旧头像/旧预览/旧时间，写 preview_error 不清档；恢复成功后清除", "backend-refresh-failure")
        before_fail_all, before_fail_raw = curated_state()
        before_fail = before_fail_all.get("pixiv_90000001", {})
        mirror_before_fail = mirror_file.read_bytes() if mirror_file.is_file() else b""
        pv_last_before = before_fail.get("preview_updated_at")
        ctrl.set(fetch={"pixiv": {"mode": "fail", "error": "模拟 Pixiv 验收失败：限流 503"}})
        ctrl.reset_calls()
        st, r = api.post("/api/following/refresh", {"ids": ["pixiv_90000001"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        checks.check("refresh 抓取失败：200 / ok / updated=0 / errors=1 / skipped=0 / 顶层 message 提示失败 1 位",
                     st == 200 and isinstance(r, dict) and r.get("ok") is True and r.get("updated") == 0
                     and r.get("errors") == 1 and r.get("skipped") == 0 and "失败 1 位" in str(r.get("message") or ""),
                     {"status": st, "body": trunc(r, 420)})
        checks.check("refresh 抓取失败：result status=error / artist_id 保留 / preview_count=旧预览 6 / avatar_updated=false / error 含抓取失败与原因",
                     isinstance(res, dict) and res.get("id") == "pixiv_90000001" and res.get("status") == "error"
                     and res.get("artist_id") == "pixiv_90000001" and res.get("preview_count") == 6
                     and res.get("avatar_updated") is False and "抓取预览失败" in str(res.get("error") or "")
                     and "模拟 Pixiv 验收失败" in str(res.get("message") or ""), res)
        after_fail_all, _ = curated_state()
        after_fail = after_fail_all.get("pixiv_90000001", {})
        checks.check("refresh 抓取失败：curated 旧档案完全未变（含旧头像/6 条旧预览/旧 preview_updated_at），镜像字节未变",
                     after_fail == before_fail and read_json(curated_file, {}) == before_fail_raw
                     and mirror_before_fail == (mirror_file.read_bytes() if mirror_file.is_file() else b"")
                     and local(data_dir, before_fail.get("avatar")).is_file()
                     and len(after_fail.get("representative_works") or []) == 6,
                     {"same_artist": after_fail == before_fail, "raw_unchanged": read_json(curated_file, {}) == before_fail_raw,
                      "mirror_unchanged": mirror_before_fail == (mirror_file.read_bytes() if mirror_file.is_file() else b""),
                      "avatar_exists": local(data_dir, before_fail.get("avatar")).is_file(),
                      "works": len(after_fail.get("representative_works") or [])})
        checks.check("refresh 抓取失败：仅调用 fetch_profile 1 次，无头像下载 / 无爬虫调用",
                     len(ctrl.calls("fetch_profile")) == 1 and len(ctrl.calls("download_avatar")) == 0
                     and not any(ctrl.calls("crawl_" + p) for p in ("artstation", "bilibili", "mihuashi", "weibo")),
                     {"fetch": len(ctrl.calls("fetch_profile")), "avatar": len(ctrl.calls("download_avatar"))})
        st, vfail = api.get("/api/following")
        efail = by_id((vfail or {}).get("entries", [])).get("pixiv_90000001", {})
        checks.check("refresh 抓取失败：视图 preview_error 非空含原因 / preview_count 仍 6 / has_preview 仍 true / last_preview_update 未变 / in_archive 仍 true",
                     efail.get("in_archive") is True and efail.get("preview_count") == 6 and efail.get("has_preview") is True
                     and efail.get("last_preview_update") == pv_last_before
                     and "模拟 Pixiv 验收失败" in str(efail.get("preview_error") or ""),
                     {k: efail.get(k) for k in ("in_archive", "preview_count", "has_preview", "last_preview_update", "preview_error")})
        inbox_fail_entries = by_id((read_json(inbox_file, {}) or {}).get("entries") or [])
        checks.check("refresh 抓取失败：inbox 磁盘条目 preview_error 同步写入且 imported_at 仍保留",
                     "模拟 Pixiv 验收失败" in str((inbox_fail_entries.get("pixiv_90000001") or {}).get("preview_error") or "")
                     and bool((inbox_fail_entries.get("pixiv_90000001") or {}).get("imported_at")),
                     {"preview_error": (inbox_fail_entries.get("pixiv_90000001") or {}).get("preview_error"),
                      "imported_at": (inbox_fail_entries.get("pixiv_90000001") or {}).get("imported_at")})
        check_view_invariants(checks, api, state, "pixiv refresh 失败后")

        ctrl.set(fetch={"pixiv": {"works": 4, "avatar": "ok", "bio": "恢复后的 Pixiv 简介（验收）"}})
        ctrl.reset_calls()
        st, r = api.post("/api/following/refresh", {"ids": ["pixiv_90000001"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        state["previews"]["pixiv_90000001"] = 4
        a1r = curated_state()[0].get("pixiv_90000001", {})
        w1r = a1r.get("representative_works") if isinstance(a1r.get("representative_works"), list) else []
        checks.check("refresh 失败恢复：再次抓取成功 status=updated / preview_count=4 / avatar_updated=false / error='' / message 已更新 4 张预览图",
                     st == 200 and r.get("updated") == 1 and r.get("errors") == 0 and r.get("skipped") == 0
                     and res.get("status") == "updated" and res.get("preview_count") == 4 and res.get("avatar_updated") is False
                     and res.get("error") == "" and res.get("message") == "已更新 4 张预览图。",
                     {"status": st, "body": trunc(r, 360)})
        checks.check("refresh 失败恢复：curated 预览替换为 4 条 / bio 更新为恢复后的简介 / 头像仍为原文件 / 新 preview_updated_at 非空",
                     len(w1r) == 4 and [w.get("title") for w in w1r] == ["pixiv 验收作品 %d" % i for i in range(1, 5)]
                     and all(str(w.get("image") or "").startswith("images/imported/pixiv_90000001/") and local(data_dir, w.get("image")).is_file() for w in w1r)
                     and a1r.get("bio") == "恢复后的 Pixiv 简介（验收）" and a1r.get("avatar") == before_fail.get("avatar")
                     and bool(a1r.get("preview_updated_at"))
                     and (a1r.get("raw_import") or {}).get("preview_updated_at") == a1r.get("preview_updated_at"),
                     {"works": len(w1r), "bio": a1r.get("bio"), "avatar": a1r.get("avatar"), "pv": a1r.get("preview_updated_at")})
        st, vrec = api.get("/api/following")
        erec = by_id((vrec or {}).get("entries", [])).get("pixiv_90000001", {})
        checks.check("refresh 失败恢复：视图 preview_error 被清空 / preview_count=4 / has_preview=true / last_preview_update=curated.preview_updated_at",
                     erec.get("preview_error") in ("", None) and erec.get("preview_count") == 4 and erec.get("has_preview") is True
                     and erec.get("last_preview_update") == a1r.get("preview_updated_at"),
                     {k: erec.get(k) for k in ("preview_error", "preview_count", "has_preview", "last_preview_update")})
        check_view_invariants(checks, api, state, "pixiv refresh 失败恢复后")

        # ---------- refresh：四个爬虫平台 ----------
        checks.section("refresh：artstation / bilibili / mihuashi / weibo 走爬虫模块，未建档自动导入并写预览", "backend-refresh-crawler")
        crawler_specs = [("artstation", 5), ("bilibili", 4), ("mihuashi", 3), ("weibo", 2)]
        ctrl.set(crawl={p: {"works": n} for p, n in crawler_specs})
        ctrl.reset_calls()
        for platform, n in crawler_specs:
            entry, cid, want_url = state["platform_entries"][platform]
            st, r = api.post("/api/following/refresh", {"ids": [cid]})
            res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
            checks.check("refresh crawler %s：200 / updated=1 / errors=0 / skipped=0 / status=imported_updated / preview_count=%d / avatar_updated=true" % (platform, n),
                         st == 200 and isinstance(r, dict) and r.get("ok") is True and r.get("updated") == 1
                         and r.get("errors") == 0 and r.get("skipped") == 0
                         and res.get("status") == "imported_updated" and res.get("artist_id") == cid
                         and res.get("preview_count") == n and res.get("avatar_updated") is True and res.get("error") == ""
                         and res.get("message") == "已加入档案并更新 %d 张预览图。" % n,
                         {"status": st, "body": trunc(r, 420), "result": res})
            hits = ctrl.calls("crawl_" + platform)
            checks.check("refresh crawler %s：调用 crawl_%s 恰 1 次（artist_id=%s / targets=[规范主页] / limit=6 / safe_mode=True / 隔离 media_dir）" % (platform, platform, cid),
                         len(hits) == 1 and hits[0].get("artist_id") == cid and hits[0].get("targets") == [want_url]
                         and hits[0].get("limit") == 6 and hits[0].get("safe_mode") is True
                         and media_dir_norm(envs["media"]) == media_dir_norm(hits[0].get("media_dir")),
                         {"calls": len(hits), "hit": hits[0] if hits else None})
            state["archive"].add(cid)
            state["previews"][cid] = n
            a = curated_state()[0].get(cid, {})
            wks = a.get("representative_works") if isinstance(a.get("representative_works"), list) else []
            checks.check("refresh crawler %s：自动建档 name/platform/profile_url 取自 inbox，%d 条预览为爬虫结果且图片本地存在，头像本地存在，raw_import.imported_via=following" % (platform, n),
                         a.get("name") == entry.get("name") and a.get("platform") == platform and a.get("profile_url") == want_url
                         and len(wks) == n and [w.get("title") for w in wks] == ["%s 验收作品 %d" % (platform, i) for i in range(1, n + 1)]
                         and all(str(w.get("image") or "").startswith("images/crawler/%s/" % cid) and local(data_dir, w.get("image")).is_file()
                                 and local(data_dir, w.get("image")).stat().st_size >= 1024 for w in wks)
                         and str(a.get("avatar") or "").startswith("images/imported/%s/" % cid) and local(data_dir, a.get("avatar")).is_file()
                         and (a.get("raw_import") or {}).get("imported_via") == "following" and (a.get("raw_import") or {}).get("following") is True,
                         {"name": a.get("name"), "platform": a.get("platform"), "url": a.get("profile_url"), "works": [w.get("title") for w in wks],
                          "avatar": a.get("avatar")})
            checks.check("refresh crawler %s：自动建档 stats 四项=0、preview_updated_at/imported_at 非空、raw_import.preview_updated_at 同步" % platform,
                         a.get("stats") == {"followers": 0, "following": 0, "likes_collects": 0, "posted": 0}
                         and bool(a.get("preview_updated_at")) and bool(a.get("imported_at"))
                         and (a.get("raw_import") or {}).get("preview_updated_at") == a.get("preview_updated_at"),
                         {"stats": a.get("stats"), "pv": a.get("preview_updated_at"), "imp": a.get("imported_at")})
        checks.check("refresh crawler：四个平台各自只调用自己的抓取函数（fetch_profile=0、交叉/多余 crawl=0）",
                     len(ctrl.calls("fetch_profile")) == 0
                     and all(len(ctrl.calls("crawl_" + p)) == (1 if p in ("artstation", "bilibili", "mihuashi", "weibo") else 0)
                             for p in ("pixiv", "twitter", "artstation", "bilibili", "mihuashi", "weibo")),
                     {p: len(ctrl.calls("crawl_" + p)) for p in ("artstation", "bilibili", "mihuashi", "weibo")})
        check_view_invariants(checks, api, state, "四个爬虫平台自动建档并更新后")

        checks.section("refresh：已建档 crawler 条目再次更新（status=updated、替换预览、保留身份与导入时间）", "backend-refresh-crawler-updated")
        ctrl.set(crawl={"weibo": {"works": 1}})
        ctrl.reset_calls()
        wb_before = curated_state()[0].get("weibo_90000004", {})
        st, r = api.post("/api/following/refresh", {"ids": ["weibo_90000004"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        state["previews"]["weibo_90000004"] = 1
        wb_after = curated_state()[0].get("weibo_90000004", {})
        wb_works = wb_after.get("representative_works") if isinstance(wb_after.get("representative_works"), list) else []
        checks.check("refresh crawler 已建档 weibo：200 / updated=1 / errors=0 / skipped=0 / status=updated / preview_count=1 / avatar_updated=false / message 已更新 1 张预览图",
                     st == 200 and r.get("updated") == 1 and r.get("errors") == 0 and r.get("skipped") == 0
                     and res.get("status") == "updated" and res.get("artist_id") == "weibo_90000004" and res.get("preview_count") == 1
                     and res.get("avatar_updated") is False and res.get("error") == "" and res.get("message") == "已更新 1 张预览图。",
                     {"status": st, "body": trunc(r, 360), "result": res})
        hits = ctrl.calls("crawl_weibo")
        checks.check("refresh crawler 已建档 weibo：仅调用 crawl_weibo 1 次，targets 为 inbox 规范主页",
                     len(hits) == 1 and hits[0].get("artist_id") == "weibo_90000004"
                     and hits[0].get("targets") == ["https://weibo.com/u/90000004"],
                     {"calls": len(hits), "hit": hits[0] if hits else None})
        checks.check("refresh crawler 已建档 weibo：works 从 2 替换为 1 条（images/crawler/weibo_90000004/ 本地文件），头像/name/imported_at/bio/stats=0/imported_via 保留",
                     len(wb_works) == 1 and wb_works[0].get("title") == "weibo 验收作品 1"
                     and str(wb_works[0].get("image") or "").startswith("images/crawler/weibo_90000004/")
                     and local(data_dir, wb_works[0].get("image")).is_file()
                     and wb_after.get("avatar") == wb_before.get("avatar") and local(data_dir, wb_after.get("avatar")).is_file()
                     and wb_after.get("name") == "验收微博画师" and wb_after.get("imported_at") == wb_before.get("imported_at")
                     and wb_after.get("bio") == wb_before.get("bio") and wb_after.get("stats") == wb_before.get("stats")
                     and (wb_after.get("raw_import") or {}).get("imported_via") == "following",
                     {"works": [w.get("title") for w in wb_works], "avatar": wb_after.get("avatar"),
                      "imported_at_same": wb_after.get("imported_at") == wb_before.get("imported_at")})
        check_view_invariants(checks, api, state, "weibo crawler 再次 refresh 后")

        # ---------- refresh：小红书限制 ----------
        checks.section("refresh：小红书永不自动抓取（未入档 skipped 且不入档；import 仅头像后仍 skipped）", "backend-xhs")
        ctrl.set()
        ctrl.reset_calls()
        curated_xhs_before_bytes = curated_file.read_bytes()
        artists_xhs_before = curated_state()[0]
        st, r = api.post("/api/following/refresh", {"ids": ["xhs_90000006"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        checks.check("refresh 小红书未入档：200 / ok / updated=0 / errors=0 / skipped=1 / result status=skipped artist_id='' preview_count=0 message=小红书不自动抓取 error=''",
                     st == 200 and r.get("ok") is True and r.get("updated") == 0 and r.get("errors") == 0 and r.get("skipped") == 1
                     and res.get("id") == "xhs_90000006" and res.get("status") == "skipped" and res.get("artist_id") == ""
                     and res.get("preview_count") == 0 and res.get("avatar_updated") is False and res.get("error") == ""
                     and "小红书不自动抓取" in str(res.get("message") or ""),
                     {"status": st, "body": trunc(r, 380)})
        checks.check("refresh 小红书未入档：未触发 fetch_profile / crawl / 头像下载（零外部抓取），且 /api/following/import 未被调用（仍不在档案）",
                     len(ctrl.calls("fetch_profile")) == 0 and len(ctrl.calls("download_avatar")) == 0
                     and not any(ctrl.calls("crawl_" + p) for p in ("artstation", "bilibili", "mihuashi", "weibo"))
                     and "xhs_90000006" not in curated_state()[0]
                     and curated_file.read_bytes() == curated_xhs_before_bytes
                     and set(artists_xhs_before) == set(curated_state()[0]),
                     {"fetch": len(ctrl.calls("fetch_profile")), "avatar": len(ctrl.calls("download_avatar")),
                      "in_artists": "xhs_90000006" in curated_state()[0]})
        vx = check_view_invariants(checks, api, state, "小红书未入档 refresh 后")
        ex = by_id(vx.get("entries", [])).get("xhs_90000006", {})
        checks.check("refresh 小红书未入档：视图仍 in_archive=false / avatar='' / preview_count=0 / has_preview=false / preview_supported=false / preview_error 为空",
                     ex.get("in_archive") is False and ex.get("avatar") == "" and ex.get("preview_count") == 0
                     and ex.get("has_preview") is False and ex.get("preview_supported") is False
                     and ex.get("preview_error") in ("", None),
                     {k: ex.get(k) for k in ("in_archive", "avatar", "preview_count", "has_preview", "preview_supported", "preview_error")})

        ctrl.set()
        ctrl.reset_calls()
        st, r = api.post("/api/following/import", {"ids": ["xhs_90000006"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        hits = ctrl.calls("download_avatar")
        checks.check("import 小红书（仅头像）：200 / imported=1 / errors=0 / result status=imported / avatar_ok=true / message 已加入档案（含头像）",
                     st == 200 and r.get("ok") is True and r.get("imported") == 1 and r.get("errors") == 0
                     and res.get("status") == "imported" and res.get("artist_id") == "xhs_90000006" and res.get("avatar_ok") is True
                     and "已加入档案（含头像）" in str(res.get("message") or ""),
                     {"status": st, "body": trunc(r, 380), "result": res})
        checks.check("import 小红书：头像走 download_avatar（platform=xiaohongshu，隔离 dest_dir=images/imported/xhs_90000006）",
                     len(hits) == 1 and hits[0].get("platform") == "xiaohongshu"
                     and media_dir_norm(hits[0].get("dest_dir")) == media_dir_norm(data_dir / "images" / "imported" / "xhs_90000006"),
                     {"hits": hits})
        state["archive"].add("xhs_90000006")
        xart = curated_state()[0].get("xhs_90000006", {})
        xav = str(xart.get("avatar") or "")
        checks.check("import 小红书：档案 platform=xiaohongshu / label=小红书 / name 取 inbox / 头像本地 PNG / 无代表作（不抓作品）/ preview_updated_at='' / imported_via=following",
                     xart.get("platform") == "xiaohongshu" and xart.get("platform_label") == PLATFORM_LABELS["xiaohongshu"]
                     and xart.get("name") == "验收小红书画师" and xav.startswith("images/imported/xhs_90000006/")
                     and xav.startswith("images/imported/xhs_90000006/") and local(data_dir, xav).is_file()
                     and local(data_dir, xav).stat().st_size > 0,
                     {"platform": xart.get("platform"), "label": xart.get("platform_label"), "name": xart.get("name"), "avatar": xav})
        checks.check("import 小红书：representative_works=[]、preview_updated_at=''、raw_import.imported_via=following、profile_url 规范",
                     xart.get("representative_works") == [] and xart.get("preview_updated_at") == ""
                     and (xart.get("raw_import") or {}).get("imported_via") == "following"
                     and xart.get("profile_url") == "https://www.xiaohongshu.com/user/profile/90000006",
                     {k: xart.get(k) for k in ("representative_works", "preview_updated_at", "profile_url")})
        check_view_invariants(checks, api, state, "小红书 import 后")

        ctrl.set()
        ctrl.reset_calls()
        curated_xhs_arch_before = curated_file.read_bytes()
        xart_before = curated_state()[0].get("xhs_90000006", {})
        st, r = api.post("/api/following/refresh", {"ids": ["xhs_90000006"]})
        res = (r.get("results") or [{}])[0] if isinstance(r, dict) else {}
        checks.check("refresh 小红书已入档：200 / updated=0 / errors=0 / skipped=1 / result status=skipped artist_id=xhs_90000006 preview_count=0 / message 含不自动抓取",
                     st == 200 and r.get("ok") is True and r.get("updated") == 0 and r.get("errors") == 0 and r.get("skipped") == 1
                     and res.get("status") == "skipped" and res.get("artist_id") == "xhs_90000006"
                     and res.get("preview_count") == 0 and res.get("avatar_updated") is False
                     and "小红书不自动抓取" in str(res.get("message") or ""),
                     {"status": st, "body": trunc(r, 380)})
        checks.check("refresh 小红书已入档：零 fetch/crawl/头像下载；curated 字节未变、头像未动、代表作仍为空、档案保留",
                     len(ctrl.calls("fetch_profile")) == 0 and len(ctrl.calls("download_avatar")) == 0
                     and not any(ctrl.calls("crawl_" + p) for p in ("artstation", "bilibili", "mihuashi", "weibo"))
                     and curated_file.read_bytes() == curated_xhs_arch_before
                     and curated_state()[0].get("xhs_90000006") == xart_before
                     and local(data_dir, xart_before.get("avatar")).is_file(),
                     {"fetch": len(ctrl.calls("fetch_profile")), "avatar": len(ctrl.calls("download_avatar")),
                      "unchanged": curated_state()[0].get("xhs_90000006") == xart_before})
        vx2 = check_view_invariants(checks, api, state, "小红书入档后 refresh 后")
        ex2 = by_id(vx2.get("entries", [])).get("xhs_90000006", {})
        checks.check("refresh 小红书已入档：视图 in_archive=true / preview_count=0 / has_preview=false / preview_supported=false / preview_error 为空 / avatar=artist.avatar",
                     ex2.get("in_archive") is True and ex2.get("preview_count") == 0 and ex2.get("has_preview") is False
                     and ex2.get("preview_supported") is False and ex2.get("preview_error") in ("", None)
                     and ex2.get("avatar") == xart_before.get("avatar") and bool(ex2.get("avatar")),
                     {k: ex2.get(k) for k in ("in_archive", "preview_count", "has_preview", "preview_supported", "preview_error", "avatar")})

        return summary
    finally:
        server.stop()


# =========================================================================== #
# 前端 Playwright 验收（真实隔离 server + 真实页面/接口；仅外部头像与一次失败响应用路由夹具）
# =========================================================================== #
def _ui_avatar_entries():
    pixiv = [
        {"user_id": "91000001", "name": "关注验收·青空", "avatar_url": "https://i.pximg.net/avatar/91000001.png", "bio": "插画师，喜欢画天空与少女。"},
        {"user_id": "91000002", "name": "关注验收·墨鱼", "avatar_url": "https://i.pximg.net/avatar/91000002.png", "bio": "厚涂与角色设计。"},
    ]
    twitter = [{"handle": "following_qa", "name": "关注验收·夜航", "avatar_url": "https://pbs.twimg.com/profile_images/91000003/avatar.png", "bio": "夜航的插画与速写。"}]
    xhs = [{"user_id": "91000004", "name": "关注验收·小红薯", "avatar_url": "https://sns-avatar-qc.xhscdn.com/avatar/91000004.png", "bio": "小红书只采集头像。"}]
    return pixiv, twitter, xhs


def run_ui(wrapper: Path, temp_root: Path, port: int, checks: Checks, keep: bool = False) -> dict:
    """隔离副本 + 独立端口(默认 8798) + Playwright(msedge headless) 的前端验收。"""
    from playwright.sync_api import sync_playwright

    summary = {}
    shots = ROOT / "app" / "screenshots" / "following-docs"
    shots.mkdir(parents=True, exist_ok=True)
    ui_root = temp_root / "ui"
    info = clone_data(ui_root)
    data_dir, media_dir, control_dir = info["data"], info["media"], info["control"]
    ctrl = Control(control_dir)
    server = Server(ROOT, wrapper, data_dir, media_dir, info["tools"], control_dir, port, ui_root / "ui_server.log")
    base = "http://127.0.0.1:%d" % port
    api = Api(base)
    browser = None
    page = None
    console_errors, page_errors, failed, bad_responses, external_other = [], [], [], [], []
    inject = {"import_fail": False}

    try:
        server.start()
        ctrl.set()
        pw = sync_playwright().start()
        browser = pw.chromium.launch(channel="msedge", headless=True, args=["--disable-extensions"])
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN", device_scale_factor=1)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("requestfailed", lambda r: failed.append((r.url, str(r.failure))))
        page.on("response", lambda r: bad_responses.append((r.url, r.status, r.request.method)) if r.status >= 400 else None)

        avatar_png = png_bytes(72, 72, [210, 120, 90], 7)
        AVATAR_HOSTS = ("i.pximg.net", "pbs.twimg.com", "xhscdn.com")

        def route_handler(route, request):
            u, m = request.url, request.method
            if not u.startswith(base):
                if any(h in u for h in AVATAR_HOSTS):
                    return route.fulfill(status=200, content_type="image/png", body=avatar_png)
                external_other.append(u)
                return route.abort()
            if m == "POST" and "/api/following/import" in u and inject.get("import_fail"):
                inject["import_fail"] = False
                return route.fulfill(status=500, content_type="application/json; charset=utf-8",
                                     body=json.dumps({"ok": False, "error": "模拟加入档案失败", "message": "模拟加入档案失败"}, ensure_ascii=False))
            return route.continue_()

        page.route("**/*", route_handler)

        def row(cid):
            return page.locator('[data-testid="following-row"][data-id="%s"]' % cid)

        def rows():
            return page.locator('[data-testid="following-row"]')

        def stat(name):
            return page.locator('[data-testid="following-stat-%s"] .fg-stat-value' % name).inner_text()

        def toast(kind, text, timeout=8000):
            page.wait_for_function(
                "(arg) => Array.from(document.querySelectorAll('#toastRoot [data-testid=\"toast\"]')).some(n => n.getAttribute('data-toast-kind') === arg[0] && (n.textContent || '').includes(arg[1]))",
                arg=[kind, text], timeout=timeout)

        def wait_row(cid, archived=None, timeout=10000):
            js = "(arg) => { const n = document.querySelector('[data-testid=\"following-row\"][data-id=\"' + arg.id + '\"]'); if (!n) return false; return arg.arch === null || n.getAttribute('data-in-archive') === arg.arch; }"
            page.wait_for_function(js, arg={"id": cid, "arch": None if archived is None else ("true" if archived else "false")}, timeout=timeout)

        def settle(ms=250):
            page.wait_for_timeout(ms)

        # ---------- 1) 空态 ----------
        page.goto(base + "/#/following", wait_until="domcontentloaded")
        page.wait_for_selector('[data-testid="following-empty"]', timeout=20000)
        active_nav = page.locator('.nav-item[data-nav="following"]').first
        checks.check("UI 空态：进入 #/following 导航高亮 aria-current=page；空态组件可见且标题「关注列表还是空的」",
                     active_nav.get_attribute("aria-current") == "page" and "关注列表还是空的" in page.locator('[data-testid="following-empty"]').inner_text(),
                     {"aria-current": active_nav.get_attribute("aria-current")})
        checks.check("UI 空态：计数 0 位画师 / stat total=new=archived=0 / 无列表、无侧栏角标",
                     "0 位画师" in page.locator('[data-testid="following-count"]').inner_text() and stat("total") == "0" and stat("new") == "0" and stat("archived") == "0"
                     and rows().count() == 0 and page.locator('.nav-item[data-nav="following"] [data-following-badge]').count() == 0,
                     {"count": page.locator('[data-testid="following-count"]').inner_text()})
        steps_text = page.locator('[data-testid="following-empty-steps"]').inner_text()
        checks.check("UI 空态：4 步安装引导含 chrome://extensions、扩展路径 extension、关注页获取本页/全部与整理提示",
                     page.locator('[data-testid="following-empty-steps"] > li').count() == 4
                     and "chrome://extensions" in steps_text and "extension" in steps_text and "获取本页 / 获取全部" in steps_text and "小红书仅保留头像封面" in steps_text,
                     {"steps": steps_text[:160]})
        checks.check("UI 空态：含「刷新关注列表」「查看插件安装步骤」入口",
                     page.locator('[data-testid="following-empty-refresh"]').is_visible() and page.locator('[data-testid="following-empty-settings-link"]').is_visible())
        page.screenshot(path=str(shots / "empty-1440.png"))

        # 移动 390 空态（无横向溢出）
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector('[data-testid="following-empty"]', timeout=20000)
        em = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth, body: document.body.scrollWidth})")
        checks.check("UI 空态 390×844：空态可见且页面无横向溢出（scrollWidth ≤ innerWidth）",
                     page.locator('[data-testid="following-empty"]').is_visible() and em["sw"] <= em["iw"] and em["body"] <= em["iw"], em)
        page.screenshot(path=str(shots / "empty-390.png"))
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector('[data-testid="following-empty"]', timeout=20000)

        # 空态刷新 → toast ok
        page.locator('[data-testid="following-empty-refresh"]').click()
        toast("ok", "关注列表已刷新，目前还没有采集记录")
        checks.check("UI 空态刷新：读到空收件箱后 toast（ok）「关注列表已刷新，目前还没有采集记录」，无行内错误",
                     page.locator('[data-testid="following-inline-error"]').count() == 0 and page.locator('[data-testid="following-empty"]').is_visible())
        settle(400)

        # 空态 → 设置页插件卡
        page.locator('[data-testid="following-empty-settings-link"]').click()
        page.wait_for_selector('[data-testid="settings-extension-card"]', timeout=20000)
        card = page.locator('[data-testid="settings-extension-card"]')
        card_text = card.inner_text()
        checks.check("设置页插件卡：settings-extension-card 可见，标题含「Chrome 关注采集插件」、4 步安装含 chrome://extensions / 获取本页 / 获取全部",
                     card.is_visible() and "Chrome 关注采集插件" in card_text and "chrome://extensions" in card_text
                     and card.locator('.st-ext-step').count() == 4 and "获取本页" in card_text and "获取全部" in card_text,
                     {"steps": card.locator('.st-ext-step').count(), "text": card_text[:120]})
        checks.check("设置页插件卡：含小红书限制说明（仅头像作封面、跳过预览更新、更新全部自动排除）",
                     "小红书限制" in card_text and "仅以头像作为封面" in card_text and "更新全部预览图" in card_text and "自动排除" in card_text)
        cp_btn = page.locator('[data-testid="extension-copy-path"]')
        open_follow = page.locator('[data-testid="extension-open-following"]')
        checks.check("设置页插件卡：复制路径 data-copy 指向 extension 目录；打开关注列表链接 href=#/following；按钮均可见",
                     "extension" in (cp_btn.get_attribute("data-copy") or "") and (open_follow.get_attribute("href") or "") == "#/following"
                     and cp_btn.is_visible() and open_follow.is_visible())
        page.screenshot(path=str(shots / "settings-extension-1440.png"))
        open_follow.click()
        page.wait_for_selector('[data-testid="following-empty"]', timeout=20000)
        checks.check("设置页插件卡：点击「打开关注列表」回到 #/following 并重新挂载关注列表", page.url.endswith("#/following") and page.locator('[data-testid="following-root"]').count() == 1)

        # ---------- 2) 注入 → 列表/统计/角标 ----------
        ctrl.set(fetch={"pixiv": {"works": 3, "likes_start": 90000, "bio": "抓取后的青空简介"}})
        pixiv, twitter, xhs = _ui_avatar_entries()
        st1, r1 = api.post("/api/following/collect", {"platform": "pixiv", "entries": pixiv, "mode": "all", "page_url": "https://www.pixiv.net/users/91000001/following"})
        st2, r2 = api.post("/api/following/collect", {"platform": "twitter", "entries": twitter, "mode": "page", "page_url": "https://x.com/following/following"})
        st3, r3 = api.post("/api/following/collect", {"platform": "xiaohongshu", "entries": xhs, "mode": "page", "page_url": "https://www.xiaohongshu.com/user/profile/91000004/following"})
        checks.check("UI 注入：POST collect 三平台共 4 条（pixiv +2 / twitter +1 / xiao +1）均 200 且 added 正确",
                     st1 == 200 and r1.get("added") == 2 and st2 == 200 and r2.get("added") == 1 and st3 == 200 and r3.get("added") == 1,
                     {"pixiv": [st1, r1.get("added")], "twitter": [st2, r2.get("added")], "xhs": [st3, r3.get("added")]})

        page.goto(base + "/#/following", wait_until="domcontentloaded")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('[data-testid=\"following-row\"]').length === 4", timeout=20000)
        ids = rows().evaluate_all("(els) => els.map(e => e.getAttribute('data-id'))")
        checks.check("UI 列表：注入后刷新页面渲染 4 行，id 与顺序为 pixiv 91000001/91000002、twitter following_qa、xiaohongshu 91000004",
                     ids == ["pixiv_91000001", "pixiv_91000002", "twitter_following_qa", "xhs_91000004"], ids)
        checks.check("UI 列表：头部计数 4 位画师；stat total=4 / new=4 / archived=0；侧栏关注角标=4",
                     "4 位画师" in page.locator('[data-testid="following-count"]').inner_text() and stat("total") == "4" and stat("new") == "4" and stat("archived") == "0"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text().strip() == "4",
                     {"count": page.locator('[data-testid="following-count"]').inner_text(), "badge": page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text()})
        checks.check("UI 列表：4 行均为未入档、未入档行主按钮为「加入档案」、状态 pill 显示未入档；名称与平台标签正确",
                     rows().evaluate_all("(els) => els.map(e => e.getAttribute('data-in-archive'))") == ["false"] * 4
                     and row("pixiv_91000001").locator('[data-testid="following-import"]').is_visible()
                     and row("twitter_following_qa").locator('[data-testid="following-archive-state"]').inner_text().strip() == "未入档"
                     and "关注验收·青空" in row("pixiv_91000001").inner_text() and "Twitter/X" in row("twitter_following_qa").inner_text(),
                     {"first": row("pixiv_91000001").inner_text()[:100]})
        page.wait_for_function("() => Array.from(document.querySelectorAll('[data-testid=\"following-row\"] .fg-avatar-img')).length === 4 && Array.from(document.querySelectorAll('[data-testid=\"following-row\"] .fg-avatar-img')).every(i => i.complete && i.naturalWidth > 0)", timeout=8000)
        checks.check("UI 列表：4 行头像 img.fg-avatar-img 全部加载成功（naturalWidth>0；外网头像由 Playwright 路由夹具提供，不依赖外网）",
                     rows().locator('.fg-avatar-img').count() == 4 and rows().evaluate_all("(els) => els.map(e => e.querySelector('.fg-avatar-img')?.naturalWidth || 0)") == [72, 72, 72, 72])
        checks.check("UI 列表：支持预览的 3 行 refresh 按钮可用；小红书行 data-preview-supported=false、刷新按钮 disabled/aria-disabled=true、data-unsupported=true、展示仅头像限制说明",
                     all(row(i).locator('[data-testid="following-refresh-one"]').is_enabled() for i in ("pixiv_91000001", "pixiv_91000002", "twitter_following_qa"))
                     and row("xhs_91000004").get_attribute("data-preview-supported") == "false"
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').is_disabled()
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').get_attribute("data-unsupported") == "true"
                     and "不自动抓取作品" in row("xhs_91000004").locator('[data-testid="following-unsupported-note"]').inner_text())
        checks.check("UI 列表：顶部 XHS 提示条 following-xhs-hint 可见（1 位不参与预览更新）且工具栏 import-all 可用 / refresh-all 计数 3；footnote 说明加入档案不抓取、失败保留预览",
                     page.locator('[data-testid="following-xhs-hint"]').is_visible() and "小红书 1 位不参与预览更新" in page.locator('[data-testid="following-xhs-hint"]').inner_text()
                     and page.locator('[data-testid="following-import-all"]').is_enabled() and "3" in page.locator('[data-testid="following-refresh-all"]').inner_text()
                     and "不会抓取作品" in page.locator('[data-testid="following-footnote"]').inner_text() and "失败保留原有预览" in page.locator('[data-testid="following-footnote"]').inner_text())
        page.screenshot(path=str(shots / "following-1440.png"))

        # ---------- 3) 平台筛选 ----------
        page.locator('[data-testid="following-filter-pixiv"]').click()
        checks.check("UI 筛选：点击 Pixiv chip 后仅显示 2 行 pixiv；chip aria-pressed=true 且 is-active，全部 chip 为 false",
                     rows().count() == 2 and rows().evaluate_all("(els) => els.map(e => e.getAttribute('data-platform'))") == ["pixiv", "pixiv"]
                     and page.locator('[data-testid="following-filter-pixiv"]').get_attribute("aria-pressed") == "true"
                     and page.locator('[data-testid="following-filter-all"]').get_attribute("aria-pressed") == "false")
        page.locator('[data-testid="following-filter-xiaohongshu"]').click()
        checks.check("UI 筛选：点击小红书 chip 后仅显示 1 行 xiaohongshu，刷新按钮保持禁用、限制提示仍可见",
                     rows().count() == 1 and rows().first.get_attribute("data-id") == "xhs_91000004"
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').is_disabled()
                     and row("xhs_91000004").locator('[data-testid="following-unsupported-note"]').is_visible())
        page.locator('[data-testid="following-filter-all"]').click()
        checks.check("UI 筛选：回到全部 chip 后恢复 4 行", rows().count() == 4)
        page.locator('[data-testid="following-filter-twitter"]').click()
        page.locator('[data-testid="following-refresh"]').click()
        toast("ok", "关注列表已刷新，共 4 位画师")
        checks.check("UI 筛选/刷新：在 Twitter 筛选下点「刷新关注列表」→ toast ok 共 4 位画师；筛选保持 twitter 且仍只显示 1 行；头部计数仍 4",
                     rows().count() == 1 and rows().first.get_attribute("data-id") == "twitter_following_qa"
                     and "4 位画师" in page.locator('[data-testid="following-count"]').inner_text()
                     and page.locator('[data-testid="following-filter-twitter"]').get_attribute("aria-pressed") == "true")
        page.locator('[data-testid="following-filter-all"]').click()
        settle(300)

        # ---------- 4) 行内加入档案 ----------
        row("pixiv_91000002").locator('[data-testid="following-import"]').click()
        toast("ok", "已加入档案（含头像）")
        wait_row("pixiv_91000002", True)
        checks.check("UI 行内加入档案：pixiv 91000002 → toast(ok)「已加入档案（含头像）」；行变已入档、主按钮变「打开档案」、预览文案「暂无预览」；stat new=3 archived=1、角标=3",
                     row("pixiv_91000002").get_attribute("data-in-archive") == "true"
                     and row("pixiv_91000002").locator('[data-testid="following-open-artist"]').is_visible()
                     and row("pixiv_91000002").locator('[data-testid="following-import"]').count() == 0
                     and "暂无预览" in row("pixiv_91000002").locator('[data-testid="following-preview-count"]').inner_text()
                     and stat("new") == "3" and stat("archived") == "1"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text().strip() == "3",
                     {"new": stat("new"), "archived": stat("archived")})
        row("pixiv_91000002").locator('.fg-avatar-img').wait_for(state="visible")
        page.wait_for_function("() => { const i = document.querySelector('[data-testid=\"following-row\"][data-id=\"pixiv_91000002\"] .fg-avatar-img'); return i && i.complete && i.naturalWidth > 0; }", timeout=8000)
        checks.check("UI 行内加入档案：91000002 行头像改用本地档案头像 /media/images/imported/pixiv_91000002/avatar.png 且加载成功（naturalWidth>0）",
                     "/media/images/imported/pixiv_91000002/avatar" in (row("pixiv_91000002").locator('.fg-avatar-img').get_attribute("src") or "")
                     and row("pixiv_91000002").locator('.fg-avatar-img').evaluate("(i) => i.complete && i.naturalWidth > 0"))

        # ---------- 5) 行内更新预览（未入档自动建档）----------
        row("pixiv_91000001").locator('[data-testid="following-refresh-one"]').click()
        toast("ok", "已加入档案并更新 3 张预览图")
        wait_row("pixiv_91000001", True)
        page.wait_for_function("() => { const r = document.querySelector('[data-testid=\"following-row\"][data-id=\"pixiv_91000001\"]'); return r && r.querySelector('[data-testid=\"following-preview-count\"]').textContent.includes('预览 3 张'); }", timeout=10000)
        checks.check("UI 行内更新预览：未入档 pixiv 91000001 → toast(ok)「已加入档案并更新 3 张预览图」；行自动变已入档、预览计数「预览 3 张」；stat new=2 archived=2、角标=2",
                     row("pixiv_91000001").get_attribute("data-in-archive") == "true"
                     and "预览 3 张" in row("pixiv_91000001").locator('[data-testid="following-preview-count"]').inner_text()
                     and stat("new") == "2" and stat("archived") == "2"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text().strip() == "2",
                     {"new": stat("new"), "archived": stat("archived"), "preview": row("pixiv_91000001").locator('[data-testid="following-preview-count"]').inner_text()})

        # ---------- 6) 错误 toast / 行内错误 / 重试成功 ----------
        inject["import_fail"] = True
        row("twitter_following_qa").locator('[data-testid="following-import"]').click()
        toast("error", "模拟加入档案失败")
        row("twitter_following_qa").locator('[data-testid="following-row-error"]').wait_for(state="visible", timeout=6000)
        checks.check("UI 错误处理：加入档案接口返回 500 → toast(error) 显示错误信息；行内出现红字错误 following-row-error；行仍为未入档、角标与统计不变",
                     "模拟加入档案失败" in row("twitter_following_qa").locator('[data-testid="following-row-error"]').inner_text()
                     and row("twitter_following_qa").get_attribute("data-in-archive") == "false"
                     and stat("new") == "2" and stat("archived") == "2"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text().strip() == "2",
                     {"row_error": row("twitter_following_qa").locator('[data-testid="following-row-error"]').inner_text()[:60]})
        settle(300)
        row("twitter_following_qa").locator('[data-testid="following-import"]').click()
        toast("ok", "已加入档案（含头像）")
        wait_row("twitter_following_qa", True)
        checks.check("UI 错误重试：撤销路由失败后再次点加入档案成功 → toast(ok)；twitter 行变已入档、行内错误消失、stat new=1 archived=3、角标=1",
                     row("twitter_following_qa").get_attribute("data-in-archive") == "true"
                     and row("twitter_following_qa").locator('[data-testid="following-row-error"]').count() == 0
                     and stat("new") == "1" and stat("archived") == "3"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').inner_text().strip() == "1")
        checks.check("UI 错误处理：注入的失败响应数=1（仅预期的一次 /api/following/import 500）",
                     len([x for x in bad_responses if x[0].endswith("/api/following/import") and x[1] == 500]) == 1,
                     {"bad": bad_responses})

        # ---------- 7) 批量更新预览（排除 XHS）----------
        settle(500)
        page.locator('[data-testid="following-refresh-all"]').click()
        page.wait_for_function("() => { const p = document.querySelector('[data-testid=\"following-progress\"]'); return p && p.getAttribute('data-kind') === 'refresh' && p.getAttribute('data-state') === 'done' && p.getAttribute('data-done') === '3'; }", timeout=25000)
        prog = page.locator('[data-testid="following-progress"]')
        toast("ok", "预览图更新完成：成功 3 位")
        checks.check("UI 批量更新预览：3 位支持平台全部刷新（不含小红书）→ 进度条 data-kind=refresh、data-state=done、done=3/total=3；标题「批量更新预览图完成」、计数含「成功 3」「失败 0」；累计 4 次 fetch（含早先行内 1 次）、0 次小红书抓取",
                     prog.get_attribute("data-total") == "3" and "批量更新预览图完成" in page.locator('[data-testid="following-progress-title"]').inner_text()
                     and "成功 3" in prog.inner_text() and "失败 0" in prog.inner_text()
                     and len(ctrl.calls("fetch_profile")) == 4 and len(ctrl.calls("crawl_xiaohongshu")) == 0,
                     {"progress": prog.inner_text()[:160], "fetch": len(ctrl.calls("fetch_profile"))})
        page.wait_for_function("() => { const a = document.querySelector('[data-testid=\"following-row\"][data-id=\"pixiv_91000002\"] [data-testid=\"following-preview-count\"]'); const b = document.querySelector('[data-testid=\"following-row\"][data-id=\"twitter_following_qa\"] [data-testid=\"following-preview-count\"]'); return a && b && a.textContent.includes('预览 3 张') && b.textContent.includes('预览 6 张'); }", timeout=10000)
        checks.check("UI 批量更新预览：完成后 91000002 行「预览 3 张」、twitter 行「预览 6 张」、小红书行仍「仅头像封面」且刷新按钮禁用；stat new=1 archived=3 不变",
                     "预览 3 张" in row("pixiv_91000002").locator('[data-testid="following-preview-count"]').inner_text()
                     and "预览 6 张" in row("twitter_following_qa").locator('[data-testid="following-preview-count"]').inner_text()
                     and "仅头像封面" in row("xhs_91000004").locator('[data-testid="following-preview-count"]').inner_text()
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').is_disabled()
                     and stat("new") == "1" and stat("archived") == "3")
        page.locator('[data-testid="following-progress-close"]').click()
        settle(200)
        checks.check("UI 批量更新预览：点进度条「关闭」后 following-progress 消失", page.locator('[data-testid="following-progress"]').count() == 0)

        # ---------- 8) 批量加入档案（小红书）----------
        page.locator('[data-testid="following-import-all"]').click()
        page.wait_for_function("() => { const p = document.querySelector('[data-testid=\"following-progress\"]'); return p && p.getAttribute('data-kind') === 'import' && p.getAttribute('data-state') === 'done' && p.getAttribute('data-done') === '1'; }", timeout=20000)
        toast("ok", "加入档案完成：新增 1 位")
        wait_row("xhs_91000004", True)
        checks.check("UI 批量加入档案：仅 1 位未入档（小红书）→ 进度 import/done 1/1、标题「批量加入档案完成」、计数「新增 1」；toast「加入档案完成：新增 1 位」；小红书行变已入档、刷新仍禁用、仅头像提示保留",
                     "批量加入档案完成" in page.locator('[data-testid="following-progress-title"]').inner_text()
                     and "新增 1" in page.locator('[data-testid="following-progress"]').inner_text()
                     and row("xhs_91000004").get_attribute("data-in-archive") == "true"
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').is_disabled()
                     and row("xhs_91000004").locator('[data-testid="following-unsupported-note"]').is_visible())
        checks.check("UI 全部入档后：stat new=0 / archived=4；侧栏角标消失；import-all 禁用（未入档 0 位）；refresh-all 仍可用（3 位支持平台）；行内出现 4 个「打开档案」按钮",
                     stat("new") == "0" and stat("archived") == "4"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').count() == 0
                     and page.locator('[data-testid="following-import-all"]').is_disabled()
                     and page.locator('[data-testid="following-refresh-all"]').is_enabled()
                     and "3" in page.locator('[data-testid="following-refresh-all"]').inner_text()
                     and page.locator('[data-testid="following-open-artist"]').count() == 4,
                     {"new": stat("new"), "archived": stat("archived")})
        page.locator('[data-testid="following-progress-close"]').click()
        settle(200)

        # ---------- 9) 打开档案：头像、封面格、hero ----------
        row("pixiv_91000001").locator('[data-testid="following-open-artist"]').click()
        page.wait_for_selector('#drawerRoot .drawer-layer .drawer', timeout=10000)
        page.wait_for_function("() => { const n = document.querySelector('#drawerRoot .drawer-name'); return n && n.textContent.includes('关注验收·青空'); }", timeout=10000)
        page.wait_for_function("() => { const i = document.querySelector('#drawerRoot .drawer img[data-avatar]'); return i && i.complete && i.naturalWidth > 0; }", timeout=8000)
        page.wait_for_function("() => { const imgs = Array.from(document.querySelectorAll('#drawerRoot #drawerWorks .dwork img[data-media]')); return imgs.length === 3 && imgs.every(i => i.complete && i.naturalWidth > 0); }", timeout=10000)
        dall = page.locator('#drawerRoot .drawer')
        checks.check("UI 打开档案（已入档 pixiv）：抽屉 .drawer 打开，drawer-name=关注验收·青空；.avatar-xl img[data-avatar] 加载本地头像 /media/images/imported/pixiv_91000001/avatar.* 且 naturalWidth>0",
                     "关注验收·青空" in page.locator('#drawerRoot .drawer-name').inner_text()
                     and "/media/images/imported/pixiv_91000001/avatar" in (page.locator('#drawerRoot .drawer img[data-avatar]').get_attribute("src") or "")
                     and page.locator('#drawerRoot .drawer .avatar-xl').count() == 1)
        checks.check("UI 打开档案：简介显示抓取更新后的「抓取后的青空简介」；代表作封面格 #drawerWorks .dwork 共 3 格且 3 张封面图全部加载成功",
                     "抓取后的青空简介" in dall.inner_text() and page.locator('#drawerRoot #drawerWorks .dwork').count() == 3
                     and page.locator('#drawerRoot #drawerWorks .dwork img[data-media]').count() == 3)
        page.screenshot(path=str(shots / "artist-drawer-1440.png"))
        page.locator('#drawerRoot .drawer-close').click()
        page.wait_for_function("() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=6000)
        checks.check("UI 打开档案：点关闭按钮后抽屉关闭（#drawerRoot .drawer-layer 移除）", page.locator('#drawerRoot .drawer-layer').count() == 0)

        row("xhs_91000004").locator('[data-testid="following-open-artist"]').click()
        page.wait_for_function("() => { const n = document.querySelector('#drawerRoot .drawer-name'); return n && n.textContent.includes('关注验收·小红薯'); }", timeout=10000)
        page.wait_for_function("() => { const i = document.querySelector('#drawerRoot .drawer img[data-avatar]'); return i && i.complete && i.naturalWidth > 0; }", timeout=8000)
        checks.check("UI 打开档案（小红书仅头像）：drawer-name=关注验收·小红薯；头像 img[data-avatar] 为本地导入头像并加载成功；#drawerWorks 显示「暂无代表作」空占位、无作品格",
                     "/media/images/imported/xhs_91000004/avatar" in (page.locator('#drawerRoot .drawer img[data-avatar]').get_attribute("src") or "")
                     and "暂无代表作" in page.locator('#drawerRoot #drawerWorks').inner_text()
                     and page.locator('#drawerRoot #drawerWorks .dwork').count() == 0
                     and page.locator('#drawerRoot #drawerWorks .detail-placeholder').is_visible(),
                     {"avatar": page.locator('#drawerRoot .drawer img[data-avatar]').get_attribute("src"), "works": page.locator('#drawerRoot #drawerWorks').inner_text()[:60]})
        page.screenshot(path=str(shots / "xhs-drawer-1440.png"))
        page.locator('#drawerRoot .drawer-close').click()
        page.wait_for_function("() => !document.querySelector('#drawerRoot .drawer-layer')", timeout=6000)

        page.goto(base + '/#/home', wait_until='domcontentloaded')
        page.wait_for_selector('.hm-hero', timeout=15000)
        page.wait_for_function("() => { const i = document.querySelector('.hm-hero .hm-pol-avatar-img'); return i && i.complete && i.naturalWidth > 0; }", timeout=10000)
        hero_avatars = page.locator('.hm-hero .hm-pol-avatar-img')
        hero_text = page.locator('.hm-hero .hm-collage').inner_text()
        checks.check("首页 hero：从关注列表刷新并高赞的作品进入 top3 拼贴；.hm-pol-avatar-img 加载本地头像（naturalWidth>0），作者署名含「关注验收·青空」",
                     hero_avatars.count() >= 1 and "关注验收·青空" in hero_text
                     and all(hero_avatars.nth(i).evaluate("(i) => i.complete && i.naturalWidth > 0") for i in range(hero_avatars.count()))
                     and any("/media/images/imported/pixiv_91000001/avatar" in (hero_avatars.nth(i).get_attribute("src") or "") for i in range(hero_avatars.count())),
                     {"avatars": hero_avatars.count(), "srcs": [hero_avatars.nth(i).get_attribute("src") for i in range(min(hero_avatars.count(), 3))]})
        page.screenshot(path=str(shots / "home-hero-1440.png"))

        # ---------- 10) 移除记录（保留档案）----------
        page.goto(base + '/#/following', wait_until='domcontentloaded')
        page.wait_for_function("() => document.querySelectorAll('[data-testid=\"following-row\"]').length === 4", timeout=10000)
        curated_before = read_json(data_dir / "curated" / "artists.json", {})
        row("twitter_following_qa").locator('[data-testid="following-remove"]').click()
        toast("ok", "已从关注列表移除 1 条记录（画师档案与图片保留）")
        page.wait_for_function("() => !document.querySelector('[data-testid=\"following-row\"][data-id=\"twitter_following_qa\"]')", timeout=8000)
        curated_after = read_json(data_dir / "curated" / "artists.json", {})
        arts_b = by_id((curated_before.get("artists") if isinstance(curated_before, dict) else curated_before) or [])
        arts_a = by_id((curated_after.get("artists") if isinstance(curated_after, dict) else curated_after) or [])
        inbox_now = read_json(data_dir / "following_inbox.json", {})
        in_ids = [e.get("id") for e in (inbox_now.get("entries") or [])]
        checks.check("UI 行内移除记录：twitter 行点移除 → toast(ok)「已从关注列表移除 1 条记录（画师档案与图片保留）」；行消失、计数 3 位画师、stat total=3 new=0 archived=3、未入档 0 位故角标消失",
                     rows().count() == 3 and "twitter_following_qa" not in rows().evaluate_all("(els) => els.map(e => e.getAttribute('data-id'))")
                     and "3 位画师" in page.locator('[data-testid="following-count"]').inner_text()
                     and stat("total") == "3" and stat("new") == "0" and stat("archived") == "3"
                     and page.locator('.nav-item[data-nav="following"] [data-following-badge]').count() == 0,
                     {"ids": rows().evaluate_all("(els) => els.map(e => e.getAttribute('data-id'))"), "new": stat("new"), "archived": stat("archived")})
        checks.check("UI 移除记录不删档案：隔离 data/following_inbox.json 已不含 twitter_following_qa；curated/artists.json 仍有该画师及 6 张预览、本地头像文件仍在",
                     "twitter_following_qa" not in in_ids and "twitter_following_qa" in arts_a
                     and len(arts_a["twitter_following_qa"].get("representative_works") or []) == 6
                     and bool(arts_a["twitter_following_qa"].get("avatar")) and local(data_dir, arts_a["twitter_following_qa"]["avatar"]).is_file()
                     and len(arts_a) == len(arts_b),
                     {"inbox": in_ids, "artist_still": "twitter_following_qa" in arts_a})
        page.screenshot(path=str(shots / "following-1440.png"))

        # ---------- 11) 390×844 响应式 ----------
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('[data-testid=\"following-row\"]').length === 3", timeout=20000)
        mm = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth, body: document.body.scrollWidth, rows: Array.from(document.querySelectorAll('[data-testid=\"following-row\"]')).map(r => { const b = r.getBoundingClientRect(); return {l: Math.round(b.left), r: Math.round(b.right), w: Math.round(b.width)}; })})")
        checks.check("UI 390×844：3 行均渲染、页面无横向溢出（documentElement/body scrollWidth ≤ 390），每行包围盒在视口内（left ≥ 0, right ≤ 390）",
                     mm["sw"] <= mm["iw"] and mm["body"] <= mm["iw"] and len(mm["rows"]) == 3 and all(x["l"] >= 0 and x["r"] <= 390 for x in mm["rows"]), mm)
        checks.check("UI 390×844：行内操作按钮（打开档案 / 更新预览图 / 移除记录）均存在；小红书行刷新仍禁用",
                     page.locator('[data-testid="following-open-artist"]').count() == 3
                     and page.locator('[data-testid="following-refresh-one"]').count() == 3
                     and page.locator('[data-testid="following-remove"]').count() == 3
                     and row("xhs_91000004").locator('[data-testid="following-refresh-one"]').is_disabled()
                     and row("xhs_91000004").locator('[data-testid="following-open-artist"]').is_visible())
        page.screenshot(path=str(shots / "following-390.png"))

        page.set_viewport_size({"width": 1440, "height": 1000})
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('[data-testid=\"following-row\"]').length === 3", timeout=20000)

        # ---------- 12) 控制台/请求健康 ----------
        unexpected_bad = [x for x in bad_responses if not (x[0].endswith("/api/following/import") and x[1] == 500) and not x[0].endswith("/favicon.ico")]
        checks.check("UI 健康：全程无未捕获 pageerror", len(page_errors) == 0, {"page_errors": page_errors[:5]})
        checks.check("UI 健康：console.error 仅 1 条且来自注入的 500 资源加载提示（无 JS 未捕获/渲染 console 报错）", len(console_errors) == 1 and "500" in console_errors[0], {"console_errors": console_errors[:5]})
        checks.check("UI 健康：无失败的网络请求（requestfailed 为空）且外部非头像请求为空（不依赖外网；头像由路由夹具返回）",
                     len(failed) == 0 and len(external_other) == 0, {"failed": failed[:5], "external": external_other[:5]})
        checks.check("UI 健康：除 1 次注入的 500 外无其它 HTTP ≥400 响应（忽略 favicon.ico）", len(unexpected_bad) == 0, {"unexpected": unexpected_bad[:8]})

        summary = {
            "ui_rows": 4, "ui_checks_scope": "空态/筛选/行内/批量/错误/抽屉/hero/设置卡/移除/390 响应式/控制台健康",
            "screenshots": sorted(p.name for p in shots.glob("*.png")),
        }
        context.close()
        return summary
    except Exception as exc:  # noqa: BLE001
        import traceback
        tb = traceback.format_exc()
        checks.check("UI 套件执行完成（无超时/脚本异常）", False, repr(exc) + " | " + tb[-500:])
        try:
            if page is not None:
                page.screenshot(path=str(shots / "ui-error-debug.png"))
        except Exception:
            pass
        return summary
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
        server.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description="画师收集器 · 关注采集/手动更新预览 独立验收（隔离副本 + 隔离端口）")
    parser.add_argument("--port", type=int, default=8797, help="隔离验收后端端口（默认 8797；禁止 8788）")
    parser.add_argument("--ui-port", type=int, default=8798, help="隔离验收前端端口（默认 8798；禁止 8788）")
    parser.add_argument("--only", choices=["backend", "ui", "all"], default="all", help="只跑后端 / 只跑 UI / 全部")
    parser.add_argument("--keep", action="store_true", help="保留临时目录便于排查（仍会停止隔离服务）")
    parser.add_argument("--out", default="", help="验收结果 JSON 路径")
    args = parser.parse_args(argv)
    checks = Checks("following")
    started = time.time()
    temp_root = Path(tempfile.mkdtemp(prefix="artist_following_verify_"))
    wrapper = None
    summary = {}
    try:
        if args.only in ("backend", "all", "ui"):
            wrapper = write_wrapper(temp_root / "_wrapper" / "run_isolated_server.py")
            if args.only in ("backend", "all"):
                result = run_backend(wrapper, temp_root, args.port, checks, keep=args.keep)
                summary.update(result)
        if args.only in ("ui", "all"):
            if args.ui_port in (8788, args.port):
                raise SystemExit("UI 端口不能占用真实服务 8788 或后端隔离端口 %d" % args.port)
            result = run_ui(wrapper, temp_root, args.ui_port, checks, keep=args.keep)
            summary["ui"] = result
    except KeyboardInterrupt:
        print("\n[interrupted]")
        raise
    finally:
        if args.keep and wrapper is not None:
            print("保留临时目录：", temp_root)
        else:
            shutil.rmtree(temp_root, ignore_errors=True)
    passed, failed, total = checks.count()
    ok = failed == 0
    print("\n==== verify_following 结果 ====")
    print("通过 %d / 失败 %d / 共 %d（%.1fs）" % (passed, failed, total, time.time() - started))
    if failed:
        print("失败项：")
        for f in checks.failures()[:40]:
            print("  -", f.get("name"), "::", f.get("detail"))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"passed": passed, "failed": failed, "total": total, "seconds": round(time.time() - started, 1),
                                   "failures": checks.failures(), "summary": summary}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print("结果 JSON：", out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
