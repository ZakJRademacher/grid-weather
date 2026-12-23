"""Milestone one: a week of EIA demand is fetched, stored untouched and loads back correctly.

The tests talk to a small stand-in for the EIA API, so they need no key and no network.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from grid_weather.eia import IngestError, fetch_demand, load_run, summarise, window

KEY = "SECRET-TEST-KEY-123"
START = date(2026, 12, 1)
NOW = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)


def make_rows(respondents=("ERCO", "PJM", "CISO"), days=7, start=START):
    """Every respondent, every hour: the complete week the API should return."""
    first = datetime(start.year, start.month, start.day)
    rows = []
    for h in range(days * 24):
        period = (first + timedelta(hours=h)).strftime("%Y-%m-%dT%H")
        for i, r in enumerate(respondents):
            rows.append(
                {
                    "period": period,
                    "respondent": r,
                    "respondent-name": f"{r} name",
                    "type": "D",
                    "type-name": "Demand",
                    "value": str(10000 + h + i),
                    "value-units": "megawatthours",
                }
            )
    return rows


class FakeEia:
    """Answers like the EIA v2 API: slices rows by offset and length, reports the total."""

    def __init__(self, rows, lie_about_total=None):
        self.rows = rows
        self.lie = lie_about_total
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        q = parse_qs(urlsplit(url).query)
        offset, length = int(q["offset"][0]), int(q["length"][0])
        total = self.lie if self.lie is not None else len(self.rows)
        payload = {
            "response": {
                "total": str(total),
                "frequency": "hourly",
                "data": self.rows[offset : offset + length],
            },
            "request": {"command": "/v2/electricity/rto/region-data/data/"},
            "apiVersion": "2.1.8",
        }
        # Odd spacing on purpose: stored bytes must match these, not a re-serialised copy.
        return json.dumps(payload, indent=1).encode("utf-8")


def fetch(tmp_path, fake, **kw):
    return fetch_demand(START, 7, KEY, tmp_path, get=fake, page_size=100, now=NOW, **kw)


def test_window_is_168_utc_hours():
    assert window(START, 7) == ("2026-12-01T00", "2026-12-07T23")


def test_every_page_is_requested_until_the_total_is_reached(tmp_path):
    fake = FakeEia(make_rows())  # 504 rows -> 6 pages of 100
    fetch(tmp_path, fake)
    offsets = [int(parse_qs(urlsplit(u).query)["offset"][0]) for u in fake.urls]
    assert offsets == [0, 100, 200, 300, 400, 500]
    q = parse_qs(urlsplit(fake.urls[0]).query)
    assert q["start"] == ["2026-12-01T00"] and q["end"] == ["2026-12-07T23"]
    assert q["frequency"] == ["hourly"] and q["facets[type][]"] == ["D"]


def test_pages_are_stored_byte_for_byte(tmp_path):
    rows = make_rows()
    fake = FakeEia(rows)
    run = fetch(tmp_path, fake)
    replay = FakeEia(rows)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["pages"]) == 6
    for i, page in enumerate(manifest["pages"]):
        assert (run / page["file"]).read_bytes() == replay(fake.urls[i])
    assert manifest["rows_fetched"] == manifest["total_reported"] == 504


def test_loaded_rows_match_the_source_and_carry_lineage(tmp_path):
    rows = make_rows()
    run = fetch(tmp_path, FakeEia(rows))
    loaded = load_run(run)
    assert [{k: v for k, v in r.items() if not k.startswith("source_")} for r in loaded] == rows
    assert loaded[0]["source_page"] == "page-0000.json" and loaded[0]["source_index"] == 0
    assert loaded[101]["source_page"] == "page-0001.json" and loaded[101]["source_index"] == 1
    # Independent control total: add the values straight from the generated rows.
    assert sum(int(r["value"]) for r in loaded) == sum(int(r["value"]) for r in rows)


def test_api_key_is_never_written_to_disk(tmp_path):
    run = fetch(tmp_path, FakeEia(make_rows()))
    for f in run.rglob("*"):
        if f.is_file():
            assert KEY.encode() not in f.read_bytes(), f.name


def test_short_fetch_fails_and_leaves_nothing_behind(tmp_path):
    fake = FakeEia(make_rows(), lie_about_total=600)  # says 600, only has 504
    with pytest.raises(IngestError, match="504.*600"):
        fetch(tmp_path, fake)
    assert list(tmp_path.iterdir()) == []


def test_api_error_does_not_leak_the_key(tmp_path):
    def broken(url: str) -> bytes:
        return json.dumps({"error": "bad request"}).encode()

    with pytest.raises(IngestError) as e:
        fetch_demand(START, 7, KEY, tmp_path, get=broken, now=NOW)
    assert KEY not in str(e.value)
    assert list(tmp_path.iterdir()) == []


def test_a_changed_raw_file_is_caught_on_load(tmp_path):
    run = fetch(tmp_path, FakeEia(make_rows()))
    page = run / "page-0002.json"
    page.write_bytes(page.read_bytes().replace(b"10070", b"99999", 1))
    with pytest.raises(IngestError, match="page-0002.json"):
        load_run(run)


def test_summary_of_a_complete_week(tmp_path):
    run = fetch(tmp_path, FakeEia(make_rows()))
    assert summarise(load_run(run), START, 7) == {
        "rows": 504,
        "respondents": 3,
        "hours_expected": 168,
        "duplicate_rows": 0,
        "missing_respondent_hours": 0,
        "empty_values": 0,
        "rows_outside_window": 0,
    }


def test_summary_counts_gaps_duplicates_and_empty_values_without_fixing_them(tmp_path):
    rows = make_rows()
    del rows[10]  # one respondent-hour never arrives
    rows.append(dict(rows[0]))  # one row arrives twice
    rows[5]["value"] = None  # one reading is empty
    run = fetch(tmp_path, FakeEia(rows))
    loaded = load_run(run)
    assert len(loaded) == 504  # nothing dropped, nothing filled
    s = summarise(loaded, START, 7)
    assert (s["missing_respondent_hours"], s["duplicate_rows"], s["empty_values"]) == (1, 1, 1)


def test_a_failed_request_never_repeats_the_address_which_holds_the_key(monkeypatch):
    from urllib.error import HTTPError, URLError

    from grid_weather import rawstore

    address = f"https://api.example/v2/data?api_key={KEY}"
    for failure in (HTTPError(address, 403, "Forbidden", None, None),
                    URLError("timed out"), ValueError(f"unknown url type: {address}")):
        def boom(request, timeout, failure=failure):
            raise failure
        monkeypatch.setattr(rawstore, "urlopen", boom)
        with pytest.raises(IngestError) as e:
            rawstore.http_get(address)
        assert KEY not in str(e.value)
        assert e.value.__cause__ is None and e.value.__suppress_context__


def test_the_key_travels_only_as_the_api_key_parameter(tmp_path):
    fake = FakeEia(make_rows())
    seen = []

    def get(url):
        seen.append(url)
        return fake(url)

    fetch_demand(START, 7, KEY, tmp_path, get=get, now=NOW)
    assert seen and all(u.startswith("https://api.eia.gov/") and u.count(KEY) == 1 and f"api_key={KEY}" in u for u in seen)


# --- added after an outside review ---

def test_a_response_that_repeats_the_key_is_refused_and_nothing_is_stored(tmp_path):
    from grid_weather.eia import fetch_demand
    from grid_weather.rawstore import IngestError
    key = "K" * 40
    body = json.dumps({"request": {"params": {"api_key": key}},
                       "response": {"total": "1", "data": [{"period": "2026-12-01T00", "respondent": "X", "value": "1"}]}})
    with pytest.raises(IngestError) as e:
        fetch_demand(date(2026, 12, 1), 1, key, tmp_path, get=lambda url: body.encode())
    assert key not in str(e.value)
    assert not [p for p in tmp_path.iterdir() if not p.name.startswith(".")] and not list(tmp_path.glob("*/page-*"))


def test_a_failed_request_reports_the_status_code_only(monkeypatch):
    import io
    from urllib.error import HTTPError
    from grid_weather import rawstore
    url = "https://example.invalid/?api_key=" + "K" * 40

    def boom(request, timeout):
        raise HTTPError(url, 500, "error for " + url, {}, io.BytesIO(b""))
    monkeypatch.setattr(rawstore, "urlopen", boom)
    with pytest.raises(rawstore.IngestError) as e:
        rawstore.http_get(url)
    assert str(e.value) == "request failed: HTTP 500"
