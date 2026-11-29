"""Finds properly licensed photos for articles via the Openverse API.

Only licences that allow commercial use are accepted (CC0, Public Domain,
CC BY, CC BY-SA). Every image is downloaded, resized (never cropped) and
stored in static/images/, and its credit is saved in the article's front
matter so the site can show the attribution the licence requires.
"""
import io
import json
import os
import pathlib
import re
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / "static" / "images"
API = "https://api.openverse.org/v1/images/"
UA = "FairwayFindsBot/1.0 (+https://github.com/bradvalentine49-bit/fairway-finds)"
LICENSES = "cc0,pdm,by,by-sa"
MAX_WIDTH = 1600
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def _get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def license_label(lic: str, version: str) -> str:
    lic = (lic or "").lower()
    if lic == "cc0":
        return "CC0"
    if lic == "pdm":
        return "Public Domain"
    return f"CC {lic.upper()} {version or ''}".strip()


def _clean_title(title: str) -> str:
    t = re.sub(r"\.(jpe?g|png|tiff?)$", "", title or "", flags=re.I)
    t = re.sub(r"[_]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:120] or "Golf photo"


def search(query: str):
    if DRY_RUN:
        return [{"id": f"dry-{query}", "title": f"Test photo {query}", "url": "dry://",
                 "width": 1600, "height": 1000, "license": "cc0", "license_version": "1.0",
                 "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                 "creator": "Test", "creator_url": "", "foreign_landing_url": "https://example.com",
                 "mature": False}]
    params = urllib.parse.urlencode({
        "q": query, "license": LICENSES, "page_size": 20, "mature": "false",
    })
    data = json.loads(_get(f"{API}?{params}"))
    return data.get("results", [])


def _acceptable(r, used_ids):
    w, h = r.get("width") or 0, r.get("height") or 0
    return (
        r.get("id") not in used_ids
        and not r.get("mature")
        and w >= 1000 and h > 0 and w / h >= 1.2          # wide, good resolution
        and (r.get("filetype") or "jpg").lower() in ("jpg", "jpeg", "png", "")
        and r.get("url")
    )


def _save(r, filename: str):
    from PIL import Image, ImageOps

    IMG_DIR.mkdir(parents=True, exist_ok=True)
    if DRY_RUN:
        im = Image.new("RGB", (1600, 1000), (120, 160, 110))
    else:
        im = Image.open(io.BytesIO(_get(r["url"], timeout=60)))
        im = ImageOps.exif_transpose(im).convert("RGB")
    if im.width > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)), Image.LANCZOS)
    path = IMG_DIR / filename
    im.save(path, "JPEG", quality=82, optimize=True, progressive=True)
    return im.width, im.height


def find_images(queries, slug: str, used_ids: set, wanted: int = 2):
    """Return up to `wanted` image dicts for front matter. Never raises."""
    found = []
    for q in [q for q in queries if q] + ["golf course fairway", "golf ball green"]:
        if len(found) >= wanted:
            break
        try:
            results = search(q)
        except Exception as e:
            print(f"Image search failed for '{q}': {e}")
            continue
        for r in results:
            if len(found) >= wanted:
                break
            if not _acceptable(r, used_ids):
                continue
            filename = f"{slug}-{len(found) + 1}.jpg"
            try:
                w, h = _save(r, filename)
            except Exception as e:
                print(f"Image download failed ({r.get('url')}): {e}")
                continue
            used_ids.add(r["id"])
            found.append({
                "file": f"images/{filename}",
                "alt": _clean_title(r.get("title")),
                "width": w,
                "height": h,
                "id": r["id"],
                "title": _clean_title(r.get("title")),
                "creator": r.get("creator") or "Unknown",
                "creator_url": r.get("creator_url") or "",
                "license": license_label(r.get("license"), r.get("license_version")),
                "license_url": r.get("license_url") or "",
                "source_url": r.get("foreign_landing_url") or "",
            })
            if DRY_RUN:
                break  # one fake result per query
    return found
