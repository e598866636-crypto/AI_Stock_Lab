"""engines/ui_overview_workspace.py — 市場總覽渲染（v2.9.72 app.py 拆分第四步）。

自 app.py 抽離，行為不變：資料狀態指標、市場重點、盤中行情、
WantGoo 連結與功能導覽。st 與依賴由呼叫端注入。
"""
from engines.ui_format_helpers import display_count, display_value, latest_date_display

LOGIC_VERSION = 94  # v2.9.84 儀表板卡直接呈現上市數字＋法人日期誠實標示

# v2.9.78 公佈欄概念（參考 MoneyDJ 台股頁分類：注意股/警示股/增資
# 上市/除權除息、全球股市收盤報導；僅吸收分類概念與原創版面，
# 不抓取其付費/登入/專有內容、不抄版面）。連結一律官方替代來源：
# TWSE/TPEx 公告、公開資訊觀測站（MOPS，公司輸入）。
OFFICIAL_BULLETIN_LINKS = [
    ("⚠️ 注意股（上市）", "https://www.twse.com.tw/zh/announcement/notice.html"),
    ("⛔ 處置股（上市）", "https://www.twse.com.tw/zh/announcement/punish.html"),
    ("⚠️ 注意股（上櫃）", "https://www.tpex.org.tw/zh-tw/bulletin/attention.html"),
    ("⛔ 處置股（上櫃）", "https://www.tpex.org.tw/zh-tw/bulletin/disposal.html"),
    ("🎁 除權除息", "https://mopsov.twse.com.tw/mops/web/index"),
    ("📣 重大訊息／增資上市", "https://mopsov.twse.com.tw/mops/web/index"),
]


