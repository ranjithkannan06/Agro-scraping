"""Incremental Google Sheets synchronization for new and changed records."""

import logging
import os
import re
from pathlib import Path
from typing import Iterable, List

import gspread
from google.oauth2.service_account import Credentials

from models.commodity import CommodityRecord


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
        
        import time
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
        batch = list(records)
        if not batch:
            return {"appended": 0, "updated": 0}
        
        import time
        for attempt in range(1, retries + 1):
            try:
                if self.worksheet is None:
                    self.connect()
                if self.worksheet is None:
                    return {"appended": 0, "updated": 0}

                existing_rows = self.worksheet.get_all_values()
                if not existing_rows:
                    self.worksheet.append_row(self.headers)
                    existing_rows = [self.headers]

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
                        d_date = str(row[0]).strip()
                        key = (c_name, d_name, m_name, d_date)
                        row_by_key[key] = (row_number, row)

                appends: List[List[str]] = []
                update_batch: List[dict] = []
                for record in sorted(batch, key=lambda r: (r.date, r.commodity, r.district), reverse=True):
                    row = self._to_row(record)
                    rec_key = (_clean_m_k(record.commodity), _clean_k(record.district), _clean_m_k(record.market), str(record.date).strip())
                    current = row_by_key.get(rec_key)
                    if current is None:
                        appends.append(row)
                    elif current[1][:8] != row:
                        update_batch.append({
                            "range": f"A{current[0]}:H{current[0]}",
                            "values": [row],
                        })

                self.logger.info("[SYNC] Google Sheets sync started (%d records)...", len(batch))
                if update_batch:
                    self.worksheet.batch_update(update_batch, value_input_option="USER_ENTERED")

                if appends:
                    self.worksheet.append_rows(appends, value_input_option="USER_ENTERED", table_range="A1:H1")

                self._format_sheet()
                
                # VERIFICATION STEP: Verify total rows in Google Sheets
                final_row_count = len(self.worksheet.get_all_values())
                self.logger.info("[SYNC VERIFIED] Google Sheets sync COMPLETED: %d appended, %d updated. Total Rows in Sheet: %d. Status: SUCCESS", len(appends), len(update_batch), final_row_count)
                return {"status": "SUCCESS", "appended": len(appends), "updated": len(update_batch), "total_rows_verified": final_row_count}

            except Exception as exc:
                self.logger.warning("[SYNC] Google Sheets sync attempt %d/%d failed: %s", attempt, retries, exc)
                self.worksheet = None  # Reset connection for retry
                if attempt < retries:
                    time.sleep(2 * attempt)
                else:
                    self.logger.error("[SYNC] Google Sheets sync FAILED after %d attempts: %s. MongoDB data remains safe.", retries, exc)
                    return {"status": "FAILED", "appended": 0, "updated": 0, "error": str(exc)}

    def _resolve_credentials(self) -> Path | None:
        candidates = [
            Path(self.credentials_file),
            Path.cwd() / self.credentials_file,
            Path.cwd().parent / self.credentials_file,
            Path("/app/firebase-service-account.json"),
        ]
        for path in candidates:
            if path.exists() and path.stat().st_size > 0:
                return path
        return None

    def _format_sheet(self) -> None:
        try:
            self.worksheet.freeze(rows=1)
            self.worksheet.format("A1:H1", {"textFormat": {"bold": True}})
            try:
                self.worksheet.sort((1, "des"))
            except Exception:
                pass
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
        ]
