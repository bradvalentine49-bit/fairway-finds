"""Writes new articles with Claude.

Picks the next pending keyword from keywords.csv, writes an article to
content/posts/, marks the keyword done, and refills the keyword queue when
it runs low. Set DRY_RUN=1 to test without calling the API.
"""
import csv
import datetime as dt
import json
import os
import pathlib
import re
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from images import find_images  # noqa: E402
from review import review as final_review, review_photos  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
KW_FILE = ROOT / "keywords.csv"
POSTS = ROOT / "content" / "posts"
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:80] or "post"


def load_keywords():
    if not KW_FILE.exists():
        return []
    with KW_FILE.open(newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("keyword", "").strip()]


def save_keywords(rows):
    with KW_FILE.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["keyword", "status"])
        w.writeheader()
        w.writerows({"keyword": r["keyword"].strip(), "status": r["status"]} for r in rows)


def ask_claude(prompt: str, max_tokens: int = 4000) -> str:
    if DRY_RUN:
        return _fake_response(prompt)
    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=CFG["model"],
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in msg.content if b.type == "text")


def _fake_response(prompt: str) -> str:
    if "JSON array" in prompt:
        return json.dumps([f"sample keyword idea {i}" for i in range(1, 21)])
    p = CFG["products"][0]
    return (
        "TITLE: Sample Article Title\n"
        "DESCRIPTION: A dry-run article used to test the pipeline.\n"
        "IMAGE_QUERIES: golf course fairway | golf ball on green\n"
        "---\n"
        "Intro paragraph.\n\n## Section one\n\n"
        f"Try the [{p['name']}](aff:{p['slug']}). Unknown [thing](aff:not-real).\n\n"
        "## FAQ\n\n**Is this real?** No, it's a dry run.\n"
    )


def refill_keywords(rows):
    pending = [r for r in rows if r["status"] == "pending"]
    if len(pending) >= CFG.get("refill_below", 5):
        return rows
    existing = "\n".join(r["keyword"] for r in rows)
    prompt = f"""You are an SEO strategist for a website about: {CFG['niche']}.
Audience: {CFG['audience']}.

Suggest 20 NEW long-tail search keywords this site should write about next.
Favor specific questions and "best X for Y" / "X vs Y" comparisons that real
people search, with buying intent where natural. Avoid anything already covered:
{existing}

Respond with ONLY a JSON array of 20 lowercase strings, nothing else."""
    raw = ask_claude(prompt, 1500)
    match = re.search(r"\[.*\]", raw, re.S)
    try:
        ideas = json.loads(match.group(0)) if match else []
    except json.JSONDecodeError:
        ideas = []
    seen = {r["keyword"].lower().strip() for r in rows}
    added = 0
    for kw in ideas:
        kw = str(kw).lower().strip()
        if kw and kw not in seen:
            rows.append({"keyword": kw, "status": "pending"})
            seen.add(kw)
            added += 1
    print(f"Refilled keyword queue with {added} new ideas.")
    return rows


def article_prompt(keyword: str) -> str:
    products = "\n".join(
        f"- slug `{p['slug']}`: {p['name']} — {p.get('notes', '')}" for p in CFG["products"]
    )
    return f"""Write a genuinely helpful article for a website about {CFG['niche']}.
Target search keyword: "{keyword}"
Audience: {CFG['audience']}
Tone: {CFG['tone']}
Length: {CFG['min_words']}-{CFG['max_words']} words.

Rules:
- Answer the searcher's question directly in the first paragraph.
- Use ## and ### headings, short paragraphs, and a markdown table where a comparison helps.
- End with a "## FAQ" section of 3-5 questions with concise answers.
- Be honest. Do NOT claim personal hands-on testing, invent statistics, fake reviews,
  quotes, prices, or studies. Describe trade-offs and who a product is NOT for.
- You may recommend ONLY these affiliate products, and only where genuinely relevant
  (zero is fine). Link them as [Product name](aff:SLUG):
{products}
- Do not include any other links. Do not add the article title as a heading.

Output format, exactly:
TITLE: <compelling title under 65 characters that contains the keyword>
DESCRIPTION: <meta description, 140-155 characters>
IMAGE_QUERIES: <3 short stock-photo searches separated by " | ", describing generic golf scenes or equipment that suit this article, e.g. "golf course fairway | golf ball on green | golf bag on cart". No brand names, no named people.>
---
<markdown body>"""


