# -*- coding: utf-8 -*-
"""官方收盤表補齊當日K（v2.9.93）：只補缺日、不覆寫既有列；
OHLC 不齊不寫（不以收盤冒充開高低）。"""
import sqlite3
from engines.config import DEFAULT_DB_PATH

def backfill_official_bars(rows, bar_date, db_path=None):
    db_path = db_path or DEFAULT_DB_PATH
    written = skipped = 0
    with sqlite3.connect(db_path) as conn:
        for r in rows or []:
            o,h,l,c = r.get("open"),r.get("high"),r.get("low"),r.get("close")
            if None in (o,h,l,c) or not (l<=min(o,c)<=max(o,c)<=h) or l<=0:
                skipped+=1; continue
            cur=conn.execute(
              "INSERT OR IGNORE INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,0)",
              (str(r["code"]),str(bar_date)[:10],o,h,l,c,r.get("volume") or 0))
            written+=cur.rowcount; skipped+= 0 if cur.rowcount else 1
            if written and written % 200 == 0:
                conn.commit()  # 分批落庫：中途逾時不整批回滾
    return {"written":written,"skipped":skipped,"date":str(bar_date)[:10]}

LOGIC_VERSION = 103  # v2.10.3 TPEx逾時重試/分批寫入

def fetch_and_backfill_official(day, db_path=None, session=None):
    """v2.9.93：自動更新實際串接——抓 TWSE/TPEx 官方收盤表（OHLCV）
    補齊應有收盤日缺K。只補缺日不覆寫；任一市場失敗分列 missing，
    不冒充全市場完成。day: date 或 ISO 字串。"""
    from datetime import date as _date
    if isinstance(day, str):
        day = _date.fromisoformat(day[:10])
    from engines.dashboard_overview import (HEADERS, TPEX_DAILY_CLOSE_URL,
        TWSE_MI_INDEX_URL, parse_tpex_daily_rows, parse_twse_daily_rows)
    import requests as _rq
    sess = session or _rq
    jobs = (("上市", TWSE_MI_INDEX_URL,
             {"date": day.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"},
             parse_twse_daily_rows),
            ("上櫃", TPEX_DAILY_CLOSE_URL,
             {"date": day.strftime("%Y/%m/%d"), "type": "EW"},  # TPEx 帶 response=json 會 525
             parse_tpex_daily_rows))
    total_written = total_skipped = 0
    missing, dates = [], {}
    for market, url, params, parser in jobs:
        try:
            # v2.10.3：TPEx 逾時重試 3 次（20s/次、退避），避免單次
            # 逾時整市場寫入 0、落後檔不清零；上市維持單次。
            _attempts = 3 if market == "上櫃" else 1
            resp = None
            for _try in range(_attempts):
                try:
                    resp = sess.get(url, params=params, headers=HEADERS,
                                    timeout=20)
                    break
                except Exception:
                    if _try == _attempts - 1:
                        raise
                    import time as _time
                    _time.sleep(1 + _try)
            if getattr(resp, "raise_for_status", None):
                resp.raise_for_status()
            rows, meta = parser(resp.json(), day)
            dates[market] = meta["date"]
            if meta["date"] != day.isoformat():
                missing.append(f"{market}官方表日期 {meta['date']} 非應有收盤日 {day}，不補寫")
                continue
            res = backfill_official_bars(rows, meta["date"], db_path=db_path)
            total_written += res["written"]; total_skipped += res["skipped"]
        except Exception as exc:
            missing.append(f"{market}官方收盤表缺項（{type(exc).__name__}: {str(exc)[:100]}）")
    return {"written": total_written, "skipped": total_skipped,
            "date": day.isoformat(), "dates": dates, "missing_reasons": missing}


def replace_quarantined_with_official(db_path=None, session=None,
                                      max_dates=5):
    """v2.9.97：隔離列以官方收盤表自動替換。

    隔離列已移出 stock_prices，故官方表同日同檔列可由
    fetch_and_backfill_official 補入（只補缺、不覆寫既有有效列）；
    補入後以 mark_source_replaced_archives 驗證有效列存在才標記
    source_replaced。日期異常/代號空白的隔離列無法對應官方表，
    明示計數不推測。最多處理最近 max_dates 個日期，界定工作量。
    """
    import os
    import sqlite3
    db_path = db_path or DEFAULT_DB_PATH
    if not os.path.exists(db_path):
        return {"replaced": 0, "skipped": "db_missing"}
    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "data_quality_quarantine" not in tables:
            return {"replaced": 0, "skipped": "no_quarantine_table"}
        rows = conn.execute(
            "SELECT ticker, date FROM data_quality_quarantine "
            "WHERE source_table='stock_prices' "
            "AND restoration_state='awaiting_source_refresh'").fetchall()
    finally:
        conn.close()
    if not rows:
        return {"replaced": 0, "awaiting": 0}
    from datetime import date as _date
    by_date, unmatchable = {}, 0
    for ticker, d in rows:
        try:
            day = _date.fromisoformat(str(d)[:10])
        except (TypeError, ValueError):
            unmatchable += 1
            continue
        if not str(ticker or "").strip():
            unmatchable += 1
            continue
        by_date.setdefault(day, set()).add(str(ticker).strip())
    missing, written = [], 0
    for day in sorted(by_date, reverse=True)[:max_dates]:
        res = fetch_and_backfill_official(day, db_path=db_path,
                                          session=session)
        written += res.get("written", 0)
        missing.extend(res.get("missing_reasons") or [])
    replaced = 0
    tickers = sorted({t for ts in by_date.values() for t in ts})
    if tickers:
        from engines.data_maintenance_engine import DataMaintenanceEngine
        replaced = DataMaintenanceEngine.mark_source_replaced_archives(
            db_path=db_path, tickers=tickers).get(
                "source_replaced_archives", 0)
    return {"replaced": replaced, "awaiting": len(rows),
            "unmatchable": unmatchable, "written": written,
            "dates_tried": [d.isoformat() for d in
                            sorted(by_date, reverse=True)[:max_dates]],
            "missing_reasons": missing}
