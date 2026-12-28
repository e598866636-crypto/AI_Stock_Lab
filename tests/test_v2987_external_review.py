"""v2.9.87 外部檢視吸收：董監 db_path、種子DB、回測成本、訊號帳本、路徑集中。"""
import inspect
import sqlite3

import pandas as pd

from engines.backtest_engine import BacktestEngine
from engines.chip_engine import ChipEngine


def test_insider_default_cache_path_no_nameerror(monkeypatch, tmp_path):
    # 預設 use_cache=True 路徑原丟 NameError（db_path 未定義）
    sig = inspect.signature(ChipEngine._fetch_insider_holdings_full)
    assert "db_path" in sig.parameters
    assert "db_path" in inspect.signature(ChipEngine.get_insider_holdings).parameters
    db = str(tmp_path / "t.db")
    monkeypatch.setattr(ChipEngine, "_get_with_retry",
                        classmethod(lambda cls, url, params=None, timeout=10: (_ for _ in ()).throw(ConnectionError("offline"))))
    df = ChipEngine._fetch_insider_holdings_full(db_path=db)  # 預設 use_cache
    assert df.empty  # 連線失敗明示空表，不丟 NameError


def test_seed_db_bootstrap_no_overwrite(tmp_path):
    from engines.seed_bootstrap import ensure_seed_db
    seed = tmp_path / "seed.db"; seed.write_bytes(b"seed")
    target = tmp_path / "data" / "tqai.db"
    assert ensure_seed_db(db_path=str(target), seed_db_path=str(seed))["status"] == "ok"
    target.write_bytes(b"user-records")
    assert ensure_seed_db(db_path=str(target), seed_db_path=str(seed))["status"] == "skipped"
    assert target.read_bytes() == b"user-records"  # 不洗掉使用者紀錄


def _df():
    n = 60
    return pd.DataFrame({"date": pd.date_range("2026-01-01", periods=n),
                         "open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
                         "close": [100.0] * n, "volume": [100000] * n,
                         "ai_score": [80.0] * 30 + [40.0] * 30})


def test_backtest_defaults_slippage_and_tax():
    sig = inspect.signature(BacktestEngine.run_backtest)
    assert sig.parameters["slippage_bps"].default == 5.0
    _, rep_stock = BacktestEngine.run_backtest(_df())
    _, rep_etf = BacktestEngine.run_backtest(_df(), instrument_type="etf")
    assert rep_stock["cost_breakdown"]["sell_tax_pct"] == 0.30
    assert rep_etf["cost_breakdown"]["sell_tax_pct"] == 0.10
    assert rep_stock["cost_breakdown"]["slippage_bps"] == 5.0


def test_signal_ledger_freeze_and_reconcile(tmp_path):
    from engines.signal_ledger import freeze_signals, reconcile
    db = str(tmp_path / "t.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL,is_intraday_estimate INTEGER DEFAULT 0,PRIMARY KEY(ticker,date))")
    for i in range(1, 26):
        conn.execute("INSERT INTO stock_prices VALUES('2330',?,0,0,0,?,0,0)",
                     (f"2026-01-{i:02d}", 100.0 + i))
    conn.commit(); conn.close()
    r = freeze_signals([{"code": "2330", "score": 80, "close_price": 100.0}], "2026-01-01", db_path=db)
    assert r["frozen"] == 1
    r2 = freeze_signals([{"code": "2330", "score": 1, "close_price": 1.0}], "2026-01-01", db_path=db)
    assert r2["skipped_existing"] == 1  # 凍結不覆寫
    out = reconcile(db_path=db)
    assert out["reconciled_5d"] == 1 and out["reconciled_20d"] == 1
    conn = sqlite3.connect(db)
    ret5, ret20 = conn.execute("SELECT ret_5d,ret_20d FROM signal_ledger").fetchone()
    assert abs(ret5 - 0.06) < 1e-9 and abs(ret20 - 0.21) < 1e-9


def test_no_hardcoded_relative_db_path():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for p in [root / "app.py", *root.glob("engines/*.py")]:
        assert 'connect("data/tqai.db")' not in p.read_text(encoding="utf-8"), p
    from engines.config import DEFAULT_DB_PATH
    assert DEFAULT_DB_PATH.endswith(".db")  # 測試環境 TQAI_DB_PATH 覆寫
