#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""作品本地媒体修复：检测失效/损坏的图片或 WebM，并按原图地址重新下载。

公共入口::

    repair_images(data_dir=None, artist_id=None, dry_run=False, media_dir=None)

扫描范围：
* ``<data_dir>/crawler/works/*.json`` 中的 ``image`` / ``thumb`` 本地文件（完整作品）；
* ``<data_dir>/curated/artists.json`` 与 ``<data_dir>/imported/artists.json`` 中每位画师
  ``representative_works[].image`` / ``thumb`` 指向的本地作品预览媒体（同一路径跨文件
  只计一次；不含头像、未引用的孤立图片或旧版 pixiv/xhs 残留目录）。

缺失、0 字节、过小、PIL 解码失败、非图片、损坏的视频会被记录为 broken；
非 dry-run 时按作品的 ``original_url`` 重新下载（复用 crawler 的下载、重试、
Referer/Cookie、大小上限与 WebM 转码/校验），先写入同目录临时目录校验通过后
再 ``os.replace`` 原子替换目标文件。需要更新索引（例如把旧的 mp4 修复为
webm，或作品预览的 image/thumb 路径）时，先用 ``.bak`` 备份原索引，再原子写回。

范围说明：Eagle 导入时会把媒体复制到自己的 Eagle Library，条目并不引用这里的
本地预览文件；因此 Eagle Library 内的副本/缩略图不会被本修复器扫描或回写。

不依赖真实网络/Eagle/真实 data 才能运行；测试可 monkeypatch
``crawler._download_candidate`` 或传入 ``downloader=``。
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import tempfile
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

try:  # server.py 通常把 app/ 加入 sys.path 后 `import crawler`
    import crawler
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawler

try:
    from PIL import Image as _PILImage
except Exception:  # pragma: no cover - 无 Pillow 时走纯魔数/尺寸兜底
    _PILImage = None

try:
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover
    from app import crawler_auth as _crawler_auth


_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = _ROOT / "data"

# 检测阈值故意低于 crawler 下载时使用的 5KB：本地已有图片可能来自导入器或
# 早期版本，个别有效小图（例如测试用的 64×64 PNG）不应被误判为损坏。
_MIN_IMAGE_BYTES = 64
_MIN_VIDEO_BYTES = 64

_IMAGE_ACCEPT = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
_VIDEO_ACCEPT = crawler._TW_VIDEO_DOWNLOAD_HEADERS.get("Accept", "video/webm,video/*;q=0.9,*/*;q=0.8")

_VIDEO_EXTS = set(getattr(crawler, "_VIDEO_EXTS", {"webm", "mp4", "mov", "mkv", "m4v"}))
_MEDIA_EXTS = set(getattr(crawler, "_MEDIA_EXTS", set()) or set()) | _VIDEO_EXTS | {"jpg", "jpeg", "png", "gif", "webp", "avif", "bmp"}

_SITE_REFERERS = {
    "artstation": "https://www.artstation.com/",
    "bilibili": "https://www.bilibili.com/",
    "mihuashi": "https://www.mihuashi.com/",
    "weibo": "https://weibo.com/",
    "xiaohongshu": "https://www.xiaohongshu.com/",
    "gelbooru": "https://gelbooru.com/",
    "twitter": "https://x.com/",
    "pixiv": "https://www.pixiv.net/",
}
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _brief_exc(exc: BaseException, limit: int = 160) -> str:
    text = str(exc) or exc.__class__.__name__
    return text[:limit]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".repair-bak-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        tmp_name = ""
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _atomic_write_json(path: Path, payload: Any) -> None:
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write_bytes(path, data)


def _is_http_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _url_host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(str(url or "")).hostname or "").casefold()
    except ValueError:
        return ""


def _url_suffix(url: str) -> str:
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
    except ValueError:
        return ""
    suffix = os.path.splitext(urllib.parse.unquote(path))[1].lstrip(".").casefold()
    if suffix == "jpeg":
        suffix = "jpg"
    return suffix


def _looks_video_url(url: Any) -> bool:
    suffix = _url_suffix(str(url or ""))
    return suffix in _VIDEO_EXTS or suffix in {"gif", "flv", "ts", "avi"} and suffix in getattr(crawler, "_VIDEO_SOURCE_EXTS", set())


def _host_is(url: str, *domains: str) -> bool:
    host = _url_host(url)
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _infer_platform(work: Mapping[str, Any], url: str) -> str:
    source = str(work.get("source") or "").strip().casefold()
    if source in _SITE_REFERERS or source == "pixiv":
        return source
    if _host_is(url, "pixiv.net", "pximg.net"):
        return "pixiv"
    if _host_is(url, "twimg.com", "twitter.com", "x.com", "fxtwitter.com", "fixupx.com"):
        return "twitter"
    if _host_is(url, "gelbooru.com"):
        return "gelbooru"
    if _host_is(url, "weibo.com", "weibo.cn", "sinaimg.cn"):
        return "weibo"
    if _host_is(url, "artstation.com", "artstation.media"):
        return "artstation"
    if _host_is(url, "bilibili.com", "hdslb.com", "biliimg.com"):
        return "bilibili"
    if _host_is(url, "mihuashi.com", "mihuashi.cn"):
        return "mihuashi"
    if _host_is(url, "xiaohongshu.com", "xhscdn.com"):
        return "xiaohongshu"
    return source or ""


def _normalise_platform(source: str) -> str:
    key = str(source or "").strip().casefold()
    return {"x": "twitter", "twitter/x": "twitter", "xhs": "xiaohongshu", "art": "artstation"}.get(key, key)


# ---------------------------------------------------------------------------
# 本地媒体检测
# ---------------------------------------------------------------------------
def _read_head(path: Path, size: int = crawler._HTML_HEAD_BYTES) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


def _sniff_image(data: bytes) -> str:
    """与 crawler._sniff_image 一致，额外兼容被调用方替换的情况。"""
    try:
        sniffed = crawler._sniff_image(data)
        if sniffed:
            return sniffed
    except Exception:
        pass
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "avif"
    if data[:2] == b"BM":
        return "bmp"
    return ""


def _jpeg_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    n = len(data)
    i = 2
    while i + 4 <= n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:  # Start of Scan：之后是压缩数据，不再有 SOF
            break
        if i + 2 > n:
            break
        seg_len = int.from_bytes(data[i : i + 2], "big")
        if seg_len < 2 or i + seg_len > n:
            break
        if (marker & 0xF0) == 0xC0 and marker not in (0xC4, 0xC8, 0xCC):
            if seg_len >= 7:
                height = int.from_bytes(data[i + 3 : i + 5], "big")
                width = int.from_bytes(data[i + 5 : i + 7], "big")
                return width, height
            return None
        i += seg_len
    return None


