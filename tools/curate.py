#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 data/raw 的采集结果整理为 App 使用的 data/curated/artists.json。

特点：
- 初始 32 位画师（小红书 16 + Pixiv 16）来自人工复核；之后通过主页链接导入的画师
  （如 Twitter/X）会保留在 data/imported/artists.json，重建时一并并入；
- 图片统一保存为相对 data/ 的 images/... 路径；
- 再次运行时保留已有的 eagle_folder_id、eagle_item_id 和用户在 App 中修改过的
  tags / style_tags / notes_note / category / categories，避免同步覆盖手工整理结果；
- 不依赖网络，可单独运行：python tools/curate.py
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW = DATA_DIR / "raw"
IMG = DATA_DIR / "images"
CURATED = DATA_DIR / "curated" / "artists.json"
MIRROR = DATA_DIR / "imported" / "artists.json"

APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

try:
    from curated_lock import CuratedLockError, CuratedLockTimeout, acquire as acquire_curated_lock
except Exception as exc:  # pragma: no cover - 正常情况下 app/curated_lock.py 存在
    acquire_curated_lock = None
    CuratedLockError = RuntimeError  # type: ignore
    CuratedLockTimeout = RuntimeError  # type: ignore
    _LOCK_IMPORT_ERROR = exc
else:
    _LOCK_IMPORT_ERROR = None

CURATE_LOCK_TIMEOUT = 60.0


def configure_data_dir(path: str | Path | None = None) -> Path:
    """切换数据目录（默认 ARTIST_DATA_DIR 环境变量，否则 <repo>/data）。

    真实数据默认行为不变；隔离验收/测试可用 --data-dir 或 ARTIST_DATA_DIR 指向副本，
    避免重写真实 data/。可重复调用，供测试在同一进程切换目录。
    """
    global DATA_DIR, RAW, IMG, CURATED, MIRROR
    if path is None:
        env = (os.environ.get("ARTIST_DATA_DIR") or "").strip()
        base = Path(env).expanduser() if env else ROOT / "data"
    else:
        base = Path(path).expanduser()
    DATA_DIR = base.resolve()
    RAW = DATA_DIR / "raw"
    IMG = DATA_DIR / "images"
    CURATED = DATA_DIR / "curated" / "artists.json"
    MIRROR = DATA_DIR / "imported" / "artists.json"
    return DATA_DIR


configure_data_dir()

PLATFORM_LABELS = {"xiaohongshu": "小红书", "pixiv": "Pixiv", "twitter": "Twitter/X"}


def clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def to_int(value, default=0) -> int:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def rel_image(path: str | Path | None) -> str:
    """绝对/相对图片路径 → 相对 data/ 的 images/... 路径；文件不存在则返回空串。"""
    raw = str(path or "").strip()
    if not raw:
        return ""
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = DATA_DIR / candidate
    try:
        candidate = candidate.resolve()
    except OSError:
        return ""
    data_dir = DATA_DIR.resolve()
    try:
        rel = candidate.relative_to(data_dir)
    except ValueError:
        rel = None
        # 数据目录被迁移/复制到隔离位置时，raw 里记录的绝对路径可能仍指向旧 data 根；
        # 此时用路径末尾的 images/... 部分在 DATA_DIR 下重新定位，实际文件仍必须存在。
        parts = candidate.parts
        for i in range(len(parts) - 1, 0, -1):
            if parts[i] != "images":
                continue
            alt = data_dir.joinpath(*parts[i:])
            if alt.is_file():
                candidate = alt
                rel = alt.relative_to(data_dir)
            break
        if rel is None:
            return ""
    if not candidate.is_file() or rel.parts[0] != "images":
        print(f"[curate] 警告：图片不存在或不在 data/images 下：{raw}", flush=True)
        return ""
    return rel.as_posix()


def clean_bio(text: str | None, limit: int = 260) -> str:
    s = clean(text)
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ・|")
    if len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s


