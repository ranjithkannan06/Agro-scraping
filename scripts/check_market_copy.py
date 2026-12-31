"""Offline fixture or local JSON export -> unique disposable DB -> API checks."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from uuid import uuid4

import httpx
from fastapi import FastAPI
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient

from market_backup import backup, restore

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'backend/src'), str(root / 'scraper/src')]
from api.routes import api_router
from migrate_prices import migrate, LEGACY_INDEX, KEY_FIELDS

spec = importlib.util.spec_from_file_location("sheets_api", root / "api/index.py")
sheets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sheets)


async def check_api(uri, name, target, count):
    app = FastAPI()
    app.include_router(api_router, prefix="/api")
    client = AsyncIOMotorClient(uri)
    app.mongodb = client[name]
    os.environ['AUTOMATION_SECRET'] = secrets.token_hex(24)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as web:
            rows = []
            for page in range(1, (count+99)//100+2):
                data = (await web.get('/api/prices', params={'date':target,'page':page,'latest_fallback':True})).json()
                assert data['total'] == count and data['has_more'] == (page*100 < count), data.keys()
                rows.extend(data['data'])
            assert len(rows) == count == len({tuple(row.get(k) for k in KEY_FIELDS) for row in rows})
            assert {r['date_scraped'] for r in rows} == {target}
            assert (await web.get('/api/prices?page=0')).status_code == 422
            assert (await web.get('/api/prices?date=bad')).status_code == 422
            assert (await web.get('/api/prices?date=2000-01-01&latest_fallback=true')).json()['total'] == 0
            assert (await web.get('/api/prices?date=2099-01-01&latest_fallback=true')).json()['effective_date'] == max(
                await app.mongodb.market_prices.distinct('date_scraped'))
            assert (await web.get('/api/commodities')).json()['data']
            assert (await web.get('/api/prices?date_from='+target+'&date_to='+target)).json()['total'] == count
            latest = []
            page = 1
            while True:
                result = (await web.get('/api/prices/latest', params={'page':page,'page_size':100})).json()
                latest.extend(result['data'])
                if not result['has_more']:
                    break
                page += 1
            assert len(latest) == result['total']
            assert {'Local','Hybrid'} == {r['variety'] for r in latest if r['commodity_name']=='Test fruit'}
            responses = await asyncio.gather(*[web.post('/api/sync/trigger', headers={
                'X-Automation-Secret': os.environ['AUTOMATION_SECRET']}) for _ in range(5)])
            assert all(r.status_code == 202 for r in responses)
            assert await app.mongodb.scraper_requests.count_documents({}) == 1
            print('API pagination, date bounds, variety and job checks passed', count)
    finally:
        client.close()


def main():
    path = root / 'data_backup/market_prices.json'
    target = '2026-08-06'
    rows = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else [
        dict(commodity_name=f'Fruit {i}', market_name='Test', district='Test', date_scraped=target,
             price=i+1, category='Test', unit='Kg') for i in range(330)]
    for row in rows:
        row.pop('_id', None)
    count = sum(r['date_scraped']==target for r in rows)
    assert count > 100
    uri = 'mongodb://127.0.0.1:27017'
    name = 'hh_test_prices_' + uuid4().hex
    with MongoClient(uri, serverSelectionTimeoutMS=4000) as client:
        assert name not in client.list_database_names()
        db = client[name]
        try:
            c = db.market_prices
            c.insert_many(rows)
            c.create_index([(field,1) for field in KEY_FIELDS[:4]], name=LEGACY_INDEX, unique=True)
            with tempfile.TemporaryDirectory() as scratch:
                archive, digest = backup(db,Path(scratch))
                assert restore(db,archive)[1] == digest
            migrate(c)
            migrate(c,apply=True)
            assert c.count_documents({}) == len(rows)
            original = {r['_id']:r for r in rows}
            for row in c.find({}):
                source = original[row['_id']]
                assert row == {**source, 'unit':source.get('unit') or 'Kg','variety':source.get('variety') or ''}
            for variety in ['Local','Hybrid']:
                c.insert_one(dict(commodity_name='Test fruit', market_name='Test', district='Test',
                    date_scraped='2020-01-01', variety=variety, price=1, unit='Kg'))
            print('Verified migration and staged recovery of',len(rows),'records')
            asyncio.run(check_api(uri,name,target,count))
            assert sheets.handle_prices(rows,{'date':[target]})[1] == count
            assert sheets.handle_prices(rows,{'date':['2000-01-01'],'latest_fallback':['true']})[1] == 0
            assert sheets.handle_prices_latest([dict(commodity_name='A',market_name='M',date_scraped=d)
                for d in ('2025-01-01','2026-01-01')])[0]['date_scraped']=='2026-01-01'
        finally:
            if name.startswith('hh_test_prices_'):
                client.drop_database(name)


if __name__ == '__main__':
    main()
