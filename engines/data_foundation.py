"""資料地基儀表（v2.9.81）：集保累積、Yahoo 調整價對帳、OOS 累積。

皆為純函數：只整理既有快照/收盤/日期，不抓網路、不編造缺值。
Yahoo 調整後 OHLC 與官方未調整收盤在除權息日必然不同，對帳只標示
差異與可能原因，不把調整價當錯誤、也不當可成交價。
"""
from datetime import date, timedelta

LOGIC_VERSION = 81

YAHOO_ADJUSTED_LABEL = (
    "個股歷史日K採 Yahoo Finance 調整後 OHLC（除權息調整），"
    "適合一致口徑歷史研究；非交易所原始成交價、非可成交委託價。"
    "與官方未調整收盤對帳時，除權息前後差異屬口徑差異。"
)


def shareholding_accumulation(dates, today=None, count=None) -> dict:
    """集保快照日期清單 → 累積狀態與下一期預期（約每週一期）。"""
    uniq = sorted({str(d)[:10] for d in (dates or []) if d})
    if not uniq:
        return {"snapshots": 0, "status": "尚無快照",
                "message": "尚無集保快照，先至資料管理同步 TDCC 快照。"}
    latest = date.fromisoformat(uniq[-1])
    nxt = latest + timedelta(days=7)
    out = {"snapshots": int(count) if count else len(uniq), "first_date": uniq[0],
           "latest_date": uniq[-1], "next_expected": nxt.isoformat(),
           "can_compare": (int(count) if count else len(uniq)) >= 2}
    if len(uniq) == 1:
        out["status"] = "僅單一快照"
        out["message"] = (f"已累積 1 期（{uniq[0]}），只能看水準；"
                          f"下一期預期約 {nxt.isoformat()}，逐週同步後自動顯示變化。")
    else:
        out["status"] = "累積中"
        out["message"] = (f"已累積 {out['snapshots']} 期（{uniq[0]}～{uniq[-1]}），"
                          f"可看前期變化；下一期預期約 {nxt.isoformat()}。")
    return out


def reconcile_official_close(cached: dict, official: dict,
                             tolerance_pct: float = 0.5) -> dict:
    """快取收盤 vs 官方收盤對帳。輸入皆 {code: close}。

    差異 > tolerance 標列出並註明可能為調整價口徑（除權息），
    不自動改寫任一邊；缺官方或缺快取分列計數。
    """
    cached = {str(k): float(v) for k, v in (cached or {}).items()
              if v is not None and float(v) > 0}
    official = {str(k): float(v) for k, v in (official or {}).items()
                if v is not None and float(v) > 0}
    common = sorted(set(cached) & set(official))
    diffs = []
    for code in common:
        pct = (cached[code] / official[code] - 1) * 100
        if abs(pct) > tolerance_pct:
            diffs.append({"code": code, "cached": cached[code],
                          "official": official[code],
                          "diff_pct": round(pct, 2),
                          "note": "可能為 Yahoo 調整價口徑（除權息），非必然錯誤"})
    return {"compared": len(common), "matched": len(common) - len(diffs),
            "diff_count": len(diffs), "diffs": diffs,
            "cached_only": len(set(cached) - set(official)),
            "official_only": len(set(official) - set(cached)),
            "tolerance_pct": tolerance_pct,
            "label": YAHOO_ADJUSTED_LABEL}


def oos_accumulation(cutoff: str = "2026-12-17", oos_trading_days: int = 0,
                     quarter_trading_days: int = 63) -> dict:
    """趨勢強度指數 OOS 累積儀表：未滿一季不判讀、不調權重。"""
    days = max(0, int(oos_trading_days))
    quarters = days // quarter_trading_days
    return {"cutoff": cutoff, "oos_trading_days": days,
            "quarter_trading_days": quarter_trading_days,
            "quarters_complete": quarters,
            "days_to_next_quarter": quarter_trading_days - days % quarter_trading_days,
            "progress_pct": round(min(100.0, days / quarter_trading_days * 100), 1)
            if quarters == 0 else 100.0,
            "status": ("樣本不足，僅累積（凍結權重）" if quarters < 1
                       else f"已滿 {quarters} 季，可依文件門檻判讀"),
            "entry": "python -m research.trend_score_oos --check-schedule"}
