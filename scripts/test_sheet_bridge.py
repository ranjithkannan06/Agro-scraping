"""Round-trip the Google Sheets row format through the actual serverless HTTP handler."""
from datetime import datetime
import importlib.util
from http.server import HTTPServer
from pathlib import Path
import sys
from threading import Thread
from unittest.mock import Mock

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scraper/src'))
from models.commodity import CommodityRecord
from sheets.google_sheets import GoogleSheetsSynchronizer


def test_sheet_bridge():
    spec = importlib.util.spec_from_file_location("sheet_bridge", ROOT / "api/index.py")
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    rows = [GoogleSheetsSynchronizer.headers]
    for variety in ("Hybrid", "Local"):
        record = CommodityRecord("Tomato", "Vegetables", "Tenkasi", "Demo Market", variety,
                                 None, None, 66.67, "2026-08-06", "", datetime(2026, 8, 6))
        rows.append(GoogleSheetsSynchronizer._to_row(record))
    sheet = Mock()
    sheet.get_all_values.return_value = rows
    bridge._get_worksheet = Mock(return_value=sheet)
    with HTTPServer(("127.0.0.1", 0), bridge.handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}",trust_env=False) as client:
                data = client.get('/api/prices/latest?page_size=1').json()
                assert data['total'] == 2 and data['has_more']
                assert data['data'][0]['price'] == 66.67
                assert client.get('/api/prices/latest?page_size=1&page=2').json()['data'][0]['variety']=='Local'
                fallback = client.get('/api/prices?date=2026-08-07&latest_fallback=true').json()
                assert fallback['effective_date']=='2026-08-06'
                assert client.post('/api/sync/trigger').status_code == 405
                sheet.get_all_values.assert_called_once()
        finally:
            server.shutdown()
            thread.join()

