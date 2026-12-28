# -*- coding: utf-8 -*-
"""玩股網（WantGoo）資訊整合：公開頁面深連結（原創實作）。

整合原則（2026-12-21 查證 https://www.wantgoo.com/stock）：
- 玩股網台股頁為 JS 渲染，類股漲跌、資金流向、即時排行、騰落線、
  三大法人、融資融券、外資/主力買賣超、殖利率、除權息、公開申購
  等表格在未登入的文字擷取下為空；主力分點明細更明確遮罩並要求
  登入免費會員。因此 TQAI 不抓取、不繞過登入/付費牆、不編造其
  專有資料（主力買賣超、分點進出、熱度榜）。
- 本模組只提供經查證的公開頁面深連結，讓使用者一鍵跳到玩股網
  對應頁面查看即時資訊；TQAI 內建數字仍來自官方來源
  （TWSE T86 法人、集保 TDCC、官方產業分類），來源標示清楚。
- 個股頁格式 https://www.wantgoo.com/stock/<代號> 已以 2330 查證。
"""
from __future__ import annotations

import re

BASE = "https://www.wantgoo.com"

# (key, 標籤, 路徑, 說明) — 路徑皆於 2026-12-21 自玩股網台股頁連結查證
MARKET_LINKS = [
    ("market", "台股大盤總覽", "/stock", "類股漲跌、資金流向、強勢股搜尋、即時排行總覽"),
    ("industry", "類股漲跌／資金流向", "/index/listed/industry", "上市類股指數、成交比重、殖利率、本益比"),
    ("ranking", "即時漲幅排行", "/stock/ranking/top-gainer", "漲幅、週轉率即時排行"),
    ("adl", "騰落線 ADL", "/stock/advance-decline-line", "漲跌家數、市場寬度、多空力道"),
    ("institutional", "三大法人買賣金額", "/stock/institutional-investors/three-trade-for-trading-amount", "法人買賣超金額與台指期未平倉"),
    ("foreign_rank", "外資買賣超排行", "/stock/institutional-investors/foreign/net-buy-sell-rank", "外資買超/賣超個股排行"),
    ("major_rank", "主力買賣超排行", "/stock/major-investors/net-buy-sell-rank", "主力淨買賣超（玩股網頁面查看，TQAI 不抓取）"),
    ("margin", "融資融券", "/stock/margin-trading/market-price/taiex", "大盤資券餘額與增減"),
    ("dividend_yield", "現金殖利率排行", "/stock/dividend-yield", "近四季/多年平均殖利率、填息機率"),
    ("dividend_calendar", "除權息預告", "/stock/calendar/dividend-right", "除權息行事曆"),
    ("subscription", "公開申購", "/stock/calendar/public-subscription", "抽籤日程、承銷價、溢價差"),
    ("heat", "玩股熱度榜", "/stock/retail-watchlist?listType=Focus&category=Stock&period=Daily", "關注熱度排行（玩股網專有指標）"),
]

_CODE_RE = re.compile(r"^[0-9A-Za-z]{4,6}$")


def normalize_code(code) -> str:
    """正規化股票代號：去空白、去 .TW/.TWO 後綴、轉大寫；不合法回空字串。"""
    if code is None:
        return ""
    c = str(code).strip().upper()
    for suffix in (".TW", ".TWO", ".TPE"):
        if c.endswith(suffix):
            c = c[: -len(suffix)]
            break
    return c if _CODE_RE.match(c) else ""


def stock_url(code) -> str:
    """玩股網個股頁；代號不合法時回台股總覽頁，避免產生壞連結。"""
    c = normalize_code(code)
    return f"{BASE}/stock/{c}" if c else f"{BASE}/stock"


def market_links() -> list[dict]:
    """回傳市場層級深連結清單（label/url/description）。"""
    return [
        {"key": k, "label": label, "url": BASE + path, "description": desc}
        for k, label, path, desc in MARKET_LINKS
    ]


def link_for(key: str) -> str:
    for k, _label, path, _desc in MARKET_LINKS:
        if k == key:
            return BASE + path
    return f"{BASE}/stock"
