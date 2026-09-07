"""
Database Foundation Package for HarvestHub New Dashboard.
Exports connection handlers, lifecycle methods, and index utilities.
"""
from app.database.connection import (
    init_db,
    close_db,
    get_client,
    get_database,
    check_db_health,
)
from app.database.indexes import create_indexes, INDEX_DEFINITIONS

__all__ = [
    "init_db",
    "close_db",
    "get_client",
    "get_database",
    "check_db_health",
    "create_indexes",
    "INDEX_DEFINITIONS",
]