# ---------------------------------------------------------------------------
# 小红书 16 位：内容分类 / 标签 / 风格来自人工看图复核 + 主页简介 + 笔记标题
# ---------------------------------------------------------------------------
XHS_META = {
    1: {
        "category": "娃圈",
        "categories": ["娃圈", "生活"],
        "tags": ["BJD", "娃圈", "上新资讯", "好物测评"],
        "style_tags": ["BJD", "娃圈资讯"],
        "is_artist": False,
        "notes": "BJD 娃圈资讯账号；内容以上新资讯、开妆播报、好物测评和娃衣盘点为主。",
    },
    2: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "日常", "高智感", "视频"],
        "style_tags": ["简约", "冷感", "通勤"],
        "is_artist": False,
        "notes": "以视频穿搭为主的时尚博主，风格偏冷感、简约，常分享撞衫灵感与健身后日常。",
    },
    3: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "小个子", "极简", "古早风"],
        "style_tags": ["极简", "复古", "日常"],
        "is_artist": False,
        "notes": "小个子女生穿搭博主，擅长古早日常、微喇牛仔裤与修身极简搭配。",
    },
    4: {
        "category": "游戏/资讯",
        "categories": ["游戏/资讯", "游戏"],
        "tags": ["无限暖暖", "游戏资讯", "换装", "实机演示"],
        "style_tags": ["3D换装", "治愈", "幻想"],
        "is_artist": False,
        "notes": "《无限暖暖》官方资讯账号，发布版本实机、主题曲访谈与游戏美学内容。",
    },
    5: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "森系", "复古", "日杂"],
        "style_tags": ["森系", "复古", "日杂"],
        "is_artist": False,
        "notes": "165cm 读研穿搭博主，偏爱古早日杂、植物系与木质调 Outfits。",
    },
    6: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "舞蹈", "甜辣", "视频"],
        "style_tags": ["甜辣", "元气", "日常"],
        "is_artist": False,
        "notes": "分享穿搭与舞蹈的博主，视频风格元气、甜辣，注重造型与镜头氛围。",
    },
    7: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "小个子", "变装", "微胖"],
        "style_tags": ["多变", "甜酷", "日常"],
        "is_artist": False,
        "notes": "160cm 小个子穿搭博主，风格多变，常用变装与体型展示分享搭配。",
    },
    8: {
        "category": "Coser",
        "categories": ["Coser", "cosplay"],
        "tags": ["Coser", "铃兰", "明日方舟", "二次元"],
        "style_tags": ["清新", "可爱", "还原"],
        "is_artist": False,
        "notes": "Coser，以《明日方舟》铃兰等角色为主，作品清新可爱、角色还原度高。",
    },
    9: {
        "category": "Coser",
        "categories": ["Coser", "cosplay"],
        "tags": ["Coser", "海老冢智", "二次元", "漫展"],
        "style_tags": ["帅气", "还原", "日系"],
        "is_artist": False,
        "notes": "Coser，长期出《少女乐队》海老冢智等角色，作品还原度高，也参与漫展与约稿。",
    },
    10: {
        "category": "插画师",
        "categories": ["插画师", "插画"],
        "tags": ["插画师", "日本画", "原创", "展览"],
        "style_tags": ["手绘", "综合材料", "写意"],
        "is_artist": True,
        "notes": "中国美术学院玻璃专业本科、日本画硕士；分享原创绘画、展览与创作日常。",
    },
    11: {
        "category": "游戏/资讯",
        "categories": ["游戏/资讯", "游戏"],
        "tags": ["游戏资讯", "明日方舟", "视频", "整活"],
        "style_tags": ["轻松", "整活", "资讯"],
        "is_artist": False,
        "notes": "游戏资讯/整活视频博主，内容围绕明日方舟等游戏，风格轻松幽默。",
    },
    12: {
        "category": "穿搭",
        "categories": ["穿搭", "颜值", "旅行"],
        "tags": ["穿搭", "颜值", "旅行", "视频"],
        "style_tags": ["旅行", "精致", "氛围感"],
        "is_artist": False,
        "notes": "以旅行和颜值穿搭视频为主，画面精致、氛围感强；笔记标题较少，以视频封面呈现。",
    },
    13: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "日系", "古早", "AI虚拟人"],
        "style_tags": ["日系", "甜美", "古早"],
        "is_artist": False,
        "notes": "日系甜美风穿搭博主，内容以古早感裙装、变装视频为主，主页标注 AI 虚拟人。",
    },
    14: {
        "category": "插画师",
        "categories": ["插画师", "插画"],
        "tags": ["插画师", "OC", "和洋折衷", "原创"],
        "style_tags": ["国风", "装饰", "手绘"],
        "is_artist": True,
        "notes": "OC 主理人/插画师，原创角色「大闺女」系列，风格融合和洋折衷与装饰性绘画。",
    },
    15: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "古早", "书呆子", "小个子"],
        "style_tags": ["古早", "清冷", "文艺"],
        "is_artist": False,
        "notes": "158cm 穿搭博主，偏好古早日系、书呆子感与剑与十字架等主题造型。",
    },
    16: {
        "category": "穿搭",
        "categories": ["穿搭", "时尚"],
        "tags": ["穿搭", "日常", "多风格", "闺蜜"],
        "style_tags": ["时髦", "日常", "混搭"],
        "is_artist": False,
        "notes": "166cm 多风格穿搭博主，喜欢尝试不同造型，常与闺蜜主题分享搭配。",
    },
}

