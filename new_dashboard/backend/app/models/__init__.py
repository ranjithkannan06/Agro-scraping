"""
Models Package for HarvestHub New Dashboard.
Exports InDB collection schemas and collection name constants.
"""
from app.schemas.farmer import FarmerInDB
from app.schemas.product import ProductInDB
from app.schemas.market_price import MarketPriceInDB
from app.schemas.sale import SaleInDB
from app.schemas.expense import ExpenseInDB
from app.schemas.commission_rule import CommissionRuleInDB
from app.schemas.audit_log import AuditLogInDB

# Collection names in MongoDB
COLLECTION_NAMES = {
    "FARMERS": "farmers",
    "PRODUCTS": "products",
    "MARKET_PRICES": "market_prices",
    "SALES": "sales",
    "EXPENSES": "expenses",
    "COMMISSION_RULES": "commission_rules",
    "AUDIT_LOGS": "audit_logs",
}

__all__ = [
    "FarmerInDB",
    "ProductInDB",
    "MarketPriceInDB",
    "SaleInDB",
    "ExpenseInDB",
    "CommissionRuleInDB",
    "AuditLogInDB",
    "COLLECTION_NAMES",
]
