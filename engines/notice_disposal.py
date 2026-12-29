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

計數口徑（v2.9.70 明示）：attention_count／disposal_count 為
「去重後檔數」——同代號多筆公告（不同日期/原因/處置期間）只計
一檔，代號先正規化（去空白/大寫/去 .TW/.TWO 後綴）再去重；
source_counts 為各來源「原始公告筆數」（相容舊鍵），
source_unique_counts 為各來源去重檔數，attention_rows／
disposal_rows 為原始總筆數，flagged_count 為注意∪處置去重檔數
（同時注意＋處置只計一檔）。caption 文案由
notice_disposal_caption() 統一產生，app 直接引用勿自行拼湊。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date, timedelta

import requests

logger = logging.getLogger(__name__)
LOGIC_VERSION = 97  # v2.9.97 處置出關倒數（v2.9.80 快取備援）
HEADERS = {"User-Agent": "Mozilla/5.0"}
# v2.9.79：TPEx 端點雲端曾 HTTPError/ReadTimeout。帶 Referer（比照
# chip_report/streak_stats 的 TPEx 慣例）、連線/讀取分開逾時、失敗
# 固定間隔重試一次；兩次皆失敗才標缺項並明示端點與錯誤類型。
TPEX_HEADERS = {**HEADERS, "Referer": "https://www.tpex.org.tw/"}
TWSE_HEADERS = {**HEADERS, "Referer": "https://www.twse.com.tw/"}
REQUEST_TIMEOUT = (5, 20)  # (connect, read) 秒
RETRY_DELAY_SEC = 1.0
MAX_ATTEMPTS = 2  # 首次 + 重試一次
TWSE_NOTICE_URL = "https://www.twse.com.tw/rwd/zh/announcement/notice"
TWSE_DISPOSAL_URL = "https://www.twse.com.tw/rwd/zh/announcement/punish"
TPEX_ATTENTION_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/attention"
TPEX_DISPOSAL_URL = "https://www.tpex.org.tw/www/zh-tw/bulletin/disposal"
ATTENTION_LOOKBACK_DAYS = 7  # TWSE 注意查詢窗（日曆日）
COUNT_CALIBER = ("檔數為去重後檔數：同代號多筆公告只計一檔"
                 "（代號正規化後去重）；筆數為原始公告筆數")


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


def _norm_code(code) -> str:
    """代號正規化（去空白/大寫/去 .TW/.TWO 後綴），去重計數前統一，
    避免同一檔以代號變體重複計入檔數。"""
    return re.sub(r"\.(TW|TWO)$", "", str(code or "").strip().upper())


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
        code = _norm_code(row[ci])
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
        code = _norm_code(row[ci])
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
        code = _norm_code(row[ci])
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
        code = _norm_code(row[ci])
        if not code:
            continue
        start, end = parse_period(row[pi])
        out.append({"code": code, "name": _clean_name(row[ni]), "market": "上櫃",
                    "kind": "disposal", "date": parse_roc_date(row[di]),
                    "detail": str(row[pi]).strip(),
                    "period_start": start, "period_end": end,
                    "measure": str(row[mi]).strip()})
    return out


def _dedup_rows(rows: list[dict]) -> list[dict]:
    """去除完全相同公告列（同代號/種類/日期/期間/內容重複出現）；
    同代號不同日期或原因的多筆保留於明細，計數時只計一檔。"""
    seen, out = set(), []
    for row in rows:
        key = (row.get("code"), row.get("kind"), row.get("market"),
               row.get("date"), row.get("period_start"), row.get("period_end"),
               row.get("detail"), row.get("measure"))
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def _group(rows: list[dict]) -> dict:
    """以正規化代號分組；len(結果) 即去重後檔數（同代號多筆一檔）。"""
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(_norm_code(row["code"]), []).append(row)
    return out


def _unique_codes(rows: list[dict]) -> set:
    return {_norm_code(r["code"]) for r in rows if _norm_code(r["code"])}


