"""
Sales Repository (collection: sales).

Security & precision guarantees:
- Inherits strict ownership scoping and soft-delete enforcement from OwnedRepository.
- Always uses explicit field projections (SALE_PRIVATE_PROJECTION).
- Recomputes total_amount using exact Decimal arithmetic on create and price/quantity updates.
- Converts Decimals to BSON Decimal128 without floating-point loss.
"""
from datetime import datetime, time, timezone
from decimal import Decimal
from app.schemas.common import from_mongo_doc
from typing import Any, Dict, List, Optional, Union

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorCollection
from pymongo import DESCENDING

from app.repositories.base import OwnedRepository
from app.schemas.sale import (
    SALE_PRIVATE_PROJECTION,
    SaleCreate,
    SalePrivateResponse,
    SaleUpdate,
    compute_sale_total,
)


class SalesRepository(OwnedRepository):
    """Ownership-enforced repository for customer crop sales."""

    _default_projection = SALE_PRIVATE_PROJECTION

    def __init__(self, collection: AsyncIOMotorCollection, owner_id: Union[str, ObjectId]) -> None:
        super().__init__(collection, owner_id)

    @staticmethod
    def _filters(start=None, end=None, commodity=None):
        query = {}
        if start:
            query["$gte"] = datetime.combine(start, time.min, tzinfo=timezone.utc)
        if end:
            query["$lte"] = datetime.combine(end, time.max, tzinfo=timezone.utc)
        filters = {"sale_date": query} if query else {}
        if commodity:
            filters["commodity_name"] = commodity
        return filters

    async def page(self, start, end, commodity, cursor, limit):
        filters = self._filters(start, end, commodity)
        if cursor:
            filters["_id"] = {"$lt": ObjectId(cursor)}
        docs = await self.find_many(filter=filters, sort=[("_id", DESCENDING)], limit=limit + 1)
        items = [SalePrivateResponse.model_validate(doc) for doc in docs[:limit]]
        return {"items": items, "next_cursor": items[-1].id if len(docs) > limit else None}

    async def export_sales(self):
        cursor = self._collection.find(self._scoped_filter(), SALE_PRIVATE_PROJECTION)
        return [SalePrivateResponse.model_validate(from_mongo_doc(row)) async for row in cursor]

    async def summary(self, start, end):
        cursor = self._collection.aggregate([
            {"$match": self._scoped_filter(self._filters(start, end))},
            {"$group": {"_id": "$commodity_name", "count": {"$sum": 1},
                        "amount": {"$sum": "$total_amount"}}},
            {"$sort": {"_id": 1}},
        ])
        items = []
        revenue = Decimal("0.00")
        async for row in cursor:
            amount = row["amount"].to_decimal()
            items.append(dict(commodity_name=row["_id"], total_sales=row["count"], total_amount=str(amount)))
            revenue += amount
        return dict(total_sales=sum(i["total_sales"] for i in items), total_revenue=str(revenue),
                    by_commodity=items)

    async def create(self, data: SaleCreate) -> SalePrivateResponse:
        if not isinstance(data, SaleCreate):
            data = SaleCreate.model_validate(data)
        payload = data.model_dump()
        doc = await self.insert_one(payload, projection=SALE_PRIVATE_PROJECTION)
        return SalePrivateResponse.model_validate(doc)

    async def get_by_id(self, sale_id: Union[str, ObjectId]) -> Optional[SalePrivateResponse]:
        doc = await self.find_one(sale_id, projection=SALE_PRIVATE_PROJECTION)
        return SalePrivateResponse.model_validate(doc) if doc else None

    async def list_sales(
        self,
        *,
        commodity_name: Optional[str] = None,
        limit: int = 100,
        skip: int = 0,
    ) -> List[SalePrivateResponse]:
        extra_filter: Optional[Dict[str, Any]] = None
        if commodity_name is not None:
            extra_filter = {"commodity_name": commodity_name.strip()}
        docs = await self.find_many(
            filter=extra_filter,
            projection=SALE_PRIVATE_PROJECTION,
            sort=[("sale_date", DESCENDING)],
            limit=limit,
            skip=skip,
        )
        return [SalePrivateResponse.model_validate(d) for d in docs]

    async def update(
        self,
        sale_id: Union[str, ObjectId],
        data: SaleUpdate,
    ) -> Optional[SalePrivateResponse]:
        if not isinstance(data, SaleUpdate):
            data = SaleUpdate.model_validate(data)
        raw_updates = data.model_dump(exclude_unset=True)
        if not raw_updates:
            return await self.get_by_id(sale_id)

        for non_nullable in (
            "commodity_name",
            "category",
            "district",
            "market_name",
            "quantity",
            "unit",
            "sale_date",
            "price_snapshot",
            "price_unit",
            "price_source",
        ):
            if non_nullable in raw_updates and raw_updates[non_nullable] is None:
                raise ValueError(f"{non_nullable} cannot be set to null.")

        if {"quantity", "price_snapshot", "unit", "price_unit"} & raw_updates.keys():
            existing = await self.find_one(sale_id, projection=SALE_PRIVATE_PROJECTION)
            if existing is None:
                return None
            new_qty = raw_updates.get("quantity", existing["quantity"])
            new_price = raw_updates.get("price_snapshot", existing["price_snapshot"])
            raw_updates["total_amount"] = compute_sale_total(
                new_qty, new_price, raw_updates.get("unit", existing["unit"]),
                raw_updates.get("price_unit", existing["price_unit"]),
            )
            if raw_updates["total_amount"] <= 0:
                raise ValueError("Sale total must be at least 0.01.")

        doc = await self.update_one(sale_id, raw_updates, projection=SALE_PRIVATE_PROJECTION)
        return SalePrivateResponse.model_validate(doc) if doc else None

    async def delete(self, sale_id: Union[str, ObjectId]) -> bool:
        return await self.soft_delete_one(sale_id)
