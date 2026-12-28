#!/usr/bin/env python3
"""AI Citation Audit: check pages against the AI Ranking "AI Cited Pages 2026" study.

Live (this computer can reach the site):
  python3 audit_page.py https://example.com/service/ [more URLs] [--out DIR]

Saved page (this computer cannot reach the site, for example Claude's own sandbox):
  python3 audit_page.py https://example.com/service/ --html page.html
        [--robots robots.txt] [--ttfb 640] [--lastmod 2026-05-01] [--firewall open] [--out DIR]

Options for both: --type "Service / location"   corrects the page-type guess.

Writes DIR/<host>/<slug>.json per page and prints a results table in Markdown.
A check that could not be measured says "not tested"; it is never guessed.

Exit codes: 0 done; 2 bad arguments or file; 3 this computer is not allowed to reach
the site (use the saved-page route); 4 the site itself refused, failed or was not found.
Needs: beautifulsoup4.
"""

from __future__ import annotations

import argparse
import email
import email.utils
import json
import re
import ssl
import statistics
import sys
import time
import urllib.error
import urllib.request
import zlib
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

try:
    from bs4 import BeautifulSoup, NavigableString
except ImportError:
    sys.exit("Install one library first: pip install beautifulsoup4")

# Study medians (434 matched pairs: same search, both in Google's top 5, one cited, one not).
# They are medians, not cliffs: half of the cited pages sit on the wrong side of each one.
STUDY = {
    "age_cited": 193, "age_left_out": 358,            # days since last update, p=0.0019
    "ttfb_cited": 764, "ttfb_left_out": 878,          # server response in ms, p=0.0069
    "density_cited": 1.42, "density_left_out": 1.32,  # facts and numbers per 100 words, p=0.046
}
MAX_PAGES = 10
THIN_WORDS = 80
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
LIVE_BOTS = {
    "Googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "OAI-SearchBot": BROWSER_UA + "; compatible; OAI-SearchBot/1.4; +https://openai.com/searchbot",
    "Bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
}
DECIDING_BOTS = ("Googlebot", "OAI-SearchBot")
ROBOTS_ONLY_BOTS = ("PerplexityBot", "Claude-SearchBot")
TRAINING_BOTS = ("GPTBot", "Google-Extended", "ClaudeBot", "CCBot")

MONEY_TYPES = ("Homepage", "Service / location", "Product / category", "Pricing")
SOFT_TYPES = ("How-to guide", "Blog post", "Cost article")
ZERO_TYPES = ("Comparison / best-of", "Definition")
OTHER_TYPE = "Other (check by hand)"
PAGE_TYPES = MONEY_TYPES + SOFT_TYPES + ZERO_TYPES + (OTHER_TYPE,)

WORDS = re.compile(r"\b\w+(?:['’\-]\w+)*\b", re.UNICODE)
MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
         r"aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?,?\s+"
YEAR = r"(?:19|20)\d{2}"
NTH = r"\d{1,2}(?:st|nd|rd|th)?"
DATE = (rf"(?:{YEAR}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]{YEAR}|"
        rf"{MONTH}\s+(?:{NTH},?\s+)?{YEAR}|{NTH}\s+(?:of\s+)?{MONTH},?\s+{YEAR})")
NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
PHONE = (r"\+44[\s.-]?(?:\(0\)[\s.-]?)?(?:\d[\s.-]?){9}\d\b|"               # +44 1344 288008
         r"\+\d{1,3}(?:[\s.-]?\(?\d\)?){7,11}\b|"                             # other international numbers
         r"\(?\b0\d{2,5}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}\b|"                 # 01344 288008, 020 7946 0958
         r"(?:\b1[\s.-])?\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")             # US numbers
TOKENS = re.compile(
    rf"(?P<prices>(?:US\s*)?[$£€]\s*{NUMBER}(?:[kKmM]\b)?)|"
    rf"(?P<ignore>{PHONE}|"
    r"\b(?:sku|isbn|id|order number|copyright|(?:vat|company|registration)\s+(?:no|number|reg))[.\s:#-]+[a-z]{0,2}\d[\w.-]*|"
    rf"©\s*\d{{4}}|\b\d{{7,}}\b)|"
    rf"(?P<dates>\b(?:{DATE}|{YEAR}(?![.%]\d|%))\b)|"
    rf"(?P<numbers>(?<![\w#]){NUMBER}(?:\s*%|(?=\b)))",
    re.I,
)
UPDATED_LABEL = r"(?:last\s+)?(?:updated?|modified|reviewed|revised)|(?:correct|accurate)\s+as\s+(?:of|at)"
PUBLISHED_LABEL = r"(?:first\s+)?(?:published|posted|written)"
LABELLED_DATE = re.compile(
    rf"\b(?:(?P<mod>{UPDATED_LABEL})|(?P<pub>{PUBLISHED_LABEL}))\s*(?:on|at|in)?\s*[:\-–]?\s*(?:{DAY})?(?P<date>{DATE})", re.I)
NOT_THIS_PAGE = re.compile(
    r"\b(comments?|reviews?|testimonials?|related|recent|latest|teasers?|cards?|carousel|archive|feed|listing|"
    r"events?|post-?list|post-?grid|blog-?list|news-?list)\b", re.I)
CONSENT = re.compile(r"cookie|consent|gdpr|onetrust|cmplz", re.I)
SKIP_SCHEMA_TYPES = {"review", "comment", "usercomments", "answer", "question", "event", "offer", "videoobject",
                     "imageobject", "claimreview", "jobposting"}
SKIP_SCHEMA_KEYS = {"review", "reviews", "comment", "itemListElement", "blogPost", "blogPosts", "hasPart", "mentions",
                    "citation", "isPartOf", "isBasedOn", "subjectOf", "event", "video", "image"}
CHALLENGE = re.compile(r"just a moment|attention required|client challenge|verify(?:ing)? (?:that )?you are (?:a )?human|"
                       r"checking your browser|are you a robot|captcha|access denied|"
                       r"enable javascript(?: and cookies)? to (?:proceed|continue)|security (?:check|verification)", re.I)


