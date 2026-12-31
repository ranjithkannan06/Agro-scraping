"""Customer sale ledger. Ownership and benchmark prices are server-determined."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import Field

from app.auth.dependencies import AuthenticatedPrincipal, require_role
from app.database.deps import get_sales_repo_factory
from app.schemas import UserRole
from app.schemas.common import ExactDecimal, StrictBaseModel
from app.schemas.sale import (SaleCreate, SaleUpdate, SaleUnit, PriceSource, MAX_SALE_PRICE,
                              MAX_SALE_QUANTITY, compute_sale_total)
from app.services.market import lookup

router = APIRouter(tags=["Sales"])
current = Depends(require_role(UserRole.CUSTOMER, UserRole.ADMIN, UserRole.SUPER_ADMIN))
oid = r"^[a-fA-F0-9]{24}$"


class SaleBase(StrictBaseModel):
    commodity_name: str = Field(min_length=1, max_length=120)
    district: str = Field(min_length=2, max_length=100)
    market_name: str = Field(min_length=1, max_length=120)
    quantity: ExactDecimal = Field(gt=0, le=MAX_SALE_QUANTITY, max_digits=20, decimal_places=8)
    unit: SaleUnit
    sale_date: date


class Preview(SaleBase):
    manual_price: ExactDecimal | None = Field(None, gt=0, le=MAX_SALE_PRICE)
    manual_price_unit: SaleUnit | None = None


class NewSale(SaleBase):
    category: str = Field(min_length=1, max_length=80)
    price_source: PriceSource
    price_snapshot: ExactDecimal | None = Field(None, gt=0, le=MAX_SALE_PRICE, max_digits=20, decimal_places=8)
    price_unit: SaleUnit | None = None
    price_source_date: date | None = None
    notes: str | None = Field(None, max_length=500)


async def ledger(principal: AuthenticatedPrincipal = current, factory=Depends(get_sales_repo_factory)):
    return factory(principal.user.id)


def check_dates(date_from, date_to):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Invalid date range.")


async def quote(data, manual, price_unit):
    if manual is not None:
        return dict(price=str(manual), price_unit=price_unit or data.unit,
                    price_source_date=None, basis="manual", fallback_used=False)
    return await lookup(data.commodity_name, data.district, data.market_name, data.sale_date)


@router.post("/me/sales/preview")
async def preview_sale(data: Preview, repo=Depends(ledger)):
    benchmark = await quote(data, data.manual_price, data.manual_price_unit)
    price = benchmark.pop("price")
    try:
        total = compute_sale_total(data.quantity, Decimal(price), data.unit, benchmark["price_unit"])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dict(**benchmark, price_snapshot=price, total_amount=str(total),
                price_source="manual" if data.manual_price is not None else "scraped")


async def validated_sale(data):
    manual = data.price_source == PriceSource.MANUAL
    if manual and data.price_snapshot is None:
        raise HTTPException(422, "A manual sale requires a price.")
    benchmark = await quote(data, data.price_snapshot if manual else None, data.price_unit)
    payload = data.model_dump()
    payload.update(price_snapshot=benchmark["price"], price_unit=benchmark["price_unit"],
                   price_source_date=benchmark["price_source_date"])
    try:
        return SaleCreate.model_validate(payload)
    except ValueError as exc:
        raise HTTPException(422, "Invalid sale date, price or units.") from exc


@router.post("/me/sales", status_code=201)
async def create_sale(data: NewSale, repo=Depends(ledger)):
    return await repo.create(await validated_sale(data))


@router.get("/me/sales")
async def list_sales(commodity_name: str | None = None, date_from: date | None = None,
                     date_to: date | None = None, cursor: str | None = Query(None, pattern=oid),
                     limit: int = Query(50, ge=1, le=100), repo=Depends(ledger)):
    check_dates(date_from, date_to)
    return await repo.page(date_from, date_to, commodity_name, cursor, limit)


@router.get("/me/sales/{sale_id}")
async def get_sale_detail(sale_id: str = Path(pattern=oid), repo=Depends(ledger)):
    sale = await repo.get_by_id(sale_id)
    if not sale:
        raise HTTPException(404, "Sale not found.")
    return sale


@router.put("/me/sales/{sale_id}")
async def update_sale(data: SaleUpdate, sale_id: str = Path(pattern=oid), repo=Depends(ledger)):
    current_sale = await get_sale_detail(sale_id, repo)
    fields = data.model_dump(exclude_unset=True)
    if fields.keys() & {"commodity_name", "district", "market_name", "sale_date", "price_source",
                        "price_snapshot", "price_unit", "price_source_date"}:
        merged = current_sale.model_dump(include=set(NewSale.model_fields))
        merged.update(fields)
        try:
            replacement = NewSale.model_validate(merged)
        except ValueError as exc:
            raise HTTPException(422, "Invalid sale fields.") from exc
        validated = await validated_sale(replacement)
        data = SaleUpdate.model_validate(validated.model_dump(exclude={"total_amount"}))
    try:
        updated = await repo.update(sale_id, data)
    except ValueError as exc:
        raise HTTPException(422, "Invalid sale update.") from exc
    if not updated:
        raise HTTPException(404, "Sale not found.")
    return updated


@router.delete("/me/sales/{sale_id}", status_code=204)
async def delete_sale(sale_id: str = Path(pattern=oid), repo=Depends(ledger)):
    if not await repo.delete(sale_id):
        raise HTTPException(404, "Sale not found.")
    return Response(status_code=204)


@router.get("/me/summary")
async def get_sales_summary(date_from: date | None = None, date_to: date | None = None,
                            repo=Depends(ledger)):
    check_dates(date_from, date_to)
    return await repo.summary(date_from, date_to)
