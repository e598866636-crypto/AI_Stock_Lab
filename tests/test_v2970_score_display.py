"""v2.9.70-D：實驗評分實際滿分／未評層、法人參與度、資料品質扣分。"""
import numpy as np
import pandas as pd

from engines.breakout_engine import BreakoutEngine
from engines.canslim_engine import CanslimEngine
from engines.evidence_engine import EvidenceEngine
from engines.momentum_engine import MomentumEngine
from engines.stock_academy_engine import StockAcademyEngine
from engines.ui_format_helpers import (
    EXPERIMENTAL_SCORE_WARNING,
    format_percent_value,
    institutional_participation_display,
)


def _ohlcv(n=260):
    close = np.linspace(50, 100, n)
    return pd.DataFrame({
        "date": pd.bdate_range("2025-01-01", periods=n),
        "open": close, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": np.full(n, 1_000_000.0),
        "sma_20": close * 0.98, "sma_60": close * 0.95,
        "sma_120": close * 0.92, "sma_200": close * 0.90,
        "rvol": 1.5, "macd_hist": 0.5, "rsi_14": 65.0,
        "obv": np.arange(n, dtype=float), "obv_sma": np.arange(n, dtype=float) - 1,
    })


# --- 1. 五套滿分文案 ---
def test_warning_lists_actual_maxima_not_five_times_100():
    assert "五套 100 分" not in EXPERIMENTAL_SCORE_WARNING
    for token in ("84", "75", "65", "70", "97", "未評"):
        assert token in EXPERIMENTAL_SCORE_WARNING


def test_momentum_effective_max_unscored_layers():
    df = _ohlcv()
    out = MomentumEngine.add_momentum_score(df)
    assert out["momentum_effective_max_score"].iloc[-1] == 75  # 100-15-10
    assert "RS Rank" in out["momentum_unscored_layers"].iloc[-1]
    assert not out["momentum_score_complete"].iloc[-1]

    out = MomentumEngine.add_momentum_score(df, rs_rating=95)
    assert out["momentum_effective_max_score"].iloc[-1] == 90
    out = MomentumEngine.add_momentum_score(df, relative_volume_percentile=95)
    assert out["momentum_effective_max_score"].iloc[-1] == 85
    out = MomentumEngine.add_momentum_score(
        df, rs_rating=95, relative_volume_percentile=95)
    assert out["momentum_effective_max_score"].iloc[-1] == 100
    assert out["momentum_unscored_layers"].iloc[-1] == ""
    # 歷史列無跨股票排名，實際滿分仍 75
    assert out["momentum_effective_max_score"].iloc[0] == 75


def test_breakout_unscored_chip_reduces_effective_max():
    df = _ohlcv()
    r = BreakoutEngine.analyze(df)  # 題材/基本面未評 + 無籌碼
    assert r["effective_max_score"] == 45  # 100-20-15-20
    assert "法人主力籌碼" in r["unscored_layers"]
    chip = {"status": "ok",
            "institutional": {"foreign_net": 1000},
            "margin": {"margin_change": -1, "short_change": 1}}
    r = BreakoutEngine.analyze(df, chip_report=chip)
    assert r["effective_max_score"] == 65
    chip_partial = {"status": "ok", "institutional": {"foreign_net": 1000}}
    r = BreakoutEngine.analyze(df, chip_report=chip_partial)
    assert r["effective_max_score"] == 55


def test_canslim_missing_letters_and_etf_max():
    df = _ohlcv()
    r = CanslimEngine.analyze(df)  # 無基本面/籌碼/RS/市場狀態
    assert r["design_max_score"] == 100 and r["effective_max_score"] == 100
    assert set(r["missing_letters"]) >= {"C", "A", "L", "I", "M"}
    assert r["letters"]["L"]["scored"] is False
    r_etf = CanslimEngine.analyze(
        df, fundamental_report={"status": "not_applicable"})
    assert r_etf["effective_max_score"] == 70
    assert r_etf["unscored_letters"] == ["C", "A"]


