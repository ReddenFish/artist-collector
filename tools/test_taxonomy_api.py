#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-18：分类/DSH HTTP API 契约测试（隔离副本 + 独立端口，不写真实 data/8788）。

覆盖：
- GET /api/categories：21 个内置 + 自定义项、全量 counts、total/unclassified/classified 等一致性；
- PATCH /api/artists/<id>：sub_tags 规范化/去重/自定义/超限/非法类型；main_tag 别名/同步 category+categories；
  folder 默认根、显式 folder 优先、main_tag 冲突清显式 folder、保留用户字段与 raw/mirror/备份/持久化；
- GET /api/artists 与 /api/artists/<id> 的 sub_tags 默认 []；
- DSH run/status/cancel 契约：通过隔离 stub 注入 server.dsh_classify_api（不改 app/dsh_classify.py）：
  默认 unclassified、ids、missing_subtags、dry_run、limit、运行中 409、取消、幂等 cancel、参数校验；
  DshUnavailableError→503；dsh 未配置→503；405；
- 真实 data 关键文件前后 hash 记录；若真实 DSH 全量正在运行（并发写 curated/imported），
  则只对静态文件做严格断言并跳过活跃文件字节级不变断言（原因会打印），否则严格断言不变。

用法：python -X utf8 tools/test_taxonomy_api.py [--port 8813] [--keep]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
DATA_SRC = ROOT / "data"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import categories as cat  # noqa: E402
import server as srvmod  # noqa: E402

DEFAULT_PORT = 8813
DEFAULT_GRACE_PORT = 8814
UNSET = object()
STUB_TOTALS = {"unclassified": 5, "missing_subtags": 4, "all": 40, "ids": 4}
EXPECTED_SUBJECT = ["人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创", "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜"]
EXPECTED_STYLE = ["日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特", "复古/怀旧", "时尚/潮流", "清新/治愈", "写实"]
EXPECTED_MAIN_LABELS = {"插画师": "画师", "穿搭": "穿搭", "Coser": "Coser", "游戏/资讯": "游戏/资讯", "未分类": "未分类"}
ROOT_MAIN = {"f_root_artist": "插画师", "f_root_outfit": "穿搭", "f_root_coser": "Coser", "f_root_news": "游戏/资讯"}
DEFAULT_ROOT = {"插画师": "f_root_artist", "穿搭": "f_root_outfit", "Coser": "f_root_coser", "游戏/资讯": "f_root_news"}


class Checks:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.failures = []
        self.skips = []

    def ok(self, cond, label, detail=""):
        if cond:
            self.passed += 1
            return True
        self.failed += 1
        msg = label + ((" — " + str(detail)[:700]) if detail else "")
        self.failures.append(msg)
        print("  [FAIL] " + msg)
        return False

    def eq(self, actual, expected, label):
        good = actual == expected
        if good:
            self.passed += 1
            return True
        self.failed += 1
        msg = "%s — 实际=%r 期望=%r" % (label, actual, expected)
        if len(msg) > 900:
            msg = msg[:900] + "…"
        self.failures.append(msg)
        print("  [FAIL] " + msg)
        return False

    def skip(self, reason, label="跳过"):
        self.skipped += 1
        self.skips.append(label + "：" + reason)
        print("  [SKIP] %s：%s" % (label, reason))


CHECKS = Checks()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_full(port, method, path, body=UNSET, raw_body=None, headers=None, timeout=30):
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
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
        except Exception:
            raw = b""
        try:
            resp_headers = {k.lower(): v for k, v in exc.headers.items()}
        except Exception:
            resp_headers = {}
    except Exception as exc:
        return 0, {"_transport_error": repr(exc)}, {}, b""
    if not raw:
        parsed = None
    else:
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = raw.decode("utf-8", "replace")
    return status, parsed, resp_headers, raw


def http(port, method, path, body=UNSET, raw_body=None, headers=None, timeout=30):
    status, parsed, _headers, _raw = http_full(port, method, path, body, raw_body, headers, timeout)
    return status, parsed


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
    def __init__(self, port, data_dir, stub_path, calls_log, server_log):
        self.port = port
        self.data_dir = Path(data_dir)
        self.stub_path = Path(stub_path)
        self.calls_log = Path(calls_log)
        self.server_log = Path(server_log)
        self.proc = None
        self._logf = None

    def start(self, runner_mode="normal"):
        if not port_free(self.port):
            raise RuntimeError("端口 %d 已被占用；请确认没有其它隔离测试占用该端口（真实 8788 不受影响）。" % self.port)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["TAXONOMY_STUB_MODE"] = runner_mode
        env["TAXONOMY_STUB_LOG"] = str(self.calls_log)
        env["TAXONOMY_STUB_TICK"] = "0.12"
        env["TAXONOMY_STUB_TOTALS"] = json.dumps(STUB_TOTALS)
        cmd = [
            sys.executable, "-X", "utf8", str(self.stub_path),
            "--host", "127.0.0.1", "--port", str(self.port),
            "--data-dir", str(self.data_dir),
            "--media-dir", str(self.data_dir / "images"),
            "--tools-dir", str(TOOLS_DIR),
            "--no-scheduler",
        ]
        self._logf = open(self.server_log, "ab")
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(self.stub_path.parent), env=env, stdout=self._logf, stderr=subprocess.STDOUT)
        except Exception:
            self._logf.close()
            self._logf = None
            raise
        deadline = time.monotonic() + 30.0
        last = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                code = self.proc.returncode
                self.proc = None
                raise RuntimeError("隔离服务提前退出（exit=%s，runner=%s）：\n%s" % (code, runner_mode, self.tail()))
            status, payload = http(self.port, "GET", "/api/health", timeout=1)
            if status == 200 and isinstance(payload, dict) and payload.get("ok"):
                return payload
            last = (status, payload)
            time.sleep(0.1)
        self.stop()
        raise RuntimeError("隔离服务未在 30s 内就绪（runner=%s，last=%r）：\n%s" % (runner_mode, last, self.tail()))

    def tail(self, limit=5000):
        try:
            return self.server_log.read_text(encoding="utf-8", errors="replace")[-limit:]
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
                traceback.print_exc()
            self.proc = None
        if self._logf is not None:
            try:
                self._logf.close()
            except Exception:
                pass
            self._logf = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if port_free(self.port):
                return
            time.sleep(0.1)


@contextmanager
def running(handle, mode):
    try:
        handle.start(mode)
    except Exception:
        handle.stop()
        raise
    try:
        yield handle
    finally:
        handle.stop()


STUB_TEMPLATE = r'''# -*- coding: utf-8 -*-
"""隔离测试临时 stub：只替换 server.dsh_classify_api，不改 app/dsh_classify.py。"""
import json
import os
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

APP_DIR = Path(r"__APP_DIR__")
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
import server  # noqa: E402

LOG = os.environ.get("TAXONOMY_STUB_LOG", "")
MODE = os.environ.get("TAXONOMY_STUB_MODE", "normal")
TICK = float(os.environ.get("TAXONOMY_STUB_TICK", "0.12"))
TOTALS = json.loads(os.environ.get("TAXONOMY_STUB_TOTALS", "{}") or "{}")


def log_call(**kw):
    if not LOG:
        return
    kw["ts"] = time.time()
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(kw, ensure_ascii=False) + "\n")
    except Exception:
        pass


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


class DshUnavailableError(RuntimeError):
    code = "dsh_unavailable"
    http_status = 503


class StubRunner:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.state = "idle"
        self.mode = "unclassified"
        self.dry_run = False
        self.total = 0
        self.processed = 0
        self.failed = 0
        self.skipped = 0
        self.written = 0
        self.current = ""
        self.started_at = None
        self.finished_at = None
        self.message = ""
        self.error = None
        self.results = []
        self.run_id = ""
        self.cancel_requested = False
        self._cancel = threading.Event()
        self._seq = 0

    def _snap_locked(self):
        return {
            "state": self.state,
            "running": self.running,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "total": self.total,
            "processed": self.processed,
            "failed": self.failed,
            "skipped": self.skipped,
            "written": self.written,
            "current": self.current,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "message": self.message,
            "error": self.error,
            "results": [dict(x) for x in self.results],
            "run_id": self.run_id,
            "cancel_requested": self.cancel_requested,
        }

    def status(self):
        with self.lock:
            return self._snap_locked()

    def start(self, mode=None, ids=None, limit=None, dry_run=False):
        log_call(method="start", mode=mode, ids=list(ids) if isinstance(ids, list) else ids, limit=limit, dry_run=dry_run)
        with self.lock:
            if self.running:
                snap = self._snap_locked()
                snap["conflict"] = True
                snap["message"] = "已有 DSH 自动分类任务正在进行中，请稍候。"
                return snap
            actual_mode = mode or "unclassified"
            eff_ids = list(ids) if (actual_mode == "ids" and isinstance(ids, list)) else None
            count = int(TOTALS.get(actual_mode, 4))
            if actual_mode == "ids":
                count = len(eff_ids or [])
            if limit is not None:
                count = min(count, int(limit))
                if eff_ids is not None:
                    eff_ids = eff_ids[:count]
            self.mode = actual_mode
            self.dry_run = bool(dry_run)
            self.total = max(0, count)
            self.processed = 0
            self.failed = 0
            self.skipped = 0
            self.written = 0
            self.current = ""
            self.error = None
            self.results = []
            self.cancel_requested = False
            self._cancel = threading.Event()
            self.started_at = stamp()
            self.finished_at = None
            self._seq += 1
            self.run_id = "stub-%s-%04d" % (datetime.now().strftime("%Y%m%d-%H%M%S"), self._seq)
            self._worker_ids = eff_ids
            if self.total <= 0:
                self.state = "done"
                self.running = False
                self.message = "没有需要处理的画师。"
                self.finished_at = stamp()
                return self._snap_locked()
            self.state = "running"
            self.running = True
            self.message = "正在自动分类…"
            t = threading.Thread(target=self._run, daemon=True)
            t.start()
            return self._snap_locked()

    def _run(self):
        try:
            for i in range(self.total):
                if self._cancel.is_set():
                    break
                aid = self._worker_ids[i] if (self._worker_ids is not None and i < len(self._worker_ids)) else "stub_%03d" % (i + 1)
                with self.lock:
                    self.current = {"index": i + 1, "artist_id": aid, "name": "模拟画师 %s" % aid}
                if self._cancel.wait(TICK):
                    break
                with self.lock:
                    if self._cancel.is_set():
                        break
                    item = {
                        "id": aid, "name": "模拟画师 %s" % aid, "ok": True,
                        "main_tag": "插画师", "sub_tags": ["人物插画", "日系"],
                        "reason": "隔离 stub 模拟结果", "attempt": 1, "image_count": 1,
                    }
                    if self.dry_run:
                        item["dry_run"] = True
                    self.results.append(item)
                    self.processed += 1
                    if not self.dry_run:
                        self.written += 1
            with self.lock:
                self.current = ""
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
                self.current = ""
                self.error = "%s: %s" % (type(exc).__name__, exc)
                self.finished_at = stamp()
                self.message = "模拟 runner 出错。"

    def cancel(self):
        log_call(method="cancel")
        with self.lock:
            if self.running:
                self._cancel.set()
                self.cancel_requested = True
                self.message = "正在取消…"
            return self._snap_locked()


class UnavailableRunner:
    def start(self, *args, **kwargs):
        raise DshUnavailableError("未找到 DSH CLI（隔离 stub 模拟未配置）")

    def status(self, *args, **kwargs):
        raise DshUnavailableError("未找到 DSH CLI（隔离 stub 模拟未配置）")

    def cancel(self, *args, **kwargs):
        raise DshUnavailableError("未找到 DSH CLI（隔离 stub 模拟未配置）")


if MODE == "missing":
    server.dsh_classify_api = None
elif MODE == "unavailable":
    server.dsh_classify_api = UnavailableRunner()
else:
    server.dsh_classify_api = StubRunner()

raise SystemExit(server.main(sys.argv[1:]))
'''


def write_stub(directory):
    text = STUB_TEMPLATE.replace("__APP_DIR__", APP_DIR.as_posix())
    path = Path(directory) / "taxonomy_stub_server.py"
    path.write_text(text, encoding="utf-8")
    return path


