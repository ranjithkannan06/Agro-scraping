# 🌾 HarvestHub (Agro-Scraping) Architecture & System Flow Guide

This document explains the complete end-to-end architecture, data pipeline, storage layers, and deployment bridges for the HarvestHub Mandi Price Board application.

---

## 🏛️ High-Level System Architecture

```
                                  ┌───────────────────────────┐
                                  │   Vayal Agro Source Web   │
                                  │   (vayalagro.com)         │
                                  └─────────────┬─────────────┘
                                                │
                                                ▼  (Playwright Async Scraper)
                                  ┌───────────────────────────┐
                                  │   ETL Scraper Pipeline    │
                                  │   (scraper/src/main.py)   │
                                  └──────┬─────────────┬──────┘
                                         │             │
                    ┌────────────────────┘             └────────────────────┐
                    ▼                                                       ▼
       ┌──────────────────────────┐                               ┌──────────────────────────┐
       │   MongoDB Storage Layer  │                               │   Google Sheets Storage  │
       │   (mongodb://127.0.0.1)  │                               │   (Google Sheets API v4) │
       └────────────┬─────────────┘                               └────────────┬─────────────┘
                    │                                                          │
                    ▼  (FastAPI REST & WebSockets)                             ▼  (Service Account)
       ┌──────────────────────────┐                               ┌──────────────────────────┐
       │   Local Backend API      │                               │   Vercel Cloud Bridge    │
       │   (http://localhost)     │                               │   (api/index.py)         │
       └────────────┬─────────────┘                               └────────────┬─────────────┘
                    │                                                          │
                    ▼                                                          ▼
       ┌──────────────────────────┐                               ┌──────────────────────────┐
       │   Local Web Dashboard    │                               │   Vercel Web Dashboard   │
       │   (http://localhost:8000)│                               │   (harvesthubb.vercel.app)│
       └──────────────────────────┘                               └──────────────────────────┘
```

---

## 🔄 Step-by-Step Data Flow Breakdown

### 1. Data Collection Phase (`scraper/src/scrapers/vayal_scraper.py`)
- **Trigger**: Runs automatically twice daily or on-demand via `python scraper/src/main.py --force`.
- **Mechanism**:
  1. Opens headless Chromium browser tabs via **Playwright**.
  2. Navigates to `https://vayalagro.com/market-price`.
  3. Waits for AJAX Category dropdown options to populate.
  4. Traverses market links and extracts: `date_scraped`, `category`, `commodity_name`, `market_name`, `district`, `min_price`, `max_price`, `modal_price`, `unit`, `source_url`.

---

### 2. ETL Processing & Data Normalization (`scraper/src/transformer/` & `validator/`)
- **Validation**: Ensures mandatory fields (commodity, market, price) are clean numbers.
- **Normalization**: Standardizes Tamil Nadu district names, commodity categories, and units (Kg, Quintal).
- **Deduplication**: Checks existing database records to prevent inserting duplicate entries for the same date, commodity, and market.

---

### 3. Dual Storage Synchronization

#### A. Local Storage: MongoDB (`harvesthub.market_prices`)
- Stores full historical market records.
- Enables indexed queries on `date_scraped`, `district`, `category`, and `commodity_name`.

#### B. Cloud Storage: Google Sheets (`1hDprDhojdV0ZNjqWA4EXuFA64Ix13UEqBYs59ThpzVM`)
- Appends new records into Google Sheets using Google OAuth2 Service Account credentials (`firebase-service-account.json`).
- Acts as a cloud database for remote deployments.

---

### 4. API & Dashboard Serving

#### A. Local Server (`http://localhost`)
- **Backend**: FastAPI (`backend/src/main.py`) reads directly from local MongoDB.
- **Webserver**: Nginx reverse proxy routes requests:
  - `/` -> Static HTML Dashboard (`web_dashboard/index.html`)
  - `/api/*` -> FastAPI backend on `http://backend:8000/api/`
  - `/ws/*` -> Real-time WebSocket connection for live price broadcasts.

#### B. Vercel Cloud Server (`https://harvesthubb.vercel.app`)
- **Cloud Bridge**: Vercel Serverless Function (`api/index.py`) connects directly to **Google Sheets**.
- **Caching**: Caches sheet rows in memory for 5 minutes for responses under 50ms.
- **Rewrites**: `vercel.json` routes `/api/*` to the serverless function and `/` to `web_dashboard/index.html`.

---

## 🛠️ Key Components & File Directory

| File / Path | Purpose |
|---|---|
| 📄 `scraper/src/main.py` | Main ETL pipeline runner and scheduler entry point |
| 📄 `scraper/src/scrapers/vayal_scraper.py` | Playwright web scraper for Vayal Agro |
| 📄 `scraper/src/sheets/google_sheets.py` | Google Sheets synchronizer using `gspread` |
| 📄 `backend/src/api/routes.py` | FastAPI REST API endpoints (`/prices`, `/districts`, `/categories`) |
| 📄 `api/index.py` | Vercel Cloud Serverless bridge reading from Google Sheets |
| 📄 `web_dashboard/index.html` | Dynamic HTML5 frontend dashboard with multi-language (EN/TA) support |
| 📄 `vercel.json` | Vercel deployment routing and configuration |
| 📄 `run.bat` | One-click local Docker environment launcher |

---

## 🚀 Common Operations Commands

```powershell
# 1. Start local Docker server environment
.\run.bat

# 2. Run scraper on-demand to fetch today's fresh prices
.venv\Scripts\python.exe scraper\src\main.py --force --once

# 3. Deploy updates to Vercel production
npx vercel --prod --yes
```
