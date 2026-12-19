"""Fetch hourly electricity demand from the EIA open data API and store it untouched.

One fetch makes one folder: the API's response pages exactly as they arrived, plus a
manifest with a SHA-256 for each page. Nothing here cleans, fills or drops data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
PAGE_SIZE = 5000  # the most rows the API returns per request
HOUR = "%Y-%m-%dT%H"

Get = Callable[[str], bytes]


class IngestError(Exception):
    """The fetch or the stored copy can't be trusted. Messages never contain the API key."""


def window(start: date, days: int) -> tuple[str, str]:
    """First and last UTC hour of the period, in the API's format. The end is inclusive."""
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


def http_get(url: str) -> bytes:
    try:
        # No custom User-Agent: EIA's edge refuses client names it doesn't know (403),
        # but accepts the standard library's own.
        with urlopen(Request(url), timeout=60) as r:
            return r.read()
    except Exception as e:  # re-raised without the URL, which holds the key
        raise IngestError(f"request failed: {type(e).__name__}: {getattr(e, 'reason', '')}") from None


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
    raw_root = Path(raw_root)
    raw_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=raw_root, prefix=".partial-"))
    try:
        pages, offset, total = [], 0, None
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
            name = f"page-{len(pages):04d}.json"
            (tmp / name).write_bytes(body)
            pages.append(
                {"file": name, "sha256": hashlib.sha256(body).hexdigest(), "rows": len(rows), "offset": offset}
            )
            offset += len(rows)
        if offset != total:
            raise IngestError(f"fetched {offset} rows but the API reported {total}")
        manifest = {
            "source": "U.S. Energy Information Administration, Hourly Electric Grid Monitor",
            "endpoint": ENDPOINT,
            "query": dict(_params(start_s, end_s, 0, page_size)[:-2]),  # no key, no paging
            "start": start_s,
            "end": end_s,
            "timezone": "UTC",
            "fetched_at_utc": fetched_at,
            "total_reported": total,
            "rows_fetched": offset,
            "pages": pages,
        }
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        final = raw_root / f"demand_{start_s}_{end_s}_{fetched_at}"
        os.rename(tmp, final)
        return final
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def load_run(run_dir: Path) -> list[dict]:
    """Read a stored fetch back, checking each page against its recorded hash.

    Each row gains source_page and source_index, so it can be traced to where it came from.
    """
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    rows: list[dict] = []
    for page in manifest["pages"]:
        body = (run_dir / page["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != page["sha256"]:
            raise IngestError(f"{page['file']} has changed since it was fetched")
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
