# -*- coding: utf-8 -*-
"""v2.9.96：估值分位累積/河流圖、股利品質卡、事件行事曆、六項體檢卡。"""
import pathlib
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _seed_valuation(db, code="2330", n=25, pe_start=10.0):
    from engines.valuation_history import record_valuation_snapshot
    base = date(2026, 11, 2)
    for i in range(n):
        day = (base + timedelta(days=i)).isoformat()
        pe = pe_start + i  # 10..34
        record_valuation_snapshot(
            {code: {"pe_ratio": pe, "price_to_book": 1.0 + i * 0.1,
                    "dividend_yield_pct": 2.0, "close": pe * 5.0}},
            day, db_path=db)


def test_valuation_snapshot_idempotent_and_empty_skip(tmp_path):
    from engines.valuation_history import record_valuation_snapshot
    db = str(tmp_path / "v.db")
    rows = {"2330": {"pe_ratio": 20.0, "price_to_book": 5.0,
                     "dividend_yield_pct": 1.5, "close": 1000.0},
            "9999": {"pe_ratio": None, "price_to_book": None}}
    first = record_valuation_snapshot(rows, "2026-12-28", db_path=db)
    assert first["written"] == 1 and first["skipped_empty"] == 1
    again = record_valuation_snapshot(
        {"2330": {"pe_ratio": 99.0, "close": 1.0}}, "2026-12-28", db_path=db)
    assert again["written"] == 0 and again["skipped_existing"] == 1
    assert again["total_rows"] == 1  # 同日冪等，不覆寫


def test_valuation_percentile_and_river_prices(tmp_path):
    from engines.valuation_history import valuation_percentile
    db = str(tmp_path / "v.db")
    _seed_valuation(db)  # PE 10..34 共25筆，最新 PE=34、close=170
    out = valuation_percentile("2330", db_path=db)
    assert out["status"] == "ok" and out["history_n"] == 25
    assert out["current"]["pe"] == 34.0
    assert out["pe_percentile"] == 100.0  # 目前值為歷史最高
    assert out["pe_bands"][50] == 22.0    # 中位數
    assert out["pe_bands"][10] < out["pe_bands"][90]
    # EPS TTM 推算 = 170/34 = 5；中位河流價 = 22*5 = 110
    assert out["eps_ttm_implied"] == 5.0
    assert out["river_prices"][50] == 110.0
    assert "推算" in out["river_note"]
    # 以目前值覆寫：PE=22 應約在中位分位
    mid = valuation_percentile("2330", db_path=db,
                               current={"pe": 22.0, "pb": 2.2, "close": 110.0})
    assert 45 <= mid["pe_percentile"] <= 55


def test_valuation_accumulating_below_min_history(tmp_path):
    from engines.valuation_history import valuation_percentile
    db = str(tmp_path / "v.db")
    _seed_valuation(db, n=5)
    out = valuation_percentile("2330", db_path=db)
    assert out["status"] == "accumulating"
    assert out["history_n"] == 5 and out["pe_percentile"] is None
    assert out["river_prices"] is None
    assert "累積中" in out["message"] and "5" in out["message"]
    empty = valuation_percentile("2317", db_path=db)
    assert empty["history_n"] == 0 and empty["current"]["pe"] is None


def test_dividend_card_fill_and_payout():
    from engines.dividend_card import build_dividend_card
    card = build_dividend_card(
        {"dividend_yield_pct": 5.0, "eps_ttm": 10.0,
         "exdividend_forecast": [{"ex_date": "1160107", "kind": "息",
                                  "cash_dividend": 5.0}]},
        close=100.0)
    assert card["quality_label"] == "高"
    assert card["ex_date_iso"] == "2027-01-07"  # 民國 1160107 轉西元
    assert card["ex_reference_price"] == 95.0
    assert card["fill_gain_pct"] == round(5 / 95 * 100, 2)
    assert card["payout_ratio_pct"] == 50.0
    assert any("歷史填息天數" in n for n in card["notes"])