# --- 3. academy 實際滿分 ---
def test_academy_effective_max_fast_and_full():
    df = _ohlcv()
    out = StockAcademyEngine.add_academy_score(df)  # 快速模式
    # 市場20+基本面中性10+技術20+籌碼代理8+財務中性10
    assert out["academy_effective_max_score"].iloc[-1] == 68
    assert "基本面" in out["academy_unscored_dimensions"].iloc[-1]
    assert not out["academy_score_complete"].iloc[-1]

    fund = {"status": "ok",
            "snapshot": {"eps_ttm": 5, "pe_ttm": 15, "revenue_growth_yoy": 0.2,
                         "price_to_book": 2, "gross_margin": 0.4,
                         "operating_margin": 0.2, "roa": 0.1, "roe": 0.2,
                         "debt_ratio_pct": 30},
            "inventory_receivables_check": {"status": "ok", "risk_flag": False}}
    chip = {"status": "ok", "institutional": {"foreign_net": 1, "trust_net": 1},
            "margin": {"margin_change": -1, "short_change": 1}}
    out = StockAcademyEngine.add_academy_score(
        df, chip_report=chip, fundamental_report=fund)
    assert out["academy_effective_max_score"].iloc[-1] == 97  # 籌碼上限17
    assert out["academy_score_complete"].iloc[-1]
    report = StockAcademyEngine.build_report(
        df, chip_report=chip, fundamental_report=fund)
    assert report["綜合評級"]["實際滿分"] == 97
    assert report["五維度明細"]["籌碼面"]["實際滿分"] == 17


# --- 2. 法人參與度 ---
def test_participation_missing_never_zero_percent():
    assert institutional_participation_display(None, 1_000_000).startswith("缺項")
    assert institutional_participation_display(1000, None).startswith("缺項")
    assert institutional_participation_display(1000, 0).startswith("缺項")
    assert institutional_participation_display(
        1000, 1_000_000, net_date="2026-12-24",
        volume_date="2026-12-23").startswith("缺項")
    for txt in (institutional_participation_display(None, None),):
        assert "0.00%" not in txt


def test_participation_tiny_and_true_zero():
    assert institutional_participation_display(10, 1_000_000) == "<0.01%"
    assert institutional_participation_display(0, 1_000_000) == "0.00%（真值為 0）"
    assert institutional_participation_display(-5000, 1_000_000) == "0.50%"
    assert format_percent_value(None) == "缺項"
    assert format_percent_value(0.001) == "<0.01%"
    assert format_percent_value(-0.001) == ">-0.01%"


# --- 4. evidence 品質/信心 ---
def _evidence_df(cols):
    data = {c: [1.0] * 10 for c in cols}
    data.update({"bull_score": [100.0] * 10, "bear_score": [0.0] * 10,
                 "ai_score": [100.0] * 10})
    return pd.DataFrame(data)


def test_data_quality_missing_cols_deducted_full_denominator():
    full = EvidenceEngine.add_evidence(
        _evidence_df(EvidenceEngine._REQUIRED_COLS))
    assert full["data_quality_pct"].iloc[-1] == 100
    assert full["confidence_pct"].iloc[-1] == 100

    half_cols = EvidenceEngine._REQUIRED_COLS[:7]  # 缺一半欄位
    out = EvidenceEngine.add_evidence(_evidence_df(half_cols))
    assert out["data_quality_pct"].iloc[-1] == 50
    # 信心受品質封頂，不得再 100
    assert out["confidence_pct"].iloc[-1] <= 50
    assert "rsi_14" in out["data_quality_missing_cols"].iloc[-1]


def test_confidence_missing_score_cols_not_neutral_fake():
    df = pd.DataFrame({c: [1.0] * 5 for c in EvidenceEngine._REQUIRED_COLS})
    out = EvidenceEngine.add_evidence(df)  # 無 bull/bear/ai
    assert out["data_quality_pct"].iloc[-1] == 100
    assert out["confidence_pct"].iloc[-1] == 20  # 只剩品質分量 100*0.2


def test_data_quality_nan_values_deducted():
    df = _evidence_df(EvidenceEngine._REQUIRED_COLS)
    df["sma_200"] = np.nan
    df["rvol"] = "bad"
    out = EvidenceEngine.add_evidence(df)
    assert out["data_quality_pct"].iloc[-1] < 100
