# -*- coding: utf-8 -*-
"""盤後籌碼報告（v2.9.56 新增、v2.9.58 驗證防呆，原創實作）。

以 TWSE / TPEx / TAIFEX 官方公開資料計算：指數（含櫃買指數）、台指期
與期現價差、三大法人現貨金額與期貨淨部位、前五大/前十大交易人淨部位、
散戶指標、PC ratio、VIX（臺指選擇權波動率指數）、類股資金占比。
抓不到的項目列入 missing 標示缺項，不編造、不抄襲任何期貨商報告。
歷史累積存入 DB 表 chip_daily_history（date + JSON payload）。

v2.9.60 口徑收斂：
- PC ratio 單一來源在本模組（fetch_pc_ratio / fetch_pc_ratio_history，
  TAIFEX 官方「臺指選擇權 Put/Call 比」表，口徑見 PC_RATIO_CALIBER）；
  options_engine 總經頁改呼叫同一函數，不再自抓自算。
  2026-12-24 實抓驗證：賣權未平倉 57,700 / 買權 96,253 = 59.95%，
  與選擇權每日行情 CSV 逐履約價加總完全一致。
- 櫃買指數（TPEx 官方月查詢 JSON）、前五大/前十大交易人
  （TAIFEX 大額交易人下載，TX 所有月份合計 999999、交易人類別 0）、
  VIX（TAIFEX 每日收盤下載檔，Daily Index 欄）補齊，不再硬編缺項。
  2026-12-24 實抓：櫃買 290.22（+0.28，+0.10%）、前五大 +28,508 口、
  前十大 +14,343 口、VIX 37.88，皆與儀表板/推播已知值一致。
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
from datetime import date, timedelta

import requests

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "Mozilla/5.0"}

# PC ratio 單一口徑（盤後報告、總經頁、儀表板/推播共用此定義）
PC_RATIO_CALIBER = ("TXO 所有月份（含週契約）Put/Call 未平倉比（%）"
                    "＝賣權未平倉量÷買權未平倉量×100；"
                    "成交量比之成交量含一般＋盤後時段")
PC_RATIO_URL = "https://www.taifex.com.tw/cht/3/pcRatioExcel"
TPEX_INDEX_URL = "https://www.tpex.org.tw/www/zh-tw/indexInfo/inx"
LARGE_TRADERS_URL = "https://www.taifex.com.tw/cht/3/largeTraderFutDown"
# VIX 每日收盤檔（月檔；官方僅保留近約 3 個月，逾窗抓不到標 missing）
VIX_DAILY_URL = ("https://www.taifex.com.tw/file/taifex/Dailydownload/"
                 "vix/log2data_eng/{yyyymm}new.txt")
SECTOR_GROUPS = {
    "半導體": ["半導體業"],
    "電子零組件": ["電子零組件業"],
    "電腦及週邊": ["電腦及週邊設備業"],
    "通信網路及光電": ["通信網路業", "光電業"],
    "金融保險": ["金融保險業"],
    "航運與運輸": ["航運業", "運輸業"],
}


def _num(text) -> float:
    try:
        return float(str(text).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _get(session, url, params=None, timeout=10, headers=None):
    """GET 官方端點；連線中斷（IncompleteRead 等）重試一次再放棄。

    2026-12-28 實抓 TAIFEX futContractsDateDown 曾回傳截斷內容，
    單次失敗就標 missing 會讓報告無謂缺項，故重試一次（間隔 1 秒）。
    """
    import time
    sess = session or requests
    for attempt in range(2):
        try:
            resp = sess.get(url, params=params,
                            headers={**HEADERS, **(headers or {})}, timeout=timeout)
            resp.raise_for_status()
            _ = resp.content  # 觸發完整讀取，截斷在此拋錯以便重試
            return resp
        except requests.exceptions.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if attempt or status in (403, 429):  # 被節流/挑戰時不重試加重；逾時/5xx 重試一次
                raise
            time.sleep(1.0)


# ---------- 純解析函式（可單元測試） ----------
def parse_bfi82u(payload: dict, expected_date: str | None = None) -> dict:
    """三大法人買賣金額（元）→ 億。官方可能事後修正，以抓取當下值為準。

    v2.9.58 防呆：驗證 stat/日期/欄位名，依欄位名取買賣差額，
    且買賣金額量級須合理（單日法人買進不可能達數兆），
    避免累計口徑或錯欄位被當單日顯示（雲端曾出現外資 -5,970 億）。
    """
    if payload.get("stat") not in (None, "OK"):
        raise ValueError(f"BFI82U stat={payload.get('stat')}")
    if expected_date and payload.get("date") not in (None, expected_date):
        raise ValueError(f"BFI82U date {payload.get('date')} != {expected_date}")
    fields = payload.get("fields") or ["單位名稱", "買進金額", "賣出金額", "買賣差額"]
    try:
        i_buy, i_sell, i_diff = (fields.index("買進金額"), fields.index("賣出金額"),
                                 fields.index("買賣差額"))
    except ValueError as exc:
        raise ValueError(f"BFI82U fields unexpected: {fields}") from exc
    out = {"foreign": None, "trust": None, "dealer": None, "total": None}
    dealer = 0.0
    for row in payload.get("data", []):
        buy, sell = _num(row[i_buy]), _num(row[i_sell])
        if max(buy, sell) > 2e12:  # 單日單一法人買賣逾 2 兆必為累計口徑
            raise ValueError("BFI82U amount out of single-day range (cumulative?)")
        name, diff = str(row[0]), _num(row[i_diff]) / 1e8
        if abs(_num(row[i_diff]) - (buy - sell)) > 1e6:
            raise ValueError("BFI82U diff != buy-sell")
        if name.startswith("自營商"):
            dealer += diff
        elif name == "投信":
            out["trust"] = round(diff, 2)
        elif name.startswith("外資及陸資(不含"):
            out["foreign"] = round(diff, 2)
        elif name == "合計":
            out["total"] = round(diff, 2)
    if dealer:
        out["dealer"] = round(dealer, 2)
    parts = [out[k] for k in ("foreign", "trust", "dealer")]
    if out["total"] is not None and all(v is not None for v in parts):
        if abs(sum(parts) - out["total"]) > 0.5:
            raise ValueError("BFI82U parts do not sum to total")
    return out


def parse_tpex_inst_summary(payload: dict, expected_roc_date: str | None = None) -> dict:
    """上櫃三大法人買賣金額彙總（元）→ 億。TPEx 官方 summary 表。

    列名含全形空白縮排子項（外資不含自營/自營自行/避險），只取合計列：
    外資及陸資合計、投信、自營商合計、三大法人合計*。驗證買賣超=
    買進-賣出、合計=三者加總，不符拋 ValueError 標缺項不硬湊。
    2026-12-24 實抓：外資 +63.70、投信 -57.31、自營 +3.51、合計 +9.90 億。
    """
    tables = payload.get("tables") or []
    if not tables:
        raise ValueError("TPEx summary no tables")
    table = tables[0]
    if expected_roc_date and table.get("date") not in (None, expected_roc_date):
        raise ValueError(f"TPEx summary date {table.get('date')} != {expected_roc_date}")
    fields = [str(f).strip() for f in table.get("fields") or []]
    try:
        i_buy = next(i for i, f in enumerate(fields) if f.startswith("買進金額"))
        i_sell = next(i for i, f in enumerate(fields) if f.startswith("賣出金額"))
        i_diff = next(i for i, f in enumerate(fields) if f.startswith("買賣超"))
    except StopIteration as exc:
        raise ValueError(f"TPEx summary fields unexpected: {fields}") from exc
    want = {"外資及陸資合計": "foreign", "投信": "trust",
            "自營商合計": "dealer", "三大法人合計*": "total",
            "三大法人合計": "total"}
    out = {"foreign": None, "trust": None, "dealer": None, "total": None}
    for row in table.get("data", []):
        name = str(row[0]).strip()
        if name not in want:
            continue
        buy, sell, diff = _num(row[i_buy]), _num(row[i_sell]), _num(row[i_diff])
        if max(buy, sell) > 2e12:
            raise ValueError("TPEx summary amount out of single-day range")
        if abs((buy - sell) - diff) > 1e6:
            raise ValueError("TPEx summary diff != buy-sell")
        out[want[name]] = round(diff / 1e8, 2)
    parts = [out[k] for k in ("foreign", "trust", "dealer")]
    if out["total"] is not None and all(v is not None for v in parts):
        if abs(sum(parts) - out["total"]) > 0.5:
            raise ValueError("TPEx summary parts do not sum to total")
    if out["foreign"] is None:
        raise ValueError("TPEx summary no foreign row")
    return out


def combine_inst_cash(listed: dict, otc: dict) -> dict:
    """上市+上櫃法人現貨金額（億）逐項加總；任一缺項該項為 None。"""
    out = {}
    for k in ("foreign", "trust", "dealer", "total"):
        a, b = (listed or {}).get(k), (otc or {}).get(k)
        out[k] = round(a + b, 2) if a is not None and b is not None else None
    return out


def parse_mi_turnover(payload: dict) -> float | None:
    """MI_INDEX type=MS 大盤統計「總計(1~15)」成交金額（元）→ 億。"""
    for table in payload.get("tables", []):
        for row in table.get("data", []):
            if str(row[0]).strip().startswith("總計"):
                return round(_num(row[1]) / 1e8, 2)
    return None


def parse_mi_index(payload: dict) -> dict:
    """MI_INDEX 價格指數表 → 加權/電子/金融收盤與漲跌%。"""
    want = {"發行量加權股價指數": "taiex", "電子工業類指數": "electronics",
            "金融保險類指數": "financial"}
    out = {}
    for table in payload.get("tables", []):
        for row in table.get("data", []):
            key = want.get(str(row[0]).strip())
            if key:
                out[key] = {"close": _num(row[1]), "pct": _num(row[4])}
    return out


def parse_fut_contracts_csv(text: str) -> dict:
    """TAIFEX 三大法人期貨未平倉淨額（口）：{身份別: 淨額, 身份別_long/short}。"""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        who = (row.get("身份別") or "").strip()
        who = "外資" if who.startswith("外資") else who
        if who:
            out[who] = int(_num(row.get("多空未平倉口數淨額")))
            out[who + "_long"] = int(_num(row.get("多方未平倉口數")))
            out[who + "_short"] = int(_num(row.get("空方未平倉口數")))
    return out


def parse_fut_daily_csv(text: str, contract: str) -> dict:
    """TAIFEX 期貨每日行情：近月（一般時段、最早到期）收盤與未沖銷。"""
    rows = [r for r in csv.DictReader(io.StringIO(text))
            if (r.get("契約") or "").strip() == contract
            and (r.get("交易時段") or "一般").strip() == "一般"
            and "/" not in (r.get("到期月份(週別)") or "")]
    if not rows:
        return {}
    rows.sort(key=lambda r: (r.get("到期月份(週別)") or "").strip())
    near = rows[0]
    return {"close": _num(near.get("收盤價")), "pct": _num(near.get("漲跌%")),
            "open_interest": int(sum(_num(r.get("未沖銷契約數")) for r in rows)),
            "contract_month": (near.get("到期月份(週別)") or "").strip()}


def parse_opt_pc_detail(text: str) -> dict | None:
    """選擇權每日行情 CSV 逐履約價加總的 PC 明細（交叉驗證用）。

    未平倉只計一般時段（盤後時段未沖銷欄為空）；成交量計一般＋盤後，
    與 TAIFEX Put/Call 比表口徑一致（2026-12-24 兩邊數字完全相同）。
    正式顯示走 fetch_pc_ratio() 單一來源，本函數僅供驗證/後備比對。
    """
    put_oi = call_oi = put_vol = call_vol = 0.0
    for row in csv.DictReader(io.StringIO(text)):
        cp = (row.get("買賣權") or "").strip()
        if cp not in ("賣權", "買權"):
            continue
        vol = _num(row.get("成交量"))
        oi = _num(row.get("未沖銷契約數")) \
            if (row.get("交易時段") or "一般").strip() == "一般" else 0.0
        if cp == "賣權":
            put_oi, put_vol = put_oi + oi, put_vol + vol
        else:
            call_oi, call_vol = call_oi + oi, call_vol + vol
    if not call_oi:
        return None
    return {"put_oi": int(put_oi), "call_oi": int(call_oi),
            "pc_ratio": round(put_oi / call_oi * 100, 2),
            "put_volume": int(put_vol), "call_volume": int(call_vol),
            "pc_volume_ratio": round(put_vol / call_vol * 100, 2)
            if call_vol else None}


def parse_opt_pc_ratio(text: str) -> float | None:
    """TXO 所有月份 Put/Call 未平倉比（%）；口徑見 PC_RATIO_CALIBER。"""
    detail = parse_opt_pc_detail(text)
    return detail["pc_ratio"] if detail else None


def parse_pc_ratio_html(text: str) -> list[dict]:
    """TAIFEX「臺指選擇權 Put/Call 比」表 → 由舊到新的每日明細。

    比率一律以賣權/買權原始口數重算，並與表上比率交叉驗證
    （容差 0.02 個百分點），欄位/量級異常拋 ValueError 不硬湊。
    每列：{date(ISO), put_volume, call_volume, pc_volume_ratio,
           put_oi, call_oi, pc_ratio}（口、%）。
    """
    if "賣權未平倉量" not in text or "買權未平倉量" not in text:
        raise ValueError("pcRatio table header unexpected")
    rows = []
    for cells in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I):
        vals = [re.sub(r"<[^>]+>", "", c).strip()
                for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>",
                                    cells, flags=re.S | re.I)]
        if len(vals) != 7 or not re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", vals[0]):
            continue
        y, m, d = (int(x) for x in vals[0].split("/"))
        put_vol, call_vol, vol_pct = _num(vals[1]), _num(vals[2]), _num(vals[3])
        put_oi, call_oi, oi_pct = _num(vals[4]), _num(vals[5]), _num(vals[6])
        if not (0 < call_oi < 5e6 and 0 <= put_oi < 5e6 and call_vol > 0):
            raise ValueError(f"pcRatio magnitude unexpected: {vals}")
        pc_ratio = round(put_oi / call_oi * 100, 2)
        pc_vol = round(put_vol / call_vol * 100, 2)
        if abs(pc_ratio - oi_pct) > 0.02 or abs(pc_vol - vol_pct) > 0.02:
            raise ValueError(f"pcRatio recompute mismatch: {vals}")
        rows.append({"date": date(y, m, d).isoformat(),
                     "put_volume": int(put_vol), "call_volume": int(call_vol),
                     "pc_volume_ratio": pc_vol,
                     "put_oi": int(put_oi), "call_oi": int(call_oi),
                     "pc_ratio": pc_ratio})
    if not rows:
        raise ValueError("pcRatio table has no data rows")
    return sorted(rows, key=lambda r: r["date"])


def fetch_pc_ratio_history(start: date, end: date, session=None) -> list[dict]:
    """官方 Put/Call 比歷史（單一來源；options_engine 亦呼叫此函數）。"""
    text = _get(session, PC_RATIO_URL,
                {"queryStartDate": start.strftime("%Y/%m/%d"),
                 "queryEndDate": end.strftime("%Y/%m/%d")}).text
    return parse_pc_ratio_html(text)


def fetch_pc_ratio(day: date, session=None) -> dict | None:
    """單日 PC 明細；該日非交易日/官方無資料回 None（不拿別日冒充）。"""
    for row in fetch_pc_ratio_history(day, day, session=session):
        if row["date"] == day.isoformat():
            return row
    return None


def parse_tpex_index(payload: dict, expected_date: str) -> dict:
    """TPEx 櫃買指數月查詢 JSON → 指定日 {close, change, pct, open, high, low}。

    expected_date 為 ISO 日期；找不到該日（假日/未公布）拋 ValueError。
    pct 以漲跌點數回推昨收計算，與官方漲跌幅一致（290.22/+0.28→+0.10%）。
    """
    if payload.get("stat") not in (None, "ok", "OK"):
        raise ValueError(f"TPEx index stat={payload.get('stat')}")
    want = expected_date.replace("-", "/")
    for table in payload.get("tables", []):
        fields = [str(f).strip() for f in table.get("fields", [])]
        if "收市" not in fields or "日期" not in fields:
            continue
        idx = {n: i for i, n in enumerate(fields)}
        for row in table.get("data", []):
            if str(row[idx["日期"]]).strip() != want:
                continue
            close = _num(row[idx["收市"]])
            change = _num(row[idx["漲/跌"]]) if "漲/跌" in idx else 0.0
            high = _num(row[idx["最高"]]) if "最高" in idx else close
            low = _num(row[idx["最低"]]) if "最低" in idx else close
            if not (10 < close < 5000) or not (low - 0.01 <= close <= high + 0.01):
                raise ValueError(f"TPEx index magnitude unexpected: {row}")
            prev = close - change
            return {"close": close, "change": change,
                    "pct": round(change / prev * 100, 2) if prev else None,
                    "open": _num(row[idx["開市"]]) if "開市" in idx else None,
                    "high": high, "low": low}
    raise ValueError(f"TPEx index has no row for {expected_date}")


def parse_large_traders_csv(text: str, expected_date: str) -> dict:
    """TAIFEX 大額交易人未沖銷部位 → 臺股期貨前五大/前十大淨部位（口）。

    口徑：商品 TX（臺股期貨，TX+MTX/4+TMF/20 換算）、到期月份 999999
    （所有月份合計）、交易人類別 0（所有交易人）。expected_date 為
    YYYY/MM/DD。淨部位＝買方－賣方，並驗證前十大涵蓋前五大等量級關係。
    """
    for row in csv.DictReader(io.StringIO(text)):
        if (row.get("日期") or "").strip() != expected_date:
            continue
        if (row.get("商品(契約)") or "").strip() != "TX":
            continue
        if (row.get("到期月份(週別)") or "").strip() != "999999":
            continue
        if (row.get("交易人類別") or "").strip() != "0":
            continue
        top5_long = int(_num(row.get("前五大交易人買方")))
        top5_short = int(_num(row.get("前五大交易人賣方")))
        top10_long = int(_num(row.get("前十大交易人買方")))
        top10_short = int(_num(row.get("前十大交易人賣方")))
        oi = int(_num(row.get("全市場未沖銷部位數")))
        if not (0 < oi < 2_000_000 and top10_long >= top5_long >= 0
                and top10_short >= top5_short >= 0
                and top10_long <= oi and top10_short <= oi):
            raise ValueError(f"large traders magnitude unexpected: {row}")
        return {"top5_net": top5_long - top5_short,
                "top10_net": top10_long - top10_short,
                "top5_long": top5_long, "top5_short": top5_short,
                "top10_long": top10_long, "top10_short": top10_short,
                "open_interest": oi, "contract": "TX",
                "scope": "所有月份合計；TX+MTX/4+TMF/20 換算口數"}
    raise ValueError(f"large traders has no TX all-months row for {expected_date}")


def parse_vix_daily(text: str, expected_ymd: str) -> dict:
    """TAIFEX VIX 每日收盤月檔 → 指定日 {close, last_1min_avg, date}。

    close 取 Daily Index 欄（儀表板/推播口徑；2026-12-24 為 37.88，
    最後 1 分鐘均值 37.89 另列 last_1min_avg）。逾官方保留窗會拿到
    404 頁面，表頭驗證不過即拋 ValueError，由呼叫端標 missing。
    """
    if "Daily Index" not in text:
        raise ValueError("VIX daily file header unexpected (out of window?)")
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == expected_ymd:
            close, avg = _num(parts[2]), _num(parts[3])
            if not (5 < close < 200 and 5 < avg < 200):
                raise ValueError(f"VIX magnitude unexpected: {line}")
            return {"close": close, "last_1min_avg": avg,
                    "date": f"{expected_ymd[:4]}-{expected_ymd[4:6]}-{expected_ymd[6:]}"}
    raise ValueError(f"VIX daily file has no row for {expected_ymd}")


def retail_indicator(total_oi: float, inst_long: float, inst_short: float) -> float | None:
    """散戶指標 =（散戶多單-散戶空單）/全市場未平倉×100%。"""
    if not total_oi:
        return None
    return round(((total_oi - inst_long) - (total_oi - inst_short)) / total_oi * 100, 2)


def sector_shares(trade_rows: list[dict], industry_map: dict) -> list[dict]:
    """上市成交金額依產業分組占比（排除 ETF/無產業別歸其他）。"""
    totals, grand = {}, 0.0
    for r in trade_rows:
        code = str(r.get("code", "")).strip()
        value = _num(r.get("value"))
        if value <= 0:
            continue
        if code not in industry_map:
            continue  # ETF/未分類不計入類股占比分母
        industry = industry_map.get(code, "")
        group = next((g for g, inds in SECTOR_GROUPS.items() if industry in inds), None)
        if group is None:
            group = "傳統產業" if industry and "電子" not in industry else "其他類股"
        totals[group] = totals.get(group, 0.0) + value
        grand += value
    if not grand:
        return []
    order = list(SECTOR_GROUPS) + ["傳統產業", "其他類股"]
    return [{"name": g, "share": round(totals.get(g, 0.0) / grand * 100, 2)}
            for g in order if totals.get(g)]


# ---------- 歷史趨勢（v2.9.82 儀表板四圖＋近10日表） ----------
RETAIL_CALIBER = ("散戶指標為推估值：散戶多單＝全市場未平倉－三大法人多單、"
                  "散戶空單＝全市場未平倉－三大法人空單，指標＝（散戶多單－散戶空單）"
                  "÷全市場未平倉×100%（小台 MTX／微台 TMF 分列）；非官方直接統計")
SECTOR_GROUP_CALIBER = ("類股資金占比分組：半導體/電子零組件/電腦及週邊/通信網路及光電/"
                        "金融保險/航運與運輸/傳統產業/其他類股（上市成交金額、排除 ETF 與"
                        "無產業別）；與儀表板 8 類股分組概念相同但歸類細節可能不同，"
                        "跨來源比較須註明分組差異")
CHIP_HISTORY_FIELDS = (
    ("foreign_futures", "外資期貨淨部位(口)"),
    ("retail_mtx", "小台散戶多空比(%)"),
    ("vix", "VIX"),
    ("semiconductor_share", "半導體資金占比(%)"),
)


def _history_value(report: dict, key: str):
    if key == "foreign_futures":
        return (report.get("inst_futures") or {}).get("foreign")
    if key == "retail_mtx":
        return (report.get("retail") or {}).get("mtx")
    if key == "vix":
        return report.get("vix")
    if key == "semiconductor_share":
        for row in report.get("sectors") or []:
            if row.get("name") == "半導體":
                return row.get("share")
        return None
    return report.get(key)


def chip_history_series(history: list[dict]) -> dict:
    """chip_daily_history payload → 儀表板四圖序列（依日期排序）。

    欄位缺失保留 None 斷點並計有效筆數，不補值、不以 0 冒充；
    valid<2 的欄位列入 accumulating，UI 明示累積中不畫假趨勢。"""
    hist = sorted((h for h in history or [] if h.get("date")),
                  key=lambda h: h["date"])
    series, valid, accumulating = {}, {}, []
    for key, label in CHIP_HISTORY_FIELDS:
        values = [_history_value(h, key) for h in hist]
        series[key] = {"label": label,
                       "points": [{"日期": h["date"], label: v}
                                  for h, v in zip(hist, values)]}
        valid[key] = sum(1 for v in values if v is not None)
        if valid[key] < 2:
            accumulating.append(label)
    return {"dates": [h["date"] for h in hist], "days": len(hist),
            "series": series, "valid_counts": valid, "accumulating": accumulating}


def chip_history_table(history: list[dict], days: int = 10) -> list[dict]:
    """近 N 日歷史表（新到舊）；缺欄位明示「缺項」，不估計。"""
    hist = sorted((h for h in history or [] if h.get("date")),
                  key=lambda h: h["date"])[-days:]
    rows = []
    for h in reversed(hist):
        def _v(key):
            v = _history_value(h, key)
            return v if v is not None else "缺項"
        total = (h.get("inst_cash_combined") or {}).get("total")
        rows.append({"日期": h["date"],
                     "外資期貨淨部位(口)": _v("foreign_futures"),
                     "小台散戶(%)": _v("retail_mtx"),
                     "VIX": _v("vix"),
                     "半導體占比(%)": _v("semiconductor_share"),
                     "PC ratio(未平倉%)": h.get("pc_ratio")
                     if h.get("pc_ratio") is not None else "缺項",
                     "三大法人現貨合計(億,上市+上櫃)": total
                     if total is not None else "缺項"})
    return rows


def sector_share_deltas(sectors: list[dict], history: list[dict],
                        report_date: str | None = None, window: int = 5) -> list[dict]:
    """類股占比 vs 前 window 日平均（pp）；歷史不足明示缺項不估計。

    history 含當日 payload 時以 report_date 排除當日，避免自己比自己。"""
    prior = sorted((h for h in history or []
                    if h.get("date") and h["date"] != report_date),
                   key=lambda h: h["date"])[-window:]
    out = []
    for row in sectors or []:
        name, share = row.get("name"), row.get("share")
        past = [next((s.get("share") for s in h.get("sectors") or []
                      if s.get("name") == name), None) for h in prior]
        past = [v for v in past if v is not None]
        delta = (round(share - sum(past) / len(past), 2)
                 if share is not None and len(past) == window else None)
        out.append({"類股": name, "資金占比(%)": share,
                    f"較前{window}日平均(pp)": delta if delta is not None else "缺項",
                    "比較天數": f"{len(past)}/{window}"})
    return out


# ---------- DB 歷史累積 ----------
def _db_path(db_path=None):
    return db_path or os.environ.get("TQAI_DB_PATH") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tqai.db")


def save_chip_history(report: dict, db_path=None) -> None:
    path = _db_path(db_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS chip_daily_history "
                     "(date TEXT PRIMARY KEY, payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT OR REPLACE INTO chip_daily_history(date, payload) VALUES (?, ?)",
                     (report["date"], json.dumps(report, ensure_ascii=False)))


def load_chip_history(days: int = 60, db_path=None) -> list[dict]:
    path = _db_path(db_path)
    if not os.path.exists(path):
        return []
    try:
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS chip_daily_history "
                         "(date TEXT PRIMARY KEY, payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            rows = conn.execute("SELECT payload FROM chip_daily_history ORDER BY date DESC LIMIT ?",
                                (days,)).fetchall()
        return [json.loads(r[0]) for r in reversed(rows)]
    except Exception:
        logger.exception("load_chip_history failed")
        return []


# ---------- 組裝報告 ----------
def _industry_map() -> dict:
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    out = {}
    try:
        with open(seed, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if str(row.get("is_etf")) != "1":
                    out[str(row["code"]).strip()] = (row.get("industry") or "").strip()
    except Exception:
        logger.exception("seed directory read failed")
    return out


def fetch_chip_report(day: date, session=None) -> dict:
    """組裝單日盤後籌碼報告；各區塊獨立 try，失敗列 missing 不編造。"""
    report = {"date": day.isoformat(), "indices": {}, "futures": {}, "inst_cash": {},
              "inst_cash_otc": {}, "inst_cash_combined": {},
              "inst_cash_caliber": ("上市=TWSE BFI82U 集中市場、上櫃=TPEx 三大法人"
                                    "買賣金額彙總、合計=上市+上櫃；官方盤後統計"
                                    "可能事後修正（如 2026-12-24 上市投信初報"
                                    " -27.09 億、晚間修正 -49.90 億），以抓取當下"
                                    "最終統計為準"),
              "inst_futures": {}, "retail": {}, "sectors": [], "missing": [],
              "missing_reasons": {},
              "pc_ratio": None, "pc_detail": {}, "pc_ratio_caliber": PC_RATIO_CALIBER,
              "large_traders": {}, "vix": None, "vix_detail": {},
              "sources": "TWSE/TPEx/TAIFEX 官方公開資料"}
    ymd, slash = day.strftime("%Y%m%d"), day.strftime("%Y/%m/%d")

    def section(name, fn):
        try:
            fn()
        except Exception as exc:
            logger.exception("chip report section %s failed", name)
            report["missing"].append(name)
            # v2.9.63：缺項明示原因（雲端上櫃欄曾全 None 無從判讀）；
            # 只給分類+狀態碼，不洩漏完整例外堆疊到畫面。
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status:
                reason = f"官方端點 HTTP {status}（可能節流/未公布）"
            elif "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
                reason = "官方端點逾時（雲端較慢，已重試）"
            elif isinstance(exc, ValueError):
                reason = f"官方資料驗證未過：{str(exc)[:80]}"
            else:
                reason = f"抓取失敗（{type(exc).__name__}）"
            report["missing_reasons"][name] = reason

    def _indices():
        payload = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                       {"date": ymd, "type": "IND", "response": "json"}).json()
        report["indices"].update(parse_mi_index(payload))
        if "taiex" not in report["indices"]:
            raise ValueError("no taiex")

    def _cash():
        payload = _get(session, "https://www.twse.com.tw/rwd/zh/fund/BFI82U",
                       {"dayDate": ymd, "type": "day", "response": "json"}).json()
        report["inst_cash"] = parse_bfi82u(payload, expected_date=ymd)
        if report["inst_cash"].get("foreign") is None:
            raise ValueError("no inst cash")

    def _cash_otc():
        # TPEx summary 不帶 response 參數（帶了會 525）；日期 yyyy/MM/dd
        payload = _get(session, "https://www.tpex.org.tw/www/zh-tw/insti/summary",
                       {"date": slash}, timeout=30,
                       headers={"Referer": "https://www.tpex.org.tw/"}).json()
        roc = f"{day.year - 1911}/{day.month:02d}/{day.day:02d}"
        report["inst_cash_otc"] = parse_tpex_inst_summary(payload, roc)

    def _futures():
        contracts = parse_fut_contracts_csv(_get(
            session, "https://www.taifex.com.tw/cht/3/futContractsDateDown",
            {"queryStartDate": slash, "queryEndDate": slash, "commodityId": "TXF"}).text)
        report["inst_futures"] = {"foreign": contracts.get("外資"),
                                  "trust": contracts.get("投信"),
                                  "dealer": contracts.get("自營商")}
        daily = parse_fut_daily_csv(_get(
            session, "https://www.taifex.com.tw/cht/3/futDataDown",
            {"down_type": "1", "commodity_id": "TX",
             "queryStartDate": slash, "queryEndDate": slash}).text, "TX")
        report["futures"] = daily
        taiex = (report["indices"].get("taiex") or {}).get("close")
        if daily.get("close") and taiex:
            report["futures"]["basis"] = round(daily["close"] - taiex, 2)

    def _retail():
        for key, commodity, contract in (("mtx", "MXF", "MTX"), ("tmf", "TMF", "TMF")):
            contracts = parse_fut_contracts_csv(_get(
                session, "https://www.taifex.com.tw/cht/3/futContractsDateDown",
                {"queryStartDate": slash, "queryEndDate": slash,
                 "commodityId": commodity}).text)
            daily = parse_fut_daily_csv(_get(
                session, "https://www.taifex.com.tw/cht/3/futDataDown",
                {"down_type": "1", "commodity_id": contract,
                 "queryStartDate": slash, "queryEndDate": slash}).text, contract)
            inst_long = sum(contracts.get(f"{w}_long", 0) for w in ("外資", "投信", "自營商"))
            inst_short = sum(contracts.get(f"{w}_short", 0) for w in ("外資", "投信", "自營商"))
            report["retail"][key] = retail_indicator(
                daily.get("open_interest", 0), inst_long, inst_short)

    def _otc():
        payload = _get(session, TPEX_INDEX_URL,
                       {"date": slash, "response": "json"}, timeout=30,
                       headers={"Referer": "https://www.tpex.org.tw/"}).json()
        report["indices"]["otc"] = parse_tpex_index(payload, day.isoformat())

    def _large_traders():
        report["large_traders"] = parse_large_traders_csv(_get(
            session, LARGE_TRADERS_URL,
            {"queryStartDate": slash, "queryEndDate": slash}).text, slash)

    def _vix():
        detail = parse_vix_daily(_get(
            session, VIX_DAILY_URL.format(yyyymm=day.strftime("%Y%m"))).text, ymd)
        report["vix"] = detail["close"]
        report["vix_detail"] = detail

    def _pc():
        detail = fetch_pc_ratio(day, session=session)
        if detail is None:
            raise ValueError("no pc ratio")
        report["pc_ratio"] = detail["pc_ratio"]
        report["pc_detail"] = detail

    def _sectors():
        text = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL",
                    {"date": ymd, "response": "json"}).text
        raw = list(csv.DictReader(io.StringIO(text)))
        roc = f"{day.year - 1911}{day.month:02d}{day.day:02d}"
        dates = {str(r.get("日期", "")).strip().strip('"') for r in raw}
        if dates and roc not in dates:
            raise ValueError(f"STOCK_DAY_ALL date {dates} != {roc}")
        rows = [{"code": r.get("證券代號"), "value": r.get("成交金額")} for r in raw]
        # 成交金額以 MI_INDEX 大盤統計官方總計為準，不以個股加總冒充
        ms = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                  {"date": ymd, "type": "MS", "response": "json"}).json()
        report["turnover_yi"] = parse_mi_turnover(ms)
        if report["turnover_yi"] is None:
            report["turnover_yi"] = round(sum(_num(r["value"]) for r in rows) / 1e8, 2)
            report["turnover_note"] = "個股成交金額加總（含 ETF/權證）"
        else:
            report["turnover_note"] = "上市總成交金額（MI_INDEX 總計）"
        report["sectors"] = sector_shares(rows, _industry_map())
        if not report["sectors"]:
            raise ValueError("no sectors")

    sections = (("指數", _indices), ("櫃買指數", _otc),
                ("三大法人現貨(上市)", _cash), ("三大法人現貨(上櫃)", _cash_otc),
                ("期貨", _futures),
                ("前五大/前十大交易人", _large_traders),
                ("散戶指標", _retail), ("PC ratio", _pc), ("VIX", _vix),
                ("類股占比", _sectors))
    if session is None:
        # 真實抓取平行跑九區塊（各寫不同 report 鍵），避免逐一等待逾時；
        # 測試注入 fake session 時維持循序，行為可預測。
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda nf: section(nf[0], nf[1]), sections))
    else:
        for name, fn in sections:
            section(name, fn)
    # 期現價差在全部區塊完成後計算（平行抓取時 _futures 可能先於 _indices）
    taiex = (report["indices"].get("taiex") or {}).get("close")
    if report["futures"].get("close") and taiex:
        report["futures"]["basis"] = round(report["futures"]["close"] - taiex, 2)
    report["inst_cash_combined"] = combine_inst_cash(
        report.get("inst_cash"), report.get("inst_cash_otc"))
    return report


def latest_chip_report(session=None, lookback: int = 7) -> dict:
    """往回找最近一個有加權指數資料的交易日報告。

    v2.9.60：先以 MI_INDEX 單一請求探測交易日，確定日期才抓完整報告，
    避免盤前/假日對每個候選日都跑全部九個區塊（曾逾 30 秒）。"""
    cursor = date.today()
    for _ in range(lookback):
        from engines.market_calendar import is_trading_day as _is_td
        if _is_td(cursor):
            try:
                payload = _get(session, "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                               {"date": cursor.strftime("%Y%m%d"), "type": "IND",
                                "response": "json"}).json()
                if "taiex" in parse_mi_index(payload):
                    return fetch_chip_report(cursor, session=session)
            except Exception:
                logger.exception("chip report date probe failed for %s", cursor)
        cursor -= timedelta(days=1)
    return {"date": date.today().isoformat(), "missing": ["全部（近 7 日無官方資料）"],
            "indices": {}, "sectors": []}
