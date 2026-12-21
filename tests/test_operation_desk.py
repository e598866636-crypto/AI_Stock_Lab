# -*- coding: utf-8 -*-
from engines.operation_desk import DEFAULT_HOLDINGS, RISK_RULES, judge


def test_default_holdings_costs():
    costs = {h["code"]: h["cost"] for h in DEFAULT_HOLDINGS}
    assert costs == {"2464": 144.0, "1591": 58.5, "3441": 168.0,
                     "2409": 23.0, "1312": 13.0}


def test_judge_strong_profit_deviation():
    j = judge(195, 144, 79.6, sma20=164.9, sma60=166.8)
    assert j["action"] == "分批落袋＋續抱" and j["pnl_pct"] == 35.4


def test_judge_strong_but_trapped():
    j = judge(48, 58.5, 90.5, sma20=37.9, sma60=36.3)
    assert j["action"] == "反彈減碼" and j["pnl_pct"] == -17.9


def test_judge_weak_stop_loss():
    j = judge(139, 168, 8.5, sma20=150.7, sma60=181.5)
    assert "出場" in j["action"]


def test_judge_weak_small_loss_no_add():
    j = judge(22.55, 23, 5.0, sma20=24.2, sma60=29.8)
    assert j["action"] == "持有觀察，不加碼"


def test_judge_missing_data_and_rules():
    assert judge(None, 100, 50)["action"] == "觀察"
    assert any("攤平" in r for r in RISK_RULES)
