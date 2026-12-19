#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · 定时资料刷新（不依赖浏览器 / Chrome / 关注列表）。

读取 data/curated/artists.json 中已建档画师的主页链接，用公开接口刷新
头像、简介、数据、社交链接与最多 6 张预览图；保留用户手动改过的
主标签、细分类目、备注与 Eagle 文件夹映射。全部失败时保留旧数据并以
非零退出码提示；部分成功时退出码为 0 并在日志中列出失败项。

当前自动刷新来源：Pixiv、Twitter(X)。小红书抓取已停用（避免账号异常），
已建档的小红书旧数据会原样保留、不再访问。

用法：
    python tools/sync_all.py --source all
    python tools/sync_all.py --source pixiv,twitter
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
import traceback
import urllib.parse
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
DATA_DIR = ROOT / "data"
MEDIA_DIR = DATA_DIR / "images"
CURATED_FILE = DATA_DIR / "curated" / "artists.json"
CURATED_BAK = DATA_DIR / "curated" / "artists.json.bak"
MIRROR_FILE = DATA_DIR / "imported" / "artists.json"

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

try:
    import importers
except Exception as exc:  # pragma: no cover
    importers = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None

try:
    from curated_lock import CuratedLockError, CuratedLockTimeout, acquire as acquire_curated_lock
except Exception as exc:  # pragma: no cover - 正常情况下 app/curated_lock.py 存在
    acquire_curated_lock = None
    CuratedLockError = RuntimeError  # type: ignore
    CuratedLockTimeout = RuntimeError  # type: ignore
    _LOCK_IMPORT_ERROR = exc
else:
    _LOCK_IMPORT_ERROR = None

MAX_PREVIEWS = 6
PIXIV_DELAY_SECONDS = 0.6
TWITTER_DELAY_SECONDS = 0.8
SYNC_CURATED_LOCK_TIMEOUT = 120.0

_MISSING = object()

