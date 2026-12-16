import re
import time

try:
    import yfinance as yf
except ImportError:  # 允許離線合成資料測試與不需要行情下載的模組正常載入
    yf = None

import pandas as pd
import numpy as np

from engines.logging_config import get_logger
from engines.yf_error_capture import capture_yf_errors, hidden_error, is_rate_limited

logger = get_logger(__name__)

class DataEngine:
    """
    🚀 TQAI Pro 數據清洗與即時覆蓋引擎

    ⚠️ 修正說明（v2.7 興櫃/ETF資料擴充）：
    原本只嘗試 .TW（上市）失敗後改試 .TWO（上櫃）一次，對「上市/上櫃/ETF」
    已經夠用（ETF 本質上也是掛在 .TW 或 .TWO 底下的數字代碼，原本邏輯就
    支援），但錯誤訊息完全沒提到「興櫃」這個可能性，使用者查詢興櫃股票
    失敗時只會看到一句「查無資料」，不知道原因。

    這裡把候選後綴改成清單，依序嘗試（目前仍是 .TW / .TWO，因為 yfinance
    本身對台灣興櫃股票的資料覆蓋率非常低，即使加上其他後綴用猜的大機率
    仍抓不到 K 線，沒有意義），但在最終失敗時的錯誤訊息中明確點出「若為
    興櫃股票，yfinance 目前對興櫃資料覆蓋率低」這個限制，讓使用者理解
    失敗原因而不是誤以為程式壞掉。ETF 部分因為原邏輯已相容，不需要特別
    改資料抓取流程，只需要在顯示端（NameEngine／ScannerEngine）補上市場
    別標籤。
    """

    # 依序嘗試的上市/上櫃後綴（興櫃目前無可靠的 yfinance 後綴可補，見上方說明）
    _SUFFIX_CANDIDATES = [".TW", ".TWO"]

    # ⚠️ 修正說明（解決「ETF不能搜尋」問題）：
    # 台股代碼原本用 `ticker.isdigit()` 判斷要不要嘗試 .TW/.TWO 後綴，一般
    # 股票／傳統 ETF（0050、006208）全是數字沒問題，但槓桿/反向型 ETF
    # （例如 00631L 元大台灣50正2、00632R 元大台灣50反1、00675L 富邦臺灣
    # 加權正2）代碼帶一個英文字母尾碼，`.isdigit()` 會回傳 False，導致完全
    # 沒有嘗試附加 .TW/.TWO 後綴，直接被當成「原樣查詢」丟給 yfinance，
    # 100% 查詢失敗。改用正規表達式：允許 4~6 位數字 + 最多 2 位英文字母
    # 尾碼，涵蓋一般股票、一般 ETF 與槓桿/反向 ETF。
    _TW_CODE_PATTERN = re.compile(r'^\d{4,6}[A-Za-z]{0,2}$')

    @staticmethod
    def is_tw_code(ticker: str) -> bool:
        """判斷輸入是否符合台股代碼格式（含槓桿/反向ETF的字母尾碼）。
        供 get_stock_data() 內部使用，也供 app.py 判斷使用者輸入的是
        代碼還是公司/ETF名稱（名稱應走 NameEngine/StockDirectoryEngine
        的名稱搜尋，而不是直接當代碼查詢）。"""
        return bool(DataEngine._TW_CODE_PATTERN.match(str(ticker).strip()))

    # ------------------------------------------------------------------
    # v2.9.21 修正：行情下載備援與重試
    # 舊版流程每檔股票先用 history(period="1d") 探測 .TW，再 download，再
    # fast_info，共 3 次以上請求；且探測失敗（含速率限制、暫時性網路錯誤）
    # 會被當成「不是上市」而改用 .TWO，最後把任何暫時性錯誤都顯示成
    # 「查無股票代碼」。掃描數十檔時，第一次被 Yahoo 限流後所有股票連鎖失敗，
    # 而畫面只顯示「所有股票皆無法取得資料」，看不到真正原因。
    # 現在：不再探測、直接依序下載 .TW/.TWO；repair=True 失敗自動退回
    # repair=False，再退回 Ticker.history；速率限制時退避重試；失敗時保留
    # 真正的例外訊息。
    # ------------------------------------------------------------------
    _RETRY_ATTEMPTS = 3
    _OHLCV = ["Open", "High", "Low", "Close", "Volume"]

    @staticmethod
    def _download_history(symbol: str, period: str = "2y", repair: bool = False):
        """下載單一 symbol 的日 K。回傳 (df, last_exc)。

        df 為空且 last_exc 為 None → 來源明確表示查無資料（代碼不存在或後綴不對）。
        last_exc 不為 None → 真正的錯誤（網路、DNS、限流、套件問題）。
        yfinance 的 download() 遇到這些錯誤通常只回傳空表，原因寫在 'yfinance' logger，
        所以用 capture_yf_errors() 攔截（見 engines/yf_error_capture.py）。
        """
        last_exc = None
        for attempt in range(DataEngine._RETRY_ATTEMPTS):
            rate_limited = False
            errored = False

            # (a) yf.download：repair=True 時先試修復，失敗或空值再退回 repair=False
            for use_repair in ((True, False) if repair else (False,)):
                try:
                    with capture_yf_errors() as cap:
                        df = yf.download(symbol, period=period, interval="1d", progress=False,
                                         auto_adjust=True, repair=use_repair, threads=False, timeout=30)
                    if df is not None and not df.empty:
                        return df, None
                    hidden = hidden_error(cap)
                    if hidden is not None:
                        last_exc, errored = hidden, True
                        logger.warning("yf.download(%s, repair=%s) 回傳空表，來源錯誤：%s", symbol, use_repair, hidden)
                        if is_rate_limited(hidden):
                            rate_limited = True
                            break
                except Exception as exc:
                    last_exc, errored = exc, True
                    logger.warning("yf.download(%s, repair=%s) 失敗：%s: %s", symbol, use_repair, type(exc).__name__, exc)
                    if is_rate_limited(exc):
                        rate_limited = True
                        break

            # (b) 最後備援：Ticker.history（不同 API 路徑；斷線時會直接丟例外）
            if not rate_limited:
                try:
                    with capture_yf_errors() as cap:
                        hist = yf.Ticker(symbol).history(period=period, interval="1d", auto_adjust=True)
                    if hist is not None and not hist.empty:
                        cols = [c for c in DataEngine._OHLCV if c in hist.columns]
                        return hist[cols].copy(), None
                    hidden = hidden_error(cap)
                    if hidden is not None:
                        last_exc, errored = hidden, True
                        rate_limited = is_rate_limited(hidden)
                except Exception as exc:
                    last_exc, errored = exc, True
                    logger.warning("Ticker(%s).history 失敗：%s: %s", symbol, type(exc).__name__, exc)
                    rate_limited = is_rate_limited(exc)

            if attempt + 1 >= DataEngine._RETRY_ATTEMPTS:
                break
            if rate_limited:
                time.sleep(2.0 * (attempt + 1))   # 速率限制：退避後重試
            elif errored:
                time.sleep(0.5 * (attempt + 1))   # 暫時性錯誤：短暫等待後重試
            else:
                break                             # 來源明確回傳空資料：重試無意義
        return pd.DataFrame(), last_exc

    @staticmethod
    def get_stock_data(ticker: str, use_cache: bool = True, max_age_hours: float = 6, repair: bool = False):
        """repair=False（預設）：掃描／個股分析用，每檔只送必要請求，降低被 Yahoo 限流的機率。
        repair=True：先嘗試 yfinance 資料修復，失敗自動退回 False（批次資料同步仍固定使用 repair=True）。"""
        from engines.db_engine import DatabaseEngine
        ticker = str(ticker).strip()

        # 0. 資料庫快取讀取
        if use_cache:
            try:
                resolved_symbol = DatabaseEngine.get_resolved_symbol(ticker)
                if resolved_symbol and DatabaseEngine.is_fresh(ticker, max_age_hours):
                    cached_df = DatabaseEngine.load_prices(ticker)
                    if not cached_df.empty:
                        return cached_df.sort_values('date').reset_index(drop=True)
            except Exception as exc:
                logger.warning("讀取行情快取失敗 [%s]，改為重新下載：%s: %s", ticker, type(exc).__name__, exc)
        
        if yf is None:
            raise ImportError("缺少 yfinance 套件；請執行 `pip install -r requirements.txt` 後再下載行情。")

        # 1+2. 依序嘗試 .TW / .TWO 並下載歷史數據（不再先用 history(period="1d") 探測，
        #      避免探測失敗被誤判成「不是上市」而連鎖全部失敗）
        if DataEngine.is_tw_code(ticker):
            candidates = [ticker + sfx for sfx in DataEngine._SUFFIX_CANDIDATES]
        else:
            candidates = [ticker]

        df = pd.DataFrame()
        ticker_try = candidates[-1]
        last_exc = None
        for candidate in candidates:
            cand_df, cand_exc = DataEngine._download_history(candidate, repair=repair)
            if cand_exc is not None:
                last_exc = cand_exc
            if not cand_df.empty:
                df, ticker_try = cand_df, candidate
                break
            if cand_exc is not None and is_rate_limited(cand_exc):
                break  # 已被限流：換後綴只會再被擋，直接回報真正原因

        if df.empty:
            if last_exc is not None:
                raise Exception(
                    f"【錯誤】下載 [{ticker}] 行情失敗：{type(last_exc).__name__}: {last_exc}。"
                    f"這通常是網路連線或 Yahoo Finance 速率限制造成，並非代碼錯誤，請稍後再試。"
                )
            raise Exception(
                f"【錯誤】查無股票代碼 [{ticker}] 的資料。"
                f"若為興櫃股票，yfinance 目前對興櫃資料覆蓋率偏低，可能沒有歷史K線可用；"
                f"一般上市/上櫃股票與ETF應可正常查詢，請確認代碼是否正確。"
            )
        tkr = yf.Ticker(ticker_try)  # 僅供下方盤中即時價覆蓋使用（失敗會被安全忽略）

        # 安全壓平 MultiIndex
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
            
        df = df.reset_index()
        df.columns = [str(c).strip().lower() for c in df.columns]
        df = df.loc[:, ~df.columns.duplicated()]
        
        if 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date']).dt.tz_localize(None)
            
        # 清除不完整的盤後零交易列
        if len(df) > 1:
            last_row = df.iloc[-1]
            if (last_row['volume'] == 0) or pd.isna(last_row['close']):
                df = df.iloc[:-1].reset_index(drop=True)
                
        df = df.dropna(subset=['close', 'open', 'high', 'low']).reset_index(drop=True)

        # 3. 盤中即時價格覆蓋機制 (安全賦值)
        # ⚠️ 修正說明：原本只覆蓋 close，沒有同步調整 high/low，會出現
        # close > high 或 close < low 這種違反 OHLC 定義的資料，汙染下游所有
        # 指標（ATR、布林通道、RSI...）與K線圖。現在覆蓋 close 的同時，
        # 同步把 high/low 撐開到至少涵蓋新的 close，並且用 is_intraday_estimate
        # 欄位標記「這根K棒尚未收盤、是即時估計值」，讓下游（例如快取新鮮度判斷、
        # Beta/VaR 對齊）可以知道最後一筆不是正式收盤資料。
        df['is_intraday_estimate'] = False
        try:
            real_price = None
            if hasattr(tkr, 'fast_info'):
                real_price = getattr(tkr.fast_info, 'last_price', None)
            if real_price is None and hasattr(tkr, 'info'):
                real_price = tkr.info.get('currentPrice', None)

            if real_price is not None and real_price > 0 and not df.empty:
                real_price = float(real_price)
                close_col = df.columns.get_loc('close')
                high_col = df.columns.get_loc('high')
                low_col = df.columns.get_loc('low')
                flag_col = df.columns.get_loc('is_intraday_estimate')

                current_high = float(df.iloc[-1, high_col])
                current_low = float(df.iloc[-1, low_col])

                # 採用絕對位置 iloc 修改最後一筆，徹底阻斷 MultiIndex 或 index 不連續引發的 Bug
                df.iloc[-1, close_col] = real_price
                # 同步撐開 high/low，維持 OHLC 內部一致性（high >= close >= low）
                df.iloc[-1, high_col] = max(current_high, real_price)
                df.iloc[-1, low_col] = min(current_low, real_price)
                df.iloc[-1, flag_col] = True
        except Exception:
            logger.exception('suppressed exception in %s', __name__)

        # 4. 快取寫入
        # 注意：即時估計的最後一筆仍會寫入快取，is_intraday_estimate 會一併保存，
        # 下游可依此欄位判斷是否要排除該筆（例如 Beta 對齊計算）。
        if use_cache:
            try:
                DatabaseEngine.save_prices(ticker, df, resolved_symbol=ticker_try)
            except Exception as exc:
                logger.warning("寫入行情快取失敗 [%s]：%s: %s", ticker, type(exc).__name__, exc)

        return df

    @staticmethod
    def get_benchmark_data(symbol: str = "^TWII", use_cache: bool = True, max_age_hours: float = 6):
        """
        ⚠️ 修正說明：原本這個方法完全沒有走 DatabaseEngine 快取，每次呼叫
        （包含 app.py 個股深度分析頁面每次點擊都會呼叫一次）都重新對 yfinance
        下載一次完整 2 年份大盤資料 —— 這份資料跟正在分析的個股無關、內容
        每次都相同，明顯是可以共用快取卻沒做的效能浪費，也會不必要地增加
        撞到 yfinance 速率限制的風險。

        現在比照 get_stock_data() 的做法，把大盤指數也視為一檔「代碼」
        (例如 "^TWII") 存進同一套 stock_prices 快取表，享有一樣的新鮮期限
        機制 (max_age_hours)，行為與既有的個股快取完全一致。
        """
        from engines.db_engine import DatabaseEngine

        # 0. 資料庫快取讀取
        if use_cache:
            try:
                resolved_symbol = DatabaseEngine.get_resolved_symbol(symbol)
                if resolved_symbol and DatabaseEngine.is_fresh(symbol, max_age_hours):
                    cached_df = DatabaseEngine.load_prices(symbol)
                    if not cached_df.empty:
                        return cached_df.sort_values('date').reset_index(drop=True)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)

        if yf is None:
            raise ImportError("缺少 yfinance 套件；請執行 `pip install -r requirements.txt` 後再下載大盤行情。")

        try:
            df = yf.download(symbol, period="2y", interval="1d", progress=False, auto_adjust=True, repair=True)
            if df.empty:
                return pd.DataFrame()
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.reset_index()
            df.columns = [str(c).strip().lower() for c in df.columns]
            if 'date' in df.columns:
                df['date'] = pd.to_datetime(df['date']).dt.tz_localize(None)
            df = df.dropna(subset=['close']).reset_index(drop=True)
        except Exception as exc:
            logger.warning("下載大盤 [%s] 失敗：%s: %s", symbol, type(exc).__name__, exc)
            return pd.DataFrame()

        # 4. 快取寫入（大盤指數沒有即時估計覆蓋機制，is_intraday_estimate 一律為 False）
        if use_cache and not df.empty:
            try:
                DatabaseEngine.save_prices(symbol, df, resolved_symbol=symbol)
            except Exception as exc:
                logger.warning("寫入大盤快取失敗 [%s]：%s: %s", symbol, type(exc).__name__, exc)

        return df