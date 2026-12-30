# -*- coding: utf-8 -*-
"""v2.11.2：爆量榜跳空分欄＋同步歷史回填＋台北時間。"""
import json, pathlib, sqlite3
import pandas as pd
from engines.volume_event_board import build_volume_event_boards
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _frame(ticker, prev_close, last):
    rows=[{"ticker":ticker,"date":f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
           "open":100.0,"high":101.0,"low":99.0,"close":100.0,"volume":1000.0}
          for i in range(130)]
    rows[-2]["close"]=prev_close; rows[-1].update(last); return rows

def test_gap_down_long_red_body_vs_change():
    # 3064 型：跳空低開後長紅實體，漲跌仍為負
    rows=_frame("3064",100.0,{"open":90.0,"high":100.0,"low":89.5,"close":99.62,"volume":3000.0})
    out=build_volume_event_boards(pd.DataFrame(rows))
    board=out["boards"]["volume_long_red"]
    assert list(board["代號"])==["3064"]
    r=board.iloc[0]
    assert r["漲跌%（對前收）"]<0 and r["實體%（收盤對開盤）"]>10
    assert r["漲跌方向"]=="下跌" and r["實體方向"]=="紅實體"
    assert r["跳空%（開盤對前收）"]==-10.0

def test_backfill_from_history(tmp_path):
    from engines.db_engine import DatabaseEngine
    from engines.auto_data_sync_engine import AutoDataSyncEngine
    db=str(tmp_path/"t.db")
    DatabaseEngine.record_data_source_sync("auto_stock_prices","degraded",db_path=db)
    AutoDataSyncEngine._ensure_schema(db)
    conn=sqlite3.connect(db)
    summary={"sources":{"stock_prices":{"status":"degraded","updated":450,"failed":[],"latest_data_date":"2026-12-29"}}}
    conn.execute("INSERT INTO auto_sync_runs(run_id,started_at,finished_at,trigger_type,profile,status,summary_json) VALUES(?,?,?,?,?,?,?)",
                 ("r1","2026-12-30T09:31:50","2026-12-30T09:37:53","auto","daily","degraded",json.dumps(summary)))
    conn.commit(); conn.close()
    filled=AutoDataSyncEngine.backfill_source_success_from_history(db_path=db)
    assert "auto_stock_prices" in filled
    frame=DatabaseEngine.load_data_source_sync(db_path=db)
    row=frame[frame.source_key=="auto_stock_prices"].iloc[0]
    assert row["status"]=="ok" and row["last_success_at"]=="2026-12-30T09:37:53"
    assert int(row["record_count"])==450
    # 冪等：再跑不重複回填
    assert AutoDataSyncEngine.backfill_source_success_from_history(db_path=db)==[]

def test_partial_success_writes_last_success(tmp_path):
    from engines.db_engine import DatabaseEngine
    db=str(tmp_path/"t.db")
    DatabaseEngine.record_data_source_sync("auto_stock_prices","degraded",
        record_count=10,success=True,db_path=db)
    frame=DatabaseEngine.load_data_source_sync(db_path=db)
    assert frame.iloc[0]["last_success_at"]

def test_version_guards():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    ui=(ROOT/"engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.2"' in app and "min_logic_version=112" in app
    assert "LOGIC_VERSION = 112" in ui
    assert "待下次同步驗證" in app and "台北時間" in app
    assert "跳空低開" in ui
