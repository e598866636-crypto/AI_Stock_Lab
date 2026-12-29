# -*- coding: utf-8 -*-
"""儀表板式市場總覽（v2.9.82 吸收 TQAI 儀表板資訊，原創實作）。

儀表板（Space tqai-yi-biao-ban）的漲跌家數、成交金額排行、類股漲跌、
法人買賣超 Top10 在程式端以官方收盤表重新計算，不匯入儀表板 payload
（2026-12-28 實查：該日儀表板此四區塊 payload 為空未呈現）。來源：
TWSE MI_INDEX 每日收盤行情（上市）＋TPEx 上櫃每日收盤行情；法人
Top10 用 TWSE T86＋TPEx 三大法人明細（與法人連續買賣超同一來源）。
宇宙與法人連續買賣超一致：上市/上櫃普通股白名單（種子名錄、非 ETF、
四碼數字、有產業別），排除 ETF/權證/興櫃並明示。任一來源失敗列
missing_reasons 明示缺項，不靜默消失、不以 0 或舊值冒充。
"""
from __future__ import annotations

import csv
import logging
import os
import re
import statistics
from datetime import date, timedelta

import requests

from engines.name_fixes import clean_name

LOGIC_VERSION = 105  # v2.9.85 TPEx 不帶 response 參數（帶了 525）＋歷史寫入 DB
logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.tpex.org.tw/"}
TWSE_MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_DAILY_CLOSE_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
TWSE_SOURCE = "TWSE MI_INDEX 每日收盤行情（上市官方收盤表）"
TPEX_SOURCE = "TPEx 上櫃每日收盤行情（官方收盤表）"
UNIVERSE_CALIBER = ("普通股白名單：上市/上櫃、種子名錄非 ETF、四碼數字代號且有產業別"
                    "（與法人連續買賣超同一宇宙）；排除 ETF（含槓桿/反向）、權證、興櫃")
SECTOR_CALIBER = ("類股＝官方產業分類（種子名錄 industry）逐產業分組，漲跌%為成交金額"
                  "加權平均（另列中位數與漲跌家數）；與儀表板 8 類股資金占比分組、"
                  "券商類股指數口徑不同，跨來源比較須註明分組差異")
INST_CALIBER = ("法人買賣超 Top10：上市 TWSE T86＋上櫃 TPEx 三大法人明細，合計張數"
                "（外資含外資自營商、自營商含自行買賣＋避險），普通股排除 ETF；"
                "與儀表板法人 Top10 同口徑，資料日期以官方明細日為準")
CLOSE_MAX_TWD = 100_000.0
VALUE_MAX_TWD = 2e12  # 單檔單日成交金額量級上限，逾此疑欄位錯位


def _num_or_none(text):
    s = re.sub(r"<[^>]+>", "", str(text if text is not None else ""))
    s = s.replace(",", "").strip().strip('"')
    if s in ("", "--", "-", "—", "除權息", "除息", "除權", "X", "x"):
        return None
    try:
        return float(s.lstrip("+"))
    except ValueError:
        return None


