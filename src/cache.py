"""Disk cache so the demo renders with venue wifi dead.

Layout: cache/<namespace>/<slug>.json
Namespaces: socrata (permit lookups), tavily (search results),
card (Claude cards). Demo addresses are pre-captured and committed;
anything else is cached on first live run.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    return slug or "query"


def cache_path(namespace: str, key: str) -> Path:
    return CACHE_DIR / namespace / f"{slugify(key)}.json"


def load(namespace: str, key: str) -> dict | None:
    path = cache_path(namespace, key)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save(namespace: str, key: str, data: dict) -> Path:
    path = cache_path(namespace, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


def cached(namespace: str, key: str, fn: Callable[[], dict],
           refresh: bool = False) -> dict:
    """Return cached JSON for (namespace, key), else call fn() and save."""
    if not refresh:
        hit = load(namespace, key)
        if hit is not None:
            return hit
    data = fn()
    save(namespace, key, data)
    return data
