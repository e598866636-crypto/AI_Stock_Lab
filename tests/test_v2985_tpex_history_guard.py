# -*- coding: utf-8 -*-
"""v2.9.85：TPEx 不帶 response、儀表板歷史 DB、守衛同步。"""
import pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_tpex_no_response_param():
    for rel in ("engines/dashboard_overview.py", "engines/streak_stats.py",
                "engines/notice_disposal.py"):
        s = (ROOT / rel).read_text(encoding="utf-8")
        assert "525" in s
    do = (ROOT / "engines/dashboard_overview.py").read_text(encoding="utf-8")
    assert '{"date": day.strftime("%Y/%m/%d"), "type": "EW"}' in do


def test_dashboard_history_roundtrip(tmp_path):
    from engines.dashboard_overview import (load_dashboard_history,
                                            save_dashboard_snapshot)
    db = str(tmp_path / "t.db")
    ov = {"display_date": "2026-12-28", "breadth_display": {"up": 1, "down": 2}}
    assert save_dashboard_snapshot(ov, db_path=db)
    assert save_dashboard_snapshot({"display_date": None}, db_path=db) is False
    hist = load_dashboard_history(db_path=db)
    assert len(hist) == 1 and hist[0]["breadth_display"]["up"] == 1


def test_ui_logic_versions_synced():
    import re
    for f in (ROOT / "engines").glob("ui_*.py"):
        s = f.read_text(encoding="utf-8")
        m = re.search(r"LOGIC_VERSION = (\d+)", s)
        assert m, f.name
        assert int(m.group(1)) in (94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 711, 712), f.name  # v2.9.96 變更模組升版（ui_format_helpers 712）
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.6"' in app
    assert "min_logic_version=95" in app and "min_logic_version=711" in app
