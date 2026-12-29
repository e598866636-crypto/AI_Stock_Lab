"""v2.9.71 資料地基：集保歷史變化、種子擴充、OOS 排程、總經拆分。"""
import sqlite3

import pandas as pd

from engines.shareholding_history import summarize_change, top_with_change
from research.trend_score_oos import quarterly_schedule


def test_shareholding_single_snapshot_no_fake_change():
    df = pd.DataFrame([{"date": "2026-12-11", "large_holder_pct": 81.3}])
    out = summarize_change(df)
    assert out["snapshots"] == 1 and out["change_prev_pp"] is None
    assert "單一快照" in out["message"]


def test_shareholding_change_pp():
    df = pd.DataFrame([
        {"date": f"2026-11-{d:02d}", "large_holder_pct": p}
        for d, p in [(6, 80.0), (13, 80.5), (20, 81.0), (27, 81.2), (28, 82.0)]])
    out = summarize_change(df)
    assert out["change_prev_pp"] == 0.8
    assert out["change_4snap_pp"] == 2.0


def test_top_with_change_single_date_none_not_zero():
    df = pd.DataFrame([
        {"date": "2026-12-11", "code": "2330", "large_holder_pct": 81.3},
        {"date": "2026-12-11", "code": "2317", "large_holder_pct": 40.0}])
    out = top_with_change(df)
    assert out.iloc[0]["code"] == "2330"
    assert out["變化pp"].isna().all()


def test_top_with_change_two_dates():
    df = pd.DataFrame([
        {"date": "2026-12-04", "code": "2330", "large_holder_pct": 80.0},
        {"date": "2026-12-11", "code": "2330", "large_holder_pct": 81.3}])
    out = top_with_change(df)
    assert out.iloc[0]["變化pp"] == 1.3
    assert out.iloc[0]["前期日期"] == "2026-12-04"


def test_seed_expanded_50_tickers_to_2026_12_24():
    import os
    _db = "data/tqai_seed.db" if os.path.exists("data/tqai_seed.db") else "data/tqai.db"
    conn = sqlite3.connect(_db)
    tickers, dmin, dmax, rows = conn.execute(
        "SELECT COUNT(DISTINCT ticker), MIN(date), MAX(date), COUNT(*) "
        "FROM stock_prices").fetchone()
    assert tickers == 50 and dmax == "2026-12-24" and rows > 29000
    # 已知收盤抽查（2026-12-24）
    close = dict(conn.execute(
        "SELECT ticker, close FROM stock_prices WHERE date='2026-12-24' "
        "AND ticker IN ('2330','2409','^TWII')"))
    assert abs(close["2330"] - 2120) < 1
    assert abs(close["2409"] - 21.2) < 0.1
    assert abs(close["^TWII"] - 38040.02) < 1
    # 颱風休市假列已剔除
    assert conn.execute(
        "SELECT COUNT(*) FROM stock_prices WHERE date IN "
        "('2026-07-10','2026-10-23')").fetchone()[0] == 0


def test_oos_quarterly_schedule_insufficient():
    s = quarterly_schedule("2026-12-17", 6)
    assert s["quarters_complete"] == 0 and "樣本不足" in s["status"]
    assert s["days_to_next_quarter"] == 54
    s2 = quarterly_schedule("2026-12-17", 60)
    assert s2["quarters_complete"] == 1


def test_macro_workspace_extracted():
    src = open("app.py", encoding="utf-8").read()
    assert "from engines.ui_macro_workspace import render_macro_workspace" in src
    assert 'APP_VERSION = "v2.10.1"' in src
