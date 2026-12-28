# -*- coding: utf-8 -*-
"""注意／處置有價證券燈號（v2.9.68 新增，原創實作）。

官方公開端點（2026-12-28 實測）：
- TWSE 注意：rwd/zh/announcement/notice（startDate/endDate 區間查詢；
  當日預設查詢盤中為空，改查近 7 日公布）
- TWSE 處置：rwd/zh/announcement/punish（預設回傳目前／即將處置名單）
- TPEx 注意：www/zh-tw/bulletin/attention（預設回傳近期公布期間）
- TPEx 處置：www/zh-tw/bulletin/disposal（預設回傳當日處置期間名單）
欄位一律以名稱定位並驗證；任一來源失敗列入 missing 標示缺項，
不編造、不以其他來源冒充。燈號僅為公告狀態描述，非買賣建議。
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

import requests

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0"}
TWSE_NOTICE_URL = "https://www.twse.com.tw/rwd/zh/announcement/notice"
TWSE_DISPOSAL_URL = "https://www.twse.com.tw/rwd/zh/announcement/punish"
TPEX_ATTENTION_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/attention"
TPEX_DISPOSAL_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/disposal"
ATTENTION_LOOKBACK_DAYS = 7  # TWSE 注意查詢窗（日曆日）


def parse_roc_date(text) -> date | None:
    """民國日期字串（115/12/24、115.12.23、1151218）轉 date；無法解析回 None。"""
    s = str(text or "").strip()
    m = re.fullmatch(r"(\d{2,3})[/.](\d{1,2})[/.](\d{1,2})", s)
    if not m:
        m = re.fullmatch(r"(\d{3})(\d{2})(\d{2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_period(text) -> tuple[date | None, date | None]:
    """處置起迄時間（115/12/21～115/12/28 或 115/12/24~115/12/31）。"""
    parts = re.split(r"[～~]", str(text or ""))
    if len(parts) != 2:
        return None, None
    return parse_roc_date(parts[0]), parse_roc_date(parts[1])


def _clean_name(text) -> str:
    # TPEx 處置名稱夾帶連結殘段（如「鑫創(../../mainboard/...)」），截斷之。
    return re.split(r"[（(]", str(text or ""))[0].strip()


def _field_index(fields, *names) -> int:
    for name in names:
        if name in fields:
            return fields.index(name)
    raise ValueError(f"fields missing {names}: {fields}")


def _rows(payload: dict, table_key: bool) -> tuple[list, list, str]:
    if table_key:
        tables = payload.get("tables") or []
        if not tables:
            raise ValueError("TPEx payload has no tables")
        table = tables[0]
        return table.get("fields") or [], table.get("data") or [], \
            str(table.get("title2") or "")
    if payload.get("stat") not in (None, "OK", "ok"):
        raise ValueError(f"TWSE stat={payload.get('stat')}")
    return payload.get("fields") or [], payload.get("data") or [], \
        str(payload.get("title") or "")


def parse_twse_notice(payload: dict) -> list[dict]:
    fields, data, _ = _rows(payload, table_key=False)
    ci = _field_index(fields, "證券代號")
    ni = _field_index(fields, "證券名稱")
    di = _field_index(fields, "日期")
    ti = _field_index(fields, "注意交易資訊")
    out = []
    for row in data:
        code = str(row[ci]).strip()
        if not code:
            continue
        out.append({"code": code, "name": _clean_name(row[ni]), "market": "上市",
                    "kind": "attention", "date": parse_roc_date(row[di]),
                    "detail": str(row[ti]).strip(),
                    "period_start": None, "period_end": None, "measure": ""})
    return out


def parse_twse_disposal(payload: dict) -> list[dict]:
    fields, data, _ = _rows(payload, table_key=False)
    ci = _field_index(fields, "證券代號")
    ni = _field_index(fields, "證券名稱")
    di = _field_index(fields, "公布日期")
    pi = _field_index(fields, "處置起迄時間")
    mi = _field_index(fields, "處置措施")
    out = []
    for row in data:
        code = str(row[ci]).strip()
        if not code:
            continue
        start, end = parse_period(row[pi])
        out.append({"code": code, "name": _clean_name(row[ni]), "market": "上市",
                    "kind": "disposal", "date": parse_roc_date(row[di]),
                    "detail": str(row[pi]).strip(),
                    "period_start": start, "period_end": end,
                    "measure": str(row[mi]).strip()})
    return out


def parse_tpex_attention(payload: dict) -> list[dict]:
    fields, data, _ = _rows(payload, table_key=True)
    ci = _field_index(fields, "證券代號")
    ni = _field_index(fields, "證券名稱")
    di = _field_index(fields, "公告日期", "日期")
    ti = _field_index(fields, "注意交易資訊")
    out = []
    for row in data:
        code = str(row[ci]).strip()
        if not code:
            continue
        out.append({"code": code, "name": _clean_name(row[ni]), "market": "上櫃",
                    "kind": "attention", "date": parse_roc_date(row[di]),
                    "detail": str(row[ti]).strip(),
                    "period_start": None, "period_end": None, "measure": ""})
    return out


def parse_tpex_disposal(payload: dict) -> list[dict]:
    fields, data, _ = _rows(payload, table_key=True)
    ci = _field_index(fields, "證券代號")
    ni = _field_index(fields, "證券名稱")
    di = _field_index(fields, "公布日期")
    pi = _field_index(fields, "處置起訖時間", "處置起迄時間")
    mi = _field_index(fields, "處置措施")
    out = []
    for row in data:
        code = str(row[ci]).strip()
        if not code:
            continue
        start, end = parse_period(row[pi])
        out.append({"code": code, "name": _clean_name(row[ni]), "market": "上櫃",
                    "kind": "disposal", "date": parse_roc_date(row[di]),
                    "detail": str(row[pi]).strip(),
                    "period_start": start, "period_end": end,
                    "measure": str(row[mi]).strip()})
    return out


def _group(rows: list[dict]) -> dict:
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(row["code"], []).append(row)
    return out


def fetch_notice_disposal(today: date | None = None, session=None) -> dict:
    """抓四個官方端點；失敗來源列 missing，其餘照常回傳（不編造）。"""
    today = today or date.today()
    sess = session or requests
    jobs = [
        ("TWSE注意", TWSE_NOTICE_URL,
         {"response": "json",
          "startDate": (today - timedelta(days=ATTENTION_LOOKBACK_DAYS - 1)).strftime("%Y%m%d"),
          "endDate": today.strftime("%Y%m%d"), "stockNo": "", "sortKind": "STKNO"},
         parse_twse_notice),
        ("TWSE處置", TWSE_DISPOSAL_URL, {"response": "json"}, parse_twse_disposal),
        ("TPEx注意", TPEX_ATTENTION_URL, {"response": "json"}, parse_tpex_attention),
        ("TPEx處置", TPEX_DISPOSAL_URL, {"response": "json"}, parse_tpex_disposal),
    ]
    attention, disposal, missing, counts = [], [], [], {}
    for label, url, params, parser in jobs:
        try:
            resp = sess.get(url, params=params, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            rows = parser(resp.json())
            counts[label] = len(rows)
            (attention if "注意" in label else disposal).extend(rows)
        except Exception as exc:
            logger.exception("notice/disposal fetch failed: %s", label)
            missing.append(f"{label}（{type(exc).__name__}）")
            counts[label] = None
    return {"as_of": today.isoformat(),
            "attention": _group(attention), "disposal": _group(disposal),
            "attention_count": len({r['code'] for r in attention}),
            "disposal_count": len({r['code'] for r in disposal}),
            "source_counts": counts, "missing": missing}


def badge_for(code, data: dict | None, today: date | None = None) -> str:
    """單檔燈號：處置中 > 處置將開始 > 近期注意 > 無；資料全缺回「缺項」。"""
    if not data or (not data.get("attention") and not data.get("disposal")
                    and data.get("missing")):
        return "缺項"
    today = today or date.today()
    code = str(code or "").strip()
    for row in data.get("disposal", {}).get(code, []):
        start, end = row.get("period_start"), row.get("period_end")
        if start and end and start <= today <= end:
            return "🔴 處置中"
    for row in data.get("disposal", {}).get(code, []):
        start = row.get("period_start")
        if start and start > today:
            return "🟠 處置將開始"
    if code in data.get("attention", {}):
        return "🟡 近期注意"
    return "—"


def annotate_dataframe(df, code_col: str, data: dict | None,
                       today: date | None = None, column: str = "注意/處置"):
    """回傳加上燈號欄的 DataFrame 副本（不改原表）。"""
    out = df.copy()
    out[column] = [badge_for(c, data, today) for c in out[code_col]] \
        if code_col in out.columns else "缺項"
    return out
