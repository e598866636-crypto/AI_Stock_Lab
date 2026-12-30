# -*- coding: utf-8 -*-
"""v2.9.68：5 日累計估計金額、產業熱力圖、注意/處置燈號、
籌碼天數窗、資料管理入口整合。"""
import pathlib
from datetime import date

import pandas as pd

from engines.chip_windows import (rank_window_balance, rank_window_cumulative,
                                  window_balance_change, window_sum)
from engines.industry_heatmap import (build_industry_heatmap,
                                      industry_rotation_summary)
from engines.notice_disposal import (badge_for, parse_period, parse_roc_date,
                                     parse_tpex_attention, parse_tpex_disposal,
                                     parse_twse_disposal, parse_twse_notice)
from engines.streak_stats import (attach_estimates, compute_streaks,
                                  sort_streak_rows, streak_summary, _connect)

APP = pathlib.Path(__file__).resolve().parents[1] / "app.py"
SRC = APP.read_text(encoding="utf-8")


def _inst_df(days=7):
    rows = []
    for i in range(days):
        rows.append({"date": f"2026-12-{14+i:02d}", "code": "2330", "name": "台積電",
                     "foreign_net": 1000_000, "trust_net": 0, "dealer_net": 0})
    return pd.DataFrame(rows)


def test_cum5_lots_window():
    out = compute_streaks(_inst_df(7), "foreign").iloc[0]
    assert out["cum5_lots"] == 5000 and out["cum5_days"] == 5
    assert out["cum_lots"] == 7000  # 連續累計不受 5 日窗影響
    short = compute_streaks(_inst_df(3), "foreign").iloc[0]
    assert short["cum5_lots"] == 3000 and short["cum5_days"] == 3


def test_attach_estimates_missing_close():
    rows = [{"code": "2330", "cum5_lots": 5000.0},
            {"code": "9999", "cum5_lots": 100.0}]
    out = attach_estimates(rows, {"2330": (1000.0, "2026-12-24")})
    # 5000 張 × 1000 股 × 1000 元 = 50 億 = 500,000 萬元
    assert out[0]["est_amount_5d_wan"] == 500000.0
    assert out[0]["close_date"] == "2026-12-24"
    assert out[1]["est_amount_5d_wan"] is None  # 缺收盤標缺項不編造


def test_sort_streak_rows_missing_last():
    rows = [{"code": "a", "streak": 3, "est_amount_5d_wan": None},
            {"code": "b", "streak": 5, "est_amount_5d_wan": 10.0},
            {"code": "c", "streak": 4, "est_amount_5d_wan": 99.0}]
    assert [r["code"] for r in sort_streak_rows(rows, "est_amount_5d_wan")] == ["c", "b", "a"]
    sell = [{"code": "a", "streak": -3, "cum5_lots": -100.0},
            {"code": "b", "streak": -9, "cum5_lots": -50.0}]
    assert [r["code"] for r in sort_streak_rows(sell, "cum5_lots", "sell")] == ["a", "b"]


def test_streak_summary_estimates_from_db(tmp_path):
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                     [(r.date, r.code, r.name, r.foreign_net, r.trust_net, r.dealer_net)
                      for r in _inst_df(7).itertuples()])
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, close REAL)")
    conn.execute("INSERT INTO stock_prices VALUES ('2330','2026-12-20',1000)")
    conn.commit(); conn.close()
    s = streak_summary("foreign", db_path=db)
    assert s["buy_all"][0]["cum5_lots"] == 5000
    assert s["buy_all"][0]["est_amount_5d_wan"] == 500000.0
    assert s["close_coverage"] == {"with_close": 1, "total": 1}
    assert "以最新收盤估算" in s["estimate_caliber"]


def test_industry_heatmap_normalized():
    scan = pd.DataFrame([
        {"代號": "2330", "trend_score": 90, "狀態": "強勢", "60日漲幅%": 20.0},
        {"代號": "2317", "trend_score": 80, "狀態": "強勢", "60日漲幅%": 10.0},
        {"代號": "1101", "trend_score": 30, "狀態": "弱勢", "60日漲幅%": -5.0},
        {"代號": "9999", "trend_score": 50, "狀態": "中性", "60日漲幅%": 0.0},
    ])
    directory = pd.DataFrame([
        {"code": "2330", "industry": "半導體業"},
        {"code": "2317", "industry": "半導體業"},
        {"code": "1101", "industry": "水泥工業"},
    ])
    heat = build_industry_heatmap(scan, directory)
    assert heat["industries"][0] == "半導體業"
    assert "未分類" in heat["industries"]  # 名錄缺漏不丟棄
    assert heat["z"][0][1] == 1.0  # 平均趨勢強度最高正規化為 1
    assert all(0.0 <= v <= 1.0 for row in heat["z"] for v in row)
    summary = industry_rotation_summary(heat["agg"])
    assert "半導體業" in summary["strong"][0]
    assert build_industry_heatmap(pd.DataFrame(), directory)["agg"].empty


