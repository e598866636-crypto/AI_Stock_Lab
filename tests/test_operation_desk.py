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


def test_prices_use_mis_intraday_not_cached_close():
    rows = [dict(r, 日期="2026-12-18") for r in ROWS]
    intra = {"1591": {"price": 48.0, "change_pct": -9.94, "date": "20261221",
                      "time": "12:58:00", "traded": True}}
    picks = select_picks(rows, intra)
    pk = [p for p in picks["波段"] if p["code"] == "1591"][0]
    assert pk["price"] == 48.0 and pk["change_pct"] == -9.94
    assert pk["price_source"].startswith("MIS 盤中價 2026-12-21 12:58:00")
    assert pk["cached_close"] == 48 and pk["cached_date"] == "2026-12-18"
    assert "盤中價" in pk["entry_zone"] and "45.60" in pk["entry_zone"]  # 48*0.95


def test_missing_mis_labels_cached_close_with_date():
    rows = [dict(r, 日期="2026-12-18") for r in ROWS]
    picks = select_picks(rows, {})
    for lst in picks.values():
        for pk in lst:
            assert pk["price"] == pk["cached_close"]
            assert pk["change_pct"] is None
            assert pk["price_source"] == "快取收盤 2026-12-18（非即時）"
            assert "非即時" in pk["entry_zone"]


def test_attach_intraday_prices_reanchors_levels():
    from engines.operation_desk import attach_intraday_prices
    rows = [dict(r, 日期="2026-12-18") for r in ROWS]
    picks = select_picks(rows, {})
    attach_intraday_prices(picks, {"2330": {"price": 2200.0, "change_pct": 3.53,
                                            "date": "20261221", "time": "13:00:00",
                                            "traded": True}})
    pk = [p for p in picks["長線"] if p["code"] == "2330"][0]
    assert pk["price"] == 2200.0 and "2,750.00" in pk["target"]  # 2200*1.25
