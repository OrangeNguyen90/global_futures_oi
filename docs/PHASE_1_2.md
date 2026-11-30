# Global Intermarket AI Intelligence: audit and ingestion foundation

Audit date: 2026-10-26 (Asia/Saigon).

## Phase 1: findings and architecture

Reuse the existing `cot` app, PostgreSQL configuration, dashboard, analytics,
file import and Ollama integration. Database audit connected to PostgreSQL and
counted 3,625 existing reports. Existing sources: `6dca-aqww`, `local-tff`.
The workspace already contains staged and unstaged work; preserve it.

Existing API ingestion overwrites reports and positions, lacks deterministic
pagination and may leave report type unknown. Local imports also overwrite
revisions. Existing AI and analytics must not be advertised as point-in-time
backtest inputs. Existing publication dates can be NULL. Weekly CFTC OI is
not daily contract OI. No price history or licensed Barchart/OANDA entitlement
was verified in this audit.

Architecture: retain `cot` as the legacy presentation layer; add `ingestion`
as a separate research storage boundary. Append observations with original
payload, normalized fields, checksum, report date, nullable publication date,
first observation timestamp and collection job. Unique constraints suppress
identical revisions; changed payloads create new versions. No migration
rewrites existing COT data. Do not silently feed the new table into legacy
analytics until downstream version-selection semantics are implemented.

`observations_as_of` excludes observations downloaded after the evaluation
time even when report/publication dates are historical. It returns all visible
revisions; consumers must explicitly select the latest visible revision per
source/type/scope/market/report date. Historical first-publication data are
not reconstructed. This foundation alone is not a validated backtest engine.

Explicit instrument mappings require evidence and verification timestamps.
Do not seed guessed symbols, multipliers, exchanges or contract specifications.
Future work should replace flexible metadata with validated contract schemas
before importing daily prices/options. Separate spot, individual contracts,
continuous series and report scope throughout analytics.

## Source research

Danh mục URL và lệnh thu thập bảng CFTC CME: [CFTC_SOURCES.md](CFTC_SOURCES.md).

- CFTC historical reports: https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalCompressed/index.htm
- CFTC publication calendar: https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm
- Existing public JSON base: https://publicreporting.cftc.gov/resource/
  Existing Futures Only datasets: Legacy `6dca-aqww`, Disaggregated `72hh-3qpy`,
  TFF `gpe5-46if`. Combined reports are not enabled in the new connector.
  License metadata: CFTC public data / U.S. Government work; retain attribution.
  Do not infer actual publication dates from a normal Friday schedule.
- Barchart official historical API: https://www.barchart.com/ondemand/api/getHistory
  Endpoint: https://ondemand.websol.barchart.com/getHistory.json
  Status: pending commercial entitlement/configuration. No API calls implemented.
  Price/redistribution/exchange fees require a supplier quote; no verified budget.
- OANDA: https://developer.oanda.com/rest-live-v20/introduction/
  Candles: https://developer.oanda.com/rest-live-v20/instrument-ep/
  Status: pending account/API license and configuration. No account access.
  Candle volume is not futures OI. Retail positioning is not institutional flow.

No CME connection, execution functionality, CAPTCHA bypass or paid API is added.

## Phase 2: delivered scope

Files: `ingestion/models.py`, `connectors.py`, `service.py`, `file_import.py`, `tests.py`,
`management/commands/collect_cftc.py`, package initializers,
`migrations/0001_initial.py`, `migrations/0002_collectionjob_input_metadata.py`,
`management/commands/import_cftc_observations.py`, `config/settings.py`,
`requirements.txt`, `cot/cme_static.py`, `cot/test_cme_static.py`, this document.

CFTC collector supports bounded historical/latest requests, inclusive `--since`
overlap for revision checking, deterministic pagination, timeouts, exponential
retry and Retry-After handling for HTTP 429/transient server failures. It rejects
missing identity/OI, invalid nonnegative position values, future dates and
publication before report date. Batch saves are atomic; job failures persist
exception class without credentials or raw server errors. Status and last update
can be read from CollectionJob. No automatic freshness SLA is claimed.

File imports accept official CFTC CSV/comma-delimited TXT/XLS/XLSX exports
using the same validation and revision storage, with file SHA256 and basename
retained on the job. Caller must verify the dataset and Futures Only scope;
Combined exports are not supported. API-style and official underscore-separated
headers are supported; arbitrary user spreadsheets are not auto-mapped.
The limit is explicit and defaults to 100 rows; increase it for a full file.

Not yet delivered: full
connector protocol, normalized spreading positions, quality-log UI, scheduling,
source calendar storage, Options/Forex schemas, REST API, new dashboard pages,
Premium/Discount/intermarket engines and validated backtesting. The existing
TXT/XLS importer remains available but retains its original revision limitations.

## Windows PowerShell

Use the existing `.env` and PostgreSQL setup; do not print or commit credentials.
`openpyxl` is added for XLSX imports.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe manage.py check
& .\.venv\Scripts\python.exe manage.py migrate --plan
& .\.venv\Scripts\python.exe manage.py migrate
& .\.venv\Scripts\python.exe manage.py test --keepdb --noinput
& .\.venv\Scripts\python.exe manage.py collect_cftc legacy --limit 10
& .\.venv\Scripts\python.exe manage.py collect_cftc financial --since 2026-10-01 --limit 5000
& .\.venv\Scripts\python.exe manage.py import_cftc_observations financial data\cfc\raw\FinFutYY.txt --limit 5000
& .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Take a verified PostgreSQL backup before production deployment. Do not schedule
legacy overwriting commands as substitutes for the versioned collector.

## Verification

PostgreSQL connection and additive migration verified. The original full test
run exposed an existing CFTC static parser defect: the change-in-OI line
overwrote total OI. Anchoring the total-OI match fixes the sample regression;
an additional signed/thousands numeric test is included. This is a CFTC page,
not a new CME connection. No collector network call to CME was performed.

A live CFTC request was first blocked by sandbox sockets. The approved retry
outside the sandbox reached the endpoint but returned HTTP 403. Do not claim
live API ingestion passed or bypass the restriction. File ingestion remains
the supported verification path until official API access is available.

Final checks: 19/19 tests passed with `.venv` using
`python manage.py test --keepdb --noinput`; `makemigrations --check --dry-run`
reported no changes. Both migrations were applied. Imported 10 rows from the
existing `data/cfc/raw/FinFutYY.txt` into the versioned store (TFF, latest sampled
report date 2026-10-13); repeating the import created zero new revisions.
Legacy COTReport count remains 3,625. Existing `/` and `/analytics/` returned
HTTP 200 against the configured database using Django's client; this is a server
smoke check, not browser end-to-end verification. Ollama and all seven planned
dashboard pages were not validated in this increment.
