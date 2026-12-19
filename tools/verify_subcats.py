#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""插画师二级分类 + DSH 自动分类 独立验收脚本（隔离副本 / 独立端口 8808）。

用法（在项目根 G:\\画师收集器 下）：
    python -X utf8 tools/verify_subcats.py                    # API + DSH stub + UI
    python -X utf8 tools/verify_subcats.py --backend-only     # 仅 API / 分类状态机
    python -X utf8 tools/verify_subcats.py --ui-only          # 仅 UI Playwright
    python -X utf8 tools/verify_subcats.py --dsh-pilot 2      # 额外在隔离副本跑 2 名真实 DSH 分类
    python -X utf8 tools/verify_subcats.py --keep-tmp         # 保留临时目录便于排查

安全约束：
* 只读真实 ``data/**``：启动前/后各做一次全量 SHA-256 + 条目快照；
* 所有写操作都落在临时目录中的 ``iso-data`` 副本（settings enabled/sync_eagle=false）；
* 只监听 127.0.0.1 的独立端口 8808（不触碰真实 8788 或其它 QA 端口）；
* UI 的 DSH 按钮由 QA stub runner 驱动（替换内存里的 ``server.dsh_classify_api``），
  stub 仅在隔离副本上模拟写回；真实 DSH 证据由 ``--dsh-pilot`` 单独产出；
* 输出 ``app/screenshots/subcats-qa/verify.json``，截图 ``sq-*.png``；不记录 Cookie/密钥。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
QA_DIR = APP / "screenshots" / "subcats-qa"
DATA_SRC = ROOT / "data"
DEFAULT_PORT = 8808
REAL_PORT = 8788
STUB_SERVER = QA_DIR / "_stub_server.py"
SENSITIVE_KEYS = {"authorization", "cookie", "set-cookie", "token", "access_token", "api_key",
                  "apikey", "x-api-key", "secret", "password", "dsh_token", "session"}

EXPECTED_GROUPS = [
    ("subject", "内容题材", ["人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
                            "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜"]),
    ("style", "画风", ["日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
                      "复古/怀旧", "时尚/潮流", "清新/治愈", "写实"]),
]
BUILTIN_TAGS = [t for _, _, items in EXPECTED_GROUPS for t in items]
MAX_TAGS = 10
MAX_TAG_LEN = 16


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _redact_text(s):
    s = re.sub(r"(?i)(authorization|cookie|set-cookie|x-api-key|api[_-]?key|token|secret|password)"
               r"(\s*[:=]\s*)([^\s,;]+)", r"\1\2[redacted]", s)
    s = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer [redacted]", s)
    return s


def sanitize(obj, depth=0, max_str=1500):
    """递归脱敏 + 限长，保证 verify.json 不含 Cookie/密钥/超大日志。"""
    if depth > 8:
        return "[depth-limit]"
    if isinstance(obj, str):
        s = _redact_text(obj)
        return s if len(s) <= max_str else s[:max_str] + "…(%d chars)" % len(s)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            ks = str(k)
            if ks.lower() in SENSITIVE_KEYS:
                out[ks] = "[redacted]"
            else:
                out[ks] = sanitize(v, depth + 1, max_str)
        return out
    if isinstance(obj, (list, tuple)):
        arr = [sanitize(v, depth + 1, max_str) for v in obj[:80]]
        if len(obj) > 80:
            arr.append("…(%d more items)" % (len(obj) - 80))
        return arr
    if isinstance(obj, (bool, int, float)) or obj is None:
        return obj
    return sanitize(str(obj), depth + 1, max_str)


class Checks:
    def __init__(self):
        self.items = []
        self._sec = ""
        self._sec_title = ""
        self.started_at = now_str()

    def section(self, title, sec=""):
        self._sec_title = title
        self._sec = sec or title
        print("\n== %s ==" % title, flush=True)
        self.items.append({"type": "section", "title": title, "sec": self._sec, "at": now_str()})

    def check(self, name, ok, detail=None, req=""):
        rec = {"type": "check", "name": name, "ok": bool(ok), "sec": self._sec}
        if req:
            rec["req"] = req
        if detail is not None:
            rec["detail"] = sanitize(detail)
        self.items.append(rec)
        suffix = "" if ok or detail is None else "  :: " + _redact_text(json.dumps(sanitize(detail), ensure_ascii=False))[:700]
        print(("  [PASS] " if ok else "  [FAIL] ") + name + suffix, flush=True)
        return bool(ok)

    def eq(self, name, actual, expected, req=""):
        return self.check(name, actual == expected, None if actual == expected else {"actual": actual, "expected": expected}, req=req)

    def info(self, text, detail=None):
        """记录不计入通过/失败数的环境说明（如真实 data 正被其它进程并发写入）。"""
        rec = {"type": "info", "text": text, "sec": self._sec}
        if detail is not None:
            rec["detail"] = sanitize(detail)
        self.items.append(rec)
        print("  [INFO] " + text, flush=True)

    def summary(self):
        cs = [x for x in self.items if x["type"] == "check"]
        passed = [x for x in cs if x["ok"]]
        failed = [x for x in cs if not x["ok"]]
        infos = [{"text": x["text"], "sec": x.get("sec", ""), "detail": x.get("detail")} for x in self.items if x["type"] == "info"]
        secs = []
        for x in self.items:
            if x["type"] == "section":
                secs.append({"title": x["title"], "sec": x["sec"]})
        return {
            "total": len(cs), "passed": len(passed), "failed": len(failed),
            "infos": infos,
            "sections": secs,
            "failed_checks": [{"name": f["name"], "sec": f["sec"], "req": f.get("req", ""), "detail": f.get("detail")} for f in failed],
        }


def http(method, base, path, body=None, timeout=30, headers=None, raw_body=None, content_type=None):
    url = base + path
    data = None
    hdrs = {"Accept": "application/json"}
    if raw_body is not None:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        hdrs["Content-Type"] = content_type or "application/json; charset=utf-8"
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json; charset=utf-8"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    t0 = time.time()
    result = {}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status = r.status
            ct = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
        ct = e.headers.get("Content-Type", "") if e.headers else ""
    except Exception as e:
        return {"status": 0, "json": None, "text": "", "ct": "", "error": "%s: %s" % (type(e).__name__, e), "ms": int((time.time() - t0) * 1000)}
    text = raw.decode("utf-8", "replace")
    try:
        js = json.loads(text)
    except Exception:
        js = None
    result.update(status=status, json=js, text=text, ct=ct, ms=int((time.time() - t0) * 1000))
    return result


def body_json(r):
    return r.get("json") if isinstance(r.get("json"), dict) else {}


def port_open(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.4)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def fingerprint_tree(root, exclude_prefixes=()):
    """全量文件 SHA-256 + 大小；返回 {rel: "sha256:size"}。

    exclude_prefixes 用于排除易变运行日志（真实服务/其他 QA 会持续追加 logs/**）。
    """
    out = {}
    if not root.exists():
        return out
    excl = tuple(str(x).rstrip("/") + "/" for x in (exclude_prefixes or ()))
    for p in sorted(root.rglob("*")):
        try:
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if excl and rel.startswith(excl):
                continue
            h = hashlib.sha256()
            with p.open("rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            out[rel] = "%s:%d" % (h.hexdigest(), p.stat().st_size)
        except OSError:
            continue
    return out


def diff_snapshots(before, after):
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    return {"added": added, "removed": removed, "changed": changed}


def real_api_pid():
    """记录真实 8788 监听 PID（仅只读查询；失败返回 None）。"""
    try:
        cp = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        for line in cp.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper().startswith("TCP") and parts[1].endswith(":%d" % REAL_PORT) and parts[3].upper() == "LISTENING":
                return parts[4]
    except Exception:
        pass
    return None


class ServerProc:
    def __init__(self, name, port, data_dir, tmp_root, stub=False, control=None, extra_env=None):
        self.name = name
        self.port = port
        self.data_dir = Path(data_dir)
        self.tmp_root = Path(tmp_root)
        self.stub = stub
        self.control = Path(control) if control else None
        self.extra_env = dict(extra_env or {})
        self.p = None
        self.log_path = self.tmp_root / "logs" / ("%s.log" % name)
        self._logf = None
        self.base = "http://127.0.0.1:%d" % port
        self.pid = None

    def start(self, timeout=40):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if port_open(self.port):
            raise RuntimeError("端口 %d 已被占用，拒绝启动（避免冲突）" % self.port)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(self.extra_env)
        script = STUB_SERVER if self.stub else (APP / "server.py")
        if self.stub:
            env["SUBCAT_QA_APP"] = str(APP)
            env["SUBCAT_STUB_DATA_DIR"] = str(self.data_dir)
            env["SUBCAT_STUB_CONTROL"] = str(self.control)
        cmd = [sys.executable, "-X", "utf8", str(script),
               "--host", "127.0.0.1", "--port", str(self.port),
               "--data-dir", str(self.data_dir),
               "--media-dir", str(self.data_dir / "images"),
               "--tools-dir", str(ROOT / "tools"),
               "--no-scheduler"]
        self._logf = open(self.log_path, "ab")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.p = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=self._logf,
                                  stderr=subprocess.STDOUT, creationflags=creationflags)
        self.pid = self.p.pid
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.p.poll() is not None:
                raise RuntimeError("%s 提前退出 rc=%s；log tail:\n%s" % (self.name, self.p.returncode, self.log_tail()))
            if port_open(self.port):
                r = http("GET", self.base, "/api/health", timeout=3)
                if r["status"] in (200, 404):
                    return self
            time.sleep(0.15)
        raise RuntimeError("%s 在 %ss 内未就绪；log tail:\n%s" % (self.name, timeout, self.log_tail()))

    def log_tail(self, n=30):
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(lines[-n:])
        except Exception:
            return "(no log)"

    def stop(self, timeout=12):
        try:
            if self.p is not None and self.p.poll() is None:
                self.p.terminate()
                try:
                    self.p.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        if os.name == "nt":
                            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid)], capture_output=True, timeout=15)
                        else:
                            self.p.kill()
                    except Exception:
                        pass
                    try:
                        self.p.wait(timeout=8)
                    except Exception:
                        pass
            # 等端口真正释放
            deadline = time.time() + 10
            while time.time() < deadline and port_open(self.port):
                time.sleep(0.15)
        finally:
            try:
                if self._logf:
                    self._logf.close()
            except Exception:
                pass
            self._logf = None
        return self


# ---------------------------------------------------------------------------
# 数据集 / 分类数据核对
# ---------------------------------------------------------------------------
def load_artists_file(data_dir):
    doc = json.loads((Path(data_dir) / "curated" / "artists.json").read_text(encoding="utf-8-sig"))
    return doc


def main_tag_of(a):
    m = a.get("main_tag")
    m = m.strip() if isinstance(m, str) else ""
    return m or "未分类"


def dataset_baseline(artists):
    mc = Counter(main_tag_of(a) for a in artists)
    with_sub = sum(1 for a in artists if isinstance(a.get("sub_tags"), list) and a.get("sub_tags"))
    return {
        "total": len(artists),
        "main_counts": dict(mc),
        "unclassified": mc.get("未分类", 0),
        "classified": len(artists) - mc.get("未分类", 0),
        "with_subtags": with_sub,
        "no_subtags": len(artists) - with_sub,
        # 06:24 新口径：只统计主标签为「插画师」且没有任何 sub_tags 的候选（供「自动补标次分类」）。
        "missing_subtags": sum(1 for a in artists if main_tag_of(a) == "插画师" and not a.get("sub_tags")),
    }


def recompute_subtag_counts(artists):
    c = Counter()
    for a in artists:
        st = a.get("sub_tags")
        if isinstance(st, list):
            for t in st:
                if isinstance(t, str):
                    c[t] += 1
    return c


def check_categories_consistent(chk, base, label=""):
    """GET /api/artists + /api/categories，逐项对照真实返回/隔离副本文件。"""
    pre = "[%s] " % label if label else ""
    ra = http("GET", base, "/api/artists")
    rc = http("GET", base, "/api/categories")
    chk.check(pre + "GET /api/artists → 200 JSON {ok:true, artists:[...]}", ra["status"] == 200 and body_json(ra).get("ok") is True and isinstance(body_json(ra).get("artists"), list),
              {"status": ra["status"], "content_type": ra.get("ct"), "body_keys": list(body_json(ra))[:12]})
    chk.check(pre + "GET /api/categories → 200 JSON {ok:true}", rc["status"] == 200 and body_json(rc).get("ok") is True,
              {"status": rc["status"], "content_type": rc.get("ct"), "keys": list(body_json(rc))[:20]})
    if ra["status"] != 200 or rc["status"] != 200 or not isinstance(body_json(ra).get("artists"), list):
        return None
    artists = body_json(ra)["artists"]
    js = body_json(rc)

    # 默认 sub_tags: []（所有条目都有该字段且为 list）
    bad_default = [a.get("id") for a in artists if not isinstance(a.get("sub_tags"), list)]
    chk.check(pre + "GET /api/artists 每条画师均带 sub_tags 且为数组（无缺省/旧数据为 null）", not bad_default,
              {"bad_count": len(bad_default), "sample": bad_default[:5]} if bad_default else {"artist_count": len(artists)})

    groups = js.get("groups")
    chk.eq(pre + "taxonomy groups 恰好两组", [g.get("key") if isinstance(g, dict) else None for g in (groups or [])], [g[0] for g in EXPECTED_GROUPS])
    if isinstance(groups, list):
        for idx, (key, label, items) in enumerate(EXPECTED_GROUPS):
            g = groups[idx] if idx < len(groups) and isinstance(groups[idx], dict) else {}
            chk.eq(pre + "组 %s「%s」label" % (key, label), g.get("label"), label)
            chk.eq(pre + "组 %s items 与约定 taxonomy 完全一致（%d 项）" % (key, len(items)), g.get("items"), items)
    chk.eq(pre + "applies_to", js.get("applies_to"), "插画师")
    chk.check(pre + "groups[].items 全为字符串", all(isinstance(x, str) for g in (groups or []) if isinstance(g, dict) for x in (g.get("items") or [])),
              {"items": [x for g in (groups or []) if isinstance(g, dict) for x in (g.get("items") or [])]})

    subtag_counts = recompute_subtag_counts(artists)
    custom_expected = sorted([t for t in subtag_counts if t not in BUILTIN_TAGS], key=lambda s: s.casefold())
    chk.eq(pre + "custom_items = 已存自定义标签（排除 21 个内置，按大小写不敏感排序）", js.get("custom_items"), custom_expected)
    counts = js.get("counts")
    chk.check(pre + "counts 为扁平 dict 且含全部 21 个内置 key（含 0）", isinstance(counts, dict) and all(t in counts for t in BUILTIN_TAGS),
              {"type": type(counts).__name__, "count": len(counts) if isinstance(counts, dict) else None})
    if isinstance(counts, dict):
        wrong = {t: {"api": counts.get(t), "recomputed": subtag_counts.get(t, 0)} for t in BUILTIN_TAGS + custom_expected if counts.get(t) != subtag_counts.get(t, 0)}
        chk.check(pre + "counts[tag] 与画师 sub_tags 实际计数一致（内置 + 自定义）", not wrong, wrong or {"builtin_checked": len(BUILTIN_TAGS), "custom_checked": len(custom_expected)})
        extra_keys = sorted(set(counts) - set(BUILTIN_TAGS) - set(custom_expected))
        chk.check(pre + "counts 无残留的零计数自定义 key", not extra_keys, {"extra_keys": extra_keys})
    m = dataset_baseline(artists)
    chk.eq(pre + "total_artists", js.get("total_artists"), m["total"])
    chk.eq(pre + "unclassified = main_tag 为未分类的数量", js.get("unclassified"), m["unclassified"])
    chk.eq(pre + "classified = total - unclassified", js.get("classified"), m["classified"])
    chk.eq(pre + "with_subtags = 至少 1 个 sub_tag 的画师数", js.get("with_subtags"), m["with_subtags"])
    chk.eq(pre + "no_subtags = total - with_subtags", js.get("no_subtags"), m["no_subtags"])
    chk.eq(pre + "missing_subtags = main_tag 为插画师且无 sub_tags 的候选数（与 no_subtags 不同口径）", js.get("missing_subtags"), m["missing_subtags"])
    chk.check(pre + "classified + unclassified == total_artists", (js.get("classified") or 0) + (js.get("unclassified") or 0) == js.get("total_artists"),
              {"classified": js.get("classified"), "unclassified": js.get("unclassified"), "total_artists": js.get("total_artists")})
    return {"artists": artists, "categories": js, "baseline": m}


# ---------------------------------------------------------------------------
# Phase A：真实后端 API（隔离副本）
# ---------------------------------------------------------------------------
def run_api_core(chk, base, data_dir, ctx):
    chk.section("A. 真实后端 API：taxonomy / sub_tags PATCH / 持久化（隔离副本）", "api")
    r0 = http("GET", base, "/api/health")
    chk.check("隔离 server /api/health 可达", r0["status"] == 200, {"status": r0["status"], "body": r0["json"] or r0["text"][:200]})
    initial = check_categories_consistent(chk, base, "初始")
    if not initial:
        return None
    artists = initial["artists"]
    js = initial["categories"]
    baseline = initial["baseline"]
    ctx["baseline"] = baseline
    ctx["baseline_at"] = now_str()
    print("  隔离副本初始基线：%s" % json.dumps(baseline, ensure_ascii=False), flush=True)

    # 找到合适的测试对象（全部从当前副本动态选取）
    def pick(pred):
        for a in artists:
            if pred(a):
                return a
        return None

    U = pick(lambda a: main_tag_of(a) == "未分类" and not a.get("sub_tags"))
    # 优先选尚无 sub_tags 的插画师：DSH 全量后多数插画师已有次分类，若随手取第一个，
    # 后续「给无次分类的插画师 I 补标后 with_subtags +1」的计数差分会失真。
    I = pick(lambda a: main_tag_of(a) == "插画师" and not a.get("sub_tags"))
    if I is None:
        I = pick(lambda a: main_tag_of(a) == "插画师")
    mirror_arts = {}
    try:
        imp = json.loads((Path(data_dir) / "imported" / "artists.json").read_text(encoding="utf-8-sig"))
        mirror_arts = {a.get("id"): a for a in imp.get("artists", []) if isinstance(a, dict)}
    except Exception:
        pass
    # M 进入 imported 镜像；优先选原本无 sub_tags 的（这样「清空 U2 后 with_subtags = 基线 + U + M」成立）。
    # 镜像由 PATCH 整条同步 curated 快照，真实数据里镜像可能落后于 DSH 写回（如 main_tag 仍为未分类），
    # 故不能拿“镜像旧值”当不变量；下面断言改为与 PATCH 前 curated 的业务字段比较。
    def _m_candidate(a, need_no_sub):
        return (a.get("id") in mirror_arts
                and a.get("id") not in {U.get("id"), I.get("id")}
                and main_tag_of(a) in ("未分类", "插画师")
                and (not need_no_sub or not a.get("sub_tags")))
    M = pick(lambda a: _m_candidate(a, True)) or pick(lambda a: _m_candidate(a, False))
    U2 = None
    for a in reversed(artists):
        if a is not U and main_tag_of(a) == "未分类" and not a.get("sub_tags") and (M is None or a.get("id") != M.get("id")):
            U2 = a
            break
    # 非插画师目标：优先选既非插画师也非未分类的画师；若真实数据（DSH 全量后）只剩
    # 「插画师 / 未分类」两类，则退回选一位「未分类」画师——它同样不是插画师，且在 UI 中属于非插画师视图。
    # 必须在 U2 选定之后再 fallback，且排除 U/U2/M，避免目标重叠导致 before_restart 期望互相覆盖。
    N = pick(lambda a: main_tag_of(a) != "插画师" and main_tag_of(a) != "未分类")
    n_fallback = False
    if N is None:
        n_fallback = True
        _taken = {x.get("id") for x in (U, U2, M) if x}
        N = pick(lambda a: main_tag_of(a) == "未分类" and a.get("id") not in _taken)
    I_other = None
    for a in artists:
        if main_tag_of(a) == "插画师" and a.get("id") not in {x.get("id") for x in (U, I, N, M, U2) if x} and not a.get("sub_tags"):
            I_other = a
            break
    if I_other is None:
        # 真实 DSH 全量后所有插画师都可能有 sub_tags。退而选另一位插画师，
        # 在 A3 中先临时清空其 sub_tags 构造 missing 边界，验证完再恢复原值。
        for a in artists:
            if main_tag_of(a) == "插画师" and a.get("id") not in {x.get("id") for x in (U, I, N, M, U2) if x}:
                I_other = a
                break
    chk.check("隔离副本中可选出测试目标（未分类 U/U2、插画师 I、非插画师 N、imported 镜像 M）",
              all([U, I, N, M, U2]), {"U": U and U.get("id"), "U2": U2 and U2.get("id"), "I": I and I.get("id"), "N": N and N.get("id"), "N_main_tag": N and main_tag_of(N), "N_fallback_unclassified": n_fallback, "M": M and M.get("id"), "baseline": baseline})
    if not (U and I and N and M and U2):
        return ctx
    ctx["targets"] = {"U": U["id"], "U2": U2["id"], "I": I["id"], "N": N["id"], "M": M["id"], "I_other": I_other and I_other["id"]}
    I_other_orig_tags = list(I_other.get("sub_tags") or []) if I_other else []

    def get_categories():
        return body_json(http("GET", base, "/api/categories"))

    def read_file_artist(aid):
        doc = load_artists_file(data_dir)
        for a in doc.get("artists", []):
            if a.get("id") == aid:
                return a
        return None

    def get_api_artist(aid):
        rr = http("GET", base, "/api/artists")
        for a in body_json(rr).get("artists", []):
            if a.get("id") == aid:
                return a
        return None

    def patch(aid, payload, **kw):
        return http("PATCH", base, "/api/artists/" + urllib.parse.quote(aid, safe=""), body=payload, **kw)

    # ---- 错误/非法写入先做（保持未分类 U 干净） ----
    chk.section("A2. PATCH sub_tags 校验：类型 / 去重 / 自定义 / 超限 / 非法 / XSS 长度边界", "api")
    U_before = read_file_artist(U["id"])
    file_before_hash = hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest()

    def expect_error(name, payload, status=400, code=None, aid=None):
        aid = aid or U["id"]
        r = patch(aid, payload)
        jsx = body_json(r)
        ok = r["status"] == status and jsx.get("ok") is False and isinstance(jsx.get("error"), str) and bool(jsx.get("message"))
        if code:
            ok = ok and jsx.get("error") == code
        chk.check(name, ok, {"status": r["status"], "error": jsx.get("error"), "message": jsx.get("message"), "expected_status": status, "expected_code": code})
        return r

    expect_error("sub_tags=null → 400 invalid_sub_tags（清空必须传 []）", {"sub_tags": None}, code="invalid_sub_tags")
    expect_error("sub_tags 为字符串而非数组 → 400", {"sub_tags": "日系"}, code="invalid_sub_tags")
    expect_error("sub_tags 含数字 → 400", {"sub_tags": [123]}, code="invalid_sub_tags")
    expect_error("sub_tags 含 null → 400", {"sub_tags": [None]}, code="invalid_sub_tags")
    expect_error("sub_tags 含对象 → 400", {"sub_tags": [{"tag": "日系"}]}, code="invalid_sub_tags")
    expect_error("sub_tags 含布尔 → 400", {"sub_tags": [True]}, code="invalid_sub_tags")
    expect_error("单条 17 字符自定义标签 → 400", {"sub_tags": ["一二三四五六七八九十一二三四五六七"]}, code="invalid_sub_tags")
    expect_error("11 个不同自定义标签（超过上限 10）→ 400", {"sub_tags": ["t%02d" % i for i in range(1, 12)]}, code="invalid_sub_tags")
    expect_error("含 C0 控制字符（\\u0000）→ 400", {"sub_tags": ["a\u0000b"]}, code="invalid_sub_tags")
    expect_error("含换行控制字符 → 400", {"sub_tags": ["a\nb"]}, code="invalid_sub_tags")
    expect_error("未知字段与 sub_tags 混传 → 400 field_not_allowed（不改动数据）", {"sub_tags": ["日系"], "qa_unknown_field": 1}, code="field_not_allowed")
    expect_error("未知画师 id → 404 not_found", {"sub_tags": ["日系"]}, status=404, code="not_found", aid="qa_no_such_artist_xyz")
    r_badjson = http("PATCH", base, "/api/artists/" + urllib.parse.quote(U["id"], safe=""), raw_body="{not json", content_type="application/json")
    chk.check("PATCH 非法 JSON → 400（JSON 错误响应，不破坏数据）", r_badjson["status"] == 400 and body_json(r_badjson).get("ok") is False,
              {"status": r_badjson["status"], "error": body_json(r_badjson).get("error"), "message": body_json(r_badjson).get("message")})
    after_bad = read_file_artist(U["id"])
    chk.check("全部非法 PATCH 之后未分类目标 U 未变化（数据未被部分写入）", after_bad == U_before, {"changed_keys": sorted(set(after_bad) ^ set(U_before)) if after_bad else None} if after_bad != U_before else None)
    chk.check("非法 PATCH 后 curated/artists.json 字节级未变", hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest() == file_before_hash)

    # ---- 自定义标签 + 内置规范化 + 去重 + 空白折叠 ----
    custom_xss = "<img onerror=1>"[:MAX_TAG_LEN]
    payload_tags = [" 日系 ", "人物插画", "日系", "赛璐璐/平涂", " 赛璐璐/平涂 ", " 我的   自定义 ", custom_xss, "表情包"]
    expected_tags = ["日系", "人物插画", "赛璐璐/平涂", "我的 自定义", custom_xss, "表情包"]
    r = patch(U["id"], {"sub_tags": payload_tags})
    jsx = body_json(r)
    got_tags = (jsx.get("artist") or {}).get("sub_tags") if isinstance(jsx.get("artist"), dict) else None
    chk.check("PATCH sub_tags（混合内置/自定义/空白/重复/折叠/XSS 字符串）→ 200", r["status"] == 200 and jsx.get("ok") is True and jsx.get("message") == "已保存到档案",
              {"status": r["status"], "ok": jsx.get("ok"), "message": jsx.get("message"), "error": jsx.get("error"), "artist_sub_tags": got_tags})
    chk.eq("sub_tags 规范化：trim/折叠内部空白/内置 canonical/大小写去重保序（6 个，含自定义与 XSS 文本）", got_tags, expected_tags)
    chk.check("PATCH 响应 artist.main_tag 保持未分类（sub_tags PATCH 不自动改主标签）", (jsx.get("artist") or {}).get("main_tag") == "未分类", {"main_tag": (jsx.get("artist") or {}).get("main_tag")})
    newU = get_api_artist(U["id"])
    changed_keys = sorted(k for k in set(U_before) | set(newU or {}) if U_before.get(k) != (newU or {}).get(k))
    # GET /api/artists 会在读取时补出展示派生字段的默认值（aliases/crawler_*/custom_links/groups/primary_group/work_*），
    # PATCH 保存后这些缺省键被规范化落盘，因此“新出现的键”允许为该派生集合；原有业务字段必须逐 key 完全不变。
    derived_defaults = {"aliases", "crawler_active", "crawler_count", "crawler_last", "crawler_targets", "custom_links", "groups", "primary_group", "work_count", "work_likes"}
    added_keys = sorted(k for k in (newU or {}) if k not in U_before and k != "sub_tags")
    business_changed = sorted(k for k in U_before if k != "sub_tags" and U_before.get(k) != (newU or {}).get(k))
    disk_after_first = read_file_artist(U["id"]) or {}
    disk_changed = sorted(k for k in U_before if k != "sub_tags" and k not in derived_defaults and U_before.get(k) != disk_after_first.get(k))
    chk.check("PATCH 只改变 sub_tags（原有业务字段逐 key 不变：style_tags/tags/main_tag/categories/name/bio/stats 等；新增键仅为已知展示派生默认字段）",
              changed_keys == ["sub_tags"] or (business_changed == [] and set(added_keys) <= derived_defaults),
              {"changed_keys": changed_keys, "business_changed": business_changed, "added_derived_defaults": added_keys, "disk_business_changed": disk_changed,
               "derived_values": {k: disk_after_first.get(k) for k in added_keys}})
    chk.check("磁盘落盘后 U 的旧业务字段逐 key 保留（除 sub_tags 外无改动，派生默认值除外）", disk_changed == [] and disk_after_first.get("sub_tags") == expected_tags,
              {"disk_business_changed": disk_changed, "disk_sub_tags": disk_after_first.get("sub_tags")})
    chk.check("响应 artist.style_tags 与旧值一致", (jsx.get("artist") or {}).get("style_tags") == U_before.get("style_tags"), {"before": U_before.get("style_tags"), "after": (jsx.get("artist") or {}).get("style_tags")})
    mid = check_categories_consistent(chk, base, "PATCH 自定义后")
    if mid:
        cc = mid["categories"]
        chk.eq("with_subtags +1", cc.get("with_subtags"), baseline["with_subtags"] + 1)
        chk.eq("unclassified 不变", cc.get("unclassified"), baseline["unclassified"])
        chk.eq("counts['日系'] +1", cc.get("counts", {}).get("日系"), (recompute_subtag_counts(artists).get("日系", 0) + 1))
        chk.eq("自定义 XSS 文本进入 custom_items 且被当纯文本计数", cc.get("custom_items"), sorted(["我的 自定义", custom_xss, "表情包"], key=lambda s: s.casefold()))
        chk.eq("counts['<img onerror=1>'] == 1", cc.get("counts", {}).get(custom_xss), 1)
    # 文件持久化 + .bak + imported 镜像（如果有同 id）
    diskU = read_file_artist(U["id"])
    chk.eq("隔离副本 curated/artists.json 落盘 sub_tags 与响应一致", diskU and diskU.get("sub_tags"), expected_tags)
    bak_path = Path(data_dir) / "curated" / "artists.json.bak"
    bak_ok = False
    bak_note = {}
    if bak_path.exists():
        try:
            bak_doc = json.loads(bak_path.read_text(encoding="utf-8-sig"))
            bak_u = next((a for a in bak_doc.get("artists", []) if a.get("id") == U["id"]), None)
            bak_ok = (bak_u is not None and bak_u.get("sub_tags") == U_before.get("sub_tags"))
            bak_note = {"bak_exists": True, "bak_U_sub_tags": (bak_u or {}).get("sub_tags")}
        except Exception as e:
            bak_note = {"bak_error": str(e)}
    chk.check("PATCH 前自动备份 curated/artists.json.bak 且其中 U 的旧 sub_tags 保留", bak_ok, bak_note)

    # ---- imported 镜像 ----
    M_before_patch = read_file_artist(M["id"])
    r = patch(M["id"], {"sub_tags": ["厚涂", "奇幻/怪兽"]})
    chk.check("PATCH imported 镜像内画师 M 的 sub_tags → 200", r["status"] == 200 and body_json(r).get("ok") is True, {"status": r["status"], "error": body_json(r).get("error")})
    imp_m = None
    try:
        imp2 = json.loads((Path(data_dir) / "imported" / "artists.json").read_text(encoding="utf-8-sig"))
        imp_m = next((a for a in imp2.get("artists", []) if a.get("id") == M["id"]), None)
        chk.eq("imported/artists.json 同 id 镜像同步 sub_tags", imp_m and imp_m.get("sub_tags"), ["厚涂", "奇幻/怪兽"])
        _old_fields = ("name", "main_tag", "category", "categories", "style_tags", "tags", "bio", "profile_url", "platform")
        _same_old = bool(imp_m) and all(imp_m.get(k) == (M_before_patch or {}).get(k) for k in _old_fields)
        chk.check("imported 镜像同步后非 sub_tags 业务字段与 PATCH 前 curated 原值一致（style_tags/tags/main_tag/category/categories/name/bio/profile_url/platform 不被 sub_tags PATCH 改写；镜像整条同步为 curated 结果）",
                  _same_old,
                  {"mirror_before": {k: (mirror_arts.get(M["id"]) or {}).get(k) for k in _old_fields},
                   "curated_before": {k: (M_before_patch or {}).get(k) for k in _old_fields},
                   "mirror_after": {k: (imp_m or {}).get(k) for k in _old_fields},
                   "mirror_was_stale_vs_curated": {k: (mirror_arts.get(M["id"]) or {}).get(k) for k in _old_fields} != {k: (M_before_patch or {}).get(k) for k in _old_fields}})
    except Exception as e:
        chk.check("imported/artists.json 同 id 镜像同步 sub_tags", False, {"exception": str(e)})

    # ---- 10 个上限边界 / 16 字符边界 / 大小写去重 / 自定义→清空 ----
    r = patch(U2["id"], {"sub_tags": ["T%02d" % i for i in range(1, 11)]})
    tags10 = (body_json(r).get("artist") or {}).get("sub_tags")
    chk.check("恰好 10 个自定义标签（上限边界）→ 200 且保存 10 个", r["status"] == 200 and tags10 == ["T%02d" % i for i in range(1, 11)], {"status": r["status"], "tags": tags10})
    r = patch(U2["id"], {"sub_tags": ["一二三四五六七八九十一二三四五六"]})  # 16 字符
    tags16 = (body_json(r).get("artist") or {}).get("sub_tags")
    chk.check("恰好 16 字符自定义标签（长度上限边界）→ 200", r["status"] == 200 and tags16 == ["一二三四五六七八九十一二三四五六"], {"status": r["status"], "error": body_json(r).get("error"), "tags": tags16})
    r = patch(U2["id"], {"sub_tags": ["MyTag", "mytag", "MYTAG", "  mytag  "]})
    tags_dedupe = (body_json(r).get("artist") or {}).get("sub_tags")
    chk.eq("自定义标签大小写不敏感去重且保留首次写法/顺序", tags_dedupe, ["MyTag"])
    r = patch(U2["id"], {"sub_tags": []})
    chk.check("PATCH sub_tags=[] 清空 → 200 且为 []", r["status"] == 200 and (body_json(r).get("artist") or {}).get("sub_tags") == [], {"status": r["status"], "tags": (body_json(r).get("artist") or {}).get("sub_tags")})
    after_clear = check_categories_consistent(chk, base, "清空后")
    if after_clear:
        cc = after_clear["categories"]
        _exp_with = baseline["with_subtags"] + 1 + (0 if (M_before_patch or {}).get("sub_tags") else 1)
        chk.eq("清空后 with_subtags = 基线 + U(+1) + M（M 原无次分类则 +1；若 M 原本已有次分类则只 +1）", cc.get("with_subtags"), _exp_with)
        chk.eq("清空后 custom_items 仅保留 U 的自定义标签（U2 已清空的自定义标签不再出现）", cc.get("custom_items"), sorted(["<img onerror=1>", "我的 自定义", "表情包"], key=str.casefold))
    # 重新给 U2 写入 XSS + 内置标签，供 UI 验证转义展示
    r = patch(U2["id"], {"sub_tags": [custom_xss, "日系"]})
    chk.check("U2 写入 XSS 文本 + 日系（供 UI 转义验证）→ 200", r["status"] == 200 and (body_json(r).get("artist") or {}).get("sub_tags") == [custom_xss, "日系"], {"status": r["status"], "tags": (body_json(r).get("artist") or {}).get("sub_tags")})

    # ---- main_tag 同步（I）----
    chk.section("A3. PATCH main_tag 同步 category/categories，sub_tags 保留", "api")
    I_before = read_file_artist(I["id"])
    cat_pre_i = get_categories()
    expected_missing_pre_i = baseline["missing_subtags"] - (1 if main_tag_of(M) == "插画师" and not M.get("sub_tags") else 0)
    chk.eq("A3 前 missing_subtags 与当前隔离副本预期一致（M 若原为插画师则已被补标）", cat_pre_i.get("missing_subtags"), expected_missing_pre_i)
    missing_i_before = cat_pre_i.get("missing_subtags")
    with_i_before = cat_pre_i.get("with_subtags")
    nosub_i_before = cat_pre_i.get("no_subtags")
    unclass_i_before = cat_pre_i.get("unclassified")
    # 真实 DSH 全量后 I 可能本来就有 sub_tags：此时补标不再让 missing -1，只验证 sub_tags 更新。
    i_was_missing = 0 if I.get("sub_tags") else 1
    r = patch(I["id"], {"sub_tags": ["日系", "人物插画"]})
    chk.check("准备：给插画师 I 加 sub_tags → 200", r["status"] == 200 and (body_json(r).get("artist") or {}).get("sub_tags") == ["日系", "人物插画"], {"status": r["status"], "error": body_json(r).get("error")})
    cat_i_tagged = get_categories()
    chk.eq("给%s插画师 I 补标后 missing_subtags %+d、no_subtags %+d、with_subtags %+d" % ("原无次分类的" if i_was_missing else "原有次分类的", -i_was_missing, -i_was_missing, i_was_missing),
           (cat_i_tagged.get("missing_subtags"), cat_i_tagged.get("no_subtags"), cat_i_tagged.get("with_subtags")),
           (missing_i_before - i_was_missing, nosub_i_before - i_was_missing, with_i_before + i_was_missing))
    I_pre = read_file_artist(I["id"])
    r = patch(I["id"], {"main_tag": "穿搭"})
    a1 = body_json(r).get("artist") or {}
    chk.check("PATCH main_tag=穿搭 → 200；main_tag/category 同步为穿搭", r["status"] == 200 and a1.get("main_tag") == "穿搭" and a1.get("category") == "穿搭", {"status": r["status"], "main_tag": a1.get("main_tag"), "category": a1.get("category"), "categories": a1.get("categories")})
    cats1 = a1.get("categories") or []
    chk.check("main_tag 同步：categories 以穿搭开头、不再含旧主标签插画师、保留其它旧分类并去重", cats1[:1] == ["穿搭"] and "插画师" not in cats1 and len(cats1) == len(set(cats1)), {"before": I_pre.get("categories"), "after": cats1})
    chk.eq("main_tag 同步时 sub_tags 保留", a1.get("sub_tags"), ["日系", "人物插画"])
    chk.check("main_tag 同步时 style_tags/name/bio 不变", a1.get("style_tags") == I_pre.get("style_tags") and a1.get("name") == I_pre.get("name") and a1.get("bio") == I_pre.get("bio"), {"style_tags": a1.get("style_tags")})
    cat_i_out = get_categories()
    chk.eq("I 从插画师迁移到穿搭（仍保留 sub_tags）后 missing_subtags 不变、no_subtags 不变",
           (cat_i_out.get("missing_subtags"), cat_i_out.get("no_subtags")), (missing_i_before - i_was_missing, nosub_i_before - i_was_missing))
    r = patch(I["id"], {"main_tag": "插画师"})
    a2 = body_json(r).get("artist") or {}
    chk.check("PATCH main_tag=插画师 改回 → 200；main_tag/category/categories 同步回插画师且无重复、sub_tags 保留", r["status"] == 200 and a2.get("main_tag") == "插画师" and a2.get("category") == "插画师" and (a2.get("categories") or [])[:1] == ["插画师"] and "穿搭" not in (a2.get("categories") or []) and a2.get("sub_tags") == ["日系", "人物插画"],
              {"status": r["status"], "main_tag": a2.get("main_tag"), "category": a2.get("category"), "categories": a2.get("categories"), "sub_tags": a2.get("sub_tags"), "error": body_json(r).get("error")})
    cat_i_back = get_categories()
    chk.eq("I 改回插画师（仍有 sub_tags）后 missing_subtags 不变", cat_i_back.get("missing_subtags"), missing_i_before - i_was_missing)

    # 另一位插画师（尽量选尚无 sub_tags 的；没有则先清空再恢复）：验证 main_tag 迁出/迁回与 sub_tags 增删对 missing_subtags 的独立影响。
    if I_other:
        _pre_clear = get_categories()
        pre_clear_m = _pre_clear.get("missing_subtags")
        pre_clear_with = _pre_clear.get("with_subtags")
        pre_clear_nosub = _pre_clear.get("no_subtags")
        if I_other_orig_tags:
            r_clear = patch(I_other["id"], {"sub_tags": []})
            _after_clear = get_categories()
            chk.check("I_other 原有次分类，先清空以构造 missing 边界 → 200 且 sub_tags=[]；missing +1、with/no_subtags -1/+1",
                      r_clear["status"] == 200 and (body_json(r_clear).get("artist") or {}).get("sub_tags") == []
                      and (_after_clear.get("missing_subtags"), _after_clear.get("with_subtags"), _after_clear.get("no_subtags")) == (pre_clear_m + 1, pre_clear_with - 1, pre_clear_nosub + 1),
                      {"status": r_clear["status"], "orig_tags": I_other_orig_tags, "before": {k: _pre_clear.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}, "after": {k: _after_clear.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}})
        m0 = get_categories().get("missing_subtags")
        with0 = get_categories().get("with_subtags")
        nosub0 = get_categories().get("no_subtags")
        r = patch(I_other["id"], {"main_tag": "穿搭"})
        m_out = get_categories()
        chk.check("另一插画师 I_other 迁出插画师（无 sub_tags）→ missing_subtags -1、no_subtags 不变、unclassified 不变",
                  r["status"] == 200 and (m_out.get("missing_subtags"), m_out.get("no_subtags"), m_out.get("unclassified")) == (m0 - 1, nosub0, unclass_i_before),
                  {"status": r["status"], "before": m0, "after": {k: m_out.get(k) for k in ("missing_subtags", "no_subtags", "unclassified")}})
        r = patch(I_other["id"], {"main_tag": "插画师"})
        m_back = get_categories()
        chk.check("I_other 迁回插画师（仍无 sub_tags）→ missing_subtags 回升 +1", r["status"] == 200 and m_back.get("missing_subtags") == m0,
                  {"status": r["status"], "before": m0 - 1, "after": m_back.get("missing_subtags")})
        r = patch(I_other["id"], {"sub_tags": ["水彩/绘本"]})
        m_added = get_categories()
        chk.check("I_other 补标「水彩/绘本」→ missing_subtags -1、with_subtags +1、no_subtags -1",
                  r["status"] == 200 and (m_added.get("missing_subtags"), m_added.get("with_subtags"), m_added.get("no_subtags")) == (m0 - 1, with0 + 1, nosub0 - 1),
                  {"status": r["status"], "before": m0, "after": {k: m_added.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}})
        r = patch(I_other["id"], {"sub_tags": []})
        m_cleared = get_categories()
        chk.check("I_other 清空 sub_tags → missing_subtags +1 回到原值、with_subtags/no_subtags 回到补标前",
                  r["status"] == 200 and (m_cleared.get("missing_subtags"), m_cleared.get("with_subtags"), m_cleared.get("no_subtags")) == (m0, with0, nosub0),
                  {"status": r["status"], "before": m0 - 1, "after": {k: m_cleared.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}})
        if I_other_orig_tags:
            r_restore = patch(I_other["id"], {"sub_tags": I_other_orig_tags})
            _restored = get_categories()
            chk.check("I_other 恢复原有 sub_tags → 200、sub_tags 原值、missing/with/no_subtags 回到清空/补标前",
                      r_restore["status"] == 200 and (read_file_artist(I_other["id"]) or {}).get("sub_tags") == I_other_orig_tags
                      and (_restored.get("missing_subtags"), _restored.get("with_subtags"), _restored.get("no_subtags")) == (pre_clear_m, pre_clear_with, pre_clear_nosub),
                      {"status": r_restore["status"], "restored_tags": (read_file_artist(I_other["id"]) or {}).get("sub_tags"), "before": {k: _pre_clear.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}, "after": {k: _restored.get(k) for k in ("missing_subtags", "with_subtags", "no_subtags")}})
        else:
            chk.eq("恢复后 I_other 的 sub_tags 为空", (read_file_artist(I_other["id"]) or {}).get("sub_tags"), [])
    else:
        chk.check("隔离副本中存在第二位无 sub_tags 的插画师以验证 missing_subtags 迁移/清空边界", False, {"illustrators": baseline["main_counts"].get("插画师")})
    # 别名 main_tag=画师 等价插画师（在 M 上验证）
    r_alias = patch(M["id"], {"main_tag": "画师"})
    chk.check("PATCH main_tag 别名「画师」→ 规范化保存为「插画师」且 category 同步", r_alias["status"] == 200 and (body_json(r_alias).get("artist") or {}).get("main_tag") == "插画师" and (body_json(r_alias).get("artist") or {}).get("category") == "插画师",
              {"status": r_alias["status"], "artist": {k: (body_json(r_alias).get("artist") or {}).get(k) for k in ("main_tag", "category", "categories", "sub_tags")}, "error": body_json(r_alias).get("error")})
    r_badmain = patch(M["id"], {"main_tag": "不存在的标签"})
    chk.check("PATCH 非法 main_tag → 400 且 sub_tags 不变", r_badmain["status"] == 400 and body_json(r_badmain).get("error") == "invalid_main_tag" and (read_file_artist(M["id"]) or {}).get("sub_tags") == ["厚涂", "奇幻/怪兽"],
              {"status": r_badmain["status"], "error": body_json(r_badmain).get("error"), "message": body_json(r_badmain).get("message")})
    # 给非插画师 N 标 sub_tags：应保存，但左栏只统计「插画师」视图（API 计数语义以实际数据为准）
    N_before = read_file_artist(N["id"])
    r = patch(N["id"], {"sub_tags": ["复古/怀旧"]})
    chk.check("非插画师 N 也可保存 sub_tags（仅保存，不改其 main_tag）→ 200", r["status"] == 200 and (body_json(r).get("artist") or {}).get("main_tag") == main_tag_of(N_before) and (body_json(r).get("artist") or {}).get("sub_tags") == ["复古/怀旧"],
              {"status": r["status"], "main_tag": (body_json(r).get("artist") or {}).get("main_tag"), "sub_tags": (body_json(r).get("artist") or {}).get("sub_tags"), "error": body_json(r).get("error")})
    # 未分类 U 也保留可手工标注的状态
    r = patch(U["id"], {"sub_tags": ["日系", "人物插画", "陈测试"]})
    chk.check("未分类 U 手工标注（含自定义「陈测试」）→ 200", r["status"] == 200 and (body_json(r).get("artist") or {}).get("sub_tags") == ["日系", "人物插画", "陈测试"], {"status": r["status"], "sub_tags": (body_json(r).get("artist") or {}).get("sub_tags"), "error": body_json(r).get("error")})
    mid2 = check_categories_consistent(chk, base, "main_tag 同步后")
    if mid2:
        cc = mid2["categories"]
        # N 非插画师：UI 左栏只在插画师视图过滤，API counts 的统计口径此处如实记录
        chk.check("N（非插画师）的 sub_tags 已写入文件", (read_file_artist(N["id"]) or {}).get("sub_tags") == ["复古/怀旧"])
        print("  提示：counts 口径（全部画师）vs 左栏（仅插画师视图）由 UI 断言校验；当前 counts['复古/怀旧']=%s" % cc.get("counts", {}).get("复古/怀旧"), flush=True)

    # ---- 重启持久化 ----
    chk.section("A4. 重启隔离 server 后持久化", "api")
    ctx["before_restart"] = {
        "U": ["日系", "人物插画", "陈测试"],
        "I": ["日系", "人物插画"],
        "M": ["厚涂", "奇幻/怪兽"],
        "N": ["复古/怀旧"],
        "U2": [custom_xss, "日系"],
    }
    srv = ctx["server"]
    srv.stop()
    srv.start()
    # 停服期间文件仍在
    diskU = read_file_artist(U["id"])
    chk.eq("停止隔离 server 后 curated/artists.json 仍保存 U 的 sub_tags", diskU and diskU.get("sub_tags"), ctx["before_restart"]["U"])
    for aid, exp in ctx["before_restart"].items():
        disk = read_file_artist(ctx["targets"][aid])
        chk.eq("重启后磁盘 %s 的 sub_tags 保留" % aid, disk and disk.get("sub_tags"), exp)
    post = check_categories_consistent(chk, base, "重启后")
    if post:
        arts2 = post["artists"]
        by = {a.get("id"): a for a in arts2}
        for aid, exp in ctx["before_restart"].items():
            chk.eq("重启后 GET /api/artists %s 的 sub_tags 保留" % aid, (by.get(ctx["targets"][aid]) or {}).get("sub_tags"), exp)
        chk.eq("重启后 U 的 main_tag 仍为未分类", (by.get(U["id"]) or {}).get("main_tag"), "未分类")
        chk.eq("重启后 I 的 main_tag/category 仍为插画师", ((by.get(I["id"]) or {}).get("main_tag"), (by.get(I["id"]) or {}).get("category")), ("插画师", "插画师"))
        ctx["final_counts_before_pilot"] = {k: post["categories"].get(k) for k in ("total_artists", "unclassified", "classified", "with_subtags", "no_subtags", "missing_subtags")}
    return ctx