def _webp_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return width, height
    if chunk == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
        return width, height
    return None


def _avif_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    """在 ISO BMFF 中查找 ispe 属性（AVIF 的像素尺寸）。"""
    start = 0
    while True:
        idx = data.find(b"ispe", start)
        if idx < 0:
            return None
        start = idx + 4
        if idx + 16 > len(data):
            continue
        width = int.from_bytes(data[idx + 8 : idx + 12], "big")
        height = int.from_bytes(data[idx + 12 : idx + 16], "big")
        if 0 < width < 100000 and 0 < height < 100000:
            return width, height


def _magic_dimensions(sniffed: str, data: bytes) -> Optional[tuple[int, int]]:
    if sniffed == "png" and len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if sniffed == "gif" and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if sniffed == "jpg":
        return _jpeg_dimensions(data)
    if sniffed == "webp":
        return _webp_dimensions(data)
    if sniffed == "bmp" and len(data) >= 26:
        width = int.from_bytes(data[18:22], "little", signed=True)
        height = int.from_bytes(data[22:26], "little", signed=True)
        return abs(width), abs(height)
    if sniffed == "avif":
        return _avif_dimensions(data)
    return None


def _inspect_image_file(path: Path, size: int) -> tuple[bool, str, dict[str, Any]]:
    """校验本地图片；有 Pillow 则真正解码，无 Pillow 时用魔数+尺寸兜底。"""
    try:
        head = _read_head(path)
    except OSError as exc:
        return False, "读取文件失败：%s" % _brief_exc(exc), {}
    if crawler._looks_like_non_image(head, ""):
        return False, "不是有效图片（疑似 HTML/文本）", {}
    if size < _MIN_IMAGE_BYTES:
        return False, "文件过小（%d 字节，需 ≥%d 字节）" % (size, _MIN_IMAGE_BYTES), {}

    if _PILImage is not None:
        try:
            with _PILImage.open(path) as image:
                image.verify()
            with _PILImage.open(path) as image:
                image.load()
                width, height = image.size
        except Exception as exc:  # noqa: BLE001 - PIL 对损坏图片会抛多种异常
            sniffed = _sniff_image(head)
            # Pillow 9 默认不含 AVIF 解码器：对结构可识别的 AVIF 退回魔数/尺寸校验，
            # 避免把有效 AVIF 误报为损坏。
            if sniffed == "avif":
                try:
                    data = path.read_bytes()
                except OSError as read_exc:
                    return False, "读取文件失败：%s" % _brief_exc(read_exc), {}
                dims = _magic_dimensions("avif", data)
                if dims is not None and dims[0] > 0 and dims[1] > 0:
                    return True, "", {"width": dims[0], "height": dims[1], "format": "avif", "decoder": "magic"}
                return False, "图片解码失败（AVIF 无法解析尺寸）：%s" % _brief_exc(exc), {}
            return False, "图片解码失败：%s" % _brief_exc(exc), {}
        if not width or not height or width * height < 4:
            return False, "图片尺寸过小（%s×%s）" % (width, height), {}
        return True, "", {"width": width, "height": height, "format": "pil"}

    # 没有 Pillow：魔数 + 尺寸兜底。
    try:
        data = path.read_bytes()
    except OSError as exc:
        return False, "读取文件失败：%s" % _brief_exc(exc), {}
    sniffed = _sniff_image(data[:4096])
    if not sniffed:
        return False, "不是有效图片（无法识别的文件格式）", {}
    dims = _magic_dimensions(sniffed, data)
    if sniffed == "avif" and dims is None:
        return True, "", {"width": 0, "height": 0, "format": "avif", "decoder": "magic"}
    if dims is None:
        return False, "图片解码失败（无法从文件头解析尺寸）", {}
    width, height = dims
    if width <= 0 or height <= 0 or width * height < 4:
        return False, "图片尺寸过小（%s×%s）" % (width, height), {}
    return True, "", {"width": width, "height": height, "format": sniffed, "decoder": "magic"}


def _probe_ffprobe_video(path: Path) -> Optional[bool]:
    """ffprobe 可用时返回是否含可解码视频流；不可用或无法启动时返回 None。"""
    probe = None
    try:
        probe = crawler._find_ffprobe()
    except Exception:
        probe = None
    if not probe:
        return None
    cmd = [
        probe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height",
        "-of", "default=noprint_wrappers=1:nokey=0", str(path),
    ]
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
        "timeout": 25,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(cmd, **kwargs)
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = (completed.stdout or b"").decode("utf-8", "replace")
    return completed.returncode == 0 and "codec_name=" in output


def _inspect_video_file(path: Path, size: int) -> tuple[bool, str, dict[str, Any]]:
    try:
        head = _read_head(path)
    except OSError as exc:
        return False, "读取文件失败：%s" % _brief_exc(exc), {}
    if size < max(_MIN_VIDEO_BYTES, getattr(crawler, "_VIDEO_MIN_BYTES", 512)):
        return False, "视频过小（%d 字节，需 ≥%d 字节）" % (size, max(_MIN_VIDEO_BYTES, getattr(crawler, "_VIDEO_MIN_BYTES", 512))), {}
    if crawler._looks_like_non_image(head, ""):
        return False, "不是有效视频（疑似 HTML/文本）", {}
    sniffed = ""
    try:
        sniffed = crawler._sniff_video(head)
    except Exception:
        sniffed = ""
    if not sniffed:
        return False, "不是有效视频（无法识别的容器格式）", {}
    if sniffed == "webm":
        if not crawler._webm_file_ok(path):
            return False, "WebM 校验失败（文件不完整、缺少 webm DocType 或损坏）", {}
        probe = _probe_ffprobe_video(path)
        if probe is False:
            return False, "WebM 解码校验失败（无法读取视频流）", {}
        return True, "", {"format": "webm", "decoder": "ffprobe" if probe is True else "magic"}
    # 旧数据里可能残留 mp4/mov 等；有 ffprobe 时确认可解码，否则按魔数接受。
    probe = _probe_ffprobe_video(path)
    if probe is False:
        return False, "视频解码校验失败（%s 文件损坏或无法读取视频流）" % sniffed, {}
    return True, "", {"format": sniffed, "decoder": "ffprobe" if probe is True else "magic"}


