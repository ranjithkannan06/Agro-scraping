"""
Sales Repository (collection: sales).

Security & precision guarantees:
- Inherits strict ownership scoping and soft-delete enforcement from OwnedRepository.
- Always uses explicit field projections (SALE_PRIVATE_PROJECTION).
- Recomputes total_amount using exact Decimal arithmetic on create and price/quantity updates.
- Converts Decimals to BSON Decimal128 without floating-point loss.
"""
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

        if "quantity" in raw_updates or "price_snapshot" in raw_updates:
            existing = await self.find_one(sale_id, projection=SALE_PRIVATE_PROJECTION)
            if existing is None:
                return None
            new_qty = raw_updates.get("quantity", existing["quantity"])
            new_price = raw_updates.get("price_snapshot", existing["price_snapshot"])
            raw_updates["total_amount"] = compute_sale_total(new_qty, new_price)

        doc = await self.update_one(sale_id, raw_updates, projection=SALE_PRIVATE_PROJECTION)
        return SalePrivateResponse.model_validate(doc) if doc else None

    async def delete(self, sale_id: Union[str, ObjectId]) -> bool:
        return await self.soft_delete_one(sale_id)
