import os
import asyncio
import logging
import sys
import time
from datetime import datetime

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


import signal

SCRAPER_PID_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".scraper.pid"))


def acquire_pid_lock() -> bool:
    """Safely acquire process lock, verifying whether the existing PID is truly active."""
    try:
        if os.path.exists(SCRAPER_PID_FILE):
            with open(SCRAPER_PID_FILE, "r") as f:
                content = f.read().strip()
                if content.isdigit():
                    pid = int(content)
                    if pid != os.getpid():
                        if sys.platform != "win32":
                            try:
                                os.kill(pid, 0)
                                cmdline_path = f"/proc/{pid}/cmdline"
                                if os.path.exists(cmdline_path):
                                    with open(cmdline_path, "r", errors="ignore") as pf:
                                        cmd = pf.read()
                                        if "scraper/src/main.py" in cmd:
                                            return False
                            except OSError:
                                pass
                        else:
                            try:
                                import subprocess
                                out = subprocess.check_output(f'tasklist /FI "PID eq {pid}"', shell=True).decode()
                                if str(pid) in out:
                                    return False
                            except Exception:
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
    """Continuous autonomous scraping loop with live heartbeat status in terminal."""
    if not acquire_pid_lock():
        logger.warning("[SAFETY] Another scraper process is already active. Exiting duplicate worker.")
        sys.stdout.write("[SAFETY] Another scraper process is already active. Exiting duplicate worker.\n")
        sys.stdout.flush()
        return

    _setup_signal_handlers()
    settings = PipelineSettings.from_env()

    try:
        cycle = 0
        while True:
            cycle += 1
            now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            sys.stdout.write(f"\n{'='*70}\n")
            sys.stdout.write(f"🌾 HARVESTHUB CONTINUOUS SCRAPER — CYCLE #{cycle} STARTING ({now_str})\n")
            sys.stdout.write(f"{'='*70}\n\n")
            sys.stdout.flush()

            try:
                summary = await run_pipeline(force=(force and cycle == 1))
                sys.stdout.write(f"\n[CYCLE #{cycle} COMPLETE] ✓ Finished at {datetime.now().strftime('%H:%M:%S')}.\n")
                sys.stdout.write(f"  Summary: {summary}\n\n")
                sys.stdout.flush()
            except Exception as exc:
                logger.error("Cycle #%d encountered error: %s", cycle, exc)
                sys.stdout.write(f"\n[CYCLE #{cycle} NOTICE] Completed with notice: {exc}\n\n")
                sys.stdout.flush()

            # Standby countdown with live heartbeat every 30 seconds
            total_wait = max(60, int(interval_minutes * 60))
            standby_start = time.time()

            while True:
                elapsed = time.time() - standby_start
                remaining = total_wait - elapsed
                if remaining <= 0:
                    break

                # Query database count for heartbeat
                db_count_str = "..."
                try:
                    from pymongo import MongoClient
                    _c = MongoClient(settings.mongodb_url, serverSelectionTimeoutMS=800)
                    _cnt = _c[settings.database_name]["market_prices"].count_documents({})
                    db_count_str = f"{_cnt:,} records"
                    _c.close()
                except Exception:
                    pass

                rem_mins = int(remaining // 60)
                rem_secs = int(remaining % 60)
                sys.stdout.write(
                    f"  [SCRAPER STANDBY] ⏳ Next cycle in {rem_mins}m {rem_secs:02d}s | MongoDB: {db_count_str} | Live API: http://localhost:8000\n"
                )
                sys.stdout.flush()
                sleep_chunk = min(30, max(1, remaining))
                await asyncio.sleep(sleep_chunk)

    finally:
        release_pid_lock()


async def main_scheduler(force: bool = False, interval_minutes: int = 15) -> None:
    """Backward-compatible entry point that delegates to continuous loop."""
    await run_continuous_loop(force=force, interval_minutes=interval_minutes)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    default_interval = int(os.getenv("SCRAPE_INTERVAL_MINUTES", "15"))

    parser = argparse.ArgumentParser(description="HarvestHub Scraper")
    parser.add_argument("--force", action="store_true", help="Force scrape all records, bypassing dedup")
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
            # GitHub Actions / one-shot mode: run once and exit with code 0 or 1
            asyncio.run(run_pipeline(force=args.force))
        else:
            # Continuous autonomous scraping loop
            asyncio.run(run_continuous_loop(force=args.force, interval_minutes=args.interval))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scraper service stopped cleanly.")
    finally:
        release_pid_lock()
