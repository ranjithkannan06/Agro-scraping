# 🌾 HarvestHub — Agro Price Tracker

> A personal learning project that scrapes agricultural commodity prices from [vayalagro.com](https://vayalagro.com), stores them in MongoDB, and exposes them through a FastAPI backend and a web dashboard.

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
│   └── index.html                  ← Single-page dashboard (served at /dashboard)
│
├── mobile/                         ← React Native (Expo) app [WIP]
│
├── .github/workflows/scrape.yml   ← GitHub Actions: runs scraper 2× per day
├── docker-compose.yml             ← Local development stack
└── .env.example                   ← Environment variable template
```

---

## 🏗️ Architecture

```
                    Users
                      │
                      ▼
          Northflank Backend (FastAPI)
                      │
          ┌───────────┴────────────┐
          ▼                        ▼
     MongoDB Atlas         Firebase Cloud Messaging
          ▲
          │
GitHub Actions (2×/day)
          │
          ▼
 Playwright Scraper
```

| Layer | Technology | Role |
|---|---|---|
| **Users** | Mobile app (React Native) + Web dashboard | Consume prices via REST API and WebSocket |
| **Backend** | FastAPI on Northflank | REST API, WebSocket, push notification dispatch |
| **Database** | MongoDB Atlas | Primary store for all commodity price records |
| **Push** | Firebase Cloud Messaging | Mobile push notifications on new prices |
| **Scraper** | Playwright (headless Chromium) | ETL — scrapes vayalagro.com → MongoDB |
| **Scheduler** | GitHub Actions cron | Triggers scraper at 09:30 IST and 14:30 IST daily |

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
cd backend/src
uvicorn main:app --reload --port 8000

# Run scraper once (in a separate terminal)
cd scraper/src
python main.py --once

# Or run with Docker Compose (full stack)
docker-compose up --build
```

---

## ⏰ Scheduler

The scraper runs **exactly twice per day** via GitHub Actions:

| Trigger | UTC | IST |
|---|---|---|
| Morning run | 04:00 | 09:30 |
| Afternoon run | 09:00 | 14:30 |

A `concurrency` group prevents simultaneous runs. Failed runs are retried by GitHub Actions automatically.

---

## 🔒 Security Notes

- **Never commit** `.env` or `firebase-service-account.json` to Git.
- Set `INTERNAL_API_SECRET` on both backend and scraper deployments. This protects `/api/internal/*` endpoints from external callers.
- Set `ALLOWED_ORIGINS` on the backend to restrict CORS to your dashboard domain(s).

---

## 🌐 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Liveness probe (Northflank health check) |
| GET | `/` | API root |
| GET | `/dashboard` | Web dashboard HTML |
| GET | `/api/prices` | Price records (paginated; supports `page`, `page_size`, `category`, `district`, `city`, `commodity`, `date` filters) |
| GET | `/api/prices/latest` | Latest price per (commodity, market) pair — cached 30 min |
| GET | `/api/districts` | All known districts |
| GET | `/api/districts/stats` | Database coverage statistics |
| GET | `/api/districts/today` | Districts updated today |
| GET | `/api/categories` | All commodity categories |
| GET | `/api/cities` | Markets/cities (optional `district` filter) |
| GET | `/api/markets` | Same as /cities (alias) |
| GET | `/api/scraper/status` | Today's scraper run summary |
| POST | `/api/notifications/token` | Register FCM device token |
| POST | `/api/internal/notify` | [Internal] Trigger push notifications |
| POST | `/api/internal/broadcast` | [Internal] WebSocket broadcast |
| WS | `/ws/prices` | Real-time price update stream |

---

## 🔬 Diagnostic & Utility Scripts (Dev Only)

Diagnostic and utility scripts located in the `diagnostics/` directory for troubleshooting specific components:

| Script | What it checks / does | Run Command |
|---|---|---|
| [check_network.py](file:///d:/agri/agri/diagnostics/check_network.py) | Reachability of vayalagro.com | `.venv/Scripts/python diagnostics/check_network.py` |
| [check_elements.py](file:///d:/agri/agri/diagnostics/check_elements.py) | Dropdowns and buttons on live page | `.venv/Scripts/python diagnostics/check_elements.py` |
| [check_page_structure.py](file:///d:/agri/agri/diagnostics/check_page_structure.py) | Category→district dropdown reactivity | `.venv/Scripts/python diagnostics/check_page_structure.py` |
| [check_detail_page.py](file:///d:/agri/agri/diagnostics/check_detail_page.py) | Price history table extraction | `.venv/Scripts/python diagnostics/check_detail_page.py` |
| [check_sheets.py](file:///d:/agri/agri/diagnostics/check_sheets.py) | Google Sheets connection + write access | `.venv/Scripts/python diagnostics/check_sheets.py` |
| [check_mongodb.py](file:///d:/agri/agri/diagnostics/check_mongodb.py) | Record counts and breakdown by category | `.venv/Scripts/python diagnostics/check_mongodb.py` |
| [diagnose_api.py](file:///d:/agri/agri/diagnostics/diagnose_api.py) | Targeted API probes (unicode-safe) | `.venv/Scripts/python diagnostics/diagnose_api.py` |
| [diagnose_pagination.py](file:///d:/agri/agri/diagnostics/diagnose_pagination.py) | Probing page structure & details | `.venv/Scripts/python diagnostics/diagnose_pagination.py` |
| [verify_item_count.py](file:///d:/agri/agri/diagnostics/verify_item_count.py) | Verifying item counts match source totals | `.venv/Scripts/python diagnostics/verify_item_count.py` |
| [dump_to_sheets.py](file:///d:/agri/agri/diagnostics/dump_to_sheets.py) | Manually sync database records to Google Sheets | `.venv/Scripts/python diagnostics/dump_to_sheets.py` |

---

## 🐳 Northflank Deployment

### Services to create

| Northflank resource | Image source | Notes |
|---|---|---|
| **Backend** (service) | `backend/Dockerfile` | Start command baked in (`uvicorn`); expose port 8000; set health check path to `/health` |
| **Scraper** (cron job) | `scraper/Dockerfile` | Run as a **cron job**, not a persistent service. Schedule via Northflank cron (e.g. `0 4,9 * * *` UTC). The container exits with code 0 on success. |
| **MongoDB** | Northflank managed MongoDB addon | Provides `MONGODB_URL` automatically via the addon's connection secrets |

### Environment Variables

Create a **secret group** in Northflank and link it to both the Backend service and the Scraper cron job.

#### MongoDB connection — from the Northflank MongoDB addon

These values are auto-generated when you add a MongoDB addon. Copy them from the addon's **Connection details** tab.

| Variable | Required by | Source |
|---|---|---|
| `MONGODB_URL` | Backend ✅ · Scraper ✅ | MongoDB addon → **Connection string** (e.g. `mongodb://user:pass@host:port/dbname`) |

> [!IMPORTANT]
> Use the **internal** connection string (not the public one) so backend and scraper talk to MongoDB over Northflank's private network.

#### Application config — set manually in the secret group

| Variable | Required by | Value / Notes |
|---|---|---|
| `DATABASE_NAME` | Backend ✅ · Scraper ✅ | e.g. `harvesthub`. Must match across both services. |
| `INTERNAL_API_SECRET` | Backend ✅ · Scraper ✅ | Any strong random string. Scraper sends this header when calling `/api/internal/*` on the backend. Keep identical on both. |
| `ALLOWED_ORIGINS` | Backend ✅ only | Comma-separated list of allowed CORS origins, e.g. `https://your-app.northflank.app,https://yourdomain.com`. Defaults to `*` if unset (open — not recommended for production). |
| `BACKEND_INTERNAL_URL` | Scraper ✅ only | Internal URL of the backend service, e.g. `http://backend:8000`. Used by the scraper to call `/api/internal/notify` after each run. |

#### Optional variables

| Variable | Required by | Value / Notes |
|---|---|---|
| `GOOGLE_SHEET_ID` | Scraper | Google Sheets ID to sync price data to. Leave unset to skip Sheets export. |
| `GOOGLE_CREDENTIALS_FILE` | Scraper | Path inside the container to the service account JSON. Inject via Northflank **secret file** at `/app/firebase-service-account.json` and set this to that path. |
| `FIREBASE_CREDENTIALS_PATH` | Backend | Same secret file path for Firebase Admin SDK (push notifications). Inject via Northflank secret file. |

### Health check

Configure the Northflank health check to probe:
```
GET /health   port 8000
```

### Scraper cron schedule

In Northflank, create the scraper as a **cron job** resource (not a service). Set the cron expression to:
```
0 4,9 * * *
```
This runs at 04:00 UTC (09:30 IST) and 09:00 UTC (14:30 IST).

> [!NOTE]
> `restart: "no"` in `docker-compose.yml` is only for local development correctness (the scraper is a one-shot job). Northflank's cron retry/restart behavior is configured separately in the cron job settings in the Northflank dashboard — it is **not** controlled by the compose file.

---

*Built with curiosity — broken many times — slowly fixed 🛠️*
