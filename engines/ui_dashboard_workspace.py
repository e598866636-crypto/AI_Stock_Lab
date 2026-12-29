"""engines/ui_dashboard_workspace.py — TQAI 儀表板專屬工作區（v2.9.86）。

使用者圈選儀表板空間要求「我要在主程式」：把儀表板空間全部區塊
搬進主程式獨立工作區，一頁呈現。資料一律官方來源重新計算
（TWSE/TPEx/TAIFEX），不匯入儀表板 payload；標日期口徑、缺項明示。
區塊：今日重點、指數趨勢、法人金額/Top10、類股、漲跌家數、
成交排行、盤後籌碼報告+歷史、法人連續買賣超、事件行事曆、自選清單、
每日筆記、系統快照。st 與依賴由呼叫端注入。
"""

LOGIC_VERSION = 97  # v2.9.97 市場寬度+類股RS（v2.9.95 事件行事曆）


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



def _render_event_calendar(st, df_display, cal=None):
    """v2.9.95 事件行事曆：未來14天除權息（TWSE TWT48U_ALL）。

    失敗降級明示缺項＋MOPS 公開連結，不空白整頁；股東會/法說無
    OpenAPI 明示缺項。cal 可注入（測試用），None 時實際抓取；
    pytest 環境不打網路（比照 _fetch_overview）。
    """
    import os
    st.markdown("### 🗓️ 事件行事曆（未來14天除權息）")
    if cal is None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            cal = {"status": "unavailable", "events": [],
                   "missing": ["測試環境停用官方抓取，明示缺項不估計。",
                               "上櫃除權息預告：TPEx 無對應 OpenAPI，本表僅上市（TWSE TWT48U_ALL）。",
                               "股東會/法說會：MOPS 無 OpenAPI 快照，明示缺項；請至公開資訊觀測站查閱（不爬取網站）。"],
                   "mops_links": {
                       "公開資訊觀測站（股東會/法說會/重大訊息）":
                           "https://mopsov.twse.com.tw/mops/web/index"}}
        else:
            try:
                import importlib as _il
                _ec = _il.import_module("engines.event_calendar")
                if (getattr(_ec, "LOGIC_VERSION", 0) < 95
                        or not hasattr(_ec, "fetch_exdividend_calendar")):
                    _ec = _il.reload(_ec)
                cal = _ec.fetch_exdividend_calendar(days=14)
            except (ImportError, OSError, KeyError, TypeError, ValueError,
                    AttributeError, RuntimeError) as exc:
                cal = {"status": "unavailable", "events": [],
                       "missing": [f"事件行事曆抓取失敗（{type(exc).__name__}），"
                                   "明示缺項不編造。"],
                       "mops_links": {}}
    events = cal.get("events") or []
    if events:
        import pandas as _pd
        rows = [{"日期": e["date"], "代號": e["code"],
                 "名稱": e.get("name") or "缺項", "種類": e["kind"],
                 "現金股利（元）": e.get("cash_dividend"),
                 "股票股利配股率": e.get("stock_dividend_ratio")}
                for e in events]
        st.dataframe(df_display(_pd.DataFrame(rows)),
                     use_container_width=True, hide_index=True)
        st.caption(f"未來14天除權息共 {len(events)} 筆（TWSE TWT48U_ALL "
                   "上市預告，依日期排序）；實際除權息日以公司公告為準。")
    elif cal.get("status") == "empty":
        st.info("未來14天無上市除權息預告事件（官方全表查無），不編造。")
    else:
        st.warning("事件行事曆缺項：除權息預告暫無法取得，明示不估計、"
                   "不以舊表冒充。")
    for reason in cal.get("missing") or []:
        st.caption(f"缺項（不編造）：{reason}")
    links = cal.get("mops_links") or {}
    if links:
        st.caption("🔗 " + "｜".join(
            f"[{label}]({url})" for label, url in links.items()))



