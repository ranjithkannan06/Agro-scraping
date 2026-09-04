"""
Vercel Serverless Function: Read market price data directly from Google Sheets.
This is the Sheets → Dashboard bridge — no MongoDB required on Vercel.
"""
import json
import os
import re
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# --------------------------------------------------------------------------
# Google Sheets reader using service account credentials
# --------------------------------------------------------------------------

def _get_worksheet():
    """Connect to Google Sheets and return the first worksheet."""
    import gspread
    from google.oauth2.service_account import Credentials

    # Credentials from environment variable (set in Vercel dashboard)
    sa_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "1hDprDhojdV0ZNjqWA4EXuFA64Ix13UEqBYs59ThpzVM")

    if not sa_json:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON env var not set")

    creds_dict = json.loads(sa_json)
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    credentials = Credentials.from_service_account_info(creds_dict, scopes=scopes)
    client = gspread.authorize(credentials)
    return client.open_by_key(sheet_id).sheet1


def _parse_price(val):
    """Convert a price string like '120' or '' to int or None."""
    if not val:
        return None
    try:
        return int(float(str(val).strip()))
    except (ValueError, TypeError):
        return None


def _sheet_rows_to_records(rows):
    """Convert sheet rows [header + data] to list of dicts."""
    if not rows or len(rows) < 2:
        return []

    header = rows[0]
    col = {h.strip().lower().replace(" ", "_"): i for i, h in enumerate(header)}

    records = []
    for row in rows[1:]:
        def g(key, default=""):
            idx = col.get(key)
            return row[idx].strip() if idx is not None and idx < len(row) else default

        price_modal = _parse_price(g("modal_price")) or _parse_price(g("min_price")) or 0
        records.append({
            "date_scraped":   g("date_scraped"),
            "scraped_at":     g("date_scraped") + "T00:00:00",  # ISO format for dashboard
            "category":       g("category"),
            "commodity_name": g("commodity_name") or g("commodity_na"),
            "market_name":    g("market_name"),
            "district":       g("district") or g("market_name"),  # fallback to market if district missing
            "price":          price_modal,
            "price_min":      _parse_price(g("min_price")),
            "price_max":      _parse_price(g("max_price")),
            "price_modal":    price_modal,
            "unit":           g("unit", "Kg"),
            "source_url":     g("source_url"),
        })
    return records


# --------------------------------------------------------------------------
# Simple in-process cache (persists across warm invocations on Vercel)
# --------------------------------------------------------------------------
_cache = {"records": None, "ts": 0}
_CACHE_TTL = 300  # 5 minutes


def _get_records(force=False):
    import time
    now = time.monotonic()
    if not force and _cache["records"] is not None and (now - _cache["ts"]) < _CACHE_TTL:
        return _cache["records"], True  # (records, cached)
    ws = _get_worksheet()
    rows = ws.get_all_values()
    records = _sheet_rows_to_records(rows)
    _cache["records"] = records
    _cache["ts"] = now
    return records, False


# --------------------------------------------------------------------------
# Route handlers
# --------------------------------------------------------------------------

def handle_prices_latest(records):
    """Return the most recent record per (commodity, market) pair."""
    seen = {}
    for r in records:
        key = (r["commodity_name"], r["market_name"])
        if key not in seen:
            seen[key] = r
    return sorted(seen.values(), key=lambda x: x.get("date_scraped", ""), reverse=True)


def handle_prices(records, params):
    """Return filtered + paginated records."""
    category = params.get("category", [None])[0]
    district  = params.get("district",  [None])[0]
    city      = params.get("city",      [None])[0]
    commodity = params.get("commodity", [None])[0]
    date      = params.get("date",      [None])[0]
    page      = int(params.get("page",      ["1"])[0])
    page_size = int(params.get("page_size", ["100"])[0])
    page_size = max(1, min(page_size, 500))

    allow_fallback = params.get("latest_fallback", ["false"])[0].lower() in ("1", "true")

    filtered = records
    if category:
        filtered = [r for r in filtered if r["category"].lower() == category.lower()]
    if city:
        city_clean = re.sub(r'(?i)\s+city$', '', city.strip())
        pat_city = re.compile(re.escape(city_clean), re.IGNORECASE)
        filtered = [r for r in filtered if pat_city.search(r["market_name"]) or pat_city.search(r["district"])]
    if district:
        dist_clean = re.sub(r'(?i)\s+city$', '', district.strip())
        pat_dist = re.compile(re.escape(dist_clean), re.IGNORECASE)
        filtered = [r for r in filtered if pat_dist.search(r["district"]) or pat_dist.search(r["market_name"])]
    if commodity:
        pat_comm = re.compile(re.escape(commodity), re.IGNORECASE)
        filtered = [r for r in filtered if pat_comm.search(r["commodity_name"])]
    if date:
        date_filtered = [r for r in filtered if r["date_scraped"] == date]
        if date_filtered:
            filtered = date_filtered
        elif allow_fallback:
            latest_d = max((r.get("date_scraped", "") for r in filtered if r.get("date_scraped")), default=None)
            if latest_d:
                filtered = [r for r in filtered if r["date_scraped"] == latest_d]
        else:
            filtered = []

    filtered.sort(key=lambda x: x.get("date_scraped", ""), reverse=True)
    start = (page - 1) * page_size
    page_data = filtered[start: start + page_size]
    return page_data, len(filtered)



