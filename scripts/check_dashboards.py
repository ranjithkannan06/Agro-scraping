"""Playwright smoke checks with intercepted HTTP. Build the portal first."""
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
ROW = dict(commodity_name="Tomato", market_name="Pavoorchatram", district="Tenkasi",
           category="Vegetables", date_scraped="2026-08-06", price=30, unit="Kg", variety="Local")
USER = dict(id="1"*24,role="admin",email_masked="t***@test.invalid",is_active=True,email_verified=True)


def serve(route):
    url = urlsplit(route.request.url)
    if url.hostname != "test.invalid":
        return route.abort()
    path = url.path
    params = parse_qs(url.query)
    if path in ("/","/market.js","/portal") or path.startswith('/assets/'):
        folder = ROOT / ('web_dashboard' if path in ('/', '/market.js') else 'new_dashboard/frontend/dist')
        file = (folder / ('index.html' if path in ('/','/portal') else path[1:])).resolve()
        assert folder.resolve() in file.parents
        return route.fulfill(path=file)
    if path == '/api/prices':
        page = int(params['page'][0])
        start = (page-1)*500
        data = [dict(ROW, commodity_name='Tomato '+str(i)) for i in range(start,min(start+500,530))]
        return route.fulfill(json=dict(data=data, status='success', total=530,
                                       has_more=page==1,effective_date=ROW['date_scraped']))
    if path.startswith('/api/'):
        data = [ROW] if path.endswith('latest') else ['Tenkasi']
        return route.fulfill(json=dict(data=data,status='success',districts=['Tenkasi'],count=1))
    if path == '/prices':
        page = params.get('cursor',['1'])[0]
        return route.fulfill(json={'items':[dict(ROW,id=page,price=30+int(page))],
                                   'next_cursor':'2' if page=='1' else None})
    if path.startswith('/prices/'):
        return route.fulfill(json={'items':['Tenkasi']})
    if path == '/auth/me':
        return route.fulfill(json=USER)
    if path == '/me/summary':
        return route.fulfill(json=dict(total_sales=2,total_revenue='450'))
    if path == '/me/sales' and route.request.method == 'POST':
        payload = route.request.post_data_json
        assert payload['price_snapshot']=='30' and payload['unit']=='kg'
        assert route.request.headers['x-csrf-token']=='test-value'
        return route.fulfill(status=201,json=payload)
    if path == '/me/sales':
        return route.fulfill(json=dict(items=[],next_cursor=None))
    if path == '/me/profile':
        return route.fulfill(json=dict(full_name='Test Farmer'))
    if path == '/admin/users':
        return route.fulfill(json=[USER])
    return route.fulfill(status=404,json={})


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    errors = []
    page.on('pageerror',lambda exc: errors.append(str(exc)))
    page.route('**/*',serve)
    page.route_web_socket('**/*',lambda ws: None)
    page.set_default_timeout(4000)
    try:
        page.goto('http://test.invalid/')
        expect(page.locator('#recordCount')).to_have_text('1 records')
        assert page.evaluate("marketToday(new Date('2026-08-05T19:00:00Z'))") == '2026-08-06'
        page.locator('#dateInput').fill('2026-08-07')
        expect(page.locator('#recordCount')).to_have_text('530 records')
        expect(page.locator('#statusIndicator')).to_contain_text('2026-08-06')
        page.locator('#paginationContainer button').click()
        expect(page.locator('#priceGrid > div')).to_have_count(48)
        print('Legacy pagination, IST and effective date passed')
        page.context.add_cookies([dict(name='hh_csrf_token', value='test-value', url='http://test.invalid')])
        page.goto('http://test.invalid/portal')
        expect(page.locator('tbody')).to_contain_text('₹31')
        page.get_by_role('button',name='Next page').click()
        expect(page.locator('tbody')).to_contain_text('₹32')
        page.set_viewport_size({'width':375,'height':800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_role('button',name='Sales',exact=True).click()
        expect(page.locator('main')).to_contain_text('₹450')
        for key,value in {**{k:ROW[k] for k in ('commodity_name','category','district','market_name')},
                          'sale_date':ROW['date_scraped'],'quantity':'2','price_snapshot':'30'}.items():
            page.locator(f'input[name="{key}"]').fill(value)
        page.get_by_role('button',name='Record sale').click()
        expect(page.locator('input[name=quantity]')).to_have_value('')
        page.get_by_role('button',name='Profile',exact=True).click()
        expect(page.locator('input[name=full_name]')).to_have_value('Test Farmer')
        page.get_by_role('button',name='Users',exact=True).click()
        expect(page.locator('main')).to_contain_text(USER['email_masked'])
        assert not errors, errors
        print('React quotes, page 2, mobile width, sales, profile and admin passed')
    finally:
        print('Page errors:',errors)
        browser.close()