def test_dividend_card_missing_and_ytd_not_used():
    from engines.dividend_card import build_dividend_card
    # 只有累計 EPS（YTD）、無現金股利：配息率/填息皆缺項明示
    card = build_dividend_card(
        {"dividend_yield_pct": 2.0, "eps_ytd": 8.0,
         "eps_basic_cumulative": 8.0}, close=100.0)
    assert card["quality_label"] == "低"
    assert card["cash_dividend"] is None and card["fill_gain_pct"] is None
    assert card["payout_ratio_pct"] is None
    assert any("現金股利缺項" in m for m in card["missing"])
    # 有現金股利但只有 YTD：配息率仍缺項（口徑不同不用）
    card2 = build_dividend_card(
        {"eps_ytd": 8.0,
         "exdividend_forecast": [{"cash_dividend": 4.0, "kind": "息"}]},
        close=100.0)
    assert card2["dividend_yield_pct"] == 4.0  # 推算並標口徑
    assert "推算" in card2["yield_basis"]
    assert card2["quality_label"] == "中"
    assert card2["payout_ratio_pct"] is None
    assert any("YTD" in m for m in card2["missing"])
    # 收盤不高於現金股利：填息不計算
    card3 = build_dividend_card({"cash_dividend": 5.0}, close=5.0)
    assert card3["fill_gain_pct"] is None


def test_event_calendar_sort_filter_classify():
    from engines.event_calendar import build_event_calendar, parse_event_date
    assert parse_event_date("1160107") == date(2027, 1, 7)  # 民國
    assert parse_event_date("20270107") == date(2027, 1, 7)
    assert parse_event_date("bad") is None
    source = {
        "2330": [{"ex_date": "1160107", "kind": "息", "cash_dividend": 5.0,
                  "name": "台積電"}],
        "2317": [{"ex_date": "1151220", "kind": "息", "cash_dividend": 1.0},
                 {"ex_date": "1160105", "kind": "權息", "cash_dividend": 2.0,
                  "stock_dividend_ratio": 0.1}],
        "2454": [{"ex_date": "1160201", "kind": "權",
                  "stock_dividend_ratio": 0.5},
                 {"ex_date": "壞日期", "kind": "息"}],
    }
    cal = build_event_calendar(source, today=date(2026, 12, 29), days=14)
    # 過去事件與 14 天外事件過濾、壞日期計數、依日期排序
    assert [e["code"] for e in cal["events"]] == ["2317", "2330"]
    assert cal["events"][0]["kind"] == "除權息"
    assert cal["events"][1]["kind"] == "除息"
    assert cal["events"][1]["date"] == "2027-01-07"
    assert cal["skipped_bad_date"] == 1
    assert any("MOPS" in m for m in cal["missing"])
    assert any("上櫃" in m for m in cal["missing"])
    # 不限天數時含 2 月除權事件
    full = build_event_calendar(source, today=date(2026, 12, 29))
    assert [e["kind"] for e in full["events"]] == ["除權息", "除息", "除權"]


def test_health_card_lights_and_missing():
    from engines.stock_health_card import build_health_card
    card = build_health_card(
        trend_score=80, close=110, sma60=100, pe=12, pe_percentile=20,
        dividend_yield_pct=5.5, institutional_net_5d_lots=1200,
        streak_days=4, streak_direction="buy", revenue_yoy_pct=15,
        volatility_pct=25, debt_ratio_pct=40)
    lights = {i["key"]: i["light"] for i in card["items"]}
    assert lights == {"trend": "佳", "valuation": "佳", "dividend": "佳",
                      "chip": "佳", "revenue": "佳", "risk": "佳"}
    assert all(i["basis"] for i in card["items"])
    assert "非買賣訊號" in card["disclaimer"]

    weak = build_health_card(
        trend_score=30, pe=40, dividend_yield_pct=1.0,
        institutional_net_5d_lots=-500, revenue_yoy_pct=-5,
        bias60_pct=25, volatility_pct=60, debt_ratio_pct=80)
    assert {i["key"]: i["light"] for i in weak["items"]} == {
        "trend": "弱", "valuation": "弱", "dividend": "弱",
        "chip": "弱", "revenue": "弱", "risk": "弱"}

    empty = build_health_card()
    assert all(i["light"] == "資料不足" for i in empty["items"])
    assert empty["counts"]["資料不足"] == 6

    # PE 非正值不判讀；籌碼只有連賣天數時以連續判讀
    odd = build_health_card(pe=-3, streak_days=5, streak_direction="sell")
    by_key = {i["key"]: i for i in odd["items"]}
    assert by_key["valuation"]["light"] == "資料不足"
    assert by_key["chip"]["light"] == "弱"


