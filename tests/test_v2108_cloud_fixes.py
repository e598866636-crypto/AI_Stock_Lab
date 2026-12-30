from datetime import datetime
from engines.auto_update import auto_update_decision
from engines.ui_ranking_workspace import empty_board_message

def test_shallow_cache_not_reached():
    d=auto_update_decision(2380,"2026-12-29",now=datetime(2026,12,30,9,0),
                           lagging_count=0,deep_tickers=50)
    assert d["should_run"] and d["cache_gap"]==800 and "深度覆蓋" in d["reasons"][0]

def test_deep_cache_reached():
    d=auto_update_decision(2380,"2026-12-29",now=datetime(2026,12,30,9,0),
                           lagging_count=0,deep_tickers=900)
    assert not d["should_run"] and d["cache_gap"]==0

def test_empty_board_grading():
    assert "不可解讀" in empty_board_message("缺口",0)
    assert "母體不足" in empty_board_message("缺口",50)
    assert "非資料缺項" in empty_board_message("缺口",860)

def test_version():
    import pathlib
    root=pathlib.Path(__file__).resolve().parents[1]
    assert 'APP_VERSION = "v2.12.0"' in (root/"app.py").read_text(encoding="utf-8")
    assert "融資融券資料日期" in (root/"engines/ui_stock_workspace.py").read_text(encoding="utf-8")
