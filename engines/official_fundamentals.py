"""engines/official_fundamentals.py — 官方基本面補強（v2.9.77，v2.9.95 擴充全表暴露）。

yfinance 對台股基本面覆蓋不穩（EPS/PE/PB/營收常缺）。本模組改以
TWSE/TPEx 官方 OpenAPI 快照補強，僅在 yfinance 缺值時填補並標來源：

- 上市本益比/殖利率/股價淨值比：TWSE OpenAPI /exchangeReport/BWIBBU_ALL
- 上櫃本益比/殖利率/股價淨值比：TPEx OpenAPI /tpex_mainboard_peratio_analysis
- 月營收（當月/月增/年增/累計年增）：TWSE t187ap05_L、TPEx mopsfin_t187ap05_O
- 基本每股盈餘（累計 YTD，非 TTM）：TWSE t187ap06_L_ci、TPEx mopsfin_t187ap06_O_ci（一般業）
- 官方本益比分母為近四季 EPS（TTM），與累計 EPS 不同口徑，不得互相推算

- 重大訊息（當日）：TWSE t187ap04_L、TPEx mopsfin_t187ap04_O
  （公開資訊觀測站 MOPS 資料，資料由各公司輸入後公佈）
- 除權除息預告：TWSE TWT48U_ALL（上市；上櫃無對應 OpenAPI 明示缺項）
- 股利分派情形：TWSE t187ap45_L、TPEx mopsfin_t187ap45_O（v2.9.97，
  預告窗外現金股利補官方來源，標年度/期別）

限制（誠實標示）：官方端點為「最新一期全市場快照」，無歷史參數；
重大訊息僅當日快照、非歷史查詢；MOPS 網站本身（法說/股東會/XBRL
等）不爬取、不繞登入/驗證碼，僅提供公開連結供人工查閱。
財報依產業分檔，本模組僅一般業（_ci），金融/保險/證券等產業 EPS
可能缺項；申報期間未申報公司不在檔內。抓取失敗回缺項，不編造。
環境變數 TQAI_DISABLE_OFFICIAL_FUNDAMENTALS=1 可停用（測試用）。
"""
import logging
import os
import time

logger = logging.getLogger(__name__)

LOGIC_VERSION = 105  # v2.9.98 t187ap45 真實欄位/排序修復＋平行載入

_TWSE = "https://openapi.twse.com.tw/v1"
_TPEX = "https://www.tpex.org.tw/openapi/v1"
_CACHE = {}
_TTL = 1800


def _num(value):
    try:
        if value in (None, "", "-", "--"):
            return None
        return float(str(value).replace(",", "").replace("%", ""))
    except (TypeError, ValueError):
        return None


def parse_valuation_rows(rows, *, code_key, pe_key, yield_key, pb_key, date_key="Date"):
    """純函數：估值快照列 -> {code: {...}}，供測試與解析共用。"""
    out = {}
    for r in rows or []:
        code = str(r.get(code_key, "")).strip()
        if not code:
            continue
        out[code] = {
            "pe_ratio": _num(r.get(pe_key)),
            "dividend_yield_pct": _num(r.get(yield_key)),
            "price_to_book": _num(r.get(pb_key)),
            "valuation_date": str(r.get(date_key, "")).strip() or None,
        }
    return out


def parse_revenue_rows(rows):
    """純函數：月營收彙總列（中文字段，上市/上櫃同格式）。"""
    out = {}
    for r in rows or []:
        code = str(r.get("公司代號", "")).strip()
        if not code:
            continue
        out[code] = {
            "name": str(r.get("公司名稱", "")).strip() or None,
            "revenue_month": str(r.get("資料年月", "")).strip() or None,
            "monthly_revenue_thousand": _num(r.get("營業收入-當月營收")),
            "revenue_mom_pct": _num(r.get("營業收入-上月比較增減(%)")),
            "revenue_yoy_pct": _num(r.get("營業收入-去年同月增減(%)")),
            "revenue_cum_yoy_pct": _num(r.get("累計營業收入-前期比較增減(%)")),
        }
    return out


def parse_eps_rows(rows, *, code_key="公司代號"):
    """純函數：綜合損益表列 -> 累計基本 EPS（一般業，YTD 口徑）。

    v2.9.78：官方損益表 EPS 為年初至今累計（第3季＝前三季合計），
    不是近四季 TTM；欄位同時給 eps_ytd 別名，呼叫端不得填入 eps_ttm。
    """
    out = {}
    for r in rows or []:
        code = str(r.get(code_key, "")).strip()
        if not code:
            continue
        out[code] = {
            "eps_basic_cumulative": _num(r.get("基本每股盈餘（元）")),
            "eps_ytd": _num(r.get("基本每股盈餘（元）")),
            "eps_year": str(r.get("年度", r.get("Year", ""))).strip() or None,
            "eps_season": str(r.get("季別", r.get("Season", ""))).strip() or None,
        }
    return out


