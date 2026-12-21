# Decisions

Short reasons for the choices that shape this project.

## 2026-12-19

- **NOAA station observations, not a gap-free weather API.** NOAA is the primary source. Its stations have gaps, start and stop, and use awkward formats. Handling that in the open is the point of the project, so the gap handling and station matching are documented features rather than hidden clean-up.
- **The whole country, not one grid.** Demand is published per balancing authority and weather per station, so each grid region has to be mapped to representative stations. That mapping is the hardest integration problem here and the most worth showing.
- **Raw responses are stored byte for byte, with a SHA-256 per page.** Cleaning rules will change; the source must not. Any figure can be traced back to the page and row it came from, and a changed or damaged file is caught before it is used.
- **A fetch either lands completely or not at all.** Pages are written to a temporary folder that is renamed only when the row count matches the total the API reported. A half-finished fetch can never be mistaken for a full one.
- **Gaps, duplicates and empty values are counted, never fixed at ingest.** Ingest reports what arrived. Deciding what to do about a gap is a cleaning decision, made later and written down.
- **Python, standard library only for the fetcher.** The data is a few million rows, well inside what Python's compiled data libraries handle. The fetcher needs nothing beyond the standard library, so it has no dependencies to break.
- **Weather comes from GHCNh, NOAA's current hourly dataset.** NOAA's older hourly database (ISD, "global-hourly") stopped updating in August 2025; I checked by asking it for dates either side. GHCNh is its replacement and is updated daily.
- **NOAA's parquet files, not its text files.** NOAA publishes the same station-year in both forms. The text file for one station is about 41 MB and the parquet about 1.6 MB, which matters across hundreds of stations and several years. The fetcher still only downloads and fingerprints bytes; DuckDB reads them.
- **The unit of a weather fetch is a whole station-year file.** That is how NOAA publishes it. Storing the file whole keeps the raw copy identical to the source; the period wanted is selected when loading. The current year's file changes daily, so every fetch is kept in its own dated folder.
- **A station with no file is recorded, not skipped.** Stations open and close. The manifest lists every station asked for and every one NOAA had nothing for, and the summary shows such a station as a week with no readings.
- **One storage module for every source.** EIA and NOAA both land through the same code, so "complete or absent" and "refuse a changed file" are guaranteed once, not re-implemented per source.
- **A downloaded file must look like what it claims to be.** A parquet file starts and ends with the bytes `PAR1`. Checking that stops an error page being stored as if it were data.
- **Cleaning rules are written before they run** (see `METHOD.md`). A rule chosen after seeing the result can be bent to fit it. The tests use numbers worked out by hand from the rules.
- **Weather gaps of up to 3 hours are filled and marked; demand is never filled.** Temperature is an input that changes slowly, so a short straight-line fill is a fair estimate and every filled hour is flagged. Demand is the thing being explained; estimating it would mean partly explaining my own guess.
- **A reading counts towards the nearest hour, and the routine airport report wins.** Airports report at about 53 minutes past, and that report is meant to describe the coming hour. Preferring one report type keeps the series consistent instead of mixing instruments and schedules.
- **Quality codes are an allow-list.** Only codes NOAA documents as passed or validator-corrected are accepted. A code I don't recognise is rejected and counted, so a new code can't slip bad data through.
- **The national total is checked three ways.** EIA's lower-48 figure, its regional totals and the individual balancing authorities are published separately. If my loading or labelling were wrong, they would stop agreeing.
- **Balancing authorities are matched to weather through their biggest cities, weighted by population.** Demand follows where people live. A city table is small enough to read in full and every row states how it got there. The alternative, official territory maps, overlap and date quickly and need a mapping toolchain for little gain.
- **The city table was drafted twice, independently, and compared.** It is the one input that is judgement rather than data. Both drafts agreed on every large area; the rows where only one draft had a city are marked `reviewed`, and rural or tiny areas where neither draft was confident are marked `anchor` so they can be left out of any finding.
- **Populations and positions come from Census files, not from memory.** The table names places; the Census Bureau supplies the numbers. A name that doesn't match a Census place exactly is an error, not a skip.
- **A station must have been reporting all through a different year.** NOAA's station list includes stations that closed decades ago. Requiring about 80% of hours in every month of 2025 picks working stations without using the period being analysed to choose them.
- **Coverage is recorded, and under half means no temperature.** If stations are down, the average quietly becomes the weather of a different place. Recording the share of population weight present lets a reader see that, and the half-way cut stops the worst cases being used.
- **The join must not change demand.** Its report compares the demand total going in and coming out and refuses to finish if they differ, so a join that duplicated or dropped rows can't pass unnoticed.
- **One timeline screen, not a map.** The interface stays restrained so the effort goes into the pipeline underneath.
