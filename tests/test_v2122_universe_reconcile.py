# -*- coding: utf-8 -*-
"""v2.12.6 母體對帳：非代表日在納入外、趨勢差額分列、一致快照。"""
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_universe_caption_nonrep_outside_eligible():
    from engines.ui_ranking_workspace import universe_caption
    cap = universe_caption({"eligible": 887, "excluded_nonrep": 59})
    assert "候選母體 946" in cap and "納入 887" in cap
    assert "非代表日排除 59" in cap and "非代表日在納入之外" in cap
    cap2 = universe_caption({"eligible": 10, "excluded_stale": 3})
    assert "候選母體 13" in cap2


def test_snapshot_is_consistent_copy(tmp_path):
    from engines.db_snapshot import snapshot_db_path, db_signature
    db = tmp_path / "t.db"
    c = sqlite3.connect(db); c.execute("CREATE TABLE t(x)"); c.execute("INSERT INTO t VALUES(1)"); c.commit(); c.close()
    snap = snapshot_db_path(str(db), db_signature(str(db)))
    # 來源後續寫入不影響已取快照
    c = sqlite3.connect(db); c.execute("INSERT INTO t VALUES(2)"); c.commit(); c.close()
    rows = sqlite3.connect(snap).execute("SELECT x FROM t").fetchall()
    assert rows == [(1,)]


def test_trend_universe_nonrep_split(tmp_path):
    import pandas as pd
    from engines.trend_signals import scan_cached_strength
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,close REAL,volume REAL)")
    conn.execute("CREATE TABLE stock_directory(code TEXT,name TEXT,is_etf INTEGER)")
    dates = pd.bdate_range("2026-01-01", periods=131).strftime("%Y-%m-%d").tolist()
    for ticker, n, end in [("1111", 130, 131), ("2222", 130, 130), ("3333", 119, 131)]:
        for i, d in enumerate(dates[end-n:end]):
            conn.execute("INSERT INTO stock_prices VALUES(?,?,?,?)",
                         (ticker, d, 100 + i * 0.1, 1000))
        conn.execute("INSERT INTO stock_directory VALUES(?,?,0)", (ticker, ticker))
    conn.commit(); conn.close()
    scan = scan_cached_strength(str(db))
    uni = scan.attrs["universe"]
    assert uni["total"] == 3
    assert uni["bars_ge_120_rep"] == 1 and uni["bars_ge_120_nonrep"] == 1
    assert uni["bars_80_119"] == 1
    assert uni["total"] == (uni["bars_ge_120_rep"] + uni["bars_ge_120_nonrep"]
                            + uni["bars_80_119"])


def test_wiring_and_version():
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 126" in ui and "universe_caption" in ui
    assert "snapshot_db_path" in ui and "_snap_path" in ui
    assert "949 vs" not in ui
    assert 'APP_VERSION = "v2.12.6"' in app and "min_logic_version=126" in app
