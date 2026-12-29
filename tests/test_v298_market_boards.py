# -*- coding: utf-8 -*-
"""v2.10.0：官方榜單（借券/外資持股/ETF 折溢價/月營收加速）。

fixture 依 2026-12-29 實測官方欄位（資料日 2026-12-28）構造，
不打網路：fetch 以注入 getter 驗證失敗回 unavailable 不拋例外。
"""
import json

import pytest

from engines.market_boards import (
    LOGIC_VERSION, etf_premium_board, fetch_etf_premium_board,
    fetch_foreign_holding_board, fetch_qfii_rows,
    fetch_revenue_acceleration_board, fetch_sbl_board,
    foreign_holding_change, parse_etf_nav, parse_qfii_rows,
    parse_sbl_rows, revenue_acceleration_board, sbl_boards)
from engines.official_fundamentals import parse_revenue_rows

SBL_FIELDS = ["代號", "名稱", "前日餘額", "賣出", "買進", "現券",
              "今日餘額", "次一營業日限額", "前日餘額", "當日賣出",
              "當日還券", "當日調整", "當日餘額", "次一營業日可限額",
              "備註"]
QFII_FIELDS = ["證券代號", "證券名稱", "國際證券編碼", "發行股數",
               "外資及陸資尚可投資股數", "全體外資及陸資持有股數",
               "外資及陸資尚可投資比率", "全體外資及陸資持股比率",
               "外資及陸資共用法令投資上限比率", "陸資法令投資上限比率",
               "與前日異動原因(註)",
               "最近一次上市公司申報外資及陸資持股異動日期"]


def _sbl_payload():
    # 2330 加空淨 +800 張（調整 -500 張不計入淨額）；2317 回補淨 -600 張；
    # 1101 淨 0；9999 賣出缺值應剔除（不以 0 填）
    return {"stat": "OK", "date": "20261228", "hints": "單位：股",
            "fields": SBL_FIELDS, "data": [
                ["2330", "台積電", "1,000", "0", "0", "0", "1,000",
                 "9,000,000", "10,000,000", "1,000,000", "200,000",
                 "-500,000", "10,300,000", "443,739", " "],
                ["2317", "鴻海", "0", "0", "0", "0", "0", "9,000,000",
                 "5,000,000", "100,000", "700,000", "0", "4,400,000",
                 "300,000", " "],
                ["1101", "台泥", "0", "0", "0", "0", "0", "9,000,000",
                 "2,000,000", "50,000", "50,000", "0", "2,000,000",
                 "100,000", "X "],
                ["9999", "缺值", "0", "0", "0", "0", "0", "0",
                 "0", "-", "0", "0", "0", "0", " "],
            ]}


def _qfii_payload(date, rows):
    return {"stat": "OK", "date": date, "selectType": "ALLBUT0999",
            "fields": QFII_FIELDS, "data": rows}


def _qfii_row(code, name, issued, held, pct, reason=""):
    return [code, name, f"TW000{code}004", f"{issued:,}",
            f"{issued - held:,}", f"{held:,}", round(100 - pct, 2), pct,
            "100.00", "100.00", reason, "115/04/28"]


def test_sbl_parse_lots_and_adjustment_excluded():
    assert LOGIC_VERSION == 100
    rows = parse_sbl_rows(_sbl_payload())
    assert [r["code"] for r in rows] == ["2330", "2317", "1101"]
    tsmc = rows[0]
    assert tsmc["sold_lots"] == 1000 and tsmc["returned_lots"] == 200
    assert tsmc["net_lots"] == 800            # 調整 -500 張不計入
    assert tsmc["adjustment_lots"] == -500    # 原值保留供對照
    assert tsmc["balance_lots"] == 10300
    assert tsmc["next_day_limit_lots"] == 443.739  # 非整千股保留小數
    assert rows[2]["remark"] == "X"
    board = sbl_boards(rows, top_n=20)
    assert board["status"] == "ok" and board["date"] == "20261228"
    assert [r["code"] for r in board["shorting"]] == ["2330"]
    assert [r["code"] for r in board["covering"]] == ["2317"]
    assert board["unchanged"] == 1 and "排除「當日調整」" in \
        board["definition"]
    assert parse_sbl_rows({"stat": "查詢日期錯誤"}) == []
    assert sbl_boards([])["status"] == "empty"


