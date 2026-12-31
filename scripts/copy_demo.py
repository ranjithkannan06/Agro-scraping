"""Launch a localhost-only HarvestHub demo from a JSON export, never from live MongoDB."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import ExitStack
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".copy-run"
HOST = "127.0.0.1"
MONGO = "mongodb://127.0.0.1:37027"
MARKET = "http://127.0.0.1:18000"
PORTAL = "http://127.0.0.1:18001"
SITE = "http://127.0.0.1:15173"
UI = ROOT / "new_dashboard/frontend"
PORTAL_PY = ROOT / "new_dashboard/backend/.venv/Scripts/python.exe"
BASE_PY = ROOT / ".venv/Scripts/python.exe"


def wait_for(fn, process, name):
    for _ in range(100):
        if process.poll() is not None:
            break
        try:
            if fn():
                return
        except Exception:
            pass
        time.sleep(.3)
    raise RuntimeError(f"{name} failed to start. Check .copy-run/{name}.log")


def get(url):
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2) as r:
        return json.load(r)


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=15)


def serve(kind):
    import uvicorn
    env = os.environ
    if env.get("HARVEST_COPY_ONLY") != "1" or Path.cwd().parent != RUN:
        raise RuntimeError("Not in copy mode")
    if kind == "market":
        sys.path.insert(0, str(ROOT / "backend/src"))
        from main import app, settings
        if (settings.effective_mongodb_url, settings.DATABASE_NAME) != (MONGO, "hh_copy_market"):
            raise RuntimeError("Unexpected market DB")
        from core.firebase import SERVICE_ACCOUNT_PATH
        if SERVICE_ACCOUNT_PATH.exists():
            raise RuntimeError("Firebase must be disabled")
        import services.notification_service as notifications

        async def capture(db, items):
            await db["test_push"].insert_one({"items": items})
        notifications.notify_price_changes = capture
        port = 18000
    else:
        sys.path.insert(0, str(ROOT / "new_dashboard/backend"))
        from app.main import app, settings
        if (settings.MONGODB_URI, settings.DB_NAME, settings.EMAIL_BACKEND,
                settings.MARKET_API_URL) != (MONGO, "hh_copy_portal", "console", MARKET + "/api"):
            raise RuntimeError("Unexpected portal configuration")
        port = 18001

    @app.get("/api/copy-status")
    async def copy_status():
        return {"run": env["COPY_ID"], "service": kind}
    uvicorn.run(app, host=HOST, port=port, access_log=False)


def worker():
    if os.environ.get("HARVEST_COPY_ONLY") != "1" or Path.cwd().parent != RUN:
        raise RuntimeError("Not in copy mode")
    import asyncio
    sys.path.insert(0, str(ROOT / "scraper/src"))
    import main
    import scrapers.vayal_scraper as browser
    cfg = main.PipelineSettings.from_env()
    if (cfg.mongodb_url, cfg.database_name, cfg.source_url, cfg.backend_internal_url,
            cfg.google_sheet_id) != (MONGO, "hh_copy_market", (Path.cwd() / "listing.html").as_uri(), MARKET, ""):
        raise RuntimeError("Unexpected worker configuration")
    main.SCRAPER_PID_FILE = Path.cwd() / "worker.pid"
    browser.VAYAL_CATEGORIES = []  # Fixture has direct links only, no external form.
    asyncio.run(main.run_continuous_loop(interval_minutes=1440))


def start():
    from pymongo import MongoClient
    from pymongo.errors import AutoReconnect
    for port in (37027, 18000, 18001, 15173):
        with socket.socket() as test:
            test.bind((HOST, port))
    binaries = sorted(Path("C:/Program Files/MongoDB/Server").glob("*/bin/mongod.exe"))
    mongod = shutil.which("mongod") or (binaries[-1] if binaries else None)
    if not mongod:
        raise RuntimeError("Install MongoDB Server or add mongod to PATH")
    RUN.mkdir(exist_ok=True)
    session = uuid4().hex
    rows = json.loads((ROOT/"data_backup/market_prices.json").read_text(encoding="utf-8-sig"))
    if not rows:
        raise RuntimeError("Empty export")
    for doc in rows:
        doc.pop("_id", None)
    with ExitStack() as stack:
        wd = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=RUN)))
        env = {k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA",
            "COMSPEC","PATHEXT","HOMEDRIVE","HOMEPATH","PROGRAMFILES","PROGRAMFILES(X86)",
            "NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE","PLAYWRIGHT_BROWSERS_PATH"}}
        env.update(HARVEST_COPY_ONLY="1", COPY_ID=session, PYTHONUTF8="1", PYTHONUNBUFFERED="1",
            HARVEST_PORTAL_PROXY=PORTAL, HARVEST_DEMO_DIR=str(wd), VITE_API_BASE_URL="", VITE_COPY_MODE="1", PORT="18001",
            MONGODB_URL=MONGO, MONGODB_URI=MONGO, DATABASE_NAME="hh_copy_market", DB_NAME="hh_copy_portal",
            JWT_SECRET=secrets.token_hex(48), CSRF_SECRET=secrets.token_hex(48),
            FIELD_ENCRYPTION_KEY=secrets.token_urlsafe(32)+"=", BLIND_INDEX_KEY=secrets.token_urlsafe(32)+"=",
            INTERNAL_API_SECRET=secrets.token_hex(32), AUTOMATION_SECRET=secrets.token_hex(32),
            GOOGLE_CREDENTIALS_FILE=str(wd/"disabled.json"), GOOGLE_SHEET_ID="",
            SUPER_ADMIN_EMAIL="admin@example.com", APP_ENV="development", EMAIL_BACKEND="console",
            COOKIE_SECURE="false", MARKET_API_URL=MARKET+"/api", FRONTEND_URL=SITE,
            BACKEND_INTERNAL_URL=MARKET, SCRAPER_SOURCE_URL=(wd/"listing.html").as_uri(),
            SCRAPER_LOG_ROOT=str(wd/"logs"), SCRAPER_OUTPUT_ROOT=str(wd/"exports"),
            FAILED_PAGES_ROOT=str(wd/"failed"), DISABLE_RAM_THROTTLE="true")
        def launch(name, args, cwd=wd):
            log = stack.enter_context((RUN/(name+".log")).open("wb"))
            proc = subprocess.Popen(args, env=env, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            stack.callback(stop,proc)
            return proc
        dbdir = wd/"mongo"
        dbdir.mkdir()
        mongo = launch("mongo",[mongod,"--dbpath",dbdir,"--port","37027","--bind_ip",HOST,
                                  "--wiredTigerCacheSizeGB","0.25","--quiet"])
        client = stack.enter_context(MongoClient(MONGO, serverSelectionTimeoutMS=600))
        def owned():
            return mongo.poll() is None and client.admin.command("serverStatus")["pid"] == mongo.pid
        wait_for(owned,mongo,"mongo")
        def shutdown():
            if owned():
                try:
                    client.admin.command("shutdown", force=True, timeoutSecs=1)
                except AutoReconnect:
                    pass
                mongo.wait(timeout=25)
        stack.callback(shutdown)
        prices = client.hh_copy_market.market_prices
        prices.insert_many(rows)
        sys.path.insert(0, str(ROOT/"scraper/src"))
        from migrate_prices import KEY_FIELDS, LEGACY_INDEX, migrate
        prices.create_index([(k,1) for k in KEY_FIELDS[:4]],name=LEGACY_INDEX,unique=True)
        migrate(prices, apply=True)
        print("Copied",prices.count_documents({}),"records from JSON into isolated MongoDB.",flush=True)
        (wd/"listing.html").write_text('<select><option>Category</option><option>Vegetables</option></select>'
            '<table><tr><td><a href="vegetable.html">Demo Tomato</a></td><td>Tenkasi</td>'
            '<td>Demo Market</td><td>Price</td><td>Kg</td><td>History</td></tr></table>')
        (wd/"vegetable.html").write_text('<table><tr><th>Date</th><th>Price</th><th>Unit</th><th>Variety</th></tr>'
            '<tr><td>2026-08-06</td><td>30</td><td>Kg</td><td>Local</td></tr></table>')
        processes = []
        for kind, py, url in (("market",BASE_PY,MARKET),("portal",PORTAL_PY,PORTAL)):
            proc = launch(kind,[py,__file__,kind])
            processes.append(proc)
            wait_for(lambda:get(url+"/api/copy-status")=={"service":kind,"run":session},proc,kind)
        vite = launch("site",["node","node_modules/vite/bin/vite.js","--port","15173","--strictPort"],UI)
        wait_for(lambda:get(SITE+"/api/copy-status")=={"service":"portal","run":session},vite,"site")
        scraper = launch("worker",[BASE_PY,__file__,"worker"])
        processes.extend([vite,scraper])
        state = RUN/"session.json"
        state.write_text(json.dumps(dict(session=session,folder=wd.name,automation=env["AUTOMATION_SECRET"])))
        stack.callback(state.unlink,missing_ok=True)
        print("Copy dashboard:",SITE," | Original:",MARKET," | Press Ctrl+C to stop.",flush=True)
        try:
            while not (wd/"stop").exists():
                if any(p.poll() is not None for p in processes) or mongo.poll() is not None:
                    raise RuntimeError("A copy service exited. Inspect .copy-run logs.")
                time.sleep(1)
        except KeyboardInterrupt:
            pass


def current():
    state = json.loads((RUN/"session.json").read_text())
    folder = (RUN/state["folder"]).resolve()
    if folder.parent != RUN or not folder.is_dir():
        raise RuntimeError("Invalid session")
    for base,kind in [(SITE,"portal"),(MARKET,"market"),(PORTAL,"portal")]:
        if get(base+"/api/copy-status") != {"service":kind,"run":state["session"]}:
            raise RuntimeError("Copy service mismatch")
    return folder, state


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv)>1 else "start"
    if action == "test":
        current()
        test_env = {**os.environ, "HARVEST_COPY_ONLY":"1", "PYTHONUTF8":"1",
                    "APP_ENV":"test", "EMAIL_BACKEND":"console", "COOKIE_SECURE":"false"}
        for directory, command in (
            (ROOT, [BASE_PY, "-m", "pytest", "-q", "scraper/tests", "scripts/test_market_backup.py",
                    "scripts/test_mobile_push.py", "scripts/test_sheet_bridge.py"]),
            (ROOT, ["node", "--test", "mobile/market.test.cjs"]),
            (ROOT / "new_dashboard/backend", [PORTAL_PY, "-m", "pytest", "-q"]),
            (ROOT, [BASE_PY, "scripts/test_copy_browser.py"]),
            (ROOT, [BASE_PY, "scripts/test_copy_worker.py"]),
        ):
            current()
            subprocess.run(command, cwd=directory, env=test_env, check=True)
        print("All copy checks passed. Use the accounts command to show this session's demo logins.")
    elif action == "accounts":
        wd, _ = current()
        for kind in ("customer", "admin"):
            path = wd / (kind + "-test.json")
            if path.exists():
                record = json.loads(path.read_text())
                print(kind, record.get("email","admin@example.com"), record["password"])
            else:
                print("Run scripts/test_copy_browser.py to create a temporary", kind, "account.")
    elif action == "start":
        start()
    elif action in ("market","portal"):
        serve(action)
    elif action == "worker":
        worker()
    elif action == "stop":
        (current()[0]/"stop").touch()
    else:
        raise SystemExit("Use start, test, accounts or stop")
