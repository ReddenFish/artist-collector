# -*- coding: utf-8 -*-
"""真实 DSH 隔离 pilot（3 位未分类画师）——只写 data/logs/_dsh_pilot_* 副本。

用法：
  python -X utf8 tools/dsh_classify_pilot.py
  python -X utf8 tools/dsh_classify_pilot.py --ids pixiv_50673664,pixiv_124858126,pixiv_54587375
  python -X utf8 tools/dsh_classify_pilot.py --dry-run

安全边界：
  * 真实 data 只读：复制 curated/artists.json 与选中画师的代表图到 pilot 副本；
  * runner 的 --data-dir/--media-dir/--log-dir 全部指向副本；不调用 Eagle；
  * 不读取、不打印、不落盘任何 API key；凭据只由 DSH 进程从 ~/.dsh/.credentials.yaml 自行加载；
  * runner 调用真实 DSH CLI（headless profile + tools/dsh_classifier_patch.yml，只读权限）。
运行证据：<pilot>/summary.json、<pilot>/final_state.json、<pilot>/runner_stderr.txt、
<pilot>/logs/<run_id>/{meta.json,prompt_batch_*.txt,events_batch_*.jsonl,result.json,thumbs/}。
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RUNNER = ROOT / "tools" / "dsh_classify_run.py"
DEFAULT_IDS = ["pixiv_50673664", "pixiv_124858126", "pixiv_54587375"]


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha_file(path):
    h = hashlib.sha256()
    with open(str(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _tree_meta(root):
    """目录树元数据指纹（相对路径、大小、mtime_ns），不读文件内容。"""
    root = Path(root)
    h = hashlib.sha256()
    count = 0
    total = 0
    if not root.is_dir():
        return {"exists": False, "files": 0, "bytes": 0, "meta_sha256": None}
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            try:
                st = p.stat()
            except OSError:
                continue
            rel = p.relative_to(root).as_posix()
            h.update(("%s|%d|%d\n" % (rel, st.st_size, st.st_mtime_ns)).encode("utf-8"))
            count += 1
            total += st.st_size
    return {"exists": True, "files": count, "bytes": total, "meta_sha256": h.hexdigest()}


def _real_snapshot():
    curated = DATA / "curated" / "artists.json"
    state = DATA / "classify_state.json"
    return {
        "curated_sha256": _sha_file(curated),
        "curated_mtime_ns": curated.stat().st_mtime_ns,
        "state_sha256": _sha_file(state) if state.is_file() else None,
        "real_backups": sorted(p.name for p in (DATA / "curated").glob("artists.json.bak-dsh-*")),
        "images_meta": _tree_meta(DATA / "images"),
    }


def _field_view(a):
    return {
        "main_tag": a.get("main_tag"),
        "category": a.get("category"),
        "categories": a.get("categories"),
        "sub_tags": a.get("sub_tags"),
        "classified_by": a.get("classified_by"),
        "classified_at": a.get("classified_at"),
        "classification": a.get("classification"),
    }


def _find_image(work):
    for key in ("image", "thumb", "thumbnail", "preview", "cover", "local_path"):
        raw = work.get(key)
        if isinstance(raw, str) and raw.strip():
            raw = raw.strip()
            break
    else:
        return None, None
    if raw.startswith(("http://", "https://", "data:", "blob:")):
        return None, None
    rel = raw.replace("\\", "/").split("?", 1)[0].split("#", 1)[0]
    rel = rel.lstrip("/")
    if rel.startswith("images/"):
        cand = DATA / rel
    else:
        cand = DATA / "images" / rel.lstrip("./")
    if not cand.is_file():
        cand = DATA / rel
        if not cand.is_file():
            return raw, None
    return raw, cand


def _run_pilot(args):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = args.name or ("_dsh_pilot_" + stamp)
    pilot = DATA / "logs" / name
    if pilot.exists():
        raise SystemExit("pilot 目录已存在，拒绝覆盖：%s" % pilot)
    ids = [x.strip() for x in args.ids.split(",") if x.strip()]
    if not ids:
        raise SystemExit("--ids 不能为空")
    if not RUNNER.is_file():
        raise SystemExit("未找到 runner：%s" % RUNNER)

    real_doc_bytes = (DATA / "curated" / "artists.json").read_bytes()
    doc = json.loads(real_doc_bytes.decode("utf-8"))
    by_id = {str(a.get("id")): a for a in doc.get("artists") or [] if isinstance(a, dict)}
    missing = [x for x in ids if x not in by_id]
    if missing:
        raise SystemExit("ids 不存在：%r" % missing)

    pdata = pilot / "data"
    pcur = pdata / "curated"
    pcur.mkdir(parents=True, exist_ok=True)
    (pilot / "logs").mkdir(parents=True, exist_ok=True)
    (pdata / "images").mkdir(parents=True, exist_ok=True)
    # 副本 curated 与真实字节一致（之后 runner 只改副本）
    (pcur / "artists.json").write_bytes(real_doc_bytes)
    before_sha = _sha_file(pcur / "artists.json")

    copied_images = []
    image_missing = []
    for aid in ids:
        for w in by_id[aid].get("representative_works") or []:
            if not isinstance(w, dict):
                continue
            raw, src = _find_image(w)
            if src is None:
                image_missing.append({"id": aid, "image": raw})
                continue
            rel = raw.replace("\\", "/").lstrip("/")
            if not rel.startswith("images/"):
                rel = "images/" + rel.lstrip("./")
            dst = pdata / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                shutil.copyfile(str(src), str(dst))
            copied_images.append(dst.relative_to(pdata).as_posix())

    before_doc = json.loads((pcur / "artists.json").read_text(encoding="utf-8"))
    before_view = {a["id"]: _field_view(a) for a in before_doc["artists"] if a.get("id") in ids}
    real_before = _real_snapshot()

    runner_cmd = [
        sys.executable, "-X", "utf8", str(RUNNER),
        "--data-dir", str(pdata),
        "--media-dir", str(pdata / "images"),
        "--log-dir", str(pilot / "logs"),
        "--batch-size", str(args.batch_size),
        "--timeout", str(args.timeout),
        "--max-attempts", str(args.max_attempts),
        "--max-images", str(args.max_images),
        "run", "--mode", "ids", "--ids", ",".join(ids),
    ]
    if args.dry_run:
        runner_cmd.append("--dry-run")

    t0 = time.monotonic()
    proc = subprocess.run(
        runner_cmd, cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=args.timeout * args.max_attempts + 180,
    )
    elapsed = round(time.monotonic() - t0, 2)
    (pilot / "runner_stdout.txt").write_text(proc.stdout or "", encoding="utf-8")
    (pilot / "runner_stderr.txt").write_text(proc.stderr or "", encoding="utf-8")
    try:
        final = json.loads((proc.stdout or "").strip())
    except Exception:
        state_path = pdata / "classify_state.json"
        if state_path.is_file():
            try:
                final = json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                final = {}
        else:
            final = {}
    if final:
        (pilot / "final_state.json").write_text(
            json.dumps(final, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    after_doc = json.loads((pcur / "artists.json").read_text(encoding="utf-8"))
    after_view = {a["id"]: _field_view(a) for a in after_doc["artists"] if a.get("id") in ids}
    after_sha = _sha_file(pcur / "artists.json")
    backups = []
    for bp in sorted(pcur.glob("artists.json.bak-dsh-*"), key=lambda p: p.stat().st_mtime_ns):
        backups.append({
            "name": bp.name,
            "sha256": _sha_file(bp),
            "matches_pilot_start": _sha_file(bp) == before_sha,
        })
    real_after = _real_snapshot()
    integrity_diffs = []
    for k in ("curated_sha256", "curated_mtime_ns", "state_sha256", "real_backups", "images_meta"):
        if real_before.get(k) != real_after.get(k):
            integrity_diffs.append(k)

    run_id = final.get("run_id") or ""
    run_dir = (pilot / "logs" / run_id) if run_id else None
    meta = {}
    events_summary = {"files": [], "by_type": {}, "tool_calls": [], "read_image_calls": 0,
                      "read_image_results": {}, "session_id": "", "final_text_chars": 0}
    prompt_files = []
    if run_dir and run_dir.is_dir():
        mp = run_dir / "meta.json"
        if mp.is_file():
            meta = json.loads(mp.read_text(encoding="utf-8"))
        for pf in sorted(run_dir.glob("prompt_batch_*.txt")):
            prompt_files.append({"name": pf.name, "chars": len(pf.read_text(encoding="utf-8", errors="replace"))})
        for ef in sorted(run_dir.glob("events_batch_*.jsonl")):
            events_summary["files"].append(ef.name)
            for line in ef.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if not isinstance(ev, dict):
                    continue
                typ = str(ev.get("type") or "")
                events_summary["by_type"][typ] = events_summary["by_type"].get(typ, 0) + 1
                if typ == "tool_call":
                    tool = str(ev.get("tool") or ev.get("name") or "").split("__")[-1].split(".")[-1]
                    events_summary["tool_calls"].append(tool)
                    if tool == "read_image":
                        events_summary["read_image_calls"] += 1
                elif typ == "tool_result":
                    st = str(ev.get("status") or "completed")
                    events_summary["read_image_results"][st] = events_summary["read_image_results"].get(st, 0) + 1
                elif typ == "final":
                    events_summary["session_id"] = str(ev.get("sessionId") or ev.get("session_id") or "")
                    txt = ev.get("text")
                    events_summary["final_text_chars"] = len(txt) if isinstance(txt, str) else 0

    writes = []
    for aid in ids:
        b = before_view.get(aid) or {}
        a = after_view.get(aid) or {}
        changed = [k for k in b if b.get(k) != a.get(k)]
        writes.append({"id": aid, "name": by_id[aid].get("name"), "before": b, "after": a, "changed_fields": changed})

    summary = {
        "pilot_dir": str(pilot),
        "created_at": _now(),
        "ids": ids,
        "dry_run": bool(args.dry_run),
        "runner_command": runner_cmd,
        "runner_returncode": proc.returncode,
        "runner_elapsed_seconds": elapsed,
        "state_summary": {k: final.get(k) for k in (
            "state", "running", "mode", "run_id", "total", "processed", "failed", "skipped",
            "written", "unclassified_kept", "conflicts", "conflicts_detail", "skipped_ids",
            "backup_files", "images_checked", "read_failures", "attempts", "elapsed_seconds",
            "usage", "warnings", "model", "started_at", "finished_at", "message", "error")},
        "results": final.get("results") or [],
        "writes": writes,
        "pilot_backups": backups,
        "pilot_curated": {"before_sha256": before_sha, "after_sha256": after_sha,
                          "changed": before_sha != after_sha},
        "dsh": {
            "via": meta.get("via"), "provider": meta.get("provider"), "model": meta.get("model"),
            "cli_path": meta.get("cli_path"), "patch_path": meta.get("patch_path"),
            "profile": "headless", "permission_mode": "read-only", "json": True,
            "prompt_version": meta.get("prompt_version"), "batch_size": meta.get("batch_size"),
            "batch_total": meta.get("batch_total"), "timeout": meta.get("timeout"),
            "max_attempts": meta.get("max_attempts"), "images_per_artist": meta.get("images_per_artist"),
            "delivery": "prompt via stdin; DSH CLI stdout JSONL events, --json final event",
        },
        "evidence": {
            "run_dir": str(run_dir) if run_dir else None,
            "run_files": sorted(p.name for p in run_dir.iterdir()) if run_dir and run_dir.is_dir() else [],
            "prompt_files": prompt_files,
            "events": events_summary,
            "prompt_images": copied_images,
            "image_missing": image_missing,
        },
        "integrity": {"real_before": real_before, "real_after": real_after,
                      "diffs": integrity_diffs, "real_data_unchanged": not integrity_diffs},
        "notes": [
            "读取凭据：仅 DSH 子进程自行从 $DSH_HOME/.credentials.yaml 读取 COMMANDCODE_API_KEY；runner/pilot 不读取、不打印、不落盘 key。",
            "runner stdout 仅最终状态 JSON；DSH 原始事件/错误尾部分别保存在副本 logs/<run_id>/events_*.jsonl 与 stderr_*.txt。",
            "真实 data 完整性以 curated sha256/mtime、classify_state sha256、真实 .bak-dsh-* 列表、data/images 元数据指纹对比为准。",
        ],
    }
    (pilot / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ss = summary["state_summary"]
    print("PILOT_DIR", pilot)
    print("STATE", ss.get("state"), "run_id", ss.get("run_id"), "returncode", proc.returncode,
          "elapsed", elapsed, "runner_elapsed", ss.get("elapsed_seconds"))
    print("COUNTS", {k: ss.get(k) for k in ("total", "processed", "failed", "skipped", "written",
                                             "unclassified_kept", "images_checked", "read_failures", "attempts")})
    for r in summary["results"]:
        print(" -", r.get("id"), r.get("name"), "=>", r.get("main_tag"), r.get("sub_tags"),
              "ok=", r.get("ok"), "imgs=", r.get("image_count"), "attempt=", r.get("attempt"))
    ev = events_summary
    print("EVIDENCE run_dir=", summary["evidence"]["run_dir"], "files=", summary["evidence"]["run_files"])
    print("EVENTS tool_calls=", ev["tool_calls"], "read_image_calls=", ev["read_image_calls"],
          "results=", ev["read_image_results"], "session=", ev["session_id"])
    print("DSH", {k: summary["dsh"].get(k) for k in ("via", "provider", "model", "cli_path", "prompt_version")})
    print("BACKUPS", [(b["name"], b["matches_pilot_start"]) for b in backups])
    print("PILOT_CURATED", summary["pilot_curated"])
    print("REAL_DATA_UNCHANGED", summary["integrity"]["real_data_unchanged"],
          "diffs=", integrity_diffs, "curated_sha=", real_after.get("curated_sha256"))
    if ss.get("error"):
        print("ERROR", ss.get("error"))
    if ss.get("state") != "done":
        return 2
    return 0 if proc.returncode == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="真实 DSH 隔离 pilot（只写 data/logs/_dsh_pilot_* 副本）")
    ap.add_argument("--ids", default=",".join(DEFAULT_IDS), help="逗号分隔的画师 id（默认 3 位未分类）")
    ap.add_argument("--name", default=None, help="pilot 子目录名（默认 _dsh_pilot_<ts>）")
    ap.add_argument("--batch-size", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=300.0, help="单次 DSH 调用超时秒数")
    ap.add_argument("--max-attempts", type=int, default=2)
    ap.add_argument("--max-images", type=int, default=2, help="每位画师最多缩略图数（1-4）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not (1 <= args.batch_size <= 20):
        raise SystemExit("--batch-size 须在 1..20")
    if not (1 <= args.max_images <= 4):
        raise SystemExit("--max-images 须在 1..4")
    if not (1 <= args.max_attempts <= 4):
        raise SystemExit("--max-attempts 须在 1..4")
    raise SystemExit(_run_pilot(args))


if __name__ == "__main__":
    sys.exit(main())
