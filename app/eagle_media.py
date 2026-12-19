# -*- coding: utf-8 -*-
"""Eagle 素材直读：媒体代理、Eagle 文件夹作品列表、爬虫临时图片入库。

设计要点：
- 只读媒体文件来自 Eagle 素材库的 ``images/<item_id>.info/`` 目录；
  item_id 严格白名单校验，所有路径最后都做 resolve() + relative_to() 防穿越。
- 不扫描整个素材库：只有给定 item_id 或 Eagle API 文件夹列表返回的 id 才会访问磁盘。
- 作品图片 URL 一律由调用方传入的 base_url 生成绝对地址（Qt 的 ImageStore 只对
  http(s) 开头的引用原样使用；裸相对路径会被拼成 base_url + "/media/..."）。
- Eagle API 不可用/入库失败抛出带中文说明的 EagleMediaError，不静默吞掉。
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

EAGLE_API_URL = os.environ.get("EAGLE_API_URL", "http://127.0.0.1:41595").rstrip("/")
DEFAULT_BASE_URL = "http://127.0.0.1:8788"
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,160}$")
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".tif", ".tiff"}
THUMB_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class EagleMediaError(RuntimeError):
    """带 HTTP 语义的 Eagle 错误（server 路由可映射为 ApiError）。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.message = str(message)


@dataclass
class EagleMediaFile:
    path: Path
    filename: str
    ext: str
    mime: str
    kind: str
    item_id: str


def validate_item_id(item_id: Any) -> str:
    text = str(item_id or "").strip()
    if not text or text != str(item_id) or not _ID_RE.match(text):
        raise EagleMediaError(400, "invalid_item_id", "Eagle 条目 id 格式非法。")
    return text


def validate_folder_id(folder_id: Any) -> str:
    text = str(folder_id or "").strip()
    if not text or not _ID_RE.match(text):
        raise EagleMediaError(400, "invalid_folder_id", "Eagle 文件夹 id 格式非法。")
    return text


def _eagle_base(base_url: Optional[str] = None) -> str:
    return str(base_url or EAGLE_API_URL or "").rstrip("/")


def _read_json_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _state_library_path(data_dir: Any) -> Optional[Path]:
    if not data_dir:
        return None
    state_path = Path(data_dir) / "eagle_state.json"
    try:
        state = _read_json_file(state_path)
    except (OSError, ValueError):
        return None
    raw = state.get("library") if isinstance(state, dict) else ""
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip())
    return None


def _api_library_path(base_url: Optional[str] = None, timeout: float = 1.2) -> Optional[Path]:
    base = _eagle_base(base_url)
    if not base:
        return None
    try:
        req = urllib.request.Request(base + "/api/v2/library/info", headers={"Accept": "application/json"}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8-sig"))
    except Exception:
        return None
    data = body.get("data") if isinstance(body, dict) else None
    raw = data.get("path") or data.get("library") if isinstance(data, dict) else ""
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip())
    return None


def discover_library_path(data_dir: Any = None, base_url: Optional[str] = None, timeout: float = 1.2) -> Optional[Path]:
    """优先使用 state 中声明的 library（避免误读别的库）；无状态时才探 Eagle API。"""
    state_lib = _state_library_path(data_dir)
    if state_lib is not None:
        return state_lib
    return _api_library_path(base_url=base_url, timeout=timeout)


def _file_mime(path: Path) -> str:
    guessed = mimetypes.guess_type(str(path))[0] or ""
    if guessed:
        return guessed
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
        ".avif": "image/avif",
    }.get(path.suffix.lower(), "application/octet-stream")


def _is_thumb_name(name: str) -> bool:
    low = name.lower()
    stem = low.rsplit(".", 1)[0] if "." in low else low
    return stem == "_thumbnail" or stem.endswith("_thumbnail")


def _item_dir(library: Path, item_id: str) -> Optional[Path]:
    images = (library / "images").resolve()
    candidate = (images / (item_id + ".info")).resolve()
    try:
        candidate.relative_to(images)
    except ValueError:
        return None
    return candidate if candidate.is_dir() else None


def _read_metadata(directory: Path) -> Dict[str, Any]:
    try:
        data = _read_json_file(directory / "metadata.json")
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _regular_files(directory: Path) -> List[Path]:
    try:
        entries = list(directory.iterdir())
    except OSError:
        return []
    return sorted([p for p in entries if p.is_file() and p.name.lower() != "metadata.json"], key=lambda p: p.name.lower())


