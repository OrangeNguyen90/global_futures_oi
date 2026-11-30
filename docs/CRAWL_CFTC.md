# CFTC file snapshots and 20/40-day comparison

Run from the project root in PowerShell:

```powershell
& .\.venv\Scripts\python.exe manage.py crawl_cftc
# Recompute using saved snapshots without a network request:
& .\.venv\Scripts\python.exe manage.py crawl_cftc --offline
# Download and insert reports for the dashboard (PostgreSQL):
& .\.venv\Scripts\python.exe manage.py crawl_cftc --sync-dashboard
# Import existing saved snapshots without downloading:
& .\.venv\Scripts\python.exe manage.py crawl_cftc --offline --sync-dashboard
```

Source: https://www.cftc.gov/dea/futures/deacmesf.htm (CFTC public data /
U.S. Government work). This is Legacy Futures Only, not TFF or Combined.
No CME API connection is performed. Database writes require `--sync-dashboard`.
This option inserts reports/positions under the separate `cftc-cme-static`
Legacy source, preserving TFF data. Identical rows are skipped. Conflicting
historical revisions abort the entire database transaction for review.
The dashboard reads PostgreSQL, not raw files: file-only crawling will not
update its report dates. Add `--sync-dashboard` to scheduled runs if desired.

Files are stored in `data/cfc/raw` by default; use `--output-dir` to change it.
Normalized data SHA256-identical downloads are not saved twice, even when
dynamic HTML outside the parsed report changes. A changed data payload, including
a correction to an existing observation date, creates a new immutable raw
snapshot and metadata file. Metadata records source, license, observation and
publication dates (null if unavailable), collection time, checksum and status.
`crawl_status.json` records the most recent successful check; a failed command
returns nonzero and leaves existing data intact. A lock prevents overlapping
crawls in the same directory. Inspect any abandoned lock after a process crash.

Comparison outputs: `cftc_comparison_20_40.csv` and `.json`. Each market is
matched by exact code within this source, against the latest saved revision.
The target date is the latest report date minus 20 or 40 calendar days, not
today minus that interval. Select the nearest report on or before the target;
if more than seven days earlier, mark `stale`. If absent, mark `missing`.
Unavailable comparisons remain null, with no interpolation. OI and trader
long/short values have absolute and percentage changes; zero baselines have
no percentage. Actual baseline date and lag are included.

The static URL contains a current snapshot, not historical reports. Repeated
crawls build local history over time. Previously downloaded TFF files must not
be used as Legacy baselines. Missing 20/40-day history requires corresponding
verified Legacy Futures Only snapshots; this script does not invent history.

Windows Task Scheduler can run the same command periodically with the project
directory as "Start in". A normal check still downloads the page to compare its
checksum; only changed payloads are persisted. This is a latest-revision
comparison, not a point-in-time backtest dataset.
