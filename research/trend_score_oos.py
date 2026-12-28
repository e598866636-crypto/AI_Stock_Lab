"""research/trend_score_oos.py — trend_score 季度樣本外（OOS）驗證入口（v2.9.61）。

用法：
    python -m research.trend_score_oos [--db data/tqai.db] [--cutoff YYYY-MM-DD]
                                       [--out research/output/trend_score_oos.json]

設計：
- cutoff 之前為樣本內（權重形成期，2026-12-16 因子研究），之後為 OOS，
  只用 OOS 觀測計算逐日橫截面 Spearman rank IC，不回頭調權重。
- 同時報告重疊（每日）與非重疊（每 horizon 個交易日取一日）兩種 IC，
  非重疊為主要判讀，避免重疊報酬高估顯著性。
- 基準（2026-12-16，24 檔樣本內）：ai_score IC5≈0.008、IC20≈0.042；
  trend_score IC20≈0.119（權重看過因子結果後設定，屬樣本內）。
- 判讀門檻見 docs/TREND_SCORE_OOS_VALIDATION.md；IC 小不代表可交易，
  未扣成本、未做多重嘗試校正前不得宣稱獲利優勢。
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

BASELINE = {
    "as_of": "2026-12-16",
    "universe_tickers": 24,
    "ai_score_ic5": 0.008,
    "ai_score_ic20": 0.042,
    "trend_score_ic20_in_sample": 0.119,
}
FACTORS = ["trend_score", "ai_score"]
DEFAULT_CUTOFF = "2026-12-17"  # 因子研究完成日隔日，之後皆為 OOS


def _daily_ics(panel: pd.DataFrame, factor: str, horizon: int) -> pd.Series:
    col = f"fwd{horizon}"
    d = panel.dropna(subset=[factor, col])
    out = {}
    for date, x in d.groupby("date"):
        if x[factor].nunique() > 1 and len(x) >= 5:
            out[date] = x[factor].corr(x[col], method="spearman")
    return pd.Series(out, dtype=float).sort_index()


def ic_summary(panel: pd.DataFrame, factor: str, horizon: int) -> dict:
    """重疊與非重疊 rank IC 摘要；無足夠資料時回 NaN 並標樣本數。"""
    ics = _daily_ics(panel, factor, horizon)
    if ics.empty:
        return {"ic_overlap": float("nan"), "ic_nonoverlap": float("nan"),
                "n_days": 0, "n_days_nonoverlap": 0}
    nonoverlap = ics.iloc[::horizon] if horizon > 1 else ics
    return {
        "ic_overlap": float(np.nanmean(ics)),
        "ic_nonoverlap": float(np.nanmean(nonoverlap)) if len(nonoverlap) else float("nan"),
        "n_days": int(len(ics)),
        "n_days_nonoverlap": int(len(nonoverlap)),
    }


def evaluate_oos(panel: pd.DataFrame, cutoff: str = DEFAULT_CUTOFF) -> dict:
    panel = panel.copy()
    panel["date"] = pd.to_datetime(panel["date"])
    cutoff_ts = pd.Timestamp(cutoff)
    oos = panel[panel["date"] >= cutoff_ts]
    result = {
        "cutoff": cutoff,
        "baseline": BASELINE,
        "panel_rows": int(len(panel)),
        "panel_tickers": int(panel["ticker"].nunique()) if "ticker" in panel else 0,
        "panel_date_min": str(panel["date"].min().date()) if len(panel) else None,
        "panel_date_max": str(panel["date"].max().date()) if len(panel) else None,
        "oos_rows": int(len(oos)),
        "oos_tickers": int(oos["ticker"].nunique()) if "ticker" in oos and len(oos) else 0,
        "oos_date_min": str(oos["date"].min().date()) if len(oos) else None,
        "oos_date_max": str(oos["date"].max().date()) if len(oos) else None,
        "factors": {},
    }
    for factor in FACTORS:
        if factor not in panel.columns:
            continue
        result["factors"][factor] = {
            f"h{h}": ic_summary(oos, factor, h) for h in (5, 20)
        }
    return result


def verdict(result: dict) -> str:
    """依文件門檻給判讀；OOS 天數不足一季（約 60 交易日）只記累積中。"""
    trend = result.get("factors", {}).get("trend_score", {}).get("h20", {})
    n = trend.get("n_days_nonoverlap", 0)
    ic = trend.get("ic_nonoverlap", float("nan"))
    if n < 3 or ic != ic:  # NaN
        return "OOS 樣本不足（非重疊 20 日 IC 觀測 < 3），僅累積、不判讀、不調權重。"
    if ic >= 0.05:
        return "trend_score OOS 非重疊 IC20 ≥ 0.05，弱正向訊號延續；仍未扣成本，不可宣稱可交易。"
    if ic > 0:
        return "trend_score OOS IC20 為正但 < 0.05，證據弱，維持狀態描述定位。"
    return "trend_score OOS IC20 ≤ 0，樣本內結果未延續，應降級或重新檢討權重（不得用 OOS 資料直接 refit 後宣稱驗證）。"


QUARTER_TRADING_DAYS = 60  # 約一季；首次判讀約 2027-03（cutoff 後 60 交易日）


def quarterly_schedule(cutoff: str = DEFAULT_CUTOFF, oos_trading_days: int = 0) -> dict:
    """季度檢查排程狀態（v2.9.71）：樣本不足明示，不提前判讀。"""
    quarters_done = oos_trading_days // QUARTER_TRADING_DAYS
    return {
        "cutoff": cutoff,
        "oos_trading_days": int(oos_trading_days),
        "quarter_trading_days": QUARTER_TRADING_DAYS,
        "quarters_complete": int(quarters_done),
        "days_to_next_quarter": int(QUARTER_TRADING_DAYS - oos_trading_days % QUARTER_TRADING_DAYS),
        "status": ("樣本不足，僅累積" if quarters_done < 1
                   else f"已滿 {quarters_done} 季，可依文件門檻判讀"),
        "entry": "python -m research.trend_score_oos --db data/tqai.db "
                 "--out research/output/trend_score_oos.json",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="trend_score 季度 OOS 驗證")
    parser.add_argument("--db", default=__import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH)
    parser.add_argument("--cutoff", default=DEFAULT_CUTOFF)
    parser.add_argument("--out", default=None, help="JSON 輸出路徑（選填）")
    parser.add_argument("--check-schedule", action="store_true",
                        help="只顯示季度檢查排程狀態（cutoff 後交易日數）")
    args = parser.parse_args(argv)

    sys.path.insert(0, os.getcwd())
    from research.factor_ic import build_panel

    panel = build_panel(args.db)
    if args.check_schedule:
        oos_days = panel.loc[pd.to_datetime(panel["date"]) >= pd.Timestamp(args.cutoff),
                             "date"].nunique() if len(panel) else 0
        sched = quarterly_schedule(args.cutoff, int(oos_days))
        print(f"cutoff {sched['cutoff']}，OOS 交易日 {sched['oos_trading_days']}，"
              f"距下一季檢查 {sched['days_to_next_quarter']} 個交易日；{sched['status']}")
        print(f"執行入口：{sched['entry']}")
        return 0
    result = evaluate_oos(panel, cutoff=args.cutoff)
    result["schedule"] = quarterly_schedule(
        args.cutoff,
        int(panel.loc[pd.to_datetime(panel["date"]) >= pd.Timestamp(args.cutoff),
                      "date"].nunique()) if len(panel) else 0)
    result["verdict"] = verdict(result)
    print(f"資料 {result['panel_date_min']} ~ {result['panel_date_max']}，"
          f"觀測 {result['panel_rows']}，股票 {result['panel_tickers']} 檔")
    print(f"OOS（≥{args.cutoff}）{result['oos_date_min']} ~ {result['oos_date_max']}，"
          f"觀測 {result['oos_rows']}，股票 {result['oos_tickers']} 檔")
    for factor, horizons in result["factors"].items():
        for h, s in horizons.items():
            print(f"{factor:12s} {h:4s} IC(重疊)={s['ic_overlap']:.3f} "
                  f"IC(非重疊)={s['ic_nonoverlap']:.3f} "
                  f"天數={s['n_days']}/{s['n_days_nonoverlap']}")
    print(f"判讀：{result['verdict']}")
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"已寫入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
