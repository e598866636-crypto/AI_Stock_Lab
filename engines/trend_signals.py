# -*- coding: utf-8 -*-
"""趨勢訊號標記（原創實作，概念對應常見趨勢交易看盤工具的 B/S 箭頭）。

設計原則（依 TQAI 因子研究證據）：
- 只用中期趨勢因子（trend_score、站上季線、均線排列），不用已被證明
  負預測力的 MACD 擴張/量增突破當觸發。
- 轉強標記（B）：trend_score 由下往上穿越 70 且收盤站上季線（趨勢轉強確認）。
- 轉弱標記（S）：trend_score 由上往下穿越 45 或跌破季線且分數 <45（趨勢轉弱）。
- 連續多個同向標記代表趨勢延續；單一標記可能是雜訊。
- 這是狀態標記、不是買賣建議；震盪盤（區間上下 20%）容易反覆觸發，
  適合波段觀察、不適合當沖短線。
"""
from __future__ import annotations

import re

import pandas as pd

LOGIC_VERSION = 68  # v2.9.67 改名；原 v2.9.66 波段最高分定義；app 以此偵測熱重載舊模組



def compute_trend_markers(df: pd.DataFrame, buy_threshold: float = 70,
                          sell_threshold: float = 45) -> pd.DataFrame:
    """回傳含 marker 欄位（'B'/'S'/''）的副本；需要 trend_score 與 sma_60。

    v2.9.64：轉強/轉弱門檻（B/S）可自訂（概念借鏡 Darvish 自訂條件；預設 70/45 不變，
    自訂門檻未經因子驗證，僅供狀態觀察）。門檻不合法時退回預設。
    """
    try:
        buy_threshold = float(buy_threshold); sell_threshold = float(sell_threshold)
    except (TypeError, ValueError):
        buy_threshold, sell_threshold = 70.0, 45.0
    if not (0 < sell_threshold < buy_threshold <= 100):
        buy_threshold, sell_threshold = 70.0, 45.0
    out = df.copy()
    out["marker"] = ""
    if "trend_score" not in out.columns or len(out) < 2:
        return out
    # v2.9.66：波段最高分定義（數學單調，非狀態機穿越計數）。
    # 以「分數跌破 轉弱門檻（S）」切分波段——切分只依 轉弱門檻（S）、與 轉強門檻（B）無關；
    # 每波段至多一個 B，置於波段內首次 score>=轉強門檻（B） 且站上季線之日，
    # 故 B 數 = 波段最高分達門檻（且達標日站上季線）之波段數，
    # 轉強門檻（B）提高時每波段指示函數單調不增，總數必不增。
    # S 對稱：以「分數站上 轉強門檻（B）」切分（與 轉弱門檻（S）無關），每波段至多
    # 一個 S，轉弱門檻（S）降低時 S 數必不增。純函數、無快取/狀態污染。
    # 雲端 v2.9.65 仍出現 70→6、71→8：多子圖技術分析 路徑未 reload，
    # 熱重載沿用舊穿越邏輯模組；app 端以 LOGIC_VERSION 守衛強制 reload。
    scores = [None if pd.isna(v) else float(v) for v in out["trend_score"]]
    has_sma = "sma_60" in out.columns
    above60 = []
    for i in range(len(out)):
        a = True
        if has_sma and pd.notna(out["sma_60"].iloc[i]) and pd.notna(out["close"].iloc[i]):
            a = float(out["close"].iloc[i]) > float(out["sma_60"].iloc[i])
        above60.append(a)
    markers = [""] * len(out)
    # B：波段由跌破 sell_threshold 切分
    wave_start = 0
    waves = []
    for i, sc in enumerate(scores):
        if sc is not None and sc < sell_threshold:
            waves.append((wave_start, i))
            wave_start = i + 1
    waves.append((wave_start, len(scores)))
    for a, b in waves:
        for i in range(max(a, 1), b):
            if scores[i] is not None and scores[i] >= buy_threshold and above60[i]:
                markers[i] = "B"
                break
    # S：波段由站上 buy_threshold 切分
    wave_start = 0
    waves = []
    for i, sc in enumerate(scores):
        if sc is not None and sc >= buy_threshold:
            waves.append((wave_start, i))
            wave_start = i + 1
    waves.append((wave_start, len(scores)))
    for a, b in waves:
        for i in range(max(a, 1), b):
            if scores[i] is not None and scores[i] < sell_threshold:
                markers[i] = "S"
                break
    out["marker"] = markers
    return out


