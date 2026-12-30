import pathlib
import pandas as pd
from engines.liquidity_board import build_liquidity_boards, LOGIC_VERSION
ROOT=pathlib.Path(__file__).resolve().parents[1]
def _df():
    rows=[]
    for tk,price,vol in [("1111",100.0,10_000_000),("2222",10.0,10_000)]:
        for i in range(130):
            rows.append({"ticker":tk,"date":f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
                         "close":price*(1+0.001*i),"volume":vol})
    return pd.DataFrame(rows)
def test_liquidity_boards():
    r=build_liquidity_boards(_df(),names={"1111":"甲","2222":"乙"})
    assert LOGIC_VERSION==126 and r["eligible"]==2 and r["computable"]==2
    assert r["counts"]["high_liquidity"]==1
    assert r["boards"]["high_liquidity"].iloc[0]["代號"]=="1111"
def test_wiring():
    ui=(ROOT/"engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert "liquidity_board" in ui and "LOGIC_VERSION = 126" in ui
    assert 'APP_VERSION = "v2.12.6"' in app and "min_logic_version=126" in app