def test_notice_disposal_parsers_and_badge():
    assert parse_roc_date("115/12/24") == date(2026, 12, 24)
    assert parse_roc_date("115.12.23") == date(2026, 12, 23)
    assert parse_period("115/12/21～115/12/28") == (date(2026, 12, 21), date(2026, 12, 28))
    twse_notice = {"stat": "OK",
                   "fields": ["編號", "證券代號", "證券名稱", "累計次數",
                              "注意交易資訊", "日期", "收盤價", "本益比"],
                   "data": [[1, "2330", "台積電", "1", "漲幅達標", "115.12.24", "1000", "20"]]}
    rows = parse_twse_notice(twse_notice)
    assert rows[0]["code"] == "2330" and rows[0]["date"] == date(2026, 12, 24)
    twse_disp = {"stat": "OK",
                 "fields": ["編號", "公布日期", "證券代號", "證券名稱", "累計",
                            "處置條件", "處置起迄時間", "處置措施", "處置內容", "備註"],
                 "data": [[1, "115/12/18", "2317", "鴻海", 1, "連續三次",
                           "115/12/21～115/12/28", "第一次處置", "內容", ""]]}
    disp = parse_twse_disposal(twse_disp)
    assert disp[0]["period_end"] == date(2026, 12, 28)
    tpex_att = {"tables": [{"fields": ["編號", "證券代號", "證券名稱", "累計",
                                       "注意交易資訊", "公告日期", "收盤價", "本益比", "link"],
                            "data": [[1, "3081", "聯亞", 22, "本益比高", "115/12/24",
                                      "1285.00", "81.95", "x"]]}]}
    assert parse_tpex_attention(tpex_att)[0]["market"] == "上櫃"
    tpex_disp = {"tables": [{"fields": ["編號", "公布日期", "證券代號", "證券名稱", "累計",
                                        "處置起訖時間", "處置原因", "處置措施", "處置內容",
                                        "收盤價", "本益比", " "],
                              "data": [[1, "115/12/23", "3259",
                                        "鑫創(../../mainboard/listed/company-detail.html?code=3259)",
                                        2, "115/12/24~115/12/31", "連續3個營業日",
                                        "再次處置", "內容", "100", "10", ""]]}]}
    parsed = parse_tpex_disposal(tpex_disp)
    assert parsed[0]["name"] == "鑫創"  # 連結殘段清除
    data = {"attention": {"2330": rows}, "disposal": {"2317": disp}, "missing": []}
    assert badge_for("2317", data, date(2026, 12, 24)).startswith("🔴 處置中")  # v2.9.97 附倒數
    assert badge_for("2317", data, date(2026, 12, 20)) == "🟠 處置將開始"
    assert badge_for("2330", data, date(2026, 12, 24)) == "🟡 近期注意"
    assert badge_for("1101", data, date(2026, 12, 24)) == "—"
    assert badge_for("1101", {"attention": {}, "disposal": {},
                               "missing": ["TWSE注意"]}) == "缺項"


def test_chip_windows():
    assert window_sum([1, 2, 3, 4, 5, 6], 5) == (20.0, 5)
    assert window_sum([1, 2], 20) == (3.0, 2)  # 不足窗標實際天數
    assert window_balance_change([100, 110, 130], 2) == (30.0, 2)
    assert window_balance_change([100], 5) == (None, 0)
    streaks = {"2330": {"foreign": {"days": 3,
                                    "daily_net_shares": [1000_000] * 10}},
               "2317": {"foreign": {"days": 2,
                                    "daily_net_shares": [-500_000] * 10}}}
    ranked = rank_window_cumulative(streaks, "foreign", 5, names={"2330": "台積電"})
    assert ranked["買超前N名"].iloc[0]["5日累計張數"] == 5000
    assert ranked["賣超前N名"].iloc[0]["代碼"] == "2317"
    margin = {"2330": {"margin_balance": {"days": 2,
                                          "daily_balances": [1000_000, 900_000, 700_000]}}}
    bal = rank_window_balance(margin, "margin_balance", 2)
    assert bal["減少前N名"].iloc[0]["2日變化張數"] == -300


def test_data_management_entry_integrated():
    assert '"🗂️ 資料管理"' in SRC
    assert 'mode_options = ["🏠 市場總覽"' in SRC
    # 側欄單一入口；兩頁籤保留原名與全部功能可達
    assert '"🤖 資料同步", "🧰 資料品質中心"]' in SRC  # 頁籤選項
    assert 'mode == "🗂️ 資料管理" and _data_mgmt_tab == "🧰 資料品質中心"' in SRC
    assert 'mode == "🗂️ 資料管理" and _data_mgmt_tab == "🤖 資料同步"' in SRC
    assert 'APP_VERSION = "v2.12.3"' in SRC
