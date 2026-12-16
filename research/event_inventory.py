# -*- coding: utf-8 -*-
"""
research/event_inventory.py

📋 Breakout Alpha Study — Phase A: Event Inventory（事件盤點）

⚠️ 這支程式回答的問題只有一個：
    「過去（目前資料涵蓋範圍內），箱型突破（Box Breakout）事件到底有多少、
      分佈在哪些股票、有量確認/無量確認各占多少？」

它**不**計算 Forward Return、不做 CAR、不分 Bull/Bear regime 統計——那些是
Phase B/C/D 的工作，刻意留到看過這裏的結果之後才決定要不要做（Stop Rule）。

── 為什麼不能直接沿用 BreakoutEngine 現成的「即時判斷」邏輯 ──
`engines/breakout_engine.py` 的 `analyze_consolidation_box()` /
`analyze_breakout()` 是設計來回答「用到今天為止的資料，現在算不算在
突破狀態」，也就是只看「最新一天」。如果直接把這兩個函式套在一段長期
歷史資料上跑一次，只會得到「最後一天」的答案，看不到過去兩年內「到底
發生過幾次」突破。

這裡的做法是**逐日滾動**（walk-forward）：在每一個交易日 t，只用「t 那天
以前」的資料重新呼叫一次 BreakoutEngine 的函式（避免用到未來資料，也就是
避免 look-ahead bias），判斷「t 那天」是不是「第一次」從非突破狀態轉為
突破狀態（edge-triggered：只在 False→True 的那一天記一次事件，之後只要
`breakout_confirmed` 持續是 True，就不會重複計數，直到它先變回 False，
才有可能觸發下一次事件）。這樣可以確保 30 天的延續突破只算 1 個事件，
不是 30 個。

── 為什麼 Regime 只當 metadata，不當分組依據（本輪與使用者對齊的決定）──
`MarketRegimeEngine.classify()` 只依賴大盤指數（^TWII），跟個股資料無關，
所以可以先算出一份「日期 → regime」的時間序列（只需要對大盤跑一次逐日
滾動，不需要對每檔股票各跑一次）。這裡把這份 regime 時間序列直接標註在
每一筆事件上，但**不用它來分組統計**——要不要分組，等這支程式跑出真實
事件數之後再決定（事件數不夠多，分組只會製造假象的精確度）。

── Stop Rule（研究是否值得繼續的前置條件）──
本程式最後印出的 summary report 會明確標示：
  - 事件總數 < 100  → 建議停止，不要進入 Phase B（統計力不足）
  - 100 <= 事件總數 < 300 → 可以做，但結果只能當初步觀察，不能下結論
  - 事件總數 >= 300 → 統計力大致足夠，可以進入 Phase B
這個門檻是研究設計上的經驗法則，不是統計顯著性的正式檢定，僅供決定
「值不值得投入下一階段成本」，请勿當成任何形式的顯著性保證。

── 使用方式 ──
    python -m research.event_inventory --universe watchlist --limit 20
    python -m research.event_inventory --universe full --resume

⚠️ 這支程式需要對外部網路（yfinance / TWSE）發送請求，本開發沙盒環境
沒有對外網路權限，只完成了語法檢查與邏輯設計，並用合成資料做過自我測試
（見 research/test_event_inventory.py），**尚未在真實資料上實際執行過**。
請在你自己有網路權限的環境跑一次，如果 TWSE/yfinance 的欄位格式跟預期
不同，多半需要對照錯誤訊息微調。

⚠️ 效能提醒：全市場（約 1000~1700 檔上市櫃）× 約 500 個交易日 × 逐日
重算箱型的成本，保守估計是數十分鐘到超過一小時的等級（純 Python 迴圈，
不是網路請求延遲，網路延遲另計）。建議：
  1. 先用 --universe watchlist 或 --limit 20~30 檔跑一次，確認邏輯與
     資料格式沒問題、抓一下單檔平均耗時
  2. 全市場跑之前，確認 --resume（checkpoint）機制正常，避免中途失敗
     要從頭重來
  3. 股價資料本身走 DataEngine/DatabaseEngine 既有快取（6小時新鮮期），
     多次執行不會重複打 yfinance API，只有第一次真的需要下載

── 專業投資角度補強（這次新增，Phase A 範圍內、刻意只加「記錄」不加「分析」）──

這幾項補強的共同原則跟 Regime 一樣：**只當作事件的附加欄位記錄下來，
不用來做任何篩選或分組統計**——要不要用這些欄位切分析，等 Phase B 看過
樣本數之後再決定，這裡不搶先下結論。

1. **流動性標記（liquidity_level_at_event）**：直接呼叫既有的
   `RiskEngine.add_liquidity_metrics()`（沿用它的門檻：日均成交值
   <1,000萬🔴極低流動性 / <5,000萬🟡流動性偏低 / 其餘🟢正常），把突破
   當天的流動性等級記錄下來。這是本專案自己在多處文件反覆點名的風險：
   台股中小型股「線型漂亮但量能稀薄」的陷阱——一個技術面很乾淨的箱型
   突破，如果發生在極低流動性的股票上，實際上根本進不去出不來，這種
   事件不應該跟高流動性股票的突破被平等看待。這裡不是在 Inventory
   階段就排除低流動性事件（那是搶先下結論），而是先誠實記錄下來，
   讓 Phase B 可以事後決定要不要拆開看。

2. **突破幅度（breakout_magnitude_pct）**：收盤價超出箱頂的百分比。
   一檔股票剛好壓線收在箱頂 0.51%（buffer_pct 門檻剛好過）跟收在箱頂
   之上 8% 的乾脆度差很多，直覺上前者更接近雜訊觸發、後者更像真的
   有資金決心推動，但這只是「達人視角」的直覺，不是驗證過的結論——
   記錄下來，交給 Phase B 用資料檢驗這個直覺對不對。

3. **是否為 ETF（is_etf）**：透過 `StockDirectoryEngine` 對照表標記。
   ETF 的「突破」本質上是追蹤指數的技術現象，沒有個股基本面/籌碼面
   的資金動能可以解釋，跟一般個股的箱型突破可能不是同一件事——這個
   專案在 `canslim_engine.py` 已經有 ETF 特殊處理的先例（排除不適用
   的子項而非直接砍分），這裡延續同樣的誠實揭露精神，先標記，不代表
   自動排除。⚠️ 若 `stock_directory` 表尚未透過
   `StockDirectoryEngine.refresh_all()` 建立，這欄位會是 `None`
   （無法判斷），不是「不是 ETF」。

4. **同股票事件序號（event_seq_for_ticker）**：這是同一檔股票在樣本
   期間內的第幾次突破事件。達人視角常見的直覺是「壓力區被測試/突破
   越多次，這個價位的意義會被市場重新定價，第一次突破跟第三次突破
   的『真實度』可能不一樣（甚至可能反過來，多次測試後才是真突破）」，
   這同樣只是假設，記錄下來供 Phase B 檢驗，不預設答案。

5. **是否為漲停突破（is_limit_up_day，本輪新增）**：台股有 ±10% 漲跌停
   限制。如果突破當天同時是漲停(或貼近漲停)，代表這天很可能根本
   buy不到(漲停鎖死、委買排隊)，Phase B 若假設「事件當天收盤價可以
   進場」，對這類事件不成立；而且漲停鎖死當天的「突破」訊號品質可能
   跟一般技術面量價堆疊出來的突破不是同一件事(更可能是消息面/公告
   直接跳空鎖死)。這是跟 liquidity_level_at_event 同一類的 Execution
   Constraint，不是新的 Alpha 因子，只記錄不篩選。
   ⚠️ 判斷用近似門檻(收盤價相較前一日漲幅 >= 9.5%)，不是官方精確的
   跳動點位公式(實際漲停價會因為股價級距四捨五入，精確值可能是
   9.8%~10.0%之間，不是剛好10%)，這裡刻意保守取 9.5% 避免漏判，但
   不保證跟交易所公告的精確漲停價一致。

⚠️ 已知但這次刻意不處理的限制(誠實揭露，非本次範圍)：股票的除權息、
私募、現金增資等公司行動可能造成價格不連續(跳空)，這種跳空如果被
BreakoutEngine 誤判為「真突破」，會混入雜訊。yfinance 的 auto_adjust
只處理一般除權息，私募/現金增資的調整未必完整，尤其台股中小型股。
要正確處理需要額外對接 TWSE 的公司行動公告資料，目前程式碼沒有這個
資料來源，不在這次的範圍內新增(避免又是「先蓋工程再等有沒有用得上」)，
先誠實記錄這個限制，供 Phase B 解讀資料時參考。
"""


