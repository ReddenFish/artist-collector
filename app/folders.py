# -*- coding: utf-8 -*-
"""画师收藏库 · 自定义文件夹目录（主标签层级）与收藏/置顶的纯逻辑层。

本模块不依赖第三方包，供 ``app/server.py``、工具脚本与隔离测试共用：

* 文件夹存储在 ``<data-dir>/folders.json``：``{"version": 1, "folders": [...]}``；
* 每个文件夹有稳定随机 id、1–30 字符名称、``parent_id``（根为 ``""``）与
  ``order``；同级不重名，最多 3 级；
* 文件不存在时**只在内存**返回默认根（画师 / 穿搭 / Coser / 游戏资讯），
  ``GET`` 绝不写盘；第一次写操作才落盘（原子写 + ``.bak``）；
* 真实数据、DSH 与既有 API 仍保留 canonical ``main_tag``（画师 = ``插画师``），
  用户可见的标签文案由 ``MAIN_TAG_LABELS`` / ``/api/categories`` 的
  ``main_tag_labels`` 提供（``插画师`` → ``画师``），不改任何既有取值；
* 现有画师没有合法显式 ``folder_id`` 时，按 normalized ``main_tag`` 映射到
  对应默认根；``未分类`` 不映射到任何文件夹。

本模块只做校验、规划与树/计数计算；实际文件写入与画师数据迁移由 server 在
共享锁内执行，以便与 PATCH 画师、删除事务使用同一把锁。
"""
from __future__ import annotations

import copy
import json
import os
import re
import secrets
import tempfile
import threading
import unicodedata
from pathlib import Path

try:  # 与二级分类模块共用主标签别名；不可用时退化为本地别名表。
    import categories as categories_api
except Exception:  # pragma: no cover - 仅在模块文件缺失时发生
    categories_api = None

MAX_DEPTH = 3
MAX_NAME_LEN = 30
MAX_ID_LEN = 80
FOLDERS_VERSION = 1
FOLDERS_FILENAME = "folders.json"
# 文件夹调色板（空串表示无颜色）；与画师 color 使用同一组颜色键。
FOLDER_COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "gray")
DEFAULT_FOLDER_COLOR = ""

# 默认根（首次无 folders.json 时内存 seed；不建“未分类”实际文件夹）。
DEFAULT_ROOT_FOLDERS = [
    {"id": "f_root_artist", "name": "画师", "parent_id": "", "order": 0, "color": ""},
    {"id": "f_root_outfit", "name": "穿搭", "parent_id": "", "order": 1, "color": ""},
    {"id": "f_root_coser", "name": "Coser", "parent_id": "", "order": 2, "color": ""},
    {"id": "f_root_news", "name": "游戏/资讯", "parent_id": "", "order": 3, "color": ""},
]
DEFAULT_ROOT_IDS = [f["id"] for f in DEFAULT_ROOT_FOLDERS]

# 四个内置默认根对应的 canonical main_tag（真实数据 / DSH 仍用 canonical）。
# 用户自建的 L1 文件夹一律归为画师大类（canonical 插画师），保持 DSH/次分类兼容；
# 重命名不会改变这个归属（只看稳定 id，不看名称）。
ROOT_MAIN_TAGS = {
    "f_root_artist": "插画师",
    "f_root_outfit": "穿搭",
    "f_root_coser": "Coser",
    "f_root_news": "游戏/资讯",
}
DEFAULT_MAIN_TAG_ROOTS = {
    "插画师": "f_root_artist",
    "穿搭": "f_root_outfit",
    "Coser": "f_root_coser",
    "游戏/资讯": "f_root_news",
}
UNCLASSIFIED_MAIN_TAG = "未分类"
MAIN_TAG_LABELS = {
    "插画师": "画师",
    "穿搭": "穿搭",
    "Coser": "Coser",
    "游戏/资讯": "游戏/资讯",
    "未分类": "未分类",
}
_RESERVED_NAMES = {"全部"}

