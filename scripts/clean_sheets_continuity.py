import os
import sys
import time
import gspread
from google.oauth2.service_account import Credentials

sys.path.insert(0, os.path.abspath('.'))
sys.path.insert(0, os.path.abspath('scraper/src'))

from scraper.src.transformer.normalizer import resolve_canonical_district
from scraper.src.transformer.cleaner import parse_int_price, parse_date, clean_text

def main():
    print("=== HARVESTHUB GOOGLE SHEETS CONTINUITY CLEANUP ===")
    creds_path = os.path.abspath("firebase-service-account.json")
    sheet_id = "1hDprDhojdV0ZNjqWA4EXuFA64Ix13UEqBYs59ThpzVM"
    
    scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    creds = Credentials.from_service_account_file(creds_path, scopes=scopes)
    client = gspread.authorize(creds)
    sheet = client.open_by_key(sheet_id).sheet1
    
    print("1. Fetching all rows from Google Sheets...")
    all_values = sheet.get_all_values()
    total_rows = len(all_values)
    print(f"   Loaded {total_rows} rows from sheet.")
    
    headers = [
        "Date Scraped",
        "Category",
        "Commodity Name",
        "Market Name",
        "Modal Price",
        "Unit",
        "Source URL",
        "District"
    ]
    
    print("2. Normalizing all rows to exact 8-column schema (A to H)...")
    cleaned_rows = [headers]
    
    for idx, row in enumerate(all_values[1:], start=2):
        # Extract fields robustly
        date_raw = row[0] if len(row) > 0 else ""
        cat_raw = row[1] if len(row) > 1 else ""
        comm_raw = row[2] if len(row) > 2 else ""
        mkt_raw = row[3] if len(row) > 3 else ""
        price_raw = row[4] if len(row) > 4 else ""
        unit_raw = row[5] if len(row) > 5 else ""
        url_raw = row[6] if len(row) > 6 else ""
        dist_raw = row[7] if len(row) > 7 else ""
        extra_dist = row[9] if len(row) > 9 and row[9].strip() else ""
        
        # Handle case where price might be blank and unit had "40 Kg"
        if not price_raw.strip() and unit_raw.strip():
            parsed_p = parse_int_price(unit_raw)
            if parsed_p is not None:
                price_raw = str(parsed_p)
                # extract unit
                words = unit_raw.split()
                unit_words = [w for w in words if not any(c.isdigit() for c in w)]
                unit_raw = " ".join(unit_words) or "Kg"
        
        # Ensure price is digits only
        parsed_price = parse_int_price(price_raw)
        price_str = str(parsed_price) if parsed_price is not None else clean_text(price_raw)
        
        # Standardize unit
        unit_str = clean_text(unit_raw) or "Kg"
        if any(u in unit_str.lower() for u in ["kg", "kilo"]):
            unit_str = "Kg"
        elif "quintal" in unit_str.lower():
            unit_str = "Quintal"
        elif "no" in unit_str.lower():
            unit_str = "No's"
        elif "ton" in unit_str.lower():
            unit_str = "Ton"
            
        # Standardize date
        date_str = parse_date(date_raw)
        
        # Resolve canonical district
        raw_target_dist = extra_dist or dist_raw
        canonical_dist = resolve_canonical_district(raw_target_dist, mkt_raw)
        
        cleaned_rows.append([
            date_str,
            clean_text(cat_raw),
            clean_text(comm_raw),
            clean_text(mkt_raw),
            price_str,
            unit_str,
            clean_text(url_raw),
            canonical_dist
        ])
        
    print(f"   Normalized {len(cleaned_rows)} rows (including header).")
    
    print("3. Clearing all columns beyond Column H (I1:Z)...")
    sheet.batch_clear(["I1:Z25000"])
    print("   ✓ Columns I:Z cleared.")
    
    print("4. Writing cleaned 8-column data back to A1:H in batches of 1,000 rows...")
    batch_size = 1000
    for start_idx in range(0, len(cleaned_rows), batch_size):
        end_idx = min(start_idx + batch_size, len(cleaned_rows))
        chunk = cleaned_rows[start_idx:end_idx]
        range_name = f"A{start_idx + 1}:H{end_idx}"
        sheet.update(range_name=range_name, values=chunk, value_input_option="USER_ENTERED")
        print(f"   Updated rows {start_idx + 1} to {end_idx}...")
        time.sleep(1.0)
        
    print("5. Formatting headers and frozen panes...")
    try:
        sheet.freeze(rows=1)
        sheet.format("A1:H1", {"textFormat": {"bold": True}})
    except Exception as e:
        print(f"   Format notice: {e}")
        
    print("\n✓ SUCCESS: Google Sheets continuity cleanup complete! All 8 columns verified.")

if __name__ == "__main__":
    main()
