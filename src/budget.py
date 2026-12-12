"""Cap on paid lookups for the public hosted app.

Saved addresses in cache/ are free and always render. Anything that
would call Tavily or Claude (a fresh address, the Live toggle, a live
comment draft) first takes one unit from this budget. When it is spent,
the app falls back to saved results or the permit-only card, so a
public link cannot drain the Tavily or Anthropic credits.

One fresh lookup is about 6 Tavily credits plus one Claude call.
Set LIVE_LOOKUP_LIMIT (env or Streamlit secret) to change the cap;
0 turns paid calls off entirely. The count lives in process memory, so
it resets when the hosted app restarts.
"""
from __future__ import annotations

import os
import threading

DEFAULT_LIMIT = 20

_lock = threading.Lock()
_used = 0


def limit() -> int:
    try:
        return max(0, int(os.environ.get("LIVE_LOOKUP_LIMIT",
                                         DEFAULT_LIMIT)))
    except ValueError:
        return DEFAULT_LIMIT


def remaining() -> int:
    with _lock:
        return max(0, limit() - _used)


def take() -> bool:
    """Reserve one paid lookup. False means the cap is reached."""
    global _used
    with _lock:
        if _used >= limit():
            return False
        _used += 1
        return True


def reset() -> None:
    global _used
    with _lock:
        _used = 0
