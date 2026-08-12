"""Database abstractions and exports for scraper ETL."""

from database.mongodb import MongoPriceRepository
from database.repository import PriceRepository

__all__ = ["MongoPriceRepository", "PriceRepository"]
