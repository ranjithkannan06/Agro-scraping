import os
import asyncio
import logging
import sys
import time

# Load environment variables from project root .env file
try:
    from dotenv import load_dotenv
    dotenv_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))
    load_dotenv(dotenv_path)
except ImportError:
    pass

# Allow Windows event loop compatibility immediately on import
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from typing import List

from analytics.analytics import AnalyticsEngine
from analytics.reports import write_report
from config.settings import PipelineSettings
from dashboard.dashboard_generator import DashboardDatasetGenerator
from database.mongodb import MongoPriceRepository
from exporters.csv_exporter import CsvExporter
from exporters.excel_exporter import ExcelExporter
from exporters.json_exporter import JsonExporter
from logger.logger import configure_logging
from models.commodity import CommodityRecord, RawCommodity
from notifications.backend import BackendNotifier
from parser.collector import VayalCollector
from sheets.google_sheets import GoogleSheetsSynchronizer
from transformer.normalizer import CommodityTransformer
from utils.resource_metrics import ResourceSampler
from validator.deduplicator import DeduplicationEngine
from validator.validator import CommodityValidator

# ---------------------------------------------------------------------------
# Logging — write to both stdout and a file inside the configured log directory
# NOTE: basicConfig is intentionally NOT used here so we don't stomp on the
#       root logger.  configure_logging() sets up the named 'harvesthub.scraper'
#       logger with structured JSON output. The scheduler-level logger is
#       separate and emits human-readable lines to stdout only.
# ---------------------------------------------------------------------------
_stream_handler = logging.StreamHandler(sys.stdout)
_stream_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
logging.getLogger("scheduler").setLevel(logging.INFO)
logging.getLogger("scheduler").addHandler(_stream_handler)
logger = logging.getLogger("scheduler")


