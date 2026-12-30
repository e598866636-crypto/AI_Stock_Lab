"""engines/snapshot_schedule.py — 每日快照統一入口（v2.9.87，v2.9.98 擴充）。

供 scripts/daily_snapshot.py 由作業系統排程每日盤後呼叫，一次完成：
集保全市場快照、三大法人排行快取、盤後籌碼報告（chip_daily_history）、
chip 歷史缺口回補、官方估值快照（valuation_snapshots）、外資持股／
借券快照（qfii_snapshots／sbl_snapshots，供變化榜逐日累積）、
凍結當日趨勢訊號與對帳帳本。

各步驟獨立記錄成敗：單一步驟失敗只在該鍵明示 status=error/unavailable
與 detail，不中斷其他步驟、不以空殼或舊值冒充當日資料。例外一律列舉
收窄（網路／解析／IO／DB／import），不裸 except Exception 吞錯。
"""
import importlib
import inspect
import math
import os
import sqlite3
import time
from collections import Counter
from datetime import date, timedelta

import requests

from engines.logging_config import get_logger
logger = get_logger(__name__)

LOGIC_VERSION = 115  # v2.11.5 外資快照自動寫入

# chip 回補上限（交易日）：官方各區塊可得範圍不一（VIX 月檔僅近約
# 3 個月，見 chip_report 註記），逾窗區塊列 missing 明示、不補造；
# 上限同時避免一次回補對官方端點發出過量請求。
CHIP_BACKFILL_MAX_DAYS = 120
# 每日入口預設回補視窗（交易日）：已存日期跳過不重抓，正常日零額外
# 請求；漏跑幾天時自動補齊缺口。傳 0 可停用。
DEFAULT_CHIP_BACKFILL_DAYS = 5

# 步驟邊界列舉例外：網路、解析/型別、IO、DB、模組缺失。
_STEP_ERRORS = (requests.RequestException, ValueError, KeyError, TypeError,
                AttributeError, OSError, ImportError, sqlite3.Error)

_QFII_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS qfii_snapshots ("
    "date TEXT NOT NULL, code TEXT NOT NULL, name TEXT,"
    " foreign_shares REAL, foreign_pct REAL, source TEXT,"
    " PRIMARY KEY (date, code))")
_SBL_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS sbl_snapshots ("
    "date TEXT NOT NULL, code TEXT NOT NULL, name TEXT,"
    " sbl_balance_shares REAL, source TEXT,"
    " PRIMARY KEY (date, code))")
_BOARD_TABLES = {"qfii": "qfii_snapshots", "sbl": "sbl_snapshots"}
_BOARD_SCHEMAS = {"qfii": _QFII_SCHEMA, "sbl": _SBL_SCHEMA}
_BOARD_LABELS = {"qfii": "外資持股", "sbl": "借券餘額"}
# engines.market_boards（若已存在）抓取函數候選名，依序探測；
# 模組或函數不存在時明示 unavailable，不捏造數據。
_BOARD_FETCHERS = {
    "qfii": ("fetch_qfii_rows", "fetch_qfii_snapshot", "get_qfii_snapshot",
             "fetch_foreign_holding_snapshot",
             "get_foreign_holding_snapshot", "fetch_qfii_board",
             "qfii_board", "foreign_holding_board"),
    "sbl": ("fetch_sbl_rows", "fetch_sbl_snapshot", "get_sbl_snapshot",
            "fetch_sbl_board",
            "sbl_board", "fetch_securities_lending_snapshot",
            "get_securities_lending_snapshot"),
}
_CODE_KEYS = ("code", "ticker", "證券代號", "股票代號", "代號")
_NAME_KEYS = ("name", "證券名稱", "股票名稱", "名稱")
_DATE_KEYS = ("date", "data_date", "snapshot_date", "日期", "資料日期")
_QFII_SHARES_KEYS = ("foreign_shares", "foreign_held_shares", "qfii_shares",
                     "foreign_holding_shares", "foreign_holdings",
                     "外資持股股數", "外國機構投資人持股股數", "持股股數")