import argparse
import json
import os
import sys
import time
from datetime import datetime

import numpy as np
import pandas as pd

# 確保可以用 `python -m research.event_inventory` 或直接執行都找得到 engines/
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.logging_config import get_logger
from engines.breakout_engine import BreakoutEngine
from engines.market_regime_engine import MarketRegimeEngine
from engines.risk_engine import RiskEngine

logger = get_logger(__name__)

# 全市場代碼→是否為ETF的對照表，第一次用到時延遲載入並快取在模組層級，
# 避免每個事件都重新查一次資料庫。若 stock_directory 表是空的（尚未
# refresh_all()），維持 None，呼叫端會誠實記錄「無法判斷」而不是猜測。
_ETF_LOOKUP_CACHE = None


def _parse_nullable_bool(value):
    """將 ETF 旗標安全轉成 True/False/None；不可對字串直接呼叫 bool()。

    Python 中 bool("False") == True，若資料庫/CSV 使用文字型旗標，直接
    astype(bool) 會把「False」「0」「no」全部錯判成 ETF。未知值保留 None。
    """
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer, float, np.floating)):
        if float(value) == 1.0:
            return True
        if float(value) == 0.0:
            return False
        return None
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "是", "etf"}:
        return True
    if text in {"false", "0", "no", "n", "否", "stock", "non-etf"}:
        return False
    return None


def _get_etf_lookup() -> dict:
    global _ETF_LOOKUP_CACHE
    if _ETF_LOOKUP_CACHE is not None:
        return _ETF_LOOKUP_CACHE
    try:
        from engines.stock_directory_engine import StockDirectoryEngine
        df = StockDirectoryEngine.list_universe()
        if df.empty or "code" not in df.columns or "is_etf" not in df.columns:
            _ETF_LOOKUP_CACHE = {}
        else:
            # v2.9.16：若目錄有分類來源欄位，只接受明確的 official 狀態；
            # provisional heuristic 不可以被研究資料誤當成已確認身份。
            lookup = {}
            has_status = "etf_classification_status" in df.columns
            for _, row in df.iterrows():
                if has_status and str(row.get("etf_classification_status", "")).strip().lower() != "official":
                    continue
                parsed = _parse_nullable_bool(row.get("is_etf"))
                code = str(row.get("code", "")).strip()
                if code and parsed is not None:
                    lookup[code] = parsed
            _ETF_LOOKUP_CACHE = lookup
    except Exception:
        logger.exception("建立 ETF 對照表失敗，is_etf 欄位將一律記為 None（無法判斷）")
        _ETF_LOOKUP_CACHE = {}
    return _ETF_LOOKUP_CACHE


def _is_etf(ticker: str):
    """回傳 True/False/None。None 代表 stock_directory 表沒有這檔股票的
    資料（多半是尚未 refresh_all()），不代表「已確認不是 ETF」。"""
    lookup = _get_etf_lookup()
    return lookup.get(str(ticker).strip(), None)