def classify_strength(df: pd.DataFrame) -> str:
    """依最新 trend_score 與季線位置分類強勢/弱勢/中性（狀態描述）。"""
    if df is None or df.empty or "trend_score" not in df.columns:
        return "資料不足"
    last = df.iloc[-1]
    score = float(last["trend_score"])
    above60 = True
    if "sma_60" in df.columns and pd.notna(last.get("sma_60")):
        above60 = float(last["close"]) > float(last["sma_60"])
    if score >= 70 and above60:
        return "強勢"
    if score < 45 or not above60:
        return "弱勢"
    return "中性"


def scan_cached_strength(db_path: str = None, min_bars: int = 80, exclude_etf: bool = True):
    from engines.config import resolve_db_path
    db_path = resolve_db_path(db_path)
    """篩選本機快取股票的趨勢強弱（條件交集基礎資料）。

    回傳 DataFrame：代號, 名稱, 收盤, trend_score, 60日漲幅%, 狀態, 日期，
    以及 v2.9.60 新增（向後相容、只加欄位不改既有語意）供 Anna 策略候選
    過濾用的：季線（SMA60）、乖離季線%（收盤/季線-1）、近20日均量（股）、
    近20日均成交金額（元，收盤×量）、量能倍數5對20（近5日均量/其前20日
    均量，不重疊窗）、最新日量比（最新日量/其前20日均量）。
    stock_prices 無 volume 欄位或量能缺漏時，量能/均額欄位為 None，不編造。
    只用本機快取、不連網；資料不足的股票跳過，不編造。
    exclude_etf=True（預設）：排除 ETF（含槓桿/反向），條件交集只留個股——
    大盤跌時反1自然強勢，混進個股榜會誤導。判定優先用名錄官方 is_etf，
    名錄缺漏時用台股 ETF 代碼慣例（00 開頭）補判。
    """
    import sqlite3

    import pandas as pd

    from engines.trend_score import add_trend_score

    conn = sqlite3.connect(db_path)
    try:
        price_cols = {r[1] for r in conn.execute("PRAGMA table_info(stock_prices)")}
        vol_sql = "volume" if "volume" in price_cols else "NULL AS volume"
        prices = pd.read_sql(
            f"SELECT ticker, date, close, {vol_sql} FROM stock_prices ORDER BY ticker, date", conn
        )
        try:
            directory = pd.read_sql(
                "SELECT code, name, is_etf FROM stock_directory", conn
            )
            names = dict(zip(directory["code"].astype(str), directory["name"]))
            etf_codes = {
                str(c) for c, v in zip(directory["code"], directory["is_etf"])
                if str(v).strip() in ("1", "1.0", "True", "true")
            }
        except Exception:
            names = {}
            etf_codes = set()
    finally:
        conn.close()
    rows = []
    _bars_80_119 = _bars_ge_120 = 0  # v2.11.6 母體對帳計數
    _last_dates = {}  # ticker -> (bars, last_date) v2.12.3 非代表日分列
    for ticker, grp in prices.groupby("ticker"):
        if ticker.startswith("^") or len(grp) < min_bars:
            continue
        if exclude_etf and (str(ticker) in etf_codes
                            or re.match(r"^00\d{2,4}[A-Za-z]{0,2}$", str(ticker))):
            continue
        df = grp.copy()
        df["sma_20"] = df["close"].rolling(20).mean()
        df["sma_60"] = df["close"].rolling(60).mean()
        df = add_trend_score(df)
        last = df.iloc[-1]
        if pd.isna(last.get("trend_score")):
            continue
        mom60 = (float(last["close"]) / float(df["close"].iloc[-61]) - 1) * 100 if len(df) > 61 else float("nan")
        sma60 = float(last["sma_60"]) if pd.notna(last.get("sma_60")) else None
        bias60 = (float(last["close"]) / sma60 - 1) * 100 if sma60 else None
        # 量能/流動性（volume 單位為股，沿用 yfinance 上游假設，與 risk_engine 一致）
        vol = pd.to_numeric(df["volume"], errors="coerce")
        avg_vol20 = vol.tail(20).mean()
        avg_val20 = (df["close"] * vol).tail(20).mean()
        prior20_vol = vol.iloc[-25:-5].mean() if len(vol) >= 25 else float("nan")
        vol_ratio_5_20 = vol.tail(5).mean() / prior20_vol if prior20_vol and pd.notna(prior20_vol) else None
        prior20_last = vol.iloc[-21:-1].mean() if len(vol) >= 21 else float("nan")
        rvol_last = vol.iloc[-1] / prior20_last if prior20_last and pd.notna(prior20_last) and pd.notna(vol.iloc[-1]) else None

        def _num(v, nd=2):
            return round(float(v), nd) if v is not None and pd.notna(v) else None

        if len(grp) >= 120:
            _bars_ge_120 += 1
        else:
            _bars_80_119 += 1
        _last_dates[str(ticker)] = (len(grp), str(last["date"])[:10])
        rows.append({
            "代號": ticker,
            "名稱": names.get(str(ticker), ""),
            "收盤": round(float(last["close"]), 2),
            "trend_score": round(float(last["trend_score"]), 1),
            "60日漲幅%": round(mom60, 1),
            "狀態": classify_strength(df),
            "日期": str(last["date"]),
            "季線": _num(sma60),
            "乖離季線%": _num(bias60),
            "近20日均量": _num(avg_vol20, 0),
            "近20日均成交金額": _num(avg_val20, 0),
            "量能倍數5對20": _num(vol_ratio_5_20),
            "最新日量比": _num(rvol_last),
        })
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows).sort_values(
        "trend_score", ascending=False).reset_index(drop=True)
    # 趨勢母體 K線>=80、其他快取榜 >=120：差額=80-119根檔數，
    # 附 attrs 供 UI 對帳：差額=80-119根+>=120根非代表日（v2.12.3）。
    from engines.representative_date import modal_date as _modal
    _rep, _ = _modal([d for _, d in _last_dates.values()]) if _last_dates else (None, 0)
    _ge120_rep = sum(1 for b, d in _last_dates.values() if b >= 120 and d == _rep)
    _ge120_nonrep = _bars_ge_120 - _ge120_rep
    out.attrs["universe"] = {"min_bars": min_bars, "total": len(out),
                             "bars_80_119": _bars_80_119,
                             "bars_ge_120": _bars_ge_120,
                             "representative_date": _rep,
                             "bars_ge_120_rep": _ge120_rep,
                             "bars_ge_120_nonrep": _ge120_nonrep}
    return out


