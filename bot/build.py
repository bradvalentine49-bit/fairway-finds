"""Builds the static site from content/posts/*.md into public/.

Set BASE_URL to override config.base_url (e.g. for local preview).
"""
import datetime as dt
import html
import os
import pathlib
import re
import shutil

import markdown
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
POSTS = ROOT / "content" / "posts"
OUT = ROOT / "public"
BASE = os.environ.get("BASE_URL", CFG["base_url"]).rstrip("/") + "/"
PRODUCTS = {p["slug"]: p for p in CFG.get("products", [])}
E = html.escape


def load_posts():
    posts = []
    for f in sorted(POSTS.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
        if not m:
            print(f"Skipping {f.name}: no front matter")
            continue
        meta = yaml.safe_load(m.group(1)) or {}
        meta["date"] = str(meta.get("date", ""))
        meta["slug"] = meta.get("slug") or f.stem
        meta["body"] = m.group(2)
        posts.append(meta)
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def render_body(md_text: str) -> str:
    out = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])

    def swap(m):
        slug, label = m.group(1), m.group(2)
        p = PRODUCTS.get(slug)
        if not p or not p.get("url"):
            return label  # unknown or not-yet-approved product -> plain text
        return (f'<a href="{E(p["url"])}" rel="sponsored nofollow noopener" '
                f'target="_blank" class="aff">{label}</a>')

    return re.sub(r'<a href="aff:([a-z0-9-]+)">(.*?)</a>', swap, out, flags=re.S)


def credit_html(img) -> str:
    title = E(img.get("title") or "Photo")
    if img.get("source_url"):
        title = f'<a href="{E(img["source_url"])}" rel="nofollow noopener" target="_blank">{title}</a>'
    creator = E(img.get("creator") or "Unknown")
    if img.get("creator_url"):
        creator = f'<a href="{E(img["creator_url"])}" rel="nofollow noopener" target="_blank">{creator}</a>'
    lic = E(img.get("license") or "")
    if img.get("license_url"):
        lic = f'<a href="{E(img["license_url"])}" rel="nofollow noopener" target="_blank">{lic}</a>'
    return f"Photo: {title} by {creator}, {lic}"


def figure(img, hero=False) -> str:
    loading = 'fetchpriority="high"' if hero else 'loading="lazy"'
    return (f'<figure class="{"hero" if hero else "inline"}">'
            f'<img src="{BASE}{E(img["file"])}" alt="{E(img.get("alt") or "")}" '
            f'width="{int(img.get("width") or 1600)}" height="{int(img.get("height") or 1000)}" {loading}>'
            f'<figcaption>{credit_html(img)}</figcaption></figure>')


def with_inline_image(html_body: str, img) -> str:
    """Place a second photo just before the article's second H2 section."""
    idx = [m.start() for m in re.finditer(r"<h2", html_body)]
    if len(idx) < 2:
        return html_body
    return html_body[:idx[1]] + figure(img) + html_body[idx[1]:]


def page(title, desc, content, canonical, og_image=None):
    year = dt.date.today().year
    og = (f'<meta property="og:image" content="{BASE}{E(og_image)}">\n'
          f'<meta name="twitter:card" content="summary_large_image">\n') if og_image else ""
    return f"""<!doctype html>
<html lang="{CFG.get('language', 'en')}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name='impact-site-verification' value='df78e940-3e12-4f54-bb78-2ec4403d3309'>
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{canonical}">
{og}<link rel="alternate" type="application/rss+xml" href="{BASE}feed.xml">
<link rel="stylesheet" href="{BASE}style.css">
</head>
<body>
<header><a class="brand" href="{BASE}">{E(CFG['site_name'])}</a>
<nav><a href="{BASE}">Articles</a><a href="{BASE}disclosure/">Disclosure</a></nav></header>
<main>{content}</main>
<footer><p>{E(CFG['affiliate_disclosure'])}</p><p>© {year} {E(CFG['site_name'])}</p></footer>
</body>
</html>"""


def write(path: pathlib.Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "static", OUT, dirs_exist_ok=True)
    posts = load_posts()

    for p in posts:
        url = f"{BASE}{p['slug']}/"
        imgs = [i for i in (p.get("images") or []) if (ROOT / "static" / i.get("file", "")).exists()]
        p["images"] = imgs
        article_html = render_body(p["body"])
        if len(imgs) > 1:
            article_html = with_inline_image(article_html, imgs[1])
        body = (f"<article><h1>{E(p['title'])}</h1>"
                f"<p class=\"meta\">{E(p['date'])}</p>"
                + (figure(imgs[0], hero=True) if imgs else "")
                + f"<p class=\"disclosure\">{E(CFG['affiliate_disclosure'])}</p>"
                f"{article_html}</article>")
        write(OUT / p["slug"] / "index.html",
              page(p["title"], p.get("description", ""), body, url,
                   og_image=imgs[0]["file"] if imgs else None))

    def thumb(p):
        if not p.get("images"):
            return ""
        i = p["images"][0]
        return (f'<img class="thumb" src="{BASE}{E(i["file"])}" alt="{E(i.get("alt") or "")}" '
                f'width="{int(i.get("width") or 1600)}" height="{int(i.get("height") or 1000)}" loading="lazy">')

    items = "".join(
        f'<li><a class="card" href="{BASE}{p["slug"]}/">{thumb(p)}<span class="t">{E(p["title"])}</span></a>'
        f'<p>{E(p.get("description", ""))}</p></li>' for p in posts
    ) or "<li>First articles coming soon.</li>"
    home = f"<h1>{E(CFG['site_name'])}</h1><p class=\"tagline\">{E(CFG['tagline'])}</p><ul class=\"posts\">{items}</ul>"
    write(OUT / "index.html", page(CFG["site_name"], CFG["tagline"], home, BASE))

    disc = f"<h1>Affiliate disclosure</h1><p>{E(CFG['affiliate_disclosure'])}</p>"
    write(OUT / "disclosure" / "index.html",
          page(f"Disclosure – {CFG['site_name']}", "Affiliate disclosure", disc, f"{BASE}disclosure/"))

    urls = [BASE, f"{BASE}disclosure/"] + [f"{BASE}{p['slug']}/" for p in posts]
    write(OUT / "sitemap.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
          + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>")
    write(OUT / "robots.txt", f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n")

    rss_items = "".join(
        f"<item><title>{E(p['title'])}</title><link>{BASE}{p['slug']}/</link>"
        f"<guid>{BASE}{p['slug']}/</guid><description>{E(p.get('description', ''))}</description></item>"
        for p in posts[:20]
    )
    write(OUT / "feed.xml",
          f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
          f"<title>{E(CFG['site_name'])}</title><link>{BASE}</link>"
          f"<description>{E(CFG['tagline'])}</description>{rss_items}</channel></rss>")
    (OUT / ".nojekyll").write_text("")
    print(f"Built {len(posts)} posts into public/")


if __name__ == "__main__":
    main()
