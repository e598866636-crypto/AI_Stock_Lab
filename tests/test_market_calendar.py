# -*- coding: utf-8 -*-
"""v2.9.62 台股假日曆與 expected session 邊界測試。"""
from datetime import date, datetime

from engines.auto_update import (auto_update_decision,
                                 expected_latest_trading_day,
                                 next_expected_update)
from engines.market_calendar import (is_trading_day, next_trading_day,
                                     prev_trading_day)


def test_holidays_not_trading_days():
    assert not is_trading_day(date(2026, 12, 25))   # 行憲紀念日（週五）
    assert not is_trading_day(date(2027, 1, 1))     # 元旦
    assert not is_trading_day(date(2027, 2, 5))     # 農曆除夕
    assert not is_trading_day(date(2026, 12, 26))   # 週六
    assert is_trading_day(date(2026, 12, 24))
    assert is_trading_day(date(2026, 12, 28))


def test_expected_day_skips_constitution_day():
    # 雲端實測 bug：12/28 開啟誤判應有 12/25；正確應有 12/24（收盤前）
    assert expected_latest_trading_day(
        datetime(2026, 12, 28, 10, 41)).isoformat() == "2026-12-24"
    # 12/25 假日當天（即使收盤後）應有 12/24
    assert expected_latest_trading_day(
        datetime(2026, 12, 25, 16, 0)).isoformat() == "2026-12-24"
    # 12/28 收盤後應有 12/28
    assert expected_latest_trading_day(
        datetime(2026, 12, 28, 13, 30)).isoformat() == "2026-12-28"


def test_expected_day_lunar_new_year_and_new_year():
    # 2027 春節封關 2/1，2/2-2/10 休市，2/11 開紅盤收盤前應有 2/1
    assert expected_latest_trading_day(
        datetime(2027, 2, 11, 9, 0)).isoformat() == "2027-02-01"
    assert expected_latest_trading_day(
        datetime(2027, 2, 8, 16, 0)).isoformat() == "2027-02-01"
    # 2026/12/31 收盤後應有 12/31；2027/1/1 假日應有 2026/12/31
    assert expected_latest_trading_day(
        datetime(2027, 1, 1, 16, 0)).isoformat() == "2026-12-31"
    assert prev_trading_day(date(2027, 1, 4)) == date(2026, 12, 31)
    assert next_trading_day(date(2026, 12, 24)) == date(2026, 12, 28)


def test_next_expected_update_skips_holiday():
    # 12/24 收盤後 → 下一個交易日 12/28 13:30（跳過 12/25 假日與週末）
    assert next_expected_update(datetime(2026, 12, 24, 16, 0)) == \
        datetime(2026, 12, 28, 13, 30)
    # 12/25 假日 → 12/28 13:30
    assert next_expected_update(datetime(2026, 12, 25, 9, 0)) == \
        datetime(2026, 12, 28, 13, 30)


def test_decision_insufficient_cache_plans_max_rounds_not_throttled():
    # 快取 298 檔（雲端實測停滯點）：規劃滿 3 輪、節流不擋
    d = auto_update_decision(298, "2026-12-24", now=datetime(2026, 12, 28, 10, 41),
                             last_attempt_at="2026-12-28T10:00:00")
    assert d["should_run"] is True
    assert d["rounds"] == 3
    assert d["throttled"] is False
    assert d["expected_date"] == "2026-12-24"
    assert d["stale"] is False  # 資料到 12/24 即新鮮，僅覆蓋不足