def backfill_event_etf_classification(events_csv_path: str = None, summary_json_path: str = None, db_path: str = None) -> dict:
    """Backfill event ETF identity only from rows tagged with official evidence.

    Heuristic/provisional results are deliberately not written as verified values.
    Because the directory is current, this enriches historical rows using current
    security classification; it does not claim the instrument's status is point-in-time
    verified for delisted or historically reclassified instruments.
    """
    from engines.db_engine import DatabaseEngine

    path = events_csv_path or EVENTS_CSV
    if not os.path.exists(path):
        # 雲端/新環境尚無事件研究產出屬正常狀態，略過而非錯誤（v2.9.27）。
        return {"status": "skipped", "reason": f"尚無事件 CSV：{path}"}
    df = pd.read_csv(path, encoding="utf-8-sig", dtype={"ticker": str})
    if not {"ticker", "event_date"}.issubset(df.columns):
        raise ValueError("事件 CSV 缺少 ticker/event_date 欄位")
    directory = DatabaseEngine.load_stock_directory(db_path=db_path)
    official_map = {}
    if not directory.empty and {"code", "is_etf", "etf_classification_status"}.issubset(directory.columns):
        for _, row in directory.iterrows():
            if str(row.get("etf_classification_status", "")).strip().lower() != "official":
                continue
            parsed = _parse_nullable_bool(row.get("is_etf"))
            code = str(row.get("code", "")).strip()
            if code and parsed is not None:
                official_map[code] = parsed

    if "etf_classification_source" not in df.columns:
        df["etf_classification_source"] = pd.NA
    # Values written by previous heuristic-only versions lack evidence provenance.
    # Demote these to unknown before applying verified data, rather than preserving
    # an old False and silently labelling it an official non-ETF result.
    source_series = df["etf_classification_source"].astype("string")
    official_source_mask = source_series.str.startswith("official", na=False)
    if "is_etf" not in df.columns:
        df["is_etf"] = pd.Series(pd.NA, index=df.index, dtype="object")
    else:
        # Use object/nullable semantics so assigning NA never coerces booleans or
        # emits dtype warnings on newer pandas versions.
        df["is_etf"] = df["is_etf"].astype("object")
    df.loc[~official_source_mask, "is_etf"] = pd.NA
    df.loc[~official_source_mask, "etf_classification_source"] = pd.NA

    filled = 0
    retained_official = 0
    unknown = 0
    for idx, row in df.iterrows():
        if bool(official_source_mask.iloc[idx]) and _parse_nullable_bool(row.get("is_etf")) is not None:
            retained_official += 1
            continue
        code = str(row.get("ticker", "")).strip().split(".")[0]
        if code in official_map:
            df.at[idx, "is_etf"] = bool(official_map[code])
            df.at[idx, "etf_classification_source"] = "official_current_directory"
            filled += 1
        else:
            df.at[idx, "is_etf"] = pd.NA
            df.at[idx, "etf_classification_source"] = pd.NA
            unknown += 1

    out_tmp = path + ".tmp"
    try:
        df.to_csv(out_tmp, index=False, encoding="utf-8-sig")
        os.replace(out_tmp, path)
    finally:
        if os.path.exists(out_tmp):
            os.remove(out_tmp)
    summary = summarize_events(path, summary_json_path=summary_json_path)
    global _ETF_LOOKUP_CACHE
    _ETF_LOOKUP_CACHE = None
    return {"status": "ok", "rows": len(df), "official_directory_codes": len(official_map),
            "filled_from_official_directory": filled, "retained_official": retained_official,
            "still_unknown": unknown, "summary": summary}

# ==========================================
# 參數設定
# ==========================================

# 至少需要這麼多天資料才開始嘗試偵測（min_box_days + exclude_recent_days 之後
# 還要留一些緩衝，避免資料不足時箱型判斷本身就不可靠）
MIN_HISTORY_DAYS = 90

# 與 BreakoutEngine 現行預設一致，刻意不調整，確保這裡測的是「系統實際會
# 標記出來的突破」，不是研究者另外發明的一套參數
BOX_KWARGS = dict(min_box_days=20, max_box_days=60, tight_threshold_pct=12.0, exclude_recent_days=10)
BREAKOUT_KWARGS = dict(buffer_pct=0.5, confirm_window=10)
VOLUME_LOOKBACK = 30

# 台股漲跌停為 ±10%，但實際跳動點位會因股價級距四捨五入，精確值通常
# 落在 9.8%~10.0% 之間，不是剛好 10%。這裡用保守門檻 9.5% 判斷「當天
# 收盤價相較前一日是否為漲停/貼近漲停」，寧可略為寬鬆多抓一些邊界案例，
# 也不要因為門檻抓太緊漏掉真正的漲停鎖死事件。
LIMIT_UP_THRESHOLD_PCT = 9.5

OUTPUT_DIR = os.path.join(_PROJECT_ROOT, "research", "output")
EVENTS_CSV = os.path.join(OUTPUT_DIR, "breakout_events_raw.csv")
CHECKPOINT_JSON = os.path.join(OUTPUT_DIR, "event_inventory_checkpoint.json")
SUMMARY_JSON = os.path.join(OUTPUT_DIR, "event_inventory_summary.json")
ERRORS_CSV = os.path.join(OUTPUT_DIR, "event_inventory_errors.csv")

# ⚠️ 命名說明：這兩個數字是 Research v1 Pilot Study 的「工作流程門檻」
# （workflow thresholds），用來決定值不值得投入下一階段的工程成本，
# 不是經過統計檢定驗證過的顯著性臨界值，也不代表任何理論上的「正確」
# 樣本數。目前維持 100 / 300 這組既有數值——沒有新證據支持改成別的
# 數字之前，不調整（見 research/ 的討論紀錄：第一輪 Pilot Study 前，
# 樣本分布、事件集中度都還未知，此時改動門檻本身也只是換一組經驗值，
# 不是資料驅動的決定）。等第一輪、第二輪 Event Inventory 都有真實
# 分布可以參考後，再回頭評估這組數字要不要調整。
PILOT_STOP_EVENTS = 100
PILOT_GO_EVENTS = 300


# ==========================================
# Regime 時間序列（只對大盤算一次，逐日滾動）
# ==========================================

