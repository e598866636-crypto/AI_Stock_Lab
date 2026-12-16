"""pytest 全域設定：測試一律寫入暫存目錄，不碰正式的 logs/tqai.log 與 data/tqai.db。

必須在任何 engines.* 模組被 import 之前設定環境變數（logging_config 與 db_engine
在 import 時讀取），所以放在專案根目錄的 conftest.py 最上方。
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="tqai_test_")
os.environ.setdefault("TQAI_LOG_DIR", os.path.join(_TMP, "logs"))
os.environ.setdefault("TQAI_DB_PATH", os.path.join(_TMP, "tqai_test.db"))