EXAMPLE_LABEL = re.compile(r"^\s*(?:example|sample|demo)\b(?!\s+of\b)[^\n]{0,45}$", re.I)


class CannotReach(Exception):
    """This computer is not allowed to reach the site (sandbox or network policy)."""


class SiteProblem(Exception):
    """The site answered with a refusal, an error or nothing usable."""


# ---------------------------------------------------------------- fetching

def make_context():
    """System trust first (a sandbox proxy adds its certificate there), certifi as an extra."""
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except (ImportError, OSError, ssl.SSLError):
        pass
    return ctx


CTX = make_context()


class Reply:
    def __init__(self, url, status=0, ms=None, body=b"", headers=None, error=""):
        self.url, self.status, self.ms, self.body, self.error = url, status, ms, body, error
        self.headers = headers

    def header(self, name):
        """The header's value; repeated headers come back one per line."""
        values = self.headers.get_all(name) if self.headers is not None else None
        return "\n".join(values) if values else None


def unpack(body, encoding):
    try:
        if body[:2] == b"\x1f\x8b":
            return zlib.decompressobj(31).decompress(body)
        if (encoding or "").lower() == "deflate":
            return zlib.decompressobj().decompress(body)
    except zlib.error:
        pass
    return body


def fetch(url, ua=BROWSER_UA, limit=3 * 1024 * 1024):
    if urlsplit(url).scheme.lower() not in ("http", "https"):
        return Reply(url, error="not a web address")
    req = urllib.request.Request(url, headers={
        "User-Agent": ua, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9", "Accept-Encoding": "identity"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
            ms = round((time.monotonic() - start) * 1000)
            return Reply(r.geturl(), r.status, ms, unpack(r.read(limit), r.headers.get("Content-Encoding")), r.headers)
    except urllib.error.HTTPError as e:
        ms = round((time.monotonic() - start) * 1000)
        try:
            body = unpack(e.read(65536), e.headers.get("Content-Encoding"))
        except Exception:  # noqa: BLE001
            body = b""
        if e.headers.get("x-deny-reason") or re.search(rb"host_not_allowed|not in allowlist|egress", body[:500], re.I):
            raise CannotReach(f"the network proxy refused {urlsplit(url).hostname}") from None
        return Reply(e.geturl() or url, e.code, ms, body, e.headers)
    except Exception as e:  # noqa: BLE001
        text = str(e)
        if re.search(r"tunnel connection failed|agent proxy|host_not_allowed|network is unreachable|"
                     r"temporary failure in name resolution|no route to host", text, re.I):
            raise CannotReach(text) from None
        return Reply(url, error=text)


# ---------------------------------------------------------------- robots.txt (RFC 9309)

class Robots:
    """Longest match wins, Allow wins a tie, * and $ work. Python's own parser varies by version."""

    def __init__(self, text=""):
        self.groups, self.sitemaps = [], []
        group, closed = None, True
        for line in text.lstrip("\ufeff").splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if closed:
                    group, closed = {"agents": set(), "rules": []}, False
                    self.groups.append(group)
                group["agents"].add(value.split("/")[0].strip().lower())
            elif key in ("allow", "disallow") and group is not None:
                closed = True
                if value:
                    group["rules"].append((key == "allow", value))
            elif key == "sitemap":
                self.sitemaps.append(value)

    def check(self, bot, url):
        """Return (allowed, the rule that decided it)."""
        name = bot.lower()
        rules = [r for g in self.groups if name in g["agents"] for r in g["rules"]]
        who = bot
        if not any(name in g["agents"] for g in self.groups):
            rules, who = [r for g in self.groups if "*" in g["agents"] for r in g["rules"]], "*"
        parts = urlsplit(url)
        path = unquote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        best = None
        for allow, pattern in rules:
            pat = unquote(pattern)
            end = pat.endswith("$")
            regex = ".*".join(re.escape(p) for p in (pat[:-1] if end else pat).split("*")) + ("$" if end else "")
            if re.match(regex, path) and (best is None or (len(pat), allow) > (len(best[1]), best[0])):
                best = (allow, pat)
        if best is None:
            return True, "no rule matches"
        return best[0], f"User-agent: {who} -> {'Allow' if best[0] else 'Disallow'}: {best[1]}"


# ---------------------------------------------------------------- reading the page

def text_of(tag):
    return " ".join(tag.stripped_strings) if tag else ""


def count_words(text):
    return len(WORDS.findall(text))


def attrs_text(tag):
    return (" ".join(tag.get("class") or []) + " " + (tag.get("id") or "")).replace("_", "-")


def about_something_else(tag):
    """True inside menus, comments, reviews and lists of other posts."""
    return any(p.name in ("nav", "footer", "aside") or NOT_THIS_PAGE.search(attrs_text(p))
               for p in [tag, *tag.parents] if p.attrs is not None and p.name not in ("html", "body", "[document]"))


def soup_of(body, content_type=""):
    m = re.search(r"charset=[\"']?([\w-]+)", content_type or "", re.I)
    return BeautifulSoup(body, "html.parser", from_encoding=m.group(1) if m else None)


def clean_soup(soup):
    """A copy without code and consent banners."""
    copy = BeautifulSoup(str(soup), "html.parser")
    for tag in copy(["script", "style", "noscript", "svg", "template"]):
        tag.decompose()
    for tag in [t for t in copy.find_all(["div", "section", "aside", "dialog"]) if t.attrs and CONSENT.search(attrs_text(t))]:
        if not tag.decomposed and not tag.find("h1"):
            tag.decompose()
    return copy


def is_challenge(soup, words, mitigated=None):
    """A 'prove you are human' page can arrive with status 200, so look at what it says."""
    return bool(mitigated or (words < 150 and CHALLENGE.search(text_of(soup)[:600])))


def main_part(copy):
    """The main content: <main>, else an <article> that holds most of the page, else the body."""
    body = copy.body or copy
    main = copy.find("main") or copy.find(attrs={"role": "main"})
    if main is None:
        articles = copy.find_all("article")
        biggest = max(articles, key=lambda a: count_words(text_of(a)), default=None)
        if biggest is not None and count_words(text_of(biggest)) >= 0.5 * count_words(text_of(body)):
            main = biggest
    part = BeautifulSoup(str(main or body), "html.parser")
    for tag in part(["nav", "footer", "aside", "form"]):
        tag.decompose()
    for tag in part("header"):
        if not tag.decomposed and not tag.find("h1"):   # a hero <header> with the H1 is content
            tag.decompose()
    return part


def drop_step_numbers(part):
    """Remove the bare 1, 2, 3 that number a list of steps. They are layout, not facts."""
    run = []
    for node in part.find_all(string=re.compile(r"^\s*\d{1,2}[.)]?\s*$")):
        number = int(re.search(r"\d+", node)[0])
        if number == len(run) + 1:
            run.append(node)
        elif number == 1:
            run = strike(run) or [node]
    strike(run)


def strike(run):
    """Take a finished 1, 2, 3 run out of the page. A lone 1 is left alone."""
    if len(run) > 1:
        for node in run:
            node.extract()
    return []


def without_examples(part):
    """A copy with blocks labelled 'Example ...' or 'Sample ...' taken out, or None if there are none."""
    copy, found = BeautifulSoup(str(part), "html.parser"), False
    for node in copy.find_all(string=EXAMPLE_LABEL):
        block = None
        for tag in node.parents:
            if tag.name in ("main", "article", "section", "body", "[document]") or tag.find(["h1", "h2"]) or count_words(text_of(tag)) > 150:
                break
            block = tag
        if block is not None and count_words(text_of(block)) > 5:
            block.extract()
            found = True
    return copy if found else None


def read_schema(soup):
    """All JSON-LD types, plus dates that describe this page (not its reviews, comments or listed posts)."""
    types, dates = set(), []

    def walk(o, skip=False):
        if isinstance(o, list):
            for item in o:
                walk(item, skip)
        elif isinstance(o, dict):
            t = o.get("@type")
            names = [v for v in (t if isinstance(t, list) else [t]) if isinstance(v, str)]
            types.update(names)
            skip = skip or any(n.lower() in SKIP_SCHEMA_TYPES for n in names)
            if not skip:
                for key, kind in (("datePublished", "published"), ("dateModified", "modified")):
                    if isinstance(o.get(key), str):
                        dates.append((kind, "schema", o[key]))
            for key, v in o.items():
                walk(v, skip or key in SKIP_SCHEMA_KEYS)

    for s in soup.find_all("script", type=re.compile(r"ld\+json", re.I)):
        try:
            walk(json.loads(s.string or s.get_text() or "{}"))
        except (json.JSONDecodeError, TypeError, RecursionError):
            continue
    return sorted(types), dates


def parse_day(raw, day_first=True):
    """Return (date, ambiguous). Handles ISO, 12/03/2026, 12th March 2026, March 12 2026 and March 2026."""
    raw = " ".join(str(raw or "").split())[:100]
    try:
        m = re.search(rf"({YEAR})[-/.](\d{{1,2}})[-/.](\d{{1,2}})", raw)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])), False
        m = re.search(rf"(\d{{1,2}})[-/.](\d{{1,2}})[-/.]({YEAR})", raw)
        if m:
            a, b, y = int(m[1]), int(m[2]), int(m[3])
            if a > 12 or b > 12:
                return (date(y, b, a) if a > 12 else date(y, a, b)), False
            return (date(y, b, a) if day_first else date(y, a, b)), a != b
        m = re.search(rf"({NTH})\s+(?:of\s+)?({MONTH}),?\s+({YEAR})", raw, re.I)
        if m:
            return date(int(m[3]), MONTHS[m[2][:3].lower()], int(re.match(r"\d+", m[1])[0])), False
        m = re.search(rf"({MONTH})\s+(?:({NTH}),?\s+)?({YEAR})", raw, re.I)
        if m:
            return date(int(m[3]), MONTHS[m[1][:3].lower()], int(re.match(r"\d+", m[2])[0]) if m[2] else 1), False
    except ValueError:
        pass
    return None, False


