# -*- coding: utf-8 -*-
"""v2.9.94：異常榜單、訊號帳本每日凍結、落後分類、無效列自動隔離。"""
import sqlite3

import pandas as pd
import pytest


def _prices(ticker, closes, volumes=None, opens=None, start="2026-01-01"):
    n = len(closes)
    dates = pd.bdate_range(start, periods=n).strftime("%Y-%m-%d")
    opens = opens or closes
    volumes = volumes or [1000] * n
    return pd.DataFrame({
        "ticker": ticker, "date": dates, "open": opens,
        "high": [max(o, c) * 1.01 for o, c in zip(opens, closes)],
        "low": [min(o, c) * 0.99 for o, c in zip(opens, closes)],
        "close": closes, "volume": volumes})


def test_anomaly_board_new_high_rel_volume_gap():
    from engines.anomaly_board import build_anomaly_board
    closes = [100.0] * 150 + [110.0]
    vols = [1000] * 150 + [5000]
    opens = [100.0] * 150 + [106.0]
    df = pd.concat([_prices("2330", closes, vols, opens),
                    _prices("2317", [50.0] * 151)], ignore_index=True)
    out = build_anomaly_board(df, names={"2330": "台積電"})
    assert out["eligible"] == 2 and out["excluded_stale"] == 0
    assert list(out["boards"]["new_high"]["代號"]) == ["2330"]
    assert list(out["boards"]["rel_volume"]["代號"]) == ["2330"]
    assert list(out["boards"]["gap_up"]["代號"]) == ["2330"]
    assert out["boards"]["gap_down"].empty


def test_anomaly_board_excludes_stale_latest():
    from engines.anomaly_board import build_anomaly_board
    fresh = _prices("2330", [100.0] * 151)
    stale = _prices("2317", [50.0] * 151, start="2025-12-01")
    other = _prices("2454", [80.0] * 151)
    out = build_anomaly_board(pd.concat([fresh, stale, other], ignore_index=True))
    assert out["excluded_stale"] == 1 and out["eligible"] == 2


def _make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL,"
                 " high REAL, low REAL, close REAL, volume REAL,"
                 " is_intraday_estimate INTEGER DEFAULT 0,"
                 " PRIMARY KEY (ticker, date))")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT, is_etf INTEGER)")
    conn.execute("CREATE TABLE sync_metadata (ticker TEXT PRIMARY KEY, row_count INTEGER)")
    conn.commit(); conn.close()


def test_freeze_daily_idempotent_and_date_guard(tmp_path):
    from engines.signal_ledger import freeze_daily_trend_signals, load_ledger
    db = str(tmp_path / "t.db"); _make_db(db)
    scan = pd.DataFrame([
        {"代號": "2330", "trend_score": 80.0, "60日漲幅%": 10.0,
         "收盤": 100.0, "日期": "2026-12-29"},
        {"代號": "2317", "trend_score": 90.0, "60日漲幅%": 5.0,
         "收盤": 50.0, "日期": "2026-12-24"},   # 舊榜不凍結
        {"代號": "2454", "trend_score": 60.0, "60日漲幅%": 5.0,
         "收盤": 80.0, "日期": "2026-12-29"},   # 未達門檻
    ])
    r1 = freeze_daily_trend_signals("2026-12-29", db_path=db, scan=scan)
    assert r1["status"] == "frozen" and r1["frozen"] == 1
    r2 = freeze_daily_trend_signals("2026-12-29", db_path=db, scan=scan)
    assert r2["status"] == "already_frozen" and r2["existing"] == 1
    rows = load_ledger(db_path=db)
    assert len(rows) == 1 and rows[0]["code"] == "2330"


def test_freeze_daily_no_current_signals(tmp_path):
    from engines.signal_ledger import freeze_daily_trend_signals
    db = str(tmp_path / "t.db"); _make_db(db)
    scan = pd.DataFrame([{"代號": "2330", "trend_score": 80.0,
                          "60日漲幅%": 10.0, "收盤": 100.0, "日期": "2026-12-24"}])
    r = freeze_daily_trend_signals("2026-12-29", db_path=db, scan=scan)
    assert r["status"] == "no_current_signals" and r["frozen"] == 0


def test_classify_lagging_excludes_not_in_directory(tmp_path):
    from engines.auto_update import classify_lagging
    db = str(tmp_path / "t.db"); _make_db(db)
    conn = sqlite3.connect(db)
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?,0)", [
        ("2330", "2026-12-24", 1, 1, 1, 1, 1),
        ("9999", "2026-12-24", 1, 1, 1, 1, 1),   # 不在名錄
        ("2317", "2026-12-29", 1, 1, 1, 1, 1),
        ("^TWII", "2026-12-24", 1, 1, 1, 1, 1)])
    conn.executemany("INSERT INTO stock_directory VALUES (?,?,0)",
                     [("2330", "台積電"), ("2317", "鴻海")])
    conn.commit(); conn.close()
    out = classify_lagging(db, "2026-12-29")
    assert out["actionable"] == ["2330"]
    assert out["excluded_not_in_directory"] == ["9999"]


def test_classify_lagging_empty_directory_excludes_nothing(tmp_path):
    from engines.auto_update import classify_lagging
    db = str(tmp_path / "t.db"); _make_db(db)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO stock_prices VALUES ('9999','2026-12-24',1,1,1,1,1,0)")
    conn.commit(); conn.close()
    out = classify_lagging(db, "2026-12-29")
    assert out["actionable_count"] == 1 and out["excluded_count"] == 0


def test_auto_quarantine_invalid_row(tmp_path):
    from engines.data_maintenance_engine import DataMaintenanceEngine
    db = str(tmp_path / "t.db"); _make_db(db)
    conn = sqlite3.connect(db)
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?,0)", [
        ("2330", "2026-12-29", 100, 101, 99, 100, 1000),
        ("2317", "2026-12-29", 100, 90, 99, 100, 1000)])  # high<close 無效
    conn.execute("INSERT INTO sync_metadata VALUES ('2317',1)")
    conn.commit(); conn.close()
    r = DataMaintenanceEngine.auto_quarantine_if_invalid(db_path=db)
    assert r["quarantined_rows"] == 1
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM data_quality_quarantine").fetchone()[0] == 1
    conn.close()
    r2 = DataMaintenanceEngine.auto_quarantine_if_invalid(db_path=db)
    assert r2["quarantined_rows"] == 0 and r2["skipped"] == "no_invalid_rows"


def test_logic_versions_94():
    from engines import anomaly_board, auto_update, data_maintenance_engine
    from engines import signal_ledger, ui_ranking_workspace, ui_signal_ledger
    for m in (anomaly_board, auto_update, data_maintenance_engine,
              signal_ledger, ui_ranking_workspace, ui_signal_ledger):
        assert m.LOGIC_VERSION >= 94
