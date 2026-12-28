# -*- coding: utf-8 -*-
"""v2.9.55 程式自動更新：日期邏輯與觸發決策測試。"""
from datetime import datetime, timezone

import pandas as pd

from engines.auto_data_sync_engine import AutoDataSyncEngine
from engines.auto_update import (
    auto_update_decision,
    expected_latest_trading_day,
    next_expected_update,
)

# 2026-12-21 是週一，2026-12-18 週五，2026-12-19/20 週末


def test_expected_day_after_close_includes_today():
    assert expected_latest_trading_day(datetime(2026, 12, 21, 16, 2)).isoformat() == "2026-12-21"
    assert expected_latest_trading_day(datetime(2026, 12, 21, 13, 30)).isoformat() == "2026-12-21"


def test_expected_day_before_close_is_prev_trading_day():
    assert expected_latest_trading_day(datetime(2026, 12, 21, 12, 58)).isoformat() == "2026-12-18"
    assert expected_latest_trading_day(datetime(2026, 12, 21, 9, 0)).isoformat() == "2026-12-18"


def test_expected_day_weekend_is_friday():
    assert expected_latest_trading_day(datetime(2026, 12, 19, 20, 0)).isoformat() == "2026-12-18"
    assert expected_latest_trading_day(datetime(2026, 12, 20, 8, 0)).isoformat() == "2026-12-18"


def test_expected_day_timezone_aware_input():
    # UTC 08:02 = 台北 16:02（已收盤）
    assert expected_latest_trading_day(
        datetime(2026, 12, 21, 8, 2, tzinfo=timezone.utc)).isoformat() == "2026-12-21"
    # UTC 04:58 = 台北 12:58（未收盤）
    assert expected_latest_trading_day(
        datetime(2026, 12, 21, 4, 58, tzinfo=timezone.utc)).isoformat() == "2026-12-18"


def test_next_expected_update():
    assert next_expected_update(datetime(2026, 12, 21, 9, 0)) == datetime(2026, 12, 21, 13, 30)
    assert next_expected_update(datetime(2026, 12, 21, 16, 0)) == datetime(2026, 12, 22, 13, 30)
    assert next_expected_update(datetime(2026, 12, 18, 16, 0)) == datetime(2026, 12, 21, 13, 30)


def test_decision_empty_cache_runs_bounded_rounds():
    d = auto_update_decision(0, None, now=datetime(2026, 12, 21, 16, 2))
    assert d["should_run"] is True
    assert d["rounds"] == 3  # ceil(850/300)=3，上限 3
    assert d["cache_gap"] == 850


def test_decision_partial_cache_rounds():
    d = auto_update_decision(594, "2026-12-18", now=datetime(2026, 12, 21, 16, 2))
    assert d["should_run"] is True
    assert d["rounds"] == 3  # v2.9.62 快取不足規劃滿 3 輪，達標提前停
    assert d["stale"] is True


def test_decision_fresh_full_cache_no_run():
    d = auto_update_decision(1194, "2026-12-21", now=datetime(2026, 12, 21, 16, 2))
    assert d["should_run"] is False
    assert d["need"] is False
    assert d["rounds"] == 0


def test_decision_stale_full_cache_one_round():
    # 12/21 16:02 情境：快取 1194 但資料停在 12/18
    d = auto_update_decision(1194, "2026-12-18", now=datetime(2026, 12, 21, 16, 2))
    assert d["should_run"] is True
    assert d["rounds"] == 1
    assert d["expected_date"] == "2026-12-21"


def test_decision_before_close_not_stale():
    d = auto_update_decision(1194, "2026-12-18", now=datetime(2026, 12, 21, 12, 58))
    assert d["should_run"] is False


def test_decision_session_guard_no_rerun():
    d = auto_update_decision(0, None, now=datetime(2026, 12, 21, 16, 2),
                             already_attempted=True)
    assert d["should_run"] is False
    assert d["rounds"] == 0
    assert d["planned_rounds"] == 3


def test_decision_stale_throttle_across_sessions():
    d = auto_update_decision(1194, "2026-12-18", now=datetime(2026, 12, 21, 16, 2),
                             last_attempt_at="2026-12-21T15:00:00")
    assert d["should_run"] is False
    assert d["throttled"] is True
    # 超過 6 小時可再試
    d2 = auto_update_decision(1194, "2026-12-18", now=datetime(2026, 12, 21, 22, 0),
                              last_attempt_at="2026-12-21T15:00:00")
    assert d2["should_run"] is True
    # 快取不足不受節流
    d3 = auto_update_decision(0, None, now=datetime(2026, 12, 21, 16, 2),
                              last_attempt_at="2026-12-21T15:00:00")
    assert d3["should_run"] is True


def _frame(dates):
    return pd.DataFrame({
        "Open": [100.0] * len(dates), "High": [105.0] * len(dates),
        "Low": [98.0] * len(dates), "Close": [102.0] * len(dates),
        "Volume": [1000] * len(dates),
    }, index=pd.to_datetime(dates))


def test_symbol_columns_includes_today_after_close():
    # 12/21 16:02 同步必須納入 12/21 收盤列（舊版 17:30 門檻會排除）
    result = AutoDataSyncEngine._symbol_columns(
        _frame(["2026-12-18", "2026-12-21"]), "2330.TW", 1,
        now=datetime(2026, 12, 21, 16, 2))
    assert result["date"].tolist() == ["2026-12-18", "2026-12-21"]
    assert result.attrs["source_stats"]["partial_current_day_rows"] == 0


def test_symbol_columns_excludes_today_before_close():
    result = AutoDataSyncEngine._symbol_columns(
        _frame(["2026-12-18", "2026-12-21"]), "2330.TW", 1,
        now=datetime(2026, 12, 21, 12, 58))
    assert result["date"].tolist() == ["2026-12-18"]
    assert result.attrs["source_stats"]["partial_current_day_rows"] == 1
