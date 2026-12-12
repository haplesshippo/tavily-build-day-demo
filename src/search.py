"""Stream B: Tavily search.

hunt(PermitResult) -> SearchResult  (shapes in docs/workplan.md, private
notes repo). Tavily's main job here is the public-notice hunt keyed on
the land-use permit number and the address: SDCI notices and the WA
Ecology SEPA register are where comment and appeal dates live. Two
smaller searches add "how to comment or appeal" pages and a capped
"forming nearby" recent-news search.

Every Tavily call is cached on disk, read-first, under
cache/tavily/q-<slug>.json, so a demo address that has been run once
works with the wifi off. Basic depth (1 credit each), run in parallel.

All fetched web text is untrusted data. It is stored and passed on as
data only; nothing here follows instructions found in it.

CLI (keys from .env):
  python -m src.search "901 Elliott Ave W"        # hunt, from Socrata cache
  python -m src.search "901 Elliott Ave W" --live # ignore Tavily cache
  python -m src.search --spike                    # the 11:00 spike queries
"""
from __future__ import annotations

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import cache  # noqa: E402

NOTICE_DOMAINS = ["seattle.gov", "apps.ecology.wa.gov"]
HOWTO_DOMAINS = ["seattle.gov"]
MAX_NOTICE_RESULTS = 5
MAX_HOWTO_RESULTS = 3
MAX_NEARBY_RESULTS = 3          # "forming nearby" is capped on purpose
CONTENT_CHARS = 3000            # per notice source, after trimming

