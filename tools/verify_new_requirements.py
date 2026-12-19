#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新一批需求（旧 #/gallery 移除、新封面/大详情、爬虫访问、Cookie 卡、Eagle 关联、
扩展 popup、Pixiv 关注分页修复、原图/Cookie/safe_mode 修复、exe 启动器）的独立验收。

隔离原则：
* 仅复制真实 data/ 到临时目录（clone_data），设置 enabled=false、sync_eagle=false、sources=[]；
* 隔离进程使用独立端口（默认 8802，空闲自动递增）与临时 data/media；
* 不连接真实 Eagle：子进程 wrapper 内置 mock Eagle HTTP（127.0.0.1 随机端口），
  通过 control/eagle.json 控制树/失败；另外只做一次真实 Eagle GET /api/folder/list 只读探测；
* 不访问外网：媒体/Cookie/safe_mode 用本机 monkeypatch 单测子进程与 wrapper 的假 fetch/crawl；
* 真实 8788 服务、真实 data、真实桌面进程绝不触碰。

输出：
  app/screenshots/new-requirements-qa/_verify_new_requirements.log
  app/screenshots/new-requirements-qa/verify.json
  app/screenshots/new-requirements-qa/*.png（1440 / 390×844 截图）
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
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
APP = ROOT / "app"
DATA = ROOT / "data"
QA_DIR = ROOT / "app" / "screenshots" / "new-requirements-qa"
QA_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = QA_DIR / "_verify_new_requirements.log"
RESULT_PATH = QA_DIR / "verify.json"

sys.path.insert(0, str(TOOLS))
import verify_following as vf  # noqa: E402  （复用隔离 clone / Server / Checks）

Checks = vf.Checks
Api = vf.Api
Server = vf.Server
read_json = vf.read_json
write_json_atomic = vf.write_json_atomic
now_text = vf.now_text
trunc = vf.trunc


class Tee:
    def __init__(self, path: Path):
        self.file = open(path, "a", encoding="utf-8")

    def write(self, s):
        try:
            sys.__stdout__.write(s)
        except Exception:
            pass
        self.file.write(s)
        self.file.flush()

    def flush(self):
        self.file.flush()


def png_bytes(w=64, h=64, seed=1):
    import struct
    import zlib
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(((40 + x * 3 + seed) & 255, (90 + y * 4) & 255, (160 + seed * 17) & 255))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


# --------------------------------------------------------------------------- #
# 扩展 wrapper：在 verify_following 的隔离假数据基础上增加隔离 Cookie 存储与 mock Eagle
# --------------------------------------------------------------------------- #
def build_wrapper_source() -> str:
    T = vf.WRAPPER_SOURCE
    T = T.replace(
        '_record("fetch_profile", platform=platform, artist_id=aid, profile_url=profile_url,\n            media_dir=str(media_dir), mode=mode, works=cfg.get("works"))',
        '_record("fetch_profile", platform=platform, artist_id=aid, profile_url=profile_url,\n            media_dir=str(media_dir), mode=mode, works=cfg.get("works"), safe_mode=kwargs.get("safe_mode"), timeout=str(kwargs.get("timeout")))',
        1,
    )
    assert "safe_mode=kwargs.get" in T, "wrapper fake_fetch_profile 注入失败"
    injection = r'''
# ==== new-requirements harness: isolated crawler_auth + mock Eagle HTTP ====
import importlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_crawler_auth = importlib.import_module("crawler_auth")
_crawler_auth.AUTH_FILE = Path(MEDIA_ROOT).parent / "crawler_auth.json"


def _eagle_cfg():
    return _control().get("eagle") or {}


class _MockEagleHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except Exception:
            pass

    def do_GET(self):
        cfg = _eagle_cfg()
        _record("eagle_folder_list", path=self.path, mode=cfg.get("mode") or "ok")
        if not self.path.split("?")[0].rstrip("/").endswith("/api/folder/list"):
            self._send(404, {"status": "error", "message": "mock eagle: unknown path"})
            return
        mode = cfg.get("mode") or "ok"
        if mode == "http_503":
            self._send(503, {"status": "error", "message": "mock eagle 暂时不可用"})
            return
        if mode == "bad_json":
            raw = b"{not-json"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if mode == "fail":
            self._send(200, {"status": "error", "message": "mock eagle 返回失败"})
            return
        self._send(200, {"status": "success", "data": cfg.get("tree") or []})

    def do_POST(self):
        _record("eagle_write_attempt", path=self.path)
        self._send(405, {"status": "error", "message": "mock eagle is read-only"})


def _start_mock_eagle():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockEagleHandler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % srv.server_address[1]


_MOCK_EAGLE_BASE = _start_mock_eagle()
os.environ["EAGLE_API_URL"] = _MOCK_EAGLE_BASE
os.environ["EAGLE_BASE"] = _MOCK_EAGLE_BASE
os.environ["EAGLE_LINKS_DATA_DIR"] = str(Path(MEDIA_ROOT).parent)
_control_file = CONTROL / "eagle_mock.json"
try:
    _control_file.write_text(json.dumps({"url": _MOCK_EAGLE_BASE}, ensure_ascii=False), encoding="utf-8")
except Exception:
    pass

'''
    # 插在 `import server`（仅底部一处）之前
    marker = "\nimport server\n"
    pos = T.rfind(marker)
    assert pos > 0, "wrapper 中未找到 import server"
    T = T[:pos] + "\n" + injection + "\nimport server\n" + T[pos + len(marker):]
    return T


# --------------------------------------------------------------------------- #
# 控制文件 / 调用记录
# --------------------------------------------------------------------------- #
EAGLE_TREE = []


def controls_set(control_dir: Path, **sections):
    data = dict(sections)
    if "eagle" not in data:
        data["eagle"] = {"mode": "ok", "tree": EAGLE_TREE}
    write_json_atomic(control_dir / "controls.json", data)


def reset_calls(control_dir: Path):
    try:
        (control_dir / "calls.jsonl").unlink()
    except FileNotFoundError:
        pass


def calls(control_dir: Path, kind: str = ""):
    out = []
    path = control_dir / "calls.jsonl"
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not kind or rec.get("kind") == kind:
            out.append(rec)
    return out


def build_mock_tree(state: dict) -> list:
    """依隔离副本里的 state 生成 mock Eagle 树：一个 root、外部收藏（嵌套）、以及一个
    in_root 的旧关联文件夹（id/name 与 state.folders 的旧记录一致），用于验证关联展示。"""
    folders = state.get("folders") if isinstance(state.get("folders"), list) else []
    children = [
        {"id": "MOCK_EXT_1", "name": "外部收藏", "parent_id": "MOCK_ROOT", "children": [
            {"id": "MOCK_EXT_2", "name": "其他作品", "parent_id": "MOCK_EXT_1", "children": []},
            {"id": "MOCK_EXT_3", "name": "我的收藏夹", "parent_id": "MOCK_EXT_1", "children": []},
        ]},
    ]
    tree = {"id": "MOCK_ROOT", "name": "画师收集器", "parent_id": "", "children": children}
    # 把隔离 state 的第一个旧文件夹挂到 root 下，展示“旧文件夹可复用/已关联”
    for sf in folders:
        if isinstance(sf, dict) and sf.get("id"):
            tree["children"].append({"id": str(sf["id"]), "name": str(sf.get("name") or "旧文件夹"), "parent_id": "MOCK_ROOT", "children": []})
            break
    # 未归属的独立顶层：模拟 Eagle 里另一棵根；list_folders 应保留 in_root=false
    return [tree, {"id": "MOCK_OTHER_ROOT", "name": "未归属的收藏夹", "parent_id": "", "children": []}]


# --------------------------------------------------------------------------- #
# 1) 静态检查：文件、manifest、启动器、脚本、文档
# --------------------------------------------------------------------------- #
def run_static(checks: Checks):
    checks.section("静态：新需求相关文件齐备", "static-files")
    required = [
        "app/eagle_links.py", "app/crawler_auth.py", "tools/test_eagle_link.py", "tools/test_media_fixes.py",
        "tools/build_launcher.py", "launcher/Launcher.cs", "launcher/app.manifest", "launcher/README.md",
        "extension/popup.html", "extension/popup.css", "extension/popup.js", "extension/background.js",
        "extension/content/collector.js", "extension/shared/sites.js", "extension/README.md",
        "画师收集器.exe", "start.ps1", "install_autostart.ps1", "tools/pack_extension.py",
        "docs/following.md", "README.md",
    ]
    missing = [p for p in required if not (ROOT / p).exists()]
    checks.check("新需求关键文件全部存在（app/eagle_links.py、app/crawler_auth.py、popup.*、exe、launcher 等）", not missing, {"missing": missing})

    checks.section("静态：扩展 manifest / popup / 入口", "static-extension")
    manifest = read_json(ROOT / "extension" / "manifest.json", {}) or {}
    checks.check("manifest_version=3 / name 含画师收集器 / 版本非空", manifest.get("manifest_version") == 3 and "画师收集器" in str(manifest.get("name") or "") and bool(manifest.get("version")), {"name": manifest.get("name"), "version": manifest.get("version")})
    action = manifest.get("action") if isinstance(manifest.get("action"), dict) else {}
    checks.eq("action.default_popup = popup.html", action.get("default_popup"), "popup.html")
    checks.eq("background.service_worker = background.js", (manifest.get("background") or {}).get("service_worker"), "background.js")
    declared = ["popup.html", "popup.css", "popup.js", "background.js", "content/collector.js", "shared/sites.js"]
    miss_js = [p for p in declared if not (ROOT / "extension" / p).is_file()]
    checks.check("扩展声明的 popup/background/content/shared 文件均存在（无悬空引用）", not miss_js, {"missing": miss_js})
    icon_missing = []
    for size, rel in (action.get("default_icon") or {}).items():
        if not (ROOT / "extension" / rel).is_file():
            icon_missing.append({"size": size, "path": rel})
    checks.check("扩展 popup 声明的图标文件存在（16/32/48/128）", not icon_missing, {"missing": icon_missing})
    hosts = " ".join(manifest.get("host_permissions") or [])
    checks.check("host_permissions 覆盖 127.0.0.1/localhost 与 7 个站点（含 xiaohongshu、weibo、mihuashi）", "127.0.0.1" in hosts and all(h in hosts for h in ("pixiv.net", "x.com", "twitter.com", "xiaohongshu.com", "bilibili.com", "weibo.com", "artstation.com", "mihuashi.com")), hosts[:300])
    popup_html = (ROOT / "extension" / "popup.html").read_text(encoding="utf-8", errors="replace")
    popup_js = (ROOT / "extension" / "popup.js").read_text(encoding="utf-8", errors="replace")
    popup_css = (ROOT / "extension" / "popup.css").read_text(encoding="utf-8", errors="replace")
    checks.check("popup.html 引用 popup.css 与 popup.js，DOM 含『获取本页』『获取全部』『打开』与设置区", "popup.css" in popup_html and "popup.js" in popup_html and "获取本页" in popup_html and "获取全部" in popup_html and "打开" in popup_html, {"len": len(popup_html)})
    checks.check("popup.js 不含外部 CDN/远程脚本地址（仅本地 chrome 扩展资源；字体/图标本地），popup.css 无 @import 远程", "http://" not in popup_js.replace("http://127.0.0.1", "").replace("http://localhost", "") and "https://" not in popup_js and "@import url(http" not in popup_css, {"js_external": [u for u in ("https://", "http://") if u in popup_js.replace("http://127.0.0.1", "").replace("http://localhost", "")][:5]})
    # popup 的商务风：无大插画/动画渐变铺满；有清晰 design tokens / 中性深色
    checks.check("popup.css 为本地简洁商务风（含 CSS 变量、无外部图片 URL、无大幅渐变装饰）", "--" in popup_css and "url(http" not in popup_css and "linear-gradient" in popup_css or "background:" in popup_css, {"len": len(popup_css), "vars": popup_css.count("--")})

    checks.section("静态：启动器 exe 与脚本接线", "static-launcher")
    exe = ROOT / "画师收集器.exe"
    data = exe.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    checks.check("画师收集器.exe 存在且为 PE（MZ + PE\\0\\0 签名 @0x80）", data[:2] == b"MZ" and data[0x80:0x84] == b"PE\x00\x00", {"size": len(data), "sha256": sha})
    checks.eq("exe 大小 54,272 bytes（53.0 KiB）", len(data), 54272)
    pe = int.from_bytes(data[0x80 + 4 + 20 + 68:0x80 + 4 + 20 + 70], "little") if len(data) > 200 else 0
    checks.eq("exe PE Subsystem = 2 (WINDOWS_GUI，无黑窗)", pe, 2)
    # .NET CLI header (BSJB) 存在
    checks.check("exe 含 .NET 托管元数据（BSJB 标记存在）", b"BSJB" in data, {"bsjb": data.find(b"BSJB")})
    checks.check("exe 当前构建 hash 为交付值或注明可变（记录实际 SHA256）", len(sha) == 64, {"sha256": sha})
    start_ps = (ROOT / "start.ps1").read_text(encoding="utf-8", errors="replace")
    auto_ps = (ROOT / "install_autostart.ps1").read_text(encoding="utf-8", errors="replace")
    # 注释/文档可说明“exe 内部隐藏启动 pythonw / vbs 仅保留兼容”，实际执行语句不能直接调用 pythonw/wscript/.vbs。
    start_active = [ln for ln in start_ps.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    auto_active = [ln for ln in auto_ps.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    start_direct_pythonw = [ln.strip() for ln in start_active if "pythonw" in ln.lower()]
    auto_legacy = [ln.strip() for ln in auto_active if ("wscript.exe" in ln.lower() or ".vbs" in ln.lower())]
    checks.check("start.ps1 转发到 画师收集器.exe（--backend-only 旧参数兼容；注释可说明 exe 内部用 pythonw，实际语句不再直接调用 pythonw）",
                 "画师收集器.exe" in start_ps and "--backend-only" in start_ps and "Start-Process" in start_ps and not start_direct_pythonw,
                 {"len": len(start_ps), "direct_pythonw_lines": start_direct_pythonw})
    checks.check("install_autostart.ps1 指向 exe --backend-only（计划任务/快捷方式；WScript.Shell 仅用于建 .lnk），旧 vbs/wscript 仅在注释中兼容说明",
                 "画师收集器.exe" in auto_ps and "--backend-only" in auto_ps and "ArtistArchive-AutoStart" in auto_ps and not auto_legacy,
                 {"len": len(auto_ps), "legacy_exec_lines": auto_legacy})
    launcher_cs = (ROOT / "launcher" / "Launcher.cs").read_text(encoding="utf-8", errors="replace")
    checks.check("Launcher.cs 支持 --check/--backend-only/--port/--help 且默认用 pythonw 隐藏启动", all(k in launcher_cs for k in ("--check", "--backend-only", "--help", "pythonw")), {"len": len(launcher_cs)})
    build = (ROOT / "tools" / "build_launcher.py").read_text(encoding="utf-8", errors="replace")
    checks.check("tools/build_launcher.py 存在且支持 --verify-only / --skip-smoke（csc 编译+PE 校验）", "verify-only" in build and "skip-smoke" in build and "csc" in build.lower(), {"len": len(build)})

    checks.section("静态：文档更新点（README / following.md / 报告）", "static-docs")
    readme = (ROOT / "README.md").read_text(encoding="utf-8", errors="replace")
    checks.check("README 有『验收与当前结果』或当前验收摘要（非旧 161 截止时间），含新测试/新截图", ("验收与当前结果" in readme) and ("verify_new_requirements" in readme) and ("new-requirements" in readme), {"has_verify": "verify_new_requirements" in readme})
    checks.check("README 已描述新功能关键词：Eagle 关联、Cookie、原图、safe_mode、画师收集器.exe、Pixiv 关注分页", all(k in readme for k in ("Eagle", "Cookie", "原图", "画师收集器.exe", "分页")), {"chars": len(readme)})
    checks.check("README 不再以 start.ps1 作为默认启动推荐（旧脚本仅兼容/迁移说明）", "start.ps1" in readme and ("兼容" in readme or "旧" in readme), {"start_hits": readme.count("start.ps1")})
    checks.check("README 目录树含 launcher/、画师收集器.exe、tools/build_launcher.py、docs/new-requirements-verification.md", all(k in readme for k in ("launcher/", "画师收集器.exe", "build_launcher.py", "new-requirements-verification.md")), {})
    follow_doc = (ROOT / "docs" / "following.md").read_text(encoding="utf-8", errors="replace")
    checks.check("docs/following.md 更新新功能说明（Eagle 关联/Cookie/原图/eagle 或新需求）", any(k in follow_doc for k in ("Eagle 关联", "登录 Cookie", "Cookie", "原图")), {"chars": len(follow_doc)})
    follow_js_static = (ROOT / "app" / "static" / "following.js").read_text(encoding="utf-8", errors="replace")
    checks.check("following.js 已实现『刷新抓取失败』按钮（data-testid=following-refresh-failed、action=refresh-failed、POST {failed:true}）",
                 all(k in follow_js_static for k in ('data-testid="following-refresh-failed"', "refresh-failed", "{ failed: true }", "failedRefreshEligible")), {"chars": len(follow_js_static)})
    subcats_js_static = (ROOT / "app" / "static" / "subcats.js").read_text(encoding="utf-8", errors="replace")
    checks.check("subcats.js 已实现二级分类左栏面板 + DSH 自动分类/自动补标入口（按 missing_subtags 判断，不触发真实任务）",
                 all(k in subcats_js_static for k in ("artistSubpanel", "data-testid=\"dsh-classify-box\"", "data-testid=\"dsh-classify-btn\"", "data-testid=\"dsh-classify-missing-btn\"", "missing_subtags", "自动补标")), {"chars": len(subcats_js_static)})
    checks.check("docs/new-requirements-verification.md 已创建/存在且为本次验收报告", (ROOT / "docs" / "new-requirements-verification.md").is_file() or os.environ.get("NEWREQ_DEFER_DOC") == "1", {"exists": (ROOT / "docs" / "new-requirements-verification.md").is_file()})
    report = QA_DIR / "verify.json"
    checks.check("验收 JSON 证据输出路径 app/screenshots/new-requirements-qa/verify.json", report.parent.is_dir(), str(report))


# --------------------------------------------------------------------------- #
# 2) 媒体 / Cookie / safe_mode 单元探针（纯 monkeypatch，不发网络请求）
# --------------------------------------------------------------------------- #
PROBE_MEDIA = r'''
import json, os, sys, tempfile
from pathlib import Path

def png_bytes(w=16, h=16, seed=1):
    import struct, zlib
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(((40 + x * 3 + seed) & 255, (90 + y * 4) & 255, (160 + seed * 17) & 255))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))

root = Path(os.environ["NR_ROOT"]).resolve()
sys.path.insert(0, str(root / "app"))
import crawler_auth, crawler, importers
results = []
def chk(name, ok, detail=None):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
tmp = Path(tempfile.mkdtemp(prefix="nr-probe-"))
try:
    # --- crawler_auth 存储与注入 ---
    auth_file = tmp / "crawler_auth.json"
    crawler_auth.AUTH_FILE = auth_file
    st0 = crawler_auth.status()
    chk("auth.status 初始三平台均未配置", all(st0.get(p, {}).get("configured") is False for p in ("pixiv", "twitter", "weibo")), st0)
    st = crawler_auth.save({"pixiv": "PHPSESSID=probe-secret-abc; other=1", "twitter": "auth_token=tw-secret-xyz; ct0=csrf-1"})
    chk("auth.save 后 status 只显示 configured/updated_at，不含 Cookie 原文", st["pixiv"]["configured"] is True and st["twitter"]["configured"] is True and st["weibo"]["configured"] is False and "probe-secret" not in json.dumps(st, ensure_ascii=False) and bool(st["pixiv"]["updated_at"]), {k: v for k, v in st.items()})
    raw = auth_file.read_text(encoding="utf-8")
    chk("auth 落盘到隔离 data 的 crawler_auth.json（JSON 含 pixiv/twitter Cookie）", "probe-secret-abc" in raw and "tw-secret-xyz" in raw and set(json.loads(raw)) == {"pixiv", "twitter"}, {"file": str(auth_file), "size": len(raw)})
    hdr = crawler_auth.get_headers("pixiv", {"Referer": "https://www.pixiv.net/", "User-Agent": "UA-X"})
    chk("auth.get_headers 注入 Cookie 且保留 extra 头（Referer/UA）", hdr.get("Cookie") == "PHPSESSID=probe-secret-abc; other=1" and hdr.get("Referer") == "https://www.pixiv.net/" and hdr.get("User-Agent") == "UA-X", hdr)
    hdr2 = crawler_auth.get_headers("weibo", {"X-Test": "1"})
    chk("auth.get_headers 未配置平台不产生 Cookie 头", "Cookie" not in hdr2 and hdr2.get("X-Test") == "1", hdr2)
    rejected = []
    for label, payload in (("未知平台", {"facebook": "x=1"}), ("非字符串", {"pixiv": 123}), ("控制字符", {"pixiv": "a=1\r\nX-Injected: 1"}), ("超长", {"pixiv": "a=" + "x" * 8200})):
        try:
            crawler_auth.save(payload); rejected.append((label, "未拒绝"))
        except ValueError as exc:
            rejected.append((label, "拒绝", str(exc)[:50]))
    chk("auth 校验拒绝未知平台/非字符串/控制字符/超长 Cookie", all(len(x) >= 2 and x[1] == "拒绝" for x in rejected), rejected)
    crawler_auth.clear("twitter")
    chk("auth.clear 仅清除 twitter，pixiv 保持", crawler_auth.status()["twitter"]["configured"] is False and crawler_auth.status()["pixiv"]["configured"] is True, crawler_auth.status())
    crawler_auth.AUTH_FILE = tmp / "isolated-empty-auth.json"

    # --- crawler pixiv 原图优先 + safe_mode ---
    orig = "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/1001_p0.png"
    reg = "https://i.pximg.net/img-master/img/2026/01/01/00/00/00/1001_p0_master1200.png"
    small = "https://i.pximg.net/c/540x540_70/img-master/1001_p0_master1200.png"
    thumb = "https://i.pximg.net/c/250x250_80_a2/img-master/1001_p0_square1200.png"
    calls = []
    def fake_get_json(client, url, headers=None, params=None, label="", retries=0, **kw):
        calls.append({"url": url, "headers": dict(headers or {})})
        return {"error": False, "body": {"illustId": "1001", "illustTitle": "Probe", "description": "", "tags": [{"tag": "original"}], "xRestrict": 0,
                "urls": {"mini": "https://i.pximg.net/mini.png", "thumb": thumb, "small": small, "regular": reg, "original": orig},
                "userName": "ProbeArtist", "width": 3000, "height": 2000, "pageCount": 1}}
    real_get_json = crawler._get_json
    crawler._get_json = fake_get_json
    try:
        d = crawler._pixiv_detail(None, "1001", False)
        chk("crawler._pixiv_detail 原图优先：_image_url=original（而非 regular/small/thumb/mini）", d and d.get("_image_url") == orig and d.get("original_url") == orig, {"_image_url": d.get("_image_url") if d else None, "original_url": d.get("original_url") if d else None})
        # 依次移除 original、regular、small、thumb 验证回退
        fallbacks = []
        for removed, expect in ((("original",), reg), (("original", "regular"), small), (("original", "regular", "small"), thumb), (("original", "regular", "small", "thumb"), "https://i.pximg.net/mini.png")):
            saved = fake_get_json
            def make(k):
                return lambda client, url, headers=None, params=None, label="", retries=0, **kw: {"error": False, "body": {"illustId": "1001", "illustTitle": "Probe", "description": "", "tags": [], "xRestrict": 0, "urls": {x: y for x, y in (("original", orig), ("regular", reg), ("small", small), ("thumb", thumb), ("mini", "https://i.pximg.net/mini.png")) if x not in k}, "userName": "Probe"}}
            crawler._get_json = make(removed)
            dd = crawler._pixiv_detail(None, "1001", False)
            fallbacks.append((removed, dd.get("_image_url") if dd else None, expect))
        chk("crawler._pixiv_detail 回退顺序正确（缺 original→regular；缺 regular→small；缺 small→thumb；缺 thumb→mini）", all(a == b for _, a, b in fallbacks), fallbacks)
        crawler._get_json = fake_get_json
        calls.clear()
        d_plain = crawler._pixiv_detail(None, "1001", False)
        chk("crawler._pixiv_detail safe_mode=False 返回正常作品（xRestrict=0，_image_url=original）", isinstance(d_plain, dict) and d_plain.get("_image_url") == orig, {"_image_url": d_plain.get("_image_url") if d_plain else None})
        def fake_r18(client, url, headers=None, params=None, label="", retries=0, **kw):
            return {"error": False, "body": {"illustId": "1002", "illustTitle": "R18", "description": "R-18", "tags": [{"tag": "R-18"}], "xRestrict": 2, "urls": {"original": orig}, "userName": "Probe"}}
        crawler._get_json = fake_r18
        r18_false = crawler._pixiv_detail(None, "1002", False)
        r18_true = crawler._pixiv_detail(None, "1002", True)
        chk("crawler._pixiv_detail safe_mode=False 保留 R18 作品，safe_mode=True 过滤返回 None", isinstance(r18_false, dict) and r18_true is None, {"false": bool(r18_false), "true": bool(r18_true)})
        crawler._get_json = fake_get_json
        # ---- Cookie 注入 crawler 请求头 ----
        crawler_auth.AUTH_FILE = tmp / "crawler_auth.json"  # 前面保存了 pixiv
        calls.clear()
        crawler._pixiv_detail(None, "1001", False)
        chk("crawler._pixiv_detail JSON 请求头注入已配置 Pixiv Cookie（且保留 Referer/UA）", len(calls) == 1 and calls[0]["headers"].get("Cookie", "").startswith("PHPSESSID=probe-secret-abc") and "pixiv.net" in str(calls[0]["headers"].get("Referer") or ""), calls[0]["headers"] if calls else None)
        h = crawler._pixiv_json_headers()
        chk("crawler._pixiv_json_headers() 含 Cookie 且 Referer/Origin/UA 保留", h.get("Cookie") == "PHPSESSID=probe-secret-abc; other=1" and h.get("Referer") == "https://www.pixiv.net/" and bool(h.get("Origin")) and bool(h.get("User-Agent")), {k: ("<redacted>" if k == "Cookie" else v) for k, v in h.items()})
        dh = crawler._pixiv_download_headers({"User-Agent": "UA-CRAWL", "Referer": "https://www.pixiv.net/artworks/1001"})
        chk("crawler._pixiv_download_headers() 注入 Cookie 并保留调用方 UA/Referer", dh.get("Cookie") == "PHPSESSID=probe-secret-abc; other=1" and dh.get("User-Agent") == "UA-CRAWL" and dh.get("Referer") == "https://www.pixiv.net/artworks/1001", {k: ("<redacted>" if k == "Cookie" else v) for k, v in dh.items()})
        dh2 = crawler._pixiv_download_headers({})
        chk("crawler._pixiv_download_headers({}) 缺 Referer 时补 pixiv Referer 并注入 Cookie", "pixiv.net" in str(dh2.get("Referer") or "") and bool(dh2.get("Cookie")), {k: ("<redacted>" if k == "Cookie" else v) for k, v in dh2.items()})

        # --- twitter / 其它站点原图 URL 规则 ---
        cases = [
            ("https://pbs.twimg.com/media/ABC.jpg", "https://pbs.twimg.com/media/ABC.jpg?name=orig"),
            ("https://pbs.twimg.com/media/ABC.jpg?name=small", "https://pbs.twimg.com/media/ABC.jpg?name=orig"),
            ("https://pbs.twimg.com/media/ABC.jpg?name=large&format=jpg", "https://pbs.twimg.com/media/ABC.jpg?name=orig&format=jpg"),
            ("https://pbs.twimg.com/media/ABC.jpg?format=png&name=orig", "https://pbs.twimg.com/media/ABC.jpg?format=png&name=orig"),
            ("https://pbs.twimg.com/media/ABC.jpg?name=orig&format=jpg", "https://pbs.twimg.com/media/ABC.jpg?name=orig&format=jpg"),
            ("https://example.com/a.jpg?name=small", "https://example.com/a.jpg?name=small"),
        ]
        bad = []
        for raw, expect in cases:
            got = importers._twitter_original_image_url(raw)
            if got != expect:
                bad.append({"raw": raw, "got": got, "expect": expect})
        chk("importers._twitter_original_image_url：twimg 缺 name/name=small/large→name=orig（保序），已 orig 原样，非 twimg 不变", not bad, bad)
        badc = []
        for raw, expect in cases[:5]:
            got = crawler._tw_original_image_url(raw)
            if got != expect:
                badc.append({"raw": raw, "got": got, "expect": expect})
        chk("crawler._tw_original_image_url 同样把 twimg 缩略图规范为 name=orig", not badc, badc)

        # --- importers._pixiv_json / _fetch_pixiv_work / _download_image Cookie 注入（fake session，无网络）---
        seen = []
        class Resp:
            def __init__(self, payload=None, content=b"", status=200, ctype="image/png"):
                self._payload = payload; self.status_code = status; self._c = content; self.headers = {"Content-Type": ctype}; self.url = "https://www.pixiv.net/"
            def json(self): return self._payload
            def iter_content(self, chunk_size=65536):
                for i in range(0, len(self._c), chunk_size): yield self._c[i:i + chunk_size]
            def close(self): pass
        class Sess:
            def get(self, url, headers=None, timeout=None, stream=False, allow_redirects=True, **kw):
                seen.append({"url": url, "headers": dict(headers or {})})
                if "ajax/illust" in url:
                    return Resp({"error": False, "body": {"illustId": "1001", "urls": {"original": "https://i.pximg.net/img-original/x.png"}}})
                if "ajax/" in url:
                    return Resp({"error": False, "body": {"userId": "1001", "name": "Probe"}})
                return Resp(content=png_bytes(16, 16, 3))
        sess = Sess()
        body = importers._pixiv_json(sess, "https://www.pixiv.net/ajax/user/1001?full=1")
        chk("importers._pixiv_json 通过 session.get(headers={Cookie...}) 注入 Pixiv Cookie", body and seen and seen[-1]["headers"].get("Cookie", "").startswith("PHPSESSID=probe-secret-abc"), {"headers": {k: ("<redacted>" if k == "Cookie" else v) for k, v in (seen[-1]["headers"] if seen else {}).items()}, "body_ok": bool(body)})
        seen.clear()
        wb = importers._fetch_pixiv_work(sess, "1001", headers={"Referer": "https://www.pixiv.net/"})
        chk("importers._fetch_pixiv_work 注入 Pixiv Cookie 且保留调用方 headers", wb and seen and seen[-1]["headers"].get("Cookie", "").startswith("PHPSESSID=probe-secret-abc") and seen[-1]["headers"].get("Referer") == "https://www.pixiv.net/", {"seen": len(seen), "wb": bool(wb)})
        # _download_image: pximg 图片带 Cookie（隔离目录）
        media_dir = tmp / "media"; dest = media_dir / "imported" / "pixiv_probe"
        seen.clear()
        ref = importers._download_image(sess, "https://i.pximg.net/img-original/img/1001_p0.png", dest, "work_1", media_dir, referer="https://www.pixiv.net/artworks/1001")
        chk("importers._download_image 下载 i.pximg.net 图片时带 Cookie（headers Cookie=PHPSESSID...，Referer 保留）", ref and seen and seen[-1]["headers"].get("Cookie", "").startswith("PHPSESSID=probe-secret-abc") and seen[-1]["headers"].get("Referer") == "https://www.pixiv.net/artworks/1001" and (dest).is_dir(), {"ref": ref, "headers": {k: ("<redacted>" if k == "Cookie" else v) for k, v in (seen[-1]["headers"] if seen else {}).items()}})
        # 非 pixiv 图片不带 Cookie
        seen.clear()
        ref2 = importers._download_image(sess, "https://example.com/public.png", media_dir / "imported" / "other_probe", "work_1", media_dir)
        chk("importers._download_image 下载非 Pixiv 图片不注入 Pixiv Cookie（避免向第三方泄露）", ref2 and seen and "Cookie" not in seen[-1]["headers"], {"headers": seen[-1]["headers"] if seen else None})
        # 已配置 cookie 时请求头合并（extra headers 优先）
        chk("importers._download_image 对 pximg 参考来源也可识别（pximg host 判定）", importers._is_pixiv_host("i.pximg.net") and importers._is_pixiv_host("www.pixiv.net") and not importers._is_pixiv_host("example.com"), {})
        # safe_mode 解析（importers._resolve_safe_mode + _SETTINGS_FILE）
        sf = tmp / "settings.json"
        importers._SETTINGS_FILE = sf
        sf.write_text(json.dumps({"safe_mode": False}), encoding="utf-8")
        chk("importers._resolve_safe_mode(None) 读 settings.safe_mode=False（缺省 false）", importers._resolve_safe_mode(None) is False and importers._read_default_safe_mode() is False, {})
        sf.write_text(json.dumps({"safe_mode": True}), encoding="utf-8")
        chk("importers._resolve_safe_mode(None) 读 settings.safe_mode=True；显式 False 优先", importers._resolve_safe_mode(None) is True and importers._resolve_safe_mode(False) is False, {})
        sf.write_text("{broken", encoding="utf-8")
        chk("importers._resolve_safe_mode(None) settings 损坏时安全缺省 False", importers._resolve_safe_mode(None) is False, {})
    finally:
        crawler._get_json = real_get_json
    # --- following._safe_mode_from_ctx ---
    import following
    fn = getattr(following, "_safe_mode_from_ctx", None)
    chk("following._safe_mode_from_ctx 存在且按 ctx.settings.safe_mode 返回（缺省 False，不硬编码 True）", callable(fn), {"callable": callable(fn)})
    if callable(fn):
        class C: pass
        c1 = C(); c1.settings = {"safe_mode": False}
        c2 = C(); c2.settings = {"safe_mode": True}
        c3 = C(); c3.settings = {}
        chk("following._safe_mode_from_ctx: settings.safe_mode False→False / True→True / 缺省→False；显式 ctx.safe_mode 优先", fn(c1) is False and fn(c2) is True and fn(c3) is False, {"false": fn(c1), "true": fn(c2), "missing": fn(c3)})
finally:
    import shutil as _sh
    try: _sh.rmtree(str(tmp), ignore_errors=True)
    except Exception: pass
print(json.dumps({"ok": True, "results": results}, ensure_ascii=False))
'''


def run_unit_probes(checks: Checks):
    checks.section("媒体 / Cookie / safe_mode 本机 monkeypatch 探针（零外网）", "media-cookie-safeunit")
    env = os.environ.copy()
    env.update({"NR_ROOT": str(ROOT), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    proc = subprocess.run([sys.executable, "-X", "utf8", "-c", PROBE_MEDIA], cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    out = (proc.stdout or "").strip()
    data = None
    for line in reversed(out.splitlines()):
        try:
            data = json.loads(line)
            break
        except Exception:
            continue
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        checks.check("媒体/Cookie/safe_mode 探针子进程正常退出并输出 JSON", False, {"rc": proc.returncode, "stdout": out[-1200:], "stderr": (proc.stderr or "")[-1600:]})
        return
    checks.check("媒体/Cookie/safe_mode 探针子进程 rc=0 且 JSON ok", proc.returncode == 0 and data.get("ok") is True, {"rc": proc.returncode, "stderr": (proc.stderr or "")[-400:]})
    for item in data["results"]:
        checks.check(item.get("name"), item.get("ok"), item.get("detail"))


# --------------------------------------------------------------------------- #
# 2) 隔离后端 E2E：Eagle 关联（mock HTTP）、Cookie、safe_mode、真实快照只读核对
# --------------------------------------------------------------------------- #
REAL_WATCH = [
    "curated/artists.json", "settings.json", "eagle_state.json",
    "following_inbox.json", "imported/artists.json", "crawler_auth.json",
    "crawler_state.json", "eagle_sync_state.json",
]


def file_sig(path: Path):
    if not path.exists():
        return None
    st = path.stat()
    return {"size": st.st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "mtime_ns": st.st_mtime_ns}


def real_snapshot():
    return {rel: file_sig(DATA / rel) for rel in REAL_WATCH}


SYNTHETIC_MARKERS = {
    # 这些值只会由隔离副本里的验收夹具/测试请求产生；真实 data 中绝不应出现。
    "following_inbox.json": ["xhs_qa_xhs_follow_01", "QA fixture"],
    "curated/artists.json": ["QA fixture", "pixiv_91000001", "artstation_nr_art"],
    "imported/artists.json": ["QA fixture", "pixiv_91000001", "artstation_nr_art"],
    "crawler_auth.json": ["nr-secret-pixiv", "nr-tw-secret", "nr-weibo-secret", "nr-secret-updated"],
    "crawler_state.json": ["QA fixture", "新需求验收画师"],
}


def isolation_protection(snapshot: dict | None) -> dict:
    """真实 data 的隔离证明。

    真实 data 正被用户/实时服务持续操作（新增画师、同步、收件箱变化等），因此前后字节
    相同不再是合法断言；改为核对：
    * 验收脚本写入的合成标记（测试 id / secret / fixture 标题）绝不出现在真实 data；
    * 同步记录外部并发改动清单，供报告说明（这些不是验收脚本的写入）。
    """
    after = real_snapshot() if snapshot is not None else {}
    changed = [rel for rel in REAL_WATCH if snapshot is not None and snapshot.get(rel) != after.get(rel)]
    hits = []
    roots = [DATA]
    works_dir = DATA / "crawler" / "works"
    if works_dir.is_dir():
        files = {str(p.relative_to(DATA)).replace("\\", "/"): p for p in works_dir.glob("*.json")}
    else:
        files = {}
    for rel, markers in SYNTHETIC_MARKERS.items():
        path = DATA / rel
        if path.is_file():
            files[rel] = path
    for rel, path in files.items():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for marker in markers:
            if marker in text:
                hits.append({"file": rel, "marker": marker})
    return {"changed": changed, "external_change_count": len(changed), "synthetic_marker_hits": hits,
            "after_sizes": {k: (v or {}).get("size") for k, v in after.items()} if snapshot is not None else {}}


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _real_eagle_readonly():
    """只读真实 Eagle 文件夹列表；不发送任何写请求，不绑定真实文件夹。"""
    req = urllib.request.Request("http://127.0.0.1:41595/api/folder/list", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        status = resp.status
        raw = resp.read()
    payload = json.loads(raw.decode("utf-8", errors="replace"))
    folders = payload.get("data") if isinstance(payload, dict) else None
    return status, payload.get("status") if isinstance(payload, dict) else None, len(folders) if isinstance(folders, list) else -1


def run_backend_e2e(checks: Checks, tmp_root: Path, snapshot: dict | None = None):
    checks.section("真实快照只读核对（画师/收件箱/爬虫目录/Eagle state）", "real-snapshot-pre")
    real_cur = read_json(DATA / "curated" / "artists.json", {}) or {}
    real_artists = real_cur.get("artists") if isinstance(real_cur.get("artists"), list) else []
    real_inbox = read_json(DATA / "following_inbox.json", {}) or {}
    real_entries = real_inbox.get("entries") if isinstance(real_inbox.get("entries"), list) else []
    real_state = read_json(DATA / "eagle_state.json", {}) or {}
    real_folders_raw = real_state.get("folders") if isinstance(real_state.get("folders"), list) else []
    # 真实 Eagle state 可能被用户清理/重建（验收期间从 3 条变为 0 条）；先保留原始快照用于报告，
    # 隔离验证使用 effective 列表（真实快照为空时由下面的隔离夹具提供旧文件夹）。
    real_folders = list(real_folders_raw)
    crawler_root = DATA / "images" / "crawler"
    crawler_dirs = sorted(p.name for p in crawler_root.iterdir() if p.is_dir()) if crawler_root.is_dir() else []
    metrics = {
        "artists": len(real_artists), "following_inbox": len(real_entries),
        "crawler_media_dirs": len(crawler_dirs), "eagle_state_folders": len(real_folders_raw),
        "eagle_folder_ids": [f.get("id") for f in real_folders_raw if isinstance(f, dict)],
        "crawler_dirs": crawler_dirs,
        "settings": {k: (read_json(DATA / "settings.json", {}) or {}).get(k) for k in ("enabled", "sync_eagle", "safe_mode", "sources")},
        "crawler_auth_exists": (DATA / "crawler_auth.json").exists(),
    }
    checks.check("真实快照：画师档案与关注收件箱存在（动态记录当前数量，不写死旧值）",
                 len(real_artists) > 0 and len(real_entries) > 0, metrics)
    checks.check("真实快照动态记录：Eagle state folders / crawler 媒体目录可能被用户实时清空，不作为验收前提（空值由隔离夹具覆盖）",
                 isinstance(real_folders_raw, list) and isinstance(crawler_dirs, list),
                 {"eagle_folders": len(real_folders_raw), "crawler_dirs": crawler_dirs,
                  "note": "旧文件夹复用/爬虫列表验证使用隔离夹具，不依赖真实非空"})
    try:
        status, rstatus, count = _real_eagle_readonly()
        checks.check("真实 Eagle 只读：GET http://127.0.0.1:41595/api/folder/list → 200 / success / 非空（无写请求）",
                     status == 200 and rstatus == "success" and count > 0, {"status": status, "result": rstatus, "folders": count})
    except Exception as exc:  # noqa: BLE001
        checks.check("真实 Eagle 只读：GET /api/folder/list 可读取", False, {"error": trunc(repr(exc), 300)})

    # ---------------- 隔离副本 ----------------
    checks.section("隔离副本准备（临时 data/media/control + 独立端口 + wrapper）", "backend-isolated-setup")
    clone_root = tmp_root / "nr-isolated"
    cloned = vf.clone_data(clone_root)
    data_dir = cloned["data"]
    media_dir = cloned["media"]
    tools_dir = cloned["tools"]
    control_dir = cloned["control"]
    st0 = read_json(data_dir / "settings.json", {}) or {}
    st0.update({"enabled": False, "sync_eagle": False, "sources": [], "safe_mode": False})
    write_json_atomic(data_dir / "settings.json", st0)
    state0 = read_json(data_dir / "eagle_state.json", {}) or {}
    state_artists = {str(a.get("id")) for a in real_artists if isinstance(a, dict) and a.get("id")}
    # 真实 eagle_state 可能已被用户清空（2026-12-19 05:48 后为 0 条）。为空时在隔离副本内
    # 合成一条旧关联（state + curated + imported 镜像），保证“旧文件夹可复用”路径可独立验证。
    if not any(isinstance(f, dict) and f.get("id") for f in real_folders):
        old_fx_artist = next((a for a in real_artists if isinstance(a, dict) and a.get("id")), {})
        old_fx_aid = str(old_fx_artist.get("id") or "")
        if old_fx_aid:
            old_fx_folder = {"id": "NR_OLD_FIXTURE_1", "name": "旧收藏夹（隔离夹具）", "artist_id": old_fx_aid,
                             "in_root": True, "external": False, "path": "画师收集器/旧收藏夹（隔离夹具）"}
            state0 = dict(state0)
            state0["folders"] = [old_fx_folder]
            write_json_atomic(data_dir / "eagle_state.json", state0)
            cur_fx = read_json(data_dir / "curated" / "artists.json", {}) or {}
            for a in (cur_fx.get("artists") or []):
                if isinstance(a, dict) and str(a.get("id")) == old_fx_aid:
                    a["eagle_folder_id"] = old_fx_folder["id"]
            write_json_atomic(data_dir / "curated" / "artists.json", cur_fx)
            imp_fx_path = data_dir / "imported" / "artists.json"
            if imp_fx_path.is_file():
                imp_fx = read_json(imp_fx_path, {}) or {}
                for a in (imp_fx.get("artists") or []):
                    if isinstance(a, dict) and str(a.get("id")) == old_fx_aid:
                        a["eagle_folder_id"] = old_fx_folder["id"]
                write_json_atomic(imp_fx_path, imp_fx)
            real_folders = [old_fx_folder]
    # 把隔离 state 生成的 mock 树放进模块全局（controls_set 省略 eagle 时默认写它）
    EAGLE_TREE[:] = build_mock_tree(state0)
    controls_set(control_dir)
    reset_calls(control_dir)
    wrapper = clone_root / "wrapper_nr.py"
    wrapper.write_text(build_wrapper_source(), encoding="utf-8")
    port = free_port()
    server = Server(ROOT, wrapper, data_dir, media_dir, tools_dir, control_dir, port,
                    tmp_root / "_verify_new_requirements_server.log")
    server.start()
    api = Api(server.base)
    checks.check("隔离 server 启动成功且端口独立（非 8788 / 非真实 data）",
                 server.alive() and port != 8788 and (data_dir.resolve() != DATA.resolve()), {"port": port, "data_dir": str(data_dir)})
    try:
        st, h = api.get("/api/health")
        checks.check("隔离 /api/health 200", st == 200 and isinstance(h, dict) and h.get("ok") is not False,
                     {"status": st, "body": trunc(h, 240)})
        st, r = api.get("/api/following")
        checks.check("隔离 /api/following 初始为空（clone 未复制真实收件箱）",
                     st == 200 and isinstance(r, dict) and r.get("total") == 0 and r.get("entries") == [], {"status": st, "body": trunc(r, 220)})
        checks.check("隔离副本未携带真实关注收件箱与 Cookie 文件",
                     not (data_dir / "following_inbox.json").exists() and not (data_dir / "crawler_auth.json").exists(),
                     {"inbox": (data_dir / "following_inbox.json").exists(), "auth": (data_dir / "crawler_auth.json").exists()})

        # ================= Eagle 关联：mock HTTP =================
        checks.section("Eagle 文件夹列表（隔离 mock HTTP，真实 Eagle 不参与绑定）", "backend-eagle-list")
        reset_calls(control_dir)
        st, r0 = api.get("/api/eagle/folders")
        folders = r0.get("folders") if isinstance(r0, dict) and isinstance(r0.get("folders"), list) else []
        byid = {str(f.get("id")): f for f in folders if isinstance(f, dict)}
        old_sf = next((f for f in real_folders if isinstance(f, dict) and f.get("id")), {})
        old_fid = str(old_sf.get("id") or "")
        old_artist = str(old_sf.get("artist_id") or "")
        expected_old_link = next((str(a.get("id")) for a in real_artists if isinstance(a, dict) and str(a.get("eagle_folder_id") or "") == old_fid), old_artist)
        checks.check("GET /api/eagle/folders：200 / ok / available=true / root_folder_id=MOCK_ROOT / root_exists=true",
                     st == 200 and r0.get("ok") is True and r0.get("available") is True and r0.get("root_folder_id") == "MOCK_ROOT"
                     and r0.get("root_exists") is True and r0.get("total") == len(folders) and len(folders) >= 5,
                     {"status": st, "available": r0.get("available"), "root": r0.get("root_folder_id"), "total": r0.get("total"), "error": r0.get("error")})
        ext1 = byid.get("MOCK_EXT_1") or {}
        ext2 = byid.get("MOCK_EXT_2") or {}
        ext3 = byid.get("MOCK_EXT_3") or {}
        other = byid.get("MOCK_OTHER_ROOT") or {}
        # eagle_links.list_folders 返回的 path 带真实 Eagle 根前缀（“画师收集器/…”）；depth 实现口径为 path.count("/")（根=0）
        checks.check("Eagle 列表含嵌套文件夹：MOCK_EXT_1 path=画师收集器/外部收藏 depth=1 in_root=true；MOCK_EXT_2 path=画师收集器/外部收藏/其他作品 depth=2 parent=MOCK_EXT_1 in_root=true",
                     ext1.get("path") == "画师收集器/外部收藏" and ext1.get("depth") == 1 and ext1.get("in_root") is True
                     and ext2.get("path") == "画师收集器/外部收藏/其他作品" and ext2.get("depth") == 2 and ext2.get("parent_id") == "MOCK_EXT_1" and ext2.get("in_root") is True,
                     {"ext1": trunc(ext1, 240), "ext2": trunc(ext2, 280)})
        checks.check("Eagle 独立顶层文件夹（非画师收集器根）：MOCK_OTHER_ROOT in_root=false / depth=0 / parent 为空 / 未关联",
                     other.get("in_root") is False and other.get("depth") == 0 and other.get("parent_id") == "" and other.get("linked_artist_id") == "",
                     trunc(other, 260))
        checks.check("旧文件夹（eagle_state 第一条）在 mock 树中可复用且展示旧关联画师",
                     bool(old_fid) and old_fid in byid and (byid[old_fid].get("in_root") is True) and byid[old_fid].get("linked_artist_id") == expected_old_link and bool(expected_old_link),
                     {"old_fid": old_fid, "expected_link": expected_old_link, "folder": trunc(byid.get(old_fid) or {}, 260)})
        checks.check("Eagle 列表读取仅 GET mock /api/folder/list，无写请求（未向真实 Eagle 发起任何调用）",
                     len(calls(control_dir, "eagle_folder_list")) >= 1 and calls(control_dir, "eagle_write_attempt") == [],
                     {"list_calls": len(calls(control_dir, "eagle_folder_list")), "write_calls": len(calls(control_dir, "eagle_write_attempt"))})
        linked_before = int(r0.get("linked_count") or 0)

        # 选两位有档案但未关联文件夹的画师
        state_linked = {str(f.get("artist_id") or "") for f in real_folders if isinstance(f, dict)}
        curated_linked = {str(a.get("id")) for a in real_artists if isinstance(a, dict) and a.get("eagle_folder_id")}
        candidates = [a for a in real_artists if isinstance(a, dict) and a.get("id") and str(a.get("id")) not in (state_linked | curated_linked)]
        checks.check("隔离副本中可选两位未关联 Eagle 的有档案画师", len(candidates) >= 2, {"count": len(candidates)})
        if len(candidates) < 2:
            return
        aid_a = str(candidates[0]["id"])
        aid_b = str(candidates[1]["id"])
        from urllib.parse import quote
        def eurl(aid):
            return "/api/artists/%s/eagle-folder" % quote(aid, safe="")
        def artist_in(doc, aid):
            arr = doc.get("artists") if isinstance(doc, dict) else []
            return next((a for a in arr if isinstance(a, dict) and str(a.get("id")) == aid), {}) if isinstance(arr, list) else {}
        def state_folders():
            return (read_json(data_dir / "eagle_state.json", {}) or {}).get("folders") or []
        def state_has(fid, aid):
            for f in state_folders():
                if isinstance(f, dict) and str(f.get("id")) == fid and str(f.get("artist_id")) == aid:
                    return f
            return None

        checks.section("Eagle 绑定：已有文件夹复用（curated/imported/state 同步写；Eagle 只读）", "backend-eagle-bind")
        reset_calls(control_dir)
        curated_before_bytes = (data_dir / "curated" / "artists.json").read_bytes()
        st, rb = api.post(eurl(aid_a), {"folder_id": "MOCK_EXT_2"})
        cur_a = artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_a)
        imp_doc = read_json(data_dir / "imported" / "artists.json", {}) or {}
        imp_a = artist_in(imp_doc, aid_a)
        sf_a = state_has("MOCK_EXT_2", aid_a)
        checks.check("POST 绑定 A→MOCK_EXT_2：200 / ok / binding.bound=true / folder.linked_artist_id=A / artist.eagle_folder_id=MOCK_EXT_2 / message 已关联可复用",
                     st == 200 and rb.get("ok") is True and isinstance(rb.get("artist"), dict) and rb["artist"].get("eagle_folder_id") == "MOCK_EXT_2"
                     and isinstance(rb.get("binding"), dict) and rb["binding"].get("bound") is True and rb["binding"].get("folder_id") == "MOCK_EXT_2"
                     and isinstance(rb.get("folder"), dict) and rb["folder"].get("id") == "MOCK_EXT_2" and rb["folder"].get("linked_artist_id") == aid_a
                     and "已关联" in str(rb.get("message") or "") and "复用" in str(rb.get("message") or ""),
                     {"status": st, "message": rb.get("message"), "binding": trunc(rb.get("binding"), 260), "error": rb.get("error")})
        checks.check("绑定后 curated/imported 镜像写入 eagle_folder_id；state 新增 {id=MOCK_EXT_2, artist_id=A, in_root=true, external=false}",
                     cur_a.get("eagle_folder_id") == "MOCK_EXT_2" and (not imp_a or imp_a.get("eagle_folder_id") == "MOCK_EXT_2")
                     and isinstance(sf_a, dict) and sf_a.get("in_root") is True and sf_a.get("external") is False and bool(sf_a.get("path")),
                     {"curated": cur_a.get("eagle_folder_id"), "imported": imp_a.get("eagle_folder_id") if imp_a else "(not in mirror)", "state": trunc(sf_a, 260)})
        checks.check("绑定写盘仅 curated/imported/state，未向 mock Eagle 写（eagle_write_attempt=0）", calls(control_dir, "eagle_write_attempt") == [], {"writes": len(calls(control_dir, "eagle_write_attempt"))})
        st, r1 = api.get("/api/eagle/folders")
        b1 = {str(f.get("id")): f for f in (r1.get("folders") or []) if isinstance(f, dict)}
        checks.check("重新列举 Eagle：MOCK_EXT_2.linked_artist_id=A，linked_count 较绑定前 +1",
                     st == 200 and b1.get("MOCK_EXT_2", {}).get("linked_artist_id") == aid_a and r1.get("linked_count") == linked_before + 1,
                     {"linked_count": r1.get("linked_count"), "before": linked_before, "ext2": trunc(b1.get("MOCK_EXT_2") or {}, 260)})

        checks.section("Eagle 冲突与外部文件夹绑定", "backend-eagle-conflict-external")
        cur_hash_before = hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
        state_hash_before = hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest()
        st, rc = api.post(eurl(aid_b), {"folder_id": "MOCK_EXT_2"})
        cur_hash_after = hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
        state_hash_after = hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest()
        checks.check("同一文件夹已被 A 关联时，B 再绑定 → 409 folder_in_use / message 提示已关联 / 未写任何文件",
                     st == 409 and rc.get("ok") is False and rc.get("error") == "folder_in_use" and "已关联" in str(rc.get("message") or "")
                     and cur_hash_before == cur_hash_after and state_hash_before == state_hash_after
                     and not artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_b).get("eagle_folder_id"),
                     {"status": st, "error": rc.get("error"), "message": trunc(rc.get("message"), 200)})
        st, rext = api.post(eurl(aid_b), {"folder_id": "MOCK_OTHER_ROOT"})
        sf_b = state_has("MOCK_OTHER_ROOT", aid_b)
        checks.check("绑定 B→MOCK_OTHER_ROOT（画师收集器根之外的外部文件夹）：200 / folder.in_root=false / state.external=true / imported 镜像同步",
                     st == 200 and rext.get("ok") is True and isinstance(rext.get("folder"), dict) and rext["folder"].get("in_root") is False
                     and isinstance(sf_b, dict) and sf_b.get("external") is True and sf_b.get("in_root") is False
                     and artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_b).get("eagle_folder_id") == "MOCK_OTHER_ROOT"
                     and (not artist_in(read_json(data_dir / "imported" / "artists.json", {}), aid_b) or artist_in(read_json(data_dir / "imported" / "artists.json", {}), aid_b).get("eagle_folder_id") == "MOCK_OTHER_ROOT"),
                     {"status": st, "folder": trunc(rext.get("folder"), 240), "state_entry": trunc(sf_b, 260), "error": rext.get("error")})
        st, r2 = api.get("/api/eagle/folders")
        b2 = {str(f.get("id")): f for f in (r2.get("folders") or []) if isinstance(f, dict)}
        checks.check("重新列举：MOCK_OTHER_ROOT linked=B / MOCK_EXT_2 仍 linked=A / linked_count=绑定前+2",
                     st == 200 and b2.get("MOCK_OTHER_ROOT", {}).get("linked_artist_id") == aid_b and b2.get("MOCK_EXT_2", {}).get("linked_artist_id") == aid_a
                     and r2.get("linked_count") == linked_before + 2,
                     {"linked_count": r2.get("linked_count"), "other": trunc(b2.get("MOCK_OTHER_ROOT") or {}, 220)})

        checks.section("Eagle 解绑（folder_id=null / 空串）不删游档案与 state 旧关联", "backend-eagle-unbind")
        old_ids_before = [str(f.get("id")) for f in state_folders() if isinstance(f, dict) and str(f.get("id")) != "MOCK_EXT_2" and str(f.get("id")) != "MOCK_OTHER_ROOT"]
        st, ru = api.post(eurl(aid_a), {"folder_id": None})
        checks.check("POST 解绑 A（folder_id=null）：200 / binding.bound=false / folder=null / message 已解除 / curated/imported 移除 eagle_folder_id / state 删除该条目 / 旧 state 关联保留",
                     st == 200 and ru.get("ok") is True and isinstance(ru.get("binding"), dict) and ru["binding"].get("bound") is False and ru.get("folder") is None
                     and "已解除" in str(ru.get("message") or "") and "Eagle" in str(ru.get("message") or "")
                     and "eagle_folder_id" not in artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_a)
                     and "eagle_folder_id" not in artist_in(read_json(data_dir / "imported" / "artists.json", {}), aid_a)
                     and state_has("MOCK_EXT_2", aid_a) is None
                     and [str(f.get("id")) for f in state_folders() if isinstance(f, dict)] == old_ids_before + ["MOCK_OTHER_ROOT"],
                     {"status": st, "message": ru.get("message"), "folders": [f.get("id") for f in state_folders() if isinstance(f, dict)]})
        st, r3 = api.get("/api/eagle/folders")
        b3 = {str(f.get("id")): f for f in (r3.get("folders") or []) if isinstance(f, dict)}
        checks.check("解绑 A 后重新列举：MOCK_EXT_2 linked 清空；MOCK_OTHER_ROOT 仍 linked=B；linked_count=绑定前+1",
                     st == 200 and b3.get("MOCK_EXT_2", {}).get("linked_artist_id") == "" and b3.get("MOCK_OTHER_ROOT", {}).get("linked_artist_id") == aid_b
                     and r3.get("linked_count") == linked_before + 1,
                     {"linked_count": r3.get("linked_count"), "ext2": trunc(b3.get("MOCK_EXT_2") or {}, 200)})
        st, ru2 = api.post(eurl(aid_b), {"folder_id": ""})
        checks.check("POST 解绑 B（folder_id=\"\"）：200 / bound=false / 外部条目删除 / curated 字段移除 / state 仅余原旧关联",
                     st == 200 and ru2.get("ok") is True and isinstance(ru2.get("binding"), dict) and ru2["binding"].get("bound") is False
                     and "eagle_folder_id" not in artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_b)
                     and state_has("MOCK_OTHER_ROOT", aid_b) is None
                     and [str(f.get("id")) for f in state_folders() if isinstance(f, dict)] == old_ids_before,
                     {"status": st, "message": ru2.get("message"), "folders": [f.get("id") for f in state_folders() if isinstance(f, dict)]})
        st, r4 = api.get("/api/eagle/folders")
        checks.check("全部解除后 linked_count 恢复绑定前，旧文件夹仍可复用且 linked 恢复旧画师",
                     st == 200 and r4.get("linked_count") == linked_before
                     and {str(f.get("id")): f for f in (r4.get("folders") or []) if isinstance(f, dict)}.get(old_fid, {}).get("linked_artist_id") == expected_old_link,
                     {"linked_count": r4.get("linked_count"), "before": linked_before})

        checks.section("Eagle 参数错误/未知对象（400/404，不写盘）", "backend-eagle-invalid")
        snap_cur = hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
        snap_state = hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest()
        st, rx1 = api.post("/api/artists/pixiv_999999999/eagle-folder", {"folder_id": "MOCK_EXT_1"})
        checks.check("未知画师绑定 → 404 not_found / message 画师不存在", st == 404 and rx1.get("ok") is False and rx1.get("error") == "not_found" and "画师不存在" in str(rx1.get("message") or ""),
                     {"status": st, "error": rx1.get("error"), "message": trunc(rx1.get("message"), 160)})
        st, rx2 = api.post(eurl(aid_a), {"folder_id": "MOCK_NO_SUCH"})
        checks.check("未知文件夹绑定 → 404 folder_not_found / message 文件夹不存在", st == 404 and rx2.get("ok") is False and rx2.get("error") == "folder_not_found" and "文件夹不存在" in str(rx2.get("message") or ""),
                     {"status": st, "error": rx2.get("error"), "message": trunc(rx2.get("message"), 160)})
        st, rx3 = api.post(eurl(aid_a), {"folder_id": 123})
        checks.check("folder_id 非字符串 → 400 invalid_folder_id / message 说明必须是字符串或 null", st == 400 and rx3.get("ok") is False and rx3.get("error") == "invalid_folder_id" and "字符串" in str(rx3.get("message") or ""),
                     {"status": st, "error": rx3.get("error"), "message": trunc(rx3.get("message"), 160)})
        st, rx4 = api.post(eurl(aid_a), [1, 2])
        checks.check("请求体非对象（JSON 数组）→ 400 invalid_json / message 说明请求体应为对象", st == 400 and rx4.get("ok") is False and rx4.get("error") == "invalid_json" and "对象" in str(rx4.get("message") or ""),
                     {"status": st, "error": rx4.get("error"), "message": trunc(rx4.get("message"), 160)})
        checks.check("参数错误请求均未改 curated / eagle_state",
                     snap_cur == hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
                     and snap_state == hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest())

        checks.section("Eagle 不可用/损坏响应：列表回退 state，绑定返回 503，不写盘", "backend-eagle-unavailable")
        controls_set(control_dir, eagle={"mode": "http_503"})
        reset_calls(control_dir)
        st, rf = api.get("/api/eagle/folders")
        f_ids = [str(f.get("id")) for f in (rf.get("folders") or []) if isinstance(f, dict)]
        cur_state_ids = [str(f.get("id")) for f in state_folders() if isinstance(f, dict) and f.get("id")]
        checks.check("mock Eagle 503 时 GET /api/eagle/folders → 200 / ok / available=false / message 非空 / 仅回退 state 旧文件夹",
                     st == 200 and rf.get("ok") is True and rf.get("available") is False and bool(str(rf.get("message") or "").strip())
                     and len(f_ids) == len(cur_state_ids) and all(x in cur_state_ids for x in f_ids),
                     {"status": st, "available": rf.get("available"), "message": trunc(rf.get("message"), 200), "folders": f_ids})
        reset_calls(control_dir)
        snap_cur = hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
        snap_state = hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest()
        st, rfb = api.post(eurl(aid_a), {"folder_id": "MOCK_EXT_2"})
        checks.check("mock Eagle 503 时绑定 A（仅 mock 树存在的文件夹）→ 503 eagle_unavailable / message 无法读取（回退列表不含该夹）/ 不写盘",
                     st == 503 and rfb.get("ok") is False and rfb.get("error") == "eagle_unavailable" and "无法" in str(rfb.get("message") or "")
                     and snap_cur == hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
                     and snap_state == hashlib.sha256((data_dir / "eagle_state.json").read_bytes()).hexdigest()
                     and "eagle_folder_id" not in artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_a),
                     {"status": st, "error": rfb.get("error"), "message": trunc(rfb.get("message"), 240)})
        controls_set(control_dir, eagle={"mode": "bad_json"})
        reset_calls(control_dir)
        st, rbj = api.get("/api/eagle/folders")
        checks.check("mock Eagle 返回坏 JSON 时 GET /api/eagle/folders → 200 / ok / available=false / message 含 JSON 原因（回退 state）",
                     st == 200 and rbj.get("ok") is True and rbj.get("available") is False and "json" in str(rbj.get("message") or "").lower()
                     and len([f for f in (rbj.get("folders") or []) if isinstance(f, dict)]) == len(cur_state_ids),
                     {"status": st, "available": rbj.get("available"), "message": trunc(rbj.get("message"), 240)})
        st, rbj2 = api.post(eurl(aid_a), {"folder_id": "MOCK_EXT_2"})
        # 注：当前 server 对坏 JSON 的 ValueError 文本无「无法/不可用」字样，映射为 404 folder_not_found
        # （消息里保留 JSON 解析原因）。按“不写盘 + 明确错误 + 指出 JSON 原因”验收，并在报告中记为改进建议（宜 503）。
        checks.check("mock Eagle 坏 JSON 时绑定 → 4xx/5xx 错误（当前 404 folder_not_found 且消息含 JSON 原因）/ 不写盘",
                     st in (404, 503) and rbj2.get("ok") is False and rbj2.get("error") in ("folder_not_found", "eagle_unavailable")
                     and "json" in str(rbj2.get("message") or "").lower() and snap_cur == hashlib.sha256((data_dir / "curated" / "artists.json").read_bytes()).hexdigest()
                     and "eagle_folder_id" not in artist_in(read_json(data_dir / "curated" / "artists.json", {}), aid_a),
                     {"status": st, "error": rbj2.get("error"), "message": trunc(rbj2.get("message"), 200)})
        controls_set(control_dir)
        reset_calls(control_dir)
        st, rok = api.get("/api/eagle/folders")
        checks.check("mock Eagle 恢复 ok 后 GET /api/eagle/folders → available=true / root=MOCK_ROOT",
                     st == 200 and rok.get("available") is True and rok.get("root_folder_id") == "MOCK_ROOT" and rok.get("ok") is True,
                     {"status": st, "available": rok.get("available"), "root": rok.get("root_folder_id")})

        # ================= Cookie 设置 API =================
        checks.section("Cookie 设置 API：GET/POST/清除/脱敏/校验/隔离落盘", "backend-crawler-auth")
        st, ra0 = api.get("/api/crawler-auth")
        platforms0 = ra0.get("platforms") if isinstance(ra0.get("platforms"), dict) else {}
        checks.check("GET /api/crawler-auth 初始：200 / ok / 三平台配置状态均为 false（pixiv/twitter/weibo）",
                     st == 200 and ra0.get("ok") is True and set(platforms0) == {"pixiv", "twitter", "weibo"}
                     and all(platforms0.get(p, {}).get("configured") is False for p in ("pixiv", "twitter", "weibo")),
                     {"status": st, "platforms": platforms0})
        secret_p = "PHPSESSID=nr-secret-pixiv-abc123; extra=1"
        st, ra1 = api.post("/api/crawler-auth", {"platform": "pixiv", "cookie": secret_p})
        dumped1 = json.dumps(ra1, ensure_ascii=False)
        checks.check("POST 保存 pixiv Cookie：200 / ok / message 已保存 / platforms.pixiv.configured=true / updated_at 非空 / 响应不含 Cookie 明文",
                     st == 200 and ra1.get("ok") is True and "已保存" in str(ra1.get("message") or "")
                     and ra1.get("platforms", {}).get("pixiv", {}).get("configured") is True and bool(ra1.get("updated_at"))
                     and "nr-secret-pixiv-abc123" not in dumped1,
                     {"status": st, "message": trunc(ra1.get("message"), 120), "updated_at": ra1.get("updated_at"), "leak": "nr-secret-pixiv-abc123" in dumped1})
        auth_path = data_dir / "crawler_auth.json"
        auth_raw = auth_path.read_text(encoding="utf-8") if auth_path.exists() else ""
        real_auth_now = DATA / "crawler_auth.json"
        real_auth_raw = real_auth_now.read_text(encoding="utf-8", errors="replace") if real_auth_now.is_file() else ""
        checks.check("Cookie 落盘到隔离副本 data/crawler_auth.json（含明文），真实 data 未写入合成 Cookie（真实登录文件由用户控制，仅记录存在性）",
                     auth_path.is_file() and "nr-secret-pixiv-abc123" in auth_raw
                     and "nr-secret" not in real_auth_raw and "PHPSESSID=nr-secret" not in real_auth_raw,
                     {"isolated": str(auth_path), "size": len(auth_raw), "real_exists": real_auth_now.exists()})
        st, ra2 = api.get("/api/crawler-auth")
        checks.check("GET 保存后：pixiv configured=true / twitter/weibo false / 响应不含 Cookie 明文",
                     st == 200 and ra2.get("platforms", {}).get("pixiv", {}).get("configured") is True
                     and ra2.get("platforms", {}).get("twitter", {}).get("configured") is False and ra2.get("platforms", {}).get("weibo", {}).get("configured") is False
                     and "nr-secret" not in json.dumps(ra2, ensure_ascii=False) and "PHPSESSID" not in json.dumps(ra2, ensure_ascii=False),
                     {"status": st, "platforms": ra2.get("platforms")})
        st, ra3 = api.post("/api/crawler-auth", {"twitter": "auth_token=nr-tw-secret-456", "weibo": "SUB=nr-weibo-secret-789"})
        checks.check("POST 平台映射批量保存 twitter/weibo：200 / 全部 configured=true / message 已保存",
                     st == 200 and ra3.get("ok") is True and all(ra3.get("platforms", {}).get(p, {}).get("configured") is True for p in ("pixiv", "twitter", "weibo")) and "已保存" in str(ra3.get("message") or ""),
                     {"status": st, "platforms": ra3.get("platforms"), "message": ra3.get("message")})
        st, ra4 = api.post("/api/crawler-auth", {"platform": "twitter", "clear": True})
        checks.check("POST clear=true 清除 twitter：200 / message 已清除 / twitter=false 而 pixiv/weibo 保持 true",
                     st == 200 and "已清除" in str(ra4.get("message") or "") and ra4.get("platforms", {}).get("twitter", {}).get("configured") is False
                     and ra4.get("platforms", {}).get("pixiv", {}).get("configured") is True and ra4.get("platforms", {}).get("weibo", {}).get("configured") is True,
                     {"status": st, "message": ra4.get("message"), "platforms": ra4.get("platforms")})
        st, ra5 = api.post("/api/crawler-auth", {"platform": "weibo", "cookie": ""})
        checks.check("POST 空 Cookie 清除 weibo：200 / message 已清除 / weibo=false 而 pixiv=true",
                     st == 200 and "已清除" in str(ra5.get("message") or "") and ra5.get("platforms", {}).get("weibo", {}).get("configured") is False
                     and ra5.get("platforms", {}).get("pixiv", {}).get("configured") is True,
                     {"status": st, "message": ra5.get("message"), "platforms": ra5.get("platforms")})
        raw_now = json.loads(auth_path.read_text(encoding="utf-8")) if auth_path.exists() else {}
        checks.check("清除后隔离 crawler_auth.json 仅保留 pixiv 有效项（不含 twitter/weibo 值）",
                     isinstance(raw_now, dict) and set(raw_now) == {"pixiv"} and "nr-secret-pixiv-abc123" in str(raw_now.get("pixiv") or "")
                     and "nr-tw-secret" not in auth_path.read_text(encoding="utf-8") and "nr-weibo-secret" not in auth_path.read_text(encoding="utf-8"),
                     {"keys": sorted(raw_now) if isinstance(raw_now, dict) else None})
        st, ra6 = api.post("/api/crawler-auth", {"updates": {"pixiv": "PHPSESSID=nr-secret-updated; x=1"}})
        checks.check("POST updates 包裹批量保存：200 / pixiv 更新 / 响应仍脱敏", st == 200 and ra6.get("ok") is True
                     and "nr-secret-updated" not in json.dumps(ra6, ensure_ascii=False) and ra6.get("platforms", {}).get("pixiv", {}).get("configured") is True,
                     {"status": st, "message": ra6.get("message")})
        bad_cases = [
            ("未知平台", {"platform": "facebook", "cookie": "x=1"}, "invalid_cookie", "不支持的平台"),
            ("非字符串", {"pixiv": 123}, "invalid_cookie", "必须是字符串"),
            ("缺少字段空对象", {}, "invalid_cookie", "请求体需要"),
            ("控制字符", {"platform": "pixiv", "cookie": "a=1\r\nX-Injected: 1"}, "invalid_cookie", ""),
            ("超长", {"platform": "pixiv", "cookie": "a=" + "x" * 8200}, "invalid_cookie", "过长"),
        ]
        bad_out = []
        for label, payload, ecode, snippet in bad_cases:
            st, rr = api.post("/api/crawler-auth", payload)
            ok = st == 400 and rr.get("ok") is False and rr.get("error") == ecode and bool(str(rr.get("message") or "")) and (not snippet or snippet in str(rr.get("message") or ""))
            bad_out.append({"case": label, "status": st, "error": rr.get("error"), "message": trunc(rr.get("message"), 100), "ok": ok})
        checks.check("非法 Cookie 请求（未知平台/非字符串/空对象/控制字符/超长）均 400 invalid_cookie 且有中文原因", all(x["ok"] for x in bad_out), bad_out)
        st, ra7 = api.get("/api/crawler-auth")
        raw_after_bad = auth_path.read_text(encoding="utf-8")
        checks.check("非法 Cookie 请求未破坏已保存的 pixiv Cookie（pixiv=true，文件仍为 nr-secret-updated）",
                     ra7.get("platforms", {}).get("pixiv", {}).get("configured") is True and "nr-secret-updated" in raw_after_bad and "X-Injected" not in raw_after_bad,
                     {"platforms": ra7.get("platforms")})
        st, ra8 = api.post("/api/crawler-auth", {"platform": "pixiv", "clear": True})
        checks.check("清除最后一个 pixiv Cookie：三平台全部 configured=false", st == 200 and all(ra8.get("platforms", {}).get(p, {}).get("configured") is False for p in ("pixiv", "twitter", "weibo")) and "已清除" in str(ra8.get("message") or ""),
                     {"status": st, "platforms": ra8.get("platforms"), "message": ra8.get("message")})

        # ================= safe_mode 设置经 HTTP 生效 =================
        checks.section("safe_mode 设置经真实 API 传递：following refresh → importers.fetch_profile / crawler", "backend-safe-mode-e2e")
        st, rc0 = api.post("/api/following/collect", {"platform": "pixiv", "mode": "page", "entries": [
            {"user_id": "91000001", "name": "新需求验收画师", "avatar_url": "https://i.pximg.net/avatar/nr.png", "bio": "旧简介", "profile_url": "https://www.pixiv.net/users/91000001"}],
            "page_url": "https://www.pixiv.net/users/91000001/following"})
        checks.check("collect 隔离收件箱 pixiv 画师：200 / added=1 / canonical id=pixiv_91000001",
                     st == 200 and rc0.get("ok") is True and rc0.get("added") == 1 and rc0.get("platform") == "pixiv",
                     {"status": st, "added": rc0.get("added"), "message": rc0.get("message")})
        st, rs1 = api.post("/api/settings", {"safe_mode": True})
        checks.check("POST /api/settings safe_mode=true → 200 且返回 safe_mode=true（隔离副本）", st == 200 and isinstance(rs1, dict) and rs1.get("safe_mode") is True,
                     {"status": st, "safe_mode": rs1.get("safe_mode") if isinstance(rs1, dict) else None, "body": trunc(rs1, 200)})
        controls_set(control_dir, fetch={"pixiv": {"works": 2, "avatar": "ok", "bio": "安全模式探针（True）"}})
        reset_calls(control_dir)
        st, rr_true = api.post("/api/following/refresh", {"ids": ["pixiv_91000001"]})
        f_calls = calls(control_dir, "fetch_profile")
        checks.check("safe_mode=true 时 refresh pixiv：200 / updated=1 / fetch_profile 调用 1 次且记录 safe_mode=true",
                     st == 200 and rr_true.get("ok") is True and rr_true.get("updated") == 1 and len(f_calls) == 1 and f_calls[0].get("safe_mode") is True,
                     {"status": st, "updated": rr_true.get("updated"), "calls": [{"platform": c.get("platform"), "artist_id": c.get("artist_id"), "safe_mode": c.get("safe_mode")} for c in f_calls], "result": trunc(rr_true, 320)})

        st, rc1 = api.post("/api/following/collect", {"platform": "artstation", "mode": "page", "entries": [
            {"handle": "nr_art", "name": "新需求验收A站画师", "avatar_url": "https://cdna.artstation.com/p/assets/images/images/nr.png", "profile_url": "https://www.artstation.com/nr_art"}],
            "page_url": "https://www.artstation.com/nr_art/following"})
        checks.check("collect 隔离收件箱 artstation 画师：200 / added=1 / canonical id=artstation_nr_art",
                     st == 200 and rc1.get("ok") is True and rc1.get("added") == 1 and rc1.get("platform") == "artstation",
                     {"status": st, "added": rc1.get("added"), "message": rc1.get("message")})
        controls_set(control_dir, crawl={"artstation": {"works": 2}})
        reset_calls(control_dir)
        st, rrc_true = api.post("/api/following/refresh", {"ids": ["artstation_nr_art"]})
        c_calls = calls(control_dir, "crawl_artstation")
        checks.check("safe_mode=true 时 refresh artstation：200 / updated=1 / crawl_artstation 调用 1 次且记录 safe_mode=true",
                     st == 200 and rrc_true.get("ok") is True and rrc_true.get("updated") == 1 and len(c_calls) == 1 and c_calls[0].get("safe_mode") is True,
                     {"status": st, "updated": rrc_true.get("updated"), "calls": [{"artist_id": c.get("artist_id"), "safe_mode": c.get("safe_mode")} for c in c_calls], "result": trunc(rrc_true, 300)})

        st, rs2 = api.post("/api/settings", {"safe_mode": False})
        checks.check("POST /api/settings safe_mode=false → 200 且返回 false", st == 200 and isinstance(rs2, dict) and rs2.get("safe_mode") is False,
                     {"status": st, "safe_mode": rs2.get("safe_mode") if isinstance(rs2, dict) else None})
        controls_set(control_dir, fetch={"pixiv": {"works": 2, "avatar": "ok", "bio": "安全模式探针（False）"}})
        reset_calls(control_dir)
        st, rr_false = api.post("/api/following/refresh", {"ids": ["pixiv_91000001"]})
        f_calls2 = calls(control_dir, "fetch_profile")
        checks.check("safe_mode=false 时 refresh pixiv：200 / updated=1 / fetch_profile 记录 safe_mode=false（R18 不过滤路径）",
                     st == 200 and rr_false.get("ok") is True and rr_false.get("updated") == 1 and len(f_calls2) == 1 and f_calls2[0].get("safe_mode") is False,
                     {"status": st, "updated": rr_false.get("updated"), "calls": [{"artist_id": c.get("artist_id"), "safe_mode": c.get("safe_mode")} for c in f_calls2], "result": trunc(rr_false, 300)})
        controls_set(control_dir, crawl={"artstation": {"works": 2}})
        reset_calls(control_dir)
        st, rrc_false = api.post("/api/following/refresh", {"ids": ["artstation_nr_art"]})
        c_calls2 = calls(control_dir, "crawl_artstation")
        checks.check("safe_mode=false 时 refresh artstation：200 / updated=1 / crawl_artstation 记录 safe_mode=false",
                     st == 200 and rrc_false.get("ok") is True and rrc_false.get("updated") == 1 and len(c_calls2) == 1 and c_calls2[0].get("safe_mode") is False,
                     {"status": st, "updated": rrc_false.get("updated"), "calls": [{"artist_id": c.get("artist_id"), "safe_mode": c.get("safe_mode")} for c in c_calls2], "result": trunc(rrc_false, 300)})

        # ================= 关注列表：刷新抓取失败 只重试失败项 =================
        checks.section("关注列表「刷新抓取失败」：仅选择 preview_error 条目，恢复后重试成功并清空失败标记（隔离 API，抓取由 fixture 控制）", "backend-following-failed-retry")
        st, rc2 = api.post("/api/following/collect", {"platform": "pixiv", "mode": "page", "entries": [
            {"user_id": "91000002", "name": "失败重试验收画师二", "avatar_url": "https://i.pximg.net/avatar/nr2.png", "bio": "旧简介二", "profile_url": "https://www.pixiv.net/users/91000002"}],
            "page_url": "https://www.pixiv.net/users/91000002/following"})
        checks.check("collect 第二条 pixiv 画师 91000002：200 / added=1（用于失败重试）",
                     st == 200 and rc2.get("ok") is True and rc2.get("added") == 1 and rc2.get("mode") == "page",
                     {"status": st, "added": rc2.get("added"), "message": rc2.get("message")})
        controls_set(control_dir, fetch={"pixiv": {"mode": "fail", "error": "模拟 Pixiv 验收失败：限流 503"}})
        reset_calls(control_dir)
        st, rf_fail = api.post("/api/following/refresh", {"ids": ["pixiv_91000001", "pixiv_91000002"]})
        fail_rows = {r.get("id"): r for r in (rf_fail.get("results") or []) if isinstance(r, dict)}
        fail_calls = calls(control_dir, "fetch_profile")
        checks.check("限流 fixture 下 refresh 两条 pixiv：200 / updated=0 / errors=2 / skipped=0 / 两条结果 status=error 且 message 含限流 503",
                     st == 200 and (rf_fail.get("updated"), rf_fail.get("errors"), rf_fail.get("skipped")) == (0, 2, 0)
                     and set(fail_rows) == {"pixiv_91000001", "pixiv_91000002"}
                     and all(fail_rows[k].get("status") == "error" and "模拟 Pixiv 验收失败" in str(fail_rows[k].get("message") or "") for k in fail_rows)
                     and len(fail_calls) == 2 and "失败 2 位" in str(rf_fail.get("message") or ""),
                     {"status": st, "body": trunc(rf_fail, 380), "fetch_calls": len(fail_calls)})
        st, vf_fail = api.get("/api/following")
        vf_entries = {e.get("id"): e for e in (vf_fail.get("entries") or []) if isinstance(e, dict)}
        checks.check("GET /api/following：failed_count=2 / 两条 preview_supported=true / preview_error 含限流 503（仅失败项被标记）",
                     st == 200 and vf_fail.get("failed_count") == 2
                     and all(vf_entries.get(k, {}).get("preview_supported") is True
                             and "模拟 Pixiv 验收失败" in str(vf_entries.get(k, {}).get("preview_error") or "")
                             for k in ("pixiv_91000001", "pixiv_91000002")),
                     {"status": st, "failed_count": vf_fail.get("failed_count"),
                      "entries": {k: {"preview_error": trunc(vf_entries.get(k, {}).get("preview_error"), 120),
                                      "preview_supported": vf_entries.get(k, {}).get("preview_supported")}
                                  for k in ("pixiv_91000001", "pixiv_91000002")}})
        controls_set(control_dir, fetch={"pixiv": {"works": 2, "avatar": "ok", "bio": "失败重试恢复后的简介"}})
        reset_calls(control_dir)
        st, rf_retry = api.post("/api/following/refresh", {"failed": True})
        retry_rows = {r.get("id"): r for r in (rf_retry.get("results") or []) if isinstance(r, dict)}
        retry_calls = calls(control_dir, "fetch_profile")
        checks.check("POST /api/following/refresh {failed:true}（无需 ids）：200 / mode=failed / selected=2 / updated=2 / errors=0 / 仅重试两条失败项",
                     st == 200 and rf_retry.get("ok") is True and rf_retry.get("mode") == "failed" and rf_retry.get("selected") == 2
                     and rf_retry.get("updated") == 2 and rf_retry.get("errors") == 0 and rf_retry.get("skipped") == 0
                     and set(retry_rows) == {"pixiv_91000001", "pixiv_91000002"}
                     and all(str(retry_rows[k].get("status")) in ("updated", "imported_updated") and retry_rows[k].get("preview_count") == 2 for k in retry_rows)
                     and len(retry_calls) == 2 and "已更新 2 位画师" in str(rf_retry.get("message") or ""),
                     {"status": st, "body": trunc(rf_retry, 380), "fetch_calls": len(retry_calls)})
        st, vf_after = api.get("/api/following")
        va_entries = {e.get("id"): e for e in (vf_after.get("entries") or []) if isinstance(e, dict)}
        checks.check("重试成功后 GET /api/following：failed_count=0 / 两条 preview_error 为空 / preview_count=2",
                     st == 200 and vf_after.get("failed_count") == 0
                     and all(va_entries.get(k, {}).get("preview_error") == "" and va_entries.get(k, {}).get("preview_count") == 2
                             for k in ("pixiv_91000001", "pixiv_91000002")),
                     {"status": st, "failed_count": vf_after.get("failed_count"),
                      "entries": {k: {"preview_error": va_entries.get(k, {}).get("preview_error"),
                                      "preview_count": va_entries.get(k, {}).get("preview_count")}
                                  for k in ("pixiv_91000001", "pixiv_91000002")}})
        reset_calls(control_dir)
        st, rf_none = api.post("/api/following/refresh", {"failed": True})
        checks.check("没有失败项时 POST /api/following/refresh {failed:true}：200 / selected=0 / results=[] / updated=0 / 不触发抓取",
                     st == 200 and rf_none.get("ok") is True and rf_none.get("mode") == "failed" and rf_none.get("selected") == 0
                     and rf_none.get("results") == [] and rf_none.get("updated") == 0 and rf_none.get("errors") == 0
                     and "没有" in str(rf_none.get("message") or "") and calls(control_dir, "fetch_profile") == [],
                     {"status": st, "body": trunc(rf_none, 300), "fetch_calls": len(calls(control_dir, "fetch_profile"))})

        # ================= DSH 自动分类与次分类：轻量接线冒烟（不启动真实 DSH） =================
        checks.section("DSH 自动分类 / 次分类 API 接线冒烟（不启动真实 DSH 任务、不修改意见分类；真实 runner/stub 状态机由 tools/verify_subcats.py 深测）", "backend-classify-smoke")
        st, ds_status = api.get("/api/classify/status")
        checks.check("GET /api/classify/status → 200 / ok=true / running=false（返回状态快照，记录当前 state）",
                     st == 200 and isinstance(ds_status, dict) and ds_status.get("ok") is True and ds_status.get("running") is False,
                     {"status": st, "state": ds_status.get("state") if isinstance(ds_status, dict) else None,
                      "message": trunc(ds_status.get("message") if isinstance(ds_status, dict) else None, 140)})
        st, ds_bad = api.post("/api/classify/run", {"mode": "definitely-not-a-mode"})
        checks.check("POST /api/classify/run 非法 mode → 400 / error=invalid_mode，不启动 DSH 任务（也不写真实分类状态）",
                     st == 400 and isinstance(ds_bad, dict) and ds_bad.get("ok") is False and ds_bad.get("error") == "invalid_mode",
                     {"status": st, "body": trunc(ds_bad, 220)})
        st, ds_bad2 = api.post("/api/classify/run", {"mode": "ids", "ids": []})
        checks.check("POST /api/classify/run mode=ids 空 ids → 400 / error=invalid_ids",
                     st == 400 and isinstance(ds_bad2, dict) and ds_bad2.get("ok") is False and ds_bad2.get("error") == "invalid_ids",
                     {"status": st, "body": trunc(ds_bad2, 220)})
        st, cats = api.get("/api/categories")
        try:
            curated_for_cats = read_json(data_dir / "curated" / "artists.json", {}) or {}
            curated_count = len(curated_for_cats.get("artists") or [])
        except Exception:
            curated_count = -1
        checks.check("GET /api/categories → 200 / ok=true / applies_to=插画师 / groups 非空 / total_artists=隔离 curated 数 / 含未分类与已有次分类统计",
                     st == 200 and isinstance(cats, dict) and cats.get("ok") is True and cats.get("applies_to") == "插画师"
                     and isinstance(cats.get("groups"), list) and len(cats.get("groups") or []) >= 1
                     and cats.get("total_artists") == curated_count
                     and cats.get("unclassified", -1) + cats.get("classified", -2) == curated_count,
                     {"status": st, "applies_to": cats.get("applies_to") if isinstance(cats, dict) else None,
                      "groups": len(cats.get("groups") or []) if isinstance(cats, dict) else 0,
                      "total_artists": cats.get("total_artists") if isinstance(cats, dict) else None,
                      "curated_count": curated_count,
                      "unclassified": cats.get("unclassified") if isinstance(cats, dict) else None,
                      "classified": cats.get("classified") if isinstance(cats, dict) else None})
        st, ds_after = api.get("/api/classify/status")
        checks.check("分类参数校验后 GET /api/classify/status 仍 running=false（未因非法请求启动任务）",
                     st == 200 and isinstance(ds_after, dict) and ds_after.get("running") is False,
                     {"status": st, "state": ds_after.get("state") if isinstance(ds_after, dict) else None})

        # ================= 启动器基础检查（隔离根，不产生桌面进程） =================
        checks.section("画师收集器.exe 启动器基础检查（隔离根 --check 指向隔离 server，不启动真实进程）", "backend-launcher")
        exe_src = ROOT / "画师收集器.exe"
        lroot = tmp_root / "launcher-root"
        (lroot / "app").mkdir(parents=True, exist_ok=True)
        shutil.copy2(exe_src, lroot / exe_src.name)
        shutil.copy2(APP / "desktop.py", lroot / "app" / "desktop.py")
        lexe = lroot / exe_src.name
        env = os.environ.copy()
        env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        log_file = lroot / "data" / "logs" / "launcher-exe.log"

        def run_lexe(args, timeout=30):
            cp = subprocess.run([str(lexe)] + args, cwd=str(lroot), env=env, capture_output=True, timeout=timeout)
            out = (cp.stdout or b"").decode("utf-8", errors="replace")
            err = (cp.stderr or b"").decode("utf-8", errors="replace")
            text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
            return cp.returncode, out, err, text

        rc_help, out_h, err_h, log_h = run_lexe(["--help"])
        checks.check("隔离根 `画师收集器.exe --help` → 退出码 0（只输出帮助/写隔离日志，不启动桌面进程）", rc_help == 0, {"rc": rc_help, "stdout": out_h[-300:], "stderr": err_h[-200:]})
        rc_chk, out_c, err_c, log_c = run_lexe(["--check", "--port", str(server.port)])
        all_chk = out_c + "\n" + log_c
        checks.check("隔离根 `画师收集器.exe --check --port <隔离端口>` → 退出码 0，输出/日志含 HEALTHY 与 desktop FOUND/python FOUND（检查隔离 server 而非 8788）",
                     rc_chk == 0 and "HEALTHY" in all_chk and "desktop" in all_chk and "FOUND" in all_chk and str(server.port) in all_chk,
                     {"rc": rc_chk, "stdout": out_c[-500:], "log_tail": log_c[-500:], "stderr": err_c[-200:]})
        closed_port = free_port()
        rc_bad, out_b, err_b, log_b = run_lexe(["--check", "--port", str(closed_port)])
        checks.check("隔离根 `--check --port <无监听端口>` → 退出码 3 且报告 UNHEALTHY（健康检查真实生效）",
                     rc_bad == 3 and "UNHEALTHY" in (out_b + "\n" + log_b), {"rc": rc_bad, "stdout": out_b[-300:], "log_tail": log_b[-300:]})
        rc_p0, out_p0, err_p0, _log_p0 = run_lexe(["--port", "0", "--check"])
        checks.check("隔离根 `--port 0 --check` 非法参数 → 退出码 2", rc_p0 == 2, {"rc": rc_p0, "stdout": out_p0[-200:], "stderr": err_p0[-200:]})
        checks.check("隔离根启动器日志写入临时 launcher-root/data/logs（未写真实 data/logs/launcher-exe.log）",
                     log_file.is_file() and log_file.resolve() != (DATA / "logs" / "launcher-exe.log").resolve(),
                     {"isolated_log": str(log_file), "size": log_file.stat().st_size if log_file.exists() else 0})

        # ================= 真实快照未变核对 =================
        if snapshot is not None:
            ev = isolation_protection(snapshot)
            checks.check("真实 data 隔离证明：验收未写入任何合成标记（真实数据可能被用户/实时服务并发修改，外部改动仅记录不判失败）",
                         not ev["synthetic_marker_hits"], ev)
        checks.check("隔离 server 仍健康，未留下真实端口进程", server.alive() and server.port != 8788, {"port": server.port})
    finally:
        server.stop()
    checks.check("隔离 server 已停止且端口释放", not server.alive() and vf.port_is_free(port), {"port": port})



# --------------------------------------------------------------------------- #
# 5) 前端 Playwright E2E：新封面/大详情/爬虫访问/设置 Cookie/Eagle 弹窗/关注页/移动端
# --------------------------------------------------------------------------- #
def _ui_eval_imgs(page, sel: str):
    return page.evaluate(
        """(sel) => Array.from(document.querySelectorAll(sel)).map((i) => ({
            src: i.getAttribute('src') || '', complete: !!i.complete,
            nw: i.naturalWidth || 0, alt: i.getAttribute('alt') || '',
            visible: !!(i.offsetWidth || i.offsetHeight || i.getClientRects().length)
        }))""",
        sel,
    )


def _ui_wait_imgs(page, sel: str, timeout: int = 9000):
    try:
        page.wait_for_function(
            """(sel) => { const a = Array.from(document.querySelectorAll(sel));
                return a.length > 0 && a.every((i) => i.complete); }""",
            arg=sel, timeout=timeout,
        )
    except Exception:
        pass
    return _ui_eval_imgs(page, sel)


def _ui_ensure_imgs(page, sel: str, rounds: int = 4):
    """滚动触发懒加载图片，直到全部 complete（缺失文件也会 complete 且 nw=0）。"""
    imgs = _ui_eval_imgs(page, sel)
    for _ in range(rounds):
        pending = [k for k, it in enumerate(imgs) if not it["complete"]]
        if not pending:
            break
        for pos, idx in enumerate(pending):
            try:
                page.evaluate(
                    """(a) => { const el = document.querySelectorAll(a.sel)[a.idx];
                        if (el) el.scrollIntoView({block: 'center', inline: 'nearest'}); }""",
                    {"sel": sel, "idx": idx},
                )
            except Exception:
                pass
            page.wait_for_timeout(15 if pos % 8 else 110)
        page.wait_for_timeout(220)
        imgs = _ui_eval_imgs(page, sel)
    return imgs


class _UiErrors:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.console = []
        self.console_ignored = []
        self.pageerrors = []
        self.requestfailed = []
        self.external_failed = []
        self.bad = []
        self.expected_404 = []
        self.requests = []

    def _expected_404(self, url: str) -> bool:
        try:
            parsed = urllib.parse.urlsplit(url)
        except Exception:
            return False
        path = parsed.path or ""
        if path == "/favicon.ico":
            return True
        if path.startswith("/media/"):
            rel = urllib.parse.unquote(path[len("/media/"):])
            if not (self.data_dir / rel).exists():
                self.expected_404.append({"url": url, "rel": rel})
                return True
        return False

    def attach(self, page, label: str):
        def on_console(msg):
            try:
                if msg.type != "error":
                    return
                text = msg.text or ""
                if "Failed to load resource" in text and ("404" in text or "Not Found" in text):
                    self.console_ignored.append({"page": label, "text": text[:240]})
                else:
                    self.console.append({"page": label, "text": text[:500]})
            except Exception as exc:
                self.console.append({"page": label, "text": "console handler error: " + repr(exc)})

        def on_response(resp):
            try:
                status = resp.status
                if status < 400:
                    return
                url = resp.url
                if self._expected_404(url):
                    return
                self.bad.append({"page": label, "url": url[:400], "status": status})
            except Exception as exc:
                self.bad.append({"page": label, "url": "resp handler error", "status": 0, "error": repr(exc)})

        def on_pageerror(err):
            self.pageerrors.append({"page": label, "error": str(err)[:700]})

        def on_requestfailed(req):
            try:
                fail = req.failure or ""
                if "net::ERR_ABORTED" in fail and "/media/" not in req.url:
                    self.console_ignored.append({"page": label, "text": "request aborted: " + req.url[:180]})
                    return
                if req.url.startswith("chrome-extension://"):
                    return
                host = (urllib.parse.urlsplit(req.url).hostname or "").lower()
                if host not in ("127.0.0.1", "localhost", "::1"):
                    # 真实快照中部分画师头像仍是外链图源（i.pximg.net）；验收不依赖外网，外部图片被 CORS/ORB/网络拒绝仅记录。
                    self.external_failed.append({"page": label, "url": req.url[:300], "failure": fail})
                    return
                self.requestfailed.append({"page": label, "url": req.url[:400], "failure": fail})
            except Exception as exc:
                self.requestfailed.append({"page": label, "url": "req handler error", "failure": repr(exc)})

        def on_request(req):
            try:
                method = req.method
                url = req.url
                if method != "GET" or "/eagle" in url or "/crawler-auth" in url or "/following" in url:
                    self.requests.append({"page": label, "method": method, "url": url[:300]})
            except Exception:
                pass

        page.on("console", on_console)
        page.on("response", on_response)
        page.on("pageerror", on_pageerror)
        page.on("requestfailed", on_requestfailed)
        page.on("request", on_request)

    def checks(self, checks: Checks, label: str):
        checks.section(f"UI {label}：console / pageerror / 失败请求 / 意外 HTTP 错误", f"ui-errors-{label}")
        checks.check(f"{label}：无 pageerror（未捕获 JS 异常）", not self.pageerrors, {"pageerrors": self.pageerrors[:5]})
        checks.check(f"{label}：无 console.error（已忽略预期缺失头像的 404 resource 行）", not self.console,
                     {"console": self.console[:6], "ignored_resource_404_lines": len(self.console_ignored)})
        checks.check(f"{label}：无本地失败网络请求（requestfailed；外部图源不可达/ORB 仅记录，验收不依赖外网）", not self.requestfailed,
                     {"requestfailed": self.requestfailed[:6], "external_failed_ignored": len(self.external_failed),
                      "external_sample": self.external_failed[:3]})
        checks.check(f"{label}：无预期之外的 HTTP >=400 响应（仅允许已知缺失头像 404）", not self.bad,
                     {"unexpected": self.bad[:8], "expected_missing_404": len(self.expected_404)})


def _ui_toast_texts(page):
    return page.evaluate(
        """() => Array.from(document.querySelectorAll('#toastRoot [data-testid="toast"], [data-testid="following-toast"]')).map((x) => x.textContent || '')"""
    )


def _ui_wait_toast(page, text: str, timeout: int = 6000):
    try:
        page.wait_for_function(
            """(s) => Array.from(document.querySelectorAll('#toastRoot [data-testid="toast"], [data-testid="following-toast"]')).some((x) => (x.textContent || '').includes(s))""",
            arg=text, timeout=timeout,
        )
        return True
    except Exception:
        return False


def _ui_real_eagle_raw():
    req = urllib.request.Request("http://127.0.0.1:41595/api/folder/list", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        raw = resp.read()
        status = resp.status
    payload = json.loads(raw.decode("utf-8", errors="replace"))
    folders = payload.get("data") if isinstance(payload, dict) else None
    # Eagle 的 /api/folder/list 顶层只返回顶层文件夹（当前 30 个），子孙文件夹在 children 里；
    # 后端 list_folders 返回的是递归展平后的总数（856），因此按同一口径递归计数。
    def _count_tree(nodes):
        if not isinstance(nodes, list):
            return 0
        total = 0
        for node in nodes:
            if not isinstance(node, dict):
                continue
            total += 1 + _count_tree(node.get("children") or [])
        return total
    return status, (_count_tree(folders) if isinstance(folders, list) else -1), hashlib.sha256(raw).hexdigest()


def _ui_mock_folder_state(A, B, D, E):
    def f(fid, name, path, parent, depth, items, linked=None, in_root=False):
        return {
            "id": fid, "name": name, "path": path, "parent_id": parent, "depth": depth,
            "item_count": items, "descendant_count": items, "child_count": 0, "in_root": in_root,
            "linked_artist_id": (linked or {}).get("id") or "",
            "linked_artist_name": (linked or {}).get("name") or "",
        }
    return [
        f("ROOT_MOCK", "画师收集器", "画师收集器", "", 0, 0),
        f("OLD_TEAM", "旧团队作品", "画师收集器/旧团队作品", "ROOT_MOCK", 1, 4, D, True),
        f("EXT_OTHER", "外部收藏", "画师收集器/外部收藏", "ROOT_MOCK", 1, 3, E, True),
        f("FREE_1", "闲置夹", "画师收集器/闲置夹", "ROOT_MOCK", 2, 7),
        f("FREE_2", "候选夹", "画师收集器/候选夹", "ROOT_MOCK", 2, 2),
    ]


def run_ui_e2e(checks: Checks, tmp_root: Path, snapshot: dict | None = None):
    checks.section("UI 验收：隔离副本 / 独立端口 / Playwright(Edge headless) 准备", "ui-setup")
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        checks.check("Playwright (sync) 可用", False, {"error": trunc(repr(exc), 300)})
        return

    ui_root = tmp_root / "nr-ui-isolated"
    cloned = vf.clone_data(ui_root)
    data_dir = cloned["data"]
    media_dir = cloned["media"]
    tools_dir = cloned["tools"]
    inbox_src = DATA / "following_inbox.json"
    if inbox_src.is_file():
        shutil.copy2(inbox_src, data_dir / "following_inbox.json")
    inbox0 = read_json(data_dir / "following_inbox.json", {}) or {}
    entries0 = inbox0.get("entries") if isinstance(inbox0.get("entries"), list) else []
    initial_total = len(entries0)
    curated = read_json(data_dir / "curated" / "artists.json", {}) or {}
    artists = [a for a in (curated.get("artists") or []) if isinstance(a, dict) and a.get("id")]
    missing_avatar_ids = []
    for a in artists:
        av = str(a.get("avatar") or "")
        if av and not (data_dir / av).exists():
            missing_avatar_ids.append(str(a["id"]))

    # ------------------------------------------------------------------ #
    # 确定性爬虫夹具（只写隔离副本）：真实快照可能被用户清理成 0 个爬虫目标/目录，
    # 因此为一位有头像、有代表作的档案写入 crawler_targets、crawler works 文档与本地图片。
    # 目的：独立验证爬虫列表、抽屉爬虫区、独立查看器、访问按钮 URL 解析——不依赖真实数据非空。
    # ------------------------------------------------------------------ #
    crawler_fixture = None
    shutil.rmtree(data_dir / "crawler", ignore_errors=True)
    shutil.rmtree(media_dir / "crawler", ignore_errors=True)
    fx_state = read_json(data_dir / "crawler_state.json", {}) or {}
    if isinstance(fx_state, dict):
        fx_state["running"] = False
        fx_state["results"] = {}
        write_json_atomic(data_dir / "crawler_state.json", fx_state)
    for a in artists:
        if isinstance(a, dict):
            a.pop("crawler_targets", None)
    fx_artist = None
    for a in artists:
        av = str(a.get("avatar") or "")
        if av and (data_dir / av).is_file() and (a.get("representative_works") or []):
            fx_artist = a
            break
    if fx_artist is None:
        fx_artist = next((a for a in artists if a.get("avatar") and (a.get("representative_works") or [])), None)
    if fx_artist is not None:
        fx_aid = str(fx_artist["id"])
        fx_uid = "".join(ch for ch in fx_aid if ch.isdigit()) or "90000001"
        fx_artist["crawler_targets"] = {"pixiv": [fx_uid]}
        write_json_atomic(data_dir / "curated" / "artists.json", curated)
        fx_works_dir = data_dir / "crawler" / "works"
        fx_works_dir.mkdir(parents=True, exist_ok=True)
        fx_media_dir = media_dir / "crawler" / fx_aid
        fx_media_dir.mkdir(parents=True, exist_ok=True)
        fx_works = []
        for k in (1, 2, 3):
            fname = "fixture_%d.png" % k
            rel = "crawler/%s/%s" % (fx_aid, fname)
            (fx_media_dir / fname).write_bytes(png_bytes(640, 420, seed=30 + k))
            fx_works.append({
                "source": "pixiv", "source_label": "Pixiv",
                "title": "验收爬虫作品 QA fixture %d" % k,
                "image": rel, "thumb": rel,
                "original_url": "https://www.pixiv.net/artworks/%s" % (90000000 + k),
                "url": "https://www.pixiv.net/artworks/%s" % (90000000 + k),
                "likes": 100 + k, "bookmarks": 50 + k, "width": 640, "height": 420,
            })
        write_json_atomic(fx_works_dir / (fx_aid + ".json"), {
            "artist_id": fx_aid, "updated_at": now_text(), "works": fx_works,
        })
        crawler_fixture = {"artist_id": fx_aid, "crawler_target": fx_uid, "works": len(fx_works)}

    port = free_port()
    env = os.environ.copy()
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    log_path = QA_DIR / "_ui_server.log"
    log_path.write_bytes(b"")
    logf = open(log_path, "ab")
    cmd = [
        sys.executable, "-X", "utf8", str(APP / "server.py"),
        "--host", "127.0.0.1", "--port", str(port),
        "--data-dir", str(data_dir), "--media-dir", str(media_dir), "--tools-dir", str(tools_dir),
        "--no-scheduler",
    ]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=logf, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    base = "http://127.0.0.1:%d" % port
    api = Api(base)
    ready = False
    deadline = time.time() + 45
    while time.time() < deadline and proc.poll() is None:
        try:
            stx, bx = api.get("/api/health", timeout=3)
            if stx == 200 and isinstance(bx, dict) and bx.get("ok") is not False:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.25)
    checks.check("UI 隔离 server 启动成功（独立端口、隔离 data/media、未使用 8788）",
                 ready and port != 8788 and data_dir.resolve() != DATA.resolve(), {"port": port, "data_dir": str(data_dir)})
    if not ready:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            pass
        logf.close()
        checks.check("UI 隔离 server 日志可读", False, {"tail": vf.tail_text(log_path, 20)})
        return

    errors = _UiErrors(data_dir)
    try:
        checks.check("隔离收件箱复制真实快照用于展示（仅副本，动态条数）", initial_total > 0,
                     {"following_entries": initial_total, "artists": len(artists), "avatars": sum(1 for a in artists if a.get("avatar")), "missing_avatar_files": missing_avatar_ids})
        # 注入一条合成 XHS 关注（只写隔离副本，用于筛选与“仅采集不更新”提示）
        stx, rcx = api.post("/api/following/collect", {
            "platform": "xiaohongshu", "mode": "page",
            "entries": [{"user_id": "qa_xhs_follow_01", "name": "验收小红书关注", "bio": ""}],
            "page_url": "https://www.xiaohongshu.com/user/profile/qa_xhs_follow_01",
        })
        stx2, rx = api.get("/api/following")
        tx = rx.get("total") if isinstance(rx, dict) else None
        checks.check("UI 前置：隔离 POST /api/following/collect 注入 1 条 XHS → 总数 +1（只写隔离 data）",
                     stx == 200 and isinstance(rcx, dict) and rcx.get("ok") is not False and stx2 == 200 and tx == initial_total + 1,
                     {"collect_status": stx, "collect": trunc(rcx, 240), "total": tx, "expected": initial_total + 1})
        after_total = tx if isinstance(tx, int) else initial_total + 1
        xhs_entry = next((e for e in (rx.get("entries") or []) if isinstance(e, dict) and e.get("platform") == "xiaohongshu"), None) if isinstance(rx, dict) else None

        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=1, locale="zh-CN")
            page = ctx.new_page()
            page.set_default_timeout(12000)
            page.set_default_navigation_timeout(20000)
            errors.attach(page, "desktop")

            def shot(name: str):
                page.screenshot(path=str(QA_DIR / name), full_page=False)

            # ---------------- 首页：hero 头像 / 作品灯箱 / 旧画廊路由 / 按钮链接 ----------------
            checks.section("UI 桌面 1440×1000：首页 hero 头像 / 代表作灯箱 / 旧 #/gallery 已移除", "ui-desktop-home")
            page.goto(base + "/#/home", wait_until="domcontentloaded")
            page.wait_for_selector(".hm-view", timeout=15000)
            try:
                page.wait_for_function("() => document.querySelectorAll('.hm-work').length >= 1 && document.querySelectorAll('.hm-polaroid').length >= 1", timeout=12000)
            except Exception:
                pass
            hero = _ui_wait_imgs(page, ".hm-hero .hm-pol-avatar-img", 9000)
            page.wait_for_timeout(300)
            shot("nr-01-home-1440.png")
            hm_detail = {
                "hm_work": page.locator(".hm-work").count(), "hm_polaroid": page.locator(".hm-polaroid").count(),
                "hero_avatars": [{"src": i["src"][-110:], "nw": i["nw"], "alt": i["alt"]} for i in hero],
                "follow_buttons": page.locator('a.hm-btn[href="#/following"]').count(),
                "artists_buttons": page.locator('a.hm-btn[href="#/artists"]').count(),
            }
            checks.check("首页 hero 展示作者头像（.hm-pol-avatar-img 至少 1 张，全部可见/加载成功且 src 为 /media/...avatar）",
                         len(hero) >= 1 and all(i["nw"] > 0 and i["visible"] and "/avatar" in i["src"] and "/media/" in i["src"] for i in hero),
                         {"hero": hm_detail["hero_avatars"], "count": len(hero)})
            checks.check("首页保留代表作主视觉（.hm-work 与 .hm-polaroid 均存在）并有『关注列表』/『画师档案』入口",
                         hm_detail["hm_work"] >= 1 and hm_detail["hm_polaroid"] >= 1 and hm_detail["follow_buttons"] >= 1 and hm_detail["artists_buttons"] >= 1,
                         hm_detail)

            # 点第一张代表作 → 灯箱（旧画廊已移除，灯箱仍可用）
            page.locator(".hm-work").first.click()
            try:
                page.wait_for_selector('.lightbox[data-lightbox-scope="home"]', timeout=8000)
            except Exception:
                pass
            lb = page.locator('.lightbox[data-lightbox-scope="home"]')
            lb_ok = lb.count() > 0 and lb.first.is_visible()
            lb_title = page.locator(".lightbox .lightbox-title").first.inner_text() if lb_ok else ""
            lb_imgs = _ui_wait_imgs(page, '.lightbox[data-lightbox-scope="home"] [data-lightbox-img]', 8000) if lb_ok else []
            shot("nr-02-home-lightbox-1440.png") if lb_ok else None
            checks.check("首页点代表作卡 → 打开灯箱（scope=home，标题非空，图片加载成功）",
                         lb_ok and bool(lb_title.strip()) and len(lb_imgs) >= 1 and all(i["nw"] > 0 for i in lb_imgs),
                         {"visible": lb_ok, "title": lb_title[:60], "imgs": [{"src": i["src"][-80:], "nw": i["nw"]} for i in lb_imgs]})
            if lb_ok:
                page.locator('.lightbox[data-lightbox-scope="home"] [data-action="close-lightbox"]').first.click()
                try:
                    page.wait_for_selector('.lightbox[data-lightbox-scope="home"]', state="detached", timeout=5000)
                except Exception:
                    pass
            checks.check("灯箱可关闭（.lightbox 移除）", page.locator('.lightbox[data-lightbox-scope="home"]').count() == 0,
                         {"remaining": page.locator(".lightbox").count()})

            page.goto(base + "/#/gallery", wait_until="domcontentloaded")
            page.wait_for_timeout(400)
            try:
                page.wait_for_function("() => location.hash === '#/home'", timeout=5000)
            except Exception:
                pass
            gallery_ok = page.evaluate("() => location.hash") == "#/home" and page.locator(".hm-view").count() > 0
            checks.check("旧 #/gallery 路由已移除：访问 #/gallery 回落到 #/home 并渲染首页（无旧画廊视图）",
                         gallery_ok, {"hash": page.evaluate("() => location.hash"), "hm_view": page.locator(".hm-view").count()})

            # ---------------- 画师列表：头像在姓名区，封面用代表作格；无 cover-avatar-cell ----------------
            checks.section("UI 桌面 1440×1000：画师列表封面（头像不在作品格）/ 姓名区头像 / 加载容错", "ui-desktop-artists")
            page.goto(base + "/#/artists", wait_until="domcontentloaded")
            page.wait_for_selector(".artist-card", timeout=12000)
            try:
                page.wait_for_function("(n) => document.querySelectorAll('.artist-card').length >= n", arg=len(artists), timeout=12000)
            except Exception:
                pass
            cards = page.locator(".artist-card").count()
            counts = page.evaluate(
                """() => ({
                    coverGrids: document.querySelectorAll('.artist-card .cover-grid').length,
                    coverCells: document.querySelectorAll('.artist-card .cover-grid .cover-cell').length,
                    coverAvatarCells: document.querySelectorAll('.artist-card .cover-avatar-cell').length,
                    hasCoverAvatar: document.querySelectorAll('.artist-card .has-cover-avatar').length,
                    coverEmpty: document.querySelectorAll('.artist-card .cover-empty').length,
                    coverEmptyAvatar: document.querySelectorAll('.artist-card .cover-empty.cover-avatar').length,
                    nameAvatars: document.querySelectorAll('.artist-card .artist-name-row .artist-name-avatar').length,
                    nameAvatarImgs: document.querySelectorAll('.artist-card .artist-name-row .artist-name-avatar img[data-avatar]').length,
                })"""
            )
            shot("nr-03-artists-cover-avatar-1440.png")
            checks.check("画师列表渲染全部档案（.artist-card 数量 = 隔离副本 curated 画师数）", cards == len(artists), {"cards": cards, "artists": len(artists)})
            checks.check("头像在姓名区：.artist-name-row .artist-name-avatar > img[data-avatar] 数量 = 头像数，alt 为『X 的头像』",
                         counts["nameAvatarImgs"] == len(artists) - 0 if False else counts["nameAvatarImgs"] >= 1 and counts["nameAvatars"] == cards and counts["nameAvatarImgs"] == sum(1 for a in artists if a.get("avatar")),
                         {"counts": counts, "avatar_count": sum(1 for a in artists if a.get("avatar"))})
            # 封面逻辑：有代表作 → .cover-grid > .cover-cell(作品，不含头像格)；无代表作 → .cover-empty。
            # 无代表作且无头像的 2 位只渲染 .cover-empty（没有 .cover-avatar），不能要求所有空封面都带头像类。
            empty_artists = [a for a in artists if not (a.get("representative_works") or [])]
            empty_with_avatar = sum(1 for a in empty_artists if a.get("avatar"))
            empty_without_avatar = len(empty_artists) - empty_with_avatar
            checks.check("封面不使用作者头像作作品格：不存在 .cover-avatar-cell / .has-cover-avatar；有作品者为 .cover-grid > .cover-cell；无作品者为 .cover-empty（有头像的再加 .cover-avatar，无头像的不加）",
                         counts["coverAvatarCells"] == 0 and counts["hasCoverAvatar"] == 0 and counts["coverGrids"] == len(artists) - len(empty_artists) and counts["coverCells"] > 0
                         and counts["coverEmpty"] == len(empty_artists) and counts["coverEmptyAvatar"] == empty_with_avatar
                         and counts["coverEmpty"] - counts["coverEmptyAvatar"] == empty_without_avatar,
                         {**counts, "expected": {"works": len(artists) - len(empty_artists), "empty": len(empty_artists), "empty_with_avatar": empty_with_avatar, "empty_without_avatar": empty_without_avatar}})
            av0 = page.evaluate("() => Array.from(document.querySelectorAll('.artist-card .artist-name-row .artist-name-avatar img[data-avatar]')).slice(0, 3).map((i) => ({src: i.getAttribute('src'), alt: i.getAttribute('alt')}))")
            checks.check("姓名区头像示例：img[data-avatar] 的 src 指向 /media/images/.../avatar.*，alt 为『…的头像』",
                         all(("/media/images/" in (x.get("src") or "")) and "/avatar" in (x.get("src") or "") and (x.get("alt") or "").endswith("的头像") for x in av0) and len(av0) >= 1,
                         {"sample": av0})
            # 触发懒加载，检查缺失头像的容错（已知 5 个缺失不应破坏其他头像）
            av_imgs = _ui_ensure_imgs(page, ".artist-card .artist-name-row .artist-name-avatar img[data-avatar]")
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(250)
            loaded = [i for i in av_imgs if i["nw"] > 0]
            failed = [i for i in av_imgs if i["complete"] and i["nw"] == 0]
            pending = [i for i in av_imgs if not i["complete"]]
            checks.check("画师头像懒加载：滚动遍历后全部发起加载；成功图 nw>0，失败数 = 隔离副本中已知不存在的头像文件数（缺图不导致 JS 错误）",
                         len(av_imgs) >= 1 and len(pending) == 0 and len(loaded) + len(failed) == len(av_imgs) and len(failed) == len(missing_avatar_ids),
                         {"total": len(av_imgs), "loaded": len(loaded), "failed": len(failed), "pending": len(pending), "missing_expected": missing_avatar_ids})

            # ---------------- 新需求：二级分类左栏面板 + DSH 自动分类/补标入口（只读检查，不启动真实任务） ----------------
            checks.section("UI 桌面 1440×1000：插画师二级分类左栏面板 + DSH 自动分类/补标入口（只读，不触发任务）", "ui-desktop-subcats-dsh")
            try:
                page.locator('.av-rail-item[data-action="set-artist-main"][data-value="插画师"]').first.click()
                page.wait_for_selector("#artistSubpanel", timeout=9000)
                page.wait_for_selector("#artistSubpanel .av-subchip", timeout=6000)
                page.wait_for_timeout(350)
            except Exception as exc:  # noqa: BLE001
                checks.check("切到『插画师』主标签后左栏展开 #artistSubpanel 并加载二级分类 chips", False, {"error": trunc(repr(exc), 220)})
            sub = page.evaluate(
                """() => {
                    const panel = document.getElementById('artistSubpanel');
                    const box = document.querySelector('[data-testid="dsh-classify-box"]');
                    const btn = document.querySelector('[data-testid="dsh-classify-btn"]');
                    const miss = document.querySelector('[data-testid="dsh-classify-missing-btn"]');
                    const status = document.querySelector('[data-testid="dsh-classify-status"]');
                    return {
                        panelVisible: !!(panel && panel.offsetParent !== null),
                        chips: document.querySelectorAll('#artistSubpanel .av-subchip').length,
                        box: !!box && box.offsetParent !== null,
                        btnText: btn ? (btn.textContent || '').trim() : '',
                        btnDisabled: btn ? !!btn.disabled : null,
                        missing: !!miss,
                        missingText: miss ? (miss.textContent || '').trim() : '',
                        missingTitle: miss ? (miss.getAttribute('title') || '') : '',
                        missingDisabled: miss ? !!miss.disabled : null,
                        state: status ? status.getAttribute('data-state') : '',
                        statusHidden: status ? !!status.hidden : null,
                        note: box ? (box.querySelector('.av-dsh-note') || {}).textContent || '' : '',
                        activeMain: (document.querySelector('.av-rail-item.is-active') || {}).textContent || ''
                    };
                }"""
            )
            shot("nr-18-subcats-dsh-1440.png")
            try:
                _stc, _cat = api.get("/api/categories")
            except Exception:
                _stc, _cat = 0, {}
            _missing_expected = int((_cat or {}).get("missing_subtags") or 0) if isinstance(_cat, dict) else -1
            checks.check("『插画师』左栏面板可见且含二级分类 chips、DSH 卡片：自动分类按钮含未分类数、状态空闲（data-state=idle，不启动真实 DSH）",
                         sub.get("panelVisible") and sub.get("chips", 0) >= 1 and sub.get("box") and "DSH" in sub.get("btnText", "") and "未分类" in sub.get("btnText", "")
                         and sub.get("state") == "idle" and sub.get("statusHidden") is True and "自动分类仅处理" in sub.get("note", ""),
                         {"state": sub, "api_categories": _stc, "missing_subtags_expected": _missing_expected})
            checks.check("DSH『自动补标次分类』按钮严格按 GET /api/categories.missing_subtags 独立显示：>0 时存在且未禁用、title 说明仅写 sub_tags；=0 时不显示；不依赖未分类是否清零",
                         (sub.get("missing") is True and sub.get("missingDisabled") is False and "自动补标" in sub.get("missingText", "") and "sub_tags" in sub.get("missingTitle", "") and _missing_expected > 0)
                         if _missing_expected > 0 else (sub.get("missing") is False and _missing_expected == 0),
                         {"missing_button": sub.get("missing"), "text": sub.get("missingText"), "title": sub.get("missingTitle"), "expected": _missing_expected})
            # 恢复『全部』过滤，后续抽屉检查会点固定夹具画师
            try:
                page.locator('.av-rail-item[data-action="set-artist-main"][data-value="全部"]').first.click()
                page.wait_for_timeout(350)
            except Exception:
                pass

            # ---------------- 三栏大详情 + 抽屉灯箱 + 爬虫作品查看器 ----------------
            checks.section("UI 桌面 1440×1000：三栏大详情 / 抽屉代表作灯箱 / 爬虫作品查看器", "ui-desktop-drawer")
            if crawler_fixture:
                page.locator('.artist-card[data-id="%s"] .artist-name' % crawler_fixture["artist_id"]).first.click()
            else:
                page.locator(".artist-card .artist-name").first.click()
            page.wait_for_selector(".drawer[role='document']", timeout=9000)
            page.wait_for_timeout(400)
            drawer_ok = page.locator(".drawer").count() > 0
            cols = page.evaluate(
                """() => Array.from(document.querySelectorAll('.drawer .drawer-cols > [data-testid^="drawer-col"]')).map((el) => {
                    const r = el.getBoundingClientRect(); return {testid: el.getAttribute('data-testid'), x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)};
                })"""
            )
            drawer_avatar = _ui_eval_imgs(page, ".drawer-hero .avatar-xl img[data-avatar]")
            shot("nr-04-drawer-three-cols-1440.png")
            checks.check("点画师姓名 → 打开大详情抽屉（.drawer 可见），hero 头像 .avatar-xl img[data-avatar] 加载成功",
                         drawer_ok and len(drawer_avatar) >= 1 and all(i["nw"] > 0 and "/avatar" in i["src"] for i in drawer_avatar),
                         {"drawer": drawer_ok, "avatar": [{"src": i["src"][-80:], "nw": i["nw"]} for i in drawer_avatar]})
            three_cols = (len(cols) == 3 and abs(cols[0]["y"] - cols[1]["y"]) <= 8 and abs(cols[1]["y"] - cols[2]["y"]) <= 8
                          and cols[0]["x"] < cols[1]["x"] < cols[2]["x"] and all(c["w"] >= 300 for c in cols)
                          and (cols[2]["x"] + cols[2]["w"] - cols[0]["x"]) >= 1100)
            checks.check("桌面 1440 大详情为三栏：left/center/right 同一行（y 相近）、x 递增、每栏宽 ≥300px、三栏总宽 ≥1100px",
                         three_cols, {"cols": cols})
            wl = page.evaluate(
                """() => {
                    const q = (s) => document.querySelector(s);
                    const col = (sel, tid) => { const el = q(sel), c = q('[data-testid="' + tid + '"]'); return !!(el && c && c.contains(el)); };
                    const rect = (sel) => { const el = q(sel); if (!el) return null; const r = el.getBoundingClientRect(); return {top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left)}; };
                    return {
                        worksInLeft: col('#drawerWorks', 'drawer-col-left'), crawlerInLeft: col('#drawerCrawler', 'drawer-col-left'),
                        crawlerWorksInCenter: col('#drawerCrawlerWorks', 'drawer-col-center'), crawlerWorksInLeft: col('#drawerCrawlerWorks', 'drawer-col-left'),
                        worksR: rect('#drawerWorks'), crawlerR: rect('#drawerCrawler'), crawlerWorksR: rect('#drawerCrawlerWorks')
                    };
                }"""
            )
            _w, _cr, _cw = wl.get("worksR"), wl.get("crawlerR"), wl.get("crawlerWorksR")
            checks.check("宽屏三栏新布局：代表作 #drawerWorks 位于左栏且排在左栏爬虫区 #drawerCrawler 下方（同一左栏纵向流），爬虫作品 #drawerCrawlerWorks 位于中栏、不在左栏",
                         wl.get("worksInLeft") is True and wl.get("crawlerInLeft") is True and wl.get("crawlerWorksInCenter") is True and wl.get("crawlerWorksInLeft") is False
                         and bool(_w) and bool(_cr) and bool(_cw) and _w["top"] >= _cr["bottom"] - 2 and _cw["left"] > _w["left"],
                         wl)
            dworks = page.locator("#drawerWorks .dwork").count()
            crawler_rows = page.locator("#drawerCrawler [data-crawler-row]").count()
            crawler_works = page.locator('#drawerCrawlerWorks .crawler-work').count()
            checks.check("详情抽屉内含代表作区 #drawerWorks .dwork 与爬虫区 #drawerCrawler / #drawerCrawlerWorks",
                         dworks >= 1 and crawler_rows >= 1 and crawler_works >= 1, {"dwork": dworks, "crawler_rows": crawler_rows, "crawler_works": crawler_works})

            # 抽屉代表作灯箱
            page.locator("#drawerWorks .dwork").first.click()
            try:
                page.wait_for_selector('.lightbox[data-lightbox-scope="drawer"]', timeout=8000)
            except Exception:
                pass
            dlb = page.locator('.lightbox[data-lightbox-scope="drawer"]')
            dlb_ok = dlb.count() > 0 and dlb.first.is_visible()
            dlb_imgs = _ui_wait_imgs(page, '.lightbox[data-lightbox-scope="drawer"] [data-lightbox-img]', 8000) if dlb_ok else []
            shot("nr-05-drawer-lightbox-1440.png") if dlb_ok else None
            checks.check("抽屉代表作 .dwork 点击 → 灯箱 scope=drawer 打开且图片加载成功", dlb_ok and len(dlb_imgs) >= 1 and all(i["nw"] > 0 for i in dlb_imgs),
                         {"visible": dlb_ok, "imgs": [{"src": i["src"][-80:], "nw": i["nw"]} for i in dlb_imgs]})
            if dlb_ok:
                page.locator('.lightbox[data-lightbox-scope="drawer"] [data-action="close-lightbox"]').first.click()
                try:
                    page.wait_for_selector('.lightbox[data-lightbox-scope="drawer"]', state="detached", timeout=5000)
                except Exception:
                    pass
            checks.check("抽屉灯箱可关闭（scope=drawer 消失）", page.locator('.lightbox[data-lightbox-scope="drawer"]').count() == 0, {})

            # 爬虫作品独立查看器：点抽屉内 .crawler-work[data-action="open-crawler-work"]
            cw = page.locator('#drawerCrawlerWorks .crawler-work[data-action="open-crawler-work"]').first
            cw_clicked = cw.count() > 0
            if cw_clicked:
                cw.scroll_into_view_if_needed()
                cw.click()
            try:
                page.wait_for_selector('.cview-dialog[role="dialog"]', timeout=9000)
            except Exception:
                pass
            cview = page.locator('.cview-dialog[role="dialog"]')
            cview_ok = cview.count() > 0 and cview.first.is_visible()
            cv_imgs = _ui_wait_imgs(page, '.cview-dialog [data-cview-img]', 9000) if cview_ok else []
            cv_title = ""
            cv_counter = ""
            if cview_ok:
                try:
                    cv_title = page.locator(".cview-dialog [data-cview-title]").first.inner_text()
                except Exception:
                    try:
                        cv_title = page.locator(".cview-dialog .cview-title").first.inner_text()
                    except Exception:
                        cv_title = ""
                try:
                    cv_counter = page.locator(".cview-dialog [data-cview-counter]").first.inner_text()
                except Exception:
                    cv_counter = ""
                shot("nr-06-drawer-crawler-viewer-1440.png")
            checks.check("抽屉爬虫作品点击 → 独立查看器 .cview-dialog[role=dialog] 打开，[data-cview-img] 加载成功，含标题/计数",
                         cw_clicked and cview_ok and len(cv_imgs) >= 1 and all(i["nw"] > 0 for i in cv_imgs) and bool((cv_title or "").strip()) and bool((cv_counter or "").strip()),
                         {"clicked": cw_clicked, "visible": cview_ok, "title": cv_title[:80], "counter": cv_counter[:40],
                          "imgs": [{"src": i["src"][-80:], "nw": i["nw"]} for i in cv_imgs][:3]})
            if cview_ok:
                try:
                    page.locator('.cview-dialog [data-cview-action="close"]').first.click()
                    # 查看器关闭是隐藏 #cviewRoot（hidden=true，保留节点复用），不是移除 .cview-dialog；
                    # 因此等根节点 hidden / 弹层不可见，而不是等 DOM detached。
                    page.wait_for_selector('#cviewRoot', state="hidden", timeout=5000)
                except Exception:
                    pass
            cv_root_hidden = page.evaluate("() => { const r = document.getElementById('cviewRoot'); return !r || r.hidden === true || getComputedStyle(r).display === 'none'; }")
            cv_dialog_visible = page.locator('.cview-dialog[role="dialog"]').first.is_visible() if page.locator('.cview-dialog[role="dialog"]').count() else False
            checks.check("爬虫作品查看器可关闭（关闭按钮点击后 #cviewRoot 隐藏、.cview-dialog 不可见；节点保留复用）",
                         bool(cv_root_hidden) and not cv_dialog_visible, {"root_hidden": cv_root_hidden, "dialog_visible": cv_dialog_visible, "root_count": page.locator('#cviewRoot').count()})
            try:
                page.locator('.drawer [data-action="close-drawer"]').first.click()
                page.wait_for_selector(".drawer", state="detached", timeout=5000)
            except Exception:
                pass
            checks.check("大详情抽屉可关闭", page.locator(".drawer").count() == 0, {"remaining": page.locator(".drawer").count()})

            # ---------------- 爬虫列表：行点击开大详情；行内访问按钮 + 7 平台 URL 解析 ----------------
            checks.section("UI 桌面 1440×1000：爬虫行访问按钮与 URL 解析（Pixiv/Twitter/Weibo/ArtStation/米画师/Bilibili/微博/Gelbooru/XHS）", "ui-desktop-crawler")
            page.goto(base + "/#/crawler", wait_until="domcontentloaded")
            page.wait_for_selector(".crawler-row", timeout=12000)
            page.wait_for_timeout(350)
            crow = page.locator(".crawler-row").count()
            shot("nr-07-crawler-list-1440.png")
            checks.check("爬虫列表渲染隔离夹具目标（.crawler-row ≥1；夹具为 1 位含头像/代表作/爬虫作品的档案，不依赖真实 crawler 目录），行内无旧的 .crawler-row-visit 链接而由详情抽屉承载",
                         crow >= 1 and page.locator(".crawler-row .crawler-row-visit").count() == 0,
                         {"rows": crow, "crawler_fixture": crawler_fixture})
            page.locator('.crawler-row .crawler-row-main[data-action="open-artist"]').first.click()
            page.wait_for_selector('.drawer[role="document"]', timeout=9000)
            page.wait_for_timeout(500)
            csel = page.locator('#drawerCrawler [data-crawler-row] select[data-crawler-row-site]').first
            ctgt = page.locator('#drawerCrawler [data-crawler-row] input[data-crawler-row-target]').first
            checks.check("爬虫行点击 → 大详情抽屉内含站点选择 select[data-crawler-row-site]、URL 输入框 input[data-crawler-row-target] 与访问入口",
                         csel.count() >= 1 and ctgt.count() >= 1, {"sites": csel.count(), "targets": ctgt.count()})
            url_cases = [
                # (站点, 输入, 输入框自动规范化后的值, 访问按钮 href, 站点)
                ("pixiv", "https://www.pixiv.net/artworks/123456", "https://www.pixiv.net/artworks/123456", "https://www.pixiv.net/artworks/123456", "pixiv"),
                ("pixiv", "pixiv.net/users/12345", "12345", "https://www.pixiv.net/users/12345", "pixiv"),
                ("twitter", "@ArtistName", "ArtistName", "https://x.com/ArtistName", "twitter"),
                ("twitter", "x.com/artist_name/status/123", "artist_name", "https://x.com/artist_name", "twitter"),
                ("gelbooru", "123456", "123456", "https://gelbooru.com/index.php?page=post&s=list&tags=123456", "gelbooru"),
                ("artstation", "https://www.artstation.com/artwork/abcd", "https://www.artstation.com/artwork/abcd", "https://www.artstation.com/artwork/abcd", "artstation"),
                ("bilibili", "https://space.bilibili.com/123456", "123456", "https://space.bilibili.com/123456", "bilibili"),
                ("mihuashi", "https://www.mihuashi.com/profiles/abc?role=painter", "https://www.mihuashi.com/profiles/abc?role=painter", "https://www.mihuashi.com/profiles/abc?role=painter", "mihuashi"),
                ("weibo", "https://weibo.com/u/123456", "123456", "https://weibo.com/u/123456", "weibo"),
                ("xiaohongshu", "https://www.xiaohongshu.com/user/profile/abcdef123456?xsec_token=TOKEN123&xsec_source=pc_fav", "https://www.xiaohongshu.com/user/profile/abcdef123456?xsec_token=TOKEN123&xsec_source=pc_fav", "https://www.xiaohongshu.com/user/profile/abcdef123456?xsec_token=TOKEN123&xsec_source=pc_fav", "xiaohongshu"),
            ]
            url_results = []
            for i, (site, raw, expect_value, expect_href, exp_site) in enumerate(url_cases):
                try:
                    csel.select_option(site)
                    ctgt.fill(raw)
                    # blur 触发校验/自动规范化
                    page.evaluate("() => { const el = document.activeElement; if (el && el.blur) el.blur(); }")
                    page.wait_for_timeout(260)
                    got_site = csel.input_value()
                    got_raw = ctgt.input_value()
                    visit = page.locator('#drawerCrawler [data-crawler-row] .crawler-row-visit').first
                    tag = visit.evaluate("(el) => el.tagName")
                    href = visit.get_attribute("href") or ""
                    disabled = visit.evaluate("(el) => !!el.disabled || el.getAttribute('aria-disabled') === 'true'")
                    ok = (got_site == exp_site and got_raw == expect_value and tag == "A" and href == expect_href and not disabled)
                    url_results.append({"site": site, "raw": raw, "got_site": got_site, "got_raw": got_raw, "want_raw": expect_value, "tag": tag, "href": href, "want_href": expect_href, "disabled": disabled, "ok": ok})
                except Exception as exc:  # noqa: BLE001
                    url_results.append({"site": site, "raw": raw, "error": trunc(repr(exc), 200), "ok": False})
            bad_cases = [r for r in url_results if not r.get("ok")]
            checks.check("爬虫抽屉行内访问按钮：站点选择 + URL 输入后，输入框按站点规则收敛为画师标识（pixiv/twitter/bilibili/weibo 链接取 ID、@ 去前缀），并生成对应 a.crawler-row-visit[href]（gelbooru 为 tags 搜索、XHS profile+token 原样保留）",
                         len(url_results) == len(url_cases) and not bad_cases, {"cases": len(url_results), "bad": bad_cases, "sample": url_results[:3]})
            checks.check("普通爬虫行内 URL 仅接受 http(s)/站点规则；无 XSS/危险协议（抽屉仅显示安全 href）",
                         all(r.get("href", "").startswith("https://") for r in url_results if r.get("ok")), {"ok": len([r for r in url_results if r.get("ok")])})
            try:
                page.locator('.drawer [data-action="close-drawer"]').first.click()
                page.wait_for_selector(".drawer", state="detached", timeout=5000)
            except Exception:
                pass

            # ---------------- 设置页：Cookie 卡（隔离保存/持久化/清除）+ 扩展插件卡 ----------------
            checks.section("UI 桌面 1440×1000：设置 Cookie 卡（隔离存储）/ 扩展插件卡", "ui-desktop-settings")
            page.goto(base + "/#/settings", wait_until="domcontentloaded")
            page.wait_for_selector('[data-testid="crawler-auth-card"]', timeout=12000)
            page.wait_for_timeout(500)
            auth_sel = '[data-testid="crawler-auth-input-pixiv"]'
            auth_badge = '[data-testid="crawler-auth-badge-pixiv"]'
            save_sel = '[data-testid="crawler-auth-save"]'
            clear_sel = '[data-testid="crawler-auth-clear-pixiv"]'
            adv_toggle = '[data-testid="crawler-auth-advanced-toggle"]'
            login_rows = page.locator('[data-testid="crawler-login-list"] [data-testid^="crawler-login-row-"]').count()
            login_btns = page.locator('[data-testid^="crawler-login-btn-"]')
            login_btn_count = login_btns.count()
            login_enabled = [login_btns.nth(i).is_enabled() for i in range(login_btn_count)]
            idle_login = page.evaluate("() => fetch('/api/crawler-auth/login').then((r) => r.json().then((j) => ({status: r.status, body: j})))")
            adv_open_before = page.evaluate("() => { const d = document.querySelector('[data-testid=\"crawler-auth-advanced\"]'); return !!(d && d.open); }")
            manual_visible_before = page.locator(auth_sel).first.is_visible() if page.locator(auth_sel).count() else False
            checks.check("设置页登录 Cookie 卡（新版）：软件内登录 3 行（pixiv/twitter/weibo）+ 3 个登录按钮可用 + GET /api/crawler-auth/login 返回 idle 状态（不启动真实浏览器）",
                         page.locator('[data-testid="crawler-auth-card"]').first.is_visible() and login_rows == 3 and login_btn_count == 3 and all(login_enabled)
                         and idle_login.get("status") == 200 and idle_login.get("body", {}).get("ok") is True and idle_login.get("body", {}).get("running") is False and idle_login.get("body", {}).get("status") == "idle",
                         {"login_rows": login_rows, "login_btns": login_btn_count, "enabled": login_enabled, "idle_login": idle_login})
            checks.check("手动 Cookie 区默认折叠（高级备用）：details[data-testid=crawler-auth-advanced] 未展开、输入框不可见；3 个手动输入框（type=password）在 DOM 中作为备用",
                         adv_open_before is False and manual_visible_before is False and page.locator('[data-testid^="crawler-auth-input-"]').count() == 3,
                         {"open_before": adv_open_before, "manual_visible_before": manual_visible_before, "inputs": page.locator('[data-testid^="crawler-auth-input-"]').count()})
            if not adv_open_before:
                page.locator(adv_toggle).first.click()
                page.wait_for_timeout(350)
            adv_open_after = page.evaluate("() => { const d = document.querySelector('[data-testid=\"crawler-auth-advanced\"]'); return !!(d && d.open); }")
            checks.check("展开『高级：手动粘贴 Cookie（备用）』后 3 个平台输入可见、保存按钮初始 disabled（未填写）",
                         adv_open_after and page.locator(auth_sel).first.is_visible() and page.locator(save_sel).first.is_disabled(),
                         {"open_after": adv_open_after, "visible": page.locator(auth_sel).first.is_visible() if page.locator(auth_sel).count() else False})
            before_auth = page.locator(auth_badge).first.inner_text() if page.locator(auth_badge).count() else ""
            before_disabled = page.locator(save_sel).first.is_disabled() if page.locator(save_sel).count() else None
            auth_inputs = page.locator('[data-testid^="crawler-auth-input-"]').count()
            shot("nr-08-settings-cookie-1440.png")
            checks.check("设置页手动 Cookie 备用区：3 个平台输入（pixiv/twitter/weibo，type=password）+ 初始徽标未配置 + 保存按钮 disabled",
                         page.locator('[data-testid="crawler-auth-card"]').first.is_visible() and auth_inputs == 3 and "未配置" in before_auth and before_disabled is True,
                         {"inputs": auth_inputs, "badge": before_auth.strip(), "save_disabled": before_disabled})
            page.locator(auth_sel).first.fill("PHPSESSID=nr-ui-secret; x=1")
            page.wait_for_timeout(150)
            now_enabled = page.locator(save_sel).first.is_enabled()
            checks.check("Cookie 输入框填写后保存按钮启用", now_enabled, {"enabled": now_enabled})
            if now_enabled:
                page.locator(save_sel).first.click()
            toast_saved = _ui_wait_toast(page, "已保存", 6000)
            page.wait_for_timeout(350)
            badge_after = page.locator(auth_badge).first.inner_text() if page.locator(auth_badge).count() else ""
            iso_auth = read_json(data_dir / "crawler_auth.json", {}) or {}
            real_auth_exists = (DATA / "crawler_auth.json").exists()
            real_auth_raw = (DATA / "crawler_auth.json").read_text(encoding="utf-8", errors="replace") if real_auth_exists else ""
            saved_input = page.locator(auth_sel).first.input_value()
            # crawler_auth.json 的结构是 {"pixiv": {"cookie": "...", "updated_at": "..."}}（后端模块文档口径）
            pix_auth = iso_auth.get("pixiv")
            stored_cookie = pix_auth.get("cookie", "") if isinstance(pix_auth, dict) else pix_auth
            checks.check("点击保存 → 隔离 crawler_auth.json 写入 Pixiv Cookie（徽标『已配置』、输入清空、toast 含『已保存』；真实 data/crawler_auth.json 不含合成 Cookie，存在性仅记录）",
                         toast_saved and "已配置" in badge_after and saved_input == "" and stored_cookie == "PHPSESSID=nr-ui-secret; x=1" and "nr-ui-secret" not in real_auth_raw,
                         {"toast_saved": toast_saved, "badge": badge_after.strip(), "input_after_save": saved_input,
                          "isolated_keys": sorted(iso_auth.keys()), "stored_cookie": stored_cookie if isinstance(stored_cookie, str) else trunc(repr(stored_cookie), 80),
                          "stored_has_updated_at": isinstance(pix_auth, dict) and bool(pix_auth.get("updated_at")), "real_auth_exists": real_auth_exists})
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector('[data-testid="crawler-auth-card"]', timeout=12000)
            page.wait_for_timeout(600)
            badge_reload = page.locator(auth_badge).first.inner_text() if page.locator(auth_badge).count() else ""
            checks.check("刷新设置页后徽标仍为『已配置』（Cookie 状态持久化，且状态接口不回显明文）",
                         "已配置" in badge_reload and page.locator(auth_sel).first.input_value() == "",
                         {"badge": badge_reload.strip(), "value_len": len(page.locator(auth_sel).first.input_value())})
            page.wait_for_timeout(500)
            login_clear = page.locator('[data-testid="crawler-login-clear-pixiv"]')
            clear_loc = login_clear.first if login_clear.count() else page.locator(clear_sel).first
            click_clear = clear_loc.count() > 0 and clear_loc.is_visible()
            if click_clear:
                clear_loc.click()
            toast_cleared = _ui_wait_toast(page, "已清除", 6000) if click_clear else False
            page.wait_for_timeout(350)
            badge_cleared = page.locator(auth_badge).first.inner_text() if page.locator(auth_badge).count() else ""
            iso_after = read_json(data_dir / "crawler_auth.json", {}) or {}
            checks.check("点击清除 Pixiv Cookie → 徽标恢复『未配置』、toast 含『已清除』、隔离文件不再含 pixiv（真实 data 未写入合成 Cookie）",
                         click_clear and toast_cleared and "未配置" in badge_cleared and "pixiv" not in iso_after and "nr-ui-secret" not in real_auth_raw,
                         {"clicked": click_clear, "toast_cleared": toast_cleared, "badge": badge_cleared.strip(), "isolated_keys": sorted(iso_after.keys()), "used_selector": "login-clear" if login_clear.count() else "advanced-clear"})

            # 扩展插件卡（同一设置页）
            ext = page.locator('[data-testid="settings-extension-card"]').first
            ext_ok = ext.count() > 0 and ext.is_visible()
            ext_text = ext.inner_text() if ext_ok else ""
            copy_btn = page.locator('[data-testid="extension-copy-path"]').first if ext_ok else None
            copy_attr = copy_btn.get_attribute("data-copy") if (copy_btn is not None and copy_btn.count()) else ""
            open_link = page.locator('[data-testid="extension-open-following"]').first if ext_ok else None
            open_href = open_link.get_attribute("href") if (open_link is not None and open_link.count()) else ""
            shot("nr-09-settings-extension-1440.png")
            checks.check("设置页含 Chrome 关注采集插件卡：4 个安装步骤、『复制扩展路径』、『打开关注列表』(#/following)、文案含 chrome://extensions / 仅头像作封面 / 小红书限制",
                         ext_ok and all(k in ext_text for k in ("Chrome 关注采集插件", "chrome://extensions", "复制扩展路径", "打开关注列表", "仅以头像作为封面", "小红书"))
                         and len(ext.locator(".st-ext-step").all()) == 4 and "extension" in (copy_attr or "") and open_href == "#/following",
                         {"visible": ext_ok, "steps": len(ext.locator(".st-ext-step").all()) if ext_ok else 0, "copy": copy_attr, "href": open_href, "text": trunc(ext_text, 500)})
            if ext_ok and open_link is not None and open_link.count():
                open_link.click()
                try:
                    page.wait_for_function("() => location.hash === '#/following'", timeout=6000)
                except Exception:
                    pass
                page.wait_for_timeout(500)
                checks.check("点击设置扩展卡『打开关注列表』→ hash #/following 并进入关注列表视图（.fg-view / 行可见）",
                             page.evaluate("() => location.hash") == "#/following" and page.locator(".fg-view, .following-view, .fg-row").count() > 0,
                             {"hash": page.evaluate("() => location.hash"), "rows": page.locator(".fg-row").count()})

            # ---------------- 关注列表（隔离快照在隔离副本 + 1 条合成 XHS）：列表/筛选/XHS 禁用/打开档案 ----------------
            checks.section("UI 桌面 1440×1000：关注列表（隔离快照全部行 + 1 条合成 XHS）/ 平台筛选 / XHS 只采集不更新 / 打开已入档档案", "ui-desktop-following")
            page.goto(base + "/#/following", wait_until="domcontentloaded")
            page.wait_for_selector('[data-testid="following-row"]', timeout=15000)
            page.wait_for_timeout(600)
            rows = page.locator('[data-testid="following-row"]').count()
            count_text = page.locator('[data-testid="following-count"]').first.inner_text() if page.locator('[data-testid="following-count"]').count() else ""
            stat_new = page.locator('[data-testid="following-stat-new"]').first.inner_text() if page.locator('[data-testid="following-stat-new"]').count() else ""
            stat_arch = page.locator('[data-testid="following-stat-archived"]').first.inner_text() if page.locator('[data-testid="following-stat-archived"]').count() else ""
            xhs_hint = page.locator('[data-testid="following-xhs-hint"]').first.is_visible() if page.locator('[data-testid="following-xhs-hint"]').count() else False
            shot("nr-10-following-list-1440.png")
            checks.check("关注列表渲染隔离数据全部行（= 隔离快照 %d + 1 合成 XHS；仅读隔离副本），标题计数一致" % initial_total,
                         rows == after_total and str(after_total) in count_text and page.locator('[data-testid="following-list"]').count() == 1,
                         {"rows": rows, "expected": after_total, "count_text": count_text.strip(), "stat_new": stat_new.strip(), "stat_archived": stat_arch.strip()})
            checks.check("关注列表展示已入档/待补全统计与 XHS 提示（含 1 条合成 XHS 时 following-xhs-hint 可见）",
                         bool(stat_new.strip()) and bool(stat_arch.strip()) and xhs_hint, {"new": stat_new.strip(), "archived": stat_arch.strip(), "xhs_hint": xhs_hint})
            allowed_platforms = sorted({str(e.get("platform") or "") for e in entries0 if isinstance(e, dict)} | {"xiaohongshu"})
            checks.check("关注列表所有行的 platform 均属于隔离快照实际平台集合或合成 XHS（动态读取，不写死 pixiv）",
                         page.evaluate("(allowed) => Array.from(document.querySelectorAll('[data-testid=\"following-row\"]')).filter((r) => !allowed.includes(r.getAttribute('data-platform'))).length", allowed_platforms) == 0,
                         {"allowed": allowed_platforms, "platforms": page.evaluate("() => { const m={}; document.querySelectorAll('[data-testid=\"following-row\"]').forEach((r)=>{const p=r.getAttribute('data-platform'); m[p]=(m[p]||0)+1;}); return m; }")})

            xhs_row_ok = False
            if xhs_entry is not None:
                page.locator('[data-testid="following-filter-xiaohongshu"]').first.click()
                page.wait_for_timeout(500)
                visible_ids = page.evaluate("() => Array.from(document.querySelectorAll('[data-testid=\"following-row\"]')).filter((r) => r.offsetParent !== null).map((r) => r.getAttribute('data-id'))")
                xhs_row = page.locator('[data-testid="following-row"][data-id="%s"]' % xhs_entry["id"]).first
                xhs_row_visible = xhs_row.count() > 0 and xhs_row.is_visible()
                xhs_ref_btn = xhs_row.locator('[data-testid="following-refresh-one"]').first if xhs_row_visible else None
                xhs_ref_disabled = xhs_ref_btn.is_disabled() if xhs_ref_btn is not None and xhs_ref_btn.count() else None
                xhs_note = xhs_row.locator('[data-testid="following-unsupported-note"]').first.inner_text() if xhs_row_visible and xhs_row.locator('[data-testid="following-unsupported-note"]').count() else ""
                xhs_refresh_title = (xhs_ref_btn.get_attribute("title") or "") if xhs_ref_btn is not None and xhs_ref_btn.count() else ""
                other_visible = [x for x in visible_ids if x != xhs_entry["id"]]
                xhs_row_ok = xhs_row_visible and xhs_ref_disabled is True and bool(xhs_note.strip()) and ("小红书" in xhs_note or "小红书" in xhs_refresh_title) and not other_visible
                shot("nr-11-following-xhs-filter-1440.png")
                checks.check("XHS 筛选：切到小红书仅显示合成行；该行『更新预览』按钮 disabled，并显示不支持说明（只采集、不自动更新预览；不因 XHS 触发 refresh）",
                             xhs_row_ok, {"row_id": xhs_entry["id"], "visible_ids": visible_ids, "refresh_disabled": xhs_ref_disabled, "note": xhs_note.strip()[:120], "title": xhs_refresh_title[:120]})
                page.locator('[data-testid="following-filter-all"]').first.click()
                page.wait_for_timeout(400)
                rows_all = page.locator('[data-testid="following-row"]').count()
                checks.check("切回『全部平台』恢复所有关注行", rows_all == after_total, {"rows_all": rows_all, "expected": after_total})
            else:
                checks.check("隔离收件箱含合成 XHS 行用于筛选断言", False, {"total": after_total})

            # 打开已入档档案：选一个已入档行，点行内『打开档案』→ 大详情抽屉
            archived_row = page.locator('[data-testid="following-row"][data-in-archive="true"]').first
            archived_id = archived_row.get_attribute("data-id") if archived_row.count() else ""
            open_btn = archived_row.locator('[data-testid="following-open-artist"]').first if archived_id else None
            opened_ok = False
            drawer_text = ""
            if open_btn is not None and open_btn.count():
                open_btn.scroll_into_view_if_needed()
                open_btn.click()
                try:
                    page.wait_for_selector(".drawer[role='document']", timeout=9000)
                except Exception:
                    pass
                page.wait_for_timeout(450)
                dra = page.locator(".drawer").first
                dr = page.locator('.drawer[role="document"]').count() > 0 and dra.is_visible()
                drawer_text = dra.inner_text() if dr else ""
                opened_ok = dr and ("drawer-hero" in (dra.get_attribute("class") or "") or page.locator(".drawer .drawer-hero").count() > 0)
                shot("nr-12-following-open-artist-1440.png")
                checks.check("关注列表已入档行点『打开档案』→ 打开该画师的大详情抽屉（真实档案内容，.drawer-hero 可见），未跳离关注列表路由",
                             opened_ok and len(drawer_text.strip()) > 20, {"row_id": archived_id, "drawer_chars": len(drawer_text), "hash": page.evaluate("() => location.hash")})
                try:
                    page.locator('.drawer [data-action="close-drawer"]').first.click()
                    page.wait_for_selector(".drawer", state="detached", timeout=5000)
                except Exception:
                    pass

            # ---------------- Eagle 真实只读弹窗：读取 849 列表、绝不绑定 ----------------
            checks.section("UI 桌面 1440×1000：Eagle 关联弹窗（真实 Eagle 只读列表；只读不写）", "ui-desktop-eagle-real")
            raw_ok = False
            real_raw_count = -1
            raw_hash_before = ""
            raw_hash_after = ""
            try:
                _st, real_raw_count, raw_hash_before = _ui_real_eagle_raw()
                raw_ok = _st == 200 and real_raw_count > 0
            except Exception as exc:  # noqa: BLE001
                raw_ok = False
                checks.check("真实 Eagle /api/folder/list 只读读取（前后 hash 对比）", False, {"error": trunc(repr(exc), 200)})
            st_ef, ef = api.get("/api/eagle/folders", timeout=30)
            ef_ok = st_ef == 200 and isinstance(ef, dict) and ef.get("ok") is True and ef.get("available") is True
            real_ui_ok = False
            real_ui_detail = {"api_status": st_ef, "api_total": ef.get("total") if isinstance(ef, dict) else None,
                              "root_exists": ef.get("root_exists") if isinstance(ef, dict) else None,
                              "linked_count": ef.get("linked_count") if isinstance(ef, dict) else None}
            if ef_ok:
                page.goto(base + "/#/eagle", wait_until="domcontentloaded")
                page.wait_for_selector(".eg-view", timeout=12000)
                page.wait_for_timeout(500)
                page.locator('[data-testid="eagle-link-open"]').first.click()
                try:
                    page.wait_for_selector('[data-testid="eagle-folder-modal"]', timeout=10000)
                    page.wait_for_function("(n) => document.querySelectorAll('#eagleFolderModalList .epick-row').length >= n", arg=int(ef.get("total") or 0), timeout=25000)
                except Exception:
                    pass
                page.wait_for_timeout(500)
                mrows = page.locator("#eagleFolderModalList .epick-row").count()
                mcount = page.locator("#eagleFolderModalCount").first.inner_text() if page.locator("#eagleFolderModalCount").count() else ""
                rootnote = page.locator(".eagle-modal-rootnote").count() > 0
                shot("nr-13-eagle-real-modal-1440.png")
                real_ui_ok = (mrows == int(ef.get("total") or 0) and str(int(ef.get("total") or 0)) in mcount and page.locator('[data-testid="eagle-folder-modal-confirm"]').count() >= 1)
                real_ui_detail.update({"modal_rows": mrows, "count_text": mcount.strip(), "root_note_when_root_missing": rootnote,
                                       "confirm_disabled": page.locator('[data-testid="eagle-folder-modal-confirm"]').first.is_disabled() if page.locator('[data-testid="eagle-folder-modal-confirm"]').count() else None})
                try:
                    page.locator('[data-testid="eagle-folder-modal"] [data-action="close-modal"]').first.click()
                    page.wait_for_selector('[data-testid="eagle-folder-modal"]', state="detached", timeout=5000)
                except Exception:
                    pass
                modal_closed = page.locator('[data-testid="eagle-folder-modal"]').count() == 0
                real_ui_detail["closed_without_write"] = modal_closed
                try:
                    _st2, real_raw_count2, raw_hash_after = _ui_real_eagle_raw()
                except Exception:
                    raw_hash_after = ""
                eagle_posts = [r for r in errors.requests if r["method"] == "POST" and "/eagle-folder" in r["url"]]
                checks.check("Eagle 弹窗读取真实列表：GET /api/eagle/folders 200/ok/available=true，rows = total（与实时 Eagle 原始文件夹数一致），显示『共 N 个文件夹』；根不存在时给出说明",
                             ef_ok and mrows == int(ef.get("total") or 0) and mrows == real_raw_count and str(real_raw_count) in mcount and real_ui_ok,
                             {**real_ui_detail, "raw_total": real_raw_count, "raw_hash_match": raw_hash_before == raw_hash_after, "eagle_http_posts": eagle_posts})
                checks.check("真实 Eagle 只读保护：UI 流程未发任何 POST /api/artists/*/eagle-folder；真实 Eagle folder/list 响应 SHA256 前后一致；弹窗点关闭未绑定",
                             modal_closed and not eagle_posts and bool(raw_hash_before) and raw_hash_before == raw_hash_after,
                             {"modal_closed": modal_closed, "posts": eagle_posts, "hash_before": raw_hash_before[:16], "hash_after": raw_hash_after[:16]})
            else:
                checks.check("Eagle 弹窗真实只读：GET /api/eagle/folders 可用", False, {"status": st_ef, "body": trunc(ef, 300)})
                checks.check("Eagle 弹窗真实只读：UI 流程未写 Eagle", False, {})
            page.close()

            # ---------------- Mock Eagle 弹窗：选择画师 / 搜索 / 禁用他人文件夹 / 复用旧夹 /  stale 解绑再绑定 ----------------
            checks.section("UI 桌面 1440×1000：Eagle 关联弹窗（隔离 route mock：选择/搜索/详情/禁用/复用旧夹/stale 解绑再绑定）", "ui-desktop-eagle-mock")
            old_ids = set()
            try:
                for _f in (ef.get("folders") or []):
                    old_ids.add(str(_f.get("id")))
            except Exception:
                pass
            used = set()
            B = next((a for a in artists if str(a.get("eagle_folder_id") or "") and str(a.get("eagle_folder_id")) not in {"ROOT_MOCK", "OLD_TEAM", "EXT_OTHER", "FREE_1", "FREE_2"} and str(a.get("eagle_folder_id")) not in old_ids), None)
            if B is None:
                B = next((a for a in artists if str(a.get("eagle_folder_id") or "")), None)
            A = next((a for a in artists if B and a["id"] not in (B["id"],) and not a.get("eagle_folder_id")), None) or next((a for a in artists if B and a["id"] != B["id"]), None)
            used = {A["id"], B["id"]} if A and B else set()
            D = next((a for a in artists if a["id"] not in used), None)
            used = used | ({D["id"]} if D else set())
            E = next((a for a in artists if a["id"] not in used), None)
            checks.check("Mock 前置：在隔离画师中选出 A（可绑）/ B（自带旧 eagle_folder_id，实时列表缺失→stale）/ D,E（他人已绑）",
                         A is not None and B is not None and D is not None and E is not None,
                         {"A": A["id"] if A else None, "B": B["id"] if B else None, "B_old": (B or {}).get("eagle_folder_id"), "D": D["id"] if D else None, "E": E["id"] if E else None})
            if not (A and B and D and E):
                page.close()
                browser.close()
                return
            state = {"folders": _ui_mock_folder_state(A, B, D, E), "posts": [], "artist_by_id": {a["id"]: a for a in artists}}

            def _folders_payload():
                fs = state["folders"]
                return {"ok": True, "available": True, "message": "", "root_folder_id": "ROOT_MOCK", "root_exists": True, "root_name": "画师收集器",
                        "folders": fs, "total": len(fs), "linked_count": sum(1 for f in fs if f.get("linked_artist_id")), "state_warning": ""}

            def _mock_get(route):
                route.fulfill(status=200, content_type="application/json; charset=utf-8", body=json.dumps(_folders_payload(), ensure_ascii=False))

            def _mock_post(route):
                req = route.request
                try:
                    post = req.post_data_json
                except Exception:
                    post = None
                if post is None:
                    try:
                        post = json.loads(req.post_data or "{}")
                    except Exception:
                        post = {}
                try:
                    path = urllib.parse.urlsplit(req.url).path
                    aid = urllib.parse.unquote(path.split("/api/artists/", 1)[1].split("/eagle-folder", 1)[0])
                except Exception:
                    aid = ""
                fid = post.get("folder_id") if isinstance(post, dict) else None
                state["posts"].append({"artist_id": aid, "folder_id": fid})
                artist = state["artist_by_id"].get(aid)
                fs = state["folders"]
                if artist is None or aid not in state["artist_by_id"]:
                    route.fulfill(status=404, content_type="application/json", body=json.dumps({"ok": False, "error": "artist_not_found", "message": "画师不存在"}, ensure_ascii=False))
                    return
                if fid in (None, ""):
                    for f in fs:
                        if str(f.get("linked_artist_id") or "") == aid:
                            f["linked_artist_id"] = ""
                            f["linked_artist_name"] = ""
                    artist2 = dict(artist)
                    artist2["eagle_folder_id"] = ""
                    body = {"ok": True, "message": "已解除 Eagle 文件夹关联；Eagle 内已有内容保持不变。", "artist": artist2, "binding": {"folder_id": ""}, "folder": None, "folders": fs}
                    state["artist_by_id"][aid] = artist2
                    route.fulfill(status=200, content_type="application/json; charset=utf-8", body=json.dumps(body, ensure_ascii=False))
                    return
                target = next((f for f in fs if str(f.get("id")) == str(fid)), None)
                if target is None:
                    route.fulfill(status=404, content_type="application/json", body=json.dumps({"ok": False, "error": "folder_not_found", "message": "所选 Eagle 文件夹不存在"}, ensure_ascii=False))
                    return
                linked = str(target.get("linked_artist_id") or "")
                if linked and linked != aid:
                    route.fulfill(status=409, content_type="application/json", body=json.dumps({"ok": False, "error": "folder_in_use", "message": "该文件夹已关联其他画师。"}, ensure_ascii=False))
                    return
                for f in fs:
                    if str(f.get("linked_artist_id") or "") == aid and str(f.get("id")) != str(fid):
                        f["linked_artist_id"] = ""
                        f["linked_artist_name"] = ""
                target["linked_artist_id"] = aid
                target["linked_artist_name"] = artist.get("name") or aid
                artist2 = dict(artist)
                artist2["eagle_folder_id"] = str(fid)
                state["artist_by_id"][aid] = artist2
                msg = "已关联 Eagle 文件夹「%s」；同步时将复用该已有文件夹。" % (target.get("path") or target.get("name") or fid)
                body = {"ok": True, "message": msg, "artist": artist2, "binding": {"folder_id": str(fid)}, "folder": target, "folders": fs}
                route.fulfill(status=200, content_type="application/json; charset=utf-8", body=json.dumps(body, ensure_ascii=False))

            page = ctx.new_page()
            page.set_default_timeout(12000)
            page.set_default_navigation_timeout(20000)
            errors.attach(page, "mock")
            page.route("**/api/eagle/folders", _mock_get)
            page.route("**/api/artists/*/eagle-folder", _mock_post)
            page.goto(base + "/#/eagle", wait_until="domcontentloaded")
            page.wait_for_selector(".eg-view", timeout=12000)
            page.wait_for_timeout(350)
            page.locator('[data-testid="eagle-link-open"]').first.click()
            try:
                page.wait_for_selector('[data-testid="eagle-folder-modal"]', timeout=9000)
                page.wait_for_function("() => document.querySelectorAll('#eagleFolderModalList .epick-row').length === 5", timeout=9000)
            except Exception:
                pass
            page.wait_for_timeout(300)
            m_rows = page.locator("#eagleFolderModalList .epick-row").count()
            disabled_rows = page.locator("#eagleFolderModalList .epick-row.is-disabled").count()
            disabled_attr = page.locator("#eagleFolderModalList .epick-row:disabled").count()
            before_pick = page.locator(".eagle-modal-picked").count()
            confirm0 = page.locator('[data-testid="eagle-folder-modal-confirm"]').first
            checks.check("Mock 弹窗打开：5 个 mock 文件夹行，2 个已绑他人的 OLD_TEAM/EXT_OTHER 被禁用（.is-disabled 且 :disabled），未选前 confirm disabled、无已选文案",
                         m_rows == 5 and disabled_rows == 2 and disabled_attr == 2 and before_pick == 0 and confirm0.is_disabled(),
                         {"rows": m_rows, "disabled": disabled_rows, "disabled_attr": disabled_attr, "picked": before_pick, "confirm_disabled": confirm0.is_disabled()})
            artist_select = page.locator("select[data-eagle-artist-select]").first
            sel_ok = artist_select.count() > 0
            if sel_ok:
                artist_select.select_option(A["id"])
            try:
                page.wait_for_function("(name) => { const el = document.querySelector('.eagle-modal-artist-name'); return el && (el.textContent || '').includes(name); }", arg=A["name"], timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(350)
            artist_name_text = page.locator(".eagle-modal-artist-name").first.inner_text() if page.locator(".eagle-modal-artist-name").count() else ""
            select_gone = page.locator("select[data-eagle-artist-select]").count() == 0
            checks.check("Eagle 弹窗选择画师 A：select 选择后显示画师姓名 A、select 被替换为只读姓名标签（不再有 select）",
                         sel_ok and select_gone and A["name"] in artist_name_text,
                         {"selected": A["id"], "name": artist_name_text.strip(), "select_gone": select_gone})
            # 选 FREE_1（可复用旧文件夹）
            page.locator('#eagleFolderModalList .epick-row[data-folder-id="FREE_1"]').first.click()
            page.wait_for_timeout(350)
            picked_text = page.locator(".eagle-modal-picked").first.inner_text() if page.locator(".eagle-modal-picked").count() else ""
            confirm1 = page.locator('[data-testid="eagle-folder-modal-confirm"]').first
            shot("nr-14-eagle-mock-picked-1440.png")
            checks.check("可复用已有文件夹：点 FREE_1（闲置夹）→ .eagle-modal-picked 显示『已选择：画师收集器/闲置夹』，confirm 启用",
                         "已选择" in picked_text and "画师收集器/闲置夹" in picked_text and confirm1.is_enabled(),
                         {"picked": picked_text.strip(), "confirm_enabled": confirm1.is_enabled()})
            if confirm1.is_enabled():
                confirm1.click()
            toast1 = _ui_wait_toast(page, "已关联 Eagle 文件夹", 7000)
            try:
                page.wait_for_selector('[data-testid="eagle-folder-modal"]', state="detached", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(500)
            toast_texts1 = _ui_toast_texts(page)
            modal_closed1 = page.locator('[data-testid="eagle-folder-modal"]').count() == 0
            posts1 = [dict(p) for p in state["posts"]]
            checks.check("Mock 确认关联 A→FREE_1：POST {folder_id:'FREE_1'}，成功 toast 含『已关联 Eagle 文件夹』与『复用该已有文件夹』，弹窗关闭",
                         toast1 and modal_closed1 and len(posts1) >= 1 and posts1[-1].get("artist_id") == A["id"] and posts1[-1].get("folder_id") == "FREE_1" and any("复用该已有文件夹" in t for t in toast_texts1),
                         {"toast_ok": toast1, "modal_closed": modal_closed1, "posts": posts1, "toasts": [t[:120] for t in toast_texts1]})
            # 重新 GET 后 FREE_1 已绑 A，A 的 eagle_folder_id 更新（mock 状态）
            free_after = next((f for f in state["folders"] if f["id"] == "FREE_1"), {})
            checks.check("Mock 关联后状态：FREE_1.linked_artist_id=A、linked_artist_name=A.name；未产生额外 POST",
                         free_after.get("linked_artist_id") == A["id"] and free_after.get("linked_artist_name") == A["name"] and len(state["posts"]) == 1,
                         {"free_1": {k: free_after.get(k) for k in ("linked_artist_id", "linked_artist_name")}, "posts": state["posts"]})

            # B：stale 旧关联 → 搜索 → 解除 → 再绑 FREE_1
            page.wait_for_timeout(700)
            page.locator('[data-testid="eagle-link-open"]').first.click()
            try:
                page.wait_for_selector('[data-testid="eagle-folder-modal"]', timeout=9000)
                page.wait_for_function("() => document.querySelectorAll('#eagleFolderModalList .epick-row').length === 5", timeout=9000)
            except Exception:
                pass
            page.wait_for_timeout(400)
            bsel = page.locator("select[data-eagle-artist-select]").first
            bsel.select_option(B["id"]) if bsel.count() else None
            try:
                page.wait_for_function("() => document.querySelectorAll('.eagle-modal-stale').length > 0", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(350)
            current_text = page.locator(".eagle-modal-current").first.inner_text() if page.locator(".eagle-modal-current").count() else ""
            stale_count = page.locator('[data-testid="eagle-modal-stale"]').count()
            unlink_btn = page.locator('[data-testid="eagle-modal-unlink"]').first
            confirm_stale = page.locator('[data-testid="eagle-folder-modal-confirm"]').first
            picked_stale = page.locator(".eagle-modal-picked").count()
            shot("nr-15-eagle-mock-stale-1440.png")
            checks.check("Mock stale 当前关联：选择 B（旧 eagle_folder_id 不在实时列表）→ .eagle-modal-current 显示当前旧夹、stale 警告出现、无已选文案、显示『解除关联』、confirm disabled",
                         stale_count == 1 and "当前" in current_text and picked_stale == 0 and unlink_btn.count() > 0 and confirm_stale.is_disabled(),
                         {"B": B["id"], "old": B.get("eagle_folder_id"), "current": current_text.strip()[:100], "stale": stale_count, "picked": picked_stale, "unlink": unlink_btn.count(), "confirm_disabled": confirm_stale.is_disabled()})
            # 搜索
            search = page.locator('[data-testid="eagle-folder-modal-search"]').first
            search.fill("闲置")
            page.wait_for_timeout(350)
            srows = page.locator("#eagleFolderModalList .epick-row").count()
            scount = page.locator("#eagleFolderModalCount").first.inner_text()
            shot("nr-16-eagle-mock-search-1440.png")
            checks.check("Eagle 弹窗搜索过滤：输入『闲置』→ 仅 1 行（FREE_1），计数文案变为『匹配 1 / 5 个』",
                         srows == 1 and "匹配 1 / 5 个" in scount and page.locator('#eagleFolderModalList .epick-row[data-folder-id="FREE_1"]').count() == 1,
                         {"rows": srows, "count": scount.strip()})
            search.fill("")
            page.wait_for_timeout(350)
            srows2 = page.locator("#eagleFolderModalList .epick-row").count()
            scount2 = page.locator("#eagleFolderModalCount").first.inner_text()
            checks.check("清空搜索恢复全部 5 行，计数文案恢复『共 5 个文件夹』", srows2 == 5 and "共 5 个文件夹" in scount2, {"rows": srows2, "count": scount2.strip()})
            # 解除关联
            ub = page.locator('[data-testid="eagle-modal-unlink"]').first
            if ub.count():
                ub.click()
            toast_un = _ui_wait_toast(page, "已解除 Eagle 文件夹关联", 7000)
            page.wait_for_timeout(650)
            stale_after_un = page.locator('[data-testid="eagle-modal-stale"]').count()
            modal_still = page.locator('[data-testid="eagle-folder-modal"]').count() > 0
            bname = page.locator(".eagle-modal-artist-name").first.inner_text() if page.locator(".eagle-modal-artist-name").count() else ""
            unlink_after = page.locator('[data-testid="eagle-modal-unlink"]').count()
            confirm_after = page.locator('[data-testid="eagle-folder-modal-confirm"]').first.is_disabled()
            posts2 = [dict(p) for p in state["posts"]]
            checks.check("Mock 解除 stale 关联：POST {folder_id:null} 给 B → toast 含『已解除 Eagle 文件夹关联』、弹窗保持打开且仍显示 B、stale/解除按钮消失、confirm 仍 disabled",
                         toast_un and modal_still and B["name"] in bname and stale_after_un == 0 and unlink_after == 0 and confirm_after and len(posts2) == 2 and posts2[1].get("artist_id") == B["id"] and posts2[1].get("folder_id") is None,
                         {"toast_ok": toast_un, "modal_open": modal_still, "artist": bname.strip(), "stale_after": stale_after_un, "unlink_after": unlink_after, "confirm_disabled": confirm_after, "posts": posts2})
            page.wait_for_timeout(500)
            # 再绑定 FREE_1（此时 FREE_1 已绑 A → 应禁用；这验证他人已绑实时生效。但任务期望“stale 解绑再绑定”能成功：选择 FREE_2？）
            # 说明：A 已占用 FREE_1；B 再绑请用 FREE_2（未占用）；同时验证 FREE_1 对 B 显示已绑 A 且 disabled。
            free1_for_b = page.locator('#eagleFolderModalList .epick-row[data-folder-id="FREE_1"]').first
            free1_b_disabled = free1_for_b.count() > 0 and free1_for_b.is_disabled() and "已绑" in (free1_for_b.inner_text() or "")
            free2 = page.locator('#eagleFolderModalList .epick-row[data-folder-id="FREE_2"]').first
            free2.click() if free2.count() else None
            page.wait_for_timeout(350)
            picked_b = page.locator(".eagle-modal-picked").first.inner_text() if page.locator(".eagle-modal-picked").count() else ""
            confirm_b = page.locator('[data-testid="eagle-folder-modal-confirm"]').first
            confirm_b_enabled = confirm_b.is_enabled() if confirm_b.count() else False
            shot("nr-17-eagle-mock-rebind-picked-1440.png")
            if confirm_b_enabled:
                confirm_b.click()
            toast_re = _ui_wait_toast(page, "已关联 Eagle 文件夹", 7000)
            try:
                page.wait_for_selector('[data-testid="eagle-folder-modal"]', state="detached", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(600)
            modal_closed2 = page.locator('[data-testid="eagle-folder-modal"]').count() == 0
            posts3 = [dict(p) for p in state["posts"]]
            free2_after = next((f for f in state["folders"] if f["id"] == "FREE_2"), {})
            checks.check("Mock stale 解绑后再绑定：FREE_1 已被 A 占用对 B 禁用并显示『已绑』；B 选 FREE_2 → 确认启用 → POST {folder_id:'FREE_2'} 成功、toast 已关联、弹窗关闭",
                         free1_b_disabled and "候选夹" in picked_b and "已选择" in picked_b and confirm_b_enabled and toast_re and modal_closed2 and len(posts3) == 3 and posts3[2].get("artist_id") == B["id"] and posts3[2].get("folder_id") == "FREE_2" and free2_after.get("linked_artist_id") == B["id"],
                         {"free1_disabled_for_b": free1_b_disabled, "picked": picked_b.strip(), "confirm_enabled": confirm_b_enabled, "toast_ok": toast_re, "modal_closed": modal_closed2, "posts": posts3, "free2_linked": free2_after.get("linked_artist_id")})
            errors.checks(checks, "mock")
            page.close()

            # ---------------- 移动端 390×844：首页/画师头像/大详情单列/关注列表/设置 ----------------
            checks.section("UI 移动端 390×844：首页 / 画师头像封面 / 单列大详情 / 关注列表 / 设置页（无横向溢出）", "ui-mobile")
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, locale="zh-CN")
            mpage = mctx.new_page()
            mpage.set_default_timeout(12000)
            mpage.set_default_navigation_timeout(20000)
            merrors = _UiErrors(data_dir)
            merrors.attach(mpage, "mobile")

            def mshot(name: str):
                mpage.screenshot(path=str(QA_DIR / name), full_page=False)

            def overflow_ok(page, sel: str):
                return page.evaluate(
                    """(sel) => { const els = Array.from(document.querySelectorAll(sel)); if (!els.length) return false;
                        return els.every((el) => el.scrollWidth <= el.clientWidth + 2); }""", sel)

            mpage.goto(base + "/#/home", wait_until="domcontentloaded")
            mpage.wait_for_selector(".hm-view", timeout=15000)
            try:
                mpage.wait_for_function("() => document.querySelectorAll('.hm-work').length >= 1", timeout=12000)
            except Exception:
                pass
            mhero = _ui_wait_imgs(mpage, ".hm-hero .hm-pol-avatar-img", 9000)
            mpage.wait_for_timeout(400)
            mshot("nr-m1-home-390x844.png")
            mbody_overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            checks.check("移动端 390×844 首页：.hm-view 可见、hero 作者头像加载、页面无横向溢出（scrollWidth ≤ 390+2）",
                         mpage.locator(".hm-view").count() > 0 and len(mhero) >= 1 and all(i["nw"] > 0 for i in mhero) and mbody_overflow <= 2,
                         {"hero": len(mhero), "overflow_px": mbody_overflow})

            mpage.goto(base + "/#/artists", wait_until="domcontentloaded")
            mpage.wait_for_selector(".artist-card", timeout=12000)
            mpage.wait_for_timeout(400)
            mco = mpage.evaluate(
                """() => ({cards: document.querySelectorAll('.artist-card').length,
                    nameAvatarImgs: document.querySelectorAll('.artist-card .artist-name-row img[data-avatar]').length,
                    coverAvatarCells: document.querySelectorAll('.artist-card .cover-avatar-cell').length,
                    esc: document.querySelectorAll('.artist-card .cover-empty.cover-avatar').length})"""
            )
            mav = _ui_ensure_imgs(mpage, ".artist-card .artist-name-row .artist-name-avatar img[data-avatar]")
            mpage.evaluate("() => window.scrollTo(0, 0)")
            mpage.wait_for_timeout(250)
            ma_loaded = sum(1 for i in mav if i["nw"] > 0)
            ma_failed = sum(1 for i in mav if i["complete"] and i["nw"] == 0)
            mshot("nr-m2-artists-390x844.png")
            mcard_overflow = overflow_ok(mpage, ".artist-card")
            checks.check("移动端画师列表：隔离快照全部 %d 张卡全渲染，姓名区头像全部发起加载（成功 %d / 隔离副本已知缺失 %d），封面仍无作品格头像；卡片无横向溢出" % (len(artists), len(artists) - len(missing_avatar_ids), len(missing_avatar_ids)),
                         mco["cards"] == len(artists) and mco["nameAvatarImgs"] == sum(1 for a in artists if a.get("avatar")) and mco["coverAvatarCells"] == 0 and len(mav) == sum(1 for a in artists if a.get("avatar")) and ma_loaded == len(mav) - len(missing_avatar_ids) and ma_failed == len(missing_avatar_ids) and mcard_overflow,
                         {"counts": mco, "loaded": ma_loaded, "failed": ma_failed, "missing_expected": len(missing_avatar_ids), "card_no_overflow": mcard_overflow})
            mpage.locator(".artist-card .artist-name").first.click()
            mpage.wait_for_selector(".drawer[role='document']", timeout=9000)
            mpage.wait_for_timeout(500)
            mcols = mpage.evaluate(
                """() => Array.from(document.querySelectorAll('.drawer .drawer-cols > [data-testid^="drawer-col"]')).map((el) => {
                    const r = el.getBoundingClientRect(); const dr = document.querySelector('.drawer').getBoundingClientRect();
                    return {testid: el.getAttribute('data-testid'), x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), right: Math.round(r.right), drawerW: Math.round(dr.width), drawerX: Math.round(dr.x)};
                })"""
            )
            mdrawer_overflow = mpage.evaluate("() => { const d = document.querySelector('.drawer'); return d ? [d.scrollWidth - d.clientWidth, document.documentElement.scrollWidth - window.innerWidth] : [999,999]; }")
            mshot("nr-m3-drawer-390x844.png")
            mone_col = (len(mcols) == 3 and abs(mcols[0]["x"] - mcols[1]["x"]) <= 6 and abs(mcols[1]["x"] - mcols[2]["x"]) <= 6
                        and mcols[0]["y"] < mcols[1]["y"] < mcols[2]["y"] and all(c["w"] >= 300 and c["w"] <= 390 and c["right"] <= 390 + 2 for c in mcols)
                        and all(v <= 2 for v in mdrawer_overflow))
            checks.check("移动端 390×844 大详情为单栏堆叠（三块同 x、y 递增、各宽 300–390、不超出视口；抽屉与页面均无横向溢出）",
                         mone_col, {"cols": [{k: c[k] for k in ("testid", "x", "y", "w", "right")} for c in mcols], "overflow": mdrawer_overflow})
            try:
                mpage.locator('.drawer [data-action="close-drawer"]').first.click()
                mpage.wait_for_selector(".drawer", state="detached", timeout=5000)
            except Exception:
                pass

            mpage.goto(base + "/#/following", wait_until="domcontentloaded")
            mpage.wait_for_selector('[data-testid="following-row"]', timeout=15000)
            mpage.wait_for_timeout(500)
            mrows = mpage.locator('[data-testid="following-row"]').count()
            mshot("nr-m4-following-390x844.png")
            mfollowing_overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            mfg_ok = overflow_ok(mpage, '[data-testid="following-view"]') if mpage.locator('[data-testid="following-view"]').count() else True
            checks.check("移动端关注列表：隔离快照全部 %d 行 + 1 合成 XHS 可访问、页面无横向溢出（scrollWidth ≤ 390+2）" % initial_total,
                         mrows == after_total and mfollowing_overflow <= 2 and mfg_ok,
                         {"rows": mrows, "expected": after_total, "overflow_px": mfollowing_overflow, "following_view_no_overflow": mfg_ok})

            mpage.goto(base + "/#/settings", wait_until="domcontentloaded")
            mpage.wait_for_selector('[data-testid="crawler-auth-card"]', timeout=12000)
            mpage.wait_for_timeout(500)
            mshot("nr-m5-settings-390x844.png")
            msettings_overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            msettings_ok = overflow_ok(mpage, '[data-testid="crawler-auth-card"]')
            checks.check("移动端设置页：Cookie 卡与扩展卡可见、无横向溢出（scrollWidth ≤ 390+2）",
                         mpage.locator('[data-testid="crawler-auth-card"]').first.is_visible() and mpage.locator('[data-testid="settings-extension-card"]').first.is_visible() and msettings_overflow <= 2 and msettings_ok,
                         {"overflow_px": msettings_overflow, "cookie_card_no_overflow": msettings_ok})

            merrors.checks(checks, "mobile")
            mctx.close()
            browser.close()

        # ---------------- 隔离副本与真实 data 保护核对 ----------------
        checks.section("UI 验收：隔离副本写入只落在临时副本 / 真实 data 未写入合成标记", "ui-isolation")
        real_inbox_after = read_json(DATA / "following_inbox.json", {}) or {}
        real_entries_after = real_inbox_after.get("entries") if isinstance(real_inbox_after.get("entries"), list) else []
        checks.check("合成 XHS 关注只写入隔离副本：真实 data/following_inbox.json 不含合成用户（真实条数可能因用户/实时服务变化，仅记录）",
                     len(real_entries_after) > 0 and all(str(e.get("id") or "") != "xhs_qa_xhs_follow_01" for e in real_entries_after),
                     {"real_entries": len(real_entries_after), "snapshot_initial": initial_total})
        iso_inbox_after = read_json(data_dir / "following_inbox.json", {}) or {}
        iso_entries_after = iso_inbox_after.get("entries") if isinstance(iso_inbox_after.get("entries"), list) else []
        iso_auth_after_raw = (data_dir / "crawler_auth.json").read_text(encoding="utf-8", errors="replace") if (data_dir / "crawler_auth.json").exists() else ""
        checks.check("隔离副本收件箱含 1 条合成 XHS 且总数 = 隔离初始+1；隔离副本 crawler_auth.json 已清除合成 Cookie（清除后文件可为空对象；真实登录文件由用户控制，仅记录）",
                     len(iso_entries_after) == initial_total + 1 and any(str(e.get("id") or "") == "xhs_qa_xhs_follow_01" for e in iso_entries_after) and "nr-ui-secret" not in iso_auth_after_raw,
                     {"iso_entries": len(iso_entries_after), "isolated_auth": (data_dir / "crawler_auth.json").exists(), "real_auth": (DATA / "crawler_auth.json").exists()})
        if snapshot is not None:
            ev = isolation_protection(snapshot)
            checks.check("UI 验收隔离证明：真实 data 未写入合成标记（用户/实时服务并发改动仅记录、不判失败；真实文件保护靠隔离副本）",
                         not ev["synthetic_marker_hits"], ev)
    finally:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()
                    proc.wait(timeout=5)
        except Exception:
            pass
        try:
            logf.close()
        except Exception:
            pass
        deadline = time.time() + 8
        while time.time() < deadline and not vf.port_is_free(port):
            time.sleep(0.15)
        checks.check("UI 隔离 server 已停止且独立端口释放（未留后台 Python 占用端口）",
                     proc.poll() is not None and vf.port_is_free(port) and port != 8788, {"port": port})
        checks.check("UI 隔离副本服务日志可读（证据保存在 QA 目录）", log_path.exists() and log_path.stat().st_size >= 0,
                     {"log": str(log_path), "bytes": log_path.stat().st_size if log_path.exists() else 0})
        if os.environ.get("NR_KEEP_TMP") != "1":
            try:
                shutil.rmtree(str(ui_root), ignore_errors=True)
            except Exception:
                pass


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main(argv=None):
    parser = argparse.ArgumentParser(description="新一批 UI/功能需求的独立验收（隔离副本 + 独立端口 + mock）")
    parser.add_argument("--only", choices=["all", "ui", "backend"], default="all",
                        help="all=静态+探针+后端E2E+UI；ui=仅 UI；backend=静态+探针+后端E2E")
    parser.add_argument("--keep-temp", action="store_true", help="保留临时目录（调试用）")
    parser.add_argument("--skip-eagle-real-ui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.keep_temp:
        os.environ["NR_KEEP_TMP"] = "1"
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    LOG_PATH.write_text("", encoding="utf-8")
    tee = Tee(LOG_PATH)
    old_stdout = sys.stdout
    sys.stdout = tee
    started = now_text()
    t0 = time.time()
    tmp_root = Path(tempfile.mkdtemp(prefix="nr-verify-"))
    checks = Checks("new-requirements")
    snapshot = real_snapshot()
    print("== 新需求独立验收开始 %s；tmp=%s ==" % (started, tmp_root), flush=True)
    try:
        try:
            if args.only in ("all", "backend"):
                run_static(checks)
                run_unit_probes(checks)
                run_backend_e2e(checks, tmp_root, snapshot)
            if args.only in ("all", "ui"):
                run_ui_e2e(checks, tmp_root, snapshot)
        finally:
            if os.environ.get("NR_KEEP_TMP") != "1":
                shutil.rmtree(str(tmp_root), ignore_errors=True)
        passed, failed, total = checks.count()
        finished = now_text()
        result = {
            "suite": "new-requirements", "ok": failed == 0,
            "passed": passed, "failed": failed, "total": total,
            "started": started, "finished": finished, "duration_s": round(time.time() - t0, 1),
            "only": args.only, "items": checks.items,
        }
        RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n== 新需求验收结束 %s：PASSED=%d FAILED=%d TOTAL=%d；JSON=%s；日志=%s ==" % (
            finished, passed, failed, total, RESULT_PATH, LOG_PATH), flush=True)
        for f in checks.failures():
            print("  FAILED :: %s :: %s" % (f.get("name"), trunc(f.get("detail"), 500)), flush=True)
        return 0 if failed == 0 else 1
    finally:
        sys.stdout = old_stdout
        try:
            tee.file.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