EDITOR_PROMPT = """You are the senior editor of a respected golf publication. Professionally edit the
draft article below before publication. Target keyword: "{keyword}".

Edit for:
- Clarity and flow: tighten wordy sentences, vary sentence length, use active voice, and make
  every paragraph earn its place. Keep paragraphs short (2-4 sentences) and headings descriptive.
- Professional tone: friendly and expert, never salesy. Cut filler and cliches ("in today's world",
  "game-changer", "elevate your game", "look no further", "whether you're a beginner or a pro").
- Accuracy and honesty: remove or soften anything that sounds like invented statistics, studies,
  prices, quotes, reviews, or personal hands-on testing. Keep honest caveats and who a product is NOT for.
- Correct golf terminology, consistent US English spelling, consistent number formatting
  (numerals for yardages, e.g. "150 yards").
- Reader value: make sure the first paragraph answers the search question directly, comparisons use a
  markdown table where helpful, and the article ends with a "## FAQ" section of 3-5 questions.
- SEO: the keyword appears naturally in the title, first paragraph and at least one heading. No stuffing.

Hard rules: keep every affiliate link exactly in the form [Product name](aff:SLUG) and do not add any
other links. Do not add the title as a heading. Keep the length between {min_words} and {max_words} words.

Return the edited article in exactly this format and nothing else:
TITLE: <title under 65 characters>
DESCRIPTION: <meta description, 140-155 characters>
IMAGE_QUERIES: <keep or improve the 3 photo searches, separated by " | ">
---
<edited markdown body>

DRAFT:
TITLE: {title}
DESCRIPTION: {desc}
IMAGE_QUERIES: {queries}
---
{body}"""


def parse_article(raw: str):
    title = re.search(r"^TITLE:\s*(.+)$", raw, re.M)
    desc = re.search(r"^DESCRIPTION:\s*(.+)$", raw, re.M)
    queries = re.search(r"^IMAGE_QUERIES:\s*(.+)$", raw, re.M)
    parts = raw.split("\n---\n", 1)
    if not (title and desc and len(parts) == 2):
        raise ValueError("Model response was not in the expected format")
    q = [s.strip() for s in queries.group(1).split("|")] if queries else []
    return title.group(1).strip(), desc.group(1).strip(), q, parts[1].strip()


def edit_article(keyword, title, desc, queries, body):
    """Second pass: a professional edit. Falls back to the draft if the edit is malformed."""
    prompt = EDITOR_PROMPT.format(
        keyword=keyword, title=title, desc=desc, queries=" | ".join(queries), body=body,
        min_words=CFG["min_words"], max_words=CFG["max_words"],
    )
    try:
        e_title, e_desc, e_queries, e_body = parse_article(ask_claude(prompt, 6000))
    except Exception as e:
        print(f"Edit pass failed, keeping draft: {e}")
        return title, desc, queries, body
    # Safety: the edit must keep the affiliate links and not shrink drastically.
    if set(re.findall(r"\(aff:([a-z0-9-]+)\)", body)) - set(re.findall(r"\(aff:([a-z0-9-]+)\)", e_body)):
        print("Edit dropped affiliate links, keeping draft")
        return title, desc, queries, body
    if len(e_body.split()) < 0.6 * len(body.split()):
        print("Edit shortened the article too much, keeping draft")
        return title, desc, queries, body
    return e_title, e_desc, e_queries or queries, e_body


