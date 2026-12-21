"""Final editorial review before an article is published.

A senior-editor Claude pass that:
  * fact-checks product claims with live web search,
  * looks at every photo (vision) and drops people, logos or off-topic shots,
  * rewrites alt text to describe what each photo shows,
  * polishes the copy, and
  * returns a verdict: publish or reject.

Never raises: on any error it returns a "reject" verdict so nothing
unreviewed is published.
"""
import base64
import os
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DRY_RUN = os.environ.get("DRY_RUN") == "1"

PROMPT = """You are the senior editor of Fairway Finds, a golf gear and golf travel website for
mid- and high-handicap amateur golfers. Give this article a final review before publication,
to the standard of a respected golf publication. Target keyword: "{keyword}".

Check and fix:
1. FACTS. Use web search to verify every specific product claim (features, what needs a
   subscription, specs) and any rule or figure (airline policies, equipment rules). Fix or
   remove anything wrong or unverifiable. Keep claims general rather than risk being wrong.
2. HONESTY. Remove invented statistics, studies, prices, quotes, reviews, or any claim of
   personal hands-on testing.
3. COPY. Clear, tight, friendly-expert tone; no filler or cliches; US English; short paragraphs;
   descriptive headings; keyword used naturally; ends with a "## FAQ" section.
4. LINKS. Affiliate links must stay exactly as [Name](aff:SLUG) using only these slugs:
   {slugs}. No other links. Do not add the title as a heading. Do not add image markdown
   (![...](...)) to the body: kept photos are placed on the page automatically.
5. PHOTOS. {n_images} photo(s) are attached in order (Photo 1, Photo 2...). Remove a photo if it
   is not clearly golf-related, is low quality, shows an identifiable person's face prominently,
   or shows a brand name or logo prominently. For kept photos, write alt text (under 15 words)
   that plainly describes what the photo shows.
6. VERDICT. Reject only if the article is misleading, off-topic, or cannot be fixed.

Reply with your final answer in exactly this format, starting with the VERDICT line, and nothing
after the article body:
VERDICT: publish OR reject
REASON: <one line>
TITLE: <title under 65 characters>
DESCRIPTION: <meta description, 140-155 characters>
{image_lines}NOTES: <one line on what you changed>
---
<full final markdown body>

ARTICLE:
TITLE: {title}
DESCRIPTION: {desc}
---
{body}"""


def _image_blocks(images):
    blocks = []
    for i, img in enumerate(images, 1):
        path = ROOT / "static" / img["file"]
        data = base64.standard_b64encode(path.read_bytes()).decode()
        blocks.append({"type": "text", "text": f"Photo {i} (credited as: {img.get('title', '')}):"})
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    return blocks


def _call(model, content, max_searches):
    import anthropic

    client = anthropic.Anthropic()
    tools = [{"type": "web_search_20250305", "name": "web_search", "max_uses": max_searches}]
    messages = [{"role": "user", "content": content}]
    for _ in range(6):  # handle pause_turn continuations of long search turns
        msg = client.messages.create(model=model, max_tokens=12000, tools=tools, messages=messages)
        if msg.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": msg.content})
    # The final answer is the text after the last search result.
    last_result = max((i for i, b in enumerate(msg.content) if b.type == "web_search_tool_result"), default=-1)
    return "".join(b.text for b in msg.content[last_result + 1:] if b.type == "text")


def _fake(meta, body, images):
    lines = "".join(f"IMAGE {i}: keep | Test photo alt\n" for i in range(1, len(images) + 1))
    return (f"VERDICT: publish\nREASON: dry run\nTITLE: {meta['title']}\n"
            f"DESCRIPTION: {meta['description']}\n{lines}NOTES: none\n---\n{body}")


def parse(raw: str, n_images: int):
    start = raw.find("VERDICT:")
    if start < 0 or "\n---\n" not in raw[start:]:
        raise ValueError("review reply not in expected format")
    head, body = raw[start:].split("\n---\n", 1)

    def field(name):
        m = re.search(rf"^{name}:\s*(.+)$", head, re.M)
        return m.group(1).strip() if m else ""

    images = {}
    for m in re.finditer(r"^IMAGE (\d+):\s*(keep|remove)\s*\|?\s*(.*)$", head, re.M | re.I):
        images[int(m.group(1))] = (m.group(2).lower(), m.group(3).strip())
    return {
        "verdict": field("VERDICT").lower().split()[0] if field("VERDICT") else "reject",
        "reason": field("REASON"),
        "title": field("TITLE"),
        "description": field("DESCRIPTION"),
        "notes": field("NOTES"),
        "images": images,
        "body": body.strip(),
    }


