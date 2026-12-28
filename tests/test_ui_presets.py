"""v2.9.64 參考站吸收：子圖預設/最近查詢/排行排序篩選。"""
import pandas as pd

from engines.kzone_chart import MAX_PANELS, PANELS
from engines.ui_presets import (KZONE_PRESETS, preset_panels, push_recent,
                                sort_filter_ranking)


def test_presets_valid_panels_within_limit():
    for name, panels in KZONE_PRESETS.items():
        assert panels and len(panels) <= MAX_PANELS, name
        assert all(p in PANELS for p in panels), name
        assert preset_panels(name) == panels
    assert preset_panels("不存在") == preset_panels("趨勢量價")
    preset_panels("籌碼").append("X")
    assert "X" not in KZONE_PRESETS["籌碼"]  # 回複本不污染


def test_push_recent_dedupe_front_limit():
    r = push_recent([], "2330", "台積電")
    r = push_recent(r, "2317", "鴻海")
    r = push_recent(r, "2330", "台積電")
    assert [x["code"] for x in r] == ["2330", "2317"]
    r = push_recent(r, "", "空")
    assert [x["code"] for x in r] == ["2330", "2317"]
    for i in range(10):
        r = push_recent(r, str(1000 + i))
    assert len(r) == 8


def test_sort_filter_ranking():
    df = pd.DataFrame({"代號": ["A", "B", "C"],
                       "trend_score": [80.0, 60.0, 95.0],
                       "60日漲幅%": [5.0, 30.0, 1.0]})
    out = sort_filter_ranking(df, "trend_score", False, min_score=70, top_n=20)
    assert list(out["代號"]) == ["C", "A"]
    out = sort_filter_ranking(df, "60日漲幅%", False, top_n=2)
    assert list(out["代號"]) == ["B", "A"]
    out = sort_filter_ranking(df, "不存在欄位", True, min_score=999)
    assert len(out) == 0
    assert sort_filter_ranking(df.iloc[0:0]) is not None


def test_health_light():
    from engines.ui_presets import health_light
    assert health_light(80, 10, True)[0].startswith("🟢")
    assert health_light(30)[0].startswith("🔴")
    assert health_light(80, 10, False)[0].startswith("🔴")
    assert health_light(55)[0].startswith("🟡")
    assert health_light(None)[0].startswith("⚪")
    assert health_light(float("nan"))[0].startswith("⚪")


def test_save_strategy_and_focus():
    from engines.ui_presets import FOCUS_STRATEGIES, save_strategy
    assert any("同向買超" in f["name"] for f in FOCUS_STRATEGIES)
    store = save_strategy({}, "我的策略", {"min_score": 70})
    store = save_strategy(store, "我的策略", {"min_score": 80})
    assert store == {"我的策略": {"min_score": 80}}
    for i in range(12):
        store = save_strategy(store, f"s{i}", {}, limit=10)
    assert len(store) == 10 and "我的策略" not in store


def test_custom_bs_thresholds():
    from engines.trend_signals import compute_trend_markers
    df = pd.DataFrame({"close": [100, 101, 102, 103],
                       "sma_60": [90, 90, 90, 90],
                       "trend_score": [60.0, 72.0, 66.0, 40.0]})
    assert list(compute_trend_markers(df)["marker"]) == ["", "B", "", "S"]
    assert list(compute_trend_markers(df, 65, 50)["marker"]) == ["", "B", "", "S"]
    assert list(compute_trend_markers(df, 80, 50)["marker"]) == ["", "", "", "S"]
    # 不合法門檻退回預設
    assert list(compute_trend_markers(df, 40, 70)["marker"]) == ["", "B", "", "S"]
