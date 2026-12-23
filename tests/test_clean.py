"""Milestone three: cleaning follows the written rules in docs/METHOD.md.

Every expected number below was worked out by hand from the rules, not by running the code.
"""
from __future__ import annotations

import json
from datetime import date

import duckdb
import pytest

from grid_weather.clean import clean_demand, clean_temperatures, reconcile_demand, write_processed

START = date(2026, 12, 1)
S, T = "USW00012960", "USW00094846"


def reading(when, temp, kind="FM15", quality=None, station=S, row=[0]):
    row[0] += 1
    return {
        "STATION": station,
        "DATE": when,
        "temperature": temp,
        "temperature_Quality_Code": quality,
        "temperature_Report_Type": kind,
        "source_file": f"GHCNh_{station}_2026.parquet",
        "source_row": row[0],
    }


def one_messy_day():
    rows = [
        reading("2026-11-30T23:53:00", 10.0),  # the day before, but nearest hour is 00
        reading("2026-12-01T00:53:00", 11.0),  # hour 01: routine report, wins
        reading("2026-12-01T01:00:00", 11.5, "FM12"),  # hour 01: closer, but not routine
        reading("2026-12-01T01:20:00", 12.0, "FM16"),  # hour 01
        reading("2026-12-01T01:40:00", 12.5, "FM16"),  # hour 02: 20 minutes away
        reading("2026-12-01T02:00:00", 12.7, "FM12"),  # hour 02: on the hour, wins
        reading("2026-12-01T02:53:00", 13.0, quality="3"),  # hour 03: erroneous, rejected
        reading("2026-12-01T03:10:00", 13.4, "FM16"),  # hour 03: so this one is used
        reading("2026-12-01T04:10:00", None, None),  # no temperature: ignored
        # hours 04, 05, 06 have nothing: a 3-hour gap, filled
        reading("2026-12-01T06:53:00", 16.0),  # hour 07
        # hours 08 to 11 have nothing: a 4-hour gap, left empty
        reading("2026-12-01T11:53:00", 20.0),  # hour 12
    ]
    for h in range(13, 23):  # hours 13 to 22: 21.0, 22.0, ... 30.0
        rows.append(reading(f"2026-12-01T{h - 1:02d}:53:00", 20.0 + (h - 12)))
    # hour 23 has nothing; the next reading belongs to the following day
    rows.append(reading("2026-12-01T23:53:00", 40.0))
    return rows


def by_hour(hourly, station=S):
    return {r["hour"][-2:]: r for r in hourly if r["station"] == station}


def test_every_station_hour_appears_exactly_once():
    hourly, _ = clean_temperatures(one_messy_day(), [S, T], START, 1)
    assert len(hourly) == 48
    assert len({(r["station"], r["hour"]) for r in hourly}) == 48
    assert hourly[0]["hour"] == "2026-12-01T00" and hourly[23]["hour"] == "2026-12-01T23"


def test_a_reading_stands_for_the_nearest_hour():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    assert (h["00"]["temperature_c"], h["00"]["status"]) == (10.0, "observed")
    assert h["00"]["minutes_from_hour"] == -7
    assert h["07"]["temperature_c"] == 16.0


def test_half_past_goes_to_the_later_hour():
    rows = [reading("2026-12-01T05:29:00", 1.0, "FM16"), reading("2026-12-01T05:30:00", 2.0, "FM16")]
    h = by_hour(clean_temperatures(rows, [S], START, 1)[0])
    assert h["05"]["temperature_c"] == 1.0 and h["06"]["temperature_c"] == 2.0


def test_the_routine_report_wins_then_the_nearest():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    assert (h["01"]["temperature_c"], h["01"]["report_type"], h["01"]["readings_in_hour"]) == (11.0, "FM15", 3)
    assert (h["02"]["temperature_c"], h["02"]["report_type"]) == (12.7, "FM12")


def test_a_reading_that_failed_quality_checks_is_not_used():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    assert h["03"]["temperature_c"] == 13.4
    for code, ok in [(None, True), ("", True), ("1", True), ("5", True), ("A", True),
                     ("2", False), ("3", False), ("6", False), ("7", False), ("s", False), ("?", False)]:
        got = by_hour(clean_temperatures([reading("2026-12-01T05:00:00", 5.0, quality=code)], [S], START, 1)[0])
        assert (got["05"]["status"] == "observed") is ok, code


