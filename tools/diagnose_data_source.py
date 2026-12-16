"""行情來源連線診斷（v2.9.22）。

用法：python tools/diagnose_data_source.py [代碼，預設 2330]
逐項檢查：套件版本 → 代理設定 → DNS → HTTPS → yfinance 下載 → 本機資料庫，
並把每一步真正的錯誤印出來，方便判斷「掃描全部失敗」是限流、斷線還是套件問題。
"""
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HOST = "query1.finance.yahoo.com"


def line(ok, title, detail=""):
    print(f"[{'OK ' if ok else 'FAIL'}] {title}" + (f"\n       {detail}" if detail else ""))
    return ok


def main():
    code = (sys.argv[1] if len(sys.argv) > 1 else "2330").strip()
    results = []

    print("== 1. 套件版本 ==")
    try:
        import pandas, yfinance
        print(f"Python {sys.version.split()[0]} / pandas {pandas.__version__} / yfinance {yfinance.__version__}")
        results.append(line(True, "yfinance 已安裝"))
    except Exception as exc:
        results.append(line(False, "套件載入失敗", f"{type(exc).__name__}: {exc}（請先 pip install -r requirements.txt）"))
        yfinance = None

    print("\n== 2. 代理設定 ==")
    proxies = {k: v for k, v in os.environ.items() if k.lower() in ("http_proxy", "https_proxy", "all_proxy")}
    print(proxies or "未設定代理環境變數")

    print("\n== 3. DNS ==")
    try:
        ip = socket.gethostbyname(HOST)
        results.append(line(True, f"{HOST} -> {ip}"))
    except Exception as exc:
        results.append(line(False, f"無法解析 {HOST}", f"{type(exc).__name__}: {exc}（檢查網路／DNS／防火牆）"))

    print("\n== 4. HTTPS ==")
    try:
        import requests
        t0 = time.time()
        r = requests.get(f"https://{HOST}/v8/finance/chart/{code}.TW?range=5d&interval=1d",
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        ok = r.status_code == 200
        hint = "（429 = 速率限制，請等數分鐘）" if r.status_code == 429 else ""
        results.append(line(ok, f"HTTP {r.status_code}，{time.time()-t0:.1f}s {hint}"))
    except Exception as exc:
        results.append(line(False, "HTTPS 連線失敗", f"{type(exc).__name__}: {exc}"))

    print("\n== 5. yfinance 下載 ==")
    if yfinance is not None:
        for suffix in (".TW", ".TWO"):
            sym = code + suffix
            try:
                yfinance.shared._ERRORS.pop(sym, None)
                df = yfinance.download(sym, period="5d", interval="1d", progress=False,
                                       auto_adjust=True, repair=False, threads=False, timeout=20)
                err = yfinance.shared._ERRORS.get(sym)
                if df is not None and not df.empty:
                    results.append(line(True, f"{sym} 取得 {len(df)} 列，最新 {df.index[-1].date()}"))
                    break
                results.append(line(False, f"{sym} 回傳空表", f"yfinance 內部錯誤：{err or '無（可能是代碼不存在或後綴不對）'}"))
            except Exception as exc:
                results.append(line(False, f"{sym} 下載例外", f"{type(exc).__name__}: {exc}"))

    print("\n== 6. 本機資料庫 ==")
    try:
        import sqlite3
        from engines.db_engine import DatabaseEngine
        path = DatabaseEngine.DEFAULT_DB_PATH
        conn = sqlite3.connect(path)
        n, last = conn.execute("SELECT COUNT(DISTINCT ticker), MAX(date) FROM stock_prices").fetchone()
        print(f"{path}\n涵蓋 {n} 檔，最新日期 {last}")
        results.append(line(True, "資料庫可讀取"))
    except Exception as exc:
        results.append(line(False, "資料庫讀取失敗（首次使用尚未同步時屬正常）", f"{type(exc).__name__}: {exc}"))

    print("\n== 結論 ==")
    if all(results):
        print("來源與本機環境正常；若掃描仍失敗，請把畫面上的「失敗原因統計」貼出來。")
    else:
        print("上面標示 FAIL 的項目就是優先處理點：DNS/HTTPS 失敗→本機網路或代理；429→等待後再試；yfinance 空表→升級 yfinance。")


if __name__ == "__main__":
    main()