def test_v2995_wiring_and_guards():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.9.97"' in app
    assert "record_valuation_snapshot" in app
    assert "get_valuation_snapshot_all" in app
    assert app.count("min_logic_version=95") >= 2
    stock = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    for label in ("個股六項體檢", "股利品質卡", "估值分位（累積歷史）"):
        assert label in stock
    dash = (ROOT / "engines/ui_dashboard_workspace.py").read_text(encoding="utf-8")
    assert "事件行事曆" in dash and "未來14天" in dash
    for mod in ("valuation_history", "dividend_card", "event_calendar",
                "stock_health_card"):
        text = (ROOT / f"engines/{mod}.py").read_text(encoding="utf-8")
        assert "LOGIC_VERSION = 95" in text or "LOGIC_VERSION = 97" in text
    from engines.official_fundamentals import (
        LOGIC_VERSION, get_exdividend_all, get_valuation_snapshot_all)
    assert LOGIC_VERSION >= 95
    assert callable(get_valuation_snapshot_all)
    assert callable(get_exdividend_all)


# ---- v2.9.96 雲端 v2.9.94 驗證修復：隔離口徑/ETF落後/benchmark/running ----

def _make_repair_db(path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL,"
                 " high REAL, low REAL, close REAL, volume REAL,"
                 " is_intraday_estimate INTEGER DEFAULT 0,"
                 " PRIMARY KEY (ticker, date))")
    conn.execute("CREATE TABLE stock_directory (code TEXT, name TEXT, is_etf INTEGER)")
    conn.execute("CREATE TABLE sync_metadata (ticker TEXT PRIMARY KEY,"
                 " resolved_symbol TEXT, last_updated TEXT, row_count INTEGER)")
    conn.commit(); conn.close()


def test_auto_quarantine_prefilter_matches_quality_caliber(tmp_path):
    """品質檢查判不合格的每一類壞列，自動隔離預篩都要抓得到（舊預篩
    漏 ticker/日期異常、文字/Inf 量與高價、全欄 Inf，雲端殘留 1 筆）。"""
    import sqlite3
    from engines.data_maintenance_engine import DataMaintenanceEngine
    from engines.data_quality_engine import DataQualityEngine
    db = str(tmp_path / "q.db"); _make_repair_db(db)
    inf = float("inf")
    bad_rows = [
        ("1101", "2026-13-01", 100, 101, 99, 100, 1000),      # 日期月份異常
        ("1102", "2026-02-30", 100, 101, 99, 100, 1000),      # 日期不存在
        ("1103", "bad-date", 100, 101, 99, 100, 1000),        # 日期格式異常
        ("1104", "0000-01-01", 100, 101, 99, 100, 1000),      # 0000 年
        ("", "2026-12-28", 100, 101, 99, 100, 1000),          # ticker 缺失
        ("  ", "2026-12-28", 100, 101, 99, 100, 1000),        # ticker 空白
        ("1105", "2026-12-28", 100, 101, 99, 100, "abc"),     # volume 文字
        ("1106", "2026-12-28", 100, 101, 99, 100, inf),       # volume Inf
        ("1107", "2026-12-28", 100, "abc", 99, 100, 1000),    # high 文字
        ("1108", "2026-12-28", inf, inf, inf, inf, 1000),      # 全欄 Inf
        ("1109", "2026-12-28", 100, 101, 99, 0, 1000),        # close 非正
        ("1110", "2026-12-28", 100, 101, 99, 100, -1),        # volume 負
        ("1111", "2026-12-28", 100, 90, 99, 100, 1000),       # OHLC 關係
        ("1112", None, 100, 101, 99, 100, 1000),              # date NULL
    ]
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO stock_prices VALUES ('2330','2026-12-28',100,101,99,100,1000,0)")
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?,0)", bad_rows)
    conn.commit(); conn.close()
    before = DataMaintenanceEngine.audit_ohlcv_rows(db)
    assert before["invalid_unique_rows"] == len(bad_rows)
    result = DataMaintenanceEngine.auto_quarantine_if_invalid(db_path=db)
    assert result["quarantined_rows"] == len(bad_rows)
    assert result["prefilter_invalid_rows"] >= len(bad_rows)
    after = DataMaintenanceEngine.audit_ohlcv_rows(db)
    assert after["invalid_unique_rows"] == 0
    report = DataQualityEngine.inspect(db_path=db, as_of=date(2026, 12, 29))
    assert "ohlcv_integrity_failed" not in {i["code"] for i in report["issues"]}
    # 再次呼叫應零成本略過，不重複隔離
    again = DataMaintenanceEngine.auto_quarantine_if_invalid(db_path=db)
    assert again["quarantined_rows"] == 0 and again["skipped"] == "no_invalid_rows"


