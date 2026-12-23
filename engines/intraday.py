# -*- coding: utf-8 -*-
"""盤中當日變化：TWSE MIS 官方即時行情（原創實作）。

來源：臺灣證券交易所 MIS（https://mis.twse.com.tw/stock/index?lang=zhHant）
公開端點 getStockInfo.jsp，2026-12-21 盤中驗證可回傳加權/櫃買/類股
指數與個股報價（含成交時間）。MIS 為交易所公開行情，可能有數秒至
數十秒延遲；本模組一律標示資料時間與來源，抓不到就回空、不編造。
請求節流：單次批次查詢、UI 層快取 60 秒，避免高頻打官方端點。
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

MIS_URL = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
MIS_HOME = "https://mis.twse.com.tw/stock/index.jsp"
SOURCE_LABEL = "TWSE MIS 官方即時行情（可能延遲數秒至數十秒）"

# 類股指數代號（MIS，2026-12-21 實測回傳名稱對照）
SECTOR_INDICES = [
    ("t24", "半導體"), ("t28", "電子零組件"), ("t25", "電腦及週邊"),
    ("t27", "通信網路"), ("t26", "光電"), ("t30", "資訊服務"),
    ("t31", "其他電子"), ("t13", "電子工業"), ("t17", "金融保險"),
    ("t05", "電機機械"), ("t15", "航運"), ("t14", "建材營造"),
    ("t03", "塑膠"), ("t21", "化學"), ("t22", "生技醫療"),
    ("t10", "鋼鐵"), ("t12", "汽車"), ("t23", "油電燃氣"),
]


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_msg(m: dict) -> dict | None:
    """解析 MIS msgArray 單筆；無成交價（z='-'）時用昨收並標記未成交。"""
    if not m or not m.get("c"):
        return None
    prev = _f(m.get("y"))
    last = _f(m.get("z"))
    if last is None and isinstance(m.get("trade"), dict):
        last = _f(m["trade"].get("z"))  # z="-" 時用最近一筆成交價
    traded = last is not None
    price = last if traded else prev
    if price is None or not prev:
        return None
    return {
        "code": m["c"], "name": m.get("n") or m["c"],
        "price": price, "prev_close": prev,
        "change": round(price - prev, 2),
        "change_pct": round((price / prev - 1) * 100, 2),
        "open": _f(m.get("o")), "high": _f(m.get("h")), "low": _f(m.get("l")),
        "volume_lots": int(float(m["v"])) if _f(m.get("v")) is not None else None,
        "date": m.get("d"), "time": m.get("t"), "traded": traded,
    }


def fetch_quotes(channels: list[str], timeout: int = 15) -> list[dict]:
    """批次抓 MIS 報價。channels 如 ['tse_t00.tw','tse_2330.tw','otc_1591.tw']。"""
    if not channels:
        return []
    try:
        import requests
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0 (TQAI research tool)"})
        r = s.get(MIS_URL, params={"ex_ch": "|".join(channels), "json": "1", "delay": "0"},
                  timeout=timeout)
        r.raise_for_status()
        out = [parse_msg(m) for m in r.json().get("msgArray", [])]
        return [q for q in out if q]
    except Exception as e:
        logger.warning("MIS intraday fetch failed: %s", e)
        return []


def fetch_intraday(codes_with_market: list[tuple[str, str]] | None = None) -> dict:
    """抓盤中總覽：加權/櫃買、類股指數、指定個股。

    codes_with_market: [(代號, 'tse'|'otc'), ...]
    回傳 {indices, sectors, stocks, as_of, source}；失敗欄位為空清單。
    """
    channels = ["tse_t00.tw", "otc_o00.tw"]
    channels += [f"tse_{c}.tw" for c, _ in SECTOR_INDICES]
    stock_channels = []
    for code, mkt in (codes_with_market or []):
        ch = f"{'otc' if mkt == 'otc' else 'tse'}_{code}.tw"
        stock_channels.append(ch)
    quotes = fetch_quotes(channels + stock_channels)
    by_code = {q["code"]: q for q in quotes}
    indices = [by_code[c] for c in ("t00", "o00") if c in by_code]
    sectors = []
    for code, label in SECTOR_INDICES:
        if code in by_code:
            q = dict(by_code[code]); q["sector"] = label
            sectors.append(q)
    sectors.sort(key=lambda q: q["change_pct"], reverse=True)
    stocks = [by_code[c] for c, _ in (codes_with_market or []) if c in by_code]
    as_of = None
    if indices:
        d, t = indices[0].get("date"), indices[0].get("time")
        if d and t:
            as_of = f"{d[:4]}-{d[4:6]}-{d[6:]} {t}"
    return {"indices": indices, "sectors": sectors, "stocks": stocks,
            "as_of": as_of, "source": SOURCE_LABEL}


def consecutive_change_pct(rows):
    """rows: [(date_str, close), ...] 新到舊。只在前一列為前一交易日（週一前一交易日為週五）時回單日漲跌%；
    缺日（如指數缺 12/22）回 (None, 缺口天數)，避免把多日漲跌誤標單日。"""
    from datetime import date, timedelta
    if len(rows) < 2 or not rows[1][1]:
        return None, None
    d0 = date.fromisoformat(str(rows[0][0])[:10]); d1 = date.fromisoformat(str(rows[1][0])[:10])
    prev = d0 - timedelta(days=1)
    while prev.weekday() >= 5:
        prev -= timedelta(days=1)
    if d1 != prev:
        return None, (d0 - d1).days
    return (rows[0][1] / rows[1][1] - 1) * 100, 1
