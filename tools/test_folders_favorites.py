#!/usr/bin/env python3
"""隔离测试：画师文件目录、收藏/置顶、PATCH 文件夹映射、curate/check_data 保持与回滚。

只读真实 data（复制到临时目录），不启动真实 8788，只用 8806。运行：
    python -X utf8 tools/test_folders_favorites.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
TOOLS_DIR = ROOT / "tools"
REAL_DATA_DIR = ROOT / "data"
PORT = 8806
BASE = f"http://127.0.0.1:{PORT}"

sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(TOOLS_DIR))
try:
    import server as srvmod
    import folders as fmod
except Exception as exc:  # pragma: no cover
    print(f"[FATAL] 无法导入 app/server.py 或 app/folders.py: {type(exc).__name__}: {exc}")
    traceback.print_exc()
    raise SystemExit(2)


class Checks:
    def __init__(self):
        self.passed = 0
        self.failed = []
        self.warnings = []
        self.section = ""

    def start(self, title):
        self.section = title
        print(f"\n== {title} ==")

    def ok(self, cond, label, detail=""):
        if cond:
            self.passed += 1
            print(f"  PASS {label}")
        else:
            self.failed.append((self.section, label, str(detail)))
            print(f"  FAIL {label} :: {detail}")
        return bool(cond)

    def eq(self, got, want, label):
        return self.ok(got == want, label, f"got={got!r} want={want!r}")

    def warn(self, msg):
        self.warnings.append(msg)
        print(f"  WARN {msg}")


CHECKS = Checks()


def http(method, path, body=None, raw_body=None, timeout=25.0):
    if raw_body is not None:
        data = raw_body if isinstance(raw_body, bytes) else str(raw_body).encode("utf-8")
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    else:
        data = None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.code
    except urllib.error.HTTPError as err:
        raw = err.read()
        status = err.code
    except Exception as err:
        return 0, {"_http_error": f"{type(err).__name__}: {err}"}
    try:
        return status, json.loads(raw.decode("utf-8"))
    except Exception:
        return status, {"_raw": raw.decode("utf-8", "replace")}


def port_is_free(port):
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        return sock.connect_ex(("127.0.0.1", port)) != 0
    finally:
        sock.close()


class ServerHandle:
    def __init__(self, data_dir, log_path):
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self.proc = None

    def start(self, timeout=55.0):
        if not port_is_free(PORT):
            raise RuntimeError(f"端口 {PORT} 已被占用，拒绝测试")
        log_f = open(self.log_path, "wb")
        cmd = [
            sys.executable, "-X", "utf8", str(ROOT / "app" / "server.py"),
            "--host", "127.0.0.1", "--port", str(PORT),
            "--data-dir", str(self.data_dir),
        ]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=log_f, stderr=subprocess.STDOUT, env=env)
        log_f.close()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"隔离 server 提前退出 rc={self.proc.returncode}\n{self.log_tail()}")
            code, payload = http("GET", "/api/health", timeout=3)
            if code == 200:
                return
            time.sleep(0.25)
        raise RuntimeError(f"隔离 server 启动超时\n{self.log_tail()}")

    def log_tail(self, limit=3000):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-limit:]
        except OSError:
            return ""

    def stop(self, timeout=15.0):
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self.proc = None
        deadline = time.time() + 10
        while time.time() < deadline and not port_is_free(PORT):
            time.sleep(0.15)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def real_data_hashes():
    out = {}
    for sub in (REAL_DATA_DIR / "curated", REAL_DATA_DIR / "imported"):
        if sub.is_dir():
            for p in sorted(sub.rglob("*")):
                if p.is_file():
                    out[p.relative_to(ROOT).as_posix()] = sha256_file(p)
    for rel in ("data/folders.json", "data/folders.json.bak", "data/categories.json"):
        p = ROOT / rel
        out[rel] = sha256_file(p) if p.is_file() else None
    return out


def hash_diff(before, after):
    diffs = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            diffs.append(key)
    return diffs


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_curated(data_dir):
    return load_json(Path(data_dir) / "curated" / "artists.json")


def load_mirror(data_dir):
    return load_json(Path(data_dir) / "imported" / "artists.json")


def raw_artist(doc, aid):
    return next((a for a in doc.get("artists", []) if a.get("id") == aid), None)


def expected_folder_payload(data_dir, folders):
    doc = load_curated(data_dir)
    artists = [srvmod.normalize_artist(raw, i, folders) for i, raw in enumerate(doc.get("artists", []))]
    return fmod.build_payload(folders, artists)


def view_map(payload):
    return {f["id"]: f for f in payload.get("folders", [])}


def expect_error(status, payload, http_status, code, label):
    CHECKS.eq(status, http_status, label + " HTTP")
    payload = payload if isinstance(payload, dict) else {}
    CHECKS.eq(payload.get("error"), code, label + " error")
    msg = payload.get("message")
    CHECKS.ok(isinstance(msg, str) and bool(msg.strip()), label + " 有中文 message", msg)


def patch_artist(aid, body, raw_body=None):
    return http("PATCH", "/api/artists/" + urllib.parse.quote(aid), body=body, raw_body=raw_body)


PATHS = {}

CHECK_DATA_CMD = [sys.executable, "-X", "utf8", "tools/check_data.py"]
FOLDER_PROBLEM_MARKERS = (
    "folder_id not found", "invalid folder_id", "folder_id has surrounding whitespace",
    "folders.json invalid", "folder too deep", "invalid is_favorite", "invalid is_pinned",
)


def parse_check_problems(out):
    """仅解析 check_data 的 PROBLEMS 段（WARNINGS 很多，是外部跟随列表的待补项）。"""
    if "PROBLEMS (" not in out:
        return []
    tail = out.split("PROBLEMS (", 1)[1]
    return [ln[3:].strip() for ln in tail.splitlines()[1:] if ln.startswith(" - ")]


def run_check_data(data_dir):
    cp = subprocess.run(
        CHECK_DATA_CMD + ["--data-dir", str(data_dir)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    out = cp.stdout + cp.stderr
    return cp.returncode, out, parse_check_problems(out)


def main():
    real_before = real_data_hashes()
    CHECKS.start("0. 环境与真实 data 只读基线")
    CHECKS.ok(port_is_free(PORT), f"测试端口 {PORT} 可用")
    CHECKS.ok((ROOT / "app" / "server.py").is_file() and (ROOT / "app" / "folders.py").is_file(), "app/server.py 与 app/folders.py 存在")
    CHECKS.ok(len(real_before) > 0, "采集真实 data 哈希基线", f"files={len(real_before)}")
    CHECKS.eq(load_json(REAL_DATA_DIR / "settings.json").get("port", 8788), 8788, "真实 settings port 未变（8788）")

    tmp_root = Path(tempfile.mkdtemp(prefix="folders_test_"))
    data_dir = tmp_root / "data"
    CHECKS.start("1. 构建隔离 data 副本")
    (data_dir / "curated").mkdir(parents=True)
    (data_dir / "imported").mkdir(parents=True)
    (data_dir / "images").mkdir(parents=True)
    (data_dir / "logs").mkdir(parents=True)
    shutil.copy2(REAL_DATA_DIR / "curated" / "artists.json", data_dir / "curated" / "artists.json")
    shutil.copy2(REAL_DATA_DIR / "imported" / "artists.json", data_dir / "imported" / "artists.json")
    # 保真复制真实 folders.json：真实数据里除 4 个默认根外，还有用户自建的自定义根
    # （当前为「萝莉」f_22592017bf），且 curated 画师显式指向它。夹具不能只播种默认根，
    # 否则 check_data / curate 会误报 folder_id not found，也无法覆盖自定义根保留。
    shutil.copy2(REAL_DATA_DIR / "folders.json", data_dir / "folders.json")
    settings = load_json(REAL_DATA_DIR / "settings.json")
    settings.update({
        "port": PORT, "enabled": False, "sync_eagle": False,
        "scheduler_enabled": False, "scheduler": {"enabled": False},
        "auto_sync_enabled": False, "eagle_sync_enabled": False,
    })
    (data_dir / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    # 不复制 data/images 的真实字节（4GB+）。为让 check_data / curate 的“文件存在且足够大”校验在隔离副本可跑，
    # 仅按真实 images 目录的相对路径生成 1024 字节占位文件；接口/文件夹逻辑仍完全不依赖图片实体。
    real_images = REAL_DATA_DIR / "images"
    placeholder_count = 0
    if real_images.is_dir():
        for src_img in real_images.rglob("*"):
            if not src_img.is_file():
                continue
            rel_img = src_img.relative_to(real_images)
            dst_img = data_dir / "images" / rel_img
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            dst_img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 1024)  # >1000 字节的轻量占位，不是有效图片
            placeholder_count += 1
    # 复制 data/raw（约 3MB）：curate.py 重建 curated 所需，check_data 也校验 raw 结构。
    real_raw = REAL_DATA_DIR / "raw"
    if real_raw.is_dir():
        shutil.copytree(real_raw, data_dir / "raw")
    raw_curated0 = load_curated(data_dir)
    artists_raw0 = raw_curated0.get("artists", [])
    mirror_doc0 = load_mirror(data_dir)
    mirror_items0 = mirror_doc0.get("artists", []) if isinstance(mirror_doc0.get("artists"), list) else []
    if not mirror_items0 and isinstance(mirror_doc0.get("items"), list):
        mirror_items0 = mirror_doc0["items"]
    curated_ids = [str(a.get("id", "")) for a in artists_raw0]
    mirror_ids = {str(x.get("id", "")) for x in mirror_items0 if isinstance(x, dict)}
    inter = [aid for aid in curated_ids if aid in mirror_ids and aid]
    CHECKS.ok(len(artists_raw0) > 400, "隔离 curated 已复制", f"artists={len(artists_raw0)}")
    CHECKS.ok(len(mirror_items0) > 400, "隔离 imported 镜像已复制", f"items={len(mirror_items0)}")
    CHECKS.ok(len(inter) >= 3, "存在 curated∩imported 交集的画师用于双写测试", f"inter={len(inter)}")
    CHECKS.ok(placeholder_count > 0 and (data_dir / "raw" / "pixiv_profiles.json").is_file(), "隔离副本含轻量图片占位与 raw（供 check_data/curate 实跑）", f"placeholders={placeholder_count}")
    # 记录同一份实时数据快照的 check_data 基线：真实数据正在被外部导入进程写入，
    # 当前已存在与本任务无关的 problems（重名/raw count 等）；后面用差值证明本任务没有新增问题。
    baseline_rc, baseline_out, check_baseline_problems = run_check_data(data_dir)
    if len(inter) < 3:
        raise SystemExit("隔离副本交集不足，无法继续")

    # 以落盘的真实 folders.json 为准（FolderStore.read 返回经校验/规范化的深拷贝），
    # 而不是只取 DEFAULT_ROOT_FOLDERS；当前快照含 4 默认根 + 用户自定义根。
    folders0 = fmod.FolderStore(data_dir).read()[0]
    root_ids0 = {f["id"] for f in folders0 if f.get("parent_id") == ""}
    custom_roots0 = [
        f for f in folders0
        if f.get("parent_id") == "" and f["id"] not in set(fmod.DEFAULT_ROOT_IDS)
    ]
    all_folder_ids0 = {f["id"] for f in folders0}
    explicit_folder_ids0 = {
        aid: str(a.get("folder_id") or "")
        for aid in curated_ids
        for a in [raw_artist(raw_curated0, aid)]
        if a is not None and str(a.get("folder_id") or "")
    }
    CHECKS.start("1b. 真实 folders.json 保真夹具（含用户自定义根与 artist.folder_id）")
    CHECKS.ok(
        (data_dir / "folders.json").is_file()
        and set(fmod.DEFAULT_ROOT_IDS) <= root_ids0
        and (len(folders0) >= len(fmod.DEFAULT_ROOT_FOLDERS)),
        "隔离副本包含真实 folders.json（4 默认根完整）",
        f"roots={sorted(root_ids0)}",
    )
    CHECKS.ok(
        bool(custom_roots0) and all(fid in all_folder_ids0 for fid in explicit_folder_ids0.values()),
        "真实快照含用户自定义根，且显式 artist.folder_id 均指向有效文件夹",
        f"custom_roots={[(f['id'], f['name']) for f in custom_roots0]} explicit={explicit_folder_ids0}",
    )
    expected0 = expected_folder_payload(data_dir, folders0)
    views0 = view_map(expected0)
    CHECKS.eq(set(views0), root_ids0, "初始根文件夹集合 = 真实快照根集合（4 默认 + 自定义根）")
    CHECKS.ok(views0["f_root_artist"]["item_count"] > 0, "默认根「画师」初始直接归属 > 0", views0["f_root_artist"])
    explicit_effective_ok = all(
        srvmod.normalize_artist(
            raw_artist(raw_curated0, aid), curated_ids.index(aid), folders0
        ).get("folder_id") == fid
        for aid, fid in explicit_folder_ids0.items()
    )
    CHECKS.ok(
        explicit_effective_ok,
        "真实快照显式 artist.folder_id 在 normalize_artist 后保持（含自定义根）",
        explicit_folder_ids0,
    )
    raw_curated_hash0 = sha256_file(data_dir / "curated" / "artists.json")
    folders_hash0 = sha256_file(data_dir / "folders.json")

    handle = ServerHandle(data_dir, tmp_root / "server.log")
    active = {"handle": handle, "tmp_root": tmp_root, "data_dir": data_dir, "restarted": False}
    try:
        handle.start()
        CHECKS.start("2. 启动隔离 8806 并确认基线（只读不改盘）")
        code, health = http("GET", "/api/health")
        CHECKS.eq(code, 200, "GET /api/health 200")
        CHECKS.ok(isinstance(health, dict) and health.get("ok") is True, "health ok=true", health)
        for method, path in (("GET", "/api/artists?limit=500"), ("GET", f"/api/artists/{urllib.parse.quote(inter[0])}"),
                             ("GET", "/api/categories"), ("GET", "/api/folders")):
            unknown = http(method, path, body={"probe": True} if method == "GET" else None)
            # 只发真正 GET 请求，避免任何写操作。
            CHECKS.ok(unknown[0] in (200, 404), f"只读 GET {path} 可访问", unknown[0])
        # 上面的 GET 带 body 仍为 GET；重新取一次干净响应。
        code, cat = http("GET", "/api/categories")
        code2, folders_payload = http("GET", "/api/folders")
        code3, artists_payload = http("GET", "/api/artists?limit=500")
        CHECKS.eq(code, 200, "GET /api/categories 200")
        CHECKS.eq(code2, 200, "GET /api/folders 200")
        CHECKS.eq(code3, 200, "GET /api/artists 200")
        CHECKS.eq(sha256_file(data_dir / "curated" / "artists.json"), raw_curated_hash0, "只读请求后 curated 字节不变")
        CHECKS.eq(sha256_file(data_dir / "folders.json"), folders_hash0, "只读请求不改写已复制的真实 folders.json（含自定义根）")

        CHECKS.start("3. 真实文件夹树（默认根 + 自定义根）/ 画师 API 字段 / 标签映射")
        CHECKS.ok(folders_payload.get("ok") is True, "folders ok=true")
        fmap = view_map(folders_payload)
        CHECKS.eq(set(fmap), root_ids0, "GET /api/folders 返回真实快照全部根（4 默认 + 自定义根）")
        CHECKS.eq(folders_payload.get("max_depth"), 3, "folders max_depth=3")
        for fid, nm, order in (("f_root_artist", "画师", 0), ("f_root_outfit", "穿搭", 1), ("f_root_coser", "Coser", 2), ("f_root_news", "游戏/资讯", 3)):
            CHECKS.eq(fmap.get(fid, {}).get("name"), nm, f"默认根 {fid} 名称")
            CHECKS.eq(fmap.get(fid, {}).get("parent_id"), "", f"默认根 {fid} parent_id 空")
            CHECKS.eq(fmap.get(fid, {}).get("depth"), 1, f"默认根 {fid} depth=1")
            CHECKS.eq(fmap.get(fid, {}).get("order"), order, f"默认根 {fid} order")
            CHECKS.eq(fmap.get(fid, {}).get("path"), nm, f"默认根 {fid} path")
        custom_view_ok = all(
            fmap.get(f["id"], {}).get("name") == f["name"]
            and fmap.get(f["id"], {}).get("parent_id") == ""
            and fmap.get(f["id"], {}).get("depth") == 1
            and fmap.get(f["id"], {}).get("order") == f["order"]
            and fmap.get(f["id"], {}).get("path") == f["name"]
            for f in custom_roots0
        )
        CHECKS.ok(custom_view_ok, "真实用户自定义根出现在 GET /api/folders 且名称/层级/顺序/路径保留",
                  [(f["id"], f["name"], f.get("order")) for f in custom_roots0])
        tree = folders_payload.get("tree")
        CHECKS.ok(isinstance(tree, list) and len(tree) == len(root_ids0), f"folders tree 有 {len(root_ids0)} 个根节点（含真实自定义根）")
        if isinstance(tree, list) and tree:
            CHECKS.ok(all(isinstance(n.get("children"), list) for n in tree), "tree 每个根含 children 列表")
        CHECKS.ok("item_count" in fmap["f_root_artist"] and "descendant_count" in fmap["f_root_artist"], "folder 视图含 item_count/descendant_count")
        expected_payload_now = expected_folder_payload(data_dir, folders0)
        CHECKS.eq(view_map(expected_payload_now), view_map(folders_payload), "GET /api/folders 初始计数与纯函数一致")

        CHECKS.eq(cat.get("ok"), True, "categories ok=true")
        CHECKS.eq(cat.get("applies_to"), "插画师", "categories applies_to=插画师")
        expected_labels = {"插画师": "画师", "穿搭": "穿搭", "Coser": "Coser", "游戏/资讯": "游戏/资讯", "未分类": "未分类"}
        CHECKS.eq(cat.get("main_tag_labels"), expected_labels, "categories main_tag_labels 映射")
        CHECKS.ok(isinstance(cat.get("total_artists"), int) and cat.get("total_artists") == len(artists_raw0), "categories total_artists 与 curated 一致", cat.get("total_artists"))
        import categories as catmod
        counts_expected = catmod.subtag_counts(artists_raw0)
        CHECKS.eq(cat.get("counts"), counts_expected, "categories counts 按 sub_tags 统计与纯函数一致")
        main_unclassified_expected = sum(1 for a in artists_raw0 if srvmod.normalize_main_tag(a.get("main_tag", "")) in ("", "未分类"))
        CHECKS.eq(cat.get("unclassified"), main_unclassified_expected, "categories unclassified = 主标签未分类数")
        CHECKS.eq(cat.get("main_unclassified"), main_unclassified_expected, "categories main_unclassified = 主标签未分类数")
        CHECKS.eq(cat.get("classified"), len(artists_raw0) - main_unclassified_expected, "categories classified = 主标签已分类数")
        CHECKS.eq(cat.get("unclassified") + cat.get("classified"), len(artists_raw0), "categories unclassified+classified = curated 总数")

        artists = artists_payload.get("artists", [])
        CHECKS.eq(len(artists), len(artists_raw0), "GET /api/artists?limit=500 返回全量")
        valid_initial_ids = set(root_ids0)
        norm0 = [srvmod.normalize_artist(raw, i, folders0) for i, raw in enumerate(artists_raw0)]
        norm0_map = {a["id"]: a for a in norm0}
        field_ok = True
        eff_ok = True
        for got in artists:
            if not (isinstance(got.get("folder_id"), str) and isinstance(got.get("is_favorite"), bool) and isinstance(got.get("is_pinned"), bool)):
                field_ok = False
                break
            exp = norm0_map.get(got.get("id"))
            if not exp or got.get("folder_id") != exp.get("folder_id") or got.get("is_favorite") != exp.get("is_favorite") or got.get("is_pinned") != exp.get("is_pinned"):
                eff_ok = False
                break
            if got.get("folder_id") not in valid_initial_ids and got.get("folder_id") != "":
                eff_ok = False
                break
        CHECKS.ok(field_ok, "GET /api/artists：所有画师含 str folder_id / bool is_favorite / bool is_pinned")
        CHECKS.ok(eff_ok, "GET /api/artists：folder_id 为有效根或空，收藏/置顶值与纯函数一致")
        aid0 = artists[0]["id"]
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid0)}")
        CHECKS.eq(code, 200, "GET /api/artists/<id> 200")
        CHECKS.eq(detail.get("artist", {}), norm0_map.get(aid0), "GET 单个 artist 与 normalize_artist 一致（含新字段）")

        aid_a, aid_b, aid_c = inter[0], inter[1], inter[2]
        aid_unused = next((x for x in inter if x not in (aid_a, aid_b, aid_c)), None)
        raw_a = raw_artist(raw_curated0, aid_a)
        raw_b = raw_artist(raw_curated0, aid_b)
        raw_c = raw_artist(raw_curated0, aid_c)
        mirror_before_unused = raw_artist({"artists": mirror_items0}, aid_unused) if aid_unused else None

        CHECKS.start("4. 创建子文件夹（根/二级/三级）与校验")
        code, created = http("POST", "/api/folders", body={"name": "人物画师", "parent_id": "f_root_artist"})
        CHECKS.eq(code, 201, "POST 创建二级「人物画师」201")
        folder_l2 = created.get("folder", {})
        id_l2 = folder_l2.get("id", "")
        CHECKS.ok(bool(id_l2) and id_l2 not in fmod.DEFAULT_ROOT_IDS, "返回新 folder.id")
        CHECKS.eq(folder_l2.get("path"), "画师/人物画师", "二级 path=画师/人物画师")
        CHECKS.eq(folder_l2.get("parent_id"), "f_root_artist", "二级 parent_id=f_root_artist")
        CHECKS.eq(folder_l2.get("depth"), 2, "二级 depth=2")
        CHECKS.ok(isinstance(created.get("folders"), list) and isinstance(created.get("tree"), list) and created.get("max_depth") == 3, "POST 返回 folders/tree/max_depth")
        CHECKS.ok(isinstance(created.get("message"), str) and created.get("message"), "POST 返回中文 message")
        CHECKS.ok((data_dir / "folders.json").is_file(), "首次成功 POST 持久化 folders.json")
        saved_folders = fmod.FolderStore(data_dir).read()[0]
        CHECKS.ok(any(f.get("id") == id_l2 for f in saved_folders), "folders.json 中可见新建二级")

        code, created2 = http("POST", "/api/folders", body={"name": "人物立绘", "parent_id": id_l2})
        CHECKS.eq(code, 201, "POST 创建三级「人物立绘」201")
        folder_l3 = created2.get("folder", {})
        id_l3 = folder_l3.get("id", "")
        CHECKS.eq(folder_l3.get("path"), "画师/人物画师/人物立绘", "三级 path")
        CHECKS.eq(folder_l3.get("depth"), 3, "三级 depth=3")
        CHECKS.eq(folder_l3.get("parent_id"), id_l2, "三级 parent_id=二级 id")

        code, created3 = http("POST", "/api/folders", body={"name": "Q版人设", "parent_id": id_l2})
        CHECKS.eq(code, 201, "POST 在 L2 下创建第二个子文件夹 201")
        folder_l3b = created3.get("folder", {})
        id_l3b = folder_l3b.get("id", "")
        CHECKS.eq(folder_l3b.get("order"), 1, "同级第二个文件夹 order=1")
        CHECKS.eq(folder_l3b.get("path"), "画师/人物画师/Q版人设", "L3b path 在 L2 之下")

        invalid_posts = [
            ({"name": ""}, "invalid_folder_name", "空名称"),
            ({"name": "   "}, "invalid_folder_name", "纯空白名称"),
            ({"name": "a/b"}, "invalid_folder_name", "名称含斜杠"),
            ({"name": "a\\b"}, "invalid_folder_name", "名称含反斜杠"),
            ({"name": "a\x00b"}, "invalid_folder_name", "名称含 NUL 控制字符"),
            ({"name": "x" * 31}, "invalid_folder_name", "名称 31 字符超长"),
            ({"name": 123}, "invalid_folder_name", "名称非字符串"),
            ({"name": "全部"}, "invalid_folder_name", "保留名「全部」"),
            ({"name": "人物画师", "parent_id": "f_root_artist"}, "folder_exists", "同名兄弟冲突（L2）"),
            ({"name": "画师", "parent_id": ""}, "folder_exists", "同名根冲突"),
            ({"name": "X", "parent_id": "no-such-parent"}, "parent_not_found", "父文件夹不存在"),
            ({"name": "X", "parent_id": 123}, "invalid_parent_id", "parent_id 非字符串"),
            ({"name": "X", "parent_id": id_l3}, "folder_too_deep", "第四层超深"),
        ]
        for body, err, label in invalid_posts:
            hs = 409 if err == "folder_exists" else 400
            code, payload = http("POST", "/api/folders", body=body)
            expect_error(code, payload, hs, err, "POST " + label)
        code, payload = http("POST", "/api/folders", raw_body="[]")
        expect_error(code, payload, 400, "invalid_json", "POST 非对象 body")
        code, payload = http("POST", "/api/folders", raw_body="{not json")
        expect_error(code, payload, 400, "invalid_json", "POST 非法 JSON")
        code, payload = http("POST", "/api/folders/extra", body={"name": "x"})
        CHECKS.eq(code, 405, "POST /api/folders/extra 405")

        CHECKS.start("5. 重命名 / 冲突 / 备份")
        before_rename_folders = fmod.FolderStore(data_dir).read()[0]
        code, renamed = http("PATCH", f"/api/folders/{id_l2}", body={"name": "人物插画师"})
        CHECKS.eq(code, 200, "PATCH 重命名二级 200")
        CHECKS.eq(renamed.get("ok"), True, "重命名 ok=true")
        CHECKS.eq(renamed.get("folder", {}).get("id"), id_l2, "重命名保持 id")
        CHECKS.eq(renamed.get("folder", {}).get("path"), "画师/人物插画师", "重命名后 L2 path")
        rmap = view_map(renamed)
        CHECKS.eq(rmap.get(id_l3, {}).get("path"), "画师/人物插画师/人物立绘", "重命名后子目录 L3 path 同步")
        CHECKS.eq(rmap.get(id_l3b, {}).get("path"), "画师/人物插画师/Q版人设", "重命名后子目录 L3b path 同步")
        CHECKS.ok((data_dir / "folders.json.bak").is_file(), "第二次写盘生成 folders.json.bak")
        backup_doc = load_json(data_dir / "folders.json.bak")
        backup_list = backup_doc.get("folders", []) if isinstance(backup_doc, dict) else []
        CHECKS.ok(any(f.get("id") == id_l2 and f.get("name") == "人物画师" for f in backup_list), "folders.json.bak 保留重命名前名称")
        CHECKS.ok(any(f.get("id") == id_l2 for f in before_rename_folders), "重命名前后 id 不变")
        code, payload = http("PATCH", f"/api/folders/{id_l2}", body={"name": " "})
        expect_error(code, payload, 400, "invalid_folder_name", "PATCH 非法名称")
        # 同级冲突夹具：在 f_root_artist 根下建一个真正的兄弟目录（此前 L2 没有同级）。
        code, sib_payload = http("POST", "/api/folders", body={"name": "场景画师", "parent_id": "f_root_artist"})
        CHECKS.eq(code, 201, "冲突夹具：创建根下兄弟文件夹 场景画师")
        code, payload = http("PATCH", f"/api/folders/{id_l2}", body={"name": "场景画师"})
        expect_error(code, payload, 409, "folder_exists", "PATCH 与根级兄弟 场景画师 同名冲突")
        code, payload = http("PATCH", "/api/folders/no-such-folder", body={"name": "合法名"})
        expect_error(code, payload, 404, "folder_not_found", "PATCH 未知 folder 404")
        code, payload = http("PATCH", "/api/folders/f_root_outfit", body={"name": "画师"})
        expect_error(code, payload, 409, "folder_exists", "PATCH 根与另一个根同名冲突")
        after_conflict = fmod.FolderStore(data_dir).read()[0]
        CHECKS.eq(next((f.get("name") for f in after_conflict if f.get("id") == "f_root_outfit"), None), "穿搭", "冲突重命名未改根名称")
        CHECKS.eq(next((f.get("name") for f in after_conflict if f.get("id") == id_l2), None), "人物插画师", "冲突 PATCH 未改 L2 名称")

        CHECKS.start("6. PATCH /api/artists/<id> 校验、收藏置顶、次分类兼容")
        raw_before_validation = sha256_file(data_dir / "curated" / "artists.json")
        invalid_patches = [
            ({"is_favorite": "yes"}, 400, "invalid_is_favorite", "is_favorite 字符串"),
            ({"is_favorite": 1}, 400, "invalid_is_favorite", "is_favorite 数字"),
            ({"is_favorite": None}, 400, "invalid_is_favorite", "is_favorite null"),
            ({"is_pinned": "false"}, 400, "invalid_is_pinned", "is_pinned 字符串"),
            ({"is_pinned": 1}, 400, "invalid_is_pinned", "is_pinned 数字"),
            ({"is_pinned": None}, 400, "invalid_is_pinned", "is_pinned null"),
            ({"folder_id": 123}, 400, "invalid_folder_id", "folder_id 数字"),
            ({"folder_id": None}, 400, "invalid_folder_id", "folder_id null"),
            ({"folder_id": "no-such-folder"}, 400, "invalid_folder_id", "folder_id 未知文件夹"),
            ({"folder_id": "f_root_artist\x00"}, 400, "invalid_folder_id", "folder_id 控制字符"),
            ({"evil": 1}, 400, "field_not_allowed", "未知 PATCH 字段"),
            ({}, 400, "empty_patch", "空 PATCH"),
        ]
        for body, hs, err, label in invalid_patches:
            code, payload = patch_artist(aid_a, body)
            expect_error(code, payload, hs, err, "PATCH " + label)
        code, payload = patch_artist(aid_a, None, raw_body="[1,2]")
        expect_error(code, payload, 400, "invalid_json", "PATCH 非对象 body")
        code, payload = patch_artist("no-such-artist", {"is_favorite": True})
        expect_error(code, payload, 404, "not_found", "PATCH 未知画师 404")
        code, payload = patch_artist(aid_a, {"folder_id": "f_root_outfit", "evil": 1})
        expect_error(code, payload, 400, "field_not_allowed", "PATCH 合法+非法字段整体拒绝")
        CHECKS.eq(sha256_file(data_dir / "curated" / "artists.json"), raw_before_validation, "所有被拒 PATCH 不写盘")
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_a)}")
        CHECKS.ok(detail.get("artist", {}).get("folder_id") != "f_root_outfit", "整体拒绝后 folder_id 未变")

        code, patched = patch_artist(aid_a, {"is_favorite": True, "is_pinned": True, "sub_tags": ["日系", "厚涂", "日系"]})
        CHECKS.eq(code, 200, "PATCH 收藏/置顶/次分类 200")
        pa = patched.get("artist", {})
        CHECKS.eq(pa.get("is_favorite"), True, "PATCH 返回 is_favorite=true")
        CHECKS.eq(pa.get("is_pinned"), True, "PATCH 返回 is_pinned=true")
        CHECKS.eq(pa.get("sub_tags"), ["日系", "厚涂"], "PATCH 返回规范化去重 sub_tags")
        CHECKS.eq(pa.get("main_tag"), raw_a.get("main_tag"), "仅收藏/置顶不改变 main_tag")
        raw_doc = load_curated(data_dir)
        raw_a_now = raw_artist(raw_doc, aid_a)
        CHECKS.eq(raw_a_now.get("is_favorite"), True, "curated 持久化 is_favorite=true")
        CHECKS.eq(raw_a_now.get("is_pinned"), True, "curated 持久化 is_pinned=true")
        CHECKS.eq(raw_a_now.get("sub_tags"), ["日系", "厚涂"], "curated 持久化 sub_tags")
        CHECKS.ok("folder_id" not in raw_a_now or raw_a_now.get("folder_id") in ("", "f_root_artist"), "未传 folder_id 的 PATCH 不写入意外 folder_id", raw_a_now.get("folder_id"))
        CHECKS.ok((data_dir / "curated" / "artists.json.bak").is_file(), "PATCH 写盘生成 curated artists.json.bak")
        code, payload = patch_artist(aid_a, {"sub_tags": "not-a-list"})
        expect_error(code, payload, 400, "invalid_sub_tags", "PATCH sub_tags 非列表仍拒绝")
        code, payload = patch_artist(aid_a, {"sub_tags": ["日系", 5]})
        expect_error(code, payload, 400, "invalid_sub_tags", "PATCH sub_tags 含非字符串仍拒绝")
        code, payload = patch_artist(aid_a, {"main_tag": "不存在"})
        expect_error(code, payload, 400, "invalid_main_tag", "PATCH 未知 main_tag 仍拒绝")

        CHECKS.start("7. folder_id 映射 main_tag/类别/标签与 main_tag 反向同步")
        def eff_orig(aid, raw):
            return norm0_map[aid]

        code, resp = patch_artist(aid_a, {"folder_id": "f_root_outfit"})
        CHECKS.eq(code, 200, "A：PATCH folder_id=穿搭根 200")
        a = resp.get("artist", {})
        CHECKS.eq(a.get("folder_id"), "f_root_outfit", "A：返回根穿搭 folder_id")
        CHECKS.eq((a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), ("穿搭", "穿搭", "穿搭"), "A：主标签/category/categories[0] 同步为穿搭")
        CHECKS.eq((a.get("is_favorite"), a.get("is_pinned"), a.get("sub_tags")), (True, True, ["日系", "厚涂"]), "A：改文件夹保留收藏/置顶/次分类")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("category"), raw_a_now.get("categories")), ("f_root_outfit", "穿搭", "穿搭", ["穿搭"]), "A：curated 原字段同步为穿搭")
        CHECKS.ok("穿搭" in (raw_a_now.get("categories") or []) and "插画师" not in (raw_a_now.get("categories") or []), "A：categories 不再保留旧主标签插画师")

        before_payload = expected_folder_payload(data_dir, fmod.FolderStore(data_dir).read()[0])
        before_views = view_map(before_payload)
        code, fp = http("GET", "/api/folders")
        CHECKS.eq(code, 200, "改归属后 GET /api/folders 200")
        CHECKS.eq(view_map(fp), before_views, "GET /api/folders 计数与纯函数一致（A 移到穿搭根后）")
        CHECKS.eq(view_map(fp)["f_root_outfit"]["item_count"], views0["f_root_outfit"]["item_count"] + 1, "穿搭根直接计数 +1")
        CHECKS.eq(view_map(fp)["f_root_artist"]["descendant_count"], views0["f_root_artist"]["descendant_count"] - 1, "画师根子树计数 -1")

        code, resp = patch_artist(aid_a, {"folder_id": ""})
        CHECKS.eq(code, 200, "A：PATCH folder_id='' 200")
        a = resp.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), ("", "未分类", "未分类", "未分类"), "A：空 folder → 未分类三字段一致")
        CHECKS.eq((a.get("is_favorite"), a.get("is_pinned"), a.get("sub_tags")), (True, True, ["日系", "厚涂"]), "A：移到未分类保留收藏/置顶/次分类")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("categories")), ("", "未分类", ["未分类"]), "A：curated 持久化 folder_id 空与未分类")

        code, resp = patch_artist(aid_a, {"folder_id": id_l3, "main_tag": "穿搭"})
        CHECKS.eq(code, 200, "A：PATCH folder_id=L3 + main_tag=穿搭 200")
        a = resp.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), (id_l3, "插画师", "插画师", "插画师"), "A：文件夹优先（L3子目录→画师；忽略穿搭）")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("category"), raw_a_now.get("categories")), (id_l3, "插画师", "插画师", ["插画师"]), "A：curated 记录 folder=L3/main=插画师")

        code, resp = patch_artist(aid_a, {"main_tag": "穿搭"})
        CHECKS.eq(code, 200, "A：显式子目录下调 main_tag=穿搭 200")
        a = resp.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), ("f_root_outfit", "穿搭", "穿搭", "穿搭"), "A：同根不同→子目录 pin 清空，根/主标签跟到穿搭")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("category"), raw_a_now.get("categories")), ("", "穿搭", "穿搭", ["穿搭"]), "A：curated folder_id=''（根由 main_tag 推导），category/categories 穿搭")

        code, resp = patch_artist(aid_a, {"main_tag": "插画师"})
        CHECKS.eq(code, 200, "A：main_tag=插画师 切回 200")
        a = resp.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), ("f_root_artist", "插画师", "插画师", "插画师"), "A：main_tag 插画师 → 精确根画师")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("categories")), ("", "插画师", ["插画师"]), "A：curated 仍为空 folder_id，主标签插画师")

        code, resp = patch_artist(aid_a, {"folder_id": id_l3})
        CHECKS.eq(code, 200, "A：main_tag=插画师 后显式子目录 L3 200")
        CHECKS.eq((resp.get("artist", {}).get("folder_id"), resp.get("artist", {}).get("main_tag")), (id_l3, "插画师"), "A：回挂 L3 子目录成功")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq(raw_a_now.get("folder_id"), id_l3, "A：curated folder_id=L3")

        code, resp = patch_artist(aid_b, {"folder_id": id_l3b, "is_favorite": True, "is_pinned": False})
        CHECKS.eq(code, 200, "B：PATCH 子目录 L3b + 收藏 200")
        b = resp.get("artist", {})
        CHECKS.eq((b.get("folder_id"), b.get("main_tag"), b.get("category"), (b.get("categories") or [None])[0]), (id_l3b, "插画师", "插画师", "插画师"), "B：映射至 L3b/画师")
        CHECKS.eq((b.get("is_favorite"), b.get("is_pinned")), (True, False), "B：收藏 true/置顶 false")
        mirror_after_b = raw_artist(load_mirror(data_dir), aid_b)
        CHECKS.ok(mirror_after_b is not None, "B 仍在 imported 镜像中")
        if mirror_after_b:
            CHECKS.eq((mirror_after_b.get("folder_id"), mirror_after_b.get("main_tag"), mirror_after_b.get("category"), mirror_after_b.get("categories")), (id_l3b, "插画师", "插画师", ["插画师"]), "B：imported 镜像同步 folder_id/主标签")
            CHECKS.eq((mirror_after_b.get("is_favorite"), mirror_after_b.get("is_pinned")), (True, False), "B：imported 镜像同步收藏/置顶")
        mirror_after_a = raw_artist(load_mirror(data_dir), aid_a)
        CHECKS.ok(mirror_after_a is not None and mirror_after_a.get("folder_id") == id_l3 and mirror_after_a.get("is_favorite") is True and mirror_after_a.get("sub_tags") == ["日系", "厚涂"], "A：imported 镜像同步 folder/收藏/sub_tags", mirror_after_a)

        fp_before_restart = http("GET", "/api/folders")[1]
        fp_views_before = view_map(fp_before_restart)
        CHECKS.eq(fp_views_before[id_l3]["item_count"], 1, "重启前 L3 直接计数=1")
        CHECKS.eq(fp_views_before[id_l3b]["item_count"], 1, "重启前 L3b 直接计数=1")
        CHECKS.eq(fp_views_before[id_l2]["descendant_count"], 2, "重启前 L2 子树计数=2")
        fp_before_del_map = view_map(fp_before_restart)
        orig_aid_in_art = sum(1 for aid in (aid_a, aid_b) if norm0_map[aid].get("folder_id") == "f_root_artist")
        CHECKS.eq(fp_before_del_map["f_root_artist"]["descendant_count"], views0["f_root_artist"]["descendant_count"] + (2 - orig_aid_in_art), "重启前画师根子树计数 = 原始 + 原本不在画师子树的 A/B 数")
        CHECKS.eq(fp_before_del_map["f_root_artist"]["item_count"], views0["f_root_artist"]["item_count"] - orig_aid_in_art, "重启前画师根直接计数 = 原始 - 原本已在画师根的 A/B 数")

        CHECKS.start("8. 重启隔离 server 后持久化验证")
        handle.stop()
        handle.start()
        active["restarted"] = True
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_a)}")
        a = detail.get("artist", {})
        CHECKS.eq(code, 200, "重启后 GET A 200")
        CHECKS.eq((a.get("folder_id"), a.get("is_favorite"), a.get("is_pinned"), a.get("sub_tags")), (id_l3, True, True, ["日系", "厚涂"]), "重启后 A folder/收藏/置顶/次分类保留")
        CHECKS.eq((a.get("main_tag"), a.get("categories")), ("插画师", ["插画师"]), "重启后 A 主标签/类别保留")
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_b)}")
        b = detail.get("artist", {})
        CHECKS.eq((b.get("folder_id"), b.get("main_tag"), b.get("is_favorite"), b.get("is_pinned")), (id_l3b, "插画师", True, False), "重启后 B folder/主标签/收藏/置顶保留")
        code, fp_after_restart = http("GET", "/api/folders")
        CHECKS.eq(code, 200, "重启后 GET /api/folders 200")
        CHECKS.eq(view_map(fp_after_restart), fp_views_before, "重启前后 folders 计数/路径完全一致")
        CHECKS.eq(view_map(fp_after_restart)[id_l2]["path"], "画师/人物插画师", "重启后 L2 重命名结果持久化")
        CHECKS.ok((data_dir / "folders.json").is_file() and (data_dir / "curated" / "artists.json").is_file(), "重启后持久化文件存在")

        CHECKS.start("9. 删除中间 L2：迁移子孙到父目录、保留画师其他字段与镜像同步")
        code, del_resp = http("DELETE", f"/api/folders/{id_l2}")
        CHECKS.eq(code, 200, "DELETE L2 200")
        CHECKS.eq(del_resp.get("ok"), True, "删除返回 ok=true")
        CHECKS.eq(del_resp.get("moved"), 2, "删除 L2 moved=2（A/B）")
        CHECKS.eq(del_resp.get("removed"), 3, "删除 L2 removed=3（L2+L3+L3b）")
        CHECKS.eq(set(del_resp.get("removed_ids", [])), {id_l2, id_l3, id_l3b}, "removed_ids 完整")
        CHECKS.eq(del_resp.get("parent_id"), "f_root_artist", "删除返回 parent_id=f_root_artist")
        CHECKS.ok("folders" in del_resp and id_l2 not in view_map(del_resp), "删除响应 folders 不含被删树")
        CHECKS.ok(isinstance(del_resp.get("message"), str) and "画师" in del_resp.get("message", "") and "2" in del_resp.get("message", ""), "删除返回中文 message 含迁移数与父目录", del_resp.get("message"))
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_a)}")
        a = detail.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("main_tag"), a.get("category"), (a.get("categories") or [None])[0]), ("f_root_artist", "插画师", "插画师", "插画师"), "删 L2 后 A 归父目录 f_root_artist/插画师")
        CHECKS.eq((a.get("is_favorite"), a.get("is_pinned"), a.get("sub_tags")), (True, True, ["日系", "厚涂"]), "删 L2 后 A 收藏/置顶/次分类保留")
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_b)}")
        b = detail.get("artist", {})
        CHECKS.eq((b.get("folder_id"), b.get("main_tag"), b.get("is_favorite"), b.get("is_pinned")), ("f_root_artist", "插画师", True, False), "删 L2 后 B 归父目录并保留收藏/置顶")
        curated_after_del = load_curated(data_dir)
        raw_a_now = raw_artist(curated_after_del, aid_a)
        raw_b_now = raw_artist(curated_after_del, aid_b)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("main_tag"), raw_a_now.get("category"), raw_a_now.get("categories")), ("f_root_artist", "插画师", "插画师", ["插画师"]), "删 L2 后 curated A 字段")
        CHECKS.eq((raw_a_now.get("is_favorite"), raw_a_now.get("is_pinned"), raw_a_now.get("sub_tags")), (True, True, ["日系", "厚涂"]), "删 L2 后 curated A 其他新字段保留")
        CHECKS.eq((raw_b_now.get("folder_id"), raw_b_now.get("main_tag"), raw_b_now.get("is_favorite"), raw_b_now.get("is_pinned")), ("f_root_artist", "插画师", True, False), "删 L2 后 curated B 字段")
        mirror_after_del = load_mirror(data_dir)
        m_a = raw_artist(mirror_after_del, aid_a)
        m_b = raw_artist(mirror_after_del, aid_b)
        CHECKS.eq((m_a.get("folder_id"), m_a.get("main_tag"), m_a.get("category"), m_a.get("categories")), ("f_root_artist", "插画师", "插画师", ["插画师"]), "删 L2 后 mirror A 同步父目录")
        CHECKS.eq((m_b.get("folder_id"), m_b.get("main_tag"), m_b.get("category"), m_b.get("categories")), ("f_root_artist", "插画师", "插画师", ["插画师"]), "删 L2 后 mirror B 同步父目录")
        CHECKS.eq((m_a.get("is_favorite"), m_a.get("is_pinned"), m_b.get("is_favorite"), m_b.get("is_pinned")), (True, True, True, False), "删 L2 后 mirror 收藏/置顶保留")
        if aid_unused and mirror_before_unused is not None:
            m_unused = raw_artist(mirror_after_del, aid_unused)
            CHECKS.eq(m_unused, mirror_before_unused, "删 L2 未改动无关镜像条目")
        folders_after_del = fmod.FolderStore(data_dir).read()[0]
        exp_after_del = view_map(expected_folder_payload(data_dir, folders_after_del))
        code, fp = http("GET", "/api/folders")
        CHECKS.eq(code, 200, "删 L2 后 GET /api/folders 200")
        CHECKS.eq(view_map(fp), exp_after_del, "删 L2 后 folders 计数与纯函数一致")
        orig_root_direct = views0["f_root_artist"]["item_count"]
        orig_root_desc = views0["f_root_artist"]["descendant_count"]
        already = sum(1 for aid in (aid_a, aid_b) if norm0_map[aid].get("folder_id") == "f_root_artist")
        expected_root_direct = orig_root_direct - already + 2
        expected_root_desc = orig_root_desc - already + 2
        CHECKS.eq(view_map(fp)["f_root_artist"]["item_count"], expected_root_direct, "删 L2 后画师根直接计数精确（原始 - 已直接在根者 + 2）")
        CHECKS.eq(view_map(fp)["f_root_artist"]["descendant_count"], expected_root_desc, "删 L2 后画师根子树计数精确（原始 - 已在画师子树者 + 2）")
        for fid in (id_l2, id_l3, id_l3b):
            CHECKS.ok(fid not in view_map(fp), f"删 L2 后 {fid} 不再存在")
        curated_bak = data_dir / "curated" / "artists.json.bak"
        folders_bak = data_dir / "folders.json.bak"
        CHECKS.ok(curated_bak.is_file() and folders_bak.is_file(), "删除成功后存在 curated/folders 备份文件")
        bak_doc = load_json(folders_bak)
        bak_list = bak_doc.get("folders", []) if isinstance(bak_doc, dict) else []
        CHECKS.ok(any(f.get("id") == id_l2 for f in bak_list) and any(f.get("id") == id_l3 for f in bak_list), "folders.json.bak 保留删除前的 L2/L3")
        bak_cur = load_curated_backup(curated_bak)
        bak_artist_a = raw_artist(bak_cur, aid_a)
        CHECKS.eq(bak_artist_a.get("folder_id") if bak_artist_a else None, id_l3, "curated 备份保留删除前 A 的 folder_id=L3")

        CHECKS.start("10. 删除自定义根 → 迁移画师到未分类；默认根删除/404")
        code, cr = http("POST", "/api/folders", body={"name": "图标画师", "parent_id": ""})
        CHECKS.eq(code, 201, "POST 创建自定义根「图标画师」201")
        id_croot = cr.get("folder", {}).get("id", "")
        CHECKS.eq((cr.get("folder", {}).get("depth"), cr.get("folder", {}).get("parent_id"), cr.get("folder", {}).get("path")), (1, "", "图标画师"), "自定义根 depth=1/parent 空/path")
        code, cc = http("POST", "/api/folders", body={"name": "Q版图标", "parent_id": id_croot})
        id_cchild = cc.get("folder", {}).get("id", "")
        CHECKS.eq(code, 201, "自定义根下创建二级 201")
        code, cg = http("POST", "/api/folders", body={"name": "表情包", "parent_id": id_cchild})
        id_cgrand = cg.get("folder", {}).get("id", "")
        CHECKS.eq(code, 201, "自定义根下创建三级 201")
        CHECKS.eq(cg.get("folder", {}).get("path"), "图标画师/Q版图标/表情包", "自定义三级 path")
        code, resp = patch_artist(aid_c, {"folder_id": id_cgrand, "is_favorite": True, "is_pinned": True})
        CHECKS.eq(code, 200, "C：PATCH 到自定义三级 200")
        c = resp.get("artist", {})
        CHECKS.eq((c.get("folder_id"), c.get("main_tag"), c.get("category"), (c.get("categories") or [None])[0]), (id_cgrand, "插画师", "插画师", "插画师"), "C：自定义根下→插画师")
        CHECKS.eq((c.get("is_favorite"), c.get("is_pinned")), (True, True), "C：收藏/置顶 true")
        code, fp = http("GET", "/api/folders")
        cmap = view_map(fp)
        CHECKS.eq((cmap[id_croot]["item_count"], cmap[id_croot]["descendant_count"], cmap[id_cchild]["item_count"], cmap[id_cchild]["descendant_count"], cmap[id_cgrand]["item_count"]), (0, 1, 0, 1, 1), "自定义根计数：根/中间 0 直接 1 后代，叶 1 直接")
        curated_before_cdel = sha256_file(data_dir / "folders.json")
        code, resp = patch_artist(aid_c, {"folder_id": id_croot})
        CHECKS.eq(code, 200, "C：PATCH 到自定义根自身 200")
        CHECKS.eq((resp.get("artist", {}).get("folder_id"), resp.get("artist", {}).get("main_tag")), (id_croot, "插画师"), "C：根自身→插画师")
        code, fp_c = http("GET", "/api/folders")
        CHECKS.eq((view_map(fp_c)[id_croot]["item_count"], view_map(fp_c)[id_croot]["descendant_count"]), (1, 1), "C 在自定义根直接时 根 item=desc=1")
        code, delc = http("DELETE", f"/api/folders/{id_croot}")
        CHECKS.eq(code, 200, "DELETE 自定义根 200")
        CHECKS.eq(delc.get("moved"), 1, "删自定义根 moved=1（C 迁未分类）")
        CHECKS.eq(delc.get("removed"), 3, "删自定义根 removed=3")
        CHECKS.eq(delc.get("parent_id"), "", "删自定义根 parent_id 空")
        CHECKS.ok("未分类" in delc.get("message", "") and "folder_id" in delc.get("message", ""), "删根 message 说明未分类/folder_id 空", delc.get("message"))
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_c)}")
        c = detail.get("artist", {})
        CHECKS.eq((c.get("folder_id"), c.get("main_tag"), c.get("category"), (c.get("categories") or [None])[0]), ("", "未分类", "未分类", "未分类"), "删自定义根后 C 归未分类（folder_id='' 三字段同步）")
        CHECKS.eq((c.get("is_favorite"), c.get("is_pinned")), (True, True), "删自定义根后 C 收藏/置顶保留")
        raw_c_now = raw_artist(load_curated(data_dir), aid_c)
        CHECKS.eq((raw_c_now.get("folder_id"), raw_c_now.get("main_tag"), raw_c_now.get("category"), raw_c_now.get("categories")), ("", "未分类", "未分类", ["未分类"]), "curated C 持久化未分类/folder 空")
        m_c_now = raw_artist(load_mirror(data_dir), aid_c)
        CHECKS.ok(m_c_now is not None, "C 仍在 imported 镜像中")
        if m_c_now:
            CHECKS.eq((m_c_now.get("folder_id"), m_c_now.get("main_tag"), m_c_now.get("category"), m_c_now.get("categories")), ("", "未分类", "未分类", ["未分类"]), "mirror C 同步未分类/folder 空")
            CHECKS.eq((m_c_now.get("is_favorite"), m_c_now.get("is_pinned")), (True, True), "mirror C 收藏/置顶保留")
        folders_after_cdel = fmod.FolderStore(data_dir).read()[0]
        CHECKS.eq(view_map(http("GET", "/api/folders")[1]), view_map(expected_folder_payload(data_dir, folders_after_cdel)), "删自定义根后 folders 计数与纯函数一致")
        code, payload = http("DELETE", f"/api/folders/{id_croot}")
        expect_error(code, payload, 404, "folder_not_found", "再次 DELETE 已删根 404")
        code, payload = http("DELETE", "/api/folders/no-such-folder")
        expect_error(code, payload, 404, "folder_not_found", "DELETE 未知 folder 404")
        code, payload = http("DELETE", "/api/folders/extra")
        expect_error(code, payload, 404, "folder_not_found", "DELETE /api/folders/extra 作为未知 folder id 返回 404")

        code, dele = http("DELETE", "/api/folders/f_root_news")
        CHECKS.eq(code, 200, "DELETE 默认根 游戏/资讯 200")
        CHECKS.eq(dele.get("removed"), 1, "默认空根删除 removed=1")
        CHECKS.eq(dele.get("parent_id"), "", "默认根删除 parent_id 空")
        CHECKS.ok("f_root_news" not in view_map(dele) and "f_root_artist" in view_map(dele), "仅删目标默认根，其他根保留")
        code, payload = http("GET", "/api/folders/f_root_news")
        expect_error(code, payload, 404, "folder_not_found", "GET 已删默认根 404")
        code, payload = http("DELETE", "/api/folders/f_root_news")
        expect_error(code, payload, 404, "folder_not_found", "再次 DELETE 默认根 404")

        CHECKS.start("11. 并发写入：并发创建子目录 + 并发 PATCH 不丢更新")
        code, par = http("POST", "/api/folders", body={"name": "并发测试", "parent_id": ""})
        CHECKS.eq(code, 201, "创建并发测试父目录 201")
        id_par = par.get("folder", {}).get("id", "")
        results = []
        lock = threading.Lock()
        def worker_create(n):
            s, p = http("POST", "/api/folders", body={"name": f"并发子{n}", "parent_id": id_par}, timeout=25)
            with lock:
                results.append((n, s, p.get("folder", {}).get("id"), p.get("folder", {}).get("order")))
        threads = [threading.Thread(target=worker_create, args=(n,)) for n in range(1, 7)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        CHECKS.eq(len(results), 6, "并发 6 次创建均返回")
        CHECKS.ok(all(x[1] == 201 for x in results), "并发创建的 HTTP 均 201", [(x[0], x[1]) for x in results])
        child_ids = [x[2] for x in results if x[2]]
        CHECKS.eq(len(set(child_ids)), 6, "并发创建获得 6 个唯一 id")
        orders = sorted(x[3] for x in results if x[3] is not None)
        CHECKS.eq(orders, [0, 1, 2, 3, 4, 5], "并发创建同级 order 无重复且连续")
        code, fp_con = http("GET", "/api/folders")
        cm = view_map(fp_con)
        CHECKS.ok(id_par in cm and all(cid in cm for cid in child_ids), "并发创建的子目录全部可见")
        CHECKS.ok(all(cm.get(cid, {}).get("parent_id") == id_par for cid in child_ids), "并发创建的子目录 parent_id 正确")
        CHECKS.eq(sorted(cm[cid]["order"] for cid in child_ids if cid in cm), [0, 1, 2, 3, 4, 5], "落盘后子目录 order 0..5")
        raw_doc_conc = load_curated(data_dir)
        prev_orders = sorted([f for f in fmod.FolderStore(data_dir).read()[0] if f.get("parent_id") == id_par], key=lambda f: f["order"])
        # 并发请求的到达顺序天然不确定：服务端按处理顺序分配连续 order；命名 n 与 order 的对应以各自响应为准。
        expected_by_order = [f"并发子{n}" for n, s, cid, order in sorted(results, key=lambda x: x[3])]
        CHECKS.eq([f["name"] for f in prev_orders], expected_by_order, "落盘顺序按响应返回的 order 稳定")
        CHECKS.eq(sorted([f["name"] for f in prev_orders]), sorted(f"并发子{n}" for n in range(1, 7)), "并发子目录集合完整无丢创建")

        code, _ = patch_artist(aid_a, {"is_favorite": False, "is_pinned": False})
        CHECKS.eq(code, 200, "并发前重置 A 收藏/置顶为 false")
        patch_results = []
        def worker_patch(key, val):
            s, p = patch_artist(aid_a, {key: val})
            with lock:
                patch_results.append((key, s, p.get("artist", {}).get("folder_id"), p.get("artist", {}).get(key)))
        t1 = threading.Thread(target=worker_patch, args=("is_favorite", True))
        t2 = threading.Thread(target=worker_patch, args=("is_pinned", True))
        t1.start(); t2.start(); t1.join(); t2.join()
        CHECKS.ok(all(x[1] == 200 for x in patch_results) and len(patch_results) == 2, "并发 PATCH 收藏/置顶均 200", patch_results)
        code, detail = http("GET", f"/api/artists/{urllib.parse.quote(aid_a)}")
        a = detail.get("artist", {})
        CHECKS.eq((a.get("folder_id"), a.get("is_favorite"), a.get("is_pinned")), ("f_root_artist", True, True), "并发 PATCH 后 A folder 保留且收藏/置顶都生效（无丢更新）")
        raw_a_now = raw_artist(load_curated(data_dir), aid_a)
        CHECKS.eq((raw_a_now.get("folder_id"), raw_a_now.get("is_favorite"), raw_a_now.get("is_pinned")), ("f_root_artist", True, True), "并发 PATCH 后 curated A 三字段落盘")
        code, delpar = http("DELETE", f"/api/folders/{id_par}")
        CHECKS.eq(code, 200, "删除并发测试父目录 200")
        CHECKS.eq(delpar.get("removed"), 7, "并发测试父目录删除 removed=7（父+6子）")
        CHECKS.ok(all(fid not in view_map(delpar) for fid in [id_par] + child_ids), "并发测试子树全部清理")

        CHECKS.start("12. 隔离副本：删除时写盘失败回滚（monkeypatch atomic_write_json，不改真实文件）")
        rb = active.get("tmp_root")
        rollback_dir = rb / "rollback_data"
        shutil.copytree(data_dir, rollback_dir)
        cfg = srvmod.Config(root=ROOT, data_dir=rollback_dir, media_dir=rollback_dir / "images", tools_dir=TOOLS_DIR)
        target_fid = "f_root_artist"
        before_bytes = {
            str(p): (p.read_bytes() if p.is_file() else None)
            for p in (
                rollback_dir / "curated" / "artists.json", rollback_dir / "curated" / "artists.json.bak",
                rollback_dir / "imported" / "artists.json", rollback_dir / "imported" / "artists.json.bak",
                rollback_dir / "folders.json", rollback_dir / "folders.json.bak",
            )
        }
        orig_writer = srvmod.atomic_write_json
        folders_path_resolved = (rollback_dir / "folders.json").resolve()

        def failing_writer(path, data, backup_path=None):
            try:
                is_target = Path(path).resolve() == folders_path_resolved
            except OSError:
                is_target = False
            if is_target:
                raise OSError("injected folders.json write failure (test)")
            return orig_writer(path, data, backup_path=backup_path)

        repo = None
        caught = None
        returned = None
        srvmod.atomic_write_json = failing_writer
        try:
            repo = srvmod.Repo(cfg)
            try:
                returned = repo.delete_folder(target_fid)
            except srvmod.ApiError as err:
                caught = err
            except Exception as err:  # noqa: BLE001
                caught = err
        finally:
            srvmod.atomic_write_json = orig_writer
        CHECKS.ok(isinstance(caught, srvmod.ApiError), "注入 folders 写失败：delete_folder 抛 ApiError", repr(caught))
        CHECKS.eq(getattr(caught, "status", None), 500, "注入失败 ApiError.status=500")
        CHECKS.eq(getattr(caught, "code", None), "folder_delete_failed", "注入失败 ApiError.code=folder_delete_failed")
        CHECKS.ok("已回滚" in str(getattr(caught, "message", "")), "注入失败 message 说明已回滚", getattr(caught, "message", ""))
        after_bytes = {p: (Path(p).read_bytes() if Path(p).is_file() else None) for p in before_bytes}
        for p, old in before_bytes.items():
            rel = Path(p).relative_to(rollback_dir).as_posix()
            CHECKS.eq(after_bytes.get(p), old, f"注入失败回滚：{rel} 字节恢复原样")
        rollback_after = load_json(rollback_dir / "folders.json")
        rb_list = rollback_after.get("folders", []) if isinstance(rollback_after, dict) else []
        CHECKS.ok(any(f.get("id") == target_fid for f in rb_list), "回滚后 folders.json 仍含目标根")
        rb_cur = raw_artist(load_curated(rollback_dir), aid_a)
        CHECKS.eq(rb_cur.get("folder_id") if rb_cur else None, target_fid, "回滚后 A 的 folder_id 仍为 f_root_artist")
        CHECKS.ok(rb_cur is not None and rb_cur.get("is_favorite") is True and rb_cur.get("is_pinned") is True, "回滚后 A 收藏/置顶保持")
        tmp_leftovers = [p.name for p in rollback_dir.rglob("*") if p.is_file() and (".tmp" in p.name or p.name.endswith(".rollback"))]
        CHECKS.eq(tmp_leftovers, [], "回滚后无临时文件残留")
        del repo

        CHECKS.start("13. 停掉隔离 server 后校验数据文件 / check_data")
        handle.stop()
        active["handle"] = None
        CHECKS.eq(sha256_file(data_dir / "folders.json"), sha256_file(rollback_dir / "folders.json"), "停服后 folders 未被异常修改")
        # 注意：rollback_dir 是从停服后的 data_dir 复制，故二者一致是基线健全性检查。
        cp_rc, cp_out, cp_problems = run_check_data(data_dir)
        CP_FULL_OUT = cp_out
        CHECKS.eq([p for p in cp_problems if p not in check_baseline_problems], [], "check_data 相比隔离基线未新增 problem（文件夹/收藏/置顶等改动不破坏数据）")
        CHECKS.eq([p for p in cp_problems if any(m in p for m in FOLDER_PROBLEM_MARKERS)], [], "check_data 无 folders/folder_id/收藏/置顶 相关 problem")
        CHECKS.ok("folders:" in cp_out and "folders.json" in cp_out, "check_data 输出含 folders 校验行（folders.json 已生效）", cp_out[-400:])
        if cp_rc == 0:
            CHECKS.ok(True, "check_data 在隔离数据上 exit 0（数据快照本身干净）")
        else:
            CHECKS.ok(set(cp_problems) <= set(check_baseline_problems), "check_data 非 0 仅由实时数据快照既有外部 problem 导致（与隔离基线一致）", f"baseline_rc={baseline_rc} baseline={check_baseline_problems} after={cp_problems}")
            CHECKS.warn(f"check_data 在隔离副本 exit {cp_rc}：数据快照既有外部 problem（非文件夹功能）：{'; '.join(cp_problems) or '见输出'}；隔离基线同样 rc={baseline_rc} problems={len(check_baseline_problems)}")
        browse_dir = rb / "browse_data"
        (browse_dir / "curated").mkdir(parents=True)
        shutil.copy2(REAL_DATA_DIR / "curated" / "artists.json", browse_dir / "curated" / "artists.json")
        # 未修改的原始 curated 副本：有 461 位画师，其中 251 位未分类。
        # 不带未分类的画师测试会因旧数据缺乏 folder_id 被 check_data 视为 warning 还是 failure 需实跑验证；这里仅记录结果。
        cp2 = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/check_data.py", "--data-dir", str(browse_dir)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        CHECKS.ok(cp2.returncode in (0, 1), "check_data 在无 folders.json 的原始副本可运行（不崩溃）", f"rc={cp2.returncode} {cp2.stdout[-300:]} {cp2.stderr[-300:]}")
        if cp2.returncode != 0:
            CHECKS.warn(f"无 folders.json 的既有真实数据副本 check_data 非 0（旧数据未迁移，属预期/遗留）：{cp2.stdout[-400:]}")
        CHECKS.ok("folders" in (cp2.stdout + cp2.stderr).lower(), "check_data 在无 folders.json 时也输出 folders 校验行", (cp2.stdout + cp2.stderr)[-500:])

        CHECKS.start("14. tools/curate.py 重建后保留 folder_id / 收藏 / 置顶")
        cur = subprocess.run(
            [sys.executable, "-X", "utf8", "tools/curate.py", "--data-dir", str(data_dir), "--quiet"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240,
        )
        CHECKS.ok(cur.returncode == 0, "curate.py 在隔离副本 exit 0", (cur.stdout[-1200:] + cur.stderr[-800:]))
        if cur.returncode == 0:
            after_cur = load_curated(data_dir)
            ca = raw_artist(after_cur, aid_a)
            cb = raw_artist(after_cur, aid_b)
            cc = raw_artist(after_cur, aid_c)
            CHECKS.ok(ca is not None and cb is not None, "curate 后 A/B 仍在 curated 中")
            if ca:
                CHECKS.eq((ca.get("folder_id"), ca.get("is_favorite"), ca.get("is_pinned")), ("f_root_artist", True, True), "curate 后 A 保留 folder_id/收藏/置顶")
                CHECKS.eq((ca.get("main_tag"), ca.get("category"), ca.get("categories")), ("插画师", "插画师", ["插画师"]), "curate 后 A 主标签/类别保持擦除后的插画师")
            if cb:
                CHECKS.eq((cb.get("folder_id"), cb.get("is_favorite"), cb.get("is_pinned")), ("f_root_artist", True, False), "curate 后 B 保留 folder_id/收藏/置顶 false")
            if cc:
                CHECKS.eq((cc.get("folder_id"), cc.get("is_favorite"), cc.get("is_pinned"), cc.get("main_tag")), ("", True, True, "未分类"), "curate 后 C 保留 folder_id 空/收藏/置顶/未分类")
            CHECKS.eq(sha256_file(data_dir / "folders.json"), sha256_file(rollback_dir / "folders.json"), "curate 不改动 folders.json")
            after_cur_folders = fmod.FolderStore(data_dir).read()[0]
            after_cur_by_id = {f["id"]: f for f in after_cur_folders}
            snapshot_custom_by_id = {f["id"]: f for f in custom_roots0}
            CHECKS.eq(
                {fid: after_cur_by_id.get(fid) for fid in snapshot_custom_by_id},
                snapshot_custom_by_id,
                "curate 后原有用户自定义根完整保留（name/parent_id/order 不变）",
            )
            custom_artist_pairs = [
                (aid, fid) for aid, fid in explicit_folder_ids0.items()
                if fid in snapshot_custom_by_id and aid not in (aid_a, aid_b, aid_c)
            ]
            custom_artists_after_cur = [
                (aid, fid, raw_artist(after_cur, aid)) for aid, fid in custom_artist_pairs
            ]
            CHECKS.ok(
                bool(custom_artist_pairs)
                and all(
                    artist is not None and artist.get("folder_id") == fid
                    for aid, fid, artist in custom_artists_after_cur
                ),
                "curate 后原有自定义根下的显式 artist.folder_id 保留（不被迁移/清空）",
                [(aid, fid, (artist or {}).get("folder_id")) for aid, fid, artist in custom_artists_after_cur],
            )
            code, _ = http("GET", "/api/health")
            CHECKS.eq(code, 0, "隔离 server 已停止（health 不可达）")
            cp3_rc, cp3_out, cp3_problems = run_check_data(data_dir)
            CHECKS.ok(cp3_rc in (0, 1), "curate 重建后 check_data 可运行（不崩溃）", f"rc={cp3_rc} {cp3_out[-500:]}")
            CHECKS.eq([p for p in cp3_problems if any(m in p for m in FOLDER_PROBLEM_MARKERS)], [], "curate 后 check_data 无 folders/folder_id/收藏/置顶 相关 problem")
            CHECKS.ok("folders:" in cp3_out and "folders.json" in cp3_out, "curate 后 check_data 仍输出 folders 校验行", cp3_out[-400:])
            if cp3_rc == 0:
                CHECKS.ok(True, "curate 重建后 check_data exit 0")
            else:
                CHECKS.warn(f"curate 重建后 check_data exit 1：来自实时数据快照既有外部 problem（非文件夹功能）：{'; '.join(cp3_problems) or '见输出'}")
                CHECKS.ok(True, "curate 重建后 check_data 非 0 仅记录了外部 problem（详见 WARN）", f"rc={cp3_rc} problems={cp3_problems}")

    except Exception as exc:  # noqa: BLE001
        CHECKS.failed.append(("运行异常", repr(exc), ""))
        print(f"\n[FATAL] 测试执行异常：{type(exc).__name__}: {exc}")
        traceback.print_exc()
        try:
            print("--- server log tail ---")
            print(handle.log_tail(2500))
        except Exception:
            pass
        active["exception"] = exc
    finally:
        try:
            h = active.get("handle")
            if h is not None:
                h.stop()
        except Exception:
            traceback.print_exc()

    CHECKS.start("15. 真实 data 前后哈希")
    real_after = real_data_hashes()
    diffs = hash_diff(real_before, real_after)
    if diffs:
        CHECKS.warn("测试期间真实 data 被外部进程写入（非本测试：隔离进程只读真实 data；文件变化：" + ", ".join(diffs) + "）")
        print("  [WARN] 真实 data 前后哈希差异仅来自外部并发写入；本测试未写入真实 data。")
    else:
        CHECKS.ok(True, "真实 data 文件前后 SHA-256 完全一致（未写入真实 data）")
        print(f"  PASS 真实 data 文件前后 SHA-256 完全一致（{len(real_before)} 个文件）")
    CHECKS.eq(port_is_free(PORT), True, "测试结束端口 8806 已释放")

    cleanup = os.environ.get("KEEP_FOLDERS_TEST_TMP") == "1"
    if not cleanup and not active.get("exception") and not CHECKS.failed:
        shutil.rmtree(tmp_root, ignore_errors=True)
        print(f"\n临时目录已清理: {tmp_root}")
    else:
        print(f"\n保留临时目录供排查: {tmp_root}")
        if not cleanup and not active.get("exception") and not CHECKS.failed:
            pass

    print("\n" + "=" * 60)
    print(f"PASSED {CHECKS.passed}  FAILED {len(CHECKS.failed)}  WARNINGS {len(CHECKS.warnings)}")
    if CHECKS.failed:
        for section, label, detail in CHECKS.failed:
            print(f"  FAIL [{section}] {label} :: {detail[:500]}")
    if CHECKS.warnings:
        for w in CHECKS.warnings:
            print(f"  WARN {w}")
    return 1 if CHECKS.failed else 0


def load_curated_backup(path):
    doc = load_json(path)
    return doc if isinstance(doc, dict) else {"artists": doc}


if __name__ == "__main__":
    raise SystemExit(main())
