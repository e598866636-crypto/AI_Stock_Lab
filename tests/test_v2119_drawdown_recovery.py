"""v2.12.0 回撤修復・波動調整動能榜測試。"""
import pathlib
import pandas as pd
from engines.drawdown_recovery_board import build_drawdown_recovery_boards, LOGIC_VERSION
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _prices():
    rows=[]
    # 1111: 前高100 -> 谷底50 -> 修復至75（進度50%）
    closes=[100.0]*60+[100-(50*i/59) for i in range(60)]+[50+(25*i/59) for i in range(60)]
    for i,c in enumerate(closes):
        rows.append({"ticker":"1111","date":f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}","close":c,"volume":1000})
    # 2222: 異常單日跳跌>11%
    closes2=[100.0]*179+[50.0]
    for i,c in enumerate(closes2):
        rows.append({"ticker":"2222","date":f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}","close":c,"volume":1000})
    return pd.DataFrame(rows)

def test_recovery_board_and_anomaly_exclusion():
    r=build_drawdown_recovery_boards(_prices(), names={"1111":"甲"})
    assert r["eligible"]==2 and r["computable"]==1
    assert r["excluded_anomaly_unadjusted"]==1 and r["anomaly_tickers"]==["2222"]
    b=r["boards"]["recovery_in_progress"]
    assert r["counts"]["recovery_in_progress"]==1 and b.iloc[0]["代號"]=="1111"
    assert abs(b.iloc[0]["修復進度%"]-50.0)<1.0
    assert b.iloc[0]["距前高回撤%"]<=-10

def test_empty_and_wiring():
    r=build_drawdown_recovery_boards(pd.DataFrame())
    assert r["eligible"]==0 and all(v==0 for v in r["counts"].values())
    assert LOGIC_VERSION==125
    ui=(ROOT/"engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "drawdown_recovery_board" in ui and "LOGIC_VERSION = 125" in ui
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.5"' in app and "min_logic_version=125" in app
    assert "v2.12.5" in (ROOT/"VERSION.txt").read_text(encoding="utf-8")
