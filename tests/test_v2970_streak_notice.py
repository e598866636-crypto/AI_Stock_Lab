# -*- coding: utf-8 -*-
"""v2.9.70 子任務A：官方收盤覆蓋、賣超正天數＋direction、燈號去重。"""
from datetime import date

import pandas as pd
import pytest

from engines.notice_disposal import (badge_for, fetch_notice_disposal,
                                     notice_disposal_caption)
from engines.streak_core import directional_streak, signed_streak, streak_dict
from engines.streak_stats import (TPEX_CLOSE_SOURCE, TWSE_CLOSE_SOURCE,
                                  _connect, attach_estimates,
                                  fetch_official_closes, merge_closes,
                                  parse_tpex_daily_close,
                                  parse_twse_stock_day_all, sort_streak_rows,
                                  streak_summary)

DAY = date(2026, 12, 24)
TWSE_CSV = (
    "日期,證券代號,證券名稱,成交股數,成交金額,開盤價,最高價,最低價,收盤價,漲跌價差,成交筆數\n"
    '"1151224","2330","台積電","1000000","1000000000","990.00","1010.00","980.00","1000.00","10.00","1000"\n'
    '"1151224","2409","友達","1000000","20000000","19.00","20.00","18.50","--","0.00","1000"\n'
)
TPEX_PAYLOAD = {
    "stat": "ok", "date": "20261224",
    "tables": [{"title": "上櫃股票每日收盤行情(不含定價)", "date": "115/12/24",
                "fields": ["代號", "名稱", "收盤 ", "漲跌", "開盤 ", "最高 ",
                           "最低", "成交股數  ", " 成交金額(元)"],
                "data": [["8069", "元太", "200.00", "+1.00", "198.00",
                          "202.00", "197.00", "1,000,000", "200,000,000"],
                         ["9999", "異常", "999999.00", "+1.00", "10.00",
                          "11.00", "9.00", "1,000", "10,000"]]}]}


class _Resp:
    def __init__(self, text="", payload=None):
        self.text, self._payload = text, payload

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


class _CloseSession:
    def __init__(self, fail_tpex=False, fail_all=False):
        self.fail_tpex, self.fail_all = fail_tpex, fail_all
        self.urls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.urls.append((url, params))
        if self.fail_all:
            raise ConnectionError("down")
        if "MI_INDEX" in url:
            assert params["date"] == "20261224"
            return _Resp(payload={"stat": "OK", "date": "20261224", "tables": [
                {"title": "115年12月24日 每日收盤行情(全部)",
                 "fields": ["證券代號", "證券名稱", "最高價", "最低價", "收盤價"],
                 "data": [["2330", "台積電", "1010.00", "980.00", "1000.00"],
                          ["2409", "友達", "20.00", "18.50", "--"]]}]})
        if "afterTrading/otc" in url:
            assert params["type"] == "EW" and params["date"] == "2026/12/24"
            if self.fail_tpex:
                raise ConnectionError("tpex down")
            return _Resp(payload=TPEX_PAYLOAD)
        raise AssertionError(url)


def test_parse_twse_stock_day_all_validates_date_fields_magnitude():
    closes, meta = parse_twse_stock_day_all(TWSE_CSV, DAY)
    assert closes["2330"] == (1000.0, "2026-12-24", TWSE_CLOSE_SOURCE)
    assert "2409" not in closes  # 收盤「--」缺項，不以參考價冒充
    assert meta["date"] == "2026-12-24" and meta["valid"] == 1
    with pytest.raises(ValueError, match="未來"):
        parse_twse_stock_day_all(TWSE_CSV.replace("1151224", "1151225"), DAY)
    with pytest.raises(ValueError, match="過舊"):
        parse_twse_stock_day_all(TWSE_CSV.replace("1151224", "1151201"), DAY)
    with pytest.raises(ValueError, match="欄位缺"):
        parse_twse_stock_day_all("日期,證券代號\n1151224,2330\n", DAY)
    # 欄位錯位量級：收盤遠超當日最高價的列不列入；異常列多於有效列
    # 時整表拒用（疑欄位錯位），不硬湊部分資料
    bad = TWSE_CSV.replace('"1000.00","10.00"', '"999999.00","10.00"')
    with pytest.raises(ValueError, match="量級異常"):
        parse_twse_stock_day_all(bad, DAY)