def _render_dashboard_cards(st, df_display, ov=None):
    """v2.9.82 儀表板式總覽卡：漲跌家數/成交排行/類股漲跌/法人Top10。

    官方收盤表重新計算（不匯入儀表板 payload；2026-12-28 儀表板此四
    區塊 payload 為空，程式官方補抓或明示缺項，不靜默消失）。"""
    import os
    st.markdown("### 📊 儀表板式市場總覽（官方收盤表計算）")
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TQAI_DISABLE_DASHBOARD_OVERVIEW") == "1":
        st.info("漲跌家數／成交金額排行／類股漲跌／法人買賣超 Top10：缺項"
                "（測試環境停用官方抓取）；正式環境以 TWSE/TPEx 官方收盤表計算，"
                "普通股排除 ETF，缺項明示不估計。")
        return
    @st.cache_data(ttl=1800, show_spinner="抓取官方收盤表計算總覽…")
    def _dashboard_cached(_today_iso, _logic_version=86):
        # v2.9.84：雲端熱重載舊 dashboard_overview 會回舊結構（無
        # breadth_display）使三卡顯示缺項；版本進快取鍵＋模組守衛。
        import importlib as _il
        import engines.dashboard_overview as _do
        if getattr(_do, "LOGIC_VERSION", 0) < 86:
            _do = _il.reload(_do)
        return _do.latest_dashboard_overview()
    from datetime import date as _date
    if st.button("🔄 更新儀表板式總覽", key="dashboard_overview_refresh"):
        _dashboard_cached.clear()
    try:
        if ov is None:
            ov = _dashboard_cached(_date.today().isoformat())
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"儀表板式總覽缺項：官方收盤表抓取失敗（{type(exc).__name__}），"
                   "漲跌家數/成交排行/類股漲跌/法人 Top10 不估計、不以舊值冒充。")
        return
    st.caption(f"資料日期：{ov.get('date') or ov.get('dates') or '缺項'}｜來源："
               f"{'、'.join(ov.get('sources') or []) or '缺項'}｜{ov.get('universe_caliber')}")
    for reason in ov.get("missing_reasons") or []:
        st.warning(f"缺項（不編造）：{reason}")
    breadth = ov.get("breadth") or {}
    combined = ov.get("breadth_display") or ov.get("breadth_combined")
    scope = ov.get("display_scope") or ("上市+上櫃" if ov.get("breadth_combined") else "缺項")
    cols = st.columns(4)
    if combined:
        cols[0].metric(f"漲跌家數（{scope}）",
                       f"漲 {combined['up']} / 跌 {combined['down']}",
                       f"平 {combined['flat']}・缺 {combined['missing']}・共 {combined['total']} 檔・{ov.get('display_date') or ''}")
        cols[1].metric(f"近漲停/近跌停（±9.5%，{scope}）",
                       f"{combined['near_limit_up']} / {combined['near_limit_down']}")
        cols[2].metric(f"普通股成交金額合計（{scope}）",
                       f"{ov['turnover_total_yi']:,.2f} 億" if ov.get("turnover_total_yi") is not None else "缺項")
    else:
        cols[0].metric("漲跌家數（合併）", "缺項")
        cols[1].metric("近漲停/近跌停", "缺項")
        cols[2].metric("普通股成交金額合計", "缺項")
    inst = ov.get("institutional") or {}
    # v2.9.84：無明細（universe 0 且無 Top）時日期欄標缺項/未公布，
    # 不顯示查詢日期冒充已公布；有明細才顯示實際日/最近可得日。
    _inst_has = bool(inst.get("buy_top") or inst.get("sell_top")) and bool(inst.get("universe"))
    cols[3].metric("法人明細日期",
                   (inst.get("date") or "缺項") if _inst_has else "缺項／未公布",
                   (("最近可得日（非當日）・" if inst.get("is_fallback") else "")
                    + f"普通股 {inst.get('universe') or 0} 檔（排 ETF）") if _inst_has
                   else "上市 T86 與上櫃明細皆未取得，不以查詢日期冒充")
    if breadth:
        st.dataframe(df_display([
            {"市場": m, "資料日期": (ov.get("dates") or {}).get(m, "缺項"),
             "上漲": b["up"], "下跌": b["down"], "平盤": b["flat"],
             "缺收盤/漲跌": b["missing"], "共": b["total"]}
            for m, b in breadth.items()]), width="stretch", hide_index=True)
    left, right = st.columns(2)
    with left:
        st.markdown(f"#### 成交金額排行 Top10（普通股，排 ETF，{scope}）")
        if ov.get("turnover_top"):
            st.dataframe(df_display(ov["turnover_top"]), width="stretch", hide_index=True)
        else:
            st.info("成交金額排行缺項（官方收盤表未取得或上市/上櫃日期不一致），不估計。")
    with right:
        st.markdown(f"#### 類股漲跌排行（官方產業分類，{scope}）")
        sectors = ov.get("sectors") or []
        if sectors:
            st.dataframe(df_display(sectors[:5] + sectors[-5:] if len(sectors) > 10 else sectors),
                         width="stretch", hide_index=True)
            with st.expander(f"全部 {len(sectors)} 個產業"):
                st.dataframe(df_display(sectors), width="stretch", hide_index=True)
        else:
            st.info("類股漲跌缺項（官方收盤表未取得或日期不一致），不估計。")
        st.caption(str(ov.get("sector_caliber") or ""))
    st.markdown("#### 法人買賣超 Top10（普通股，排 ETF）")
    st.caption(str(ov.get("inst_caliber") or ""))
    for reason in inst.get("missing_reasons") or []:
        st.warning(f"缺項（不編造）：{reason}")
    if inst.get("buy_top") or inst.get("sell_top"):
        bl, br = st.columns(2)
        with bl:
            st.markdown("**買超 Top10**")
            st.dataframe(df_display(inst["buy_top"] or [{"說明": "缺項"}]),
                         width="stretch", hide_index=True)
        with br:
            st.markdown("**賣超 Top10**")
            st.dataframe(df_display(inst["sell_top"] or [{"說明": "缺項"}]),
                         width="stretch", hide_index=True)
    else:
        st.info("法人買賣超 Top10 缺項（上市 T86 與上櫃明細皆未取得或該日未公布），"
                "明示缺項、不靜默消失、不估計。")