def is_day_first(soup, url):
    lang = ((soup.html.get("lang") if soup.html else "") or "").lower()
    if lang.startswith("en-us"):
        return False
    if lang.startswith("en-") or (lang and not lang.startswith("en")):
        return True
    host = (urlsplit(url).hostname or "")
    return bool(re.search(r"\.(uk|ie|au|nz|in|za|eu|de|fr|es|it|nl)$", host))


def read_freshness(soup, clean, schema_dates, url, today):
    found, ignored, used_text = list(schema_dates), 0, set()
    for node in clean.find_all(string=re.compile(UPDATED_LABEL + "|" + PUBLISHED_LABEL, re.I)):
        holder = node.parent
        for _ in range(2):      # the label and its date often sit in neighbouring tags
            if LABELLED_DATE.search(text_of(holder)) or holder.parent is None or len(text_of(holder.parent)) > 400:
                break
            holder = holder.parent
        if id(holder) in used_text:
            continue
        used_text.add(id(holder))
        for m in LABELLED_DATE.finditer(text_of(holder)):
            if about_something_else(holder):
                ignored += 1
            else:
                found.append(("modified" if m["mod"] else "published", "visible", m["date"]))
    path = urlsplit(url).path.lower() + "/"
    article_page, plain = bool(re.search(r"/(blog|news|articles?|insights)/", path)), []
    for t in clean.find_all("time"):
        before = t.previous_sibling if isinstance(t.previous_sibling, NavigableString) else ""
        label = " ".join((" ".join(t.get("class") or []), t.get("itemprop") or "", str(before)[-40:], text_of(t))).lower()
        raw = t.get("datetime") or text_of(t)
        if about_something_else(t):
            ignored += 1
        elif re.search(r"modif|updat|review|revis", label):
            found.append(("modified", "visible", raw))
        elif re.search(r"publish|posted|written", label) or article_page:
            found.append(("published", "visible", raw))
        else:
            plain.append(raw)
    if len({str(raw)[:10] for raw in plain}) == 1 and path.strip("/"):
        found.append(("published", "visible", plain[0]))    # one unlabelled date on an inner page is the page's own
    else:
        ignored += len(plain)                               # several are usually a list of other things
    for tag in soup.find_all("meta", content=True):
        name = (tag.get("property") or tag.get("name") or tag.get("itemprop") or "").lower()
        if name in ("date", "datepublished", "article:published_time", "pubdate", "publishdate", "dc.date", "date_published"):
            found.append(("published", "meta", tag["content"]))
        if name in ("datemodified", "article:modified_time", "og:updated_time", "last-modified", "date_modified"):
            found.append(("modified", "meta", tag["content"]))
    day_first, days, unclear = is_day_first(soup, url), {"published": [], "modified": []}, False
    for kind, source, raw in found:
        day, ambiguous = parse_day(raw, day_first)
        if day and day <= today:
            days[kind].append((day, source, str(raw)[:60]))
            unclear = unclear or ambiguous
    mod = max(days["modified"], default=None)
    pub = max(days["published"], default=None)
    used = max((d for d in (mod, pub) if d), default=None)
    return {
        "modified": mod[0].isoformat() if mod else None,
        "published": pub[0].isoformat() if pub else None,
        "visible_updated_date": any(s == "visible" for _, s, _ in days["modified"]),
        "date_used": used[0].isoformat() if used else None,
        "date_source": used[1] if used else None,
        "date_as_written": used[2] if used else None,
        "day_month_order_unclear": unclear,
        "dates_ignored_as_not_this_page": ignored,
        "age_days": (today - used[0]).days if used else None,
    }


