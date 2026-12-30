"""v2.9.94：董監設質摘要來源一致、拆分第一步、組合風控。"""
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _insider_df():
    rows = [
        # 董事長個人 20.89%，關係人 0（官方 2330 11511 實際值）
        ["1151218", "11511", "2330", "台積電", "董事長本人", "魏哲家",
         6392834, 7656724, 1600000, 20.89, 700261, 0, 0.0],
        # 副總經理個人 0%，關係人 74.52%（官方實際值，摘要最高值來源）
        ["1151218", "11511", "2330", "台積電", "副總經理本人", "辜耀進",
         0, 30851, 0, 0.0, 203946, 152000, 74.52],
        ["1151218", "11511", "2330", "台積電", "獨立董事本人", "林全",
         126826, 126826, 0, 0.0, 16003, 0, 0.0],
    ]
    cols = ["出表日期", "資料年月", "公司代號", "公司名稱", "職稱", "姓名",
            "選任時持股", "目前持股", "設質股數", "設質股數佔持股比例",
            "內部人關係人目前持股合計", "內部人關係人設質股數", "內部人關係人設質比例"]
    return pd.DataFrame(rows, columns=cols)


def test_insider_max_pledge_source_named_and_detail_sorted(monkeypatch):
    from engines.chip_engine import ChipEngine
    monkeypatch.setattr(ChipEngine, "_fetch_insider_holdings_full",
                        staticmethod(lambda use_cache=True, db_path=None: _insider_df()))
    r = ChipEngine.get_insider_holdings("2330")
    assert r["status"] == "ok"
    assert r["max_pledge_pct"] == 74.52
    assert r["max_pledge_source"]["name"] == "辜耀進"
    assert r["max_pledge_source"]["kind"] == "關係人"
    # 明細首列即最高值來源，摘要與明細一致
    assert r["detail"].iloc[0]["姓名"] == "辜耀進"
    assert r["detail"].iloc[0]["內部人關係人設質比例"] == 74.52
    # 高設質表含關係人 >=50%
    assert list(r["high_pledge_table"]["姓名"]) == ["辜耀進"]
    assert any("辜耀進" in f and "74.5%" in f for f in r["flags"])


def test_stock_insider_extracted():
    mod = (ROOT / "engines/ui_stock_insider.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 94" in mod
    assert "render_insider_section" in mod
    ws = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert "render_insider_section" in ws
    assert "查詢董監事持股與設質狀況" not in ws


def test_portfolio_risk_concentration_correlation_limit():
    from engines.portfolio_risk import (concentration, correlation_summary,
                                        daily_risk_limit)
    c = concentration({"2330": 60, "2454": 40},
                      {"2330": "半導體", "2454": "半導體"})
    assert c["status"] == "ok" and c["top_code"] == "2330"
    assert c["industry_weights"]["半導體"] == 1.0
    assert any("產業集中" in f for f in c["flags"])
    assert concentration({})["status"] == "insufficient_data"

    import numpy as np
    rng = np.random.default_rng(7)
    base = rng.normal(0, 1, 60)
    rets = pd.DataFrame({"2330": base, "2454": base * 0.9 + rng.normal(0, 0.2, 60),
                         "2881": rng.normal(0, 1, 60)})
    corr = correlation_summary(rets)
    assert corr["status"] == "ok" and corr["max_pair"]["a"] == "2330"
    assert correlation_summary(rets.head(5))["status"] == "insufficient_data"

    risk = daily_risk_limit({"2330": 50, "2454": 50},
                            {"2330": 2.0, "2454": 2.0}, limit_pct=2.0)
    assert risk["status"] == "ok" and risk["breach"] is True


def test_version_88():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.0"' in app
    assert "v2.12.0" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
