# -*- coding: utf-8
"""Auditable data repair helpers for TQAI Pro.

The maintainer never invents prices, ETF classifications, or holder statistics. It
can archive invalid OHLCV rows (reversible quarantine), optionally try an upstream
refresh, and leave an explicit audit trail when the upstream repair is unavailable.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import pandas as pd

from engines.db_engine import DatabaseEngine

LOGIC_VERSION = 95


class DataMaintenanceEngine:
    DEFAULT_DB_PATH = DatabaseEngine.DEFAULT_DB_PATH
    PRICE_FIELDS = ("open", "high", "low", "close")
    REQUIRED_FIELDS = ("ticker", "date", "open", "high", "low", "close", "volume")

    @staticmethod
    def _valid_date(value) -> bool:
        try:
            text = str(value).strip()
            if len(text) != 10:
                return False
            parsed = date.fromisoformat(text)
            return parsed.isoformat() == text
        except Exception:
            return False

    @staticmethod
    def _to_finite_float(value):
        if value is None or pd.isna(value):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if math.isfinite(number) else None

    @classmethod
    def validate_price_row(cls, row: Dict[str, Any]) -> List[str]:
        reasons = []
        ticker = str(row.get("ticker") or "").strip()
        if not ticker:
            reasons.append("ticker_missing")
        if not cls._valid_date(row.get("date")):
            reasons.append("date_invalid")

        values = {field: cls._to_finite_float(row.get(field)) for field in cls.REQUIRED_FIELDS if field not in {"ticker", "date"}}
        for field in cls.PRICE_FIELDS:
            raw = row.get(field)
            if raw is None or pd.isna(raw):
                reasons.append(f"{field}_missing")
            elif values[field] is None:
                reasons.append(f"{field}_non_numeric_or_non_finite")
            elif values[field] <= 0:
                reasons.append(f"{field}_nonpositive")

        volume_raw = row.get("volume")
        volume = values.get("volume")
        if volume_raw is None or pd.isna(volume_raw):
            reasons.append("volume_missing")
        elif volume is None:
            reasons.append("volume_non_numeric_or_non_finite")
        elif volume < 0:
            reasons.append("volume_negative")

        if all(values.get(field) is not None for field in cls.PRICE_FIELDS):
            op, hi, lo, cl = (values[k] for k in ("open", "high", "low", "close"))
            if hi < max(op, cl, lo) or lo > min(op, cl, hi):
                reasons.append("ohlc_relationship_invalid")
        return sorted(set(reasons))

    @classmethod
    def audit_ohlcv_rows(cls, db_path: Optional[str] = None, max_examples: int = 30) -> Dict[str, Any]:
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            return {"exists": False, "invalid_unique_rows": 0, "category_counts": {}, "examples": []}
        conn = sqlite3.connect(db_path)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
            missing = sorted(set(cls.REQUIRED_FIELDS) - columns)
            if missing:
                return {"exists": True, "schema_valid": False, "missing_columns": missing,
                        "invalid_unique_rows": None, "category_counts": {}, "examples": []}
            rows = conn.execute(
                "SELECT ticker,date,open,high,low,close,volume "
                "FROM stock_prices ORDER BY ticker,date"
            ).fetchall()
            counts: Dict[str, int] = {}
            examples = []
            invalid_unique = 0
            for record in rows:
                row = dict(zip(cls.REQUIRED_FIELDS, record))
                reasons = cls.validate_price_row(row)
                if not reasons:
                    continue
                invalid_unique += 1
                for reason in reasons:
                    counts[reason] = counts.get(reason, 0) + 1
                if len(examples) < max(0, int(max_examples)):
                    examples.append({
                        "ticker": row.get("ticker"), "date": row.get("date"),
                        "reasons": reasons,
                        "values": {k: row.get(k) for k in ("open", "high", "low", "close", "volume")},
                    })
            return {
                "exists": True, "schema_valid": True, "rows_scanned": len(rows),
                "invalid_unique_rows": invalid_unique, "category_counts": counts,
                "examples": examples,
            }
        finally:
            conn.close()

    @classmethod
    def _select_price_rows_with_optional_flags(cls, conn):
        """Read rows from both current and legacy schemas without requiring migrations."""
        columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
        missing = sorted(set(cls.REQUIRED_FIELDS) - columns)
        if missing:
            raise RuntimeError(f"stock_prices schema 缺少欄位：{missing}")
        intraday_expr = "is_intraday_estimate" if "is_intraday_estimate" in columns else "0 AS is_intraday_estimate"
        query = (
            "SELECT ticker,date,open,high,low,close,volume," + intraday_expr +
            " FROM stock_prices ORDER BY ticker,date"
        )
        rows = conn.execute(query).fetchall()
        keys = ["ticker", "date", "open", "high", "low", "close", "volume", "is_intraday_estimate"]
        return [dict(zip(keys, record)) for record in rows]

    @classmethod
    def list_quarantine(cls, db_path: Optional[str] = None, limit: int = 500) -> Dict[str, Any]:
        """Return human-readable quarantine records; never mutate rows or expose raw paths."""
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            return {"exists": False, "rows": [], "state_counts": {}, "message": "資料庫不存在"}
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "data_quality_quarantine" not in tables:
                return {"exists": True, "rows": [], "state_counts": {}, "message": "尚未建立隔離表"}
            state_counts = {str(row[0] or "unknown"): int(row[1]) for row in conn.execute(
                "SELECT restoration_state, COUNT(*) FROM data_quality_quarantine GROUP BY restoration_state"
            ).fetchall()}
            total = sum(state_counts.values())
            records = conn.execute(
                "SELECT id,source_table,ticker,date,payload_json,reasons_json,payload_sha256,quarantined_at,restoration_state "
                "FROM data_quality_quarantine ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 5000)),)
            ).fetchall()
            output = []
            for record in records:
                try:
                    payload = json.loads(record["payload_json"] or "{}")
                except Exception:
                    payload = {}
                try:
                    reasons = json.loads(record["reasons_json"] or "[]")
                except Exception:
                    reasons = ["reasons_json_invalid"]
                output.append({
                    "id": int(record["id"]), "source_table": record["source_table"],
                    "ticker": record["ticker"], "date": record["date"],
                    "reasons": reasons, "restoration_state": record["restoration_state"],
                    "quarantined_at": record["quarantined_at"],
                    "payload_sha256": record["payload_sha256"],
                    "original_values": payload,
                })
            return {"exists": True, "total_rows": total, "returned_rows": len(output),
                    "state_counts": state_counts, "rows": output, "message": None}
        finally:
            conn.close()

    @classmethod
    def archive_invalid_rows_without_removal(cls, db_path: Optional[str] = None) -> Dict[str, Any]:
        """Archive original invalid rows before any source refresh, without changing active prices."""
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            raise FileNotFoundError(db_path)
        conn = DatabaseEngine.get_connection(db_path)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
            missing = sorted(set(cls.REQUIRED_FIELDS) - columns)
            if missing:
                raise RuntimeError(f"stock_prices schema 缺少欄位：{missing}")
            conn.execute("""CREATE TABLE IF NOT EXISTS data_quality_quarantine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_table TEXT NOT NULL,
                ticker TEXT,
                date TEXT,
                payload_json TEXT NOT NULL,
                reasons_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                quarantined_at TEXT NOT NULL,
                restoration_state TEXT NOT NULL DEFAULT 'awaiting_source_refresh',
                UNIQUE(source_table, payload_sha256)
            )""")
            rows = cls._select_price_rows_with_optional_flags(conn)
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            archived = 0
            for item in rows:
                reasons = cls.validate_price_row(item)
                if not reasons:
                    continue
                safe_item = {}
                for key, value in item.items():
                    safe_item[key] = repr(value) if isinstance(value, float) and not math.isfinite(value) else value
                payload = json.dumps(safe_item, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)
                digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                cur = conn.execute("""INSERT OR IGNORE INTO data_quality_quarantine
                    (source_table,ticker,date,payload_json,reasons_json,payload_sha256,quarantined_at,restoration_state)
                    VALUES ('stock_prices',?,?,?,?,?,?, 'awaiting_source_refresh')""",
                    (str(item.get("ticker") or ""), str(item.get("date") or ""), payload,
                     json.dumps(reasons, ensure_ascii=False), digest, now))
                archived += max(cur.rowcount, 0)
            conn.commit()
            return {"archived_original_rows": archived, "rows_scanned": len(rows),
                    "message": "已先保存無效列原始證據；有效行情表尚未移動，將先嘗試來源修復。"}
        finally:
            conn.close()

    @classmethod
    def mark_source_replaced_archives(cls, db_path: Optional[str] = None, tickers=None) -> Dict[str, Any]:
        """Mark an archived invalid observation as source-replaced only if a valid row now exists."""
        db_path = db_path or cls.DEFAULT_DB_PATH
        ticker_filter = sorted({str(t).strip() for t in (tickers or []) if str(t).strip()})
        if not os.path.exists(db_path) or not ticker_filter:
            return {"source_replaced_archives": 0}
        conn = DatabaseEngine.get_connection(db_path)
        changed = 0
        try:
            placeholders = ",".join(["?"] * len(ticker_filter))
            rows = conn.execute(
                f"SELECT id,ticker,date FROM data_quality_quarantine WHERE source_table='stock_prices' AND restoration_state='awaiting_source_refresh' AND ticker IN ({placeholders})",
                ticker_filter,
            ).fetchall()
            for archive_id, ticker, date_text in rows:
                active = conn.execute(
                    "SELECT ticker,date,open,high,low,close,volume FROM stock_prices WHERE ticker IS ? AND date IS ?",
                    (ticker, date_text),
                ).fetchone()
                if active:
                    row = dict(zip(cls.REQUIRED_FIELDS, active))
                    if not cls.validate_price_row(row):
                        conn.execute("UPDATE data_quality_quarantine SET restoration_state='source_replaced' WHERE id=?", (archive_id,))
                        changed += 1
            conn.commit()
            return {"source_replaced_archives": changed}
        finally:
            conn.close()

    # SQL 預篩必須是 validate_price_row（品質檢查 audit_ohlcv_rows 同一口徑）
    # 的超集：品質檢查判不合格的列，預篩一律要抓得到，否則自動隔離永遠
    # 不觸發、DEGRADED 殘留（v2.9.94 雲端實況：1 筆不合格唯一列未隔離）。
    # 舊預篩漏抓：ticker 缺失/空白、日期格式異常（2026-13-01、bad-date、
    # 2026-2-8、2026-02-30、0000 年）、volume/high 為文字或 Inf、
    # 全欄 Inf（NaN 入庫轉 NULL 故舊版抓得到）。預篩可多抓（數值文字
    # '100' 品質檢查判合格，預篩以 typeof 標記後全表審核會放行），
    # 絕不可漏抓；最終隔離仍以 validate_price_row 逐列判定為準。
    _TRIM_CHARS = "char(9,10,11,12,13,32,160,12288)"

    @classmethod
    def _invalid_prefilter_sql(cls) -> str:
        trim = cls._TRIM_CHARS
        clauses = [
            # ticker_missing：NULL 或全空白（含全形空白，與 Python strip 對齊）
            f"ticker IS NULL OR trim(CAST(ticker AS TEXT), {trim}) = ''",
            # date_invalid：trim 後須為合法 YYYY-MM-DD（SQLite date() 會把
            # 2026-02-30 正規化為 03-02，與原字串不等即異常；0000 年
            # SQLite 接受但 Python date 拒絕，另行排除）
            f"date IS NULL OR date(trim(CAST(date AS TEXT), {trim})) IS NULL "
            f"OR date(trim(CAST(date AS TEXT), {trim})) <> trim(CAST(date AS TEXT), {trim}) "
            f"OR substr(trim(CAST(date AS TEXT), {trim}), 1, 4) = '0000'",
        ]
        for field in cls.PRICE_FIELDS:
            clauses.append(
                f"{field} IS NULL OR typeof({field}) NOT IN ('integer','real') "
                f"OR {field} <= 0 OR abs({field}) = 9e999")
        clauses.append(
            "volume IS NULL OR typeof(volume) NOT IN ('integer','real') "
            "OR volume < 0 OR abs(volume) = 9e999")
        clauses.append(
            "high < low OR high < open OR high < close "
            "OR low > open OR low > close")
        return " OR ".join(f"({c})" for c in clauses)

    @classmethod
    def auto_quarantine_if_invalid(cls, db_path: Optional[str] = None) -> Dict[str, Any]:
        """v2.9.94 自動隔離、v2.9.95 預篩口徑統一：SQL 預篩（品質檢查
        超集，見 _invalid_prefilter_sql）計數，>0 才全表審核並隔離
        （原始列封存可逆、不推測補值）。無無效列時零成本略過，
        供程式自動更新後呼叫，修復 DEGRADED 無效列殘留。"""
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            return {"quarantined_rows": 0, "skipped": "db_missing"}
        conn = sqlite3.connect(db_path)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_prices)")}
            if not set(cls.REQUIRED_FIELDS) <= cols:
                return {"quarantined_rows": 0, "skipped": "schema_incomplete"}
            bad = conn.execute(
                "SELECT COUNT(*) FROM stock_prices WHERE "
                + cls._invalid_prefilter_sql()).fetchone()[0]
        finally:
            conn.close()
        if not bad:
            return {"quarantined_rows": 0, "skipped": "no_invalid_rows"}
        result = cls.quarantine_invalid_ohlcv(db_path=db_path)
        result["prefilter_invalid_rows"] = int(bad)
        return result

    @classmethod
    def quarantine_invalid_ohlcv(cls, db_path: Optional[str] = None) -> Dict[str, Any]:
        """Move invalid rows out of the active price table into a reversible archive.

        The full original row and reason codes are retained. This is a containment step,
        not a claim that the original price has been repaired; a source refresh is needed
        to replace it with a trusted observation.
        """
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            raise FileNotFoundError(db_path)
        conn = DatabaseEngine.get_connection(db_path)
        try:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
            missing = sorted(set(cls.REQUIRED_FIELDS) - columns)
            if missing:
                raise RuntimeError(f"stock_prices schema 缺少欄位：{missing}")
            conn.execute("""CREATE TABLE IF NOT EXISTS data_quality_quarantine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_table TEXT NOT NULL,
                ticker TEXT,
                date TEXT,
                payload_json TEXT NOT NULL,
                reasons_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                quarantined_at TEXT NOT NULL,
                restoration_state TEXT NOT NULL DEFAULT 'awaiting_source_refresh',
                UNIQUE(source_table, payload_sha256)
            )""")
            conn.commit()
            cur = conn.cursor()
            cur.execute("BEGIN IMMEDIATE")
            rows = cls._select_price_rows_with_optional_flags(conn)
            bad = []
            for item in rows:
                reasons = cls.validate_price_row(item)
                if reasons:
                    safe_item = {}
                    for key, value in item.items():
                        if isinstance(value, float) and not math.isfinite(value):
                            safe_item[key] = repr(value)
                        else:
                            safe_item[key] = value
                    payload = json.dumps(safe_item, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)
                    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                    bad.append((item, reasons, payload, digest))
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            tickers = set()
            for item, reasons, payload, digest in bad:
                cur.execute("""INSERT OR IGNORE INTO data_quality_quarantine
                    (source_table,ticker,date,payload_json,reasons_json,payload_sha256,quarantined_at,restoration_state)
                    VALUES ('stock_prices',?,?,?,?,?,?, 'awaiting_source_refresh')""",
                    (str(item.get("ticker") or ""), str(item.get("date") or ""), payload,
                     json.dumps(reasons, ensure_ascii=False), digest, now))
                cur.execute("DELETE FROM stock_prices WHERE ticker IS ? AND date IS ?", (item.get("ticker"), item.get("date")))
                tickers.add(str(item.get("ticker") or ""))
            # 唯一 K 棒被隔離的檔會從 stock_prices 消失，落後判定若只看
            # 現存列會誤判「不落後」而永遠不補同步。以 sync_metadata
            # row_count=0 留痕（無列者補建、last_updated 留 NULL 不冒充
            # 新鮮），classify_lagging 據此把該檔列回可補同步。
            meta_cols = {r[1] for r in cur.execute("PRAGMA table_info(sync_metadata)")}
            tickers_now_empty = []
            for ticker in tickers:
                if not ticker:
                    continue
                count = int(cur.execute("SELECT COUNT(*) FROM stock_prices WHERE ticker = ?", (ticker,)).fetchone()[0])
                if count == 0:
                    tickers_now_empty.append(ticker)
                if "row_count" not in meta_cols:
                    continue
                cur.execute("UPDATE sync_metadata SET row_count = ? WHERE ticker = ?", (count, ticker))
                if cur.rowcount == 0:
                    insert_cols = ["ticker", "row_count"]
                    insert_vals = [ticker, count]
                    if "resolved_symbol" in meta_cols:
                        insert_cols.append("resolved_symbol")
                        insert_vals.append(ticker)
                    if "last_updated" in meta_cols:
                        insert_cols.append("last_updated")
                        insert_vals.append(None)
                    cur.execute(
                        f"INSERT OR IGNORE INTO sync_metadata ({','.join(insert_cols)}) "
                        f"VALUES ({','.join('?' * len(insert_vals))})", insert_vals)
            conn.commit()
            return {
                "quarantined_rows": len(bad),
                "tickers_affected": sorted(t for t in tickers if t),
                "tickers_now_empty": sorted(tickers_now_empty),
                "archive_table": "data_quality_quarantine",
                "source_refresh_required": bool(bad),
                "message": "無效列已保存原始值和原因後移出有效行情表；需重新同步來源確認修復。" if bad else "未發現需要隔離的 OHLCV 列。",
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _parse_nullable_flag(value):
        """Parse boolean-like inputs without treating the string 'false' as True."""
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return False
        if isinstance(value, str):
            text = value.strip().lower()
            if text in {"", "0", "false", "no", "n", "否", "否認", "off"}:
                return False
            if text in {"1", "true", "yes", "y", "是", "on"}:
                return True
            raise ValueError(f"無法識別布林旗標：{value!r}")
        if isinstance(value, (int, float)) and value in (0, 1):
            return bool(value)
        if isinstance(value, bool):
            return value
        raise ValueError(f"無法識別布林旗標：{value!r}")

    @classmethod
    def restore_quarantined_row(cls, archive_id: int, corrected_row: Dict[str, Any],
                                db_path: Optional[str] = None) -> Dict[str, Any]:
        """Restore a manually corrected row only after it passes all OHLCV checks.

        The user must supply trusted corrected values. The invalid archived payload is
        never copied back into the active price table as-is.
        """
        db_path = db_path or cls.DEFAULT_DB_PATH
        if not os.path.exists(db_path):
            raise FileNotFoundError(db_path)
        row = dict(corrected_row or {})
        ticker = str(row.get("ticker") or "").strip()
        row["ticker"] = ticker
        parsed_date = pd.to_datetime(row.get("date"), errors="coerce")
        row["date"] = None if pd.isna(parsed_date) else parsed_date.strftime("%Y-%m-%d")
        reasons = cls.validate_price_row(row)
        if reasons:
            raise ValueError(f"修正後資料仍未通過 OHLCV 驗證：{reasons}")

        conn = DatabaseEngine.get_connection(db_path)
        try:
            cur = conn.cursor()
            archive = cur.execute(
                "SELECT ticker,date,restoration_state FROM data_quality_quarantine WHERE id=?",
                (int(archive_id),),
            ).fetchone()
            if not archive:
                raise KeyError(f"隔離資料 id={archive_id} 不存在")
            if str(archive[0] or "").strip() != ticker or str(archive[1] or "") != row["date"]:
                raise ValueError("修正資料的 ticker/date 必須與隔離記錄完全相同")
            if archive[2] == "source_replaced":
                raise ValueError("此隔離記錄已由有效來源資料替換，拒絕重複還原")
            exists = cur.execute("SELECT 1 FROM stock_prices WHERE ticker=? AND date=?", (ticker, row["date"])).fetchone()
            if exists:
                raise ValueError("有效行情表已存在該 ticker/date；拒絕覆寫")
            price_columns = {info[1] for info in cur.execute("PRAGMA table_info(stock_prices)").fetchall()}
            values = [ticker, row["date"], float(row["open"]), float(row["high"]), float(row["low"]),
                      float(row["close"]), float(row["volume"])]
            insert_columns = ["ticker", "date", "open", "high", "low", "close", "volume"]
            if "is_intraday_estimate" in price_columns:
                values.append(int(cls._parse_nullable_flag(row.get("is_intraday_estimate", False))))
                insert_columns.append("is_intraday_estimate")
            placeholders = ",".join("?" for _ in values)
            column_sql = ",".join(f'"{column}"' for column in insert_columns)
            cur.execute(f"INSERT INTO stock_prices ({column_sql}) VALUES ({placeholders})", values)
            count = int(cur.execute("SELECT COUNT(*) FROM stock_prices WHERE ticker=?", (ticker,)).fetchone()[0])
            now = datetime.now().isoformat(timespec="seconds")
            cur.execute("""INSERT INTO sync_metadata (ticker,resolved_symbol,last_updated,row_count)
                VALUES (?,?,?,?) ON CONFLICT(ticker) DO UPDATE SET last_updated=excluded.last_updated,row_count=excluded.row_count""",
                (ticker, ticker, now, count))
            cur.execute("UPDATE data_quality_quarantine SET restoration_state='manually_corrected_restored' WHERE id=?", (int(archive_id),))
            conn.commit()
            return {"status": "restored", "archive_id": int(archive_id), "ticker": ticker,
                    "date": row["date"], "restoration_state": "manually_corrected_restored"}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @classmethod
    def repair_invalid_ohlcv(cls, db_path: Optional[str] = None, refresh_from_source: bool = True) -> Dict[str, Any]:
        """Preserve original bad rows, attempt trusted refresh, then quarantine unresolved rows."""
        db_path = db_path or cls.DEFAULT_DB_PATH
        before = cls.audit_ohlcv_rows(db_path, max_examples=1000)
        if not before.get("schema_valid", True):
            raise RuntimeError(f"無法修復：行情資料表 schema 無效 {before.get('missing_columns')}")
        invalid_count = int(before.get("invalid_unique_rows") or 0)
        if invalid_count == 0:
            return {"before_invalid_rows": 0, "prearchive": {"archived_original_rows": 0},
                    "refreshed_tickers": [], "refresh_errors": {},
                    "source_replacement": {"source_replaced_archives": 0},
                    "quarantine": {"quarantined_rows": 0, "archive_table": "data_quality_quarantine",
                                   "message": "未發現需要修復或隔離的 OHLCV 列。"},
                    "after_invalid_rows": 0, "after_examples": []}

        invalid_tickers = sorted({str(x.get("ticker")) for x in before.get("examples", []) if x.get("ticker")})
        if invalid_count > len(invalid_tickers) or len(before.get("examples", [])) >= 1000:
            conn = sqlite3.connect(db_path)
            try:
                all_rows = conn.execute("SELECT ticker,date,open,high,low,close,volume FROM stock_prices").fetchall()
                invalid_tickers = sorted({str(row[0]) for row in all_rows
                    if row[0] and cls.validate_price_row(dict(zip(cls.REQUIRED_FIELDS, row)))})
            finally:
                conn.close()

        # Capture the raw bad rows *before* trying to overwrite them. This preserves
        # evidence if the source refresh later replaces the active row with clean data.
        prearchive = cls.archive_invalid_rows_without_removal(db_path)
        refreshed = []
        refresh_errors = {}
        if refresh_from_source and invalid_tickers:
            try:
                from engines.data_engine import DataEngine
                for ticker in invalid_tickers:
                    try:
                        data = DataEngine.get_stock_data(ticker, use_cache=False)
                        if data is None or data.empty:
                            raise RuntimeError("來源沒有回傳行情")
                        work = data.copy()
                        if "date" not in work.columns:
                            raise RuntimeError("來源資料缺少 date 欄位")
                        valid_rows = []
                        for _, series in work.iterrows():
                            row = series.to_dict()
                            row["ticker"] = ticker
                            parsed_date = pd.to_datetime(row.get("date"), errors="coerce")
                            row["date"] = None if pd.isna(parsed_date) else parsed_date.strftime("%Y-%m-%d")
                            reasons = cls.validate_price_row(row)
                            if not reasons:
                                valid_rows.append(row)
                        if not valid_rows:
                            raise RuntimeError("來源資料沒有通過 OHLCV 驗證的列")
                        clean = pd.DataFrame(valid_rows)
                        columns = ["date", "open", "high", "low", "close", "volume"]
                        if "is_intraday_estimate" not in clean.columns:
                            clean["is_intraday_estimate"] = False
                        DatabaseEngine.save_prices(
                            ticker, clean[columns + ["is_intraday_estimate"]],
                            resolved_symbol=DatabaseEngine.get_resolved_symbol(ticker, db_path) or ticker,
                            db_path=db_path,
                        )
                        refreshed.append(ticker)
                    except Exception as exc:
                        refresh_errors[ticker] = f"{type(exc).__name__}: {exc}"
            except Exception as exc:
                refresh_errors["_initialization"] = f"{type(exc).__name__}: {exc}"

        source_replacement = cls.mark_source_replaced_archives(db_path, tickers=invalid_tickers)
        # Any bad observations still present after the source attempt are removed from
        # the active table only now; the original row has already been archived above.
        quarantine = cls.quarantine_invalid_ohlcv(db_path)
        after = cls.audit_ohlcv_rows(db_path, max_examples=30)
        conn = sqlite3.connect(db_path)
        try:
            remaining = int(conn.execute(
                "SELECT COUNT(*) FROM data_quality_quarantine WHERE restoration_state='awaiting_source_refresh'"
            ).fetchone()[0])
        finally:
            conn.close()
        return {
            "before_invalid_rows": invalid_count,
            "prearchive": prearchive,
            "refreshed_tickers": refreshed,
            "refresh_errors": refresh_errors,
            "source_replacement": source_replacement,
            "quarantine": quarantine,
            "after_invalid_rows": after.get("invalid_unique_rows"),
            "after_examples": after.get("examples", []),
            "archived_rows_still_awaiting_source": remaining,
            "note": "active 行情已通過完整性審核不代表數據源同步完整；請閱讀來源同步錯誤和隔離表狀態。",
        }

