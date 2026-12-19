# -*- coding: utf-8 -*-
"""关注列表收件箱 + 手动更新预览图（following）模块。

由 app/server.py 的 _dispatch_api 分派：
    GET  /api/following
    POST /api/following/collect
    POST /api/following/import
    POST /api/following/refresh
    POST /api/following/remove

数据：
    <data_dir>/following_inbox.json          关注收件箱（原子写，带 .bak）
    <data_dir>/curated/artists.json          画师档案（原子写，带 artists.json.bak）
    <data_dir>/imported/artists.json         导入镜像（原子写，带 artists.json.bak）
    <media_dir>/imported/<artist_id>/avatar.*  头像（≤15MB、≥1000 字节、魔数/ctype 校验）

测试注入点（模块属性，运行时解析，可 monkeypatch）：
    url_importers.fetch_profile / url_importers.parse_target   (pixiv/twitter 预览)
    art_bili.crawl_artstation / art_bili.crawl_bilibili         (artstation/bilibili 预览)
    mihua_weibo.crawl_mihuashi / mihua_weibo.crawl_weibo     (mihuashi/weibo 预览)
    download_avatar(url, dest_dir, platform, *, rel_prefix="", allow_private=None,
                    timeout=(8, 20), session=None, max_bytes=AVATAR_MAX_BYTES)
        -> (相对 data 的 "images/imported/<id>/avatar.<ext>", "") 或 ("", 错误原因)
    refresh_entry(ctx, entry, *, allow_private_avatar=None) -> result dict
    _refresh_platform(ctx, artist, entry, *, allow_private_avatar=None) -> updates dict
    atomic_write_json / atomic_write_text / atomic_write_bytes（写盘失败注入点）

安全：头像下载默认拒绝 localhost/私网/保留地址（含重定向目标）；仅在显式传
allow_private=True 或设置测试专用环境变量 ARTIST_FOLLOWING_ALLOW_PRIVATE_AVATAR=1
（隔离测试才可设置）时放开。生产路由不读取请求里的任何放开参数。
"""
from __future__ import annotations

import copy
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

try:  # pragma: no cover - 依赖缺失时降级为不可用
    import importers as url_importers
except Exception:  # noqa: BLE001
    url_importers = None
try:  # pragma: no cover
    import crawler_sites_art_bili as art_bili
except Exception:  # noqa: BLE001
    art_bili = None
try:  # pragma: no cover
    import crawler_sites_mihuashi_weibo as mihua_weibo
except Exception:  # noqa: BLE001
    mihua_weibo = None

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
XHS_NOTE = "小红书不自动抓取作品，封面使用采集到的头像。"
AVATAR_MAX_BYTES = 15 * 1024 * 1024
AVATAR_MIN_BYTES = 1000
AVATAR_TIMEOUT = (8, 20)
AVATAR_MAX_REDIRECTS = 3
AVATAR_DEADLINE_SECONDS = 45
NAME_MAX = 120
BIO_MAX = 300
OWNER_MAX = 60
URL_MAX = 2048
MAX_COLLECT_ENTRIES = 5000
MAX_IMPORT_IDS = 80
MAX_REFRESH_IDS = 8
MAX_REMOVE_IDS = 5000

INBOX_FILENAME = "following_inbox.json"
XHS_ROLE_QUERY = "?role=painter"

# key 顺序即平台筛选顺序；7 个平台固定全部返回。
PLATFORM_ORDER = ["pixiv", "twitter", "bilibili", "xiaohongshu", "weibo", "artstation", "mihuashi"]
PLATFORM_DEFS = {
    "pixiv": {"label": "Pixiv", "prefix": "pixiv", "preview_supported": True, "preview_note": ""},
    "twitter": {"label": "Twitter/X", "prefix": "twitter", "preview_supported": True, "preview_note": ""},
    "bilibili": {"label": "Bilibili", "prefix": "bilibili", "preview_supported": True, "preview_note": ""},
    "xiaohongshu": {"label": "小红书", "prefix": "xhs", "preview_supported": False, "preview_note": XHS_NOTE},
    "weibo": {"label": "微博", "prefix": "weibo", "preview_supported": True, "preview_note": ""},
    "artstation": {"label": "ArtStation", "prefix": "artstation", "preview_supported": True, "preview_note": ""},
    "mihuashi": {"label": "米画师", "prefix": "mihuashi", "preview_supported": True, "preview_note": ""},
}
PREFIX_TO_PLATFORM = {d["prefix"]: p for p, d in PLATFORM_DEFS.items()}

# 各平台标识符规则（canonical token）。
_TOKEN_RE = {
    "pixiv": re.compile(r"^\d{1,20}$"),
    "twitter": re.compile(r"^[A-Za-z0-9_]{1,30}$"),
    "bilibili": re.compile(r"^\d{1,20}$"),
    "xiaohongshu": re.compile(r"^[A-Za-z0-9_-]{4,80}$"),
    "weibo": re.compile(r"^\d{1,20}$"),
    "artstation": re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"),
    "mihuashi": re.compile(r"^[A-Za-z0-9_-]{2,40}$"),
}
_CANON_ID_RE = re.compile(r"^(pixiv|twitter|bilibili|xhs|weibo|artstation|mihuashi)_([A-Za-z0-9_.-]{1,80})$")

_TWITTER_RESERVED = {
    "home", "explore", "notifications", "messages", "settings", "i", "intent", "share",
    "search", "login", "logout", "signup", "tos", "privacy", "following", "followers",
    "compose", "hashtag", "lists", "bookmarks", "account", "jobs", "download", "about",
}
_ART_RESERVED = {
    "artwork", "artworks", "projects", "contests", "jobs", "blog", "search", "learning",
    "channel", "features", "guides", "store", "prints", "careers", "about", "login",
    "signup", "marketplace", "collections", "series", "users", "api",
}
_PROFILE_HOSTS = {
    "pixiv": {"pixiv.net", "www.pixiv.net"},
    "twitter": {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"},
    "bilibili": {"space.bilibili.com"},
    "xiaohongshu": {"xiaohongshu.com", "www.xiaohongshu.com"},
    "weibo": {"weibo.com", "www.weibo.com", "m.weibo.cn"},
    "artstation": {"artstation.com", "www.artstation.com"},
    "mihuashi": {"mihuashi.com", "www.mihuashi.com"},
}
_PROFILE_URL_BUILDERS = {
    "pixiv": lambda t: "https://www.pixiv.net/users/%s" % t,
    "twitter": lambda t: "https://x.com/%s" % t,
    "bilibili": lambda t: "https://space.bilibili.com/%s" % t,
    "xiaohongshu": lambda t: "https://www.xiaohongshu.com/user/profile/%s" % t,
    "weibo": lambda t: "https://weibo.com/u/%s" % t,
    "artstation": lambda t: "https://www.artstation.com/%s" % t,
    "mihuashi": lambda t: "https://www.mihuashi.com/profiles/%s?role=painter" % t,
}

_LOCK = threading.RLock()          # 序列化 following 自身的读改写（收件箱/归档）
_REFRESH_LOCK = threading.Lock()    # 序列化整批 refresh，避免并发重复抓取/写盘

# 头像下载：平台 Referer
AVATAR_REFERERS = {
    "pixiv": "https://www.pixiv.net/",
    "twitter": "https://x.com/",
    "bilibili": "https://www.bilibili.com/",
    "xiaohongshu": "https://www.xiaohongshu.com/",
    "weibo": "https://weibo.com/",
    "artstation": "https://www.artstation.com/",
    "mihuashi": "https://www.mihuashi.com/",
}
_AVATAR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# 异常 / 小工具
# ---------------------------------------------------------------------------
class FollowingError(Exception):
    """带 HTTP 状态码与可读中文说明的业务异常（_handle_api 转成 ApiError）。"""

    def __init__(self, status, code, message, extra=None, headers=None):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.message = str(message)
        self.extra = dict(extra or {})
        self.headers = dict(headers or {})


class RefreshFailure(Exception):
    """单条预览抓取失败（不致命，保留旧预览并记录 preview_error）。"""


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _short(exc, limit=160):
    text = str(exc) or type(exc).__name__
    return text[:limit]


def _to_int(value, default=0):
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def _clean_text(value, limit=NAME_MAX):
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    value = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if limit and len(value) > limit:
        value = value[:limit].rstrip()
    return value


def _as_str(value, limit=0):
    if value is None:
        return ""
    if not isinstance(value, str):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        else:
            return ""
    value = value.strip()
    if limit and len(value) > limit:
        value = value[:limit]
    return value


def _inbox_path(cfg):
    return Path(cfg.data_dir) / INBOX_FILENAME


def _mirror_path(cfg):
    return Path(cfg.data_dir) / "imported" / "artists.json"


def _backup_path(path):
    return Path(path).with_name(Path(path).name + ".bak")


def _err(status, code, message):
    return FollowingError(status, code, message)


# ---------------------------------------------------------------------------
# 原子写（与 app/server.py 同语义；测试可 monkeypatch 本模块函数注入写盘失败）
# ---------------------------------------------------------------------------
def atomic_write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path, data, backup_path=None):
    """原子写 JSON；提供 backup_path 时先把旧文件原子备份成 .bak。"""
    path = Path(path)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if backup_path is not None and path.is_file():
        backup_path = Path(backup_path)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = backup_path.with_name(backup_path.name + ".writing")
        shutil.copyfile(str(path), str(tmp))
        try:
            os.replace(str(tmp), str(backup_path))
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    atomic_write_text(path, text)


def _rollback_file(path, old_bytes):
    """尽力恢复旧文件；old_bytes 为 None 表示原先不存在（删除新建文件）。"""
    path = Path(path)
    try:
        if old_bytes is None:
            if path.exists():
                path.unlink()
        else:
            atomic_write_bytes(path, old_bytes)
        return True
    except Exception:  # noqa: BLE001
        return False


