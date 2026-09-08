"""Vayal Agro source adapter for collecting market-price records."""

import asyncio
from datetime import datetime
import logging
import os
import random
import sys
import traceback

try:
    import psutil as _psutil
    _PSUTIL_AVAILABLE = True
except ImportError:  # pragma: no cover
    _psutil = None  # type: ignore
    _PSUTIL_AVAILABLE = False

from playwright.async_api import async_playwright

try:
    from dotenv import load_dotenv

    dotenv_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".env"))
    load_dotenv(dotenv_path)
except ImportError:
    pass

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

logger = logging.getLogger("vayal_scraper")

import gc

# ---------------------------------------------------------------------------
# Adaptive memory throttle (Triggers pause at 95% RAM, resumes under 88%)
# ---------------------------------------------------------------------------
_RAM_HIGH_WATERMARK = float(os.getenv("SCRAPER_RAM_HIGH_PCT", "98"))  # pause above 98%
_RAM_LOW_WATERMARK  = float(os.getenv("SCRAPER_RAM_LOW_PCT",  "95"))  # resume below 95%
_RAM_POLL_INTERVAL  = 2  # check every 2 seconds while paused


async def _wait_for_memory(timeout_seconds: int = 5) -> None:
    """Block briefly if RAM is near capacity, with a short 5s safety timeout."""
    if not _PSUTIL_AVAILABLE or os.getenv("DISABLE_RAM_THROTTLE", "").lower() == "true":
        return
    ram = _psutil.virtual_memory().percent
    if ram < _RAM_HIGH_WATERMARK:
        return  # fast path
    logger.warning("RAM at %.1f%%. Pausing tab launch briefly (max wait: %ds)...", ram, timeout_seconds)
    gc.collect()
    await asyncio.sleep(timeout_seconds)


from config.constants import VAYAL_CATEGORIES, VAYAL_USER_AGENTS
from parser.extractor import (
    click_next_page,
    click_search_when_enabled,
    extract_market_links,
    get_category_from_url,
    get_district_options,
    get_random_delay,
    robust_action,
    scrape_detail_page,
    select_all_cities,
    select_dropdown_by_text,
    selectors_are_online,
    wait_for_dropdown_options,
)


async def _wait_for_dropdowns(page, max_wait_ms: int = 15000) -> bool:
    """Wait until the Category dropdown has populated with options.

    Vayal Agro loads Category options via AJAX after page load. District options
    populate dynamically AFTER a Category is selected.
    """
    poll_interval = 500
    elapsed = 0
    while elapsed < max_wait_ms:
        try:
            cat_count = await page.evaluate("""() => {
                const selects = Array.from(document.querySelectorAll('select'));
                const cat = selects.find(s => s.options[0]?.text.toLowerCase().includes('category'));
                return cat ? cat.options.length : 0;
            }""")
            if cat_count >= 2:
                logger.info("Category dropdown ready with %d options.", cat_count)
                return True
        except Exception:
            pass
        await page.wait_for_timeout(poll_interval)
        elapsed += poll_interval
    logger.warning("Category dropdown did not populate within %dms.", max_wait_ms)
    return False



CHROMIUM_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--disable-translate",
    "--hide-scrollbars",
    "--metrics-recording-only",
    "--mute-audio",
    "--no-first-run",
    "--renderer-process-limit=2",
    "--js-flags=--max-old-space-size=512",
]


class BrowserSession:
    def __init__(self, playwright):
        self.playwright = playwright
        self.browser = None
        self.context = None
        self.page = None

    async def initialize(self):
        await self.close()
        self.browser = await self.playwright.chromium.launch(
            headless=True,
            args=CHROMIUM_ARGS,
        )
        self.context = await self.browser.new_context(
            user_agent=random.choice(VAYAL_USER_AGENTS),
            viewport={"width": 1920, "height": 1080},
        )
        self.page = await self.context.new_page()
        return self.page

    async def recycle(self):
        """Cleanly restart browser to free all Chromium memory and caches."""
        logger.info("[PERF] Recycling Playwright Chromium browser to free memory...")
        gc.collect()
        return await self.initialize()

    async def close(self):
        if self.page:
            try:
                await self.page.close()
            except Exception:
                pass
            self.page = None
        if self.context:
            try:
                await self.context.close()
            except Exception:
                pass
            self.context = None
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass
            self.browser = None
        gc.collect()


