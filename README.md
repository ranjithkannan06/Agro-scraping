# 🌾 HarvestHub — Agro Price Tracker

**Local demo** · [Run and test on an isolated MongoDB copy](COPY_DEMO.md). Start from the project root with `.\.venv\Scripts\python.exe scripts\copy_demo.py start`. The ordinary launch commands below use your configured databases.


> A personal learning project that scrapes agricultural commodity prices from [vayalagro.com](https://vayalagro.com), stores them in MongoDB, and exposes them through a FastAPI backend and a web dashboard.

> **Before starting the worker on an existing database** read [the migration guide](scraper/ETL_ARCHITECTURE.md). If the four-field unique index exists, the scraper stops before writing. Keep the market API running for read access. The copy-only check in [scripts/check_market_copy.py](scripts/check_market_copy.py) exercises migration and recovery in a random local test database. It never targets the live database.

## Current applications

- The [original dashboard](web_dashboard/index.html) and [mobile app](mobile/README.md) use the price API on port 8000. MongoDB is the primary store. Google Sheets provides a secondary copy for Vercel and may lag. Keep column I available for Variety.
- The [React portal](new_dashboard/README.md) uses a separate FastAPI service on port 8001 for private data. Its public price bridge reads from the main API. The Vite development server listens on 5173.
- See [local backup and recovery](scripts/MARKET_BACKUPS.md) for verified BSON archives and optional scheduled backups. The backup covers the market collection only.
- [API notes](API_DOCS.md) describe pagination, date fallback and the manual sync queue.

---

## 📦 Project Structure

```
harvesthub/
├── backend/                        ← FastAPI REST API + WebSocket
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── main.py                 ← App entrypoint, CORS, health check, lifespan
│       ├── api/routes.py           ← All REST endpoints (prices, districts, markets…)
│       ├── core/
│       │   ├── config.py           ← Pydantic settings (reads .env)
│       │   ├── firebase.py         ← Firebase Admin SDK init
│       │   └── sheets.py           ← Google Sheets read cache (backend-side)
│       └── services/
│           ├── notification_service.py  ← FCM push notifications
│           └── websocket_manager.py     ← WebSocket broadcast manager
│
├── scraper/                        ← ETL pipeline (Playwright → MongoDB)
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── main.py                 ← Entry point: one-shot (--once) or scheduler
│       ├── scrapers/vayal_scraper.py   ← Playwright browser automation
│       ├── parser/
│       │   ├── extractor.py        ← Page interaction & table extraction helpers
│       │   └── collector.py        ← Adapter: wraps scraper into ETL interface
│       ├── database/
│       │   ├── mongodb.py          ← Motor async repository (upsert, dedup check)
│       │   └── repository.py       ← Abstract base class
│       ├── config/
│       │   ├── settings.py         ← PipelineSettings (reads env vars)
│       │   └── constants.py        ← Source URLs, categories, district mappings
│       ├── models/
│       │   ├── commodity.py        ← RawCommodity + CommodityRecord dataclasses
│       │   └── statistics.py       ← ValidationReport, DeduplicationReport
│       ├── validator/
│       │   ├── validator.py        ← Field validation, allow-list checks
│       │   └── deduplicator.py     ← Filters records already in MongoDB
│       ├── transformer/
│       │   ├── normalizer.py       ← RawCommodity → CommodityRecord
│       │   └── cleaner.py          ← Text and price cleaning helpers
│       ├── sheets/google_sheets.py ← Incremental Google Sheets sync
│       ├── exporters/              ← CSV / JSON / Excel file exports
│       ├── analytics/              ← Pipeline run statistics
│       ├── dashboard/              ← JSON datasets for web dashboard
│       ├── logger/logger.py        ← JSON-structured rotating file logger
│       ├── notifications/backend.py← HTTP call to backend after scraping
│       └── utils/                  ← retry, resource metrics, helpers
│
├── web_dashboard/
│   └── index.html                  ← Dashboard markup and rendering (served at /dashboard)
│   └── market.js                   ← Pagination and Indian date helpers
│
├── mobile/                         ← React Native (Expo) app [WIP]
│
├── docker-compose.yml             ← Local development stack
└── .env.example                   ← Environment variable template
```

---

## 🏗️ Architecture

```
                    Users
                      │
                      ▼
           Local Server (FastAPI / Laptop)
                      │
          ┌───────────┴────────────┐
          ▼                        ▼
      Local MongoDB         Firebase Cloud Messaging
          ▲
          │
    Dedicated asynchronous scraper worker
          │
          ▼
 Playwright Scraper ──► Google Sheets (Synced for Vercel)
```

| Layer | Technology | Role |
|---|---|---|
| **Users** | Mobile app (React Native) + Web dashboard | Consume prices via REST API and WebSocket |
| **Backend** | FastAPI on Local Laptop Server / Docker | REST API, WebSocket, push notification dispatch |
| **Database** | Local MongoDB / MongoDB Atlas | Primary store for all commodity price records |
| **Push** | Firebase Cloud Messaging | Mobile push notifications on new prices |
| **Scraper** | Playwright (headless Chromium) | ETL — scrapes vayalagro.com → MongoDB & Google Sheets |
| **Scheduler** | Asyncio worker | Starts immediately and waits 15 minutes between runs by default |

---

## 🚀 Running Locally

### Prerequisites
- Python 3.11+
- MongoDB running on port 27017
- A Google/Firebase service account JSON with Sheets + Drive scopes

### Setup

```bash
# 1. Create virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS/Linux

# 2. Install all dependencies
pip install -r requirements.txt          # unified dev deps
pip install -r scraper/requirements.txt  # scraper-specific
pip install -r backend/requirements.txt  # backend-specific

# 3. Install Playwright browser
playwright install chromium

# 4. Configure environment
cp .env.example .env
# Edit .env — set MONGODB_URL, GOOGLE_SHEET_ID, etc.
```

### Run locally

```bash
# Start the backend API
python -m uvicorn backend.src.main:app --reload --port 8000

# Run scraper once (in a separate terminal)
python scraper/src/main.py --once

# Or run persistent scheduler service locally
cd scraper/src
python scraper/src/main.py

# Or run with Docker Compose (full stack)
docker-compose up --build
```

---

## ⏰ Scheduler

The dedicated worker runs once on startup, then waits for SCRAPE_INTERVAL_MINUTES (default 15) or a queued request. Only run one worker per database. Starting FastAPI alone never starts the scraper. Set SCRAPER_MIN_RECORDS to a useful coverage threshold for your markets. Missing current-day data and low coverage are reported in scraper/outputs/reports and logs.

---

## 🔒 Security Notes

- **Never commit** `.env` or `firebase-service-account.json` to Git.
- Set `INTERNAL_API_SECRET` on both backend and scraper deployments. This protects `/api/internal/*` endpoints from external callers.
- Set `ALLOWED_ORIGINS` on the backend to restrict CORS to your dashboard domain(s).

---

## 🌐 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Liveness probe (Server health check) |
| GET | `/` | API root |
| GET | `/dashboard` | Web dashboard HTML |
| GET | `/api/prices` | Price records (paginated; supports `page`, `page_size`, `category`, `district`, `city`, `commodity`, `date` filters) |
| GET | `/api/prices/latest` | Latest quotes per commodity, district, market, variety and unit, paginated and cached 60 s |
| GET | `/api/districts` | All known districts |
| GET | `/api/districts/stats` | Database coverage statistics |
| GET | `/api/districts/today` | Districts updated today |
| GET | `/api/categories` | All commodity categories |
| GET | `/api/cities` | Markets/cities (optional `district` filter) |
| GET | `/api/markets` | Same as /cities (alias) |
| GET | `/api/scraper/status` | Today's scraper run summary |
| POST | `/api/notifications/token` | Register Expo or FCM token |
| POST | `/api/internal/notify` | [Internal] Trigger push notifications |
| POST | `/api/internal/broadcast` | [Internal] WebSocket broadcast |
| WS | `/ws/prices` | Real-time price update stream |

---

## 🔬 Diagnostic & Utility Scripts (Dev Only)

Diagnostic and utility scripts located in the `diagnostics/` directory for troubleshooting specific components:

| Script | What it checks / does | Run Command |
|---|---|---|
| [check_network.py](diagnostics/check_network.py) | Reachability of vayalagro.com | `.venv/Scripts/python diagnostics/check_network.py` |
| [check_elements.py](diagnostics/check_elements.py) | Dropdowns and buttons on live page | `.venv/Scripts/python diagnostics/check_elements.py` |
| [check_page_structure.py](diagnostics/check_page_structure.py) | Category→district dropdown reactivity | `.venv/Scripts/python diagnostics/check_page_structure.py` |
| [check_detail_page.py](diagnostics/check_detail_page.py) | Price history table extraction | `.venv/Scripts/python diagnostics/check_detail_page.py` |
| [check_sheets.py](diagnostics/check_sheets.py) | Google Sheets connection + write access | `.venv/Scripts/python diagnostics/check_sheets.py` |
| [check_mongodb.py](diagnostics/check_mongodb.py) | Record counts and breakdown by category | `.venv/Scripts/python diagnostics/check_mongodb.py` |
| [diagnose_api.py](diagnostics/diagnose_api.py) | Targeted API probes (unicode-safe) | `.venv/Scripts/python diagnostics/diagnose_api.py` |
| [diagnose_pagination.py](diagnostics/diagnose_pagination.py) | Probing page structure & details | `.venv/Scripts/python diagnostics/diagnose_pagination.py` |
| [verify_item_count.py](diagnostics/verify_item_count.py) | Verifying item counts match source totals | `.venv/Scripts/python diagnostics/verify_item_count.py` |
| [dump_to_sheets.py](diagnostics/dump_to_sheets.py) | Manually sync database records to Google Sheets | `.venv/Scripts/python diagnostics/dump_to_sheets.py` |

---

## 💻 Local Laptop Server & Docker Setup

Your laptop acts as the main local server running the backend API, MongoDB, and background scraper service.

### Quick Start via Batch Script (Windows)

```cmd
run.bat
```
`run.bat` automatically verifies local health, starts the stack via Docker Compose, and checks database connectivity.

### Manual Docker Compose Stack

```bash
# Start all services (MongoDB, Backend, Scraper, Nginx)
docker-compose up -d --build

# Stop all services
docker-compose down
```

### Server Components & Ports

| Service | Port | Access URL | Notes |
|---|---|---|---|
| **Web Dashboard (Nginx)** | 80 | `http://localhost/` | Reverse proxy to backend & static dashboard |
| **Backend API (FastAPI)** | 8000 | `http://localhost:8000/` | Interactive docs at `/docs` |
| **MongoDB** | 27017 | `mongodb://localhost:27017` | Persistent data storage |
| **Scraper** | - | - | Scheduled background service |

### Exposing Local Laptop Server (Optional)

To access your laptop server from public mobile devices or external tools, you can use **Ngrok**:
```bash
ngrok http 8000
```
Update `API_BASE_URL` in your mobile app configuration to point to the generated Ngrok forwarding URL.

---

*Built with curiosity — broken many times — slowly fixed 🛠️*