# ---------------------------------------------------------------------------
# Pixiv 16 位（保留 8 + 备选补位 8）；tags 由作品标签精选，风格为人工复核
# ---------------------------------------------------------------------------
PIXIV_KEEP = [1, 2, 3, 4, 6, 7, 13, 16]
PIXIV_EXTRA = [18, 19, 24, 25, 27, 28, 32, 33]
PIXIV_META = {
    1: {
        "tags": ["明日方舟", "重返未来1999", "绝区零", "缪尔赛思", "苏芙比", "插画"],
        "style_tags": ["日系", "同人", "角色插画"],
        "notes": "Pixiv 关注画师，主画《明日方舟》《重返未来1999》《绝区零》等游戏同人，角色辨识度高、色彩干净。",
    },
    2: {
        "tags": ["明日方舟", "狐娘", "霜叶", "黑丝", "角色插画"],
        "style_tags": ["日系", "同人", "兽耳"],
        "notes": "业余插画师，主画《明日方舟》霜叶等角色同人，偏日系、兽耳与角色立绘。",
    },
    3: {
        "tags": ["无职转生", "为美好的世界献上祝福", "明日方舟", "洛茜", "同人"],
        "style_tags": ["日系", "同人", "AI辅助"],
        "notes": "Komachan，AI + PS 辅助创作的同人画师，涉猎《无职转生》《为美好的世界献上祝福》等作品；本页仅保留非敏感作品。",
    },
    4: {
        "tags": ["BLACKSOULS", "小红帽", "MiSide", "童话", "暗黑"],
        "style_tags": ["暗黑", "童话", "厚涂"],
        "notes": "月更型插画师，作品多围绕《BLACKSOULS》《小红帽》《MiSide》等暗黑童话题材。",
    },
    6: {
        "tags": ["VTuber", "猫耳", "制服", "金发", "清新"],
        "style_tags": ["日系", "清新", "VTuber"],
        "notes": "日本插画师，常画 VTuber 与原创少女角色，偏爱猫耳、制服、金发与夏日清爽配色；有个人官网 rucaco.art。",
    },
    7: {
        "tags": ["蔚蓝档案", "砂狼白子", "阿慈谷日富美", "风景", "星空"],
        "style_tags": ["日系", "清新", "校园"],
        "notes": "《蔚蓝档案》同人画师，常画砂狼白子、阿慈谷日富美等角色，搭配星空与风景背景，画面清透。",
    },
    13: {
        "tags": ["明日方舟", "兽耳", "OC", "铃兰", "盐酱"],
        "style_tags": ["兽耳", "日系", "AI辅助"],
        "notes": "AI 绘画爱好者 / 平面设计师 / 3D 建模师，主画《明日方舟》兽耳角色与原创 OC，X 同步更新。",
    },
    16: {
        "tags": ["原创", "小马", "女の子", "可爱"],
        "style_tags": ["日系", "原创", "可爱"],
        "notes": "Pixiv 关注画师，以原创少女与小马主题为主，画面轻快可爱。",
    },
    18: {
        "tags": ["明日方舟", "Arknights", "AI生成", "同人"],
        "style_tags": ["日系", "同人", "AI辅助"],
        "notes": "《明日方舟》同人画师，Rank 18 备选；作品多为干员同人（含 AI 生成参与），本次精选 2 件。",
    },
    19: {
        "tags": ["DeepSeek", "拟人化", "HELLDIVERS", "兵器拟人", "立绘"],
        "style_tags": ["拟人", "立绘", "AI辅助"],
        "notes": "拟人化/立绘画师，代表作有 DeepSeek 拟人、《HELLDIVERS》兵器拟人系列，公开标注 AI 辅助。",
    },
    24: {
        "tags": ["明日方舟", "艾雅法拉", "角", "兽耳", "同人"],
        "style_tags": ["日系", "同人", "兽耳"],
        "notes": "喜欢独立游戏与《明日方舟》的插画师，代表作多画艾雅法拉、纯烬艾雅法拉，兽耳与角元素鲜明。",
    },
    25: {
        "tags": ["明日方舟", "德克萨斯", "拉普兰德", "双狼", "同人"],
        "style_tags": ["日系", "同人", "角色插画"],
        "notes": "《明日方舟》同人画师，擅长德克萨斯、拉普兰德「双狼」等角色，也接约稿；画面完成度高。",
    },
    27: {
        "tags": ["碧蓝航线", "蔚蓝档案", "江风", "仲正一花", "兽耳"],
        "style_tags": ["日系", "同人", "兽耳"],
        "notes": "《碧蓝航线》《蔚蓝档案》同人画师，常画江风、仲正一花等兽耳角色，也做技能图标与像素风设计。",
    },
    28: {
        "tags": ["原神", "菲谢尔", "蔚蓝档案", "婚纱", "唯美"],
        "style_tags": ["日系", "同人", "唯美"],
        "notes": "同人插画师，代表作《原神》菲谢尔婚纱与《蔚蓝档案》砂狼白子，画面唯美、光影细腻；微博/Twitter 同名。",
    },
    32: {
        "tags": ["刻之伊什塔利亚", "影之诗", "游戏插画", "幻想"],
        "style_tags": ["日系", "幻想", "游戏插画"],
        "notes": "韩国插画师，长期为《影之诗》《刻之伊什塔利亚》等游戏绘制商业卡牌与角色插画，幻想题材见长。",
    },
    33: {
        "tags": ["原创", "兔耳", "少女", "可爱"],
        "style_tags": ["日系", "原创", "可爱"],
        "notes": "Pixiv 关注画师，以原创少女、兔耳与犬系元素为主，画面柔软清透；本次精选 3 件。",
    },
}

