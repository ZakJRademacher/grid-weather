"""Give each balancing authority one temperature per hour and join it to demand.

The rules are in docs/METHOD.md. Demand passes through unchanged; the join's report checks
that no demand was lost or counted twice.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from . import clean, eia, mapping, noaa

MIN_WEIGHT = 0.5
WHOLE = 1 - 1e-9


def ba_temperature(temperatures: list[dict], station_map: list[dict], start: date, days: int,
                   min_weight: float = MIN_WEIGHT) -> list[dict]:
    """Weighted average temperature per balancing authority and hour, with its coverage."""
    hours = [h.strftime(clean.HOUR) for h in clean._hours(start, days)]
    weights: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for m in station_map:
        weights[m["respondent"]]  # an area with no matched city still appears
        if m["station"]:
            weights[m["respondent"]][m["station"]] += m["weight"]
    readings = {(t["station"], t["hour"]): t for t in temperatures if t["temperature_c"] is not None}
    out = []
    for resp in sorted(weights):
        for h in hours:
            present = filled = total = 0.0
            n = 0
            for station, w in weights[resp].items():
                t = readings.get((station, h))
                if t is None:
                    continue
                n += 1
                present += w
                total += w * t["temperature_c"]
                if t["status"] == "filled":
                    filled += w
            enough = present >= min_weight and n > 0
            out.append({
                "respondent": resp, "hour": h,
                "temperature_c": total / present if enough else None,
                "temperature_status": "missing" if not enough else "complete" if present >= WHOLE else "partial",
                "weight_present": present, "weight_filled": filled,
                "stations_expected": len(weights[resp]), "stations_present": n,
            })
    return out


def join_demand(ba_temps: list[dict], demand: list[dict], start: date, days: int) -> tuple[list[dict], dict]:
    """One row per balancing authority and hour: demand as cleaned, plus temperature."""
    temps = {(t["respondent"], t["hour"]): t for t in ba_temps}
    mapped = {t["respondent"] for t in ba_temps if t["stations_expected"] > 0}
    rows = []
    demand_in = 0.0
    for d in demand:
        if d["kind"] != "balancing_authority":
            continue
        demand_in += d["demand_mwh"] or 0.0
        t = temps.get((d["respondent"], d["hour"]))
        rows.append({
            "respondent": d["respondent"], "hour": d["hour"],
            "demand_mwh": d["demand_mwh"], "demand_status": d["status"],
            "temperature_c": t["temperature_c"] if t else None,
            "temperature_status": t["temperature_status"] if t else "missing",
            "weight_present": t["weight_present"] if t else 0.0,
            "weight_filled": t["weight_filled"] if t else 0.0,
            "stations_expected": t["stations_expected"] if t else 0,
            "stations_present": t["stations_present"] if t else 0,
        })
    authorities = sorted({r["respondent"] for r in rows})
    status = defaultdict(int)
    for r in rows:
        status[r["temperature_status"]] += 1
    report = {
        "rows": len(rows),
        "authorities": len(authorities),
        "hours_expected": days * 24,
        "demand_mwh_in": demand_in,
        "demand_mwh_out": sum(r["demand_mwh"] or 0.0 for r in rows),
        "temperature_complete": status["complete"],
        "temperature_partial": status["partial"],
        "temperature_missing": status["missing"],
        "hours_with_both": sum(1 for r in rows if r["demand_mwh"] is not None and r["temperature_c"] is not None),
        "authorities_without_stations": [a for a in authorities if a not in mapped],
    }
    if len({(r["respondent"], r["hour"]) for r in rows}) != len(rows) or len(rows) != len(authorities) * days * 24:
        raise clean.CleanError("the join did not produce exactly one row per authority and hour")
    if report["demand_mwh_in"] != report["demand_mwh_out"]:
        raise clean.CleanError("the join changed the demand total")
    return rows, report


MAX_MISSING_SHARE = 0.05  # a matched station may lack temperature for at most this share of hours


def gappy_stations(weather_report: dict, hours: int, max_share: float = MAX_MISSING_SHARE) -> dict[str, int]:
    """Stations whose temperature is missing for more than max_share of the period's hours."""
    return {s: r["hours_missing"] for s, r in weather_report.items() if r["hours_missing"] > max_share * hours}


