# Phase 2 acceptance report

Audit and implementation date: 2026-10-30 (Asia/Saigon).

## Database safety

Configured PostgreSQL was inspected read-only before changes: 3,625 existing
`COTReport` rows, 4 sources, 2 collection jobs and 10 versioned observations.
A PostgreSQL custom-format backup was created before migration. Existing counts
remained unchanged after migration.

Applied migrations:

- `cot.0005_datasource_metadata_datasource_reporting_timezone_and_more`
- `ingestion.0004_dataimportbatch_dataqualitylog_forexprice_and_more`

The SQL is additive: new nullable/defaulted fields, new tables, indexes and
constraints. There are no destructive operations or historical rewrites.

## Delivered

The ingestion app now contains canonical instrument metadata, verified source
mapping fields, futures contract/price, forex price, OI record, quality log,
publication calendar and import batch models. Records carry observation,
source, publication and collection timestamps where applicable, revision,
lineage and validation status. Existing `CollectionJob` is exposed through the
backward-compatible `DataCollectionJob` proxy.

`BaseMarketDataConnector` defines the connector contract. CFTC remains the
publicly enabled connector. Barchart and OANDA read credentials only from the
environment and report `not_configured` when absent. ZIP previews reject path
traversal, unsupported members and oversized files. `/data-health/` is
database-backed; manual CFTC collection is staff-only and rejects a concurrent
running job.

## Verification

- `manage.py check`: passed.
- `manage.py makemigrations --check --dry-run`: passed.
- `manage.py test --keepdb --noinput`: 33/33 passed.
- Production smoke checks: `/`, `/analytics/`, `/data-health/` all HTTP 200.
- Existing report count after migration: 3,625.
- No live Barchart/OANDA API call was made; credentials and commercial license
  were not available.
- No live CFTC network collection was claimed; normalization, idempotence,
  revision handling and failure handling are covered by mocked and fixture
  tests. API access status must be checked before scheduling production jobs.