_WS_RE = re.compile(r"\s+", re.UNICODE)
_ID_RE = re.compile(r"^f_[A-Za-z0-9_]{1,60}$")
_FALLBACK_MAIN_ALIASES = {
    "插画师": "插画师", "插画": "插画师", "画师": "插画师", "画家": "插画师",
    "artist": "插画师", "illustrator": "插画师",
    "穿搭": "穿搭", "时尚": "穿搭", "搭配": "穿搭", "outfit": "穿搭", "fashion": "穿搭",
    "coser": "Coser", "cos": "Coser", "cosplay": "Coser", "角色扮演": "Coser",
    "游戏/资讯": "游戏/资讯", "游戏资讯": "游戏/资讯", "游戏": "游戏/资讯",
    "资讯": "游戏/资讯", "game": "游戏/资讯", "game/news": "游戏/资讯", "game news": "游戏/资讯",
    "未分类": "未分类", "其他": "未分类", "其它": "未分类", "other": "未分类", "uncategorized": "未分类",
}


class FolderError(ValueError):
    """文件夹业务错误：带 HTTP 状态码、错误码与中文消息，由 server 转成 ApiError。"""

    def __init__(self, status, code, message, extra=None):
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.extra = extra or {}


def _is_bad_char(ch):
    return unicodedata.category(ch) in ("Cc", "Cs", "Co", "Cn")


def normalize_folder_name(value):
    """校验并清洗文件夹名称：1–30 字符，折叠空白，禁止控制字符与路径分隔符。"""
    if not isinstance(value, str):
        raise FolderError(400, "invalid_folder_name", "文件夹名称必须是字符串。")
    for ch in value:
        if _is_bad_char(ch):
            raise FolderError(400, "invalid_folder_name", "文件夹名称不能包含控制字符或不可见字符。")
    # 内置默认根「游戏/资讯」本身含斜杠，是唯一允许保留该字面名称的例外；
    # 其余文件夹名称仍禁止 / 与 \，避免路径展示歧义。
    folded = _WS_RE.sub(" ", value.strip())
    if "/" in value or "\\" in value:
        if folded != "游戏/资讯":
            raise FolderError(400, "invalid_folder_name", "文件夹名称不能包含 / 或 \\。")
    text = folded
    if not text:
        raise FolderError(400, "invalid_folder_name", "文件夹名称不能为空。")
    if len(text) > MAX_NAME_LEN:
        raise FolderError(400, "invalid_folder_name", "文件夹名称最多 %d 个字符（当前 %d 个）。" % (MAX_NAME_LEN, len(text)))
    if text in _RESERVED_NAMES:
        raise FolderError(400, "invalid_folder_name", "「%s」为保留名称，不能用作文件夹名称。" % text)
    return text


def normalize_folder_color(value):
    """校验文件夹颜色键：``""``（无颜色）或 8 色之一；错误与画师 color 保持同风格。"""
    allowed_text = "、".join(FOLDER_COLORS)
    if value is None:
        raise FolderError(
            400, "invalid_color",
            "color 不能为 null；清除颜色请传空字符串 \"\"。可选颜色：%s。" % allowed_text,
        )
    if not isinstance(value, str):
        raise FolderError(
            400, "invalid_color",
            "color 必须是字符串：空字符串 \"\"（无颜色）或以下 8 个颜色键之一：%s。" % allowed_text,
        )
    if value != "" and value not in FOLDER_COLORS:
        raise FolderError(
            400, "invalid_color",
            "不支持的颜色：%s；color 仅允许空字符串 \"\"（无颜色）或 %s。" % (value[:40], allowed_text),
        )
    return value


def canonical_main_tag(value):
    """把 main_tag 归一为 canonical 取值；无法识别返回空串。"""
    if not isinstance(value, str) or not value.strip():
        return ""
    if categories_api is not None:
        try:
            return categories_api.normalize_main_tag(value)
        except Exception:
            pass
    low = _WS_RE.sub(" ", value.strip()).casefold()
    return _FALLBACK_MAIN_ALIASES.get(low, "")


