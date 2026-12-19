#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Eagle 只读校验：根内实际条目集合 == 爬虫完整作品期望集合。

只读：只调用 Eagle 的 folder/get、item/get（均为查询），绝不写 Eagle、state 或数据文件。
用法：
    python tools/verify_eagle.py
    python tools/verify_eagle.py --root-id MXQE7V5IIAEAC
    python tools/verify_eagle.py --json
退出码：0 = PASS；1 = FAIL 或 Eagle 查询失败。
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional, Sequence, Set

try:
    import eagle_sync as es
except ImportError:  # python -m tools.verify_eagle / 从项目根导入
    from tools import eagle_sync as es  # type: ignore

REPORT_LIST_LIMIT = 500


def verify(
    root_id: Optional[str] = None,
    *,
    curated_file: Optional[Any] = None,
    works_dir: Optional[Any] = None,
) -> Dict[str, Any]:
    """只读计算校验报告。Eagle 查询失败会抛 eagle_sync.EagleError。"""
    artists = es.load_curated_artists(curated_file)
    all_plans, _selected, summary = es.build_artist_plans(artists, limit=None, works_dir=works_dir)
    expected_ids: Set[str] = set(summary.get("expected_ids") or set())

    expected_names: Dict[str, str] = {}
    expected_artists: Dict[str, str] = {}
    for plan in all_plans:
        for entry in plan["entries"]:
            iid = entry["id"]
            expected_artists[iid] = plan["artist_id"]
            expected_names[iid] = es._shorten_title(
                es._work_title(entry["work"]), plan.get("name") or plan["artist_id"],
                es.MAX_ITEM_NAME,
            )

    prev_state = es.load_state()
    configured_root = str(root_id or prev_state.get("root_folder_id") or es.DEFAULT_ROOT_ID)
    actual_root_id, root_tree = es.locate_root_readonly(configured_root)
    root_found = bool(actual_root_id and root_tree is not None)
    actual_items: Dict[str, Dict[str, Any]] = {}
    if root_found:
        actual_items = es.enumerate_root_items(str(actual_root_id), root_tree)

    actual_ids = set(actual_items.keys())
    missing_ids = sorted(expected_ids - actual_ids)
    extra_ids = sorted(actual_ids - expected_ids)
    legacy_residual = [i for i in extra_ids if i.startswith(es.PREVIEW_ID_PREFIX)]
    legacy_actual = sorted(i for i in actual_ids if i.startswith(es.PREVIEW_ID_PREFIX))

    root_name = (
        es.clean_text((root_tree or {}).get("name")) or es.ROOT_FOLDER_NAME
        if root_found else es.ROOT_FOLDER_NAME
    )
    ok = not missing_ids and not extra_ids

    return {
        "ok": ok,
        "root_found": root_found,
        "root_folder": root_name,
        "root_folder_id": str(actual_root_id or configured_root),
        "configured_root_id": configured_root,
        "root_total": len(actual_ids),
        "expected": len(expected_ids),
        "missing": missing_ids,
        "extra": extra_ids,
        "legacy_preview_residual": legacy_residual,
        "legacy_preview_actual": legacy_actual,
        "missing_details": [
            {"id": i, "artist_id": expected_artists.get(i, ""), "name": expected_names.get(i, "")}
            for i in missing_ids
        ],
        "extra_details": [
            {
                "id": i,
                "name": str((actual_items.get(i) or {}).get("name") or ""),
                "folders": (actual_items.get(i) or {}).get("folders") or [],
                "legacy_preview": i.startswith(es.PREVIEW_ID_PREFIX),
            }
            for i in extra_ids
        ],
        "crawler_artists": len(all_plans),
        "skipped_missing": int(summary.get("skipped_missing") or 0),
    }


