#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补回 Eagle 画廊中缺失/损坏的图片：优先用本地爬虫缓存，缺失时按 Pixiv 原图地址重新下载。

只处理「Eagle 文件夹里仍有条目、但 Eagle 媒体不可读」的图片；下载结果写入本地缓存
``data/images/crawler/<artist_id>/<work.key>.<ext>``，随后由 ``/api/eagle/media`` 的本地兜底
直接提供显示，不依赖重新上传 Eagle。X/Twitter 等平台若本地缓存也不存在，会明确报告
需要重新抓取该画师，不伪造成功。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

try:
    import eagle_media as eagle_media_api
except ImportError:  # pragma: no cover
    from app import eagle_media as eagle_media_api

try:
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover
    from app import crawler_auth as _crawler_auth

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
_EXT_RE = re.compile(r"\.(jpe?g|png|webp|gif)(?:\?|$)", re.I)


def _pixiv_cookie(data_dir: Path) -> str:
    for path in (data_dir / "chrome_bridge_cookies.json",):
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict) and str(doc.get("pixiv") or "").strip():
                return str(doc["pixiv"]).strip()
        except (OSError, ValueError):
            pass
    try:
        return str(_crawler_auth.get_cookie("pixiv") or "").strip()
    except Exception:
        return ""


def _work_base_page(work: Dict[str, Any]) -> tuple:
    key = str(work.get("key") or "")
    url = str(work.get("url") or "")
    m = re.search(r"pixiv_(\d+)(?:_p(\d+))?$", key)
    if not m:
        m = re.search(r"pixiv\.net/(?:en/)?artworks/(\d+)", url)
    if not m:
        return "", 0
    base = m.group(1)
    page = int(m.group(2) or 0) if m.lastindex and m.lastindex >= 2 else 0
    return base, page


def _download_pixiv_page(data_dir: Path, artist_id: str, work: Dict[str, Any], cookie: str,
                         timeout: float = 25.0) -> Path:
    base, page = _work_base_page(work)
    if not base:
        raise ValueError("无法从作品信息解析 Pixiv 作品 ID")
    referer = "https://www.pixiv.net/artworks/%s" % base
    headers = {"User-Agent": _UA, "Referer": referer, "Accept": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    resp = requests.get("https://www.pixiv.net/ajax/illust/%s/pages" % base, headers=headers, timeout=timeout)
    if resp.status_code == 403:
        raise RuntimeError("Pixiv 登录态已失效，请在 Chrome 中重新登录并刷新扩展")
    resp.raise_for_status()
    payload = resp.json()
    pages = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(pages, list) or page >= len(pages):
        raise RuntimeError("Pixiv 页面列表为空或页码超出范围")
    original = str(((pages[page] or {}).get("urls") or {}).get("original") or "")
    if not original:
        raise RuntimeError("Pixiv 未返回原图地址")
    ext_m = _EXT_RE.search(original)
    ext = (ext_m.group(1).lower() if ext_m else "jpg")
    if ext == "jpeg":
        ext = "jpg"
    target_dir = data_dir / "images" / "crawler" / artist_id
    target_dir.mkdir(parents=True, exist_ok=True)
    key = str(work.get("key") or ("pixiv_%s" % base))
    if "/" in key or "\\" in key or ".." in key:
        raise ValueError("作品 key 非法")
    target = target_dir / (key + "." + ext)
    img_headers = {"User-Agent": _UA, "Referer": "https://www.pixiv.net/"}
    img = requests.get(original, headers=img_headers, timeout=max(timeout, 40.0))
    img.raise_for_status()
    if len(img.content) < 512:
        raise RuntimeError("下载到的图片过小（%d 字节）" % len(img.content))
    if not (img.content[:2] == b"\xff\xd8" or img.content[:8] == b"\x89PNG\r\n\x1a\n" or img.content[:4] == b"RIFF"):
        raise RuntimeError("下载内容不是有效图片")
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(img.content)
    tmp.replace(target)
    time.sleep(0.35)
    return target


def redownload_missing_for_artist(data_dir: Any, artist: Dict[str, Any], *, timeout: float = 25.0) -> Dict[str, Any]:
    """检查画师 Eagle 文件夹内媒体，缺失时补下本地缓存。返回统计与失败列表。"""
    data_dir = Path(data_dir).resolve()
    artist_id = str(artist.get("id") or "").strip()
    folder_id = str(artist.get("eagle_folder_id") or "").strip()
    result: Dict[str, Any] = {"ok": True, "artist_id": artist_id, "checked": 0, "healthy": 0,
                              "cached": 0, "redownloaded": 0, "renamed": 0, "failed": []}
    if not artist_id or not folder_id or eagle_media_api is None:
        return result
    try:
        items = eagle_media_api.list_folder_items(folder_id, timeout=20.0)
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["message"] = "读取 Eagle 文件夹失败：%s" % str(exc)[:160]
        return result
    works_doc: Dict[str, Any] = {}
    doc_path = data_dir / "crawler" / "works" / (artist_id + ".json")
    try:
        raw = json.loads(doc_path.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            works_doc = raw
    except (OSError, ValueError):
        pass
    works = [w for w in (works_doc.get("works") or []) if isinstance(w, dict)]
    by_eagle_id = {str(w.get("eagle_item_id") or ""): w for w in works if w.get("eagle_item_id")}
    cookie = ""
    downloaded = False
    for item in items:
        item_id = str((item or {}).get("id") or "").strip()
        if not item_id:
            continue
        result["checked"] += 1
        # 先修「metadata.name 含 Windows 非法字符 → Eagle 按名找不到文件」的历史问题。
        # 这类条目媒体其实就在 .info 目录里，但 Eagle 界面显示“找不到文件”。
        try:
            rep = eagle_media_api.repair_item_name(item_id, data_dir=data_dir)
            if rep.get("changed"):
                result["renamed"] += 1
                result.setdefault("renamed_items", []).append(
                    {"item_id": item_id, "old_name": rep.get("old_name", ""), "name": rep.get("name", "")}
                )
        except Exception:  # noqa: BLE001 - 修复命名失败不阻塞补图
            pass
        try:
            eagle_media_api.resolve_media_file(item_id, "original", data_dir=data_dir)
            result["healthy"] += 1
            continue
        except Exception:
            pass
        if eagle_media_api.local_fallback_media(item_id, "original", data_dir=data_dir) is not None:
            result["cached"] += 1
            continue
        work = by_eagle_id.get(item_id)
        if not work:
            result["failed"].append({"item_id": item_id, "reason": "找不到对应作品记录"})
            continue
        source = str(work.get("source") or "").lower()
        if source != "pixiv":
            result["failed"].append({"item_id": item_id, "title": str(work.get("title") or ""),
                                     "reason": "该平台暂不支持单图补下，请重新抓取该画师"})
            continue
        try:
            if not cookie:
                cookie = _pixiv_cookie(data_dir)
            if not downloaded:
                time.sleep(0.5)
            _download_pixiv_page(data_dir, artist_id, work, cookie, timeout=timeout)
            downloaded = True
            result["redownloaded"] += 1
        except Exception as exc:  # noqa: BLE001
            result["failed"].append({"item_id": item_id, "title": str(work.get("title") or ""),
                                     "reason": str(exc)[:160]})
    try:
        eagle_media_api.local_fallback_media.cache_clear()  # type: ignore[attr-defined]
    except Exception:
        pass
    return result