# ---------------------------------------------------------------------------
# Core ETL pipeline
# ---------------------------------------------------------------------------
async def run_pipeline(force: bool = False) -> dict:
    """Execute the full ETL pipeline once and return a summary dict."""
    settings = PipelineSettings.from_env()
    pipeline_logger = configure_logging(settings.log_root)
    resources = ResourceSampler()
    start_time = time.perf_counter()
    error_count = 0
    repository = MongoPriceRepository(settings.mongodb_url, settings.database_name, pipeline_logger)

    try:
        pipeline_logger.info("Pipeline started", extra={"extra_data": resources.delta()})
        await repository.ensure_indexes()

        sheets_sync = GoogleSheetsSynchronizer(
            settings.google_sheet_id,
            settings.google_credentials_file,
            pipeline_logger,
        )
        validator = CommodityValidator(settings.valid_values)
        transformer = CommodityTransformer()
        notifier = BackendNotifier(settings.backend_internal_url, pipeline_logger)

        sheets_buffer: List[CommodityRecord] = []
        last_sheets_sync_time = time.time()
        incremental_upserted = 0

        async def _stream_batch_persistence(raw_batch: List[RawCommodity]):
            nonlocal sheets_buffer, last_sheets_sync_time, incremental_upserted
            if not raw_batch:
                return
            valid_b, _ = validator.validate(raw_batch)
            if not valid_b:
                return
            transformed_b = transformer.transform(valid_b)
            if not transformed_b:
                return

            try:
                upserted = await repository.bulk_upsert(transformed_b, retries=settings.retry_attempts)
                incremental_upserted += upserted
                sys.stdout.write(f"  [STORAGE] 💾 Persisted {len(transformed_b)} records to MongoDB (Live update for localhost:8000)\n")
                sys.stdout.flush()
                await notifier.publish(transformed_b)
            except Exception as e:
                pipeline_logger.warning("Streaming MongoDB upsert error: %s", e)

            sheets_buffer.extend(transformed_b)
            # Sync to Google Sheets when batch is >= 100 records or > 90 seconds elapsed
            if len(sheets_buffer) >= 100 or (time.time() - last_sheets_sync_time > 90):
                to_sync = sheets_buffer[:]
                sheets_buffer.clear()
                last_sheets_sync_time = time.time()
                try:
                    sys.stdout.write(f"  [STORAGE] 📊 Syncing {len(to_sync)} records to Google Sheets...\n")
                    sys.stdout.flush()
                    res = sheets_sync.sync(to_sync)
                    sys.stdout.write(f"  [STORAGE] ✓ Google Sheets updated: {res}\n")
                    sys.stdout.flush()
                except Exception as e:
                    pipeline_logger.warning("Streaming Google Sheets sync error: %s", e)

        raw_records = await VayalCollector(settings.source_url, settings.concurrent_tabs).collect(
            force=force,
            on_batch=_stream_batch_persistence,
        )
        pipeline_logger.info(
            "Collector completed",
            extra={"extra_data": {"records": len(raw_records), **resources.delta()}},
        )

        valid_raw, validation_report = validator.validate(raw_records)
        write_report(settings.output_root / "reports" / "validation_report.json", validation_report)
        pipeline_logger.info(
            "Validation completed",
            extra={"extra_data": {"valid": len(valid_raw), "invalid": validation_report.invalid, **resources.delta()}},
        )

        transformed = transformer.transform(valid_raw)
        write_report(settings.output_root / "reports" / "failed_records.json", [
            issue.record for issue in validation_report.issues
        ])

        deduplicator = DeduplicationEngine(repository)
        new_records, duplicate_report = await deduplicator.filter_new(transformed)
        write_report(settings.output_root / "reports" / "duplicates.json", duplicate_report)
        pipeline_logger.info(
            "Deduplication completed",
            extra={"extra_data": {"new": len(new_records), "duplicate": duplicate_report.duplicate, **resources.delta()}},
        )

        deltas = {
            "new": len(new_records),
            "duplicate": duplicate_report.duplicate,
            "updated": 0,
            "invalid": validation_report.invalid,
        }
        analytics = AnalyticsEngine().generate(transformed, deltas)
        analytics["execution"] = {
            "duration_seconds": round(time.perf_counter() - start_time, 2),
            "error_count": error_count,
            **resources.delta(),
        }
        write_report(settings.output_root / "reports" / "analytics.json", analytics)

        CsvExporter().export(transformed, settings.output_root / "csv" / "scraped_data.csv")
        ExcelExporter().export(transformed, settings.output_root / "excel" / "scraped_data.xlsx")
        JsonExporter().export(transformed, settings.output_root / "json" / "scraped_data.json")
        pipeline_logger.info("Exports completed", extra={"extra_data": resources.delta()})

        DashboardDatasetGenerator().generate(
            transformed,
            analytics,
            settings.output_root / "dashboard",
        )
        pipeline_logger.info("Dashboard datasets completed", extra={"extra_data": resources.delta()})

        # Final sync check — ensure full transformed set is completely reconciled
        sys.stdout.write(f"\n[STORAGE] 💾 Ensuring all {len(transformed)} records reconciled in MongoDB...\n")
        sys.stdout.flush()
        loaded_count = await repository.bulk_upsert(transformed, retries=settings.retry_attempts)
        sys.stdout.write(f"[STORAGE] ✓ MongoDB reconciled: {loaded_count} records upserted.\n")
        sys.stdout.flush()

        sys.stdout.write(f"[STORAGE] 📊 Reconciling Google Sheets with full dataset...\n")
        sys.stdout.flush()
        sheets_result = sheets_sync.sync(transformed)
        sys.stdout.write(f"[STORAGE] ✓ Google Sheets reconciled: {sheets_result}\n\n")
        sys.stdout.flush()

        await notifier.publish(new_records)

        duration = round(time.perf_counter() - start_time, 2)
        sheets_ok = isinstance(sheets_result, dict) and sheets_result.get("status") == "SUCCESS"
        summary = {
            "raw": len(raw_records),
            "valid": len(valid_raw),
            "new": len(new_records),
            "loaded": loaded_count,
            "sheets": sheets_result,
            "duration_seconds": duration,
            "status": "SUCCESS" if sheets_ok else "PARTIAL_SUCCESS",
        }
        pipeline_logger.info("[SYNC] Pipeline finished | Duration: %ss | Status: %s | Summary: %s", duration, summary["status"], summary)
        return summary


    except Exception:
        error_count += 1
        pipeline_logger.exception("Pipeline failed")
        raise
    finally:
        await repository.close()