def read_specificity(text, today):
    counts, facts, old_years = Counter(), {}, []
    for m in TOKENS.finditer(text):
        kind = m.lastgroup
        if kind == "ignore":
            continue
        counts[kind] += 1
        context = " ".join(text[max(0, m.start() - 35):m.end() + 35].split())
        facts.setdefault(m.group(0).strip().lower(), {"fact": m.group(0).strip(), "kind": kind, "context": context})
        year = re.search(YEAR, m.group(0)) if kind == "dates" else None
        if year and today.year - 6 <= int(year[0]) < today.year and len(old_years) < 6:
            old_years.append(context)
    words = count_words(text)
    total = sum(counts.values())
    return {
        "prices": counts["prices"], "dates": counts["dates"], "numbers": counts["numbers"],
        "words": words, "unique_facts": len(facts),
        "density_per_100_words": round(100 * total / words, 2) if words else None,
        "facts_found": list(facts.values())[:40],
        "older_years_mentioned": old_years,
    }


def read_eligibility(soup, x_robots, url):
    """Settings that keep a page out of Google and its AI features whatever else is right."""
    rules = {}
    for tag in soup.find_all("meta", content=True):
        name = (tag.get("name") or "").lower()
        if name in ("robots", "googlebot", "bingbot", "oai-searchbot"):
            rules.setdefault(name, []).append(tag["content"].lower())
    google = ", ".join(rules.get("robots", []) + rules.get("googlebot", []))
    for piece in re.split(r"\n|,\s*(?=[\w-]+:\s*(?:no|max|all|index))", (x_robots or "").lower()):
        m = re.match(r"\s*([\w-]+):\s*(?!-?\d)(.*)", piece)
        if m and not m[1].startswith(("max-", "unavailable")):
            google += ", " + m[2] if m[1] == "googlebot" else ""
        else:
            google += ", " + piece
    snippet = re.search(r"max-snippet:\s*(-?\d+)", google)
    link = soup.find("link", rel=lambda r: r and "canonical" in (r if isinstance(r, list) else [r]))
    canonical = urljoin(url, link["href"].strip()) if link and link.get("href") else None

    def norm(u):
        p = urlsplit(u)
        return (p.netloc.lower(), unquote(p.path).rstrip("/") or "/", p.query)

    return {
        "noindex": bool(re.search(r"\b(noindex|none)\b", google)),
        "nosnippet": "nosnippet" in google or bool(snippet and int(snippet[1]) == 0),
        "max_snippet": int(snippet[1]) if snippet else None,
        "data_nosnippet_blocks": len(soup.find_all(attrs={"data-nosnippet": True})),
        "robots_meta": rules, "x_robots_tag": x_robots,
        "canonical": canonical,
        "canonical_points_elsewhere": bool(canonical and norm(canonical) != norm(url)),
    }


def guess_type(url, soup, schema_types):
    """Return (type, why). A guess: the skill tells Claude to confirm it by reading the page."""
    path = urlsplit(url).path.lower().strip("/")
    title, h1 = text_of(soup.title).lower(), text_of(soup.find("h1")).lower()
    schema = {t.lower() for t in schema_types}

    def in_path(pattern):
        return re.search(rf"(?:^|[/_-])(?:{pattern})(?:[/_.-]|$)", path)

    if re.fullmatch(r"(?:[a-z]{2}(?:-[a-z]{2})?)?/?(?:index\.\w+|home)?", path):
        return "Homepage", "URL"
    if in_path(r"about(?:-us)?|contact(?:-us)?|privacy(?:-policy)?|terms|cookies?|careers|team"):
        return OTHER_TYPE, "about, contact or legal page"
    if in_path(r"how-much|cost-of|average-cost|costs?-guide|price-guide") or re.match(r"how much", h1 or title):
        return "Cost article", "URL or heading"
    if (in_path(r"vs|versus|alternatives?|compar(?:e|ed|ison)|top-?\d+|\d+-best|best-\d+") or
            re.search(r"\b(?:top|best)\s+\d+\b|\b\d+\s+(?:best|top)\b|\bvs\.?\s|\balternatives? to\b", title + " | " + h1)):
        return "Comparison / best-of", "URL or heading"
    if in_path(r"what-(?:is|are)|definition|meaning|glossary|faqs?") or re.match(r"what (?:is|are)\b", h1 or title):
        return "Definition", "URL or heading"
    if in_path(r"how-to|guides?|tutorials?|tips|ways-to") or re.match(r"how to\b", h1 or title):
        return "How-to guide", "URL or heading"
    if re.search(r"(?:^|/)(?:blog|news|articles?|insights|20\d\d)/", path + "/") or schema & {"blogposting", "newsarticle"}:
        return "Blog post", "URL or schema"
    if in_path(r"pricing|prices?|fees|rates|plans|costs?"):
        return "Pricing", "URL"
    if in_path(r"products?|shop|store|collections?|category") or "product" in schema:
        return "Product / category", "URL or schema"
    if re.search(r"servic|repair|install|clean|remov|plumb|roof|electric|solicitor|lawyer|dentist|clinic|near-me|"
                 r"support|maintenance|hire|emergency|survey|treatment|(?:^|[/-])(?:areas?|locations?)(?:[/-]|$)", path):
        return "Service / location", "URL"
    if schema & {"service", "professionalservice", "localbusiness", "homeandconstructionbusiness", "plumber",
                 "electrician", "roofingcontractor", "dentist", "legalservice"}:
        return "Service / location", "schema only, weak evidence"
    return OTHER_TYPE, "no clear signal"


