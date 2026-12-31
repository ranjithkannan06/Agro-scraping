# HarvestHub price API

FastAPI serves the original dashboard at / and /dashboard. The base API path is /api. In development, /docs shows request schemas. The Vercel function implements public reads from a cached Google Sheet. It does not host the worker, push delivery or WebSocket service.

## Price queries

GET /api/prices supports category, commodity, city (market), district, variety, unit and either date or inclusive date_from and date_to. Use exact=true to match selected names precisely. Dates represent Indian market days in YYYY-MM-DD format.

The default page size is 100, with a maximum of 500. Start at page=1. Read data until has_more is false. The count field describes the current page and total describes all matching rows. Empty pages are successful. Results are ordered by descending date with a stable tie breaker. A multi-page read is not a snapshot while the source changes.

GET /api/prices?date=2026-08-09&latest_fallback=true returns only the most recent matching day on or before that date. The effective_date field gives the actual day or null for no matches. Without fallback, a missing date returns no prices.

GET /api/prices/latest groups by commodity, district, market, variety and unit. It uses the same page fields with a default size of 500. MongoDB results are cached for 60 seconds and invalidated by worker events. Vercel caches source rows for five minutes.

GET /api/commodities, /api/districts, /api/markets and /api/categories supply filter choices. GET /api/districts/today counts only the current Indian market day by default. GET /api/districts/stats supplies database coverage.

## Worker operations

POST /api/sync/trigger requires a separate AUTOMATION_SECRET in the X-Automation-Secret header or as a bearer token. A 202 response acknowledges a queued request. The continuous worker checks MongoDB during idle time. Repeated requests share one pending entry. A request arriving during collection can trigger one additional pass. Failed jobs wait for the next scheduled retry. GET /api/scraper/status reports today's data coverage. Inspect the scraper logs and analytics report for run results.

POST /api/notifications/token accepts a device token. The worker sends confirmed changes to /api/internal/notify and /api/internal/broadcast with the configured INTERNAL_API_SECRET. The WebSocket path is /ws/prices.

## Portal

The [portal API](new_dashboard/README.md) on port 8001 has its own authentication, sales, profile and administrator routes. It reads public prices through MARKET_API_URL. It never needs the scraper's internal token.
