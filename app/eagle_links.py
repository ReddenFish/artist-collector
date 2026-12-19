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
import uuid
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


__all__ = [
    "EagleLinkError",
    "EAGLE_BASE",
    "ROOT_FOLDER_NAME",
    "list_folders",
    "bind_folder",
    "unbind_folder",
    "set_artist_folder",
]
