"""engines/config.py — 路徑集中設定（v2.9.87）。

所有模組一律由此取得 DB 路徑，禁止再寫死相對路徑 "data/tqai.db"
（從別的目錄啟動會讀錯庫）。TQAI_DB_PATH 可覆寫（測試/特殊部署）。
"""
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.environ.get("TQAI_DB_PATH") or os.path.join(PROJECT_ROOT, "data", "tqai.db")
SEED_DB_PATH = os.path.join(PROJECT_ROOT, "data", "tqai_seed.db")


def resolve_db_path(db_path=None) -> str:
    return db_path or DEFAULT_DB_PATH