def _parse_date(text):
    s = str(text or "").strip().strip('"')
    m = re.fullmatch(r"(\d{2,4})[/-](\d{1,2})[/-](\d{1,2})", s)
    if m:
        y = int(m.group(1))
        try:
            return date(y + 1911 if y < 1000 else y, int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    if re.fullmatch(r"\d{7}", s):
        try:
            return date(int(s[:3]) + 1911, int(s[3:5]), int(s[5:7]))
        except ValueError:
            return None
    if re.fullmatch(r"\d{8}", s):
        try:
            return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        except ValueError:
            return None
    return None


def directory_map() -> dict:
    """種子名錄 {code: {name, industry, is_etf, market}}。"""
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    out = {}
    try:
        with open(seed, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                code = str(r.get("code") or "").strip()
                if code:
                    out[code] = {"name": clean_name(code, r.get("name") or ""),
                                 "industry": str(r.get("industry") or "").strip(),
                                 "is_etf": str(r.get("is_etf")) == "1",
                                 "market": str(r.get("market") or "").strip()}
    except Exception:
        logger.exception("seed directory read failed")
    return out


def ordinary_universe(directory: dict | None = None) -> set:
    """與 streak_stats.ordinary_codes 同定義（此處以名錄 dict 計算）。"""
    d = directory if directory is not None else directory_map()
    return {c for c, v in d.items()
            if v.get("market") in ("listed", "otc") and not v.get("is_etf")
            and re.fullmatch(r"\d{4}", c) and v.get("industry")}


def _row(code, name, market, close, change, value, directory):
    info = directory.get(code) or {}
    pct = None
    if close is not None and change is not None and close - change > 0:
        pct = round(change / (close - change) * 100, 2)
    return {"code": code, "name": clean_name(code, name or info.get("name") or ""),
            "market": market, "close": close, "change": change, "pct": pct,
            "value_yi": round(value / 1e8, 2) if value is not None else None,
            "industry": info.get("industry") or "未分類"}


def _valid(close, value):
    if close is not None and not (0 < close <= CLOSE_MAX_TWD):
        return False
    if value is not None and not (0 <= value <= VALUE_MAX_TWD):
        return False
    return True


def parse_twse_daily_rows(payload: dict, requested: date,
                          directory: dict | None = None,
                          include_all: bool = False) -> tuple[list, dict]:
    """TWSE MI_INDEX 每日收盤行情表 → 普通股列。欄位以名稱定位，
    漲跌符號欄（漲跌(+/-)）與漲跌價差合併還原有號漲跌。"""
    directory = directory if directory is not None else directory_map()
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "OK", "ok"):
        raise ValueError(f"MI_INDEX stat={payload.get('stat') if isinstance(payload, dict) else type(payload).__name__}")
    actual = _parse_date(payload.get("date"))
    if actual is None or actual > requested or (requested - actual).days > 10:
        raise ValueError(f"MI_INDEX 日期 {payload.get('date')} 與請求日 {requested} 落差不合理")
    table = next((t for t in payload.get("tables") or []
                  if "每日收盤行情" in str(t.get("title") or "")), None)
    if table is None:
        raise ValueError("MI_INDEX 無每日收盤行情表")
    fields = [str(f).strip() for f in table.get("fields") or []]
    for needed in ("證券代號", "收盤價", "成交金額"):
        if needed not in fields:
            raise ValueError(f"MI_INDEX 收盤行情欄位缺 {needed}：{fields}")
    idx = {n: i for i, n in enumerate(fields)}
    universe = ordinary_universe(directory)
    rows, invalid, excluded = [], 0, 0
    invalid_codes = []
    for raw in table.get("data") or []:
        code = str(raw[idx["證券代號"]]).strip().upper()
        if code not in universe and not include_all:
            excluded += 1
            continue
        close = _num_or_none(raw[idx["收盤價"]])
        value = _num_or_none(raw[idx["成交金額"]])
        change = _num_or_none(raw[idx["漲跌價差"]]) if "漲跌價差" in idx else None
        if change is not None and change >= 0 and "漲跌(+/-)" in idx:
            sign = re.sub(r"<[^>]+>", "", str(raw[idx["漲跌(+/-)"]])).strip()
            if sign.startswith(("-", "－")):
                change = -change
        if not _valid(close, value) or close is None:
            invalid += 1
            invalid_codes.append(code)
            continue
        name = raw[idx["證券名稱"]] if "證券名稱" in idx else ""
        r=_row(code, name, "上市", close, change, value, directory)
        for k,f in (("open","開盤價"),("high","最高價"),("low","最低價"),("volume","成交股數")):
            r[k]=_num_or_none(raw[idx[f]]) if f in idx else None
        rows.append(r)
    if invalid > max(len(rows), 0) and invalid:
        raise ValueError(f"MI_INDEX 量級異常列 {invalid} 多於有效列 {len(rows)}，整表拒用")
    if not rows:
        raise ValueError("MI_INDEX 無普通股有效列")
    return rows, {"source": TWSE_SOURCE, "date": actual.isoformat(),
                  "rows": len(rows), "invalid": invalid, "invalid_codes": invalid_codes,
                  "excluded_non_ordinary": excluded}


def parse_tpex_daily_rows(payload: dict, requested: date,
                          directory: dict | None = None,
                          include_all: bool = False) -> tuple[list, dict]:
    """TPEx 上櫃每日收盤行情 JSON → 普通股列（fields 帶尾空白，strip 定位）。"""
    directory = directory if directory is not None else directory_map()
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "ok", "OK"):
        raise ValueError(f"TPEx 收盤表 stat={payload.get('stat') if isinstance(payload, dict) else type(payload).__name__}")
    tables = payload.get("tables") or []
    if not tables:
        raise ValueError("TPEx 收盤表無 tables")
    table = tables[0]
    fields = [str(f).strip() for f in table.get("fields") or []]
    for needed in ("代號", "收盤", "漲跌"):
        if needed not in fields:
            raise ValueError(f"TPEx 收盤表欄位缺 {needed}：{fields}")
    idx = {n: i for i, n in enumerate(fields)}
    payload_date, table_date = _parse_date(payload.get("date")), _parse_date(table.get("date"))
    if payload_date and table_date and payload_date != table_date:
        raise ValueError(f"TPEx 收盤表日期不一致：payload {payload_date} vs table {table_date}")
    actual = payload_date or table_date
    if actual is None or actual > requested or (requested - actual).days > 10:
        raise ValueError(f"TPEx 收盤表日期 {actual} 與請求日 {requested} 落差不合理")
    value_field = next((f for f in fields if f.startswith("成交金額")), None)
    universe = ordinary_universe(directory)
    rows, invalid, excluded = [], 0, 0
    invalid_codes = []
    for raw in table.get("data") or []:
        code = str(raw[idx["代號"]]).strip().upper()
        if code not in universe and not include_all:
            excluded += 1
            continue
        close = _num_or_none(raw[idx["收盤"]])
        change = _num_or_none(raw[idx["漲跌"]])
        if change is not None and str(raw[idx["漲跌"]]).strip().startswith("-"):
            change = -abs(change)
        value = _num_or_none(raw[idx[value_field]]) if value_field else None
        if not _valid(close, value) or close is None:
            invalid += 1
            invalid_codes.append(code)
            continue
        name = raw[idx["名稱"]] if "名稱" in idx else ""
        r=_row(code, name, "上櫃", close, change, value, directory)
        for k,f in (("open","開盤"),("high","最高"),("low","最低"),("volume","成交股數")):
            r[k]=_num_or_none(raw[idx[f]]) if f in idx else None
        rows.append(r)
    if invalid > max(len(rows), 0) and invalid:
        raise ValueError(f"TPEx 收盤表量級異常列 {invalid} 多於有效列 {len(rows)}，整表拒用")
    if not rows:
        raise ValueError("TPEx 收盤表無普通股有效列")
    return rows, {"source": TPEX_SOURCE, "date": actual.isoformat(),
                  "rows": len(rows), "invalid": invalid, "invalid_codes": invalid_codes,
                  "excluded_non_ordinary": excluded}


