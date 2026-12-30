"""v2.10.8：HHI介面、TPEx OpenAPI替代、估值重試可達。"""
import sqlite3
from pathlib import Path
from engines.official_close_backfill import (
    LOGIC_VERSION, fetch_and_backfill_official,
    parse_tpex_openapi_daily_rows)
ROOT = Path(__file__).resolve().parents[1]


def test_hhi_wired_in_ui():
    ui = (ROOT / "engines/ui_stock_chip_sections.py").read_text(encoding="utf-8")
    assert "concentration" in ui and "級距 HHI 集中度" in ui
    assert "前三大級距累計" in ui and "散戶級距" in ui
    assert "LOGIC_VERSION = 105" in ui


def test_tpex_openapi_parse_roc_date_and_mismatch():
    payload = [{"Date": "1151229", "SecuritiesCompanyCode": "1591",
                "Open": "42.30", "High": "43.85", "Low": "41.20",
                "Close": "42.35", "TradingShares": "471,000"}]
    rows, meta = parse_tpex_openapi_daily_rows(payload, "2026-12-29")
    assert meta["date"] == "2026-12-29" and rows[0]["code"] == "1591"
    rows2, meta2 = parse_tpex_openapi_daily_rows(payload, "2026-12-30")
    assert rows2 == [] and "非應有收盤日" in meta2["reason"]


def test_tpex_fallback_when_main_source_525(tmp_path):
    db = str(tmp_path / "t.db")
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,open REAL,"
              "high REAL,low REAL,close REAL,volume REAL,"
              "is_intraday_estimate INT,PRIMARY KEY(ticker,date))")
    c.execute("INSERT INTO stock_prices VALUES('1591','2026-12-28',"
              "47,47,42.3,42.3,997000,0)")
    c.commit(); c.close()

    class Resp:
        def __init__(self, payload): self._p = payload
        def raise_for_status(self): pass
        def json(self): return self._p

    class Sess:
        def get(self, url, **k):
            if "openapi" in url:
                return Resp([{"Date": "1151229",
                              "SecuritiesCompanyCode": "1591",
                              "Open": "42.30", "High": "43.85",
                              "Low": "41.20", "Close": "42.35",
                              "TradingShares": "471000"}])
            raise ConnectionError("HTTP 525")

    r = fetch_and_backfill_official("2026-12-29", db_path=db, session=Sess())
    assert LOGIC_VERSION >= 104
    assert r["written"] == 1 and r["fallback_used"]
    assert r["still_lagging"] == []
    # 上市主來源失敗仍明示缺項
    assert any("上市" in m for m in r["missing_reasons"])


def test_valuation_retry_reachable_when_session_locked():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    locked = app[app.index('if st.session_state.get("auto_update_attempted"):'):]
    assert "_daily_ledger_and_quarantine(_exp, None)" in locked[:600]
    assert 'st.session_state["valuation_retry_at"] = _t_v.time()' in app
