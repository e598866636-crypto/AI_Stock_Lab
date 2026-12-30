# -*- coding: utf-8
"""Scheduled, auditable market-data ingestion for TQAI Pro.

The engine refreshes official listing metadata, daily OHLCV in rotating batches,
Taiwan weighted index history, TDCC shareholding snapshots (when due), and local
ETF-event classifications. It never fabricates missing data. Historical OHLCV is
saved as completed daily bars only; partial/current intraday candles are excluded.
"""
from __future__ import annotations

import json
import math
import os
import numpy as np
import sqlite3
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

try:
    from zoneinfo import ZoneInfo
    TAIPEI_TZ = ZoneInfo("Asia/Taipei")
except Exception:  # pragma: no cover - only used on unusual Python installations
    TAIPEI_TZ = None

try:
    import yfinance as yf
except ImportError:  # Allow the app, offline diagnostics, and mocked tests to load.
    yf = None

from engines.logging_config import get_logger
logger = get_logger(__name__)
from engines.db_engine import DatabaseEngine
from engines.yf_error_capture import capture_yf_errors, hidden_error, is_rate_limited


ProgressCallback = Optional[Callable[[Dict[str, Any]], None]]


class AutoDataSyncEngine:
    DEFAULT_DB_PATH = DatabaseEngine.DEFAULT_DB_PATH
    DEFAULT_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    LOGIC_VERSION = 111  # v2.11.3 同步狀態依歷史回填＋台北時間統一
    DEEP_BARS_MIN = 120  # 榜單納入門檻；低於此視為淺層須加深
    DOWNLOAD_WORKERS = 4  # 批次並行下載上限（寫入仍串行，防限速）
    DEFAULT_BATCH_SIZE = 25
    DEFAULT_MAX_TICKERS = 450
    DEFAULT_REQUEST_PAUSE_SECONDS = 0.5
    STALE_PRIORITY_AGE_DAYS = 4
    BENCHMARK_SYMBOLS = ("^TWII",)
    DIRECTORY_REFRESH_HOURS = 24
    SHAREHOLDING_REFRESH_DAYS = 6
    LOCK_NAME = "auto_data_sync"
    LOCK_TTL_HOURS = 6

    @classmethod
    def _now(cls) -> datetime:
        return datetime.now(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else datetime.now()

    @classmethod
    def _db_conn(cls, db_path: Optional[str] = None):
        return DatabaseEngine.get_connection(db_path or cls.DEFAULT_DB_PATH)

    @classmethod
    def _ensure_schema(cls, db_path: Optional[str] = None) -> None:
        conn = cls._db_conn(db_path)
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS auto_sync_config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auto_sync_runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    trigger_type TEXT NOT NULL,
                    profile TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary_json TEXT,
                    error_summary TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_auto_sync_runs_started
                    ON auto_sync_runs(started_at DESC);
                CREATE TABLE IF NOT EXISTS auto_sync_lock (
                    lock_name TEXT PRIMARY KEY,
                    owner TEXT NOT NULL,
                    acquired_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
            """)
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _get_config(cls, key: str, default: str = "", db_path: Optional[str] = None) -> str:
        cls._ensure_schema(db_path)
        conn = cls._db_conn(db_path)
        try:
            row = conn.execute("SELECT value FROM auto_sync_config WHERE key=?", (key,)).fetchone()
            return str(row[0]) if row else str(default)
        finally:
            conn.close()

    @classmethod
    def _set_config(cls, key: str, value: Any, db_path: Optional[str] = None) -> None:
        cls._ensure_schema(db_path)
        conn = cls._db_conn(db_path)
        try:
            conn.execute("""INSERT INTO auto_sync_config(key,value,updated_at) VALUES(?,?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                (key, str(value), cls._now().isoformat(timespec="seconds")))
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _acquire_lock(cls, owner: str, db_path: Optional[str] = None) -> bool:
        cls._ensure_schema(db_path)
        now = cls._now()
        expiry = now + timedelta(hours=cls.LOCK_TTL_HOURS)
        conn = cls._db_conn(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT owner, expires_at FROM auto_sync_lock WHERE lock_name=?",
                               (cls.LOCK_NAME,)).fetchone()
            active = False
            if row:
                try:
                    active = datetime.fromisoformat(row[1]) > now
                except Exception:
                    active = False
            if active and row[0] != owner:
                conn.rollback()
                return False
            conn.execute("""INSERT INTO auto_sync_lock(lock_name,owner,acquired_at,expires_at)
                VALUES(?,?,?,?) ON CONFLICT(lock_name) DO UPDATE SET
                owner=excluded.owner, acquired_at=excluded.acquired_at, expires_at=excluded.expires_at""",
                (cls.LOCK_NAME, owner, now.isoformat(timespec="seconds"), expiry.isoformat(timespec="seconds")))
            conn.commit()
            return True
        finally:
            conn.close()

    @classmethod
    def _refresh_lock(cls, owner: str, db_path: Optional[str] = None) -> None:
        now = cls._now()
        expiry = now + timedelta(hours=cls.LOCK_TTL_HOURS)
        conn = cls._db_conn(db_path)
        try:
            conn.execute("UPDATE auto_sync_lock SET expires_at=? WHERE lock_name=? AND owner=?",
                          (expiry.isoformat(timespec="seconds"), cls.LOCK_NAME, owner))
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _release_lock(cls, owner: str, db_path: Optional[str] = None) -> None:
        conn = cls._db_conn(db_path)
        try:
            conn.execute("DELETE FROM auto_sync_lock WHERE lock_name=? AND owner=?", (cls.LOCK_NAME, owner))
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _insert_run(cls, run_id: str, trigger_type: str, profile: str, db_path: Optional[str] = None) -> None:
        now = cls._now().isoformat(timespec="seconds")
        conn = cls._db_conn(db_path)
        try:
            conn.execute("INSERT INTO auto_sync_runs(run_id,started_at,trigger_type,profile,status) VALUES(?,?,?,?,?)",
                         (run_id, now, trigger_type, profile, "running"))
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def _finish_run(cls, run_id: str, status: str, summary: Dict[str, Any],
                    error_summary: Optional[str] = None, db_path: Optional[str] = None) -> None:
        conn = cls._db_conn(db_path)
        try:
            conn.execute("UPDATE auto_sync_runs SET finished_at=?, status=?, summary_json=?, error_summary=? WHERE run_id=?",
                         (cls._now().isoformat(timespec="seconds"), status,
                          json.dumps(summary, ensure_ascii=False, default=str), error_summary, run_id))
            conn.commit()
        finally:
            conn.close()

    @classmethod
    def get_run_history(cls, limit: int = 20, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
        cls._ensure_schema(db_path)
        conn = cls._db_conn(db_path)
        try:
            rows = conn.execute("""SELECT run_id,started_at,finished_at,trigger_type,profile,status,summary_json,error_summary
                FROM auto_sync_runs ORDER BY started_at DESC LIMIT ?""", (max(1, min(int(limit), 500)),)).fetchall()
            out = []
            for row in rows:
                try:
                    summary = json.loads(row[6] or "{}")
                except Exception:
                    summary = {}
                out.append({"run_id": row[0], "started_at": row[1], "finished_at": row[2],
                            "trigger_type": row[3], "profile": row[4], "status": row[5],
                            "summary": summary, "error_summary": row[7]})
            return out
        finally:
            conn.close()

    @classmethod
    def get_latest_run(cls, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
        runs = cls.get_run_history(limit=1, db_path=db_path)
        return runs[0] if runs else None

    @classmethod
    def backfill_source_success_from_history(cls, db_path: Optional[str] = None) -> list:
        """v2.11.3 啟動/讀取時依既有同步歷史回填來源成功紀錄。

        舊版 degraded 不寫 last_success，新版部署後若未觸發同步，
        「尚無成功紀錄」與歷史 DEGRADED 會永久殘留。本方法掃描
        auto_sync_runs：來源在某次執行有實際成功（個股日K updated>0、
        其他來源 status ok/skipped）而 data_source_sync 缺
        last_success 時，以該次 finished_at（台北時間）回填
        last_success/record_count/source_data_date；個股日K該次
        失敗 0 檔且現狀態 degraded 時一併重算為 ok（歷史 DEGRADED
        可能來自其他來源/品質，不再冒充個股日K異常）。只補缺、
        不覆蓋既有成功紀錄，冪等。回傳回填的 source_key 清單。"""
        cls._ensure_schema(db_path)
        mapping = {"stock_prices": "auto_stock_prices",
                   "benchmark": "auto_benchmark_prices",
                   "shareholding": "tdcc_shareholding",
                   "macro_snapshot": "macro_snapshot",
                   "watchlist_news": "watchlist_news",
                   "stock_directory": "stock_directory"}
        try:
            runs = cls.get_run_history(limit=50, db_path=db_path)
        except Exception:
            return []
        if not runs:
            return []
        conn = cls._db_conn(db_path)
        filled = []
        try:
            existing = {str(r[0]): {"status": r[1], "last_success_at": r[2]}
                        for r in conn.execute(
                            "SELECT source_key,status,last_success_at "
                            "FROM data_source_sync").fetchall()}
            # 由新到舊找每個來源最近一次實際成功
            found = {}
            for run in runs:
                finished = run.get("finished_at") or run.get("started_at")
                sources = (run.get("summary") or {}).get("sources") or {}
                for run_key, source_key in mapping.items():
                    if source_key in found or not isinstance(sources.get(run_key), dict):
                        continue
                    src = sources[run_key]
                    if run_key == "stock_prices":
                        updated = int(src.get("updated") or 0)
                        failed = len(src.get("failed") or []) if isinstance(src.get("failed"), list) else 0
                        if updated <= 0:
                            continue
                        found[source_key] = {"finished_at": finished,
                                             "record_count": updated,
                                             "source_data_date": src.get("latest_data_date"),
                                             "clean": failed == 0}
                    elif str(src.get("status") or "").lower() in {"ok", "skipped"}:
                        found[source_key] = {
                            "finished_at": finished,
                            "record_count": next((src.get(k) for k in
                                                  ("record_count", "rows", "raw_rows", "fetched")
                                                  if src.get(k) is not None), None),
                            "source_data_date": src.get("source_data_date") or src.get("latest_data_date"),
                            "clean": True}
            for source_key, info in found.items():
                meta = existing.get(source_key)
                if meta is None:
                    conn.execute(
                        "INSERT INTO data_source_sync(source_key,status,last_attempt_at,"
                        "last_success_at,record_count,source_data_date,message) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (source_key, "ok" if info["clean"] else "degraded",
                         info["finished_at"], info["finished_at"],
                         info["record_count"], info["source_data_date"],
                         "依既有同步歷史回填成功紀錄（v2.11.3，未重新同步）"))
                    filled.append(source_key)
                elif not meta.get("last_success_at"):
                    new_status = ("ok" if info["clean"] and
                                  str(meta.get("status") or "").lower() in
                                  {"degraded", "partial", "unknown", ""}
                                  else meta.get("status"))
                    conn.execute(
                        "UPDATE data_source_sync SET status=?, last_success_at=?, "
                        "record_count=COALESCE(record_count,?), "
                        "source_data_date=COALESCE(source_data_date,?), "
                        "message=COALESCE(message,'') || '｜依既有同步歷史回填"
                        "成功紀錄（v2.11.3，未重新同步）' WHERE source_key=?",
                        (new_status, info["finished_at"], info["record_count"],
                         info["source_data_date"], source_key))
                    filled.append(source_key)
            if filled:
                conn.commit()
            return filled
        finally:
            conn.close()

    @classmethod
    def get_pipeline_health(cls, db_path: Optional[str] = None,
                            now: Optional[datetime] = None) -> Dict[str, Any]:
        """Return source freshness and coverage separately from the last-run status.

        `last_success_at` describes when we fetched something successfully;
        `source_data_date` describes the data's own date. They are not interchangeable.
        """
        cls._ensure_schema(db_path)
        # 讀取時回收逾時 running 殘留 → interrupted（冪等、getattr 守衛
        # 熱重載舊 db_engine）；未逾時者可能真的在跑，不動。
        _recover = getattr(DatabaseEngine, "recover_stale_running_syncs", None)
        if callable(_recover):
            try:
                # v2.11.3 起 last_attempt_at 統一台北時間，回收同鐘比較。
                _recover(db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)
        # v2.11.3：新版未觸發同步時，依既有歷史回填成功紀錄，
        # 不讓舊 DEGRADED／尚無成功紀錄永久殘留。
        try:
            cls.backfill_source_success_from_history(db_path=db_path)
        except Exception:
            logger.exception('suppressed exception in %s', __name__)
        now = now if isinstance(now, datetime) else cls._now()
        if now.tzinfo is not None:
            now = (now.astimezone(TAIPEI_TZ).replace(tzinfo=None)
                   if TAIPEI_TZ else now.replace(tzinfo=None))
        frame = DatabaseEngine.load_data_source_sync(db_path=db_path)
        meta_by_key = {}
        if not frame.empty and "source_key" in frame.columns:
            for _, row in frame.iterrows():
                meta_by_key[str(row.get("source_key"))] = row.to_dict()

        def parse_dt(value):
            try:
                text = str(value or "").strip()
                if not text or text.lower() in {"none", "nan", "nat"}:
                    return None
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else parsed.replace(tzinfo=None)
                return parsed
            except Exception:
                return None

        def parse_date(value):
            try:
                text = str(value or "").strip()[:10]
                if not text or text.lower() in {"none", "nan", "nat"}:
                    return None
                return date.fromisoformat(text)
            except Exception:
                return None

        # due_hours controls sync cadence. source_date_stale_days independently
        # checks the freshness of the fetched dataset when the source supplies a date.
        policies = [
            ("stock_directory", "官方證券名錄", "TWSE ISIN", 24, 7, "名錄缺失或超過 24 小時未成功同步", "本地觀測日期；官方頁未提供可靠發布時間"),
            ("stock_directory_etf_types", "官方證券種類／ETF 分類", "TWSE ISIN 證券種類表", 24, 7, "ETF 官方分類尚未成功更新", "本地觀測日期；分類未知不等於非 ETF"),
            ("auto_stock_prices", "個股歷史日 K", "Yahoo Finance / yfinance（調整後 OHLC）", 24, 7, "檢查失敗代碼，重試行情同步", "供應商返回之日 K 日期；非交易所官方驗證日"),
            ("auto_benchmark_prices", "加權指數日 K", "Yahoo Finance / yfinance（調整後 OHLC）", 24, 7, "重新抓取 ^TWII 並檢查最新日期", "供應商返回之指數 K 日期；非即時報價"),
            ("macro_snapshot", "總經代理指標", "Yahoo Finance / yfinance", 6, 14, "檢查失敗的總經代碼並重試", "各代理商品最後可取得的觀測日，可能不同"),
            ("watchlist_news", "自選股新聞", "Google News RSS", 12, None, "檢查追蹤清單與新聞來源狀態", "RSS 不保證提供單一資料日期"),
            ("tdcc_shareholding", "集保持股快照", "TDCC 公開資料", 24 * 6, 14, "確認最新週資料日期並重試 TDCC 同步", "TDCC 快照日期"),
        ]
        sources = []
        for key, label, provider, due_hours, source_stale_days, action, date_semantics in policies:
            meta = meta_by_key.get(key, {})
            raw_status = str(meta.get("status") or "unknown").lower()
            last_attempt = parse_dt(meta.get("last_attempt_at"))
            last_success = parse_dt(meta.get("last_success_at"))
            source_date = parse_date(meta.get("source_data_date"))
            success_age_hours = ((now - last_success).total_seconds() / 3600) if last_success else None
            source_age_days = ((now.date() - source_date).days) if source_date else None
            if raw_status in {"error", "failed"}:
                state = "error"
            elif raw_status in {"degraded", "partial"}:
                state = "degraded"
            elif raw_status == "running":
                state = "running"
            elif raw_status == "interrupted":
                # 中斷已明示回收，不永久 DEGRADED；名錄為空時下方另判
                # blocked，本機資料新鮮度仍由 source_date 呈現。
                state = "interrupted"
            elif raw_status == "skipped_stale_source":
                # 來源最新日落後本機、拒絕覆寫屬正常保護，非同步失敗；
                # 但本機日期本身已過期時仍誠實判 stale，不以跳過掩蓋老化。
                if source_stale_days is not None and source_age_days is not None and \
                        (source_age_days < 0 or source_age_days > source_stale_days):
                    state = "stale"
                else:
                    state = "skipped_stale_source"
            elif last_success is None:
                state = "unknown"
            elif source_stale_days is not None and source_age_days is not None and (source_age_days < 0 or source_age_days > source_stale_days):
                # Source data age takes priority over ingestion recency: a recent request
                # that returned old data is still stale, not merely due for another sync.
                state = "stale"
            elif success_age_hours is not None and success_age_hours > due_hours:
                state = "due"
            else:
                state = "fresh"
            # For source keys with an explicit row but no recorded last-success date,
            # do not infer success from an `ok` status alone.
            sources.append({
                "source_key": key, "label": label, "provider": provider,
                "source_date_semantics": date_semantics,
                "status": state, "recorded_status": raw_status,
                "last_attempt_at": str(meta.get("last_attempt_at") or "") or None,
                "last_success_at": str(meta.get("last_success_at") or "") or None,
                "source_data_date": source_date.isoformat() if source_date else None,
                "success_age_hours": round(success_age_hours, 1) if success_age_hours is not None else None,
                "source_age_days": source_age_days,
                "record_count": meta.get("record_count"),
                "message": str(meta.get("message") or ""),
                "recommended_action": action,
            })

        conn = cls._db_conn(db_path)
        coverage: Dict[str, Any] = {}
        try:
            table_names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "stock_directory" in table_names:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_directory)").fetchall()}
                if "code" in cols:
                    coverage["directory_count"] = int(conn.execute("SELECT COUNT(DISTINCT code) FROM stock_directory").fetchone()[0] or 0)
                else:
                    coverage["directory_count"] = 0
                if "etf_classification_status" in cols:
                    coverage["etf_official_count"] = int(conn.execute("SELECT COUNT(*) FROM stock_directory WHERE etf_classification_status='official'").fetchone()[0] or 0)
                    coverage["etf_unknown_count"] = int(conn.execute("SELECT COUNT(*) FROM stock_directory WHERE COALESCE(etf_classification_status,'unknown')!='official'").fetchone()[0] or 0)
                else:
                    coverage["etf_official_count"] = 0
                    coverage["etf_unknown_count"] = coverage.get("directory_count", 0)
            else:
                coverage.update({"directory_count": 0, "etf_official_count": 0, "etf_unknown_count": 0})

            if "stock_prices" in table_names:
                price_cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
                required = {"ticker", "date", "open", "high", "low", "close", "volume"}
                missing_price_cols = sorted(required - price_cols)
                if missing_price_cols:
                    coverage["price_schema_missing_columns"] = missing_price_cols
                coverage["price_row_count"] = int(conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0] or 0)

                if {"ticker", "date"}.issubset(price_cols):
                    price_date_rows = conn.execute("SELECT ticker, date FROM stock_prices").fetchall()
                    latest_by_ticker: Dict[str, date] = {}
                    latest_stock_dates: List[date] = []
                    benchmark_dates: List[date] = []
                    parsed_date_rows: List[Tuple[str, Optional[date]]] = []
                    for raw_ticker, raw_date in price_date_rows:
                        ticker = str(raw_ticker or "")
                        parsed_date = parse_date(raw_date)
                        parsed_date_rows.append((ticker, parsed_date))
                        if parsed_date is None:
                            continue
                        if ticker == "^TWII":
                            benchmark_dates.append(parsed_date)
                        elif not ticker.startswith("^"):
                            old = latest_by_ticker.get(ticker)
                            if old is None or parsed_date > old:
                                latest_by_ticker[ticker] = parsed_date
                    latest_stock_dates = list(latest_by_ticker.values())
                    benchmark_date = max(benchmark_dates) if benchmark_dates else None
                    as_of_date = now.date()
                    cutoff_date = as_of_date - timedelta(days=7)
                    coverage["price_ticker_count"] = len(latest_by_ticker)
                    # A ticker containing only malformed dates has no valid latest bar and is stale.
                    stock_tickers_all = {t for t, _d in parsed_date_rows if t and not t.startswith("^")}
                    coverage["price_stale_ticker_count"] = sum(
                        1 for ticker in stock_tickers_all
                        if ticker not in latest_by_ticker
                        or latest_by_ticker[ticker] < cutoff_date
                        or latest_by_ticker[ticker] > as_of_date)
                    coverage["price_future_ticker_count"] = sum(1 for d in latest_stock_dates if d > as_of_date)
                    coverage["price_latest_date"] = max(latest_stock_dates).isoformat() if latest_stock_dates else None
                    coverage["benchmark_latest_date"] = benchmark_date.isoformat() if benchmark_date else None
                    coverage["price_lagging_benchmark_count"] = sum(
                        1 for ticker in stock_tickers_all
                        if benchmark_date and (ticker not in latest_by_ticker or latest_by_ticker[ticker] < benchmark_date))
                    coverage["price_future_rows"] = sum(1 for _ticker, parsed_date in parsed_date_rows
                                                          if parsed_date is not None and parsed_date > as_of_date)
                    coverage["price_invalid_date_rows"] = sum(1 for _ticker, parsed_date in parsed_date_rows if parsed_date is None)
                else:
                    coverage.update({"price_ticker_count": 0, "price_stale_ticker_count": 0,
                        "price_future_ticker_count": 0, "price_latest_date": None,
                        "benchmark_latest_date": None, "price_lagging_benchmark_count": 0,
                        "price_future_rows": 0, "price_invalid_date_rows": None})

                if {"ticker", "date"}.issubset(price_cols):
                    duplicate_groups = conn.execute("""SELECT COUNT(*) FROM (
                        SELECT ticker, date FROM stock_prices GROUP BY ticker, date HAVING COUNT(*) > 1
                    )""").fetchone()
                    duplicate_extras = conn.execute("""SELECT COALESCE(SUM(n-1), 0) FROM (
                        SELECT COUNT(*) AS n FROM stock_prices GROUP BY ticker, date HAVING COUNT(*) > 1
                    )""").fetchone()
                    coverage["price_duplicate_key_groups"] = int(duplicate_groups[0] or 0)
                    coverage["price_duplicate_extra_rows"] = int(duplicate_extras[0] or 0)
                else:
                    coverage["price_duplicate_key_groups"] = None
                    coverage["price_duplicate_extra_rows"] = None

                if {"open", "high", "low", "close", "volume"}.issubset(price_cols):
                    invalid_sql = """SELECT COUNT(*) FROM stock_prices WHERE
                        open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL OR
                        CAST(open AS REAL)<=0 OR CAST(high AS REAL)<=0 OR CAST(low AS REAL)<=0 OR CAST(close AS REAL)<=0 OR CAST(volume AS REAL)<0 OR
                        ABS(CAST(open AS REAL))>1.0e100 OR ABS(CAST(high AS REAL))>1.0e100 OR
                        ABS(CAST(low AS REAL))>1.0e100 OR ABS(CAST(close AS REAL))>1.0e100 OR ABS(CAST(volume AS REAL))>1.0e100 OR
                        CAST(high AS REAL) < MAX(CAST(open AS REAL), CAST(close AS REAL), CAST(low AS REAL)) OR
                        CAST(low AS REAL) > MIN(CAST(open AS REAL), CAST(close AS REAL), CAST(high AS REAL))"""
                    coverage["price_invalid_ohlcv_rows"] = int(conn.execute(invalid_sql).fetchone()[0] or 0)
                else:
                    coverage["price_invalid_ohlcv_rows"] = None
                if "is_intraday_estimate" in price_cols:
                    coverage["price_intraday_estimate_rows"] = int(conn.execute(
                        "SELECT COUNT(*) FROM stock_prices WHERE COALESCE(is_intraday_estimate,0)<>0"
                    ).fetchone()[0] or 0)
                else:
                    coverage["price_intraday_estimate_rows"] = None
            else:
                coverage.update({"price_ticker_count": 0, "price_stale_ticker_count": 0, "price_latest_date": None,
                                 "benchmark_latest_date": None, "price_lagging_benchmark_count": 0, "price_row_count": 0,
                                 "price_future_ticker_count": 0, "price_future_rows": 0,
                                 "price_invalid_date_rows": 0, "price_intraday_estimate_rows": 0,
                                 "price_duplicate_key_groups": 0, "price_duplicate_extra_rows": 0,
                                 "price_invalid_ohlcv_rows": 0})

            if "shareholding_snapshot_history" in table_names:
                row = conn.execute("SELECT COUNT(*), COUNT(DISTINCT code), MAX(date) FROM shareholding_snapshot_history").fetchone()
                coverage["shareholding_snapshot_rows"] = int(row[0] or 0)
                coverage["shareholding_snapshot_tickers"] = int(row[1] or 0)
                coverage["shareholding_latest_date"] = row[2]
            else:
                coverage.update({"shareholding_snapshot_rows": 0, "shareholding_snapshot_tickers": 0, "shareholding_latest_date": None})
        finally:
            conn.close()

        # A recent successful batch is not proof that the entire universe is fresh.
        price_item = next((s for s in sources if s["source_key"] == "auto_stock_prices"), None)
        price_quality_issues = any(int(coverage.get(key, 0) or 0) > 0 for key in (
            "price_stale_ticker_count", "price_future_rows", "price_invalid_date_rows",
            "price_duplicate_key_groups", "price_invalid_ohlcv_rows", "price_intraday_estimate_rows"))
        price_quality_issues = price_quality_issues or bool(coverage.get("price_schema_missing_columns")) or (
            "price_invalid_ohlcv_rows" in coverage and coverage.get("price_invalid_ohlcv_rows") is None)
        if price_item and price_quality_issues and price_item["status"] not in {"error", "blocked", "stale"}:
            price_item["status"] = "degraded"
            issue_bits = []
            if coverage.get("price_stale_ticker_count", 0):
                issue_bits.append(f"{coverage['price_stale_ticker_count']} 檔過期／日期異常")
            if coverage.get("price_future_rows", 0):
                issue_bits.append(f"{coverage['price_future_rows']} 筆未來日期")
            if coverage.get("price_invalid_date_rows", 0):
                issue_bits.append(f"{coverage['price_invalid_date_rows']} 筆無效日期")
            if coverage.get("price_intraday_estimate_rows", 0):
                issue_bits.append(f"{coverage['price_intraday_estimate_rows']} 筆盤中估計 K")
            if coverage.get("price_schema_missing_columns"):
                issue_bits.append("行情表缺必要欄位")
            if coverage.get("price_duplicate_key_groups", 0):
                issue_bits.append(f"{coverage['price_duplicate_key_groups']} 組重複主鍵")
            if coverage.get("price_invalid_ohlcv_rows", 0):
                issue_bits.append(f"{coverage['price_invalid_ohlcv_rows']} 筆無效 OHLCV")
            price_item["recommended_action"] = "行情檢查：" + "、".join(issue_bits) + "；請執行資料診斷與輪替更新"
        if coverage.get("directory_count", 0) == 0:
            row = next((s for s in sources if s["source_key"] == "stock_directory"), None)
            if row:
                row["status"] = "blocked"
                row["recommended_action"] = "先同步官方股票名錄，不能把空名錄解讀為全市場沒有股票"
        return {"checked_at": now.isoformat(timespec="seconds"), "sources": sources, "coverage": coverage}

    @classmethod
    def _source_meta(cls, source_key: str, db_path: Optional[str] = None) -> Dict[str, Any]:
        try:
            frame = DatabaseEngine.load_data_source_sync(db_path=db_path)
            if frame.empty:
                return {}
            selected = frame[frame["source_key"].astype(str) == source_key]
            return selected.iloc[0].to_dict() if not selected.empty else {}
        except Exception:
            return {}

    @classmethod
    def _is_due(cls, source_key: str, max_age: timedelta, db_path: Optional[str] = None) -> bool:
        meta = cls._source_meta(source_key, db_path)
        last_success = meta.get("last_success_at")
        # A recent failed/degraded attempt must be retryable; do not let an older
        # success suppress recovery attempts for the whole cooldown window.
        if meta and str(meta.get("status", "")).lower() not in {"ok", "skipped"}:
            return True
        if not last_success:
            return True
        try:
            last_dt = datetime.fromisoformat(str(last_success)).replace(tzinfo=None)
            return cls._now() - last_dt >= max_age
        except Exception:
            return True

    @classmethod
    def _latest_price_dates(cls, tickers: Sequence[str], db_path: Optional[str] = None) -> Dict[str, str]:
        if not tickers:
            return {}
        result: Dict[str, str] = {}
        conn = cls._db_conn(db_path)
        try:
            # SQLite parameter count is kept below conservative limits by query chunks.
            for offset in range(0, len(tickers), 500):
                chunk = list(tickers[offset:offset + 500])
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(f"SELECT ticker, MAX(date) FROM stock_prices WHERE ticker IN ({ph}) GROUP BY ticker", chunk).fetchall()
                result.update({str(t): str(d) for t, d in rows if d})
        finally:
            conn.close()
        return result

    @classmethod
    def _price_depths(cls, tickers: Sequence[str], db_path: Optional[str] = None) -> Dict[str, int]:
        """v2.11.0 每檔 K 線根數（深度）。官方補K一檔一列的淺層檔
        最新日雖新鮮、根數卻 <120，榜單無法納入，必須加深。"""
        if not tickers:
            return {}
        result: Dict[str, int] = {}
        conn = cls._db_conn(db_path)
        try:
            for offset in range(0, len(tickers), 500):
                chunk = list(tickers[offset:offset + 500])
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT ticker, COUNT(*) FROM stock_prices WHERE ticker IN ({ph}) GROUP BY ticker",
                    chunk).fetchall()
                result.update({str(t): int(c) for t, c in rows})
        finally:
            conn.close()
        return result

    @classmethod
    def _universe(cls, universe: str, db_path: Optional[str] = None) -> List[Dict[str, str]]:
        """Return canonical DB ticker + Yahoo symbol. All-universe mode excludes emerging market by design."""
        if universe == "directory":
            directory = DatabaseEngine.load_stock_directory(db_path=db_path)
            if directory.empty:
                return []
            rows = []
            for _, row in directory.iterrows():
                market = str(row.get("market", "")).lower()
                if market not in {"listed", "otc"}:
                    continue
                code = str(row.get("code", "")).strip().upper()
                if not code or code.lower() in {"nan", "none"}:
                    continue
                suffix = str(row.get("yf_suffix", "") or "").strip()
                if suffix.lower() in {"nan", "none", "null"}:
                    suffix = ".TW" if market == "listed" else ".TWO"
                symbol = code if code.endswith((".TW", ".TWO")) else code + suffix
                rows.append({"ticker": code, "symbol": symbol, "name": str(row.get("name", "") or ""), "is_etf": row.get("is_etf")})
            return sorted({r["ticker"]: r for r in rows}.values(), key=lambda x: x["ticker"])
        if universe == "watchlist":
            frame = DatabaseEngine.list_watchlist(db_path=db_path)
            if frame.empty:
                return []
            directory = DatabaseEngine.load_stock_directory(db_path=db_path)
            map_suffix = {}
            if not directory.empty:
                for _, row in directory.iterrows():
                    market = str(row.get("market", "")).lower()
                    map_suffix[str(row.get("code", "")).strip().upper()] = str(row.get("yf_suffix") or (".TW" if market == "listed" else ".TWO"))
            rows = []
            for value in frame["ticker"].astype(str):
                code = value.strip().upper()
                if not code:
                    continue
                if code.endswith((".TW", ".TWO")) or code.startswith("^"):
                    rows.append({"ticker": code, "symbol": code, "name": ""})
                else:
                    rows.append({"ticker": code, "symbol": code + map_suffix.get(code, ".TW"), "name": ""})
            return sorted({r["ticker"]: r for r in rows}.values(), key=lambda x: x["ticker"])
        if universe == "cached":
            conn = cls._db_conn(db_path)
            try:
                rows = conn.execute("SELECT DISTINCT ticker FROM stock_prices WHERE ticker NOT LIKE '^%' ORDER BY ticker").fetchall()
                out = []
                dir_df = DatabaseEngine.load_stock_directory(db_path=db_path)
                names = {str(r.get("code")): r for _, r in dir_df.iterrows()} if not dir_df.empty else {}
                for item in rows:
                    code = str(item[0])
                    row = names.get(code)
                    symbol = code + str(row.get("yf_suffix") or (".TW" if str(row.get("market")) == "listed" else ".TWO")) if row is not None else code
                    out.append({"ticker": code, "symbol": symbol, "name": str(row.get("name", "")) if row is not None else ""})
                return out
            finally:
                conn.close()
        raise ValueError(f"不支援的 universe：{universe}")

    @classmethod
    def _rotate_universe(cls, items: List[Dict[str, str]], universe: str, max_tickers: int,
                         db_path: Optional[str] = None) -> Tuple[List[Dict[str, str]], Dict[str, int]]:
        if not items:
            return [], {"universe_size": 0, "cursor_start": 0, "cursor_end": 0}
        maximum = max(1, min(int(max_tickers), len(items)))
        key = f"price_cursor:{universe}"
        try:
            cursor = int(cls._get_config(key, "0", db_path)) % len(items)
        except Exception:
            cursor = 0
        end = cursor + maximum
        if end <= len(items):
            selected = items[cursor:end]
        else:
            selected = items[cursor:] + items[:end - len(items)]
        cls._set_config(key, str(end % len(items)), db_path)
        return selected, {"universe_size": len(items), "cursor_start": cursor, "cursor_end": end % len(items)}

    @classmethod
    def _rotated_order(cls, items: List[Dict[str, str]], universe: str, advance: int,
                       db_path: Optional[str] = None) -> Tuple[List[Dict[str, str]], Dict[str, int]]:
        """Return a full circular order while advancing a bounded fair cursor.

        Unlike slicing a fixed window before checking freshness, this lets stale/missing
        tickers anywhere in the universe be selected first without starving the rest.
        The cursor still advances across the full universe on every run.
        """
        if not items:
            return [], {"universe_size": 0, "cursor_start": 0, "cursor_end": 0}
        key = f"price_cursor:{universe}"
        try:
            cursor = int(cls._get_config(key, "0", db_path)) % len(items)
        except Exception:
            cursor = 0
        ordered = items[cursor:] + items[:cursor]
        step = max(1, int(advance)) % len(items)
        next_cursor = (cursor + step) % len(items)
        cls._set_config(key, str(next_cursor), db_path)
        return ordered, {"universe_size": len(items), "cursor_start": cursor, "cursor_end": next_cursor}

    @classmethod
    def _needs_refresh(cls, item: Dict[str, str], latest_dates: Dict[str, str],
                       as_of: Optional[date] = None,
                       depths: Optional[Dict[str, int]] = None) -> bool:
        """Missing, shallow (<120 bars) or ageing bars are prioritized."""
        ticker = str(item.get("ticker", ""))
        latest = latest_dates.get(ticker)
        if not latest:
            return True
        if depths is not None and int(depths.get(ticker, 0)) < cls.DEEP_BARS_MIN:
            return True  # v2.11.0 淺層檔日期新鮮也要加深，否則榜單母體永遠不足
        try:
            age_days = ((as_of or cls._now().date()) - date.fromisoformat(str(latest)[:10])).days
        except (TypeError, ValueError):
            return True
        # v2.9.93: stale = latest bar before expected session (12/24 on 12/28
        # is 4 calendar days but one session behind; old >4d rule missed 502).
        try:
            from engines.auto_update import expected_latest_trading_day
            expected = expected_latest_trading_day(cls._now())
            return date.fromisoformat(str(latest)[:10]) < expected or age_days < 0
        except (ImportError, OSError, TypeError, ValueError):
            return age_days < 0 or age_days > cls.STALE_PRIORITY_AGE_DAYS

    @classmethod
    def _queue_sort_key(cls, item, latest_dates, depths=None):
        """v2.11.0 輪替佇列：落後既有檔（最舊優先）→淺層檔（根數少
        優先加深）→缺資料新檔→深度新鮮檔；同層普通股先於 ETF
        （榜單排除 ETF，加深名額先給普通股）。"""
        ticker = str(item.get("ticker", ""))
        latest = latest_dates.get(ticker)
        try:
            from engines.auto_update import _is_etf_code
            etf = 1 if _is_etf_code(ticker, item.get("is_etf")) else 0
        except Exception:
            etf = 0
        if not latest:
            return (2, etf, "", ticker)
        count = int((depths or {}).get(ticker, cls.DEEP_BARS_MIN))
        try:
            from engines.auto_update import expected_latest_trading_day
            lagging = str(latest)[:10] < expected_latest_trading_day(cls._now()).isoformat()
        except Exception:
            lagging = False
        if lagging:
            return (0, etf, str(latest)[:10], ticker)
        if count < cls.DEEP_BARS_MIN:
            return (1, etf, f"{count:06d}", ticker)
        return (3, etf, "", ticker)

    @classmethod
    def _select_for_sync(cls, items: List[Dict[str, str]], universe: str, max_tickers: int,
                         db_path: Optional[str] = None) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
        """Select stale/missing price rows first, preserve cursor fairness, and prioritize watchlists.

        On directory scans a separately rotating quota is reserved for watchlist symbols.
        The remainder prefers missing or >4-calendar-day-old bars, then fills with other
        tickers in a round-robin order. This avoids wasting the daily quota on only fresh data.
        """
        if not items:
            return [], {"universe_size": 0, "cursor_start": 0, "cursor_end": 0,
                        "stale_candidate_count": 0, "stale_selected": 0, "priority_count": 0}
        maximum = max(1, min(int(max_tickers), len(items)))
        all_dates = cls._latest_price_dates([str(item["ticker"]) for item in items], db_path)
        depths = cls._price_depths([str(item["ticker"]) for item in items], db_path)
        selected: List[Dict[str, str]] = []
        selected_codes = set()
        reserved_codes = set()
        rotations: Dict[str, Any] = {}
        priority_count = 0

        if universe == "directory":
            watch_items = cls._universe("watchlist", db_path=db_path)
            directory_by_ticker = {item["ticker"]: item for item in items}
            priority_candidates = []
            for watch_item in watch_items:
                raw_ticker = str(watch_item["ticker"])
                base_code = raw_ticker.rsplit(".", 1)[0] if raw_ticker.endswith((".TW", ".TWO")) else raw_ticker
                match = directory_by_ticker.get(base_code) or directory_by_ticker.get(raw_ticker)
                priority_candidates.append(match or watch_item)
            priority_candidates = list({item["ticker"]: item for item in priority_candidates}.values())
            priority_budget = min(len(priority_candidates), maximum, max(5, maximum // 3))
            if priority_budget:
                priority_items, priority_rotation = cls._rotate_universe(
                    priority_candidates, "watchlist_priority", priority_budget, db_path)
                selected.extend(priority_items)
                selected_codes.update(item["ticker"] for item in priority_items)
                priority_count = len(priority_items)
                rotations["watchlist_priority"] = priority_rotation
                # Keep watchlist codes out of the ordinary universe slot; unselected
                # watchlist symbols remain eligible on the next watchlist cursor cycle.
                for item in priority_candidates:
                    reserved_codes.add(item["ticker"])
                    value = str(item["ticker"])
                    if value.endswith((".TW", ".TWO")):
                        reserved_codes.add(value.rsplit(".", 1)[0])
            remainder = [item for item in items if item["ticker"] not in selected_codes and item["ticker"] not in reserved_codes]
            slots = max(0, maximum - len(selected))
            ordered, directory_rotation = cls._rotated_order(remainder, "directory", max(1, slots), db_path)
            stale = sorted((item for item in ordered if cls._needs_refresh(item, all_dates, depths=depths)), key=lambda i: cls._queue_sort_key(i, all_dates, depths))
            fresh = [item for item in ordered if not cls._needs_refresh(item, all_dates, depths=depths)]
            stale_take = stale[:slots]
            selected.extend(stale_take)
            selected_codes.update(item["ticker"] for item in stale_take)
            left = maximum - len(selected)
            if left > 0:
                selected.extend([item for item in fresh if item["ticker"] not in selected_codes][:left])
            rotations["directory_rotation"] = directory_rotation
            rotations.update({"universe_size": len(items), "cursor_start": directory_rotation.get("cursor_start", 0),
                              "cursor_end": directory_rotation.get("cursor_end", 0)})
            stale_candidates = stale
        else:
            ordered, base_rotation = cls._rotated_order(items, universe, maximum, db_path)
            stale_candidates = sorted((item for item in ordered if cls._needs_refresh(item, all_dates, depths=depths)), key=lambda i: cls._queue_sort_key(i, all_dates, depths))
            fresh = [item for item in ordered if not cls._needs_refresh(item, all_dates, depths=depths)]
            selected = stale_candidates[:maximum]
            selected_codes = {item["ticker"] for item in selected}
            left = maximum - len(selected)
            if left > 0:
                selected.extend([item for item in fresh if item["ticker"] not in selected_codes][:left])
            rotations.update(base_rotation)
            rotations["universe_size"] = len(items)
            priority_count = 0

        rotations.update({"priority_count": priority_count,
                          "stale_candidate_count": sum(1 for item in items if cls._needs_refresh(item, all_dates, depths=depths)),
                          "stale_selected": sum(1 for item in selected if cls._needs_refresh(item, all_dates, depths=depths)),
                          "stale_priority_age_days": cls.STALE_PRIORITY_AGE_DAYS,
                          "lagging_existing_count": sum(1 for item in items if all_dates.get(str(item["ticker"])) and cls._needs_refresh(item, all_dates, depths=depths)),
                          "missing_count": sum(1 for item in items if not all_dates.get(str(item["ticker"]))),
                          "lagging_selected": sum(1 for item in selected if all_dates.get(str(item["ticker"])) and cls._needs_refresh(item, all_dates, depths=depths)),
                          "shallow_candidate_count": sum(1 for item in items if all_dates.get(str(item["ticker"])) and int(depths.get(str(item["ticker"]), 0)) < cls.DEEP_BARS_MIN),
                          "shallow_selected": sum(1 for item in selected if all_dates.get(str(item["ticker"])) and int(depths.get(str(item["ticker"]), 0)) < cls.DEEP_BARS_MIN),
                          "selected_oldest_latest_date": min((str(all_dates[str(i["ticker"])])[:10] for i in selected if all_dates.get(str(i["ticker"]))), default=None)})
        return selected[:maximum], rotations

    @classmethod
    def _symbol_columns(cls, raw: pd.DataFrame, symbol: str, symbol_count: int,
                        now: Optional[datetime] = None) -> pd.DataFrame:
        """Extract one symbol's daily bars and report disjoint quality counters.

        `invalid_source_rows` counts malformed/future-dated provider rows only.
        Duplicate-date and intentionally excluded same-day partial bars have their
        own counters and therefore cannot inflate the invalid-row count.
        """
        zero_stats = {
            "raw_rows": 0, "invalid_date_rows": 0, "missing_numeric_rows": 0,
            "invalid_ohlc_rows": 0, "future_dated_rows": 0, "duplicate_date_rows": 0,
            "partial_current_day_rows": 0, "valid_rows": 0, "invalid_source_rows": 0,
            "rows_excluded_total": 0, "required_columns_missing_rows": 0,
            "required_columns_missing_responses": 0, "required_columns_missing": [],
        }

        def empty_with_stats(stats):
            out = pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "is_intraday_estimate"])
            out.attrs["source_stats"] = stats
            out.attrs["invalid_source_rows"] = int(stats.get("invalid_source_rows", 0))
            return out

        if raw is None or raw.empty:
            return empty_with_stats(zero_stats)
        frame = raw
        if isinstance(frame.columns, pd.MultiIndex):
            found = False
            for level in range(frame.columns.nlevels):
                values = [str(v) for v in frame.columns.get_level_values(level).unique()]
                if symbol in values:
                    try:
                        frame = frame.xs(symbol, axis=1, level=level, drop_level=True)
                        found = True
                        break
                    except Exception:
                        logger.exception('suppressed exception in %s', __name__)
            if not found:
                if symbol_count == 1:
                    parts = []
                    for col in frame.columns:
                        labels = [str(x) for x in col]
                        if symbol in labels:
                            field = next((x for x in labels if x.strip().lower() in {"open", "high", "low", "close", "volume", "adj close"}), None)
                            if field:
                                parts.append((field, frame[col]))
                    if parts:
                        frame = pd.DataFrame({key: value for key, value in parts}, index=frame.index)
                    else:
                        return empty_with_stats({**zero_stats, "raw_rows": (len(raw) if symbol_count == 1 else 0), "required_columns_missing": ["symbol_not_found"]})
                else:
                    return empty_with_stats({**zero_stats, "raw_rows": (len(raw) if symbol_count == 1 else 0), "required_columns_missing": ["symbol_not_found"]})
            if isinstance(frame.columns, pd.MultiIndex):
                wanted = {"open", "high", "low", "close", "volume", "adj close"}
                columns = {}
                for col in frame.columns:
                    labels = [str(x) for x in (col if isinstance(col, tuple) else (col,))]
                    target = next((x for x in labels if x.strip().lower() in wanted), None)
                    if target:
                        columns[col] = target
                frame = frame.rename(columns=columns)
                if isinstance(frame.columns, pd.MultiIndex):
                    frame.columns = [next((str(x) for x in (c if isinstance(c, tuple) else (c,)) if str(x).strip().lower() in wanted), str(c)) for c in frame.columns]
        if isinstance(frame.columns, pd.MultiIndex):
            frame.columns = [str(c[-1]) for c in frame.columns]
        frame = frame.copy()
        frame.columns = [str(c).strip().lower().replace(" ", "") for c in frame.columns]
        frame = frame.rename(columns={"adjclose": "adj_close", "datetime": "date", "timestamp": "date"})
        if "date" not in frame.columns:
            frame = frame.reset_index()
            frame = frame.rename(columns={frame.columns[0]: "date"})
            frame.columns = [str(c).strip().lower().replace(" ", "") for c in frame.columns]
            frame = frame.rename(columns={"datetime": "date", "timestamp": "date"})

        required = {"date", "open", "high", "low", "close", "volume"}
        missing_cols = sorted(required - set(frame.columns))
        stats = dict(zero_stats)
        stats["raw_rows"] = int(len(frame))
        if missing_cols:
            stats["required_columns_missing"] = missing_cols
            stats["required_columns_missing_rows"] = int(len(frame))
            stats["required_columns_missing_responses"] = 1 if len(frame) else 0
            stats["invalid_source_rows"] = int(len(frame))
            stats["rows_excluded_total"] = int(len(frame))
            return empty_with_stats(stats)

        frame = frame[["date", "open", "high", "low", "close", "volume"]].copy().reset_index(drop=True)
        frame["date"] = [cls._parse_source_date(v) for v in frame["date"].tolist()]
        for col in ("open", "high", "low", "close", "volume"):
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        numeric_cols = ["open", "high", "low", "close", "volume"]
        finite = pd.DataFrame(np.isfinite(frame[numeric_cols].to_numpy(dtype=float)), columns=numeric_cols, index=frame.index)
        valid_date = frame["date"].notna()
        stats["invalid_date_rows"] = int((~valid_date).sum())
        valid_numeric = finite.all(axis=1)
        stats["missing_numeric_rows"] = int((valid_date & ~valid_numeric).sum())
        candidate = frame[valid_date & valid_numeric].copy()
        if not candidate.empty:
            ohlc_positive = (candidate[["open", "high", "low", "close"]] > 0).all(axis=1) & (candidate["volume"] >= 0)
            geometry = (
                candidate["high"] >= candidate[["open", "close", "low"]].max(axis=1)
            ) & (candidate["low"] <= candidate[["open", "close", "high"]].min(axis=1))
            valid_ohlc = ohlc_positive & geometry
            stats["invalid_ohlc_rows"] = int((~valid_ohlc).sum())
            candidate = candidate[valid_ohlc].copy()

        market_now = now if isinstance(now, datetime) else cls._now()
        if market_now.tzinfo is not None:
            market_now = market_now.astimezone(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else market_now.replace(tzinfo=None)
        today_text = market_now.date().isoformat()
        future_mask = candidate["date"] > today_text if not candidate.empty else pd.Series(dtype=bool)
        stats["future_dated_rows"] = int(future_mask.sum()) if not candidate.empty else 0
        candidate = candidate[~future_mask].copy() if not candidate.empty else candidate
        if not candidate.empty:
            stats["duplicate_date_rows"] = int(candidate.duplicated(subset=["date"], keep="last").sum())
            candidate = candidate.drop_duplicates(subset=["date"], keep="last").sort_values("date")

        # 台股 13:30 收盤（Asia/Taipei）：收盤後當日日 K 視為完成並納入；
        # 收盤前排除未完成當日列。舊版 17:30 門檻使 16:02 同步排除當日
        # 收盤列、資料日永遠落後一天（v2.9.55 修正，見 engines/auto_update.py）。
        from engines.auto_update import MARKET_CLOSE as _MARKET_CLOSE
        allow_today = market_now.weekday() < 5 and market_now.time() >= _MARKET_CLOSE
        if not candidate.empty and not allow_today:
            today_mask = candidate["date"] == today_text
            stats["partial_current_day_rows"] = int(today_mask.sum())
            candidate = candidate[~today_mask].copy()

        candidate["is_intraday_estimate"] = False
        candidate = candidate.reset_index(drop=True)
        stats["valid_rows"] = int(len(candidate))
        stats["invalid_source_rows"] = int(stats["invalid_date_rows"] + stats["missing_numeric_rows"] +
                                            stats["invalid_ohlc_rows"] + stats["future_dated_rows"])
        stats["rows_excluded_total"] = int(max(0, stats["raw_rows"] - stats["valid_rows"]))
        candidate.attrs["source_stats"] = stats
        # Backwards compatible summary key; no longer counts deduplicated or partial bars as invalid.
        candidate.attrs["invalid_source_rows"] = stats["invalid_source_rows"]
        return candidate

    @staticmethod
    def _parse_source_date(value) -> Optional[str]:
        try:
            stamp = pd.Timestamp(value)
            if pd.isna(stamp):
                return None
            if stamp.tzinfo is not None:
                stamp = stamp.tz_convert("Asia/Taipei")
            return stamp.date().isoformat()
        except Exception:
            return None

    @classmethod
    def _download(cls, symbols: Sequence[str], start_date: Optional[str] = None,
                  period: str = "2y", retry_attempts: int = 3) -> pd.DataFrame:
        """批次下載。v2.9.22：與 DataEngine 的備援邏輯一致——
        repair=True 失敗／回空時退回 repair=False；速率限制退避重試；
        攔截 yfinance 寫進 logger 的錯誤（見 yf_error_capture.py），失敗訊息帶出真正原因。
        第一次嘗試仍固定 repair=True（維持 v2.9.19 以來的資料修復設定）。"""
        if yf is None:
            raise ImportError("缺少 yfinance；請先執行啟動腳本安裝 requirements.txt")

        last_exc = None
        attempts = max(1, retry_attempts)
        for attempt in range(attempts):
            limited = False
            errored = False
            for repair in (True, False):
                try:
                    kwargs = {"tickers": " ".join(symbols), "interval": "1d", "auto_adjust": True,
                              "repair": repair, "group_by": "ticker", "progress": False,
                              "threads": False, "timeout": 30}
                    if start_date:
                        kwargs["start"] = start_date
                    else:
                        kwargs["period"] = period
                    with capture_yf_errors() as cap:
                        frame = yf.download(**kwargs)
                    if frame is not None and not frame.empty:
                        return frame
                    hidden = hidden_error(cap)
                    last_exc = hidden or RuntimeError("來源回傳空行情")
                    if hidden is not None:
                        errored = True
                        if is_rate_limited(hidden):
                            limited = True
                            break
                except Exception as exc:
                    last_exc, errored = exc, True
                    if is_rate_limited(exc):
                        limited = True
                        break
            if attempt + 1 >= attempts:
                break
            if limited:
                time.sleep(2.0 * (attempt + 1))
            elif errored:
                time.sleep(0.5 * (attempt + 1))
            else:
                break  # 來源明確回傳空資料（例如休市／無新資料）：重試沒有意義
        raise RuntimeError(f"yfinance 批次抓取失敗（{', '.join(symbols[:4])}…）：{type(last_exc).__name__}: {last_exc}")

    @classmethod
    def _ticker_last_date(cls, ticker: str, db_path: Optional[str] = None) -> Optional[str]:
        conn = cls._db_conn(db_path)
        try:
            row = conn.execute("SELECT MAX(date) FROM stock_prices WHERE ticker=?", (str(ticker),)).fetchone()
            return str(row[0]) if row and row[0] else None
        finally:
            conn.close()

    @classmethod
    def sync_price_universe(cls, universe: str = "directory", max_tickers: int = DEFAULT_MAX_TICKERS,
                            batch_size: int = DEFAULT_BATCH_SIZE, db_path: Optional[str] = None,
                            progress: ProgressCallback = None,
                            request_pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS) -> Dict[str, Any]:
        if int(max_tickers) < 1:
            raise ValueError("max_tickers 必須大於 0")
        if int(batch_size) < 1 or int(batch_size) > 50:
            raise ValueError("batch_size 必須介於 1 到 50")
        if not 0 <= float(request_pause_seconds) <= 5:
            raise ValueError("request_pause_seconds 必須介於 0 到 5 秒")
        items = cls._universe(universe, db_path=db_path)
        if not items:
            message = ("stock_directory 沒有上市／上櫃股票名錄，請先同步官方名錄。" if universe == "directory"
                       else "指定股票池目前沒有可同步代碼。")
            return {"status": "error", "message": message, "universe_size": 0, "selected": 0, "updated": 0, "failed": []}
        selected, rotation = cls._select_for_sync(items, universe, int(max_tickers), db_path=db_path)
        universe_size = len(items)
        # v2.11.0 根源修復：淺層檔（<120根，如官方補K一列）改全歷史
        # bootstrap 抓 2 年；舊版當增量只抓最近 7 天，永遠加深不了，
        # 雲端重啟後深度覆蓋恢復極慢（66→60 母體）。
        depths = cls._price_depths([item["ticker"] for item in selected], db_path)
        new_items, incremental_items = [], []
        for item in selected:
            (new_items if int(depths.get(item["ticker"], 0)) < cls.DEEP_BARS_MIN
             else incremental_items).append(item)
        batches = []
        for group, kind in ((new_items, "bootstrap"), (incremental_items, "incremental")):
            for offset in range(0, len(group), int(batch_size)):
                batch = group[offset:offset + int(batch_size)]
                start_date = None
                if kind == "incremental":
                    valid_dates = [cls._ticker_last_date(item["ticker"], db_path) for item in batch]
                    valid_dates = [x for x in valid_dates if x]
                    if valid_dates:
                        earliest = min(valid_dates)
                        try:
                            start_date = (date.fromisoformat(earliest) - timedelta(days=7)).isoformat()
                        except Exception:
                            start_date = None
                batches.append((batch, kind, start_date))
        summary: Dict[str, Any] = {
            "status": "ok", "universe": universe, "universe_size": rotation["universe_size"],
            "selected": len(selected), "priority_selected": int(rotation.get("priority_count", 0)),
            "rotation": rotation, "updated": 0, "bars_saved": 0,
            "bootstrapped": 0, "incremental": 0, "failed": [], "skipped": [], "batches": 0,
            "invalid_source_rows": 0,
            "batch_quality_counts": {"raw_rows": 0, "invalid_date_rows": 0, "missing_numeric_rows": 0,
                "invalid_ohlc_rows": 0, "future_dated_rows": 0, "duplicate_date_rows": 0,
                "partial_current_day_rows": 0, "valid_rows": 0, "rows_excluded_total": 0,
                "required_columns_missing_rows": 0, "required_columns_missing_responses": 0},
            "source_quality_counts": {"raw_rows": 0, "invalid_date_rows": 0, "missing_numeric_rows": 0,
                "invalid_ohlc_rows": 0, "future_dated_rows": 0, "duplicate_date_rows": 0,
                "partial_current_day_rows": 0, "valid_rows": 0, "rows_excluded_total": 0,
                "required_columns_missing_rows": 0, "required_columns_missing_responses": 0},
            "single_symbol_fallback_attempts": 0,
            "single_symbol_fallback_recovered": 0,
            "single_symbol_fallback_failed": 0,
            "latest_data_date": None,
            "price_basis": {"provider": "Yahoo Finance via yfinance", "auto_adjust": True,
                "repair": True, "meaning": "OHLC 使用 yfinance 調整後價格；repair=True 為供應商資料修復的盡力嘗試。這不是交易所逐筆成交價，也不應將歷史調整後價位直接當成可成交委託價。"},
            "stale_candidate_count": int(rotation.get("stale_candidate_count", 0)),
            "stale_selected": int(rotation.get("stale_selected", 0)),
            "stale_priority_age_days": cls.STALE_PRIORITY_AGE_DAYS,
            "selected_tickers": [item["ticker"] for item in selected],
            "request_pause_seconds": float(request_pause_seconds),
            "deepening_selected": len(new_items), "download_workers": cls.DOWNLOAD_WORKERS,
        }
        completed = 0
        # v2.11.0 批次並行下載（最多 4 路、錯開啟動防限速），
        # 解析/寫入仍於主執行緒串行，DB 安全且順序確定。
        from concurrent.futures import ThreadPoolExecutor
        def _fetch(idx_batch):
            idx, (b, k, sd) = idx_batch
            if request_pause_seconds > 0:
                time.sleep(min(float(request_pause_seconds), 0.5) * (idx % cls.DOWNLOAD_WORKERS))
            try:
                return idx, cls._download([i["symbol"] for i in b], start_date=sd, period="2y"), None
            except Exception as exc:  # noqa: BLE001 - 逐批明示失敗
                return idx, None, exc
        _prefetched = {}
        if len(batches) > 1:
            with ThreadPoolExecutor(max_workers=cls.DOWNLOAD_WORKERS) as _pool:
                for _idx, _raw, _exc in _pool.map(_fetch, list(enumerate(batches))):
                    _prefetched[_idx] = (_raw, _exc)
        for batch_index, (batch, kind, start_date) in enumerate(batches, start=1):
            symbols = [item["symbol"] for item in batch]
            if progress:
                progress({"stage": "prices", "completed": completed, "total": len(selected),
                          "message": f"下載行情批次 {batch_index}/{len(batches)}（{len(batch)} 檔；{kind}）"})
            try:
                if batch_index - 1 in _prefetched:
                    raw, _fetch_exc = _prefetched[batch_index - 1]
                    if _fetch_exc is not None:
                        raise _fetch_exc
                else:
                    raw = cls._download(symbols, start_date=start_date, period="2y")
            except Exception as exc:
                summary["batches"] += 1
                summary["failed"].extend({"ticker": item["ticker"], "symbol": item["symbol"],
                                          "error": f"{type(exc).__name__}: {exc}"} for item in batch)
                completed += len(batch)
                continue
            summary["batches"] += 1
            for item in batch:
                ticker, symbol = item["ticker"], item["symbol"]
                data = cls._symbol_columns(raw, symbol, len(symbols))
                # Retry a single symbol when it is missing or its batch payload contains
                # malformed/future/duplicate rows. Prefer the response with fewer quality
                # defects; never select a worse response just because it has more rows.
                batch_stats = getattr(data, "attrs", {}).get("source_stats", {}) or {}
                for quality_key in summary["batch_quality_counts"]:
                    summary["batch_quality_counts"][quality_key] += int(batch_stats.get(quality_key, 0) or 0)
                needs_quality_retry = data.empty or any(int(batch_stats.get(k, 0) or 0) > 0 for k in (
                    "invalid_date_rows", "missing_numeric_rows", "invalid_ohlc_rows",
                    "future_dated_rows", "duplicate_date_rows"))
                if needs_quality_retry:
                    summary["single_symbol_fallback_attempts"] += 1
                    try:
                        if request_pause_seconds > 0:
                            time.sleep(min(float(request_pause_seconds), 0.5))
                        single_raw = cls._download([symbol], start_date=start_date, period="2y", retry_attempts=1)
                        single_data = cls._symbol_columns(single_raw, symbol, 1)
                        single_stats = getattr(single_data, "attrs", {}).get("source_stats", {}) or {}
                        def _quality_key(candidate, candidate_stats):
                            invalid = int(candidate_stats.get("invalid_source_rows", 0) or 0)
                            duplicates = int(candidate_stats.get("duplicate_date_rows", 0) or 0)
                            return (0 if candidate.empty else 1, -invalid, -duplicates, len(candidate))
                        if _quality_key(single_data, single_stats) > _quality_key(data, batch_stats):
                            data = single_data
                            summary["single_symbol_fallback_recovered"] += 1
                        else:
                            summary["single_symbol_fallback_failed"] += 1
                    except Exception:
                        # The batch failure remains primary; fallback failure must not abort
                        # other tickers in the same sync run.
                        summary["single_symbol_fallback_failed"] += 1
                stats = getattr(data, "attrs", {}).get("source_stats", {}) or {}
                for quality_key in summary["source_quality_counts"]:
                    summary["source_quality_counts"][quality_key] += int(stats.get(quality_key, 0) or 0)
                invalid_source_rows = int(stats.get("invalid_source_rows", getattr(data, "attrs", {}).get("invalid_source_rows", 0)) or 0)
                summary["invalid_source_rows"] += invalid_source_rows
                if data.empty:
                    detail = "來源沒有該代碼的有效 OHLCV；單檔重抓未能取得有效資料"
                    if invalid_source_rows:
                        detail += f"；排除 {invalid_source_rows} 筆無效／未來日期來源列"
                    if stats.get("duplicate_date_rows"):
                        detail += f"；重複日期 {stats.get('duplicate_date_rows')} 筆"
                    summary["failed"].append({"ticker": ticker, "symbol": symbol, "error": detail,
                                               "source_quality": stats})
                    continue
                try:
                    # Do not allow a source response to roll a ticker's known latest
                    # date backwards. Keep the existing database intact and expose the issue.
                    local_last_date = cls._ticker_last_date(ticker, db_path)
                    provider_last_date = str(data["date"].max())[:10]
                    if local_last_date and provider_last_date < str(local_last_date)[:10]:
                        summary["failed"].append({"ticker": ticker, "symbol": symbol,
                            "error": f"來源資料日期倒退：來源最新 {provider_last_date}，本機最新 {local_last_date}；拒絕覆寫",
                            "provider_latest_date": provider_last_date, "local_latest_date": local_last_date})
                        continue
                    DatabaseEngine.save_prices(ticker, data, resolved_symbol=symbol, db_path=db_path)
                    summary["updated"] += 1
                    summary["bars_saved"] += int(len(data))
                    summary[kind == "bootstrap" and "bootstrapped" or "incremental"] += 1
                    last_date = str(data["date"].max())
                    if summary["latest_data_date"] is None or last_date > summary["latest_data_date"]:
                        summary["latest_data_date"] = last_date
                except Exception as exc:
                    summary["failed"].append({"ticker": ticker, "symbol": symbol, "error": f"保存失敗：{type(exc).__name__}: {exc}"})
            completed += len(batch)
            if progress:
                progress({"stage": "prices", "completed": completed, "total": len(selected),
                          "message": f"完成 {completed}/{len(selected)} 檔；已更新 {summary['updated']} 檔"})
            if request_pause_seconds > 0 and batch_index < len(batches) and not _prefetched:
                time.sleep(float(request_pause_seconds))
        # Status describes the data actually selected for persistence, not every
        # transient defect seen in a batch response. Batch anomalies remain visible
        # in batch_quality_counts; a clean single-symbol fallback can recover them.
        final_quality = summary["source_quality_counts"]
        final_anomaly_rows = sum(int(final_quality.get(key, 0) or 0) for key in (
            "invalid_date_rows", "missing_numeric_rows", "invalid_ohlc_rows",
            "future_dated_rows", "duplicate_date_rows", "required_columns_missing_rows"))
        summary["final_quality_anomaly_rows"] = final_anomaly_rows
        summary["batch_quality_anomaly_rows"] = sum(int(summary["batch_quality_counts"].get(key, 0) or 0) for key in (
            "invalid_date_rows", "missing_numeric_rows", "invalid_ohlc_rows",
            "future_dated_rows", "duplicate_date_rows", "required_columns_missing_rows"))
        summary["batch_quality_issue_count"] = int(summary["batch_quality_anomaly_rows"] +
            int(summary["batch_quality_counts"].get("required_columns_missing_responses", 0) or 0))
        summary["quality_recovered_by_fallback"] = bool(
            summary["batch_quality_issue_count"] and final_anomaly_rows == 0
            and int(summary["source_quality_counts"].get("required_columns_missing_responses", 0) or 0) == 0
            and summary["single_symbol_fallback_recovered"] > 0)
        # v2.11.0：已排除的無效來源列不污染已保存資料；全數更新成功且
        # 無失敗時狀態為 ok（警告另列），last_success 正常記錄，
        # 不再永久 degraded＋「尚無成功紀錄」矛盾。
        summary["warnings"] = []
        if summary["invalid_source_rows"]:
            summary["warnings"].append(
                f"排除無效／未來來源列 {summary['invalid_source_rows']} 筆（未保存）")
        if final_anomaly_rows:
            summary["warnings"].append(f"來源品質異常列 {final_anomaly_rows} 筆（已排除）")
        if summary["updated"] == 0:
            summary["status"] = "error"
            summary["status_reason"] = "本輪無任何檔更新成功"
        elif summary["failed"]:
            summary["status"] = "degraded"
            summary["status_reason"] = f"失敗 {len(summary['failed'])} 檔"
        else:
            summary["status"] = "ok"
            summary["status_reason"] = ("全數更新成功" + ("；" + "；".join(summary["warnings"]) if summary["warnings"] else ""))
        message = (f"更新 {summary['updated']}/{summary['selected']} 檔，寫入 {summary['bars_saved']} 根日 K；"
                   f"失敗 {len(summary['failed'])} 檔；無效／未來來源列 {summary['invalid_source_rows']} 筆；"
                   f"重複日期 {summary['source_quality_counts'].get('duplicate_date_rows', 0)} 筆；"
                   f"單檔重試恢復 {summary['single_symbol_fallback_recovered']}/{summary['single_symbol_fallback_attempts']} 檔。"
                   "價格基礎：yfinance auto_adjust=True、repair=True（調整後 OHLC 與盡力修復；非交易所原始成交價）。")
        try:
            DatabaseEngine.record_data_source_sync(
                "auto_stock_prices", "ok" if summary["status"] == "ok" else summary["status"],
                record_count=summary["updated"], source_data_date=summary["latest_data_date"],
                message=message, db_path=db_path,
                success=summary["updated"] > 0)
        except Exception:
            logger.exception('suppressed exception in %s', __name__)
        return summary


    @classmethod
    def _benchmark_chart_fallback(cls, after_date: str) -> pd.DataFrame:
        """yfinance 的 ^TWII 常落後一個交易日（雲端實測少最新一天，v2.9.27）；
        改用 Yahoo chart API 補 after_date 之後的完成日 K。失敗回空表，不編造。"""
        try:
            import requests
            r = requests.get(
                "https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII",
                params={"range": "10d", "interval": "1d"},
                headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            result = r.json()["chart"]["result"][0]
            ts = result["timestamp"]
            q = result["indicators"]["quote"][0]
            rows = []
            from engines.auto_update import expected_latest_trading_day as _expected_day
            _latest_allowed = _expected_day()
            for i, t in enumerate(ts):
                d = datetime.fromtimestamp(t, TAIPEI_TZ).date() if TAIPEI_TZ else date.fromtimestamp(t)
                # 收盤後允許當日列；收盤前只到前一交易日（v2.9.55）
                if d.isoformat() <= after_date or d > _latest_allowed:
                    continue
                o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                if c is None and i == len(ts) - 1:
                    # 最新完成日的 quote 常為 None，收盤價在 meta（雲端實測）。
                    c = result.get("meta", {}).get("regularMarketPrice")
                    o = o if o is not None else c
                    h = h if h is not None else c
                    l = l if l is not None else c
                if None in (o, h, l, c):
                    continue
                rows.append({"date": d.isoformat(), "open": o, "high": h, "low": l,
                             "close": c, "volume": q["volume"][i] or 0})
            return pd.DataFrame(rows)
        except Exception:
            logger.exception("benchmark chart fallback failed")
            return pd.DataFrame()

    @classmethod
    def sync_benchmarks(cls, db_path: Optional[str] = None) -> Dict[str, Any]:
        """^TWII 同步（v2.9.95）：來源最新日落後本機時拒絕覆寫，但這是
        正常保護而非同步失敗——先試 chart API 補本機之後的新列，補不到
        記 skipped_stale_source 跳過，不觸發 DEGRADED；來源較新/相等才
        覆寫補齊。下載失敗/空回傳仍記 error。"""
        last = cls._ticker_last_date("^TWII", db_path)
        start = None
        if last:
            try:
                start = (date.fromisoformat(last) - timedelta(days=7)).isoformat()
            except Exception:
                start = None
        try:
            raw = cls._download(cls.BENCHMARK_SYMBOLS, start_date=start, period="2y")
            data = cls._symbol_columns(raw, "^TWII", len(cls.BENCHMARK_SYMBOLS))
            if data.empty:
                raise RuntimeError("加權指數來源回傳空行情")
            provider_latest = str(data["date"].max())[:10]
            if last and provider_latest < str(last)[:10]:
                # yfinance 落後本機（如來源 12/24、本機 12/28）：不以舊
                # 列覆寫本機；chart API 若有本機之後的新列只補新列。
                extra = cls._benchmark_chart_fallback(str(last)[:10])
                if not extra.empty and str(extra["date"].max())[:10] > str(last)[:10]:
                    DatabaseEngine.save_prices("^TWII", extra, resolved_symbol="^TWII", db_path=db_path)
                    meta = {"status": "ok", "ticker": "^TWII", "bars_saved": len(extra),
                            "latest_data_date": str(extra["date"].max())[:10],
                            "provider_latest_date": provider_latest,
                            "local_latest_date": str(last)[:10],
                            "message": f"yfinance 來源最新 {provider_latest} 落後本機 {str(last)[:10]}，"
                                       "未以舊列覆寫；chart API 補齊新列。"}
                    DatabaseEngine.record_data_source_sync(
                        "auto_benchmark_prices", "ok", record_count=len(extra),
                        source_data_date=meta["latest_data_date"],
                        message=meta["message"], db_path=db_path)
                    return meta
                message = (f"來源較舊已跳過（skipped_stale_source）：^TWII 來源最新 "
                           f"{provider_latest}，本機最新 {str(last)[:10]}；拒絕以舊資料"
                           "覆寫本機，非同步失敗，待來源追上後再同步。")
                meta = {"status": "skipped_stale_source", "ticker": "^TWII",
                        "bars_saved": 0, "latest_data_date": str(last)[:10],
                        "provider_latest_date": provider_latest,
                        "local_latest_date": str(last)[:10], "message": message}
                # 非 ok 狀態不覆蓋 last_success/record_count/source_data_date
                # （record_data_source_sync 既有語意），本機新鮮度不被舊來源拉低。
                DatabaseEngine.record_data_source_sync(
                    "auto_benchmark_prices", "skipped_stale_source", record_count=0,
                    source_data_date=str(last)[:10], message=message, db_path=db_path)
                return meta
            extra = cls._benchmark_chart_fallback(provider_latest)
            if not extra.empty:
                data = pd.concat([data, extra], ignore_index=True).drop_duplicates("date", keep="last")
            DatabaseEngine.save_prices("^TWII", data, resolved_symbol="^TWII", db_path=db_path)
            meta = {"status": "ok", "ticker": "^TWII", "bars_saved": len(data), "latest_data_date": str(data["date"].max())}
            DatabaseEngine.record_data_source_sync("auto_benchmark_prices", "ok", record_count=len(data),
                                                   source_data_date=meta["latest_data_date"], message="已更新 ^TWII 加權指數歷史日 K", db_path=db_path)
            return meta
        except Exception as exc:
            meta = {"status": "error", "ticker": "^TWII", "error": f"{type(exc).__name__}: {exc}"}
            DatabaseEngine.record_data_source_sync("auto_benchmark_prices", "error", message=meta["error"], db_path=db_path)
            return meta

    @classmethod
    def _sync_directory(cls, db_path: Optional[str], force: bool) -> Dict[str, Any]:
        existing = DatabaseEngine.load_stock_directory(db_path=db_path)
        lists_due = force or existing.empty or cls._is_due(
            "stock_directory", timedelta(hours=cls.DIRECTORY_REFRESH_HOURS), db_path)
        # Retry unknown/failed official ETF classifications independently. A previous
        # successful directory load must not suppress recovery of this secondary feed.
        types_due = force or existing.empty or cls._is_due(
            "stock_directory_etf_types", timedelta(hours=cls.DIRECTORY_REFRESH_HOURS), db_path)
        if not lists_due and not types_due:
            return {"status": "skipped", "reason": "官方名錄與證券種類資料距上次成功同步未滿 24 小時",
                    "rows": len(existing)}
        from engines.stock_directory_engine import StockDirectoryEngine
        return StockDirectoryEngine.refresh_all(db_path=db_path)

    @classmethod
    def _sync_shareholding(cls, db_path: Optional[str], force: bool) -> Dict[str, Any]:
        from engines.chip_engine import ChipEngine
        if not force and not cls._is_due("tdcc_shareholding", timedelta(days=cls.SHAREHOLDING_REFRESH_DAYS), db_path):
            meta = cls._source_meta("tdcc_shareholding", db_path)
            return {"status": "skipped", "reason": "集保持股來源距上次成功同步未滿 6 天", "source_data_date": meta.get("source_data_date")}
        frame = ChipEngine._fetch_shareholding_distribution_full(use_cache=False, db_path=db_path)
        if frame is None or frame.empty:
            message = getattr(ChipEngine, "_last_fetch_error", {}).get("shareholding", "TDCC 沒有回傳有效快照")
            DatabaseEngine.record_data_source_sync("tdcc_shareholding", "error",
                message=str(message), db_path=db_path)
            return {"status": "error", "message": str(message)}
        meta = cls._source_meta("tdcc_shareholding", db_path)
        return {"status": "ok", "raw_rows": int(len(frame)), "source_data_date": meta.get("source_data_date"),
                "snapshot_codes": meta.get("record_count")}

    @classmethod
    def _sync_macro_snapshot(cls, db_path: Optional[str], force: bool) -> Dict[str, Any]:
        if not force and not cls._is_due("macro_snapshot", timedelta(hours=6), db_path):
            meta = cls._source_meta("macro_snapshot", db_path)
            return {"status": "skipped", "reason": "總經快照距上次成功調取未滿 6 小時",
                    "source_data_date": meta.get("source_data_date"), "record_count": meta.get("record_count")}
        from engines.macro_engine import MacroEngine
        snapshot = MacroEngine.get_snapshot(period="6mo", use_cache=True, max_age_hours=6,
                                            force_refresh=True, db_path=db_path)
        successful = {name: value for name, value in snapshot.items()
                      if isinstance(value, dict) and value.get("status") == "ok"}
        failures = {name: value for name, value in snapshot.items()
                    if not isinstance(value, dict) or value.get("status") != "ok"}
        dates = [str(v.get("source_data_date"))[:10] for v in successful.values() if v.get("source_data_date")]
        latest_date = max(dates) if dates else None
        status = "ok" if len(successful) == len(MacroEngine.TICKERS) else ("degraded" if successful else "error")
        message = f"總經來源成功 {len(successful)}/{len(MacroEngine.TICKERS)}；失敗 {len(failures)}。"
        DatabaseEngine.record_data_source_sync("macro_snapshot", status, record_count=len(successful),
                                               source_data_date=latest_date, message=message, db_path=db_path)
        return {"status": status, "success_count": len(successful), "expected_count": len(MacroEngine.TICKERS),
                "latest_source_date": latest_date, "failures": failures, "message": message}

    @classmethod
    def _sync_watchlist_news(cls, db_path: Optional[str], force: bool, max_tickers: int = 20) -> Dict[str, Any]:
        if not force and not cls._is_due("watchlist_news", timedelta(hours=12), db_path):
            meta = cls._source_meta("watchlist_news", db_path)
            return {"status": "skipped", "reason": "自選股新聞距上次調取未滿 12 小時",
                    "record_count": meta.get("record_count"), "source_data_date": meta.get("source_data_date")}
        from engines.news_engine import NewsEngine
        watchlist = DatabaseEngine.list_watchlist(db_path=db_path)
        if watchlist.empty:
            DatabaseEngine.record_data_source_sync("watchlist_news", "ok", record_count=0,
                                                   message="自選清單為空；本次沒有需要調取的新聞。", db_path=db_path)
            return {"status": "skipped", "selected": 0, "fetched": 0,
                    "message": "自選清單為空；沒有發出新聞請求。"}
        codes = [str(v).strip() for v in watchlist["ticker"].astype(str).tolist() if str(v).strip()]
        unique_codes = sorted(set(codes))
        key = "news_cursor:watchlist"
        try:
            cursor = int(cls._get_config(key, "0", db_path)) % len(unique_codes)
        except Exception:
            cursor = 0
        maximum = max(1, min(int(max_tickers), len(unique_codes)))
        end = cursor + maximum
        selected = unique_codes[cursor:end] if end <= len(unique_codes) else unique_codes[cursor:] + unique_codes[:end - len(unique_codes)]
        cls._set_config(key, end % len(unique_codes), db_path)
        names = {}
        directory = DatabaseEngine.load_stock_directory(db_path=db_path)
        if not directory.empty and "code" in directory.columns:
            names = {str(row.get("code", "")): str(row.get("name", "")) for _, row in directory.iterrows()}
        fetched, failures = [], []
        for code in selected:
            try:
                report = NewsEngine.get_news_with_sentiment(code, name=names.get(code), max_items=5,
                                                              use_cache=True, db_path=db_path, force_refresh=True)
                if report.get("status") == "error":
                    failures.append({"ticker": code, "error": str(report.get("error") or "新聞來源回報 error")})
                else:
                    fetched.append({"ticker": code, "status": report.get("status"),
                                    "items": int((report.get("summary_stats") or {}).get("total", len(report.get("items", []))))})
            except Exception as exc:
                failures.append({"ticker": code, "error": f"{type(exc).__name__}: {exc}"})
        status = "ok" if not failures else ("degraded" if fetched else "error")
        message = f"自選股新聞調取 {len(fetched)}/{len(selected)} 檔；失敗 {len(failures)} 檔。"
        DatabaseEngine.record_data_source_sync("watchlist_news", status, record_count=len(fetched),
                                               source_data_date=None, message=message, db_path=db_path)
        return {"status": status, "watchlist_size": len(unique_codes), "selected": len(selected),
                "fetched": len(fetched), "failed": failures, "items": fetched,
                "rotation": {"cursor_start": cursor, "cursor_end": end % len(unique_codes)}, "message": message}

    @classmethod
    def run(cls, *, profile: str = "daily", trigger_type: str = "manual", db_path: Optional[str] = None,
            project_root: Optional[str] = None, universe: str = "directory", max_tickers: int = DEFAULT_MAX_TICKERS,
            batch_size: int = DEFAULT_BATCH_SIZE, refresh_directory: bool = True, update_prices: bool = True,
            update_benchmark: bool = True, update_macro: bool = True, update_watchlist_news: bool = True,
            sync_shareholding: bool = True, backfill_events: bool = True, news_max_tickers: int = 20,
            force: bool = False, dry_run: bool = False, progress: ProgressCallback = None,
            request_pause_seconds: float = DEFAULT_REQUEST_PAUSE_SECONDS) -> Dict[str, Any]:
        db_path = db_path or cls.DEFAULT_DB_PATH
        project_root = project_root or cls.DEFAULT_PROJECT_ROOT
        cls._ensure_schema(db_path)
        _recover = getattr(DatabaseEngine, "recover_stale_running_syncs", None)
        if callable(_recover):
            try:
                _recover(db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)
        run_id = uuid.uuid4().hex
        owner = f"{os.getpid()}:{run_id}"
        if not cls._acquire_lock(owner, db_path):
            return {"run_id": None, "status": "busy", "message": "已有資料同步正在執行；本次不重複啟動。"}
        cls._insert_run(run_id, trigger_type, profile, db_path)
        summary: Dict[str, Any] = {"run_id": run_id, "profile": profile, "trigger_type": trigger_type,
                                   "started_at": cls._now().isoformat(timespec="seconds"), "sources": {}, "status": "ok"}
        errors = []
        try:
            if progress:
                progress({"stage": "start", "completed": 0, "total": 1, "message": "啟動自動資料管線"})
            if dry_run:
                summary["dry_run"] = True
                summary["universe_preview"] = {"count": len(cls._universe(universe, db_path)), "universe": universe}
                summary["message"] = "Dry-run 只檢查來源與股票池，不執行網路下載或修改行情。"
            else:
                if refresh_directory:
                    if progress:
                        progress({"stage": "directory", "completed": 0, "total": 1, "message": "檢查官方股票名錄同步期限"})
                    result = cls._sync_directory(db_path, force)
                    summary["sources"]["stock_directory"] = result
                    if result.get("status") in {"error", "degraded"}:
                        errors.append("stock_directory")
                if update_prices:
                    cls._refresh_lock(owner, db_path)
                    if progress:
                        progress({"stage": "prices", "completed": 0, "total": max_tickers, "message": "準備輪替更新股票日 K"})
                    result = cls.sync_price_universe(universe=universe, max_tickers=max_tickers,
                                                     batch_size=batch_size, db_path=db_path, progress=progress,
                                                     request_pause_seconds=request_pause_seconds)
                    summary["sources"]["stock_prices"] = result
                    if result.get("status") in {"error", "degraded"}:
                        errors.append("stock_prices")
                if update_benchmark:
                    cls._refresh_lock(owner, db_path)
                    result = cls.sync_benchmarks(db_path=db_path)
                    summary["sources"]["benchmark"] = result
                    if result.get("status") == "error":
                        errors.append("benchmark")
                if update_macro:
                    cls._refresh_lock(owner, db_path)
                    result = cls._sync_macro_snapshot(db_path, force)
                    summary["sources"]["macro_snapshot"] = result
                    if result.get("status") in {"error", "degraded"}:
                        errors.append("macro_snapshot")
                if update_watchlist_news:
                    cls._refresh_lock(owner, db_path)
                    result = cls._sync_watchlist_news(db_path, force, max_tickers=news_max_tickers)
                    summary["sources"]["watchlist_news"] = result
                    if result.get("status") in {"error", "degraded"}:
                        errors.append("watchlist_news")
                if sync_shareholding:
                    cls._refresh_lock(owner, db_path)
                    result = cls._sync_shareholding(db_path, force)
                    summary["sources"]["shareholding"] = result
                    if result.get("status") == "error":
                        errors.append("shareholding")
                if backfill_events:
                    try:
                        from research.event_inventory import backfill_event_etf_classification
                        result = backfill_event_etf_classification(db_path=db_path)
                    except Exception as exc:
                        result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
                    summary["sources"]["event_etf_backfill"] = result
                    if result.get("status") == "error":
                        errors.append("event_etf_backfill")
            from engines.data_quality_engine import DataQualityEngine
            report = DataQualityEngine.inspect(
                db_path=db_path,
                event_csv_path=os.path.join(project_root, "research", "output", "breakout_events_raw.csv"),
                summary_json_path=os.path.join(project_root, "research", "output", "event_inventory_summary.json"),
                decision_journal_path=os.path.join(project_root, "data", "decision_journal.jsonl"),
                max_price_age_days=7)
            summary["data_quality"] = {"status": report.get("status"), "issue_count": len(report.get("issues", [])),
                                       "issues": report.get("issues", [])[:30],
                                       "latest_price_date": (report.get("prices") or {}).get("latest_date"),
                                       "ticker_count": (report.get("prices") or {}).get("tickers")}
            if errors:
                summary["status"] = "degraded" if any(v.get("status") in {"ok", "skipped", "degraded"}
                                                       for v in summary["sources"].values() if isinstance(v, dict)) else "error"
                summary["status_reason"] = "異常來源：" + "、".join(errors)
            elif summary.get("data_quality", {}).get("status") in {"blocked", "stale", "degraded"}:
                summary["status"] = "degraded"
                summary["status_reason"] = f"資料品質 {summary['data_quality']['status']}"
            else:
                summary["status_reason"] = "各來源正常、資料品質 OK"
            summary["finished_at"] = cls._now().isoformat(timespec="seconds")
            summary["errors"] = errors
            if progress:
                progress({"stage": "complete", "completed": 1, "total": 1,
                          "message": f"更新流程完成，狀態：{summary['status']}"})
            cls._finish_run(run_id, summary["status"], summary, ";".join(errors) or None, db_path)
            return summary
        except Exception as exc:
            summary["status"] = "error"
            summary["error"] = f"{type(exc).__name__}: {exc}"
            summary["finished_at"] = cls._now().isoformat(timespec="seconds")
            cls._finish_run(run_id, "error", summary, summary["error"], db_path)
            return summary
        finally:
            cls._release_lock(owner, db_path)
