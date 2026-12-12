# Critical UX review (12:07 PM, pre-freeze)

Reviewed against the live app at whats-being-built.streamlit.app and
src/app.py. Ordered by judge impact, not by effort.

## Problems found

1. **The first screen does not say what to do.** Two address buttons,
   a text box, a "Live lookup" toggle, and a budget caption compete.
   A judge does not know samples are instant, fresh addresses take
   about 40 seconds, or that Enter runs the search. The budget
   caption ("Fresh lookups left on this server: 20") reads like an
   internal ops metric and invites the question of what happens at 0.
2. **Demo buttons may not update the text box.** The input used
   `value=st.session_state.address` with no widget key. Streamlit
   ignores later `value=` changes for an instantiated widget, so
   clicking 10 Mercer St can leave 901 Elliott in the box while the
   result below changes. That looks broken in a demo.
3. **Action is buried under evidence.** Order was headline, deadlines,
   timeline, neighbors, next actions, nearby, draft, Tavily, permits.
   A neighbor's questions are: what is it, can I still act, what do I
   do. Timeline is evidence and belongs after next actions.
4. **"What Tavily found" is a raw dump.** Queries interleaved with
   links, no grouping, no counts. Judges scoring "Real Claude +
   Tavily" have to parse search strings to see the finding. Group by
   notice / city rules / nearby, collapse the queries.
5. **Nearby provenance is ambiguous.** Card nearby items come from
   city permit data, not Tavily news. Unlabeled, a judge can read
   them as Tavily finds and then feel misled. Label the source.
6. **Sources footer is raw URLs.** A caption of joined URLs is
   unreadable and unclickable in places. Collapse into an expander
   with real links and a count.
7. **Spinner undersells the wait.** "Reading the city record" for a
   40-second Tavily + Claude run looks hung. Name the steps.
8. **Stance picker is a dropdown for three options.** Segmented
   control shows all choices and takes one click.

## Changes in this PR

- Sample/fresh guidance line, placeholder example address, Enter hint.
- Keyed address widget so demo buttons reliably update the box.
- Toggle renamed "Refresh with live data" with help text; budget
  caption only appears when 5 or fewer fresh lookups remain.
- Result meta line: address plus saved/live, so a judge knows which
  address the card describes after clicking around.
- Next actions moved above timeline.
- Tavily sources grouped with counts, queries in an expander.
- Nearby heading labeled "(city permit data)".
- Sources collapsed into a counted expander with links.
- Spinner names city record, Tavily, Claude.
- Stance as segmented control.

## Deliberately not changed

- Deadlines box stays expanded with extracted city rules. It is the
  weakest-looking section and the strongest honesty signal; hiding
  it in an expander would bury the Tavily Extract proof.
- No map, no photos, no new data. Freeze is 12:15.
- Budget cap logic untouched; only its caption visibility changed.

## Risks for reviewer

- Segmented control needs a recent Streamlit; requirements are
  unpinned, Cloud installs latest. Confirm no version pin is added.
- Keyed widget plus button assignment is the standard pattern, but
  click both samples in the deployed preview before merging.
- If merged, Streamlit Cloud redeploys from main automatically;
  verify the app still loads before submitting the form.
