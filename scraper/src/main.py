import os
import asyncio
import logging
import signal
import sys
import time
from datetime import datetime

from config.constants import PROJECT_ROOT

# Load environment variables from project root .env file
try:
    from dotenv import load_dotenv
    dotenv_path = PROJECT_ROOT / ".env"
    if os.getenv("HARVEST_COPY_ONLY") != "1":
        load_dotenv(dotenv_path)
except ImportError:
    pass

# Allow Windows event loop compatibility immediately on import
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from typing import List

from analytics.analytics import AnalyticsEngine
from analytics.reports import write_report
from config.settings import PipelineSettings, scraper_interval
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
from models.statistics import DeduplicationReport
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

        saved = {}
        inserted, updated, unchanged = [], [], []
        buffer: List[RawCommodity] = []
        batch_size = 200

        async def persist(records: List[CommodityRecord]):
            for start in range(0, len(records), batch_size):
                batch = records[start:start + batch_size]
                result = await repository.bulk_upsert(batch, retries=settings.retry_attempts)
                saved.update((r.key, r) for r in batch)
                inserted.extend(result.inserted)
                updated.extend(result.updated)
                unchanged.extend(result.unchanged)
                # Do not notify for metadata repairs, repeated observations or failed writes.
                changed_prices = result.inserted + result.price_changes
                if changed_prices:
                    await notifier.publish(changed_prices)

        async def stream(raw_batch: List[RawCommodity]):
            buffer.extend(raw_batch)
            if len(buffer) < batch_size:
                return
            valid, _ = validator.validate(buffer)
            buffer.clear()
            fresh = {}
            for record in transformer.transform(valid):
                if record.key not in saved:
                    fresh.setdefault(record.key, record)
            await persist(list(fresh.values()))

        raw_records = await VayalCollector(settings.source_url, settings.concurrent_tabs).collect(
            force=force, on_batch=stream,
        )
        valid_raw, validation_report = validator.validate(raw_records)
        reports = settings.output_root / "reports"
        write_report(reports / "validation_report.json", validation_report)
        write_report(reports / "failed_records.json", [issue.record for issue in validation_report.issues])

        # The collector also returns the complete input. Flush the tail and recover any
        # callback that failed, without writing or even querying successful batches again.
        unique = {}
        for record in transformer.transform(valid_raw):
            unique.setdefault(record.key, record)
        await persist([r for key, r in unique.items() if key not in saved])
        transformed = list(saved.values())
        if not transformed:
            raise RuntimeError("No valid prices collected. Check source tables and validation report.")

        duplicate_report = DeduplicationReport(
            total=len(transformed), new=len(inserted), duplicate=len(unchanged),
            duplicates=[r.to_dict() for r in unchanged],
        )
        write_report(reports / "duplicates.json", duplicate_report)
        deltas = {
            "new": len(inserted), "updated": len(updated), "duplicate": len(unchanged),
            "input_duplicates": validation_report.duplicate + len(valid_raw) - len(unique),
            "invalid": validation_report.invalid,
        }
        warnings = []
        minimum = max(1, int(os.getenv("SCRAPER_MIN_RECORDS", "1")))
        if len(transformed) < minimum:
            warnings.append(f"Only {len(transformed)} records collected; configured minimum is {minimum}.")
        analytics = AnalyticsEngine().generate(transformed, deltas)
        if not analytics["totals"]["today_records"]:
            warnings.append("No prices dated today in India. Check source freshness.")
        for warning in warnings:
            pipeline_logger.warning(warning)

        # One reconciliation per run repairs a previous Sheets outage even when
        # nothing changed in MongoDB. The sheet adapter writes only changed rows.
        sheets_result = await asyncio.to_thread(sheets_sync.sync, transformed)
        sheets_ok = sheets_result.get("status") == "SUCCESS"
        analytics["execution"] = {
            "duration_seconds": round(time.perf_counter() - start_time, 2),
            "warnings": warnings, "sheets_status": sheets_result.get("status"),
            **resources.delta(),
        }
        write_report(reports / "analytics.json", analytics)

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

        summary = {
            "raw": len(raw_records), "valid": len(valid_raw), **deltas,
            "loaded": len(inserted) + len(updated),
            "sheets": sheets_result, "warnings": warnings,
            "duration_seconds": round(time.perf_counter() - start_time, 2),
            "status": "SUCCESS" if sheets_ok and not warnings else "PARTIAL_SUCCESS",
        }
        duration = summary["duration_seconds"]
        pipeline_logger.info("[SYNC] Pipeline finished | Duration: %ss | Status: %s | Summary: %s", duration, summary["status"], summary)
        return summary


    except Exception:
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


SCRAPER_PID_FILE = PROJECT_ROOT / ".scraper.pid"