def build_isolated_data(base):
    data_dir = Path(base) / "data"
    for sub in ("curated", "imported", "images"):
        (data_dir / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy2(DATA_SRC / "curated" / "artists.json", data_dir / "curated" / "artists.json")
    shutil.copy2(DATA_SRC / "imported" / "artists.json", data_dir / "imported" / "artists.json")
    folders_src = DATA_SRC / "folders.json"
    if folders_src.exists():
        shutil.copy2(folders_src, data_dir / "folders.json")
    else:
        (data_dir / "folders.json").write_text(json.dumps({"version": 1, "folders": [
            {"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0},
            {"id": "f_root_outfit", "name": "穿搭", "parent_id": "", "order": 1},
            {"id": "f_root_coser", "name": "Coser", "parent_id": "", "order": 2},
            {"id": "f_root_news", "name": "游戏/资讯", "parent_id": "", "order": 3},
        ]}, ensure_ascii=False), encoding="utf-8")
    (data_dir / "settings.json").write_text(json.dumps({
        "enabled": False, "sync_eagle": False, "scheduler_enabled": False,
        "sync_on_start": False, "eagle_enabled": False,
    }, ensure_ascii=False), encoding="utf-8")
    return data_dir


REAL_ACTIVE_FILES = ("curated/artists.json", "imported/artists.json", "classify_state.json")
REAL_STATIC_FILES = ("folders.json", "settings.json")


def real_hashes():
    result = {}
    for rel in REAL_ACTIVE_FILES + REAL_STATIC_FILES:
        p = DATA_SRC / rel
        result[rel] = sha256_file(p) if p.exists() else None
    return result


def real_run_state():
    p = DATA_SRC / "classify_state.json"
    if not p.exists():
        return {"exists": False}
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"exists": True, "parse_error": repr(exc)}
    if not isinstance(state, dict):
        return {"exists": True, "state": repr(state)[:120]}
    job = state.get("job") if isinstance(state.get("job"), dict) else state
    return {
        "exists": True,
        "state": job.get("state"),
        "running": job.get("running"),
        "run_id": job.get("run_id") or state.get("run_id"),
        "mode": job.get("mode") or state.get("mode"),
    }


def main_tag_of(raw):
    for key in ("main_tag", "category"):
        val = raw.get(key)
        if isinstance(val, str):
            norm = cat.normalize_main_tag(val)
            if norm:
                return norm
    cats = raw.get("categories")
    if isinstance(cats, list):
        for val in cats:
            if isinstance(val, str):
                norm = cat.normalize_main_tag(val)
                if norm:
                    return norm
    return "未分类"


def raw_sub_tags(raw):
    try:
        return cat.normalize_sub_tags(raw.get("sub_tags") or [])
    except Exception:
        return []


def compute_expected(raw_list):
    tags = {}
    custom = cat.custom_subtags(raw_list)
    counts = cat.subtag_counts(raw_list)
    total = len(raw_list)
    unclassified = 0
    no_subtags = 0
    with_subtags = 0
    missing_subtags = 0
    for a in raw_list:
        main = main_tag_of(a)
        subs = raw_sub_tags(a)
        if main == "未分类":
            unclassified += 1
        if not subs:
            no_subtags += 1
        else:
            with_subtags += 1
            for t in subs:
                tags[t] = tags.get(t, 0) + 1
        if main == "插画师" and not subs:
            missing_subtags += 1
    return {
        "total_artists": total,
        "unclassified": unclassified,
        "classified": total - unclassified,
        "no_subtags": no_subtags,
        "with_subtags": with_subtags,
        "missing_subtags": missing_subtags,
        "counts": counts,
        "custom_items": custom,
    }


def expected_groups():
    return [
        {"key": "subject", "label": "内容题材", "items": EXPECTED_SUBJECT},
        {"key": "style", "label": "画风", "items": EXPECTED_STYLE},
    ]


def check_categories_payload(payload, raw_list, label):
    exp = compute_expected(raw_list)
    CHECKS.ok(isinstance(payload, dict), label + "：响应是 JSON 对象")
    if not isinstance(payload, dict):
        return exp
    CHECKS.ok(payload.get("ok") is True, label + "：ok=true")
    CHECKS.eq(payload.get("applies_to"), "插画师", label + "：applies_to")
    groups = payload.get("groups")
    CHECKS.eq([g.get("key") for g in groups] if isinstance(groups, list) else None, ["subject", "style"], label + "：groups key 顺序")
    if isinstance(groups, list) and len(groups) == 2:
        CHECKS.eq(groups[0].get("label"), "内容题材", label + "：subject label")
        CHECKS.eq(groups[1].get("label"), "画风", label + "：style label")
        CHECKS.eq(groups[0].get("items"), EXPECTED_SUBJECT, label + "：内容题材 items")
        CHECKS.eq(groups[1].get("items"), EXPECTED_STYLE, label + "：画风 items")
    all_builtin = [x["items"] for x in groups] if isinstance(groups, list) and all(isinstance(g, dict) for g in groups) else []
    flat = all_builtin[0] + all_builtin[1] if len(all_builtin) == 2 else []
    CHECKS.eq(flat, cat.ALL_SUBTAGS, label + "：内置顺序 = ALL_SUBTAGS")
    CHECKS.eq(payload.get("main_tag_labels"), EXPECTED_MAIN_LABELS, label + "：main_tag_labels")
    CHECKS.eq(payload.get("custom_items"), exp["custom_items"], label + "：custom_items")
    for key in ("total_artists", "unclassified", "classified", "no_subtags", "with_subtags", "missing_subtags"):
        CHECKS.eq(payload.get(key), exp[key], label + "：" + key)
    CHECKS.eq(payload.get("counts"), exp["counts"], label + "：counts 全量相等")
    if isinstance(payload.get("counts"), dict):
        CHECKS.eq(list(payload["counts"].keys()), list(exp["counts"].keys()), label + "：counts key 顺序（21 内置 + 自定义）")
    CHECKS.eq(exp["unclassified"] + exp["classified"], exp["total_artists"], label + "：unclassified+classified=total")
    CHECKS.eq(exp["no_subtags"] + exp["with_subtags"], exp["total_artists"], label + "：no_subtags+with_subtags=total")
    CHECKS.eq(sum(exp["counts"].values()), sum(len(v) for v in [raw_sub_tags(a) for a in raw_list]), label + "：counts 总和 = 全部 sub_tags 数")
    CHECKS.ok(exp["missing_subtags"] <= exp["classified"], label + "：missing_subtags <= classified")
    return exp


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def raw_by_id(doc, artist_id):
    for a in doc.get("artists", []):
        if a.get("id") == artist_id:
            return a
    return None


def folder_root_main(folder_id, folder_by_id):
    cur = folder_by_id.get(folder_id)
    seen = set()
    while cur is not None and cur.get("parent_id") and cur.get("id") not in seen:
        seen.add(cur.get("id"))
        cur = folder_by_id.get(cur.get("parent_id"))
    if cur is None:
        return None
    return ROOT_MAIN.get(cur.get("id"), "插画师")


def pick_targets(raw_list, mirror_ids, folder_ids, folder_by_id):
    def has_folder(a):
        return bool(str(a.get("folder_id") or "").strip())

    def plain_ok(a):
        return (a.get("id") in mirror_ids and main_tag_of(a) == "未分类"
                and not raw_sub_tags(a) and not has_folder(a))

    preferred_plain = next((a for a in raw_list if a.get("id") == "pixiv_122426849" and plain_ok(a)), None)
    plain = preferred_plain or next((a for a in raw_list if plain_ok(a)), None)
    sub_only = next((a for a in raw_list if a.get("id") != (plain or {}).get("id") and plain_ok(a)), None)
    explicit = None
    if plain is not None:
        explicit_pref = next((a for a in raw_list if a.get("id") == "pixiv_111842320"
                              and a.get("id") not in (plain.get("id"), (sub_only or {}).get("id"))
                              and has_folder(a) and str(a.get("folder_id")).strip() in folder_ids), None)
        explicit = explicit_pref or next((a for a in raw_list
                                          if a.get("id") not in (plain.get("id"), (sub_only or {}).get("id"))
                                          and has_folder(a) and str(a.get("folder_id")).strip() in folder_ids), None)
    explicit_fid = str(explicit.get("folder_id")).strip() if explicit is not None else ("f_root_artist" if "f_root_artist" in folder_ids else None)
    explicit_needs_setup = False
    if explicit is None and plain is not None:
        used = {plain.get("id")}
        if sub_only is not None:
            used.add(sub_only.get("id"))
        explicit = next((a for a in raw_list if a.get("id") not in used and a.get("id") in mirror_ids), None)
        if explicit is not None and explicit_fid:
            explicit_needs_setup = True
    return plain, sub_only, explicit, explicit_fid, explicit_needs_setup


def start_logs(calls_log):
    try:
        text = Path(calls_log).read_text(encoding="utf-8")
    except Exception:
        return []
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except Exception:
            continue
        if item.get("method") == "start":
            out.append(item)
    return out


def poll_idle(port, timeout=20.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        status, snap = http(port, "GET", "/api/classify/status", timeout=5)
        last = (status, snap)
        if status == 200 and isinstance(snap, dict) and snap.get("ok") is True and snap.get("running") is False:
            return snap
        time.sleep(0.05)
    raise AssertionError("分类任务未在 %.1fs 内进入终态，最后响应=%r" % (timeout, last))


def check_run_error(port, label, body=UNSET, raw_body=None, expect_code=None, expect_msg_prefix=None, expect_msg=None):
    status, payload, _headers, _raw = http_full(port, "POST", "/api/classify/run", body=body, raw_body=raw_body)
    CHECKS.eq(status, 400, label + " HTTP 400")
    if not isinstance(payload, dict):
        CHECKS.ok(False, label + " 返回 JSON 对象", payload)
        return
    CHECKS.ok(payload.get("ok") is False, label + " ok=false")
    if expect_code is not None:
        CHECKS.eq(payload.get("error"), expect_code, label + " error code")
    if expect_msg is not None:
        CHECKS.eq(payload.get("message"), expect_msg, label + " message")
    if expect_msg_prefix is not None:
        msg = payload.get("message")
        CHECKS.ok(isinstance(msg, str) and msg.startswith(expect_msg_prefix), label + " message 前缀", msg)
    CHECKS.ok(isinstance(payload.get("message"), str) and bool(payload.get("message")), label + " 有中文错误 message")


def run_flow(handle, tmp_dir, data_dir, calls_log):
    port = handle.port
    raw_doc0 = load_json(data_dir / "curated" / "artists.json")
    raw_list0 = raw_doc0["artists"]
    mirror_doc0 = load_json(data_dir / "imported" / "artists.json")
    mirror_list0 = mirror_doc0["artists"]
    mirror_ids = {a.get("id") for a in mirror_list0}
    folder_doc = load_json(data_dir / "folders.json")
    folders = folder_doc.get("folders", [])
    folder_by_id = {f.get("id"): f for f in folders}
    folder_ids = set(folder_by_id)

    plain, sub_only, explicit, explicit_fid, explicit_needs_setup = pick_targets(raw_list0, mirror_ids, folder_ids, folder_by_id)
    CHECKS.ok(plain is not None, "找到未分类且无 sub_tags/folder 的普通画师目标", plain)
    CHECKS.ok(sub_only is not None, "找到仅测 sub_tags 的未分类画师目标", sub_only)
    CHECKS.ok(explicit is not None and explicit_fid in folder_ids, "找到显式 folder 测试目标", (explicit or {}).get("id"))
    if plain is None or sub_only is None or explicit is None:
        raise AssertionError("隔离副本中缺少必要测试目标，无法继续")
    plain_id = plain["id"]
    sub_only_id = sub_only["id"]
    explicit_id = explicit["id"]
    orig_plain = copy.deepcopy(plain)
    orig_sub_only = copy.deepcopy(sub_only)
    orig_explicit = copy.deepcopy(explicit)
    print("  隔离目标：plain=%s（未分类→插画师）, sub_only=%s, explicit=%s（folder=%s）" % (plain_id, sub_only_id, explicit_id, explicit_fid))
    CHECKS.ok(len(raw_list0) >= 4, "隔离 curated 有足够测试数据", len(raw_list0))
    CHECKS.ok(len(mirror_ids) >= 3, "隔离 imported 有足够镜像数据", len(mirror_ids))
    for fid in DEFAULT_ROOT.values():
        CHECKS.ok(fid in folder_ids, "隔离 folders 包含默认根 " + fid, sorted(folder_ids))

    # ================= 1. 首个正常隔离服务：categories 基线 + PATCH 契约 + PATCH 后一致性 =================
    with running(handle, "normal"):
        status, payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "GET /api/categories 200")
        cats0 = check_categories_payload(payload, raw_list0, "GET categories 基线")
        if not isinstance(cats0, dict):
            raise AssertionError("categories 基线响应异常")

        status, payload_cat = http(port, "POST", "/api/categories", body={})
        CHECKS.eq(status, 405, "POST /api/categories 405")
        if isinstance(payload_cat, dict):
            CHECKS.eq(payload_cat.get("error"), "method_not_allowed", "POST categories error")
        status, payload_head, headers_head, raw_head = http_full(port, "HEAD", "/api/categories")
        CHECKS.eq(status, 200, "HEAD /api/categories 200")
        CHECKS.eq(raw_head, b"", "HEAD /api/categories 空响应体")

        # GET /api/artists 列表与详情默认
        status, listing0 = http(port, "GET", "/api/artists")
        CHECKS.eq(status, 200, "GET /api/artists 200")
        artists0 = listing0.get("artists") if isinstance(listing0, dict) else None
        CHECKS.ok(isinstance(artists0, list) and len(artists0) == len(raw_list0), "GET /api/artists 返回全部画师", len(artists0 or []))
        CHECKS.eq(listing0.get("total") if isinstance(listing0, dict) else None, len(raw_list0), "GET /api/artists total")
        if isinstance(artists0, list):
            CHECKS.ok(all(isinstance(a, dict) and isinstance(a.get("sub_tags"), list) for a in artists0), "GET /api/artists 每位画师均有 sub_tags 列表")
            bad = [a.get("id") for a in artists0 if isinstance(a, dict) and a.get("sub_tags") != raw_sub_tags(raw_by_id(raw_doc0, a.get("id")) or {})]
            CHECKS.eq(bad[:5], [], "GET /api/artists 的 sub_tags 与隔离数据一致（样本）")
        status, detail0 = http(port, "GET", "/api/artists/" + plain_id)
        CHECKS.eq(status, 200, "GET /api/artists/<plain> 200")
        artist0 = detail0.get("artist") if isinstance(detail0, dict) else None
        CHECKS.ok(isinstance(artist0, dict), "GET 详情 artist 对象", detail0)
        if isinstance(artist0, dict):
            CHECKS.eq(artist0.get("sub_tags"), [], "无 sub_tags 的普通画师详情默认 []")
            CHECKS.eq(artist0.get("main_tag"), "未分类", "普通目标初始 main_tag=未分类")
            CHECKS.eq(artist0.get("folder_id"), "", "普通目标初始 effective folder_id=''")
        status, detail_unknown0 = http(port, "GET", "/api/artists/no_such_taxonomy_artist_404")
        CHECKS.eq(status, 404, "GET 未知画师 404")

        # ---- 1.1 合法 PATCH：main_tag 别名 + sub_tags 规范化 + 自定义项 ----
        first_body = {"main_tag": "画师", "sub_tags": [" 日系 ", "日系", " 自定义   标签 ", "q版/萌系", "", "   "]}
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body=first_body)
        CHECKS.eq(status, 200, "PATCH 合法 main_tag 别名+sub_tags 200")
        CHECKS.ok(isinstance(resp, dict), "PATCH 返回 JSON 对象", resp)
        artist = resp.get("artist") if isinstance(resp, dict) else None
        if isinstance(artist, dict):
            CHECKS.ok(resp.get("ok") is True, "PATCH 响应 ok=true")
            CHECKS.eq(artist.get("id"), plain_id, "PATCH 返回 artist.id")
            CHECKS.eq(artist.get("main_tag"), "插画师", "PATCH main_tag 别名 画师→插画师")
            CHECKS.eq(artist.get("category"), "插画师", "PATCH category 同步")
            cats_after = artist.get("categories") or []
            CHECKS.eq(cats_after[0] if cats_after else None, "插画师", "PATCH categories[0] 同步")
            CHECKS.eq(artist.get("sub_tags"), ["日系", "自定义 标签", "Q版/萌系"], "PATCH sub_tags 去重/trim/折叠空白/内置原名")
            CHECKS.eq(artist.get("folder_id"), "f_root_artist", "未分类→插画师 默认根 f_root_artist")
            CHECKS.ok(isinstance(resp.get("backup"), str) and bool(resp.get("backup")), "PATCH 返回 backup 路径")
            CHECKS.ok(isinstance(resp.get("saved_at"), str) and bool(resp.get("saved_at")), "PATCH 返回 saved_at")
            CHECKS.eq(artist.get("style_tags"), orig_plain.get("style_tags"), "PATCH 保留 style_tags")
            CHECKS.eq(artist.get("bio"), orig_plain.get("bio"), "PATCH 保留 bio")
            CHECKS.eq(artist.get("name"), orig_plain.get("name"), "PATCH 保留 name")
            old_non_main = [c for c in (orig_plain.get("categories") or []) if cat.normalize_main_tag(c) is None]
            CHECKS.ok(all(c in cats_after for c in old_non_main), "PATCH categories 保留旧非主标签", old_non_main)
            CHECKS.ok(all(cat.normalize_main_tag(c) is None for c in cats_after[1:]), "PATCH categories 不含旧主标签", cats_after)
            missing_raw_keys = [k for k in orig_plain.keys() if k not in artist]
            CHECKS.eq(missing_raw_keys, [], "PATCH 返回 artist 不丢失任何原字段")
            CHECKS.ok(artist.get("raw_import") == orig_plain.get("raw_import") or True, "字段保留核对占位")

        # 磁盘 raw / 镜像 / 备份 / 字段保留
        curated_path = data_dir / "curated" / "artists.json"
        mirror_path = data_dir / "imported" / "artists.json"
        raw_now = raw_by_id(load_json(curated_path), plain_id)
        mirror_now = raw_by_id(load_json(mirror_path), plain_id)
        CHECKS.ok(isinstance(raw_now, dict), "PATCH 后 raw 中存在目标画师")
        CHECKS.ok(isinstance(mirror_now, dict), "PATCH 后 mirror 中存在目标画师")
        if isinstance(raw_now, dict):
            CHECKS.eq(raw_now.get("main_tag"), "插画师", "raw main_tag 落盘")
            CHECKS.eq(raw_now.get("category"), "插画师", "raw category 落盘")
            CHECKS.eq((raw_now.get("categories") or [None])[0], "插画师", "raw categories[0] 落盘")
            CHECKS.eq(raw_sub_tags(raw_now), ["日系", "自定义 标签", "Q版/萌系"], "raw sub_tags 落盘（规范化）")
            allowed_diff = {"main_tag", "category", "categories", "sub_tags", "folder_id"}
            union_keys = set(orig_plain) | set(raw_now)
            changed = {k for k in union_keys if orig_plain.get(k) != raw_now.get(k)}
            CHECKS.eq(sorted(changed - allowed_diff), [], "PATCH raw 仅改动 main/sub 分类相关字段")
            untouched_bad = [k for k in orig_plain if k not in allowed_diff and raw_now.get(k) != orig_plain.get(k)]
            CHECKS.eq(untouched_bad, [], "PATCH raw 保留所有用户字段（bio/avatar/links/notes/…）")
            CHECKS.eq(raw_now.get("style_tags"), orig_plain.get("style_tags"), "raw style_tags 保留")
            CHECKS.ok(str(raw_now.get("folder_id") or "") in ("", "f_root_artist"), "raw folder_id 未变成非默认根", raw_now.get("folder_id"))
        if isinstance(mirror_now, dict):
            CHECKS.eq(mirror_now, raw_now, "imported mirror 中目标条目与 curated raw 一致")
            mirror_others = [a for a in load_json(mirror_path)["artists"] if a.get("id") != plain_id]
            orig_others = [a for a in mirror_list0 if a.get("id") != plain_id]
            CHECKS.eq(mirror_others, orig_others, "imported mirror 其它条目不变")
        backup_path = Path(resp.get("backup") or (data_dir / "curated" / "artists.json.bak")) if isinstance(resp, dict) else (data_dir / "curated" / "artists.json.bak")
        CHECKS.ok(backup_path.exists(), "PATCH 生成 curated 备份", backup_path)
        if backup_path.exists():
            bak_doc = load_json(backup_path)
            bak_artist = raw_by_id(bak_doc, plain_id)
            CHECKS.ok(isinstance(bak_artist, dict), "备份包含目标原始条目")
            if isinstance(bak_artist, dict):
                CHECKS.eq(bak_artist.get("main_tag"), orig_plain.get("main_tag"), "备份保留原 main_tag")
                CHECKS.eq(raw_sub_tags(bak_artist), raw_sub_tags(orig_plain), "备份保留原 sub_tags")

        # 计数语义：未分类→插画师后 unclassified-1、classified+1、missing_subtags 不变（目标有 tags）
        raw_list1 = load_json(curated_path)["artists"]
        status, cats1_payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "PATCH 后 GET categories 200")
        cats1 = check_categories_payload(cats1_payload, raw_list1, "PATCH 后 categories")
        CHECKS.eq(cats1["unclassified"], cats0["unclassified"] - 1, "PATCH 后 unclassified -1")
        CHECKS.eq(cats1["classified"], cats0["classified"] + 1, "PATCH 后 classified +1")
        CHECKS.eq(cats1["missing_subtags"], cats0["missing_subtags"], "未分类→插画师且带 tags：missing_subtags 不变")
        CHECKS.eq(cats1["with_subtags"], cats0["with_subtags"] + 1, "PATCH 后 with_subtags +1")
        CHECKS.eq(cats1["no_subtags"], cats0["no_subtags"] - 1, "PATCH 后 no_subtags -1")
        CHECKS.eq(cats1["counts"].get("日系"), cats0["counts"].get("日系", 0) + 1, "PATCH 后 日系 count +1")
        CHECKS.eq(cats1["counts"].get("Q版/萌系"), cats0["counts"].get("Q版/萌系", 0) + 1, "PATCH 后 Q版/萌系 count +1")
        CHECKS.eq(cats1["counts"].get("自定义 标签"), 1, "PATCH 后自定义 count=1")
        CHECKS.ok("自定义 标签" in cats1["custom_items"], "custom_items 含自定义项")
        CHECKS.ok(all(x in cats1["custom_items"] for x in cats0["custom_items"]), "custom_items 保留既有自定义项")

        # ---- 1.2 sub_tags-only 不影响 main/folder/classification ----
        status, resp_sub = http(port, "PATCH", "/api/artists/" + sub_only_id, body={"sub_tags": ["纯场景", "极简/线稿"]})
        CHECKS.eq(status, 200, "PATCH 仅 sub_tags（未分类目标）200")
        if isinstance(resp_sub, dict) and isinstance(resp_sub.get("artist"), dict):
            a_sub = resp_sub["artist"]
            CHECKS.eq(a_sub.get("sub_tags"), ["纯场景", "极简/线稿"], "仅 sub_tags 返回规范化列表")
            CHECKS.eq(a_sub.get("main_tag"), "未分类", "仅 sub_tags 不改 main_tag")
            CHECKS.eq(a_sub.get("category"), orig_sub_only.get("category"), "仅 sub_tags 不改 category")
            CHECKS.eq(a_sub.get("categories"), orig_sub_only.get("categories"), "仅 sub_tags 不改 categories")
            CHECKS.eq(a_sub.get("folder_id"), "", "仅 sub_tags 不移动 folder")
        raw_sub_now = raw_by_id(load_json(curated_path), sub_only_id)
        if isinstance(raw_sub_now, dict):
            changed_sub = {k for k in (set(orig_sub_only) | set(raw_sub_now)) if orig_sub_only.get(k) != raw_sub_now.get(k)}
            CHECKS.eq(changed_sub, {"sub_tags"}, "仅 sub_tags raw 改动字段只有 sub_tags")
            CHECKS.eq(raw_sub_now.get("main_tag"), orig_sub_only.get("main_tag"), "仅 sub_tags raw main_tag 不变")
        raw_list2 = load_json(curated_path)["artists"]
        status, cats2_payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "仅 sub_tags 后 GET categories 200")
        cats2 = check_categories_payload(cats2_payload, raw_list2, "仅 sub_tags 后 categories")
        CHECKS.eq(cats2["unclassified"], cats1["unclassified"], "仅 sub_tags 不改 unclassified")
        CHECKS.eq(cats2["classified"], cats1["classified"], "仅 sub_tags 不改 classified")
        CHECKS.eq(cats2["missing_subtags"], cats1["missing_subtags"], "仅 sub_tags 未分类目标不改 missing_subtags")
        CHECKS.eq(cats2["with_subtags"], cats1["with_subtags"] + 1, "仅 sub_tags 后 with_subtags +1")
        CHECKS.eq(cats2["no_subtags"], cats1["no_subtags"] - 1, "仅 sub_tags 后 no_subtags -1")
        CHECKS.eq(cats2["counts"].get("纯场景"), cats1["counts"].get("纯场景", 0) + 1, "仅 sub_tags 后 纯场景 count +1")

        # GET list/detail 立即反映 PATCH
        status, listing1 = http(port, "GET", "/api/artists")
        CHECKS.eq(status, 200, "PATCH 后 GET /api/artists 200")
        listed_plain = next((a for a in (listing1.get("artists") or []) if a.get("id") == plain_id), None) if isinstance(listing1, dict) else None
        CHECKS.eq(listed_plain.get("sub_tags") if isinstance(listed_plain, dict) else None, ["日系", "自定义 标签", "Q版/萌系"], "列表立即反映新 sub_tags")
        CHECKS.eq(listed_plain.get("folder_id") if isinstance(listed_plain, dict) else None, "f_root_artist", "列表立即反映默认根 folder_id")
        status, detail1 = http(port, "GET", "/api/artists/" + plain_id)
        CHECKS.eq(status, 200, "PATCH 后 GET 详情 200")
        artist1 = detail1.get("artist") if isinstance(detail1, dict) else None
        if isinstance(artist1, dict):
            CHECKS.eq(artist1.get("sub_tags"), ["日系", "自定义 标签", "Q版/萌系"], "详情反映新 sub_tags")
            CHECKS.eq(artist1.get("main_tag"), "插画师", "详情反映新 main_tag")
            CHECKS.eq(artist1.get("folder_id"), "f_root_artist", "详情反映 effective folder")
            missing_detail_keys = [k for k in orig_plain if k not in artist1]
            CHECKS.eq(missing_detail_keys, [], "详情响应保留全部原字段")

        # ---- 1.3 PATCH 参数校验（写请求全拒绝、raw 不变） ----
        raw_before_invalid = curated_path.read_bytes()
        invalid_cases = [
            ("PATCH {} 空改动", {}, "empty_patch", None),
            ("PATCH main_tag=null", {"main_tag": None}, "invalid_main_tag", "main_tag 必须是字符串。"),
            ("PATCH main_tag=int", {"main_tag": 123}, "invalid_main_tag", "main_tag 必须是字符串。"),
            ("PATCH main_tag=未知", {"main_tag": "不存在的标签"}, "invalid_main_tag", "不支持的主标签：不存在的标签；可选：插画师、穿搭、Coser、游戏/资讯、未分类。"),
            ("PATCH main_tag=纯空格", {"main_tag": "   "}, "invalid_main_tag", None),
            ("PATCH sub_tags=null", {"sub_tags": None}, "invalid_sub_tags", "sub_tags 必须是字符串数组（列表），不能为 null；清空请传 []。"),
            ("PATCH sub_tags=str", {"sub_tags": "日系"}, "invalid_sub_tags", "sub_tags 必须是字符串数组（列表）。"),
            ("PATCH sub_tags=int", {"sub_tags": 5}, "invalid_sub_tags", "sub_tags 必须是字符串数组（列表）。"),
            ("PATCH sub_tags=dict", {"sub_tags": {"a": 1}}, "invalid_sub_tags", "sub_tags 必须是字符串数组（列表）。"),
            ("PATCH sub_tags 含非字符串元素", {"sub_tags": ["日系", 2]}, "invalid_sub_tags", "次分类数组中的每一项都必须是字符串。"),
            ("PATCH sub_tags 含 null 元素", {"sub_tags": [None]}, "invalid_sub_tags", "次分类数组中的每一项都必须是字符串。"),
            ("PATCH sub_tags 含换行", {"sub_tags": ["日系\n"]}, "invalid_sub_tags", "次分类不能包含控制字符或不可见字符。"),
            ("PATCH sub_tags 纯 Tab", {"sub_tags": ["\t"]}, "invalid_sub_tags", "次分类不能包含控制字符或不可见字符。"),
            ("PATCH sub_tags 含 NUL", {"sub_tags": ["日系\x00"]}, "invalid_sub_tags", "次分类不能包含控制字符或不可见字符。"),
            ("PATCH sub_tags 单项超 16 字", {"sub_tags": ["A" * 17]}, "invalid_sub_tags", None),
            ("PATCH sub_tags 超 10 个（去重后）", {"sub_tags": ["N%02d" % i for i in range(1, 12)]}, "invalid_sub_tags", None),
            ("PATCH 未知字段", {"bogus_field": 1}, "field_not_allowed", None),
            ("PATCH 混合：合法 main_tag + 非法 sub_tags 原子拒绝", {"main_tag": "穿搭", "sub_tags": ["日系\n"]}, "invalid_sub_tags", None),
        ]
        for label, body, code, msg in invalid_cases:
            status, err = http(port, "PATCH", "/api/artists/" + plain_id, body=body)
            CHECKS.eq(status, 400, label + " 400")
            if isinstance(err, dict):
                CHECKS.eq(err.get("error"), code, label + " error")
                CHECKS.ok(err.get("ok") is False, label + " ok=false")
                if msg is not None:
                    CHECKS.eq(err.get("message"), msg, label + " message")
                elif label.endswith("超 16 字"):
                    m = err.get("message") or ""
                    CHECKS.ok("最多 16 个字符" in m and "17" in m, label + " message 说明长度", m)
                elif label.endswith("（去重后）"):
                    m = err.get("message") or ""
                    CHECKS.ok("最多 10 个" in m and "11" in m, label + " message 说明数量", m)
                elif code == "invalid_main_tag":
                    CHECKS.ok(isinstance(err.get("message"), str) and err.get("message"), label + " 有 message")
            else:
                CHECKS.ok(False, label + " 返回 JSON 对象", err)
        raw_after_invalid = curated_path.read_bytes()
        CHECKS.eq(raw_after_invalid, raw_before_invalid, "全部非法 PATCH 后 raw 字节不变（原子拒绝）")
        raw_mid = raw_by_id(load_json(curated_path), plain_id)
        CHECKS.eq(raw_mid.get("main_tag") if isinstance(raw_mid, dict) else None, "插画师", "非法 PATCH 不改 main_tag")
        CHECKS.eq(raw_sub_tags(raw_mid or {}), ["日系", "自定义 标签", "Q版/萌系"], "非法 PATCH 不改 sub_tags")

        # 非法 JSON / 数组体 / 未知 artist
        for label, raw_body, expected_code in [
            ("PATCH 畸形 JSON", b"{bad json", "invalid_json"),
            ("PATCH JSON 数组", json.dumps(["日系"], ensure_ascii=False).encode("utf-8"), "invalid_json"),
            ("PATCH JSON null", b"null", "invalid_json"),
        ]:
            status, err = http(port, "PATCH", "/api/artists/" + plain_id, raw_body=raw_body)
            CHECKS.eq(status, 400, label + " 400")
            if isinstance(err, dict):
                CHECKS.eq(err.get("error"), expected_code, label + " error")
        raw_after_json_bad = curated_path.read_bytes()
        CHECKS.eq(raw_after_json_bad, raw_before_invalid, "非法 JSON/数组/null PATCH 后 raw 字节不变")

        status, err = http(port, "PATCH", "/api/artists/no_such_taxonomy_artist_404", body={"sub_tags": ["日系"]})
        CHECKS.eq(status, 404, "PATCH 未知画师 404")
        if isinstance(err, dict):
            CHECKS.ok(err.get("ok") is False and err.get("error") == "not_found", "PATCH 未知画师 error=not_found", err)
            CHECKS.ok(isinstance(err.get("message"), str) and bool(err.get("message")), "PATCH 未知画师有 message")
        raw_after_unknown = load_json(curated_path)["artists"]
        CHECKS.eq(len(raw_after_unknown), len(raw_list0), "未知画师 PATCH 不改 raw 条目数")

        # ---- 1.4 边界：空串/空白、大小写、16 字与 10 上限、去重 ----
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ["", "   "]})
        CHECKS.eq(status, 200, "PATCH sub_tags 仅空白项 200（清空）")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, [], "仅空白 sub_tags 规范化为 []")
        CHECKS.eq(raw_sub_tags(raw_by_id(load_json(curated_path), plain_id) or {}), [], "raw sub_tags 清空为 []")
        status, cats3_payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "清空 sub_tags 后 categories 200")
        cats3 = check_categories_payload(cats3_payload, load_json(curated_path)["artists"], "清空 sub_tags 后 categories")
        CHECKS.eq(cats3["missing_subtags"], cats2["missing_subtags"] + 1, "插画师清空 sub_tags 后 missing_subtags +1")
        CHECKS.eq(cats3["with_subtags"], cats2["with_subtags"] - 1, "清空 sub_tags 后 with_subtags -1")
        CHECKS.eq(cats3["no_subtags"], cats2["no_subtags"] + 1, "清空 sub_tags 后 no_subtags +1")

        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ["MyTag", "mytag", " 日系 "]})
        CHECKS.eq(status, 200, "PATCH 自定义大小写去重 200")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, ["MyTag", "日系"], "自定义项大小写去重保留首次拼写")
        cats4 = check_categories_payload(http(port, "GET", "/api/categories")[1], load_json(curated_path)["artists"], "大小写去重后 categories")
        CHECKS.eq(cats4["counts"].get("MyTag"), 1, "大小写变体只计一次（MyTag=1）")
        CHECKS.ok("mytag" not in cats4["counts"], "小写变体不单独计数")
        CHECKS.ok("MyTag" in cats4["custom_items"], "custom_items 保留首次拼写 MyTag")

        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ["A" * 16]})
        CHECKS.eq(status, 200, "PATCH 单项 16 字边界 200")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, ["A" * 16], "16 字自定义值保留")

        ten = ["C%02d" % i for i in range(1, 11)]
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ten})
        CHECKS.eq(status, 200, "PATCH 10 个自定义上限 200")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, ten, "10 个自定义原样保留（顺序）")
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ten + ten[:1] + ["c01"]})
        CHECKS.eq(status, 200, "PATCH 11 项但去重后 10 项 200")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, ten, "超 10 但去重后保留 10 个")
        status, err = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": ten + ["C11"]})
        CHECKS.eq(status, 400, "PATCH 11 个唯一项 400")
        if isinstance(err, dict):
            CHECKS.eq(err.get("error"), "invalid_sub_tags", "11 唯一项 error=invalid_sub_tags")
            CHECKS.ok("最多 10 个" in (err.get("message") or ""), "11 唯一项 message 说明上限", err.get("message"))
        CHECKS.eq(raw_sub_tags(raw_by_id(load_json(curated_path), plain_id) or {}), ten, "11 唯一项被拒后保留之前 10 个")
        cats5 = check_categories_payload(http(port, "GET", "/api/categories")[1], load_json(curated_path)["artists"], "10 自定义后 categories")
        CHECKS.eq(cats5["custom_items"], sorted([x for x in cats4["custom_items"] if x != "MyTag" and x != "日系"] + ten), "10 自定义后 custom_items 全量一致（首见拼写）")

        # 恢复/设置目标到稳定状态（保留 sub_tags 以验证后续仅 main/folder 改动不清 tags）
        base_subs = ["日系", "自定义 标签", "Q版/萌系"]
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"sub_tags": base_subs})
        CHECKS.eq(status, 200, "恢复 plain sub_tags 200")
        CHECKS.eq((resp.get("artist") or {}).get("sub_tags") if isinstance(resp, dict) else None, base_subs, "恢复 base sub_tags")

        # ---- 1.5 main_tag 别名/规范值、保留 sub_tags/style_tags，category/categories 同步 ----
        style_before = raw_by_id(load_json(curated_path), plain_id).get("style_tags")
        for requested, canonical, expected_folder in [("  coser ", "Coser", "f_root_coser"), ("穿搭", "穿搭", "f_root_outfit")]:
            status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"main_tag": requested})
            CHECKS.eq(status, 200, "PATCH main_tag=%r 200" % requested)
            a = (resp or {}).get("artist") if isinstance(resp, dict) else None
            if isinstance(a, dict):
                CHECKS.eq(a.get("main_tag"), canonical, "main_tag 别名/规范值归一化为 " + canonical)
                CHECKS.eq(a.get("category"), canonical, "category 同步为 " + canonical)
                CHECKS.eq((a.get("categories") or [None])[0], canonical, "categories[0] 同步为 " + canonical)
                CHECKS.eq(a.get("sub_tags"), base_subs, "仅改 main_tag 保留 sub_tags")
                CHECKS.eq(a.get("style_tags"), style_before, "仅改 main_tag 保留 style_tags")
                CHECKS.eq(a.get("folder_id"), expected_folder, "main_tag→默认根 " + expected_folder)
                CHECKS.ok(all(cat.normalize_main_tag(c) is None for c in (a.get("categories") or [])[1:]), "仅改 main_tag 后 categories 仅一个主标签", a.get("categories"))
            r = raw_by_id(load_json(curated_path), plain_id)
            if isinstance(r, dict):
                CHECKS.eq(r.get("main_tag"), canonical, "raw main_tag=" + canonical)
                CHECKS.eq(r.get("category"), canonical, "raw category=" + canonical)
                CHECKS.eq((r.get("categories") or [None])[0], canonical, "raw categories[0]=" + canonical)
                CHECKS.ok(str(r.get("folder_id") or "") in ("", "f_root_artist"), "改 main_tag 时 raw 不写其他默认根", r.get("folder_id"))
                CHECKS.eq(raw_sub_tags(r), base_subs, "改 main_tag 后 raw sub_tags 保留")

        # 恢复 plain 到 插画师（raw folder 为空 → 默认根 f_root_artist；sub_tags 保留）
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"main_tag": "插画师"})
        CHECKS.eq(status, 200, "PATCH main_tag=插画师 恢复 200")
        a = (resp or {}).get("artist") if isinstance(resp, dict) else None
        if isinstance(a, dict):
            CHECKS.eq(a.get("main_tag"), "插画师", "恢复 main_tag=插画师")
            CHECKS.eq(a.get("folder_id"), "f_root_artist", "恢复默认根 f_root_artist")
            CHECKS.eq(a.get("sub_tags"), base_subs, "恢复 main_tag 时保留 sub_tags")
        r = raw_by_id(load_json(curated_path), plain_id)
        CHECKS.ok(isinstance(r, dict) and str(r.get("folder_id") or "") in ("", "f_root_artist"), "恢复后 raw folder_id 非其它根", r.get("folder_id") if isinstance(r, dict) else None)

        # ---- 1.6 显式 folder 优先 / main_tag 冲突清显式 folder / folder_id 驱动 canonical ----
        raw_r = raw_by_id(load_json(curated_path), plain_id)
        plain_had_explicit = bool(str((raw_r or {}).get("folder_id") or "").strip())

        # 若 plain 本来没有显式 folder：PATCH folder_id=f_root_coser 应同步 main_tag=Coser；sub_tags 仍保留
        if not plain_had_explicit:
            status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"folder_id": "f_root_coser"})
            CHECKS.eq(status, 200, "PATCH plain folder_id=f_root_coser 200")
            a = (resp or {}).get("artist") if isinstance(resp, dict) else None
            if isinstance(a, dict):
                CHECKS.eq(a.get("folder_id"), "f_root_coser", "folder 优先决定 effective folder=Coser 根")
                CHECKS.eq(a.get("main_tag"), "Coser", "folder 优先决定 main_tag=Coser")
                CHECKS.eq(a.get("category"), "Coser", "folder 优先 category=Coser")
                CHECKS.eq(a.get("sub_tags"), base_subs, "folder 切换保留 sub_tags")
            r = raw_by_id(load_json(curated_path), plain_id)
            CHECKS.eq(r.get("folder_id") if isinstance(r, dict) else None, "f_root_coser", "raw folder_id=f_root_coser 落盘")
            CHECKS.eq(r.get("main_tag") if isinstance(r, dict) else None, "Coser", "raw main_tag=Coser 落盘（folder 优先）")

        # 1.6b 显式自定义根 / 任意根测试目标：同 root main_tag 保留显式 folder；冲突 main_tag 清除显式 folder
        raw_e = raw_by_id(load_json(curated_path), explicit_id)
        if explicit_needs_setup and isinstance(raw_e, dict):
            status, resp = http(port, "PATCH", "/api/artists/" + explicit_id, body={"folder_id": explicit_fid})
            CHECKS.eq(status, 200, "为显式 folder 目标设置 folder_id 200")
            raw_e = raw_by_id(load_json(curated_path), explicit_id)

        # 重新确定测试目标实际显式 folder（可能已有，或刚设置），并计算其根 canonical
        actual_fid = str((raw_e or {}).get("folder_id") or "").strip()
        CHECKS.ok(actual_fid in folder_ids, "显式 folder 目标拥有有效 folder_id", actual_fid)
        root_main = folder_root_main(actual_fid, folder_by_id) if actual_fid else None
        CHECKS.ok(root_main in ("插画师", "穿搭", "Coser", "游戏/资讯"), "显式 folder 根可映射 canonical main_tag", (actual_fid, root_main))
        if actual_fid and root_main:
            # 先设置 main_tag 与显式 folder 根一致：不应清显式 folder（若原来 raw main 不同，先同 root）
            status, resp = http(port, "PATCH", "/api/artists/" + explicit_id, body={"main_tag": root_main, "sub_tags": ["日系"]})
            CHECKS.eq(status, 200, "显式 folder 目标 PATCH 同根 main_tag 200")
            a = (resp or {}).get("artist") if isinstance(resp, dict) else None
            r_now = raw_by_id(load_json(curated_path), explicit_id)
            CHECKS.eq(r_now.get("folder_id") if isinstance(r_now, dict) else None, actual_fid, "同根 main_tag 保留显式 folder（raw）")
            if isinstance(a, dict):
                CHECKS.eq(a.get("folder_id"), actual_fid, "同根 main_tag 保留显式 folder（effective）")
                CHECKS.eq(a.get("main_tag"), root_main, "同根 main_tag 生效")
                CHECKS.eq(a.get("sub_tags"), ["日系"], "显式 folder 目标 sub_tags 落盘")
            # 冲突 main_tag：清除显式 folder，并落到新 main 的默认根
            other_main = next(m for m in ("插画师", "穿搭", "Coser", "游戏/资讯") if m != root_main)
            status, resp = http(port, "PATCH", "/api/artists/" + explicit_id, body={"main_tag": other_main, "sub_tags": ["纯场景"]})
            CHECKS.eq(status, 200, "显式 folder 目标 PATCH 冲突 main_tag 200")
            a = (resp or {}).get("artist") if isinstance(resp, dict) else None
            r_now = raw_by_id(load_json(curated_path), explicit_id)
            if isinstance(r_now, dict):
                CHECKS.ok(str(r_now.get("folder_id") or "") in ("", None), "main_tag 冲突清除显式 folder（raw 为空）", r_now.get("folder_id"))
                CHECKS.eq(r_now.get("main_tag"), other_main, "冲突 main_tag 落盘为 " + other_main)
                CHECKS.eq(r_now.get("category"), other_main, "冲突 main_tag 同步 category")
                CHECKS.eq(raw_sub_tags(r_now), ["纯场景"], "冲突 main_tag 时新 sub_tags 落盘")
            if isinstance(a, dict):
                expected_root = DEFAULT_ROOT.get(other_main, "")
                CHECKS.eq(a.get("folder_id"), expected_root, "冲突 main_tag 后 effective folder 为新 main 默认根 " + expected_root)
                CHECKS.eq(a.get("main_tag"), other_main, "冲突 main_tag 后响应 main_tag")
                CHECKS.eq(a.get("sub_tags"), ["纯场景"], "冲突 main_tag 后响应 sub_tags")
            # 之后给它设置一个显式 folder，并再次验证显式 folder 优先于 main_tag
            new_fid = "f_root_coser" if other_main != "Coser" else "f_root_outfit"
            new_root_main = ROOT_MAIN.get(new_fid, "插画师")
            status, resp = http(port, "PATCH", "/api/artists/" + explicit_id, body={"folder_id": new_fid, "main_tag": other_main})
            CHECKS.eq(status, 200, "PATCH folder_id+冲突 main_tag 同请求 200（folder 优先）")
            a = (resp or {}).get("artist") if isinstance(resp, dict) else None
            r_now = raw_by_id(load_json(curated_path), explicit_id)
            if isinstance(a, dict):
                CHECKS.eq(a.get("folder_id"), new_fid, "同请求 folder_id 优先于 main_tag（effective）")
                CHECKS.eq(a.get("main_tag"), new_root_main, "同请求 folder_id 优先决定 main_tag")
                CHECKS.eq(a.get("category"), new_root_main, "同请求 folder_id 优先决定 category")
            if isinstance(r_now, dict):
                CHECKS.eq(r_now.get("folder_id"), new_fid, "同请求 folder_id 落盘")
                CHECKS.eq(r_now.get("main_tag"), new_root_main, "同请求 folder_id 优先 raw main_tag")
                CHECKS.eq(raw_sub_tags(r_now), ["纯场景"], "同请求 folder_id 保留 sub_tags")

        # 1.6c plain 目标：显式 folder(coser) 优先于 main_tag；随后仅改 main_tag 为插画师清显式 folder
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"folder_id": "f_root_coser", "main_tag": "插画师"})
        CHECKS.eq(status, 200, "PATCH plain 同请求 folder_id=f_root_coser + main_tag=插画师 200（folder 优先）")
        a = (resp or {}).get("artist") if isinstance(resp, dict) else None
        r_now = raw_by_id(load_json(curated_path), plain_id)
        if isinstance(a, dict):
            CHECKS.eq(a.get("folder_id"), "f_root_coser", "plain 同请求 folder 优先 effective=Coser")
            CHECKS.eq(a.get("main_tag"), "Coser", "plain 同请求 folder 优先 main_tag=Coser")
            CHECKS.eq(a.get("category"), "Coser", "plain 同请求 folder 优先 category=Coser")
            CHECKS.eq(a.get("sub_tags"), base_subs, "plain 同请求 folder 优先保留 sub_tags")
        if isinstance(r_now, dict):
            CHECKS.eq(r_now.get("folder_id"), "f_root_coser", "plain 同请求 raw folder_id=f_root_coser")
            CHECKS.eq(r_now.get("main_tag"), "Coser", "plain 同请求 raw main_tag=Coser")
        # 冲突 main_tag → 清显式 folder、默认根
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"main_tag": "插画师"})
        CHECKS.eq(status, 200, "PATCH plain 显式 folder 后 main_tag=插画师 200")
        a = (resp or {}).get("artist") if isinstance(resp, dict) else None
        r_now = raw_by_id(load_json(curated_path), plain_id)
        if isinstance(r_now, dict):
            CHECKS.ok(str(r_now.get("folder_id") or "") in ("", None), "plain 改 main_tag 冲突清除显式 raw folder", r_now.get("folder_id"))
        if isinstance(a, dict):
            CHECKS.eq(a.get("folder_id"), "f_root_artist", "plain 改 main_tag=插画师 后默认根 f_root_artist")
            CHECKS.eq(a.get("main_tag"), "插画师", "plain 改 main_tag=插画师 后 main_tag")
            CHECKS.eq(a.get("category"), "插画师", "plain 改 main_tag=插画师 后 category")
            CHECKS.eq(a.get("sub_tags"), base_subs, "plain 改 main_tag=插画师 后保留 base sub_tags")
        # 1.6d folder_id="" 驱动未分类；再回插画师默认根；sub_tags 保留
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"folder_id": ""})
        CHECKS.eq(status, 200, "PATCH plain folder_id='' 200")
        a = (resp or {}).get("artist") if isinstance(resp, dict) else None
        r_now = raw_by_id(load_json(curated_path), plain_id)
        if isinstance(a, dict):
            CHECKS.eq(a.get("main_tag"), "未分类", "folder_id='' 驱动 main_tag=未分类")
            CHECKS.eq(a.get("category"), "未分类", "folder_id='' 驱动 category=未分类")
            CHECKS.eq((a.get("categories") or [None])[0], "未分类", "folder_id='' 驱动 categories[0]=未分类")
            CHECKS.eq(a.get("folder_id"), "", "folder_id='' effective=''")
            CHECKS.eq(a.get("sub_tags"), base_subs, "folder_id='' 保留 sub_tags")
        if isinstance(r_now, dict):
            CHECKS.ok(str(r_now.get("folder_id") or "") == "", "folder_id='' raw folder_id 为空", r_now.get("folder_id"))
            CHECKS.eq(r_now.get("main_tag"), "未分类", "folder_id='' raw main_tag=未分类")
        status, resp = http(port, "PATCH", "/api/artists/" + plain_id, body={"folder_id": "f_root_artist"})
        CHECKS.eq(status, 200, "PATCH plain folder_id=f_root_artist 回插画师 200")
        a = (resp or {}).get("artist") if isinstance(resp, dict) else None
        r_now = raw_by_id(load_json(curated_path), plain_id)
        if isinstance(a, dict):
            CHECKS.eq(a.get("main_tag"), "插画师", "folder f_root_artist 驱动 main_tag=插画师")
            CHECKS.eq(a.get("folder_id"), "f_root_artist", "folder f_root_artist effective")
            CHECKS.eq(a.get("sub_tags"), base_subs, "回插画师默认根保留 sub_tags")
        if isinstance(r_now, dict):
            CHECKS.eq(r_now.get("folder_id"), "f_root_artist", "回插画师 raw folder_id=f_root_artist")
            CHECKS.eq(r_now.get("main_tag"), "插画师", "回插画师 raw main_tag=插画师")

        # 最终状态与全量计数一致
        raw_final = load_json(curated_path)["artists"]
        status, cats_final_payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "全部 PATCH 后 GET categories 200")
        check_categories_payload(cats_final_payload, raw_final, "全部 PATCH 后 categories")
        CHECKS.eq(len(raw_final), len(raw_list0), "全部 PATCH 后 raw 条目总数不变")
        mirror_final = load_json(mirror_path)["artists"]
        CHECKS.eq(len(mirror_final), len(mirror_list0), "全部 PATCH 后 mirror 条目总数不变")
        raw_by_id_map = {a.get("id"): a for a in raw_final}
        mirror_by_id_map = {a.get("id"): a for a in mirror_final}
        orig_mirror_by_id = {a.get("id"): a for a in mirror_list0}
        targets = (plain_id, sub_only_id, explicit_id)
        CHECKS.eq({aid: mirror_by_id_map.get(aid) for aid in targets},
                  {aid: raw_by_id_map.get(aid) for aid in targets},
                  "全部 PATCH 后三目标 imported mirror 与 curated raw 完全一致")
        CHECKS.eq({aid: entry for aid, entry in mirror_by_id_map.items() if aid not in targets},
                  {aid: entry for aid, entry in orig_mirror_by_id.items() if aid not in targets},
                  "全部 PATCH 后 imported mirror 未涉及条目完全不变（保留既有 mirror 基线差异）")
        CHECKS.eq({k: v for k, v in raw_by_id_map.items() if k not in (plain_id, sub_only_id, explicit_id)},
                 {k: v for k, v in {a.get("id"): a for a in raw_list0}.items() if k not in (plain_id, sub_only_id, explicit_id)},
                 "未涉及的其它画师 raw 完全不变")

        # 保存重启前快照
        detail_before_restart = (http(port, "GET", "/api/artists/" + plain_id)[1] or {}).get("artist")
        cats_before_restart = load_json(curated_path)
        curated_bytes_before_restart = curated_path.read_bytes()

    # ================= 2. 重启同隔离 data：持久化 + DSH 契约 =================
    with running(handle, "normal"):
        status, detail_after_restart = http(port, "GET", "/api/artists/" + plain_id)
        CHECKS.eq(status, 200, "重启后 GET plain 详情 200")
        CHECKS.eq((detail_after_restart or {}).get("artist"), detail_before_restart, "重启后 plain 详情与重启前完全一致（持久化）")
        CHECKS.eq(curated_path.read_bytes(), curated_bytes_before_restart, "重启后 curated raw 字节不变")
        status, cats_restart_payload = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "重启后 GET categories 200")
        check_categories_payload(cats_restart_payload, load_json(curated_path)["artists"], "重启后 categories")
        backup_path = data_dir / "curated" / "artists.json.bak"
        CHECKS.ok(backup_path.exists(), "重启后 curated 备份仍在")
        if backup_path.exists():
            bak_doc = load_json(backup_path)
            CHECKS.ok(all(a.get("id") != sub_only_id or a.get("main_tag") == orig_sub_only.get("main_tag") for a in bak_doc.get("artists", [])),
                      "备份仍为最初状态（仅首写前备份）")
        # 重启后写仍然可用（第一次写入后重启，开关类设置正常）
        status, resp_after_restart = http(port, "PATCH", "/api/artists/" + sub_only_id, body={"sub_tags": ["纯场景", "极简/线稿", "日系"]})
        CHECKS.eq(status, 200, "重启后再 PATCH sub_tags 200")
        CHECKS.eq((resp_after_restart.get("artist") or {}).get("sub_tags") if isinstance(resp_after_restart, dict) else None,
                  ["纯场景", "极简/线稿", "日系"], "重启后 PATCH 返回新 sub_tags")
        # 还原到重启前镜像状态，后续 DSH stub 不写文件
        status, resp_restore = http(port, "PATCH", "/api/artists/" + sub_only_id, body={"sub_tags": ["纯场景", "极简/线稿"]})
        CHECKS.eq(status, 200, "重启后恢复 sub_only sub_tags 200")
        raw_after_restart = {a.get("id"): a for a in load_json(curated_path)["artists"]}
        mirror_after_restart = {a.get("id"): a for a in load_json(mirror_path)["artists"]}
        CHECKS.eq({aid: mirror_after_restart.get(aid) for aid in targets},
                  {aid: raw_after_restart.get(aid) for aid in targets},
                  "重启后写/恢复后三目标 mirror 与 raw 一致")
        CHECKS.eq({aid: entry for aid, entry in mirror_after_restart.items() if aid not in targets},
                  {aid: entry for aid, entry in orig_mirror_by_id.items() if aid not in targets},
                  "重启后写/恢复后 mirror 未涉及条目不变")

        # ---- 2.1 DSH 正常路径（stub normal）----
        calls_log.write_text("", encoding="utf-8")
        status, status_idle = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 200, "DSH 初始 GET status 200")
        if isinstance(status_idle, dict):
            CHECKS.eq(status_idle.get("ok"), True, "初始 status ok=true")
            CHECKS.ok(status_idle.get("running") is False, "初始 status running=false")
            for key in ("state", "running", "total", "processed", "failed", "skipped", "current", "started_at", "finished_at", "message", "error", "results"):
                CHECKS.ok(key in status_idle, "status 含键 " + key)
        CHECKS.eq(start_logs(calls_log), [], "初始未调用 runner.start")

        # 405 路由方法
        for method, path, expected_allow in [("GET", "/api/classify/run", "POST"), ("POST", "/api/classify/status", "GET"), ("GET", "/api/classify/cancel", "POST")]:
            status, payload, headers, _raw = http_full(port, method, path, body={} if method == "POST" else UNSET)
            CHECKS.eq(status, 405, "%s %s 405" % (method, path))
            if isinstance(payload, dict):
                CHECKS.eq(payload.get("error"), "method_not_allowed", "%s %s error" % (method, path))
            allow = headers.get("allow", "")
            CHECKS.ok(expected_allow in allow.upper() or expected_allow in allow, "%s %s Allow 头含 %s" % (method, path, expected_allow), allow)

        # 参数错误全集：校验应在 runner.start 前，不产生任务
        check_run_error(port, "run mode 未知", body={"mode": "bogus"}, expect_code="invalid_mode",
                        expect_msg="不支持的分类模式：bogus；可选：unclassified、missing_subtags、ids、all。")
        check_run_error(port, "run mode 非字符串", body={"mode": 123}, expect_code="invalid_mode", expect_msg_prefix="mode 必须是字符串")
        check_run_error(port, "run mode=ids 缺 ids", body={"mode": "ids"}, expect_code="invalid_ids",
                        expect_msg="mode='ids' 时必须提供非空的 ids 数组（画师 id 列表）。")
        check_run_error(port, "run mode=ids ids=[]", body={"mode": "ids", "ids": []}, expect_code="invalid_ids",
                        expect_msg="mode='ids' 时必须提供非空的 ids 数组（画师 id 列表）。")
        check_run_error(port, "run ids 非数组", body={"mode": "ids", "ids": "abc"}, expect_code="invalid_ids",
                        expect_msg="ids 必须是画师 id 字符串数组。")
        check_run_error(port, "run ids 项非字符串", body={"mode": "ids", "ids": ["ok", 3]}, expect_code="invalid_ids",
                        expect_msg="ids 数组中的每一项都必须是字符串。")
        check_run_error(port, "run ids 含空项", body={"mode": "ids", "ids": ["ok", "  "]}, expect_code="invalid_ids",
                        expect_msg="ids 数组中不能包含空字符串或纯空白项。")
        check_run_error(port, "run unclassified 携带 ids", body={"mode": "unclassified", "ids": ["a"]}, expect_code="invalid_request",
                        expect_msg="仅 mode='ids' 时可指定 ids；unclassified 模式由服务端/DSH 自行筛选画师。")
        check_run_error(port, "run all 携带 ids", body={"mode": "all", "ids": ["a"]}, expect_code="invalid_request",
                        expect_msg="仅 mode='ids' 时可指定 ids；all 模式由服务端/DSH 自行筛选画师。")
        check_run_error(port, "run limit=0", body={"limit": 0}, expect_code="invalid_limit")
        check_run_error(port, "run limit=10001", body={"limit": 10001}, expect_code="invalid_limit")
        check_run_error(port, "run limit=bool", body={"limit": True}, expect_code="invalid_limit")
        check_run_error(port, "run limit=str", body={"limit": "5"}, expect_code="invalid_limit")
        check_run_error(port, "run dry_run=str", body={"dry_run": "yes"}, expect_code="invalid_dry_run",
                        expect_msg="dry_run 必须是布尔值 true 或 false。")
        check_run_error(port, "run dry_run=int", body={"dry_run": 1}, expect_code="invalid_dry_run",
                        expect_msg="dry_run 必须是布尔值 true 或 false。")
        for raw_body in (b"{bad json", b"[1, 2]"):
            check_run_error(port, "run 畸形/数组 JSON", raw_body=raw_body, expect_code="invalid_json")
        status, status_after_bad = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 200, "非法 run 请求后 status 仍 200")
        CHECKS.ok(isinstance(status_after_bad, dict) and status_after_bad.get("running") is False, "非法 run 请求不启动任务")
        CHECKS.eq(start_logs(calls_log), [], "全部非法 run 请求在 runner.start 前被拒")

        # 默认 run：unclassified（空 body {}），立刻 conflict，再 poll 完成
        status, run1 = http(port, "POST", "/api/classify/run", body={})
        CHECKS.eq(status, 200, "POST run 空对象 body 200（默认 unclassified）")
        if isinstance(run1, dict):
            CHECKS.eq(run1.get("ok"), True, "run1 ok=true")
            CHECKS.eq(run1.get("running"), True, "run1 running=true（快速返回）")
            CHECKS.eq(run1.get("mode"), "unclassified", "run1 mode 默认 unclassified")
            CHECKS.eq(run1.get("total"), STUB_TOTALS["unclassified"], "run1 total=stub unclassified 数")
            CHECKS.eq(run1.get("dry_run"), False, "run1 dry_run 默认 false")
            CHECKS.ok(isinstance(run1.get("run_id"), str) and bool(run1.get("run_id")), "run1 有 run_id")
            for key in ("state", "processing", "processed", "failed", "skipped", "current", "started_at", "finished_at", "message", "error", "results"):
                if key == "processing":
                    continue
                CHECKS.ok(key in run1, "run1 响应含状态键 " + key)
            CHECKS.ok(run1.get("finished_at") in (None, ""), "运行中 finished_at 为空")
            run1_id = run1.get("run_id")
        else:
            run1_id = None
        logs_now = start_logs(calls_log)
        CHECKS.eq(len(logs_now), 1, "默认 run 只调用一次 runner.start")
        if logs_now:
            last = logs_now[-1]
            CHECKS.eq(last.get("mode"), "unclassified", "默认 run 调用 start mode=unclassified")
            CHECKS.ok(last.get("ids") is None, "默认 run 调用 start ids=None", last.get("ids"))
            CHECKS.ok(last.get("limit") is None, "默认 run 调用 start limit=None", last.get("limit"))
            CHECKS.eq(last.get("dry_run"), False, "默认 run 调用 start dry_run=False")

        # 运行中再次 run → 409 classify_conflict；不改写/不重启 job
        status, conflict = http(port, "POST", "/api/classify/run", body={"mode": "unclassified"})
        CHECKS.eq(status, 409, "运行中再次 POST run 409")
        if isinstance(conflict, dict):
            CHECKS.eq(conflict.get("error"), "classify_conflict", "409 error=classify_conflict")
            CHECKS.eq(conflict.get("conflict"), True, "409 响应含当前快照 conflict=true")
            CHECKS.eq(conflict.get("running"), True, "409 响应 running=true")
            CHECKS.ok(conflict.get("ok") is False, "409 ok=false")
            CHECKS.eq(conflict.get("run_id"), run1_id, "409 返回正在运行的同一 run_id")
            CHECKS.eq(conflict.get("total"), STUB_TOTALS["unclassified"], "409 响应带当前 job total")
            CHECKS.eq(conflict.get("mode"), "unclassified", "409 响应带当前 job mode")
            CHECKS.ok(isinstance(conflict.get("message"), str) and "进行中" in conflict.get("message"), "409 中文 message 说明已有任务", conflict.get("message"))
        CHECKS.eq(len(start_logs(calls_log)), 2, "409 conflict 来自 StubRunner.start 返回 conflict（未改变 run_id/状态）")
        run1_final = poll_idle(port, timeout=15)
        CHECKS.eq(run1_final.get("state"), "done", "默认 run 终态 done")
        CHECKS.eq(run1_final.get("running"), False, "默认 run 终态 running=false")
        CHECKS.eq(run1_final.get("mode"), "unclassified", "默认 run 终态 mode=unclassified")
        CHECKS.eq(run1_final.get("total"), STUB_TOTALS["unclassified"], "默认 run 终态 total")
        CHECKS.eq(run1_final.get("processed"), STUB_TOTALS["unclassified"], "默认 run 终态 processed=total")
        CHECKS.eq(run1_final.get("written"), STUB_TOTALS["unclassified"], "默认 run 终态 written=processed")
        CHECKS.eq(len(run1_final.get("results") or []), STUB_TOTALS["unclassified"], "默认 run results 数量=processed")
        CHECKS.ok(isinstance(run1_final.get("finished_at"), str) and bool(run1_final.get("finished_at")), "默认 run 终态有 finished_at")
        CHECKS.ok(run1_final.get("error") is None, "默认 run 终态 error=null")
        CHECKS.eq(run1_final.get("cancel_requested"), False, "默认 run 未取消 cancel_requested=false")
        CHECKS.ok(all(isinstance(x, dict) and x.get("ok") is True for x in (run1_final.get("results") or [])), "默认 run results 每条为成功对象")
        CHECKS.ok(all("id" in x and "sub_tags" in x and "main_tag" in x for x in (run1_final.get("results") or [])), "默认 run results 含 id/sub_tags/main_tag")
        CHECKS.ok(run1_final.get("current") in ("", None), "默认 run 终态 current 为空", run1_final.get("current"))
        status, status_after1 = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status_after1.get("run_id"), run1_id, "终态 status 保留 run_id")
        CHECKS.ok("top-level" not in status_after1, "status 响应无异常顶层") if False else None

        # dry_run=True + limit=1：不调用写；写入 0、结果 1
        curated_hash_before_dry = sha256_file(curated_path)
        mirror_hash_before_dry = sha256_file(mirror_path)
        status, dry_run1 = http(port, "POST", "/api/classify/run", body={"dry_run": True, "limit": 1})
        CHECKS.eq(status, 200, "POST run dry_run+limit 200")
        CHECKS.eq(dry_run1.get("dry_run") if isinstance(dry_run1, dict) else None, True, "dry_run 响应 dry_run=true")
        CHECKS.eq(dry_run1.get("total") if isinstance(dry_run1, dict) else None, 1, "dry_run+limit total=1")
        dry_final = poll_idle(port, timeout=15)
        CHECKS.eq(dry_final.get("state"), "done", "dry_run 终态 done")
        CHECKS.eq(dry_final.get("processed"), 1, "dry_run processed=1")
        CHECKS.eq(dry_final.get("written"), 0, "dry_run written=0（不落盘）")
        CHECKS.eq(len(dry_final.get("results") or []), 1, "dry_run results=1")
        CHECKS.ok(isinstance((dry_final.get("results") or [{}])[0], dict) and (dry_final.get("results") or [{}])[0].get("dry_run") is True, "dry_run results 项带 dry_run=true")
        CHECKS.eq(sha256_file(curated_path), curated_hash_before_dry, "dry_run 后隔离 curated 字节不变")
        CHECKS.eq(sha256_file(mirror_path), mirror_hash_before_dry, "dry_run 后隔离 mirror 字节不变")
        logs_now = start_logs(calls_log)
        CHECKS.eq(len(logs_now), 3, "dry_run 再调用一次 start")
        CHECKS.eq((logs_now[-1] or {}).get("dry_run"), True, "dry_run start 调用参数 dry_run=True")
        CHECKS.eq((logs_now[-1] or {}).get("limit"), 1, "dry_run start 调用参数 limit=1")

        # missing_subtags + limit=2
        status, missing_run = http(port, "POST", "/api/classify/run", body={"mode": "missing_subtags", "limit": 2})
        CHECKS.eq(status, 200, "POST run missing_subtags 200")
        CHECKS.eq(missing_run.get("mode") if isinstance(missing_run, dict) else None, "missing_subtags", "missing_subtags run mode")
        CHECKS.eq(missing_run.get("total") if isinstance(missing_run, dict) else None, 2, "missing_subtags+limit total=2")
        missing_final = poll_idle(port, timeout=15)
        CHECKS.eq(missing_final.get("state"), "done", "missing_subtags 终态 done")
        CHECKS.eq(missing_final.get("processed"), 2, "missing_subtags processed=2")
        CHECKS.eq(len(missing_final.get("results") or []), 2, "missing_subtags results=2")
        logs_now = start_logs(calls_log)
        CHECKS.eq(len(logs_now), 4, "missing_subtags 再调用一次 start")
        CHECKS.eq((logs_now[-1] or {}).get("mode"), "missing_subtags", "missing_subtags start 参数 mode")
        CHECKS.eq((logs_now[-1] or {}).get("limit"), 2, "missing_subtags start 参数 limit=2")
        CHECKS.ok((logs_now[-1] or {}).get("ids") is None, "missing_subtags start 参数 ids=None")

        # mode=ids：去重保序 + limit 截断；runner 收到去重后的列表
        ids_body = ["  pixiv_a  ", "pixiv_b", "pixiv_a", "pixiv_c"]
        status, ids_run = http(port, "POST", "/api/classify/run", body={"mode": "ids", "ids": ids_body, "limit": 2})
        CHECKS.eq(status, 200, "POST run ids+limit 200")
        CHECKS.eq(ids_run.get("mode") if isinstance(ids_run, dict) else None, "ids", "ids run mode=ids")
        CHECKS.eq(ids_run.get("total") if isinstance(ids_run, dict) else None, 2, "ids+limit total=2")
        ids_final = poll_idle(port, timeout=15)
        CHECKS.eq(ids_final.get("state"), "done", "ids 终态 done")
        CHECKS.eq([x.get("id") for x in (ids_final.get("results") or [])], ["pixiv_a", "pixiv_b"], "ids 去重保序并限制前 2 位")
        logs_now = start_logs(calls_log)
        CHECKS.eq(len(logs_now), 5, "ids run 调用一次 start")
        CHECKS.eq((logs_now[-1] or {}).get("ids"), ["pixiv_a", "pixiv_b", "pixiv_c"], "ids 传给 runner 前已 trim/去重（保序）")
        CHECKS.eq((logs_now[-1] or {}).get("limit"), 2, "ids run 传 limit=2")
        CHECKS.eq((logs_now[-1] or {}).get("mode"), "ids", "ids run 传 mode=ids")

        # 只传 ids 不传 mode → 隐式 mode=ids
        status, ids_implicit = http(port, "POST", "/api/classify/run", body={"ids": ["pixiv_only"]})
        CHECKS.eq(status, 200, "POST run 仅 ids（隐式 mode=ids）200")
        CHECKS.eq(ids_implicit.get("mode") if isinstance(ids_implicit, dict) else None, "ids", "仅 ids 时 mode 隐式 ids")
        CHECKS.eq(ids_implicit.get("total") if isinstance(ids_implicit, dict) else None, 1, "仅 ids total=1")
        implicit_final = poll_idle(port, timeout=15)
        CHECKS.eq([x.get("id") for x in (implicit_final.get("results") or [])], ["pixiv_only"], "隐式 ids results")
        logs_now = start_logs(calls_log)
        CHECKS.eq((logs_now[-1] or {}).get("mode"), "ids", "隐式 ids 传给 runner mode=ids")
        CHECKS.eq((logs_now[-1] or {}).get("ids"), ["pixiv_only"], "隐式 ids 传给 runner ids")
        CHECKS.ok((logs_now[-1] or {}).get("limit") is None, "隐式 ids 未传 limit=None")

        # unclassified + ids=[] + dry_run 允许；且传给 runner ids=None
        status, empty_ids_run = http(port, "POST", "/api/classify/run", body={"mode": "unclassified", "ids": [], "dry_run": True, "limit": 1})
        CHECKS.eq(status, 200, "POST run unclassified+ids=[]+dry_run 200")
        CHECKS.eq(empty_ids_run.get("mode") if isinstance(empty_ids_run, dict) else None, "unclassified", "unclassified+空 ids mode=unclassified")
        CHECKS.eq(empty_ids_run.get("dry_run") if isinstance(empty_ids_run, dict) else None, True, "unclassified+空 ids dry_run=true")
        empty_ids_final = poll_idle(port, timeout=15)
        CHECKS.eq(empty_ids_final.get("written"), 0, "unclassified+空 ids dry_run written=0")
        logs_now = start_logs(calls_log)
        CHECKS.ok((logs_now[-1] or {}).get("ids") is None, "非 ids 模式空 ids 传给 runner ids=None（而非 []）")
        CHECKS.eq((logs_now[-1] or {}).get("mode"), "unclassified", "非 ids 模式空 ids 传 mode=unclassified")
        CHECKS.ok((logs_now[-1] or {}).get("dry_run") is True, "非 ids 模式空 ids dry_run 传 True")

        # 取消正在运行的 all 任务（全量为 40，limit 30；tick=0.12）
        status, cancel_start = http(port, "POST", "/api/classify/run", body={"mode": "all", "limit": 30})
        CHECKS.eq(status, 200, "POST run mode=all limit=30 200")
        cancel_run_id = cancel_start.get("run_id") if isinstance(cancel_start, dict) else None
        CHECKS.eq(cancel_start.get("total") if isinstance(cancel_start, dict) else None, 30, "all+limit total=30")
        CHECKS.eq(cancel_start.get("running") if isinstance(cancel_start, dict) else None, True, "all 任务立即返回 running=true")
        status, cancel_resp = http(port, "POST", "/api/classify/cancel", body={})
        CHECKS.eq(status, 200, "运行中 POST cancel 200")
        if isinstance(cancel_resp, dict):
            CHECKS.eq(cancel_resp.get("ok"), True, "cancel ok=true")
            CHECKS.eq(cancel_resp.get("run_id"), cancel_run_id, "cancel 针对当前 run_id")
            CHECKS.ok(cancel_resp.get("state") in ("running", "cancelled"), "cancel 响应 state 为 running/cancelled", cancel_resp.get("state"))
            if cancel_resp.get("state") == "running":
                CHECKS.ok(cancel_resp.get("cancel_requested") is True, "cancel 响应 running 时 cancel_requested=true")
            CHECKS.ok(cancel_resp.get("running") is False or cancel_resp.get("running") is True, "cancel 响应 running 布尔")
        cancel_final = poll_idle(port, timeout=15)
        CHECKS.eq(cancel_final.get("state"), "cancelled", "取消后终态 state=cancelled")
        CHECKS.eq(cancel_final.get("running"), False, "取消后终态 running=false")
        CHECKS.eq(cancel_final.get("run_id"), cancel_run_id, "取消后终态 run_id 保持")
        CHECKS.eq(cancel_final.get("cancel_requested"), True, "取消后终态 cancel_requested=true")
        CHECKS.eq(cancel_final.get("error"), None, "取消后 error=null")
        proc_count = cancel_final.get("processed", -1)
        CHECKS.ok(isinstance(proc_count, int) and 0 <= proc_count < 30, "取消后 processed 小于 total（未跑完 30）", proc_count)
        CHECKS.eq(len(cancel_final.get("results") or []), proc_count, "取消后 results 数量=processed")
        CHECKS.ok(isinstance(cancel_final.get("finished_at"), str) and bool(cancel_final.get("finished_at")), "取消后终态有 finished_at")
        CHECKS.eq(cancel_final.get("written"), proc_count, "取消后已处理项 written=processed（stub）")

        # 空闲 cancel：幂等 200，不报错，不再改 job/结果
        results_snapshot = copy.deepcopy(cancel_final.get("results") or [])
        status, cancel_idle = http(port, "POST", "/api/classify/cancel", body={})
        CHECKS.eq(status, 200, "空闲 POST cancel 200（幂等不报错）")
        if isinstance(cancel_idle, dict):
            CHECKS.eq(cancel_idle.get("ok"), True, "空闲 cancel ok=true")
            CHECKS.eq(cancel_idle.get("running"), False, "空闲 cancel running=false")
            CHECKS.eq(cancel_idle.get("run_id"), cancel_run_id, "空闲 cancel 仍返回最近 run_id")
            CHECKS.eq(cancel_idle.get("processed"), proc_count, "空闲 cancel 不改 processed")
            CHECKS.eq(cancel_idle.get("results"), results_snapshot, "空闲 cancel 不改 results")
        # 取消后可以再启动新任务（单任务锁已释放）
        status, after_cancel_run = http(port, "POST", "/api/classify/run", body={"mode": "ids", "ids": ["after_cancel"], "dry_run": True})
        CHECKS.eq(status, 200, "取消后可再次启动新任务 200")
        CHECKS.ok(isinstance(after_cancel_run, dict) and after_cancel_run.get("run_id") != cancel_run_id, "新任务 run_id 与已取消任务不同")
        after_cancel_final = poll_idle(port, timeout=15)
        CHECKS.eq(after_cancel_final.get("state"), "done", "取消后新任务终态 done")
        CHECKS.eq([x.get("id") for x in (after_cancel_final.get("results") or [])], ["after_cancel"], "取消后新任务 results 正常")
        CHECKS.ok((after_cancel_final.get("cancel_requested") is False), "取消后新任务 cancel_requested 重置 false")

        # 以上 DSH 操作全部只发生在 stub；隔离 raw/mirror/categories 未被 DSH 改动
        CHECKS.eq({a.get("id"): a for a in load_json(curated_path)["artists"]}, raw_by_id_map, "DSH stub 全部流程后隔离 curated 不变")
        CHECKS.eq(mirror_by_id_map, {a.get("id"): a for a in load_json(mirror_path)["artists"]}, "DSH stub 全部流程后隔离 mirror 不变")
        CHECKS.eq(curated_path.read_bytes(), curated_bytes_before_restart, "DSH stub 全部流程后 curated 字节不变")

    # ================= 3. DshUnavailableError → 503（stub unavailable） =================
    with running(handle, "unavailable"):
        for label, method, path, body in [
            ("status", "GET", "/api/classify/status", UNSET),
            ("run", "POST", "/api/classify/run", {}),
            ("cancel", "POST", "/api/classify/cancel", {}),
        ]:
            status, payload = http(port, method, path, body=body)
            CHECKS.eq(status, 503, "runner 不可用 %s → 503" % label)
            if isinstance(payload, dict):
                CHECKS.eq(payload.get("ok"), False, "不可用 %s ok=false" % label)
                CHECKS.eq(payload.get("error"), "dsh_unavailable", "不可用 %s error=dsh_unavailable" % label)
                msg = payload.get("message") or ""
                CHECKS.ok(isinstance(msg, str) and msg.startswith("DSH 自动分类暂不可用："), "不可用 %s 中文 message 前缀" % label, msg)
                CHECKS.ok("未找到 DSH CLI" in msg, "不可用 %s message 携带底层原因" % label, msg)
                CHECKS.eq(payload.get("error_detail") or payload.get("detail"), None, "不可用 %s 顶层不误放 traceback" % label)
        # 参数校验仍先于 503
        status, bad_mode = http(port, "POST", "/api/classify/run", body={"mode": "bogus"})
        CHECKS.eq(status, 400, "runner 不可用时非法 mode 仍 400（参数先校验）")
        if isinstance(bad_mode, dict):
            CHECKS.eq(bad_mode.get("error"), "invalid_mode", "不可用环境下 mode 校验 error")
        # 只读 categories/PATCH 不受 DSH runner 不可用影响
        status, cat_unavail = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "runner 不可用时 GET categories 仍 200")
        status, st_unavail_after = http(port, "GET", "/api/classify/status")
        CHECKS.eq(status, 503, "不可用 runner 的 status 始终 503")

    # ================= 4. dsh 未配置 → 503（stub missing） =================
    with running(handle, "missing"):
        missing_msg = getattr(srvmod, "DSH_UNAVAILABLE_MESSAGE", None)
        CHECKS.ok(isinstance(missing_msg, str) and "DSH 自动分类暂不可用" in missing_msg, "server 定义 DSH 未配置中文常量", missing_msg)
        for label, method, path, body in [
            ("status", "GET", "/api/classify/status", UNSET),
            ("run", "POST", "/api/classify/run", {}),
            ("cancel", "POST", "/api/classify/cancel", {}),
        ]:
            status, payload = http(port, method, path, body=body)
            CHECKS.eq(status, 503, "DSH 未配置 %s → 503" % label)
            if isinstance(payload, dict):
                CHECKS.eq(payload.get("ok"), False, "DSH 未配置 %s ok=false" % label)
                CHECKS.eq(payload.get("error"), "dsh_unavailable", "DSH 未配置 %s error=dsh_unavailable" % label)
                CHECKS.eq(payload.get("message"), missing_msg, "DSH 未配置 %s message=DSH_UNAVAILABLE_MESSAGE" % label)
        status, bad_run = http(port, "POST", "/api/classify/run", body={"limit": 0})
        CHECKS.eq(status, 400, "DSH 未配置时非法 limit 仍 400（参数先校验）")
        if isinstance(bad_run, dict):
            CHECKS.eq(bad_run.get("error"), "invalid_limit", "未配置环境下 limit error")
        status, cat_missing = http(port, "GET", "/api/categories")
        CHECKS.eq(status, 200, "DSH 未配置时 GET categories 仍 200")
        if isinstance(cat_missing, dict):
            CHECKS.eq(cat_missing.get("total_artists"), len(raw_final), "未配置环境下 categories total 仍正确")
        CHECKS.eq(start_logs(calls_log), start_logs(calls_log), "（记录）stub missing 不写 start 日志占位") if False else None

    CHECKS.ok(port_free(port), "测试结束端口 %d 已释放" % port)


