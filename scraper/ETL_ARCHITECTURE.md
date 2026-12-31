# HarvestHub Scraper ETL Architecture

## Rationale

The scraper is now organized as a pipeline of explicit stages. The Playwright collector is responsible only for collecting raw source records in memory. It does not validate, normalize, write to MongoDB, update Google Sheets, notify the backend, or generate exports. Those concerns are handled by downstream stages in `src/main.py`, which makes the collector replaceable without changing storage or reporting code.

The stage boundary is intentionally typed around `RawCommodity` and `CommodityRecord`. A second source can plug in by implementing a collector that returns `list[RawCommodity]`; validation, transformation, deduplication, analytics, exports, and loaders can remain unchanged. Storage is hidden behind `PriceRepository`, so MongoDB duplicate lookups can be replaced or tested with an in-memory repository.

### Processing and monitoring

The scraper validates and normalizes streaming batches. Within a cycle, the first valid record for each identity wins. MongoDB receives batches of up to 200 prices. Only new and changed rows are written. Changes to scrape timestamps alone do not trigger writes or notifications. The final pass checks the unprocessed tail and any failed batch. Full-cycle reports separate raw duplicates, invalid records, unchanged prices, new records and updates. Historical metadata repairs count as updates and do not trigger price notifications.

The worker compares the current run with Google Sheets once per cycle on a background thread. It writes only missing or modified rows and keeps columns A through H in place. Column I is reserved for Variety. Check that this column is free before upgrading. The run can repair rows missing from Sheets when those prices are collected again. The scrape report logs a warning when it contains no prices for today's Indian market date or fewer than SCRAPER_MIN_RECORDS rows (default 1). An empty run fails without replacing dashboard datasets.

### Local and Docker operation

Use the project root `.env`. The scraper reads `GOOGLE_CREDENTIALS_FILE` relative to that root, independent of the starting directory. Docker Compose mounts the same credential at `/app/firebase-service-account.json` and provides service addresses for MongoDB and FastAPI. On the host, service names `mongodb` and `backend` in the default URLs resolve to loopback via scraper settings. Configure `INTERNAL_API_SECRET` identically on the backend and worker for notifications. A missing secret disables those hooks.

Run `python scraper/src/main.py --once` for one collection or omit `--once` to keep the worker running. Set the standby duration with `--interval`, `SCRAPE_INTERVAL_MINUTES` or the legacy `SCRAPER_INTERVAL_MINUTES`, in that order. The default is 15 minutes. Single-run and continuous workers share an OS file lock on each host. Run one continuous worker per database, including across containers. Locks do not coordinate independent hosts.

The authenticated backend route `POST /api/sync/trigger` updates the pending `manual` document in `scraper_requests`. The continuous worker polls every five seconds during standby. A startup cycle covers an existing request. A completed cycle acknowledges only the request timestamp it saw at the start. A newer request triggers another cycle and failed collections are retried after the configured delay.

### Upgrade an existing market_prices collection

Run the following commands from the project root in the scraper environment, with MONGODB_URL and DATABASE_NAME pointing to the intended database. Stop all price writers first and take a verified database backup. For the local harvesthub database on port 27017, use `python scripts/market_backup.py backup` and `python scripts/market_backup.py verify <archive>`. For another deployment, confirm your backup targets the same MongoDB instance and database as the worker. New empty databases do not need migration.

1. Run `python scraper/src/migrate_prices.py` to inspect indexes and check for collisions. A collection with an unexpected four-field unique index or colliding normalized records requires manual review. The dry run does not write data.
2. Run `python scraper/src/migrate_prices.py --apply` during the maintenance window. Missing varieties become empty strings and missing units default to Kg. The script creates the unique index on commodity_name, district, market_name, date_scraped, variety and unit before removing the known legacy index. It never deletes price records.
3. Run the dry check again. Confirm the legacy index is absent and start the updated scraper. The worker refuses to write under an incompatible four-field uniqueness rule. To roll back, stop writers and restore the pre-upgrade backup into an isolated database before switching the service back. Different varieties cannot safely be collapsed into one legacy key.

Run offline checks with `python -m unittest discover -s scraper/tests -v`.

## Interfaces

```python
class Collector:
    async def collect(self, force: bool = False) -> list[RawCommodity]: ...

class Validator:
    def validate(self, records: list[RawCommodity]) -> tuple[list[RawCommodity], ValidationReport]: ...

class PriceRepository:
    async def existing_keys(self, records: list[CommodityRecord]) -> set[tuple[str, str, str, str, str, str]]: ...
    async def close(self) -> None: ...
```

## Module Responsibilities

`src/main.py`: Orchestrates batches, reports, exports and the worker loop.

`src/config/constants.py`: Stores static source defaults, retry limits, folders, and Vayal-specific constants.

`src/config/settings.py`: Loads environment-backed runtime settings and optional allow-list config.

`src/logger/logger.py`: Configures structured daily-rotating scraper logs.

`src/models/commodity.py`: Defines raw and normalized commodity record contracts.

`src/models/statistics.py`: Defines validation and deduplication report contracts.

`src/parser/collector.py`: Adapts the Vayal scraper into a collection-only pipeline source.

`src/parser/extractor.py`: Owns Playwright page actions, DOM extraction, detail-table parsing, and failed-page capture.

`src/scrapers/vayal_scraper.py`: Coordinates Vayal Agro traversal, caps concurrent detail tabs, and returns raw legacy-shaped records in memory.

`src/validator/validator.py`: Validates required fields, duplicates, prices, dates, and optional allow-lists.

`src/validator/deduplicator.py`: Provides a key-only lookup for callers. The live worker uses field-level change detection in the MongoDB repository.

`src/transformer/cleaner.py`: Provides shared text, price, and date cleaning helpers.

`src/transformer/normalizer.py`: Converts valid raw records into canonical `CommodityRecord` objects.

`src/database/repository.py`: Defines the repository abstraction used by deduplication.

`src/database/mongodb.py`: Ensures indexes, checks existing MongoDB keys, and bulk-upserts new records.

`src/sheets/google_sheets.py`: Incrementally appends or updates Google Sheets rows without clearing the sheet.

`src/analytics/analytics.py`: Builds totals, deltas, price stats, and most-active summaries.

`src/analytics/reports.py`: Writes JSON reports with datetime-safe serialization.

`src/exporters/csv_exporter.py`: Writes `scraped_data.csv`.

`src/exporters/excel_exporter.py`: Writes `scraped_data.xlsx`.

`src/exporters/json_exporter.py`: Writes `scraped_data.json`.

`src/dashboard/dashboard_generator.py`: Writes dashboard-only JSON datasets from transformed records.

`src/notifications/backend.py`: Publishes confirmed inserts and price changes to the backend after each database write.

`src/utils/retry.py`: Provides reusable async retry behavior.

`src/utils/helpers.py`: Provides small filesystem and JSON serialization helpers.

`src/utils/resource_metrics.py`: Captures wall time, CPU process time, PID, and Python memory usage for logs and analytics.

## Data consumers

FastAPI reads MongoDB. The Vercel API reads the synchronized Google Sheet. The generated JSON files in `outputs/dashboard` are local snapshots for analysis and diagnostics.
