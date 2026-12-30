"""v2.9.85：三卡直接呈現上市、法人缺項日期、熱重載守衛門檻。"""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def test_guard_thresholds():
    app=(ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.1"' in app
    # overview guard must exceed stale v82/v83 module logic
    assert app.count("min_logic_version=94)") >= 1
    ui=(ROOT/"engines/ui_overview_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 94" in ui
    assert "_logic_version=86" in ui  # cache key busts old structure
    assert "缺項／未公布" in ui
    do=(ROOT/"engines/dashboard_overview.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 105" in do
    assert 'last["date"] = None' in do