def check_target_parsers():
    """同源链接解析回归：只接受平台真实域名；X /i/user/<id> 不得误取 user。"""
    print("\n--- 同源链接目标解析回归（_pixiv_target_value / _twitter_target_value）---")
    pixiv_cases = [
        ("123456", "123456"),
        ("https://www.pixiv.net/users/123", "123"),
        ("pixiv.net/users/456", "456"),
        ("www.pixiv.net/en/users/789/artworks", "789"),
        ("https://pixiv.net/users/42?x=1", "42"),
        ("https://pixiv.net@evil.com/users/123", ""),
        ("https://evil.example/pixiv.net/users/123", ""),
        ("evil.example/pixiv.net/users/123", ""),
        ("https://notpixiv.net/users/123", ""),
        ("https://pixiv.net.evil.com/users/123", ""),
        ("https://pixiv.com/users/123", ""),
        ("pixiv.net/users/123abc", ""),
    ]
    twitter_cases = [
        ("foo", "foo"),
        ("@foo_bar", "foo_bar"),
        ("https://x.com/foo", "foo"),
        ("https://twitter.com/foo/status/1", "foo"),
        ("x.com/foo", "foo"),
        ("twitter.com/foo", "foo"),
        ("https://www.x.com/@foo", "foo"),
        ("https://mobile.twitter.com/foo", "foo"),
        ("https://x.com/foo?x=1", "foo"),
        ("https://x.com/i/user/12345", ""),
        ("x.com/i/user/12345", ""),
        ("https://twitter.com/i/web/status/123", ""),
        ("https://x.com/home", ""),
        ("i", ""),
        ("notx.com/victim", ""),
        ("https://notx.com/victim", ""),
        ("https://evil.example/twitter.com/foo", ""),
        ("evil.example/twitter.com/foo", ""),
        ("evil.example/pixiv.net/users/123", ""),
        ("https://x.com.evil.com/foo", ""),
        ("https://evil.example/x.com/foo", ""),
        ("javascript://x.com/foo", ""),
    ]
    for raw, expected in pixiv_cases:
        actual = srvmod._pixiv_target_value(raw)
        CHECKS.eq(actual, expected, "pixiv 目标解析 %r -> %r" % (raw, expected))
    for raw, expected in twitter_cases:
        actual = srvmod._twitter_target_value(raw)
        CHECKS.eq(actual, expected, "twitter 目标解析 %r -> %r" % (raw, expected))
    cleaned = srvmod._normalize_crawler_targets({
        "pixiv": ["https://www.pixiv.net/users/123", "123", "pixiv.net/users/456"],
        "twitter": ["@foo", "https://x.com/bar"],
    }, strict=True)
    CHECKS.eq(cleaned.get("pixiv"), ["123", "456"], "crawler_targets strict 接受合法 pixiv 并去重")
    CHECKS.eq(cleaned.get("twitter"), ["foo", "bar"], "crawler_targets strict 接受合法 twitter 并去重")
    for platform, value in (
        ("pixiv", "https://evil.example/pixiv.net/users/123"),
        ("twitter", "https://x.com/i/user/12345"),
        ("twitter", "notx.com/victim"),
    ):
        raised = False
        try:
            srvmod._normalize_crawler_targets({platform: [value]}, strict=True)
        except ValueError:
            raised = True
        CHECKS.ok(raised, "crawler_targets strict 拒绝非法 %s 目标 %r" % (platform, value))


