# -*- coding: utf-8 -*-
"""盤後籌碼快報（v2.9.56 新增、v2.9.58 驗證防呆，原創實作）。

以 TWSE / TPEx / TAIFEX 官方公開資料計算：指數、台指期與期現價差、
三大法人現貨金額與期貨淨部位、散戶指標、PC ratio、類股資金占比。
抓不到的項目列入 missing 標示缺項，不編造、不抄襲任何期貨商快報。
歷史累積存入 DB 表 chip_daily_history（date + JSON payload）。
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import sqlite3
from datetime import date, timedelta

import requests

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0"}
SECTOR_GROUPS = {
    "半導體": ["半導體業"],
    "電子零組件": ["電子零組件業"],
    "電腦及週邊": ["電腦及週邊設備業"],
    "通信網路及光電": ["通信網路業", "光電業"],
    "金融保險": ["金融保險業"],
    "航運與運輸": ["航運業", "運輸業"],
}


def _num(text) -> float:
    try:
        return float(str(text).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _get(session, url, params=None, timeout=20):
    sess = session or requests
    resp = sess.get(url, params=params, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    return resp


# ---------- 純解析函式（可單元測試） ----------
def parse_bfi82u(payload: dict, expected_date: str | None = None) -> dict:
    """三大法人買賣金額（元）→ 億。官方可能事後修正，以抓取當下值為準。

    v2.9.58 防呆：驗證 stat/日期/欄位名，依欄位名取買賣差額，
    且買賣金額量級須合理（單日法人買進不可能達數兆），
    避免累計口徑或錯欄位被當單日顯示（雲端曾出現外資 -5,970 億）。
    """
    if payload.get("stat") not in (None, "OK"):
        raise ValueError(f"BFI82U stat={payload.get('stat')}")
    if expected_date and payload.get("date") not in (None, expected_date):
        raise ValueError(f"BFI82U date {payload.get('date')} != {expected_date}")
    fields = payload.get("fields") or ["單位名稱", "買進金額", "賣出金額", "買賣差額"]
    try:
        i_buy, i_sell, i_diff = (fields.index("買進金額"), fields.index("賣出金額"),
                                 fields.index("買賣差額"))
    except ValueError as exc:
        raise ValueError(f"BFI82U fields unexpected: {fields}") from exc
    out = {"foreign": None, "trust": None, "dealer": None, "total": None}
    dealer = 0.0
    for row in payload.get("data", []):
        buy, sell = _num(row[i_buy]), _num(row[i_sell])
        if max(buy, sell) > 2e12:  # 單日單一法人買賣逾 2 兆必為累計口徑
            raise ValueError("BFI82U amount out of single-day range (cumulative?)")
        name, diff = str(row[0]), _num(row[i_diff]) / 1e8
        if abs(_num(row[i_diff]) - (buy - sell)) > 1e6:
            raise ValueError("BFI82U diff != buy-sell")
        if name.startswith("自營商"):
            dealer += diff
        elif name == "投信":
            out["trust"] = round(diff, 2)
        elif name.startswith("外資及陸資(不含"):
            out["foreign"] = round(diff, 2)
        elif name == "合計":
            out["total"] = round(diff, 2)
    if dealer:
        out["dealer"] = round(dealer, 2)
    parts = [out[k] for k in ("foreign", "trust", "dealer")]
    if out["total"] is not None and all(v is not None for v in parts):
        if abs(sum(parts) - out["total"]) > 0.5:
            raise ValueError("BFI82U parts do not sum to total")
    return out


def parse_mi_turnover(payload: dict) -> float | None:
    """MI_INDEX type=MS 大盤統計「總計(1~15)」成交金額（元）→ 億。"""
    for table in payload.get("tables", []):
        for row in table.get("data", []):
            if str(row[0]).strip().startswith("總計"):
                return round(_num(row[1]) / 1e8, 2)
    return None


def parse_mi_index(payload: dict) -> dict:
    """MI_INDEX 價格指數表 → 加權/電子/金融收盤與漲跌%。"""
    want = {"發行量加權股價指數": "taiex", "電子工業類指數": "electronics",
            "金融保險類指數": "financial"}
    out = {}
    for table in payload.get("tables", []):
        for row in table.get("data", []):
            key = want.get(str(row[0]).strip())
            if key:
                out[key] = {"close": _num(row[1]), "pct": _num(row[4])}
    return out


def parse_fut_contracts_csv(text: str) -> dict:
    """TAIFEX 三大法人期貨未平倉淨額（口）：{身份別: 淨額, 身份別_long/short}。"""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        who = (row.get("身份別") or "").strip()
        who = "外資" if who.startswith("外資") else who
        if who:
            out[who] = int(_num(row.get("多空未平倉口數淨額")))
            out[who + "_long"] = int(_num(row.get("多方未平倉口數")))
            out[who + "_short"] = int(_num(row.get("空方未平倉口數")))
    return out


def parse_fut_daily_csv(text: str, contract: str) -> dict:
    """TAIFEX 期貨每日行情：近月（一般時段、最早到期）收盤與未沖銷。"""
    rows = [r for r in csv.DictReader(io.StringIO(text))
            if (r.get("契約") or "").strip() == contract
            and (r.get("交易時段") or "一般").strip() == "一般"
            and "/" not in (r.get("到期月份(週別)") or "")]
    if not rows:
        return {}
    rows.sort(key=lambda r: (r.get("到期月份(週別)") or "").strip())
    near = rows[0]
    return {"close": _num(near.get("收盤價")), "pct": _num(near.get("漲跌%")),
            "open_interest": int(sum(_num(r.get("未沖銷契約數")) for r in rows)),
            "contract_month": (near.get("到期月份(週別)") or "").strip()}


def parse_opt_pc_ratio(text: str) -> float | None:
    """TXO 所有月份 Put/Call 未平倉比（%），一般時段。"""
    put = call = 0.0
    for row in csv.DictReader(io.StringIO(text)):
        if (row.get("交易時段") or "一般").strip() != "一般":
            continue
        oi = _num(row.get("未沖銷契約數"))
        if (row.get("買賣權") or "").strip() == "賣權":
            put += oi
        elif (row.get("買賣權") or "").strip() == "買權":
            call += oi
    return round(put / call * 100, 2) if call else None


def retail_indicator(total_oi: float, inst_long: float, inst_short: float) -> float | None:
    """散戶指標 =（散戶多單-散戶空單）/全市場未平倉×100%。"""
    if not total_oi:
        return None
    return round(((total_oi - inst_long) - (total_oi - inst_short)) / total_oi * 100, 2)


def sector_shares(trade_rows: list[dict], industry_map: dict) -> list[dict]:
    """上市成交金額依產業分組占比（排除 ETF/無產業別歸其他）。"""
    totals, grand = {}, 0.0
    for r in trade_rows:
        code = str(r.get("code", "")).strip()
        value = _num(r.get("value"))
        if value <= 0:
            continue
        if code not in industry_map:
            continue  # ETF/未分類不計入類股占比分母
        industry = industry_map.get(code, "")
        group = next((g for g, inds in SECTOR_GROUPS.items() if industry in inds), None)
        if group is None:
            group = "傳統產業" if industry and "電子" not in industry else "其他類股"
        totals[group] = totals.get(group, 0.0) + value
        grand += value
    if not grand:
        return []
    order = list(SECTOR_GROUPS) + ["傳統產業", "其他類股"]
    return [{"name": g, "share": round(totals.get(g, 0.0) / grand * 100, 2)}
            for g in order if totals.get(g)]


# ---------- DB 歷史累積 ----------
def _db_path(db_path=None):
    return db_path or os.environ.get("TQAI_DB_PATH") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tqai.db")


def save_chip_history(report: dict, db_path=None) -> None:
    path = _db_path(db_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS chip_daily_history "
                     "(date TEXT PRIMARY KEY, payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT OR REPLACE INTO chip_daily_history(date, payload) VALUES (?, ?)",
                     (report["date"], json.dumps(report, ensure_ascii=False)))


def load_chip_history(days: int = 60, db_path=None) -> list[dict]:
    path = _db_path(db_path)
    if not os.path.exists(path):
        return []
    try:
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS chip_daily_history "
                         "(date TEXT PRIMARY KEY, payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            rows = conn.execute("SELECT payload FROM chip_daily_history ORDER BY date DESC LIMIT ?",
                                (days,)).fetchall()
        return [json.loads(r[0]) for r in reversed(rows)]
    except Exception:
        logger.exception("load_chip_history failed")
        return []


# ---------- 組裝快報 ----------
def _industry_map() -> dict:
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    out = {}
    try:
        with open(seed, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if str(row.get("is_etf")) != "1":
                    out[str(row["code"]).strip()] = (row.get("industry") or "").strip()
    except Exception:
        logger.exception("seed directory read failed")
    return out


def fetch_chip_report(day: date, session=None) -> dict:
    """組裝單日盤後籌碼快報；各區塊獨立 try，失敗列 missing 不編造。"""
    report = {"date": day.isoformat(), "indices": {}, "futures": {}, "inst_cash": {},
              "inst_futures": {}, "retail": {}, "sectors": [], "missing": [],
              "sources": "TWSE/TAIFEX 官方公開資料"}
    ymd, slash = day.strftime("%Y%m%d"), day.strftime("%Y/%m/%d")

    def section(name, fn):
        try:
            fn()
        except Exception:
            logger.exception("chip report section %s failed", name)
            report["missing"].append(name)

    def _indices():
        payload = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                       {"date": ymd, "type": "IND", "response": "json"}).json()
        report["indices"] = parse_mi_index(payload)
        if "taiex" not in report["indices"]:
            raise ValueError("no taiex")

    def _cash():
        payload = _get(session, "https://www.twse.com.tw/rwd/zh/fund/BFI82U",
                       {"dayDate": ymd, "type": "day", "response": "json"}).json()
        report["inst_cash"] = parse_bfi82u(payload, expected_date=ymd)
        if report["inst_cash"].get("foreign") is None:
            raise ValueError("no inst cash")

    def _futures():
        contracts = parse_fut_contracts_csv(_get(
            session, "https://www.taifex.com.tw/cht/3/futContractsDateDown",
            {"queryStartDate": slash, "queryEndDate": slash, "commodityId": "TXF"}).text)
        report["inst_futures"] = {"foreign": contracts.get("外資"),
                                  "trust": contracts.get("投信"),
                                  "dealer": contracts.get("自營商")}
        daily = parse_fut_daily_csv(_get(
            session, "https://www.taifex.com.tw/cht/3/futDataDown",
            {"down_type": "1", "commodity_id": "TX",
             "queryStartDate": slash, "queryEndDate": slash}).text, "TX")
        report["futures"] = daily
        taiex = (report["indices"].get("taiex") or {}).get("close")
        if daily.get("close") and taiex:
            report["futures"]["basis"] = round(daily["close"] - taiex, 2)

    def _retail():
        for key, commodity, contract in (("mtx", "MXF", "MTX"), ("tmf", "TMF", "TMF")):
            contracts = parse_fut_contracts_csv(_get(
                session, "https://www.taifex.com.tw/cht/3/futContractsDateDown",
                {"queryStartDate": slash, "queryEndDate": slash,
                 "commodityId": commodity}).text)
            daily = parse_fut_daily_csv(_get(
                session, "https://www.taifex.com.tw/cht/3/futDataDown",
                {"down_type": "1", "commodity_id": contract,
                 "queryStartDate": slash, "queryEndDate": slash}).text, contract)
            inst_long = sum(contracts.get(f"{w}_long", 0) for w in ("外資", "投信", "自營商"))
            inst_short = sum(contracts.get(f"{w}_short", 0) for w in ("外資", "投信", "自營商"))
            report["retail"][key] = retail_indicator(
                daily.get("open_interest", 0), inst_long, inst_short)

    def _pc():
        report["pc_ratio"] = parse_opt_pc_ratio(_get(
            session, "https://www.taifex.com.tw/cht/3/optDataDown",
            {"down_type": "1", "commodity_id": "TXO",
             "queryStartDate": slash, "queryEndDate": slash}).text)
        if report["pc_ratio"] is None:
            raise ValueError("no pc ratio")

    def _sectors():
        text = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL",
                    {"date": ymd, "response": "json"}).text
        raw = list(csv.DictReader(io.StringIO(text)))
        roc = f"{day.year - 1911}{day.month:02d}{day.day:02d}"
        dates = {str(r.get("日期", "")).strip().strip('"') for r in raw}
        if dates and roc not in dates:
            raise ValueError(f"STOCK_DAY_ALL date {dates} != {roc}")
        rows = [{"code": r.get("證券代號"), "value": r.get("成交金額")} for r in raw]
        # 成交金額以 MI_INDEX 大盤統計官方總計為準，不以個股加總冒充
        ms = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                  {"date": ymd, "type": "MS", "response": "json"}).json()
        report["turnover_yi"] = parse_mi_turnover(ms)
        if report["turnover_yi"] is None:
            report["turnover_yi"] = round(sum(_num(r["value"]) for r in rows) / 1e8, 2)
            report["turnover_note"] = "個股成交金額加總（含 ETF/權證）"
        else:
            report["turnover_note"] = "上市總成交金額（MI_INDEX 總計）"
        report["sectors"] = sector_shares(rows, _industry_map())
        if not report["sectors"]:
            raise ValueError("no sectors")

    for name, fn in (("指數", _indices), ("三大法人現貨", _cash), ("期貨", _futures),
                     ("散戶指標", _retail), ("PC ratio", _pc), ("類股占比", _sectors)):
        section(name, fn)
    # 官方公開下載未提供穩定端點者，誠實標缺項（不以第三方快報數字冒充）
    report["missing"] += ["櫃買指數", "前五大/前十大交易人", "VIX"]
    return report


def latest_chip_report(session=None, lookback: int = 7) -> dict:
    """往回找最近一個有加權指數資料的交易日快報。"""
    cursor = date.today()
    for _ in range(lookback):
        if cursor.weekday() < 5:
            report = fetch_chip_report(cursor, session=session)
            if report["indices"].get("taiex"):
                return report
        cursor -= timedelta(days=1)
    return {"date": date.today().isoformat(), "missing": ["全部（近 7 日無官方資料）"],
            "indices": {}, "sectors": []}