def resolve_media_file(
    item_id: str,
    kind: str = "thumb",
    *,
    data_dir: Any = None,
    library: Any = None,
) -> EagleMediaFile:
    item_id = validate_item_id(item_id)
    kind = str(kind or "thumb").strip().lower()
    if kind not in ("thumb", "original"):
        raise EagleMediaError(400, "invalid_kind", "kind 仅支持 thumb 或 original。")
    library_path = Path(library) if library else discover_library_path(data_dir=data_dir)
    if library_path is None or not library_path.is_dir():
        raise EagleMediaError(404, "eagle_library_not_found", "未找到 Eagle 素材库；请先同步 Eagle 或检查 eagle_state.json。")
    directory = _item_dir(library_path, item_id)
    if directory is None:
        raise EagleMediaError(404, "eagle_item_not_found", "Eagle 条目不存在或尚未生成待读取的文件。")
    metadata = _read_metadata(directory)
    if metadata.get("isDeleted") is True:
        raise EagleMediaError(404, "eagle_item_not_found", "Eagle 条目已被删除。")
    files = _regular_files(directory)
    meta_ext = str(metadata.get("ext") or "").strip().lower().lstrip(".")
    if kind == "thumb":
        candidates = [p for p in files if _is_thumb_name(p.name) and p.suffix.lower() in IMAGE_EXTS]
        if not candidates:
            raise EagleMediaError(404, "eagle_thumbnail_not_found", "该 Eagle 条目暂无缩略图。")
        # 优先 <name>_thumbnail.png，再其它格式。
        candidates.sort(key=lambda p: (0 if p.suffix.lower() == ".png" else 1, p.name.lower()))
        target = candidates[0]
    else:
        candidates = [p for p in files if not _is_thumb_name(p.name) and p.suffix.lower() in IMAGE_EXTS]
        if meta_ext:
            ext_candidates = [p for p in candidates if p.suffix.lower() == "." + meta_ext]
            if ext_candidates:
                candidates = ext_candidates
        if not candidates:
            # metadata ext 可能是非图片（例如视频），或文件尚未生成。
            raise EagleMediaError(404, "eagle_original_not_found", "Eagle 条目没有可用的原图。")
        target = candidates[0]
    try:
        resolved = target.resolve()
        resolved.relative_to(directory.resolve())
    except (OSError, ValueError):
        raise EagleMediaError(404, "eagle_media_not_found", "Eagle 媒体文件路径无效。")
    if not resolved.is_file():
        raise EagleMediaError(404, "eagle_media_not_found", "Eagle 媒体文件不存在。")
    mime = _file_mime(resolved)
    if not mime.lower().startswith("image/"):
        raise EagleMediaError(404, "eagle_media_not_image", "Eagle 条目不是可展示的图片。")
    return EagleMediaFile(path=resolved, filename=resolved.name, ext=resolved.suffix.lower().lstrip("."), mime=mime, kind=kind, item_id=item_id)


def has_thumbnail(item_id: str, data_dir: Any = None) -> bool:
    try:
        resolve_media_file(item_id, "thumb", data_dir=data_dir)
        return True
    except EagleMediaError:
        return False


def media_url(item_id: str, kind: str = "original", base_url: Optional[str] = None) -> str:
    item_id = validate_item_id(item_id)
    kind = "thumb" if str(kind).strip().lower() == "thumb" else "original"
    base = str(base_url or DEFAULT_BASE_URL).rstrip("/")
    return "%s/api/eagle/media/%s?kind=%s" % (base, urllib.parse.quote(item_id, safe=""), kind)


def _eagle_request_json(method: str, path: str, payload: Optional[Dict[str, Any]] = None, *, base_url: Optional[str] = None, timeout: float = 8.0) -> Any:
    base = _eagle_base(base_url)
    if not base:
        raise EagleMediaError(503, "eagle_unavailable", "Eagle 本地 API 地址未配置。")
    url = base + path
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise EagleMediaError(503, "eagle_unavailable", "无法连接 Eagle 本地 API（%s）：%s" % (base, exc))
    try:
        body = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise EagleMediaError(503, "eagle_unavailable", "Eagle 本地 API 返回了非 JSON 响应。")
    if not isinstance(body, dict) or body.get("status") != "success":
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("message") or body.get("error") or body.get("data") or "")
        raise EagleMediaError(503, "eagle_unavailable", "Eagle API 调用失败：%s" % (detail or path))
    return body.get("data")