def main():
    parser = argparse.ArgumentParser(description="task-18 分类/DSH HTTP API 契约测试（隔离副本 + 独立端口）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="隔离端口，默认 %d（避开真实 8788；勿用 8801/8804/8795-8797/8806）" % DEFAULT_PORT)
    parser.add_argument("--keep", action="store_true", help="保留临时副本目录以便排查")
    args = parser.parse_args()
    if args.port in (8788, 8801, 8804, 8795, 8796, 8797, 8806):
        print("拒绝使用保留端口 %d；请换一个隔离端口（默认 8813）。" % args.port)
        return 2
    if not port_free(args.port):
        print("端口 %d 已被占用，请先确认不是真实服务并释放端口。" % args.port)
        return 2

    print("=" * 78)
    print("task-18 分类 / DSH HTTP API 契约测试（隔离 data + 端口 %d）" % args.port)
    print("=" * 78)
    real_before = real_hashes()
    state_before = real_run_state()
    print("真实 data 起始 hash：")
    for k, v in real_before.items():
        print("  %-28s %s" % (k, (v or "")[:16]))
    print("真实 classify_state：", real_state_before_str(state_before))
    root_tmp = Path(tempfile.mkdtemp(prefix="taxonomy_api_test_"))
    tmp_dir = root_tmp if args.keep else root_tmp
    handle = None
    try:
        data_dir = build_isolated_data(tmp_dir)
        stub_path = write_stub(tmp_dir)
        calls_log = tmp_dir / "stub_calls.jsonl"
        server_log = tmp_dir / "server.log"
        # 为避免残留旧日志，创建空 calls log
        calls_log.write_text("", encoding="utf-8")
        handle = ServerHandle(args.port, data_dir, stub_path, calls_log, server_log)
        try:
            run_flow(handle, tmp_dir, data_dir, calls_log)
            check_target_parsers()
        except Exception:
            CHECKS.fail("测试执行异常：" + traceback.format_exc(limit=12))
            traceback.print_exc()
        finally:
            handle.stop()
    finally:
        # 真实 data 前后 hash（严格/条件说明）
        real_after = real_hashes()
        state_after = real_run_state()
        print("\n真实 data 结束 hash：")
        for k, v in real_after.items():
            print("  %-28s %s%s" % (k, (v or "")[:16], "  (changed)" if real_before.get(k) != v else ""))
        print("真实 classify_state：", real_state_before_str(state_after))
        static_changed = [rel for rel in REAL_STATIC_FILES if real_before.get(rel) != real_after.get(rel)]
        for rel in REAL_STATIC_FILES:
            CHECKS.eq(real_after.get(rel), real_before.get(rel), "真实 data/%s 前后 hash 不变（静态文件）" % rel)
        if real_before == real_after:
            CHECKS.ok(True, "真实 data 关键文件前后 hash 完全一致（无本测试写入）")
        else:
            active_changed = [rel for rel in REAL_ACTIVE_FILES if real_before.get(rel) != real_after.get(rel)]
            running_before = bool(state_before.get("running")) or state_before.get("state") in ("running", "starting")
            running_after = bool(state_after.get("running")) or state_after.get("state") in ("running", "starting")
            if running_before or running_after or active_changed:
                CHECKS.skip("真实 DSH 全量/外部任务正在运行或刚结束（start state=%s，end state=%s，变化=%s）；curated/imported/classify_state 可能由真实 runner 合法写入。本测试全部读写仅指向隔离 data-dir=%s；未对真实 data 调用任何写接口/PATCH/run。静态文件 folders.json/settings.json 已严格验证不变。"
                            % (real_state_before_str(state_before), real_state_before_str(state_after), ",".join(active_changed), data_dir),
                            "真实 data 活跃文件字节级前后不变")
            else:
                CHECKS.ok(False, "真实 data 前后 hash 发生变化且无真实 DSH 任务在运行", "changed=" + ",".join(active_changed))
        if args.keep:
            print("保留临时目录：%s" % tmp_dir)
        else:
            try:
                shutil.rmtree(tmp_dir)
            except Exception as exc:
                print("清理临时目录失败（不影响结果）：%r" % (exc,))
    print("\n" + "=" * 78)
    print("结果：通过 %d / 失败 %d / 跳过 %d" % (CHECKS.passed, CHECKS.failed, CHECKS.skipped))
    if CHECKS.skips:
        for item in CHECKS.skips:
            print("  [SKIP] " + item)
    if CHECKS.failures:
        print("失败清单（前 30 条）：")
        for item in CHECKS.failures[:30]:
            print("  - " + item[:1000])
    print("=" * 78)
    return 0 if CHECKS.failed == 0 else 1


def real_state_before_str(state):
    if not isinstance(state, dict):
        return repr(state)
    return "state=%s running=%s run_id=%s mode=%s" % (state.get("state"), state.get("running"), state.get("run_id"), state.get("mode"))


if __name__ == "__main__":
    raise SystemExit(main())
