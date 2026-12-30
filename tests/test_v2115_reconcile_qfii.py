# -*- coding: utf-8 -*-
"""v2.11.7：可算差額對帳、外資快照自動寫入、趨勢母體對帳。"""
import pandas as pd


def _prices():
    dates = pd.bdate_range("2026-06-01", periods=130).strftime("%Y-%m-%d")
    rows = []
    specs = {  # 1111正常 2222平盤無振幅 3333開盤0 4444 OHLC缺漏
        "1111": (10.0, 10.5, 9.5, 10.2),
        "2222": (10.0, 10.0, 10.0, 10.0),
        "3333": (0.0, 10.5, 9.5, 10.2),
        "4444": (None, 10.5, 9.5, 10.2),
    }
    for t, (o, h, lo, c) in specs.items():
        for i, d in enumerate(dates):
            oo = o if i >= 128 else 10.0
            hh = h if i >= 128 else 10.5
            ll = lo if i >= 128 else 9.5
            rows.append({"ticker": t, "date": d, "open": oo, "high": hh,
                         "low": ll, "close": c, "volume": 1000})
    return pd.DataFrame(rows)


def test_candlestick_reconcile_eligible_equals_computable_plus_excluded():
    from engines.candlestick_board import build_candlestick_boards
    r = build_candlestick_boards(_prices())
    assert r["eligible"] == 4
    assert r["computable"] == 1
    assert r["excluded_flat_range"] == 1
    assert r["excluded_invalid_price"] == 1
    assert r["excluded_incomplete_ohlc"] == 1
    assert r["eligible"] == (r["computable"] + r["excluded_flat_range"]
                             + r["excluded_invalid_price"]
                             + r["excluded_incomplete_ohlc"])


def test_volume_reconcile():
    from engines.volume_event_board import build_volume_event_boards
    r = build_volume_event_boards(_prices())
    assert r["eligible"] == 4
    assert r["excluded_invalid_price"] == 1
    assert r["excluded_incomplete_ohlc"] == 1
    assert r["eligible"] == (r["computable"] + r["excluded_invalid_price"]
                             + r["excluded_incomplete_ohlc"])


def _qfii_payload(date="20261229"):
    return {"stat": "OK", "date": date,
            "fields": ["證券代號", "證券名稱", "全體外資及陸資持有股數",
                       "全體外資及陸資持股比率"],
            "data": [["2330", "台積電", "18,000,000,000", "69.50"],
                     ["2317", "鴻海", "5,000,000,000", "36.20"]]}


def test_qfii_fetch_falls_back_to_published_day(monkeypatch):
    import engines.market_boards as mb
    calls = []

    def getter(url, timeout=20):
        calls.append(url)
        if "20261230" in url:
            return {"stat": "很抱歉，沒有符合條件的資料!", "data": []}
        return _qfii_payload()

    monkeypatch.setattr(mb, "_normalize_date", lambda v: "20261230")
    r = mb.fetch_qfii_rows(getter=getter)
    assert r["status"] == "ok" and len(r["rows"]) == 2
    assert r["date"] == "20261229" and "fallback_note" in r


def test_ensure_qfii_snapshot_writes_and_skips(tmp_path, monkeypatch):
    import engines.market_boards as mb
    from engines.snapshot_schedule import (board_snapshot_changes,
                                           ensure_qfii_snapshot)
    db = str(tmp_path / "t.db")
    monkeypatch.setattr(mb, "fetch_qfii_rows", lambda date=None, **k: {
        "status": "ok", "source": "test", "date": "20261229",
        "rows": mb.parse_qfii_rows(_qfii_payload())})
    r1 = ensure_qfii_snapshot(db_path=db, expected_date="2026-12-29")
    assert r1["status"] == "ok" and r1["rows"] == 2
    assert r1["snapshot_dates"] == 1
    # 已有應有日快照：跳過不重抓
    r2 = ensure_qfii_snapshot(db_path=db, expected_date="2026-12-29")
    assert r2["status"] == "skipped_existing"
    ch = board_snapshot_changes("qfii", db_path=db)
    assert ch["status"] == "accumulating"
    assert ch["snapshot_dates"] == ["2026-12-29"]
    assert ch["snapshot_counts"]["2026-12-29"] == 2


def test_trend_universe_attrs(tmp_path):
    import sqlite3
    db = str(tmp_path / "t.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT,"
                 " close REAL, volume REAL)")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT,"
                 " is_etf INTEGER)")
    dates = pd.bdate_range("2026-01-01", periods=130).strftime("%Y-%m-%d")
    for ticker, n in (("1111", 130), ("2222", 90), ("3333", 85)):
        for i, d in enumerate(dates[-n:]):
            conn.execute("INSERT INTO stock_prices VALUES (?,?,?,?)",
                         (ticker, d, 10 + i * 0.01, 1000))
        conn.execute("INSERT INTO stock_directory VALUES (?,?,0)",
                     (ticker, ticker))
    conn.commit(); conn.close()
    from engines.trend_signals import scan_cached_strength
    scan = scan_cached_strength(db_path=db)
    uni = scan.attrs["universe"]
    assert uni["total"] == 3 and uni["bars_ge_120"] == 1
    assert uni["bars_80_119"] == 2
    assert uni["total"] - uni["bars_ge_120"] == uni["bars_80_119"]
