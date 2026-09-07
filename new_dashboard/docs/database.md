# HarvestHub New Dashboard — Database Foundation & Data Model Specification

## 1. Architectural Isolation

The new HarvestHub dual-sided dashboard uses a **strictly isolated MongoDB database**:
- **Database Name**: `harvesthub_dashboard_dev` (configurable via `MONGODB_DATABASE` or `MONGODB_DB_NAME`)
- **Default Connection**: `mongodb://127.0.0.1:27017`
- **Isolation Boundary**:
  - The production database `harvesthub` (which contains legacy `devices` and `market_prices` collections) is **never** accessed, modified, or written to by the new dashboard backend.
  - Zero schema coupling or cross-database transactions exist between the legacy system and the new dashboard.
  - Zero data migration or scraper sync is performed in Segment 2.

```
┌─────────────────────────────────────────────────────────┐
│                      MongoDB Engine                     │
│                                                         │
│   ┌────────────────────────┐  ┌───────────────────────┐ │
│   │  harvesthub (PROD)     │  │ harvesthub_dashboard_ │ │
│   │  [LEGACY - UNTOUCHED]  │  │ dev (ISOLATED DEV)    │ │
│   │                        │  │                       │ │
│   │  • devices             │  │  • farmers            │ │
│   │  • market_prices       │  │  • products           │ │
│   │                        │  │  • market_prices      │ │
│   │                        │  │  • sales              │ │
│   │                        │  │  • expenses           │ │
│   │                        │  │  • commission_rules   │ │
│   │                        │  │  • audit_logs         │ │
│   └────────────────────────┘  └───────────────────────┘ │
└─────────────────────────────────────────────────────────┘
```

---

## 2. Financial Arithmetic & Precision Strategy

Floating-point representations (IEEE 754 `float`) are inherently inaccurate for monetary transactions due to rounding artifacts (e.g., `0.1 + 0.2 != 0.3`).

To guarantee 100% financial accuracy across farmer payouts, commissions, and expenses:
1. **Python Decimal Type**: All monetary amounts use `decimal.Decimal`.
2. **Standard Rounding Mode**: All rounding uses `ROUND_HALF_UP` strictly to 2 decimal places (`Decimal("0.01")`).
3. **Pydantic Validation**: Custom `Money` type validates numeric strings/numbers and enforces 2-decimal rounding.
4. **BSON Decimal128 Storage**: Persisted to MongoDB using BSON `Decimal128` to maintain exact precision at the database level.
5. **Conversion Helpers**: `to_bson_decimal()`, `from_bson_decimal()`, `to_mongo_doc()`, and `from_mongo_doc()` handle recursive serialization.

---

## 3. Data Collections Specification

The new dashboard defines 7 core collections:

### 3.1. `farmers`
Manages farmer identity, contact info, district assignment, and Firebase Authentication UID linkage.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `firebaseUid` | `String` | No | `None` | Sparse unique index. Linked upon authentication setup |
| `name` | `String` | Yes | - | Min length 2, Max length 100 |
| `district` | `String` | Yes | - | Min length 2, Max length 100 |
| `address` | `String` | No | `None` | Max length 255 |
| `phone` | `String` | Yes | - | Regex `^\+?[0-9]{10,15}$` |
| `email` | `String` | No | `None` | Regex email pattern validation |
| `status` | `Enum` | Yes | `active` | Values: `active`, `inactive`, `pending` |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |
| `updatedAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

### 3.2. `products`
Catalog of agricultural commodities traded on the platform.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `name` | `String` | Yes | - | Unique index. Min length 2, Max length 100 |
| `category` | `Enum` | Yes | - | Values: `Vegetables`, `Fruits`, `Grains`, `Pulses`, `Spices`, `Other` |
| `unit` | `String` | Yes | `kg` | Default unit of measurement (kg, quintal, ton) |
| `description` | `String` | No | `None` | Max length 500 |
| `status` | `Enum` | Yes | `active` | Values: `active`, `inactive` |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |
| `updatedAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

