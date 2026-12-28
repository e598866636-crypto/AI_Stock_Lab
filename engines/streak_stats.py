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

v2.9.70 修復：
- 收盤覆蓋：舊版估計金額只用本機 stock_prices（僅已同步子集，
  實測覆蓋 494/1766），多數列估計金額缺值。改補官方收盤表
  （TWSE STOCK_DAY_ALL＋TPEx 上櫃每日收盤行情）與本機收盤合併，
  驗證 payload 日期（不得為未來日/過舊）、欄位與收盤量級，
  失敗來源列入 close_missing_reasons 標缺項原因，不編造；
  summary 明示覆蓋率（close_coverage_pct）與來源分布
  （close_sources／close_source_dates），每列附 close_source。
- 賣超天數改正數＋direction 欄（買超/賣超/零方向），signed_streak
  保留有號值供內部/相容；排序（sort_streak_rows）與天數篩選
  （filter_streak_rows）以絕對值運作，新舊列皆相容。
"""
from __future__ import annotations

import csv
import io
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
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.tpex.org.tw/"}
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
    回傳每檔連續天數 streak（v2.9.70 起恆為正數）、direction
    （買超/賣超/零方向）、signed_streak（有號天數，內部/相容用：
    正=連買、負=連賣）、連續累計與當日張數（有號，賣超為負），
    以及近 5 個交易日累計張數 cum5_lots（不分方向、窗內加總；
    歷史不足 5 日以實際天數 cum5_days 計算並標示）。"""
    if df.empty:
        return pd.DataFrame(columns=["code", "name", "streak", "direction",
                                     "signed_streak", "cum_lots",
                                     "today_lots", "cum5_lots", "cum5_days"])
    df = df.copy()
    df["net"] = (df["foreign_net"] + df["trust_net"] + df["dealer_net"]
                 if actor == "total" else df[f"{actor}_net"])
    out = []
    for code, g in df.sort_values("date").groupby("code"):
        nets = list(g["net"])
        # v2.9.69：共用核心（與 chip_flow 僅上市口徑同一定義；
        # 本頁上市＋上櫃，範圍差異見 streak_core 分工說明）
        # v2.9.70：對外天數正數＋direction，賣超不再顯示負天數。
        from engines.streak_core import directional_streak
        streak, direction, cum = directional_streak(nets)
        signed = streak if direction == "買超" else -streak
        cum5 = nets[-5:]
        out.append({"code": code, "name": g["name"].iloc[-1] if "name" in g else "",
                    "streak": streak, "direction": direction,
                    "signed_streak": signed,
                    "cum_lots": round(cum / 1000, 1),
                    "today_lots": round(nets[-1] / 1000, 1) if nets else 0.0,
                    "cum5_lots": round(sum(cum5) / 1000, 1),
                    "cum5_days": len(cum5)})
    return pd.DataFrame(out)


LOCAL_CLOSE_SOURCE = "本機 stock_prices"
TWSE_CLOSE_SOURCE = "TWSE MI_INDEX 每日收盤行情（上市官方收盤表）"
TPEX_CLOSE_SOURCE = "TPEx 上櫃每日收盤行情（官方收盤表）"
TWSE_STOCK_DAY_ALL_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL"
TWSE_MI_INDEX_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_DAILY_CLOSE_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/otc"
# 收盤價量級上限（元）：台股個股收盤遠低於此；超過視為欄位錯位
# （如誤讀成交金額）而非真實價格。僅作量級守衛，不作價格判斷。
CLOSE_MAX_TWD = 100_000.0
# 官方收盤表實際日期與法人資料日容許落差（日曆日）：盤後未公布時
# 端點可能回前一交易日，標示實際日期可用；未來日或過舊一律拒用。
CLOSE_DATE_MAX_LAG_DAYS = 10
_OFFICIAL_CLOSE_CACHE: dict = {}  # {target_iso: (monotonic_ts, result)}
_OFFICIAL_CLOSE_CACHE_TTL = 1800.0
_OFFICIAL_CLOSE_FAIL_TTL = 300.0


