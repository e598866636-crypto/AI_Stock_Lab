"""engines/pit_discipline.py — PIT（Point-In-Time）生效日紀律（v2.9.96）。

概念吸收自 FinLab 等量化平台公開功能使用方式，原創實作：
任何回測/訊號/名單只能使用「當時已公開」的資料。規則：
- 資料列須有 effective_date（可得日），as-of 查詢只取 effective_date<=asof。
- 訊號日不得早於資料日、不得為未來日（防事後改寫/未來函數）。
- 月營收次月 10 日前公告、季報法定公告期限後才可用，屬保守生效日推估，
  明示為推估口徑；有實際公告日時應以實際公告日覆寫。
缺 effective_date 的列在嚴格模式排除並計數，不猜測補值。
"""
from datetime import date, timedelta

LOGIC_VERSION = 96

# 保守生效日推估（法定公告期限）：月營收次月10日、Q1 5/15、Q2 8/14、
# Q3 11/14、年報次年3/31。實際公告較早者以實際日為準（呼叫端覆寫）。
PIT_RULES = {
    "monthly_revenue": "次月10日（法定公告期限，保守推估）",
    "quarterly_report": "Q1 5/15、Q2 8/14、Q3 11/14、年報次年3/31（法定期限，保守推估）",
    "institutional": "當日盤後公布，訊號最早次一交易日可用",
    "price": "收盤後可用；盤中訊號不得用當日收盤",
}


def _to_date(v):
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def monthly_revenue_effective(year: int, month: int) -> date:
    """year/month 營收的保守生效日＝次月 10 日。"""
    if month == 12:
        return date(year + 1, 1, 10)
    return date(year, month + 1, 10)


def quarterly_report_effective(year: int, quarter: int) -> date:
    table = {1: (year, 5, 15), 2: (year, 8, 14), 3: (year, 11, 14),
             4: (year + 1, 3, 31)}
    if quarter not in table:
        raise ValueError(f"quarter 須為 1-4，收到 {quarter}")
    return date(*table[quarter])


def asof_filter(rows, asof, effective_key="effective_date", strict=True):
    """rows: iterable[dict]。回傳 (可用列, 排除計數 dict)。
    strict=True 時缺 effective_date 排除；False 時保留但計入 missing。"""
    asof_d = _to_date(asof)
    kept, future, missing = [], 0, 0
    for r in rows:
        eff = r.get(effective_key)
        if eff in (None, ""):
            missing += 1
            if not strict:
                kept.append(r)
            continue
        if _to_date(eff) <= asof_d:
            kept.append(r)
        else:
            future += 1
    return kept, {"excluded_future": future, "missing_effective_date": missing,
                  "asof": asof_d.isoformat()}


def validate_signal_timing(signal_date, data_date=None, today=None) -> dict:
    """訊號日檢查：不得為未來日；有 data_date 時訊號日不得早於資料日。
    回傳 {ok, problems[]}，不丟例外供 UI 明示。"""
    problems = []
    sd = _to_date(signal_date)
    td = _to_date(today) if today else date.today()
    if sd > td:
        problems.append(f"訊號日 {sd} 為未來日，禁止凍結（PIT）")
    if data_date:
        dd = _to_date(data_date)
        if sd < dd:
            problems.append(f"訊號日 {sd} 早於資料日 {dd}，屬未來函數（PIT）")
    return {"ok": not problems, "problems": problems,
            "signal_date": sd.isoformat()}


def next_trading_day_note(signal_date) -> str:
    return (f"訊號日 {_to_date(signal_date).isoformat()} 盤後資料，"
            "最早次一交易日開盤才可執行；回測以次日價格成交才符合 PIT。")
