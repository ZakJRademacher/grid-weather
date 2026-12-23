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
   That is about 80% of the hours in a month. When this was written the period analysed was
   a week of December 2026, so 2025 lay outside it. For the 2025 results the inventory year
   and the analysis year are the same: stations are chosen on how fully they reported
   weather that year, never on demand.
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

**Amendment, 2026-12-21 (third). Made AFTER seeing analysis results**, so it is the one
rule here that was not written blind. The first analysis left New York (NYIS) unmeasured:
New York City, 91% of that area's weight, was matched to a downtown heliport station whose
temperature was missing for 1,666 hours of 2025. The station passed the "reports all through
the year" rule because that rule counts observations of any kind, and a station can keep
reporting wind and pressure while its thermometer is out. The rule now also requires
temperature itself:

- after cleaning, a matched station with no temperature for more than 5% of the hours in the
  period is rejected, and its cities go to the next nearest eligible station within 60 km;
- this repeats until no matched station fails, and the rejected stations are listed in the
  report with their missing hours.

The test uses weather only; demand plays no part in which station is chosen. 5% is a round
number picked after seeing the list of gappy stations, three of which exceed it (New York's
heliport, one near Phoenix, one near Longmont). Both sets of results, before and after this
change, are kept in `docs/RESULTS.md` so the effect of the change can be seen.

Why population weights: electricity demand follows people. Why one half: with less than half
of an area's population represented, the average describes the wrong place.

### Controls

Each cleaning run writes `clean_report.json`. For both sources the counts must add up:

- weather: readings in = rejected for quality + rejected as out of range + used + not used; observed + filled + missing = hours expected.
- demand: rows in = rows outside the period + duplicates collapsed + rows kept; kept + missing = respondents x hours.

The cleaning stops with an error if they do not.

The report also compares three routes to the same national demand figure, hour by hour:
EIA's lower-48 total, the sum of its 13 regional totals, and the sum of the balancing
authorities. It reports the totals and the largest hourly gap. It sets no pass mark: the
gaps were first seen on real data, so any threshold chosen now would be fitted to them.

## Analysis rules (written 2026-12-21, before any demand was set against temperature)

What had been seen when these were written: row counts, totals, the number of zero or
negative demand hours, and that one small area has spikes over five times its median. No
plot, slope or correlation of demand against temperature had been looked at.

### The measure

Demand rises when it is cold and when it is hot, so one straight line through it would hide
both effects. Each balancing authority gets two numbers:

- **heating response**: how much average demand (MW) rises for each degree C the day runs
  colder than 18 C;
- **cooling response**: the same for each degree C warmer than 18 C.

18 C is the usual base for heating and cooling degree days (65 F). It is fixed for every
area, not fitted, so it cannot be tuned to the data.

1. **Days, not hours.** A day runs from 08:00 UTC to 07:59 UTC, which is between midnight
   and 4 a.m. local time everywhere in the lower 48, so no time-zone table is needed and a
   day is never split at its peak. Buildings also respond to cold and heat over hours, which
   an hour-by-hour fit would miss.
2. For each usable hour, cold = max(0, 18 - T) and heat = max(0, T - 18). A day's demand,
   cold and heat are the means over its usable hours. Degrees are taken hourly first, so a
   day with a cold night and a hot afternoon counts as both.
3. **Like with like.** Each day is compared only with the same weekday in the same calendar
   month: demand, cold and heat each have their month-and-weekday mean subtracted. Weekly
   routine and slow seasonal change (daylight, holidays, irrigation) then cannot pass as a
   temperature effect. What is left is weather: this Tuesday against other Tuesdays this month.
4. The two responses are the least-squares slopes of demand on cold and heat together, from
   those differences. With S_ab the sum of products of the differences and
   D = S_hh x S_cc - S_hc^2: heating = (S_cc x S_hy - S_hc x S_cy) / D and
   cooling = (S_hh x S_cy - S_hc x S_hy) / D. Negative slopes are reported as found.
5. Each response is also given as a percentage of the area's median demand per degree, so a
   large grid and a small one can be compared.

### What is left out, and when nothing is reported

