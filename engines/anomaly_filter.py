# -*- coding: utf-8 -*-
"""共用歷史未調整/異常列偵測（v2.12.0）。

九組本機快取榜統一口徑（先前僅支撐壓力/回撤兩榜排除，其餘榜
母體含異常列、可算檔數互不一致）：近250根調整後收盤出現
(1) 單日 |漲跌| > 11%（台股上限10%，調整後不應出現）；
(2) 前高/收盤 >= 10 倍（回撤 <= -90%，8084 型：距壓力880%、
    深回撤-91% 卻未觸發單日規則，疑減資/分割未回溯）；
(3) 前高/收盤 >= 8 倍且近20日無量或收盤全平（停滯異常）。
命中者排除並計數，代號全列回傳、UI 僅列前20並標示。
"""
LOGIC_VERSION = 126
MAX_DAILY_MOVE_PCT = 11.0
EXTREME_RATIO = 10.0
STALE_RATIO = 8.0


def anomaly_reason(closes, volumes=None):
    """closes/volumes 為由舊至新序列；命中回原因字串，否則 None。"""
    import math
    c = [float(x) for x in closes if x is not None
         and not (isinstance(x, float) and math.isnan(x))]
    if len(c) < 2 or c[-1] <= 0:
        return None
    win = c[-250:]
    if any(x <= 0 for x in win):
        return None  # 價格無效另計，不在此重複歸類
    moves = [abs(win[i] / win[i - 1] - 1) * 100
             for i in range(1, len(win))]
    if moves and max(moves) > MAX_DAILY_MOVE_PCT:
        return "單日漲跌>11%疑似未調整/異常列"
    ratio = max(win) / c[-1]
    if ratio >= EXTREME_RATIO:
        return "近250根前高/收盤>=10倍（回撤<=-90%）疑似未調整/異常列"
    if ratio >= STALE_RATIO:
        flat = len(set(c[-20:])) == 1
        no_vol = False
        if volumes is not None:
            v = [float(x or 0) for x in list(volumes)[-20:]]
            no_vol = bool(v) and sum(v) <= 0
        if flat or no_vol:
            return "前高/收盤>=8倍且近20日無量/平盤疑似停滯異常列"
    return None


def anomaly_tickers_label(tickers, total=None):
    """UI 代號列示：超過20檔標「前20檔」。"""
    tickers = list(tickers or [])
    if not tickers:
        return ""
    total = total if total is not None else len(tickers)
    shown = "、".join(tickers[:20])
    return f"（前20檔：{shown}）" if total > 20 else f"（{shown}）"