REGION_MAP = {
    "China": "中国",
    "Japan": "日本",
    "United States": "美国",
    "Germany": "德国",
    "国際": "国际",
    "国际": "国际",
}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build_xhs(existing_by_id: dict, now: str) -> list[dict]:
    raw = load_json(RAW / "xhs_profiles.json")
    users = raw.get("users") or []
    by_index = {int(u.get("index") or i + 1): u for i, u in enumerate(users)}
    out = []
    for idx in sorted(XHS_META):
        u = by_index.get(idx)
        if not u:
            print(f"[curate] 警告：缺少小红书 #{idx}", flush=True)
            continue
        meta = XHS_META[idx]
        uid = u["user_id"]
        inter = u.get("interactions") or {}
        avatar = rel_image(u.get("avatar_file")) or f"images/xhs/{uid}/avatar.jpg"
        notes = []
        for j, n in enumerate(u.get("selected_notes") or [], 1):
            image = rel_image(n.get("cover_file"))
            if not image:
                continue
            title = clean(n.get("title"))
            if not title:
                title = f"旅行氛围视频 {j}" if idx == 12 else f"视频笔记 {j}"
            notes.append({
                "image": image,
                "title": title,
                "likes": to_int(n.get("liked_count")),
                "url": f"https://www.xiaohongshu.com/explore/{n.get('note_id')}",
                "note_id": str(n.get("note_id") or ""),
            })
        artist = {
            "id": f"xhs_{uid}",
            "name": clean(u.get("nickname")),
            "platform": "xiaohongshu",
            "platform_label": "小红书",
            "profile_url": f"https://www.xiaohongshu.com/user/profile/{uid}",
            "avatar": avatar,
            "bio": clean(u.get("desc")),
            "location": clean(u.get("ip_location")),
            "stats": {
                "followers": to_int(inter.get("fans")),
                "following": to_int(inter.get("follows")),
                "likes_collects": to_int(inter.get("interaction")),
                "posted": to_int(u.get("posted")),
            },
            "tags": meta["tags"],
            "style_tags": meta["style_tags"],
            "main_tag": meta["category"],
            "representative_works": notes,
            "social_links": [{"label": "小红书主页", "url": f"https://www.xiaohongshu.com/user/profile/{uid}"}],
            "following_order": int(u.get("index") or idx),
            "unread_count": 0,
            "is_artist": meta["is_artist"],
            "is_following": False,
            "last_updated": now,
            "notes_note": meta["notes"],
            "source": "独立建档 · 初始精选",
            "category": meta["category"],
            "categories": meta["categories"],
            "eagle_folder_id": "",
        }
        _preserve_existing(artist, existing_by_id.get(artist["id"]), editable={"tags", "style_tags", "main_tag", "notes_note", "category", "categories", "eagle_folder_id"})
        out.append(artist)
    return out