def scan_freshness(scan, expected_date=None) -> dict:
    """趨勢榜日期新鮮度（v2.9.93）：榜列日期分布 vs 應有收盤日。

    根因（2026-12-28 榜列 12/24）：scan 快取 ttl 600 且鍵不含 DB 簽章，
    同步後仍沿用舊掃描；且各檔最新日不一、畫面未警示。現以眾數日為
    榜單代表日，落後應有收盤日時明示警示，不把舊榜當今日榜。
    """
    if scan is None or getattr(scan, "empty", True) or "日期" not in scan.columns:
        return {"status": "insufficient_data", "message": "無榜單日期可判讀"}
    dates = scan["日期"].astype(str).str[:10]
    from engines.representative_date import modal_date
    modal, modal_n = modal_date(dates)
    latest, earliest = str(dates.max()), str(dates.min())
    if expected_date is None:
        try:
            from engines.auto_update import expected_latest_trading_day
            expected_date = expected_latest_trading_day().isoformat()
        except (ImportError, OSError, TypeError, ValueError):
            expected_date = latest
    expected_date = str(expected_date)[:10]
    lagging = int((dates < expected_date).sum())
    stale = modal < expected_date
    msg = (f"榜單代表日（眾數）{modal}（{modal_n}/{len(scan)} 檔），"
           f"最新 {latest}、最舊 {earliest}，應有收盤日 {expected_date}，"
           f"落後檔數 {lagging}。")
    if stale:
        msg += "⚠️ 榜單日期落後應有收盤日，不可當今日榜判讀；請先同步行情再重算。"
    return {"status": "stale" if stale else "ok", "modal_date": modal,
            "modal_count": modal_n, "latest_date": latest, "earliest_date": earliest,
            "expected_date": expected_date, "lagging_count": lagging,
            "total": len(scan), "message": msg}

def scan_precheck(scan, threshold=0.2):
    """掃描前落後比例檢查（v2.9.93）：>20% 觸發補抓建議。"""
    f=scan_freshness(scan)
    ratio=(f.get("lagging_count",0)/f["total"]) if f.get("total") else 0
    return {**f,"lagging_ratio":round(ratio,4),"needs_backfill":ratio>threshold}