def review(meta: dict, body: str, cfg: dict) -> dict:
    """Returns {"verdict", "reason", "notes", "meta", "body"} with fixes applied."""
    images = meta.get("images") or []
    slugs = ", ".join(p["slug"] for p in cfg.get("products", []))
    image_lines = "".join(f"IMAGE {i}: keep | <alt text>  OR  IMAGE {i}: remove | <reason>\n"
                          for i in range(1, len(images) + 1))
    prompt = PROMPT.format(keyword=meta.get("keyword", ""), slugs=slugs, n_images=len(images),
                           image_lines=image_lines, title=meta["title"],
                           desc=meta.get("description", ""), body=body)
    try:
        if DRY_RUN:
            raw = _fake(meta, body, images)
        else:
            content = [{"type": "text", "text": prompt}] + _image_blocks(images)
            raw = _call(cfg.get("review_model", cfg["model"]), content, int(cfg.get("review_searches", 6)))
        r = parse(raw, len(images))
    except Exception as e:
        return {"verdict": "reject", "reason": f"review failed: {e}", "notes": "", "meta": meta, "body": body}

    new_meta = dict(meta)
    new_body = r["body"] or body
    # Guards: never lose affiliate links or most of the article in review.
    old_links = set(re.findall(r"\(aff:([a-z0-9-]+)\)", body))
    if len(new_body.split()) < 0.6 * len(body.split()):
        new_body = body
        r["notes"] += " (review shortened the article too much; kept the edited draft)"
    elif old_links - set(re.findall(r"\(aff:([a-z0-9-]+)\)", new_body)) and \
            not re.findall(r"\(aff:", new_body):
        new_body = body
        r["notes"] += " (review dropped all affiliate links; kept the edited draft)"
    if r["title"]:
        new_meta["title"] = r["title"]
    if r["description"]:
        new_meta["description"] = r["description"]
    kept = []
    for i, img in enumerate(images, 1):
        action, text = r["images"].get(i, ("remove", "no decision from reviewer"))
        if action == "keep":
            img = dict(img)
            if text and not text.startswith("<"):
                img["alt"] = text
            kept.append(img)
        else:
            (ROOT / "static" / img["file"]).unlink(missing_ok=True)
    new_meta["images"] = kept
    return {"verdict": r["verdict"], "reason": r["reason"], "notes": r["notes"],
            "meta": new_meta, "body": new_body}


PHOTO_PROMPT = """You are the photo editor of Fairway Finds, a golf gear and golf travel website.
The article is titled "{title}". {n} candidate photo(s) are attached in order (Photo 1, Photo 2...).
Keep a photo only if it is clearly golf-related, suits this article, is good quality, does not
prominently show an identifiable person's face, and does not prominently show a brand name or logo.
For kept photos, write alt text (under 15 words) that plainly describes what the photo shows.

Reply with exactly one line per photo and nothing else:
{lines}"""


def review_photos(meta: dict, cfg: dict) -> list:
    """Vision-only check for photos added to an already-published article.
    Returns the kept images (with new alt text) and deletes the rest. Never raises."""
    images = meta.get("images") or []
    if not images:
        return []
    lines = "".join(f"IMAGE {i}: keep | <alt text>  OR  IMAGE {i}: remove | <reason>\n"
                    for i in range(1, len(images) + 1))
    try:
        if DRY_RUN:
            raw = "".join(f"IMAGE {i}: keep | Test photo alt\n" for i in range(1, len(images) + 1))
        else:
            import anthropic
            content = [{"type": "text", "text": PHOTO_PROMPT.format(
                title=meta.get("title", ""), n=len(images), lines=lines)}] + _image_blocks(images)
            msg = anthropic.Anthropic().messages.create(
                model=cfg.get("review_model", cfg["model"]), max_tokens=800,
                messages=[{"role": "user", "content": content}])
            raw = "".join(b.text for b in msg.content if b.type == "text")
        decisions = {}
        for m in re.finditer(r"^IMAGE (\d+):\s*(keep|remove)\s*\|?\s*(.*)$", raw, re.M | re.I):
            decisions[int(m.group(1))] = (m.group(2).lower(), m.group(3).strip())
    except Exception as e:
        print(f"Photo review failed: {e}")
        decisions = {}
    kept = []
    for i, img in enumerate(images, 1):
        action, text = decisions.get(i, ("remove", ""))
        if action == "keep":
            img = dict(img)
            if text and not text.startswith("<"):
                img["alt"] = text
            kept.append(img)
        else:
            (ROOT / "static" / img["file"]).unlink(missing_ok=True)
    return kept
