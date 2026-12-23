"""Milestone four: station matching and the weighted join follow docs/METHOD.md.

Expected numbers are worked by hand from the rules.
"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from grid_weather.join import ba_temperature, join_demand
from grid_weather.mapping import (
    MappingError,
    build_station_map,
    haversine_km,
    parse_active,
    parse_gazetteer,
    parse_places,
    parse_stations,
    read_cities,
)

START = date(2026, 12, 1)

PLACES_CSV = (
    "SUMLEV,STATE,COUNTY,PLACE,COUSUB,CONCIT,PRIMGEO_FLAG,FUNCSTAT,NAME,STNAME,ESTIMATESBASE2020,POPESTIMATE2020\n"
    "040,48,000,00000,00000,00000,0,A,Texas,Texas,29145505,29000000\n"
    "162,48,000,11111,00000,00000,0,A,Bigtown city,Texas,300000,301000\n"
    "162,48,000,22222,00000,00000,0,A,Smallville city,Texas,100000,100500\n"
    "162,48,000,33333,00000,00000,0,A,Farplace town,Texas,50000,50000\n"
    "157,48,201,11111,00000,00000,0,A,Bigtown city,Texas,300000,301000\n"  # county part: not a place
).encode("latin-1")


def gaz_zip():
    text = (
        "USPS\tGEOID\tANSICODE\tNAME\tLSAD\tFUNCSTAT\tALAND\tAWATER\tALAND_SQMI\tAWATER_SQMI\tINTPTLAT\tINTPTLONG                                 \n"
        "TX\t4811111\t1\tBigtown city\t25\tA\t1\t1\t1\t1\t30.000000\t-95.000000                                 \n"
        "TX\t4822222\t1\tSmallville city\t25\tA\t1\t1\t1\t1\t31.000000\t-95.000000                                 \n"
        "TX\t4833333\t1\tFarplace town\t43\tA\t1\t1\t1\t1\t35.000000\t-95.000000                                 \n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("2020_Gaz_place_national.txt", text)
    return buf.getvalue()


STATIONS_CSV = (
    b"GHCN_ID,LATITUDE,LONGITUDE,ELEVATION,STATE,NAME,GSN,(US)HCN_(US)CRN,WMO_ID,ICAO,ISO_CODE\n"
    b"USW00000001,30.05,-95.0,10.0,TX,CLOSEST BUT CLOSED,,,,KAAA,US\n"  # 5.6 km from Bigtown, not active
    b"USW00000002,30.10,-95.0,10.0,TX,NO AIRPORT CODE,,,,,US\n"  # 11 km, no ICAO
    b"USW00000003,30.20,-95.0,10.0,TX,BIGTOWN INTL,,,,KBBB,US\n"  # 22.2 km: the one
    b"USW00000004,31.30,-95.0,10.0,TX,SMALLVILLE MUNI,,,,KCCC,US\n"  # 33.4 km from Smallville
    b"MXM00000005,30.01,-95.0,10.0,,ACROSS THE BORDER,,,,MMAA,MX\n"  # not a US station
)

INVENTORY = (
    b"GHCNh_ID    YEAR    JAN   FEB   MAR   APR   MAY   JUN   JUL   AUG   SEP   OCT   NOV   DEC\n"
    b"USW00000001 2025    700   700   700   700   700   700   700   599   700   700   700   700\n"  # one thin month
    b"USW00000001 2024    700   700   700   700   700   700   700   700   700   700   700   700\n"  # wrong year
    b"USW00000002 2025    700   700   700   700   700   700   700   700   700   700   700   700\n"
    b"USW00000003 2025    600   700   700   700   700   700   700   700   700   700   700   700\n"
    b"USW00000004 2025    700   700   700   700   700   700   700   700   700   700   700   700\n"
    b"MXM00000005 2025    700   700   700   700   700   700   700   700   700   700   700   700\n"
)

CITIES = [
    {"respondent": "X", "place": "Bigtown city", "state": "Texas", "basis": "agreed", "note": ""},
    {"respondent": "X", "place": "Smallville city", "state": "Texas", "basis": "agreed", "note": ""},
    {"respondent": "X", "place": "Farplace town", "state": "Texas", "basis": "reviewed", "note": ""},
]


def reference():
    return (parse_places(PLACES_CSV), parse_gazetteer(gaz_zip()), parse_stations(STATIONS_CSV),
            parse_active(INVENTORY, 2025))


def test_one_degree_of_latitude_is_about_111_km():
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.19, abs=0.01)
    assert haversine_km(30, -95, 30, -95) == 0


def test_reference_files_are_read_as_published():
    places, points, stations, active = reference()
    assert places["Bigtown city", "Texas"] == {"geoid": "4811111", "population": 300000}
    assert len(places) == 3  # the state row and the county part are not places
    assert points["4822222"] == (31.0, -95.0)
    assert [s["id"] for s in stations if s["icao"]] == ["USW00000001", "USW00000003", "USW00000004", "MXM00000005"]
    assert active == {"USW00000002", "USW00000003", "USW00000004", "MXM00000005"}  # 600 passes, 599 fails


def test_a_city_gets_the_nearest_eligible_station_within_60_km():
    rows = build_station_map(CITIES, *reference())
    big, small, far = rows
    assert (big["station"], big["station_name"]) == ("USW00000003", "BIGTOWN INTL")
    assert big["distance_km"] == pytest.approx(22.24, abs=0.01)
    assert small["station"] == "USW00000004"
    assert small["distance_km"] == pytest.approx(33.36, abs=0.01)
    assert (far["station"], far["distance_km"], far["weight"]) == (None, None, 0.0)  # nearest is 411 km away


def test_weights_are_population_shares_of_the_matched_cities():
    big, small, far = build_station_map(CITIES, *reference())
    assert (big["population"], small["population"]) == (300000, 100000)
    assert (big["weight"], small["weight"]) == (0.75, 0.25)  # Farplace's 50,000 is left out


def test_a_misleading_census_position_can_be_replaced_with_a_stated_one():
    moved = build_station_map(CITIES, *reference(), overrides={("Farplace town", "Texas"): (31.2, -95.0)})
    assert moved[2]["station"] == "USW00000004"
    assert moved[2]["distance_km"] == pytest.approx(11.12, abs=0.01)
    assert [round(r["weight"], 4) for r in moved] == [0.6667, 0.2222, 0.1111]  # 300, 100 and 50 of 450 thousand


def test_a_city_missing_from_the_census_file_is_an_error_not_a_skip():
    bad = CITIES + [{"respondent": "X", "place": "Typo city", "state": "Texas", "basis": "agreed", "note": ""}]
    with pytest.raises(MappingError, match="Typo city"):
        build_station_map(bad, *reference())


def test_the_committed_city_table_is_well_formed():
    cities = read_cities(Path(__file__).parent.parent / "reference" / "ba_cities.csv")
    # 53 areas reporting at the end of 2026, plus WACM and WAUW, which reported until 2026.
    assert len({c["respondent"] for c in cities}) == 55
    assert {c["basis"] for c in cities} == {"agreed", "reviewed", "anchor"}
    # A city belongs to one area at a time: the only repeats are between a retired area
    # and the areas that took over its load.
    retired = {"WACM", "WAUW"}
    current = [(c["place"], c["state"]) for c in cities if c["respondent"] not in retired]
    former = [(c["place"], c["state"]) for c in cities if c["respondent"] in retired]
    assert len(set(current)) == len(current)
    assert len(set(former)) == len(former)
    per_area = {}
    for c in cities:
        per_area[c["respondent"]] = per_area.get(c["respondent"], 0) + 1
    assert max(per_area.values()) <= 5


def temp(station, hour, value, status="observed"):
    return {"station": station, "hour": f"2026-12-01T{hour:02d}", "temperature_c": value, "status": status}


def station_map():
    return [
        {"respondent": "X", "station": "A", "weight": 0.75},
        {"respondent": "X", "station": "B", "weight": 0.25},
        {"respondent": "Y", "station": "A", "weight": 0.25},  # two cities, one station
        {"respondent": "Y", "station": "A", "weight": 0.75},
        {"respondent": "Y", "station": None, "weight": 0.0},  # an unmatched city
    ]


def temps():
    rows = []
    for h in range(24):
        rows += [temp("A", h, 10.0), temp("B", h, 20.0)]
    by = {(r["station"], r["hour"][-2:]): r for r in rows}
    by["B", "02"].update(temperature_c=None, status="missing")
    by["A", "03"].update(temperature_c=None, status="missing")
    by["A", "04"].update(temperature_c=12.0, status="filled")
    return rows


def test_weighted_average_and_coverage():
    out = {(r["respondent"], r["hour"][-2:]): r for r in ba_temperature(temps(), station_map(), START, 1)}
    x1 = out["X", "01"]  # 0.75 x 10 + 0.25 x 20
    assert (x1["temperature_c"], x1["temperature_status"], x1["weight_present"]) == (12.5, "complete", 1.0)
    assert (x1["stations_expected"], x1["stations_present"]) == (2, 2)
    x2 = out["X", "02"]  # only A: three quarters of the weight
    assert (x2["temperature_c"], x2["temperature_status"], x2["weight_present"]) == (10.0, "partial", 0.75)
    x3 = out["X", "03"]  # only B: a quarter of the weight is not enough
    assert (x3["temperature_c"], x3["temperature_status"], x3["weight_present"]) == (None, "missing", 0.25)
    x4 = out["X", "04"]  # 0.75 x 12 + 0.25 x 20, three quarters from a filled hour
    assert (x4["temperature_c"], x4["weight_filled"]) == (14.0, 0.75)
    y1 = out["Y", "01"]  # both cities share station A
    assert (y1["temperature_c"], y1["weight_present"], y1["stations_expected"]) == (10.0, 1.0, 1)
    assert len(out) == 48


def demand(resp, hour, value, status="observed", kind="balancing_authority"):
    return {"respondent": resp, "respondent_name": resp, "kind": kind, "hour": f"2026-12-01T{hour:02d}",
            "demand_mwh": value, "status": status, "source_page": "p", "source_index": hour}


def test_join_keeps_every_authority_hour_once_and_loses_no_demand():
    d = [demand(r, h, 100.0 + h) for h in range(24) for r in ("X", "Y", "Z")]
    d += [demand("US48", h, 999.0, kind="eia_total") for h in range(24)]
    d[0].update(demand_mwh=None, status="missing")  # X, hour 0
    rows, report = join_demand(ba_temperature(temps(), station_map(), START, 1), d, START, 1)
    assert len(rows) == 72 and len({(r["respondent"], r["hour"]) for r in rows}) == 72
    assert not any(r["respondent"] == "US48" for r in rows)
    by = {(r["respondent"], r["hour"][-2:]): r for r in rows}
    assert (by["X", "00"]["demand_mwh"], by["X", "00"]["demand_status"], by["X", "00"]["temperature_c"]) == (None, "missing", 12.5)
    assert (by["Z", "05"]["temperature_c"], by["Z", "05"]["temperature_status"], by["Z", "05"]["stations_expected"]) == (None, "missing", 0)
    expected_total = sum(100.0 + h for h in range(24)) * 3 - 100.0
    assert report["demand_mwh_in"] == report["demand_mwh_out"] == expected_total
    assert report["rows"] == 72 and report["authorities"] == 3
    # X loses hour 00 (no demand) and hour 03 (too little weather): 22. Y loses hour 03: 23. Z has none.
    assert report["hours_with_both"] == 22 + 23
    assert report["authorities_without_stations"] == ["Z"]


def test_a_rejected_station_is_never_matched_and_the_city_moves_to_the_next_nearest():
    # A second airport 0.4 degrees north of Bigtown: 44.48 km, farther than BIGTOWN INTL's 22.24.
    places, points, _, _ = reference()
    stations = parse_stations(STATIONS_CSV + b"USW00000006,30.40,-95.0,10.0,TX,BIGTOWN REGIONAL,,,,KDDD,US\n")
    active = parse_active(INVENTORY + b"USW00000006 2025    700   700   700   700   700   700   700   700   700   700   700   700\n", 2025)
    before = build_station_map(CITIES, places, points, stations, active)
    after = build_station_map(CITIES, places, points, stations, active, exclude={"USW00000003"})
    assert before[0]["station"] == "USW00000003"
    assert (after[0]["station"], after[0]["station_name"]) == ("USW00000006", "BIGTOWN REGIONAL")
    assert after[0]["distance_km"] == pytest.approx(44.48, abs=0.01)
    assert all(r["station"] != "USW00000003" for r in after)
    # With nothing else in reach, the city is left unmatched and carries no weight.
    alone = build_station_map(CITIES, *reference(), exclude={"USW00000003"})
    assert (alone[0]["station"], alone[0]["weight"]) == (None, 0.0)


def test_a_station_missing_temperature_for_over_five_percent_of_hours_is_rejected():
    from grid_weather.join import gappy_stations
    report = {"A": {"hours_missing": 438}, "B": {"hours_missing": 439}, "C": {"hours_missing": 0}}
    assert gappy_stations(report, 8760) == {"B": 439}  # 5% of 8,760 is exactly 438


def test_stations_noaa_has_no_file_for_are_recorded_not_fatal(tmp_path, monkeypatch):
    from grid_weather import noaa
    from grid_weather.join import _station_files
    from grid_weather.rawstore import NotFound

    def nothing(url):
        raise NotFound("not found")

    monkeypatch.setattr(noaa.fetch_observations, "__defaults__", (nothing, None))
    where, missing = _station_files(tmp_path, ["USW00000003"], 2025, reuse=False)
    assert where == {} and missing == ["USW00000003"]
