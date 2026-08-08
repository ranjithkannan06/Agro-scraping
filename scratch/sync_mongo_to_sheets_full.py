"""
Full Sync Script: Pushes all MongoDB records (including latest 2026-08-08 data)
to Google Sheets in batch mode.
"""
import os
import sys
import json
from pymongo import MongoClient

# Add scraper/src to sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))

import gspread
from google.oauth2.service_account import Credentials

def get_sheets_worksheet():
    creds_path = os.path.join(os.path.dirname(__file__), "..", "firebase-service-account.json")
    sheet_id = "1hDprDhojdV0ZNjqWA4EXuFA64Ix13UEqBYs59ThpzVM"
    
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    credentials = Credentials.from_service_account_file(creds_path, scopes=scopes)
    client = gspread.authorize(credentials)
    sheet = client.open_by_key(sheet_id)
    return sheet.sheet1

def main():
    print("=== STARTING FULL MONGODB TO GOOGLE SHEETS SYNC ===")
    
    # 1. Connect to MongoDB
    mongo_uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=3000)
    db = client["harvesthub"]
    collection = db["market_prices"]
    
    mongo_docs = list(collection.find({}))
    print(f"Total documents in MongoDB ('harvesthub.market_prices'): {len(mongo_docs)}")
    
    if not mongo_docs:
        print("Error: No documents found in MongoDB.")
        return
        
    # 2. Connect to Google Sheets
    ws = get_sheets_worksheet()
    rows = ws.get_all_values()
    
    canonical_header = [
        "Date Scraped",
        "Category",
        "Commodity Name",
        "Market Name",
        "Min Price",
        "Max Price",
        "Modal Price",
        "Unit",
        "Source URL",
        "District",
    ]
    
    # Build unique key lookup for existing rows in Google Sheets: (commodity_name, market_name, date_scraped)
    existing_keys = set()
    if rows and len(rows) > 1:
        for r in rows[1:]:
            if len(r) >= 4:
                c_name = r[2].strip()
                m_name = r[3].strip()
                d_scraped = r[0].strip()
                existing_keys.add((c_name, m_name, d_scraped))
                
    print(f"Existing rows in Google Sheets: {len(rows)-1} (Unique keys: {len(existing_keys)})")
    
    # 3. Collect new records from MongoDB that are missing in Google Sheets
    new_rows = []
    for doc in mongo_docs:
        c_name = str(doc.get("commodity_name", "")).strip()
        m_name = str(doc.get("market_name", "")).strip()
        d_scraped = str(doc.get("date_scraped", "")).strip()
        
        if not c_name or not d_scraped:
            continue
            
        key = (c_name, m_name, d_scraped)
        if key not in existing_keys:
            existing_keys.add(key)
            row = [
                d_scraped,
                str(doc.get("category", "")).strip(),
                c_name,
                m_name,
                str(doc.get("price_min", doc.get("min_price", ""))),
                str(doc.get("price_max", doc.get("max_price", ""))),
                str(doc.get("price_modal", doc.get("modal_price", doc.get("price", "")))),
                str(doc.get("unit", "Kg")),
                str(doc.get("source_url", "")),
                str(doc.get("district", doc.get("market_name", ""))).strip(),
            ]
            new_rows.append(row)
            
    print(f"Found {len(new_rows)} NEW records in MongoDB to push to Google Sheets.")
    
    if new_rows:
        print("Appending new records to Google Sheets in bulk...")
        # Append in chunks of 500 rows to prevent payload limit issues
        chunk_size = 500
        for i in range(0, len(new_rows), chunk_size):
            chunk = new_rows[i:i+chunk_size]
            ws.append_rows(chunk, value_input_option="USER_ENTERED")
            print(f"Appended chunk {i//chunk_size + 1}/{(len(new_rows)-1)//chunk_size + 1} ({len(chunk)} rows)")
        print("OK: All new MongoDB records pushed to Google Sheets successfully.")
    else:
        print("OK: Google Sheets is already up to date with MongoDB.")

if __name__ == "__main__":
    main()
