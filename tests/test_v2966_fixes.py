# -*- coding: utf-8 -*-
"""v2.9.66：轉強標記（B）波段最高分單調、市場別判定、最近查詢去重。"""
import sqlite3

import pandas as pd

from engines.name_engine import NameEngine
from engines.trend_score import add_trend_score
from engines.trend_signals import LOGIC_VERSION, compute_trend_markers
from engines.ui_presets import dedupe_recent, push_recent


def _df(scores, above=True):
    n = len(scores)
    return pd.DataFrame({
        "trend_score": scores,
        "close": [110.0 if above else 90.0] * n,
        "sma_60": [100.0] * n,
    })


def _bcount(df, thr):
    return int((compute_trend_markers(df, thr, 45)["marker"] == "B").sum())


def test_logic_version_guard_present():
    assert LOGIC_VERSION >= 66


def test_b_monotonic_synthetic_oscillation():
    # 分數在 70/71 附近反覆震盪、多次跌破 45 重新切波段
    scores = [40, 70.5, 69, 71.5, 69, 70.5, 44, 71.5, 69, 70.5,
              44, 72.5, 69, 71.5, 44, 70.5, 69, 69, 44, 71.2]
    counts = [_bcount(_df(scores), t) for t in (70, 71, 72)]
    assert counts[0] >= counts[1] >= counts[2], counts
    # 每波段至多一個 B：5 個波段
    assert counts[0] <= 5


def test_b_monotonic_2330_actual_series():
    import os
    _db = None
    for _cand in ("data/tqai.db", "data/tqai_seed.db"):
        if not os.path.exists(_cand):
            continue
        _c = sqlite3.connect(_cand)
        try:
            _has = _c.execute("SELECT COUNT(*) FROM sqlite_master "
                              "WHERE type='table' AND name='stock_prices'").fetchone()[0]
        finally:
            _c.close()
        if _has:
            _db = _cand; break
    if not _db:
        return  # 無封裝 DB 時不假造
    conn = sqlite3.connect(_db)
    try:
        df = pd.read_sql(
            "SELECT date, close, volume FROM stock_prices "
            "WHERE ticker='2330' ORDER BY date", conn)
    finally:
        conn.close()
    if len(df) < 180:
        return  # 封裝 DB 無足夠 2330 資料時不假造
    df["sma_60"] = df["close"].rolling(60).mean()
    df = add_trend_score(df)
    for window in (df.tail(120), df):
        counts = [_bcount(window, t) for t in (70, 71, 72)]
        assert counts[0] >= counts[1] >= counts[2], counts
    # 完整歷史計算後截近 120 日，仍單調
    counts = [int((compute_trend_markers(df, t, 45)["marker"].tail(120) == "B").sum())
              for t in (70, 71, 72)]
    assert counts[0] >= counts[1] >= counts[2], counts


def test_market_type_listed_otc():
    NameEngine._DIRECTORY_MARKETS = None
    assert NameEngine.get_market_type("2330") == "上市"
    assert NameEngine.get_market_type("1591") == "上櫃"
    assert NameEngine.get_market_type("3441") == "上櫃"
    assert NameEngine.get_market_type("0050") == "ETF"


def test_recent_dedupe():
    recent = [{"code": "2330", "name": "台積電"},
              {"code": "2330", "name": "台積電"},
              {"code": "2317", "name": "鴻海"},
              {"code": "2330", "name": ""}]
    out = dedupe_recent(recent)
    assert [r["code"] for r in out] == ["2330", "2317"]
    out2 = push_recent(out, "2330", "台積電")
    assert [r["code"] for r in out2] == ["2330", "2317"]