_QFII_PCT_KEYS = ("foreign_pct", "qfii_pct", "foreign_holding_pct",
                  "foreign_holding_ratio", "外資持股比率",
                  "外國機構投資人持股比率", "持股比率")
_SBL_SHARES_KEYS = ("sbl_balance_shares", "balance_shares", "balance",
                    "借券餘額股數", "本日借券餘額股", "本日借券餘額",
                    "借券餘額")
_SBL_LOTS_KEYS = ("sbl_balance_lots", "balance_lots", "借券餘額張數")


def _error_result(exc):
    return {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}


def _resolve_db_path(db_path=None):
    if db_path:
        return db_path
    from engines.config import resolve_db_path
    return resolve_db_path(None)


def _connect(db_path=None):
    path = _resolve_db_path(db_path)
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    return sqlite3.connect(path)


# ---------- 外資持股／借券快照表（變化榜累積） ----------

def ensure_board_snapshot_tables(db_path=None) -> dict:
    """建立 qfii_snapshots／sbl_snapshots（不存在才建，冪等）。"""
    conn = _connect(db_path)
    try:
        for schema in _BOARD_SCHEMAS.values():
            conn.execute(schema)
        conn.commit()
    finally:
        conn.close()
    return {"tables": list(_BOARD_TABLES.values())}


def _num(value):
    if value in (None, "", "-", "--"):
        return None
    try:
        out = float(str(value).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) or math.isinf(out) else out


def _pick(row, keys):
    for key in keys:
        if isinstance(row, dict) and row.get(key) not in (None, ""):
            return row[key]
    return None


def _norm_code(value):
    code = str(value or "").strip().upper()
    for suffix in (".TW", ".TWO"):
        if code.endswith(suffix):
            code = code[:-len(suffix)]
    return code


def _norm_date(value):
    """ISO／西元 yyyymmdd／民國日期 -> ISO 字串；無法解析回 None。"""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return None
    try:
        from engines.event_calendar import parse_event_date
        parsed = parse_event_date(text)
    except ImportError:
        parsed = None
    return parsed.isoformat() if parsed else None


def _board_rows(rows):
    """rows 正規化為 list[dict]：接受 DataFrame、{code: row}、list。"""
    if rows is None:
        return []
    to_dict = getattr(rows, "to_dict", None)
    if callable(to_dict) and not isinstance(rows, dict):
        try:
            return [dict(r) for r in to_dict("records")]
        except (TypeError, ValueError):
            return []
    if isinstance(rows, dict):
        out = []
        for code, row in rows.items():
            if isinstance(row, dict):
                merged = dict(row)
                merged.setdefault("code", code)
                out.append(merged)
        return out
    return [dict(r) for r in rows if isinstance(r, dict)]