def test_quarantine_emptied_ticker_returns_to_actionable_lagging(tmp_path):
    """唯一 K 棒被隔離後該檔變 0 列，落後判定須列回可補同步，
    不得因從 stock_prices 消失而誤判不落後。"""
    import sqlite3
    from engines.auto_update import classify_lagging
    from engines.data_maintenance_engine import DataMaintenanceEngine
    db = str(tmp_path / "e.db"); _make_repair_db(db)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO stock_prices VALUES ('2317','2026-13-01',100,101,99,100,1000,0)")
    conn.execute("INSERT INTO stock_directory VALUES ('2317','鴻海',0)")
    conn.commit(); conn.close()
    result = DataMaintenanceEngine.auto_quarantine_if_invalid(db_path=db)
    assert result["quarantined_rows"] == 1
    assert result["tickers_now_empty"] == ["2317"]
    out = classify_lagging(db, "2026-12-29")
    assert out["actionable"] == ["2317"] and out["actionable_count"] == 1


def test_classify_lagging_etf_separate_not_actionable(tmp_path):
    import sqlite3
    from datetime import datetime
    from engines.auto_update import auto_update_decision, classify_lagging
    db = str(tmp_path / "lag.db"); _make_repair_db(db)
    conn = sqlite3.connect(db)
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?,0)", [
        ("2330", "2026-12-24", 1, 1, 1, 1, 1),      # 普通股落後
        ("0050", "2026-12-24", 1, 1, 1, 1, 1),      # ETF（名錄標記）
        ("00631L", "2026-12-24", 1, 1, 1, 1, 1),    # 槓桿 ETF（is_etf 缺值，代碼補判）
        ("00679B", "2026-12-24", 1, 1, 1, 1, 1),    # 債券 ETF（缺值補判）
        ("001234", "2026-12-24", 1, 1, 1, 1, 1),    # 00 開頭但名錄官方標普通股
        ("9999", "2026-12-24", 1, 1, 1, 1, 1),      # 不在名錄
        ("2317", "2026-12-29", 1, 1, 1, 1, 1),      # 新鮮
    ])
    conn.executemany("INSERT INTO stock_directory VALUES (?,?,?)", [
        ("2330", "台積電", 0), ("0050", "元大台灣50", 1),
        ("00631L", "正2", None), ("00679B", "債券", None),
        ("001234", "官方普通股", 0), ("2317", "鴻海", 0),
        ("2454", "聯發科", 0), ("0056", "高股息", 1)])
    # 曾有行情現 0 列：普通股列回 actionable、ETF 列 etf_lagging
    conn.executemany("INSERT INTO sync_metadata VALUES (?,?,NULL,0)",
                     [("2454", "2454"), ("0056", "0056")])
    conn.commit(); conn.close()
    out = classify_lagging(db, "2026-12-29")
    assert out["actionable"] == ["001234", "2330", "2454"]
    assert out["etf_lagging"] == ["0050", "0056", "00631L", "00679B"]
    assert out["etf_lagging_count"] == 4
    assert out["excluded_not_in_directory"] == ["9999"]
    # 只有 ETF 落後時不觸發自動更新
    db2 = str(tmp_path / "lag2.db"); _make_repair_db(db2)
    conn = sqlite3.connect(db2)
    conn.execute("INSERT INTO stock_prices VALUES ('0050','2026-12-24',1,1,1,1,1,0)")
    conn.execute("INSERT INTO stock_directory VALUES ('0050','元大台灣50',1)")
    conn.commit(); conn.close()
    out2 = classify_lagging(db2, "2026-12-29")
    assert out2["actionable_count"] == 0 and out2["etf_lagging_count"] == 1
    decision = auto_update_decision(
        900, "2026-12-29", now=datetime(2026, 12, 29, 15, 0),
        lagging_count=out2["actionable_count"])
    assert decision["should_run"] is False
    # 名錄為空：普通股不排除，ETF 仍依代碼慣例分列
    db3 = str(tmp_path / "lag3.db"); _make_repair_db(db3)
    conn = sqlite3.connect(db3)
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?,0)", [
        ("0050", "2026-12-24", 1, 1, 1, 1, 1),
        ("9999", "2026-12-24", 1, 1, 1, 1, 1)])
    conn.commit(); conn.close()
    out3 = classify_lagging(db3, "2026-12-29")
    assert out3["actionable"] == ["9999"] and out3["etf_lagging"] == ["0050"]