def parse_material_info_rows(rows, *, code_key="公司代號", name_key="公司名稱"):
    """純函數：重大訊息列（t187ap04）-> {code: [訊息...]}（當日快照）。

    資料由各公司輸入後由公開資訊觀測站公佈；主旨欄位名含尾隨空白
    （TWSE 版「主旨 」），以 strip 後比對。
    """
    out = {}
    for r in rows or []:
        code = str(r.get(code_key, "")).strip()
        if not code:
            continue
        norm = {str(k).strip(): v for k, v in r.items()}
        out.setdefault(code, []).append({
            "date": str(norm.get("發言日期", "")).strip() or None,
            "time": str(norm.get("發言時間", "")).strip() or None,
            "name": str(norm.get(name_key, "")).strip() or None,
            "subject": str(norm.get("主旨", "")).strip() or None,
            "clause": str(norm.get("符合條款", "")).strip() or None,
            "fact_date": str(norm.get("事實發生日", "")).strip() or None,
        })
    return out


def parse_exdividend_rows(rows):
    """純函數：除權除息預告列（TWT48U_ALL）-> {code: {...}}。"""
    out = {}
    for r in rows or []:
        code = str(r.get("Code", "")).strip()
        if not code:
            continue
        out.setdefault(code, []).append({
            "name": str(r.get("Name", "")).strip() or None,
            "ex_date": str(r.get("Date", "")).strip() or None,
            "kind": str(r.get("Exdividend", "")).strip() or None,
            "cash_dividend": _num(r.get("CashDividend")),
            "stock_dividend_ratio": _num(r.get("StockDividendRatio")),
        })
    return out



def _dividend_policy_sort_key(norm):
    """股利分派列新舊排序鍵：董事會分派日 > 所屬期間迄日 > 年度/季別。

    2026-12-29 實測 t187ap45_L：2330 同股利年度 115 有第1~3季三列，
    期別皆為 "1"，季別在「股利所屬年(季)度」；舊版以 (年度, 期別)
    排序且 >= 後到者勝，誤取第1季 7 元而非第3季 9 元。
    """
    import re as _re

    def _digits(value):
        return _re.sub(r"\D", "", str(value or ""))

    board = ""
    for k, v in norm.items():
        if "分派日" in k and _digits(v):
            board = _digits(v)
            break
    period_end = _digits(str(norm.get("股利所屬期間") or "").split("~")[-1])
    try:
        year = int(_digits(norm.get("股利年度") or norm.get("年度")) or 0)
    except ValueError:
        year = 0
    season = str(norm.get("股利所屬年(季)度")
                 or norm.get("股利所屬年（季）度")
                 or norm.get("期別") or "")
    m = _re.search(r"第\s*([1-4])\s*季", season)
    quarter = int(m.group(1)) if m else (4 if "年度" in season else 0)
    return (board, period_end, year, quarter)


def parse_dividend_policy_rows(rows):
    """純函數：股利分派情形列（t187ap45）-> {code: 最新一期股利}。

    2026-12-29 實測 t187ap45_L 真實欄位（半形括號）：
    「股東配發-盈餘分配之現金股利(元/股)」、
    「股東配發-法定盈餘公積發放之現金(元/股)」、
    「股東配發-資本公積發放之現金(元/股)」三欄加總為現金股利；
    舊版只認含「現金股利」欄，漏法定/資本公積現金。轉增資配股欄
    不含「現金」不誤入，總金額欄（元）非元/股不誤入。
    t187ap45 無除息日欄（實測欄位清單確認），ex_date_policy 僅在
    來源列真有除息日欄時才填，否則 None 明示缺項、不編造。
    同代號多期以董事會分派日最新者為準；無現金股利列不寫入。
    """
    out = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        norm = {str(k).strip(): v for k, v in r.items()}
        code = str(norm.get("公司代號") or norm.get("SecuritiesCompanyCode")
                   or "").strip()
        if not code:
            continue
        cash_parts = []
        for k, v in norm.items():
            if "現金" in k and "元/股" in k and "總金額" not in k:
                n = _num(v)
                if n is not None:
                    cash_parts.append(n)
        if not cash_parts:
            continue
        ex_date = None
        for k, v in norm.items():
            if "除息" in k and "日" in k and str(v or "").strip():
                ex_date = str(v).strip()
                break
        year = str(norm.get("股利年度") or norm.get("年度") or "").strip()
        period = str(norm.get("股利所屬年(季)度")
                     or norm.get("股利所屬年（季）度")
                     or norm.get("期別") or "").strip()
        board_date = None
        for k, v in norm.items():
            if "分派日" in k and str(v or "").strip():
                board_date = str(v).strip()
                break
        key = _dividend_policy_sort_key(norm)
        prev = out.get(code)
        if prev is None or key >= prev["_sort_key"]:
            out[code] = {
                "cash_dividend_policy": round(sum(cash_parts), 4),
                "dividend_year": year or None,
                "dividend_period": period or None,
                "dividend_board_date": board_date,
                "ex_date_policy": ex_date,
                "dividend_policy_source": "官方股利分派情形 t187ap45",
                "_sort_key": key,
            }
    for v in out.values():
        v.pop("_sort_key", None)
    return out


