"""Milestone five: the heating and cooling responses follow docs/METHOD.md.

Expected numbers are worked by hand from the rules, or planted in made-up data.
"""
import random
from datetime import date, datetime, timedelta

import pytest

from grid_weather.analyse import checked_fit, daily, fit, holdout, measure, placebo


def hour_row(when, demand=100.0, temp=18.0, respondent="X", demand_status="observed",
             temperature_status="complete", weight=1.0):
    return {
        "respondent": respondent, "hour": when.strftime("%Y-%m-%dT%H"),
        "demand_mwh": demand, "demand_status": demand_status,
        "temperature_c": temp, "temperature_status": temperature_status,
        "weight_present": weight, "weight_filled": 0.0,
    }


def day_hours(day, **kw):
    """The 24 hours of one analysis day: 08:00 UTC to 07:00 UTC the next morning."""
    first = datetime(day.year, day.month, day.day, 8)
    return [hour_row(first + timedelta(hours=h), **kw) for h in range(24)]


# --- hours into days ---

def test_a_day_runs_from_0800_utc():
    rows = day_hours(date(2025, 3, 3))
    rows.append(hour_row(datetime(2025, 3, 3, 7)))  # belongs to 2 March, which then has 1 hour
    days, report = daily(rows)
    assert [d["day"] for d in days] == ["2025-03-03"]
    assert days[0]["hours"] == 24
    assert (days[0]["month"], days[0]["weekday"]) == (3, 0)  # a Monday
    assert report["X"]["days_dropped_short"] == 1


def test_degrees_are_taken_hourly_then_averaged():
    rows = day_hours(date(2025, 3, 3))
    for i, r in enumerate(rows):
        r["temperature_c"] = 10.0 if i < 12 else 24.0
        r["demand_mwh"] = 100.0 if i < 12 else 200.0
    (d,), _ = daily(rows)
    # 12 hours 8 degrees cold, 12 hours 6 degrees hot. The day's mean is 17 C, which on its
    # own would read as 1 degree of cold and no heat.
    assert d["cold"] == pytest.approx(4.0)
    assert d["heat"] == pytest.approx(3.0)
    assert d["demand_mw"] == pytest.approx(150.0)


def test_bad_hours_are_left_out_and_counted_by_reason():
    good = day_hours(date(2025, 3, 3)) + day_hours(date(2025, 3, 5))
    bad = day_hours(date(2025, 3, 4))
    bad[0].update(demand_mwh=None, demand_status="missing")
    bad[1]["demand_mwh"] = 0.0
    bad[2]["demand_mwh"] = 501.0  # over 5 x the median of 100
    bad[3]["demand_mwh"] = 19.0   # under 0.2 x the median
    bad[4].update(temperature_c=None, temperature_status="missing", weight_present=0.0)
    bad[5].update(temperature_status="partial", weight_present=0.79)
    days, report = daily(good + bad)
    r = report["X"]
    assert r["excluded"] == {
        "demand_not_observed": 1, "demand_not_positive": 1, "demand_out_of_range": 2,
        "temperature_missing": 1, "temperature_weak": 1,
    }
    assert r["hours"] == 72 and r["usable_hours"] == 66
    assert r["median_demand_mw"] == 100.0
    # 18 usable hours is under the 20 a day needs.
    assert [d["day"] for d in days] == ["2025-03-03", "2025-03-05"]
    assert r["days_dropped_short"] == 1


def test_a_day_with_twenty_usable_hours_is_kept_and_the_spike_rule_can_be_switched_off():
    rows = day_hours(date(2025, 3, 3)) + day_hours(date(2025, 3, 4))
    for r in rows[24:28]:
        r["demand_mwh"] = 600.0
    days, _ = daily(rows)
    assert [d["hours"] for d in days] == [24, 20]
    assert days[1]["demand_mw"] == pytest.approx(100.0)
    days, _ = daily(rows, spike_rule=False)
    assert days[1]["hours"] == 24
    assert days[1]["demand_mw"] == pytest.approx((20 * 100 + 4 * 600) / 24)


def test_a_partial_hour_with_enough_weight_is_used():
    rows = day_hours(date(2025, 3, 3), temperature_status="partial", weight=0.8)
    days, report = daily(rows)
    assert days[0]["hours"] == 24 and report["X"]["excluded"]["temperature_weak"] == 0


# --- the fit ---

def D(day, cold, heat, demand):
    d = date.fromisoformat(day)
    return {"respondent": "X", "day": day, "month": d.month, "weekday": d.weekday(),
            "cold": cold, "heat": heat, "demand_mw": demand, "hours": 24}


