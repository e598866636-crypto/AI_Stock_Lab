"""engines/event_calendar.py — 事件行事曆（v2.9.95）。

除權除息預告用 TWSE OpenAPI TWT48U_ALL 全市場表（重用
official_fundamentals 的解析與快取，上市；上櫃無對應 OpenAPI 明示
缺項）。只列未來（含今日）事件、依日期排序、分類除息/除權/除權息。

MOPS 股東會/法說會無 OpenAPI 快照：明示缺項並給公開連結供人工查閱，
不爬取 MOPS 網站、不繞登入/驗證碼。抓取失敗回 status='unavailable'
與缺項原因，UI 降級顯示、不空白整頁。
"""
import re
from datetime import date, timedelta

LOGIC_VERSION = 95

MOPS_LINKS = {
    "公開資訊觀測站（股東會/法說會/重大訊息）":
        "https://mopsov.twse.com.tw/mops/web/index",
    "TWSE 除權除息預告表":
        "https://www.twse.com.tw/zh/announcement/ex-right.html",
}
_MOPS_MISSING = ("股東會/法說會：MOPS 無 OpenAPI 快照，明示缺項；"
                 "請至公開資訊觀測站查閱（不爬取網站）。")
_OTC_MISSING = "上櫃除權息預告：TPEx 無對應 OpenAPI，本表僅上市（TWSE TWT48U_ALL）。"


def parse_event_date(value):
    """民國 yyyymmdd（1160107）/西元 yyyymmdd/ISO/斜線日期 -> date 或 None。"""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{2,3})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:  # 民國年
        try:
            return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    digits = re.sub(r"\D", "", s)
    if len(digits) == 7:  # 民國 yyyymmdd
        try:
            return date(int(digits[:3]) + 1911, int(digits[3:5]), int(digits[5:7]))
        except ValueError:
            return None
    if len(digits) == 8:  # 西元 yyyymmdd
        try:
            return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        except ValueError:
            return None
    return None


def classify_kind(kind):
    """TWT48U Exdividend 欄（息/權/權息）-> 除息/除權/除權息/原值。"""
    s = str(kind or "").strip()
    if "權" in s and "息" in s:
        return "除權息"
    if "權" in s:
        return "除權"
    if "息" in s:
        return "除息"
    return s or "種類未知"


def build_event_calendar(source, today=None, days=None) -> dict:
    """純函數：source 為 {code: [event,...]} 或含 code 的 event list。

    只保留 today（含）之後事件；days 給定時只保留 today..today+days-1。
    依 (日期, 代號) 排序；日期無法解析的列計入 skipped_bad_date 明示。
    """
    today = today or date.today()
    if isinstance(today, str):
        today = parse_event_date(today) or date.today()
    horizon = today + timedelta(days=days - 1) if days else None
    if isinstance(source, dict):
        items = [(code, ev) for code, evs in source.items() for ev in (evs or [])]
    else:
        items = [((ev or {}).get("code"), ev) for ev in (source or [])]
    events, skipped_bad_date, skipped_past = [], 0, 0
    for code, ev in items:
        ev = ev or {}
        day = parse_event_date(ev.get("ex_date") or ev.get("date"))
        if day is None:
            skipped_bad_date += 1
            continue
        if day < today or (horizon and day > horizon):
            skipped_past += 1
            continue
        events.append({
            "date": day.isoformat(),
            "code": str(code or "").strip(),
            "name": ev.get("name"),
            "kind": classify_kind(ev.get("kind")),
            "cash_dividend": ev.get("cash_dividend"),
            "stock_dividend_ratio": ev.get("stock_dividend_ratio"),
        })
    events.sort(key=lambda e: (e["date"], e["code"]))
    return {
        "status": "ok" if events else "empty",
        "events": events,
        "today": today.isoformat(),
        "days": days,
        "skipped_bad_date": skipped_bad_date,
        "skipped_out_of_range": skipped_past,
        "missing": [_OTC_MISSING, _MOPS_MISSING],
        "mops_links": dict(MOPS_LINKS),
        "source": "TWSE OpenAPI TWT48U_ALL 除權除息預告（上市）",
    }


def fetch_exdividend_calendar(today=None, days=None) -> dict:
    """抓官方全表並組行事曆；失敗/停用回 unavailable＋缺項，不編造。"""
    try:
        import importlib
        mod = importlib.import_module("engines.official_fundamentals")
        if (getattr(mod, "LOGIC_VERSION", 0) < 95
                or not hasattr(mod, "get_exdividend_all")):
            mod = importlib.reload(mod)
        source = mod.get_exdividend_all()
    except Exception as exc:  # 降級明示，不讓整頁空白
        return {"status": "unavailable", "events": [],
                "today": (today or date.today()).isoformat()
                if not isinstance(today, str) else today,
                "days": days, "skipped_bad_date": 0, "skipped_out_of_range": 0,
                "missing": [f"除權息預告抓取失敗（{type(exc).__name__}），明示缺項不編造。",
                            _OTC_MISSING, _MOPS_MISSING],
                "mops_links": dict(MOPS_LINKS),
                "source": "TWSE OpenAPI TWT48U_ALL 除權除息預告（上市）"}
    if not source:
        out = build_event_calendar({}, today=today, days=days)
        out["status"] = "unavailable"
        out["missing"] = ["除權息預告全表為空（抓取失敗或測試環境停用官方抓取），"
                          "明示缺項不編造。"] + out["missing"]
        return out
    return build_event_calendar(source, today=today, days=days)