# ---------------------------------------------------------------- sitemap

def sitemap_lastmod(url, origin, robots):
    """Find this page's <lastmod>. Looks at no more than 8 sitemap files."""
    want = (urlsplit(url).netloc.lower().removeprefix("www."), unquote(urlsplit(url).path).rstrip("/"))
    queue = list(dict.fromkeys(robots.sitemaps or [origin + p for p in ("/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml")]))
    seen, any_found = 0, False
    while queue and seen < 8:
        r = fetch(queue.pop(0), limit=10 * 1024 * 1024)
        seen += 1
        if r.status != 200 or not re.search(rb"<(urlset|sitemapindex)\b", r.body[:3000]):
            continue
        any_found = True
        xml = r.body.decode("utf-8", "replace")
        if "<sitemapindex" in xml[:3000]:
            children = [c.replace("&amp;", "&") for c in re.findall(r"<loc>\s*(.*?)\s*</loc>", xml)]
            queue += sorted(children, key=lambda c: not re.search(r"page|service|product", c))
            continue
        entries = [(m[1].replace("&amp;", "&"), m[0]) for m in
                   ((e, re.search(r"<loc>\s*(.*?)\s*</loc>", e).group(1)) for e in re.findall(r"<url>.*?</url>", xml, re.S)
                    if "<loc>" in e)]
        mods = [re.search(r"<lastmod>\s*(\d{4}-\d{2}-\d{2})", e) for _, e in entries]
        dated = [m[1] for m in mods if m]
        for (loc, _), m in zip(entries, mods):
            p = urlsplit(loc)
            if (p.netloc.lower().removeprefix("www."), unquote(p.path).rstrip("/")) == want:
                return {"in_sitemap": True, "lastmod": m[1] if m else None,
                        "every_page_has_the_same_date": len(dated) > 4 and len(set(dated)) == 1}
    return {"in_sitemap": False if any_found else None, "lastmod": None, "every_page_has_the_same_date": False}


# ---------------------------------------------------------------- scoring

def band(value, good, limit, lower_is_better=True):
    if value is None:
        return "not tested"
    if not lower_is_better:
        value, good, limit = -value, -good, -limit
    return "pass" if value <= good else "borderline" if value <= limit else "fix"


def score_money(page_type, why, prices):
    notes = []
    if page_type in MONEY_TYPES:
        result = "pass" if prices else "borderline"
        if not prices:
            notes.append("No price found in the main content.")
    elif page_type in SOFT_TYPES:
        result = "borderline"
        notes.append("Not a money page. This check is about clicks and customers, not about being cited.")
    elif page_type in ZERO_TYPES:
        result = "fix"
        notes.append("Not a money page: zero AI clicks in the study, on small numbers (best-of 479, comparison 292, "
                     "definition 50 AI impressions).")
    else:
        result = "confirm"
        notes.append("Page type unclear. Read the page, then run again with --type.")
    return {"result": result, "page_type": page_type, "type_based_on": why, "prices_on_page": prices, "notes": notes}


def score_fresh(fresh, site_map, today):
    notes, age = [], fresh["age_days"]
    if age is None and site_map.get("lastmod") and not site_map["every_page_has_the_same_date"]:
        day = date.fromisoformat(site_map["lastmod"])
        if day <= today:
            age = (today - day).days
            fresh = {**fresh, "age_days": age, "date_used": day.isoformat(), "date_source": "sitemap"}
    if age is None:
        result = "confirm"
        notes.append("No date found for this page. That does not mean it is old: ask when it was last updated.")
    else:
        result = band(age, STUDY["age_cited"], STUDY["age_left_out"])
        if age == 0:
            notes.append("The date is today. Check it is a real edit and not a date the site prints automatically.")
    if fresh["day_month_order_unclear"]:
        notes.append(f"Day and month could be swapped in '{fresh['date_as_written']}'. Read as {fresh['date_used']}.")
    if site_map.get("every_page_has_the_same_date"):
        notes.append("Every page in the sitemap has the same lastmod, so it says nothing about this page.")
    return {"result": result, **fresh, "sitemap": site_map, "notes": notes}


def score_specific(spec, body_words, js_shell):
    thin = body_words < THIN_WORDS
    notes = []
    if thin and js_shell:
        result = "fix"
        notes.append(f"Only {body_words} words in the HTML and it looks like a JavaScript app. Search bots that do not run "
                     "JavaScript may see an almost empty page.")
    elif thin:
        result = "fix"
        notes.append(f"Very short page: {body_words} words in the HTML.")
    else:
        result = band(spec["density_per_100_words"], STUDY["density_cited"], STUDY["density_left_out"], lower_is_better=False)
        examples = spec.get("in_example_blocks")
        if examples:
            other = band(examples["density_without_them"], STUDY["density_cited"], STUDY["density_left_out"], lower_is_better=False)
            notes.append(f"{examples['facts']} of the facts sit in blocks labelled as examples. Without them: "
                         f"{examples['density_without_them']} per 100 words ({other}). Real worked prices count; made-up demo data does not.")
    return {"result": result, "words_in_html": body_words, "empty_html_warning": thin and js_shell, **spec, "notes": notes}


