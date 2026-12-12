"""Stream A: Seattle permit lookup from Seattle Open Data (Socrata).

Ground truth for the card. Two datasets, free, no key:
  Building Permits  76t5-zqzr
  Land Use Permits  ht3q-kdvx  (Master Use Permits; no deadline field,
                                deadlines come from the Tavily notice hunt)

lookup(address) -> PermitResult (see docs/workplan.md in the private
notes repo for the shape). Raw Socrata quirks are normalized here so
downstream code never sees them: permittype/housingunitsadded often
null, units and cost arrive as floats, building dates are datetimes
while land-use dates are date-only.

CLI:
  python -m src.permits "901 Elliott Ave W"
  python -m src.permits "10 Mercer St" --write-cache
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

DATASETS = {"building": "76t5-zqzr", "landuse": "ht3q-kdvx"}
BASE = "https://data.seattle.gov/resource/{ds}.json"

_SUFFIXES = {
    "AVENUE": "AVE", "STREET": "ST", "BOULEVARD": "BLVD", "ROAD": "RD",
    "DRIVE": "DR", "LANE": "LN", "COURT": "CT", "PLACE": "PL",
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE",
    "SOUTHWEST": "SW",
}
_CLOSED = {"completed", "canceled", "cancelled", "withdrawn", "expired",
           "closed"}


def normalize_address(address: str) -> str:
    text = re.sub(r"[^A-Z0-9 ]", " ", address.upper())
    words = [_SUFFIXES.get(w, w) for w in text.split()]
    # Drop a trailing unit designator like "STE 200" / "UNIT B".
    if len(words) > 3 and words[-2] in {"STE", "UNIT", "APT", "#"}:
        words = words[:-2]
    return " ".join(words)


def _query(dataset: str, where: str, limit: int = 50,
           order: str | None = None) -> list[dict]:
    params = {"$where": where, "$limit": str(limit)}
    if order:
        params["$order"] = order
    url = BASE.format(ds=dataset) + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def _date(value) -> str | None:
    if not value:
        return None
    return str(value)[:10]  # datetimes and dates both start YYYY-MM-DD


def _float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _int(value) -> int | None:
    num = _float(value)
    return int(num) if num is not None else None


def normalize_permit(row: dict, source: str) -> dict:
    link = row.get("link") or {}
    return {
        "source": source,
        "permitnum": row.get("permitnum"),
        "permittype": row.get("permittypedesc") or row.get("permittypemapped"),
        "description": (row.get("description") or "").strip(),
        "status": row.get("statuscurrent") or "Unknown",
        "applieddate": _date(row.get("applieddate")),
        "issueddate": _date(row.get("issueddate")),
        "decisiondate": _date(row.get("decisiondate")),
        "expiresdate": _date(row.get("expiresdate")),
        "estprojectcost": _float(row.get("estprojectcost")),
        "housingunitsadded": _int(row.get("housingunitsadded")),
        "address": (row.get("originaladdress1") or "").strip(),
        "lat": _float(row.get("latitude")),
        "lon": _float(row.get("longitude")),
        "url": link.get("url") if isinstance(link, dict) else link,
        "relatedmup": row.get("relatedmup"),
        "also_filed_as": [],
    }


def _rank_key(permit: dict) -> tuple:
    """Land-use first, active before closed, then newest, then biggest."""
    closed = (permit["status"] or "").strip().lower() in _CLOSED
    newest = max(filter(None, [permit["applieddate"],
                               permit["decisiondate"],
                               permit["issueddate"]]), default="")
    return (
        0 if permit["source"] == "landuse" else 1,
        1 if closed else 0,
        tuple(-int(part) for part in newest.split("-")) if newest else (0,),
        -(permit["estprojectcost"] or 0),
    )


def dedupe(permits: list[dict]) -> list[dict]:
    """Collapse near-duplicate filings (same source, description, cost).

    Example: 10 Mercer St has two land-use records for the same project
    filed two days apart. Keep the newest, list the rest in also_filed_as.
    """
    seen: dict[tuple, dict] = {}
    out: list[dict] = []
    for permit in sorted(permits, key=_rank_key):
        key = (permit["source"],
               re.sub(r"\s+", " ", permit["description"].lower()),
               permit["estprojectcost"])
        if key in seen and permit["description"]:
            seen[key]["also_filed_as"].append(permit["permitnum"])
        else:
            seen[key] = permit
            out.append(permit)
    return out


def _fetch_exact(address_norm: str) -> list[dict]:
    permits = []
    for source, ds in DATASETS.items():
        rows = _query(ds, f"upper(originaladdress1) = '{address_norm}'")
        permits += [normalize_permit(r, source) for r in rows]
    return permits


def _fetch_fuzzy(address_norm: str) -> list[dict]:
    parts = address_norm.split()
    if len(parts) < 2 or not parts[0].isdigit():
        return []
    street = " ".join(parts[1:])
    permits = []
    for source, ds in DATASETS.items():
        rows = _query(
            ds,
            f"upper(originaladdress1) like '%{parts[0]}%{street}%'",
            limit=20)
        permits += [normalize_permit(r, source) for r in rows]
    return permits


def _fetch_nearby(lat: float, lon: float, exclude_address: str,
                  radius_m: int = 400, limit: int = 10) -> list[dict]:
    nearby = []
    for source, ds in DATASETS.items():
        rows = _query(
            ds,
            f"within_circle(location1, {lat}, {lon}, {radius_m}) "
            "AND applieddate IS NOT NULL",
            limit=50, order="applieddate DESC")
        for row in rows:
            permit = normalize_permit(row, source)
            if normalize_address(permit["address"]) == exclude_address:
                continue
            if (permit["status"] or "").strip().lower() in _CLOSED:
                continue
            nearby.append(permit)
    nearby = dedupe(nearby)
    nearby.sort(key=_rank_key)
    return nearby[:limit]


def lookup(address: str, include_nearby: bool = True) -> dict:
    """PermitResult for an address. Exact match, fuzzy fallback, radius."""
    address_norm = normalize_address(address)
    permits = _fetch_exact(address_norm)
    matched_on = "address"
    if not permits:
        permits = _fetch_fuzzy(address_norm)
    permits = dedupe(permits)
    permits.sort(key=_rank_key)
    permits = permits[:10]

    nearby: list[dict] = []
    if include_nearby and permits:
        anchor = next((p for p in permits
                       if p["lat"] is not None and p["lon"] is not None),
                      None)
        if anchor:
            try:
                nearby = _fetch_nearby(anchor["lat"], anchor["lon"],
                                       address_norm)
            except Exception:
                nearby = []  # nearby is garnish; never fail the card on it
    if not permits and nearby:
        matched_on = "radius"

    return {
        "query_address": address,
        "normalized_address": address_norm,
        "matched_on": matched_on,
        "permits": permits,
        "nearby": nearby,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "datasets": DATASETS,
    }


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        raise SystemExit(2)
    result = lookup(args[0])
    if "--write-cache" in sys.argv:
        from src import cache
        path = cache.save("socrata", args[0], result)
        print(f"cached -> {path}", file=sys.stderr)
    print(json.dumps(result, indent=2))
