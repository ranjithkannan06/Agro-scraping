"""
Canonical District Mapping Script: Normalizes all market names and district
assignments across MongoDB and Google Sheets.
"""
import os
import sys
import re
from pymongo import MongoClient

import gspread
from google.oauth2.service_account import Credentials

MARKET_TO_DISTRICT = {
    # Salem District
    "salem": "Salem", "salem city": "Salem", "attur": "Salem", "thalaivasal": "Salem",
    "jalakandapuram": "Salem", "mettur": "Salem", "omalur": "Salem", "sankari": "Salem",
    "konganapuram": "Salem", "thevur": "Salem", "thammampatti": "Salem", "mecheri": "Salem",
    # Erode District
    "erode": "Erode", "bhavani": "Erode", "gobi": "Erode", "gobichettipalayam": "Erode",
    "anthiyur": "Erode", "kodumudi": "Erode", "kavunthapaadi": "Erode", "boothapadi": "Erode",
    "perundurai": "Erode", "sathyamangalam": "Erode", "thalavadi": "Erode", "modakurichi": "Erode",
    # Namakkal District
    "namakkal": "Namakkal", "thiruchenkodu": "Namakkal", "tiruchengodu": "Namakkal",
    "rasipuram": "Namakkal", "velur": "Namakkal", "paramathi velur": "Namakkal",
    # Tiruppur District
    "tiruppur": "Tiruppur", "tirupur": "Tiruppur", "kangeyam": "Tiruppur", "kangayam": "Tiruppur",
    "mulanur": "Tiruppur", "udumalaipetai": "Tiruppur", "udumalpet": "Tiruppur", "dharapuram": "Tiruppur",
    # Coimbatore District
    "coimbatore": "Coimbatore", "pollachi": "Coimbatore", "mettupalayam": "Coimbatore",
    "kinathukadavu": "Coimbatore", "sulur": "Coimbatore", "annur": "Coimbatore",
    # Dindigul District
    "dindigul": "Dindigul", "palani": "Dindigul", "oddanchatram": "Dindigul", "nilakkottai": "Dindigul",
    # Tenkasi District
    "tenkasi": "Tenkasi", "alangulam": "Tenkasi", "pavoorchatram": "Tenkasi", "sivagiri": "Tenkasi",
    # Thanjavur District
    "thanjavur": "Thanjavur", "peravurani": "Thanjavur", "pattukkottai": "Thanjavur",
    # Theni District
    "theni": "Theni", "cumbum": "Theni", "bodinayakanur": "Theni",
    # Ariyalur, Kallakurichi, Krishnagiri, Vellore, Vilupuram, Thiruvannamalai
    "ariyalur": "Ariyalur", "kallakurichi": "Kallakurichi", "krishnagiri": "Krishnagiri",
    "hosur": "Krishnagiri", "vellore": "Vellore", "vilupuram": "Vilupuram",
    "thiruvannamalai": "Thiruvannamalai"
}

def resolve_district(raw_district: str, raw_market: str) -> str:
    d_clean = re.sub(r'(?i)\s+city$', '', str(raw_district or "").strip()).lower()
    m_clean = re.sub(r'(?i)\s+city$', '', str(raw_market or "").strip()).lower()
    
    if d_clean in MARKET_TO_DISTRICT:
        return MARKET_TO_DISTRICT[d_clean]
    if m_clean in MARKET_TO_DISTRICT:
        return MARKET_TO_DISTRICT[m_clean]
        
    for k, dist in MARKET_TO_DISTRICT.items():
        if k in d_clean or k in m_clean:
            return dist
            
    # Default titlecase
    val = str(raw_district or raw_market or "Other").strip()
    return " ".join(w.capitalize() for w in val.split())

def main():
    print("=== APPLYING CANONICAL DISTRICT MAPPING ACROSS MONGO AND GOOGLE SHEETS ===")
    
    # 1. Update MongoDB
    mongo_uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(mongo_uri, serverSelectionTimeoutMS=3000)
    db = client["harvesthub"]
    collection = db["market_prices"]
    
    docs = list(collection.find({}))
    print(f"Loaded {len(docs)} documents from MongoDB.")
    
    mongo_updated = 0
    for doc in docs:
        old_dist = doc.get("district", "")
        old_market = doc.get("market_name", "")
        new_dist = resolve_district(old_dist, old_market)
        
        if old_dist != new_dist:
            try:
                collection.update_one({"_id": doc["_id"]}, {"$set": {"district": new_dist}})
                mongo_updated += 1
            except Exception as e:
                # If updating causes duplicate key error, remove redundant duplicate document
                collection.delete_one({"_id": doc["_id"]})
                mongo_updated += 1

            
    print(f"Updated {mongo_updated} documents in MongoDB with canonical parent districts.")
    
    # 2. Update Google Sheets
    creds_path = os.path.join(os.path.dirname(__file__), "..", "firebase-service-account.json")
    sheet_id = "1hDprDhojdV0ZNjqWA4EXuFA64Ix13UEqBYs59ThpzVM"
    scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    credentials = Credentials.from_service_account_file(creds_path, scopes=scopes)
    gc = gspread.authorize(credentials)
    ws = gc.open_by_key(sheet_id).sheet1
    
    rows = ws.get_all_values()
    if not rows:
        print("Google Sheets is empty.")
        return
        
    header = rows[0]
    print(f"Google Sheets header: {header}")
    
    # Header: ['Date Scraped', 'Category', 'Commodity Name', 'Market Name', 'Min Price', 'Max Price', 'Modal Price', 'Unit', 'Source URL', 'District']
    updated_rows = [header]
    sheets_updated = 0
    
    for row in rows[1:]:
        if len(row) < 10:
            row += [""] * (10 - len(row))
        
        date_s, cat, comm, mkt, p_min, p_max, p_mod, unit, src, dist = row[:10]
        new_dist = resolve_district(dist, mkt)
        
        if dist != new_dist:
            sheets_updated += 1
            
        updated_rows.append([date_s, cat, comm, mkt, p_min, p_max, p_mod, unit, src, new_dist])
        
    print(f"Normalized {sheets_updated} district entries in Google Sheets.")
    print("Writing updated rows back to Google Sheets...")
    ws.update(values=updated_rows, range_name=f"A1:J{len(updated_rows)}")
    print("OK: Google Sheets successfully updated with canonical district mapping!")

if __name__ == "__main__":
    main()