def _load_dividend_policy_all():
    merged = {}
    for url in (f"{_TWSE}/opendata/t187ap45_L",
                f"{_TPEX}/mopsfin_t187ap45_O"):
        try:
            for k, v in parse_dividend_policy_rows(_fetch_json(url)).items():
                merged.setdefault(k, v)
        except Exception as _exc:  # 單邊失敗保留另一邊，但留痕防靜默全缺
            logger.warning("dividend policy partial failure %s: %s: %s",
                           url, type(_exc).__name__, _exc)
    return merged

def _fetch_json(url, timeout=20):
    import requests
    resp = requests.get(url, timeout=timeout,
                        headers={"User-Agent": "TQAI/2.9.78 (official open data)"})
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


_EMPTY_CACHE_TTL = 60  # 空結果只短暫快取，避免一次逾時毒化 30 分鐘


def _cached(key, loader):
    now = time.time()
    hit = _CACHE.get(key)
    if hit:
        ttl = hit[2] if len(hit) > 2 else _TTL
        if now - hit[0] < ttl:
            return hit[1]
    try:
        value = loader()
    except Exception:
        value = {}
    _CACHE[key] = (now, value, _TTL if value else _EMPTY_CACHE_TTL)
    return value



def _load_valuation_all():
    """上市＋上櫃估值全表合併（上市優先）；單邊失敗保留另一邊。"""
    merged = {}
    try:
        merged.update(parse_valuation_rows(
            _fetch_json(f"{_TWSE}/exchangeReport/BWIBBU_ALL"),
            code_key="Code", pe_key="PEratio",
            yield_key="DividendYield", pb_key="PBratio"))
    except Exception as _exc:  # 單邊失敗保留另一邊，但留痕防半市場靜默
        logger.warning("official fundamentals partial failure: %s: %s",
                       type(_exc).__name__, _exc)
    try:
        for k, v in parse_valuation_rows(
                _fetch_json(f"{_TPEX}/tpex_mainboard_peratio_analysis"),
                code_key="SecuritiesCompanyCode", pe_key="PriceEarningRatio",
                yield_key="YieldRatio", pb_key="PriceBookRatio").items():
            merged.setdefault(k, v)
    except Exception as _exc:  # 單邊失敗保留另一邊，但留痕防半市場靜默
        logger.warning("official fundamentals partial failure: %s: %s",
                       type(_exc).__name__, _exc)
    return merged


def _load_exdividend_all():
    try:
        return parse_exdividend_rows(
            _fetch_json(f"{_TWSE}/exchangeReport/TWT48U_ALL"))
    except Exception:
        return {}


def _disabled():
    return os.environ.get("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS") == "1"


def get_valuation_snapshot_all() -> dict:
    """全市場估值快照 {code: {pe_ratio, dividend_yield_pct,
    price_to_book, valuation_date}}（v2.9.95，供每日累積分位歷史）。

    重用與單檔查詢相同的 _cached("valuation") 快取，不重複抓取；
    停用/抓取失敗回 {}，呼叫端明示缺項不編造。
    """
    if _disabled():
        return {}
    value = _cached("valuation", _load_valuation_all)
    # v2.10.5：快取估值日期落後台北今日且已過 15:00 公布寬限時，
    # 繞過 30 分鐘模組快取重抓（官方表盤後更新時間不固定，
    # 舊快取會讓快照停在前一日）；重抓仍舊日期則保留並明示。
    try:
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _ZI
        _now = _dt.now(_ZI("Asia/Taipei"))
        _dates = [str(v.get("valuation_date") or "") for v in value.values()
                  if isinstance(v, dict)]
        _maxd = max(_dates) if _dates else ""
        _today_roc = f"{_now.year - 1911}{_now:%m%d}"
        if _now.hour >= 15 and _maxd and _maxd < _today_roc:
            _hit = _CACHE.get("valuation")
            if not _hit or time.time() - _hit[0] >= 600:
                fresh = _load_valuation_all()
                if fresh:
                    _CACHE["valuation"] = (time.time(), fresh, _TTL)
                    return fresh
    except Exception:
        logger.exception("valuation stale-cache refresh check failed")
    return value


