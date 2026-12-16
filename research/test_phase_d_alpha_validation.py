# -*- coding: utf-8 -*-
"""
research/test_phase_d_alpha_validation.py

用合成資料驗證 phase_d_alpha_validation.py 的核心邏輯，不需要網路連線：
  1. rank_ic()：feature 跟 forward return 完全正相關/負相關/無相關時，
     算出來的 IC 方向與顯著性要正確；樣本不足時要標示 insufficient_sample。
  2. quintile_analysis()：單調遞增的合成資料要被判定為 is_monotonic=True；
     隨機打散的資料不應該被誤判為單調。
  3. stability_by_period()：跨年份方向一致 vs 不一致的兩種合成情境要能分辨。
  4. out_of_sample_check()：樣本內外方向一致/不一致要能分辨。
"""
import os
import sys

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from research import phase_d_alpha_validation as pd_val


def _make_monotonic_events(n: int, seed: int = 0, noise: float = 0.5) -> pd.DataFrame:
    """feature_val 均勻分布在 0~10，forward_return_20d = feature_val + noise（單調正相關）。"""
    rng = np.random.default_rng(seed)
    feature_val = np.linspace(0, 10, n)
    noise_arr = rng.normal(0, noise, n)
    returns = feature_val + noise_arr
    dates = pd.date_range("2024-01-01", periods=n, freq="7D")
    return pd.DataFrame({
        "ticker": "TEST", "event_date": dates.strftime("%Y-%m-%d"),
        "feature_val": feature_val,
        "forward_return_5d": returns / 4, "forward_return_20d": returns,
    })


def test_rank_ic_positive_correlation():
    df = _make_monotonic_events(60)
    result = pd_val.rank_ic(df, "feature_val", 20)
    assert result["status"] == "ok"
    assert result["ic"] > 0.5, "明確正相關的合成資料，IC 應該是高正值"
    assert result["p_value"] < 0.01
    print("✅ test_rank_ic_positive_correlation 通過")


def test_rank_ic_insufficient_sample():
    df = _make_monotonic_events(5)
    result = pd_val.rank_ic(df, "feature_val", 20, min_n=20)
    assert result["status"] == "insufficient_sample"
    print("✅ test_rank_ic_insufficient_sample 通過")


def test_quintile_monotonic_detected():
    df = _make_monotonic_events(100, noise=0.3)
    result = pd_val.quintile_analysis(df, "feature_val", 20, n_quantiles=5, min_n_per_bucket=10)
    assert result["status"] == "ok"
    assert result["is_monotonic"] is True, "明確單調的合成資料應該被判定為 is_monotonic=True"
    print("✅ test_quintile_monotonic_detected 通過")


def test_quintile_non_monotonic_not_falsely_flagged():
    # feature 對報酬沒有關係（純雜訊），不應該被誤判為單調
    rng = np.random.default_rng(1)
    n = 100
    df = pd.DataFrame({
        "ticker": "TEST",
        "feature_val": rng.uniform(0, 10, n),
        "forward_return_20d": rng.normal(0, 1, n),  # 跟 feature_val 無關
    })
    result = pd_val.quintile_analysis(df, "feature_val", 20, n_quantiles=5, min_n_per_bucket=10)
    assert result["status"] == "ok"
    assert result["is_monotonic"] is False, "無關聯的隨機資料不應該被判定為單調"
    print("✅ test_quintile_non_monotonic_not_falsely_flagged 通過")


def test_stability_consistent_across_years():
    # 兩年資料，兩年都是正相關 → is_stable 應該是 True
    y1 = _make_monotonic_events(40, seed=1)
    y1["event_date"] = pd.date_range("2024-01-01", periods=40, freq="7D").strftime("%Y-%m-%d")
    y2 = _make_monotonic_events(40, seed=2)
    y2["event_date"] = pd.date_range("2025-01-01", periods=40, freq="7D").strftime("%Y-%m-%d")
    df = pd.concat([y1, y2], ignore_index=True)

    result = pd_val.stability_by_period(df, "feature_val", 20, min_n_per_period=20)
    assert result["status"] == "ok"
    assert result["is_stable"] is True, "兩年都同方向正相關，應該判定為穩定"
    print("✅ test_stability_consistent_across_years 通過")


