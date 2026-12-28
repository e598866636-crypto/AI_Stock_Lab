import sqlite3
from datetime import datetime
from engines.auto_update import auto_update_decision
from engines.official_close_backfill import backfill_official_bars
from engines.trend_signals import scan_precheck
import pandas as pd
def test_lagging_rounds():
 d=auto_update_decision(904,"2026-12-28",lagging_count=502,now=datetime(2026,12,28,19,0))
 assert d["should_run"] and d["rounds"]==2 and d["lagging_count"]==502
def test_backfill(tmp_path):
 db=str(tmp_path/"t.db"); c=sqlite3.connect(db); c.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL,is_intraday_estimate INT,PRIMARY KEY(ticker,date))"); c.commit()
 r=backfill_official_bars([{"code":"2330","open":1,"high":2,"low":1,"close":2,"volume":10},{"code":"2317","close":2}],"2026-12-28",db)
 assert r["written"]==1 and r["skipped"]==1
def test_precheck():
 df=pd.DataFrame({"日期":["2026-12-24"]*8+["2026-12-28"]*2})
 assert scan_precheck(df)["needs_backfill"]