# ---------------------------------------------------------------------------
# Scheduler wrapper — used when running as a long-lived Docker service
# ---------------------------------------------------------------------------
async def scheduled_job(force: bool = False) -> None:
    logger.info("=" * 65)
    logger.info("Starting scheduled scraping job ...")
    logger.info("=" * 65)
    try:
        summary = await run_pipeline(force=force)
        logger.info("Scheduled job completed successfully. Summary: %s", summary)
    except Exception as exc:
        logger.error("Scheduled job failed: %s", exc)


SCRAPER_PID_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".scraper.pid"))

def acquire_pid_lock() -> bool:
    try:
        if os.path.exists(SCRAPER_PID_FILE):
            with open(SCRAPER_PID_FILE, "r") as f:
                content = f.read().strip()
                if content.isdigit():
                    pid = int(content)
                    if pid != os.getpid():
                        if sys.platform == "win32":
                            import subprocess
                            out = subprocess.check_output(f'tasklist /FI "PID eq {pid}"', shell=True).decode()
                            if str(pid) in out:
                                return False
                        else:
                            try:
                                os.kill(pid, 0)
                                return False
                            except OSError:
                                pass
        with open(SCRAPER_PID_FILE, "w") as f:
            f.write(str(os.getpid()))
        return True
    except Exception:
        return True

def release_pid_lock() -> None:
    try:
        if os.path.exists(SCRAPER_PID_FILE):
            os.remove(SCRAPER_PID_FILE)
    except Exception:
        pass

async def main_scheduler(force: bool = False) -> None:
    if not acquire_pid_lock():
        logger.warning("[SAFETY] Another scraper process is already active. Exiting duplicate worker.")
        return

    try:
        logger.info("HarvestHub Scraper — starting scheduler service (2×/day mode)")
        lock = asyncio.Lock()


        async def _safe_job(force: bool = False) -> None:
            if lock.locked():
                logger.warning("Previous scraping run is still in progress. Skipping this trigger.")
                return
            async with lock:
                await scheduled_job(force=force)

        scheduler = AsyncIOScheduler()
        # Scheduled window runs (IST 10:00-12:00) + continuous 4-hour automated syncs
        scheduler.add_job(_safe_job, "cron", hour="4-6", minute="0,30", id="ist_window_run")
        scheduler.add_job(_safe_job, "interval", hours=4, id="recurring_4h_sync")

        scheduler.start()
        logger.info("Scheduler active: Auto-scraping every 4 hours + IST morning window. Outputting to MongoDB and Google Sheets.")

        # Run immediately on startup to seed the database (pass through force flag)
        await _safe_job(force=force)

        # Keep the event loop alive.  Use a long-sleeping task rather than a
        # bare `while True` so KeyboardInterrupt / SystemExit can propagate cleanly.
        try:
            while True:
                await asyncio.sleep(3600)
        except (asyncio.CancelledError, KeyboardInterrupt):
            scheduler.shutdown(wait=False)
            logger.info("Scheduler shut down cleanly.")
    finally:
        release_pid_lock()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="HarvestHub Scraper")
    parser.add_argument("--force", action="store_true", help="Force scrape all records, bypassing dedup")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run the pipeline exactly once and exit (used by GitHub Actions)",
    )
    args = parser.parse_args()

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    try:
        if args.once:
            # GitHub Actions / one-shot mode: run once and exit with code 0 or 1
            asyncio.run(run_pipeline(force=args.force))
        else:
            # Docker / long-lived scheduler mode
            asyncio.run(main_scheduler(force=args.force))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scraper service stopped cleanly.")
    finally:
        release_pid_lock()
