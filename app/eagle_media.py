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
import hashlib
import mimetypes
import os
import re
import shutil
import sys
import time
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


def repair_item_name(item_id: str, *, data_dir: Any = None, library: Any = None) -> Dict[str, Any]:
    """修复历史条目「metadata.name 含 Windows 非法字符，Eagle 按名找不到文件」的问题。

    Eagle 保存媒体时会把 ``: / \\ * ? " < > |`` 去掉/替换成空格，但 ``metadata.json`` 的
    ``name`` 仍保留原始字符；Eagle 界面按原始 name 拼 ``<name>.<ext>`` 与
    ``<name>_thumbnail.png``，所以显示“找不到文件”。这里把 name 规范成与写盘一致的
    安全名（全角替换，与 ``safe_eagle_item_name`` 相同），同步重命名 jpg/缩略图。

    返回 ``{"ok": bool, "changed": bool, "old_name": str, "name": str, ...}``；
    仅修改该条目 ``.info`` 目录内文件，不触碰其它条目，可安全重复调用。
    """
    safe_id = validate_item_id(item_id)
    library_path = Path(library) if library else discover_library_path(data_dir=data_dir)
    if library_path is None or not library_path.is_dir():
        return {"ok": False, "changed": False, "reason": "eagle_library_not_found"}
    directory = _item_dir(library_path, safe_id)
    if directory is None:
        return {"ok": False, "changed": False, "reason": "eagle_item_not_found"}
    metadata = _read_metadata(directory)
    if not metadata:
        return {"ok": False, "changed": False, "reason": "metadata_missing"}
    old_name = str(metadata.get("name") or "").strip()
    files = _regular_files(directory)
    primaries = [p for p in files if not _is_thumb_name(p.name) and p.suffix.lower() in IMAGE_EXTS]
    thumbs = [p for p in files if _is_thumb_name(p.name) and p.suffix.lower() in IMAGE_EXTS]
    if not primaries and not thumbs:
        return {"ok": False, "changed": False, "reason": "no_media", "old_name": old_name}
    # 已经符合 Eagle 的按名查找规则（主图或缩略图文件名 = name）。
    primary_ok = any(p.stem == old_name for p in primaries)
    thumb_ok = any(
        (p.stem[: -len("_thumbnail")] if p.stem.lower().endswith("_thumbnail") else "") == old_name
        for p in thumbs
    )
    if old_name and (primary_ok or thumb_ok):
        return {"ok": True, "changed": False, "old_name": old_name, "name": old_name}

    try:
        es = _eagle_sync_module()
        safe_name = es.safe_eagle_item_name(old_name)
    except Exception:
        safe_name = ""
    if not safe_name or safe_name == old_name:
        # 兜底：直接采用磁盘上的实际主文件名（Eagle 已经做过一次去字符写盘）。
        if primaries:
            safe_name = primaries[0].stem
        elif thumbs:
            stem = thumbs[0].stem
            safe_name = stem[: -len("_thumbnail")] if stem.lower().endswith("_thumbnail") else stem
    if not safe_name:
        return {"ok": False, "changed": False, "reason": "cannot_derive_name", "old_name": old_name}

    renamed: List[str] = []
    # 重命名主图/缩略图；若已存在同名目标文件且不是自己，则跳过该文件，避免覆盖用户数据。
    for path in primaries + thumbs:
        is_thumb = _is_thumb_name(path.name)
        suffix = path.suffix
        if is_thumb:
            stem = path.stem
            base = stem[: -len("_thumbnail")] if stem.lower().endswith("_thumbnail") else stem
            target_name = safe_name + "_thumbnail" + suffix
        else:
            base = path.stem
            target_name = safe_name + suffix
        if base == safe_name:
            continue
        target = path.with_name(target_name)
        if target.exists() and target.resolve() != path.resolve():
            return {"ok": False, "changed": False, "reason": "target_exists",
                    "old_name": old_name, "name": safe_name, "conflict": target.name}
        try:
            path.rename(target)
            renamed.append(path.name + " -> " + target.name)
        except OSError as exc:
            return {"ok": False, "changed": False, "reason": "rename_failed:" + str(exc)[:80],
                    "old_name": old_name, "name": safe_name}
    metadata["name"] = safe_name
    try:
        tmp = directory / "metadata.json.tmp"
        tmp.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(directory / "metadata.json")
    except OSError as exc:
        return {"ok": False, "changed": False, "reason": "metadata_write_failed:" + str(exc)[:80],
                "old_name": old_name, "name": safe_name, "renamed": renamed}
    # Eagle 进程内缓存了旧 name（thumbnail API 仍按旧名拼路径，直到重启才重读 metadata）；
    # 通过官方 API 同步新 name，界面和缩略图立即生效。失败不影响磁盘修复结果。
    eagle_synced = False
    eagle_error = ""
    try:
        _eagle_item_update({"id": safe_id, "name": safe_name})
        eagle_synced = True
    except EagleMediaError as exc:
        eagle_error = str(exc)
    return {"ok": True, "changed": True, "old_name": old_name, "name": safe_name,
            "renamed": renamed, "eagle_synced": eagle_synced, "eagle_error": eagle_error}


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


