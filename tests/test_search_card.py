"""Offline tests for stream B (search) and C (card + validator).

Permit data is the real Socrata capture in cache/socrata/. Tavily and
Claude responses here are HAND-MADE FIXTURES in the plan's shapes (no
live keys in the build VM); swap for real captures in cache/tavily/ and
cache/card/ once Kevin's live run commits them.
"""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import cache, card, search

ROOT = Path(__file__).resolve().parent.parent
PR = json.loads((ROOT / "cache/socrata/901-elliott-ave-w.json").read_text())
NOTICE_URL = "https://example.test/fixture/sepa-notice"   # fixture only
HOWTO_URL = "https://example.test/fixture/how-to-appeal"
NEWS_URL = "https://example.test/fixture/news"
PERMIT_URL = PR["permits"][0]["url"]

FAKE_TAVILY = {
    "3042272-LU": {"results": [{
        "url": NOTICE_URL, "title": "FIXTURE SEPA notice 3042272-LU",
        "content": "FIXTURE. Decision published 11/23/2026. Contact "
                   "jane@example.com or 206-555-0100.",
        "raw_content": "Menu\nHome\nFIXTURE notice for 3042272-LU\n"
                       "Appeal period ends 12/07/2026 at 5 p.m.\n"
                       "Footer links\n"}]},
    "howto": {"results": [{"url": HOWTO_URL, "title": "FIXTURE how to appeal",
                           "content": "FIXTURE. File an appeal with the "
                                      "Hearing Examiner."}]},
    "nearby": {"results": [{"url": NEWS_URL, "title": "FIXTURE news",
                            "content": "FIXTURE. Lab project near 901 Elliott.",
                            "published_date": "Thu, 03 Dec 2026"}]},
}


class FakeTavily:
    def __init__(self):
        self.calls = []

    def search(self, query, **kwargs):
        self.calls.append((query, kwargs))
        if query == '"3042272-LU"':
            return FAKE_TAVILY["3042272-LU"]
        if "how to comment" in query:
            return FAKE_TAVILY["howto"]
        if kwargs.get("topic") == "news":
            return FAKE_TAVILY["nearby"]
        return {"results": []}