def _record_board_snapshot(kind, rows, snapshot_date=None, db_path=None,
                           source=None) -> dict:
    """記錄一日外資持股／借券全市場快照（同日同檔以新值覆寫）。

    列日期優先序：列內 date 欄 > snapshot_date > 執行日（date_source
    明示 assumed_run_date，不假裝 payload 自帶日期）。指標全缺的列
    略過不寫空殼；回傳 written/updated/skipped_* 與涵蓋日期。
    """
    if kind not in _BOARD_TABLES:
        raise ValueError(f"unknown board snapshot kind: {kind!r}")
    default_date = _norm_date(snapshot_date)
    if snapshot_date is not None and default_date is None:
        raise ValueError(f"unparseable snapshot_date: {snapshot_date!r}")
    date_source = "payload" if default_date else "assumed_run_date"
    if default_date is None:
        default_date = date.today().isoformat()
    source = source or f"engines.market_boards {_BOARD_LABELS[kind]}快照"
    table = _BOARD_TABLES[kind]
    written = updated = skipped_empty = skipped_bad_date = 0
    dates = set()
    conn = _connect(db_path)
    try:
        conn.execute(_BOARD_SCHEMAS[kind])
        for row in _board_rows(rows):
            code = _norm_code(_pick(row, _CODE_KEYS))
            row_date = _norm_date(_pick(row, _DATE_KEYS)) or default_date
            if _pick(row, _DATE_KEYS) is not None and \
                    _norm_date(_pick(row, _DATE_KEYS)) is None:
                skipped_bad_date += 1
                continue
            name = _pick(row, _NAME_KEYS)
            if kind == "qfii":
                shares = _num(_pick(row, _QFII_SHARES_KEYS))
                pct = _num(_pick(row, _QFII_PCT_KEYS))
                if not code or (shares is None and pct is None):
                    skipped_empty += 1
                    continue
                values = (row_date, code, name, shares, pct, source)
                columns = "date,code,name,foreign_shares,foreign_pct,source"
            else:
                balance = _num(_pick(row, _SBL_SHARES_KEYS))
                if balance is None:
                    lots = _num(_pick(row, _SBL_LOTS_KEYS))
                    balance = lots * 1000.0 if lots is not None else None
                if not code or balance is None:
                    skipped_empty += 1
                    continue
                values = (row_date, code, name, balance, source)
                columns = "date,code,name,sbl_balance_shares,source"
            exists = conn.execute(
                f"SELECT 1 FROM {table} WHERE date=? AND code=?",
                (row_date, code)).fetchone()
            placeholders = ",".join("?" * len(values))
            conn.execute(
                f"INSERT OR REPLACE INTO {table}({columns})"
                f" VALUES({placeholders})", values)
            if exists:
                updated += 1
            else:
                written += 1
            dates.add(row_date)
        conn.commit()
        total = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE date=?",
            (max(dates) if dates else default_date,)).fetchone()[0]
    finally:
        conn.close()
    return {"kind": kind, "table": table, "date": max(dates) if dates else None,
            "dates": sorted(dates), "date_source": date_source,
            "written": written, "updated": updated,
            "skipped_empty": skipped_empty,
            "skipped_bad_date": skipped_bad_date,
            "total_rows": int(total), "source": source}


def record_qfii_snapshot(rows, snapshot_date=None, db_path=None,
                         source=None) -> dict:
    """外資持股快照入 qfii_snapshots（foreign_pct 以來源原值 % 存）。"""
    return _record_board_snapshot("qfii", rows, snapshot_date, db_path, source)


def record_sbl_snapshot(rows, snapshot_date=None, db_path=None,
                        source=None) -> dict:
    """借券餘額快照入 sbl_snapshots（餘額統一以股存，張數欄自動×1000）。"""
    return _record_board_snapshot("sbl", rows, snapshot_date, db_path, source)


def ensure_qfii_snapshot(db_path=None, expected_date=None) -> dict:
    """確保外資持股快照已累積（v2.11.5 自動寫入入口）。

    根源：快照原只由 scripts/daily_snapshot.py 寫入，雲端從未執行、
    官方榜按鈕只讀 board_snapshot_changes，故永遠 0/2。現供每日
    閉環與按鈕呼叫：已有 >= expected_date 快照則跳過不重抓，
    否則抓最近已公布日寫入（同日冪等覆寫）。
    """
    ensure_board_snapshot_tables(db_path=db_path)
    conn = _connect(db_path)
    try:
        latest = conn.execute(
            "SELECT MAX(date) FROM qfii_snapshots").fetchone()[0]
        n_dates = conn.execute(
            "SELECT COUNT(DISTINCT date) FROM qfii_snapshots").fetchone()[0]
    finally:
        conn.close()
    exp = _norm_date(expected_date) if expected_date else None
    if latest and exp and str(latest)[:10] >= exp:
        return {"status": "skipped_existing", "date": str(latest)[:10],
                "snapshot_dates": int(n_dates),
                "detail": f"已有 {str(latest)[:10]} 快照，不重抓。"}
    result = _step_board_snapshot("qfii", db_path)
    conn = _connect(db_path)
    try:
        result["snapshot_dates"] = int(conn.execute(
            "SELECT COUNT(DISTINCT date) FROM qfii_snapshots").fetchone()[0])
    finally:
        conn.close()
    return result


