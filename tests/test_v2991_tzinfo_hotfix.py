"""v2.9.94：雲端自動更新 tzinfo 崩潰修復。"""
from datetime import datetime
from pathlib import Path
from engines.auto_update import auto_update_decision, taipei_now, LOGIC_VERSION
ROOT=Path(__file__).resolve().parents[1]
def test_logic_version():
    assert LOGIC_VERSION>=94  # v2.9.96 ETF 落後分列升 95
    assert 'APP_VERSION = "v2.10.1"' in (ROOT/"app.py").read_text(encoding="utf-8")
def test_lagging_keyword_stale_first_rounds():
    d=auto_update_decision(904,"2026-12-28",now=datetime(2026,12,28,19,0),lagging_count=502)
    assert d["should_run"] and d["planned_rounds"]==2 and d["lagging_count"]==502
def test_int_now_does_not_crash():
    # 舊呼叫端把落後檔數誤傳為第三位置參數（now）不得崩潰
    d=auto_update_decision(904,"2026-12-28",502)
    assert isinstance(d,dict)
    assert isinstance(taipei_now(502),datetime)
def test_app_uses_keyword_and_guard():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert 'lagging_count=_stats.get("lagging_count", 0)' in app
    assert '_ensure_fresh_module("engines.auto_update"' in app
