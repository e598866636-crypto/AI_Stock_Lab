# -*- coding: utf-8 -*-
"""籌碼統計天數窗（v2.9.68 新增，純函數）。

把籌碼中心・連續動能頁籤既有逐日序列（法人每日買賣超股數、融資融券／借券餘額）
依 5／10／20 日窗切換累計：法人為窗內買賣超加總，餘額類為窗內
餘額變化（最新餘額 − 窗前餘額）。序列不足窗長時以實際天數計算並
標示實際天數，不補零冒充完整窗。
"""
from __future__ import annotations

import pandas as pd

WINDOW_CHOICES = (5, 10, 20)


def window_sum(values, window: int) -> tuple[float, int]:
    """最近 window 日加總；回傳 (加總, 實際天數)。"""
    vals = [float(v) for v in (values or []) if v is not None]
    used = vals[-window:] if window > 0 else []
    return sum(used), len(used)


def window_balance_change(values, window: int) -> tuple[float | None, int]:
    """餘額窗內變化 = 最新餘額 − window 日前餘額；資料不足回 (None, 實際可算天數)。"""
    vals = [float(v) for v in (values or []) if v is not None]
    if window <= 0 or len(vals) < 2:
        return None, 0
    span = min(window, len(vals) - 1)
    return vals[-1] - vals[-1 - span], span


def _label(code: str, names: dict) -> str:
    name = (names or {}).get(code, "")
    return f"[{code}] {name}" if name else f"[{code}]"


def rank_window_cumulative(streaks: dict, actor: str, window: int,
                           top_n: int = 20, names: dict | None = None) -> dict:
    """法人 window 日累計買賣超排行（買超／賣超各 Top N，單位張）。"""
    buy_rows, sell_rows = [], []
    for code, cats in (streaks or {}).items():
        info = (cats or {}).get(actor) or {}
        series = info.get("daily_net_shares")
        if not series:
            continue
        total, used = window_sum(series, window)
        row = {"標的": _label(code, names or {}), "代碼": code,
               f"{window}日累計張數": round(total / 1000, 1),
               "實際天數": used, "連續天數": info.get("days", 0)}
        if total > 0:
            buy_rows.append(row)
        elif total < 0:
            sell_rows.append(row)
    col = f"{window}日累計張數"
    cols = ["標的", "代碼", col, "實際天數", "連續天數"]
    buy = (pd.DataFrame(buy_rows).sort_values(col, ascending=False)
           .head(top_n).reset_index(drop=True)) if buy_rows else pd.DataFrame(columns=cols)
    sell = (pd.DataFrame(sell_rows).sort_values(col, ascending=True)
            .head(top_n).reset_index(drop=True)) if sell_rows else pd.DataFrame(columns=cols)
    return {"買超前N名": buy, "賣超前N名": sell}


def rank_window_balance(streaks: dict, key: str, window: int,
                        top_n: int = 20, names: dict | None = None) -> dict:
    """餘額類（融資／融券／借券）window 日變化排行（增加／減少各 Top N，單位張）。"""
    up_rows, down_rows = [], []
    for code, cats in (streaks or {}).items():
        info = (cats or {}).get(key) or {}
        series = info.get("daily_balances")
        if not series:
            continue
        change, used = window_balance_change(series, window)
        if change is None or change == 0:
            continue
        row = {"標的": _label(code, names or {}), "代碼": code,
               f"{window}日變化張數": round(change / 1000, 1),
               "實際天數": used, "連續天數": info.get("days", 0)}
        (up_rows if change > 0 else down_rows).append(row)
    col = f"{window}日變化張數"
    cols = ["標的", "代碼", col, "實際天數", "連續天數"]
    up = (pd.DataFrame(up_rows).sort_values(col, ascending=False)
          .head(top_n).reset_index(drop=True)) if up_rows else pd.DataFrame(columns=cols)
    down = (pd.DataFrame(down_rows).sort_values(col, ascending=True)
            .head(top_n).reset_index(drop=True)) if down_rows else pd.DataFrame(columns=cols)
    return {"增加前N名": up, "減少前N名": down}