def test_qfii_parse_and_holding_change_pp():
    today = parse_qfii_rows(_qfii_payload("20261228", [
        _qfii_row("2330", "台積電", 100_000_000, 67_500_000, 67.50),
        _qfii_row("2317", "鴻海", 100_000_000, 30_000_000, 30.00),
        _qfii_row("1101", "台泥", 110_000_000, 11_000_000, 10.00,
                  reason="2"),   # 股本變動
        _qfii_row("9998", "新上市", 10_000_000, 1_000_000, 10.00),
    ]))
    assert today[0]["foreign_holding_pct"] == 67.50
    assert today[0]["issued_shares"] == 100_000_000
    # 無 prior：明示累積中，不編造變化
    acc = foreign_holding_change(today)
    assert acc["status"] == "accumulating"
    assert acc["missing"] == ["prior_snapshot"] and acc["increase"] == []
    prior = parse_qfii_rows(_qfii_payload("20261224", [
        _qfii_row("2330", "台積電", 100_000_000, 67_000_000, 67.00),
        _qfii_row("2317", "鴻海", 100_000_000, 30_800_000, 30.80),
        _qfii_row("1101", "台泥", 100_000_000, 11_000_000, 11.00),
        _qfii_row("8888", "已下市", 10_000_000, 1_000_000, 10.00),
    ]))
    board = foreign_holding_change(today, prior, top_n=20)
    assert board["status"] == "ok"
    assert board["date"] == "20261228" and board["prior_date"] == "20261224"
    assert [r["code"] for r in board["increase"]] == ["2330"]
    assert board["increase"][0]["change_pp"] == 0.50
    assert board["increase"][0]["held_change_lots"] == 500
    # 1101 比率 -1.00pp 但股本變動，須標記不可逕讀為外資賣出
    assert [r["code"] for r in board["decrease"]] == ["1101", "2317"]
    assert board["decrease"][0]["issued_shares_changed"] is True
    assert board["decrease"][0]["change_reason"] == "2"
    assert board["excluded_new"] == 1
    assert board["excluded_missing_prior"] == 1
    assert parse_qfii_rows(
        {"stat": "查詢日期大於可查詢最大日期，請重新查詢!",
         "total": 0}) == []


def _etf_text():
    return json.dumps({"a1": [
        {"msgArray": [
            {"a": "0050", "b": "元大台灣50", "c": 27163000000,
             "d": 5500000, "e": 90.70, "f": 90.64, "g": 0.07,
             "h": "88.8100", "i": "20261229", "j": "13:05:15",
             "k": "1"},
            {"a": "00679B", "b": "元大美債20年", "c": "5628692000",
             "d": "0", "e": "26.09", "f": "26.0538", "g": "0.14",
             "h": "26.1998", "i": "20261229", "j": "13:05:15",
             "k": "3"},
        ], "refURL": "https://example.invalid/etf", "rtCode": "0000"},
        {"msgArray": [
            {"a": "00416A", "b": "台新臺灣中小", "c": "812597000",
             "d": "0", "e": "7.31", "f": "7.33", "g": "-0.27",
             "h": "7.03", "i": "20261229", "j": "13:04:45", "k": "1"},
            {"a": "00999", "b": "無成交", "c": "1000", "d": "0",
             "e": "0", "f": "未結出", "g": "-", "h": "10.00",
             "i": "20261229", "j": "13:04:45", "k": "1"},
        ], "refURL": "https://example.invalid/etf2", "rtCode": "0000"},
        {},
    ]}, ensure_ascii=False)


def test_etf_parse_and_premium_board():
    rows = parse_etf_nav(_etf_text())
    assert len(rows) == 4
    by_code = {r["code"]: r for r in rows}
    assert by_code["0050"]["market_price"] == 90.70      # e=成交價
    assert by_code["0050"]["estimated_nav"] == 90.64     # f=預估淨值
    assert by_code["0050"]["reported_premium_pct"] == 0.07
    assert by_code["00999"]["market_price"] is None      # 0 不當市價
    assert by_code["00999"]["estimated_nav"] is None     # 未結出不填 0
    board = etf_premium_board(rows, top_n=20)
    assert board["status"] == "ok" and board["eligible"] == 3
    assert board["excluded_invalid"] == 1
    assert [r["code"] for r in board["premium"]] == ["00679B", "0050"]
    assert board["premium"][0]["premium_pct"] == pytest.approx(
        (26.09 - 26.0538) / 26.0538 * 100, abs=1e-4)
    assert [r["code"] for r in board["discount"]] == ["00416A"]
    assert board["as_of"] == "20261229 13:05:15"
    assert board["timestamp_range"] == ["20261229 13:04:45",
                                         "20261229 13:05:15"]
    assert parse_etf_nav("not json") == []
    assert etf_premium_board([])["status"] == "empty"


