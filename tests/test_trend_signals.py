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


def test_scan_new_filter_fields(tmp_path):
    import sqlite3
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, close REAL, volume REAL)")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT, is_etf INTEGER)")
    dates = pd.date_range("2026-01-01", periods=100).strftime("%Y-%m-%d")
    # 收盤 100 定值、量前 95 日 1000 股、近 5 日 2000 股
    vols = [1000.0] * 95 + [2000.0] * 5
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?)",
                     [("2412", d, 100.0, v) for d, v in zip(dates, vols)])
    conn.execute("INSERT INTO stock_directory VALUES ('2412','中華電',0)")
    conn.commit(); conn.close()
    row = scan_cached_strength(str(db)).iloc[0]
    assert row["季線"] == 100.0 and row["乖離季線%"] == 0.0
    assert row["近20日均量"] == 1250.0            # (15*1000+5*2000)/20
    assert row["近20日均成交金額"] == 125_000.0   # 100 元 * 1250 股
    assert row["量能倍數5對20"] == 2.0            # 近5日 2000 / 前20日 1000
    assert row["最新日量比"] == 1.67  # 2000 / 前20日均量1200
