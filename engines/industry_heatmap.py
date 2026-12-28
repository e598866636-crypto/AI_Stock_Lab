# -*- coding: utf-8 -*-
"""產業資金熱力圖／產業輪動彙總（v2.9.68 新增，純函數）。

只用既有產業聚合數據（本機快取成分股：檔數、平均趨勢強度指數、
強勢檔數、平均 60 日漲幅），無新資料源。熱力圖色階為各指標在
產業間的 min-max 正規化（0–1），格內文字保留原始數值，避免
只看顏色誤判量級；成分股為快取子集，檔數少產業代表性有限。
"""
from __future__ import annotations

import pandas as pd

METRICS = ["成分股", "平均趨勢強度指數", "強勢檔數", "平均60日漲幅"]


def build_industry_heatmap(scan: pd.DataFrame, directory: pd.DataFrame) -> dict:
    """scan: 代號/trend_score/狀態/60日漲幅%；directory: code/industry。

    回傳 {agg: 彙總表, z: 正規化矩陣（產業×指標）, text: 原始值文字矩陣,
    industries, metrics}；資料不足回 agg 空表。"""
    empty = {"agg": pd.DataFrame(columns=["產業"] + METRICS), "z": [], "text": [],
             "industries": [], "metrics": METRICS}
    if scan is None or scan.empty or directory is None or directory.empty:
        return empty
    merged = scan.merge(directory, left_on="代號", right_on="code", how="left")
    merged["industry"] = merged["industry"].fillna("未分類").replace("", "未分類")
    agg = merged.groupby("industry").agg(
        成分股=("代號", "count"),
        平均趨勢強度指數=("trend_score", "mean"),
        強勢檔數=("狀態", lambda s: int((s == "強勢").sum())),
        平均60日漲幅=("60日漲幅%", "mean"),
    ).reset_index().rename(columns={"industry": "產業"})
    agg = agg.sort_values("平均趨勢強度指數", ascending=False).reset_index(drop=True)
    z, text = [], []
    ranges = {}
    for metric in METRICS:
        col = pd.to_numeric(agg[metric], errors="coerce")
        ranges[metric] = (col.min(), col.max())
    for _, row in agg.iterrows():
        z_row, text_row = [], []
        for metric in METRICS:
            value = row[metric]
            lo, hi = ranges[metric]
            if pd.isna(value) or pd.isna(lo) or pd.isna(hi):
                z_row.append(0.0)
                text_row.append("缺項")
            elif hi == lo:
                z_row.append(0.5)
                text_row.append(f"{value:.1f}")
            else:
                z_row.append(round(float((value - lo) / (hi - lo)), 3))
                text_row.append(f"{value:.1f}")
        z.append(z_row)
        text.append(text_row)
    return {"agg": agg, "z": z, "text": text,
            "industries": list(agg["產業"]), "metrics": METRICS}


def industry_rotation_summary(agg: pd.DataFrame, top_n: int = 3) -> dict:
    """產業輪動讀法：平均趨勢強度指數最高／最低產業（狀態描述）。"""
    if agg is None or agg.empty:
        return {"strong": [], "weak": []}
    ordered = agg.sort_values("平均趨勢強度指數", ascending=False)
    fmt = lambda r: (f"{r['產業']}（平均趨勢強度指數 {r['平均趨勢強度指數']:.1f}、"
                     f"強勢 {int(r['強勢檔數'])}/{int(r['成分股'])} 檔、"
                     f"平均60日漲幅 {r['平均60日漲幅']:.1f}%）")
    return {"strong": [fmt(r) for _, r in ordered.head(top_n).iterrows()],
            "weak": [fmt(r) for _, r in ordered.tail(top_n).iloc[::-1].iterrows()]}
