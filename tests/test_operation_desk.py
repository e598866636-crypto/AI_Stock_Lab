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


# --- v2.9.60 過濾：量能/乖離/流動性/近漲停 ---
def _good(code, **over):
    row = {"代號": code, "名稱": code, "收盤": 100.0, "日期": "2026-12-23",
           "trend_score": 85.0, "60日漲幅%": 15.0, "季線": 90.0,
           "乖離季線%": 11.1, "近20日均量": 2_000_000,  # 股 = 2000 張
           "近20日均成交金額": 200_000_000, "量能倍數5對20": 1.8}
    row.update(over)
    return row


def test_normal_pass_with_filter_notes():
    intra = {"1001": {"price": 105.0, "change_pct": 5.0, "volume_lots": 2500,
                      "date": "20261224", "time": "13:00:00", "traded": True}}
    picks = select_picks([_good("1001")], intra)
    for hz in ("短線", "隔日沖", "波段", "長線"):
        assert [p["code"] for p in picks[hz]] == ["1001"], hz
        pk = picks[hz][0]
        assert "過濾：" in pk["rationale"] and "流動性通過" in pk["rationale"]
        assert pk["probability_note"] == "公式估計未校準"
        assert "公式估計未校準" in pk["probability"]
    assert "量能通過" in picks["短線"][0]["rationale"]
    assert "1.80 倍" in picks["短線"][0]["rationale"]
    assert "乖離季線 +11.1% 通過" in picks["波段"][0]["rationale"]
    assert picks["波段"][0]["filters"]["bias60_pct"] == 11.1
    assert picks["短線"][0]["filters"]["volume_ratio_5d_20d"] == 1.8


def test_near_limit_up_excluded_all_horizons():
    rows = [_good("1001"), _good("1002")]
    intra = {"1001": {"price": 109.5, "change_pct": 9.5, "traded": True},
             "1002": {"price": 105.0, "change_pct": 5.0, "traded": True}}
    picks, excluded = select_picks(rows, intra, return_excluded=True)
    assert [p["code"] for p in picks["短線"]] == ["1002"]
    assert [p["code"] for p in picks["隔日沖"]] == ["1002"]
    # v2.12.0：近漲停不追四週期皆套，波段/長線亦排除
    assert "1001" not in [p["code"] for p in picks["波段"]]
    assert "1001" not in [p["code"] for p in picks["長線"]]
    reasons = [e["reason"] for e in excluded if e["code"] == "1001"]
    assert reasons and all("近漲停不追" in r for r in reasons)


def test_low_liquidity_excluded_all_horizons():
    rows = [_good("1001", 近20日均成交金額=20_000_000),          # 均額不足
            _good("1002", 近20日均量=100_000),                    # 100 張，均量不足
            _good("1003")]
    intra = {c: {"price": 105.0, "change_pct": 5.0, "traded": True}
             for c in ("1001", "1002", "1003")}
    picks, excluded = select_picks(rows, intra, return_excluded=True)
    for hz in ("短線", "隔日沖", "波段", "長線"):
        assert [p["code"] for p in picks[hz]] == ["1003"], hz
    assert all("低流動性排除" in e["reason"] for e in excluded)


def test_swing_bias_too_large_excluded_long_below_sma60_excluded():
    rows = [_good("1001", trend_score=95.0, **{"乖離季線%": 30.0, "60日漲幅%": 40.0}),
            _good("1002", **{"乖離季線%": -3.0}),
            _good("1003")]
    picks, excluded = select_picks(rows, {}, return_excluded=True)
    assert [p["code"] for p in picks["波段"]] == ["1003"]
    # 長線無乖離上限（只擋破季線），1001 仍可入長線、1002 被擋
    assert "1001" in [p["code"] for p in picks["長線"]]
    assert "1002" not in [p["code"] for p in picks["長線"]]
    by_code = {(e["horizon"], e["code"]): e["reason"] for e in excluded}
    assert "乖離過大排除" in by_code[("波段", "1001")]
    assert "破季線" in by_code[("長線", "1002")]


def test_volume_insufficient_excluded_and_intraday_volume_rescues():
    rows = [_good("1001", 量能倍數5對20=0.8), _good("1002", 量能倍數5對20=1.3)]
    intra = {"1001": {"price": 105.0, "change_pct": 5.0, "traded": True},
             "1002": {"price": 105.0, "change_pct": 5.0, "traded": True}}
    picks, excluded = select_picks(rows, intra, return_excluded=True)
    # 1001 量能不足全排除；1002 的 1.3 倍過短線(1.2)不過隔日沖(1.5)
    assert [p["code"] for p in picks["短線"]] == ["1002"]
    assert picks["隔日沖"] == []
    assert any("量能不足排除" in e["reason"] for e in excluded)
    # 盤中累計量已達 20 日均量（2000 張）→ 量能視為配合
    intra["1001"]["volume_lots"] = 2100
    picks2 = select_picks(rows, intra)
    assert "1001" in [p["code"] for p in picks2["隔日沖"]]


def test_missing_filter_fields_pass_but_marked_unverified():
    # 舊 scan 列（無季線/量能/流動性欄位）相容放行，但理由明示未驗證
    picks = select_picks(ROWS, {"1591": {"change_pct": 5.0}})
    pk = picks["波段"][0]
    assert "未驗證" in pk["rationale"] and "通過" not in pk["rationale"].split("過濾：")[1]
    assert "量能未驗證" in picks["短線"][0]["rationale"]
