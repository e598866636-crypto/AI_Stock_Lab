# -*- coding: utf-8 -*-
"""TQAI 程式自動更新（v2.9.55）：開啟程式時自動判斷是否需要同步資料。

設計原則：
- 純決策邏輯與 UI 分離，可單元測試；本模組不發網路請求、不寫資料庫。
- 台股收盤 13:30（Asia/Taipei）：收盤後當日日 K 視為完成、應納入；
  收盤前只要求到前一個交易日，不把盤中未完成 K 當收盤。
  （舊版以 17:30 為門檻，導致 16:02 排程同步把當日收盤列全數排除，
  資料日永遠落後一天——v2.9.55 修正。）
- 假日依 engines/market_calendar.py 台股假日曆（2026/2027 證交所公告）
  跳過；臨時休市（颱風）無法預寫，抓不到新列屬正常，面板標示不編造。
  （v2.9.62 前無假日曆，12/28 開啟誤判應有 12/25 行憲紀念日資料。）
- 自動同步有界：快取 < 850 檔時輪替補齊（每輪 300 檔、最多 3 輪）；
  僅資料落後時跑 1 輪（同步引擎本身優先挑落後/缺漏股）。
  同一 session 只自動觸發一次（session_state guard），避免 Streamlit
  rerun 無限重跑；手動按鈕永遠保留。
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, Optional

try:
    from zoneinfo import ZoneInfo
    TAIPEI_TZ = ZoneInfo("Asia/Taipei")
except Exception:  # pragma: no cover
    TAIPEI_TZ = None

LOGIC_VERSION = 109  # v2.10.9 深度恢復加速：每輪450檔/最多4輪＋進度預估
MARKET_CLOSE = time(13, 30)          # 台股收盤（Asia/Taipei）
DATA_READY_TIME = time(15, 0)        # 官方收盤資料公布寬限：13:30-15:00 官方日K/榜單未齊，不判全市場落後
CACHE_TARGET_TICKERS = 850           # 全市場榜可用門檻（深度覆蓋檔數）
DEEP_BARS_MIN = 120                  # 榜單納入門檻（K線根數）
ROUND_TICKERS = 450                  # v2.10.9 每輪同步上限（批次並行下載後提高）
MAX_AUTO_ROUNDS = 4                  # v2.10.9 自動輪替上限，達標/無成長即停


def taipei_now(now: Optional[datetime] = None) -> datetime:
    """回傳 Asia/Taipei 當地 naive datetime（與既有引擎 _now 一致）。"""
    if now is None or not isinstance(now, datetime):
        # 防禦：雲端熱重載舊模組/舊呼叫端可能把 int（落後檔數）誤傳為 now，
        # 不得因 .tzinfo 崩潰讓自動更新整段失效；視為未指定時間。
        return datetime.now(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else datetime.now()
    if now.tzinfo is not None:
        return now.astimezone(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else now.replace(tzinfo=None)
    return now


from engines.market_calendar import (is_trading_day, latest_trading_day_on_or_before,
                                     next_trading_day, prev_trading_day)


def expected_latest_trading_day(now: Optional[datetime] = None) -> date:
    """目前時點資料庫最晚應有的日 K 日期。

    - 交易日 15:00 後（含）：今天（官方收盤資料應已公布，當日列應納入）。
    - 交易日 15:00 前（含 13:30 收盤後公布寬限期）：前一個交易日；
      寬限期內官方日K未齊屬正常，不把全市場判落後。
    - 週末/假日：最近一個交易日（假日曆跳過休市日）。
    """
    local = taipei_now(now)
    today = local.date()
    if is_trading_day(today) and local.time() >= DATA_READY_TIME:
        return today
    if is_trading_day(today):
        return prev_trading_day(today)
    # 週末/假日：最近一個交易日
    return latest_trading_day_on_or_before(today)


def next_expected_update(now: Optional[datetime] = None) -> datetime:
    """下一個預期自動更新時點：下一個交易日 15:00 後（官方公布後首次開啟）。"""
    local = taipei_now(now)
    candidate = datetime.combine(local.date(), DATA_READY_TIME)
    if local < candidate and is_trading_day(local.date()):
        return candidate
    return datetime.combine(next_trading_day(local.date()), DATA_READY_TIME)


def publication_pending(now: Optional[datetime] = None) -> bool:
    """交易日 13:30-15:00：已收盤但官方收盤資料公布寬限期。"""
    local = taipei_now(now)
    return (is_trading_day(local.date())
            and MARKET_CLOSE <= local.time() < DATA_READY_TIME)


def _parse_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


STALE_RETRY_HOURS = 6  # 快取已足但來源落後（假日等）時，跨 session 最多 6 小時自動重試一次


def auto_update_decision(cached_tickers: Any, latest_data_date: Any,
                         now: Optional[datetime] = None,
                         already_attempted: bool = False,
                         last_attempt_at: Any = None,
                         lagging_count: Any = 0,
                         deep_tickers: Any = None) -> Dict[str, Any]:
    # v2.9.93：lagging_count 改關鍵字參數。v2.9.90 把它插在 now 之前，
    # 雲端熱重載沿用舊模組時 app 傳的落後檔數（int）被舊簽名當 now，
    # taipei_now 存取 int.tzinfo 崩潰、自動更新未執行、榜單停在舊日。
    """判斷開啟程式時是否自動同步、跑幾輪。

    回傳 dict：should_run, rounds, reasons（中文）, expected_date,
    cache_gap（距 850 門檻差幾檔）, stale（資料是否落後）。
    already_attempted=True（本 session 已自動跑過）時不重跑，避免 rerun 迴圈。
    """
    local = taipei_now(now)
    expected = expected_latest_trading_day(local)
    try:
        cached = max(0, int(cached_tickers or 0))
    except (TypeError, ValueError):
        cached = 0
    latest = _parse_date(latest_data_date)
    # v2.10.8：覆蓋以深度（K線>=120根、榜單可納入）計。官方收盤表
    # 補K一檔一列會把 distinct 檔數灌到 2,000+，舊口徑誤判達標停
    # 輪替，榜單母體卻為 0。deep 未提供時退回舊口徑（相容舊呼叫）。
    try:
        deep = None if deep_tickers is None else max(0, int(deep_tickers))
    except (TypeError, ValueError):
        deep = None
    coverage = cached if deep is None else deep
    cache_gap = max(0, CACHE_TARGET_TICKERS - coverage)
    try: lagging = max(0, int(lagging_count or 0))
    except (TypeError, ValueError): lagging = 0
    stale = latest is None or latest < expected or lagging > 0
    reasons = []
    if cache_gap > 0:
        if deep is not None and cached > deep:
            reasons.append(f"深度覆蓋（K線≥{DEEP_BARS_MIN}根）僅 {deep} 檔"
                           f"（快取共 {cached} 檔，淺層 {cached - deep} 檔），"
                           f"低於全市場門檻 {CACHE_TARGET_TICKERS} 檔，續補歷史K線")
        else:
            reasons.append(f"快取僅 {cached} 檔，低於全市場門檻 {CACHE_TARGET_TICKERS} 檔")
    if latest is None:
        reasons.append("尚無行情資料日期")
    elif stale:
        reasons.append(f"資料日期 {latest.isoformat()} 落後應有日期 {expected.isoformat()}")
    if lagging:
        reasons.append(f"{lagging} 檔最新日K落後應有收盤日 {expected.isoformat()}，優先補同步落後檔")
    if publication_pending(local) and not stale and cache_gap == 0:
        reasons.append("今日已收盤，官方收盤資料公布寬限期（至 15:00），"
                       "應有收盤日暫以前一交易日計，不判全市場落後")
    # 跨 session 節流：快取已達門檻、只是資料落後（可能假日或來源未更新）時，
    # 6 小時內已自動嘗試過就不再重跑；快取不足（重啟歸零）不受節流限制。
    throttled = False
    if cache_gap == 0 and stale and lagging == 0 and last_attempt_at is not None:  # v2.9.93 落後檔>0不節流
        try:
            last_dt = (last_attempt_at if isinstance(last_attempt_at, datetime)
                       else datetime.fromisoformat(str(last_attempt_at)))
            last_dt = taipei_now(last_dt)
            if (local - last_dt).total_seconds() < STALE_RETRY_HOURS * 3600:
                throttled = True
                reasons.append(f"{STALE_RETRY_HOURS} 小時內已自動嘗試同步，來源可能尚未更新或為假日，暫不重跑")
        except (TypeError, ValueError):
            pass
    need = (cache_gap > 0 or stale or lagging > 0) and not throttled
    if cache_gap > 0:
        # v2.10.9：深度缺口大時規劃滿 4 輪×450 檔，單次互動容量
        # 1,800 檔足以由雲端重啟（深度≈66）一次補到 850 門檻；
        # app 達標/無成長即提前停止，不浪費。快取不足不受節流限制。
        rounds = MAX_AUTO_ROUNDS
    elif stale:
        rounds = min(MAX_AUTO_ROUNDS, max(1, -(-lagging // ROUND_TICKERS)))
    else:
        rounds = 0
    should_run = need and not already_attempted
    return {
        "should_run": should_run,
        "need": need,
        "rounds": rounds if should_run else 0,
        "planned_rounds": rounds,
        "reasons": reasons,
        "expected_date": expected.isoformat(),
        "latest_data_date": latest.isoformat() if latest else None,
        "cached_tickers": cached,
        "deep_tickers": deep,
        "cache_gap": cache_gap,
        "stale": stale, "lagging_count": lagging,
        "already_attempted": bool(already_attempted),
        "throttled": throttled,
        "next_expected_update": next_expected_update(local).isoformat(timespec="minutes"),
        "checked_at": local.isoformat(timespec="seconds"),
        "publication_pending": publication_pending(local),
        # v2.10.9 進度預估：以每輪 450 檔、85% 成功加深率估算
        # 尚需輪數（估計值，實際以每輪深度覆蓋變化為準）。
        "round_tickers": ROUND_TICKERS,
        "estimated_rounds_to_target": (
            0 if cache_gap == 0 else
            max(1, -(-cache_gap // max(1, int(ROUND_TICKERS * 0.85))))),
        "deep_target": CACHE_TARGET_TICKERS,
    }


def _is_etf_code(code, directory_is_etf) -> bool:
    r"""ETF 判定（落後分類用）：名錄 is_etf 已知（0/1）以名錄為準；
    缺值/未知時以台股 ETF 代碼慣例 ^00\d{2,4}[A-Za-z]{0,2}$ 補判
    （與趨勢榜 scan_cached_strength 同一 fallback，含槓桿/反向/債券
    ETF 如 00631L、00679B）。未知不當非 ETF 直接放行觸發，也不把
    官方已標普通股的 00 代碼誤排。"""
    import re
    if directory_is_etf is not None:
        text = str(directory_is_etf).strip().lower()
        if text in ("1", "1.0", "true", "yes"):
            return True
        if text in ("0", "0.0", "false", "no"):
            return False
    return bool(re.match(r"^00\d{2,4}[A-Za-z]{0,2}$", str(code).strip().upper()))


def classify_lagging(db_path, expected_date) -> dict:
    """落後檔分類（v2.9.94 名錄排除、v2.9.95 ETF 分列）。

    - actionable（可補同步、觸發自動更新）：名錄內普通股落後，加上
      曾有行情但現為 0 列者（唯一 K 棒被隔離/清除，sync_metadata
      row_count=0 留痕；只看現存列會誤判不落後而永遠不補）。
    - etf_lagging：ETF（含槓桿/反向/債券）落後另列明示，不計入
      actionable、不觸發自動更新——趨勢榜本就排除 ETF，為 ETF 落後
      反覆重同步只灌水落後數；快取完整性仍由快取檔數/同步頁呈現，
      手動同步與輪替仍會補 ETF，不刪除其行情。
    - excluded_not_in_directory：不在官方名錄（下市/舊代碼殘留）不
      觸發、明示排除。名錄為空時不排除任何普通股（不以缺名錄掩蓋
      落後），ETF 仍依代碼慣例分列。停牌/無成交仍屬 actionable 明示。
    """
    import sqlite3
    expected = str(expected_date)[:10]
    conn = sqlite3.connect(db_path)
    try:
        lagging = [str(t) for t, d in conn.execute(
            "SELECT ticker, MAX(date) FROM stock_prices GROUP BY ticker")
            if t is not None and not str(t).startswith("^")
            and str(d)[:10] < expected]
        # 曾同步但現 0 列（唯一列被隔離等）：不在 stock_prices 群組中，
        # 以 sync_metadata row_count=0 留痕列回落後候選。
        try:
            emptied = [str(t) for (t,) in conn.execute(
                "SELECT ticker FROM sync_metadata WHERE COALESCE(row_count, -1) = 0")
                if t is not None and str(t).strip()
                and not str(t).startswith("^")]
        except sqlite3.Error:
            emptied = []
        directory = {}
        try:
            dir_cols = {r[1] for r in conn.execute(
                "PRAGMA table_info(stock_directory)")}
            if "code" in dir_cols:
                etf_expr = "is_etf" if "is_etf" in dir_cols else "NULL"
                for code, is_etf in conn.execute(
                        f"SELECT code, {etf_expr} FROM stock_directory"):
                    if code is None:
                        continue
                    key = str(code)
                    # 同代碼多市場列：任一列官方標 ETF 即視為 ETF，
                    # 已知值優先於缺值。
                    if key not in directory or (
                            directory[key] is None and is_etf is not None):
                        directory[key] = is_etf
                    elif str(is_etf).strip() in ("1", "1.0", "True", "true"):
                        directory[key] = is_etf
        except sqlite3.Error:
            directory = {}
    finally:
        conn.close()
    no_trade = set()
    try:
        _c2 = sqlite3.connect(db_path)
        try:
            no_trade = {str(r[0]) for r in _c2.execute(
                "SELECT ticker FROM official_no_trade WHERE date=?",
                (expected,))}
        finally:
            _c2.close()
    except sqlite3.Error:
        no_trade = set()
    candidates = sorted(set(lagging) | set(emptied))
    actionable, etf_lagging, excluded, no_trade_lagging = [], [], [], []
    for ticker in candidates:
        if ticker in no_trade:
            no_trade_lagging.append(ticker)
            continue
        if _is_etf_code(ticker, directory.get(ticker)):
            etf_lagging.append(ticker)
        elif directory and ticker not in directory:
            excluded.append(ticker)
        else:
            actionable.append(ticker)
    return {"actionable": actionable, "actionable_count": len(actionable),
            "etf_lagging": etf_lagging, "etf_lagging_count": len(etf_lagging),
            "excluded_not_in_directory": excluded,
            "excluded_count": len(excluded),
            "excluded_not_in_directory_count": len(excluded),
            "emptied_tickers": sorted(set(emptied) & set(candidates)),
            "no_trade_lagging": no_trade_lagging,
            "no_trade_lagging_count": len(no_trade_lagging),
            "lagging_total_count": len(candidates),
            "expected_date": expected}
