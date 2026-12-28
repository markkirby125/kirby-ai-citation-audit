# Kirby AI Citation Audit

Checks a web page against what separated AI-cited pages from left-out ones in AI Ranking's study "AI Cited Pages 2026": https://airankingskool.com/research/ai-cited-pages/

Original skill by AI Ranking, MIT licence (see LICENSE). This is a modified version.

## What it checks

1. **Money page.** Is it the kind of page that wins AI clicks and customers?
2. **Fresh.** When was it really last updated?
3. **Fast.** How quickly does the server answer?
4. **Specific.** Are there real prices, areas, timescales and results?
5. **Bots let in.** Are Googlebot and ChatGPT's search bot allowed, and is Google allowed to use the page?

## Install

- **claude.ai and the Claude apps:** upload the skill file where you manage your skills. If the upload box only accepts `.zip`, rename `ai-citation-audit.skill` to `ai-citation-audit.zip`; it is the same format. Code execution must be switched on.
- **Claude Code / local agents:** clone or unzip into `~/.claude/skills/kirby-ai-citation-audit/` (or symlink into your agent skills directory), then `pip install beautifulsoup4`.

## Use

> Run the AI Citation Audit on https://yoursite.com/your-service-page/

Claude's own sandbox usually cannot open other websites. Add your domain to the allowed network list (Settings > Capabilities on claude.ai, paid plans) and start a new chat, attach the page saved as HTML when Claude asks for it, or connect the repo that holds the site.

## Changed from the original

- Works from a saved page when the site can't be reached, and says "not tested" instead of guessing.
- Up to ten pages in one run, with a side-by-side table.
- Checks noindex, nosnippet, canonical tags and the sitemap date.
- Reads UK phone numbers and UK dates correctly, and ignores dates that belong to reviews or other posts.
- Treats a refused bot request as "confirm", because real bots are recognised by IP address.
- Uses the site's own repo and Cloudflare when they are connected, read-only, so the page may not need saving by hand.
- Leaves step numbers out of the fact count and shows how many facts are only example data.
- Advice brought into line with the study: a visible date is no longer sold as a fix.
