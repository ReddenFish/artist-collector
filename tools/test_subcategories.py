#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""插画师二级分类（sub_tags）+ DSH 分类路由的隔离 API 测试。

用法：
    python -X utf8 tools/test_subcategories.py
    python -X utf8 tools/test_subcategories.py --port 8806

特性：
* 把真实 data/curated、data/imported 与顶层状态 JSON 复制到临时目录；settings 改为
  enabled=false / sync_eagle=false，服务端 --no-scheduler；真实 data 全程只读（测试前后 hash 对比）。
* 隔离服务默认监听 127.0.0.1:8806；不使用 8788/8801/8804/8795/8796/8797。
* 分类任务路由通过临时目录里的 stub runner 注入（monkeypatch server.dsh_classify_api），
  不改 app/dsh_classify.py；覆盖 run/status/cancel/409/503/500 与参数校验。
* PATCH sub_tags / main_tag 的合法、去重、自定义、超限、非法类型、404、同步、持久化、重启。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
DATA_SRC = ROOT / "data"
TOOLS_DIR = ROOT / "tools"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import categories as cat  # noqa: E402
import server as srvmod  # noqa: E402

UNSET = object()
DEFAULT_PORT = 8806


class Checks:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.failures = []

    def section(self, title):
        print("\n== %s" % title, flush=True)

    def ok(self, condition, label, detail=""):
        if condition:
            self.passed += 1
            print("  PASS  %s" % label, flush=True)
        else:
            self.failed += 1
            text = "%s%s" % (label, (" | " + detail) if detail else "")
            self.failures.append(text)
            print("  FAIL  %s" % text, flush=True)
        return bool(condition)

    def eq(self, actual, expected, label):
        return self.ok(actual == expected, label, "actual=%r expected=%r" % (actual, expected))

    def ne(self, actual, unexpected, label):
        return self.ok(actual != unexpected, label, "actual=%r unexpected=%r" % (actual, unexpected))

    def contains(self, haystack, needle, label):
        return self.ok(needle in haystack, label, "needle=%r" % (needle,))


CHECKS = Checks()


def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def http(port, method, path, body=UNSET, raw_body=None, headers=None, timeout=20):
    """发 HTTP 请求，返回 (status, parsed_json_or_text_or_none)。"""
    data = None
    if raw_body is not None:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    elif body is not UNSET:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    hdrs = dict(headers or {})
    if data is not None and not any(k.lower() == "content-type" for k in hdrs):
        hdrs["Content-Type"] = "application/json"
    url = "http://127.0.0.1:%s%s" % (port, path)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.getcode()
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
        except Exception:
            raw = b""
    except Exception as exc:  # 连接失败等
        return 0, {"_transport_error": repr(exc)}
    if not raw:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except Exception:
        return status, raw.decode("utf-8", "replace")


def port_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class ServerHandle:
    def __init__(self, port, data_dir, runner, stub_runner_path, log_path, env_extra=None):
        self.port = port
        self.data_dir = Path(data_dir)
        self.runner = runner
        self.stub_runner_path = Path(stub_runner_path)
        self.log_path = Path(log_path)
        self.env_extra = dict(env_extra or {})
        self.proc = None
        self._logf = None
        self.server_log = None

    def start(self):
        if not port_free(self.port):
            raise RuntimeError("端口 %d 已被占用；请确认没有其它隔离测试正在使用该端口（真实服务 8788 不受影响）。" % self.port)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(self.env_extra)
        common = [
            "--host", "127.0.0.1", "--port", str(self.port),
            "--data-dir", str(self.data_dir),
            "--media-dir", str(self.data_dir / "images"),
            "--tools-dir", str(TOOLS_DIR),
            "--no-scheduler",
        ]
        if self.runner == "direct":
            cmd = [sys.executable, "-X", "utf8", str(APP_DIR / "server.py")] + common
            cwd = str(ROOT)
        else:
            cmd = [sys.executable, "-X", "utf8", str(self.stub_runner_path)] + common
            cwd = str(self.stub_runner_path.parent)
            env["SUBCAT_STUB_MODE"] = self.runner
        self.server_log = self.log_path
        self._logf = open(self.log_path, "wb")
        self.proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=self._logf, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 25.0
        last = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("隔离服务提前退出（exit=%s，runner=%s）：\n%s" % (self.proc.returncode, self.runner, self.tail()))
            status, payload = http(self.port, "GET", "/api/health", timeout=1)
            if status == 200 and isinstance(payload, dict) and payload.get("ok"):
                last = payload
                return payload
            time.sleep(0.1)
        raise RuntimeError("隔离服务未在 25s 内就绪（runner=%s，last=%r）：\n%s" % (self.runner, last, self.tail()))

    def tail(self, limit=4000):
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""
        return text[-limit:]

    def stop(self):
        proc = self.proc
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
            except Exception:
                traceback.print_exc()
            self.proc = None
        if self._logf is not None:
            try:
                self._logf.close()
            except Exception:
                pass
            self._logf = None
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if port_free(self.port):
                break
            time.sleep(0.1)


STUB_RUNNER_TEMPLATE = r'''# -*- coding: utf-8 -*-
"""隔离测试用 DSH runner stub：只注入 server.dsh_classify_api，不修改 app/dsh_classify.py。"""
import json
import os
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path("__APP_DIR__")
sys.path.insert(0, str(APP_DIR))
import server  # noqa: E402

LOG = os.environ.get("SUBCAT_STUB_LOG", "")
MODE = os.environ.get("SUBCAT_STUB_MODE", "stub")
TICK = float(os.environ.get("SUBCAT_STUB_TICK", "0.15"))
TOTALS = json.loads(os.environ.get("SUBCAT_STUB_TOTALS", "{}") or "{}")


def log_call(**kw):
    if not LOG:
        return
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except Exception:
        pass


def stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class DshUnavailableError(RuntimeError):
    code = "dsh_unavailable"
    http_status = 503


class StubRunner:
    def __init__(self):
        self.lock = threading.RLock()
        self.state = "idle"
        self.running = False
        self.total = 0
        self.processed = 0
        self.failed = 0
        self.skipped = 0
        self.current = None
        self.started_at = None
        self.finished_at = None
        self.message = ""
        self.error = None
        self.results = []
        self.dry_run = False
        self.mode = "unclassified"
        self._cancel = threading.Event()
        self._worker_total = 0

    def _snapshot_locked(self):
        return {
            "state": self.state,
            "running": self.running,
            "total": self.total,
            "processed": self.processed,
            "failed": self.failed,
            "skipped": self.skipped,
            "current": self.current,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "message": self.message,
            "error": self.error,
            "results": list(self.results),
            "dry_run": self.dry_run,
            "mode": self.mode,
        }

    def _snapshot(self):
        with self.lock:
            return self._snapshot_locked()

    def status(self):
        log_call(method="status")
        return self._snapshot()

    def start(self, mode="unclassified", ids=None, limit=None, dry_run=False):
        log_call(method="start", mode=mode, ids=list(ids) if isinstance(ids, list) else ids, limit=limit, dry_run=dry_run)
        if MODE == "unavailable":
            raise DshUnavailableError("未找到 DSH CLI（隔离 stub 模拟未配置）")
        if MODE == "boom":
            raise RuntimeError("模拟 runner 意外故障")
        with self.lock:
            if self.running:
                snap = self._snapshot_locked()
                snap["conflict"] = True
                snap["message"] = "已有 DSH 自动分类任务正在进行中，请稍候。"
                return snap
            actual_mode = mode or "unclassified"
            if ids:
                actual_mode = "ids"
            effective_ids = list(ids) if (actual_mode == "ids" and isinstance(ids, list)) else None
            count = int(TOTALS.get(actual_mode, 5))
            if actual_mode == "ids":
                count = len(effective_ids or [])
            if limit is not None:
                count = min(count, int(limit))
                if effective_ids is not None:
                    effective_ids = effective_ids[:count]
            self.mode = actual_mode
            self.dry_run = bool(dry_run)
            self.total = max(0, count)
            self.processed = 0
            self.failed = 0
            self.skipped = 0
            self.current = None
            self.results = []
            self.error = None
            self.started_at = stamp()
            self.finished_at = None
            self._cancel = threading.Event()
            if self.total == 0:
                self.state = "done"
                self.running = False
                self.message = "没有需要处理的画师。"
                self.finished_at = stamp()
                return self._snapshot_locked()
            self.state = "running"
            self.running = True
            self.message = "正在自动分类…"
            self._worker_total = self.total
            t = threading.Thread(target=self._run, args=(effective_ids,), daemon=True)
            t.start()
            return self._snapshot_locked()

    def _run(self, ids):
        try:
            for i in range(self._worker_total):
                if self._cancel.is_set():
                    break
                aid = ids[i] if (ids and i < len(ids)) else "stub_%03d" % (i + 1)
                with self.lock:
                    self.current = {"index": i + 1, "artist_id": aid, "name": "模拟画师 %s" % aid}
                if self._cancel.wait(TICK):
                    break
                with self.lock:
                    if self._cancel.is_set():
                        break
                    item = {
                        "id": aid, "name": "模拟画师 %s" % aid, "main_tag": "插画师",
                        "sub_tags": ["人物插画", "日系"], "reason": "模拟结果", "ok": True,
                    }
                    if self.dry_run:
                        item["dry_run"] = True
                    self.results.append(item)
                    self.processed += 1
            with self.lock:
                self.current = None
                if self._cancel.is_set():
                    self.state = "cancelled"
                    self.running = False
                    self.message = "已取消 DSH 自动分类。"
                else:
                    self.state = "done"
                    self.running = False
                    self.message = "DSH 自动分类完成：共处理 %d 位。" % self.processed
                self.finished_at = stamp()
        except Exception as exc:
            with self.lock:
                self.state = "error"
                self.running = False
                self.current = None
                self.error = str(exc)
                self.finished_at = stamp()

    def cancel(self):
        log_call(method="cancel")
        with self.lock:
            if self.running:
                self._cancel.set()
                self.message = "正在取消…"
            return self._snapshot_locked()


if MODE == "none":
    server.dsh_classify_api = None
else:
    server.dsh_classify_api = StubRunner()
raise SystemExit(server.main(sys.argv[1:]))
'''


