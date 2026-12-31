"""Regression checks using only in-memory collections and temporary output folders."""
from dataclasses import replace
from datetime import datetime
import logging
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config.settings import ValidValueConfig
from database.mongodb import BatchResult, LEGACY_INDEX, KEY_FIELDS, MongoPriceRepository
from migrate_prices import migrate
from models.commodity import RawCommodity
from notifications.backend import BackendNotifier
from sheets.google_sheets import GoogleSheetsSynchronizer
from transformer.normalizer import CommodityTransformer
from validator.validator import CommodityValidator

RAW = RawCommodity("Tomato", "Vegetables", "Tenkasi", "Pavoorchatram", "Hybrid",
                   20, 40, 30, "2026-08-06", "https://example.org", datetime(2026, 8, 6))
PRICE = CommodityTransformer().transform([RAW])[0]
LOG = logging.getLogger("tests")


class PriceTests(unittest.IsolatedAsyncioTestCase):
    def test_decimal_quotes(self):
        from parser.extractor import parse_price
        self.assertEqual(parse_price("₹66.67 / Kg"), 66.67)
        self.assertEqual(parse_price("Rs. 1,23,456.50 per quintal"), 123456.5)
        self.assertEqual(parse_price("-1.50"), -1.5)
        self.assertIsNone(parse_price("12 - 20"))
        self.assertIsNone(parse_price("12,34"))
        row = CommodityTransformer().transform([replace(RAW, modal_price=66.67)])[0]
        self.assertEqual(row.to_mongo_document()["price"], 66.67)
        self.assertEqual(GoogleSheetsSynchronizer._to_row(row)[4], "66.67")

    def test_validate(self):
        valid, report = CommodityValidator(ValidValueConfig()).validate([
            replace(RAW, modal_price=-1), RAW, RAW, replace(RAW, variety="Local"),
            replace(RAW, unit="Bag"), replace(RAW, date="2026-02-31"),
        ])
        self.assertEqual((len(valid), report.invalid, report.duplicate), (3, 2, 1))
        self.assertEqual(len({r.key for r in CommodityTransformer().transform(valid)}), 3)

    async def test_confirmed_deltas(self):
        repo = object.__new__(MongoPriceRepository)
        repo.collection = MagicMock()
        local = replace(PRICE, variety="Local")
        previous = dict(PRICE.to_mongo_document(), _id=1)
        repo._existing = AsyncMock(return_value={PRICE.key: previous})
        repo.collection.bulk_write = AsyncMock(return_value=SimpleNamespace(upserted_count=1, modified_count=1))
        updated = replace(PRICE, modal_price=35)
        result = await repo.bulk_upsert([updated, local, local])
        self.assertEqual(result.inserted, [local])
        self.assertEqual(result.updated, [updated])
        self.assertEqual(result.price_changes, [updated])
        self.assertEqual(len(repo.collection.bulk_write.await_args.args[0]), 2)
        again = replace(PRICE, scraped_time=datetime(2026, 8, 7))
        result = await repo.bulk_upsert([again])
        self.assertEqual(result.unchanged, [again])
        self.assertEqual(repo.collection.bulk_write.await_count, 1)
        repo.collection.bulk_write.return_value = SimpleNamespace(upserted_count=0, modified_count=1)
        result = await repo.bulk_upsert([replace(PRICE, source_url="https://example.org/new")])
        self.assertFalse(result.price_changes)
        repo.collection.bulk_write.return_value = SimpleNamespace(upserted_count=0, modified_count=0)
        with self.assertRaises(RuntimeError):
            await repo.bulk_upsert([updated])

    def test_migration_guard(self):
        coll = MagicMock()
        coll.index_information.return_value = {LEGACY_INDEX: {"unique": True, "key": [(k, 1) for k in KEY_FIELDS[:4]]}}
        coll.aggregate.return_value = []
        migrate(coll)
        coll.update_many.assert_not_called()
        coll.create_indexes.side_effect = RuntimeError("index creation failed")
        with self.assertRaises(RuntimeError):
            migrate(coll, apply=True)
        coll.drop_index.assert_not_called()
        coll.aggregate.return_value = [{"count": 2}]
        with self.assertRaises(RuntimeError):
            migrate(coll, apply=True)
        self.assertEqual(coll.create_indexes.call_count, 1)

    def test_sheet_identity(self):
        sheet = GoogleSheetsSynchronizer("sid", "", LOG)
        ws = sheet.worksheet = MagicMock()
        old = replace(PRICE, variety="")
        ws.get_all_values.return_value = [sheet.headers[:8], sheet._to_row(old)[:8]]
        result = sheet.sync([old, PRICE, PRICE, replace(PRICE, unit="Bag")], retries=1)
        self.assertEqual((result["appended"], result["updated"]), (2, 0))
        ws.get_all_values.assert_called_once()
        ws.update_cell.assert_called_once_with(1, 9, "Variety")
        ws.batch_update.assert_not_called()
        self.assertEqual(ws.append_rows.call_args.args[0][0][8], "Hybrid")

    async def test_hooks_require_secret(self):
        with patch.dict("os.environ", {"INTERNAL_API_SECRET": ""}), patch("notifications.backend.aiohttp.ClientSession") as session:
            await BackendNotifier("http://localhost", LOG).publish([PRICE])
            session.assert_not_called()

    async def test_streaming_and_final_reconciliation(self):
        with patch("dotenv.load_dotenv"):
            import main
        with tempfile.TemporaryDirectory() as folder:
            cfg = SimpleNamespace(log_root=Path(folder), output_root=Path(folder), mongodb_url="", database_name="",
                                  google_sheet_id="", google_credentials_file="", valid_values=ValidValueConfig(),
                                  source_url="", backend_internal_url="", concurrent_tabs=2, retry_attempts=1)
            raw = [replace(RAW, market=f"Market {i}") for i in range(201)]
            async def collect(force, on_batch):
                await on_batch(raw[:200])
                await on_batch(raw[200:])
                return raw + [raw[0]]
            async def upsert(records, retries):
                return BatchResult(inserted=records)
            with patch.object(main.PipelineSettings, "from_env", return_value=cfg), \
                 patch.object(main.VayalCollector, "collect", collect_mock := AsyncMock(side_effect=collect)), \
                 patch.object(main, "MongoPriceRepository") as factory, \
                 patch.object(main.BackendNotifier, "publish", new_callable=AsyncMock) as notify, \
                 patch.object(main.GoogleSheetsSynchronizer, "sync", return_value={"status": "SUCCESS"}) as sync, \
                 patch.object(main, "configure_logging", return_value=MagicMock()):
                repo = factory.return_value
                repo.ensure_indexes = AsyncMock()
                repo.close = AsyncMock()
                repo.bulk_upsert = AsyncMock(side_effect=upsert)
                summary = await main.run_pipeline()
                self.assertEqual([len(args.args[0]) for args in repo.bulk_upsert.await_args_list], [200, 1])
                self.assertEqual(summary["new"], 201)
                self.assertEqual(summary["input_duplicates"], 1)
                self.assertEqual(notify.await_count, 2)
                sync.assert_called_once()
                collect_mock.side_effect = None
                collect_mock.return_value = []
                with self.assertRaisesRegex(RuntimeError, "No valid prices"):
                    await main.run_pipeline()
                sync.assert_called_once()

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def test_exclusive_pid_handle(self):
        with patch("dotenv.load_dotenv"):
            import main
        with tempfile.TemporaryDirectory() as folder, patch.object(main, "SCRAPER_PID_FILE", Path(folder) / "worker.pid"):
            self.assertTrue(main.acquire_pid_lock())
            try:
                self.assertFalse(main.acquire_pid_lock())
                # Simulate an independent second worker opening the same file.
                with patch.object(main, "_lock_handle", None):
                    self.assertFalse(main.acquire_pid_lock())
                    main.release_pid_lock()
            finally:
                main.release_pid_lock()
            self.assertTrue(main.acquire_pid_lock())
            main.release_pid_lock()

    async def test_queue_acknowledges_only_successful_requests(self):
        import asyncio
        with patch("dotenv.load_dotenv"):
            import main
        request1 = {"_id": "manual", "requested_at": datetime(2026, 8, 5)}
        request2 = {"_id": "manual", "requested_at": datetime(2026, 8, 6)}
        cfg = SimpleNamespace(mongodb_url="unused", database_name="test")
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(main, "SCRAPER_PID_FILE", Path(folder) / "worker.pid"), \
             patch.object(main, "_setup_signal_handlers"), \
             patch.object(main.PipelineSettings, "from_env", return_value=cfg), \
             patch("motor.motor_asyncio.AsyncIOMotorClient") as factory, \
             patch.object(main, "run_pipeline", side_effect=[RuntimeError("source outage"), {"status": "SUCCESS"}]) as pipeline, \
             patch("sys.stdout"), patch.object(main, "logger"):
            client = factory.return_value
            queue = client["test"]["scraper_requests"]
            queue.find_one = AsyncMock(side_effect=[request1, request2, request2, asyncio.CancelledError()])
            queue.delete_one = AsyncMock()
            with self.assertRaises(asyncio.CancelledError):
                await main.run_continuous_loop(force=True)
            queue.delete_one.assert_awaited_once_with(request2)
            self.assertEqual(queue.find_one.await_args_list[1].args[0]["requested_at"], {"$ne": request1["requested_at"]})
            self.assertEqual([call.kwargs["force"] for call in pipeline.await_args_list], [True, False])
            client.close.assert_called_once()
            self.assertIsNone(main._lock_handle)

    async def test_legacy_index_blocks_writes(self):
        repo = object.__new__(MongoPriceRepository)
        repo.collection = AsyncMock()
        repo.collection.index_information.return_value = {
            "unknown_old_index": {"unique": True, "key": [(k, 1) for k in KEY_FIELDS[:4]]}}
        with self.assertRaisesRegex(RuntimeError, "variety-specific"):
            await repo.ensure_indexes()
        repo.collection.create_indexes.assert_not_awaited()

    def test_config_credentials_and_intervals(self):
        from config.settings import mongo_url, scraper_interval
        with tempfile.TemporaryDirectory() as folder, patch("sheets.google_sheets.PROJECT_ROOT", Path(folder)):
            root = Path(folder)
            (root / "scraper").mkdir()
            (root / "scraper" / "account.json").write_text("{}")
            sheet = GoogleSheetsSynchronizer("sid", "account.json", LOG)
            self.assertIsNone(sheet._resolve_credentials())
            (root / "account.json").write_text("{}")
            self.assertEqual(sheet._resolve_credentials(), root / "account.json")
        with patch.dict("os.environ", {"MONGODB_URL": "mongodb://mongodb:27017", "SCRAPER_INTERVAL_MINUTES": "5"}, clear=True):
            with patch("config.settings.os.path.exists", return_value=False):
                self.assertEqual(mongo_url(), "mongodb://127.0.0.1:27017")
            with patch("config.settings.os.path.exists", return_value=True):
                self.assertEqual(mongo_url(), "mongodb://mongodb:27017")
            self.assertEqual(scraper_interval(), 5)
            with patch.dict("os.environ", {"SCRAPE_INTERVAL_MINUTES": "17"}):
                self.assertEqual(scraper_interval(), 17)
