"""engines/ui_dashboard_workspace.py — TQAI 儀表板專屬工作區（v2.9.86）。

使用者圈選儀表板空間要求「我要在主程式」：把儀表板空間全部區塊
搬進主程式獨立工作區，一頁呈現。資料一律官方來源重新計算
（TWSE/TPEx/TAIFEX），不匯入儀表板 payload；標日期口徑、缺項明示。
區塊：今日重點、指數趨勢、法人金額/Top10、類股、漲跌家數、
成交排行、盤後籌碼報告+歷史、法人連續買賣超、自選清單、
每日筆記、系統快照。st 與依賴由呼叫端注入。
"""

LOGIC_VERSION = 91  # v2.9.86 TQAI 儀表板專屬工作區


def _fetch_overview(st):
    import os
    if os.environ.get("PYTEST_CURRENT_TEST") or \
            os.environ.get("TQAI_DISABLE_DASHBOARD_OVERVIEW") == "1":
        return None

    @st.cache_data(ttl=1800, show_spinner="抓取官方收盤表計算儀表板…")
    def _cached(_today_iso, _logic_version=86):
        import importlib as _il
        import engines.dashboard_overview as _do
        if getattr(_do, "LOGIC_VERSION", 0) < 86:
            _do = _il.reload(_do)
        return _do.latest_dashboard_overview()

    from datetime import date as _date
    if st.button("🔄 更新 TQAI 儀表板", key="dashboard_workspace_refresh"):
        _cached.clear()
    try:
        return _cached(_date.today().isoformat())
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"儀表板總覽缺項：官方收盤表抓取失敗（{type(exc).__name__}），"
                   "不估計、不以舊值冒充。")
        return None


def render_dashboard_workspace(st, *, app_version, auto_update_snapshot,
                               expected_close_date_str, data_health,
                               df_display, chip_deps) -> None:
    st.markdown(f"""<section class="tqai-page-hero">
      <div class="tqai-eyebrow">TQAI DASHBOARD · {app_version}</div><h1>📋 TQAI 儀表板</h1>
      <p>儀表板空間全部區塊搬進主程式：今日重點、指數、法人、類股、漲跌家數、成交排行、盤後籌碼報告與歷史、法人連續買賣超、自選清單、每日筆記、系統快照。官方資料計算，標日期口徑，缺項明示不編造。</p>
    </section>""", unsafe_allow_html=True)

    ov = _fetch_overview(st)
    stats, latest, _ = auto_update_snapshot()

    # ---- 今日重點 ----
    st.markdown("### 🎯 今日重點")
    cols = st.columns(4)
    if ov:
        combined = ov.get("breadth_display") or ov.get("breadth_combined")
        scope = ov.get("display_scope") or "缺項"
        cols[0].metric("資料日期", str(ov.get("display_date") or ov.get("date") or "缺項"),
                       f"範圍 {scope}")
        if combined:
            cols[1].metric(f"漲跌家數（{scope}）",
                           f"漲 {combined['up']} / 跌 {combined['down']}",
                           f"平 {combined['flat']}・共 {combined['total']} 檔")
            cols[2].metric(f"近漲停/近跌停（±9.5%，{scope}）",
                           f"{combined['near_limit_up']} / {combined['near_limit_down']}")
        else:
            cols[1].metric("漲跌家數", "缺項")
            cols[2].metric("近漲停/近跌停", "缺項")
        cols[3].metric(f"普通股成交金額（{scope}）",
                       f"{ov['turnover_total_yi']:,.2f} 億"
                       if ov.get("turnover_total_yi") is not None else "缺項")
        for reason in ov.get("missing_reasons") or []:
            st.warning(f"缺項（不編造）：{reason}")
    else:
        for c, lab in zip(cols, ["資料日期", "漲跌家數", "近漲停/近跌停", "成交金額"]):
            c.metric(lab, "缺項", "測試環境停用官方抓取或抓取失敗，明示不估計")
    st.caption("今日重點為官方收盤表狀態描述，非買賣建議；盤中開啟時為最近已收盤交易日。")

    # ---- 指數趨勢（本機快取 ^TWII，標日期）----
    st.markdown("### 📈 指數趨勢（加權指數，本機快取）")
    try:
        import sqlite3
        conn = sqlite3.connect(__import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH)
        try:
            rows = conn.execute(
                "SELECT date, close FROM stock_prices WHERE ticker='^TWII' "
                "ORDER BY date DESC LIMIT 60").fetchall()
        finally:
            conn.close()
        if len(rows) >= 2:
            rows = list(reversed(rows))
            st.line_chart([{"日期": d, "加權指數": c} for d, c in rows],
                          x="日期", y="加權指數")
            st.caption(f"加權指數趨勢 {rows[0][0]}～{rows[-1][0]}（{len(rows)} 日，"
                       f"最新 {rows[-1][1]:,.2f}）；本機快取口徑，缺日不補值。")
        else:
            st.info("指數趨勢缺項（本機快取無 ^TWII 足夠日數），不估計；"
                    "指數收盤見下方盤後籌碼報告。")
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.info(f"指數趨勢缺項（{type(exc).__name__}），不估計。")

    # ---- 法人金額/Top10、類股、漲跌家數、成交排行（總覽卡）----
    try:
        import importlib as _il
        import engines.ui_overview_workspace as _ov_mod
        if getattr(_ov_mod, "LOGIC_VERSION", 0) < 86:
            _ov_mod = _il.reload(_ov_mod)
        _ov_mod._render_dashboard_cards(st, df_display, ov=ov)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"儀表板總覽卡暫無法顯示：{exc}")

    # ---- 盤後籌碼報告 + 歷史、法人連續買賣超 ----
    try:
        import importlib as _il2
        import engines.ui_chip_workspace as _chip_mod
        if getattr(_chip_mod, "LOGIC_VERSION", 0) < 86:
            _chip_mod = _il2.reload(_chip_mod)
        _chip_mod.render_chip_workspace(st, mode="📰 盤後籌碼報告", deps=chip_deps)
        _chip_mod.render_chip_workspace(st, mode="🔁 法人連續買賣超", deps=chip_deps)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"盤後籌碼／法人連續買賣超暫無法顯示：{exc}")

    # ---- 自選清單與每日筆記 ----
    try:
        import importlib as _il3
        import engines.ui_watchlist_notes as _wl_mod
        if getattr(_wl_mod, "LOGIC_VERSION", 0) < 86:
            _wl_mod = _il3.reload(_wl_mod)
        _wl_mod.render_watchlist_notes(st, df_display=df_display)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"自選清單與每日筆記暫無法顯示：{exc}")

    # ---- 系統快照 ----
    st.markdown("### 🖥️ 系統快照")
    scols = st.columns(5)
    scols[0].metric("程式版本", app_version)
    scols[1].metric("快取股票（不含指數）", f"{stats.get('cached_tickers') or 0:,} 檔")
    scols[2].metric("行情筆數", f"{stats.get('total_rows') or 0:,}")
    scols[3].metric("最新日K日期", str(latest or "缺項"))
    scols[4].metric("應有收盤日", str(expected_close_date_str() or "缺項"))
    st.caption(f"資料品質：{str((data_health or {}).get('status') or 'unknown').upper()}"
               "｜趨勢交集多空檔數見市場排行（需全市場快取計算，本頁不以舊快照冒充）；"
               "雲端檔案系統不持久，自選/筆記/歷史累積重啟後可能清空，請用 JSON 備份。")
