# -*- coding: utf-8 -*-
"""v2.10.3：每日快照統一入口（chip/估值/qfii/sbl/回補）＋ ui_stock 尾段拆分。"""
import contextlib
import logging
import sqlite3
import sys
import types
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import requests

from engines import snapshot_schedule as snap
from engines.chip_report import load_chip_history, save_chip_history

ROOT = Path(__file__).resolve().parent.parent


# ---------- qfii / sbl 快照表與變化榜 ----------

def test_board_snapshot_record_aliases_update_and_changes(tmp_path):
    db = str(tmp_path / "t.db")
    assert snap.LOGIC_VERSION == 120
    r1 = snap.record_qfii_snapshot(
        [{"證券代號": "2330.TW", "證券名稱": "台積電",
          "外資持股股數": "1,000,000", "外資持股比率": "70.5%"},
         {"code": "9999", "name": "空殼"}],  # 指標全缺略過
        snapshot_date="2026-12-28", db_path=db)
    assert r1["written"] == 1 and r1["skipped_empty"] == 1
    assert r1["date"] == "2026-12-28" and r1["date_source"] == "payload"
    # 累積不足 2 日明示 accumulating，不冒充變化
    ch = snap.board_snapshot_changes("qfii", db_path=db)
    assert ch["status"] == "accumulating" and ch["rows"] == []
    # 同日重跑以新值覆寫（updated），次日新增
    r2 = snap.record_qfii_snapshot(
        [{"code": "2330", "foreign_shares": 1001000, "foreign_pct": 70.6}],
        snapshot_date="2026-12-28", db_path=db)
    assert r2["updated"] == 1 and r2["written"] == 0
    snap.record_qfii_snapshot(
        [{"code": "2330", "foreign_shares": 1010000, "foreign_pct": 71.0}],
        snapshot_date="2026-12-29", db_path=db)
    ch = snap.board_snapshot_changes("qfii", db_path=db)
    assert ch["status"] == "ok" and ch["date"] == "2026-12-29"
    assert ch["previous_date"] == "2026-12-28" and ch["compared"] == 1
    assert ch["rows"][0]["delta_pct_pp"] == pytest.approx(0.4)
    assert ch["rows"][0]["delta_shares"] == 9000

    s1 = snap.record_sbl_snapshot(
        [{"code": "2317", "借券餘額張數": "1,500"}],  # 張 -> 股
        snapshot_date="2026-12-28", db_path=db)
    assert s1["written"] == 1
    snap.record_sbl_snapshot(
        [{"code": "2317", "sbl_balance_shares": 1200000}],
        snapshot_date="2026-12-29", db_path=db)
    sch = snap.board_snapshot_changes("sbl", db_path=db)
    assert sch["rows"][0]["delta_shares"] == -300000
    assert sch["rows"][0]["delta_lots"] == -300.0
    with pytest.raises(ValueError):
        snap.record_qfii_snapshot([], snapshot_date="not-a-date", db_path=db)


def test_board_step_unavailable_without_market_boards(tmp_path, monkeypatch):
    db = str(tmp_path / "t.db")
    monkeypatch.setitem(sys.modules, "engines.market_boards", None)
    out = snap._step_board_snapshot("qfii", db)
    assert out["status"] == "unavailable" and out["rows"] == 0
    assert "market_boards" in out["detail"] and "不捏造" in out["detail"]
    # 表已建立待累積
    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert {"qfii_snapshots", "sbl_snapshots"} <= tables


def test_board_step_with_fake_market_boards(tmp_path, monkeypatch):
    db = str(tmp_path / "t.db")
    fake = types.ModuleType("engines.market_boards")
    fake.fetch_qfii_snapshot = lambda: {
        "date": "2026-12-29", "source": "fake-official",
        "rows": [{"code": "2330", "foreign_pct": 71.0}]}
    fake.fetch_sbl_snapshot = lambda db_path=None: [
        {"code": "2317", "date": "2026-12-29", "balance_lots": 10}]
    monkeypatch.setitem(sys.modules, "engines.market_boards", fake)
    q = snap._step_board_snapshot("qfii", db)
    s = snap._step_board_snapshot("sbl", db)
    assert q["status"] == "ok" and q["rows"] == 1 and q["date"] == "2026-12-29"
    assert s["status"] == "ok" and s["rows"] == 1
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT sbl_balance_shares FROM sbl_snapshots"
                        ).fetchone()[0] == 10000
    conn.close()


