# -*- coding: utf-8 -*-
"""官方公開資料榜單（v2.9.98）：借券加空/回補、外資持股比變化、
ETF 折溢價、月營收加速。原創實作，只用官方公開端點，缺項明示、
不捏造、不以 0 填缺值；狀態描述，非買賣建議。

端點與欄位（2026-12-29 實測，資料日 2026-12-28）：
- 借券賣出餘額 TWSE TWT93U（信用額度總量管制餘額表，單位：股）：
  fields=[代號,名稱,（融券）前日餘額,賣出,買進,現券,今日餘額,
  次一營業日限額,（借券賣出）前日餘額,當日賣出,當日還券,
  當日調整,當日餘額,次一營業日可限額,備註]，groups 標示三區塊；
  「前日餘額」重名，借券區塊以「當日賣出」位置定位。實測 1,325 列，
  餘額恆等式 前日+賣出-還券+調整=當日餘額 全數成立。
  當日尚未公布時 stat=OK 但 data=[]（實測 2026-12-29 盤中），
  fetch 明示 unavailable，不把空表冒充榜單。末列「合計」代號為空，
  解析時剔除（實測 1,325 列含合計、可用 1,324 檔）。
- 外資及陸資持股 TWSE MI_QFIIS：fields=[證券代號,證券名稱,
  國際證券編碼,發行股數,外資及陸資尚可投資股數,
  全體外資及陸資持有股數,外資及陸資尚可投資比率,
  全體外資及陸資持股比率,外資及陸資共用法令投資上限比率,
  陸資法令投資上限比率,與前日異動原因(註),
  最近一次上市公司申報外資及陸資持股異動日期]，比率欄為 JSON 數字。
  不帶 selectType 只回水泥類（01）8 檔、selectType=ALL 回 0 列；
  全市場須 selectType=ALLBUT0999（實測 1,387 列，含 ETF）。
  查詢日超過可查最大日期時 stat 為錯誤訊息、無 data。
- ETF 折溢價 TWSE MIS all_etf.txt：副檔名 .txt 實為 JSON，
  {"a1":[{msgArray:[{a..k}],refURL,rtCode,rtMessage}, ...]}，
  依投信分組（實測 26 組、376 檔）。欄位對照 MIS 網頁表頭：
  a=代號 b=名稱 c=已發行受益權單位數 d=與前日單位差異數
  e=成交價 f=投信預估淨值 g=預估折溢價% h=前一營業日單位淨值
  i=資料日期（YYYYMMDD）j=資料時間 k=類別碼（原樣保留、未解碼）。
  數值型別混雜（數字/字串）；各投信時間戳不一，榜單明示範圍。
  官方 g 以未四捨五入淨值計算，與以 e/f 顯示值重算可差約 0.01~0.05pp，
  故同時保留 reported_premium_pct 供對照。
- 月營收：重用 official_fundamentals.parse_revenue_rows 欄位
  （revenue_mom_pct/revenue_yoy_pct/revenue_cum_yoy_pct 等），
  fetch 走同一組 TWSE t187ap05_L / TPEx mopsfin_t187ap05_O 快照。

口徑明示：
- 借券淨額 = 當日賣出 - 當日還券，排除「當日調整」（部位互轉/
  錯帳申報等非交易調整）；原始股數換算張（÷1,000）。
- 外資持股比變化需兩日快照相減（pp）；無 prior 明示「累積中」。
  持股比變化不等於外資買賣超：股本變動、ADR 兌回、借券等
  非集中市場因素也會改變比率，逐列標 issued_shares_changed 與
  官方「與前日異動原因」。
- ETF 折溢價% = (成交價 - 預估淨值) / 預估淨值 × 100；
  預估淨值為投信估算值、成交價可能為舊成交，皆非正式淨值。
- 月營收加速 = 當月年增% - 累計年增%（pp），月增% 為次排序；
  累計含當月，差值天然被稀釋，且受基期效應影響，
  僅表示「近月年增動能相對年初至今平均」而非營收絕對加速證明。
  極小基期公司官方年增% 可達數十萬 % 而佔據榜首（實測 11511），
  本模組不設任意門檻過濾，逐列附當月營收（千元）供判讀基期大小。

- 融資融券彙總 TWSE MI_MARGN（selectType=STOCK，只含股票排 ETF，
  2026-12-30 實測資料日 2026-12-29 共 1,069 列含合計）：新版格式
  為 tables 兩表，[0]=信用交易統計、[1]=融資融券彙總，fields=
  [代號,名稱,買進,賣出,現金償還,前日餘額,今日餘額,次一營業日限額,
  買進,賣出,現券償還,前日餘額,今日餘額,次一營業日限額,資券互抵,註記]
  （前段融資、後段融券，單位：張）；恆等式 融資 前日+買進-賣出
  -現金償還=今日、融券 前日+賣出-買進-現券償還=今日，實測
  1,068 檔全數成立，不成立列剔除並計數。舊版 data/fields 格式
  已無資料（chip_engine 同步修復）。
fetch 函數失敗一律回 {"status": "unavailable", "reason": ...}，
不拋例外；getter 可注入（回傳已解析 JSON / 文字）供測試不打網路。
"""
import json
import logging
from collections import Counter
from datetime import date as _date
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

