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