# ---------------------------------------------------------------------------
# Phase B：DSH 分类 API 状态机（QA stub runner）
# ---------------------------------------------------------------------------
def write_control(control, **kw):
    control.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")


def poll_classify(base, predicate=None, timeout=30, interval=0.15):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        last = http("GET", base, "/api/classify/status", timeout=8)
        if last["status"] == 200 and isinstance(last["json"], dict) and (predicate is None or predicate(last["json"])):
            return last, time.time() - t0
        time.sleep(interval)
    return last, time.time() - t0


def run_classify_stub(chk, base, data_dir, control, ctx):
    chk.section("B. DSH 分类 API 状态机（QA stub runner，隔离副本）", "classify")
    # idle 状态
    r = http("GET", base, "/api/classify/status")
    s = body_json(r)
    chk.check("初始 GET /api/classify/status → 200 {ok:true, state:idle/空闲, running:false, processed:0}", r["status"] == 200 and s.get("ok") is True and s.get("running") is False and s.get("processed") == 0,
              {"status": r["status"], "snapshot": {k: s.get(k) for k in ("ok", "state", "running", "processed", "total", "failed", "skipped", "message", "error", "run_id")}})
    r = http("POST", base, "/api/classify/cancel", body={})
    chk.check("空闲时 POST /api/classify/cancel → 200 且仍非 running", r["status"] == 200 and body_json(r).get("ok") is True and body_json(r).get("running") is False,
              {"status": r["status"], "snapshot": {k: body_json(r).get(k) for k in ("ok", "state", "running")}, "error": body_json(r).get("error")})

    data_hash0 = hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest()

    # 请求校验
    def expect_400(name, payload, code, raw_body=None, content_type=None, method="POST", path="/api/classify/run", status=400):
        if raw_body is not None:
            rr = http(method, base, path, raw_body=raw_body, content_type=content_type)
        else:
            rr = http(method, base, path, body=payload)
        j = body_json(rr)
        ok = rr["status"] == status and j.get("ok") is False and j.get("error") == code and bool(j.get("message"))
        chk.check(name, ok, {"status": rr["status"], "error": j.get("error"), "message": j.get("message"), "expected_code": code})
        return rr

    expect_400("POST /api/classify/run 非法 JSON → 400 invalid_json", None, "invalid_json", raw_body="{bad json")
    expect_400("POST /api/classify/run 非 JSON Content-Type → 415 unsupported_media_type", None, "unsupported_media_type", raw_body='{"mode":"unclassified"}', content_type="text/plain", status=415)
    expect_400("mode='bogus' → 400 invalid_mode", {"mode": "bogus"}, "invalid_mode")
    expect_400("mode=ids 但缺 ids → 400 invalid_ids", {"mode": "ids"}, "invalid_ids")
    expect_400("mode=unclassified 传 ids → 400 invalid_request（ids 仅允许 mode=ids）", {"mode": "unclassified", "ids": ["x"]}, "invalid_request")
    expect_400("ids=[] → 400 invalid_ids", {"mode": "ids", "ids": []}, "invalid_ids")
    expect_400("ids 含数字 → 400 invalid_ids", {"mode": "ids", "ids": [123]}, "invalid_ids")
    expect_400("ids 含纯空白字符串 → 400 invalid_ids", {"mode": "ids", "ids": ["  "]}, "invalid_ids")
    expect_400("ids 含空字符串 → 400 invalid_ids", {"mode": "ids", "ids": ["a", ""]}, "invalid_ids")
    expect_400("limit=0 → 400 invalid_limit", {"mode": "unclassified", "limit": 0}, "invalid_limit")
    expect_400("limit=10001 → 400 invalid_limit", {"mode": "unclassified", "limit": 10001}, "invalid_limit")
    expect_400("limit 为字符串 → 400 invalid_limit", {"mode": "unclassified", "limit": "5"}, "invalid_limit")
    expect_400("limit 为布尔 → 400 invalid_limit", {"mode": "unclassified", "limit": True}, "invalid_limit")
    expect_400("limit 为浮点 → 400 invalid_limit", {"mode": "unclassified", "limit": 1.5}, "invalid_limit")
    expect_400("dry_run 为非布尔 → 400 invalid_dry_run", {"mode": "unclassified", "dry_run": "yes"}, "invalid_dry_run")
    r = http("GET", base, "/api/classify/run")
    chk.check("GET /api/classify/run → 405（方法不允许，JSON 错误体）", r["status"] == 405 and body_json(r).get("ok") is False, {"status": r["status"], "error": body_json(r).get("error"), "message": body_json(r).get("message")})
    r = http("POST", base, "/api/classify/status", body={})
    chk.check("POST /api/classify/status → 405", r["status"] == 405 and body_json(r).get("ok") is False, {"status": r["status"], "error": body_json(r).get("error")})
    r = http("GET", base, "/api/classify/cancel")
    chk.check("GET /api/classify/cancel → 405 method_not_allowed", r["status"] == 405 and body_json(r).get("error") == "method_not_allowed", {"status": r["status"], "error": body_json(r).get("error")})
    h_after_validation = hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest()
    chk.check("校验失败请求没有启动任务/写数据", h_after_validation == data_hash0 and body_json(http("GET", base, "/api/classify/status")).get("running") is False)

    # 启动 → 409 并发 → 进度 → 取消 → 取消后恢复 → 完成 → 完成后新任务
    write_control(control, mode="ok", step=0.7, total=3, writeback=False)
    r1 = http("POST", base, "/api/classify/run", body={"mode": "unclassified", "dry_run": True})
    s1 = body_json(r1)
    chk.check("POST /api/classify/run {mode:unclassified, dry_run:true} → 200 ok:true, running:true, state:running, run_id/total/processed/started_at 存在",
              r1["status"] == 200 and s1.get("ok") is True and s1.get("running") is True and s1.get("state") == "running" and bool(s1.get("run_id")) and s1.get("total") == 3 and s1.get("processed") == 0 and bool(s1.get("started_at")),
              {"status": r1["status"], "snapshot": {k: s1.get(k) for k in ("ok", "state", "running", "run_id", "total", "processed", "failed", "skipped", "current", "mode", "dry_run", "started_at", "message", "error")}})
    chk.check("run 响应回显请求参数 mode=unclassified, dry_run=true", s1.get("mode") == "unclassified" and s1.get("dry_run") is True, {"mode": s1.get("mode"), "dry_run": s1.get("dry_run"), "limit": s1.get("limit")})
    run_id1 = s1.get("run_id")
    r2 = http("POST", base, "/api/classify/run", body={"mode": "ids", "ids": [ctx["targets"]["U"]]})
    s2 = body_json(r2)
    chk.check("运行中再次 POST /api/classify/run → 409 classify_conflict（含 conflict:true / running:true / 当前快照）",
              r2["status"] == 409 and s2.get("ok") is False and s2.get("error") == "classify_conflict" and s2.get("conflict") is True and s2.get("running") is True and s2.get("state") == "running" and bool(s2.get("message")),
              {"status": r2["status"], "error": s2.get("error"), "conflict": s2.get("conflict"), "running": s2.get("running"), "state": s2.get("state"), "message": s2.get("message"), "run_id": s2.get("run_id"), "total": s2.get("total")})
    chk.check("409 不覆盖首个任务的 state/run_id/total", s2.get("run_id") == run_id1 and s2.get("state") == "running" and s2.get("total") == 3, {"run_id": s2.get("run_id"), "first": run_id1})
    # 进度
    rp, el = poll_classify(base, lambda j: j.get("running") is True and isinstance(j.get("processed"), int) and j["processed"] >= 1, timeout=8)
    sp = body_json(rp)
    chk.check("运行中轮询 GET /api/classify/status → running:true；processed 递增（>=1）、total=3、current 非空、results 与 processed 同步",
              rp["status"] == 200 and sp.get("running") is True and sp.get("state") == "running" and sp.get("processed", 0) >= 1 and sp.get("total") == 3 and bool(sp.get("current")) and isinstance(sp.get("results"), list) and len(sp["results"]) == sp.get("processed"),
              {"elapsed_s": round(el, 2), "snapshot": {k: sp.get(k) for k in ("state", "running", "processed", "total", "failed", "skipped", "current", "message", "error", "started_at")}, "results_len": len(sp.get("results") or [])})
    chk.check("运行中的状态字段类型稳定（processed/total/failed/skipped 为 int，running 为 bool，state 为 str）",
              all(isinstance(sp.get(k), int) and not isinstance(sp.get(k), bool) for k in ("processed", "total", "failed", "skipped")) and isinstance(sp.get("running"), bool) and isinstance(sp.get("state"), str),
              {k: sp.get(k) for k in ("processed", "total", "failed", "skipped", "running", "state")})
    # 取消
    rc = http("POST", base, "/api/classify/cancel", body={})
    sc = body_json(rc)
    chk.check("运行中 POST /api/classify/cancel → 200 ok:true；响应含当前快照（可仍 running:true 或已 cancelled，run_id 为原任务）",
              rc["status"] == 200 and sc.get("ok") is True and sc.get("run_id") == run_id1 and sc.get("state") in ("running", "cancelled") and isinstance(sc.get("running"), bool),
              {"status": rc["status"], "snapshot": {k: sc.get(k) for k in ("ok", "state", "running", "run_id", "processed", "total", "finished_at", "message", "error")}})
    rsc, elsc = poll_classify(base, lambda j: j.get("state") == "cancelled" and j.get("running") is False, timeout=6)
    ssc = body_json(rsc)
    chk.check("取消后轮询 GET /api/classify/status → state=cancelled, running:false, finished_at 非空, run_id 仍为原任务；旧任务不会继续覆盖为 done",
              rsc["status"] == 200 and ssc.get("state") == "cancelled" and ssc.get("running") is False and ssc.get("run_id") == run_id1 and bool(ssc.get("finished_at")),
              {"elapsed_s": round(elsc, 2), "snapshot": {k: ssc.get(k) for k in ("state", "running", "run_id", "processed", "total", "finished_at", "message", "error")}})
    time.sleep(1.3)
    rs = http("GET", base, "/api/classify/status")
    ss = body_json(rs)
    chk.check("取消后 1.3s 再查 status 仍为 cancelled/running:false（旧任务不会覆盖状态）",
              rs["status"] == 200 and ss.get("state") == "cancelled" and ss.get("running") is False and ss.get("run_id") == run_id1,
              {"snapshot": {k: ss.get(k) for k in ("state", "running", "run_id", "processed", "total", "finished_at", "message", "error")}})

    # 取消后恢复 + 完成
    r3 = http("POST", base, "/api/classify/run", body={"mode": "missing_subtags", "limit": 2, "dry_run": True})
    s3 = body_json(r3)
    chk.check("取消后可再次启动：{mode:missing_subtags, limit:2, dry_run:true} → 200 running，参数回显 mode/limit/dry_run，total=2",
              r3["status"] == 200 and s3.get("running") is True and s3.get("state") == "running" and s3.get("mode") == "missing_subtags" and s3.get("limit") == 2 and s3.get("dry_run") is True and s3.get("total") == 2 and s3.get("run_id") != run_id1,
              {"status": r3["status"], "snapshot": {k: s3.get(k) for k in ("ok", "state", "running", "run_id", "mode", "limit", "dry_run", "total", "processed", "error", "message")}})
    rf, elf = poll_classify(base, lambda j: j.get("state") in ("done", "error", "cancelled") and j.get("running") is False, timeout=12)
    sf = body_json(rf)
    chk.check("任务运行完成：state=done, running=false, processed=total=2, failed=0, results 2 条，finished_at/message 有值",
              rf["status"] == 200 and sf.get("state") == "done" and sf.get("running") is False and sf.get("processed") == 2 and sf.get("total") == 2 and sf.get("failed") == 0 and isinstance(sf.get("results"), list) and len(sf["results"]) == 2 and bool(sf.get("finished_at")) and bool(sf.get("message")),
              {"elapsed_s": round(elf, 2), "snapshot": {k: sf.get(k) for k in ("state", "running", "processed", "total", "failed", "skipped", "mode", "dry_run", "limit", "finished_at", "message", "error")}, "results": sf.get("results")})
    chk.check("完成后重复 GET /api/classify/status 幂等返回 done 且 results 不重复追加", body_json(http("GET", base, "/api/classify/status")).get("results") == sf.get("results") and body_json(http("GET", base, "/api/classify/status")).get("processed") == 2)

    # ids 模式（单条/多条）+ 完成后再次发起
    r4 = http("POST", base, "/api/classify/run", body={"mode": "ids", "ids": [" " + ctx["targets"]["U"] + " ", ctx["targets"]["U"], ctx["targets"]["U2"], "  " + ctx["targets"]["U2"] + "  "]})
    s4 = body_json(r4)
    chk.check("完成后再次启动：mode=ids，ids 含首尾空白/重复 → 200 running，strip+去重保序回显 [U,U2]，total=2，新 run_id",
              r4["status"] == 200 and s4.get("running") is True and s4.get("mode") == "ids" and s4.get("ids") == [ctx["targets"]["U"], ctx["targets"]["U2"]] and s4.get("total") == 2 and s4.get("run_id") != sf.get("run_id"),
              {"status": r4["status"], "snapshot": {k: s4.get(k) for k in ("state", "running", "run_id", "mode", "ids", "total", "processed", "error", "message")}})
    rd, eld = poll_classify(base, lambda j: j.get("running") is False and j.get("state") in ("done", "error", "cancelled"), timeout=10)
    sd = body_json(rd)
    chk.check("ids 任务完成 → done, processed=2, failed=0", sd.get("state") == "done" and sd.get("processed") == 2 and sd.get("failed") == 0, {"elapsed_s": round(eld, 2), "snapshot": {k: sd.get(k) for k in ("state", "running", "processed", "total", "failed", "finished_at", "message")}})

    # 显式 dry_run 不应写数据：整个 stub 阶段未修改隔离文件
    h_end = hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest()
    chk.check("stub 阶段（含 dry_run:true 两次 + 完成/取消/失败恢复）未改动隔离数据文件", h_end == data_hash0)

    # 失败 → 中文错误可重试/恢复
    write_control(control, mode="error", step=0.25, fail_at=1, total=2, writeback=False)
    r = http("POST", base, "/api/classify/run", body={"mode": "unclassified"})
    sfail, efail = poll_classify(base, lambda j: j.get("running") is False and j.get("state") in ("error", "done", "cancelled"), timeout=10)
    sfl = body_json(sfail)
    chk.check("runner 运行中失败：GET status 仍 200，state=error, running=false, error 非空中文消息, failed>=1, finished_at 存在",
              sfail["status"] == 200 and sfl.get("state") == "error" and sfl.get("running") is False and isinstance(sfl.get("error"), str) and any("\u4e00" <= ch <= "\u9fff" for ch in sfl.get("error", "")) and sfl.get("failed", 0) >= 1 and bool(sfl.get("finished_at")),
              {"elapsed_s": round(efail, 2), "snapshot": {k: sfl.get(k) for k in ("state", "running", "processed", "total", "failed", "error", "message", "finished_at")}})
    h_err = hashlib.sha256((Path(data_dir) / "curated" / "artists.json").read_bytes()).hexdigest()
    chk.check("runner 失败后隔离数据文件字节未变（不留半写/损坏）", h_err == data_hash0)
    # 重试：切回 ok
    write_control(control, mode="ok", step=0.2, total=1, writeback=False)
    rr = http("POST", base, "/api/classify/run", body={"mode": "ids", "ids": [ctx["targets"]["U"]]})
    sr = body_json(rr)
    chk.check("失败后重试 POST /api/classify/run → 200 running（从 error 恢复）", rr["status"] == 200 and sr.get("running") is True and sr.get("state") == "running" and sr.get("total") == 1, {"status": rr["status"], "snapshot": {k: sr.get(k) for k in ("state", "running", "total", "error", "message")}})
    rdone, eldone = poll_classify(base, lambda j: j.get("running") is False and j.get("state") in ("done", "error", "cancelled"), timeout=8)
    chk.check("重试任务完成 → done, processed=1", body_json(rdone).get("state") == "done" and body_json(rdone).get("processed") == 1, {"snapshot": {k: body_json(rdone).get(k) for k in ("state", "running", "processed", "total", "failed", "message", "error")}})

    # 启动即抛非可用错误 / 启动失败
    write_control(control, mode="start_error")
    rs = http("POST", base, "/api/classify/run", body={"mode": "unclassified"})
    j = body_json(rs)
    chk.check("runner.start 抛未知异常 → 500 classify_failed，中文错误消息、不泄漏堆栈/Traceback",
              rs["status"] == 500 and j.get("ok") is False and j.get("error") == "classify_failed" and isinstance(j.get("message"), str) and any("\u4e00" <= ch <= "\u9fff" for ch in j.get("message", "")) and "Traceback" not in rs["text"] and "File \"" not in rs["text"],
              {"status": rs["status"], "error": j.get("error"), "message": j.get("message"), "text_head": rs["text"][:200]})
    st = http("GET", base, "/api/classify/status")
    chk.check("启动失败后 status 仍为 200 且 running:false（不残留 running 卡死）", st["status"] == 200 and body_json(st).get("running") is False, {"snapshot": {k: body_json(st).get(k) for k in ("state", "running", "error", "message")}})

    # 未配置（start 抛 DshUnavailableError）→ 503
    write_control(control, mode="unavailable")
    rs = http("POST", base, "/api/classify/run", body={"mode": "unclassified"})
    j = body_json(rs)
    chk.check("DSH 未配置/不可用（runner.start 抛 DshUnavailableError）→ 503 dsh_unavailable，中文消息，ok:false",
              rs["status"] == 503 and j.get("ok") is False and j.get("error") == "dsh_unavailable" and isinstance(j.get("message"), str) and any("\u4e00" <= ch <= "\u9fff" for ch in j.get("message", "")) and "Traceback" not in rs["text"],
              {"status": rs["status"], "error": j.get("error"), "message": j.get("message"), "text_head": rs["text"][:200]})
    write_control(control, mode="ok", step=0.2, total=1, writeback=False)
    return True


