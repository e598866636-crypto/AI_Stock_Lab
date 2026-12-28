# -*- coding: utf-8 -*-
"""台股假日曆（v2.9.62）：expected session 計算跳過假日與週末。

日期依臺灣證券交易所市場開休市公告整理（2026/2027），含農曆春節
僅辦理結算交割日（無交易）與 2026 年兩次颱風臨時休市。臨時休市
（颱風等）無法預先寫入，發生時同步抓不到新列屬正常，狀態面板標示。
每年底須依證交所次年公告更新本表。
"""
from __future__ import annotations

from datetime import date, timedelta

# 平日休市日（週末不逐日列出，is_trading_day 另判）
TWSE_HOLIDAYS: dict[date, str] = {
    # 2026（民國115年）
    date(2026, 1, 1): "中華民國開國紀念日",
    date(2026, 2, 12): "農曆春節前僅辦理結算交割",
    date(2026, 2, 13): "農曆春節前僅辦理結算交割",
    date(2026, 2, 16): "農曆除夕",
    date(2026, 2, 17): "農曆春節",
    date(2026, 2, 18): "農曆春節",
    date(2026, 2, 19): "農曆春節",
    date(2026, 2, 20): "農曆春節補假",
    date(2026, 2, 27): "和平紀念日補假",
    date(2026, 4, 3): "兒童節補假",
    date(2026, 4, 6): "清明節補假",
    date(2026, 5, 1): "勞動節",
    date(2026, 6, 19): "端午節",
    date(2026, 7, 10): "颱風臨時休市",
    date(2026, 9, 25): "中秋節",
    date(2026, 9, 28): "孔子誕辰紀念日（教師節）",
    date(2026, 10, 9): "國慶日補假",
    date(2026, 10, 23): "颱風臨時休市",
    date(2026, 10, 26): "臺灣光復暨金門古寧頭大捷紀念日補假",
    date(2026, 12, 25): "行憲紀念日",
    # 2027（民國116年）
    date(2027, 1, 1): "中華民國開國紀念日",
    date(2027, 2, 2): "農曆春節前僅辦理結算交割",
    date(2027, 2, 3): "農曆春節前僅辦理結算交割",
    date(2027, 2, 4): "農曆春節",
    date(2027, 2, 5): "農曆除夕",
    date(2027, 2, 8): "農曆春節",
    date(2027, 2, 9): "農曆春節補假",
    date(2027, 2, 10): "農曆春節補假",
    date(2027, 3, 1): "和平紀念日補假",
    date(2027, 4, 5): "兒童節/清明節補假",
    date(2027, 4, 6): "兒童節/清明節補假",
    date(2027, 4, 30): "勞動節補假",
    date(2027, 6, 9): "端午節",
    date(2027, 9, 15): "中秋節",
    date(2027, 9, 28): "孔子誕辰紀念日（教師節）",
    date(2027, 10, 11): "國慶日補假",
    date(2027, 10, 25): "臺灣光復暨金門古寧頭大捷紀念日補假",
    date(2027, 12, 24): "行憲紀念日補假",
    date(2027, 12, 31): "中華民國開國紀念日補假",
}

CALENDAR_YEARS = (2026, 2027)


def is_trading_day(d: date) -> bool:
    """週一至週五且非休市日。表外年份只判週末（假日未知，不假裝知道）。"""
    return d.weekday() < 5 and d not in TWSE_HOLIDAYS


def holiday_name(d: date) -> str | None:
    return TWSE_HOLIDAYS.get(d)


def prev_trading_day(d: date) -> date:
    """d 的前一個交易日（不含 d 本身）。"""
    d = d - timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    """d 的下一個交易日（不含 d 本身）。"""
    d = d + timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def latest_trading_day_on_or_before(d: date) -> date:
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d
