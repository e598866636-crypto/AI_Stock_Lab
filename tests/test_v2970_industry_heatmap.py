# -*- coding: utf-8 -*-
"""v2.9.70 子任務B：產業熱力圖覆蓋對帳／強勢vs交集定義／相對著色／
平均分數負值驗證（engines/industry_heatmap.py、industry_engine.py）。"""
import pandas as pd

from engines.industry_engine import IndustryEngine
from engines.industry_heatmap import (METRICS, build_industry_heatmap,
                                      classify_cache_exclusions,
                                      industry_rotation_summary)
from engines.trend_score import add_trend_score


def _scan(rows):
    return pd.DataFrame(rows, columns=["代號", "trend_score", "狀態", "60日漲幅%"])


def test_coverage_reconciles_cache_to_constituents():
    # 快取 10 檔：指數1、ETF3（名錄標記2＋00代碼1）、K線不足1（ETF且K線不足
    # 依上游順序先計K線）、分數缺漏1、成分4
    cache = pd.DataFrame([
        {"ticker": "^TWII", "bars": 500, "is_etf": 0},
        {"ticker": "0050", "bars": 500, "is_etf": 1},
        {"ticker": "00878", "bars": 500, "is_etf": 1},
        {"ticker": "00919", "bars": 500, "is_etf": 0},   # 代碼慣例補判 ETF
        {"ticker": "00631L", "bars": 30, "is_etf": 1},  # 先計 K線不足
        {"ticker": "9991", "bars": 500, "is_etf": 0},   # 未進掃描→分數缺漏/其他
        {"ticker": "2330", "bars": 500, "is_etf": 0},
        {"ticker": "2317", "bars": 500, "is_etf": 0},
        {"ticker": "1101", "bars": 500, "is_etf": 0},
        {"ticker": "2412", "bars": 500, "is_etf": 0},
    ])
    scan = _scan([("2330", 90, "強勢", 20.0), ("2317", 80, "強勢", -2.0),
                  ("1101", 30, "弱勢", -5.0), ("2412", 50, "中性", 1.0)])
    directory = pd.DataFrame([
        {"code": "2330", "industry": "半導體業", "is_etf": 0},
        {"code": "2317", "industry": "其他電子業", "is_etf": 0},
        {"code": "1101", "industry": "水泥工業", "is_etf": 0},
        {"code": "2412", "industry": "通信網路業", "is_etf": 0},
    ])
    cov = classify_cache_exclusions(cache, scan, directory)
    assert cov["cache_total"] == 10 and cov["scan_in_cache"] == 4
    assert cov["exclusions"] == {"指數（^開頭）": 1, "K線不足（<80根）": 1,
                                 "ETF（含槓桿/反向）": 3,
                                 "分數缺漏/其他（未進掃描）": 1}
    heat = build_industry_heatmap(scan, directory, cache_coverage=cov)
    c = heat["coverage"]
    assert c["cache_total"] == 10 and c["constituents_total"] == 4
    assert c["excluded_total"] == 6 and c["unexplained_gap"] == 0
    assert c["coverage_ratio_pct"] == 40.0
    assert "成分 4／快取 10" in c["note"] and "ETF" in c["note"]


def test_blank_industry_and_missing_directory_not_excluded():
    scan = _scan([("2330", 90, "強勢", 20.0), ("9103", 40, "弱勢", -1.0),
                  ("9999", 50, "中性", 0.0), ("8888", 60, "中性", 2.0)])
    directory = pd.DataFrame([
        {"code": "2330", "industry": "半導體業"},
        {"code": "9103", "industry": ""},        # DR 產業別空白
        {"code": "8888", "industry": " nan "},   # str(NaN) 殘值
        # 9999 名錄缺漏
    ])
    heat = build_industry_heatmap(scan, directory)
    c = heat["coverage"]
    assert c["constituents_total"] == 4  # 空白/缺漏不排除
    assert c["unclassified_total"] == 3
    assert c["unclassified_reasons"] == {"名錄缺漏": 1, "產業別空白": 2}
    assert c["cache_total"] is None and "無法對帳" in c["note"]
    agg = heat["agg"].set_index("產業")
    assert agg.loc["半導體業", "名錄檔數"] == 1
    assert agg.loc["半導體業", "成分覆蓋%"] == 100.0
    assert pd.isna(agg.loc["未分類", "成分覆蓋%"])  # 未分類無名錄分母