def _extract_twitter(comment: str) -> list[dict]:
    links = []
    for url in re.findall(r"https?://(?:twitter|x)\.com/[A-Za-z0-9_]+", comment or ""):
        links.append({"label": "Twitter", "url": url})
    return links


def _social_links(record: dict, uid: str) -> list[dict]:
    links = [{"label": "Pixiv 主页", "url": f"https://www.pixiv.net/users/{uid}"}]
    social = record.get("social")
    items = []
    if isinstance(social, dict):
        items = list(social.items())
    elif isinstance(social, list):
        items = [(str(x.get("type") or x.get("label") or "social"), x) for x in social if isinstance(x, dict)]
    seen = {link["url"] for link in links}
    for name, val in items:
        url = val.get("url") if isinstance(val, dict) else str(val)
        if not url or url in seen:
            continue
        label = {"twitter": "Twitter", "pawoo": "Pawoo", "weibo": "微博", "facebook": "Facebook"}.get(str(name).lower(), str(name).title())
        links.append({"label": label, "url": url})
        seen.add(url)
    webpage = clean(record.get("webpage"))
    if webpage and webpage not in seen:
        label = "微博" if "weibo.com" in webpage else "个人网站"
        links.append({"label": label, "url": webpage})
        seen.add(webpage)
    # 部分画师只在简介里写了 Twitter，social 字段为空
    for link in _extract_twitter(record.get("comment") or ""):
        if link["url"] not in seen:
            links.append(link)
            seen.add(link["url"])
    return links


def build_pixiv(existing_by_id: dict, now: str) -> list[dict]:
    orig = {int(u["index"]): u for u in load_json(RAW / "pixiv_profiles.json").get("users") or []}
    extra = {int(u["index"]): u for u in load_json(RAW / "pixiv_extra_profiles.json").get("users") or []}
    out = []
    for idx in PIXIV_KEEP + PIXIV_EXTRA:
        u = orig.get(idx) if idx in PIXIV_KEEP else extra.get(idx)
        if not u:
            print(f"[curate] 警告：缺少 Pixiv #{idx}", flush=True)
            continue
        meta = PIXIV_META[idx]
        uid = str(u["user_id"])
        works = []
        for j, w in enumerate(u.get("selected_works") or [], 1):
            image = rel_image(w.get("image_file"))
            if not image:
                continue
            title = clean(w.get("title"))
            if not title or title.lower() in ("no title", "無題", "无题"):
                title = "无题" if title.lower() in ("no title", "無題", "无题") else f"作品 {j}"
            works.append({
                "image": image,
                "title": title,
                "likes": to_int(w.get("likes")),
                "bookmarks": to_int(w.get("bookmarks")),
                "url": w.get("url") or f"https://www.pixiv.net/artworks/{w.get('id')}",
                "work_id": str(w.get("id") or ""),
            })
        # 头像：Aira 的 Pixiv 头像是默认 no_profile，本地保留同名占位图
        avatar = rel_image(u.get("avatar_file"))
        if not avatar and idx == 7:
            avatar = rel_image(IMG / "pixiv" / uid / "avatar.png")
        region = (u.get("region") or {}).get("name")
        location = REGION_MAP.get(region or "", clean(region))
        wc = u.get("work_counts") or {}
        posted = sum(to_int(v) for v in wc.values()) if isinstance(wc, dict) else 0
        if not posted:
            posted = len(u.get("top_works") or [])
        artist = {
            "id": f"pixiv_{uid}",
            "name": clean(u.get("nickname")),
            "platform": "pixiv",
            "platform_label": "Pixiv",
            "profile_url": f"https://www.pixiv.net/users/{uid}",
            "avatar": avatar,
            "bio": clean_bio(u.get("comment")) or meta["notes"],
            "location": location,
            "stats": {
                "followers": 0,
                "following": to_int(u.get("following_count")),
                "likes_collects": sum(w["bookmarks"] for w in works),
                "posted": posted,
            },
            "pixiv_id": u.get("pixiv_id") or "",
            "tags": meta["tags"],
            "style_tags": meta["style_tags"],
            "main_tag": "插画师",
            "representative_works": works,
            "social_links": _social_links(u, uid),
            "following_order": int(u.get("index") or idx),
            "unread_count": 0,
            "is_artist": True,
            "is_following": False,
            "last_updated": now,
            "notes_note": meta["notes"],
            "source": "独立建档 · 初始精选" if idx in PIXIV_KEEP else "独立建档 · 备选补位",
            "category": "插画师",
            "categories": ["插画师", "插画"],
            "eagle_folder_id": "",
        }
        _preserve_existing(artist, existing_by_id.get(artist["id"]), editable={"tags", "style_tags", "main_tag", "notes_note", "category", "categories", "eagle_folder_id"})
        out.append(artist)
    return out


