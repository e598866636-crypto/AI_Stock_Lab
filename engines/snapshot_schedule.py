"""engines/snapshot_schedule.py — 每日籌碼/集保快照排程入口（v2.9.87）。

供 scripts/daily_snapshot.py 由作業系統排程每日盤後呼叫：
抓集保全市場快照入歷史、三大法人排行快取、凍結當日趨勢訊號、對帳帳本。
各步驟獨立記錄成敗，失敗明示不靜默（收窄例外、寫 log）。
"""
import requests

from engines.logging_config import get_logger
logger = get_logger(__name__)


def run_daily_snapshots(db_path=None) -> dict:
    result = {}
    from engines.chip_engine import ChipEngine
    try:
        df = ChipEngine._fetch_shareholding_distribution_full(use_cache=False, db_path=db_path)
        result["shareholding"] = {"status": "ok" if not df.empty else "unavailable", "rows": len(df)}
    except (requests.RequestException, ValueError, OSError) as e:
        logger.exception("shareholding snapshot failed")
        result["shareholding"] = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    try:
        rank = ChipEngine.get_market_wide_institutional_ranking(use_cache=False, db_path=db_path)
        result["institutional"] = {"status": rank.get("status"), "date": rank.get("date")}
    except (requests.RequestException, ValueError, OSError) as e:
        logger.exception("institutional snapshot failed")
        result["institutional"] = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    try:
        from engines.signal_ledger import freeze_signals, reconcile
        from engines.trend_signals import scan_cached_strength
        scan = scan_cached_strength(db_path=db_path)  # DataFrame：代號/收盤/trend_score/日期
        rows, sdate = [], None
        if scan is not None and not scan.empty:
            sdate = str(scan["日期"].max())
            rows = [{"code": r["代號"], "score": float(r["trend_score"]), "close_price": float(r["收盤"])}
                    for _, r in scan.iterrows()]
        result["signal_ledger"] = freeze_signals(rows, sdate, db_path=db_path) if rows and sdate else {"status": "no_rows"}
        result["reconcile"] = reconcile(db_path=db_path)
    except (ValueError, KeyError, OSError) as e:
        logger.exception("signal ledger snapshot failed")
        result["signal_ledger"] = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    return result