def _station_files(noaa_root: Path, stations: list[str], year: int, reuse: bool) -> tuple[dict[str, Path], list[str]]:
    """Which stored fetch holds each station's file for the year, fetching what is not held.

    Returns station -> run folder, and the stations NOAA has no file for.
    """
    where: dict[str, Path] = {}
    no_file: set[str] = set()
    if reuse:
        for run in sorted(noaa_root.glob("observations_*")):  # later fetches win
            manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
            if manifest["year"] != year:
                continue
            for s in manifest["stations_requested"]:
                if s in manifest["stations_missing"]:
                    no_file.add(s)
                    where.pop(s, None)
                else:
                    where[s] = run
                    no_file.discard(s)
    need = [s for s in stations if s not in where and s not in no_file]
    if need:
        try:
            run = noaa.fetch_observations(need, year, noaa_root)
        except noaa.NoStationFiles:
            no_file.update(need)  # nothing to store, so nothing was written
        else:
            missing = set(json.loads((run / "manifest.json").read_text(encoding="utf-8"))["stations_missing"])
            for s in need:
                if s in missing:
                    no_file.add(s)
                else:
                    where[s] = run
    return {s: where[s] for s in stations if s in where}, sorted(s for s in stations if s in no_file)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch the mapped stations, clean, and join weather to demand.")
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--raw", type=Path, default=Path("data/raw"))
    p.add_argument("--out", type=Path, default=Path("data/processed"))
    p.add_argument("--cities", type=Path, default=Path("reference/ba_cities.csv"))
    p.add_argument("--reuse-weather", action="store_true", help="use the latest stored station files if they cover the map")
    args = p.parse_args(argv)

    last_day = args.start + timedelta(days=args.days - 1)
    if last_day.year != args.start.year:
        # Station files are per calendar year and only the start year's are loaded.
        raise SystemExit("the period must sit inside one calendar year")
    reference_run = mapping.latest_reference(args.raw / "reference")
    start_s, end_s = eia.window(args.start, args.days)
    eia_run = clean._latest(args.raw / "eia", "demand_", {"start": start_s, "end": end_s})

    # Match, fetch and clean; reject any matched station without enough temperature; repeat.
    rejected: dict[str, int] = {}
    loaded: dict[Path, list[dict]] = {}
    runs_used: set[str] = set()
    while True:
        station_map = mapping.station_map_from(reference_run, args.cities, exclude=set(rejected))
        stations = sorted({m["station"] for m in station_map if m["station"]})
        where, missing_files = _station_files(args.raw / "noaa", stations, args.start.year, args.reuse_weather or bool(rejected))
        readings = []
        for run in sorted(set(where.values())):
            if run not in loaded:
                loaded[run] = noaa.load_temperatures(run, args.start, args.days, pad_hours=clean.PAD_HOURS)
            readings += [r for r in loaded[run] if where.get(r["STATION"]) == run]
        runs_used = {run.name for run in where.values()}
        temps, t_report = clean.clean_temperatures(readings, stations, args.start, args.days)
        gappy = gappy_stations(t_report, args.days * 24)
        if not gappy:
            break
        rejected.update(gappy)

    demand, d_report = clean.clean_demand(eia.load_run(eia_run), args.start, args.days)
    ba_rows, j_report = join_demand(ba_temperature(temps, station_map, args.start, args.days), demand, args.start, args.days)
    report = {
        "period": {"start": start_s, "end": end_s, "timezone": "UTC"},
        "sources": {"eia": eia_run.name, "noaa": sorted(runs_used), "reference": reference_run.name},
        "station_map": {
            "cities": len(station_map),
            "cities_without_station": [f"{m['respondent']}: {m['place']}" for m in station_map if not m["station"]],
            "stations": len(stations),
            "stations_without_file": missing_files,
            "stations_rejected_for_gaps": dict(sorted(rejected.items())),
        },
        "weather_totals": {k: sum(v[k] for v in t_report.values())
                           for k in ("readings", "rejected_quality", "rejected_range", "hours_observed", "hours_filled", "hours_missing")},
        "weather": t_report,
        "demand": d_report,
        "demand_reconciliation": clean.reconcile_demand(demand),
        "join": j_report,
    }
    out = clean.write_processed(
        args.out, temps, demand, report, name=f"{args.start.isoformat()}_{args.days}d",
        extra={"ba_hourly": ba_rows, "station_map": station_map},
    )
    print(f"Written to {out}")
    print(json.dumps({k: v for k, v in report.items() if k != "weather"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