def test_one_slope_worked_by_hand():
    # Three Mondays in March. Cold 0, 2, 4 (mean 2); demand 100, 105, 107 (mean 104).
    # Differences: cold -2, 0, 2; demand -4, 1, 3. Sum of products 8 + 0 + 6 = 14; of squares 8.
    days = [D("2025-03-03", 0, 0, 100), D("2025-03-10", 2, 0, 105), D("2025-03-17", 4, 0, 107)]
    f = fit(days)
    assert f["heating"] == pytest.approx(14 / 8)
    assert f["cooling"] is None  # no heat at all, so nothing to measure


def test_two_slopes_worked_by_hand():
    # Four Mondays in March. cold 0,2,0,2 (mean 1) and heat 0,0,4,4 (mean 2).
    # Demand is 50 + 3*cold + 5*heat with 2 added to the last day: 50, 56, 70, 78 (mean 63.5).
    cold, heat = [0, 2, 0, 2], [0, 0, 4, 4]
    demand = [50, 56, 70, 78]
    days = [D(f"2025-03-{3 + 7 * i:02d}", cold[i], heat[i], demand[i]) for i in range(4)]
    # Differences: cold -1, 1, -1, 1; heat -2, -2, 2, 2; demand -13.5, -7.5, 6.5, 14.5.
    # S_hh = 4, S_cc = 16, S_hc = 2 - 2 - 2 + 2 = 0.
    # S_hy = 13.5 - 7.5 - 6.5 + 14.5 = 14; S_cy = 27 + 15 + 13 + 29 = 84.
    # With S_hc = 0 the slopes separate: heating = 14 / 4 = 3.5, cooling = 84 / 16 = 5.25.
    f = fit(days)
    assert f["heating"] == pytest.approx(3.5)
    assert f["cooling"] == pytest.approx(5.25)


