"""Draft my comment: Claude writes a neighbor's comment letter.

The person reviews, edits, and sends it themselves. The draft uses
only facts from the validated card and permit record, never invents a
deadline, and leaves placeholders for name and address.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import cache  # noqa: E402
from src.card import MODEL, _client, _text_of  # noqa: E402

SYSTEM = """You draft a short public comment letter from a Seattle \
neighbor about a land-use project, for the neighbor to review, edit, \
and send themselves.

Rules:
- Use only facts in the card and permit record provided. Never invent \
a deadline, date, meeting, or fact.
- Address it to SDCI Public Notice, include the project number and \
address in the subject line.
- State the writer's stance and concerns plainly, ask for specific \
consideration within the city's review scope, and keep it under 220 words.
- Leave [Your name] and [Your address] placeholders. Do not sign a name.
- Plain text only, no markdown headings."""


def render_prompt(pr: dict, card: dict, stance: str,
                  concerns: str) -> str:
    lead = pr["permits"][0] if pr.get("permits") else {}
    return "\n\n".join([
        f"Project: {lead.get('permitnum')} at {lead.get('address')}",
        f"Writer stance: {stance}",
        f"Writer concerns: {concerns or 'traffic, parking, and construction impacts'}",
        "Validated card:",
        json.dumps({k: card.get(k) for k in
                    ("headline", "what_is_being_built", "stage",
                     "timeline", "deadlines",
                     "what_it_means_for_neighbors")}, indent=1),
        "Write the draft comment letter.",
    ])


def draft(pr: dict, card: dict, stance: str = "concerned",
          concerns: str = "", client=None) -> str:
    client = client or _client()
    response = client.messages.create(
        model=os.environ.get("CLAUDE_MODEL", MODEL), max_tokens=1200,
        system=SYSTEM,
        messages=[{"role": "user",
                   "content": render_prompt(pr, card, stance, concerns)}])
    return _text_of(response).strip()


def main(argv: list[str]) -> None:
    from src.search import load_env
    load_env()
    args = [a for a in argv if not a.startswith("--")]
    address = args[0] if args else "901 Elliott Ave W"
    pr = cache.load("socrata", address)
    card = cache.load("card", address)
    text = draft(pr, card)
    cache.save("comment", address, {"draft": text, "stance": "concerned"})
    print(text)


if __name__ == "__main__":
    main(sys.argv[1:])
