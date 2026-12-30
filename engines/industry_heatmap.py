# -*- coding: utf-8 -*-
"""產業資金熱力圖／產業輪動彙總（v2.9.68 新增，v2.9.70 口徑修復，純函數）。

v2.9.70 修復四個口徑問題（雲端實測：成分 530 vs 快取 904、強勢 75 vs
趨勢交集 57、絕對檔數著色、平均分數疑似負值）：

1. 覆蓋對帳：成分股是 ``scan_cached_strength`` 的輸出，不是快取全集。
   上游篩選（engines/trend_signals.py）依序排除指數（^ 開頭）、K 線
   <80 根、ETF（含槓桿/反向，名錄 is_etf 或 00 開頭代碼慣例）、
   trend_score 缺漏。快取 904 檔含約 378 檔 ETF（同步母體依代碼排序、
   00 開頭 ETF 全排在最前，3 輪×300 先抓滿 ETF）＋指數，扣掉後約
   530 檔普通股才是成分——不是熱力圖漏算，是兩邊母體不同且未說明。
   本模組以 coverage 結構明示成分／快取／各排除原因計數並對帳；
   產業別空白或名錄缺漏「不排除」，歸「未分類」仍計入成分。
2. 強勢 ≠ 趨勢交集：強勢＝狀態「強勢」（trend_score≥70 且站上季線）；
   趨勢交集＝強勢再加 60 日漲幅>0（市場排行多方交集榜口徑）。
   強勢 75、交集 57 的差 18 檔是站上季線但 60 日仍未轉正者。
   agg 同時給兩種檔數／占比與差額欄位，definitions 明示定義。
3. 著色只用相對指標：舊版把「成分股」「強勢檔數」絕對檔數做 min-max
   著色，大產業永遠最紅、小產業永遠最綠，顏色只反映規模不反映強弱。
   新版 METRICS 全為比率／平均（強勢占比%、平均趨勢強度指數、
   趨勢交集占比%、平均60日漲幅），絕對檔數僅在格內文字標註
   （如「12.5%（3/24）」），不參與著色。
4. 平均分數負值：trend_score 公式（engines/trend_score.py）為
   50±15±5+clip(60日動能,-30,30)*0.5+clip(季線乖離,-20,20)*0.5
   再 clip(0,100)，實際範圍 5–95，平均不可能為負；畫面上的負值
   只能是「平均60日漲幅」欄（本來就可為負）被誤讀，或輸入混入
   越界分數。本模組對 trend_score 做範圍驗證：NaN 或不在 [0,100]
   者視為異常資料，整列排除並計入 coverage，不讓它把平均拉成負值，
   也不默默 clip 成看似正常的分數（缺項不編造）。
"""
from __future__ import annotations

import re

import pandas as pd

# 著色指標：全為相對值（占比／平均），絕對檔數不著色、僅格內標註。
METRICS = ["強勢占比%", "平均趨勢強度指數", "趨勢交集占比%", "平均60日漲幅"]

AGG_COLUMNS = ["產業", "成分股", "名錄檔數", "成分覆蓋%",
               "有效分數檔數", "平均趨勢強度指數",
               "強勢檔數", "強勢占比%", "趨勢交集檔數", "趨勢交集占比%",
               "強勢未交集檔數", "平均60日漲幅", "有效60日檔數", "代表性"]

DEFINITIONS = {
    "constituents": "成分股＝scan_cached_strength 輸出中通過驗證者（普通股、K線≥80根、"
                    "trend_score 在 [0,100]）；產業別空白／名錄缺漏歸「未分類」仍計入，不排除",
    "cache": "快取＝stock_prices 內 distinct ticker 數，含 ETF 與指數，與成分母體不同",
    "strong": "強勢＝狀態「強勢」：trend_score≥70 且收盤站上季線（SMA60）",
    "intersection": "趨勢交集＝強勢且 60日漲幅>0（市場排行多方條件交集榜口徑）",
    "strong_not_intersection": "強勢未交集＝強勢但 60日漲幅≤0 或缺漏（站上季線但60日未轉正）",
    "score_range": "trend_score 範圍 [0,100]（公式實際 5–95）；平均趨勢強度指數不可能為負，"
                   "負值欄位是平均60日漲幅",
    "coloring": "色階為各相對指標在產業間的 min-max 正規化（0–1）；成分股／強勢檔數等"
                "絕對檔數不著色，僅在格內文字標註",
}

