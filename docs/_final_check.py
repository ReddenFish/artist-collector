# -*- coding: utf-8 -*-
import hashlib, re, os, time
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
names = ["README.md", "docs/architecture.md", "docs/qt-verification.md", "docs/manual-test.md", "docs/round31-notes.md", "data/logs/qa_round31.md"]
for n in names:
    p = ROOT / n
    b = p.read_bytes()
    t = b.decode("utf-8")
    st = p.stat()
    print(f"{n}\tlines={len(t.splitlines())}\tbytes={len(b)}\tsha256={hashlib.sha256(b).hexdigest()}\tmtime={time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))}")
    if n.startswith(("README", "docs/")):
        ph = re.findall(r"@@[A-Za-z0-9_]+@@", t)
        print("  placeholders:", len(ph), sorted(set(ph)))

link_re = re.compile(r"(!?)\[[^\]]*\]\(([^()\s]+)(?:\s+\"[^\"]*\")?\)")
grand = {"total": 0, "checked": 0, "bad": 0, "images": 0}
for n in names[:5]:
    p = ROOT / n
    t = p.read_text(encoding="utf-8")
    links = link_re.findall(t)
    checked = bad = skipped = images = 0
    badlist = []
    for bang, target in links:
        if bang:
            images += 1
        if target.startswith(("http://", "https://", "mailto:", "#")):
            skipped += 1
            continue
        pathpart = target.split("#", 1)[0]
        if not pathpart:
            skipped += 1
            continue
        checked += 1
        resolved = (p.parent / unquote(pathpart)).resolve()
        if not resolved.exists():
            bad += 1
            badlist.append(target)
    grand["total"] += len(links); grand["checked"] += checked; grand["bad"] += bad; grand["images"] += images
    print(f"LINKS {n}: total={len(links)} (images={images}) checked_local={checked} broken={bad} skipped={skipped}")
    for x in badlist:
        print("  BROKEN", x)
print(f"LINKS GRAND: total={grand['total']} (images={grand['images']}) checked_local={grand['checked']} broken={grand['bad']}")

for name, pat in {
    "README.md": r"最终 PID 待|待 Lead 确认|待 Lead 重启|以 Lead 确认为准|最终 Qt 桌面.*待",
    "docs/architecture.md": r"最终 PID 待|待 Lead 确认|待 Lead 重启|以 Lead 确认为准|最终 Qt 桌面.*待",
    "docs/qt-verification.md": r"最终 PID 待|待 Lead 确认|待 Lead 重启|以 Lead 确认为准|最终 Qt 桌面.*待",
    "docs/manual-test.md": r"最终 PID 待|待 Lead 确认|待 Lead 重启|以 Lead 确认为准|最终 Qt 桌面.*待",
    "docs/round31-notes.md": r"最终 PID 待|待 Lead 确认|待 Lead 重启|以 Lead 确认为准|最终 Qt 桌面.*待",
}.items():
    t = (ROOT / name).read_text(encoding="utf-8")
    hits = [(i+1, l.strip()[:210]) for i,l in enumerate(t.splitlines()) if re.search(pat, l)]
    print(f"STALE {name}: {len(hits)}")
    for i,l in hits:
        print(f"  {i}: {l}")