LOGIC_VERSION = 115  # v2.11.5 計數對帳/快照自動寫入

_TAIPEI = timezone(timedelta(hours=8))
_UA = {"User-Agent": "TQAI/2.10.7 (official open data)"}

SBL_URL = ("https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U"
           "?response=json&date={date}")
QFII_URL = ("https://www.twse.com.tw/rwd/zh/fund/MI_QFIIS"
            "?response=json&date={date}&selectType=ALLBUT0999")
ETF_NAV_URL = "https://mis.twse.com.tw/stock/data/all_etf.txt"
MARGIN_URL = ("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN"
              "?response=json&date={date}&selectType=STOCK")
REVENUE_URLS = (
    "https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
    "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
)

SBL_DEFINITION = ("借券淨額（張）=（當日借券賣出股數－當日還券股數）÷1,000，"
                  "排除「當日調整」（部位互轉/錯帳等非交易調整）；"
                  "加空榜為淨額>0 降冪、回補榜為淨額<0 升冪，淨額=0 不入榜")
QFII_DEFINITION = ("持股比變化（pp）= 今日全體外資及陸資持股比率"
                   "－前一快照持股比率；變化不等於外資買賣超"
                   "（股本變動/ADR 兌回/借券等亦影響比率）")
ETF_DEFINITION = ("折溢價% =（成交價－投信預估淨值）÷預估淨值×100；"
                  "溢價榜>0 降冪、折價榜<0 升冪；預估淨值為估算值，"
                  "成交價可能非最新成交")
REVENUE_DEFINITION = ("加速（pp）= 當月營收年增%－累計營收年增%，"
                      "以加速差降冪、月增% 次排序；累計含當月故差值被稀釋，"
                      "且受基期效應影響，僅為近月動能相對年初至今平均的描述")


