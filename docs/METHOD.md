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

### Controls

Each cleaning run writes `clean_report.json`. For both sources the counts must add up:

- weather: readings in = rejected for quality + used + not used; observed + filled + missing = hours expected.
- demand: rows in = rows outside the period + duplicates collapsed + rows kept; kept + missing = respondents x hours.

The cleaning stops with an error if they do not.

The report also compares three routes to the same national demand figure, hour by hour:
EIA's lower-48 total, the sum of its 13 regional totals, and the sum of the balancing
authorities. It reports the totals and the largest hourly gap. It sets no pass mark: the
gaps were first seen on real data, so any threshold chosen now would be fitted to them.
