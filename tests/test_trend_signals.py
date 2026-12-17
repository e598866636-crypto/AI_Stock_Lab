import pandas as pd
from engines.trend_signals import classify_strength, compute_trend_markers, scan_cached_strength


def _df(scores):
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=len(scores)),
        "close": [100.0] * len(scores),
        "sma_60": [90.0] * len(scores),
        "trend_score": scores,
    })


def test_buy_marker_on_cross_up():
    out = compute_trend_markers(_df([60, 65, 72, 75]))
    assert list(out["marker"]) == ["", "", "B", ""]


def test_sell_marker_on_cross_down():
    out = compute_trend_markers(_df([60, 50, 44, 40]))
    assert list(out["marker"]) == ["", "", "S", ""]


def test_classify():
    assert classify_strength(_df([80])) == "強勢"
    assert classify_strength(_df([30])) == "弱勢"
    assert classify_strength(_df([55])) == "中性"


def test_scan_excludes_etf(tmp_path):
    import sqlite3
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, close REAL)")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT, is_etf INTEGER)")
    dates = pd.date_range("2026-01-01", periods=100).strftime("%Y-%m-%d")
    for code, name, is_etf in [("2412", "中華電", 0), ("00686R", "群益臺灣加權反1", 1), ("0050", "元大台灣50", None)]:
        conn.executemany("INSERT INTO stock_prices VALUES (?,?,?)",
                         [(code, d, 100.0 + i * 0.1) for i, d in enumerate(dates)])
        conn.execute("INSERT INTO stock_directory VALUES (?,?,?)", (code, name, is_etf))
    conn.commit(); conn.close()
    out = scan_cached_strength(str(db))
    assert list(out["代號"]) == ["2412"]
    out_all = scan_cached_strength(str(db), exclude_etf=False)
    assert set(out_all["代號"]) == {"2412", "00686R", "0050"}
