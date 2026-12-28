# What the study found, and how far to trust it

Source: AI Ranking, "AI Cited Pages 2026", https://airankingskool.com/research/ai-cited-pages/
Read against the page on 28 December 2026. If the page has changed, the page wins.

Read this file when the user asks why a check matters, disputes a benchmark, or wants the limits spelled out.

## How it was done
- 2,500 US English searches, 24 industries, 10,500 AI answers, captured 18 December 2026.
- 434 matched pairs: two pages in Google's top 5 for the same search, one cited by AI, one not.
- Clicks: Search Console for 17 small business sites, 1 to 16 December 2026. Conversions: Google Analytics for 9 sites, June to November 2026.
- The page does not define how "days since update", server response or "facts and numbers" were measured. This skill's script uses its own close equivalent, so small gaps from the benchmark mean nothing.

## The five checks

| Check | Cited | Left out | Strength |
|---|---|---|---|
| Fresh (days since update) | 193 | 358 | Strongest: p=0.0019, 310 pairs with dates |
| Fast (server response) | 764 ms | 878 ms | Good: p=0.0069 |
| Specific (facts per 100 words) | 1.42 | 1.32 | Weak: p=0.046 in pairs, and no longer significant (p=0.21) once ranking position and other factors are controlled. Pages Gemini cites: 2.32 |
| Money page | - | - | About clicks and customers, **not** citation. See below |
| Bots let in | - | - | Common sense and platform rules, not a study result. The study reports no firewall findings |

Each benchmark is a median. Half of the cited pages are on the "wrong" side of it, so just missing one is not a fault.

## Page type: clicks are not citations

Clicks and customers from AI, small business sites:

| Page type | AI impressions | AI clicks |
|---|---|---|
| Service / location | 110,739 | 1,520 |
| Product | 43,431 | 382 |
| How-to guide | 13,932 | 75 |
| Homepage | 3,736 | 53 |
| Best-of | 479 | 0 |
| Comparison | 292 | 0 |
| Pricing page or cost guide | 59 | 0 |
| Definition / FAQ | 50 | 0 |

The zeros come from tiny samples. Service and location pages turned 1.87% of AI visitors into customers against 0.41% for organic visitors. How-to guides turned 0%.

Chance of being **cited** in Google's AI Overview, for pages already in the top 5, compared with average: pricing 1.22x, comparison 1.10x, homepage 1.08x, how-to 1.08x, product 1.03x, service/location 1.00x, best-of 0.99x, definition 0.92x.

So a service page is the page worth having cited, but being a service page does not make it more likely to be cited.

## What made no measurable difference
- Word count: 1,605 against 1,604.5. For small business pairs the cited page was shorter: 1,028 against 1,237.
- Any schema: 85.3% of cited pages, 88.5% of left-out pages. FAQ schema: 19.8% against 23.0%.
- Visible FAQ section: 66.4% against 66.6%.
- A direct answer in the first 60 words: 25.6% against 28.8%.
- A **visible** published or updated date: 22.1% against 27.4%. Being updated matters; printing the date did not.
- llms.txt: 57.4% against 52.1%, not significant.
- Named author: cited pages had one less often (42.4% against 50.0%).

## Useful context
- Google's AI Overview left out the number 1 page 57% of the time. AI Mode, Gemini and ChatGPT left it out 97% to 99% of the time.
- 99.2% of ChatGPT's citations were outside Google's top 10 for the same search.
- For searches naming a city, small business pages in the top 5 were cited 37.2% of the time against 27.0% for major publishers.
- Blocking Google-Extended was found on 12.3% of pages cited in AI Overviews, so it did not stop those citations.

## Limits to pass on
- Associations, not proof that a change earns citations.
- US English only. For UK or other sites, treat the numbers as a guide.
- One snapshot. AI answers vary by day and by person.
- Click and conversion data comes from a small, self-selected group of sites.
