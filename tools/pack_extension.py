#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把可加载的 Chrome MV3 扩展打包为 dist/ 下可复现的 zip，并校验结构与 SHA-256。

用法（仓库根）：
    python -X utf8 tools/pack_extension.py            # 打包并校验
    python -X utf8 tools/pack_extension.py --check    # 只校验已有 zip

Zip 顶层直接是 manifest.json，不包含 extension/ 外层目录、预览图或系统隐藏文件。
固定时间戳/顺序/压缩级别，相同源文件重复打包会得到相同字节与 SHA-256。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extension"
DIST = ROOT / "dist"
ZIP_CANONICAL_NAME = "画师收集器-关注采集插件.zip"
ZIP_ASCII_NAME = "artist-collector-extension-1.2.0.zip"
CHECKSUM_NAME = "SHA256SUMS.txt"
FIXED_DATE = (2026, 1, 1, 0, 0, 0)

# 只打包运行所需文件 + 面向使用者的文档；图标预览、额外尺寸、开发用测试报告不入包。
# 1.2.0 起包含 Chrome 登录态采集桥：background 通过 importScripts 加载 bridge.js，
# popup 加载 popup_bridge.js，后台按需注入 content/browser_collect.js。
INCLUDED_FILES = [
    "manifest.json",
    "background.js",
    "bridge.js",
    "popup.html",
    "popup.css",
    "popup.js",
    "popup_bridge.js",
    "shared/sites.js",
    "content/collector.js",
    "content/browser_collect.js",
    "icons/icon16.png",
    "icons/icon32.png",
    "icons/icon48.png",
    "icons/icon128.png",
    "README.md",
    "TEST_REPORT.md",
]

# 不依赖 manifest 声明的运行文件：bridge 两处 importScripts 与 popup_bridge 脚本，
# 以及 background 按需注入到临时标签页的 browser_collect.js。
BRIDGE_RUNTIME_FILES = [
    "bridge.js",
    "popup_bridge.js",
    "content/browser_collect.js",
]


