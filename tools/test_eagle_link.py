#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-7 验收测试：Eagle 已有文件夹关联 + 外部文件夹复用同步。

运行（仓库根）::

    python tools/test_eagle_link.py -v

安全约定：所有写操作（绑定/解绑/真实同步流程）都在临时 data 目录 + 进程内新建的
mock Eagle HTTP / 内存 fake 上执行；真实 Eagle 只发只读 GET /api/folder/list，
不修改真实 Eagle、真实 data、真实 state。真实 Eagle 不可用时该项自动 skip。
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"

from app import eagle_links as links  # noqa: E402
from tools import eagle_sync as sync  # noqa: E402

REAL_EAGLE = "http://127.0.0.1:41595"
REAL_DATA_DIR = REPO_ROOT / "data"

A1 = "pixiv_76999851"   # 木壴寸木壴寸（只在 curated / imported 都有 A2、A3）
A2 = "pixiv_14974070"   # dcy11011（curated + imported）
A3 = "pixiv_59269150"   # Siera🐱（curated + imported）
A4 = "pixiv_11111111"   # 共用后一位（仅 curated）
A5 = "pixiv_22222222"   # 按名兜底 / state 映射 EXT_OUT
A6 = "pixiv_33333333"   # 幽灵映射（eagle_folder_id 不存在）
A7 = "pixiv_44444444"   # 旧 state 兜底 EXT_NOROOT
IMP_ONLY = "pixiv_55555555"  # 仅在 imported 镜像


# ---------------------------------------------------------------------------
# 849 风格的 Eagle 文件夹树 fixture
# ---------------------------------------------------------------------------

def make_tree(total: int = 849) -> list:
    """生成正好 total 个节点的整库树（29 顶层 849 风格用 total=849）。

    关键节点：
      ROOT1 画师收集器 / 插画师 / ROOT_OLD_ART、ROOT_OLD_DCY
      EXT_TOP 按作者分类 / EXT_ART1、EXT_ART2、EXT_SHARED、EXT_EMPTY
      OTHER_TOP 其他作品 / EXT_NOROOT、EXT_OUT
      FILLER_TOP 素材库 / 大量填充
    """
    root_children = [
        {
            "id": "ROOT_CAT_ILL", "name": "插画师", "imageCount": 5, "descendantImageCount": 8,
            "children": [
                {"id": "ROOT_OLD_ART", "name": "木壴寸木壴寸", "imageCount": 3, "children": []},
                {"id": "ROOT_OLD_DCY", "name": "dcy11011", "children": []},
            ],
        },
        {"id": "ROOT_CAT_COS", "name": "Coser", "children": []},
    ]
    root = {"id": "ROOT1", "name": "画师收集器", "children": root_children}
    ext_children = [
        {
            "id": "EXT_ART1", "name": "【木壴寸】插画", "imageCount": 88, "descendantImageCount": 123,
            "children": [
                {"id": "EXT_ART1_CHILD", "name": "旧图", "imageCount": 17, "descendantImageCount": 17, "children": []},
            ],
        },
        {"id": "EXT_ART2", "name": "dcy作品", "descendantImageCount": 77, "children": []},
        {"id": "EXT_SHARED", "name": "共用画师夹", "imageCount": 999, "children": []},
        {"id": "EXT_EMPTY", "name": "空外部夹", "children": []},
    ]
    ext_top = {"id": "EXT_TOP", "name": "按作者分类", "children": ext_children}
    other_top = {
        "id": "OTHER_TOP", "name": "其他作品",
        "children": [
            {"id": "EXT_NOROOT", "name": "其他画师归档", "imageCount": 6, "children": []},
            {"id": "EXT_OUT", "name": "非预期收藏", "imageCount": 4, "children": []},
        ],
    }
    filler_top = {"id": "FILLER_TOP", "name": "素材库", "children": []}
    roots = [root, ext_top, other_top, filler_top]
    base_count = 5 + 6 + 3 + 1
    need = max(0, int(total) - base_count)
    for idx in range(need):
        filler_top["children"].append({"id": f"FILLER_{idx:04d}", "name": f"素材{idx:04d}", "children": []})
    return roots


def count_tree(roots) -> int:
    n = 0
    def walk(nodes):
        nonlocal n
        for node in nodes or []:
            if isinstance(node, dict) and node.get("id"):
                n += 1
                walk(node.get("children"))
    walk(roots)
    return n


def tree_without_app_root(total: int = 849) -> list:
    return [t for t in make_tree(total) if t.get("id") != "ROOT1"]


def _find(nodes, fid):
    for node in nodes or []:
        if isinstance(node, dict):
            if node.get("id") == fid:
                return node
            found = _find(node.get("children"), fid)
            if found is not None:
                return found
    return None


# ---------------------------------------------------------------------------
# 本地 mock Eagle HTTP 服务（只支持本测试需要的接口）
# ---------------------------------------------------------------------------

class MockEagleHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002 - 静音标准日志
        pass

    def _send(self, status: int, payload) -> None:
        raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        srv = self.server
        with srv.lock:
            srv.requests.append(("GET", path, None))
        if path == "/api/folder/list":
            if srv.fail_mode == "http":
                self._send(500, {"status": "error", "message": "mock 500"})
            elif srv.fail_mode == "status":
                self._send(200, {"status": "error", "message": "mock folder/list failure"})
            elif srv.fail_mode == "bad_json":
                self._send(200, b"{not-json")
            else:
                self._send(200, {"status": "success", "data": srv.tree})
            return
        if path == "/api/v2/library/info":
            self._send(200, {"status": "success", "data": {"path": srv.library}})
            return
        self._send(404, {"status": "error", "message": f"mock no route {path}"})

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        srv = self.server
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            body = {}
        with srv.lock:
            srv.requests.append(("POST", path, copy.deepcopy(body)))
        if path == "/api/v2/item/get":
            out = []
            for item in srv.items.values():
                if item.get("isDeleted"):
                    continue
                if "folders" in body:
                    wanted = [str(f) for f in (body.get("folders") or [])]
                    if any(str(f) in wanted for f in (item.get("folders") or [])):
                        out.append(copy.deepcopy(item))
                elif str(item.get("id")) in [str(i) for i in (body.get("ids") or [])]:
                    out.append(copy.deepcopy(item))
            self._send(200, {"status": "success", "data": out})
            return
        if path == "/api/v2/item/add":
            rec = copy.deepcopy(body)
            rec["url"] = rec.get("website") or rec.get("url") or ""
            rec.setdefault("tags", [])
            rec.setdefault("annotation", "")
            rec.setdefault("folders", [])
            srv.items[rec["id"]] = rec
            self._send(200, {"status": "success", "data": {"id": rec["id"]}})
            return
        if path == "/api/v2/item/update":
            rec = srv.items.setdefault(str(body.get("id")), {"id": body.get("id")})
            rec.update(copy.deepcopy(body))
            self._send(200, {"status": "success", "data": {}})
            return
        self._send(404, {"status": "error", "message": f"mock no route {path}"})


class MockEagleServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), MockEagleHandler)
        self.lock = threading.Lock()
        self.tree = make_tree(849)
        self.library = "H:\\Mock Eagle Library\\Main.library"
        self.requests: list = []
        self.items: dict = {}
        self.fail_mode = None
        self.base = f"http://127.0.0.1:{self.server_port}"

    def reset(self, tree=None, fail_mode=None, items=None):
        with self.lock:
            self.tree = copy.deepcopy(tree) if tree is not None else make_tree(849)
            self.fail_mode = fail_mode
            self.items = copy.deepcopy(items or {})
            self.requests = []
            self.library = "H:\\Mock Eagle Library\\Main.library"

    def reqs(self, method=None, path=None):
        with self.lock:
            out = list(self.requests)
        if method is not None:
            out = [r for r in out if r[0] == method]
        if path is not None:
            out = [r for r in out if r[1] == path]
        return out


# ---------------------------------------------------------------------------
# 临时 data 目录 fixture
# ---------------------------------------------------------------------------

