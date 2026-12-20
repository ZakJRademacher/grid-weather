"""Milestone two: NOAA hourly station files are fetched, stored untouched and load back correctly.

The tests build small station files and serve them from a stand-in, so they need no network.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import duckdb
import pytest

from grid_weather.noaa import (
    STATION_LIST_URL,
    fetch_observations,
    fetch_station_list,
    load_temperatures,
    observations_url,
    summarise_temperatures,
)
from grid_weather.rawstore import IngestError, NotFound

START = date(2026, 12, 1)
NOW = datetime(2026, 12, 20, 9, 0, 0, tzinfo=timezone.utc)
A, B, C = "USW00012960", "USW00094846", "USW00023174"


def parquet_bytes(tmp_path, rows):
    """A station file in NOAA's layout (only the columns the loader reads)."""
    path = tmp_path / f"fixture-{len(list(tmp_path.glob('fixture-*')))}.parquet"
    con = duckdb.connect()
    con.execute(
        "create table t(STATION varchar, DATE varchar, temperature double,"
        " temperature_Quality_Code varchar, temperature_Report_Type varchar)"
    )
    con.executemany("insert into t values (?, ?, ?, ?, ?)", rows)
    con.execute(f"copy t to '{path.as_posix()}' (format parquet)")
    con.close()
    body = path.read_bytes()
    path.unlink()
    return body


def messy_week(station):
    """A hand-built week with every problem the summary must count.

    Readings arrive at 53 minutes past each hour, as real airport stations report.
    """
    first = datetime(2026, 12, 1)
    rows = []
    for h in range(168):
        if h == 5:
            continue  # hour 5 has no reading at all
        t = first + timedelta(hours=h, minutes=53)
        rows.append((station, t.strftime("%Y-%m-%dT%H:%M:%S"), 10.0 + h / 10, None, "FM15"))
    rows.append((station, "2026-12-01T00:00:00", 9.9, None, "FM12"))  # second reading in hour 0
    rows.append((station, "2026-12-01T05:10:00", None, None, None))  # hour 5: a row, but no temperature
    rows.append((station, "2026-12-02T07:01:00", None, None, None))
    rows.append((station, "2026-12-03T07:01:00", None, None, None))
    rows.append((station, "2026-11-30T23:53:00", 1.0, None, "FM15"))  # just before the week
    rows.append((station, "2026-12-08T00:53:00", 2.0, None, "FM15"))  # just after the week
    return rows


class FakeNoaa:
    def __init__(self, files):
        self.files = files
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        if url not in self.files:
            raise NotFound("not found")
        return self.files[url]


@pytest.fixture
def served(tmp_path):
    return {
        observations_url(A, 2026): parquet_bytes(tmp_path, messy_week(A)),
        observations_url(C, 2026): parquet_bytes(tmp_path, [(C, "2026-12-01T00:53:00", 15.0, None, "FM15")]),
    }


def test_files_are_requested_by_station_and_stored_byte_for_byte(tmp_path, served):
    fake = FakeNoaa(served)
    run = fetch_observations([A, C], 2026, tmp_path / "raw", get=fake, now=NOW)
    assert fake.urls == [observations_url(A, 2026), observations_url(C, 2026)]
    assert fake.urls[0].endswith("/access/by-year/2026/parquet/GHCNh_USW00012960_2026.parquet")
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert [f["station"] for f in manifest["files"]] == [A, C]
    for f in manifest["files"]:
        assert (run / f["file"]).read_bytes() == served[f["url"]]
    assert manifest["stations_missing"] == []


def test_a_station_with_no_file_is_recorded_not_hidden(tmp_path, served):
    run = fetch_observations([A, B, C], 2026, tmp_path / "raw", get=FakeNoaa(served), now=NOW)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["stations_requested"] == [A, B, C]
    assert manifest["stations_missing"] == [B]
    assert len(manifest["files"]) == 2


def test_nothing_is_stored_when_no_station_has_a_file(tmp_path):
    raw = tmp_path / "raw"
    with pytest.raises(IngestError, match="no station"):
        fetch_observations([A, B], 2026, raw, get=FakeNoaa({}), now=NOW)
    assert list(raw.iterdir()) == []


