# -*- coding: utf-8 -*-
from engines.operation_desk import HORIZONS, RISK_RULES, select_picks

ROWS = [
    {"代號": "2330", "名稱": "台積電", "close": 2195, "trend_score": 85, "mom60%": 12.0},
    {"代號": "2464", "名稱": "盟立", "close": 194, "trend_score": 79.6, "mom60%": 2.4},
    {"代號": "2409", "名稱": "友達", "close": 22.55, "trend_score": 5.0, "mom60%": -38.3},
    {"代號": "1591", "名稱": "駿吉-KY", "close": 48, "trend_score": 90.5, "mom60%": 21.0},
]


def test_swing_long_exclude_weak():
    picks = select_picks(ROWS)
    assert set(picks) == set(HORIZONS)
    codes = [p["code"] for p in picks["波段"]]
    assert "2409" not in codes and codes[0] == "1591"
    assert all(p["stop"] and p["invalidation"] and "未校準" in p["probability"]
               for p in picks["波段"] + picks["長線"])


def test_short_overnight_need_intraday_and_score():
    intra = {"2330": {"change_pct": 3.3}, "2409": {"change_pct": 6.0},
             "1591": {"change_pct": 5.0}}
    picks = select_picks(ROWS, intra)
    assert [p["code"] for p in picks["短線"]] == ["1591", "2330"]
    assert [p["code"] for p in picks["隔日沖"]] == ["1591"]


def test_no_intraday_no_short_picks():
    picks = select_picks(ROWS)
    assert picks["短線"] == [] and picks["隔日沖"] == []
    assert any("隔日沖" in r for r in RISK_RULES)