def _close_entry(value, default_source: str = ""):
    """正規化收盤條目為 (close, iso_date, source)；無效回 None。

    相容舊格式 (close, date) 二元組與 dict {close/price, date, source}。"""
    if value is None:
        return None
    if isinstance(value, dict):
        close = value.get("close", value.get("price"))
        close_date = value.get("date") or value.get("close_date")
        source = value.get("source") or default_source
    elif isinstance(value, (tuple, list)):
        if len(value) < 2:
            return None
        close, close_date = value[0], value[1]
        source = value[2] if len(value) > 2 and value[2] else default_source
    else:
        return None
    try:
        close = float(close)
    except (TypeError, ValueError):
        return None
    if not (0 < close <= CLOSE_MAX_TWD):
        return None
    return close, (str(close_date)[:10] if close_date else None), str(source or "")


def latest_closes(db_path=None) -> dict:
    """本機 stock_prices 每檔最新收盤 {code: (close, date, source)}；
    表不存在回 {}。僅已同步子集，覆蓋不足時由官方收盤表補齊
    （見 fetch_official_closes／merge_closes）。"""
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
    out = {}
    for t, c, d in rows:
        entry = _close_entry((c, d, LOCAL_CLOSE_SOURCE))
        if entry:
            out[_norm_code(t)] = entry
    return out


def _num_or_none(text):
    s = str(text if text is not None else "").replace(",", "").strip().strip('"')
    if s in ("", "--", "-", "—", "除權息", "除息", "除權"):
        return None
    try:
        return float(s.lstrip("+"))
    except ValueError:
        return None


