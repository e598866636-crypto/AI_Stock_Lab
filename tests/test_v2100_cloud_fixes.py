# -*- coding: utf-8 -*-
"""v2.10.3 雲端 v99 驗證修復：法人榜全0 + 創新板名稱。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_to_int_float_values():
    from engines.chip_engine import ChipEngine
    assert ChipEngine._to_int(12345.0) == 12345
    assert ChipEngine._to_int("12345.0") == 12345
    assert ChipEngine._to_int("-1,234.0") == -1234
    assert ChipEngine._to_int("+5,678") == 5678
    assert ChipEngine._to_int(None) == 0
    assert ChipEngine._to_int("abc") == 0


def test_ranking_cache_key_bumped_and_logic():
    src = (ROOT / "engines/chip_engine.py").read_text(encoding="utf-8")
    assert "chip_market_wide_institutional_raw_v3" in src
    assert "LOGIC_VERSION = 107" in src


def test_ranking_sort_orders_differ(monkeypatch):
    """買超榜與賣超榜列序應相反、數值非全0（浮點 T86 值）。"""
    import pandas as pd
    from engines.chip_engine import ChipEngine
    df = pd.DataFrame({
        "code": ["2330", "2317", "2454"],
        "name": ["台積電", "鴻海", "聯發科"],
        "foreign_net": [100000.0, -50000.0, 30000.0],
        "trust_net": [1000.0, 2000.0, -3000.0],
        "dealer_net": [500.0, -500.0, 0.0],
        "total_net": [101500.0, -48500.0, 27000.0],
    })
    monkeypatch.setattr(ChipEngine, "_fetch_institutional_single_day",
                        staticmethod(lambda d: df))
    out = ChipEngine.get_market_wide_institutional_ranking(
        top_n=3, use_cache=False)
    assert out["status"] == "ok"
    buy = out["rankings"]["外資"]["買超前N名"]
    sell = out["rankings"]["外資"]["賣超前N名"]
    assert list(buy["代碼"]) == ["2330", "2454", "2317"]
    assert list(sell["代碼"]) == ["2317", "2454", "2330"]
    assert buy.iloc[0]["外資買賣超"] == 100000
    assert sell.iloc[0]["外資買賣超"] == -50000


def test_innovation_board_section_kept():
    from engines.stock_directory_engine import StockDirectoryEngine
    html = """<table><tr><td>證券代號及名稱</td><td>產業別</td></tr>
    <tr><td>創新板</td><td></td></tr>
    <tr><td>7803　雲象科技-創</td><td>生技醫療業</td></tr>
    <tr><td>2258　鴻華先進-創</td><td>汽車工業</td></tr>
    <tr><td>7730　暉盛-創</td><td>半導體業</td></tr></table>"""
    df = StockDirectoryEngine._extract_market_records(html, "listed")
    assert set(df["code"]) == {"7803", "2258", "7730"}
    assert (df["is_etf"] == False).all()  # noqa: E712


def test_revenue_board_name_fallback():
    from engines.market_boards import revenue_acceleration_board
    rev = {c: {"name": None, "revenue_month": "11511",
               "revenue_yoy_pct": 50.0, "revenue_cum_yoy_pct": 10.0,
               "revenue_mom_pct": 5.0, "monthly_revenue_thousand": 1000}
           for c in ("7803", "2258", "7730")}
    board = revenue_acceleration_board(rev, names={})
    names = {r["code"]: r["name"] for r in board["acceleration"]}
    assert names == {"7803": "雲象科技-創", "2258": "鴻華先進-創",
                     "7730": "暉盛-創"}


def test_seed_directory_has_innovation():
    text = (ROOT / "data/seed_stock_directory.csv").read_text(encoding="utf-8")
    for code in ("7803", "2258", "7730"):
        assert f"\n{code},listed," in text


def test_version_2100():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.7"' in app
    assert (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip() == \
        "TQAI Pro Enterprise v2.11.7"
    # LOGIC 整數 100 > 99，不受 "v2.10.3" < "v2.9.99" 字串排序影響
    from engines.market_boards import LOGIC_VERSION
    assert LOGIC_VERSION == 117 > 99
