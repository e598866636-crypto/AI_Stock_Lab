from datetime import date
from engines.institutional import fetch_institutional_day


class _Resp:
    def json(self):
        return {"stat": "OK", "fields": ["證券代號", "證券名稱",
                "外陸資買賣超股數(不含外資自營商)", "外資自營商買賣超股數",
                "投信買賣超股數", "自營商買賣超股數"],
                "data": [["2330", "台積電", "1,000", "200", "-300", "50"]]}


class _Sess:
    def get(self, *a, **k):
        return _Resp()


def test_t86_parse():
    df = fetch_institutional_day(date(2026, 12, 16), session=_Sess())
    assert len(df) == 1
    row = df.iloc[0]
    assert row["code"] == "2330"
    assert row["foreign_net"] == 1200
    assert row["trust_net"] == -300


def _payload():
    return {"stat": "OK", "date": "20261224",
            "fields": ["證券代號", "證券名稱",
                       "外陸資買進股數(不含外資自營商)", "外陸資賣出股數(不含外資自營商)",
                       "外陸資買賣超股數(不含外資自營商)",
                       "外資自營商買進股數", "外資自營商賣出股數", "外資自營商買賣超股數",
                       "投信買進股數", "投信賣出股數", "投信買賣超股數",
                       "自營商買賣超股數",
                       "自營商買進股數(自行買賣)", "自營商賣出股數(自行買賣)",
                       "自營商買賣超股數(自行買賣)",
                       "自營商買進股數(避險)", "自營商賣出股數(避險)",
                       "自營商買賣超股數(避險)", "三大法人買賣超股數"],
            # 6285 啟碁 2026-12-24 官方值；名稱故意給亂碼驗證 clean_name
            "data": [["6285", "啟�", "12,156,665", "13,869,735", "-1,713,070",
                      "100,000", "0", "100,000",
                      "1,488,000", "0", "1,488,000", "-350,537",
                      "591,733", "415,760", "175,973",
                      "368,104", "894,614", "-526,510", "-475,607"]]}


def test_t86_unified_caliber_and_name_fix():
    from engines.institutional import parse_t86_payload
    df = parse_t86_payload(_payload(), date(2026, 12, 24))
    r = df.iloc[0]
    assert r["name"] == "啟碁"
    assert r["foreign_net"] == -1713070 + 100000  # 含外資自營商
    assert r["dealer_net"] == -350537             # 自行買賣＋避險，非僅自行
    assert r["total_net"] == -475607


def test_t86_rejects_wrong_date_and_inconsistent_total():
    import pytest
    from engines.institutional import parse_t86_payload
    with pytest.raises(ValueError):
        parse_t86_payload(_payload(), date(2026, 12, 23))
    bad = _payload(); bad["data"][0][-1] = "0"
    with pytest.raises(ValueError):
        parse_t86_payload(bad, date(2026, 12, 24))


def test_t86_consistent_across_chip_engine_and_chip_flow(monkeypatch):
    """同日同檔：institutional / chip_engine 快照 / chip_flow 連買數字一致。"""
    from engines.chip_engine import ChipEngine
    from engines.chip_flow_engine import ChipFlowEngine
    from engines.institutional import parse_t86_payload
    from engines.name_engine import NameEngine

    parsed = parse_t86_payload(_payload(), date(2026, 12, 24))

    class Resp:
        def json(self):
            return _payload()
        def raise_for_status(self):
            pass
    monkeypatch.setattr(ChipEngine, "_throttle", classmethod(lambda cls: None))
    monkeypatch.setattr(ChipEngine, "_get_with_retry",
                        classmethod(lambda cls, *a, **k: Resp()))
    # 快照往回找最近日；固定 _fetch 回傳同一解析結果驗證取值口徑
    monkeypatch.setattr(ChipEngine, "_fetch_institutional_single_day",
                        staticmethod(lambda date_str: parsed))
    snap = ChipEngine.get_institutional_snapshot("6285")
    assert snap["foreign_net"] == int(parsed.iloc[0]["foreign_net"])
    assert snap["dealer_net"] == int(parsed.iloc[0]["dealer_net"])
    assert snap["total_net"] == int(parsed.iloc[0]["total_net"])

    flow = ChipFlowEngine.compute_institutional_streaks(lookback_days=1)
    streak = flow["streaks"]["6285"]
    assert streak["foreign"]["cumulative_shares"] == int(parsed.iloc[0]["foreign_net"])
    assert streak["dealer"]["cumulative_shares"] == int(parsed.iloc[0]["dealer_net"])
    assert flow["names"]["6285"] == "啟碁"
    assert NameEngine.get_name("6285") == "啟碁"  # 名稱統一走 name_fixes