def render_overview_workspace(st, *, auto_update_snapshot, expected_close_date_str,
                              data_health, data_health_messages,
                              set_navigation_mode, render_intraday,
                              render_wantgoo_links, default_watchlist_len,
                              df_display=None):
        st.markdown("""<section class="tqai-page-hero">
          <div class="tqai-eyebrow">WELCOME TO TQAI PRO</div><h1>量化決策工作台</h1>
          <p>用一致的工作流程完成個股研究、全市場篩選、籌碼觀察與長期成長企業研究。每個分數都需要資料支持，每個交易想法都需要風險與反證。</p>
          <div class="tqai-hero-steps"><span>1 先檢查資料</span><span>2 研究候選標的</span><span>3 查看反證與風險</span><span>4 保存研究證據</span></div>
        </section>""", unsafe_allow_html=True)
        # v2.9.62：快取計數單一來源 get_db_stats（與側欄/自動更新一致）；
        # 健康檢查只提供狀態與提醒，不再各自計數（曾出現 BLOCKED 0 筆與
        # 快取 298 檔並存的矛盾數字）。
        _home_db, _home_latest_raw, _ = auto_update_snapshot()
        # v2.9.70：最新日K與應有收盤日分開顯示；盤中當日K是估計值，
        # 不得與已收盤日期混為一欄（舊版只有「資料最新日期」一欄）。
        _home_date = latest_date_display(_home_latest_raw, expected_close_date_str())
        _home_latest = _home_date["latest"]
        try:
            _home_status = data_health.get("status", "unknown")
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
            _home_status = "unknown"
        try:
            _home_tickers = int(float(_home_db.get("cached_tickers") or 0))
        except (TypeError, ValueError):
            _home_tickers = 0
        if _home_tickers > 0 and str(_home_status).lower() == "blocked":
            _home_status = "degraded"  # 有快取資料時不顯示 BLOCKED 0 筆式矛盾
        # v2.9.63：待處理=品質提醒同一計數（warning/error 去重後訊息數），
        # 不再用原始 issues 數（曾 3 vs 提醒 2 不一致）。
        _home_issue_count = len(data_health_messages)
        hm1, hm2, hm3, hm4, hm5, hm6 = st.columns(6)
        hm1.metric("資料品質", display_value(str(_home_status).upper(), missing="未知"))
        hm2.metric("快取股票（不含指數）", display_count(_home_db.get("cached_tickers"), suffix=" 檔"),
                   help="單一來源 get_db_stats：COUNT DISTINCT ticker 且不含 ^ 指數／代理代碼。資料管理・品質診斷頁籤「代碼數（含指數）」定義不同、數字較大，非矛盾。")
        hm3.metric("行情筆數", display_count(_home_db.get("total_rows")))
        hm4.metric(f"最新日K日期（{_home_date['label']}）", _home_date["latest"],
                   help="本機 stock_prices 最新日期。盤中當日K為估計值、收盤後定版；與右欄應有收盤日比較才知是否達標。")
        hm5.metric("應有收盤日", _home_date["expected"],
                   help="最近一個官方收盤資料應已公布交易日（工作日15:00後含當日，假日曆跳過休市日）。")
        hm6.metric("待處理項目（品質提醒）", f"{_home_issue_count:,}")
        st.caption(_home_date["caption"] + "。這些是資料狀態指標，不是策略績效。行情日期、名錄覆蓋和研究證據必須分開檢查。")
        if _home_status in {"blocked", "stale"}:
            st.error("建議下一步：先修復資料，再做近期交易判斷。舊行情只能用於明確標記日期的歷史研究。")
            st.button("前往資料管理・品質診斷頁籤 →", key="home_fix_data_priority", type="primary",
                      on_click=set_navigation_mode, args=("🧰 資料品質中心",), use_container_width=True)
        elif _home_status == "degraded":
            st.warning("建議下一步：先查看未完成的資料源與研究警示，再決定哪些分析可用。")
            st.button("查看資料管理・品質診斷頁籤 →", key="home_review_data_priority",
                      on_click=set_navigation_mode, args=("🧰 資料品質中心",), use_container_width=True)
        elif _home_status == "ok":
            st.success("資料健康檢查未發現目前已知的重大問題；這仍不代表交易訊號已具備獲利優勢。")
        else:
            st.warning("目前無法確認資料狀態。請前往資料管理・品質診斷頁籤重新診斷，暫勿將未驗證資料用於近期交易決策。")
        st.markdown("### 市場重點")
        _focus = st.columns(3)
        _focus[0].markdown(f'<div class="tqai-home-card"><h3>📈 資料狀態</h3><p>品質 {display_value(str(_home_status).upper(), missing="未知")}｜快取（不含指數）{display_count(_home_db.get("cached_tickers"))} 檔｜最新日K {_home_latest}（{_home_date["label"]}）｜應有收盤日 {_home_date["expected"]}。先確認資料可信再看訊號。</p></div>', unsafe_allow_html=True)
        _focus[1].markdown(f'<div class="tqai-home-card"><h3>⭐ 候選流程</h3><p>排行交集挑候選（快取 {_home_tickers:,} 檔），再進個股分析看多子圖技術分析與法人複核。</p></div>', unsafe_allow_html=True)
        _focus[2].markdown(f'<div class="tqai-home-card"><h3>⚠️ 待處理異常</h3><p>目前 {_home_issue_count:,} 項資料提醒；異常先修再看訊號，詳見資料管理・品質診斷頁籤。</p></div>', unsafe_allow_html=True)
        _render_dashboard_cards(st, df_display or (lambda rows: rows))
        try:
            import importlib as _il_wl
            import engines.ui_watchlist_notes as _wl_mod
            if getattr(_wl_mod, "LOGIC_VERSION", 0) < 86:
                _wl_mod = _il_wl.reload(_wl_mod)
            _wl_mod.render_watchlist_notes(st, df_display=df_display or (lambda rows: rows))
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _wl_exc:
            st.warning(f"自選清單與每日筆記暫無法顯示：{_wl_exc}")
        render_intraday()
        render_wantgoo_links()
        # v2.9.78：公佈欄分類深連結（官方來源）＋全球收盤摘要入口
        st.markdown("### 📌 公佈欄（官方來源）")
        st.caption("注意／處置以 TWSE・TPEx 官方公告為準（程式內燈號同源）；"
                   "除權除息預告已整合官方 TWT48U 至個股基本面，重大訊息"
                   "整合 t187ap04 當日快照；增資上市等公告至公開資訊"
                   "觀測站（資料由各公司輸入）查閱。")
        _bcols = st.columns(3)
        for _bi, (_blabel, _burl) in enumerate(OFFICIAL_BULLETIN_LINKS):
            _bcols[_bi % 3].markdown(f"- [{_blabel}]({_burl})")
        st.markdown("### 🌐 全球收盤摘要")
        st.caption("美股／歐股／亞股收盤與總經環境摘要入口（程式內總經監測，"
                   "官方/公開行情來源）；不轉載券商晨訊與專欄等專有內容。")
        st.button("開啟總經監測（全球收盤摘要） →", key="home_global_close",
                  use_container_width=True,
                  on_click=set_navigation_mode, args=("🌍 總經監測",))
        st.markdown("### 📰 自選股新聞")
        st.caption("彙總交易日誌標記過的自選股新聞篇數與情緒（規則式情緒、非大盤新聞）；完整明細在新聞監測。")
        st.button("開啟新聞監測（自選股） →", key="home_news_center", use_container_width=True,
                  on_click=set_navigation_mode, args=("📰 新聞監測（自選股）",))
        st.markdown("### 功能導覽")
        hcols = st.columns(3)
        home_cards = [
            ("🔍 個股分析", "多子圖技術分析、法人子圖、轉強/轉弱標記（B/S）、技術條件清單。", "🔍 個股分析"),
            ("🏆 市場排行", "趨勢條件交集、產業地圖、法人排行，先看全市場強弱。", "🏆 市場排行"),
            ("📊 籌碼中心", "籌碼中心三頁籤：連續動能、盤後報告、法人連續買賣超。", "📊 籌碼中心"),
            ("📡 條件篩選（自訂清單）", f"自訂清單條件篩選（預設 {default_watchlist_len} 檔，非全市場），結果需個股複核。", "📡 條件篩選（自訂清單）"),
            ("🌍 總經監測", "總經與市場環境輔助資訊。", "🌍 總經監測"),
            ("📰 新聞監測（自選股）", "追蹤股新聞彙整。", "📰 新聞監測（自選股）"),
            ("🔬 事件研究（實驗）", "🧪 實驗：研究工具，結果需樣本外驗證。", "🔬 事件研究（實驗）"),
            ("📈 長期複利研究（實驗）", "🧪 實驗：長期成長研究框架，非選股訊號。", "📈 長期複利研究（實驗）"),
            ("🗂️ 資料管理", "資料管理兩頁籤：同步（行情、名錄與集保持股）與品質診斷。", "🗂️ 資料管理"),
        ]
        for i, (title, body, target) in enumerate(home_cards):
            with hcols[i % 3]:
                st.markdown(f'<div class="tqai-home-card"><h3>{title}</h3><p>{body}</p></div>', unsafe_allow_html=True)
                st.button("開啟工作區 →", key=f"home_nav_{i}", use_container_width=True,
                          on_click=set_navigation_mode, args=(target,))
        st.markdown("### 建議檢視順序")
        st.markdown("""1. **先看資料品質**：行情日期、股票名錄、資料覆蓋與財報期別。
    2. **再研究個股或篩選候選**：初步排名不能直接當成買進結論。
    3. **閱讀風險、反證與估值情境**：包含股數稀釋、流動性、成交成本與模型假設。
    4. **保存決策／研究快照**：每次更新保留當時資料期別，後續才可比較原始假設與結果。""")
        if data_health.get("status") in {"blocked", "stale"}:
            st.warning("目前資料品質尚未達當前交易使用門檻。建議先更新行情與股票名錄，再分析近期機會。")