# ---------- chip 歷史回補 ----------

def test_backfill_chip_history_skips_existing_and_marks_gaps(tmp_path):
    db = str(tmp_path / "t.db")
    save_chip_history({"date": "2026-12-28", "indices": {"taiex": {}},
                       "missing": []}, db_path=db)
    calls = []

    def fake_fetch(day):
        calls.append(day.isoformat())
        if day == date(2026, 12, 29):
            return {"date": day.isoformat(), "indices": {"taiex": {}},
                    "missing": ["VIX"]}
        if day == date(2026, 12, 24):
            return {"date": day.isoformat(), "indices": {"taiex": {}},
                    "missing": []}
        if day == date(2026, 12, 23):
            return {"date": day.isoformat(), "indices": {},
                    "missing": ["全部"]}
        raise ValueError("official down")

    out = snap.backfill_chip_history(
        5, db_path=db, fetch_report=fake_fetch, today=date(2026, 12, 29),
        throttle_seconds=0)
    assert out["status"] == "partial"
    assert out["examined_trading_days"] == 5
    assert out["saved"] == ["2026-12-29", "2026-12-24"]
    assert out["partial"] == [{"date": "2026-12-29", "missing": ["VIX"]}]
    assert out["skipped_existing"] == ["2026-12-28"]
    assert "2026-12-28" not in calls  # 已存不重抓、不覆寫
    assert {u["date"] for u in out["unavailable"]} == {
        "2026-12-23", "2026-12-22"}
    dates = [h["date"] for h in load_chip_history(days=60, db_path=db)]
    assert dates == ["2026-12-24", "2026-12-28", "2026-12-29"]


def test_backfill_chip_history_cap_and_invalid(tmp_path):
    db = str(tmp_path / "t.db")
    out = snap.backfill_chip_history(
        999, db_path=db, throttle_seconds=0, today=date(2026, 12, 29),
        fetch_report=lambda day: {"indices": {"taiex": {}}, "missing": []})
    assert out["capped_from"] == 999
    assert out["target_trading_days"] == snap.CHIP_BACKFILL_MAX_DAYS
    assert len(out["saved"]) == snap.CHIP_BACKFILL_MAX_DAYS
    with pytest.raises(ValueError):
        snap.backfill_chip_history(0, db_path=db)


# ---------- run_daily_snapshots 統一入口 ----------

def _patch_daily(monkeypatch, db, *, valuation_error=False):
    from engines import chip_engine, chip_report, official_fundamentals
    from engines import signal_ledger, trend_signals
    monkeypatch.setattr(
        chip_engine.ChipEngine, "_fetch_shareholding_distribution_full",
        staticmethod(lambda use_cache=False, db_path=None:
                     pd.DataFrame([{"code": "2330"}])))
    monkeypatch.setattr(
        chip_engine.ChipEngine, "get_market_wide_institutional_ranking",
        staticmethod(lambda use_cache=False, db_path=None:
                     {"status": "ok", "date": "2026-12-29"}))
    monkeypatch.setattr(
        chip_report, "latest_chip_report",
        lambda session=None, lookback=7: {
            "date": "2026-12-29", "indices": {"taiex": {"close": 1}},
            "missing": ["VIX"], "missing_reasons": {"VIX": "逾窗"}})
    monkeypatch.setattr(
        chip_report, "fetch_chip_report",
        lambda day, session=None: {"date": day.isoformat(),
                                   "indices": {"taiex": {}}, "missing": []})
    if valuation_error:
        def _boom():
            raise requests.ConnectionError("official down")
        monkeypatch.setattr(official_fundamentals,
                            "get_valuation_snapshot_all", _boom)
    else:
        monkeypatch.setattr(
            official_fundamentals, "get_valuation_snapshot_all",
            lambda: {"2330": {"pe_ratio": 20.0, "price_to_book": 5.0,
                              "dividend_yield_pct": 2.0,
                              "valuation_date": "1151229"},
                     "2317": {"pe_ratio": 10.0, "price_to_book": 1.0,
                              "dividend_yield_pct": 4.0,
                              "valuation_date": "1151229"}})
    fake = types.ModuleType("engines.market_boards")
    fake.fetch_qfii_snapshot = lambda: {
        "date": "2026-12-29",
        "rows": [{"code": "2330", "foreign_pct": 71.0}]}
    fake.fetch_sbl_snapshot = lambda: {
        "status": "unavailable", "detail": "借券榜尚未接"}
    monkeypatch.setitem(sys.modules, "engines.market_boards", fake)
    monkeypatch.setattr(trend_signals, "scan_cached_strength",
                        lambda db_path=None: pd.DataFrame())
    monkeypatch.setattr(signal_ledger, "reconcile",
                        lambda db_path=None: {"status": "ok"})