def test_strong_vs_intersection_definitions_and_counts():
    # 強勢3（其中1檔60日未轉正）→ 交集2，差1；弱勢/中性不計
    scan = _scan([("2330", 90, "強勢", 20.0), ("2454", 85, "強勢", 5.0),
                  ("2379", 75, "強勢", -3.0), ("1101", 30, "弱勢", -5.0)])
    directory = pd.DataFrame([{"code": c, "industry": "半導體業"}
                              for c in ("2330", "2454", "2379")]
                             + [{"code": "1101", "industry": "水泥工業"}])
    heat = build_industry_heatmap(scan, directory)
    semi = heat["agg"].set_index("產業").loc["半導體業"]
    assert semi["強勢檔數"] == 3 and semi["趨勢交集檔數"] == 2
    assert semi["強勢未交集檔數"] == 1
    assert semi["強勢占比%"] == 100.0
    assert abs(semi["趨勢交集占比%"] - 66.667) < 0.01
    assert heat["totals"] == {"strong_total": 3, "intersection_total": 2,
                              "strong_not_intersection_total": 1}
    assert "站上季線" in heat["definitions"]["strong"]
    assert "60日漲幅>0" in heat["definitions"]["intersection"]
    assert "強勢 3 檔、趨勢交集 2 檔" in heat["coverage"]["note"]


def test_coloring_uses_relative_metrics_not_absolute_counts():
    # 大產業：10檔強勢2（20%）；小產業：2檔強勢1（50%）。
    # 舊版絕對檔數著色大產業較紅；新版占比著色小產業較紅。
    rows = [(f"11{i:02d}", 80 if i < 2 else 40,
             "強勢" if i < 2 else "弱勢", 5.0 if i < 2 else -5.0)
            for i in range(10)]
    rows += [("2330", 80, "強勢", 5.0), ("2454", 40, "弱勢", -5.0)]
    scan = _scan(rows)
    directory = pd.DataFrame(
        [{"code": r[0], "industry": "大產業"} for r in rows[:10]]
        + [{"code": r[0], "industry": "小產業"} for r in rows[10:]])
    heat = build_industry_heatmap(scan, directory)
    assert "成分股" not in METRICS and "強勢檔數" not in METRICS
    assert heat["metrics"] == ["強勢占比%", "平均趨勢強度指數",
                               "趨勢交集占比%", "平均60日漲幅"]
    z = dict(zip(heat["industries"], heat["z"]))
    text = dict(zip(heat["industries"], heat["text"]))
    assert z["小產業"][0] == 1.0 and z["大產業"][0] == 0.0  # 50% > 20%
    assert text["大產業"][0] == "20.0%（2/10）"  # 絕對檔數僅標註
    assert text["小產業"][0] == "50.0%（1/2）"


def test_negative_or_out_of_range_score_excluded_not_averaged():
    # 半導體混入 -20（越界）與 150（越界）：排除並計數，平均只算有效分數，
    # 不出現負平均、也不默默 clip。
    scan = _scan([("2330", -20, "弱勢", -30.0), ("2454", 150, "強勢", 10.0),
                  ("2379", 80, "強勢", 10.0), ("3034", 60, "中性", 0.0)])
    directory = pd.DataFrame([{"code": c, "industry": "半導體業"}
                              for c in ("2330", "2454", "2379", "3034")])
    heat = build_industry_heatmap(scan, directory)
    semi = heat["agg"].iloc[0]
    assert semi["成分股"] == 2 and semi["平均趨勢強度指數"] == 70.0
    assert heat["coverage"]["invalid_trend_score"] == 2
    assert heat["coverage"]["exclusions"]["trend_score異常（缺漏或不在[0,100]）"] == 2
    assert (heat["agg"]["平均趨勢強度指數"] >= 0).all()
    assert "不可能為負" in heat["definitions"]["score_range"]


