"""v2.9.69：排序收斂、Breakout 實際滿分、雙軌共用核心、名稱 fallback。"""
import numpy as np
import pandas as pd

from engines.breakout_engine import BreakoutEngine
from engines.chip_flow_engine import ChipFlowEngine
from engines.name_engine import NameEngine
from engines.scanner_engine import ScannerEngine
from engines.streak_core import signed_streak, streak_dict
from engines.streak_stats import compute_streaks


def _df(n=120):
    close = np.linspace(100, 130, n)
    return pd.DataFrame({"date": pd.date_range("2026-01-01", periods=n),
                         "open": close, "high": close * 1.01, "low": close * 0.99,
                         "close": close, "volume": [1_000_000] * n})


def test_scanner_default_sort_trend_and_ai_optional():
    df = pd.DataFrame({"代碼": ["A", "B", "C"], "趨勢強度指數": [80.0, 60.0, 70.0],
                       "實驗評分（ai_score）": [50.0, 95.0, 60.0]})
    assert list(ScannerEngine.get_top_n(df, 3)["代碼"]) == ["A", "C", "B"]
    assert list(ScannerEngine.get_top_n(df, 3, sort_by="ai_score")["代碼"]) == ["B", "C", "A"]
    assert list(ScannerEngine.get_top_n(df, 3, sort_by="bogus")["代碼"]) == ["A", "C", "B"]
    top = ScannerEngine.get_top_n(df, 2)
    assert list(top["排名"]) == [1, 2]


def test_breakout_unscored_layers_effective_max():
    # v2.9.70-D：法人主力籌碼無資料亦屬未評（20 分不計入分母），
    # 無 chip 時實際滿分 45；有 chip 且題材/基本面未評時 65。
    r = BreakoutEngine.analyze(_df())
    assert r["max_possible_score"] == 100
    assert r["effective_max_score"] == 45
    assert r["unscored_max_score"] == 55
    assert set(r["unscored_layers"]) == {"產業題材", "基本面3新2益", "法人主力籌碼"}
    assert r["score_breakdown"]["產業題材"]["scored"] is False
    chip = {"status": "ok", "institutional": {"foreign_net": 1},
            "margin": {"margin_change": -1, "short_change": 1}}
    r_chip = BreakoutEngine.analyze(_df(), chip_report=chip)
    assert r_chip["effective_max_score"] == 65
    r2 = BreakoutEngine.analyze(_df(), theme_score=10, fundamental_score=5,
                                chip_report=chip)
    assert r2["effective_max_score"] == 100 and r2["unscored_layers"] == []


def test_streak_core_consistency_chip_flow_vs_streak_stats():
    series = [1000, -2000, 3000, 4000, 5000]  # 股
    assert signed_streak(series) == (3, 12000.0)
    _cf = ChipFlowEngine._streak_from_series(series)
    assert all(_cf[k] == v for k, v in streak_dict(series).items())  # v2.9.81 另含統一列
    rows = [{"date": f"2026-12-{20+i:02d}", "code": "2330", "name": "台積電",
             "foreign_net": v, "trust_net": 0, "dealer_net": 0}
            for i, v in enumerate(series)]
    out = compute_streaks(pd.DataFrame(rows), actor="foreign")
    assert out.iloc[0]["streak"] == 3
    assert out.iloc[0]["cum_lots"] == 12.0
    # 賣超與零中斷
    assert signed_streak([5, -1, -2]) == (-2, -3.0)
    assert signed_streak([5, 0]) == (0, 0.0)
    assert ChipFlowEngine._streak_from_series([5, 0])["direction"] == "flat"


def test_name_directory_fallback():
    # 2464/1591 不在內建 NAME_MAP，須由官方名錄（DB/種子）補齊
    assert "2464" not in NameEngine.NAME_MAP
    assert NameEngine.get_name("2464") == "盟立"
    assert NameEngine.get_name("6285") == "啟碁"  # 修正表優先
    assert NameEngine.get_market_type("1591") == "上櫃"