def board_snapshot_changes(kind, db_path=None, top_n=20) -> dict:
    """變化榜：最新一日 vs 前一快照日，兩日皆有列的個股才計算變化。

    累積不足 2 個快照日回 status=accumulating 明示，不以單日冒充變化。
    qfii 以持股比率變化（pp）排序，sbl 以餘額變化（股）排序。
    """
    if kind not in _BOARD_TABLES:
        raise ValueError(f"unknown board snapshot kind: {kind!r}")
    table = _BOARD_TABLES[kind]
    conn = _connect(db_path)
    try:
        conn.execute(_BOARD_SCHEMAS[kind])
        dates = [r[0] for r in conn.execute(
            f"SELECT DISTINCT date FROM {table} ORDER BY date DESC LIMIT 2")]
        if len(dates) < 2:
            counts = {d: conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE date=?",
                (d,)).fetchone()[0] for d in dates}
            return {"kind": kind, "table": table, "status": "accumulating",
                    "snapshot_dates": dates, "snapshot_counts": counts,
                    "compared": 0, "rows": [],
                    "message": (f"{_BOARD_LABELS[kind]}快照累積中：目前 "
                                f"{len(dates)} 個快照日，需 ≥2 日才計算變化榜。")}
        latest, previous = dates
        if kind == "qfii":
            query = (
                "SELECT a.code, a.name, a.foreign_shares, b.foreign_shares,"
                " a.foreign_pct, b.foreign_pct FROM qfii_snapshots a"
                " JOIN qfii_snapshots b ON a.code=b.code"
                " WHERE a.date=? AND b.date=?")
            rows = []
            for code, name, shares, prev_shares, pct, prev_pct in \
                    conn.execute(query, (latest, previous)):
                rows.append({
                    "code": code, "name": name,
                    "foreign_shares": shares,
                    "delta_shares": (shares - prev_shares
                                     if shares is not None
                                     and prev_shares is not None else None),
                    "foreign_pct": pct,
                    "delta_pct_pp": (round(pct - prev_pct, 4)
                                     if pct is not None
                                     and prev_pct is not None else None)})
            rows.sort(key=lambda r: abs(r["delta_pct_pp"])
                      if r["delta_pct_pp"] is not None else -1, reverse=True)
        else:
            query = (
                "SELECT a.code, a.name, a.sbl_balance_shares,"
                " b.sbl_balance_shares FROM sbl_snapshots a"
                " JOIN sbl_snapshots b ON a.code=b.code"
                " WHERE a.date=? AND b.date=?")
            rows = []
            for code, name, balance, prev_balance in \
                    conn.execute(query, (latest, previous)):
                delta = (balance - prev_balance
                         if balance is not None and prev_balance is not None
                         else None)
                rows.append({
                    "code": code, "name": name,
                    "sbl_balance_shares": balance,
                    "delta_shares": delta,
                    "delta_lots": delta / 1000.0 if delta is not None else None})
            rows.sort(key=lambda r: abs(r["delta_shares"])
                      if r["delta_shares"] is not None else -1, reverse=True)
    finally:
        conn.close()
    return {"kind": kind, "table": table, "status": "ok",
            "date": latest, "previous_date": previous,
            "compared": len(rows), "rows": rows[:max(int(top_n), 0)]}


def _call_board_fetcher(fn, db_path):
    """依函數簽名傳入它接受的參數（db_path／date 類／use_cache）。"""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn()
    kwargs = {}
    if "db_path" in params:
        kwargs["db_path"] = db_path
    for name in ("date", "day", "today", "as_of"):
        if name in params:
            kwargs[name] = date.today()
            break
    if "use_cache" in params:
        kwargs["use_cache"] = False
    if "top_n" in params:
        kwargs["top_n"] = 100000  # 快照要全列，不只榜單前 N
    return fn(**kwargs)


