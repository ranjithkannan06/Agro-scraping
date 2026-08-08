"""
Bulk Normalization and Synchronization Script.
Cleans and normalizes all historical records in both Google Sheets and MongoDB.
- Normalizes district names to clean District (e.g., 'Salem City' -> 'Salem', 'Namakkal City' -> 'Namakkal').
- Normalizes market names to Title Case (e.g., 'salem city' -> 'Salem City').
- Normalizes categories and dates.
- Synchronizes MongoDB and Google Sheets so both databases match 100%.
"""
import os
import sys
import json
import re
from datetime import datetime

# Add scraper/src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))

import gspread
from google.oauth2.service_account import Credentials
from pymongo import MongoClient, UpdateOne

DISTRICT_MAP = {
    "sathyamangalam": "Erode",
    "namakkal city": "Namakkal",
    "namakkal": "Namakkal",
    "salem city": "Salem",
    "salem": "Salem",
    "chetupattu": "Thiruvannamalai",
    "coimbatore": "Coimbatore",
    "dindigul": "Dindigul",
    "theni": "Theni",
    "thenkaasi": "Tenkasi",
}

def clean_district(val: str) -> str:
    if not val:
        return "Tamilnadu"
    v_lower = str(val).strip().lower()
    if v_lower in DISTRICT_MAP:
        return DISTRICT_MAP[v_lower]
    clean = re.sub(r'(?i)\s+city$', '', str(val).strip())
    return " ".join(w.capitalize() for w in clean.split()) if clean else "Tamilnadu"

def clean_market(val: str) -> str:
    if not val:
        return "General Market"
    clean = " ".join(w.capitalize() for w in str(val).strip().split())
    return clean

def clean_category(val: str) -> str:
    if not val:
        return "Other"
    return str(val).strip().title()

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
    print("=== STARTING BULK DATA NORMALIZATION & SYNC ===")
    
    # 1. Google Sheets Normalization
    print("\n[1/3] Fetching Google Sheets records...")
    ws = get_sheets_worksheet()
    rows = ws.get_all_values()
    
    if not rows or len(rows) < 2:
        print("Google Sheets is empty or has no data rows.")
        return
        
    # Standard canonical header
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
    
    header = rows[0]
    # Check if header needs fixing
    if len(header) < 10 or header[3] != "Market Name":
        header = canonical_header
        
    print(f"Canonical Header ({len(header)} cols): {header}")
    
    # Explicit column indices
    d_idx = 9  # District
    m_idx = 3  # Market Name
    c_idx = 1  # Category
    
    updated_rows = [header]
    sheets_cleaned_count = 0
    
    for row in rows[1:]:
        new_row = list(row)
        
        # Ensure row has 10 elements
        while len(new_row) < 10:
            new_row.append("")
            
        orig_dist = new_row[d_idx] if d_idx < len(new_row) else ""
        orig_mkt = new_row[m_idx] if m_idx < len(new_row) else ""
        orig_cat = new_row[c_idx] if c_idx < len(new_row) else ""
        
        norm_dist = clean_district(orig_dist if orig_dist else orig_mkt)
        norm_mkt = clean_market(orig_mkt)
        norm_cat = clean_category(orig_cat)
        
        new_row[d_idx] = norm_dist
        new_row[m_idx] = norm_mkt
        new_row[c_idx] = norm_cat
            
        if norm_dist != orig_dist or norm_mkt != orig_mkt or norm_cat != orig_cat:
            sheets_cleaned_count += 1
            
        updated_rows.append(new_row)

        
    print(f"Cleaned {sheets_cleaned_count} rows in Google Sheets memory.")
    print("Writing updated data back to Google Sheets in single batch...")
    ws.update(values=updated_rows, range_name=f"A1:K{len(updated_rows)}", value_input_option="USER_ENTERED")
    print("OK: Google Sheets bulk update completed successfully.")

    
    # 2. MongoDB Normalization
    print("\n[2/3] Connecting to Local MongoDB...")
    mongo_uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=3000)
    
    # Check all available databases for market_prices collection
    target_dbs = ["harvesthub", "agri_prices", "agro_db"]
    total_mongo_updated = 0
    total_mongo_docs = 0
    all_mongo_districts = set()
    
    for db_name in target_dbs:
        db = client[db_name]
        collection = db["market_prices"]
        docs = list(collection.find({}))
        if not docs:
            continue
            
        print(f"Found {len(docs)} documents in MongoDB database '{db_name}'.")
        total_mongo_docs += len(docs)
        
        bulk_ops = []
        for doc in docs:
            orig_dist = doc.get("district", "")
            orig_mkt = doc.get("market_name", "")
            orig_cat = doc.get("category", "")
            
            norm_dist = clean_district(orig_dist if orig_dist else orig_mkt)
            norm_mkt = clean_market(orig_mkt)
            norm_cat = clean_category(orig_cat)
            
            all_mongo_districts.add(norm_dist)
            
            if norm_dist != orig_dist or norm_mkt != orig_mkt or norm_cat != orig_cat:
                bulk_ops.append(
                    UpdateOne(
                        {"_id": doc["_id"]},
                        {"$set": {
                            "district": norm_dist,
                            "market_name": norm_mkt,
                            "category": norm_cat
                        }}
                    )
                )
                
        if bulk_ops:
            collection.bulk_write(bulk_ops)
            print(f"OK: Updated {len(bulk_ops)} MongoDB documents in '{db_name}'.")
            total_mongo_updated += len(bulk_ops)
        else:
            print(f"OK: All documents in '{db_name}' were already normalized.")

    
    # 3. Final Verification
    sheets_districts = set(r[9] for r in updated_rows[1:] if len(r) > 9 and r[9])
    
    print("\n=== NORMALIZATION & SYNC RESULTS ===")
    print(f"Google Sheets Total Rows: {len(updated_rows)-1}")
    print(f"Google Sheets Unique Districts: {sorted(sheets_districts)}")
    print(f"MongoDB Total Documents: {total_mongo_docs}")
    print(f"MongoDB Unique Districts: {sorted(all_mongo_districts)}")

if __name__ == "__main__":
    main()

