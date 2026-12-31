"""Incremental Google Sheets synchronization for new and changed records."""

import logging
import re
import time
from pathlib import Path
from typing import Iterable, List

import gspread
from google.oauth2.service_account import Credentials

from config.constants import PROJECT_ROOT
from models.commodity import CommodityRecord
from transformer.cleaner import parse_date


class GoogleSheetsSynchronizer:
    """Append new rows and update changed rows without clearing the sheet."""

    headers = [
        "Date Scraped",
        "Category",
        "Commodity Name",
        "Market Name",
        "Modal Price",
        "Unit",
        "Source URL",
        "District",
        "Variety",
    ]

    def __init__(self, sheet_id: str | None, credentials_file: str, logger: logging.Logger):
        self.sheet_id = sheet_id
        self.credentials_file = credentials_file
        self.logger = logger
        self.worksheet = None

    def connect(self, retries: int = 3) -> None:
        if not self.sheet_id:
            self.logger.warning("GOOGLE_SHEET_ID is not set; Sheets sync skipped.")
            return

        credentials_path = self._resolve_credentials()
        if not credentials_path:
            self.logger.warning("Google credentials file was not found; Sheets sync skipped.")
            return

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        
        for attempt in range(1, retries + 1):
            try:
                credentials = Credentials.from_service_account_file(str(credentials_path), scopes=scopes)
                client = gspread.authorize(credentials)
                self.worksheet = client.open_by_key(self.sheet_id).sheet1
                if not self.worksheet.row_values(1):
                    self.worksheet.append_row(self.headers)
                return
            except Exception as exc:
                self.logger.warning("Google Sheets connection attempt %d/%d failed: %s", attempt, retries, exc)
                if attempt < retries:
                    time.sleep(2 * attempt)
                else:
                    self.logger.error("Failed to connect to Google Sheets after %d attempts.", retries)
                    self.worksheet = None

    def sync(self, records: Iterable[CommodityRecord], retries: int = 3) -> dict:
        batch = list({r.key: r for r in records}.values())
        if not batch:
            return {"status": "SKIPPED", "appended": 0, "updated": 0}
        
        for attempt in range(1, retries + 1):
            try:
                if self.worksheet is None:
                    self.connect()
                if self.worksheet is None:
                    return {"status": "SKIPPED", "appended": 0, "updated": 0}

                existing_rows = self.worksheet.get_all_values()
                if not existing_rows:
                    self.worksheet.append_row(self.headers)
                    existing_rows = [self.headers]

                header = existing_rows[0]
                if len(header) > 8 and header[8] and header[8].strip().casefold() != "variety":
                    raise ValueError("Column I is already in use. Reserve it for Variety before syncing.")
                if len(header) < 9 or not header[8]:
                    if any(len(row) > 8 and row[8] for row in existing_rows[1:]):
                        raise ValueError("Column I contains data without a Variety header.")
                    self.worksheet.update_cell(1, 9, "Variety")

                def _clean_k(val: str) -> str:
                    if not val:
                        return ""
                    cleaned = " ".join(word.capitalize() for word in str(val).strip().split())
                    return re.sub(r'(?i)\s+city$', '', cleaned).strip().lower()

                def _clean_m_k(val: str) -> str:
                    if not val:
                        return ""
                    return str(val).strip().lower()

                row_by_key = {}
                for row_number, row in enumerate(existing_rows[1:], start=2):
                    if len(row) >= 4:
                        c_name = _clean_m_k(row[2])
                        d_name = _clean_k(row[7] if len(row) > 7 else row[3])
                        m_name = _clean_m_k(row[3])
                        d_date = parse_date(row[0]) or str(row[0]).strip()
                        variety = _clean_m_k(row[8]) if len(row) > 8 else ""
                        unit = row[5].strip() if len(row) > 5 and row[5] else "Kg"
                        key = (c_name, d_name, m_name, d_date, variety, unit)
                        row_by_key[key] = (row_number, row)

                appends: List[List[str]] = []
                update_batch: List[dict] = []
                for record in sorted(batch, key=lambda r: (r.date, r.commodity, r.district), reverse=True):
                    row = self._to_row(record)
                    rec_key = (_clean_m_k(record.commodity), _clean_k(record.district), _clean_m_k(record.market), str(record.date).strip(),
                               _clean_m_k(record.variety), record.unit)
                    current = row_by_key.get(rec_key)
                    if current is None:
                        appends.append(row)
                    elif (current[1][:9] + [""] * 9)[:9] != row:
                        update_batch.append({
                            "range": f"A{current[0]}:I{current[0]}",
                            "values": [row],
                        })

                self.logger.info("[SYNC] Google Sheets sync started (%d records)...", len(batch))
                if update_batch:
                    self.worksheet.batch_update(update_batch, value_input_option="RAW")

                if appends:
                    self.worksheet.append_rows(appends, value_input_option="RAW", table_range="A1:I1")
                    self._format_sheet()
                return {"status": "SUCCESS", "appended": len(appends), "updated": len(update_batch)}

            except Exception as exc:
                self.logger.warning("[SYNC] Google Sheets sync attempt %d/%d failed: %s", attempt, retries, exc)
                self.worksheet = None  # Reset connection for retry
                if attempt < retries:
                    time.sleep(2 * attempt)
                else:
                    self.logger.error("[SYNC] Google Sheets sync FAILED after %d attempts: %s. MongoDB data remains safe.", retries, exc)
                    return {"status": "FAILED", "appended": 0, "updated": 0, "error": str(exc)}

    def _resolve_credentials(self) -> Path | None:
        # Resolve relative names only against the project root, never a stale
        # service-account copy in the current scraper directory.
        path = PROJECT_ROOT / self.credentials_file
        return path if path.is_file() and path.stat().st_size > 0 else None

    def _format_sheet(self) -> None:
        try:
            self.worksheet.freeze(rows=1)
            self.worksheet.format("A1:I1", {"textFormat": {"bold": True}})
        except Exception as exc:
            self.logger.warning("Unable to apply Google Sheets formatting: %s", exc)

    @classmethod
    def _to_row(cls, record: CommodityRecord) -> List[str]:
        return [
            str(record.date or ""),
            str(record.category or ""),
            str(record.commodity or ""),
            str(record.market or ""),
            "" if record.modal_price is None else str(record.modal_price),
            str(record.unit or "Kg"),
            str(record.source_url or ""),
            str(record.district or ""),
            str(record.variety or ""),
        ]