def _preserve_existing(artist: dict, old: dict | None, editable: set[str]) -> None:
    """保留人工/历史字段，尤其是 Eagle 文件夹 ID 与作品 item ID。"""
    if not old:
        return
    for key in editable:
        if key in old and old[key] not in (None, ""):
            artist[key] = old[key]
    # v2：爬虫目标/统计与自定义链接属于用户数据，重建档案时必须原样保留（含空值）。
    # 文件夹归属、收藏、置顶同样只能由用户在 App 中修改，重建时无条件保留（含空值/False）。
    for key in (
        "crawler_targets", "crawler_count", "crawler_last", "custom_links",
        "folder_id", "is_favorite", "is_pinned", "color",
    ):
        if key in old:
            artist[key] = copy.deepcopy(old[key])
    # DSH 自动分类/人工细分结果：重建档案时无条件保留（含空 sub_tags、未分类）。
    for key in ("classification", "classified_by", "classified_at"):
        if key in old:
            artist[key] = copy.deepcopy(old[key])
    if "sub_tags" in old:
        old_sub = old.get("sub_tags")
        artist["sub_tags"] = copy.deepcopy(old_sub) if isinstance(old_sub, list) else []
    if "main_tag" in old and old.get("main_tag") not in (None, ""):
        artist["main_tag"] = copy.deepcopy(old["main_tag"])
    if "category" in old and old.get("category") not in (None, ""):
        artist["category"] = copy.deepcopy(old["category"])
    if "categories" in old and isinstance(old.get("categories"), list):
        artist["categories"] = copy.deepcopy(old["categories"])
    if "eagle_folder_id" in old:
        artist["eagle_folder_id"] = old.get("eagle_folder_id") or ""
    # following（关注列表导入）字段：重建档案时保留导入时间、最后预览时间与来源信息。
    for key in ("imported_at", "preview_updated_at"):
        if old.get(key) and not artist.get(key):
            artist[key] = old[key]
    old_raw = old.get("raw_import") if isinstance(old.get("raw_import"), dict) else {}
    if old_raw.get("imported_via") == "following":
        new_raw = artist.get("raw_import") if isinstance(artist.get("raw_import"), dict) else {}
        merged = copy.deepcopy(old_raw)
        for k, v in new_raw.items():
            if v not in (None, "", []):
                merged[k] = copy.deepcopy(v)
        # 新档案若丢失 following 标记，仍保留旧标记
        merged.setdefault("imported_via", "following")
        artist["raw_import"] = merged
    # 原始采集的头像路径可能已迁移/失效（例如导入器把头像存到 images/imported/），
    # 重建档案时若新路径解析为空，保留已有的有效头像，避免把有图变成占位。
    if not artist.get("avatar") and old.get("avatar"):
        artist["avatar"] = old["avatar"]
    old_works = {}
    for w in old.get("representative_works") or []:
        if not isinstance(w, dict):
            continue
        key = str(w.get("note_id") or w.get("work_id") or w.get("url") or w.get("image") or "")
        if key:
            old_works[key] = w
    for w in artist.get("representative_works") or []:
        key = str(w.get("note_id") or w.get("work_id") or w.get("url") or w.get("image") or "")
        prior = old_works.get(key)
        if prior and prior.get("eagle_item_id"):
            w["eagle_item_id"] = prior["eagle_item_id"]