def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _read_json(path: Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _old_state_folders() -> list:
    return [
        {"id": "MXQEJKTDUFJS7", "name": "插画师/木壴寸木壴寸", "count": 20, "artist_id": A1, "category": "插画师"},
        {"id": "MXQEV1VX99OWV", "name": "插画师/dcy11011", "count": 65, "artist_id": A2, "category": "插画师"},
        {"id": "MXTAA_STALE_SIERA", "name": "插画师/Siera🐱", "count": 60, "artist_id": A3, "category": "插画师"},
    ]


def make_link_data(tmp_root: Path) -> Path:
    """关联测试用 data 副本（结构与真实 data 一致：curated/imported/state + works）。"""
    data = tmp_root / "data"
    curated = {
        "meta": {"fixture": "eagle-links", "keep": True},
        "artists": [
            {"id": A1, "name": "木壴寸木壴寸", "category": "插画师", "eagle_folder_id": "EXT_ART1"},
            {"id": A2, "name": "dcy11011", "category": "插画师", "eagle_folder_id": "EXT_ART2"},
            {"id": A3, "name": "Siera🐱", "category": "插画师", "eagle_folder_id": "EXT_SHARED"},
            {"id": A4, "name": "共用后一位", "category": "插画师", "eagle_folder_id": "EXT_SHARED"},
            {"id": A5, "name": "按名兜底", "category": "插画师"},
            {"id": A6, "name": "幽灵映射", "category": "插画师", "eagle_folder_id": "MISSING_ID"},
            {"id": A7, "name": "旧state兜底", "category": "Coser", "eagle_folder_id": ""},
        ],
    }
    imported = {
        "meta": {"fixture": "imported-mirror", "keep": True},
        "artists": [
            {"id": A2, "name": "dcy11011", "category": "插画师", "eagle_folder_id": "MXQEV1VX99OWV"},
            {"id": A3, "name": "Siera🐱", "category": "插画师", "eagle_folder_id": ""},
            {"id": IMP_ONLY, "name": "仅在导入镜像", "category": "插画师", "eagle_folder_id": ""},
        ],
    }
    state = {
        "root_folder": "画师收集器",
        "root_folder_id": "ROOT1",
        "library": "H:\\Eagle Library\\Main Library.library",
        "folders": [
            {"id": "MXQEJKTDUFJS7", "name": "插画师/木壴寸木壴寸", "count": 20, "artist_id": A1, "category": "插画师"},
            {"id": "MXQEV1VX99OWV", "name": "插画师/dcy11011", "count": 65, "artist_id": A2, "category": "插画师"},
            {"id": "MXTAA_STALE_SIERA", "name": "插画师/Siera🐱", "count": 60, "artist_id": A3, "category": "插画师"},
            # 故意错位的旧 state 映射：EXT_ART2 在 curated 属于 A2，state 却写 A1。
            {"id": "EXT_ART2", "name": "旧映射错位", "count": 1, "artist_id": A1, "category": "插画师"},
            # 仅 state 映射、没有 curated eagle_folder_id 的已有文件夹。
            {"id": "EXT_OUT", "name": "其他作品/非预期收藏", "count": 4, "artist_id": A5, "category": "未分类"},
            {"id": "EXT_NOROOT", "name": "其他作品/其他画师归档", "count": 6, "artist_id": A7, "category": "Coser"},
            {"id": "EXT_UNKNOWN_OLD", "name": "已不存在的旧映射", "count": 9, "artist_id": "pixiv_99999999", "category": "插画师"},
        ],
        "items_imported": 145,
        "last_sync": "2026-12-18 00:00:00",
        "status": "ok",
        "message": "旧 state",
        "custom_key": {"keep": ["x", 1], "note": "保留我"},
    }
    _write_json(data / "curated" / "artists.json", curated)
    _write_json(data / "imported" / "artists.json", imported)
    _write_json(data / "eagle_state.json", state)
    # 供 count 兜底：crawler works 4 件（没有本地图片也足够计数）。
    _write_json(data / "crawler" / "works" / f"{A6}.json", [{"key": f"w{i}"} for i in range(4)])
    return data


def make_sync_data(tmp_root: Path, a1_folder: str, a2_folder: str) -> Path:
    """同步测试用临时 data：A1/A2 为爬虫画师（各 2 件完整作品），旧 state 含失效 MXQE 映射。"""
    data = tmp_root / "data"
    (data / "crawler" / "works").mkdir(parents=True, exist_ok=True)
    (tmp_root / "images").mkdir(parents=True, exist_ok=True)
    curated = {
        "artists": [
            {"id": A1, "name": "木壴寸木壴寸", "category": "插画师", "eagle_folder_id": a1_folder,
             "crawler_targets": {"pixiv": "76999851"}},
            {"id": A2, "name": "dcy11011", "category": "插画师", "eagle_folder_id": a2_folder,
             "crawler_targets": {"pixiv": "14974070"}},
        ],
    }
    _write_json(data / "curated" / "artists.json", curated)
    _write_json(data / "imported" / "artists.json", {"artists": []})
    for aid in (A1, A2):
        works = []
        for idx in range(2):
            img = tmp_root / "images" / f"{aid}_{idx}.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\nfake-" + aid.encode("utf-8") + str(idx).encode("ascii"))
            works.append({
                "key": f"w{idx}", "title": f"测试作品{idx}",
                "url": f"https://example.invalid/{aid}/{idx}",
                "tags": ["测试标签"], "image": str(img),
            })
        _write_json(data / "crawler" / "works" / f"{aid}.json", works)
    state = {
        "root_folder": "画师收集器",
        "root_folder_id": "MXQE7V5IIAEAC",
        "library": "H:\\Old Library\\Main.library",
        "folders": _old_state_folders() + [{"id": "OLD_EXTRA", "name": "旧/多余", "count": 1, "artist_id": "pixiv_old", "category": "插画师"}],
        "items_imported": 145,
        "last_sync": "2026-12-18 00:00:00",
        "status": "ok",
        "message": "旧 state",
        "custom_key": {"keep": ["x", 1], "note": "保留我"},
    }
    _write_json(data / "eagle_state.json", state)
    return data


@contextlib.contextmanager
def sync_env(data_dir: Path, base: str):
    """临时替换 eagle_sync 的路径/API 全局；退出时恢复，绝不影响真实 data/Eagle。"""
    state = data_dir / "eagle_state.json"
    old = (sync.STATE_FILE, sync.CURATED_FILE, sync.CRAWLED_WORKS_DIR, sync.EAGLE_BASE, sync.TRASH_SETTLE_SECONDS)
    sync.STATE_FILE = state
    sync.CURATED_FILE = data_dir / "curated" / "artists.json"
    sync.CRAWLED_WORKS_DIR = data_dir / "crawler" / "works"
    sync.EAGLE_BASE = base
    sync.TRASH_SETTLE_SECONDS = 0.0
    try:
        yield state
    finally:
        (sync.STATE_FILE, sync.CURATED_FILE, sync.CRAWLED_WORKS_DIR, sync.EAGLE_BASE, sync.TRASH_SETTLE_SECONDS) = old