An hour is usable only if all of these hold. Excluded hours are counted by reason; the
hourly tables are not changed.

- demand status is observed and demand is above zero;
- demand is between 0.2 and 5 times the area's median positive demand for the year;
- the temperature is not missing and at least 80% of the area's population weight reported.

A day needs at least 20 usable hours. An area is **not measured** with fewer than 292 usable
days (80% of a year). One response is not measured if fewer than 20 days average at least
1 degree of that kind, or the year's total is under 100 degree-days.

### How sure

Hourly and daily errors run in streaks, so textbook error bars would be far too narrow and
none are given. Instead the fit is repeated twelve times, each leaving out one calendar
month, and the lowest and highest slope are reported with whether the sign ever flips.

### Checks on the method

- **Planted answer.** Made-up demand built from known responses plus weekday and month
  effects must give those responses back.
- **Placebo.** Temperature days are shuffled among the same weekday in the same month, 200
  times with a fixed seed. If the real slope sits inside the range the shuffles give, the
  method is finding pattern in noise and the slope is marked as not distinguishable.
- **Hold-out.** Days 15 to 21 of every month are set aside. The fit on the rest predicts
  them, and its mean absolute error is compared with predicting from the calendar alone.
- **Sensitivity.** Base temperature 16 C and 20 C; weekday-only comparison (no month); and
  no spike rule. These are reported beside the main figures, never swapped in for them.

### What this cannot show

- Up to five cities stand for an area, by dry-bulb temperature only: no humidity, wind or sun.
- One year. A mild winter or summer gives a weak or unmeasured response.
- Rooftop solar lowers measured demand on hot sunny days, which understates cooling.
- A straight line each side of 18 C understates extreme cold and heat.
- These are associations in one year of history, not forecasts.

## Changes after an outside review (2026-12-22)

A full review of the code and this document, made after the results below existed, found
the following. Each is stated with what it changed.

**Amendment (fourth). Made AFTER seeing results.** Seven readings in 2025 carried a quality
code that passed but a temperature no place on Earth has recorded: 399, 278, 200, 163, 91,
82 and 58 C. The largest pulled one area's hourly average to 294 C. A reading is now also
rejected, and counted as `rejected_range`, if it is below -90 C or above 57 C. The bounds
are the world records (-89.2 and 56.7 C) rounded outward; they were not chosen by looking
at which readings they would catch. A wrong reading inside that range, such as 45 C on a
winter night, still passes. RESULTS.md shows the figures before and after.

**What an hour is.** EIA stamps each hour by its end: form EIA-930 asks for "hourly
integrated values in megawatts by hour ending time", in UTC. I had treated the stamp as an
hour without saying which end. The stamps are kept exactly as published, and every table
and chart uses them, so:

- the hour stamped 08:00 is the energy used from 07:00 to 08:00 UTC, set against the
  temperature reported nearest 08:00;
- an analysis day (stamps 08:00 to 07:00) is the energy used from 07:00 UTC to 07:00 UTC,
  which is between 11 p.m. and 3 a.m. local time across the lower 48, not "midnight to
  4 a.m." as written above;
- "2025" is the 8,760 hours ending from 2025-01-01 00:00 to 2025-12-31 23:00 UTC, so it
  starts and ends one hour before the calendar year does.

No figure changes. Shifting the stamps to hour starts would move every day boundary by one
hour and was not done.

**Not written blind, and smaller.**

- The check promised under "Why 3 hours" had not been run. It now is: the fit is repeated
  leaving out every hour whose temperature leans on a filled reading (`no_filling`).
- The same demand written two ways ("10" and "10.0") was treated as a conflict. Values are
  now compared as numbers. No such pair occurs in the 2025 data.
- A leave-one-month-out refit that cannot be made, because the month left out held all the
  cold or all the heat, used to be skipped without a word. The count is now reported.
- The hold-out is not fully sealed: the 0.2 to 5 times range for usable demand uses the
  area's median over the whole year, held-out days included. A median of some 8,700 hours
  barely moves with 84 days removed, but the held-out days are not untouched.
- A failed request now reports only its status code, and a response that repeated the API
  key would be refused before being stored. EIA's responses do not repeat it.