def test_run_daily_snapshots_unified_steps(tmp_path, monkeypatch):
    db = str(tmp_path / "t.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT,"
                 " close REAL)")
    conn.execute("INSERT INTO stock_prices VALUES ('2330','2026-12-29',1000)")
    conn.commit()
    conn.close()
    _patch_daily(monkeypatch, db)
    out = snap.run_daily_snapshots(db_path=db, chip_backfill_days=3)
    assert out["shareholding"] == {"status": "ok", "rows": 1}
    assert out["institutional"]["status"] == "ok"
    assert out["chip_daily_history"]["status"] == "partial"
    assert out["chip_daily_history"]["missing"] == ["VIX"]
    assert out["chip_backfill"]["examined_trading_days"] == 3
    assert out["valuation"]["status"] == "ok"
    assert out["valuation"]["date"] == "2026-12-29"  # 民國 1151229 轉換
    assert out["valuation"]["written"] == 2
    assert out["valuation"]["closes_attached"] == 1
    assert out["qfii_snapshots"]["status"] == "ok"
    assert out["sbl_snapshots"]["status"] == "unavailable"
    assert out["signal_ledger"] == {"status": "no_rows"}
    assert out["reconcile"] == {"status": "ok"}
    dates = [h["date"] for h in load_chip_history(days=60, db_path=db)]
    assert "2026-12-29" in dates


def test_run_daily_snapshots_step_failure_isolated(tmp_path, monkeypatch):
    db = str(tmp_path / "t.db")
    _patch_daily(monkeypatch, db, valuation_error=True)
    out = snap.run_daily_snapshots(db_path=db, chip_backfill_days=0)
    assert out["valuation"]["status"] == "error"
    assert "ConnectionError" in out["valuation"]["detail"]
    assert out["chip_backfill"]["status"] == "skipped"
    # 其他步驟不受影響
    assert out["chip_daily_history"]["status"] == "partial"
    assert out["qfii_snapshots"]["status"] == "ok"
    assert out["reconcile"] == {"status": "ok"}


# ---------- ui_stock 尾段拆分 ----------

class _FakeCol:
    def __init__(self, sink):
        self.sink = sink

    def metric(self, *a, **k):
        self.sink.append(("metric", a))


class _FakeSt:
    def __init__(self, buttons=None):
        self.calls = []
        self.buttons = buttons or {}
        self.session_state = {}

    @contextlib.contextmanager
    def expander(self, title, **k):
        self.calls.append(("expander", title))
        yield

    @contextlib.contextmanager
    def spinner(self, *a, **k):
        yield

    def button(self, label, key=None):
        self.calls.append(("button", key))
        return self.buttons.get(key, False)

    def columns(self, n):
        return [_FakeCol(self.calls) for _ in range(n)]

    def __getattr__(self, name):
        def _record(*a, **k):
            self.calls.append((name, a))
        return _record


def _tail_kwargs(state, consensus=None):
    news = types.SimpleNamespace(
        get_news_with_sentiment=lambda ticker, name=None: {},
        compute_resonance=lambda a, b: {"message": "共振一致"})
    return dict(
        ticker="2330",
        seasonality_engine=types.SimpleNamespace(
            build_seasonality_report=lambda t: {"status": "ok",
                                                "years_covered": 10,
                                                "monthly_table": [],
                                                "flags": []}),
        news_engine=news,
        name_engine=types.SimpleNamespace(get_name=lambda t: "台積電"),
        get_state=lambda key, ticker: state.get(key),
        set_state=lambda key, ticker, v: state.__setitem__(key, v),
        df_display=lambda df: df,
        display_count=lambda v: str(v),
        display_text=lambda v, missing="": v or missing,
        format_metric_value=lambda v, decimals=2: f"{v:.{decimals}f}",
        logger=logging.getLogger("test-tail"),
        consensus=consensus)