def run_silent(fn, *args, **kwargs):
    """执行会打印计划的函数并收集 stdout，避免测试日志被 dry-run 大段 state 淹没。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args, **kwargs)
    return result, buf.getvalue()


# ---------------------------------------------------------------------------
# 内存 fake Eagle（用于完整真实同步流程，不经过 HTTP 写接口）
# ---------------------------------------------------------------------------

class FakeEagle:
    """模拟 eagle_sync.eagle_call：folder/list、library/info、item/get/add/update、folder/create。"""

    def __init__(self, tree, items=None):
        self.tree = copy.deepcopy(tree)
        self.items = copy.deepcopy(items or {})
        self.calls = []
        self.created = []
        self.library = "H:\\Mock Eagle Library\\Main.library"
        self._next_id = 0

    def __call__(self, method, path, payload=None, params=None, timeout=30.0, attempts=1, backoff=0.5):
        self.calls.append((method, path, copy.deepcopy(payload)))
        if method == "GET" and path == "/api/folder/list":
            return copy.deepcopy(self.tree)
        if method == "GET" and path == "/api/v2/library/info":
            return {"path": self.library}
        if method == "POST" and path == "/api/v2/item/get":
            payload = payload or {}
            if "folders" in payload:
                wanted = [str(f) for f in (payload.get("folders") or [])]
                return [
                    copy.deepcopy(it) for it in self.items.values()
                    if not it.get("isDeleted") and any(str(f) in wanted for f in (it.get("folders") or []))
                ]
            ids = [str(i) for i in (payload.get("ids") or [])]
            return [copy.deepcopy(self.items[i]) for i in ids if i in self.items and not self.items[i].get("isDeleted")]
        if method == "POST" and path == "/api/v2/item/add":
            rec = copy.deepcopy(payload)
            rec["url"] = rec.get("website") or rec.get("url") or ""
            rec.setdefault("tags", [])
            rec.setdefault("annotation", "")
            rec.setdefault("folders", [])
            self.items[rec["id"]] = rec
            return {"id": rec["id"]}
        if method == "POST" and path == "/api/v2/item/update":
            rec = self.items.setdefault(str((payload or {}).get("id")), {"id": (payload or {}).get("id")})
            rec.update(copy.deepcopy(payload))
            return {}
        if method == "POST" and path == "/api/v2/folder/create":
            self._next_id += 1
            fid = f"FAKE_FOLDER_{self._next_id}"
            payload = copy.deepcopy(payload or {})
            self.created.append({"id": fid, **payload})
            parent = payload.get("parent")
            node = {"id": fid, "name": payload.get("name"), "children": [], "parent": parent}
            if parent:
                # 只用于后续可能的重查：把新文件夹挂进当前树对应父节点。
                def attach(nodes, pid):
                    for n in nodes or []:
                        if n.get("id") == pid:
                            n.setdefault("children", []).append(node)
                            return True
                        if attach(n.get("children"), pid):
                            return True
                    return False
                attach(self.tree, parent)
            else:
                self.tree.append(node)
            return {"id": fid}
        raise AssertionError(f"unexpected Eagle API call: {method} {path} payload={payload!r}")


# ===========================================================================
# 1. list_folders：整树展平 / 根识别 / linked 匹配 / fallback
# ===========================================================================

class EagleLinksTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = MockEagleServer()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = cls.server.base

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.server.reset(make_tree(849))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = make_link_data(Path(self.tmp.name))

    def test_list_folders_flattens_full_tree_and_root_flags(self):
        res = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        self.assertTrue(res["available"])
        self.assertIsNone(res["error"])
        self.assertEqual(res["root_name"], "画师收集器")
        self.assertTrue(res["root_found"])
        self.assertEqual(res["root_folder_id"], "ROOT1")
        self.assertEqual(res["total"], 849)
        self.assertEqual(len(res["folders"]), 849)
        self.assertEqual(len({f["id"] for f in res["folders"]}), 849)
        by_id = {f["id"]: f for f in res["folders"]}
        self.assertEqual(count_tree(make_tree(849)), 849)

        root = by_id["ROOT1"]
        self.assertEqual(root["path"], "画师收集器")
        self.assertEqual(root["parent_id"], "")
        self.assertEqual(root["depth"], 0)
        self.assertTrue(root["in_root"])
        self.assertEqual(root["item_count"], 0)
        self.assertEqual(root["descendant_count"], 0)

        cat = by_id["ROOT_CAT_ILL"]
        self.assertEqual(cat["path"], "画师收集器/插画师")
        self.assertEqual(cat["parent_id"], "ROOT1")
        self.assertEqual(cat["depth"], 1)
        self.assertEqual(cat["item_count"], 5)
        self.assertEqual(cat["descendant_count"], 8)
        self.assertTrue(cat["in_root"])

        nested = by_id["ROOT_OLD_ART"]
        self.assertEqual(nested["path"], "画师收集器/插画师/木壴寸木壴寸")
        self.assertEqual(nested["parent_id"], "ROOT_CAT_ILL")
        self.assertEqual(nested["item_count"], 3)
        self.assertTrue(nested["in_root"])

        ext_top = by_id["EXT_TOP"]
        self.assertEqual(ext_top["path"], "按作者分类")
        self.assertEqual(ext_top["depth"], 0)
        self.assertFalse(ext_top["in_root"])

        art1 = by_id["EXT_ART1"]
        self.assertEqual(art1["path"], "按作者分类/【木壴寸】插画")
        self.assertEqual(art1["parent_id"], "EXT_TOP")
        self.assertEqual(art1["item_count"], 88)
        self.assertEqual(art1["descendant_count"], 123)
        self.assertFalse(art1["in_root"])
        self.assertEqual(by_id["EXT_ART1_CHILD"]["path"], "按作者分类/【木壴寸】插画/旧图")

        # 缺 imageCount / descendantImageCount 视为 0；descendant 单独存在时保留。
        art2 = by_id["EXT_ART2"]
        self.assertEqual(art2["item_count"], 0)
        self.assertEqual(art2["descendant_count"], 77)
        self.assertEqual(art2["path"], "按作者分类/dcy作品")
        self.assertEqual(by_id["EXT_EMPTY"]["item_count"], 0)
        self.assertEqual(by_id["EXT_EMPTY"]["descendant_count"], 0)

        # DFS 顺序 + 填充项（849 风格）完整保留。
        self.assertEqual(res["folders"][0]["id"], "ROOT1")
        self.assertIn("FILLER_0833", by_id)
        self.assertEqual(by_id["FILLER_0833"]["path"], "素材库/素材0833")
        self.assertEqual(by_id["FILLER_0833"]["depth"], 1)
        self.assertFalse(by_id["FILLER_0833"]["in_root"])
        self.assertEqual(len(self.server.reqs("GET", "/api/folder/list")), 1)

    def test_linked_mapping_curated_priority_over_state_and_first_artist_wins(self):
        res = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        by_id = {f["id"]: f for f in res["folders"]}
        # curated 显式绑定
        self.assertEqual(by_id["EXT_ART1"]["linked_artist_id"], A1)
        self.assertEqual(by_id["EXT_ART1"]["linked_artist_name"], "木壴寸木壴寸")
        # 同一文件夹被 A3、A4 两个 curated 画师关联：取 curated 顺序首个 A3。
        self.assertEqual(by_id["EXT_SHARED"]["linked_artist_id"], A3)
        self.assertEqual(by_id["EXT_SHARED"]["linked_artist_name"], "Siera🐱")
        # state 错位映射 EXT_ART2->A1 不得覆盖 curated 的 A2。
        self.assertEqual(by_id["EXT_ART2"]["linked_artist_id"], A2)
        self.assertEqual(by_id["EXT_ART2"]["linked_artist_name"], "dcy11011")
        # 仅 state 映射的文件夹：按 artist_id 匹配，名称仍取自 curated。
        self.assertEqual(by_id["EXT_OUT"]["linked_artist_id"], A5)
        self.assertEqual(by_id["EXT_OUT"]["linked_artist_name"], "按名兜底")
        self.assertEqual(by_id["EXT_NOROOT"]["linked_artist_id"], A7)
        self.assertEqual(by_id["EXT_NOROOT"]["linked_artist_name"], "旧state兜底")
        # 幽灵 eagle_folder_id（树中不存在）不产生关联；未关联字段为空串。
        self.assertEqual(by_id["EXT_EMPTY"]["linked_artist_id"], "")
        self.assertEqual(by_id["EXT_EMPTY"]["linked_artist_name"], "")
        self.assertEqual(by_id["ROOT_OLD_ART"]["linked_artist_id"], "")
        for fid in ("MISSING_ID", "MXQEJKTDUFJS7", "MXQEV1VX99OWV", "MXTAA_STALE_SIERA"):
            self.assertNotIn(fid, by_id)
        linked_ids = [f["linked_artist_id"] for f in res["folders"] if f["linked_artist_id"]]
        self.assertEqual(set(linked_ids), {A1, A2, A3, A5, A7})
        self.assertEqual(res["linked_count"], 5)
        self.assertNotIn(A4, linked_ids)   # 同文件夹第二人未"关联"到别的文件夹
        self.assertNotIn(A6, linked_ids)
        self.assertTrue(by_id["EXT_ART1"]["in_root"] is False and by_id["EXT_SHARED"]["in_root"] is False)

    def test_root_by_name_when_state_root_id_stale_and_no_root_case(self):
        raw = _read_json(self.data / "eagle_state.json")
        raw["root_folder_id"] = "MXQE7V5IIAEAC"  # 已失效旧根
        _write_json(self.data / "eagle_state.json", raw)
        res = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        self.assertTrue(res["root_found"])
        self.assertEqual(res["root_folder_id"], "ROOT1")
        by_id = {f["id"]: f for f in res["folders"]}
        self.assertTrue(by_id["ROOT1"]["in_root"])
        self.assertTrue(by_id["ROOT_OLD_ART"]["in_root"])
        self.assertFalse(by_id["EXT_ART1"]["in_root"])

        # 真实树里没有任何「画师收集器」：root_found=False，所有 in_root=False。
        no_root = make_tree(849)
        no_root = [t for t in no_root if t.get("id") != "ROOT1"]
        self.server.reset(no_root)
        res2 = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        self.assertTrue(res2["available"])
        self.assertFalse(res2["root_found"])
        self.assertEqual(res2["root_folder_id"], "")
        self.assertEqual(res2["total"], 844)
        self.assertFalse(any(f["in_root"] for f in res2["folders"]))
        # 旧 state folders 中的 MXQE 映射仍不出现，但外部 state 映射照常链接。
        by2 = {f["id"]: f for f in res2["folders"]}
        self.assertEqual(by2["EXT_OUT"]["linked_artist_id"], A5)
        self.assertNotIn("MXQEJKTDUFJS7", by2)

    def test_eagle_failure_falls_back_to_state_folders(self):
        before = _read_bytes(self.data / "eagle_state.json")
        for mode in ("status", "http", "bad_json"):
            with self.subTest(mode=mode):
                self.server.reset(make_tree(849), fail_mode=mode)
                res = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
                self.assertFalse(res["available"])
                self.assertIsNotNone(res["error"])
                self.assertTrue(str(res["error"]).strip())
                self.assertFalse(res["root_found"])
                self.assertFalse(res["root_exists"])
                self.assertEqual(res["root_name"], "画师收集器")
                self.assertEqual(res["root_folder_id"], "ROOT1")  # state 缓存提示
                folders = {f["id"]: f for f in res["folders"]}
                self.assertEqual(res["total"], 7)
                self.assertEqual(len(folders), 7)
                self.assertTrue(all(f["in_root"] is False for f in res["folders"]))
                self.assertTrue(all(f["descendant_count"] == 0 for f in res["folders"]))
                old = folders["MXQEJKTDUFJS7"]
                self.assertEqual(old["name"], "插画师/木壴寸木壴寸")
                self.assertEqual(old["path"], "插画师/木壴寸木壴寸")
                self.assertEqual(old["item_count"], 20)
                self.assertFalse(old["in_root"])
                self.assertEqual(old["linked_artist_id"], A1)
                self.assertEqual(old["linked_artist_name"], "木壴寸木壴寸")
                ext = folders["EXT_OUT"]
                self.assertEqual(ext["item_count"], 4)
                self.assertEqual(ext["path"], "其他作品/非预期收藏")
                self.assertEqual(ext["linked_artist_id"], A5)
                self.assertEqual(ext["linked_artist_name"], "按名兜底")
                self.assertEqual(sum(1 for f in res["folders"] if f["linked_artist_id"]), 7)
                if mode == "bad_json":
                    self.assertIn("json", res["error"].lower())  # 携带真实错误原因（原始响应片段）
                else:
                    self.assertIn("mock", res["error"].lower())  # 携带真实错误原因
        self.assertEqual(_read_bytes(self.data / "eagle_state.json"), before)

    def test_eagle_connection_refused_falls_back(self):
        # 找一个当前未监听的本地端口。
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        dead_port = sock.getsockname()[1]
        sock.close()
        res = links.list_folders(data_dir=self.data, api_base=f"http://127.0.0.1:{dead_port}", timeout=1)
        self.assertFalse(res["available"])
        self.assertIn("无法连接", res["error"])
        self.assertEqual(res["total"], 7)
        ids = {f["id"] for f in res["folders"]}
        self.assertIn("MXQEV1VX99OWV", ids)
        self.assertIn("EXT_OUT", ids)
        self.assertTrue(all(f["in_root"] is False for f in res["folders"]))


# ===========================================================================
# 2. bind_folder / unbind_folder / set_artist_folder：本地镜像 + state 持久化
# ===========================================================================

class EagleLinksBindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = MockEagleServer()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = cls.server.base

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.server.reset(make_tree(849))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = make_link_data(self.root)
        self.cur = self.data / "curated" / "artists.json"
        self.imp = self.data / "imported" / "artists.json"
        self.state = self.data / "eagle_state.json"

    def _snapshot(self):
        return (_read_bytes(self.cur), _read_bytes(self.imp), _read_bytes(self.state))

    def test_bind_curated_only_artist_updates_curated_state_keeps_imported(self):
        cur0, imp0, state0 = self._snapshot()
        res = links.bind_folder(A1, "EXT_ART1", data_dir=self.data, api_base=self.base, timeout=5)

        self.assertEqual(res["artist"]["id"], A1)
        self.assertEqual(res["artist"]["eagle_folder_id"], "EXT_ART1")
        self.assertEqual(res["binding"]["artist_id"], A1)
        self.assertEqual(res["binding"]["artist_name"], "木壴寸木壴寸")
        self.assertEqual(res["binding"]["folder_id"], "EXT_ART1")
        self.assertTrue(res["binding"]["bound"])
        self.assertEqual(res["binding"]["folder"]["id"], "EXT_ART1")

        folder = res["folder"]
        self.assertEqual(folder["id"], "EXT_ART1")
        self.assertEqual(folder["path"], "按作者分类/【木壴寸】插画")
        self.assertEqual(folder["name"], "【木壴寸】插画")
        self.assertEqual(folder["item_count"], 88)
        self.assertEqual(folder["descendant_count"], 123)
        self.assertFalse(folder["in_root"])
        self.assertEqual(folder["linked_artist_id"], A1)
        self.assertEqual(folder["linked_artist_name"], "木壴寸木壴寸")

        # curated：A1 更新；其它画师、顶层 meta meta/字段保留；UTF-8 中文直写。
        cur = _read_json(self.cur)
        self.assertEqual(cur["meta"], {"fixture": "eagle-links", "keep": True})
        by_cur = {a["id"]: a for a in cur["artists"]}
        self.assertEqual(by_cur[A1]["eagle_folder_id"], "EXT_ART1")
        self.assertEqual(by_cur[A2]["eagle_folder_id"], "EXT_ART2")
        self.assertEqual(by_cur[A3]["eagle_folder_id"], "EXT_SHARED")
        self.assertEqual(len(cur["artists"]), 7)
        self.assertIn("木壴寸木壴寸", self.cur.read_text(encoding="utf-8"))
        # imported 原本没有 A1：整个文件保持不变（不新增记录）。
        self.assertEqual(_read_bytes(self.imp), imp0)

        # state：A1 的旧映射（MXQEJ... 与错位 EXT_ART2）移除；只保留其它 artist 映射。
        st = _read_json(self.state)
        self.assertEqual(st["custom_key"], {"keep": ["x", 1], "note": "保留我"})
        self.assertEqual(st["library"], "H:\\Eagle Library\\Main Library.library")
        self.assertEqual(st["root_folder_id"], "ROOT1")
        self.assertEqual([f["id"] for f in st["folders"] if f.get("artist_id") == A1], ["EXT_ART1"])
        for fid in ("MXQEJKTDUFJS7",):
            self.assertNotIn(fid, {f["id"] for f in st["folders"]})
        self.assertNotIn("EXT_ART2", {f["id"] for f in st["folders"] if f.get("artist_id") == A1})
        # 其它 artist 的旧映射原样保留（A2/A3/A5/A7/未知画师）。
        retained_ids = [f["id"] for f in st["folders"] if f.get("artist_id") != A1]
        self.assertEqual(
            retained_ids,
            ["MXQEV1VX99OWV", "MXTAA_STALE_SIERA", "EXT_OUT", "EXT_NOROOT", "EXT_UNKNOWN_OLD"],
        )
        entry = next(f for f in st["folders"] if f.get("artist_id") == A1)
        self.assertEqual(entry, {
            "id": "EXT_ART1",
            "name": "按作者分类/【木壴寸】插画",
            "path": "按作者分类/【木壴寸】插画",
            "count": 88,
            "artist_id": A1,
            "category": "插画师",
            "external": True,
            "in_root": False,
        })
        self.assertEqual(res["folders"], st["folders"])  # 返回值与落盘一致（规范为浅拷贝）
        self.assertEqual(len(res["folders"]), 6)
        # 文本格式：缩进 2、末尾换行、无遗留临时文件。
        for path in (self.cur, self.state):
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.endswith("\n"))
            self.assertIn('\n  "', text)
        leftovers = [p.name for p in self.data.iterdir() if ".tmp" in p.name or p.name.startswith(".")]
        self.assertEqual(leftovers, [])

        # 绑定后 list_folders：A1 -> EXT_ART1 且 linked_count 不变（仍 5 个不同文件夹）。
        listed = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        by_id = {f["id"]: f for f in listed["folders"]}
        self.assertEqual(by_id["EXT_ART1"]["linked_artist_id"], A1)
        self.assertEqual(by_id["EXT_ART2"]["linked_artist_id"], A2)
        self.assertEqual(listed["linked_count"], 5)
        # 只读绑定不会修改 Eagle 树（全部是 GET）。
        self.assertEqual(self.server.reqs("POST"), [])
        self.assertEqual(count_tree(self.server.tree), 849)

    def test_bind_updates_both_mirrors_and_uses_descendant_count(self):
        cur0, imp0, state0 = self._snapshot()
        res = links.bind_folder(A2, "EXT_ART2", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertEqual(res["folder"]["item_count"], 0)
        self.assertEqual(res["folder"]["descendant_count"], 77)
        self.assertEqual(res["folder"]["path"], "按作者分类/dcy作品")
        self.assertEqual(res["folder"]["linked_artist_id"], A2)
        self.assertEqual(res["folder"]["linked_artist_name"], "dcy11011")

        # curated + imported 同时更新；顶层 meta 与其它记录保留。
        cur = _read_json(self.cur)
        imp = _read_json(self.imp)
        self.assertEqual(cur["meta"], {"fixture": "eagle-links", "keep": True})
        self.assertEqual(imp["meta"], {"fixture": "imported-mirror", "keep": True})
        self.assertEqual({a["id"]: a for a in cur["artists"]}[A2]["eagle_folder_id"], "EXT_ART2")
        self.assertEqual({a["id"]: a for a in imp["artists"]}[A2]["eagle_folder_id"], "EXT_ART2")
        # 未参与画师不变。
        self.assertEqual({a["id"]: a for a in cur["artists"]}[A1]["eagle_folder_id"], "EXT_ART1")
        self.assertEqual({a["id"]: a for a in imp["artists"]}[A3]["eagle_folder_id"], "")
        self.assertEqual(len(imp["artists"]), 3)
        self.assertIn('"eagle_folder_id": "EXT_ART2"', self.cur.read_text(encoding="utf-8"))
        self.assertIn("Siera🐱", self.imp.read_text(encoding="utf-8"))

        st = _read_json(self.state)
        self.assertEqual(st["custom_key"], {"keep": ["x", 1], "note": "保留我"})
        a2_entries = [f for f in st["folders"] if f.get("artist_id") == A2]
        self.assertEqual(len(a2_entries), 1)
        entry = a2_entries[0]
        self.assertEqual(entry["id"], "EXT_ART2")
        self.assertEqual(entry["name"], "按作者分类/dcy作品")
        self.assertEqual(entry["count"], 77)  # item_count=0 -> descendant 77 优先于旧 state 65
        self.assertTrue(entry["external"])
        self.assertFalse(entry["in_root"])
        self.assertEqual(entry["category"], "插画师")
        # A2 的旧 MXQEV 映射已移除；其它 artist 的映射保留。
        ids = [f["id"] for f in st["folders"]]
        self.assertNotIn("MXQEV1VX99OWV", ids)
        self.assertIn("MXQEJKTDUFJS7", ids)
        self.assertIn("MXTAA_STALE_SIERA", ids)
        # 遗留的 EXT_ART2->A1 错位映射不属于 A2，不越权删除；list_folders 仍以 curated 为准。
        listed = links.list_folders(data_dir=self.data, api_base=self.base, timeout=5)
        by_id = {f["id"]: f for f in listed["folders"]}
        self.assertEqual(by_id["EXT_ART2"]["linked_artist_id"], A2)
        self.assertEqual(by_id["EXT_ART2"]["linked_artist_name"], "dcy11011")

    def test_bind_crawler_count_fallback_and_imported_only_artist(self):
        cur0, imp0, state0 = self._snapshot()
        # A6 只有 curated，无旧映射；EXT_EMPTY 无 imageCount/descendantImageCount -> works 4 件兜底。
        res = links.set_artist_folder(A6, "EXT_EMPTY", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertEqual(res["artist"]["eagle_folder_id"], "EXT_EMPTY")
        self.assertEqual(res["folder"]["item_count"], 0)
        self.assertEqual(res["folder"]["descendant_count"], 0)
        # 绑定响应里的 folder 反映绑定后的关联（原本无人关联的 EXT_EMPTY 现在归 A6）。
        self.assertEqual(res["folder"]["linked_artist_id"], A6)
        self.assertEqual(res["folder"]["linked_artist_name"], "幽灵映射")
        entry = next(f for f in res["folders"] if f.get("artist_id") == A6)
        self.assertEqual(entry["count"], 4)
        self.assertEqual(entry["name"], "按作者分类/空外部夹")
        self.assertEqual(entry["external"], True)
        self.assertFalse(entry["in_root"])
        cur = _read_json(self.cur)
        self.assertEqual({a["id"]: a for a in cur["artists"]}[A6]["eagle_folder_id"], "EXT_EMPTY")
        self.assertEqual(_read_bytes(self.imp), imp0)  # A6 不在 imported：不改、不新增

        # 仅在 imported 的画师：只更新 imported，curated 不动。
        cur_before = _read_bytes(self.cur)
        res2 = links.set_artist_folder(IMP_ONLY, "EXT_SHARED", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertEqual(_read_bytes(self.cur), cur_before)
        imp = _read_json(self.imp)
        self.assertEqual({a["id"]: a for a in imp["artists"]}[IMP_ONLY]["eagle_folder_id"], "EXT_SHARED")
        self.assertEqual(len(imp["artists"]), 3)
        # 共享文件夹的规范 linked_* 仍取 curated 首位 A3（imported/state 不改变 curated 优先级）。
        self.assertEqual(res2["folder"]["linked_artist_id"], A3)
        self.assertEqual(res2["folder"]["linked_artist_name"], "Siera🐱")
        self.assertEqual(res2["folder"]["item_count"], 999)
        entry2 = next(f for f in res2["folders"] if f.get("artist_id") == IMP_ONLY)
        self.assertEqual(entry2["count"], 999)
        self.assertEqual(entry2["category"], "插画师")

    def test_bind_rejects_invalid_artist_and_folder_without_writing(self):
        before = self._snapshot()
        with self.assertRaises(ValueError) as ctx:
            links.bind_folder(A1, "NOT_EXISTS", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertIn("Eagle 文件夹不存在", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            links.bind_folder("ghost_artist", "EXT_ART1", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertIn("画师不存在", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            links.bind_folder(A1, None, data_dir=self.data, api_base=self.base, timeout=5)
        self.assertIn("folder_id 不能为空", str(ctx.exception))
        # 旧 MXQE 失效映射对应的 id 不在实时树，不能被绑定。
        with self.assertRaises(ValueError) as ctx:
            links.bind_folder(A1, "MXQEJKTDUFJS7", data_dir=self.data, api_base=self.base, timeout=5)
        self.assertIn("Eagle 文件夹不存在", str(ctx.exception))
        self.assertEqual(self._snapshot(), before)
        self.assertEqual(self.server.reqs("POST"), [])

    def test_unbind_removes_only_mapping_keeps_folder_and_other_state(self):
        # 先绑定再解绑，确保覆盖 old curated/imported/state 的清理。
        links.bind_folder(A2, "EXT_ART2", data_dir=self.data, api_base=self.base, timeout=5)
        res = links.unbind_folder(A2, data_dir=self.data, api_base=self.base, timeout=5)
        self.assertEqual(res["artist"]["id"], A2)
        self.assertNotIn("eagle_folder_id", res["artist"])
        self.assertIsNone(res["folder"])
        self.assertFalse(res["binding"]["bound"])
        self.assertIsNone(res["binding"]["folder_id"])
        self.assertFalse(res["binding"]["folder"])
        cur = _read_json(self.cur)
        imp = _read_json(self.imp)
        self.assertNotIn("eagle_folder_id", {a["id"]: a for a in cur["artists"]}[A2])
        self.assertNotIn("eagle_folder_id", {a["id"]: a for a in imp["artists"]}[A2])
        # 其它 curated/imported 记录保留。
        self.assertEqual({a["id"]: a for a in cur["artists"]}[A1]["eagle_folder_id"], "EXT_ART1")
        self.assertEqual({a["id"]: a for a in imp["artists"]}[A3]["eagle_folder_id"], "")
        self.assertEqual(cur["meta"]["keep"], True)
        self.assertEqual(imp["meta"]["keep"], True)
        st = _read_json(self.state)
        self.assertEqual([f for f in st["folders"] if f.get("artist_id") == A2], [])
        ids = [f["id"] for f in st["folders"]]
        # 旧 MXQEV 与刚绑定的 EXT_ART2 都从 A2 名下移除；其它旧条目/键保留。
        self.assertNotIn("MXQEV1VX99OWV", ids)
        self.assertNotIn("EXT_ART2", [f["id"] for f in st["folders"] if f.get("artist_id") == A2])
        self.assertIn("MXQEJKTDUFJS7", ids)
        self.assertIn("MXTAA_STALE_SIERA", ids)
        self.assertIn("EXT_OUT", ids)
        self.assertEqual(st["custom_key"], {"keep": ["x", 1], "note": "保留我"})
        self.assertEqual(res["folders"], st["folders"])
        # 解绑只改本地镜像；Eagle 中的外部文件夹和整个库毫发无损。
        self.assertIsNotNone(_find(self.server.tree, "EXT_ART2"))
        self.assertEqual(count_tree(self.server.tree), 849)
        self.assertEqual(self.server.reqs("POST"), [])

    def test_list_shaped_mirrors_are_supported(self):
        data = self.root / "listdata"
        _write_json(data / "curated" / "artists.json", [
            {"id": "list_artist", "name": "列表画师", "category": "插画师", "eagle_folder_id": "OLD"},
            {"id": "other", "name": "其他", "category": "插画师"},
        ])
        _write_json(data / "imported" / "artists.json", [
            {"id": "list_artist", "name": "列表画师", "category": "插画师", "eagle_folder_id": "OLD"},
        ])
        _write_json(data / "eagle_state.json", {
            "root_folder_id": "MXQE_STALE", "root_folder_id_old": "x", "folders": [], "custom": "keep",
        })
        # 树里没有旧的 OLD 文件夹，但 ROOT1 按名称可识别；绑定到真实存在的 EXT_EMPTY 成功。
        res = links.bind_folder("list_artist", "EXT_EMPTY", data_dir=data, api_base=self.base, timeout=5)
        self.assertEqual(res["artist"]["eagle_folder_id"], "EXT_EMPTY")
        cur = _read_json(data / "curated" / "artists.json")
        imp = _read_json(data / "imported" / "artists.json")
        self.assertIsInstance(cur, list)
        self.assertIsInstance(imp, list)
        self.assertEqual(cur[0]["eagle_folder_id"], "EXT_EMPTY")
        self.assertEqual(imp[0]["eagle_folder_id"], "EXT_EMPTY")
        self.assertNotIn("eagle_folder_id", cur[1])
        st = _read_json(data / "eagle_state.json")
        self.assertEqual(st["custom"], "keep")
        self.assertEqual(st["folders"][0]["id"], "EXT_EMPTY")
        self.assertEqual(st["folders"][0]["count"], 0)
        # 解绑：list 形式删除 key。
        res2 = links.unbind_folder("list_artist", data_dir=data, api_base=self.base, timeout=5)
        self.assertIsNone(res2["folder"])
        cur2 = _read_json(data / "curated" / "artists.json")
        imp2 = _read_json(data / "imported" / "artists.json")
        self.assertNotIn("eagle_folder_id", cur2[0])
        self.assertNotIn("eagle_folder_id", imp2[0])
        self.assertEqual(_read_json(data / "eagle_state.json")["folders"], [])


# ===========================================================================
# 3. eagle_sync：外部复用 / 不建根 / 清理许可集 / 旧行为 / dry-run 只读
# ===========================================================================

class EagleSyncExternalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = MockEagleServer()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = cls.server.base

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.server.reset(tree_without_app_root(849))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _external_data(self):
        return make_sync_data(self.root, "EXT_ART1", "EXT_ART2")

    def _assert_no_writes(self):
        paths = [p for (_m, p, _b) in self.server.reqs("POST")]
        for forbidden in ("/api/v2/folder/create", "/api/v2/folder/update", "/api/v2/item/add", "/api/v2/item/update"):
            self.assertNotIn(forbidden, paths)
        # 只做了只读 item/get（按 ids 批量核验、按 id 逐条补查、按 folders 枚举允许的根内文件夹），无任何写请求。
        # 注：Eagle 对某些长 id 的批量 ids 查询会漏返（且报错不明确），``get_items_by_ids`` 会逐条按
        # 单数 ``id`` 补查；这仍是只读请求。
        for (_m, p, body) in self.server.reqs("POST"):
            self.assertEqual(p, "/api/v2/item/get")
            self.assertTrue("ids" in body or "folders" in body or "id" in body)
            if "folders" in body:
                # 只允许枚举根内 allowed 文件夹；不得枚举外部文件夹。
                self.assertTrue(set(body["folders"]).issubset({"ROOT1", "ROOT_CAT_ILL", "ROOT_OLD_ART", "ROOT_OLD_DCY", "ROOT_CAT_COS"}))

    def test_external_plan_no_root_created_no_writes_items_target_external(self):
        data = self._external_data()
        state_path = data / "eagle_state.json"
        before = _read_bytes(state_path)
        with sync_env(data, self.base):
            state, log_text = run_silent(sync.sync, dry_run=True)

        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["root_folder"], "画师收集器")
        self.assertEqual(state["root_folder_id"], "")  # 不保留失效 MXQE，也不写虚拟根 id
        self.assertEqual(state["processed_artists"], 2)
        self.assertEqual(state["items_imported"], 4)
        self.assertEqual(state["added"], 4)
        self.assertEqual(state["existing"], 0)
        self.assertEqual(state["updated"], 0)
        self.assertEqual(state["restored"], 0)
        self.assertEqual(state["trashed"], 0)
        self.assertEqual(state["protected"], 0)
        self.assertEqual(state["failures"], [])
        self.assertEqual(len(state["folders"]), 2)
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        f1 = by_artist[A1]
        self.assertEqual(f1["id"], "EXT_ART1")
        self.assertEqual(f1["name"], "按作者分类/【木壴寸】插画")
        self.assertEqual(f1["count"], 2)
        self.assertEqual(f1["category"], "插画师")
        self.assertIs(f1["external"], True)
        self.assertIs(f1["in_root"], False)
        f2 = by_artist[A2]
        self.assertEqual(f2["id"], "EXT_ART2")
        self.assertEqual(f2["name"], "按作者分类/dcy作品")
        self.assertEqual(f2["count"], 2)
        self.assertIs(f2["external"], True)
        self.assertIs(f2["in_root"], False)
        # 旧 MXQE 映射全部被新外部绑定取代。
        for old in ("MXQEJKTDUFJS7", "MXQEV1VX99OWV", "MXTAA_STALE_SIERA", "OLD_EXTRA"):
            self.assertNotIn(old, {f["id"] for f in state["folders"]})
            self.assertNotIn(old, log_text)
        # dry-run 计划日志：画师文件夹明确是外部 folder id，而不是 <new-folder:...>。
        self.assertIn("文件夹 EXT_ART1", log_text)
        self.assertIn("文件夹 EXT_ART2", log_text)
        self.assertNotIn("<new-folder:", log_text)
        self.assertNotIn("<new-root>", log_text)
        self.assertNotIn("dry-run 规划创建", log_text)
        self.assertIn("全部画师使用外部关联文件夹", log_text)
        self.assertIn("新增 4", log_text)

        # 真实 HTTP 只读：没有创建/更新/新增请求；只有 folder/list、library/info、item/get(ids)。
        self._assert_no_writes()
        self.assertEqual(len(self.server.reqs("GET", "/api/folder/list")), 1)
        self.assertEqual(len(self.server.reqs("GET", "/api/v2/library/info")), 1)
        # 没有创建根；真实树保持无「画师收集器」。
        self.assertIsNone(_find(self.server.tree, "ROOT1"))
        self.assertEqual(sync.count_tree(self.server.tree) if hasattr(sync, "count_tree") else count_tree(self.server.tree), 844)
        # dry-run 不写 state/curated（字节级）。
        self.assertEqual(_read_bytes(state_path), before)
        self.assertEqual(_read_json(data / "curated" / "artists.json")["artists"][0]["eagle_folder_id"], "EXT_ART1")

    def test_external_real_run_adds_items_to_external_and_does_not_create_root(self):
        data = self._external_data()
        state_path = data / "eagle_state.json"
        tree = tree_without_app_root(849)
        fake = FakeEagle(tree)
        with sync_env(data, self.base):
            old_call = sync.eagle_call
            sync.eagle_call = fake
            try:
                state, log_text = run_silent(sync.sync, dry_run=False)
            finally:
                sync.eagle_call = old_call

        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["root_folder_id"], "")
        self.assertEqual(state["added"], 4)
        self.assertEqual(state["restored"], 0)
        self.assertEqual(state["existing"], 0)
        self.assertEqual(state["updated"], 0)
        self.assertEqual(state["trashed"], 0)
        self.assertEqual(state["protected"], 0)
        self.assertEqual(state["items_imported"], 4)
        self.assertEqual(state["failed"], 0)
        self.assertFalse(state.get("limited"))
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        self.assertEqual(by_artist[A1]["id"], "EXT_ART1")
        self.assertEqual(by_artist[A2]["id"], "EXT_ART2")
        self.assertIs(by_artist[A1]["external"], True)
        self.assertIs(by_artist[A1]["in_root"], False)
        # 落盘 state 同样没有根 id，并保留旧 state 的其它键。
        disk = _read_json(state_path)
        self.assertEqual(disk["root_folder_id"], "")
        self.assertEqual(disk["added"], 4)
        self.assertEqual(disk["custom_key"], {"keep": ["x", 1], "note": "保留我"})
        self.assertEqual({f["id"] for f in disk["folders"]}, {"EXT_ART1", "EXT_ART2"})
        self.assertIn("新增 4", log_text)

        # 4 次 item/add 全部写入外部 folder id；没有 folder/create、没有 item/update、没有枚举外部 folder。
        adds = [b for (m, p, b) in fake.calls if p == "/api/v2/item/add"]
        self.assertEqual(len(adds), 4)
        self.assertEqual(sorted(p["folders"][0] for p in adds), ["EXT_ART1", "EXT_ART1", "EXT_ART2", "EXT_ART2"])
        self.assertTrue(all(p["folders"] != ["ROOT1"] for p in adds))
        self.assertEqual(fake.created, [])
        self.assertFalse(any(p == "/api/v2/folder/create" for (_m, p, _b) in fake.calls))
        self.assertFalse(any(p == "/api/v2/item/update" for (_m, p, _b) in fake.calls))
        folder_gets = [b for (_m, p, b) in fake.calls if p == "/api/v2/item/get" and "folders" in (b or {})]
        self.assertEqual(folder_gets, [])  # 无根 -> 不枚举根/外部，无清理
        # 所有 item/add 均成功且 live 条目属于目标外部文件夹（fake items 4 件）。
        self.assertEqual(len(fake.items), 4)
        self.assertEqual(sorted(it["folders"][0] for it in fake.items.values()), ["EXT_ART1", "EXT_ART1", "EXT_ART2", "EXT_ART2"])
        # fake 树从未被创建根；真实 HTTP mock 也未被用于写入。
        self.assertIsNone(_find(fake.tree, "ROOT1"))
        self.assertEqual(self.server.reqs("POST"), [])

    def test_unbound_artists_keep_old_behavior_dry_run_plans_root_category_folders(self):
        data = make_sync_data(self.root, "MXQEJKTDUFJS7", "")  # A1 旧失效映射、A2 未绑定
        state_path = data / "eagle_state.json"
        before = _read_bytes(state_path)
        with sync_env(data, self.base):
            state, log_text = run_silent(sync.sync, dry_run=True)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["added"], 4)
        self.assertEqual(state["trashed"], 0)
        self.assertEqual(state["root_folder_id"], "")  # dry-run 虚拟根不写入 state
        self.assertEqual(len(state["folders"]), 2)
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        self.assertEqual(by_artist[A1]["id"], f"<new-folder:{A1}>")
        self.assertEqual(by_artist[A2]["id"], f"<new-folder:{A2}>")
        self.assertEqual(by_artist[A1]["name"], "插画师/木壴寸木壴寸")
        self.assertEqual(by_artist[A2]["name"], "插画师/dcy11011")
        self.assertEqual(by_artist[A1]["count"], 2)
        self.assertIs(by_artist[A1]["external"], False)
        self.assertIs(by_artist[A1]["in_root"], True)
        self.assertIn("dry-run 规划创建", log_text)
        self.assertIn("文件夹 <new-folder:", log_text)
        self._assert_no_writes()
        self.assertEqual(_read_bytes(state_path), before)  # dry-run 无写
        self.assertIsNone(_find(self.server.tree, "ROOT1"))

    def test_unbound_artists_real_run_creates_root_category_and_folders_old_behavior(self):
        data = make_sync_data(self.root, "MXQEJKTDUFJS7", "")
        state_path = data / "eagle_state.json"
        fake = FakeEagle(tree_without_app_root(849))
        with sync_env(data, self.base):
            old_call = sync.eagle_call
            sync.eagle_call = fake
            try:
                state, log_text = run_silent(sync.sync, dry_run=False)
            finally:
                sync.eagle_call = old_call
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["added"], 4)
        self.assertEqual(state["trashed"], 0)
        root_entries = [c for c in fake.created if c.get("parent") in (None, "")]
        self.assertEqual(len(root_entries), 1)
        root_id = root_entries[0]["id"]
        self.assertEqual(root_entries[0]["name"], "画师收集器")
        cat_entries = [c for c in fake.created if c.get("parent") == root_id]
        self.assertEqual(len(cat_entries), 1)
        cat_id = cat_entries[0]["id"]
        self.assertEqual(cat_entries[0]["name"], "插画师")
        artist_entries = [c for c in fake.created if c.get("parent") == cat_id]
        self.assertEqual(len(artist_entries), 2)
        self.assertEqual(sorted(c["name"] for c in artist_entries), ["dcy11011", "木壴寸木壴寸"])
        # 没有额外根/分类/文件夹创建。
        self.assertEqual(len(fake.created), 4)
        self.assertEqual(state["root_folder_id"], root_id)
        self.assertEqual(state["root_folder"], "画师收集器")
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        self.assertEqual(by_artist[A1]["name"], "插画师/木壴寸木壴寸")
        self.assertEqual(by_artist[A2]["name"], "插画师/dcy11011")
        self.assertEqual({by_artist[A1]["id"], by_artist[A2]["id"]}, {c["id"] for c in artist_entries})
        for f in state["folders"]:
            self.assertIs(f["external"], False)
            self.assertIs(f["in_root"], True)
        adds = [b for (_m, p, b) in fake.calls if p == "/api/v2/item/add"]
        self.assertEqual(len(adds), 4)
        self.assertEqual({p["folders"][0] for p in adds}, {c["id"] for c in artist_entries})
        self.assertFalse(any(p == "/api/v2/item/update" for (_m, p, _b) in fake.calls))
        # state 已写临时文件；旧 MXQE 不在 folders。
        disk = _read_json(state_path)
        self.assertEqual(disk["root_folder_id"], root_id)
        self.assertEqual({f["id"] for f in disk["folders"]}, {c["id"] for c in artist_entries})
        self.assertEqual(disk["custom_key"], {"keep": ["x", 1], "note": "保留我"})
        self.assertIn("新增 4", log_text)

    def test_in_root_bindings_are_reused_not_treated_external(self):
        self.server.reset(make_tree(849))  # 有 ROOT1；旧 state root id 失效仍按名称定位
        data = make_sync_data(self.root, "ROOT_OLD_ART", "ROOT_OLD_DCY")
        with sync_env(data, self.base):
            state, log_text = run_silent(sync.sync, dry_run=True)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["root_folder_id"], "ROOT1")
        self.assertEqual(state["added"], 4)
        self.assertEqual(state["trashed"], 0)
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        self.assertEqual(by_artist[A1]["id"], "ROOT_OLD_ART")
        self.assertEqual(by_artist[A2]["id"], "ROOT_OLD_DCY")
        for f in state["folders"]:
            self.assertIs(f["external"], False)
            self.assertIs(f["in_root"], True)
            self.assertEqual(f["name"], f"插画师/{f['name'].split('/')[-1]}")
        self.assertNotIn("文件夹 <new-folder:", log_text)
        self._assert_no_writes()
        # 根内枚举只读 item/get(folders) 查了 ROOT1 子树（离线 mock 空库），没有写。
        folder_bodies = [b for (_m, p, b) in self.server.reqs("POST") if p == "/api/v2/item/get" and "folders" in b]
        self.assertTrue(folder_bodies)
        self.assertEqual({tuple(b["folders"]) for b in folder_bodies}, {("ROOT1",), ("ROOT_CAT_ILL",), ("ROOT_OLD_ART",), ("ROOT_OLD_DCY",), ("ROOT_CAT_COS",)})
        self.assertNotIn("EXT_ART1", {tuple(b["folders"]) for b in folder_bodies})

    def test_cleanup_allowed_set_only_root_subtree_external_and_outside_protected(self):
        root = {
            "id": "R_ROOT", "name": "画师收集器", "children": [
                {"id": "R_CAT", "name": "插画师", "children": [
                    {"id": "R_ART", "name": "绑定艺人", "children": []},
                ]},
                {"id": "R_OTHER", "name": "其他", "children": []},
            ],
        }
        ext = {"id": "E_TOP", "name": "按作者分类", "children": [
            {"id": "E_ART", "name": "外部画师", "children": []},
        ]}
        roots = [root, ext]
        folder_by_id, parent_of, root_child_ids, root_subtree_ids = sync._collect_folder_index(root, roots)
        # 整库索引包含外部节点（供复用），但根子树/许可集绝不含外部节点。
        self.assertIn("E_ART", folder_by_id)
        self.assertIn("E_TOP", folder_by_id)
        self.assertEqual(root_subtree_ids, {"R_ROOT", "R_CAT", "R_ART", "R_OTHER"})
        self.assertEqual(root_child_ids, {"R_CAT", "R_OTHER"})
        self.assertNotIn("E_ART", root_subtree_ids)
        self.assertNotIn("E_TOP", root_subtree_ids)
        allowed = set(root_subtree_ids) | {"R_ROOT"}
        self.assertNotIn("E_ART", allowed)
        self.assertNotIn("E_TOP", allowed)

        # 用 fake 实际枚举 root：只访问 root 子树文件夹；外部/根外条目永远不进入清理候选。
        items = {
            "full_expected_ext": {"id": "full_expected_ext", "folders": ["E_ART"]},
            "full_expected_root": {"id": "full_expected_root", "folders": ["R_ART"]},
            "full_root_only_extra": {"id": "full_root_only_extra", "folders": ["R_CAT"]},
            "full_shared_extra": {"id": "full_shared_extra", "folders": ["R_ART", "E_ART"]},
            "full_external_only_extra": {"id": "full_external_only_extra", "folders": ["E_ART"]},
            "full_outside_extra": {"id": "full_outside_extra", "folders": ["E_TOP"]},
        }
        fake = FakeEagle(roots, items)
        old_call = sync.eagle_call
        sync.eagle_call = fake
        try:
            root_items = sync.enumerate_root_items("R_ROOT", copy.deepcopy(root))
        finally:
            sync.eagle_call = old_call
        folder_queries = [b["folders"][0] for (_m, p, b) in fake.calls if p == "/api/v2/item/get" and "folders" in (b or {})]
        self.assertEqual(set(folder_queries), {"R_ROOT", "R_CAT", "R_ART", "R_OTHER"})
        self.assertNotIn("E_ART", folder_queries)
        self.assertNotIn("E_TOP", folder_queries)
        self.assertIn("full_shared_extra", root_items)
        self.assertIn("full_root_only_extra", root_items)
        self.assertNotIn("full_external_only_extra", root_items)
        self.assertNotIn("full_outside_extra", root_items)

        expected = {"full_expected_ext", "full_expected_root"}
        to_trash, protected = sync._plan_cleanup(root_items, expected, allowed)
        self.assertEqual([i["id"] for i in to_trash], ["full_root_only_extra"])
        self.assertEqual(
            [i["id"] for i in protected],
            ["full_shared_extra"],  # 因还属于外部 E_ART 文件夹而受保护
        )
        # 直接传入外部/根外条目时同样保护，不会回收。
        to_trash2, protected2 = sync._plan_cleanup(items, expected, allowed)
        self.assertEqual([i["id"] for i in to_trash2], ["full_root_only_extra"])
        self.assertEqual(
            sorted(i["id"] for i in protected2),
            ["full_external_only_extra", "full_outside_extra", "full_shared_extra"],
        )

    def test_external_binding_to_root_subtree_outside_state_and_stale_state_ignored(self):
        # 无根树；仅 A1 绑定有效外部文件夹，A2 绑定过期 MXQE 且 state 旧映射也过期。
        # 不能全部外部 -> 旧逻辑应规划新建根供 A2 使用；A1 仍复用 EXT_ART1，不被移动。
        data = make_sync_data(self.root, "EXT_ART1", "MXQEV1VX99OWV")
        with sync_env(data, self.base):
            state, log_text = run_silent(sync.sync, dry_run=True)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["added"], 4)
        by_artist = {f["artist_id"]: f for f in state["folders"]}
        self.assertEqual(by_artist[A1]["id"], "EXT_ART1")
        self.assertIs(by_artist[A1]["external"], True)
        self.assertEqual(by_artist[A1]["name"], "按作者分类/【木壴寸】插画")
        self.assertEqual(by_artist[A2]["id"], f"<new-folder:{A2}>")
        self.assertIs(by_artist[A2]["external"], False)
        self.assertTrue(by_artist[A2]["name"].endswith("dcy11011"))
        # 部分外部 + 部分需要管理：dry-run 规划新建根，但 A1 条目仍去外部文件夹。
        self.assertIn("dry-run 规划创建", log_text)
        self.assertIn("文件夹 EXT_ART1", log_text)
        self.assertIn("文件夹 <new-folder:", log_text)
        self._assert_no_writes()
        self.assertIsNone(_find(self.server.tree, "ROOT1"))


# ===========================================================================
# 4. 真实 Eagle 只读验证（不可用自动 skip；绝不写真实 Eagle/data）
# ===========================================================================

class RealEagleReadOnlyTests(unittest.TestCase):
    def _get_real_tree(self):
        req = urllib.request.Request(REAL_EAGLE + "/api/folder/list", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            self.skipTest(f"真实 Eagle {REAL_EAGLE} 不可用，跳过真实只读测试：{exc}")
        if not isinstance(payload, dict) or payload.get("status") != "success":
            self.skipTest(f"真实 Eagle {REAL_EAGLE} 不可用（folder/list 返回失败），跳过：{payload!r}")
        if payload.get("data") is None and payload.get("status") == "success":
            payload["data"] = []
        if not isinstance(payload.get("data"), list):
            self.fail(f"真实 Eagle folder/list data 不是数组：{type(payload.get('data')).__name__}")
        return payload["data"]

    def test_real_eagle_folder_list_readonly(self):
        raw_tree = self._get_real_tree()
        raw_total = count_tree(raw_tree)
        state_path = REAL_DATA_DIR / "eagle_state.json"
        before_state = state_path.read_bytes() if state_path.is_file() else None
        before_cur = (REAL_DATA_DIR / "curated" / "artists.json").read_bytes()
        before_imp = (REAL_DATA_DIR / "imported" / "artists.json").read_bytes()

        # 1) eagle_links.list_folders：真实 GET /api/folder/list，按整库展平。
        res = links.list_folders(data_dir=REAL_DATA_DIR, timeout=12)
        self.assertTrue(res["available"], msg=f"真实 Eagle 不可用：{res.get('error')}")
        self.assertIsNone(res["error"])
        self.assertEqual(res["total"], raw_total)
        self.assertEqual(len(res["folders"]), raw_total)
        self.assertEqual(len({f["id"] for f in res["folders"]}), raw_total)
        self.assertGreaterEqual(raw_total, 800)  # 当前真实库 849 项；留出用户增删余量
        by_id = {f["id"]: f for f in res["folders"]}
        raw_ids = set()
        def collect(nodes):
            for n in nodes or []:
                if isinstance(n, dict) and n.get("id"):
                    raw_ids.add(str(n["id"]))
                    collect(n.get("children"))
        collect(raw_tree)
        self.assertEqual(set(by_id), raw_ids)
        # path 全为父子拼接，depth 一致；in_root 与是否处于真实根链一致。
        for f in res["folders"]:
            parts = f["path"].split("/")
            # 真实文件夹名本身可能含 "/"；depth 按展示 path 的层级计，与 path 自洽。
            self.assertEqual(len(parts), f["depth"] + 1)
            self.assertTrue(f["path"].endswith(f["name"]))
            self.assertEqual(parts[0], f["path"].split("/")[0])
            if f["in_root"]:
                self.assertTrue(res["root_found"])
        roots_live = [n for n in res["folders"] if n["path"] == links.ROOT_FOLDER_NAME]
        if roots_live:
            self.assertTrue(res["root_found"])
            self.assertEqual(res["root_folder_id"], roots_live[0]["id"])
        else:
            self.assertFalse(res["root_found"])
            self.assertEqual(res["root_folder_id"], "")
            self.assertFalse(any(f["in_root"] for f in res["folders"]))
        # linked 数来自真实 curated/state 副本读取；不修改它们。
        linked_ids = {f["linked_artist_id"] for f in res["folders"] if f["linked_artist_id"]}
        self.assertEqual(res["linked_count"], sum(1 for f in res["folders"] if f["linked_artist_id"]))
        self.assertGreaterEqual(len(linked_ids), 0)

        # 2) eagle_sync 的真实只读辅助：直接 GET /api/folder/list 也列出同一棵整库树。
        tree = sync.list_all_folders(timeout=12)
        self.assertEqual(count_tree(tree), raw_total)
        bad_root = "MXQE7V5IIAEAC"
        found_id, found_tree, _ = sync._find_existing_root(bad_root, roots=tree)
        if roots_live:
            self.assertEqual(found_id, res["root_folder_id"])
            self.assertIsNotNone(found_tree)
        else:
            # 旧 state 的 MXQE 根在真实树不存在且没有同名「画师收集器」：不误判、不创建。
            self.assertIsNone(found_id)
            self.assertIsNone(found_tree)
        # 真实只读后本地镜像/state 字节不变。
        if before_state is not None:
            self.assertEqual(state_path.read_bytes(), before_state)
        self.assertEqual((REAL_DATA_DIR / "curated" / "artists.json").read_bytes(), before_cur)
        self.assertEqual((REAL_DATA_DIR / "imported" / "artists.json").read_bytes(), before_imp)
        print(
            f"\n[real-eagle-readonly] GET /api/folder/list -> {raw_total} 个文件夹；"
            f"list_folders total={res['total']} root_found={res['root_found']} "
            f"root_id={res['root_folder_id']!r} linked={res['linked_count']}; 未写入任何数据",
            flush=True,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