def _parse_close_date(text) -> date | None:
    """官方收盤表日期：民國 1151224／115/12/24 或西元 20261224／2026/12/24。"""
    s = str(text or "").strip().strip('"')
    m = re.fullmatch(r"(\d{2,3})[/-](\d{1,2})[/-](\d{1,2})", s)
    if m:
        year = int(m.group(1))
        return _safe_date(year + 1911 if year < 1000 else year,
                          int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", s)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if re.fullmatch(r"\d{7}", s):  # 民國 yyyymmdd
        return _safe_date(int(s[:3]) + 1911, int(s[3:5]), int(s[5:7]))
    if re.fullmatch(r"\d{8}", s):  # 西元 yyyymmdd
        return _safe_date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    return None


def _safe_date(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _validate_close_date(actual: date | None, requested: date, label: str) -> date:
    if actual is None:
        raise ValueError(f"{label} 日期欄位無法解析")
    if actual > requested:
        raise ValueError(f"{label} 日期 {actual} 晚於法人資料日 {requested}，拒用未來收盤")
    if (requested - actual).days > CLOSE_DATE_MAX_LAG_DAYS:
        raise ValueError(f"{label} 日期 {actual} 與法人資料日 {requested} "
                         f"落差超過 {CLOSE_DATE_MAX_LAG_DAYS} 日，拒用過舊收盤")
    return actual


def _valid_close(close, high, low) -> bool:
    """收盤量級驗證：正數、未超量級上限，且（高低價齊全時）落在
    當日高低區間內，藉此攔截欄位錯位誤讀成交金額等大數。"""
    if close is None or not (0 < close <= CLOSE_MAX_TWD):
        return False
    if high is not None and low is not None and high >= low > 0:
        if close < low - 0.011 or close > high + 0.011:
            return False
    return True


def parse_twse_stock_day_all(text, requested: date) -> tuple[dict, dict]:
    """解析 TWSE STOCK_DAY_ALL CSV（日期,證券代號,…,收盤價,…）。

    驗證：必要欄位齊全、日期欄單一且與法人資料日落差合理（見
    _validate_close_date）、收盤量級（_valid_close）。無成交/停牌列
    收盤為「--」者不列入（缺項，不以參考價冒充）。回傳
    ({code: (close, iso_date, source)}, meta)。"""
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(str(text or "").lstrip("\ufeff")))
    fields = [str(f).strip() for f in (reader.fieldnames or [])]
    for needed in ("日期", "證券代號", "收盤價"):
        if needed not in fields:
            raise ValueError(f"STOCK_DAY_ALL 欄位缺 {needed}：{fields}")
    rows = list(reader)
    dates = {_parse_close_date(r.get("日期")) for r in rows}
    dates.discard(None)
    if len(dates) != 1:
        raise ValueError(f"STOCK_DAY_ALL 日期欄非單一日期：{sorted(map(str, dates))}")
    actual = _validate_close_date(dates.pop(), requested, "STOCK_DAY_ALL")
    closes, invalid = {}, 0
    for r in rows:
        code = _norm_code(r.get("證券代號"))
        close = _num_or_none(r.get("收盤價"))
        if not code or close is None:
            continue  # 無收盤列（停牌/無成交）標缺項，不計 invalid
        if not _valid_close(close, _num_or_none(r.get("最高價")),
                            _num_or_none(r.get("最低價"))):
            invalid += 1
            continue
        closes[code] = (close, actual.isoformat(), TWSE_CLOSE_SOURCE)
    if rows and invalid > len(closes):
        raise ValueError(f"STOCK_DAY_ALL 收盤量級異常列 {invalid} 多於有效列 "
                         f"{len(closes)}，疑欄位錯位，整表拒用")
    return closes, {"source": TWSE_CLOSE_SOURCE, "requested_date": requested.isoformat(),
                    "date": actual.isoformat(), "rows": len(rows),
                    "valid": len(closes), "invalid": invalid}


def parse_twse_mi_index_close(payload: dict, requested: date) -> tuple[dict, dict]:
    """解析 TWSE MI_INDEX「每日收盤行情」表（v2.9.72）。

    根因修復：STOCK_DAY_ALL 端點忽略 date 參數、永遠回最新交易日，
    法人資料日落後時（如 12/24 資料、12/28 開頁）日期驗證拒用未來
    收盤，上市收盤整表缺項、覆蓋率停在本機子集。MI_INDEX 接受
    date 參數回指定日收盤行情，以名稱定位欄位並驗證日期/量級。"""
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "OK", "ok"):
        raise ValueError(f"MI_INDEX stat={payload.get('stat') if isinstance(payload, dict) else type(payload).__name__}")
    actual = _validate_close_date(_parse_close_date(payload.get("date")),
                                  requested, "MI_INDEX")
    table = None
    for t in payload.get("tables") or []:
        if "每日收盤行情" in str(t.get("title") or ""):
            table = t
            break
    if table is None:
        raise ValueError("MI_INDEX 無每日收盤行情表")
    fields = [str(f).strip() for f in table.get("fields") or []]
    for needed in ("證券代號", "收盤價"):
        if needed not in fields:
            raise ValueError(f"MI_INDEX 收盤行情欄位缺 {needed}：{fields}")
    idx = {name: fields.index(name) for name in fields}
    data = table.get("data") or []
    closes, invalid = {}, 0
    for row in data:
        code = _norm_code(row[idx["證券代號"]])
        close = _num_or_none(row[idx["收盤價"]])
        if not code or close is None:
            continue
        high = _num_or_none(row[idx["最高價"]]) if "最高價" in idx else None
        low = _num_or_none(row[idx["最低價"]]) if "最低價" in idx else None
        if not _valid_close(close, high, low):
            invalid += 1
            continue
        closes[code] = (close, actual.isoformat(), TWSE_CLOSE_SOURCE)
    if data and invalid > len(closes):
        raise ValueError(f"MI_INDEX 收盤量級異常列 {invalid} 多於有效列 {len(closes)}，整表拒用")
    return closes, {"source": TWSE_CLOSE_SOURCE,
                    "requested_date": requested.isoformat(),
                    "date": actual.isoformat(), "rows": len(data),
                    "valid": len(closes), "invalid": invalid}


