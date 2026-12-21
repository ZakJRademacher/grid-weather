"""Match each balancing authority's cities to weather stations.

Inputs: the hand-made city table (reference/ba_cities.csv), Census populations and
positions, and NOAA's station list and inventory. The rules are in docs/METHOD.md.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .rawstore import Get, IngestError, RawWriter, http_get, read_verified

NOAA_DOC = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/"
# name -> (url, the bytes a genuine copy starts with)
REFERENCE_FILES = {
    "sub-est2025.csv": (
        "https://www2.census.gov/programs-surveys/popest/datasets/2020-2025/cities/totals/sub-est2025.csv",
        b"SUMLEV,STATE,",
    ),
    "2020_Gaz_place_national.zip": (
        "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/2020_Gaz_place_national.zip",
        b"PK",
    ),
    "ghcnh-station-list.csv": (NOAA_DOC + "ghcnh-station-list.csv", b"GHCN_ID,"),
    "ghcnh-inventory.txt": (NOAA_DOC + "ghcnh-inventory.txt", b"GHCNh_ID"),
}
ACTIVE_YEAR = 2025
MIN_OBSERVATIONS_PER_MONTH = 600
MAX_STATION_KM = 60.0
EARTH_RADIUS_KM = 6371.0088
MAP_COLUMNS = ["respondent", "place", "state", "basis", "population", "latitude", "longitude",
               "station", "station_name", "distance_km", "weight"]


class MappingError(Exception):
    """The city table and the reference data do not fit together."""


def fetch_reference(raw_root: Path, get: Get = http_get, now: datetime | None = None) -> Path:
    """Store the Census and NOAA reference files untouched in one dated folder."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    with RawWriter(raw_root) as w:
        for name, (url, magic) in REFERENCE_FILES.items():
            body = get(url)
            if not body.startswith(magic):
                raise IngestError(f"{name} does not start as expected")
            w.add(name, body, url=url)
        return w.commit(f"reference_{stamp}", {"fetched_at_utc": stamp})


def parse_places(body: bytes) -> dict[tuple[str, str], dict]:
    """Census incorporated places: (name, state name) -> geoid and 2020 population base."""
    places: dict[tuple[str, str], dict] = {}
    for row in csv.DictReader(io.StringIO(body.decode("latin-1"))):
        if row["SUMLEV"] != "162":
            continue
        key = (row["NAME"], row["STNAME"])
        # A few names repeat within a state. Such a name can't be used in the city table.
        places[key] = None if key in places else {
            "geoid": row["STATE"] + row["PLACE"], "population": int(row["ESTIMATESBASE2020"])}
    return places


def parse_gazetteer(body: bytes) -> dict[str, tuple[float, float]]:
    """Census gazetteer: geoid -> (latitude, longitude) of the place's internal point."""
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in next(reader)]
    g, lat, lon = header.index("GEOID"), header.index("INTPTLAT"), header.index("INTPTLONG")
    return {r[g]: (float(r[lat]), float(r[lon])) for r in reader if len(r) > lon}


def parse_stations(body: bytes) -> list[dict]:
    out = []
    for row in csv.DictReader(io.StringIO(body.decode("utf-8", "replace"))):
        out.append({"id": row["GHCN_ID"], "lat": float(row["LATITUDE"]), "lon": float(row["LONGITUDE"]),
                    "name": row["NAME"].strip(), "icao": row["ICAO"].strip()})
    return out


def parse_active(body: bytes, year: int = ACTIVE_YEAR, minimum: int = MIN_OBSERVATIONS_PER_MONTH) -> set[str]:
    """Stations with at least `minimum` observations in every month of `year`."""
    wanted = str(year).encode()
    active = set()
    for line in body.splitlines():
        parts = line.split()
        if len(parts) == 14 and parts[1] == wanted and all(int(n) >= minimum for n in parts[2:]):
            active.add(parts[0].decode())
    return active


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def read_cities(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_overrides(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    with open(path, newline="", encoding="utf-8") as f:
        return {(r["place"], r["state"]): (float(r["latitude"]), float(r["longitude"])) for r in csv.DictReader(f)}


def build_station_map(cities, places, points, stations, active, max_km: float = MAX_STATION_KM,
                      overrides: dict | None = None, exclude: frozenset | set = frozenset()) -> list[dict]:
    """One row per city: its population, nearest eligible station, and weight in its area.

    overrides replaces the Census position for named places where that position is misleading.
    exclude names stations rejected for lacking temperature (see METHOD.md, third amendment).
    """
    eligible = [s for s in stations
                if s["id"].startswith("US") and s["icao"] and s["id"] in active and s["id"] not in exclude]
    rows = []
    for c in cities:
        place = places.get((c["place"], c["state"]))
        if place is None or place["geoid"] not in points:
            raise MappingError(f"{c['place']}, {c['state']} is missing from the Census files, or names two places")
        lat, lon = (overrides or {}).get((c["place"], c["state"]), points[place["geoid"]])
        best = min(eligible, key=lambda s: haversine_km(lat, lon, s["lat"], s["lon"]), default=None)
        km = haversine_km(lat, lon, best["lat"], best["lon"]) if best else None
        matched = best is not None and km <= max_km
        rows.append({
            "respondent": c["respondent"], "place": c["place"], "state": c["state"], "basis": c["basis"],
            "population": place["population"], "latitude": lat, "longitude": lon,
            "station": best["id"] if matched else None,
            "station_name": best["name"] if matched else None,
            "distance_km": km if matched else None,
            "weight": 0.0,
        })
    totals: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["station"]:
            totals[r["respondent"]] += r["population"]
    for r in rows:
        if r["station"]:
            r["weight"] = r["population"] / totals[r["respondent"]]
    return rows


def latest_reference(raw_root: Path) -> Path:
    runs = sorted(p for p in Path(raw_root).glob("reference_*") if p.is_dir())
    if not runs:
        raise IngestError(f"no reference files under {raw_root}; run with --fetch first")
    return runs[-1]


def station_map_from(reference_run: Path, cities_path: Path, exclude: frozenset | set = frozenset()) -> list[dict]:
    _, files = read_verified(reference_run)
    body = {entry["file"]: data for entry, data in files}
    return build_station_map(
        read_cities(cities_path),
        parse_places(body["sub-est2025.csv"]),
        parse_gazetteer(body["2020_Gaz_place_national.zip"]),
        parse_stations(body["ghcnh-station-list.csv"]),
        parse_active(body["ghcnh-inventory.txt"]),
        overrides=read_overrides(Path(cities_path).with_name("place_position_overrides.csv")),
        exclude=exclude,
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Match balancing authorities' cities to weather stations.")
    p.add_argument("--fetch", action="store_true", help="download the Census and NOAA reference files first")
    p.add_argument("--raw", type=Path, default=Path("data/raw/reference"))
    p.add_argument("--cities", type=Path, default=Path("reference/ba_cities.csv"))
    args = p.parse_args(argv)
    if args.fetch:
        print(f"Reference files stored in {fetch_reference(args.raw)}")
    rows = station_map_from(latest_reference(args.raw), args.cities)
    unmatched = [f"{r['respondent']}: {r['place']}, {r['state']}" for r in rows if not r["station"]]
    print(json.dumps({
        "cities": len(rows),
        "matched": len(rows) - len(unmatched),
        "distinct_stations": len({r["station"] for r in rows if r["station"]}),
        "unmatched": unmatched,
        "farthest_km": sorted(((round(r["distance_km"], 1), r["place"], r["station_name"])
                               for r in rows if r["station"]), reverse=True)[:8],
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