def build_regime_timeline(benchmark_df: pd.DataFrame, min_history: int = 65) -> pd.DataFrame:
    """
    對大盤指數（^TWII）做逐日滾動的 regime 分類，回傳
    columns=['date', 'regime'] 的 DataFrame，供事件標註用。

    ⚠️ 只依賴大盤資料，跟任何個股無關，所以只需要對這一份資料跑一次，
    不需要在每檔股票的迴圈裡重算——這是 Regime 相對 Breakout Inventory
    工程量小很多的原因（regime 是 O(交易日數)，breakout 是
    O(交易日數 × 股票數)）。
    """
    df = benchmark_df.copy().sort_values("date").reset_index(drop=True)
    records = []
    for t in range(min_history, len(df)):
        window = df.iloc[: t + 1]
        result = MarketRegimeEngine.classify(window)
        records.append({
            "date": df["date"].iloc[t],
            "regime": result.get("regime", "N/A（大盤資料不足）"),
        })
    return pd.DataFrame(records)


def _regime_lookup(regime_timeline: pd.DataFrame, event_date) -> str:
    if regime_timeline is None or regime_timeline.empty:
        return "N/A（無 regime 資料）"
    match = regime_timeline[regime_timeline["date"] == event_date]
    if match.empty:
        return "N/A（無對應日期）"
    return match["regime"].iloc[0]


# ==========================================
# 單一股票：逐日滾動偵測箱型突破事件
# ==========================================

def detect_breakout_events(df: pd.DataFrame, ticker: str, regime_timeline: pd.DataFrame = None) -> list:
    """
    對單一股票的完整歷史 OHLCV，逐日重算 BreakoutEngine 的箱型突破判斷，
    用「edge-triggered」（False→True 那一天才算一次事件）方式找出所有
    歷史事件，回傳 event dict 的 list。

    df 需要 columns: date, open, high, low, close, volume（DataEngine 的
    標準格式），且已依日期排序。

    每個事件除了箱型本身的欄位之外，還會附加幾個「專業投資角度」的
    metadata（見本檔案開頭 docstring 的說明）：liquidity_level_at_event、
    breakout_magnitude_pct、is_etf、event_seq_for_ticker、
    is_limit_up_day。這些欄位只是記錄，這支程式不會用它們做任何篩選或
    分組——會不會用來切分析，是 Phase B 的決定。
    """
    df = df.sort_values("date").reset_index(drop=True)
    n = len(df)
    events = []

    if n < MIN_HISTORY_DAYS:
        return events

    # 流動性是整檔股票的既有價量欄位算出來的（20日滾動平均成交值），
    # 不需要逐日重算，一次算好整條時間序列即可，用事件當天的索引直接
    # 查表，避免在主迴圈裡重複呼叫。
    try:
        liquidity_df = RiskEngine.add_liquidity_metrics(df)
    except Exception:
        logger.exception(f"[{ticker}] 流動性指標計算失敗，liquidity_level_at_event 將一律記為 None")
        liquidity_df = None

    is_etf_flag = _is_etf(ticker)
    ticker_event_seq = 0

    prev_confirmed = False
    for t in range(MIN_HISTORY_DAYS, n):
        window = df.iloc[: t + 1]
        try:
            box_info = BreakoutEngine.analyze_consolidation_box(window, **BOX_KWARGS)
            breakout_info = BreakoutEngine.analyze_breakout(window, box_info, **BREAKOUT_KWARGS)
        except Exception:
            # 單一天資料異常（例如缺值）不應該讓整檔股票的迴圈中斷，
            # 視為當天無法判斷，狀態沿用前一天，繼續下一天。
            logger.exception(f"[{ticker}] day index {t} 箱型/突破判斷失敗，略過此日")
            continue

        confirmed = bool(breakout_info.get("breakout_confirmed", False))

        if confirmed and not prev_confirmed:
            # 邊緣觸發：偵測到「新的」突破事件
            event_date = df["date"].iloc[t]
            try:
                volume_info = BreakoutEngine.analyze_volume_resonance(
                    window, box_info=box_info, lookback=VOLUME_LOOKBACK
                )
                volume_confirmed = bool(volume_info.get("breakout_volume_surge_confirmed", False))
            except Exception:
                logger.exception(f"[{ticker}] day index {t} 量能共振判斷失敗，volume_confirmed 記為 None")
                volume_confirmed = None

            box_high = box_info.get("box_high")
            latest_close = float(df["close"].iloc[t])
            breakout_magnitude_pct = (
                round((latest_close - box_high) / box_high * 100, 2)
                if box_high else None
            )

            liquidity_level = None
            if liquidity_df is not None:
                try:
                    liquidity_level = liquidity_df["liquidity_level"].iloc[t]
                except Exception:
                    liquidity_level = None

            is_limit_up_day = None
            if t > 0:
                try:
                    prev_close = float(df["close"].iloc[t - 1])
                    if prev_close > 0:
                        day_change_pct = (latest_close - prev_close) / prev_close * 100
                        is_limit_up_day = bool(day_change_pct >= LIMIT_UP_THRESHOLD_PCT)
                except Exception:
                    logger.exception(f"[{ticker}] day index {t} 漲停判斷失敗，is_limit_up_day 記為 None")
                    is_limit_up_day = None

            ticker_event_seq += 1

            events.append({
                "ticker": ticker,
                "event_date": event_date.strftime("%Y-%m-%d") if hasattr(event_date, "strftime") else str(event_date),
                "box_high": box_high,
                "box_low": box_info.get("box_low"),
                "box_days": box_info.get("box_days"),
                "box_range_pct": box_info.get("range_pct"),
                "volume_confirmed": volume_confirmed,
                "regime_at_event": _regime_lookup(regime_timeline, event_date),
                "breakout_magnitude_pct": breakout_magnitude_pct,
                "liquidity_level_at_event": liquidity_level,
                "is_etf": is_etf_flag,
                "event_seq_for_ticker": ticker_event_seq,
                "is_limit_up_day": is_limit_up_day,
            })

        prev_confirmed = confirmed

    return events


# ==========================================
# 全市場/清單 orchestration + checkpoint
# ==========================================