def _normalize_loaded_folders(folders):
    """校验 folders.json 中读到的文件夹列表；损坏时抛 500 FolderError。"""
    def corrupt(message):
        return FolderError(500, "folders_unavailable", "文件夹数据格式损坏：%s 请修复或删除 data/folders.json 后重试。" % message)

    if not isinstance(folders, list):
        raise corrupt("folders 应为数组。")
    result = []
    seen_ids = set()
    for index, item in enumerate(folders):
        if not isinstance(item, dict):
            raise corrupt("第 %d 项不是对象。" % (index + 1))
        fid = item.get("id")
        if not isinstance(fid, str) or not fid.strip() or len(fid) > MAX_ID_LEN:
            raise corrupt("第 %d 项缺少合法 id。" % (index + 1))
        fid = fid.strip()
        if not _ID_RE.match(fid):
            raise corrupt("文件夹 id 格式非法：%s。" % fid[:40])
        if fid in seen_ids:
            raise corrupt("文件夹 id 重复：%s。" % fid)
        seen_ids.add(fid)
        try:
            name = normalize_folder_name(item.get("name"))
        except FolderError as exc:
            raise corrupt("文件夹 %s 名称非法：%s" % (fid, exc.message))
        parent = item.get("parent_id", "")
        if parent is None:
            parent = ""
        if not isinstance(parent, str) or (parent and parent not in {f.get("id") for f in folders if isinstance(f, dict)}):
            raise corrupt("文件夹 %s 的 parent_id 无效：%r。" % (fid, parent))
        parent = parent.strip()
        order = item.get("order", index)
        if isinstance(order, bool) or not isinstance(order, int):
            raise corrupt("文件夹 %s 的 order 应为整数。" % fid)
        # color 是新增字段：旧 folders.json 缺失按 ""（无颜色），不因旧数据写盘/报错。
        # 未知/非法历史值也只按无颜色读取，避免一个脏颜色让整个目录不可用。
        raw_color = item.get("color", "")
        color = raw_color if isinstance(raw_color, str) and (raw_color == "" or raw_color in FOLDER_COLORS) else ""
        result.append({"id": fid, "name": name, "parent_id": parent, "order": order, "color": color})

    by_id = {f["id"]: f for f in result}
    # 检测孤儿、环与深度；同级不重名。
    sibling_names = {}
    for f in result:
        if f["parent_id"] and f["parent_id"] not in by_id:
            raise corrupt("文件夹 %s 的父文件夹不存在。" % f["id"])
        seen = set()
        cur = f
        depth = 0
        while cur["parent_id"]:
            if cur["id"] in seen:
                raise corrupt("文件夹 %s 存在循环引用。" % f["id"])
            seen.add(cur["id"])
            parent = by_id.get(cur["parent_id"])
            if parent is None:
                raise corrupt("文件夹 %s 的父文件夹不存在。" % cur["id"])
            cur = parent
            depth += 1
            if depth > MAX_DEPTH:
                raise corrupt("文件夹 %s 超过 %d 级深度限制。" % (f["id"], MAX_DEPTH))
        if depth + 1 > MAX_DEPTH:
            raise corrupt("文件夹 %s 超过 %d 级深度限制。" % (f["id"], MAX_DEPTH))
        key = (f["parent_id"], f["name"].casefold())
        if key in sibling_names:
            raise corrupt("同级文件夹重名：%s。" % f["name"])
        sibling_names[key] = f["id"]
    return result


def folder_depth(folder_id, folders):
    """返回文件夹深度（根为 1）；不存在返回 0。"""
    by_id = {f["id"]: f for f in folders}
    cur = by_id.get(folder_id)
    if cur is None:
        return 0
    depth = 1
    guard = set()
    while cur["parent_id"]:
        if cur["id"] in guard:
            return 0
        guard.add(cur["id"])
        cur = by_id.get(cur["parent_id"])
        if cur is None:
            return 0
        depth += 1
    return depth


def root_folder_for(folder_id, folders):
    """返回 folder_id 所在子树的 L1 根文件夹；不存在返回 None。"""
    by_id = {f["id"]: f for f in folders}
    cur = by_id.get(folder_id)
    if cur is None:
        return None
    guard = set()
    while cur["parent_id"]:
        if cur["id"] in guard:
            return None
        guard.add(cur["id"])
        parent = by_id.get(cur["parent_id"])
        if parent is None:
            return None
        cur = parent
    return cur


def main_tag_for_folder(folder_id, folders):
    """返回文件夹归属根对应的 canonical main_tag。

    * 默认四个根：画师根 → ``插画师``、穿搭根 → ``穿搭``、Coser 根 → ``Coser``、
      游戏/资讯根 → ``游戏/资讯``；
    * 用户自建根及其子树 → ``插画师``（画师大类；保持次分类/DSH 兼容）；
    * 空 folder_id → ``未分类``；未知 folder_id 抛 400 ``invalid_folder_id``。
    """
    if not folder_id:
        return UNCLASSIFIED_MAIN_TAG
    root = root_folder_for(folder_id, folders)
    if root is None:
        raise FolderError(400, "invalid_folder_id", "文件夹不存在或已被删除：%s。" % str(folder_id)[:80])
    return ROOT_MAIN_TAGS.get(root["id"], "插画师")


