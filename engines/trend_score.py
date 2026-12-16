"""engines/trend_score.py — 趨勢狀態分數（影子分數，v2.9.26）

依據 2026-12-16 因子 IC 拆解：中期趨勢（站上季線、60 日動能、季線乖離）
是 ai_score 組成中少數兩樣本一致為正的因子；MACD 擴張與量增突破為負 IC。
本分數只用趨勢因子，作為與 ai_score 並行觀察的影子分數，不取代 ai_score、
不產生買賣訊號。權重為先驗設定，未經樣本外驗證，不可當獲利保證。
"""
import numpy as np
import pandas as pd


def add_trend_score(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close = df["close"]
    sma60 = df["sma_60"] if "sma_60" in df.columns else close.rolling(60).mean()
    sma20 = df["sma_20"] if "sma_20" in df.columns else close.rolling(20).mean()
    mom60 = close.pct_change(60) * 100
    bias60 = (close / sma60 - 1) * 100
    score = (
        50
        + np.where(close > sma60, 15, -15)
        + np.where(close > sma20, 5, -5)
        + np.clip(mom60, -30, 30) * 0.5
        + np.clip(bias60, -20, 20) * 0.5
    )
    df["trend_score"] = np.clip(score, 0, 100)
    return df
