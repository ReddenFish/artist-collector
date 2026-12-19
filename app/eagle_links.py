#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · Eagle 关联后端（供 app/server.py 直接接线，不依赖 server 导入）。

只读能力（绝不修改 Eagle，只 GET ``/api/folder/list``，超时 12 秒）
------------------------------------------------------------------
``list_folders(data_dir=None, state_file=None, curated_file=None,
               imported_file=None, timeout=12, api_base=None) -> dict``
    返回::

        {
          "available": bool,          # 是否成功读到实时 Eagle 树
          "error": str | None,        # Eagle 不可用时的中文原因
          "root_folder_id": str,      # 找到的「画师收集器」根 id；不存在为 ""
          "root_name": "画师收集器",
          "root_found": bool,         # 实时树中按 state root_folder_id 或名找到根
          "root_exists": bool,        # 与 root_found 同值的兼容别名
          "folders": [
            {"id","name","path","parent_id","depth","item_count",
             "descendant_count","in_root","linked_artist_id","linked_artist_name"}
          ],
          "total": int,
          "linked_count": int,
        }

    folders 是整棵 Eagle 文件夹树的递归展平（不限于 App 根）；path 为不带前导斜杠的
    父子路径（如 "按作者分类/主要参考/mogumo"），depth = path.count("/")（顶层 0；
    真实文件夹名可能自带 "/"，如 "写实/科幻/机械"，故 depth 按展示路径的层级计，
    与 path 始终自洽；直接父子关系以 parent_id 为准）。item_count 优先
    取 imageCount，descendant_count 优先取 descendantImageCount，缺失为 0。
    in_root 由 state.root_folder_id 或顶层/任意名为「画师收集器」的文件夹决定；无根
    时全部为 false。linked_* 的匹配顺序：curated.artists[].eagle_folder_id（优先），
    再是 state.folders[].artist_id 映射；一个文件夹被多位画师关联时取首个；
    linked_artist_name 取自 curated（curated 查不到时为空串）。没有关联时两字段为空串。
    Eagle 不可用时不会抛异常：available=false，error=中文错误，folders 从
    state.folders 构造简化列表（count→item_count、descendant_count=0、in_root=false）。

写能力（只改本地镜像与 state，不删除/移动/写入任何真实 Eagle 文件夹或条目）
-----------------------------------------------------------------------
``bind_folder(artist_id, folder_id, data_dir=None, ...) -> dict``
    绑定一个已存在的 Eagle 文件夹给画师。folder_id 必须非空且存在于实时 Eagle
    树（Eagle 不可用时退而校验 fallback 的 state.folders）。更新 curated 镜像中的
    ``eagle_folder_id``；若 imported 镜像里也存在同 id 的画师则同步更新；更新
    state.folders（移除该画师旧映射，再追加映射；Eagle 根子树之外 external=true，
    根子树之内 external=false，in_root 反映实时树归属）。
``unbind_folder(artist_id, data_dir=None, ...) -> dict``
    解绑：从 curated/imported 镜像删除 ``eagle_folder_id``，只从 state.folders 移除
    该画师映射；绝不删除 Eagle 文件夹/条目。
``set_artist_folder(artist_id, folder_id=None, ...) -> dict``
    统一入口；folder_id 为 None/空串时等同 unbind_folder，否则等同 bind_folder。
``bind_folder`` / ``unbind_folder`` / ``set_artist_folder`` 的返回均为::

    {
      "artist": {...},               # 更新后的镜像画师记录（来自 curated 优先）
      "folder": {...} | None,        # 绑定的文件夹（与 list_folders 同结构的规范项，
                                      # linked_* 按 curated 优先的首位画师计算）；
                                      # 解绑时为 None
      "folders": [...],              # 写入后 state.folders 的规范化列表
      "binding": {                   # 便捷绑定详情
         "artist_id": str,
         "artist_name": str,
         "folder_id": str | None,
         "folder": {...} | None,
         "bound": bool,
      },
    }

    画师必须在 curated 或 imported 镜像中存在，folder_id 必须存在；否则抛
    ValueError（中文消息）。错误的 JSON/文件读写/API 问题抛 EagleLinkError。

路径参数
--------
data_dir 缺省为项目 ``<repo>/data``（也可用环境变量 EAGLE_LINKS_DATA_DIR 指定）；
state_file/curated_file/imported_file 分别覆盖对应文件。API 地址默认
``http://127.0.0.1:41595``，可用环境变量 EAGLE_API_URL/EAGLE_BASE 或直接赋值本模块
``EAGLE_BASE`` 覆盖；不会导入 app.server。

server.py 接线建议
------------------
GET  ``/api/eagle/folders``::

    res = eagle_links.list_folders()
    data = {**res, "root_exists": res["root_found"]}

POST ``/api/artists/<artist_id>/eagle-folder`` body ``{"folder_id": "..."|null}``::

    res = eagle_links.set_artist_folder(artist_id, folder_id)
    # data = res；artist=folder 对应画师；folder/binding 为绑定详情；
    # folders 为更新后的 state.folders

