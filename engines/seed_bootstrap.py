"""engines/seed_bootstrap.py — 冷啟動種子名錄（v2.9.29）

Streamlit Cloud 檔案系統不保證持久，app 重啟後 DB 可能為空。
名錄為空時載入 repo 內的種子 CSV（官方 ISIN 快照），避免 BLOCKED；
行情仍需自動同步補齊，種子不冒充最新資料。
"""
import os

import pandas as pd

from engines.logging_config import get_logger
logger = get_logger(__name__)

SEED_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "data", "seed_stock_directory.csv")


def ensure_seed_directory(db_path=None, seed_path=None) -> dict:
    from engines.db_engine import DatabaseEngine
    try:
        existing = DatabaseEngine.load_stock_directory(db_path=db_path)
        if existing is not None and not existing.empty:
            return {"status": "skipped", "rows": len(existing)}
        path = seed_path or SEED_PATH
        if not os.path.exists(path):
            return {"status": "skipped", "reason": "no seed file"}
        df = pd.read_csv(path, dtype={"code": str})
        df["etf_heuristic"] = False
        DatabaseEngine.replace_stock_directory_all(df, db_path=db_path)
        return {"status": "ok", "rows": len(df)}
    except Exception:
        logger.exception("seed bootstrap failed")
        return {"status": "error"}
