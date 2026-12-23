"""Fetch hourly electricity demand from the EIA open data API and store it untouched.

One fetch makes one folder: the API's response pages exactly as they arrived, plus a
manifest with a SHA-256 for each page. Nothing here cleans, fills or drops data.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from .rawstore import Get, IngestError, RawWriter, http_get, read_verified

ENDPOINT = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
PAGE_SIZE = 5000  # the most rows the API returns per request
HOUR = "%Y-%m-%dT%H"


def window(start: date, days: int) -> tuple[str, str]:
    """First and last UTC hour stamp of the period, in the API's format. The end is inclusive.

    EIA stamps each hour by its end (form EIA-930: "hourly integrated values ... by hour
    ending time"), so the stamp 2025-01-01T00 holds the energy used from 23:00 to 00:00.
    The stamps are kept as published and never shifted.
    """
    first = datetime(start.year, start.month, start.day)
    last = first + timedelta(days=days) - timedelta(hours=1)
    return first.strftime(HOUR), last.strftime(HOUR)


def _params(start: str, end: str, offset: int, length: int) -> list[tuple[str, str]]:
    return [
        ("frequency", "hourly"),
        ("data[0]", "value"),
        ("facets[type][]", "D"),  # D = demand
        ("start", start),
        ("end", end),
        # A fixed order, so page boundaries are the same on every request.
        ("sort[0][column]", "period"),
        ("sort[0][direction]", "asc"),
        ("sort[1][column]", "respondent"),
        ("sort[1][direction]", "asc"),
        ("offset", str(offset)),
        ("length", str(length)),
    ]


def fetch_demand(
    start: date,
    days: int,
    api_key: str,
    raw_root: Path,
    get: Get = http_get,
    page_size: int = PAGE_SIZE,
    now: datetime | None = None,
) -> Path:
    """Fetch every page for the period into a new folder under raw_root and return it.

    The folder only appears if the number of rows fetched equals the total the API reported.
    """
    start_s, end_s = window(start, days)
    fetched_at = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    with RawWriter(raw_root, entries_key="pages") as w:
        offset, total = 0, None
        while total is None or offset < total:
            params = _params(start_s, end_s, offset, page_size)
            body = get(ENDPOINT + "?" + urlencode([("api_key", api_key)] + params))
            try:
                response = json.loads(body)["response"]
                rows, total = response["data"], int(response["total"])
            except (ValueError, KeyError, TypeError):
                raise IngestError(f"unexpected answer from the API at offset {offset}") from None
            if not rows:
                break
            if api_key.encode() in body:
                # EIA does not repeat the key in its answers. If that ever changes, stop
                # before it is written to disk.
                raise IngestError("the API's answer contains the key; nothing was stored")
            w.add(f"page-{len(w.entries):04d}.json", body, rows=len(rows), offset=offset)
            offset += len(rows)
        if offset != total:
            raise IngestError(f"fetched {offset} rows but the API reported {total}")
        return w.commit(
            f"demand_{start_s}_{end_s}_{fetched_at}",
            {
                "source": "U.S. Energy Information Administration, Hourly Electric Grid Monitor",
                "endpoint": ENDPOINT,
                "query": dict(_params(start_s, end_s, 0, page_size)[:-2]),  # no key, no paging
                "start": start_s,
                "end": end_s,
                "timezone": "UTC",
                "fetched_at_utc": fetched_at,
                "total_reported": total,
                "rows_fetched": offset,
            },
        )


def load_run(run_dir: Path) -> list[dict]:
    """Read a stored fetch back, checking each page against its recorded hash.

    Each row gains source_page and source_index, so it can be traced to where it came from.
    """
    manifest, pages = read_verified(run_dir, entries_key="pages")
    rows: list[dict] = []
    for page, body in pages:
        for i, row in enumerate(json.loads(body)["response"]["data"]):
            rows.append({**row, "source_page": page["file"], "source_index": i})
    if len(rows) != manifest["rows_fetched"]:
        raise IngestError(f"loaded {len(rows)} rows but the manifest records {manifest['rows_fetched']}")
    return rows


def summarise(rows: list[dict], start: date, days: int) -> dict:
    """Count what arrived, including what is wrong with it. Nothing is corrected here."""
    first = datetime(start.year, start.month, start.day)
    hours = {(first + timedelta(hours=h)).strftime(HOUR) for h in range(days * 24)}
    seen = Counter((r["period"], r["respondent"]) for r in rows)
    respondents = {r["respondent"] for r in rows}
    in_window = {k for k in seen if k[0] in hours}
    return {
        "rows": len(rows),
        "respondents": len(respondents),
        "hours_expected": len(hours),
        "duplicate_rows": sum(n - 1 for n in seen.values()),
        "missing_respondent_hours": len(respondents) * len(hours) - len(in_window),
        "empty_values": sum(1 for r in rows if r.get("value") in (None, "")),
        "rows_outside_window": sum(n for k, n in seen.items() if k[0] not in hours),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch hourly EIA demand and store it untouched.")
    p.add_argument("--start", required=True, type=date.fromisoformat, help="first day, YYYY-MM-DD (UTC)")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--out", type=Path, default=Path("data/raw/eia"))
    args = p.parse_args(argv)
    key = os.environ.get("EIA_API_KEY")
    if not key:
        print("Set EIA_API_KEY first (free key: https://www.eia.gov/opendata/register.php).", file=sys.stderr)
        return 2
    run = fetch_demand(args.start, args.days, key, args.out)
    print(f"Stored in {run}")
    print(json.dumps(summarise(load_run(run), args.start, args.days), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
