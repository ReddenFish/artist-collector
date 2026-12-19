# -*- coding: utf-8 -*-
"""插画师二级分类（内容题材 / 画风）的统一定义。

本模块同时供 HTTP API、前端（经 /api/categories）、DSH 自动分类与测试使用，
不依赖 Flask/标准库之外的第三方包，也不读取任何数据文件。

约定
----
* ``MAIN_TAGS``：五个主标签（竖排导航 / 主分类）。
* ``SUBGROUPS``：有序映射 ``key -> {key, label, items}``：
  - ``subject`` / ``内容题材``：画面主要画什么；
  - ``style``   / ``画风``  ：怎么画。
* 次分类标签是纯名称列表（``sub_tags``），不再存分组字段；分组由本模块的
  ``SUBTAG_GROUP`` 查表得到。插画师以外的档案也可以保存次分类，但界面只对
  ``main_tag == "插画师"`` 的档案展示/编辑（由调用方决定）。
* 用户可自定义次分类（不在内置列表中的名称），统一规范化后保留原名。
"""

from __future__ import annotations

import re
import unicodedata

MAIN_TAGS = ["插画师", "穿搭", "Coser", "游戏/资讯", "未分类"]

# 用户可见的主标签文案（与 canonical 取值分离；真实数据 / DSH / 兼容 API 仍使用
# MAIN_TAGS 的取值）。``画师`` 是统一的主标签显示名，不再向用户显示「插画师」。
MAIN_TAG_LABELS = {
    "插画师": "画师",
    "穿搭": "穿搭",
    "Coser": "Coser",
    "游戏/资讯": "游戏/资讯",
    "未分类": "未分类",
}

# 主标签别名（兼容旧数据/用户输入；大小写不敏感）。未列出的取值一律拒绝。
_MAIN_TAG_ALIASES = {
    "插画师": "插画师", "插画": "插画师", "画师": "插画师", "画家": "插画师",
    "插畫師": "插画师", "artist": "插画师", "illustrator": "插画师",
    "穿搭": "穿搭", "时尚": "穿搭", "搭配": "穿搭", "outfit": "穿搭", "fashion": "穿搭",
    "coser": "Coser", "cos": "Coser", "cosplay": "Coser", "角色扮演": "Coser",
    "游戏/资讯": "游戏/资讯", "游戏资讯": "游戏/资讯", "游戏": "游戏/资讯",
    "资讯": "游戏/资讯", "game": "游戏/资讯", "game/news": "游戏/资讯", "game news": "游戏/资讯",
    "未分类": "未分类", "其他": "未分类", "其它": "未分类", "other": "未分类",
    "uncategorized": "未分类",
}

SUBJECT_ITEMS = [
    "人物插画",
    "人物场景",
    "人物立绘",
    "纯场景",
    "概念设计",
    "同人",
    "原创",
    "Q版/萌系",
    "机械/科幻",
    "奇幻/怪兽",
    "漫画/分镜",
]

STYLE_ITEMS = [
    "日系",
    "厚涂",
    "赛璐璐/平涂",
    "水彩/绘本",
    "极简/线稿",
    "暗黑/哥特",
    "复古/怀旧",
    "时尚/潮流",
    "清新/治愈",
    "写实",
]

# 有序映射（Python 3.7+ dict 保序）；每项自带 key/label/items，序列化时可直接返回。
SUBGROUPS = {
    "subject": {"key": "subject", "label": "内容题材", "items": list(SUBJECT_ITEMS)},
    "style": {"key": "style", "label": "画风", "items": list(STYLE_ITEMS)},
}

SUBGROUP_KEYS = list(SUBGROUPS.keys())
ALL_SUBTAGS = list(SUBJECT_ITEMS) + list(STYLE_ITEMS)

# 内置标签 → 分组 key。自定义标签不在此表中。
SUBTAG_GROUP = {}
for _item in SUBJECT_ITEMS:
    SUBTAG_GROUP[_item] = "subject"
for _item in STYLE_ITEMS:
    SUBTAG_GROUP[_item] = "style"
del _item

# 内置标签的规范化查表（大小写不敏感；例如 "q版/萌系" -> "Q版/萌系"）。
_BUILTIN_LOOKUP = {item.casefold(): item for item in ALL_SUBTAGS}

MAX_SUB_TAGS = 10
MAX_SUBTAG_LEN = 16

# 连续的 Unicode 空白（含全角空格）折叠成单个普通空格。
_WS_RE = re.compile(r"\s+", re.UNICODE)


def _is_control_char(ch):
    """控制字符（Cc：C0/C1 控制、换行、制表、NUL 等）与代理/私用等不可见字符。"""
    return unicodedata.category(ch) in ("Cc", "Cs", "Co", "Cn")


def _clean_subtag_text(item):
    """校验并清洗单个次分类字符串；返回清洗后的名称（可能为空串）。"""
    if not isinstance(item, str):
        raise ValueError("次分类数组中的每一项都必须是字符串。")
    for ch in item:
        if _is_control_char(ch):
            raise ValueError("次分类不能包含控制字符或不可见字符。")
    text = _WS_RE.sub(" ", item.strip())
    if not text:
        return ""
    # 先查内置项（大小写不敏感映射回内置原名），未知自定义保留原文。
    canonical = _BUILTIN_LOOKUP.get(text.casefold())
    if canonical is not None:
        text = canonical
    if len(text) > MAX_SUBTAG_LEN:
        raise ValueError("单个次分类最多 %d 个字符（当前「%s」%d 个字符）。" % (MAX_SUBTAG_LEN, text[:20], len(text)))
    return text