def _news_report():
    return {"status": "ok", "items": [{
                "is_representative": True, "title": "標題", "source": "來源",
                "source_weight": 1.0, "published": "2026-12-29",
                "sentiment": {"label": "bullish", "method": "規則式"},
                "related_concepts": [], "link": "https://example.com"}],
            "summary_stats": {"total": 1, "unique_events": 1,
                              "overall_bias": "偏多", "weighted_bias_score": 1,
                              "bullish": 1, "bearish": 0, "neutral": 0},
            "volume_change": {"trend": "unknown"},
            "ai_summary": {"stars": 4, "label": "偏多", "bullets": ["b"],
                           "method": "規則式"},
            "investor_notes": ["提醒"]}


def test_render_stock_tail_seasonality_and_news_no_consensus():
    from engines.ui_stock_tail import LOGIC_VERSION, render_stock_tail
    assert LOGIC_VERSION == 98
    state = {"seasonality_report": {"status": "ok", "years_covered": 10,
                                    "monthly_table": [{"月份": 1}],
                                    "flags": ["旗標"]},
             "news_report": _news_report()}
    st = _FakeSt()
    render_stock_tail(st, **_tail_kwargs(state, consensus=None))
    expanders = [c[1] for c in st.calls if c[0] == "expander"]
    assert expanders[0].startswith("📅 季節循環分析")
    assert expanders[1].startswith("📰 新聞情緒中心")
    captions = [str(c[1]) for c in st.calls if c[0] == "caption"]
    assert any("尚未產生「共識儀表板」" in c for c in captions)
    assert any(name == "dataframe" for name, _ in st.calls)


def test_render_stock_tail_with_consensus_and_button():
    from engines.ui_stock_tail import render_stock_tail
    state = {"news_report": _news_report()}
    st = _FakeSt(buttons={"seasonality_btn": True})
    render_stock_tail(st, **_tail_kwargs(
        state, consensus={"bullish_count": 3, "total_dims": 4}))
    assert state["seasonality_report"]["status"] == "ok"
    infos = [str(c[1]) for c in st.calls if c[0] == "info"]
    assert any("共振一致" in i for i in infos)


def test_ui_stock_tail_wiring_and_guard():
    ws = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    tail = (ROOT / "engines/ui_stock_tail.py").read_text(encoding="utf-8")
    assert '"engines.ui_stock_tail", ("render_stock_tail",)' in ws
    assert "min_logic_version=98" in ws
    assert "def _ensure_fresh_module(" in ws
    # 尾段 expander 已移出 workspace、只在 tail 檔
    assert 'st.expander("📅 季節循環分析' not in ws
    assert 'st.expander("📰 新聞情緒中心' not in ws
    assert 'st.expander("📅 季節循環分析' in tail
    assert 'st.expander("📰 新聞情緒中心' in tail
    assert "LOGIC_VERSION = 98" in tail


def test_board_step_real_market_boards_shapes(tmp_path, monkeypatch):
    """對齊 engines.market_boards 真實 API：fetch_qfii_rows 全列 dict、
    借券以 SBL_URL+parse_sbl_rows 取全列（非只榜單 top）。"""
    db = str(tmp_path / "t.db")
    fake = types.ModuleType("engines.market_boards")
    fake.fetch_qfii_rows = lambda date=None: {
        "status": "ok", "date": "20261228", "source": "MI_QFIIS",
        "rows": [{"code": "2330", "name": "台積電", "date": "20261228",
                  "foreign_held_shares": 1000000,
                  "foreign_holding_pct": 71.0}]}
    fake.SBL_URL = "https://example.invalid/TWT93U?date={date}"
    fake.parse_sbl_rows = lambda payload: [
        {"code": "2317", "name": "鴻海", "date": payload["date"],
         "balance_lots": 4400.0, "net_lots": 0.0}]  # 淨額 0 亦入快照
    fake.fetch_sbl_board = lambda date=None, top_n=20: {
        "status": "ok", "shorting": [], "covering": []}
    monkeypatch.setitem(sys.modules, "engines.market_boards", fake)

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"stat": "OK", "date": "20261228", "data": [["2317"]]}

    monkeypatch.setattr(snap.requests, "get",
                        lambda url, timeout=None, headers=None: _Resp())
    q = snap._step_board_snapshot("qfii", db)
    s = snap._step_board_snapshot("sbl", db)
    assert q["status"] == "ok" and q["date"] == "2026-12-28"
    assert s["status"] == "ok" and s["rows"] == 1
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT foreign_pct FROM qfii_snapshots"
                        ).fetchone()[0] == 71.0
    assert conn.execute("SELECT sbl_balance_shares FROM sbl_snapshots"
                        ).fetchone()[0] == 4400000
    conn.close()
