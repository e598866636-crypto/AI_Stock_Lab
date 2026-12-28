"""v2.9.70 追加 E：個股矛盾訊號統一判定 + None/nan 顯示清理。

鎖定：KD 交叉/站上跌破季線年線在 signal_conditions（13 條件）、
evidence、stock_academy、decision 同日同欄位結果一致；缺值顯示
中文缺項，永不漏出 None/nan/N/A。
"""
import numpy as np
import pandas as pd
import pytest

from engines.decision_engine import DecisionEngine
from engines.evidence_engine import EvidenceEngine
from engines.signal_conditions import (
    CONDITIONS, canonical_frame, evaluate_conditions, judge_at, latest_status,
)
from engines.stock_academy_engine import StockAcademyEngine
from engines.ui_display_sanitize import display_text, sanitize_dataframe_for_display


def _df(k_prev=40.0, d_prev=50.0, k=60.0, d=55.0, close=110.0,
        sma60=100.0, sma200=120.0, n=3):
    dates = pd.bdate_range("2026-12-21", periods=n)
    return pd.DataFrame({
        "date": dates,
        "close": [100.0] * (n - 1) + [close],
        "high": [101.0] * (n - 1) + [close + 1],
        "sma_20": [95.0] * n, "sma_60": [sma60] * n,
        "sma_120": [90.0] * n, "sma_200": [sma200] * n,
        "k_9": [k_prev] * (n - 1) + [k], "d_9": [d_prev] * (n - 1) + [d],
        "macd_hist": [0.1] * n, "macd_dif": [0.2] * n, "macd_dea": [0.1] * n,
        "rsi_14": [55.0] * n, "rvol": [1.0] * n,
        "obv": [10.0] * n, "obv_sma": [5.0] * n, "atr_14": [2.0] * n,
        "ema_8": [105.0] * n, "trend_score": [80.0] * n,
    })


def _labels(df):
    return [e["label"] for e in EvidenceEngine.get_evidence_list(df, -1)]


def _academy_technical(df):
    return StockAcademyEngine._score_technical_dimension(df)[1]


def test_kd_golden_cross_consistent_across_engines():
    df = _df()  # prev K<=D, today K>D: 真交叉
    assert judge_at(df)["KD黃金交叉"] is True
    assert latest_status(df)["KD黃金交叉"] is True
    assert "KD 黃金交叉" in _labels(df)
    assert any("KD 黃金交叉（今日）" in d for d in _academy_technical(df))
    cons = DecisionEngine.build_consensus(df.iloc[-1], history_df=df)
    assert cons["signal_judgement"]["KD黃金交叉"] is True


def test_kd_above_d_for_days_is_not_golden_cross():
    # 根因案例：K 已在 D 之上多日，學院舊版誤標黃金交叉、13 條件未觸發
    df = _df(k_prev=58.0, d_prev=52.0, k=60.0, d=55.0)
    assert judge_at(df)["KD黃金交叉"] is False
    assert judge_at(df)["KD多頭排列"] is True
    assert latest_status(df)["KD黃金交叉"] is False
    assert "KD 黃金交叉" not in _labels(df)
    details = _academy_technical(df)
    assert not any("黃金交叉" in d for d in details)
    assert any("KD 多頭排列（K>D，非今日交叉）" in d for d in details)


def test_kd_death_cross_consistent():
    df = _df(k_prev=60.0, d_prev=55.0, k=40.0, d=50.0)
    assert judge_at(df)["KD死亡交叉"] is True
    assert judge_at(df)["KD黃金交叉"] is False
    assert "KD 死亡交叉" in _labels(df)


@pytest.mark.parametrize("close,sma60,above,below", [
    (110.0, 100.0, True, False), (90.0, 100.0, False, True),
    (100.0, 100.0, False, False),  # 貼線：既未站上也未跌破
])
def test_quarter_line_above_below_equality(close, sma60, above, below):
    df = _df(close=close, sma60=sma60)
    judged = judge_at(df)
    assert judged["站上季線"] is above and judged["跌破季線"] is below
    assert latest_status(df)["站上季線"] is above
    assert ("站上季線 (60MA)" in _labels(df)) is above
    cons = DecisionEngine.build_consensus(df.iloc[-1], history_df=df)
    assert cons["signal_judgement"]["站上季線"] is above
    assert cons["signal_judgement"]["跌破季線"] is below


