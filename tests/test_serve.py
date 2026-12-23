"""Milestone six: the API hands the timeline exactly what the pipeline produced.

A small made-up period: two areas, four UTC days from 2025-03-03T00, so three full
analysis days (each 08:00 UTC to 07:59 UTC). Expected numbers are worked by hand.
"""
import json
from datetime import datetime, timedelta

import pytest

from grid_weather.analyse import analyse
from grid_weather.serve import Api, wsgi

FIRST = datetime(2025, 3, 3, 0)
HOURS = 96


def rows():
    out = []
    for h in range(HOURS):
        when = (FIRST + timedelta(hours=h)).strftime("%Y-%m-%dT%H")
        day = (h - 8) // 24  # analysis day number; -1 before the first 08:00
        out.append({"respondent": "X", "hour": when, "demand_mwh": 100.0 + 10 * day, "demand_status": "observed",
                    "temperature_c": 10.0 + day, "temperature_status": "complete",
                    "weight_present": 1.0, "weight_filled": 0.0})
        out.append({"respondent": "Y", "hour": when, "demand_mwh": 50.0, "demand_status": "observed",
                    "temperature_c": None, "temperature_status": "missing",
                    "weight_present": 0.0, "weight_filled": 0.0})
    # One hour of X on the second analysis day was never reported.
    gap = next(r for r in out if r["respondent"] == "X" and r["hour"] == "2025-03-04T12")
    gap.update(demand_mwh=None, demand_status="missing")
    return out


@pytest.fixture
def api(tmp_path):
    (tmp_path / "index.html").write_text("<h1>timeline</h1>", encoding="utf-8")
    (tmp_path / "app.js").write_text("// js", encoding="utf-8")
    data = rows()
    return Api(data, analyse(data), {"X": "Area X Power", "Y": "Area Y Electric"}, tmp_path,
               source={"start": "2025-03-03", "days": 4})


def get(api, path):
    status, kind, body = api.get(path)
    assert kind.startswith("application/json")
    return status, json.loads(body)


def test_areas_lists_every_area_with_its_name_and_status(api):
    status, areas = get(api, "/api/areas.json")
    assert status == 200
    assert [(a["id"], a["name"], a["status"]) for a in areas] == [
        ("X", "Area X Power", "not_measured"), ("Y", "Area Y Electric", "not_measured")]
    assert areas[0]["days"] == 3 and areas[1]["days"] == 0


def test_daily_covers_every_full_day_and_shows_gaps_as_nulls(api):
    _, d = get(api, "/api/areas/X/daily.json")
    assert d["days"] == ["2025-03-03", "2025-03-04", "2025-03-05"]
    assert d["demand_mw"] == [100.0, 110.0, 120.0]  # the missing hour leaves 23 hours of 110
    assert d["temperature_c"] == [10.0, 11.0, 12.0]
    assert d["demand_hours"] == [24, 23, 24]
    assert d["used_in_analysis"] == [True, True, True]

    _, y = get(api, "/api/areas/Y/daily.json")
    assert y["demand_mw"] == [50.0, 50.0, 50.0]  # demand is still shown without weather
    assert y["temperature_c"] == [None, None, None]
    assert y["used_in_analysis"] == [False, False, False]


def test_hourly_is_every_hour_in_order_and_loses_no_demand(api):
    _, h = get(api, "/api/areas/X/hourly.json")
    assert h["start"] == "2025-03-03T00" and h["hours"] == HOURS
    assert len(h["demand_mwh"]) == len(h["temperature_c"]) == HOURS
    assert h["demand_mwh"][36] is None  # 2025-03-04T12
    assert h["legend"]["demand_status"][h["demand_status"][36]] == "missing"
    # Reconcile against the input, worked without the API.
    expected = sum(r["demand_mwh"] for r in rows() if r["respondent"] == "X" and r["demand_mwh"] is not None)
    assert sum(v for v in h["demand_mwh"] if v is not None) == expected


def test_meta_states_the_period_and_the_rules(api):
    _, m = get(api, "/api/meta.json")
    assert m["period"] == {"start": "2025-03-03", "days": 4}
    assert m["rules"]["balance_c"] == 18.0
    assert m["areas"] == {"total": 2, "measured": 0}


def test_unknown_things_are_404_and_nothing_outside_the_web_folder_is_served(api, tmp_path):
    assert get(api, "/api/areas/NOPE/daily.json")[0] == 404
    assert get(api, "/api/nothing.json")[0] == 404
    (tmp_path.parent / "secret.txt").write_text("no", encoding="utf-8")
    for path in ("/../secret.txt", "/..%2Fsecret.txt", "/%2e%2e/secret.txt", "/missing.html"):
        assert api.get(path)[0] == 404


def test_the_page_and_its_files_are_served(api):
    status, kind, body = api.get("/")
    assert (status, kind) == (200, "text/html; charset=utf-8") and b"timeline" in body
    assert api.get("/app.js")[1] == "text/javascript; charset=utf-8"


def test_wsgi_wrapper_answers_get_only(api):
    app = wsgi(api)
    seen = {}

    def start(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    body = b"".join(app({"REQUEST_METHOD": "GET", "PATH_INFO": "/api/meta.json"}, start))
    assert seen["status"].startswith("200") and json.loads(body)["areas"]["total"] == 2
    assert seen["headers"]["Content-Length"] == str(len(body))
    b"".join(app({"REQUEST_METHOD": "POST", "PATH_INFO": "/api/meta.json"}, start))
    assert seen["status"].startswith("405")


def test_an_area_id_that_could_be_a_path_is_refused(tmp_path):
    (tmp_path / "index.html").write_text("x", encoding="utf-8")
    data = [dict(r, respondent="../X") for r in rows() if r["respondent"] == "X"]
    with pytest.raises(ValueError, match="area id"):
        Api(data, {"areas": {}, "rules": {}}, {}, tmp_path, source={"start": "2025-03-03", "days": 4})


def test_export_writes_the_same_answers_as_files(api, tmp_path):
    out = tmp_path / "site"
    assert api.export(out) == 6 + 2  # meta, areas, two areas x daily and hourly; index.html and app.js
    assert json.loads((out / "api" / "areas" / "X" / "daily.json").read_bytes()) == get(api, "/api/areas/X/daily.json")[1]
    assert (out / "index.html").exists()