def test_a_short_gap_is_filled_along_a_straight_line_and_marked():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    # 13.4 at hour 03 and 16.0 at hour 07: four equal steps of 0.65
    assert [h[k]["temperature_c"] for k in ("04", "05", "06")] == pytest.approx([14.05, 14.70, 15.35])
    assert {h[k]["status"] for k in ("04", "05", "06")} == {"filled"}
    assert h["04"]["source_row"] is None and h["04"]["source_file"] is None


def test_a_gap_longer_than_three_hours_is_left_empty():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    for k in ("08", "09", "10", "11"):
        assert (h[k]["temperature_c"], h[k]["status"]) == (None, "missing")


def test_a_gap_at_the_edge_uses_a_real_reading_just_outside_the_period():
    h = by_hour(clean_temperatures(one_messy_day(), [S], START, 1)[0])
    # 30.0 at hour 22 and 40.0 at hour 00 of the next day
    assert (h["23"]["temperature_c"], h["23"]["status"]) == (35.0, "filled")
    rows = [r for r in one_messy_day() if r["DATE"] != "2026-12-01T23:53:00"]
    h = by_hour(clean_temperatures(rows, [S], START, 1)[0])
    assert h["23"]["status"] == "missing"  # nothing on the far side: not filled


def test_observed_hours_point_back_to_their_source_row():
    rows = one_messy_day()
    h = by_hour(clean_temperatures(rows, [S], START, 1)[0])
    src = {r["source_row"]: r for r in rows}
    for r in h.values():
        if r["status"] == "observed":
            assert src[r["source_row"]]["temperature"] == r["temperature_c"]


def test_weather_report_counts_add_up():
    _, report = clean_temperatures(one_messy_day(), [S, T], START, 1)
    assert report[S] == {
        "readings": 20,
        "rejected_quality": 1,
        "rejected_range": 0,
        "used": 16,
        "not_used": 3,
        "rows_without_temperature": 1,
        "hours_expected": 24,
        "hours_observed": 16,
        "hours_filled": 4,
        "hours_missing": 4,
    }
    assert report[T]["hours_missing"] == 24 and report[T]["readings"] == 0


def demand_row(resp, hour, value, i=[0]):
    i[0] += 1
    return {
        "period": f"2026-12-01T{hour:02d}",
        "respondent": resp,
        "respondent-name": f"{resp} name",
        "type": "D",
        "value": value,
        "source_page": "page-0000.json",
        "source_index": i[0],
    }


def messy_demand():
    rows = [demand_row(r, h, str(1000 + h)) for h in range(24) for r in ("ERCO", "US48")]
    rows = [r for r in rows if not (r["respondent"] == "ERCO" and r["period"].endswith("T05"))]  # never arrives
    rows.append(demand_row("ERCO", 0, "1000"))  # arrives twice, same value
    rows.append(demand_row("US48", 1, "9999"))  # arrives twice, different value
    for r in rows:
        if r["respondent"] == "ERCO" and r["period"].endswith("T02"):
            r["value"] = None  # arrived empty
        if r["respondent"] == "ERCO" and r["period"].endswith("T03"):
            r["value"] = "-5"
        if r["respondent"] == "ERCO" and r["period"].endswith("T04"):
            r["value"] = "abc"
    extra = demand_row("ERCO", 0, "1")
    extra["period"] = "2026-12-02T00"  # after the period
    return rows + [extra]


def test_demand_is_never_filled_and_every_problem_is_labelled():
    hourly, _ = clean_demand(messy_demand(), START, 1)
    assert len(hourly) == 48
    d = {(r["respondent"], r["hour"][-2:]): r for r in hourly}
    assert (d["ERCO", "00"]["demand_mwh"], d["ERCO", "00"]["status"]) == (1000.0, "observed")
    assert (d["US48", "01"]["demand_mwh"], d["US48", "01"]["status"]) == (None, "conflict")
    assert (d["ERCO", "02"]["demand_mwh"], d["ERCO", "02"]["status"]) == (None, "empty")
    assert d["ERCO", "03"]["status"] == d["ERCO", "04"]["status"] == "invalid"
    assert (d["ERCO", "05"]["demand_mwh"], d["ERCO", "05"]["status"]) == (None, "missing")
    assert d["ERCO", "05"]["source_index"] is None
    assert d["ERCO", "06"]["kind"] == "balancing_authority" and d["US48", "06"]["kind"] == "eia_total"


def test_demand_report_counts_add_up():
    _, report = clean_demand(messy_demand(), START, 1)
    assert report == {
        "rows_in": 50,
        "rows_outside_period": 1,
        "duplicate_rows_collapsed": 2,
        "respondents": 2,
        "hours_expected": 24,
        "observed": 43,
        "empty": 1,
        "invalid": 2,
        "conflict": 1,
        "missing": 1,
    }