def test_stability_inconsistent_across_years():
    # 第二年關係反轉（負相關）→ is_stable 應該是 False
    y1 = _make_monotonic_events(40, seed=1)
    y1["event_date"] = pd.date_range("2024-01-01", periods=40, freq="7D").strftime("%Y-%m-%d")
    y2 = _make_monotonic_events(40, seed=2)
    y2["forward_return_20d"] = -y2["forward_return_20d"]  # 反轉關係
    y2["event_date"] = pd.date_range("2025-01-01", periods=40, freq="7D").strftime("%Y-%m-%d")
    df = pd.concat([y1, y2], ignore_index=True)

    result = pd_val.stability_by_period(df, "feature_val", 20, min_n_per_period=20)
    assert result["status"] == "ok"
    assert result["is_stable"] is False, "第二年關係反轉，應該判定為不穩定"
    print("✅ test_stability_inconsistent_across_years 通過")


def test_out_of_sample_consistent():
    df = _make_monotonic_events(100, noise=0.3)
    dates = pd.to_datetime(df["event_date"])
    df["label_end_date_20d"] = (dates + pd.Timedelta(days=21)).dt.strftime("%Y-%m-%d")
    result = pd_val.out_of_sample_check(df, "feature_val", 20, split_date="2024-07-01", min_n=20)
    assert result["direction_consistent"] is True
    assert result["n_train_purged"] > 0
    print("✅ test_out_of_sample_consistent 通過")


def test_run_alpha_validation_rejects_non_numeric_feature():
    df = _make_monotonic_events(60)
    df["feature_str"] = "類別文字"
    result = pd_val.run_alpha_validation(df, "feature_str", "測試假說")
    assert result["status"] == "unavailable", "非數值欄位應該被拒絕，而不是硬跑出無意義的結果"
    print("✅ test_run_alpha_validation_rejects_non_numeric_feature 通過")


if __name__ == "__main__":
    test_rank_ic_positive_correlation()
    test_rank_ic_insufficient_sample()
    test_quintile_monotonic_detected()
    test_quintile_non_monotonic_not_falsely_flagged()
    test_stability_consistent_across_years()
    test_stability_inconsistent_across_years()
    test_out_of_sample_consistent()
    test_run_alpha_validation_rejects_non_numeric_feature()
    print("\n🎉 全部 Phase D 測試通過")


def test_benjamini_hochberg_adjustment_is_monotonic_and_handles_missing():
    adjusted = pd_val.benjamini_hochberg({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
    assert adjusted["a"] == 0.03
    assert adjusted["c"] == 0.04
    assert adjusted["b"] == 0.04
    assert adjusted["d"] is None


def test_out_of_sample_purges_training_labels_crossing_split_date():
    dates = pd.date_range("2024-01-01", periods=80, freq="7D")
    df = pd.DataFrame({
        "event_date": dates.strftime("%Y-%m-%d"),
        "feature_val": np.linspace(0, 10, len(dates)),
        "forward_return_20d": np.linspace(0.1, 10, len(dates)),
    })
    # 每筆標籤大約在事件後 4 週完成；切分點之前終點越過切分點者必須剔除。
    df["label_end_date_20d"] = (dates + pd.Timedelta(days=28)).strftime("%Y-%m-%d")
    result = pd_val.out_of_sample_check(df, "feature_val", 20,
                                        split_date="2024-08-01", min_n=10)
    assert result["purge_rule"] == "label_end_date_with_2x_horizon_calendar_fallback"
    assert result["n_train_purged"] > 0
    assert result["n_train_after_purge"] < result["n_train_candidates_before_purge"]
    assert result["max_train_label_end_date"] is not None
    assert pd.to_datetime(result["max_train_label_end_date"]) < pd.Timestamp("2024-08-01")


def test_rank_ic_constant_feature_is_flagged_as_degenerate():
    df = _make_monotonic_events(30)
    df["constant_feature"] = 1.0
    result = pd_val.rank_ic(df, "constant_feature", 20)
    assert result["status"] == "degenerate_feature"
    assert result["p_value"] is None


def test_legacy_oos_csv_uses_conservative_purge_when_label_end_missing():
    df = _make_monotonic_events(100, noise=0.3)
    result = pd_val.out_of_sample_check(df, "feature_val", 20,
                                        split_date="2024-07-01", min_n=20)
    assert result["purge_rule"] == "fallback_2x_horizon_calendar_days_no_label_end_column"
    assert result["n_train_purged"] > 0
    assert "重新跑 Phase B" in result["note"]


def test_alpha_validation_handles_missing_horizon_return_column():
    df = _make_monotonic_events(60)
    result = pd_val.run_alpha_validation(df, "feature_val", "horizon coverage test", horizons=(5, 10))
    assert result["status"] == "ok"
    assert result["by_horizon"]["5d"]["rank_ic"]["status"] == "ok"
    assert result["by_horizon"]["10d"]["rank_ic"]["status"] == "unavailable"
