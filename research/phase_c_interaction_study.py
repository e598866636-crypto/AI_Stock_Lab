# -*- coding: utf-8 -*-
"""
research/phase_c_interaction_study.py

🔀 Phase C：交互作用研究（Interaction Study）

── 這支程式回答什麼問題 ──
Phase B 一次只看一個維度（例如「有沒有量」），但同一份文件裡的
questions 更常是複合的：「有量 *而且* 處於多頭 regime，是不是比只有其中
一個條件更好？」。Phase C 把兩個既有的分組欄位交叉起來看，檢查
「B 維度的效果，在 A 維度的不同水準下是否一致」——這是最貼近「交互作用」
直覺定義的問法：不是統計教科書上嚴謹的雙因子 ANOVA 交互作用項，而是
「simple effects 是否一致」這種較弱、但對於少樣本、非常態的事件研究更
穩健的檢驗方式。

── 為什麼不是不是一支真正的雙因子 ANOVA / 因子設計 ──
標準的雙因子 ANOVA（或其無母數延伸如 Scheirer-Ray-Hare）需要平衡設計、
較大樣本數，且對本專案目前的事件量級（Phase A 是 CAUTION 等級，
100~300 個事件）而言，切成 A×B 交叉的每一格通常樣本數會更小，跑出來的
交互作用項檢定力低到近乎沒有意義。這裡刻意選擇一個更保守、更容易解讀
的替代方案：
    1. 交叉表敘述統計（每一格重用 Phase B 的 _group_stats，同一套算法
       跟報告格式，避免兩邊數字對不上）。
    2. Omnibus 檢定：跨所有格子做一次 Kruskal-Wallis，只回答「這些格子
       之間有沒有系統性差異」，不宣稱哪一組合特別好。
    3. Simple effects：固定 A 的每一個水準，各自對 B 做一次 Phase B 同款
       的無母數檢定——如果 B 在 A=多頭 時顯著、在 A=空頭 時不顯著（或反
       向），這就是交互作用存在的直接證據，不需要正式的交互作用項係數。
這三層合起來能回答「兩個條件加在一起是不是比較好」，但**不能**回答
「交互作用項本身的效果量有多大」這種更精細的問題——如果之後樣本數夠大
（例如全市場篩選而非目前的 watchlist 24檔），值得換成正式的雙因子設計。

── 跟 Phase A/B 的分工，以及為什麼設計成通用架構 ──
Phase C 的輸入是「已經跑過 Phase B compute_forward_returns() 的
events_with_returns DataFrame」（帶有 forward_return_{h}d / win_20d /
mdd_20d 欄位），本檔案完全不管這份 DataFrame 裡的事件是「突破事件」還是
未來可能出現的「法人法人連續買賣超事件」——只要有這幾個 Phase B 產出的欄位，
加上呼叫端指定的兩個分組欄位名稱，就能跑。這是刻意的設計決定：交互作用
研究的統計骨架（交叉表 + omnibus + simple effects）跟事件的實質內容
無關，重複開發只會製造兩份幾乎一樣、之後要同步維護的程式碼。

⚠️ 這支程式需要 Phase B 的產出當輸入（不直接抓價格），本開發沙盒環境
已用合成資料做過自我測試（見 research/test_phase_c_interaction_study.py），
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
from research.phase_b_forward_return import (
    HORIZONS, BONFERRONI_ALPHA, _group_stats, group_forward_return_study,
)

logger = get_logger(__name__)

RESULTS_JSON_TEMPLATE = os.path.join(OUTPUT_DIR, "phase_c_{pair_name}_interaction.json")

MIN_CELL_N_DEFAULT = 20  # 跟 Phase B 的 min_group_n 用同一個保守預設值


# ==========================================
# 第一步：交叉表敘述統計
# ==========================================
def cross_group_stats(events_with_returns: pd.DataFrame, dim_a: str, dim_b: str,
                       horizons: tuple = HORIZONS) -> dict:
    """
    依 (dim_a, dim_b) 交叉分組，每一格重用 Phase B 的 _group_stats()。

    回傳格式：
        {
            "cells": {
                "A=True|B=🟢流動性正常": {..._group_stats 輸出...},
                ...
            },
            "dim_a_values": [...], "dim_b_values": [...],
        }
    """
    df = events_with_returns.copy()
    df = df[df[dim_a].notna() & df[dim_b].notna()]

    a_values = sorted(df[dim_a].unique().tolist(), key=str)
    b_values = sorted(df[dim_b].unique().tolist(), key=str)

    cells = {}
    for a in a_values:
        for b in b_values:
            sub = df[(df[dim_a] == a) & (df[dim_b] == b)]
            if sub.empty:
                continue
            cell_key = f"{dim_a}={a}|{dim_b}={b}"
            cells[cell_key] = _group_stats(sub, horizons)

    return {"cells": cells, "dim_a_values": [str(v) for v in a_values],
            "dim_b_values": [str(v) for v in b_values]}


# ==========================================
# 第二步：Omnibus 檢定（跨所有格子）
# ==========================================
def omnibus_test(events_with_returns: pd.DataFrame, dim_a: str, dim_b: str,
                  horizons: tuple = HORIZONS, min_cell_n: int = MIN_CELL_N_DEFAULT) -> dict:
    """
    把 (dim_a, dim_b) 交叉出的每一格當成一組，跑一次 Kruskal-Wallis，
    只回答「這些格子的 forward return 是否存在系統性差異」，不指出
    哪一格特別好——那是 cross_group_stats() 的敘述統計負責的事，不要
    在檢定這一層又重複下結論。

    ⚠️ 樣本數不足的格子（< min_cell_n）整組排除在這次檢定之外，並在
    verdict 裡誠實列出被排除的格子，而不是悄悄跳過不提。
    """
    from scipy import stats as scipy_stats

    df = events_with_returns.copy()
    df = df[df[dim_a].notna() & df[dim_b].notna()]
    df["_cell"] = df[dim_a].astype(str) + "|" + df[dim_b].astype(str)

    tests = {}
    for h in horizons:
        col = f"forward_return_{h}d"
        cell_values = df["_cell"].unique().tolist()
        samples, kept_cells, excluded_cells = [], [], []
        for cell in cell_values:
            vals = df[df["_cell"] == cell][col].dropna()
            if len(vals) < min_cell_n:
                excluded_cells.append(f"{cell}(n={len(vals)})")
                continue
            samples.append(vals)
            kept_cells.append(cell)

        if len(samples) < 2:
            tests[col] = {
                "test": "kruskal", "statistic": None, "p_value": None, "effect_size": None,
                "verdict": (f"insufficient_sample（達到 min_cell_n={min_cell_n} 的格子不足2組，"
                            f"排除的格子：{excluded_cells}）"),
            }
            continue
        try:
            stat, p = scipy_stats.kruskal(*samples)
            n_total = sum(len(s) for s in samples)
            k = len(samples)
            epsilon_sq = max(0.0, round(float(stat - k + 1) / (n_total - k), 3)) if n_total > k else None
            tests[col] = {
                "test": "kruskal", "statistic": round(float(stat), 3), "p_value": round(float(p), 4),
                "effect_size": {"type": "epsilon_squared", "value": epsilon_sq},
                "n_cells_included": k, "cells_excluded_insufficient_n": excluded_cells,
                "verdict": ("p < Bonferroni門檻，但仍只是初步觀察，不是正式因果結論"
                            if p < BONFERRONI_ALPHA else
                            "p >= Bonferroni門檻，未通過多重比較校正後的顯著性門檻"),
            }
        except Exception:
            logger.exception(f"{dim_a}×{dim_b} / {col} Omnibus Kruskal-Wallis 檢定失敗")
            tests[col] = {"test": "kruskal", "statistic": None, "p_value": None,
                          "effect_size": None, "verdict": "檢定執行失敗"}

    return {"tests": tests, "bonferroni_alpha_9_tests": BONFERRONI_ALPHA}


# ==========================================
# 第三步：Simple Effects（固定 A 的每個水準，各自檢定 B）
# ==========================================
def simple_effects_by_level(events_with_returns: pd.DataFrame, dim_a: str, dim_b: str,
                             hypothesis: str, horizons: tuple = HORIZONS,
                             min_group_n: int = MIN_CELL_N_DEFAULT) -> dict:
    """
    固定 dim_a 的每一個水準，各自對 dim_b 重跑一次 Phase B 的
    group_forward_return_study()。如果同一個 dim_b 的檢定結論（顯著/
    不顯著、效果量方向）在不同 dim_a 水準下不一致，這就是交互作用存在
    的直接證據——用「同一套 Phase B 邏輯分別跑好幾次」取代正式交互作用項，
    可解釋性更高，缺點是沒有單一數字總結交互作用強度（見檔案開頭說明）。
    """
    df = events_with_returns.copy()
    df = df[df[dim_a].notna()]

    a_values = sorted(df[dim_a].unique().tolist(), key=str)
    results = {}
    for a in a_values:
        sub = df[df[dim_a] == a]
        sub_hypothesis = f"{hypothesis}（限定 {dim_a}={a}）"
        results[str(a)] = group_forward_return_study(
            sub, dim_b, sub_hypothesis, horizons=horizons, min_group_n=min_group_n,
        )
    return results


# ==========================================
# Orchestration
# ==========================================
def run_interaction_study(events_with_returns: pd.DataFrame, dim_a: str, dim_b: str,
                           hypothesis: str, horizons: tuple = HORIZONS,
                           min_cell_n: int = MIN_CELL_N_DEFAULT) -> dict:
    """
    跑完整個 Phase C 流程：交叉表統計 → omnibus 檢定 → simple effects。
    輸入是已經跑過 Phase B compute_forward_returns() 的 DataFrame（帶
    forward_return_{h}d / win_20d / mdd_20d 欄位），不在這裡重新抓價格。
    """
    required_cols = [f"forward_return_{h}d" for h in horizons] + ["win_20d", "mdd_20d"]
    missing = [c for c in required_cols if c not in events_with_returns.columns]
    if missing:
        return {"status": "unavailable",
                "message": f"⚠️ 輸入的 DataFrame 缺少 Phase B 產出欄位：{missing}，"
                           f"請先跑過 phase_b_forward_return.compute_forward_returns()。"}
    for col in (dim_a, dim_b):
        if col not in events_with_returns.columns:
            return {"status": "unavailable", "message": f"⚠️ 找不到分組欄位「{col}」。"}

    if events_with_returns.empty:
        return {"status": "unavailable", "message": "⚠️ 輸入的事件是空的，無法做 Phase C 研究。"}

    summary = {
        "hypothesis": hypothesis,
        "dim_a": dim_a, "dim_b": dim_b,
        "cross_group_stats": cross_group_stats(events_with_returns, dim_a, dim_b, horizons),
        "omnibus": omnibus_test(events_with_returns, dim_a, dim_b, horizons, min_cell_n),
        "simple_effects": simple_effects_by_level(events_with_returns, dim_a, dim_b, hypothesis,
                                                   horizons, min_cell_n),
        "total_events": int(len(events_with_returns)),
        "status": "ok",
    }
    return summary


def print_summary(summary: dict):
    if summary.get("status") != "ok":
        print(summary.get("message", "⚠️ Phase C 執行失敗。"))
        return
    print(f"\n=== Phase C：{summary['dim_a']} × {summary['dim_b']} ===")
    print(f"假說：{summary['hypothesis']}")
    print(f"事件總數：{summary['total_events']}")

    print("\n--- 交叉表敘述統計 ---")
    for cell, stats in summary["cross_group_stats"]["cells"].items():
        print(f"  【{cell}】n={stats['n']}，win_rate_20d={stats['win_rate_20d_pct']}%，"
              f"mean_mdd_20d={stats['mean_mdd_20d_pct']}%")

    print("\n--- Omnibus 檢定（跨所有格子）---")
    for col, t in summary["omnibus"]["tests"].items():
        es = t.get("effect_size")
        es_str = f", effect_size={es['type']}={es['value']}" if es else ""
        print(f"  {col}：statistic={t['statistic']}, p={t['p_value']}{es_str} → {t['verdict']}")

    print(f"\n--- Simple Effects（固定 {summary['dim_a']}，各自檢定 {summary['dim_b']}）---")
    for a_value, sub_summary in summary["simple_effects"].items():
        print(f"\n  [{summary['dim_a']}={a_value}]")
        for col, t in sub_summary.get("tests", {}).items():
            print(f"    {col}：p={t.get('p_value')} → {t.get('verdict')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase C：交互作用研究（需先有 Phase B 輸出的 CSV）")
    parser.add_argument("--events-with-returns-csv", required=True,
                         help="Phase B 產出的 phase_b_{dimension}_events_with_returns.csv 路徑")
    parser.add_argument("--dim-a", required=True, help="第一個分組欄位")
    parser.add_argument("--dim-b", required=True, help="第二個分組欄位")
    parser.add_argument("--hypothesis", required=True, help="這次交互作用研究要驗證的假說文字")
    parser.add_argument("--min-cell-n", type=int, default=MIN_CELL_N_DEFAULT)
    args = parser.parse_args()

    events_df = pd.read_csv(args.events_with_returns_csv, dtype={"ticker": str})
    result = run_interaction_study(events_df, args.dim_a, args.dim_b, args.hypothesis,
                                    min_cell_n=args.min_cell_n)
    print_summary(result)

    if result.get("status") == "ok":
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        pair_name = f"{args.dim_a}_x_{args.dim_b}"
        with open(RESULTS_JSON_TEMPLATE.format(pair_name=pair_name), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
