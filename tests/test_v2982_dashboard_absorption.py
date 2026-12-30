# -*- coding: utf-8 -*-
"""v2.9.85：儀表板吸收（總覽卡/籌碼四圖/自選筆記/口徑文件）。"""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAY = date(2026, 12, 24)
DIRECTORY = {
    "2330": {"name": "台積電", "industry": "半導體業", "is_etf": False, "market": "listed"},
    "2317": {"name": "鴻海", "industry": "其他電子業", "is_etf": False, "market": "listed"},
    "0050": {"name": "元大台灣50", "industry": "", "is_etf": True, "market": "listed"},
    "8069": {"name": "元太", "industry": "光電業", "is_etf": False, "market": "otc"},
    "6488": {"name": "環球晶", "industry": "半導體業", "is_etf": False, "market": "otc"},
}
TWSE_PAYLOAD = {"stat": "OK", "date": "20261224", "tables": [{
    "title": "115年12月24日 每日收盤行情(全部)",
    "fields": ["證券代號", "證券名稱", "成交股數", "成交金額", "開盤價",
               "最高價", "最低價", "收盤價", "漲跌(+/-)", "漲跌價差"],
    "data": [["2330", "台積電", "10,000,000", "10,000,000,000", "990", "1010",
              "980", "1000.00", "+", "10.00"],
             ["2317", "鴻海", "20,000,000", "4,000,000,000", "205", "206",
              "198", "200.00", "-", "5.00"],
             ["0050", "元大台灣50", "1,000,000", "99,000,000,000", "70", "71",
              "69", "70.00", "+", "1.00"]]}]}
TPEX_PAYLOAD = {"stat": "ok", "date": "20261224", "tables": [{
    "title": "上櫃股票每日收盤行情(不含定價)", "date": "115/12/24",
    "fields": ["代號", "名稱", "收盤 ", "漲跌", "開盤 ", "最高 ", "最低",
               "成交股數  ", " 成交金額(元)"],
    "data": [["8069", "元太", "200.00", "+2.00", "198", "202", "197",
              "1,000,000", "200,000,000"],
             ["6488", "環球晶", "500.00", "0.00", "500", "505", "495",
              "100,000", "50,000,000"]]}]}


def test_version_2982():
    assert 'APP_VERSION = "v2.12.0"' in (ROOT / "app.py").read_text(encoding="utf-8")
    assert "v2.12.0" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert "v2.12.0" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_parse_daily_rows_excludes_etf_and_sign():
    from engines.dashboard_overview import (breadth_of, parse_tpex_daily_rows,
                                            parse_twse_daily_rows, sector_moves,
                                            turnover_top)
    twse, meta = parse_twse_daily_rows(TWSE_PAYLOAD, DAY, DIRECTORY)
    assert meta["date"] == "2026-12-24" and meta["excluded_non_ordinary"] == 1
    assert [r["code"] for r in twse] == ["2330", "2317"]  # 0050 ETF 排除
    assert twse[0]["change"] == 10.0 and twse[1]["change"] == -5.0  # 符號欄還原
    tpex, _ = parse_tpex_daily_rows(TPEX_PAYLOAD, DAY, DIRECTORY)
    rows = twse + tpex
    b = breadth_of(rows)
    assert (b["up"], b["down"], b["flat"], b["total"]) == (2, 1, 1, 4)
    top = turnover_top(rows)
    assert top[0]["代號"] == "2330" and top[0]["成交金額(億)"] == 100.0
    sectors = sector_moves(rows)
    semi = next(s for s in sectors if s["產業"] == "半導體業")
    assert semi["檔數"] == 2 and semi["上漲"] == 1


def test_fetch_overview_missing_not_silent():
    from engines.dashboard_overview import fetch_dashboard_overview

    class Resp:
        def __init__(self, payload):
            self._payload = payload
        def json(self):
            return self._payload
        def raise_for_status(self):
            pass

    class Sess:
        def get(self, url, params=None, headers=None, timeout=None):
            if "MI_INDEX" in url:
                return Resp(TWSE_PAYLOAD)
            if "afterTrading/otc" in url:
                raise ConnectionError("tpex down")
            raise AssertionError(url)

    # 法人明細走 institutional/streak 抓取（注入 session 會打到 T86/TPEx
    # 明細端點）——此處 monkeypatch 為空，驗證缺項明示不消失。
    import engines.dashboard_overview as mod
    orig = mod.institutional_top10
    mod.institutional_top10 = lambda day, session=None, directory=None: {
        "date": day.isoformat(), "buy_top": [], "sell_top": [], "sources": [],
        "universe": 0, "missing_reasons": ["上市 T86缺項（測試）"]}
    try:
        ov = fetch_dashboard_overview(DAY, session=Sess())
    finally:
        mod.institutional_top10 = orig
    assert ov["breadth"]["上市"]["total"] == 2  # 種子名錄宇宙（2330/2317 在白名單）
    assert any("TPEx" in m for m in ov["missing_reasons"])
    assert ov["breadth_combined"] is None  # 不合併判讀
    assert ov["display_scope"].startswith("僅上市") and ov["turnover_top"]  # v2.9.85 部分呈現
    assert ov["institutional"]["missing_reasons"]  # Top10 缺項明示


