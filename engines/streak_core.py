"""engines/streak_core.py — 法人連續買賣超共用核心（v2.9.69 雙軌收斂第一步）。

分工（口徑明示，避免同名混淆）：
- streak_stats（法人連續買賣超工作區）：上市＋上櫃、40 交易日回補、
  普通股白名單排除 ETF/權證，分母恆等。
- chip_flow_engine（籌碼分析頁）：僅上市（TWSE T86 快照），另含
  融資融券/借券連續增減與籌碼評分（實驗）。
兩者「連續天數」定義共用本模組 signed_streak()：從最新一日往回數，
同方向（正=買超、負=賣超）連續天數，遇反方向或零即中斷。
同日同檔上市股票在兩頁的天數/累計必須一致（一致性測試鎖定）。
"""
LOGIC_VERSION = 69


def signed_streak(values) -> tuple[int, float]:
    """values 由舊到新（股）。回傳 (有號天數, 累計股數)：
    正天數=連續買超、負天數=連續賣超、0=最新日為零或無資料。"""
    vals = [float(v or 0) for v in (values or [])]
    if not vals or vals[-1] == 0:
        return 0, 0.0
    sign = 1 if vals[-1] > 0 else -1
    days, cum = 0, 0.0
    for v in reversed(vals):
        if v != 0 and (v > 0) == (sign > 0):
            days += sign
            cum += v
        else:
            break
    return days, cum


def streak_dict(values) -> dict:
    """chip_flow 格式：direction/days/cumulative_shares。"""
    days, cum = signed_streak(values)
    direction = "buy" if days > 0 else "sell" if days < 0 else "flat"
    return {"direction": direction, "days": abs(days),
            "cumulative_shares": int(cum)}