所有本地 JSON 写入均为同目录临时文件 + os.replace 原子替换，UTF-8、ensure_ascii=False、
indent=2 并保留末尾换行与原有键顺序；不覆盖 state 的其它键。
"""
from __future__ import annotations

import copy
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib import error as urlerror
from urllib import request as urlrequest

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT_DIR / "data"
EAGLE_BASE = "http://127.0.0.1:41595"
EAGLE_FOLDER_LIST_PATH = "/api/folder/list"
ROOT_FOLDER_NAME = "画师收集器"
DEFAULT_TIMEOUT = 12.0


class EagleLinkError(RuntimeError):
    """Eagle 关联模块的接口/文件读写错误（非用户输入错误）。"""


# ---------------------------------------------------------------------------
# 路径 / 基础工具
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _as_nonneg_int(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        try:
            return max(0, int(value))
        except (ValueError, OverflowError):
            return 0
    try:
        return max(0, int(str(value).strip()))
    except (ValueError, TypeError):
        return 0


def _resolve_paths(
    data_dir: Optional[Any] = None,
    state_file: Optional[Any] = None,
    curated_file: Optional[Any] = None,
    imported_file: Optional[Any] = None,
) -> Tuple[Path, Path, Path, Path]:
    if data_dir is None:
        env_dir = os.environ.get("EAGLE_LINKS_DATA_DIR")
        base = Path(env_dir) if env_dir else DEFAULT_DATA_DIR
    else:
        base = Path(data_dir)
    state_path = Path(state_file) if state_file else base / "eagle_state.json"
    curated_path = Path(curated_file) if curated_file else base / "curated" / "artists.json"
    imported_path = Path(imported_file) if imported_file else base / "imported" / "artists.json"
    return base, state_path, curated_path, imported_path


def _resolve_api_base(api_base: Optional[str] = None) -> str:
    if api_base:
        return str(api_base).rstrip("/")
    env_base = os.environ.get("EAGLE_API_URL") or os.environ.get("EAGLE_BASE")
    if env_base:
        return env_base.rstrip("/")
    return str(EAGLE_BASE).rstrip("/")


def _read_json_file(path: Path, *, strict: bool) -> Any:
    """读取 JSON；文件不存在返回 None。strict=False 时坏数据降级为 None。"""
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        if strict:
            raise EagleLinkError(f"读取 JSON 文件失败：{path}（{exc}）") from exc
        return None


def _atomic_write_json(path: Path, payload: Any) -> None:
    """同目录临时文件 + os.replace 原子写，保留 UTF-8 中文与 2 空格缩进。"""
    tmp_path: Optional[Path] = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except (OSError, ValueError, TypeError) as exc:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise EagleLinkError(f"写入 JSON 文件失败：{path}（{exc}）") from exc


# ---------------------------------------------------------------------------
# 本地镜像读取
# ---------------------------------------------------------------------------


def _load_state(path: Path, *, strict: bool = False) -> Dict[str, Any]:
    raw = _read_json_file(path, strict=strict)
    if isinstance(raw, dict):
        return raw
    if raw is None:
        return {}
    if strict:
        raise EagleLinkError(f"Eagle state 文件结构异常（应为对象）：{path}")
    return {}


def _load_artists_doc(path: Path, *, strict: bool) -> Tuple[Any, List[Dict[str, Any]]]:
    """返回 (原始文档, artists 列表引用)。兼容 {"artists":[...]} 与裸 list。"""
    raw = _read_json_file(path, strict=strict)
    if raw is None:
        return None, []
    if isinstance(raw, list):
        return raw, [entry for entry in raw if isinstance(entry, dict)]
    if isinstance(raw, dict) and isinstance(raw.get("artists"), list):
        return raw, [entry for entry in raw["artists"] if isinstance(entry, dict)]
    if strict:
        raise EagleLinkError(f"画师镜像结构异常（应为对象且含 artists 数组，或为数组）：{path}")
    return raw, []


def _state_folder_entries(state: Dict[str, Any]) -> List[Any]:
    raw = state.get("folders")
    return list(raw) if isinstance(raw, list) else []


def _artist_by_id(artists: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for artist in artists:
        if isinstance(artist, dict):
            aid = _text(artist.get("id"))
            if aid and aid not in index:
                index[aid] = artist
    return index


def _build_linked_map(
    curated: Sequence[Dict[str, Any]],
    state_folders: Sequence[Any],
) -> Dict[str, Tuple[str, str]]:
    """folder_id -> (artist_id, artist_name)。

    1) curated.eagle_folder_id 优先（按 curated 顺序，首个生效）；
    2) state.folders 的 artist_id 映射作为补充（首个生效）；name 始终取自 curated。
    """
    curated_by_id = _artist_by_id(curated)
    linked: Dict[str, Tuple[str, str]] = {}
    for artist in curated:
        if not isinstance(artist, dict):
            continue
        fid = _text(artist.get("eagle_folder_id"))
        aid = _text(artist.get("id"))
        if fid and aid:
            linked.setdefault(fid, (aid, _text(artist.get("name"))))
    for entry in state_folders:
        if not isinstance(entry, dict):
            continue
        fid = _text(entry.get("id"))
        aid = _text(entry.get("artist_id"))
        if not fid or not aid or fid in linked:
            continue
        curated_artist = curated_by_id.get(aid)
        name = _text(curated_artist.get("name")) if curated_artist else ""
        linked[fid] = (aid, name)
    return linked


# ---------------------------------------------------------------------------
# 只读：Eagle 文件夹树
# ---------------------------------------------------------------------------


def _fetch_eagle_tree(api_base: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT) -> List[Any]:
    """GET /api/folder/list，只读；失败抛 EagleLinkError（中文）。"""
    base = _resolve_api_base(api_base)
    url = base + EAGLE_FOLDER_LIST_PATH
    req = urlrequest.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urlrequest.urlopen(req, timeout=float(timeout or DEFAULT_TIMEOUT)) as response:
            body = response.read()
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001 - 仅用于错误展示
            detail = ""
        raise EagleLinkError(
            f"Eagle API {EAGLE_FOLDER_LIST_PATH} HTTP {exc.code}" + (f"：{detail}" if detail else "")
        ) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise EagleLinkError(
            f"无法连接 Eagle 本地 API（{url}），请确认 Eagle 已启动：{reason}"
        ) from exc
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EagleLinkError(f"Eagle API {EAGLE_FOLDER_LIST_PATH} 返回非 JSON：{body[:200]!r}") from exc
    if not isinstance(payload, dict) or payload.get("status") != "success":
        detail = ""
        if isinstance(payload, dict):
            detail = _text(payload.get("message") or payload.get("error") or payload.get("msg"))
            if not detail:
                detail = json.dumps(payload, ensure_ascii=False)[:200]
        raise EagleLinkError(f"Eagle API {EAGLE_FOLDER_LIST_PATH} 返回失败：{detail or payload!r}")
    data = payload.get("data")
    if not isinstance(data, list):
        raise EagleLinkError(f"Eagle API {EAGLE_FOLDER_LIST_PATH} 返回的 data 不是文件夹数组")
    return data


def _flatten_tree(roots: Sequence[Any]) -> List[Dict[str, Any]]:
    """按深度优先顺序展平树；返回每条目 {raw, id, name, path, parent_id, depth}。"""
    out: List[Dict[str, Any]] = []
    seen: set = set()

    def walk(nodes: Sequence[Any], parent_id: str, prefix: str, depth: int) -> None:
        for raw in nodes:
            if not isinstance(raw, dict):
                continue
            fid = _text(raw.get("id"))
            if not fid or fid in seen:
                continue
            seen.add(fid)
            name = _text(raw.get("name")) or fid
            path = f"{prefix}/{name}" if prefix else name
            out.append({
                "raw": raw, "id": fid, "name": name, "path": path,
            # depth 与 path 的分隔符保持自洽：真实 Eagle 文件夹名可能本身含 "/"，
            # 因此按展示路径的层级计（父/子/孙）；parent_id 仍是可靠的直接父节点。
            "parent_id": parent_id, "depth": path.count("/"),
            })
            children = raw.get("children")
            if isinstance(children, list):
                walk(children, fid, path, depth + 1)

    walk(roots, "", "", 0)
    return out


def _fallback_list(
    state: Dict[str, Any],
    curated: Sequence[Dict[str, Any]],
    error: str,
) -> Dict[str, Any]:
    state_folders = _state_folder_entries(state)
    curated_by_id = _artist_by_id(curated)
    linked = _build_linked_map(curated, state_folders)
    folders: List[Dict[str, Any]] = []
    seen: set = set()
    for entry in state_folders:
        if not isinstance(entry, dict):
            continue
        fid = _text(entry.get("id"))
        if not fid or fid in seen:
            continue
        seen.add(fid)
        raw_name = _text(entry.get("name")) or fid
        path = _text(entry.get("path")) or raw_name
        aid = _text(entry.get("artist_id"))
        link = linked.get(fid)
        if link is None and aid:
            curated_artist = curated_by_id.get(aid)
            link = (aid, _text(curated_artist.get("name")) if curated_artist else "")
        count = _as_nonneg_int(entry.get("count"))
        folders.append({
            "id": fid,
            "name": raw_name,
            "path": path,
            "parent_id": _text(entry.get("parent_id")),
            "depth": max(0, path.count("/")),
            "item_count": count,
            "descendant_count": 0,
            "in_root": False,
            "linked_artist_id": link[0] if link else "",
            "linked_artist_name": link[1] if link else "",
        })
    root_id_hint = _text(state.get("root_folder_id"))
    return {
        "available": False,
        "error": error,
        "root_folder_id": root_id_hint,
        "root_name": ROOT_FOLDER_NAME,
        "root_found": False,
        "root_exists": False,
        "folders": folders,
        "total": len(folders),
        "linked_count": sum(1 for f in folders if f["linked_artist_id"]),
    }


def list_folders(
    data_dir: Optional[Any] = None,
    state_file: Optional[Any] = None,
    curated_file: Optional[Any] = None,
    imported_file: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_base: Optional[str] = None,
) -> Dict[str, Any]:
    """列出 Eagle 全部文件夹并附带画师关联信息；Eagle 失败时回退 state。"""
    _base, state_path, curated_path, _imported_path = _resolve_paths(
        data_dir, state_file, curated_file, imported_file,
    )
    state = _load_state(state_path, strict=False)
    _raw_curated, curated = _load_artists_doc(curated_path, strict=False)
    state_folders = _state_folder_entries(state)

    try:
        roots = _fetch_eagle_tree(api_base=api_base, timeout=timeout)
    except EagleLinkError as exc:
        return _fallback_list(state, curated, str(exc))

    flat = _flatten_tree(roots)
    by_id = {item["id"]: item for item in flat}
    parent_of = {item["id"]: item["parent_id"] for item in flat}
    depth_of = {item["id"]: item["depth"] for item in flat}

    # 根判定：先 state root_folder_id，再名为「画师收集器」的节点（顶层优先）。
    root_hint = _text(state.get("root_folder_id"))
    root_found = False
    root_id = ""
    if root_hint and root_hint in by_id:
        root_id = root_hint
        root_found = True
    else:
        candidates = [item for item in flat if item["name"] == ROOT_FOLDER_NAME]
        if candidates:
            candidates.sort(key=lambda item: item["depth"])
            root_id = candidates[0]["id"]
            root_found = True

    def in_root(fid: str) -> bool:
        if not root_id:
            return False
        cursor = fid
        visited: set = set()
        while cursor and cursor not in visited:
            if cursor == root_id:
                return True
            visited.add(cursor)
            cursor = parent_of.get(cursor, "")
        return False

    linked = _build_linked_map(curated, state_folders)

    folders: List[Dict[str, Any]] = []
    for item in flat:
        raw = item["raw"]
        fid = item["id"]
        link = linked.get(fid)
        folders.append({
            "id": fid,
            "name": item["name"],
            "path": item["path"],
            "parent_id": item["parent_id"],
            "depth": item["depth"],
            "item_count": _as_nonneg_int(raw.get("imageCount")),
            "descendant_count": _as_nonneg_int(raw.get("descendantImageCount")),
            "in_root": in_root(fid),
            "linked_artist_id": link[0] if link else "",
            "linked_artist_name": link[1] if link else "",
        })

    return {
        "available": True,
        "error": None,
        "root_folder_id": root_id,
        "root_name": ROOT_FOLDER_NAME,
        "root_found": root_found,
        "root_exists": root_found,
        "folders": folders,
        "total": len(folders),
        "linked_count": sum(1 for f in folders if f["linked_artist_id"]),
    }


# ---------------------------------------------------------------------------
# 写：绑定 / 解绑（本地镜像 + state；不碰 Eagle）
# ---------------------------------------------------------------------------


def _crawler_work_count(base_dir: Path, artist_id: str) -> int:
    """读取 data/crawler/works/<artist_id>.json 的作品数作为 count 兜底；失败返回 0。"""
    safe = artist_id if all(ch.isalnum() or ch in "._@-" for ch in artist_id) else ""
    if not safe or safe in (".", ".."):
        return 0
    path = base_dir / "crawler" / "works" / f"{safe}.json"
    raw = _read_json_file(path, strict=False)
    if isinstance(raw, list):
        return sum(1 for entry in raw if isinstance(entry, dict))
    if isinstance(raw, dict):
        for key in ("works", "items", "results", "entries", "data"):
            val = raw.get(key)
            if isinstance(val, list):
                return sum(1 for entry in val if isinstance(entry, dict))
    return 0


def _normalize_state_folders(entries: Sequence[Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        item = copy.deepcopy(entry)
        if "count" in item:
            item["count"] = _as_nonneg_int(item.get("count"))
        out.append(item)
    return out


def set_artist_folder(
    artist_id: Any,
    folder_id: Optional[Any] = None,
    data_dir: Optional[Any] = None,
    state_file: Optional[Any] = None,
    curated_file: Optional[Any] = None,
    imported_file: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_base: Optional[str] = None,
) -> Dict[str, Any]:
    """绑定（folder_id 非空）或解绑（None/空串）画师与已有 Eagle 文件夹。"""
    aid = _text(artist_id)
    if not aid:
        raise ValueError("artist_id 不能为空")
    fid = _text(folder_id)
    base_dir, state_path, curated_path, imported_path = _resolve_paths(
        data_dir, state_file, curated_file, imported_file,
    )

    cur_raw, cur_artists = _load_artists_doc(curated_path, strict=True)
    imp_raw, imp_artists = _load_artists_doc(imported_path, strict=True)
    state = _load_state(state_path, strict=True)

    def find_index(artists: Sequence[Dict[str, Any]]) -> Optional[int]:
        for idx, entry in enumerate(artists):
            if _text(entry.get("id")) == aid:
                return idx
        return None

    cur_idx = find_index(cur_artists)
    imp_idx = find_index(imp_artists)
    if cur_idx is None and imp_idx is None:
        raise ValueError(f"画师不存在：{aid}")
    primary_artist = cur_artists[cur_idx] if cur_idx is not None else imp_artists[imp_idx]  # type: ignore[index]
    artist_name = _text(primary_artist.get("name"))
    artist_category = _text(primary_artist.get("category"))

    old_state_folders = _state_folder_entries(state)
    old_entries = [
        entry for entry in old_state_folders
        if isinstance(entry, dict) and _text(entry.get("artist_id")) == aid
    ]
    retained_entries = [
        entry for entry in old_state_folders
        if not (isinstance(entry, dict) and _text(entry.get("artist_id")) == aid)
    ]

    folder_payload: Optional[Dict[str, Any]] = None

    if fid:
        listed = list_folders(
            data_dir=base_dir, state_file=state_path, curated_file=curated_path,
            imported_file=imported_path, timeout=timeout, api_base=api_base,
        )
        found = next((folder for folder in listed["folders"] if folder["id"] == fid), None)
        if found is None:
            reason = listed.get("error")
            suffix = f"（{reason}）" if (not listed["available"] and reason) else ""
            raise ValueError(f"Eagle 文件夹不存在：{fid}{suffix}")

        # 返回与 list_folders 同口径的规范文件夹项：共享文件夹的 linked_* 仍取
        # curated 顺序首位（不因本次绑定而伪造与本画师的一对一关系）。
        folder_payload = copy.deepcopy(found)

        # 更新镜像（存在才改；imported 没有就不新增）。
        if cur_idx is not None:
            cur_artists[cur_idx]["eagle_folder_id"] = fid
        if imp_idx is not None:
            imp_artists[imp_idx]["eagle_folder_id"] = fid

        old_count = 0
        for entry in old_entries:
            old_count = max(old_count, _as_nonneg_int(entry.get("count")))
        for entry in old_state_folders:
            if isinstance(entry, dict) and _text(entry.get("id")) == fid:
                old_count = max(old_count, _as_nonneg_int(entry.get("count")))
        if found["item_count"] > 0:
            count = found["item_count"]
        elif found["descendant_count"] > 0:
            count = found["descendant_count"]
        elif old_count > 0:
            count = old_count
        else:
            count = _crawler_work_count(base_dir, aid)
        category = artist_category or next(
            (_text(entry.get("category")) for entry in old_entries if _text(entry.get("category"))), ""
        ) or "未分类"
        path = found["path"] or found["name"]
        state_entry: Dict[str, Any] = {
            "id": fid,
            "name": path,
            "path": path,
            "count": count,
            "artist_id": aid,
            "category": category,
            # external 标记非 App 管理的已有文件夹；若绑定的是 root 子树内节点，
            # 它属于受管范围，external=False（与 eagle_sync 的口径一致）。
            "external": not bool(found.get("in_root")),
            "in_root": bool(found.get("in_root")),
        }
        new_state_folders = list(retained_entries) + [state_entry]

        # 依次原子落盘：curated → imported（若存在）→ state。
        if cur_idx is not None:
            _atomic_write_json(curated_path, cur_raw)
        if imp_idx is not None:
            _atomic_write_json(imported_path, imp_raw)
        state["folders"] = new_state_folders
        _atomic_write_json(state_path, state)
        bound = True
    else:
        if cur_idx is not None:
            cur_artists[cur_idx].pop("eagle_folder_id", None)
        if imp_idx is not None:
            imp_artists[imp_idx].pop("eagle_folder_id", None)
        if cur_idx is not None:
            _atomic_write_json(curated_path, cur_raw)
        if imp_idx is not None:
            _atomic_write_json(imported_path, imp_raw)
        state["folders"] = list(retained_entries)
        _atomic_write_json(state_path, state)
        bound = False

    # 绑定响应里的 folder 必须与绑定后的实际关联一致：刚绑定到原本无人关联的文件夹时，
    # 预写入快照的 linked_* 还是空串，这里按更新后的 curated/state 重新计算一次
    # （共享文件夹仍按 curated 顺序取首位，与 list_folders 同口径）。
    if bound and folder_payload is not None:
        link_after = _build_linked_map(cur_artists, _state_folder_entries(state))
        artist_link = link_after.get(fid)
        folder_payload["linked_artist_id"] = artist_link[0] if artist_link else ""
        folder_payload["linked_artist_name"] = artist_link[1] if artist_link else ""

    folders_out = _normalize_state_folders(state.get("folders") or [])
    artist_out = copy.deepcopy(primary_artist)
    binding: Dict[str, Any] = {
        "artist_id": aid,
        "artist_name": _text(artist_out.get("name")) or artist_name,
        "folder_id": fid or None,
        "folder": copy.deepcopy(folder_payload) if folder_payload is not None else None,
        "bound": bound,
    }
    return {
        "artist": artist_out,
        "folder": folder_payload,
        "folders": folders_out,
        "binding": binding,
    }


def bind_folder(
    artist_id: Any,
    folder_id: Any,
    data_dir: Optional[Any] = None,
    state_file: Optional[Any] = None,
    curated_file: Optional[Any] = None,
    imported_file: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_base: Optional[str] = None,
) -> Dict[str, Any]:
    """绑定已有 Eagle 文件夹；folder_id 为空或不存在时抛 ValueError。"""
    fid = _text(folder_id)
    if not fid:
        raise ValueError("folder_id 不能为空；解绑请调用 unbind_folder 或传 None")
    return set_artist_folder(
        artist_id, fid, data_dir=data_dir, state_file=state_file,
        curated_file=curated_file, imported_file=imported_file,
        timeout=timeout, api_base=api_base,
    )


def unbind_folder(
    artist_id: Any,
    data_dir: Optional[Any] = None,
    state_file: Optional[Any] = None,
    curated_file: Optional[Any] = None,
    imported_file: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_base: Optional[str] = None,
) -> Dict[str, Any]:
    """解除画师与 Eagle 文件夹的关联（只改本地镜像/state，不删 Eagle 内容）。"""
    return set_artist_folder(
        artist_id, None, data_dir=data_dir, state_file=state_file,
        curated_file=curated_file, imported_file=imported_file,
        timeout=timeout, api_base=api_base,
    )


# ---------------------------------------------------------------------------
# 收藏集文件夹树 -> Eagle 文件夹结构（只动文件夹，不动任何图片 item）
# ---------------------------------------------------------------------------
#
# 与 list_folders/bind_folder 完全不同的一组能力：
#   * 输入：本地 data/folders.json（根 + 子夹，最多 3 级）
#   * 输出：在 Eagle 的独立顶层根（默认「收藏集」）下镜像文件夹结构
#   * 绝不调用 item/add、item/update、item/list，不改/移/删已有图片 item；
#     不碰「画师收集器」根、画师/爬虫文件夹与外部绑定。
#   * 只调用 folder/create 与 folder/update(name/parent)，没有 folder/delete。
#   * 默认 dry-run；真实写入需显式 apply=True + allow_write=True + 环境变量
#     EAGLE_TREE_SYNC_ENABLED=1，三者缺一不可（防止被普通同步/误触自动执行）。
#   * 映射持久化在独立的 data/eagle_tree_state.json；dry-run 不写该文件。
#   * 本地删除的文件夹不会从 Eagle 删除，而是作为孤儿保留并报告；Eagle API 无
#     删除文件夹能力，已创建的文件夹无法自动回滚（失败时保留已落盘映射）。
#
# 目录映射与冲突策略：
#   - 已映射且仍位于「收藏集」子树内的 Eagle 文件夹：按 id 复用，仅在本地改名/
#     改父级时发 folder/update；不移动/清理无关文件夹。
#   - 已映射但位于子树之外（被手动移走）：不自动抢回/重建，报告冲突且整轮不写。
#   - 旧根被手动删除后重新创建：旧映射视为失效并释放（不移动外部旧文件夹），
#     在新建的根下重新建/按同名子夹 adopt。
#   - 本地父级关系反转导致 Eagle 当前祖先-后代环：报告冲突且整轮不写。
#   - 无映射时只在受管父夹下按同名 adopt；其余一律 create；不移动任何已有 item。

TREE_STATE_FILE_NAME = "eagle_tree_state.json"
TREE_ROOT_DEFAULT = "收藏集"
TREE_SYNC_ENABLED_ENV = "EAGLE_TREE_SYNC_ENABLED"
TREE_MAX_DEPTH = 3
TREE_MAX_NAME_LEN = 30
TREE_VERSION = 1


def _tree_resolve_paths(
    data_dir: Optional[Any],
    folders_file: Optional[Any],
    tree_state_file: Optional[Any],
) -> Tuple[Path, Path]:
    if data_dir is not None:
        base_dir = Path(data_dir).expanduser().resolve()
    else:
        env_dir = _text(os.environ.get("EAGLE_LINKS_DATA_DIR"))
        base_dir = Path(env_dir).expanduser().resolve() if env_dir else DEFAULT_DATA_DIR.resolve()
    folders_path = Path(folders_file).expanduser().resolve() if folders_file else (base_dir / "folders.json")
    if tree_state_file:
        state_path = Path(tree_state_file).expanduser().resolve()
    else:
        env_state = _text(os.environ.get("EAGLE_TREE_STATE_FILE"))
        state_path = Path(env_state).expanduser().resolve() if env_state else (base_dir / TREE_STATE_FILE_NAME)
    return folders_path, state_path


def _tree_normalize_root_name(value: Any) -> str:
    name = _text(value)
    if not name:
        raise ValueError("收藏集根文件夹名称不能为空")
    name = re.sub(r"\s+", " ", name).strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("收藏集根文件夹名称不能含控制字符")
    if "/" in name or "\\" in name:
        raise ValueError("收藏集根文件夹名称不能含斜杠/反斜杠（只能是顶层单级名称）")
    if len(name) > 100:
        raise ValueError("收藏集根文件夹名称过长（最多 100 字符）")
    return name


def _tree_normalize_folder_name(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("收藏集文件夹名称必须是字符串")
    name = re.sub(r"\s+", " ", value).strip()
    if not name:
        raise ValueError("收藏集存在空文件夹名称")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\u200b\u200c\u200d\ufeff" for ch in name):
        raise ValueError(f"收藏集文件夹名称含控制/不可见字符：{value!r}")
    # 与 app/folders.py 一致：唯一允许带斜杠的名字是「游戏/资讯」。
    if ("/" in name or "\\" in name) and name != "游戏/资讯":
        raise ValueError(f"收藏集文件夹名称不能含斜杠（仅「游戏/资讯」例外）：{name!r}")
    if len(name) > TREE_MAX_NAME_LEN:
        raise ValueError(f"收藏集文件夹名称超过 {TREE_MAX_NAME_LEN} 字：{name!r}")
    if name == "全部":
        raise ValueError("收藏集文件夹名称不能使用保留名「全部」")
    return name


def _tree_order_number(value: Any, fallback: int) -> float:
    if isinstance(value, bool):
        return float(fallback)
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(_text(value))
    except (TypeError, ValueError):
        return float(fallback)


def _load_collection_folder_tree(path: Path) -> List[Dict[str, Any]]:
    """读取并严格校验 data/folders.json；返回按父先于子排序的规范本地节点。"""
    if not path.exists():
        return []
    raw = _read_json_file(path, strict=True)
    if raw is None:
        return []
    if isinstance(raw, dict):
        folder_list = raw.get("folders")
        if not isinstance(folder_list, list):
            raise ValueError(f"收藏集 folders 文件缺少 folders 数组：{path}")
    elif isinstance(raw, list):
        folder_list = raw
    else:
        raise ValueError(f"收藏集 folders 文件格式异常（应为对象或数组）：{path}")

    nodes: Dict[str, Dict[str, Any]] = {}
    index_order: List[str] = []
    for idx, raw_item in enumerate(folder_list):
        if not isinstance(raw_item, dict):
            raise ValueError(f"收藏集 folders 第 {idx + 1} 项不是对象")
        raw_id = raw_item.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError(f"收藏集 folders 第 {idx + 1} 项缺少字符串 id")
        local_id = raw_id.strip()
        if len(local_id) > 80 or local_id.startswith("<new-"):
            raise ValueError(f"收藏集文件夹 id 非法或过长：{local_id!r}")
        if local_id in nodes:
            raise ValueError(f"收藏集文件夹 id 重复：{local_id}")
        name = _tree_normalize_folder_name(raw_item.get("name"))
        parent_raw = raw_item.get("parent_id")
        if parent_raw is None:
            parent_local_id = ""
        elif isinstance(parent_raw, str):
            parent_local_id = parent_raw.strip()
        else:
            raise ValueError(f"收藏集文件夹 {local_id} 的 parent_id 必须是字符串")
        if parent_local_id == local_id:
            raise ValueError(f"收藏集文件夹不能以自己为父级：{local_id}")
        nodes[local_id] = {
            "local_id": local_id,
            "name": name,
            "parent_local_id": parent_local_id,
            "order": _tree_order_number(raw_item.get("order"), idx),
            "_index": idx,
        }
        index_order.append(local_id)

    # 父引用必须存在；逐节点向上检查环与深度（每节点最多 3 层，从根开始计）。
    for local_id, node in nodes.items():
        parent_id = node["parent_local_id"]
        if parent_id and parent_id not in nodes:
            raise ValueError(f"收藏集文件夹 {local_id} 的 parent_id 不存在：{parent_id}")
        seen: set = set()
        chain: List[str] = []
        current = local_id
        while current:
            if current in seen:
                raise ValueError(f"收藏集文件夹父子关系存在环（{local_id}）")
            seen.add(current)
            chain.append(current)
            current = nodes[current]["parent_local_id"]
        depth = len(chain)
        if depth > TREE_MAX_DEPTH:
            raise ValueError(
                f"收藏集文件夹 {node['name']} 深度为 {depth}，超过最多 {TREE_MAX_DEPTH} 级限制"
            )
        node["depth"] = depth
        node["path"] = "/".join(nodes[cid]["name"] for cid in reversed(chain))

    # 同级重名（忽略大小写）检查 + 按 order/原索引稳定排序。
    children: Dict[str, List[Dict[str, Any]]] = {}
    for local_id in index_order:
        node = nodes[local_id]
        children.setdefault(node["parent_local_id"], []).append(node)
    for parent_id, siblings in children.items():
        siblings.sort(key=lambda n: (float(n["order"]), int(n["_index"])))
        seen_names: Dict[str, str] = {}
        for sibling in siblings:
            folded = sibling["name"].casefold()
            if folded in seen_names:
                raise ValueError(
                    f"收藏集同级文件夹重名（忽略大小写）：{seen_names[folded]!r} 与 {sibling['name']!r}"
                )
            seen_names[folded] = sibling["name"]

    ordered: List[Dict[str, Any]] = []

    def walk(parent_id: str) -> None:
        for node in children.get(parent_id, []):
            ordered.append({
                "local_id": node["local_id"],
                "name": node["name"],
                "parent_local_id": node["parent_local_id"],
                "order": node["order"],
                "depth": node["depth"],
                "path": node["path"],
            })
            walk(node["local_id"])

    walk("")
    if len(ordered) != len(nodes):
        raise ValueError("收藏集文件夹父子关系存在环或游离节点")
    return ordered


def _load_tree_mapping_state(path: Path) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """严格读取映射状态；不存在返回空。损坏状态绝不覆盖。"""
    raw = _read_json_file(path, strict=True)
    if raw is None:
        return {}, {}, []
    if not isinstance(raw, dict):
        raise EagleLinkError(f"Eagle 文件夹映射状态损坏（应为对象）：{path}")
    folder_entries = raw.get("folders") if raw.get("folders") is not None else []
    if not isinstance(folder_entries, list):
        raise EagleLinkError(f"Eagle 文件夹映射状态损坏（folders 不是数组）：{path}")
    active: Dict[str, Dict[str, Any]] = {}
    seen_eagle: Dict[str, str] = {}
    for entry in folder_entries:
        if not isinstance(entry, dict):
            raise EagleLinkError(f"Eagle 文件夹映射状态损坏（folders 含非对象）：{path}")
        local_id = _text(entry.get("local_id"))
        eagle_id = _text(entry.get("eagle_folder_id"))
        if not local_id or not eagle_id:
            raise EagleLinkError(f"Eagle 文件夹映射状态损坏（映射缺少 local_id/eagle_folder_id）：{path}")
        if local_id in active:
            raise EagleLinkError(f"Eagle 文件夹映射状态损坏（local_id 重复：{local_id}）：{path}")
        if eagle_id in seen_eagle:
            raise EagleLinkError(
                f"Eagle 文件夹映射状态损坏（多个本地文件夹映射到同一 Eagle id {eagle_id}）：{path}"
            )
        seen_eagle[eagle_id] = local_id
        active[local_id] = dict(entry)
    orphans_raw = raw.get("orphans") if raw.get("orphans") is not None else []
    if not isinstance(orphans_raw, list):
        raise EagleLinkError(f"Eagle 文件夹映射状态损坏（orphans 不是数组）：{path}")
    orphans: List[Dict[str, Any]] = []
    orphan_seen: set = set()
    for entry in orphans_raw:
        if not isinstance(entry, dict):
            raise EagleLinkError(f"Eagle 文件夹映射状态损坏（orphans 含非对象）：{path}")
        local_id = _text(entry.get("local_id"))
        eagle_id = _text(entry.get("eagle_folder_id"))
        if not local_id or not eagle_id or local_id in orphan_seen:
            raise EagleLinkError(f"Eagle 文件夹映射状态损坏（孤儿映射非法/重复）：{path}")
        orphan_seen.add(local_id)
        orphans.append(dict(entry))
    return raw, active, orphans


def _eagle_post_json(
    path: str,
    payload: Dict[str, Any],
    *,
    api_base: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Any:
    """POST Eagle V2 JSON；只用于本节的 folder/create 与 folder/update。"""
    base = _resolve_api_base(api_base)
    url = base + path
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urlrequest.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
    )
    try:
        with urlrequest.urlopen(req, timeout=float(timeout or DEFAULT_TIMEOUT)) as response:
            body = response.read()
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001 - 仅用于错误展示
            detail = ""
        raise EagleLinkError(
            f"Eagle API {path} HTTP {exc.code}" + (f"：{detail}" if detail else "")
        ) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise EagleLinkError(f"无法连接 Eagle 本地 API（{url}），请确认 Eagle 已启动：{reason}") from exc
    try:
        response_payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EagleLinkError(f"Eagle API {path} 返回非 JSON：{body[:200]!r}") from exc
    if not isinstance(response_payload, dict) or response_payload.get("status") != "success":
        detail = ""
        if isinstance(response_payload, dict):
            detail = _text(response_payload.get("message") or response_payload.get("error") or response_payload.get("msg"))
            if not detail:
                detail = json.dumps(response_payload, ensure_ascii=False)[:300]
        raise EagleLinkError(f"Eagle API {path} 返回失败：{detail or response_payload!r}")
    return response_payload.get("data")


def _tree_created_folder_id(data: Any) -> str:
    """从 folder/create 响应里提取新文件夹 id；兼容对象/数组/嵌套 data。"""
    if isinstance(data, list):
        return _tree_created_folder_id(data[0]) if data else ""
    if isinstance(data, dict):
        for key in ("id", "_id", "folderId", "folder_id"):
            value = _text(data.get(key))
            if value:
                return value
        nested = data.get("data")
        if nested is not None and nested is not data:
            return _tree_created_folder_id(nested)
    return ""


def _tree_snapshot(
    api_base: Optional[str],
    timeout: float,
) -> Tuple[List[Any], List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    roots = _fetch_eagle_tree(api_base=api_base, timeout=timeout)
    flat = _flatten_tree(roots)
    by_id: Dict[str, Dict[str, Any]] = {}
    children: Dict[str, List[Dict[str, Any]]] = {}
    for node in flat:
        fid = _text(node.get("id"))
        if not fid:
            continue
        if fid not in by_id:
            by_id[fid] = node
        parent_id = _text(node.get("parent_id"))
        if parent_id:
            children.setdefault(parent_id, []).append(node)
    return roots, flat, by_id, children


def _tree_descendants(by_id: Dict[str, Dict[str, Any]], children: Dict[str, List[Dict[str, Any]]], root_id: str) -> set:
    result: set = set()
    stack = [root_id]
    while stack:
        fid = stack.pop()
        if not fid or fid in result:
            continue
        result.add(fid)
        for child in children.get(fid, []):
            cid = _text(child.get("id"))
            if cid and cid not in result:
                stack.append(cid)
    return result


def _tree_is_ancestor(
    by_id: Dict[str, Dict[str, Any]],
    candidate_id: str,
    possible_ancestor_id: str,
) -> bool:
    """current snapshot 中 possible_ancestor_id 是否为 candidate_id 的祖先。"""
    cur = _text(candidate_id)
    guard = 0
    while cur and cur in by_id and guard < 10000:
        if cur == possible_ancestor_id:
            return True
        cur = _text(by_id[cur].get("parent_id"))
        guard += 1
    return False


def _tree_now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _tree_state_document(
    *,
    root_name: str,
    root_folder_id: str,
    folders: List[Dict[str, Any]],
    orphans: List[Dict[str, Any]],
    status: str,
    message: str,
    applied: bool,
    summary: Dict[str, Any],
    conflicts: List[Dict[str, Any]],
    verification_errors: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "version": TREE_VERSION,
        "root_name": root_name,
        "root_folder_id": root_folder_id,
        "folders": folders,
        "orphans": orphans,
        "last_sync": _tree_now_text(),
        "mode": "apply" if applied else "dry-run",
        "status": status,
        "message": message,
        "summary": summary,
        "conflicts": conflicts,
        "verification_errors": list(verification_errors or []),
    }


def sync_collection_tree(
    data_dir: Optional[Any] = None,
    folders_file: Optional[Any] = None,
    tree_state_file: Optional[Any] = None,
    timeout: float = DEFAULT_TIMEOUT,
    api_base: Optional[str] = None,
    root_name: Optional[str] = None,
    apply: bool = False,
    allow_write: bool = False,
    adopt_existing_root: bool = True,
) -> Dict[str, Any]:
    """把本地收藏集文件夹树镜像到 Eagle 独立根（默认「收藏集」）下的文件夹结构。

    仅创建/重命名/移动 Eagle 文件夹，**不调用 item/add、item/update，也不改任何
    图片 item**；不改「画师收集器」根及其画师/爬虫文件夹。默认 dry-run 只读。

    参数
    ----
    apply: False（默认）= 只读演练，不写 Eagle 也不写 state。
    allow_write: 使用 apply=True 时必须同时为 True。
    root_name: 镜像顶层根名；缺省取 EAGLE_COLLECTION_ROOT_NAME 或「收藏集」。
    adopt_existing_root: 首次运行/旧根丢失时，若顶层已有同名文件夹则复用（不移动
        其任何已有内容；同名子夹只读按名 adopt，绝不删除）。

    返回计划/结果字典（见函数末尾组装）：ok、dry_run、applied、root、folders、mapping、
    summary、conflicts、orphans、state、state_path 等。
    """
    if apply and (not allow_write or os.environ.get(TREE_SYNC_ENABLED_ENV) != "1"):
        raise EagleLinkError(
            "真实 Eagle 文件夹结构同步默认关闭（不会写 Eagle）。需显式 apply=True 且 "
            f"allow_write=True，并设置环境变量 {TREE_SYNC_ENABLED_ENV}=1 后才允许 "
            "folder/create · folder/update；当前请求未执行任何读写。"
        )

    folders_path, state_path = _tree_resolve_paths(data_dir, folders_file, tree_state_file)
    desired_root_name = _tree_normalize_root_name(
        root_name if root_name is not None else (os.environ.get("EAGLE_COLLECTION_ROOT_NAME") or TREE_ROOT_DEFAULT)
    )
    local_nodes = _load_collection_folder_tree(folders_path)
    local_by_id = {n["local_id"]: n for n in local_nodes}
    local_ids = set(local_by_id.keys())

    prev_raw, prev_map, prev_orphans_raw = _load_tree_mapping_state(state_path)
    prev_root_id = _text(prev_raw.get("root_folder_id"))
    prev_root_name = _text(prev_raw.get("root_name"))

    roots, flat, by_id, children = _tree_snapshot(api_base, timeout)

    # 1) 定位/规划专用镜像根；若旧根被删，只在原顶层同名夹存在时 adopt，否则新建。
    conflicts: List[Dict[str, Any]] = []
    released: List[Dict[str, Any]] = []
    stale_mappings: List[Dict[str, Any]] = []
    root_id = ""
    root_action = "none"
    root_was_recreated = False
    root_current_name = ""
    top_candidates: List[Dict[str, Any]] = []
    for raw_root in roots:
        if not isinstance(raw_root, dict):
            continue
        cid = _text(raw_root.get("id"))
        cname = _text(raw_root.get("name"))
        if cid and cid in by_id and cname == desired_root_name:
            top_candidates.append(by_id[cid])
    if prev_root_id and prev_root_id in by_id:
        root_id = prev_root_id
        root_current_name = _text(by_id[root_id].get("name"))
        if local_nodes and root_current_name != desired_root_name:
            root_action = "rename"
        else:
            root_action = "reuse"
    else:
        if prev_root_id:
            root_was_recreated = True
        if len(top_candidates) > 1:
            raise EagleLinkError(
                f"Eagle 顶层存在多个同名「{desired_root_name}」文件夹，无法安全确定镜像根；"
                "请手动整理为唯一顶层同名夹，或通过 root_name 指定另一个名称。"
            )
        if len(top_candidates) == 1:
            if not adopt_existing_root:
                raise EagleLinkError(
                    f"Eagle 顶层已存在「{desired_root_name}」但 adopt_existing_root=False；"
                    "为避免接管未受管文件夹，未做任何写入。请换 root_name 或显式允许复用。"
                )
            root_id = _text(top_candidates[0].get("id"))
            root_current_name = _text(top_candidates[0].get("name"))
            root_action = "adopt"
        elif local_nodes:
            root_action = "create"
        else:
            root_action = "none"

    managed_ids = _tree_descendants(by_id, children, root_id) if root_id else set()

    # 2) 旧映射失效/孤儿处理。先计算孤儿保留与“不可再被 adopt 的旧 id”。
    active_old_ids = set(prev_map.keys())
    old_orphans_by_local: Dict[str, Dict[str, Any]] = {}
    for entry in prev_orphans_raw:
        lid = _text(entry.get("local_id"))
        if lid and lid not in old_orphans_by_local:
            old_orphans_by_local[lid] = dict(entry)
    orphans: List[Dict[str, Any]] = []
    orphan_seen_local: set = set()
    orphan_seen_eagle: set = set()

    def consider_orphan(entry: Dict[str, Any], lid: str, source: str) -> None:
        if not lid or lid in local_ids or lid in orphan_seen_local:
            return
        eid = _text(entry.get("eagle_folder_id"))
        if not eid or eid == root_id or eid in orphan_seen_eagle:
            return
        if eid in by_id and eid in managed_ids:
            orphan_seen_local.add(lid)
            orphan_seen_eagle.add(eid)
            orphans.append({
                "local_id": lid,
                "eagle_folder_id": eid,
                "name": _text(entry.get("name")) or _text(by_id[eid].get("name")),
                "path": _text(entry.get("path")),
                "reason": "local_folder_removed",
                "source": source,
                "exists": True,
            })
        else:
            released.append({
                "local_id": lid, "eagle_folder_id": eid,
                "reason": "orphan_not_in_managed_root",
            })

    for lid, entry in prev_map.items():
        if lid not in local_ids:
            consider_orphan(entry, lid, "active_removed")
    for lid, entry in old_orphans_by_local.items():
        consider_orphan(entry, lid, "orphan")

    reserved_existing_ids = set()
    reserved_existing_ids.add(root_id)
    reserved_existing_ids.update(orphan_seen_eagle)
    # 已被本地删除但仍在受管树内的孤儿夹只允许“同 local_id 重新出现”时按 id
    # 复活映射；不能被其它新本地文件夹按名字顺手 adopt。
    for _lid, entry in old_orphans_by_local.items():
        _eid = _text(entry.get("eagle_folder_id"))
        if _eid:
            reserved_existing_ids.add(_eid)
    for lid, entry in prev_map.items():
        eid = _text(entry.get("eagle_folder_id"))
        if lid in local_ids or lid not in local_ids:
            # 之前属于任意本地节点的 id 都不能被按名 adopt「捡走」；它们要么仍映射，
            # 要么已被释放/冲突（避免把遗漏状态误当成新夹）。
            reserved_existing_ids.add(eid)

    # 3) 逐个本地节点生成计划（父先于子）。
    resolved: Dict[str, str] = {}
    plan_folders: List[Dict[str, Any]] = []
    mapping: Dict[str, str] = {}
    used_ids: set = set()
    root_placeholder = f"<new-root:{desired_root_name}>"

    for node in local_nodes:
        lid = node["local_id"]
        name = node["name"]
        parent_lid = node["parent_local_id"]
        if parent_lid:
            desired_parent = resolved.get(parent_lid)
            if desired_parent is None:
                raise EagleLinkError(f"内部规划错误：本地文件夹 {lid} 的父级未先规划")
        else:
            desired_parent = root_id if root_id else root_placeholder

        prev_entry = prev_map.get(lid)
        if prev_entry:
            candidate_id = _text(prev_entry.get("eagle_folder_id"))
        elif lid in old_orphans_by_local:
            # 本地删除后同名同 id 重新出现（撤销删除）：如旧 Eagle 夹仍在受管树内，
            # 按 id 复活映射并仅更新变化字段，避免新建重复文件夹。
            candidate_id = _text(old_orphans_by_local[lid].get("eagle_folder_id"))
        else:
            candidate_id = ""
        valid_candidate = bool(
            candidate_id and candidate_id in by_id and candidate_id in managed_ids
            and candidate_id != root_id and candidate_id not in used_ids
        )

        if candidate_id and not valid_candidate and candidate_id in by_id and not root_was_recreated:
            # 曾映射的 Eagle 文件夹被移到受管根子树之外：安全第一，不自动移动/抢回。
            conflicts.append({
                "code": "mapped_folder_outside_root",
                "local_id": lid,
                "eagle_folder_id": candidate_id,
                "message": (
                    f"本地文件夹「{node['path']}」映射的 Eagle 夹 {candidate_id} 已不在「{desired_root_name}」"
                    "受管根子树内（可能被手动移动）；为安全未自动移动/重建。请确认后修正映射状态。"
                ),
            })
            resolved[lid] = candidate_id
            mapping[lid] = candidate_id
            used_ids.add(candidate_id)
            plan_folders.append({
                "local_id": lid, "name": name, "path": node["path"],
                "parent_local_id": parent_lid, "depth": node["depth"], "order": node["order"],
                "eagle_folder_id": candidate_id, "eagle_parent_id": desired_parent,
                "current_name": _text(by_id[candidate_id].get("name")),
                "current_parent_id": _text(by_id[candidate_id].get("parent_id")),
                "action": "conflict", "changes": {}, "planned": False, "exists": True,
            })
            continue

        if candidate_id and not valid_candidate and candidate_id in by_id and root_was_recreated:
            released.append({
                "local_id": lid, "eagle_folder_id": candidate_id,
                "reason": "old_root_recreated",
            })

        if valid_candidate:
            current = by_id[candidate_id]
            current_name = _text(current.get("name"))
            current_parent = _text(current.get("parent_id"))
            target_is_existing = bool(desired_parent and desired_parent in by_id)
            name_change = current_name != name
            parent_change = current_parent != desired_parent
            # 父级关系反转检测：目标父夹当前是 candidate 的后代时，直接移动会成环。
            if parent_change and target_is_existing and _tree_is_ancestor(by_id, desired_parent, candidate_id):
                conflicts.append({
                    "code": "reparent_cycle",
                    "local_id": lid,
                    "eagle_folder_id": candidate_id,
                    "target_parent_id": desired_parent,
                    "message": (
                        f"本地文件夹「{node['path']}」的新父级 {desired_parent} 在当前 Eagle 中位于 "
                        f"{candidate_id} 的子树内，直接移动会形成环；请先在 Eagle 手动解套或分步调整。"
                    ),
                })
                resolved[lid] = candidate_id
                mapping[lid] = candidate_id
                used_ids.add(candidate_id)
                plan_folders.append({
                    "local_id": lid, "name": name, "path": node["path"],
                    "parent_local_id": parent_lid, "depth": node["depth"], "order": node["order"],
                    "eagle_folder_id": candidate_id, "eagle_parent_id": desired_parent,
                    "current_name": current_name, "current_parent_id": current_parent,
                    "action": "conflict", "changes": {}, "planned": False, "exists": True,
                })
                continue
            changes: Dict[str, Any] = {}
            if name_change:
                changes["name"] = name
            if parent_change:
                changes["parent"] = desired_parent
            if name_change and parent_change:
                action = "rename+move"
            elif name_change:
                action = "rename"
            elif parent_change:
                action = "move"
            else:
                action = "noop"
            resolved[lid] = candidate_id
            mapping[lid] = candidate_id
            used_ids.add(candidate_id)
            plan_folders.append({
                "local_id": lid, "name": name, "path": node["path"],
                "parent_local_id": parent_lid, "depth": node["depth"], "order": node["order"],
                "eagle_folder_id": candidate_id, "eagle_parent_id": desired_parent,
                "current_name": current_name, "current_parent_id": current_parent,
                "action": action, "changes": changes,
                "planned": action != "noop", "exists": True,
            })
            continue

        # 无有效映射：仅在真实存在的受管父夹下、且未被旧映射/孤儿占用的同级同名夹中 adopt。
        adopted: Optional[Dict[str, Any]] = None
        if desired_parent and desired_parent in managed_ids and desired_parent in by_id:
            for child in children.get(desired_parent, []):
                cid = _text(child.get("id"))
                cname = _text(child.get("name"))
                if (
                    cid and cid in managed_ids and cid != root_id and cname == name
                    and cid not in used_ids and cid not in reserved_existing_ids
                ):
                    adopted = child
                    break
        if adopted is not None:
            aid = _text(adopted.get("id"))
            resolved[lid] = aid
            mapping[lid] = aid
            used_ids.add(aid)
            plan_folders.append({
                "local_id": lid, "name": name, "path": node["path"],
                "parent_local_id": parent_lid, "depth": node["depth"], "order": node["order"],
                "eagle_folder_id": aid, "eagle_parent_id": desired_parent,
                "current_name": _text(adopted.get("name")),
                "current_parent_id": _text(adopted.get("parent_id")),
                "action": "adopt", "changes": {}, "planned": False, "exists": True,
            })
            continue

        # 新建：dry-run 用确定性的占位 id，apply 时替换为 Eagle 返回的真实 id。
        placeholder = f"<new-folder:{lid}>"
        resolved[lid] = placeholder
        mapping[lid] = placeholder
        plan_folders.append({
            "local_id": lid, "name": name, "path": node["path"],
            "parent_local_id": parent_lid, "depth": node["depth"], "order": node["order"],
            "eagle_folder_id": placeholder, "eagle_parent_id": desired_parent,
            "current_name": "", "current_parent_id": "",
            "action": "create", "changes": {"name": name, "parent": desired_parent},
            "planned": True, "exists": False,
        })

    # 4) 汇总与拟定 state。
    action_counts: Dict[str, int] = {}
    for fp in plan_folders:
        action_counts[fp["action"]] = action_counts.get(fp["action"], 0) + 1
    local_create_count = action_counts.get("create", 0)
    root_create = root_action == "create"
    root_rename = root_action == "rename"
    if root_action == "create":
        root_preview_id = root_placeholder
    elif root_action in ("reuse", "adopt", "rename"):
        root_preview_id = root_id
    else:
        root_preview_id = ""
    eagle_writes = local_create_count + root_create + int(root_rename) + sum(
        action_counts.get(k, 0) for k in ("rename", "move", "rename+move")
    )
    summary: Dict[str, Any] = {
        "local_folders": len(local_nodes),
        "create": local_create_count + int(root_create),
        "local_create": local_create_count,
        "root_create": int(root_create),
        "root_rename": int(root_rename),
        "adopt": action_counts.get("adopt", 0),
        "rename": action_counts.get("rename", 0),
        "move": action_counts.get("move", 0),
        "rename_move": action_counts.get("rename+move", 0),
        "noop": action_counts.get("noop", 0),
        "conflict": action_counts.get("conflict", 0),
        "orphans": len(orphans),
        "conflicts": len(conflicts),
        "eagle_writes": eagle_writes,
    }
    root_plan: Dict[str, Any] = {
        "action": root_action,
        "name": desired_root_name,
        "eagle_folder_id": root_preview_id,
        "current_name": root_current_name,
        "changes": {"name": desired_root_name} if root_rename else {},
        "planned": bool(root_create or root_rename),
        "will_create": root_create,
        "will_rename": root_rename,
    }
    ok_plan = not conflicts
    now = _tree_now_text()
    provisional_folders: List[Dict[str, Any]] = []
    for fp in plan_folders:
        if fp["action"] == "conflict":
            continue
        parent_lid = fp["parent_local_id"]
        provisional_folders.append({
            "local_id": fp["local_id"],
            "eagle_folder_id": fp["eagle_folder_id"],
            "name": fp["name"],
            "path": fp["path"],
            "parent_local_id": parent_lid,
            "parent_eagle_folder_id": (mapping.get(parent_lid) if parent_lid else root_preview_id),
            "depth": fp["depth"],
            "order": fp["order"],
        })
    if not local_nodes:
        msg = (
            f"本地收藏集为空：没有可镜像的文件夹；根「{desired_root_name}」"
            + ("保留现状" if root_preview_id else "不存在")
            + f"；保留孤儿映射 {len(orphans)} 个（Eagle 文件夹与图片均未改动）。"
        )
    elif conflicts:
        msg = f"发现 {len(conflicts)} 项映射冲突，未执行任何 Eagle/state 写入；请先处理冲突。"
    elif apply:
        msg = (
            f"将应用收藏集结构：本地 {len(local_nodes)} 个文件夹；计划创建 {summary['create']} 个"
            f"（含根 {int(root_create)}）、改名 {summary['rename']}、移动 {summary['move']}、"
            f"改名并移动 {summary['rename_move']}、按名复用 {summary['adopt']}、无需改动 {summary['noop']}。"
        )
    else:
        msg = (
            f"只读规划：本地 {len(local_nodes)} 个文件夹；将创建 {summary['create']} 个"
            f"（含根 {int(root_create)}）、改名 {summary['rename']}、移动 {summary['move']}、"
            f"改名并移动 {summary['rename_move']}、按名复用 {summary['adopt']}、无需改动 {summary['noop']}；"
            f"保留孤儿 {len(orphans)}；不改任何图片 item；未写 Eagle/state。"
        )
    if conflicts and not ok_plan:
        status = "conflict"
    elif not apply:
        status = "planned" if ok_plan else "conflict"
    else:
        status = "pending"
    base_state = _tree_state_document(
        root_name=desired_root_name, root_folder_id=root_preview_id,
        folders=provisional_folders, orphans=orphans, status=status, message=msg,
        applied=False, summary=summary, conflicts=conflicts,
    )

    result: Dict[str, Any] = {
        "ok": ok_plan, "dry_run": not apply, "applied": False,
        "available": True, "root_name": desired_root_name,
        "root_folder_id": root_preview_id, "root": root_plan,
        "folders": plan_folders, "mapping": mapping, "summary": summary,
        "conflicts": conflicts, "released": released, "stale_mappings": stale_mappings,
        "orphans": orphans, "warnings": [], "state_path": str(state_path),
        "data_dir": str(state_path.parent), "folders_file": str(folders_path),
        "state": base_state, "message": msg, "last_sync": now,
    }
    if not apply or not ok_plan:
        return result

    # 5) 真实 apply（已通过双重门禁且无冲突）：只是文件夹 API，不碰任何 item。
    warnings: List[str] = []
    if orphans:
        warnings.append(
            f"本地已删除的 {len(orphans)} 个文件夹保留在 Eagle 中且不参与本轮写入（Eagle API 无删除文件夹能力）。"
        )
    actual_mapping: Dict[str, str] = {}
    existing_root_id = root_id

    def current_active_folders() -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for fp in plan_folders:
            lid = fp["local_id"]
            if lid not in actual_mapping:
                continue
            parent_lid = fp["parent_local_id"]
            rows.append({
                "local_id": lid,
                "eagle_folder_id": actual_mapping[lid],
                "name": fp["name"],
                "path": fp["path"],
                "parent_local_id": parent_lid,
                "parent_eagle_folder_id": (actual_mapping.get(parent_lid) if parent_lid else active_root_id),
                "depth": fp["depth"], "order": fp["order"],
            })
        return rows

    active_root_id = root_preview_id

    def persist(status: str, message: str, *, verification_errors: Optional[List[str]] = None) -> Dict[str, Any]:
        doc = _tree_state_document(
            root_name=desired_root_name, root_folder_id=active_root_id,
            folders=current_active_folders(), orphans=orphans,
            status=status, message=message, applied=True,
            summary=summary, conflicts=conflicts, verification_errors=verification_errors,
        )
        doc["last_sync"] = now
        _atomic_write_json(state_path, doc)
        return doc

    before_ids = set(by_id.keys())
    try:
        if root_action == "create":
            created = _eagle_post_json(
                "/api/v2/folder/create", {"name": desired_root_name},
                api_base=api_base, timeout=timeout,
            )
            new_root = _tree_created_folder_id(created)
            if not new_root:
                # 响应未带 id：只读重查顶层，按“之前不存在 + 同名”确定唯一新建根。
                _r2, _f2, b2, _c2 = _tree_snapshot(api_base, timeout)
                cands = [
                    n["id"] for n in b2.values()
                    if n.get("parent_id") == "" and _text(n.get("name")) == desired_root_name
                    and n["id"] not in before_ids
                ]
                if len(cands) == 1:
                    new_root = cands[0]
            if not new_root:
                raise EagleLinkError(
                    "folder/create 根文件夹已提交但无法确定新 id；未继续创建子夹。请重新运行 dry-run 查看实际状态。"
                )
            active_root_id = new_root
            existing_root_id = new_root
            actual_mapping = {}
            persist("partial", f"已创建收藏集根文件夹（{new_root}），正在创建/调整子文件夹…")
        elif root_action == "rename":
            _eagle_post_json(
                "/api/v2/folder/update", {"id": existing_root_id, "name": desired_root_name},
                api_base=api_base, timeout=timeout,
            )
            persist("partial", f"已重命名收藏集根文件夹为「{desired_root_name}」，正在调整子文件夹…")

        for fp in plan_folders:
            lid = fp["local_id"]
            action = fp["action"]
            if action == "conflict":
                continue
            parent_lid = fp["parent_local_id"]
            if parent_lid:
                desired_parent = actual_mapping.get(parent_lid)
                if not desired_parent:
                    raise EagleLinkError(f"无法写入「{fp['path']}」：父级本地文件夹尚未创建/完成映射")
            else:
                desired_parent = active_root_id
            if action == "create":
                created = _eagle_post_json(
                    "/api/v2/folder/create", {"name": fp["name"], "parent": desired_parent},
                    api_base=api_base, timeout=timeout,
                )
                new_id = _tree_created_folder_id(created)
                if not new_id:
                    _r2, _f2, b2, _c2 = _tree_snapshot(api_base, timeout)
                    cands = [
                        n["id"] for n in b2.values()
                        if _text(n.get("parent_id")) == desired_parent
                        and _text(n.get("name")) == fp["name"]
                        and n["id"] not in before_ids and n["id"] not in actual_mapping.values()
                    ]
                    if len(cands) == 1:
                        new_id = cands[0]
                if not new_id:
                    raise EagleLinkError(
                        f"folder/create 已提交但无法确定「{fp['path']}」的新 id；已保存此前映射，请重跑 dry-run 核对。"
                    )
                actual_mapping[lid] = new_id
                before_ids.add(new_id)
                persist("partial", f"已创建文件夹「{fp['path']}」（{new_id}），继续处理其余文件夹…")
            elif action in ("noop", "rename", "move", "rename+move", "adopt"):
                eid = fp["eagle_folder_id"]
                actual_mapping[lid] = eid
                if action == "adopt":
                    # 只在本地映射状态中记录复用关系；不修改 Eagle 文件夹。
                    persist("partial", f"已按同名复用文件夹「{fp['path']}」（{eid}），继续处理其余文件夹…")
                elif action in ("rename", "move", "rename+move"):
                    payload: Dict[str, Any] = {"id": eid}
                    if "name" in fp["changes"]:
                        payload["name"] = fp["name"]
                    if "parent" in fp["changes"]:
                        payload["parent"] = desired_parent
                    _eagle_post_json(
                        "/api/v2/folder/update", payload,
                        api_base=api_base, timeout=timeout,
                    )
                    persist("partial", f"已更新文件夹「{fp['path']}」（{eid}），继续处理其余文件夹…")
            else:
                raise EagleLinkError(f"未知的文件同步动作：{action}")

    except Exception as exc:  # noqa: BLE001 - 保留部分映射并报告，不静默回滚
        partial_message = (
            f"应用收藏集文件夹结构时失败：{exc}。已完成/已提交的文件夹不会自动回滚；"
            "已尽力保存当前映射，请先运行只读 dry-run 核对实际状态后再决定如何处理。"
        )
        try:
            error_doc = persist("error", partial_message)
            result["state"] = error_doc
            result["warnings"] = warnings + ["应用中断：已保存部分映射；Eagle 无文件夹删除 API，无法自动回滚。"]
        except Exception as state_exc:  # noqa: BLE001
            result["warnings"] = warnings + [f"应用失败后写入映射状态也失败：{state_exc}"]
        result["applied"] = bool(actual_mapping) or bool(root_rename)
        result["ok"] = False
        result["message"] = partial_message
        result["mapping"] = dict(actual_mapping)
        result["root_folder_id"] = active_root_id
        result["state_path"] = str(state_path)
        if isinstance(exc, (EagleLinkError, ValueError)):
            raise EagleLinkError(partial_message) from exc
        raise EagleLinkError(partial_message) from exc

    # 6) 写后只读核验：真实 id/名称/父级必须以 Eagle 为准；不一致不静默报成功。
    verify_errors: List[str] = []
    final_state: Dict[str, Any]
    final_roots, _final_flat, final_by_id, _final_children = _tree_snapshot(api_base, timeout)
    final_root_node = final_by_id.get(active_root_id)
    if final_root_node is None:
        verify_errors.append(f"根文件夹 {active_root_id} 写入后未在 Eagle 树中找到")
    else:
        if _text(final_root_node.get("name")) != desired_root_name:
            verify_errors.append(
                f"根文件夹 {active_root_id} 名称校验失败：期望「{desired_root_name}」，实际「{final_root_node.get('name')}」"
            )
    for fp in plan_folders:
        lid = fp["local_id"]
        eid = actual_mapping.get(lid)
        if not eid:
            verify_errors.append(f"本地文件夹「{fp['path']}」未获得 Eagle 映射")
            continue
        node = final_by_id.get(eid)
        if node is None:
            verify_errors.append(f"文件夹「{fp['path']}」写入后未在 Eagle 树中找到（id={eid}）")
            continue
        parent_expected = actual_mapping.get(fp["parent_local_id"]) if fp["parent_local_id"] else active_root_id
        if _text(node.get("name")) != fp["name"]:
            verify_errors.append(
                f"文件夹 {eid} 名称校验失败：期望「{fp['name']}」，实际「{node.get('name')}」"
            )
        if _text(node.get("parent_id")) != _text(parent_expected):
            verify_errors.append(
                f"文件夹「{fp['path']}」({eid}) 父级校验失败：期望 {parent_expected}，"
                f"实际 {node.get('parent_id')}"
            )
    summary["eagle_writes"] = eagle_writes
    final_status = "ok" if not verify_errors else "error"
    final_message = (
        f"收藏集结构同步完成：创建 {summary['create']} 个（含根 {int(root_create)}）、改名 {summary['rename']}、"
        f"移动 {summary['move']}、改名并移动 {summary['rename_move']}、按名复用 {summary['adopt']}、"
        f"无需改动 {summary['noop']}；孤儿 {len(orphans)} 个保留；写后校验通过；未改任何图片 item。"
        if not verify_errors else
        f"收藏集结构写入已提交，但写后校验发现 {len(verify_errors)} 项不一致："
        f"{verify_errors[0]}。Eagle 已发生的文件夹变更不会自动回滚；映射已保存，请运行 dry-run 核对。"
    )
    if verify_errors:
        warnings.append("写后校验不一致；未自动重试或回滚，请先只读核验。")
    if root_was_recreated and released:
        warnings.append(f"旧根已不存在：{len(released)} 个旧映射被释放；旧 Eagle 文件夹未被移动或删除、旧图片未被改动。")
    if stale_mappings:
        warnings.append(f"{len(stale_mappings)} 个旧映射在 Eagle 中已找不到，已按新文件夹处理。")
    final_state = persist(final_status, final_message, verification_errors=verify_errors)
    result.update({
        "ok": not verify_errors, "applied": True, "dry_run": False,
        "root_folder_id": active_root_id, "root": {**root_plan, "eagle_folder_id": active_root_id,
                                                   "planned": False, "action": (
                                                       "create" if root_action == "create" else root_action
                                                   )},
        "mapping": dict(actual_mapping), "state": final_state, "message": final_message,
        "warnings": warnings, "summary": summary,
    })
    result["folders"] = [
        {
            **fp,
            "eagle_folder_id": actual_mapping.get(fp["local_id"], fp["eagle_folder_id"]),
            "eagle_parent_id": (
                actual_mapping.get(fp["parent_local_id"]) if fp["parent_local_id"] else active_root_id
            ),
            "planned": False,
            "exists": True,
        }
        for fp in plan_folders
    ]
    return result


__all__ = [
    "EagleLinkError",
    "EAGLE_BASE",
    "ROOT_FOLDER_NAME",
    "list_folders",
    "bind_folder",
    "unbind_folder",
    "set_artist_folder",
    "sync_collection_tree",
]