def test_parse_tpex_daily_close_trailing_space_fields_and_dates():
    closes, meta = parse_tpex_daily_close(TPEX_PAYLOAD, DAY)
    assert closes["8069"] == (200.0, "2026-12-24", TPEX_CLOSE_SOURCE)
    assert "9999" not in closes and meta["invalid"] == 1  # 量級異常列剔除
    mismatch = {"stat": "ok", "date": "20261223",
                "tables": [dict(TPEX_PAYLOAD["tables"][0])]}
    with pytest.raises(ValueError, match="不一致"):
        parse_tpex_daily_close(mismatch, DAY)
    with pytest.raises(ValueError, match="欄位缺"):
        parse_tpex_daily_close({"stat": "ok", "date": "20261224",
                                "tables": [{"date": "115/12/24",
                                            "fields": ["代號"], "data": []}]}, DAY)


def test_fetch_official_closes_partial_failure_marks_missing_reason():
    out = fetch_official_closes(DAY, session=_CloseSession())
    assert set(out["closes"]) == {"2330", "8069"}
    assert out["missing_reasons"] == []
    assert {m["source"] for m in out["sources"]} == {TWSE_CLOSE_SOURCE,
                                                     TPEX_CLOSE_SOURCE}
    out = fetch_official_closes(DAY, session=_CloseSession(fail_tpex=True))
    assert set(out["closes"]) == {"2330"}  # 一邊失敗另一邊照常
    assert len(out["missing_reasons"]) == 1
    assert "TPEx" in out["missing_reasons"][0]
    assert "ConnectionError" in out["missing_reasons"][0]


def test_merge_closes_newer_wins_tie_official_and_attach_source():
    local = {"2330": (900.0, "2026-12-23"), "2317": (200.0, "2026-12-24")}
    official = {"2330": (1000.0, "2026-12-24", TWSE_CLOSE_SOURCE),
                "2317": (190.0, "2026-12-23", TWSE_CLOSE_SOURCE)}
    merged = merge_closes(local, official)
    assert merged["2330"][0] == 1000.0  # 較新官方
    assert merged["2317"][0] == 200.0   # 較新本機
    assert merged["2317"][2] == "本機 stock_prices"
    rows = attach_estimates([{"code": "2330", "cum5_lots": 10.0},
                             {"code": "9999", "cum5_lots": 10.0}],
                            merged, missing_reason="官方表缺項測試")
    assert rows[0]["close_source"] == TWSE_CLOSE_SOURCE
    assert rows[0]["close_missing_reason"] is None
    assert rows[1]["est_amount_5d_wan"] is None
    assert rows[1]["close_missing_reason"] == "官方表缺項測試"


def _summary_db(tmp_path):
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    rows = []
    for i in range(3):  # 2330 連買、8069（上櫃）連賣
        d = f"2026-12-{22+i}"
        rows += [(d, "2330", "台積電", 1000_000, 0, 0),
                 (d, "8069", "元太", -1000_000, 0, 0)]
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)", rows)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, close REAL)")
    conn.execute("INSERT INTO stock_prices VALUES ('2330','2026-12-23',900)")
    conn.commit(); conn.close()
    return db


def test_summary_official_closes_raise_coverage_and_sell_positive(tmp_path):
    s = streak_summary("foreign", db_path=_summary_db(tmp_path),
                       session=_CloseSession())
    assert s["universe"] == 2
    assert s["close_coverage"] == {"with_close": 2, "total": 2}
    assert s["close_coverage_pct"] == 100.0
    assert s["close_sources"] == {TWSE_CLOSE_SOURCE: 1, TPEX_CLOSE_SOURCE: 1}
    assert s["close_source_dates"][TWSE_CLOSE_SOURCE] == "2026-12-24"
    assert s["close_missing_reasons"] == []
    sell = s["sell_all"][0]
    assert sell["code"] == "8069" and sell["streak"] == 3
    assert sell["direction"] == "賣超" and sell["signed_streak"] == -3
    assert sell["latest_close"] == 200.0 and sell["est_amount_5d_wan"] is not None
    assert s["buy_all"][0]["direction"] == "買超"
    assert s["counts"]["sell_total"] == 1 and s["counts"]["sell>=3"] == 1


