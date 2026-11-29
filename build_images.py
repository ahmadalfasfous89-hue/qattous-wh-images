# -*- coding: utf-8 -*-
"""
Product photos for Qattous SM.

Reads every .jpg in images/ and writes small WebP copies to images_web/, named by item code:
  I61261040001.jpg            -> I61261040001.webp        (main photo of the item)
  6126104000102-a.jpg         -> I61261040001-02.webp     (colour 02: 11-digit item + 2-digit colour)
  2262013648899-a.jpg         -> I226201364889999.webp    (long codes: matched by prefix in the item list)
and images_web/index.json: { "I61261040001": ["", "02"], ... }  ("" = main photo, "02" = colour photo)

Run again after adding photos: only new or changed photos are converted.
"""
import json
import os
import re
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps

BASE = Path(__file__).resolve().parent
# Photo folders, highest priority first. A main photo (<item>.webp) comes from the first folder that has it;
# colour photos (<item>-<cc>.webp) come from whichever folder has them.
SOURCES = [
    Path(r"C:\Users\AhmadAlFasfous\OneDrive - Qattous Group\Desktop\Automations\Image All Years\ALL Years Images - Compressed 2000px"),
    BASE / "images",
]
OUT = BASE / "images_web"
MANIFEST = OUT / "sources.json"   # output name -> source file it was made from (so a new source replaces it)
MAX_SIDE = 600
QUALITY = 72


def load_items():
    con = sqlite3.connect(str(BASE / "qattous_warehouse.db"))
    items = [r[0] for r in con.execute("SELECT item_no FROM retail_items") if r[0]]
    con.close()
    return set(items), sorted(items)


def target_name(stem, items, items_sorted, prefix_cache):
    """Return (item_no, colour) for a photo file stem, or None if it can't be matched."""
    if re.fullmatch(r"I\d+", stem):
        return stem, ""
    m = re.fullmatch(r"(\d{13})-([a-z])", stem, re.I)
    if not m:
        return None
    digits, letter = m.group(1), m.group(2).lower()
    if letter != "a":
        return None  # -b, -c ... are alternate shots; the -a photo is the one shown
    item = "I" + digits[:11]
    if item in items or digits.startswith("6"):
        # 61.../62... names always follow item(11) + colour(2), even for items not in the list yet
        return item, digits[11:13]
    # Longer item codes (e.g. I226201364889999): find the single item starting with these digits
    pre = "I" + digits
    if pre not in prefix_cache:
        import bisect
        i = bisect.bisect_left(items_sorted, pre)
        hits = []
        while i < len(items_sorted) and items_sorted[i].startswith(pre) and len(hits) < 2:
            hits.append(items_sorted[i])
            i += 1
        prefix_cache[pre] = hits[0] if len(hits) == 1 else None
    return (prefix_cache[pre], "") if prefix_cache[pre] else None


def convert(job):
    src, dst = job
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
            tmp = dst.with_suffix(".tmp")
            im.save(tmp, "WEBP", quality=QUALITY, method=4)
            os.replace(tmp, dst)
        return None
    except Exception as e:
        return f"{src.name}: {e}"


def main():
    OUT.mkdir(exist_ok=True)
    items, items_sorted = load_items()
    prefix_cache = {}
    index, jobs, unmatched = {}, [], []
    chosen = {}  # output name -> source path (first folder wins)
    for src_dir in SOURCES:
        if not src_dir.exists():
            print(f"[skip] folder not found: {src_dir}", flush=True)
            continue
        for p in sorted(src_dir.iterdir()):
            if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            t = target_name(p.stem, items, items_sorted, prefix_cache)
            if not t:
                unmatched.append(str(p))
                continue
            item, colour = t
            name = item + (f"-{colour}" if colour else "")
            if name in chosen:
                continue  # a higher-priority folder already provides this photo
            chosen[name] = p
            lst = index.setdefault(item, [])
            if colour not in lst:
                lst.append(colour)

    prev = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    for name, p in chosen.items():
        dst = OUT / f"{name}.webp"
        if not dst.exists() or prev.get(name) != str(p) or dst.stat().st_mtime < p.stat().st_mtime:
            jobs.append((p, dst))
    # Photos no longer in any folder are removed, so the site matches the folders exactly
    removed = 0
    for f in OUT.glob("*.webp"):
        if f.stem not in chosen:
            f.unlink()
            removed += 1
    MANIFEST.write_text(json.dumps({k: str(v) for k, v in chosen.items()}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"removed {removed} photos no longer in the folders", flush=True)

    print(f"{len(index)} items with photos, {sum(len(v) for v in index.values())} photos, "
          f"{len(jobs)} to convert, {len(unmatched)} not matched", flush=True)
    errors = []
    with ProcessPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) - 1)) as ex:
        for n, err in enumerate(ex.map(convert, jobs, chunksize=16), 1):
            if err:
                errors.append(err)
            if n % 500 == 0:
                print(f"  converted {n}/{len(jobs)}", flush=True)

    for v in index.values():
        v.sort(key=lambda c: (c != "", c))  # main photo first
    (OUT / "index.json").write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    (OUT / "unmatched.txt").write_text("\n".join(unmatched + errors), encoding="utf-8")
    size = sum(f.stat().st_size for f in OUT.glob("*.webp"))
    print(f"Done: {len(list(OUT.glob('*.webp')))} WebP files, {size / 1024 / 1024:.0f} MB; "
          f"{len(errors)} errors; unmatched list in images_web/unmatched.txt", flush=True)


if __name__ == "__main__":
    sys.exit(main())
