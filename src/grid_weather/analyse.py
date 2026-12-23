"""Measure how each balancing authority's demand responds to cold and to heat.

The rules are in docs/METHOD.md ("Analysis rules") and were written before this ran on
real data. Nothing here changes the hourly tables: unusable hours are left out and counted.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

BALANCE_C = 18.0          # heating and cooling degrees are counted from here (65 F)
DAY_START_HOUR = 8        # a day runs 08:00 UTC to 07:59 UTC: night-time across the lower 48
MIN_WEIGHT = 0.8          # share of an area's population weight that must have reported
DEMAND_LOW, DEMAND_HIGH = 0.2, 5.0   # usable demand, as multiples of the area's median
MIN_HOURS_PER_DAY = 20
MIN_DAYS = 292            # 80% of a year
MIN_SLOPE_DAYS = 20       # days averaging at least 1 degree of that kind
MIN_DEGREE_DAYS = 100.0
PLACEBO_RUNS = 200
PLACEBO_SEED = 20251231
HOLDOUT_DAYS = range(15, 22)
REASONS = ("demand_not_observed", "demand_not_positive", "demand_out_of_range",
           "temperature_missing", "temperature_weak")


def daily(rows: list[dict], balance: float = BALANCE_C, spike_rule: bool = True,
          use_filled: bool = True) -> tuple[list[dict], dict]:
    """Turn joined hours into days per area, leaving out unusable hours and counting why.

    Returns the days (respondent, day, month, weekday, demand_mw, cold, heat, hours) and a
    report per respondent. An hour is EIA's stamp, which marks the end of the hour. With
    use_filled off, an hour whose temperature leans on any filled reading is left out too.
    """
    by_area: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_area[r["respondent"]].append(r)
    days: list[dict] = []
    report: dict[str, dict] = {}
    for area in sorted(by_area):
        hours = by_area[area]
        positive = [r["demand_mwh"] for r in hours
                    if r["demand_status"] == "observed" and r["demand_mwh"] is not None and r["demand_mwh"] > 0]
        median = statistics.median(positive) if positive else None
        excluded = dict.fromkeys(REASONS, 0)
        buckets: dict[date, list[tuple[float, float, float]]] = defaultdict(list)
        for r in hours:
            reason = _unusable(r, median, spike_rule)
            if not reason and not use_filled and r["weight_filled"] > 0:
                reason = "temperature_filled"
            if reason:
                excluded[reason] = excluded.get(reason, 0) + 1
                continue
            t = r["temperature_c"]
            start = datetime.strptime(r["hour"], "%Y-%m-%dT%H") - timedelta(hours=DAY_START_HOUR)
            buckets[start.date()].append((r["demand_mwh"], max(0.0, balance - t), max(0.0, t - balance)))
        short = 0
        for day in sorted(buckets):
            got = buckets[day]
            if len(got) < MIN_HOURS_PER_DAY:
                short += 1
                continue
            n = len(got)
            days.append({
                "respondent": area, "day": day.isoformat(), "month": day.month, "weekday": day.weekday(),
                "demand_mw": sum(g[0] for g in got) / n,
                "cold": sum(g[1] for g in got) / n,
                "heat": sum(g[2] for g in got) / n,
                "hours": n,
            })
        usable = sum(len(b) for b in buckets.values())
        if usable + sum(excluded.values()) != len(hours):
            raise ValueError(f"{area}: usable and excluded hours do not add up")
        report[area] = {"hours": len(hours), "usable_hours": usable, "excluded": excluded,
                        "days_dropped_short": short, "median_demand_mw": median}
    return days, report


def _unusable(r: dict, median: float | None, spike_rule: bool) -> str | None:
    """The first rule an hour fails, or None if it can be used."""
    d = r["demand_mwh"]
    if r["demand_status"] != "observed" or d is None:
        return "demand_not_observed"
    if d <= 0:
        return "demand_not_positive"
    if spike_rule and not (DEMAND_LOW * median <= d <= DEMAND_HIGH * median):
        return "demand_out_of_range"
    if r["temperature_status"] == "missing" or r["temperature_c"] is None:
        return "temperature_missing"
    if r["weight_present"] < MIN_WEIGHT:
        return "temperature_weak"
    return None


def _cells(days: list[dict], by_month: bool) -> dict[tuple, list[dict]]:
    cells: dict[tuple, list[dict]] = defaultdict(list)
    for d in days:
        cells[(d["month"] if by_month else 0, d["weekday"])].append(d)
    return cells


def _slopes(cells) -> dict:
    """Least-squares slopes of demand on cold and heat, from differences within each cell.

    cells is an iterable of lists of (cold, heat, demand).
    """
    shh = scc = shc = shy = scy = 0.0
    for cell in cells:
        n = len(cell)
        if n < 2:
            continue  # one day has nothing to be compared with
        mh = sum(x[0] for x in cell) / n
        mc = sum(x[1] for x in cell) / n
        my = sum(x[2] for x in cell) / n
        for h, c, y in cell:
            dh, dc, dy = h - mh, c - mc, y - my
            shh += dh * dh
            scc += dc * dc
            shc += dh * dc
            shy += dh * dy
            scy += dc * dy
    tiny = 1e-9
    det = shh * scc - shc * shc
    if shh > tiny and scc > tiny and det > tiny * shh * scc:
        return {"heating": (scc * shy - shc * scy) / det, "cooling": (shh * scy - shc * shy) / det}
    if shh > tiny and scc <= tiny:
        return {"heating": shy / shh, "cooling": None}
    if scc > tiny and shh <= tiny:
        return {"heating": None, "cooling": scy / scc}
    return {"heating": None, "cooling": None}


def fit(days: list[dict], by_month: bool = True) -> dict:
    """Heating and cooling response (MW per degree) for one area's days. None = cannot be fitted."""
    return _slopes([(d["cold"], d["heat"], d["demand_mw"]) for d in cell]
                   for cell in _cells(days, by_month).values())