def test_chip_history_four_series_and_table():
    from engines.chip_report import (chip_history_series, chip_history_table,
                                     sector_share_deltas)
    hist = [
        {"date": "2026-12-23", "inst_futures": {"foreign": -98603},
         "retail": {"mtx": 11.69}, "vix": 36.0, "pc_ratio": 45.46,
         "inst_cash_combined": {"total": -32.04},
         "sectors": [{"name": "半導體", "share": 40.0}]},
        {"date": "2026-12-24", "inst_futures": {"foreign": -99484},
         "retail": {"mtx": 10.0}, "vix": 37.88, "pc_ratio": 59.95,
         "inst_cash_combined": {"total": 246.59},
         "sectors": [{"name": "半導體", "share": 42.0}]},
        {"date": "2026-12-28", "inst_futures": {}, "retail": {}, "sectors": []},
    ]
    out = chip_history_series(hist)
    assert out["days"] == 3 and out["valid_counts"]["vix"] == 2
    assert out["series"]["semiconductor_share"]["points"][2]["半導體資金占比(%)"] is None
    table = chip_history_table(hist, days=10)
    assert table[0]["日期"] == "2026-12-28" and table[0]["VIX"] == "缺項"
    assert table[1]["PC ratio(未平倉%)"] == 59.95
    # pp：歷史未滿 5 日明示缺項
    deltas = sector_share_deltas([{"name": "半導體", "share": 42.0}], hist,
                                 report_date="2026-12-24")
    assert deltas[0]["較前5日平均(pp)"] == "缺項" and deltas[0]["比較天數"] == "1/5"
    full = [{"date": f"2026-12-{d:02d}",
             "sectors": [{"name": "半導體", "share": 40.0}]} for d in range(15, 20)]
    deltas = sector_share_deltas([{"name": "半導體", "share": 42.5}], full,
                                 report_date="2026-12-24")
    assert deltas[0]["較前5日平均(pp)"] == 2.5


def test_daily_notes_and_watchlist_delete(tmp_path):
    from engines.db_engine import DatabaseEngine
    db = str(tmp_path / "t.db")
    assert DatabaseEngine.upsert_daily_note("2026-12-28", "盤後重點", db_path=db)["status"] == "ok"
    assert DatabaseEngine.get_daily_note("2026-12-28", db_path=db)["content"] == "盤後重點"
    DatabaseEngine.upsert_daily_note("2026-12-28", "改版", db_path=db)
    assert DatabaseEngine.get_daily_note("2026-12-28", db_path=db)["content"] == "改版"
    assert DatabaseEngine.upsert_daily_note("28/12/2026", "x", db_path=db)["status"] == "error"
    DatabaseEngine.set_watchlist_status("2464", "觀察中", note="盟立", db_path=db)
    backup = DatabaseEngine.export_watchlist_notes(db_path=db)
    assert len(backup["watchlist"]) == 1 and len(backup["daily_notes"]) == 1
    assert DatabaseEngine.delete_watchlist_status("2464", db_path=db)["status"] == "ok"
    assert DatabaseEngine.list_watchlist(db_path=db).empty
    assert DatabaseEngine.delete_daily_note("2026-12-28", db_path=db)["status"] == "ok"
    assert DatabaseEngine.get_daily_note("2026-12-28", db_path=db) is None


def test_ui_surfaces_and_docs():
    overview = (ROOT / "engines/ui_overview_workspace.py").read_text(encoding="utf-8")
    for kw in ("儀表板式市場總覽", "漲跌家數", "成交金額排行 Top10", "類股漲跌排行",
               "法人買賣超 Top10", "不靜默消失"):
        assert kw in overview
    chip = (ROOT / "engines/ui_chip_workspace.py").read_text(encoding="utf-8")
    for kw in ("歷史趨勢四圖", "近10日歷史表", "較前5日平均", "RETAIL_CALIBER"):
        assert kw in chip
    notes = (ROOT / "engines/ui_watchlist_notes.py").read_text(encoding="utf-8")
    for kw in ("Streamlit Cloud", "不持久", "下載自選＋筆記備份", "2464"):
        assert kw in notes
    doc = (ROOT / "docs/DASHBOARD_ABSORPTION_v2.9.82.md").read_text(encoding="utf-8")
    for kw in ("漲跌家數", "PC ratio", "散戶", "類股分組", "2464", "v2.9.59"):
        assert kw in doc