def build_imported(existing_by_id: dict, now: str) -> list[dict]:
    """保留已导入的画师（Twitter/X 及其他非初始来源）。"""
    out: list[dict] = []
    seen: set[str] = set()
    for aid, old in existing_by_id.items():
        if not isinstance(old, dict):
            continue
        platform = clean(old.get("platform")).lower()
        if old.get("source") == "url_import" or platform not in ("xiaohongshu", "pixiv"):
            out.append(copy.deepcopy(old))
            seen.add(str(aid))
    if not MIRROR.is_file():
        return out
    try:
        mirror = load_json(MIRROR)
    except Exception as exc:
        print(f"[curate] 导入镜像读取失败，忽略：{exc}", flush=True)
        return out
    for index, item in enumerate((mirror or {}).get("artists") or []):
        if not isinstance(item, dict):
            continue
        aid = clean(item.get("id")) or ("imported_%03d" % (index + 1))
        if aid in seen:
            continue
        platform = clean(item.get("platform")).lower() or "unknown"
        raw_import = copy.deepcopy(item.get("raw_import")) if isinstance(item.get("raw_import"), dict) else {}
        following_item = raw_import.get("imported_via") == "following"
        # 关注列表可能导入任意平台（含 pixiv / xiaohongshu）；这些条目不归属初始 build_xhs/build_pixiv。
        if platform in ("xiaohongshu", "pixiv") and not following_item:
            continue  # 初始来源由 build_xhs / build_pixiv 负责
        seen.add(aid)
        main_tag = clean(item.get("main_tag")) or clean(item.get("category")) or "未分类"
        categories = [clean(c) for c in (item.get("categories") or []) if clean(c)]
        if main_tag not in categories:
            categories = [main_tag] + categories
        stats_raw = item.get("stats") if isinstance(item.get("stats"), dict) else {}
        works = []
        for work in (item.get("representative_works") or [])[:6]:
            if not isinstance(work, dict):
                continue
            work = copy.deepcopy(work)
            work["image"] = str(work.get("image") or "").strip()
            works.append(work)
        artist = {
            "id": aid,
            "name": clean(item.get("name") or item.get("nickname")) or "未命名画师",
            "nickname": clean(item.get("nickname") or item.get("name")),
            "platform": platform,
            "platform_label": clean(item.get("platform_label")) or PLATFORM_LABELS.get(platform, platform),
            "profile_url": clean(item.get("profile_url")),
            "twitter_id": clean(item.get("twitter_id")),
            "handle": clean(item.get("handle")),
            "avatar": str(item.get("avatar") or "").strip(),
            "bio": clean(item.get("bio")),
            "location": clean(item.get("location")),
            "stats": {
                "followers": to_int(stats_raw.get("followers")),
                "following": to_int(stats_raw.get("following")),
                "likes_collects": to_int(stats_raw.get("likes_collects")),
                "posted": to_int(stats_raw.get("posted")),
            },
            "tags": [clean(t) for t in (item.get("tags") or []) if clean(t)],
            "style_tags": [clean(t) for t in (item.get("style_tags") or []) if clean(t)],
            "main_tag": main_tag,
            "category": main_tag,
            "categories": categories,
            "representative_works": works,
            "social_links": [l for l in (item.get("social_links") or []) if isinstance(l, dict)],
            "following_order": to_int(item.get("following_order"), 9999) if following_item else 9999,
            "is_following": False,
            "unread_count": 0,
            "is_artist": bool(item.get("is_artist", main_tag == "插画师")),
            "last_updated": clean(item.get("last_updated")) or now,
            "notes_note": str(item.get("notes_note") or ""),
            "source": "url_import",
            "raw_import": raw_import,
            "aliases": [clean(a) for a in (item.get("aliases") or []) if clean(a)],
            "imported_at": clean(item.get("imported_at")),
            "preview_updated_at": clean(item.get("preview_updated_at")),
            "eagle_folder_id": clean(item.get("eagle_folder_id")),
            "folder_id": clean(item.get("folder_id")),
            "is_favorite": item.get("is_favorite") if isinstance(item.get("is_favorite"), bool) else False,
            "is_pinned": item.get("is_pinned") if isinstance(item.get("is_pinned"), bool) else False,
            "color": item.get("color") if isinstance(item.get("color"), str) else "",
        }
        for key in ("crawler_targets", "crawler_count", "crawler_last", "custom_links"):
            if key in item:
                artist[key] = copy.deepcopy(item[key])
        _preserve_existing(artist, existing_by_id.get(aid), editable=set())
        out.append(artist)
    return out


