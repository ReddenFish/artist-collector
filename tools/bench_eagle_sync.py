#!/usr/bin/env python3
"""Eagle 同步提速基准：同一模拟 API 延迟下对比 HEAD（串行新增）与当前实现。

完全使用临时目录 + 本机随机端口 Fake Eagle HTTP 服务，不访问真实 Eagle，
不读写真实 data/eagle_state.json / curated / works。Fake 服务模拟真实接口形状：
  GET  /api/folder/list, /api/v2/library/info
  POST /api/v2/item/get|add|update, /api/v2/folder/create|update
每个请求按类型注入固定延迟（read/add/update），因此串行 vs 并发新增的
墙钟时间差可直接复现；结果同时记录 added/existing/updated/trashed 以验证等价性。

用法：
  python -X utf8 tools/bench_eagle_sync.py                # 默认 80 新增 + 30 旧条目
  python -X utf8 tools/bench_eagle_sync.py --items 120 --stale 40 --workers 4
  python -X utf8 tools/bench_eagle_sync.py --json-out data/logs/_t41_eagle_bench.json
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
LOGS = ROOT / "data" / "logs"
REAL_WORKS = ROOT / "data" / "crawler" / "works"
BASELINE = LOGS / "_eagle_sync_baseline.py"
ROOT_NAME = "画师收集器"
ROOT_ID = "BENCH_ROOT"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块：{path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class BenchHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A002
        pass

    def _send(self, status: int, payload) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _record(self, method: str, path: str, body=None) -> None:
        with self.server.lock:
            self.server.requests.append((method, path, copy.deepcopy(body)))

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        srv = self.server
        time.sleep(srv.delay_for("GET", path))
        self._record("GET", path)
        if path == "/api/folder/list":
            with srv.lock:
                tree = copy.deepcopy(srv.tree)
            self._send(200, {"status": "success", "data": tree})
            return
        if path == "/api/v2/library/info":
            self._send(200, {"status": "success", "data": {"path": srv.library}})
            return
        self._send(404, {"status": "error", "message": f"fake no route {path}"})

    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        srv = self.server
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            body = {}
        time.sleep(srv.delay_for("POST", path))
        self._record("POST", path, body)
        with srv.lock:
            if path == "/api/v2/item/get":
                limit = int(body.get("limit") or 1000)
                offset = int(body.get("offset") or 0)
                out = []
                for item in srv.items.values():
                    if item.get("isDeleted"):
                        continue
                    if "folders" in body:
                        wanted = [str(f) for f in (body.get("folders") or [])]
                        if not any(str(f) in wanted for f in (item.get("folders") or [])):
                            continue
                    elif str(item.get("id")) not in [str(i) for i in (body.get("ids") or [])]:
                        continue
                    out.append(copy.deepcopy(item))
                out = out[offset:offset + limit]
                self._send(200, {"status": "success", "data": out})
                return
            if path == "/api/v2/item/add":
                rec = copy.deepcopy(body)
                rec["url"] = rec.get("website") or rec.get("url") or ""
                rec.setdefault("tags", [])
                rec.setdefault("annotation", "")
                rec.setdefault("folders", [])
                rec["isDeleted"] = False
                srv.items[rec["id"]] = rec
                self._send(200, {"status": "success", "data": {"id": rec["id"]}})
                return
            if path == "/api/v2/item/update":
                iid = str(body.get("id") or "")
                rec = srv.items.setdefault(iid, {"id": iid, "isDeleted": False})
                rec.update(copy.deepcopy(body))
                self._send(200, {"status": "success", "data": {}})
                return
            if path in ("/api/v2/folder/create", "/api/folder/create"):
                parent = body.get("parent")
                fid = srv.next_folder()
                node = {
                    "id": fid, "name": body.get("name"), "parent": parent,
                    "description": body.get("description") or "",
                    "iconColor": body.get("iconColor") or body.get("icon_color") or "",
                    "children": [],
                }
                if parent:
                    srv.attach_node(node, str(parent))
                else:
                    srv.tree.append(node)
                self._send(200, {"status": "success", "data": {"id": fid}})
                return
            if path in ("/api/v2/folder/update", "/api/folder/update"):
                fid = str(body.get("id") or "")
                node = srv.find_node(srv.tree, fid)
                if node is None:
                    self._send(404, {"status": "error", "message": "folder not found"})
                    return
                for key in ("name", "description", "iconColor"):
                    if key in body:
                        node[key] = body[key]
                self._send(200, {"status": "success", "data": {}})
                return
        self._send(404, {"status": "error", "message": f"fake no route {path}"})


class BenchEagleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, read_delay: float, add_delay: float, update_delay: float, stale: int):
        super().__init__(("127.0.0.1", 0), BenchHandler)
        self.lock = threading.Lock()
        self.read_delay = read_delay
        self.add_delay = add_delay
        self.update_delay = update_delay
        self.tree = [{
            "id": ROOT_ID, "name": ROOT_NAME, "parent": None, "children": [],
            "description": "基准根目录", "iconColor": "blue",
        }]
        self.items = {
            f"shu_bench_old_{i:03d}": {
                "id": f"shu_bench_old_{i:03d}", "name": f"旧预览条目 {i:03d}",
                "folders": [ROOT_ID], "tags": ["旧预览"], "annotation": "",
                "url": "", "isDeleted": False,
            }
            for i in range(stale)
        }
        self.library = "H:\\\\Bench Eagle Library\\\\Main.library"
        self.requests = []
        self._folder_seq = 0
        self.base = f"http://127.0.0.1:{self.server_port}"

    def delay_for(self, method: str, path: str) -> float:
        if path == "/api/v2/item/add":
            return self.add_delay
        if path in ("/api/v2/item/update", "/api/folder/update", "/api/v2/folder/update"):
            return self.update_delay
        if path in ("/api/v2/folder/create", "/api/folder/create"):
            return self.add_delay
        return self.read_delay

    def next_folder(self) -> str:
        self._folder_seq += 1
        return f"BENCH_FOLDER_{self._folder_seq}"

    def attach_node(self, node, parent_id: str) -> bool:
        for n in self.tree:
            if str(n.get("id")) == parent_id:
                n.setdefault("children", []).append(node)
                return True
            if self._attach_under(n, parent_id, node):
                return True
        return False

    @staticmethod
    def _attach_under(n, parent_id: str, node) -> bool:
        for child in n.get("children") or []:
            if str(child.get("id")) == parent_id:
                child.setdefault("children", []).append(node)
                return True
            if BenchEagleServer._attach_under(child, parent_id, node):
                return True
        return False

    @staticmethod
    def find_node(nodes, fid: str):
        for n in nodes:
            if str(n.get("id")) == fid:
                return n
            found = BenchEagleServer.find_node(n.get("children") or [], fid)
            if found is not None:
                return found
        return None

    def counts(self) -> dict:
        with self.lock:
            c = Counter((m, p) for m, p, _ in self.requests)
        return {f"{m} {p}": n for (m, p), n in sorted(c.items())}


def _pick_source_works(mod, count: int):
    """取真实 crawler 作品对象作负载样本（只读）；图片路径仍指向真实小图。"""
    if not REAL_WORKS.is_dir():
        raise RuntimeError(f"缺少 crawler works 目录：{REAL_WORKS}")
    for path in sorted(REAL_WORKS.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        works = raw.get("works") or raw.get("items") or [] if isinstance(raw, dict) else raw
        usable = [w for w in works if isinstance(w, dict) and mod._work_image_path(w) is not None]
        if len(usable) >= count:
            return copy.deepcopy(usable[:count])
    raise RuntimeError(f"没有找到含 {count} 件本地图片的 crawler works 文件")


def prepare_case(mod, work_templates, case_dir: Path, state: dict) -> dict:
    work_dir = case_dir / "works"
    work_dir.mkdir(parents=True, exist_ok=True)
    for scope in ("bench_a", "bench_b"):
        (work_dir / f"{scope}.json").write_text(
            json.dumps({"works": work_templates}, ensure_ascii=False), encoding="utf-8",
        )
    curated = [
        {"id": "bench_a", "name": "基准画师A", "category": "插画师", "platform": "pixiv",
         "crawler_targets": ["pixiv"], "eagle_folder_id": ""},
        {"id": "bench_b", "name": "基准画师B", "category": "插画师", "platform": "pixiv",
         "crawler_targets": ["pixiv"], "eagle_folder_id": ""},
    ]
    curated_path = case_dir / "curated.json"
    curated_path.write_text(json.dumps(curated, ensure_ascii=False), encoding="utf-8")
    state_path = case_dir / "eagle_state.json"
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    return {"work_dir": work_dir, "curated": curated_path, "state": state_path}


def configure(mod, base: str, paths: dict) -> None:
    mod.EAGLE_BASE = base
    mod.CURATED_FILE = paths["curated"]
    mod.CRAWLED_WORKS_DIR = paths["work_dir"]
    mod.STATE_FILE = paths["state"]


def run_case(version: str, module_path: Path, workers, n_items: int, n_stale: int,
             read_delay: float, add_delay: float, update_delay: float, keep: bool) -> dict:
    mod = load_module(f"eagle_sync_{version}_{id(module_path)}", module_path)
    source = _pick_source_works(mod, n_items)
    case_dir = Path(tempfile.mkdtemp(prefix=f"_t41_bench_{version}_", dir=str(LOGS)))
    server = BenchEagleServer(read_delay, add_delay, update_delay, n_stale)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        paths = prepare_case(mod, source, case_dir, {
            "root_folder": ROOT_NAME, "root_folder_id": ROOT_ID,
            "library": server.library, "folders": [], "items_imported": 0,
        })
        configure(mod, server.base, paths)
        out = {"version": version, "workers": workers, "case_dir": str(case_dir)}
        phases = []
        for phase in ("first_run", "second_run"):
            before = server.counts()
            t0 = time.perf_counter()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                if version == "baseline":
                    state = mod.sync(dry_run=False, limit=None)
                else:
                    state = mod.sync(dry_run=False, limit=None, workers=workers)
            elapsed = time.perf_counter() - t0
            after = server.counts()
            delta = {k: after[k] - before.get(k, 0) for k in after if after[k] - before.get(k, 0)}
            phases.append({
                "phase": phase, "seconds": round(elapsed, 3),
                "state": {k: state.get(k) for k in (
                    "status", "items_imported", "folders", "added", "restored", "existing",
                    "updated", "trashed", "preview_removed", "failed", "extra_remaining",
                )},
                "folders_count": len(state.get("folders") or []),
                "api_calls": delta,
                "log_tail": buf.getvalue().splitlines()[-3:],
            })
        out["phases"] = phases
        out["api_counts_total"] = server.counts()
        out["final_items_live"] = sum(1 for v in server.items.values() if not v.get("isDeleted"))
        return out
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        if not keep:
            shutil.rmtree(case_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Eagle 同步串行基线 vs 并发新实现基准（Fake HTTP）")
    parser.add_argument("--items", type=int, default=80, help="每位画师新增作品数（共 2 位）")
    parser.add_argument("--stale", type=int, default=30, help="根内待回收旧条目数")
    parser.add_argument("--workers", type=int, default=4, help="新实现并发数")
    parser.add_argument("--read-delay", type=float, default=0.02)
    parser.add_argument("--add-delay", type=float, default=0.08)
    parser.add_argument("--update-delay", type=float, default=0.03)
    parser.add_argument("--baseline", default=str(BASELINE), help="HEAD 串行基线脚本路径")
    parser.add_argument("--skip-baseline", action="store_true")
    parser.add_argument("--keep", action="store_true", help="保留临时 case 目录（调试）")
    parser.add_argument("--json-out", default="", help="可选：结果 JSON 输出文件")
    args = parser.parse_args()
    if args.items < 1:
        parser.error("--items 必须 >= 1")
    baseline = run_case("baseline", Path(args.baseline), 1, args.items, args.stale,
                        args.read_delay, args.add_delay, args.update_delay, args.keep) \
        if not args.skip_baseline and Path(args.baseline).is_file() else None
    if baseline is None and not args.skip_baseline:
        print(f"[warn] 找不到基线 {args.baseline}；仅测新实现", file=sys.stderr)
    new = run_case("new", TOOLS / "eagle_sync.py", args.workers, args.items, args.stale,
                   args.read_delay, args.add_delay, args.update_delay, args.keep)
    result = {
        "model": {
            "transport": "loopback HTTP Fake Eagle (ThreadingHTTPServer)",
            "read_delay_s": args.read_delay, "add_delay_s": args.add_delay,
            "update_delay_s": args.update_delay, "items_per_artist": args.items,
            "artists": 2, "expected_items": args.items * 2, "stale_items": args.stale,
        },
        "baseline": baseline,
        "new": new,
    }
    if baseline is not None:
        b1, b2 = baseline["phases"]
        n1, n2 = new["phases"]
        result["comparison"] = {
            "first_run_speedup": round(b1["seconds"] / n1["seconds"], 2) if n1["seconds"] else None,
            "second_run_speedup": round(b2["seconds"] / n2["seconds"], 2) if n2["seconds"] else None,
            "baseline_first_seconds": b1["seconds"], "new_first_seconds": n1["seconds"],
            "baseline_second_seconds": b2["seconds"], "new_second_seconds": n2["seconds"],
            "states_match_first": b1["state"] == n1["state"],
            "states_match_second": b2["state"] == n2["state"],
            "state_first": b1["state"], "state_second": b2["state"],
        }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