### 3.3. `market_prices`
Append-only timeseries records of benchmark market prices by district and commodity.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `district` | `String` | Yes | - | District market location |
| `productId` | `ObjectId / Str` | Yes | - | Reference to `products._id` |
| `productName` | `String` | No | `None` | Denormalized product name for performant queries |
| `price` | `Decimal128` | Yes | - | Strictly greater than 0 |
| `unit` | `String` | Yes | `kg` | Unit of measurement |
| `priceDate` | `DateTime` | Yes | UTC now | Timestamp of price observation |
| `source` | `String` | Yes | `manual` | Origin (e.g. `manual`, `mandi_api`, `agmarknet`) |
| `recordedBy` | `String` | No | `None` | User ID or system service |
| `createdAt` | `DateTime` | Auto | UTC now | Timestamp record inserted |

### 3.4. `sales`
Transactional ledger of crop sales with snapshot market prices and commission deductions.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `farmerId` | `ObjectId / Str` | Yes | - | Reference to `farmers._id` |
| `productId` | `ObjectId / Str` | Yes | - | Reference to `products._id` |
| `district` | `String` | Yes | - | District where sale occurred |
| `quantity` | `Decimal` | Yes | - | Must be strictly > 0 |
| `unit` | `String` | Yes | `kg` | Unit of measurement |
| `marketPriceAtSale` | `Decimal128` | Yes | - | Benchmark price captured at sale time (>= 0) |
| `sellingPrice` | `Decimal128` | Yes | - | Agreed transaction price per unit (>= 0) |
| `grossAmount` | `Decimal128` | Auto | Calculated | `quantity * sellingPrice` |
| `commissionRateAtSale` | `Decimal` | Yes | `0.00` | Percentage rate applied (0.00 to 100.00) |
| `commissionAmount` | `Decimal128` | Auto | Calculated | `grossAmount * (commissionRate / 100)` |
| `netAmount` | `Decimal128` | Auto | Calculated | `grossAmount - commissionAmount` |
| `saleDate` | `DateTime` | Yes | UTC now | Transaction timestamp |
| `status` | `Enum` | Yes | `completed` | Values: `completed`, `pending`, `cancelled` |
| `paymentStatus` | `Enum` | Yes | `paid` | Values: `paid`, `unpaid`, `partial` |
| `notes` | `String` | No | `None` | Remarks / notes |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |
| `updatedAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

### 3.5. `expenses`
Operational expenditures incurred by farmers.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `farmerId` | `ObjectId / Str` | Yes | - | Reference to `farmers._id` |
| `category` | `Enum` | Yes | - | Values: `Seeds`, `Fertilizer`, `Pesticides`, `Labour`, `Machinery`, `Irrigation`, `Transport`, `Other` |
| `description` | `String` | Yes | - | Min length 1, Max length 255 |
| `amount` | `Decimal128` | Yes | - | Strictly greater than 0 |
| `expenseDate` | `DateTime` | Yes | UTC now | Timestamp of expenditure |
| `receiptUrl` | `String` | No | `None` | Optional receipt image URL |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |
| `updatedAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

