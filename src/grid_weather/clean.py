"""Turn raw readings into one value per station (or respondent) per UTC hour.

The rules are written in docs/METHOD.md and were fixed before this ran on real data.
Nothing is dropped silently: every hour in the period appears once with a status, and the
report's counts must add up or cleaning stops.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from . import eia, noaa
from .rawstore import IngestError

HOUR = "%Y-%m-%dT%H"
MAX_FILL_HOURS = 3
PAD_HOURS = MAX_FILL_HOURS + 2  # far enough outside the period to find a gap's other side
ROUTINE_REPORT = "FM15"
# NOAA's codes for "passed" or "corrected by a validator". Anything else is rejected.
GOOD_QUALITY = {None, "", "0", "1", "4", "5", "9", "A", "U", "P", "I", "M", "R"}
# EIA's own totals, published alongside the balancing authorities.
EIA_TOTALS = {"US48", "CAL", "CAR", "CENT", "FLA", "MIDA", "MIDW", "NE", "NW", "NY", "SE", "SW", "TEN", "TEX"}


class CleanError(Exception):
    """The counts do not add up; the output can't be trusted."""


def _hours(start: date, days: int) -> list[datetime]:
    first = datetime(start.year, start.month, start.day)
    return [first + timedelta(hours=h) for h in range(days * 24)]