def _inspect_media(path: Path, video_hint: bool = False) -> tuple[bool, str, dict[str, Any]]:
    """返回 (healthy, reason, meta)；不抛出文件系统异常。"""
    try:
        stat_result = path.stat()
    except FileNotFoundError:
        return False, "文件缺失", {"missing": True}
    except OSError as exc:
        return False, "无法访问文件：%s" % _brief_exc(exc), {"missing": True}
    if not path.is_file():
        return False, "不是普通文件", {"missing": False}
    size = stat_result.st_size
    if size == 0:
        return False, "文件为 0 字节", {"size": 0, "missing": False}
    suffix = path.suffix.lstrip(".").casefold()
    try:
        head = _read_head(path)
        sniffed_video = crawler._sniff_video(head)
    except Exception:
        sniffed_video = ""
    is_video = bool(video_hint) or suffix in _VIDEO_EXTS or sniffed_video in _VIDEO_EXTS
    if is_video:
        healthy, reason, meta = _inspect_video_file(path, size)
    else:
        healthy, reason, meta = _inspect_image_file(path, size)
    meta = dict(meta or {})
    meta["size"] = size
    meta["video"] = is_video
    if healthy:
        meta.setdefault("width", 0)
        meta.setdefault("height", 0)
    return healthy, reason, meta


# ---------------------------------------------------------------------------
# 下载（复用 crawler 的 HTTP/Cookie/Referer/大小上限/转码实现）
# ---------------------------------------------------------------------------
def _build_download_headers(work: Mapping[str, Any], url: str, is_video: bool) -> dict[str, str]:
    accept = _VIDEO_ACCEPT if is_video else _IMAGE_ACCEPT
    platform = _infer_platform(work, url)
    headers: dict[str, str] = {"User-Agent": crawler._UA, "Accept": accept}
    referer = _SITE_REFERERS.get(platform)
    if referer:
        headers["Referer"] = referer

    if platform == "pixiv" or _host_is(url, "pixiv.net", "pximg.net"):
        base = dict(crawler._PIXIV_HEADERS)
        base["Accept"] = accept
        if is_video:
            base["Accept"] = _VIDEO_ACCEPT
        return crawler._pixiv_download_headers(base)

    if platform == "twitter" or _host_is(url, "twimg.com", "twitter.com", "x.com"):
        if is_video:
            return dict(crawler._TW_VIDEO_DOWNLOAD_HEADERS)
        return dict(crawler._TW_PHOTO_DOWNLOAD_HEADERS)

    if platform == "gelbooru" or _host_is(url, "gelbooru.com"):
        headers["Referer"] = crawler._GEL_BASE + "/"
        return headers

    if platform == "weibo" or _host_is(url, "weibo.com", "weibo.cn", "sinaimg.cn"):
        headers["Referer"] = "https://weibo.com/"
        # 微博 Cookie 仅发给微博主域，避免泄露给第三方图床。
        if _host_is(url, "weibo.com", "weibo.cn"):
            try:
                headers = _crawler_auth.get_headers("weibo", headers)
            except Exception:
                pass
        return headers

    # 其它来源如有登录态，只把对应平台 Cookie 注入该平台主域。
    auth_domains = {
        "twitter": ("x.com", "twitter.com"),
        "artstation": ("artstation.com",),
        "bilibili": ("bilibili.com",),
        "mihuashi": ("mihuashi.com", "mihuashi.cn"),
        "xiaohongshu": ("xiaohongshu.com",),
    }
    if platform in auth_domains and _host_is(url, *auth_domains[platform]):
        try:
            headers = _crawler_auth.get_headers(platform, headers)
        except Exception:
            pass
    return headers


def _make_client(url: str) -> Any:
    """本机 mock/测试地址不走代理；其它地址沿用 crawler 的自动代理探测。"""
    host = _url_host(url)
    proxies: Any = None if host in _LOCAL_HOSTS or host.startswith("127.") else "__auto__"
    try:
        return crawler._HttpClient(proxies=proxies)
    except TypeError:  # 测试用 stub 可能只接受无参构造
        return crawler._HttpClient()


def _candidate_for(work: Mapping[str, Any], url: str, target: Path, is_video: bool) -> dict[str, Any]:
    key = str(work.get("key") or "").strip()
    try:
        sanitised = crawler._safe_file_stem(key) if key else ""
    except Exception:
        sanitised = ""
    if not key or sanitised != target.stem:
        key = target.stem
    candidate: dict[str, Any] = {
        "key": key,
        "work_id": work.get("work_id") or work.get("id") or target.stem,
        "source": _normalise_platform(str(work.get("source") or _infer_platform(work, url) or "")),
        "title": work.get("title") or target.stem,
        "original_url": url,
        "_image_url": url,
        "_download_headers": _build_download_headers(work, url, is_video),
    }
    if is_video:
        candidate["is_video"] = True
        candidate["media_type"] = "video"
    return candidate


def _staging_dir_for(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".repair-tmp-", dir=str(target.parent)))