@pytest.mark.parametrize("close,sma200,above,below", [
    (130.0, 120.0, True, False), (110.0, 120.0, False, True),
    (120.0, 120.0, False, False),
])
def test_year_line_sma200_consistent(close, sma200, above, below):
    df = _df(close=close, sma200=sma200)
    judged = judge_at(df)
    assert judged["站上年線"] is above and judged["跌破年線"] is below
    assert ("跌破年線 (200MA)" in _labels(df)) is below


def test_prev_is_previous_trading_row_after_sort_and_dedupe():
    df = _df()
    shuffled = df.iloc[[2, 0, 1]].reset_index(drop=True)  # 未排序輸入
    assert judge_at(shuffled)["KD黃金交叉"] is True
    assert latest_status(shuffled)["KD黃金交叉"] is True
    # 同日重複列：保留最後一列（修訂後 K 回落，交叉不成立）
    dup = pd.concat([df, df.iloc[[-1]].assign(k_9=45.0)], ignore_index=True)
    assert len(canonical_frame(dup)) == len(df)
    assert judge_at(dup)["KD黃金交叉"] is False
    assert "KD 黃金交叉" not in _labels(dup)


def test_first_row_has_no_prev_not_wrapped_to_last():
    df = _df()
    assert judge_at(df, 0)["KD黃金交叉"] is None  # 缺 prev＝未知，非 False
    labels0 = [e["label"] for e in EvidenceEngine.get_evidence_list(df, 0)]
    assert "KD 黃金交叉" not in labels0 and "KD 死亡交叉" not in labels0


def test_missing_fields_are_unknown_not_fabricated():
    df = _df().drop(columns=["k_9", "d_9", "sma_60"])
    judged = judge_at(df)
    assert judged["KD黃金交叉"] is None and judged["站上季線"] is None
    assert latest_status(df)["KD黃金交叉"] is False  # 布林介面未知=False
    details = _academy_technical(df)
    assert any("KD 數據不足" in d for d in details)
    assert not any("K=50" in d for d in details)  # 不以預設 50 假裝有值
    cons = DecisionEngine.build_consensus(df.iloc[-1])  # 無 history：交叉未知
    assert cons["signal_judgement"]["KD黃金交叉"] is None


def test_evaluate_conditions_matches_judge_at_each_row():
    df = _df(n=5)
    out = evaluate_conditions(df, ["KD黃金交叉", "站上季線"])
    for i in range(len(df)):
        judged = judge_at(df, i)
        assert bool(out["KD黃金交叉"].iloc[i]) is bool(judged["KD黃金交叉"])
        assert bool(out["站上季線"].iloc[i]) is bool(judged["站上季線"])
    assert len(CONDITIONS) == 13


def test_duplicate_columns_take_first_consistently():
    df = _df()
    dup = pd.concat([df, df[["k_9"]].assign(k_9=1.0)], axis=1)
    assert judge_at(dup)["KD黃金交叉"] is True
    assert "KD 黃金交叉" in _labels(dup)


# ---------------- None/nan 顯示清理 ----------------

@pytest.mark.parametrize("val", [None, float("nan"), float("inf"), "nan",
                                 "None", "NaT", "N/A", pd.NaT, pd.NA])
def test_display_text_never_leaks_none_nan(val):
    out = display_text(val)
    assert out == "缺項"
    assert display_text(val, missing="資料不足") == "資料不足"


def test_display_text_keeps_real_values():
    assert display_text(0) == "0"
    assert display_text("—") == "—"  # 無/不適用慣例不改缺項
    assert display_text("偏多") == "偏多"


def test_sanitize_dataframe_object_cols_only():
    df = pd.DataFrame({
        "名稱": [None, "nan", "台積電", "—"],
        "分數": [1.0, np.nan, 3.0, 4.0],
        "日期": pd.to_datetime(["2026-12-24", None, "2026-12-24", "2026-12-24"]),
    })
    out = sanitize_dataframe_for_display(df)
    assert out["名稱"].tolist() == ["缺項", "缺項", "台積電", "—"]
    assert out["分數"].dtype.kind == "f" and np.isnan(out["分數"].iloc[1])
    assert out["日期"].iloc[1] == "缺項"
    rows = sanitize_dataframe_for_display([{"a": None, "b": "N/A"}, {"a": "x", "b": 2}])
    assert rows.iloc[0].tolist() == ["缺項", "缺項"]


def test_no_na_literal_in_app_or_scanner_display():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for rel in ("app.py", "engines/scanner_engine.py", "engines/timeframe_engine.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert '"N/A"' not in text and "'N/A'" not in text, rel
