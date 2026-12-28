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


def ensure_seed_db(db_path=None, seed_db_path=None) -> dict:
    """v2.9.87：發佈包不含正式 data/tqai.db（整包替換不洗掉交易日誌/觀察清單）。
    首次啟動且正式 DB 不存在時，由種子檔 data/tqai_seed.db 建立；
    已存在一律不覆寫。"""
    import shutil
    from engines.config import DEFAULT_DB_PATH, SEED_DB_PATH
    target = db_path or DEFAULT_DB_PATH
    seed = seed_db_path or SEED_DB_PATH
    try:
        if os.path.exists(target):
            return {"status": "skipped", "reason": "db exists"}
        if not os.path.exists(seed):
            return {"status": "skipped", "reason": "no seed db"}
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        shutil.copyfile(seed, target)
        return {"status": "ok", "created": target}
    except OSError:
        logger.exception("seed db bootstrap failed")
        return {"status": "error"}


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
    except (OSError, ValueError, KeyError):
        logger.exception("seed bootstrap failed")
        return {"status": "error"}