def get_universe(scope: str, limit: int = None) -> list:
    """
    scope: 'watchlist' 使用 ScannerEngine.DEFAULT_WATCHLIST；'full' 使用
           StockDirectoryEngine.list_universe()。full 的股票名錄若為空會明確報錯，
           不會再把觀察名單冒充成全市場結果。
    """
    from engines.scanner_engine import ScannerEngine

    if scope == "watchlist":
        tickers = list(ScannerEngine.DEFAULT_WATCHLIST)
    elif scope == "full":
        from engines.stock_directory_engine import StockDirectoryEngine
        df = StockDirectoryEngine.list_universe(exclude_etf=True)
        if df.empty:
            raise RuntimeError(
                "不能執行 full universe：stock_directory 目前為空。請先在可連網的環境執行 "
                "StockDirectoryEngine.refresh_all()，確認三個市場的名錄已寫入資料庫；"
                "為避免把觀察名單冒充全市場結果，本流程不再靜默退回 DEFAULT_WATCHLIST。"
            )
        tickers = df["code"].astype(str).tolist()
    else:
        raise ValueError(f"未知的 universe scope: {scope}")

    if limit:
        tickers = tickers[:limit]
    return tickers


def _load_checkpoint() -> dict:
    if os.path.exists(CHECKPOINT_JSON):
        try:
            with open(CHECKPOINT_JSON, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            logger.exception("讀取 checkpoint 失敗，視為沒有 checkpoint 重新開始")
    return {"processed_tickers": []}


def _save_checkpoint(state: dict):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    temp_path = CHECKPOINT_JSON + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2, default=str)
        os.replace(temp_path, CHECKPOINT_JSON)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def _write_ticker_events(ticker: str, events: list, events_csv_path: str = None):
    """以本次結果取代指定股票的舊事件，避免重跑產生重複或殘留事件。

    唯一鍵採 ticker + event_date：此引擎每檔股票每個交易日最多只會產生
    一筆 edge-triggered 事件。寫入先落到暫存檔，再用 os.replace 原子替換，
    避免中途退出造成 CSV 被截斷。空事件清單也會清除該股票的舊事件。
    """
    path = events_csv_path or EVENTS_CSV
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ticker = str(ticker).strip()
    if not ticker:
        raise ValueError("ticker 不可為空")

    if os.path.exists(path) and os.path.getsize(path) > 0:
        existing = pd.read_csv(path, encoding="utf-8-sig", dtype={"ticker": str})
    else:
        existing = pd.DataFrame()

    if not existing.empty and "ticker" in existing.columns:
        existing = existing[existing["ticker"].astype(str).str.strip() != ticker]

    new_df = pd.DataFrame(events or [])
    if not new_df.empty:
        if "ticker" not in new_df.columns:
            new_df["ticker"] = ticker
        new_df["ticker"] = new_df["ticker"].astype(str).str.strip()
        # 防止呼叫者不小心把其他 ticker 的事件混入本次替換。
        new_df = new_df[new_df["ticker"] == ticker]

    if existing.empty and new_df.empty:
        # 若原檔只有被清除的 ticker，保留欄位表頭，讓下游能辨認空資料集。
        columns = list(existing.columns) if len(existing.columns) else [
            "ticker", "event_date", "box_high", "box_low", "box_days",
            "box_range_pct", "volume_confirmed", "regime_at_event",
        ]
        temp_path = path + ".tmp"
        try:
            pd.DataFrame(columns=columns).to_csv(temp_path, index=False, encoding="utf-8-sig")
            os.replace(temp_path, path)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        return

    combined = pd.concat([existing, new_df], ignore_index=True, sort=False)
    if not combined.empty and {"ticker", "event_date"}.issubset(combined.columns):
        combined["ticker"] = combined["ticker"].astype(str).str.strip()
        combined["event_date"] = combined["event_date"].astype(str).str.slice(0, 10)
        combined = combined.drop_duplicates(subset=["ticker", "event_date"], keep="last")
        combined = combined.sort_values(["ticker", "event_date"], kind="stable")

    temp_path = path + ".tmp"
    try:
        combined.to_csv(temp_path, index=False, encoding="utf-8-sig")
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def _append_errors_csv(ticker: str, error: str):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df = pd.DataFrame([{"ticker": ticker, "error": error, "timestamp": datetime.now().isoformat()}])
    header = not os.path.exists(ERRORS_CSV)
    df.to_csv(ERRORS_CSV, mode="a", header=header, index=False, encoding="utf-8-sig")