async def scrape_vayal_flowers(force=False, persist=None, source_url=None, concurrent_tabs=3, on_batch=None):
    """
    Collect Vayal Agro price history records.

    This collector supports optional incremental on_batch callbacks for real-time
    streaming persistence to MongoDB & Google Sheets.
    """
    if persist is not None:
        logger.warning("The persist argument is deprecated and ignored by the ETL collector.")

    start_time = datetime.now()
    logger.info("Scraper run started at %s", start_time.isoformat())

    scraped_today_keys = set()
    if force:
        logger.info("Force flag enabled for collection. Pipeline deduplication still runs later.")
    all_records = []
    tab_semaphore = asyncio.Semaphore(max(1, int(concurrent_tabs or 1)))

    async with async_playwright() as playwright:
        session = BrowserSession(playwright)
        page = await session.initialize()

        try:
            base_url = source_url or os.getenv("SCRAPER_SOURCE_URL", "https://vayalagro.com/market-price")
            seen_hrefs = set()

            # Navigate to main page with networkidle to ensure AJAX dropdowns load
            try:
                await page.goto(base_url, wait_until="networkidle", timeout=30000)
            except Exception:
                # Fallback: domcontentloaded + extra wait
                await page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)
            # Wait until Category dropdown has options
            await _wait_for_dropdowns(page)

            direct_records = await _collect_direct_links(session.context, page, tab_semaphore, seen_hrefs, scraped_today_keys, force, on_batch=on_batch)
            all_records.extend(direct_records)

            form_records = await _collect_form_results(session, tab_semaphore, base_url, seen_hrefs, scraped_today_keys, force, on_batch=on_batch)
            all_records.extend(form_records)

        except Exception as exc:
            logger.error("Global scraper run exception encountered: %s", exc)
            traceback.print_exc()
        finally:
            await session.close()

    duration = datetime.now() - start_time
    logger.info(
        "Scraper run ended. Duration: %.2fs. Extracted records: %s",
        duration.total_seconds(),
        len(all_records),
    )

    logger.info("Collection-only mode complete. Persistence skipped for ETL pipeline.")
    return all_records


async def _collect_direct_links(context, page, semaphore: asyncio.Semaphore, seen_hrefs: set, scraped_today_keys: set, force: bool, on_batch=None):
    logger.info("Starting direct link traversal mode.")
    records = []
    unique_links = []

    for link in await extract_market_links(page):
        if link["href"] not in seen_hrefs:
            seen_hrefs.add(link["href"])
            unique_links.append(link)

    logger.info("Discovered %s unique commodity links on the landing page.", len(unique_links))
    tasks = [
        _scrape_link_history(context, semaphore, link_meta, get_category_from_url(link_meta["href"]), scraped_today_keys, force)
        for link_meta in unique_links
    ]
    for result in await asyncio.gather(*tasks):
        if result:
            records.extend(result)
            if on_batch:
                try:
                    await on_batch(result)
                except Exception as e:
                    logger.warning("Error in on_batch handler: %s", e)
    return records


async def _collect_form_results(session: BrowserSession, semaphore: asyncio.Semaphore, base_url: str, seen_hrefs: set, scraped_today_keys: set, force: bool, on_batch=None):
    logger.info("Starting dropdown form traversal mode.")
    records = []

    for category in VAYAL_CATEGORIES:
        page = await session.recycle()
        try:
            await page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)
            await _wait_for_dropdowns(page)
            if not await selectors_are_online(page):
                logger.info("Dynamic search form dropdowns are offline. Form traversal skipped.")
                continue

            category_records = await _collect_category_results(
                session,
                page,
                semaphore,
                base_url,
                category,
                seen_hrefs,
                scraped_today_keys,
                force,
                on_batch=on_batch,
            )
            records.extend(category_records)
        except Exception as exc:
            logger.error("Error collecting category %s: %s", category, exc)
            try:
                await session.recycle()
            except Exception:
                pass
    return records


