"""v2.9.96：策略保存/diff、回測五卡、Bar Replay、PIT 紀律。"""
import sqlite3
from datetime import date, timedelta

import pandas as pd
import pytest

from engines.backtest_report import build_report_cards
from engines.bar_replay import clamp_cursor, replay_slice, replay_stats
from engines.pit_discipline import (asof_filter, monthly_revenue_effective,
                                    quarterly_report_effective,
                                    validate_signal_timing)
from engines.strategy_store import (delete_strategy, diff_tickers,
                                   list_strategies, save_strategy)


def _db(tmp_path):
    path = tmp_path / "t.db"
    sqlite3.connect(path).close()
    return str(path)


def test_strategy_save_list_diff_delete(tmp_path):
    db = _db(tmp_path)
    today = date.today().isoformat()
    save_strategy("五關", {"min_rs": 70}, ["2330", "2317", "2330"], today, db_path=db)
    rows = list_strategies(db_path=db)
    assert rows[0]["tickers"] == ["2330", "2317"]  # 去重保序
    assert rows[0]["params"] == {"min_rs": 70}
    # 同名更新
    save_strategy("五關", {"min_rs": 80}, ["2330", "2454"], today, db_path=db)
    rows = list_strategies(db_path=db)
    assert len(rows) == 1 and rows[0]["count"] == 2
    d = diff_tickers(["2330", "2317"], ["2330", "2454"])
    assert d["added"] == ["2454"] and d["removed"] == ["2317"]
    assert d["kept"] == ["2330"] and d["turnover_pct"] == 50.0
    assert delete_strategy("五關", db_path=db) is True
    assert list_strategies(db_path=db) == []


def test_strategy_rejects_future_run_date(tmp_path):
    future = (date.today() + timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        save_strategy("x", {}, ["2330"], future, db_path=_db(tmp_path))
    with pytest.raises(ValueError):
        save_strategy("  ", {}, [], date.today().isoformat(), db_path=_db(tmp_path))


def test_backtest_five_cards_missing_and_credibility():
    cards = build_report_cards({"total_return": 12.3, "total_trades": 5,
                                "win_rate": 60.0})
    assert len(cards) == 5
    assert cards[0]["items"][0] == ("策略總報酬率", "12.30%")
    assert ("CAGR 年化", "資料不足") in cards[0]["items"]
    assert any("<10" in v for _, v in cards[4]["items"])
    cards30 = build_report_cards({"total_trades": 40})
    assert any("樣本量較足" in v for _, v in cards30[4]["items"])
    assert build_report_cards({})[2]["items"][0] == ("交易筆數", "資料不足")


def _df(n=80):
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=n).strftime("%Y-%m-%d"),
        "open": range(100, 100 + n), "high": range(101, 101 + n),
        "low": range(99, 99 + n), "close": [100.0 + i for i in range(n)],
        "volume": [1000] * n})


def test_bar_replay_no_future_leak():
    df = _df()
    stats = replay_stats(df, 30)
    assert stats["visible_bars"] == 31 and stats["close"] == 130.0
    assert stats["visible_high"] == 131  # 未來高點不揭露
    assert len(replay_slice(df, 30)) == 31
    # 截斷不變性：砍掉未來列，統計不變
    assert replay_stats(df.iloc[:31], 30)["close"] == stats["close"]
    assert replay_stats(df, 10)["ma20"] is None  # 不足明示
    assert clamp_cursor(80, 999) == 79 and clamp_cursor(0, 5) == -1
    assert replay_stats(df.iloc[:0], 0)["status"] == "empty"


def test_pit_rules():
    assert monthly_revenue_effective(2026, 12) == date(2027, 1, 10)
    assert monthly_revenue_effective(2026, 3) == date(2026, 4, 10)
    assert quarterly_report_effective(2026, 4) == date(2027, 3, 31)
    kept, info = asof_filter(
        [{"effective_date": "2026-04-10"}, {"effective_date": "2026-05-10"},
         {"x": 1}], "2026-04-15")
    assert len(kept) == 1
    assert info["excluded_future"] == 1 and info["missing_effective_date"] == 1
    kept2, _ = asof_filter([{"x": 1}], "2026-04-15", strict=False)
    assert len(kept2) == 1
    assert validate_signal_timing("2026-12-29", data_date="2026-12-28",
                                  today="2026-12-29")["ok"]
    assert not validate_signal_timing("2026-12-28", data_date="2026-12-29",
                                      today="2026-12-29")["ok"]
    assert not validate_signal_timing("2027-01-01", today="2026-12-29")["ok"]


def test_signal_ledger_rejects_future(tmp_path):
    from engines.signal_ledger import freeze_signals
    future = (date.today() + timedelta(days=3)).isoformat()
    with pytest.raises(ValueError):
        freeze_signals([{"code": "2330", "score": 80, "close_price": 100}],
                       future, db_path=_db(tmp_path))