def run_inventory(scope: str = "watchlist", limit: int = None, resume: bool = True,
                   sleep_sec: float = 0.3, benchmark_period_days: int = None,
                   progress_callback=None):
    """
    主流程：
      1. 取得股票清單
      2. 建立一次性的 regime 時間序列（只對大盤跑一次）
      3. 逐檔股票：抓歷史資料 → 逐日滾動偵測事件 → 取代該股票的事件列 → 更新 checkpoint
      4. 全部跑完後，統計 Phase A summary report
    """
    from engines.data_engine import DataEngine

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    tickers = get_universe(scope, limit=limit)
    logger.info(f"Event Inventory 開始，universe scope={scope}，共 {len(tickers)} 檔股票")

    checkpoint = _load_checkpoint() if resume else {"processed_tickers": [], "failed_tickers": []}
    processed = set(checkpoint.get("processed_tickers", []))
    failed = set(checkpoint.get("failed_tickers", []))
    checkpoint["scope"] = scope

    # 只需要對大盤資料建立一次 regime 時間序列
    logger.info("建立大盤 regime 時間序列（只需要跑一次，跟個股迴圈無關）...")
    try:
        benchmark_df = DataEngine.get_benchmark_data("^TWII", use_cache=True)
        regime_timeline = build_regime_timeline(benchmark_df) if benchmark_df is not None and not benchmark_df.empty else pd.DataFrame()
    except Exception:
        logger.exception("取得大盤資料或建立 regime 時間序列失敗，事件仍會記錄，但 regime_at_event 會是 N/A")
        regime_timeline = pd.DataFrame()

    total = len(tickers)
    for i, ticker in enumerate(tickers):
        ticker = str(ticker).strip()
        if not ticker:
            continue
        if ticker in processed:
            logger.info(f"[{i+1}/{total}] {ticker} 已處理過（checkpoint），略過")
            continue

        succeeded = False
        try:
            df = DataEngine.get_stock_data(ticker, use_cache=True)
            if df is None or df.empty:
                # 空結果可能是暫時下載失敗，也可能是供應商缺資料；不要把舊事件
                # 當成已重新驗證而刪除，也不要把 ticker 標記為成功完成。
                logger.warning(f"[{ticker}] 沒有股價資料；保留既有事件並標記待重試")
                _append_errors_csv(ticker, "empty_price_data")
            else:
                events = detect_breakout_events(df, ticker, regime_timeline=regime_timeline)
                _write_ticker_events(ticker, events)
                logger.info(f"[{i+1}/{total}] {ticker} 完成，偵測到 {len(events)} 個事件")
                succeeded = True
        except Exception as e:
            logger.exception(f"[{ticker}] 處理失敗，將保留為待重試")
            _append_errors_csv(ticker, str(e))

        if succeeded:
            processed.add(ticker)
            failed.discard(ticker)
        else:
            failed.add(ticker)
        checkpoint["processed_tickers"] = sorted(processed)
        checkpoint["failed_tickers"] = sorted(failed)
        checkpoint["last_updated"] = datetime.now().astimezone().isoformat(timespec="seconds")
        _save_checkpoint(checkpoint)

        if progress_callback:
            progress_callback(i + 1, total, ticker)

        if sleep_sec:
            time.sleep(sleep_sec)  # 避免對 yfinance/TWSE 短時間內大量請求

    logger.info("Event Inventory 全部股票處理完畢，開始產出 summary report")
    return summarize_events()


# ==========================================
# Phase A Summary：事件數、分布、集中度、Stop Rule
# ==========================================

def _nullable_bool_series(series: pd.Series) -> pd.Series:
    """將 CSV 的布林值穩定解析成 True/False/None，未知不會被當成 False。"""
    def parse(value):
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        if pd.isna(value):
            return None
        if isinstance(value, (bool, np.bool_)):
            return bool(value)
        if isinstance(value, (int, np.integer, float, np.floating)):
            if float(value) == 1:
                return True
            if float(value) == 0:
                return False
            return None
        text = str(value).strip().lower()
        if text in {"true", "1", "yes", "y", "是"}:
            return True
        if text in {"false", "0", "no", "n", "否"}:
            return False
        return None
    return series.map(parse)