def parse_tpex_daily_close(payload: dict, requested: date) -> tuple[dict, dict]:
    """解析 TPEx 上櫃股票每日收盤行情 JSON（afterTrading/otc, type=EW）。

    官方 fields 帶尾空白（如「收盤 」）一律 strip 後以名稱定位；
    payload date（西元 yyyymmdd）與 tables[0].date（民國）若並存
    須一致，且與法人資料日落差合理。驗證同 TWSE 版。"""
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "ok", "OK"):
        raise ValueError(f"TPEx 收盤表 stat={payload.get('stat') if isinstance(payload, dict) else type(payload).__name__}")
    tables = payload.get("tables") or []
    if not tables:
        raise ValueError("TPEx 收盤表無 tables")
    table = tables[0]
    fields = [str(f).strip() for f in table.get("fields") or []]
    for needed in ("代號", "收盤"):
        if needed not in fields:
            raise ValueError(f"TPEx 收盤表欄位缺 {needed}：{fields}")
    idx = {name: fields.index(name) for name in fields}
    payload_date = _parse_close_date(payload.get("date"))
    table_date = _parse_close_date(table.get("date"))
    if payload_date and table_date and payload_date != table_date:
        raise ValueError(f"TPEx 收盤表日期不一致：payload {payload_date} vs table {table_date}")
    actual = _validate_close_date(payload_date or table_date, requested, "TPEx 收盤表")
    data = table.get("data") or []
    closes, invalid = {}, 0
    for row in data:
        code = _norm_code(row[idx["代號"]])
        close = _num_or_none(row[idx["收盤"]])
        if not code or close is None:
            continue
        high = _num_or_none(row[idx["最高"]]) if "最高" in idx else None
        low = _num_or_none(row[idx["最低"]]) if "最低" in idx else None
        if not _valid_close(close, high, low):
            invalid += 1
            continue
        closes[code] = (close, actual.isoformat(), TPEX_CLOSE_SOURCE)
    if data and invalid > len(closes):
        raise ValueError(f"TPEx 收盤表收盤量級異常列 {invalid} 多於有效列 "
                         f"{len(closes)}，疑欄位錯位，整表拒用")
    return closes, {"source": TPEX_CLOSE_SOURCE, "requested_date": requested.isoformat(),
                    "date": actual.isoformat(), "rows": len(data),
                    "valid": len(closes), "invalid": invalid}


def _fetch_one_close_source(label, url, params, parser, requested, session):
    sess = session or requests
    try:
        resp = sess.get(url, params=params, headers=HEADERS, timeout=30)
    except Exception:
        if session is not None:
            raise
        time.sleep(1.0)  # 雲端偶發 proxy 中斷，重試一次
        resp = sess.get(url, params=params, headers=HEADERS, timeout=30)
    raise_for_status = getattr(resp, "raise_for_status", None)
    if callable(raise_for_status):
        raise_for_status()
    payload = resp.text if parser is parse_twse_stock_day_all else resp.json()
    return parser(payload, requested)


def fetch_official_closes(requested: date, session=None) -> dict:
    """抓 TWSE＋TPEx 官方收盤表（以法人資料日 requested 為基準）。

    回傳 {"closes": {code: (close, iso_date, source)},
          "sources": [各來源 meta（來源/實際日期/列數/有效數）],
          "missing_reasons": [失敗來源與原因]}。
    任一來源失敗只標缺項原因、其餘照常合併，不編造、不冒充。
    真實抓取（session=None）結果快取 30 分鐘（失敗 5 分鐘），
    避免法人別切換重抓；注入 session（測試）不使用快取。"""
    if session is None:
        hit = _OFFICIAL_CLOSE_CACHE.get(requested.isoformat())
        if hit:
            ts, cached = hit
            ttl = (_OFFICIAL_CLOSE_CACHE_TTL if not cached["missing_reasons"]
                   else _OFFICIAL_CLOSE_FAIL_TTL)
            if time.monotonic() - ts < ttl:
                return cached
    jobs = [
        (TWSE_CLOSE_SOURCE, TWSE_MI_INDEX_URL,
         {"date": requested.strftime("%Y%m%d"), "type": "ALLBUT0999",
          "response": "json"},
         parse_twse_mi_index_close),
        (TPEX_CLOSE_SOURCE, TPEX_DAILY_CLOSE_URL,
         {"date": requested.strftime("%Y/%m/%d"), "type": "EW",
          "response": "json"},
         parse_tpex_daily_close),
    ]
    closes, sources, missing = {}, [], []
    for label, url, params, parser in jobs:
        try:
            got, meta = _fetch_one_close_source(label, url, params, parser,
                                                requested, session)
            if not got:
                raise ValueError("官方收盤表無有效收盤列")
            closes.update(got)
            if meta["date"] != requested.isoformat():
                meta["note"] = (f"法人資料日 {requested} 收盤表未取得，"
                                f"採實際日期 {meta['date']} 收盤並標示")
            sources.append(meta)
        except Exception as exc:
            logger.exception("official close fetch failed: %s", label)
            missing.append(f"{label}缺項（{type(exc).__name__}: {exc}）")
    result = {"closes": closes, "sources": sources, "missing_reasons": missing}
    if session is None:
        _OFFICIAL_CLOSE_CACHE[requested.isoformat()] = (time.monotonic(), result)
    return result


