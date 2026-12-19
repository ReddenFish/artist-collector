#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 data/curated 的图片/字段完整性与 data/raw 的结构（只读）。

说明：data/images 只保留当前馆藏引用的图片（185 件代表作 + 32 个头像）；
data/raw 是历史采集快照，其中备选/排除作品的本地文件已清理，因此这里
只检查 raw 的条目数量与关键字段，不再要求 raw 里的历史图片文件仍然存在。

关注列表（following）导入的档案在用户手动刷新预览之前允许没有头像 / 没有代表作 /
没有 Eagle 文件夹：这些情况只输出 WARNINGS（返回码仍为 0）。初始 27 位档案与
已刷新出预览的 following 档案仍按原规则严格校验；一旦有 representative_works，
其 6 张上限与图片存在性（≥1000 字节）一律严格执行。

隔离数据目录：`python tools/check_data.py --data-dir <dir>` 或环境变量
`ARTIST_DATA_DIR=<dir>`；缺省仍校验 <repo>/data，真实数据行为不变。
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA_DIR = ROOT / "data"


def configure_data_dir(path=None):
    global DATA_DIR
    if path is None:
        env = (os.environ.get("ARTIST_DATA_DIR") or "").strip()
        base = Path(env).expanduser() if env else ROOT / "data"
    else:
        base = Path(path).expanduser()
    DATA_DIR = base.resolve()
    return DATA_DIR


configure_data_dir()

# 可选读取 app/folders.py 的常量和严格校验（只读、纯本地；缺失时退化为仅做类型检查）。
try:
    sys.path.insert(0, str(ROOT / "app"))
    import folders as folders_api  # type: ignore
except Exception:  # pragma: no cover
    folders_api = None


def load(p):
    return json.loads((DATA_DIR / p).read_text(encoding="utf-8-sig"))


def _is_following(a):
    raw = a.get("raw_import") if isinstance(a.get("raw_import"), dict) else {}
    return raw.get("imported_via") == "following" or a.get("source") == "following"


