from datetime import datetime, timedelta
from pathlib import Path
from engines.auto_update import auto_update_decision, taipei_now
ROOT=Path(__file__).resolve().parents[1]
def test_lagging_triggers_despite_cache_and_latest_and_recent_attempt():
    now=taipei_now()
    d=auto_update_decision(1204, None, now=now, last_attempt_at=(now-timedelta(minutes=5)).isoformat(), lagging_count=504)
    # latest None replaced below via expected date
    d=auto_update_decision(1204, d["expected_date"], now=now, last_attempt_at=(now-timedelta(minutes=5)).isoformat(), lagging_count=504)
    assert d["should_run"] and not d["throttled"] and d["rounds"]==2
def test_no_lagging_no_run_when_fresh():
    now=taipei_now(); d0=auto_update_decision(1204,None,now=now,lagging_count=0)
    d=auto_update_decision(1204,d0["expected_date"],now=now,lagging_count=0)
    assert not d["should_run"]
def test_app_official_first_and_recalc():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.10.9"' in app
    assert app.index("fetch_and_backfill_official") < app.index("AutoDataSyncEngine.run(")
    assert "落後檔數 {_lag_round_before}" in app