def list_folder_items(folder_id: str, *, base_url: Optional[str] = None, timeout: float = 8.0, page_size: int = 1000) -> List[Dict[str, Any]]:
    """通过本机 Eagle API 读取文件夹内条目（自动分页；不遍历整库文件）。"""
    folder_id = validate_folder_id(folder_id)
    items: List[Dict[str, Any]] = []
    offset = 0
    while True:
        data = _eagle_request_json(
            "POST", "/api/v2/item/get",
            {"folders": [folder_id], "limit": page_size, "offset": offset},
            base_url=base_url, timeout=timeout,
        )
        if isinstance(data, dict):
            batch = data.get("data") if isinstance(data.get("data"), list) else []
            total = data.get("total")
            try:
                total_int = int(total) if total is not None else len(batch)
            except (TypeError, ValueError):
                total_int = len(batch)
        elif isinstance(data, list):
            batch = data
            total_int = len(batch)
        else:
            batch, total_int = [], 0
        clean = [item for item in batch if isinstance(item, dict)]
        items.extend(clean)
        offset += len(clean)
        if not clean or len(clean) < page_size or offset >= total_int or len(items) >= 20000:
            break
    return items


def _work_from_eagle_item(item: Dict[str, Any], *, data_dir: Any, base_url: str, library: Optional[Path]) -> Optional[Dict[str, Any]]:
    if item.get("isDeleted"):
        return None
    item_id = str(item.get("id") or "").strip()
    if not item_id or not _ID_RE.match(item_id):
        return None
    ext = str(item.get("ext") or "").strip().lower().lstrip(".")
    if ext and "." + ext not in IMAGE_EXTS:
        return None
    original_url = media_url(item_id, "original", base_url)
    try:
        has_thumb = resolve_media_file(item_id, "thumb", data_dir=data_dir, library=library) is not None
    except EagleMediaError:
        has_thumb = False
    thumb_url = media_url(item_id, "thumb", base_url) if has_thumb else original_url
    try:
        width = int(item.get("width") or 0)
    except (TypeError, ValueError):
        width = 0
    try:
        height = int(item.get("height") or 0)
    except (TypeError, ValueError):
        height = 0
    title = str(item.get("name") or item.get("title") or "").strip() or "Eagle 作品"
    return {
        "key": item_id,
        "work_id": item_id,
        "title": title,
        "image": original_url,
        "thumb": thumb_url,
        "width": width,
        "height": height,
        "url": str(item.get("url") or item.get("website") or ""),
        "source": "eagle",
        "eagle_item_id": item_id,
    }


def folder_works(folder_id: str, *, data_dir: Any = None, base_url: Optional[str] = None, timeout: float = 8.0, eagle_base: Optional[str] = None) -> List[Dict[str, Any]]:
    """Eagle 文件夹 -> 统一 works 列表（绝对媒体 URL；过滤已删除与非图片）。"""
    folder_id = validate_folder_id(folder_id)
    base = str(base_url or DEFAULT_BASE_URL).rstrip("/")
    items = list_folder_items(folder_id, base_url=eagle_base, timeout=timeout)
    library = discover_library_path(data_dir=data_dir, base_url=eagle_base)
    works: List[Dict[str, Any]] = []
    for item in items:
        work = _work_from_eagle_item(item, data_dir=data_dir, base_url=base, library=library)
        if work is not None:
            works.append(work)
    return works