def _download_image_lenient(
    client: Any, candidate: Mapping[str, Any], staging: Path, stem: str
) -> tuple[Optional[str], str]:
    """修复专用的小图兜底下载。

    crawler._download_candidate 对正常抓取强制 ≥5KB，但修复本地索引时常只需下载
    一张很小的有效原图（例如 32x32 的 PNG 仅约 2KB）。这里沿用同一 client 与
    headers/大小上限，但对可被 PIL 解码的小图放行（最低 64 字节、4x4 像素）。
    """
    url = str(candidate.get("_image_url") or "").strip()
    if not url:
        return None, "缺少图片地址"
    headers = dict(candidate.get("_download_headers") or {})
    response: Any = None
    tmp_path: Optional[str] = None
    try:
        try:
            response = client.get(
                url,
                headers=headers,
                timeout=getattr(crawler, "_HTTP_TIMEOUT", (8, 30)),
                retries=0,
                stream=True,
            )
        except Exception as exc:  # noqa: BLE001
            return None, "网络错误：%s" % _brief_exc(exc)
        status = int(getattr(response, "status_code", 0) or 0)
        if status != 200:
            return None, "HTTP %d" % status
        content_type = str((response.headers or {}).get("Content-Type") or "").strip()
        ct_low = content_type.casefold()
        if ct_low.startswith(("text/", "application/json", "application/xml")) or "html" in ct_low:
            return None, "返回内容不是图片（Content-Type: %s）" % content_type
        fd, tmp_path = tempfile.mkstemp(prefix=".dl-lenient-", suffix=".part", dir=str(staging))
        total = 0
        head = b""
        max_bytes = int(getattr(crawler, "_IMAGE_MAX_BYTES", 64 * 1024 * 1024))
        head_limit = int(getattr(crawler, "_HTML_HEAD_BYTES", 4096))
        try:
            with os.fdopen(fd, "wb") as handle:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        return None, "图片超过大小上限（%dMB）" % (max_bytes // (1024 * 1024))
                    if len(head) < head_limit:
                        head += chunk[: head_limit - len(head)]
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception as exc:  # noqa: BLE001
            return None, "读取或写入临时图片失败：%s" % _brief_exc(exc)
        if total < _MIN_IMAGE_BYTES:
            return None, "文件过小（%d 字节，需 ≥%d 字节）" % (total, _MIN_IMAGE_BYTES)
        if crawler._looks_like_non_image(head, content_type):
            return None, "返回内容不是有效图片（疑似 HTML/文本）"
        ext = crawler._choose_extension(url, content_type, head)
        target = staging / ("%s.%s" % (stem, ext))
        os.replace(tmp_path, target)
        tmp_path = None
        return target.name, ""
    except Exception as exc:  # noqa: BLE001
        return None, _brief_exc(exc)
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _download_media(
    work: Mapping[str, Any],
    url: str,
    target: Path,
    is_video: bool,
    downloader: Optional[Callable[..., tuple[Optional[str], Optional[str]]]] = None,
    client_factory: Optional[Callable[[str], Any]] = None,
    force_image: bool = False,
) -> tuple[Optional[Path], str]:
    """下载到 target 同目录的临时目录并校验；成功返回临时文件路径，由调用方原子替换。"""
    staging = _staging_dir_for(target)
    try:
        candidate = _candidate_for(work, url, target, is_video)
        client = (client_factory or _make_client)(url)
        if force_image and downloader is None:
            # 画师档案的 preview 字段是展示用静帧：即使 original_url 以 .mp4 结尾，
            # 也不能交给 crawler 的视频管线（否则会把预览文件写成 .mp4/.webm）。
            # 直接走图片宽松下载（仍校验真实图片内容），并把按 URL 后缀选出的
            # 临时扩展名改回目标扩展名后再校验。
            stem = crawler._safe_file_stem(str(candidate.get("key") or target.stem))
            filename, error = _download_image_lenient(client, candidate, staging, stem)
            if filename:
                downloaded = staging / str(filename)
                if downloaded.suffix.lstrip(".").casefold() in _VIDEO_EXTS:
                    safe_name = crawler._safe_file_stem(target.stem) + target.suffix
                    os.replace(downloaded, staging / safe_name)
                    filename = safe_name
        else:
            if downloader is not None:
                fn = downloader
            else:
                fn = crawler._download_candidate
            try:
                filename, error = fn(client, candidate, staging)
            except TypeError:
                # 兼容测试中只接受 (candidate, dest_dir) 的 downloader stub？
                # 不静默重试网络下载；按失败处理避免重复副作用。
                raise
            if (
                not filename
                and downloader is None
                and not is_video
                and "图片过小" in str(error or "")
            ):
                # 小图兜底：保持 crawler 正常抓取的 5KB 下限不变，只在本修复器内接受
                # 可被验证的有效小图。
                stem = crawler._safe_file_stem(str(candidate.get("key") or target.stem))
                retry_name, retry_error = _download_image_lenient(client, candidate, staging, stem)
                if retry_name:
                    filename, error = retry_name, None
                else:
                    error = "%s；小图兜底失败：%s" % (str(error or "下载失败"), retry_error)
        if not filename:
            shutil.rmtree(staging, ignore_errors=True)
            return None, str(error or "下载失败")
        downloaded = staging / str(filename)
        if not downloaded.is_file():
            # 某些测试 stub 可能直接写回原目录并返回文件名。
            alt = target.parent / str(filename)
            if alt.is_file():
                downloaded = alt
            else:
                shutil.rmtree(staging, ignore_errors=True)
                return None, "下载器返回成功但未生成文件：%s" % filename
        healthy, reason, _meta = _inspect_media(downloaded, video_hint=is_video)
        if not healthy:
            shutil.rmtree(staging, ignore_errors=True)
            return None, "下载文件校验失败：%s" % reason
        return downloaded, ""
    except Exception as exc:  # noqa: BLE001 - 单个修复失败不拖垮整批
        shutil.rmtree(staging, ignore_errors=True)
        return None, _brief_exc(exc)


# ---------------------------------------------------------------------------
# works 索引扫描与更新
# ---------------------------------------------------------------------------
def _strip_images_prefix(raw: str) -> str:
    value = str(raw or "").strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    value = value.lstrip("/")
    if value.startswith("images/"):
        value = value[len("images/") :]
    return value


def _resolve_local_path(raw: str, media_dir: Path, data_dir: Path) -> Optional[Path]:
    """把 works 中 image/thumb 相对路径解析为本地文件路径；拒绝 .. 越界。"""
    rel = _strip_images_prefix(raw)
    if not rel:
        return None
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    try:
        candidate = (media_dir.joinpath(*parts)).resolve(strict=False)
        root = media_dir.resolve(strict=False)
        candidate.relative_to(root)
        return candidate
    except (OSError, ValueError):
        return None


def _replace_ref_basename(raw: str, new_name: str) -> str:
    text = str(raw or "")
    slash = max(text.rfind("/"), text.rfind("\\"))
    if slash < 0:
        return new_name
    return text[: slash + 1] + new_name


def _choose_media_dir(data_dir: Path, media_dir: Optional[Any]) -> Path:
    if media_dir is not None:
        return Path(media_dir).resolve()
    default_media = data_dir / "images"
    if default_media.is_dir():
        return default_media.resolve()
    if (data_dir / "crawler").is_dir():
        return data_dir.resolve()
    return default_media.resolve()


def _load_payload(works_file: Path) -> tuple[Any, list[dict[str, Any]]]:
    with works_file.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        works = payload.get("works")
        if works is None:
            return payload, []
        if not isinstance(works, list):
            raise ValueError("works 字段不是列表")
        return payload, works
    if isinstance(payload, list):
        if not all(isinstance(item, dict) for item in payload):
            raise ValueError("作品索引列表包含非对象条目")
        return payload, payload
    raise ValueError("作品索引不是对象/列表")


def _iter_refs(works: list[dict[str, Any]]):
    for index, work in enumerate(works):
        if not isinstance(work, dict):
            continue
        for field in ("image", "thumb"):
            raw = work.get(field)
            if isinstance(raw, str) and raw.strip():
                yield index, field, raw


# 作品预览媒体的画师档案。只扫描档案中 representative_works 的 image/thumb；
# 头像（avatar）没有原图地址，且旧导入数据存在大量有意缺省的空头像，不纳入修复。
_PROFILE_SOURCES = (
    ("curated", ("curated", "artists.json")),
    ("imported", ("imported", "artists.json")),
)

_COVERAGE_NOTE = (
    "检测范围：crawler/works 的完整作品媒体，以及 curated/imported artists.json 中 "
    "representative_works 的本地作品预览媒体；Eagle 库内媒体副本/缩略图不在此修复器"
    "的扫描或回写范围内。"
)


def _empty_counters() -> dict[str, int]:
    return {"checked": 0, "healthy": 0, "broken": 0, "repaired": 0, "failed": 0, "would_repair": 0}


def _profile_files(data_root: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for kind, parts in _PROFILE_SOURCES:
        path = data_root.joinpath(*parts)
        if path.is_file():
            found.append((kind, path))
    return found


def _load_profile_document(profile_file: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with profile_file.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("画师档案不是对象")
    artists = payload.get("artists")
    if not isinstance(artists, list):
        raise ValueError("artists 字段不是列表")
    return payload, artists


def _iter_profile_refs(artists: list[dict[str, Any]], filter_id: str):
    for artist_index, artist in enumerate(artists):
        if not isinstance(artist, dict):
            continue
        artist_id = str(artist.get("id") or "").strip()
        if filter_id and artist_id != filter_id:
            continue
        works = artist.get("representative_works")
        if not isinstance(works, list):
            continue
        for work_index, work in enumerate(works):
            if not isinstance(work, dict):
                continue
            for field in ("image", "thumb"):
                raw = work.get(field)
                if isinstance(raw, str) and raw.strip():
                    yield artist_index, artist_id, work_index, field, raw, work


def _set_ref_raw(payloads: dict[Path, Any], work_lists: dict[Path, list[dict[str, Any]]], ref: Mapping[str, Any], new_raw: str) -> bool:
    """把修复后的相对路径写回 crawler works 或 curated/imported 画师档案的内存结构。"""
    wf = ref["works_file"]
    field = ref["field"]
    if "profile_file" in ref:
        payload = payloads.get(wf)
        artists = payload.get("artists") if isinstance(payload, dict) else None
        artist_index = ref.get("artist_index")
        work_index = ref.get("work_index")
        if not isinstance(artists, list) or not isinstance(artist_index, int) or not (0 <= artist_index < len(artists)):
            return False
        artist = artists[artist_index]
        works = artist.get("representative_works") if isinstance(artist, dict) else None
        if not isinstance(works, list) or not isinstance(work_index, int) or not (0 <= work_index < len(works)):
            return False
        work = works[work_index]
        if not isinstance(work, dict):
            return False
        work[field] = new_raw
        return True
    works = work_lists.get(wf)
    index = ref.get("work_index")
    if works is not None and isinstance(index, int) and 0 <= index < len(works):
        works[index][field] = new_raw
        return True
    return False


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
_SCAN_THREADS_ENV = "MEDIA_REPAIR_SCAN_THREADS"
_MAX_SCAN_WORKERS = 16
_MIN_PARALLEL_GROUPS = 8


def _scan_worker_count(group_count: int) -> int:
    """为全量破图检测选择少量并发线程，保持完整 Pillow 解码语义。

    代表作品预览多是数百 KB 到数 MB 的完整图片，单线程逐个解码会随档案增长
    线性变慢；检测本身是只读且互不依赖的，所以只把 ``_inspect_media`` 放进
    有界线程池，订单、分类和报错逻辑仍由主线程按原顺序处理。小 fixture
    （少于 8 个唯一文件）保持串行，既有测试不产生线程调度差异。可用
    ``MEDIA_REPAIR_SCAN_THREADS``（1–16）覆盖并发数，1 为强制串行。
    """
    if group_count < _MIN_PARALLEL_GROUPS:
        return 1
    raw = os.environ.get(_SCAN_THREADS_ENV, "").strip()
    if raw:
        try:
            wanted = int(raw)
        except (TypeError, ValueError):
            wanted = 0
        if wanted > 0:
            return max(1, min(wanted, _MAX_SCAN_WORKERS, group_count))
    cpu_count = os.cpu_count() or 4
    if cpu_count <= 1:
        return 1
    return max(2, min(_MAX_SCAN_WORKERS, cpu_count, group_count))


def repair_images(
    data_dir: Any = None,
    artist_id: Any = None,
    dry_run: bool = False,
    media_dir: Any = None,
    downloader: Optional[Callable[..., tuple[Optional[str], Optional[str]]]] = None,
) -> dict[str, Any]:
    """检测并按原图地址修复爬取媒体；详见模块 docstring。

    参数：
        data_dir: 数据目录，默认项目 ``data/``；其下应有 ``crawler/works/*.json``。
        artist_id: 只处理对应画师（works 文件名 ``<artist_id>.json``；也匹配作品内
            的 ``artist_id`` 字段）。None = 全部。
        dry_run: True 只扫描报告，不下载、不替换、不写备份。
        media_dir: 媒体根目录，默认 ``<data_dir>/images``（若不存在则尝试 data_dir）。
        downloader: 可选注入的下载函数 ``(client, candidate, dest_dir) -> (filename, error)``，
            默认 ``crawler._download_candidate``；主要供测试使用。

    返回 ``{ok, checked, healthy, broken, repaired, failed, items, message, ...}``，
    其中 ``checked = healthy + broken``（按唯一本地文件计）；真实执行时
    ``broken = repaired + failed``；``ok = failed == 0``。``dry_run`` 不改任何文件，
    ``failed`` 恒为 0，``would_repair`` 表示可重下的损坏项数量。
    """
    started = _now()
    data_root = Path(data_dir).resolve() if data_dir is not None else (_DEFAULT_DATA_DIR).resolve()
    works_dir = data_root / "crawler" / "works"
    media_root = _choose_media_dir(data_root, media_dir)
    profile_sources = _profile_files(data_root)

    items: list[dict[str, Any]] = []
    counts = _empty_counters()
    counts_by_source = {"crawler": _empty_counters(), "profiles": _empty_counters()}

    def _bump(bucket: str, key: str, amount: int = 1) -> None:
        counts[key] += amount
        counts_by_source[bucket][key] += amount

    stats = {
        "scanned_files": 0,
        "profile_files_scanned": 0,
        "missing": 0,
        "empty": 0,
        "too_small": 0,
        "decode_failed": 0,
        "non_image": 0,
    }
    scan_errors: list[str] = []
    profile_scan_errors: list[str] = []
    coverage_note = _COVERAGE_NOTE

    if not works_dir.is_dir() and not profile_sources:
        return {
            "ok": True, **counts, "items": items, "stats": stats, "scan_errors": scan_errors, "dry_run": bool(dry_run),
            "data_dir": str(data_root), "media_dir": str(media_root), "started_at": started,
            "counts_by_source": counts_by_source, "coverage_note": coverage_note,
            "message": "未找到作品索引目录 %s，无需修复" % works_dir,
        }

    works_files: list[Path] = []
    if works_dir.is_dir():
        try:
            works_files = sorted(works_dir.glob("*.json"), key=lambda p: p.name.casefold())
        except OSError as exc:
            list_error = "无法列出作品索引：%s" % _brief_exc(exc)
            _bump("crawler", "failed")
            return {
                "ok": False, **counts, "items": [{"status": "failed", "reason": list_error}],
                "stats": stats, "scan_errors": [list_error], "dry_run": bool(dry_run),
                "data_dir": str(data_root), "media_dir": str(media_root),
                "started_at": started, "message": list_error,
                "counts_by_source": counts_by_source, "coverage_note": coverage_note,
            }

    filter_id = str(artist_id).strip() if artist_id is not None else ""
    if filter_id.endswith(".json"):
        filter_id = filter_id[:-5]

    # group: resolved target path -> {target, refs:[...], bucket, video_hint}
    # ref 的 works_file 统一指向需要备份/更新的 JSON：crawler 的 works 文件，或
    # curated/imported 画师档案（通过 profile_kind 区分）。
    groups: dict[str, dict[str, Any]] = {}
    group_order: list[str] = []
    payloads: dict[Path, Any] = {}
    work_lists: dict[Path, list[dict[str, Any]]] = {}
    payload_loaded: dict[Path, bool] = {}
    load_errors: dict[Path, str] = {}
    invalid_groups: dict[str, list[dict[str, Any]]] = {}
    desired_name: dict[Path, str] = {}

    for works_file in works_files:
        stem = works_file.stem
        if filter_id and stem != filter_id:
            # 也允许按 payload 内的 artist_id 字段过滤；先尝试加载。
            pass
        stats["scanned_files"] += 1
        try:
            payload, works = _load_payload(works_file)
            payloads[works_file] = payload
            work_lists[works_file] = works
            payload_loaded[works_file] = True
        except Exception as exc:  # noqa: BLE001 - 损坏索引不拖垮其它文件
            load_errors[works_file] = "作品索引读取失败：%s" % _brief_exc(exc)
            scan_errors.append("%s：%s" % (works_file.name, load_errors[works_file]))
            items.append({
                "artist_id": stem, "works_file": str(works_file), "path": "", "field": "",
                "status": "failed", "scan_error": True,
                "reason": load_errors[works_file], "error": load_errors[works_file],
            })
            # dry_run 不修改也不下载，无法读取的索引单独记入 scan_errors；只有真实执行
            # 才把它计入 failed / ok=False，保证 dry_run 永远 ok=True 且 failed=0。
            if not dry_run:
                _bump("crawler", "failed")
            continue

        payload_artist = ""
        if isinstance(payload, dict):
            payload_artist = str(payload.get("artist_id") or "")
        if filter_id and stem != filter_id and payload_artist != filter_id:
            # 若索引没有 artist_id 字段且文件名不匹配，仅按作品内字段扫描。
            works_matching = [w for w in works if isinstance(w, dict) and str(w.get("artist_id") or "") == filter_id]
            if not works_matching:
                continue
            # 保留原索引参与更新（只记录匹配作品引用）。
            allowed_indices = {i for i, w in enumerate(works) if isinstance(w, dict) and str(w.get("artist_id") or "") == filter_id}
        else:
            allowed_indices = None

        for index, field, raw in _iter_refs(works):
            if allowed_indices is not None and index not in allowed_indices:
                continue
            target = _resolve_local_path(raw, media_root, data_root)
            if target is None:
                # 非法/空路径：按原始路径字符串归组，再按唯一项计入 checked/broken，
                # 与合法本地路径一样遵循“同一文件 image/thumb 只算一次”的口径；
                # 绝不解析或访问越界位置。
                bad_key = str(raw).strip()
                invalid_groups.setdefault(bad_key, []).append(
                    {
                        "works_file": works_file,
                        "work_index": index,
                        "field": field,
                        "raw": raw,
                        "work": works[index],
                        "artist_id": payload_artist or stem,
                        "source_kind": "crawler",
                    }
                )
                continue
            key = os.path.normcase(str(target))
            work = works[index]
            if key not in groups:
                groups[key] = {"target": target, "refs": [], "order": len(group_order), "bucket": "crawler"}
                group_order.append(key)
            ref = {
                "works_file": works_file, "work_index": index, "field": field, "raw": raw, "work": work,
                "source_kind": "crawler",
            }
            groups[key]["refs"].append(ref)

    # 画师档案中 representative_works 的本地作品预览媒体（curated 与 imported 共用
    # images/imported 时按唯一路径合并；没有头像引用被纳入）。
    work_scan_error_count = len(scan_errors)
    for profile_kind, profile_file in profile_sources:
        stats["profile_files_scanned"] += 1
        try:
            profile_payload, artists = _load_profile_document(profile_file)
            payloads[profile_file] = profile_payload
            payload_loaded[profile_file] = True
        except Exception as exc:  # noqa: BLE001 - 损坏档案不拖垮其它来源
            message = "画师档案读取失败：%s" % _brief_exc(exc)
            load_errors[profile_file] = message
            rel_name = "%s/%s" % (profile_kind, profile_file.name)
            profile_scan_errors.append("%s：%s" % (rel_name, message))
            items.append({
                "artist_id": "", "works_file": str(profile_file), "path": "", "field": "",
                "status": "failed", "scan_error": True, "owner": "profile",
                "reason": message, "error": message,
            })
            if not dry_run:
                _bump("profiles", "failed")
            continue

        for artist_index, artist_id, work_index, field, raw, work in _iter_profile_refs(artists, filter_id):
            target = _resolve_local_path(raw, media_root, data_root)
            ref_base = {
                "works_file": profile_file,
                "profile_file": profile_file,
                "profile_kind": profile_kind,
                "artist_index": artist_index,
                "artist_id": artist_id,
                "work_index": work_index,
                "field": field,
                "raw": raw,
                "work": work,
                "source_kind": "profile",
            }
            if target is None:
                bad_key = str(raw).strip()
                invalid_groups.setdefault(bad_key, []).append(dict(ref_base))
                continue
            key = os.path.normcase(str(target))
            if key not in groups:
                groups[key] = {
                    "target": target, "refs": [], "order": len(group_order),
                    "bucket": "profiles", "artist_id": artist_id,
                }
                group_order.append(key)
            groups[key]["refs"].append(dict(ref_base))

    invalid_message = "本地媒体路径非法或越界，无法修复"
    for _bad_key, refs in invalid_groups.items():
        first = refs[0]
        first_work = first["work"]
        bucket = "crawler" if any(r.get("source_kind") == "crawler" for r in refs) else "profiles"
        _bump(bucket, "checked")
        _bump(bucket, "broken")
        item: dict[str, Any] = {
            "artist_id": first.get("artist_id") or _artist_for(refs),
            "works_file": str(first["works_file"]),
            "path": first["raw"],
            "paths": [r["raw"] for r in refs],
            "field": first["field"],
            "fields": ["%s.%s" % (r["field"], r["work_index"]) for r in refs],
            "work_id": first_work.get("work_id") or first_work.get("id"),
            "key": first_work.get("key") or first_work.get("work_id"),
            "source": first_work.get("source"),
            "target": "",
            "original_url": "",
            "video": False,
            "bucket": bucket,
            "status": "broken" if dry_run else "failed",
            "repairable": False,
            "would_repair": False,
            "reason": invalid_message,
            "error": invalid_message,
        }
        items.append(item)
        if not dry_run:
            _bump(bucket, "failed")

    # 目标名称（视频统一 .webm；旧 mp4 等需要迁移并更新索引）。
    for key in group_order:
        group = groups[key]
        target: Path = group["target"]
        refs = group["refs"]
        # crawler 完整作品的 image 可能是视频源；画师档案的 representative_works
        # 则是展示用预览图（即使原图是视频，本地字段也可能是静帧缩略图），不能仅凭
        # original_url 是视频就把它迁移成 .webm。预览媒体仅在本地后缀本身为视频时
        # 按视频处理。
        video_hint = target.suffix.lstrip(".").casefold() in _VIDEO_EXTS or any(
            r.get("source_kind") == "crawler"
            and (
                bool(r["work"].get("is_video"))
                or str(r["work"].get("media_type") or "").casefold() == "video"
                or _looks_video_url(r["work"].get("original_url"))
            )
            for r in refs
        )
        group["video_hint"] = video_hint
        desired = target
        if video_hint and target.suffix.lstrip(".").casefold() != "webm":
            desired = target.with_suffix(".webm")
        desired_name[target] = desired.name
        group["desired"] = desired

    # 先检测所有唯一文件，收集 broken 组。检测阶段只读且各组互不依赖：
    # 大批量预览用有界线程池并发做完整解码，结果和统计仍按 group_order 处理。
    groups_in_order = [groups[key] for key in group_order]
    scan_workers = _scan_worker_count(len(groups_in_order))

    def _inspect_group(group: Mapping[str, Any]) -> tuple[bool, str, dict[str, Any]]:
        try:
            return _inspect_media(group["target"], video_hint=group["video_hint"])
        except Exception as exc:  # noqa: BLE001 - 单个文件异常不能中断全量检测
            return False, "检测异常：%s" % _brief_exc(exc), {}

    if scan_workers > 1:
        with ThreadPoolExecutor(max_workers=scan_workers, thread_name_prefix="media-scan") as pool:
            inspections = list(pool.map(_inspect_group, groups_in_order))
    else:
        inspections = [_inspect_group(group) for group in groups_in_order]

    broken_groups: list[dict[str, Any]] = []
    for group, (healthy, reason, meta) in zip(groups_in_order, inspections):
        bucket = group["bucket"]
        _bump(bucket, "checked")
        group["meta"] = meta
        if healthy:
            _bump(bucket, "healthy")
            continue
        _bump(bucket, "broken")
        _classify_reason(reason, meta, stats)
        repairable_ref = _pick_repairable_ref(group)
        group["repairable_ref"] = repairable_ref
        group["reason"] = reason
        broken_groups.append(group)

    # 备份：真实执行前，对所有涉及损坏引用的 works 文件各备份一份 .bak。
    backup_failures: dict[Path, str] = {}
    if not dry_run:
        broken_works = sorted(
            {r["works_file"] for g in broken_groups for r in g["refs"]}, key=lambda p: str(p).casefold()
        )
        for works_file in broken_works:
            if works_file in load_errors:
                continue
            backup = works_file.with_name(works_file.name + ".bak")
            try:
                original_bytes = works_file.read_bytes()
                _atomic_write_bytes(backup, original_bytes)
            except Exception as exc:  # noqa: BLE001
                backup_failures[works_file] = "备份作品索引失败：%s" % _brief_exc(exc)

    dirty_works: set[Path] = set()
    clients: dict[str, Any] = {}

    def _client_for(url: str) -> Any:
        host = _url_host(url)
        bucket = "local" if host in _LOCAL_HOSTS or host.startswith("127.") else "remote"
        if bucket not in clients:
            clients[bucket] = _make_client(url)
        return clients[bucket]

    # 逐个 broken 文件尝试修复。
    for group in broken_groups:
        target: Path = group["target"]
        desired: Path = group["desired"]
        refs = group["refs"]
        video_hint = group["video_hint"]
        reason = group["reason"]
        ref = group["repairable_ref"]
        work = ref["work"] if ref else refs[0]["work"]
        bucket = group["bucket"]
        url = ""
        if ref is not None:
            url = str(ref["work"].get("original_url") or "").strip()
        base_item: dict[str, Any] = {
            "artist_id": group.get("artist_id") or _artist_for(refs),
            "works_file": str(refs[0]["works_file"]),
            "path": refs[0]["raw"],
            "paths": [r["raw"] for r in refs],
            "field": refs[0]["field"],
            "fields": ["%s.%s" % (r["field"], r["work_index"]) for r in refs],
            "work_id": work.get("work_id") or work.get("id"),
            "key": work.get("key") or work.get("work_id"),
            "source": work.get("source"),
            "target": str(desired),
            "reason": reason,
            "original_url": url if _is_http_url(url) else "",
            "video": video_hint,
            "bucket": bucket,
        }
        if dry_run:
            repairable = bool(url and _is_http_url(url))
            item = dict(base_item)
            item.update({
                "status": "broken", "repairable": repairable, "would_repair": repairable, "error": "",
            })
            items.append(item)
            if repairable:
                _bump(bucket, "would_repair")
            continue

        # 备份失败的文件：不修复，避免无备份地改动索引。
        blocked_by = next((backup_failures[r["works_file"]] for r in refs if r["works_file"] in backup_failures), "")
        if blocked_by:
            item = dict(base_item)
            item.update({"status": "failed", "repairable": True, "error": blocked_by})
            items.append(item)
            _bump(bucket, "failed")
            continue

        if not url or not _is_http_url(url):
            error = "缺少可重下的原图/视频地址（original_url）"
            item = dict(base_item)
            item.update({"status": "failed", "repairable": False, "error": error})
            items.append(item)
            _bump(bucket, "failed")
            continue

        force_image = bucket == "profiles" and not video_hint and _looks_video_url(url)
        downloaded, error = _download_media(
            work,
            url,
            desired,
            video_hint,
            downloader=downloader,
            client_factory=_client_for,
            force_image=force_image,
        )
        item = dict(base_item)
        if downloaded is None:
            item.update({"status": "failed", "repairable": True, "error": error or "下载失败"})
            items.append(item)
            _bump(bucket, "failed")
            continue

        # 校验通过后原子替换目标；若是视频从旧后缀迁移到 .webm，同时移除旧坏文件/更新索引。
        staging = downloaded.parent
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(downloaded, desired)
            if target != desired and target.exists():
                try:
                    target.unlink()
                except OSError:
                    pass
            new_raw_name = desired.name if desired != target else None
            if new_raw_name:
                for r in refs:
                    new_raw = _replace_ref_basename(r["raw"], new_raw_name)
                    if new_raw != r["raw"]:
                        wf = r["works_file"]
                        if _set_ref_raw(payloads, work_lists, r, new_raw):
                            dirty_works.add(wf)
            # 再校验一次最终文件（理论上应已通过）。
            final_ok, final_reason, _ = _inspect_media(desired, video_hint=video_hint)
            if not final_ok:
                raise RuntimeError("替换后校验失败：%s" % final_reason)
        except Exception as exc:  # noqa: BLE001
            error = "保存修复文件失败：%s" % _brief_exc(exc)
            item.update({"status": "failed", "repairable": True, "error": error})
            items.append(item)
            _bump(bucket, "failed")
            continue
        finally:
            try:
                if staging.name.startswith(".repair-tmp-") and staging.is_dir():
                    shutil.rmtree(staging, ignore_errors=True)
                    if downloaded is not None and downloaded.parent == staging and downloaded.exists():
                        try:
                            downloaded.unlink()
                        except OSError:
                            pass
            except Exception:
                pass

        item.update({"status": "repaired", "repairable": True, "error": ""})
        items.append(item)
        _bump(bucket, "repaired")

    # 写回有路径变化的 works 索引；未变化的不重写（但已有 .bak 备份）。
    for wf in sorted(dirty_works, key=lambda p: str(p).casefold()):
        if wf in load_errors or wf not in payloads:
            continue
        try:
            _atomic_write_json(wf, payloads[wf])
        except Exception as exc:  # noqa: BLE001
            msg = "写回作品索引失败：%s" % _brief_exc(exc)
            # 修复文件已替换，但索引未更新：至少记录一个失败项，便于上层告警。
            items.append({
                "artist_id": wf.stem, "works_file": str(wf), "path": "", "field": "",
                "status": "failed", "reason": msg, "error": msg,
            })
            # 写回失败时修复文件已替换，但无法确定原组计数；至少把该文件计入总失败。
            # 该情形极少见（权限/磁盘错误）；下面是唯一不在 broken 循环内的失败。
            counts["failed"] += 1

    healthy = counts["healthy"]
    broken = counts["broken"]
    repaired = counts["repaired"]
    failed = counts["failed"]
    work_scan_count = work_scan_error_count
    profile_scan_count = len(profile_scan_errors)
    scan_errors.extend(profile_scan_errors)
    if dry_run:
        unrepairable = max(0, broken - counts["would_repair"])
        message = "dry_run：检查 %d 个媒体文件，健康 %d 个，损坏/缺失 %d 个（可重下 %d 个，不可重下 %d 个），未修改任何文件" % (
            counts["checked"], healthy, broken, counts["would_repair"], unrepairable
        )
        if work_scan_count:
            message += "；另有 %d 个作品索引无法读取（仅记录，未改动）" % work_scan_count
        if profile_scan_count:
            message += "；另有 %d 个画师档案无法读取（仅记录，未改动）" % profile_scan_count
    elif broken == 0 and failed == 0:
        message = "检查 %d 个媒体文件，全部健康，无需修复" % counts["checked"]
    else:
        message = "检查 %d 个媒体文件：健康 %d 个，损坏/缺失 %d 个，已修复 %d 个，失败 %d 个" % (
            counts["checked"], healthy, broken, repaired, failed
        )
        if work_scan_count:
            message += "（失败含 %d 个无法读取的作品索引）" % work_scan_count
        if profile_scan_count:
            message += "（另有 %d 个画师档案无法读取）" % profile_scan_count
    return {
        "ok": failed == 0,
        "checked": counts["checked"],
        "healthy": healthy,
        "broken": broken,
        "repaired": repaired,
        "failed": failed,
        "would_repair": counts["would_repair"],
        "items": items,
        "message": message,
        "scan_errors": scan_errors,
        "dry_run": bool(dry_run),
        "stats": stats,
        "data_dir": str(data_root),
        "media_dir": str(media_root),
        "counts_by_source": counts_by_source,
        "coverage_note": coverage_note,
        "backup": (
            [
                str(wf.with_name(wf.name + ".bak"))
                for wf in sorted({r["works_file"] for g in broken_groups for r in g["refs"]}, key=str)
                if wf not in load_errors
            ]
            if not dry_run
            else []
        ),
        "started_at": started,
        "finished_at": _now(),
    }


def _artist_for(refs: list[dict[str, Any]]) -> str:
    if not refs:
        return ""
    artist_id = refs[0].get("artist_id")
    if artist_id:
        return str(artist_id)
    wf = refs[0]["works_file"]
    return wf.stem


def _pick_repairable_ref(group: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    refs = group.get("refs") or []
    if not refs:
        return None
    # 优先选择有合法 original_url 的作品引用。
    for ref in refs:
        if _is_http_url(ref["work"].get("original_url")):
            return ref
    return refs[0]


def _classify_reason(reason: str, meta: Mapping[str, Any], stats: dict[str, int]) -> None:
    if meta.get("missing"):
        stats["missing"] += 1
        return
    if meta.get("size") == 0:
        stats["empty"] += 1
        return
    if "过小" in reason:
        stats["too_small"] += 1
    elif "解码" in reason or "校验失败" in reason or "损坏" in reason:
        stats["decode_failed"] += 1
    elif "不是有效" in reason or "不是图片" in reason or "不是视频" in reason or "无法识别" in reason:
        stats["non_image"] += 1


if __name__ == "__main__":  # 便于人工/自动化 CLI 调用：python app/media_repair.py --dry-run
    import argparse

    parser = argparse.ArgumentParser(description="检测并修复 crawler 作品及画师作品预览的本地媒体文件")
    parser.add_argument("--data-dir", default=None, help="数据目录，默认项目 data/")
    parser.add_argument("--media-dir", default=None, help="媒体根目录，默认 <data_dir>/images")
    parser.add_argument("--artist-id", default=None, help="只处理指定画师（crawler works 索引或画师档案中的 id）")
    parser.add_argument("--dry-run", action="store_true", help="只检测，不修改任何文件")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON 结果")
    args = parser.parse_args()
    result = repair_images(data_dir=args.data_dir, artist_id=args.artist_id, dry_run=args.dry_run, media_dir=args.media_dir)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result.get("message", ""))
        for it in result.get("items", []):
            print(" - [%s] %s：%s%s" % (
                it.get("status"), it.get("path") or it.get("works_file"), it.get("reason") or "",
                ("（%s）" % it.get("error")) if it.get("error") else "",
            ))
    raise SystemExit(0 if result.get("ok") else 1)