def placebo(days: list[dict], runs: int = PLACEBO_RUNS, seed: int = PLACEBO_SEED) -> dict:
    """The range of slopes found when weather is shuffled among same-weekday days of a month.

    Returns the lowest and highest shuffled slope for each response, or None.
    """
    rng = random.Random(seed)
    cells = [sorted(cell, key=lambda d: d["day"]) for _, cell in sorted(_cells(days, True).items())]
    found: dict[str, list[float]] = {"heating": [], "cooling": []}
    for _ in range(runs):
        shuffled = []
        for cell in cells:
            weather = [(d["cold"], d["heat"]) for d in cell]
            rng.shuffle(weather)
            shuffled.append([(w[0], w[1], d["demand_mw"]) for w, d in zip(weather, cell)])
        s = _slopes(shuffled)
        for k in found:
            if s[k] is not None:
                found[k].append(s[k])
    return {k: [min(v), max(v)] if len(v) == runs else None for k, v in found.items()}


def holdout(days: list[dict]) -> dict:
    """Fit without days 15 to 21 of each month, then predict them.

    Compares the fit's mean absolute error with predicting from the calendar alone (the
    mean of the other same-weekday days that month).
    """
    train = [d for d in days if int(d["day"][8:10]) not in HOLDOUT_DAYS]
    test = [d for d in days if int(d["day"][8:10]) in HOLDOUT_DAYS]
    slopes = fit(train)
    bh, bc = slopes["heating"] or 0.0, slopes["cooling"] or 0.0
    cells = _cells(train, True)
    err_model = err_calendar = 0.0
    used = skipped = 0
    for d in test:
        cell = cells.get((d["month"], d["weekday"]))
        if not cell:
            skipped += 1
            continue
        n = len(cell)
        my = sum(x["demand_mw"] for x in cell) / n
        mh = sum(x["cold"] for x in cell) / n
        mc = sum(x["heat"] for x in cell) / n
        err_calendar += abs(d["demand_mw"] - my)
        err_model += abs(d["demand_mw"] - (my + bh * (d["cold"] - mh) + bc * (d["heat"] - mc)))
        used += 1
    return {
        "days": used, "days_skipped": skipped,
        "mae_model": err_model / used if used else None,
        "mae_calendar": err_calendar / used if used else None,
    }


def enough_weather(days: list[dict], degree: str) -> tuple[bool, int, float]:
    """Whether a year has enough cold (or heat) to measure a response to it, with the counts."""
    with_degree = sum(1 for d in days if d[degree] >= 1.0)
    degree_days = sum(d[degree] for d in days)
    return with_degree >= MIN_SLOPE_DAYS and degree_days >= MIN_DEGREE_DAYS, with_degree, degree_days


def checked_fit(days: list[dict], by_month: bool = True) -> dict:
    """fit(), with a response set to None where the measured-or-not rules would not report it."""
    if len(days) < MIN_DAYS:
        return {"heating": None, "cooling": None}
    slopes = fit(days, by_month)
    return {name: slopes[name] if enough_weather(days, degree)[0] else None
            for name, degree in (("heating", "cold"), ("cooling", "heat"))}


