# -*- coding: utf-8 -*-
"""v2.9.85：儀表板卡部分缺項呈現、法人最近可得日、副標 APP_VERSION。"""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAY = date(2026, 12, 28)  # 週一交易日


def test_version_and_subtitles_single_source():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.4"' in app
    assert "v2.11.4" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert "v2.11.4" in (ROOT / "README.md").read_text(encoding="utf-8")
    for kw in ("ENTERPRISE · {APP_VERSION}", "DATA MANAGEMENT · {APP_VERSION}",
               "DATA HEALTH & REPAIR · {APP_VERSION}",
               "AUTOMATED DATA PIPELINE · {APP_VERSION}"):
        assert kw in app
    assert "DATA HEALTH & REPAIR · v2.9.76" not in app


def test_tpex_fail_listed_present():
    from tests.test_v2982_dashboard_absorption import TWSE_PAYLOAD
    import engines.dashboard_overview as mod

    class Resp:
        def json(self):
            return TWSE_PAYLOAD
        def raise_for_status(self):
            pass

    class Sess:
        def get(self, url, params=None, headers=None, timeout=None):
            if "MI_INDEX" in url:
                return Resp()
            raise ConnectionError("HTTPError 525")

    orig = mod.institutional_top10
    mod.institutional_top10 = lambda day, session=None, directory=None: {
        "date": day.isoformat(), "buy_top": [], "sell_top": [], "sources": [],
        "universe": 0, "missing_reasons": ["上市 T86缺項（測試）"]}
    try:
        ov = mod.fetch_dashboard_overview(date(2026, 12, 24), session=Sess())
    finally:
        mod.institutional_top10 = orig
    assert ov["display_scope"].startswith("僅上市")
    assert ov["breadth_display"]["total"] == 2
    assert ov["turnover_top"] and ov["sectors"]
    assert any("TPEx" in m for m in ov["missing_reasons"])  # 上櫃缺項分列


def test_institutional_fallback_latest_available(monkeypatch):
    import engines.dashboard_overview as mod
    calls = []

    def fake(day, session=None, directory=None):
        calls.append(day)
        if day == date(2026, 12, 24):
            return {"date": day.isoformat(), "buy_top": [{"代號": "2330"}],
                    "sell_top": [], "sources": ["上市 T86"], "universe": 1,
                    "missing_reasons": []}
        return {"date": day.isoformat(), "buy_top": [], "sell_top": [],
                "sources": [], "universe": 0, "missing_reasons": ["缺項"]}

    monkeypatch.setattr(mod, "_institutional_top10_one_day", fake)
    out = mod.institutional_top10(DAY)
    assert out["date"] == "2026-12-24" and out["is_fallback"] is True
    assert out["requested_date"] == "2026-12-28"
    assert any("最近可得日" in m for m in out["missing_reasons"])
    assert date(2026, 12, 25) not in calls  # 假日跳過


def test_ui_partial_scope_labels():
    ui = (ROOT / "engines/ui_overview_workspace.py").read_text(encoding="utf-8")
    for kw in ("breadth_display", "display_scope", "最近可得日（非當日）"):
        assert kw in ui
