"""The published copy in site/ must match the page in web/ and hang together.

site/ is written by `python -m grid_weather.serve --export site`. The raw and processed data
are not in git, so these checks use only what is committed.
"""
import json
import re
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SITE, WEB = ROOT / "site", ROOT / "web"

pytestmark = pytest.mark.skipif(not SITE.exists(), reason="site/ has not been exported")


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_published_page_is_the_current_page():
    for f in WEB.iterdir():
        read = Path.read_bytes if f.suffix == ".png" else text
        assert read(SITE / f.name) == read(f), f"{f.name} differs: export the site again"


def test_a_shared_link_shows_a_title_and_a_picture_that_is_published():
    page = text(SITE / "index.html")
    tags = dict(re.findall(r'<meta (?:property|name)="((?:og|twitter):[^"]+)" content="([^"]+)">', page))
    home = "https://zakjrademacher.github.io/grid-weather/"
    assert tags["og:url"] == home
    assert tags["og:title"] and tags["og:description"] and tags["og:image:alt"]
    assert tags["twitter:card"] == "summary_large_image"
    assert tags["og:image"].startswith(home)  # link previews need the full address
    picture = (SITE / tags["og:image"].removeprefix(home)).read_bytes()
    assert picture[:8] == bytes([137, 80, 78, 71, 13, 10, 26, 10])
    size = struct.unpack(">II", picture[16:24])
    assert size == (1200, 630) == (int(tags["og:image:width"]), int(tags["og:image:height"]))


def test_every_listed_area_has_its_two_files_and_nothing_is_orphaned():
    areas = json.loads((SITE / "api" / "areas.json").read_bytes())
    ids = [a["id"] for a in areas]
    assert sorted(p.name for p in (SITE / "api" / "areas").iterdir()) == sorted(ids)
    meta = json.loads((SITE / "api" / "meta.json").read_bytes())
    assert meta["areas"] == {"total": len(ids), "measured": sum(a["status"] == "measured" for a in areas)}
    for i in ids:
        daily = json.loads((SITE / "api" / "areas" / i / "daily.json").read_bytes())
        hourly = json.loads((SITE / "api" / "areas" / i / "hourly.json").read_bytes())
        assert daily["id"] == hourly["id"] == i
        n = len(daily["days"])
        assert all(len(daily[k]) == n for k in ("demand_mw", "temperature_c", "used_in_analysis"))
        assert len(hourly["demand_mwh"]) == len(hourly["temperature_c"]) == hourly["hours"] == meta["period"]["days"] * 24


def test_the_published_figures_match_the_results_document():
    areas = {a["id"]: a for a in json.loads((SITE / "api" / "areas.json").read_bytes())}
    results = text(ROOT / "docs" / "RESULTS.md")
    for i, a in areas.items():
        # The last match: the before-and-after table higher up also names two areas.
        row = [line for line in results.splitlines() if line.startswith(f"| {i} |")][-1]
        if a["status"] != "measured":
            assert "not measured" in row
            continue
        for name in ("heating", "cooling"):
            if a[name]["status"] != "not_measured":
                assert f"| {a[name]['mw_per_degree']:.1f}" in row, f"{i} {name}"