def test_summary_official_failure_falls_back_local_with_reason(tmp_path):
    s = streak_summary("foreign", db_path=_summary_db(tmp_path),
                       session=_CloseSession(fail_all=True))
    assert s["close_coverage"] == {"with_close": 1, "total": 2}  # 僅本機 2330
    assert s["close_coverage_pct"] == 50.0
    assert len(s["close_missing_reasons"]) == 2
    sell = s["sell_all"][0]
    assert sell["est_amount_5d_wan"] is None
    assert "缺項" in sell["close_missing_reason"]


def test_directional_streak_and_sort_compatibility():
    assert directional_streak([5, -1, -2]) == (2, "賣超", -3.0)
    assert directional_streak([5, 0]) == (0, "零方向", 0.0)
    assert signed_streak([5, -1, -2]) == (-2, -3.0)  # 內部有號格式不變
    d = streak_dict([-1000, -2000])
    assert d["days"] == 2 and d["direction"] == "sell"
    assert d["direction_zh"] == "賣超"
    new = [{"code": "a", "streak": 3, "direction": "賣超", "cum5_lots": -100.0},
           {"code": "b", "streak": 9, "direction": "賣超", "cum5_lots": -50.0}]
    legacy = [dict(r, streak=-r["streak"]) for r in new]
    assert [r["code"] for r in sort_streak_rows(new, "streak", "sell")] == ["b", "a"]
    assert [r["code"] for r in sort_streak_rows(legacy, "streak", "sell")] == ["b", "a"]
    # 有號張數排序不變：賣超最負在前
    assert [r["code"] for r in sort_streak_rows(new, "cum5_lots", "sell")] == ["a", "b"]


class _NoticeSession:
    def get(self, url, params=None, headers=None, timeout=None):
        if "announcement/notice" in url:  # 2330 兩筆注意＋變體代號一筆
            return _Resp(payload={"stat": "OK",
                                  "fields": ["證券代號", "證券名稱", "日期", "注意交易資訊"],
                                  "data": [["2330", "台積電", "115.12.24", "漲幅"],
                                           ["2330", "台積電", "115.12.23", "量增"],
                                           ["2330.TW", "台積電", "115.12.22", "價量"],
                                           ["2317", "鴻海", "115.12.24", "漲幅"]]})
        if "announcement/punish" in url:  # 2317 兩段處置（同檔多筆）
            return _Resp(payload={"stat": "OK",
                                  "fields": ["公布日期", "證券代號", "證券名稱",
                                             "處置起迄時間", "處置措施"],
                                  "data": [["115/12/18", "2317", "鴻海",
                                            "115/12/21～115/12/28", "第一次"],
                                           ["115/12/20", "2317", "鴻海",
                                            "115/12/29～116/01/05", "再次"]]})
        if "bulletin/attention" in url:
            return _Resp(payload={"tables": [{
                "fields": ["證券代號", "證券名稱", "公告日期", "注意交易資訊"],
                "data": [["8069", "元太", "115/12/24", "漲幅"],
                         ["8069", "元太", "115/12/23", "量增"]]}]})
        if "bulletin/disposal" in url:
            return _Resp(payload={"tables": [{
                "fields": ["公布日期", "證券代號", "證券名稱", "處置起訖時間", "處置措施"],
                "data": [["115/12/23", "8069", "元太",
                          "115/12/24~115/12/31", "第一次"]]}]})
        raise AssertionError(url)


def test_notice_disposal_dedup_counts_and_caption_caliber():
    data = fetch_notice_disposal(today=DAY, session=_NoticeSession())
    # 同代號多筆只計一檔：注意 2330/2317/8069、處置 2317/8069
    assert data["attention_count"] == 3 and data["disposal_count"] == 2
    assert data["flagged_count"] == 3  # 注意∪處置去重
    assert data["attention_rows"] == 6 and data["disposal_rows"] == 3
    assert data["source_counts"]["TWSE注意"] == 4       # 原始筆數
    assert data["source_unique_counts"]["TWSE注意"] == 2  # 去重檔數
    assert data["source_unique_counts"]["TWSE處置"] == 1
    caption = notice_disposal_caption(data)
    assert "近期注意 3 檔（原始公告 6 筆）" in caption
    assert "同代號多筆公告只計一檔" in caption
    assert "TWSE注意 4 筆（去重 2 檔）" in caption
    # 代號變體輸入亦能對到燈號
    assert badge_for("2317.TW", data, DAY).startswith("🔴 處置中")  # v2.9.97 附出關倒數
    assert badge_for("2330", data, DAY) == "🟡 近期注意"
    assert "缺項" in notice_disposal_caption(None)