def _eagle_sync_module():
    """延迟加载 tools/eagle_sync.py（复用其 build_item / Eagle API 封装）。"""
    try:
        import eagle_sync  # type: ignore
        return eagle_sync
    except ImportError:
        tools_dir = str(Path(__file__).resolve().parent.parent / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import eagle_sync  # type: ignore
        return eagle_sync


def local_work_path(work: Dict[str, Any], media_dir: Any) -> Optional[Path]:
    root = Path(media_dir)
    for field in ("image", "thumb"):
        raw = str(work.get(field) or "").strip()
        if not raw or raw.startswith(("http://", "https://")):
            continue
        raw_path = Path(raw)
        candidates = [raw_path] if raw_path.is_absolute() else []
        candidates.append(root / raw)
        candidates.append(root.parent / raw)
        if raw.startswith("images/"):
            candidates.append(root / raw[len("images/"):])
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate.resolve()
            except OSError:
                continue
    return None


def add_local_work_to_eagle(
    artist: Dict[str, Any],
    work: Dict[str, Any],
    image_path: Any,
    folder_id: str,
    *,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """用 eagle_sync.build_item + add_from_path 把临时本地图片加入 Eagle。"""
    folder_id = validate_folder_id(folder_id)
    image = Path(image_path)
    if not image.is_file():
        raise EagleMediaError(404, "crawler_image_missing", "待上传 Eagle 的本地图片不存在：%s" % image)
    try:
        es = _eagle_sync_module()
        item_id = str(work.get("eagle_item_id") or "").strip() or None
        wanted = es.build_item(artist, work, folder_id=folder_id, item_id=item_id)
        live = es.add_from_path(image, wanted, timeout=timeout)
        return {"item_id": str(live.get("id") or wanted.get("id") or ""), "live": live, "wanted": wanted}
    except EagleMediaError:
        raise
    except Exception as exc:  # EagleError / 其它异常都转为明确中文入库错误
        raise EagleMediaError(503, "eagle_unavailable", "Eagle 入库失败：%s" % exc)


def upload_crawler_works(
    artist: Dict[str, Any],
    works: Iterable[Dict[str, Any]],
    media_dir: Any,
    *,
    folder_id: str,
    base_url: str,
    data_dir: Any = None,
    timeout: float = 60.0,
) -> List[Dict[str, Any]]:
    """上传本次抓取的本地图片到 Eagle，把 work 改写为 Eagle 绝对媒体 URL。

    若 work 已带 eagle_item_id 且 image 已是 http(s) 地址，视为之前已入库，直接保留。
    任何一件失败抛 EagleMediaError（调用方负责清理临时图片并保留旧 works）。
    """
    if not str(folder_id or "").strip():
        raise EagleMediaError(400, "eagle_folder_missing", "该画师尚未关联 Eagle 文件夹（eagle_folder_id）；爬虫图片不再保存到本地，请先关联 Eagle 文件夹。")
    uploads = 0
    out: List[Dict[str, Any]] = []
    for original in works:
        work = dict(original) if isinstance(original, dict) else {}
        existing_id = str(work.get("eagle_item_id") or "").strip()
        current_image = str(work.get("image") or "")
        if existing_id and current_image.startswith(("http://", "https://")):
            out.append(work)
            continue
        path = local_work_path(work, media_dir)
        if path is None:
            raise EagleMediaError(404, "crawler_image_missing", "爬虫作品缺少可上传的本地图片：%s" % (work.get("title") or work.get("key") or "?"))
        result = add_local_work_to_eagle(artist, work, path, folder_id, timeout=timeout)
        item_id = result["item_id"]
        if not item_id:
            raise EagleMediaError(503, "eagle_unavailable", "Eagle 新增条目未返回有效 id。")
        updated = dict(work)
        updated["eagle_item_id"] = item_id
        updated["image"] = media_url(item_id, "original", base_url)
        thumb_kind = "thumb" if has_thumbnail(item_id, data_dir=data_dir) else "original"
        updated["thumb"] = media_url(item_id, thumb_kind, base_url)
        out.append(updated)
        uploads += 1
    return out


def migration_plan(
    artist: Dict[str, Any],
    works: List[Dict[str, Any]],
    *,
    folder_id: str,
    media_dir: Any,
    base_url: str,
    data_dir: Any = None,
    eagle_base: Optional[str] = None,
    timeout: float = 8.0,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """现有本地爬虫作品 -> Eagle 的安全迁移计划（默认 dry-run，只读）。

    dry-run 不写任何文件，只读取 Eagle 文件夹条目、验证 Eagle 原件存在/可读，并给出
    待写回的 eagle_item_id/URL 与待删本地文件；apply 仅用于隔离测试，请勿对真实 data
    直接调用，真实迁移由 Lead 按报告步骤执行。
    """
    folder_id = validate_folder_id(folder_id)
    base = str(base_url or DEFAULT_BASE_URL).rstrip("/")
    eagle_items = list_folder_items(folder_id, base_url=eagle_base, timeout=timeout)
    by_url: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    for item in eagle_items:
        if not isinstance(item, dict) or item.get("isDeleted"):
            continue
        iid = str(item.get("id") or "").strip()
        if iid:
            by_id[iid] = item
        url = str(item.get("url") or item.get("website") or "").strip()
        if url:
            by_url[url.rstrip("/")] = item
    library = discover_library_path(data_dir=data_dir, base_url=eagle_base)
    entries: List[Dict[str, Any]] = []
    matched = readable = 0
    unmatched: List[str] = []
    for work in works:
        if not isinstance(work, dict):
            continue
        work_key = str(work.get("key") or work.get("work_id") or "")
        existing_id = str(work.get("eagle_item_id") or "").strip()
        item = by_id.get(existing_id) if existing_id else None
        if item is None:
            url = str(work.get("url") or "").strip().rstrip("/")
            if url and url in by_url:
                item = by_url[url]
        if item is None:
            # 确定性 id（与 eagle_sync.build_item 一致）作为最后匹配。
            try:
                es = _eagle_sync_module()
                wanted = es.build_item(artist, work, folder_id=folder_id)
                item = by_id.get(str(wanted.get("id") or ""))
            except Exception:
                item = None
        local_path = local_work_path(work, media_dir)
        if item is None:
            unmatched.append(work_key or str(work.get("title") or "?"))
            continue
        matched += 1
        item_id = str(item.get("id") or "")
        original_ok = False
        try:
            mf = resolve_media_file(item_id, "original", data_dir=data_dir, library=library)
            original_ok = mf.path.is_file() and mf.path.stat().st_size > 0
        except EagleMediaError:
            original_ok = False
        if original_ok:
            readable += 1
        base_url_value = media_url(item_id, "original", base)
        entries.append({
            "key": work_key,
            "title": str(work.get("title") or ""),
            "eagle_item_id": item_id,
            "original_readable": original_ok,
            "image": base_url_value,
            "thumb": media_url(item_id, "thumb", base) if has_thumbnail(item_id, data_dir=data_dir) else base_url_value,
            "local_path": str(local_path) if local_path else "",
            "delete_local": bool(local_path) and original_ok,
            "url": str(work.get("url") or ""),
        })
    plan: Dict[str, Any] = {
        "ok": True,
        "dry_run": bool(dry_run),
        "artist_id": str(artist.get("id") or ""),
        "folder_id": folder_id,
        "total": len([w for w in works if isinstance(w, dict)]),
        "eagle_folder_items": len(by_id),
        "matched": matched,
        "unmatched": unmatched,
        "readable_originals": readable,
        "would_write": sum(1 for e in entries if e["original_readable"]),
        "would_delete_local": sum(1 for e in entries if e["delete_local"]),
        "entries": entries,
    }
    if dry_run:
        return plan
    # apply 路径：仅隔离测试使用；全部原件可读才写回，再删除对应本地文件。
    if len(entries) != plan["total"] or readable != matched:
        raise EagleMediaError(409, "eagle_migration_unsafe", "迁移中止：存在未匹配或 Eagle 原件不可读的作品，未修改任何文件。")
    updated_works: List[Dict[str, Any]] = []
    by_key = {str(e["key"]): e for e in entries}
    for work in works:
        if not isinstance(work, dict):
            continue
        e = by_key.get(str(work.get("key") or work.get("work_id") or ""))
        if e is None:
            raise EagleMediaError(409, "eagle_migration_unsafe", "迁移中止：作品映射不完整，未修改任何文件。")
        new_work = dict(work)
        new_work["eagle_item_id"] = e["eagle_item_id"]
        new_work["image"] = e["image"]
        new_work["thumb"] = e["thumb"]
        updated_works.append(new_work)
    works_path = Path(data_dir) / "crawler" / "works" / ("%s.json" % str(artist.get("id") or ""))
    try:
        doc = json.loads(works_path.read_text(encoding="utf-8")) if works_path.is_file() else {}
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {"works": works}
    doc["works"] = updated_works
    temp_path = works_path.with_name(works_path.name + ".migration.tmp")
    temp_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(temp_path), str(works_path))
    for e in entries:
        raw_path = str(e.get("local_path") or "")
        if e["delete_local"] and raw_path:
            try:
                Path(raw_path).unlink()
            except OSError:
                pass
    plan["applied"] = True
    return plan
