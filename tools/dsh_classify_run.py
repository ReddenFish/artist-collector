# -*- coding: utf-8 -*-
"""DSH 自动分类命令行入口（与 app/dsh_classify.py 同一套 runner/状态文件）。

典型用法（PowerShell，UTF-8；所有路径相对项目根或本文件）：

  # 状态 / 取消
  python -X utf8 tools/dsh_classify_run.py status
  python -X utf8 tools/dsh_classify_run.py cancel

  # 对真实 data 中全部未分类画师启动（默认等待到终态；--no-wait 仅立即返回启动快照，
  # 注意 CLI 进程退出会结束后台线程，可能留下 running 状态，一般应使用默认等待）
  python -X utf8 tools/dsh_classify_run.py run --wait

  # 隔离副本 pilot（不碰真实 data）：
  python -X utf8 tools/dsh_classify_run.py --data-dir data/logs/_pilot/data --media-dir data/logs/_pilot/images run --mode ids --ids a,b --limit 2 --dry-run --wait
  python -X utf8 tools/dsh_classify_run.py --data-dir data/logs/_pilot/data --media-dir data/logs/_pilot/images run --mode ids --ids a,b

  # 指定批大小 / 单批超时 / 自定义补丁
  python -X utf8 tools/dsh_classify_run.py run --mode unclassified --batch-size 15 --timeout 180 --wait

选项既可写在子命令前也可写在子命令后。run 的 stdout 只输出最终（或立即返回的）JSON 快照，
--wait 时进度行写 stderr。退出码：0 done/已启动(不等待)/无运行中的 status；1 error；
2 conflict；130 cancelled。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "app")
if APP not in sys.path:
    sys.path.insert(0, APP)

import dsh_classify as dc  # noqa: E402


def _out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


def _err(msg):
    sys.stderr.write(str(msg) + "\n")
    sys.stderr.flush()


def _add_common(p):
    p.add_argument("--data-dir", default=argparse.SUPPRESS, help="数据目录（含 curated/artists.json、classify_state.json；默认项目 data/ 或 env DSH_CLASSIFY_DATA_DIR）")
    p.add_argument("--media-dir", default=argparse.SUPPRESS, help="图片根目录（默认 <data-dir>/images）")
    p.add_argument("--state-file", default=argparse.SUPPRESS, help="状态 JSON 路径（默认 <data-dir>/classify_state.json）")
    p.add_argument("--log-dir", default=argparse.SUPPRESS, help="运行日志/事件流目录（映射到 runner 的 runs_dir；默认 <data-dir>/logs/dsh_classify_runs）")
    p.add_argument("--batch-size", type=int, default=argparse.SUPPRESS, help="每批画师数（默认 12，范围 1..20；DSH_CLASSIFY_BATCH_SIZE）")
    p.add_argument("--timeout", type=float, default=argparse.SUPPRESS, help="单批 DSH 超时秒数（默认 240；DSH_CLASSIFY_TIMEOUT）")
    p.add_argument("--patch", default=argparse.SUPPRESS, help="--patch 覆盖层路径（默认 tools/dsh_classifier_patch.yml；env DSH_CLASSIFY_PATCH）")
    p.add_argument("--max-images", type=int, default=argparse.SUPPRESS, help="每位画师最多附带图片数（默认 2）")
    p.add_argument("--max-attempts", type=int, default=argparse.SUPPRESS, help="每批最多尝试次数（默认 2：初判 + 1 次修复重试）")
    p.add_argument("--cli", default=argparse.SUPPRESS, help="DSH CLI 可执行文件路径（默认 env DSH_CLI_PATH/DSH_CLI、which、标准路径）")


def _configure(args):
    kw = {}
    for attr, key in (("data_dir", "data_dir"), ("media_dir", "media_dir"), ("state_file", "state_path"),
                      ("log_dir", "runs_dir"), ("patch", "patch_path"), ("cli", "cli_path")):
        if hasattr(args, attr):
            kw[key] = getattr(args, attr)
    if hasattr(args, "batch_size"):
        kw["batch_size"] = args.batch_size
    if hasattr(args, "timeout"):
        kw["timeout"] = args.timeout
    if hasattr(args, "max_images"):
        # dsh_classify.configure() 的键名是 images_per_artist（--max-images 是 CLI 别名）
        kw["images_per_artist"] = args.max_images
    if hasattr(args, "max_attempts"):
        kw["max_attempts"] = args.max_attempts
    dc.configure(**kw)


def _parse_ids(raw):
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)):
        parts = raw
    else:
        parts = str(raw).replace("，", ",").replace(";", ",").replace(" ", ",").split(",")
    out = []
    for p in parts:
        p = str(p).strip()
        if p and p not in out:
            out.append(p)
    return out or None


def _progress(s):
    cur = s.get("current")
    if isinstance(cur, dict):
        cur = cur.get("name") or cur.get("id") or ""
    msg = "[%s] processed=%s/%s failed=%s skipped=%s batch=%s/%s written=%s current=%s" % (
        s.get("state"), s.get("processed", 0), s.get("total", 0), s.get("failed", 0), s.get("skipped", 0),
        s.get("batch_index", 0), s.get("batch_total", 0), s.get("written", 0), cur or "-")
    extra = s.get("message") or s.get("error")
    if extra:
        msg += " | " + str(extra)
    _err(msg)


def cmd_run(args):
    mode = args.mode
    ids = _parse_ids(args.ids)
    if mode == "ids" and not ids:
        _err("--mode ids 需要 --ids id1,id2,...")
        return 2
    if mode != "ids" and ids:
        _err("--ids 只能与 --mode ids 一起使用")
        return 2
    try:
        snap = dc.start(mode=mode, ids=ids, limit=args.limit, dry_run=bool(args.dry_run))
    except dc.DshUnavailableError as exc:
        _out({"ok": False, "state": "error", "running": False, "error": str(exc), "code": "dsh_unavailable"})
        return 1
    except RuntimeError as exc:
        s = dc.status()
        s["conflict"] = True
        s["message"] = str(exc)
        _out(s)
        return 2
    if snap.get("conflict"):
        _out(snap)
        return 2
    # CLI 进程退出会终止后台线程，因此默认等待到终态；--wait 保留为兼容写法。
    wait = not bool(getattr(args, "no_wait", False))
    if not wait:
        _out(snap)
        return 0 if snap.get("state") != "error" else 1
    seen = 0
    last_sig = None
    while True:
        s = dc.status()
        if s.get("run_id") != snap.get("run_id"):
            # 不要被另一任务覆盖；继续等原 run 或直接报冲突
            s = dc.status()
        cur = s.get("current")
        sig = (s.get("state"), s.get("processed"), s.get("failed"), s.get("skipped"), s.get("written"),
               s.get("batch_index"), json.dumps(cur, ensure_ascii=False, sort_keys=True) if isinstance(cur, dict) else cur)
        if sig != last_sig:
            _progress(s)
            last_sig = sig
        st = s.get("state")
        if st in ("done", "error", "cancelled") and not s.get("running"):
            _out(s)
            if st == "done":
                return 0
            if st == "cancelled":
                return 130
            return 1
        time.sleep(args.poll)
    # 不可达


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    common = argparse.ArgumentParser(add_help=False)
    _add_common(common)
    ap = argparse.ArgumentParser(description="DSH 自动分类 runner CLI", parents=[common])
    sub = ap.add_subparsers(dest="cmd")
    p_run = sub.add_parser("run", parents=[common], help="启动分类任务（后台线程）")
    p_run.add_argument("--mode", choices=["unclassified", "all", "missing_subtags", "ids"], default="unclassified")
    p_run.add_argument("--ids", default=None, help="逗号分隔 id（仅 --mode ids）")
    p_run.add_argument("--limit", type=int, default=None, help="最多处理 N 位")
    p_run.add_argument("--dry-run", action="store_true", help="只分析不写盘（仍调 DSH 并生成预览状态）")
    p_run.add_argument("--wait", action="store_true", help="等待到终态（默认行为，保留兼容）")
    p_run.add_argument("--no-wait", action="store_true", help="只启动并立即返回启动快照（CLI 进程退出后线程会结束，慎用）")
    p_run.add_argument("--poll", type=float, default=0.7, help="--wait 轮询间隔秒")
    p_run.set_defaults(func=cmd_run)
    sub.add_parser("status", parents=[common], help="打印当前状态快照")
    sub.add_parser("cancel", parents=[common], help="请求取消当前任务")
    args = ap.parse_args(argv)
    _configure(args)
    if not getattr(args, "cmd", None):
        ap.print_help()
        return 2
    if args.cmd == "status":
        _out(dc.status())
        return 0
    if args.cmd == "cancel":
        _out(dc.cancel())
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