def measure(days: list[dict], median_demand_mw: float | None) -> dict:
    """Everything reported for one area: both responses, how stable they are, and the checks."""
    if len(days) < MIN_DAYS:
        return {"status": "not_measured", "reason": f"fewer than {MIN_DAYS} usable days", "days": len(days)}
    slopes = fit(days)
    shuffled = placebo(days)
    months = sorted({d["month"] for d in days})
    without = [fit([d for d in days if d["month"] != m]) for m in months]
    out = {"status": "measured", "days": len(days), "median_demand_mw": median_demand_mw}
    for name, degree in (("heating", "cold"), ("cooling", "heat")):
        enough, with_degree, degree_days = enough_weather(days, degree)
        res = {"days_with_degree": with_degree, "degree_days": round(degree_days, 1)}
        b = slopes[name]
        if b is None or not enough:
            res["status"] = "not_measured"
        else:
            others = [w[name] for w in without if w[name] is not None]
            rng = shuffled[name]
            res.update({
                "mw_per_degree": b,
                "pct_of_median_per_degree": 100.0 * b / median_demand_mw if median_demand_mw else None,
                "leave_one_month_out": [min(others), max(others)] if others else None,
                # A refit fails when the month left out held all of that kind of weather.
                "refits_not_possible": len(without) - len(others),
                "sign_flips": bool(others) and min(others) < 0 < max(others),
                "placebo_range": rng,
                "distinguishable": rng is not None and not (rng[0] <= b <= rng[1]),
            })
            res["status"] = "measured" if res["distinguishable"] else "not_distinguishable"
        out[name] = res
    out["holdout"] = holdout(days)
    out["weekday_only"] = checked_fit(days, by_month=False)
    return out


def analyse(rows: list[dict]) -> dict:
    """Measure every area, with the sensitivity checks beside the main figures."""
    days, report = daily(rows)
    by_area: dict[str, list[dict]] = defaultdict(list)
    for d in days:
        by_area[d["respondent"]].append(d)
    variants = {}
    for label, kw in (("base_16c", {"balance": 16.0}), ("base_20c", {"balance": 20.0}),
                      ("no_spike_rule", {"spike_rule": False}), ("no_filling", {"use_filled": False})):
        alt: dict[str, list[dict]] = defaultdict(list)
        for d in daily(rows, **kw)[0]:
            alt[d["respondent"]].append(d)
        variants[label] = alt
    areas = {}
    for area in sorted(report):
        m = measure(by_area.get(area, []), report[area]["median_demand_mw"])
        m["hours"] = report[area]
        if m["status"] == "measured":
            m["sensitivity"] = {"weekday_only": m.pop("weekday_only")}
            for label, alt in variants.items():
                m["sensitivity"][label] = checked_fit(alt.get(area, []))
        areas[area] = m
    return {
        "rules": {
            "balance_c": BALANCE_C, "day_start_hour_utc": DAY_START_HOUR, "min_weight": MIN_WEIGHT,
            "demand_range_x_median": [DEMAND_LOW, DEMAND_HIGH], "min_hours_per_day": MIN_HOURS_PER_DAY,
            "min_days": MIN_DAYS, "min_slope_days": MIN_SLOPE_DAYS, "min_degree_days": MIN_DEGREE_DAYS,
            "placebo_runs": PLACEBO_RUNS, "placebo_seed": PLACEBO_SEED,
            "holdout_days_of_month": [HOLDOUT_DAYS.start, HOLDOUT_DAYS.stop - 1],
        },
        "areas": areas,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Measure heating and cooling response per balancing authority.")
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--days", type=int, required=True)
    p.add_argument("--processed", type=Path, default=Path("data/processed"))
    args = p.parse_args(argv)
    folder = args.processed / f"{args.start.isoformat()}_{args.days}d"
    con = duckdb.connect()
    cur = con.execute(
        "select respondent, hour, demand_mwh, demand_status, temperature_c, temperature_status,"
        " weight_present, weight_filled from read_parquet(?)", [(folder / "ba_hourly.parquet").as_posix()])
    names = [c[0] for c in cur.description]
    rows = [dict(zip(names, r)) for r in cur.fetchall()]
    result = analyse(rows)
    result["source"] = {"table": "ba_hourly.parquet", "rows": len(rows), "start": args.start.isoformat(), "days": args.days}
    tmp = folder / ".analysis.json.partial"
    tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(tmp, folder / "analysis.json")
    statuses = defaultdict(int)
    for a in result["areas"].values():
        statuses[a["status"]] += 1
    print(f"Wrote {folder / 'analysis.json'}: {dict(statuses)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
