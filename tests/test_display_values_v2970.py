"""v2.9.70 子任務C：資料管理/市場總覽缺值顯示、待更新判定、日期口徑。

鎖定：永不顯示 nan/None 字串；已達門檻不得標待更新；
最新日K（盤中估計）與應有收盤日分開。
"""
import math

import pandas as pd
import pytest

from engines.ui_format_helpers import (
    display_count, display_value, is_missing_display, latest_date_display,
    resolve_source_display_status, sanitize_display_rows, source_status_label,
)

MISSING = [None, float("nan"), float("inf"), "nan", "NaN", "None", "none",
           "NaT", "", "  ", pd.NaT, pd.NA]


@pytest.mark.parametrize("val", MISSING)
def test_missing_never_renders_nan_or_none(val):
    assert is_missing_display(val)
    for out in (display_value(val), display_count(val),
                display_value(val, missing="未知")):
        assert out.lower() not in {"nan", "none", "nat", "inf"}
    assert display_value(val) == "缺項"
    assert display_count(val) == "缺項"  # 未知不冒充 0


def test_zero_and_false_are_not_missing():
    assert not is_missing_display(0)
    assert display_count(0) == "0"
    assert display_value(False) == "否"
    assert display_value(True) == "是"
    assert display_count(297) == "297"
    assert display_count(1234.0, suffix=" 檔") == "1,234 檔"
    assert display_value(300.0) == "300"


def test_sanitize_rows_dataframe_has_no_nan_none_cells():
    rows = [{"資料源": "a", "筆數": None, "日期": float("nan")},
            {"資料源": "b", "筆數": 300, "日期": "2026-12-24"}]
    df = pd.DataFrame(sanitize_display_rows(rows))
    assert df.iloc[0].tolist() == ["a", "缺項", "缺項"]
    assert df.iloc[1].tolist() == ["b", "300", "2026-12-24"]
    assert not df.isna().any().any()


def test_due_not_mislabeled_when_date_reached_expected_close():
    src = {"source_key": "stock_directory", "status": "due",
           "source_data_date": "2026-12-24"}
    assert resolve_source_display_status(src, expected_date="2026-12-24") == "fresh"
    assert source_status_label("fresh") == "正常"
    # 資料日期落後應有收盤日 -> 真待更新，保留
    assert resolve_source_display_status(
        {**src, "source_data_date": "2026-12-23"},
        expected_date="2026-12-24") == "due"
    # 無法證明達標（缺日期/缺應有日）不猜測
    assert resolve_source_display_status(
        {**src, "source_data_date": None}, expected_date="2026-12-24") == "due"
    assert resolve_source_display_status(src, expected_date=None) == "due"
    assert resolve_source_display_status(
        {**src, "source_data_date": "nan"}, expected_date="2026-12-24") == "due"


def test_stock_prices_due_requires_cache_threshold_too():
    src = {"source_key": "auto_stock_prices", "status": "due",
           "source_data_date": "2026-12-24"}
    # 日期達標但快取 297 < 850 門檻 -> 仍待更新（覆蓋不足）
    assert resolve_source_display_status(
        src, expected_date="2026-12-24", cached_tickers=297) == "due"
    assert resolve_source_display_status(
        src, expected_date="2026-12-24", cached_tickers=850) == "fresh"
    assert resolve_source_display_status(
        src, expected_date="2026-12-24", cached_tickers=float("nan")) == "due"


@pytest.mark.parametrize("status", ["error", "stale", "degraded", "unknown",
                                    "blocked", "running", None, "nan"])
def test_non_due_statuses_never_upgraded(status):
    src = {"source_key": "stock_directory", "status": status,
           "source_data_date": "2026-12-24"}
    out = resolve_source_display_status(src, expected_date="2026-12-24")
    assert out != "fresh"
    assert source_status_label(status).lower() not in {"nan", "none"}


def test_latest_date_display_distinguishes_intraday_vs_expected_close():
    intra = latest_date_display("2026-12-28", "2026-12-24")  # 盤前/盤中當日估計
    assert intra["kind"] == "intraday_estimate"
    assert "盤中估計" in intra["label"] and "應有收盤日 2026-12-24" in intra["caption"]
    closed = latest_date_display("2026-12-24", "2026-12-24")
    assert closed["kind"] == "closed" and closed["label"] == "已收盤"
    lag = latest_date_display("2026-12-23", "2026-12-24")
    assert lag["kind"] == "lagging"
    for bad in (None, "nan", "None", float("nan")):
        out = latest_date_display(bad, "2026-12-24")
        assert out["latest"] == "未知" and out["kind"] == "unknown"
        assert "nan" not in out["caption"].lower()