def _clean_district_name(d: str) -> str:
    if not d:
        return ""
    cleaned = " ".join(word.capitalize() for word in str(d).strip().split())
    return re.sub(r'(?i)\s+city$', '', cleaned).strip()


def _clean_market_name(m: str) -> str:
    if not m:
        return ""
    return " ".join(word.capitalize() for word in str(m).strip().split())


def handle_districts(records, today_only=False):
    """Return sorted list of unique normalized districts."""
    if today_only and records:
        latest_date = max((r.get("date_scraped", "") for r in records if r.get("date_scraped")), default=None)
        if latest_date:
            districts = {_clean_district_name(r["district"]) for r in records if r.get("date_scraped") == latest_date and r.get("district")}
        else:
            districts = {_clean_district_name(r["district"]) for r in records if r.get("district")}
    else:
        districts = {_clean_district_name(r["district"]) for r in records if r.get("district")}
    return sorted(d for d in districts if d)



def handle_markets(records, district=None):
    """Return sorted list of unique markets, optionally filtered by district."""
    if district:
        dist_clean = re.sub(r'(?i)\s+city$', '', district.strip()).lower()
        matched = set()
        for r in records:
            r_dist = _clean_district_name(r.get("district", "")).lower()
            r_mkt = r.get("market_name", "")
            r_mkt_lower = r_mkt.lower()
            if dist_clean in r_dist or dist_clean in r_mkt_lower:
                if r_mkt:
                    matched.add(_clean_market_name(r_mkt))
        if matched:
            return sorted(matched)
    markets = {_clean_market_name(r["market_name"]) for r in records if r.get("market_name")}
    return sorted(m for m in markets if m)



def handle_categories(records):
    """Return sorted list of unique categories."""
    return sorted({r["category"].strip().title() for r in records if r.get("category")})


def handle_districts_stats(records):
    """Return coverage statistics for the dashboard modal."""
    districts = sorted({_clean_district_name(r["district"]) for r in records if r.get("district")})
    districts = [d for d in districts if d]
    last_updated = max((r.get("date_scraped", "") for r in records if r.get("date_scraped")), default=None)
    if last_updated and len(last_updated) == 10:
        last_updated += "T00:00:00"
    return {
        "status": "Live" if len(records) > 0 else "Empty",
        "count": len(districts),
        "districts": districts,
        "total_records": len(records),
        "last_updated": last_updated,
    }



# --------------------------------------------------------------------------
# Vercel handler entrypoint
# --------------------------------------------------------------------------

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path == "/api/sync/trigger":
            auth_secret = os.getenv("AUTOMATION_SECRET")
            if not auth_secret:
                self._json(403, {"status": "error", "detail": "Automation sync is disabled."})
                return
            provided = self.headers.get("X-Automation-Secret") or ""
            if not provided and self.headers.get("Authorization", "").startswith("Bearer "):
                provided = self.headers.get("Authorization", "")[7:]
                
            if provided != auth_secret:
                self._json(401, {"status": "error", "detail": "Unauthorized. Valid automation secret required."})
                return
            self._json(200, {"status": "success", "message": "Automation sync signal received."})
            return
        self._json(405, {"status": "error", "detail": "Method Not Allowed"})

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)
        force  = params.get("refresh", [""])[0].lower() in ("1", "true")

        try:
            records, cached = _get_records(force=force)
        except Exception as exc:
            self._json(500, {"status": "error", "detail": "Data retrieval failed."})
            return


        # ---- Route dispatch ----
        if path == "/api/prices/latest":
            data = handle_prices_latest(records)
            self._json(200, {"status": "success", "cached": cached,
                             "count": len(data), "data": data})

        elif path == "/api/prices":
            data, total = handle_prices(records, params)
            if not data:
                self._json(404, {"status": "error",
                                 "detail": "No price records found matching the requested filters."})
                return
            page = int(params.get("page", ["1"])[0])
            self._json(200, {"status": "success", "page": page,
                             "count": len(data), "total": total, "data": data})

        elif path == "/api/districts/stats":
            data = handle_districts_stats(records)
            self._json(200, data)

        elif path == "/api/districts/today":
            data = handle_districts(records, today_only=True)
            self._json(200, {"status": "success", "count": len(data), "data": data})

        elif path == "/api/districts":
            data = handle_districts(records)
            self._json(200, {"status": "success", "count": len(data), "data": data})

        elif path == "/api/markets":
            district = params.get("district", [None])[0]
            data = handle_markets(records, district=district)
            self._json(200, {"status": "success", "count": len(data), "data": data})


        elif path == "/api/categories":
            data = handle_categories(records)
            self._json(200, {"status": "success", "count": len(data), "data": data})


        elif path in ("/api/health", "/api"):
            self._json(200, {"status": "ok", "source": "google_sheets",
                             "total_records": len(records), "cached": cached})

        else:
            self._json(404, {"status": "error", "detail": f"Unknown route: {path}"})

    def _json(self, code, body):
        payload = json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        allowed_origin = os.getenv("ALLOWED_ORIGIN", "*")
        self.send_header("Access-Control-Allow-Origin", allowed_origin)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass  # suppress request logs
