"""v2.9.77：回測漲跌停未成交/成本拆解、因子IC非重疊與多重檢定、同步文件。"""
import pathlib

import numpy as np
import pandas as pd

from engines.backtest_engine import BacktestEngine
from research.factor_ic import (daily_ic_series, daily_rank_ic,
                                ic_significance, multiple_testing_labels)

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _df(rows):
    return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close",
                                       "volume", "ai_score"])


def test_limit_up_locked_buy_unfilled():
    # 訊號日 score 高，隔日一字漲停（100->110 高=低）買單未成交
    df = _df([
        ("2026-01-05", 100, 101, 99, 100, 10000, 80),
        ("2026-01-06", 110, 110, 110, 110, 100, 80),
        ("2026-01-07", 111, 112, 110, 111, 10000, 40),
        ("2026-01-08", 111, 112, 110, 111, 10000, 40),
    ])
    _, s = BacktestEngine.run_backtest(df)
    assert s["unfilled_count"] >= 1
    assert s["unfilled_trades"][0]["reason"] == "limit_up_locked_unfilled"
    assert s["execution_assumptions"]["assume_limit_lock_unfilled"] is True
    # 關閉假設則照常成交
    _, s2 = BacktestEngine.run_backtest(df, assume_limit_lock_unfilled=False)
    assert s2["unfilled_count"] == 0


def test_limit_down_locked_sell_unfilled_and_cost_breakdown():
    df = _df([
        ("2026-01-05", 100, 101, 99, 100, 100000, 80),
        ("2026-01-06", 100, 101, 99, 100, 100000, 80),
        ("2026-01-07", 100, 101, 99, 100, 100000, 40),
        ("2026-01-08", 90, 90, 90, 90, 100, 40),   # 一字跌停賣不出
        ("2026-01-09", 91, 92, 90, 91, 100000, 40),
        ("2026-01-10", 91, 92, 90, 91, 100000, 40),
    ])
    _, s = BacktestEngine.run_backtest(df, slippage_bps=5)
    assert any(u["reason"] == "limit_down_locked_unfilled"
               for u in s["unfilled_trades"])
    cb = s["cost_breakdown"]
    assert cb["slippage_bps"] == 5
    assert cb["sell_tax_pct"] == 0.30
    assert cb["cost_drag_pct_of_initial"] is not None


def _panel(n_days=40, n_stocks=10):
    rng = np.random.default_rng(7)
    rows = []
    dates = pd.bdate_range("2026-01-05", periods=n_days)
    for d in dates:
        f = rng.normal(size=n_stocks)
        for j in range(n_stocks):
            rows.append({"date": d, "ticker": f"T{j}", "ai_score": f[j],
                         "fwd5": f[j] * 0.01 + rng.normal(scale=0.001),
                         "fwd20": rng.normal(scale=0.01)})
    return pd.DataFrame(rows)


def test_non_overlapping_ic_uses_fewer_days():
    panel = _panel()
    full = daily_ic_series(panel, "ai_score", 5)
    no = daily_ic_series(panel, "ai_score", 5, non_overlapping=True)
    assert len(no) < len(full)
    assert len(no) == int(np.ceil(len(full) / 5))
    assert daily_rank_ic(panel, "ai_score", 5, True) > 0.5
    sig = ic_significance(no)
    assert sig["n_days"] == len(no) and sig["p_value"] < 0.05


def test_multiple_testing_labels():
    labels = multiple_testing_labels({"a": 0.001, "b": 0.04, "c": 0.5,
                                      "d": float("nan")})
    assert labels["a"]["bonferroni_significant"] is True
    assert labels["b"]["raw_significant"] is True
    assert labels["b"]["bonferroni_significant"] is False
    assert labels["c"]["bh_significant"] is False
    assert labels["d"]["raw_significant"] is False


def test_dashboard_program_sync_doc_exists():
    doc = ROOT / "docs" / "DASHBOARD_PROGRAM_SYNC_v2.9.76.md"
    text = doc.read_text(encoding="utf-8")
    for kw in ["法人連續買賣超", "PC ratio", "趨勢強度指數", "連買連賣",
               "同步檢查清單"]:
        assert kw in text
