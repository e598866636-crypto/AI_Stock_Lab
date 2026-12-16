# -*- coding: utf-8 -*-
"""
tests/test_fundamental_engine_dcf.py

驗證 FundamentalEngine 新增的 DCF/DDM 估值方法（不連網路，純函式邏輯）：
  1. 用使用者原本「工具-估估.xlsx」裡的真實輸入值回推，payout_ratio=1.0 時
     應該重現試算表算出的股票價值（1012.45）與潛在獲利率（19.11%）——
     這是整合時最重要的回歸測試，確保重寫沒有引入計算誤差。
  2. payout_ratio < 1.0 時，估出的價值應該比 payout_ratio=1.0 時低（因為
     只折現部分現金流）。
  3. 折現率 <= 永續成長率時，要回傳 invalid_input，不是安靜地吐出爛數字。
  4. base_eps 為負值/零時，同樣要回傳 invalid_input。
  5. estimate_discount_rate_buildup() 的堆疊邏輯與 inflation 重複計算警告。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.fundamental_engine import FundamentalEngine


def test_regression_matches_original_spreadsheet():
    # 原始 xlsx 輸入：目前價格850、本年度獲利21.49、1-5年成長26%、
    # 6-10年成長13%、永續成長率2%、折現率10%（0.03+0.03+0.04）
    result = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=21.49, growth_rate_y1_5=0.26, growth_rate_y6_10=0.13,
        terminal_growth_rate=0.02, discount_rate=0.10,
        payout_ratio=1.0, current_price=850.0,
    )
    assert result["status"] == "ok"
    # 原表算出股票價值 1012.452243，潛在獲利率 19.112%
    assert abs(result["intrinsic_value_per_share"] - 1012.4522) < 0.01, \
        f"應該重現原表數字，實際算出 {result['intrinsic_value_per_share']}"
    assert abs(result["potential_upside_pct"] - 19.11) < 0.05, \
        f"潛在獲利率應該約19.11%，實際 {result['potential_upside_pct']}"
    assert result["is_pure_earnings_model"] is True
    print("✅ test_regression_matches_original_spreadsheet 通過")


def test_payout_ratio_below_one_gives_lower_value():
    full_payout = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=21.49, growth_rate_y1_5=0.26, growth_rate_y6_10=0.13,
        terminal_growth_rate=0.02, discount_rate=0.10, payout_ratio=1.0)
    half_payout = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=21.49, growth_rate_y1_5=0.26, growth_rate_y6_10=0.13,
        terminal_growth_rate=0.02, discount_rate=0.10, payout_ratio=0.5)

    assert half_payout["status"] == "ok"
    assert half_payout["is_pure_earnings_model"] is False
    # payout_ratio 對每年現金流是線性縮放，價值也應該剛好減半
    assert abs(half_payout["intrinsic_value_per_share"] - full_payout["intrinsic_value_per_share"] / 2) < 0.01
    print("✅ test_payout_ratio_below_one_gives_lower_value 通過")


def test_discount_rate_leq_terminal_growth_rejected():
    result = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=21.49, growth_rate_y1_5=0.26, growth_rate_y6_10=0.13,
        terminal_growth_rate=0.05, discount_rate=0.05,  # 相等，應該被拒絕
        payout_ratio=1.0,
    )
    assert result["status"] == "invalid_input"
    print("✅ test_discount_rate_leq_terminal_growth_rejected 通過")


def test_negative_eps_rejected():
    result = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=-5.0, growth_rate_y1_5=0.1, growth_rate_y6_10=0.05,
        terminal_growth_rate=0.02, discount_rate=0.10, payout_ratio=1.0,
    )
    assert result["status"] == "invalid_input"
    print("✅ test_negative_eps_rejected 通過")


def test_no_current_price_skips_upside_field():
    result = FundamentalEngine.two_stage_earnings_dcf(
        base_eps=21.49, growth_rate_y1_5=0.26, growth_rate_y6_10=0.13,
        terminal_growth_rate=0.02, discount_rate=0.10, payout_ratio=1.0,
        current_price=None,
    )
    assert result["status"] == "ok"
    assert "potential_upside_pct" not in result, "沒給現價時不該生出潛在獲利率欄位"
    print("✅ test_no_current_price_skips_upside_field 通過")


def test_discount_rate_buildup_basic():
    result = FundamentalEngine.estimate_discount_rate_buildup(0.03, 0.03, 0.04)
    assert result["status"] == "ok"
    assert abs(result["discount_rate"] - 0.10) < 1e-9
    assert result["warning"] is not None, "有 inflation_premium>0 時應該要有重複計算的提醒"
    print("✅ test_discount_rate_buildup_basic 通過")


def test_discount_rate_buildup_no_inflation_no_warning():
    result = FundamentalEngine.estimate_discount_rate_buildup(0.03, 0.03, 0.0)
    assert result["warning"] is None
    print("✅ test_discount_rate_buildup_no_inflation_no_warning 通過")


if __name__ == "__main__":
    test_regression_matches_original_spreadsheet()
    test_payout_ratio_below_one_gives_lower_value()
    test_discount_rate_leq_terminal_growth_rejected()
    test_negative_eps_rejected()
    test_no_current_price_skips_upside_field()
    test_discount_rate_buildup_basic()
    test_discount_rate_buildup_no_inflation_no_warning()
    print("\n🎉 全部 DCF 估值測試通過")
