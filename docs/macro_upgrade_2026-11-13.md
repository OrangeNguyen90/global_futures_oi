# Macro and intermarket upgrade — evidence and operations

## Inventory and integration matrix

This project is extended in place. The table distinguishes code availability from proven operation with real observations.

| Area | Existing / reusable | New or proposed | Missing / blocked |
| --- | --- | --- | --- |
| CFTC, OI | Existing collectors, stored reports, versioned observations, dashboards and sync logs | Existing storage and source health retained | COT reports can be overwritten; historical publication and validation availability are incomplete. |
| Treasury yields | `TreasuryYieldObservation`, `CollectionJob` and source metadata | Treasury XML parser, explicit opt-in collector, timestamp for structural validation, yield-curve API and display | Exact publication times and historical vintages not supplied by this feed; reuse rights not independently established. No new observations imported during this work. |
| Intermarket | Existing return vs. yield-change correlation | Trailing Pearson and Spearman windows; method, dates, sample size and limitations in response | No point-in-time validation history for futures, confidence intervals, lead/lag, correlation-shift tests, matrix or causal inference. |
| Macro regime | Existing COT and source metadata | Treasury spreads are descriptive inputs | No growth/inflation/liquidity/credit observation coverage or calibrated regime model. |
| ICT, opportunities and risk | No verified end-to-end implementation established | None claimed | MTF, SMT, opportunity scanner, calibrated probabilities, paper trading, walk-forward and independent out-of-sample performance remain unimplemented or unverified. |
| AI | Preview of stored COT metrics | No generated report | Free-form AI output and historical reports remain disabled until input and output evidence can be verified. |

The previous [implementation inventory](intermarket_implementation_2026-11-13.md) recorded 3,682 COT reports and zero futures prices or Treasury yields on the configured PostgreSQL database. This work did not import observations or change those data. The audit [from 2026-10-30](intermarket_audit_2026-10-30.md) describes the earlier state and is not a current data guarantee.

## Source review

