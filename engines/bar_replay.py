"""engines/bar_replay.py — Bar Replay 回放訓練（v2.9.96）。

概念吸收自 TradingView Bar Replay 公開功能使用方式，原創實作：
把歷史 K 棒逐根揭露，使用者只能看到游標（含）以前的資料，
練習當下判斷、避免事後諸葛。PIT 紀律：所有統計只用游標以前列，
未來列絕不參與計算（測試驗證截斷不變性）。
df 需含 date/open/high/low/close（volume 選用），依 date 升冪。
"""

LOGIC_VERSION = 96


def clamp_cursor(n: int, cursor: int) -> int:
    if n <= 0:
        return -1
    return max(0, min(int(cursor), n - 1))


def replay_slice(df, cursor: int):
    """回傳游標（含）以前的 df 切片（copy），未來列不揭露。"""
    if df is None or len(df) == 0:
        return df
    c = clamp_cursor(len(df), cursor)
    return df.iloc[:c + 1].copy()


def replay_stats(df, cursor: int) -> dict:
    """游標當下可見統計：收盤、相對回放起點漲跌、區間高低、
    MA20/MA60（只用可見列，不足明示 None）、量能相對 20 日均量。"""
    if df is None or len(df) == 0:
        return {"status": "empty", "note": "無歷史資料，無法回放。"}
    c = clamp_cursor(len(df), cursor)
    vis = df.iloc[:c + 1]
    close = float(vis["close"].iloc[-1])
    start_close = float(vis["close"].iloc[0])

    def _ma(window):
        if len(vis) < window:
            return None
        return round(float(vis["close"].tail(window).mean()), 2)

    vol_ratio = None
    if "volume" in vis.columns and len(vis) >= 20:
        avg_vol = float(vis["volume"].tail(20).mean())
        if avg_vol > 0:
            vol_ratio = round(float(vis["volume"].iloc[-1]) / avg_vol, 2)
    return {
        "status": "ok",
        "cursor": c,
        "total_bars": len(df),
        "visible_bars": c + 1,
        "date": str(vis["date"].iloc[-1])[:10] if "date" in vis.columns else None,
        "close": close,
        "change_from_start_pct": round((close / start_close - 1) * 100, 2)
        if start_close else None,
        "visible_high": float(vis["high"].max()) if "high" in vis.columns else None,
        "visible_low": float(vis["low"].min()) if "low" in vis.columns else None,
        "ma20": _ma(20),
        "ma60": _ma(60),
        "volume_ratio_20d": vol_ratio,
        "is_last": c == len(df) - 1,
        "note": "僅顯示游標以前資料（PIT），未來走勢未揭露；回放為訓練工具，非預測。",
    }
