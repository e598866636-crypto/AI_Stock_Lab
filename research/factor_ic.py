"""research/factor_ic.py — 因子 IC 定期檢查（v2.9.26）

用法：python -m research.factor_ic [data/tqai.db]
逐日橫截面 Spearman rank IC，報告 ai_score 與組成因子對未來 5/20 日報酬。
⚠️ 樣本內、多因子同時檢視，未做多重嘗試校正；IC 小不代表可交易。
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

FACTORS = ["ai_score", "trend_score", "bull_score", "bear_score", "risk_score",
           "momentum_score"]


def daily_rank_ic(panel: pd.DataFrame, factor: str, horizon: int) -> float:
    col = f"fwd{horizon}"
    d = panel.dropna(subset=[factor, col])
    ics = []
    for _, x in d.groupby("date"):
        if x[factor].nunique() > 1 and len(x) >= 5:
            ics.append(x[factor].corr(x[col], method="spearman"))
    return float(np.nanmean(ics)) if ics else float("nan")


def build_panel(db_path: str) -> pd.DataFrame:
    sys.path.insert(0, "tests/golden")
    from pipeline import run_core_pipeline
    from engines.trend_score import add_trend_score
    conn = sqlite3.connect(db_path)
    tickers = [r[0] for r in conn.execute(
        "SELECT DISTINCT ticker FROM stock_prices WHERE ticker!='^TWII' ORDER BY ticker")]
    rows = []
    for t in tickers:
        df = pd.read_sql(
            "SELECT date,open,high,low,close,volume FROM stock_prices "
            "WHERE ticker=? ORDER BY date", conn, params=(t,))
        out = add_trend_score(run_core_pipeline(df))
        out["ticker"] = t
        for h in (5, 20):
            out[f"fwd{h}"] = out["close"].shift(-h) / out["close"] - 1
        rows.append(out[["date", "ticker", "fwd5", "fwd20"] +
                        [c for c in FACTORS if c in out.columns]])
    return pd.concat(rows, ignore_index=True)


def main():
    db_path = sys.argv[1] if len(sys.argv) > 1 else "data/tqai.db"
    panel = build_panel(db_path)
    print(f"觀測 {len(panel)}，股票 {panel['ticker'].nunique()} 檔")
    print(f"{'factor':16s} {'IC5':>7s} {'IC20':>7s}")
    for f in FACTORS:
        if f in panel.columns:
            print(f"{f:16s} {daily_rank_ic(panel, f, 5):7.3f} "
                  f"{daily_rank_ic(panel, f, 20):7.3f}")


if __name__ == "__main__":
    main()
