"""把画师「代表作」预览图压缩到适合屏幕查看的尺寸，降低 data/images 体积。

- 只处理 data/curated/artists.json 里 representative_works[].image/thumb 实际引用的文件；
- 保持原文件名/格式/宽高比不变（JPEG 重编码为渐进式，PNG 保留透明通道并优化）；
- 默认最长边 1600px，JPEG 质量 85；小于 1600px 且体积不大的图片仅重编码/跳过；
- 逐文件写到同目录临时文件，验证可解码且体积更小后 os.replace 原子替换；
- 不修改 curated JSON（原 width/height 仅用于比例，压缩后比例保持），不触碰 Eagle 文件。

用法：
    python -X utf8 tools/compress_representative_previews.py --dry-run
    python -X utf8 tools/compress_representative_previews.py --workers 4
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CURATED = os.path.join(DATA, "curated", "artists.json")
REPORT = os.path.join(DATA, "logs", "representative_compress_report.json")

_lock = threading.Lock()
_done = 0
_total = 0
_started = 0.0


def collect_refs() -> list[str]:
    raw = json.load(open(CURATED, encoding="utf-8"))
    artists = raw.get("artists") if isinstance(raw, dict) else raw
    refs: list[str] = []
    seen: set[str] = set()
    for artist in artists or []:
        if not isinstance(artist, dict):
            continue
        for work in artist.get("representative_works") or []:
            if not isinstance(work, dict):
                continue
            for key in ("image", "thumb"):
                v = work.get(key)
                if not isinstance(v, str) or not v.strip():
                    continue
                p = v.strip()
                if not os.path.isabs(p):
                    p = os.path.join(DATA, p.replace("/", os.sep))
                p = os.path.normpath(p)
                if p not in seen and os.path.isfile(p):
                    seen.add(p)
                    refs.append(p)
    return refs


def compress_one(path: str, max_side: int, quality: int, dry_run: bool) -> dict:
    ext = os.path.splitext(path)[1].lower()
    before = os.path.getsize(path)
    rec = {"path": os.path.relpath(path, ROOT), "before": before, "ext": ext}
    if ext not in (".jpg", ".jpeg", ".png") or before < 120_000:
        rec.update(skipped=True, reason="format_or_small", after=before)
        return rec
    try:
        with Image.open(path) as im:
            ow, oh = im.size
            rec.update(width=ow, height=oh)
            if max(ow, oh) > max_side:
                scale = max_side / float(max(ow, oh))
                nw, nh = max(1, int(round(ow * scale))), max(1, int(round(oh * scale)))
            else:
                nw, nh = ow, oh
            if ext in (".jpg", ".jpeg"):
                if max(ow, oh) > max_side:
                    try:
                        im.draft("RGB", (nw, nh))
                    except Exception:
                        pass
                if im.mode != "RGB":
                    im = im.convert("RGB")
                if (nw, nh) != (ow, oh):
                    im = im.resize((nw, nh), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True,
                        subsampling="4:2:0")
            else:
                has_alpha = im.mode in ("RGBA", "LA", "PA") or ("transparency" in im.info)
                if (nw, nh) != (ow, oh):
                    im = im.resize((nw, nh), Image.LANCZOS)
                im2 = im.convert("RGBA" if has_alpha else "RGB")
                buf = io.BytesIO()
                im2.save(buf, "PNG", optimize=True, compress_level=7)
            data = buf.getvalue()
            rec.update(new_width=nw, new_height=nh, after=len(data))
            if len(data) >= before:
                rec.update(skipped=True, reason="not_smaller")
                return rec
            if dry_run:
                rec.update(skipped=True, reason="dry_run")
                return rec
            # 二次校验：能完整加载
            with Image.open(io.BytesIO(data)) as chk:
                chk.load()
                if chk.size != (nw, nh):
                    raise ValueError("encoded size mismatch")
            tmp = path + ".compress.tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            last_err = None
            for attempt in range(4):
                try:
                    os.replace(tmp, path)
                    last_err = None
                    break
                except Exception as err:  # 文件被查看器短暂占用时重试
                    last_err = err
                    time.sleep(0.25 * (attempt + 1))
            if last_err is not None:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
                rec.update(skipped=True, reason="replace_busy:" + type(last_err).__name__, after=before)
                return rec
            rec.update(ok=True)
            return rec
    except Exception as err:
        rec.update(skipped=True, reason="error:" + type(err).__name__, error=str(err)[:200], after=before)
        return rec


def worker(path: str, max_side: int, quality: int, dry_run: bool) -> dict:
    global _done
    rec = compress_one(path, max_side, quality, dry_run)
    with _lock:
        _done += 1
        if _done == 1 or _done % 50 == 0 or _done == _total:
            el = time.time() - _started
            print(f"[{_done}/{_total}] {el:.0f}s {rec['path']} {rec.get('before',0)/1e6:.1f}MB -> {rec.get('after', rec.get('before',0))/1e6:.2f}MB {rec.get('reason','ok')}", flush=True)
    return rec


def main() -> int:
    global _total, _started
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-side", type=int, default=1600)
    ap.add_argument("--jpeg-quality", type=int, default=85)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    refs = collect_refs()
    if args.limit:
        refs = refs[:args.limit]
    _total = len(refs)
    _started = time.time()
    print(f"refs={_total} max_side={args.max_side} quality={args.jpeg_quality} workers={args.workers} dry_run={args.dry_run}", flush=True)
    recs: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(worker, p, args.max_side, args.jpeg_quality, args.dry_run) for p in sorted(refs)]
        for fut in as_completed(futs):
            try:
                recs.append(fut.result())
            except Exception as err:
                recs.append({"path": "?", "skipped": True, "reason": "future:" + str(err)[:100]})
    recs.sort(key=lambda r: r.get("path", ""))
    ok = [r for r in recs if r.get("ok")]
    skipped = [r for r in recs if r.get("skipped")]
    before = sum(r.get("before", 0) for r in recs)
    after = sum(r.get("after", r.get("before", 0)) for r in recs)
    summary = {
        "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "max_side": args.max_side, "jpeg_quality": args.jpeg_quality, "dry_run": args.dry_run,
        "files": len(recs), "compressed": len(ok), "skipped": len(skipped),
        "before_bytes": before, "after_bytes": after,
        "saved_bytes": before - after, "saved_percent": round(100.0 * (before - after) / before, 2) if before else 0,
        "skip_reasons": {}, "items": recs,
    }
    sr: dict[str, int] = {}
    for r in skipped:
        key = str(r.get("reason", ""))
        sr[key] = sr.get(key, 0) + 1
    summary["skip_reasons"] = sr
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: summary[k] for k in ("files", "compressed", "skipped", "before_bytes", "after_bytes", "saved_bytes", "saved_percent", "skip_reasons")}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