def _unwrap_board_payload(payload):
    """抓取回傳 -> (rows, payload_date, source, unavailable_detail)。"""
    if isinstance(payload, dict):
        status = str(payload.get("status") or "").lower()
        if status in ("unavailable", "error", "empty"):
            return None, None, None, str(
                payload.get("detail") or payload.get("reason")
                or payload.get("message")
                or f"market_boards 回報 status={status}")
        if "shorting" in payload or "covering" in payload:
            # 借券榜型回傳：加空+回補全列（淨額 0 者不在榜內，明示於來源）
            return ((payload.get("shorting") or [])
                    + (payload.get("covering") or []),
                    _norm_date(_pick(payload, _DATE_KEYS)),
                    payload.get("source"), None)
        for key in ("rows", "data", "items", "records", "board"):
            if key in payload:
                return (payload[key],
                        _norm_date(_pick(payload, _DATE_KEYS)),
                        payload.get("source"), None)
    return payload, None, None, None


def _step_board_snapshot(kind, db_path=None) -> dict:
    label, table = _BOARD_LABELS[kind], _BOARD_TABLES[kind]
    ensure_board_snapshot_tables(db_path=db_path)  # 先建表供累積
    try:
        boards = importlib.import_module("engines.market_boards")
    except ImportError as exc:
        return {"status": "unavailable", "table": table, "rows": 0,
                "detail": (f"engines.market_boards 尚未提供（{exc}）；"
                           f"已建立 {table} 待接累積，不捏造{label}數據。")}
    fn_name = next((name for name in _BOARD_FETCHERS[kind]
                    if callable(getattr(boards, name, None))), None)
    fn = getattr(boards, fn_name) if fn_name else None
    if kind == "sbl" and (fn is None or fn_name == "fetch_sbl_board") \
            and callable(getattr(boards, "parse_sbl_rows", None)) \
            and getattr(boards, "SBL_URL", None):
        # fetch_sbl_board 只回加空/回補榜（淨額 0 不入榜），快照累積
        # 需全列餘額：改用 market_boards 的官方 URL＋解析器取全市場列。
        resp = requests.get(
            boards.SBL_URL.format(date=date.today().strftime("%Y%m%d")),
            timeout=20, headers={"User-Agent": "TQAI/2.9.98 (official open data)"})
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict) or payload.get("stat") != "OK" \
                or not payload.get("data"):
            return {"status": "unavailable", "table": table, "rows": 0,
                    "detail": ("借券官方 TWT93U 尚未公布或回傳非 OK"
                               f"（stat={payload.get('stat') if isinstance(payload, dict) else '非物件'}），"
                               "不寫空殼。")}
        rows = boards.parse_sbl_rows(payload)
        record = _record_board_snapshot(
            kind, rows, _norm_date(payload.get("date")), db_path=db_path,
            source="TWSE TWT93U（engines.market_boards.parse_sbl_rows）")
        if not record["written"] and not record["updated"]:
            return {"status": "unavailable", "table": table, "rows": 0,
                    "detail": "借券官方列解析後無可用餘額列，不寫空殼。"}
        return {"status": "ok",
                "rows": record["written"] + record["updated"], **record}
    if fn is None:
        return {"status": "unavailable", "table": table, "rows": 0,
                "detail": (f"engines.market_boards 無{label}抓取函數"
                           f"（探測 {'/'.join(_BOARD_FETCHERS[kind])}）；"
                           f"已建立 {table} 待接累積，不捏造數據。")}
    # v2.11.5：qfii 不傳今日日期，讓 fetch_qfii_rows 回退最近已公布日；
    # 傳 date=today 會停用回退，公布前必失敗、快照停在 0/2。
    if kind == "qfii" and fn_name == "fetch_qfii_rows":
        payload = fn()
    else:
        payload = _call_board_fetcher(fn, db_path)
    rows, payload_date, source, unavailable = _unwrap_board_payload(payload)
    if unavailable:
        return {"status": "unavailable", "table": table, "rows": 0,
                "detail": unavailable}
    record = (_record_board_snapshot(kind, rows, payload_date,
                                     db_path=db_path, source=source))
    if not record["written"] and not record["updated"]:
        return {"status": "unavailable", "table": table, "rows": 0,
                "detail": f"{label}抓取回傳無可用列（空或指標全缺），不寫空殼。",
                **{k: record[k] for k in ("skipped_empty",
                                          "skipped_bad_date")}}
    return {"status": "ok", "rows": record["written"] + record["updated"],
            **record}


# ---------- chip 歷史回補 ----------