def _headers_for(url: str) -> dict:
    return TPEX_HEADERS if "tpex.org.tw" in url else TWSE_HEADERS


def _get_with_retry(sess, url, params, *, sleep=time.sleep):
    """GET 失敗（逾時/HTTP 錯誤/連線錯誤）固定間隔重試一次。

    回傳 resp；兩次皆失敗拋出最後一次例外，由呼叫端標缺項原因。
    解析錯誤（欄位不符等）不在此重試——那是資料口徑問題，重抓無益。
    """
    last_exc = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            resp = sess.get(url, params=params, headers=_headers_for(url),
                            timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            return resp
        except Exception as exc:  # noqa: BLE001 - 重試後由呼叫端標缺項
            last_exc = exc
            if attempt + 1 < MAX_ATTEMPTS:
                logger.warning("notice/disposal fetch retry %s: %s",
                               url, type(exc).__name__)
                sleep(RETRY_DELAY_SEC)
    raise last_exc


# v2.9.80：上次成功快取備援。TPEx 端點雲端多次 HTTPError/ReadTimeout，
# 重試仍失敗時改用上次成功抓取的公告列，並明示備援日期，不冒充當日。
CACHE_ENV = "TQAI_NOTICE_CACHE"
DEFAULT_CACHE_PATH = os.path.join("data", "notice_disposal_cache.json")


def _cache_path(cache_path=None) -> str:
    return cache_path or os.environ.get(CACHE_ENV) or DEFAULT_CACHE_PATH


def _serialize_rows(rows):
    out = []
    for r in rows:
        item = dict(r)
        for k in ("date", "period_start", "period_end"):
            item[k] = item[k].isoformat() if item.get(k) else None
        out.append(item)
    return out


def _deserialize_rows(rows):
    out = []
    for r in rows or []:
        item = dict(r)
        for k in ("date", "period_start", "period_end"):
            v = item.get(k)
            item[k] = date.fromisoformat(v) if v else None
        out.append(item)
    return out


def _save_cache(cache_path, label, rows, today):
    try:
        path = _cache_path(cache_path)
        data = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh) or {}
        data[label] = {"saved_on": today.isoformat(),
                       "rows": _serialize_rows(rows)}
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    except Exception:  # noqa: BLE001 - 快取失敗不影響主流程
        logger.warning("notice/disposal cache save failed: %s", label)


def _load_cache(cache_path, label):
    try:
        path = _cache_path(cache_path)
        if not os.path.exists(path):
            return None, None
        with open(path, encoding="utf-8") as fh:
            entry = (json.load(fh) or {}).get(label)
        if not entry:
            return None, None
        return _deserialize_rows(entry.get("rows")), entry.get("saved_on")
    except Exception:  # noqa: BLE001
        return None, None