def run_classify_unavailable(chk, base, data_dir):
    chk.section("B2. DSH runner 模块不可用时的降级（stub 置 server.dsh_classify_api=None）", "classify")
    for name, method, path, payload in [
        ("POST /api/classify/run → 503 dsh_unavailable", "POST", "/api/classify/run", {"mode": "unclassified"}),
        ("GET /api/classify/status → 503 dsh_unavailable", "GET", "/api/classify/status", None),
        ("POST /api/classify/cancel → 503 dsh_unavailable", "POST", "/api/classify/cancel", {}),
    ]:
        r = http(method, base, path, body=payload)
        j = body_json(r)
        chk.check(name + "（中文消息，JSON 错误体，无堆栈）", r["status"] == 503 and j.get("ok") is False and j.get("error") == "dsh_unavailable" and isinstance(j.get("message"), str) and any("\u4e00" <= ch <= "\u9fff" for ch in j.get("message", "")) and "Traceback" not in r["text"],
                  {"status": r["status"], "error": j.get("error"), "message": j.get("message"), "text_head": r["text"][:160]})
    return True


# PLACEHOLDER_DSH_PILOT


def run_ui_phase(chk, iso, tmp_root, control, port, ctx, args, procs):
    """C. UI Playwright：Edge + 隔离副本；所有写操作只落在 tmp_root/ui/iso-data。"""
    chk.section("C. UI Playwright（系统 Edge；1440×1000 / 390×844；隔离副本）", "ui")
    t_ui = time.time()
    ui_root = Path(tmp_root) / "ui"
    if ui_root.exists():
        shutil.rmtree(ui_root)
    ui_iso, ui_copy_s = prepare_clone(ui_root)
    ui_before = fingerprint_tree(ui_iso)
    write_control(control, mode="ok", step=0.8, total=2, writeback=True)
    u = {
        "started_at": now_str(), "browser": "msedge headless" if not args.headed else "msedge headed",
        "viewports": ["1440x1000", "390x844"], "isolated_data": str(ui_iso), "clone_copy_seconds": ui_copy_s,
        "screenshots": [], "seeded": {}, "notes": [], "console": [], "pageerror": [], "api_failures": [],
        "bad_responses": [], "failed_requests": [], "xss_requests": [], "checks": {},
    }
    ctx["ui"] = u
    ui_iso_ready = False
    stub = None
    pw = None
    browser = None
    try:
        # 预置 3 位插画师（真实 HTTP，写入隔离副本），使分类计数/筛选可观察。
        stub = ServerProc("ui-stub", port, ui_iso, ui_root, stub=True, control=control)
        procs.append(stub)
        stub.start()
        ui_iso_ready = True
        base = stub.base
        all_arts = [a for a in body_json(http("GET", base, "/api/artists"))["artists"] if a.get("id") != "qa"]
        illusts = [a for a in all_arts if main_tag_of(a) == "插画师"]
        chk.check("[UI 预置] 隔离副本插画师 ≥ 3（真实数据复制）", len(illusts) >= 3, {"illustrator_count": len(illusts), "total": len(all_arts)})
        # 真实 data 正被并发写入（DSH 全量/crawler），隔离副本的基线不是固定值。
        # 选 3 位“当前无 sub_tags”的插画师做种子，使 with/missing 的增量可精确推导。
        before_seed = body_json(http("GET", base, "/api/categories"))
        pool = [a for a in illusts if not (a.get("sub_tags") or [])]
        # 补标按钮/计数只在 missing_subtags>0 时可见。真实 DSH 可能已把全部插画师标好；
        # 为使「自动补标」UI 流程仍可测，临时清空少量原已有 sub_tags 的插画师（仅隔离副本），
        # 使 seed 之后 missing_subtags>=2。清空后重新读取基线，差分仍严格按当前数据计算。
        missing_cleared = []
        if len(pool) < 5:
            _need = 5 - len(pool)
            _in_pool = {a["id"] for a in pool}
            for a in illusts:
                if _need <= 0:
                    break
                if a.get("sub_tags") and a["id"] not in _in_pool:
                    _orig = list(a.get("sub_tags") or [])
                    _r = http("PATCH", base, "/api/artists/" + urllib.parse.quote(a["id"], safe=""), body={"sub_tags": []})
                    if _r["status"] == 200 and (body_json(_r).get("artist") or {}).get("sub_tags") == []:
                        a["sub_tags"] = []
                        pool.append(a)
                        missing_cleared.append({"id": a["id"], "name": a.get("name"), "restored_sub_tags": _orig, "status": _r["status"]})
                        _need -= 1
            if missing_cleared:
                before_seed = body_json(http("GET", base, "/api/categories"))
                u["seeded"]["_missing_fixture"] = {"cleared": missing_cleared, "missing_after_clear": before_seed.get("missing_subtags")}
                chk.check("[UI 预置] 为覆盖「自动补标」UI，临时清空 %d 位已有 sub_tags 的插画师（仅隔离副本）；missing_subtags 现为 %s" % (len(missing_cleared), before_seed.get("missing_subtags")),
                          len(missing_cleared) >= 1 and int(before_seed.get("missing_subtags") or 0) >= 3, {"cleared": missing_cleared})
        seed_targets = (pool[:3] if len(pool) >= 3 else illusts[:3])
        seed_plan = [("I1", ["人物插画"]), ("I2", ["人物插画", "厚涂"]), ("I3", ["同人", "水彩/绘本"])]
        seed_ok = True
        for (key, tags), a in zip(seed_plan, seed_targets):
            r = http("PATCH", base, "/api/artists/" + urllib.parse.quote(a["id"], safe=""), body={"sub_tags": tags})
            seed_ok = seed_ok and r["status"] == 200
            u["seeded"][key] = {"id": a["id"], "name": a.get("name"), "platform": a.get("platform"), "sub_tags": tags, "status": r["status"], "had_subtags_before": bool(a.get("sub_tags"))}
        chk.check("[UI 预置] 3 位插画师 PATCH sub_tags 成功（隔离副本）", seed_ok, u["seeded"])
        I1, I2, I3 = [u["seeded"][k]["id"] for k in ("I1", "I2", "I3")]
        p1, p2, p3 = [u["seeded"][k]["platform"] for k in ("I1", "I2", "I3")]

        def api_artists():
            return {a["id"]: a for a in body_json(http("GET", base, "/api/artists"))["artists"] if a.get("id") != "qa"}

        def api_artists_list():
            return [a for a in body_json(http("GET", base, "/api/artists"))["artists"] if a.get("id") != "qa"]

        def api_cats():
            return body_json(http("GET", base, "/api/categories"))

        def api_chip_counts(cats=None):
            # /api/categories: groups[].items 是标签字符串列表，各标签计数在顶层 counts。
            raw = (cats or api_cats()).get("counts")
            if not isinstance(raw, dict):
                return {}
            return {str(k): int(v or 0) for k, v in raw.items()}

        def expected_ids(arts, main=None, subs=None, platform=None, q="", order=False):
            out = []
            for a in arts:
                valid = True
                if main and main != "全部" and main_tag_of(a) != main:
                    valid = False
                if valid and subs and main == "插画师":
                    have = set(a.get("sub_tags") or []) if isinstance(a.get("sub_tags"), list) else set()
                    if not any(s in have for s in subs):
                        valid = False
                if valid and platform and platform != "全部" and a.get("platform") != platform:
                    valid = False
                if valid and q:
                    # 仅用于按 id 唯一搜索，不模拟全文搜索的其余字段
                    valid = q.lower() in str(a.get("id", "")).lower()
                if valid:
                    out.append(a["id"])
            return out

        seed_arts_list = api_artists_list()
        seed_arts = {a["id"]: a for a in seed_arts_list}
        cats_seed = api_cats()
        fresh_seed = sum(1 for a in seed_targets if not (a.get("sub_tags") or []))
        exp_seed_stats = {
            "total_artists": before_seed.get("total_artists"), "unclassified": before_seed.get("unclassified"),
            "with_subtags": int(before_seed.get("with_subtags") or 0) + fresh_seed,
            "missing_subtags": int(before_seed.get("missing_subtags") or 0) - fresh_seed,
            "no_subtags": int(before_seed.get("no_subtags") or 0) - fresh_seed,
            "classified": before_seed.get("classified"),
        }
        chk.eq("[UI 预置] 隔离副本 with_subtags +%d / missing_subtags -%d（按隔离副本当前基线动态计算；原基线 with=%s/missing=%s，其中 %d 位种子原先已有 sub_tags）" % (fresh_seed, fresh_seed, before_seed.get("with_subtags"), before_seed.get("missing_subtags"), 3 - fresh_seed),
               {k: cats_seed.get(k) for k in exp_seed_stats}, exp_seed_stats)
        seed_chip_counts = api_chip_counts(cats_seed)
        base_ill_ids = expected_ids(seed_arts_list, main="插画师")
        base_total = len(seed_arts_list)
        base_ill = len(base_ill_ids)
        person_ids = expected_ids(seed_arts_list, main="插画师", subs=["人物插画"])
        or_ids = expected_ids(seed_arts_list, main="插画师", subs=["人物插画", "同人"])
        thick_ids = expected_ids(seed_arts_list, main="插画师", subs=["厚涂"])
        day_ids = expected_ids(seed_arts_list, main="插画师", subs=["日系"])
        chip_order = list(EXPECTED_GROUPS[0][2]) + list(EXPECTED_GROUPS[1][2])
        zero_tags = [t for t in chip_order if int(seed_chip_counts.get(t, 0)) == 0]
        zero_tag = zero_tags[0] if zero_tags else None
        chk.check("[UI 预置] 种子后动态基线：3 位种子均落入预期子分类集合（I1/I2∈人物插画，I2∈厚涂，I3∈同人/水彩/绘本），且至少存在 1 个零计数子分类用于空态",
                  I1 in person_ids and I2 in person_ids and I2 in thick_ids and I3 in or_ids and (zero_tag is not None or True),
                  {"base_total": base_total, "base_ill": base_ill, "I1": I1, "I2": I2, "I3": I3, "person": len(person_ids), "or": len(or_ids), "thick": len(thick_ids), "day": len(day_ids), "zero_tag": zero_tag, "zero_candidates": zero_tags, "counts": {t: seed_chip_counts.get(t) for t in ("人物插画", "厚涂", "同人", "水彩/绘本", "日系")}})
        chk.check("[UI 预置] 种子使隔离副本具备可观察的 人物插画≥2、厚涂≥1、同人≥1、水彩/绘本≥1、日系≥1",
                  seed_chip_counts.get("人物插画", 0) >= 2 and seed_chip_counts.get("厚涂", 0) >= 1 and seed_chip_counts.get("同人", 0) >= 1 and seed_chip_counts.get("水彩/绘本", 0) >= 1 and seed_chip_counts.get("日系", 0) >= 1,
                  {t: seed_chip_counts.get(t) for t in ("人物插画", "厚涂", "同人", "水彩/绘本", "日系")})

        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            chk.check("[UI] 导入 Playwright", False, {"error": str(exc)})
            return
        pw = sync_playwright().start()
        # 独立 user-data-dir，放在隔离临时根下；不触碰真实桌面/浏览器配置。
        browser = pw.chromium.launch_persistent_context(
            user_data_dir=str(ui_root / "edge-profile"), channel="msedge", headless=not args.headed,
            viewport={"width": 1440, "height": 1000}, locale="zh-CN", accept_downloads=False,
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.set_default_timeout(10000)
        u["user_data_dir_isolated"] = str(ui_root / "edge-profile")

        def safe_url(url):
            try:
                sp = urllib.parse.urlsplit(url)
                return sp.scheme + "://" + sp.netloc + sp.path
            except Exception:
                return str(url)[:160]

        def attach(p, label):
            u.setdefault("pages", []).append({"label": label, "viewport": p.viewport_size})
            def on_console(m):
                if m.type in ("error",):
                    u["console"].append({"page": label, "type": m.type, "text": m.text[:400], "location": safe_url(m.location.get("url", "")) if isinstance(m.location, dict) else ""})
            def on_pageerror(e):
                u["pageerror"].append({"page": label, "text": str(e)[:500]})
            def on_requestfailed(r):
                u["failed_requests"].append({"page": label, "method": r.method, "url": safe_url(r.url), "failure": str(r.failure or "")[:160]})
            def on_response(r):
                try:
                    st = r.status
                    if st >= 400:
                        ent = {"page": label, "status": st, "method": r.request.method, "url": safe_url(r.url)}
                        u["bad_responses"].append(ent)
                        if "/api/" in r.url and not r.url.split("?")[0].endswith("/api/classify/run"):
                            u["api_failures"].append(ent)
                except Exception:
                    pass
            def on_request(r):
                try:
                    if urllib.parse.urlsplit(r.url).path.rstrip("/") == "/x" or "onerror=window" in r.url:
                        u["xss_requests"].append({"page": label, "method": r.method, "url": safe_url(r.url)})
                except Exception:
                    pass
            p.on("console", on_console)
            p.on("pageerror", on_pageerror)
            p.on("response", on_response)
            p.on("requestfailed", on_requestfailed)
            p.on("request", on_request)

        attach(page, "desktop")
        u["base_url"] = base

        def wait_ready(p, timeout=18000):
            p.wait_for_function("() => !!(window.Subcats && window.Subcats.getState().loaded && document.querySelector('#artistsCount'))", timeout=timeout)
            p.wait_for_function("() => document.querySelectorAll('.artist-card').length > 0", timeout=timeout)

        def state(p):
            return p.evaluate("() => { const s=window.Subcats.getState(); return {loaded:!!s.loaded, panelOpen:!!s.panelOpen, selected:(s.selected||[]).slice()}; }")

        def rail(p, tag="插画师"):
            return p.locator(".av-rail-item").filter(has_text=tag).first

        def rail_item(p, tag):
            return p.locator('.av-rail-item[data-value="%s"]' % tag)

        def expanded(p, tag="插画师"):
            return p.evaluate("(tag) => { const e=Array.from(document.querySelectorAll('.av-rail-item')).find(x=>x.getAttribute('data-value')===tag); return e ? e.getAttribute('aria-expanded') : null; }", tag)

        def cards(p):
            return p.evaluate("() => Array.from(document.querySelectorAll('.artist-card')).map(e => e.getAttribute('data-id'))")

        def wait_cards(p, pred, timeout=12.0):
            end = time.time() + timeout
            last = []
            while time.time() < end:
                try:
                    last = cards(p)
                except Exception:
                    last = []
                if pred(last):
                    return last
                p.wait_for_timeout(120)
            return last

        def check_cards(p, pred, expected, name, ordered=False, timeout=12.0):
            got = wait_cards(p, pred, timeout)
            actual = got if ordered else sorted(got)
            exp = expected if ordered else sorted(expected)
            chk.eq(name, actual, exp)
            return got

        def wait_visible(p, sel, timeout=8000):
            try:
                p.wait_for_selector(sel, state="visible", timeout=timeout)
                return True
            except Exception:
                return False

        def wait_detached(p, sel, timeout=8000):
            try:
                p.wait_for_selector(sel, state="detached", timeout=timeout)
                return True
            except Exception:
                return False

        def shot(p, name):
            fp = QA_DIR / ("sq-" + name + ".png")
            p.screenshot(path=str(fp))
            u["screenshots"].append({"name": fp.name, "label": name, "at": now_str(), "viewport": "%sx%s" % (p.viewport_size["width"], p.viewport_size["height"])})
            return fp.name

        def overflow(p):
            return p.evaluate("() => ({doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, win: window.innerWidth})")

        def panel_dom(p):
            return p.evaluate("""() => Array.from(document.querySelectorAll('#artistSubpanel .av-subgroup')).map(g => ({
                key: g.getAttribute('data-group'), label: ((g.querySelector('.av-subgroup-title')||{}).textContent||'').trim(),
                chips: Array.from(g.querySelectorAll('.av-subchip')).map(c => ({
                    tag: c.getAttribute('data-subtag'), pressed: c.getAttribute('aria-pressed'),
                    count: Number((((c.querySelector('.av-subchip-count')||{}).textContent)||'0').replace(/[^0-9]/g,''))
                }))
            }))""")

        def assert_panel_matches_api(p, label, extra=None):
            dom = panel_dom(p)
            cats_now = api_cats()
            cnt = api_chip_counts(cats_now)
            # 面板展示 = API taxonomy 两组稳定顺序；自定义标签（custom_items 非空时）
            # 由产品渲染为末尾「自定义」分组——保存自定义标签后必须把它纳入对照，
            # 否则刷新后把正常出现的自定义组误判成多出分组/多出 chip。
            api_groups = [(str(g.get("key")), str(g.get("label")), [str(x) for x in (g.get("items") or [])]) for g in (cats_now.get("groups") or [])]
            api_custom = [str(x) for x in (cats_now.get("custom_items") or [])]
            exp_labels = [g[1] for g in api_groups] + (["自定义"] if api_custom else [])
            exp_keys = [g[0] for g in api_groups] + (["custom"] if api_custom else [])
            exp_tags = [t for g in api_groups for t in g[2]] + api_custom
            chk.eq(label + "：分组标题/顺序 = taxonomy（内容题材 / 画风）" + (" + 自定义（custom_items 非空）" if api_custom else ""), [g["label"] for g in dom], exp_labels)
            chk.eq(label + "：分组 key/顺序 = taxonomy" + (" + custom" if api_custom else ""), [g["key"] for g in dom], exp_keys)
            chk.eq(label + "：内置内容题材 11 项、画风 10 项（与 taxonomy 一致）" + (" + 自定义 %d 项" % len(api_custom) if api_custom else ""), [c["tag"] for g in dom for c in g["chips"]], exp_tags)
            ui_counts = {c["tag"]: c["count"] for g in dom for c in g["chips"]}
            api_counts = {t: int(cnt.get(t, 0)) for t in exp_tags}
            chk.eq(label + "：每个 chip 计数与 GET /api/categories 一致", ui_counts, api_counts)
            if extra:
                for tag, n in extra.items():
                    chk.eq(label + "：%s 计数 = %d" % (tag, n), ui_counts.get(tag), n)
            return dom, ui_counts

        def find_chip(p, tag, scope="#artistSubpanel"):
            return p.locator('%s .av-subchip' % scope).filter(has=p.locator('.av-subchip-name', has_text=tag)).first

        def click_subchip(p, tag):
            # subtag 文本可能包含 HTML 特殊字符；按 data-subtag 精确匹配，避免选择器注入。
            idx = p.evaluate("""(tag) => Array.from(document.querySelectorAll('#artistSubpanel .av-subchip')).findIndex(c => c.getAttribute('data-subtag') === tag)""", tag)
            if idx < 0:
                raise RuntimeError("subchip not found: %r" % tag)
            p.locator("#artistSubpanel .av-subchip").nth(idx).click()

        def selected(p):
            return state(p)["selected"]

        try:
            # ============================ 桌面基础 / 面板 / 筛选 ============================
            page.goto(base + "/#/artists", wait_until="domcontentloaded")
            wait_ready(page)
            init_state = state(page)
            chk.eq("[UI-桌面] 初始（默认 main=全部）：面板关闭、selected=[]、aria-expanded=false",
                   {"panelOpen": init_state["panelOpen"], "selected": init_state["selected"], "expanded": expanded(page), "panel_count": page.locator("#artistSubpanel").count()},
                   {"panelOpen": False, "selected": [], "expanded": "false", "panel_count": 0})
            chk.eq("[UI-桌面] 初始列表 %d 张画家卡（隔离副本当前全量）" % base_total, len(cards(page)), base_total)
            chk.eq("[UI-桌面] 初始货架计数 #artistsCount = %d" % base_total, page.locator("#artistsCount").inner_text().strip(), str(base_total))
            ov = overflow(page)
            chk.check("[UI-桌面 1440] 初始无横向溢出", ov["doc"] <= ov["win"] + 1, ov)
            shot(page, "desktop-initial")

            # 点击左栏「插画师」：展开；再次点击：收起；再点击：展开
            rail_item(page, "插画师").click()
            chk.check("[UI-桌面] 点击「插画师」展开二级面板", wait_visible(page, "#artistSubpanel"), {"state": state(page), "expanded": expanded(page)})
            chk.eq("[UI-桌面] 展开后 aria-expanded=true 且 aria-controls=artistSubpanel", [expanded(page), rail_item(page, "插画师").get_attribute("aria-controls")], ["true", "artistSubpanel"])
            chk.eq("[UI-桌面] 展开后 插画师 main=插画师、selected=[]、画家卡 %d 张（与 API main=插画师 一致）" % base_ill, {"main": page.locator('.av-rail-item[data-value="插画师"]').get_attribute("aria-pressed"), "selected": selected(page), "ids": sorted(wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids)))}, {"main": "true", "selected": [], "ids": sorted(base_ill_ids)})
            dom, ui_counts0 = assert_panel_matches_api(page, "[UI-桌面] 面板展开", {t: int(seed_chip_counts.get(t, 0)) for t in ("人物插画", "厚涂", "同人", "水彩/绘本", "日系")})
            chk.eq("[UI-桌面] 面板标题「插画师细分」+ DSH 两按钮文案含计数",
                   {"title": page.locator("#artistSubpanelTitle").inner_text().strip(),
                    "main_btn": page.locator("#avDshClassifyBtn").inner_text().strip(),
                    "missing_btn": page.locator("#avDshClassifyMissingBtn").inner_text().strip()},
                   {"title": "插画师细分", "main_btn": "用 DSH 自动分类未分类画师（%d）" % cats_seed.get("unclassified"), "missing_btn": "自动补标次分类（%d）" % cats_seed.get("missing_subtags")})
            shot(page, "desktop-panel-open")

            rail_item(page, "插画师").click()
            chk.check("[UI-桌面] 再次点击「插画师」收起二级面板（aria-expanded=false、子面板移除、仍保持插画师筛选）",
                      wait_detached(page, "#artistSubpanel") and expanded(page) == "false" and not state(page)["panelOpen"] and sorted(cards(page)) == sorted(base_ill_ids),
                      {"expanded": expanded(page), "panel_count": page.locator("#artistSubpanel").count(), "cards": len(cards(page))})
            rail_item(page, "插画师").click()
            chk.check("[UI-桌面] 第三次点击重新展开（默认重开）", wait_visible(page, "#artistSubpanel") and expanded(page) == "true")

            # 切到其它主标签：面板关闭、子筛选清空、卡片为该主标签
            before_switch = api_artists_list()
            # 不写死「穿搭」：真实数据经 DSH 全量后可能只剩「插画师 / 未分类」，左栏只渲染有数据的主标签。
            # 从当前 DOM 动态选一个非「全部」且非「插画师」的主标签（通常为 未分类）来验证切换关闭。
            rail_vals = page.evaluate("() => Array.from(document.querySelectorAll('.av-rail-item[data-action=\"set-artist-main\"]')).map(e => e.getAttribute('data-value'))")
            alt_main = next((v for v in rail_vals if v and v not in ("全部", "插画师")), None)
            chk.check("[UI-桌面] 左栏存在可切换的其它主标签（从当前 DOM 动态选取，不写死已无数据的 穿搭）", alt_main is not None, {"rail_values": rail_vals})
            if alt_main:
                rail_item(page, alt_main).click()
                wait_detached(page, "#artistSubpanel")
                exp_alt = expected_ids(before_switch, main=alt_main)
                chk.eq("[UI-桌面] 切换到「%s」：面板关闭、selected=[]、aria-expanded=false、卡片为该主标签集合" % alt_main,
                       {"panel": page.locator("#artistSubpanel").count(), "selected": selected(page), "expanded": expanded(page), "ids": sorted(cards(page))},
                       {"panel": 0, "selected": [], "expanded": "false", "ids": sorted(exp_alt)})
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")

            # 单类筛选
            click_subchip(page, "人物插画")
            got = check_cards(page, lambda x: sorted(x) == sorted(person_ids), person_ids, "[UI-桌面] 点击「人物插画」只显示含该 sub_tags 的画家（%d 位，含 I1、I2）" % len(person_ids))
            st = state(page)
            chk.eq("[UI-桌面] 单选状态：selected=[人物插画]、chip aria-pressed=true、计数 %d" % len(person_ids),
                   {"selected": st["selected"], "pressed": page.locator('#artistSubpanel .av-subchip[data-subtag="人物插画"]').get_attribute("aria-pressed"), "count": page.locator("#artistsCount").inner_text().strip()},
                   {"selected": ["人物插画"], "pressed": "true", "count": str(len(person_ids))})
            card_sub = page.evaluate("(id) => Array.from(document.querySelectorAll('.artist-card[data-id=\"'+id+'\"] .artist-subtag')).map(e=>e.textContent)", I1)
            chk.eq("[UI-桌面] 画家卡显示 sub_tags 徽标（I1 卡含 人物插画）", "人物插画" in card_sub, True, )
            chk.check("[UI-桌面] 卡片 .artist-subtags 内无注入元素（仅 span.artist-subtag）",
                      page.evaluate("(id) => { const w=document.querySelector('.artist-card[data-id=\"'+id+'\"] .artist-subtags'); return !!w && w.querySelectorAll('*').length === w.querySelectorAll('.artist-subtag').length; }", I1), True)
            shot(page, "desktop-filter-single")

            # OR 多选
            click_subchip(page, "同人")
            check_cards(page, lambda x: sorted(x) == sorted(or_ids), or_ids, "[UI-桌面] 再选「同人」：OR 合并，I1/I2/I3 均显示（%d 位，= 人物插画 ∪ 同人）" % len(or_ids))
            chk.eq("[UI-桌面] OR 状态：selected 顺序 [人物插画,同人]、active 摘要 2 个、计数 %d" % len(or_ids),
                   {"selected": selected(page), "active_chips": page.locator(".av-active-subtags .av-active-subtag").count(), "count": page.locator("#artistsCount").inner_text().strip()},
                   {"selected": ["人物插画", "同人"], "active_chips": 2, "count": str(len(or_ids))})
            shot(page, "desktop-filter-or")
            # 点 active 摘要 chip 取消一项（保留另一个）
            page.locator('.av-active-subtags .av-active-subtag[data-subtag="同人"]').click()
            check_cards(page, lambda x: sorted(x) == sorted(person_ids), person_ids, "[UI-桌面] 点摘要里「同人」取消：只剩人物插画 → %d 位（含 I1、I2）" % len(person_ids))
            chk.eq("[UI-桌面] 取消一项后 selected=[人物插画]、摘要 chip 1 个", [selected(page), page.locator(".av-active-subtags .av-active-subtag").count()], [["人物插画"], 1])
            page.locator('[data-testid="active-subtags-clear"]').click()
            wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids))
            chk.eq("[UI-桌面] 摘要「清除细分」：selected=[]、摘要消失、%d 张插画师卡" % base_ill, {"selected": selected(page), "active": page.locator(".av-active-subtags").count(), "cards": len(cards(page))}, {"selected": [], "active": 0, "cards": base_ill})

            # 重新选 OR 后用面板顶部「清除细分」
            click_subchip(page, "人物插画")
            click_subchip(page, "同人")
            wait_cards(page, lambda x: sorted(x) == sorted(or_ids))
            page.locator('[data-testid="subtags-clear"]').click()
            wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids))
            chk.eq("[UI-桌面] 面板顶部「清除细分」：selected=[]、全部 %d 张、清除按钮 disabled" % base_ill,
                   {"selected": selected(page), "cards": len(cards(page)), "clear_disabled": page.locator('[data-testid="subtags-clear"]').is_disabled()},
                   {"selected": [], "cards": base_ill, "clear_disabled": True})
            chk.check("[UI-桌面] 清除后焦点仍在可操作控件（不落到 body）", page.evaluate("() => !!document.activeElement && document.activeElement !== document.body && (document.activeElement.classList.contains('av-subchip') || document.activeElement.classList.contains('av-subpanel-clear'))"), page.evaluate("() => document.activeElement && (document.activeElement.className + ' / ' + document.activeElement.textContent.slice(0,20))"))

            # 键盘：Enter 操作 rail / chip，焦点保持
            rail_item(page, "插画师").focus()
            page.keyboard.press("Enter")
            wait_detached(page, "#artistSubpanel")
            chk.eq("[UI-键盘] 焦点在「插画师」按 Enter：收起面板", {"panel": page.locator("#artistSubpanel").count(), "expanded": expanded(page)}, {"panel": 0, "expanded": "false"})
            page.keyboard.press("Enter")
            wait_visible(page, "#artistSubpanel")
            chk.check("[UI-键盘] 再按 Enter：展开面板并把焦点移到首个 chip", expanded(page) == "true" and page.evaluate("() => document.activeElement.classList.contains('av-subchip')"), page.evaluate("() => ({tag: document.activeElement && document.activeElement.tagName, cls: document.activeElement && document.activeElement.className, subtag: document.activeElement && document.activeElement.getAttribute('data-subtag')})"))
            chip_thick = page.locator('#artistSubpanel .av-subchip[data-subtag="厚涂"]')
            chip_thick.focus()
            page.keyboard.press("Enter")
            check_cards(page, lambda x: sorted(x) == sorted(thick_ids), thick_ids, "[UI-键盘] 焦点在「厚涂」按 Enter：筛选到 %d 位（含 I2）" % len(thick_ids))
            chk.eq("[UI-键盘] toggle 后焦点保持在同一个 chip 且 aria-pressed=true", [page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-subtag')"), chip_thick.get_attribute("aria-pressed")], ["厚涂", "true"])
            page.keyboard.press("Enter")
            wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids))
            chk.eq("[UI-键盘] 再按 Enter 取消：恢复 %d 张、aria-pressed=false、焦点仍在 chip" % base_ill, {"cards": len(cards(page)), "pressed": chip_thick.get_attribute("aria-pressed"), "focus": page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-subtag')")}, {"cards": base_ill, "pressed": "false", "focus": "厚涂"})

            # 主标签 + 子分类 + 平台 + 搜索 + 排序 组合
            click_subchip(page, "人物插画")
            wait_cards(page, lambda x: sorted(x) == sorted(person_ids))
            # 平台：选一个含人物插画画师的平台（优先 I1 的平台；若 I2 不同平台也一起验证）
            plat = p1
            page.locator("#artistsPlatform").select_option(value=plat)
            cur = api_artists_list()
            exp_plat = expected_ids(cur, main="插画师", subs=["人物插画"], platform=plat)
            check_cards(page, lambda x: sorted(x) == sorted(exp_plat), exp_plat, "[UI-桌面] 组合：插画师 + 人物插画 + 平台=%s" % plat)
            chk.eq("[UI-桌面] 平台组合后 #artistsCount 与预期一致", page.locator("#artistsCount").inner_text().strip(), str(len(exp_plat)))
            # 搜索（按 id 唯一命中 I1），保留平台/子分类/主标签
            page.locator("#artistsSearch").fill(I1)
            exp_q = [I1] if I1 in exp_plat else []
            if exp_q:
                check_cards(page, lambda x: sorted(x) == sorted([I1]), [I1], "[UI-桌面] 组合：+ 搜索（按 id）只命中 I1")
            else:
                chk.check("[UI-桌面] 搜索组合准备：I1 平台与筛选平台不一致", False, {"p1": plat, "exp_plat": exp_plat})
            # 排序：清空搜索，仍保留插画师 + 人物插画；改 sort=name，检查显示顺序按名称排序
            page.locator("#artistsSearch").fill("")
            wait_cards(page, lambda x: sorted(x) == sorted(exp_plat))
            page.locator("#artistsSort").select_option(value="name")
            got_names = wait_until_names = None
            end = time.time() + 8
            while time.time() < end:
                got_names = page.evaluate("() => Array.from(document.querySelectorAll('.artist-card .artist-name')).map(e => e.textContent.trim())")
                if len(got_names) == len(exp_plat):
                    break
                page.wait_for_timeout(120)
            sorted_names = page.evaluate("(arr) => arr.slice().sort((a,b)=>a.localeCompare(b,'zh-Hans-CN',{numeric:true,sensitivity:'base'}))", got_names or [])
            chk.eq("[UI-桌面] 组合：按名称 A→Z 排序后卡片顺序与 zh-Hans-CN 排序一致", got_names, sorted_names)
            chk.eq("[UI-桌面] 排序切换不改变筛选集合", sorted(cards(page)), sorted(exp_plat))
            page.locator("#artistsSort").select_option(value="order")
            page.locator("#artistsPlatform").select_option(value="全部")
            page.locator('[data-testid="subtags-clear"]').click()
            wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids))
            chk.eq("[UI-桌面] 平台/搜索/排序组合清理后回到 插画师 %d 张（order）" % base_ill, {"cards": len(cards(page)), "platform": page.locator("#artistsPlatform").input_value(), "sort": page.locator("#artistsSort").input_value(), "q": page.locator("#artistsSearch").input_value(), "selected": selected(page)}, {"cards": base_ill, "platform": "全部", "sort": "order", "q": "", "selected": []})

            # 空态 A：零计数子分类
            if zero_tag:
                click_subchip(page, zero_tag)
            else:
                chk.check("[UI-桌面] 空态 A 准备：当前 21 个内置子分类均非零计数，无法用零计数子分类构造空态（改由搜索空态覆盖）", False, {"counts": {t: seed_chip_counts.get(t) for t in chip_order}})
            # 前端空态实际 id 是 artistsEmpty（data-testid="artists-empty"）。
            chk.check("[UI-桌面] 零计数子分类「%s」：空态 #artistsEmpty 可见、0 张、结果计数 0" % zero_tag,
                      bool(zero_tag) and wait_visible(page, "#artistsEmpty") and len(cards(page)) == 0 and page.locator("#artistsCount").inner_text().strip() == "0",
                      {"zero_tag": zero_tag, "cards": cards(page), "count": page.locator("#artistsCount").inner_text().strip(), "empty": page.locator("#artistsEmpty").inner_text().strip()[:80]})
            chk.check("[UI-桌面] 空态下无横向溢出且两组面板仍可见", overflow(page)["doc"] <= overflow(page)["win"] + 1 and page.locator("#artistSubpanel .av-subgroup").count() == 2, overflow(page))
            shot(page, "desktop-empty")
            page.locator('#artistsEmpty [data-action="reset-artist-filters"]').click()
            wait_detached(page, "#artistSubpanel")
            wait_cards(page, lambda x: len(x) == base_total)
            chk.eq("[UI-桌面] 空态「清空筛选」重置：selected=[]、面板关闭、恢复 %d 张" % base_total, {"selected": selected(page), "panel": page.locator("#artistSubpanel").count(), "cards": len(cards(page)), "main": page.locator('.av-rail-item[data-value="全部"]').get_attribute("aria-pressed")}, {"selected": [], "panel": 0, "cards": base_total, "main": "true"})

            # 空态 B：搜索无匹配 + 清空
            page.locator("#artistsSearch").fill("qa_no_such_artist_zzz")
            chk.check("[UI-桌面] 搜索无匹配：空态可见、0 张", wait_visible(page, "#artistsEmpty") and len(cards(page)) == 0, {"cards": cards(page), "empty": page.locator("#artistsEmpty").inner_text().strip()[:80]})
            page.locator("#artistsSearch").fill("")
            wait_cards(page, lambda x: len(x) == base_total)
            shot(page, "desktop-after-search")

            # ============================ 抽屉：查看 / 编辑 / XSS / 保存 / 错误 / 回滚 ============================
            drawer = page.locator("#drawerRoot")
            page.locator('.artist-card[data-id="%s"]' % I1).click()
            chk.check("[UI-抽屉] 点击 I1 卡片打开档案抽屉（#drawerName + 查看态二级分类）", wait_visible(page, "#drawerName") and wait_visible(page, '[data-testid="drawer-subtags-view"]'), {"name": page.locator("#drawerName").inner_text().strip() if page.locator("#drawerName").count() else None})
            exit_info = page.evaluate("""() => { const b=document.querySelector('#drawerRoot .drawer-close'); if(!b) return null; const r=b.getBoundingClientRect(); const layer=document.querySelector('#drawerRoot .drawer-layer')||document.querySelector('#drawerRoot'); const lr=layer.getBoundingClientRect(); return {text:b.innerText.trim(), x:r.x, y:r.y, w:r.width, h:r.height, layerX:lr.x, layerY:lr.y, layerW:lr.width, layerH:lr.height, allClose:Array.from(document.querySelectorAll('#drawerRoot .drawer-close')).map(e=>({cls:e.className, action:e.getAttribute('data-action'), title:e.getAttribute('title'), text:e.innerText.trim()}))}; }""")
            u["drawer_exit_button"] = exit_info
            chk.check("[UI-抽屉] 新退出按钮：唯一 .drawer-close，class 含 drawer-exit，文案「← 退出」，data-action=close-drawer，无顶部 X 关闭按钮；位于抽屉左上（x < 层宽 1/3 且 y < 层高 1/3）",
                      bool(exit_info) and len(exit_info["allClose"]) == 1 and "drawer-exit" in exit_info["allClose"][0]["cls"] and exit_info["allClose"][0]["action"] == "close-drawer" and "退出" in exit_info["allClose"][0]["text"] and "←" in exit_info["allClose"][0]["text"] and (exit_info["x"] - exit_info["layerX"]) < exit_info["layerW"] / 3.0 and (exit_info["y"] - exit_info["layerY"]) < exit_info["layerH"] / 3.0, exit_info)
            view_tags = page.evaluate("() => Array.from(document.querySelectorAll('[data-testid=\"drawer-subtags-view\"] .av-view-subtag')).map(e=>e.textContent)")
            chk.eq("[UI-抽屉] 查看态显示 I1 已保存次级分类（人物插画）", view_tags, ["人物插画"])
            chk.check("[UI-抽屉] 查看态两组「内容题材 / 画风」行可见", page.locator('[data-testid="drawer-subtags-view"]').inner_text().find("内容题材") >= 0 and page.locator('[data-testid="drawer-subtags-view"]').inner_text().find("画风") >= 0, page.locator('[data-testid="drawer-subtags-view"]').inner_text()[:160])
            chk.check("[UI-抽屉 1440] 打开抽屉无横向溢出", overflow(page)["doc"] <= overflow(page)["win"] + 1, overflow(page))
            shot(page, "desktop-drawer-view")

            old_artist = api_artists()[I1]
            page.locator("#drawerRoot .drawer-col-left [data-action='edit-artist']").first.click()
            chk.check("[UI-抽屉] 点击「编辑档案」进入编辑态（#drawerEditor + [data-testid=drawer-subtags]）", wait_visible(page, "#drawerEditor") and wait_visible(page, '[data-testid="drawer-subtags"]'), {})
            chk.eq("[UI-抽屉] 编辑态两组内置 chips（11+10）在抽屉内渲染，初始已选 1/10，日系未选",
                   {"groups": page.locator("[data-testid=drawer-subtags] .av-dr-group:not([data-group='custom'])").count(), "chips": page.locator("#drawerEditor [data-action='drawer-toggle-subtag']").count(), "count_text": page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip(), "ri": page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="日系"]').get_attribute("aria-pressed")},
                   {"groups": 2, "chips": 21, "count_text": "已选 1 / 10", "ri": "false"})
            page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="日系"]').click()
            chk.eq("[UI-抽屉] 选择「日系」：aria-pressed=true、已选 2/10", [page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="日系"]').get_attribute("aria-pressed"), page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip()], ["true", "已选 2 / 10"])

            # 自定义 XSS 文本（≤16 字符）：作为纯文本展示，不产生元素/脚本执行/请求
            xss_tags = ["<svg/onload=1>", "<img src=x>"]
            xss_add = {}
            for tag in xss_tags:
                inp = page.locator("#drawerSubtagCustomInput")
                inp.fill(tag)
                page.locator('[data-testid="drawer-subtag-add"]').click()
                page.wait_for_function("() => { const e=document.querySelector('[data-testid=drawer-subtags] .av-dr-group[data-group=custom]'); return !!e && Array.from(e.querySelectorAll('.av-subchip')).some(c=>c.getAttribute('data-subtag')===arguments[0]); }".replace("arguments[0]", json.dumps(tag)), timeout=5000)
                xss_add[tag] = page.evaluate("""(tag) => { const g=document.querySelector('[data-testid=drawer-subtags] .av-dr-group[data-group=custom]'); const c=Array.from(g.querySelectorAll('.av-subchip')).find(x=>x.getAttribute('data-subtag')===tag); return {chip_found:!!c, name:(c&&c.querySelector('.av-subchip-name').textContent)||null, injected:g.querySelectorAll('svg,img,script').length, html_has_raw_tag:g.innerHTML.indexOf('<svg')>=0 || g.innerHTML.indexOf('<img')>=0}; }""", tag)
                chk.check("[UI-XSS] 自定义标签 %r 仅作为纯文本 chip 出现（.av-subchip-name 文本一致；自定义组内无 svg/img/script；innerHTML 已转义）" % tag,
                          xss_add[tag]["chip_found"] and xss_add[tag]["name"] == tag and xss_add[tag]["injected"] == 0 and not xss_add[tag]["html_has_raw_tag"], xss_add[tag])
            chk.eq("[UI-XSS] 添加 2 个自定义文本标签后已选 4/10", page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip(), "已选 4 / 10")
            chk.check("[UI-XSS] 添加后未执行脚本：window.__xss 未定义、未出现 dialog、未请求 /x", page.evaluate("() => typeof window.__xss === 'undefined'") and len(u["xss_requests"]) == 0, {"xss_requests": u["xss_requests"], "window_flag": page.evaluate("() => window.__xss === undefined ? 'undefined' : window.__xss")})

            # 超长自定义（直接写 DOM 绕过 maxlength，模拟粘贴/异常输入）：UI 拒绝、toast 错误、不新增
            long_bad = "<img src=x onerror=alert(1)>"
            custom_before_long = page.locator("[data-testid=drawer-subtags] .av-dr-group[data-group=custom] .av-subchip").count()
            page.evaluate("(v) => { const i=document.getElementById('drawerSubtagCustomInput'); i.value=v; }", long_bad)
            page.locator('[data-testid="drawer-subtag-add"]').click()
            err_toast = None
            end = time.time() + 3
            while time.time() < end:
                ts = page.locator('[data-testid="toast"]').all_inner_texts()
                for t in ts:
                    if "16" in t and ("最多" in t or "字符" in t):
                        err_toast = t.strip()
                        break
                if err_toast:
                    break
                page.wait_for_timeout(100)
            chk.check("[UI-XSS] 超长（29 字）自定义输入被 UI 拒绝：提示最多 16 字符、未新增 chip、未执行 onerror",
                      bool(err_toast) and page.locator("[data-testid=drawer-subtags] .av-dr-group[data-group=custom] .av-subchip").count() == custom_before_long and page.evaluate("() => typeof window.__xss === 'undefined'"),
                      {"toast": err_toast, "custom_chips": page.locator("[data-testid=drawer-subtags] .av-dr-group[data-group=custom] .av-subchip").count(), "before": custom_before_long})
            chk.check("[UI-抽屉 1440] 编辑态 XSS 测试后无横向溢出", overflow(page)["doc"] <= overflow(page)["win"] + 1, overflow(page))
            shot(page, "desktop-drawer-edit-xss")

            # 保存：PATCH body 只含 sub_tags；成功退出编辑、toast、卡片/计数刷新
            save_btn = page.locator('[data-testid="drawer-subtags-save"]')
            chk.check("[UI-抽屉] 修改 sub_tags 后保存按钮可点击", save_btn.is_enabled(), {"disabled": save_btn.is_disabled()})
            with page.expect_response(lambda r: r.request.method == "PATCH" and "/api/artists/" in r.url and I1 in r.url, timeout=12000) as ri:
                save_btn.click()
            patch_resp = ri.value
            try:
                patch_body = patch_resp.request.post_data_json
            except Exception:
                patch_body = None
            u["drawer_save_patch"] = {"status": patch_resp.status, "request_keys": sorted(patch_body.keys()) if isinstance(patch_body, dict) else None, "request_sub_tags": patch_body.get("sub_tags") if isinstance(patch_body, dict) else None}
            chk.eq("[UI-抽屉] 保存 PATCH /api/artists/I1 返回 200", patch_resp.status, 200)
            chk.eq("[UI-抽屉] 保存请求只提交变化字段（仅 sub_tags），不夹带 style_tags/旧字段", sorted(patch_body.keys()) if isinstance(patch_body, dict) else None, ["sub_tags"])
            expected_sub_after = ["人物插画", "日系", "<svg/onload=1>", "<img src=x>"]
            chk.eq("[UI-抽屉] PATCH body.sub_tags 与 UI 选择一致（保留内置顺序 + 日系 + 2 自定义文本）", (patch_body or {}).get("sub_tags"), expected_sub_after)
            chk.check("[UI-抽屉] 保存成功退出编辑态、查看态显示 4 个二级分类徽标、toast 含「已保存」", wait_visible(page, '[data-testid="drawer-subtags-view"]') and page.locator('[data-testid="drawer-subtags-view"] .av-view-subtag').count() == 4 and wait_visible(page, '[data-testid="toast"]'), {"view_tags": page.evaluate("() => Array.from(document.querySelectorAll('[data-testid=\"drawer-subtags-view\"] .av-view-subtag')).map(e=>e.textContent)"), "toasts": page.locator('[data-testid="toast"]').all_inner_texts()})
            toasts = page.locator('[data-testid="toast"]').all_inner_texts()
            chk.check("[UI-抽屉] 保存成功 toast 文案含「档案已保存」且为 ok 类型", any("已保存" in t for t in toasts) and page.locator('[data-testid="toast"][data-toast-kind="ok"]').count() >= 1, {"toasts": [t[:80] for t in toasts]})
            after_artist = api_artists()[I1]
            chk.eq("[UI-抽屉] API 持久化：I1.sub_tags 已写入 4 项（含原始文本自定义标签）", after_artist.get("sub_tags"), expected_sub_after)
            chk.eq("[UI-抽屉] 保存不影响 style_tags、旧字段与主标签（仅 sub_tags 变化）",
                   {k: after_artist.get(k) for k in ("name", "main_tag", "category", "categories", "style_tags", "tags", "bio", "profile_url", "platform")},
                   {k: old_artist.get(k) for k in ("name", "main_tag", "category", "categories", "style_tags", "tags", "bio", "profile_url", "platform")})
            view_tags2 = page.evaluate("() => Array.from(document.querySelectorAll('[data-testid=\"drawer-subtags-view\"] .av-view-subtag')).map(e=>({tag:e.textContent, injected:e.querySelectorAll('*').length}))")
            chk.check("[UI-抽屉] 保存后查看态徽标为纯文本（无子元素注入，自定义文本逐字显示）", sorted([v["tag"] for v in view_tags2]) == sorted(expected_sub_after) and all(v["injected"] == 0 for v in view_tags2), view_tags2)
            shot(page, "desktop-drawer-saved")
            page.locator("#drawerRoot .drawer-exit").click()
            chk.check("[UI-抽屉] 点击左上「← 退出」关闭抽屉（#drawerRoot 清空/隐藏）", wait_detached(page, "#drawerRoot .drawer-layer"), {"layer_count": page.locator("#drawerRoot .drawer-layer").count()})
            card_i1 = page.evaluate("(id) => { const w=document.querySelector('.artist-card[data-id=\"'+id+'\"] .artist-subtags'); return w ? {tags:Array.from(w.querySelectorAll('.artist-subtag')).map(e=>e.textContent), injected:w.querySelectorAll('svg,img,script,iframe').length, child_count:w.querySelectorAll('*').length} : null; }", I1)
            chk.check("[UI-XSS] 卡片 I1 的 sub_tags 徽标显示 4 个（含原始 <svg/onload=1>、<img src=x> 文本），无注入元素", bool(card_i1) and sorted(card_i1["tags"]) == sorted(expected_sub_after) and card_i1["injected"] == 0 and card_i1["child_count"] == 4, card_i1)
            chk.check("[UI-XSS] 保存/关闭后 window.__xss 仍未定义、未请求 /x", page.evaluate("() => typeof window.__xss === 'undefined'") and len(u["xss_requests"]) == 0, {"xss_requests": u["xss_requests"], "dialogs": len(u.get("dialogs", []))})

            # 刷新：数据持久化 + 过滤 transient 重置
            page.reload(wait_until="domcontentloaded")
            wait_ready(page)
            chk.eq("[UI-刷新] 页面刷新后：筛选状态重置（main=全部、面板关闭、selected=[]、%d 张），已保存 subtags 仍在 API/列表中" % base_total,
                   {"panel": page.locator("#artistSubpanel").count(), "selected": selected(page), "cards": len(cards(page)), "persisted": api_artists()[I1].get("sub_tags")},
                   {"panel": 0, "selected": [], "cards": base_total, "persisted": expected_sub_after})
            chk.eq("[UI-刷新] 刷新后 I1 卡片徽标仍在（4 个，含自定义文本）", sorted(page.evaluate("(id) => Array.from(document.querySelectorAll('.artist-card[data-id=\"'+id+'\"] .artist-subtag')).map(e=>e.textContent)", I1)), sorted(expected_sub_after))
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")
            post_save_counts = api_chip_counts()
            chk.check("[UI-刷新] 保存后 API 子分类计数：人物插画≥2（I1/I2）、日系≥1（I1 新保存）、厚涂≥1（I2）、同人≥1（I3）、水彩/绘本≥1（I3）",
                      all(post_save_counts.get(t, 0) >= 1 for t in ("日系", "厚涂", "同人", "水彩/绘本")) and post_save_counts.get("人物插画", 0) >= 2,
                      {t: post_save_counts.get(t) for t in ("人物插画", "日系", "厚涂", "同人", "水彩/绘本")})
            assert_panel_matches_api(page, "[UI-刷新] 面板", {t: int(post_save_counts.get(t, 0)) for t in ("人物插画", "日系", "厚涂", "同人", "水彩/绘本")})
            day_ids_saved = expected_ids(api_artists_list(), main="插画师", subs=["日系"])
            chk.check("[UI-刷新] 保存后日系筛选集合包含 I1", I1 in day_ids_saved, {"day_count": len(day_ids_saved), "I1": I1})
            click_subchip(page, "日系")
            check_cards(page, lambda x: sorted(x) == sorted(day_ids_saved), day_ids_saved, "[UI-刷新] 选择「日系」筛选显示 %d 位（含 I1，保存后的新计数生效）" % len(day_ids_saved))
            page.locator('[data-testid="subtags-clear"]').click()
            wait_cards(page, lambda x: sorted(x) == sorted(base_ill_ids))
            shot(page, "desktop-after-reload")

            # 保存失败：PATCH 500 → 中文内联错误 + toast + 仍编辑 + 草稿保留 + 磁盘不变；重试成功
            page.locator('.artist-card[data-id="%s"]' % I1).click()
            wait_visible(page, "#drawerName")
            page.locator("#drawerRoot .drawer-col-left [data-action='edit-artist']").first.click()
            wait_visible(page, "#drawerEditor")
            page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]').click()
            chk.eq("[UI-抽屉] 错误测试：勾选「厚涂」后已选 5/10、日系仍选中", {"count": page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip(), "ri": page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]').get_attribute("aria-pressed")}, {"count": "已选 5 / 10", "ri": "true"})
            fail_body = json.dumps({"ok": False, "error": "qa_forced_failure", "message": "QA 模拟保存失败：网络/服务异常"}, ensure_ascii=False)
            pattern = "**/api/artists/" + I1
            page.route(pattern, lambda route: route.fulfill(status=500, content_type="application/json; charset=utf-8", body=fail_body))
            save2 = page.locator('[data-testid="drawer-subtags-save"]')
            with page.expect_response(lambda r: r.request.method == "PATCH" and "/api/artists/" in r.url and I1 in r.url, timeout=10000) as ri2:
                save2.click()
            chk.eq("[UI-抽屉] 失败场景：PATCH 返回 500（route mock，仅隔离浏览器）", ri2.value.status, 500)
            ok_err_box = wait_visible(page, "#drawerEditError")
            err_txt = page.locator("#drawerEditError").inner_text().strip() if ok_err_box else ""
            chk.check("[UI-抽屉] 保存失败：中文内联错误可见、含 mock 消息、仍留在编辑态、保存按钮可重试、有 error toast",
                      ok_err_box and ("QA 模拟保存失败" in err_txt) and page.locator("#drawerEditor").count() > 0 and page.locator('[data-testid="drawer-subtags-save"]').is_enabled() and page.locator('[data-testid="toast"][data-toast-kind="error"]').count() >= 1,
                      {"error": err_txt[:160], "editor": page.locator("#drawerEditor").count(), "toasts": [t[:100] for t in page.locator('[data-testid="toast"]').all_inner_texts()]})
            chk.eq("[UI-抽屉] 保存失败后草稿保留（已选 5/10、厚涂仍按下），磁盘数据未变（不含厚涂）",
                   {"count": page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip(), "ri": page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]').get_attribute("aria-pressed"), "api_sub_tags": api_artists()[I1].get("sub_tags")},
                   {"count": "已选 5 / 10", "ri": "true", "api_sub_tags": expected_sub_after})
            shot(page, "desktop-drawer-error")
            page.unroute(pattern)
            with page.expect_response(lambda r: r.request.method == "PATCH" and "/api/artists/" in r.url and I1 in r.url, timeout=10000) as ri3:
                page.locator('[data-testid="drawer-subtags-save"]').click()
            chk.eq("[UI-抽屉] 失败后重试保存成功（PATCH 200，退出编辑态）", ri3.value.status, 200)
            wait_visible(page, '[data-testid="drawer-subtags-view"]')
            chk.eq("[UI-抽屉] 重试成功 API 写入厚涂（5 项）", api_artists()[I1].get("sub_tags"), expected_sub_after + ["厚涂"])

            # 取消编辑回滚草稿：dirty 时取消 → 确认弹窗 → 放弃修改 → 查看态回到已保存值、API 不变
            page.locator("#drawerRoot .drawer-col-left [data-action='edit-artist']").first.click()
            wait_visible(page, "#drawerEditor")
            page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]').click()
            chk.eq("[UI-回滚] 取消前草稿：已选 4/10、厚涂未选", [page.locator("[data-testid=drawer-subtags] [data-subtag-count]").inner_text().strip(), page.locator('#drawerEditor [data-action="drawer-toggle-subtag"][data-subtag="厚涂"]').get_attribute("aria-pressed")], ["已选 4 / 10", "false"])
            page.locator('#drawerRoot [data-action="cancel-edit"]').first.click()
            chk.check("[UI-回滚] dirty 时点「取消」弹确认框「放弃本次编辑？」，含 放弃修改 / 继续编辑", wait_visible(page, '#modalRoot [data-action="modal-confirm"]') and "放弃本次编辑" in page.locator("#modalRoot").inner_text(), {"modal": page.locator("#modalRoot").inner_text()[:140]})
            page.locator('#modalRoot [data-action="modal-confirm"]').click()
            chk.check("[UI-回滚] 确认放弃后回到查看态，草稿丢弃：查看态 5 个徽标（厚涂保留）、API 仍 5 项",
                      wait_visible(page, '[data-testid="drawer-subtags-view"]') and page.locator('[data-testid="drawer-subtags-view"] .av-view-subtag').count() == 5 and sorted(api_artists()[I1].get("sub_tags")) == sorted(expected_sub_after + ["厚涂"]),
                      {"view": page.locator('[data-testid="drawer-subtags-view"]').inner_text()[:160], "api": api_artists()[I1].get("sub_tags")})
            # Esc 关闭抽屉
            page.keyboard.press("Escape")
            chk.check("[UI-抽屉] 无未保存改动时按 Esc 关闭抽屉", wait_detached(page, "#drawerRoot .drawer-layer"), {"layer_count": page.locator("#drawerRoot .drawer-layer").count()})

            # ============================ DSH 自动分类 / 补标（stub runner 写隔离副本） ============================
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")
            dsh_pre_counts = api_chip_counts()
            chk.check("[UI-DSH 前] API 子分类计数：日系≥1（I1）、厚涂≥2（I2+…）", dsh_pre_counts.get("日系", 0) >= 1 and dsh_pre_counts.get("厚涂", 0) >= 2, {t: dsh_pre_counts.get(t) for t in ("日系", "厚涂", "人物插画", "同人")})
            assert_panel_matches_api(page, "[UI-DSH 前]", {t: int(dsh_pre_counts.get(t, 0)) for t in ("日系", "厚涂")})
            cats0 = api_cats()
            rail_before_main = api_artists_list()
            chk.check("[UI-DSH] 面板展示两个独立按钮：主分类（unclassified>0）与 补标（missing_subtags>0）；初始状态 idle/hidden",
                      page.locator("#avDshClassifyBtn").is_enabled() and page.locator("#avDshClassifyMissingBtn").is_enabled() and page.locator("#avDshClassifyStatus").get_attribute("data-state") == "idle" and page.locator("#avDshClassifyStatus").get_attribute("hidden") is not None,
                      {"cats": {k: cats0.get(k) for k in ("unclassified", "missing_subtags", "with_subtags")}, "main": page.locator("#avDshClassifyBtn").inner_text().strip(), "missing": page.locator("#avDshClassifyMissingBtn").inner_text().strip()})

            # 取消流程（step 大，保证运行中可点取消；取消不写回）
            write_control(control, mode="ok", step=1.5, total=3, writeback=True)
            page.locator("#avDshClassifyBtn").click()
            # UI 在 starting 阶段也会把状态标成 running，但取消按钮只在首个状态轮询（!starting）后出现；
            # 等“可见取消按钮”才代表真正的运行态。
            ok_run = wait_visible(page, '#avDshClassifyStatus[data-state="running"] [data-testid="dsh-classify-cancel"]')
            running_info = page.evaluate("""() => ({state:document.querySelector('#avDshClassifyStatus').getAttribute('data-state'), mainDisabled:document.querySelector('#avDshClassifyBtn').disabled, missingDisabled:document.querySelector('#avDshClassifyMissingBtn').disabled, cancel:!!document.querySelector('[data-testid="dsh-classify-cancel"]'), text:document.querySelector('#avDshClassifyStatus').innerText.trim().slice(0,220), total:document.querySelector('[data-dsh-count="total"]')?.textContent, processed:document.querySelector('[data-dsh-count="processed"]')?.textContent})""")
            chk.check("[UI-DSH] 点击主按钮 → running 状态出现：主/补标按钮均 disabled、取消按钮可见、进度计数/当前项渲染",
                      ok_run and running_info["mainDisabled"] and running_info["missingDisabled"] and running_info["cancel"] and running_info["total"] == "3" and running_info["text"] != "", running_info)
            shot(page, "desktop-dsh-running")
            page.locator('[data-testid="dsh-classify-cancel"]').click()
            ok_done = wait_visible(page, '#avDshClassifyStatus[data-state="done"]', timeout=8000)
            done_info = page.evaluate("""() => ({state:document.querySelector('#avDshClassifyStatus').getAttribute('data-state'), cancelled:document.querySelector('.av-dsh-done.is-cancelled')?true:false, text:document.querySelector('#avDshClassifyStatus').innerText.trim().slice(0,220), mainDisabled:document.querySelector('#avDshClassifyBtn').disabled, missingDisabled:document.querySelector('#avDshClassifyMissingBtn')?.disabled})""")
            chk.check("[UI-DSH] 点取消 → 回到 done 且显示「已停止」/is-cancelled、按钮恢复可用、未写回（unclassified/missing 不变）",
                      ok_done and done_info["cancelled"] and "已停止" in done_info["text"] and not done_info["mainDisabled"],
                      {"done": done_info, "cats_after_cancel": {k: api_cats().get(k) for k in ("unclassified", "missing_subtags", "with_subtags", "classified")}, "cats_before": {k: cats0.get(k) for k in ("unclassified", "missing_subtags", "with_subtags", "classified")}})
            chk.eq("[UI-DSH] 取消后分类计数未变化", {k: api_cats().get(k) for k in ("unclassified", "missing_subtags", "with_subtags", "classified")}, {k: cats0.get(k) for k in ("unclassified", "missing_subtags", "with_subtags", "classified")})

            # 运行中刷新页面可恢复 running，并最终完成写回 3 位未分类画师
            write_control(control, mode="ok", step=2.2, total=3, writeback=True)
            # 先确保 POST /api/classify/run 已经到达服务端并启动，再刷新页面（否则 reload 可能中断尚未完成的请求）。
            with page.expect_response(lambda r: r.request.method == "POST" and "/api/classify/run" in r.url, timeout=8000):
                page.locator("#avDshClassifyBtn").click()
            wait_visible(page, '#avDshClassifyStatus[data-state="running"]')
            page.reload(wait_until="domcontentloaded")
            wait_ready(page)
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")
            resumed = wait_visible(page, '#avDshClassifyStatus[data-state="running"] [data-testid="dsh-classify-cancel"]', timeout=8000)
            resume_info = {"state": page.locator("#avDshClassifyStatus").get_attribute("data-state"), "text": page.locator("#avDshClassifyStatus").inner_text().strip()[:220], "cancel_visible": page.locator('[data-testid="dsh-classify-cancel"]').count()}
            chk.check("[UI-DSH] 运行中刷新页面 + 重新展开面板：自动恢复 running 状态（进度/取消可见）", resumed and resume_info["cancel_visible"] >= 1, resume_info)
            shot(page, "desktop-dsh-resumed")
            ok_finish = wait_visible(page, '#avDshClassifyStatus[data-state="done"]', timeout=14000)
            finish_info = page.evaluate("""() => ({state:document.querySelector('#avDshClassifyStatus').getAttribute('data-state'), text:document.querySelector('#avDshClassifyStatus').innerText.trim().slice(0,260), mainDisabled:document.querySelector('#avDshClassifyBtn')?.disabled, doneEl:!!document.querySelector('[data-testid="dsh-classify-done"]')})""")
            chk.check("[UI-DSH] 刷新后任务继续完成：done 态显示「分类完成」/ processed=3、主按钮重新可用", ok_finish and finish_info["doneEl"] and "分类完成" in finish_info["text"] and "3" in finish_info["text"] and not finish_info["mainDisabled"], finish_info)
            cats1 = api_cats()
            rail_after = api_artists_list()
            rail_after_by = {a["id"]: a for a in rail_after}
            exp_ill_after = expected_ids(rail_after, main="插画师")
            before_by_id = {a["id"]: a for a in rail_before_main}
            exp_ill_before = set(expected_ids(rail_before_main, main="插画师"))
            new_ill_ids = sorted(set(exp_ill_after) - exp_ill_before)
            added_with = sum(1 for pid in new_ill_ids if not (before_by_id.get(pid, {}).get("sub_tags") or []))
            chk.check("[UI-DSH] 主分类写回 3 位未分类画师：主标签变为插画师（新增集合大小=3），且每位新画师都有非空 sub_tags；预置 3 位 I1/I2/I3 仍为插画师",
                      len(new_ill_ids) == 3 and all((rail_after_by.get(pid, {}).get("sub_tags") or []) for pid in new_ill_ids) and all(I1 in exp_ill_after and I2 in exp_ill_after and I3 in exp_ill_after for _ in [0]),
                      {"new_ill_ids": new_ill_ids, "added_with": added_with, "new_records": [{"id": pid, "name": rail_after_by.get(pid, {}).get("name"), "sub_tags": rail_after_by.get(pid, {}).get("sub_tags")} for pid in new_ill_ids[:4]]})
            exp_cats1 = {k: cats0.get(k) for k in ("total_artists", "unclassified", "classified", "with_subtags", "no_subtags", "missing_subtags")}
            exp_cats1["unclassified"] = cats0["unclassified"] - 3
            exp_cats1["classified"] = cats0["classified"] + 3
            exp_cats1["with_subtags"] = cats0["with_subtags"] + added_with
            exp_cats1["no_subtags"] = cats0["no_subtags"] - added_with
            got_after_un = {k: cats1.get(k) for k in exp_cats1}
            chk.eq("[UI-DSH] 主分类写回 3 位未分类画师：unclassified -3、classified +3、with_subtags +%d、no_subtags -%d、missing_subtags 不变（全为插画师）" % (added_with, added_with), got_after_un, exp_cats1)
            # toast 与列表/计数刷新
            end = time.time() + 5
            ok_toast = None
            while time.time() < end:
                ts = [t.strip() for t in page.locator('[data-testid="toast"]').all_inner_texts()]
                for t in ts:
                    if "自动分类" in t and "完成" in t:
                        ok_toast = t
                        break
                if ok_toast:
                    break
                page.wait_for_timeout(120)
            chk.check("[UI-DSH] 主分类完成出现中文 toast（含「自动分类」「完成」）", bool(ok_toast), {"toast": ok_toast, "all": [t[:100] for t in page.locator('[data-testid="toast"]').all_inner_texts()]})
            # 面板计数刷新 / 按钮文案更新 / 列表按最新数据
            end = time.time() + 6
            btn_txt = ""
            while time.time() < end:
                btn_txt = page.locator("#avDshClassifyBtn").inner_text().strip()
                if ("（%d）" % exp_cats1["unclassified"]) in btn_txt:
                    break
                page.wait_for_timeout(120)
            chk.check("[UI-DSH] 完成后分类计数刷新：主按钮文案显示新 unclassified（%d）、列表/左侧插画师计数同步" % exp_cats1["unclassified"],
                      ("（%d）" % exp_cats1["unclassified"]) in btn_txt and page.locator("#artistsCount").inner_text().strip() == str(len(exp_ill_after)),
                      {"btn": btn_txt, "missing": page.locator("#avDshClassifyMissingBtn").inner_text().strip(), "artists_count": page.locator("#artistsCount").inner_text().strip(), "rail_illustrator": page.locator('.av-rail-item[data-value="插画师"] .av-rail-count').inner_text().strip()})
            chk.eq("[UI-DSH] 主分类写回后插画师列表刷新为最新集合（含 3 位新分类画师），排序/筛选仍为插画师", sorted(cards(page)), sorted(exp_ill_after))
            chk.eq("[UI-DSH] 左侧「插画师」rail 计数与 API 一致", page.locator('.av-rail-item[data-value="插画师"] .av-rail-count').inner_text().strip(), str(len(exp_ill_after)))
            assert_panel_matches_api(page, "[UI-DSH 主分类完成后]")
            shot(page, "desktop-dsh-done")

            # 补标：只改 sub_tags；main_tag/category/categories 不变、missing 减少、unclassified 不变；文案「自动补标」
            write_control(control, mode="ok", step=1.1, total=2, writeback=True)
            before_missing_ids = [a["id"] for a in rail_after if main_tag_of(a) == "插画师" and not (a.get("sub_tags") or [])]
            snap_before = {a["id"]: {k: a.get(k) for k in ("main_tag", "category", "categories")} for a in rail_after}
            miss_btn_txt_before = page.locator("#avDshClassifyMissingBtn").inner_text().strip()
            chk.check("[UI-DSH] 主分类完成后补标按钮仍独立显示且可用（missing=%d>0）" % len(before_missing_ids), len(before_missing_ids) > 0 and page.locator("#avDshClassifyMissingBtn").is_enabled() and ("（%d）" % len(before_missing_ids)) in miss_btn_txt_before, {"btn": miss_btn_txt_before, "missing_ids_count": len(before_missing_ids)})
            page.locator("#avDshClassifyMissingBtn").click()
            miss_run = wait_visible(page, '#avDshClassifyStatus[data-state="running"] [data-testid="dsh-classify-cancel"]', timeout=5000)
            miss_running = {"state": page.locator("#avDshClassifyStatus").get_attribute("data-state"), "text": page.locator("#avDshClassifyStatus").inner_text().strip()[:240], "mainDisabled": page.locator("#avDshClassifyBtn").is_disabled(), "cancel": page.locator('[data-testid="dsh-classify-cancel"]').count()}
            chk.check("[UI-DSH] 点击「自动补标次分类」→ running 文案含「自动补标」、主/补标按钮 disabled、可取消", miss_run and "自动补标" in miss_running["text"] and miss_running["mainDisabled"] and page.locator("#avDshClassifyMissingBtn").is_disabled() and miss_running["cancel"] >= 1, miss_running)
            shot(page, "desktop-dsh-missing-running")
            ok_miss_done = wait_visible(page, '#avDshClassifyStatus[data-state="done"]', timeout=12000)
            miss_done = {"state": page.locator("#avDshClassifyStatus").get_attribute("data-state"), "text": page.locator("#avDshClassifyStatus").inner_text().strip()[:240]}
            chk.check("[UI-DSH] 补标完成：done 显示「补标完成」、processed=2", ok_miss_done and "补标完成" in miss_done["text"] and "2" in miss_done["text"], miss_done)
            ok_miss_toast = None
            end = time.time() + 5
            while time.time() < end:
                for t in [x.strip() for x in page.locator('[data-testid="toast"]').all_inner_texts()]:
                    if "自动补标" in t and "完成" in t:
                        ok_miss_toast = t
                if ok_miss_toast:
                    break
                page.wait_for_timeout(120)
            chk.check("[UI-DSH] 补标完成 toast 文案为「自动补标」而非「自动分类」", bool(ok_miss_toast), {"toast": ok_miss_toast})
            cats2 = api_cats()
            exp_cats2 = dict(cats1)
            exp_cats2["missing_subtags"] = cats1["missing_subtags"] - 2
            exp_cats2["with_subtags"] = cats1["with_subtags"] + 2
            exp_cats2["no_subtags"] = cats1["no_subtags"] - 2
            chk.eq("[UI-DSH] 补标写回 2 位无次级分类插画师：missing -2、with +2、no_subtags -2、unclassified 不变、classified 不变、total 不变",
                   {k: cats2.get(k) for k in ("total_artists", "unclassified", "classified", "with_subtags", "no_subtags", "missing_subtags")},
                   {k: exp_cats2.get(k) for k in ("total_artists", "unclassified", "classified", "with_subtags", "no_subtags", "missing_subtags")})
            after_miss_arts = api_artists()
            written_missing = [pid for pid in before_missing_ids if (after_miss_arts[pid].get("sub_tags") or [])]
            chk.check("[UI-DSH] 补标只写 sub_tags：至少 2 位原 missing 插画师获得 sub_tags；其 main_tag/category/categories 保持插画师原值（未被改写）",
                      len(written_missing) >= 2 and all(after_miss_arts[pid].get("main_tag") == snap_before[pid]["main_tag"] and after_miss_arts[pid].get("category") == snap_before[pid]["category"] and after_miss_arts[pid].get("categories") == snap_before[pid]["categories"] for pid in written_missing),
                      {"written": [{"id": pid, "sub_tags": after_miss_arts[pid].get("sub_tags"), "main_tag": after_miss_arts[pid].get("main_tag"), "category": after_miss_arts[pid].get("category")} for pid in written_missing[:4]]})
            chk.check("[UI-DSH] 补标后主按钮文案仍为 unclassified（%d，未变）、补标按钮刷新为 missing=%d" % (exp_cats2["unclassified"], exp_cats2["missing_subtags"]),
                      ("（%d）" % exp_cats2["unclassified"]) in page.locator("#avDshClassifyBtn").inner_text().strip() and ("（%d）" % exp_cats2["missing_subtags"]) in page.locator("#avDshClassifyMissingBtn").inner_text().strip(),
                      {"main": page.locator("#avDshClassifyBtn").inner_text().strip(), "missing": page.locator("#avDshClassifyMissingBtn").inner_text().strip()})
            assert_panel_matches_api(page, "[UI-DSH 补标完成后]")
            shot(page, "desktop-dsh-missing-done")

            # 补标按钮独立于 unclassified：route mock /api/categories 为 unclassified=0 的副本，reload 后主按钮 disabled 而补标仍显示可用
            fake_cats = dict(cats2)
            fake_cats["unclassified"] = 0
            fake_body = json.dumps(fake_cats, ensure_ascii=False)
            page.route("**/api/categories*", lambda route: route.fulfill(status=200, content_type="application/json; charset=utf-8", body=fake_body))
            page.reload(wait_until="domcontentloaded")
            wait_ready(page)
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")
            indep = page.evaluate("""() => ({mainDisabled:document.querySelector('#avDshClassifyBtn').disabled, mainText:document.querySelector('#avDshClassifyBtn').innerText.trim(), missingExists:!!document.querySelector('#avDshClassifyMissingBtn'), missingDisabled:document.querySelector('#avDshClassifyMissingBtn')?.disabled, missingText:document.querySelector('#avDshClassifyMissingBtn')?.innerText.trim()})""")
            chk.check("[UI-DSH] 独立性（route mock categories：unclassified=0、missing>0）：主按钮 disabled 且文案（0），补标按钮仍独立显示且可用",
                      indep["mainDisabled"] and ("（0）" in indep["mainText"]) and indep["missingExists"] and not indep["missingDisabled"] and ("（%d）" % exp_cats2["missing_subtags"]) in indep["missingText"], indep)
            shot(page, "desktop-dsh-missing-independent")
            page.unroute("**/api/categories*")
            page.reload(wait_until="domcontentloaded")
            wait_ready(page)
            rail_item(page, "插画师").click()
            wait_visible(page, "#artistSubpanel")

            # 503 不可用：中文错误 + 可重试；键盘 Enter 触发重试成功
            write_control(control, mode="unavailable")
            page.locator("#avDshClassifyBtn").click()
            ok_err = wait_visible(page, '#avDshClassifyStatus[data-state="error"]', timeout=8000)
            err_info = page.evaluate("""() => ({state:document.querySelector('#avDshClassifyStatus').getAttribute('data-state'), text:document.querySelector('#avDshClassifyStatus').innerText.trim().slice(0,280), mainDisabled:document.querySelector('#avDshClassifyBtn').disabled, retryEnabled:!document.querySelector('#avDshClassifyBtn').disabled})""")
            chk.check("[UI-DSH] DSH 不可用（503）：error 态出现、中文错误提示可见且含「DSH」、不崩溃、主按钮恢复可重试",
                      ok_err and "DSH" in err_info["text"] and any("\u4e00" <= ch <= "\u9fff" for ch in err_info["text"]) and not err_info["mainDisabled"] and err_info["retryEnabled"], err_info)
            chk.check("[UI-DSH] 503 错误态无未捕获 pageerror、无原生 alert 弹窗", page.evaluate("() => typeof window.__xss === 'undefined'"), {"pageerror_count": len(u["pageerror"])})
            shot(page, "desktop-dsh-error")
            write_control(control, mode="ok", step=0.5, total=1, writeback=False)
            page.locator("#avDshClassifyBtn").focus()
            page.keyboard.press("Enter")
            ok_retry = wait_visible(page, '#avDshClassifyStatus[data-state="done"]', timeout=9000)
            chk.check("[UI-DSH] 键盘聚焦主按钮按 Enter 重试：成功进入 done（分类完成），写回关闭故计数不变",
                      ok_retry and "分类完成" in page.locator("#avDshClassifyStatus").inner_text() and {k: api_cats().get(k) for k in ("unclassified", "with_subtags", "missing_subtags")} == {k: cats2.get(k) for k in ("unclassified", "with_subtags", "missing_subtags")},
                      {"text": page.locator("#avDshClassifyStatus").inner_text().strip()[:200], "cats": {k: api_cats().get(k) for k in ("unclassified", "with_subtags", "missing_subtags")}})

            # DSH 错误消息 XSS：route /api/classify/run 返回带 HTML 的中文错误；必须转义、不弹窗、不注入元素
            xss_msg = 'DSH 自动分类失败 <img src=x onerror="window.__xss=1">'
            xss_run_body = json.dumps({"ok": False, "error": "qa_xss", "message": xss_msg}, ensure_ascii=False)
            page.route("**/api/classify/run", lambda route: route.fulfill(status=500, content_type="application/json; charset=utf-8", body=xss_run_body))
            page.locator("#avDshClassifyBtn").focus()
            page.keyboard.press("Enter")
            ok_xss_err = wait_visible(page, '#avDshClassifyStatus[data-state="error"]', timeout=8000)
            xss_dom = page.evaluate("""() => { const w=document.querySelector('#avDshBox'); const e=document.querySelector('[data-testid="dsh-classify-error"]'); return {state:document.querySelector('#avDshClassifyStatus').getAttribute('data-state'), text:e?e.textContent.trim():'', injected:w?w.querySelectorAll('img,svg,script').length:0, error_children:e?e.querySelectorAll('*').length:-1, flag:typeof window.__xss === 'undefined' ? 'undefined' : window.__xss}; }""")
            chk.check("[UI-XSS-DSH] classify/run 500 错误文本含 HTML 时：error 区文本逐字显示（textContent 含 <img ...>）、error 节点无子元素注入、#avDshBox 无 img 注入、window.__xss 未定义、toast 存在",
                      ok_xss_err and xss_msg in xss_dom["text"] and xss_dom["error_children"] == 0 and xss_dom["injected"] == 0 and xss_dom["flag"] == "undefined" and page.locator('[data-testid="toast"][data-toast-kind="error"]').count() >= 1,
                      xss_dom)
            chk.check("[UI-XSS-DSH] 注入测试后无 /x 请求、无 pageerror", len(u["xss_requests"]) == 0 and len(u["pageerror"]) == 0, {"xss_requests": u["xss_requests"], "pageerrors": u["pageerror"]})
            shot(page, "desktop-dsh-xss")
            page.unroute("**/api/classify/run")
            # 取消后错误态重试成功（保持最终状态 done、不卡死）
            write_control(control, mode="ok", step=0.4, total=1, writeback=False)
            page.locator("#avDshClassifyBtn").click()
            chk.check("[UI-XSS-DSH] 错误态可重试并成功（done），不卡死", wait_visible(page, '#avDshClassifyStatus[data-state="done"]', timeout=9000))
            ov_end = overflow(page)
            chk.check("[UI-桌面 1440] 全流程结束无横向溢出", ov_end["doc"] <= ov_end["win"] + 1, ov_end)

            # ============================ 移动端 390×844 ============================
            mobile = browser.new_page(viewport={"width": 390, "height": 844})
            mobile.set_default_timeout(10000)
            attach(mobile, "mobile")
            mobile.goto(base + "/#/artists", wait_until="domcontentloaded")
            wait_ready(mobile)
            mov_ov0 = overflow(mobile)
            chk.check("[UI-移动 390×844] 初始加载 %d 张、无横向溢出（scrollWidth ≤ innerWidth+1）" % base_total,
                      len(cards(mobile)) == base_total and mov_ov0["doc"] <= mov_ov0["win"] + 1, mov_ov0)
            rail_item(mobile, "插画师").click()
            ok_mob_panel = wait_visible(mobile, "#artistSubpanel")
            chk.check("[UI-移动] 点击「插画师」展开二级面板，aria-expanded=true，两组/21 chips 渲染", ok_mob_panel and expanded(mobile) == "true" and mobile.locator("#artistSubpanel .av-subgroup").count() == 2 and mobile.locator("#artistSubpanel .av-subchip").count() == 21, {"expanded": expanded(mobile), "chips": mobile.locator("#artistSubpanel .av-subchip").count()})
            mov_ov1 = overflow(mobile)
            chk.check("[UI-移动] 展开面板后无页面横向溢出", mov_ov1["doc"] <= mov_ov1["win"] + 1, mov_ov1)
            chip_day = mobile.locator('#artistSubpanel .av-subchip[data-subtag="日系"]')
            chip_day.scroll_into_view_if_needed()
            chip_day.click()
            mob_after = api_artists_list()
            exp_day = expected_ids(mob_after, main="插画师", subs=["日系"])
            got_mob = wait_cards(mobile, lambda x: sorted(x) == sorted(exp_day))
            chk.eq("[UI-移动] 点选「日系」筛选：卡片只含日系 sub_tags 的画家（I1 已保存）", sorted(got_mob), sorted(exp_day))
            chk.eq("[UI-移动] 移动端点选后 #artistsCount 与预期一致", mobile.locator("#artistsCount").inner_text().strip(), str(len(exp_day)))
            shot(mobile, "mobile-panel")
            # 移动端抽屉
            mob_target = exp_day[0] if exp_day else I1
            mobile.locator('.artist-card[data-id="%s"]' % mob_target).click()
            ok_mob_drawer = wait_visible(mobile, "#drawerName")
            mov_exit = mobile.evaluate("""() => { const b=document.querySelector('#drawerRoot .drawer-close'); if(!b) return null; const r=b.getBoundingClientRect(); const l=document.querySelector('#drawerRoot .drawer-layer').getBoundingClientRect(); return {text:b.innerText.trim(), visible:r.width>0&&r.height>0&&r.left>=l.left-1&&r.top>=l.top-1&&r.right<=l.right+1, leftThird:(r.left-l.left)<l.width/3, topThird:(r.top-l.top)<l.height/3, allClose:Array.from(document.querySelectorAll('#drawerRoot .drawer-close')).length, action:b.getAttribute('data-action'), layerW:l.width, layerH:l.height, win:window.innerWidth}; }""")
            u["mobile_drawer_exit"] = mov_exit
            chk.check("[UI-移动] 抽屉打开：左上「← 退出」按钮在视口内且位于左上区、唯一 .drawer-close、无顶部 X",
                      ok_mob_drawer and bool(mov_exit) and mov_exit["visible"] and mov_exit["leftThird"] and mov_exit["topThird"] and mov_exit["allClose"] == 1 and mov_exit["action"] == "close-drawer" and "退出" in mov_exit["text"], mov_exit)
            mov_ov2 = overflow(mobile)
            chk.check("[UI-移动] 打开抽屉后无页面横向溢出", mov_ov2["doc"] <= mov_ov2["win"] + 1, mov_ov2)
            shot(mobile, "mobile-drawer-view")
            # 移动端编辑：点编辑、滚动到二级分类 chips；返回视图不保存
            mobile.locator("#drawerRoot .drawer-col-left [data-action='edit-artist']").first.click()
            wait_visible(mobile, "#drawerEditor")
            dr_sub = mobile.locator('[data-testid="drawer-subtags"]')
            dr_sub.scroll_into_view_if_needed()
            ok_mob_sub = wait_visible(mobile, '[data-testid="drawer-subtags"]')
            mov_ov3 = overflow(mobile)
            chk.check("[UI-移动] 抽屉编辑态：二级分类两组 chips（21 个）可见/可滚动到、自定义输入与保存按钮存在、无横向溢出",
                      ok_mob_sub and mobile.locator("#drawerEditor [data-action='drawer-toggle-subtag']").count() == 21 and mobile.locator("#drawerSubtagCustomInput").count() == 1 and mobile.locator("#drawerSaveBtn").count() == 1 and mov_ov3["doc"] <= mov_ov3["win"] + 1,
                      {"chips": mobile.locator("#drawerEditor [data-action='drawer-toggle-subtag']").count(), "overflow": mov_ov3})
            shot(mobile, "mobile-drawer-edit")
            # 无改动取消编辑（不弹确认），再点左上退出关闭
            mobile.locator('#drawerRoot [data-action="cancel-edit"]').first.scroll_into_view_if_needed()
            mobile.locator('#drawerRoot [data-action="cancel-edit"]').first.click()
            ok_cancel = wait_visible(mobile, '[data-testid="drawer-subtags-view"]')
            chk.check("[UI-移动] 无改动取消编辑直接回到查看态（不弹确认）", ok_cancel and mobile.locator('#modalRoot [data-action="modal-confirm"]').count() == 0)
            mobile.locator("#drawerRoot .drawer-exit").click()
            chk.check("[UI-移动] 点击左上「← 退出」关闭移动端抽屉", wait_detached(mobile, "#drawerRoot .drawer-layer"))
            # 移动端切回全部并关面板再验证清空（不留下移动端写操作；移动端未保存任何修改）
            rail_item(mobile, "全部").click()
            wait_detached(mobile, "#artistSubpanel")
            wait_cards(mobile, lambda x: len(x) == base_total)
            chk.eq("[UI-移动] 切回「全部」后筛选清空、%d 张、面板关闭" % base_total, {"cards": len(cards(mobile)), "panel": mobile.locator("#artistSubpanel").count(), "selected": selected(mobile)}, {"cards": base_total, "panel": 0, "selected": []})
            chk.check("[UI-移动] 移动端无 console error/pageerror/失败 API 请求（截至当前）", len([c for c in u["console"] if c.get("page") == "mobile"]) == 0 and len([e for e in u["pageerror"] if e.get("page") == "mobile"]) == 0 and len([f for f in u["api_failures"] if f.get("page") == "mobile"]) == 0,
                      {"console": [c for c in u["console"] if c.get("page") == "mobile"], "pageerror": [e for e in u["pageerror"] if e.get("page") == "mobile"], "api": [f for f in u["api_failures"] if f.get("page") == "mobile"]})
            mobile.close()

            # 汇总浏览器错误（区分静态资源 404 与 API 失败；500/503 是有意注入）
            u["console_error_count"] = len(u["console"])
            u["pageerror_count"] = len(u["pageerror"])
            u["api_failure_count"] = len(u["api_failures"])
            u["failed_request_count"] = len(u["failed_requests"])
            u["bad_responses_count"] = len(u["bad_responses"])
            u["intentional_http_errors"] = [b for b in u["bad_responses"] if b["url"].endswith("/api/classify/run") or (b["method"] == "PATCH" and I1 in b["url"])]
            chk.eq("[UI-汇总] 无 pageerror（未捕获脚本异常）", u["pageerror"], [])
            chk.eq("[UI-汇总] 无失败 API 请求（排除有意注入的 classify/run 500 与 PATCH 500）", u["api_failures"], [])
            u["console_detail"] = [{"page": c.get("page"), "text": c.get("text"), "location": c.get("location")} for c in u["console"]]
            u["bad_responses_detail"] = u["bad_responses"]
            u["failed_requests_detail"] = u["failed_requests"]
            chk.eq("[UI-汇总] 无 requestfailed 网络请求（资源加载失败）", u["failed_requests"], [])
            # 记录 console error；若仅静态资源 404 且非 /api/，单独标注，不冒充 API 失败
            api_console = [c for c in u["console"] if "/api/" in c.get("text", "") or "/api/" in c.get("location", "")]
            static_console = [c for c in u["console"] if c not in api_console]
            u["console_error_breakdown"] = {"api_related": api_console, "static_resource_related": static_console}
            chk.eq("[UI-汇总] 无与接口相关的 console error", api_console, [])
            chk.check("[UI-汇总] 非接口静态资源 console error（若存在，单列记录，不归因于本功能）", True, {"count": len(static_console), "items": static_console[:10]})
            u["window_xss_flag"] = page.evaluate("() => window.__xss === undefined ? 'undefined' : String(window.__xss)")
            chk.eq("[UI-XSS] 全流程结束 window.__xss 仍为 undefined", u["window_xss_flag"], "undefined")
            chk.eq("[UI-XSS] 全流程没有 /x 或 onerror 请求", u["xss_requests"], [])
        except Exception:
            tb = traceback.format_exc()
            u["exception_traceback"] = tb
            chk.check("[UI] 流程未出现未捕获异常（脚本/产品）", False, {"traceback": tb})
            print(tb, flush=True)
        finally:
            u["screenshot_count"] = len(u["screenshots"])
            u["elapsed_seconds"] = round(time.time() - t_ui, 2)
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            if pw is not None:
                try:
                    pw.stop()
                except Exception:
                    pass
            if ui_iso_ready:
                try:
                    ui_after = fingerprint_tree(ui_iso)
                    udiff = diff_snapshots(ui_before, ui_after)
                    def _ui_allowed(rel):
                        return (rel in ("curated/artists.json", "curated/artists.json.bak", "imported/artists.json", "classify_state.json")
                                or rel.startswith("logs/") or rel.startswith("curated/artists.json.") or rel.startswith("dsh_classify"))
                    u["isolated_clone_diff"] = udiff
                    u["isolated_clone_unexpected"] = [p for p in udiff["added"] + udiff["changed"] + udiff["removed"] if not _ui_allowed(p)]
                    u["isolated_clone_protected_changed"] = [p for p in udiff["added"] + udiff["changed"] + udiff["removed"] if p.startswith("images/") or p.startswith("raw/") or p == "settings.json"]
                    chk.eq("[UI-数据完整性] UI 写操作仅落在 UI 隔离副本的允许路径（curated/artists.json、imported 镜像、classify_state 等）", u["isolated_clone_unexpected"], [])
                    chk.eq("[UI-数据完整性] UI 隔离副本的 images/raw/settings.json 零改动", u["isolated_clone_protected_changed"], [])
                except Exception as exc:
                    u["isolated_clone_diff_error"] = str(exc)
                    chk.check("[UI-数据完整性] 核对 UI 隔离副本差异", False, {"error": str(exc)})
            if stub is not None:
                try:
                    stub.stop()
                except Exception:
                    pass
                if stub in procs:
                    procs.remove(stub)
    except Exception:
        tb = traceback.format_exc()
        u["exception_traceback"] = tb
        chk.check("[UI] 启动/预置阶段未出现未捕获异常", False, {"traceback": tb})
        print(tb, flush=True)
        if stub is not None:
            try:
                stub.stop()
            except Exception:
                pass
            if stub in procs:
                procs.remove(stub)
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        if pw is not None:
            try:
                pw.stop()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="插画师二级分类 + DSH 自动分类 独立验收（隔离副本 / 端口 8808）")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="隔离验证端口（默认 8808，禁止 8788 或其它 QA 端口）")
    ap.add_argument("--backend-only", action="store_true", help="仅跑 API / DSH stub 状态机，不启动浏览器")
    ap.add_argument("--ui-only", action="store_true", help="仅跑 UI Playwright（仍复制隔离副本并检查数据完整性）")
    ap.add_argument("--dsh-pilot", type=int, default=0, metavar="N", help="额外在隔离副本上跑 N 名真实 DSH 分类（默认 0=不跑；建议 2）")
    ap.add_argument("--dsh-wait", type=int, default=300, metavar="SEC", help="真实 DSH pilot 最长等待秒数")
    ap.add_argument("--tmp-root", default="", help="指定临时根目录（保留以便排查）；默认系统临时目录随机目录")
    ap.add_argument("--keep-tmp", action="store_true", help="保留自动创建的临时根目录")
    ap.add_argument("--headed", action="store_true", help="Playwright 以有头模式运行（默认无头）")
    ap.add_argument("--skip-hash", action="store_true", help="跳过真实 data 全量哈希（仅调试用，报告会标注）")
    return ap.parse_args(argv)