def backfill_chip_history(days, db_path=None, session=None, fetch_report=None,
                          today=None, throttle_seconds=0.35,
                          skip_dates=None) -> dict:
    """回補最近 days 個交易日的 chip_daily_history 缺口。

    以既有官方歷史來源（chip_report.fetch_chip_report 逐日抓取）回補：
    已存日期跳過不覆寫（避免以較舊抓取蓋掉較完整報告）；官方抓不到
    核心指數的日期列 unavailable 明示、不寫空殼；部分區塊逾官方可得
    範圍（如 VIX 月檔僅近約 3 個月）列 partial 與 missing 明細，
    不補造。days 上限 CHIP_BACKFILL_MAX_DAYS，超出明示 capped_from。
    fetch_report 可注入（測試用），簽名 fetch_report(day: date) -> dict。
    """
    requested = int(days)
    if requested <= 0:
        raise ValueError(f"days must be positive, got {days!r}")
    capped_from = requested if requested > CHIP_BACKFILL_MAX_DAYS else None
    target = min(requested, CHIP_BACKFILL_MAX_DAYS)
    from engines.chip_report import load_chip_history, save_chip_history
    if fetch_report is None:
        from engines.chip_report import fetch_chip_report

        def fetch_report(day):
            return fetch_chip_report(day, session=session)
    from engines.market_calendar import is_trading_day
    existing = {h.get("date") for h in load_chip_history(days=100000,
                                                         db_path=db_path)}
    skip = {str(d)[:10] for d in (skip_dates or [])}
    saved, partial, skipped_existing, skipped_attempted = [], [], [], []
    unavailable = []
    cursor = today or date.today()
    examined = attempts = 0
    while examined < target and attempts < target * 2 + 14:
        attempts += 1
        if is_trading_day(cursor):
            examined += 1
            iso = cursor.isoformat()
            if iso in existing:
                skipped_existing.append(iso)
            elif iso in skip:
                skipped_attempted.append(iso)
            else:
                try:
                    report = fetch_report(cursor)
                except _STEP_ERRORS as exc:
                    logger.exception("chip backfill fetch failed for %s", iso)
                    unavailable.append({"date": iso,
                                        "reason": f"{type(exc).__name__}: {exc}"})
                    report = None
                if report is not None:
                    missing = list(report.get("missing") or [])
                    if not report.get("indices"):
                        unavailable.append({
                            "date": iso,
                            "reason": "官方核心指數缺項，不寫空殼報告",
                            "missing": missing})
                    else:
                        # 以請求日為準落庫，避免 payload 日期漂移冒充
                        save_chip_history({**report, "date": iso},
                                          db_path=db_path)
                        saved.append(iso)
                        if missing:
                            partial.append({"date": iso, "missing": missing})
                if throttle_seconds:
                    time.sleep(throttle_seconds)
        cursor -= timedelta(days=1)
    if saved and not unavailable:
        status = "partial" if partial else "ok"
    elif saved or skipped_existing:
        status = "partial"
    else:
        status = "unavailable"
    return {"status": status, "requested_days": requested,
            "target_trading_days": target, "capped_from": capped_from,
            "examined_trading_days": examined,
            "saved": saved, "partial": partial,
            "skipped_existing": skipped_existing,
            "skipped_attempted": skipped_attempted,
            "unavailable": unavailable,
            "note": ("各區塊以官方端點當下可得範圍為準；VIX 官方月檔"
                     "僅保留近約 3 個月，逾窗列 missing 不補造；"
                     "已存日期不覆寫。")}


# ---------- 每日快照各步驟 ----------

def _step_shareholding(db_path):
    from engines.chip_engine import ChipEngine
    df = ChipEngine._fetch_shareholding_distribution_full(
        use_cache=False, db_path=db_path)
    return {"status": "ok" if not df.empty else "unavailable",
            "rows": len(df)}


def _step_institutional(db_path):
    from engines.chip_engine import ChipEngine
    rank = ChipEngine.get_market_wide_institutional_ranking(
        use_cache=False, db_path=db_path)
    return {"status": rank.get("status"), "date": rank.get("date")}