def year(demand, seed=1, start=date(2025, 1, 1), n=364):
    """A made-up year of days. demand(day, cold, heat, rng) gives each day's demand."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        d = start + timedelta(days=i)
        season = 18 - 12 * (1 if d.month in (12, 1, 2) else -1 if d.month in (6, 7, 8) else 0)
        t = season + rng.uniform(-8, 8)
        cold, heat = max(0.0, 18 - t), max(0.0, t - 18)
        out.append(D(d.isoformat(), cold, heat, demand(d, cold, heat, rng)))
    return out


def test_planted_responses_come_back_through_weekday_and_month_effects():
    days = year(lambda d, c, h, r: 1000 + 40 * d.weekday() + 15 * d.month + 2 * c + 3 * h)
    f = fit(days)
    assert f["heating"] == pytest.approx(2.0)
    assert f["cooling"] == pytest.approx(3.0)


def test_a_seasonal_habit_is_not_mistaken_for_heating():
    # Demand is 300 higher in winter for reasons of its own and does not respond to weather.
    days = year(lambda d, c, h, r: 1000 + (300 if d.month in (12, 1, 2) else 0))
    assert fit(days)["heating"] == pytest.approx(0.0, abs=1e-9)
    assert fit(days, by_month=False)["heating"] > 5  # weekday-only comparison is fooled


# --- measured or not ---

def test_an_area_with_too_few_days_is_not_measured():
    days = year(lambda d, c, h, r: 1000 + 2 * c + 3 * h, n=291)
    m = measure(days, median_demand_mw=1000.0)
    assert m["status"] == "not_measured" and m["days"] == 291
    assert "heating" not in m


def test_a_response_with_too_little_weather_is_not_measured():
    days = year(lambda d, c, h, r: 1000 + 2 * c + 3 * h)
    for d in days:
        d["heat"] = 0.0
    for d in days[:19]:
        d["heat"] = 9.0  # 19 hot days, 171 degree-days: one day short
    m = measure(days, median_demand_mw=1000.0)
    assert m["status"] == "measured"
    assert m["cooling"]["status"] == "not_measured"
    assert m["cooling"]["days_with_degree"] == 19
    assert m["heating"]["status"] == "measured"


def test_measure_reports_slope_share_of_median_and_leave_one_month_out():
    days = year(lambda d, c, h, r: 1000 + 40 * d.weekday() + 2 * c + 3 * h)
    m = measure(days, median_demand_mw=500.0)
    h = m["heating"]
    assert h["mw_per_degree"] == pytest.approx(2.0)
    assert h["pct_of_median_per_degree"] == pytest.approx(0.4)
    assert h["leave_one_month_out"] == [pytest.approx(2.0), pytest.approx(2.0)]
    assert h["sign_flips"] is False
    assert m["cooling"]["mw_per_degree"] == pytest.approx(3.0)


# --- checks on the method ---

def test_placebo_separates_a_real_response_from_noise():
    real = year(lambda d, c, h, r: 1000 + 2 * c + 3 * h + r.uniform(-5, 5))
    p = placebo(real, runs=200, seed=7)
    lo, hi = p["heating"]
    assert lo < 0 < hi and hi < 1.0  # shuffled weather explains nothing

    noise = year(lambda d, c, h, r: 1000 + r.uniform(-50, 50))
    m = measure(noise, median_demand_mw=1000.0)
    assert m["heating"]["distinguishable"] is False
    assert m["heating"]["status"] == "not_distinguishable"
    assert measure(real, median_demand_mw=1000.0)["heating"]["distinguishable"] is True


def test_placebo_is_repeatable():
    days = year(lambda d, c, h, r: 1000 + 2 * c + r.uniform(-5, 5))
    assert placebo(days, runs=50, seed=3) == placebo(days, runs=50, seed=3)


def test_holdout_predicts_days_it_never_saw():
    days = year(lambda d, c, h, r: 1000 + 40 * d.weekday() + 15 * d.month + 2 * c + 3 * h)
    h = holdout(days)
    assert h["days"] == 12 * 7  # days 15 to 21 of twelve months
    assert h["mae_model"] == pytest.approx(0.0, abs=1e-9)
    assert h["mae_calendar"] > 5


def test_leave_one_month_out_shows_a_response_that_depends_on_one_month():
    # Cold adds 2 MW per degree all year, except 6 in January.
    days = year(lambda d, c, h, r: 1000 + (6 if d.month == 1 else 2) * c + 3 * h)
    h = measure(days, median_demand_mw=1000.0)["heating"]
    lo, hi = h["leave_one_month_out"]
    assert lo == pytest.approx(2.0)          # with January left out, every month agrees on 2
    assert 2.0 < h["mw_per_degree"] < 6.0    # all twelve months together sit in between
    assert hi > h["mw_per_degree"]           # dropping an ordinary winter month leans further on January


def test_the_placebo_range_is_the_whole_spread_of_the_shuffles():
    days = year(lambda d, c, h, r: 1000 + 2 * c + r.uniform(-5, 5))
    few, many = placebo(days, runs=20, seed=3), placebo(days, runs=200, seed=3)
    # The first 20 shuffles are among the 200, so the wider run can only match or exceed them.
    assert many["heating"][0] <= few["heating"][0] and many["heating"][1] >= few["heating"][1]


def test_sensitivity_fits_obey_the_same_measured_or_not_rules():
    days = year(lambda d, c, h, r: 1000 + 2 * c + 3 * h)
    for d in days:
        d["heat"] = 0.0
    assert checked_fit(days) == {"heating": pytest.approx(fit(days)["heating"]), "cooling": None}
    assert checked_fit(days[:200]) == {"heating": None, "cooling": None}  # too few days for anything


# --- added after an outside review ---

def test_the_no_filling_rerun_leaves_out_hours_that_lean_on_a_filled_reading():
    rows = day_hours(date(2025, 3, 3)) + day_hours(date(2025, 3, 4))
    for r in rows[24:29]:
        r["weight_filled"] = 0.3
    days, report = daily(rows)
    assert len(days) == 2 and "temperature_filled" not in report["X"]["excluded"]
    days, report = daily(rows, use_filled=False)
    assert [d["day"] for d in days] == ["2025-03-03"]  # 19 usable hours left on the 4th
    assert report["X"]["excluded"]["temperature_filled"] == 5


def test_a_monthly_refit_that_cannot_be_made_is_counted_not_hidden():
    # Cold only in January: leaving January out leaves no cold to fit a heating response to.
    rng = random.Random(3)
    days = []
    for n in range(364):
        day = date(2025, 1, 1) + timedelta(days=n)
        cold = rng.uniform(2.0, 12.0) if day.month == 1 else 0.0
        heat = 0.0 if day.month == 1 else rng.uniform(0.0, 8.0)
        days.append({"respondent": "X", "day": day.isoformat(), "month": day.month, "weekday": day.weekday(),
                     "demand_mw": 1000.0 + 5.0 * cold + 9.0 * heat, "cold": cold, "heat": heat, "hours": 24})
    h = measure(days, 1000.0)["heating"]
    assert h["mw_per_degree"] == pytest.approx(5.0)
    assert h["refits_not_possible"] == 1
    assert h["leave_one_month_out"] == [pytest.approx(5.0), pytest.approx(5.0)]
    assert measure(days, 1000.0)["cooling"]["refits_not_possible"] == 0
