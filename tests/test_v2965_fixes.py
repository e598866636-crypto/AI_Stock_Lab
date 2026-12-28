# -*- coding: utf-8 -*-
"""v2.9.65 雲端驗證修復：B/S 單調性、市場別判定、同向買超排序、基本面缺值。"""
import numpy as np
import pandas as pd

from engines.name_engine import NameEngine
from engines.trend_signals import compute_trend_markers


def _df(scores):
    return pd.DataFrame({
        "close": [100.0] * len(scores),
        "sma_60": [90.0] * len(scores),
        "trend_score": [float(s) for s in scores],
    })


def _counts(scores, buy, sell):
    m = compute_trend_markers(_df(scores), buy, sell)["marker"]
    return int((m == "B").sum()), int((m == "S").sum())


# 雲端重現序列：70.5↔71.5 震盪，舊穿越計數門檻71反而更多
OSC = [40, 70.5, 71.5, 70.5, 71.5, 70.5, 71.5, 40, 70.5, 71.5, 70.5, 71.5]
WAVE = [30, 50, 72, 68, 74, 60, 44, 55, 76, 70, 80, 40, 65, 73, 42, 90, 30]


def test_buy_count_monotonic_in_threshold():
    for scores in (OSC, WAVE):
        counts = [_counts(scores, b, 45)[0] for b in (60, 65, 70, 71, 75, 80, 90)]
        assert counts == sorted(counts, reverse=True), counts


def test_sell_count_monotonic_in_threshold():
    for scores in (OSC, WAVE):
        counts = [_counts(scores, 70, s)[1] for s in (50, 45, 44, 40, 35, 31)]
        assert counts == sorted(counts, reverse=True), counts


def test_marker_deterministic_same_input():
    a = compute_trend_markers(_df(WAVE), 70, 45)["marker"].tolist()
    b = compute_trend_markers(_df(WAVE), 70, 45)["marker"].tolist()
    c = compute_trend_markers(_df(WAVE), 71, 45)["marker"].tolist()
    d = compute_trend_markers(_df(WAVE), 70, 45)["marker"].tolist()
    assert a == b == d  # 還原門檻結果恆定，無狀態污染
    assert c.count("B") <= a.count("B")


def test_market_type_actual():
    assert NameEngine.get_market_type("2330") == "上市"
    assert NameEngine.get_market_type("1591") == "上櫃"
    assert NameEngine.get_market_type("0050") == "ETF"
    assert "未判定" in NameEngine.get_market_type("9999")


def test_same_direction_sorted_by_consensus(tmp_path):
    import sqlite3
    from engines import streak_stats
    db = tmp_path / "s.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE inst_daily_history (date TEXT, code TEXT, "
                 "foreign_net REAL, trust_net REAL, dealer_net REAL, total_net REAL)")
    dates = pd.date_range("2026-12-01", periods=10).strftime("%Y-%m-%d")
    # 2330 外資10日/投信3日（min3）；2317 外資5日/投信5日（min5，應排前）
    for i, d in enumerate(dates):
        conn.execute("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                     (d, "2330", 100, 100 if i >= 7 else -100, 0, 0))
        conn.execute("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                     (d, "2317", 100 if i >= 5 else -100,
                      100 if i >= 5 else -100, 0, 0))
    conn.commit(); conn.close()
    out = streak_stats.streak_summary("total", db_path=str(db))
    codes = [r["code"] for r in out["same_direction"]]
    assert codes[:2] == ["2317", "2330"]
    assert out["same_direction"][0]["consensus_min_days"] == 5


def test_fundamental_missing_flags(monkeypatch):
    from engines.fundamental_engine import FundamentalEngine
    snap = {"status": "ok", "pe_ttm": np.nan, "roe": 0.25, "gross_margin": np.nan,
            "operating_margin": 0.1, "debt_to_equity": np.nan,
            "debt_ratio_pct": np.nan, "revenue_growth_yoy": np.nan}
    monkeypatch.setattr(FundamentalEngine, "get_fundamental_snapshot",
                        staticmethod(lambda code: snap))
    monkeypatch.setattr(FundamentalEngine, "check_inventory_receivables_risk",
                        staticmethod(lambda code: {"status": "insufficient_data"}))
    rep = FundamentalEngine.build_fundamental_report("2330")
    joined = " ".join(rep["flags"])
    assert "資料不足欄位" in joined and "本益比" in joined and "負債比例" in joined
    assert "中性狀態，或相關欄位資料不足" not in joined
