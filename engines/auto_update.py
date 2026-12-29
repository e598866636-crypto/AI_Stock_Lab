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

LOGIC_VERSION = 94
MARKET_CLOSE = time(13, 30)          # 台股收盤（Asia/Taipei）
CACHE_TARGET_TICKERS = 850           # 全市場榜可用門檻
ROUND_TICKERS = 300                  # 每輪同步上限（既有引擎預設）
MAX_AUTO_ROUNDS = 3                  # 自動輪替上限，避免開啟程式卡死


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

    - 交易日 13:30 後（含）：今天（已收盤，當日列應納入）。
    - 交易日 13:30 前：前一個交易日（今日 K 未完成，不要求）。
    - 週末/假日：最近一個交易日（假日曆跳過休市日）。
    """
    local = taipei_now(now)
    today = local.date()
    if is_trading_day(today) and local.time() >= MARKET_CLOSE:
        return today
    if is_trading_day(today):
        return prev_trading_day(today)
    # 週末/假日：最近一個交易日
    return latest_trading_day_on_or_before(today)


def next_expected_update(now: Optional[datetime] = None) -> datetime:
    """下一個預期自動更新時點：下一個交易日 13:30 後（收盤後首次開啟）。"""
    local = taipei_now(now)
    candidate = datetime.combine(local.date(), MARKET_CLOSE)
    if local < candidate and is_trading_day(local.date()):
        return candidate
    return datetime.combine(next_trading_day(local.date()), MARKET_CLOSE)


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
                         lagging_count: Any = 0) -> Dict[str, Any]:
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
    cache_gap = max(0, CACHE_TARGET_TICKERS - cached)
    try: lagging = max(0, int(lagging_count or 0))
    except (TypeError, ValueError): lagging = 0
    stale = latest is None or latest < expected or lagging > 0
    reasons = []
    if cache_gap > 0:
        reasons.append(f"快取僅 {cached} 檔，低於全市場門檻 {CACHE_TARGET_TICKERS} 檔")
    if latest is None:
        reasons.append("尚無行情資料日期")
    elif stale:
        reasons.append(f"資料日期 {latest.isoformat()} 落後應有日期 {expected.isoformat()}")
    if lagging:
        reasons.append(f"{lagging} 檔最新日K落後應有收盤日 {expected.isoformat()}，優先補同步落後檔")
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
    need = (bool(reasons) or lagging > 0) and not throttled
    if cache_gap > 0:
        # v2.9.62：快取不足一律規劃滿 3 輪（每輪實際新增常 <300 檔，
        # 以 gap/300 估輪數會停在 298 檔之類未達標狀態）；app 達標即
        # 提前停止，不浪費。快取不足不受跨 session 節流限制（見上）。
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
        "cache_gap": cache_gap,
        "stale": stale, "lagging_count": lagging,
        "already_attempted": bool(already_attempted),
        "throttled": throttled,
        "next_expected_update": next_expected_update(local).isoformat(timespec="minutes"),
        "checked_at": local.isoformat(timespec="seconds"),
    }


def classify_lagging(db_path, expected_date) -> dict:
    """落後檔分類（v2.9.94）：名錄內落後=可補同步（actionable）；
    不在官方名錄者（下市/舊代碼殘留）不計入自動更新觸發、明示排除，
    避免永遠補不齊的殘留代碼讓落後檔數卡住不清零。名錄為空時不排除
    任何檔（不以缺名錄掩蓋落後）。停牌/無成交仍屬 actionable 明示。"""
    import sqlite3
    expected = str(expected_date)[:10]
    conn = sqlite3.connect(db_path)
    try:
        lagging = [str(t) for t, d in conn.execute(
            "SELECT ticker, MAX(date) FROM stock_prices GROUP BY ticker")
            if not str(t).startswith("^") and str(d)[:10] < expected]
        try:
            directory = {str(r[0]) for r in conn.execute(
                "SELECT DISTINCT code FROM stock_directory")}
        except sqlite3.Error:
            directory = set()
    finally:
        conn.close()
    if not directory:
        return {"actionable": sorted(lagging), "excluded_not_in_directory": [],
                "actionable_count": len(lagging), "excluded_count": 0,
                "expected_date": expected}
    actionable = sorted(t for t in lagging if t in directory)
    excluded = sorted(t for t in lagging if t not in directory)
    return {"actionable": actionable, "excluded_not_in_directory": excluded,
            "actionable_count": len(actionable), "excluded_count": len(excluded),
            "expected_date": expected}
