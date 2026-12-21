"""Builds the static site from content/posts/*.md into public/.

Set BASE_URL to override config.base_url (e.g. for local preview).
"""
import datetime as dt
import html
import json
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

# Topic hubs: first matching topic wins; anything unmatched is "gear".
TOPICS = [
    ("golf-travel", "Golf Travel", "Destinations, trip planning and travelling with clubs",
     ("trip", "travel", "destination", "holiday", "resort", "europe", "scotland", "ireland",
      "spain", "portugal", "myrtle", "florida", "pack", "plane", "vacation", "getaway")),
    ("golf-tech", "Golf Tech", "Rangefinders, GPS watches, launch monitors and swing analyzers",
     ("rangefinder", "gps", "watch", "launch monitor", "swing analyzer", "shot tracking", "simulator")),
    ("golf-clubs", "Golf Clubs", "Drivers, irons, wedges, putters and club sets",
     ("driver", "irons", "wedge", "putter", "hybrid", "club", "fairway wood")),
    ("golf-gear", "Golf Gear", "Balls, bags, shoes, gloves, rain gear and practice aids", ()),
]


def topic_of(p):
    text = f"{p.get('keyword', '')} {p.get('title', '')}".lower()
    for t in TOPICS:
        if any(w in text for w in t[3]):
            return t
    return TOPICS[-1]


STOP = set(("a an the for and or vs of to in on with is it which best how what your my are can do golf golfer "
             "golfers amateur amateurs high handicap handicapper handicappers beginners guide buy look practical honest picks").split())


def words(p):
    return {w for w in re.findall(r"[a-z]+", f"{p.get('keyword', '')} {p.get('title', '')}".lower())
            if w not in STOP and len(w) > 2}


def related(p, posts, n=4):
    mine, topic = words(p), topic_of(p)[0]
    scored = []
    for q in posts:
        if q is p:
            continue
        score = len(mine & words(q)) * 2 + (4 if topic_of(q)[0] == topic else 0)
        if score:
            scored.append((score, q["date"], q))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [q for _, _, q in scored[:n]]


def faq_pairs(md_text):
    """Question/answer pairs from the article's FAQ section, for FAQPage structured data."""
    m = re.search(r"^## (?:FAQ|Frequently asked questions).*?$(.*?)(?=^## |\Z)", md_text, re.M | re.S | re.I)
    if not m:
        return []
    pairs = []
    for q, a in re.findall(r"^### (.+?)\s*$\n+(.*?)(?=^### |\Z)", m.group(1), re.M | re.S):
        a = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", a)          # strip links
        a = re.sub(r"[*_`#>]", "", a).strip()
        if q.strip() and a:
            pairs.append((q.strip(), " ".join(a.split())))
    return pairs


def clean_md(md_text):
    """Drop image markdown that points nowhere (e.g. "![alt](photo-2)"): photos come from front matter."""
    return re.sub(r"^!\[[^\]]*\]\((?!https?://)[^)]*\)\s*$\n?", "", md_text, flags=re.M)


def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"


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
    out = markdown.markdown(clean_md(md_text), extensions=["tables", "fenced_code", "sane_lists", "toc"])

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