def _step_chip_daily_history(db_path):
    """當日（最近交易日）盤後籌碼報告 -> chip_daily_history。"""
    from engines.chip_report import latest_chip_report, save_chip_history
    report = latest_chip_report()
    missing = list(report.get("missing") or [])
    if not report.get("indices"):
        return {"status": "unavailable", "date": report.get("date"),
                "missing": missing,
                "detail": "近 7 日無官方核心指數資料，不寫空殼報告。"}
    save_chip_history(report, db_path=db_path)
    return {"status": "partial" if missing else "ok",
            "date": report.get("date"), "missing": missing,
            "missing_reasons": report.get("missing_reasons") or {}}


def _step_valuation(db_path):
    """官方估值全市場快照 -> valuation_snapshots（同日冪等）。

    以快照自身日期（眾數）落庫，官方落後時不冒充執行日；快照無可
    解析日期時明示 unavailable，不以執行日硬湊。收盤價取本機
    stock_prices 同日列（無表/無列時 closes_attached=0 明示）。
    """
    from engines.official_fundamentals import get_valuation_snapshot_all
    from engines.valuation_history import record_valuation_snapshot
    snap_all = get_valuation_snapshot_all()
    if not snap_all:
        return {"status": "unavailable", "rows": 0,
                "detail": "官方估值全表為空（抓取失敗或停用），明示缺項。"}
    dates = [d for d in (_norm_date(v.get("valuation_date"))
                         for v in snap_all.values()
                         if isinstance(v, dict)) if d]
    if not dates:
        return {"status": "unavailable", "rows": 0,
                "detail": "官方估值快照無可解析日期，不以執行日冒充落庫。"}
    record_date = Counter(dates).most_common(1)[0][0]
    closes = {}
    try:
        conn = sqlite3.connect(_resolve_db_path(db_path))
        try:
            closes = {str(c): v for c, v in conn.execute(
                "SELECT ticker, close FROM stock_prices WHERE date=?",
                (record_date,))}
        finally:
            conn.close()
    except sqlite3.Error:
        closes = {}
    rows = {code: {**row, "close": closes.get(str(code))}
            for code, row in snap_all.items() if isinstance(row, dict)}
    result = record_valuation_snapshot(rows, record_date, db_path=db_path)
    status = ("ok" if result["written"] or result["skipped_existing"]
              else "unavailable")
    return {"status": status, "rows": result["total_rows"],
            "closes_attached": sum(1 for r in rows.values()
                                   if r.get("close") is not None),
            **result}


def _step_signal_ledger(db_path):
    """凍結趨勢訊號與對帳各自獨立成敗，回傳 (freeze, reconcile)。"""
    try:
        from engines.signal_ledger import freeze_signals
        from engines.trend_signals import scan_cached_strength
        scan = scan_cached_strength(db_path=db_path)
        rows, sdate = [], None
        if scan is not None and not scan.empty:
            sdate = str(scan["日期"].max())
            rows = [{"code": r["代號"], "score": float(r["trend_score"]),
                     "close_price": float(r["收盤"])}
                    for _, r in scan.iterrows()]
        freeze = (freeze_signals(rows, sdate, db_path=db_path)
                  if rows and sdate else {"status": "no_rows"})
    except _STEP_ERRORS as exc:
        logger.exception("signal ledger freeze failed")
        freeze = _error_result(exc)
    try:
        from engines.signal_ledger import reconcile
        reconcile_result = reconcile(db_path=db_path)
    except _STEP_ERRORS as exc:
        logger.exception("signal ledger reconcile failed")
        reconcile_result = _error_result(exc)
    return freeze, reconcile_result


_REVENUE_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS revenue_snapshots ("
    "revenue_month TEXT NOT NULL, code TEXT NOT NULL, name TEXT,"
    " monthly_revenue_thousand REAL, revenue_mom_pct REAL,"
    " revenue_yoy_pct REAL, revenue_cum_yoy_pct REAL,"
    " recorded_date TEXT, source TEXT,"
    " PRIMARY KEY (revenue_month, code))")


