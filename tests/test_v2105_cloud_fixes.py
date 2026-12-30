"""v2.11.0：HHI重算、落後分類、估值重抓、計數口徑。"""
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def test_tier_concentration_derives_pct_from_shares():
    from engines.shareholding_history import tier_concentration
    tiers = pd.DataFrame({
        "級距": [f"級{i}" for i in range(1, 7)],
        "人數": [100] * 6,
        "股數": [500, 500, 500, 500, 500, 7500],
        "占集保庫存數比例%": [None] * 6})
    r = tier_concentration(tiers)
    assert r["status"] == "ok" and r["top3_tier_pct"] == 85.0
    assert r["retail_tier_pct"] == 25.0 and "股數推算" in r["message"]


def test_ui_recomputes_concentration():
    ui = (ROOT / "engines/ui_stock_chip_sections.py").read_text(encoding="utf-8")
    assert "tier_concentration as _tc" in ui
    assert "LOGIC_VERSION = 105" in ui


def test_backfill_include_all_and_no_trade(tmp_path):
    from engines.auto_update import classify_lagging
    from engines.official_close_backfill import fetch_and_backfill_official
    db = str(tmp_path / "t.db")
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,open REAL,"
              "high REAL,low REAL,close REAL,volume REAL,"
              "is_intraday_estimate INT,PRIMARY KEY(ticker,date))")
    c.execute("CREATE TABLE stock_directory(code TEXT,market TEXT,is_etf INT)")
    for code in ("9999", "8888"):
        c.execute("INSERT INTO stock_prices VALUES(?,'2026-12-28',"
                  "10,10,10,10,1000,0)", (code,))
        c.execute("INSERT INTO stock_directory VALUES(?,'otc',0)", (code,))
    c.commit(); c.close()

    class Resp:
        def __init__(self, payload): self._p = payload
        def raise_for_status(self): pass
        def json(self): return self._p

    class Sess:
        def get(self, url, **k):
            if "openapi" in url:
                return Resp([
                    {"Date": "1151229", "SecuritiesCompanyCode": "9999",
                     "Open": "10", "High": "11", "Low": "9",
                     "Close": "10.5", "TradingShares": "1000"},
                    {"Date": "1151229", "SecuritiesCompanyCode": "8888",
                     "Open": "--", "High": "--", "Low": "--",
                     "Close": "--", "TradingShares": "0"}])
            raise ConnectionError("HTTP 525")

    r = fetch_and_backfill_official("2026-12-29", db_path=db, session=Sess())
    assert r["written"] == 1 and r["still_lagging"] == []
    cl = classify_lagging(db, "2026-12-29")
    assert cl["actionable"] == [] and cl["no_trade_lagging"] == ["8888"]


def test_valuation_and_counts_wired():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.4"' in app
    assert "名錄列數（非快取檔數）" in app
    assert "_t.time() - _last_v < 600" in app
    of = (ROOT / "engines/official_fundamentals.py").read_text(encoding="utf-8")
    assert "stale-cache" in of and "LOGIC_VERSION = 105" in of