_lock_handle = None


def acquire_pid_lock() -> bool:
    """Use an OS lock released on crash. Never unlink a different worker's file."""
    global _lock_handle
    if _lock_handle is not None:
        return False
    handle = open(SCRAPER_PID_FILE, "a+")
    try:
        handle.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.truncate(0)
        handle.write(str(os.getpid()))
        handle.flush()
        _lock_handle = handle
        return True
    except OSError:
        handle.close()
        return False


def release_pid_lock() -> None:
    global _lock_handle
    if _lock_handle is not None:
        _lock_handle.close()
        _lock_handle = None


def _setup_signal_handlers():
    def _exit_handler(sig, frame):
        release_pid_lock()
        sys.exit(0)

    try:
        signal.signal(signal.SIGINT, _exit_handler)
        signal.signal(signal.SIGTERM, _exit_handler)
    except Exception:
        pass


async def run_continuous_loop(force: bool = False, interval_minutes: int = 15) -> None:
    """Run one collection immediately, then use the configured delay or a queued request."""
    if not acquire_pid_lock():
        logger.warning("[SAFETY] Another scraper process is already active. Exiting duplicate worker.")
        sys.stdout.write("[SAFETY] Another scraper process is already active. Exiting duplicate worker.\n")
        sys.stdout.flush()
        return

    from motor.motor_asyncio import AsyncIOMotorClient
    client = None
    try:
        _setup_signal_handlers()
        settings = PipelineSettings.from_env()
        client = AsyncIOMotorClient(settings.mongodb_url, serverSelectionTimeoutMS=3000)
        requests = client[settings.database_name]["scraper_requests"]
        cycle = 0
        while True:
            cycle += 1
            now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            sys.stdout.write(f"\n{'='*70}\n")
            sys.stdout.write(f"🌾 HARVESTHUB CONTINUOUS SCRAPER — CYCLE #{cycle} STARTING ({now_str})\n")
            sys.stdout.write(f"{'='*70}\n\n")
            sys.stdout.flush()

            # A pending request before startup is covered by the first scheduled cycle.
            # Acknowledge only the version we saw so a newer click survives that cycle.
            pending = None
            try:
                pending = await requests.find_one({"_id": "manual"})
            except Exception as exc:
                logger.warning("Unable to check sync queue before scheduled collection: %s", exc)
            try:
                summary = await run_pipeline(force=(force and cycle == 1))
                if pending:
                    await requests.delete_one({"_id": "manual", "requested_at": pending.get("requested_at")})
                sys.stdout.write(f"\n[CYCLE #{cycle} COMPLETE] ✓ Finished at {datetime.now().strftime('%H:%M:%S')}.\n")
                sys.stdout.write(f"  Summary: {summary}\n\n")
                sys.stdout.flush()
            except Exception as exc:
                logger.error("Cycle #%d encountered error: %s", cycle, exc)
                sys.stdout.write(f"\n[CYCLE #{cycle} NOTICE] Completed with notice: {exc}\n\n")
                sys.stdout.flush()

            deadline = time.monotonic() + max(60, interval_minutes * 60)
            query = {"_id": "manual"}
            if pending:
                # Do not busy-loop on the same failed job. Retry it on the next schedule.
                query["requested_at"] = {"$ne": pending.get("requested_at")}
            while time.monotonic() < deadline:
                try:
                    if await requests.find_one(query):
                        logger.info("Starting requested sync")
                        break
                except Exception as exc:
                    logger.warning("Unable to check sync queue: %s", exc)
                await asyncio.sleep(max(0, min(5, deadline - time.monotonic())))
    finally:
        if client is not None:
            client.close()
        release_pid_lock()


async def main_scheduler(force: bool = False, interval_minutes: int = 15) -> None:
    """Backward-compatible entry point that delegates to continuous loop."""
    await run_continuous_loop(force=force, interval_minutes=interval_minutes)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    default_interval = scraper_interval()

    parser = argparse.ArgumentParser(description="HarvestHub Scraper")
    parser.add_argument("--force", action="store_true", help="Force collection; unchanged prices are still skipped")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run the pipeline exactly once and exit (used by GitHub Actions)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=default_interval,
        help="Interval in minutes between continuous scraping cycles (default: 15)",
    )
    args = parser.parse_args()

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    try:
        if args.once:
            if not acquire_pid_lock():
                raise RuntimeError("Another scraper is active")
            # GitHub Actions / one-shot mode: run once and exit with code 0 or 1
            asyncio.run(run_pipeline(force=args.force))
        else:
            # Continuous autonomous scraping loop
            asyncio.run(run_continuous_loop(force=args.force, interval_minutes=args.interval))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scraper service stopped cleanly.")
    finally:
        release_pid_lock()