def effective_folder_id(artist, folders):
    """计算 normalized artist / raw artist 的有效 folder_id（只读，不改写数据）。

    规则：显式且存在的 folder_id 优先；否则按 main_tag（或 category/categories）
    映射到存在的默认根；``未分类`` 或根不存在返回 ``""``。
    """
    if not isinstance(artist, dict):
        return ""
    ids = {f["id"] for f in folders if isinstance(f, dict)}
    raw_fid = artist.get("folder_id")
    if isinstance(raw_fid, str):
        raw_fid = raw_fid.strip()
        if raw_fid and raw_fid in ids:
            return raw_fid
    main = canonical_main_tag(artist.get("main_tag"))
    if not main:
        main = canonical_main_tag(artist.get("category"))
    if not main:
        raw_cats = artist.get("categories")
        if isinstance(raw_cats, (list, tuple)):
            for cat in raw_cats:
                main = canonical_main_tag(cat)
                if main:
                    break
    if not main:
        return ""
    root_id = DEFAULT_MAIN_TAG_ROOTS.get(main, "")
    return root_id if root_id in ids else ""


def descendant_ids(folders, folder_id):
    """返回 folder_id 及其全部后代的 id 集合；不存在返回空集。"""
    by_id = {f["id"]: f for f in folders}
    if folder_id not in by_id:
        return set()
    children = {}
    for f in folders:
        children.setdefault(f["parent_id"], []).append(f["id"])
    result = set()
    stack = [folder_id]
    while stack:
        cur = stack.pop()
        if cur in result:
            continue
        result.add(cur)
        stack.extend(children.get(cur, []))
    return result


def _ordered_folders(folders):
    index = {f["id"]: i for i, f in enumerate(folders)}
    return sorted(folders, key=lambda f: (f.get("order", 0), index.get(f["id"], 0)))


def build_payload(folders, artists=None):
    """构造 GET /api/folders 响应体（附带 path/depth/item_count/descendant_count 与 tree）。

    仅纯计算，不写盘。artists 可为 normalized 画师列表；计数按 effective folder_id，
    同一 id 只计一次，item_count 为直接归属，descendant_count 含自身子树。
    """
    folders = _normalize_loaded_folders(folders) if folders is None or not isinstance(folders, list) else folders
    artists = artists if isinstance(artists, list) else []
    ids = {f["id"] for f in folders}
    direct = {fid: 0 for fid in ids}
    subtree = {fid: 0 for fid in ids}
    by_id = {f["id"]: f for f in folders}
    seen_artist_keys = set()
    for index, artist in enumerate(artists):
        if not isinstance(artist, dict):
            continue
        aid = artist.get("id")
        key = str(aid) if aid not in (None, "") else ("__index_%d" % index)
        if key in seen_artist_keys:
            continue
        seen_artist_keys.add(key)
        fid = effective_folder_id(artist, folders)
        if fid not in by_id:
            continue
        direct[fid] += 1
        cur = fid
        guard = set()
        while cur and cur in by_id and cur not in guard:
            guard.add(cur)
            subtree[cur] += 1
            cur = by_id[cur]["parent_id"]

    paths = {}
    depths = {}

    def resolve(fid):
        if fid in paths:
            return paths[fid], depths[fid]
        folder = by_id[fid]
        parent = folder["parent_id"]
        if parent and parent in by_id:
            ppath, pdepth = resolve(parent)
            path = ppath + "/" + folder["name"]
            depth = pdepth + 1
        else:
            path = folder["name"]
            depth = 1
        paths[fid] = path
        depths[fid] = depth
        return path, depth

    ordered = _ordered_folders(folders)
    views = []
    view_by_id = {}
    for folder in ordered:
        fid = folder["id"]
        path, depth = resolve(fid)
        parent = folder["parent_id"]
        parent_path = paths.get(parent, "") if parent else ""
        view = {
            "id": fid,
            "name": folder["name"],
            "parent_id": parent,
            "parent_path": parent_path,
            "path": path,
            "depth": depth,
            "order": folder.get("order", 0),
            "color": folder.get("color", ""),
            "item_count": direct.get(fid, 0),
            "descendant_count": subtree.get(fid, 0),
        }
        view_by_id[fid] = dict(view, children=[])
        views.append(view)

    # 嵌套 tree（按 order 排序，children 递归）。
    for folder in ordered:
        node = view_by_id[folder["id"]]
        parent = folder["parent_id"]
        if parent and parent in view_by_id:
            view_by_id[parent]["children"].append(node)

    def clone_tree(node):
        return dict(node, children=[clone_tree(child) for child in node["children"]])

    tree = [clone_tree(view_by_id[f["id"]]) for f in ordered if not f["parent_id"] or f["parent_id"] not in view_by_id]
    # 仅根（或异常孤儿）出现在顶级；校验后不会出现孤儿。
    tree = [clone_tree(view_by_id[f["id"]]) for f in ordered if not f["parent_id"]]
    return {"ok": True, "folders": views, "tree": tree, "max_depth": MAX_DEPTH}


