# -*- coding: utf-8 -*-
"""三大法人買賣超（TWSE T86 官方公開資料，原創實作）。

功能對應常見台股看盤工具的法人子圖：外資/投信/自營商每日買賣超（股）。
只抓上市；上櫃需 TPEx 來源，未接前回空表並由 UI 標示，不捏造。
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pandas as pd
import requests

logger = logging.getLogger(__name__)
T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86"


def _num(text) -> float:
    try:
        return float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def fetch_institutional_day(day: date, session=None) -> pd.DataFrame:
    """單日全上市三大法人買賣超；假日/無資料回空表。"""
    sess = session or requests
    try:
        resp = sess.get(
            T86_URL,
            params={"date": day.strftime("%Y%m%d"), "selectType": "ALLBUT0999", "response": "json"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        payload = resp.json()
    except Exception:
        logger.exception("T86 fetch failed for %s", day)
        return pd.DataFrame()
    if payload.get("stat") != "OK" or not payload.get("data"):
        return pd.DataFrame()
    fields = payload.get("fields", [])
    idx = {name: i for i, name in enumerate(fields)}

    def col(row, *names):
        for name in names:
            if name in idx:
                return _num(row[idx[name]])
        return 0.0

    rows = []
    for row in payload["data"]:
        rows.append({
            "date": day.isoformat(),
            "code": str(row[0]).strip(),
            "foreign_net": col(row, "外陸資買賣超股數(不含外資自營商)") + col(row, "外資自營商買賣超股數"),
            "trust_net": col(row, "投信買賣超股數"),
            "dealer_net": col(row, "自營商買賣超股數"),
        })
    return pd.DataFrame(rows)


def fetch_institutional_history(code: str, days: int = 60, session=None) -> pd.DataFrame:
    """往回抓最近 days 個交易日的單檔法人買賣超（逐日請求，失敗跳過）。"""
    frames, cursor, attempts = [], date.today(), 0
    while len(frames) < days and attempts < days * 2 + 14:
        attempts += 1
        if cursor.weekday() < 5:
            day_df = fetch_institutional_day(cursor, session=session)
            if not day_df.empty:
                hit = day_df[day_df["code"] == str(code)]
                if not hit.empty:
                    frames.append(hit)
        cursor -= timedelta(days=1)
    if not frames:
        return pd.DataFrame(columns=["date", "code", "foreign_net", "trust_net", "dealer_net"])
    out = pd.concat(frames).sort_values("date").reset_index(drop=True)
    out["date"] = pd.to_datetime(out["date"])
    return out