def build_curated(now: str | None = None) -> dict:
    now = now or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing_by_id = {}
    if CURATED.is_file():
        try:
            for a in load_json(CURATED).get("artists") or []:
                if isinstance(a, dict) and a.get("id"):
                    existing_by_id[a["id"]] = a
        except Exception as exc:  # 损坏的旧文件不阻断重建
            print(f"[curate] 旧 curated 读取失败，忽略：{exc}", flush=True)
    artists = build_xhs(existing_by_id, now) + build_pixiv(existing_by_id, now) + build_imported(existing_by_id, now)
    artists.sort(key=lambda a: (a["following_order"], a["platform"]))
    total_following = sum(a["stats"]["following"] for a in artists)
    total_works = sum(len(a["representative_works"]) for a in artists)
    artist_count = sum(1 for a in artists if a["is_artist"])
    doc = {
        "generated_at": now,
        "preview_note": "初始档案由小红书与 Pixiv 的 32 位创作者精选整理而来；之后可直接输入 Pixiv / Twitter(X) 主页链接新增画师，每位保留最多 6 张全年龄预览图，主标签与细分类目可手动调整。",
        "stats": {
            "total_artists": len(artists),
            "artists": artist_count,
            "influencers": len(artists) - artist_count,
            "platforms": {
                platform: sum(1 for a in artists if a["platform"] == platform)
                for platform in sorted({a["platform"] for a in artists})
            },
            "total_works": total_works,
            "total_following": total_following,
        },
        "artists": artists,
    }
    return doc


def write_curated(doc: dict) -> None:
    CURATED.parent.mkdir(parents=True, exist_ok=True)
    tmp = CURATED.with_suffix(".json.tmp")
    data = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    tmp.replace(CURATED)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="整理画师精选数据 data/curated/artists.json")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--data-dir", default=None, help="隔离数据目录（默认 ARTIST_DATA_DIR 或 <repo>/data）")
    args = parser.parse_args(argv)
    if args.data_dir:
        configure_data_dir(args.data_dir)
    else:
        configure_data_dir()
    if acquire_curated_lock is None:
        print("[curate] 无法加载 app/curated_lock.py（%s）；为保护并发写入，本次未写回，旧数据保持不变。" % _LOCK_IMPORT_ERROR, flush=True)
        return 1
    try:
        lock = acquire_curated_lock(curated_file=CURATED, timeout=CURATE_LOCK_TIMEOUT)
    except CuratedLockTimeout:
        print("[curate] 等待 curated 共享写锁超时（%.0fs），本次未写回，旧数据保持不变（可能正有分类写回，请稍后重试）。" % CURATE_LOCK_TIMEOUT, flush=True)
        return 1
    except CuratedLockError as exc:
        print("[curate] 获取 curated 共享写锁失败（%s），本次未写回，旧数据保持不变。" % exc, flush=True)
        return 1
    try:
        # 在共享写锁内重新读取最新 curated / mirror / raw 并重建，避免覆盖 DSH/用户并发写入。
        with lock:
            doc = build_curated()
            write_curated(doc)
    except CuratedLockError as exc:
        print("[curate] curated 共享写锁异常（%s）；本次重建未完成，请检查后重试。" % exc, flush=True)
        return 1
    except Exception as exc:
        print("[curate] 重建或写入失败，旧数据保持不变：%s" % exc, flush=True)
        import traceback
        traceback.print_exc()
        return 1
    empty_avatar = [a["name"] for a in doc["artists"] if not a.get("avatar")]
    empty_works = [a["name"] for a in doc["artists"] if not a.get("representative_works")]
    print(f"[curate] 已写入 {CURATED}")
    print(f"[curate] 画师 {len(doc['artists'])} 位（插画师 {doc['stats']['artists']}，其他 {doc['stats']['influencers']}），作品 {doc['stats']['total_works']} 件", flush=True)
    if empty_avatar:
        print(f"[curate] 警告：无头像：{', '.join(empty_avatar)}", flush=True)
    if empty_works:
        print(f"[curate] 警告：无作品：{', '.join(empty_works)}", flush=True)
    if not args.quiet:
        for a in doc["artists"]:
            print(f"  {a['following_order']:>2} {a['platform']:<11} {a['category']:<5} {a['name']}  works={len(a['representative_works'])}  avatar={'ok' if a['avatar'] else 'MISSING'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