def merge_closes(local: dict, official: dict) -> dict:
    """合併本機與官方收盤：取日期較新者，同日以官方表為準（來源標示
    保留於條目第三欄）。兩邊皆無的代號不在結果內（缺項）。"""
    merged = {}
    for source_map, default in ((local, LOCAL_CLOSE_SOURCE), (official, "")):
        for code, value in (source_map or {}).items():
            entry = _close_entry(value, default)
            if not entry:
                continue
            code = _norm_code(code)
            prev = merged.get(code)
            if prev is None or (entry[1] or "") >= (prev[1] or ""):
                merged[code] = entry
    return merged


def attach_estimates(rows: list[dict], closes: dict,
                     missing_reason: str | None = None) -> list[dict]:
    """為清單列附最新收盤與 5 日估計金額（萬元）。

    口徑：估計金額（以最新收盤估算）＝5 日累計張數×1,000 股×最新收盤，
    非實際成交金額（窗內每日價格不同）；每列附 close_source 明示
    收盤來源。缺收盤者 est_amount_5d_wan=None 並以
    close_missing_reason 標示缺項原因，不以 0 或推估價填充。"""
    out = []
    for row in rows:
        r = dict(row)
        entry = _close_entry((closes or {}).get(str(r.get("code"))))
        close, close_date, close_source = entry if entry else (None, None, None)
        r["latest_close"] = close
        r["close_date"] = close_date
        r["close_source"] = close_source
        r["close_missing_reason"] = None if entry else (
            missing_reason or "官方收盤表與本機 stock_prices 皆查無此代號收盤"
                              "（可能停牌/資料未公布）")
        r["est_amount_5d_wan"] = (round(float(r.get("cum5_lots") or 0) * close / 10, 1)
                                  if close else None)
        out.append(r)
    return out


SORT_KEYS = {"streak": "連續天數", "cum5_lots": "5日累計張數",
             "est_amount_5d_wan": ESTIMATE_CALIBER, "cum_lots": "連續累計張數"}


def sort_streak_rows(rows: list[dict], sort_by: str = "streak",
                     side: str = "buy") -> list[dict]:
    """清單排序；缺值恆排最後。

    v2.9.70 相容口徑：連續天數 streak 買/賣超皆以天數絕對值由大到小
    （賣超天數已改正數＋direction；舊版負天數列亦同序）。張數/金額
    等有號欄位維持買超由大到小、賣超由小到大（最負＝賣超量最大
    在前）。"""
    key = sort_by if sort_by in SORT_KEYS else "streak"

    def _sort_key(r):
        value = r.get(key)
        if value is None:
            return (1, 0.0, str(r.get("code", "")))
        value = float(value)
        if key == "streak":
            return (0, -abs(value), str(r.get("code", "")))
        return (0, -value if side == "buy" else value,
                str(r.get("code", "")))

    return sorted(rows, key=_sort_key)