class PackError(RuntimeError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zip_info(rel: str, size: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(rel, date_time=FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    return info


def _validate_manifest(manifest: dict) -> None:
    if manifest.get("manifest_version") != 3:
        raise PackError("manifest_version 必须为 3")
    background = manifest.get("background") or {}
    sw = background.get("service_worker")
    if sw not in INCLUDED_FILES or not sw.endswith(".js"):
        raise PackError(f"background.service_worker 未指向打包内的脚本：{sw!r}")
    if background.get("type") == "module":
        # 当前 background.js 使用 importScripts，若改为 module 需要显式更新打包检查。
        raise PackError("background.type=module 与当前 importScripts 实现不符")
    action = manifest.get("action") or {}
    popup = action.get("default_popup")
    if popup not in INCLUDED_FILES:
        raise PackError(f"action.default_popup 未指向打包内页面：{popup!r}")
    icons = manifest.get("icons") or {}
    for size in ("16", "32", "48", "128"):
        path = icons.get(size)
        if path not in INCLUDED_FILES:
            raise PackError(f"manifest.icons[{size}] 未指向打包内图标：{path!r}")
    if manifest.get("content_scripts"):
        # 当前设计是按需注入，不声明静态 content_scripts；这里只提示而非硬错误。
        print("  [提示] manifest 声明了 content_scripts；请确认仍符合按需注入设计。")


def build_zip(dest_dir: Path) -> tuple[Path, bytes]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    missing = [rel for rel in INCLUDED_FILES if not (EXT / rel).is_file()]
    if missing:
        raise PackError("待打包文件缺失：" + ", ".join(missing))
    manifest_path = EXT / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise PackError(f"manifest.json 解析失败：{exc}") from exc
    _validate_manifest(manifest)

    canonical = dest_dir / ZIP_CANONICAL_NAME
    # 先写临时文件再替换，避免半成品 zip。
    tmp = canonical.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in INCLUDED_FILES:
            data = (EXT / rel).read_bytes()
            zf.writestr(_zip_info(rel, len(data)), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    tmp.replace(canonical)
    raw = canonical.read_bytes()
    ascii_copy = dest_dir / ZIP_ASCII_NAME
    ascii_copy.write_bytes(raw)
    validate_zip(canonical)
    if ascii_copy.read_bytes() != raw:
        raise PackError("ASCII 副本与规范 zip 字节不一致")
    sums = dest_dir / CHECKSUM_NAME
    sums.write_text(f"{_sha256(raw)}  {ZIP_CANONICAL_NAME}\n{_sha256(raw)}  {ZIP_ASCII_NAME}\n", encoding="utf-8")
    return canonical, raw


def validate_zip(path: Path) -> dict:
    if not path.is_file():
        raise PackError(f"zip 不存在：{path}")
    raw = path.read_bytes()
    try:
        zf = zipfile.ZipFile(path, "r")
    except Exception as exc:
        raise PackError(f"无法作为 zip 打开：{path}: {exc}") from exc
    with zf:
        bad = zf.testzip()
        if bad is not None:
            raise PackError(f"zip CRC 校验失败：{bad}")
        names = zf.namelist()
        if names != INCLUDED_FILES:
            extra = sorted(set(names) - set(INCLUDED_FILES))
            absent = sorted(set(INCLUDED_FILES) - set(names))
            raise PackError(f"zip 条目与白名单不一致：多出 {extra}；缺少 {absent}")
        if "manifest.json" not in names or names[0] != "manifest.json":
            raise PackError("zip 顶层第一个条目必须是 manifest.json")
        for name in names:
            if name.startswith("/") or name.startswith("extension/") or "\\" in name or ".." in name.split("/"):
                raise PackError(f"zip 条目路径不合规：{name}")
            if any(part.startswith(".") for part in name.split("/")):
                raise PackError(f"zip 不应含隐藏文件：{name}")
            if name.endswith(".zip"):
                raise PackError(f"zip 不应嵌套压缩包：{name}")
            if name not in INCLUDED_FILES:
                raise PackError(f"出现白名单外条目：{name}")
        if any("__MACOSX" in n for n in names):
            raise PackError("zip 不应含 __MACOSX")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        _validate_manifest(manifest)
        # 额外做一次独立于源目录的“解包后文件存在性”校验。
        zip_set = set(names)
        for required in ("background.js", "popup.html", "popup.css", "popup.js",
                         "shared/sites.js", "content/collector.js",
                         *BRIDGE_RUNTIME_FILES,
                         "icons/icon16.png", "icons/icon32.png", "icons/icon48.png", "icons/icon128.png"):
            if required not in zip_set:
                raise PackError(f"zip 缺运行文件：{required}")
        # 1.2.0 结构防回退：bridge.js 与 browser_collect.js 必须都在包内。
        background_src = zf.read("background.js").decode("utf-8")
        if "importScripts('bridge.js')" not in background_src or "bridge.js" not in zip_set:
            raise PackError("1.2.0 运行文件不完整：background 依赖 bridge.js")
        popup_src = zf.read("popup.html").decode("utf-8")
        if "popup_bridge.js" not in zip_set or 'src="popup_bridge.js"' not in popup_src:
            raise PackError("1.2.0 运行文件不完整：popup 依赖 popup_bridge.js")
        if "content/browser_collect.js" not in zip_set:
            raise PackError("1.2.0 运行文件不完整：缺少 content/browser_collect.js")
        entries = [{"name": info.filename, "size": info.file_size, "compressed": info.compress_size,
                    "date": "%04d-%02d-%02d %02d:%02d:%02d" % info.date_time} for info in zf.infolist()]
        return {"path": path, "bytes": len(raw), "sha256": _sha256(raw), "entries": entries,
                "extension_files": len(names)}
    # pragma: no cover


def describe(result: dict) -> None:
    print("zip：", result["path"])
    print("顶层：", "manifest.json")
    print("文件数：", len(result["entries"]), "（运行文件 + README + TEST_REPORT）")
    print("压缩后字节：", result["bytes"])
    print("SHA-256：", result["sha256"])
    for item in result["entries"]:
        print("  - %-28s %8d B  ->  %7d B" % (item["name"], item["size"], item["compressed"]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="打包并校验画师收集器 Chrome 扩展 zip")
    parser.add_argument("--check", action="store_true", help="只校验已有 dist zip，不重新打包")
    args = parser.parse_args(argv)
    try:
        if args.check:
            for name in (ZIP_CANONICAL_NAME, ZIP_ASCII_NAME):
                result = validate_zip(DIST / name)
                describe(result)
            return 0
        canonical, raw = build_zip(DIST)
        result = validate_zip(canonical)
        describe(result)
        print("ASCII 副本：", DIST / ZIP_ASCII_NAME)
        print("校验：通过（CRC、顶层 manifest.json、路径、白名单、运行文件、两副本字节一致）")
        sums = DIST / CHECKSUM_NAME
        print("SHA256SUMS：", sums)
        return 0
    except PackError as exc:
        print("打包/校验失败：", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
