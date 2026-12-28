"""engines/streak_core.py — 法人連續買賣超共用核心（v2.9.69 雙軌收斂第一步）。

分工（口徑明示，避免同名混淆）：
- streak_stats（籌碼中心・法人連續買賣超頁籤）：上市＋上櫃、40 交易日回補、
  普通股白名單排除 ETF/權證，分母恆等。
- chip_flow_engine（籌碼中心・連續動能頁籤）：僅上市（TWSE T86 快照），另含
  融資融券/借券連續增減與籌碼評分（實驗）。
兩者「連續天數」定義共用本模組：從最新一日往回數，同方向
（正=買超、負=賣超）連續天數，遇反方向或零即中斷。
同日同檔上市股票在兩頁的天數/累計必須一致（一致性測試鎖定）。

v2.9.70 顯示口徑：對外天數一律正數，方向另以 direction 欄明示
（買超/賣超/零方向），賣超不再以負天數呈現（負號易被誤讀為
「-5 日」）。signed_streak() 保留有號天數供內部計算與相容；
directional_streak() 為對外格式（正天數＋方向），streak_stats
的 compute_streaks() 採此口徑，排序/篩選以天數絕對值運作、
新舊（正/負天數）列皆相容。
"""
LOGIC_VERSION = 81  # v2.9.81 雙軌收斂第二步：統一 actor 列

DIRECTION_BUY = "買超"
DIRECTION_SELL = "賣超"
DIRECTION_FLAT = "零方向"


def signed_streak(values) -> tuple[int, float]:
    """values 由舊到新（股）。回傳 (有號天數, 累計股數)：
    正天數=連續買超、負天數=連續賣超、0=最新日為零或無資料。
    內部計算/相容用；對外顯示請用 directional_streak()。"""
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


def directional_streak(values) -> tuple[int, str, float]:
    """對外格式：回傳 (正天數, direction, 累計股數)。

    direction 為「買超」/「賣超」/「零方向」；天數恆 >= 0，
    賣超天數為正數（方向由 direction 欄表達），累計股數維持
    有號（賣超為負），供金額/張數方向判讀。"""
    days, cum = signed_streak(values)
    direction = (DIRECTION_BUY if days > 0
                 else DIRECTION_SELL if days < 0 else DIRECTION_FLAT)
    return abs(days), direction, cum


def streak_dict(values) -> dict:
    """chip_flow 格式：direction(buy/sell/flat)/days(正數)/cumulative_shares，
    另附 direction_zh（買超/賣超/零方向）供中文顯示。"""
    days, direction_zh, cum = directional_streak(values)
    direction = {"買超": "buy", "賣超": "sell"}.get(direction_zh, "flat")
    return {"direction": direction, "direction_zh": direction_zh,
            "days": days, "cumulative_shares": int(cum)}


def actor_streak_row(values) -> dict:
    """統一法人列（v2.9.81）：chip_flow 與 streak_stats 共用同一計算。

    回傳正天數+方向、有號天數、連續累計/當日/近5日累計（張）。
    兩引擎差異僅剩涵蓋範圍（僅上市 vs 上市+上櫃），計算不再雙軌。
    """
    vals = [float(v or 0) for v in (values or [])]
    streak, direction, cum = directional_streak(vals)
    signed = streak if direction == DIRECTION_BUY else -streak
    cum5 = vals[-5:]
    return {"streak": streak, "direction": direction, "signed_streak": signed,
            "cum_lots": round(cum / 1000, 1),
            "today_lots": round(vals[-1] / 1000, 1) if vals else 0.0,
            "cum5_lots": round(sum(cum5) / 1000, 1), "cum5_days": len(cum5)}
