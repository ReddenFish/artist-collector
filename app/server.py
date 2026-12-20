#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师档案库 · Artist Archive —— 本地 Web 服务（纯 Python 3 标准库）。

启动：
    python app/server.py                 # 默认 http://127.0.0.1:8788
    python app/server.py --port 8790
    python app/server.py --data-dir <dir> --media-dir <dir> --tools-dir <dir>   # 测试/预览用

设计要点：
  * 仅监听回环地址（默认 127.0.0.1），不依赖 Flask/FastAPI/Node，无外链资源。
  * 读取 data/curated/artists.json（缺失/为空/损坏时返回可读提示与空数据，不抛 500）。
  * PATCH 仅允许修改白名单字段：tags / notes_note / category / categories；
    写回前把旧文件备份为 artists.json.bak，再原子替换。
  * /media/** 安全映射 data/images/**；/static/** 仅映射 app/static（防路径穿越）。
  * 手动/定时数据同步：subprocess 运行 tools/sync_all.py，日志写入 data/logs/sync_*.log，
    状态写入 data/sync_state.json；内置轻量定时线程按 settings 到期触发。
  * Eagle：读取 data/eagle_state.json；POST /api/eagle/sync 运行 tools/eagle_sync.py。
  * 子进程一律使用参数列表、shell=False，不拼接任何用户输入。
"""
from __future__ import annotations

import argparse
import copy
import inspect
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime, timedelta
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------------------
# 常量与路径
# ---------------------------------------------------------------------------
APP_NAME = "画师档案库"
APP_VERSION = "1.0.0"
APP_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = APP_DIR.parent
APP_STATIC_DIR = APP_DIR / "static"

# 主页链接导入（Pixiv / Twitter(X) 公开接口）；缺少 requests 时 server 仍可启动。
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))
try:
    import importers as url_importers
except Exception:  # pragma: no cover - 依赖缺失时降级为不可导入
    url_importers = None
try:
    import following as following_api
except Exception:  # pragma: no cover - 关注列表模块缺失时 /api/following 返回可读错误
    following_api = None
try:
    import crawler_auth as crawler_auth_api
except Exception:  # pragma: no cover - Cookie 存储模块缺失时 /api/crawler-auth 返回可读错误
    crawler_auth_api = None
try:
    import crawler_login as crawler_login_api
except Exception:  # pragma: no cover - 登录窗口模块缺失时 /api/crawler-auth/login 返回可读错误
    crawler_login_api = None
try:
    import eagle_links as eagle_links_api
except Exception:  # pragma: no cover - Eagle 关联模块缺失时使用内置只读/绑定实现
    eagle_links_api = None
try:
    import categories as categories_api
except Exception:  # pragma: no cover - 次分类统一定义缺失时 /api/categories 返回可读错误
    categories_api = None
try:
    import folders as folders_api
except Exception:  # pragma: no cover - 文件夹目录模块缺失时 /api/folders 返回可读错误
    folders_api = None
try:
    import dsh_classify as dsh_classify_api
except Exception:  # pragma: no cover - DSH 自动分类 runner 未就绪时分类路由返回 503
    dsh_classify_api = None
try:
    import media_repair as media_repair_api
except Exception:  # pragma: no cover - 图片修复模块缺失时 /api/eagle/repair-images 返回 503
    media_repair_api = None
try:
    import eagle_media as eagle_media_api
except Exception:  # pragma: no cover - Eagle 媒体直读模块缺失时相关路由返回 503
    eagle_media_api = None
try:
    import media_redownload as media_redownload_api
except Exception:  # pragma: no cover - 缺失图补下模块不可用时路由返回 503
    media_redownload_api = None
try:
    import crawl_links as crawl_links_api
except Exception:  # pragma: no cover - 关联链接 sidecar 模块缺失时仅返回空列表
    crawl_links_api = None
try:
    import chrome_bridge as chrome_bridge_api
except Exception:  # pragma: no cover - Chrome 登录态采集桥缺失时路由返回 503
    chrome_bridge_api = None
try:
    from curated_lock import (
        acquire as acquire_curated_lock,
        CuratedLockTimeout as _CuratedLockTimeout,
        CuratedLockCancelled as _CuratedLockCancelled,
    )
except Exception:  # pragma: no cover - 共享写锁模块缺失时由写路由返回 503
    acquire_curated_lock = None

    class _CuratedLockTimeout(RuntimeError):
        pass

    class _CuratedLockCancelled(RuntimeError):
        pass

# curated 共享写锁等待秒数；只用于 server 的写路由（锁序：shared → repo._lock）。
CURATED_LOCK_TIMEOUT = 60.0

MAIN_TAG_ORDER = getattr(url_importers, "MAIN_TAG_ORDER", ["插画师", "穿搭", "Coser", "娃圈", "游戏/资讯", "未分类"])
MAIN_TAG_ALIASES = getattr(url_importers, "MAIN_TAG_ALIASES", {})
STYLE_TAG_PRESETS = getattr(url_importers, "STYLE_TAG_PRESETS", [])

MAX_BODY_BYTES = 64 * 1024
# 图片修复可能重写作品索引 / 生成备份 / 下载媒体；同进程内串行化修复请求，
# 避免两个 POST 同时修改同一 works/*.json.bak。不持有 repo 锁，不阻塞其它接口。
_MEDIA_REPAIR_LOCK = threading.Lock()
# 关注列表一次可采集最多 5000 条（每条约 1-2KB），collect 单独放宽请求体上限；其它接口仍为 64KB。
FOLLOWING_COLLECT_MAX_BODY_BYTES = 4 * 1024 * 1024
# Chrome 登录态采集桥回传作品列表：一个画师最多 120 件作品（含相册分页、原图 URL、标签、作者信息），
# 107 件 Pixiv 作品的 JSON 已超过 64KB（实测 413）；单独放宽到 16MB，避免大画师结果回传失败。
CHROME_BRIDGE_RESULT_MAX_BODY_BYTES = 16 * 1024 * 1024
SYNC_TIMEOUT_SECONDS = 600
EAGLE_TIMEOUT_SECONDS = 600
LOG_TAIL_LIMIT = 8000
HISTORY_LIMIT = 12

PLATFORM_LABELS = {"xiaohongshu": "小红书", "pixiv": "Pixiv", "twitter": "Twitter/X"}

# 导航分组。数据中的 category / categories 通过关键词打分归组；is_artist 作为画师的兜底信号。
GROUP_ORDER = ["artist", "outfit", "coser", "doll", "game"]
GROUP_LABELS = {
    "artist": "画师",
    "outfit": "穿搭",
    "coser": "Coser",
    "doll": "娃圈",
    "game": "游戏/资讯",
}
# 同分时的优先级（越靠前越优先成为主分组）
GROUP_TIE_ORDER = ["outfit", "coser", "doll", "artist", "game"]
GROUP_KEYWORDS = {
    "artist": [
        "画师", "插画", "纯艺", "绘画", "原画", "概念", "漫画", "美术", "涂鸦", "水彩",
        "油画", "雕塑", "艺术", "设计", "摄影", "角色设定", "同人", "厚涂",
    ],
    "outfit": ["穿搭", "时尚", "服装", "搭配", "ootd", "造型", "街拍", "美妆", "变装"],
    "coser": ["coser", "cosplay", "cos", "角色扮演"],
    "doll": [
        "娃圈", "bjd", "手办", "盲盒", "潮玩", "棉花娃娃", "娃衣", "ob11", "粘土人", "模型",
    ],
    "game": [
        "游戏", "资讯", "情报", "攻略", "电竞", "动画", "动漫", "新番", "二次元", "acg",
        "周边", "展讯", "展会",
    ],
}
GROUP_ALIASES = {
    "artist": "artist", "artists": "artist", "画师": "artist",
    "outfit": "outfit", "outfits": "outfit", "穿搭": "outfit",
    "coser": "coser", "cosers": "coser", "cos": "coser", "cosplay": "coser",
    "doll": "doll", "dolls": "doll", "娃圈": "doll",
    "game": "game", "games": "game", "game/news": "game", "游戏": "game",
    "资讯": "game", "游戏/资讯": "game", "游戏资讯": "game",
}
CATEGORY_GROUP_ALIASES = {"画师": "artist", "穿搭": "outfit", "coser": "coser", "娃圈": "doll", "游戏": "game", "游戏/资讯": "game", "游戏资讯": "game"}

ALLOWED_SOURCES = {"pixiv": "Pixiv", "twitter": "Twitter/X"}
DEFAULT_SETTINGS = {
    "enabled": True,
    "interval_hours": 12,
    "sources": ["pixiv", "twitter"],
    "last_run": None,
    "next_run": None,
    "sync_eagle": True,
    "safe_mode": True,
}
MIN_INTERVAL_HOURS = 0.25
MAX_INTERVAL_HOURS = 720
INTERVAL_OPTIONS = [1, 6, 12, 24, 72]

PATCH_ALLOWED_FIELDS = ("tags", "style_tags", "sub_tags", "notes_note", "name", "bio", "main_tag", "profile_url", "category", "categories", "custom_links", "folder_id", "is_favorite", "is_pinned", "is_master", "color")
# 画师列表颜色标签：空字符串表示无颜色；其余仅允许这 8 个固定键（与前端色条/右键菜单一致）。
ARTIST_COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "gray")
MAX_TAGS = 30
MAX_TAG_LEN = 40
MAX_NOTE_LEN = 2000
MAX_NAME_LEN = 60
MAX_BIO_LEN = 500
MAX_URL_LEN = 300
MAX_STYLE_TAGS = 24
MAX_CUSTOM_LINKS = 20
MAX_CUSTOM_LINK_LABEL = 40
MAX_CUSTOM_LINK_URL = 500

CRAWLER_PLATFORMS = (
    "pixiv", "twitter", "gelbooru",
    "artstation", "bilibili", "mihuashi", "weibo", "xiaohongshu",
)
CRAWLER_LABELS = {
    "pixiv": "Pixiv",
    "twitter": "Twitter/X",
    "gelbooru": "Gelbooru",
    "artstation": "ArtStation",
    "bilibili": "Bilibili",
    "mihuashi": "米画师",
    "weibo": "微博",
    "xiaohongshu": "小红书",
}
CRAWLER_TARGET_HINTS = {
    "artstation": "应填写 ArtStation 用户名（如 wlop）或主页链接 https://www.artstation.com/<用户名>",
    "bilibili": "应填写 Bilibili UID（纯数字）或空间链接 https://space.bilibili.com/<uid>",
    "mihuashi": "应填写米画师画师 ID（纯数字）或主页链接 https://www.mihuashi.com/profiles/<id>",
    "weibo": "应填写微博 UID（纯数字）或主页链接 https://weibo.com/u/<uid>",
    "xiaohongshu": "小红书支持带 xsec_token 的笔记链接（/explore/<id>、/discovery/item/<id>）或用户主页链接（/user/profile/<id>?xsec_token=...）；主页链接仅作定位保存，匿名抓取仍以单篇笔记为准",
}
CRAWLER_MAX_TARGETS = 10
EAGLE_API_URL = "http://127.0.0.1:41595"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}
MEDIA_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".webm"}

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: blob: https:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class ApiError(Exception):
    """带 HTTP 状态码与可读中文说明的业务异常。"""

    def __init__(self, status, code, message, extra=None, headers=None):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.message = str(message)
        self.extra = dict(extra or {})
        self.headers = dict(headers or {})

    def payload(self):
        out = {"ok": False, "error": self.code, "message": self.message}
        for key, value in self.extra.items():
            if key not in out:
                out[key] = value
        return out


# ---------------------------------------------------------------------------
# 时间 / 文本 / 文件工具
# ---------------------------------------------------------------------------
def now_local():
    return datetime.now()


def fmt_dt(value):
    if value is None:
        return None
    return value.strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(value):
    """尽量宽松地把字符串解析为本地 naive datetime；失败返回 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(float(value))
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            dt = datetime.fromisoformat(text)
        except ValueError:
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
                try:
                    dt = datetime.strptime(value.strip(), fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                return None
    else:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.replace(microsecond=0)


def epoch_of(value):
    dt = value if isinstance(value, datetime) else parse_dt(value)
    if dt is None:
        return None
    return int(dt.timestamp())


def to_str(value, default=""):
    if value is None:
        return default
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    return default


def to_int(value, default=0):
    """把数字/数字字符串（支持 1.2万 / 3k）转为 int；失败返回 default。"""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        try:
            return int(round(value))
        except (OverflowError, ValueError):
            return default
    if not isinstance(value, str):
        return default
    text = value.strip().replace(",", "").replace("，", "")
    if not text:
        return default
    match = re.fullmatch(r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*([万wWkK]?)", text)
    if not match:
        return default
    try:
        number = float(match.group(1))
    except ValueError:
        return default
    unit = match.group(2).lower()
    if unit == "万" or unit == "w":
        number *= 10000
    elif unit == "k":
        number *= 1000
    try:
        return int(round(number))
    except (OverflowError, ValueError):
        return default


def as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "y", "on", "是", "已关注"):
            return True
        if low in ("false", "0", "no", "n", "off", "否", ""):
            return False
    return default


def dedupe_strings(items):
    result, seen = [], set()
    for item in items:
        key = str(item).strip().casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(str(item).strip())
    return result


def str_list(value, split_string=False):
    """把 list / 逗号字符串规范为去重的字符串列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        chunks = re.split(r"[,，、;；\n]+", value) if split_string else [value]
    elif isinstance(value, (list, tuple, set)):
        chunks = list(value)
    else:
        return []
    result = []
    for chunk in chunks:
        if not isinstance(chunk, str):
            if isinstance(chunk, (int, float)) and not isinstance(chunk, bool):
                chunk = str(chunk)
            else:
                continue
        text = re.sub(r"\s+", " ", chunk.strip())
        if text:
            result.append(text)
    return dedupe_strings(result)


def norm_image_ref(value):
    """规范化图片引用为 `images/...` 相对路径（或原样保留 http(s) URL）。"""
    text = to_str(value).replace("\\", "/").strip()
    if not text:
        return ""
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text) or text.startswith("data:"):
        return text
    low = text.lower()
    marker = "/data/images/"
    if marker in low:
        return "images/" + text[low.rindex(marker) + len(marker):]
    if low.startswith("data/images/"):
        return text[len("data/"):]
    if (re.match(r"^[a-zA-Z]:/", text) or text.startswith("/")) and "/images/" in low:
        return "images/" + text[low.rindex("/images/") + len("/images/"):]
    return text.lstrip("/")


def atomic_write_text(path, text):
    """同目录临时文件 + fsync + os.replace 原子写入。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(str(tmp_path), str(path))
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path, data, backup_path=None):
    """原子写 JSON；如提供 backup_path，则先把旧文件原子备份为 .bak。"""
    path = Path(path)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    backup_tmp = None
    if backup_path is not None and path.exists():
        backup_path = Path(backup_path)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        backup_tmp = backup_path.with_name(backup_path.name + ".writing")
        shutil.copyfile(str(path), str(backup_tmp))
        try:
            os.replace(str(backup_tmp), str(backup_path))
        except OSError:
            try:
                backup_tmp.unlink()
            except OSError:
                pass
            raise
        backup_tmp = None
    try:
        atomic_write_text(path, text)
    except BaseException:
        if backup_tmp is not None:
            try:
                backup_tmp.unlink()
            except OSError:
                pass
        raise


def tail_text(path, limit=LOG_TAIL_LIMIT):
    """读取文件末尾最多 limit 个字符（先按字节多取一些再解码截断）。"""
    try:
        path = Path(path)
        if not path.is_file():
            return ""
        size = path.stat().st_size
        with open(path, "rb") as handle:
            handle.seek(max(0, size - max(limit * 4, 16384)))
            data = handle.read()
        text = data.decode("utf-8", errors="replace")
        return text[-limit:] if len(text) > limit else text
    except OSError:
        return ""


def child_env():
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _creationflags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _safe_rel_parts(raw_rel, base, allowed_extensions=None):
    """把 URL 里的相对路径安全解析到 base 目录内；非法返回 None。"""
    if raw_rel is None:
        return None
    parts = []
    for raw_seg in raw_rel.split("/"):
        if raw_seg == "":
            continue
        try:
            seg = urllib.parse.unquote(raw_seg, encoding="utf-8", errors="strict")
        except (UnicodeDecodeError, ValueError):
            return None
        if not seg or seg in (".", "..") or "/" in seg or "\\" in seg or "\x00" in seg or ":" in seg:
            return None
        parts.append(seg)
    if not parts:
        return None
    try:
        base_resolved = Path(base).resolve()
        target = Path(base).joinpath(*parts).resolve()
        target.relative_to(base_resolved)
    except (ValueError, OSError):
        return None
    if not target.is_file():
        return None
    if allowed_extensions is not None and target.suffix.lower() not in allowed_extensions:
        return None
    return target


# ---------------------------------------------------------------------------
# 数据规范化 / 分组 / 统计
# ---------------------------------------------------------------------------
def classify_groups(artist):
    """返回 (groups, primary_group)。groups 为主分组在前的列表；无法归类为 'other'。"""
    text = " ".join([to_str(artist.get("category"))] + [to_str(c) for c in (artist.get("categories") or [])]).casefold()
    scores = {}
    for group, keywords in GROUP_KEYWORDS.items():
        scores[group] = sum(1 for kw in keywords if kw in text)
    if artist.get("is_artist") and scores["artist"] == 0:
        scores["artist"] = 0.5
    matched = [group for group in GROUP_ORDER if scores[group] > 0]
    if not matched:
        return [], "other"
    best = max(scores[g] for g in matched)
    tied = [g for g in matched if abs(scores[g] - best) < 1e-9]
    primary = min(tied, key=lambda g: GROUP_TIE_ORDER.index(g))
    ordered = [primary] + [g for g in GROUP_ORDER if g in matched and g != primary]
    return ordered, primary


def _collect_aliases(src):
    items = []
    for key in ("aliases", "alias", "aka", "also_known_as", "other_names", "other_name"):
        value = src.get(key)
        if isinstance(value, str):
            items.extend(part.strip() for part in re.split(r"[,，、;；/|｜\n]+", value) if part.strip())
        elif isinstance(value, (list, tuple, set)):
            for entry in value:
                if isinstance(entry, str) and entry.strip():
                    items.append(entry.strip())
    return dedupe_strings(items)


def _normalize_works(src):
    raw_works = src.get("representative_works")
    if not isinstance(raw_works, list):
        raw_works = []
    works = []
    for entry in raw_works:
        if isinstance(entry, str):
            entry = {"image": entry}
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        item["image"] = norm_image_ref(
            entry.get("image") or entry.get("cover") or entry.get("src") or entry.get("file") or ""
        )
        item["title"] = to_str(entry.get("title") or entry.get("name") or "").strip()
        item["likes"] = to_int(entry.get("likes", entry.get("liked_count", entry.get("like_count", 0))), 0)
        item["url"] = to_str(entry.get("url") or entry.get("link") or entry.get("source_url") or "").strip()
        works.append(item)
    return works


def _normalize_links(src):
    raw = src.get("social_links")
    if isinstance(raw, dict):
        raw = [{"label": k, "url": v} for k, v in raw.items()]
    if not isinstance(raw, list):
        raw = []
    links = []
    for entry in raw:
        if isinstance(entry, str):
            if entry.strip():
                links.append({"label": "主页", "url": entry.strip()})
            continue
        if not isinstance(entry, dict):
            continue
        url = to_str(entry.get("url") or entry.get("link") or entry.get("href") or "").strip()
        if not url:
            continue
        item = dict(entry)
        item["label"] = to_str(entry.get("label") or entry.get("name") or entry.get("title") or "").strip() or "主页"
        item["url"] = url
        links.append(item)
    return links


def _crawler_module():
    """懒加载 app/crawler.py；模块暂缺时调用方使用本地兜底逻辑。"""
    try:
        import crawler as crawler_engine
        return crawler_engine
    except Exception:
        return None


TWITTER_RESERVED = {
    "i", "home", "search", "explore", "intent", "share", "login", "signup",
    "settings", "notifications", "messages", "hashtag", "compose", "account",
    "tos", "privacy", "logout", "download", "following", "followers",
}


def _pixiv_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw
    candidate = raw if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) else "https://" + raw
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme.casefold() not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").casefold()
    if host != "pixiv.net" and not host.endswith(".pixiv.net"):
        return ""
    match = re.fullmatch(r"/(?:[A-Za-z]{2}/)?users/(\d{1,20})(?:/.*)?", parsed.path)
    if match:
        return match.group(1)
    return ""


def _twitter_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) or "/" in raw:
        candidate = raw if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw) else "https://" + raw
        try:
            parsed = urllib.parse.urlsplit(candidate)
        except ValueError:
            return ""
        if parsed.scheme.casefold() not in ("http", "https"):
            return ""
        host = (parsed.hostname or "").casefold()
        if not (
            host == "x.com" or host.endswith(".x.com")
            or host == "twitter.com" or host.endswith(".twitter.com")
        ):
            return ""
        segments = [item for item in parsed.path.split("/") if item]
        if not segments:
            return ""
        first = urllib.parse.unquote(segments[0]).lstrip("@")
        if not first or first.casefold() in TWITTER_RESERVED:
            return ""
        handle = first
    else:
        handle = raw.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", handle):
        return ""
    if handle.casefold() in TWITTER_RESERVED:
        return ""
    return handle


def _gelbooru_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    value = raw
    if re.match(r"^https?://", raw, re.I) or "gelbooru.com" in raw.casefold():
        try:
            parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        except ValueError:
            return ""
        tags = query.get("tags") or query.get("tag") or []
        value = " ".join(str(item) for item in tags).strip()
    if value.lower().startswith("tags="):
        value = value[5:]
    value = re.sub(r"\s+", " ", value).strip()
    if not value or len(value) > 200:
        return ""
    return value


def _artstation_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.match(r"^https?://", raw, re.I) or "artstation.com" in raw.casefold():
        try:
            parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
        except ValueError:
            return ""
        host = (parsed.hostname or "").casefold()
        if host != "artstation.com" and not host.endswith(".artstation.com"):
            return ""
        segments = [urllib.parse.unquote(item) for item in parsed.path.split("/") if item]
        if segments and segments[0].casefold() in ("users", "user", "artists"):
            segments = segments[1:]
        if not segments:
            return ""
        value = segments[0]
        if value.casefold() in {
            "artwork", "artworks", "projects", "project", "search", "collections",
            "marketplace", "about", "jobs", "learning", "blog", "contests",
            "challenges", "print", "prints", "followers", "following", "likes",
        }:
            return ""
    else:
        value = raw.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,39}", value):
        return ""
    return value


def _bilibili_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "bilibili.com" in raw.casefold() or "b23.tv" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host == "b23.tv" or host.endswith(".b23.tv"):
        return ""  # 短链需要解析，不能静态确认 UID
    if host != "bilibili.com" and not host.endswith(".bilibili.com"):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    if host == "space.bilibili.com":
        candidate = segments[0] if segments else ""
    else:
        if len(segments) >= 2 and segments[0].casefold() == "space":
            candidate = segments[1]
        elif len(segments) >= 2 and segments[0].casefold() == "space" and segments[1].casefold() == "space":
            candidate = ""
        else:
            candidate = ""
    if not re.fullmatch(r"\d{1,20}", candidate or "") or int(candidate) <= 0:
        return ""
    return candidate


def _mihuashi_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "mihuashi.com" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host != "mihuashi.com" and not host.endswith(".mihuashi.com"):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    if len(segments) >= 2 and segments[0].casefold() in ("profiles", "users") and re.fullmatch(r"\d{1,20}", segments[1]):
        if int(segments[1]) > 0:
            return segments[1]
    return ""


def _weibo_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw if int(raw) > 0 else ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "weibo.com" in raw.casefold() or "weibo.cn" in raw.casefold())
    if not is_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw if re.match(r"^https?://", raw, re.I) else "https://" + raw)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if not (host == "weibo.com" or host.endswith(".weibo.com") or host == "weibo.cn" or host.endswith(".weibo.cn")):
        return ""
    segments = [item for item in parsed.path.split("/") if item]
    candidate = ""
    if segments:
        first = segments[0].casefold()
        if first in ("u", "profile") and len(segments) >= 2:
            candidate = segments[1]
        elif first.isdigit():
            candidate = segments[0]
    if not re.fullmatch(r"\d{1,20}", candidate or "") or int(candidate) <= 0:
        return ""
    return candidate


def _xiaohongshu_target_value(text):
    raw = to_str(text).strip()
    if not raw:
        return ""
    is_url = bool(re.match(r"^https?://", raw, re.I) or "xiaohongshu.com" in raw.casefold() or "xhslink.com" in raw.casefold())
    if not is_url:
        return ""
    normalized = raw if re.match(r"^https?://", raw, re.I) else "https://" + raw
    try:
        parsed = urllib.parse.urlsplit(normalized)
    except ValueError:
        return ""
    host = (parsed.hostname or "").casefold()
    if host == "xhslink.com" or host.endswith(".xhslink.com"):
        if not parsed.path.strip("/"):
            return ""
        return normalized
    if host != "xiaohongshu.com" and not host.endswith(".xiaohongshu.com"):
        return ""
    match = re.match(
        r"^/(?:(?:explore|discovery/item)/([0-9a-fA-F]{10,40})|user/profile/([0-9a-fA-F]{8,40}))/?$",
        parsed.path,
    )
    if not match:
        return ""
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    token = str((query.get("xsec_token") or [""])[0]).strip()
    if not token:
        return ""
    return normalized


_TARGET_VALUE_PARSERS = {
    "pixiv": _pixiv_target_value,
    "twitter": _twitter_target_value,
    "gelbooru": _gelbooru_target_value,
    "artstation": _artstation_target_value,
    "bilibili": _bilibili_target_value,
    "mihuashi": _mihuashi_target_value,
    "weibo": _weibo_target_value,
    "xiaohongshu": _xiaohongshu_target_value,
}


def _normalize_crawler_targets(value, strict=True):
    """清洗三平台爬虫目标；strict=False 用于读取历史数据（跳过脏项）。"""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        if strict:
            raise ValueError("targets 必须是对象，包含 %s 数组。" % " / ".join(CRAWLER_PLATFORMS))
        value = {}
    result = {}
    for platform in CRAWLER_PLATFORMS:
        label = CRAWLER_LABELS[platform]
        raw = value.get(platform, [])
        if raw is None:
            raw = []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, (list, tuple)):
            if strict:
                raise ValueError("%s 目标必须是字符串数组。" % label)
            raw = []
        cleaned = []
        seen = set()
        parser = _TARGET_VALUE_PARSERS[platform]
        for item in raw:
            if not isinstance(item, str):
                if strict:
                    raise ValueError("%s 目标必须是字符串。" % label)
                continue
            text = item.strip()
            if not text:
                continue
            parsed = parser(text)
            if not parsed:
                if strict:
                    hint = CRAWLER_TARGET_HINTS.get(platform)
                    if hint:
                        raise ValueError("%s 目标格式不正确：%s（%s）" % (label, text[:60], hint))
                    raise ValueError("%s 目标格式不正确：%s" % (label, text[:60]))
                continue
            key = parsed.casefold()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(parsed)
        if len(cleaned) > CRAWLER_MAX_TARGETS:
            if strict:
                raise ValueError("%s 目标最多 %d 个。" % (label, CRAWLER_MAX_TARGETS))
            cleaned = cleaned[:CRAWLER_MAX_TARGETS]
        result[platform] = cleaned
    return result


def _targets_active(targets):
    return bool(targets and any(targets.get(platform) for platform in CRAWLER_PLATFORMS))


def _suggest_targets_local(artist):
    """从 artist 的 profile_url / social_links 推导爬虫目标（不访问网络）。"""
    src = artist if isinstance(artist, dict) else {}
    urls = []
    profile = to_str(src.get("profile_url")).strip()
    if profile:
        urls.append(profile)
    for key in ("social_links", "custom_links"):
        for entry in src.get(key) or []:
            if isinstance(entry, dict):
                url = to_str(entry.get("url") or entry.get("link") or "").strip()
                if url:
                    urls.append(url)
    found = {platform: [] for platform in CRAWLER_PLATFORMS}
    seen = {platform: set() for platform in CRAWLER_PLATFORMS}

    def add(platform, raw_value):
        parsed = _TARGET_VALUE_PARSERS[platform](raw_value)
        if not parsed:
            return
        key = parsed.casefold()
        if key not in seen[platform]:
            seen[platform].add(key)
            found[platform].append(parsed)

    for url in urls:
        low = url.casefold()
        if "pixiv.net" in low:
            add("pixiv", url)
        elif "twitter.com" in low or "x.com" in low:
            add("twitter", url)
        elif "gelbooru.com" in low:
            add("gelbooru", url)
        elif "artstation.com" in low:
            add("artstation", url)
        elif "bilibili.com" in low or "b23.tv" in low:
            add("bilibili", url)
        elif "mihuashi.com" in low:
            add("mihuashi", url)
        elif "weibo.com" in low or "weibo.cn" in low:
            add("weibo", url)
        elif "xiaohongshu.com" in low or "xhslink.com" in low:
            add("xiaohongshu", url)
    # 部分旧档案只有字段，没有可解析链接
    pixiv_id = to_str(src.get("pixiv_id")).strip()
    if pixiv_id and re.fullmatch(r"\d{1,20}", pixiv_id):
        add("pixiv", pixiv_id)
    for candidate in (src.get("handle"), src.get("twitter_id"), src.get("twitter")):
        if candidate:
            add("twitter", to_str(candidate))
    for platform in CRAWLER_PLATFORMS:
        found[platform] = found[platform][:CRAWLER_MAX_TARGETS]
    return found


def _suggest_crawler_targets(artist):
    """优先使用 crawler.suggest_targets，再与本地兜底结果合并。"""
    local = _suggest_targets_local(artist)
    module = _crawler_module()
    if module is not None and hasattr(module, "suggest_targets"):
        try:
            raw = module.suggest_targets(artist)
            remote = _normalize_crawler_targets(raw, strict=False)
        except Exception:
            remote = None
        if remote:
            for platform in CRAWLER_PLATFORMS:
                seen = {v.casefold() for v in remote[platform]}
                for value in local[platform]:
                    if value.casefold() not in seen:
                        remote[platform].append(value)
                        seen.add(value.casefold())
            return {platform: remote[platform][:CRAWLER_MAX_TARGETS] for platform in CRAWLER_PLATFORMS}
    return local


def _normalize_custom_links(src):
    """读取时宽松规范化 custom_links。"""
    raw = src.get("custom_links") if isinstance(src, dict) else []
    if not isinstance(raw, list):
        return []
    links = []
    seen = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = to_str(entry.get("url") or entry.get("link") or entry.get("href") or "").strip()
        if not url or len(url) > MAX_CUSTOM_LINK_URL or not re.match(r"^https?://", url, re.I):
            continue
        key = url.casefold()
        if key in seen:
            continue
        label = to_str(entry.get("label") or entry.get("name") or entry.get("title") or "").strip()[:MAX_CUSTOM_LINK_LABEL] or "链接"
        seen.add(key)
        links.append({"label": label, "url": url})
        if len(links) >= MAX_CUSTOM_LINKS:
            break
    return links


def validate_custom_links(value):
    if not isinstance(value, list):
        raise ApiError(400, "invalid_custom_links", "custom_links 必须是数组。")
    if len(value) > MAX_CUSTOM_LINKS:
        raise ApiError(400, "invalid_custom_links", "自定义链接最多 %d 条（当前 %d 条）。" % (MAX_CUSTOM_LINKS, len(value)))
    cleaned = []
    seen = set()
    for entry in value:
        if not isinstance(entry, dict):
            raise ApiError(400, "invalid_custom_links", "每条自定义链接必须是包含 label 与 url 的对象。")
        url_raw = entry.get("url")
        if not isinstance(url_raw, str):
            raise ApiError(400, "invalid_custom_links", "自定义链接的 url 必须是字符串。")
        url = url_raw.strip()
        if not url:
            raise ApiError(400, "invalid_custom_links", "自定义链接的 url 不能为空。")
        if len(url) > MAX_CUSTOM_LINK_URL:
            raise ApiError(400, "invalid_custom_links", "自定义链接最多 %d 个字符。" % MAX_CUSTOM_LINK_URL)
        if not re.match(r"^https?://", url, re.I):
            raise ApiError(400, "invalid_custom_links", "自定义链接需要以 http:// 或 https:// 开头。")
        label_raw = entry.get("label")
        if label_raw is None:
            label_raw = ""
        if not isinstance(label_raw, str):
            raise ApiError(400, "invalid_custom_links", "自定义链接的 label 必须是字符串。")
        label = re.sub(r"\s+", " ", label_raw.strip()) or "链接"
        if len(label) > MAX_CUSTOM_LINK_LABEL:
            raise ApiError(400, "invalid_custom_links", "自定义链接名称最多 %d 个字符。" % MAX_CUSTOM_LINK_LABEL)
        key = url.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"label": label, "url": url})
    return cleaned


def normalize_main_tag(value):
    """把主标签/旧分类值归一化为门类；无法识别返回空字符串。"""
    text = to_str(value).strip()
    if not text:
        return ""
    low = text.casefold()
    for tag in MAIN_TAG_ORDER:
        if tag.casefold() == low:
            return tag
    for alias, target in MAIN_TAG_ALIASES.items():
        if to_str(alias).strip().casefold() == low and target in MAIN_TAG_ORDER:
            return target
    return ""


def infer_main_tag_for_artist(platform, name, bio, tags, works):
    """旧数据缺失 main_tag 时按平台与文本推断；导入数据由 importers 负责推断。"""
    if url_importers is not None and hasattr(url_importers, "infer_main_tag"):
        try:
            titles = " ".join(to_str(w.get("title")) for w in works)
            return url_importers.infer_main_tag(platform, name, bio, " ".join(tags), titles)
        except Exception:
            pass
    return "插画师" if platform == "pixiv" else "未分类"


def normalize_artist(raw, index=0, folders=None):
    """把数据中的一条 artist 规范化，同时保留原始额外字段（如 eagle_folder_id）。

    ``folders`` 传入文件夹列表时，返回的 ``folder_id`` 为 effective 归属（显式合法
    folder_id 优先，否则按 main_tag 映射默认根）；不传时保留原始显式 folder_id。
    ``is_favorite`` / ``is_pinned`` / ``is_master`` 默认 False；原始字段仍按原结构保留。
    """
    src = raw if isinstance(raw, dict) else {}
    aid = to_str(src.get("id")).strip() or "artist_%03d" % (index + 1)
    name = to_str(src.get("name") or src.get("nickname") or "").strip() or "未命名创作者"
    category = to_str(src.get("category")).strip()
    categories = str_list(src.get("categories", []), split_string=False)
    if category and category.casefold() not in {c.casefold() for c in categories}:
        categories = [category] + categories
    platform_raw = to_str(src.get("platform")).strip()
    platform = platform_raw.lower() or "unknown"
    platform_label = to_str(src.get("platform_label")).strip() or PLATFORM_LABELS.get(platform, platform_raw or "其他")

    stats_raw = src.get("stats") if isinstance(src.get("stats"), dict) else {}
    stats = {
        "followers": to_int(stats_raw.get("followers", stats_raw.get("fans")), 0),
        "following": to_int(stats_raw.get("following", stats_raw.get("follows")), 0),
        "likes_collects": to_int(stats_raw.get("likes_collects", stats_raw.get("interaction")), 0),
        "posted": to_int(stats_raw.get("posted", stats_raw.get("notes")), 0),
    }

    tags = str_list(src.get("tags", []), split_string=True)
    style_tags = str_list(src.get("style_tags", []), split_string=True)
    works = _normalize_works(src)
    links = _normalize_links(src)
    crawler_targets = _normalize_crawler_targets(src.get("crawler_targets"), strict=False)
    custom_links = _normalize_custom_links(src)
    crawler_count = max(0, to_int(src.get("crawler_count"), 0))
    crawler_last = to_str(src.get("crawler_last") or "").strip()

    fo_raw = src.get("following_order")
    has_order = fo_raw not in (None, "")
    following_order = to_int(fo_raw, 9999) if has_order else 9999
    if following_order < 0:
        following_order = 9999
    is_following = as_bool(src.get("is_following"), default=has_order)
    unread_count = max(0, to_int(src.get("unread_count"), 0))
    main_tag = normalize_main_tag(src.get("main_tag"))
    if not main_tag:
        for candidate in [category] + categories:
            main_tag = normalize_main_tag(candidate)
            if main_tag:
                break
    if not main_tag:
        main_tag = infer_main_tag_for_artist(platform, name, to_str(src.get("bio") or src.get("desc") or ""), tags, works)
    is_artist = as_bool(src.get("is_artist"), default=(main_tag == "插画师"))
    is_favorite = as_bool(src.get("is_favorite"), default=False)
    is_pinned = as_bool(src.get("is_pinned"), default=False)
    is_master = as_bool(src.get("is_master"), default=False)
    # 颜色标签为后加字段：历史数据缺失/非字符串/非 8 色键时按无颜色 "" 返回，不回写磁盘。
    raw_color = src.get("color")
    color = raw_color if isinstance(raw_color, str) and raw_color in ARTIST_COLORS else ""
    raw_folder_id = to_str(src.get("folder_id")).strip()
    effective_folder_id = raw_folder_id
    if folders is not None and folders_api is not None:
        effective_folder_id = folders_api.effective_folder_id(
            {"folder_id": raw_folder_id, "main_tag": main_tag, "category": category, "categories": categories},
            folders,
        )
    sub_tags = []
    if categories_api is not None:
        try:
            raw_sub_tags = src.get("sub_tags")
            sub_tags = categories_api.normalize_sub_tags(raw_sub_tags if raw_sub_tags is not None else [])
        except (ValueError, TypeError):
            # 存量脏数据不应让整个列表/详情接口失败；按空数组降级，等待用户或 DSH 重新标注。
            sub_tags = []

    out = dict(src)
    out.update({
        "id": aid,
        "name": name,
        "main_tag": main_tag,
        "category": category,
        "categories": categories,
        "platform": platform,
        "platform_label": platform_label,
        "profile_url": to_str(src.get("profile_url") or src.get("url") or "").strip(),
        "avatar": norm_image_ref(src.get("avatar") or src.get("avatar_url") or ""),
        "bio": to_str(src.get("bio") or src.get("desc") or "").strip(),
        "location": to_str(src.get("location") or src.get("ip_location") or "").strip(),
        "stats": stats,
        "tags": tags,
        "style_tags": style_tags,
        "sub_tags": sub_tags,
        "folder_id": effective_folder_id,
        "is_favorite": is_favorite,
        "is_pinned": is_pinned,
        "is_master": is_master,
        "color": color,
        "aliases": _collect_aliases(src),
        "representative_works": works,
        "social_links": links,
        "custom_links": custom_links,
        "crawler_targets": crawler_targets,
        "crawler_active": _targets_active(crawler_targets),
        "crawler_count": crawler_count,
        "crawler_last": crawler_last,
        "following_order": following_order,
        "is_following": is_following,
        "unread_count": unread_count,
        "is_artist": is_artist,
        "last_updated": to_str(src.get("last_updated") or "").strip(),
        "notes_note": to_str(src.get("notes_note") or "").strip(),
        "eagle_folder_id": to_str(src.get("eagle_folder_id") or "").strip(),
        "work_likes": sum(w.get("likes", 0) for w in works),
        "work_count": len(works),
    })
    groups, primary = classify_groups(out)
    out["groups"] = groups
    out["primary_group"] = primary
    return out


def search_haystack(artist):
    parts = [
        artist.get("name", ""),
        artist.get("main_tag", ""),
        artist.get("bio", ""),
        artist.get("category", ""),
        " ".join(artist.get("categories") or []),
        " ".join(artist.get("aliases") or []),
        " ".join(artist.get("tags") or []),
        " ".join(artist.get("style_tags") or []),
        artist.get("platform", ""),
        artist.get("platform_label", ""),
        artist.get("notes_note", ""),
        artist.get("location", ""),
    ]
    parts.extend(to_str(w.get("title")) for w in (artist.get("representative_works") or []))
    return " ".join(parts).casefold()


def compute_stats(artists):
    total = len(artists)
    artist_count = sum(1 for a in artists if a.get("is_artist"))
    platforms = {}
    for artist in artists:
        key = artist.get("platform") or "unknown"
        platforms[key] = platforms.get(key, 0) + 1
    parsed = [(parse_dt(a.get("last_updated")), a.get("last_updated")) for a in artists]
    parsed = [p for p in parsed if p[0] is not None]
    last_updated = max(parsed, key=lambda p: p[0])[1] if parsed else None
    return {
        "total_artists": total,
        "artists": artist_count,
        "influencers": total - artist_count,
        "platforms": platforms,
        "total_works": sum(len(a.get("representative_works") or []) for a in artists),
        "total_following": sum((a.get("stats") or {}).get("following", 0) for a in artists),
        "total_followers": sum((a.get("stats") or {}).get("followers", 0) for a in artists),
        "unread_total": sum(a.get("unread_count", 0) for a in artists),
        "unread_artists": sum(1 for a in artists if a.get("unread_count", 0) > 0),
        "last_updated": last_updated,
        "work_likes_total": sum(a.get("work_likes", 0) for a in artists),
    }


def empty_stats():
    return {
        "total_artists": 0,
        "artists": 0,
        "influencers": 0,
        "platforms": {},
        "total_works": 0,
        "total_following": 0,
        "total_followers": 0,
        "unread_total": 0,
        "unread_artists": 0,
        "last_updated": None,
        "work_likes_total": 0,
    }


def build_stats(doc, artists):
    computed = compute_stats(artists)
    raw_stats = doc.get("stats") if isinstance(doc, dict) and isinstance(doc.get("stats"), dict) else {}
    # 计数与平台分布以当前 artists 实时计算为准，避免旧 stats 与新导入/删除不一致。
    meta = dict(raw_stats)
    meta.update(computed)
    meta["last_updated"] = to_str(computed.get("last_updated") or doc.get("generated_at") or "") or None
    return meta


def empty_facets():
    return {
        "main_tags": [],
        "categories": [],
        "platforms": [],
        "tags": [],
        "style_tags": [],
        "groups": [{"key": g, "label": GROUP_LABELS[g], "count": 0} for g in GROUP_ORDER],
        "other": 0,
        "total": 0,
        "total_works": 0,
    }


def build_facets(artists):
    main_counts = {}
    category_counts = {}
    platform_counts = {}
    platform_labels = {}
    tag_counts = {}
    group_counts = {g: 0 for g in GROUP_ORDER}
    for artist in artists:
        main_tag = normalize_main_tag(artist.get("main_tag")) or "未分类"
        main_counts[main_tag] = main_counts.get(main_tag, 0) + 1
        seen = set()
        for cat in [artist.get("category", "")] + list(artist.get("categories") or []):
            cat = to_str(cat).strip()
            key = cat.casefold()
            if cat and key not in seen:
                seen.add(key)
                category_counts[cat] = category_counts.get(cat, 0) + 1
        platform = artist.get("platform") or "unknown"
        platform_counts[platform] = platform_counts.get(platform, 0) + 1
        platform_labels[platform] = artist.get("platform_label") or PLATFORM_LABELS.get(platform, platform)
        seen = set()
        for tag in list(artist.get("style_tags") or []):
            tag = to_str(tag).strip()
            key = tag.casefold()
            if tag and key not in seen:
                seen.add(key)
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        for group in artist.get("groups") or []:
            if group in group_counts:
                group_counts[group] += 1
    return {
        "main_tags": [
            {"value": name, "count": main_counts[name]}
            for name in MAIN_TAG_ORDER
            if main_counts.get(name, 0) > 0
        ],
        "categories": [
            {"value": name, "count": count}
            for name, count in sorted(category_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "platforms": [
            {"value": key, "label": platform_labels.get(key, key), "count": count}
            for key, count in sorted(platform_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "tags": [
            {"value": tag, "count": count}
            for tag, count in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
        ],
        "style_tags": [
            {"value": tag, "count": count}
            for tag, count in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
        ],
        "groups": [
            {"key": group, "label": GROUP_LABELS[group], "count": group_counts.get(group, 0)}
            for group in GROUP_ORDER
        ],
        "other": sum(1 for a in artists if not a.get("groups")),
        "total": len(artists),
        "total_works": sum(len(a.get("representative_works") or []) for a in artists),
    }


def normalize_group_filter(value):
    """把 group 参数 / 分组别名映射到内部 key；'all' 返回 ''；未知返回 None。"""
    text = to_str(value).strip()
    if not text or text.casefold() in ("all", "全部", "*"):
        return ""
    return GROUP_ALIASES.get(text.casefold(), GROUP_ALIASES.get(text))


def filter_artists(artists, q="", category="", platform="", tag="", group="", main=""):
    tokens = [tok for tok in re.split(r"\s+", to_str(q).strip().casefold()) if tok]
    category_text = to_str(category).strip()
    platform_values = {p.strip().casefold() for p in to_str(platform).split(",") if p.strip()}
    tag_values = {t.strip().casefold() for t in re.split(r"[,，]+", to_str(tag)) if t.strip()}
    group_key = normalize_group_filter(group)
    main_text = to_str(main).strip()
    main_wanted = ""
    if main_text and main_text.casefold() not in ("all", "全部", "*"):
        main_wanted = normalize_main_tag(main_text) or main_text.casefold()
    category_group = ""
    if category_text and category_text.casefold() not in ("all", "全部", "*"):
        lowered = category_text.casefold()
        if lowered in CATEGORY_GROUP_ALIASES:
            category_group = CATEGORY_GROUP_ALIASES[lowered]
        elif category_text in CATEGORY_GROUP_ALIASES:
            category_group = CATEGORY_GROUP_ALIASES[category_text]
    result = []
    for artist in artists:
        if main_wanted:
            artist_main = normalize_main_tag(artist.get("main_tag")) or "未分类"
            if artist_main.casefold() != main_wanted.casefold():
                continue
        if category_group:
            if category_group not in (artist.get("groups") or []):
                continue
        elif category_text and category_text.casefold() not in ("all", "全部", "*"):
            wanted = category_text.casefold()
            candidate = {to_str(c).casefold() for c in [artist.get("category", "")] + list(artist.get("categories") or [])}
            if wanted not in candidate:
                continue
        if group_key and group_key not in (artist.get("groups") or []):
            continue
        if platform_values:
            pkey = to_str(artist.get("platform")).casefold()
            plabel = to_str(artist.get("platform_label")).casefold()
            aliases = {pkey, plabel}
            if pkey == "xiaohongshu":
                aliases.add("小红书")
            if pkey == "pixiv":
                aliases.add("p站")
            if pkey == "twitter":
                aliases.update({"x", "推特", "twitter/x"})
            if not (aliases & platform_values):
                continue
        if tag_values:
            artist_tags = {to_str(t).casefold() for t in list(artist.get("style_tags") or [])}
            if not (artist_tags & tag_values):
                continue
        if tokens:
            haystack = search_haystack(artist)
            if not all(tok in haystack for tok in tokens):
                continue
        result.append(artist)
    return result


SORT_VALUES = {
    "following_order": "following_order", "order": "following_order", "following": "following_order", "关注顺序": "following_order", "": "following_order",
    "followers": "followers", "fans": "followers", "粉丝数": "followers",
    "work_likes": "work_likes", "likes": "work_likes", "作品点赞": "work_likes",
    "recent": "recent", "updated": "recent", "last_updated": "recent", "最近更新": "recent",
    "name": "name", "姓名": "name",
    "works": "works", "作品数": "works",
    "unread": "unread", "未读": "unread",
}


def normalize_sort(value):
    text = to_str(value).strip()
    if not text:
        return "following_order"
    return SORT_VALUES.get(text, SORT_VALUES.get(text.casefold(), "following_order"))


def sort_artists(artists, sort_key):
    key = normalize_sort(sort_key)
    if key == "followers":
        return sorted(artists, key=lambda a: (-(a.get("stats") or {}).get("followers", 0), a.get("following_order", 9999)))
    if key == "work_likes":
        return sorted(artists, key=lambda a: (-a.get("work_likes", 0), -(a.get("stats") or {}).get("followers", 0), a.get("following_order", 9999)))
    if key == "recent":
        def recent_key(a):
            dt = parse_dt(a.get("last_updated"))
            return (0 if dt is not None else 1, -(dt.timestamp()) if dt is not None else 0.0, a.get("following_order", 9999))
        return sorted(artists, key=recent_key)
    if key == "name":
        return sorted(artists, key=lambda a: (a.get("name") or "").casefold())
    if key == "works":
        return sorted(artists, key=lambda a: (-a.get("work_count", 0), -(a.get("stats") or {}).get("followers", 0)))
    if key == "unread":
        return sorted(artists, key=lambda a: (-a.get("unread_count", 0), a.get("following_order", 9999)))
    return sorted(artists, key=lambda a: (a.get("following_order", 9999), (a.get("name") or "").casefold()))


# ---------------------------------------------------------------------------
# 数据读取 / 写回（artists.json）
# ---------------------------------------------------------------------------
def load_artists_doc(cfg):
    """返回 (doc, warning)。文件缺失/为空/损坏时 doc=None 且 warning 可读。"""
    path = cfg.artists_file
    display = cfg.display_path(path)
    if not path.exists():
        return None, "尚未生成档案数据：未找到 %s。请先运行采集/整理脚本生成画师档案；页面当前显示为空状态。" % display
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, "无法读取档案数据 %s：%s" % (display, exc)
    except UnicodeDecodeError:
        return None, "档案数据 %s 不是有效的 UTF-8 文本，无法解析。" % display
    if not raw.strip():
        return None, "档案数据文件 %s 为空，暂无可展示的档案。" % display
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, "档案数据 %s 解析失败：第 %s 行第 %s 列附近格式有误（%s）。" % (display, exc.lineno, exc.colno, exc.msg)
    if not isinstance(doc, dict):
        return None, "档案数据 %s 格式不正确：JSON 根节点应为对象。" % display
    if not isinstance(doc.get("artists"), list):
        return None, "档案数据 %s 格式不正确：缺少 artists 数组。" % display
    return doc, None


def blank_crawler_state():
    return {
        "running": False,
        "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""},
        "started_at": None,
        "finished_at": None,
        "last_error": None,
        "results": {},
        "eagle": {"triggered": False, "message": ""},
    }


def load_crawler_state_file(cfg):
    """读取 data/crawler_state.json；缺失或损坏时返回安全空状态。"""
    path = cfg.data_dir / "crawler_state.json"
    state = blank_crawler_state()
    if not path.is_file():
        return state
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return state
    if not isinstance(raw, dict):
        return state
    for key in ("running", "started_at", "finished_at", "last_error"):
        if key in raw:
            state[key] = raw[key]
    if isinstance(raw.get("current"), dict):
        current = dict(state["current"])
        current.update({k: raw["current"].get(k, current.get(k)) for k in current})
        for key in ("done", "total"):
            current[key] = max(0, to_int(current.get(key), 0))
        state["current"] = current
    if isinstance(raw.get("results"), dict):
        state["results"] = {str(k): v for k, v in raw["results"].items() if isinstance(v, dict)}
    if isinstance(raw.get("eagle"), dict):
        state["eagle"].update({
            "triggered": bool(raw["eagle"].get("triggered")),
            "message": to_str(raw["eagle"].get("message")),
        })
    state["running"] = bool(state["running"])
    return state


def _safe_id_component(value):
    text = to_str(value).strip()
    if not text or text in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", text):
        return ""
    return text


def _crawler_works_path(cfg, artist_id):
    safe = _safe_id_component(artist_id)
    if not safe:
        return None
    return cfg.data_dir / "crawler" / "works" / (safe + ".json")


_ALBUM_PAGE_SUFFIX_RE = re.compile(r"_p(\d+)$", re.IGNORECASE)
_ALBUM_SOURCES = ("pixiv", "artstation")


def annotate_album_fields(works):
    """给爬虫作品补充相册/多图分组字段（不写盘，兼容旧 works 文件）。

    Pixiv 多页作品在 works 中拆成 ``{id}_p0, {id}_p1, ...``；ArtStation 多图
    项目在展开资产后同样使用 ``{hash}_pN``。同一 base 归为一本相册：
      album_id     相册标识（Pixiv=作品数字 id；ArtStation=hash/project id）
      album_index  0 基页序号
      album_count  期望页数（至少为实际抓到的同组作品数）
      is_album     album_count > 1
    其它来源不参与相册折叠（album_count=1 / is_album=False）。
    """
    if not isinstance(works, list):
        return works
    groups = {}
    meta = {}
    for pos, work in enumerate(works):
        if not isinstance(work, dict):
            continue
        source = to_str(work.get("source") or "").strip().lower()
        album_id = ""
        idx = 0
        declared = 1
        if source in _ALBUM_SOURCES:
            if source == "pixiv":
                wid = to_str(work.get("work_id") or work.get("id") or work.get("key") or "").strip()
                m = _ALBUM_PAGE_SUFFIX_RE.search(wid)
                base = _ALBUM_PAGE_SUFFIX_RE.sub("", wid) if m else wid
                if not base:
                    base = to_str(work.get("hash_id") or "").strip()
                if m:
                    idx = int(m.group(1))
                else:
                    idx = max(0, to_int(work.get("media_index"), 1) - 1)
                declared = max(1, to_int(work.get("page_count"), 1))
            else:
                # 与抓取端 crawler_sites_art_bili 落盘的 album_id 保持一致：
                # ArtStation 的稳定作品标识是 hash_id（URL 中的 hash）；project_id
                # 是站内数字 id，只作为旧数据缺失 hash_id 时的回退。
                base = to_str(work.get("hash_id") or work.get("project_id") or "").strip()
                wid = to_str(work.get("work_id") or work.get("id") or work.get("key") or "").strip()
                m = _ALBUM_PAGE_SUFFIX_RE.search(wid)
                if not base:
                    base = _ALBUM_PAGE_SUFFIX_RE.sub("", wid) if m else wid
                if m:
                    idx = int(m.group(1))
                else:
                    idx = max(0, to_int(work.get("media_index"), 1) - 1)
                declared = max(1, to_int(work.get("assets_count") or work.get("page_count"), 1))
            album_id = base
            groups.setdefault((source, album_id), []).append(work)
            meta[id(work)] = (album_id, idx, declared, pos)
    # 实际组内数量优先（下载失败时也如实反映）；但对 Pixiv 声明页数多于实际时，
    # 仍保留声明值以便前端显示“应有 N 张”，不会把未下载的页凭空造出来。
    group_counts = {}
    for key, members in groups.items():
        declared_max = max((meta[id(w)][2] for w in members), default=1)
        group_counts[key] = max(declared_max, len(members))
    for work in works:
        if not isinstance(work, dict):
            continue
        info = meta.get(id(work))
        if info is None:
            continue
        album_id, idx, _declared, _pos = info
        count = group_counts.get((to_str(work.get("source") or "").strip().lower(), album_id), 1)
        work["album_id"] = album_id
        work["album_index"] = idx
        work["album_count"] = count
        work["is_album"] = bool(count > 1)
    return works


def load_crawler_works_doc(cfg, artist_id):
    """读取一个画师的完整作品文件；不存在返回 None。"""
    path = _crawler_works_path(cfg, artist_id)
    if path is None or not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    works = [dict(item) for item in (doc.get("works") or []) if isinstance(item, dict)]
    doc = dict(doc)
    doc["works"] = annotate_album_fields(works)
    return doc


def annotate_eagle_gallery(eagle_works, crawler_works, *, data_dir=None, base_url=None):
    """给 Eagle 画廊补充相册字段，并把 Eagle 中缺失但本地仍有缓存的爬虫作品合并进来。

    详情页在 Eagle 画廊非空时优先展示 Eagle 列表，而 Eagle 条目不携带相册信息，
    且用户清理重复项后可能缺失部分爬虫作品。此函数：
      1. 按 eagle_item_id 把 crawler_works 的 source/album_* 复制到对应 Eagle 条目；
      2. 对 Eagle 中已不存在的爬虫作品，若本地缓存仍可读取，则追加为作品（媒体走
         /api/eagle/media/<id> 的本地兜底），保证相册页完整；
      3. 对未映射的 Eagle 原生条目（如 ArtStation 导入的多图项目），按同一作品页面
         URL 归为相册（ArtStation /artwork/<hash>、Pixiv /artworks/<id>）。
    """
    if not isinstance(eagle_works, list):
        return eagle_works
    crawler_list = [w for w in (crawler_works or []) if isinstance(w, dict)]
    by_eid = {}
    for cw in crawler_list:
        eid = to_str(cw.get("eagle_item_id")).strip()
        if eid:
            by_eid.setdefault(eid, []).append(cw)
    present = set()
    out = []
    for ew in eagle_works:
        if not isinstance(ew, dict):
            continue
        w = dict(ew)
        eid = to_str(w.get("eagle_item_id") or w.get("key") or "").strip()
        present.add(eid)
        matches = by_eid.get(eid) or []
        if matches:
            cw = matches[0]
            for key in ("album_id", "album_index", "album_count", "is_album", "work_id",
                        "page_count", "media_index", "assets_count", "hash_id", "project_id"):
                if cw.get(key) not in (None, ""):
                    w[key] = cw[key]
            if cw.get("source"):
                w["source"] = to_str(cw.get("source")).strip().lower()
            if not w.get("url") and cw.get("url"):
                w["url"] = cw["url"]
        out.append(w)

    # 2) Eagle 中缺失但本地有缓存的爬虫作品：合并进画廊，避免相册/作品凭空消失。
    merged_missing = 0
    if eagle_media_api is not None:
        for cw in crawler_list:
            eid = to_str(cw.get("eagle_item_id")).strip()
            if eid and eid in present:
                continue
            if eid:
                has_media = False
                try:
                    has_media = eagle_media_api.local_fallback_media(eid, "original", data_dir=data_dir) is not None
                except Exception:
                    has_media = False
                if not has_media:
                    # Eagle 文件夹索引偶尔漏掉仍存在于磁盘的条目（如 120 件只列 117 件）；
                    # 只要 .info 媒体可读就补回画廊，避免作品从详情页凭空消失。
                    try:
                        has_media = eagle_media_api.resolve_media_file(
                            eid, "original", data_dir=data_dir,
                        ) is not None
                    except Exception:
                        has_media = False
                if not has_media:
                    continue
                present.add(eid)
                url = eagle_media_api.media_url(eid, "original", base_url)
                try:
                    thumb = eagle_media_api.media_url(eid, "thumb", base_url) if eagle_media_api.has_thumbnail(eid, data_dir=data_dir) else url
                except Exception:
                    thumb = url
                w = {
                    "key": eid,
                    "work_id": to_str(cw.get("work_id") or eid),
                    "eagle_item_id": eid,
                    "title": to_str(cw.get("title")).strip() or "Eagle 作品",
                    "image": url,
                    "thumb": thumb,
                    "width": to_int(cw.get("width"), 0),
                    "height": to_int(cw.get("height"), 0),
                    "url": to_str(cw.get("url")),
                    "source": to_str(cw.get("source")).strip().lower(),
                    "storage": "local",
                    "from_local_cache": True,
                }
            else:
                # 本地优先：尚未完成 Eagle 入库的新作品（eagle_item_id 为空）仍要显示在
                # 已有 Eagle 画廊里；图片直接走本地缓存相对路径（images/crawler/...）。
                img = to_str(cw.get("image") or "").strip()
                if not img or img.startswith(("http://", "https://")):
                    continue
                w = dict(cw)
                w["key"] = to_str(cw.get("key")) or ("local_" + to_str(cw.get("work_id") or img))
                w["storage"] = "local"
                w["from_local_cache"] = True
                w["eagle_item_id"] = ""
                w["title"] = to_str(cw.get("title")).strip() or "本地缓存作品"
                w["thumb"] = to_str(cw.get("thumb") or img)
            for key in ("album_id", "album_index", "album_count", "is_album",
                        "page_count", "media_index", "assets_count", "hash_id", "project_id"):
                if cw.get(key) not in (None, ""):
                    w[key] = cw[key]
            out.append(w)
            merged_missing += 1

    # 3) Eagle 原生条目按作品页面 URL 归组（ArtStation / Pixiv 多图）。
    groups = {}
    hints = {}
    for pos, w in enumerate(out):
        if w.get("album_id") and (w.get("is_album") or to_int(w.get("album_count"), 1) > 1):
            continue  # 已从爬虫作品继承相册信息
        url = to_str(w.get("url") or w.get("website")).strip()
        source = ""
        album_id = ""
        m = re.search(r"pixiv\.net/(?:[a-z]{2}/)?artworks/(\d+)", url, re.IGNORECASE)
        if m:
            source, album_id = "pixiv", "pixiv_" + m.group(1)
        if not album_id:
            m = re.search(r"artstation\.com/artwork/([A-Za-z0-9]+)", url, re.IGNORECASE)
            if m:
                source, album_id = "artstation", m.group(1)
        if not album_id:
            eid = to_str(w.get("eagle_item_id") or w.get("key"))
            m = re.search(r"_pixiv_(\d+)(?:_p(\d+))?$", eid, re.IGNORECASE)
            if m:
                source, album_id = "pixiv", "pixiv_" + m.group(1)
        if not album_id:
            continue
        groups.setdefault((source, album_id), []).append(pos)
        hints[pos] = (source, album_id)
    for (source, album_id), positions in groups.items():
        count = len(positions)
        if count <= 1:
            continue
        for idx, pos in enumerate(positions):
            w = out[pos]
            w["source"] = source
            w["album_id"] = album_id
            w["album_index"] = idx
            w["album_count"] = max(count, to_int(w.get("album_count"), 1))
            w["is_album"] = True

    # 4) 以「本画廊实际可见卡片数」校正相册计数：Pixiv 声明页数可能包含重复页
    #    （如 57608263 的 p9 与 p0 复用同一 Eagle 条目），或个别页在本机缺失；
    #    徽标数字必须与实际能展开的卡片数一致，避免「相册 · 10」却只能展开 9 张。
    albums = {}
    for w in out:
        aid = to_str(w.get("album_id")).strip()
        if not aid:
            continue
        src = to_str(w.get("source")).strip().lower()
        albums.setdefault((src, aid), []).append(w)
    for members in albums.values():
        count = len(members)
        for idx, w in enumerate(members):
            if count > 1:
                w["album_count"] = count
                w["is_album"] = True
                w["album_index"] = idx
            else:
                w["album_count"] = 1
                w["is_album"] = False
                w["album_index"] = 0
    return out


COVER_WORKS_LIMIT = 6
_COVER_PAGE_SUFFIX_RE = re.compile(r"_p\d+$", re.IGNORECASE)
_COVER_INDEX_SUFFIX_RE = re.compile(r"_\d+$")
_COVER_CACHE_LOCK = threading.Lock()
_COVER_CACHE = {}
_COVER_CACHE_MAX = 512


def _cover_base_work_id(work):
    """返回作品去重用的 base work_id（去掉多页后缀）。

    Pixiv 多页作品使用 ``{id}_p{0-based}``（crawler_works 中同作品各页连续）；
    Twitter/小红书/B站等来源的多图帖使用 ``{id}_{1-based}``，并带 page_count>1。
    单页作品原样返回；缺少 work_id 时退化为 key/id/url，保证仍能去重。
    """
    if not isinstance(work, dict):
        return ""
    wid = to_str(work.get("work_id") or work.get("id") or work.get("key") or "").strip()
    if not wid:
        wid = to_str(work.get("url") or work.get("page_url") or "").strip()
        return ("url:" + wid) if wid else ""
    base = _COVER_PAGE_SUFFIX_RE.sub("", wid)
    if base == wid and to_int(work.get("page_count"), 0) > 1:
        stripped = _COVER_INDEX_SUFFIX_RE.sub("", wid)
        if stripped:
            base = stripped
    return base or wid


def build_cover_works(works, limit=COVER_WORKS_LIMIT):
    """从按时间降序的 crawler_works 生成列表封面摘要（最多 limit 个不同作品）。

    每个作品只取第一张（首页）的 image（缺失时退回 thumb），按 base work_id 去重；
    返回项沿用 representative_works 的字段风格（image/thumb/url/title/likes/...），
    并附加 id、work_id（base）、page_url、original_url，方便前端直接展示。
    不修改传入的 works。
    """
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = COVER_WORKS_LIMIT
    if limit <= 0:
        return []
    items = []
    seen = set()
    for work in works or []:
        if len(items) >= limit:
            break
        if not isinstance(work, dict):
            continue
        base_id = _cover_base_work_id(work)
        if base_id and base_id in seen:
            continue
        if base_id:
            seen.add(base_id)
        image_ref = norm_image_ref(work.get("image") or work.get("thumb") or "")
        if not image_ref:
            # 首页无可展示图片：该作品不出封面，后续页也不顶替（保持“每作品第一张”语义）。
            continue
        thumb_ref = norm_image_ref(work.get("thumb") or work.get("image") or "") or image_ref
        page_url = to_str(work.get("url") or work.get("page_url") or "").strip()
        item = {key: copy.deepcopy(value) for key, value in work.items() if not str(key).startswith("_")}
        item["id"] = base_id or to_str(work.get("id") or work.get("work_id") or "").strip()
        item["work_id"] = base_id or to_str(work.get("work_id") or work.get("id") or "").strip()
        item["image"] = image_ref
        item["thumb"] = thumb_ref
        item["title"] = to_str(work.get("title") or work.get("name") or "").strip()
        item["likes"] = to_int(work.get("likes", work.get("liked_count", 0)), 0)
        item["bookmarks"] = to_int(work.get("bookmarks", work.get("bookmark_count", 0)), 0)
        item["url"] = page_url
        item["page_url"] = page_url
        item["original_url"] = to_str(work.get("original_url") or work.get("original") or "").strip()
        item["source"] = to_str(work.get("source") or "").strip()
        item["author"] = to_str(work.get("author") or "").strip()
        item.setdefault("create_date", to_str(work.get("create_date") or work.get("created_at") or ""))
        items.append(item)
    return items


def _cover_works_for(cfg, artist_id):
    """读取单个画师的封面摘要（带按文件 stat 失效的内存缓存）；无爬虫作品返回 []。"""
    path = _crawler_works_path(cfg, artist_id)
    if path is None:
        return []
    try:
        st = path.stat()
        if not path.is_file():
            return []
    except OSError:
        return []
    sig = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
    cache_key = str(path)
    with _COVER_CACHE_LOCK:
        cached = _COVER_CACHE.get(cache_key)
        if cached is not None and cached[0] == sig:
            return [copy.deepcopy(item) for item in cached[1]]
    doc = load_crawler_works_doc(cfg, artist_id)
    if doc is None:
        return []
    items = tuple(build_cover_works(doc.get("works") or []))
    with _COVER_CACHE_LOCK:
        if len(_COVER_CACHE) >= _COVER_CACHE_MAX:
            _COVER_CACHE.pop(next(iter(_COVER_CACHE)), None)
        _COVER_CACHE[cache_key] = (sig, items)
    return [copy.deepcopy(item) for item in items]


def _crawler_state_for(cfg, artist_id, works=None):
    state = load_crawler_state_file(cfg)
    entry = state.get("results", {}).get(artist_id)
    entry = entry if isinstance(entry, dict) else {}
    current = state.get("current") or {}
    running = bool(state.get("running") and current.get("artist_id") == artist_id)
    if running:
        status = "running"
        message = to_str(current.get("message")) or "正在抓取…"
    else:
        status = to_str(entry.get("status")) or ("ok" if works else "")
        message = to_str(entry.get("message"))
    count = entry.get("count")
    if count is None:
        count = len(works) if works is not None else 0
    return {
        "status": status,
        "message": message,
        "count": max(0, to_int(count, 0)),
        "updated_at": to_str(entry.get("updated_at")),
        "running": running,
    }


def _artist_media_refs(artist):
    refs = set()
    if not isinstance(artist, dict):
        return refs
    avatar = norm_image_ref(artist.get("avatar"))
    if avatar:
        refs.add(avatar)
    for work in artist.get("representative_works") or []:
        if isinstance(work, dict):
            image = norm_image_ref(work.get("image"))
            if image:
                refs.add(image)
    return refs


def _parse_byte_range(header, size):
    """解析单段 HTTP Range，返回 (start, end) 闭区间、``"unsatisfiable"`` 或 None（忽略）。

    * 仅支持单段 ``bytes=start-end`` / ``bytes=start-`` / ``bytes=-suffix``；
    * 多段、非 bytes 单位或语法不合法时返回 None，由调用方按普通 200 整文件响应；
    * 语法合法但范围越界（或空文件请求范围）返回 ``"unsatisfiable"``，由调用方返回 416。
    """
    if not isinstance(header, str):
        return None
    value = header.strip()
    if not value.lower().startswith("bytes="):
        return None
    spec = value[6:].strip()
    # 不处理多段 Range（忽略 Range 返回整文件，避免把普通文件误当 multipart 切片）。
    if not spec or "," in spec or len(spec) > 64:
        return None
    match = re.match(r"^(\d*)-(\d*)$", spec)
    if not match:
        return None
    first, last = match.group(1), match.group(2)
    if not first and not last:
        return None
    try:
        total = int(size)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return "unsatisfiable"
    if not first:
        # 后缀范围 bytes=-N：取文件末尾 N 字节（N 超过文件大小时返回整文件）。
        suffix = int(last)
        if suffix <= 0:
            return "unsatisfiable"
        start = max(0, total - suffix)
        end = total - 1
    else:
        start = int(first)
        if start >= total:
            return "unsatisfiable"
        if not last:
            end = total - 1
        else:
            end = min(int(last), total - 1)
            if end < start:
                return "unsatisfiable"
    return start, end


def _media_file_for_ref(cfg, ref):
    """把 images/... 引用安全映射到 data/images 下的真实文件；不合法/不存在返回 None。"""
    value = norm_image_ref(ref)
    if not value or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value):
        return None
    if value.startswith("images/"):
        value = value[len("images/"):]
    parts = []
    for segment in value.split("/"):
        if not segment or segment in (".", "..") or "\\" in segment or ":" in segment or "\x00" in segment:
            return None
        parts.append(segment)
    if not parts:
        return None
    try:
        media_root = cfg.media_dir.resolve()
        target = media_root.joinpath(*parts).resolve()
        target.relative_to(media_root)
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


def normalize_eagle_state(raw):
    data = dict(raw)
    folders_raw = data.get("folders")
    folders = []
    if isinstance(folders_raw, list):
        for entry in folders_raw:
            if isinstance(entry, dict):
                item = dict(entry)
                item["id"] = to_str(entry.get("id") or entry.get("folder_id") or "")
                item["name"] = to_str(entry.get("name") or entry.get("title") or "")
                item["count"] = to_int(entry.get("count", entry.get("items_imported", 0)), 0)
                if "artist_id" not in item:
                    item["artist_id"] = to_str(entry.get("artist_id") or "")
                folders.append(item)
            elif isinstance(entry, str):
                folders.append({"id": "", "name": entry, "count": 0, "artist_id": ""})
    data["folders"] = folders
    data["root_folder"] = to_str(data.get("root_folder") or "")
    data["root_folder_id"] = to_str(data.get("root_folder_id") or "")
    data["library"] = to_str(data.get("library") or "")
    data["items_imported"] = to_int(data.get("items_imported"), 0)
    data["last_sync"] = to_str(data.get("last_sync") or "")
    data["status"] = to_str(data.get("status") or "")
    data["message"] = to_str(data.get("message") or "")
    return data


def load_eagle_state(cfg):
    path = cfg.eagle_state_file
    display = cfg.display_path(path)
    if not path.exists():
        return None, "尚未同步到 Eagle：未找到 %s。点击“立即同步 Eagle”或运行 tools/eagle_sync.py 后将生成该状态文件。" % display
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, "无法读取 Eagle 状态文件 %s：%s" % (display, exc)
    if not raw.strip():
        return None, "Eagle 状态文件 %s 为空。" % display
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, "Eagle 状态文件 %s 解析失败：第 %s 行附近格式有误（%s）。" % (display, exc.lineno, exc.msg)
    if not isinstance(data, dict):
        return None, "Eagle 状态文件 %s 格式不正确：根节点应为对象。" % display
    return normalize_eagle_state(data), None


def apply_artist_main_tag_fields(raw_artist, main_tag):
    """同步 raw artist 的 canonical 主标签与 category/categories 结构（保留非主标签分类）。"""
    raw_artist["main_tag"] = main_tag
    raw_artist["category"] = main_tag
    cats = str_list(raw_artist.get("categories", []), split_string=False)
    style_cats = [c for c in cats if not normalize_main_tag(c)]
    raw_artist["categories"] = dedupe_strings([main_tag] + style_cats)


class Repo:
    """档案仓储：读取快照、查询、详情、PATCH 原子写回。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.RLock()
        self._import_lock = threading.Lock()
        self.imported_file = self.cfg.data_dir / "imported" / "artists.json"
        # 文件夹目录与画师 PATCH / 删除事务共享同一把可重入锁，避免并发拖拽与删目录互相覆盖。
        self.folder_store = (
            folders_api.FolderStore(self.cfg.data_dir, writer=atomic_write_json, lock=self._lock)
            if folders_api is not None else None
        )

    @contextmanager
    def _curated_write_guard(self):
        """所有改写 curated 档案的入口统一持跨进程共享写锁。

        锁序必须为 **curated 共享锁 → repo._lock**：先在外层取得共享锁，
        再进入进程内 RLock；退出顺序相反。DSH / sync_all / curate 使用同一
        把共享锁，因此 HTTP 写不会覆盖它们的合并结果。只读路径不经过此上下文，
        不会被长时间同步阻塞。
        """
        if acquire_curated_lock is None:
            raise ApiError(
                503, "curated_lock_unavailable",
                "跨进程写锁模块不可用（app/curated_lock.py 未加载），已拒绝写入以保护档案数据。",
            )
        try:
            with acquire_curated_lock(data_dir=str(self.cfg.data_dir), timeout=CURATED_LOCK_TIMEOUT):
                with self._lock:
                    yield
        except (_CuratedLockTimeout, _CuratedLockCancelled) as exc:
            raise ApiError(
                503, "curated_busy",
                "档案数据正在同步或写入，请稍后重试。%s" % str(exc)[:200],
                extra={"retryable": True},
            )

    def snapshot(self):
        with self._lock:
            doc, warning = load_artists_doc(self.cfg)
            if doc is None:
                return False, warning, None, []
            folders = self._folders_for_snapshot()
            artists = []
            for index, raw in enumerate(doc.get("artists") or []):
                if not isinstance(raw, dict):
                    continue
                try:
                    artists.append(normalize_artist(raw, index, folders))
                except Exception:  # 单条脏数据不应影响整库
                    traceback.print_exc()
                    continue
            return True, None, doc, artists

    # -- 自定义文件夹目录（主标签层级）辅助 ----------------------------------
    def _folder_store_required(self):
        if folders_api is None or self.folder_store is None:
            raise ApiError(503, "folders_unavailable", "文件夹目录模块不可用（app/folders.py 导入失败），暂不能使用文件夹功能。")
        return self.folder_store

    def _folders_for_snapshot(self):
        """快照/返回画师 effective folder_id 用；文件夹文件损坏时不拖垮画师列表。"""
        if folders_api is None or self.folder_store is None:
            return []
        try:
            folders, _seeded = self.folder_store.read()
            return folders
        except Exception:
            traceback.print_exc()
            return []

    def _load_folders_strict(self):
        """写操作/文件夹接口用：文件夹数据缺失时返回内存默认根（不写盘）；损坏时抛 ApiError。"""
        store = self._folder_store_required()
        try:
            folders, _seeded = store.read()
        except folders_api.FolderError as exc:
            raise ApiError(exc.status, exc.code, exc.message, extra=exc.extra)
        return folders

    def list_view(self, q="", category="", platform="", tag="", sort="", group="", limit=None, offset=0, main=""):
        available, warning, doc, artists = self.snapshot()
        if not available:
            return {
                "ok": True, "available": False, "warning": warning, "generated_at": None,
                "total": 0, "count": 0, "offset": offset, "limit": limit,
                "stats": empty_stats(), "facets": empty_facets(), "artists": [],
            }
        group_key = normalize_group_filter(group)
        if group_key is None:
            raise ApiError(400, "invalid_group", "不支持的 group 值：%s；可选 artist / outfit / coser / doll / game。" % to_str(group))
        filtered = filter_artists(artists, q=q, category=category, platform=platform, tag=tag, group=group_key or "", main=main)
        ordered = sort_artists(filtered, sort)
        total = len(ordered)
        if limit is None:
            page = ordered[offset:] if offset else ordered
        else:
            page = ordered[offset:offset + limit]
        # 列表每项附加 cover_works（最新 ≤6 个不同作品的首页摘要）；详情/统计/磁盘数据不变。
        for artist in page:
            artist["cover_works"] = _cover_works_for(self.cfg, artist.get("id"))
        return {
            "ok": True,
            "available": True,
            "warning": None,
            "generated_at": doc.get("generated_at"),
            "total": total,
            "count": len(page),
            "offset": offset,
            "limit": limit,
            "stats": build_stats(doc, artists),
            "facets": build_facets(artists),
            "artists": page,
        }

    def stats_view(self):
        available, warning, doc, artists = self.snapshot()
        now = now_local()
        if not available:
            return {
                "ok": True, "available": False, "warning": warning, "generated_at": None,
                "stats": empty_stats(), "computed": empty_stats(), "facets": empty_facets(),
                "server_time": fmt_dt(now), "server_ts": int(now.timestamp()),
            }
        return {
            "ok": True,
            "available": True,
            "warning": None,
            "generated_at": doc.get("generated_at"),
            "stats": build_stats(doc, artists),
            "computed": compute_stats(artists),
            "facets": build_facets(artists),
            "server_time": fmt_dt(now),
            "server_ts": int(now.timestamp()),
        }

    def get_view(self, artist_id, include_eagle_works=False, base_url=None):
        available, warning, doc, artists = self.snapshot()
        if not available:
            raise ApiError(404, "not_found", warning or "未找到该画师档案。", extra={"available": False})
        for artist in artists:
            if artist.get("id") == artist_id:
                works_doc = load_crawler_works_doc(self.cfg, artist_id)
                crawler_works = works_doc.get("works", []) if works_doc else []
                eagle_works = []
                if include_eagle_works and eagle_media_api is not None:
                    folder_id = to_str(artist.get("eagle_folder_id")).strip()
                    if folder_id:
                        try:
                            eagle_works = eagle_media_api.folder_works(
                                folder_id,
                                data_dir=self.cfg.data_dir,
                                base_url=base_url,
                                timeout=3.0,
                            )
                        except Exception:
                            # Eagle 未启动/超时不应拖垮画师详情；字段仍返回空列表。
                            eagle_works = []
                        if eagle_works:
                            eagle_works = annotate_eagle_gallery(
                                eagle_works, crawler_works,
                                data_dir=self.cfg.data_dir, base_url=base_url,
                            )
                linked_accounts = []
                if crawl_links_api is not None:
                    try:
                        linked_accounts = crawl_links_api.read_linked_accounts(self.cfg.data_dir, artist_id)
                    except Exception:
                        # sidecar 缺失/损坏不应拖垮画师详情；字段仍返回空列表。
                        linked_accounts = []
                return {
                    "ok": True,
                    "available": True,
                    "artist": artist,
                    "generated_at": doc.get("generated_at"),
                    "stats": build_stats(doc, artists),
                    "crawler_works": crawler_works,
                    "eagle_works": eagle_works,
                    "linked_accounts": linked_accounts,
                    "crawler_suggestions": _suggest_crawler_targets(artist),
                    "crawler_state": _crawler_state_for(self.cfg, artist_id, crawler_works),
                }
        raise ApiError(404, "not_found", "未找到该画师档案（id：%s）。" % artist_id, extra={"artist_id": artist_id})

    def feed_view(self, limit=None, only_unread=False):
        available, warning, doc, artists = self.snapshot()
        now = now_local()
        base = {"ok": True, "available": available, "warning": warning, "generated_at": doc.get("generated_at") if doc else None, "now": fmt_dt(now), "now_ts": int(now.timestamp())}
        if not available:
            base.update({"total": 0, "unread_total": 0, "unread_artists": 0, "items": [], "updates": []})
            return base

        def feed_key(artist):
            dt = parse_dt(artist.get("last_updated"))
            return (1 if artist.get("unread_count", 0) > 0 else 0, artist.get("unread_count", 0), dt.timestamp() if dt else 0.0)

        ordered = sorted(artists, key=feed_key, reverse=True)
        items = []
        for artist in ordered:
            unread = artist.get("unread_count", 0)
            works = list(artist.get("representative_works") or [])
            items.append({
                "artist_id": artist.get("id"),
                "id": artist.get("id"),
                "name": artist.get("name"),
                "avatar": artist.get("avatar"),
                "category": artist.get("category"),
                "categories": artist.get("categories"),
                "platform": artist.get("platform"),
                "platform_label": artist.get("platform_label"),
                "bio": artist.get("bio"),
                "tags": artist.get("tags"),
                "style_tags": artist.get("style_tags"),
                "unread_count": unread,
                "has_update": unread > 0,
                "last_updated": artist.get("last_updated"),
                "followers": (artist.get("stats") or {}).get("followers", 0),
                "following_order": artist.get("following_order"),
                "is_artist": artist.get("is_artist"),
                "is_following": artist.get("is_following"),
                "work_count": len(works),
                "work_likes": artist.get("work_likes", 0),
                "works": works,
                "latest_works": works[:3],
            })
        updates = [item for item in items if item["has_update"]]
        total = len(items)
        unread_total = sum(item["unread_count"] for item in items)
        if only_unread:
            items = updates
        if limit is not None:
            items = items[:limit]
        base.update({
            "total": total,
            "unread_total": unread_total,
            "unread_artists": len(updates),
            "items": items,
            "updates": updates if limit is None else updates[:limit],
        })
        return base

    @staticmethod
    def _find_existing_artist(artists, target):
        """按 id / 主页 URL / 平台用户号判断是否已建档。"""
        aid = to_str(target.get("artist_id")).strip()
        profile = to_str(target.get("profile_url")).strip().rstrip("/").casefold()
        platform = to_str(target.get("platform")).strip()
        uid = to_str(target.get("key")).strip()
        for artist in artists:
            if aid and to_str(artist.get("id")).strip() == aid:
                return artist
            if profile and to_str(artist.get("profile_url")).strip().rstrip("/").casefold() == profile:
                return artist
            if platform == "pixiv" and uid and to_str(artist.get("pixiv_id")).strip() == uid:
                return artist
            if platform == "xiaohongshu" and uid and to_str(artist.get("red_id") or artist.get("redId")).strip() == uid:
                return artist
            if platform == "twitter" and uid:
                handle = to_str(artist.get("handle")).strip().casefold()
                if handle and handle == uid.casefold():
                    return artist
                if to_str(artist.get("twitter_id")).strip() == uid:
                    return artist
                # 兼容初始档案：Twitter 链接保存在 social_links 中，没有单独的 handle 字段
                for link in artist.get("social_links") or []:
                    if not isinstance(link, dict):
                        continue
                    link_url = to_str(link.get("url")).strip().casefold()
                    tail = ""
                    if "twitter.com/" in link_url:
                        tail = link_url.split("twitter.com/", 1)[1]
                    elif "//x.com/" in link_url:
                        tail = link_url.split("//x.com/", 1)[1]
                    if not tail:
                        continue
                    linked_handle = tail.split("/", 1)[0].split("?", 1)[0].lstrip("@")
                    if linked_handle and linked_handle == uid.casefold():
                        return artist
        return None

    def import_from_url(self, url):
        """输入 Pixiv / Twitter(X) 主页链接，抓取公开资料并加入 curated + imported 镜像。"""
        if url_importers is None:
            raise ApiError(503, "import_unavailable", "导入模块不可用（缺少 requests 或 app/importers.py 加载失败），请检查运行环境。")
        if not isinstance(url, str) or not url.strip():
            raise ApiError(400, "invalid_url", "请粘贴画师的主页链接。")
        text = url.strip()
        if len(text) > 500:
            raise ApiError(400, "invalid_url", "链接过长，请检查是否粘贴了完整主页地址。")
        try:
            target = url_importers.parse_target(text)
        except url_importers.ImportFailure as exc:
            raise ApiError(exc.status, exc.code, exc.message, extra=exc.extra)
        with self._import_lock:
            available, warning, doc, artists = self.snapshot()
            if not available:
                raise ApiError(503, "data_unavailable", "档案数据尚未就绪，无法导入。%s" % (warning or ""), extra={"available": False})
            existing = self._find_existing_artist(artists, target)
            if existing is not None:
                raise ApiError(
                    409, "already_exists",
                    "「%s」已在档案库中（ID：%s），无需重复添加。" % (existing.get("name") or "该画师", existing.get("id") or ""),
                    extra={"artist_id": existing.get("id") or ""},
                )
            try:
                raw_artist, info = url_importers.fetch_profile(
                    target,
                    self.cfg.media_dir,
                    safe_mode=bool(self.settings.get().get("safe_mode", False)),
                )
            except url_importers.ImportFailure as exc:
                raise ApiError(exc.status, exc.code, exc.message, extra=exc.extra)
            except Exception as exc:
                traceback.print_exc()
                raise ApiError(502, "import_failed", "抓取画师主页失败：%s。请稍后重试，或检查网络连接。" % str(exc)[:120])
            if not isinstance(raw_artist, dict):
                raise ApiError(502, "import_failed", "抓取结果格式异常，已中止导入。")
            raw_artist = dict(raw_artist)
            raw_artist["id"] = target["artist_id"]
            raw_artist["main_tag"] = normalize_main_tag(raw_artist.get("main_tag")) or target.get("platform_label") or "未分类"
            raw_artist.setdefault("profile_url", target["profile_url"])
            raw_artist["source"] = "url_import"
            with self._curated_write_guard():
                # 并发导入时在写入前再查一次，避免重复记录。
                _, _, fresh_doc, fresh_artists = self.snapshot()
                fresh_existing = self._find_existing_artist(fresh_artists, target)
                if fresh_existing is not None:
                    raise ApiError(
                        409, "already_exists",
                        "「%s」已在档案库中（ID：%s），无需重复添加。" % (fresh_existing.get("name") or "该画师", fresh_existing.get("id") or ""),
                        extra={"artist_id": fresh_existing.get("id") or ""},
                    )
                raw_list = list((fresh_doc or doc or {}).get("artists") or [])
                raw_list.append(raw_artist)
                updated_doc = dict(fresh_doc or doc or {})
                updated_doc["artists"] = raw_list
                now_text = now_local().strftime("%Y-%m-%d %H:%M:%S")
                updated_doc["generated_at"] = now_text
                # 镜像到 data/imported/artists.json：定时同步重建 curated 时保留手动导入的画师。
                mirror = {"updated_at": now_text, "artists": []}
                if self.imported_file.is_file():
                    try:
                        old_mirror = json.loads(self.imported_file.read_text(encoding="utf-8-sig"))
                        if isinstance(old_mirror, dict) and isinstance(old_mirror.get("artists"), list):
                            mirror["artists"] = [a for a in old_mirror["artists"] if isinstance(a, dict) and to_str(a.get("id")) != raw_artist["id"]]
                    except Exception as exc:
                        print("[import] 读取导入镜像失败，将重建：%s" % exc, flush=True)
                mirror["artists"].append(raw_artist)
                self.imported_file.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(self.imported_file, mirror)
                backup_path = self.cfg.curated_dir / "artists.json.bak"
                try:
                    atomic_write_json(self.cfg.artists_file, updated_doc, backup_path=backup_path)
                except OSError as exc:
                    raise ApiError(500, "save_failed", "保存导入结果失败：%s" % exc)
                artist = normalize_artist(raw_artist, len(raw_list) - 1, self._folders_for_snapshot())
                return {
                    "ok": True,
                    "created": True,
                    "artist": artist,
                    "platform": target.get("platform"),
                    "platform_label": target.get("platform_label"),
                    "works": len(artist.get("representative_works") or []),
                    "generated_at": now_text,
                }

    def patch_artist(self, artist_id, patch):
        """校验并应用白名单修改；先备份 .bak，再原子替换 artists.json。调用方需已校验 patch。"""
        with self._curated_write_guard():
            doc, warning = load_artists_doc(self.cfg)
            if doc is None:
                raise ApiError(503, "data_unavailable", "档案数据尚未就绪，无法保存修改。%s" % (warning or ""), extra={"available": False})
            raw_list = doc.get("artists") or []
            index = None
            for i, entry in enumerate(raw_list):
                if not isinstance(entry, dict):
                    continue
                raw_id = to_str(entry.get("id")).strip()
                normalized_id = raw_id or "artist_%03d" % (i + 1)
                if normalized_id == artist_id or raw_id == artist_id:
                    index = i
                    break
            if index is None:
                raise ApiError(404, "not_found", "未找到该画师档案（id：%s），无法保存修改。" % artist_id)
            raw_artist = raw_list[index]
            if not to_str(raw_artist.get("id")).strip():
                raw_artist["id"] = artist_id

            fields = validate_artist_patch(patch)
            # folder_id 必须在改动 raw_artist 之前完成存在性校验，避免 400 时留下半成品。
            folders_for_write = None
            folder_id_patch = None
            if "folder_id" in fields:
                folders_for_write = self._load_folders_strict()
                folder_id_patch = fields["folder_id"]
                if folder_id_patch and folder_id_patch not in {f["id"] for f in folders_for_write}:
                    raise ApiError(
                        400, "invalid_folder_id",
                        "文件夹不存在或已被删除（folder_id：%s），请刷新文件夹列表后重试。" % folder_id_patch[:80],
                        extra={"folder_id": folder_id_patch},
                    )
            if "name" in fields:
                raw_artist["name"] = fields["name"]
            if "bio" in fields:
                raw_artist["bio"] = fields["bio"]
            if "profile_url" in fields:
                raw_artist["profile_url"] = fields["profile_url"]
            if "style_tags" in fields:
                raw_artist["style_tags"] = fields["style_tags"]
            if "sub_tags" in fields:
                raw_artist["sub_tags"] = fields["sub_tags"]
            if "tags" in fields:
                raw_artist["tags"] = fields["tags"]
            if "notes_note" in fields:
                raw_artist["notes_note"] = fields["notes_note"]
            if "main_tag" in fields:
                new_main = fields["main_tag"]
                raw_artist["main_tag"] = new_main
                raw_artist["category"] = new_main
                cats = str_list(raw_artist.get("categories", []), split_string=False)
                style_cats = [c for c in cats if not normalize_main_tag(c)]
                raw_artist["categories"] = dedupe_strings([new_main] + style_cats)
            if "category" in fields:
                new_category = fields["category"]
                old_category = to_str(raw_artist.get("category")).strip()
                raw_artist["category"] = new_category
                new_main = normalize_main_tag(new_category)
                if new_main:
                    raw_artist["main_tag"] = new_main
                cats = str_list(raw_artist.get("categories", []), split_string=False)
                replaced = False
                for i, cat in enumerate(cats):
                    if old_category and cat.casefold() == old_category.casefold():
                        cats[i] = new_category
                        replaced = True
                        break
                if not replaced and new_category.casefold() not in {c.casefold() for c in cats}:
                    cats.append(new_category)
                raw_artist["categories"] = dedupe_strings(cats)
            if "categories" in fields:
                cats = list(fields["categories"])
                if "category" in fields:
                    new_category = fields["category"]
                    cats = [new_category] + [c for c in cats if c.casefold() != new_category.casefold()]
                else:
                    # 让 category 保持在 categories 之中（若显式 categories 未包含它则补到最前）
                    current_category = to_str(raw_artist.get("category")).strip()
                    if current_category and current_category.casefold() not in {c.casefold() for c in cats}:
                        cats = [current_category] + cats
                raw_artist["categories"] = dedupe_strings(cats)
            # 人工通过 PATCH 编辑主标签或次分类后，原自动来源（通常为 classified_by="dsh"）
            # 不能让 DSH 再以 mode=all/ids 覆盖人工改成的另一套内置标签：已有来源标记时
            # 改记为 manual（保留 classification 历史）。无来源的旧档案不新增字段，保持
            # 仅写 main_tag/sub_tags 的既有契约；manual/user 原值保持不变。
            if "main_tag" in fields or "sub_tags" in fields:
                old_source = to_str(raw_artist.get("classified_by")).strip()
                if old_source and old_source.casefold() not in ("manual", "user"):
                    raw_artist["classified_by"] = "manual"
            if "custom_links" in fields:
                raw_artist["custom_links"] = fields["custom_links"]
            if "is_favorite" in fields:
                raw_artist["is_favorite"] = fields["is_favorite"]
            if "is_pinned" in fields:
                raw_artist["is_pinned"] = fields["is_pinned"]
            if "is_master" in fields:
                raw_artist["is_master"] = fields["is_master"]
            if "color" in fields:
                raw_artist["color"] = fields["color"]
            # 拖入/移出文件夹：文件夹归属优先，同步 canonical 主标签与 category/categories。
            if folder_id_patch is not None:
                raw_artist["folder_id"] = folder_id_patch
                if folder_id_patch:
                    assigned_main = folders_api.main_tag_for_folder(folder_id_patch, folders_for_write)
                else:
                    assigned_main = "未分类"
                apply_artist_main_tag_fields(raw_artist, assigned_main)
            elif any(key in fields for key in ("main_tag", "category", "categories")):
                # 手工改主标签：显式文件夹的根 canonical 已不匹配时，清空显式归属让它回默认根；
                # 同一根下的子文件夹（如 画师/人物画师）则保留。
                explicit_folder = to_str(raw_artist.get("folder_id")).strip()
                if explicit_folder and folders_api is not None:
                    folders_now = self._folders_for_snapshot()
                    if explicit_folder not in {f["id"] for f in folders_now}:
                        raw_artist["folder_id"] = ""
                    else:
                        root_main = folders_api.main_tag_for_folder(explicit_folder, folders_now)
                        if root_main != normalize_main_tag(raw_artist.get("main_tag")):
                            raw_artist["folder_id"] = ""

            backup_path = self.cfg.curated_dir / "artists.json.bak"
            try:
                atomic_write_json(self.cfg.artists_file, doc, backup_path=backup_path)
            except OSError as exc:
                raise ApiError(500, "save_failed", "写入档案数据失败：%s" % exc)
            # 已导入画师同时更新镜像，避免后续同步丢失手工修改。
            try:
                if self.imported_file.is_file():
                    mirror = json.loads(self.imported_file.read_text(encoding="utf-8-sig"))
                    if isinstance(mirror, dict) and isinstance(mirror.get("artists"), list):
                        changed = False
                        for i, item in enumerate(mirror["artists"]):
                            if isinstance(item, dict) and to_str(item.get("id")) == to_str(raw_artist.get("id")):
                                mirror["artists"][i] = dict(raw_artist)
                                changed = True
                                break
                        if changed:
                            mirror["updated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
                            atomic_write_json(self.imported_file, mirror)
            except Exception as exc:
                print("[patch] 更新导入镜像失败（curated 已保存）：%s" % exc, flush=True)
            artist = normalize_artist(raw_artist, index, self._folders_for_snapshot())
            return artist, self.cfg.display_path(backup_path)

    # -- 自定义文件夹目录（主标签层级） --------------------------------------
    def folders_payload(self):
        """GET /api/folders：当前文件夹树 + 画师 effective 归属计数。"""
        with self._lock:
            folders = self._load_folders_strict()
            available, warning, _doc, artists = self.snapshot()
            payload = folders_api.build_payload(folders, artists)
            if not available:
                payload["available"] = False
                payload["warning"] = warning
            return payload

    def _raise_folder_error(self, exc):
        raise ApiError(exc.status, exc.code, exc.message, extra=exc.extra)

    def create_folder(self, body):
        """POST /api/folders：新建自定义文件夹（最多 3 级）。"""
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_request", "请求体必须是 JSON 对象。")
        with self._curated_write_guard():
            folders = self._load_folders_strict()
            try:
                new_folders, created = folders_api.plan_create_folder(folders, body.get("name"), body.get("parent_id", ""))
                self._folder_store_required().save(new_folders)
            except folders_api.FolderError as exc:
                self._raise_folder_error(exc)
            except OSError as exc:
                raise ApiError(500, "folders_save_failed", "保存文件夹数据失败：%s" % exc)
            payload = self.folders_payload()
            folder = next((f for f in payload["folders"] if f["id"] == created["id"]), None)
            parent = to_str(created.get("parent_id"))
            parent_view = next((f for f in payload["folders"] if f["id"] == parent), None)
            message = "已新建文件夹「%s」。" % created["name"]
            if parent_view is not None:
                message = "已在「%s」下新建子文件夹「%s」。" % (parent_view["name"], created["name"])
            return {
                "ok": True, "message": message, "folder": folder,
                "folders": payload["folders"], "tree": payload["tree"], "max_depth": payload["max_depth"],
            }

    def rename_folder(self, folder_id, body):
        """PATCH /api/folders/<id>：重命名/移动/重排/调色（name、parent_id、order、color 均可选）。

        仅传 name 时保持历史行为；parent_id/order 支持收藏夹拖拽重挂与同级重排。
        color 支持 8 色键或空串清除；与 name/parent_id/order 可同时提交。
        """
        if not isinstance(body, dict):
            raise ApiError(400, "invalid_request", "请求体必须是 JSON 对象。")
        if not any(key in body for key in ("name", "parent_id", "order", "color")):
            raise ApiError(400, "empty_patch", "请求体需至少包含 name、parent_id、order、color 之一。")
        with self._curated_write_guard():
            folders = self._load_folders_strict()
            old = next((f for f in folders if f["id"] == folder_id), None)
            if old is None:
                raise ApiError(404, "folder_not_found", "文件夹不存在（id：%s），可能已被删除，请刷新后重试。" % str(folder_id)[:80])
            old_name = old["name"]
            old_parent = old.get("parent_id", "")
            old_color = old.get("color", "")
            kwargs = {}
            if "name" in body:
                kwargs["name"] = body.get("name")
            if "parent_id" in body:
                kwargs["parent_id"] = body.get("parent_id")
            if "order" in body:
                kwargs["order"] = body.get("order")
            if "color" in body:
                kwargs["color"] = body.get("color")
            try:
                new_folders, updated = folders_api.plan_update_folder(folders, folder_id, **kwargs)
                self._folder_store_required().save(new_folders)
            except folders_api.FolderError as exc:
                self._raise_folder_error(exc)
            except OSError as exc:
                raise ApiError(500, "folders_save_failed", "保存文件夹数据失败：%s" % exc)
            payload = self.folders_payload()
            folder = next((f for f in payload["folders"] if f["id"] == folder_id), None)
            rename_only = (
                updated["name"] != old_name
                and updated["parent_id"] == old_parent
                and "parent_id" not in body
                and "order" not in body
                and "color" not in body
            )
            if rename_only:
                message = "已将文件夹「%s」重命名为「%s」。" % (old_name, updated["name"])
            else:
                changes = []
                if updated["name"] != old_name:
                    changes.append("重命名为「%s」" % updated["name"])
                if updated["parent_id"] != old_parent:
                    if updated["parent_id"]:
                        parent_view = next(
                            (f for f in payload["folders"] if f["id"] == updated["parent_id"]), None
                        )
                        parent_name = "「%s」" % parent_view["name"] if parent_view else updated["parent_id"]
                    else:
                        parent_name = "顶层"
                    changes.append("移动到%s" % parent_name)
                if updated["parent_id"] == old_parent and "order" in body and old.get("order") != updated.get("order"):
                    changes.append("调整顺序")
                if "color" in body and updated.get("color", "") != old_color:
                    if updated.get("color", ""):
                        changes.append("设置颜色为 %s" % updated["color"])
                    else:
                        changes.append("清除颜色")
                if changes:
                    message = "已更新文件夹「%s」：%s。" % (updated["name"], "、".join(changes))
                else:
                    message = "文件夹「%s」已更新。" % updated["name"]
            return {
                "ok": True, "message": message,
                "folder": folder, "folders": payload["folders"], "tree": payload["tree"], "max_depth": payload["max_depth"],
            }

    @staticmethod
    def _snapshot_file_bytes(paths):
        snapshot = {}
        for path in paths:
            try:
                snapshot[path] = path.read_bytes() if path.is_file() else None
            except OSError:
                snapshot[path] = None
        return snapshot

    @staticmethod
    def _restore_file_bytes(snapshot):
        for path, data in snapshot.items():
            try:
                if data is None:
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_name(path.name + ".rollback.tmp")
                    tmp.write_bytes(data)
                    os.replace(tmp, path)
            except Exception:
                traceback.print_exc()

    def delete_folder(self, folder_id):
        """DELETE /api/folders/<id>：递归删除子树并把受影响画师迁到 parent（事务+回滚）。"""
        with self._curated_write_guard():
            store = self._folder_store_required()
            folders = self._load_folders_strict()
            try:
                remaining, parent_id, removed_ids = folders_api.plan_delete_folder(folders, folder_id)
            except folders_api.FolderError as exc:
                self._raise_folder_error(exc)
            removed_set = set(removed_ids)
            target = next((f for f in folders if f["id"] == folder_id), None)
            target_name = target["name"] if target else folder_id
            if parent_id:
                parent_folder = next((f for f in folders if f["id"] == parent_id), None)
                parent_name = parent_folder["name"] if parent_folder else "上级"
                new_main = folders_api.main_tag_for_folder(parent_id, folders)
            else:
                parent_name = "顶层"
                new_main = "未分类"
            # 受影响画师：effective folder_id（显式优先，其次 main_tag 默认根）落在被删子树内。
            doc, warning = load_artists_doc(self.cfg)
            if self.cfg.artists_file.is_file() and doc is None:
                raise ApiError(503, "data_unavailable", "档案数据尚未就绪，无法安全删除文件夹并迁移画师。%s" % (warning or ""), extra={"available": False})
            changed_artists = []
            if doc is not None:
                raw_list = doc.get("artists") or []
                for i, raw in enumerate(raw_list):
                    if not isinstance(raw, dict):
                        continue
                    try:
                        norm = normalize_artist(raw, i, folders)
                    except Exception:
                        traceback.print_exc()
                        continue
                    if norm.get("folder_id") not in removed_set:
                        continue
                    if not to_str(raw.get("id")).strip():
                        raw["id"] = norm["id"]
                    raw["folder_id"] = parent_id
                    apply_artist_main_tag_fields(raw, new_main)
                    changed_artists.append(raw)
            # 同步镜像（已导入画师）：先完整读入并构造，再与 curated/folders 一起事务写。
            mirror_doc = None
            mirror_changed = False
            if changed_artists and self.imported_file.is_file():
                try:
                    mirror_doc = json.loads(self.imported_file.read_text(encoding="utf-8-sig"))
                except Exception as exc:
                    raise ApiError(500, "mirror_unavailable", "导入镜像数据无法读取，已取消删除文件夹以免镜像与档案不一致：%s" % exc)
                if not isinstance(mirror_doc, dict) or not isinstance(mirror_doc.get("artists"), list):
                    raise ApiError(500, "mirror_unavailable", "导入镜像数据格式异常，已取消删除文件夹以免镜像与档案不一致。")
                changed_by_id = {to_str(a.get("id")): a for a in changed_artists}
                for i, item in enumerate(mirror_doc["artists"]):
                    if isinstance(item, dict) and to_str(item.get("id")) in changed_by_id:
                        updated = changed_by_id[to_str(item.get("id"))]
                        mirror_doc["artists"][i] = {
                            "folder_id": updated.get("folder_id", ""),
                            "main_tag": updated.get("main_tag", new_main),
                            "category": updated.get("category", new_main),
                            "categories": copy.deepcopy(updated.get("categories", [new_main, new_main])),
                        }
                        # 镜像条目可能带其他额外字段：保留并仅覆盖归属/主标签相关键。
                        merged = dict(item)
                        merged.update(mirror_doc["artists"][i])
                        mirror_doc["artists"][i] = merged
                        mirror_changed = True
            folders_doc = store.document(remaining)
            curated_path = self.cfg.artists_file
            curated_backup = self.cfg.curated_dir / "artists.json.bak"
            paths_to_snapshot = [curated_path, curated_backup, self.imported_file, store.path, store.backup_path]
            snapshot = self._snapshot_file_bytes(paths_to_snapshot)
            moved = len(changed_artists)
            try:
                if moved and doc is not None:
                    atomic_write_json(curated_path, doc, backup_path=curated_backup)
                if mirror_changed and mirror_doc is not None:
                    mirror_doc["updated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
                    atomic_write_json(self.imported_file, mirror_doc)
                atomic_write_json(store.path, folders_doc, backup_path=store.backup_path)
            except Exception as exc:
                traceback.print_exc()
                self._restore_file_bytes(snapshot)
                raise ApiError(500, "folder_delete_failed", "删除文件夹失败，已回滚档案与文件夹数据：%s" % exc)
            payload = self.folders_payload()
            message = "已删除文件夹「%s」，迁移 %d 位画师" % (target_name, moved)
            message += "到「%s」（主标签：%s）。" % (parent_name, new_main) if parent_id else "到未分类（folder_id 为空）。"
            return {
                "ok": True, "message": message, "moved": moved, "removed": len(removed_ids),
                "removed_ids": list(removed_ids), "parent_id": parent_id,
                "folders": payload["folders"], "tree": payload["tree"], "max_depth": payload["max_depth"],
            }

    # -- v2：爬虫目标 / 完整作品计数 / 快捷删除 ---------------------------------
    def _find_raw_index_locked(self, doc, artist_id):
        raw_list = doc.get("artists") or []
        for i, entry in enumerate(raw_list):
            if not isinstance(entry, dict):
                continue
            raw_id = to_str(entry.get("id")).strip()
            normalized_id = raw_id or "artist_%03d" % (i + 1)
            if normalized_id == artist_id or raw_id == artist_id:
                return raw_list, i, entry
        raise ApiError(404, "not_found", "未找到该画师档案（id：%s）。" % artist_id)

    def _sync_imported_mirror(self, raw_artist):
        try:
            if not self.imported_file.is_file():
                return
            mirror = json.loads(self.imported_file.read_text(encoding="utf-8-sig"))
            if not isinstance(mirror, dict) or not isinstance(mirror.get("artists"), list):
                return
            changed = False
            for i, item in enumerate(mirror["artists"]):
                if isinstance(item, dict) and to_str(item.get("id")) == to_str(raw_artist.get("id")):
                    mirror["artists"][i] = copy.deepcopy(raw_artist)
                    changed = True
                    break
            if changed:
                mirror["updated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
                atomic_write_json(self.imported_file, mirror)
        except Exception as exc:
            print("[mirror] 更新导入镜像失败（curated 已保存）：%s" % exc, flush=True)

    def _mutate_raw_artist(self, artist_id, mutator):
        """在锁内修改一条原始画师记录并原子写回，同时更新导入镜像。"""
        with self._curated_write_guard():
            doc, warning = load_artists_doc(self.cfg)
            if doc is None:
                raise ApiError(503, "data_unavailable", "档案数据尚未就绪，无法保存修改。%s" % (warning or ""), extra={"available": False})
            raw_list, index, raw_artist = self._find_raw_index_locked(doc, artist_id)
            if not to_str(raw_artist.get("id")).strip():
                raw_artist["id"] = artist_id
            mutator(raw_artist)
            backup_path = self.cfg.curated_dir / "artists.json.bak"
            try:
                atomic_write_json(self.cfg.artists_file, doc, backup_path=backup_path)
            except OSError as exc:
                raise ApiError(500, "save_failed", "写入档案数据失败：%s" % exc)
            self._sync_imported_mirror(raw_artist)
            artist = normalize_artist(raw_artist, index, self._folders_for_snapshot())
            return artist, self.cfg.display_path(backup_path)

    def set_crawler_targets(self, artist_id, targets):
        """保存爬虫目标；清空目标时同时重置统计。"""
        normalized = _normalize_crawler_targets(targets, strict=False)
        active = _targets_active(normalized)

        def mutate(raw_artist):
            raw_artist["crawler_targets"] = normalized
            if not active:
                raw_artist["crawler_count"] = 0
                raw_artist["crawler_last"] = ""

        return self._mutate_raw_artist(artist_id, mutate)

    def record_crawler_result(self, artist_id, count, last=None):
        def mutate(raw_artist):
            raw_artist["crawler_count"] = max(0, to_int(count, 0))
            raw_artist["crawler_last"] = to_str(last or now_local().strftime("%Y-%m-%d %H:%M:%S"))

        return self._mutate_raw_artist(artist_id, mutate)

    @staticmethod
    def _canon_url(value):
        return to_str(value).strip().rstrip("/").casefold()

    @classmethod
    def _raw_entry_matches(cls, entry, raw_artist, normalized):
        if not isinstance(entry, dict):
            return False
        raw_urls = set()
        for value in (raw_artist.get("profile_url"), normalized.get("profile_url")):
            if value:
                raw_urls.add(cls._canon_url(value))
        for link in normalized.get("social_links") or []:
            if isinstance(link, dict) and link.get("url"):
                raw_urls.add(cls._canon_url(link.get("url")))
        raw_urls.discard("")
        target_ids = set()
        for key in ("pixiv_id", "red_id", "redId", "user_id", "twitter_id", "handle", "id"):
            value = to_str(raw_artist.get(key)).strip()
            if value:
                target_ids.add(value)
                target_ids.add(value.casefold())
        for value in (
            _pixiv_target_value(normalized.get("profile_url")),
            _twitter_target_value(normalized.get("profile_url")),
        ):
            if value:
                target_ids.add(value)
                target_ids.add(value.casefold())
        profile = to_str(normalized.get("profile_url"))
        xhs = re.search(r"xiaohongshu\.com/user/profile/([0-9A-Za-z]+)", profile, re.I)
        if xhs:
            target_ids.add(xhs.group(1))
            target_ids.add(xhs.group(1).casefold())
        for key in ("profile_url", "url", "webpage", "link"):
            url = cls._canon_url(entry.get(key))
            if url and url in raw_urls:
                return True
        for key in ("user_id", "pixiv_id", "red_id", "redId", "twitter_id", "handle"):
            if key in entry:
                value = to_str(entry.get(key)).strip()
                if value and (value in target_ids or value.casefold() in target_ids):
                    return True
        return False

    def _remove_raw_records(self, raw_artist, normalized):
        """删除 data/raw 中与该画师匹配的记录；返回 (移除条数, 改动文件列表)。"""
        raw_dir = self.cfg.data_dir / "raw"
        removed_total = 0
        changed_files = []
        if not raw_dir.is_dir():
            return 0, []
        for path in sorted(raw_dir.rglob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
            removed_here = 0

            def clean_list(values):
                kept = []
                removed = 0
                for entry in values:
                    if isinstance(entry, dict) and self._raw_entry_matches(entry, raw_artist, normalized):
                        removed += 1
                    else:
                        kept.append(entry)
                return kept, removed

            if isinstance(doc, list):
                doc, removed_here = clean_list(doc)
            elif isinstance(doc, dict):
                for key in list(doc.keys()):
                    value = doc.get(key)
                    if isinstance(value, list) and any(isinstance(item, dict) for item in value):
                        cleaned, removed = clean_list(value)
                        if removed:
                            doc[key] = cleaned
                            removed_here += removed
            if removed_here:
                try:
                    atomic_write_json(path, doc)
                except OSError:
                    continue
                removed_total += removed_here
                changed_files.append(self.cfg.display_path(path))
        return removed_total, changed_files

    def remove_artist(self, artist_id):
        """删除 curated 记录、imported 镜像与 raw 记录；返回被删除的资料与原始记录。"""
        with self._curated_write_guard():
            doc, warning = load_artists_doc(self.cfg)
            if doc is None:
                raise ApiError(503, "data_unavailable", "档案数据尚未就绪，无法删除。%s" % (warning or ""), extra={"available": False})
            raw_list, index, raw_artist = self._find_raw_index_locked(doc, artist_id)
            raw_artist = copy.deepcopy(raw_artist)
            normalized = normalize_artist(raw_artist, index)
            removed_id = to_str(normalized.get("id"))
            del raw_list[index]
            doc = dict(doc)
            doc["artists"] = raw_list
            doc["generated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
            backup_path = self.cfg.curated_dir / "artists.json.bak"
            try:
                atomic_write_json(self.cfg.artists_file, doc, backup_path=backup_path)
            except OSError as exc:
                raise ApiError(500, "save_failed", "写入档案数据失败：%s" % exc)
            # 导入镜像
            try:
                if self.imported_file.is_file():
                    mirror = json.loads(self.imported_file.read_text(encoding="utf-8-sig"))
                    if isinstance(mirror, dict) and isinstance(mirror.get("artists"), list):
                        before = len(mirror["artists"])
                        mirror["artists"] = [
                            item for item in mirror["artists"]
                            if not (isinstance(item, dict) and (
                                to_str(item.get("id")) == removed_id
                                or self._raw_entry_matches(item, raw_artist, normalized)
                            ))
                        ]
                        if len(mirror["artists"]) != before:
                            mirror["updated_at"] = now_local().strftime("%Y-%m-%d %H:%M:%S")
                            atomic_write_json(self.imported_file, mirror)
            except Exception as exc:
                print("[delete] 更新导入镜像失败（curated 已保存）：%s" % exc, flush=True)
            removed_raw, raw_files = self._remove_raw_records(raw_artist, normalized)
            return {
                "artist": normalized,
                "raw_artist": raw_artist,
                "removed_raw": removed_raw,
                "raw_files": raw_files,
                "backup": self.cfg.display_path(backup_path),
            }


def validate_artist_patch(patch):
    """校验 PATCH 白名单与字段类型；返回清洗后的可写字段。"""
    if not isinstance(patch, dict):
        raise ApiError(400, "invalid_patch", "请求体必须是 JSON 对象。")
    if not patch:
        raise ApiError(400, "empty_patch", "请求体为空，请至少提供 name、bio、main_tag、sub_tags、folder_id、is_favorite、is_pinned、is_master、color 等可修改字段之一。")
    unknown = [key for key in patch if key not in PATCH_ALLOWED_FIELDS]
    if unknown:
        raise ApiError(
            400, "field_not_allowed",
            "不允许修改字段：%s。仅支持修改 %s。" % ("、".join(map(str, unknown)), "、".join(PATCH_ALLOWED_FIELDS)),
            extra={"allowed_fields": list(PATCH_ALLOWED_FIELDS)},
        )
    fields = {}
    if "name" in patch:
        value = patch["name"]
        if not isinstance(value, str):
            raise ApiError(400, "invalid_name", "name 必须是字符串。")
        text = re.sub(r"\s+", " ", value.strip())
        if not text:
            raise ApiError(400, "invalid_name", "画师名字不能为空。")
        if len(text) > MAX_NAME_LEN:
            raise ApiError(400, "invalid_name", "画师名字最多 %d 个字符。" % MAX_NAME_LEN)
        fields["name"] = text
    if "bio" in patch:
        value = patch["bio"]
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ApiError(400, "invalid_bio", "bio 必须是字符串。")
        text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(text) > MAX_BIO_LEN:
            raise ApiError(400, "invalid_bio", "简介最多 %d 个字符（当前 %d 个）。" % (MAX_BIO_LEN, len(text)))
        fields["bio"] = text
    if "profile_url" in patch:
        value = patch["profile_url"]
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ApiError(400, "invalid_profile_url", "profile_url 必须是字符串。")
        text = value.strip()
        if len(text) > MAX_URL_LEN:
            raise ApiError(400, "invalid_profile_url", "主页链接最多 %d 个字符。" % MAX_URL_LEN)
        if text and not re.match(r"^https?://", text, re.I):
            raise ApiError(400, "invalid_profile_url", "主页链接需要以 http:// 或 https:// 开头。")
        fields["profile_url"] = text
    if "main_tag" in patch:
        value = patch["main_tag"]
        if not isinstance(value, str):
            raise ApiError(400, "invalid_main_tag", "main_tag 必须是字符串。")
        canonical = categories_api.normalize_main_tag(value) if categories_api is not None else normalize_main_tag(value)
        if not canonical:
            allowed_main = list(categories_api.MAIN_TAGS) if categories_api is not None else list(MAIN_TAG_ORDER)
            raise ApiError(400, "invalid_main_tag", "不支持的主标签：%s；可选：%s。" % (value.strip(), "、".join(allowed_main)))
        fields["main_tag"] = canonical
    if "sub_tags" in patch:
        if categories_api is None:
            raise ApiError(503, "categories_unavailable", "次分类定义模块无法加载（app/categories.py 导入失败），暂不能保存 sub_tags。")
        if patch["sub_tags"] is None:
            raise ApiError(400, "invalid_sub_tags", "sub_tags 必须是字符串数组（列表），不能为 null；清空请传 []。")
        try:
            fields["sub_tags"] = categories_api.normalize_sub_tags(patch["sub_tags"])
        except ValueError as exc:
            raise ApiError(400, "invalid_sub_tags", str(exc))
    if "style_tags" in patch:
        value = patch["style_tags"]
        if not isinstance(value, list):
            raise ApiError(400, "invalid_style_tags", "style_tags 必须是字符串数组。")
        cleaned = []
        for item in value:
            if not isinstance(item, str):
                raise ApiError(400, "invalid_style_tags", "style_tags 数组中的每一项都必须是字符串。")
            tag = re.sub(r"\s+", " ", item.strip())
            if not tag:
                continue
            if len(tag) > MAX_TAG_LEN:
                raise ApiError(400, "invalid_style_tags", "单个细分类目最多 %d 个字符：%s…" % (MAX_TAG_LEN, tag[:16]))
            cleaned.append(tag)
        cleaned = dedupe_strings(cleaned)
        if len(cleaned) > MAX_STYLE_TAGS:
            raise ApiError(400, "invalid_style_tags", "细分类目最多 %d 个（当前 %d 个）。" % (MAX_STYLE_TAGS, len(cleaned)))
        fields["style_tags"] = cleaned
    if "tags" in patch:
        value = patch["tags"]
        if not isinstance(value, list):
            raise ApiError(400, "invalid_tags", "tags 必须是字符串数组。")
        cleaned = []
        for item in value:
            if not isinstance(item, str):
                raise ApiError(400, "invalid_tags", "tags 数组中的每一项都必须是字符串。")
            tag = re.sub(r"\s+", " ", item.strip())
            if not tag:
                continue
            if len(tag) > MAX_TAG_LEN:
                raise ApiError(400, "invalid_tags", "单个标签最多 %d 个字符：%s…" % (MAX_TAG_LEN, tag[:16]))
            cleaned.append(tag)
        cleaned = dedupe_strings(cleaned)
        if len(cleaned) > MAX_TAGS:
            raise ApiError(400, "invalid_tags", "标签数量最多 %d 个（当前 %d 个）。" % (MAX_TAGS, len(cleaned)))
        fields["tags"] = cleaned
    if "notes_note" in patch:
        value = patch["notes_note"]
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ApiError(400, "invalid_notes", "notes_note 必须是字符串。")
        text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(text) > MAX_NOTE_LEN:
            raise ApiError(400, "invalid_notes", "来源备注最多 %d 个字符（当前 %d 个）。" % (MAX_NOTE_LEN, len(text)))
        fields["notes_note"] = text
    if "category" in patch:
        value = patch["category"]
        if not isinstance(value, str):
            raise ApiError(400, "invalid_category", "category 必须是字符串。")
        text = re.sub(r"\s+", " ", value.strip())
        if not text:
            raise ApiError(400, "invalid_category", "category 不能为空。")
        if len(text) > 40:
            raise ApiError(400, "invalid_category", "category 最多 40 个字符。")
        fields["category"] = text
    if "categories" in patch:
        value = patch["categories"]
        if not isinstance(value, list):
            raise ApiError(400, "invalid_categories", "categories 必须是字符串数组。")
        cleaned = []
        for item in value:
            if not isinstance(item, str):
                raise ApiError(400, "invalid_categories", "categories 数组中的每一项都必须是字符串。")
            text = re.sub(r"\s+", " ", item.strip())
            if not text:
                continue
            if len(text) > 40:
                raise ApiError(400, "invalid_categories", "单个分类最多 40 个字符。")
            cleaned.append(text)
        cleaned = dedupe_strings(cleaned)
        if len(cleaned) > 20:
            raise ApiError(400, "invalid_categories", "分类数量最多 20 个。")
        fields["categories"] = cleaned
    if "custom_links" in patch:
        fields["custom_links"] = validate_custom_links(patch["custom_links"])
    if "folder_id" in patch:
        value = patch["folder_id"]
        if not isinstance(value, str):
            raise ApiError(400, "invalid_folder_id", "folder_id 必须是字符串：目标文件夹 id，或空字符串 \"\"（移出文件夹，主标签变为未分类）。")
        text = value.strip()
        if len(text) > 80:
            raise ApiError(400, "invalid_folder_id", "folder_id 过长（最多 80 个字符）。")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
            raise ApiError(400, "invalid_folder_id", "folder_id 不能包含控制字符。")
        fields["folder_id"] = text
    for key, title in (("is_favorite", "收藏"), ("is_pinned", "置顶"), ("is_master", "大师评级")):
        if key in patch:
            value = patch[key]
            if not isinstance(value, bool):
                raise ApiError(400, "invalid_%s" % key, "%s必须是布尔值 true 或 false。" % title)
            fields[key] = value
    if "color" in patch:
        value = patch["color"]
        allowed_text = "、".join(ARTIST_COLORS)
        if value is None:
            raise ApiError(400, "invalid_color", "color 不能为 null；清除颜色请传空字符串 \"\"。可选颜色：%s。" % allowed_text)
        if not isinstance(value, str):
            raise ApiError(400, "invalid_color", "color 必须是字符串：空字符串 \"\"（无颜色）或以下 8 个颜色键之一：%s。" % allowed_text)
        if value != "" and value not in ARTIST_COLORS:
            raise ApiError(400, "invalid_color", "不支持的颜色：%s；color 仅允许空字符串 \"\"（无颜色）或 %s。" % (value[:40], allowed_text))
        fields["color"] = value
    return fields


# ---------------------------------------------------------------------------
# 插画师二级分类（画风 / 内容题材）与 DSH 自动分类
# ---------------------------------------------------------------------------
DSH_UNAVAILABLE_MESSAGE = "DSH 自动分类暂不可用：未找到 DSH 分类模块（app/dsh_classify.py）或 DSH 尚未配置。"
CLASSIFY_MODES = ("unclassified", "missing_subtags", "ids", "all")
MAX_CLASSIFY_LIMIT = 10000


def build_categories_payload(artists):
    """按 lead 最终口径构造 GET /api/categories 的响应体（统计全 curated）。"""
    if categories_api is None:
        raise ApiError(500, "categories_unavailable", "次分类定义模块无法加载（app/categories.py 导入失败）。")
    artists = artists if isinstance(artists, list) else []
    counts = categories_api.subtag_counts(artists)
    customs = categories_api.custom_subtags(artists)
    total = len(artists)
    unclassified = sum(1 for artist in artists if isinstance(artist, dict) and to_str(artist.get("main_tag")).strip() == "未分类")
    with_subtags = 0
    missing_subtags = 0
    for artist in artists:
        if isinstance(artist, dict) and artist.get("sub_tags"):
            with_subtags += 1
        # DSH 补标（mode="missing_subtags"）的候选：主标签为「插画师」且尚无次分类。
        # 与 no_subtags（全 curated 无 sub_tags）口径不同，供前端显示/控制补标按钮。
        if (isinstance(artist, dict) and to_str(artist.get("main_tag")).strip() == "插画师"
                and not artist.get("sub_tags")):
            missing_subtags += 1
    return {
        "ok": True,
        "applies_to": "插画师",
        "main_tag_labels": dict(getattr(categories_api, "MAIN_TAG_LABELS", {}) or {"插画师": "画师"}),
        "groups": categories_api.grouped_items(),
        "custom_items": customs,
        "counts": counts,
        "total_artists": total,
        "unclassified": unclassified,
        "main_unclassified": unclassified,
        "classified": total - unclassified,
        "no_subtags": total - with_subtags,
        "with_subtags": with_subtags,
        "missing_subtags": missing_subtags,
    }


def normalize_classify_run_request(body):
    """校验 POST /api/classify/run 的请求体，返回 (mode, ids, limit, dry_run)。

    * mode 缺省 unclassified；可选 unclassified / missing_subtags / ids / all；
    * mode=ids 时 ids 必填非空字符串数组；若省略 mode 但给出非空 ids，则视为 ids；
    * 其它模式不允许同时携带非空 ids；
    * limit 为 None 或 1..10000 的整数（bool 不算整数）；
    * dry_run 为 bool（None 视为 False）。
    """
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_json", "请求体应为 JSON 对象（{...}）。")
    raw_mode = body.get("mode")
    if raw_mode is None:
        mode = None
    elif isinstance(raw_mode, str):
        mode = raw_mode.strip().lower()
        if not mode:
            mode = None
    else:
        raise ApiError(400, "invalid_mode", "mode 必须是字符串；可选：unclassified、missing_subtags、ids、all。")
    if mode is not None and mode not in CLASSIFY_MODES:
        raise ApiError(400, "invalid_mode", "不支持的分类模式：%s；可选：unclassified、missing_subtags、ids、all。" % raw_mode)

    raw_ids = body.get("ids")
    ids = None
    if raw_ids is not None:
        if not isinstance(raw_ids, list):
            raise ApiError(400, "invalid_ids", "ids 必须是画师 id 字符串数组。")
        cleaned = []
        seen = set()
        for item in raw_ids:
            if not isinstance(item, str):
                raise ApiError(400, "invalid_ids", "ids 数组中的每一项都必须是字符串。")
            text = item.strip()
            if not text:
                raise ApiError(400, "invalid_ids", "ids 数组中不能包含空字符串或纯空白项。")
            if text in seen:
                continue
            seen.add(text)
            cleaned.append(text)
        ids = cleaned

    if mode is None:
        mode = "ids" if ids else "unclassified"
    elif mode == "ids":
        if not ids:
            raise ApiError(400, "invalid_ids", "mode='ids' 时必须提供非空的 ids 数组（画师 id 列表）。")
    else:
        if ids:
            raise ApiError(400, "invalid_request", "仅 mode='ids' 时可指定 ids；%s 模式由服务端/DSH 自行筛选画师。" % mode)
        ids = None

    limit = body.get("limit")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ApiError(400, "invalid_limit", "limit 必须是 1–%d 的整数，或 null（不限制）。" % MAX_CLASSIFY_LIMIT)
        if limit < 1 or limit > MAX_CLASSIFY_LIMIT:
            raise ApiError(400, "invalid_limit", "limit 必须在 1–%d 之间（当前：%s）。" % (MAX_CLASSIFY_LIMIT, limit))

    dry_run = body.get("dry_run", False)
    if dry_run is None:
        dry_run = False
    if not isinstance(dry_run, bool):
        raise ApiError(400, "invalid_dry_run", "dry_run 必须是布尔值 true 或 false。")
    return mode, ids, limit, dry_run


def require_classify_api():
    """返回可用的 DSH runner；模块未加载/接口不全时抛 503 中文 ApiError。"""
    api = dsh_classify_api
    if api is None or not all(callable(getattr(api, name, None)) for name in ("start", "status", "cancel")):
        raise ApiError(503, "dsh_unavailable", DSH_UNAVAILABLE_MESSAGE)
    return api


def _is_dsh_unavailable_error(exc):
    if getattr(exc, "http_status", None) == 503 or getattr(exc, "code", None) == "dsh_unavailable":
        return True
    if "DshUnavailable" in type(exc).__name__:
        return True
    text = str(exc)
    markers = (
        "dsh_unavailable", "未找到 DSH", "DSH 未配置", "DSH 未配置", "DSH 分类不可用",
        "DSH 不可用", "未配置 DSH", "未安装 DSH", "DSH CLI", "DSH 自动分类暂不可用",
    )
    return any(marker in text for marker in markers)


def raise_classify_error(exc, stage):
    """把 runner 异常转成统一的 503（未配置/不可用）或 500（其它失败）中文 ApiError。"""
    if _is_dsh_unavailable_error(exc):
        detail = str(exc).strip() or "DSH 未配置或 CLI 不可用。"
        if "DSH" not in detail:
            detail = "DSH 未配置或不可用（%s）" % detail
        raise ApiError(503, "dsh_unavailable", "DSH 自动分类暂不可用：%s" % detail)
    traceback.print_exc()
    detail = str(exc).strip() or type(exc).__name__
    raise ApiError(500, "classify_failed", "DSH 自动分类%s失败：%s" % (stage, detail))


def classify_snapshot_payload(snap):
    """统一 runner 返回的快照为 {ok:true, ...}；非 dict 视为 runner 故障。"""
    if not isinstance(snap, dict):
        raise ApiError(500, "classify_failed", "DSH 自动分类返回了无法识别的状态（预期为对象）。")
    payload = dict(snap)
    payload["ok"] = True
    return payload


REPAIR_DEFAULT_ARTIST_ID_MAX = 200


def normalize_eagle_repair_request(body, query_dry_run=None, query_artist_id=None):
    """校验 POST /api/eagle/repair-images 的 JSON body 与 query，返回 (dry_run, artist_id)。

    * body 可选（空 body 等价于 {}）；body 里的同名字段优先于 query 参数；
    * dry_run：bool（None 视为 False）；query 写法兼容 true/false、1/0、yes/no、on/off；
    * artist_id：字符串或 None；query 仅传一个字符串；去首尾空白，空字符串/None 表示全部；
    * 未识别的 body 字段忽略（与 /api/classify/run 的宽松约定一致）。
    """
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_json", "请求体应为 JSON 对象（{...}）。")
    if "dry_run" in body:
        raw_dry = body.get("dry_run")
        if raw_dry is None:
            dry_run = False
        elif isinstance(raw_dry, bool):
            dry_run = raw_dry
        else:
            raise ApiError(400, "invalid_dry_run", "dry_run 必须是布尔值 true 或 false。")
    elif query_dry_run is not None:
        text = str(query_dry_run).strip().lower()
        if text == "":
            dry_run = False
        elif text in ("true", "1", "yes", "on"):
            dry_run = True
        elif text in ("false", "0", "no", "off"):
            dry_run = False
        else:
            raise ApiError(400, "invalid_query", "查询参数 dry_run 必须是 true/false（或 1/0、yes/no、on/off）。")
    else:
        dry_run = False
    if "artist_id" in body:
        raw_id = body.get("artist_id")
        if raw_id is None:
            artist_id = None
        elif isinstance(raw_id, str):
            artist_id = raw_id.strip() or None
        else:
            raise ApiError(400, "invalid_artist_id", "artist_id 必须是画师 id 字符串或 null。")
    elif query_artist_id is not None:
        artist_id = str(query_artist_id).strip() or None
    else:
        artist_id = None
    if artist_id is not None:
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in artist_id):
            raise ApiError(400, "invalid_artist_id", "artist_id 不能包含控制字符。")
        if len(artist_id) > REPAIR_DEFAULT_ARTIST_ID_MAX:
            raise ApiError(
                400, "invalid_artist_id",
                "artist_id 过长（上限 %d 个字符）。" % REPAIR_DEFAULT_ARTIST_ID_MAX,
            )
    return dry_run, artist_id


# ---------------------------------------------------------------------------
# 设置校验与存储
# ---------------------------------------------------------------------------
def validate_settings_patch(patch):
    if not isinstance(patch, dict):
        raise ApiError(400, "invalid_settings", "设置请求体应为 JSON 对象。")
    allowed = {"enabled", "interval_hours", "sources", "sync_eagle", "safe_mode"}
    unknown = sorted(key for key in patch if key not in allowed)
    if unknown:
        raise ApiError(
            400, "field_not_allowed",
            "不支持的设置字段：%s。仅支持：enabled、interval_hours、sources、sync_eagle、safe_mode。" % "、".join(map(str, unknown)),
            extra={"allowed_fields": sorted(allowed)},
        )
    clean = {}
    for key in ("enabled", "sync_eagle", "safe_mode"):
        if key in patch:
            if not isinstance(patch[key], bool):
                raise ApiError(400, "invalid_settings", "%s 必须是布尔值 true/false。" % key)
            clean[key] = patch[key]
    if "interval_hours" in patch:
        value = patch["interval_hours"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ApiError(400, "invalid_interval", "interval_hours 必须是数字（单位：小时）。")
        if value < MIN_INTERVAL_HOURS or value > MAX_INTERVAL_HOURS:
            raise ApiError(400, "invalid_interval", "同步间隔需在 %s–%s 小时之间。" % (MIN_INTERVAL_HOURS, MAX_INTERVAL_HOURS))
        clean["interval_hours"] = int(value) if float(value).is_integer() else round(float(value), 2)
    if "sources" in patch:
        value = patch["sources"]
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ApiError(400, "invalid_sources", "sources 必须是字符串数组。")
        result = []
        for item in value:
            if item not in ALLOWED_SOURCES:
                raise ApiError(400, "invalid_sources", "不支持的来源：%s。可选：%s。" % (item, "、".join(ALLOWED_SOURCES.keys())))
            if item not in result:
                result.append(item)
        clean["sources"] = result
    return clean


class SettingsStore:
    """data/settings.json 的读写与调度时间维护（线程安全）。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.RLock()
        self._data = None
        self._warning = None
        self._persist_allowed = True

    # -- 读取 ---------------------------------------------------------------
    def _read_file(self):
        path = self.cfg.settings_file
        if not path.exists():
            return copy.deepcopy(DEFAULT_SETTINGS), None, True
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            return copy.deepcopy(DEFAULT_SETTINGS), "读取设置文件失败：%s，已使用默认设置。" % exc, False
        if not raw.strip():
            return copy.deepcopy(DEFAULT_SETTINGS), "设置文件为空，已使用默认设置。", False
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            return copy.deepcopy(DEFAULT_SETTINGS), "设置文件解析失败（第 %s 行附近），已使用默认设置。" % exc.lineno, False
        if not isinstance(obj, dict):
            return copy.deepcopy(DEFAULT_SETTINGS), "设置文件格式不正确，已使用默认设置。", False
        data = copy.deepcopy(DEFAULT_SETTINGS)
        if isinstance(obj.get("enabled"), bool):
            data["enabled"] = obj["enabled"]
        if "interval_hours" in obj:
            value = obj["interval_hours"]
            if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value)) and MIN_INTERVAL_HOURS <= value <= MAX_INTERVAL_HOURS:
                data["interval_hours"] = int(value) if float(value).is_integer() else round(float(value), 2)
        if isinstance(obj.get("sources"), list):
            data["sources"] = dedupe_strings([s for s in obj["sources"] if isinstance(s, str) and s in ALLOWED_SOURCES])
        if isinstance(obj.get("sync_eagle"), bool):
            data["sync_eagle"] = obj["sync_eagle"]
        if isinstance(obj.get("safe_mode"), bool):
            data["safe_mode"] = obj["safe_mode"]
        for key in ("last_run", "next_run"):
            dt = parse_dt(obj.get(key))
            data[key] = fmt_dt(dt) if dt else None
        return data, None, False

    def _normalize_schedule_locked(self, now):
        """按 enabled 修正 next_run；返回是否有改动。"""
        data = self._data
        changed = False
        if data.get("enabled"):
            if not data.get("next_run"):
                base = parse_dt(data.get("last_run")) or now
                data["next_run"] = fmt_dt(base + timedelta(hours=float(data.get("interval_hours") or 12)))
                changed = True
        else:
            if data.get("next_run") is not None:
                data["next_run"] = None
                changed = True
        return changed

    def _ensure_locked(self):
        if self._data is not None:
            return
        data, warning, missing = self._read_file()
        self._data = data
        self._warning = warning
        self._persist_allowed = (warning is None) or missing
        now = now_local()
        changed = self._normalize_schedule_locked(now)
        if (missing or changed) and self._persist_allowed:
            self._save_locked()

    def _save_locked(self):
        clean = {key: self._data.get(key) for key in ("enabled", "interval_hours", "sources", "last_run", "next_run", "sync_eagle", "safe_mode")}
        atomic_write_json(self.cfg.settings_file, clean)

    # -- 公共接口 -----------------------------------------------------------
    def bootstrap(self):
        with self._lock:
            self._data = None
            self._ensure_locked()
            return copy.deepcopy(self._data)

    def get(self):
        with self._lock:
            self._ensure_locked()
            return copy.deepcopy(self._data)

    def get_public(self):
        with self._lock:
            self._ensure_locked()
            now = now_local()
            data = copy.deepcopy(self._data)
            data["ok"] = True
            data["server_time"] = fmt_dt(now)
            data["now"] = fmt_dt(now)
            data["now_ts"] = int(now.timestamp())
            for key in ("last_run", "next_run"):
                data[key + "_ts"] = epoch_of(data.get(key))
            data["sources_available"] = [{"key": key, "label": label} for key, label in ALLOWED_SOURCES.items()]
            data["interval_options"] = list(INTERVAL_OPTIONS)
            data["min_interval_hours"] = MIN_INTERVAL_HOURS
            data["max_interval_hours"] = MAX_INTERVAL_HOURS
            data["warning"] = self._warning
            return data

    def update(self, patch):
        """应用已校验的 patch；返回公开视图。"""
        with self._lock:
            self._ensure_locked()
            old = copy.deepcopy(self._data)
            new = old
            for key in ("enabled", "sync_eagle", "safe_mode", "interval_hours", "sources"):
                if key in patch:
                    new[key] = copy.deepcopy(patch[key])
            now = now_local()
            if new.get("enabled"):
                if (not old.get("enabled")) or ("interval_hours" in patch) or (not new.get("next_run")):
                    new["next_run"] = fmt_dt(now + timedelta(hours=float(new.get("interval_hours") or 12)))
            else:
                new["next_run"] = None
            self._data = new
            self._warning = None
            self._persist_allowed = True
            self._save_locked()
            return self.get_public()

    def record_run(self, finished_at=None):
        """一次同步任务结束（无论成败）：更新 last_run，并按 enabled 计算 next_run。"""
        with self._lock:
            self._ensure_locked()
            now = finished_at or now_local()
            self._data["last_run"] = fmt_dt(now)
            if self._data.get("enabled"):
                self._data["next_run"] = fmt_dt(now + timedelta(hours=float(self._data.get("interval_hours") or 12)))
            else:
                self._data["next_run"] = None
            self._warning = None
            self._persist_allowed = True
            try:
                self._save_locked()
            except OSError:
                traceback.print_exc()
            return copy.deepcopy(self._data)

    def ensure_next_run(self, now=None):
        """enabled 且 next_run 缺失时补算；返回 (enabled, next_run_datetime)。"""
        with self._lock:
            self._ensure_locked()
            now = now or now_local()
            changed = self._normalize_schedule_locked(now)
            if changed and self._persist_allowed:
                try:
                    self._save_locked()
                except OSError:
                    traceback.print_exc()
            return bool(self._data.get("enabled")), parse_dt(self._data.get("next_run"))

    def postpone_after_recovery(self, now=None):
        """服务重启发现上次同步中断时，把过期的 next_run 推到未来一个周期，避免立刻重复运行。"""
        with self._lock:
            self._ensure_locked()
            now = now or now_local()
            if not self._data.get("enabled"):
                return
            due = parse_dt(self._data.get("next_run"))
            if due is None or due <= now:
                self._data["next_run"] = fmt_dt(now + timedelta(hours=float(self._data.get("interval_hours") or 12)))
                if self._persist_allowed:
                    try:
                        self._save_locked()
                    except OSError:
                        traceback.print_exc()


# ---------------------------------------------------------------------------
# 任务状态基础工具
# ---------------------------------------------------------------------------
def _copy_job_state(state):
    out = copy.deepcopy(state)
    return out


def _parse_job_file(path, blank_factory):
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        return data
    except (OSError, ValueError):
        return None


def _trim_history(history, limit=HISTORY_LIMIT):
    return [entry for entry in list(history or []) if isinstance(entry, dict)][:limit]


class EagleManager:
    """Eagle 同步任务管理器：运行 tools/eagle_sync.py，维护 data/logs/eagle.log 与同步状态。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.RLock()
        self._state = self._blank()
        self._recovered = False
        self._load_state()

    def _blank(self):
        return {
            "running": False, "last_run": None, "ok": None,
            "started_at": None, "finished_at": None, "exit_code": None,
            "error": None, "message": None, "trigger": None,
            "log_file": None, "log_tail": "", "history": [],
        }

    def _state_path(self):
        return self.cfg.eagle_sync_file

    def _log_path(self):
        return self.cfg.logs_dir / "eagle.log"

    def _script(self):
        return self.cfg.tools_dir / "eagle_sync.py"

    def script_available(self):
        return self._script().is_file()

    def _save_locked(self):
        try:
            self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self._state_path(), self._state)
        except OSError:
            traceback.print_exc()

    def _load_state(self):
        raw = _parse_job_file(self._state_path(), self._blank)
        if raw is None:
            return
        state = self._blank()
        for key in state:
            if key in raw:
                state[key] = copy.deepcopy(raw[key])
        state["history"] = _trim_history(state.get("history"))
        state["running"] = bool(state.get("running"))
        state["log_tail"] = to_str(state.get("log_tail"))[-LOG_TAIL_LIMIT:]
        if state["running"]:
            now = fmt_dt(now_local())
            message = "上次 Eagle 同步未正常结束（服务已重启），已标记为中断。"
            state.update({
                "running": False, "ok": False, "finished_at": now, "last_run": now,
                "error": message, "message": message, "exit_code": None,
                "trigger": state.get("trigger") or "recovered",
                "log_tail": (to_str(state.get("log_tail")) + "\n" + message)[-LOG_TAIL_LIMIT:],
            })
            state["history"] = _trim_history([{
                "started_at": state.get("started_at"), "finished_at": now, "ok": False,
                "exit_code": None, "trigger": "recovered", "error": message,
                "log_file": state.get("log_file"),
            }] + state["history"])
            self._state = state
            self._recovered = True
            self._save_locked()
        else:
            self._state = state

    def _public_locked(self):
        state = _copy_job_state(self._state)
        log_path = self._log_path()
        state["log_file"] = self.cfg.display_path(log_path)
        if log_path.is_file():
            state["log_tail"] = tail_text(log_path)
        state["script_available"] = self.script_available()
        return state

    def public_state(self):
        with self._lock:
            return self._public_locked()

    def _claim(self, trigger):
        with self._lock:
            if self._state.get("running"):
                raise ApiError(409, "eagle_busy", "Eagle 同步正在进行中，请稍候再试。")
            if not self._script().is_file():
                raise ApiError(
                    503, "eagle_script_missing",
                    "未找到 Eagle 同步脚本 tools/eagle_sync.py，暂时无法同步 Eagle。请确认工具脚本已就位后重试。",
                    extra={"script": "tools/eagle_sync.py", "script_available": False},
                )
            now = now_local()
            log_path = self._log_path()
            self._state.update({
                "running": True, "started_at": fmt_dt(now), "finished_at": None,
                "ok": None, "exit_code": None, "error": None,
                "message": "Eagle 同步进行中…", "trigger": trigger,
                "log_file": self.cfg.display_path(log_path), "log_tail": "",
            })
            self._save_locked()
            return log_path

    def start(self, trigger="manual"):
        log_path = self._claim(trigger)
        thread = threading.Thread(target=self._run_thread, args=(trigger, log_path), name="eagle-sync", daemon=True)
        thread.start()
        return self.public_state()

    def _run_thread(self, trigger, log_path):
        try:
            self._execute(trigger, log_path)
        except Exception as exc:  # 防御：任何意外都要把状态收尾
            traceback.print_exc()
            self._finalize(log_path, 127, "Eagle 同步内部错误：%s" % exc, trigger)

    def _finalize(self, log_path, code, error, trigger=None, started_at=None):
        finish = now_local()
        tail = tail_text(log_path)
        ok = code == 0 and error is None
        message = "Eagle 同步完成" if ok else (error or "Eagle 同步失败")
        if ok and not self.cfg.eagle_state_file.exists():
            message += "（未发现 data/eagle_state.json，请检查脚本输出）"
        with self._lock:
            state = self._state
            state.update({
                "running": False, "finished_at": fmt_dt(finish), "last_run": fmt_dt(finish),
                "ok": ok, "exit_code": code, "error": error, "message": message,
                "log_tail": tail, "log_file": self.cfg.display_path(log_path),
            })
            entry = {
                "started_at": state.get("started_at"), "finished_at": fmt_dt(finish), "ok": ok,
                "exit_code": code, "trigger": trigger or state.get("trigger"), "error": error,
                "log_file": state.get("log_file"),
            }
            state["history"] = _trim_history([entry] + list(state.get("history") or []))
            self._save_locked()
        return {"ok": ok, "exit_code": code, "error": error, "message": message, "busy": False, "skipped": False}

    def _execute(self, trigger, log_path, deadline=None):
        """真正执行子进程；返回 {'ok','exit_code','error','message'}。"""
        started = now_local()
        cmd = [sys.executable, "-u", str(self._script())]
        display_cmd = "python tools/eagle_sync.py"
        code = 127
        error = None
        try:
            self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
            with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
                logf.write("画师档案库 · Eagle 同步日志\n")
                logf.write("开始时间：%s\n触发方式：%s\n命令：%s\n%s\n" % (fmt_dt(started), trigger, display_cmd, "-" * 60))
                logf.flush()
                timeout = EAGLE_TIMEOUT_SECONDS
                if deadline is not None:
                    timeout = max(1.0, min(timeout, deadline - time.monotonic()))
                try:
                    proc = subprocess.run(
                        cmd, cwd=str(self.cfg.root), stdout=logf, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, timeout=timeout, env=child_env(), creationflags=_creationflags(),
                    )
                    code = int(proc.returncode)
                except subprocess.TimeoutExpired:
                    code = 124
                    error = "Eagle 同步超时（超过 %d 秒），已终止子进程。" % EAGLE_TIMEOUT_SECONDS
                    logf.write("\n[%s] %s\n" % (fmt_dt(now_local()), error))
                except OSError as exc:
                    code = 127
                    error = "无法启动 Eagle 同步脚本：%s" % exc
                    logf.write("\n[%s] %s\n" % (fmt_dt(now_local()), error))
                else:
                    if code != 0:
                        error = "Eagle 同步失败（退出码 %s），请查看 data/logs/eagle.log。" % code
                logf.write("\n[%s] eagle_sync.py 结束，退出码 %s\n" % (fmt_dt(now_local()), code))
                logf.flush()
        except OSError as exc:
            code = 127
            error = error or ("Eagle 同步日志写入失败：%s" % exc)
        return self._finalize(log_path, code, error, trigger=trigger)

    def run_blocking(self, trigger="auto", deadline=None):
        """供数据同步在成功后内嵌调用；返回结果 dict（不抛业务异常）。"""
        try:
            log_path = self._claim(trigger)
        except ApiError as exc:
            if exc.code == "eagle_busy":
                return {"ok": False, "busy": True, "skipped": False, "exit_code": None, "error": exc.message}
            return {"ok": False, "busy": False, "skipped": True, "exit_code": None, "error": exc.message}
        return self._execute(trigger, log_path, deadline=deadline)

    def run_inline_result(self, result):
        return result


# ---------------------------------------------------------------------------
# 直接调用 Eagle V2 API（用于删除画师 / 移出爬虫时回收条目）
# ---------------------------------------------------------------------------
class EagleHttpError(RuntimeError):
    pass


def _eagle_request(method, path, payload=None, timeout=12.0):
    url = EAGLE_API_URL + path
    data = None
    headers = {"Accept": "application/json"}
    if method == "GET":
        if payload:
            url += "?" + urllib.parse.urlencode(payload)
    elif payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise EagleHttpError("无法连接 Eagle 本地 API（%s）：%s" % (EAGLE_API_URL, exc))
    try:
        body = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise EagleHttpError("Eagle API 返回了非 JSON 响应。")
    if not isinstance(body, dict) or body.get("status") != "success":
        detail = ""
        if isinstance(body, dict):
            detail = to_str(body.get("message") or body.get("error") or body.get("data"))
        raise EagleHttpError("Eagle API %s 调用失败：%s" % (path, detail or "响应状态异常"))
    return body.get("data")


def _eagle_list_folder_items(folder_id):
    """分页读取 Eagle 文件夹内未删除条目。"""
    items = []
    offset = 0
    while True:
        data = _eagle_request("POST", "/api/v2/item/get", {
            "folders": [folder_id],
            "fields": ["id", "isDeleted"],
            "limit": 1000,
            "offset": offset,
        })
        batch = data.get("data") if isinstance(data, dict) else []
        if not isinstance(batch, list):
            batch = []
        total = to_int(data.get("total", 0), 0) if isinstance(data, dict) else 0
        items.extend([item for item in batch if isinstance(item, dict)])
        if len(batch) < 1000 or len(items) >= total:
            break
        offset += len(batch)
    return [item for item in items if not item.get("isDeleted")]


def _eagle_folder_ids_for_artist(cfg, raw_artist, artist_id, normalized=None):
    folder_ids = []
    seen = set()

    def add(value):
        text = to_str(value).strip()
        if text and text not in seen:
            seen.add(text)
            folder_ids.append(text)

    for source in (raw_artist, normalized):
        if isinstance(source, dict):
            for key in ("eagle_folder_id", "folder_id"):
                add(source.get(key))
    state, _warning = load_eagle_state(cfg)
    if state is not None:
        for folder in state.get("folders") or []:
            if not isinstance(folder, dict):
                continue
            if to_str(folder.get("artist_id")) == artist_id:
                add(folder.get("id"))
    return folder_ids


def _eagle_trash_artist(cfg, raw_artist, artist_id, normalized=None):
    """回收该画师在 Eagle 文件夹内的全部条目；返回 (数量, 错误列表, 文件夹列表)。"""
    folder_ids = _eagle_folder_ids_for_artist(cfg, raw_artist, artist_id, normalized)
    count = 0
    errors = []
    for folder_id in folder_ids:
        try:
            items = _eagle_list_folder_items(folder_id)
        except EagleHttpError as exc:
            errors.append(str(exc))
            continue
        for item in items:
            item_id = to_str(item.get("id")).strip()
            if not item_id:
                continue
            try:
                _eagle_request("POST", "/api/v2/item/update", {"id": item_id, "isDeleted": True})
                count += 1
            except EagleHttpError as exc:
                errors.append(str(exc))
    return count, errors, folder_ids


def _eagle_update_state_after_removal(cfg, artist_id, remove_folder):
    """更新 data/eagle_state.json：移出爬虫时保留空文件夹，删除画师时移除文件夹记录。"""
    state, warning = load_eagle_state(cfg)
    if state is None:
        return
    folders = []
    for folder in state.get("folders") or []:
        if not isinstance(folder, dict):
            continue
        if to_str(folder.get("artist_id")) == artist_id:
            if remove_folder:
                continue
            updated = dict(folder)
            updated["count"] = 0
            folders.append(updated)
        else:
            folders.append(folder)
    state["folders"] = folders
    state["items_imported"] = sum(max(0, to_int(folder.get("count"), 0)) for folder in folders)
    try:
        atomic_write_json(cfg.eagle_state_file, state)
    except OSError:
        traceback.print_exc()


def _eagle_live_folder_tree(timeout=6.0):
    """读取真实 Eagle 文件夹树（v1 /api/folder/list，唯一可靠列举方式）。"""
    data = _eagle_request("GET", "/api/folder/list", timeout=timeout)
    if not isinstance(data, list):
        return []
    return [node for node in data if isinstance(node, dict)]


def _flatten_eagle_tree(tree, linked_by_id=None, artists_by_id=None, root_id="", root_name="画师收集器"):
    """递归展平 Eagle 文件夹树；返回 (folders, actual_root_id, root_exists)。"""
    linked_by_id = linked_by_id or {}
    artists_by_id = artists_by_id or {}
    folders = []
    actual_root = {"id": ""}
    seen = set()

    def walk(nodes, parent_id="", parent_path="", depth=0, under_root=False):
        for node in nodes:
            if not isinstance(node, dict):
                continue
            fid = to_str(node.get("id")).strip()
            name = to_str(node.get("name")).strip() or "未命名文件夹"
            if not fid or fid in seen:
                continue
            seen.add(fid)
            path = (parent_path + "/" + name) if parent_path else name
            is_root = bool((root_id and fid == root_id) or (not parent_id and name == root_name))
            if is_root and not actual_root["id"]:
                actual_root["id"] = fid
            now_under = bool(under_root or is_root)
            linked = linked_by_id.get(fid) or {}
            aid = to_str(linked.get("artist_id")).strip()
            linked_name = to_str(linked.get("artist_name") or (artists_by_id.get(aid) or {}).get("name")).strip()
            descendants = 0
            children = node.get("children")
            children = children if isinstance(children, list) else []
            # 统计后代文件夹数量（不含自身）；真实 Eagle list 不返回条目数，item_count 留空。
            stack = list(children)
            while stack:
                child = stack.pop()
                if isinstance(child, dict):
                    descendants += 1
                    grand = child.get("children")
                    if isinstance(grand, list):
                        stack.extend(grand)
            folders.append({
                "id": fid,
                "name": name,
                "path": path,
                "parent_id": to_str(parent_id),
                "depth": int(depth),
                "item_count": None,
                "descendant_count": descendants,
                "child_count": len(children),
                "in_root": bool(now_under),
                "linked_artist_id": aid,
                "linked_artist_name": linked_name,
            })
            walk(children, fid, path, depth + 1, now_under)

    walk(tree)
    return folders, actual_root["id"], bool(actual_root["id"])


def _eagle_folder_listing(cfg, repo):
    """GET /api/eagle/folders 数据体：真实 Eagle 目录 + 当前关联状态；不可用时回退 state。"""
    available, _warning, doc, artists = repo.snapshot()
    raw_artists = [a for a in ((doc or {}).get("artists") or []) if isinstance(a, dict)]
    artists_by_id = {}
    linked_by_id = {}
    for raw in raw_artists:
        aid = to_str(raw.get("id")).strip()
        if aid:
            artists_by_id[aid] = raw
        fid = to_str(raw.get("eagle_folder_id")).strip()
        if fid and fid not in linked_by_id:
            linked_by_id[fid] = {"artist_id": aid, "artist_name": to_str(raw.get("name")).strip()}
    state, state_warning = load_eagle_state(cfg)
    if state is not None:
        for entry in state.get("folders") or []:
            if not isinstance(entry, dict):
                continue
            fid = to_str(entry.get("id")).strip()
            aid = to_str(entry.get("artist_id")).strip()
            if fid and aid and fid not in linked_by_id:
                linked_by_id[fid] = {"artist_id": aid, "artist_name": to_str((artists_by_id.get(aid) or {}).get("name")).strip()}
    root_name = to_str((state or {}).get("root_folder")).strip() or "画师收集器"
    state_root_id = to_str((state or {}).get("root_folder_id")).strip()
    try:
        tree = _eagle_live_folder_tree()
    except EagleHttpError as exc:
        # Eagle 不可用时：回退 eagle_state.json 的映射，available=false，便于前端展示与排障。
        fallback = []
        for entry in (state or {}).get("folders") or []:
            if not isinstance(entry, dict):
                continue
            fid = to_str(entry.get("id")).strip()
            if not fid:
                continue
            aid = to_str(entry.get("artist_id")).strip()
            fallback.append({
                "id": fid,
                "name": to_str(entry.get("name")).strip() or "未命名文件夹",
                "path": to_str(entry.get("path") or entry.get("name")).strip() or "未命名文件夹",
                "parent_id": "",
                "depth": 0,
                "item_count": to_int(entry.get("count"), 0),
                "descendant_count": 0,
                "child_count": 0,
                "in_root": False,
                "linked_artist_id": aid,
                "linked_artist_name": to_str((artists_by_id.get(aid) or {}).get("name")).strip(),
                "from_state": True,
            })
        return {
            "ok": True,
            "available": False,
            "message": "无法读取 Eagle 文件夹：%s" % str(exc),
            "root_folder_id": state_root_id,
            "root_exists": False,
            "root_name": root_name,
            "folders": fallback,
            "total": len(fallback),
            "linked_count": sum(1 for f in fallback if f["linked_artist_id"]),
            "state_warning": state_warning or "",
        }
    folders, actual_root_id, root_exists = _flatten_eagle_tree(
        tree, linked_by_id=linked_by_id, artists_by_id=artists_by_id,
        root_id=state_root_id, root_name=root_name,
    )
    return {
        "ok": True,
        "available": True,
        "message": "",
        "root_folder_id": actual_root_id or state_root_id,
        "root_exists": root_exists,
        "root_name": root_name,
        "folders": folders,
        "total": len(folders),
        "linked_count": sum(1 for f in folders if f["linked_artist_id"]),
        "state_warning": state_warning or "",
    }


# ---------------------------------------------------------------------------
# 爬虫任务管理器（按队列抓取完整作品 → 自动同步 Eagle）
# ---------------------------------------------------------------------------
class CrawlerManager:
    """运行 app/crawler.py，维护 data/crawler_state.json 并按队列逐个画师抓取。"""

    def __init__(self, cfg, repo, settings, eagle):
        self.cfg = cfg
        self.repo = repo
        self.settings = settings
        self.eagle = eagle
        # 爬虫入库 Eagle 后写回的 image/thumb 绝对 URL 前缀；main() 启动后按实际监听端口更新。
        self.public_base_url = "http://127.0.0.1:8788"
        self._lock = threading.RLock()
        self._state = load_crawler_state_file(cfg)
        self._last_save = 0.0
        self._last_phase = ""
        self._cancel_event = threading.Event()
        # Eagle 本地缓存补入库：后台单线程重试，避免阻塞 crawl/定时同步或并发写 Eagle。
        self._eagle_retry_busy = False
        self._last_eagle_retry_attempt = 0.0
        if self._state.get("running"):
            now = fmt_dt(now_local())
            self._state.update({
                "running": False,
                "finished_at": now,
                "last_error": "上次爬虫任务未正常结束（服务已重启），已标记为中断。",
                "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""},
            })
            self._save_locked()

    def _state_path(self):
        return self.cfg.data_dir / "crawler_state.json"

    def _save_locked(self):
        try:
            self.cfg.data_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self._state_path(), self._state)
            self._last_save = time.monotonic()
        except OSError:
            traceback.print_exc()

    def forget_artist(self, artist_id):
        """删除画师/移出爬虫后清理该画师的运行状态记录。"""
        with self._lock:
            results = self._state.get("results")
            if isinstance(results, dict) and artist_id in results:
                results.pop(artist_id, None)
                self._save_locked()

    def is_running_for(self, artist_id):
        with self._lock:
            return bool(self._state.get("running") and to_str((self._state.get("current") or {}).get("artist_id")) == artist_id)

    def running(self):
        with self._lock:
            return bool(self._state.get("running"))

    def cancel(self):
        """请求取消当前抓取任务；当前平台采集在下一个安全边界（通常 0.2 秒内）停止。"""
        with self._lock:
            if not self._state.get("running"):
                return False
            self._cancel_event.set()
            self._state["cancel_requested"] = True
            self._state["cancelled"] = False
            current = self._state.get("current")
            if isinstance(current, dict):
                current["message"] = "正在取消抓取任务，等待当前步骤安全收尾…"
            self._save_locked()
            return True

    # -- Eagle 本地缓存补入库 -------------------------------------------------
    def pending_eagle_artists(self):
        with self._lock:
            results = self._state.get("results")
            if not isinstance(results, dict):
                return []
            return [
                aid for aid, entry in results.items()
                if isinstance(entry, dict) and entry.get("eagle_pending")
                and to_int(entry.get("count"), 0) > 0
            ]

    def kick_eagle_retry(self, force=False, artist_id=""):
        """非阻塞触发一次本地缓存补入库；同一时间只有一个后台重试线程。"""
        with self._lock:
            if self._eagle_retry_busy or self._state.get("running"):
                return False
            pending = [
                aid for aid, entry in (self._state.get("results") or {}).items()
                if isinstance(entry, dict) and entry.get("eagle_pending")
                and to_int(entry.get("count"), 0) > 0
            ]
            if artist_id:
                pending = [aid for aid in pending if aid == artist_id]
            if not pending:
                return False
            now = time.monotonic()
            if not force and (now - self._last_eagle_retry_attempt) < 20.0:
                return False
            self._last_eagle_retry_attempt = now
            self._eagle_retry_busy = True
        thread = threading.Thread(
            target=self._eagle_retry_worker, args=(pending,),
            name="crawler-eagle-retry", daemon=True,
        )
        thread.start()
        return True

    def _eagle_retry_worker(self, pending):
        try:
            for aid in pending[:2]:
                if self.running():
                    break
                try:
                    if self.eagle.public_state().get("running"):
                        # Eagle 同步进行中：不要并发 add（Eagle 对重复/并发添加会弹窗阻塞）。
                        break
                except Exception:
                    pass
                try:
                    self._retry_one_eagle(aid)
                except Exception as exc:  # noqa: BLE001 - 单件失败不影响其他画师，保持 pending 待下次重试
                    traceback.print_exc()
                    self._mark_eagle_retry_error(aid, "%s: %s" % (type(exc).__name__, exc))
                if self.running():
                    break
        finally:
            with self._lock:
                self._eagle_retry_busy = False

    def _mark_eagle_retry_error(self, artist_id, message):
        with self._lock:
            entry = (self._state.get("results") or {}).get(artist_id)
            if isinstance(entry, dict) and entry.get("eagle_pending"):
                entry["eagle_last_retry"] = fmt_dt(now_local())
                entry["eagle_error"] = to_str(message)[:300]
                self._save_locked()

    def _retry_one_eagle(self, artist_id):
        """用本地缓存的作品与图片补做 Eagle 入库；成功后把 works 改回 Eagle 媒体 URL。"""
        doc = load_crawler_works_doc(self.cfg, artist_id)
        if not isinstance(doc, dict):
            self._mark_eagle_retry_error(artist_id, "本地缓存作品文件不存在")
            return False
        works = [dict(w) for w in (doc.get("works") or []) if isinstance(w, dict)]
        local_works = [
            w for w in works
            if not str(w.get("image") or "").startswith(("http://", "https://"))
        ]
        now_text = fmt_dt(now_local())
        if not local_works:
            # 没有待补入库的本地图片：只清理 pending 标记。
            with self._lock:
                entry = (self._state.get("results") or {}).get(artist_id)
                if isinstance(entry, dict):
                    entry.pop("eagle_pending", None)
                    entry.pop("eagle_error", None)
                    self._save_locked()
            return True
        if eagle_media_api is None:
            raise RuntimeError("Eagle 媒体模块不可用")
        _available, _warning, raw_doc, _artists = self.repo.snapshot()
        raw_artists = raw_doc.get("artists") if isinstance(raw_doc, dict) else None
        raw_artist = next(
            (a for a in (raw_artists or []) if isinstance(a, dict) and to_str(a.get("id")) == artist_id),
            None,
        )
        if raw_artist is None:
            self._mark_eagle_retry_error(artist_id, "画师已不存在")
            return False
        folder_id = to_str(raw_artist.get("eagle_folder_id")).strip()
        if not folder_id:
            ids = _eagle_folder_ids_for_artist(self.cfg, raw_artist, artist_id)
            if ids:
                folder_id = ids[0]
        if not folder_id:
            folder_id = eagle_media_api.ensure_artist_folder(
                raw_artist, self.cfg.data_dir, artist_id=artist_id,
            )
        if not folder_id:
            raise RuntimeError("画师尚未关联 Eagle 文件夹")
        # 逐件入库、单件失败继续：成功的改成 Eagle 媒体 URL，失败的保留本地缓存等下次重试；
        # 不再因为一张重复/超时把整批已成功的图送进 Eagle 回收站，也不卡住其余作品。
        retry_errors = []
        updated = eagle_media_api.upload_crawler_works(
            raw_artist, works, self.cfg.media_dir,
            folder_id=folder_id, base_url=self.public_base_url,
            data_dir=self.cfg.data_dir, timeout=90.0,
            best_effort=True, errors_out=retry_errors,
        )
        pending_count = 0
        for work in updated:
            if str(work.get("image") or "").startswith(("http://", "https://")):
                work["storage"] = "eagle"
                work.pop("eagle_error", None)
            else:
                work["storage"] = "local"
                pending_count += 1
        doc["works"] = updated
        doc["eagle_pending"] = pending_count > 0
        if pending_count > 0:
            detail = retry_errors[0] if retry_errors else "Eagle 尚未完成"
            message = "已本地缓存：%d 件已入 Eagle，%d 件待补入库（%s）" % (
                len(updated) - pending_count, pending_count, detail[:180],
            )
            doc["eagle_error"] = message[:400]
        else:
            doc.pop("eagle_error", None)
        works_path = _crawler_works_path(self.cfg, artist_id)
        if works_path is None:
            raise RuntimeError("无法定位本地缓存作品文件")
        with self._lock:
            # 如果用户已启动新一轮抓取，放弃旧结果的回写（Eagle 已上传的条目会在下次
            # 重试时按 URL/指纹复用）；避免旧 works 文档覆盖正在进行的新抓取。
            if self._state.get("running"):
                return False
            atomic_write_json(works_path, doc)
            entry = (self._state.get("results") or {}).get(artist_id)
            if not isinstance(entry, dict):
                entry = {}
                self._state.setdefault("results", {})[artist_id] = entry
            if pending_count > 0:
                entry.update({
                    "status": "ok",
                    "count": len(updated),
                    "message": message,
                    "updated_at": now_text,
                    "eagle_pending": True,
                    "eagle_error": message[:300],
                    "eagle_last_retry": now_text,
                })
                entry.pop("eagle_deferred", None)
            else:
                entry.update({
                    "status": "ok",
                    "count": len(updated),
                    "message": "Eagle 补入库成功：%d 件作品" % len(updated),
                    "updated_at": now_text,
                })
                entry.pop("eagle_pending", None)
                entry.pop("eagle_error", None)
                entry.pop("eagle_last_retry", None)
                entry.pop("eagle_deferred", None)
            # 所有本地缓存都已补入库后，更新全局 Eagle 提示，避免界面一直显示“正在后台入库”。
            still_pending = any(
                isinstance(item, dict) and item.get("eagle_pending") and to_int(item.get("count"), 0) > 0
                for item in (self._state.get("results") or {}).values()
            )
            if not still_pending:
                self._state["eagle"] = {
                    "triggered": False,
                    "message": "本地缓存已补入 Eagle；Eagle 同步将在下次计划检查时执行。",
                }
            self._save_locked()
        return pending_count == 0

    def _eagle_info_locked(self):
        try:
            live = self.eagle.public_state()
            running = bool(live.get("running"))
        except Exception:
            running = False
        info = self._state.get("eagle") if isinstance(self._state.get("eagle"), dict) else {}
        return {
            "running": running,
            "triggered": bool(info.get("triggered")),
            "message": to_str(info.get("message")),
        }

    def public_state(self, include_results=True):
        with self._lock:
            state = copy.deepcopy(self._state)
            if not isinstance(state.get("current"), dict):
                state["current"] = {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""}
            if not isinstance(state.get("results"), dict):
                state["results"] = {}
            state["eagle"] = self._eagle_info_locked()
            if not include_results:
                state.pop("results", None)
            return state

    def status_payload(self):
        state = self.public_state()
        state["ok"] = True
        state["safe_mode"] = bool(self.settings.get().get("safe_mode", True))
        return state

    def index_payload(self):
        state = self.public_state()
        available, warning, doc, artists = self.repo.snapshot()
        counts = {"artists": 0, "works": 0}
        for platform in CRAWLER_PLATFORMS:
            counts[platform] = 0
        entries = []
        for artist in artists:
            targets = _normalize_crawler_targets(artist.get("crawler_targets"), strict=False)
            if not _targets_active(targets):
                continue
            artist_id = to_str(artist.get("id"))
            works_doc = load_crawler_works_doc(self.cfg, artist_id)
            works = works_doc.get("works", []) if works_doc else []
            counts["artists"] += 1
            counts["works"] += len(works)
            for work in works:
                source = to_str(work.get("source")).strip()
                if source in CRAWLER_PLATFORMS:
                    counts[source] += 1
            entries.append({
                "id": artist_id,
                "name": to_str(artist.get("name")),
                "avatar": to_str(artist.get("avatar")),
                "category": to_str(artist.get("category")),
                "main_tag": to_str(artist.get("main_tag")),
                "crawler_targets": targets,
                "crawler_suggestions": _suggest_crawler_targets(artist),
                "crawler_count": max(0, to_int(artist.get("crawler_count"), len(works))),
                "crawler_last": to_str(artist.get("crawler_last")),
                "crawler_state": _crawler_state_for(self.cfg, artist_id, works),
            })
        return {
            "ok": True,
            "running": bool(state.get("running")),
            "current": state.get("current"),
            "started_at": state.get("started_at"),
            "finished_at": state.get("finished_at"),
            "last_error": state.get("last_error"),
            "eagle": state.get("eagle"),
            "safe_mode": bool(self.settings.get().get("safe_mode", True)),
            "counts": counts,
            "artists": entries,
        }

    def _claim_locked(self, artist_ids, trigger, sync_eagle, only_platform=None, incremental=True):
        if self._state.get("running"):
            raise ApiError(409, "crawler_busy", "爬虫任务正在进行中，请等待当前任务结束。")
        # 注意：Eagle 本地缓存补入库（_eagle_retry_busy）不再阻止新的抓取。
        # 补入库是后台尽力而为的任务；若用户此时启动更新，抓取立即开始，
        # 补入库线程在写入 works 前检测到 running 会放弃回写，避免覆盖新结果。
        if not artist_ids:
            raise ApiError(400, "no_artists", "爬虫列表为空，请先把画师加入爬虫列表。")
        self._state.update({
            "running": True,
            "platform": only_platform or None,
            "incremental": bool(incremental),
            "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": "任务排队中…"},
            "started_at": fmt_dt(now_local()),
            "finished_at": None,
            "last_error": None,
            "cancel_requested": False,
            "cancelled": False,
            "eagle": {"triggered": False, "message": ""},
        })
        self._cancel_event.clear()
        self._save_locked()

    def start(self, artist_ids, trigger="crawl", sync_eagle=True, only_platform=None, incremental=True):
        queue = [to_str(item) for item in artist_ids if to_str(item)]
        queue = list(dict.fromkeys(queue))
        platform = to_str(only_platform).strip() or None
        if platform is not None and platform not in CRAWLER_PLATFORMS:
            raise ValueError("不支持的平台：%s" % platform)
        with self._lock:
            self._claim_locked(queue, trigger, sync_eagle, platform, incremental=incremental)
        thread = threading.Thread(
            target=self._run_thread,
            args=(queue, bool(sync_eagle), trigger, platform, bool(incremental)),
            name="crawler",
            daemon=True,
        )
        thread.start()
        return self.public_state()

    def _on_progress(self, artist_id, artist_name, phase, done, total, message):
        with self._lock:
            current = self._state.setdefault("current", {})
            current.update({
                "artist_id": to_str(artist_id),
                "artist_name": to_str(artist_name),
                "phase": to_str(phase),
                "done": max(0, to_int(done, 0)),
                "total": max(0, to_int(total, 0)),
                "message": to_str(message),
            })
            now = time.monotonic()
            phase_changed = to_str(phase) != self._last_phase
            if phase_changed or to_str(phase) in ("save", "done", "error") or (now - self._last_save) >= 0.25:
                self._last_phase = to_str(phase)
                self._save_locked()

    def _run_thread(self, queue, sync_eagle, trigger, only_platform=None, incremental=True):
        any_completed = False
        cancelled = False
        last_error = None
        platform_label = CRAWLER_LABELS.get(only_platform or "", only_platform or "")
        try:
            for artist_id in queue:
                if self._cancel_event.is_set():
                    cancelled = True
                    break
                available, warning, doc, artists = self.repo.snapshot()
                artist = next((a for a in artists if to_str(a.get("id")) == artist_id), None)
                if artist is None:
                    entry = {"status": "error", "count": 0, "message": "画师档案不存在（可能已被删除）。", "updated_at": fmt_dt(now_local())}
                    with self._lock:
                        self._state["results"][artist_id] = entry
                        self._save_locked()
                    last_error = entry["message"]
                    continue
                artist_name = to_str(artist.get("name")) or artist_id
                targets = _normalize_crawler_targets(artist.get("crawler_targets"), strict=False)
                with self._lock:
                    self._state["current"] = {
                        "artist_id": artist_id, "artist_name": artist_name,
                        "phase": "start", "done": 0, "total": 0, "message": "准备抓取…",
                    }
                    self._save_locked()
                if not _targets_active(targets):
                    entry = {"status": "empty", "count": 0, "message": "未设置爬虫目标。", "updated_at": fmt_dt(now_local())}
                    with self._lock:
                        self._state["results"][artist_id] = entry
                        self._save_locked()
                    continue
                if only_platform and not (targets.get(only_platform) or []):
                    entry = {
                        "status": "empty", "count": 0,
                        "message": "未设置 %s 爬取目标。" % platform_label,
                        "updated_at": fmt_dt(now_local()),
                    }
                    with self._lock:
                        self._state["results"][artist_id] = entry
                        self._save_locked()
                    continue
                module = _crawler_module()
                if module is None:
                    entry = {"status": "error", "count": 0, "message": "爬虫模块 app/crawler.py 不可用。", "updated_at": fmt_dt(now_local())}
                    with self._lock:
                        self._state["results"][artist_id] = entry
                        self._save_locked()
                    last_error = entry["message"]
                    continue
                safe_mode = bool(self.settings.get().get("safe_mode", True))
                progress = lambda phase, done, total, message, aid=artist_id, name=artist_name: self._on_progress(aid, name, phase, done, total, message)  # noqa: E731
                # Eagle 入库需要画师文件夹：优先用显式绑定/state 映射，缺失时自动按
                # 「画师收集器/<主分类>/<画师名>」创建并回写 state，避免抓完才报未关联。
                eagle_folder_id = to_str(artist.get("eagle_folder_id")).strip()
                if not eagle_folder_id:
                    try:
                        _folder_ids = _eagle_folder_ids_for_artist(self.cfg, artist, artist_id)
                    except Exception:
                        _folder_ids = []
                    if _folder_ids:
                        eagle_folder_id = _folder_ids[0]
                if not eagle_folder_id and eagle_media_api is not None:
                    try:
                        eagle_folder_id = eagle_media_api.ensure_artist_folder(
                            artist, self.cfg.data_dir, artist_id=artist_id,
                        )
                    except Exception as exc:  # noqa: BLE001 - 建夹失败仍继续抓取，入库时给出明确错误
                        traceback.print_exc()
                        print("[crawler] 自动确保 Eagle 画师文件夹失败：%s" % exc, flush=True)
                entry = None
                try:
                    crawl_kwargs = {
                        "safe_mode": safe_mode,
                        "data_dir": str(self.cfg.data_dir), "media_dir": str(self.cfg.media_dir),
                        "progress": progress,
                        "only_platform": only_platform,
                    }
                    # 兼容旧测试/自定义 crawler mock（不接受新增 Eagle 入库参数时按旧签名调用）。
                    try:
                        _params = inspect.signature(module.crawl_artist).parameters
                        if "eagle_upload" in _params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values()):
                            crawl_kwargs.update({
                                "eagle_upload": True,
                                "eagle_folder_id": eagle_folder_id,
                                "eagle_artist": artist,
                                "eagle_base_url": self.public_base_url,
                                "eagle_data_dir": str(self.cfg.data_dir),
                            })
                            # 本地优先：抓取线程只负责下载并落本地缓存；Eagle 入库由
                            # 后台队列集中处理，不再让 100+ 张图串行等 Eagle 导致
                            # 进度条卡在 120/120 或失败时整批回滚进回收站。
                            if "eagle_deferred" in _params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values()):
                                crawl_kwargs["eagle_deferred"] = True
                        if "cancel_event" in _params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values()):
                            crawl_kwargs["cancel_event"] = self._cancel_event
                        if "incremental" in _params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values()):
                            crawl_kwargs["incremental"] = bool(incremental)
                    except (TypeError, ValueError):
                        pass
                    result = module.crawl_artist(artist_id, targets, **crawl_kwargs)
                    if not isinstance(result, dict):
                        result = load_crawler_works_doc(self.cfg, artist_id) or {}
                    if self._cancel_event.is_set():
                        cancelled = True
                        now_text = fmt_dt(now_local())
                        with self._lock:
                            self._state["results"][artist_id] = {
                                "status": "cancelled", "count": 0,
                                "message": "已取消抓取（当前结果未计入统计）。",
                                "updated_at": now_text,
                            }
                            self._save_locked()
                        break
                    works = [work for work in (result.get("works") or []) if isinstance(work, dict)]
                    count = len(works)
                    errors = []
                    sources = result.get("sources") if isinstance(result.get("sources"), dict) else {}
                    for platform in CRAWLER_PLATFORMS:
                        source_info = sources.get(platform)
                        if isinstance(source_info, dict):
                            for message in source_info.get("errors") or []:
                                text = to_str(message)
                                if text and text not in errors:
                                    errors.append(text)
                    for message in result.get("errors") or []:
                        text = to_str(message)
                        if text and text not in errors:
                            errors.append(text)
                    now_text = fmt_dt(now_local())
                    selected_count = count
                    if only_platform:
                        source_info = sources.get(only_platform)
                        selected_count = to_int(source_info.get("count"), 0) if isinstance(source_info, dict) else 0
                    eagle_pending = bool(result.get("eagle_pending"))
                    eagle_error = to_str(result.get("eagle_error"))
                    eagle_deferred = bool(result.get("eagle_deferred"))
                    if eagle_deferred:
                        eagle_pending = True
                    incremental_result = bool(result.get("incremental", False))
                    new_count = to_int(result.get("new_count"), selected_count if incremental_result else count)
                    total_count = to_int(result.get("total_count"), count)
                    if incremental_result and total_count <= 0:
                        total_count = count
                    if only_platform:
                        if incremental_result:
                            if count > 0:
                                status = "ok"
                                if new_count > 0:
                                    message = "增量更新：%s 新增 %d 件，当前共 %d 件作品" % (
                                        platform_label, new_count, count,
                                    )
                                else:
                                    message = "增量更新：%s 未发现新作品，当前共 %d 件作品" % (
                                        platform_label, count,
                                    )
                                if errors and not eagle_pending:
                                    message += (
                                        "（来源错误，已保留旧作品）" if new_count == 0
                                        else "（部分内容受限）"
                                    )
                            elif errors:
                                status = "error"
                                message = errors[0][:200]
                            else:
                                status = "empty"
                                message = "未找到 %s 作品" % platform_label
                        elif (selected_count > 0 or count > 0) and (count > 0 or not errors):
                            status = "ok"
                            if count > 0:
                                message = "抓取完成：%s 新增/更新 %d 件，当前共 %d 件作品" % (
                                    platform_label, selected_count, count,
                                )
                            else:
                                message = "抓取完成：%s 返回 %d 件，当前共 0 件作品" % (
                                    platform_label, selected_count,
                                )
                            if errors:
                                message += "（部分内容受限）"
                        elif errors:
                            # 例如：来源返回 13 件，但 Eagle 入库失败导致 works 为空；
                            # 必须展示真实错误，不能误报为「抓取完成」。
                            status = "error"
                            message = errors[0][:200]
                        else:
                            status = "empty"
                            message = "未找到 %s 作品" % platform_label
                    elif incremental_result:
                        if count > 0:
                            status = "ok"
                            if new_count > 0:
                                message = "增量更新：新增 %d 件，当前共 %d 件作品" % (new_count, count)
                            else:
                                message = "增量更新：未发现新作品，当前共 %d 件作品" % count
                            if errors and not eagle_pending:
                                message += (
                                    "（来源错误，已保留旧作品）" if new_count == 0
                                    else "（部分来源受限）"
                                )
                        elif errors:
                            status = "error"
                            message = errors[0][:200]
                        else:
                            status = "empty"
                            message = "未找到新作品"
                    elif count > 0:
                        status = "ok"
                        message = "抓取完成：%d 件作品" % count
                        if errors:
                            message += "（部分来源受限）"
                    elif errors:
                        status = "error"
                        message = errors[0][:200]
                    else:
                        status = "empty"
                        message = "未找到作品"
                    if eagle_pending and count > 0:
                        # 本地缓存已落盘并可查看，Eagle 入库失败只作为延迟任务，不把抓取标成失败。
                        added_for_msg = new_count if incremental_result else max(selected_count, count)
                        if eagle_deferred:
                            if only_platform:
                                message = "已本地缓存：%s 新增/更新 %d 件，共 %d 件；Eagle 正在后台入库" % (
                                    platform_label, added_for_msg, count,
                                )
                            else:
                                message = "已本地缓存：新增 %d 件，共 %d 件作品；Eagle 正在后台入库" % (
                                    added_for_msg, count,
                                )
                        elif only_platform:
                            message = "已本地缓存：%s 新增/更新 %d 件，共 %d 件；%s（将自动重试入库）" % (
                                platform_label, added_for_msg, count,
                                eagle_error or "Eagle 入库失败",
                            )
                        else:
                            message = "已本地缓存：新增 %d 件，共 %d 件作品；%s（将自动重试入库）" % (
                                added_for_msg, count, eagle_error or "Eagle 入库失败",
                            )
                    entry = {"status": status, "count": count, "message": message, "updated_at": now_text}
                    if eagle_pending and count > 0:
                        entry["eagle_pending"] = True
                        if eagle_error:
                            entry["eagle_error"] = eagle_error[:300]
                        if eagle_deferred:
                            entry["eagle_deferred"] = True
                    if status in ("ok", "empty"):
                        any_completed = True
                        try:
                            self.repo.record_crawler_result(artist_id, count, now_text)
                        except ApiError as exc:
                            if exc.status == 404:
                                entry["message"] = (message + "（画师随后被删除，未写回统计）")[:200]
                            else:
                                traceback.print_exc()
                        except Exception:
                            traceback.print_exc()
                    if status == "error":
                        last_error = message
                except Exception as exc:
                    if self._cancel_event.is_set() or exc.__class__.__name__ == "CrawlCancelled":
                        cancelled = True
                        now_text = fmt_dt(now_local())
                        with self._lock:
                            self._state["results"][artist_id] = {
                                "status": "cancelled", "count": 0,
                                "message": "已取消抓取。",
                                "updated_at": now_text,
                            }
                            self._save_locked()
                        break
                    traceback.print_exc()
                    entry = {
                        "status": "error", "count": 0,
                        "message": ("抓取失败：%s" % exc)[:200],
                        "updated_at": fmt_dt(now_local()),
                    }
                    last_error = entry["message"]
                with self._lock:
                    self._state["results"][artist_id] = entry
                    self._save_locked()
                    self._last_phase = ""
            # 收尾：标记任务结束，再触发 Eagle 同步
            with self._lock:
                self._state.update({
                    "running": False,
                    "finished_at": fmt_dt(now_local()),
                    "last_error": last_error,
                    "cancel_requested": False,
                    "cancelled": cancelled,
                    "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""},
                })
                self._save_locked()
            if cancelled:
                eagle_info = {"triggered": False, "message": "抓取任务已取消，未触发 Eagle 同步。"}
            elif sync_eagle and any_completed and eagle_pending:
                eagle_info = {
                    "triggered": False,
                    "message": "本地缓存已保存，Eagle 正在后台入库；入库完成后再进行同步检查。",
                }
            elif sync_eagle and any_completed:
                try:
                    self.eagle.start(trigger="crawler")
                    eagle_info = {"triggered": True, "message": "已自动启动 Eagle 同步。"}
                except ApiError as exc:
                    eagle_info = {"triggered": False, "message": "Eagle 同步未启动：%s" % exc.message}
                except Exception as exc:
                    eagle_info = {"triggered": False, "message": "Eagle 同步未启动：%s" % exc}
            elif sync_eagle:
                eagle_info = {"triggered": False, "message": "抓取失败，未触发 Eagle 同步。"}
            else:
                eagle_info = {"triggered": False, "message": "未请求同步 Eagle。"}
            with self._lock:
                self._state["eagle"] = eagle_info
                self._save_locked()
        except Exception as exc:
            traceback.print_exc()
            with self._lock:
                self._state.update({
                    "running": False,
                    "finished_at": fmt_dt(now_local()),
                    "last_error": ("爬虫任务内部错误：%s" % exc)[:200],
                    "cancel_requested": False,
                    "cancelled": False,
                    "current": {"artist_id": "", "artist_name": "", "phase": "", "done": 0, "total": 0, "message": ""},
                    "eagle": {"triggered": False, "message": "任务异常结束。"},
                })
                self._save_locked()


class SyncManager:
    """数据同步任务管理器：运行 tools/sync_all.py，维护 sync_state.json / 日志 / 历史。"""

    def __init__(self, cfg, settings, eagle):
        self.cfg = cfg
        self.settings = settings
        self.eagle = eagle
        self._lock = threading.RLock()
        self._state = self._blank()
        self._recovered = False
        self._thread = None
        self._load_state()

    def _blank(self):
        return {
            "running": False, "last_run": None, "ok": None,
            "started_at": None, "finished_at": None, "exit_code": None,
            "error": None, "message": None, "trigger": None,
            "sources": [], "sync_eagle": None, "eagle_result": None,
            "log_file": None, "log_tail": "", "history": [], "updated_at": None,
        }

    def _state_path(self):
        return self.cfg.sync_state_file

    def _script(self):
        return self.cfg.tools_dir / "sync_all.py"

    def script_available(self):
        return self._script().is_file()

    @property
    def recovered(self):
        return self._recovered

    def is_running(self):
        with self._lock:
            return bool(self._state.get("running"))

    def _save_locked(self):
        try:
            self.cfg.data_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self._state_path(), self._state)
        except OSError:
            traceback.print_exc()

    def _load_state(self):
        raw = _parse_job_file(self._state_path(), self._blank)
        if raw is None:
            return
        state = self._blank()
        for key in state:
            if key in raw:
                state[key] = copy.deepcopy(raw[key])
        state["history"] = _trim_history(state.get("history"))
        state["running"] = bool(state.get("running"))
        state["sources"] = [s for s in (state.get("sources") or []) if isinstance(s, str)] if isinstance(state.get("sources"), list) else []
        state["log_tail"] = to_str(state.get("log_tail"))[-LOG_TAIL_LIMIT:]
        if state["running"]:
            now = fmt_dt(now_local())
            message = "上次同步未正常结束（服务已重启），已标记为中断；可在设置页重新触发同步。"
            state.update({
                "running": False, "ok": False, "finished_at": now, "last_run": now,
                "error": message, "message": message, "exit_code": None,
                "trigger": state.get("trigger") or "recovered", "updated_at": now,
                "log_tail": (to_str(state.get("log_tail")) + "\n" + message)[-LOG_TAIL_LIMIT:],
            })
            state["history"] = _trim_history([{
                "started_at": state.get("started_at"), "finished_at": now, "ok": False,
                "exit_code": None, "trigger": "recovered", "sources": state.get("sources") or [],
                "error": message, "log_file": state.get("log_file"), "eagle_result": None,
            }] + state["history"])
            self._state = state
            self._recovered = True
            self._save_locked()
        else:
            self._state = state

    def public_state(self):
        with self._lock:
            state = _copy_job_state(self._state)
            log_ref = state.get("log_file")
            if isinstance(log_ref, str) and log_ref:
                log_path = Path(log_ref)
                if not log_path.is_absolute():
                    log_path = self.cfg.root / log_path
                if log_path.is_file():
                    state["log_tail"] = tail_text(log_path)
            now = now_local()
            state["now"] = fmt_dt(now)
            state["now_ts"] = int(now.timestamp())
            state["script_available"] = self.script_available()
            return state

    def _new_log_path(self, now):
        self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
        base = "sync_%s" % now.strftime("%Y%m%d_%H%M%S")
        candidate = self.cfg.logs_dir / (base + ".log")
        counter = 2
        while candidate.exists():
            candidate = self.cfg.logs_dir / ("%s_%d.log" % (base, counter))
            counter += 1
        return candidate

    def start(self, trigger="manual"):
        with self._lock:
            if self._state.get("running"):
                raise ApiError(409, "sync_busy", "同步任务正在进行中，请稍候再试。")
            if not self._script().is_file():
                raise ApiError(
                    503, "sync_script_missing",
                    "未找到同步脚本 tools/sync_all.py，暂时无法运行同步。请确认工具脚本已就位后重试。",
                    extra={"script": "tools/sync_all.py", "script_available": False},
                )
            settings = self.settings.get()
            sources = [s for s in (settings.get("sources") or []) if s in ALLOWED_SOURCES]
            sync_eagle = bool(settings.get("sync_eagle", True))
            now = now_local()
            log_path = self._new_log_path(now)
            self._state.update({
                "running": True, "started_at": fmt_dt(now), "finished_at": None, "ok": None,
                "exit_code": None, "error": None, "message": "同步进行中…", "trigger": trigger,
                "sources": sources, "sync_eagle": sync_eagle, "eagle_result": None,
                "log_file": self.cfg.display_path(log_path), "log_tail": "",
                "updated_at": fmt_dt(now),
            })
            self._save_locked()
        thread = threading.Thread(target=self._run_thread, args=(trigger, sources, sync_eagle, log_path, now), name="sync-run", daemon=True)
        with self._lock:
            self._thread = thread
        thread.start()
        return self.public_state()

    def record_missing_attempt(self, trigger="schedule"):
        """调度到期但脚本缺失：记录一次失败并推进 next_run，避免每秒重试。"""
        with self._lock:
            if self._state.get("running"):
                return
            now = now_local()
            sources = [s for s in (self.settings.get().get("sources") or []) if s in ALLOWED_SOURCES]
            message = "未找到同步脚本 tools/sync_all.py，无法自动运行同步；请确认工具脚本已就位。"
            self._state.update({
                "running": False, "started_at": fmt_dt(now), "finished_at": fmt_dt(now),
                "last_run": fmt_dt(now), "ok": False, "exit_code": None, "error": message,
                "message": message, "trigger": trigger, "sources": sources, "sync_eagle": None,
                "eagle_result": None, "log_file": None, "log_tail": message,
                "updated_at": fmt_dt(now),
            })
            entry = {
                "started_at": fmt_dt(now), "finished_at": fmt_dt(now), "ok": False,
                "exit_code": None, "trigger": trigger, "sources": sources,
                "error": message, "log_file": None, "eagle_result": None,
            }
            self._state["history"] = _trim_history([entry] + list(self._state.get("history") or []))
            self._save_locked()
        self.settings.record_run(now)

    def _run_thread(self, trigger, sources, sync_eagle, log_path, started):
        try:
            self._run(trigger, sources, sync_eagle, log_path, started)
        except Exception as exc:
            traceback.print_exc()
            try:
                self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
                with open(log_path, "a", encoding="utf-8", errors="replace") as logf:
                    logf.write("\n[%s] 同步任务内部错误：%s\n" % (fmt_dt(now_local()), exc))
                    logf.write(traceback.format_exc())
            except OSError:
                pass
            self._finalize(log_path, 127, "同步任务内部错误：%s" % exc, trigger, sources, sync_eagle, "failed")

    def _run(self, trigger, sources, sync_eagle, log_path, started):
        self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
        source_arg = ",".join(sources) if sources else "all"
        script = self._script()
        cmd = [sys.executable, "-u", str(script), "--source", source_arg]
        display_cmd = "python tools/sync_all.py --source %s" % source_arg
        code = 127
        error = None
        eagle_result = None
        try:
            with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
                logf.write("画师档案库 · 数据同步日志\n")
                logf.write("开始时间：%s\n触发方式：%s\n来源：%s\n命令：%s\n%s\n" % (fmt_dt(started), trigger, source_arg, display_cmd, "-" * 60))
                logf.flush()
                if not script.is_file():
                    code = 127
                    error = "未找到同步脚本 tools/sync_all.py。"
                    logf.write("[%s] %s\n" % (fmt_dt(now_local()), error))
                else:
                    try:
                        proc = subprocess.run(
                            cmd, cwd=str(self.cfg.root), stdout=logf, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, timeout=SYNC_TIMEOUT_SECONDS,
                            env=child_env(), creationflags=_creationflags(),
                        )
                        code = int(proc.returncode)
                    except subprocess.TimeoutExpired:
                        code = 124
                        error = "同步超时（超过 %d 秒），已终止子进程。" % SYNC_TIMEOUT_SECONDS
                        logf.write("\n[%s] %s\n" % (fmt_dt(now_local()), error))
                    except OSError as exc:
                        code = 127
                        error = "无法启动同步脚本：%s" % exc
                        logf.write("\n[%s] %s\n" % (fmt_dt(now_local()), error))
                    else:
                        if code != 0:
                            error = "同步脚本执行失败（退出码 %s），请查看日志。详情见 data/logs 目录。" % code
                logf.write("\n%s\n[%s] sync_all.py 结束，退出码 %s\n" % ("-" * 60, fmt_dt(now_local()), code))
                logf.flush()

                # 数据同步成功且开启 sync_eagle 时，追加调用 Eagle 同步；Eagle 失败/缺失只记日志，不影响整体 ok。
                if code == 0 and sync_eagle:
                    if self.eagle is None:
                        eagle_result = "skipped"
                        logf.write("[%s] 未配置 Eagle 同步模块，已跳过。\n" % fmt_dt(now_local()))
                    else:
                        logf.write("[%s] 开始同步 Eagle（独立日志：data/logs/eagle.log）…\n" % fmt_dt(now_local()))
                        logf.flush()
                        try:
                            result = self.eagle.run_blocking(trigger="auto")
                        except Exception as exc:
                            result = {"ok": False, "error": "Eagle 同步异常：%s" % exc, "exit_code": None}
                        if result.get("ok"):
                            eagle_result = "ok"
                            logf.write("[%s] Eagle 同步完成。\n" % fmt_dt(now_local()))
                        elif result.get("busy"):
                            eagle_result = "busy"
                            logf.write("[%s] Eagle 正在同步中，已跳过本次自动 Eagle 同步：%s\n" % (fmt_dt(now_local()), result.get("error") or ""))
                        elif result.get("skipped"):
                            eagle_result = "skipped"
                            logf.write("[%s] 未找到 tools/eagle_sync.py，已跳过 Eagle 同步。\n" % fmt_dt(now_local()))
                        else:
                            eagle_result = "failed"
                            logf.write("[%s] Eagle 同步未成功（不影响数据同步）：%s\n" % (fmt_dt(now_local()), result.get("error") or ""))
                        logf.flush()
                elif sync_eagle and code != 0:
                    eagle_result = "skipped_due_to_failure"
                    logf.write("[%s] 数据同步未成功，跳过 Eagle 同步。\n" % fmt_dt(now_local()))
                logf.write("[%s] 任务结束。\n" % fmt_dt(now_local()))
                logf.flush()
        except OSError as exc:
            code = code if code != 0 else 127
            error = error or ("同步日志写入失败：%s" % exc)
        self._finalize(log_path, code, error, trigger, sources, sync_eagle, eagle_result)

    def _finalize(self, log_path, code, error, trigger, sources, sync_eagle, eagle_result):
        finish = now_local()
        tail = tail_text(log_path)
        ok = (code == 0 and error is None)
        if ok:
            message = "同步完成，数据已更新。"
            if self.cfg.artists_file.exists():
                pass
            else:
                message += "（尚未发现 data/curated/artists.json，请检查同步脚本输出）"
            if eagle_result == "ok":
                message += " Eagle 已同步。"
            elif eagle_result == "failed":
                message += " Eagle 同步未成功，详见 data/logs/eagle.log（不影响数据同步结果）。"
            elif eagle_result == "skipped":
                message += " 未找到 tools/eagle_sync.py，已跳过 Eagle 同步。"
            elif eagle_result == "busy":
                message += " Eagle 正在同步中，已跳过自动 Eagle 同步。"
        else:
            message = error or "同步失败，请查看日志。"
        with self._lock:
            state = self._state
            state.update({
                "running": False, "finished_at": fmt_dt(finish), "last_run": fmt_dt(finish),
                "ok": ok, "exit_code": code, "error": error, "message": message,
                "eagle_result": eagle_result, "log_tail": tail, "updated_at": fmt_dt(finish),
                "trigger": trigger, "sources": sources, "sync_eagle": sync_eagle,
            })
            entry = {
                "started_at": state.get("started_at"), "finished_at": fmt_dt(finish), "ok": ok,
                "exit_code": code, "trigger": trigger, "sources": sources, "error": error,
                "message": message, "log_file": state.get("log_file"), "eagle_result": eagle_result,
            }
            state["history"] = _trim_history([entry] + list(state.get("history") or []))
            self._save_locked()
        # 更新 settings.last_run / next_run（无论成败都推进，避免调度器死循环）
        try:
            self.settings.record_run(finish)
        except Exception:
            traceback.print_exc()


class Scheduler(threading.Thread):
    """轻量定时线程：按 settings.enabled / next_run 到期触发同步任务。"""

    def __init__(self, ctx, tick_seconds=1.0):
        super().__init__(name="artist-archive-scheduler", daemon=True)
        self.ctx = ctx
        self.tick_seconds = max(0.1, float(tick_seconds))
        self._stop_event = threading.Event()
        self.alive = True
        self.last_tick = None
        self.last_error = None
        self.last_trigger = None
        # 定时同步完成后再做一轮已配置画师的增量抓取（新作品→Eagle）。
        self._auto_crawl_pending = False
        self.last_auto_crawl = None

    def stop(self):
        self._stop_event.set()

    def run(self):
        try:
            while not self._stop_event.is_set():
                try:
                    self.tick_once()
                except Exception as exc:
                    self.last_error = "%s: %s" % (type(exc).__name__, exc)
                    traceback.print_exc()
                self.last_tick = fmt_dt(now_local())
                if self._stop_event.wait(self.tick_seconds):
                    break
        finally:
            self.alive = False

    def tick_once(self):
        # 本地缓存补入库：Eagle 临时不可用/超时后，随定时线程低频重试（非阻塞）。
        try:
            try:
                eagle_busy = bool(self.ctx.eagle.public_state().get("running"))
            except Exception:
                eagle_busy = False
            if not eagle_busy and not self.ctx.sync.is_running():
                self.ctx.crawler.kick_eagle_retry()
        except Exception:
            traceback.print_exc()
        settings = self.ctx.settings
        sync = self.ctx.sync
        enabled, due = settings.ensure_next_run(now_local())
        now = now_local()
        if enabled and due is not None and now >= due and not sync.is_running():
            try:
                sync.start(trigger="schedule")
                self.last_trigger = fmt_dt(now)
                self._auto_crawl_pending = True
            except ApiError as exc:
                if exc.code == "sync_script_missing":
                    sync.record_missing_attempt(trigger="schedule")
                    self.last_trigger = fmt_dt(now)
                    self._auto_crawl_pending = True
                elif exc.code == "sync_busy":
                    pass
                else:
                    raise
        if not self._auto_crawl_pending:
            return
        if sync.is_running():
            return
        self._auto_crawl_pending = False
        try:
            self._start_auto_crawl(settings.get())
        except ApiError as exc:
            self.last_error = "自动增量抓取：%s" % exc.message
        except Exception as exc:
            self.last_error = "自动增量抓取：%s: %s" % (type(exc).__name__, exc)
            traceback.print_exc()

    def _start_auto_crawl(self, settings):
        """同步结束后，对已配置且有抓取目标的画师启动增量抓取；只抓 sources 选中的平台。"""
        crawler = self.ctx.crawler
        if crawler.running():
            self._auto_crawl_pending = True
            return
        sources = {str(s).strip().lower() for s in (settings.get("sources") or []) if str(s).strip()}
        doc, _warning = load_artists_doc(self.ctx.cfg)
        artists = (doc or {}).get("artists") or []
        artist_ids = []
        for artist in artists:
            if not isinstance(artist, dict):
                continue
            aid = to_str(artist.get("id")).strip()
            targets = _normalize_crawler_targets(artist.get("crawler_targets"), strict=False)
            # 仅抓 settings.sources 中启用的平台，且必须有非空目标；无目标（例如仅导入未配置）不抓。
            active = {k: v for k, v in targets.items() if k in sources and _targets_active({k: v})}
            if aid and active:
                artist_ids.append(aid)
        if not artist_ids:
            return
        crawler.start(
            artist_ids, trigger="schedule", sync_eagle=bool(settings.get("sync_eagle", True)),
            incremental=True,
        )
        self.last_auto_crawl = fmt_dt(now_local())


# ---------------------------------------------------------------------------
# 应用上下文
# ---------------------------------------------------------------------------
class AppContext:
    def __init__(self, cfg, scheduler_tick=1.0, enable_scheduler=True):
        self.cfg = cfg
        self.started_at = fmt_dt(now_local())
        self.repo = Repo(cfg)
        self.settings = SettingsStore(cfg)
        self.eagle = EagleManager(cfg)
        self.crawler = CrawlerManager(cfg, self.repo, self.settings, self.eagle)
        self.sync = SyncManager(cfg, self.settings, self.eagle)
        # Cookie 存储模块默认落在 <项目根>/data；隔离数据目录（--data-dir）时同步到对应目录，
        # 避免预览/验收服务器把 Cookie 写进真实数据目录。
        if crawler_auth_api is not None:
            try:
                auth_path = (Path(cfg.data_dir) / "crawler_auth.json").resolve()
                if auth_path != (DEFAULT_ROOT / "data" / "crawler_auth.json").resolve():
                    crawler_auth_api.AUTH_FILE = auth_path
            except Exception:  # pragma: no cover
                traceback.print_exc()
        # Chrome 登录态采集桥的状态/Cookie 文件也必须落在本次 data_dir（隔离预览不污染真实 data）。
        if chrome_bridge_api is not None:
            try:
                chrome_bridge_api.configure(data_dir=str(cfg.data_dir))
            except Exception:  # pragma: no cover
                traceback.print_exc()
        # 软件内登录窗口：会话状态/线程由 AppContext 持有；实例化时不启动浏览器。
        self.crawler_login = None
        if crawler_login_api is not None:
            try:
                self.crawler_login = crawler_login_api.CrawlerLoginManager(
                    data_dir=cfg.data_dir, auth_module=crawler_auth_api
                )
            except Exception:  # pragma: no cover - 模块异常时路由返回可读错误
                traceback.print_exc()
        self.settings.bootstrap()
        if self.sync.recovered:
            self.settings.postpone_after_recovery()
        self.scheduler = Scheduler(self, tick_seconds=scheduler_tick) if enable_scheduler else None
        if self.scheduler is not None:
            self.scheduler.start()

    def scheduler_info(self):
        sched = self.scheduler
        return {
            "enabled": sched is not None,
            "alive": bool(sched is not None and sched.alive),
            "tick_seconds": sched.tick_seconds if sched is not None else None,
            "last_tick": sched.last_tick if sched is not None else None,
            "last_trigger": sched.last_trigger if sched is not None else None,
            "last_error": sched.last_error if sched is not None else None,
        }

    def close(self):
        if self.crawler_login is not None:
            try:
                self.crawler_login.shutdown()
            except Exception:  # pragma: no cover
                traceback.print_exc()
        if self.scheduler is not None:
            self.scheduler.stop()

    def sync_status_payload(self):
        payload = self.sync.public_state()
        settings_public = self.settings.get_public()
        payload["next_run"] = settings_public.get("next_run")
        payload["next_run_ts"] = settings_public.get("next_run_ts")
        payload["sync_enabled"] = settings_public.get("enabled")
        payload["interval_hours"] = settings_public.get("interval_hours")
        payload["sync_eagle_enabled"] = settings_public.get("sync_eagle")
        payload["scheduler"] = self.scheduler_info()
        payload["sources_available"] = settings_public.get("sources_available")
        return payload

    def sync_brief(self):
        state = self.sync.public_state()
        return {
            "running": state.get("running"), "last_run": state.get("last_run"),
            "ok": state.get("ok"), "message": state.get("message"),
            "started_at": state.get("started_at"), "finished_at": state.get("finished_at"),
        }

    def eagle_status_payload(self):
        eagle_state, warning = load_eagle_state(self.cfg)
        sync_state = self.eagle.public_state()
        now = now_local()
        return {
            "ok": True,
            "available": eagle_state is not None,
            "message": warning,
            "state": eagle_state,
            "sync": sync_state,
            "running": bool(sync_state.get("running")),
            "log_tail": sync_state.get("log_tail", ""),
            "script_available": bool(sync_state.get("script_available")),
            "now": fmt_dt(now),
            "now_ts": int(now.timestamp()),
            "tools": {"eagle_script": "tools/eagle_sync.py", "state_file": self.cfg.display_path(self.cfg.eagle_state_file)},
        }

    # -- Eagle 文件夹关联（真实目录列举 + 本地绑定） ------------------------
    def eagle_folders_payload(self):
        cfg = self.cfg
        data = None
        if eagle_links_api is not None:
            try:
                data = eagle_links_api.list_folders(
                    data_dir=cfg.data_dir,
                    state_file=cfg.eagle_state_file,
                    curated_file=cfg.artists_file,
                    imported_file=self.repo.imported_file,
                )
            except Exception:  # noqa: BLE001 - 模块异常时退回内置只读列举
                traceback.print_exc()
                data = None
        if isinstance(data, dict):
            folders = data.get("folders") if isinstance(data.get("folders"), list) else []
            root_id = to_str(data.get("root_folder_id")).strip()
            return {
                "ok": True,
                "available": bool(data.get("available")),
                "message": to_str(data.get("error")).strip(),
                "root_folder_id": root_id,
                "root_exists": bool(data.get("root_exists", data.get("root_found"))),
                "root_name": to_str(data.get("root_name")).strip() or "画师收集器",
                "folders": folders,
                "total": to_int(data.get("total"), len(folders)),
                "linked_count": to_int(data.get("linked_count"), 0),
            }
        return _eagle_folder_listing(cfg, self.repo)

    def set_eagle_folder(self, artist_id, folder_id):
        """绑定/解绑已有 Eagle 文件夹；只改本地映射，不删除或移动 Eagle 内容。"""
        aid = to_str(artist_id).strip()
        fid = to_str(folder_id).strip()
        if not aid:
            raise ApiError(400, "invalid_artist_id", "缺少画师 ID。")
        if eagle_links_api is None:
            raise ApiError(503, "eagle_links_unavailable", "Eagle 关联模块不可用（app/eagle_links.py 未加载），请检查安装文件。")
        cfg = self.cfg
        with self.repo._import_lock:
            with self.repo._curated_write_guard():
                # 提前检查冲突：同一 Eagle 文件夹不应同时关联多位画师（避免同步时互相写入）。
                if fid:
                    _available, _warning, _doc, artists = self.repo.snapshot()
                    for item in artists:
                        if to_str(item.get("id")) != aid and to_str(item.get("eagle_folder_id")) == fid:
                            raise ApiError(
                                409, "folder_in_use",
                                "该 Eagle 文件夹已关联「%s」，请先解除后再关联。" % (to_str(item.get("name")) or item.get("id") or "另一位画师"),
                            )
                    state, _state_warning = load_eagle_state(cfg)
                    for entry in (state or {}).get("folders") or []:
                        if not isinstance(entry, dict):
                            continue
                        if to_str(entry.get("id")) == fid and to_str(entry.get("artist_id")) not in ("", aid):
                            raise ApiError(409, "folder_in_use", "该 Eagle 文件夹已关联另一位画师，请先解除旧关联。")
                try:
                    result = eagle_links_api.set_artist_folder(
                        aid,
                        fid or None,
                        data_dir=cfg.data_dir,
                        state_file=cfg.eagle_state_file,
                        curated_file=cfg.artists_file,
                        imported_file=self.repo.imported_file,
                    )
                except eagle_links_api.EagleLinkError as exc:
                    raise ApiError(500, "eagle_link_failed", "Eagle 关联失败：%s" % str(exc)[:200])
                except ValueError as exc:
                    message = str(exc)
                    if "画师不存在" in message:
                        raise ApiError(404, "not_found", message)
                    if "Eagle 文件夹不存在" in message:
                        if any(token in message for token in ("无法", "连接", "不可用", "超时")):
                            raise ApiError(503, "eagle_unavailable", "暂时无法读取 Eagle 文件夹列表：%s" % message)
                        raise ApiError(404, "folder_not_found", message)
                    raise ApiError(400, "invalid_folder", message)
                # 用最新规范画师返回，前端可直接刷新抽屉/档案卡。
                _a, _w, _d, fresh_artists = self.repo.snapshot()
                artist = next((a for a in fresh_artists if to_str(a.get("id")) == aid), None)
                if artist is None and isinstance(result.get("artist"), dict):
                    artist = normalize_artist(result["artist"], 0, self.repo._folders_for_snapshot())
                binding = result.get("binding") if isinstance(result.get("binding"), dict) else {}
                folder = result.get("folder") if isinstance(result.get("folder"), dict) else None
                if fid:
                    folder_name = to_str((folder or {}).get("path") or (folder or {}).get("name") or binding.get("folder_id") or fid)
                    message = "已关联 Eagle 文件夹「%s」；同步时将复用该已有文件夹。" % folder_name
                else:
                    message = "已解除 Eagle 文件夹关联；Eagle 内已有内容保持不变。"
                return {
                    "ok": True,
                    "message": message,
                    "artist": artist,
                    "binding": binding,
                    "folder": folder,
                    "folders": result.get("folders") if isinstance(result.get("folders"), list) else None,
                }

    def settings_payload(self):
        public = self.settings.get_public()
        public["scheduler"] = self.scheduler_info()
        public["sync"] = self.sync_brief()
        public["eagle"] = {"script_available": self.eagle.script_available(), "state_available": self.cfg.eagle_state_file.exists()}
        return public

    # -- 删除画师 / 移出爬虫 / 自定义链接 ---------------------------------
    def _remove_crawler_runtime_files(self, artist_id):
        """删除该画师的完整作品 JSON 与 data/images/crawler/<id>/ 目录。"""
        removed = {"works": 0, "crawler_images": 0}
        safe = _safe_id_component(artist_id)
        if not safe:
            return removed
        works_path = _crawler_works_path(self.cfg, artist_id)
        if works_path is not None and works_path.is_file():
            try:
                doc = load_crawler_works_doc(self.cfg, artist_id)
                count = len(doc.get("works") or []) if isinstance(doc, dict) else 0
                works_path.unlink()
                removed["works"] = count
            except OSError:
                traceback.print_exc()
        crawler_root = (self.cfg.media_dir / "crawler").resolve()
        target = (crawler_root / safe).resolve()
        try:
            target.relative_to(crawler_root)
        except ValueError:
            return removed
        if target.is_dir():
            for item in target.rglob("*"):
                if item.is_file():
                    removed["crawler_images"] += 1
            try:
                shutil.rmtree(target)
            except OSError:
                traceback.print_exc()
        return removed

    def _remove_preview_media(self, raw_artist, normalized, other_refs):
        """删除仅属于该画师的预览图文件（被其他画师引用的文件保留）。"""
        count = 0
        refs = set()
        refs.update(_artist_media_refs(raw_artist))
        refs.update(_artist_media_refs(normalized))
        for ref in refs:
            if ref in other_refs:
                continue
            target = _media_file_for_ref(self.cfg, ref)
            if target is None:
                continue
            try:
                target.unlink()
                count += 1
            except OSError:
                traceback.print_exc()
        return count

    def _other_artist_media_refs(self, exclude_id):
        refs = set()
        try:
            _available, _warning, _doc, artists = self.repo.snapshot()
        except Exception:
            return refs
        for artist in artists:
            if to_str(artist.get("id")) == to_str(exclude_id):
                continue
            refs.update(_artist_media_refs(artist))
        return refs

    def delete_artist(self, artist_id):
        """快捷删除：档案 + raw/镜像 + 预览图 + 爬虫作品/图片 + Eagle 条目。"""
        artist_id = to_str(artist_id).strip()
        if not artist_id:
            raise ApiError(400, "invalid_artist_id", "缺少画师 ID。")
        if self.crawler.is_running_for(artist_id):
            raise ApiError(409, "crawler_busy", "该画师正在抓取，无法删除；请等待抓取结束后再试。")
        other_refs = self._other_artist_media_refs(artist_id)
        removed = self.repo.remove_artist(artist_id)
        raw_artist = removed.get("raw_artist") if isinstance(removed.get("raw_artist"), dict) else {}
        artist = removed.get("artist") if isinstance(removed.get("artist"), dict) else {}
        name = to_str(artist.get("name") or raw_artist.get("name")) or artist_id
        eagle_count, eagle_errors, folder_ids = _eagle_trash_artist(self.cfg, raw_artist, artist_id, artist)
        if folder_ids:
            _eagle_update_state_after_removal(self.cfg, artist_id, remove_folder=True)
        crawler_files = self._remove_crawler_runtime_files(artist_id)
        preview_images = self._remove_preview_media(raw_artist, artist, other_refs)
        self.crawler.forget_artist(artist_id)
        warnings = []
        if eagle_errors:
            warnings.append("Eagle 同步清理未完全成功：%s" % eagle_errors[0])
        images_deleted = crawler_files["crawler_images"] + preview_images
        self._log_operation("delete_artist", {"artist_id": artist_id, "name": name, "eagle_items": eagle_count, "images": images_deleted})
        return {
            "ok": True,
            "message": "已删除「%s」%s" % (name, "（Eagle 清理有提示，详见 warnings）" if warnings else ""),
            "deleted": {
                "artist_id": artist_id,
                "name": name,
                "eagle_items": eagle_count,
                "works": crawler_files["works"],
                "images": images_deleted,
                "raw_records": removed.get("removed_raw", 0),
            },
            "warnings": warnings,
        }

    def remove_from_crawler(self, artist_id):
        """移出爬虫列表：清目标、作品 JSON/图片、Eagle 条目，保留画师档案。"""
        artist_id = to_str(artist_id).strip()
        if not artist_id:
            raise ApiError(400, "invalid_artist_id", "缺少画师 ID。")
        if self.crawler.is_running_for(artist_id):
            raise ApiError(409, "crawler_busy", "该画师正在抓取，无法移出爬虫列表。")
        view = self.repo.get_view(artist_id)
        artist = view.get("artist") if isinstance(view, dict) else {}
        artist = artist if isinstance(artist, dict) else {}
        # 先清目标，保证 Eagle 同步不会再重新加入该画师完整作品。
        artist, _backup = self.repo.set_crawler_targets(artist_id, {})
        raw_artist = {}
        try:
            _available, _warning, doc, _artists = self.repo.snapshot()
            for item in (doc or {}).get("artists") or []:
                if isinstance(item, dict) and to_str(item.get("id")) == artist_id:
                    raw_artist = item
                    break
        except Exception:
            raw_artist = {}
        eagle_count, eagle_errors, folder_ids = _eagle_trash_artist(self.cfg, raw_artist, artist_id, artist)
        if folder_ids:
            _eagle_update_state_after_removal(self.cfg, artist_id, remove_folder=False)
        crawler_files = self._remove_crawler_runtime_files(artist_id)
        self.crawler.forget_artist(artist_id)
        warnings = []
        if eagle_errors:
            warnings.append("Eagle 同步清理未完全成功：%s" % eagle_errors[0])
        self._log_operation("remove_from_crawler", {"artist_id": artist_id, "eagle_items": eagle_count, "works": crawler_files["works"]})
        return {
            "ok": True,
            "message": "已把「%s」移出爬虫列表%s" % (to_str(artist.get("name")) or artist_id, "（Eagle 清理有提示，详见 warnings）" if warnings else ""),
            "artist": artist,
            "removed": {
                "eagle_items": eagle_count,
                "works": crawler_files["works"],
                "images": crawler_files["crawler_images"],
            },
            "warnings": warnings,
        }

    def _log_operation(self, action, detail):
        try:
            log_path = self.cfg.logs_dir / "operations.log"
            self.cfg.logs_dir.mkdir(parents=True, exist_ok=True)
            entry = {"time": fmt_dt(now_local()), "action": action, "pid": os.getpid()}
            if isinstance(detail, dict):
                entry.update(detail)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def open_external_url(self, url):
        value = to_str(url).strip()
        if not value or len(value) > 2000:
            raise ApiError(400, "invalid_url", "链接不能为空且不能超过 2000 字符。")
        try:
            parsed = urllib.parse.urlsplit(value)
        except ValueError:
            raise ApiError(400, "invalid_url", "链接格式不正确。")
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ApiError(400, "invalid_url", "仅支持 http:// 或 https:// 链接。")
        try:
            opened = webbrowser.open(value, new=2)
        except Exception as exc:
            raise ApiError(500, "open_url_failed", "无法打开系统浏览器：%s" % exc)
        if opened is False:
            raise ApiError(500, "open_url_failed", "无法打开系统浏览器。")
        return value


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------
class ArtistArchiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_class, ctx):
        self.ctx = ctx
        self._shutdown_requested = False
        super().__init__(server_address, handler_class)

    def request_shutdown(self):
        """由 /api/app/shutdown 触发：非阻塞关闭 serve_forever 循环。"""
        if self._shutdown_requested:
            return
        self._shutdown_requested = True
        threading.Thread(target=self.shutdown, name="artist-archive-shutdown", daemon=True).start()

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout)):
            return
        super().handle_error(request, client_address)


class ArtistArchiveHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ArtistArchive/" + APP_VERSION
    sys_version = ""
    timeout = 60

    # -- 基础输出 -----------------------------------------------------------
    def log_message(self, fmt, *args):
        try:
            sys.stdout.write("[%s] %s %s\n" % (now_local().strftime("%H:%M:%S"), self.address_string(), fmt % args))
            sys.stdout.flush()
        except Exception:
            pass

    def _common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")

    def _send_bytes(self, status, body, content_type, cache_control="no-store", extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self._common_headers()
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD" and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", "no-store", extra_headers)

    def _send_text(self, status, text, content_type="text/plain; charset=utf-8", extra_headers=None):
        self._send_bytes(status, text.encode("utf-8"), content_type, "no-store", extra_headers)

    def _send_api_error(self, exc):
        extra_headers = dict(exc.headers or {})
        if exc.status == 413:
            extra_headers["Connection"] = "close"
            self.close_connection = True
        self._send_json(exc.status, exc.payload(), extra_headers=extra_headers)

    def _send_redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        self.end_headers()

    # -- 静态文件 / 媒体 ----------------------------------------------------
    def _serve_file(self, target, cache_control, extra_headers=None, support_range=False):
        try:
            stat = target.stat()
        except OSError:
            self._send_text(404, "文件不存在。")
            return
        etag = '"%x-%x"' % (stat.st_mtime_ns, stat.st_size)
        inm = self.headers.get("If-None-Match", "")
        if inm and (inm.strip() == etag or etag in inm):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control)
            if support_range:
                self.send_header("Accept-Ranges", "bytes")
            self._common_headers()
            self.end_headers()
            return
        # 仅媒体文件启用 Range（图片/视频/WebM 拖动）；静态资源仍按原整文件逻辑发送。
        parsed_range = None
        range_header = (self.headers.get("Range") or "").strip() if support_range else ""
        if range_header:
            if_range = (self.headers.get("If-Range") or "").strip()
            if if_range and if_range != etag:
                # If-Range 与当前 ETag 不匹配：资源已变化，按普通 200 返回完整内容。
                range_header = ""
            else:
                parsed_range = _parse_byte_range(range_header, stat.st_size)
                if parsed_range == "unsatisfiable":
                    self._send_text(
                        416,
                        "请求的字节范围无效或超出文件大小。",
                        extra_headers={
                            "Content-Range": "bytes */%d" % stat.st_size,
                            "Accept-Ranges": "bytes",
                        },
                    )
                    return
        status = 206 if isinstance(parsed_range, tuple) else 200
        if isinstance(parsed_range, tuple):
            start, end = parsed_range
            length = end - start + 1
        else:
            start = 0
            length = stat.st_size
        suffix = target.suffix.lower()
        content_type = MIME_TYPES.get(suffix, "application/octet-stream")
        headers = {"ETag": etag}
        if suffix in (".html", ".htm"):
            headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        if extra_headers:
            headers.update(extra_headers)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", cache_control)
        if support_range:
            self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, start + length - 1, stat.st_size))
        self._common_headers()
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(target, "rb") as handle:
                if start:
                    handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout):
            return
        except OSError:
            return

    def _serve_static(self, raw_rel):
        target = _safe_rel_parts(raw_rel, self.cfg.static_dir)
        if target is None:
            self._send_text(404, "页面资源不存在。")
            return
        cache = "no-cache" if target.suffix.lower() in (".html", ".htm", ".js", ".css") else "public, max-age=300"
        self._serve_file(target, cache)

    def _serve_media(self, raw_rel):
        target = _safe_rel_parts(raw_rel, self.cfg.media_dir, allowed_extensions=MEDIA_EXTENSIONS)
        if target is None:
            # 兼容 images/... 作为 URL 前缀：/media/images/xhs/... 也映射到 data/images/xhs/...
            cleaned = raw_rel
            if cleaned.startswith("images/"):
                cleaned = cleaned[len("images/"):]
            if cleaned != raw_rel:
                target = _safe_rel_parts(cleaned, self.cfg.media_dir, allowed_extensions=MEDIA_EXTENSIONS)
            if target is None:
                self._send_text(404, "图片不存在或已被移除。", extra_headers={"Cache-Control": "no-store"})
                return
        self._serve_file(target, "public, max-age=3600", support_range=True)

    # -- 请求体解析 ---------------------------------------------------------
    def _read_json_body(self):
        # The raw request body is consumed once in _handle() so that handlers which do not
        # parse a body (POST /api/sync, POST /api/eagle/sync, ...) still leave the keep-alive
        # stream clean for the next request on the same connection.
        raw = getattr(self, "_raw_body", b"")
        content_type = (self.headers.get("Content-Type") or "").strip().lower()
        if raw.strip() and content_type and "json" not in content_type:
            raise ApiError(415, "unsupported_media_type", "请求体必须为 JSON（Content-Type: application/json）。")
        if not raw.strip():
            raise ApiError(400, "empty_body", "请求体为空，应为 JSON 对象。")
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "invalid_json", "请求体不是有效的 JSON。")
        if not isinstance(data, dict):
            raise ApiError(400, "invalid_json", "JSON 请求体应为对象（{...}）。")
        return data

    # -- 查询参数 -----------------------------------------------------------
    def _q(self, name, default=None):
        values = self._query.get(name)
        if not values:
            return default
        return values[-1]

    def _q_int(self, name, default=None, minimum=0, maximum=None):
        raw = self._q(name)
        if raw is None or str(raw).strip() == "":
            return default
        try:
            value = int(str(raw).strip())
        except ValueError:
            raise ApiError(400, "invalid_query", "查询参数 %s 必须是整数（当前：%s）。" % (name, raw))
        if value < minimum:
            raise ApiError(400, "invalid_query", "查询参数 %s 不能小于 %d。" % (name, minimum))
        if maximum is not None and value > maximum:
            value = maximum
        return value

    def _public_base_url(self):
        """由请求 Host（优先）或实际监听端口推导本服务的绝对 http URL。"""
        host = (self.headers.get("Host") or "").strip()
        if host:
            return "http://" + host
        return "http://127.0.0.1:%d" % self.server.server_address[1]

    # -- 入口 ---------------------------------------------------------------
    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_OPTIONS(self):
        self._handle("OPTIONS")

    def _handle(self, method):
        self.cfg = self.server.ctx.cfg
        self._raw_body = b""
        self._body_error = None
        # Always drain the declared request body up-front (bounded), even for endpoints that
        # ignore it. Otherwise leftover bytes ("{}GET /api/...") corrupt the next keep-alive
        # request and browsers see intermittent HTTP 501 errors.
        raw_length = self.headers.get("Content-Length")
        if raw_length is not None:
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                self._body_error = ApiError(400, "invalid_content_length", "Content-Length 请求头无效。")
            else:
                if length < 0:
                    self._body_error = ApiError(400, "invalid_content_length", "Content-Length 请求头无效。")
                elif length > MAX_BODY_BYTES:
                    # 仅 /api/following/collect 与 /api/chrome-bridge/result 允许大请求体；其它接口保持 64KB 上限。
                    request_path = urllib.parse.urlsplit(self.path).path
                    if request_path == "/api/following/collect":
                        body_limit = FOLLOWING_COLLECT_MAX_BODY_BYTES
                    elif request_path == "/api/chrome-bridge/result":
                        body_limit = CHROME_BRIDGE_RESULT_MAX_BODY_BYTES
                    else:
                        body_limit = MAX_BODY_BYTES
                    if length > body_limit:
                        self._body_error = ApiError(413, "payload_too_large", "请求体过大（上限 %d KB）。" % (body_limit // 1024))
                        self.close_connection = True
                    else:
                        self._raw_body = self.rfile.read(length)
                elif length:
                    self._raw_body = self.rfile.read(length)
        try:
            if self._body_error is not None:
                raise self._body_error
            self._dispatch(method)
        except ApiError as exc:
            try:
                self._send_api_error(exc)
            except Exception:
                pass
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout):
            return
        except Exception as exc:
            traceback.print_exc()
            try:
                self._send_json(500, {"ok": False, "error": "internal_error", "message": "服务器内部错误：%s" % exc})
            except Exception:
                pass

    def _dispatch(self, method):
        parts = urllib.parse.urlsplit(self.path)
        raw_path = parts.path or "/"
        self._query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)

        if method == "OPTIONS":
            self.send_response(204)
            self.send_header("Allow", "GET, HEAD, POST, PATCH, DELETE, OPTIONS")
            raw_path = urllib.parse.urlsplit(self.path).path or ""
            if raw_path.startswith("/api/chrome-bridge/"):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if raw_path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if raw_path == "/favicon.ico":
            self._send_redirect("/static/favicon.svg")
            return
        if raw_path.startswith("/static/"):
            self._serve_static(raw_path[len("/static/"):])
            return
        if raw_path.startswith("/media/"):
            self._serve_media(raw_path[len("/media/"):])
            return

        segments = []
        for raw_segment in raw_path.split("/"):
            if raw_segment == "":
                continue
            try:
                segments.append(urllib.parse.unquote(raw_segment, encoding="utf-8", errors="strict"))
            except UnicodeDecodeError:
                raise ApiError(400, "bad_path", "请求路径编码无效。")
        if not segments or segments[0] != "api":
            self._send_text(404, "页面不存在。可访问 http://127.0.0.1:%s/ 打开画师档案库。" % self.server.server_address[1])
            return
        self._dispatch_api(segments[1:], method)

    # -- API 路由 -----------------------------------------------------------
    def _dispatch_api(self, api, method):
        ctx = self.server.ctx
        is_get = method in ("GET", "HEAD")
        allow = lambda value: {"Allow": value}  # noqa: E731

        # 桌面端托盘「退出画师收集器」：要求本机桌面客户端专用请求头，避免网页表单误触发。
        if api == ["app", "shutdown"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            if (self.headers.get("X-Artist-Collector") or "").strip().lower() != "shutdown":
                raise ApiError(403, "forbidden", "缺少桌面客户端退出确认头。")
            try:
                self._read_json_body()
            except ApiError:
                pass
            self._send_json(200, {"ok": True, "pid": os.getpid(), "message": "服务正在退出。"})
            try:
                self.server.request_shutdown()
            except Exception:
                traceback.print_exc()
            return

        # Chrome 登录态采集桥（task-57）：扩展后台通过本地 HTTP 拉任务/回传结果。
        # 只暴露在线状态与任务队列，绝不返回 Cookie 明文。
        if api and api[0] == "chrome-bridge":
            if chrome_bridge_api is None:
                raise ApiError(503, "chrome_bridge_unavailable", "Chrome 登录态采集桥模块不可用（app/chrome_bridge.py 加载失败）。")
            cors = {"Access-Control-Allow-Origin": "*"}
            sub = api[1:]
            if sub == ["status"]:
                if not is_get:
                    raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
                self._send_json(200, chrome_bridge_api.status(), extra_headers=cors)
                return
            if sub == ["heartbeat"]:
                if method != "POST":
                    raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST, OPTIONS"))
                body = self._read_json_body()
                try:
                    payload = chrome_bridge_api.heartbeat(body)
                except chrome_bridge_api.ChromeBridgeError as exc:
                    raise ApiError(400, "invalid_bridge_heartbeat", str(exc))
                except OSError as exc:
                    raise ApiError(500, "bridge_state_save_failed", "保存 Chrome 登录态采集桥状态失败：%s" % str(exc)[:160])
                self._send_json(200, payload, extra_headers=cors)
                return
            if sub == ["poll"]:
                if not is_get:
                    raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
                worker_id = self._q("worker_id", "chrome-extension")
                self._send_json(200, chrome_bridge_api.poll(worker_id or "chrome-extension"), extra_headers=cors)
                return
            if sub == ["result"]:
                if method != "POST":
                    raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST, OPTIONS"))
                body = self._read_json_body()
                try:
                    payload = chrome_bridge_api.result(body)
                except chrome_bridge_api.ChromeBridgeError as exc:
                    raise ApiError(400, "invalid_bridge_result", str(exc))
                self._send_json(200, payload, extra_headers=cors)
                return
            raise ApiError(404, "not_found", "接口不存在。")

        # 关注列表（收件箱/手动预览更新）业务集中在 app/following.py，这里仅做分派。
        if api and api[0] == "following":
            if following_api is None:
                raise ApiError(500, "following_unavailable", "关注列表模块无法加载（app/following.py 导入失败）。")
            following_api.handle_api(ctx, self, api[1:], method, error_cls=ApiError)
            return

        # 补回 Eagle 画廊缺失图：只读检查 Eagle 媒体，缺失时用本地缓存或重下 Pixiv 原图。
        if len(api) == 3 and api[0] == "artists" and api[2] == "redownload-missing":
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST, OPTIONS"))
            if media_redownload_api is None:
                raise ApiError(503, "redownload_unavailable", "缺失图补下模块不可用（app/media_redownload.py 加载失败）。")
            artist_id = str(api[1] or "").strip()
            available, _warning, _doc, artists = ctx.repo.snapshot()
            artist = next((a for a in (artists or []) if isinstance(a, dict) and str(a.get("id") or "") == artist_id), None)
            if artist is None:
                raise ApiError(404, "artist_not_found", "找不到画师：%s" % artist_id)
            try:
                payload = media_redownload_api.redownload_missing_for_artist(ctx.cfg.data_dir, artist)
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                raise ApiError(500, "redownload_failed", "重新下载缺失图失败：%s" % str(exc)[:160])
            self._send_json(200, payload)
            return

        if api == ["health"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            available, warning, doc, artists = ctx.repo.snapshot()
            now = now_local()
            settings = ctx.settings.get()
            sync_state = ctx.sync.public_state()
            payload = {
                "ok": True, "service": APP_NAME, "status": "ok", "version": APP_VERSION,
                "time": fmt_dt(now), "time_ts": int(now.timestamp()), "pid": os.getpid(),
                "data": {
                    "available": available, "warning": warning, "artists": len(artists),
                    "generated_at": doc.get("generated_at") if doc else None,
                    "curated_file": ctx.cfg.display_path(ctx.cfg.artists_file),
                    "curated_exists": ctx.cfg.artists_file.exists(),
                },
                "sync": {"running": bool(sync_state.get("running")), "enabled": bool(settings.get("enabled")), "script_available": ctx.sync.script_available()},
                "scheduler": ctx.scheduler_info(),
                "eagle": {"script_available": ctx.eagle.script_available(), "state_available": ctx.cfg.eagle_state_file.exists()},
            }
            self._send_json(200, payload)
            return

        if api == ["stats"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            self._send_json(200, ctx.repo.stats_view())
            return

        if api == ["categories"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            available, warning, doc, artists = ctx.repo.snapshot()
            payload = build_categories_payload(artists)
            if not available:
                payload["available"] = False
                payload["warning"] = warning
            self._send_json(200, payload)
            return

        if api == ["folders"]:
            if method in ("GET", "HEAD"):
                self._send_json(200, ctx.repo.folders_payload())
                return
            if method == "POST":
                body = self._read_json_body()
                result = ctx.repo.create_folder(body)
                self._send_json(201, result)
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET、POST。", headers=allow("GET, HEAD, POST"))

        if len(api) == 2 and api[0] == "folders":
            folder_id = api[1]
            if method in ("GET", "HEAD"):
                payload = ctx.repo.folders_payload()
                folder = next((f for f in payload.get("folders", []) if f.get("id") == folder_id), None)
                if folder is None:
                    raise ApiError(404, "folder_not_found", "文件夹不存在（id：%s），可能已被删除。" % folder_id[:80])
                self._send_json(200, {"ok": True, "folder": folder, "folders": payload.get("folders", []), "tree": payload.get("tree", []), "max_depth": payload.get("max_depth")})
                return
            if method == "PATCH":
                body = self._read_json_body()
                result = ctx.repo.rename_folder(folder_id, body)
                self._send_json(200, result)
                return
            if method == "DELETE":
                result = ctx.repo.delete_folder(folder_id)
                self._send_json(200, result)
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET、PATCH、DELETE。", headers=allow("GET, HEAD, PATCH, DELETE"))

        if api == ["classify", "run"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            try:
                body = self._read_json_body()
            except ApiError as exc:
                # 请求体可选：空 body 等价于 {}（使用全部默认值：unclassified / 不限制 / 非 dry-run）。
                if exc.code == "empty_body":
                    body = {}
                else:
                    raise
            mode, ids, limit, dry_run = normalize_classify_run_request(body)
            runner = require_classify_api()
            try:
                snap = runner.start(mode=mode, ids=ids, limit=limit, dry_run=dry_run)
            except Exception as exc:
                raise_classify_error(exc, "启动")
            if not isinstance(snap, dict):
                raise ApiError(500, "classify_failed", "DSH 自动分类返回了无法识别的状态（预期为对象）。")
            if snap.get("conflict"):
                extra = {key: value for key, value in snap.items() if key not in ("ok", "error", "message")}
                msg = snap.get("message") if isinstance(snap.get("message"), str) and snap.get("message") else "已有 DSH 自动分类任务正在运行，请等待完成或先取消。"
                raise ApiError(409, "classify_conflict", msg, extra=extra)
            self._send_json(200, classify_snapshot_payload(snap))
            return

        if api == ["classify", "status"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            runner = require_classify_api()
            try:
                snap = runner.status()
            except Exception as exc:
                raise_classify_error(exc, "状态查询")
            self._send_json(200, classify_snapshot_payload(snap))
            return

        if api == ["classify", "cancel"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            runner = require_classify_api()
            try:
                snap = runner.cancel()
            except Exception as exc:
                raise_classify_error(exc, "取消")
            self._send_json(200, classify_snapshot_payload(snap))
            return

        if api == ["artists"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET（列表）；修改单个档案请用 PATCH /api/artists/<id>。", headers=allow("GET, HEAD"))
            limit = self._q_int("limit", None, minimum=0, maximum=500)
            offset = self._q_int("offset", 0, minimum=0)
            payload = ctx.repo.list_view(
                q=self._q("q", "") or "",
                category=self._q("category", "") or "",
                platform=self._q("platform", "") or "",
                tag=self._q("tag", "") or "",
                sort=self._q("sort", "") or "",
                group=self._q("group", "") or "",
                limit=limit,
                offset=offset,
                main=self._q("main", "") or "",
            )
            self._send_json(200, payload)
            return

        if len(api) == 2 and api[0] == "artists":
            artist_id = api[1]
            if is_get:
                self._send_json(200, ctx.repo.get_view(
                    artist_id, include_eagle_works=True, base_url=self._public_base_url(),
                ))
                return
            if method == "PATCH":
                body = self._read_json_body()
                artist, backup = ctx.repo.patch_artist(artist_id, body)
                self._send_json(200, {
                    "ok": True, "message": "已保存到档案",
                    "artist": artist, "saved_at": fmt_dt(now_local()), "backup": backup,
                    "generated_at": None,
                })
                return
            if method == "DELETE":
                self._send_json(200, ctx.delete_artist(artist_id))
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET、PATCH 与 DELETE。", headers=allow("GET, HEAD, PATCH, DELETE"))

        if api == ["import"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            body = self._read_json_body()
            url = body.get("url") if isinstance(body, dict) else ""
            if not isinstance(url, str):
                raise ApiError(400, "invalid_url", "请求体应包含字符串 url 字段，例如 {\"url\":\"https://www.pixiv.net/users/123\"}。")
            payload = ctx.repo.import_from_url(url)
            artist = payload.get("artist") or {}
            payload["message"] = "已添加「%s」到档案库，共 %d 张预览图。" % (artist.get("name") or "画师", len(artist.get("representative_works") or []))
            # 导入成功后自动触发一次 Eagle 同步（若已有同步在跑，则等待下一轮/手动同步）。
            try:
                ctx.eagle.start(trigger="import")
                payload["eagle"] = {
                    "started": True, "synced": False,
                    "message": "已自动启动 Eagle 同步，稍后会自动归档到对应文件夹。",
                }
            except ApiError as exc:
                payload["eagle"] = {
                    "started": False, "synced": False,
                    "message": "Eagle 同步未启动（%s）；可在 Eagle 档案页手动同步。" % exc.message,
                }
            self._send_json(201, payload)
            return

        if api == ["feed"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            limit = self._q_int("limit", None, minimum=0, maximum=500)
            only_unread = (self._q("only_unread", "") or "").strip().lower() in ("1", "true", "yes")
            self._send_json(200, ctx.repo.feed_view(limit=limit, only_unread=only_unread))
            return

        if len(api) == 3 and api[0] == "eagle" and api[1] == "media":
            # 直读 Eagle 素材库 images/<item_id>.info 下的原图/缩略图；不经过爬虫镜像目录。
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET 与 HEAD。", headers=allow("GET, HEAD"))
            if eagle_media_api is None:
                raise ApiError(503, "eagle_media_unavailable", "Eagle 媒体直读模块不可用（app/eagle_media.py 未加载）。")
            item_id = api[2]
            kind = self._q("kind", "thumb") or "thumb"
            try:
                media_file = eagle_media_api.resolve_media_file(item_id, kind, data_dir=ctx.cfg.data_dir)
            except eagle_media_api.EagleMediaError as exc:
                # 用户在 Eagle 中清理重复项/回收站后，原条目 .info 可能已不存在；
                # 此时回退到本地爬虫缓存图，避免软件画廊出现破图（不往 Eagle 重新写重复项）。
                local_file = None
                try:
                    local_file = eagle_media_api.local_fallback_media(item_id, kind, data_dir=ctx.cfg.data_dir)
                except Exception:  # noqa: BLE001 - 兜底查找失败仍返回原始 Eagle 错误
                    local_file = None
                if local_file is not None:
                    self._serve_file(local_file, "private, max-age=300", support_range=True)
                    return
                raise ApiError(exc.status, exc.code, exc.message)
            self._serve_file(media_file.path, "private, max-age=300", support_range=True)
            return

        if len(api) == 4 and api[0] == "eagle" and api[1] == "folders" and api[3] == "works":
            # Eagle 文件夹内条目 -> 统一 works 列表；image/thumb 均为可被 Qt ImageStore 直接加载的绝对 URL。
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET 与 HEAD。", headers=allow("GET, HEAD"))
            if eagle_media_api is None:
                raise ApiError(503, "eagle_media_unavailable", "Eagle 媒体直读模块不可用（app/eagle_media.py 未加载）。")
            folder_id = api[2]
            try:
                works = eagle_media_api.folder_works(
                    folder_id,
                    data_dir=ctx.cfg.data_dir,
                    base_url=self._public_base_url(),
                    timeout=8.0,
                )
            except eagle_media_api.EagleMediaError as exc:
                raise ApiError(exc.status, exc.code, exc.message)
            self._send_json(200, {
                "ok": True,
                "source": "eagle",
                "folder_id": folder_id,
                "total": len(works),
                "works": works,
            })
            return

        if api == ["eagle", "status"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            self._send_json(200, ctx.eagle_status_payload())
            return

        if api == ["eagle", "folders"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            self._send_json(200, ctx.eagle_folders_payload())
            return

        if api == ["eagle", "repair-images"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            if media_repair_api is None or not callable(getattr(media_repair_api, "repair_images", None)):
                raise ApiError(
                    503, "media_repair_unavailable",
                    "图片修复模块不可用（app/media_repair.py 导入失败），暂时无法修复图片。",
                )
            try:
                body = self._read_json_body()
            except ApiError as exc:
                # 请求体可选：空 body 等价于 {}（默认 dry_run=False 的真实修复 + 全部画师）。
                if exc.code == "empty_body":
                    body = {}
                else:
                    raise
            dry_run, artist_id = normalize_eagle_repair_request(body, self._q("dry_run"), self._q("artist_id"))
            try:
                # 使用本服务实际生效的 data_dir / media_dir（--data-dir / --media-dir 覆盖生效），
                # 不持有 repo 锁；修复与备份都在请求线程内完成，不阻塞其它 HTTP 请求。
                with _MEDIA_REPAIR_LOCK:
                    result = media_repair_api.repair_images(
                        data_dir=str(ctx.cfg.data_dir),
                        media_dir=str(ctx.cfg.media_dir),
                        artist_id=artist_id,
                        dry_run=dry_run,
                    )
            except Exception as exc:  # noqa: BLE001 - 统一转成不含原始 URL/令牌的中文 500
                try:
                    # 只记录异常类型，避免把可能带签名 token 的 original_url 写进日志。
                    sys.stderr.write("[repair-images] 图片修复异常：%s\n" % type(exc).__name__)
                    sys.stderr.flush()
                except Exception:
                    pass
                raise ApiError(500, "media_repair_failed", "图片修复执行失败，请稍后重试或查看服务日志。")
            if not isinstance(result, dict):
                raise ApiError(500, "media_repair_failed", "图片修复返回了无法识别的结果（预期为对象）。")
            payload = dict(result)
            payload["ok"] = bool(payload.get("ok", False))
            # 正常业务结果（包括 ok=false 的逐项失败）统一 HTTP 200；仅参数/方法/异常走 4xx/5xx。
            self._send_json(200, payload)
            return

        if len(api) == 3 and api[0] == "artists" and api[2] == "eagle-folder":
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            body = self._read_json_body()
            if not isinstance(body, dict):
                raise ApiError(400, "invalid_body", "请求体应为 JSON 对象，例如 {\"folder_id\":\"...\"}。")
            raw_folder = body.get("folder_id")
            if raw_folder is not None and not isinstance(raw_folder, str):
                raise ApiError(400, "invalid_folder_id", "folder_id 必须是字符串或 null。")
            self._send_json(200, ctx.set_eagle_folder(api[1], to_str(raw_folder).strip()))
            return

        if api == ["eagle", "sync"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            state = ctx.eagle.start(trigger="manual")
            self._send_json(202, {
                "ok": True, "started": True, "message": "Eagle 同步已启动，正在轮询状态…",
                "sync": state, "script_available": state.get("script_available"),
            })
            return

        if api == ["settings"]:
            if is_get:
                self._send_json(200, ctx.settings_payload())
                return
            if method == "POST":
                body = self._read_json_body()
                patch = validate_settings_patch(body)
                ctx.settings.update(patch)
                payload = ctx.settings_payload()
                payload["message"] = "设置已保存"
                self._send_json(200, payload)
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET 与 POST。", headers=allow("GET, HEAD, POST"))

        # 软件内登录获取 Cookie（Pixiv / Twitter / 微博）：后台 Playwright 登录窗口。
        # 必须放在既有 /api/crawler-auth 精确匹配之前，避免 /login 被当成未知子路径。
        if api and api[0] == "crawler-auth" and len(api) >= 2 and api[1] == "login":
            login_mgr = getattr(ctx, "crawler_login", None)
            if crawler_login_api is None or login_mgr is None:
                raise ApiError(
                    503,
                    "crawler_login_unavailable",
                    "软件内登录窗口模块不可用（app/crawler_login.py 加载失败），请检查安装文件。",
                )
            if api == ["crawler-auth", "login"]:
                if is_get:
                    self._send_json(200, login_mgr.get_state())
                    return
                if method == "POST":
                    try:
                        body = self._read_json_body()
                    except ApiError as exc:
                        # 登录接口契约：非法请求体（含非对象 JSON）统一 400 invalid_platform，
                        # 便于前端按同一错误码提示；其它读写错误保持不变。
                        if exc.code == "invalid_json":
                            raise ApiError(
                                400,
                                "invalid_platform",
                                "请求体必须是 JSON 对象，并提供 platform 字段；可用平台：pixiv、twitter、weibo。",
                            ) from None
                        raise
                    try:
                        login_state = login_mgr.start(body)
                    except crawler_login_api.LoginBusyError as exc:
                        raise ApiError(
                            409,
                            exc.code,
                            exc.message,
                            extra={"login": login_mgr.get_state()},
                        )
                    except crawler_login_api.CrawlerLoginError as exc:
                        raise ApiError(int(exc.status), exc.code, exc.message)
                    self._send_json(
                        200,
                        {
                            "ok": bool(login_state.get("ok", True)),
                            "message": login_state.get("message", ""),
                            "login": login_state,
                        },
                    )
                    return
                raise ApiError(
                    405,
                    "method_not_allowed",
                    "该接口仅支持 GET 与 POST。",
                    headers=allow("GET, HEAD, POST"),
                )
            if api == ["crawler-auth", "login", "cancel"]:
                if method != "POST":
                    raise ApiError(
                        405,
                        "method_not_allowed",
                        "取消登录接口仅支持 POST。",
                        headers=allow("POST"),
                    )
                login_state = login_mgr.cancel()
                active_cancel = bool(
                    login_state.get("running") and login_state.get("status") == "cancelling"
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "message": (
                            "已请求取消登录，窗口即将关闭。"
                            if active_cancel
                            else "当前没有正在运行的登录会话。"
                        ),
                        "login": login_state,
                    },
                )
                return
            raise ApiError(404, "not_found", "接口不存在。")

        if api == ["crawler-auth"]:
            if crawler_auth_api is None:
                raise ApiError(503, "crawler_auth_unavailable", "登录 Cookie 模块不可用（app/crawler_auth.py 加载失败），请检查安装文件。")
            if is_get:
                platforms = crawler_auth_api.handle_get()
                latest = ""
                for entry in (platforms or {}).values():
                    if isinstance(entry, dict) and entry.get("configured"):
                        stamp = to_str(entry.get("updated_at")).strip()
                        if stamp > latest:
                            latest = stamp
                self._send_json(200, {"ok": True, "platforms": platforms, "updated_at": latest})
                return
            if method == "POST":
                body = self._read_json_body()
                try:
                    platforms = crawler_auth_api.handle_post(body if isinstance(body, dict) else {})
                except ValueError as exc:
                    raise ApiError(400, "invalid_cookie", str(exc))
                except OSError as exc:
                    raise ApiError(500, "cookie_save_failed", "保存登录 Cookie 失败：%s" % str(exc)[:160])
                latest = ""
                for entry in (platforms or {}).values():
                    if isinstance(entry, dict) and entry.get("configured"):
                        stamp = to_str(entry.get("updated_at")).strip()
                        if stamp > latest:
                            latest = stamp
                cleared = bool(body.get("clear") is True or (body.get("platform") in ("pixiv", "twitter", "weibo") and not to_str(body.get("cookie")).strip()))
                message = "已清除该平台的登录 Cookie。" if cleared else "登录 Cookie 已保存（仅存于本机 data/crawler_auth.json）。"
                self._send_json(200, {"ok": True, "message": message, "platforms": platforms, "updated_at": latest})
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET 与 POST。", headers=allow("GET, HEAD, POST"))

        if api == ["sync", "status"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            self._send_json(200, ctx.sync_status_payload())
            return

        if api == ["sync"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            state = ctx.sync.start(trigger="manual")
            self._send_json(202, {
                "ok": True, "started": True, "message": "同步任务已启动，正在后台运行…",
                "sync": state, "script_available": state.get("script_available"),
            })
            return

        if api == ["open-url"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            body = self._read_json_body()
            opened = ctx.open_external_url(body.get("url"))
            self._send_json(200, {"ok": True, "url": opened, "message": "已用系统默认浏览器打开链接。"})
            return

        if api == ["crawler"]:
            if is_get:
                self._send_json(200, ctx.crawler.index_payload())
                return
            if method == "POST":
                body = self._read_json_body()
                artist_id = to_str(body.get("artist_id")).strip()
                if not artist_id:
                    raise ApiError(400, "invalid_artist_id", "请求体应包含 artist_id 字段。")
                try:
                    targets = _normalize_crawler_targets(body.get("targets"), strict=True)
                except ValueError as exc:
                    raise ApiError(400, "invalid_targets", str(exc))
                if not _targets_active(targets):
                    raise ApiError(400, "empty_targets", "请至少填写一个爬虫目标（Pixiv / Twitter / Gelbooru / ArtStation / Bilibili / 米画师 / 微博 / 小红书）。")
                raw_platform = body.get("platform")
                platform = to_str(raw_platform).strip() if raw_platform is not None else ""
                if platform and platform not in CRAWLER_PLATFORMS:
                    raise ApiError(400, "invalid_platform", "不支持的平台：%s" % platform[:30])
                platform = platform or None
                if platform and not (targets.get(platform) or []):
                    raise ApiError(
                        400, "empty_targets",
                        "请先填写 %s 的爬取目标。" % CRAWLER_LABELS.get(platform, platform),
                    )
                raw_sync = body.get("sync_eagle", True)
                if not isinstance(raw_sync, bool):
                    raise ApiError(400, "invalid_sync_eagle", "sync_eagle 必须是布尔值。")
                raw_incremental = body.get("incremental", True)
                if not isinstance(raw_incremental, bool):
                    raise ApiError(400, "invalid_incremental", "incremental 必须是布尔值。")
                if ctx.crawler.running():
                    raise ApiError(409, "crawler_busy", "爬虫任务正在进行中，请等待当前任务结束。")
                artist, backup = ctx.repo.set_crawler_targets(artist_id, targets)
                job = ctx.crawler.start(
                    [artist_id], trigger="manual", sync_eagle=raw_sync,
                    only_platform=platform, incremental=raw_incremental,
                )
                if platform:
                    message = "已保存爬虫目标，正在后台抓取 %s 作品；完成后将自动同步 Eagle。" % CRAWLER_LABELS.get(platform, platform)
                else:
                    message = "已保存爬虫目标，正在后台抓取完整作品；完成后将自动同步 Eagle。"
                self._send_json(202, {
                    "ok": True,
                    "message": message,
                    "artist": artist,
                    "backup": backup,
                    "generated_at": None,
                    "started": True,
                    "job": job,
                })
                return
            raise ApiError(405, "method_not_allowed", "该接口仅支持 GET 与 POST。", headers=allow("GET, HEAD, POST"))

        if api == ["crawler", "status"]:
            if not is_get:
                raise ApiError(405, "method_not_allowed", "该接口仅支持 GET。", headers=allow("GET, HEAD"))
            self._send_json(200, ctx.crawler.status_payload())
            return

        if api == ["crawler", "cancel"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            cancelled = ctx.crawler.cancel()
            if cancelled:
                self._send_json(200, {"ok": True, "cancelled": True, "message": "已请求取消抓取任务，当前步骤收尾后停止。"})
            else:
                self._send_json(200, {"ok": True, "cancelled": False, "message": "当前没有正在进行的抓取任务。"})
            return

        if api == ["crawler", "retry-eagle"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            body = self._read_json_body() if getattr(self, "_raw_body", b"").strip() else {}
            artist_id = to_str(body.get("artist_id")).strip()
            pending = ctx.crawler.pending_eagle_artists()
            if artist_id and artist_id not in pending:
                self._send_json(200, {
                    "ok": True, "queued": False, "pending": len(pending),
                    "message": "该画师没有待补入库的本地缓存作品。",
                })
                return
            queued = ctx.crawler.kick_eagle_retry(force=True, artist_id=artist_id)
            self._send_json(200, {
                "ok": True,
                "queued": bool(queued),
                "pending": len(pending),
                "message": "已开始用本地缓存重试 Eagle 入库。" if queued else "已有补入库任务在进行，或当前正在抓取。",
            })
            return

        if api == ["crawler", "run"]:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 POST。", headers=allow("POST"))
            body = self._read_json_body() if getattr(self, "_raw_body", b"").strip() else {}
            raw_sync = body.get("sync_eagle", True)
            if not isinstance(raw_sync, bool):
                raise ApiError(400, "invalid_sync_eagle", "sync_eagle 必须是布尔值。")
            raw_incremental = body.get("incremental", True)
            if not isinstance(raw_incremental, bool):
                raise ApiError(400, "invalid_incremental", "incremental 必须是布尔值。")
            if ctx.crawler.running():
                raise ApiError(409, "crawler_busy", "爬虫任务正在进行中，请等待当前任务结束。")
            artist_id = to_str(body.get("artist_id")).strip()
            raw_platform = body.get("platform")
            platform = to_str(raw_platform).strip() if raw_platform is not None else ""
            if platform and platform not in CRAWLER_PLATFORMS:
                raise ApiError(400, "invalid_platform", "不支持的平台：%s" % platform[:30])
            platform = platform or None
            platform_label = CRAWLER_LABELS.get(platform or "", platform or "")
            if artist_id:
                view = ctx.repo.get_view(artist_id)
                artist = view.get("artist") if isinstance(view, dict) else {}
                targets = _normalize_crawler_targets((artist or {}).get("crawler_targets"), strict=False)
                if not _targets_active(targets) or (platform and not (targets.get(platform) or [])):
                    raise ApiError(400, "no_targets", "该画师尚未加入爬虫列表，请先在详情页设置爬虫目标。")
                artist_ids = [artist_id]
                message = ("已开始重新抓取 1 位画师的 %s 作品。" % platform_label) if platform else "已开始重新抓取 1 位画师。"
            else:
                _available, _warning, _doc, artists = ctx.repo.snapshot()
                artist_ids = []
                for artist in artists:
                    targets = _normalize_crawler_targets((artist or {}).get("crawler_targets"), strict=False)
                    active = _targets_active(targets) and (not platform or bool(targets.get(platform)))
                    if active and to_str(artist.get("id")):
                        artist_ids.append(to_str(artist.get("id")))
                if not artist_ids:
                    raise ApiError(400, "no_artists", "爬虫列表为空，请先在画师详情页把画师加入爬虫列表。")
                message = ("已开始重新抓取 %d 位画师的 %s 作品。" % (len(artist_ids), platform_label)) if platform else ("已开始重新抓取 %d 位画师。" % len(artist_ids))
            job = ctx.crawler.start(
                artist_ids, trigger="manual", sync_eagle=raw_sync,
                only_platform=platform, incremental=raw_incremental,
            )
            self._send_json(202, {
                "ok": True, "message": message, "started": True, "job": job, "artists": artist_ids,
            })
            return

        if len(api) == 2 and api[0] == "crawler":
            if method != "DELETE":
                raise ApiError(405, "method_not_allowed", "该接口仅支持 DELETE。", headers=allow("DELETE"))
            self._send_json(200, ctx.remove_from_crawler(api[1]))
            return

        raise ApiError(404, "not_found", "接口不存在：/api/%s" % "/".join(api))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(
        prog="server.py",
        description="画师档案库 · 本地 Web 服务（默认 http://127.0.0.1:8788，纯 Python 标准库）",
    )
    parser.add_argument("--host", default=os.environ.get("ARTIST_ARCHIVE_HOST", "127.0.0.1"),
                        help="监听地址，仅允许回环地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ARTIST_ARCHIVE_PORT", "8788")),
                        help="监听端口（默认 8788；0 表示随机可用端口）")
    parser.add_argument("--data-dir", default=os.environ.get("ARTIST_ARCHIVE_DATA_DIR"),
                        help="数据目录（默认 <项目根>/data；测试/预览时可覆盖）")
    parser.add_argument("--media-dir", default=os.environ.get("ARTIST_ARCHIVE_MEDIA_DIR"),
                        help="图片目录（默认 <data-dir>/images）")
    parser.add_argument("--tools-dir", default=os.environ.get("ARTIST_ARCHIVE_TOOLS_DIR"),
                        help="工具脚本目录（默认 <项目根>/tools）")
    parser.add_argument("--scheduler-tick", type=float, default=1.0, help=argparse.SUPPRESS)
    parser.add_argument("--no-scheduler", action="store_true", help="不启动内置定时同步线程（调试用）")
    parser.add_argument("--version", action="version", version="%(prog)s " + APP_VERSION)
    return parser


def resolve_config(args):
    root = DEFAULT_ROOT
    def resolve_path(raw, default):
        if raw is None or str(raw).strip() == "":
            return Path(default).resolve()
        p = Path(str(raw)).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        return p.resolve()
    data_dir = resolve_path(args.data_dir, root / "data")
    media_dir = resolve_path(args.media_dir, data_dir / "images")
    tools_dir = resolve_path(args.tools_dir, root / "tools")
    return Config(root=root, data_dir=data_dir, media_dir=media_dir, tools_dir=tools_dir)


class Config:
    def __init__(self, root, data_dir, media_dir, tools_dir):
        self.root = Path(root).resolve()
        self.app_dir = APP_DIR
        self.static_dir = APP_STATIC_DIR
        self.data_dir = Path(data_dir).resolve()
        self.media_dir = Path(media_dir).resolve()
        self.tools_dir = Path(tools_dir).resolve()
        self.curated_dir = self.data_dir / "curated"
        self.artists_file = self.curated_dir / "artists.json"
        self.logs_dir = self.data_dir / "logs"
        self.settings_file = self.data_dir / "settings.json"
        self.eagle_state_file = self.data_dir / "eagle_state.json"
        self.eagle_sync_file = self.data_dir / "eagle_sync_state.json"
        self.sync_state_file = self.data_dir / "sync_state.json"

    def display_path(self, path):
        try:
            path = Path(path).resolve()
            return path.relative_to(self.root).as_posix()
        except (ValueError, OSError):
            return str(path)


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def print_banner(ctx, host, port):
    cfg = ctx.cfg
    curated_ok = False
    warning = None
    try:
        doc, warning = load_artists_doc(cfg)
        curated_ok = doc is not None
        count = len(doc.get("artists") or []) if doc else 0
    except Exception:
        count = 0
    url = "http://127.0.0.1:%s/" % port
    lines = [
        "",
        "画师档案库 · Artist Archive  v%s" % APP_VERSION,
        "  本机地址 : %s" % url,
        "  进程 PID : %s" % os.getpid(),
        "  静态文件 : %s" % cfg.display_path(cfg.static_dir),
        "  数据目录 : %s" % cfg.data_dir,
        "  图片目录 : %s" % cfg.media_dir,
        "  工具目录 : %s" % cfg.tools_dir,
    ]
    if curated_ok:
        lines.append("  档案数据 : 已就绪（%d 条；%s）" % (count, cfg.display_path(cfg.artists_file)))
    else:
        lines.append("  档案数据 : 暂不可用 —— %s" % (warning or "未找到 artists.json"))
        lines.append("             页面将以空状态提示展示；写入 data/curated/artists.json 后刷新即可。")
    settings = ctx.settings.get()
    lines.append("  自动同步 : %s（每 %s 小时；下次 %s）；来源 %s；sync_eagle=%s" % (
        "启用" if settings.get("enabled") else "关闭",
        settings.get("interval_hours"), settings.get("next_run") or "—",
        ",".join(settings.get("sources") or []) or "all", settings.get("sync_eagle"),
    ))
    lines.append("  同步脚本 : tools/sync_all.py %s ｜ tools/eagle_sync.py %s" % (
        "已找到" if ctx.sync.script_available() else "未找到（点击同步会返回 503 可读提示）",
        "已找到" if ctx.eagle.script_available() else "未找到",
    ))
    lines.append("  定时线程 : %s" % ("运行中" if (ctx.scheduler and ctx.scheduler.alive) else "未启动"))
    lines.append("  按 Ctrl+C 停止服务")
    lines.append("")
    try:
        sys.stdout.write("\n".join(lines) + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def main(argv=None):
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    host = (args.host or "127.0.0.1").strip()
    if host in ("localhost", "127.0.0.1"):
        bind_host = "127.0.0.1"
    else:
        sys.stderr.write("安全限制：仅允许监听回环地址 127.0.0.1 / localhost（收到 --host %s）。\n" % host)
        return 2
    if not (0 <= args.port <= 65535):
        sys.stderr.write("端口必须在 0–65535 之间（收到 %s）。\n" % args.port)
        return 2

    cfg = resolve_config(args)
    try:
        ctx = AppContext(cfg, scheduler_tick=args.scheduler_tick, enable_scheduler=not args.no_scheduler)
    except Exception as exc:
        traceback.print_exc()
        sys.stderr.write("初始化失败：%s\n" % exc)
        return 1

    # 把本次服务实际使用的 data/media 目录告知 DSH 分类 runner：隔离实例（tmp 副本 + 独立端口）
    # 的自动分类写回只会落在副本，不会触碰真实 data；锁用于 PATCH 与 runner 逐批写回互斥。
    if dsh_classify_api is not None:
        _configure_dsh = getattr(dsh_classify_api, "configure", None)
        if callable(_configure_dsh):
            try:
                _configure_dsh(data_dir=str(cfg.data_dir), media_dir=str(cfg.media_dir), lock=getattr(ctx.repo, "_lock", None))
            except Exception:
                traceback.print_exc()
                try:
                    sys.stderr.write("提示：DSH 自动分类 runner 配置失败，分类接口可能返回 503。\n")
                except Exception:
                    pass

    try:
        httpd = ArtistArchiveServer((bind_host, args.port), ArtistArchiveHandler, ctx)
    except OSError as exc:
        ctx.close()
        sys.stderr.write("无法监听 %s:%s —— %s\n" % (bind_host, args.port, exc))
        if getattr(exc, "winerror", None) in (10048, 10013) or getattr(exc, "errno", None) in (98, 48, 13):
            sys.stderr.write("端口可能已被占用（Windows 10048），请关闭占用进程或使用 --port 指定其他端口。\n")
        return 1

    actual_port = httpd.server_address[1]
    ctx.crawler.public_base_url = "http://127.0.0.1:%d" % actual_port
    print_banner(ctx, bind_host, actual_port)

    def _request_shutdown(signum, frame):  # noqa: ARG001
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGINT, _request_shutdown)
        signal.signal(signal.SIGTERM, _request_shutdown)
    except (ValueError, OSError, AttributeError):
        pass

    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        ctx.close()
        try:
            sys.stdout.write("\n服务已停止。\n")
            sys.stdout.flush()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
