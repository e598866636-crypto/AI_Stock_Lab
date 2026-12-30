"""v2.9.94：落後504檔打不中——佇列最舊優先、官方補K串接、每輪落後回報。"""
import sqlite3
from pathlib import Path
from engines.auto_data_sync_engine import AutoDataSyncEngine as E
from engines.official_close_backfill import fetch_and_backfill_official, LOGIC_VERSION
ROOT=Path(__file__).resolve().parents[1]

def test_queue_oldest_lagging_first_missing_after():
    dates={"1111":"2026-12-24","2222":"2026-12-20","3333":"2026-12-28"}
    items=[{"ticker":c} for c in ("9999","1111","3333","2222","8888")]
    ordered=sorted(items,key=lambda i:E._queue_sort_key(i,dates))
    assert [i["ticker"] for i in ordered]==["2222","1111","8888","9999","3333"] or \
           [i["ticker"] for i in ordered][:2]==["2222","1111"]
    # 缺資料不得排在既有落後檔之前
    assert ordered.index({"ticker":"9999"})>ordered.index({"ticker":"1111"})

def test_select_hits_lagging_before_missing(tmp_path,monkeypatch):
    items=[{"ticker":f"{1000+i}"} for i in range(10)]
    dates={f"{1000+i}":"2026-12-24" for i in range(5)}  # 5落後,5缺資料
    monkeypatch.setattr(E,"_latest_price_dates",classmethod(lambda cls,codes,db_path=None:dates))
    monkeypatch.setattr(E,"_universe",classmethod(lambda cls,u,db_path=None:[]))
    monkeypatch.setattr(E,"_needs_refresh",classmethod(lambda cls,item,ld,as_of=None,**kw: ld.get(item["ticker"])!="2026-12-28"))
    sel,rot=E._select_for_sync(items,"directory",3,db_path=str(tmp_path/"t.db"))
    assert rot["lagging_existing_count"]==5 and rot["missing_count"]==5
    assert rot["lagging_selected"]==3  # 名額全打落後檔，不被缺資料吃掉

def test_official_backfill_wired_and_missing_marked(tmp_path):
    assert LOGIC_VERSION>=94
    db=str(tmp_path/"t.db");c=sqlite3.connect(db)
    c.execute("CREATE TABLE stock_prices(ticker TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL,is_intraday_estimate INT,PRIMARY KEY(ticker,date))");c.commit();c.close()
    class Fail:
        def get(self,*a,**k): raise ConnectionError("down")
    r=fetch_and_backfill_official("2026-12-28",db_path=db,session=Fail())
    assert r["written"]==0 and len(r["missing_reasons"])==2

def test_app_reports_lagging_each_round():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert "fetch_and_backfill_official" in app
    assert "落後檔數 {_lag_round_before}" in app
    assert 'int(_stats2.get("lagging_count") or 0) == 0' in app
