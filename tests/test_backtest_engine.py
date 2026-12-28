# -*- coding: utf-8 -*-
"""BacktestEngine 的資料防護、撮合延遲與交易成本回歸測試（合成資料，無網路）。"""
import os
import sys

import numpy as np
import pandas as pd
import pytest

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.backtest_engine import BacktestEngine


def bars(opens, closes=None, scores=None):
    closes = closes or opens
    scores = scores or [80.0] * len(opens)
    rows = []
    for i, (o, c, score) in enumerate(zip(opens, closes, scores)):
        rows.append({
            "date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=i),
            "open": float(o), "high": float(max(o, c) * 1.01),
            "low": float(min(o, c) * 0.99), "close": float(c),
            "ai_score": float(score), "volume": 1_000_000,
        })
    return pd.DataFrame(rows)


def test_empty_input_fails_with_actionable_error():
    with pytest.raises(ValueError, match="回測資料為空"):
        BacktestEngine.run_backtest(pd.DataFrame())


def test_invalid_ohlc_fails_before_backtest():
    df = bars([10, 11], scores=[80, 80])
    df.loc[0, "high"] = 5
    with pytest.raises(ValueError, match="high 不可小於 low|open/close 必須落在"):
        BacktestEngine.run_backtest(df)


def test_execution_lag_delays_buy_and_sell_to_requested_bar_count():
    # 第0根出現買進訊號，lag=2 應於第2根開盤才買；第3根出現賣出訊號，應於第5根開盤賣。
    df = bars([9, 10, 12, 13, 14, 15], scores=[80, 80, 80, 40, 40, 40])
    result_df, summary = BacktestEngine.run_backtest(
        df, initial_capital=100_000, buy_fee_pct=0, sell_fee_pct=0,
        sell_tax_pct=0, use_atr_exit=False, execution_lag=2, slippage_bps=0,  # v2.9.89 預設5bps，本測隔離成本
    )
    # 沒有持倉的前兩根 K 棒權益維持 100,000；買進後權益直到第三根後才隨價格上升。
    assert result_df["equity"].iloc[1] == pytest.approx(100_000)
    assert result_df["equity"].iloc[2] == pytest.approx(100_000)
    assert result_df["equity"].iloc[3] > 100_000
    assert result_df["equity"].iloc[5] == pytest.approx(125_000)
    assert summary["total_trades"] == 1


def test_net_trade_statistics_include_entry_and_exit_costs():
    df = bars([9, 10, 11, 12], scores=[80, 80, 40, 40])
    _, summary = BacktestEngine.run_backtest(
        df, initial_capital=1_000, buy_fee_pct=0.01, sell_fee_pct=0.01,
        sell_tax_pct=0.01, use_atr_exit=False, slippage_bps=0,
    )
    # 買進10元，賣出12元；費用及稅合計後，淨報酬應低於20%的價格毛報酬。
    assert summary["gross_expectancy_pct"] == 20.0
    assert summary["expectancy_pct"] < summary["gross_expectancy_pct"]
    assert summary["expectancy_pct"] == pytest.approx(16.424, abs=0.01)
    assert summary["total_fees_paid"] > 0


def test_win_rate_uses_net_result_not_gross_price_change():
    # 價格雖然上漲0.5%，但手續費與證交稅高於毛利，這筆交易應視為淨虧損。
    df = bars([9, 10, 10.05, 10.05], scores=[80, 80, 40, 40])
    _, summary = BacktestEngine.run_backtest(
        df, initial_capital=1_000, buy_fee_pct=0.01, sell_fee_pct=0.01,
        sell_tax_pct=0.01, use_atr_exit=False,
    )
    assert summary["gross_expectancy_pct"] > 0
    assert summary["expectancy_pct"] < 0
    assert summary["win_rate"] == 0.0


def test_invalid_execution_lag_rejected():
    with pytest.raises(ValueError, match="execution_lag"):
        BacktestEngine.run_backtest(bars([10, 11]), execution_lag=0)


def test_slippage_reduces_return():
    import pandas as pd
    from engines.backtest_engine import BacktestEngine
    n = 30
    df = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=n, freq="B"),
        "open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
        "close": [100.0] * n,
        "ai_score": [80] * 5 + [30] * (n - 5),
        "volume": [10_000_000] * n,
    })
    no_slip = BacktestEngine.run_backtest(df, slippage_bps=0)
    slip = BacktestEngine.run_backtest(df, slippage_bps=50)
    assert slip[1]["final_equity"] < no_slip[1]["final_equity"]
