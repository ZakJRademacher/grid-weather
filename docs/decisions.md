# Decisions

Short reasons for the choices that shape this project.

## 2026-12-19

- **NOAA station observations, not a gap-free weather API.** NOAA is the primary source. Its stations have gaps, start and stop, and use awkward formats. Handling that in the open is the point of the project, so the gap handling and station matching are documented features rather than hidden clean-up.
- **The whole country, not one grid.** Demand is published per balancing authority and weather per station, so each grid region has to be mapped to representative stations. That mapping is the hardest integration problem here and the most worth showing.
- **Raw responses are stored byte for byte, with a SHA-256 per page.** Cleaning rules will change; the source must not. Any figure can be traced back to the page and row it came from, and a changed or damaged file is caught before it is used.
- **A fetch either lands completely or not at all.** Pages are written to a temporary folder that is renamed only when the row count matches the total the API reported. A half-finished fetch can never be mistaken for a full one.
- **Gaps, duplicates and empty values are counted, never fixed at ingest.** Ingest reports what arrived. Deciding what to do about a gap is a cleaning decision, made later and written down.
- **Python, standard library only for the fetcher.** The data is a few million rows, well inside what Python's compiled data libraries handle. The fetcher needs nothing beyond the standard library, so it has no dependencies to break.
- **One timeline screen, not a map.** The interface stays restrained so the effort goes into the pipeline underneath.
