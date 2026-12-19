# -*- coding: utf-8 -*-
"""画师主页链接导入：Pixiv / Twitter(X)。

只依赖公开页面与公开接口，不使用浏览器 cookie / 关注列表。
调用方（app/server.py）负责去重、落盘与 Eagle 同步。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

try:  # requests 在运行时才真正需要，方便 server 在缺少依赖时仍能启动并给出中文提示
    import requests
except Exception:  # pragma: no cover
    requests = None

try:  # server.py 通常把 app/ 加入 sys.path 后 `import importers`；包方式导入走兜底
    import crawler_auth as _crawler_auth
except ImportError:  # pragma: no cover - 取决于启动方式
    from app import crawler_auth as _crawler_auth

try:  # task-55：全站最小请求间隔
    import crawl_policy as _crawl_policy
except ImportError:  # pragma: no cover - 包方式导入
    from app import crawl_policy as _crawl_policy

try:  # task-57：Chrome 登录态采集桥（未连接时回退旧直连）
    import chrome_bridge as _chrome_bridge
except ImportError:  # pragma: no cover - 包方式导入
    try:
        from app import chrome_bridge as _chrome_bridge
    except Exception:
        _chrome_bridge = None
except Exception:  # pragma: no cover
    _chrome_bridge = None

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)
BASE_HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}
JSON_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.pixiv.net/",
}

MAX_IMAGE_BYTES = 25 * 1024 * 1024

_IMPORTERS_ROOT = Path(__file__).resolve().parent.parent
_SETTINGS_FILE = _IMPORTERS_ROOT / "data" / "settings.json"

# 主标签（竖排分类）。顺序即 UI 中默认展示顺序。
MAIN_TAG_ORDER = ["插画师", "穿搭", "Coser", "娃圈", "游戏/资讯", "未分类"]
MAIN_TAG_ALIASES = {
    "插画师": "插画师", "插画": "插画师", "画师": "插画师", "画家": "插画师",
    "artist": "插画师", "illustrator": "插画师", "插畫師": "插画师",
    "穿搭": "穿搭", "时尚": "穿搭", "搭配": "穿搭", "outfit": "穿搭", "fashion": "穿搭",
    "coser": "Coser", "cos": "Coser", "cosplay": "Coser", "角色扮演": "Coser",
    "娃圈": "娃圈", "bjd": "娃圈", "doll": "娃圈", "手办": "娃圈", "潮玩": "娃圈",
    "游戏/资讯": "游戏/资讯", "游戏资讯": "游戏/资讯", "游戏": "游戏/资讯",
    "资讯": "游戏/资讯", "game": "游戏/资讯", "game/news": "游戏/资讯", "game news": "游戏/资讯",
    "未分类": "未分类", "其他": "未分类", "other": "未分类", "uncategorized": "未分类",
}

# 细分类目（style_tags）。顺序即抽屉编辑中的预设顺序。
STYLE_TAG_PRESETS = [
    "厚涂", "日系", "赛璐璐", "写实", "立绘", "插画", "手绘", "国风", "同人", "原创",
    "兽耳", "可爱", "清新", "治愈", "暗黑", "甜美", "复古", "极简", "水彩", "幻想",
    "角色插画", "游戏插画", "漫画", "3D", "AI辅助", "潮流", "穿搭", "Coser", "摄影",
    "校园", "科幻", "像素", "日常", "生活", "美妆", "手作", "娃圈", "资讯", "风景",
    "设计", "氛围感", "元气", "通勤", "甜辣", "森系", "古早", "冷感", "旅行", "装饰",
    "文艺", "唯美", "写意", "综合材料", "精致", "时髦", "混搭", "轻松", "整活", "还原",
    "多变", "甜酷", "帅气", "清冷", "童话", "简约", "日杂", "BJD", "娃圈资讯",
    "3D换装", "VTuber", "拟人", "娱乐", "摄影", "生活记录", "壁纸", "插画师",
]

_STYLE_RULES = [
    ("厚涂", ["厚涂", "厚塗り", "厚涂风", "半厚涂", "thick paint"]),
    ("赛璐璐", ["赛璐璐", "赛璐", "cel shading", "赛璐璐风"]),
    ("写实", ["写实", "写実", "realistic", "超写实"]),
    ("立绘", ["立绘", "立ち絵", "立繪", "角色立绘"]),
    ("水彩", ["水彩", "watercolor", "水彩画"]),
    ("手绘", ["手绘", "手描き", "素描", "速写", "马克笔", "彩铅"]),
    ("国风", ["国风", "古风", "汉服", "中式", "国潮", "古装"]),
    ("同人", ["同人", "fanart", "fan art", "二次创作"]),
    ("原创", ["原创", "original", "oc", "自设", "原创角色"]),
    ("兽耳", ["兽耳", "ケモミミ", "kemonomimi", "猫耳", "狐耳", "犬耳", "兔耳", "狼耳", "兽人"]),
    ("可爱", ["可爱", "かわいい", "kawaii", "cute", "萌系", "软萌"]),
    ("清新", ["清新", "清爽", "小清新", "清透"]),
    ("治愈", ["治愈", "癒し", "治愈系", "温暖"]),
    ("暗黑", ["暗黑", "黑暗", "ダーク", "dark", "哥特", "gothic", "病娇"]),
    ("甜美", ["甜美", "甜系", "少女感", "粉嫩"]),
    ("复古", ["复古", "レトロ", "retro", "vintage", "古早", "怀旧"]),
    ("极简", ["极简", "简约", "minimal", "性冷淡"]),
    ("幻想", ["幻想", "fantasy", "奇幻", "魔法", "异世界", "西幻"]),
    ("游戏插画", ["游戏插画", "游戏原画", "game art", "游戏美术"]),
    ("角色插画", ["角色插画", "角色设计", "角色设定", "人设"]),
    ("漫画", ["漫画", "manga", "条漫", "四格"]),
    ("3D", ["3d", "3D", "建模", "blender", "c4d", "渲染"]),
    ("AI辅助", ["ai辅助", "ai生成", "ai绘画", "ai绘图", "aigc", "ai art", "stablediffusion"]),
    ("潮流", ["潮流", "潮酷", "街头", "street", "潮牌"]),
    ("穿搭", ["穿搭", "搭配", "ootd", "时尚", "服装", "街拍", "变装"]),
    ("Coser", ["coser", "cosplay", "角色扮演", "cos服", "cos妆"]),
    ("摄影", ["摄影", "photo", "胶片", "相机"]),
    ("校园", ["校园", "制服", "校服", "学院", "学园"]),
    ("科幻", ["科幻", "机甲", "赛博", "cyber", "sci-fi", "未来"]),
    ("像素", ["像素", "pixel"]),
    ("日常", ["日常", "日常记录", "碎片", "生活记录", "plog"]),
    ("生活", ["生活", "vlog", "记录", "分享"]),
    ("美妆", ["美妆", "妆容", "口红", "眼妆", "护肤", "化妆"]),
    ("手作", ["手作", "手工", "diy", "制作", "开箱"]),
    ("娃圈", ["bjd", "娃圈", "娃衣", "棉花娃娃", "手办", "盲盒", "潮玩", "ob11", "粘土人"]),
    ("资讯", ["资讯", "情报", "攻略", "上新", "尾款", "开妆", "播报", "测评", "汇总"]),
    ("风景", ["风景", "景色", "风光", "旅行", "旅拍", "城市"]),
    ("设计", ["设计", "平面", "字体", "排版", "海报", "ui设计", "ui 设计"]),
    ("氛围感", ["氛围感", "氛围", "光影", "电影感"]),
    ("元气", ["元气", "活力", "阳光"]),
    ("通勤", ["通勤", "职场", "上班"]),
    ("甜辣", ["甜辣", "辣妹", "甜酷"]),
    ("森系", ["森系", "森林", "自然"]),
    ("古早", ["古早", "千禧", "y2k"]),
    ("冷感", ["冷感", "清冷", "疏离"]),
    ("旅行", ["旅行", "旅游", "度假"]),
    ("文艺", ["文艺", "诗意", "文学"]),
    ("唯美", ["唯美", "梦幻", "浪漫"]),
    ("写意", ["写意", "写生", "油画", "表现"]),
    ("BJD", ["bjd"]),
    ("娃圈资讯", ["娃圈资讯", "上新资讯", "开妆播报"]),
    ("3D换装", ["3d换装", "换装"]),
    ("VTuber", ["vtuber", "虚拟主播", "虚拟偶像"]),
    ("拟人", ["拟人", "拟人化"]),
    ("日系", ["日系", "日式", "二次元", "anime", "アニメ", "日系插画", "日本画"]),
    ("插画", ["插画", "イラスト", "illustration", "原画", "插畫", "约稿", "画画", "绘画"]),
]

# 预览图过滤词（仅用于 Pixiv 公开作品；宁缺毋滥，避免再次出现 R18/敏感预览）
_SENSITIVE_WORDS = [
    "r-18", "r18", "r-18g", "r18g", "r-15", "r15", "成人", "色情", "涩图", "瑟图",
    "ロリ", "loli", "child", "幼女", "幼児", "shota", "ショタ", "正太",
    "rape", "レイプ", "強姦", "强奸", "輪姦", "轮奸", "陵辱", "凌辱", "調教", "调教",
    "奴隷", "奴隶", "監禁", "监禁", "近親", "近亲", "インセスト", "寝取られ", "ntr",
    "guro", "グロ", "猟奇", "猎奇", "触手", "触手", "排泄", "スカトロ", "孕ませ", "妊娠",
    "売春", "援交", "梅毒", "暴行", "暴力", "虐待", "asmr", "fetish", "nsfw", "porn",
    "おっぱい", "乳首", "裸", "全裸", "半裸", "無修正", "无修正", "中出", "性交", "セックス",
]


class ImportFailure(Exception):
    """可直接映射为 API 错误的中文导入失败。"""

    def __init__(self, code, message, status=422, extra=None):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.status = int(status)
        self.extra = dict(extra or {})


def _need_requests():
    if requests is None:
        raise ImportFailure(
            "missing_dependency",
            "导入功能需要 Python 依赖 requests，请先执行 pip install -r requirements.txt。",
            status=503,
        )


def parse_target(url):
    """解析主页链接，返回 {platform, platform_label, key, artist_id, profile_url}。"""
    text = (url or "").strip()
    if not text:
        raise ImportFailure("empty_url", "请输入画师主页链接。", status=400)
    if len(text) > 600:
        raise ImportFailure("invalid_url", "链接过长，请检查后重试。", status=400)
    # 允许直接输入 @username（Twitter/X）
    if re.fullmatch(r"@[A-Za-z0-9_]{1,15}", text):
        handle = text[1:]
        return {
            "platform": "twitter",
            "platform_label": "Twitter/X",
            "key": handle,
            "artist_id": "twitter_%s" % handle.lower(),
            "profile_url": "https://x.com/%s" % handle,
        }
    if text.startswith("//"):
        text = "https:" + text
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = "https://" + text
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        raise ImportFailure("invalid_url", "链接格式无效，请粘贴完整的画师主页链接。", status=400)
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = urllib.parse.unquote(parts.path or "")
    query = parts.query or ""

    if host == "pixiv.net" or host.endswith(".pixiv.net"):
        match = re.search(r"/(?:en/)?(?:users|u)/(\d+)", path)
        if not match:
            match = re.search(r"(?:^|&)id=(\d+)", query)
        if not match:
            raise ImportFailure(
                "invalid_url",
                "请粘贴 Pixiv 用户主页链接，形如 https://www.pixiv.net/users/12345678。",
                status=400,
            )
        uid = match.group(1)
        return {
            "platform": "pixiv",
            "platform_label": "Pixiv",
            "key": uid,
            "artist_id": "pixiv_%s" % uid,
            "profile_url": "https://www.pixiv.net/users/%s" % uid,
        }

    if host == "xiaohongshu.com" or host.endswith(".xiaohongshu.com") or host == "xhslink.com" or host.endswith(".xhslink.com"):
        raise ImportFailure(
            "unsupported_url",
            "小红书抓取已停用（避免账号异常）。目前支持 Pixiv 与 Twitter/X 的主页链接。",
            status=422,
        )

    if host in ("x.com", "twitter.com") or host.endswith(".x.com") or host.endswith(".twitter.com"):
        segments = [seg for seg in path.split("/") if seg]
        if not segments:
            raise ImportFailure(
                "invalid_url",
                "请粘贴 X/Twitter 账号主页链接，形如 https://x.com/AimeeSN7。",
                status=400,
            )
        first = segments[0].strip()
        if first.startswith("@"):
            first = first[1:]
        if len(segments) >= 2 and segments[1].lower() in ("status", "statuses"):
            raise ImportFailure(
                "invalid_url",
                "请粘贴 X/Twitter 账号主页链接，而不是单条推文链接。",
                status=400,
            )
        if first.lower() in (
            "home", "intent", "share", "i", "search", "explore", "notifications",
            "settings", "login", "signup", "messages", "hashtag", "lists",
            "communities", "bookmarks", "premium", "tos", "privacy", "download",
            "jobs", "about", "help", "en", "zh", "ja",
        ):
            raise ImportFailure(
                "invalid_url",
                "请粘贴 X/Twitter 账号主页链接，形如 https://x.com/AimeeSN7。",
                status=400,
            )
        if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", first):
            raise ImportFailure(
                "invalid_url",
                "X/Twitter 用户名只能包含字母、数字和下划线，长度 1–15 位。请检查主页链接。",
                status=400,
            )
        handle = first
        return {
            "platform": "twitter",
            "platform_label": "Twitter/X",
            "key": handle,
            "artist_id": "twitter_%s" % handle.lower(),
            "profile_url": "https://x.com/%s" % handle,
        }

    raise ImportFailure(
        "unsupported_url",
        "目前支持 Pixiv 与 Twitter/X 的用户主页链接；请粘贴形如 https://www.pixiv.net/users/12345678 或 https://x.com/username 的地址。",
        status=422,
    )


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def _parse_count(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip().replace(",", "").replace("，", "").replace("+", "")
    if not text:
        return 0
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([万wWkK]?)", text)
    if not match:
        return 0
    try:
        number = float(match.group(1))
    except ValueError:
        return 0
    unit = match.group(2).lower()
    if unit in ("万", "w"):
        number *= 10000
    elif unit == "k":
        number *= 1000
    return int(round(number))


def _dedupe(items, limit=None):
    out = []
    seen = set()
    for item in items:
        text = re.sub(r"\s+", " ", str(item or "").strip())
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if limit is not None and len(out) >= limit:
            break
    return out


def _clean_tag(tag):
    if isinstance(tag, dict):
        tag = tag.get("name") or tag.get("tag") or tag.get("title") or ""
    text = re.sub(r"\s+", " ", str(tag or "").strip())
    return text[:32]


def _clean_title(text):
    text = str(text or "")
    for ch in ("\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"):
        text = text.replace(ch, " ")
    return re.sub(r"\s+", " ", text).strip()


def _now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _short_error(exc):
    text = str(exc)
    if isinstance(exc, Exception):
        text = text or type(exc).__name__
    return text[:220]


def _is_sensitive(text):
    low = str(text or "").casefold()
    for word in _SENSITIVE_WORDS:
        if word in low:
            return True
    return False


def infer_main_tag(platform, *text_parts):
    text = " ".join(str(p or "") for p in text_parts).casefold()
    rules = [
        ("插画师", [
            "插画", "画师", "原画", "约稿", "绘画", "厚涂", "立绘", "同人", "美术", "水彩",
            "油画", "素描", "漫画", "手绘", "イラスト", "イラストレーター", "絵師", "絵を描",
            "お絵かき", "描き手", "fanart", "fan art", "illustrator", "illustration", "illust",
        ]),
        ("娃圈", ["bjd", "娃圈", "娃衣", "棉花娃娃", "ob11", "粘土人", "潮玩", "盲盒", "手办", "娃", "ドール", "doll"]),
        ("Coser", ["coser", "cosplay", "角色扮演", "cos服", "cos妆", "コスプレ", "コス"]),
        ("穿搭", ["穿搭", "ootd", "时尚", "搭配", "美妆", "变装", "街拍", "服装", "通勤", "潮流", "ファッション", "コーデ"]),
        ("游戏/资讯", ["游戏", "资讯", "情报", "攻略", "新番", "动漫", "acg", "展讯", "展会", "电竞", "周边", "动画", "ゲーム", "game"]),
    ]
    for tag, words in rules:
        if any(word in text for word in words):
            return tag
    return "插画师" if platform in ("pixiv", "twitter", "xiaohongshu") else "未分类"


def infer_style_tags(platform, main_tag, *text_parts):
    text = " ".join(str(p or "") for p in text_parts).casefold()
    result = []
    for tag, words in _STYLE_RULES:
        if any(word.casefold() in text for word in words):
            result.append(tag)
    # 主标签对应的基础细分类，保证每个导入画师至少有可筛选的类目
    if main_tag == "穿搭" and "穿搭" not in result:
        result.append("穿搭")
    if main_tag == "Coser" and "Coser" not in result:
        result.append("Coser")
    if main_tag == "娃圈" and "娃圈" not in result:
        result.append("娃圈")
    if main_tag == "游戏/资讯" and "资讯" not in result:
        result.append("资讯")
    if platform in ("pixiv", "twitter"):
        if "插画" not in result:
            result.append("插画")
        if "日系" not in result:
            result.append("日系")
    if not result:
        result = ["日常"]
    result = _dedupe(result, limit=8)
    return result[:8]


def _safe_rel(media_dir, dest):
    return "images/" + Path(dest).resolve().relative_to(Path(media_dir).resolve()).as_posix()


def _read_default_safe_mode():
    """未显式传入 safe_mode 时读取 data/settings.json；缺失/损坏/无该键默认 False。"""
    try:
        data = json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return False
    if not isinstance(data, dict):
        return False
    return bool(data.get("safe_mode", False))


def _resolve_safe_mode(safe_mode):
    """safe_mode=None→按 data/settings.json 的 safe_mode（缺省 False）；显式布尔值优先。"""
    if safe_mode is None:
        return _read_default_safe_mode()
    return bool(safe_mode)


def _is_pixiv_host(host):
    value = str(host or "").strip().casefold()
    return (
        value == "pixiv.net"
        or value.endswith(".pixiv.net")
        or value == "pximg.net"
        or value.endswith(".pximg.net")
    )


def _twitter_original_image_url(url):
    """FxTwitter 图片 URL：twimg 图片无 name 或非 orig 时规范为 name=orig；已是 orig 保持原样。"""
    raw = str(url or "").strip()
    if not raw:
        return raw
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    host = (parts.hostname or "").casefold()
    if not (host == "twimg.com" or host.endswith(".twimg.com")):
        return raw
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if any(key == "name" and value == "orig" for key, value in pairs):
        return raw
    if any(key == "name" for key, _ in pairs):
        new_pairs = [(key, "orig" if key == "name" else value) for key, value in pairs]
    else:
        new_pairs = pairs + [("name", "orig")]
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(new_pairs), parts.fragment)
    )


def _download_image(session, url, dest_dir, base, media_dir, referer=None, headers=None, timeout=(8, 30)):
    """下载单张图片到 dest_dir/base.<ext>，返回 images/... 相对引用；失败抛 ImportFailure。"""
    _need_requests()
    clean = urllib.parse.urlsplit(str(url or "").strip())
    if clean.scheme not in ("http", "https") or not clean.netloc:
        raise ImportFailure("image_failed", "图片地址无效。", status=422)
    req_headers = dict(BASE_HEADERS)
    req_headers.pop("Accept", None)
    req_headers["Accept"] = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
    req_headers["Referer"] = referer or (clean.scheme + "://" + clean.netloc + "/")
    if headers:
        req_headers.update(headers)
    # Pixiv 图片（i.pximg.net 等）或 referer 指向 pixiv.net：注入已配置的 Cookie。
    try:
        referer_host = urllib.parse.urlsplit(str(referer or "")).hostname or ""
    except ValueError:
        referer_host = ""
    if _is_pixiv_host(clean.hostname) or _is_pixiv_host(referer_host):
        auth_headers = _crawler_auth.get_headers("pixiv", headers)
        if auth_headers.get("Cookie"):
            req_headers["Cookie"] = auth_headers["Cookie"]
    try:
        _crawl_policy.wait_for_slot(url)
        response = session.get(url, headers=req_headers, timeout=timeout, stream=True, allow_redirects=True)
    except requests.Timeout:
        raise ImportFailure("image_failed", "图片下载超时，请稍后重试。", status=422)
    except requests.RequestException as exc:
        raise ImportFailure("image_failed", "图片下载失败：%s" % _short_error(exc), status=422)
    try:
        if response.status_code != 200:
            raise ImportFailure("image_failed", "图片下载失败（HTTP %s）。" % response.status_code, status=422)
        data = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            data.extend(chunk)
            if len(data) > MAX_IMAGE_BYTES:
                raise ImportFailure("image_failed", "图片体积过大，已停止下载。", status=422)
        if len(data) < 256:
            raise ImportFailure("image_failed", "图片内容为空或过小。", status=422)
        ctype = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        raw = bytes(data)
        ext = None
        if raw[:3] == b"\xff\xd8\xff":
            ext = ".jpg"
        elif raw[:8] == b"\x89PNG\r\n\x1a\n":
            ext = ".png"
        elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            ext = ".webp"
        elif raw[:6] in (b"GIF87a", b"GIF89a"):
            ext = ".gif"
        elif raw[4:12] in (b"ftypavif", b"ftypmif1"):
            ext = ".avif"
        elif ctype == "image/jpeg":
            ext = ".jpg"
        elif ctype == "image/png":
            ext = ".png"
        elif ctype == "image/webp":
            ext = ".webp"
        elif ctype == "image/gif":
            ext = ".gif"
        if ext is None:
            raise ImportFailure("image_failed", "返回内容不是可识别的图片。", status=422)
        Path(dest_dir).mkdir(parents=True, exist_ok=True)
        target = Path(dest_dir) / (base + ext)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(raw)
        os.replace(tmp, target)
        return _safe_rel(media_dir, target)
    finally:
        try:
            response.close()
        except Exception:
            pass


def _snapshot_media_dir(dest_dir):
    """抓取会直接写入画师媒体目录；开始前快照已有文件，失败时原样恢复。

    以前失败时调用“清理”会清空整个 dest_dir，若这是已建档画师的预览刷新，
    会把该画师所有预览图和头像一起删掉（真实发生过）。这里只备份并恢复，
    新目录失败则整体删除。
    """
    dest = Path(dest_dir)
    if not dest.is_dir():
        return {"existed": False, "backup": None}
    backup = Path(tempfile.mkdtemp(prefix="collector-media-"))
    try:
        for child in dest.iterdir():
            if child.is_file():
                shutil.copy2(child, backup / child.name)
    except Exception:
        shutil.rmtree(backup, ignore_errors=True)
        raise
    return {"existed": True, "backup": backup}


def _commit_media_dir(snapshot):
    backup = (snapshot or {}).get("backup")
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


def _rollback_media_dir(dest_dir, snapshot):
    dest = Path(dest_dir)
    snapshot = snapshot or {}
    try:
        if snapshot.get("existed"):
            backup = snapshot.get("backup")
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True, exist_ok=True)
            if backup is not None and Path(backup).is_dir():
                for child in Path(backup).iterdir():
                    if child.is_file():
                        shutil.copy2(child, dest / child.name)
        else:
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
    finally:
        _commit_media_dir(snapshot)


# ---------------------------------------------------------------------------
# Pixiv
# ---------------------------------------------------------------------------
def _pixiv_json(session, url, timeout=(10, 25)):
    _need_requests()
    auth_headers = _crawler_auth.get_headers("pixiv")
    try:
        _crawl_policy.wait_for_slot(url)
        response = session.get(url, headers=auth_headers, timeout=timeout)
    except requests.Timeout:
        raise ImportFailure("fetch_failed", "连接 Pixiv 超时，请检查网络后重试。", status=422)
    except requests.RequestException as exc:
        raise ImportFailure("fetch_failed", "连接 Pixiv 失败：%s" % _short_error(exc), status=422)
    if response.status_code == 404:
        raise ImportFailure("not_found", "未找到该 Pixiv 用户，请确认主页链接是否正确。", status=404)
    if response.status_code == 403:
        raise ImportFailure("fetch_failed", "Pixiv 拒绝了本次请求（403），请稍后再试。", status=422)
    if response.status_code != 200:
        raise ImportFailure("fetch_failed", "Pixiv 返回异常状态（HTTP %s），请稍后再试。" % response.status_code, status=422)
    try:
        data = response.json()
    except ValueError:
        raise ImportFailure("fetch_failed", "Pixiv 返回了无法解析的数据，请稍后再试。", status=422)
    if not isinstance(data, dict):
        raise ImportFailure("fetch_failed", "Pixiv 返回数据格式异常。", status=422)
    if data.get("error"):
        message = str(data.get("message") or "").strip()
        low = message.casefold()
        if "not found" in low or "不存在" in message or "見つかりません" in message:
            raise ImportFailure("not_found", "未找到该 Pixiv 用户，请确认主页链接是否正确。", status=404)
        raise ImportFailure("fetch_failed", "Pixiv 返回错误：%s" % (message or "未知错误"), status=422)
    return data.get("body")


def _fetch_pixiv_work(session, illust_id, timeout=(8, 22), headers=None):
    req_headers = _crawler_auth.get_headers("pixiv", headers)
    try:
        _crawl_policy.wait_for_slot("https://www.pixiv.net/ajax/illust/%s?lang=zh" % illust_id)
        response = session.get(
            "https://www.pixiv.net/ajax/illust/%s?lang=zh" % illust_id,
            headers=req_headers,
            timeout=timeout,
        )
        if response.status_code != 200:
            return None
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            return None
        body = data.get("body")
        return body if isinstance(body, dict) else None
    except Exception:
        return None


def _pixiv_work_tags(body):
    """Pixiv illust 详情里的 tags 可能是 list，也可能是 {authorId, tags:[...]}。"""
    raw = body.get("tags") if isinstance(body, dict) else None
    if isinstance(raw, dict):
        raw = raw.get("tags")
    tags = []
    if isinstance(raw, list):
        for entry in raw:
            tag = _clean_tag(entry.get("tag") if isinstance(entry, dict) else entry)
            if tag:
                tags.append(tag)
    return tags


_TWITTER_FX_HEADERS = {
    "User-Agent": "FxTwitter/1.0 (+https://github.com/FxEmbed/FxEmbed)",
    "Accept": "application/json",
}
_TWITTER_BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://x.com/",
}


def _proxy_map():
    """Twitter/X 接口（以及 pbs.twimg.com 图片）在部分网络下需走系统代理。"""
    proxies = {}
    for scheme in ("http", "https"):
        value = os.environ.get(scheme.upper() + "_PROXY") or os.environ.get(scheme + "_proxy")
        if value:
            proxies[scheme] = value
    if proxies:
        return proxies
    try:
        import winreg  # type: ignore
        path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
        if int(enabled or 0) and str(server or "").strip():
            server = str(server).strip()
            if "=" in server:
                for part in server.split(";"):
                    if "=" not in part:
                        continue
                    name, value = part.split("=", 1)
                    name = name.strip().lower()
                    value = value.strip()
                    if name in ("http", "https") and value:
                        if "://" not in value:
                            value = "http://" + value
                        proxies[name] = value
            else:
                if "://" not in server:
                    server = "http://" + server
                proxies = {"http": server, "https": server}
    except Exception:
        proxies = {}
    return proxies


def _twitter_json(session, url, headers, proxies, timeout, attempts=4, backoff_base=1.2):
    """请求 FxTwitter JSON 接口，返回 (http_status, payload)。网络错误自动重试。"""
    _need_requests()
    last_error = "unknown"
    total = max(1, int(attempts))
    for attempt in range(total):
        try:
            _crawl_policy.wait_for_slot(url)
            response = session.get(
                url, headers=headers, proxies=proxies or None, timeout=timeout, allow_redirects=True
            )
        except requests.Timeout:
            last_error = "请求超时"
        except requests.RequestException as exc:
            last_error = _short_error(exc)
        else:
            if response.status_code == 200:
                try:
                    payload = response.json()
                except ValueError:
                    last_error = "返回内容不是 JSON"
                else:
                    if isinstance(payload, dict) and payload.get("code") not in (None, 200):
                        last_error = "接口返回 code=%s" % payload.get("code")
                    else:
                        return 200, payload
            elif response.status_code in (404, 401, 403):
                return response.status_code, None
            else:
                last_error = "HTTP %s" % response.status_code
        if attempt < total - 1:
            # FxTwitter 的 /statuses 接口偶尔会连续返回 500（通常十几秒内恢复），
            # 因此多给一次重试，并逐步拉长退避。
            time.sleep(backoff_base + attempt * backoff_base)
    raise ImportFailure(
        "fetch_failed",
        "访问 X/Twitter 接口失败（%s）。请确认网络与系统代理已开启后重试。" % last_error,
        status=422,
    )


# FxTwitter 在出口 IP 被限流时会把失败伪装成 404/500，且每次响应要 5–6 秒。
# 一个账号失败后，对同一进程内后续账号暂时跳过直连，直接走 Jina 备用通道；
# 一段时间后自动重试直连。这样批量预览不会每个账号都先白等数次超时。
_FX_DIRECT_COOLDOWN = 300.0
_FX_STATE_LOCK = threading.Lock()
_FX_DIRECT_STATE = {"blocked_until": 0.0, "failures": 0}


def _fx_direct_available() -> bool:
    with _FX_STATE_LOCK:
        return time.monotonic() >= _FX_DIRECT_STATE["blocked_until"]


def _fx_direct_note(success: bool) -> None:
    with _FX_STATE_LOCK:
        if success:
            _FX_DIRECT_STATE["blocked_until"] = 0.0
            _FX_DIRECT_STATE["failures"] = 0
        else:
            _FX_DIRECT_STATE["failures"] += 1
            _FX_DIRECT_STATE["blocked_until"] = time.monotonic() + _FX_DIRECT_COOLDOWN


def _twitter_direct_reset() -> None:
    """测试辅助：清除 FxTwitter 直连熔断状态。"""
    with _FX_STATE_LOCK:
        _FX_DIRECT_STATE["blocked_until"] = 0.0
        _FX_DIRECT_STATE["failures"] = 0


def _twitter_via_jina(api_url, proxies, timeout=(10, 30), allow_error_codes=()):
    """经由 r.jina.ai 读取 FxTwitter JSON，作为官方接口被限流时的兜底。

    FxTwitter 在同一网络出口访问多了会返回 404/500（甚至把限流伪装成 404）。
    Jina Reader 从另一出口抓取同一 URL，并把原始 JSON 放在 Markdown 正文里。
    ``allow_error_codes`` 允许调用方拿到上游的 404 等 JSON，用于区分“确认不存在”
    与“直连被限流/备用通道也失败”。
    """
    _need_requests()
    reader_url = "https://r.jina.ai/" + api_url
    headers = {"User-Agent": UA, "Accept": "text/plain"}
    for attempt in range(2):
        try:
            _crawl_policy.wait_for_slot(reader_url)
            response = requests.get(
                reader_url, headers=headers, proxies=proxies or None, timeout=timeout, allow_redirects=True
            )
        except requests.RequestException:
            if attempt == 0:
                time.sleep(1.2)
                continue
            return None
        if response.status_code == 200:
            text = response.text or ""
            start = text.find("{")
            if start >= 0:
                try:
                    payload, _ = json.JSONDecoder().raw_decode(text[start:])
                except ValueError:
                    payload = None
                if isinstance(payload, dict):
                    code = payload.get("code")
                    if code in (None, 200) or code in (allow_error_codes or ()):
                        return payload
        if attempt == 0:
            time.sleep(1.2)
    return None


def _twitter_hashtags(text):
    tags = []
    for match in re.finditer(r"[#＃]([^\s#＃,，。.!！?？:：;；/\\()（）\[\]【】]+)", str(text or "")):
        tag = _clean_tag(match.group(1))
        if tag and not _is_sensitive(tag):
            tags.append(tag)
    return tags


def _fetch_twitter(target, media_dir, timeout=(10, 25)):
    """抓取 X/Twitter 公开主页：FxTwitter 接口（无需登录），最多取 6 张原创图片。"""
    _need_requests()
    handle = target["key"]
    aid = target["artist_id"]
    dest_dir = Path(media_dir) / "twitter" / handle.lower()
    snapshot = _snapshot_media_dir(dest_dir)
    proxies = _proxy_map()
    session = requests.Session()
    if proxies:
        session.proxies.update(proxies)
    try:
        profile_url = "https://api.fxtwitter.com/2/profile/%s" % urllib.parse.quote(handle)
        p_status, p_payload = 0, None
        jina_profile = None
        if _fx_direct_available():
            try:
                p_status, p_payload = _twitter_json(
                    session, profile_url, _TWITTER_FX_HEADERS, proxies, (4, 9), attempts=1
                )
            except ImportFailure:
                p_status, p_payload = 0, None
            if p_status == 200 and isinstance(p_payload, dict) and isinstance(p_payload.get("user"), dict):
                _fx_direct_note(True)
            elif p_status not in (401, 403):
                _fx_direct_note(False)
        if p_status != 200 or not isinstance(p_payload, dict) or not isinstance(p_payload.get("user"), dict):
            jina_profile = _twitter_via_jina(profile_url, proxies, timeout, allow_error_codes=(404,))
            if isinstance(jina_profile, dict) and isinstance(jina_profile.get("user"), dict):
                p_status, p_payload = 200, jina_profile
            elif p_status == 404 and isinstance(jina_profile, dict) and jina_profile.get("code") == 404:
                raise ImportFailure(
                    "not_found",
                    "未找到该 X/Twitter 账号，请确认用户名是否正确（账号可能已改名、停用或受限）。",
                    status=404,
                )
            elif p_status in (401, 403):
                raise ImportFailure("private_account", "该 X/Twitter 账号限制了公开访问，无法读取主页资料。", status=422)
            else:
                raise ImportFailure(
                    "fetch_failed",
                    "访问 X/Twitter 暂时失败（接口限流或网络不可用，已自动切换备用通道）。请稍后重试。",
                    status=422,
                )
        if p_status in (401, 403):
            raise ImportFailure("private_account", "该 X/Twitter 账号限制了公开访问，无法读取主页资料。", status=422)
        user = p_payload.get("user") if isinstance(p_payload, dict) else None
        if not isinstance(user, dict) or not str(user.get("screen_name") or "").strip():
            raise ImportFailure("fetch_failed", "X/Twitter 返回的数据异常，请稍后重试。", status=422)
        if user.get("protected"):
            raise ImportFailure("private_account", "该 X/Twitter 账号已设为私密，无法获取公开作品。", status=422)

        statuses_url = "https://api.fxtwitter.com/2/profile/%s/statuses?count=20" % urllib.parse.quote(handle)
        # /statuses 接口对 FxTwitter 自己的 UA 更常返回 500，优先用浏览器 UA。
        # 直连一旦被限流会立刻熔断，不再对每个账号反复重试；直接改走备用通道。
        s_status, s_payload = 0, None
        if _fx_direct_available():
            try:
                s_status, s_payload = _twitter_json(
                    session, statuses_url, _TWITTER_BROWSER_HEADERS, proxies, (4, 9), attempts=1
                )
            except ImportFailure:
                s_status, s_payload = 0, None
            if s_status == 200 and isinstance(s_payload, dict) and isinstance(s_payload.get("results"), list):
                _fx_direct_note(True)
            elif s_status not in (401, 403):
                _fx_direct_note(False)
        if s_status in (401, 403):
            raise ImportFailure("private_account", "该 X/Twitter 账号限制了公开访问，无法读取公开推文。", status=422)
        # 直连 FxTwitter 被限流/5xx/404 时，经 Jina Reader 从其他出口读取同一时间线。
        if s_status != 200 or not isinstance(s_payload, dict) or not isinstance(s_payload.get("results"), list):
            jina_payload = _twitter_via_jina(statuses_url, proxies, timeout)
            if isinstance(jina_payload, dict) and isinstance(jina_payload.get("results"), list):
                s_status, s_payload = 200, jina_payload
        if s_status != 200 or not isinstance(s_payload, dict):
            raise ImportFailure(
                "fetch_failed",
                "未能获取该账号的公开推文（X/Twitter 接口暂时限流，备用通道也繁忙）。请稍等一两分钟再试。",
                status=422,
            )
        results = s_payload.get("results")
        if not isinstance(results, list):
            results = []

        candidates = []
        seen_tweets = set()
        authored_items = 0
        for item in results:
            if not isinstance(item, dict):
                continue
            author = item.get("author") if isinstance(item.get("author"), dict) else {}
            if str(author.get("screen_name") or "").strip().casefold() != handle.casefold():
                continue  # 跳过转推/他人内容
            authored_items += 1
            if item.get("replying_to"):
                continue
            if item.get("possibly_sensitive"):
                continue
            tweet_id = str(item.get("id") or "").strip()
            if tweet_id and tweet_id in seen_tweets:
                continue
            if tweet_id:
                seen_tweets.add(tweet_id)
            text = _clean_title(item.get("text") or item.get("raw_text") or "")
            if _is_sensitive(text):
                continue
            media = item.get("media") if isinstance(item.get("media"), dict) else {}
            photos = [
                p for p in (media.get("photos") or [])
                if isinstance(p, dict) and str(p.get("url") or "").strip()
            ]
            if not photos:
                continue
            candidates.append((item, text, photos))

        works = []
        used_tags = []
        scanned_photos = 0
        for item, text, photos in candidates:
            if len(works) >= 6:
                break
            for photo_index, photo in enumerate(photos):
                if len(works) >= 6:
                    break
                scanned_photos += 1
                image_url = _twitter_original_image_url(str(photo.get("url") or "").strip())
                if image_url.startswith("http://"):
                    image_url = "https://" + image_url[len("http://"):]
                idx = len(works) + 1
                try:
                    image_ref = _download_image(
                        session, image_url, dest_dir, "work_%d" % idx, media_dir,
                        referer="https://x.com/", timeout=(8, 28),
                    )
                except ImportFailure:
                    continue
                tweet_id = str(item.get("id") or "").strip()
                photo_id = str(photo.get("id") or "").strip()
                work_id = ""
                if tweet_id:
                    work_id = "%s_%s" % (tweet_id, photo_id or (photo_index + 1))
                title = _clean_title(text)[:120] or ("Twitter 作品 %d" % idx)
                work = {
                    "image": image_ref,
                    "title": title,
                    "likes": _parse_count(item.get("likes")),
                    "bookmarks": _parse_count(item.get("bookmarks")),
                    "url": str(item.get("url") or ("https://x.com/%s/status/%s" % (handle, tweet_id))).strip(),
                    "work_id": work_id,
                    "create_date": str(item.get("created_at") or ""),
                    "width": int(photo.get("width") or 0) if str(photo.get("width") or "").isdigit() else 0,
                    "height": int(photo.get("height") or 0) if str(photo.get("height") or "").isdigit() else 0,
                    "page_count": len(photos),
                    "xRestrict": 0,
                    "tags": [],
                }
                works.append(work)
                used_tags.extend(_twitter_hashtags(text))

        if not works:
            # FxTwitter 在限流/上游异常时可能返回空列表、全局混合时间线或残缺数据；
            # 不能把这些情况误报成“该账号没有原创图片”。
            raise ImportFailure(
                "fetch_failed",
                "未能获取该 X/Twitter 账号的可用图片预览（X/Twitter 接口暂时限流或返回数据不完整）。"
                "已跳过重复慢重试，请稍后再试。",
                status=422,
            )

        # 头像
        avatar_ref = ""
        avatar_url = str(user.get("avatar_url") or "").strip()
        if avatar_url:
            variants = [avatar_url]
            bigger = avatar_url.replace("_normal.", "_400x400.")
            if bigger != avatar_url:
                variants.insert(0, bigger)
            for candidate_avatar in variants:
                try:
                    avatar_ref = _download_image(
                        session, candidate_avatar, dest_dir, "avatar", media_dir,
                        referer="https://x.com/", timeout=(8, 22),
                    )
                    break
                except ImportFailure:
                    continue

        name = _clean_title(user.get("name") or user.get("screen_name") or handle) or handle
        bio = _clean_title(user.get("description") or "")
        location = _clean_title(user.get("location") or "")
        website = user.get("website")
        website_url = ""
        if isinstance(website, dict):
            website_url = str(website.get("url") or "").strip()
        elif isinstance(website, str):
            website_url = website.strip()

        titles = " ".join(str(w.get("title") or "") for w in works)
        raw_tags = _dedupe(used_tags)
        main_tag = infer_main_tag("twitter", name, bio, " ".join(raw_tags), titles)
        style_tags = infer_style_tags("twitter", main_tag, name, bio, titles, " ".join(raw_tags))
        ip_tags = _dedupe(
            [tag for tag in raw_tags if tag not in STYLE_TAG_PRESETS and not _is_sensitive(tag)],
            limit=8,
        )
        social_links = [{"label": "Twitter/X 主页", "url": target["profile_url"]}]
        if website_url and website_url.rstrip("/").casefold() != target["profile_url"].rstrip("/").casefold():
            if "pixiv.net" in website_url.casefold():
                label = "Pixiv 主页"
            elif "twitter.com" in website_url.casefold() or "x.com" in website_url.casefold():
                label = "Twitter/X 链接"
            else:
                label = "个人网站"
            social_links.append({"label": label, "url": website_url})

        now = _now_text()
        raw = {
            "id": aid,
            "name": name,
            "nickname": name,
            "platform": "twitter",
            "platform_label": "Twitter/X",
            "profile_url": target["profile_url"],
            "twitter_id": str(user.get("id") or "").strip(),
            "handle": handle,
            "avatar": avatar_ref,
            "bio": bio,
            "location": location,
            "stats": {
                "followers": _parse_count(user.get("followers")),
                "following": _parse_count(user.get("following")),
                "likes_collects": _parse_count(user.get("likes")),
                "posted": _parse_count(user.get("tweets") or user.get("statuses")),
            },
            "tags": ip_tags,
            "style_tags": style_tags,
            "main_tag": main_tag,
            "category": main_tag,
            "categories": [main_tag],
            "representative_works": works,
            "social_links": social_links,
            "following_order": 9999,
            "is_following": False,
            "unread_count": 0,
            "is_artist": main_tag == "插画师",
            "last_updated": now,
            "notes_note": "",
            "source": "url_import",
            "raw_import": {
                "platform": "twitter",
                "handle": handle,
                "user_id": str(user.get("id") or ""),
                "profile_url": target["profile_url"],
                "fetched_at": now,
                "method": "fxtwitter",
                "tweets_scanned": len(results),
                "candidate_tweets": len(candidates),
                "photos_scanned": scanned_photos,
                "selected_works": len(works),
            },
        }
        info = {
            "platform": "twitter",
            "platform_label": "Twitter/X",
            "user_id": handle,
            "profile_url": target["profile_url"],
            "works": len(works),
            "artists": name,
        }
        _commit_media_dir(snapshot)
        return raw, info
    except ImportFailure:
        _rollback_media_dir(dest_dir, snapshot)
        raise
    except Exception:
        _rollback_media_dir(dest_dir, snapshot)
        raise
    finally:
        session.close()


def _fetch_pixiv(target, media_dir, timeout=(10, 25), safe_mode=None):
    _need_requests()
    safe = _resolve_safe_mode(safe_mode)
    uid = target["key"]
    aid = target["artist_id"]
    dest_dir = Path(media_dir) / "imported" / aid
    snapshot = _snapshot_media_dir(dest_dir)
    session = requests.Session()
    session.headers.update(JSON_HEADERS)
    try:
        user = _pixiv_json(session, "https://www.pixiv.net/ajax/user/%s?full=1&lang=zh" % uid, timeout=timeout)
        if not isinstance(user, dict) or not (user.get("name") or user.get("userId")):
            raise ImportFailure("not_found", "未找到该 Pixiv 用户，请确认主页链接是否正确。", status=404)
        profile_all = _pixiv_json(
            session,
            "https://www.pixiv.net/ajax/user/%s/profile/all?sensitiveFilterMode=userSetting&lang=zh" % uid,
            timeout=timeout,
        )
        id_map = {}
        if isinstance(profile_all, dict):
            for bucket in ("illusts", "manga"):
                raw = profile_all.get(bucket)
                if isinstance(raw, dict):
                    for work_id in raw.keys():
                        if str(work_id).isdigit() and work_id not in id_map:
                            id_map[str(work_id)] = True
        ids = list(id_map.keys())[:24]
        details = []
        # task-55：Pixiv 详情串行请求，配合全局最小间隔避免并发触发限流。
        for work_id in ids:
            try:
                body = _fetch_pixiv_work(session, work_id, timeout)
            except Exception:
                body = None
            if isinstance(body, dict):
                details.append(body)
        # safe_mode=True：只保留全年龄、非敏感标题/标签的作品；
        # safe_mode=False：不过滤 xRestrict/R18/敏感词，保留全部作品（含限制级）。
        eligible = []
        for body in details:
            try:
                x_restrict = int(body.get("xRestrict") or 0)
            except (TypeError, ValueError):
                x_restrict = 0
            tags = _pixiv_work_tags(body)
            title = str(body.get("title") or "")
            desc = str(body.get("description") or "")
            if safe and (x_restrict != 0 or _is_sensitive(" ".join([title, desc] + tags))):
                continue
            try:
                bookmarks = int(body.get("bookmarkCount") or 0)
            except (TypeError, ValueError):
                bookmarks = 0
            try:
                likes = int(body.get("likeCount") or 0)
            except (TypeError, ValueError):
                likes = 0
            eligible.append((bookmarks, likes, body, x_restrict))
        eligible.sort(key=lambda item: (item[0], item[1], str(item[2].get("createDate") or "")), reverse=True)

        works = []
        used_tags = []
        for bookmarks, likes, body, x_restrict in eligible:
            if len(works) >= 6:
                break
            urls = body.get("urls") if isinstance(body.get("urls"), dict) else {}
            image_url = ""
            # 原图优先（original → regular → small → thumb），避免下载压缩预览图。
            for key in ("original", "regular", "small", "thumb"):
                candidate = str(urls.get(key) or "").strip()
                if candidate:
                    image_url = candidate
                    break
            if not image_url:
                continue
            idx = len(works) + 1
            try:
                image_ref = _download_image(
                    session, image_url, dest_dir, "work_%d" % idx, media_dir,
                    referer="https://www.pixiv.net/", timeout=(8, 35),
                )
            except ImportFailure:
                continue
            work_tags = _pixiv_work_tags(body)
            used_tags.extend(work_tags)
            work = {
                "image": image_ref,
                "title": str(body.get("title") or "").strip(),
                "likes": likes,
                "bookmarks": bookmarks,
                "url": "https://www.pixiv.net/artworks/%s" % (body.get("illustId") or body.get("id") or ""),
                "work_id": str(body.get("illustId") or body.get("id") or ""),
                "create_date": str(body.get("createDate") or ""),
                "width": int(body.get("width") or 0) if str(body.get("width") or "").isdigit() else 0,
                "height": int(body.get("height") or 0) if str(body.get("height") or "").isdigit() else 0,
                "page_count": int(body.get("pageCount") or 0) if str(body.get("pageCount") or "").isdigit() else 1,
                "xRestrict": x_restrict,
                "original_url": image_url,
                "tags": work_tags,
            }
            works.append(work)

        if not works:
            if details:
                raise ImportFailure(
                    "no_preview",
                    "该 Pixiv 用户的作品均为限制级或暂时无法获取公开预览图，暂时无法添加。",
                    status=422,
                )
            if not ids:
                raise ImportFailure("no_works", "该 Pixiv 用户还没有公开作品，暂时无法生成预览图。", status=422)
            raise ImportFailure("fetch_failed", "未能获取该 Pixiv 用户的作品详情，请稍后重试。", status=422)

        # 头像
        avatar_ref = ""
        for key in ("imageBig", "image"):
            avatar_url = str(user.get(key) or "").strip()
            if not avatar_url:
                continue
            try:
                avatar_ref = _download_image(
                    session, avatar_url, dest_dir, "avatar", media_dir,
                    referer="https://www.pixiv.net/", timeout=(8, 22),
                )
                break
            except ImportFailure:
                continue

        name = str(user.get("name") or user.get("userId") or "").strip() or ("Pixiv %s" % uid)
        bio = str(user.get("comment") or "").strip()
        region = user.get("region") if isinstance(user.get("region"), dict) else {}
        location = str(region.get("name") or "").strip()
        following = _parse_count(user.get("following") or user.get("followingCount"))
        work_counts = user.get("workCounts") if isinstance(user.get("workCounts"), dict) else {}
        if not work_counts and isinstance(user.get("workCounts"), dict):
            work_counts = user.get("workCounts") or {}
        posted = 0
        for key in ("illusts", "manga"):
            try:
                posted += int(work_counts.get(key) or 0)
            except (TypeError, ValueError):
                pass
        if not posted:
            posted = len(ids)

        # IP / 题材标签：从 6 张预览里取最高频标签，过滤掉风格向/敏感词
        style_lookup = set(STYLE_TAG_PRESETS)
        tag_counts = {}
        for tag in used_tags:
            low = tag.casefold()
            if len(tag) > 24 or _is_sensitive(tag) or tag in style_lookup:
                continue
            if any(word.casefold() in low for word in ("r-18", "r18", "r-15", "r15", "オリジナル", "original")):
                continue
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
        ip_tags = [tag for tag, _ in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[:8]]
        main_tag = infer_main_tag("pixiv", name, bio, " ".join(ip_tags))
        titles = " ".join(str(w.get("title") or "") for w in works)
        style_tags = infer_style_tags("pixiv", main_tag, name, bio, titles, " ".join(used_tags))

        social = []
        webpage = str(user.get("webpage") or "").strip()
        if webpage:
            social.append({"label": "个人网站", "url": webpage})
        raw_social = user.get("social")
        if isinstance(raw_social, dict):
            raw_social = [
                {"name": key, "url": value.get("url") if isinstance(value, dict) else value}
                for key, value in raw_social.items()
            ]
        if isinstance(raw_social, list):
            for entry in raw_social:
                if not isinstance(entry, dict):
                    continue
                link = str(entry.get("url") or entry.get("link") or "").strip()
                if not link:
                    continue
                social.append({"label": str(entry.get("type") or entry.get("name") or entry.get("label") or "社交主页"), "url": link})
        links = [{"label": "Pixiv 主页", "url": target["profile_url"]}] + social

        now = _now_text()
        present_name = name
        raw = {
            "id": aid,
            "name": present_name,
            "nickname": present_name,
            "platform": "pixiv",
            "platform_label": "Pixiv",
            "profile_url": target["profile_url"],
            "pixiv_id": uid,
            "avatar": avatar_ref,
            "bio": bio,
            "location": location,
            "stats": {
                "followers": 0,
                "following": following,
                "likes_collects": sum(int(w.get("bookmarks") or 0) for w in works),
                "posted": posted,
            },
            "tags": ip_tags,
            "style_tags": style_tags,
            "main_tag": main_tag,
            "category": main_tag,
            "categories": [main_tag],
            "representative_works": works,
            "social_links": links,
            "following_order": 9999,
            "is_following": False,
            "unread_count": 0,
            "is_artist": True,
            "last_updated": now,
            "notes_note": "",
            "source": "url_import",
            "raw_import": {
                "platform": "pixiv",
                "user_id": uid,
                "profile_url": target["profile_url"],
                "fetched_at": now,
                "method": "public_ajax",
                "candidate_count": len(details),
                "work_count_total": posted,
                "following": following,
                "work_counts": work_counts,
                "region": region,
            },
        }
        _commit_media_dir(snapshot)
        return raw, {"platform": "pixiv", "platform_label": "Pixiv", "user_id": uid, "profile_url": target["profile_url"], "works": len(works), "artists": present_name}
    except ImportFailure:
        _rollback_media_dir(dest_dir, snapshot)
        raise
    except Exception:
        _rollback_media_dir(dest_dir, snapshot)
        raise


# ---------------------------------------------------------------------------
# 小红书
# ---------------------------------------------------------------------------
def _xhs_state_from_html(html):
    match = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>", html or "", re.S)
    if not match:
        return None
    raw = match.group(1)
    raw = raw.replace("undefined", "null")
    raw = re.sub(r"new Set\(\[(.*?)\]\)", lambda m: "[" + m.group(1) + "]", raw, flags=re.S)
    raw = re.sub(r"new Map\(\[(.*?)\]\)", "{}", raw, flags=re.S)
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def _xhs_interaction(stats):
    followers = following = likes = 0
    for entry in stats or []:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("type") or "").strip().lower()
        count = _parse_count(entry.get("count") or entry.get("i18nCount"))
        if kind == "fans":
            followers = count
        elif kind == "follows":
            following = count
        elif kind == "interaction":
            likes = count
    return followers, following, likes


def _xhs_parse_note(entry, index):
    card = entry.get("noteCard") if isinstance(entry, dict) and isinstance(entry.get("noteCard"), dict) else {}
    cover = card.get("cover") if isinstance(card.get("cover"), dict) else {}
    interact = card.get("interactInfo") if isinstance(card.get("interactInfo"), dict) else {}
    image_url = ""
    for key in ("urlDefault", "urlPre"):
        candidate = str(cover.get(key) or "").strip()
        if candidate:
            image_url = candidate
            break
    if not image_url:
        for item in cover.get("infoList") or []:
            if isinstance(item, dict) and str(item.get("url") or "").strip():
                image_url = str(item["url"]).strip()
                if item.get("imageScene") == "WB_DFT":
                    break
    title = _clean_title(card.get("displayTitle") or entry.get("displayTitle") or "")
    likes = _parse_count(interact.get("likedCount"))
    note_id = str(card.get("noteId") or entry.get("id") or "").strip()
    xsec = str(card.get("xsecToken") or entry.get("xsecToken") or "").strip()
    try:
        width = int(cover.get("width") or 0)
    except (TypeError, ValueError):
        width = 0
    try:
        height = int(cover.get("height") or 0)
    except (TypeError, ValueError):
        height = 0
    return {
        "note_id": note_id,
        "title": title,
        "type": str(card.get("type") or "normal"),
        "liked_count": likes,
        "time": card.get("time") or 0,
        "xsec_token": xsec,
        "cover_url": image_url,
        "width": width,
        "height": height,
        "index": index,
    }


def _xhs_cached_token(uid):
    """从历史关注缓存中查 xsec_token（仅用于已建档画师刷新；不依赖浏览器）。"""
    root = Path(__file__).resolve().parents[1]
    paths = [
        root / "data" / "raw" / "xhs_following.json",
        root / "data" / "raw" / "xhs_profiles.json",
    ]
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        users = data.get("users") if isinstance(data, dict) else None
        if isinstance(users, dict):
            users = list(users.values())
        if not isinstance(users, list):
            continue
        for item in users:
            if not isinstance(item, dict):
                continue
            if str(item.get("user_id") or item.get("userid") or "") != str(uid):
                continue
            token = str(item.get("xsec_token") or "").strip()
            if token:
                return token
    return ""


def _fetch_xhs_once(target, media_dir, timeout=(10, 25)):
    _need_requests()
    uid = target["key"]
    aid = target["artist_id"]
    dest_dir = Path(media_dir) / "imported" / aid
    snapshot = _snapshot_media_dir(dest_dir)
    session = requests.Session()
    session.headers.update(BASE_HEADERS)
    try:
        profile_url = str(target.get("profile_url") or "")
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(profile_url).query)
        except Exception:
            qs = {}
        token = str((qs.get("xsec_token") or [""])[0]).strip() or str(target.get("xsec_token") or "").strip()
        source = str((qs.get("xsec_source") or [""])[0]).strip() or "pc_follow"
        # 已建档的小红书画家可以用历史关注缓存里的 token 刷新；新链接则用链接自带的 token。
        if not token:
            token = _xhs_cached_token(uid)
        has_token = bool(token)
        if token and "xsec_token=" not in profile_url:
            profile_url += "?xsec_token=%s&xsec_source=%s" % (
                urllib.parse.quote(token, safe=""), urllib.parse.quote(source, safe="")
            )

        _crawl_policy.wait_for_slot("https://www.xiaohongshu.com/explore")
        explore = session.get("https://www.xiaohongshu.com/explore", timeout=timeout, allow_redirects=True)
        if explore.status_code != 200:
            raise ImportFailure("fetch_failed", "访问小红书失败（HTTP %s），请稍后重试。" % explore.status_code, status=422)
        # 让匿名会话 cookie 生效并保持低频
        time.sleep(1.1 + (int(time.time() * 1000) % 500) / 1000.0)
        _crawl_policy.wait_for_slot(profile_url)
        profile = session.get(
            profile_url,
            headers={
                "Referer": "https://www.xiaohongshu.com/explore",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            },
            timeout=timeout,
            allow_redirects=True,
        )
        final_url = str(profile.url or "")
        if "/login" in final_url or "/website-login" in final_url:
            if not has_token:
                raise ImportFailure(
                    "token_required",
                    "小红书主页需要分享链接里的 xsec_token：请在 App/网页打开该画师主页并复制完整分享链接（地址中包含 xsec_token=...），再粘贴导入。",
                    status=422,
                )
            raise ImportFailure(
                "rate_limited",
                "小红书暂时限制了匿名访问（可能访问偏快），请稍等 1–2 分钟再试。",
                status=429,
            )
        if profile.status_code == 404:
            raise ImportFailure("not_found", "未找到该小红书用户，请确认主页链接是否正确。", status=404)
        if profile.status_code != 200:
            raise ImportFailure("fetch_failed", "访问小红书主页失败（HTTP %s），请稍后重试。" % profile.status_code, status=422)
        state = _xhs_state_from_html(profile.text)
        user = state.get("user") if isinstance(state, dict) else None
        if not isinstance(user, dict):
            raise ImportFailure("fetch_failed", "小红书返回的数据结构异常，请稍后重试。", status=422)
        page = user.get("userPageData") if isinstance(user.get("userPageData"), dict) else {}
        basic = page.get("basicInfo") if isinstance(page.get("basicInfo"), dict) else {}
        if not basic or not (basic.get("nickname") or "").strip():
            if not has_token:
                raise ImportFailure(
                    "token_required",
                    "小红书没有返回主页资料：请使用带 xsec_token 的主页分享链接（在小红书 App/网页打开主页 → 分享 → 复制链接）。",
                    status=422,
                )
            raise ImportFailure(
                "rate_limited",
                "小红书没有返回主页资料（可能触发了匿名访问限制），请稍等 1–2 分钟再试。",
                status=429,
            )

        name = str(basic.get("nickname") or "").strip() or ("小红书用户 %s" % uid[:8])
        bio = str(basic.get("desc") or "").strip()
        location = str(basic.get("ipLocation") or "").strip()
        red_id = str(basic.get("redId") or "").strip()
        avatar_url = str(basic.get("imageb") or basic.get("images") or "").strip()

        note_entries = []
        notes_groups = user.get("notes") if isinstance(user.get("notes"), list) else []
        seen_notes = set()
        counter = 0
        for group in notes_groups:
            if not isinstance(group, list):
                continue
            for entry in group:
                parsed = _xhs_parse_note(entry, counter)
                counter += 1
                key = parsed["note_id"] or parsed["title"] or parsed["cover_url"]
                if not key or key in seen_notes or not parsed["cover_url"]:
                    continue
                seen_notes.add(key)
                note_entries.append(parsed)
        # 按点赞数降序，取前 6 条可下载的封面
        note_entries.sort(key=lambda n: (-int(n.get("liked_count") or 0), -int(n.get("time") or 0)))
        works = []
        for note in note_entries:
            if len(works) >= 6:
                break
            image_url = note["cover_url"]
            if image_url.startswith("http://"):
                image_url = "https://" + image_url[len("http://"):]
            idx = len(works) + 1
            try:
                image_ref = _download_image(
                    session, image_url, dest_dir, "work_%d" % idx, media_dir,
                    referer="https://www.xiaohongshu.com/", timeout=(8, 30),
                )
            except ImportFailure:
                continue
            works.append({
                "image": image_ref,
                "title": note["title"],
                "likes": note["liked_count"],
                "url": target["profile_url"],
                "work_id": note["note_id"],
                "create_time": note["time"],
                "width": note["width"],
                "height": note["height"],
                "xsec_token": note["xsec_token"],
            })

        if not works:
            raise ImportFailure("no_preview", "没有获取到可用的小红书预览图，请稍后重试。", status=422)

        avatar_ref = ""
        if avatar_url:
            if avatar_url.startswith("http://"):
                avatar_url = "https://" + avatar_url[len("http://"):]
            try:
                avatar_ref = _download_image(
                    session, avatar_url, dest_dir, "avatar", media_dir,
                    referer="https://www.xiaohongshu.com/", timeout=(8, 22),
                )
            except ImportFailure:
                avatar_ref = ""

        followers, following, likes_collects = _xhs_interaction(page.get("interactions"))
        interactions_raw = page.get("interactions") if isinstance(page.get("interactions"), list) else []
        stats_masked = any(
            str(item.get("count") or "").strip().endswith("+")
            for item in interactions_raw
            if isinstance(item, dict)
        )
        if stats_masked:
            # 小红书对未登录访客会把关注/粉丝/获赞显示成 "10+" / "1万+"，不能当作真实数字展示。
            followers = following = likes_collects = 0
        posted = _parse_count(page.get("posted"))
        if not posted:
            posted = len(note_entries)

        raw_tags = []
        for entry in page.get("tags") or []:
            if isinstance(entry, dict):
                tag_type = str(entry.get("tagType") or "").strip().lower()
                if tag_type in ("info", "location", "age", "gender"):
                    continue
            tag = _clean_tag(entry)
            if tag:
                raw_tags.append(tag)
        titles = " ".join(str(w.get("title") or "") for w in works)
        main_tag = infer_main_tag("xiaohongshu", name, bio, " ".join(raw_tags), titles)
        style_tags = infer_style_tags("xiaohongshu", main_tag, name, bio, titles, " ".join(raw_tags))
        ip_tags = _dedupe([tag for tag in raw_tags if tag not in STYLE_TAG_PRESETS and not _is_sensitive(tag)], limit=8)

        now = _now_text()
        raw = {
            "id": aid,
            "name": name,
            "nickname": name,
            "red_id": red_id,
            "platform": "xiaohongshu",
            "platform_label": "小红书",
            "profile_url": target["profile_url"],
            "avatar": avatar_ref,
            "bio": bio,
            "location": location,
            "stats": {
                "followers": followers,
                "following": following,
                "likes_collects": likes_collects,
                "posted": posted,
            },
            "tags": ip_tags,
            "style_tags": style_tags,
            "main_tag": main_tag,
            "category": main_tag,
            "categories": [main_tag],
            "representative_works": works,
            "social_links": [{"label": "小红书主页", "url": target["profile_url"]}],
            "following_order": 9999,
            "is_following": False,
            "unread_count": 0,
            "is_artist": main_tag == "插画师",
            "last_updated": now,
            "notes_note": "",
            "source": "url_import",
            "stats_masked": stats_masked,
            "raw_import": {
                "platform": "xiaohongshu",
                "user_id": uid,
                "red_id": red_id,
                "profile_url": target["profile_url"],
                "fetched_at": now,
                "method": "anonymous_ssr",
                "xsec_token": token,
                "xsec_source": source,
                "had_token": has_token,
                "candidate_notes": len(note_entries),
                "stats_masked": stats_masked,
            },
        }
        _commit_media_dir(snapshot)
        return raw, {"platform": "xiaohongshu", "platform_label": "小红书", "user_id": uid, "profile_url": target["profile_url"], "works": len(works), "artists": name}
    except ImportFailure:
        _rollback_media_dir(dest_dir, snapshot)
        raise
    except Exception:
        _rollback_media_dir(dest_dir, snapshot)
        raise


def _fetch_xhs(target, media_dir, timeout=(10, 25)):
    """小红书匿名 SSR 冷 IP 可用但有限流：失败后换新会话重试一次。"""
    first_error = None
    for attempt in range(2):
        if attempt:
            time.sleep(2.4)
        try:
            return _fetch_xhs_once(target, media_dir, timeout=timeout)
        except ImportFailure as exc:
            if exc.code == "not_found":
                raise
            first_error = exc
            if exc.code not in ("rate_limited", "fetch_failed"):
                raise
    if first_error is not None:
        raise first_error
    raise ImportFailure("rate_limited", "小红书暂时限制了匿名访问，请稍等 1–2 分钟再试。", status=429)


def _chrome_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _chrome_work_tags(work):
    raw = work.get("tags") if isinstance(work, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    tags = []
    for entry in raw:
        tag = _clean_tag(entry)
        if tag and tag not in tags:
            tags.append(tag)
    return tags[:24]


def _chrome_work_is_sensitive(work):
    """safe_mode=True 时统一过滤 R18/敏感评级与敏感标题/标签。"""
    title = str(work.get("title") or "")
    tags = _chrome_work_tags(work)
    if _is_sensitive(" ".join([title] + tags)):
        return True
    rating = str(work.get("rating") or "").strip().casefold()
    if rating in ("sensitive", "explicit", "r18", "r-18", "restricted", "nsfw", "adult"):
        return True
    if work.get("possibly_sensitive") or work.get("is_sensitive"):
        return True
    try:
        x_restrict = int(work.get("xRestrict") or 0)
    except (TypeError, ValueError):
        x_restrict = 0
    return x_restrict != 0


def _fetch_chrome_profile(target, media_dir, timeout=(10, 25), safe_mode=None):
    """Chrome 登录态通道预览：collect(preview, 6) → 下载头像与作品图到兼容目录。

    Chrome 已连接时本函数失败会直接抛 ImportFailure，由调用方保留旧图；
    不在这里回退匿名旧直连。
    """
    _need_requests()
    if _chrome_bridge is None:
        raise ImportFailure("fetch_failed", "Chrome 登录态采集桥模块不可用。", status=422)
    platform = str(target.get("platform") or "").strip().lower()
    key = str(target.get("key") or "").strip()
    aid = str(target.get("artist_id") or target.get("id") or "").strip()
    if not aid:
        raise ImportFailure("fetch_failed", "缺少画师 ID，无法保存 Chrome 采集预览。", status=422)
    if platform not in ("pixiv", "twitter") or not key:
        raise ImportFailure("unsupported_url", "Chrome 预览仅支持 Pixiv 与 X/Twitter 主页。", status=422)
    safe = _resolve_safe_mode(safe_mode)
    profile_url = str(target.get("profile_url") or "").strip()
    if platform == "pixiv":
        handle = ""
        uid = key
        bridge_target = {"platform": "pixiv", "id": uid, "profile_url": profile_url or ("https://www.pixiv.net/users/%s" % uid)}
        dest_dir = Path(media_dir) / "imported" / aid
        label = "Pixiv"
        referer = "https://www.pixiv.net/"
    else:
        handle = key.lstrip("@").strip()
        bridge_target = {"platform": "twitter", "id": handle, "profile_url": profile_url or ("https://x.com/%s" % handle)}
        dest_dir = Path(media_dir) / "twitter" / handle.lower()
        label = "Twitter/X"
        referer = "https://x.com/"
    if not bridge_target["profile_url"]:
        bridge_target["profile_url"] = "https://www.pixiv.net/users/%s" % key if platform == "pixiv" else "https://x.com/%s" % handle
    snapshot = _snapshot_media_dir(dest_dir)
    session = None
    try:
        try:
            data = _chrome_bridge.collect(platform, bridge_target, mode="preview", limit=6)
        except Exception as exc:
            # 不在 Chrome 已连接但失败时回退旧匿名接口。
            raise ImportFailure(
                "fetch_failed",
                "Chrome 登录态采集失败：%s" % str(exc)[:240],
                status=422,
            )
        if not isinstance(data, dict):
            raise ImportFailure("fetch_failed", "Chrome 登录态采集返回的数据格式无效。", status=422)
        data_platform = str(data.get("platform") or platform).strip().lower()
        if data_platform != platform:
            raise ImportFailure("fetch_failed", "Chrome 登录态采集返回的平台不匹配（%s）。" % data_platform, status=422)
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        raw_works = data.get("works") if isinstance(data.get("works"), list) else []
        bridge_errors = data.get("errors") if isinstance(data.get("errors"), list) else []
        bridge_note = str(data.get("note") or "").strip()
        partial = bool(data.get("partial"))
        if not user and not raw_works:
            detail = "；".join(str(e) for e in bridge_errors[:2] if str(e).strip()) or bridge_note or "扩展未返回主页数据"
            raise ImportFailure("fetch_failed", "Chrome 登录态采集失败：%s" % detail[:240], status=422)
        session = requests.Session()
        proxies = _proxy_map()
        if proxies:
            session.proxies.update(proxies)
        cookie = _chrome_bridge.get_cookie(platform)
        dl_headers = {"Cookie": cookie} if cookie else None
        dl_timeout = timeout if isinstance(timeout, tuple) and len(timeout) == 2 else (8, 35)
        works = []
        used_tags = []
        skipped_sensitive = 0
        scanned_works = 0
        for raw_work in raw_works:
            if len(works) >= 6:
                break
            if not isinstance(raw_work, dict):
                continue
            if str(raw_work.get("media_type") or "").strip().casefold() == "video":
                continue
            image_url = ""
            for field in ("image_url", "original_url", "thumb_url"):
                candidate = str(raw_work.get(field) or "").strip()
                if candidate.lower().startswith(("http://", "https://")):
                    image_url = candidate
                    break
            if not image_url:
                continue
            title = _clean_title(str(raw_work.get("title") or ""))
            tags = _chrome_work_tags(raw_work)
            if safe and _chrome_work_is_sensitive(raw_work):
                skipped_sensitive += 1
                continue
            scanned_works += 1
            idx = len(works) + 1
            try:
                image_ref = _download_image(
                    session, image_url, dest_dir, "work_%d" % idx, media_dir,
                    referer=referer, headers=dl_headers, timeout=dl_timeout,
                )
            except ImportFailure:
                continue
            work_id = str(raw_work.get("work_id") or raw_work.get("id") or raw_work.get("key") or idx).strip()
            work_url = str(raw_work.get("url") or "").strip()
            if not work_url:
                if platform == "pixiv":
                    work_url = "https://www.pixiv.net/artworks/%s" % work_id.split("_p")[0]
                else:
                    work_url = "https://x.com/%s/status/%s" % (handle, work_id.split("_")[0])
            page_count = _chrome_int(raw_work.get("page_count") or raw_work.get("album_count") or 1, 0) or 1
            x_restrict = _chrome_int(raw_work.get("xRestrict"), 0)
            if not title:
                title = ("Pixiv 作品 %s" % work_id) if platform == "pixiv" else ("Twitter 作品 %d" % idx)
            likes = _parse_count(raw_work.get("likes") if raw_work.get("likes") is not None else raw_work.get("likeCount"))
            bookmarks = _parse_count(raw_work.get("bookmarks") if raw_work.get("bookmarks") is not None else raw_work.get("bookmarkCount"))
            work = {
                "image": image_ref,
                "title": title[:200],
                "likes": likes,
                "bookmarks": bookmarks,
                "url": work_url,
                "work_id": work_id,
                "create_date": str(
                    raw_work.get("created_at") or raw_work.get("create_date") or raw_work.get("createDate") or ""
                ),
                "width": _chrome_int(raw_work.get("width")),
                "height": _chrome_int(raw_work.get("height")),
                "page_count": page_count,
                "xRestrict": x_restrict,
                "original_url": image_url,
                "tags": tags,
            }
            for extra_key in ("album_id", "album_index", "album_count", "is_album", "media_index", "rating", "source", "author"):
                if extra_key in raw_work:
                    work[extra_key] = raw_work.get(extra_key)
            works.append(work)
            used_tags.extend(tags)
        if not works:
            if raw_works and safe and skipped_sensitive:
                raise ImportFailure(
                    "no_preview",
                    "Chrome 登录态采集到的作品均被安全模式过滤（%d 件），未取得可用预览图。" % skipped_sensitive,
                    status=422,
                )
            detail = "；".join(str(e) for e in bridge_errors[:2] if str(e).strip()) or bridge_note
            suffix = "：%s" % detail[:180] if detail else ""
            raise ImportFailure("no_preview", "Chrome 登录态采集未取得可用预览图%s" % suffix, status=422)

        # 头像（失败不致命）
        avatar_ref = ""
        avatar_url = str(user.get("avatar") or "").strip()
        if avatar_url.lower().startswith(("http://", "https://")):
            try:
                avatar_ref = _download_image(
                    session, avatar_url, dest_dir, "avatar", media_dir,
                    referer=referer, headers=dl_headers, timeout=(8, 22),
                )
            except ImportFailure:
                avatar_ref = ""

        stats = user.get("stats") if isinstance(user.get("stats"), dict) else {}
        followers = _parse_count(stats.get("followers"))
        following = _parse_count(stats.get("following"))
        likes_collects = _parse_count(stats.get("likes_collects"))
        posted = _parse_count(stats.get("posted")) or len(raw_works)
        if platform == "pixiv":
            handle = ""
            uid = key
            name = str(user.get("name") or user.get("userId") or "").strip() or ("Pixiv %s" % uid)
            bio = str(user.get("bio") or "").strip()
            location = str(user.get("location") or user.get("region") or "").strip()
            level_tags = []
            for tag in used_tags:
                low = tag.casefold()
                if len(tag) > 24 or _is_sensitive(tag) or tag in set(STYLE_TAG_PRESETS):
                    continue
                if any(word.casefold() in low for word in ("r-18", "r18", "r-15", "r15", "オリジナル", "original")):
                    continue
                level_tags.append(tag)
            ip_tags = _dedupe(level_tags, limit=8)
            main_tag = infer_main_tag("pixiv", name, bio, " ".join(ip_tags))
            titles = " ".join(str(w.get("title") or "") for w in works)
            style_tags = infer_style_tags("pixiv", main_tag, name, bio, titles, " ".join(used_tags))
            is_artist = True
            news = 0
        else:
            name = _clean_title(str(user.get("name") or user.get("handle") or handle)) or handle
            bio = _clean_title(str(user.get("bio") or ""))
            location = _clean_title(str(user.get("location") or ""))
            raw_tags = _dedupe(used_tags)
            ip_tags = _dedupe(
                [tag for tag in raw_tags if tag not in STYLE_TAG_PRESETS and not _is_sensitive(tag)],
                limit=8,
            )
            titles = " ".join(str(w.get("title") or "") for w in works)
            main_tag = infer_main_tag("twitter", name, bio, " ".join(raw_tags), titles)
            style_tags = infer_style_tags("twitter", main_tag, name, bio, titles, " ".join(raw_tags))
            is_artist = main_tag == "插画师"

        label_text = "Pixiv" if platform == "pixiv" else "Twitter/X"
        social_links = [{"label": "%s 主页" % ("Pixiv" if platform == "pixiv" else "Twitter/X"), "url": target.get("profile_url") or bridge_target["profile_url"]}]
        website = user.get("website")
        website_url = ""
        if isinstance(website, dict):
            website_url = str(website.get("url") or "").strip()
        elif isinstance(website, str):
            website_url = website.strip()
        if website_url and website_url.rstrip("/").casefold() != str(profile_url).rstrip("/").casefold():
            if "pixiv.net" in website_url.casefold():
                website_label = "Pixiv 主页"
            elif "twitter.com" in website_url.casefold() or "x.com" in website_url.casefold():
                website_label = "Twitter/X 链接"
            else:
                website_label = "个人网站"
            social_links.append({"label": website_label, "url": website_url})

        now = _now_text()
        raw = {
            "id": aid,
            "name": name,
            "nickname": name,
            "platform": platform,
            "platform_label": label_text,
            "profile_url": target.get("profile_url") or bridge_target["profile_url"],
            "avatar": avatar_ref,
            "bio": bio,
            "location": location,
            "stats": {
                "followers": followers,
                "following": following,
                "likes_collects": likes_collects,
                "posted": posted,
            },
            "tags": ip_tags,
            "style_tags": style_tags,
            "main_tag": main_tag,
            "category": main_tag,
            "categories": [main_tag],
            "representative_works": works,
            "social_links": social_links,
            "following_order": 9999,
            "is_following": False,
            "unread_count": 0,
            "is_artist": is_artist,
            "last_updated": now,
            "notes_note": "",
            "source": "url_import",
            "raw_import": {
                "platform": platform,
                "user_id": key if platform == "pixiv" else handle,
                "profile_url": target.get("profile_url") or bridge_target["profile_url"],
                "fetched_at": now,
                "method": "chrome_bridge",
                "candidate_count": len(raw_works),
                "selected_works": len(works),
                "scanned_works": scanned_works,
                "skipped_sensitive": skipped_sensitive,
                "partial": partial,
                "note": bridge_note,
                "errors": [str(e)[:200] for e in bridge_errors[:5]],
            },
        }
        if platform == "pixiv":
            raw["pixiv_id"] = key
        else:
            raw["handle"] = handle
            raw["twitter_id"] = str(user.get("id") or "")
        info = {
            "platform": platform,
            "platform_label": label_text,
            "user_id": key if platform == "pixiv" else handle,
            "profile_url": target.get("profile_url") or bridge_target["profile_url"],
            "works": len(works),
            "artists": name,
            "method": "chrome_bridge",
        }
        _commit_media_dir(snapshot)
        return raw, info
    except ImportFailure:
        _rollback_media_dir(dest_dir, snapshot)
        raise
    except Exception as exc:
        _rollback_media_dir(dest_dir, snapshot)
        raise ImportFailure("fetch_failed", "Chrome 登录态采集失败：%s" % _short_error(exc), status=422)
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def fetch_profile(target, media_dir, timeout=(10, 25), safe_mode=None):
    """抓取主页并下载头像/预览图；返回 (raw_artist, info)。

    task-57：Pixiv/Twitter 优先走 Chrome 登录态采集桥；扩展未连接时才回退旧公开接口。
    一旦扩展在线，Chrome 路径失败直接抛错（保留旧预览），不再匿名抓取受保护站点。
    """
    platform = str(target.get("platform") or "").strip().lower()
    if platform in ("pixiv", "twitter") and _chrome_bridge is not None:
        try:
            available = bool(_chrome_bridge.is_available())
        except Exception:
            available = False
        if available:
            return _fetch_chrome_profile(target, media_dir, timeout=timeout, safe_mode=safe_mode)
    if platform == "pixiv":
        raw, info = _fetch_pixiv(target, media_dir, timeout=timeout, safe_mode=safe_mode)
    elif platform == "twitter":
        raw, info = _fetch_twitter(target, media_dir, timeout=timeout)
    else:
        raise ImportFailure("unsupported_url", "暂不支持该平台链接。", status=422)
    if isinstance(info, dict) and platform in ("pixiv", "twitter"):
        info = dict(info)
        info["fallback"] = "chrome_bridge_unavailable"
        info["note"] = "Chrome 登录态采集通道未连接，使用旧采集方式。"
    return raw, info
