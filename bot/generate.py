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
---
<markdown body>"""


def parse_article(raw: str):
    title = re.search(r"^TITLE:\s*(.+)$", raw, re.M)
    desc = re.search(r"^DESCRIPTION:\s*(.+)$", raw, re.M)
    parts = raw.split("\n---\n", 1)
    if not (title and desc and len(parts) == 2):
        raise ValueError("Model response was not in the expected format")
    return title.group(1).strip(), desc.group(1).strip(), parts[1].strip()


def write_article(keyword: str) -> pathlib.Path:
    title, desc, body = parse_article(ask_claude(article_prompt(keyword)))
    today = dt.date.today().isoformat()
    slug = slugify(keyword)
    path = POSTS / f"{today}-{slug}.md"
    front = yaml.safe_dump(
        {"title": title, "description": desc, "date": today, "keyword": keyword, "slug": slug},
        sort_keys=False,
        allow_unicode=True,
    )
    path.write_text(f"---\n{front}---\n\n{body}\n", encoding="utf-8")
    return path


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


if __name__ == "__main__":
    main()
