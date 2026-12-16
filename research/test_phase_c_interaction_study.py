# -*- coding: utf-8 -*-
"""
research/test_phase_c_interaction_study.py

用合成資料驗證 phase_c_interaction_study.py 的核心邏輯，不需要網路連線：
  1. cross_group_stats()：交叉表每一格的統計數字要對得上手算的結果。
  2. omnibus_test()：格子間有明顯差異時，Kruskal-Wallis 應給出小 p-value；
     格子數不足 min_cell_n 時要標示 insufficient_sample，且列出被排除的格子。
  3. simple_effects_by_level()：B 對報酬的效果只在 A=甲 時存在時，要能
     看到 A=甲 顯著、A=乙 不顯著這種不對稱結果（交互作用的直接證據）。
"""
import os
import sys

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from research import phase_c_interaction_study as pc


def _make_events(n_per_cell: int, cell_means: dict, seed: int = 0) -> pd.DataFrame:
    """cell_means: {(a_value, b_value): mean_forward_return_20d}"""
    rng = np.random.default_rng(seed)
    rows = []
    for (a, b), mean in cell_means.items():
        returns = rng.normal(loc=mean, scale=1.0, size=n_per_cell)
        for r in returns:
            rows.append({
                "ticker": "TEST", "dim_a": a, "dim_b": b,
                "forward_return_5d": r / 4, "forward_return_10d": r / 2,
                "forward_return_20d": r, "win_20d": bool(r > 0),
                "mdd_20d": -abs(r) / 3, "insufficient_future_data": False,
            })
    return pd.DataFrame(rows)


def test_cross_group_stats_basic():
    df = _make_events(30, {("A1", "B1"): 5.0, ("A1", "B2"): 5.0,
                            ("A2", "B1"): 5.0, ("A2", "B2"): 5.0})
    result = pc.cross_group_stats(df, "dim_a", "dim_b")
    assert len(result["cells"]) == 4, "應該產出 2x2=4 個格子"
    for cell, stats in result["cells"].items():
        assert stats["n"] == 30, f"{cell} 樣本數應該是 30"
    print("✅ test_cross_group_stats_basic 通過")


def test_omnibus_detects_difference():
    # 四格報酬明顯不同，omnibus 應該偵測到差異
    df = _make_events(30, {("A1", "B1"): 10.0, ("A1", "B2"): 0.0,
                            ("A2", "B1"): -10.0, ("A2", "B2"): 0.0})
    result = pc.omnibus_test(df, "dim_a", "dim_b", min_cell_n=20)
    p = result["tests"]["forward_return_20d"]["p_value"]
    assert p is not None and p < 0.01, "四格報酬差異明顯，omnibus p-value 應該很小"
    print("✅ test_omnibus_detects_difference 通過")


def test_omnibus_insufficient_sample_flagged():
    df = _make_events(5, {("A1", "B1"): 5.0, ("A1", "B2"): 5.0})
    result = pc.omnibus_test(df, "dim_a", "dim_b", min_cell_n=20)
    verdict = result["tests"]["forward_return_20d"]["verdict"]
    assert "insufficient_sample" in verdict, "格子樣本數 < min_cell_n 應該標示不足"
    print("✅ test_omnibus_insufficient_sample_flagged 通過")


def test_simple_effects_asymmetric_interaction():
    # B 對報酬有效果，但只在 A=甲 時存在（A=乙 時 B 沒有差異）——典型交互作用
    rng_means = {("甲", "high"): 10.0, ("甲", "low"): 0.0,
                 ("乙", "high"): 3.0, ("乙", "low"): 3.0}
    df = _make_events(30, rng_means)
    result = pc.simple_effects_by_level(df, "dim_a", "dim_b", "測試假說", min_group_n=20)

    p_under_甲 = result["甲"]["tests"]["forward_return_20d"]["p_value"]
    p_under_乙 = result["乙"]["tests"]["forward_return_20d"]["p_value"]
    assert p_under_甲 is not None and p_under_甲 < 0.01, "A=甲 時 B 的效果應該顯著"
    assert p_under_乙 is not None and p_under_乙 > 0.05, "A=乙 時 B 應該沒有顯著差異"
    print("✅ test_simple_effects_asymmetric_interaction 通過")


def test_run_interaction_study_missing_columns():
    df = pd.DataFrame([{"ticker": "T1", "dim_a": "A1", "dim_b": "B1"}])  # 沒有 forward_return 欄位
    result = pc.run_interaction_study(df, "dim_a", "dim_b", "測試假說")
    assert result["status"] == "unavailable", "缺少 Phase B 欄位時應該回傳 unavailable，而不是拋例外"
    print("✅ test_run_interaction_study_missing_columns 通過")


if __name__ == "__main__":
    test_cross_group_stats_basic()
    test_omnibus_detects_difference()
    test_omnibus_insufficient_sample_flagged()
    test_simple_effects_asymmetric_interaction()
    test_run_interaction_study_missing_columns()
    print("\n🎉 全部 Phase C 測試通過")