def summarize_events(events_csv_path: str = None, summary_json_path: str = None) -> dict:
    """產生 Phase A 摘要。

    若傳入自訂 CSV 而未指定 summary_json_path，僅回傳統計結果、不會覆寫
    專案的正式摘要；只有正式事件檔才會更新預設摘要。這可避免 pytest 或
    臨時研究資料把交付包中的 production summary 改成測試數字。
    """
    path = events_csv_path or EVENTS_CSV
    is_default_source = os.path.abspath(path) == os.path.abspath(EVENTS_CSV)
    output_path = summary_json_path or (SUMMARY_JSON if is_default_source else None)

    def finish(summary):
        if output_path:
            _save_summary(summary, output_path=output_path)
        return summary

    if not os.path.exists(path):
        return finish({
            "status": "no_events_file", "total_events": 0, "total_events_raw": 0,
            "duplicate_event_rows": 0,
            "stop_rule_verdict": "STOP（找不到事件檔案，等同於 0 個事件）",
            "quality_warnings": ["找不到事件 CSV"],
        })

    df = pd.read_csv(path, encoding="utf-8-sig", dtype={"ticker": str})
    required_columns = {"ticker", "event_date", "volume_confirmed"}
    missing_columns = sorted(required_columns - set(df.columns))
    if missing_columns:
        return finish({
            "status": "invalid_schema", "total_events": 0,
            "missing_columns": missing_columns,
            "stop_rule_verdict": "STOP（事件 CSV 缺少必要欄位，不能進行有效統計）",
            "quality_warnings": [f"缺少必要欄位：{', '.join(missing_columns)}"],
        })

    total_events_raw = int(len(df))
    quality_warnings = []
    raw_dates = df["event_date"].copy()
    parsed_dates = pd.to_datetime(raw_dates, errors="coerce")
    invalid_event_date_count = int(parsed_dates.isna().sum())
    df["event_date"] = parsed_dates
    invalid_ticker_mask = df["ticker"].isna() | (df["ticker"].astype(str).str.strip() == "")
    if invalid_ticker_mask.any():
        quality_warnings.append(f"有 {int(invalid_ticker_mask.sum())} 筆事件缺少 ticker，已從統計排除")
    if invalid_event_date_count:
        quality_warnings.append(f"有 {invalid_event_date_count} 筆事件日期無效，已從統計排除")
    df = df.loc[~invalid_ticker_mask & df["event_date"].notna()].copy()

    duplicate_event_rows = 0
    if not df.empty:
        df["ticker"] = df["ticker"].astype(str).str.strip()
        duplicate_mask = df.duplicated(subset=["ticker", "event_date"], keep="first")
        duplicate_event_rows = int(duplicate_mask.sum())
        if duplicate_event_rows:
            quality_warnings.append(f"事件 CSV 有 {duplicate_event_rows} 筆重複 ticker/event_date，摘要已去重")
            df = df.loc[~duplicate_mask].copy()

    total_events = int(len(df))
    if total_events == 0:
        return finish({
            "status": "empty", "total_events": 0, "total_events_raw": total_events_raw,
            "duplicate_event_rows": duplicate_event_rows,
            "stop_rule_verdict": "STOP（有效事件數為 0，不能進入 Phase B）",
            "quality_warnings": quality_warnings or ["沒有可統計的有效事件"],
        })

    bool_columns = ["volume_confirmed", "is_etf", "is_limit_up_day"]
    for col in bool_columns:
        if col in df.columns:
            df[col + "__parsed"] = _nullable_bool_series(df[col])

    date_span_days = int((df["event_date"].max() - df["event_date"].min()).days)
    if date_span_days < 30:
        events_per_year = None
        events_per_year_note = f"資料期間僅 {date_span_days} 天，過短無法可靠估計年化事件數"
    else:
        events_per_year = round(total_events / (date_span_days / 365.25), 1)
        events_per_year_note = None

    per_ticker_counts = df.groupby("ticker").size().sort_values(ascending=False)
    volume_values = df["volume_confirmed__parsed"]
    vol_confirmed_count = int((volume_values == True).sum())  # noqa: E712
    vol_not_confirmed_count = int((volume_values == False).sum())  # noqa: E712
    vol_unknown_count = int(volume_values.isna().sum())
    vol_known_count = vol_confirmed_count + vol_not_confirmed_count
    vol_confirmed_pct = round(vol_confirmed_count / vol_known_count * 100, 1) if vol_known_count else None

    top10 = per_ticker_counts.head(10)
    top10_share_pct = round(top10.sum() / total_events * 100, 1)
    shares = per_ticker_counts / total_events
    hhi = round(float((shares ** 2).sum()) * 10000, 1)

    if total_events < PILOT_STOP_EVENTS:
        verdict = (f"STOP（事件總數 {total_events} < {PILOT_STOP_EVENTS}，統計力不足，"
                   "不建議投入 Phase B 的 Event Study，除非先擴大 universe 或延長資料期間）")
    elif total_events < PILOT_GO_EVENTS:
        verdict = (f"CAUTION（事件總數 {total_events} 介於 {PILOT_STOP_EVENTS}~"
                   f"{PILOT_GO_EVENTS} 之間，可以做 Phase B，但結果只能當初步觀察，"
                   "不宜下確定性結論）")
    else:
        verdict = f"GO（事件總數 {total_events} >= {PILOT_GO_EVENTS}，可以進入 Phase B）"

    concentration_warning = None
    if top10_share_pct >= 50:
        concentration_warning = (f"⚠️ 前10檔股票占 {top10_share_pct}% 的事件數，"
                                 "研究結果可能集中於少數股票，不宜直接外推至全市場。")

    monthly_counts = df["event_date"].dt.to_period("M").astype(str).value_counts().sort_index()
    monthly_distribution = {str(k): int(v) for k, v in monthly_counts.items()}
    top_month_share_pct = round(float(monthly_counts.max()) / total_events * 100, 1)
    temporal_concentration_warning = None
    if top_month_share_pct >= 30:
        temporal_concentration_warning = (f"⚠️ 單一月份占 {top_month_share_pct}% 的事件，"
                                          "可能高度反映特定行情區間。")

    liquidity_breakdown = None
    low_liquidity_pct = None
    if "liquidity_level_at_event" in df.columns:
        liquidity_breakdown = {str(k): int(v) for k, v in
                               df["liquidity_level_at_event"].fillna("未知").value_counts().items()}
        low_count = int(df["liquidity_level_at_event"].astype(str).str.contains(
            "極低流動性|流動性偏低", na=False, regex=True).sum())
        low_liquidity_pct = round(low_count / total_events * 100, 1)

    etf_event_count = etf_event_pct = etf_known_count = etf_unknown_count = None
    if "is_etf__parsed" in df.columns:
        etf_values = df["is_etf__parsed"]
        etf_true_count = int((etf_values == True).sum())  # noqa: E712
        etf_false_count = int((etf_values == False).sum())  # noqa: E712
        etf_known_count = etf_true_count + etf_false_count
        etf_unknown_count = int(etf_values.isna().sum())
        etf_event_count = etf_true_count if etf_known_count else None
        etf_event_pct = round(etf_true_count / etf_known_count * 100, 1) if etf_known_count else None
        if etf_unknown_count:
            quality_warnings.append(f"{etf_unknown_count} 筆事件的 ETF 身分未知，不能視為非 ETF")

    repeat_event_pct = None
    if "event_seq_for_ticker" in df.columns:
        seq = pd.to_numeric(df["event_seq_for_ticker"], errors="coerce")
        valid_seq = seq.notna()
        repeat_event_pct = round(float((seq[valid_seq] > 1).sum()) / int(valid_seq.sum()) * 100, 1) if valid_seq.any() else None

    limit_up_event_count = limit_up_event_pct = limit_up_known_count = limit_up_unknown_count = None
    if "is_limit_up_day__parsed" in df.columns:
        limit_values = df["is_limit_up_day__parsed"]
        limit_up_event_count = int((limit_values == True).sum())  # noqa: E712
        false_count = int((limit_values == False).sum())  # noqa: E712
        limit_up_known_count = limit_up_event_count + false_count
        limit_up_unknown_count = int(limit_values.isna().sum())
        limit_up_event_pct = round(limit_up_event_count / limit_up_known_count * 100, 1) if limit_up_known_count else None

    if vol_unknown_count:
        quality_warnings.append(f"{vol_unknown_count} 筆事件缺少可判讀的量能確認值")
    if duplicate_event_rows:
        # already included above; retain in a unified list
        pass
    summary = {
        "status": "ok",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_csv": os.path.basename(path),
        "total_events": total_events,
        "total_events_raw": total_events_raw,
        "duplicate_event_rows": duplicate_event_rows,
        "invalid_ticker_count": int(invalid_ticker_mask.sum()),
        "invalid_event_date_count": invalid_event_date_count,
        "date_range": [df["event_date"].min().strftime("%Y-%m-%d"), df["event_date"].max().strftime("%Y-%m-%d")],
        "events_per_year": events_per_year,
        "events_per_year_note": events_per_year_note,
        "distinct_tickers_with_events": int(df["ticker"].nunique()),
        "events_per_ticker_median": float(per_ticker_counts.median()),
        "events_per_ticker_p25": float(per_ticker_counts.quantile(0.25)),
        "events_per_ticker_p75": float(per_ticker_counts.quantile(0.75)),
        "volume_confirmed_count": vol_confirmed_count,
        "volume_not_confirmed_count": vol_not_confirmed_count,
        "volume_unknown_count": vol_unknown_count,
        "volume_confirmed_pct": vol_confirmed_pct,
        "top10_tickers": {str(k): int(v) for k, v in top10.items()},
        "top10_share_pct": top10_share_pct,
        "hhi": hhi,
        "concentration_warning": concentration_warning,
        "monthly_distribution": monthly_distribution,
        "top_month_share_pct": top_month_share_pct,
        "temporal_concentration_warning": temporal_concentration_warning,
        "liquidity_breakdown": liquidity_breakdown,
        "low_liquidity_pct": low_liquidity_pct,
        "etf_event_count": etf_event_count,
        "etf_event_pct": etf_event_pct,
        "etf_known_count": etf_known_count,
        "etf_unknown_count": etf_unknown_count,
        "repeat_event_pct": repeat_event_pct,
        "limit_up_event_count": limit_up_event_count,
        "limit_up_event_pct": limit_up_event_pct,
        "limit_up_known_count": limit_up_known_count,
        "limit_up_unknown_count": limit_up_unknown_count,
        "quality_warnings": quality_warnings,
        "stop_rule_verdict": verdict,
    }
    return finish(summary)


