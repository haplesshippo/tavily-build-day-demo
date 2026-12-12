# What's being built on my block?

Type a Seattle address and get a plain-English, cited card of what is
being built there: the permits on file, what stage the project is at, and
any real public comment or appeal deadlines, with a source on every claim.

Built at the Seattle Claude Community x Tavily Build Day on Dec 12, 2026,
for the **City Hall Decoded** track: helping residents deal with local
government.

**[Live app](https://whats-being-built.streamlit.app/)** · **[Sample cards site](https://haplesshippo.github.io/tavily-build-day-demo/)** · **[Watch the 100-second demo video](https://drive.google.com/file/d/1wBoq1Y4HszC_g5dOvcwLJaEJlQDwfQd-/view?usp=drivesdk)** (HyperFrames composition
in `video/`, rendered MP4 also committed at `video/demo.mp4`).

## How it works

- **Seattle Open Data (Socrata)** is the ground truth for permit records:
  Building Permits (`76t5-zqzr`) and Land Use Permits (`ht3q-kdvx`).
- **Tavily** finds what the datasets do not carry: public notices,
  comment and appeal windows, meetings, and local context around a
  project.
- **Claude** turns permit jargon into a readable timeline card. Deadlines
  are only shown when a cited source states them, and they are validated
  in code against that source. No source, no deadline.

## Setup and run

```bash
pip install -r requirements.txt
cp .env.example .env   # then add your Claude and Tavily API keys
streamlit run src/app.py
```

The two demo addresses, **901 Elliott Ave W** (decision published
Nov 23, 2026, appeal window story) and **10 Mercer St** (fresh
134-unit application, Dec 2, 2026), render from the committed
`cache/` with no network. Toggle "Live lookup" in the app to run the
full Socrata, Tavily, and Claude path for any Seattle address.

## Layout

- `src/permits.py` — Socrata building + land-use lookup, normalization,
  dedupe, ranking, radius search for nearby active permits.
- `src/search.py` — Tavily notice/deadline hunt.
- `src/card.py` — Claude card builder plus the code-side deadline
  validator (dates are parsed and normalized before matching, so
  `11/23/2026` in a source validates `2026-11-23` on the card).
- `src/app.py`, `src/cache.py` — Streamlit UI, cache-first so the demo
  works with venue wifi dead. The empty-deadlines box quotes the city's
  exact comment/appeal rules, pulled by Tavily Extract from SDCI pages.
- `src/comment.py` — draft-my-comment: Claude writes a neighbor's
  comment letter from the validated card for the person to send.
- `docs/index.html` — static demo site (GitHub Pages) with cached cards,
  Tavily sources, city rules, and a sample comment draft.
- `cache/` — captured Socrata, Tavily, and Claude responses for the
  demo addresses.

## Verified live

Dec 12, 2026: Tavily spike and Claude card generation were run live for
both demo addresses and the responses committed under `cache/`. Basic
Tavily search missed the land-use permit number; advanced exact search
found the state SEPA documents, so the permit-number query uses advanced
depth. Neither demo address had a comment or appeal calendar date in a
cited source, so both cards show the honest empty-deadline state rather
than an estimated date. Offline tests: `python -m pytest -q tests`.
