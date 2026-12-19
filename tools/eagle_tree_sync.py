#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · 收藏集文件夹结构 → Eagle 文件夹（只动文件夹，不动图片）。

默认 **dry-run 只读**：GET /api/folder/list 计算计划并打印；不写 Eagle，也不写
data/eagle_tree_state.json。

真实写入必须同时满足：
  1) 命令行显式传 --apply
  2) 当前环境变量 EAGLE_TREE_SYNC_ENABLED=1
代码层还会再次检查 apply=True + allow_write=True + 环境变量。

本工具只创建/重命名/移动 Eagle 文件夹；绝不调用 item/add、item/update，
不重新上传或改动任何图片 item，也不触碰「画师收集器」根及画师/爬虫文件夹。

用法示例：
  python -X utf8 tools/eagle_tree_sync.py                 # 只读预览计划
  python -X utf8 tools/eagle_tree_sync.py --json          # 机读计划
  EAGLE_TREE_SYNC_ENABLED=1 python -X utf8 tools/eagle_tree_sync.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.eagle_links import (  # noqa: E402
    DEFAULT_TIMEOUT,
    TREE_MAX_DEPTH,
    TREE_ROOT_DEFAULT,
    TREE_STATE_FILE_NAME,
    TREE_SYNC_ENABLED_ENV,
    EagleLinkError,
    sync_collection_tree,
)


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("需要数字（秒）") from exc
    if not (1.0 <= number <= 120.0):
        raise argparse.ArgumentTypeError("超时范围 1–120 秒")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "把本地 data/folders.json 的收藏集文件夹树镜像到 Eagle 的独立顶层根下。"
            "默认只读 dry-run；只创建/重命名/移动文件夹，不碰任何图片 item。"
        )
    )
    parser.add_argument("--apply", action="store_true", help=(
        "显式执行写入；还需环境变量 EAGLE_TREE_SYNC_ENABLED=1，否则直接拒绝"
    ))
    parser.add_argument("--root-name", default=None, help=(
        f"Eagle 顶层镜像根名称（默认环境 EAGLE_COLLECTION_ROOT_NAME 或「{TREE_ROOT_DEFAULT}」）"
    ))
    parser.add_argument("--data-dir", default=None, help="数据目录（默认项目 data/）")
    parser.add_argument("--folders-file", default=None, help="本地收藏集 folders.json 路径")
    parser.add_argument("--state-file", default=None, help=(
        f"映射状态文件路径（默认 <data-dir>/{TREE_STATE_FILE_NAME}）"
    ))
    parser.add_argument("--api-base", default=None, help="Eagle V2 API 基地址覆盖（默认环境/127.0.0.1:41595）")
    parser.add_argument("--timeout", type=_positive_float, default=DEFAULT_TIMEOUT, help="HTTP 超时秒数（1–120）")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON（含计划/状态，便于测试与集成）")
    return parser


def _print_human(result: dict) -> None:
    print("=" * 72)
    print("收藏集文件夹结构同步" + ("（应用）" if result.get("applied") else "（只读 dry-run）"))
    print("=" * 72)
    root = result.get("root") or {}
    action = root.get("action")
    labels = {"none": "无需操作", "reuse": "复用现有根", "rename": "重命名", "adopt": "复用已有同名顶层根", "create": "创建"}
    root_line = f"镜像根：「{result.get('root_name')}」 -> {labels.get(action, action)}"
    if root.get("eagle_folder_id"):
        root_line += f"  id={root['eagle_folder_id']}"
    if root.get("changes"):
        root_line += f"  变化={root['changes']}"
    print(root_line)
    print("-" * 72)
    for folder in result.get("folders") or []:
        act = folder.get("action")
        if act == "noop":
            continue
        detail = ""
        if folder.get("changes"):
            detail = " " + json.dumps(folder["changes"], ensure_ascii=False)
        if act in ("rename", "move", "rename+move"):
            detail = f" id={folder.get('eagle_folder_id')}" + detail
            if folder.get("current_name") and "name" in (folder.get("changes") or {}):
                detail += f"（原名「{folder.get('current_name')}」）"
        print(f"  [{act}] {folder.get('path') or folder.get('name')}{detail}")
    summary = result.get("summary") or {}
    print("-" * 72)
    print(
        "汇总：本地 {local} 夹 | 创建 {create}（其中根 {root_create}）| 改名 {rename} | 移动 {move} | "
        "改名并移动 {rename_move} | 按名复用 {adopt} | 无需改动 {noop} | 冲突 {conflict} | 孤儿保留 {orphans}".format(
            local=summary.get("local_folders", 0), create=summary.get("create", 0),
            root_create=summary.get("root_create", 0), rename=summary.get("rename", 0),
            move=summary.get("move", 0), rename_move=summary.get("rename_move", 0),
            adopt=summary.get("adopt", 0), noop=summary.get("noop", 0),
            conflict=summary.get("conflict", 0), orphans=summary.get("orphans", 0),
        )
    )
    for warning in result.get("warnings") or []:
        print(f"  ! {warning}")
    for conflict in result.get("conflicts") or []:
        print(f"  ! 冲突[{conflict.get('code')}]：{conflict.get('message')}")
    print(f"说明：{result.get('message')}")
    print(f"未触碰：图片 item（无 item/add、item/update）、「画师收集器」根、画师/外部绑定文件夹。")
    if result.get("applied"):
        print(f"状态文件：{result.get('state_path')}")
        print(f"结果：{'成功' if result.get('ok') else '有校验问题（见上）'}")
    else:
        print(f"dry-run 未写 Eagle、未写映射状态：{result.get('state_path')}")
        if not result.get("ok"):
            print("结果：存在需要先处理的映射冲突，未做任何写入。")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    apply_flag = bool(args.apply)
    try:
        result = sync_collection_tree(
            data_dir=args.data_dir,
            folders_file=args.folders_file,
            tree_state_file=args.state_file,
            timeout=args.timeout,
            api_base=args.api_base,
            root_name=args.root_name,
            apply=apply_flag,
            allow_write=apply_flag,
        )
    except EagleLinkError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI 最外层可读错误
        print(f"错误：收藏集文件夹同步失败：{exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        _print_human(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