def new_folder_id(existing_ids):
    for _ in range(200):
        fid = "f_" + secrets.token_hex(5)
        if fid not in existing_ids:
            return fid
    raise FolderError(500, "folder_id_failed", "无法生成唯一的文件夹 id，请重试。")


def plan_create_folder(folders, name, parent_id=""):
    """规划新建：返回 ``(new_folders, new_folder)``；不写盘。"""
    text = normalize_folder_name(name)
    if parent_id is None:
        parent_id = ""
    if not isinstance(parent_id, str):
        raise FolderError(400, "invalid_parent_id", "parent_id 必须是字符串；新建根文件夹请传空字符串 \"\"。")
    parent = parent_id.strip()
    by_id = {f["id"]: f for f in folders}
    if parent and parent not in by_id:
        raise FolderError(400, "parent_not_found", "父文件夹不存在：%s。" % parent[:80])
    depth = 1 if not parent else folder_depth(parent, folders) + 1
    if depth > MAX_DEPTH:
        raise FolderError(400, "folder_too_deep", "文件夹最多 %d 级；不能在第 %d 级下继续创建子文件夹。" % (MAX_DEPTH, MAX_DEPTH))
    for f in folders:
        if f["parent_id"] == parent and f["name"].casefold() == text.casefold():
            raise FolderError(409, "folder_exists", "同级已存在同名文件夹「%s」。" % text)
    sibling_orders = [f.get("order", 0) for f in folders if f["parent_id"] == parent]
    order = (max(sibling_orders) + 1) if sibling_orders else 0
    new_folder = {
        "id": new_folder_id(set(by_id)), "name": text, "parent_id": parent,
        "order": order, "color": "",
    }
    return list(folders) + [new_folder], new_folder


def plan_rename_folder(folders, folder_id, name):
    """规划重命名：返回 ``(new_folders, renamed_folder)``；不写盘。"""
    text = normalize_folder_name(name)
    by_id = {f["id"]: f for f in folders}
    target = by_id.get(folder_id)
    if target is None:
        raise FolderError(404, "folder_not_found", "文件夹不存在（id：%s）。" % str(folder_id)[:80])
    for f in folders:
        if f["id"] != folder_id and f["parent_id"] == target["parent_id"] and f["name"].casefold() == text.casefold():
            raise FolderError(409, "folder_exists", "同级已存在同名文件夹「%s」。" % text)
    updated = []
    renamed = None
    for f in folders:
        if f["id"] == folder_id:
            renamed = dict(f, name=text, color=f.get("color", ""))
            updated.append(renamed)
        else:
            updated.append(dict(f))
    return updated, renamed


_UNSET = object()


