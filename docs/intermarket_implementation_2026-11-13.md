# Intermarket implementation and evidence — 2026-11-13

This inventory describes the configured database and code checked on this date. Database counts are not market signals. No source was contacted and no market observations were created during this work.

| Component | Evidence and state | Remaining limitation |
| --- | --- | --- |
| CFTC COT | 3,682 reports, 10 versioned observations, 5 configured sources and 6 sync runs in PostgreSQL | Coverage and quality vary by source; mutable COT reports cannot reconstruct all historical revisions or availability. |
| Futures and Treasury | 0 instruments, 0 futures prices and 0 Treasury yields in PostgreSQL | Correlation and price-based analysis cannot produce a market result. Authorized data, verified mappings, publication timestamps and quality checks are needed. |
| Intermarket | API computes Pearson correlation of futures percentage returns against absolute yield changes, when the available validated series is unambiguous and has at least 20 aligned changes | Current validation state has no verification timestamp; historical validation status cannot be reconstructed. Contract roll, intraday, cross-asset breadth, rolling and lead-lag analysis are not implemented. |
| Data health | Counts are shown by storage table, with collection and legacy sync attempts, source endpoint and license metadata | Sync freshness does not establish observation freshness or completeness. The generic validation helper is not integrated into all import paths. |
| AI reports | Generation and display of unverified historical text are disabled; a dry run previews stored metrics only | Neither source verification for every COT report nor claim-level verification of model output is established. AI generation must remain disabled until both are supported. |
| ICT, opportunities, risk and backtesting | No verified end-to-end implementation or performance evidence established | No BUY/SELL, expectancy, walk-forward performance or execution claims can be made. No order placement or unlicensed CME connection was added. |

The database lacked `ingestion.0005_treasuryyieldobservation` despite an earlier audit describing its application. It was applied successfully on 2026-11-13; it creates the yield table and indexes without adding observations. Django's migration plan then showed all migrations applied. HTTP GET smoke checks against the configured database returned 200 for `/`, `/analytics/`, `/intermarket/`, `/api/intermarket/` and `/data-health/`.

The full Django suite was run using the project `.venv` with `USE_SQLITE=True`: 62 tests passed. SQLite test execution does not establish PostgreSQL-specific behavior or validate real source data. An earlier test command was inadvertently run with PostgreSQL and `--noinput`; Django reported destroying the pre-existing `test_global_futures_oi` test database. The final outcome and former contents of that test database could not be confirmed. The command targeted the test database, not the configured production database; subsequent checks of the configured database succeeded.

No new data source, endpoint, license or source synchronization is claimed here. Obtaining licensed or publicly authorized, adequately timestamped observations and independently validating data, models and trading hypotheses remain necessary before the broader requested research system can be regarded as complete.
