"""盤後籌碼快報引擎測試（v2.9.56）。"""
from engines.chip_report import (parse_bfi82u, parse_fut_contracts_csv,
                                 parse_fut_daily_csv, parse_mi_index,
                                 parse_opt_pc_ratio, retail_indicator,
                                 sector_shares, save_chip_history, load_chip_history)


def test_parse_bfi82u():
    payload = {"data": [["自營商(自行買賣)", "4,697,471,317", "8,290,749,824", "-3,593,278,507"],
                        ["自營商(避險)", "1,785,043,962", "4,066,294,800", "-2,281,250,838"],
                        ["投信", "49,062,277,418", "56,781,244,795", "-7,718,967,377"],
                        ["外資及陸資(不含外資自營商)", "264,355,062,809", "253,965,524,739", "10,389,538,070"],
                        ["合計", "319,899,855,506", "323,103,814,158", "-3,203,958,652"]]}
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


def test_parse_bfi82u_rejects_cumulative_and_wrong_date():
    import pytest
    from engines.chip_report import parse_mi_turnover
    bad = {"stat": "OK", "date": "20261223",
           "fields": ["單位名稱", "買進金額", "賣出金額", "買賣差額"],
           "data": [["外資及陸資(不含外資自營商)", "9,000,000,000,000",
                     "9,597,020,000,000", "-597,020,000,000"]]}
    with pytest.raises(ValueError):
        parse_bfi82u(bad, expected_date="20261223")
    ok = {"stat": "OK", "date": "20261222", "data": []}
    with pytest.raises(ValueError):
        parse_bfi82u(ok, expected_date="20261223")
    ms = {"tables": [{"data": [["總計(1~15)", "732,987,265,306", "0", "0"]]}]}
    assert parse_mi_turnover(ms) == 7329.87


def test_pc_ratio_html_single_source_recompute():
    import pytest
    from engines.chip_report import PC_RATIO_CALIBER, parse_pc_ratio_html
    html = ("<table><tr><th>日期</th><th>賣權成交量</th><th>買權成交量</th>"
            "<th>買賣權成交量比率%</th><th>賣權未平倉量</th><th>買權未平倉量</th>"
            "<th>買賣權未平倉量比率%</th></tr>"
            "<tr><td>2026/12/24</td><td>133,483</td><td>106,583</td><td>125.24</td>"
            "<td>57,700</td><td>96,253</td><td>59.95</td></tr></table>")
    rows = parse_pc_ratio_html(html)
    assert rows[0]["date"] == "2026-12-24" and rows[0]["pc_ratio"] == 59.95
    assert rows[0]["put_oi"] == 57700 and rows[0]["call_oi"] == 96253
    assert "所有月份" in PC_RATIO_CALIBER and "未平倉" in PC_RATIO_CALIBER
    with pytest.raises(ValueError):  # 表上比率與口數重算不符不硬湊
        parse_pc_ratio_html(html.replace("59.95", "70.00"))


def test_parse_tpex_large_traders_vix_known_20261224():
    import pytest
    from engines.chip_report import (parse_large_traders_csv, parse_tpex_index,
                                     parse_vix_daily)
    payload = {"stat": "ok", "tables": [{
        "fields": ["日期", "開市", "最高", "最低", "收市", "漲/跌"],
        "data": [["2026/12/24", "290.96", "293.91", "286.76", "290.22", "0.28"]]}]}
    otc = parse_tpex_index(payload, "2026-12-24")
    assert otc["close"] == 290.22 and otc["change"] == 0.28 and otc["pct"] == 0.1
    with pytest.raises(ValueError):
        parse_tpex_index(payload, "2026-12-23")

    text = ("日期,商品(契約),商品名稱(契約名稱),到期月份(週別),交易人類別,"
            "前五大交易人買方,前五大交易人賣方,前十大交易人買方,前十大交易人賣方,"
            "全市場未沖銷部位數\n"
            "2026/12/24,TX,臺股期貨,202701,0,91856,62971,101932,87050,126451\n"
            "2026/12/24,TX,臺股期貨,999999,1,91856,63348,100116,87648,128715\n"
            "2026/12/24,TX,臺股期貨,999999,0,91856,63348,101991,87648,128715\n")
    lt = parse_large_traders_csv(text, "2026/12/24")
    assert lt["top5_net"] == 28508 and lt["top10_net"] == 14343

    vix = parse_vix_daily(
        "Date Closing Time Daily Index Last 1 min AVG\n"
        "20261224 13450000 37.88 37.89\n", "20261224")
    assert vix["close"] == 37.88 and vix["last_1min_avg"] == 37.89
    with pytest.raises(ValueError):  # 404 頁/逾保留窗不編造
        parse_vix_daily("<html>404</html>", "20261224")