def plan_update_folder(folders, folder_id, name=_UNSET, parent_id=_UNSET, order=_UNSET, color=_UNSET):
    """规划重命名/移动/重排/调色：返回 ``(new_folders, updated_folder)``；不写盘。

    * ``name`` 未传保留原名；传空/非法抛 ``FolderError``；
    * ``parent_id`` 未传保留原父级；``""``/``None`` 表示根；不可移入自身或后代；
    * ``order`` 未传：父级不变时保持原相对位置，父级改变时追加到目标末尾；
      传入时须为非负 int，按 0-based 下标插入目标父级子序列（越界夹紧）；
    * ``color`` 未传保留原颜色（旧节点缺省为 ``""``）；传入须为 ``""`` 或
      ``FOLDER_COLORS`` 之一，否则抛 400 ``invalid_color``；
    * 移动后整棵子树深度不得超过 ``MAX_DEPTH``；目标父级下同级不重名；
    * 成功后目标父级与（如改变）原父级的兄弟顺序归一为 0..n-1。
    """
    by_id = {f["id"]: f for f in folders}
    target = by_id.get(folder_id)
    if target is None:
        raise FolderError(404, "folder_not_found", "文件夹不存在（id：%s）。" % str(folder_id)[:80])

    if name is _UNSET:
        text = target["name"]
    else:
        text = normalize_folder_name(name)

    if color is _UNSET:
        new_color = target.get("color", DEFAULT_FOLDER_COLOR)
    else:
        new_color = normalize_folder_color(color)

    old_parent = target.get("parent_id", "")
    if parent_id is _UNSET:
        new_parent = old_parent
    elif parent_id is None:
        new_parent = ""
    elif not isinstance(parent_id, str):
        raise FolderError(400, "invalid_parent_id", "parent_id 必须是字符串；移动到根请传空字符串 \"\" 或 null。")
    else:
        new_parent = parent_id.strip()
    if new_parent and new_parent not in by_id:
        raise FolderError(400, "parent_not_found", "父文件夹不存在：%s。" % new_parent[:80])
    if new_parent and (new_parent == folder_id or new_parent in descendant_ids(folders, folder_id)):
        raise FolderError(400, "invalid_parent_id", "不能把文件夹移动到自身或其后代文件夹下。")

    def _subtree_height(fid):
        children = [f["id"] for f in folders if f.get("parent_id") == fid]
        return 1 + max((_subtree_height(child) for child in children), default=0)

    new_depth = 1 if not new_parent else folder_depth(new_parent, folders) + 1
    if new_depth + _subtree_height(folder_id) - 1 > MAX_DEPTH:
        raise FolderError(
            400, "folder_too_deep",
            "文件夹最多 %d 级；移动后子树层级将超过上限。" % MAX_DEPTH,
        )

    for f in folders:
        if f["id"] != folder_id and f.get("parent_id") == new_parent and f["name"].casefold() == text.casefold():
            raise FolderError(409, "folder_exists", "同级已存在同名文件夹「%s」。" % text)

    parent_changed = new_parent != old_parent
    if order is _UNSET or order is None:
        if parent_changed:
            requested = None  # 追加到目标父级末尾
        else:
            cur_siblings = sorted(
                [f for f in folders if f.get("parent_id") == new_parent],
                key=lambda f: (f.get("order", 0), f["id"]),
            )
            requested = next(
                (index for index, f in enumerate(cur_siblings) if f["id"] == folder_id),
                len(cur_siblings),
            )
    else:
        if isinstance(order, bool) or not isinstance(order, int):
            raise FolderError(400, "invalid_order", "order 必须是非负整数（0-based 插入下标）。")
        if order < 0:
            raise FolderError(400, "invalid_order", "order 不能为负数。")
        requested = order

    others = [dict(f) for f in folders if f["id"] != folder_id]
    target_new = dict(target, name=text, parent_id=new_parent, color=new_color)
    target_siblings = sorted(
        [f for f in others if f.get("parent_id") == new_parent],
        key=lambda f: (f.get("order", 0), f["id"]),
    )
    if requested is None:
        requested = len(target_siblings)
    requested = max(0, min(requested, len(target_siblings)))
    target_siblings.insert(requested, target_new)
    for index, f in enumerate(target_siblings):
        f["order"] = index

    if parent_changed:
        source_siblings = sorted(
            [f for f in others if f.get("parent_id") == old_parent],
            key=lambda f: (f.get("order", 0), f["id"]),
        )
        for index, f in enumerate(source_siblings):
            f["order"] = index

    by_new = {f["id"]: f for f in others}
    by_new[folder_id] = target_new
    new_folders = [by_new[f["id"]] for f in folders]
    return new_folders, target_new


def plan_delete_folder(folders, folder_id):
    """规划删除：返回 ``(remaining_folders, parent_id, removed_ids)``；不写盘。"""
    by_id = {f["id"]: f for f in folders}
    target = by_id.get(folder_id)
    if target is None:
        raise FolderError(404, "folder_not_found", "文件夹不存在（id：%s）。" % str(folder_id)[:80])
    removed_ids = descendant_ids(folders, folder_id)
    remaining = [dict(f) for f in folders if f["id"] not in removed_ids]
    return remaining, target["parent_id"], removed_ids


# 兼容/可读别名（供外部脚本按语义调用）。
create_folder_plan = plan_create_folder
rename_folder_plan = plan_rename_folder
update_folder_plan = plan_update_folder
delete_folder_plan = plan_delete_folder


