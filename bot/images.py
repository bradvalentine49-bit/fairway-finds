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
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / "static" / "images"
API = "https://api.openverse.org/v1/images/"
UA = "FairwayFindsBot/1.0 (+https://github.com/bradvalentine49-bit/fairway-finds)"
LICENSES = "cc0,pdm,by,by-sa"
MAX_WIDTH = 1280
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def _get(url: str, timeout: int = 30, tries: int = 3) -> bytes:
    """GET with polite retries: Openverse rate-limits anonymous use (HTTP 429)."""
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < tries - 1:
                wait = int(e.headers.get("Retry-After") or 0) or 10 * (attempt + 1)
                time.sleep(min(wait, 60))
                continue
            raise


def _download(r) -> bytes:
    """Download the original; if the host refuses (Flickr often returns 403 to
    GitHub's servers), fall back to Openverse's full-size cached copy."""
    try:
        return _get(r["url"], timeout=60, tries=1)
    except Exception as first:
        if r.get("_pexels") or str(r.get("id", "")).startswith("dry"):
            raise
        try:
            return _get(f"{API}{r['id']}/thumb/?full_size=true&compressed=false", timeout=60)
        except Exception:
            raise first


def license_label(lic: str, version: str) -> str:
    lic = (lic or "").lower()
    if lic == "cc0":
        return "CC0"
    if lic == "pdm":
        return "Public Domain"
    if lic == "pexels":
        return "Pexels License"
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
    time.sleep(2)  # stay under the anonymous rate limit
    data = json.loads(_get(f"{API}?{params}"))
    return data.get("results", [])


BAD_WORDS = ("footpath", "path", "geograph", "bridleway", "road", "sign", "map", "logo",
             "plan", "aerial", "house", "street", "church", "farm")


def _is_golfy(r) -> bool:
    title = (r.get("title") or "").lower()
    tags = " ".join((t.get("name") or "").lower() for t in (r.get("tags") or []) if isinstance(t, dict))
    if "golf" not in title:
        return False                      # must be explicitly a golf photo
    if any(w in title for w in BAD_WORDS):
        return False
    return "golf" in title or "golf" in tags


def _acceptable(r, used_ids):
    w, h = r.get("width") or 0, r.get("height") or 0
    return (
        r.get("id") not in used_ids
        and not r.get("mature")
        and w >= 1000 and h > 0 and w / h >= 1.2          # wide, good resolution
        and (r.get("filetype") or "jpg").lower() in ("jpg", "jpeg", "png", "")
        and r.get("url")
        and (DRY_RUN or r.get("_pexels") or _is_golfy(r))
    )


# ---- Pexels (preferred when PEXELS_API_KEY is set: professional stock photos,
# free for commercial use under the Pexels licence; we still credit the photographer)
PEXELS_KEY = os.environ.get("PEXELS_API_KEY", "").strip()


def search_pexels(query: str):
    params = urllib.parse.urlencode({"query": query, "orientation": "landscape", "per_page": 15})
    req = urllib.request.Request(f"https://api.pexels.com/v1/search?{params}",
                                 headers={"Authorization": PEXELS_KEY, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    out = []
    for p in data.get("photos", []):
        out.append({
            "_pexels": True,
            "id": f"pexels-{p['id']}",
            "title": p.get("alt") or query,
            "url": (p.get("src") or {}).get("large2x") or (p.get("src") or {}).get("original"),
            "width": p.get("width"), "height": p.get("height"),
            "license": "pexels", "license_version": "",
            "license_url": "https://www.pexels.com/license/",
            "creator": p.get("photographer"), "creator_url": p.get("photographer_url"),
            "foreign_landing_url": p.get("url"), "mature": False, "filetype": "jpg",
        })
    return out


def _save(r, filename: str):
    from PIL import Image, ImageOps

    IMG_DIR.mkdir(parents=True, exist_ok=True)
    if DRY_RUN:
        im = Image.new("RGB", (1600, 1000), (120, 160, 110))
    else:
        im = Image.open(io.BytesIO(_download(r)))
        im = ImageOps.exif_transpose(im).convert("RGB")
    if im.width < 900:
        raise ValueError(f"image too small ({im.width}px)")
    if im.width > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)), Image.LANCZOS)
    path = IMG_DIR / filename
    im.save(path, "JPEG", quality=78, optimize=True, progressive=True)
    return im.width, im.height


def find_images(queries, slug: str, used_ids: set, wanted: int = 2):
    """Return up to `wanted` image dicts for front matter. Never raises."""
    found = []
    for q in [q for q in queries if q] + ["golf course fairway", "golf ball green", "golf green flag", "golf clubs bag"]:
        if len(found) >= wanted:
            break
        try:
            results = []
            if PEXELS_KEY and not DRY_RUN:
                try:
                    results = search_pexels(q if "golf" in q.lower() else f"golf {q}")
                except Exception as e:
                    print(f"Pexels search failed for '{q}': {e}")
            results = results + search(q)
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