def test_fetch_chip_report_complete_no_hardcoded_missing():
    from datetime import date
    from engines.chip_report import fetch_chip_report

    class Resp:
        def __init__(self, text="", payload=None):
            self.text, self._payload = text, payload
            self.content = text.encode()
        def json(self):
            return self._payload
        def raise_for_status(self):
            pass

    fut_contracts = ("日期,商品名稱,身份別,多方未平倉口數,空方未平倉口數,多空未平倉口數淨額\n"
                     "2026/12/24,臺股期貨,外資,1000,90000,-89000\n"
                     "2026/12/24,臺股期貨,投信,5000,1000,4000\n"
                     "2026/12/24,臺股期貨,自營商,3000,2000,1000\n")
    fut_daily = ("交易日期,契約,到期月份(週別),收盤價,漲跌%,未沖銷契約數,交易時段\n"
                 "2026/12/24,TX,202701,38000,0.5%,120000,一般\n"
                 "2026/12/24,MTX,202701,38000,0.5%,50000,一般\n"
                 "2026/12/24,TMF,202701,38000,0.5%,30000,一般\n")

    class Sess:
        def get(self, url, params=None, headers=None, timeout=None):
            params = params or {}
            if "MI_INDEX" in url and params.get("type") == "IND":
                return Resp(payload={"tables": [{"data": [
                    ["發行量加權股價指數", "38,000.00", "-", "100", "0.26", ""]]}]})
            if "MI_INDEX" in url:
                return Resp(payload={"tables": [{"data": [["總計(1~15)", "700,000,000,000"]]}]})
            if "indexInfo/inx" in url:
                return Resp(payload={"stat": "ok", "tables": [{
                    "fields": ["日期", "開市", "最高", "最低", "收市", "漲/跌"],
                    "data": [["2026/12/24", "290.96", "293.91", "286.76", "290.22", "0.28"]]}]})
            if "BFI82U" in url:
                return Resp(payload={"stat": "OK", "date": "20261224",
                    "fields": ["單位名稱", "買進金額", "賣出金額", "買賣差額"],
                    "data": [["外資及陸資(不含外資自營商)", "200,000,000,000",
                              "190,000,000,000", "10,000,000,000"],
                             ["投信", "50,000,000,000", "55,000,000,000", "-5,000,000,000"],
                             ["自營商(自行買賣)", "10,000,000,000", "11,000,000,000", "-1,000,000,000"],
                             ["合計", "260,000,000,000", "256,000,000,000", "4,000,000,000"]]})
            if "futContractsDateDown" in url:
                return Resp(text=fut_contracts)
            if "futDataDown" in url:
                return Resp(text=fut_daily)
            if "largeTraderFutDown" in url:
                return Resp(text=("日期,商品(契約),商品名稱(契約名稱),到期月份(週別),交易人類別,"
                    "前五大交易人買方,前五大交易人賣方,前十大交易人買方,前十大交易人賣方,全市場未沖銷部位數\n"
                    "2026/12/24,TX,臺股期貨,999999,0,91856,63348,101991,87648,128715\n"))
            if "pcRatioExcel" in url:
                return Resp(text=("<table><tr><th>賣權未平倉量</th><th>買權未平倉量</th></tr>"
                    "<tr><td>2026/12/24</td><td>133,483</td><td>106,583</td><td>125.24</td>"
                    "<td>57,700</td><td>96,253</td><td>59.95</td></tr></table>"))
            if "log2data_eng" in url:
                return Resp(text="Date Closing Time Daily Index Last 1 min AVG\n"
                                 "20261224 13450000 37.88 37.89\n")
            if "STOCK_DAY_ALL" in url:
                return Resp(text="日期,證券代號,成交金額\n1151224,2330,100000000000\n")
            raise AssertionError(url)

    rep = fetch_chip_report(date(2026, 12, 24), session=Sess())
    assert rep["missing"] == []
    assert rep["indices"]["otc"]["close"] == 290.22
    assert rep["large_traders"]["top5_net"] == 28508
    assert rep["large_traders"]["top10_net"] == 14343
    assert rep["vix"] == 37.88 and rep["pc_ratio"] == 59.95
    assert rep["pc_detail"]["put_oi"] == 57700