def test_trend_score_formula_range_never_negative():
    # 公式本身：一路下跌的極端序列分數仍在 [0,100]（實際下限 5）
    close = [100.0 * (0.98 ** i) for i in range(120)]
    out = add_trend_score(pd.DataFrame({"close": close}))
    valid = out["trend_score"].dropna()
    assert valid.between(0, 100).all() and valid.iloc[-1] >= 0
    up = add_trend_score(pd.DataFrame(
        {"close": [100.0 * (1.02 ** i) for i in range(120)]}))
    assert up["trend_score"].dropna().between(0, 100).all()


def test_duplicates_do_not_inflate_constituents():
    scan = _scan([("2330", 90, "強勢", 20.0), ("2330", 90, "強勢", 20.0),
                  ("1101", 30, "弱勢", -5.0)])
    directory = pd.DataFrame([
        {"code": "2330", "industry": ""},
        {"code": "2330", "industry": "半導體業"},  # 同代碼多列，取有產業別者
        {"code": "1101", "industry": "水泥工業"},
    ])
    heat = build_industry_heatmap(scan, directory)
    assert heat["coverage"]["constituents_total"] == 2
    assert heat["coverage"]["duplicate_scan_codes"] == 1
    assert heat["coverage"]["duplicate_directory_codes"] == 1
    assert "半導體業" in heat["industries"] and "未分類" not in heat["industries"]


def test_missing_mom60_is_uncolored_gap():
    scan = _scan([("2330", 90, "強勢", float("nan")),
                  ("1101", 30, "弱勢", -5.0)])
    directory = pd.DataFrame([{"code": "2330", "industry": "半導體業"},
                              {"code": "1101", "industry": "水泥工業"}])
    heat = build_industry_heatmap(scan, directory)
    semi_idx = heat["industries"].index("半導體業")
    assert heat["z"][semi_idx][3] is None
    assert heat["text"][semi_idx][3] == "缺項"
    # 強勢但 60 日缺漏 → 未交集，不假裝交集
    assert heat["totals"]["strong_not_intersection_total"] == 1


def test_rotation_summary_skips_unclassified_and_flags_small_sample():
    scan = _scan([("2330", 90, "強勢", 20.0), ("9999", 95, "強勢", 30.0),
                  ("1101", 30, "弱勢", -5.0)])
    directory = pd.DataFrame([{"code": "2330", "industry": "半導體業"},
                              {"code": "1101", "industry": "水泥工業"}])
    heat = build_industry_heatmap(scan, directory)
    summary = industry_rotation_summary(heat["agg"])
    assert "半導體業" in summary["strong"][0]
    assert all("未分類" not in s for s in summary["strong"] + summary["weak"])
    assert "代表性低" in summary["strong"][0]  # 成分僅1檔
    assert "趨勢交集 1/1" in summary["strong"][0]


def test_industry_engine_score_validation_and_definitions():
    # 四檔皆不在 INDUSTRY_MAP → 同歸「其他/未分類」一組聚合
    df = pd.DataFrame([
        {"代碼": "9991", "趨勢強度指數": -20, "狀態": "弱勢", "60日漲幅%": -30.0},
        {"代碼": "9992", "趨勢強度指數": 80, "狀態": "強勢", "60日漲幅%": 10.0},
        {"代碼": "9993", "趨勢強度指數": 70, "狀態": "中性", "60日漲幅%": 5.0},
        {"代碼": "9994", "趨勢強度指數": 45, "狀態": "中性", "60日漲幅%": 0.0},
    ])
    out = IndustryEngine.rank_industries(df)
    row = out.iloc[0]
    # 異常 -20 排除：平均 (80+70+45)/3=65，不為負；異常計數明示
    assert row["平均趨勢強度指數"] == 65.0 and row["平均AIScore"] == 65.0
    assert row["成分股數"] == 4 and row["有效分數股數"] == 3
    assert row["分數異常股數"] == 1
    # 分數門檻口徑：≥70 兩檔；45 不算弱勢（<45）；與狀態/交集口徑分列
    assert row["強勢股數"] == 2 and row["弱勢股數"] == 0
    assert row["狀態強勢股數"] == 1 and row["趨勢交集股數"] == 1
    assert "僅分數門檻" in row["強勢定義"]
    assert IndustryEngine._to_stars(float("nan")) == "—（分數缺項）"
    assert IndustryEngine.rank_industries(pd.DataFrame()).empty
