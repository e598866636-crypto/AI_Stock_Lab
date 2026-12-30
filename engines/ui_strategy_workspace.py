"""engines/ui_strategy_workspace.py — Anna 策略候選渲染（v2.9.74 app.py 拆分第六步）。

自 app.py 抽離，行為不變：四週期候選、過濾排除清單、風險控制規則；
v2.9.74 另加候選驗證紀錄（固定錨點、事後檢查表、勝率未驗證標示，
見 engines/pick_validation.py）。st 與依賴由呼叫端注入；app.py 以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組
ImportError。
"""

LOGIC_VERSION = 96  # v2.11.8 補抓後重篩/漲跌缺項明示


def render_strategy_workspace(st, *, _auto_update_snapshot, _intraday_cached,
                              _df_display, display_text, _set_navigation_mode,
                              _render_wantgoo_links):
    # v2.11.8：operation_desk 無守衛 from-import 會沿用雲端舊模組
    # （近漲停/流動性新過濾未生效根源），強制 reload 至新邏輯。
    import engines.operation_desk as _od
    if getattr(_od, "LOGIC_VERSION", 0) < 119:
        import importlib as _il_od; _od = _il_od.reload(_od)
    HORIZONS, RISK_RULES = _od.HORIZONS, _od.RISK_RULES
    attach_intraday_prices, select_picks = _od.attach_intraday_prices, _od.select_picks
    st.markdown("### 🎯 Anna 策略候選")
    st.caption("策略候選清單（Anna 依公開資料與量化條件篩選）")
    st.caption("Anna 從台股挑選短線／隔日沖／波段／長線候選，附理由、參考進場區間、參考停損、目標與失效條件。"
               "狀態描述、非買賣建議、無獲利保證；情境機率為判斷式估計、未經校準；最終交易由你本人執行，不自動下單。")
    try:
        import importlib as _il2
        import engines.trend_signals as _ts2
        _il2.reload(_ts2)
        import os as _os2
        from engines.config import DEFAULT_DB_PATH as _DBP2
        _db_mtime2 = _os2.path.getmtime(_DBP2) if _os2.path.exists(_DBP2) else 0
        @st.cache_data(ttl=600, show_spinner=False)
        def _desk_scan(_mtime, _logic):
            return _ts2.scan_cached_strength()
        _scan = _desk_scan(_db_mtime2, LOGIC_VERSION)
        if _scan is not None and not _scan.empty:
            _fresh2 = _ts2.scan_freshness(_scan)
            if _fresh2["status"] == "stale":
                st.warning(_fresh2["message"])
    except (ImportError, OSError, KeyError, TypeError, ValueError) as _e:
        _scan = None
        st.warning(f"篩選暫無法產生：{_e}")
    if _scan is None or _scan.empty:
        _desk_stats, _desk_latest, _ = _auto_update_snapshot()
        _desk_cached = int(_desk_stats.get("cached_tickers") or 0)
        st.warning(f"目前快取 {_desk_cached} 檔（全市場門檻 850 檔）、資料日期 "
                   f"{_desk_latest or '未知'}，可篩選檔數不足（需 ≥80 根日 K）。"
                   "程式開啟時會自動輪替補齊至 850 檔或 3 輪上限；"
                   "若尚未達標，按下方按鈕立即續跑同步。")
        _dc1, _dc2 = st.columns(2)
        if _dc1.button("🔄 立即補齊同步", key="desk_sync_now", type="primary"):
            st.session_state["auto_update_attempted"] = False
            st.rerun()
        _dc2.button("前往資料管理・同步頁籤 →", key="desk_goto_sync",
                    on_click=_set_navigation_mode, args=("🤖 資料同步",))
    else:
        st.caption(f"篩選範圍：本機快取 {len(_scan)} 檔（已排除 ETF）；快取越多選股越完整，"
                   "非全市場即時排名。短線/隔日沖另用 TWSE MIS 盤中資料。")
        _rows = _scan.to_dict("records")
        # 盤中：只查強勢候選前 30 檔，節流官方端點
        _cand = [r for r in _rows if (r.get("trend_score") or 0) >= 45][:30]
        _d = _intraday_cached(",".join(str(r["代號"]) for r in _cand)) if _cand else {}
        _intra = {q["code"]: q for q in _d.get("stocks", [])}
        _picks, _excluded = select_picks(_rows, _intra, return_excluded=True)
        # 補抓所有入選股的 MIS 盤中價（波段/長線入選者可能不在前 30 候選內）
        _missing = sorted({pk["code"] for _l in _picks.values() for pk in _l} - set(_intra))
        if _missing:
            _d2 = _intraday_cached(",".join(str(c) for c in _missing))
            _intra.update({q["code"]: q for q in _d2.get("stocks", [])})
            if _d2.get("as_of"):
                _d = _d2
            # v2.11.7：補抓後重篩（近漲停/流動性過濾實際強制），
            # 只 attach 貼價會讓補抓才發現的近漲停者留在名單。
            _picks, _excluded = select_picks(_rows, _intra,
                                             return_excluded=True)
        st.caption(f"盤中資料時間：{display_text(_d.get('as_of'), missing='未知')}｜來源：{display_text(_d.get('source'), missing='未知')}｜"
                   "價格欄為 MIS 盤中價；抓不到者標明快取收盤日期（非即時）。")
        for _hz in HORIZONS:
            st.markdown(f"#### {_hz}候選")
            if _hz in ("短線", "隔日沖"):
                st.warning("高風險週期：TQAI 證據弱，追價與隔日跳空虧損常見，部位請嚴格控制。")
            if not _picks[_hz]:
                st.info(f"目前無符合{_hz}判準的候選（不硬湊名單）。")
                continue
            st.dataframe(_df_display([{"代號": pk["code"], "名稱": pk["name"],
                           "盤中價/價格": pk["price"],
                           "漲跌%": (pk.get("change_pct") if pk.get("change_pct") is not None
                                     else "無盤中漲跌（快取收盤）"),
                           "價格來源": pk.get("price_source"),
                           "快取收盤": pk.get("cached_close"),
                           "快取日期": pk.get("cached_date"),
                           "趨勢強度指數": round(pk["trend_score"], 1) if pk["trend_score"] is not None else None,
                           "理由": pk["rationale"], "參考進場區間": pk["entry_zone"],
                           "參考停損": pk["stop"], "參考目標": pk["target"],
                           "失效條件": pk["invalidation"], "情境機率（未校準）": pk["probability"]}
                          for pk in _picks[_hz]]), width="stretch", hide_index=True)
        st.caption("排序鍵：波段依趨勢強度指數由高至低、長線依 60 日漲幅（mom60）由高至低、"
                   "短線/隔日沖依盤中漲幅。")
        st.caption("過濾規則：流動性（近20日均成交金額≥5,000萬且均量≥300張）、"
                   "四週期近漲停不追、短線/隔日沖量能、波段乖離季線≤25%、長線不破季線；"
                   "機率為公式估計未校準。")
        if _excluded:
            # v2.9.63：同一檔可能在多週期被排除，計數以不重複檔數為準
            _excl_unique = len({e.get("code") for e in _excluded})
            with st.expander(f"被過濾排除的候選（{_excl_unique} 檔、{len(_excluded)} 筆週期紀錄，含原因）"):
                st.dataframe(_df_display(_excluded), width="stretch", hide_index=True)
        st.markdown("#### 風險控制規則")
        for _r in RISK_RULES:
            st.markdown(f"- {_r}")

        # v2.9.74 驗證紀錄自動化：固定錨點不改寫，事後檢查與勝率未驗證標示
        st.markdown("#### 候選驗證紀錄（固定錨點）")
        from engines.pick_validation import (anchor_to_markdown, evaluate_anchor,
                                             make_anchor_record, summarize_outcomes)
        if st.button("📌 固定本次候選為驗證錨點", key="desk_anchor_fix"):
            st.session_state["desk_anchor"] = make_anchor_record(
                _picks, as_of=_d.get("as_of"), source=_d.get("source"),
                cache_size=len(_scan), data_date=_d.get("as_of"))
        _anchor = st.session_state.get("desk_anchor")
        if _anchor:
            st.caption(f"錨點 {_anchor['anchor_id']}｜時間 {_anchor['as_of']}｜"
                       f"快取 {_anchor['cache_size']} 檔｜{_anchor['label']}")
            _bars = {}
            for _r in _anchor["records"]:
                _q = _intra.get(_r["code"]) or {}
                if _q.get("price") is not None:
                    _bars[_r["code"]] = [{"date": _d.get("as_of"),
                                          "high": _q.get("high") or _q["price"],
                                          "low": _q.get("low") or _q["price"],
                                          "close": _q["price"]}]
            _rows_eval = evaluate_anchor(_anchor, _bars)
            _sum = summarize_outcomes(_rows_eval)
            st.dataframe(_df_display(_rows_eval), width="stretch", hide_index=True)
            st.caption(f"即時對照（非事後結案）：目標 {_sum['overall']['target']}／"
                       f"停損 {_sum['overall']['stop']}／未結案 {_sum['overall']['open']}／"
                       f"無資料 {_sum['overall']['no_data']}；勝率 "
                       f"{_sum['overall']['win_rate_pct']}%。{_sum['label']}")
            st.download_button("⬇️ 下載驗證紀錄 Markdown",
                               anchor_to_markdown(_anchor, _rows_eval),
                               file_name=f"anna-picks-anchor-{_anchor['anchor_id']}.md",
                               key="desk_anchor_download")
        else:
            st.caption("尚未固定錨點；固定後錨點價與參考停損/目標不隨盤中價格改寫，"
                       "供事後檢查。勝率未驗證、樣本不足前僅供紀錄對照。")
        _render_wantgoo_links(keys={"ranking", "major_rank", "foreign_rank", "industry"})

    # v2.9.88 投資組合風控入口：集中度/相關性/單日風險上限（手動權重）
    with st.expander("🛡️ 投資組合風控（集中度／相關性／單日風險上限）"):
        st.caption("輸入持股權重（代碼:權重，逗號分隔，如 2330:40,2454:30,2881:30）；"
                   "相關性需本機快取日K報酬，資料不足明示，不編造。")
        if st.button("⭐ 載入自選清單部位權重", key="portfolio_risk_from_watchlist"):
            try:
                from engines.db_engine import DatabaseEngine as _DBE
                from engines.portfolio_risk import weights_from_watchlist as _wfw
                _wl = _DBE.list_watchlist()
                _res_w = _wfw(_wl.to_dict("records") if not _wl.empty else [])
                if _res_w["status"] == "ok":
                    st.session_state["portfolio_risk_weights"] = ",".join(
                        f"{c}:{w:.0f}" for c, w in _res_w["weights"].items())
                    st.success(_res_w["message"])
                else:
                    st.warning(_res_w["message"])
            except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError) as _we:
                st.warning(f"自選權重載入失敗：{_we}")
        _pr_text = st.text_input("持股權重", key="portfolio_risk_weights",
                                 placeholder="2330:40,2454:30,2881:30")
        _pr_limit = st.number_input("單日風險上限 VaR95（%）", min_value=0.1,
                                    max_value=20.0, value=2.0, step=0.1,
                                    key="portfolio_risk_limit")
        if st.button("計算組合風控", key="portfolio_risk_btn") and _pr_text.strip():
            from engines.portfolio_risk import concentration as _conc
            _weights = {}
            for _part in _pr_text.split(","):
                if ":" in _part:
                    _c, _w = _part.split(":", 1)
                    try:
                        _weights[_c.strip()] = float(_w)
                    except ValueError:
                        pass
            _res = _conc(_weights)
            if _res["status"] != "ok":
                st.warning(_res["message"])
            else:
                _c1, _c2, _c3 = st.columns(3)
                _c1.metric("HHI 集中度", _res["hhi"])
                _c2.metric("有效檔數", _res["effective_n"])
                _c3.metric("最大單檔", f"{_res['top_code']} {_res['top_weight']:.1%}")
                for _f in _res["flags"]:
                    st.markdown(f"- {_f}")
                st.caption("相關性與單日風險需報酬/波動序列：請於個股分析同步資料後，"
                           "由 engines.portfolio_risk.correlation_summary / daily_risk_limit 計算；"
                           f"目前上限設定 {_pr_limit:.1f}%。")


    # v2.9.93 訊號追蹤帳本呈現
    with st.expander("📒 訊號追蹤帳本（凍結／5・20日對帳）"):
        try:
            from engines.ui_signal_ledger import render_signal_ledger as _rsl
            _rsl(st, df_display=_df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError) as _le:
            st.warning(f"訊號帳本暫無法呈現：{_le}")
