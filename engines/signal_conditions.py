"""engines/signal_conditions.py — 技術條件清單（v2.9.30）

借鏡 Darvish K-Zone 自訂訊號：勾選條件、AND 邏輯、標記在 K 線上。
條件皆為當日可知資訊（因果安全），不回填未來。僅供狀態篩選，
因子研究顯示多數技術條件短期預測力弱，不構成買賣建議。
"""
import pandas as pd


def _s(df, col):
    return df[col] if col in df.columns else pd.Series([float("nan")] * len(df), index=df.index)


CONDITIONS = {
    "站上月線": lambda d: d["close"] > _s(d, "sma_20"),
    "站上季線": lambda d: d["close"] > _s(d, "sma_60"),
    "均線多頭排列": lambda d: (_s(d, "sma_20") > _s(d, "sma_60")) & (_s(d, "sma_60") > _s(d, "sma_120")),
    "突破布林上軌": lambda d: d["close"] > _s(d, "bb_upper"),
    "KD黃金交叉": lambda d: (_s(d, "k_9") > _s(d, "d_9")) & (_s(d, "k_9").shift(1) <= _s(d, "d_9").shift(1)),
    "KD超賣": lambda d: _s(d, "k_9") < 20,
    "MACD翻紅": lambda d: (_s(d, "macd_hist") > 0) & (_s(d, "macd_hist").shift(1) <= 0),
    "MACD柱擴張": lambda d: _s(d, "macd_hist") > _s(d, "macd_hist").shift(1),
    "RSI超賣": lambda d: _s(d, "rsi_14") < 30,
    "RSI轉強": lambda d: (_s(d, "rsi_14") > 50) & (_s(d, "rsi_14").shift(1) <= 50),
    "量能放大": lambda d: _s(d, "rvol") > 1.3,
    "OBV多頭": lambda d: _s(d, "obv") > _s(d, "obv_sma"),
    # v2.9.63 去重：ai_score「趨勢狀態分數≥70」與 trend_score≥70 同屬
    # 趨勢分數門檻、重複計列，只留預設判讀的 trend_score（共 13 條件）。
    "trend_score≥70": lambda d: _s(d, "trend_score") >= 70,
}


def evaluate_conditions(df: pd.DataFrame, selected) -> pd.DataFrame:
    """回傳每個條件的布林序列與 AND 合併結果。"""
    out = pd.DataFrame({"date": df["date"]})
    for name in selected:
        if name in CONDITIONS:
            out[name] = CONDITIONS[name](df).fillna(False).astype(bool).values
    cols = [c for c in out.columns if c != "date"]
    out["全部成立"] = out[cols].all(axis=1) if cols else False
    return out


def latest_status(df: pd.DataFrame) -> dict:
    return {name: bool(fn(df).fillna(False).iloc[-1]) if len(df) else False
            for name, fn in CONDITIONS.items()}