def test_three_routes_to_the_national_total_are_compared_hour_by_hour():
    def row(resp, hour, value, status="observed"):
        kind = "eia_total" if resp in ("US48", "TEX", "CAL") else "balancing_authority"
        return {"respondent": resp, "kind": kind, "hour": hour, "demand_mwh": value, "status": status}

    hourly = [
        # hour A: everything agrees
        row("US48", "A", 100.0), row("TEX", "A", 60.0), row("CAL", "A", 40.0),
        row("ERCO", "A", 60.0), row("CISO", "A", 30.0), row("LDWP", "A", 10.0),
        # hour B: regions are 1 over, authorities 3 under
        row("US48", "B", 200.0), row("TEX", "B", 121.0), row("CAL", "B", 80.0),
        row("ERCO", "B", 120.0), row("CISO", "B", 50.0), row("LDWP", "B", 27.0),
        # hour C: one authority missing, so the hour is not compared
        row("US48", "C", 300.0), row("TEX", "C", 150.0), row("CAL", "C", 150.0),
        row("ERCO", "C", 150.0), row("CISO", "C", 100.0), row("LDWP", "C", None, "missing"),
    ]
    assert reconcile_demand(hourly) == {
        "hours_compared": 2,
        "us48_mwh": 300.0,
        "regions_mwh": 301.0,
        "balancing_authorities_mwh": 297.0,
        "largest_hourly_gap_regions_vs_us48_mwh": 1.0,
        "largest_hourly_gap_authorities_vs_us48_mwh": 3.0,
    }


def test_processed_tables_are_written_and_match(tmp_path):
    temps, t_report = clean_temperatures(one_messy_day(), [S, T], START, 1)
    demand, d_report = clean_demand(messy_demand(), START, 1)
    out = write_processed(tmp_path / "processed", temps, demand, {"weather": t_report, "demand": d_report})
    con = duckdb.connect()
    assert con.execute("select count(*), count(temperature_c) from read_parquet(?)",
                       [str(out / "temperature_hourly.parquet")]).fetchone() == (48, 20)
    assert con.execute("select count(*), sum(demand_mwh) from read_parquet(?) where status = 'observed'",
                       [str(out / "demand_hourly.parquet")]).fetchone() == (
        43, sum(r["demand_mwh"] for r in demand if r["status"] == "observed"))
    assert json.loads((out / "clean_report.json").read_text(encoding="utf-8"))["demand"]["missing"] == 1
    assert [p.name for p in (tmp_path / "processed").iterdir()] == [out.name]  # no leftovers


# --- added after an outside review ---

def test_a_temperature_no_place_on_earth_has_had_is_rejected_and_counted():
    rows = [reading("2026-12-01T04:53:00", 20.0), reading("2026-12-01T05:53:00", 399.0),
            reading("2026-12-01T06:53:00", 22.0), reading("2026-12-01T07:53:00", -90.5),
            reading("2026-12-01T08:53:00", 56.0), reading("2026-12-01T09:53:00", -89.0)]
    hourly, report = clean_temperatures(rows, [S], START, 1)
    h = by_hour(hourly)
    # 399 is thrown out, so hour 06 is a one-hour gap between 20 and 22: filled with 21.
    assert (h["06"]["temperature_c"], h["06"]["status"]) == (21.0, "filled")
    assert h["08"]["status"] == "filled"
    assert h["09"]["temperature_c"] == 56.0 and h["10"]["temperature_c"] == -89.0
    assert report[S]["rejected_range"] == 2 and report[S]["rejected_quality"] == 0
    assert report[S]["readings"] == 6 and report[S]["used"] == 4 and report[S]["not_used"] == 0


def test_the_same_demand_written_two_ways_is_not_a_conflict():
    rows = [demand_row("ERCO", 0, "10"), demand_row("ERCO", 0, "10.0"), demand_row("ERCO", 0, 10),
            demand_row("ERCO", 1, "abc"), demand_row("ERCO", 1, "abc"),
            demand_row("ERCO", 2, "10"), demand_row("ERCO", 2, "abc")]
    hourly, report = clean_demand(rows, START, 1)
    d = {r["hour"][-2:]: r for r in hourly}
    assert (d["00"]["demand_mwh"], d["00"]["status"]) == (10.0, "observed")
    assert d["01"]["status"] == "invalid" and d["02"]["status"] == "conflict"
    assert report["duplicate_rows_collapsed"] == 4