def fetch_notice_disposal(today: date | None = None, session=None,
                          sleep=time.sleep, cache_path=None) -> dict:
    """抓四個官方端點；失敗來源列 missing，其餘照常回傳（不編造）。

    計數口徑：attention_count／disposal_count／flagged_count 為
    去重後檔數（同代號多筆只計一檔）；source_counts／
    attention_rows／disposal_rows 為原始公告筆數；
    source_unique_counts 為各來源去重檔數。見模組 COUNT_CALIBER。"""
    today = today or date.today()
    sess = session or requests
    jobs = [
        ("TWSE注意", TWSE_NOTICE_URL,
         {"response": "json",
          "startDate": (today - timedelta(days=ATTENTION_LOOKBACK_DAYS - 1)).strftime("%Y%m%d"),
          "endDate": today.strftime("%Y%m%d"), "stockNo": "", "sortKind": "STKNO"},
         parse_twse_notice),
        ("TWSE處置", TWSE_DISPOSAL_URL, {"response": "json"}, parse_twse_disposal),
        ("TPEx注意", TPEX_ATTENTION_URL, {}, parse_tpex_attention),  # TPEx 帶 response 會 525
        ("TPEx處置", TPEX_DISPOSAL_URL, {}, parse_tpex_disposal),
    ]
    attention, disposal, missing, counts, unique_counts = [], [], [], {}, {}
    fallback = []  # v2.9.80：使用上次成功快取備援的來源標籤
    for label, url, params, parser in jobs:
        try:
            resp = _get_with_retry(sess, url, params, sleep=sleep)
            rows = _dedup_rows(parser(resp.json()))
            _save_cache(cache_path, label, rows, today)
            counts[label] = len(rows)  # 原始公告筆數（相容舊鍵）
            unique_counts[label] = len(_unique_codes(rows))  # 去重檔數
            (attention if "注意" in label else disposal).extend(rows)
        except Exception as exc:
            logger.exception("notice/disposal fetch failed: %s", label)
            cached_rows, saved_on = _load_cache(cache_path, label)
            if cached_rows is not None:
                # 備援：上次成功快取，明示日期，不冒充當日公告
                fallback.append(label)
                missing.append(f"{label}（端點 {url}；{type(exc).__name__}；"
                               f"已重試 {MAX_ATTEMPTS - 1} 次仍失敗，"
                               f"改用上次成功快取備援，保存日 {saved_on}）")
                counts[label] = len(cached_rows)
                unique_counts[label] = len(_unique_codes(cached_rows))
                (attention if "注意" in label else disposal).extend(cached_rows)
            else:
                # 缺項原因明示端點與錯誤類型（重試一次後仍失敗），不編造
                missing.append(f"{label}（端點 {url}；{type(exc).__name__}；"
                               f"已重試 {MAX_ATTEMPTS - 1} 次仍失敗，無快取備援）")
                counts[label] = None
                unique_counts[label] = None
    attention, disposal = _dedup_rows(attention), _dedup_rows(disposal)
    return {"as_of": today.isoformat(),
            "attention": _group(attention), "disposal": _group(disposal),
            # 去重後檔數：同代號多筆公告只計一檔
            "attention_count": len(_unique_codes(attention)),
            "disposal_count": len(_unique_codes(disposal)),
            "flagged_count": len(_unique_codes(attention)
                                 | _unique_codes(disposal)),
            # 原始公告筆數（與檔數口徑不同，caption 須分開標示）
            "attention_rows": len(attention), "disposal_rows": len(disposal),
            "source_counts": counts, "source_unique_counts": unique_counts,
            "count_caliber": COUNT_CALIBER, "missing": missing,
            "fallback_sources": fallback}


def notice_disposal_caption(data: dict | None) -> str:
    """燈號 caption 統一文案（app 直接引用）：明示去重檔數口徑、
    原始筆數與缺項來源，不以筆數冒充檔數。"""
    if not data:
        return "注意/處置燈號：缺項（官方端點未取得或測試環境停用），不編造。"
    counts = data.get("source_counts") or {}
    unique = data.get("source_unique_counts") or {}

    def _src(label):
        rows, stocks = counts.get(label), unique.get(label)
        if rows is None:
            return f"{label} 缺項"
        if stocks is None or stocks == rows:
            return f"{label} {rows} 筆"
        return f"{label} {rows} 筆（去重 {stocks} 檔）"

    # 相容舊快取資料（無 *_rows 鍵）：以來源原始筆數加總回推
    def _rows_total(key, labels):
        if data.get(key) is not None:
            return data[key]
        vals = [counts.get(label) for label in labels]
        return sum(vals) if all(v is not None for v in vals) else "缺項"

    text = (f"注意/處置燈號（官方公告，查詢日 {data.get('as_of')}）："
            f"近期注意 {data.get('attention_count')} 檔"
            f"（原始公告 {_rows_total('attention_rows', ('TWSE注意', 'TPEx注意'))} 筆）、"
            f"處置名單 {data.get('disposal_count')} 檔"
            f"（原始公告 {_rows_total('disposal_rows', ('TWSE處置', 'TPEx處置'))} 筆）")
    if data.get("flagged_count") is not None:
        text += f"、注意或處置合計 {data['flagged_count']} 檔"
    text += (f"；{data.get('count_caliber') or COUNT_CALIBER}。"
             f"來源：{'／'.join(_src(label) for label in ('TWSE注意', 'TWSE處置', 'TPEx注意', 'TPEx處置'))}")
    if data.get("missing"):
        text += "；缺項來源：" + "、".join(data["missing"])
    return text + "。燈號為公告狀態描述，非買賣建議。"



