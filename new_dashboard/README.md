# 🌾 HarvestHub — New Dashboard (Segment 1 Foundation)

> [!IMPORTANT]
> **STANDALONE STATUS DECLARATION**:  
> The new dashboard is currently standalone and is **NOT connected to the existing scraper, existing dashboard, existing production database, existing Google Sheets pipeline, or existing server.**

---

## 1. Purpose of the New Dashboard
The **HarvestHub New Dashboard** is an enterprise-grade web application created to support a modern, dual-sided user experience:
1. **Customer / Farmer Portal**: Intuitive market discovery, personalized price alerts, transaction records, and localized language preferences.
2. **Developer / Admin Portal**: Operations telemetry, commission tracking, rate verification, user access control, and platform monitoring.

This dashboard is built from the ground up on modern foundations (Vite + React 19 on frontend, FastAPI on backend) while remaining completely isolated from the existing legacy stack during initial development phases.

---

## 2. System Architecture

```
                                  [ Browser / Client ]
                                           │
                        ┌──────────────────┴──────────────────┐
                        ▼                                     ▼
             [ Customer / Farmer Portal ]          [ Developer / Admin Portal ]
                        │                                     │
                        └──────────────────┬──────────────────┘
                                           │ (Vite Dev: Port 5173)
                                           ▼
                                [ FastAPI New Backend ]
                                  (Port 8001 Isolated)
                                           │
         ┌─────────────────────────────────┼─────────────────────────────────┐
         ▼                                 ▼                                 ▼
[ Future Firebase Auth ]          [ Future Redis Store ]            [ Future Isolated DB ]
(JWT Token Verification)          (HttpOnly Cookie Session)         (MongoDB Dev Database)
```

---

## 3. Directory Structure

```
new_dashboard/
├── frontend/                     # Modern React + Vite frontend application
│   ├── src/
│   │   ├── components/           # Reusable atomic UI components
│   │   ├── pages/                # High-level route containers
│   │   ├── layouts/              # Customer & Developer layout shells
│   │   ├── services/             # API client & backend service connectors
│   │   ├── hooks/                # Custom React stateful hooks
│   │   ├── auth/                 # Future Firebase client auth hooks
│   │   ├── customer/             # Customer / Farmer specific views & workflows
│   │   ├── developer/            # Developer / Admin specific views & telemetry
│   │   ├── utils/                # Formatting, calculations & date helpers
│   │   ├── App.jsx               # Root application shell & connectivity gate
│   │   ├── main.jsx              # DOM root mount
│   │   └── index.css             # Design tokens & modern aesthetic styling
│   ├── package.json
│   ├── vite.config.js            # Port 5173, reverse proxy to 8001
│   └── .env.example
│
├── backend/                      # FastAPI asynchronous backend application
│   ├── app/
│   │   ├── api/v1/               # API route definitions (/health, etc.)
│   │   ├── auth/                 # Future Firebase token validator & session gate
│   │   ├── database/             # Future isolated MongoDB connection pool
│   │   ├── models/               # Pydantic & database persistence models
│   │   ├── schemas/              # Request/response validation schemas
│   │   ├── services/             # Core business logic
│   │   ├── middleware/           # CORS, rate limiting, and request tracing
│   │   ├── redis/                # Future Redis connection & session engine
│   │   ├── utils/                # Common helper routines
│   │   ├── config/settings.py    # Environment settings via Pydantic
│   │   └── main.py               # FastAPI application factory & lifespan
│   ├── tests/                    # Pytest test suite
│   ├── requirements.txt
│   └── .env.example
│
├── docs/                         # Architectural specifications
│   └── architecture.md
├── scripts/                      # Independent startup helpers
│   ├── run_backend.bat           # Boots new FastAPI on port 8001
│   └── run_frontend.bat          # Boots Vite dev server on port 5173
├── .env.example                  # Consolidated environment variable template
├── .gitignore                    # Self-contained secret & artifact exclusion rules
└── README.md                     # This documentation
```

---

## 4. Technology Stack
- **Frontend**: React 19, Vite, Vanilla CSS design system with curated HSL color tokens, responsive glassmorphism, modern typography.
- **Backend**: Python 3.11+, FastAPI, Uvicorn (async ASGI), Pydantic v2 Settings.
- **Testing**: Pytest (backend), Vite production bundling verification (frontend).

---

## 5. Future Integrations (Prepared in Foundation)

### Future Firebase Authentication
- Client-side obtains user authentication tokens via Firebase Client SDK.
- Tokens sent via Bearer Authorization header to FastAPI `app/auth/`.
- FastAPI verifies token authenticity using Firebase Admin SDK server-side.
- **Rule**: Private Firebase Admin service account keys will **never** be included in the frontend.

### Future Redis Session Management
- Validated user sessions are stored in an internal Redis store (`app/redis/`).
- Session ID returned to the client in a secure, `HttpOnly`, `SameSite=Lax` cookie.
- **Rule**: Redis is strictly internal to the backend; it will never have a public port or direct client connection.

### Database Foundation (Segment 2)
- **Isolated Database**: Strictly connects to `harvesthub_dashboard_dev` (configurable via `MONGODB_DATABASE`).
- **Production Isolation**: Zero read/write operations to existing production database `harvesthub`.
- **7 Core Collections**: `farmers`, `products`, `market_prices`, `sales`, `expenses`, `commission_rules`, `audit_logs`.
- **Financial Arithmetic**: Strict Python `Decimal` with 2 decimal places (`ROUND_HALF_UP`) and BSON `Decimal128` serialization. Zero IEEE 754 float drift.
- **Non-Destructive Indexing**: Safe index initialization with compound indexes on query patterns (`market_prices(district, productId, priceDate)`, `sales(farmerId, saleDate)`).
- **Safe Probes**: Credential and URI masking on logs and `/health` diagnostic endpoints.

---

## 6. Development Setup & Launch Instructions

### Prerequisites
- Node.js (v20+ or v24+) & npm
- Python (3.10+ or 3.13+)
- MongoDB (running on `127.0.0.1:27017`)

### Starting the Backend (Port 8001)
```powershell
cd d:\agri\agri\new_dashboard\backend
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```
*Or execute `new_dashboard\scripts\run_backend.bat`.*

Verify backend health probe:
```powershell
curl http://127.0.0.1:8001/health
# Response: {"status":"ok","app":"HarvestHub New Dashboard API","version":"0.2.0","database":{"status":"connected","database":"harvesthub_dashboard_dev","latency_ms":1.25,"error":null}}
```

### Running Backend Tests
```powershell
python -m pytest new_dashboard/backend/tests/ -v
```

### Starting the Frontend (Port 5173)
```powershell
cd d:\agri\agri\new_dashboard\frontend
npm install
npm run dev
```
*Or execute `new_dashboard\scripts\run_frontend.bat`.*

Access frontend at: `http://localhost:5173`

---

## 7. Security Rules
1. **Never Hardcode Secrets**: All secrets must load from `.env` through Pydantic Settings.
2. **Never Expose Private Keys**: Firebase service-account JSON, private keys, database credentials, and Redis passwords must never be bundled into the frontend or committed to Git.
3. **Frontend Isolation**: The React frontend must never communicate directly with MongoDB or Redis. All data flows strictly through the FastAPI backend.
4. **Port Non-Collision**: The new backend runs on port `8001` and frontend on `5173`, ensuring 0% conflict with the existing server on port `8000`.