def breadth_of(rows: list) -> dict:
    """漲跌家數：以有號漲跌價差計；無收盤/無漲跌列入 missing 不冒充平盤。"""
    up = down = flat = missing = near_up = near_down = 0
    for r in rows:
        if r.get("close") is None or r.get("change") is None:
            missing += 1
        elif r["change"] > 0:
            up += 1
        elif r["change"] < 0:
            down += 1
        else:
            flat += 1
        pct = r.get("pct")
        if pct is not None and pct >= 9.5:
            near_up += 1
        elif pct is not None and pct <= -9.5:
            near_down += 1
    return {"up": up, "down": down, "flat": flat, "missing": missing,
            "total": len(rows), "near_limit_up": near_up, "near_limit_down": near_down}


def turnover_top(rows: list, n: int = 10) -> list:
    ranked = sorted((r for r in rows if r.get("value_yi") is not None),
                    key=lambda r: r["value_yi"], reverse=True)[:n]
    return [{"代號": r["code"], "名稱": r["name"], "市場": r["market"],
             "收盤": r["close"] if r["close"] is not None else "缺項",
             "漲跌%": r["pct"] if r["pct"] is not None else "缺項",
             "成交金額(億)": r["value_yi"], "產業": r["industry"]} for r in ranked]


def sector_moves(rows: list) -> list:
    """逐產業漲跌排行：成交金額加權平均漲跌%為主排序，附中位數/家數/占比。"""
    groups: dict[str, list] = {}
    for r in rows:
        if r.get("pct") is not None:
            groups.setdefault(r["industry"], []).append(r)
    total_value = sum(r["value_yi"] or 0 for r in rows)
    out = []
    for industry, members in groups.items():
        value = sum(r["value_yi"] or 0 for r in members)
        weighted = (sum(r["pct"] * (r["value_yi"] or 0) for r in members) / value
                    if value > 0 else statistics.mean(r["pct"] for r in members))
        b = breadth_of(members)
        out.append({"產業": industry, "檔數": len(members),
                    "加權漲跌%": round(weighted, 2),
                    "中位漲跌%": round(statistics.median(r["pct"] for r in members), 2),
                    "上漲": b["up"], "下跌": b["down"],
                    "成交金額(億)": round(value, 2),
                    "成交占比%": round(value / total_value * 100, 2) if total_value else None})
    return sorted(out, key=lambda x: x["加權漲跌%"], reverse=True)