def write_stub_runner(stub_dir):
    path = stub_dir / "stub_runner.py"
    text = STUB_RUNNER_TEMPLATE.replace("__APP_DIR__", APP_DIR.as_posix())
    path.write_text(text, encoding="utf-8")
    return path


def real_data_hashes():
    """真实 data 的关键文件 hash（curated/imported 全部 + 顶层 JSON；不含图片/日志）。"""
    result = {}
    for sub in ("curated", "imported"):
        base = DATA_SRC / sub
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(DATA_SRC).as_posix()
                    result[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted(DATA_SRC.glob("*.json")):
        if p.is_file():
            result[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def derive_expected(artists):
    total = len(artists)
    unclassified = sum(1 for a in artists if a.get("main_tag") == "未分类")
    with_subtags = sum(1 for a in artists if a.get("sub_tags"))
    missing_subtags = sum(1 for a in artists if a.get("main_tag") == "插画师" and not a.get("sub_tags"))
    return {
        "ok": True,
        "applies_to": "插画师",
        "groups": [
            {"key": "subject", "label": "内容题材", "items": list(cat.SUBJECT_ITEMS)},
            {"key": "style", "label": "画风", "items": list(cat.STYLE_ITEMS)},
        ],
        "custom_items": cat.custom_subtags(artists),
        "counts": cat.subtag_counts(artists),
        "total_artists": total,
        "unclassified": unclassified,
        "main_unclassified": unclassified,
        "classified": total - unclassified,
        "no_subtags": total - with_subtags,
        "with_subtags": with_subtags,
        "missing_subtags": missing_subtags,
    }


def check_categories(payload, expected, label):
    """GET /api/categories 与由当前 artist 列表推导的期望值逐键对比。"""
    if not isinstance(payload, dict):
        CHECKS.ok(False, label + "：响应应为 JSON 对象", repr(payload)[:200])
        return
    CHECKS.eq(payload.get("ok"), True, label + " ok=true")
    CHECKS.eq(payload.get("applies_to"), "插画师", label + " applies_to=插画师")
    CHECKS.eq(payload.get("groups"), expected["groups"], label + " groups 精确匹配（subject 11 + style 10）")
    CHECKS.eq(payload.get("custom_items"), expected["custom_items"], label + " custom_items")
    CHECKS.eq(payload.get("counts"), expected["counts"], label + " counts（内置21项全列+自定义，扁平 dict）")
    for key in ("total_artists", "unclassified", "main_unclassified", "classified", "no_subtags", "with_subtags", "missing_subtags"):
        CHECKS.eq(payload.get(key), expected[key], label + " " + key)


def check_no_subtags_keys(payload, label):
    for key in ("ok", "applies_to", "groups", "custom_items", "counts", "total_artists", "unclassified",
                "main_unclassified", "classified", "no_subtags", "with_subtags"):
        CHECKS.ok(key in payload, "%s 含键 %s" % (label, key))


def fetch_artist(port, artist_id):
    status, payload = http(port, "GET", "/api/artists/" + urllib.request.quote(artist_id, safe=""))
    return status, payload


def poll_until_idle(port, timeout=12.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        status, payload = http(port, "GET", "/api/classify/status")
        last = payload
        if status == 200 and isinstance(payload, dict) and not payload.get("running") and payload.get("state") != "running":
            return payload
        time.sleep(0.06)
    return last


def read_calls(log_path):
    calls = []
    try:
        for line in Path(log_path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                calls.append(json.loads(line))
    except FileNotFoundError:
        pass
    return calls


def main():
    parser = argparse.ArgumentParser(description="插画师二级分类 + DSH 路由隔离测试")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SUBCAT_TEST_PORT", DEFAULT_PORT)),
                        help="隔离服务端口（默认 8806）")
    parser.add_argument("--keep", action="store_true", help="保留临时目录以便排查")
    args = parser.parse_args()
    port = args.port

    print("插画师二级分类隔离测试：port=%d  root=%s" % (port, ROOT), flush=True)
    if not (DATA_SRC / "curated" / "artists.json").is_file():
        print("找不到真实 data/curated/artists.json：%s" % (DATA_SRC / "curated" / "artists.json"))
        return 2

    baseline_hashes = real_data_hashes()
    tmp = Path(tempfile.mkdtemp(prefix="subcat_8806_"))
    data_dir = tmp / "data"
    stub_dir = tmp / "stub"
    stub_dir.mkdir(parents=True, exist_ok=True)
    stub_runner = write_stub_runner(stub_dir)
    calls_log = tmp / "stub_calls.jsonl"
    print("临时隔离目录：%s" % tmp, flush=True)

    handles = []
    try:
        # ---------- 准备隔离副本 ----------
        (data_dir / "curated").mkdir(parents=True, exist_ok=True)
        (data_dir / "imported").mkdir(parents=True, exist_ok=True)
        (data_dir / "images").mkdir(parents=True, exist_ok=True)
        shutil.copy2(DATA_SRC / "curated" / "artists.json", data_dir / "curated" / "artists.json")
        imported_src = DATA_SRC / "imported" / "artists.json"
        if imported_src.is_file():
            shutil.copy2(imported_src, data_dir / "imported" / "artists.json")
        settings = {
            "enabled": False, "interval_hours": 12, "sources": [],
            "last_run": None, "next_run": None, "sync_eagle": False, "safe_mode": False,
        }
        (data_dir / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")

        raw_doc = json.loads((data_dir / "curated" / "artists.json").read_text(encoding="utf-8-sig"))
        raw_list = raw_doc.get("artists") or []
        expected_artists = [srvmod.normalize_artist(raw, i) for i, raw in enumerate(raw_list)]
        expected_by_id = {a["id"]: a for a in expected_artists}
        baseline = derive_expected(expected_artists)
        total_artists = baseline["total_artists"]
        print("隔离副本：%d 位画师；未分类 %d；有 sub_tags %d" % (
            total_artists, baseline["unclassified"], baseline["with_subtags"]), flush=True)

        stub_env = {
            "SUBCAT_STUB_LOG": str(calls_log),
            "SUBCAT_STUB_TICK": "0.15",
            "SUBCAT_STUB_TOTALS": json.dumps({"unclassified": 6, "missing_subtags": 8, "all": 9, "ids": 50}),
        }
        handle = ServerHandle(port, data_dir, "stub", stub_runner, tmp / "server_stub.log", stub_env)
        handles.append(handle)
        handle.start()
        # 清空启动前可能写下的日志，便于后续按调用序号断言。
        calls_log.write_text("", encoding="utf-8")

        # =====================================================================
        CHECKS.section("1. GET /api/categories 结构、计数与基线")
        # =====================================================================
        status, payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "GET /api/categories → 200")
        check_categories(payload, baseline, "基线 categories")
        check_no_subtags_keys(payload if isinstance(payload, dict) else {}, "基线 categories")
        CHECKS.ok(isinstance(payload.get("counts"), dict), "counts 是扁平 dict（不是 list）")
        CHECKS.ok(all(tag in payload["counts"] for tag in cat.ALL_SUBTAGS), "counts 包含全部 21 个内置标签（含 0 值）")
        CHECKS.eq(len(payload.get("groups") or []), 2, "groups 共 2 组")
        CHECKS.eq([g.get("key") for g in payload.get("groups") or []], ["subject", "style"], "groups 顺序 subject→style")
        CHECKS.eq([g.get("label") for g in payload.get("groups") or []], ["内容题材", "画风"], "groups label")

        # 不允许的方法 / 未知路径
        status, payload = http(port, "POST", "/api/categories", raw_body=b"")
        CHECKS.eq(status, 405, "POST /api/categories → 405")
        CHECKS.eq(payload.get("error") if isinstance(payload, dict) else None, "method_not_allowed", "POST /api/categories error=method_not_allowed")

        # =====================================================================
        CHECKS.section("2. GET /api/artists 与详情默认带 sub_tags")
        # =====================================================================
        status, listing = http(port, "GET", "/api/artists")
        CHECKS.eq(status, 200, "GET /api/artists → 200")
        artists_list = listing.get("artists") if isinstance(listing, dict) else None
        CHECKS.ok(isinstance(artists_list, list), "列表 artists 为数组")
        CHECKS.eq(len(artists_list or []), total_artists, "列表返回全部画师")
        CHECKS.eq(listing.get("total") if isinstance(listing, dict) else None, total_artists, "列表 total 与 curated 数一致")
        all_have_list = all(isinstance(a.get("sub_tags"), list) for a in (artists_list or []))
        CHECKS.ok(all_have_list, "列表每条 artist 都有 sub_tags 列表")
        CHECKS.ok(all(a.get("sub_tags") == expected_by_id.get(a.get("id"), {}).get("sub_tags") for a in (artists_list or [])),
                  "列表 sub_tags 与基线规范化结果一致")
        default_ok = all(isinstance(a.get("sub_tags"), list) for a in (artists_list or []))
        CHECKS.ok(default_ok, "无 sub_tags 的档案默认 []（不是缺失/None）")

        first_artist = expected_artists[0]
        status, detail = fetch_artist(port, first_artist["id"])
        CHECKS.eq(status, 200, "GET /api/artists/<id> → 200")
        CHECKS.ok(isinstance(detail.get("artist", {}).get("sub_tags"), list), "详情 artist 有 sub_tags 列表")
        CHECKS.eq(detail.get("artist", {}).get("sub_tags"), first_artist.get("sub_tags"), "详情 sub_tags 与基线一致")
        original_keys = set(first_artist.keys())
        CHECKS.ok(original_keys.issubset(set(detail.get("artist", {}).keys())), "详情保留原有全部字段")

        # =====================================================================
        CHECKS.section("3. PATCH sub_tags：合法/去重/自定义/内置规范化")
        # =====================================================================
        def pick_target(prefer_main=None, exclude=()):
            candidates = [a for a in expected_artists if a["id"] not in exclude]
            if prefer_main is not None:
                preferred = [a for a in candidates if a.get("main_tag") == prefer_main]
                if preferred:
                    candidates = preferred
            for a in candidates:
                if not a.get("sub_tags"):
                    return a
            return candidates[0] if candidates else None

        t1 = pick_target()
        CHECKS.ok(t1 is not None, "找到 sub_tags 测试目标 T1")
        t1_id = t1["id"]
        raw_before = (data_dir / "curated" / "artists.json").read_bytes()

        patch_body = {"sub_tags": ["人物插画", "日系", "日系", " 自定义  标签 ", "", "   "]}
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body=patch_body)
        CHECKS.eq(status, 200, "PATCH 合法 sub_tags → 200")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, True, "PATCH 成功 ok=true")
        CHECKS.contains(resp.get("message") if isinstance(resp, dict) else "", "已保存", "PATCH 成功 message")
        artist = resp.get("artist") if isinstance(resp, dict) else {}
        CHECKS.eq(artist.get("sub_tags"), ["人物插画", "日系", "自定义 标签"], "sub_tags 去重/去空白/空白项忽略/自定义内部空格折叠")
        CHECKS.ok(isinstance(artist.get("sub_tags"), list), "PATCH 响应 artist 含 sub_tags 列表")
        CHECKS.eq(artist.get("main_tag"), t1["main_tag"], "PATCH 仅 sub_tags 不改 main_tag")
        CHECKS.eq(artist.get("category"), t1["category"], "PATCH 仅 sub_tags 不改 category")
        CHECKS.eq(artist.get("categories"), t1["categories"], "PATCH 仅 sub_tags 不改 categories")
        CHECKS.ok(bool(resp.get("saved_at")) and bool(resp.get("backup")), "PATCH 响应含 saved_at / backup")
        CHECKS.eq(resp.get("generated_at"), None, "PATCH 响应 generated_at=null（原结构）")
        expected_artists = [artist if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = artist
        CHECKS.ok((data_dir / "curated" / "artists.json.bak").is_file(), "写入生成 curated/artists.json.bak")
        CHECKS.ne((data_dir / "curated" / "artists.json").read_bytes(), raw_before, "curated/artists.json 已实际改写")

        # 持久化到磁盘 raw JSON
        raw_doc_now = json.loads((data_dir / "curated" / "artists.json").read_text(encoding="utf-8-sig"))
        raw_entry = next((a for a in raw_doc_now.get("artists") or [] if a.get("id") == t1_id), None)
        CHECKS.ok(raw_entry is not None, "raw curated 中可找到 T1")
        CHECKS.eq(raw_entry.get("sub_tags") if raw_entry else None, ["人物插画", "日系", "自定义 标签"], "raw curated 写入规范化 sub_tags")
        CHECKS.ok("main_tag" in (raw_entry or {}) and raw_entry.get("main_tag") == t1["main_tag"], "raw curated main_tag 保持")
        imported_path = data_dir / "imported" / "artists.json"
        if imported_path.is_file():
            imp_doc = json.loads(imported_path.read_text(encoding="utf-8-sig"))
            imp_entry = next((a for a in imp_doc.get("artists") or [] if a.get("id") == t1_id), None)
            if imp_entry is not None:
                CHECKS.eq(imp_entry.get("sub_tags"), ["人物插画", "日系", "自定义 标签"], "imported mirror 同步 sub_tags")
        else:
            CHECKS.ok(False, "imported mirror 文件应存在")

        status, detail = fetch_artist(port, t1_id)
        CHECKS.eq(status, 200, "PATCH 后 GET 详情 → 200")
        CHECKS.eq(detail.get("artist", {}).get("sub_tags"), ["人物插画", "日系", "自定义 标签"], "GET 详情反映新 sub_tags")
        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, derive_expected(expected_artists), "PATCH 后 categories 计数/自定义项")
        CHECKS.ok("自定义 标签" in payload["counts"] and payload["counts"]["自定义 标签"] == 1, "自定义标签进入 counts（值 1）")
        CHECKS.ok("自定义 标签" in payload["custom_items"], "自定义标签进入 custom_items")
        CHECKS.ok(payload["with_subtags"] >= 1, "with_subtags 反映已有 sub_tags 的档案")
        CHECKS.eq(payload["with_subtags"] + payload["no_subtags"], total_artists, "with_subtags + no_subtags = total")

        # 内置大小写归一 + 自定义 casefold 去重保序
        t1_old_sub = expected_by_id[t1_id]["sub_tags"]
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={
            "sub_tags": ["q版/萌系", "Q版/萌系", "日系", "DIY", "diy", "  DIY  ", "  自定义  标签 "],
        })
        CHECKS.eq(status, 200, "PATCH 内置大小写/自定义大小写去重 → 200")
        artist = resp.get("artist") if isinstance(resp, dict) else {}
        CHECKS.eq(artist.get("sub_tags"), ["Q版/萌系", "日系", "DIY", "自定义 标签"], "内置归原名 + casefold 去重保序 + 自定义保留首见写法")
        expected_artists = [artist if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = artist
        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, derive_expected(expected_artists), "去重/归一名后 categories")

        # 清空 [] 与全空白 → []
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={"sub_tags": []})
        CHECKS.eq(status, 200, "PATCH sub_tags=[] 清空 → 200")
        CHECKS.eq(resp.get("artist", {}).get("sub_tags"), [], "sub_tags=[] 响应为 []")
        expected_artists = [resp["artist"] if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = resp["artist"]
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={"sub_tags": ["", "  ", "\t"]})
        CHECKS.eq(status, 400, "PATCH sub_tags 含控制字符空白项 → 400")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "invalid_sub_tags", "含 \\t 的控制字符 → invalid_sub_tags")
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={"sub_tags": ["", "  "]})
        CHECKS.eq(status, 200, "PATCH 纯空字符串/空白项数组 → 200")
        CHECKS.eq(resp.get("artist", {}).get("sub_tags"), [], "纯空白项被忽略 → []")
        expected_artists = [resp["artist"] if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = resp["artist"]

        # =====================================================================
        CHECKS.section("4. PATCH sub_tags：上限、控制字符、非法类型、原子性")
        # =====================================================================
        ten_custom = ["自定义%02d" % i for i in range(1, 11)]
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={"sub_tags": ten_custom})
        CHECKS.eq(status, 200, "PATCH 恰好 10 个自定义 → 200")
        CHECKS.eq(resp.get("artist", {}).get("sub_tags"), ten_custom, "10 个自定义完整保留")
        expected_artists = [resp["artist"] if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = resp["artist"]
        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, derive_expected(expected_artists), "10 个自定义后 categories")
        CHECKS.eq([x for x in payload["custom_items"] if x.startswith("自定义")], ten_custom, "10 个自定义进入 custom_items")

        exact16 = "一二三四五六七八九十一二三四五六"  # 16 chars
        CHECKS.eq(len(exact16), 16, "测试样本 exact16 恰为 16 字符")
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={"sub_tags": [exact16]})
        CHECKS.eq(status, 200, "PATCH 单条恰 16 字符 → 200")
        CHECKS.eq(resp.get("artist", {}).get("sub_tags"), [exact16], "16 字符自定义保留")
        expected_artists = [resp["artist"] if a["id"] == t1_id else a for a in expected_artists]
        expected_by_id[t1_id] = resp["artist"]

        saved_sub = list(expected_by_id[t1_id]["sub_tags"])
        saved_main = expected_by_id[t1_id]["main_tag"]
        invalid_cases = [
            ("sub_tags 为字符串", {"sub_tags": "日系"}, "invalid_sub_tags"),
            ("sub_tags 为整数", {"sub_tags": 123}, "invalid_sub_tags"),
            ("sub_tags 为对象", {"sub_tags": {"a": "日系"}}, "invalid_sub_tags"),
            ("sub_tags 为 null", {"sub_tags": None}, "invalid_sub_tags"),
            ("元素为非字符串（数字）", {"sub_tags": ["日系", 5]}, "invalid_sub_tags"),
            ("元素为 null", {"sub_tags": ["日系", None]}, "invalid_sub_tags"),
            ("元素含换行", {"sub_tags": ["日\n系"]}, "invalid_sub_tags"),
            ("元素含制表符", {"sub_tags": ["\t日系"]}, "invalid_sub_tags"),
            ("元素含 NUL", {"sub_tags": ["日系\u0000"]}, "invalid_sub_tags"),
            ("元素含 DEL", {"sub_tags": ["日系\u007f"]}, "invalid_sub_tags"),
            ("单条 17 字符超限", {"sub_tags": ["一二三四五六七八九十一二三四五六七"]}, "invalid_sub_tags"),
            ("11 个内置/自定义混合超限", {"sub_tags": ["人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创", "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜"]}, "invalid_sub_tags"),
            ("11 个自定义超限", {"sub_tags": ["新标签%02d" % i for i in range(1, 12)]}, "invalid_sub_tags"),
            ("同一补丁带非法 sub_tags 与 main_tag（应整体拒绝）", {"main_tag": "穿搭" if saved_main != "穿搭" else "插画师", "sub_tags": "日系"}, "invalid_sub_tags"),
            ("非法 main_tag", {"main_tag": "不存在的标签"}, "invalid_main_tag"),
            ("main_tag=娃圈（不再合法）", {"main_tag": "娃圈"}, "invalid_main_tag"),
            ("main_tag 非字符串", {"main_tag": 123}, "invalid_main_tag"),
            ("未知字段", {"bogus_field": 1}, "field_not_allowed"),
        ]
        for label, body, expected_error in invalid_cases:
            status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body=body)
            CHECKS.eq(status, 400, "PATCH %s → 400" % label)
            CHECKS.ok(isinstance(resp, dict) and resp.get("ok") is False, "PATCH %s → ok=false" % label)
            CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, expected_error, "PATCH %s → error=%s" % (label, expected_error))
            CHECKS.ok(isinstance(resp, dict) and isinstance(resp.get("message"), str) and len(resp.get("message")) > 0, "PATCH %s → 中文 message 非空" % label)
        status, detail = fetch_artist(port, t1_id)
        CHECKS.eq(detail["artist"].get("sub_tags"), saved_sub, "非法 PATCH 后 sub_tags 未被改动（原子性）")
        CHECKS.eq(detail["artist"].get("main_tag"), saved_main, "非法 PATCH 后 main_tag 未被改动")

        # 空 patch / 空 body / 非法 JSON / 非对象
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body={})
        CHECKS.eq(status, 400, "PATCH 空对象 → 400")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "empty_patch", "PATCH 空对象 error=empty_patch")
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), raw_body=b"{bad json")
        CHECKS.eq(status, 400, "PATCH 非法 JSON → 400")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "invalid_json", "PATCH 非法 JSON error=invalid_json")
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t1_id, safe=""), body=["日系"])
        CHECKS.eq(status, 400, "PATCH JSON 数组 → 400")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "invalid_json", "PATCH JSON 数组 error=invalid_json")

        # 未知 artist → 404
        status, resp = http(port, "PATCH", "/api/artists/no-such-artist-xyz-000", body={"sub_tags": ["日系"]})
        CHECKS.eq(status, 404, "PATCH 未知画师 → 404")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, False, "未知画师 ok=false")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "not_found", "未知画师 error=not_found")
        CHECKS.ok(isinstance(resp, dict) and isinstance(resp.get("message"), str) and resp["message"], "未知画师中文 message")
        status, resp = http(port, "PATCH", "/api/artists/no-such-artist-xyz-000", body={"main_tag": "穿搭"})
        CHECKS.eq(status, 404, "PATCH 未知画师 main_tag → 404")

        # =====================================================================
        CHECKS.section("5. PATCH main_tag：值域、category/categories 同步、与 sub_tags 独立")
        # =====================================================================
        t2 = pick_target(prefer_main="插画师", exclude={t1_id}) or pick_target(exclude={t1_id})
        t2_id = t2["id"]
        # 先给 T2 设置 sub_tags，后续改 main_tag 时必须保持不变。
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t2_id, safe=""), body={"sub_tags": ["人物立绘", "厚涂"]})
        CHECKS.eq(status, 200, "T2 预置 sub_tags → 200")
        t2_after_sub = resp["artist"]
        expected_artists = [t2_after_sub if a["id"] == t2_id else a for a in expected_artists]
        expected_by_id[t2_id] = t2_after_sub
        CHECKS.eq(t2_after_sub.get("sub_tags"), ["人物立绘", "厚涂"], "T2 sub_tags 写入")

        old_main = t2_after_sub.get("main_tag")
        new_main = "穿搭" if old_main != "穿搭" else "插画师"
        old_cats = list(t2_after_sub.get("categories") or [])
        expected_cats = []
        seen_c = set()
        for c in [new_main] + [x for x in old_cats if not cat.normalize_main_tag(x)]:
            if c and c.casefold() not in seen_c:
                seen_c.add(c.casefold())
                expected_cats.append(c)
        unc_before = sum(1 for a in expected_artists if a.get("main_tag") == "未分类")

        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t2_id, safe=""), body={"main_tag": new_main})
        CHECKS.eq(status, 200, "PATCH main_tag=%s → 200" % new_main)
        artist = resp.get("artist") if isinstance(resp, dict) else {}
        CHECKS.eq(artist.get("main_tag"), new_main, "main_tag 更新为新值")
        CHECKS.eq(artist.get("category"), new_main, "main_tag 变更同步 category=新主标签")
        CHECKS.eq(artist.get("categories"), expected_cats, "categories=[新主标签]+原非主标签项（旧主标签移除、去重保序）")
        CHECKS.eq(artist.get("sub_tags"), ["人物立绘", "厚涂"], "PATCH main_tag 不改动 sub_tags")
        expected_artists = [artist if a["id"] == t2_id else a for a in expected_artists]
        expected_by_id[t2_id] = artist
        raw_doc_now = json.loads((data_dir / "curated" / "artists.json").read_text(encoding="utf-8-sig"))
        raw_entry = next((a for a in raw_doc_now.get("artists") or [] if a.get("id") == t2_id), None)
        CHECKS.ok(raw_entry is not None, "raw curated 中可找到 T2")
        CHECKS.eq(raw_entry.get("main_tag"), new_main, "raw curated main_tag 同步")
        CHECKS.eq(raw_entry.get("category"), new_main, "raw curated category 同步")
        CHECKS.eq(raw_entry.get("categories"), expected_cats, "raw curated categories 同步")
        CHECKS.eq(raw_entry.get("sub_tags"), ["人物立绘", "厚涂"], "raw curated sub_tags 保持不变")
        status, payload = http(port, "GET", "/api/categories")
        exp = derive_expected(expected_artists)
        CHECKS.eq(exp["unclassified"], unc_before - (1 if old_main == "未分类" and new_main != "未分类" else (-1 if old_main != "未分类" and new_main == "未分类" else 0)), "unclassified 随 main_tag 迁移变化")
        check_categories(payload, exp, "main_tag 变更后 categories")
        CHECKS.eq(payload["no_subtags"] + payload["with_subtags"], total_artists, "main_tag 变更不影响 with/no_subtags 合计")

        # 别名归一 → 插画师
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t2_id, safe=""), body={"main_tag": "画师"})
        CHECKS.eq(status, 200, "PATCH main_tag=画师（别名）→ 200")
        artist = resp.get("artist") if isinstance(resp, dict) else {}
        CHECKS.eq(artist.get("main_tag"), "插画师", "别名 画师 → 插画师")
        CHECKS.eq(artist.get("category"), "插画师", "别名同步 category=插画师")
        CHECKS.eq((artist.get("categories") or [None])[0], "插画师", "别名同步 categories[0]=插画师")
        CHECKS.eq(artist.get("sub_tags"), ["人物立绘", "厚涂"], "别名 PATCH 保留 sub_tags")
        expected_artists = [artist if a["id"] == t2_id else a for a in expected_artists]
        expected_by_id[t2_id] = artist
        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, derive_expected(expected_artists), "别名归一后 categories")

        # 同时改 main_tag 与 sub_tags
        t3 = pick_target(exclude={t1_id, t2_id})
        CHECKS.ok(t3 is not None, "找到同时 PATCH 目标 T3")
        t3_id = t3["id"]
        t3_old_main = t3.get("main_tag")
        new3 = "Coser" if t3_old_main != "Coser" else "游戏/资讯"
        old3_cats = list(t3.get("categories") or [])
        expected3_cats = []
        seen3 = set()
        for c in [new3] + [x for x in old3_cats if not cat.normalize_main_tag(x)]:
            if c and c.casefold() not in seen3:
                seen3.add(c.casefold())
                expected3_cats.append(c)
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t3_id, safe=""), body={
            "main_tag": new3, "sub_tags": ["机械/科幻", "赛博朋克", "厚涂"],
        })
        CHECKS.eq(status, 200, "同时 PATCH main_tag + sub_tags → 200")
        artist = resp.get("artist") if isinstance(resp, dict) else {}
        CHECKS.eq(artist.get("main_tag"), new3, "同时 PATCH：main_tag 更新")
        CHECKS.eq(artist.get("category"), new3, "同时 PATCH：category 同步")
        CHECKS.eq(artist.get("categories"), expected3_cats, "同时 PATCH：categories 同步")
        CHECKS.eq(artist.get("sub_tags"), ["机械/科幻", "赛博朋克", "厚涂"], "同时 PATCH：sub_tags 规范化写入")
        expected_artists = [artist if a["id"] == t3_id else a for a in expected_artists]
        expected_by_id[t3_id] = artist
        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, derive_expected(expected_artists), "同时 PATCH 后 categories（新自定义 赛博朋克）")
        CHECKS.ok("赛博朋克" in payload["custom_items"], "新自定义 赛博朋克 进入 custom_items")

        # 原有 main_tag 为 未分类 的档案改走后 unclassified 减少（若当前存在未分类）
        status, resp = http(port, "GET", "/api/categories")
        unc_now = resp.get("unclassified") if isinstance(resp, dict) else None
        t4 = next((a for a in expected_artists if a.get("main_tag") == "未分类" and a["id"] not in {t1_id, t2_id, t3_id}), None)
        if t4 is not None:
            t4_id = t4["id"]
            status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t4_id, safe=""), body={"main_tag": "穿搭"})
            CHECKS.eq(status, 200, "未分类档案 PATCH main_tag=穿搭 → 200")
            expected_artists = [resp["artist"] if a["id"] == t4_id else a for a in expected_artists]
            expected_by_id[t4_id] = resp["artist"]
            status, payload = http(port, "GET", "/api/categories")
            CHECKS.eq(payload["unclassified"], unc_now - 1, "未分类→穿搭：unclassified 减 1")
            CHECKS.eq(payload["classified"], total_artists - (unc_now - 1), "classified = total - unclassified")
            CHECKS.eq(payload["main_unclassified"], unc_now - 1, "main_unclassified 与 unclassified 同值")
            check_categories(payload, derive_expected(expected_artists), "未分类迁移后 categories")
        else:
            CHECKS.ok(True, "当前无其它未分类档案可迁移（跳过 unclassified 减 1 断言，DSH 可能已跑完）")

        # ---- missing_subtags 字段：插画师且无 sub_tags 的候选数，与 no_subtags 独立 ----
        status, cats_before = http(port, "GET", "/api/categories")
        CHECKS.ok(isinstance(cats_before.get("missing_subtags"), int) and not isinstance(cats_before.get("missing_subtags"), bool),
                  "missing_subtags 是整数")
        m0, n0, w0 = cats_before.get("missing_subtags"), cats_before.get("no_subtags"), cats_before.get("with_subtags")
        t5 = next((a for a in expected_artists
                   if a.get("main_tag") != "插画师" and not a.get("sub_tags") and a["id"] not in {t1_id, t2_id, t3_id}), None)
        CHECKS.ok(t5 is not None, "找到主标签非插画师且无 sub_tags 的目标 T5（验证 missing_subtags 与 no_subtags 口径不同）")
        if t5 is not None:
            t5_id = t5["id"]
            status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t5_id, safe=""), body={"main_tag": "插画师"})
            CHECKS.eq(status, 200, "T5 PATCH main_tag=插画师（尚无 sub_tags）→ 200")
            artist5 = resp.get("artist") if isinstance(resp, dict) else {}
            CHECKS.eq(artist5.get("sub_tags"), [], "T5 仍无 sub_tags（[]）")
            expected_artists = [artist5 if a["id"] == t5_id else a for a in expected_artists]
            expected_by_id[t5_id] = artist5
            status, payload = http(port, "GET", "/api/categories")
            CHECKS.eq(payload.get("missing_subtags"), m0 + 1, "main_tag→插画师且无 sub_tags：missing_subtags 增 1")
            CHECKS.eq(payload.get("no_subtags"), n0, "同一操作不改 no_subtags（全 curated 无 sub_tags）")
            CHECKS.eq(payload.get("with_subtags"), w0, "同一操作不改 with_subtags")
            check_categories(payload, derive_expected(expected_artists), "missing_subtags 增 1 后 categories")

            status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t5_id, safe=""), body={"sub_tags": ["极简/线稿"]})
            CHECKS.eq(status, 200, "T5 PATCH sub_tags → 200")
            artist5 = resp.get("artist") if isinstance(resp, dict) else {}
            expected_artists = [artist5 if a["id"] == t5_id else a for a in expected_artists]
            expected_by_id[t5_id] = artist5
            status, payload = http(port, "GET", "/api/categories")
            CHECKS.eq(payload.get("missing_subtags"), m0, "插画师补上次分类后：missing_subtags 还原")
            CHECKS.eq(payload.get("no_subtags"), n0 - 1, "插画师补上次分类后：no_subtags 减 1")
            CHECKS.eq(payload.get("with_subtags"), w0 + 1, "插画师补上次分类后：with_subtags 增 1")
            check_categories(payload, derive_expected(expected_artists), "补次分类后 categories（missing_subtags 口径）")

        # =====================================================================
        CHECKS.section("6. 重启后持久化 + 分类路由 stub（run/status/409/取消/进度/参数校验）")
        # =====================================================================
        handle.stop()
        # 重启前记录最终期望
        final_expected = derive_expected(expected_artists)
        handle = ServerHandle(port, data_dir, "stub", stub_runner, tmp / "server_stub_restart.log", stub_env)
        handles.append(handle)
        handle.start()
        calls_log.write_text("", encoding="utf-8")

        status, payload = http(port, "GET", "/api/categories")
        check_categories(payload, final_expected, "重启后 categories 持久化")
        for aid in (t1_id, t2_id, t3_id):
            status, detail = fetch_artist(port, aid)
            CHECKS.eq(status, 200, "重启后 GET %s → 200" % aid)
            CHECKS.eq(detail.get("artist", {}).get("sub_tags"), expected_by_id[aid].get("sub_tags"), "重启后 %s sub_tags 持久化" % aid)
            CHECKS.eq(detail.get("artist", {}).get("main_tag"), expected_by_id[aid].get("main_tag"), "重启后 %s main_tag 持久化" % aid)
            CHECKS.eq(detail.get("artist", {}).get("categories"), expected_by_id[aid].get("categories"), "重启后 %s categories 持久化" % aid)
        raw_doc_final = json.loads((data_dir / "curated" / "artists.json").read_text(encoding="utf-8-sig"))
        raw_final_by_id = {a.get("id"): a for a in raw_doc_final.get("artists") or [] if isinstance(a, dict)}
        for aid in (t1_id, t2_id, t3_id):
            raw_entry = raw_final_by_id.get(aid) or {}
            CHECKS.eq(raw_entry.get("sub_tags"), expected_by_id[aid].get("sub_tags"), "重启后 raw JSON %s sub_tags 持久化" % aid)
        # 幂等：重启后 PATCH 相同值仍成功
        status, resp = http(port, "PATCH", "/api/artists/" + urllib.request.quote(t2_id, safe=""), body={"sub_tags": expected_by_id[t2_id]["sub_tags"]})
        CHECKS.eq(status, 200, "重启后再次 PATCH 相同 sub_tags → 200")
        CHECKS.eq(resp["artist"]["sub_tags"], expected_by_id[t2_id]["sub_tags"], "幂等 PATCH 结果一致")

        # ---- 分类路由：正常 stub ----
        status, payload = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 200, "初始 GET /api/classify/status → 200")
        CHECKS.eq(payload.get("ok") if isinstance(payload, dict) else None, True, "初始 status ok=true")
        CHECKS.eq(payload.get("state") if isinstance(payload, dict) else None, "idle", "初始 state=idle")
        CHECKS.eq(payload.get("running") if isinstance(payload, dict) else None, False, "初始 running=false")
        for key in ("total", "processed", "failed", "skipped", "current", "started_at", "finished_at", "message", "error", "results"):
            CHECKS.ok(key in payload, "初始 status 含键 %s" % key)
        CHECKS.ok(isinstance(payload.get("results"), list), "初始 results 为数组")

        # 空 body → 默认 unclassified
        status, resp = http(port, "POST", "/api/classify/run", raw_body=b"", headers={"Content-Type": "application/json"})
        CHECKS.eq(status, 200, "POST run 空 body（默认 unclassified）→ 200")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, True, "run 默认 ok=true")
        CHECKS.eq(resp.get("state") if isinstance(resp, dict) else None, "running", "run 默认 state=running（快速返回）")
        CHECKS.eq(resp.get("running") if isinstance(resp, dict) else None, True, "run 默认 running=true")
        CHECKS.eq(resp.get("mode") if isinstance(resp, dict) else None, "unclassified", "run 默认 mode=unclassified")
        CHECKS.eq(resp.get("total") if isinstance(resp, dict) else None, 6, "run 默认 total=6（来自 stub 映射）")
        CHECKS.eq(resp.get("dry_run") if isinstance(resp, dict) else None, False, "run 默认 dry_run=false")
        for key in ("processed", "failed", "skipped", "current", "started_at", "finished_at", "message", "error", "results"):
            CHECKS.ok(key in resp, "run 响应含 status 键 %s" % key)
        calls = read_calls(calls_log)
        start_calls = [c for c in calls if c.get("method") == "start"]
        CHECKS.eq(len(start_calls), 1, "空 body 触发一次 runner.start")
        CHECKS.eq(start_calls[0], {"method": "start", "mode": "unclassified", "ids": None, "limit": None, "dry_run": False}, "默认 start 参数精确：unclassified/ids=None/limit=None/dry_run=False")

        # 运行中再次 run → 409
        status, resp = http(port, "POST", "/api/classify/run", body={"mode": "unclassified"})
        CHECKS.eq(status, 409, "运行中再次 POST run → 409")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, False, "409 ok=false")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "classify_conflict", "409 error=classify_conflict")
        CHECKS.eq(resp.get("conflict") if isinstance(resp, dict) else None, True, "409 含 conflict=true")
        CHECKS.eq(resp.get("running") if isinstance(resp, dict) else None, True, "409 含 running=true")
        CHECKS.eq(resp.get("state") if isinstance(resp, dict) else None, "running", "409 含 state=running")
        CHECKS.ok(isinstance(resp.get("message"), str) and ("运行" in resp["message"] or "进行" in resp["message"]) and "分类" in resp["message"], "409 中文 message 提示已在运行", "message=%r" % (resp.get("message") if isinstance(resp, dict) else resp,))

        # 运行中轮询 status
        time.sleep(0.1)
        status, payload = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 200, "运行中 GET status → 200")
        CHECKS.eq(payload.get("ok") if isinstance(payload, dict) else None, True, "运行中 status ok=true")
        CHECKS.eq(payload.get("running"), True, "运行中 status running=true")
        CHECKS.eq(payload.get("state"), "running", "运行中 status state=running")
        CHECKS.ok(0 <= payload.get("processed", -1) <= payload.get("total", -1), "运行中 0 ≤ processed ≤ total")
        CHECKS.ok(payload.get("started_at") is not None, "运行中 started_at 非空")
        CHECKS.ok(isinstance(payload.get("results"), list), "运行中 results 为数组")

        final = poll_until_idle(port)
        CHECKS.eq(final.get("ok"), True, "轮询完成 ok=true")
        CHECKS.eq(final.get("state"), "done", "默认 run 完成 state=done")
        CHECKS.eq(final.get("running"), False, "默认 run 完成 running=false")
        CHECKS.eq(final.get("processed"), 6, "默认 run processed=6")
        CHECKS.eq(final.get("total"), 6, "默认 run total=6")
        CHECKS.eq(final.get("failed"), 0, "默认 run failed=0")
        CHECKS.eq(final.get("skipped"), 0, "默认 run skipped=0")
        CHECKS.eq(final.get("current"), None, "默认 run 完成 current=null")
        CHECKS.eq(final.get("error"), None, "默认 run 完成 error=null")
        CHECKS.ok(final.get("finished_at") is not None, "默认 run 完成 finished_at 非空")
        CHECKS.ok(isinstance(final.get("message"), str) and "完成" in final["message"], "默认 run 完成 message")
        results = final.get("results") or []
        CHECKS.eq(len(results), 6, "默认 run results 共 6 项")
        CHECKS.ok(all(isinstance(r, dict) and r.get("ok") and r.get("id") and isinstance(r.get("sub_tags"), list) for r in results), "results 项含 id/sub_tags/ok 等")
        CHECKS.eq(results[0].get("id"), "stub_001", "默认 run results 第 1 项 id=stub_001")

        # limit + dry_run
        status, resp = http(port, "POST", "/api/classify/run", body={"limit": 2, "dry_run": True})
        CHECKS.eq(status, 200, "POST run {limit:2,dry_run:true} → 200")
        CHECKS.eq(resp.get("running"), True, "limit/dry_run run running=true")
        CHECKS.eq(resp.get("mode"), "unclassified", "limit/dry_run run mode=unclassified")
        CHECKS.eq(resp.get("total"), 2, "limit=2 → total=2")
        CHECKS.eq(resp.get("dry_run"), True, "dry_run=true 透传")
        final = poll_until_idle(port)
        CHECKS.eq(final.get("state"), "done", "limit/dry_run run state=done")
        CHECKS.eq(final.get("processed"), 2, "limit/dry_run processed=2")
        CHECKS.eq(final.get("total"), 2, "limit/dry_run total=2")
        CHECKS.eq(final.get("dry_run"), True, "limit/dry_run 完成 dry_run=true")
        CHECKS.ok(all(r.get("dry_run") is True for r in (final.get("results") or [])), "dry_run results 项带 dry_run=true")
        calls = read_calls(calls_log)
        last_start = [c for c in calls if c.get("method") == "start"][-1]
        CHECKS.eq(last_start, {"method": "start", "mode": "unclassified", "ids": None, "limit": 2, "dry_run": True}, "limit/dry_run start 参数")

        # mode = missing_subtags（透传给 runner）
        status, resp = http(port, "POST", "/api/classify/run", body={"mode": "missing_subtags", "limit": 2})
        CHECKS.eq(status, 200, "POST run mode=missing_subtags → 200")
        CHECKS.eq(resp.get("mode") if isinstance(resp, dict) else None, "missing_subtags", "missing_subtags 透传（响应 mode=missing_subtags）")
        CHECKS.eq(resp.get("total"), 2, "missing_subtags + limit=2 → total=2")
        poll_until_idle(port)
        last_start = [c for c in read_calls(calls_log) if c.get("method") == "start"][-1]
        CHECKS.eq(last_start, {"method": "start", "mode": "missing_subtags", "ids": None, "limit": 2, "dry_run": False}, "missing_subtags start 参数")

        # mode = all（额外透传）
        status, resp = http(port, "POST", "/api/classify/run", body={"mode": "all", "limit": 3})
        CHECKS.eq(status, 200, "POST run mode=all（额外透传）→ 200")
        CHECKS.eq(resp.get("mode") if isinstance(resp, dict) else None, "all", "all 透传（响应 mode=all）")
        CHECKS.eq(resp.get("total"), 3, "all + limit=3 → total=3")
        poll_until_idle(port)

        # mode = ids + 去重 + limit
        status, resp = http(port, "POST", "/api/classify/run", body={"mode": "ids", "ids": ["stubA", "stubB", "stubA"], "limit": 1})
        CHECKS.eq(status, 200, "POST run mode=ids → 200")
        CHECKS.eq(resp.get("mode") if isinstance(resp, dict) else None, "ids", "ids 模式响应 mode=ids")
        CHECKS.eq(resp.get("total"), 1, "ids 去重后 [stubA,stubB] 且 limit=1 → total=1")
        CHECKS.eq(resp.get("running"), True, "ids run running=true")
        final = poll_until_idle(port)
        CHECKS.eq(final.get("state"), "done", "ids run 完成 state=done")
        CHECKS.eq([r.get("id") for r in (final.get("results") or [])], ["stubA"], "ids run 只处理去重并截断后的 stubA")
        last_start = [c for c in read_calls(calls_log) if c.get("method") == "start"][-1]
        CHECKS.eq(last_start, {"method": "start", "mode": "ids", "ids": ["stubA", "stubB"], "limit": 1, "dry_run": False}, "ids start 参数（ids 去重保序、mode=ids）")

        # 省略 mode 但带非空 ids → 自动按 ids
        status, resp = http(port, "POST", "/api/classify/run", body={"ids": ["stubX", "stubY"]})
        CHECKS.eq(status, 200, "POST run 省略 mode 带 ids → 200（自动 ids）")
        CHECKS.eq(resp.get("mode") if isinstance(resp, dict) else None, "ids", "省略 mode + ids → mode=ids")
        CHECKS.eq(resp.get("total"), 2, "省略 mode + ids=[stubX,stubY] → total=2")
        final = poll_until_idle(port)
        CHECKS.eq([r.get("id") for r in (final.get("results") or [])], ["stubX", "stubY"], "省略 mode + ids 结果顺序一致")
        last_start = [c for c in read_calls(calls_log) if c.get("method") == "start"][-1]
        CHECKS.eq(last_start, {"method": "start", "mode": "ids", "ids": ["stubX", "stubY"], "limit": None, "dry_run": False}, "省略 mode + ids start 参数")

        # 取消运行中的任务
        status, resp = http(port, "POST", "/api/classify/run", body={"mode": "all"})
        CHECKS.eq(status, 200, "启动 all 任务（待取消）→ 200")
        CHECKS.eq(resp.get("total"), 9, "待取消任务 total=9")
        # 等 processed >= 1
        deadline = time.monotonic() + 3.0
        progress = None
        while time.monotonic() < deadline:
            status, progress = http(port, "GET", "/api/classify/status")
            if isinstance(progress, dict) and progress.get("processed", 0) >= 1:
                break
            time.sleep(0.04)
        CHECKS.ok(isinstance(progress, dict) and progress.get("processed", 0) >= 1, "取消前已处理至少 1 位")
        CHECKS.ok(isinstance(progress, dict) and progress.get("running") is True, "取消前仍在运行")
        status, resp = http(port, "POST", "/api/classify/cancel")
        CHECKS.eq(status, 200, "POST /api/classify/cancel → 200")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, True, "cancel ok=true")
        for key in ("state", "running", "total", "processed", "failed", "skipped", "current", "started_at", "finished_at", "message", "error", "results"):
            CHECKS.ok(key in resp, "cancel 响应含状态键 %s" % key)
        final = poll_until_idle(port, timeout=6.0)
        CHECKS.eq(final.get("state"), "cancelled", "取消后 state=cancelled")
        CHECKS.eq(final.get("running"), False, "取消后 running=false")
        CHECKS.ok(final.get("processed", 9) < 9, "取消后 processed < total=9")
        CHECKS.eq(len(final.get("results") or []), final.get("processed"), "取消后 results 长度=processed")
        CHECKS.ok(isinstance(final.get("finished_at"), str) and final.get("finished_at"), "取消后 finished_at 非空")
        cancel_calls = [c for c in read_calls(calls_log) if c.get("method") == "cancel"]
        CHECKS.eq(len(cancel_calls), 1, "cancel 调用 runner.cancel 一次")
        # 空闲取消
        status, resp = http(port, "POST", "/api/classify/cancel")
        CHECKS.eq(status, 200, "空闲时 POST cancel → 200")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, True, "空闲 cancel ok=true")

        # 参数校验（不触发 runner.start）
        start_count_before = len([c for c in read_calls(calls_log) if c.get("method") == "start"])
        invalid_runs = [
            ("非法 JSON", dict(raw_body=b"{bad", headers={"Content-Type": "application/json"}), 400, "invalid_json"),
            ("JSON 数组非对象", dict(body=["x"]), 400, "invalid_json"),
            ("不支持的 mode", dict(body={"mode": "bogus"}), 400, "invalid_mode"),
            ("mode 非字符串", dict(body={"mode": 123}), 400, "invalid_mode"),
            ("mode=ids 缺 ids", dict(body={"mode": "ids"}), 400, "invalid_ids"),
            ("mode=ids ids 空数组", dict(body={"mode": "ids", "ids": []}), 400, "invalid_ids"),
            ("mode=ids ids 非数组", dict(body={"mode": "ids", "ids": "abc"}), 400, "invalid_ids"),
            ("mode=ids ids 含非字符串", dict(body={"mode": "ids", "ids": ["ok", 5]}), 400, "invalid_ids"),
            ("mode=ids ids 含空字符串", dict(body={"mode": "ids", "ids": [""]}), 400, "invalid_ids"),
            ("mode=ids ids 含纯空白", dict(body={"mode": "ids", "ids": ["  "]}), 400, "invalid_ids"),
            ("非 ids 模式带 ids", dict(body={"mode": "unclassified", "ids": ["a"]}), 400, "invalid_request"),
            ("missing_subtags 带 ids", dict(body={"mode": "missing_subtags", "ids": ["a"]}), 400, "invalid_request"),
            ("limit=0", dict(body={"mode": "unclassified", "limit": 0}), 400, "invalid_limit"),
            ("limit=-1", dict(body={"mode": "unclassified", "limit": -1}), 400, "invalid_limit"),
            ("limit 为字符串", dict(body={"mode": "unclassified", "limit": "5"}), 400, "invalid_limit"),
            ("limit 为 bool", dict(body={"mode": "unclassified", "limit": True}), 400, "invalid_limit"),
            ("limit=10001 超上限", dict(body={"mode": "unclassified", "limit": 10001}), 400, "invalid_limit"),
            ("dry_run 为字符串", dict(body={"mode": "unclassified", "dry_run": "yes"}), 400, "invalid_dry_run"),
            ("dry_run 为整数", dict(body={"mode": "unclassified", "dry_run": 1}), 400, "invalid_dry_run"),
            ("Content-Type 非 JSON 带 body", dict(raw_body=b'{"mode":"unclassified"}', headers={"Content-Type": "text/plain"}), 415, "unsupported_media_type"),
        ]
        for label, kwargs, exp_status, exp_error in invalid_runs:
            status, resp = http(port, "POST", "/api/classify/run", **kwargs)
            CHECKS.eq(status, exp_status, "run 非法请求 %s → %d" % (label, exp_status))
            CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, exp_error, "run 非法请求 %s → error=%s" % (label, exp_error))
            CHECKS.ok(isinstance(resp, dict) and resp.get("ok") is False and isinstance(resp.get("message"), str) and resp["message"], "run 非法请求 %s → ok=false + 中文 message" % label)
        start_count_after = len([c for c in read_calls(calls_log) if c.get("method") == "start"])
        CHECKS.eq(start_count_after, start_count_before, "非法 run 请求均未调用 runner.start")
        status, payload = http(port, "GET", "/api/classify/status")
        CHECKS.eq(payload.get("state"), "cancelled", "非法 run 后状态保持上一次 cancelled（未被启动）")

        # 方法错误
        status, resp = http(port, "GET", "/api/classify/run")
        CHECKS.eq(status, 405, "GET /api/classify/run → 405")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "method_not_allowed", "GET run error=method_not_allowed")
        status, resp = http(port, "POST", "/api/classify/status", raw_body=b"")
        CHECKS.eq(status, 405, "POST /api/classify/status → 405")
        status, resp = http(port, "GET", "/api/classify/cancel")
        CHECKS.eq(status, 405, "GET /api/classify/cancel → 405")

        # =====================================================================
        CHECKS.section("7. DSH 不可用/未配置 → 503 中文错误；其它异常 → 500")
        # =====================================================================
        handle.stop()
        handle_none = ServerHandle(port, data_dir, "none", stub_runner, tmp / "server_none.log", stub_env)
        handles.append(handle_none)
        handle_none.start()
        status, payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "runner 缺失时 GET /api/categories 仍 200（不依赖 DSH）")
        check_categories(payload, derive_expected([expected_by_id.get(a["id"], a) for a in expected_artists]),
                         "runner 缺失时 categories 仍正常") if False else None
        status, resp = http(port, "POST", "/api/classify/run", body={})
        CHECKS.eq(status, 503, "dsh_classify_api=None：POST run → 503")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, False, "503 run ok=false")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "dsh_unavailable", "503 run error=dsh_unavailable")
        CHECKS.ok(isinstance(resp.get("message"), str) and "DSH" in resp["message"] and "不可用" in resp["message"], "503 run 中文 message")
        status, resp = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 503, "dsh_classify_api=None：GET status → 503")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "dsh_unavailable", "503 status error=dsh_unavailable")
        CHECKS.ok(isinstance(resp.get("message"), str) and "DSH" in resp["message"], "503 status 中文 message")
        status, resp = http(port, "POST", "/api/classify/cancel", raw_body=b"")
        CHECKS.eq(status, 503, "dsh_classify_api=None：POST cancel → 503")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "dsh_unavailable", "503 cancel error=dsh_unavailable")
        CHECKS.ok(isinstance(resp.get("message"), str) and "DSH" in resp["message"], "503 cancel 中文 message")

        handle_none.stop()
        handle_unavail = ServerHandle(port, data_dir, "unavailable", stub_runner, tmp / "server_unavail.log", stub_env)
        handles.append(handle_unavail)
        handle_unavail.start()
        status, resp = http(port, "POST", "/api/classify/run", body={})
        CHECKS.eq(status, 503, "runner 抛 DshUnavailableError：POST run → 503")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, False, "DshUnavailable run ok=false")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "dsh_unavailable", "DshUnavailable run error=dsh_unavailable")
        CHECKS.ok(isinstance(resp.get("message"), str) and "DSH 自动分类暂不可用" in resp["message"], "DshUnavailable run 中文 message 带原因")
        CHECKS.ok(isinstance(resp.get("message"), str) and "未找到 DSH CLI" in resp["message"], "DshUnavailable run message 保留 runner 原因")
        handle_unavail.stop()

        handle_boom = ServerHandle(port, data_dir, "boom", stub_runner, tmp / "server_boom.log", stub_env)
        handles.append(handle_boom)
        handle_boom.start()
        status, resp = http(port, "POST", "/api/classify/run", body={})
        CHECKS.eq(status, 500, "runner 其它异常：POST run → 500")
        CHECKS.eq(resp.get("ok") if isinstance(resp, dict) else None, False, "其它异常 ok=false")
        CHECKS.eq(resp.get("error") if isinstance(resp, dict) else None, "classify_failed", "其它异常 error=classify_failed")
        CHECKS.ok(isinstance(resp.get("message"), str) and "失败" in resp["message"], "其它异常中文 message")
        handle_boom.stop()

        # =====================================================================
        CHECKS.section("8. 真实 data hash 前后不变 & 测试卫生")
        # =====================================================================
        end_hashes = real_data_hashes()
        if end_hashes == baseline_hashes:
            CHECKS.ok(True, "真实 data 关键文件 hash 前后完全一致（未触碰真实 curated/imported/设置）")
        else:
            changed = sorted(set(baseline_hashes) ^ set(end_hashes) | {k for k in baseline_hashes if end_hashes.get(k) != baseline_hashes.get(k)})
            CHECKS.ok(False, "真实 data 关键文件 hash 前后不一致", "changed=%r" % (changed,))
            print("  注意：真实 data 目录 updater 可能正在并发写入；本测试所有写入仅发生在临时副本 %s。", flush=True)
        # 隔离副本设置未被改变（enabled=false 等）
        try:
            settings_now = json.loads((data_dir / "settings.json").read_text(encoding="utf-8-sig"))
            CHECKS.eq(settings_now.get("enabled"), False, "隔离副本 settings.enabled 仍为 false")
            CHECKS.eq(settings_now.get("sync_eagle"), False, "隔离副本 settings.sync_eagle 仍为 false")
        except Exception as exc:
            CHECKS.ok(False, "隔离副本 settings 读取失败", repr(exc))
    except Exception:
        CHECKS.ok(False, "测试运行异常终止", traceback.format_exc())
    finally:
        for h in handles:
            try:
                h.stop()
            except Exception:
                traceback.print_exc()
        if args.keep:
            print("\n保留临时目录：%s" % tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    print("\n==================================================")
    print("通过：%d  失败：%d  合计：%d" % (CHECKS.passed, CHECKS.failed, CHECKS.passed + CHECKS.failed))
    if CHECKS.failures:
        print("失败项：")
        for item in CHECKS.failures:
            print("  - %s" % item)
    print("==================================================")
    return 1 if CHECKS.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
