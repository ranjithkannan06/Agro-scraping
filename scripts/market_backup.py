"""Local market_prices backup, offline verification and isolated recovery."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import os
from pathlib import Path
from uuid import uuid4

import bson
from pymongo import MongoClient

BACKUPS = Path(__file__).resolve().parents[1] / "data_backup"
SOURCE = "market_prices"


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:12]


def fingerprint(rows, stream=None):
    count = 0
    digest = hashlib.sha256()
    for row in rows:
        if not {"_id", "commodity_name", "market_name", "date_scraped", "price"} <= row.keys():
            raise ValueError("Document missing market price fields")
        data = bson.encode(row)
        digest.update(data)
        if stream is not None:
            stream.write(data)
        count += 1
    if not count:
        raise ValueError("No prices to back up or recover")
    return count, digest.hexdigest()


def documents(path):
    if not path.name.endswith(".bson.gz"):
        raise ValueError("Select a completed .bson.gz archive")
    with gzip.open(path, "rb") as source:
        # Reading through EOF also checks the gzip CRC.
        yield from bson.decode_file_iter(source)


def verify(path):
    return fingerprint(documents(path))


def backup(db, directory=BACKUPS):
    directory.mkdir(parents=True, exist_ok=True)
    temp = directory / f"{SOURCE}_{stamp()}.partial"
    destination = temp.with_suffix(".bson.gz")
    source = db[SOURCE]
    count = source.count_documents({})
    if not count:
        raise ValueError("Source is missing or empty")
    with gzip.open(temp, "xb") as output:
        original = fingerprint(source.find({}).sort("_id", 1), output)
    with gzip.open(temp, "rb") as check:
        if fingerprint(bson.decode_file_iter(check)) != original or original[0] != count:
            raise ValueError("Backup verification failed or source changed during backup")
    temp.rename(destination)
    return destination, original


def restore(db, path):
    expected = verify(path)
    name = f"{SOURCE}_recovery_{stamp()}"
    # create_collection rejects an existing collection. Never drop, rename or
    # update the live collection, including when a recovery is interrupted.
    target = db.create_collection(name)
    try:
        batch = []
        for row in documents(path):
            batch.append(row)
            if len(batch) == 500:
                target.insert_many(batch)
                batch = []
        if batch:
            target.insert_many(batch)
        if fingerprint(target.find({}).sort("_id", 1)) != expected:
            raise ValueError("Recovery content mismatch")
    except Exception as exc:
        raise RuntimeError(f"Recovery incomplete. Inspect staging collection {name}") from exc
    return name, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=os.getenv("DATABASE_NAME", "harvesthub"))
    parser.add_argument("--port", type=int, default=27017)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("backup")
    for action in ("verify", "restore"):
        actions.add_parser(action).add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        label, result = args.path, verify(args.path)
    else:
        options = {}
        if username := os.getenv("BACKUP_MONGO_USERNAME"):
            options.update(username=username, password=os.environ["BACKUP_MONGO_PASSWORD"],
                           authSource=os.getenv("BACKUP_AUTH_DB", "admin"))
        with MongoClient("127.0.0.1", args.port, serverSelectionTimeoutMS=5000,
                         directConnection=True, **options) as client:
            db = client[args.database]
            label, result = backup(db) if args.action == "backup" else restore(db, args.path)
    print(f"Verified {label} | {result[0]} prices | SHA-256 {result[1]}")


if __name__ == "__main__":
    main()