def _institutional_top10_one_day(day: date, session=None, directory: dict | None = None) -> dict:
    """法人合計買賣超 Top10（上市 T86＋上櫃明細，普通股排 ETF）。

    任一市場明細為空標 partial 明示僅另一市場；兩邊皆空回 missing，
    呼叫端必須呈現缺項區塊，不得靜默消失。"""
    from engines.institutional import fetch_institutional_day
    from engines.streak_stats import fetch_tpex_institutional_day
    directory = directory if directory is not None else directory_map()
    universe = ordinary_universe(directory)
    frames, got, missing = [], [], []
    for label, fn in (("上市 T86", fetch_institutional_day),
                      ("上櫃法人明細", fetch_tpex_institutional_day)):
        try:
            df = fn(day, session=session)
        except Exception as exc:  # fetch_* 本身已吞錯回空表，此為保險
            df = None
            missing.append(f"{label}缺項（{type(exc).__name__}）")
        if df is not None and len(df):
            frames.append(df)
            got.append(label)
        elif not any(label in m for m in missing):
            missing.append(f"{label}缺項（官方明細未取得或該日未公布）")
    if not frames:
        return {"date": day.isoformat(), "buy_top": [], "sell_top": [],
                "sources": [], "missing_reasons": missing, "universe": 0}
    import pandas as pd
    df = pd.concat(frames, ignore_index=True)
    df["code"] = df["code"].astype(str).str.strip().str.upper()
    df = df[df["code"].isin(universe)].drop_duplicates("code")
    if "total_net" not in df.columns:
        df["total_net"] = df["foreign_net"] + df["trust_net"] + df["dealer_net"]
    df["total_lots"] = (df["total_net"] / 1000).round(0)

    def _fmt(part):
        return [{"代號": r.code,
                 "名稱": (directory.get(r.code) or {}).get("name") or getattr(r, "name", ""),
                 "市場": "上市" if (directory.get(r.code) or {}).get("market") == "listed" else "上櫃",
                 "外資(張)": int(round(r.foreign_net / 1000)),
                 "投信(張)": int(round(r.trust_net / 1000)),
                 "自營商(張)": int(round(r.dealer_net / 1000)),
                 "合計(張)": int(r.total_lots)} for r in part.itertuples()]
    return {"date": day.isoformat(),
            "buy_top": _fmt(df.nlargest(10, "total_lots")),
            "sell_top": _fmt(df.nsmallest(10, "total_lots")),
            "sources": got, "missing_reasons": missing, "universe": int(len(df))}