def _save_summary(summary: dict, output_path: str = None):
    path = output_path or SUMMARY_JSON
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2, default=str)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def print_summary(summary: dict):
    print("\n" + "=" * 60)
    print("Breakout Event Inventory — Phase A Summary")
    print("=" * 60)
    if summary.get("status") != "ok":
        print(f"狀態: {summary.get('status')}")
        print(f"Stop Rule 判定: {summary.get('stop_rule_verdict')}")
        print("=" * 60 + "\n")
        return

    print(f"事件總數: {summary['total_events']}")
    print(f"資料期間: {summary['date_range'][0]} ~ {summary['date_range'][1]}")
    print(f"每年平均事件數: {summary['events_per_year'] if summary['events_per_year'] is not None else 'N/A'}")
    if summary.get("events_per_year_note"):
        print(f"  ⚠️ {summary['events_per_year_note']}")
    print(f"有事件的股票數: {summary['distinct_tickers_with_events']}")
    print(f"每檔股票事件數（中位數 / P25 / P75）: "
          f"{summary['events_per_ticker_median']} / {summary['events_per_ticker_p25']} / {summary['events_per_ticker_p75']}")
    print(f"有量確認: {summary['volume_confirmed_count']} 筆 "
          f"({summary['volume_confirmed_pct']}%)，無量確認: {summary['volume_not_confirmed_count']} 筆，"
          f"無法判斷: {summary['volume_unknown_count']} 筆")
    print(f"前10檔股票事件數: {summary['top10_tickers']}")
    print(f"前10檔集中度: {summary['top10_share_pct']}%，HHI: {summary['hhi']}")
    if summary.get("concentration_warning"):
        print(summary["concentration_warning"])

    print(f"\n單月最高占比: {summary['top_month_share_pct']}%")
    if summary.get("temporal_concentration_warning"):
        print(summary["temporal_concentration_warning"])

    if summary.get("liquidity_breakdown") is not None:
        print(f"\n流動性分布: {summary['liquidity_breakdown']}")
        print(f"低流動性事件占比(🔴極低+🟡偏低): {summary['low_liquidity_pct']}%")
    else:
        print("\n流動性分布: N/A（liquidity_level_at_event 欄位缺失，可能是舊版事件檔案）")

    if summary.get("etf_known_count"):
        print(f"ETF 事件數: {summary['etf_event_count']} / 已知身分事件 {summary['etf_known_count']} "
              f"({summary['etf_event_pct']}%)；身分未知 {summary.get('etf_unknown_count', 0)} 筆")
    else:
        print(f"ETF 身分：N/A（{summary.get('etf_unknown_count', 0)} 筆事件身分未知；" 
              "stock_directory 尚未建立或無法匹配，不能把未知當成非 ETF）")

    if summary.get("repeat_event_pct") is not None:
        print(f"重複突破(同股票第2次以上)占比: {summary['repeat_event_pct']}%")

    if summary.get("limit_up_event_pct") is not None:
        print(f"漲停突破占比: {summary['limit_up_event_count']} 筆 ({summary['limit_up_event_pct']}%)"
              f"（這些事件當天很可能無法實際成交進場，Phase B 需另外處理）")

    print(f"\nStop Rule 判定: {summary['stop_rule_verdict']}")
    print("=" * 60 + "\n")


# ==========================================
# CLI
# ==========================================

def main():
    parser = argparse.ArgumentParser(description="Breakout Event Inventory (Phase A)")
    parser.add_argument("--universe", choices=["watchlist", "full"], default="watchlist",
                         help="watchlist=現成觀察名單(快)，full=全市場(需先跑過"
                              " StockDirectoryEngine.refresh_all())")
    parser.add_argument("--limit", type=int, default=None, help="限制處理股票數（測試用）")
    parser.add_argument("--no-resume", action="store_true", help="忽略既有 checkpoint，重新處理清單中的股票（不刪除其他股票事件）")
    parser.add_argument("--reset-output", action="store_true", help="清除既有事件 CSV/checkpoint/errors 後重建；此操作不可復原")
    parser.add_argument("--sleep", type=float, default=0.3, help="每檔股票之間的休息秒數，避免打太快")
    args = parser.parse_args()

    if args.reset_output:
        for output_path in (EVENTS_CSV, CHECKPOINT_JSON, ERRORS_CSV):
            if os.path.exists(output_path):
                os.remove(output_path)
        logger.warning("已依 --reset-output 清除事件 CSV、checkpoint 與錯誤紀錄")

    try:
        summary = run_inventory(
            scope=args.universe,
            limit=args.limit,
            resume=not args.no_resume,
            sleep_sec=args.sleep,
        )
    except (RuntimeError, ValueError) as exc:
        parser.exit(2, f"錯誤：{exc}\n")
    print_summary(summary)


if __name__ == "__main__":
    main()
