# HarvestHub • copy-only demo

Use PowerShell on the configured Windows laptop. Start in **D:\agri\agri**. Use the dedicated launcher below instead of run.bat, WSL, Docker Compose, or the regular start scripts when testing with a copy.

## Start and view

In the first terminal run

```powershell
Set-Location D:\agri\agri
.\.venv\Scripts\python.exe scripts\copy_demo.py start
```

Keep the terminal open until you want to stop. If the demo is already running, go straight to [the new dashboard](http://127.0.0.1:15173). The launcher refuses to reuse occupied ports. It needs the installed local MongoDB Server executable, both Python virtual environments, Playwright Chromium, Node and the frontend dependencies. Existing data comes from data_backup/market_prices.json.

| Component | Project location | Address |
|---|---|---|
| React portal | new_dashboard/frontend | http://127.0.0.1:15173 |
| Customer and admin API | new_dashboard/backend | http://127.0.0.1:18001/health |
| Price API and original dashboard | backend/src and web_dashboard | http://127.0.0.1:18000 |
| Price API docs | backend/src/api | http://127.0.0.1:18000/docs |
| Local MongoDB copy | .copy-run under a temporary session folder | mongodb://127.0.0.1:37027 |
| Continuous worker | scraper/src | Reads a local HTML listing and detail page |
| Mobile client | mobile | Uses the price API and /ws/prices |
| Serverless Sheets reader | api/index.py | Tested in a short-lived HTTP server with a fake worksheet |

## Test and sign in

In a second PowerShell window run the checks once per fresh demo to create verified accounts. If the tests have already run, only the accounts command is needed.

```powershell
Set-Location D:\agri\agri
.\.venv\Scripts\python.exe scripts\copy_demo.py test
.\.venv\Scripts\python.exe scripts\copy_demo.py accounts
```

The accounts command prints the current test logins locally. Use **Sign in** on the React site. Use only synthetic details. Never reuse a personal password. Repeating the browser tests creates a new test customer. The local portal log receives development verification links. Keep the .copy-run folder private.

1. Open Markets. Select Tenkasi, Pavoorchatram and Tomato. Set both dates to 26 May 2026. Click Find prices to see ₹30 per kg.
2. Sign in as the customer. Open Sales. The test saved a tomato sale of 25 kg at ₹30 per kg. Add 10 kg of onion at ₹32 per kg to see a combined ₹1,070. The browser test takes its screenshot before deleting this second row.
3. Open Profile to edit the village and export a JSON copy of the test account.
4. Sign out and use the administrator login. Open Users. The directory masks personal information. A phone reveal requires a reason and generates an audit entry.
5. For the original dashboard choose 30 July 2026 to see 285 records. Scroll down for more cards.

The test runner checks the HTTP bridge, database, sale workflow, session and admin behavior, scraper queue, updates and deduplication, WebSocket delivery, mobile data retrieval, exports and local Sheets adapter. Screenshots are under .copy-run/screens. The worker uses the synthetic commodity Demo Tomato and alternates the fixture between ₹30 and ₹66.67. It reports partial success because the test uses historical dates and deliberately skips the external Sheets write.

## Individual checks

From the root while the demo is running

```powershell
.\.venv\Scripts\python.exe scripts\test_copy_browser.py
.\.venv\Scripts\python.exe scripts\test_copy_worker.py
node scripts\test_copy_mobile.cjs
npm --prefix new_dashboard/frontend run build
```

To export both native JS bundles offline in a new terminal

```powershell
Set-Location D:\agri\agri\mobile
$env:EXPO_NO_DOTENV='1'
$env:EXPO_OFFLINE='1'
$env:EXPO_NO_TELEMETRY='1'
$env:EXPO_PUBLIC_API_URL='http://127.0.0.1:18000/api'
node node_modules/expo/bin/cli export --platform android --platform ios --output-dir ../.copy-run/mobile --max-workers 2
```

The loopback address is for this computer. For an Android emulator use http://10.0.2.2:18000/api instead. Native installation, push delivery, the remote source website, actual Google Sheets writes, SMTP and Vercel deployment are outside these local tests.

## Stop

```powershell
Set-Location D:\agri\agri
.\.venv\Scripts\python.exe scripts\copy_demo.py stop
```

The launcher checks the session identity, stops its own processes, and removes the temporary DB and test logins. Screenshots and logs remain locally. Start creates a fresh copy. The live database and source JSON are never migrated or overwritten by these commands.