def institutional_top10(day: date, session=None, directory: dict | None = None,
                        lookback: int = 7) -> dict:
    """法人 Top10：當日明細缺項時往回找最近可得交易日並標日期（v2.9.83）。

    回傳 requested_date（請求日）與 date（實際明細日）、is_fallback；
    備援日與請求日不同時 missing_reasons 明示，不冒充當日。"""
    from engines.market_calendar import is_trading_day
    cursor, tried = day, []
    for _ in range(max(lookback, 1)):
        if is_trading_day(cursor):
            tried.append(cursor)
            out = _institutional_top10_one_day(cursor, session=session, directory=directory)
            if out.get("buy_top") or out.get("sell_top"):
                out["requested_date"] = day.isoformat()
                out["is_fallback"] = cursor != day
                if cursor != day:
                    out["missing_reasons"] = list(out.get("missing_reasons") or []) + [
                        f"法人明細 {day.isoformat()} 缺項，改呈現最近可得日 {cursor.isoformat()}（非當日）"]
                return out
            last = out
        cursor -= timedelta(days=1)
    last = locals().get("last") or {"date": day.isoformat(), "buy_top": [], "sell_top": [],
                                    "sources": [], "universe": 0, "missing_reasons": []}
    last["requested_date"] = day.isoformat()
    last["date"] = None  # v2.9.84 缺項不回查詢日期冒充明細日
    last["is_fallback"] = False
    last["missing_reasons"] = list(last.get("missing_reasons") or []) + [
        f"法人明細近 {lookback} 日皆缺項（已查 {', '.join(d.isoformat() for d in tried) or '無交易日'}）"]
    return last


def fetch_dashboard_overview(day: date, session=None) -> dict:
    """單日儀表板式總覽：漲跌家數/成交排行/類股漲跌/法人 Top10。

    上市與上櫃實際日期不一致時不合併判讀（combined 欄位為 None 並明示），
    分市場數字仍呈現；任一來源失敗列 missing_reasons。"""
    sess = session or requests
    directory = directory_map()
    per_market, metas, missing = {}, {}, []
    jobs = (("上市", TWSE_SOURCE, TWSE_MI_INDEX_URL,
             {"date": day.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"},
             parse_twse_daily_rows),
            ("上櫃", TPEX_SOURCE, TPEX_DAILY_CLOSE_URL,
             {"date": day.strftime("%Y/%m/%d"), "type": "EW"},  # TPEx 帶 response=json 會 525
             parse_tpex_daily_rows))
    for market, label, url, params, parser in jobs:
        try:
            try:
                resp = sess.get(url, params=params, headers=HEADERS, timeout=30)
            except Exception:
                if market != "上櫃":
                    raise
                resp = sess.get(url, params=params, headers=HEADERS, timeout=30)  # TPEx 不穩重試一次
            if getattr(resp, "raise_for_status", None):
                resp.raise_for_status()
            rows, meta = parser(resp.json(), day, directory)
            per_market[market], metas[market] = rows, meta
        except Exception as exc:
            logger.exception("dashboard overview %s failed", market)
            missing.append(f"{label}缺項（{type(exc).__name__}: {str(exc)[:100]}）")
    dates = {m: metas[m]["date"] for m in metas}
    same_date = len(set(dates.values())) == 1 and len(dates) == 2
    combined_rows = [r for rows in per_market.values() for r in rows] if same_date else []
    # v2.9.83 部分缺項呈現：單一市場可得（或日期不一致）時先呈現可得
    # 市場並標範圍，上櫃/上市缺項分列 missing_reasons，不整卡消失。
    if same_date:
        display_rows, display_scope = combined_rows, "上市+上櫃"
        display_date = next(iter(dates.values()))
    elif per_market:
        pick = "上市" if "上市" in per_market else "上櫃"
        display_rows = per_market[pick]
        other = "上櫃" if pick == "上市" else "上市"
        display_scope = f"僅{pick}（{other}缺項）" if other not in per_market else f"僅{pick}（{other}日期不一致分列）"
        display_date = dates.get(pick)
    else:
        display_rows, display_scope, display_date = [], "缺項", None
    inst = institutional_top10(day, session=session, directory=directory)
    return {
        "requested_date": day.isoformat(),
        "dates": dates,
        "date": next(iter(dates.values())) if same_date else None,
        "same_date": same_date,
        "sources": [metas[m]["source"] for m in metas],
        "metas": metas,
        "missing_reasons": missing + ([] if same_date or not dates else
                                      [f"上市/上櫃實際日期不一致（{dates}），不合併計算漲跌家數/排行/類股"]),
        "universe_caliber": UNIVERSE_CALIBER,
        "sector_caliber": SECTOR_CALIBER,
        "inst_caliber": INST_CALIBER,
        "breadth": {m: breadth_of(rows) for m, rows in per_market.items()},
        "breadth_combined": breadth_of(combined_rows) if same_date else None,
        "breadth_display": breadth_of(display_rows) if display_rows else None,
        "display_scope": display_scope,
        "display_date": display_date,
        "turnover_top": turnover_top(display_rows) if display_rows else [],
        "turnover_total_yi": (round(sum(r["value_yi"] or 0 for r in display_rows), 2)
                              if display_rows else None),
        "sectors": sector_moves(display_rows) if display_rows else [],
        "institutional": inst,
    }


def latest_dashboard_overview(session=None, lookback: int = 7) -> dict:
    """往回找最近一個有官方收盤表的交易日；全缺回明示缺項結構。"""
    from engines.market_calendar import is_trading_day
    cursor = date.today()
    last = None
    for _ in range(lookback):
        if is_trading_day(cursor):
            last = fetch_dashboard_overview(cursor, session=session)
            if last["dates"]:
                save_dashboard_snapshot(last)
                return last
        cursor -= timedelta(days=1)
    return last or {"requested_date": date.today().isoformat(), "dates": {},
                    "date": None, "same_date": False, "sources": [], "metas": {},
                    "missing_reasons": ["近 7 日官方收盤表缺項（未公布或端點失敗）"],
                    "universe_caliber": UNIVERSE_CALIBER, "sector_caliber": SECTOR_CALIBER,
                    "inst_caliber": INST_CALIBER, "breadth": {}, "breadth_combined": None,
                    "turnover_top": [], "turnover_total_yi": None, "sectors": [],
                    "institutional": {"date": None, "buy_top": [], "sell_top": [],
                                      "sources": [], "universe": 0,
                                      "missing_reasons": ["法人明細缺項（官方未取得）"]}}


# ---- v2.9.85 儀表板歷史累積寫入程式 DB ----
def _default_db_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "tqai.db")