def _older_benchmark_setup(tmp_path, monkeypatch, fallback):
    import pandas as pd
    from engines.auto_data_sync_engine import AutoDataSyncEngine
    from engines.db_engine import DatabaseEngine
    db = tmp_path / "bench.db"
    existing = pd.DataFrame({"date": ["2026-12-28"], "open": [27000], "high": [27100],
                             "low": [26900], "close": [27050], "volume": [100000]})
    DatabaseEngine.save_prices("^TWII", existing, resolved_symbol="^TWII", db_path=str(db))
    DatabaseEngine.record_data_source_sync(
        "auto_benchmark_prices", "ok", record_count=1,
        source_data_date="2026-12-28", message="先前成功", db_path=str(db))

    class OlderProvider:
        def download(self, tickers, **kwargs):
            return pd.DataFrame(
                {"Open": [26800, 26900], "High": [27000, 27050],
                 "Low": [26700, 26800], "Close": [26950, 27000],
                 "Volume": [100000, 110000]},
                index=pd.to_datetime(["2026-12-23", "2026-12-24"]))

    monkeypatch.setattr("engines.auto_data_sync_engine.yf", OlderProvider())
    monkeypatch.setattr(AutoDataSyncEngine, "_benchmark_chart_fallback",
                        classmethod(lambda cls, after: fallback))
    return db


def test_benchmark_stale_source_skipped_not_failed(tmp_path, monkeypatch):
    import pandas as pd
    from datetime import datetime
    from engines.auto_data_sync_engine import AutoDataSyncEngine
    from engines.data_quality_engine import DataQualityEngine
    from engines.db_engine import DatabaseEngine
    db = _older_benchmark_setup(tmp_path, monkeypatch, pd.DataFrame())
    before = DatabaseEngine.load_data_source_sync(db_path=str(db)).set_index("source_key")
    result = AutoDataSyncEngine.sync_benchmarks(db_path=str(db))
    assert result["status"] == "skipped_stale_source"
    assert result["provider_latest_date"] == "2026-12-24"
    assert result["local_latest_date"] == "2026-12-28"
    assert AutoDataSyncEngine._ticker_last_date("^TWII", str(db)) == "2026-12-28"
    sync = DatabaseEngine.load_data_source_sync(db_path=str(db)).set_index("source_key")
    row = sync.loc["auto_benchmark_prices"]
    assert row["status"] == "skipped_stale_source"
    # last_success / source_data_date 不被舊來源拉低
    assert row["last_success_at"] == before.loc["auto_benchmark_prices", "last_success_at"]
    assert row["source_data_date"] == "2026-12-28"
    health = AutoDataSyncEngine.get_pipeline_health(
        str(db), now=datetime(2026, 12, 29, 15, 0))
    item = next(s for s in health["sources"]
                if s["source_key"] == "auto_benchmark_prices")
    assert item["status"] == "skipped_stale_source"
    report = DataQualityEngine.inspect(db_path=str(db), as_of=date(2026, 12, 29))
    assert "data_source_sync_failed" not in {i["code"] for i in report["issues"]}


