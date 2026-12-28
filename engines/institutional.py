# -*- coding: utf-8 -*-
"""三大法人買賣超（TWSE T86 官方公開資料，原創實作）。

v2.9.60 口徑收斂：本模組是全系統唯一的 T86 解析來源。chip_engine
（個股快照/市場排行）、chip_flow_engine（法人連續買賣超天數）、
streak_stats（法人連續買賣超）一律共用 parse_t86_payload()，確保同日
同檔在各工作區的法人張數一致。統一口徑（T86_CALIBER）：

  外資   ＝ 外陸資買賣超股數(不含外資自營商) ＋ 外資自營商買賣超股數
  投信   ＝ 投信買賣超股數
  自營商 ＝ 自營商買賣超股數（自行買賣＋避險的官方合計欄）
  合計   ＝ 三大法人買賣超股數（官方欄；缺欄時以三者加總）

舊 chip_engine/chip_flow 曾只取「外陸資(不含外資自營商)」與
「自營商(自行買賣)」，與 streak_stats 的外資/自營商數字不一致，
v2.9.60 起廢止該口徑。名稱一律經 engines.name_fixes.clean_name 修正。

只抓上市；上櫃由 streak_stats 的 TPEx 來源補齊。
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pandas as pd
import requests

from engines.name_fixes import clean_name

logger = logging.getLogger(__name__)
T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86"
T86_CALIBER = ("外資＝外陸資(不含外資自營商)＋外資自營商；"
               "自營商＝自營商買賣超股數(自行買賣＋避險)；"
               "合計＝三大法人買賣超股數(官方欄)")
T86_COLUMNS = ["date", "code", "name", "foreign_net", "trust_net",
               "dealer_net", "total_net"]

# 必要欄位（官方現行命名；舊名「外資及陸資…」僅作相容後備）
_FOREIGN_MAIN = ("外陸資買賣超股數(不含外資自營商)",
                 "外資及陸資買賣超股數(不含外資自營商)")
_FOREIGN_DEALER = ("外資自營商買賣超股數",)
_TRUST = ("投信買賣超股數",)
_DEALER_TOTAL = ("自營商買賣超股數",)  # 精確比對，不可誤抓「(自行買賣)」子欄
_TOTAL = ("三大法人買賣超股數",)


def _num(text) -> float:
    try:
        return float(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def parse_t86_payload(payload: dict, day: date) -> pd.DataFrame:
    """解析 T86 JSON payload → 統一欄位 DataFrame（股）。

    stat 非 OK / 無資料回空表；日期不符或必要欄位缺失拋 ValueError
    （呼叫端記錄後視為該日無資料），避免欄位錯位靜默產生假數字。
    三者加總與官方合計欄不一致（容差 2 股）亦拋錯，不硬湊。
    """
    if not isinstance(payload, dict) or payload.get("stat") != "OK" \
            or not payload.get("data"):
        return pd.DataFrame(columns=T86_COLUMNS)
    payload_date = str(payload.get("date") or "").strip()
    if payload_date and payload_date != day.strftime("%Y%m%d"):
        raise ValueError(f"T86 date {payload_date} != {day:%Y%m%d}")
    fields = [str(f).strip() for f in payload.get("fields", [])]
    idx = {name: i for i, name in enumerate(fields)}

    def col_idx(names, required=True):
        for name in names:
            if name in idx:
                return idx[name]
        if required:
            raise ValueError(f"T86 missing field {names}; fields={fields}")
        return None

    i_code = col_idx(("證券代號",))
    i_name = col_idx(("證券名稱",), required=False)
    i_foreign = col_idx(_FOREIGN_MAIN)
    i_foreign_dealer = col_idx(_FOREIGN_DEALER, required=False)
    i_trust = col_idx(_TRUST)
    i_dealer = col_idx(_DEALER_TOTAL)
    i_total = col_idx(_TOTAL, required=False)

    rows = []
    for row in payload["data"]:
        code = str(row[i_code]).strip()
        foreign = _num(row[i_foreign]) + (
            _num(row[i_foreign_dealer]) if i_foreign_dealer is not None else 0.0)
        trust = _num(row[i_trust])
        dealer = _num(row[i_dealer])
        total = _num(row[i_total]) if i_total is not None \
            else foreign + trust + dealer
        if abs((foreign + trust + dealer) - total) > 2:
            raise ValueError(
                f"T86 parts != total for {code}: "
                f"{foreign}+{trust}+{dealer} != {total}")
        rows.append({
            "date": day.isoformat(),
            "code": code,
            "name": clean_name(code, row[i_name] if i_name is not None else ""),
            "foreign_net": foreign,
            "trust_net": trust,
            "dealer_net": dealer,
            "total_net": total,
        })
    return pd.DataFrame(rows, columns=T86_COLUMNS)


def fetch_institutional_day(day: date, session=None) -> pd.DataFrame:
    """單日全上市三大法人買賣超；假日/無資料/欄位異常回空表。"""
    sess = session or requests
    try:
        resp = sess.get(
            T86_URL,
            params={"date": day.strftime("%Y%m%d"),
                    "selectType": "ALLBUT0999", "response": "json"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        payload = resp.json()
        return parse_t86_payload(payload, day)
    except Exception:
        logger.exception("T86 fetch/parse failed for %s", day)
        return pd.DataFrame(columns=T86_COLUMNS)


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
        return pd.DataFrame(columns=T86_COLUMNS)
    out = pd.concat(frames).sort_values("date").reset_index(drop=True)
    out["date"] = pd.to_datetime(out["date"])
    return out
