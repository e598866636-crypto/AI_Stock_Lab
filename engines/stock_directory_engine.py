# -*- coding: utf-8
"""Official-source Taiwan stock universe and ETF classification.

Data quality rules:
- never replace an existing directory with an empty/partial scrape;
- parse the real header row instead of treating the first security as a header;
- store ETF classification source/status separately from the tri-state value;
- refresh all markets only after all required market lists have passed validation.

Network synchronization must be run by the user on a machine with internet access.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Dict, Optional, Tuple

import pandas as pd
import requests
from engines.logging_config import get_logger
from engines.name_fixes import clean_name
logger = get_logger(__name__)


class StockDirectoryEngine:
    ISIN_URLS = {
        "listed": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=2",
        "otc": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=4",
        "emerging": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=5",
    }
    # Official TWSE/ISIN security master has an explicit "Type of security" field.
    SECURITY_MASTER_URL = "https://isin.twse.com.tw/isin/e_single_main.jsp"
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }
    SUFFIX_MAP = {"listed": ".TW", "otc": ".TWO", "emerging": ".TWO"}
    REQUIRED_MARKETS = ("listed", "otc", "emerging")
    # A successful HTTP response alone isn't enough to replace the universe cache.
    MIN_EXPECTED_ROWS = {"listed": 100, "otc": 50, "emerging": 20}
    _CODE_RE = re.compile(r"^([0-9]{4,6}[A-Za-z]{0,2})$")
    _COMBINED_RE = re.compile(r"^\s*([0-9]{4,6}[A-Za-z]{0,2})[\s\u3000\xa0]+(.+?)\s*$")

    @staticmethod
    def _is_etf_heuristic(code: str, name: str, industry: str) -> bool:
        """Legacy heuristic for display only; it is never tagged as official evidence."""
        code = str(code or "").strip().upper()
        industry = str(industry or "").strip()
        name = str(name or "").strip()
        if industry.lower() in {"nan", "none", "null"}:
            industry = ""
        return bool(
            (len(code) >= 2 and code.startswith("00"))
            or "ETF" in industry.upper()
            or "受益" in industry
            or name.upper().startswith("ETF")
            or "指數股票型" in name
        )

    @staticmethod
    def _normalise_heading(value) -> str:
        return re.sub(r"[\s\u3000\xa0_()（）&＆/-]+", "", str(value or "")).strip().lower()

    @classmethod
    def _request_text(cls, url: str, timeout: int = 25) -> str:
        response = requests.get(url, headers=cls.HEADERS, timeout=timeout)
        response.raise_for_status()
        # The ISIN pages are traditionally Big5, but use response headers/apparent
        # encoding to tolerate an upstream switch to UTF-8.
        if "isin.twse.com.tw" in url:
            response.encoding = response.apparent_encoding or "big5"
        elif not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"
        text = response.text
        if not text or len(text.strip()) < 200:
            raise RuntimeError(f"來源回應過短，拒絕使用：{url}")
        return text

    @classmethod
    def _read_tables(cls, html: str):
        try:
            return pd.read_html(io.StringIO(html), displayed_only=False)
        except ValueError as exc:
            raise RuntimeError("官方名錄頁面沒有可解析的表格，可能已改版") from exc

    @classmethod
    def _header_row_index(cls, frame: pd.DataFrame) -> Optional[int]:
        candidates = ("證券代號及名稱", "有價證券代號及名稱", "證券代號", "securitycode", "securitycode&securityname")
        for idx in range(min(len(frame), 8)):
            values = [cls._normalise_heading(v) for v in frame.iloc[idx].tolist()]
            if any(any(candidate in value for candidate in candidates) for value in values):
                return idx
        return None

    @classmethod
    def _table_with_headers(cls, raw: pd.DataFrame) -> pd.DataFrame:
        """Normalize pandas read_html output, including pages with a repeated header row."""
        frame = raw.copy()
        columns_text = [str(c) for c in frame.columns]
        normalized = [cls._normalise_heading(c) for c in columns_text]
        has_header = any(("代號" in c and ("名稱" in c or "securitycode" in c)) for c in columns_text) or any(
            "securitycode" == n for n in normalized
        )
        if has_header:
            # Some ISIN versions put a duplicated column-header row inside the data.
            first_values = [cls._normalise_heading(v) for v in frame.iloc[0].tolist()] if len(frame) else []
            if first_values and any(("代號" in v and "名稱" in v) or "securitycode" == v for v in first_values):
                frame = frame.iloc[1:].reset_index(drop=True)
            return frame
        header_idx = cls._header_row_index(frame)
        if header_idx is None:
            return pd.DataFrame()
        new_columns = [str(v).strip() for v in frame.iloc[header_idx].tolist()]
        frame = frame.iloc[header_idx + 1:].copy()
        frame.columns = new_columns
        return frame.reset_index(drop=True)

    @classmethod
    def _parse_code_name_cell(cls, cell) -> Tuple[Optional[str], Optional[str]]:
        if cell is None or pd.isna(cell):
            return None, None
        value = str(cell).replace("\xa0", " ").strip()
        if not value or value.lower() in {"nan", "none"}:
            return None, None
        match = cls._COMBINED_RE.match(value)
        if not match:
            return None, None
        code = match.group(1).upper()
        return code, clean_name(code, match.group(2).strip())

    @classmethod
    def _extract_market_records(cls, html: str, market: str) -> pd.DataFrame:
        tables = cls._read_tables(html)
        records = []
        for raw in tables:
            frame = cls._table_with_headers(raw)
            if frame.empty:
                continue
            col_pairs = [(c, cls._normalise_heading(c)) for c in frame.columns]
            combined_col = next((c for c, n in col_pairs if "代號及名稱" in str(c) or "有價證券代號及名稱" in str(c) or "securitycode&securityname" in n), None)
            code_col = next((c for c, n in col_pairs if n in {"證券代號", "securitycode", "securitycodecode"} or n.endswith("securitycode")), None)
            name_col = next((c for c, n in col_pairs if n in {"證券名稱", "securityname", "股票名稱"} or n.endswith("securityname")), None)
            industry_col = next((c for c, n in col_pairs if "產業別" in str(c) or "industrialgroup" in n), None)
            type_col = next((c for c, n in col_pairs if "證券種類" in str(c) or "typesecurity" in n or "securitytype" in n), None)
            if combined_col is None and not (code_col is not None and name_col is not None):
                continue
            section = ""
            for _, row in frame.iterrows():
                # ISIN 頁面以區段標題列分隔股票/ETF/權證/債券等（v2.9.27）：
                # 未依區段過濾會把數萬筆權證寫進名錄（雲端實測 57,947 筆）。
                raw_cell = str(row.get(combined_col, "") if combined_col is not None else "").strip()
                if raw_cell and not cls._COMBINED_RE.match(raw_cell) and len(raw_cell) <= 20:
                    section = raw_cell
                    continue
                if section and not any(k in section for k in ("股票", "ETF", "受益證券", "存託憑證", "創新板")):  # v2.10.0 臺灣創新板區段
                    continue
                if combined_col is not None:
                    code, name = cls._parse_code_name_cell(row.get(combined_col))
                else:
                    code = str(row.get(code_col, "")).strip().upper()
                    name = str(row.get(name_col, "")).strip()
                    if not cls._CODE_RE.fullmatch(code) or not name or name.lower() == "nan":
                        code, name = None, None
                if not code or not name or not cls._CODE_RE.fullmatch(code):
                    continue
                industry = str(row.get(industry_col, "") if industry_col else "").strip()
                if industry.lower() in {"nan", "none", "null"}:
                    industry = ""
                security_type = str(row.get(type_col, "") if type_col else "").strip()
                if security_type.lower() in {"nan", "none", "null"}:
                    security_type = ""
                # Market-list pages may contain section labels for warrants/bonds.
                # Do not include an explicitly non-equity security as an ordinary stock.
                type_text = security_type.lower()
                if type_text and any(word in type_text for word in ("warrant", "權證", "bond", "債券", "債", "存託憑證")):
                    continue
                heuristic = cls._is_etf_heuristic(code, name, industry)
                # 區段本身就是官方分類證據：ETF 區段=True、股票/存託憑證
                # 區段=False（v2.9.78：上市 10 筆 TDR 曾因存託憑證區段
                # 未分類而長期未知；TDR 為存託憑證、非 ETF）。
                if "ETF" in section.upper() or "受益證券" in section:
                    sec_is_etf, sec_status, sec_source = True, "official", "TWSE ISIN section"
                elif "存託憑證" in section:
                    sec_is_etf, sec_status, sec_source = False, "official", "TWSE ISIN section（存託憑證 TDR）"
                elif "股票" in section or "創新板" in section:
                    sec_is_etf, sec_status, sec_source = False, "official", "TWSE ISIN section"
                else:
                    sec_is_etf, sec_status, sec_source = None, "unknown", None
                records.append({
                    "code": code, "name": name, "market": market,
                    "industry": industry, "is_etf": sec_is_etf,
                    "yf_suffix": cls.SUFFIX_MAP[market],
                    "etf_classification_status": sec_status,
                    "etf_source": sec_source, "etf_heuristic": bool(heuristic),
                })
        df = pd.DataFrame(records)
        if df.empty:
            return pd.DataFrame(columns=["code", "name", "market", "industry", "is_etf", "yf_suffix", "etf_classification_status", "etf_source", "etf_heuristic"])
        return df.drop_duplicates(["code", "market"], keep="last").reset_index(drop=True)

    @classmethod
    def fetch_market_list(cls, market: str) -> pd.DataFrame:
        """Fetch one official market list and parse it; raises on empty/unexpected payload."""
        if market not in cls.ISIN_URLS:
            raise ValueError(f"不支援的市場別：{market}")
        text = cls._request_text(cls.ISIN_URLS[market])
        frame = cls._extract_market_records(text, market)
        if frame.empty:
            raise RuntimeError(f"{market} 名錄清洗後為空，拒絕覆蓋快取；請檢查官方頁面格式")
        return frame

    @staticmethod
    def _normalise_security_code(value) -> Optional[str]:
        """Normalize code values that HTML parsers may coerce to numbers (e.g. 0050→50)."""
        if value is None or pd.isna(value):
            return None
        text = str(value).strip().upper()
        if not text or text.lower() in {"nan", "none", "null"}:
            return None
        # pandas.read_html may parse a zero-prefixed 4-digit code as an integer.
        if re.fullmatch(r"\d+\.0+", text):
            text = text.split(".", 1)[0]
        if text.isdigit() and len(text) < 4:
            text = text.zfill(4)
        return text if StockDirectoryEngine._CODE_RE.fullmatch(text) else None

    @classmethod
    def fetch_official_security_types(cls) -> Dict[str, dict]:
        """Read explicit security types from the official ISIN security master.

        The result contains only types actually present in the official response.
        No result for a code is not evidence that it is a non-ETF.
        """
        html = cls._request_text(cls.SECURITY_MASTER_URL)
        result = {}
        for raw in cls._read_tables(html):
            frame = cls._table_with_headers(raw)
            if frame.empty:
                continue
            pairs = [(c, cls._normalise_heading(c)) for c in frame.columns]
            code_col = next((c for c, n in pairs if n in {"證券代號", "securitycode"} or n.endswith("securitycode")), None)
            type_col = next((c for c, n in pairs if n in {"typesecurity", "typeofsecurity", "securitytype", "typeofsecurity"} or "證券種類" in str(c)), None)
            name_col = next((c for c, n in pairs if n in {"證券名稱", "securityname"}), None)
            market_col = next((c for c, n in pairs if n == "market" or "市場別" in str(c)), None)
            if code_col is None or type_col is None:
                # Sometimes the listing renders code and name in a combined field.
                combined = next((c for c, n in pairs if "代號及名稱" in str(c) or "securitycode&securityname" in n), None)
                if combined is None or type_col is None:
                    continue
            for _, row in frame.iterrows():
                if code_col is not None:
                    code = cls._normalise_security_code(row.get(code_col))
                else:
                    code, _name = cls._parse_code_name_cell(row.get(combined))
                sec_type = str(row.get(type_col, "")).strip()
                if not code or not sec_type or sec_type.lower() == "nan":
                    continue
                type_upper = sec_type.upper()
                is_etf = None
                # Explicit source semantics only. Unknown or unrelated instruments remain unknown.
                if "ETF" in type_upper or "指數股票型基金" in sec_type or "指數股票型" in sec_type:
                    is_etf = True
                elif any(token in type_upper for token in ("STOCK", "SHARE", "EQUITY", "ORDINARY", "COMMON", "DEPOSITORY RECEIPT")) or any(
                    token in sec_type for token in ("股票", "普通股", "存託憑證")
                ):
                    is_etf = False
                result[code] = {
                    "is_etf": is_etf,
                    "security_type": sec_type,
                    "source": cls.SECURITY_MASTER_URL,
                }
        if not result:
            raise RuntimeError("官方 ISIN 證券種類頁面沒有解析到有效代碼/證券種類，拒絕把推測值當成官方分類")
        return result

    @classmethod
    def refresh_all(cls, db_path: str = None) -> dict:
        """Refresh market names atomically; security-type classification is best effort.

        The three market lists are required for a directory refresh. The official
        security-type master is an additional source: if it fails, names/market codes
        are still useful and are safely saved, while ETF identity remains explicitly
        unknown. This avoids keeping an empty directory merely because the separate
        classification endpoint is temporarily unavailable.
        """
        from engines.db_engine import DatabaseEngine

        # 啟動先回收前次中斷殘留的 running（逾 30 分鐘 → interrupted），
        # 避免舊殘留永久 DEGRADED；getattr 守衛雲端熱重載舊 db_engine。
        _recover = getattr(DatabaseEngine, "recover_stale_running_syncs", None)
        if callable(_recover):
            try:
                _recover(db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)
        _started_attempt = None
        try:
            DatabaseEngine.record_data_source_sync(
                "stock_directory", "running", message="開始同步上市/上櫃/興櫃官方名錄", db_path=db_path
            )
            _started_attempt = cls._sync_attempt_at(db_path)
            frames = []
            for market in cls.REQUIRED_MARKETS:
                frame = cls.fetch_market_list(market)
                minimum = cls.MIN_EXPECTED_ROWS.get(market, 1)
                if len(frame) < minimum:
                    raise RuntimeError(
                        f"{market} 名錄僅 {len(frame)} 筆，低於最低完整性門檻 {minimum}，可能只抓到部分 HTML"
                    )
                frames.append(frame)
            combined = pd.concat(frames, ignore_index=True).drop_duplicates(["code", "market"], keep="last")
            minimum_total = sum(cls.MIN_EXPECTED_ROWS.get(m, 1) for m in cls.REQUIRED_MARKETS)
            if len(combined) < minimum_total:
                raise RuntimeError("合併後全市場名錄未達完整性最低筆數，拒絕更新")

            type_map = {}
            type_master_error = None
            try:
                type_map = cls.fetch_official_security_types()
            except Exception as exc:
                type_master_error = f"{type(exc).__name__}: {exc}"

            for idx, row in combined.iterrows():
                code = str(row["code"]).strip().upper()
                typed = type_map.get(code)
                if typed and typed.get("is_etf") is not None:
                    combined.at[idx, "is_etf"] = bool(typed["is_etf"])
                    combined.at[idx, "etf_classification_status"] = "official"
                    combined.at[idx, "etf_source"] = typed.get("source")
                elif str(row.get("etf_classification_status", "")).lower() != "official":
                    combined.at[idx, "is_etf"] = None
                    combined.at[idx, "etf_classification_status"] = "unknown"
                    combined.at[idx, "etf_source"] = None

            official_count = int((combined["etf_classification_status"] == "official").sum())
            unknown_count = int((combined["etf_classification_status"] != "official").sum())
            # One atomic replacement only after all three market lists pass validation.
            DatabaseEngine.replace_stock_directory_all(
                combined, db_path=db_path, source_data_date=datetime.now().date().isoformat()
            )
            if type_master_error:
                # Market listing succeeded, although the secondary official security-type
                # feed failed. Do not leave stock_directory stuck at status="running";
                # keep its success clock separate so ETF-classification retry can be due.
                DatabaseEngine.record_data_source_sync(
                    "stock_directory", "ok", record_count=len(combined),
                    source_data_date=datetime.now().date().isoformat(),
                    message="市場名錄已更新；官方證券種類來源失敗，ETF 身分仍保留未知。", db_path=db_path
                )
                DatabaseEngine.record_data_source_sync(
                    "stock_directory_etf_types", "error", message=type_master_error, db_path=db_path
                )
                return {
                    "status": "degraded", "markets": {m: int(len(frames[i])) for i, m in enumerate(cls.REQUIRED_MARKETS)},
                    "rows": int(len(combined)), "official_etf_classifications": official_count,
                    "unknown_classifications": unknown_count,
                    "message": "官方市場名錄已更新；證券種類來源失敗，ETF 身分保留未知。",
                    "classification_error": type_master_error,
                    "source": "TWSE ISIN official market lists",
                }
            DatabaseEngine.record_data_source_sync(
                "stock_directory_etf_types", "ok", record_count=len(type_map),
                source_data_date=datetime.now().date().isoformat(),
                message=f"取得官方證券種類 {len(type_map)} 個代碼，已分類 {official_count} 筆名錄",
                db_path=db_path,
            )
            return {
                "status": "ok", "markets": {m: int(len(frames[i])) for i, m in enumerate(cls.REQUIRED_MARKETS)},
                "rows": int(len(combined)), "official_etf_classifications": official_count,
                "unknown_classifications": unknown_count,
                "source": "TWSE ISIN official market lists + official security type master",
            }
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            try:
                DatabaseEngine.record_data_source_sync("stock_directory", "error", message=message, db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)
            return {"status": "error", "error": message, "cache_preserved": True}
        except BaseException as exc:
            # KeyboardInterrupt/SystemExit/Streamlit rerun 中斷等不經
            # except Exception，舊版 running 殘留永久 DEGRADED。
            # 先落定 interrupted 再原樣拋出，不吞中斷。
            try:
                DatabaseEngine.record_data_source_sync(
                    "stock_directory", "interrupted",
                    message=f"名錄同步被中斷（{type(exc).__name__}）；"
                            "狀態標記 interrupted，請重新同步確認。",
                    db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)
            raise
        finally:
            # 安全網：任何結束路徑若本次 running 仍未落定（且仍是本次
            # 嘗試、非他人新啟動的同步），標記 interrupted 不殘留。
            try:
                if _started_attempt is not None and \
                        cls._sync_attempt_at(db_path) == _started_attempt and \
                        cls._sync_status(db_path) == "running":
                    DatabaseEngine.record_data_source_sync(
                        "stock_directory", "interrupted",
                        message="名錄同步結束但狀態未落定，標記 interrupted；"
                                "請重新同步確認。",
                        db_path=db_path)
            except Exception:
                logger.exception('suppressed exception in %s', __name__)

    @staticmethod
    def _sync_status(db_path: str = None):
        from engines.db_engine import DatabaseEngine
        frame = DatabaseEngine.load_data_source_sync(db_path=db_path)
        if frame.empty or "source_key" not in frame.columns:
            return None
        selected = frame[frame["source_key"].astype(str) == "stock_directory"]
        return str(selected.iloc[0]["status"]) if not selected.empty else None

    @staticmethod
    def _sync_attempt_at(db_path: str = None):
        from engines.db_engine import DatabaseEngine
        frame = DatabaseEngine.load_data_source_sync(db_path=db_path)
        if frame.empty or "source_key" not in frame.columns:
            return None
        selected = frame[frame["source_key"].astype(str) == "stock_directory"]
        return str(selected.iloc[0]["last_attempt_at"]) if not selected.empty else None

    @staticmethod
    def get_name(code: str, db_path: str = None) -> str:
        from engines.db_engine import DatabaseEngine
        code = str(code).split(".")[0].strip()
        name = DatabaseEngine.lookup_stock_name(code, db_path=db_path)
        return name or "未知代碼"

    @staticmethod
    def format_label(code: str, db_path: str = None) -> str:
        code = str(code).split(".")[0].strip()
        name = StockDirectoryEngine.get_name(code, db_path=db_path)
        return f"[{code}] {name}" if name != "未知代碼" else f"[{code}]"

    @staticmethod
    def list_universe(markets=None, etf_only: bool = False, exclude_etf: bool = False, db_path: str = None) -> pd.DataFrame:
        from engines.db_engine import DatabaseEngine
        df = DatabaseEngine.load_stock_directory(markets=markets, db_path=db_path)
        if df.empty:
            return df
        if etf_only:
            df = df[df["is_etf"].map(lambda value: value is True)]
        elif exclude_etf:
            # Unknown identity is omitted from both ETF-only and non-ETF-only lists.
            df = df[df["is_etf"].map(lambda value: value is False)]
        return df.reset_index(drop=True)

    @staticmethod
    def search_by_name(keyword: str, markets=None, db_path: str = None) -> pd.DataFrame:
        from engines.db_engine import DatabaseEngine
        keyword = str(keyword).strip()
        if not keyword:
            return pd.DataFrame()
        try:
            df = DatabaseEngine.load_stock_directory(markets=markets, db_path=db_path)
        except Exception:
            return pd.DataFrame()
        if df.empty or "name" not in df.columns:
            return pd.DataFrame()
        return df[df["name"].astype(str).str.contains(keyword, regex=False, na=False)].reset_index(drop=True)