def used_image_ids() -> set:
    ids = set()
    for f in POSTS.glob("*.md"):
        meta = read_front(f)[0]
        for img in (meta or {}).get("images") or []:
            ids.add(img.get("id"))
    return ids


def read_front(path: pathlib.Path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return None, text
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def write_front(path: pathlib.Path, meta: dict, body: str):
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
    path.write_text(f"---\n{front}---\n\n{body.strip()}\n", encoding="utf-8")


def write_article(keyword: str) -> pathlib.Path:
    title, desc, queries, body = parse_article(ask_claude(article_prompt(keyword)))
    title, desc, queries, body = edit_article(keyword, title, desc, queries, body)
    today = dt.date.today().isoformat()
    slug = slugify(keyword)
    path = POSTS / f"{today}-{slug}.md"
    meta = {"title": title, "description": desc, "date": today, "keyword": keyword,
            "slug": slug, "image_queries": queries}
    meta["images"] = find_images(queries + [keyword], slug, used_image_ids())
    if CFG.get("review", True):
        r = final_review(meta, body, CFG)
        print(f"Review of '{keyword}': {r['verdict']} | {r['reason']} | {r['notes']}")
        if r["verdict"] != "publish":
            for img in r["meta"].get("images") or []:
                (ROOT / "static" / img["file"]).unlink(missing_ok=True)
            raise ValueError(f"rejected in review: {r['reason']}")
        meta, body = r["meta"], r["body"]
    write_front(path, meta, body)
    return path


def backfill_images():
    """Give older articles (written before images existed) their photos."""
    used = used_image_ids()
    for f in sorted(POSTS.glob("*.md")):
        meta, body = read_front(f)
        if meta is None or "images" in meta:  # an empty list means "reviewed, no photo"
            continue
        queries = meta.get("image_queries") or [meta.get("keyword", "")]
        imgs = find_images(queries + ["golf course"], meta.get("slug") or f.stem, used)
        if imgs:
            meta["images"] = imgs
            write_front(f, meta, body)
            print(f"Added {len(imgs)} image(s) to {f.name}")


def retry_missing_photos(limit: int):
    """Published articles that ended up with no photo get another try (photo-only
    review, so the text is untouched). Gives up on an article after 3 attempts."""
    used = used_image_ids()
    done = 0
    for f in sorted(POSTS.glob("*.md"), reverse=True):
        if done >= limit:
            break
        meta, body = read_front(f)
        if meta is None or meta.get("images") or meta.get("photo_attempts", 0) >= 3:
            continue
        if "images" not in meta:  # handled by backfill_images
            continue
        done += 1
        queries = (meta.get("image_queries") or []) + [meta.get("keyword", "")]
        imgs = find_images(queries, meta.get("slug") or f.stem, used)
        meta["images"] = review_photos({**meta, "images": imgs}, CFG) if imgs else []
        meta["photo_attempts"] = meta.get("photo_attempts", 0) + 1
        for i in meta["images"]:
            used.add(i.get("id"))
        write_front(f, meta, body)
        print(f"Photo retry for {f.name}: {len(meta['images'])} photo(s) kept")


def main():
    POSTS.mkdir(parents=True, exist_ok=True)
    rows = refill_keywords(load_keywords())
    save_keywords(rows)
    wanted = int(CFG.get("articles_per_run", 1))
    written = 0
    for row in rows:
        if written >= wanted:
            break
        if row["status"] != "pending":
            continue
        try:
            path = write_article(row["keyword"])
        except Exception as e:  # keep going; mark so it isn't retried forever
            print(f"FAILED '{row['keyword']}': {e}", file=sys.stderr)
            row["status"] = "failed"
            continue
        row["status"] = "done"
        written += 1
        print(f"Wrote {path.relative_to(ROOT)}")
        save_keywords(rows)
    save_keywords(rows)
    if written == 0:
        print("No articles written.")
    backfill_images()
    retry_missing_photos(int(CFG.get("photo_retries_per_run", 2)))


if __name__ == "__main__":
    main()