def score_bots(live, robots_status, eligible, training, robots_only, words_seen):
    notes, result = [], "pass"
    tested = any(b["robots_allows"] is not None for b in live.values())
    unproven = [n for n in DECIDING_BOTS if live[n]["refused"]]
    if unproven:
        result = "confirm"
        notes.append(f"{', '.join(unproven)}: the site let a browser in but refused a request using this bot's name. Real bots "
                     "are recognised by IP address, so the firewall may only be rejecting an impostor. Confirm before saying it is blocked.")
    if robots_status is not None and (robots_status >= 500 or robots_status in (0, 429)):
        result = "confirm"
        notes.append(f"robots.txt did not load properly (status {robots_status}). Google can treat a server error there as "
                     "'do not crawl'. Test it again.")
    if eligible["canonical_points_elsewhere"]:
        result = "confirm"
        notes.append(f"The canonical tag points to another address ({eligible['canonical']}). Google will normally show that "
                     "page instead, so audit that one or correct the tag.")
    for n in DECIDING_BOTS:
        if live[n]["robots_allows"] is False:
            result = "fix"
            notes.append(f"{n} is blocked by robots.txt ({live[n]['robots_rule']}).")
    if eligible["noindex"]:
        result = "fix"
        notes.append("The page is set to noindex, so Google cannot show it in search or AI answers.")
    if eligible["nosnippet"]:
        result = "fix"
        notes.append("Snippets are switched off (nosnippet or max-snippet:0), which keeps the page out of Google's AI answers.")
    for n, seen in (words_seen or {}).items():
        if seen["bot"] < 0.5 * seen["browser"] and seen["browser"] >= THIN_WORDS:
            notes.append(f"{n} was served far less text than a browser ({seen['bot']} words against {seen['browser']}).")
        elif seen["bot"] >= THIN_WORDS > seen["browser"]:
            notes.append(f"{n} was served a fuller page than a browser ({seen['bot']} words), so the site seems to pre-render for bots.")
    if training.get("Google-Extended") is False:
        notes.append("Google-Extended is blocked. That does not affect AI Overviews or AI Mode, but it does limit Google's "
                     "other AI products, such as the Gemini app.")
    if result == "pass" and not tested:
        result = "not tested"
    return {"result": result, "robots_txt_status": robots_status, "live_search_bots": live, "other_search_bots_allowed": robots_only,
            "training_bots_allowed": training, "page_settings": eligible, "notes": notes}


# ---------------------------------------------------------------- one page

def analyse(url, body, content_type, x_robots, forced_type, today):
    soup = soup_of(body, content_type)
    clean = clean_soup(soup)
    part = main_part(clean)
    body_text = text_of(clean.body or clean)
    if count_words(text_of(part)) < THIN_WORDS <= count_words(body_text):
        part = BeautifulSoup(str(clean.body or clean), "html.parser")
    drop_step_numbers(part)
    text = text_of(part)
    spec, real = read_specificity(text, today), without_examples(part)
    if real is not None:
        rest = read_specificity(text_of(real), today)
        inside = sum(spec[k] - rest[k] for k in ("prices", "dates", "numbers"))
        if inside > 0:
            spec["in_example_blocks"] = {"facts": inside, "density_without_them": rest["density_per_100_words"]}
    types, schema_dates = read_schema(soup)
    page_type, why = (forced_type, "given with --type") if forced_type else guess_type(url, soup, types)
    js_shell = bool(soup.find(id=re.compile(r"^(root|app|__next|__nuxt|q-app|svelte)$"))) or (
        count_words(body_text) < 20 and bool(soup.find("script", src=True)))
    return {"soup": soup, "clean": clean, "text": text, "body_words": count_words(body_text), "schema": types,
            "schema_dates": schema_dates, "type": page_type, "why": why, "js_shell": js_shell,
            "eligible": read_eligibility(soup, x_robots, url), "spec": spec,
            "fresh": read_freshness(soup, clean, schema_dates, url, today)}


def assemble(url, page, speed, bots, site_map, llms, mode, today):
    return {
        "url": url, "checked": today.isoformat(), "mode": mode,
        "page_title": text_of(page["soup"].title), "h1": text_of(page["soup"].find("h1")),
        "checks": {
            "1_money_page": score_money(page["type"], page["why"], page["spec"]["prices"]),
            "2_fresh": score_fresh(page["fresh"], site_map, today),
            "3_fast": speed,
            "4_specific": score_specific(page["spec"], page["body_words"], page["js_shell"]),
            "5_bots_let_in": bots,
        },
        "no_difference_found": {
            "word_count": page["spec"]["words"], "schema_types": page["schema"],
            "first_60_words": " ".join(WORDS.findall(page["text"])[:60]), "llms_txt": llms,
        },
    }


SITE_CACHE = {}


