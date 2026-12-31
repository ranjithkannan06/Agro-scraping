"""Local replay: queue -> Playwright -> MongoDB -> exports, push sink, WebSocket and API."""
import csv
import json
from pathlib import Path
import subprocess
import time
from zipfile import ZipFile
import httpx
from pymongo import MongoClient
from websockets.sync.client import connect
from copy_demo import current, MONGO, ROOT, MARKET, SITE


def until(fn):
    for _ in range(120):
        if fn():
            return
        time.sleep(.5)
    raise TimeoutError("Worker did not finish. Check .copy-run/worker.log")


def check():
    wd, state = current()
    source = wd/'vegetable.html'
    with MongoClient(MONGO, serverSelectionTimeoutMS=3000) as db, httpx.Client(trust_env=False,timeout=15) as http:
        prices = db.hh_copy_market
        exports = wd/'exports'
        until(lambda: (exports/'reports/analytics.json').is_file())
        before = prices.test_push.count_documents({})
        row = prices.market_prices.find_one({'commodity_name':'Demo Tomato'})
        assert row and before
        original = row['price']
        target = 66.67 if original == 30 else 30
        content = source.read_text()
        assert f'<td>{original}</td>' in content
        source.write_text(content.replace(f'<td>{original}</td>',f'<td>{target}</td>'))
        def trigger():
            r = http.post(MARKET+'/api/sync/trigger',headers={'X-Automation-Secret':state['automation']})
            assert r.status_code == 202
        with connect('ws://127.0.0.1:18000/ws/prices',proxy=None) as socket:
            trigger()
            event = json.loads(socket.recv(timeout=60))
            assert event['event']=='scraper_update' and event['sample_item']['price']==target, event
        until(lambda: not prices.scraper_requests.find_one({'_id':'manual'}))
        assert prices.test_push.count_documents({}) == before+1
        assert prices.market_prices.count_documents({'commodity_name':'Demo Tomato'})==1
        assert prices.market_prices.find_one({'_id':row['_id']})['price']==target
        assert http.get(SITE+'/prices',params={'commodity':'Demo Tomato'}).json()['items'][0]['price']==str(target)
        assert json.loads((exports/'json/scraped_data.json').read_text())[0]['modal_price']==target
        with (exports/'csv/scraped_data.csv').open(encoding='utf-8-sig') as csvfile:
            assert next(csv.DictReader(csvfile))['modal_price']==str(target)
        with ZipFile(exports/'excel/scraped_data.xlsx') as archive:
            assert archive.testzip() is None
            assert str(target).encode() in archive.read('xl/worksheets/sheet1.xml')
        print('Confirmed changed price, exports, WebSocket event, captured push and React proxy',flush=True)
        trigger()
        until(lambda: not prices.scraper_requests.find_one({'_id':'manual'}))
        assert prices.test_push.count_documents({}) == before+1
        report=json.loads((exports/'reports/analytics.json').read_text())
        assert report['pipeline_deltas']['duplicate']==1
        print('Unchanged repeat produced no duplicate price or push',flush=True)
        subprocess.run(['node','scripts/test_copy_mobile.cjs'],cwd=ROOT,check=True)


if __name__ == '__main__':
    check()
