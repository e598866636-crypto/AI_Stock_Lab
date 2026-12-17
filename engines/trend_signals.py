# -*- coding: utf-8 -*-
"""趨勢訊號標記（原創實作，概念對應常見趨勢交易看盤工具的 B/S 箭頭）。

設計原則（依 TQAI 因子研究證據）：
- 只用中期趨勢因子（trend_score、站上季線、均線排列），不用已被證明
  負預測力的 MACD 擴張/量增突破當觸發。
- B 標記：trend_score 由下往上穿越 70 且收盤站上季線（趨勢轉強確認）。
- S 標記：trend_score 由上往下穿越 45 或跌破季線且分數 <45（趨勢轉弱）。
- 連續多個同向標記代表趨勢延續；單一標記可能是雜訊。
- 這是狀態標記、不是買賣建議；震盪盤（區間上下 20%）容易反覆觸發，
  適合波段觀察、不適合當沖短線。
"""
from __future__ import annotations

import pandas as pd


def compute_trend_markers(df: pd.DataFrame) -> pd.DataFrame:
    """回傳含 marker 欄位（'B'/'S'/''）的副本；需要 trend_score 與 sma_60。"""
    out = df.copy()
    out["marker"] = ""
    if "trend_score" not in out.columns or len(out) < 2:
        return out
    score = out["trend_score"]
    prev = score.shift(1)
    above60 = out["close"] > out["sma_60"] if "sma_60" in out.columns else pd.Series(True, index=out.index)
    buy = (prev < 70) & (score >= 70) & above60
    sell = ((prev >= 45) & (score < 45)) | ((~above60) & (score < 45) & (prev >= 45))
    out.loc[buy, "marker"] = "B"
    out.loc[sell, "marker"] = "S"
    return out


def classify_strength(df: pd.DataFrame) -> str:
    """依最新 trend_score 與季線位置分類強勢/弱勢/中性（狀態描述）。"""
    if df is None or df.empty or "trend_score" not in df.columns:
        return "資料不足"
    last = df.iloc[-1]
    score = float(last["trend_score"])
    above60 = True
    if "sma_60" in df.columns and pd.notna(last.get("sma_60")):
        above60 = float(last["close"]) > float(last["sma_60"])
    if score >= 70 and above60:
        return "強勢"
    if score < 45 or not above60:
        return "弱勢"
    return "中性"
