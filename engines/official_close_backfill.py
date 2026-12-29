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

LOGIC_VERSION = 105  # v2.10.5 TPEx OpenAPI 替代來源＋失敗分類清單

TPEX_OPENAPI_DAILY_CLOSE_URL = (
    "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")


def _roc_or_iso_date(value):
    """TPEx OpenAPI Date 為民國 7 碼（1151229）或 ISO；轉 ISO 或 None。"""
    s = str(value or "").strip().replace("/", "").replace("-", "")
    if len(s) == 7 and s.isdigit():
        return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:7]}"
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def parse_tpex_openapi_daily_rows(payload, day):
    """TPEx OpenAPI 上櫃每日收盤（最新一期快照）→ 補K列。

    快照日期必須等於應有收盤日才回列，否則回空＋原因（不以
    前一日快照冒充當日）。OHLC 缺值列略過計數，不推測補值。
    """
    if not isinstance(payload, list) or not payload:
        return [], {"date": None, "rows": 0, "invalid": 0,
                    "reason": "TPEx OpenAPI 回空或格式異常"}
    dates = [d for d in (_roc_or_iso_date(r.get("Date"))
                         for r in payload if isinstance(r, dict)) if d]
    actual = max(set(dates), key=dates.count) if dates else None
    if actual != str(day)[:10]:
        return [], {"date": actual, "rows": 0, "invalid": 0,
                    "reason": f"TPEx OpenAPI 快照日期 {actual} 非應有收盤日 {day}"}
    def _num(v):
        try:
            return float(str(v).replace(",", ""))
        except (TypeError, ValueError):
            return None
    rows, invalid, invalid_codes = [], 0, []
    for r in payload:
        if not isinstance(r, dict):
            continue
        code = str(r.get("SecuritiesCompanyCode") or "").strip().upper()
        o, h, l, c = (_num(r.get("Open")), _num(r.get("High")),
                      _num(r.get("Low")), _num(r.get("Close")))
        if not code or None in (o, h, l, c):
            invalid += 1
            if code:
                invalid_codes.append(code)
            continue
        rows.append({"code": code, "open": o, "high": h, "low": l,
                     "close": c, "volume": _num(r.get("TradingShares")) or 0})
    return rows, {"date": actual, "rows": len(rows), "invalid": invalid,
                  "invalid_codes": invalid_codes, "reason": None}


def _record_official_no_trade(codes, day, db_path=None, reason="official_invalid_or_no_trade"):
    """官方表有列但 OHLC/收盤缺值（停牌/無成交）逐檔留痕，
    classify_lagging 對該日排除並分列，不反覆觸發補同步。"""
    codes = sorted({str(c).strip().upper() for c in codes or [] if str(c).strip()})
    if not codes:
        return 0
    with sqlite3.connect(db_path or DEFAULT_DB_PATH) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS official_no_trade "
                     "(ticker TEXT, date TEXT, reason TEXT, "
                     "PRIMARY KEY(ticker,date))")
        conn.executemany(
            "INSERT OR REPLACE INTO official_no_trade VALUES(?,?,?)",
            [(c, str(day)[:10], reason) for c in codes])
    return len(codes)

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
    official_codes, invalid_codes = set(), set()
    fallback_used = []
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
            try:
                rows, meta = parser(resp.json(), day, include_all=True)
            except TypeError:
                rows, meta = parser(resp.json(), day)
            dates[market] = meta["date"]
            if meta["date"] != day.isoformat():
                raise ValueError(
                    f"官方表日期 {meta['date']} 非應有收盤日 {day}，不補寫")
            official_codes.update(str(r.get("code")) for r in rows)
            invalid_codes.update(meta.get("invalid_codes") or [])
            _record_official_no_trade(meta.get("invalid_codes"),
                                      meta["date"], db_path=db_path)
            res = backfill_official_bars(rows, meta["date"], db_path=db_path)
            total_written += res["written"]; total_skipped += res["skipped"]
        except Exception as exc:
            # v2.10.5：上櫃主來源 525/逾時/日期不符時，改抓 TPEx
            # OpenAPI 每日收盤快照替代（日期須等於應有收盤日）；
            # 替代也失敗才列缺項，兩來源失敗原因合併明示。
            if market == "上櫃":
                try:
                    _r2 = sess.get(TPEX_OPENAPI_DAILY_CLOSE_URL,
                                   headers=HEADERS, timeout=40)
                    if getattr(_r2, "raise_for_status", None):
                        _r2.raise_for_status()
                    _rows2, _meta2 = parse_tpex_openapi_daily_rows(
                        _r2.json(), day)
                    if _meta2["reason"]:
                        raise ValueError(_meta2["reason"])
                    dates[market] = _meta2["date"]
                    official_codes.update(str(r.get("code")) for r in _rows2)
                    invalid_codes.update(_meta2.get("invalid_codes") or [])
                    _record_official_no_trade(
                        _meta2.get("invalid_codes"), _meta2["date"],
                        db_path=db_path)
                    _res2 = backfill_official_bars(
                        _rows2, _meta2["date"], db_path=db_path)
                    total_written += _res2["written"]
                    total_skipped += _res2["skipped"] + _meta2["invalid"]
                    fallback_used.append(
                        f"上櫃主來源失敗（{type(exc).__name__}），"
                        f"已改用 TPEx OpenAPI 替代寫入 {_res2['written']} 列")
                    continue
                except Exception as exc2:
                    missing.append(
                        f"上櫃官方收盤表缺項（主來源 {type(exc).__name__}: "
                        f"{str(exc)[:80]}；OpenAPI 替代 "
                        f"{type(exc2).__name__}: {str(exc2)[:80]}）")
                    continue
            missing.append(f"{market}官方收盤表缺項（{type(exc).__name__}: {str(exc)[:100]}）")
    # 失敗分類清單：補K後仍落後的 actionable 檔逐檔明示（上限 60）
    still_lagging, still_details = [], []
    try:
        from engines.auto_update import classify_lagging
        _cl = classify_lagging(db_path or DEFAULT_DB_PATH, day.isoformat())
        still_lagging = _cl.get("actionable", [])[:60]
        for _c in still_lagging:
            if _c in invalid_codes:
                _r = "官方表有列但無成交/OHLC缺值（停牌或無成交）"
            elif _c in official_codes:
                _r = "官方表有有效列但未寫入（既有列衝突/OHLC不齊）"
            elif missing:
                _r = "官方來源缺項，未能對應（見缺項原因）"
            else:
                _r = "官方收盤表無此代碼（新上市/市場別/代碼對應待查）"
            still_details.append({"code": _c, "reason": _r})
    except Exception:
        still_lagging = []
    return {"written": total_written, "skipped": total_skipped,
            "date": day.isoformat(), "dates": dates,
            "missing_reasons": missing, "fallback_used": fallback_used,
            "still_lagging": still_lagging,
            "still_lagging_details": still_details,
            "still_lagging_count": len(still_lagging)}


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