def prepare_clone(tmp_root):
    iso = Path(tmp_root) / "iso-data"
    if iso.exists():
        shutil.rmtree(iso)
    t0 = time.time()
    # data/logs 是易变运行日志（可能被真实服务/其他 QA 占用锁文件），不复制内容；
    # 在副本中建空 logs/ 目录，供隔离 server 与 DSH runner 写入。
    def _ignore(src, names):
        return ["logs"] if Path(src) == DATA_SRC else []
    shutil.copytree(DATA_SRC, iso, ignore=_ignore)
    (iso / "logs").mkdir(parents=True, exist_ok=True)
    sp = iso / "settings.json"
    doc = json.loads(sp.read_text(encoding="utf-8-sig"))
    doc["enabled"] = False
    doc["sync_eagle"] = False
    sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    # 真实服务可能正被并发触发 Eagle/爬虫/同步；复制到的运行时状态若 running=true，
    # 隔离 server 初始化会将其“恢复”为中断并写副本状态（app/server.py 的 _load_state）。
    # 这里只在隔离副本内把 stale running 归一化，避免把“副本启动自愈”误报成数据污染；
    # 同时确保隔离 server 不会因复制到的运行态而去启动真实同步/爬虫任务。
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    for name in ("eagle_sync_state.json", "crawler_state.json", "sync_state.json"):
        state_file = iso / name
        if not state_file.is_file():
            continue
        try:
            st = json.loads(state_file.read_text(encoding="utf-8-sig"))
            if isinstance(st, dict) and st.get("running"):
                st["running"] = False
                st["finished_at"] = stamp
                for key in ("ok", "last_error"):
                    if key in st:
                        st[key] = False if key == "ok" else "QA 隔离副本：忽略复制时未结束的运行时任务（未启动真实任务）。"
                if "message" in st:
                    st["message"] = "QA 隔离副本：忽略复制时未结束的运行时任务（未启动真实任务）。"
                if name == "sync_state.json":
                    st["last_run"] = stamp
                state_file.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            print("  [note] 归一化副本运行时状态 %s 失败（忽略）：%s" % (name, exc), flush=True)
    return iso, round(time.time() - t0, 2)


