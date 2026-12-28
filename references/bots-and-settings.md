# Bots, firewalls and page settings

Read this file when check 5 says "fix" or "confirm", or when telling the user where to change a setting.

Last verified: 28 December 2026, against the official pages linked below. Menus and bot names change, so look at the linked page before giving click-by-click steps if this date is more than about three months old.

## Which bot does what

| Name in robots.txt | What it controls | Does it affect citations? |
|---|---|---|
| Googlebot | Google Search, AI Overviews, AI Mode | Yes |
| OAI-SearchBot | ChatGPT search answers | Yes. Opted-out sites can still appear as plain links. Changes take about 24 hours |
| Bingbot | Bing and Copilot | Yes, for those |
| PerplexityBot, Claude-SearchBot | Perplexity search, Claude search | Yes, for those |
| ChatGPT-User | A page fetched because a person asked | robots.txt may not apply |
| Google-Extended | Training and grounding for Google's other AI products, such as the Gemini app | Not AI Overviews or AI Mode. It can limit the Gemini app |
| GPTBot, ClaudeBot, CCBot | Training | No |

Sources: https://developers.openai.com/api/docs/bots, https://developers.google.com/crawling/docs/google-extended

## When the script says "confirm" for a bot

The script sends one request using the bot's name. Real bots are recognised by IP address, so a firewall that refuses the script may be doing its job. Prove it before calling the bot blocked:

- **Googlebot:** Google Search Console, URL Inspection, Test live URL. If Google can fetch the page, it is not blocked.
- **OAI-SearchBot:** look for that name in the server log or, on Cloudflare, in Security Events or AI Crawl Control. Refused requests from the real bot settle it. No visits at all does not prove a block.

### If the user's Cloudflare is connected

Two read-only lookups answer it properly. Both worked on a Free plan on 28 December 2026.

1. **Settings:** `GET /zones/{zone_id}/bot_management`. `ai_search`, `ai_bots_protection` and `fight_mode` set to disabled or false mean nothing there is blocking search bots. Check custom firewall rules as well: `GET /zones/{zone_id}/rulesets/phases/http_request_firewall_custom/entrypoint`, where a 404 means there are none.
2. **Real visits:** GraphQL `httpRequestsAdaptiveGroups` on the zone, filtered with `userAgent_like: "%bot%"`, with the dimensions `userAgent`, `verifiedBotCategory` and `edgeResponseStatus`. Ask for one day at a time and add up the week.

Count only rows where `verifiedBotCategory` is filled in, because anyone can use a bot's name. Status 200, 301 or 304 means it was let in; 403, 429 or 503 means it was refused. The counts are sampled, so say "about". Then run the script with `--firewall open` or `--firewall blocked`.

## Where blocks are switched off

- **robots.txt:** remove or change the exact rule the script printed in `robots_rule`.
- **Cloudflare:** Security, Settings, filter by Bot traffic, then "AI Crawler and Agent access policies". Set **Search** to Allow. Training can stay blocked without affecting search. Older accounts may still show a single "Block AI bots" switch, which has covered OAI-SearchBot as well. https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots
- **Hosting firewall or security plugin:** ask the host to allow OAI-SearchBot by its published addresses, https://openai.com/searchbot.json

Only change these on a site the user owns or manages, and let them make the change.

## Settings that keep a page out of Google's AI answers

A page must be indexed and allowed to show a snippet before Google can use it in AI Overviews or AI Mode. https://developers.google.com/search/docs/appearance/ai-features

| Setting | Effect |
|---|---|
| `noindex` | Out of Google completely |
| `nosnippet` or `max-snippet:0` | Cannot be used in AI answers |
| A very low `max-snippet` | Limits how much can be used |
| `data-nosnippet` on a block | That block is left out |
| Canonical tag pointing elsewhere | Google normally shows the other page |

**Not visible from outside:** Search Console has a "Search generative AI" control in its settings. If the site is set to exclude its content, no page can appear in AI Overviews or AI Mode, whatever this audit says. Ask the owner to check it. https://developers.google.com/search/docs/fundamentals/gen-ai-controls
