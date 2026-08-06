import sys, os, asyncio
import gspread
from google.oauth2.service_account import Credentials
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import UpdateOne
from pathlib import Path

# Force UTF-8 output
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

try:
    from dotenv import load_dotenv
    load_dotenv(r'd:\agri\agri\.env')
except ImportError:
    pass

sheet_id = os.getenv("GOOGLE_SHEET_ID")
cred_file = os.getenv("GOOGLE_CREDENTIALS_FILE", "firebase-service-account.json")

candidates = [
    Path(cred_file),
    Path(r'd:\agri\agri') / cred_file,
]
cred_path = next((p for p in candidates if p.exists()), None)

if not cred_path or not sheet_id:
    print("❌ Credentials file or Sheet ID missing!")
    sys.exit(1)

async def seed():
    print(f"Connecting to Google Sheet: {sheet_id}...")
    scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    creds = Credentials.from_service_account_file(str(cred_path), scopes=scopes)
    client = gspread.authorize(creds)
    sheet = client.open_by_key(sheet_id).sheet1
    rows = sheet.get_all_values()
    print(f"✅ Downloaded {len(rows)-1} records from Google Sheets.")

    print("Connecting to MongoDB container (mongodb://127.0.0.1:27017)...")
    mongo_client = AsyncIOMotorClient("mongodb://127.0.0.1:27017")
    db = mongo_client["harvesthub"]
    collection = db["market_prices"]

    bulk_ops = []
    count = 0

    for r in rows[1:]:
        if len(r) < 4:
            continue

        date_str = r[0].strip() if len(r) > 0 else ''
        category = r[1].strip() if len(r) > 1 and r[1].strip() else 'General'
        commodity = r[2].strip() if len(r) > 2 else ''
        market = r[3].strip() if len(r) > 3 else ''
        min_p = r[4].strip() if len(r) > 4 else '0'
        max_p = r[5].strip() if len(r) > 5 else '0'
        price = r[6].strip() if len(r) > 6 else '0'
        unit = r[7].strip() if len(r) > 7 else 'Kg'
        source_url = r[8].strip() if len(r) > 8 else 'https://vayal.in'

        if not commodity or not market:
            continue

        doc = {
            "commodity_name": commodity,
            "category": category,
            "market_name": market,
            "district": market,
            "price": price,
            "min_price": min_p,
            "max_price": max_p,
            "unit": unit,
            "date_scraped": date_str,
            "source_url": source_url
        }

        filter_key = {
            "commodity_name": commodity,
            "market_name": market,
            "date_scraped": date_str
        }

        bulk_ops.append(UpdateOne(filter_key, {"$set": doc}, upsert=True))
        count += 1

        if len(bulk_ops) >= 1000:
            await collection.bulk_write(bulk_ops)
            print(f"Imported {count} / {len(rows)-1} records into MongoDB...")
            bulk_ops = []

    if bulk_ops:
        await collection.bulk_write(bulk_ops)

    total_in_db = await collection.count_documents({})
    print(f"🎉 SUCCESS! Total records in MongoDB: {total_in_db}")
    mongo_client.close()

if __name__ == "__main__":
    asyncio.run(seed())
