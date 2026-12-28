"""research/factor_ic.py — 因子 IC 定期檢查（v2.9.26；v2.9.76 非重疊＋多重檢定）

用法：python -m research.factor_ic [data/tqai.db]
逐日橫截面 Spearman rank IC，報告 ai_score 與組成因子對未來 5/20 日報酬。
⚠️ 樣本內、多因子同時檢視；v2.9.76 起同時報告非重疊樣本 IC 與
Bonferroni/Benjamini-Hochberg 校正後顯著性標示，仍不代表可交易。
"""
import sqlite3
import sys

import numpy as np
import pandas as pd

FACTORS = ["ai_score", "trend_score", "bull_score", "bear_score", "risk_score",
           "momentum_score"]


def daily_ic_series(panel: pd.DataFrame, factor: str, horizon: int,
                    non_overlapping: bool = False) -> pd.Series:
    """逐日橫截面 rank IC 序列。non_overlapping=True 時每 horizon 個
    交易日取一日，避免未來報酬窗口重疊造成的自相關膨脹。"""
    col = f"fwd{horizon}"
    d = panel.dropna(subset=[factor, col])
    dates = sorted(d["date"].unique())
    if non_overlapping and horizon > 1:
        dates = dates[::horizon]
    ics = {}
    for dt in dates:
        x = d[d["date"] == dt]
        if x[factor].nunique() > 1 and len(x) >= 5:
            ics[dt] = x[factor].corr(x[col], method="spearman")
    return pd.Series(ics, dtype=float).dropna()


def daily_rank_ic(panel: pd.DataFrame, factor: str, horizon: int,
                  non_overlapping: bool = False) -> float:
    ics = daily_ic_series(panel, factor, horizon, non_overlapping)
    return float(ics.mean()) if len(ics) else float("nan")


def ic_significance(ics: pd.Series) -> dict:
    """IC 均值 t 檢定（常態近似）；非重疊樣本下較可信。"""
    n = len(ics)
    if n < 3 or ics.std(ddof=1) == 0:
        return {"n_days": n, "mean_ic": float(ics.mean()) if n else float("nan"),
                "t_stat": float("nan"), "p_value": float("nan")}
    import math
    t = float(ics.mean() / (ics.std(ddof=1) / math.sqrt(n)))
    # 雙尾常態近似 p 值（避免 scipy 依賴）
    p = math.erfc(abs(t) / math.sqrt(2))
    return {"n_days": n, "mean_ic": float(ics.mean()), "t_stat": t, "p_value": p}


def multiple_testing_labels(p_values: dict, alpha: float = 0.05) -> dict:
    """Bonferroni 與 BH-FDR 校正標示。輸入 {名稱: p}，回傳每項
    raw/bonferroni/bh 是否顯著；p 為 nan 者一律不顯著。"""
    items = [(k, v) for k, v in p_values.items()
             if v is not None and not (isinstance(v, float) and np.isnan(v))]
    m = len(items)
    out = {k: {"p_value": v, "raw_significant": False,
               "bonferroni_significant": False, "bh_significant": False}
           for k, v in p_values.items()}
    if m == 0:
        return out
    for k, v in items:
        out[k]["raw_significant"] = bool(v < alpha)
        out[k]["bonferroni_significant"] = bool(v < alpha / m)
    ranked = sorted(items, key=lambda kv: kv[1])
    bh_cut = 0
    for rank, (k, v) in enumerate(ranked, start=1):
        if v <= alpha * rank / m:
            bh_cut = rank
    for rank, (k, v) in enumerate(ranked, start=1):
        out[k]["bh_significant"] = bool(rank <= bh_cut)
    return out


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
    db_path = sys.argv[1] if len(sys.argv) > 1 else __import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH
    panel = build_panel(db_path)
    print(f"觀測 {len(panel)}，股票 {panel['ticker'].nunique()} 檔")
    print("IC 為逐日橫截面 Spearman；NO=非重疊樣本（每 horizon 日取一日）")
    print(f"{'factor':16s} {'IC5':>7s} {'IC5_NO':>7s} {'IC20':>7s} {'IC20_NO':>8s}")
    pvals = {}
    for f in FACTORS:
        if f in panel.columns:
            print(f"{f:16s} {daily_rank_ic(panel, f, 5):7.3f} "
                  f"{daily_rank_ic(panel, f, 5, True):7.3f} "
                  f"{daily_rank_ic(panel, f, 20):7.3f} "
                  f"{daily_rank_ic(panel, f, 20, True):8.3f}")
            for h in (5, 20):
                sig = ic_significance(daily_ic_series(panel, f, h, True))
                pvals[f"{f}_h{h}_nonoverlap"] = sig["p_value"]
    labels = multiple_testing_labels(pvals)
    print(f"多重檢定（{len(pvals)} 項，非重疊 IC，alpha=0.05）：")
    for k, v in labels.items():
        print(f"  {k:28s} p={v['p_value']:.4f} raw={v['raw_significant']} "
              f"bonferroni={v['bonferroni_significant']} bh_fdr={v['bh_significant']}")
    print("⚠️ 樣本內檢視；校正後仍顯著不代表樣本外有效或扣除成本後可交易。")


if __name__ == "__main__":
    main()