@pytest.fixture(autouse=True)
def tmp_cache(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.setattr(cache, "CACHE_DIR", Path(tmp))
        yield Path(tmp)


def test_plan_queries_keys_on_landuse_permit():
    qs = search.plan_queries(PR)
    assert qs[0]["query"] == '"3042272-LU"'
    assert qs[0]["kwargs"]["search_depth"] == "advanced"
    assert "apps.ecology.wa.gov" in qs[0]["kwargs"]["include_domains"]
    assert [q["kind"] for q in qs] == ["notice", "notice", "howto", "howto", "nearby"]
    assert qs[-1]["kwargs"]["max_results"] <= 3


def test_hunt_parallel_cached_and_scrubbed():
    fake = FakeTavily()
    sr = search.hunt(PR, client=fake)
    assert sr["credits_used"] == 6  # advanced permit query = 2
    kinds = {s["url"]: s["kind"] for s in sr["sources"]}
    assert kinds == {NOTICE_URL: "notice", HOWTO_URL: "howto",
                     NEWS_URL: "nearby"}
    notice = next(s for s in sr["sources"] if s["url"] == NOTICE_URL)
    assert "12/07/2026" in notice["content"]
    assert "jane@example.com" not in json.dumps(sr)
    assert "555-0100" not in json.dumps(sr)
    assert notice["query"] == '"3042272-LU"'
    # Second run is served from disk: no new Tavily calls.
    sr2 = search.hunt(PR, client=FakeTavily())
    assert sr2["credits_used"] == 0
    assert sr2["sources"] == sr["sources"]


def test_hunt_survives_a_failing_query():
    class Broken(FakeTavily):
        def search(self, query, **kwargs):
            if query == '"3042272-LU"':
                raise RuntimeError("boom")
            return super().search(query, **kwargs)
    sr = search.hunt(PR, client=Broken())
    assert sr["errors"][0]["query"] == '"3042272-LU"'
    assert any(s["kind"] == "howto" for s in sr["sources"])


def test_dates_normalize_across_formats():
    text = "Due 11/23/2026; also Dec. 7, 2026 and 2026-12-08 and 9 December 2026"
    assert card.dates_in(text) == {"2026-11-23", "2026-12-07",
                                   "2026-12-08", "2026-12-09"}
    assert card.normalize_date("December 7, 2026") == "2026-12-07"


def _sr():
    return search.hunt(PR, client=FakeTavily())


def test_validator_keeps_real_and_drops_invented_deadline():
    raw = {
        "headline": "h", "what_is_being_built": "w", "stage": "s",
        "timeline": [{"date": "2026-11-23", "event": "decision",
                      "source": PERMIT_URL},
                     {"date": "2026-01-01", "event": "made up",
                      "source": "https://evil.test/x"}],
        "deadlines": [
            # real: source says 12/07/2026, Claude says ISO
            {"date": "2026-12-07", "what": "Appeal period ends",
             "source": NOTICE_URL},
            # invented date, real source
            {"date": "2026-12-21", "what": "Comment period ends",
             "source": NOTICE_URL},
            # unknown source
            {"date": "2026-12-07", "what": "x", "source": "https://evil.test/x"},
        ],
        "what_it_means_for_neighbors": "m", "next_actions": ["a"],
        "nearby": [{"text": "lab", "source": NEWS_URL},
                   {"text": "bad", "source": "https://evil.test/y"}],
        "sources": [NOTICE_URL, "https://evil.test/x"],
    }
    out = card.validate(raw, PR, _sr())
    assert out["deadlines"] == [{"date": "2026-12-07",
                                 "what": "Appeal period ends",
                                 "source": NOTICE_URL}]
    reasons = sorted(d["reason"] for d in out["_validator"]["dropped"])
    assert "date not stated in source" in reasons
    assert "source not in search results" in reasons
    assert [t["event"] for t in out["timeline"]] == ["decision"]
    assert [n["text"] for n in out["nearby"]] == ["lab"]
    assert "https://evil.test/x" not in out["sources"]
    assert PERMIT_URL in out["sources"]


def test_validator_honest_empty_state():
    raw = {"headline": "h", "what_is_being_built": "w", "stage": "s",
           "timeline": [], "deadlines": [], "what_it_means_for_neighbors": "",
           "next_actions": [], "nearby": [], "sources": []}
    out = card.validate(raw, PR, {"sources": [], "credits_used": 0})
    assert out["deadlines"] == []


def test_build_end_to_end_with_fake_claude():
    sr = _sr()
    reply = {
        "headline": "8-story lab approved; appeal window",
        "what_is_being_built": "An 8-story R&D lab.", "stage": "Decision published",
        "timeline": [{"date": "2026-11-23", "event": "Decision published",
                      "source": PERMIT_URL}],
        "deadlines": [{"date": "2026-12-07", "what": "Appeal period ends",
                       "source": NOTICE_URL},
                      {"date": "2026-12-14", "what": "Guessed",
                       "source": NOTICE_URL}],
        "what_it_means_for_neighbors": "Construction later.",
        "next_actions": ["Open the city record."], "nearby": [],
        "sources": [PERMIT_URL]}
    seen = {}

    class Msgs:
        def create(self, **kw):
            seen.update(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="text", text=json.dumps(reply))])
    client = SimpleNamespace(messages=Msgs(), beta=SimpleNamespace(messages=Msgs()))
    out = card.build(PR, sr, client=client)
    assert seen["model"] == card.MODEL
    assert seen["output_config"]["format"]["schema"] == card.CARD_SCHEMA
    assert "<source" in seen["messages"][0]["content"]
    assert [d["date"] for d in out["deadlines"]] == ["2026-12-07"]
    assert len(out["_validator"]["dropped"]) == 1


def test_build_falls_back_to_plain_call_when_beta_rejected():
    class Beta:
        def create(self, **kw):
            raise TypeError("unexpected keyword argument 'fallbacks'")

    class Plain:
        def create(self, **kw):
            assert "fallbacks" not in kw
            return SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="text", text=json.dumps({
                    "headline": "h", "what_is_being_built": "w", "stage": "s",
                    "timeline": [], "deadlines": [],
                    "what_it_means_for_neighbors": "", "next_actions": [],
                    "nearby": [], "sources": []}))])
    client = SimpleNamespace(messages=Plain(), beta=SimpleNamespace(messages=Beta()))
    out = card.build(PR, {"sources": [], "credits_used": 0}, client=client)
    assert out["deadlines"] == []


def test_hunt_raises_when_every_query_fails():
    class Dead:
        def search(self, query, **kwargs):
            raise ConnectionError("no wifi")
    with pytest.raises(RuntimeError):
        search.hunt(PR, client=Dead())


def test_short_address_keeps_directional():
    assert search.short_address("1300 NE 45TH ST") == "1300 NE 45th"
    assert search.short_address("901 ELLIOTT AVE W") == "901 Elliott"
