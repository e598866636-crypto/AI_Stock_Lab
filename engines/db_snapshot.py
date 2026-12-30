# -*- coding: utf-8 -*-
"""一致快照（v2.12.3）：排行全榜共用同一 DB 快照取樣。

同步進行中 DB 持續寫入，各榜若各自即時讀 DB，母體/代表日會因
取樣時點不同而對不上（趨勢母體差額說明與實際不符）。以 sqlite
backup API 在單一讀交易內複製快照檔，同輪全榜讀同一快照；
快照以來源檔 mtime_ns+size 簽章命名，來源變更才重建。
"""
LOGIC_VERSION = 126
import hashlib, os, sqlite3, tempfile

def db_signature(path):
    try:
        st=os.stat(path); return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (None, None)

def snapshot_db_path(db_path, sig=None):
    """回傳一致快照路徑；來源不存在回原路徑。"""
    if not db_path or not os.path.exists(db_path):
        return db_path
    sig = sig or db_signature(db_path)
    key = hashlib.sha256(f"{os.path.abspath(db_path)}|{sig}".encode()).hexdigest()[:16]
    dst = os.path.join(tempfile.gettempdir(), f"tqai_snapshot_{key}.db")
    if os.path.exists(dst) and os.path.getsize(dst)>0:
        return dst
    tmp = dst + ".tmp"
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        out = sqlite3.connect(tmp)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    os.replace(tmp, dst)
    return dst
