"""盤後籌碼快報引擎測試（v2.9.56）。"""
from engines.chip_report import (parse_bfi82u, parse_fut_contracts_csv,
                                 parse_fut_daily_csv, parse_mi_index,
                                 parse_opt_pc_ratio, retail_indicator,
                                 sector_shares, save_chip_history, load_chip_history)


def test_parse_bfi82u():
    payload = {"data": [["自營商(自行買賣)", "0", "0", "-3,593,278,507"],
                        ["自營商(避險)", "0", "0", "-2,281,250,838"],
                        ["投信", "0", "0", "-7,718,967,377"],
                        ["外資及陸資(不含外資自營商)", "0", "0", "10,389,538,070"],
                        ["合計", "0", "0", "-3,203,958,652"]]}
    out = parse_bfi82u(payload)
    assert out["foreign"] == 103.9 and out["trust"] == -77.19
    assert out["dealer"] == -58.75 and out["total"] == -32.04


def test_parse_mi_index():
    payload = {"tables": [{"data": [["發行量加權股價指數", "37,271.13", "-", "1,396.36", "-3.61", ""],
                                    ["電子工業類指數", "2,308.26", "-", "103", "-4.28", ""]]}]}
    out = parse_mi_index(payload)
    assert out["taiex"] == {"close": 37271.13, "pct": -3.61}


def test_parse_futures_and_retail():
    text = ("日期,商品名稱,身份別,多方未平倉口數,空方未平倉口數,多空未平倉口數淨額\n"
            "2026/12/23,臺股期貨,外資,1000,99603,-98603\n")
    out = parse_fut_contracts_csv(text)
    assert out["外資"] == -98603
    daily = ("交易日期,契約,到期月份(週別),收盤價,漲跌%,未沖銷契約數,交易時段\n"
             "2026/12/23,TX,202701,37391,-3.94%,120181,一般\n"
             "2026/12/23,TX,202702,37400,-3.9%,1000,一般\n")
    d = parse_fut_daily_csv(daily, "TX")
    assert d["close"] == 37391 and d["open_interest"] == 121181
    assert retail_indicator(10000, 3000, 4169) == 11.69


def test_pc_ratio_and_sectors():
    text = ("買賣權,未沖銷契約數,交易時段\n賣權,4546,一般\n買權,10000,一般\n")
    assert parse_opt_pc_ratio(text) == 45.46
    rows = [{"code": "2330", "value": "311"}, {"code": "2317", "value": "689"}]
    shares = sector_shares(rows, {"2330": "半導體業", "2317": "其他電子業"})
    assert shares[0] == {"name": "半導體", "share": 31.1}


def test_history_roundtrip(tmp_path):
    db = str(tmp_path / "t.db")
    save_chip_history({"date": "2026-12-23", "indices": {"taiex": {"close": 37271.13}}}, db)
    hist = load_chip_history(db_path=db)
    assert hist[0]["date"] == "2026-12-23"
