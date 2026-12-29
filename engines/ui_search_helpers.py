"""engines/ui_search_helpers.py — 從 app.py 拆出的股票搜尋解析（v2.9.25）。

純邏輯、不依賴 Streamlit，可獨立單元測試。app.py 以原名 import 回來，
行為與拆分前一致。
"""
LOGIC_VERSION = 94  # v2.9.85 熱重載守衛全面盤點補齊
from engines.data_engine import DataEngine
from engines.name_engine import NameEngine
from engines.stock_directory_engine import StockDirectoryEngine
from engines.logging_config import get_logger

logger = get_logger(__name__)


def _resolve_stock_search(raw_input: str):
    """
    ⚠️ 新增功能：查找股票支援輸入中文名稱（不再只能輸入代碼）。

    解析規則：
      1. 輸入本身若符合台股代碼格式（含槓桿/反向ETF字母尾碼，見
         DataEngine.is_tw_code）→ 直接當代碼使用，不做名稱搜尋。
      2. 否則視為名稱搜尋：先查 NameEngine 內建觀察名單（快、不需要
         資料庫或網路），再查 StockDirectoryEngine 的全市場快取（需要
         先執行過 refresh_all() 才有資料，涵蓋範圍更廣，包含觀察名單
         以外的股票）。兩邊結果依代碼去重合併。

    回傳：(resolved_code, candidates, error_message)
      - 剛好一筆符合 → resolved_code 有值，其餘為 None
      - 找到多筆 → candidates 為 list，需要使用者從下拉選單挑選
      - 一筆都找不到 → error_message 說明原因
    """
    raw = str(raw_input).strip()
    if not raw:
        return None, None, "請輸入股票代碼或名稱"

    if DataEngine.is_tw_code(raw):
        return raw, None, None

    matches = list(NameEngine.search_by_name(raw))
    seen_codes = {m["code"] for m in matches}

    try:
        dir_df = StockDirectoryEngine.search_by_name(raw)
        for _, row in dir_df.iterrows():
            code = str(row["code"])
            if code not in seen_codes:
                matches.append({
                    "code": code,
                    "name": row.get("name", ""),
                    "market": row.get("market", ""),
                })
                seen_codes.add(code)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
        logger.exception('suppressed exception in %s', __name__)  # 全市場目錄尚未建立或查詢失敗，不影響內建觀察名單的搜尋結果

    if len(matches) == 1:
        return matches[0]["code"], None, None
    elif len(matches) > 1:
        return None, matches, None
    else:
        return None, None, (
            f"⚠️ 查無名稱包含「{raw}」的股票。可能是：(1) 全市場名稱目錄尚未建立"
            f"（需先執行過 StockDirectoryEngine.refresh_all()），只能搜尋到內建觀察"
            f"名單裡的股票；或 (2) 名稱打錯字。請確認名稱，或改用代碼查詢。"
        )


def _resolve_custom_scan_list(raw_list_str: str):
    """
    ⚠️ 新增功能：「全市場條件篩選」的自訂清單原本只吃逗號分隔的代碼
    （custom_list.split(",")），輸入中文名稱一律查無資料。現在跟個股搜尋框
    共用同一套解析邏輯（見上方 _resolve_stock_search），逗號分隔的每一項都
    可以是代碼或中文名稱，兩者也可以混用（例如 "2330,鴻海,00631L"）。

    批次輸入的情境跟單一搜尋框不同——沒有版面可以讓使用者針對每個模糊的
    項目跳出下拉選單挑選，所以規則是：
      1. 符合台股代碼格式 → 直接當代碼使用。
      2. 名稱剛好解析出唯一一檔 → 自動轉成代碼。
      3. 名稱解析出多筆候選 → 不猜測，直接跳過這一項，並回傳警告訊息列出
         候選清單，讓使用者自己改成更精確的名稱或直接填代碼，避免篩選到
         使用者沒有意圖要看的股票。
      4. 完全查無 → 跳過這一項並回傳警告。

    回傳 (resolved_tickers: list[str], warnings: list[str])
    """
    items = [x.strip() for x in str(raw_list_str).split(",") if x.strip()]
    resolved = []
    warnings = []
    for item in items:
        if DataEngine.is_tw_code(item):
            resolved.append(item)
            continue

        code, candidates, _err = _resolve_stock_search(item)
        if code:
            resolved.append(code)
        elif candidates:
            shown = candidates[:5]
            option_str = "、".join(f"[{c['code']}]{c['name']}" for c in shown)
            more = f" 等共 {len(candidates)} 筆" if len(candidates) > 5 else ""
            warnings.append(f"⚠️「{item}」找到多筆符合的股票（{option_str}{more}），為避免誤判已跳過此項，請改用代碼或更精確的名稱。")
        else:
            warnings.append(f"⚠️ 查無「{item}」對應的股票，已跳過此項。")

    return resolved, warnings