def audit_live(url, forced_type, today):
    first = fetch(url)
    if first.status == 0:
        raise SiteProblem(f"no answer ({first.error[:160]}). Check the spelling and whether the site uses www. If the address "
                          "is right, this computer may have no internet access: use the saved-page route.")
    if first.status in (401, 403, 406, 429, 503):
        raise SiteProblem(f"the request was refused (status {first.status}), by the site or by this computer's network. "
                          "That says nothing about real visitors or search bots. Use the saved-page route.")
    if first.status != 200 or not first.body:
        raise SiteProblem(f"status {first.status}. Check the address.")
    final = first.url
    page = analyse(final, first.body, first.header("Content-Type"), first.header("X-Robots-Tag"), forced_type, today)
    if is_challenge(page["soup"], page["body_words"], first.header("cf-mitigated")):
        raise SiteProblem("the site showed a 'prove you are human' page. Use the saved-page route.")

    redirected = final.rstrip("/") != url.rstrip("/")
    samples = [] if redirected else [first.ms]
    while len(samples) < 3:
        r = fetch(final)
        if r.status != 200:
            break
        samples.append(r.ms)
    median = round(statistics.median(samples)) if samples else None
    proxied = bool(urllib.request.getproxies().get(urlsplit(final).scheme))
    speed = {"result": band(median, STUDY["ttfb_cited"], STUDY["ttfb_left_out"]), "server_response_ms": median,
             "samples_ms": samples, "measured_from": "this computer, through a proxy" if proxied else "this computer", "notes": []}
    if speed["result"] in ("borderline", "fix"):
        speed["notes"].append("Includes the connection from this computer. Confirm with PageSpeed Insights before calling the site slow.")

    parts = urlsplit(final)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in SITE_CACHE:
        r = fetch(origin + "/robots.txt")
        text = r.body.decode("utf-8", "replace") if r.status == 200 and not re.match(rb"\s*<(!doctype|html)", r.body, re.I) else ""
        llms = fetch(origin + "/llms.txt", limit=4096)
        SITE_CACHE[origin] = (r.status, Robots(text), llms.status == 200 and not re.match(rb"\s*<(!doctype|html)", llms.body, re.I))
    robots_status, robots, llms_txt = SITE_CACHE[origin]

    live, seen, served = {}, {}, {}
    for name, ua in LIVE_BOTS.items():
        allowed, rule = robots.check(name, final)
        r = fetch(final, ua=ua)
        bot_soup = clean_soup(soup_of(r.body, r.header("Content-Type")))
        words = count_words(text_of(bot_soup.body or bot_soup))
        refused = r.status != 200 or is_challenge(bot_soup, words, r.header("cf-mitigated"))
        live[name] = {"robots_allows": allowed, "robots_rule": rule, "status_using_bot_name": r.status,
                      "refused": refused, "server": r.header("Server")}
        if not refused:
            served[name] = (r.body, r.header("Content-Type"), r.header("X-Robots-Tag"))
            seen[name] = {"browser": page["body_words"], "bot": words}
    if page["body_words"] < THIN_WORDS and all(seen.get(n, {}).get("bot", 0) >= THIN_WORDS for n in DECIDING_BOTS):
        # bots are served a full page that a browser has to build, so judge the page the bots see
        page = analyse(final, *served["Googlebot"], forced_type, today)
    training = {n: robots.check(n, final)[0] for n in TRAINING_BOTS}
    others = {n: robots.check(n, final)[0] for n in ROBOTS_ONLY_BOTS}
    bots = score_bots(live, robots_status, page["eligible"], training, others, seen)
    res = assemble(final, page, speed, bots, sitemap_lastmod(final, origin, robots), llms_txt, "live", today)
    res["checks"]["2_fresh"]["last_modified_http_header"] = first.header("Last-Modified")
    if redirected:
        res["redirected_from"] = url
    return res


def load_saved(path):
    raw = Path(path).read_bytes()
    notes = []
    if re.search(rb"^Content-Type:\s*multipart/related", raw[:5000], re.I | re.M):
        for sub in email.message_from_bytes(raw).walk():
            if sub.get_content_type() == "text/html":
                raw = sub.get_payload(decode=True)
                break
        notes.append("rendered")
    elif re.search(rb"<!--\s*saved from url=", raw[:3000]):
        notes.append("rendered")
    if b"line-gutter-backdrop" in raw or raw.count(b'class="line-content"') > 5:
        sys.exit("This is a copy of the browser's source viewer, not the page source. In the source view press Ctrl+S and "
                 "choose 'HTML only', or copy the source into a .html file.")
    if b"<" not in raw or not re.search(rb"<(html|body|head|main|div|p)\b", raw, re.I):
        print("That file does not look like a web page (no HTML tags found).", file=sys.stderr)
        sys.exit(2)
    return raw, bool(notes)


def audit_saved(url, a, today):
    raw, rendered = load_saved(a.html)
    page = analyse(url, raw, "", None, a.type, today)
    if is_challenge(page["soup"], page["body_words"]):
        raise SiteProblem("the saved file is a 'prove you are human' page, not the real page. Save it again after it loads.")
    speed = {"result": band(a.ttfb, STUDY["ttfb_cited"], STUDY["ttfb_left_out"]), "server_response_ms": a.ttfb, "samples_ms": [],
             "measured_from": "given with --ttfb" if a.ttfb else None,
             "notes": [] if a.ttfb else ["Not measured. A saved page has no speed. Use PageSpeed Insights."]}
    robots = Robots(Path(a.robots).read_text(encoding="utf-8", errors="replace")) if a.robots else None
    live = {}
    for name in LIVE_BOTS:
        allowed, rule = robots.check(name, url) if robots else (None, "robots.txt not supplied")
        live[name] = {"robots_allows": allowed, "robots_rule": rule, "status_using_bot_name": None, "refused": False, "server": None}
    training = {n: robots.check(n, url)[0] for n in TRAINING_BOTS} if robots else {}
    others = {n: robots.check(n, url)[0] for n in ROBOTS_ONLY_BOTS} if robots else {}
    bots = score_bots(live, None, page["eligible"], training, others, None)
    bots["firewall"] = {"open": "open", "blocked": "blocked"}.get(a.firewall, "not tested")
    if a.firewall == "blocked":
        bots["result"] = "fix"
        bots["notes"].append("The hosting settings or logs show search bots being refused (given with --firewall).")
    elif a.firewall == "open":
        bots["notes"].append("Firewall: open, taken from the hosting settings or logs (given with --firewall). "
                             "The X-Robots-Tag header was not tested.")
        if bots["result"] == "not tested":
            bots["notes"].append("robots.txt was not supplied, so this check is still not complete.")
    else:
        bots["notes"].append("Firewall blocks and the X-Robots-Tag header were not tested: a saved page cannot show them.")
        if bots["result"] == "pass":
            bots["notes"].append("The pass covers robots.txt and the page's own tags only.")
    site_map = {"in_sitemap": True if a.lastmod else None, "lastmod": a.lastmod, "every_page_has_the_same_date": False}
    res = assemble(url, page, speed, bots, site_map, None, "saved page", today)
    if rendered:
        res["checks"]["4_specific"]["notes"].append(
            "The file was saved after JavaScript ran, so it cannot show whether bots see an empty page. "
            "For that, save it from View Source instead.")
    return res