_KEYWORDS = re.compile(
    r"comment|appeal|deadline|due|hearing|decision|notice|publish|"
    r"period|until|by \w+ \d|SEPA|DNS|MDNS|ODNS", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")


# ---------------------------------------------------------------- helpers

def load_env() -> None:
    env = Path(__file__).resolve().parent.parent / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


def _client():
    from tavily import TavilyClient  # imported late so tests need no SDK
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        raise RuntimeError("TAVILY_API_KEY is not set (put it in .env)")
    return TavilyClient(api_key=key)


def scrub(text: str) -> str:
    """Drop emails and phone numbers: notices can carry contact details."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


def trim(text: str | None, limit: int = CONTENT_CHARS) -> str | None:
    """Keep the lines that talk about notices, comments, appeals, dates.

    Raw page extracts are long and full of navigation. The validator only
    needs the passages that state a date, so keep keyword lines plus one
    line of context each side, capped at `limit` characters.
    """
    if not text:
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    keep: list[int] = []
    for i, line in enumerate(lines):
        if _KEYWORDS.search(line):
            keep.extend([i - 1, i, i + 1])
    picked = [lines[i] for i in sorted(set(keep)) if 0 <= i < len(lines)]
    out = "\n".join(picked) if picked else "\n".join(lines)
    return scrub(out[:limit])


def short_address(address: str) -> str:
    """'901 ELLIOTT AVE W' -> '901 Elliott', '1300 NE 45TH ST' ->
    '1300 NE 45th'. Notices spell streets many ways."""
    words = address.split()
    if len(words) >= 3 and words[1].upper() in ("N", "S", "E", "W",
                                               "NE", "NW", "SE", "SW"):
        street = re.sub(r"(?i)(\d)(st|nd|rd|th)$", lambda m: m.group(1) + m.group(2).lower(), words[2].title())
        return f"{words[0]} {words[1].upper()} {street}"
    if len(words) >= 2:
        return f"{words[0]} {words[1].title()}"
    return address


def lead_permit(pr: dict) -> dict | None:
    """The permit the notice hunt is keyed on: land use first."""
    permits = pr.get("permits") or []
    for permit in permits:
        if permit.get("source") == "landuse":
            return permit
    return permits[0] if permits else None


# ---------------------------------------------------------------- queries

def plan_queries(pr: dict) -> list[dict]:
    """The Tavily calls for one PermitResult: kind, query, and kwargs."""
    address = pr.get("query_address") or ""
    lead = lead_permit(pr)
    street = short_address(lead["address"]) if lead else address
    queries: list[dict] = []
    if lead and lead.get("permitnum"):
        # Advanced depth is load-bearing here, verified live Dec 12:
        # basic search on "3042272-LU" returned no relevant result,
        # advanced found the Ecology SEPA documents for the project.
        # 2 credits, worth it for the headline query.
        queries.append({
            "kind": "notice", "query": f'"{lead["permitnum"]}"',
            "kwargs": {"include_domains": NOTICE_DOMAINS,
                       "max_results": MAX_NOTICE_RESULTS,
                       "include_raw_content": True,
                       "search_depth": "advanced"},
        })
    word = "appeal" if lead and lead.get("decisiondate") else "comment"
    queries.append({
        "kind": "notice",
        "query": f'"{street}" Seattle land use notice {word}',
        "kwargs": {"max_results": MAX_NOTICE_RESULTS,
                   "include_raw_content": True},
    })
    queries.append({
        "kind": "howto",
        "query": "Seattle SDCI how to comment on a land use application "
                 "or appeal a decision",
        "kwargs": {"include_domains": HOWTO_DOMAINS,
                   "max_results": MAX_HOWTO_RESULTS},
    })
    if lead and lead.get("decisiondate"):
        # The appeal-window rule source: lets the card state the window
        # (e.g. 14 days after decision publication) with a citation,
        # even when no notice states a calendar deadline.
        queries.append({
            "kind": "howto",
            "query": "Seattle SDCI appeal land use decision 14 days "
                     "Hearing Examiner",
            "kwargs": {"include_domains": HOWTO_DOMAINS,
                       "max_results": MAX_HOWTO_RESULTS,
                       "include_raw_content": True},
        })
    queries.append({
        "kind": "nearby",
        "query": f"{street} Seattle new development construction proposed",
        "kwargs": {"topic": "news", "time_range": "month",
                   "max_results": MAX_NEARBY_RESULTS},
    })
    return queries


def run_query(q: dict, client=None, live: bool = False) -> tuple[dict, bool]:
    """(raw Tavily response, made_a_call). Disk cache read-first."""
    key = "q-" + q["kind"] + "-" + q["query"]
    if not live:
        hit = cache.load("tavily", key)
        if hit is not None:
            return hit, False
    client = client or _client()
    kwargs = dict(q["kwargs"])
    depth = kwargs.pop("search_depth", "basic")
    raw = client.search(query=q["query"], search_depth=depth, **kwargs)
    raw = dict(raw)
    raw["_query"] = q["query"]
    raw["_kind"] = q["kind"]
    # Trim raw extracts before they touch disk (the cache is committed
    # to a public repo).
    for result in raw.get("results") or []:
        if result.get("raw_content"):
            result["raw_content"] = trim(result["raw_content"], 8000)
        if result.get("content"):
            result["content"] = scrub(result["content"])
    cache.save("tavily", key, raw)
    return raw, True


def _relevant(result: dict, tokens: list[str]) -> bool:
    """Notice results must actually mention this project.

    Verified live Dec 12: Tavily happily returns other projects'
    notices for a permit-number query. A notice source that mentions
    neither the permit number nor the street address is noise, and
    feeding it to Claude risks a deadline from the wrong project.
    """
    if not tokens:
        return True
    text = " ".join(str(result.get(f) or "") for f in
                    ("title", "content", "raw_content", "url")).lower()
    return any(token.lower() in text for token in tokens)


def to_sources(raw: dict, kind: str, query: str,
               tokens: list[str] | None = None) -> list[dict]:
    """Tavily response -> list[Source]. Defensive about missing fields."""
    out = []
    for result in raw.get("results") or []:
        url = result.get("url")
        if not url:
            continue
        if kind in ("notice", "nearby") and not _relevant(result,
                                                          tokens or []):
            continue
        snippet = scrub(result.get("content") or "")[:600]
        content = None
        if kind in ("notice", "howto"):
            content = trim(result.get("raw_content") or result.get("content"))
        out.append({
            "kind": kind, "url": url,
            "title": (result.get("title") or url)[:200],
            "snippet": snippet, "content": content,
            "published_date": result.get("published_date"),
            "query": query,
        })
    return out


HOWTO_URLS = [
    "https://www.seattle.gov/construction-and-inspections/permits/"
    "comment-on-a-project",
    "https://www.seattle.gov/construction-and-inspections/resources/"
    "how-to-appeal-a-decision",
]


def extract_rules(client=None, live: bool = False) -> tuple[list[dict], int]:
    """Tavily Extract the city's exact comment/appeal rules.

    Search snippets paraphrase; Extract pulls the rule text itself, so
    the empty-deadlines box can quote the city with a citation: the
    standard 14-day comment period, where periods are published, the
    5 p.m. appeal receipt rule and the filing fee. Cached read-first.
    Returns (sources, calls_made). Never raises.
    """
    key = "q-extract-city-rules"
    raw = None if live else cache.load("tavily", key)
    calls = 0
    if raw is None:
        try:
            client = client or _client()
            raw = dict(client.extract(urls=HOWTO_URLS))
            calls = 1
        except Exception:
            return [], 0
        for result in raw.get("results") or []:
            if result.get("raw_content"):
                result["raw_content"] = trim(result["raw_content"], 8000)
        cache.save("tavily", key, raw)
    sources = []
    for result in raw.get("results") or []:
        url = result.get("url")
        if not url:
            continue
        content = trim(result.get("raw_content"), 4000)
        sources.append({
            "kind": "howto", "url": url,
            "title": "City rules, extracted by Tavily: " + url.rsplit("/", 1)[-1],
            "snippet": (content or "")[:600], "content": content,
            "published_date": None,
            "query": "Tavily Extract: " + url,
        })
    return sources, calls


def hunt(pr: dict, client=None, live: bool = False) -> dict:
    """PermitResult -> SearchResult. Parallel, cached, never raises on
    one failed query (that query just contributes nothing)."""
    queries = plan_queries(pr)
    lead = lead_permit(pr)
    tokens = []
    if lead:
        if lead.get("permitnum"):
            tokens.append(lead["permitnum"])
        tokens.append(short_address(lead.get("address") or ""))
    tokens = [t for t in tokens if t]

    def one(q):
        try:
            return q, *run_query(q, client=client, live=live), None
        except Exception as exc:  # one bad call must not sink the card
            return q, {}, False, f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        results = list(pool.map(one, queries))

    sources: list[dict] = []
    seen: set[str] = set()
    calls = 0
    errors = []
    for q, raw, called, err in results:
        if called:
            calls += 2 if q["kwargs"].get("search_depth") == "advanced" else 1
        if err:
            errors.append({"query": q["query"], "error": err})
        # Nearby news must mention the street; notice sources may
        # mention the permit number instead.
        src_tokens = tokens if q["kind"] == "notice" else tokens[-1:]
        for src in to_sources(raw, q["kind"], q["query"],
                              tokens=src_tokens):
            if src["url"] in seen:
                continue
            seen.add(src["url"])
            sources.append(src)
    rule_sources, rule_calls = extract_rules(client=client, live=live)
    calls += rule_calls
    for src in rule_sources:
        # Extracted rule text replaces any search snippet for that page.
        sources = [s for s in sources if s["url"] != src["url"]]
        seen.add(src["url"])
        sources.append(src)
    if errors and len(errors) == len(queries) and not sources:
        # Nothing worked (no key, no network, no cache): raise so callers
        # do not cache an empty result as if Tavily found nothing.
        raise RuntimeError("every Tavily query failed: " + errors[0]["error"])
    out = {"sources": sources, "credits_used": calls}
    if errors:
        out["errors"] = errors
    return out


# ---------------------------------------------------------------- spike

SPIKE = [
    {"kind": "spike", "query": '"3042272-LU"',
     "kwargs": {"include_domains": NOTICE_DOMAINS, "max_results": 5,
                "include_raw_content": True, "search_depth": "advanced"}},
    {"kind": "spike", "query": '"3043085-LU"',
     "kwargs": {"include_domains": NOTICE_DOMAINS, "max_results": 5,
                "include_raw_content": True, "search_depth": "advanced"}},
    {"kind": "spike", "query": '"901 Elliott" land use notice appeal',
     "kwargs": {"max_results": 5, "include_raw_content": True}},
    {"kind": "spike", "query": '"10 Mercer" land use notice comment',
     "kwargs": {"max_results": 5, "include_raw_content": True}},
]

_ANY_DATE = re.compile(
    r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b20\d\d-\d\d-\d\d\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? "
    r"\d{1,2},? 20\d\d\b")


def spike(live: bool = True) -> None:
    client = _client() if live else None
    for q in SPIKE:
        raw, _ = run_query(q, client=client, live=live)
        print(f"\n== {q['query']}")
        for r in raw.get("results") or []:
            text = (r.get("raw_content") or "") + " " + (r.get("content") or "")
            dated = [ln.strip()[:160] for ln in text.splitlines()
                     if _ANY_DATE.search(ln) and re.search(
                         r"comment|appeal|due|deadline", ln, re.I)]
            print(f"- {r.get('url')}")
            for ln in dated[:3]:
                print(f"    DATE LINE: {ln}")
    print("\nPass = any DATE LINE above that states a comment or appeal "
          "date. Raw responses saved under cache/tavily/.")


def main(argv: list[str]) -> None:
    load_env()
    if "--spike" in argv:
        spike(live="--cached" not in argv)
        return
    args = [a for a in argv if not a.startswith("--")]
    address = args[0] if args else "901 Elliott Ave W"
    pr = cache.load("socrata", address)
    if pr is None:
        from src import permits
        pr = cache.cached("socrata", address, lambda: permits.lookup(address))
    sr = hunt(pr, live="--live" in argv)
    cache.save("tavily", address, sr)
    print(json.dumps(sr, indent=2)[:6000])
    print(f"\n{len(sr['sources'])} sources, {sr['credits_used']} Tavily "
          f"calls. Saved cache/tavily/{cache.slugify(address)}.json")


if __name__ == "__main__":
    main(sys.argv[1:])
