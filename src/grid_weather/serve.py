"""A small read-only API over the processed tables, and the timeline page that uses it.

Everything is worked out once at start-up from one processed folder and held as ready JSON,
so a request is a dictionary lookup. Paths end in .json and take no parameters, so the same
answers can be written to disk and served as plain files.

  /api/meta.json                 the period, the analysis rules, how many areas were measured
  /api/areas.json                every area: name, status, heating and cooling response
  /api/areas/<id>/daily.json     one value per analysis day (08:00 UTC to 07:59 UTC)
  /api/areas/<id>/hourly.json    every hour as stored, with its status
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote
from wsgiref.simple_server import make_server

import duckdb

from . import analyse

PROJECT = Path(__file__).resolve().parents[2]
HOUR = "%Y-%m-%dT%H"
MIN_HOURS = analyse.MIN_HOURS_PER_DAY
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".png": "image/png"}
JSON = "application/json; charset=utf-8"
AREA_ID = re.compile(r"^[A-Z0-9]{1,12}$")


def _mean(values: list[float], digits: int) -> float | None:
    """The mean, or None when too few hours of the day have a value to speak for it."""
    return round(sum(values) / len(values), digits) if len(values) >= MIN_HOURS else None


class Api:
    """Answers GET requests from memory. get(path) returns (status, content type, body)."""

    def __init__(self, rows: list[dict], analysis: dict, names: dict[str, str], web_root: Path, source: dict):
        self._pages: dict[str, bytes] = {}
        self._files = {p.name: p for p in Path(web_root).iterdir() if p.is_file() and p.suffix in TYPES}
        by_area: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            by_area[r["respondent"]].append(r)
        used: dict[str, set[str]] = defaultdict(set)
        for d in analyse.daily(rows)[0]:
            used[d["respondent"]].add(d["day"])

        areas = []
        for area in sorted(by_area):
            if not AREA_ID.match(area):
                raise ValueError(f"not a usable area id: {area!r}")  # ids become paths
            hours = sorted(by_area[area], key=lambda r: r["hour"])
            self._put(f"/api/areas/{area}/hourly.json", self._hourly(area, hours))
            self._put(f"/api/areas/{area}/daily.json", self._daily(area, hours, used[area]))
            result = dict(analysis["areas"][area])
            areas.append({"id": area, "name": names.get(area, area), **result})
        self._put("/api/areas.json", areas)
        self._put("/api/meta.json", {
            "period": {"start": source["start"], "days": source["days"]},
            "timezone": "UTC",
            "rules": analysis["rules"],
            "areas": {"total": len(areas), "measured": sum(a["status"] == "measured" for a in areas)},
        })

    def _put(self, path: str, value) -> None:
        self._pages[path] = json.dumps(value, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def _hourly(area: str, hours: list[dict]) -> dict:
        first = datetime.strptime(hours[0]["hour"], HOUR)
        for i, r in enumerate(hours):
            if r["hour"] != (first + timedelta(hours=i)).strftime(HOUR):
                raise ValueError(f"{area}: hours are not one per hour in order at {r['hour']}")
        d_legend = sorted({r["demand_status"] for r in hours})
        t_legend = sorted({r["temperature_status"] for r in hours})
        return {
            "id": area, "start": hours[0]["hour"], "hours": len(hours),
            "demand_mwh": [r["demand_mwh"] for r in hours],
            "temperature_c": [None if r["temperature_c"] is None else round(r["temperature_c"], 2) for r in hours],
            "demand_status": [d_legend.index(r["demand_status"]) for r in hours],
            "temperature_status": [t_legend.index(r["temperature_status"]) for r in hours],
            "legend": {"demand_status": d_legend, "temperature_status": t_legend},
        }

    @staticmethod
    def _daily(area: str, hours: list[dict], used: set[str]) -> dict:
        """What the timeline draws: each full analysis day's mean demand and mean temperature.

        Demand is shown whether or not the day had weather; a day needs 20 hours of a
        measure to get a value for it. used_in_analysis says whether the day went into the fit.
        """
        buckets: dict[date, list[dict]] = defaultdict(list)
        for r in hours:
            start = datetime.strptime(r["hour"], HOUR) - timedelta(hours=analyse.DAY_START_HOUR)
            buckets[start.date()].append(r)
        out = {"id": area, "day_starts_utc_hour": analyse.DAY_START_HOUR, "days": [], "demand_mw": [],
               "temperature_c": [], "demand_hours": [], "temperature_hours": [], "used_in_analysis": []}
        for day in sorted(buckets):
            got = buckets[day]
            if len(got) < 24:
                continue  # the part-days at either end of the period
            demand = [r["demand_mwh"] for r in got if r["demand_status"] == "observed" and r["demand_mwh"] is not None]
            temps = [r["temperature_c"] for r in got if r["temperature_c"] is not None]
            out["days"].append(day.isoformat())
            out["demand_mw"].append(_mean(demand, 1))
            out["temperature_c"].append(_mean(temps, 2))
            out["demand_hours"].append(len(demand))
            out["temperature_hours"].append(len(temps))
            out["used_in_analysis"].append(day.isoformat() in used)
        return out

    def get(self, path: str) -> tuple[int, str, bytes]:
        path = unquote(path)
        if path in self._pages:
            return 200, JSON, self._pages[path]
        if path.startswith("/api/"):
            return 404, JSON, b'{"error":"not found"}'
        name = "index.html" if path == "/" else path[1:]
        file = self._files.get(name)  # only files listed at start-up, by exact name
        if file is None:
            return 404, JSON, b'{"error":"not found"}'
        return 200, TYPES[file.suffix], file.read_bytes()

    def export(self, out: Path) -> int:
        """Write every answer and the page as plain files, for hosting without a server."""
        out = Path(out)
        for path, body in self._pages.items():
            target = out / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        for name, file in self._files.items():
            (out / name).write_bytes(file.read_bytes())
        return len(self._pages) + len(self._files)


def wsgi(api: Api):
    def app(environ, start_response):
        if environ["REQUEST_METHOD"] not in ("GET", "HEAD"):
            status, kind, body = 405, JSON, b'{"error":"read-only"}'
        else:
            status, kind, body = api.get(environ.get("PATH_INFO", "/"))
        reason = {200: "OK", 404: "Not Found", 405: "Method Not Allowed"}[status]
        start_response(f"{status} {reason}", [("Content-Type", kind), ("Content-Length", str(len(body))),
                                              ("X-Content-Type-Options", "nosniff")])
        return [b"" if environ["REQUEST_METHOD"] == "HEAD" else body]
    return app


def from_processed(folder: Path, web_root: Path) -> Api:
    con = duckdb.connect()
    cur = con.execute(
        "select respondent, hour, demand_mwh, demand_status, temperature_c, temperature_status,"
        " weight_present, weight_filled from read_parquet(?)", [(folder / "ba_hourly.parquet").as_posix()])
    cols = [c[0] for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    names = dict(con.execute(
        "select respondent, any_value(respondent_name) from read_parquet(?) group by 1",
        [(folder / "demand_hourly.parquet").as_posix()]).fetchall())
    result = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
    return Api(rows, result, names, web_root, source=result["source"])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Serve the timeline and its API from one processed folder.")
    p.add_argument("--start", type=date.fromisoformat, default=date(2025, 1, 1))
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--processed", type=Path, default=PROJECT / "data" / "processed")
    p.add_argument("--web", type=Path, default=PROJECT / "web")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--export", type=Path, help="write the answers and the page to this folder and stop")
    args = p.parse_args(argv)
    api = from_processed(args.processed / f"{args.start.isoformat()}_{args.days}d", args.web)
    if args.export:
        print(f"Wrote {api.export(args.export)} files to {args.export}")
        return 0
    with make_server("127.0.0.1", args.port, wsgi(api)) as server:
        print(f"Timeline at http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
