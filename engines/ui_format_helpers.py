"""engines/ui_format_helpers.py — 個股頁純顯示/格式化輔助（v2.9.61 自 app.py 抽離）。

只做格式化與狀態標籤，不抓資料、不算分數，行為與抽離前一致。
"""
import math

EXPERIMENTAL_SCORE_WARNING = (
    "⚠️ 實驗評分（未驗證）：ai_score、動能強度（實驗）（momentum）、Breakout 七層、"
    "CAN SLIM、基本面綜合評估（實驗）五維共五套 100 分評分，彼此重疊、同一技術事實會被多次計分，"
    "權重多為先驗設定，短線預測力經因子 IC 檢驗接近零（見 docs/FACTOR_IC_2026-12-16.md）。"
    "僅供研究對照，不應加總、平均或單獨作為買賣依據；預設判讀請看 trend_score＋證據＋13 條件。"
)


def _is_missing(val) -> bool:
    if val is None:
        return True
    try:
        return math.isnan(float(val))
    except (TypeError, ValueError):
        return True


def format_metric_value(val, suffix="", multiplier=1, decimals=1) -> str:
    """與原 app.py 個股頁 _fmt 行為一致：缺值顯示「資料不足」。"""
    if _is_missing(val):
        return "資料不足"
    return f"{float(val) * multiplier:.{decimals}f}{suffix}"


def format_stars(stars, total=5) -> str:
    """證據星等：★ 實心 + ☆ 空心，超出範圍自動夾限。"""
    try:
        n = int(stars)
    except (TypeError, ValueError):
        n = 0
    n = max(0, min(total, n))
    return "★" * n + "☆" * (total - n)


def trend_state_label(score) -> str:
    """trend_score 狀態標籤（描述用，非買賣訊號）。"""
    if _is_missing(score):
        return "資料不足"
    s = float(score)
    if s >= 70:
        return "強勢（trend_score ≥ 70）"
    if s >= 45:
        return "中性（45 ≤ trend_score < 70）"
    return "弱勢（trend_score < 45）"