_ETF_CODE_RE = re.compile(r"^00\d{2,4}[A-Za-z]{0,2}$")
_BLANK_INDUSTRY = {"", "nan", "none", "nat", "null", "<na>"}
SMALL_SAMPLE_N = 5  # 成分少於此檔數標代表性低


def _norm_code(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    code = str(value).strip().upper()
    for suffix in (".TW", ".TWO"):
        if code.endswith(suffix):
            code = code[: -len(suffix)]
    return "" if code.lower() in _BLANK_INDUSTRY else code


def _is_etf_flag(value) -> bool:
    return str(value).strip().lower() in ("1", "1.0", "true", "yes")


def _clean_industry(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() in _BLANK_INDUSTRY else text


def classify_cache_exclusions(cache, scan, directory=None, min_bars: int = 80) -> dict:
    """把「快取→掃描成分」的差距依上游篩選順序拆成排除原因計數。

    cache: DataFrame（ticker 或 code 欄，另可含 bars/n_bars/K線數 與 is_etf）
           或代碼 iterable。scan: DataFrame（代號欄）或代碼 iterable。
           directory: 可選 DataFrame（code/is_etf），補 ETF 判定。
    排除優先序與 scan_cached_strength 一致、互斥計數：
    指數（^）→ K線不足（<min_bars）→ ETF → 分數缺漏/其他（未進掃描）。
    回傳可直接傳給 build_industry_heatmap(cache_coverage=...) 對帳。
    """
    if isinstance(cache, pd.DataFrame):
        code_col = next((c for c in ("ticker", "code", "代號", "代碼") if c in cache.columns), None)
        bars_col = next((c for c in ("bars", "n_bars", "K線數", "筆數") if c in cache.columns), None)
        cache_codes, bars, etf_flags = [], {}, {}
        if code_col:
            for _, row in cache.iterrows():
                code = _norm_code(row[code_col]) or str(row[code_col]).strip()
                if not code or code in bars:
                    continue
                cache_codes.append(code)
                bars[code] = (pd.to_numeric(row[bars_col], errors="coerce")
                              if bars_col else float("nan"))
                if "is_etf" in cache.columns:
                    etf_flags[code] = _is_etf_flag(row["is_etf"])
    else:
        cache_codes = list(dict.fromkeys(
            _norm_code(c) or str(c).strip() for c in (cache or []) if str(c).strip()))
        bars = {c: float("nan") for c in cache_codes}
        etf_flags = {}
    if directory is not None and isinstance(directory, pd.DataFrame) \
            and "code" in directory.columns and "is_etf" in directory.columns:
        for _, row in directory.iterrows():
            code = _norm_code(row["code"])
            if code and _is_etf_flag(row["is_etf"]):
                etf_flags[code] = True
    if isinstance(scan, pd.DataFrame):
        scan_codes = {_norm_code(c) for c in scan.get("代號", [])} if "代號" in scan.columns else set()
    else:
        scan_codes = {_norm_code(c) for c in (scan or [])}
    scan_codes.discard("")

    exclusions = {"指數（^開頭）": 0, f"K線不足（<{min_bars}根）": 0,
                  "ETF（含槓桿/反向）": 0, "分數缺漏/其他（未進掃描）": 0}
    bars_unknown = 0
    for code in cache_codes:
        if code in scan_codes:
            continue
        if code.startswith("^"):
            exclusions["指數（^開頭）"] += 1
        elif pd.notna(bars.get(code)) and bars[code] < min_bars:
            exclusions[f"K線不足（<{min_bars}根）"] += 1
        elif etf_flags.get(code) or _ETF_CODE_RE.match(code):
            exclusions["ETF（含槓桿/反向）"] += 1
        else:
            if pd.isna(bars.get(code)):
                bars_unknown += 1
            exclusions["分數缺漏/其他（未進掃描）"] += 1
    cache_set = set(cache_codes)
    index_count = sum(1 for c in cache_codes if c.startswith("^"))
    return {
        "cache_total": len(cache_codes),
        "cache_index_count": index_count,
        "cache_total_excl_index": len(cache_codes) - index_count,
        "scan_in_cache": len(scan_codes & cache_set),
        "scan_not_in_cache": len(scan_codes - cache_set),
        "exclusions": exclusions,
        "excluded_total": sum(exclusions.values()),
        "bars_unknown": bars_unknown,
        "min_bars": min_bars,
    }


def _empty_result(coverage: dict) -> dict:
    return {"agg": pd.DataFrame(columns=AGG_COLUMNS), "z": [], "text": [],
            "industries": [], "metrics": METRICS, "coverage": coverage,
            "definitions": DEFINITIONS,
            "totals": {"strong_total": 0, "intersection_total": 0,
                       "strong_not_intersection_total": 0}}


def build_industry_heatmap(scan: pd.DataFrame, directory: pd.DataFrame,
                           cache_total=None, exclusions=None,
                           cache_coverage: dict = None, min_bars: int = 80) -> dict:
    """scan: 代號/trend_score/狀態/60日漲幅%；directory: code/industry（可含 is_etf）。

    cache_total／exclusions 或 cache_coverage（classify_cache_exclusions 的
    回傳）供覆蓋對帳；未提供時 coverage 明示快取總數未知、不假裝對帳。
    回傳 {agg, z（相對指標正規化，缺項為 None 不著色）, text（格內標註，
    含絕對檔數）, industries, metrics, coverage, definitions, totals}。
    """
    if cache_coverage:
        cache_total = cache_coverage.get("cache_total", cache_total)
        exclusions = dict(cache_coverage.get("exclusions") or exclusions or {})
    upstream_exclusions = {str(k): int(v) for k, v in (exclusions or {}).items() if int(v)}
    coverage = {
        "cache_total": int(cache_total) if cache_total is not None else None,
        "cache_index_count": (cache_coverage or {}).get("cache_index_count"),
        "cache_total_excl_index": (cache_coverage or {}).get(
            "cache_total_excl_index"),
        "scan_rows": 0, "constituents_total": 0, "classified_total": 0,
        "unclassified_total": 0,
        "unclassified_reasons": {"名錄缺漏": 0, "產業別空白": 0},
        "exclusions": dict(upstream_exclusions),
        "excluded_total": sum(upstream_exclusions.values()),
        "duplicate_scan_codes": 0, "duplicate_directory_codes": 0,
        "invalid_trend_score": 0, "coverage_ratio_pct": None,
        "unexplained_gap": None, "min_bars": min_bars, "note": "",
    }
    if scan is None or not isinstance(scan, pd.DataFrame) or scan.empty \
            or not {"代號", "trend_score", "狀態", "60日漲幅%"} <= set(scan.columns):
        coverage["note"] = "掃描資料不足或缺必要欄位（代號/trend_score/狀態/60日漲幅%），無法彙總"
        return _empty_result(coverage)

    work = scan.copy()
    work["_code"] = work["代號"].map(_norm_code)
    coverage["scan_rows"] = len(work)
    dup_mask = work.duplicated("_code", keep="first") & (work["_code"] != "")
    coverage["duplicate_scan_codes"] = int(dup_mask.sum())
    work = work[~dup_mask].copy()

    # 名錄去重：同代碼多列（PK 為 code+market）舊版 merge 會膨脹成分；
    # 優先保留有產業別的列。
    dir_map, etf_codes = {}, set()
    if directory is not None and isinstance(directory, pd.DataFrame) \
            and "code" in directory.columns:
        seen = set()
        for _, row in directory.iterrows():
            code = _norm_code(row["code"])
            if not code:
                continue
            if code in seen:
                coverage["duplicate_directory_codes"] += 1
            seen.add(code)
            industry = _clean_industry(row.get("industry"))
            if code not in dir_map or (not dir_map[code] and industry):
                dir_map[code] = industry
            if "is_etf" in directory.columns and _is_etf_flag(row.get("is_etf")):
                etf_codes.add(code)

    def _exclude(reason, mask):
        n = int(mask.sum())
        if n:
            coverage["exclusions"][reason] = coverage["exclusions"].get(reason, 0) + n
        return work[~mask]

    work = _exclude("指數（^開頭）", work["_code"].str.startswith("^"))
    if etf_codes:
        work = _exclude("ETF（名錄標記，掃描未排除）", work["_code"].isin(etf_codes))
    work["_score"] = pd.to_numeric(work["trend_score"], errors="coerce")
    invalid = work["_score"].isna() | (work["_score"] < 0) | (work["_score"] > 100)
    coverage["invalid_trend_score"] = int(invalid.sum())
    work = _exclude("trend_score異常（缺漏或不在[0,100]）", invalid)
    coverage["excluded_total"] = sum(coverage["exclusions"].values())
    if work.empty:
        coverage["note"] = "掃描列全數被排除（見 coverage.exclusions），無成分可彙總"
        return _empty_result(coverage)

    work["_mom60"] = pd.to_numeric(work["60日漲幅%"], errors="coerce")
    work["_industry"] = work["_code"].map(dir_map)
    missing_dir = work["_industry"].isna()
    blank_ind = ~missing_dir & (work["_industry"] == "")
    coverage["unclassified_reasons"] = {"名錄缺漏": int(missing_dir.sum()),
                                        "產業別空白": int(blank_ind.sum())}
    work["_industry"] = work["_industry"].fillna("").replace("", "未分類")
    work["_strong"] = work["狀態"].astype(str).str.strip() == "強勢"
    work["_intersection"] = work["_strong"] & (work["_mom60"] > 0)

    agg = work.groupby("_industry").agg(
        成分股=("_code", "count"),
        有效分數檔數=("_score", "count"),
        平均趨勢強度指數=("_score", "mean"),
        強勢檔數=("_strong", "sum"),
        趨勢交集檔數=("_intersection", "sum"),
        平均60日漲幅=("_mom60", "mean"),
        有效60日檔數=("_mom60", "count"),
    ).reset_index().rename(columns={"_industry": "產業"})
    for col in ("成分股", "有效分數檔數", "強勢檔數", "趨勢交集檔數", "有效60日檔數"):
        agg[col] = agg[col].astype(int)
    agg["強勢占比%"] = agg["強勢檔數"] / agg["成分股"] * 100
    agg["趨勢交集占比%"] = agg["趨勢交集檔數"] / agg["成分股"] * 100
    agg["強勢未交集檔數"] = agg["強勢檔數"] - agg["趨勢交集檔數"]
    # 每產業成分覆蓋：成分／名錄該產業總檔數。同步母體依代碼排序先抓
    # 00 開頭 ETF 與低代碼股，代碼偏後的產業（如半導體 3xxx/6xxx）成分
    # 覆蓋天然偏低，平均分數代表性要連同此欄一起看；未分類無名錄分母。
    dir_totals = {}
    for industry in dir_map.values():
        if industry:
            dir_totals[industry] = dir_totals.get(industry, 0) + 1
    agg["名錄檔數"] = agg["產業"].map(dir_totals)
    agg["成分覆蓋%"] = agg["成分股"] / agg["名錄檔數"] * 100
    agg["代表性"] = agg["成分股"].map(
        lambda n: f"低（<{SMALL_SAMPLE_N}檔）" if n < SMALL_SAMPLE_N else "一般")
    agg = agg.sort_values("平均趨勢強度指數", ascending=False,
                          na_position="last").reset_index(drop=True)[AGG_COLUMNS]

    coverage["constituents_total"] = int(agg["成分股"].sum())
    coverage["unclassified_total"] = int(
        agg.loc[agg["產業"] == "未分類", "成分股"].sum())
    coverage["classified_total"] = (coverage["constituents_total"]
                                    - coverage["unclassified_total"])
    if coverage["cache_total"]:
        coverage["coverage_ratio_pct"] = round(
            coverage["constituents_total"] / coverage["cache_total"] * 100, 1)
        coverage["unexplained_gap"] = (coverage["cache_total"]
                                       - coverage["constituents_total"]
                                       - coverage["excluded_total"])
    totals = {
        "strong_total": int(agg["強勢檔數"].sum()),
        "intersection_total": int(agg["趨勢交集檔數"].sum()),
        "strong_not_intersection_total": int(agg["強勢未交集檔數"].sum()),
    }
    coverage["note"] = _coverage_note(coverage, totals)

    ranges = {}
    for metric in METRICS:
        col = pd.to_numeric(agg[metric], errors="coerce")
        ranges[metric] = (col.min(), col.max())
    z, text = [], []
    for _, row in agg.iterrows():
        z_row, text_row = [], []
        for metric in METRICS:
            value = row[metric]
            lo, hi = ranges[metric]
            if pd.isna(value) or pd.isna(lo) or pd.isna(hi):
                z_row.append(None)  # 缺項不著色，避免 0 被誤讀為最弱
                text_row.append("缺項")
                continue
            z_row.append(0.5 if hi == lo else
                         round(float((value - lo) / (hi - lo)), 3))
            if metric == "強勢占比%":
                text_row.append(f"{value:.1f}%（{int(row['強勢檔數'])}/{int(row['成分股'])}）")
            elif metric == "趨勢交集占比%":
                text_row.append(f"{value:.1f}%（{int(row['趨勢交集檔數'])}/{int(row['成分股'])}）")
            elif metric == "平均60日漲幅":
                text_row.append(f"{value:+.1f}%")
            else:
                text_row.append(f"{value:.1f}")
        z.append(z_row)
        text.append(text_row)
    return {"agg": agg, "z": z, "text": text,
            "industries": list(agg["產業"]), "metrics": METRICS,
            "coverage": coverage, "definitions": DEFINITIONS, "totals": totals}


def _coverage_note(coverage: dict, totals: dict) -> str:
    parts = []
    if coverage["cache_total"] is not None:
        idx = coverage.get("cache_index_count") or 0
        excl = coverage.get("cache_total_excl_index")
        caliber = (f"（含指數 {idx} 檔；不含指數 {excl} 檔，"
                   "與品質中心口徑一致）" if idx and excl is not None else "")
        parts.append(f"成分 {coverage['constituents_total']}／快取 {coverage['cache_total']} 檔"
                     f"{caliber}（{coverage['coverage_ratio_pct']}%）")
    else:
        parts.append(f"成分 {coverage['constituents_total']} 檔（快取總數未提供，無法對帳）")
    if coverage["exclusions"]:
        parts.append("排除 " + "、".join(
            f"{k} {v}" for k, v in coverage["exclusions"].items()))
    if coverage["unexplained_gap"]:
        parts.append(f"未對帳差額 {coverage['unexplained_gap']} 檔（請查上游篩選）")
    if coverage["unclassified_total"]:
        r = coverage["unclassified_reasons"]
        parts.append(f"未分類 {coverage['unclassified_total']} 檔"
                     f"（名錄缺漏 {r['名錄缺漏']}、產業別空白 {r['產業別空白']}，仍計入成分）")
    parts.append(f"強勢 {totals['strong_total']} 檔、趨勢交集 {totals['intersection_total']} 檔"
                 f"（差 {totals['strong_not_intersection_total']} 檔為強勢但60日未轉正）")
    return "；".join(parts)


def industry_rotation_summary(agg: pd.DataFrame, top_n: int = 3) -> dict:
    """產業輪動讀法：平均趨勢強度指數最高／最低產業（狀態描述）。

    「未分類」不是產業，不列入強弱讀法（除非只有它）；成分少於
    SMALL_SAMPLE_N 檔者標註代表性低，避免小樣本平均被當產業訊號。
    """
    if agg is None or agg.empty or "平均趨勢強度指數" not in agg.columns:
        return {"strong": [], "weak": []}
    pool = agg[agg["產業"] != "未分類"] if (agg["產業"] != "未分類").any() else agg
    ordered = pool.sort_values("平均趨勢強度指數", ascending=False, na_position="last")

    def fmt(r):
        score = r["平均趨勢強度指數"]
        score_txt = "缺項" if pd.isna(score) else f"{score:.1f}"
        mom = r.get("平均60日漲幅")
        mom_txt = "缺項" if mom is None or pd.isna(mom) else f"{mom:+.1f}%"
        n = int(r["成分股"])
        text = (f"{r['產業']}（平均趨勢強度指數 {score_txt}、"
                f"強勢 {int(r['強勢檔數'])}/{n} 檔")
        if "趨勢交集檔數" in agg.columns and pd.notna(r.get("趨勢交集檔數")):
            text += f"、趨勢交集 {int(r['趨勢交集檔數'])}/{n} 檔"
        text += f"、平均60日漲幅 {mom_txt}"
        if n < SMALL_SAMPLE_N:
            text += f"、成分僅{n}檔代表性低"
        return text + "）"

    return {"strong": [fmt(r) for _, r in ordered.head(top_n).iterrows()],
            "weak": [fmt(r) for _, r in ordered.tail(top_n).iloc[::-1].iterrows()]}