# 这些字段只能由用户/DSH 分类等写者修改，刷新永远不覆盖（即使 refreshed 与 baseline 有差异）。
_PROTECTED_REFRESH_FIELDS = frozenset({
    "id", "main_tag", "category", "categories", "sub_tags", "classified_by",
    "classified_at", "classification", "tags", "style_tags", "notes_note",
    "eagle_folder_id", "folder_id", "is_favorite", "is_pinned", "aliases",
    "following_order", "unread_count", "is_following", "is_artist", "source",
    "eagle_synced_at", "imported_at", "crawler_targets", "crawler_last",
    "crawler_count", "custom_links",
})


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = "[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg)
    print(line, flush=True)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def atomic_write_json(path: Path, data, backup_from: Path | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-sync")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if backup_from is not None and backup_from.is_file():
        try:
            backup_from.with_name(backup_from.name + ".bak").write_bytes(backup_from.read_bytes())
        except OSError:
            pass
    os.replace(str(tmp), str(path))


def parse_sources(value: str) -> list[str]:
    raw = (value or "all").strip().lower()
    out: list[str] = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part in ("all", "*", "全部", ""):
            for platform in ("pixiv", "twitter"):
                if platform not in out:
                    out.append(platform)
        elif part in ("pixiv", "p站", "pixiv.net"):
            if "pixiv" not in out:
                out.append("pixiv")
        elif part in ("twitter", "x", "推特", "twitter/x", "x.com"):
            if "twitter" not in out:
                out.append("twitter")
        # 有意忽略 xiaohongshu / xhs：小红书抓取已停用。
    return out


def _work_key(work: dict) -> str:
    for field in ("work_id", "note_id"):
        value = str(work.get(field) or "").strip()
        if value:
            return field + ":" + value
    url = str(work.get("url") or "").strip()
    if url:
        return "url:" + url
    title = str(work.get("title") or "").strip()
    if title:
        return "title:" + title
    return "image:" + str(work.get("image") or "").strip()


def _title_key(work: dict) -> str:
    return str(work.get("title") or "").strip()


def merge_artist(old: dict, raw: dict) -> dict:
    """把新抓取的数据合并进已建档记录；保留人工编辑字段与旧预览补充。"""
    merged = dict(old)
    old_stats = old.get("stats") if isinstance(old.get("stats"), dict) else {}
    new_stats = raw.get("stats") if isinstance(raw.get("stats"), dict) else {}

    # 资料字段：刷新可见信息；姓名/简介若已手工改过则保留旧值。
    for field in ("avatar", "location", "social_links", "platform_label"):
        value = raw.get(field)
        if value not in (None, "", [], {}):
            merged[field] = value
    if not str(old.get("name") or "").strip():
        merged["name"] = raw.get("name") or raw.get("nickname") or old.get("name") or ""
    if not str(old.get("bio") or "").strip():
        merged["bio"] = raw.get("bio") or ""
    if not merged.get("platform"):
        merged["platform"] = raw.get("platform") or old.get("platform") or ""

    if raw.get("stats_masked"):
        # 小红书未登录访客看到的数字带 "+"，不可信：沿用旧统计，只更新可确认的作品数。
        stats = dict(old_stats)
        posted = new_stats.get("posted")
        if posted not in (None, 0):
            stats["posted"] = posted
        merged["stats"] = stats
    else:
        stats = dict(old_stats)
        for key, value in new_stats.items():
            if key not in stats or value not in (None, 0, "", []):
                stats[key] = value
        merged["stats"] = stats

    # 人工编辑字段始终保留（导入时写入的默认值也作为当前值）。
    preserved = (
        "id", "name", "bio", "platform", "profile_url", "pixiv_id", "red_id",
        "main_tag", "category", "categories", "tags", "style_tags",
        "notes_note", "eagle_folder_id", "aliases", "following_order",
        "unread_count", "is_following", "is_artist", "source",
        "eagle_synced_at", "imported_at",
        "crawler_targets", "crawler_last", "crawler_count", "custom_links",
    )
    for field in preserved:
        if old.get(field) not in (None, "", [], {}):
            merged[field] = old[field]
    if not merged.get("name"):
        merged["name"] = raw.get("name") or raw.get("nickname") or "未命名画师"

    # 预览图：已建档画师保留原有精选与顺序，避免每次刷新都换图、Eagle 反复增删。
    # 新抓取数据只用于刷新同一件作品的元数据（标题/点赞/收藏等）；只有旧记录完全没有
    # 预览图时才采用新抓取的作品（新画师通过 /api/import 导入，天然拿到最新 6 张）。
    old_works = [w for w in (old.get("representative_works") or []) if isinstance(w, dict)]
    fresh = [w for w in (raw.get("representative_works") or []) if isinstance(w, dict)]
    fresh_by_key: dict[str, dict] = {}
    fresh_by_title: dict[str, dict] = {}
    for work in fresh:
        key = _work_key(work)
        if key and key not in fresh_by_key:
            fresh_by_key[key] = work
        title = _title_key(work)
        if title and title not in fresh_by_title:
            fresh_by_title[title] = work

    def _merge_one(old_work: dict) -> dict:
        key = _work_key(old_work)
        title = _title_key(old_work)
        fresh_work = fresh_by_key.get(key)
        if fresh_work is None and title:
            fresh_work = fresh_by_title.get(title)
        if fresh_work is None:
            item = copy.deepcopy(old_work)
            if not item.get("image"):
                item["image"] = item.get("image_file") or item.get("cover") or ""
            return item
        item = copy.deepcopy(fresh_work)
        # 旧作品指向已经落盘的本地图片；保持路径不变，避免替换本地图片或重复下载。
        old_image = str(old_work.get("image") or "").strip()
        if old_image:
            item["image"] = old_image
        for field in ("note_id", "work_id", "eagle_item_id", "manual_selection"):
            if old_work.get(field) not in (None, ""):
                item[field] = old_work[field]
        # 小红书旧作品的 note 链接带 note_id 更准确；保留旧链接。
        if old_work.get("note_id") and str(old_work.get("url") or "").strip():
            item["url"] = old_work.get("url")
        if not item.get("image"):
            item["image"] = item.get("image_file") or item.get("cover") or ""
        return item

    merged_works: list[dict] = []
    seen_keys: set[str] = set()
    seen_images: set[str] = set()
    for old_work in old_works:
        if len(merged_works) >= MAX_PREVIEWS:
            break
        item = _merge_one(old_work)
        image = str(item.get("image") or "").strip()
        key = _work_key(item)
        if image and image in seen_images:
            continue
        if key in seen_keys and not image:
            continue
        seen_keys.add(key)
        if image:
            seen_images.add(image)
        merged_works.append(item)

    if not merged_works:
        for work in fresh:
            if len(merged_works) >= MAX_PREVIEWS:
                break
            item = copy.deepcopy(work)
            if not item.get("image"):
                item["image"] = item.get("image_file") or item.get("cover") or ""
            image = str(item.get("image") or "").strip()
            key = _work_key(item)
            if key in seen_keys or (image and image in seen_images):
                continue
            seen_keys.add(key)
            if image:
                seen_images.add(image)
            merged_works.append(item)

    merged["representative_works"] = merged_works
    # 如果新数据抓取到了 raw_import（含小红书 xsec_token 等），更新缓存信息，便于下次刷新。
    if isinstance(raw.get("raw_import"), dict):
        merged["raw_import"] = raw["raw_import"]
    merged["last_updated"] = now_text()
    return merged


def refresh_artist(artist: dict, source: str) -> dict:
    """抓取单个画师并返回合并后的记录；失败抛异常。"""
    platform = str(artist.get("platform") or "").strip().lower()
    profile_url = str(artist.get("profile_url") or "").strip()
    if not profile_url:
        raise importers.ImportFailure("empty_url", "缺少主页链接，无法刷新。", status=400)
    if platform == "xiaohongshu":
        raise importers.ImportFailure("source_retired", "小红书抓取已停用，旧数据保持原样。", status=422)
    target = importers.parse_target(profile_url)
    raw, _info = importers.fetch_profile(target, MEDIA_DIR, timeout=(10, 26))
    merged = merge_artist(artist, raw)
    return merged


def recompute_meta(meta: dict, artists: list[dict]) -> dict:
    platforms: dict[str, int] = {}
    total_following = 0
    for artist in artists:
        platform = str(artist.get("platform") or "unknown")
        platforms[platform] = platforms.get(platform, 0) + 1
        stats = artist.get("stats") if isinstance(artist.get("stats"), dict) else {}
        try:
            total_following += int(stats.get("following") or 0)
        except (TypeError, ValueError):
            pass
    artists_count = sum(
        1 for a in artists
        if a.get("is_artist") is not False
        and (a.get("main_tag") or a.get("category")) == "插画师"
    )
    out = dict(meta or {})
    out.update({
        "generated_at": now_text(),
        "last_sync_at": now_text(),
        "preview_note": "通过主页链接导入并自动刷新画师资料；每位画师保留最多 6 张全年龄预览图，主标签与细分类目可手动调整。",
        "stats": {
            "total_artists": len(artists),
            "artists": artists_count,
            "influencers": len(artists) - artists_count,
            "platforms": platforms,
            "total_works": sum(len(a.get("representative_works") or []) for a in artists),
            "total_following": total_following,
        },
    })
    return out


def _id_text(value) -> str:
    return "" if value is None else str(value).strip()


def diff_refresh_fields(baseline: dict, refreshed: dict) -> dict:
    """返回 refreshed 相对 baseline 真正变化的字段（跳过受保护字段）。"""
    out: dict = {}
    if not isinstance(baseline, dict) or not isinstance(refreshed, dict):
        return out
    for key, value in refreshed.items():
        if key in _PROTECTED_REFRESH_FIELDS:
            continue
        if key not in baseline or baseline.get(key) != value:
            out[key] = value
    return out


def merge_refresh_into_latest(latest_doc: dict, baseline_by_id: dict, updated_by_id: dict):
    """把本次刷新结果按字段三路合并进「锁内重读的最新 curated 文档」。

    规则：
      * 仅处理 updated_by_id 中、且在最新 doc 仍存在的 id（同步期间被删的不复活）；
      * 仅应用 refreshed 相对启动基线 baseline 有变化的字段；受保护字段永不动；
      * 最新值 == 启动基线（用户未并发改）→ 应用新值；
        最新值 != 新值且 != 基线（用户并发改过）→ 保留最新值；
      * 最新 doc 中新增的 id 原样保留，其它顶层字段保留。
    返回 (合并后的新 doc, stats)；不修改入参对象。
    """
    if not isinstance(latest_doc, dict) or not isinstance(latest_doc.get("artists"), list):
        raise ValueError("latest curated doc must be a dict with artists list")
    out_doc = copy.deepcopy(latest_doc)
    artists = out_doc["artists"]
    latest_ids = set()
    for item in artists:
        if isinstance(item, dict):
            aid = _id_text(item.get("id"))
            if aid:
                latest_ids.add(aid)
    refreshed_ids = {_id_text(k) for k in (updated_by_id or {}) if _id_text(k)}
    baseline_ids = {_id_text(k) for k in (baseline_by_id or {}) if _id_text(k)}
    merge_ids = {aid for aid in refreshed_ids if aid in baseline_ids and aid in latest_ids}
    deleted_ids = sorted(aid for aid in refreshed_ids if aid in baseline_ids and aid not in latest_ids)

    applied_ids: list[str] = []
    applied_fields = 0
    kept_user_fields: list[str] = []
    for item in artists:
        if not isinstance(item, dict):
            continue
        aid = _id_text(item.get("id"))
        if aid not in merge_ids:
            continue
        baseline = baseline_by_id.get(aid)
        refreshed = updated_by_id.get(aid)
        if not isinstance(baseline, dict) or not isinstance(refreshed, dict):
            continue
        changes = diff_refresh_fields(baseline, refreshed)
        if not changes:
            continue
        touched = False
        for key, new_value in changes.items():
            old_value = baseline.get(key, _MISSING)
            current_value = item.get(key, _MISSING)
            if current_value == new_value:
                continue
            # 最新盘仍等于启动基线（含两边都缺失）→ 没有并发改动，应用刷新值。
            if current_value == old_value:
                item[key] = copy.deepcopy(new_value)
                applied_fields += 1
                touched = True
            else:
                # 同步期间被用户/其它写者改过 → 保留最新值，不用旧快照覆盖。
                kept_user_fields.append("%s.%s" % (aid, key))
        if touched:
            applied_ids.append(aid)
    stats = {
        "merged_ids": sorted(merge_ids),
        "deleted_ids": deleted_ids,
        "applied_ids": applied_ids,
        "applied_fields": applied_fields,
        "kept_user_fields": kept_user_fields,
    }
    return out_doc, stats


def merge_refresh_into_mirror(mirror_doc, merged_artists, refreshed_ids, deleted_ids):
    """在锁内根据合并后的 curated 更新导入镜像；返回 (mirror_doc, changed)。

    * mirror 中属于本次刷新且仍在 curated 的 id → 替换为合并后的最新 curated 记录；
    * mirror 中属于本次刷新、但同步期间已从 curated 删除的 id → 一并移除（避免 curate 复活）；
    * 其余 mirror 记录原样保留。不修改入参对象。
    """
    if not isinstance(mirror_doc, dict) or not isinstance(mirror_doc.get("artists"), list):
        return mirror_doc, False
    out = copy.deepcopy(mirror_doc)
    by_id = {}
    for artist in merged_artists or []:
        if isinstance(artist, dict):
            aid = _id_text(artist.get("id"))
            if aid and aid not in by_id:
                by_id[aid] = artist
    refreshed = {_id_text(x) for x in (refreshed_ids or []) if _id_text(x)}
    deleted = {_id_text(x) for x in (deleted_ids or []) if _id_text(x)}
    changed = False
    out_items = []
    for item in out["artists"]:
        if not isinstance(item, dict):
            out_items.append(item)
            continue
        mid = _id_text(item.get("id"))
        if mid and mid in deleted:
            changed = True
            continue
        replacement = by_id.get(mid) if mid and mid in refreshed else None
        if replacement is not None:
            new_item = copy.deepcopy(replacement)
            if item != new_item:
                changed = True
            out_items.append(new_item)
        else:
            out_items.append(item)
    if changed:
        out["artists"] = out_items
        out["updated_at"] = now_text()
    return out, changed


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="刷新已建档画师资料与最多 6 张预览（Pixiv / Twitter 公开接口），不使用 Chrome / 关注列表，不抓取小红书")
    parser.add_argument("--source", default="all", help="all 或 pixiv,twitter（兼容 x / 推特；旧参数 xiaohongshu 已停用）")
    parser.add_argument("--delay-xhs", type=float, default=0.0, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if importers is None:
        log("无法加载 app/importers.py：%s" % _IMPORT_ERROR)
        return 1
    sources = parse_sources(args.source)
    if not sources:
        log("无效的 --source：可选 all / pixiv / twitter；小红书抓取已停用。")
        return 2
    started = time.time()
    log("同步开始：来源 = %s（仅刷新已建档画师，不再抓取关注列表，不依赖 Chrome）" % ", ".join(sources))

    data = read_json(CURATED_FILE)
    if not isinstance(data, dict) or not isinstance(data.get("artists"), list):
        log("读取 data/curated/artists.json 失败或格式异常，无法刷新。")
        return 1
    artists = [a for a in data["artists"] if isinstance(a, dict)]
    # 启动快照：用于判断刷新实际改了哪些字段，并在持锁写回时与最新盘做字段级三路合并。
    baseline_by_id = {
        _id_text(a.get("id")): copy.deepcopy(a)
        for a in artists if _id_text(a.get("id"))
    }
    targets = [
        a for a in artists
        if str(a.get("platform") or "").lower() in sources
        and str(a.get("platform") or "").lower() != "xiaohongshu"
    ]
    log("已建档 %d 位，本次刷新 %d 位（%s）" % (len(artists), len(targets), ", ".join(sources)))

    refreshed = 0
    failed: list[str] = []
    skipped: list[str] = []
    updated_by_id: dict[str, dict] = {}
    last_platform = ""
    for index, artist in enumerate(targets, 1):
        name = str(artist.get("name") or "未命名")
        platform = str(artist.get("platform") or "").lower()
        if last_platform == platform:
            time.sleep(TWITTER_DELAY_SECONDS if platform == "twitter" else PIXIV_DELAY_SECONDS)
        last_platform = platform
        label = "Pixiv" if platform == "pixiv" else ("Twitter/X" if platform == "twitter" else platform or "未知")
        try:
            merged = refresh_artist(artist, sources[0])
            updated_by_id[_id_text(artist.get("id"))] = merged
            refreshed += 1
            works = len(merged.get("representative_works") or [])
            log("[%d/%d] %s · %s → 已刷新，%d 张预览" % (index, len(targets), label, name, works))
        except importers.ImportFailure as exc:
            code = getattr(exc, "code", "failed")
            message = str(getattr(exc, "message", None) or exc)
            if code == "no_works":
                # 该画师暂无公开的 6 张安全预览图：保留旧数据，不算失败，避免定时刷新每次误报。
                skipped.append(name)
            else:
                failed.append("%s（%s）" % (name, code))
            log("[%d/%d] %s · %s → 跳过：%s" % (index, len(targets), label, name, message))
        except Exception as exc:
            failed.append("%s（error）" % name)
            log("[%d/%d] %s · %s → 跳过：%s: %s" % (index, len(targets), label, name, type(exc).__name__, exc))
            log(traceback.format_exc(limit=3))

    if refreshed == 0 and targets:
        log("本次没有任何画师刷新成功（%d 位失败）；保留全部旧数据。" % len(failed))
        return 1

    # 抓取阶段完全不持锁；最后写回时取得 curated 共享写锁，在锁内重读最新盘做字段级
    # 三路合并（不覆盖 DSH/用户并发改动、删除不复活、新 id 保留），镜像在同一锁内更新。
    if acquire_curated_lock is None:
        log("无法加载 app/curated_lock.py（%s）；为保护并发写入，本次不写回，旧数据保持不变。" % _LOCK_IMPORT_ERROR)
        return 1
    try:
        lock = acquire_curated_lock(curated_file=CURATED_FILE, timeout=SYNC_CURATED_LOCK_TIMEOUT)
    except CuratedLockTimeout:
        log("等待 curated 共享写锁超时（%.0fs），本次未写回，旧数据保持不变（可稍后重试）。" % SYNC_CURATED_LOCK_TIMEOUT)
        return 1
    except CuratedLockError as exc:
        log("获取 curated 共享写锁失败（%s），本次未写回，旧数据保持不变。" % exc)
        return 1
    try:
        with lock:
            latest = read_json(CURATED_FILE)
            if not isinstance(latest, dict) or not isinstance(latest.get("artists"), list):
                log("写入前重读 data/curated/artists.json 失败或格式异常，放弃写入（旧数据保持不变）。")
                return 1
            try:
                merged_data, merge_info = merge_refresh_into_latest(latest, baseline_by_id, updated_by_id)
            except Exception as exc:
                log("合并刷新结果失败，放弃写入（旧数据保持不变）：%s" % exc)
                return 1
            merged_artists = merged_data["artists"]
            merged_data = recompute_meta(merged_data, merged_artists)
            try:
                atomic_write_json(CURATED_FILE, merged_data, backup_from=CURATED_FILE)
            except Exception as exc:
                log("写入 data/curated/artists.json 失败：%s" % exc)
                return 1

            # 同一 shared 锁内重读镜像，只更新/移除本次刷新涉及的记录，避免复活已删除项。
            mirror = read_json(MIRROR_FILE)
            if isinstance(mirror, dict) and isinstance(mirror.get("artists"), list):
                try:
                    new_mirror, changed_mirror = merge_refresh_into_mirror(
                        mirror, merged_artists, set(updated_by_id.keys()), set(merge_info["deleted_ids"])
                    )
                    if changed_mirror:
                        atomic_write_json(MIRROR_FILE, new_mirror)
                except Exception as exc:
                    log("更新导入镜像失败（不影响 curated 已写入）：%s" % exc)
    except CuratedLockError as exc:
        log("curated 共享写锁异常（%s），请检查后重试；若已写回，下一次刷新会按最新盘合并。" % exc)
        return 1
    except Exception as exc:
        log("写回阶段异常：%s" % exc)
        log(traceback.format_exc(limit=3))
        return 1

    kept_count = len(merge_info["kept_user_fields"])
    deleted_count = len(merge_info["deleted_ids"])
    log("写回合并：应用刷新字段 %d 处（%d 位），保留并发用户改动 %d 处%s%s" % (
        merge_info["applied_fields"], len(merge_info["applied_ids"]), kept_count,
        "；同步期间删除的 %d 位未复活" % deleted_count if deleted_count else "",
        ("；" + "、".join(merge_info["kept_user_fields"][:8]) + ("…" if kept_count > 8 else "")) if kept_count else "",
    ))

    elapsed = round(time.time() - started, 1)
    if failed:
        log("同步完成：%d 位已刷新，%d 位失败并保留旧数据（%s）；耗时 %ss" % (
            refreshed, len(failed), "、".join(failed[:8]) + ("…" if len(failed) > 8 else ""), elapsed))
    elif skipped:
        log("同步完成：%d 位已刷新，%d 位暂无公开预览已保留旧数据（%s）；耗时 %ss" % (
            refreshed, len(skipped), "、".join(skipped[:8]) + ("…" if len(skipped) > 8 else ""), elapsed))
    else:
        log("同步完成：%d 位画师资料已刷新；耗时 %ss" % (refreshed, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
