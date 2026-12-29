# -*- coding: utf-8
"""Offline data-health checks for TQAI Pro.

This module deliberately makes no network requests and does not mutate the DB.
It reports data availability and consistency; it does not claim that signals have
predictive power.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime
from typing import Any, Dict, Optional
try:
    from zoneinfo import ZoneInfo
    _TAIPEI_TZ = ZoneInfo("Asia/Taipei")
except Exception:  # Windows installation without IANA tz database
    _TAIPEI_TZ = None

import pandas as pd

from engines.decision_audit_engine import DecisionAuditEngine

LOGIC_VERSION = 98  # v2.9.98 過期檔分級（名錄外/ETF/停牌少數不永久 DEGRADED）
# 名錄內可補同步過期檔 <= 此數視為可能停牌/無成交的已知限制（info），
# 超過才 warning 觸發 DEGRADED（系統性同步落後）。
STALE_ACTIONABLE_INFO_MAX = 3


class DataQualityEngine:
    DEFAULT_DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tqai.db"
    )
    DEFAULT_EVENT_CSV = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "research", "output", "breakout_events_raw.csv"
    )
    DEFAULT_EVENT_SUMMARY = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "research", "output", "event_inventory_summary.json"
    )

    @staticmethod
    def inspect(
        db_path: Optional[str] = None,
        event_csv_path: Optional[str] = None,
        summary_json_path: Optional[str] = None,
        as_of: Optional[date] = None,
        max_price_age_days: int = 7,
        decision_journal_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Inspect database freshness and event-summary consistency.

        Status meanings:
          ok: no material local data warnings found;
          degraded: incomplete metadata or research-output quality issue;
          stale: local price data older than max_price_age_days;
          blocked: no usable price table/data or malformed database access.
        """
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        db_path = db_path or DataQualityEngine.DEFAULT_DB_PATH
        event_csv_path = event_csv_path or DataQualityEngine.DEFAULT_EVENT_CSV
        summary_json_path = summary_json_path or DataQualityEngine.DEFAULT_EVENT_SUMMARY
        decision_journal_path = decision_journal_path or os.path.join(
            project_root, "data", "decision_journal.jsonl"
        )
        now = datetime.now(_TAIPEI_TZ) if _TAIPEI_TZ is not None else datetime.now().astimezone()
        as_of = as_of or now.date()
        abs_db_path = os.path.abspath(db_path)
        try:
            db_display_path = os.path.relpath(abs_db_path, project_root)
            if db_display_path.startswith(".."):
                db_display_path = abs_db_path
        except Exception:
            db_display_path = abs_db_path
        report: Dict[str, Any] = {
            "generated_at": now.isoformat(timespec="seconds"),
            "as_of_date": as_of.isoformat(),
            "max_price_age_days": int(max_price_age_days),
            # 相對路徑讓打包的報告可攜，不洩露建置環境的 /mnt/data 絕對路徑。
            "database": {"path": db_display_path, "exists": os.path.exists(db_path)},
            "prices": {},
            "stock_directory": {},
            "research_events": {},
            "shareholding_history": {},
            "data_sources": {},
            "issues": [],
            "status": "ok",
        }

        severity_rank = {"info": 0, "warning": 1, "error": 2}
        worst_severity = "info"

        def issue(code: str, severity: str, message: str) -> None:
            nonlocal worst_severity
            report["issues"].append({"code": code, "severity": severity, "message": message})
            if severity_rank[severity] > severity_rank[worst_severity]:
                worst_severity = severity

        if not os.path.exists(db_path):
            issue("database_missing", "error", "找不到 SQLite 資料庫")
        else:
            try:
                conn = sqlite3.connect(db_path)
                try:
                    tables = {row[0] for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()}
                    report["database"]["tables"] = sorted(tables)
                    if "stock_prices" not in tables:
                        report["prices"] = {"rows": 0, "tickers": 0, "latest_date": None, "age_days": None}
                        issue("prices_table_missing", "error", "資料庫缺少 stock_prices 表")
                    else:
                        price_stats = conn.execute(
                            "SELECT COUNT(*), COUNT(DISTINCT ticker), MIN(date), MAX(date) FROM stock_prices"
                        ).fetchone()
                        rows, tickers, first_date, latest_date = price_stats
                        age_days = None
                        if latest_date:
                            try:
                                age_days = (as_of - date.fromisoformat(str(latest_date)[:10])).days
                            except ValueError:
                                issue("price_date_invalid", "warning", f"行情最新日期無法解析：{latest_date}")
                        report["prices"] = {
                            "rows": int(rows or 0), "tickers": int(tickers or 0),
                            "first_date": first_date, "latest_date": latest_date,
                            "age_days": age_days,
                        }
                        if not rows:
                            issue("prices_empty", "error", "stock_prices 沒有任何行情資料")
                        elif age_days is not None and age_days > max_price_age_days:
                            issue("prices_stale", "warning",
                                  f"行情最新日期為 {latest_date}，距檢查日期 {age_days} 天，超過 {max_price_age_days} 天門檻")
                        elif age_days is not None and age_days < 0:
                            issue("price_date_future", "warning",
                                  f"行情最新日期 {latest_date} 晚於檢查日期 {as_of.isoformat()}，請核對來源日期或時區")

                        # OHLCV data-integrity checks. Zero volume is reported but not
                        # itself treated as invalid because suspended/no-trade sessions may exist.
                        price_columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_prices)").fetchall()}
                        required_price_columns = {"ticker", "date", "open", "high", "low", "close", "volume"}
                        missing_price_columns = sorted(required_price_columns - price_columns)
                        report["prices"]["missing_required_columns"] = missing_price_columns
                        if missing_price_columns:
                            issue("price_schema_invalid", "error",
                                  "stock_prices 缺少必要欄位：" + ", ".join(missing_price_columns))
                        else:
                            duplicate_groups = int(conn.execute("""
                                SELECT COUNT(*) FROM (
                                    SELECT ticker, date FROM stock_prices
                                    GROUP BY ticker, date HAVING COUNT(*) > 1
                                )
                            """).fetchone()[0])
                            report["prices"]["duplicate_ticker_date_groups"] = duplicate_groups
                            if duplicate_groups:
                                issue("duplicate_price_keys", "warning",
                                      f"發現 {duplicate_groups} 個 ticker/date 重複組，可能讓指標或回測重複計入行情")

                        intraday_expr = (
                            "SUM(CASE WHEN is_intraday_estimate = 1 THEN 1 ELSE 0 END)"
                            if "is_intraday_estimate" in price_columns else "0"
                        )
                        if not missing_price_columns:
                            quality_row = conn.execute(f"""
                                SELECT
                                    SUM(CASE WHEN open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN open <= 0 OR high <= 0 OR low <= 0 OR close <= 0 THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN high < low OR high < open OR high < close OR low > open OR low > close THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN volume < 0 THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN volume = 0 THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN volume IS NULL THEN 1 ELSE 0 END),
                                    {intraday_expr}
                                FROM stock_prices
                            """).fetchone()
                            ohlcv_quality = {
                                "missing_core_ohlc_rows": int(quality_row[0] or 0),
                                "nonpositive_price_rows": int(quality_row[1] or 0),
                                "impossible_ohlc_rows": int(quality_row[2] or 0),
                                "negative_volume_rows": int(quality_row[3] or 0),
                                "zero_volume_rows": int(quality_row[4] or 0),
                                "missing_volume_rows": int(quality_row[5] or 0),
                                "intraday_estimate_rows": int(quality_row[6] or 0),
                            }
                        else:
                            ohlcv_quality = {"missing_core_ohlc_rows": None, "nonpositive_price_rows": None,
                                             "impossible_ohlc_rows": None, "negative_volume_rows": None,
                                             "zero_volume_rows": None, "missing_volume_rows": None,
                                             "intraday_estimate_rows": None}
                        report["prices"]["ohlcv_quality"] = ohlcv_quality
                        # Count each bad OHLCV row once, with an example and reason codes.
                        # The SQL category counts above can overlap (e.g. a row can have both
                        # impossible high/low and a non-positive close), so do not add them as
                        # if they represented unique records. Also catch NaN/inf and malformed dates.
                        try:
                            from engines.data_maintenance_engine import DataMaintenanceEngine
                            ohlcv_audit = DataMaintenanceEngine.audit_ohlcv_rows(db_path, max_examples=20)
                        except Exception as audit_exc:
                            ohlcv_audit = {"invalid_unique_rows": None, "category_counts": {}, "examples": [],
                                           "audit_error": f"{type(audit_exc).__name__}: {audit_exc}"}
                        ohlcv_quality["invalid_unique_rows"] = ohlcv_audit.get("invalid_unique_rows")
                        ohlcv_quality["invalid_reason_counts"] = ohlcv_audit.get("category_counts", {})
                        ohlcv_quality["invalid_examples"] = ohlcv_audit.get("examples", [])
                        if ohlcv_audit.get("audit_error"):
                            issue("ohlcv_row_audit_failed", "warning", "OHLCV 唯一列審核失敗：" + ohlcv_audit["audit_error"])
                        elif (ohlcv_audit.get("invalid_unique_rows") or 0) > 0:
                            issue("ohlcv_integrity_failed", "warning",
                                  f"OHLCV 發現 {ohlcv_audit.get('invalid_unique_rows')} 筆不合格唯一列；每筆列出的原因可能重疊。 "
                                  "請先執行資料修復流程；原始無效列會進隔離表留存，不會以推測數值補齊。")
                        # Count stale tickers using their own most recent data dates.
                        # v2.9.98 分級（與 auto_update.classify_lagging 同口徑）：
                        # 不在官方名錄（下市/舊代碼殘留）與 ETF 過期排除並明示
                        # （info）；名錄內普通股為可補同步 actionable，少數
                        # （<=STALE_ACTIONABLE_INFO_MAX，可能停牌/無成交）info
                        # 不永久 DEGRADED，多數才 warning；日期無效維持 warning。
                        # inspect 為離線唯讀，補同步由 auto_update 以
                        # classify_lagging 的 actionable 清單觸發，此處明示清單。
                        ticker_dates = conn.execute(
                            "SELECT ticker, MAX(date) FROM stock_prices GROUP BY ticker"
                        ).fetchall()
                        stale_tickers, stale_invalid_date = [], []
                        for ticker, ticker_latest in ticker_dates:
                            try:
                                ticker_age = (as_of - date.fromisoformat(str(ticker_latest)[:10])).days
                            except (TypeError, ValueError):
                                stale_invalid_date.append(str(ticker))
                                continue
                            if ticker_age > max_price_age_days:
                                stale_tickers.append(str(ticker))
                        directory_etf = {}
                        if "stock_directory" in tables:
                            dir_cols = {row[1] for row in conn.execute(
                                "PRAGMA table_info(stock_directory)").fetchall()}
                            if "code" in dir_cols:
                                etf_expr = "is_etf" if "is_etf" in dir_cols else "NULL"
                                for _code, _is_etf in conn.execute(
                                        f"SELECT code, {etf_expr} FROM stock_directory"):
                                    if _code is None:
                                        continue
                                    _key = str(_code).strip().upper()
                                    if _key not in directory_etf or (
                                            directory_etf[_key] is None
                                            and _is_etf is not None):
                                        directory_etf[_key] = _is_etf
                                    elif str(_is_etf).strip() in ("1", "1.0", "True", "true"):
                                        directory_etf[_key] = _is_etf
                        try:
                            from engines.auto_update import _is_etf_code
                        except ImportError:  # 熱重載舊模組缺名時以代碼慣例補判
                            import re as _re
                            def _is_etf_code(code, directory_is_etf):
                                return bool(_re.match(
                                    r"^00\d{2,4}[A-Za-z]{0,2}$",
                                    str(code).strip().upper()))
                        stale_actionable, stale_excluded, stale_etf = [], [], []
                        for ticker in stale_tickers:
                            _norm = ticker.strip().upper()
                            for _suffix in (".TW", ".TWO"):
                                if _norm.endswith(_suffix):
                                    _norm = _norm[:-len(_suffix)]
                            if _is_etf_code(_norm, directory_etf.get(_norm)):
                                stale_etf.append(ticker)
                            elif directory_etf and _norm not in directory_etf \
                                    and not ticker.startswith("^"):
                                stale_excluded.append(ticker)
                            else:
                                stale_actionable.append(ticker)
                        report["prices"]["stale_ticker_count"] = len(stale_tickers)
                        report["prices"]["stale_ticker_examples"] = stale_tickers[:20]
                        report["prices"]["stale_actionable_count"] = len(stale_actionable)
                        report["prices"]["stale_actionable_examples"] = stale_actionable[:20]
                        report["prices"]["stale_excluded_not_in_directory_count"] = len(stale_excluded)
                        report["prices"]["stale_excluded_not_in_directory_examples"] = stale_excluded[:20]
                        report["prices"]["stale_etf_count"] = len(stale_etf)
                        report["prices"]["stale_etf_examples"] = stale_etf[:20]
                        report["prices"]["stale_invalid_date_count"] = len(stale_invalid_date)
                        report["prices"]["stale_invalid_date_examples"] = stale_invalid_date[:20]
                        report["prices"]["stale_resync_recommended"] = bool(stale_actionable)
                        report["prices"]["stale_resync_tickers"] = stale_actionable[:20]
                        if age_days is not None and age_days <= max_price_age_days:
                            if stale_excluded:
                                issue("stale_tickers_excluded_not_in_directory", "info",
                                      f"有 {len(stale_excluded)} 檔自身行情超過 {max_price_age_days} 天"
                                      f"但不在官方名錄（下市/舊代碼殘留：{'、'.join(stale_excluded[:20])}），"
                                      "已排除不觸發 DEGRADED、不補同步")
                            if stale_etf:
                                issue("stale_etf_tickers", "info",
                                      f"有 {len(stale_etf)} 檔 ETF 自身行情超過 {max_price_age_days} 天"
                                      f"（{'、'.join(stale_etf[:20])}），與自動更新口徑一致分列明示，"
                                      "不觸發 DEGRADED")
                            if stale_actionable:
                                _sev = ("info" if len(stale_actionable)
                                        <= STALE_ACTIONABLE_INFO_MAX else "warning")
                                issue("stale_tickers_found", _sev,
                                      f"雖然資料庫全域最新日期看似新鮮，仍有 {len(stale_actionable)} 檔"
                                      f"名錄內股票自身行情超過 {max_price_age_days} 天"
                                      f"（{'、'.join(stale_actionable[:20])}）；已列入可補同步清單"
                                      "（程式自動更新以 classify_lagging actionable 觸發補同步）"
                                      + ("；少數檔可能為停牌/無成交，屬已知限制不觸發 DEGRADED"
                                         if _sev == "info" else "；檔數偏多，疑系統性同步落後"))
                        if stale_invalid_date:
                            issue("stale_ticker_date_invalid", "warning",
                                  f"有 {len(stale_invalid_date)} 檔股票最新行情日期無法解析"
                                  f"（{'、'.join(stale_invalid_date[:20])}），請核對來源日期")
                        if "sync_metadata" in tables:
                            sync_count, oldest_sync, latest_sync = conn.execute(
                                "SELECT COUNT(*), MIN(last_updated), MAX(last_updated) FROM sync_metadata"
                            ).fetchone()
                            report["prices"]["sync_metadata"] = {
                                "rows": int(sync_count or 0), "oldest_sync": oldest_sync,
                                "latest_sync": latest_sync,
                            }

                    if "stock_directory" in tables:
                        directory_count = int(conn.execute("SELECT COUNT(*) FROM stock_directory").fetchone()[0])
                        dir_columns = {row[1] for row in conn.execute("PRAGMA table_info(stock_directory)").fetchall()}
                        _distinct = int(conn.execute(
                        "SELECT COUNT(DISTINCT code) FROM stock_directory").fetchone()[0])
                        directory_info = {"rows": directory_count,
                                          "distinct_codes": _distinct,
                                          "available": directory_count > 0}
                        if directory_count:
                            if "market" in dir_columns:
                                directory_info["market_counts"] = {str(m): int(n) for m, n in conn.execute(
                                    "SELECT market, COUNT(*) FROM stock_directory GROUP BY market").fetchall()}
                            else:
                                directory_info["market_counts"] = None
                                issue("stock_directory_schema_incomplete", "warning",
                                      "stock_directory 缺少 market 欄位；無法驗證上市/上櫃/興櫃分布")
                            directory_info["last_updated"] = conn.execute("SELECT MAX(last_updated) FROM stock_directory").fetchone()[0] if "last_updated" in dir_columns else None
                            if "etf_classification_status" in dir_columns:
                                status_rows = conn.execute("SELECT COALESCE(etf_classification_status,'unknown'), COUNT(*) FROM stock_directory GROUP BY 1").fetchall()
                                directory_info["etf_classification_counts"] = {str(k): int(v) for k, v in status_rows}
                                if "is_etf" in dir_columns:
                                    directory_info["official_etf_known_rows"] = int(conn.execute(
                                        "SELECT COUNT(*) FROM stock_directory WHERE etf_classification_status='official' AND is_etf IS NOT NULL").fetchone()[0])
                                    directory_info["etf_unknown_rows"] = int(conn.execute(
                                        "SELECT COUNT(*) FROM stock_directory WHERE is_etf IS NULL OR etf_classification_status!='official'").fetchone()[0])
                                else:
                                    directory_info["official_etf_known_rows"] = 0
                                    directory_info["etf_unknown_rows"] = directory_count
                            else:
                                directory_info["etf_classification_counts"] = {"legacy_unverified": directory_count}
                                directory_info["official_etf_known_rows"] = 0
                                directory_info["etf_unknown_rows"] = directory_count
                                issue("stock_directory_etf_provenance_missing", "warning",
                                      "股票名錄缺少 ETF 分類來源欄位；舊 True/False 值不會被視為官方驗證")
                        report["stock_directory"] = directory_info
                        if directory_count == 0:
                            issue("stock_directory_empty", "warning",
                                  "stock_directory 為空；請同步官方全市場名錄。名稱搜尋、全市場篩選及 ETF 身分驗證尚未就緒")
                        elif directory_info.get("etf_unknown_rows", 0):
                            # v2.9.80：未知比例極低（≤1%，如 TDR 等）屬已知限制，
                            # 降為 info 不觸發 DEGRADED；比例高才警告。
                            _unknown = directory_info['etf_unknown_rows']
                            _sev = "info" if _unknown <= max(1, directory_count // 100) else "warning"
                            issue("stock_directory_etf_partial", _sev,
                                  f"股票名錄已有 {directory_count} 筆，但 {_unknown} 筆 ETF 分類尚未取得官方證券種類證據；這些項目保留未知，不當成非 ETF（已知限制，比例低時僅供參考）")
                    else:
                        report["stock_directory"] = {"rows": 0, "available": False}
                        issue("stock_directory_missing", "warning", "資料庫缺少 stock_directory 表")

                    table_counts = {}
                    for table in ("shareholding_snapshot_history", "trade_journal", "watchlist_status", "watchlist_status_history", "data_quality_quarantine"):
                        if table in tables:
                            table_counts[table] = int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
                        else:
                            table_counts[table] = None
                    report["database"]["table_counts"] = table_counts
                    if table_counts.get("data_quality_quarantine") is not None:
                        q_rows = conn.execute("SELECT COALESCE(restoration_state,'unknown'), COUNT(*) FROM data_quality_quarantine GROUP BY 1").fetchall()
                        q_states = {str(k): int(v) for k, v in q_rows}
                        q_total = sum(q_states.values())
                        report["quarantine"] = {"rows": q_total, "states": q_states,
                            "awaiting_source_refresh": int(q_states.get("awaiting_source_refresh", 0))}
                        if q_states.get("awaiting_source_refresh", 0):
                            # v2.9.97 分級：已隔離列已移出有效行情表，
                            # 不再污染計算，降 info 不持續 DEGRADED；
                            # 有效表內仍有不合格列才 warning（上方）。
                            issue("quarantined_ohlcv_pending_source", "info",
                                  f"有 {q_states['awaiting_source_refresh']} 筆原始無效行情已隔離（已移出有效行情表，不影響計算），"
                                  "待官方收盤表自動替換或人工修正；原始值保留在 data_quality_quarantine（已知限制，不觸發 DEGRADED）")
                    else:
                        report["quarantine"] = {"rows": 0, "states": {}, "awaiting_source_refresh": 0}

                    if table_counts.get("shareholding_snapshot_history") is None:
                        report["shareholding_history"] = {"rows": 0, "codes": 0, "snapshot_dates": 0, "state": "missing_table"}
                        issue("shareholding_history_table_missing", "warning",
                              "資料庫缺少 shareholding_snapshot_history 表；請執行 schema 更新並同步 TDCC 快照")
                    else:
                        sh_count = table_counts["shareholding_snapshot_history"]
                        if sh_count:
                            sh_row = conn.execute("SELECT COUNT(DISTINCT date), COUNT(DISTINCT code), MAX(date), MIN(date) FROM shareholding_snapshot_history").fetchone()
                            sh_dates, sh_codes, sh_latest, sh_first = int(sh_row[0] or 0), int(sh_row[1] or 0), sh_row[2], sh_row[3]
                            try:
                                sh_age = (as_of - date.fromisoformat(str(sh_latest)[:10])).days if sh_latest else None
                            except ValueError:
                                sh_age = None
                            sh_state = "comparable" if sh_dates >= 2 else "baseline_only"
                            report["shareholding_history"] = {"rows": sh_count, "codes": sh_codes, "snapshot_dates": sh_dates,
                                "first_date": sh_first, "latest_date": sh_latest, "age_days": sh_age, "state": sh_state}
                            if sh_dates < 2:
                                # v2.9.80：單快照為已知限制（逐週累積），info 不觸發 DEGRADED
                                issue("shareholding_history_baseline_only", "info",
                                      f"已保存 {sh_codes} 檔代碼的集保快照，但只有 {sh_dates} 個報告日期；這是基準快照，至少再累積一個不同週期日期才能計算持股變化")
                            if sh_age is not None and sh_age > 14:
                                issue("shareholding_snapshot_stale", "warning",
                                      f"集保最新快照日期為 {sh_latest}，已落後 {sh_age} 天；請更新 TDCC 資料源")
                        else:
                            report["shareholding_history"] = {"rows": 0, "codes": 0, "snapshot_dates": 0, "state": "missing"}
                            issue("shareholding_history_empty", "warning",
                                  "本機尚無集保持股快照；按資料管理・品質診斷頁籤的「同步集保持股」取得全市場基準快照。缺資料不代表持股變化為零")
                    if "data_source_sync" in tables:
                        source_rows = conn.execute("SELECT source_key,status,last_attempt_at,last_success_at,record_count,source_data_date,message FROM data_source_sync").fetchall()
                        report["data_sources"] = {str(row[0]): {"status": row[1], "last_attempt_at": row[2],
                            "last_success_at": row[3], "record_count": row[4], "source_data_date": row[5], "message": row[6]}
                            for row in source_rows}
                        for source_key, source_meta in report["data_sources"].items():
                            _sync_status = str(source_meta.get("status", "")).lower()
                            if _sync_status in {"running", "pending"}:
                                # inspect 不改 DB：逾時 running 在報告中虛擬
                                # 標記 interrupted（info，不永久 DEGRADED）；
                                # 實際寫回由同步引擎讀取/啟動回收負責。
                                # last_attempt_at 為系統本地 naive 時間，
                                # 以同一時鐘比較年齡。
                                _attempt_dt = None
                                try:
                                    _attempt_text = str(source_meta.get("last_attempt_at") or "").strip()
                                    if _attempt_text and _attempt_text.lower() not in {"none", "nan", "nat"}:
                                        _attempt_dt = datetime.fromisoformat(
                                            _attempt_text.replace("Z", "+00:00"))
                                        if _attempt_dt.tzinfo is not None:
                                            _attempt_dt = _attempt_dt.astimezone().replace(tzinfo=None)
                                except (TypeError, ValueError):
                                    _attempt_dt = None
                                _age_min = ((datetime.now() - _attempt_dt).total_seconds() / 60
                                            if _attempt_dt is not None else None)
                                if _age_min is None or _age_min > 30:
                                    source_meta["status"] = "interrupted"
                                    source_meta["recovered_from"] = _sync_status
                                    _sync_status = "interrupted"
                            if _sync_status == "error":
                                issue("data_source_sync_failed", "warning",
                                      f"資料源 {source_key} 最近一次同步失敗：{source_meta.get('message') or '未提供錯誤細節'}")
                            elif _sync_status in {"running", "pending"}:
                                issue("data_source_sync_incomplete", "warning",
                                      f"資料源 {source_key} 狀態為 {source_meta.get('status')}；可能曾中斷，請確認最後成功時間")
                            elif _sync_status == "interrupted":
                                issue("data_source_sync_interrupted", "info",
                                      f"資料源 {source_key} 上次同步中斷（interrupted，已回收逾時 running 殘留）；"
                                      "請重新同步確認，本項不觸發 DEGRADED")
                            # skipped_stale_source：來源較舊、本機較新而跳過
                            # 覆寫，屬正常保護，不列為品質問題。
                finally:
                    conn.close()
            except Exception as exc:
                issue("database_read_failed", "error", f"讀取 SQLite 失敗：{type(exc).__name__}: {exc}")

        # Validate the event dataset and compare its statistics with the saved summary.
        event_info: Dict[str, Any] = {
            "csv_exists": os.path.exists(event_csv_path),
            "summary_exists": os.path.exists(summary_json_path),
            "csv_rows_raw": None,
            "event_rows_unique": None,
            "duplicate_event_rows": None,
            "etf_unknown_rows": None,
            "summary_consistent": None,
        }
        actual = None
        if event_info["csv_exists"]:
            try:
                event_df = pd.read_csv(event_csv_path, encoding="utf-8-sig", dtype={"ticker": str})
                event_info["csv_rows_raw"] = int(len(event_df))
                required = {"ticker", "event_date"}
                if not required.issubset(event_df.columns):
                    issue("event_csv_schema_invalid", "warning",
                          f"事件 CSV 缺少欄位：{', '.join(sorted(required - set(event_df.columns)))}")
                else:
                    valid = event_df["ticker"].notna() & (event_df["ticker"].astype(str).str.strip() != "")
                    dates = pd.to_datetime(event_df["event_date"], errors="coerce")
                    valid = valid & dates.notna()
                    clean = event_df.loc[valid].copy()
                    clean["event_date"] = dates.loc[valid].dt.strftime("%Y-%m-%d")
                    duplicates = int(clean.duplicated(["ticker", "event_date"]).sum())
                    unique = clean.drop_duplicates(["ticker", "event_date"])
                    event_info["event_rows_unique"] = int(len(unique))
                    event_info["duplicate_event_rows"] = duplicates
                    event_info["invalid_rows"] = int(len(event_df) - len(clean))
                    if duplicates:
                        issue("event_csv_duplicates", "warning", f"事件 CSV 有 {duplicates} 筆重複 ticker/event_date")
                    if event_info["invalid_rows"]:
                        issue("event_csv_invalid_rows", "warning", f"事件 CSV 有 {event_info['invalid_rows']} 筆識別欄位或日期無效的紀錄")
                    if "is_etf" in unique.columns:
                        values = unique["is_etf"].astype(str).str.strip().str.lower()
                        parsed_known = values.isin({"true", "false", "1", "0", "yes", "no", "是", "否"})
                        if "etf_classification_source" in unique.columns:
                            source_values = unique["etf_classification_source"].astype(str).str.strip().str.lower()
                            verified = parsed_known & source_values.str.startswith("official", na=False)
                        else:
                            # Legacy boolean has no evidence provenance; do not equate it with verified.
                            verified = pd.Series(False, index=unique.index)
                        event_info["etf_verified_rows"] = int(verified.sum())
                        event_info["etf_unknown_rows"] = int((~verified).sum())
                        event_info["etf_verified_coverage_pct"] = round(float(verified.mean() * 100), 2) if len(unique) else None
                        if (~verified).any():
                            issue("event_etf_unknown", "warning",
                                  f"{int((~verified).sum())} 筆事件的 ETF 分類未具官方來源證據；未驗證旗標不會被當成非 ETF")
                    actual = {
                        "total_events": int(len(unique)),
                        "date_range": [unique["event_date"].min(), unique["event_date"].max()] if len(unique) else None,
                        "distinct_tickers_with_events": int(unique["ticker"].nunique()) if len(unique) else 0,
                    }
            except Exception as exc:
                issue("event_csv_read_failed", "warning", f"讀取事件 CSV 失敗：{type(exc).__name__}: {exc}")
        else:
            issue("event_csv_missing", "info", "尚無事件研究 CSV")

        if event_info["summary_exists"]:
            try:
                with open(summary_json_path, "r", encoding="utf-8") as f:
                    saved_summary = json.load(f)
                if actual is not None:
                    comparison_fields = ("total_events", "date_range", "distinct_tickers_with_events")
                    consistent = True
                    mismatch = []
                    for field in comparison_fields:
                        if saved_summary.get(field) != actual.get(field):
                            consistent = False
                            mismatch.append(f"{field}: 摘要={saved_summary.get(field) if saved_summary.get(field) is not None else '缺項'} / CSV={actual.get(field) if actual.get(field) is not None else '缺項'}")
                    event_info["summary_consistent"] = consistent
                    if not consistent:
                        issue("event_summary_mismatch", "warning", "事件摘要與 CSV 不一致：" + "；".join(mismatch))
            except Exception as exc:
                issue("event_summary_read_failed", "warning", f"讀取事件摘要失敗：{type(exc).__name__}: {exc}")
        elif event_info["csv_exists"]:
            issue("event_summary_missing", "warning", "有事件 CSV 但沒有對應摘要 JSON")

        report["research_events"] = event_info

        # v2.9.14：若本機已啟用決策 DNA 日誌，在健康檢查中驗證其 hash chain。
        # 沒有建立過日誌屬正常狀態，不因此警告；已有紀錄卻被破壞時則升級為 error。
        try:
            journal_display_path = os.path.relpath(decision_journal_path, project_root)
            if journal_display_path.startswith(".."):
                journal_display_path = os.path.abspath(decision_journal_path)
        except ValueError:  # e.g. another Windows drive
            journal_display_path = os.path.abspath(decision_journal_path)
        journal_info = {"path": journal_display_path,
                        "exists": os.path.exists(decision_journal_path),
                        "records_checked": 0, "integrity": "not_created", "error": None}
        if journal_info["exists"]:
            try:
                journal_result = DecisionAuditEngine.verify_journal(decision_journal_path)
                journal_info.update({
                    "records_checked": journal_result.get("records_checked", 0),
                    "integrity": "valid" if journal_result.get("valid") else "failed",
                    "error": journal_result.get("error"),
                })
                if not journal_result.get("valid"):
                    issue("decision_journal_integrity_failed", "error",
                          "決策 DNA 日誌完整性檢查失敗：" + str(journal_result.get("error")))
            except Exception as exc:
                journal_info.update({"integrity": "failed", "error": str(exc)})
                issue("decision_journal_check_failed", "error",
                      f"決策 DNA 日誌檢查失敗：{type(exc).__name__}: {exc}")
        report["decision_journal"] = journal_info
        report["status"] = "blocked" if worst_severity == "error" else (
            "stale" if any(i["code"] == "prices_stale" for i in report["issues"]) else (
                "degraded" if worst_severity == "warning" else "ok"
            )
        )
        return report

    @staticmethod
    def format_messages(report: Dict[str, Any]) -> list[str]:
        """Return all actionable warnings/errors for the Streamlit banner."""
        messages = [
            item.get("message", "資料品質警示")
            for item in report.get("issues", [])
            if item.get("severity") in {"warning", "error"}
        ]
        return list(dict.fromkeys(messages))

    @staticmethod
    def format_info_messages(report: Dict[str, Any]) -> list[str]:
        """已知限制（info）：不觸發 DEGRADED 橫幅，品質中心仍可見。"""
        messages = [
            item.get("message", "資料品質說明")
            for item in report.get("issues", [])
            if item.get("severity") == "info"
        ]
        return list(dict.fromkeys(messages))
