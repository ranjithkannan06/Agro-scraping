import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bson import ObjectId

from scripts import market_backup as mb


class Collection:
    def __init__(self, rows):
        self.rows = rows

    def count_documents(self, query):
        return len(self.rows)

    def find(self, query):
        return self

    def sort(self, name, order):
        return sorted(self.rows, key=lambda row: row[name])

    def insert_many(self, batch):
        self.rows.extend(batch)


class Database(dict):
    def create_collection(self, name):
        if name in self:
            raise ValueError("Exists")
        self[name] = Collection([])
        return self[name]


class BackupTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.rows = [{"_id": ObjectId(), "commodity_name": "தக்காளி", "market_name": "M",
                      "price": index, "date_scraped": "2026-08-06"} for index in range(501)]
        self.db = Database(market_prices=Collection(self.rows.copy()))

    def test_recovery_is_separate_and_preserves_bson(self):
        path, info = mb.backup(self.db, self.directory)
        self.assertEqual(info, mb.verify(path))
        self.assertEqual(info[0], 501)
        name, restored = mb.restore(self.db, path)
        self.assertTrue(name.startswith("market_prices_recovery_"))
        self.assertEqual(info, restored)
        self.assertEqual(self.db[name].rows, self.rows)
        self.assertEqual(self.db[mb.SOURCE].rows, self.rows)

    def test_existing_recovery_is_never_overwritten(self):
        path, _ = mb.backup(self.db, self.directory)
        with patch.object(mb, "stamp", return_value="fixed"):
            mb.restore(self.db, path)
            with self.assertRaises(ValueError):
                mb.restore(self.db, path)

    def test_incomplete_archive_cannot_create_collection(self):
        path, _ = mb.backup(self.db, self.directory)
        path.write_bytes(path.read_bytes()[:-6])
        with self.assertRaises((EOFError, gzip.BadGzipFile)):
            mb.restore(self.db, path)
        self.assertEqual(list(self.db), [mb.SOURCE])

    def test_empty_source_or_wrong_document_rejected(self):
        for rows in ([], [{"_id": ObjectId()}]):
            with self.assertRaises(ValueError):
                mb.backup(Database(market_prices=Collection(rows)), self.directory)
        self.assertEqual(list(self.directory.glob("*.bson.gz")), [])