def get_exdividend_all() -> dict:
    """除權除息預告全表 {code: [event,...]}（v2.9.95，供事件行事曆）。

    重用 _cached("exdividend") 快取；停用/失敗回 {} 明示缺項。
    """
    if _disabled():
        return {}
    return _cached("exdividend", _load_exdividend_all)


def get_official_fundamentals(code: str) -> dict:
    """回傳單檔官方基本面補強欄位；無資料回 {'status': 'unavailable'}。"""
    if os.environ.get("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS") == "1":
        return {"status": "unavailable", "reason": "disabled"}
    code = str(code).strip().upper().replace(".TW", "").replace(".TWO", "")

    _valuation = _load_valuation_all

    def _revenue():
        merged = {}
        for url in (f"{_TWSE}/opendata/t187ap05_L", f"{_TPEX}/mopsfin_t187ap05_O"):
            try:
                for k, v in parse_revenue_rows(_fetch_json(url)).items():
                    merged.setdefault(k, v)
            except Exception:
                logger.exception("月營收官方表抓取失敗：%s", url)
                continue
        return merged

    def _eps():
        merged = {}
        try:
            merged.update(parse_eps_rows(_fetch_json(f"{_TWSE}/opendata/t187ap06_L_ci")))
        except Exception:
            logger.exception("官方基本面表抓取失敗（EPS/重大訊息）")
        try:
            for k, v in parse_eps_rows(
                    _fetch_json(f"{_TPEX}/mopsfin_t187ap06_O_ci"),
                    code_key="SecuritiesCompanyCode").items():
                merged.setdefault(k, v)
        except Exception:
            logger.exception("官方基本面表抓取失敗（EPS/重大訊息）")
        return merged

    def _material():
        merged = {}
        try:
            merged.update(parse_material_info_rows(
                _fetch_json(f"{_TWSE}/opendata/t187ap04_L")))
        except Exception:
            logger.exception("官方基本面表抓取失敗（EPS/重大訊息）")
        try:
            for k, v in parse_material_info_rows(
                    _fetch_json(f"{_TPEX}/mopsfin_t187ap04_O"),
                    code_key="SecuritiesCompanyCode",
                    name_key="CompanyName").items():
                merged.setdefault(k, v)
        except Exception:
            logger.exception("官方基本面表抓取失敗（EPS/重大訊息）")
        return merged

    _exdiv = _load_exdividend_all

    # v2.9.98：六個官方全表平行抓取。串行時 TPEx 多端點各逾時 20 秒
    # 累積可逾 90 秒（2026-12-29 本機實測 94.7 秒），雲端個股頁
    # 基本面快照等不到股利分派補源；平行後上限約單一端點逾時。
    _loaders = (("valuation", _valuation), ("revenue", _revenue),
                ("eps", _eps), ("material_info", _material),
                ("exdividend", _exdiv),
                ("dividend_policy", _load_dividend_policy_all))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(_loaders)) as _pool:
        _loaded = dict(zip((k for k, _ in _loaders),
                           _pool.map(lambda kv: _cached(kv[0], kv[1]),
                                     _loaders)))
    result = {}
    result.update(_loaded["valuation"].get(code, {}))
    result.update(_loaded["revenue"].get(code, {}))
    result.update(_loaded["eps"].get(code, {}))
    _mat = _loaded["material_info"].get(code)
    if _mat:
        result["material_info_today"] = _mat
    _ex = _loaded["exdividend"].get(code)
    if _ex:
        result["exdividend_forecast"] = _ex
    _pol = _loaded["dividend_policy"].get(code)
    if _pol:
        result.update(_pol)
    result = {k: v for k, v in result.items() if v is not None}
    if not result:
        return {"status": "unavailable", "reason": "官方快照無此代碼或抓取失敗"}
    result["status"] = "ok"
    result["source"] = "TWSE/TPEx 官方 OpenAPI 快照（估值/月營收/一般業損益表/重大訊息/除權息預告；重大訊息為公開資訊觀測站資料，由各公司輸入）"
    return result