def _render_breadth_rs(st, df_display, payload=None):
    """v2.9.97 市場寬度＋類股輪動 RS（本機快取自算，標 universe/代表日）。

    payload 可注入（測試用）；None 時讀本機快取。快取不足明示缺項，
    不以小樣本冒充全市場。
    """
    st.markdown("### 🌡️ 市場寬度與類股輪動（本機快取自算）")
    if payload is None:
        try:
            import importlib as _il
            _mb = _il.import_module("engines.market_breadth")
            if getattr(_mb, "LOGIC_VERSION", 0) < 97:
                _mb = _il.reload(_mb)
            payload = _mb.load_breadth_from_db()
        except (ImportError, OSError, KeyError, TypeError, ValueError,
                AttributeError, RuntimeError) as exc:
            st.warning(f"市場寬度缺項：快取讀取失敗（{type(exc).__name__}），"
                       "明示不估計。")
            return
    breadth, rs_rows = payload
    if not breadth or breadth.get("status") != "ok":
        st.info("市場寬度缺項：本機快取普通股日線不足（雲端重啟後需先"
                "自動更新累積），不以小樣本冒充全市場。")
        return
    if breadth["universe"] < 300:
        st.warning(f"小樣本警示：universe 僅 {breadth['universe']} 檔"
                   "（種子/未同步完整快取），寬度與 RS 不代表全市場；"
                   "自動更新累積後自動擴大。")
    cols = st.columns(5)
    cols[0].metric("代表日", str(breadth["representative_date"]),
                   f"universe {breadth['universe']} 檔・排除落後 "
                   f"{breadth['lagging_excluded']} 檔")
    cols[1].metric("漲跌家數", f"漲 {breadth['up']} / 跌 {breadth['down']}",
                   f"平 {breadth['flat']}")
    for i, w in enumerate((20, 60, 200)):
        pct = breadth["above_ma_pct"].get(w)
        cols[2 + i].metric(f"站上 MA{w}",
                           f"{pct:.1f}%" if pct is not None else "缺項",
                           f"分母 {breadth['above_ma_denominator'].get(w, 0)} 檔")
    st.caption(f"250日新高 {breadth['new_high_250']}／新低 "
               f"{breadth['new_low_250']}（淨 {breadth['net_new_high']:+d}）"
               f"｜騰落線累加 {breadth['ad_line']:+d}（樣本 "
               f"{breadth['sample_start']}～{breadth['sample_end']}，"
               f"{breadth['sample_days']} 日）"
               + (f"｜站上MA60比例樣本內分位 "
                  f"{breadth['ma60_pct_sample_percentile']:.0f}%"
                  if breadth.get("ma60_pct_sample_percentile") is not None
                  else "｜樣本不足20日不給分位"))
    if breadth.get("ad_history"):
        st.line_chart([{"日期": d, "騰落線": v}
                       for d, v in breadth["ad_history"]],
                      x="日期", y="騰落線")
    if rs_rows:
        import pandas as _pd
        rows = [{"產業": r["industry"], "成分檔數": r["members"],
                 "20日等權報酬%": round(r["ret20_equal_weight"], 2),
                 "20日中位數%": round(r["ret20_median"], 2),
                 "RS20(pp)": round(r["rs20"], 2),
                 "RS動能5日(pp)": (round(r["rs_momentum_5d"], 2)
                                    if r["rs_momentum_5d"] is not None else None),
                 "象限": r["quadrant"]} for r in rs_rows]
        st.dataframe(df_display(_pd.DataFrame(rows)),
                     use_container_width=True, hide_index=True)
        st.caption(f"類股 RS 基準：{rs_rows[0]['benchmark']}；RS=類股20日"
                   "等權報酬−基準同期報酬，動能=RS近5交易日變化；"
                   "象限領漲/轉弱/轉強/落後為狀態描述。")
    else:
        st.caption("類股 RS 缺項：產業別或成分歷史不足（每產業需≥3檔"
                   "且20日歷史），明示不估計。")
    st.caption(breadth.get("caliber") or "")


def render_dashboard_workspace(st, *, app_version, auto_update_snapshot,
                               expected_close_date_str, data_health,
                               df_display, chip_deps) -> None:
    st.markdown(f"""<section class="tqai-page-hero">
      <div class="tqai-eyebrow">TQAI DASHBOARD · {app_version}</div><h1>📋 TQAI 儀表板</h1>
      <p>儀表板空間全部區塊搬進主程式：今日重點、指數、法人、類股、漲跌家數、成交排行、盤後籌碼報告與歷史、法人連續買賣超、事件行事曆（未來14天除權息）、自選清單、每日筆記、系統快照。官方資料計算，標日期口徑，缺項明示不編造。</p>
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

    # ---- 市場寬度與類股輪動（v2.9.97，失敗降級）----
    try:
        _render_breadth_rs(st, df_display)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"市場寬度暫無法顯示：{exc}（明示缺項，不編造）")

    # ---- 事件行事曆（v2.9.95，失敗降級不空白整頁）----
    try:
        _render_event_calendar(st, df_display)
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        st.warning(f"事件行事曆暫無法顯示：{exc}（明示缺項，不編造）")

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
