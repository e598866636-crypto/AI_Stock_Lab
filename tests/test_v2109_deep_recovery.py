# v2.11.0 深度覆蓋恢復加速
from datetime import datetime
from engines.auto_update import auto_update_decision, ROUND_TICKERS, MAX_AUTO_ROUNDS, LOGIC_VERSION
from engines.auto_data_sync_engine import AutoDataSyncEngine as E

def test_capacity_one_interaction():
    assert LOGIC_VERSION == 109 and ROUND_TICKERS == 450 and MAX_AUTO_ROUNDS == 4
    d = auto_update_decision(2473, "2026-12-29", now=datetime(2026,12,30,9,30),
                             lagging_count=0, deep_tickers=66)
    assert d["should_run"] and d["rounds"] == 4 and d["round_tickers"] == 450
    assert d["rounds"] * d["round_tickers"] >= 850 - 66
    assert 1 <= d["estimated_rounds_to_target"] <= 4

def test_shallow_needs_refresh_and_queue():
    item = {"ticker": "2330", "is_etf": 0}
    from engines.auto_update import expected_latest_trading_day
    _exp = expected_latest_trading_day().isoformat()
    dates = {"2330": _exp}
    assert E._needs_refresh(item, dates, depths={"2330": 1}) is True
    assert E._needs_refresh(item, dates, depths={"2330": 300}) is False
    shallow = E._queue_sort_key(item, dates, {"2330": 1})
    missing = E._queue_sort_key({"ticker": "9999", "is_etf": 0}, {}, {})
    deep = E._queue_sort_key(item, dates, {"2330": 300})
    assert shallow < missing < deep
    etf = E._queue_sort_key({"ticker": "0050", "is_etf": 1}, {"0050": _exp}, {"0050": 1})
    assert shallow < etf  # 普通股先於 ETF 加深

def test_bootstrap_classification_source():
    src = open("engines/auto_data_sync_engine.py", encoding="utf-8").read()
    assert "depths.get(item[\"ticker\"], 0)) < cls.DEEP_BARS_MIN" in src
    assert "ThreadPoolExecutor(max_workers=cls.DOWNLOAD_WORKERS)" in src
    assert E.DOWNLOAD_WORKERS == 4 and E.DEEP_BARS_MIN == 120
