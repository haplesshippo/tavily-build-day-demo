"""Stream D: the demo app.

Run:  streamlit run src/app.py

Cache-first by design: demo addresses render from cache/ with wifi
off. Live path, when keys are present in .env, is
permits.lookup -> search.hunt (Tavily) -> card.build (Claude).
Until stream B/C land, or if they fail, the app renders a permit-only
card from Socrata data with an honest empty deadlines box. It never
invents a deadline.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import budget, cache, permits  # noqa: E402

DEMO_ADDRESSES = ["901 Elliott Ave W", "10 Mercer St"]


def load_env() -> None:
    env = Path(__file__).resolve().parent.parent / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def money(value) -> str:
    if not value:
        return ""
    if value >= 1_000_000:
        return f"${value / 1_000_000:.0f}M"
    return f"${value:,.0f}"


def fallback_card(pr: dict) -> dict:
    """Permit-only Card in the stream-C shape. No Claude, no deadlines."""
    top = pr["permits"][0] if pr["permits"] else None
    if top is None:
        return {
            "headline": f"No permits found for {pr['query_address']}",
            "what_is_being_built": "Seattle Open Data has no building or "
                                   "land-use permit at this exact address.",
            "stage": "No record", "timeline": [], "deadlines": [],
            "what_it_means_for_neighbors": "",
            "next_actions": ["Check the address spelling, or try the "
                             "street address without a unit number."],
            "nearby": [], "sources": [],
        }
    timeline = []
    closed = {"completed", "canceled", "cancelled", "withdrawn",
              "expired", "closed"}
    for permit in pr["permits"]:
        # Old completed building permits are history, not the story.
        if (permit["source"] == "building"
                and permit["status"].strip().lower() in closed):
            continue
        for field, label in [("applieddate", "applied"),
                             ("decisiondate", "decision published"),
                             ("issueddate", "issued")]:
            if permit.get(field):
                timeline.append({
                    "date": permit[field],
                    "event": f"{permit['permitnum']} {label} "
                             f"({permit['status']})",
                    "source": permit["url"] or "",
                })
    timeline.sort(key=lambda item: item["date"])
    facts = [money(top["estprojectcost"])]
    if top["housingunitsadded"]:
        facts.append(f"{top['housingunitsadded']} homes added")
    return {
        "headline": f"{pr['query_address']}: {top['status']}",
        "what_is_being_built": top["description"] +
                               (f" ({', '.join(f for f in facts if f)})"
                                if any(facts) else ""),
        "stage": top["status"],
        "timeline": timeline,
        "deadlines": [],
        "what_it_means_for_neighbors": "",
        "next_actions": [
            "Open the city record for the full file.",
            "Comment and appeal windows, when they exist, are published "
            "in SDCI's Land Use Information Bulletin.",
        ],
        "nearby": [],
        "sources": [p["url"] for p in pr["permits"] if p["url"]],
    }


def get_permit_result(address: str, live: bool) -> dict:
    if not live:
        hit = cache.load("socrata", address)
        if hit is not None:
            return hit
    return cache.cached("socrata", address,
                        lambda: permits.lookup(address), refresh=live)


def get_card(address: str, live: bool) -> tuple[dict, dict, dict | None]:
    """(PermitResult, Card, SearchResult or None). Cache-first."""
    pr = get_permit_result(address, live)
    if not live:
        card_hit = cache.load("card", address)
        search_hit = cache.load("tavily", address)
        if card_hit is not None:
            return pr, card_hit, search_hit
    if live or cache.load("card", address) is None:
        if not budget.take():
            # Public cap reached: saved results or permit-only card.
            hit = cache.load("card", address)
            return (pr, hit or fallback_card(pr),
                    cache.load("tavily", address))
        try:
            from src import card as card_mod
            from src import search as search_mod
            sr = cache.cached("tavily", address,
                              lambda: search_mod.hunt(pr), refresh=live)
            built = cache.cached("card", address,
                                 lambda: card_mod.build(pr, sr),
                                 refresh=live)
            return pr, built, sr
        except Exception:
            pass  # B/C not landed or live call failed: permit-only card
    return pr, fallback_card(pr), cache.load("tavily", address)


def main() -> None:
    import streamlit as st

    load_env()
    st.set_page_config(page_title="What's being built on my block?",
                       page_icon="🏗️")
    st.title("What's being built on my block?")
    st.caption("Seattle permits in plain English, with a citation on "
               "every claim. City data for the record, Tavily for the "
               "notices and deadlines, Claude for the translation.")

    if "address_input" not in st.session_state:
        st.session_state.address_input = DEMO_ADDRESSES[0]
    st.caption("Try a sample, or type any Seattle address. "
               "Samples load instantly; a fresh address takes about "
               "40 seconds.")
    cols = st.columns(len(DEMO_ADDRESSES))
    for col, demo in zip(cols, DEMO_ADDRESSES):
        if col.button(demo, use_container_width=True):
            # Keyed widget: setting session state is what actually
            # updates the text box on rerun.
            st.session_state.address_input = demo
    address = st.text_input(
        "Seattle address", key="address_input",
        placeholder="e.g. 1300 NE 45th St",
        help="Street address only, no unit number. Press Enter to search.")
    live = st.toggle(
        "Refresh with live data", value=False,
        help="Off uses saved results when we have them. On re-runs "
             "Tavily and Claude for this address.")
    if budget.remaining() <= 5:
        st.caption(f"Fresh lookups left today: {budget.remaining()}. "
                   "Saved addresses always work.")

    if not address.strip():
        return
    # Session memo: Streamlit reruns the whole script on every widget
    # interaction, and a live lookup must not re-spend budget or
    # re-call Tavily/Claude on each rerun.
    memo_key = (address.strip().lower(), live)
    if st.session_state.get("card_memo_key") == memo_key:
        pr, card, sr = st.session_state.card_memo
    else:
        with st.spinner("Reading the city record, hunting notices with Tavily, writing the card with Claude..."):
            try:
                pr, card, sr = get_card(address.strip(), live)
            except Exception as exc:
                st.error(f"Lookup failed: {exc}")
                return
        st.session_state.card_memo_key = memo_key
        st.session_state.card_memo = (pr, card, sr)

    st.divider()
    st.caption(f"Result for {address.strip()}"
               + (" · live refresh" if live else " · saved result"))
    st.header(card["headline"])
    st.write(card["what_is_being_built"])
    st.markdown(f"**Stage:** {card['stage']}")

    st.subheader("Deadlines")
    if card["deadlines"]:
        for item in card["deadlines"]:
            st.markdown(f"- **{item['date']}** — {item['what']} "
                        f"([source]({item['source']}))")
    else:
        st.info("No comment or appeal deadline found in a cited source "
                "for this project. We only show deadlines a source "
                "actually states.")
        # City rules, pulled by Tavily Extract from SDCI's own pages,
        # so the empty box still tells a neighbor how windows work.
        rules = []
        for source in (sr or {}).get("sources") or []:
            if "Extract" not in (source.get("query") or ""):
                continue
            for line in (source.get("content") or "").splitlines():
                low = line.lower()
                if any(k in low for k in
                       ("14-day comment", "publish the comment period",
                        "5:00 p.m. on the appeal deadline",
                        "$120 filing fee")):
                    rules.append((line.strip()[:300], source["url"]))
        if rules:
            st.markdown("**How the city's windows work** "
                        "(Tavily Extract, SDCI pages):")
            seen_rules = set()
            for line, url in rules:
                if line in seen_rules:
                    continue
                seen_rules.add(line)
                st.markdown(f"- {line} ([city page]({url}))")

    if card.get("next_actions"):
        st.subheader("Next actions")
        for action in card["next_actions"]:
            st.markdown(f"- {action}")

    if card["timeline"]:
        st.subheader("Timeline")
        for item in card["timeline"]:
            source = (f" ([record]({item['source']}))"
                      if item.get("source") else "")
            st.markdown(f"- **{item['date']}** — {item['event']}{source}")

    if card.get("what_it_means_for_neighbors"):
        st.subheader("What it means for neighbors")
        st.write(card["what_it_means_for_neighbors"])
    if card.get("nearby"):
        st.subheader("What's forming nearby (city permit data)")
        for item in card["nearby"]:
            st.markdown(f"- {item['text']} ([source]({item['source']}))")

    st.subheader("Draft my comment")
    st.caption("Claude drafts from the card above. You review, edit, "
               "and send it yourself.")
    stance = st.segmented_control(
        "Your stance", ["concerned", "supportive", "asking questions"],
        default="concerned")
    concerns = st.text_input("Your concerns",
                             value="traffic, parking, construction impacts")
    sample = cache.load("comment", address.strip())
    if st.button("Draft my comment"):
        if live and budget.take():
            try:
                from src import comment as comment_mod
                text = comment_mod.draft(pr, card, stance, concerns)
                st.text_area("Your draft", text, height=420)
            except Exception as exc:
                st.error(f"Draft failed: {exc}")
        elif sample:
            st.text_area("Your draft (cached sample)", sample["draft"],
                         height=420)
        elif live:
            st.info("The live lookup limit for this server is used up. "
                    "Saved addresses still work.")
        else:
            st.info("Turn on Live lookup to generate a draft for this "
                    "address.")

    if sr and sr.get("sources"):
        st.subheader("What Tavily found")
        labels = {"notice": "Project notices",
                  "howto": "City rules and guidance",
                  "nearby": "Nearby coverage"}
        for kind, label in labels.items():
            group = [x for x in sr["sources"] if x.get("kind") == kind]
            if not group:
                continue
            st.markdown(f"**{label}** ({len(group)})")
            for source in group:
                st.markdown(f"- [{source['title']}]({source['url']})")
        with st.expander("Searches Tavily ran"):
            for query in dict.fromkeys(
                    x["query"] for x in sr["sources"] if x.get("query")):
                st.markdown(f"- `{query}`")

    if pr["permits"]:
        st.subheader("Permits on file")
        for permit in pr["permits"]:
            also = (f" (also filed as {', '.join(permit['also_filed_as'])})"
                    if permit.get("also_filed_as") else "")
            st.markdown(
                f"- **{permit['permitnum']}**{also} — {permit['status']}, "
                f"applied {permit['applieddate'] or 'date not in city data'}"
                + (f" ([city record]({permit['url']}))"
                   if permit["url"] else ""))
    if pr.get("nearby"):
        with st.expander("Active permits within about 400m"):
            for permit in pr["nearby"]:
                st.markdown(f"- **{permit['address']}** — "
                            f"{permit['permitnum']}, {permit['status']}: "
                            f"{permit['description'][:140]}")
    if card.get("sources"):
        with st.expander(f"All sources cited ({len(card['sources'])})"):
            for url in card["sources"]:
                st.markdown(f"- [{url}]({url})")


if __name__ == "__main__":
    main()