def test_benchmark_stale_provider_chart_supplements_newer(tmp_path, monkeypatch):
    import pandas as pd
    from engines.auto_data_sync_engine import AutoDataSyncEngine
    extra = pd.DataFrame({"date": ["2026-12-29"], "open": [27100], "high": [27200],
                          "low": [27000], "close": [27150], "volume": [110000]})
    db = _older_benchmark_setup(tmp_path, monkeypatch, extra)
    result = AutoDataSyncEngine.sync_benchmarks(db_path=str(db))
    assert result["status"] == "ok" and result["latest_data_date"] == "2026-12-29"
    assert AutoDataSyncEngine._ticker_last_date("^TWII", str(db)) == "2026-12-29"
    # 舊來源列未覆寫本機 12/28 收盤
    from engines.db_engine import DatabaseEngine
    prices = DatabaseEngine.load_prices("^TWII", db_path=str(db))
    close_1228 = prices.loc[prices["date"].astype(str).str[:10] == "2026-12-28", "close"]
    assert float(close_1228.iloc[0]) == 27050.0


def _backdate_attempt(db, source_key, hours):
    import sqlite3
    from datetime import datetime, timedelta
    attempt = (datetime.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
    conn = sqlite3.connect(db)
    conn.execute("UPDATE data_source_sync SET last_attempt_at=? WHERE source_key=?",
                 (attempt, source_key))
    conn.commit(); conn.close()
    return attempt


def test_running_sync_timeout_recovered_to_interrupted(tmp_path):
    from datetime import datetime, timedelta
    from engines.auto_data_sync_engine import AutoDataSyncEngine
    from engines.data_quality_engine import DataQualityEngine
    from engines.db_engine import DatabaseEngine
    db = str(tmp_path / "run.db")
    DatabaseEngine.record_data_source_sync(
        "stock_directory", "ok", record_count=2000,
        source_data_date="2026-12-28", db_path=db)
    ok_row = DatabaseEngine.load_data_source_sync(db_path=db).set_index("source_key")
    last_success = ok_row.loc["stock_directory", "last_success_at"]
    DatabaseEngine.record_data_source_sync(
        "stock_directory", "running", message="開始同步", db_path=db)
    # 未逾時：不回收（可能真的在跑）
    assert DatabaseEngine.recover_stale_running_syncs(db_path=db) == []
    # 逾時 2 小時：回收為 interrupted，保留 last_success 與原嘗試時間
    attempt = _backdate_attempt(db, "stock_directory", hours=2)
    # 品質檢查讀取路徑先虛擬標記（info、不改 DB、不觸發 DEGRADED 警告）
    report = DataQualityEngine.inspect(db_path=db, as_of=date.today())
    assert report["data_sources"]["stock_directory"]["status"] == "interrupted"
    codes = {i["code"]: i["severity"] for i in report["issues"]}
    assert codes.get("data_source_sync_interrupted") == "info"
    assert "data_source_sync_incomplete" not in codes
    still = DatabaseEngine.load_data_source_sync(db_path=db).set_index("source_key")
    assert still.loc["stock_directory", "status"] == "running"  # inspect 不改 DB
    # 同步引擎讀取（health）實際寫回回收
    health = AutoDataSyncEngine.get_pipeline_health(db)
    item = next(s for s in health["sources"] if s["source_key"] == "stock_directory")
    assert item["status"] in {"interrupted", "blocked"}  # 名錄空時 blocked 優先明示
    sync = DatabaseEngine.load_data_source_sync(db_path=db).set_index("source_key")
    row = sync.loc["stock_directory"]
    assert row["status"] == "interrupted"
    assert row["last_success_at"] == last_success
    assert row["last_attempt_at"] == attempt
    assert "interrupted" in row["message"]
    # interrupted 可重試（due），不永久卡住
    assert AutoDataSyncEngine._is_due(
        "stock_directory", timedelta(hours=24), db) is True
    # last_attempt 缺失亦回收
    DatabaseEngine.record_data_source_sync(
        "macro_snapshot", "running", message="開始", db_path=db)
    import sqlite3
    conn = sqlite3.connect(db)
    conn.execute("UPDATE data_source_sync SET last_attempt_at=NULL "
                 "WHERE source_key='macro_snapshot'")
    conn.commit(); conn.close()
    assert DatabaseEngine.recover_stale_running_syncs(db_path=db) == ["macro_snapshot"]
    # 邊界：恰 30 分鐘不回收、31 分鐘回收（以 now 參數確定性驗證）
    DatabaseEngine.record_data_source_sync(
        "watchlist_news", "running", message="開始", db_path=db)
    base = datetime.now().replace(microsecond=0)
    _backdate_attempt(db, "watchlist_news", hours=0)
    import sqlite3 as _sq
    conn = _sq.connect(db)
    conn.execute("UPDATE data_source_sync SET last_attempt_at=? WHERE source_key='watchlist_news'",
                 (base.isoformat(timespec="seconds"),))
    conn.commit(); conn.close()
    assert DatabaseEngine.recover_stale_running_syncs(
        db_path=db, now=base + timedelta(minutes=30)) == []
    assert DatabaseEngine.recover_stale_running_syncs(
        db_path=db, now=base + timedelta(minutes=31)) == ["watchlist_news"]


def test_directory_refresh_interruption_settles_status(tmp_path, monkeypatch):
    import pytest
    from engines.db_engine import DatabaseEngine
    from engines.stock_directory_engine import StockDirectoryEngine
    db = str(tmp_path / "dir.db")
    monkeypatch.setattr(StockDirectoryEngine, "MIN_EXPECTED_ROWS",
                        {"listed": 1, "otc": 1, "emerging": 1})

    def interrupt(cls, market):
        raise KeyboardInterrupt("simulated rerun interrupt")
    monkeypatch.setattr(StockDirectoryEngine, "fetch_market_list",
                        classmethod(interrupt))
    with pytest.raises(KeyboardInterrupt):
        StockDirectoryEngine.refresh_all(db_path=db)
    sync = DatabaseEngine.load_data_source_sync(db_path=db).set_index("source_key")
    assert sync.loc["stock_directory", "status"] == "interrupted"

    def fail(cls, market):
        raise RuntimeError("synthetic network failure")
    monkeypatch.setattr(StockDirectoryEngine, "fetch_market_list",
                        classmethod(fail))
    result = StockDirectoryEngine.refresh_all(db_path=db)
    assert result["status"] == "error"
    sync = DatabaseEngine.load_data_source_sync(db_path=db).set_index("source_key")
    assert sync.loc["stock_directory", "status"] == "error"  # 不殘留 running


def test_v2995_repair_wiring_and_labels():
    from engines.auto_update import LOGIC_VERSION as au_version
    from engines.data_maintenance_engine import LOGIC_VERSION as dm_version
    from engines.ui_format_helpers import source_status_label
    assert au_version == 95 and dm_version == 95
    assert "中斷" in source_status_label("interrupted")
    assert "來源較舊" in source_status_label("skipped_stale_source")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "ETF 落後另列" in app and "不觸發自動更新" in app
    assert app.count("min_logic_version=95") >= 4
