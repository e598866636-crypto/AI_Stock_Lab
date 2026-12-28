# -*- coding: utf-8 -*-
"""v2.9.74：Anna 策略候選拆分第六步＋驗證紀錄自動化＋README 11 工作區。"""
from pathlib import Path

from engines.pick_validation import (UNVALIDATED_LABEL, anchor_to_markdown,
                                     evaluate_anchor, evaluate_record,
                                     make_anchor_record, summarize_outcomes)

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")
PICKS = {"短線": [{"code": "2330", "name": "台積電", "price": 100.0,
                    "price_source": "MIS", "cached_close": 98.0,
                    "cached_date": "2026-12-24", "trend_score": 80.0,
                    "rationale": "強勢", "entry_zone": "98-100", "stop": 97.0,
                    "target": 105.0, "invalidation": "跌破季線",
                    "probability": "公式估計未校準"}],
         "波段": [{"code": "2317", "name": "鴻海", "price": 200.0,
                    "price_source": "MIS", "stop": 184.0, "target": 230.0}]}


def test_anchor_fixed_immutable_and_id_stable():
    a1 = make_anchor_record(PICKS, as_of="2026-12-28 13:04", source="MIS",
                            cache_size=904, data_date="2026-12-24")
    PICKS["短線"][0]["price"] = 999.0  # 事後改原 picks 不得影響錨點
    assert a1["records"][0]["anchor_price"] == 100.0
    assert a1["label"] == UNVALIDATED_LABEL
    PICKS["短線"][0]["price"] = 100.0
    a2 = make_anchor_record(PICKS, as_of="2026-12-28 13:04")
    assert a1["anchor_id"] == a2["anchor_id"]


def test_evaluate_target_stop_open_ambiguous_no_data():
    rec = {"horizon": "短線", "code": "2330", "anchor_price": 100.0,
           "stop": 97.0, "target": 105.0}
    assert evaluate_record(rec, [{"date": "d1", "high": 106, "low": 99,
                                  "close": 105}])["outcome"] == "target"
    both = evaluate_record(rec, [{"date": "d1", "high": 106, "low": 96,
                                  "close": 100}])
    assert both["outcome"] == "stop" and both["ambiguous"] is True
    opened = evaluate_record(rec, [{"date": "d1", "high": 102, "low": 99,
                                    "close": 101}])
    assert opened["outcome"] == "open" and opened["return_pct"] == 1.0
    assert evaluate_record(rec, [])["outcome"] == "no_data"


def test_summarize_winrate_unvalidated_label():
    anchor = make_anchor_record(PICKS, as_of="t")
    rows = evaluate_anchor(anchor, {
        "2330": [{"date": "d1", "high": 106, "low": 99, "close": 105}],
        "2317": [{"date": "d1", "high": 201, "low": 180, "close": 185}]})
    s = summarize_outcomes(rows)
    assert s["overall"]["closed"] == 2
    assert s["overall"]["win_rate_pct"] == 50.0
    assert s["overall"]["validated"] is False
    assert "未驗證" in s["label"]
    md = anchor_to_markdown(anchor, rows)
    assert "固定不改寫" in md and "勝率 50.0%" in md


def test_strategy_workspace_extracted_with_guard():
    assert 'APP_VERSION = "v2.9.86"' in APP
    assert "engines.ui_strategy_workspace" in APP
    assert "min_logic_version=86" in APP
    mod = (ROOT / "engines/ui_strategy_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 86" in mod
    assert "固定本次候選為驗證錨點" in mod
    assert "勝率" in mod and "未驗證" in mod


def test_readme_eleven_workspaces_professional_names():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ["市場總覽", "Anna 策略候選", "個股分析", "市場排行",
                 "籌碼中心", "條件篩選（自訂清單）", "總經監測",
                 "新聞監測（自選股）", "事件研究（實驗）",
                 "長期複利研究（實驗）", "資料管理"]:
        assert name in readme, name
    assert "v2.9.86" in readme