def _num(value):
    """官方數值正規化：缺值/未結出回 None（不以 0 填），bool 不算數值。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("%", "")
    if text in ("", "-", "--", "未結出", "N/A", "null"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _lots(shares):
    """股數換算張（÷1,000）；限額等非整千股數保留 3 位小數。"""
    return None if shares is None else round(shares / 1000.0, 3)


def _top_n(top_n):
    try:
        return max(0, int(top_n))
    except (TypeError, ValueError):
        return 20


def _field_index(fields, name):
    try:
        return list(fields).index(name)
    except ValueError:
        return None


def _cell(row, idx):
    if idx is None or not isinstance(row, (list, tuple)) or idx >= len(row):
        return None
    return row[idx]


# ---------------------------------------------------------------- 借券榜
def parse_sbl_rows(payload):
    """純函數：TWT93U payload -> 借券賣出列 list[dict]（單位：張）。

    stat 非 OK / 欄位缺失回 []。賣出或還券缺值之列不寫入（不以 0 填），
    調整數額保留原值供對照，但淨額口徑排除之（見 SBL_DEFINITION）。
    """
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "OK"):
        return []
    fields = payload.get("fields") or []
    idx = {name: _field_index(fields, name) for name in
           ("代號", "名稱", "當日賣出", "當日還券", "當日調整",
            "當日餘額", "次一營業日可限額", "備註")}
    if idx["代號"] is None or idx["當日賣出"] is None \
            or idx["當日還券"] is None:
        return []
    # 借券「前日餘額」在「當日賣出」前一欄（融券區塊同名欄在更前面）
    prev_idx = idx["當日賣出"] - 1
    if prev_idx < 0 or fields[prev_idx] != "前日餘額":
        prev_idx = None
    data_date = str(payload.get("date") or "").strip() or None
    rows = []
    for row in payload.get("data") or []:
        code = str(_cell(row, idx["代號"]) or "").strip()
        sold = _num(_cell(row, idx["當日賣出"]))
        returned = _num(_cell(row, idx["當日還券"]))
        if not code or sold is None or returned is None:
            continue
        rows.append({
            "code": code,
            "name": str(_cell(row, idx["名稱"]) or "").strip() or None,
            "date": data_date,
            "prev_balance_lots": _lots(_num(_cell(row, prev_idx))),
            "sold_lots": _lots(sold),
            "returned_lots": _lots(returned),
            "adjustment_lots": _lots(_num(_cell(row, idx["當日調整"]))),
            "balance_lots": _lots(_num(_cell(row, idx["當日餘額"]))),
            "next_day_limit_lots": _lots(
                _num(_cell(row, idx["次一營業日可限額"]))),
            "net_lots": _lots(sold - returned),
            "remark": str(_cell(row, idx["備註"]) or "").strip() or None,
        })
    return rows


def sbl_boards(rows, top_n=20):
    """純函數：借券列 -> {status, definition, eligible, shorting, covering}。"""
    rows = [r for r in (rows or []) if isinstance(r, dict)
            and _num(r.get("net_lots")) is not None]
    n = _top_n(top_n)
    _short_all = sorted((dict(r) for r in rows if r["net_lots"] > 0),
                        key=lambda r: (-r["net_lots"], r["code"]))
    _cover_all = sorted((dict(r) for r in rows if r["net_lots"] < 0),
                        key=lambda r: (r["net_lots"], r["code"]))
    shorting, covering = _short_all[:n], _cover_all[:n]
    return {
        "status": "ok" if rows else "empty",
        "definition": SBL_DEFINITION,
        "date": rows[0].get("date") if rows else None,
        "eligible": len(rows),
        "unchanged": sum(1 for r in rows if r["net_lots"] == 0),
        "shorting": shorting,   # 加空榜
        "covering": covering,   # 回補榜
        "counts": {"shorting": len(_short_all), "covering": len(_cover_all)},
    }


# ------------------------------------------------------------ 外資持股比
_QFII_FIELDS = {
    "code": "證券代號", "name": "證券名稱", "isin": "國際證券編碼",
    "issued_shares": "發行股數",
    "available_shares": "外資及陸資尚可投資股數",
    "foreign_held_shares": "全體外資及陸資持有股數",
    "available_pct": "外資及陸資尚可投資比率",
    "foreign_holding_pct": "全體外資及陸資持股比率",
    "legal_limit_pct": "外資及陸資共用法令投資上限比率",
    "mainland_limit_pct": "陸資法令投資上限比率",
    "change_reason": "與前日異動原因(註)",
    "last_report_date": "最近一次上市公司申報外資及陸資持股異動日期",
}


def parse_qfii_rows(payload):
    """純函數：MI_QFIIS payload -> 外資持股列 list[dict]。

    stat 非 OK（例如查詢日超過可查最大日期）或欄位缺失回 []。
    持股比率缺值之列仍保留（pct=None），變化榜再排除並計數。
    """
    if not isinstance(payload, dict) or payload.get("stat") not in (None, "OK"):
        return []
    fields = payload.get("fields") or []
    idx = {key: _field_index(fields, name)
           for key, name in _QFII_FIELDS.items()}
    if idx["code"] is None or idx["foreign_holding_pct"] is None:
        return []
    data_date = str(payload.get("date") or "").strip() or None
    rows = []
    for row in payload.get("data") or []:
        code = str(_cell(row, idx["code"]) or "").strip()
        if not code:
            continue
        parsed = {"code": code, "date": data_date}
        for key in _QFII_FIELDS:
            if key == "code":
                continue
            raw = _cell(row, idx[key])
            if key in ("name", "isin", "change_reason", "last_report_date"):
                parsed[key] = str(raw or "").strip() or None
            else:
                parsed[key] = _num(raw)
        rows.append(parsed)
    return rows


def _as_code_map(rows):
    if isinstance(rows, dict):
        return {str(k).strip(): v for k, v in rows.items()
                if isinstance(v, dict)}
    return {str(r.get("code", "")).strip(): r for r in (rows or [])
            if isinstance(r, dict) and str(r.get("code", "")).strip()}


def foreign_holding_change(today, prior=None, top_n=20):
    """純函數：兩日外資持股快照 -> 持股比 pp 變化榜。

    today/prior 可為 parse_qfii_rows 的 list 或 {code: row}。
    無 prior（首次累積）回 status="accumulating" 明示，不編造變化；
    僅單邊出現或比率缺值之代碼排除並計數。
    """
    today_map = _as_code_map(today)
    base = {"definition": QFII_DEFINITION, "today_count": len(today_map),
            "increase": [], "decrease": []}
    if not today_map:
        return {**base, "status": "empty", "reason": "今日快照無資料"}
    if not prior:
        return {**base, "status": "accumulating",
                "reason": "需兩日快照才能計算持股比變化；"
                          "今日快照已取得，前一快照累積中",
                "missing": ["prior_snapshot"]}
    prior_map = _as_code_map(prior)
    if not prior_map:
        return {**base, "status": "accumulating",
                "reason": "前一快照為空，累積中",
                "missing": ["prior_snapshot"]}
    changes, excluded_missing_pct = [], 0
    for code, cur in today_map.items():
        prev = prior_map.get(code)
        if prev is None:
            continue
        cur_pct = _num(cur.get("foreign_holding_pct"))
        prev_pct = _num(prev.get("foreign_holding_pct"))
        if cur_pct is None or prev_pct is None:
            excluded_missing_pct += 1
            continue
        held = _num(cur.get("foreign_held_shares"))
        prev_held = _num(prev.get("foreign_held_shares"))
        issued = _num(cur.get("issued_shares"))
        prev_issued = _num(prev.get("issued_shares"))
        changes.append({
            "code": code,
            "name": cur.get("name"),
            "date": cur.get("date"),
            "prior_date": prev.get("date"),
            "foreign_holding_pct": cur_pct,
            "prior_holding_pct": prev_pct,
            "change_pp": round(cur_pct - prev_pct, 4),
            "held_change_lots": (_lots(held - prev_held)
                                 if held is not None
                                 and prev_held is not None else None),
            "issued_shares_changed": bool(
                issued is not None and prev_issued is not None
                and issued != prev_issued),
            "change_reason": cur.get("change_reason"),
        })
    n = _top_n(top_n)
    return {
        **base,
        "status": "ok" if changes else "empty",
        "date": next(iter(today_map.values())).get("date"),
        "prior_date": next(iter(prior_map.values())).get("date"),
        "eligible": len(changes),
        "excluded_new": len(set(today_map) - set(prior_map)),
        "excluded_missing_prior": len(set(prior_map) - set(today_map)),
        "excluded_missing_pct": excluded_missing_pct,
        "increase": sorted((r for r in changes if r["change_pp"] > 0),
                           key=lambda r: (-r["change_pp"], r["code"]))[:n],
        "decrease": sorted((r for r in changes if r["change_pp"] < 0),
                           key=lambda r: (r["change_pp"], r["code"]))[:n],
        "counts": {"increase": sum(1 for r in changes if r["change_pp"] > 0),
                   "decrease": sum(1 for r in changes if r["change_pp"] < 0)},
    }


# ------------------------------------------------------------ ETF 折溢價
def parse_etf_nav(text):
    """純函數：all_etf.txt 文字（或已解析 dict）-> ETF 列 list[dict]。

    同代號重複時保留時間戳較新者；成交價/預估淨值缺值或 <=0 保留
    None（冷門 ETF 無成交），由榜單排除並計數，不以 0 填。
    """
    if isinstance(text, (bytes, bytearray)):
        text = text.decode("utf-8", errors="replace")
    if isinstance(text, str):
        try:
            payload = json.loads(text)
        except ValueError:
            return []
    else:
        payload = text
    if not isinstance(payload, dict):
        return []
    by_code = {}
    for group in payload.get("a1") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("msgArray") or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("a") or "").strip()
            if not code:
                continue
            price, nav = _num(item.get("e")), _num(item.get("f"))
            data_date = str(item.get("i") or "").strip() or None
            data_time = str(item.get("j") or "").strip() or None
            row = {
                "code": code,
                "name": str(item.get("b") or "").strip() or None,
                "issued_units": _num(item.get("c")),
                "units_change": _num(item.get("d")),
                "market_price": price if price and price > 0 else None,
                "estimated_nav": nav if nav and nav > 0 else None,
                "reported_premium_pct": _num(item.get("g")),
                "prev_nav": _num(item.get("h")),
                "date": data_date,
                "time": data_time,
                "timestamp": (f"{data_date} {data_time}"
                              if data_date and data_time else data_date),
                "category_code": (str(item.get("k")).strip()
                                  if item.get("k") is not None else None),
                "issuer_ref_url": group.get("refURL"),
            }
            prev = by_code.get(code)
            if prev is None or (row["timestamp"] or "") >= \
                    (prev["timestamp"] or ""):
                by_code[code] = row
    return list(by_code.values())


def etf_premium_board(rows, top_n=20):
    """純函數：ETF 列 -> 溢價/折價榜；時間戳範圍與排除數明示。"""
    eligible, excluded = [], 0
    for r in rows or []:
        if not isinstance(r, dict):
            excluded += 1
            continue
        price, nav = _num(r.get("market_price")), _num(r.get("estimated_nav"))
        if not price or not nav or price <= 0 or nav <= 0:
            excluded += 1
            continue
        eligible.append({**r, "premium_pct": round(
            (price - nav) / nav * 100.0, 4)})
    stamps = sorted(r["timestamp"] for r in eligible if r.get("timestamp"))
    n = _top_n(top_n)
    return {
        "status": "ok" if eligible else "empty",
        "definition": ETF_DEFINITION,
        "as_of": stamps[-1] if stamps else None,
        "timestamp_range": [stamps[0], stamps[-1]] if stamps else None,
        "eligible": len(eligible),
        "excluded_invalid": excluded,
        "premium": sorted((r for r in eligible if r["premium_pct"] > 0),
                          key=lambda r: (-r["premium_pct"], r["code"]))[:n],
        "discount": sorted((r for r in eligible if r["premium_pct"] < 0),
                           key=lambda r: (r["premium_pct"], r["code"]))[:n],
        "counts": {"premium": sum(1 for r in eligible if r["premium_pct"] > 0),
                   "discount": sum(1 for r in eligible if r["premium_pct"] < 0)},
    }


def _fallback_name(code):
    """名稱備援：name_fixes 對照（創新板等名錄/官方月營收未涵蓋者）。"""
    try:
        from engines.name_fixes import NAME_FIXES
        return NAME_FIXES.get(str(code).strip().upper())
    except ImportError:
        return None


# ------------------------------------------------------------ 月營收加速
def revenue_acceleration_board(rev_dict, top_n=20, names=None):
    """純函數：parse_revenue_rows 的 {code: {...}} -> 月營收加速榜。

    年增或累計年增缺值排除並計數；月增缺值保留（次排序殿後、明示
    None）。資料年月不一時以眾數月為代表月並計數其他月份列。
    """
    names = names or {}
    rows, excluded = [], 0
    for code, info in (rev_dict or {}).items():
        if not isinstance(info, dict):
            excluded += 1
            continue
        yoy = _num(info.get("revenue_yoy_pct"))
        cum_yoy = _num(info.get("revenue_cum_yoy_pct"))
        if yoy is None or cum_yoy is None:
            excluded += 1
            continue
        rows.append({
            "code": str(code).strip(),
            "name": (names.get(str(code).strip()) or info.get("name")
                     or _fallback_name(str(code).strip())),
            "revenue_month": info.get("revenue_month"),
            "monthly_revenue_thousand": _num(
                info.get("monthly_revenue_thousand")),
            "revenue_mom_pct": _num(info.get("revenue_mom_pct")),
            "revenue_yoy_pct": yoy,
            "revenue_cum_yoy_pct": cum_yoy,
            "acceleration_pp": round(yoy - cum_yoy, 4),
        })
    months = Counter(r["revenue_month"] for r in rows if r["revenue_month"])
    representative = months.most_common(1)[0][0] if months else None

    def _sort_key(r, sign):
        mom = r["revenue_mom_pct"]
        return (sign * r["acceleration_pp"],
                -(mom if mom is not None else float("-inf"))
                if sign < 0 else (mom if mom is not None else float("inf")),
                r["code"])

    n = _top_n(top_n)
    return {
        "status": "ok" if rows else "empty",
        "definition": REVENUE_DEFINITION,
        "revenue_month": representative,
        "other_month_rows": sum(c for m, c in months.items()
                                if m != representative),
        "eligible": len(rows),
        "excluded_missing": excluded,
        "acceleration": sorted(
            (r for r in rows if r["acceleration_pp"] > 0),
            key=lambda r: _sort_key(r, -1))[:n],
        "deceleration": sorted(
            (r for r in rows if r["acceleration_pp"] < 0),
            key=lambda r: _sort_key(r, 1))[:n],
        "counts": {"acceleration": sum(1 for r in rows
                                       if r["acceleration_pp"] > 0),
                   "deceleration": sum(1 for r in rows
                                       if r["acceleration_pp"] < 0)},
    }


# ------------------------------------------------------------------ 抓取
def _normalize_date(value):
    """date 物件 / YYYY-MM-DD / YYYYMMDD -> YYYYMMDD；None 為台北今日。"""
    if value is None:
        return datetime.now(_TAIPEI).strftime("%Y%m%d")
    if isinstance(value, _date):
        return value.strftime("%Y%m%d")
    text = str(value).strip().replace("-", "").replace("/", "")
    return text if len(text) == 8 and text.isdigit() else None


def _default_get_json(url, timeout=20):
    import requests
    resp = requests.get(url, timeout=timeout, headers=_UA)
    resp.raise_for_status()
    return resp.json()


def _default_get_text(url, timeout=20):
    import requests
    resp = requests.get(url, timeout=timeout, headers=_UA)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return resp.text


# 抓取失敗的收窄例外：連線/HTTP（requests 例外皆為 IOError 子類）、
# JSON 解析（ValueError）、型別不符；不裸抓 Exception 掩蓋程式錯誤。
_FETCH_ERRORS = (OSError, ValueError, TypeError, AttributeError, ImportError)


def _unavailable(source, reason, **extra):
    return {"status": "unavailable", "source": source,
            "reason": reason, **extra}


def _fetch_twse_table(url, source, getter, timeout):
    """回 (payload, None) 或 (None, unavailable dict)。"""
    try:
        payload = (getter or _default_get_json)(url, timeout=timeout)
    except _FETCH_ERRORS as exc:
        logger.warning("market_boards fetch failed %s: %s: %s",
                       source, type(exc).__name__, exc)
        return None, _unavailable(source, f"抓取失敗：{type(exc).__name__}")
    if not isinstance(payload, dict):
        return None, _unavailable(source, "官方回傳格式不符（非 JSON 物件）")
    if payload.get("stat") != "OK":
        return None, _unavailable(
            source, f"官方回傳非 OK：{payload.get('stat') or '無 stat'}")
    if not payload.get("data"):
        return None, _unavailable(
            source, "官方回傳空資料（可能尚未公布或非交易日）",
            date=payload.get("date"))
    return payload, None


def fetch_sbl_board(date=None, top_n=20, *, getter=None, timeout=20):
    """抓 TWT93U 並回借券加空/回補榜；失敗回 status=unavailable。

    v2.9.99：未指定日期時，今日（盤中/收盤後公布前）官方常回空或
    非 OK，依序回退前 5 個曆日找最近已公布交易日，榜單明示實際
    資料日與回退原因；指定日期則不回退（口徑精確）。全失敗回
    unavailable 並附嘗試日期，不以空榜冒充。"""
    source = "TWSE 信用額度總量管制餘額表 TWT93U（借券賣出）"
    ymd = _normalize_date(date)
    if ymd is None:
        return _unavailable(source, f"日期格式不符：{date!r}")
    attempts = [ymd]
    if date is None:
        base = datetime.strptime(ymd, "%Y%m%d").date()
        attempts += [(base - timedelta(days=i)).strftime("%Y%m%d")
                     for i in range(1, 6)]
    last_error = None
    for attempt in attempts:
        payload, error = _fetch_twse_table(
            SBL_URL.format(date=attempt), source, getter, timeout)
        if error:
            last_error = error
            continue
        board = sbl_boards(parse_sbl_rows(payload), top_n=top_n)
        if board["status"] != "ok":
            last_error = _unavailable(source, "官方資料解析後無可用列",
                                      date=attempt)
            continue
        result = {**board, "source": source,
                  "date": payload.get("date") or attempt}
        if attempt != ymd:
            result["requested_date"] = ymd
            result["fallback_note"] = (
                f"{ymd} 借券資料尚未公布（盤中/公布前），"
                f"顯示最近已公布交易日 {attempt}")
        return result
    return {**(last_error or _unavailable(source, "抓取失敗")),
            "date": ymd, "attempted_dates": attempts,
            "reason": ((last_error or {}).get("reason", "抓取失敗")
                       + f"；已嘗試 {attempts[0]}~{attempts[-1]} 皆未公布"),
            "shorting": [], "covering": []}


def fetch_qfii_rows(date=None, *, getter=None, timeout=20):
    """抓 MI_QFIIS 全市場列（供呼叫端存快照）；回 dict 含 rows。"""
    source = "TWSE 外資及陸資投資持股統計 MI_QFIIS（ALLBUT0999）"
    ymd = _normalize_date(date)
    if ymd is None:
        return _unavailable(source, f"日期格式不符：{date!r}", rows=[])
    # v2.11.5：未指定日期時回退前5曆日找最近已公布日（同借券榜）；
    # 舊版只查今日，盤中/公布前必失敗，快照永遠累積不到。
    attempts = [ymd]
    if date is None:
        base = datetime.strptime(ymd, "%Y%m%d").date()
        attempts += [(base - timedelta(days=i)).strftime("%Y%m%d")
                     for i in range(1, 6)]
    last_error = None
    for attempt in attempts:
        payload, error = _fetch_twse_table(
            QFII_URL.format(date=attempt), source, getter, timeout)
        if error:
            last_error = error
            continue
        rows = parse_qfii_rows(payload)
        if not rows:
            last_error = _unavailable(source, "官方資料解析後無可用列",
                                      date=attempt, rows=[])
            continue
        result = {"status": "ok", "source": source,
                  "date": payload.get("date") or attempt, "rows": rows}
        if attempt != ymd:
            result["requested_date"] = ymd
            result["fallback_note"] = (
                f"{ymd} 外資持股尚未公布，顯示最近已公布交易日 {attempt}")
        return result
    return {**(last_error or _unavailable(source, "抓取失敗")),
            "date": ymd, "attempted_dates": attempts, "rows": []}


def fetch_foreign_holding_board(date=None, prior_rows=None, top_n=20, *,
                                getter=None, timeout=20):
    """抓今日外資持股並與 prior_rows 快照算 pp 變化榜。

    無 prior_rows 時 status="accumulating"（附今日 rows 供存快照）；
    抓取失敗 status="unavailable"。兩者皆不拋例外、不編造變化。
    """
    fetched = fetch_qfii_rows(date, getter=getter, timeout=timeout)
    if fetched["status"] != "ok":
        return {**fetched, "increase": [], "decrease": []}
    board = foreign_holding_change(fetched["rows"], prior_rows,
                                   top_n=top_n)
    return {**board, "source": fetched["source"],
            "date": board.get("date") or fetched["date"],
            "rows": fetched["rows"]}


def fetch_etf_premium_board(top_n=20, *, getter=None, timeout=20):
    """抓 MIS all_etf.txt 並回 ETF 折溢價榜；失敗回 unavailable。"""
    source = "TWSE MIS ETF 單位變動及淨值揭露 all_etf.txt"
    try:
        text = (getter or _default_get_text)(ETF_NAV_URL, timeout=timeout)
    except _FETCH_ERRORS as exc:
        logger.warning("market_boards fetch failed %s: %s: %s",
                       source, type(exc).__name__, exc)
        return _unavailable(source, f"抓取失敗：{type(exc).__name__}",
                            premium=[], discount=[])
    board = etf_premium_board(parse_etf_nav(text), top_n=top_n)
    if board["status"] != "ok":
        return _unavailable(source, "官方資料解析後無可用列"
                            "（格式可能已變更）", premium=[], discount=[])
    return {**board, "source": source}


def fetch_revenue_acceleration_board(top_n=20, names=None, *, getter=None,
                                     timeout=20):
    """抓上市+上櫃月營收快照並回加速榜；單邊失敗保留另一邊並明示。"""
    from engines.official_fundamentals import parse_revenue_rows
    source = "TWSE/TPEx 官方月營收彙總 t187ap05（上市/上櫃）"
    merged, missing = {}, []
    for label, url in zip(("上市", "上櫃"), REVENUE_URLS):
        try:
            payload = (getter or _default_get_json)(url, timeout=timeout)
            if not isinstance(payload, list):
                raise TypeError("payload 非清單")
            for code, info in parse_revenue_rows(payload).items():
                merged.setdefault(code, info)
        except _FETCH_ERRORS as exc:
            logger.warning("market_boards revenue partial failure %s: %s",
                           label, type(exc).__name__)
            missing.append(label)
    if not merged:
        return _unavailable(source, "上市/上櫃月營收皆抓取失敗或無資料",
                            missing=missing, acceleration=[],
                            deceleration=[])
    board = revenue_acceleration_board(merged, top_n=top_n, names=names)
    if board["status"] != "ok":
        return _unavailable(source, "月營收解析後無可用列", missing=missing,
                            acceleration=[], deceleration=[])
    return {**board, "source": source, "missing": missing}


# ------------------------------------------------------------ 融資融券榜
MARGIN_DEFINITION = ("融資增減（張）=融資今日餘額－前日餘額、增減%以"
                     "前日餘額為分母；券資比%=融券今日餘額÷融資今日"
                     "餘額×100（融資餘額≥1,000張才入券資比榜，避免"
                     "小分母失真）；僅上市股票（selectType=STOCK，"
                     "排 ETF），上櫃不在此來源、明示不冒充全市場")


def parse_margin_rows(payload):
    """純函數：MI_MARGN payload -> 融資融券列 list[dict]（單位：張）。

    只認 tables 中 fields 含代號的融資融券彙總表；合計列
    （代號空白）剔除；恆等式不成立列剔除（計數見
    _parse_margin_rows_counted，供 fetch 層對帳明示）。
    """
    rows, _invalid = _parse_margin_rows_counted(payload)
    return rows


def _parse_margin_rows_counted(payload):
    if not isinstance(payload, dict):
        return [], 0
    table = None
    for t in payload.get("tables") or []:
        if not isinstance(t, dict):
            continue
        fields = [str(f).strip() for f in (t.get("fields") or [])]
        if "代號" in fields and len(fields) >= 14:
            table = t
            break
    if table is None:
        return [], 0
    date = _normalize_date(payload.get("date"))
    date = (f"{date[:4]}-{date[4:6]}-{date[6:]}" if date else None)
    rows, invalid = [], 0
    for raw in table.get("data") or []:
        if not isinstance(raw, (list, tuple)) or len(raw) < 14:
            invalid += 1
            continue
        code = str(raw[0]).strip()
        if not code or code == "合計":
            continue  # 合計列，非個股
        vals = [_num(raw[i]) for i in range(2, 14)]
        if any(v is None for v in vals):
            invalid += 1
            continue
        (m_buy, m_sell, m_cash, m_prev, m_today, _m_limit,
         s_buy, s_sell, s_repay, s_prev, s_today, _s_limit) = vals
        if (m_prev + m_buy - m_sell - m_cash != m_today
                or s_prev + s_sell - s_buy - s_repay != s_today):
            invalid += 1
            continue
        rows.append({
            "code": code,
            "name": str(raw[1]).strip(),
            "date": date,
            "margin_buy_lots": int(m_buy),
            "margin_sell_lots": int(m_sell),
            "margin_prev_lots": int(m_prev),
            "margin_balance_lots": int(m_today),
            "margin_change_lots": int(m_today - m_prev),
            "margin_change_pct": (round((m_today / m_prev - 1) * 100, 2)
                                  if m_prev > 0 else None),
            "short_prev_lots": int(s_prev),
            "short_balance_lots": int(s_today),
            "short_change_lots": int(s_today - s_prev),
            "short_margin_ratio_pct": (round(s_today / m_today * 100, 2)
                                       if m_today > 0 else None),
        })
    return rows, invalid


def margin_boards(rows, top_n=20, invalid_rows=0):
    """純函數：融資融券列 -> 融資增/減、融券增、券資比四榜。"""
    rows = [r for r in (rows or []) if isinstance(r, dict)
            and _num(r.get("margin_change_lots")) is not None]
    n = _top_n(top_n)

    _counts = {}

    def _sorted(name, sub, key):
        _all = sorted(sub, key=key)
        _counts[name] = len(_all)
        return [dict(r) for r in _all[:n]]

    return {
        "status": "ok" if rows else "empty",
        "definition": MARGIN_DEFINITION,
        "date": rows[0].get("date") if rows else None,
        "eligible": len(rows),
        "invalid_rows": int(invalid_rows or 0),
        "margin_increase": _sorted("margin_increase",
            (r for r in rows if r["margin_change_lots"] > 0),
            lambda r: (-r["margin_change_lots"], r["code"])),
        "margin_decrease": _sorted("margin_decrease",
            (r for r in rows if r["margin_change_lots"] < 0),
            lambda r: (r["margin_change_lots"], r["code"])),
        "short_increase": _sorted("short_increase",
            (r for r in rows if r["short_change_lots"] > 0),
            lambda r: (-r["short_change_lots"], r["code"])),
        "short_ratio": _sorted("short_ratio",
            (r for r in rows
             if r["margin_balance_lots"] >= 1000
             and (r.get("short_margin_ratio_pct") or 0) >= 20),
            lambda r: (-r["short_margin_ratio_pct"], r["code"])),
        "counts": _counts,
    }


def fetch_margin_board(date=None, top_n=20, *, getter=None, timeout=20):
    """抓 MI_MARGN 並回融資融券四榜；未指定日期回退找最近已公布日。

    融資融券約晚間才公布，今日未公布時依序回退前 5 個曆日，
    榜單明示實際資料日與回退原因；全失敗回 unavailable，
    不以空榜冒充。僅上市股票，上櫃不在此來源。
    """
    source = "TWSE 融資融券彙總 MI_MARGN（上市股票）"
    ymd = _normalize_date(date)
    if ymd is None:
        return _unavailable(source, f"日期格式不符：{date!r}",
                            margin_increase=[], margin_decrease=[],
                            short_increase=[], short_ratio=[])
    attempts = [ymd]
    if date is None:
        base = datetime.strptime(ymd, "%Y%m%d").date()
        attempts += [(base - timedelta(days=i)).strftime("%Y%m%d")
                     for i in range(1, 6)]
    last_error = None
    for attempt in attempts:
        try:
            payload = (getter or _default_get_json)(
                MARGIN_URL.format(date=attempt), timeout=timeout)
        except _FETCH_ERRORS as exc:
            logger.warning("market_boards margin fetch failed %s: %s",
                           attempt, type(exc).__name__)
            last_error = _unavailable(
                source, f"抓取失敗：{type(exc).__name__}", date=attempt)
            continue
        if not isinstance(payload, dict) or payload.get("stat") != "OK":
            last_error = _unavailable(
                source,
                f"官方回傳非 OK：{(payload or {}).get('stat') or '無 stat'}",
                date=attempt)
            continue
        rows, invalid = _parse_margin_rows_counted(payload)
        board = margin_boards(rows, top_n=top_n, invalid_rows=invalid)
        if board["status"] != "ok":
            last_error = _unavailable(
                source, "官方資料解析後無可用列（可能尚未公布或非交易日）",
                date=attempt)
            continue
        result = {**board, "source": source,
                  "date": board.get("date") or attempt}
        if attempt != ymd:
            result["requested_date"] = ymd
            result["fallback_note"] = (
                f"{ymd} 融資融券尚未公布（晚間公布），"
                f"顯示最近已公布交易日 {attempt}")
        return result
    return {**(last_error or _unavailable(source, "抓取失敗")),
            "date": ymd, "attempted_dates": attempts,
            "reason": ((last_error or {}).get("reason", "抓取失敗")
                       + f"；已嘗試 {attempts[0]}~{attempts[-1]} 皆未公布"),
            "margin_increase": [], "margin_decrease": [],
            "short_increase": [], "short_ratio": []}
