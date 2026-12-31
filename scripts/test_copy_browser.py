"""Run explicitly after copy_demo.py. All UI requests use the real localhost services."""
import json
import re
import secrets
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from copy_demo import RUN, SITE, MARKET, current


def check():
    wd, state = current()
    shots = RUN/'screens'
    shots.mkdir(exist_ok=True)
    password = 'Demo!' + secrets.token_hex(10) + '5A'
    user = 'farmer.' + secrets.token_hex(4) + '@example.com'
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        ctx = browser.new_context(viewport={"width":1360,"height":880}, timezone_id='Asia/Kolkata')
        ctx.route("**/*",lambda r: r.continue_() if urlsplit(r.request.url).hostname == "127.0.0.1" else r.abort())
        page = ctx.new_page()
        page.set_default_timeout(12000)
        errors = []
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('response', lambda r: print('HTTP', r.status, urlsplit(r.url).path)
                if r.status >= 400 and urlsplit(r.url).path != '/auth/me' else None)

        def click(name):
            parent = page.locator("main") if name == "Sign in" else page
            parent.get_by_role("button",name=name,exact=True).click()

        def fill(**fields):
            for name, value in fields.items():
                page.locator(f'input[name="{name}"]').fill(value)

        def shot(name):
            page.screenshot(path=shots/(name+'.png'),animations='disabled')

        def signup(email, name):
            page.goto(SITE+'/signup')
            fill(full_name=name,email=email,password=password)
            page.get_by_role('checkbox').check()
            click('Create account')
            expect(page.locator('form [role=status]')).to_contain_text('check your email')
            log = (RUN/'portal.log').read_text(encoding='utf8')
            message = log.rsplit('To='+email+' ',1)[-1]
            link = re.search(re.escape(SITE)+r'/verify-email\?token=[a-zA-Z0-9_-]+',message)
            assert link, 'Verification email missing'
            page.goto(link[0])
            click('Verify email')
            expect(page.locator('form [role=status]')).to_be_visible()
            click('Sign in')
            fill(email=email,password=password)
            click('Sign in')
            expect(page.get_by_role('button',name='Sign out')).to_be_visible()
            print('Signup, verification, sign-in passed:',name,flush=True)

        try:
            page.goto(SITE)
            expect(page.locator('tbody tr')).to_have_count(30)
            click("Next page")
            expect(page.locator('main')).to_contain_text('Page 2')
            page.locator('select[name=commodity]').select_option('Tomato')
            page.locator('select[name=district]').select_option('Tenkasi')
            page.locator('select[name=market]').select_option('Pavoorchatram')
            fill(date_from='2026-05-26',date_to='2026-05-26')
            click("Find prices")
            expect(page.locator('tbody tr')).to_have_count(1)
            expect(page.locator('tbody')).to_contain_text('₹30')
            shot('lookup')
            print('Real market API via portal HTTP bridge: May 26 tomato quote verified',flush=True)
            signup(user, 'Kaveri Farm')
            expect(page.locator('tbody tr')).to_have_count(30)
            shot('markets')
            member_id = page.request.get(SITE+'/auth/me').json()['id']
            click('Profile')
            fill(village='Pavoorchatram',district='Tenkasi',state='Tamil Nadu',land_acres='2.5',phone='9876543210')
            click('Save profile')
            expect(page.locator('form [role=status]')).to_have_text('Saved.')
            page.reload()
            click('Profile')
            expect(page.locator('input[name=village]')).to_have_value('Pavoorchatram')
            click('Sales')
            base = dict(commodity_name='Tomato',market_name='Pavoorchatram',district='Tenkasi',
                        category='Vegetables',quantity='20',sale_date='2026-05-26')
            fill(**base)
            page.locator('select[name=price_source]').select_option('scraped')
            click('Record sale')
            expect(page.locator('main h2')).to_contain_text('₹600')
            click('Edit')
            fill(quantity='25')
            click('Save changes')
            expect(page.locator('main h2')).to_contain_text('₹750')
            page.locator('select[name=price_source]').select_option('manual')
            fill(**{**base, 'commodity_name':'Onion','quantity':'10','price_snapshot':'32'})
            click('Record sale')
            expect(page.locator('main h2')).to_contain_text('1,070' if ',' in page.locator('main h2').inner_text() else '1070')
            shot('sales')
            page.set_viewport_size(dict(width=390,height=844))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            shot('phone')
            page.set_viewport_size(dict(width=1360,height=880))
            page.once('dialog',lambda d:d.accept())
            page.get_by_role('button',name='Delete',exact=True).first.click()
            expect(page.locator('main h2')).to_contain_text('1 sale')
            click('Profile')
            with page.expect_download() as download:
                click('Download my data')
            assert len(json.loads(download.value.path().read_text())['sales']) == 1
            (wd/'customer-test.json').write_text(json.dumps({'email':user,'password':password}))
            assert page.request.get(SITE+'/admin/users').status == 403
            click('Sign out')
            expect(page.get_by_role('button',name='Sign in')).to_be_visible()
            print('Profile persistence, price lookup, manual sale, update, delete, export, role access and logout passed',flush=True)
            adminfile = wd/'admin-test.json'
            if not adminfile.exists():
                signup('admin@example.com','Test Administrator')
                adminfile.write_text(json.dumps({'password':password}))
            else:
                page.goto(SITE+'/login')
                fill(email='admin@example.com',password=json.loads(adminfile.read_text())['password'])
                click('Sign in')
            click('Users')
            expect(page.get_by_role('button',name='View profile').first).to_be_visible()
            shot('admin')
            record = page.locator(f'[data-member="{member_id}"]')
            record.get_by_role('button', name='View profile').click()
            expect(record).to_contain_text("Kaveri Farm")
            fill(reason='Verify synthetic test record')
            click('Reveal phone')
            expect(page.locator('main')).to_contain_text('9876543210')
            click('Sign out')
            page.goto(MARKET)
            page.locator('#dateInput').fill('2026-07-30')
            expect(page.locator('#recordCount')).to_have_text('285 records')
            page.locator('#paginationContainer button').click()
            expect(page.locator('#priceGrid > div')).to_have_count(48)
            print('Admin access, masked list, audited reveal and original dashboard passed')
            assert not errors, errors
        except Exception:
            shot('failure')
            print('Page errors',errors,'alerts',page.locator('[role=alert]').all_text_contents())
            raise
        finally:
            browser.close()


if __name__ == '__main__':
    check()
