"""
Vercel Serverless Function: Read market price data directly from Google Sheets.
This is the Sheets → Dashboard bridge — no MongoDB required on Vercel.
"""
import json
from datetime import date as market_date, datetime, timezone, timedelta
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
    sheet_id = os.environ["GOOGLE_SHEET_ID"]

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
    """Sheets stores numeric rupees. Preserve fractions and reject malformed values."""
    text = str(val).strip()
    if len(text) > 24 or not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?", text):
        return None
    number = text.replace(",", "")
    return float(number) if "." in number else int(number)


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

        price_modal = _parse_price(g("modal_price") or g("min_price"))
        if price_modal is None:
            continue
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
            "unit":           g("unit") or "Kg",
            "variety":        g("variety"),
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
        key = tuple(r.get(k, "") for k in ("commodity_name", "market_name", "district", "variety", "unit"))
        if key not in seen or r["date_scraped"] > seen[key]["date_scraped"]:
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

    if page < 1:
        raise ValueError("Invalid page")
    exact = params.get("exact", ["false"])[0].lower() in ("true", "1")
    filtered = list(records)
    for arg, key in (("category","category"), ("city","market_name"), ("district","district"),
                     ("commodity","commodity_name"), ("variety","variety"), ("unit","unit")):
        if arg in params:
            value = params[arg][0].strip().casefold()
            if exact or arg in ("category","variety","unit"):
                filtered = [r for r in filtered if r.get(key, "").casefold() == value]
            else:
                filtered = [r for r in filtered if value in r.get(key, "").casefold()]
    if date:
        date = market_date.fromisoformat(date).isoformat()
        if allow_fallback:
            date = max((r["date_scraped"] for r in filtered if r["date_scraped"] <= date), default=None)
        filtered = [r for r in filtered if date and r["date_scraped"] == date]
    for arg in ("date_from", "date_to"):
        if arg in params:
            bound = market_date.fromisoformat(params[arg][0]).isoformat()
            filtered = [r for r in filtered if (r["date_scraped"] >= bound if arg == "date_from"
                                                else r["date_scraped"] <= bound)]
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
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    districts = {_clean_district_name(r["district"]) for r in records
                 if r.get("district") and (not today_only or r.get("date_scraped") == today)}
    return sorted(d for d in districts if d)



def handle_markets(records, district=None):
    """Return sorted list of unique markets, optionally filtered by district."""
    if district:
        dist_clean = re.sub(r'(?i)\s+city$', '', district.strip()).lower()
        matched = set()
        for r in records:
            r_dist = _clean_district_name(r.get("district", "")).lower()
            r_mkt = r.get("market_name", "")
            if dist_clean == (r_dist or _clean_district_name(r_mkt).lower()):
                if r_mkt:
                    matched.add(_clean_market_name(r_mkt))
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
        # Only the FastAPI service has a queue and a worker.
        self._json(405, {"status": "error", "detail": "Read-only Sheets API. Queue sync on the main price API."})

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/")
        params = parse_qs(parsed.query, keep_blank_values=True)
        force  = params.get("refresh", [""])[0].lower() in ("1", "true")

        try:
            records, cached = _get_records(force=force)
        except Exception as exc:
            self._json(500, {"status": "error", "detail": "Data retrieval failed."})
            return


        # ---- Route dispatch ----
        if path == "/api/prices/latest":
            data = handle_prices_latest(records)
            try:
                page = max(1, int(params.get("page", ["1"])[0]))
                size = max(1, min(500, int(params.get("page_size", ["500"])[0])))
            except ValueError:
                return self._json(422, {"detail": "Invalid pagination"})
            rows = data[(page-1)*size:page*size]
            self._json(200, {"status": "success", "cached": cached, "page": page,
                             "page_size": size, "total": len(data), "has_more": page*size < len(data),
                             "count": len(rows), "data": rows})

        elif path == "/api/prices":
            try:
                data, total = handle_prices(records, params)
                page = int(params.get("page", ["1"])[0])
                size = max(1, min(500, int(params.get("page_size", ["100"])[0])))
            except ValueError:
                return self._json(422, {"detail": "Invalid date or pagination"})
            self._json(200, {"status": "success", "page": page, "page_size": size,
                             "effective_date": data[0]["date_scraped"] if data and "date" in params else None,
                             "has_more": page * size < total,
                             "count": len(data), "total": total, "data": data})

        elif path == "/api/commodities":
            self._json(200, {"status": "success", "data": sorted({r["commodity_name"] for r in records})})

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
