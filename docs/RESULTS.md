# Results: 2025

How each balancing authority's demand responded to cold and heat in calendar year 2025.
The rules are in [METHOD.md](METHOD.md). Demand was fetched from EIA on 2026-12-21 and
weather from NOAA GHCNh the same day. These are associations in one year of history, not
forecasts.

## Summary

| | Heating | Cooling |
|---|---|---|
| Areas measured (of 53) | 49 | 52 |
| Median rise in demand per degree C, as % of median demand | 2.26 | 4.42 |
| Lowest and highest area | 0.65 to 7.95 | 1.82 to 7.43 |
| Not measured: too little weather of that kind | 2 (FPL, HST) | 0 |
| Not distinguishable from shuffled weather | 1 (WALC) | 0 |
| Sign changes when one month is left out | 1 (WALC) | 0 |

- In 46 of the 49 areas with both measured, a degree of heat adds more demand than a degree of cold.
- Hold-out: for days 15 to 21 of each month, the fit predicted demand better than the calendar alone in 52 of 52 areas. The median cut in mean absolute error was 48%; the smallest was 8%.
- WAUW is not measured: none of its towns has an eligible weather station within 60 km.

Hours left out by the written rules, across all areas (of 464,280): 33 demand not reported,
202 zero or negative, 81 outside 0.2 to 5 times the area's median, 10,660 with no
temperature (8,760 of them WAUW), 3,037 with under 80% of the population weight reporting.

## The one change made after seeing results

The first run left New York (NYIS) unmeasured, because New York City's matched station had
no temperature for 1,666 hours. The station rule was tightened afterwards (METHOD.md, third
amendment): a matched station missing temperature for more than 5% of hours is replaced by
the next nearest. Three stations were replaced. What moved:

| Area | Before | After |
|---|---|---|
| NYIS | not measured (271 usable days) | heating 210.8 MW per C, cooling 761.8 MW per C (355 days) |
| AZPS | heating 109.7, cooling 134.0 (299 days) | heating 119.7, cooling 125.4 (363 days) |
| Every other area | | unchanged |
| Areas measured | 51 | 52 |
| Median cooling response, % per C | 4.36 | 4.42 |
| Median heating response, % per C | 2.26 | 2.26 |

The third replaced station serves a city in an area that did not report in 2025.

## A second change made after seeing results

A review on 2026-12-22 found seven station readings that had passed NOAA's quality flags
with impossible temperatures (399, 278, 200, 163, 91, 82 and 58 C). Readings outside the
world records, -90 to 57 C, are now rejected (METHOD.md, fourth amendment). What moved:

| Area | Before | After |
|---|---|---|
| SRP | heating 72.1, cooling 132.9 | heating 80.8, cooling 141.4 |
| SC | heating 98.8, cooling 137.3 | heating 99.0, cooling 138.2 |
| TEPC | heating 33.3, cooling 54.5 | heating 33.4, cooling 54.6 |
| PSCO | heating 48.1, cooling 168.5 | heating 48.1, cooling 168.3 |
| Every other area | | unchanged |
| Every figure in the summary above | | unchanged |

The same review found the check on gap filling promised in the method had never been run.
Run now, leaving out every hour whose temperature leans on a filled reading: the 101
measured responses move by a median of 0.4% and at most 3.9%. The one response already
marked as not distinguishable (WALC heating, 0.4 MW per C) moves to 0.5.

## What an hour is

EIA stamps each hour by its end, in UTC, and the stamps are used as published. "2025" here
is the 8,760 hours ending from 2025-01-01 00:00 to 2025-12-31 23:00 UTC.
## Every area

