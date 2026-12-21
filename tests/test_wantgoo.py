# -*- coding: utf-8 -*-
from engines.wantgoo import BASE, link_for, market_links, normalize_code, stock_url


def test_stock_url_verified_pattern():
    assert stock_url("2330") == "https://www.wantgoo.com/stock/2330"
    assert stock_url("2464.TW") == "https://www.wantgoo.com/stock/2464"
    assert stock_url("1591.TWO") == "https://www.wantgoo.com/stock/1591"
    assert stock_url(" 00919 ") == "https://www.wantgoo.com/stock/00919"


def test_stock_url_invalid_falls_back_to_market():
    assert stock_url("") == f"{BASE}/stock"
    assert stock_url(None) == f"{BASE}/stock"
    assert stock_url("../../etc") == f"{BASE}/stock"
    assert normalize_code("2330;drop") == ""


def test_market_links_all_on_wantgoo():
    links = market_links()
    assert len(links) >= 10
    keys = {l["key"] for l in links}
    assert {"market", "industry", "ranking", "adl", "institutional",
            "foreign_rank", "major_rank", "margin", "dividend_yield",
            "dividend_calendar", "subscription"} <= keys
    for l in links:
        assert l["url"].startswith(BASE + "/")
        assert l["label"] and l["description"]


def test_link_for_known_and_unknown():
    assert link_for("industry") == f"{BASE}/index/listed/industry"
    assert link_for("nope") == f"{BASE}/stock"