def _commit_archives(cfg, new_doc, mirror_doc):
    """原子写入 mirror（可选）+ curated；任一步失败恢复旧 curated/mirror。

    先写 mirror 再写 curated；失败时用 atomic_write_bytes / unlink 恢复两份旧内容，
    并抛出 FollowingError(500, "save_failed", ...)。旧 curated 文件由 .bak 备份。
    """
    arts_path = Path(cfg.artists_file)
    mirror_path = _mirror_path(cfg)
    old_arts = arts_path.read_bytes() if arts_path.is_file() else None
    old_mirror = mirror_path.read_bytes() if mirror_path.is_file() else None
    wrote_mirror = False
    try:
        if mirror_doc is not None:
            atomic_write_json(mirror_path, mirror_doc, backup_path=_backup_path(mirror_path))
            wrote_mirror = True
        atomic_write_json(arts_path, new_doc, backup_path=_backup_path(arts_path))
    except Exception as exc:  # noqa: BLE001
        problems = []
        if wrote_mirror and not _rollback_file(mirror_path, old_mirror):
            problems.append("镜像回滚失败")
        if not _rollback_file(arts_path, old_arts):
            problems.append("档案回滚失败")
        msg = "保存画师档案失败：%s" % _short(exc)
        if problems:
            msg += "（%s）" % "、".join(problems)
        raise FollowingError(500, "save_failed", msg) from exc


# ---------------------------------------------------------------------------
# 收件箱 / 档案 / 镜像读写
# ---------------------------------------------------------------------------
def _read_inbox(cfg):
    path = _inbox_path(cfg)
    if not path.is_file():
        return {"version": 1, "updated_at": "", "entries": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        raise FollowingError(500, "inbox_corrupt", "关注收件箱文件损坏，无法读取：%s" % _short(exc))
    if not isinstance(raw, dict) or not isinstance(raw.get("entries"), list):
        raise FollowingError(500, "inbox_corrupt", "关注收件箱文件格式无效（缺少 entries 列表）。")
    entries = [e for e in raw["entries"] if isinstance(e, dict) and e.get("id")]
    return {
        "version": _to_int(raw.get("version"), 1) or 1,
        "updated_at": _as_str(raw.get("updated_at")),
        "entries": entries,
    }


def _write_inbox(cfg, doc):
    path = _inbox_path(cfg)
    try:
        atomic_write_json(path, doc, backup_path=_backup_path(path))
    except FollowingError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FollowingError(500, "inbox_save_failed", "保存关注收件箱失败：%s" % _short(exc)) from None


def _load_curated_safe(cfg):
    """读 curated 供 GET 视图使用；缺失/损坏返回 None（不抛 500）。"""
    path = Path(cfg.artists_file)
    if not path.is_file():
        return None, []
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None, []
    if not isinstance(doc, dict) or not isinstance(doc.get("artists"), list):
        return None, []
    return doc, [a for a in doc["artists"] if isinstance(a, dict)]


def _load_curated_for_write(cfg):
    """读 curated 供写入；缺失返回 (None, [])，损坏则拒绝覆盖并抛错。"""
    path = Path(cfg.artists_file)
    if not path.is_file():
        return None, []
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        raise FollowingError(500, "curated_corrupt", "画师档案文件损坏，无法写入：%s" % _short(exc))
    if not isinstance(doc, dict) or not isinstance(doc.get("artists"), list):
        raise FollowingError(500, "curated_corrupt", "画师档案文件格式无效（缺少 artists 列表），无法写入。")
    return doc, [a for a in doc["artists"] if isinstance(a, dict)]


def _read_mirror(cfg):
    """读导入镜像；不存在返回 None；损坏抛错（不静默覆盖损坏文件）。"""
    path = _mirror_path(cfg)
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        raise FollowingError(500, "mirror_corrupt", "导入镜像文件损坏，无法写入：%s" % _short(exc))
    if not isinstance(doc, dict) or not isinstance(doc.get("artists"), list):
        raise FollowingError(500, "mirror_corrupt", "导入镜像文件格式无效（缺少 artists 列表），无法写入。")
    return doc


def _recompute_stats(doc, artists):
    counts = {}
    for a in artists:
        p = _as_str(a.get("platform")).lower()
        if p:
            counts[p] = counts.get(p, 0) + 1
    is_artist = sum(1 for a in artists if a.get("is_artist"))
    total_works = sum(len([w for w in (a.get("representative_works") or []) if isinstance(w, dict)]) for a in artists)
    total_following = 0
    for a in artists:
        st = a.get("stats") if isinstance(a.get("stats"), dict) else {}
        total_following += _to_int(st.get("following"), 0)
    meta = dict(doc.get("stats") or {}) if isinstance(doc.get("stats"), dict) else {}
    meta.update({
        "total_artists": len(artists),
        "artists": is_artist,
        "influencers": len(artists) - is_artist,
        "platforms": {k: counts[k] for k in sorted(counts)},
        "total_works": total_works,
        "total_following": total_following,
    })
    if doc.get("generated_at"):
        meta["last_updated"] = doc.get("generated_at")
    doc["stats"] = meta
    return doc


def _new_doc_wrapper(old_doc, artists, now):
    if isinstance(old_doc, dict):
        doc = copy.deepcopy(old_doc)
    else:
        doc = {
            "generated_at": now,
            "preview_note": "初始档案由小红书与 Pixiv 的 32 位创作者精选整理而来；之后可直接输入 Pixiv / Twitter(X) 主页链接新增画师，每位保留最多 6 张全年龄预览图，主标签与细分类目可手动调整。",
            "stats": {},
            "artists": [],
        }
    doc["artists"] = artists
    doc["generated_at"] = now
    _recompute_stats(doc, artists)
    return doc


# ---------------------------------------------------------------------------
# 规范 id / 主页 URL / 条目规范化
# ---------------------------------------------------------------------------
def _parse_http_url(value, allow_query=True):
    """返回 (parts, error)；仅 http/https、无 userinfo、无控制字符、长度 ≤ URL_MAX。"""
    if not isinstance(value, str):
        return None, "链接不是字符串。"
    raw = value.strip()
    if not raw:
        return None, "链接为空。"
    if len(raw) > URL_MAX:
        return None, "链接过长。"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in raw):
        return None, "链接包含非法空白或控制字符。"
    try:
        parts = urllib.parse.urlsplit(raw)
    except Exception:  # noqa: BLE001
        return None, "链接格式无效。"
    if parts.scheme.lower() not in ("http", "https"):
        return None, "链接仅支持 http/https。"
    if parts.username is not None or parts.password is not None:
        return None, "链接不允许包含用户信息。"
    try:
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return None, "链接端口无效。"
    if not host or len(host) > 253:
        return None, "链接缺少有效域名。"
    if not allow_query and parts.query:
        pass
    return parts, ""


def _safe_avatar_url(value):
    """收集阶段只做语法校验（不发请求）；不合法/危险则置空。"""
    parts, err = _parse_http_url(value)
    if err or parts is None:
        return ""
    # 明显不会用于头像的本地/单标签主机也提前置空
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or "." not in host and ":" not in host and host != "localhost":
        return ""
    return value.strip()


def _clean_profile_url(value):
    parts, err = _parse_http_url(value)
    if err or parts is None:
        return ""
    return value.strip()


def _token_valid(platform, token):
    if not isinstance(token, str):
        return False
    if platform in ("twitter", "artstation"):
        token = token.lower()
    if not token or len(token) > 80:
        return False
    if not _TOKEN_RE[platform].match(token):
        return False
    low = token.lower()
    if platform == "twitter" and low in _TWITTER_RESERVED:
        return False
    if platform == "artstation" and low in _ART_RESERVED:
        return False
    if platform == "artstation" and (low.startswith(".") or low.startswith("-") or low.endswith(".") or low.endswith("-")):
        return False
    return True


def _canonical_token(platform, token):
    if platform in ("twitter", "artstation"):
        return token.lower()
    return token


def _token_from_profile_url(platform, url):
    parts, err = _parse_http_url(url)
    if err or parts is None:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if host not in _PROFILE_HOSTS[platform]:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port not in (None, 80, 443):
        return None
    path = parts.path or "/"
    if platform == "pixiv":
        m = re.match(r"^/users/(\d{1,20})/?$", path)
    elif platform == "twitter":
        m = re.match(r"^/([A-Za-z0-9_]{1,30})/?$", path)
    elif platform == "bilibili":
        m = re.match(r"^/(\d{1,20})/?$", path)
    elif platform == "xiaohongshu":
        m = re.match(r"^/user/profile/([A-Za-z0-9_-]{4,80})/?$", path)
    elif platform == "weibo":
        m = re.match(r"^/(?:u/)?(\d{1,20})/?$", path)
        if m is None and host == "m.weibo.cn":
            m = re.match(r"^/profile/(\d{1,20})/?$", path)
    elif platform == "artstation":
        m = re.match(r"^/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})/?$", path)
    elif platform == "mihuashi":
        m = re.match(r"^/profiles/([A-Za-z0-9_-]{2,40})/?$", path)
    else:
        return None
    if not m:
        return None
    token = m.group(1)
    if not _token_valid(platform, token):
        return None
    return _canonical_token(platform, token)


def canonical_id(platform, token):
    return "%s_%s" % (PLATFORM_DEFS[platform]["prefix"], _canonical_token(platform, token))


def canonical_profile_url(platform, token):
    return _PROFILE_URL_BUILDERS[platform](_canonical_token(platform, token))


