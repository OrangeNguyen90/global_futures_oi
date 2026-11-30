# Intermarket phase audit — 2026-10-30

This audit records the database and source-code state before starting the intermarket phase. Counts below came from the configured Django database on 2026-10-30; they are not market observations.

## Existing components

- Django project with CFTC collection, COT reporting, comparison and AI-report code.
- COT source metadata includes endpoint, license name and enabled state.
- Ingestion schema already contains `Instrument`, verified source mappings, `BarchartBar`, `FuturesContract`, `FuturesPrice`, `ForexPrice`, `OpenInterestRecord`, collection jobs and quality logs.
- Barchart history import is file-based. It requires a license reference and explicit contract/continuous series kind; the connector explicitly prohibits scraping.
- All migrations currently present in the database are applied.

## Database inventory

| Dataset/table | Rows / coverage |
| --- | --- |
| COT reports | 3,682 total: 3,625 TFF rows from 2026-01-06 to 2026-10-13; 57 CFTC static Legacy rows for 2026-10-20 |
| Append-only COT observations | 10 |
| Instruments / source mappings | 0 / 0 |
| Barchart bars | 0 |
| Futures contracts / prices | 0 / 0 |
| Forex prices / separate OI records | 0 / 0 |
| Data quality logs / import batches | 0 / 0 |

## Source and synchronization state

| Source | Endpoint | License/status | Sync state |
| --- | --- | --- | --- |
| CFTC Socrata Legacy (`6dca-aqww`) | `https://publicreporting.cftc.gov/resource/6dca-aqww.json` | CFTC public data / U.S. Government work; enabled | 4 failed runs, no successful runs |
| Local TFF file | CFTC public reporting site | Official CFTC downloaded file; local research use; enabled | 3,625 stored report rows; no sync-run entry |
| CFTC TFF Socrata (`gpe5-46if`) | `https://publicreporting.cftc.gov/resource/gpe5-46if.json` | CFTC public data / U.S. Government work; enabled | No sync-run entry |
| CFTC static Legacy | `https://www.cftc.gov/dea/futures/deacmesf.htm` | CFTC public data / U.S. Government work; enabled | 1 successful run; 57 reports for 2026-10-20 |
| Barchart history | `https://ondemand.websol.barchart.com/getHistory.json` | Commercial agreement required; awaiting verified entitlement; disabled | No data/imports |

## Readiness and gaps

1. COT/OI history exists, but its coverage is partial and split across report types, sources and as-of dates. It cannot yet validate cross-asset price behavior.
2. Price ingestion schema exists, but no instruments, verified symbol mappings or price observations are stored. Correlations, rolling regimes, SMT and price-vs-position divergence must therefore return insufficient-data states until licensed/authorized data is imported.
3. The proposed source list includes FRED Treasury yields. There is no yield-observation model/source configured in the current schema. Any addition needs recorded endpoint, license, observation date, publication/availability date and sync status, plus a migration.
4. Barchart ingestion is gated on a verified commercial entitlement and mapping evidence. No automated access or fabricated price series is appropriate.
5. There is no intermarket correlation/divergence API or dashboard currently registered in `config/urls.py`.

## Safe implementation sequence

1. Resolve/record CFTC source synchronization failures and document the stored COT coverage and availability dates.
2. Obtain an authorized source and entitlement for actual price data; verify instrument mappings and contract/continuous-series construction before importing.
3. Add or confirm yield storage with a migration only after source metadata/availability semantics are defined.
4. Build analytics over validated stored observations, with explicit minimum sample counts, aligned observation calendars, return-based correlations and insufficient-data outcomes.
5. Add divergence/regime calculations and API/dashboard only after data quality and look-ahead rules can be enforced.
6. Generate AI explanations only from persisted, verified analytics evidence.

No analytics feature is marked complete by this audit.

## CFTC waiting-period execution (2026-10-31)

- Rebuilt the 20/40-calendar-day comparison from the three locally saved official CFTC snapshots in offline mode. The command reported 798 comparison rows and 0 matched comparisons. The files contain the same 57 Legacy CME Futures Only market observations for report date 2026-10-20; they do not provide the historical price data required for intermarket analytics.
- Imported/reconciled the validated local snapshots with `crawl_cftc --offline --sync-dashboard`. The command reported 0 new reports and 57 unchanged reports, so the snapshot observations were already present in the configured database; no duplicate reports were added.
- The snapshot metadata records the official CFTC endpoint and public-data license. The CFTC page's report observation date is 2026-10-20. Its publication date remains unknown: the parser did not identify one, and collection time or HTTP `Last-Modified` is not substituted for a publication date.
- The saved `crawl_status.json` reports `UNCHANGED` for the last online check at 2026-10-30T03:30:20Z. No new online request was made during this execution. The four failed Socrata/API runs recorded in the original database inventory remain unresolved; retry them only when endpoint access is available, preserving each outcome in `SyncRun`.
- Verification limitation: `python manage.py test` could not start because PostgreSQL reports that the configured test database `test_global_futures_oi` already exists. Django then requested permission to delete it and received EOF in the non-interactive run. The test database was not deleted. `manage.py check` completed successfully.

## Intermarket foundation increment (2026-11-01)

- Added `TreasuryYieldObservation` in the versioned ingestion boundary. It records source identity, observation date, value, publication/source timestamps, collection time, revision, lineage and validation status. No source series or yield values are seeded.
- Added `/api/intermarket/` and `/intermarket/`. The correlation path aligns validated futures closes with validated Treasury yields, calculates return correlation only, and requires 20 aligned observations. Empty, unvalidated or insufficient inputs return `INSUFFICIENT_DATA` with the reason and sample count.
- Added migration `ingestion.0005` and fixture tests. `manage.py check`, `makemigrations --check --dry-run` and the full test suite pass with the project `.venv` and SQLite test setting (`43/43`). PostgreSQL production data was not modified by this verification.
- Price and yield coverage remains zero in the configured database; the API therefore correctly reports insufficient data until an authorized source is imported with metadata and mapping evidence.