def main(argv=None):
    parser = argparse.ArgumentParser(description="校验 curated / raw 数据完整性（只读）")
    parser.add_argument("--data-dir", default=None, help="隔离数据目录（默认 ARTIST_DATA_DIR 或 <repo>/data）")
    args = parser.parse_args(argv)
    configure_data_dir(args.data_dir)
    problems = []
    warnings = []
    doc = load("curated/artists.json")
    artists = doc.get("artists") or []
    ids, names = set(), {}
    referenced = set()
    total_works = 0
    pending_following = 0
    # 文件夹目录：folders.json 可不存在（首次使用前），存在时严格校验并作为显式 folder_id 的合法集合；
    # 不存在时只允许空 folder_id 或内存默认根 id（不要求 write-on-first-read）。
    folder_file = DATA_DIR / "folders.json"
    folder_count = 0
    folder_note = ""
    valid_folder_ids = set(getattr(folders_api, "DEFAULT_ROOT_IDS", []) or [])
    if folder_file.is_file():
        if folders_api is None:
            warnings.append("folders.json exists but app/folders.py unavailable; skipped deep validation")
        else:
            try:
                loaded_folders, _seeded = folders_api.FolderStore(DATA_DIR).read()
                valid_folder_ids = {f["id"] for f in loaded_folders}
                folder_count = len(loaded_folders)
                for f in loaded_folders:
                    depth = folders_api.folder_depth(f["id"], loaded_folders)
                    if depth > folders_api.MAX_DEPTH:
                        problems.append(f"folder too deep ({depth}): {f.get('name')} {f.get('id')}")
            except Exception as exc:
                problems.append(f"folders.json invalid: {exc}")
    else:
        folder_note = "folders.json 不存在（首次使用前允许；使用内存默认根）"
    for a in artists:
        aid = a.get("id") or ""
        name = a.get("name") or ""
        following = _is_following(a)
        if not aid or aid in ids:
            problems.append(f"artist id empty/duplicate: {name} {aid}")
        if not name:
            problems.append(f"artist name empty: {aid or '(no id)'}")
        elif name in names and names[name] != aid:
            # 不同平台/不同账号可能恰好同名；只提示，不视为数据损坏。
            warnings.append(
                f"artist display name shared by different ids: {name} ({names[name]}, {aid})"
            )
        ids.add(aid)
        if name:
            names.setdefault(name, aid)
        av = a.get("avatar") or ""
        af = DATA_DIR / av
        if not av or not af.is_file() or af.stat().st_size < 1000:
            if following:
                warnings.append(f"following avatar pending/missing: {name} {av or '(none)'}")
            else:
                problems.append(f"avatar missing: {name} {av}")
        referenced.add(av)
        works = a.get("representative_works") or []
        total_works += len(works)
        if not works:
            if following:
                pending_following += 1
                warnings.append(f"following preview pending (no works yet): {name}")
            else:
                problems.append(f"no works: {name}")
        if len(works) > 6:
            problems.append(f"too many previews ({len(works)}): {name}")
        for w in works:
            ig = (w.get("image") or "").split("?")[0]
            p = DATA_DIR / ig
            if not ig or not p.is_file() or p.stat().st_size < 1000:
                problems.append(f"work image missing: {name} {w.get('work_id')} {ig}")
            referenced.add(ig)
        if not a.get("eagle_folder_id"):
            if following:
                warnings.append(f"following eagle_folder_id pending: {name}")
            else:
                problems.append(f"no eagle_folder_id: {name}")
        if not a.get("main_tag"):
            problems.append(f"no main_tag: {name}")
        # 可选的新字段：类型校验；folder_id 必须指向合法文件夹（空字符串 = 未分类，允许）。
        for key in ("is_favorite", "is_pinned"):
            if key in a and not isinstance(a[key], bool):
                problems.append(f"invalid {key} (must be bool): {name} {a.get(key)!r}")
        if "folder_id" in a:
            fid = a.get("folder_id")
            if not isinstance(fid, str):
                problems.append(f"invalid folder_id (must be str): {name} {fid!r}")
            elif fid != fid.strip():
                problems.append(f"folder_id has surrounding whitespace: {name} {fid!r}")
            elif fid and folder_file.is_file() and fid not in valid_folder_ids:
                problems.append(f"folder_id not found in folders.json: {name} {fid}")
            elif fid and not folder_file.is_file() and folders_api is not None and fid not in valid_folder_ids:
                problems.append(f"folder_id not a default root: {name} {fid}")
    # raw 结构检查（不要求历史图片文件仍在）；隔离 fixture 若未带 raw 目录则跳过并提示。
    raw_note = ""
    raw_dir = DATA_DIR / "raw"
    if raw_dir.is_dir():
        xhs = load("raw/xhs_profiles.json")
        if xhs.get("count") != len(xhs.get("users") or []):
            problems.append("xhs raw count mismatch")
        for u in xhs.get("users") or []:
            if not u.get("nickname") or not u.get("selected_notes"):
                problems.append(f"xhs raw user incomplete: {u.get('nickname')}")
        pf = load("raw/pixiv_profiles.json")
        pe = load("raw/pixiv_extra_profiles.json")
        for tag, raw in (("pixiv", pf), ("pixiv_extra", pe)):
            if raw.get("count") != len(raw.get("users") or []):
                problems.append(f"{tag} raw count mismatch")
            for u in raw.get("users") or []:
                if not u.get("nickname"):
                    problems.append(f"{tag} raw user incomplete: {u.get('pixiv_id')}")
        raw_line = (f"xhs raw: {len(xhs.get('users') or [])} users, updated {xhs.get('collected_at')}; "
                    f"pixiv raw: {len(pf.get('users') or [])}, extra: {len(pe.get('users') or [])}")
    else:
        raw_note = f"raw 目录不存在，跳过 raw 结构检查（隔离数据目录 {raw_dir}）"
        raw_line = "raw: skipped (directory missing)"
    # 图片目录中未被引用的文件（提示，不作为错误）
    files = []
    images_dir = DATA_DIR / "images"
    if images_dir.is_dir():
        for p in images_dir.rglob("*"):
            if p.is_file():
                try:
                    rel = p.relative_to(DATA_DIR).as_posix()
                except ValueError:
                    continue
                files.append(rel)
    unused = sorted(set(files) - referenced)
    st = doc.get("stats", {})
    print(f"curated: {len(artists)} artists, {total_works} works; stats={st}")
    print(f"images: {len(files)} files referenced={len(set(files) & referenced)} unreferenced={len(unused)}")
    print(raw_line)
    print(f"folders: {folder_count} in folders.json" + ("; " + folder_note if folder_note else ""))
    if raw_note:
        print("note:", raw_note)
    if pending_following:
        print(f"note: {pending_following} following 档案待刷新预览（仅警告，不视为失败）")
    if unused:
        print("note: unreferenced image files (kept, not an error):", unused[:10])
    if warnings:
        print(f"WARNINGS ({len(warnings)}):")
        for w in warnings:
            print(" -", w)
    if problems:
        print(f"PROBLEMS ({len(problems)}):")
        for p in problems:
            print(" -", p)
        return 1
    print("ALL OK: curated 图片/字段完整，raw 结构完整")
    return 0


if __name__ == "__main__":
    sys.exit(main())