### 3.6. `commission_rules`
Configurable platform commission policy.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `name` | `String` | Yes | - | Descriptive rule name (2-100 chars) |
| `type` | `Enum` | Yes | `percentage` | Values: `percentage`, `fixed` |
| `rate` | `Decimal` | Yes | - | If percentage: 0 <= rate <= 100 |
| `category` | `String` | No | `None` | Optional target commodity category |
| `district` | `String` | No | `None` | Optional district target |
| `status` | `Enum` | Yes | `active` | Values: `active`, `inactive` |
| `effectiveFrom` | `DateTime` | Yes | UTC now | Valid from timestamp |
| `effectiveTo` | `DateTime` | No | `None` | Must be >= `effectiveFrom` |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |
| `updatedAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

### 3.7. `audit_logs`
Immutable compliance and security activity log.

| Field | Type | Required | Default | Constraints / Description |
|---|---|---|---|---|
| `_id` | `ObjectId` | Auto | Generated | MongoDB document identifier |
| `actorId` | `String` | Yes | - | User ID or `system` |
| `actorRole` | `String` | Yes | `system` | Values: `admin`, `farmer`, `system` |
| `action` | `String` | Yes | - | E.g. `CREATE`, `UPDATE`, `DELETE`, `LOGIN` |
| `targetType` | `String` | Yes | - | E.g. `farmer`, `sale`, `product`, etc. |
| `targetId` | `String` | No | `None` | Identifier of affected resource |
| `metadata` | `Object` | No | `{}` | Automatically sanitized (passwords/tokens redacted) |
| `ipAddress` | `String` | No | `None` | Client IP address |
| `createdAt` | `DateTime` | Auto | UTC now | ISO 8601 UTC timestamp |

---

## 4. Indexing Strategy

All indexes are created non-destructively on startup via `create_indexes()`.
Zero `dropDatabase()` or `drop_collection()` operations are executed.

```python
INDEX_DEFINITIONS = {
    "farmers": [
        IndexModel([("firebaseUid", ASCENDING)], unique=True, sparse=True),
        IndexModel([("district", ASCENDING)]),
        IndexModel([("phone", ASCENDING)]),
        IndexModel([("email", ASCENDING)], sparse=True),
        IndexModel([("status", ASCENDING)]),
        IndexModel([("createdAt", DESCENDING)]),
    ],
    "products": [
        IndexModel([("name", ASCENDING)], unique=True),
        IndexModel([("category", ASCENDING)]),
        IndexModel([("status", ASCENDING)]),
    ],
    "market_prices": [
        IndexModel([("district", ASCENDING), ("productId", ASCENDING), ("priceDate", DESCENDING)]),
        IndexModel([("priceDate", DESCENDING)]),
        IndexModel([("district", ASCENDING)]),
        IndexModel([("productId", ASCENDING)]),
    ],
    "sales": [
        IndexModel([("farmerId", ASCENDING), ("saleDate", DESCENDING)]),
        IndexModel([("district", ASCENDING), ("saleDate", DESCENDING)]),
        IndexModel([("saleDate", DESCENDING)]),
        IndexModel([("productId", ASCENDING)]),
        IndexModel([("status", ASCENDING)]),
    ],
    "expenses": [
        IndexModel([("farmerId", ASCENDING), ("expenseDate", DESCENDING)]),
        IndexModel([("category", ASCENDING)]),
        IndexModel([("expenseDate", DESCENDING)]),
    ],
    "commission_rules": [
        IndexModel([("name", ASCENDING)]),
        IndexModel([("status", ASCENDING)]),
        IndexModel([("effectiveFrom", ASCENDING)]),
        IndexModel([("effectiveTo", ASCENDING)]),
    ],
    "audit_logs": [
        IndexModel([("targetType", ASCENDING), ("targetId", ASCENDING)]),
        IndexModel([("actorId", ASCENDING)]),
        IndexModel([("createdAt", DESCENDING)]),
    ],
}
```

---

## 5. Safe Health Probes & Error Sanitization

The health endpoints (`/health` and `/api/v1/health`) return safe database connection diagnostics:
```json
{
  "status": "ok",
  "app": "HarvestHub New Dashboard API",
  "version": "0.2.0",
  "database": {
    "status": "connected",
    "database": "harvesthub_dashboard_dev",
    "latency_ms": 1.25,
    "error": null
  }
}
```

### Security & Sanitization Guarantees:
- Passwords, tokens, and credentials in connection strings are masked via `sanitize_uri()` (e.g. `mongodb://admin:****@localhost:27017`).
- Exception messages are scrubbed via `sanitize_error()` before logging or returning in health checks.
- If MongoDB is offline, the backend degrades gracefully to `degraded` without crashing or hanging.
