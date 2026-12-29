"""集保股權分散歷史變化（v2.9.71，純函數）。

TDCC 開放資料只給最新一週快照，歷史由本系統逐週累積
（shareholding_snapshot_history）。本模組計算大戶比例變化：
只有單一快照時明示「僅單快照、不能看變化」，不編造變化值。
"""
import pandas as pd

LOGIC_VERSION = 105


def summarize_change(history: pd.DataFrame) -> dict:
    """單檔歷史（date, large_holder_pct）→ 最新水準與變化摘要。"""
    if history is None or len(history) == 0:
        return {"status": "empty", "snapshots": 0,
                "message": "尚無集保快照，先同步資料。"}
    df = history.dropna(subset=["large_holder_pct"]).sort_values("date")
    if df.empty:
        return {"status": "empty", "snapshots": 0,
                "message": "集保快照無有效大戶比例。"}
    latest = df.iloc[-1]
    out = {"status": "ok", "snapshots": int(len(df)),
           "latest_date": str(latest["date"])[:10],
           "latest_pct": float(latest["large_holder_pct"]),
           "change_prev_pp": None, "prev_date": None,
           "change_4snap_pp": None, "change_4snap_date": None}
    if len(df) == 1:
        out["message"] = (f"僅單一快照（{out['latest_date']}），只能看水準、"
                          "不能看變化；逐週同步後自動累積。")
        return out
    prev = df.iloc[-2]
    out["prev_date"] = str(prev["date"])[:10]
    out["change_prev_pp"] = round(out["latest_pct"] - float(prev["large_holder_pct"]), 2)
    if len(df) >= 5:
        base = df.iloc[-5]
        out["change_4snap_date"] = str(base["date"])[:10]
        out["change_4snap_pp"] = round(out["latest_pct"] - float(base["large_holder_pct"]), 2)
    out["message"] = (f"共 {len(df)} 個快照（{str(df.iloc[0]['date'])[:10]}～"
                      f"{out['latest_date']}），變化為百分點（pp）。")
    return out


def top_with_change(snapshots: pd.DataFrame, top_n: int = 20) -> pd.DataFrame:
    """全市場快照（date, code, large_holder_pct, ...）→ 最新期 Top 與前期變化。

    單一日期時變化欄為 None 並由呼叫端明示；不以 0 冒充無變化。
    """
    if snapshots is None or snapshots.empty:
        return pd.DataFrame()
    dates = sorted(snapshots["date"].astype(str).str[:10].unique())
    latest_date = dates[-1]
    latest = snapshots[snapshots["date"].astype(str).str[:10] == latest_date].copy()
    latest["變化pp"] = None
    latest["前期日期"] = None
    if len(dates) >= 2:
        prev_date = dates[-2]
        prev = snapshots[snapshots["date"].astype(str).str[:10] == prev_date]
        prev_map = dict(zip(prev["code"].astype(str), prev["large_holder_pct"]))
        latest["變化pp"] = latest.apply(
            lambda r: round(float(r["large_holder_pct"]) - float(prev_map[str(r["code"])]), 2)
            if str(r["code"]) in prev_map and pd.notna(prev_map[str(r["code"])]) else None,
            axis=1)
        latest["前期日期"] = prev_date
    return latest.sort_values("large_holder_pct", ascending=False).head(top_n)


def tier_concentration(tiers) -> dict:
    """級距表（占集保庫存數比例%）→ 集中度深化（v2.10.3）。

    HHI（比例平方和）、前三大級距累計、散戶級距（1-5級）合計；
    級距缺列/比例缺值明示，不以 0 冒充。
    """
    if tiers is None or len(tiers) == 0:
        return {"status": "empty", "message": "無級距資料，集中度不可算。"}
    pct_col = next((c for c in tiers.columns
                    if "占集保" in str(c) and "比例" in str(c)), None)
    if pct_col is None:
        return {"status": "empty", "message": "級距表缺比例欄，集中度不可算。"}
    pct = pd.to_numeric(
        tiers[pct_col].astype(str).str.replace("%", "", regex=False)
        .str.replace(",", "", regex=False), errors="coerce")
    # v2.10.5：雲端舊快取/舊 session 報告比例欄可能全空白，但股數欄
    # 完整；以股數/級距股數總和推算占比（口徑明示），不再整卡消失。
    derived = False
    if pct.notna().sum() == 0 and "股數" in tiers.columns:
        shares_n = pd.to_numeric(
            tiers["股數"].astype(str).str.replace(",", "", regex=False),
            errors="coerce")
        total = shares_n[shares_n > 0].sum()
        if total > 0:
            pct = shares_n / total * 100.0
            derived = True
    pct = pct.dropna()
    pct = pct[(pct >= 0) & (pct <= 100)]
    if pct.empty:
        return {"status": "empty", "message": "級距比例全缺值，集中度不可算。"}
    shares = pct / 100.0
    top3 = float(pct.nlargest(3).sum())
    retail = None
    lv = None
    if "持股分級" in tiers.columns:
        lv = pd.to_numeric(tiers["持股分級"], errors="coerce")
    elif "級距" in tiers.columns:
        # 舊報告 tiers 只留級距標籤（如「1-999股」），以列序對應
        # TDCC 1..15 級（引擎依持股分級排序輸出）。
        lv = pd.Series(range(1, len(tiers) + 1), index=tiers.index,
                       dtype=float)
    if lv is not None:
        m = lv.between(1, 5)
        if m.any():
            _all_pct = pd.to_numeric(
                tiers[pct_col].astype(str).str.replace("%", "", regex=False)
                .str.replace(",", "", regex=False), errors="coerce")
            if _all_pct.notna().sum() == 0 and derived:
                _sh = pd.to_numeric(
                    tiers["股數"].astype(str).str.replace(",", "", regex=False),
                    errors="coerce")
                _all_pct = _sh / _sh[_sh > 0].sum() * 100.0
            retail = round(float(_all_pct.loc[m].fillna(0).sum()), 2)
    return {"status": "ok", "tiers_n": int(len(pct)),
            "hhi": round(float((shares ** 2).sum()), 4),
            "top3_tier_pct": round(top3, 2),
            "retail_tier_pct": retail,
            "message": ("占比由股數推算（比例欄空白）；" if derived else "") + "HHI 為級距占比平方和（0-1，越高越集中於少數級距）；"
                       "散戶級距=1-5級合計。集保帳戶口徑，非實質受益人。"}


def days_to_cover(short_balance_lots, avg_daily_volume_lots):
    """借券/融券回補天數 = 餘額 / 日均量（張）；缺值回 None 不編造。"""
    try:
        bal = float(short_balance_lots); avg = float(avg_daily_volume_lots)
    except (TypeError, ValueError):
        return None
    if bal < 0 or avg <= 0:
        return None
    return round(bal / avg, 2)