def test_an_error_page_is_not_mistaken_for_data(tmp_path, served):
    raw = tmp_path / "raw"
    served[observations_url(C, 2026)] = b"<html><body>Service unavailable</body></html>"
    with pytest.raises(IngestError, match=C):
        fetch_observations([A, C], 2026, raw, get=FakeNoaa(served), now=NOW)
    assert list(raw.iterdir()) == []


def test_a_malformed_station_id_is_refused_before_any_request(tmp_path):
    fake = FakeNoaa({})
    with pytest.raises(IngestError, match="station id"):
        fetch_observations([A, "../../etc"], 2026, tmp_path / "raw", get=fake, now=NOW)
    assert fake.urls == []


def test_loading_keeps_every_row_in_the_week_and_where_it_came_from(tmp_path, served):
    run = fetch_observations([A, C], 2026, tmp_path / "raw", get=FakeNoaa(served), now=NOW)
    rows = load_temperatures(run, START, 7)
    a = [r for r in rows if r["STATION"] == A]
    fixture = messy_week(A)
    assert len(a) == 171  # 167 hourly + 1 extra + 3 without temperature; the 2 outside are left out
    assert all("2026-12-01" <= r["DATE"] < "2026-12-08" for r in rows)
    assert sum(1 for r in a if r["temperature"] is None) == 3  # kept, not dropped
    assert len({(r["source_file"], r["source_row"]) for r in rows}) == len(rows)
    for r in a:  # each row points back at the exact line of the file it came from
        assert fixture[r["source_row"]][1] == r["DATE"]
        assert r["source_file"] == f"GHCNh_{A}_2026.parquet"
    # Independent control total, worked from the fixture rather than the loader.
    expected = sum(t[2] for t in fixture if t[2] is not None and "2026-12-01" <= t[1] < "2026-12-08")
    assert sum(r["temperature"] for r in a if r["temperature"] is not None) == pytest.approx(expected)


def test_a_changed_station_file_is_caught_on_load(tmp_path, served):
    run = fetch_observations([A, C], 2026, tmp_path / "raw", get=FakeNoaa(served), now=NOW)
    f = run / f"GHCNh_{C}_2026.parquet"
    f.write_bytes(f.read_bytes() + b" ")
    with pytest.raises(IngestError, match=C):
        load_temperatures(run, START, 7)


def test_summary_counts_gaps_without_filling_them(tmp_path, served):
    run = fetch_observations([A, B, C], 2026, tmp_path / "raw", get=FakeNoaa(served), now=NOW)
    s = summarise_temperatures(load_temperatures(run, START, 7), [A, B, C], START, 7)
    assert s[A] == {
        "rows": 171,
        "rows_without_temperature": 3,
        "hours_expected": 168,
        "hours_with_temperature": 167,
        "hours_without_temperature": 1,
    }
    assert s[B] == {  # no file at all: still listed, as a week of nothing
        "rows": 0,
        "rows_without_temperature": 0,
        "hours_expected": 168,
        "hours_with_temperature": 0,
        "hours_without_temperature": 168,
    }
    assert s[C]["hours_with_temperature"] == 1 and s[C]["hours_without_temperature"] == 167


def test_station_list_is_stored_byte_for_byte(tmp_path):
    body = b"GHCN_ID,LATITUDE,LONGITUDE,ELEVATION,STATE,NAME,GSN,(US)HCN_(US)CRN,WMO_ID,ICAO,ISO_CODE\nUSW00012960,29.98,-95.36,29.0,TX,HOUSTON INTERCONT AP,,,72243,KIAH,US\n"
    run = fetch_station_list(tmp_path / "raw", get=FakeNoaa({STATION_LIST_URL: body}), now=NOW)
    assert (run / "ghcnh-station-list.csv").read_bytes() == body
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"][0]["bytes"] == len(body)


def test_station_list_with_an_unexpected_header_is_refused(tmp_path):
    raw = tmp_path / "raw"
    with pytest.raises(IngestError, match="header"):
        fetch_station_list(raw, get=FakeNoaa({STATION_LIST_URL: b"<html>moved</html>"}), now=NOW)
    assert list(raw.iterdir()) == []