def test_revenue_acceleration_board_reuses_official_fields():
    rev = parse_revenue_rows([
        {"公司代號": "2330", "資料年月": "11511",
         "營業收入-當月營收": "300,000,000",
         "營業收入-上月比較增減(%)": "5.0",
         "營業收入-去年同月增減(%)": "30.0",
         "累計營業收入-前期比較增減(%)": "20.0"},
        {"公司代號": "2317", "資料年月": "11511",
         "營業收入-當月營收": "500,000,000",
         "營業收入-上月比較增減(%)": "12.0",
         "營業收入-去年同月增減(%)": "25.0",
         "累計營業收入-前期比較增減(%)": "15.0"},
        {"公司代號": "1101", "資料年月": "11510",
         "營業收入-當月營收": "10,000,000",
         "營業收入-上月比較增減(%)": "-3.0",
         "營業收入-去年同月增減(%)": "-10.0",
         "累計營業收入-前期比較增減(%)": "5.0"},
        {"公司代號": "9999", "資料年月": "11511",
         "營業收入-當月營收": "1,000",
         "營業收入-上月比較增減(%)": "-",
         "營業收入-去年同月增減(%)": "-",
         "累計營業收入-前期比較增減(%)": "5.0"},
    ])
    board = revenue_acceleration_board(rev, top_n=20,
                                       names={"2330": "台積電"})
    assert board["status"] == "ok" and board["eligible"] == 3
    assert board["excluded_missing"] == 1
    # 加速差同為 +10pp 時以月增% 次排序：2317（12%）在 2330（5%）前
    assert [r["code"] for r in board["acceleration"]] == ["2317", "2330"]
    assert board["acceleration"][0]["acceleration_pp"] == 10.0
    assert board["acceleration"][1]["name"] == "台積電"
    assert [r["code"] for r in board["deceleration"]] == ["1101"]
    assert board["revenue_month"] == "11511"
    assert board["other_month_rows"] == 1
    assert "累計含當月" in board["definition"]


def _boom(url, timeout=20):
    raise ConnectionError("offline")


def test_fetch_failures_return_unavailable_not_raise():
    assert fetch_sbl_board("20261228", getter=_boom)["status"] == \
        "unavailable"
    assert fetch_qfii_rows("20261228", getter=_boom)["rows"] == []
    assert fetch_etf_premium_board(getter=_boom)["status"] == "unavailable"
    assert fetch_revenue_acceleration_board(getter=_boom)["status"] == \
        "unavailable"
    # 當日未公布：stat=OK 但 data 空，不得冒充空榜單
    empty = fetch_sbl_board(
        "20261229",
        getter=lambda url, timeout=20: {"stat": "OK", "date": "20261229",
                                        "fields": SBL_FIELDS, "data": []})
    assert empty["status"] == "unavailable" and "空資料" in empty["reason"]
    # 日期超過可查範圍：stat 非 OK
    future = fetch_foreign_holding_board(
        "20261229",
        getter=lambda url, timeout=20: {
            "stat": "查詢日期大於可查詢最大日期，請重新查詢!", "total": 0})
    assert future["status"] == "unavailable"
    assert fetch_sbl_board("2026/13/99", getter=_boom)["status"] == \
        "unavailable"


def test_fetch_success_paths_with_injected_getter():
    seen = []

    def getter(url, timeout=20):
        seen.append(url)
        if "TWT93U" in url:
            return _sbl_payload()
        if "MI_QFIIS" in url:
            return _qfii_payload("20261228", [
                _qfii_row("2330", "台積電", 100_000_000, 67_500_000,
                          67.50)])
        if "all_etf" in url:
            return _etf_text()
        if "t187ap05_L" in url:
            return [{"公司代號": "2330", "資料年月": "11511",
                     "營業收入-當月營收": "300,000,000",
                     "營業收入-上月比較增減(%)": "5.0",
                     "營業收入-去年同月增減(%)": "30.0",
                     "累計營業收入-前期比較增減(%)": "20.0"}]
        raise ConnectionError("tpex down")   # 上櫃單邊失敗

    sbl = fetch_sbl_board("2026-12-28", getter=getter)
    assert sbl["status"] == "ok" and sbl["shorting"][0]["code"] == "2330"
    assert "date=20261228" in seen[0]

    foreign = fetch_foreign_holding_board("20261228", getter=getter)
    assert foreign["status"] == "accumulating"     # 無 prior 明示
    assert foreign["rows"][0]["code"] == "2330"    # 附今日快照供累積
    assert "selectType=ALLBUT0999" in seen[-1]

    etf = fetch_etf_premium_board(getter=getter)
    assert etf["status"] == "ok" and etf["premium"]

    rev = fetch_revenue_acceleration_board(getter=getter)
    assert rev["status"] == "ok" and rev["missing"] == ["上櫃"]
    assert rev["acceleration"][0]["code"] == "2330"
