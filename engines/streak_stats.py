# -*- coding: utf-8 -*-
"""法人連續買賣超（v2.9.56 新增，原創實作）。

上市 TWSE T86 + 上櫃 TPEx 官方法人明細，排除 ETF，計算外資/投信/
自營商/合計的連續買超、連續賣超天數與累計張數。每日明細累積存入
DB 表 inst_daily_history，快取避免每次重抓全歷史。
抓不到的市場/日期標示缺口，不編造。

v2.9.60 回補天數單一來源：BACKFILL_DAYS=40。sync_streak_history()
預設、streak_summary() 計算視窗、UI 文案（parent 整合時引用本常數）
一律用它，不再出現「UI 寫 40、實際同步 20」。
安全性評估：首次回補 40 交易日＝80 次請求（每日 T86+TPEx 各一），
逐日節流 0.35 秒避免 TWSE 高頻 403，雲端實測約 5 分鐘（spinner 顯示進度）；
已存日期不重抓，之後每日更新僅補最新 1 日（2 次請求）。
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
from datetime import date, timedelta

import pandas as pd
import requests

from engines.institutional import fetch_institutional_day
from engines.market_calendar import is_trading_day
from engines.name_fixes import clean_name

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0"}
ACTORS = {"foreign": "外資", "trust": "投信", "dealer": "自營商", "total": "合計"}
BACKFILL_DAYS = 40  # 單一來源：sync 預設、summary 視窗、UI 文案共用
MAX_BACKFILL_DAYS = BACKFILL_DAYS  # 相容舊名，值與 BACKFILL_DAYS 相同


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


def parse_tpex_institutional_payload(payload: dict, day: date) -> pd.DataFrame:
    """解析 TPEx 三大法人買賣明細（股）。

    官方 fields 為重複的「買進股數/賣出股數/買賣超股數」群組欄（無法人
    名稱），群組順序固定為：外資及陸資(不含外資自營商)、外資自營商、
    外資合計、投信、自營商(自行買賣)、自營商(避險)、自營商合計，
    最後一欄三大法人買賣超股數合計。v2.9.60 前以欄名查找法人欄，
    全部查無而靜默回 0（上櫃法人連續買賣超假零）；改位置解析並驗證
    買賣超＝買進－賣出、合計群組＝子群組加總、三大合計一致，
    任一不符拋 ValueError，不硬湊。口徑與 T86 一致：外資含外資
    自營商、自營商含自行買賣＋避險。
    """
    if payload.get("stat") not in (None, "ok", "OK"):
        return pd.DataFrame()
    payload_date = str(payload.get("date") or "").strip()
    if payload_date and payload_date != day.strftime("%Y%m%d"):
        raise ValueError(f"TPEx insti date {payload_date} != {day:%Y%m%d}")
    rows = []
    for table in payload.get("tables", []):
        fields = [str(f).strip() for f in table.get("fields") or []]
        data = table.get("data") or []
        if not data:
            continue
        expected = ["代號", "名稱"] + ["買進股數", "賣出股數", "買賣超股數"] * 7 \
            + ["三大法人買賣超股數合計"]
        if fields != expected:
            raise ValueError(f"TPEx insti fields unexpected: {fields}")
        for row in data:
            vals = [_num(v) for v in row[2:24]]
            groups = [vals[i:i + 3] for i in range(0, 21, 3)]  # 7 群組
            for buy, sell, net in groups:
                if abs((buy - sell) - net) > 2:
                    raise ValueError(f"TPEx insti net != buy-sell: {row}")
            foreign = groups[2][2]   # 外資合計（含外資自營商）
            trust = groups[3][2]
            dealer = groups[6][2]    # 自營商合計（自行＋避險）
            if abs(groups[0][2] + groups[1][2] - foreign) > 2 \
                    or abs(groups[4][2] + groups[5][2] - dealer) > 2 \
                    or abs(foreign + trust + dealer - vals[21]) > 2:
                raise ValueError(f"TPEx insti groups do not sum: {row}")
            rows.append({"date": day.isoformat(),
                         "code": str(row[0]).strip(),
                         "foreign_net": foreign, "trust_net": trust,
                         "dealer_net": dealer})
    return pd.DataFrame(rows)


def fetch_tpex_institutional_day(day: date, session=None) -> pd.DataFrame:
    """上櫃三大法人買賣超（股）；失敗/假日回空表。"""
    sess = session or requests
    try:
        resp = sess.get("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade",
                        params={"date": day.strftime("%Y/%m/%d"), "type": "Daily",
                                "sect": "AL", "response": "json"},
                        headers=HEADERS, timeout=30)  # 全市場明細約 600KB，雲端較慢
        return parse_tpex_institutional_payload(resp.json(), day)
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


def otc_codes() -> set:
    """上櫃普通股代號（種子名錄），供舊版假零歷史偵測。"""
    return {str(r["code"]).strip() for r in _seed_rows()
            if r.get("market") == "otc" and str(r.get("is_etf")) == "0"
            and re.fullmatch(r"\d{4}", str(r["code"]).strip())}


def _legacy_zero_dates(conn) -> set:
    """v2.9.60 前 TPEx 解析錯誤使上櫃歷史全為假零；偵測並視為未存，
    sync 時重抓覆寫，避免假零中斷法人連續買賣超天數。"""
    otc = otc_codes()
    if not otc:
        return set()
    counts, good = {}, set()
    for d, code, f, t, dl in conn.execute(
            "SELECT date, code, foreign_net, trust_net, dealer_net "
            "FROM inst_daily_history"):
        if code in otc:
            counts[d] = counts.get(d, 0) + 1
            if f or t or dl:
                good.add(d)
    return {d for d, n in counts.items() if n >= 100 and d not in good}


def _norm_code(code) -> str:
    """正規化代號變體：去空白/大寫/去 .TW/.TWO 後綴，避免同檔重複計數。"""
    c = str(code or "").strip().upper()
    return re.sub(r"\.(TW|TWO)$", "", c)


def _names() -> dict:
    return {str(r["code"]).strip(): clean_name(r["code"], r.get("name", ""))
            for r in _seed_rows()}


def sync_streak_history(days: int = BACKFILL_DAYS, db_path=None, session=None,
                        throttle_seconds: float = 0.35, progress=None) -> dict:
    """確保最近 days 個交易日（上限 BACKFILL_DAYS）明細已存入 DB。

    已存日期跳過不重抓；只對缺漏日發請求（每日上市+上櫃各一次），
    逐日節流 throttle_seconds 降低 TWSE 高頻節流（403）風險。
    v2.9.60 修正：舊版以「DB 總天數」判斷是否回補，存滿後永遠不再
    補新交易日；新版以「最近 days 個交易日是否齊全」判斷。
    """
    days = min(days, MAX_BACKFILL_DAYS)
    conn = _connect(db_path)
    have = {r[0] for r in conn.execute("SELECT DISTINCT date FROM inst_daily_history")}
    have -= _legacy_zero_dates(conn)  # 舊版上櫃假零日期重抓覆寫
    names, ordinary = _names(), ordinary_codes()
    fetched, missing, cursor, attempts, ensured = [], [], date.today(), 0, 0
    while ensured < days and attempts < days * 2 + 14:
        attempts += 1
        if progress:
            progress(ensured, days, cursor.isoformat())
        if is_trading_day(cursor):
            if cursor.isoformat() in have:
                ensured += 1
            else:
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
                    ensured += 1
                    if len(frames) < 2:
                        missing.append(f"{cursor.isoformat()} 上櫃或上市其一缺")
                else:
                    missing.append(cursor.isoformat())
                if throttle_seconds:
                    time.sleep(throttle_seconds)
        cursor -= timedelta(days=1)
    total_days = conn.execute("SELECT COUNT(DISTINCT date) FROM inst_daily_history").fetchone()[0]
    latest = conn.execute("SELECT MAX(date) FROM inst_daily_history").fetchone()[0]
    conn.close()
    return {"fetched": fetched, "missing": missing, "stored_days": total_days,
            "latest_date": latest, "backfill_cap": MAX_BACKFILL_DAYS,
            "backfill_days": BACKFILL_DAYS}


ESTIMATE_CALIBER = "估計金額（以最新收盤估算）"


def compute_streaks(df: pd.DataFrame, actor: str = "total") -> pd.DataFrame:
    """df: date/code/name/foreign_net/trust_net/dealer_net（股）。
    回傳每檔連買/連續賣超天數（正=連買、負=連賣）、連續累計與當日張數，
    以及近 5 個交易日累計張數 cum5_lots（不分方向、窗內加總；
    歷史不足 5 日以實際天數 cum5_days 計算並標示）。"""
    if df.empty:
        return pd.DataFrame(columns=["code", "name", "streak", "cum_lots",
                                     "today_lots", "cum5_lots", "cum5_days"])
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
        cum5 = nets[-5:]
        out.append({"code": code, "name": g["name"].iloc[-1] if "name" in g else "",
                    "streak": streak, "cum_lots": round(cum / 1000, 1),
                    "today_lots": round(nets[-1] / 1000, 1) if nets else 0.0,
                    "cum5_lots": round(sum(cum5) / 1000, 1),
                    "cum5_days": len(cum5)})
    return pd.DataFrame(out)


def latest_closes(db_path=None) -> dict:
    """本機 stock_prices 每檔最新收盤 {code: (close, date)}；表不存在回 {}。"""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT ticker, close, date FROM stock_prices "
            "WHERE (ticker, date) IN (SELECT ticker, MAX(date) FROM stock_prices "
            "GROUP BY ticker)").fetchall()
    except Exception:
        return {}
    finally:
        conn.close()
    return {_norm_code(t): (float(c), d) for t, c, d in rows
            if c is not None and float(c) > 0}


def attach_estimates(rows: list[dict], closes: dict) -> list[dict]:
    """為清單列附最新收盤與 5 日估計金額（萬元）。

    口徑：估計金額（以最新收盤估算）＝5 日累計張數×1,000 股×最新收盤，
    非實際成交金額（窗內每日價格不同）；缺收盤者 est_amount_5d_wan=None
    標示缺項，不以 0 或推估價填充。"""
    out = []
    for row in rows:
        r = dict(row)
        close, close_date = (closes or {}).get(str(r.get("code")), (None, None))
        r["latest_close"] = close
        r["close_date"] = close_date
        r["est_amount_5d_wan"] = (round(float(r.get("cum5_lots") or 0) * close / 10, 1)
                                  if close else None)
        out.append(r)
    return out


SORT_KEYS = {"streak": "連續天數", "cum5_lots": "5日累計張數",
             "est_amount_5d_wan": ESTIMATE_CALIBER, "cum_lots": "連續累計張數"}


def sort_streak_rows(rows: list[dict], sort_by: str = "streak",
                     side: str = "buy") -> list[dict]:
    """清單排序：買超由大到小、賣超由小到大（最負在前）；缺值恆排最後。"""
    key = sort_by if sort_by in SORT_KEYS else "streak"

    def _sort_key(r):
        value = r.get(key)
        if value is None:
            return (1, 0.0, str(r.get("code", "")))
        return (0, -float(value) if side == "buy" else float(value),
                str(r.get("code", "")))

    return sorted(rows, key=_sort_key)


def streak_summary(actor: str = "total", db_path=None, top: int = 12,
                   window_days: int = BACKFILL_DAYS, close_prices=None) -> dict:
    """法人連續買賣超摘要；計算視窗為最近 window_days 個交易日（預設
    BACKFILL_DAYS，與回補天數一致，DB 累積更久也不拉長視窗）。"""
    conn = _connect(db_path)
    df = pd.read_sql("SELECT * FROM inst_daily_history ORDER BY date", conn)
    latest = conn.execute("SELECT MAX(date) FROM inst_daily_history").fetchone()[0]
    total_stored = conn.execute(
        "SELECT COUNT(DISTINCT date) FROM inst_daily_history").fetchone()[0]
    conn.close()
    if df.empty:
        return {"actor": actor, "latest_date": None, "stored_days": 0,
                "total_stored_days": 0, "window_days": window_days,
                "buy_top": [], "sell_top": [], "buy_all": [], "sell_all": [],
                "counts": {}, "same_direction": [], "universe": 0,
                "close_coverage": {"with_close": 0, "total": 0},
                "estimate_caliber": ESTIMATE_CALIBER}
    window_dates = sorted(df["date"].unique())[-window_days:]
    df = df[df["date"].isin(window_dates)]
    stored = len(window_dates)
    # v2.9.59：既有 DB 可能存有權證/ETF 等非普通股，讀取時以白名單過濾，
    # 代號正規化去重，名稱以修正表覆蓋（DB 內舊亂碼不顯示）。
    df["code"] = df["code"].map(_norm_code)
    df = df[df["code"].isin(ordinary_codes())]
    df = df.drop_duplicates(["date", "code"], keep="last")
    if df.empty:
        return {"actor": actor, "latest_date": latest, "stored_days": stored,
                "total_stored_days": total_stored, "window_days": window_days,
                "buy_top": [], "sell_top": [], "buy_all": [], "sell_all": [],
                "counts": {}, "same_direction": [], "universe": 0,
                "close_coverage": {"with_close": 0, "total": 0},
                "estimate_caliber": ESTIMATE_CALIBER}
    names_map = _names()
    df["name"] = df["code"].map(lambda c: names_map.get(c, ""))
    # v2.9.63：分母統一——只計最新資料日仍在追蹤的普通股。舊版 universe
    # 只算最新日檔數、buy/sell 清單卻含視窗內已消失代號（停牌/缺日/下市），
    # 出現連買+連續賣超 > 追蹤檔數。限制後買+賣+零=追蹤恆成立。
    latest_codes = set(df[df["date"] == df["date"].max()]["code"])
    df = df[df["code"].isin(latest_codes)]
    streaks = compute_streaks(df, actor)
    counts = {"buy_total": int((streaks["streak"] > 0).sum()),
              "sell_total": int((streaks["streak"] < 0).sum()),
              "zero_total": int((streaks["streak"] == 0).sum())}
    counts.update({f"buy>={n}": int((streaks["streak"] >= n).sum()) for n in (3, 5, 10)})
    counts.update({f"sell>={n}": int((streaks["streak"] <= -n).sum()) for n in (3, 5, 10)})
    buy_all = streaks[streaks["streak"] > 0].sort_values(
        ["streak", "cum_lots"], ascending=False)
    sell_all = streaks[streaks["streak"] < 0].sort_values(["streak", "cum_lots"])
    closes = latest_closes(db_path) if close_prices is None else close_prices
    buy_records = attach_estimates(buy_all.to_dict("records"), closes)
    sell_records = attach_estimates(sell_all.to_dict("records"), closes)
    with_close = int(sum(1 for c in streaks["code"] if c in closes))
    # 外資+投信同向連續買超 >=3 日
    f = compute_streaks(df, "foreign").set_index("code")["streak"]
    t = compute_streaks(df, "trust").set_index("code")["streak"]
    same = [c for c in f.index if c in t.index and f[c] >= 3 and t[c] >= 3]
    names = names_map
    universe = int(len(streaks))
    return {"actor": actor, "latest_date": latest, "stored_days": stored,
            "total_stored_days": total_stored, "window_days": window_days,
            "universe": universe, "counts": counts,
            "buy_top": buy_records[:top], "sell_top": sell_records[:top],
            "buy_all": buy_records,
            "sell_all": sell_records,
            "close_coverage": {"with_close": with_close, "total": universe},
            "estimate_caliber": ESTIMATE_CALIBER,
            # v2.9.65：外資投信同向買超依一致性程度排序——先比 min(外資,投信) 天數
            # （較弱一方決定一致性程度），再比合計天數、代號，結果恆定。
            "same_direction": [{"code": c, "name": names.get(c, ""),
                                "foreign_streak": int(f[c]), "trust_streak": int(t[c]),
                                "consensus_min_days": int(min(f[c], t[c])),
                                "consensus_total_days": int(f[c] + t[c])}
                               for c in sorted(same, key=lambda c: (-min(f[c], t[c]),
                                                                    -(f[c] + t[c]), c))[:20]]}


def filter_streak_rows(rows: list[dict], mode: str = "全部", days: int = 3) -> list[dict]:
    """依天數篩選連買/連賣清單。mode: 全部/至少/剛好；days 為天數門檻。"""
    if mode == "全部" or not days:
        return list(rows)
    if mode == "至少":
        return [r for r in rows if abs(int(r.get("streak", 0))) >= days]
    if mode == "剛好":
        return [r for r in rows if abs(int(r.get("streak", 0))) == days]
    return list(rows)