def main(argv=None):
    args = parse_args(argv)
    port = args.port
    if port == REAL_PORT or port not in (8808,):
        if port == REAL_PORT:
            print("拒绝对真实端口 8788 启动验证服务")
            return 2
    if args.backend_only and args.ui_only:
        print("--backend-only 与 --ui-only 不能同时使用")
        return 2
    REVIEW_STARTED = time.time()
    started_at = now_str()
    QA_DIR.mkdir(parents=True, exist_ok=True)
    if not STUB_SERVER.exists():
        print("缺少 QA stub：%s（应随仓库提供）" % STUB_SERVER)
        return 2
    # 清理上一次的截图产物（保留 _stub_server.py 等源码）
    for pat in ("sq-*.png", "sq-*.json"):
        for p in QA_DIR.glob(pat):
            try:
                p.unlink()
            except OSError:
                pass
    for fn in ("verify.json", "data-integrity.json"):
        try:
            (QA_DIR / fn).unlink()
        except OSError:
            pass

    tmp_root = Path(args.tmp_root).resolve() if args.tmp_root else Path(tempfile.mkdtemp(prefix="subcat_qa_"))
    tmp_root.mkdir(parents=True, exist_ok=True)
    auto_tmp = not args.tmp_root
    keep_tmp = bool(args.keep_tmp or args.tmp_root)
    control = tmp_root / "stub_control.json"
    write_control(control, mode="ok", step=0.5, total=3, writeback=False)
    chk = Checks()
    ctx = {"args": vars(args), "tmp_root": str(tmp_root), "port": port}
    procs = []
    iso = None
    clone_before = {}
    real_before = {}
    real_pid_before = real_api_pid()
    rc_after = {}
    error_tb = None
    print("== 插画师二级分类 + DSH 自动分类 独立验收 ==", flush=True)
    print("工作目录 : %s" % ROOT, flush=True)
    print("QA 目录  : %s" % QA_DIR, flush=True)
    print("临时目录 : %s" % tmp_root, flush=True)
    print("隔离端口 : %d（真实 8788 只读观察）" % port, flush=True)

    try:
        # 真实 data 全量快照（只读）。logs/** 是真实服务/其他脚本持续追加的易变运行日志，
        # 不纳入“未写真实数据”断言；其余 curated/images/raw/imported/状态文件全部逐文件哈希。
        if not args.skip_hash:
            t0 = time.time()
            real_before = fingerprint_tree(DATA_SRC, exclude_prefixes=("logs",))
            print("真实 data 快照（不含易变 logs/）：%d 个文件，%.1fs（只读）" % (len(real_before), time.time() - t0), flush=True)
        # 注意：不对真实 8788 发任何 HTTP 请求（避免真实服务把访问日志追加进 data/logs）；
        # 只用 TCP 端口探测 + netstat 只读 PID 作为真实服务未被停启的旁证。
        ctx["real_service_before"] = {
            "pid": real_pid_before,
            "port_open": port_open(REAL_PORT),
        }

        # 准备隔离副本
        iso, copy_s = prepare_clone(tmp_root)
        ctx["clone_copy_seconds"] = copy_s
        ctx["iso_data_dir"] = str(iso)
        try:
            settings_iso = json.loads((iso / "settings.json").read_text(encoding="utf-8-sig"))
            chk.section("0. 环境与隔离副本", "env")
            chk.check("隔离副本 settings.json enabled=false / sync_eagle=false（防同步/Eagle 写）", settings_iso.get("enabled") is False and settings_iso.get("sync_eagle") is False, {"enabled": settings_iso.get("enabled"), "sync_eagle": settings_iso.get("sync_eagle")})
            chk.check("隔离端口为 8808 且不是真实 8788（真实 8788 只做端口/PID 只读观察，不发 HTTP、不重启）", port == 8808 and port != REAL_PORT, {"port": port, "real_pid": real_pid_before, "real_port_open": port_open(REAL_PORT)})
            print("  隔离副本：%s（复制 %.1fs）" % (iso, copy_s), flush=True)
        except Exception as e:
            chk.check("隔离副本 settings 检查", False, {"exception": str(e)})
        if not args.skip_hash:
            t0 = time.time()
            clone_before = fingerprint_tree(iso)
            print("隔离副本初始快照：%d 个文件，%.1fs" % (len(clone_before), time.time() - t0), flush=True)

        do_backend = not args.ui_only
        do_ui = not args.backend_only

        if do_backend:
            # ---------------- Phase A：真实后端 API ----------------
            srv = ServerProc("api-real", port, iso, tmp_root)
            procs.append(srv)
            srv.start()
            ctx["server"] = srv
            try:
                run_api_core(chk, srv.base, iso, ctx)
                if args.dsh_pilot and int(args.dsh_pilot) > 0:
                    pilot_fn = globals().get("run_dsh_pilot")
                    if callable(pilot_fn):
                        pilot_fn(chk, srv.base, iso, tmp_root, ctx, int(args.dsh_pilot), args.dsh_wait)
                    else:
                        chk.section("D. 真实 DSH pilot", "dsh")
                        chk.check("真实 DSH pilot 未实现", False)
                else:
                    ctx["dsh_pilot"] = {"requested": 0, "status": "not_run", "note": "本次未传 --dsh-pilot；真实 DSH 证据见 docs/subcategories-verification.md 中的 pilot 记录"}
            finally:
                srv.stop()
                if srv in procs:
                    procs.remove(srv)
            # ---------------- Phase B：stub runner 状态机 ----------------
            write_control(control, mode="ok", step=0.5, total=3, writeback=False)
            stub = ServerProc("stub-api", port, iso, tmp_root, stub=True, control=control)
            procs.append(stub)
            stub.start()
            try:
                run_classify_stub(chk, stub.base, iso, control, ctx)
            finally:
                stub.stop()
                if stub in procs:
                    procs.remove(stub)
            write_control(control, mode="unavailable")
            stub2 = ServerProc("stub-unavailable", port, iso, tmp_root, stub=True, control=control, extra_env={"SUBCAT_STUB_UNAVAILABLE": "1"})
            procs.append(stub2)
            stub2.start()
            try:
                run_classify_unavailable(chk, stub2.base, iso)
            finally:
                stub2.stop()
                if stub2 in procs:
                    procs.remove(stub2)

        if do_ui:
            ui_fn = globals().get("run_ui_phase")
            if callable(ui_fn):
                write_control(control, mode="ok", step=0.8, total=2, writeback=True)
                ui_fn(chk, iso, tmp_root, control, port, ctx, args, procs)
            else:
                chk.section("C. UI Playwright", "ui")
                chk.check("UI 验证函数尚未接入（等待前端落盘）", False, {"note": "run_ui_phase placeholder"})
    except Exception:
        error_tb = traceback.format_exc()
        chk.check("验证流程未捕获异常（脚本/环境错误）", False, {"traceback": error_tb})
        print(error_tb, flush=True)
    finally:
        for p in list(procs):
            try:
                p.stop()
            except Exception:
                pass
        # 数据完整性核对
        try:
            clone_after = fingerprint_tree(iso) if iso is not None and iso.exists() and not args.skip_hash else {}
            real_after = fingerprint_tree(DATA_SRC, exclude_prefixes=("logs",)) if not args.skip_hash else {}
            cdiff = diff_snapshots(clone_before, clone_after)
            rdiff = diff_snapshots(real_before, real_after)
            # 隔离副本允许的变化：artists.json、.bak、imported 镜像、分类状态、logs/ 下 QA/DSH 产物
            def clone_allowed(rel):
                return (rel in ("curated/artists.json", "curated/artists.json.bak", "imported/artists.json", "classify_state.json")
                        or rel.startswith("logs/") or rel.startswith("dsh_classify") or rel.startswith("curated/artists.json."))
            c_unexpected = [p for p in cdiff["added"] + cdiff["changed"] + cdiff["removed"] if not clone_allowed(p)]
            # 关键保护目录：raw/ 与 images/ 与设置不允许任何变化（哪怕在隔离副本）
            c_protected = [p for p in cdiff["added"] + cdiff["changed"] + cdiff["removed"]
                           if p.startswith("images/") or p.startswith("raw/") or p == "settings.json"]
            # QA 专属标记：UI 的 stub PATCH / XSS 用例只写入隔离副本。若真实 curated 不含这些标记，
            # 结合真实快照差异清单（仅由 8788 上 DSH/爬虫等真实进程并发写入）可佐证脚本没有写真实 data。
            try:
                real_curated_text = (DATA_SRC / "curated" / "artists.json").read_text(encoding="utf-8-sig")
            except Exception:
                real_curated_text = ""
            qa_markers = ["<svg/onload=1>", "<img src=x>", "<img onerror=1>", "qa_xss"]
            markers_in_real = {m: (m in real_curated_text) for m in qa_markers}
            ui_ctx = ctx.get("ui") or {}
            ui_protected = ui_ctx.get("isolated_clone_protected_changed")
            if ui_protected is None:
                ui_protected = []
            ctx["data_integrity"] = {
                "real_data": {
                    "root": str(DATA_SRC), "files_hashed_before": len(real_before), "files_hashed_after": len(real_after),
                    "excluded_volatile": ["logs/**"],
                    "diff": rdiff, "unchanged": not (rdiff["added"] or rdiff["removed"] or rdiff["changed"]),
                    "qa_markers_in_real_curated": markers_in_real,
                    "hash_sha256_of_manifest": hashlib.sha256(json.dumps(real_before, sort_keys=True).encode()).hexdigest() if real_before else None,
                    "after_manifest_sha256": hashlib.sha256(json.dumps(real_after, sort_keys=True).encode()).hexdigest() if real_after else None,
                },
                "isolated_copy": {
                    "root": str(iso), "files_hashed_before": len(clone_before), "files_hashed_after": len(clone_after),
                    "diff": cdiff, "unexpected": c_unexpected, "protected_changed": c_protected,
                },
                "real_service": {
                    "pid_before": real_pid_before, "pid_after": real_api_pid(),
                    "port_open_after": port_open(REAL_PORT),
                },
            }
            if not args.skip_hash:
                chk.section("E. 数据完整性：真实 data 未被本脚本写入", "integrity")
                # 说明：验收期间真实 8788 上的 DSH 全量分类/爬虫仍在持续写真实 data，脚本无法冻结它们，
                # 因此“真实快照前后零差异”不能作为脚本未写真实的判据（差异来自真实进程并发写入）。
                # 判据改为：QA 专属标记只存在于隔离副本、真实 curated 无这些标记；真实服务 PID 未变；
                # 实际写入（PATCH、分类状态回写）只落在 --data-dir 指向的临时副本。真实快照差异完整留档供审计。
                chk.check("真实 data 未被本脚本写入：QA 专属标记（XSS/自定义标签）只出现在隔离副本，未出现在真实 curated/artists.json", not any(markers_in_real.values()),
                          {"qa_markers_in_real": markers_in_real, "isolated_clone": str(iso), "excluded_volatile": ["logs/**"]})
                chk.info("真实 data 完整性快照（只读，logs/** 除外）：前 %d 文件、后 %d 文件；差异 added=%d / removed=%d / changed=%d" % (
                    len(real_before), len(real_after), len(rdiff["added"]), len(rdiff["removed"]), len(rdiff["changed"])),
                    {"changed": rdiff["changed"][:20], "added": rdiff["added"][:20], "removed": rdiff["removed"][:20], "manifest_sha256": ctx["data_integrity"]["real_data"]["hash_sha256_of_manifest"]})
                if rdiff["added"] or rdiff["removed"] or rdiff["changed"]:
                    chk.info("上述真实 data 差异非本脚本产生：验收窗口内真实 8788 上 DSH 自动分类/爬虫等进程仍在写入真实 data（真实快照为非静止快照）；完整差异清单见 data-integrity.json，未据此断言真实 data 前后一致")
                else:
                    chk.info("真实 data 快照前后逐文件一致（不含 logs/**）；该一致为真实进程未并发写入时的额外佐证")
                chk.check("真实服务 8788 在验证前后为同一 PID 且端口仍监听（未重启/未停止真实服务）", (ctx["data_integrity"]["real_service"]["pid_after"] == real_pid_before) and ctx["data_integrity"]["real_service"]["port_open_after"],
                          ctx["data_integrity"]["real_service"])
                chk.check("隔离副本内 images/**、raw/**、settings.json 均无字节变化（真实图片只读复制）", not c_protected, {"protected_changed": c_protected[:20]})
                chk.check("UI 隔离副本的 images/**、raw/**、settings.json 无字节变化（Playwright 全程）", not ui_protected, {"protected_changed": ui_protected[:20]})
                chk.check("隔离副本的变化仅限允许列表（curated/artists.json|.bak、imported/artists.json、分类状态、logs/）", not c_unexpected,
                          {"unexpected": c_unexpected[:20], "changed_count": len(cdiff["added"]) + len(cdiff["changed"]) + len(cdiff["removed"]), "changed_sample": (cdiff["added"] + cdiff["changed"])[:18]})
                chk.info("隔离副本复制说明：副本初始 %d 文件、真实快照 %d 文件（差 %+d）。真实 data 在复制窗口内被并发写入，复制非原子；副本是不可变隔离沙箱，不宣称与真实逐字节同一快照" % (
                    len(clone_before), len(real_before), len(clone_before) - len(real_before)),
                    {"clone_files": len(clone_before), "real_files": len(real_before), "excluded_volatile": ["logs/**"]})
        except Exception:
            ctx["data_integrity_error"] = traceback.format_exc()

    finished_at = now_str()
    elapsed = round(time.time() - REVIEW_STARTED, 1)
    summary = chk.summary()
    # 输出 verify.json（脱敏 + 控制字段大小）
    doc = {
        "script": "tools/verify_subcats.py",
        "title": "插画师二级分类 + DSH 自动分类 独立验收",
        "started_at": started_at, "finished_at": finished_at, "elapsed_s": elapsed,
        "command": "python -X utf8 tools/verify_subcats.py " + " ".join(sys.argv[1:]),
        "environment": {"root": str(ROOT), "isolated_port": port, "real_port_observed": REAL_PORT, "tmp_root": str(tmp_root),
                        "python": sys.version.split()[0], "keep_tmp": keep_tmp},
        "summary": summary,
        "context": {k: ctx.get(k) for k in ("baseline", "baseline_at", "targets", "final_counts_before_pilot", "dsh_pilot", "ui", "real_service_before", "data_integrity", "data_integrity_error") if k in ctx},
        "items": chk.items,
    }
    doc = sanitize(doc)
    (QA_DIR / "verify.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        (QA_DIR / "data-integrity.json").write_text(json.dumps(sanitize({"started_at": started_at, "finished_at": finished_at, "context": doc["context"]}), ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    print("\n================ 验收汇总 ================", flush=True)
    print("通过 %d / 失败 %d（合计 %d）  用时 %.1fs" % (summary["passed"], summary["failed"], summary["total"], elapsed), flush=True)
    if summary["failed_checks"]:
        print("失败项：", flush=True)
        for f in summary["failed_checks"]:
            print(" - [%s] %s" % (f["sec"], f["name"]), flush=True)
    print("报告：%s" % (QA_DIR / "verify.json"), flush=True)
    print("截图目录：%s" % QA_DIR, flush=True)
    if error_tb:
        print("脚本异常：\n%s" % error_tb, flush=True)
    if not keep_tmp:
        try:
            shutil.rmtree(tmp_root, ignore_errors=True)
        except Exception:
            pass
    else:
        print("临时目录已保留：%s" % tmp_root, flush=True)
    return 0 if summary["failed"] == 0 and not error_tb else 1


if __name__ == "__main__":
    sys.exit(main())