def parse_canonical_id(cid):
    """规范 id → (platform, token)；非法/任意路径返回 None。"""
    if not isinstance(cid, str):
        return None
    cid = cid.strip()
    if not cid or len(cid) > 100 or "/" in cid or "\\" in cid or ".." in cid or any(ch.isspace() for ch in cid):
        return None
    m = _CANON_ID_RE.match(cid)
    if not m:
        return None
    prefix, token = m.group(1), m.group(2)
    platform = PREFIX_TO_PLATFORM.get(prefix)
    if platform is None or not _token_valid(platform, token):
        return None
    return platform, _canonical_token(platform, token)


def _profile_key(url):
    """档案 profile_url / 条目的规范主页 → 匹配键（忽略 scheme、www.、尾斜杠、query、大小写）。"""
    parts, err = _parse_http_url(url, allow_query=True)
    if err or parts is None:
        return ""
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    path = (parts.path or "").rstrip("/").lower()
    if host in ("x.com", "twitter.com", "mobile.x.com", "mobile.twitter.com"):
        host = "x"
    elif host == "mobile.weibo.cn":
        host = "weibo.com"
    elif host == "mihuashi.com":
        return "mihuashi:" + path
    return host + path


def _find_artist(artists, entry):
    """按规范 id 或规范 profile URL 在 curated artists 中匹配。"""
    aid = entry.get("id") or ""
    ekey = _profile_key(entry.get("profile_url") or "")
    for a in artists:
        if not isinstance(a, dict):
            continue
        if aid and str(a.get("id") or "") == aid:
            return a
    if ekey:
        for a in artists:
            if not isinstance(a, dict):
                continue
            if _profile_key(a.get("profile_url") or "") == ekey:
                return a
            ri = a.get("raw_import") if isinstance(a.get("raw_import"), dict) else {}
            if _profile_key(ri.get("profile_url") or "") == ekey:
                return a
    return None


def _normalize_entry(platform, raw, source_page="", owner_names=None):
    """校验并补全收件箱条目；非法返回 None。"""
    if platform not in PLATFORM_DEFS or not isinstance(raw, dict):
        return None
    field_id = _as_str(raw.get("user_id"), 100)
    handle = _as_str(raw.get("handle"), 100)
    if platform == "twitter":
        handle = handle.lstrip("@")
    raw_url = raw.get("profile_url")
    raw_url_present = raw_url is not None and str(raw_url).strip() != ""
    if raw_url_present and len(str(raw_url)) > URL_MAX:
        return None
    url_token = _token_from_profile_url(platform, raw_url) if raw_url_present else None
    if platform in ("twitter", "artstation"):
        field_token = _canonical_token(platform, handle) if (handle and _token_valid(platform, handle)) else None
        field_ident = handle if field_token else ""
    else:
        field_token = field_id if (field_id and _token_valid(platform, field_id)) else None
        field_ident = field_id if field_token else ""
    # 提供了 profile_url 时它必须能解析为该平台的规范主页；不能拿 user_id/handle 绕过非法 URL。
    if raw_url_present and url_token is None:
        return None
    if url_token is None and field_token is None:
        return None
    token = url_token or field_token
    # URL 与显式 user_id/handle 同时提供且有效时必须一致（大小写不敏感）。
    if url_token is not None and field_token is not None and url_token.lower() != field_token.lower():
        return None
    token = _canonical_token(platform, token)
    cid = canonical_id(platform, token)
    if parse_canonical_id(cid) is None:
        return None
    name_raw = _clean_text(raw.get("name"), NAME_MAX)
    name_fallback = not bool(name_raw)
    fallback = (handle if platform in ("twitter", "artstation") else field_id) or token
    name = name_raw or _clean_text(fallback, NAME_MAX) or cid
    bio = _clean_text(raw.get("bio"), BIO_MAX)
    avatar = _safe_avatar_url(raw.get("avatar_url"))
    entry = {
        "id": cid,
        "platform": platform,
        "platform_label": PLATFORM_DEFS[platform]["label"],
        "user_id": "" if platform in ("twitter", "artstation") else token,
        "handle": token if platform in ("twitter", "artstation") else "",
        "name": name,
        "profile_url": canonical_profile_url(platform, token),
        "avatar_url": avatar,
        "bio": bio,
        "source_page": _clean_profile_url(source_page) if source_page else "",
        "owners": list(owner_names or [])[:50],
        "_name_fallback": name_fallback,
    }
    return entry


def _owner_names(owner):
    if not isinstance(owner, dict):
        return []
    out = []
    for key in ("name", "handle", "user_id"):
        val = _clean_text(owner.get(key), OWNER_MAX)
        if val and val not in out:
            out.append(val)
            break
    return out


def _merge_entry(old, new, now, owner_names):
    merged = copy.deepcopy(old)
    name_fallback = bool(new.get("_name_fallback"))
    new = {k: v for k, v in new.items() if not k.startswith("_")}
    for key in ("name", "bio", "avatar_url", "source_page", "profile_url", "user_id", "handle", "platform_label"):
        val = new.get(key)
        if not isinstance(val, str) or not val:
            continue
        if key == "name" and name_fallback and merged.get("name"):
            continue
        merged[key] = val
    owners = [o for o in (merged.get("owners") or []) if isinstance(o, str) and o]
    for o in owner_names or []:
        if o and o not in owners:
            owners.append(o)
    merged["owners"] = owners[:50]
    merged["updated_at"] = now
    if not merged.get("collected_at"):
        merged["collected_at"] = now
    for key, default in (("imported_at", ""), ("preview_updated_at", ""), ("preview_error", ""), ("source_page", "")):
        if key not in merged or merged.get(key) is None:
            merged[key] = old.get(key, default)
    return merged


# ---------------------------------------------------------------------------
# 头像下载（SSRF 防护 + 内容校验 + 原子写）
# ---------------------------------------------------------------------------
class AvatarDownloadError(Exception):
    pass


def _is_forbidden_ip(ip_text):
    try:
        addr = ipaddress.ip_address(str(ip_text).strip().strip("[]"))
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    try:
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast:
            return True
        if addr.is_reserved or addr.is_unspecified:
            return True
        if not addr.is_global:
            return True
    except Exception:  # noqa: BLE001
        return True
    return False


def _validate_download_url(url, allow_private=False):
    """校验头像下载 URL；默认拒绝 localhost/私网/保留地址（含 DNS 解析结果）。"""
    parts, err = _parse_http_url(url)
    if err or parts is None:
        raise AvatarDownloadError(err or "头像链接无效。")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise AvatarDownloadError("头像链接缺少域名。")
    scheme = parts.scheme.lower()
    try:
        port = parts.port
    except ValueError:
        raise AvatarDownloadError("头像链接端口无效。")
    if not allow_private:
        if (host in ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback")
                or host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal")
                or host.endswith(".lan") or host.endswith(".home.arpa")):
            raise AvatarDownloadError("拒绝访问本机或内网地址的头像链接。")
        try:
            infos = socket.getaddrinfo(host, port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
        except OSError:
            raise AvatarDownloadError("头像域名无法解析。")
        if not infos:
            raise AvatarDownloadError("头像域名无解析结果。")
        for info in infos:
            ip = info[4][0] if info and len(info) > 4 else ""
            if not ip or _is_forbidden_ip(ip):
                raise AvatarDownloadError("拒绝访问本机或私网地址的头像链接。")
    return parts


class _AvatarRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_redirections = AVATAR_MAX_REDIRECTS

    def __init__(self, allow_private=False):
        super().__init__()
        self.allow_private = bool(allow_private)

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        if code not in (301, 302, 303, 307, 308):
            return None
        try:
            _validate_download_url(newurl, allow_private=self.allow_private)
        except AvatarDownloadError as exc:
            raise AvatarDownloadError("重定向目标被拒绝：%s" % exc)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _image_ext_from_magic(data):
    if len(data) < 12:
        # 仍然检查最常见的短签名
        if data[:3] == b"\xff\xd8\xff":
            return ".jpg"
        if data[:2] == b"BM":
            return ".bmp"
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis", b"mif1", b"msf1"):
        return ".avif"
    if data[:2] == b"BM":
        return ".bmp"
    return ""


_CTYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/pjpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
}


def _avatar_extension(data, content_type):
    """魔数优先；无魔数时仅接受位图 image/* ctype（拒绝 svg 等脚本型）。"""
    ext = _image_ext_from_magic(data)
    if ext:
        return ext
    ctype = (content_type or "").split(";")[0].strip().lower()
    return _CTYPE_EXT.get(ctype, "")


def _allow_private_from_env():
    return os.environ.get("ARTIST_FOLLOWING_ALLOW_PRIVATE_AVATAR", "").strip() == "1"