_LOCAL_FALLBACK_EXTS = ("jpg", "jpeg", "png", "webp", "gif")


def local_fallback_media(item_id: str, kind: str = "thumb", *, data_dir: Any = None) -> Optional[Path]:
    """Eagle 媒体被回收站/重复清理移除时，按 eagle_item_id 找回本地爬虫缓存图。

    用户在 Eagle 中清理重复项后，部分工作引用的 Eagle 条目会进回收站或失去 .info；
    软件画廊仍应能显示这些作品，因此从 data/crawler/works/*.json 找到对应工作，
    再返回 data/images/crawler/<artist>/<work.key>.<ext>。只读、不修改 Eagle 库。
    """
    raw_id = str(item_id or "").strip()
    if not raw_id or not _ID_RE.match(raw_id):
        return None
    root = Path(data_dir) if data_dir is not None else Path(__file__).resolve().parent.parent / "data"
    root = root.resolve()
    works_dir = root / "crawler" / "works"
    if not works_dir.is_dir():
        return None
    images_root = (root / "images" / "crawler").resolve()
    for doc_path in sorted(works_dir.glob("*.json")):
        try:
            doc = json.loads(doc_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        works = doc.get("works") if isinstance(doc, dict) else None
        if not isinstance(works, list):
            continue
        artist_dir = doc_path.stem
        for work in works:
            if not isinstance(work, dict):
                continue
            if str(work.get("eagle_item_id") or "").strip() != raw_id:
                continue
            key = str(work.get("key") or "").strip()
            if not key or "/" in key or "\\" in key or ".." in key:
                continue
            for ext in _LOCAL_FALLBACK_EXTS:
                candidate = (images_root / artist_dir / (key + "." + ext)).resolve()
                try:
                    candidate.relative_to(images_root)
                except ValueError:
                    continue
                if candidate.is_file():
                    return candidate
    return None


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
    data_dir: Any = None,
    info_timeout: float = 25.0,
) -> Dict[str, Any]:
    """用 eagle_sync.build_item + add_from_path 把临时本地图片加入 Eagle。

    Eagle 的 ``item/add`` 会先返回条目 id、后异步把媒体文件写入 ``images/<id>.info``。
    爬虫上传的是临时下载图，若在落盘前就清理临时图，Eagle 会留下「找不到文件」的
    空壳条目。因此这里等 ``.info`` 目录真正出现媒体文件后才返回。
    同 id 的 live 空壳会先回收并清掉残留目录再重建；回收站残留先尝试恢复，
    恢复后媒体仍不可用则回收后重建。``reused=True`` 表示复用了原本就健康的条目。
    """
    folder_id = validate_folder_id(folder_id)
    image = Path(image_path)
    if not image.is_file():
        raise EagleMediaError(404, "crawler_image_missing", "待上传 Eagle 的本地图片不存在：%s" % image)
    try:
        es = _eagle_sync_module()
        library = discover_library_path(data_dir=data_dir)
        item_id = str(work.get("eagle_item_id") or "").strip() or None
        wanted = es.build_item(artist, work, folder_id=folder_id, item_id=item_id)
        target_id = str(wanted.get("id") or item_id or "")
        if not target_id:
            raise EagleMediaError(503, "eagle_unavailable", "Eagle 条目缺少有效 id。")

        # 1) 已存在且健康：直接复用（并确保归属目标文件夹）。
        live = _reuse_item_if_ready(target_id, folder_id, data_dir=data_dir, library=library)
        if live is not None:
            return {
                "item_id": target_id, "live": live, "wanted": wanted,
                "media_ready": True, "reused": True,
            }

        # 1b) 全库去重：Eagle 会在任意文件夹/未分类里按 URL/图片识别重复并弹窗阻塞。
        #     先按作品 URL 查询整库；命中健康旧条目时复用它，并把目标文件夹并入 folders。
        work_url = str(wanted.get("website") or work.get("url") or work.get("website") or "").strip()
        if work_url and _url_reuse_allowed(work):
            for found in find_eagle_items_by_url(work_url, timeout=6.0):
                found_id = str(found.get("id") or "").strip()
                if not found_id or found_id == target_id:
                    continue
                live_found = _reuse_item_if_ready(found_id, folder_id, data_dir=data_dir, library=library)
                if live_found is None:
                    continue
                # 目标 id 若之前失败留下空壳，顺手回收；不影响刚复用的旧条目。
                existing_target, _target_ok = _get_eagle_item_checked(target_id)
                if existing_target is not None and not _item_has_media(target_id, data_dir=data_dir, library=library):
                    _recycle_broken_item(target_id, data_dir)
                return {
                    "item_id": found_id, "live": live_found, "wanted": wanted,
                    "media_ready": True, "reused": True,
                }

        # 2) 处理已有的同 id 记录：live 空壳 → 回收；回收站条目 → 尝试恢复，媒体仍不可用则回收。
        existing, db_ok = _get_eagle_item_checked(target_id)
        if existing is not None:
            if existing.get("isDeleted"):
                try:
                    _eagle_item_update({"id": target_id, "isDeleted": False, "folders": [folder_id]})
                except EagleMediaError:
                    pass
                info_ok, _ = _wait_for_eagle_media_info(target_id, data_dir=data_dir, timeout=min(6.0, info_timeout))
                live = _reuse_item_if_ready(target_id, folder_id, data_dir=data_dir, library=library)
                if info_ok and live is not None:
                    return {
                        "item_id": target_id, "live": live, "wanted": wanted,
                        "media_ready": True, "reused": True,
                    }
            # live 空壳或恢复失败：回收并清残留目录，随后重建。
            _recycle_broken_item(target_id, data_dir)
        elif db_ok:
            # DB 里没有记录但磁盘有残留 .info（如上次失败/回收未清干净）：清掉避免 EEXIST。
            directory = _info_dir(target_id, data_dir)
            if directory is not None and directory.exists():
                _remove_item_info_dir(target_id, data_dir)

        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                live = es.add_from_path(image, wanted, timeout=timeout)
                result_id = str(live.get("id") or target_id)
                info_ok, info_path = _wait_for_eagle_media_info(
                    result_id, data_dir=data_dir, timeout=info_timeout,
                )
                if info_ok and _item_has_media(result_id, data_dir=data_dir, library=library):
                    return {
                        "item_id": result_id, "live": live, "wanted": wanted,
                        "media_ready": True, "reused": False,
                    }
                last_error = EagleMediaError(
                    503, "eagle_media_not_ready",
                    "Eagle 条目已创建（%s），但媒体文件未在 %.0f 秒内落盘（%s）" % (
                        result_id, info_timeout, info_path,
                    ),
                )
            except Exception as exc:  # EagleError / EagleMediaError / 其它
                last_error = exc
                result_id = target_id

            # 本次尝试后仍不可用：若 DB 已是健康条目则复用；否则回收空壳并清目录再试一次。
            live = _reuse_item_if_ready(target_id, folder_id, data_dir=data_dir, library=library)
            if live is not None:
                return {
                    "item_id": target_id, "live": live, "wanted": wanted,
                    "media_ready": True, "reused": True,
                }
            leftover, db_ok = _get_eagle_item_checked(target_id)
            if leftover is not None:
                _recycle_broken_item(target_id, data_dir)
            elif db_ok:
                _remove_item_info_dir(target_id, data_dir)
        raise EagleMediaError(
            503, "eagle_unavailable",
            "Eagle 入库失败（%s）：%s" % (target_id, last_error or "媒体文件未落盘"),
        )
    except EagleMediaError:
        raise
    except Exception as exc:  # EagleError / 其它异常都转为明确中文入库错误
        raise EagleMediaError(503, "eagle_unavailable", "Eagle 入库失败：%s" % exc)


