"""engines/ui_event_workspace.py — 事件研究（實驗）工作區渲染（v2.9.77 app.py 拆分第八步）。

自 app.py 抽離，行為不變：Phase A 突破事件盤點觸發與彙總呈現。
st 與相依物件由呼叫端注入（deps dict），避免頂層 import 新名稱
在 Streamlit Cloud 熱重載舊模組時 ImportError。
"""
import pandas as pd

LOGIC_VERSION = 94


def render_event_workspace(st, *, research_btn, ei_universe_label, ei_limit,
                           ei_resume, ei_sleep, deps) -> None:
    StockDirectoryEngine = deps["StockDirectoryEngine"]
    run_inventory = deps["run_inventory"]
    display_text = deps["display_text"]
    _df_display = deps["_df_display"]
    logger = deps["logger"]
    st.warning("🧪 實驗功能：事件研究僅盤點歷史事件分布（Phase A），不計算報酬、未做樣本外驗證，結果不得作為買賣依據。")
    st.caption("ℹ️ 公開資訊觀測站（MOPS）重大訊息：官方 OpenAPI t187ap04 僅當日快照，"
               "已整合至個股分析・基本面（標來源，公司輸入）；歷史重大訊息/法說/股東會"
               "無 OpenAPI 歷史端點，不爬取 MOPS 網站，請至 "
               "[公開資訊觀測站](https://mopsov.twse.com.tw/mops/web/index) 查閱。")
    if research_btn:
        universe_scope = "full" if ei_universe_label.startswith("全市場") else "watchlist"

        # 全市場模式如果 stock_directory 尚未建立，run_inventory() 內部
        # 會自動退回觀察名單並只寫進 log 檔案，使用者在 UI 上看不到這件事；
        # 這裡額外檢查一次，讓使用者在畫面上也能看到同樣的提醒。
        if universe_scope == "full":
            try:
                _dir_df = StockDirectoryEngine.list_universe(exclude_etf=True)
                if _dir_df.empty:
                    st.warning(
                        "⚠️ 全市場代碼目錄（stock_directory）尚未建立，"
                        "已自動退回使用「觀察名單」。若要真正篩選全市場，"
                        "請先執行 StockDirectoryEngine.refresh_all() 建立代碼清單。"
                    )
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
                st.warning("⚠️ 無法確認全市場代碼目錄狀態，若清單為空將自動退回觀察名單。")

        progress_bar = st.progress(0)
        status_text = st.empty()

        def _update_ei_progress(done, total, current_ticker):
            if total:
                progress_bar.progress(min(done / total, 1.0))
            status_text.caption(f"事件盤點中：{current_ticker} ({done}/{total})")

        with st.spinner("執行 Breakout Event Inventory 中（依範圍與檔數，可能需要一段時間）..."):
            try:
                ei_summary = run_inventory(
                    scope=universe_scope,
                    limit=(ei_limit if ei_limit and ei_limit > 0 else None),
                    resume=ei_resume,
                    sleep_sec=ei_sleep,
                    progress_callback=_update_ei_progress,
                )
                st.session_state["event_inventory_summary"] = ei_summary
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                st.session_state["event_inventory_summary"] = None
                st.error(f"⚠️ 事件盤點執行時發生錯誤：{e}")

        progress_bar.empty()
        status_text.empty()

    ei_summary = st.session_state.get("event_inventory_summary")

    if ei_summary is None:
        st.info("👈 請在左側設定篩選範圍後，點擊「🔬 開始事件盤點 (Phase A)」。")
    elif ei_summary.get("status") != "ok":
        st.warning(f"目前沒有可顯示的事件資料。狀態：{display_text(ei_summary.get('status'), missing='未知')}")
        st.markdown(f"**Stop Rule 判定：** {display_text(ei_summary.get('stop_rule_verdict'))}")
    else:
        st.markdown("## 🔬 突破事件盤點 — 第一階段彙總")

        verdict = ei_summary["stop_rule_verdict"]
        if verdict.startswith("GO"):
            st.success(f"✅ {verdict}")
        elif verdict.startswith("CAUTION"):
            st.warning(f"⚠️ {verdict}")
        else:
            st.error(f"🛑 {verdict}")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("事件總數", ei_summary["total_events"])
        m2.metric("有事件的股票數", ei_summary["distinct_tickers_with_events"])
        m3.metric("有量確認占比", f"{ei_summary['volume_confirmed_pct']}%")
        m4.metric("前10檔集中度", f"{ei_summary['top10_share_pct']}%")

        st.caption(
            f"資料期間：{ei_summary['date_range'][0]} ~ {ei_summary['date_range'][1]}　｜　"
            f"每年平均事件數：{display_text(ei_summary.get('events_per_year'))}"
        )
        if ei_summary.get("events_per_year_note"):
            st.caption(f"⚠️ {ei_summary['events_per_year_note']}")

        if ei_summary.get("concentration_warning"):
            st.warning(ei_summary["concentration_warning"])
        if ei_summary.get("temporal_concentration_warning"):
            st.warning(ei_summary["temporal_concentration_warning"])

        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown("**每檔股票事件數分布**")
            st.caption(
                f"中位數 {ei_summary['events_per_ticker_median']} ／ "
                f"P25 {ei_summary['events_per_ticker_p25']} ／ "
                f"P75 {ei_summary['events_per_ticker_p75']}"
            )
            top10_df = pd.DataFrame(
                list(ei_summary["top10_tickers"].items()), columns=["代碼", "事件數"]
            )
            st.dataframe(_df_display(top10_df), width="stretch", hide_index=True)
        with col_b:
            st.markdown("**量能 / ETF / 漲停 / 重複突破 占比**")
            st.caption(
                f"有量確認：{ei_summary['volume_confirmed_count']} 筆　｜　"
                f"無量確認：{ei_summary['volume_not_confirmed_count']} 筆　｜　"
                f"無法判斷：{ei_summary['volume_unknown_count']} 筆"
            )
            if ei_summary.get("etf_event_count") is not None:
                st.caption(f"ETF 事件：{ei_summary['etf_event_count']} 筆 ({ei_summary['etf_event_pct']}%)")
            if ei_summary.get("limit_up_event_count") is not None:
                st.caption(
                    f"漲停突破：{ei_summary['limit_up_event_count']} 筆 "
                    f"({ei_summary['limit_up_event_pct']}%) — 這些事件當天很可能無法實際成交進場"
                )
            if ei_summary.get("repeat_event_pct") is not None:
                st.caption(f"重複突破(同股票第2次以上)占比：{ei_summary['repeat_event_pct']}%")
            if ei_summary.get("liquidity_breakdown"):
                st.caption(f"流動性分布：{ei_summary['liquidity_breakdown']}"
                           f"（低流動性占比 {display_text(ei_summary.get('low_liquidity_pct'))}%）")

        st.markdown("---")
        st.markdown("#### 📄 原始事件明細")
        try:
            from research.event_inventory import EVENTS_CSV
            events_raw_df = pd.read_csv(EVENTS_CSV, encoding="utf-8-sig")
            st.caption(f"共 {len(events_raw_df)} 筆原始事件，Summary 只是從這份資料算出來的統計摘要。")
            st.dataframe(_df_display(events_raw_df), width="stretch", hide_index=True)
            st.download_button(
                "⬇️ 下載原始事件 CSV", data=events_raw_df.to_csv(index=False).encode("utf-8-sig"),
                file_name="breakout_events_raw.csv", mime="text/csv",
            )
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
            st.caption("（尚未找到原始事件 CSV，可能是這次盤點沒有偵測到任何事件。）")

        try:
            from research.event_inventory import ERRORS_CSV
            errors_df = pd.read_csv(ERRORS_CSV, encoding="utf-8-sig")
            if not errors_df.empty:
                with st.expander(f"⚠️ 有 {len(errors_df)} 檔股票處理失敗，點擊查看"):
                    st.dataframe(_df_display(errors_df), width="stretch", hide_index=True)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
            logger.exception('suppressed exception in %s', __name__)