def _empty_summary(actor, latest, stored, total_stored, window_days):
    return {"actor": actor, "latest_date": latest, "stored_days": stored,
            "total_stored_days": total_stored, "window_days": window_days,
            "buy_top": [], "sell_top": [], "buy_all": [], "sell_all": [],
            "counts": {}, "same_direction": [], "universe": 0,
            "close_coverage": {"with_close": 0, "total": 0},
            "close_coverage_pct": None, "close_sources": {},
            "close_source_dates": {}, "close_missing_reasons": [],
            "estimate_caliber": ESTIMATE_CALIBER}


def streak_summary(actor: str = "total", db_path=None, top: int = 12,
                   window_days: int = BACKFILL_DAYS, close_prices=None,
                   session=None, fetch_official_close: bool = True) -> dict:
    """法人連續買賣超摘要；計算視窗為最近 window_days 個交易日（預設
    BACKFILL_DAYS，與回補天數一致，DB 累積更久也不拉長視窗）。

    列格式（buy_all/sell_all/buy_top/sell_top）：streak 為正天數，
    direction 為買超/賣超（零方向不入清單），signed_streak 為有號
    天數（相容），另附 latest_close/close_date/close_source/
    close_missing_reason/est_amount_5d_wan。

    收盤來源（v2.9.70）：close_prices 明確傳入時只用該表；否則
    本機 stock_prices 與官方收盤表（TWSE STOCK_DAY_ALL＋TPEx 上櫃
    每日收盤行情，以法人資料日為基準）合併，取較新、同日官方優先。
    fetch_official_close=False、環境變數 TQAI_DISABLE_OFFICIAL_CLOSE=1
    或 pytest 環境（且未注入 session）時不抓官方表，缺項原因明示於
    close_missing_reasons。summary 以 close_coverage（with_close/total，
    相容舊鍵）、close_coverage_pct、close_sources（追蹤檔數內各來源
    檔數）、close_source_dates 明示覆蓋率與來源。"""
    conn = _connect(db_path)
    df = pd.read_sql("SELECT * FROM inst_daily_history ORDER BY date", conn)
    latest = conn.execute("SELECT MAX(date) FROM inst_daily_history").fetchone()[0]
    total_stored = conn.execute(
        "SELECT COUNT(DISTINCT date) FROM inst_daily_history").fetchone()[0]
    conn.close()
    if df.empty:
        return _empty_summary(actor, None, 0, 0, window_days)
    window_dates = sorted(df["date"].unique())[-window_days:]
    df = df[df["date"].isin(window_dates)]
    stored = len(window_dates)
    # v2.9.59：既有 DB 可能存有權證/ETF 等非普通股，讀取時以白名單過濾，
    # 代號正規化去重，名稱以修正表覆蓋（DB 內舊亂碼不顯示）。
    df["code"] = df["code"].map(_norm_code)
    df = df[df["code"].isin(ordinary_codes())]
    df = df.drop_duplicates(["date", "code"], keep="last")
    if df.empty:
        return _empty_summary(actor, latest, stored, total_stored, window_days)
    names_map = _names()
    df["name"] = df["code"].map(lambda c: names_map.get(c, ""))
    # v2.9.63：分母統一——只計最新資料日仍在追蹤的普通股。舊版 universe
    # 只算最新日檔數、buy/sell 清單卻含視窗內已消失代號（停牌/缺日/下市），
    # 出現連買+連續賣超 > 追蹤檔數。限制後買+賣+零=追蹤恆成立。
    latest_codes = set(df[df["date"] == df["date"].max()]["code"])
    df = df[df["code"].isin(latest_codes)]
    streaks = compute_streaks(df, actor)
    # v2.9.70：streak 恆正數，方向以 direction 判讀（計數口徑不變）。
    buy_mask = streaks["direction"] == "買超"
    sell_mask = streaks["direction"] == "賣超"
    counts = {"buy_total": int(buy_mask.sum()),
              "sell_total": int(sell_mask.sum()),
              "zero_total": int((streaks["direction"] == "零方向").sum())}
    counts.update({f"buy>={n}": int((buy_mask & (streaks["streak"] >= n)).sum())
                   for n in (3, 5, 10)})
    counts.update({f"sell>={n}": int((sell_mask & (streaks["streak"] >= n)).sum())
                   for n in (3, 5, 10)})
    buy_all = streaks[buy_mask].sort_values(
        ["streak", "cum_lots"], ascending=False)
    sell_all = streaks[sell_mask].sort_values(
        ["streak", "cum_lots"], ascending=[False, True])
    # 收盤合併與缺項原因
    close_missing_reasons: list[str] = []
    if close_prices is not None:
        closes = merge_closes({}, close_prices)
    else:
        official = {}
        if not fetch_official_close:
            close_missing_reasons.append("官方收盤表未抓取（fetch_official_close=False），"
                                         "僅用本機 stock_prices")
        elif os.environ.get("TQAI_DISABLE_OFFICIAL_CLOSE") == "1":
            close_missing_reasons.append("官方收盤表停用（TQAI_DISABLE_OFFICIAL_CLOSE=1），"
                                         "僅用本機 stock_prices")
        elif session is None and os.environ.get("PYTEST_CURRENT_TEST"):
            close_missing_reasons.append("官方收盤表未抓取（測試環境停用網路），"
                                         "僅用本機 stock_prices")
        else:
            target = _parse_close_date(latest) or date.today()
            fetched = fetch_official_closes(target, session=session)
            official = fetched["closes"]
            close_missing_reasons.extend(fetched["missing_reasons"])
            close_missing_reasons.extend(
                m["note"] for m in fetched["sources"] if m.get("note"))
        closes = merge_closes(latest_closes(db_path), official)
    missing_reason = "；".join(close_missing_reasons) or None
    buy_records = attach_estimates(buy_all.to_dict("records"), closes,
                                   missing_reason=missing_reason)
    sell_records = attach_estimates(sell_all.to_dict("records"), closes,
                                    missing_reason=missing_reason)
    universe_codes = list(streaks["code"])
    with_close = int(sum(1 for c in universe_codes if c in closes))
    close_sources: dict[str, int] = {}
    close_source_dates: dict[str, str] = {}
    for c in universe_codes:
        entry = closes.get(c)
        if not entry:
            continue
        src = entry[2] or "未標示來源"
        close_sources[src] = close_sources.get(src, 0) + 1
        if entry[1] and entry[1] > close_source_dates.get(src, ""):
            close_source_dates[src] = entry[1]
    universe = int(len(streaks))
    # 外資+投信同向連續買超 >=3 日（direction=買超且天數>=3）
    f_df = compute_streaks(df, "foreign").set_index("code")
    t_df = compute_streaks(df, "trust").set_index("code")
    f = {c: int(r["streak"]) for c, r in f_df.iterrows()
         if r["direction"] == "買超"}
    t = {c: int(r["streak"]) for c, r in t_df.iterrows()
         if r["direction"] == "買超"}
    same = [c for c in f if c in t and f[c] >= 3 and t[c] >= 3]
    names = names_map
    return {"actor": actor, "latest_date": latest, "stored_days": stored,
            "total_stored_days": total_stored, "window_days": window_days,
            "universe": universe, "counts": counts,
            "buy_top": buy_records[:top], "sell_top": sell_records[:top],
            "buy_all": buy_records,
            "sell_all": sell_records,
            "close_coverage": {"with_close": with_close, "total": universe},
            "close_coverage_pct": (round(with_close / universe * 100, 1)
                                   if universe else None),
            "close_sources": close_sources,
            "close_source_dates": close_source_dates,
            "close_missing_reasons": close_missing_reasons,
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
    """依天數篩選連買/連賣清單。mode: 全部/至少/剛好；days 為天數門檻。
    以 streak 絕對值比對：v2.9.70 正天數＋direction 列與舊版負天數
    賣超列皆相容，篩選結果不變。"""
    if mode == "全部" or not days:
        return list(rows)
    if mode == "至少":
        return [r for r in rows if abs(int(r.get("streak", 0))) >= days]
    if mode == "剛好":
        return [r for r in rows if abs(int(r.get("streak", 0))) == days]
    return list(rows)
