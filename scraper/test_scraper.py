# scraper/test_scraper.py
import pytest
from contextlib import contextmanager
from unittest.mock import patch, MagicMock
from scrapers.moxfield import extract_binder_id, parse_cards, scrape


def test_extract_binder_id_standard_url():
    url = "https://moxfield.com/binders/RUJ8XbZwAk2M1AQw640zQQ"
    assert extract_binder_id(url) == "RUJ8XbZwAk2M1AQw640zQQ"


def test_extract_binder_id_trailing_slash():
    url = "https://moxfield.com/binders/ABC123/"
    assert extract_binder_id(url) == "ABC123"


def test_extract_binder_id_invalid():
    with pytest.raises(ValueError, match="Cannot extract binder ID"):
        extract_binder_id("https://moxfield.com/decks/something")


def test_parse_cards_trade_binder_response():
    """trade-binders /v1/search response format."""
    api_response = {
        "data": [
            {"quantity": 2, "card": {"name": "Black Lotus"}},
            {"quantity": 1, "card": {"name": "Mox Pearl"}},
        ]
    }
    cards = parse_cards(api_response)
    assert sorted(cards, key=lambda c: c["card_name"]) == [
        {"card_name": "black lotus", "quantity": 2},
        {"card_name": "mox pearl", "quantity": 1},
    ]


def test_parse_cards_legacy_boards_response():
    """Legacy /v2/binders response format."""
    api_response = {
        "boards": {
            "mainboard": {
                "cards": {
                    "card1": {"quantity": 2, "card": {"name": "Black Lotus"}},
                    "card2": {"quantity": 1, "card": {"name": "Mox Pearl"}},
                }
            }
        }
    }
    cards = parse_cards(api_response)
    assert sorted(cards, key=lambda c: c["card_name"]) == [
        {"card_name": "black lotus", "quantity": 2},
        {"card_name": "mox pearl", "quantity": 1},
    ]


def test_parse_cards_empty_data():
    assert parse_cards({"data": []}) == []


def test_parse_cards_missing_keys():
    assert parse_cards({}) == []


def _reply(page_number, total_pages, names):
    info = MagicMock()
    info.value.json.return_value = {
        "pageNumber": page_number,
        "totalPages": total_pages,
        "data": [{"quantity": 1, "card": {"name": n}} for n in names],
    }
    context_manager = MagicMock()
    context_manager.__enter__.return_value = info
    context_manager.__exit__.return_value = False
    return context_manager


def _scrape_with_replies(*replies):
    page = MagicMock()
    page.expect_response.side_effect = list(replies)
    browser_context = MagicMock()

    @contextmanager
    def fake_launch(_playwright):
        browser_context.new_page.return_value = page
        yield MagicMock(), browser_context

    with patch("scrapers.moxfield.sync_playwright"), patch(
        "scrapers.moxfield.launch_browser", fake_launch
    ):
        return scrape("https://moxfield.com/binders/ABC123")


def test_scrape_collects_every_page():
    cards = _scrape_with_replies(
        _reply(1, 2, ["Lightning Bolt"]), _reply(2, 2, ["Black Lotus"])
    )
    assert [c["card_name"] for c in cards] == ["lightning bolt", "black lotus"]


def test_scrape_empty_binder():
    assert _scrape_with_replies(_reply(1, 0, [])) == []


def test_scrape_raises_when_a_page_does_not_arrive():
    with pytest.raises(TimeoutError):
        _scrape_with_replies(_reply(1, 2, ["Lightning Bolt"]), TimeoutError())


def test_scrape_raises_on_repeated_page():
    with pytest.raises(RuntimeError, match="Expected page 2"):
        _scrape_with_replies(
            _reply(1, 2, ["Lightning Bolt"]), _reply(1, 2, ["Lightning Bolt"])
        )
