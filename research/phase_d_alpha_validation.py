# -*- coding: utf-8 -*-
"""
research/phase_d_alpha_validation.py

✅ Phase D：Alpha Validation（因子驗證）

── 這支程式回答什麼問題 ──
Phase B/C 回答「這個分組之間，未來報酬有沒有系統性差異」，但一個「有
統計顯著差異的分組」離「可以拿來當交易因子」還差一步：差異方向要
單調（不是忽高忽低）、要在不同年份/市場環境下穩定、要在樣本外依然
成立。這支程式把外部文件建議的四個驗證步驟做成可重複執行的流程：
    D.1 Rank IC       ：因子值的排序，跟未來報酬的排序，相關性多高？
    D.2 Quintile 分析 ：依因子值分5組，報酬是否單調遞增/遞減？
    D.3 Stability     ：拆年份看，方向是否一致，還是每年都不一樣？
    D.4 Out-of-Sample ：切一個時間點，樣本外的關係是否還成立？

── 誠實揭露：這不是「機器學習模型驗證」──
這裡完全不做任何模型擬合（沒有回歸係數、沒有樹模型特徵重要性），只做
最基礎的排序相關與分桶比較——刻意保持簡單，因為本專案目前的事件量級
（Phase A 是 CAUTION 等級）撐不起更複雜方法所需要的樣本數，硬做只會
產生過擬合的假象。「通過 Phase D」只代表「這個因子值得被 Decision
Engine 採用做為一個訊號輸入」，不代表「這個因子單獨拿去做策略會賺錢」。

── 為什麼設計成通用架構，不綁定特定因子 ──
Phase D 的輸入是任何「事件 DataFrame + 一個連續/次序型的 feature 欄位 +
Phase B 算出來的 forward_return_{h}d」，跟事件本身的意義（突破幅度、
連續買超天數、成交量強度……）無關。這是刻意的設計決定：驗證流程
（IC → 分桶 → 單調性 → 穩定性 → 樣本外）是通用的統計骨架，重複開發
只會製造未來難以同步維護的重複程式碼——這跟 Phase C 選擇通用架構的
理由一致。

⚠️ 這支程式需要 Phase B 的產出當輸入（不直接抓價格），本開發沙盒環境
已用合成資料做過自我測試（見 research/test_phase_d_alpha_validation.py），
**尚未在真實 Phase B 輸出上跑過**，請在你自己的環境跑一次。
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.logging_config import get_logger
from research.event_inventory import OUTPUT_DIR
from research.phase_b_forward_return import HORIZONS

logger = get_logger(__name__)

RESULTS_JSON_TEMPLATE = os.path.join(OUTPUT_DIR, "phase_d_{feature_col}_validation.json")

MIN_N_FOR_IC = 20          # 樣本數低於此門檻，Rank IC 不下結論
MIN_N_PER_QUINTILE = 10    # 同上，套用在每個分桶
N_QUANTILES_DEFAULT = 5


def benjamini_hochberg(p_values: dict) -> dict:
    """對一組 p-value 做 Benjamini-Hochberg FDR 校正。

    只接受有限且介於 [0, 1] 的 p 值；None/NaN 不納入測試家族。回傳值保留
    原 key，無有效 p 值者對應 None。此處的家族由呼叫端定義，避免把單一
    feature 的校正誤稱為「所有研究、所有特徵皆已校正」。
    """
    valid = []
    for key, value in p_values.items():
        try:
            pval = float(value)
        except (TypeError, ValueError):
            continue
        if np.isfinite(pval) and 0.0 <= pval <= 1.0:
            valid.append((key, pval))
    adjusted = {key: None for key in p_values}
    if not valid:
        return adjusted
    valid.sort(key=lambda item: item[1])
    m = len(valid)
    running_min = 1.0
    for rank in range(m, 0, -1):
        key, pval = valid[rank - 1]
        qval = min(running_min, pval * m / rank, 1.0)
        adjusted[key] = float(qval)
        running_min = qval
    return adjusted


# ==========================================
# D.1 Rank IC
# ==========================================
def rank_ic(events_with_returns: pd.DataFrame, feature_col: str, horizon: int,
            min_n: int = MIN_N_FOR_IC) -> dict:
    """
    Spearman 等級相關：feature_col 的排序 跟 forward_return_{horizon}d 的排序，
    相關性多高。用 Spearman（而非 Pearson）跟 Phase B 選無母數檢定的理由一致
    ——不假設兩者是線性關係，只看排序是否一致，對極端值也更穩健。

    ⚠️ n < min_n 時不計算，直接回傳 status="insufficient_sample"，因為 IC
    的抽樣誤差在小樣本下可以大到讓正負號本身都不可靠。
    """
    col = f"forward_return_{horizon}d"
    if feature_col not in events_with_returns.columns or col not in events_with_returns.columns:
        return {"status": "unavailable", "n": 0, "min_n": min_n,
                "ic": None, "p_value": None,
                "message": f"缺少因子或報酬欄位：{feature_col}/{col}"}
    if not pd.api.types.is_numeric_dtype(events_with_returns[feature_col]):
        return {"status": "unavailable", "n": 0, "min_n": min_n,
                "ic": None, "p_value": None,
                "message": f"因子欄位不是數值型：{feature_col}"}
    from scipy import stats as scipy_stats

    sub = events_with_returns[[feature_col, col]].dropna()
    if len(sub) < min_n:
        return {"status": "insufficient_sample", "n": int(len(sub)), "min_n": min_n,
                "ic": None, "p_value": None}

    if sub[feature_col].nunique(dropna=True) < 2 or sub[col].nunique(dropna=True) < 2:
        return {"status": "degenerate_feature", "n": int(len(sub)), "min_n": min_n,
                "ic": None, "p_value": None,
                "message": "因子或報酬沒有足夠變異，Spearman IC 無法可靠計算。"}
    rho, p = scipy_stats.spearmanr(sub[feature_col], sub[col])
    if not np.isfinite(rho) or not np.isfinite(p):
        return {"status": "degenerate_feature", "n": int(len(sub)), "min_n": min_n,
                "ic": None, "p_value": None,
                "message": "因子或報酬可能為常數/有效變異不足，Spearman IC 無法可靠計算。"}
    return {
        "status": "ok", "n": int(len(sub)),
        "ic": round(float(rho), 4), "p_value": float(p),
        "p_value_fdr_bh": None,
        "verdict": ("IC 方向：正相關" if rho > 0 else "IC 方向：負相關") if abs(rho) > 1e-9 else "IC 接近 0，無方向性",
    }


# ==========================================
# D.2 Quintile 分析 + 單調性
# ==========================================
def quintile_analysis(events_with_returns: pd.DataFrame, feature_col: str, horizon: int,
                       n_quantiles: int = N_QUANTILES_DEFAULT,
                       min_n_per_bucket: int = MIN_N_PER_QUINTILE) -> dict:
    """
    依 feature_col 的值切成 n_quantiles 桶（等頻分桶），比較每桶的
    forward_return_{horizon}d 平均/中位數，並檢查是否單調遞增/遞減。

    ⚠️ 重複值過多時（例如 feature_col 只有少數幾個離散值），pd.qcut 可能
    切不出 n_quantiles 個桶——這裡用 duplicates="drop" 讓函式不崩潰，但
    誠實回傳「實際分出幾桶」，不假裝湊出了原本要求的桶數。
    """
    col = f"forward_return_{horizon}d"
    if feature_col not in events_with_returns.columns or col not in events_with_returns.columns:
        return {"status": "unavailable", "message": f"缺少因子或報酬欄位：{feature_col}/{col}",
                "n": 0, "buckets": {}, "is_monotonic": None, "monotonicity_spearman": None}
    if not pd.api.types.is_numeric_dtype(events_with_returns[feature_col]):
        return {"status": "unavailable", "message": f"因子欄位不是數值型：{feature_col}",
                "n": 0, "buckets": {}, "is_monotonic": None, "monotonicity_spearman": None}
    sub = events_with_returns[[feature_col, col]].dropna().copy()
    if len(sub) < min_n_per_bucket * 2:
        return {"status": "insufficient_sample", "n": int(len(sub)),
                "buckets": {}, "is_monotonic": None, "monotonicity_spearman": None}

    try:
        sub["_bucket"], bin_edges = pd.qcut(sub[feature_col], q=n_quantiles,
                                             duplicates="drop", retbins=True)
    except ValueError:
        return {"status": "unavailable", "message": "⚠️ feature_col 的值分佈無法切出任何分位桶（可能幾乎是常數）。",
                "buckets": {}, "is_monotonic": None, "monotonicity_spearman": None}

    n_actual_buckets = sub["_bucket"].nunique()
    bucket_order = sorted(sub["_bucket"].cat.categories, key=lambda iv: iv.left)

    buckets = {}
    bucket_means = []
    for i, interval in enumerate(bucket_order):
        bucket_sub = sub[sub["_bucket"] == interval]
        if len(bucket_sub) < min_n_per_bucket:
            buckets[f"Q{i + 1}"] = {"n": int(len(bucket_sub)), "range": str(interval),
                                     "status": "insufficient_sample", "mean": None, "median": None}
            continue
        mean_val = round(float(bucket_sub[col].mean()), 3)
        buckets[f"Q{i + 1}"] = {
            "n": int(len(bucket_sub)), "range": str(interval), "status": "ok",
            "mean": mean_val, "median": round(float(bucket_sub[col].median()), 3),
        }
        bucket_means.append((i, mean_val))

    is_monotonic, mono_rho = None, None
    if len(bucket_means) >= 3:
        from scipy import stats as scipy_stats
        idx_vals = [b[0] for b in bucket_means]
        mean_vals = [b[1] for b in bucket_means]
        mono_rho, _ = scipy_stats.spearmanr(idx_vals, mean_vals)
        mono_rho = round(float(mono_rho), 4)
        # ⚠️ 「單調」在這裡定義成寬鬆版本：分桶均值的排序 跟 分桶編號的排序
        # 高度一致（|spearman| >= 0.8），而不是要求每一步都嚴格遞增/遞減
        # ——事件研究的分桶均值本來就有雜訊，嚴格單調的定義在小樣本下幾乎
        # 不可能達成，會把「大致單調、只有一步例外」的合理因子也判定失敗。
        is_monotonic = bool(abs(mono_rho) >= 0.8)

    return {
        "status": "ok", "n": int(len(sub)),
        "n_quantiles_requested": n_quantiles, "n_quantiles_actual": int(n_actual_buckets),
        "buckets": buckets, "is_monotonic": is_monotonic, "monotonicity_spearman": mono_rho,
    }


# ==========================================
# D.3 Stability（拆年份）
# ==========================================
def stability_by_period(events_with_returns: pd.DataFrame, feature_col: str, horizon: int,
                         date_col: str = "event_date", min_n_per_period: int = MIN_N_FOR_IC) -> dict:
    """
    依 date_col 的年份拆組，各自算一次 Rank IC，檢查方向（正/負）是否
    每年一致。「穩定」在這裡的定義很保守：每個有足夠樣本的年份，IC 正負
    號都跟整體一致，才算穩定；只要有一年反向，就誠實標記為不穩定，不用
    「多數年份一致」這種較寬鬆但容易掩蓋問題的標準。
    """
    sub = events_with_returns.copy()
    sub["_year"] = pd.to_datetime(sub[date_col], errors="coerce").dt.year
    sub = sub.dropna(subset=["_year"])

    overall = rank_ic(sub, feature_col, horizon, min_n=min_n_per_period)
    if overall["status"] != "ok":
        return {"status": "insufficient_sample", "overall": overall, "by_year": {}, "is_stable": None}

    overall_sign = overall["ic"] > 0
    by_year = {}
    signs = []
    for year in sorted(sub["_year"].unique()):
        year_sub = sub[sub["_year"] == year]
        year_ic = rank_ic(year_sub, feature_col, horizon, min_n=min_n_per_period)
        by_year[str(int(year))] = year_ic
        if year_ic["status"] == "ok":
            signs.append(year_ic["ic"] > 0)

    is_stable = bool(len(signs) >= 2 and all(s == overall_sign for s in signs))
    n_years_with_enough_data = len(signs)

    return {
        "status": "ok", "overall": overall, "by_year": by_year,
        "n_years_with_enough_data": n_years_with_enough_data,
        "is_stable": is_stable if n_years_with_enough_data >= 2 else None,
        "note": (None if n_years_with_enough_data >= 2 else
                 f"⚠️ 只有 {n_years_with_enough_data} 個年份樣本數足夠，無法判斷跨年穩定性，"
                 f"不要把 is_stable=None 誤讀成「已驗證穩定」。"),
    }


# ==========================================
# D.4 Out-of-Sample
# ==========================================
def out_of_sample_check(events_with_returns: pd.DataFrame, feature_col: str, horizon: int,
                         split_date: str, date_col: str = "event_date",
                         min_n: int = MIN_N_FOR_IC) -> dict:
    """時間順序樣本外檢查，並 purge 標籤跨越切分點的訓練事件。

    舊版僅按 event_date 切分，導致切分點前的事件，其 forward return 標籤
    仍可能使用 split_date 之後的價格，這是典型的 label leakage。新 Phase B
    會寫出 label_end_date_{h}d；若舊 CSV 沒有此欄，使用 2*horizon 個曆日的
    保守緩衝，並明確揭露這是近似 purging 而非交易所交易日曆精確 purging。
    """
    if date_col not in events_with_returns.columns:
        return {"status": "unavailable", "message": f"缺少日期欄位：{date_col}",
                "direction_consistent": None}
    ret_col = f"forward_return_{horizon}d"
    if feature_col not in events_with_returns.columns or ret_col not in events_with_returns.columns:
        return {"status": "unavailable", "message": f"缺少因子或前瞻報酬欄位：{feature_col}/{ret_col}",
                "direction_consistent": None}
    try:
        split_ts = pd.to_datetime(split_date, errors="raise")
    except Exception:
        return {"status": "unavailable", "message": f"切分日期無法解析：{split_date!r}",
                "direction_consistent": None}

    sub = events_with_returns.copy()
    sub["_date"] = pd.to_datetime(sub[date_col], errors="coerce")
    sub = sub.dropna(subset=["_date"])
    pre_split = sub["_date"] < split_ts
    post_split = sub["_date"] >= split_ts
    label_end_col = f"label_end_date_{horizon}d"
    fallback_cutoff = split_ts - pd.Timedelta(days=max(2 * int(horizon), 1))
    purge_rule = "label_end_date"

    if label_end_col in sub.columns:
        sub["_label_end"] = pd.to_datetime(sub[label_end_col], errors="coerce")
        has_label_end = sub["_label_end"].notna()
        train_eligible = (pre_split & has_label_end & (sub["_label_end"] < split_ts))
        # 舊資料可能只在部分事件列有終點日期；無終點日期者只在距切分點
        # 至少 2*h 個曆日以上時才保留，否則 purge，寧可降低樣本數也不偷看。
        train_eligible |= (pre_split & ~has_label_end & (sub["_date"] < fallback_cutoff))
        purge_rule = "label_end_date_with_2x_horizon_calendar_fallback"
        train_candidate_n = int((pre_split & sub[ret_col].notna()).sum())
        max_train_label_end = sub.loc[train_eligible, "_label_end"].max()
        max_train_label_end = max_train_label_end.isoformat() if pd.notna(max_train_label_end) else None
    else:
        train_eligible = pre_split & (sub["_date"] < fallback_cutoff)
        purge_rule = "fallback_2x_horizon_calendar_days_no_label_end_column"
        train_candidate_n = int((pre_split & sub[ret_col].notna()).sum())
        max_train_label_end = None

    in_sample = sub[train_eligible & sub[ret_col].notna()].copy()
    out_sample = sub[post_split & sub[ret_col].notna()].copy()
    n_train_purged = max(0, train_candidate_n - len(in_sample))

    in_ic = rank_ic(in_sample, feature_col, horizon, min_n=min_n)
    out_ic = rank_ic(out_sample, feature_col, horizon, min_n=min_n)

    consistent = None
    if in_ic["status"] == "ok" and out_ic["status"] == "ok":
        consistent = bool((in_ic["ic"] > 0) == (out_ic["ic"] > 0))

    return {
        "status": "ok" if in_ic.get("status") == "ok" and out_ic.get("status") == "ok" else "insufficient_sample",
        "split_date": split_ts.strftime("%Y-%m-%d"),
        "in_sample": in_ic, "out_of_sample": out_ic,
        "direction_consistent": consistent,
        "purge_rule": purge_rule,
        "n_train_candidates_before_purge": train_candidate_n,
        "n_train_purged": n_train_purged,
        "n_train_after_purge": int(len(in_sample)),
        "n_test": int(len(out_sample)),
        "max_train_label_end_date": max_train_label_end,
        "note": ("樣本內標籤已依終點日期 purge；這仍是單次時間切分，不是完整 rolling walk-forward。"
                 if label_end_col in sub.columns else
                 "舊 CSV 無標籤終點日期，使用 2×horizon 曆日緩衝近似 purge；建議重新跑 Phase B 產生 label_end_date 欄位。")
                + (" 樣本數不足，不能判斷方向一致性。" if consistent is None else ""),
    }


# ==========================================
# Orchestration
# ==========================================
def run_alpha_validation(events_with_returns: pd.DataFrame, feature_col: str, hypothesis: str,
                          horizons: tuple = HORIZONS, split_date: str = None,
                          date_col: str = "event_date") -> dict:
    """
    跑完整個 Phase D 流程：對每個 horizon 各自算 Rank IC + Quintile + Stability，
    並在提供 split_date 時額外跑 Out-of-Sample 檢查。

    ⚠️ 刻意不輸出單一「這個因子合格/不合格」的布林結論——D.1~D.4 的結果
    可能互相矛盾（例如 IC 顯著但不單調），由使用者根據四項證據自行判斷，
    這裡只負責把四項證據都跑出來、誠實呈現，不做二元判定的「代替決策」。
    """
    if feature_col not in events_with_returns.columns:
        return {"status": "unavailable", "message": f"⚠️ 找不到欄位「{feature_col}」。"}
    if not pd.api.types.is_numeric_dtype(events_with_returns[feature_col]):
        return {"status": "unavailable",
                "message": f"⚠️「{feature_col}」不是數值型欄位，Rank IC / Quintile 分析需要連續或次序型的因子值。"}
    if events_with_returns.empty:
        return {"status": "unavailable", "message": "⚠️ 輸入的事件是空的，無法做 Phase D 研究。"}
    if date_col not in events_with_returns.columns:
        return {"status": "unavailable", "message": f"⚠️ 缺少日期欄位「{date_col}」，無法分析跨年穩定性或樣本外切分。"}

    by_horizon = {}
    raw_p_values = {}
    for h in horizons:
        horizon_key = f"{h}d"
        ic_result = rank_ic(events_with_returns, feature_col, h)
        by_horizon[horizon_key] = {
            "rank_ic": ic_result,
            "quintile_analysis": quintile_analysis(events_with_returns, feature_col, h),
            "stability_by_year": stability_by_period(events_with_returns, feature_col, h, date_col),
        }
        raw_p_values[horizon_key] = ic_result.get("p_value")
        if split_date:
            by_horizon[horizon_key]["out_of_sample"] = out_of_sample_check(
                events_with_returns, feature_col, h, split_date, date_col)

    adjusted = benjamini_hochberg(raw_p_values)
    for horizon_key, q_value in adjusted.items():
        by_horizon[horizon_key]["rank_ic"]["p_value_fdr_bh"] = q_value
        by_horizon[horizon_key]["rank_ic"]["fdr_family_size"] = sum(v is not None for v in raw_p_values.values())
        by_horizon[horizon_key]["rank_ic"]["fdr_method"] = "Benjamini-Hochberg"

    return {
        "status": "ok", "feature_col": feature_col, "hypothesis": hypothesis,
        "total_events": int(len(events_with_returns)), "by_horizon": by_horizon,
        "multiple_testing": {
            "method": "Benjamini-Hochberg FDR",
            "family_size": sum(v is not None for v in raw_p_values.values()),
            "scope": "僅本次單一 feature 的各 horizons；不同 feature/多次研究仍需在整個研究家族層級校正。",
        },
        "limitations": [
            "事件可能集中於同一股票且前瞻報酬區間重疊，傳統 Spearman p-value 未校正群聚/自相關，可能偏樂觀。",
            "單次 split 不是完整 Walk-Forward，也不能證明上線交易後仍有效。",
            "不要只根據 p-value 判定可交易性；還需檢查樣本量、單調性、跨期穩定性、交易成本與執行限制。",
        ],
    }


def print_summary(summary: dict):
    if summary.get("status") != "ok":
        print(summary.get("message", "⚠️ Phase D 執行失敗。"))
        return
    print(f"\n=== Phase D：因子驗證 — {summary['feature_col']} ===")
    print(f"假說：{summary['hypothesis']}")
    print(f"事件總數：{summary['total_events']}")
    multiple_testing = summary.get("multiple_testing", {})
    if multiple_testing:
        print(f"多重比較：{multiple_testing.get('method')}，本次有效測試家族大小="
              f"{multiple_testing.get('family_size')}；範圍：{multiple_testing.get('scope')}")
    for limitation in summary.get("limitations", []):
        print(f"⚠️ 研究限制：{limitation}")

    for h_label, block in summary["by_horizon"].items():
        print(f"\n--- Horizon {h_label} ---")
        ic = block["rank_ic"]
        if ic["status"] == "ok":
            print(f"  Rank IC = {ic['ic']} (p={ic['p_value']}, FDR q={ic.get('p_value_fdr_bh')}, n={ic['n']}) → {ic['verdict']}")
        else:
            print(f"  Rank IC：樣本不足（n={ic['n']} < {ic['min_n']}）")

        q = block["quintile_analysis"]
        if q["status"] == "ok":
            print(f"  Quintile（實際{q['n_quantiles_actual']}桶）：is_monotonic={q['is_monotonic']} "
                  f"(spearman={q['monotonicity_spearman']})")
            for bucket_name, bstats in q["buckets"].items():
                if bstats["status"] == "ok":
                    print(f"    {bucket_name} {bstats['range']}: mean={bstats['mean']}%, n={bstats['n']}")
        else:
            print(f"  Quintile 分析：{q.get('status')}")

        s = block["stability_by_year"]
        if s["status"] == "ok":
            print(f"  跨年穩定性：is_stable={s['is_stable']}"
                  + (f"（{s['note']}）" if s.get("note") else ""))

        if "out_of_sample" in block:
            oos = block["out_of_sample"]
            print(f"  樣本外一致性：direction_consistent={oos['direction_consistent']}；"
                  f"訓練資料 purge={oos.get('n_train_purged', 0)} 筆，規則={oos.get('purge_rule', 'N/A')}"
                  + (f"（{oos['note']}）" if oos.get("note") else ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase D：Alpha Validation（需先有 Phase B 輸出的 CSV）")
    parser.add_argument("--events-with-returns-csv", required=True,
                         help="Phase B 產出的 phase_b_{dimension}_events_with_returns.csv 路徑")
    parser.add_argument("--feature-col", required=True, help="要驗證的連續/次序型因子欄位名稱")
    parser.add_argument("--hypothesis", required=True, help="這次因子驗證要回答的假說文字")
    parser.add_argument("--split-date", default=None, help="Out-of-Sample 切分日期（YYYY-MM-DD），不給則略過 D.4")
    args = parser.parse_args()

    events_df = pd.read_csv(args.events_with_returns_csv, dtype={"ticker": str})
    result = run_alpha_validation(events_df, args.feature_col, args.hypothesis,
                                   split_date=args.split_date)
    print_summary(result)

    if result.get("status") == "ok":
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        with open(RESULTS_JSON_TEMPLATE.format(feature_col=args.feature_col), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
