# -*- coding: utf-8 -*-
"""v2.10.3 雲端 v98 驗證修復測試。"""
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_grace_period_expected_day():
    from engines.auto_update import (expected_latest_trading_day,
                                     publication_pending,
                                     auto_update_decision)
    # 2026-12-29 週二；13:30-15:00 寬限應有前一交易日 12/28
    assert expected_latest_trading_day(datetime(2026,12,29,13,30)).isoformat()=="2026-12-28"
    assert expected_latest_trading_day(datetime(2026,12,29,14,59)).isoformat()=="2026-12-28"
    assert expected_latest_trading_day(datetime(2026,12,29,15,0)).isoformat()=="2026-12-29"
    assert publication_pending(datetime(2026,12,29,14,0)) is True
    assert publication_pending(datetime(2026,12,29,15,0)) is False
    d = auto_update_decision(900, "2026-12-28", now=datetime(2026,12,29,14,0), lagging_count=0)
    assert d["stale"] is False and d["should_run"] is False
    assert d["publication_pending"] is True


def _sbl_payload(date):
    return {"stat":"OK","date":date,
            "fields":["代號","名稱","前日餘額","當日賣出","當日還券","當日調整","當日餘額","次一營業日可限額","備註"],
            "data":[["2330","台積電","1000","5000","1000","0","5000","9999",""]]}


def test_sbl_fallback_to_previous_day():
    from engines.market_boards import fetch_sbl_board
    def getter(url, timeout=20):
        if "20261229" in url:
            return {"stat":"很抱歉，沒有符合條件的資料!","data":[]}
        return _sbl_payload("20261228")
    # date=None 用今日不可控，改以 monkeypatch 時間不可行；直接驗指定日不回退
    b = fetch_sbl_board(date="20261228", getter=getter)
    assert b["status"]=="ok" and b["shorting"][0]["code"]=="2330"
    b2 = fetch_sbl_board(date="20261229", getter=getter)
    assert b2["status"]=="unavailable" and b2["date"]=="20261229"


def test_sbl_fallback_logic_via_today(monkeypatch):
    import engines.market_boards as mb
    calls=[]
    def getter(url, timeout=20):
        calls.append(url)
        if len(calls)==1:
            return {"stat":"很抱歉，沒有符合條件的資料!","data":[]}
        return _sbl_payload("20261228")
    b = mb.fetch_sbl_board(getter=getter)
    assert b["status"]=="ok" and "fallback_note" in b and b["date"]=="20261228"


def test_revenue_names():
    from engines.official_fundamentals import parse_revenue_rows
    from engines.market_boards import revenue_acceleration_board
    rows=[{"公司代號":"2330","公司名稱":"台積電","資料年月":"11511",
           "營業收入-當月營收":"100","營業收入-上月比較增減(%)":"1",
           "營業收入-去年同月增減(%)":"30","累計營業收入-前期比較增減(%)":"20"}]
    parsed=parse_revenue_rows(rows)
    assert parsed["2330"]["name"]=="台積電"
    board=revenue_acceleration_board(parsed)
    assert board["acceleration"][0]["name"]=="台積電"
    board2=revenue_acceleration_board(parsed, names={"2330":"台積電TSMC"})
    assert board2["acceleration"][0]["name"]=="台積電TSMC"


def test_version_and_status_labels():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.9"' in app
    assert "最近執行狀態（該次執行）" in app
    assert "目前資料健康狀態" in app
    assert "應有收盤日：" in app
