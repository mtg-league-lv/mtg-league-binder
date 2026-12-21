# scraper/scrapers/moxfield.py
import re
import logging
from patchright.sync_api import sync_playwright
from .base import launch_browser

log = logging.getLogger(__name__)

# Upper bounds, not fixed delays: each wait ends as soon as the reply arrives.
FIRST_PAGE_TIMEOUT_MS = 20_000
NEXT_PAGE_TIMEOUT_MS = 60_000
# Pause before a click so the pager has rendered the page that just arrived.
RENDER_PAUSE_MS = 500


def extract_binder_id(url: str) -> str:
    match = re.search(r"/binders/([^/?#]+)", url)
    if not match:
        raise ValueError(f"Cannot extract binder ID from URL: {url}")
    return match.group(1)


def parse_cards(api_response: dict) -> list[dict]:
    """Parse cards from Moxfield trade-binder search API response.

    The /v1/trade-binders/{id}/search endpoint returns:
      {"data": [{"quantity": N, "card": {"name": "..."}}, ...]}
    """
    result = []

    # /v1/trade-binders/{id}/search response shape
    items = api_response.get("data", [])
    if isinstance(items, list) and items:
        for entry in items:
            if not isinstance(entry, dict):
                continue
            name = entry.get("card", {}).get("name", "")
            qty = entry.get("quantity", 1)
            if name:
                result.append({"card_name": name.lower().strip(), "quantity": qty})
        if result:
            return result

    # Legacy /v2/binders response shape (boards.mainboard.cards)
    try:
        cards_map = api_response["boards"]["mainboard"]["cards"]
        for entry in cards_map.values():
            name = entry.get("card", {}).get("name", "")
            qty = entry.get("quantity", 1)
            if name:
                result.append({"card_name": name.lower().strip(), "quantity": qty})
    except (KeyError, TypeError):
        pass

    return result


def scrape(url: str) -> list[dict]:
    """Load a Moxfield binder page and intercept the trade-binders API response.

    Raises if any page does not arrive, so that a partial card list never
    replaces the stored one.
    """
    binder_id = extract_binder_id(url)
    all_cards: list[dict] = []

    def is_search_reply(response) -> bool:
        return (
            f"trade-binders/{binder_id}/search" in response.url
            and response.status == 200
        )

    with sync_playwright() as p:
        with launch_browser(p) as (browser, context):
            page = context.new_page()

            log.info("Navigating to %s", url)
            with page.expect_response(
                is_search_reply, timeout=FIRST_PAGE_TIMEOUT_MS
            ) as reply:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)

            page_num = 1
            while True:
                data = reply.value.json()
                total_pages = data.get("totalPages", 1)
                received = data.get("pageNumber", page_num)
                if received != page_num:
                    raise RuntimeError(f"Expected page {page_num}, got page {received}")

                cards = parse_cards(data)
                if not cards and total_pages > 1:
                    raise RuntimeError(f"Page {page_num}/{total_pages} had no cards")
                all_cards.extend(cards)
                log.info("Parsed %s cards (page %s/%s)", len(cards), page_num, total_pages)

                if page_num >= total_pages:
                    break
                page_num += 1

                page.wait_for_timeout(RENDER_PAUSE_MS)
                next_btn = page.locator(
                    "div.d-flex.flex-wrap.align-items-center.row-gap-3.mt-3 "
                    "button.btn.ms-2.btn-secondary"
                ).last
                log.info("Clicking to page %s/%s", page_num, total_pages)
                with page.expect_response(
                    is_search_reply, timeout=NEXT_PAGE_TIMEOUT_MS
                ) as reply:
                    next_btn.click()

    if all_cards:
        log.info("Total cards scraped: %s", len(all_cards))
    else:
        log.warning("No cards found for binder %s", binder_id)

    return all_cards