async def _collect_category_results(session: BrowserSession, page, semaphore: asyncio.Semaphore, base_url: str, category: str, seen_hrefs: set, scraped_today_keys: set, force: bool, on_batch=None):
    sys.stdout.write(f"\n[SCRAPER] 📂 Category: '{category}'\n")
    sys.stdout.flush()
    logger.info("Scanning districts for category %s.", category)
    records = []

    try:
        await robust_action(page, "goto", base_url)
        await _wait_for_dropdowns(page)
        if not await wait_for_dropdown_options(page, "category"):
            logger.warning("Category options failed to load for %s.", category)
            return records
        if not await select_dropdown_by_text(page, "category", category):
            logger.warning("Category %s not found in dropdown.", category)
            return records
        if not await wait_for_dropdown_options(page, "district"):
            logger.warning("District options failed to load for category %s.", category)
            return records
        districts = await get_district_options(page)
    except Exception as exc:
        logger.error("Error initializing category %s options: %s", category, exc)
        return records

    district_idx = 0
    for district in districts:
        district_idx += 1
        if district_idx % 6 == 0:
            try:
                page = await session.recycle()
            except Exception:
                pass

        try:
            district_records = await _collect_district_results(
                session.context,
                page,
                semaphore,
                base_url,
                category,
                district,
                seen_hrefs,
                scraped_today_keys,
                force,
                on_batch=on_batch,
            )
            records.extend(district_records)
        except Exception as exc:
            logger.error("District %s in category %s failed: %s", district, category, exc)
            try:
                page = await session.recycle()
            except Exception:
                pass

    return records


async def _collect_district_results(context, page, semaphore: asyncio.Semaphore, base_url: str, category: str, district: str, seen_hrefs: set, scraped_today_keys: set, force: bool, on_batch=None):
    sys.stdout.write(f"[SCRAPER] 📍 District: '{district}' (Category: {category})...\n")
    sys.stdout.flush()
    logger.info("Scanning category=%s district=%s.", category, district)
    records = []

    try:
        await robust_action(page, "goto", base_url)
        await page.wait_for_timeout(3000)
        await select_dropdown_by_text(page, "category", category)
        await page.wait_for_timeout(2000)
        await select_dropdown_by_text(page, "district", district)
        if not await select_all_cities(page):
            logger.warning("City dropdown did not load for category=%s district=%s.", category, district)
            return records
        if not await click_search_when_enabled(page):
            logger.warning("Search button was not enabled for category=%s district=%s.", category, district)
            return records

        try:
            await page.wait_for_function("() => document.querySelectorAll('table td a').length > 0", timeout=10000)
        except Exception:
            pass
        await asyncio.sleep(1.5)

        page_num = 1
        last_fingerprint = ""
        while True:
            listing_links = await extract_market_links(page)
            fingerprint = "|".join(link["href"] for link in listing_links[:5])
            if not listing_links or fingerprint == last_fingerprint:
                break
            last_fingerprint = fingerprint

            tasks = []
            for link_meta in listing_links:
                if link_meta["href"] in seen_hrefs:
                    continue
                seen_hrefs.add(link_meta["href"])
                tasks.append(_scrape_link_history(context, semaphore, link_meta, category, scraped_today_keys, force, district))
            for result in await asyncio.gather(*tasks):
                if result:
                    records.extend(result)
                    if on_batch:
                        try:
                            await on_batch(result)
                        except Exception as e:
                            logger.warning("Error in on_batch handler: %s", e)

            if page_num >= 20 or not await click_next_page(page):
                break
            page_num += 1
    except Exception as exc:
        logger.error("Error scanning category=%s district=%s: %s", category, district, exc)
    return records


async def _scrape_link_history(context, semaphore: asyncio.Semaphore, link_meta: dict, category: str, scraped_today_keys: set, force: bool, district_override: str | None = None):
    commodity = link_meta.get("commodity") or "Unknown Commodity"
    market = link_meta.get("city") or link_meta.get("district") or district_override or "Unknown Market"
    district = district_override or link_meta.get("district", market)
    if not force and (commodity, market) in scraped_today_keys:
        logger.info("Skipping %s at %s because it was already scraped today.", commodity, market)
        return []
    async with semaphore:
        await _wait_for_memory()  # pause if system RAM > 90%
        try:
            detail_page = await context.new_page()
        except Exception as e:
            logger.warning("Could not open new detail page tab: %s", e)
            return []

        try:
            records = await scrape_detail_page(
                detail_page,
                link_meta["href"],
                category,
                commodity,
                market,
                district,
                link_meta.get("unit", "Kg"),
            )
            await asyncio.sleep(get_random_delay())
            return records
        except Exception as exc:
            logger.warning("Error scraping detail page %s: %s", link_meta.get("href"), exc)
            return []
        finally:
            try:
                await detail_page.close()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        import argparse

        parser = argparse.ArgumentParser(description="HarvestHub Vayal Agro collector")
        parser.add_argument("--force", action="store_true", help="Force scrape all records")
        args = parser.parse_args()
        asyncio.run(scrape_vayal_flowers(force=args.force))
    except (KeyboardInterrupt, SystemExit):
        logger.info("Manual scraper execution terminated.")