def clean_temperatures(
    rows: list[dict], stations: list[str], start: date, days: int, max_fill: int = MAX_FILL_HOURS
) -> tuple[list[dict], dict]:
    """One temperature per station per hour, with a status, plus a report of the counts.

    rows may reach outside the period; those readings are only used to fill gaps at its edges.
    """
    hours = _hours(start, days)
    in_period = set(hours)
    candidates: dict[tuple[str, datetime], list[tuple]] = defaultdict(list)
    counts = {s: defaultdict(int) for s in stations}
    for r in rows:
        s = r["STATION"]
        if s not in counts:
            continue
        when = datetime.fromisoformat(r["DATE"])
        hour = (when + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
        counted = hour in in_period
        if r["temperature"] is None:
            counts[s]["rows_without_temperature"] += counted
            continue
        counts[s]["readings"] += counted
        if r["temperature_Quality_Code"] not in GOOD_QUALITY:
            counts[s]["rejected_quality"] += counted
            continue
        offset = round((when - hour).total_seconds() / 60)
        rank = (0 if r["temperature_Report_Type"] == ROUTINE_REPORT else 1, abs(offset), r["source_row"])
        candidates[s, hour].append((rank, offset, r))

    hourly: list[dict] = []
    report: dict = {}
    for s in stations:
        chosen = {h: min(c, key=lambda x: x[0]) for (st, h), c in candidates.items() if st == s}
        station_rows = []
        for h in hours:
            row = {
                "station": s, "hour": h.strftime(HOUR), "temperature_c": None, "status": "missing",
                "readings_in_hour": len(candidates.get((s, h), ())), "report_type": None,
                "minutes_from_hour": None, "source_file": None, "source_row": None,
            }
            if h in chosen:
                _, offset, r = chosen[h]
                row.update(
                    temperature_c=r["temperature"], status="observed",
                    report_type=r["temperature_Report_Type"], minutes_from_hour=offset,
                    source_file=r["source_file"], source_row=r["source_row"],
                )
            station_rows.append(row)
        # Fill short gaps along a straight line between the real readings on either side.
        i = 0
        while i < len(hours):
            if hours[i] in chosen:
                i += 1
                continue
            j = i
            while j < len(hours) and hours[j] not in chosen:
                j += 1
            before, after = hours[i] - timedelta(hours=1), hours[j - 1] + timedelta(hours=1)
            # The gap may run past the period's edge: find where it really starts and ends.
            while before not in chosen and hours[i] - before <= timedelta(hours=max_fill):
                before -= timedelta(hours=1)
            while after not in chosen and after - hours[j - 1] <= timedelta(hours=max_fill):
                after += timedelta(hours=1)
            gap = int((after - before).total_seconds() // 3600) - 1
            if before in chosen and after in chosen and gap <= max_fill:
                a, b = chosen[before][2]["temperature"], chosen[after][2]["temperature"]
                for k in range(i, j):
                    step = int((hours[k] - before).total_seconds() // 3600)
                    station_rows[k].update(temperature_c=a + (b - a) * step / (gap + 1), status="filled")
            i = j
        hourly.extend(station_rows)
        c = counts[s]
        status = defaultdict(int)
        for row in station_rows:
            status[row["status"]] += 1
        used = status["observed"]
        report[s] = {
            "readings": c["readings"],
            "rejected_quality": c["rejected_quality"],
            "used": used,
            "not_used": c["readings"] - c["rejected_quality"] - used,
            "rows_without_temperature": c["rows_without_temperature"],
            "hours_expected": len(hours),
            "hours_observed": status["observed"],
            "hours_filled": status["filled"],
            "hours_missing": status["missing"],
        }
        accepted = sum(len(v) for (st, h), v in candidates.items() if st == s and h in in_period)
        if accepted != c["readings"] - c["rejected_quality"] or report[s]["not_used"] < 0:
            raise CleanError(f"{s}: reading counts do not add up")
        if status["observed"] + status["filled"] + status["missing"] != len(hours):
            raise CleanError(f"{s}: hour counts do not add up")
    return hourly, report


def _demand_value(value) -> tuple[float | None, str]:
    if value is None or value == "":
        return None, "empty"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None, "invalid"
    if v != v or v < 0 or v in (float("inf"),):
        return None, "invalid"
    return v, "observed"


def clean_demand(rows: list[dict], start: date, days: int) -> tuple[list[dict], dict]:
    """One demand value per respondent per hour, with a status. Demand is never filled."""
    hours = [h.strftime(HOUR) for h in _hours(start, days)]
    in_period = set(hours)
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    names: dict[str, str] = {}
    outside = 0
    for r in rows:
        names.setdefault(r["respondent"], r.get("respondent-name"))
        if r["period"] not in in_period:
            outside += 1
            continue
        groups[r["respondent"], r["period"]].append(r)

    hourly: list[dict] = []
    status_counts = defaultdict(int)
    collapsed = 0
    for resp in sorted(names):
        kind = "eia_total" if resp in EIA_TOTALS else "balancing_authority"
        for h in hours:
            arrived = groups.get((resp, h), [])
            row = {
                "respondent": resp, "respondent_name": names[resp], "kind": kind, "hour": h,
                "demand_mwh": None, "status": "missing", "source_page": None, "source_index": None,
            }
            if arrived:
                collapsed += len(arrived) - 1
                first = arrived[0]
                if len({str(a["value"]) for a in arrived}) > 1:
                    row["status"] = "conflict"
                else:
                    row["demand_mwh"], row["status"] = _demand_value(first["value"])
                row["source_page"], row["source_index"] = first["source_page"], first["source_index"]
            status_counts[row["status"]] += 1
            hourly.append(row)
    report = {
        "rows_in": len(rows),
        "rows_outside_period": outside,
        "duplicate_rows_collapsed": collapsed,
        "respondents": len(names),
        "hours_expected": len(hours),
        **{k: status_counts[k] for k in ("observed", "empty", "invalid", "conflict", "missing")},
    }
    kept = report["observed"] + report["empty"] + report["invalid"] + report["conflict"]
    if len(rows) != outside + collapsed + kept or kept + report["missing"] != len(names) * len(hours):
        raise CleanError("demand counts do not add up")
    return hourly, report


def reconcile_demand(hourly: list[dict]) -> dict:
    """Compare three independent routes to the same national total, hour by hour.

    EIA publishes the lower-48 total, 13 regional totals and the balancing authorities
    separately. Only hours where every respondent has an observed value are compared.
    This reports the gaps; it does not judge them.
    """
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    incomplete = set()
    for r in hourly:
        if r["status"] != "observed":
            incomplete.add(r["hour"])
            continue
        route = "us48" if r["respondent"] == "US48" else "regions" if r["kind"] == "eia_total" else "authorities"
        sums[r["hour"]][route] += r["demand_mwh"]
    compared = [h for h in sums if h not in incomplete and len(sums[h]) == 3]
    total = lambda route: sum(sums[h][route] for h in compared)
    gap = lambda route: max((abs(sums[h][route] - sums[h]["us48"]) for h in compared), default=0.0)
    return {
        "hours_compared": len(compared),
        "us48_mwh": total("us48"),
        "regions_mwh": total("regions"),
        "balancing_authorities_mwh": total("authorities"),
        "largest_hourly_gap_regions_vs_us48_mwh": gap("regions"),
        "largest_hourly_gap_authorities_vs_us48_mwh": gap("authorities"),
    }


EXTRA_TABLES = {
    "ba_hourly": "respondent varchar, hour varchar, demand_mwh double, demand_status varchar,"
                 " temperature_c double, temperature_status varchar, weight_present double,"
                 " weight_filled double, stations_expected integer, stations_present integer",
    "station_map": "respondent varchar, place varchar, state varchar, basis varchar, population bigint,"
                   " latitude double, longitude double, station varchar, station_name varchar,"
                   " distance_km double, weight double",
}


def _bulk_insert(con, table: str, rows: list[dict], tmp: Path) -> None:
    """Load rows into a table in one pass, through a scratch file that is removed afterwards.

    A year is over a million rows; inserting them one at a time takes the better part of an
    hour. The table's own column types are used, so nothing is guessed from the values.
    """
    if not rows:
        return
    columns = {name: kind for name, kind, *_ in con.execute(f"describe {table}").fetchall()}
    if list(rows[0]) != list(columns):
        raise CleanError(f"rows for {table} have columns {list(rows[0])}, expected {list(columns)}")
    scratch = tmp / f".{table}.ndjson"
    with scratch.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    con.execute(
        f"insert into {table} by name select * from read_json(?, format='newline_delimited', columns=?)",
        [scratch.as_posix(), columns],
    )
    loaded = con.execute(f"select count(*) from {table}").fetchone()[0]
    scratch.unlink()
    if loaded != len(rows):
        raise CleanError(f"{table}: wrote {loaded} rows but had {len(rows)}")


def write_processed(out_root: Path, temperatures: list[dict], demand: list[dict], report: dict,
                    name: str = "clean", extra: dict[str, list[dict]] | None = None) -> Path:
    """Write the hourly tables and the report into out_root/name, replacing any earlier copy whole.

    extra holds further tables by name (see EXTRA_TABLES), each written as <name>.parquet.
    """
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=out_root, prefix=".partial-"))
    try:
        con = duckdb.connect()
        con.execute(
            "create table t(station varchar, hour varchar, temperature_c double, status varchar,"
            " readings_in_hour integer, report_type varchar, minutes_from_hour integer,"
            " source_file varchar, source_row bigint)"
        )
        con.execute(
            "create table d(respondent varchar, respondent_name varchar, kind varchar, hour varchar,"
            " demand_mwh double, status varchar, source_page varchar, source_index bigint)"
        )
        _bulk_insert(con, "t", temperatures, tmp)
        _bulk_insert(con, "d", demand, tmp)
        con.execute(f"copy (select * from t order by station, hour) to '{(tmp / 'temperature_hourly.parquet').as_posix()}' (format parquet)")
        con.execute(f"copy (select * from d order by respondent, hour) to '{(tmp / 'demand_hourly.parquet').as_posix()}' (format parquet)")
        for table, rows in (extra or {}).items():
            con.execute(f"create table {table}({EXTRA_TABLES[table]})")
            _bulk_insert(con, table, rows, tmp)
            con.execute(f"copy {table} to '{(tmp / (table + '.parquet')).as_posix()}' (format parquet)")
        con.close()
        (tmp / "clean_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        final = out_root / name
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
        return final
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _latest(root: Path, prefix: str, want: dict) -> Path:
    for run in sorted((p for p in root.glob(prefix + "*") if p.is_dir()), reverse=True):
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        if all(manifest.get(k) == v for k, v in want.items()):
            return run
    raise IngestError(f"no stored fetch under {root} matches {want}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Clean the latest stored fetches into hourly tables.")
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--raw", type=Path, default=Path("data/raw"))
    p.add_argument("--out", type=Path, default=Path("data/processed"))
    args = p.parse_args(argv)
    start_s, end_s = eia.window(args.start, args.days)
    eia_run = _latest(args.raw / "eia", "demand_", {"start": start_s, "end": end_s})
    noaa_run = _latest(args.raw / "noaa", "observations_", {"year": args.start.year})
    stations = json.loads((noaa_run / "manifest.json").read_text(encoding="utf-8"))["stations_requested"]
    temps, t_report = clean_temperatures(
        noaa.load_temperatures(noaa_run, args.start, args.days, pad_hours=PAD_HOURS), stations, args.start, args.days
    )
    demand, d_report = clean_demand(eia.load_run(eia_run), args.start, args.days)
    report = {
        "period": {"start": start_s, "end": end_s, "timezone": "UTC"},
        "sources": {"eia": eia_run.name, "noaa": noaa_run.name},
        "weather": t_report,
        "demand": d_report,
        "demand_reconciliation": reconcile_demand(demand),
    }
    out = write_processed(args.out, temps, demand, report, name=f"{args.start.isoformat()}_{args.days}d")
    print(f"Written to {out}")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