def _default_atomic_writer(path, data, backup_path=None):
    """独立使用 app/folders.py 时的原子写实现（server 会注入自己的 atomic_write_json）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if backup_path is not None and path.exists():
        backup_path = Path(backup_path)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_bak = backup_path.with_name(backup_path.name + ".writing")
        tmp_bak.write_bytes(path.read_bytes())
        os.replace(str(tmp_bak), str(backup_path))
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp_name, str(path))
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class FolderStore:
    """folders.json 读写封装（只管理文件夹文档，不触碰画师数据）。

    * ``read()``：返回 ``(folders, seeded)``；文件缺失时返回默认根的深拷贝且
      ``seeded=True``，不写盘；文件损坏抛 500 FolderError；
    * ``save(folders)``：规范化文档后通过注入的 writer 原子写，旧文件备份为
      ``folders.json.bak``（由 writer 的 ``backup_path`` 参数完成）；
    * 线程安全：传入与 Repo 共享的 ``threading.RLock`` 时保证与 PATCH/删除互斥。
    """

    def __init__(self, data_dir, writer=None, lock=None):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / FOLDERS_FILENAME
        self.backup_path = self.data_dir / "folders.json.bak"
        self._writer = writer or _default_atomic_writer
        self._lock = lock or threading.RLock()

    def read(self):
        with self._lock:
            if not self.path.exists():
                return copy.deepcopy(DEFAULT_ROOT_FOLDERS), True
            try:
                raw = self.path.read_text(encoding="utf-8-sig")
                doc = json.loads(raw)
            except UnicodeDecodeError:
                raise FolderError(500, "folders_unavailable", "文件夹数据不是有效的 UTF-8 文本，无法读取。")
            except json.JSONDecodeError as exc:
                raise FolderError(500, "folders_unavailable", "文件夹数据解析失败：第 %s 行第 %s 列附近格式有误（%s）。" % (exc.lineno, exc.colno, exc.msg))
            except OSError as exc:
                raise FolderError(500, "folders_unavailable", "无法读取文件夹数据：%s" % exc)
            if not isinstance(doc, dict):
                raise FolderError(500, "folders_unavailable", "文件夹数据格式损坏：JSON 根节点应为对象。")
            if doc.get("version") != FOLDERS_VERSION:
                raise FolderError(500, "folders_unavailable", "文件夹数据版本不受支持（预期 version=%d）。" % FOLDERS_VERSION)
            folders = _normalize_loaded_folders(doc.get("folders"))
            return copy.deepcopy(folders), False

    def list_folders(self):
        return self.read()[0]

    def save(self, folders):
        folders = _normalize_loaded_folders(copy.deepcopy(folders))
        doc = {"version": FOLDERS_VERSION, "folders": folders}
        with self._lock:
            self._writer(self.path, doc, backup_path=self.backup_path)
        return folders

    def document(self, folders):
        return {"version": FOLDERS_VERSION, "folders": _normalize_loaded_folders(copy.deepcopy(folders))}


__all__ = [
    "MAX_DEPTH", "MAX_NAME_LEN", "FOLDERS_VERSION", "DEFAULT_ROOT_FOLDERS",
    "DEFAULT_ROOT_IDS", "ROOT_MAIN_TAGS", "DEFAULT_MAIN_TAG_ROOTS",
    "FOLDER_COLORS", "DEFAULT_FOLDER_COLOR",
    "UNCLASSIFIED_MAIN_TAG", "MAIN_TAG_LABELS", "FolderError", "FolderStore",
    "normalize_folder_name", "normalize_folder_color", "canonical_main_tag", "folder_depth", "root_folder_for",
    "main_tag_for_folder", "effective_folder_id", "descendant_ids", "build_payload",
    "new_folder_id", "plan_create_folder", "plan_rename_folder", "plan_delete_folder",
    "plan_update_folder", "update_folder_plan",
    "create_folder_plan", "rename_folder_plan", "delete_folder_plan",
    "DEFAULT_MAIN_TAG_LABELS", "MAIN_TAG_LABEL_MAP",
]
# 兼容前端/测试可能使用的命名（只读别名）。
DEFAULT_MAIN_TAG_LABELS = dict(MAIN_TAG_LABELS)
MAIN_TAG_LABEL_MAP = dict(MAIN_TAG_LABELS)