def trading_days_remaining(end, today=None):
    """處置迄日距今交易日數（本程式計算，非公告原文）。

    迄日當天回 0（今日最後一日）；已過迄日回負數（出關後天數）；
    以 market_calendar 交易日計，假日表外年份退化為平日計並由
    呼叫端標示口徑。end 無法解析回 None。
    """
    if end is None:
        return None
    today = today or date.today()
    try:
        from engines.market_calendar import is_trading_day
    except ImportError:  # pragma: no cover
        is_trading_day = lambda d: d.weekday() < 5  # noqa: E731
    if end == today:
        return 0
    step = 1 if end > today else -1
    count, cur = 0, today
    while cur != end:
        cur += timedelta(days=step)
        if is_trading_day(cur):
            count += step
        if abs((cur - today).days) > 370:  # 防呆：異常迄日不無限迴圈
            return None
    return count


def disposal_countdown_label(row, today=None):
    """單筆處置倒數標籤：處置中剩N交易日/今日最後一日/將開始/已出關。"""
    today = today or date.today()
    start, end = row.get("period_start"), row.get("period_end")
    if start and start > today:
        n = trading_days_remaining(start, today)
        return f"處置將開始（{start} 起" + (f"，{n} 交易日後）" if n is not None else "）")
    if end and end < today:
        return f"已出關（迄 {end}）"
    n = trading_days_remaining(end, today)
    if n is None:
        return "處置迄日缺項（公告未解析，不推算）"
    if n == 0:
        return "今日處置最後一日"
    return f"處置中，剩 {n} 交易日（迄 {end}，本程式計算）"

def badge_for(code, data: dict | None, today: date | None = None) -> str:
    """單檔燈號：處置中 > 處置將開始 > 近期注意 > 無；資料全缺回「缺項」。"""
    if not data or (not data.get("attention") and not data.get("disposal")
                    and data.get("missing")):
        return "缺項"
    today = today or date.today()
    code = _norm_code(code)

    def _rows(group_key):
        group = data.get(group_key) or {}
        if code in group:
            return group[code]
        # 相容舊快取：鍵未正規化（空白/.TW 後綴）時以正規化比對找回，
        # 同檔多鍵合併判讀，不重複計檔。
        return [row for key, rows in group.items()
                if _norm_code(key) == code for row in rows]

    disposal_rows = _rows("disposal")
    for row in disposal_rows:
        start, end = row.get("period_start"), row.get("period_end")
        if start and end and start <= today <= end:
            n = trading_days_remaining(end, today)
            return "🔴 處置中（今日最後一日）" if n == 0 else \
                (f"🔴 處置中（剩{n}交易日）" if n is not None else "🔴 處置中")
    for row in disposal_rows:
        start = row.get("period_start")
        if start and start > today:
            return "🟠 處置將開始"
    if _rows("attention"):
        return "🟡 近期注意"
    return "—"


def annotate_dataframe(df, code_col: str, data: dict | None,
                       today: date | None = None, column: str = "注意/處置"):
    """回傳加上燈號欄的 DataFrame 副本（不改原表）。"""
    out = df.copy()
    out[column] = [badge_for(c, data, today) for c in out[code_col]] \
        if code_col in out.columns else "缺項"
    return out
