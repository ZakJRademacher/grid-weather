# Method

How raw data becomes the hourly tables the analysis uses. Each rule here was written before
it was run on real data.

All times are UTC. An hour is named by its start, for example `2026-12-01T00`.

## Cleaning rules (written 2026-12-20)

### Weather: one temperature per station per hour

NOAA stations report at irregular minutes, and one hour can hold several readings or none.

1. **Only rows with a temperature count.** Other kinds of observation are ignored and counted.
2. **Quality.** A reading is accepted when its quality code is blank or one of
   `0 1 4 5 9 A U P I M R` (NOAA's codes for "passed" or "corrected by a validator").
   Anything else is rejected and counted: the lower-case codes mean a check failed, and
   `2 3 6 7` mean suspect or erroneous. A code not on NOAA's list is rejected too.
3. **Which hour.** A reading belongs to the nearest whole hour. A reading at 00:53 stands for
   01:00, which is what the airport report is meant to represent. Exactly half past goes to
   the later hour.
4. **Which reading.** If an hour has several accepted readings, the routine airport report
   (type FM15) wins. Otherwise, or between two of the same kind, the one nearest the hour
   wins; if still tied, the one that comes first in the file.
5. **Gaps.** An hour with no accepted reading is a gap. A run of **1 to 3** gap hours with a
   real reading on both sides is filled along a straight line between those two readings and
   marked `filled`. Longer runs, and runs with no reading on one side, stay empty and are
   marked `missing`.
6. **Nothing is hidden.** Every station-hour in the period appears exactly once with a status
   of `observed`, `filled` or `missing`. Observed hours keep the file and row they came from.

Why 3 hours: temperature changes slowly enough that a straight line over a few hours is a
fair estimate, while a longer gap can hide a front or a sunrise. The limit is a judgement,
not a measured optimum, and the analysis is to be re-run with no filling to see whether any
finding depends on it.

### Demand: one value per respondent per hour

Demand is the thing being explained, so it is **never filled or estimated**.

1. A value must be a number of megawatt-hours, zero or more. Anything else is `invalid`.
   A row that arrived with no value is `empty`.
2. The same respondent and hour arriving twice with the same value is kept once. Arriving
   with different values is a `conflict`, and no value is used.
3. A respondent-hour that never arrived is added as `missing`.
4. Respondents are labelled `balancing_authority` or `eia_total`. EIA publishes 14 totals of
   its own (the lower 48 states and 13 regions) alongside the balancing authorities. The two
   kinds must never be added together.

Not handled yet: implausible spikes. EIA's hourly data is known to contain them. A rule for
them needs evidence from more than one week and will be written before it is applied.

## Join rules (written 2026-12-20)

Demand is published per balancing authority; weather is measured at stations. These rules
give each balancing authority one temperature per hour.

### Which cities stand for a balancing authority

`reference/ba_cities.csv` lists up to five of the most populous incorporated places whose
demand is counted in each balancing authority. This table is a judgement, and the weakest
part of the method. It was drafted twice independently and compared. Each row says how it
got in:

- `agreed`: both drafts placed the city in that balancing authority.
- `reviewed`: one draft had it, and it was accepted after checking which utility serves it.
- `anchor`: the area's load is rural or tiny and no city really holds it. The towns only mark
  where the territory is. Results for these areas (AECI, SEC, SPA) deserve the least trust.

Five cities cannot describe an area the size of PJM or MISO. Large areas are represented by
their biggest population centres, not by their whole footprint.

### Which station stands for a city

1. A city's position is the Census Bureau's internal point for the place (2020 gazetteer).
2. A station is eligible if it is in the United States list, has an airport (ICAO) code,
   and recorded at least 600 observations in **every** month of 2025 in NOAA's inventory.
   That is about 80% of the hours in a month, measured on a year outside the one analysed.
3. The city gets the nearest eligible station, by great-circle distance, if it is within
   60 km. Otherwise the city has no station, carries no weight, and is reported.

### One temperature per balancing authority per hour

1. Each matched city's weight is its share of the 2020 Census population of the matched
   cities in its balancing authority. Cities sharing a station add their weights.
2. The temperature is the weighted average over the stations that have a temperature that
   hour (observed or filled), with the weights of those stations rescaled to sum to one.
3. `weight_present` records how much of the weight had a temperature. Below one half, the
   hour gets no temperature and is marked `missing`. From one half up to all of it, `partial`.
   All of it, `complete`. `weight_filled` records how much came from filled hours.
4. Every balancing authority and hour appears exactly once, with its demand and its status
   untouched from cleaning. EIA's own totals are not joined to weather.

**Amendment, 2026-12-20.** Made after seeing the first station map, before looking at any
joined temperature or demand figure. The Census internal point for San Francisco lies in the
Pacific, because the city limits include the Farallon Islands; the rule matched the city to a
coastal airfield 52 km away. `reference/place_position_overrides.csv` now replaces a Census
position where it is misleading, with the reason stated. It has one row.

Known weak matches the rules allow and I have left alone: El Centro and Calexico have no
eligible station within 60 km, so the Imperial Irrigation District is represented only by its
Coachella Valley cities; Bullhead City is matched to Kingman, 58 km away and much higher.

**Amendment, 2026-12-20 (second).** Made when the first full year of demand (2025) arrived,
before the year was joined to weather. The set of balancing authorities changes over time: in
2025 EIA reported WACM and WAUW, and by late 2026 their load is reported as SWPW and BHBA
instead. The city table was written from the late-2026 list, so it gained rows for the two
earlier areas, drafted twice independently like the rest. A city may now appear under a
retired area and under the area that took over its load, and never twice otherwise.
Fort Collins, Longmont and Loveland are listed under SWPW but not WACM: the two drafts
disagreed on where their utility sat in 2025 and I found no source to settle it, so they are
left out. WAUW is rural eastern Montana; none of its three anchor towns has an eligible
station within 60 km, so it has demand but no temperature, and the join says so.

Why population weights: electricity demand follows people. Why one half: with less than half
of an area's population represented, the average describes the wrong place.

### Controls

Each cleaning run writes `clean_report.json`. For both sources the counts must add up:

- weather: readings in = rejected for quality + used + not used; observed + filled + missing = hours expected.
- demand: rows in = rows outside the period + duplicates collapsed + rows kept; kept + missing = respondents x hours.

The cleaning stops with an error if they do not.

The report also compares three routes to the same national demand figure, hour by hour:
EIA's lower-48 total, the sum of its 13 regional totals, and the sum of the balancing
authorities. It reports the totals and the largest hourly gap. It sets no pass mark: the
gaps were first seen on real data, so any threshold chosen now would be fitted to them.