# ---------------------------------------------------------------- output

def numbers_for(res):
    c = res["checks"]
    m, f, s, d, b = (c[k] for k in ("1_money_page", "2_fresh", "3_fast", "4_specific", "5_bots_let_in"))
    live = b["live_search_bots"]

    def bot(n):
        x = live[n]
        rule = {True: "allowed", False: "BLOCKED", None: "not tested"}[x["robots_allows"]]
        return f"{n}: robots.txt {rule}" + (f", status {x['status_using_bot_name']}" if x["status_using_bot_name"] is not None else "")

    return [
        ("1. Money page", m["result"], f"{m['page_type']} (from {m['type_based_on']}); prices found: {m['prices_on_page']}", "a clicks and customers check"),
        ("2. Fresh", f["result"], f"{f['age_days']} days (from {f['date_source']})" if f["age_days"] is not None else "no date found", "cited 193 days, left out 358"),
        ("3. Fast", s["result"], f"{s['server_response_ms']} ms ({s['measured_from']})" if s["server_response_ms"] else "not measured", "cited 764 ms, left out 878 ms"),
        ("4. Specific", d["result"], f"{d['density_per_100_words']} per 100 words; {d['unique_facts']} distinct facts in {d['words']} words", "cited 1.42, left out 1.32"),
        ("5. Bots let in", b["result"], "; ".join(bot(n) for n in DECIDING_BOTS), "both allowed, page indexable"),
    ]


def report(res, path):
    print(f"\n## {res['url']}\nMode: {res['mode']}" + (f" (redirected from {res['redirected_from']})" if res.get("redirected_from") else ""))
    print("\n| Check | Result | This page | Study |\n|---|---|---|---|")
    for row in numbers_for(res):
        print("| " + " | ".join(str(x).replace("|", "/") for x in row) + " |")
    notes = [(k, n) for k, c in res["checks"].items() for n in c["notes"]]
    if notes:
        print("\nNotes:")
        for key, note in notes:
            print(f"- {key.split('_')[0]}: {note}")
    if res["checks"]["4_specific"]["empty_html_warning"]:
        print("\nWARNING: empty HTML. Tell the user this first.")
    print(f"\nSaved: {path}")


def save(res, out):
    parts = urlsplit(res["url"])
    slug = re.sub(r"[^a-z0-9]+", "-", (parts.path + (f"-{parts.query}" if parts.query else "")).lower()).strip("-")[:80] or "home"
    folder = Path(out) / re.sub(r"[^\w.-]", "-", parts.netloc.lower())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.json"
    path.write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Check pages against the AI Cited Pages 2026 study.")
    ap.add_argument("urls", nargs="+", metavar="url")
    ap.add_argument("--out", default="ai-citation-audit")
    ap.add_argument("--type", choices=PAGE_TYPES, help="correct the page-type guess")
    ap.add_argument("--html", help="audit this saved copy instead of fetching the page")
    ap.add_argument("--robots", help="saved robots.txt (with --html)")
    ap.add_argument("--ttfb", type=int, help="server response in ms from PageSpeed Insights (with --html)")
    ap.add_argument("--lastmod", help="the page's sitemap date, YYYY-MM-DD (with --html)")
    ap.add_argument("--firewall", choices=("open", "blocked"), help="what the hosting settings or logs show for search bots (with --html)")
    a = ap.parse_args()
    if len(a.urls) > MAX_PAGES:
        ap.error(f"no more than {MAX_PAGES} pages at a time")
    if a.html and len(a.urls) > 1:
        ap.error("--html takes one URL: the address the saved page came from")
    if not a.html and (a.robots or a.ttfb or a.lastmod or a.firewall):
        ap.error("--robots, --ttfb, --lastmod and --firewall only work with --html")
    if a.type and len(a.urls) > 1:
        ap.error("--type takes one URL at a time")
    for f in (a.html, a.robots):
        if f and not Path(f).is_file():
            ap.error(f"file not found: {f}")
    if a.lastmod:
        try:
            date.fromisoformat(a.lastmod)
        except ValueError:
            ap.error("--lastmod must look like 2026-05-01")

    today, done, worst = date.today(), [], 0
    for raw in a.urls:
        url = raw if re.match(r"https?://", raw, re.I) else "https://" + raw
        if not re.match(r"https?://[^/\s]+", url, re.I) or (re.match(r"\w+://", raw) and not re.match(r"https?://", raw, re.I)):
            ap.error(f"not a web address: {raw}")
        try:
            res = audit_saved(url, a, today) if a.html else audit_live(url, a.type, today)
        except CannotReach as e:
            print(f"CANNOT REACH {url}\nThis computer is not allowed to open that site ({e}).\nThe site is probably fine. "
                  "Do not guess any results: use the saved-page route in SKILL.md (--html).", file=sys.stderr)
            sys.exit(3)
        except SiteProblem as e:
            print(f"COULD NOT AUDIT {url}: {e}", file=sys.stderr)
            worst = 4
            continue
        report(res, save(res, a.out))
        done.append(res)
    if len(done) > 1:
        print("\n## Side by side\n\n| Page | Money page | Fresh | Fast | Specific | Bots |\n|---|---|---|---|---|---|")
        for res in done:
            print(f"| {urlsplit(res['url']).path or '/'} | " + " | ".join(row[1] for row in numbers_for(res)) + " |")
    sys.exit(worst)


if __name__ == "__main__":
    main()
