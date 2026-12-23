"""Fetch NOAA hourly station observations (GHCNh) and store them untouched.

NOAA publishes one file per station per year. A fetch stores those files exactly as they
arrived. Loading reads the temperature rows for a period; it keeps rows with no temperature
and counts gaps rather than filling them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from .rawstore import Get, IngestError, NotFound, RawWriter, http_get, read_verified


class NoStationFiles(IngestError):
    """NOAA has no file for any of the stations asked for."""

BASE = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/"
STATION_LIST_URL = BASE + "doc/ghcnh-station-list.csv"
SOURCE = "NOAA National Centers for Environmental Information, Global Historical Climatology Network hourly (GHCNh)"
STATION_ID = re.compile(r"^[A-Z0-9_-]{11}$")
PARQUET_MAGIC = b"PAR1"  # a parquet file starts and ends with these four bytes


def observations_url(station: str, year: int) -> str:
    return f"{BASE}access/by-year/{year}/parquet/GHCNh_{station}_{year}.parquet"


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


def fetch_station_list(raw_root: Path, get: Get = http_get, now: datetime | None = None) -> Path:
    """Store NOAA's list of stations (id, position, name), needed to match stations to grid regions."""
    stamp = _stamp(now)
    with RawWriter(raw_root) as w:
        body = get(STATION_LIST_URL)
        if not body.startswith(b"GHCN_ID,"):
            raise IngestError("the station list does not start with the expected header")
        w.add("ghcnh-station-list.csv", body, url=STATION_LIST_URL)
        return w.commit(f"stations_{stamp}", {"source": SOURCE, "fetched_at_utc": stamp})


def fetch_observations(
    stations: list[str], year: int, raw_root: Path, get: Get = http_get, now: datetime | None = None
) -> Path:
    """Store each station's file for the year in a new folder under raw_root and return it.

    A station NOAA has no file for is recorded in the manifest as missing. Anything else
    going wrong stops the fetch and leaves nothing behind.
    """
    for s in stations:
        if not STATION_ID.match(s):
            raise IngestError(f"not a valid station id: {s!r}")
    stamp = _stamp(now)
    missing: list[str] = []
    with RawWriter(raw_root) as w:
        for s in stations:
            url = observations_url(s, year)
            try:
                body = get(url)
            except NotFound:
                missing.append(s)
                continue
            except IngestError as e:
                raise IngestError(f"station {s}: {e}") from None
            if len(body) < 12 or body[:4] != PARQUET_MAGIC or body[-4:] != PARQUET_MAGIC:
                raise IngestError(f"station {s}: the answer is not a parquet file")
            w.add(f"GHCNh_{s}_{year}.parquet", body, station=s, url=url)
        if not w.entries:
            raise NoStationFiles(f"no station had a file for {year}")
        return w.commit(
            f"observations_{year}_{stamp}",
            {
                "source": SOURCE,
                "year": year,
                "timezone": "UTC",
                "fetched_at_utc": stamp,
                "stations_requested": list(stations),
                "stations_missing": missing,
            },
        )


def load_temperatures(run_dir: Path, start: date, days: int, pad_hours: int = 0) -> list[dict]:
    """Every row in the period from every stored station file, checked against its fingerprint.

    Rows with no temperature are kept. source_file and source_row say where each row came from.
    pad_hours widens the period at both ends, for cleaning that needs readings just outside it.
    """
    run_dir = Path(run_dir)
    manifest, files = read_verified(run_dir)
    first = datetime(start.year, start.month, start.day)
    pad = timedelta(hours=pad_hours)
    lo = (first - pad).strftime("%Y-%m-%dT%H:%M:%S")
    hi = (first + timedelta(days=days) + pad).strftime("%Y-%m-%dT%H:%M:%S")
    con = duckdb.connect()
    rows: list[dict] = []
    try:
        for entry, _ in files:
            cur = con.execute(
                "select STATION, DATE, temperature, temperature_Quality_Code, temperature_Report_Type,"
                " file_row_number as source_row"
                " from read_parquet(?, file_row_number = true)"
                " where DATE >= ? and DATE < ? order by file_row_number",
                [str(run_dir / entry["file"]), lo, hi],
            )
            names = [d[0] for d in cur.description]
            for values in cur.fetchall():
                rows.append({**dict(zip(names, values)), "source_file": entry["file"]})
    finally:
        con.close()
    return rows


def summarise_temperatures(rows: list[dict], stations: list[str], start: date, days: int) -> dict:
    """Per station: what arrived and which clock hours have no temperature. Nothing is filled.

    An hour counts as covered if any reading falls inside it. Which reading stands for the
    hour is a cleaning decision, made later.
    """
    hours = days * 24
    out = {}
    for s in stations:
        mine = [r for r in rows if r["STATION"] == s]
        covered = {r["DATE"][:13] for r in mine if r["temperature"] is not None}
        out[s] = {
            "rows": len(mine),
            "rows_without_temperature": sum(1 for r in mine if r["temperature"] is None),
            "hours_expected": hours,
            "hours_with_temperature": len(covered),
            "hours_without_temperature": hours - len(covered),
        }
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch NOAA hourly station files and store them untouched.")
    p.add_argument("--stations", nargs="+", required=True, help="GHCN station ids, e.g. USW00012960")
    p.add_argument("--start", required=True, type=date.fromisoformat, help="first day to summarise, YYYY-MM-DD (UTC)")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--out", type=Path, default=Path("data/raw/noaa"))
    p.add_argument("--station-list", action="store_true", help="also store NOAA's station list")
    args = p.parse_args(argv)
    if (args.start + timedelta(days=args.days - 1)).year != args.start.year:
        # Station files are per calendar year and only the start year's is fetched.
        raise SystemExit("the period must sit inside one calendar year")
    if args.station_list:
        print(f"Station list stored in {fetch_station_list(args.out)}")
    run = fetch_observations(args.stations, args.start.year, args.out)
    print(f"Stored in {run}")
    rows = load_temperatures(run, args.start, args.days)
    print(json.dumps(summarise_temperatures(rows, args.stations, args.start, args.days), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
