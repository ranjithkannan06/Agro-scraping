# HarvestHub customer and administrator portal

The React site uses a dedicated FastAPI backend for accounts, profiles, sales, and admin actions. Market queries go through the backend to the main price API over HTTP. No portal requests write to the main market database. The portal database holds user-owned records separately.

## Local setup

1. Start the primary API from the repository root with the main virtual environment using `python -m uvicorn backend.src.main:app --port 8000`. The API can read existing prices without the scraper.
2. Configure `backend/.env` using [the portal template](backend/.env.example). Use a separate DB_NAME, distinct generated signing and encryption keys, and the correct FRONTEND_URL. Keep keys stable between runs. The development console email provider prints verification and reset links locally. Configure SMTP and secure cookies before deployment.
3. Run `scripts/run_backend.bat` from this directory. Its dedicated Python environment includes Argon2. Health is available at http://127.0.0.1:8001/api/v1/health.
4. In `frontend`, run `npm ci` and `npm run dev`. Open http://127.0.0.1:5173. Use the same hostname for emailed links. The Vite proxy forwards /auth, /me, /admin, /prices and /api to the portal API. For production, configure these same reverse proxy routes, serve the built assets, and route verification and password reset links to index.html.
5. Leave VITE_API_BASE_URL empty for the proxy. MARKET_API_URL defaults to http://127.0.0.1:8000/api on the portal backend. Only public price fields cross this bridge. A missing price service produces an unavailable message.

## Screens and behavior

- Public quotes have filters, dates and pagination. Each price retains its reported market date and unit.
- Signed-in users can update a profile, export account data, record and edit sales, and view totals. Market benchmarks are resolved by the server. Multiple simultaneous varieties require a manual quote.
- Account deletion is a scheduled soft deletion with a configurable grace period. It deactivates access and retains stored records.
- Administrators get masked user lists and audited phone reveals. The server enforces role and quota rules.
- The previous foundation screens and design notes are historical. The current entry points are [App.jsx](frontend/src/App.jsx) and [app/main.py](backend/app/main.py).

## Verification

From `backend` use `.venv/Scripts/python.exe -m pytest -q` with a local MongoDB server. Tests use a generated hh_test database. Run `npm run build` inside frontend. From the repository root use `.venv/Scripts/python.exe scripts/check_dashboards.py` with Playwright Chromium installed for intercepted browser smoke checks.