def save_dashboard_snapshot(overview: dict, db_path: str | None = None) -> bool:
    """單日總覽快照寫入 dashboard_daily_history（date+JSON）。

    僅在有實際資料日期時寫入；同日覆寫（官方修訂以最新為準）。
    失敗只記 log 回 False，不影響呈現、不編造歷史。"""
    import json as _json
    import sqlite3 as _sq
    day = (overview or {}).get("display_date") or (overview or {}).get("date")
    if not day or not (overview or {}).get("breadth_display"):
        return False
    try:
        conn = _sq.connect(db_path or _default_db_path())
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS dashboard_daily_history "
                         "(date TEXT PRIMARY KEY, payload TEXT)")
            conn.execute("INSERT OR REPLACE INTO dashboard_daily_history(date, payload) "
                         "VALUES (?, ?)", (str(day), _json.dumps(overview, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception:
        logger.exception("dashboard snapshot save failed")
        return False


def load_dashboard_history(db_path: str | None = None, limit: int = 60) -> list:
    """讀回歷史快照（新到舊）；無表/無資料回空清單明示累積中。"""
    import json as _json
    import sqlite3 as _sq
    try:
        conn = _sq.connect(db_path or _default_db_path())
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS dashboard_daily_history "
                         "(date TEXT PRIMARY KEY, payload TEXT)")
            rows = conn.execute("SELECT payload FROM dashboard_daily_history "
                                "ORDER BY date DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
        return [_json.loads(r[0]) for r in rows]
    except Exception:
        logger.exception("dashboard history load failed")
        return []