def normalize_sub_tags(value):
    """规范化次分类列表。

    规则：
    * 只接受 list/tuple（``None`` 视为 []）；字符串、数字、dict 等一律报错；
    * 每项必须为字符串；含控制字符（Cc/Cs/Co/Cn）报错；
    * 去首尾空白、内部连续空白折叠为单个空格；空项直接忽略；
    * 内置项（大小写不敏感）归一为内置原名，未知自定义保留原文；
    * 按 casefold 去重并保持首次出现顺序；
    * 单条清洗后长度必须 ≤ 16；去重后数量必须 ≤ 10。

    返回新的 ``list[str]``；任何非法输入抛 ``ValueError``（中文消息）。
    """
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError("sub_tags 必须是字符串数组（列表）。")
    cleaned = []
    seen = set()
    for item in value:
        text = _clean_subtag_text(item)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    if len(cleaned) > MAX_SUB_TAGS:
        raise ValueError("次分类最多 %d 个（当前 %d 个，去重后仍超出）。" % (MAX_SUB_TAGS, len(cleaned)))
    return cleaned


def validate_sub_tags(value):
    """校验并返回规范化后的次分类列表；不合法时抛 ``ValueError``。"""
    return normalize_sub_tags(value)


def _normalize_text(value):
    if not isinstance(value, str):
        return ""
    return _WS_RE.sub(" ", value.strip())


def normalize_main_tag(value):
    """把主标签归一化为 ``MAIN_TAGS`` 中的取值；无法识别返回空串。"""
    if not isinstance(value, str):
        return ""
    text = _normalize_text(value)
    if not text:
        return ""
    if text in MAIN_TAGS:
        return text
    return _MAIN_TAG_ALIASES.get(text.casefold(), "")


def is_builtin_subtag(name):
    """是否为内置次分类（任意大小写形式都算）。"""
    return isinstance(name, str) and _WS_RE.sub(" ", name.strip()).casefold() in _BUILTIN_LOOKUP


def subtag_group(name):
    """返回内置次分类所属分组 key（subject/style）；自定义返回 None。"""
    if not isinstance(name, str):
        return None
    canonical = _BUILTIN_LOOKUP.get(_WS_RE.sub(" ", name.strip()).casefold())
    if canonical is None:
        return None
    return SUBTAG_GROUP.get(canonical)


def _iter_artist_subtags(artists):
    """容错地遍历档案中的 sub_tags；脏数据不会让统计接口崩溃。"""
    if artists is None:
        return
    try:
        iterator = iter(artists)
    except TypeError:
        return
    for artist in iterator:
        if not isinstance(artist, dict):
            continue
        raw = artist.get("sub_tags")
        if raw is None:
            continue
        try:
            tags = normalize_sub_tags(raw)
        except ValueError:
            # 历史脏数据：逐项尽量提取合法字符串，保证计数不整体失败。
            tags = []
            if isinstance(raw, (list, tuple)):
                seen = set()
                for item in raw:
                    try:
                        text = _clean_subtag_text(item)
                    except ValueError:
                        continue
                    if not text or text.casefold() in seen:
                        continue
                    seen.add(text.casefold())
                    tags.append(text)
        for tag in tags:
            yield tag


def custom_subtags(artists):
    """全 curated 档案中出现的自定义次分类（不在内置列表中），排序去重。"""
    found = {}
    for tag in _iter_artist_subtags(artists):
        canonical = _BUILTIN_LOOKUP.get(tag.casefold())
        if canonical is not None:
            continue
        found.setdefault(tag.casefold(), tag)
    return sorted(found.values())


def subtag_counts(artists):
    """按 ``sub_tags`` 统计全 curated 档案。

    返回 dict：内置标签按固定顺序全部列出（无使用时为 0），随后是自定义标签
    （排序，与 ``custom_subtags`` 顺序一致）。
    """
    counts = {tag: 0 for tag in ALL_SUBTAGS}
    custom = {}
    for tag in _iter_artist_subtags(artists):
        canonical = _BUILTIN_LOOKUP.get(tag.casefold())
        if canonical is not None:
            counts[canonical] += 1
        else:
            key = tag.casefold()
            # 自定义项大小写变体合并为首次出现写法。
            if key not in custom:
                custom[key] = [tag, 0]
            custom[key][1] += 1
    for key in sorted(custom):
        counts[custom[key][0]] = custom[key][1]
    return counts


def grouped_items(items=None):
    """返回 ``groups`` 列表（供 GET /api/categories 序列化）。"""
    return [
        {"key": group["key"], "label": group["label"], "items": list(group["items"])}
        for group in SUBGROUPS.values()
    ]


__all__ = [
    "MAIN_TAGS", "MAIN_TAG_LABELS", "SUBGROUPS", "ALL_SUBTAGS", "SUBTAG_GROUP",
    "MAX_SUB_TAGS", "MAX_SUBTAG_LEN",
    "normalize_sub_tags", "validate_sub_tags", "normalize_main_tag",
    "is_builtin_subtag", "subtag_group",
    "subtag_counts", "custom_subtags", "grouped_items",
]
