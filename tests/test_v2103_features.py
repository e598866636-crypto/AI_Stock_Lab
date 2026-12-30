# -*- coding: utf-8 -*-
"""v2.10.3 量價分佈/錨定VWAP/集保集中度/代表日統一/共用loader/雲端殘留修復。"""
import pathlib
import sqlite3

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _df(n=60):
    dates = pd.bdate_range("2026-09-01", periods=n).strftime("%Y-%m-%d")
    close = [100 + i * 0.5 for i in range(n)]
    return pd.DataFrame({"date": dates, "open": close,
                         "high": [c + 1 for c in close],
                         "low": [c - 1 for c in close], "close": close,
                         "volume": [1000] * n})


def test_volume_profile_poc_value_area():
    from engines.volume_profile import volume_profile
    r = volume_profile(_df())
    assert r["status"] == "ok" and r["val"] <= r["poc"] <= r["vah"]
    assert r["value_area_pct"] >= 70
    assert volume_profile(_df(5))["status"] == "insufficient"


def test_anchored_vwap():
    from engines.volume_profile import anchored_vwap
    r = anchored_vwap(_df(), anchor="swing_low")
    assert r["status"] == "ok" and r["vwap"] > 0
    assert r["anchor_date"] == _df()["date"].iloc[0]


def test_tier_concentration_and_days_to_cover():
    from engines.shareholding_history import tier_concentration, days_to_cover
    tiers = pd.DataFrame({"持股分級": [1, 2, 3, 4, 5, 15],
                          "占集保庫存數比例%": [5, 5, 5, 5, 5, 75]})
    r = tier_concentration(tiers)
    assert r["status"] == "ok" and r["retail_tier_pct"] == 25
    assert r["top3_tier_pct"] == 85 and r["hhi"] > 0.56
    assert days_to_cover(5000, 1000) == 5.0
    assert days_to_cover(None, 1000) is None
    assert days_to_cover(100, 0) is None


def test_modal_date_tie_latest():
    from engines.representative_date import modal_date
    assert modal_date(["2026-12-28", "2026-12-29"]) == ("2026-12-29", 1)
    assert modal_date(["2026-12-28"] * 3 + ["2026-12-29"]) == ("2026-12-28", 3)
    assert modal_date([]) == (None, 0)


def test_price_tail_loader(tmp_path):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL,"
                 " high REAL, low REAL, close REAL, volume REAL)")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT, is_etf INT)")
    for t in ("2330", "0050", "^TWII"):
        for i in range(10):
            conn.execute("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?)",
                         (t, f"2026-12-{i+1:02d}", 1, 1, 1, 1, 100))
    conn.executemany("INSERT INTO stock_directory VALUES (?,?,?)",
                     [("2330", "台積電", 0), ("0050", "元大台灣50", 1)])
    conn.commit(); conn.close()
    prices, names, etf = load_price_tail(str(db), bars=3)
    assert prices.groupby("ticker").size().max() == 3
    kept = filter_non_etf(prices, etf, keep_benchmark=True)
    assert set(kept["ticker"]) == {"2330", "^TWII"}


def test_tpex_retry_and_app_wiring():
    src = (ROOT / "engines/official_close_backfill.py").read_text(encoding="utf-8")
    assert "_attempts = 3" in src and "分批落庫" in src
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.2"' in app
    assert "sync_benchmarks" in app and "valuation_record_date" in app
    stock = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert "ui_stock_chip_sections" in stock
    assert "大戶持股／千張大戶分析" not in stock  # 已拆分