Range = lowest and highest slope when the fit is repeated leaving out one month at a time.
It is a stability check, not a confidence interval.
| Area | Usable days | Median demand (MW) | Heating (MW per C) | Heating (% per C) | Heating range | Cooling (MW per C) | Cooling (% per C) | Cooling range | Hold-out error, fit / calendar (MW) |
|---|---|---|---|---|---|---|---|---|---|
| AECI | 337 | 2324 | 85.2 | 3.67 | 77.6 to 86.7 | 168.9 | 7.27 | 162.9 to 175.0 | 146.6 / 416.2 |
| AVA | 364 | 1453 | 27.7 | 1.91 | 26.2 to 28.2 | 50.9 | 3.50 | 47.8 to 52.0 | 30.4 / 77.1 |
| AZPS | 363 | 4128 | 119.7 | 2.90 | 105.4 to 134.8 | 125.4 | 3.04 | 117.6 to 129.6 | 178.4 / 270.0 |
| BANC | 362 | 1882 | 27.9 | 1.48 | 25.9 to 29.8 | 105.1 | 5.59 | 99.3 to 108.9 | 67.2 / 112.3 |
| BPAT | 362 | 6836 | 154.6 | 2.26 | 133.6 to 166.1 | 187.0 | 2.73 | 177.2 to 195.7 | 162.8 / 319.7 |
| CHPD | 362 | 210 | 9.3 | 4.42 | 8.4 to 9.8 | 6.1 | 2.90 | 5.8 to 6.5 | 7.8 / 17.5 |
| CISO | 353 | 24888 | 207.0 | 0.83 | 169.6 to 249.5 | 1081.1 | 4.34 | 1024.6 to 1167.8 | 796.7 / 1032.7 |
| CPLE | 364 | 6750 | 269.3 | 3.99 | 251.7 to 283.6 | 374.2 | 5.54 | 360.2 to 386.4 | 330.1 / 823.8 |
| CPLW | 357 | 517 | 21.3 | 4.12 | 20.3 to 22.0 | 27.0 | 5.23 | 26.2 to 27.6 | 25.1 / 60.8 |
| DOPD | 362 | 269 | 7.0 | 2.60 | 5.9 to 7.5 | 6.4 | 2.38 | 6.0 to 6.9 | 6.9 / 14.9 |
| DUK | 364 | 11919 | 348.4 | 2.92 | 330.1 to 369.0 | 587.8 | 4.93 | 578.1 to 597.4 | 420.9 / 1157.2 |
| EPE | 355 | 936 | 13.7 | 1.46 | 11.9 to 14.9 | 42.5 | 4.54 | 41.0 to 43.6 | 39.3 / 76.0 |
| ERCO | 353 | 53400 | 1233.9 | 2.31 | 1111.9 to 1290.6 | 1929.1 | 3.61 | 1891.9 to 1967.3 | 1344.1 / 4091.7 |
| FMPP | 362 | 2068 | 79.9 | 3.86 | 52.0 to 85.1 | 120.1 | 5.81 | 112.3 to 122.4 | 59.0 / 140.0 |
| FPC | 327 | 6122 | 382.1 | 6.24 | 323.3 to 397.8 | 388.4 | 6.34 | 374.3 to 400.8 | 222.1 / 492.5 |
| FPL | 363 | 15902 | not measured | |  | 833.9 | 5.24 | 794.7 to 868.7 | 674.3 / 1022.6 |
| GCPD | 363 | 752 | 5.9 | 0.79 | 4.3 to 6.5 | 13.7 | 1.82 | 12.3 to 14.8 | 16.1 / 22.5 |
| GVL | 355 | 227 | 8.8 | 3.86 | 7.0 to 9.1 | 15.2 | 6.71 | 14.4 to 15.7 | 10.7 / 17.4 |
| HST | 355 | 72 | not measured | |  | 4.1 | 5.72 | 4.0 to 4.3 | 2.9 / 5.6 |
| IID | 356 | 358 | 11.2 | 3.12 | 9.8 to 13.7 | 18.4 | 5.14 | 17.5 to 19.0 | 20.6 / 39.9 |
| IPCO | 346 | 2051 | 27.2 | 1.33 | 24.0 to 29.9 | 94.9 | 4.63 | 89.6 to 100.3 | 75.3 / 120.8 |
| ISNE | 364 | 12920 | 185.6 | 1.44 | 172.6 to 199.2 | 697.8 | 5.40 | 660.5 to 709.6 | 643.3 / 1083.1 |
| JEA | 362 | 1474 | 75.6 | 5.13 | 59.9 to 79.9 | 81.5 | 5.53 | 76.3 to 83.5 | 56.6 / 124.1 |
| LDWP | 360 | 2742 | 51.9 | 1.89 | 24.6 to 60.3 | 158.6 | 5.78 | 142.1 to 171.4 | 155.3 / 202.0 |
| LGEE | 359 | 4223 | 95.5 | 2.26 | 91.3 to 98.5 | 221.8 | 5.25 | 211.3 to 227.2 | 190.0 / 442.3 |
| MISO | 363 | 73422 | 806.6 | 1.10 | 713.7 to 868.6 | 2951.0 | 4.02 | 2865.1 to 3073.1 | 2692.0 / 4655.2 |
| NEVP | 356 | 4197 | 43.8 | 1.04 | 40.5 to 47.4 | 160.4 | 3.82 | 154.2 to 164.3 | 93.5 / 225.7 |
| NWMT | 349 | 1320 | 13.1 | 0.99 | 11.5 to 13.4 | 38.1 | 2.89 | 36.3 to 42.4 | 32.2 / 64.7 |
| NYIS | 355 | 16830 | 210.8 | 1.25 | 191.1 to 218.7 | 761.8 | 4.53 | 723.1 to 779.7 | 666.9 / 1143.4 |
| PACE | 360 | 5946 | 38.4 | 0.65 | 34.6 to 41.9 | 154.7 | 2.60 | 144.8 to 160.9 | 138.7 / 219.7 |
| PACW | 350 | 2320 | 48.9 | 2.11 | 41.9 to 52.2 | 85.5 | 3.68 | 82.3 to 87.9 | 87.7 / 137.4 |
| PGE | 364 | 2635 | 43.3 | 1.64 | 37.4 to 48.5 | 107.8 | 4.09 | 102.3 to 112.1 | 75.4 / 137.6 |
| PJM | 353 | 93264 | 1457.4 | 1.56 | 1335.7 to 1516.7 | 3900.7 | 4.18 | 3711.9 to 3971.1 | 3595.6 / 5846.9 |
| PNM | 361 | 1619 | 19.4 | 1.20 | 18.1 to 20.7 | 49.3 | 3.04 | 47.4 to 50.8 | 42.2 / 67.5 |
| PSCO | 344 | 5009 | 48.1 | 0.96 | 45.7 to 51.5 | 168.3 | 3.36 | 145.4 to 175.2 | 192.1 / 251.9 |
| PSEI | 364 | 2753 | 85.9 | 3.12 | 77.6 to 87.5 | 110.6 | 4.02 | 105.3 to 118.3 | 76.6 / 167.2 |
| SC | 346 | 2983 | 99.0 | 3.32 | 94.9 to 101.8 | 138.2 | 4.63 | 131.3 to 146.4 | 125.3 / 290.1 |
| SCEG | 357 | 2696 | 93.3 | 3.46 | 89.1 to 96.8 | 144.8 | 5.37 | 139.1 to 150.2 | 111.1 / 266.8 |
| SCL | 364 | 1059 | 27.6 | 2.60 | 23.7 to 29.3 | 35.1 | 3.31 | 33.5 to 36.9 | 27.6 / 57.2 |
| SEC | 361 | 213 | 16.9 | 7.95 | 15.7 to 17.8 | 15.8 | 7.43 | 14.8 to 16.4 | 18.4 / 26.9 |
| SOCO | 363 | 25982 | 737.8 | 2.84 | 658.0 to 781.1 | 1274.9 | 4.91 | 1214.6 to 1308.7 | 907.4 / 2292.5 |
| SPA | 350 | 21 | 0.4 | 1.67 | 0.3 to 0.4 | 0.9 | 4.22 | 0.8 to 1.0 | 2.7 / 2.9 |
| SRP | 359 | 3670 | 80.8 | 2.20 | 76.6 to 86.3 | 141.4 | 3.85 | 136.5 to 146.0 | 140.2 / 292.9 |
| SWPP | 360 | 33138 | 433.0 | 1.31 | 385.5 to 450.6 | 1161.6 | 3.51 | 1135.3 to 1191.5 | 1418.9 / 2646.6 |
| TAL | 363 | 309 | 11.4 | 3.68 | 8.4 to 12.3 | 18.5 | 5.98 | 16.8 to 18.9 | 15.3 / 29.2 |
| TEC | 364 | 2394 | 107.6 | 4.49 | 82.5 to 113.2 | 134.5 | 5.62 | 128.4 to 138.5 | 82.3 / 170.5 |
| TEPC | 356 | 1527 | 33.4 | 2.19 | 31.6 to 36.2 | 54.6 | 3.58 | 52.1 to 55.8 | 48.4 / 110.1 |
| TIDC | 357 | 303 | 3.0 | 1.00 | 2.5 to 3.4 | 13.2 | 4.36 | 12.7 to 13.5 | 10.8 / 16.3 |
| TPWR | 360 | 503 | 18.4 | 3.66 | 17.2 to 18.8 | 22.6 | 4.49 | 21.7 to 25.3 | 16.7 / 35.3 |
| TVA | 364 | 18520 | 504.9 | 2.73 | 486.2 to 523.9 | 841.7 | 4.54 | 816.2 to 864.9 | 719.4 / 1986.9 |
| WACM | 359 | 3871 | 28.0 | 0.72 | 26.8 to 29.0 | 101.0 | 2.61 | 96.0 to 107.4 | 102.4 / 180.2 |
| WALC | 353 | 1006 | 0.4 (not distinguishable) | 0.04 | -2.2 to 2.4 | 26.2 | 2.61 | 24.5 to 29.7 | 52.5 / 67.2 |
| WAUW | 0 | | not measured | | | not measured | | | |

