# Affiliate Content Bot

A bot that runs 24/7 for free on GitHub. Every day it:

1. Picks the next keyword from `keywords.csv` (and brainstorms 20 more when the list runs low)
2. Writes an SEO article with Claude, linking only the affiliate products you list
3. Adds it to a **drafts pull request** for you to review
4. When you merge, the site rebuilds and goes live on GitHub Pages

**Your weekly job (~1–2 hrs):** read the drafts PR, fix anything wrong, add a real photo or personal tip where you can, and merge.

**Costs:** GitHub Actions and Pages are free for public repos. The only running cost is Anthropic API usage for about 30 articles a month. A custom domain (~$10–15/year) is optional but recommended.

---

## Setup (about 30 minutes)

1. **Pick your niche.** Choose a topic where people buy things and you know a bit. Edit `config.yaml`: `site_name`, `tagline`, `niche`, `audience`, and replace the starter keywords in `keywords.csv`.
2. **Join affiliate programs** (Amazon Associates, Impact, ShareASale, PartnerStack, or brands' own programs). Put each product's link in `config.yaml → products`. The bot will never invent links.
3. **Create a GitHub repo** (public, so Actions and Pages are free) and upload this folder. The `.github` folder must be included; some file pickers hide it.
4. **Add your API key:** get one at console.anthropic.com → in the repo, go to *Settings → Secrets and variables → Actions → New repository secret* → name `ANTHROPIC_API_KEY`. Set a monthly spend limit in the Anthropic console.
5. **Let the bot open PRs:** *Settings → Actions → General → Workflow permissions* → choose "Read and write" and tick **"Allow GitHub Actions to create and approve pull requests"**.
6. **Turn on Pages:** *Settings → Pages → Source: GitHub Actions*.
7. **Set `base_url`** in `config.yaml` to `https://<username>.github.io/<repo-name>/` (or your custom domain).
8. **Test it:** *Actions → Write articles → Run workflow*. A PR called "Article drafts to review" should appear within a few minutes.
9. **Submit the site to Google Search Console** and add `sitemap.xml` so you get indexed.

From then on it runs daily at 06:17 UAE time without you doing anything.

## Options

- **More articles:** raise `articles_per_run`. Quality matters more than quantity.
- **Cheaper:** set `model: "claude-haiku-5-5"`.
- **Skip review (not recommended):** add a repo *variable* (not a secret) `AUTO_PUBLISH` = `true`.
- **Change schedule:** edit the `cron` line in `.github/workflows/write-articles.yml` (UTC).
- **Failed keywords** get marked `failed` in `keywords.csv`. Set them back to `pending` to retry.

## Local test (no API calls)

```bash
pip install -r requirements.txt
DRY_RUN=1 python bot/generate.py
BASE_URL=http://localhost:8000/ python bot/build.py
cd public && python -m http.server 8000
```

## Honest expectations

- New sites usually get little search traffic for 3–9 months. Income tends to arrive slowly, and some niches never take off.
- Google demotes mass-produced, unhelpful AI content. Your edits, real experience, photos and the review step are what make this a site rather than spam.
- Keep the affiliate disclosure visible. Programs like Amazon require it, and so do consumer-protection rules in many countries.
- Check whether your country needs a licence or permit for online or affiliate income.
