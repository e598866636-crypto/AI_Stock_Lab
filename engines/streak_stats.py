# -*- coding: utf-8 -*-
"""連買連賣統計（v2.9.56 新增，原創實作）。

上市 TWSE T86 + 上櫃 TPEx 官方法人明細，排除 ETF，計算外資/投信/
自營商/合計的連續買超、連續賣超天數與累計張數。每日明細累積存入
DB 表 inst_daily_history，快取避免每次重抓全歷史；回補天數有上限。
抓不到的市場/日期標示缺口，不編造。
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from datetime import date, timedelta

import pandas as pd
import requests

from engines.institutional import fetch_institutional_day
from engines.name_fixes import clean_name

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0"}
ACTORS = {"foreign": "外資", "trust": "投信", "dealer": "自營商", "total": "合計"}
MAX_BACKFILL_DAYS = 40


def _num(text) -> float:
    try:
        return float(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _db_path(db_path=None):
    return db_path or os.environ.get("TQAI_DB_PATH") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tqai.db")


def _connect(db_path=None):
    path = _db_path(db_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS inst_daily_history "
                 "(date TEXT, code TEXT, name TEXT, foreign_net REAL, trust_net REAL, "
                 "dealer_net REAL, PRIMARY KEY (date, code))")
    return conn


def fetch_tpex_institutional_day(day: date, session=None) -> pd.DataFrame:
    """上櫃三大法人買賣超（股）；失敗/假日回空表。"""
    sess = session or requests
    try:
        resp = sess.get("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade",
                        params={"date": day.strftime("%Y/%m/%d"), "type": "Daily",
                                "sect": "AL", "response": "json"},
                        headers=HEADERS, timeout=20)
        payload = resp.json()
        rows = []
        for table in payload.get("tables", []):
            fields = table.get("fields", [])
            idx = {n: i for i, n in enumerate(fields)}
            for row in table.get("data", []):
                def col(*names):
                    for n in names:
                        if n in idx:
                            return _num(row[idx[n]])
                    return 0.0
                rows.append({"date": day.isoformat(), "code": str(row[0]).strip(),
                             "foreign_net": col("外資及陸資買賣超股數", "外資買賣超股數"),
                             "trust_net": col("投信買賣超股數"),
                             "dealer_net": col("自營商買賣超股數")})
        return pd.DataFrame(rows)
    except Exception:
        logger.exception("TPEx institutional fetch failed for %s", day)
        return pd.DataFrame()


def _etf_codes() -> set:
    import csv
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    out = set()
    try:
        with open(seed, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if str(row.get("is_etf")) == "1":
                    out.add(str(row["code"]).strip())
    except Exception:
        logger.exception("seed directory read failed")
    return out


def _seed_rows() -> list:
    import csv
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    try:
        with open(seed, encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        logger.exception("seed directory read failed")
        return []


def ordinary_codes() -> set:
    """普通股白名單（v2.9.59）：上市/上櫃、非 ETF、四碼數字代號且有產業別。
    排除權證、ETF、REIT、DR、特別股與興櫃，避免追蹤檔數灌水至上萬檔。"""
    return {str(r["code"]).strip() for r in _seed_rows()
            if r.get("market") in ("listed", "otc") and str(r.get("is_etf")) == "0"
            and re.fullmatch(r"\d{4}", str(r["code"]).strip())
            and str(r.get("industry") or "").strip()}


def _norm_code(code) -> str:
    """正規化代號變體：去空白/大寫/去 .TW/.TWO 後綴，避免同檔重複計數。"""
    c = str(code or "").strip().upper()
    return re.sub(r"\.(TW|TWO)$", "", c)


def _names() -> dict:
    return {str(r["code"]).strip(): clean_name(r["code"], r.get("name", ""))
            for r in _seed_rows()}


def sync_streak_history(days: int = 20, db_path=None, session=None) -> dict:
    """回補最近 days 個交易日（上限 MAX_BACKFILL_DAYS），已存日期跳過。"""
    days = min(days, MAX_BACKFILL_DAYS)
    conn = _connect(db_path)
    have = {r[0] for r in conn.execute("SELECT DISTINCT date FROM inst_daily_history")}
    names, ordinary = _names(), ordinary_codes()
    fetched, missing, cursor, attempts = [], [], date.today(), 0
    while len(fetched) + len([d for d in have]) < days and attempts < days * 2 + 14:
        attempts += 1
        if cursor.weekday() < 5 and cursor.isoformat() not in have:
            frames = [fetch_institutional_day(cursor, session=session),
                      fetch_tpex_institutional_day(cursor, session=session)]
            frames = [f for f in frames if f is not None and not f.empty]
            if frames:
                df = pd.concat(frames)
                df["code"] = df["code"].map(_norm_code)
                df = df[df["code"].isin(ordinary)].drop_duplicates("code")
                conn.executemany(
                    "INSERT OR REPLACE INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                    [(r.date, r.code, names.get(r.code, ""), r.foreign_net,
                      r.trust_net, r.dealer_net) for r in df.itertuples()])
                conn.commit()
                fetched.append(cursor.isoformat())
                if len(frames) < 2:
                    missing.append(f"{cursor.isoformat()} 上櫃或上市其一缺")
            else:
                missing.append(cursor.isoformat())
        cursor -= timedelta(days=1)
    total_days = conn.execute("SELECT COUNT(DISTINCT date) FROM inst_daily_history").fetchone()[0]
    latest = conn.execute("SELECT MAX(date) FROM inst_daily_history").fetchone()[0]
    conn.close()
    return {"fetched": fetched, "missing": missing, "stored_days": total_days,
            "latest_date": latest, "backfill_cap": MAX_BACKFILL_DAYS}


def compute_streaks(df: pd.DataFrame, actor: str = "total") -> pd.DataFrame:
    """df: date/code/name/foreign_net/trust_net/dealer_net（股）。
    回傳每檔連買/連賣天數（正=連買、負=連賣）、累計與當日張數。"""
    if df.empty:
        return pd.DataFrame(columns=["code", "name", "streak", "cum_lots", "today_lots"])
    df = df.copy()
    df["net"] = (df["foreign_net"] + df["trust_net"] + df["dealer_net"]
                 if actor == "total" else df[f"{actor}_net"])
    out = []
    for code, g in df.sort_values("date").groupby("code"):
        nets = list(g["net"])
        if not nets or nets[-1] == 0:
            streak, cum = 0, 0.0
        else:
            sign = 1 if nets[-1] > 0 else -1
            streak, cum = 0, 0.0
            for v in reversed(nets):
                if (v > 0) == (sign > 0) and v != 0:
                    streak += sign
                    cum += v
                else:
                    break
        out.append({"code": code, "name": g["name"].iloc[-1] if "name" in g else "",
                    "streak": streak, "cum_lots": round(cum / 1000, 1),
                    "today_lots": round(nets[-1] / 1000, 1) if nets else 0.0})
    return pd.DataFrame(out)


def streak_summary(actor: str = "total", db_path=None, top: int = 12) -> dict:
    conn = _connect(db_path)
    df = pd.read_sql("SELECT * FROM inst_daily_history ORDER BY date", conn)
    latest = conn.execute("SELECT MAX(date) FROM inst_daily_history").fetchone()[0]
    stored = conn.execute("SELECT COUNT(DISTINCT date) FROM inst_daily_history").fetchone()[0]
    conn.close()
    if df.empty:
        return {"actor": actor, "latest_date": None, "stored_days": 0, "buy_top": [],
                "sell_top": [], "buy_all": [], "sell_all": [], "counts": {},
                "same_direction": [], "universe": 0}
    # v2.9.59：既有 DB 可能存有權證/ETF 等非普通股，讀取時以白名單過濾，
    # 代號正規化去重，名稱以修正表覆蓋（DB 內舊亂碼不顯示）。
    df["code"] = df["code"].map(_norm_code)
    df = df[df["code"].isin(ordinary_codes())]
    df = df.drop_duplicates(["date", "code"], keep="last")
    if df.empty:
        return {"actor": actor, "latest_date": latest, "stored_days": stored,
                "buy_top": [], "sell_top": [], "buy_all": [], "sell_all": [],
                "counts": {}, "same_direction": [], "universe": 0}
    names_map = _names()
    df["name"] = df["code"].map(lambda c: names_map.get(c, ""))
    streaks = compute_streaks(df, actor)
    counts = {f"buy>={n}": int((streaks["streak"] >= n).sum()) for n in (3, 5, 10)}
    counts.update({f"sell>={n}": int((streaks["streak"] <= -n).sum()) for n in (3, 5, 10)})
    buy_all = streaks[streaks["streak"] > 0].sort_values(
        ["streak", "cum_lots"], ascending=False)
    sell_all = streaks[streaks["streak"] < 0].sort_values(["streak", "cum_lots"])
    buy, sell = buy_all.head(top), sell_all.head(top)
    # 外資+投信同向連買 >=3 日
    f = compute_streaks(df, "foreign").set_index("code")["streak"]
    t = compute_streaks(df, "trust").set_index("code")["streak"]
    same = [c for c in f.index if c in t.index and f[c] >= 3 and t[c] >= 3]
    names = names_map
    universe = int(df[df["date"] == df["date"].max()]["code"].nunique())
    return {"actor": actor, "latest_date": latest, "stored_days": stored,
            "universe": universe, "counts": counts,
            "buy_top": buy.to_dict("records"), "sell_top": sell.to_dict("records"),
            "buy_all": buy_all.to_dict("records"),
            "sell_all": sell_all.to_dict("records"),
            "same_direction": [{"code": c, "name": names.get(c, ""),
                                "foreign_streak": int(f[c]), "trust_streak": int(t[c])}
                               for c in same[:20]]}


def filter_streak_rows(rows: list[dict], mode: str = "全部", days: int = 3) -> list[dict]:
    """依天數篩選連買/連賣清單。mode: 全部/至少/剛好；days 為天數門檻。"""
    if mode == "全部" or not days:
        return list(rows)
    if mode == "至少":
        return [r for r in rows if abs(int(r.get("streak", 0))) >= days]
    if mode == "剛好":
        return [r for r in rows if abs(int(r.get("streak", 0))) == days]
    return list(rows)