def record_revenue_snapshot(rows, db_path=None, source="official"):
    """月營收快照入 revenue_snapshots（v2.10.2 埋表）。

    rows: parse_revenue_rows 輸出 {code: {...}}；以資料年月落庫、
    同月冪等不覆寫，供日後營收驚喜/連續成長計算累積歷史。
    官方端點只有最新一期，不回補編造。
    """
    conn = _connect(db_path)
    try:
        conn.execute(_REVENUE_SCHEMA)
        n = 0
        for code, r in (rows or {}).items():
            month = (r or {}).get("revenue_month")
            if not month:
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO revenue_snapshots VALUES "
                "(?,?,?,?,?,?,?,?,?)",
                (str(month), str(code), r.get("name"),
                 r.get("monthly_revenue_thousand"),
                 r.get("revenue_mom_pct"), r.get("revenue_yoy_pct"),
                 r.get("revenue_cum_yoy_pct"),
                 date.today().isoformat(), source))
            n += cur.rowcount
        conn.commit()
        months = conn.execute(
            "SELECT COUNT(DISTINCT revenue_month) FROM revenue_snapshots"
        ).fetchone()[0]
    finally:
        conn.close()
    return {"status": "ok", "inserted": n, "months_accumulated": months}


def _step_revenue_snapshot(db_path=None):
    from engines.official_fundamentals import (_fetch_json, _TPEX, _TWSE,
                                              parse_revenue_rows)
    merged = {}
    for url in (f"{_TWSE}/opendata/t187ap05_L",
                f"{_TPEX}/mopsfin_t187ap05_O"):
        try:
            for k, v in parse_revenue_rows(_fetch_json(url)).items():
                merged.setdefault(k, v)
        except _STEP_ERRORS:
            logger.exception("月營收快照抓取失敗：%s", url)
    if not merged:
        return {"status": "unavailable", "detail": "月營收官方表無資料"}
    return record_revenue_snapshot(merged, db_path=db_path)


def run_daily_snapshots(db_path=None,
                        chip_backfill_days=DEFAULT_CHIP_BACKFILL_DAYS) -> dict:
    """每日快照統一入口：各步驟獨立成敗，結果逐鍵明示。

    chip_backfill_days：chip 歷史缺口回補視窗（交易日，預設 5；
    已存跳過、當日已嘗試日期不重抓；0 停用並明示 skipped）。
    """
    result = {}
    steps = (
        ("shareholding", lambda: _step_shareholding(db_path)),
        ("institutional", lambda: _step_institutional(db_path)),
        ("chip_daily_history", lambda: _step_chip_daily_history(db_path)),
    )
    for key, step in steps:
        try:
            result[key] = step()
        except _STEP_ERRORS as exc:
            logger.exception("%s snapshot failed", key)
            result[key] = _error_result(exc)
    if chip_backfill_days and int(chip_backfill_days) > 0:
        chip = result.get("chip_daily_history") or {}
        # 當日報告已嘗試但未落庫的日期不重抓（避免同日雙倍請求）
        skip = ({chip.get("date") or date.today().isoformat()}
                if chip.get("status") not in ("ok", "partial") else set())
        try:
            result["chip_backfill"] = backfill_chip_history(
                int(chip_backfill_days), db_path=db_path, skip_dates=skip)
        except _STEP_ERRORS as exc:
            logger.exception("chip backfill failed")
            result["chip_backfill"] = _error_result(exc)
    else:
        result["chip_backfill"] = {"status": "skipped",
                                   "detail": "chip_backfill_days=0 已停用回補。"}
    steps = (
        ("valuation", lambda: _step_valuation(db_path)),
        ("qfii_snapshots", lambda: _step_board_snapshot("qfii", db_path)),
        ("sbl_snapshots", lambda: _step_board_snapshot("sbl", db_path)),
        ("revenue_snapshots", lambda: _step_revenue_snapshot(db_path)),
    )
    for key, step in steps:
        try:
            result[key] = step()
        except _STEP_ERRORS as exc:
            logger.exception("%s snapshot failed", key)
            result[key] = _error_result(exc)
    result["signal_ledger"], result["reconcile"] = \
        _step_signal_ledger(db_path)
    return result