def page(title, desc, content, canonical, og_image=None, og_type="website", head_extra=""):
    year = dt.date.today().year
    og = (f'<meta property="og:image" content="{BASE}{E(og_image)}">\n'
          f'<meta name="twitter:card" content="summary_large_image">\n') if og_image else \
        '<meta name="twitter:card" content="summary">\n'
    verify = "".join(
        f'<meta name="{name}" content="{E(str(CFG[key]))}">\n'
        for key, name in (("google_site_verification", "google-site-verification"),
                          ("bing_site_verification", "msvalidate.01")) if CFG.get(key))
    nav = "".join(f'<a href="{BASE}topic/{t[0]}/">{E(t[1].replace("Golf ", ""))}</a>' for t in TOPICS)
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
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{E(CFG['site_name'])}">
<meta name="twitter:title" content="{E(title)}">
<meta name="twitter:description" content="{E(desc)}">
<meta name="robots" content="max-image-preview:large">
{verify}{og}{head_extra}<link rel="alternate" type="application/rss+xml" href="{BASE}feed.xml">
<link rel="stylesheet" href="{BASE}style.css">
</head>
<body>
<header><a class="brand" href="{BASE}">{E(CFG['site_name'])}</a>
<nav>{nav}<a href="{BASE}about/">About</a></nav></header>
<main>{content}</main>
<footer><p>{E(CFG['affiliate_disclosure'])}</p>
<p><a href="{BASE}about/">About &amp; how we write</a> · <a href="{BASE}disclosure/">Affiliate disclosure</a> · <a href="{BASE}feed.xml">RSS</a></p>
<p>© {year} {E(CFG['site_name'])}</p></footer>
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

    org = {"@type": "Organization", "name": CFG["site_name"], "url": BASE}
    for p in posts:
        imgs = [i for i in (p.get("images") or []) if (ROOT / "static" / i.get("file", "")).exists()]
        p["images"] = imgs
    for p in posts:
        url = f"{BASE}{p['slug']}/"
        imgs = p["images"]
        t_slug, t_name = topic_of(p)[:2]
        article_html = render_body(p["body"])
        if len(imgs) > 1:
            article_html = with_inline_image(article_html, imgs[1])
        h2s = re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', article_html)
        toc = ""
        if len(h2s) >= 4:
            toc = ('<nav class="toc"><p>In this guide</p><ol>'
                   + "".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in h2s) + "</ol></nav>")
        mins = max(1, round(len(p["body"].split()) / 230))
        updated = str(p.get("updated") or "")
        dateline = E(p["date"]) + (f" · Updated {E(updated)}" if updated and updated != p["date"] else "")
        rel = related(p, posts)
        rel_html = ""
        if rel:
            rel_html = ('<aside class="related"><h2>Keep reading</h2><ul>'
                        + "".join(f'<li><a href="{BASE}{q["slug"]}/">{E(q["title"])}</a></li>' for q in rel)
                        + "</ul></aside>")
        crumbs = (f'<p class="crumbs"><a href="{BASE}">Home</a> › '
                  f'<a href="{BASE}topic/{t_slug}/">{E(t_name)}</a></p>')
        body = (f"<article>{crumbs}<h1>{E(p['title'])}</h1>"
                f"<p class=\"meta\">{dateline} · {mins} min read</p>"
                + (figure(imgs[0], hero=True) if imgs else "")
                + f"<p class=\"disclosure\">{E(CFG['affiliate_disclosure'])}</p>"
                f"{toc}{article_html}</article>{rel_html}")
        schema = [{
            "@context": "https://schema.org", "@type": "Article",
            "headline": p["title"], "description": p.get("description", ""),
            "datePublished": p["date"], "dateModified": updated or p["date"],
            "mainEntityOfPage": url, "author": org, "publisher": org,
            **({"image": [f"{BASE}{i['file']}" for i in imgs]} if imgs else {}),
        }, {
            "@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Home", "item": BASE},
                {"@type": "ListItem", "position": 2, "name": t_name, "item": f"{BASE}topic/{t_slug}/"},
                {"@type": "ListItem", "position": 3, "name": p["title"], "item": url},
            ]}]
        faqs = faq_pairs(p["body"])
        if faqs:
            schema.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in faqs]})
        write(OUT / p["slug"] / "index.html",
              page(p["title"], p.get("description", ""), body, url,
                   og_image=imgs[0]["file"] if imgs else None, og_type="article",
                   head_extra="".join(ld(x) for x in schema) + "\n"))

    def thumb(p):
        if not p.get("images"):
            return ""
        i = p["images"][0]
        return (f'<img class="thumb" src="{BASE}{E(i["file"])}" alt="{E(i.get("alt") or "")}" '
                f'width="{int(i.get("width") or 1600)}" height="{int(i.get("height") or 1000)}" loading="lazy">')

    def items(ps):
        return "".join(
            f'<li><a class="card" href="{BASE}{p["slug"]}/">{thumb(p)}<span class="t">{E(p["title"])}</span></a>'
            f'<p>{E(p.get("description", ""))}</p></li>' for p in ps
        ) or "<li>First articles coming soon.</li>"

    by_topic = {t[0]: [p for p in posts if topic_of(p)[0] == t[0]] for t in TOPICS}
    chips = "".join(f'<a href="{BASE}topic/{t[0]}/">{E(t[1])} <span>{len(by_topic[t[0]])}</span></a>'
                    for t in TOPICS)
    home = (f"<h1>{E(CFG['site_name'])}</h1><p class=\"tagline\">{E(CFG['tagline'])}</p>"
            f'<p class="chips">{chips}</p><h2 class="latest">Latest guides</h2><ul class="posts">{items(posts)}</ul>')
    site_ld = ld({"@context": "https://schema.org", "@type": "WebSite", "name": CFG["site_name"],
                  "url": BASE, "description": CFG["tagline"], "publisher": org}) + "\n"
    write(OUT / "index.html", page(CFG["site_name"] + " – " + CFG["tagline"], CFG["tagline"], home, BASE,
                                   head_extra=site_ld))

    for t_slug, t_name, t_desc, _ in TOPICS:
        hub = (f'<p class="crumbs"><a href="{BASE}">Home</a></p><h1>{E(t_name)}</h1>'
               f'<p class="tagline">{E(t_desc)}, written for mid- and high-handicap golfers.</p>'
               f'<ul class="posts">{items(by_topic[t_slug])}</ul>')
        write(OUT / "topic" / t_slug / "index.html",
              page(f"{t_name} Guides – {CFG['site_name']}", f"{t_desc}: honest guides for everyday golfers.",
                   hub, f"{BASE}topic/{t_slug}/"))

    about_md = (ROOT / "content" / "about.md")
    if about_md.exists():
        write(OUT / "about" / "index.html",
              page(f"About – {CFG['site_name']}", f"Who {CFG['site_name']} is for and how our guides are written.",
                   f'<article><h1>About {E(CFG["site_name"])}</h1>{render_body(about_md.read_text(encoding="utf-8"))}</article>',
                   f"{BASE}about/"))

    disc = f"<h1>Affiliate disclosure</h1><p>{E(CFG['affiliate_disclosure'])}</p>"
    write(OUT / "disclosure" / "index.html",
          page(f"Disclosure – {CFG['site_name']}", "Affiliate disclosure", disc, f"{BASE}disclosure/"))

    newest = posts[0]["date"] if posts else dt.date.today().isoformat()
    urls = [(BASE, newest), (f"{BASE}about/", None), (f"{BASE}disclosure/", None)]
    urls += [(f"{BASE}topic/{t[0]}/", by_topic[t[0]][0]["date"] if by_topic[t[0]] else None) for t in TOPICS]
    urls += [(f"{BASE}{p['slug']}/", str(p.get("updated") or p["date"])) for p in posts]
    write(OUT / "sitemap.xml",
          '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
          + "".join(f"<url><loc>{u}</loc>" + (f"<lastmod>{d}</lastmod>" if d else "") + "</url>"
                    for u, d in urls) + "</urlset>")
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
