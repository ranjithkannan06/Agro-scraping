"""Offline migration. Run without --apply to inspect indexes and conflicting identities."""

import argparse
import os
from config.constants import PROJECT_ROOT
from config.settings import mongo_url

from dotenv import load_dotenv
from pymongo import MongoClient

from database.mongodb import KEY_FIELDS, LEGACY_INDEX, identity_index


def migrate(collection, apply: bool = False):
    indexes = collection.index_information()
    for name, spec in indexes.items():
        fields = [key for key, _ in spec["key"]]
        if spec.get("unique") and set(fields) == set(KEY_FIELDS[:4]) and name != LEGACY_INDEX:
            raise RuntimeError(f"Unexpected conflicting unique index {name}. Review manually.")
        if name == LEGACY_INDEX and (not spec.get("unique") or fields != list(KEY_FIELDS[:4])):
            raise RuntimeError("Unexpected legacy index definition. Review manually.")

    key = {k: "$" + k for k in KEY_FIELDS}
    key["variety"] = {"$ifNull": ["$variety", ""]}
    key["unit"] = {"$cond": [{"$eq": [{"$ifNull": ["$unit", ""]}, ""]}, "Kg", "$unit"]}
    conflicts = list(collection.aggregate([
        {"$group": {"_id": key, "count": {"$sum": 1}}},
        {"$match": {"count": {"$gt": 1}}}, {"$limit": 1}
    ], allowDiskUse=True))
    if conflicts:
        raise RuntimeError(f"Resolve duplicate normalized prices manually: {conflicts[0]}")
    print("Legacy index present:", LEGACY_INDEX in indexes)
    if not apply:
        print("Dry run. No price or index changes made.")
        return
    collection.update_many({"variety": None}, {"$set": {"variety": ""}})
    collection.update_many({"unit": {"$in": [None, ""]}}, {"$set": {"unit": "Kg"}})
    # Never remove the old uniqueness guard until its replacement exists.
    collection.create_indexes([identity_index()])
    if LEGACY_INDEX in indexes:
        collection.drop_index(LEGACY_INDEX)
    print("Variety and unit index ready.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_dotenv(PROJECT_ROOT / ".env")
    with MongoClient(mongo_url()) as client:
        migrate(client[os.getenv("DATABASE_NAME", "harvesthub")]["market_prices"], args.apply)
