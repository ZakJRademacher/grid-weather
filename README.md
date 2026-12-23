# Grid Weather

![The timeline for PJM in 2025: a sentence giving the heating and cooling response, daily demand through the year, and daily temperature drawn from the 18 C line](docs/timeline.jpg)

How much more electricity does the United States use when it gets colder or hotter? This
project joins a year of hourly demand from every grid operator in the lower 48 states to
hourly temperatures from NOAA weather stations, and answers with two numbers per operator.
For PJM, the largest, each degree a day ran colder than 18 °C added **1,457 MW** to average
demand in 2025, and each degree warmer added **3,901 MW**.

**[Open the live timeline](https://zakjrademacher.github.io/grid-weather/)** · [2025 results for every operator](docs/RESULTS.md) · [the method](docs/METHOD.md) · [why it is built this way](docs/decisions.md)

## What I found

- **Heat costs the grid more than cold.** In 46 of the 49 operators where both could be
  measured, a degree of heat added more demand than a degree of cold. The typical operator
  saw demand rise **4.4%** per degree of heat and **2.3%** per degree of cold.
- **52 of 53 operators could be measured.** One in rural Montana has no qualifying weather
  station within 60 km of its towns, and the output says so instead of guessing.
- **The figures predict days they never saw.** Days 15 to 21 of every month were held back.
  Predicting them from weather beat predicting from the calendar alone for all 52
  operators, cutting the typical error by 48%.

These are associations in one year of history, with temperature from up to five cities per
operator. They are not forecasts. [RESULTS.md](docs/RESULTS.md) lists what the method cannot show.

## How it works

```
EIA API ──► raw pages ──┐
                        ├─► clean ─► join ─► analyse ─► API ─► timeline
NOAA files ► raw files ─┘
```

1. **Ingest.** Hourly demand comes from the EIA open data API; station observations come
   from NOAA's GHCNh files. Every response is stored byte for byte with a SHA-256
   fingerprint, and a fetch either completes or leaves nothing behind.
2. **Clean.** Readings are aligned to UTC hours, stamped by the hour's end as EIA publishes them.
   Temperatures no place on Earth has recorded are rejected. Weather gaps of up to three hours are
   filled and marked; demand is never filled. Every gap, duplicate and rejected reading is
   counted.
3. **Join.** Each operator is represented by up to five of its largest cities. Each city
   takes the nearest airport station that reported temperature all year, and the operator's
   temperature is the population-weighted average. The join must return exactly one row per
   operator per hour and the same total demand it was given.
4. **Analyse.** Two slopes per operator, from a fixed 18 °C, comparing each day only with
   the same weekday in the same month so that routine and season are not mistaken for
   weather.
5. **Serve.** A small read-only API and one page.

## How it checks itself

- **Rules before results.** Each rule in [METHOD.md](docs/METHOD.md) was written and
  committed before the data it governs was looked at. The two exceptions are labelled as
  such, and [RESULTS.md](docs/RESULTS.md) shows the figures before and after each.
- **Totals reconciled three ways.** EIA's national figure, the sum of its regions and the
  sum of the operators are compared hour by hour. For 2025 the regions match to within 69 MWh
  in 4.28 billion; the operators run 0.045% high, which is reported, not adjusted.
- **A planted answer.** Made-up data with known responses must give those responses back.
- **A placebo.** Shuffling the weather among like days must make the response disappear.
  One of the 102 fitted figures failed this and is labelled.
- **Hand-worked tests.** The tests use small cases with expected values worked out by hand.

## Run it

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). The timeline and tests need no keys.

```
uv sync
uv run pytest
```

To rebuild 2025 from the sources you need a free EIA API key in `EIA_API_KEY`
([register here](https://www.eia.gov/opendata/register.php)). The key is read from the
environment and never written to disk, logs or error messages.

```
uv run python -m grid_weather.eia --start 2025-01-01 --days 365
uv run python -m grid_weather.mapping --fetch
uv run python -m grid_weather.join --start 2025-01-01 --days 365
uv run python -m grid_weather.analyse --start 2025-01-01 --days 365
uv run python -m grid_weather.serve
```

The downloads come to about 350 MB and the whole run takes around 20 minutes. Raw and
processed data stay out of git; `site/` holds the published copy of the API's answers, made
with `uv run python -m grid_weather.serve --export site`.

## Sources

- Demand: U.S. Energy Information Administration, Hourly Electric Grid Monitor (form EIA-930).
- Weather: NOAA National Centers for Environmental Information, Global Historical
  Climatology Network hourly (GHCNh).
- Cities: U.S. Census Bureau, 2020 gazetteer and city population estimates.

All three are works of the U.S. government. The code is MIT licensed; see [NOTICE.md](NOTICE.md).
