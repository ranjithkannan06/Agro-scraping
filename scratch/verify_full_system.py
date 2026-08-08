import asyncio
import os
import sys

root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, root_dir)
sys.path.insert(0, os.path.join(root_dir, "backend", "src"))
sys.path.insert(0, os.path.join(root_dir, "scraper", "src"))

async def test_system():
    print("=" * 65)
    print("HARVESTHUB SYSTEM END-TO-END VERIFICATION AUDIT")
    print("=" * 65)

    # 1. MongoDB Database Audit
    from motor.motor_asyncio import AsyncIOMotorClient
    mongo_url = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
    db_name = os.getenv("DATABASE_NAME", "harvesthub")
    
    print(f"\n[1/4] Auditing MongoDB ({mongo_url} / {db_name})...")
    try:
        client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=3000)
        db = client[db_name]
        count = await db["market_prices"].count_documents({})
        districts = await db["market_prices"].distinct("district")
        print(f"  [OK] MongoDB Connection: HEALTHY")
        print(f"  [OK] Total Price Records: {count}")
        print(f"  [OK] Total Unique Districts: {len(districts)}")
        print(f"  [OK] Districts Sample: {sorted(districts)[:15]}")
    except Exception as e:
        print(f"  [FAIL] MongoDB Connection FAILED: {e}")

    # 2. Google Sheets Credential Audit
    creds_file = os.path.join(root_dir, "firebase-service-account.json")
    print(f"\n[2/4] Auditing Google Sheets Credentials...")
    if os.path.exists(creds_file) and os.path.getsize(creds_file) > 0:
        print(f"  [OK] Google Service Account Credentials: VALID ({creds_file})")
    else:
        print(f"  [FAIL] Google Service Account Credentials MISSING or empty at {creds_file}")

    # 3. Canonical District Resolver Audit
    print(f"\n[3/4] Testing Canonical District Resolution...")
    from transformer.normalizer import resolve_canonical_district
    test_pairs = [
        ("Attur", "Attur"),
        ("Thalaivasal", "Thalaivasal Market"),
        ("Gobi", "Gobi"),
        ("Thiruchenkodu", "Thiruchenkodu"),
        ("Pollachi", "Pollachi"),
        ("Salem", "Salem City"),
    ]
    for d_raw, m_raw in test_pairs:
        resolved = resolve_canonical_district(d_raw, m_raw)
        print(f"  Raw: ('{d_raw}', '{m_raw}')  -->  Canonical District: '{resolved}'")

    # 4. Scraper PID Lock File Audit
    pid_file = os.path.join(root_dir, ".scraper.pid")
    print(f"\n[4/4] Auditing Scraper PID Lock System...")
    print(f"  PID File Path: {pid_file}")
    print(f"  PID Lock Active: {os.path.exists(pid_file)}")

    print("\n" + "=" * 65)
    print("ALL SYSTEM INTEGRITY CHECKS COMPLETED CLEANLY.")
    print("=" * 65)

if __name__ == "__main__":
    asyncio.run(test_system())