_MEDIA_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".mp4", ".mov", ".webm")


def _wait_for_eagle_media_info(
    item_id: str,
    *,
    data_dir: Any = None,
    timeout: float = 25.0,
    interval: float = 0.35,
) -> tuple:
    """等待 Eagle 把媒体文件写入 ``images/<id>.info``；返回 (是否就绪, info 路径)。"""
    item_id = str(item_id or "").strip()
    library = discover_library_path(data_dir)
    if not item_id or library is None:
        return True, ""
    info_dir = Path(library) / "images" / (item_id + ".info")
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        try:
            if info_dir.is_dir():
                for entry in info_dir.iterdir():
                    try:
                        if (
                            entry.is_file()
                            and entry.suffix.lower() in _MEDIA_SUFFIXES
                            and not _is_thumb_name(entry.name)
                            and entry.stat().st_size > 0
                        ):
                            return True, str(info_dir)
                    except OSError:
                        continue
        except OSError:
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False, str(info_dir)
        time.sleep(min(interval, remaining))


def _protect_file(data_dir: Any = None) -> Optional[Path]:
    if not data_dir:
        return None
    try:
        return Path(data_dir) / "eagle_crawler_protect.json"
    except TypeError:
        return None


def _write_protect_ids(data_dir: Any, ids: Iterable[str], ttl: float = 1800.0) -> None:
    """记录本轮爬虫可能新增的 Eagle 条目，防止并发 Eagle 同步把未保存作品的条目当孤儿回收。

    同步脚本会跳过保护名单；TTL 过后若条目仍在根内且不属于任何期望作品，才会被回收。
    文件写失败不影响入库。
    """
    path = _protect_file(data_dir)
    if path is None:
        return
    clean = sorted({str(i).strip() for i in ids if str(i).strip()})
    payload = {"ids": clean, "until": time.time() + float(ttl)}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _canonical_work_url(work_or_url: Any) -> str:
    """规范化作品所属页面 URL，用于复用 Eagle 里已有的同作品条目。"""
    raw = work_or_url if isinstance(work_or_url, str) else ""
    if not raw and isinstance(work_or_url, dict):
        for key in ("url", "website", "post_url", "web_url", "page_url"):
            val = work_or_url.get(key)
            if isinstance(val, str) and val.strip():
                raw = val.strip()
                break
    raw = str(raw or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    if not parts.scheme or not parts.netloc:
        return ""
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host in ("twitter.com", "mobile.twitter.com"):
        host = "x.com"
    path = parts.path.rstrip("/").lower()
    # X：/handle/status/<id>、/i/status/<id>、/handle/status/<id>/photo/1 统一成 x.com/status/<id>。
    if host == "x.com":
        match = re.search(r"/status(?:es)?/(\d+)", path)
        if match:
            return "x.com/status/" + match.group(1)
    if host in ("pixiv.net", "www.pixiv.net"):
        match = re.search(r"/artworks/(\d+)", path)
        if match:
            return "pixiv.net/artworks/" + match.group(1)
    return host + path


def _url_reuse_allowed(work: Any) -> bool:
    """只有作品页 URL 唯一对应单件作品时才允许按 URL 复用。

    Pixiv / ArtStation 多页作品的每一页 key 以 ``_pN`` 结尾、共用同一个作品页 URL；
    若按 URL 复用会把 p1/p2… 全部指向 p0 的 Eagle 条目，造成丢页。
    """
    if not isinstance(work, dict):
        return True
    key = str(work.get("key") or work.get("work_id") or "").strip()
    return re.search(r"_p\d+$", key) is None


def find_eagle_items_by_url(url: Any, *, timeout: float = 8.0, limit: int = 20) -> List[Dict[str, Any]]:
    """按作品页面 URL 在整个 Eagle 库中查找已有条目（不限于目标文件夹）。

    Eagle 的重复检测是全库的：如果别的文件夹/未分类里已有同一 URL 的条目（例如用户
    原生导入的旧图），再 ``item/add`` 会弹出「重复添加提示」并一直等待人工选择，导致入库超时。
    这里先用官方 ``/api/item/list?url=`` 查询（实测大小写不敏感），命中则复用旧条目。
    """
    raw = str(url or "").strip()
    if not raw:
        return []
    query = urllib.parse.urlencode({"url": raw, "limit": max(1, int(limit))})
    try:
        data = _eagle_request_json("GET", "/api/item/list?" + query, timeout=timeout)
    except EagleMediaError:
        return []
    if isinstance(data, dict):
        items = data.get("data") if isinstance(data.get("data"), list) else []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    out: List[Dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict) and not item.get("isDeleted"):
            out.append(item)
    return out


def _info_dir(item_id: str, data_dir: Any = None) -> Optional[Path]:
    library = discover_library_path(data_dir=data_dir)
    if library is None:
        return None
    return Path(library) / "images" / (str(item_id) + ".info")


def _remove_item_info_dir(item_id: str, data_dir: Any = None) -> None:
    """仅当 Eagle 条目已回收/不存在时清理残留 .info 目录，避免再次 item/add 时 EEXIST。"""
    directory = _info_dir(item_id, data_dir)
    if directory is None:
        return
    try:
        if directory.exists():
            shutil.rmtree(directory)
    except OSError:
        pass


def _wait_info_dir_gone(item_id: str, data_dir: Any = None, timeout: float = 4.0, interval: float = 0.25) -> None:
    directory = _info_dir(item_id, data_dir)
    if directory is None:
        return
    deadline = time.monotonic() + max(0.0, float(timeout))
    while directory.exists() and time.monotonic() < deadline:
        time.sleep(min(interval, max(0.02, deadline - time.monotonic())))


def _item_has_media(item_id: str, data_dir: Any = None, library: Any = None) -> bool:
    try:
        resolve_media_file(item_id, "original", data_dir=data_dir, library=library)
        return True
    except EagleMediaError:
        return False


def _sha256_file(path: Any) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _get_eagle_item_any(item_id: str, *, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    """读取 Eagle 条目（含回收站）；不存在/读取失败返回 None。"""
    item, _ok = _get_eagle_item_checked(item_id, timeout=timeout)
    return item


def _get_eagle_item_checked(item_id: str, *, timeout: float = 8.0) -> tuple:
    """读取 Eagle 条目（含回收站），返回 (item, api_ok)。api_ok=False 表示查询失败，不可据此删除本地媒体。"""
    try:
        data = _eagle_request_json(
            "POST", "/api/v2/item/get",
            # 注意：Eagle v2 的 item/get 用单数 ``id``；传 ``ids: [长id]`` 时
            # 对 full_... 这类超长 id 会返回空数据，导致误判「DB 无条目」。
            {"id": str(item_id)},
            timeout=timeout,
        )
    except EagleMediaError:
        return None, False
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = [x for x in data if isinstance(x, dict)]
    elif isinstance(data, dict):
        if isinstance(data.get("data"), list):
            items = [x for x in data["data"] if isinstance(x, dict)]
        elif data.get("id"):
            items = [data]
    for item in items:
        if str(item.get("id")) == str(item_id):
            return item, True
    return None, True


def _eagle_item_update(payload: Dict[str, Any], *, timeout: float = 12.0) -> None:
    _eagle_request_json("POST", "/api/v2/item/update", payload, timeout=timeout)


def _recycle_broken_item(item_id: str, data_dir: Any = None, *, timeout: float = 4.0) -> None:
    """回收损坏/空壳条目并清理残留 .info；只在确认要重建时调用。"""
    try:
        _eagle_item_update({"id": str(item_id), "isDeleted": True})
    except EagleMediaError:
        pass
    # 只有确认条目已进回收站（或 DB 中已不存在）才删本地媒体；查询/回收失败时保留文件，
    # 宁可下次重建报 EEXIST，也不能删掉 Eagle 里仍在使用中的条目媒体。
    item, api_ok = _get_eagle_item_checked(item_id)
    if api_ok and (item is None or item.get("isDeleted")):
        _wait_info_dir_gone(item_id, data_dir, timeout=timeout)
        _remove_item_info_dir(item_id, data_dir)


def _reuse_item_if_ready(
    item_id: str, folder_id: str, data_dir: Any = None, library: Any = None,
) -> Optional[Dict[str, Any]]:
    item = _get_eagle_item_any(item_id)
    if item is None or item.get("isDeleted"):
        return None
    if not _item_has_media(item_id, data_dir=data_dir, library=library):
        # DB 显示 live、但 metadata.json 可能滞后（例如 isDeleted 仍为 true 或 folders 未同步）。
        # 此时用 item/update 触发 Eagle 重写 metadata；媒体文件若本就不存在则仍会失败。
        try:
            _eagle_item_update({"id": str(item_id), "isDeleted": False, "folders": [folder_id]})
        except EagleMediaError:
            return None
        if not _item_has_media(item_id, data_dir=data_dir, library=library):
            return None
        # 更新后 API 返回最新条目；媒体文件已就绪即视为可复用。
        return _get_eagle_item_any(item_id) or item
    folders = [str(f) for f in (item.get("folders") or [])]
    if folder_id not in folders:
        try:
            _eagle_item_update({"id": str(item_id), "folders": [folder_id]})
        except EagleMediaError:
            pass
    return item


def upload_crawler_works(
    artist: Dict[str, Any],
    works: Iterable[Dict[str, Any]],
    media_dir: Any,
    *,
    folder_id: str,
    base_url: str,
    data_dir: Any = None,
    timeout: float = 60.0,
    best_effort: bool = False,
    errors_out: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """上传本次抓取的本地图片到 Eagle，把 work 改写为 Eagle 绝对媒体 URL。

    幂等与自愈：
    - work 已带 eagle_item_id 且媒体文件就绪：直接复用；
    - 目标文件夹内已有同作品页面 URL 且媒体正常的条目（如 Eagle 原生旧条目）：复用该条目，
      不再新建重复副本；
    - 同 id 条目是 live 空壳（.info 缺失）或回收站残留：回收/清理残留目录后重新入库；
    - 每件都等 .info 真正落盘；任一件失败时**不再把本轮已成功加入的图送进 Eagle 回收站**
      （旧行为会导致「卡住后整批图进回收站」且下次重建容易重复），而是保留已成功的条目，
      由调用方决定是否继续/稍后重试。
    - best_effort=True 时单件失败只记录到 errors_out 并保留该 work 的本地缓存，继续处理
      其余作品；默认 False 时遇到失败抛异常（已成功的条目仍保留，不回收）。
    """
    if not str(folder_id or "").strip():
        raise EagleMediaError(400, "eagle_folder_missing", "该画师尚未关联 Eagle 文件夹（eagle_folder_id）；爬虫图片不再保存到本地，请先关联 Eagle 文件夹。")
    work_list = [dict(w) if isinstance(w, dict) else {} for w in works]
    library = discover_library_path(data_dir=data_dir)
    es = _eagle_sync_module()
    expected_ids: List[str] = []
    for work in work_list:
        try:
            wanted = es.build_item(
                artist, work, folder_id=folder_id,
                item_id=str(work.get("eagle_item_id") or "").strip() or None,
            )
            expected_ids.append(str(wanted.get("id") or ""))
        except Exception:
            continue
    _write_protect_ids(data_dir, expected_ids)

    # 目标文件夹里已有的健康条目（按作品页面 URL 建索引；兼容 Eagle 原生旧条目）。
    by_url: Dict[str, Dict[str, Any]] = {}
    try:
        folder_items = list_folder_items(folder_id, base_url=None, timeout=8.0)
    except EagleMediaError:
        folder_items = []
    for item in folder_items:
        iid = str(item.get("id") or "").strip()
        if not iid or item.get("isDeleted"):
            continue
        url_key = _canonical_work_url(item)
        if url_key and _item_has_media(iid, data_dir=data_dir, library=library):
            by_url.setdefault(url_key, item)

    # 有些 Eagle 历史条目没有 URL（例如早期导入的 10710834_Novelance_87581252_p0_夜），
    # Eagle 仍会按图片内容判定重复并弹「重复添加提示」阻塞入库。这里按本地缓存文件
    # 与文件夹内健康条目的 (size, SHA-256) 再做一次内容级去重，命中即复用旧条目。
    local_sizes: Dict[int, List[Tuple[Tuple[str, str], Dict[str, Any]]]] = {}
    for work in work_list:
        p = local_work_path(work, media_dir)
        if p is None or not p.is_file():
            continue
        try:
            sz = p.stat().st_size
        except OSError:
            continue
        local_sizes.setdefault(sz, []).append(((_canonical_work_url(work), str(work.get("key") or "")), work))
    by_fingerprint: Dict[str, Dict[str, Any]] = {}
    if local_sizes:
        for item in folder_items:
            iid = str(item.get("id") or "").strip()
            if not iid or item.get("isDeleted"):
                continue
            try:
                mf = resolve_media_file(iid, "original", data_dir=data_dir, library=library)
                sz = mf.path.stat().st_size
            except (EagleMediaError, OSError):
                continue
            if sz not in local_sizes:
                continue
            try:
                digest = _sha256_file(mf.path)
            except OSError:
                continue
            by_fingerprint.setdefault(digest, item)

    uploads = 0
    out: List[Dict[str, Any]] = []
    local_errors: List[str] = []
    for work in work_list:
        try:
            existing_id = str(work.get("eagle_item_id") or "").strip()
            current_image = str(work.get("image") or "")
            if existing_id and current_image.startswith(("http://", "https://")):
                if _item_has_media(existing_id, data_dir=data_dir, library=library) or not library:
                    out.append(work)
                    continue

            url_key = _canonical_work_url(work)
            # 先检查该作品的确定性 id 是否已健康；健康则交给 add_local_work_to_eagle
            # 直接复用。Pixiv/ArtStation 多页作品共用作品页 URL，绝不能按 URL 预匹配，
            # 否则 p1/p2… 会被折叠到 p0 的 Eggle 条目上（丢页）。
            try:
                target_id_pre = str(es.build_item(artist, work, folder_id=folder_id).get("id") or "")
            except Exception:
                target_id_pre = ""
            same_id_ready = bool(target_id_pre) and _item_has_media(
                target_id_pre, data_dir=data_dir, library=library,
            )
            matched = None
            if not same_id_ready:
                local_path = local_work_path(work, media_dir)
                if local_path is not None and local_path.is_file():
                    try:
                        matched = by_fingerprint.get(_sha256_file(local_path))
                    except OSError:
                        matched = None
                if matched is None and _url_reuse_allowed(work):
                    matched = by_url.get(url_key) if url_key else None
            if matched is not None and str(matched.get("id") or "") != existing_id:
                # 已有同作品的健康条目：复用它（例如 Eagle 里原本就存在的旧条目），避免重复弹窗。
                reused_id = str(matched.get("id"))
                if existing_id:
                    # 旧 id 可能是本轮之前抓取失败留下的空壳，顺手清理。
                    old = _get_eagle_item_any(existing_id)
                    if old is not None and old.get("isDeleted"):
                        _recycle_broken_item(existing_id, data_dir)
                    elif old is not None and not _item_has_media(existing_id, data_dir=data_dir, library=library):
                        _recycle_broken_item(existing_id, data_dir)
                updated = dict(work)
                updated["eagle_item_id"] = reused_id
                updated["image"] = media_url(reused_id, "original", base_url)
                thumb_kind = "thumb" if has_thumbnail(reused_id, data_dir=data_dir) else "original"
                updated["thumb"] = media_url(reused_id, thumb_kind, base_url)
                out.append(updated)
                continue

            path = local_work_path(work, media_dir)
            if path is None:
                raise EagleMediaError(404, "crawler_image_missing", "爬虫作品缺少可上传的本地图片：%s" % (work.get("title") or work.get("key") or "?"))
            result = add_local_work_to_eagle(
                artist, work, path, folder_id, timeout=timeout, data_dir=data_dir,
            )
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
            if url_key:
                by_url.setdefault(url_key, {"id": item_id, "url": url_key})
            try:
                if path is not None and path.is_file():
                    by_fingerprint.setdefault(_sha256_file(path), {"id": item_id})
            except OSError:
                pass
        except Exception as exc:  # noqa: BLE001 - 单件失败保留已成功条目与本地缓存
            msg = "Eagle 入库失败（%s）：%s" % (
                str(work.get("title") or work.get("key") or "?")[:40], exc,
            )
            local_errors.append(msg)
            if errors_out is not None:
                errors_out.append(msg)
            if best_effort:
                out.append(work)
                continue
            raise
    return out


def _folder_children(node: Any) -> List[Dict[str, Any]]:
    if not isinstance(node, dict):
        return []
    return [child for child in (node.get("children") or []) if isinstance(child, dict)]


def _walk_folder_nodes(roots: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    stack = [node for node in (roots or []) if isinstance(node, dict)] if isinstance(roots, list) else []
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(_folder_children(node))
    return out


def _create_eagle_folder(name: str, parent_id: Optional[str], description: str, icon_color: str, *, base_url: Optional[str], timeout: float) -> str:
    payload: Dict[str, Any] = {"name": name}
    if parent_id:
        payload["parent"] = str(parent_id)
    if description:
        payload["description"] = description
    if icon_color:
        payload["iconColor"] = icon_color
    data = _eagle_request_json("POST", "/api/v2/folder/create", payload, base_url=base_url, timeout=timeout)
    if isinstance(data, str) and data.strip():
        return data.strip()
    if isinstance(data, dict):
        for key in ("id", "folderId", "folder_id"):
            value = str(data.get(key) or "").strip()
            if value:
                return value
        nested = data.get("data")
        if isinstance(nested, dict):
            for key in ("id", "folderId", "folder_id"):
                value = str(nested.get(key) or "").strip()
                if value:
                    return value
    raise EagleMediaError(503, "eagle_unavailable", "Eagle 新建文件夹成功但未返回有效 id：%s" % name)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def ensure_artist_folder(
    artist: Dict[str, Any],
    data_dir: Any,
    *,
    artist_id: str = "",
    base_url: Optional[str] = None,
    timeout: float = 8.0,
) -> str:
    """确保画师在 Eagle 的 ``画师收集器/<主分类>/<画师名>`` 文件夹存在并返回 id。

    优先复用 ``artist.eagle_folder_id`` 或 ``eagle_state.json`` 中既有映射；缺失时在
    Eagle 中按 ``eagle_sync`` 的目录约定创建（根 → 主分类 → 画师），并把新映射写回
    state。这样 X/Pixiv 的 Chrome 抓取不再要求用户先手工关联文件夹。
    """
    if not data_dir:
        raise EagleMediaError(503, "eagle_unavailable", "未配置数据目录，无法解析 Eagle 画师文件夹。")
    artist = artist if isinstance(artist, dict) else {}
    artist_id = str(artist_id or artist.get("id") or "").strip()
    if not artist_id:
        raise EagleMediaError(400, "invalid_artist", "缺少画师 id，无法解析 Eagle 文件夹。")
    state_path = Path(data_dir) / "eagle_state.json"
    try:
        state = _read_json_file(state_path)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}

    roots = _eagle_request_json("GET", "/api/folder/list", base_url=base_url, timeout=timeout)
    nodes = _walk_folder_nodes(roots)
    by_id = {str(node.get("id") or ""): node for node in nodes if node.get("id")}

    # 1) 已有绑定（artist 字段 / state 映射）且节点真实存在 → 直接复用。
    mapping: Optional[Dict[str, Any]] = None
    for entry in state.get("folders") or []:
        if isinstance(entry, dict) and str(entry.get("artist_id") or "") == artist_id:
            mapping = entry
            if str(entry.get("id") or "") in by_id:
                return str(entry.get("id"))
    bound_id = str(artist.get("eagle_folder_id") or "").strip()
    if bound_id and bound_id in by_id:
        return bound_id

    es: Any = None
    try:
        es = _eagle_sync_module()
    except Exception:
        es = None
    category_desc = getattr(es, "CATEGORY_DESCRIPTIONS", {}) if es is not None else {}
    category_icons = getattr(es, "CATEGORY_ICON_COLORS", {}) if es is not None else {}
    root_name = str(state.get("root_folder") or getattr(es, "ROOT_FOLDER_NAME", "画师收集器") or "画师收集器")
    root_id = str(state.get("root_folder_id") or "").strip()
    root_node = by_id.get(root_id) if root_id else None
    if root_node is None:
        root_node = next((node for node in nodes if str(node.get("id") or "") == root_id), None)
    if root_node is None:
        root_node = next((node for node in nodes if str(node.get("name") or "").strip() == root_name), None)
    if root_node is None:
        root_id = _create_eagle_folder(
            root_name, None,
            str(getattr(es, "ROOT_DESCRIPTION", "") or "画师收集器 · 画师档案") if es is not None else "画师收集器 · 画师档案",
            "blue", base_url=base_url, timeout=timeout,
        )
        root_node = {"id": root_id, "name": root_name, "children": []}
    else:
        root_id = str(root_node.get("id") or "")

    # 2) 主分类：只允许既有的 Eagle 归档分类，未知值归入「未分类」。
    allowed = set(category_desc.keys()) | {"未分类"}
    category = str(artist.get("main_tag") or artist.get("category") or "未分类").strip() or "未分类"
    if category not in allowed:
        category = "未分类"
    category_node = next(
        (node for node in _folder_children(root_node) if str(node.get("name") or "").strip() == category),
        None,
    )
    if category_node is None:
        category_id = _create_eagle_folder(
            category, root_id,
            str(category_desc.get(category) or ("画师收集器 · %s" % category)),
            str(category_icons.get(category) or "blue"),
            base_url=base_url, timeout=timeout,
        )
        category_node = {"id": category_id, "name": category, "children": []}
    category_id = str(category_node.get("id") or "")

    # 3) 画师夹：分类下同名复用，否则创建。
    artist_name = str(artist.get("name") or "").strip() or artist_id
    artist_node = next(
        (node for node in _folder_children(category_node) if str(node.get("name") or "").strip() == artist_name),
        None,
    )
    if artist_node is None and mapping is not None:
        mapping_id = str(mapping.get("id") or "")
        if mapping_id in by_id:
            return mapping_id
    if artist_node is None:
        folder_id = _create_eagle_folder(
            artist_name, category_id,
            "画师收集器 · %s · %s" % (category, artist_name),
            "blue", base_url=base_url, timeout=timeout,
        )
    else:
        folder_id = str(artist_node.get("id") or "")

    # 4) 回写 state 映射（保留其它画师条目；同步时 eagle_sync 会沿用该夹）。
    folders = [
        dict(entry) for entry in (state.get("folders") or [])
        if isinstance(entry, dict) and str(entry.get("artist_id") or "") != artist_id
    ]
    previous_count = int(mapping.get("count") or 0) if mapping is not None else 0
    folders.append({
        "id": folder_id,
        "name": "%s/%s" % (category, artist_name),
        "count": previous_count,
        "artist_id": artist_id,
        "category": category,
        "external": False,
        "in_root": True,
    })
    state["folders"] = folders
    state["root_folder"] = root_name
    state["root_folder_id"] = root_id
    try:
        _atomic_write_json(state_path, state)
    except OSError as exc:
        raise EagleMediaError(503, "eagle_state_write_failed", "Eagle 文件夹已创建（%s），但写入 eagle_state.json 失败：%s" % (folder_id, exc))
    return folder_id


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
