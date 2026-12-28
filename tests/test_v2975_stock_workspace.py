"""v2.9.75：個股分析拆分第七步＋個股頁載入快取。"""
import pathlib

import pandas as pd

from engines.ui_stock_workspace import LOGIC_VERSION, compute_rs_universe

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_stock_workspace_extracted_with_guard():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    mod = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert LOGIC_VERSION == 86
    assert "engines.ui_stock_workspace" in app
    assert "min_logic_version=86" in app
    assert "def render_stock_workspace" in mod
    # 大區塊已不在 app.py（特徵流水線標記只在模組）
    assert "啟動底層特徵引擎" not in app
    assert "啟動底層特徵引擎" in mod
    assert len(app.splitlines()) < 3000


def test_stock_page_caches_keyed_by_db_signature():
    mod = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    for name in ("_rs_universe_cached", "_benchmark_cached",
                 "_chip_report_cached", "_fundamental_report_cached"):
        assert name in mod
    assert mod.count("cache_data(ttl=600") >= 4
    assert "db_cache_signature()" in mod


class _FakeData:
    @staticmethod
    def get_stock_data(ticker, use_cache=True, max_age_hours=6):
        if ticker == "BAD":
            raise RuntimeError("no data")
        return pd.DataFrame({"close": [100.0], "rvol": [1.5]})


class _FakeIndicator:
    @staticmethod
    def add_indicators(df):
        return df


class _FakeRS:
    @staticmethod
    def compute_raw_score(df):
        return {"status": "ok", "raw_score": 42.0}


def test_compute_rs_universe_skips_failures():
    rs, rvol = compute_rs_universe(_FakeData, _FakeIndicator, _FakeRS,
                                   ["2330", "BAD", "2317"])
    assert rs == {"2330": 42.0, "2317": 42.0}
    assert rvol == {"2330": 1.5, "2317": 1.5}
