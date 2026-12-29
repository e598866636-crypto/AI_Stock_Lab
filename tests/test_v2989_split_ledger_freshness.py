"""v2.9.94：拆分第二步、except收窄、訊號帳本UI、自選權重、趨勢榜警示。"""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]

def test_version_and_split():
    app = (ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.9.98"' in app
    assert "v2.9.98" in (ROOT/"VERSION.txt").read_text(encoding="utf-8")
    stock = (ROOT/"engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert "render_watchlist_journal" in stock
    assert "交易日誌（記錄實際成交" not in stock
    mod = (ROOT/"engines/ui_stock_watchlist_journal.py").read_text(encoding="utf-8")
    assert "def render_watchlist_journal" in mod and "tj_tab1" in mod

def test_except_narrowed_second_batch():
    for name in ["ui_dashboard_workspace.py","ui_event_workspace.py","ui_ranking_workspace.py",
                 "ui_overview_workspace.py","ui_scan_workspace.py"]:
        t=(ROOT/"engines"/name).read_text(encoding="utf-8")
        assert "except Exception" not in t, name

def test_signal_ledger_summary_and_ui():
    from engines.signal_ledger import ledger_summary
    rows=[{"signal_date":"2026-12-24","code":"2330","ret_5d":0.02,"ret_20d":None},
          {"signal_date":"2026-12-24","code":"2454","ret_5d":-0.01,"ret_20d":0.05}]
    s=ledger_summary(rows)
    assert s["total"]==2 and s["ret_5d"]["n"]==2 and s["ret_5d"]["win_rate_pct"]==50.0
    assert "樣本不足" in s["label"]
    ui=(ROOT/"engines/ui_signal_ledger.py").read_text(encoding="utf-8")
    assert "待對帳" in ui
    strat=(ROOT/"engines/ui_strategy_workspace.py").read_text(encoding="utf-8")
    assert "render_signal_ledger" in strat

def test_weights_from_watchlist():
    from engines.portfolio_risk import weights_from_watchlist
    r=weights_from_watchlist([{"ticker":"2330","shares":1000,"entry_price":2000},
                              {"ticker":"2454","shares":None,"entry_price":None}])
    assert r["status"]=="ok" and r["weights"]["2330"]==2000000 and r["excluded"]==["2454"]
    assert weights_from_watchlist([])["status"]=="insufficient_data"
    strat=(ROOT/"engines/ui_strategy_workspace.py").read_text(encoding="utf-8")
    assert "載入自選清單部位權重" in strat

def test_scan_freshness_stale():
    import pandas as pd
    from engines.trend_signals import scan_freshness
    scan=pd.DataFrame({"日期":["2026-12-24"]*3+["2026-12-28"]})
    f=scan_freshness(scan, expected_date="2026-12-28")
    assert f["status"]=="stale" and f["modal_date"]=="2026-12-24" and f["lagging_count"]==3
    assert "不可當今日榜" in f["message"]
    rank=(ROOT/"engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "scan_freshness" in rank and "_db_mtime" in rank