| Source / dataset | Coverage and frequency | Access and cost | Release, revision and rights | Status |
| --- | --- | --- | --- | --- |
| [U.S. Treasury daily par yield curve XML](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed) | U.S. par yields; daily, Treasury documents availability from 1990; individual maturities can be absent | Public HTTPS XML; no key requested by the tested browser request; no charge encountered | Treasury describes the [par-yield methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics). Per-observation publication timestamp and full vintage history were not established. XML `updated` is not treated as publication time. Reuse license was not independently established; verify rights and retain attribution before saving. | Documentation and a 2025 XML response inspected; one live entry parsed in memory. The collector was tested with synthetic fixtures, not run against the live service or synchronized to PostgreSQL. |
| [FRED observations API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) | Many series and frequencies; coverage and release lag depend on series | [API key required](https://fred.stlouisfed.org/docs/api/api_key.html); no account configured | Real-time periods are supported; source-specific revisions and permissions must be checked. [FRED terms](https://fred.stlouisfed.org/legal/terms/) describe no-cost personal use with conditions and attribution; third-party series may carry other rights. | Documentation reviewed; no API request, collector or data import. |
| CFTC | Stored sources and COT reports | See existing [CFTC source inventory](CFTC_SOURCES.md) | Do not equate report date with publication or collection time | Existing synchronization outcomes are reported on `/data-health/`; no new run. |
| BLS, BEA, ECB, Eurostat, EIA, World Bank, IMF, equity/commodity/USD prices | Series-specific | Not checked in this execution | Frequency, rights, release lag and revisions not established | NOT TESTED / NOT CONFIGURED. |
| CME / other restricted exchange feeds | Source-specific | Entitlement required where applicable | No claim of access or rights | NOT CONFIGURED; no exchange connection or order functionality. |

## Implemented calculation and safeguards

The collector reads the official XML's `NEW_DATE`, `BC_3MONTH`, `BC_2YEAR`, `BC_5YEAR`, `BC_10YEAR`, and `BC_30YEAR` fields. Missing maturities stay missing. It records a checksum, source, job, year, collection time, explicit rights reference and observed revisions. Publication time remains `NULL`; structural validation does not independently verify economic correctness. Repeated identical observations do not create revisions. The feed does not reveal revisions that occurred before the first collection.

The yield-curve API requires a recorded structural-validation time, collection by the requested cutoff, and one source with explicit Treasury par-yield percent-unit metadata. A known publication time must be no later than the cutoff. When publication is unknown, collection is a conservative bound on when this installation first had the data; it is **not** an asserted publication time. The current validation state is mutable, so a complete audit of historical status changes still requires append-only validation events.

`/api/yield-curve/` computes 10y–2y, 10y–3m and 30y–10y. Spreads are in percentage points. `INVERTED` means below zero; `FLAT` means zero to 0.10 percentage points inclusive, and `NORMAL` means above 0.10. The 0.10 threshold is a configurable-in-code display convention, not a predictive rule. Slope movement uses two aligned dates and labels bull/bear only when both yields move in compatible directions; opposite directions are `MIXED`. It makes no recession, return, duration or causation claim.

`/api/intermarket/rolling/?left=...&right=...&window=21&method=pearson` supports windows 20–2520 and `pearson` or `spearman`. Returns and absolute changes are computed after date alignment; missing sessions are not filled and intervals may span more than one session. It rejects ambiguous contracts/sources, insufficient samples and undefined constant-series correlations. It reports coverage and does not produce an uncalibrated confidence interval or a regime-shift alert. Historical validation time for existing futures records is unknown, so this is not a point-in-time backtest.

## Windows PowerShell operations

Commands below are examples. The tests use in-memory SQLite so Django cannot destroy a pre-existing PostgreSQL test database. A database migration changes schema and should follow the project's backup process.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe manage.py showmigrations ingestion
& .\.venv\Scripts\python.exe manage.py migrate
$env:USE_SQLITE = 'True'
& .\.venv\Scripts\python.exe manage.py test --noinput
Remove-Item Env:USE_SQLITE

# Read-only source preview; makes an HTTPS request but does not save data.
& .\.venv\Scripts\python.exe manage.py collect_treasury_yields --year 2025

# Save only after verifying rights applicable to the intended use.
# Replace the placeholder with the actual rights/terms reference.
& .\.venv\Scripts\python.exe manage.py collect_treasury_yields --year 2025 --save --license-reference '<verified rights reference>'

# Existing CFTC collector; writes collected observations and job records.
& .\.venv\Scripts\python.exe manage.py collect_cftc --help
& .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Migration `ingestion.0006` adds one nullable `validated_at` column and was applied to the configured PostgreSQL database. Existing rows are not backdated. The code and parser were exercised against SQLite fixtures; the live collector has not been run, and an HTTP 200 for a dashboard is not proof of a successful data pipeline. Claude and Gemini were not connected or used.

## Execution record

- Created `ingestion/treasury.py`, `ingestion/management/commands/collect_treasury_yields.py`, migration `ingestion.0006`, `ingestion/test_treasury.py`, `cot/yield_curve.py` and `cot/test_yield_curve.py`.
- Updated `ingestion/models.py`, `cot/intermarket.py`, `cot/test_intermarket.py`, `cot/views.py`, `config/urls.py`, `templates/cot/intermarket.html` and `README.md`.
- Inspected `showmigrations ingestion` and `sqlmigrate ingestion 0006`, then ran `migrate ingestion 0006 --noinput`; PostgreSQL reported `OK`. The SQL adds a nullable timestamp column only.
- With `USE_SQLITE=True`, `manage.py makemigrations --check --dry-run` reported no changes and `manage.py test --noinput` passed **74/74**. The logged CFTC exception was raised intentionally by a mocked failure-path test. There were no failed tests in that run.
- A read-only Django client check against configured PostgreSQL found zero Treasury yield rows, `INSUFFICIENT_DATA` from both new APIs and HTTP 200 from `/intermarket/`.
- The browser received 249 entries in the source's 2025 feed. One actual entry was passed to the parser in memory; it produced five expected tenor observations without inferring a release timestamp. No value was written to the database. This does not establish full-feed completeness, live collector behavior, release timing or rights for a given intended use.