def format_report(report: Dict[str, Any], *, show_all: bool = False) -> str:
    lines: List[str] = []
    lines.append("=" * 64)
    lines.append("Eagle 只读校验 · 画师收集器（爬虫完整作品）")
    lines.append(f"根文件夹: {report['root_folder']} ({report['root_folder_id']})")
    if not report.get("root_found"):
        lines.append("根文件夹状态: 未找到（Eagle 中不存在该根/同名根）")
    lines.append(
        f"爬虫画师: {report['crawler_artists']} 位 | 期望条目: {report['expected']} | "
        f"根内实际条目: {report['root_total']}"
    )
    lines.append(
        f"缺失: {len(report['missing'])} | 多余/遗留: {len(report['extra'])} | "
        f"旧预览残留(shu_): {len(report['legacy_preview_residual'])} | "
        f"缺失图片跳过: {report['skipped_missing']}"
    )
    lines.append("-" * 64)

    limit = len(report["missing"]) + len(report["extra"]) if show_all else REPORT_LIST_LIMIT

    if report["missing"]:
        lines.append(f"缺失 ID（期望有、根内没有）共 {len(report['missing'])} 个：")
        by_id = {d["id"]: d for d in report.get("missing_details", [])}
        for pos, iid in enumerate(report["missing"]):
            if pos >= limit:
                lines.append(f"  … 其余 {len(report['missing']) - pos} 个缺失 ID 省略（可用 --show-all）")
                break
            detail = by_id.get(iid, {})
            lines.append(
                f"  - {iid} | 画师 {detail.get('artist_id', '')} | {detail.get('name', '')}"
            )

    if report["extra"]:
        lines.append(f"多余/遗留 ID（根内有、期望没有）共 {len(report['extra'])} 个：")
        by_id = {d["id"]: d for d in report.get("extra_details", [])}
        for pos, iid in enumerate(report["extra"]):
            if pos >= limit:
                lines.append(f"  … 其余 {len(report['extra']) - pos} 个多余 ID 省略（可用 --show-all）")
                break
            detail = by_id.get(iid, {})
            tag = " [旧预览]" if detail.get("legacy_preview") or iid.startswith(es.PREVIEW_ID_PREFIX) else ""
            lines.append(
                f"  - {iid}{tag} | {detail.get('name', '')} | folders={detail.get('folders', [])}"
            )

    if report["legacy_preview_residual"]:
        lines.append(
            f"旧预览残留（shu_ 前缀多余条目）: {len(report['legacy_preview_residual'])} 个"
            "（ID 已在上方多余/遗留列表中标注 [旧预览]）"
        )
    elif report["legacy_preview_actual"]:
        lines.append(
            f"旧预览残留: 0 个多余项（根内仍有 {len(report['legacy_preview_actual'])} 个 shu_ 条目，"
            "但它们意外属于期望集合，请人工检查）"
        )
    else:
        lines.append("旧预览残留（shu_ 前缀）: 0 个")

    lines.append("-" * 64)
    if report["ok"]:
        if report["expected"] == 0:
            if report["root_found"]:
                lines.append("PASS: 爬虫列表为空，根内 0 个条目；无缺失、无多余、无旧预览残留。")
            else:
                lines.append("PASS: 爬虫列表为空，根文件夹不存在且根内 0 个条目；无缺失、无多余、无旧预览残留。")
        else:
            lines.append(
                f"PASS: Eagle 实际条目集合与爬虫期望集合一致（根内 {report['root_total']} / 期望 {report['expected']}；"
                "无缺失、无多余、无旧预览残留）。"
            )
    else:
        lines.append(
            f"FAIL: Eagle 实际条目集合与爬虫期望不一致：缺失 {len(report['missing'])} 个，"
            f"多余/遗留 {len(report['extra'])} 个，其中旧预览残留 {len(report['legacy_preview_residual'])} 个。"
        )
        if report["missing"] and not report["root_found"]:
            lines.append("      根文件夹未找到：请确认 Eagle 已启动、素材库正确，或先运行同步创建。")
        if report["extra"] and not report["missing"]:
            lines.append("      根内存在期望集合之外的条目（常见为旧 preview）：请检查同步清理结果或手动回收。")
    lines.append("=" * 64)
    return "\n".join(lines)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="只读校验 Eagle 根文件夹内实际条目集合是否等于爬虫完整作品期望集合。",
    )
    parser.add_argument("--root-id", default=None, help="指定 Eagle 根文件夹 id（默认读取 state / MXQE7V5IIAEAC）")
    parser.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 输出校验报告（不含人类可读表格）")
    parser.add_argument("--show-all", action="store_true", help="不截断缺失/多余 ID 列表（默认最多 500 个）")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        report = verify(root_id=args.root_id)
    except es.EagleError as exc:
        print(f"[verify_eagle] 错误：{exc}", file=sys.stderr, flush=True)
        return 1
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    else:
        print(format_report(report, show_all=args.show_all), flush=True)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
