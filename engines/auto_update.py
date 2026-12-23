# -*- coding: utf-8 -*-
"""TQAI 程式自動更新（v2.9.55）：開啟程式時自動判斷是否需要同步資料。

設計原則：
- 純決策邏輯與 UI 分離，可單元測試；本模組不發網路請求、不寫資料庫。
- 台股收盤 13:30（Asia/Taipei）：收盤後當日日 K 視為完成、應納入；
  收盤前只要求到前一個交易日，不把盤中未完成 K 當收盤。
  （舊版以 17:30 為門檻，導致 16:02 排程同步把當日收盤列全數排除，
  資料日永遠落後一天——v2.9.55 修正。）
- 假日（國定假日/颱風）無法由星期推算：expected 日期是「最晚應有」上限，
  假日時同步抓不到新列屬正常，狀態面板會標示，不編造。
- 自動同步有界：快取 < 850 檔時輪替補齊（每輪 300 檔、最多 3 輪）；
  僅資料落後時跑 1 輪（同步引擎本身優先挑落後/缺漏股）。
  同一 session 只自動觸發一次（session_state guard），避免 Streamlit
  rerun 無限重跑；手動按鈕永遠保留。
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Optional

try:
    from zoneinfo import ZoneInfo
    TAIPEI_TZ = ZoneInfo("Asia/Taipei")
except Exception:  # pragma: no cover
    TAIPEI_TZ = None

MARKET_CLOSE = time(13, 30)          # 台股收盤（Asia/Taipei）
CACHE_TARGET_TICKERS = 850           # 全市場榜可用門檻
ROUND_TICKERS = 300                  # 每輪同步上限（既有引擎預設）
MAX_AUTO_ROUNDS = 3                  # 自動輪替上限，避免開啟程式卡死


def taipei_now(now: Optional[datetime] = None) -> datetime:
    """回傳 Asia/Taipei 當地 naive datetime（與既有引擎 _now 一致）。"""
    if now is None:
        return datetime.now(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else datetime.now()
    if now.tzinfo is not None:
        return now.astimezone(TAIPEI_TZ).replace(tzinfo=None) if TAIPEI_TZ else now.replace(tzinfo=None)
    return now


def _prev_weekday(d: date) -> date:
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def expected_latest_trading_day(now: Optional[datetime] = None) -> date:
    """目前時點資料庫最晚應有的日 K 日期。

    - 工作日 13:30 後（含）：今天（已收盤，當日列應納入）。
    - 工作日 13:30 前：前一個工作日（今日 K 未完成，不要求）。
    - 週末：上週五。
    國定假日無法由星期推算，此為上限；假日當天抓不到新列屬正常。
    """
    local = taipei_now(now)
    today = local.date()
    if today.weekday() < 5 and local.time() >= MARKET_CLOSE:
        return today
    if today.weekday() < 5:
        return _prev_weekday(today)
    # 週末往回找週五
    d = today
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def next_expected_update(now: Optional[datetime] = None) -> datetime:
    """下一個預期自動更新時點：下一個工作日 13:30 後（收盤後首次開啟）。"""
    local = taipei_now(now)
    candidate = datetime.combine(local.date(), MARKET_CLOSE)
    if local < candidate and local.weekday() < 5:
        return candidate
    d = local.date() + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return datetime.combine(d, MARKET_CLOSE)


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
                         last_attempt_at: Any = None) -> Dict[str, Any]:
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
    stale = latest is None or latest < expected
    reasons = []
    if cache_gap > 0:
        reasons.append(f"快取僅 {cached} 檔，低於全市場門檻 {CACHE_TARGET_TICKERS} 檔")
    if latest is None:
        reasons.append("尚無行情資料日期")
    elif stale:
        reasons.append(f"資料日期 {latest.isoformat()} 落後應有日期 {expected.isoformat()}")
    # 跨 session 節流：快取已達門檻、只是資料落後（可能假日或來源未更新）時，
    # 6 小時內已自動嘗試過就不再重跑；快取不足（重啟歸零）不受節流限制。
    throttled = False
    if cache_gap == 0 and stale and last_attempt_at is not None:
        try:
            last_dt = (last_attempt_at if isinstance(last_attempt_at, datetime)
                       else datetime.fromisoformat(str(last_attempt_at)))
            last_dt = taipei_now(last_dt)
            if (local - last_dt).total_seconds() < STALE_RETRY_HOURS * 3600:
                throttled = True
                reasons.append(f"{STALE_RETRY_HOURS} 小時內已自動嘗試同步，來源可能尚未更新或為假日，暫不重跑")
        except (TypeError, ValueError):
            pass
    need = bool(reasons) and not throttled
    if cache_gap > 0:
        rounds = min(MAX_AUTO_ROUNDS, math.ceil(cache_gap / ROUND_TICKERS))
        if stale:
            rounds = min(MAX_AUTO_ROUNDS, max(rounds, 1))
    elif stale:
        rounds = 1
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
        "stale": stale,
        "already_attempted": bool(already_attempted),
        "throttled": throttled,
        "next_expected_update": next_expected_update(local).isoformat(timespec="minutes"),
        "checked_at": local.isoformat(timespec="seconds"),
    }
