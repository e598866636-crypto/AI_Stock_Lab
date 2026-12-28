import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:  # 允許純估值函式在沒有行情抓取依賴時被匯入與測試
    yf = None


class FundamentalEngine:
    """
    📑 基本面與財務分析 - TQAI Pro v2.9 新增

    背景與動機：
    現有系統（IndicatorEngine／StrategyEngine／MomentumEngine／ChipEngine）已經
    涵蓋「選股學院」五大選股面向中的「技術面」與「籌碼面」，但完全沒有觸及
    「基本面」（EPS、本益比、營收、淨值、總市值、股本）與「財務面」（ROA、
    ROE、毛利率、營業利益率、負債比例、存貨與應收帳款）。這兩塊是評估公司
    「體質」與「估值是否合理」的核心依據，跟技術面回答的「現在該不該買賣」
    是互補而非取代的關係——技術面轉多但基本面地雷未爆、或基本面優秀但技術面
    尚未轉強，都是常見情境，因此獨立成一個引擎，不與 ai_score / momentum_score
    加權混合，維持本專案一貫「各 Agent 各自表述，使用者自行綜合判斷」的設計
    哲學（見 momentum_engine.py 對這點的說明）。

    ⚠️ 資料來源與誠實揭露（務必詳讀，這是本引擎最大的限制）：
    1. 資料完全來自 yfinance 的 `Ticker.info`（Yahoo Finance 財務摘要）。
       Yahoo Finance 對台股（尤其上市中小型股、上櫃、興櫃）的財務欄位覆蓋率
       與更新頻率，都遠不如美股，很多欄位可能是 None／缺值／甚至是落後好幾季
       的舊資料。任何一個欄位缺值都只會顯示「資料不足」，不會用預設值頂替、
       更不會用其他公司的資料去猜測，避免產生「看起來有數字、其實是假的」
       的誤導。
    2. 「成立時間」「主力買賣超」「集保庫存」「董監持股比例」「存貨與應收
       帳款明細」這幾項「選股學院」文件提到的指標，yfinance 完全沒有對應
       欄位（或只能透過近似的資產負債表科目粗略推算，可信度低），本引擎
       刻意不假造這些欄位，而是在對應區塊直接標註「yfinance 無此資料，
       如需要請改查詢公開資訊觀測站 (MOPS) 或券商看盤軟體」。
    3. 「股本」欄位 yfinance 沒有直接提供，這裡用「流通在外股數 × 台股常見
       面額 10 元」概略估算，跟公司實際財報上的股本數字可能有出入（尤其若
       公司有特別股或面額非 10 元），僅供規模概略參考，不是精確財報數字。
    4. 【v2.10 已改善】「負債比例」嚴謹定義是「負債總額 / 資產總額」。先前版本
       只能用 yfinance `info` 裡的 `debtToEquity`（負債權益比，即「負債 /
       股東權益」，分母不同）近似，容易與嚴謹定義混淆。v2.10 新增
       `get_precise_debt_ratio()`，直接抓資產負債表的「負債總額」與
       「資產總額」精算出真正的負債比例（欄位 `debt_ratio_pct`），
       `build_fundamental_report()` 會優先使用這個精算值；只有在抓不到
       資產負債表（例如興櫃/小型股覆蓋率不足）時，才會退而求其次改用
       `debt_to_equity` 近似值，且會在提示文字中明確標註「近似值」，
       不混淆兩者。
    5. ETF 沒有「基本面」可言（一籃子股票沒有單一 EPS/ROE），呼叫端應先用
       NameEngine.is_etf() 判斷，是 ETF 就不應該顯示本報告（或顯示明確提示），
       本引擎本身也會在偵測到常見 ETF 代碼時於 build_fundamental_report()
       回傳 status='not_applicable'。
    6. 本引擎不接受呼叫 TWSE/MOPS 官方財報 API（本開發環境沙盒無對外網路
       權限可實測），僅先完成語法與邏輯設計；正式上線前請在具備網路權限的
       環境驗證 yfinance 對目標股票清單的實際欄位覆蓋率。

    設計原則（沿用本專案一貫的防禦性風格）：
    - 任何單一欄位或整支股票的抓取失敗，都只會讓該欄位/該股票顯示「資料
      不足」或 status='unavailable'，不會拋出例外中斷呼叫端（ScannerEngine
      批次篩選、app.py 個股頁面）。
    - 刻意不將本引擎接入 ScannerEngine.scan()：全市場篩選時若每檔股票都
      額外呼叫一次 yfinance `.info`（這是一個相對昂貴、且常有速率限制的
      端點，跟 K 線的 `.history()` 不是同一組後端），會顯著拖慢篩選速度、
      提高被限速的風險。這跟 momentum_engine.py 刻意不呼叫 ChipEngine 的
      外部 API 是同樣的考量。本引擎設計給「個股分析」頁面單獨呼叫。
    """

    # 常見 ETF 代碼（沿用 name_engine.py / industry_engine.py 的清單），
    # ETF 沒有基本面可言，偵測到時直接標示 not_applicable，不產生誤導性的
    # 空白或零值財務數字。
    _ETF_CODES = {"0050", "0056", "00878", "006208", "00631L", "00713"}

    # 台股常見面額（新台幣元），用於「股本」概略估算
    _COMMON_PAR_VALUE = 10.0

    # ==========================================
    # 工具方法
    # ==========================================
    @staticmethod
    def _clean_ticker(ticker: str) -> str:
        return str(ticker).split(".")[0].strip()

    @staticmethod
    def _to_float(value):
        """安全轉型為 float，缺值/非數值一律回傳 np.nan，不用 0 或其他預設值頂替
        （0 在本益比、ROE 等欄位上有實際意義，不能拿來當「缺值」的替代品）。"""
        if value is None:
            return np.nan
        try:
            val = float(value)
            if np.isnan(val) or np.isinf(val):
                return np.nan
            return val
        except (TypeError, ValueError):
            return np.nan

    @staticmethod
    def _resolve_yf_ticker(stock_code: str):
        """依序嘗試 .TW / .TWO，沿用 data_engine.py 的候選後綴邏輯，
        確保基本面查詢跟股價查詢使用同一檔股票（不會查到不同市場別的同代碼）。"""
        if yf is None:
            raise ImportError("缺少 yfinance 套件；請執行 `pip install -r requirements.txt` 後再查詢基本面。")
        code = FundamentalEngine._clean_ticker(stock_code)
        if not code.isdigit():
            return yf.Ticker(code), code

        for suffix in (".TW", ".TWO"):
            candidate = code + suffix
            tkr = yf.Ticker(candidate)
            try:
                info = tkr.info if hasattr(tkr, "info") else {}
            except Exception:
                info = {}
            # info 抓得到且至少有一個關鍵欄位有值，視為找到正確市場別
            if info and (info.get("trailingEps") is not None or info.get("marketCap") is not None):
                return tkr, candidate

        # 兩種後綴都查不到有效財務欄位：回傳最後一個候選，讓上層統一走
        # 「資料不足」的容錯路徑，而不是在這裡拋例外中斷。
        return yf.Ticker(code + ".TW"), code + ".TW"

    # ==========================================
    # 2. 精算負債比例（v2.10 新增，取代原本 debt_to_equity 的近似值）
    # ==========================================
    @staticmethod
    def get_precise_debt_ratio(stock_code: str) -> dict:
        """
        用真實資產負債表科目精算嚴謹定義的「負債比例 = 負債總額 / 資產總額」，
        取代原本只能用 debt_to_equity（負債 / 股東權益，分母不同）做近似的
        限制（見 class docstring 限制第4點）。

        優先用年報資產負債表（`Ticker.balance_sheet`），覆蓋率通常比季報好；
        年報缺值才退而求其次改用季報（`Ticker.quarterly_balance_sheet`）。
        任何一步缺值都直接回傳 status='insufficient_data'，不做估計填補。
        """
        code = FundamentalEngine._clean_ticker(stock_code)
        try:
            tkr, _ = FundamentalEngine._resolve_yf_ticker(code)
            bs = tkr.balance_sheet
            if bs is None or bs.empty:
                bs = tkr.quarterly_balance_sheet
        except Exception:
            return {"status": "insufficient_data"}

        if bs is None or bs.empty:
            return {"status": "insufficient_data"}

        def _row(df, keywords):
            for idx in df.index:
                if any(kw.lower() in str(idx).lower() for kw in keywords):
                    return df.loc[idx]
            return None

        total_assets_row = _row(bs, ["total assets"])
        total_liab_row = _row(bs, ["total liabilities net minority interest", "total liab"])

        if total_assets_row is None or total_liab_row is None:
            return {"status": "insufficient_data"}

        try:
            total_assets = float(total_assets_row.iloc[0])
            total_liab = float(total_liab_row.iloc[0])
        except (IndexError, ValueError, TypeError):
            return {"status": "insufficient_data"}

        if total_assets == 0 or np.isnan(total_assets) or np.isnan(total_liab):
            return {"status": "insufficient_data"}

        return {
            "status": "ok",
            "debt_ratio_pct": total_liab / total_assets * 100,
            "total_assets": total_assets,
            "total_liabilities": total_liab,
            "period": str(bs.columns[0]) if len(bs.columns) else None,
        }

    # ==========================================
    # 1. 原始欄位抓取
    # ==========================================
    @staticmethod
    def _eps_ytd_period(official) -> str:
        """官方累計 EPS 期間標籤，如「115年第3季累計」；缺期間回「累計」。"""
        year = (official or {}).get("eps_year")
        season = (official or {}).get("eps_season")
        if year and season:
            return f"{year}年第{season}季累計"
        if year:
            return f"{year}年累計"
        return "累計"

    @staticmethod
    def _snapshot_from_official(code, resolved, official) -> dict:
        """yfinance 全缺時以官方快照組快照；其餘欄位 NaN 明示缺項。"""
        from datetime import date as _date
        nan = np.nan
        rev_yoy = official.get("revenue_yoy_pct")
        return {
            "status": "ok",
            "source": "TWSE/TPEx 官方 OpenAPI 快照（yfinance 無資料）",
            "fetched_date": _date.today().isoformat(),
            "resolved_symbol": resolved,
            # v2.9.78：官方 EPS 為累計（YTD），不得冒充近四季 TTM；
            # eps_ttm 留缺項，累計值放 eps_ytd 並標期間。
            "eps_ttm": nan,
            "eps_ytd": official.get("eps_basic_cumulative", nan),
            "eps_ytd_period": FundamentalEngine._eps_ytd_period(official),
            "pe_ttm": official.get("pe_ratio", nan),
            "pe_denominator": ("官方本益比：股價 ÷ 近四季 EPS（TTM）；"
                               "分母非下方累計 EPS（YTD），兩者口徑不同"),
            "pe_forward": nan,
            "price_to_book": official.get("price_to_book", nan),
            "book_value_per_share": nan, "market_cap": nan,
            "shares_outstanding": nan, "estimated_capital": nan,
            "revenue_ttm": nan,
            "revenue_growth_yoy": (rev_yoy / 100.0 if rev_yoy is not None else nan),
            "roa": nan, "roe": nan, "gross_margin": nan,
            "operating_margin": nan, "debt_to_equity": nan,
            "debt_ratio_pct": nan,
            "official_fundamentals": official,
            "dividend_yield_pct": official.get("dividend_yield_pct"),
        }

    @staticmethod
    def get_fundamental_snapshot(stock_code: str) -> dict:
        """
        回傳單一股票的基本面/財務面原始欄位快照。

        欄位缺值一律回傳 np.nan（數值欄位）或 None（文字欄位），呼叫端
        請用 pd.notna() 判斷是否要顯示，不要假設一定有值。
        """
        code = FundamentalEngine._clean_ticker(stock_code)

        try:
            tkr, resolved = FundamentalEngine._resolve_yf_ticker(code)
            info = tkr.info if hasattr(tkr, "info") else {}
        except Exception:
            info = {}
            resolved = None

        if not info:
            # v2.9.77：yfinance 無資料時以官方 OpenAPI 快照補強，
            # 仍無才回 unavailable，不編造。
            try:
                from engines.official_fundamentals import get_official_fundamentals
                official = get_official_fundamentals(code)
            except Exception:
                official = {"status": "unavailable"}
            if official.get("status") != "ok":
                return {"status": "unavailable", "resolved_symbol": resolved}
            info = {}
            resolved = resolved or code
            return FundamentalEngine._snapshot_from_official(code, resolved, official)

        f = FundamentalEngine._to_float

        eps = f(info.get("trailingEps"))
        pe_ttm = f(info.get("trailingPE"))
        pe_forward = f(info.get("forwardPE"))
        pb = f(info.get("priceToBook"))
        book_value = f(info.get("bookValue"))
        market_cap = f(info.get("marketCap"))
        shares_out = f(info.get("sharesOutstanding"))
        revenue_ttm = f(info.get("totalRevenue"))
        revenue_growth = f(info.get("revenueGrowth"))  # 小數 (yoy)，非百分比
        roa = f(info.get("returnOnAssets"))             # 小數
        roe = f(info.get("returnOnEquity"))              # 小數
        gross_margin = f(info.get("grossMargins"))       # 小數
        operating_margin = f(info.get("operatingMargins"))  # 小數
        debt_to_equity = f(info.get("debtToEquity"))     # 通常已是百分比數字（例如 45.2 代表 45.2%）

        # 股本概略估算：流通在外股數 × 常見面額 10 元（見上方 docstring 限制 3）
        estimated_capital = shares_out * FundamentalEngine._COMMON_PAR_VALUE if pd.notna(shares_out) else np.nan

        # 精算負債比例（見 get_precise_debt_ratio 說明，取代 debt_to_equity 的近似值）
        try:
            debt_ratio_report = FundamentalEngine.get_precise_debt_ratio(code)
        except Exception:
            debt_ratio_report = {"status": "insufficient_data"}
        debt_ratio_pct = debt_ratio_report.get("debt_ratio_pct", np.nan) if debt_ratio_report.get("status") == "ok" else np.nan

        # v2.9.77 官方補強：僅填 yfinance 缺值欄位並標來源
        official = {}
        try:
            from engines.official_fundamentals import get_official_fundamentals
            _off = get_official_fundamentals(code)
            if _off.get("status") == "ok":
                official = _off
        except Exception:
            official = {}
        filled = []
        pe_from_official = False
        if pd.isna(pe_ttm) and official.get("pe_ratio") is not None:
            pe_ttm = official["pe_ratio"]; filled.append("本益比")
            pe_from_official = True
        if pd.isna(pb) and official.get("price_to_book") is not None:
            pb = official["price_to_book"]; filled.append("股價淨值比")
        # v2.9.78：官方累計 EPS（YTD）只進 eps_ytd，永不填 eps_ttm；
        # DCF 基期與本益比分母皆為近四季 TTM 口徑。
        eps_ytd = official.get("eps_basic_cumulative")
        if eps_ytd is not None:
            filled.append("基本每股盈餘（累計 YTD）")
        if pd.isna(revenue_growth) and official.get("revenue_yoy_pct") is not None:
            revenue_growth = official["revenue_yoy_pct"] / 100.0
            filled.append("月營收年增率")

        from datetime import date as _date
        return {
            "status": "ok",
            "source": "yfinance 財務摘要（Yahoo Finance）" + (
                f"＋官方補強：{'、'.join(filled)}（TWSE/TPEx OpenAPI）" if filled else ""),
            "official_fundamentals": official,
            "dividend_yield_pct": official.get("dividend_yield_pct"),
            "fetched_date": _date.today().isoformat(),
            "resolved_symbol": resolved,
            "eps_ttm": eps,
            "eps_ytd": eps_ytd if eps_ytd is not None else np.nan,
            "eps_ytd_period": FundamentalEngine._eps_ytd_period(official),
            "pe_ttm": pe_ttm,
            "pe_denominator": (
                "官方本益比：股價 ÷ 近四季 EPS（TTM）；分母非累計 EPS（YTD）"
                if pe_from_official else
                ("yfinance trailingPE：股價 ÷ 近四季 EPS（TTM）"
                 if pd.notna(pe_ttm) else None)),
            "pe_forward": pe_forward,
            "price_to_book": pb,
            "book_value_per_share": book_value,
            "market_cap": market_cap,
            "shares_outstanding": shares_out,
            "estimated_capital": estimated_capital,
            "revenue_ttm": revenue_ttm,
            "revenue_growth_yoy": revenue_growth,
            "roa": roa,
            "roe": roe,
            "gross_margin": gross_margin,
            "operating_margin": operating_margin,
            "debt_to_equity": debt_to_equity,
            "debt_ratio_pct": debt_ratio_pct,
        }

    # ==========================================
    # 3. 存貨＋應收帳款 vs 營收成長 檢查（盡力而為，資料常缺）
    # ==========================================
    @staticmethod
    def check_inventory_receivables_risk(stock_code: str) -> dict:
        """
        「選股學院」財務面提到：若存貨＋應收帳款成長速度「大於」營收成長
        速度，可能是產品滯銷或帳款難以回收的警訊。

        ⚠️ 這裡用最近兩期「季」資產負債表與「季」損益表概略估算年增率，
        yfinance 的季報欄位命名常隨時間調整、且台股覆蓋率低，任何一個
        欄位取不到就直接回傳 status='insufficient_data'，不做任何插值
        或估計，避免產生看似精確、實則無據的財務狀態檢視結論。
        """
        code = FundamentalEngine._clean_ticker(stock_code)
        try:
            tkr, _ = FundamentalEngine._resolve_yf_ticker(code)
            bs = tkr.quarterly_balance_sheet
            inc = tkr.quarterly_financials
        except Exception:
            return {"status": "insufficient_data"}

        if bs is None or bs.empty or inc is None or inc.empty or bs.shape[1] < 5 or inc.shape[1] < 5:
            return {"status": "insufficient_data"}

        def _row(df, keywords):
            for idx in df.index:
                if any(kw.lower() in str(idx).lower() for kw in keywords):
                    return df.loc[idx]
            return None

        inventory = _row(bs, ["inventory"])
        receivables = _row(bs, ["receivable"])
        revenue = _row(inc, ["total revenue", "revenue"])

        if inventory is None or receivables is None or revenue is None:
            return {"status": "insufficient_data"}

        try:
            # 最新一季 vs 去年同季（往前推 4 個季度欄位），欄位皆為時間新到舊排序
            inv_now, inv_yoy = float(inventory.iloc[0]), float(inventory.iloc[4])
            rec_now, rec_yoy = float(receivables.iloc[0]), float(receivables.iloc[4])
            rev_now, rev_yoy = float(revenue.iloc[0]), float(revenue.iloc[4])
        except (IndexError, ValueError, TypeError):
            return {"status": "insufficient_data"}

        if rev_yoy == 0 or inv_yoy == 0 or rec_yoy == 0:
            return {"status": "insufficient_data"}

        inv_rec_growth = ((inv_now + rec_now) - (inv_yoy + rec_yoy)) / (inv_yoy + rec_yoy) * 100
        revenue_growth = (rev_now - rev_yoy) / abs(rev_yoy) * 100

        flag_risk = inv_rec_growth > revenue_growth + 10  # 給 10 個百分點緩衝，避免雜訊觸發

        return {
            "status": "ok",
            "inventory_receivables_growth_pct": inv_rec_growth,
            "revenue_growth_pct": revenue_growth,
            "risk_flag": flag_risk,
        }

    # ==========================================
    # 4. 整合報告（供 Dashboard 顯示）
    # ==========================================
    @staticmethod
    def build_fundamental_report(stock_code: str) -> dict:
        code = FundamentalEngine._clean_ticker(stock_code)

        # ⚠️ 修正說明（v2.9.4）：原本只查一份寫死的6檔ETF清單(_ETF_CODES)，
        # 台股實際上有數百檔ETF，查其他檔（例如00919、00929）原本會被當成
        # 一般個股去跑基本面分析，得到一堆N/A卻顯示「中性狀態」，容易誤導
        # 成「這檔ETF基本面普通」而不是「這根本不適用」。改用
        # NameEngine.is_etf()（內建清單+通用的「00開頭」代碼型態判斷雙重
        # 保險），涵蓋範圍更廣，不再只靠一份容易過時的寫死清單。
        from engines.name_engine import NameEngine
        if code in FundamentalEngine._ETF_CODES or NameEngine.is_etf(code):
            return {
                "status": "not_applicable",
                "message": "ℹ️ ETF 為一籃子股票組合，沒有單一公司的 EPS/本益比/ROE 等基本面數字可言，本區塊不適用。請改看「ETF 專屬分析」區塊。",
            }

        snapshot = FundamentalEngine.get_fundamental_snapshot(code)
        if snapshot.get("status") != "ok":
            return {
                "status": "unavailable",
                "message": "⚠️ 暫時無法取得基本面資料（可能是 yfinance 對此股票的財務欄位覆蓋不足，興櫃/小型股尤其常見，或近期服務異常）。",
            }

        try:
            inv_rec = FundamentalEngine.check_inventory_receivables_risk(code)
        except Exception:
            inv_rec = {"status": "insufficient_data"}

        flags = []

        pe = snapshot["pe_ttm"]
        if pd.notna(pe):
            if pe < 0:
                flags.append("🔴 本益比為負值（近四季虧損），本益比在此情況下不具評價意義，須另行檢視虧損原因")
            elif pe < 10:
                flags.append(f"🟢 本益比 {pe:.1f}，屬偏低區間（<10），若基本面無惡化，長期投資可能有吸引力")
            elif pe < 15:
                flags.append(f"🟢 本益比 {pe:.1f}，屬相對偏低區間（<15）")
            elif pe > 40:
                flags.append(f"🔴 本益比 {pe:.1f}，屬偏貴區間（>40），追高風險較高")
            elif pe > 30:
                flags.append(f"🟡 本益比 {pe:.1f}，偏高（>30），不宜追高，建議留意成長性是否能支撐評價")

        roe = snapshot["roe"]
        if pd.notna(roe):
            roe_pct = roe * 100
            if roe_pct >= 20:
                flags.append(f"🟢 ROE {roe_pct:.1f}%，獲利能力優異（不依賴舉債仍能高效創造股東回報）")
            elif roe_pct < 0:
                flags.append(f"🔴 ROE {roe_pct:.1f}%，股東權益報酬為負，公司近期處於虧損侵蝕淨值狀態")
            elif roe_pct < 5:
                flags.append(f"🟡 ROE {roe_pct:.1f}%，獲利效率偏弱")

        gm = snapshot["gross_margin"]
        om = snapshot["operating_margin"]
        if pd.notna(gm) and pd.notna(om):
            if gm * 100 > 40:
                flags.append(f"🟢 毛利率 {gm*100:.1f}%，具備一定的技術/品牌或規模經濟優勢")
            if om < 0:
                flags.append(f"🔴 營業利益率 {om*100:.1f}%，本業虧損（尚未計入業外損益）")

        dte = snapshot["debt_to_equity"]
        debt_ratio = snapshot.get("debt_ratio_pct", np.nan)
        if pd.notna(debt_ratio):
            # 精算負債比例（負債總額/資產總額）可用時，優先採用這個嚴謹定義
            if debt_ratio > 70:
                flags.append(f"🔴 負債比例 {debt_ratio:.1f}%（負債/資產，精算值），財務槓桿偏高，需留意舉債風險")
            elif debt_ratio > 50:
                flags.append(f"🟡 負債比例 {debt_ratio:.1f}%（精算值），槓桿中等偏高")
            else:
                flags.append(f"🟢 負債比例 {debt_ratio:.1f}%（精算值），財務結構相對穩健")
        elif pd.notna(dte):
            # 抓不到資產負債表時，退而求其次用 debt_to_equity 近似值（分母不同，見引擎說明）
            if dte > 200:
                flags.append(f"🔴 負債權益比 {dte:.0f}%（近似值，非精算負債比例），財務槓桿偏高，需留意舉債風險與利息負擔")
            elif dte > 100:
                flags.append(f"🟡 負債權益比 {dte:.0f}%（近似值），槓桿中等偏高")

        rev_growth = snapshot["revenue_growth_yoy"]
        if pd.notna(rev_growth):
            if rev_growth > 0.2:
                flags.append(f"🟢 營收年增率 {rev_growth*100:.1f}%，公司處於明顯擴張期")
            elif rev_growth < -0.1:
                flags.append(f"🔴 營收年增率 {rev_growth*100:.1f}%，營收明顯衰退，須留意產業景氣或競爭力變化")

        if inv_rec.get("status") == "ok" and inv_rec.get("risk_flag"):
            flags.append(
                f"⚠️ 存貨+應收帳款成長率（{inv_rec['inventory_receivables_growth_pct']:.1f}%）"
                f"明顯高於營收成長率（{inv_rec['revenue_growth_pct']:.1f}%），"
                f"可能有產品滯銷或應收帳款難以回收的流動性風險，建議進一步檢視財報附註"
            )

        # v2.9.65：缺值與警示口徑一致——關鍵欄位缺值時明示哪些缺、
        # 警示只涵蓋有值欄位，不再以「中性」掩蓋資料不足。
        _key_fields = [("本益比", pe), ("ROE", roe), ("毛利率", gm),
                       ("營業利益率", om), ("營收年增率", rev_growth)]
        _missing = [name for name, val in _key_fields if pd.isna(val)]
        if pd.isna(debt_ratio) and pd.isna(dte):
            _missing.append("負債比例")
        if _missing:
            flags.append("⚪ 資料不足欄位：" + "、".join(_missing)
                         + "（來源未提供，不填補；上方警示僅涵蓋有值欄位）")
        if not flags:
            flags.append("ℹ️ 各項基本面/財務面指標未觸發特別警示或亮點，屬中性狀態")

        return {
            "status": "ok",
            "snapshot": snapshot,
            "inventory_receivables_check": inv_rec,
            "flags": flags,
        }

    # ==========================================
    # 5. 股利/獲利折現估值（DCF/DDM，v2.11 新增）
    # ==========================================
    # 背景：使用者提供了一份自製的「估值.xlsx」DCF 試算表，核心的兩階段折現
    # 公式（未來10年逐年折現 + Gordon Growth 永續價值）本身沒錯，但審核後
    # 發現三個名詞/邏輯問題，這裡整合進系統時一併修正：
    #   1. 原表標籤是「配息」，實際折現的是「獲利」全額，等於隱含假設
    #      100% 配息率——本函式改成明確的 payout_ratio 參數，預設仍是
    #      1.0（等同原表行為，維持相容），但呼叫端可以帶入實際配息率，
    #      算出來的才是真正的股利折現模型（DDM），而不是獲利折現模型
    #      被誤標成 DDM。
    #   2. 原表把「(第5年獲利/第0年獲利)^(1/5)-1」標成「殖利率」，這其實
    #      是複合成長率（CAGR），跟殖利率（股利/股價）是兩個不同概念。
    #      這裡的回傳欄位改名為 cagr_y1_to_y5 / cagr_y6_to_y10，不用
    #      「殖利率」這種容易跟配息殖利率搞混的字眼。
    #   3. 原表把「無風險利率+風險補償+通貨膨脹」三項相加標成「CAPM計算」，
    #      這其實是簡化的風險溢酬堆疊法（build-up method），不是嚴格定義
    #      的 CAPM（CAPM需要 β × 市場風險溢酬，這裡完全沒有 β）。這裡改
    #      名為 estimate_discount_rate_buildup()，並在回傳結果中明確提醒
    #      「若無風險利率本身已是名目利率（已內含通膨預期），再把通膨
    #      加回去可能重複計算，讓折現率被高估」，交由使用者自行判斷是否
    #      要把 inflation_premium 設為 0。
    #   4. 原表終值公式 `(第11年現金流/(r-g))/(1+r)^10` 沒有防呆：折現率
    #      一旦 ≤ 永續成長率，會得到負值或無意義的極端值。這裡改成明確
    #      檢查並回傳 status='invalid_input'，不會安靜地吐出錯誤數字。
    #
    # ⚠️ 誠實揭露：即使加了 payout_ratio，這仍然是用「EPS × 配息率」去
    # 近似「自由現金流」，不是真正拿財報現金流量表的 FCFE/FCFF 折現——
    # 對配息穩定、資本支出溫和的成熟公司這個近似還算合理，但對高資本支出
    # 或配息政策不穩定的公司，誤差可能不小。這是一個估值「參考」工具，
    # 不是精確的財報級 DCF。
    # ==========================================

    @staticmethod
    def estimate_discount_rate_buildup(risk_free_rate: float, risk_premium: float,
                                        inflation_premium: float = 0.0) -> dict:
        """
        風險溢酬堆疊法估計折現率 = 無風險利率 + 風險補償 + 通膨溢酬。

        ⚠️ 這不是嚴格定義的 CAPM（CAPM = 無風險利率 + β × 市場風險溢酬，
        這裡沒有 β，不區分個股系統性風險高低）。

        ⚠️ inflation_premium 預設為 0，因為多數公開報價的「無風險利率」
        （例如公債殖利率）本身已經是名目利率、已內含市場對通膨的預期——
        如果你打算另外加一項通膨溢酬，請確認 risk_free_rate 用的是「實質」
        利率，否則會有通膨重複計算、折現率被高估的疑慮。
        """
        rate = risk_free_rate + risk_premium + inflation_premium
        warning = None
        if inflation_premium > 0:
            warning = ("⚠️ inflation_premium > 0：請確認 risk_free_rate 是實質利率而非名目利率，"
                       "否則通膨可能被重複計算一次，導致折現率高估。")
        return {
            "status": "ok",
            "discount_rate": rate,
            "components": {"risk_free_rate": risk_free_rate, "risk_premium": risk_premium,
                          "inflation_premium": inflation_premium},
            "method": "build_up（風險溢酬堆疊法，非嚴格定義的CAPM，缺少β項）",
            "warning": warning,
        }

    @staticmethod
    def two_stage_earnings_dcf(base_eps: float, growth_rate_y1_5: float, growth_rate_y6_10: float,
                                terminal_growth_rate: float, discount_rate: float,
                                payout_ratio: float = 1.0, current_price: float = None) -> dict:
        """
        兩階段獲利/股利折現模型：未來10年（前5年用 growth_rate_y1_5，後5年
        用 growth_rate_y6_10）逐年折現 + 第11年後用 Gordon Growth 公式算永續
        價值，再折現回現在。公式結構沿用使用者原本 xlsx 試算表的設計（逐年
        複利成長 → 逐年折現 → 終值 → 加總），僅修正上方說明的四個問題。

        payout_ratio: 用來把「獲利」轉成「實際發放的股利」，預設 1.0（等同
        原 xlsx 表的隱含假設：全部獲利都發放），若有實際配息率，帶入更貼近
        真正的股東可得現金流；範圍應為 0~1，不做強制檢查（允許呼叫端故意
        測試邊界值），但 payout_ratio 明顯不合理（<0 或 >1）時會在回傳的
        warning 裡提醒。

        ⚠️ 防呆：discount_rate 必須嚴格大於 terminal_growth_rate，否則
        Gordon Growth 公式的分母會是 0 或負值，回傳 status='invalid_input'，
        不會安靜地吐出一個看似正常、實則無意義的數字。
        """
        if discount_rate <= terminal_growth_rate:
            return {
                "status": "invalid_input",
                "message": (f"⚠️ 折現率（{discount_rate*100:.1f}%）必須嚴格大於永續成長率"
                           f"（{terminal_growth_rate*100:.1f}%），否則終值公式的分母會是零或負值，"
                           f"算出來的股票價值沒有意義。請調整其中一個參數。"),
            }
        if base_eps is None or pd.isna(base_eps) or base_eps <= 0:
            return {"status": "invalid_input",
                   "message": "⚠️ base_eps 必須是正數（近四季 EPS 為負值或缺值時，DCF/DDM 模型不適用，"
                              "獲利為負的公司沒有意義的成長率可以外推）。"}

        payout_warning = None
        if payout_ratio < 0 or payout_ratio > 1:
            payout_warning = f"⚠️ payout_ratio={payout_ratio} 超出合理的 0~1 範圍，請確認輸入是否正確。"

        # 逐年獲利複利成長：前5年用 growth_rate_y1_5，第6~10年用 growth_rate_y6_10
        eps_by_year = []
        eps_prev = base_eps
        for year in range(1, 11):
            g = growth_rate_y1_5 if year <= 5 else growth_rate_y6_10
            eps_year = eps_prev * (1 + g)
            eps_by_year.append(eps_year)
            eps_prev = eps_year

        # 轉成實際發放的現金流（獲利 × 配息率），payout_ratio=1.0 時完全等同原xlsx行為
        cash_flow_by_year = [e * payout_ratio for e in eps_by_year]

        # 逐年折現（第 n 年現金流 / (1+r)^n）
        pv_by_year = [cf / (1 + discount_rate) ** (i + 1) for i, cf in enumerate(cash_flow_by_year)]
        pv_10y_sum = sum(pv_by_year)

        # 第11年現金流（用永續成長率從第10年推算）+ Gordon Growth 終值 + 折現回現在
        year_11_cash_flow = cash_flow_by_year[-1] * (1 + terminal_growth_rate)
        terminal_value_at_y10 = year_11_cash_flow / (discount_rate - terminal_growth_rate)
        pv_terminal_value = terminal_value_at_y10 / (1 + discount_rate) ** 10

        intrinsic_value_per_share = pv_10y_sum + pv_terminal_value

        result = {
            "status": "ok",
            "payout_ratio_used": payout_ratio,
            "is_pure_earnings_model": bool(payout_ratio == 1.0),
            "eps_by_year": [round(e, 4) for e in eps_by_year],
            "cash_flow_by_year": [round(c, 4) for c in cash_flow_by_year],
            "pv_of_10y_cash_flows": round(pv_10y_sum, 4),
            "terminal_value_at_year10": round(terminal_value_at_y10, 4),
            "pv_of_terminal_value": round(pv_terminal_value, 4),
            "intrinsic_value_per_share": round(intrinsic_value_per_share, 4),
            "warning": payout_warning,
        }

        if current_price is not None and pd.notna(current_price) and current_price > 0:
            result["current_price"] = current_price
            result["potential_upside_pct"] = round(
                (intrinsic_value_per_share - current_price) / current_price * 100, 2)

        return result

    @staticmethod
    def build_dcf_valuation_report(stock_code: str, growth_rate_y1_5: float, growth_rate_y6_10: float,
                                    terminal_growth_rate: float = 0.02, risk_free_rate: float = 0.03,
                                    risk_premium: float = 0.03, inflation_premium: float = 0.0,
                                    payout_ratio: float = None) -> dict:
        """
        整合報告：自動抓取目前股價與近四季 EPS（透過既有的 get_fundamental_snapshot()），
        搭配呼叫端提供的成長率假設，跑一次兩階段獲利/股利折現估值。

        payout_ratio 若不指定（None），會嘗試用 yfinance 的 `payoutRatio` 欄位自動
        帶入；yfinance 沒有這個欄位時，回退為 1.0（等同原 xlsx 表為「獲利折現」的
        隱含假設），並在回傳的 warning 裡明確標註這是回退值、不是真正查到的配息率，
        避免使用者誤以為系統精確算出了公司的配息政策。

        ⚠️ 跟 build_fundamental_report() 一樣，ETF 沒有單一 EPS，直接回傳
        status='not_applicable'。
        """
        code = FundamentalEngine._clean_ticker(stock_code)

        from engines.name_engine import NameEngine
        if code in FundamentalEngine._ETF_CODES or NameEngine.is_etf(code):
            return {"status": "not_applicable",
                   "message": "ℹ️ ETF 沒有單一公司的 EPS，DCF/DDM 估值不適用。"}

        snapshot = FundamentalEngine.get_fundamental_snapshot(code)
        if snapshot.get("status") != "ok":
            return {"status": "unavailable",
                   "message": "⚠️ 無法取得近四季 EPS，DCF/DDM 估值需要這個數字當基期，暫時無法計算。"}

        # DCF 基期只用近四季 EPS（TTM）；累計 EPS（YTD）不作基期。
        base_eps = snapshot.get("eps_ttm", np.nan)
        if base_eps is None or pd.isna(base_eps) or base_eps <= 0:
            _ytd = snapshot.get("eps_ytd")
            _ytd_note = (f"（目前僅有官方累計 EPS {_ytd:.2f} 元"
                         f"（{snapshot.get('eps_ytd_period') or '累計'}，YTD 口徑），"
                         "不得冒充 TTM 作 DCF 基期）"
                         if _ytd is not None and pd.notna(_ytd) else "")
            return {"status": "unavailable",
                    "message": ("⚠️ 近四季 EPS（TTM）缺值或為負，DCF/DDM 需要正的 "
                                f"TTM EPS 當基期，暫時無法計算。{_ytd_note}")}

        # get_fundamental_snapshot() 沒有回傳目前股價（它專注在財務面欄位），
        # 這裡另外抓一次，抓不到就讓 current_price=None，two_stage_earnings_dcf()
        # 會自動略過「潛在獲利率」這個衍生欄位，不會用 0 或錯誤數字頂替。
        try:
            tkr, _ = FundamentalEngine._resolve_yf_ticker(code)
            info = tkr.info if hasattr(tkr, "info") else {}
            current_price = FundamentalEngine._to_float(
                info.get("currentPrice") or info.get("regularMarketPrice"))
        except Exception:
            current_price = np.nan
        current_price = current_price if pd.notna(current_price) else None

        payout_warning = None
        if payout_ratio is None:
            try:
                tkr, _ = FundamentalEngine._resolve_yf_ticker(code)
                info = tkr.info if hasattr(tkr, "info") else {}
                yf_payout = FundamentalEngine._to_float(info.get("payoutRatio"))
            except Exception:
                yf_payout = np.nan
            if pd.notna(yf_payout) and 0 <= yf_payout <= 1:
                payout_ratio = yf_payout
            else:
                payout_ratio = 1.0
                payout_warning = ("⚠️ yfinance 查無此股票的配息率（payoutRatio），"
                                  "已回退為 payout_ratio=1.0（等同假設全部獲利都發放），"
                                  "這是保守假設的近似值，不是精確查到的實際配息政策。")

        discount_rate_report = FundamentalEngine.estimate_discount_rate_buildup(
            risk_free_rate, risk_premium, inflation_premium)

        dcf_result = FundamentalEngine.two_stage_earnings_dcf(
            base_eps=base_eps, growth_rate_y1_5=growth_rate_y1_5, growth_rate_y6_10=growth_rate_y6_10,
            terminal_growth_rate=terminal_growth_rate, discount_rate=discount_rate_report["discount_rate"],
            payout_ratio=payout_ratio, current_price=current_price,
        )

        if dcf_result["status"] != "ok":
            return dcf_result

        return {
            "status": "ok",
            "resolved_symbol": snapshot.get("resolved_symbol"),
            "base_eps_ttm": base_eps,
            "discount_rate_report": discount_rate_report,
            "dcf_result": dcf_result,
            "payout_ratio_warning": payout_warning,
        }