def download_avatar(url, dest_dir, platform="", *, rel_prefix="", allow_private=None, timeout=AVATAR_TIMEOUT,
                    session=None, max_bytes=AVATAR_MAX_BYTES):
    """下载头像到 dest_dir/avatar.<ext>，返回 (相对 data 的路径, 错误原因)。

    - 成功：("images/imported/<id>/avatar.<ext>", "")；文件原子写入，字节数 1000..15MB。
    - 失败：("", "可读原因")；不抛异常（除非编程错误）。
    - allow_private 默认 None：读取环境变量 ARTIST_FOLLOWING_ALLOW_PRIVATE_AVATAR（仅测试用）；
      生产默认 False，拒绝 localhost/私网/保留 IP 与指向它们重定向。
    - session 参数仅为兼容测试注入签名保留，不使用（下载走 urllib + 自定义重定向校验）。
    """
    del session  # 兼容签名；实际使用 urllib 自定义 opener
    dest_dir = Path(dest_dir)
    if allow_private is None:
        allow_private = _allow_private_from_env()
    allow_private = bool(allow_private)
    try:
        _validate_download_url(url, allow_private=allow_private)
    except AvatarDownloadError as exc:
        return "", str(exc)
    try:
        max_bytes = int(max_bytes)
    except (TypeError, ValueError):
        max_bytes = AVATAR_MAX_BYTES
    read_timeout = timeout[1] if isinstance(timeout, (tuple, list)) and len(timeout) >= 2 else 20
    headers = {
        "User-Agent": _AVATAR_UA,
        "Accept": "image/avif,image/webp,image/apng,image/png,image/jpeg,image/gif,image/*;q=0.8,*/*;q=0.5",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
    }
    referer = AVATAR_REFERERS.get(platform or "")
    if referer:
        headers["Referer"] = referer
    opener = urllib.request.build_opener(_AvatarRedirectHandler(allow_private=allow_private))
    deadline = time.monotonic() + AVATAR_DEADLINE_SECONDS
    data_chunks = []
    total = 0
    try:
        req = urllib.request.Request(url.strip(), headers=headers, method="GET")
        with opener.open(req, timeout=read_timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status != 200:
                return "", "头像地址返回 HTTP %s。" % status
            final_url = resp.geturl()
            if final_url and final_url != url.strip():
                _validate_download_url(final_url, allow_private=allow_private)
            content_length = resp.headers.get("Content-Length")
            if content_length is not None:
                try:
                    declared = int(str(content_length).strip())
                except ValueError:
                    declared = 0
                if declared > max_bytes:
                    return "", "头像文件过大（超过 %dMB）。" % (max_bytes // (1024 * 1024))
            ctype = resp.headers.get_content_type() if hasattr(resp.headers, "get_content_type") else ""
            ctype = str(ctype or "").lower()
            while True:
                if time.monotonic() > deadline:
                    return "", "头像下载超时。"
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    return "", "头像文件过大（超过 %dMB）。" % (max_bytes // (1024 * 1024))
                data_chunks.append(chunk)
    except AvatarDownloadError as exc:
        return "", str(exc)
    except urllib.error.HTTPError as exc:
        return "", "头像地址返回 HTTP %s。" % getattr(exc, "code", "错误")
    except (socket.timeout, TimeoutError):
        return "", "头像下载超时。"
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "", "头像下载超时。"
        return "", "头像下载失败：%s" % _short(reason, 120)
    except Exception as exc:  # noqa: BLE001
        return "", "头像下载失败：%s" % _short(exc, 120)
    data = b"".join(data_chunks)
    if total > max_bytes:
        return "", "头像文件过大（超过 %dMB）。" % (max_bytes // (1024 * 1024))
    if total < AVATAR_MIN_BYTES:
        return "", "头像文件过小（不足 1000 字节）。"
    ext = _avatar_extension(data, ctype)
    if not ext:
        return "", "返回内容不是有效图片（需图片魔数或 image content-type）。"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        final_path = dest_dir / ("avatar" + ext)
        tmp_path = dest_dir / ("avatar" + ext + ".part")
        with open(tmp_path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp_path), str(final_path))
    except Exception as exc:  # noqa: BLE001
        try:
            (dest_dir / ("avatar" + ext + ".part")).unlink()
        except OSError:
            pass
        return "", "保存头像失败：%s" % _short(exc, 120)
    # 清理同目录下其它扩展名的旧 avatar.*（避免旧头像遗留）
    try:
        for other in dest_dir.glob("avatar.*"):
            if other.is_file() and other.suffix != ext and not other.name.endswith(".part"):
                try:
                    other.unlink()
                except OSError:
                    pass
    except OSError:
        pass
    if not rel_prefix:
        rel_prefix = "images/imported/%s" % dest_dir.name
    return rel_prefix.rstrip("/") + "/" + final_path.name, ""


# ---------------------------------------------------------------------------
# 图片路径 / 作品规范化 / 档案构造
# ---------------------------------------------------------------------------
def _norm_image_ref(value):
    raw = _as_str(value, 4096).replace("\\", "/")
    if not raw:
        return ""
    if raw.startswith("data/"):
        raw = raw[5:]
    low = raw.lower()
    marker = "/images/"
    if marker in low:
        raw = raw[low.index(marker) + 1:]
    elif raw.startswith("images/"):
        pass
    else:
        return ""
    if ".." in raw.split("/"):
        return ""
    return raw


def _image_file(cfg, rel):
    rel = _norm_image_ref(rel)
    if not rel:
        return None
    parts = rel.split("/")
    candidates = []
    media = Path(cfg.media_dir)
    if media.name.lower() == "images":
        candidates.append(media.joinpath(*parts[1:]))
    candidates.append(media.joinpath(*parts))
    candidates.append(Path(cfg.data_dir).joinpath(*parts))
    seen = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _image_ok(cfg, rel, min_bytes=1000):
    path = _image_file(cfg, rel)
    if path is None:
        return False
    try:
        return path.stat().st_size >= min_bytes
    except OSError:
        return False


def _normalize_work(raw, default_source=""):
    if not isinstance(raw, dict):
        return None
    work = copy.deepcopy(raw)
    for key in list(work.keys()):
        if str(key).startswith("_"):
            work.pop(key, None)
    img = _norm_image_ref(work.get("image") or work.get("cover") or work.get("thumb") or "")
    if not img:
        return None
    work["image"] = img
    work["thumb"] = _norm_image_ref(work.get("thumb") or "") or img
    title = work.get("title")
    if not isinstance(title, str) or not title.strip():
        work["title"] = "无题"
    else:
        work["title"] = _clean_text(title, 200) or "无题"
    for key in ("url", "work_id", "source", "author"):
        val = work.get(key)
        if val is None:
            work[key] = ""
        elif not isinstance(val, str):
            work[key] = str(val)
    if not work.get("source") and default_source:
        work["source"] = default_source
    work["likes"] = _to_int(work.get("likes", work.get("like_count", 0)), 0)
    work["bookmarks"] = _to_int(work.get("bookmarks", work.get("bookmark_count", 0)), 0)
    return work


def _usable_works(cfg, raw_works, limit=6, default_source=""):
    out = []
    for raw in raw_works or []:
        work = _normalize_work(raw, default_source=default_source)
        if work is None:
            continue
        if not _image_ok(cfg, work["image"], min_bytes=1000):
            continue
        out.append(work)
        if len(out) >= limit:
            break
    return out


def _build_archive(entry, index, now, avatar_rel):
    platform = entry["platform"]
    label = PLATFORM_DEFS[platform]["label"]
    name = _clean_text(entry.get("name"), NAME_MAX) or _clean_text(entry.get("id"), NAME_MAX)
    profile_url = entry["profile_url"]
    artist = {
        "id": entry["id"],
        "name": name,
        "nickname": name,
        "platform": platform,
        "platform_label": label,
        "profile_url": profile_url,
        "twitter_id": "",
        "handle": "",
        "pixiv_id": "",
        "red_id": "",
        "avatar": avatar_rel or "",
        "bio": _clean_text(entry.get("bio"), BIO_MAX),
        "location": "",
        "stats": {"followers": 0, "following": 0, "likes_collects": 0, "posted": 0},
        "tags": [],
        "style_tags": [],
        "main_tag": "未分类",
        "category": "未分类",
        "categories": ["未分类"],
        "representative_works": [],
        "social_links": [{"label": "%s主页" % label, "url": profile_url}],
        "following_order": 9000 + int(index),
        "is_following": False,
        "unread_count": 0,
        "is_artist": True,
        "last_updated": now,
        "notes_note": "",
        "source": "url_import",
        "raw_import": {
            "platform": platform,
            "profile_url": profile_url,
            "following": True,
            "collected_at": entry.get("collected_at") or now,
            "source_page": entry.get("source_page") or "",
            "imported_via": "following",
            "fetched_at": now,
            "method": "following",
        },
        "imported_at": now,
        "preview_updated_at": "",
        "eagle_folder_id": "",
    }
    if platform == "pixiv":
        artist["pixiv_id"] = entry.get("user_id") or ""
    elif platform == "twitter":
        artist["handle"] = entry.get("handle") or ""
    elif platform == "xiaohongshu":
        artist["red_id"] = ""
    elif platform == "artstation":
        artist["handle"] = entry.get("handle") or ""
    elif platform in ("bilibili", "weibo", "mihuashi"):
        artist["raw_import"]["user_id"] = entry.get("user_id") or ""
    return artist


def _mirror_matches(item, artist):
    if not isinstance(item, dict):
        return False
    if str(item.get("id") or "") == str(artist.get("id") or ""):
        return True
    k1 = _profile_key(item.get("profile_url") or "")
    k2 = _profile_key(artist.get("profile_url") or "")
    return bool(k1 and k1 == k2)


def _mirror_for_new_artist(cfg, artist, now):
    mirror = _read_mirror(cfg)
    if mirror is None:
        return {"updated_at": now, "artists": [copy.deepcopy(artist)]}
    out = copy.deepcopy(mirror)
    items = [a for a in (out.get("artists") or []) if isinstance(a, dict) and not _mirror_matches(a, artist)]
    items.append(copy.deepcopy(artist))
    out["artists"] = items
    out["updated_at"] = now
    return out


def _mirror_for_existing_artist(cfg, artist, now):
    """仅当该 artist 已存在于镜像时返回新镜像文档；否则 None。"""
    mirror = _read_mirror(cfg)
    if mirror is None:
        return None
    items = mirror.get("artists") or []
    found = False
    for item in items:
        if isinstance(item, dict) and _mirror_matches(item, artist):
            found = True
            break
    if not found:
        return None
    out = copy.deepcopy(mirror)
    out_items = []
    for item in (out.get("artists") or []):
        if isinstance(item, dict) and _mirror_matches(item, artist):
            out_items.append(copy.deepcopy(artist))
        elif isinstance(item, dict):
            out_items.append(item)
    out["artists"] = out_items
    out["updated_at"] = now
    return out


def _replace_artist(artists, artist):
    out = []
    replaced = False
    for a in artists:
        if not isinstance(a, dict):
            continue
        if not replaced and str(a.get("id") or "") == str(artist.get("id") or ""):
            out.append(artist)
            replaced = True
        else:
            out.append(a)
    if not replaced:
        out.append(artist)
    return out


# ---------------------------------------------------------------------------
# collect
# ---------------------------------------------------------------------------
def collect(ctx, body):
    cfg = ctx.cfg
    if not isinstance(body, dict):
        raise FollowingError(400, "invalid_body", "请求体必须是 JSON 对象。")
    platform = _as_str(body.get("platform")).lower()
    if platform not in PLATFORM_DEFS:
        raise FollowingError(400, "invalid_platform", "不支持的平台；可用平台：%s。" % "、".join(PLATFORM_ORDER))
    raw_entries = body.get("entries")
    if not isinstance(raw_entries, list):
        raise FollowingError(400, "invalid_entries", "entries 必须是数组。")
    if len(raw_entries) > MAX_COLLECT_ENTRIES:
        raise FollowingError(400, "too_many_entries", "entries 一次最多 %d 条。" % MAX_COLLECT_ENTRIES)
    mode = _as_str(body.get("mode")).lower()
    if mode not in ("page", "all"):
        mode = "page"
    source_page = _clean_profile_url(body.get("page_url")) if isinstance(body.get("page_url"), str) else ""
    owner_names = _owner_names(body.get("owner"))
    label = PLATFORM_DEFS[platform]["label"]
    received = len(raw_entries)
    now = now_text()
    skipped = 0
    added = 0
    updated = 0
    with _LOCK:
        doc = _read_inbox(cfg)
        by_id = {}
        for i, item in enumerate(doc["entries"]):
            if isinstance(item, dict) and item.get("id"):
                by_id[item["id"]] = i
        changed = False
        for raw in raw_entries:
            try:
                norm = _normalize_entry(platform, raw, source_page=source_page, owner_names=owner_names)
            except Exception:  # noqa: BLE001
                norm = None
            if norm is None:
                skipped += 1
                continue
            cid = norm["id"]
            name_fallback = norm.pop("_name_fallback", False)
            if cid in by_id:
                idx = by_id[cid]
                old = doc["entries"][idx]
                # _merge_entry 会忽略下划线开头的内部键；这里回填标记，避免空 name 的重复采集覆盖已有名字。
                norm["_name_fallback"] = name_fallback
                doc["entries"][idx] = _merge_entry(old, norm, now, owner_names)
                updated += 1
                changed = True
            else:
                entry = dict(norm)
                entry.update({
                    "collected_at": now,
                    "updated_at": now,
                    "owners": list(owner_names or []),
                    "imported_at": "",
                    "preview_updated_at": "",
                    "preview_error": "",
                })
                doc["entries"].append(entry)
                by_id[cid] = len(doc["entries"]) - 1
                added += 1
                changed = True
        if changed:
            doc["updated_at"] = now
            doc["version"] = max(1, _to_int(doc.get("version"), 1))
            _write_inbox(cfg, doc)
    total = len(doc["entries"])
    platform_total = sum(1 for e in doc["entries"] if isinstance(e, dict) and e.get("platform") == platform)
    message = "已同步 %d 位关注：新增 %d 位，更新 %d 位；关注列表共 %d 位。" % (received, added, updated, total)
    if skipped:
        message += "（跳过 %d 条无效条目）" % skipped
    return {
        "ok": True,
        "platform": platform,
        "platform_label": label,
        "mode": mode,
        "received": received,
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "total": total,
        "platform_total": platform_total,
        "message": message,
    }


# ---------------------------------------------------------------------------
# GET view
# ---------------------------------------------------------------------------
def _entry_platform_view():
    return [
        {
            "key": p,
            "label": PLATFORM_DEFS[p]["label"],
            "count": 0,
            "new_count": 0,
            "failed_count": 0,
            "preview_supported": PLATFORM_DEFS[p]["preview_supported"],
            "preview_note": PLATFORM_DEFS[p]["preview_note"],
        }
        for p in PLATFORM_ORDER
    ]


def _entry_preview_failed(entry):
    """该收件箱条目当前是否有可重试的失败预览（仅支持自动抓取的平台）。"""
    if not isinstance(entry, dict):
        return False
    info = PLATFORM_DEFS.get(entry.get("platform"))
    if not info or not info.get("preview_supported"):
        return False
    return bool(_as_str(entry.get("preview_error")).strip())


def build_view(ctx):
    cfg = ctx.cfg
    doc = _read_inbox(cfg)
    _curated_doc, artists = _load_curated_safe(cfg)
    platform_rows = {row["key"]: row for row in _entry_platform_view()}
    entries_out = []
    # 索引以规范 id 优先；URL 键作为兜底
    by_id = {}
    by_key = {}
    for a in artists:
        if not isinstance(a, dict):
            continue
        if a.get("id"):
            by_id[str(a["id"])] = a
        pk = _profile_key(a.get("profile_url") or "")
        if pk and pk not in by_key:
            by_key[pk] = a
    for idx, e in enumerate(doc["entries"]):
        if not isinstance(e, dict):
            continue
        platform = e.get("platform")
        if platform not in PLATFORM_DEFS:
            continue
        cid = e.get("id") or ""
        entry_key = _profile_key(e.get("profile_url") or "")
        artist = by_id.get(cid)
        if artist is None and entry_key:
            artist = by_key.get(entry_key)
        in_archive = artist is not None
        info = PLATFORM_DEFS[platform]
        preview_error = _as_str(e.get("preview_error"))
        preview_failed = bool(info["preview_supported"] and preview_error.strip())
        if in_archive:
            artist_id = str(artist.get("id") or "")
            artist_name = _as_str(artist.get("name") or artist.get("nickname"))
            works = [w for w in (artist.get("representative_works") or []) if isinstance(w, dict)]
            preview_count = len(works)
            avatar = _as_str(artist.get("avatar"))
            ri = artist.get("raw_import") if isinstance(artist.get("raw_import"), dict) else {}
            last_preview = (
                _as_str(artist.get("preview_updated_at"))
                or _as_str(ri.get("preview_updated_at"))
                or _as_str(e.get("preview_updated_at"))
            )
            imported_at = _as_str(e.get("imported_at")) or _as_str(artist.get("imported_at"))
        else:
            artist_id = ""
            artist_name = ""
            preview_count = 0
            avatar = ""
            last_preview = ""
            imported_at = _as_str(e.get("imported_at"))
        row = platform_rows.get(platform)
        if row is not None:
            row["count"] += 1
            if not in_archive:
                row["new_count"] += 1
            if preview_failed:
                row["failed_count"] += 1
        entries_out.append({
            "id": cid,
            "platform": platform,
            "platform_label": info["label"],
            "user_id": _as_str(e.get("user_id")),
            "handle": _as_str(e.get("handle")),
            "name": _as_str(e.get("name")),
            "profile_url": _as_str(e.get("profile_url")),
            "avatar_url": _as_str(e.get("avatar_url")),
            "avatar": avatar,
            "bio": _as_str(e.get("bio")),
            "collected_at": _as_str(e.get("collected_at")),
            "updated_at": _as_str(e.get("updated_at")),
            "source_page": _as_str(e.get("source_page")),
            "in_archive": in_archive,
            "artist_id": artist_id,
            "artist_name": artist_name,
            "preview_count": preview_count,
            "has_preview": preview_count > 0,
            "preview_supported": info["preview_supported"],
            "preview_note": info["preview_note"],
            "preview_error": preview_error,
            "last_preview_update": last_preview,
            "imported_at": imported_at,
            "owners": [o for o in (e.get("owners") or []) if isinstance(o, str) and o],
            "_idx": idx,
            "_ts": _as_str(e.get("collected_at") or e.get("updated_at")),
            "_platform_order": PLATFORM_ORDER.index(platform),
        })
    # 未入档优先 → 采集时间倒序 → 平台顺序 → 原始顺序（稳定）
    entries_out.sort(key=lambda r: (1 if r["in_archive"] else 0, _neg_ts(r["_ts"]), r["_platform_order"], r["_idx"]))
    for r in entries_out:
        r.pop("_idx", None)
        r.pop("_ts", None)
        r.pop("_platform_order", None)
    total = len(entries_out)
    new_count = sum(1 for r in entries_out if not r["in_archive"])
    archive_count = total - new_count
    failed_count = sum(1 for r in entries_out if r["preview_supported"] and r["preview_error"].strip())
    platforms = [platform_rows[p] for p in PLATFORM_ORDER]
    updated_at = _as_str(doc.get("updated_at"))
    if not updated_at:
        stamps = [r["collected_at"] for r in entries_out if r["collected_at"]]
        updated_at = max(stamps) if stamps else ""
    return {
        "ok": True,
        "updated_at": updated_at,
        "total": total,
        "new_count": new_count,
        "archived_count": archive_count,
        "failed_count": failed_count,
        "platforms": platforms,
        "entries": entries_out,
    }


def _neg_ts(ts):
    """把 'YYYY-MM-DD HH:MM:SS' 变成可排序的负时间戳（无效→最大）。"""
    try:
        return -int(datetime.strptime(ts.strip(), "%Y-%m-%d %H:%M:%S").timestamp())
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------
def _parse_ids(body, max_count, code_prefix="invalid_ids"):
    if not isinstance(body, dict):
        raise FollowingError(400, "invalid_body", "请求体必须是 JSON 对象。")
    raw = body.get("ids")
    if raw is None and isinstance(body.get("id"), str):
        raw = [body.get("id")]
    if raw is None:
        raise FollowingError(400, "invalid_ids", "缺少 ids 数组。")
    if not isinstance(raw, list):
        raise FollowingError(400, "invalid_ids", "ids 必须是数组。")
    if not raw:
        raise FollowingError(400, "invalid_ids", "ids 不能为空。")
    if len(raw) > max_count:
        raise FollowingError(400, "too_many_ids", "一次最多处理 %d 条（当前 %d 条）。" % (max_count, len(raw)))
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, str):
            raise FollowingError(400, "invalid_ids", "ids 中每一项都必须是规范 artist id 字符串。")
        cid = item.strip()
        if parse_canonical_id(cid) is None:
            raise FollowingError(400, "invalid_ids", "ids 含非法条目标识：%s" % cid[:120])
        if cid not in seen:
            seen.add(cid)
            out.append(cid)
    return out


def _missing_entry_result(cid):
    msg = "关注收件箱中不存在该条目。"
    return {"id": cid, "status": "error", "artist_id": "", "message": msg, "error": msg}


def _exists_result(cid, artist, avatar_updated=False, message=None, avatar_ok=None, error=""):
    avatar = _as_str(artist.get("avatar")) if isinstance(artist, dict) else ""
    return {
        "id": cid,
        "status": "exists",
        "artist_id": _as_str(artist.get("id")) if isinstance(artist, dict) else "",
        "avatar_ok": bool(avatar) if avatar_ok is None else bool(avatar_ok),
        "avatar_updated": bool(avatar_updated),
        "message": message or "已在画师档案中。",
        "error": error or "",
    }


def _import_entry(ctx, cid, now=None):
    """导入单条（已持 _LOCK 亦可，RLock 可重入）；返回 result dict。"""
    cfg = ctx.cfg
    now = now or now_text()
    repo = ctx.repo
    with _LOCK:
        inbox = _read_inbox(cfg)
        idx = -1
        for i, item in enumerate(inbox["entries"]):
            if isinstance(item, dict) and item.get("id") == cid:
                idx = i
                break
        if idx < 0:
            return _missing_entry_result(cid)
        entry = inbox["entries"][idx]
        # 阶段 1：短暂读档案，决定是否需要下载头像
        with getattr(repo, "_import_lock", _LOCK):
            with getattr(repo, "_lock", _LOCK):
                doc, artists = _load_curated_for_write(cfg)
                existing = _find_artist(artists, entry)
                existing_avatar = _as_str(existing.get("avatar")) if existing else ""
                has_avatar_url = bool(entry.get("avatar_url"))
                need_download = has_avatar_url and (existing is None or not existing_avatar)
        if existing is not None and not need_download:
            return _exists_result(cid, existing, avatar_ok=bool(existing_avatar))
        avatar_rel = ""
        avatar_err = ""
        if entry.get("avatar_url"):
            dest_dir = Path(cfg.media_dir) / "imported" / cid
            avatar_rel, avatar_err = download_avatar(
                entry["avatar_url"], dest_dir, entry.get("platform") or "",
                rel_prefix="images/imported/%s" % cid,
            )
            if avatar_rel and not _image_ok(cfg, avatar_rel, min_bytes=1000):
                avatar_rel = ""
                avatar_err = "头像下载后校验失败。"
        # 阶段 2：持 repo 锁重新读（防止 url_import 并发插入），写盘
        with getattr(repo, "_import_lock", _LOCK):
            with getattr(repo, "_lock", _LOCK):
                doc, artists = _load_curated_for_write(cfg)
                existing = _find_artist(artists, entry)
                if existing is not None:
                    old_avatar = _as_str(existing.get("avatar"))
                    if avatar_rel and not old_avatar:
                        updated_artist = copy.deepcopy(existing)
                        updated_artist["avatar"] = avatar_rel
                        updated_artist["last_updated"] = now
                        new_artists = _replace_artist(artists, updated_artist)
                        new_doc = _new_doc_wrapper(doc, new_artists, now)
                        mirror_doc = _mirror_for_existing_artist(cfg, updated_artist, now)
                        _commit_archives(cfg, new_doc, mirror_doc)
                        self_entry = inbox["entries"][idx]
                        if not self_entry.get("imported_at"):
                            self_entry["imported_at"] = now
                        self_entry["updated_at"] = now
                        inbox["updated_at"] = now
                        _write_inbox(cfg, inbox)
                        return _exists_result(
                            cid, updated_artist, avatar_updated=True, avatar_ok=True,
                            message="已在画师档案中（已补头像）。",
                        )
                    # 竞态下档案已被其它路径建立：不再覆盖；未采用的下载文件清理掉
                    if avatar_rel and old_avatar:
                        try:
                            p = _image_file(cfg, avatar_rel)
                            if p is not None:
                                p.unlink()
                        except OSError:
                            pass
                    return _exists_result(
                        cid, existing, avatar_ok=bool(old_avatar),
                        error=("" if old_avatar else (avatar_err or "")),
                        message=("已在画师档案中。" if old_avatar else "已在画师档案中（头像下载失败）。"),
                    )
                new_artist = _build_archive(entry, idx, now, avatar_rel)
                new_artists = list(artists) + [new_artist]
                new_doc = _new_doc_wrapper(doc, new_artists, now)
                mirror_doc = _mirror_for_new_artist(cfg, new_artist, now)
                _commit_archives(cfg, new_doc, mirror_doc)
                # 写回 inbox（imported_at / 清理 preview_error）
                self_entry = inbox["entries"][idx]
                self_entry["imported_at"] = now
                self_entry["preview_updated_at"] = self_entry.get("preview_updated_at") or ""
                self_entry["preview_error"] = ""
                self_entry["updated_at"] = now
                inbox["updated_at"] = now
                _write_inbox(cfg, inbox)
        avatar_ok = bool(avatar_rel)
        if avatar_ok:
            message = "已加入档案（含头像）。"
            warning = ""
        elif entry.get("avatar_url"):
            message = "已加入档案（头像下载失败：%s）。" % (avatar_err or "未知原因")
            warning = avatar_err or "头像下载失败。"
        else:
            message = "已加入档案（未提供可用头像链接，使用占位图）。"
            warning = "未提供可用头像链接。"
        return {
            "id": cid,
            "status": "imported",
            "artist_id": cid,
            "avatar_ok": avatar_ok,
            "avatar_updated": avatar_ok,
            "message": message,
            "warning": warning,
            "error": "",
        }


def handle_import(ctx, body):
    ids = _parse_ids(body, MAX_IMPORT_IDS)
    results = []
    imported = exists = errors = 0
    for cid in ids:
        try:
            res = _import_entry(ctx, cid)
        except FollowingError as exc:
            res = {"id": cid, "status": "error", "artist_id": "", "message": exc.message, "error": exc.message}
        except Exception as exc:  # noqa: BLE001
            msg = "加入档案失败：%s" % _short(exc)
            res = {"id": cid, "status": "error", "artist_id": "", "message": msg, "error": msg}
        results.append(res)
        status = res.get("status")
        if status == "imported":
            imported += 1
        elif status == "exists":
            exists += 1
        else:
            errors += 1
    message = "新增 %d 位，已在档案 %d 位。" % (imported, exists)
    if errors:
        message += "失败 %d 位。" % errors
    return {
        "ok": True,
        "imported": imported,
        "exists": exists,
        "errors": errors,
        "results": results,
        "message": message,
    }


# ---------------------------------------------------------------------------
# refresh（抓取）
# ---------------------------------------------------------------------------
def _existing_stats(artist):
    st = artist.get("stats") if isinstance(artist.get("stats"), dict) else {}
    return {
        "followers": _to_int(st.get("followers"), 0),
        "following": _to_int(st.get("following"), 0),
        "likes_collects": _to_int(st.get("likes_collects"), 0),
        "posted": _to_int(st.get("posted"), 0),
    }


def _safe_mode_from_ctx(ctx):
    """读取当前设置的 safe_mode：ctx.settings（SettingsStore 或 dict）优先，其次 ctx.repo.settings。

    设置不可用/缺少该键时默认 False（与 data/settings.json 的口径一致），不硬编码 True。
    """
    settings = getattr(ctx, "settings", None)
    if settings is None:
        repo = getattr(ctx, "repo", None)
        if repo is not None:
            settings = repo.get("settings") if isinstance(repo, Mapping) else getattr(repo, "settings", None)
    if settings is None:
        return False
    data = settings
    if not isinstance(data, Mapping):
        getter = getattr(data, "get", None)
        if callable(getter):
            try:
                data = getter()
            except Exception:  # noqa: BLE001 - 读取设置失败按关闭处理，不阻断刷新
                return False
    if isinstance(data, Mapping):
        return bool(data.get("safe_mode", False))
    return bool(getattr(data, "safe_mode", False))


def _refresh_importers(ctx, artist, entry):
    """pixiv/twitter：importers.fetch_profile；返回 updates。"""
    if url_importers is None:
        raise RefreshFailure("导入抓取模块不可用（app/importers.py 无法加载）。")
    profile_url = entry.get("profile_url") or artist.get("profile_url") or ""
    try:
        target = url_importers.parse_target(profile_url)
    except Exception as exc:  # noqa: BLE001
        raise RefreshFailure("主页链接无法解析：%s" % _short(exc, 120))
    if not isinstance(target, dict) or target.get("platform") not in ("pixiv", "twitter"):
        raise RefreshFailure("主页链接不是受支持的 Pixiv/Twitter 主页。")
    try:
        raw, _info = url_importers.fetch_profile(
            target, Path(ctx.cfg.media_dir), safe_mode=_safe_mode_from_ctx(ctx)
        )
    except Exception as exc:  # noqa: BLE001
        raise RefreshFailure("抓取预览失败：%s" % _short(exc, 160))
    if not isinstance(raw, dict):
        raise RefreshFailure("抓取返回数据格式无效。")
    raw_works = raw.get("representative_works") if isinstance(raw.get("representative_works"), list) else []
    works = _usable_works(ctx.cfg, raw_works, limit=6, default_source=entry.get("platform") or artist.get("platform") or "")
    if not works:
        raise RefreshFailure("未取得可用预览图（返回 0 张有效图片）。")
    updates = {"works": works, "avatar": "", "stats": None, "bio": ""}
    raw_avatar = _norm_image_ref(raw.get("avatar") or "")
    if raw_avatar and _image_ok(ctx.cfg, raw_avatar, min_bytes=1000):
        updates["avatar"] = raw_avatar
    raw_stats = raw.get("stats") if isinstance(raw.get("stats"), dict) else None
    if raw_stats is not None:
        merged = _existing_stats(artist)
        # fetch_profile 返回四键齐全；逐键同步（包含 0）
        for key in ("followers", "following", "likes_collects", "posted"):
            if key in raw_stats:
                merged[key] = _to_int(raw_stats.get(key), 0)
        updates["stats"] = merged
    raw_bio = _clean_text(raw.get("bio"), BIO_MAX)
    if raw_bio:
        updates["bio"] = raw_bio
    return updates


def _refresh_crawler(ctx, artist, entry):
    """artstation/bilibili/mihuashi/weibo：crawler_sites_*.crawl_*；返回 updates。"""
    platform = entry.get("platform") or artist.get("platform") or ""
    if platform in ("artstation", "bilibili"):
        module = art_bili
    elif platform in ("mihuashi", "weibo"):
        module = mihua_weibo
    else:
        raise RefreshFailure("该平台不支持自动抓取预览（%s）。" % platform)
    fn_name = "crawl_" + platform
    crawler = getattr(module, fn_name, None) if module is not None else None
    if not callable(crawler):
        raise RefreshFailure("抓取模块不可用（%s 未加载）。" % fn_name)
    artist_id = str(artist.get("id") or entry.get("id") or "")
    profile_url = entry.get("profile_url") or artist.get("profile_url") or ""
    try:
        result = crawler(
            None,
            [profile_url],
            artist_id,
            Path(ctx.cfg.media_dir),
            safe_mode=_safe_mode_from_ctx(ctx),
            limit=6,
            reporter=None,
        )
    except Exception as exc:  # noqa: BLE001
        raise RefreshFailure("抓取预览失败：%s" % _short(exc, 160))
    raw_works = []
    errors_note = ""
    note = ""
    if isinstance(result, tuple) and len(result) >= 3:
        raw_works = result[0] if isinstance(result[0], list) else []
        errs = result[1] if isinstance(result[1], list) else []
        note = result[2] if isinstance(result[2], str) else ""
        errors_note = "；".join(str(x) for x in errs[:2]) if errs else ""
    elif isinstance(result, list):
        raw_works = result
    else:
        raise RefreshFailure("抓取返回数据格式无效。")
    works = _usable_works(ctx.cfg, raw_works, limit=6, default_source=platform)
    if not works:
        detail = _short(note or errors_note, 160)
        raise RefreshFailure("未取得可用预览图（0 张有效图片）" + ("：%s" % detail if detail else "。"))
    updates = {"works": works, "avatar": "", "stats": None, "bio": ""}
    # 仅原头像为空且条目有 avatar_url 时下载
    if not _as_str(artist.get("avatar")) and entry.get("avatar_url"):
        dest_dir = Path(ctx.cfg.media_dir) / "imported" / str(artist.get("id") or entry.get("id"))
        rel, _err = download_avatar(
            entry["avatar_url"], dest_dir, platform,
            rel_prefix="images/imported/%s" % (artist.get("id") or entry.get("id")),
        )
        if rel and _image_ok(ctx.cfg, rel):
            updates["avatar"] = rel
    return updates


def _refresh_platform(ctx, artist, entry, *, allow_private_avatar=None):
    """按平台抓取；返回 {"works": [...], "avatar": rel|"", "stats": dict|None, "bio": str}。

    失败抛 RefreshFailure；xiaohongshu 返回 {"skipped": True, "message": XHS_NOTE}。
    allow_private_avatar 仅透传给头像下载的测试钩子（生产不传）。
    """
    platform = entry.get("platform") or artist.get("platform") or ""
    if platform == "xiaohongshu":
        return {"skipped": True, "message": XHS_NOTE}
    if platform in ("pixiv", "twitter"):
        return _refresh_importers(ctx, artist, entry)
    return _refresh_crawler(ctx, artist, entry)


def _record_preview_error(ctx, cid, msg):
    """把 preview_error 写入 inbox；失败不掩盖主错误。"""
    cfg = ctx.cfg
    try:
        with _LOCK:
            inbox = _read_inbox(cfg)
            found = False
            for item in inbox["entries"]:
                if isinstance(item, dict) and item.get("id") == cid:
                    item["preview_error"] = _short(msg, 300)
                    item["updated_at"] = now_text()
                    found = True
                    break
            if found:
                inbox["updated_at"] = now_text()
                _write_inbox(cfg, inbox)
    except Exception:  # noqa: BLE001
        pass


def _apply_refresh(ctx, cid, updates, now, was_new=False):
    """把抓取结果应用到档案+镜像+inbox；返回 (artist, avatar_updated)。"""
    cfg = ctx.cfg
    repo = ctx.repo
    with _LOCK:
        inbox = _read_inbox(cfg)
        entry = None
        for item in inbox["entries"]:
            if isinstance(item, dict) and item.get("id") == cid:
                entry = item
                break
        if entry is None:
            raise RefreshFailure("关注收件箱中不存在该条目。")
        with getattr(repo, "_import_lock", _LOCK):
            with getattr(repo, "_lock", _LOCK):
                doc, artists = _load_curated_for_write(cfg)
                pos = -1
                artist = None
                for i, a in enumerate(artists):
                    if isinstance(a, dict) and str(a.get("id") or "") == cid:
                        pos = i
                        artist = a
                        break
                if artist is None:
                    matched = _find_artist(artists, entry)
                    if matched is not None:
                        artist = matched
                        pos = artists.index(matched)
                if artist is None or pos < 0:
                    raise RefreshFailure("画师档案中找不到对应条目，无法更新预览。")
                updated_artist = copy.deepcopy(artist)
                old_avatar = _as_str(artist.get("avatar"))
                new_works = updates.get("works") if isinstance(updates.get("works"), list) else None
                if new_works is not None:
                    updated_artist["representative_works"] = new_works[:6]
                new_avatar = _norm_image_ref(updates.get("avatar") or "")
                avatar_updated = False
                if new_avatar and _image_ok(cfg, new_avatar, min_bytes=1000) and new_avatar != old_avatar:
                    # pixiv/twitter 返回的新头像允许替换；crawler 只在原为空时传入
                    updated_artist["avatar"] = new_avatar
                    avatar_updated = True
                if isinstance(updates.get("stats"), dict):
                    st = _existing_stats(updated_artist)
                    for key in ("followers", "following", "likes_collects", "posted"):
                        if key in updates["stats"]:
                            st[key] = _to_int(updates["stats"][key], 0)
                    updated_artist["stats"] = st
                new_bio = _clean_text(updates.get("bio"), BIO_MAX)
                if new_bio:
                    updated_artist["bio"] = new_bio
                updated_artist["preview_updated_at"] = now
                ri = copy.deepcopy(updated_artist.get("raw_import") or {}) if isinstance(updated_artist.get("raw_import"), dict) else {}
                ri["preview_updated_at"] = now
                updated_artist["raw_import"] = ri
                updated_artist["last_updated"] = now
                new_artists = list(artists)
                new_artists[pos] = updated_artist
                new_doc = _new_doc_wrapper(doc, new_artists, now)
                mirror_doc = _mirror_for_existing_artist(cfg, updated_artist, now)
                _commit_archives(cfg, new_doc, mirror_doc)
                # inbox 同步
                entry["preview_error"] = ""
                entry["preview_updated_at"] = now
                if not entry.get("imported_at"):
                    entry["imported_at"] = now
                entry["updated_at"] = now
                inbox["updated_at"] = now
                _write_inbox(cfg, inbox)
                return updated_artist, avatar_updated


def _refresh_failure_result(cid, artist_id, preview_count, message, avatar_updated=False):
    return {
        "id": cid,
        "status": "error",
        "artist_id": artist_id or "",
        "preview_count": int(preview_count or 0),
        "avatar_updated": bool(avatar_updated),
        "message": message,
        "error": message,
    }


def refresh_entry(ctx, entry, *, allow_private_avatar=None):
    """抓取并应用单条条目的预览更新；返回 result dict（不抛单条业务失败）。"""
    cfg = ctx.cfg
    cid = entry["id"]
    platform = entry.get("platform")
    # 只刷新仍在关注收件箱里的条目；remove 后档案仍保留，但不再自动刷新/重建。
    inbox_doc = _read_inbox(cfg)
    in_inbox = any(isinstance(it, dict) and it.get("id") == cid for it in inbox_doc.get("entries") or [])
    if not in_inbox:
        _exists, artists = _load_curated_safe(cfg)
        existing = _find_artist(artists, entry)
        existing_id = _as_str(existing.get("id")) if isinstance(existing, dict) else ""
        existing_works = len([w for w in (existing.get("representative_works") or []) if isinstance(w, dict)]) if existing else 0
        msg = "关注收件箱中不存在该条目。"
        return _refresh_failure_result(cid, existing_id, existing_works, msg)
    if platform == "xiaohongshu":
        _exists, artists = _load_curated_safe(cfg)
        artist = _find_artist(artists, entry)
        prev = len([w for w in (artist.get("representative_works") or []) if isinstance(w, dict)]) if artist else 0
        return {
            "id": cid,
            "status": "skipped",
            "artist_id": _as_str(artist.get("id")) if artist else "",
            "preview_count": prev,
            "avatar_updated": False,
            "message": XHS_NOTE,
            "error": "",
        }
    # 未建档：先按 import 建档（含头像下载）
    imported_now = False
    _exists, artists = _load_curated_safe(cfg)
    artist = _find_artist(artists, entry)
    import_info = None
    if artist is None:
        import_info = _import_entry(ctx, cid)
        if import_info.get("status") == "error":
            msg = import_info.get("message") or "建档失败。"
            return _refresh_failure_result(cid, "", 0, msg)
        imported_now = import_info.get("status") == "imported"
        _exists, artists = _load_curated_safe(cfg)
        artist = _find_artist(artists, entry)
        if artist is None:
            msg = "建档后未能读取到画师档案。"
            return _refresh_failure_result(cid, "", 0, msg)
    artist_id = str(artist.get("id") or cid)
    old_works = len([w for w in (artist.get("representative_works") or []) if isinstance(w, dict)])
    old_avatar = _as_str(artist.get("avatar"))
    try:
        updates = _refresh_platform(ctx, artist, entry, allow_private_avatar=allow_private_avatar)
    except RefreshFailure as exc:
        msg = str(exc) or "更新预览失败。"
        _record_preview_error(ctx, cid, msg)
        return _refresh_failure_result(cid, artist_id, old_works, msg)
    except Exception as exc:  # noqa: BLE001
        msg = "更新预览失败：%s" % _short(exc, 160)
        _record_preview_error(ctx, cid, msg)
        return _refresh_failure_result(cid, artist_id, old_works, msg)
    if isinstance(updates, dict) and updates.get("skipped"):
        return {
            "id": cid,
            "status": "skipped",
            "artist_id": artist_id,
            "preview_count": old_works,
            "avatar_updated": False,
            "message": updates.get("message") or XHS_NOTE,
            "error": "",
        }
    try:
        updated_artist, avatar_updated = _apply_refresh(ctx, cid, updates or {}, now_text(), was_new=imported_now)
    except FollowingError as exc:
        # 档案/镜像写盘失败：_commit_archives 已回滚旧文件；本条按失败返回（保留旧预览），不拖垮整批。
        msg = exc.message or "更新预览失败（写入档案失败）。"
        _record_preview_error(ctx, cid, msg)
        return _refresh_failure_result(cid, artist_id, old_works, msg)
    except RefreshFailure as exc:
        msg = str(exc) or "更新预览失败。"
        _record_preview_error(ctx, cid, msg)
        return _refresh_failure_result(cid, artist_id, old_works, msg)
    except Exception as exc:  # noqa: BLE001
        msg = "更新预览失败：%s" % _short(exc, 160)
        _record_preview_error(ctx, cid, msg)
        return _refresh_failure_result(cid, artist_id, old_works, msg)
    new_count = len([w for w in (updated_artist.get("representative_works") or []) if isinstance(w, dict)])
    if import_info is not None and import_info.get("status") == "imported":
        avatar_updated = bool(avatar_updated or import_info.get("avatar_ok"))
    status = "imported_updated" if imported_now else "updated"
    message = "已更新 %d 张预览图。" % new_count
    if status == "imported_updated":
        message = "已加入档案并更新 %d 张预览图。" % new_count
    return {
        "id": cid,
        "status": status,
        "artist_id": str(updated_artist.get("id") or artist_id),
        "preview_count": new_count,
        "avatar_updated": bool(avatar_updated),
        "message": message,
        "error": "",
    }

_NO_FAILED_PREVIEW_MESSAGE = "当前没有抓取失败的画师预览需要重试。"


def _flag_true(value):
    """解析 failed / only_failed 布尔标记（兼容 true / 1 / 'true'）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def _failed_preview_ids(ctx):
    """返回当前可重试的失败预览条目 id（收件箱顺序；只含支持预览且 preview_error 非空的条目）。"""
    with _LOCK:
        doc = _read_inbox(ctx.cfg)
        out = []
        seen = set()
        for item in doc["entries"]:
            if not _entry_preview_failed(item):
                continue
            cid = _as_str(item.get("id"))
            if not cid or parse_canonical_id(cid) is None or cid in seen:
                continue
            seen.add(cid)
            out.append(cid)
        return out


def handle_refresh(ctx, body):
    if not isinstance(body, dict):
        raise FollowingError(400, "invalid_body", "请求体必须是 JSON 对象。")
    # 选中规则：显式 ids（含单数 id）优先；否则 failed/only_failed=true 只选当前失败的
    # 可自动预览条目；两者都没有时沿用原来的 invalid_ids 校验。空 ids 数组 + failed=true
    # 视作未提供 ids，方便前端统一传 {ids: [], failed: true}。
    raw_ids = body.get("ids")
    if raw_ids is None and body.get("id") is not None:
        raw_ids = [body.get("id")]
    if isinstance(raw_ids, list) and not raw_ids:
        raw_ids = None
    failed_requested = _flag_true(body.get("failed")) or _flag_true(body.get("only_failed"))
    if raw_ids is not None:
        ids = _parse_ids({"ids": raw_ids}, MAX_REFRESH_IDS)
        mode = "ids"
    elif failed_requested:
        ids = []
        mode = "failed"
    else:
        ids = _parse_ids(body, MAX_REFRESH_IDS)
        mode = "ids"
    results = []
    updated = errors = skipped = 0
    with _REFRESH_LOCK:
        if mode == "failed":
            # 在刷新锁内取快照：等前一批刷新结束后再选，避免选中刚成功的条目。
            ids = _failed_preview_ids(ctx)
            if not ids:
                return {
                    "ok": True,
                    "selected": 0,
                    "mode": "failed",
                    "updated": 0,
                    "errors": 0,
                    "skipped": 0,
                    "results": [],
                    "message": _NO_FAILED_PREVIEW_MESSAGE,
                }
        for cid in ids:
            try:
                res = refresh_entry(ctx, _entry_for_refresh(ctx, cid))
            except FollowingError:
                raise
            except Exception as exc:  # noqa: BLE001
                msg = "更新预览失败：%s" % _short(exc, 160)
                res = _refresh_failure_result(cid, "", 0, msg)
            results.append(res)
            status = res.get("status")
            if status in ("updated", "imported_updated"):
                updated += 1
            elif status == "skipped":
                skipped += 1
            else:
                errors += 1
    message = "已更新 %d 位画师的预览图。" % updated
    if skipped:
        message += "跳过 %d 位（小红书不自动抓取）。" % skipped
    if errors:
        message += "失败 %d 位。" % errors
    return {
        "ok": True,
        "selected": len(ids),
        "mode": mode,
        "updated": updated,
        "errors": errors,
        "skipped": skipped,
        "results": results,
        "message": message,
    }


def _entry_for_refresh(ctx, cid):
    """取 inbox 条目快照；不存在时返回最小占位（refresh_entry 会处理 xhs 外的缺失）。"""
    inbox = _read_inbox(ctx.cfg)
    for item in inbox["entries"]:
        if isinstance(item, dict) and item.get("id") == cid:
            return copy.deepcopy(item)
    return {"id": cid, "platform": "", "profile_url": "", "avatar_url": "", "name": cid, "bio": "", "handle": "", "user_id": ""}


# ---------------------------------------------------------------------------
# remove
# ---------------------------------------------------------------------------
def handle_remove(ctx, body):
    ids = _parse_ids(body, MAX_REMOVE_IDS)
    wanted = set(ids)
    removed_ids = []
    with _LOCK:
        doc = _read_inbox(ctx.cfg)
        kept = []
        for item in doc["entries"]:
            if isinstance(item, dict) and item.get("id") in wanted:
                removed_ids.append(item.get("id"))
            else:
                kept.append(item)
        removed = len(removed_ids)
        if removed:
            doc["entries"] = kept
            doc["updated_at"] = now_text()
            _write_inbox(ctx.cfg, doc)
    if removed:
        message = "已从关注列表移除 %d 条记录（画师档案与图片保留）。" % removed
    else:
        message = "关注列表中没有这些记录。"
    return {
        "ok": True,
        "removed": removed,
        "removed_ids": removed_ids,
        "message": message,
    }


# ---------------------------------------------------------------------------
# 路由入口
# ---------------------------------------------------------------------------
def _dispatch(ctx, handler, api, method):
    if not api:
        if method not in ("GET", "HEAD"):
            raise FollowingError(405, "method_not_allowed", "该接口仅支持 GET。", headers={"Allow": "GET, HEAD"})
        handler._send_json(200, build_view(ctx))
        return
    if len(api) != 1:
        raise FollowingError(404, "not_found", "接口不存在：/api/following/%s" % "/".join(api))
    action = api[0]
    routes = {"collect": collect, "import": handle_import, "refresh": handle_refresh, "remove": handle_remove}
    fn = routes.get(action)
    if fn is None:
        raise FollowingError(404, "not_found", "接口不存在：/api/following/%s" % action)
    if method != "POST":
        raise FollowingError(405, "method_not_allowed", "该接口仅支持 POST。", headers={"Allow": "POST"})
    body = handler._read_json_body()
    payload = fn(ctx, body)
    handler._send_json(200, payload)


def handle_api(ctx, handler, api, method, error_cls=None):
    """server._dispatch_api 分派入口；把 FollowingError 转成注入的 ApiError。"""
    target_cls = error_cls or FollowingError
    try:
        _dispatch(ctx, handler, api, method)
    except FollowingError as exc:
        if target_cls is FollowingError:
            raise
        raise target_cls(exc.status, exc.code, exc.message, extra=exc.extra, headers=exc.headers) from None
