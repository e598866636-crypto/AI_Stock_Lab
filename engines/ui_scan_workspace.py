"""engines/ui_scan_workspace.py — 條件篩選（自訂清單）工作區渲染
（v2.9.78 app.py 拆分第九步）。

自 app.py 抽離，行為不變：自訂清單解析、批次篩選、排行/產業輪動/
投組風險呈現。st 與相依物件由呼叫端以 deps dict 注入；app.py 以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組
ImportError。結果存 session_state 的既有行為（互動 rerun 不消失）
維持不變。
"""

LOGIC_VERSION = 96


def render_scan_workspace(st, *, scan_btn, custom_list, top_n,
                          use_cache_scan, deps) -> None:
    ScannerEngine = deps['ScannerEngine']
    IndustryEngine = deps['IndustryEngine']
    PortfolioEngine = deps['PortfolioEngine']
    SectorRotationEngine = deps['SectorRotationEngine']
    _resolve_custom_scan_list = deps['_resolve_custom_scan_list']
    _df_display = deps['_df_display']
    logger = deps['logger']
    pd = deps['pd']
    np = deps['np']
    if scan_btn:
        if custom_list.strip():
            scan_tickers, resolve_warnings = _resolve_custom_scan_list(custom_list)
            for w in resolve_warnings:
                st.warning(w)
            if not scan_tickers:
                st.error("⚠️ 自訂清單解析後沒有任何有效的股票代碼，請確認輸入內容，或留空使用預設清單。")
        else:
            scan_tickers = ScannerEngine.DEFAULT_WATCHLIST

        if scan_tickers:
            progress_bar = st.progress(0)
            status_text = st.empty()

            def _update_progress(done, total, current_ticker):
                progress_bar.progress(done / total)
                status_text.caption(f"篩選中：{current_ticker} ({done}/{total})")

            result_df, error_df = ScannerEngine.scan(
                tickers=scan_tickers, use_cache=use_cache_scan, progress_callback=_update_progress
            )

            progress_bar.empty()
            status_text.empty()

            st.session_state["scan_result_df"] = result_df
            st.session_state["scan_error_df"] = error_df
            st.session_state["scan_ticker_count"] = len(scan_tickers)

    if "scan_result_df" in st.session_state:
        result_df = st.session_state["scan_result_df"]
        error_df = st.session_state["scan_error_df"]

        # ⚠️ 修正說明：ScannerEngine.scan() 的原始回傳結果並沒有「產業」欄位——
        # 這欄位原本只在 IndustryEngine.rank_industries() 內部算給畫面顯示用，
        # 沒有寫回 result_df 本身。PortfolioEngine.build_portfolio() 需要這個
        # 欄位做產業集中度上限計算，原本呼叫時才發現缺欄位而失敗
        # （錯誤訊息:「缺少必要欄位：產業」）。這裡在 result_df 一取出來就
        # 統一補上，讓後面所有用到它的地方（產業排名／產業輪動／投資組合
        # 建構）都能一致地拿到這個欄位，不用各自重複計算。
        if not result_df.empty and "產業" not in result_df.columns:
            result_df = result_df.copy()
            result_df["產業"] = result_df["代碼"].apply(lambda code: IndustryEngine.get_industry(code))

        st.markdown(f"## 📡 條件篩選（自訂清單） (共 {st.session_state['scan_ticker_count']} 檔，非全市場)")

        if result_df.empty:
            st.error("篩選失敗，所有股票皆無法取得資料，請確認代碼是否正確或網路連線。")
            # v2.9.21：把每檔真正的失敗原因攤開來（先前只顯示上面那句，無法判斷是限流、斷線或代碼錯誤）
            if error_df is not None and not error_df.empty and "錯誤訊息" in error_df.columns:
                _msg_counts = error_df["錯誤訊息"].astype(str).str.slice(0, 300).value_counts()
                st.markdown("**失敗原因統計（同一原因合併）：**")
                for _msg, _cnt in _msg_counts.head(5).items():
                    st.code(f"{_cnt} 檔：{_msg}", language=None)
                _lower = " ".join(_msg_counts.index).lower()
                if any(k in _lower for k in ("ratelimit", "rate limit", "too many requests", "429")):
                    st.info("看起來是 Yahoo Finance 速率限制：請等待數分鐘後再篩選，或縮小篩選清單、勾選使用快取。")
                elif any(k in _lower for k in ("connection", "timeout", "timed out", "resolve", "ssl", "網路")):
                    st.info("看起來是網路連線問題：請檢查本機網路、代理或防火牆是否能連到 Yahoo Finance。")
            with st.expander("⚠️ 完整失敗清單"):
                st.dataframe(_df_display(error_df), width="stretch", hide_index=True)
        else:
            st.success(f"✅ 篩選完成，成功 {len(result_df)} 檔，失敗 {len(error_df)} 檔。")

            _scan_sort_label = st.selectbox(
                "排行排序鍵", ["趨勢強度指數（預設）", "實驗評分（ai_score，未驗證）"],
                key="scan_sort_by",
                help="預設依趨勢強度指數；ai_score 短線 IC 接近零，僅供研究對照。")
            _scan_sort_by = "ai_score" if _scan_sort_label.startswith("實驗") else "trend"
            st.markdown(f"### 🏆 Top {top_n} 排行（依 {_scan_sort_label} 排序）")
            top_df = ScannerEngine.get_top_n(result_df, top_n, sort_by=_scan_sort_by)
            st.dataframe(_df_display(top_df), width="stretch", hide_index=True)

            st.markdown("---")
            st.markdown("### 🚦 硬性篩選條件")
            st.caption(
                "⚠️ 這是對本次篩選結果做「事後依序篩選」，不是重跑計算——每一關淘汰"
                "掉的股票就不會進入下一關，讓你清楚看到候選名單是怎麼從全部標的"
                "一路篩到最後幾檔的，缺值的股票在該關一律放行（資料不足不等於不合格）。"
            )
            gate_col1, gate_col2, gate_col3, gate_col4, gate_col5 = st.columns(5)
            with gate_col1:
                gate_bullish = st.checkbox("Gate1 排除空頭", value=True, key="gate_bullish")
            with gate_col2:
                gate_liquid = st.checkbox("Gate2 排除極低流動性", value=True, key="gate_liquid")
            with gate_col3:
                gate_canslim = st.number_input("Gate3 CAN SLIM≥", min_value=0, max_value=100, value=60, key="gate_canslim")
            with gate_col4:
                gate_rs = st.number_input("Gate4 RS Rating≥", min_value=0, max_value=99, value=70, key="gate_rs")
            with gate_col5:
                gate_grade = st.selectbox("條件5 動能等級（實驗）≥", ["D", "C", "B", "A"], index=2, key="gate_grade")

            gate_result = ScannerEngine.apply_hard_gates(
                result_df, require_bullish_market=gate_bullish, exclude_illiquid=gate_liquid,
                min_canslim_score=gate_canslim, min_rs_rating=gate_rs, min_momentum_grade=gate_grade,
            )
            funnel_df = pd.DataFrame(gate_result["funnel"])
            if not funnel_df.empty:
                fcol1, fcol2 = st.columns([2, 1])
                with fcol1:
                    st.dataframe(_df_display(funnel_df.rename(columns={"gate": "關卡", "count": "剩餘檔數"})),
                                 width="stretch", hide_index=True)
                with fcol2:
                    st.metric("最終通過候選數", f"{len(gate_result['passed'])} / {len(result_df)}")
            if not gate_result["passed"].empty:
                gate_show_cols = [c for c in ["排名", "代碼", "標的", "產業", "趨勢強度指數", "實驗評分（ai_score）", "市場狀態",
                                               "流動性", "CANSLIM評分", "RS Rating", "動能等級（實驗）"]
                                   if c in gate_result["passed"].columns]
                st.dataframe(_df_display(gate_result["passed"][gate_show_cols]), width="stretch", hide_index=True)
            else:
                st.caption("目前設定的關卡門檻下，沒有標的能通過全部五關。")
            with st.expander(f"🔍 查看被淘汰的 {len(gate_result['rejected'])} 檔標的與淘汰原因"):
                if not gate_result["rejected"].empty:
                    reject_show_cols = [c for c in ["代碼", "標的", "淘汰關卡"] if c in gate_result["rejected"].columns]
                    st.dataframe(_df_display(gate_result["rejected"][reject_show_cols]), width="stretch", hide_index=True)

            st.markdown("---")
            st.markdown("### 💾 選股策略保存與名單變化（diff）")
            st.caption("保存本次硬性篩選通過名單與參數；之後重跑可比對新增/移除/續留。"
                       "同名保存＝更新為最新一次（diff 對象為上次保存 vs 本次）。"
                       "雲端檔案系統不持久，保存可能隨重啟清空。")
            try:
                import importlib as _il_ss
                import engines.strategy_store as _ss_mod
                if getattr(_ss_mod, "LOGIC_VERSION", 0) < 96:
                    _il_ss.reload(_ss_mod)
                _gate_codes = (gate_result["passed"]["代碼"].astype(str).tolist()
                               if not gate_result["passed"].empty else [])
                _ss_name = st.text_input("策略名稱", key="saved_strategy_name",
                                         placeholder="例如：強勢股五關")
                _ss_c1, _ss_c2 = st.columns(2)
                if _ss_c1.button("💾 保存本次名單", key="saved_strategy_save"):
                    from datetime import date as _date_ss
                    try:
                        _saved = _ss_mod.save_strategy(
                            _ss_name,
                            {"gate_bullish": bool(gate_bullish),
                             "gate_liquid": bool(gate_liquid),
                             "min_canslim": int(gate_canslim),
                             "min_rs": int(gate_rs),
                             "min_momentum_grade": str(gate_grade),
                             "sort_by": _scan_sort_by},
                            _gate_codes, _date_ss.today().isoformat())
                        st.success(f"已保存「{_saved['name']}」{_saved['count']} 檔"
                                   f"（執行日 {_saved['run_date']}）")
                    except (ValueError, OSError, RuntimeError) as _e:
                        st.warning(f"保存失敗：{_e}")
                _strategies = _ss_mod.list_strategies()
                if _strategies:
                    _sel_name = st.selectbox(
                        "已保存策略", [x["name"] for x in _strategies],
                        key="saved_strategy_select")
                    _sel = next(x for x in _strategies if x["name"] == _sel_name)
                    st.caption(f"上次保存：{_sel['run_date']}・{_sel['count']} 檔・"
                               f"參數 {_sel['params']}")
                    _diff = _ss_mod.diff_tickers(_sel["tickers"], _gate_codes)
                    _dc = st.columns(4)
                    _dc[0].metric("新增", _diff["added_count"])
                    _dc[1].metric("移除", _diff["removed_count"])
                    _dc[2].metric("續留", _diff["kept_count"])
                    _dc[3].metric("名單週轉率", f"{_diff['turnover_pct']}%")
                    st.dataframe(_df_display(pd.DataFrame([
                        {"變化": "新增", "代碼": ", ".join(_diff["added"]) or "—"},
                        {"變化": "移除", "代碼": ", ".join(_diff["removed"]) or "—"},
                        {"變化": "續留", "代碼": ", ".join(_diff["kept"]) or "—"},
                    ])), width="stretch", hide_index=True)
                    if _ss_c2.button("🗑️ 刪除所選策略", key="saved_strategy_delete"):
                        _ss_mod.delete_strategy(_sel_name)
                        st.rerun()
                else:
                    st.caption("尚無保存策略。")
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
                st.caption(f"⚠️ 策略保存功能暫不可用：{_e}")

            st.markdown("---")
            st.markdown("### 🚀 A 級強勢股候選（實驗） (Momentum A-Grade Candidates)")
            st.caption("依「強勢股九層條件過濾評分（完整評分滿分 100 分、含年線濾網與跨股票排名層）」篩選，總分需 ≥ 85 分且已站穩年線才會列為 A 級；未評排名層時實際滿分 75 分（見「動能實際滿分」欄），結構上拿不到 A 級。")
            a_grade_df = ScannerEngine.get_a_grade_candidates(result_df)
            if a_grade_df.empty:
                st.caption("目前篩選名單中沒有符合 A 級門檻的標的。")
            else:
                # 版本相容性保護：只顯示目前 result_df 實際存在的欄位，避免
                # scanner_engine.py 版本沒對齊（例如缺少新版才有的短線/波段/
                # 長線/未來走向欄位）時整頁直接 KeyError 崩潰。
                preferred_cols = ["排名", "標的", "市場別", "收盤價", "趨勢強度指數", "動能強度評分（實驗）", "動能等級（實驗）", "實驗評分（ai_score）",
                                  "買進訊號", "假突破警報", "操作建議", "短線建議", "波段建議", "長線建議", "未來走向"]
                show_cols = [c for c in preferred_cols if c in a_grade_df.columns]
                missing_cols = [c for c in preferred_cols if c not in a_grade_df.columns]
                if missing_cols:
                    st.caption(f"⚠️ 偵測到 scanner_engine.py 版本較舊，缺少欄位：{', '.join(missing_cols)}（請確認已更新 engines/scanner_engine.py 與 engines/timeframe_engine.py 並重啟服務）")
                st.dataframe(_df_display(a_grade_df[show_cols]), width="stretch", hide_index=True)
                st.caption("⚠️ A級代表『當下技術結構符合強勢股七層條件過濾條件』，不代表保證持續大幅上漲，仍請留意下方假突破警示與個股風險。")

            st.markdown("---")
            st.markdown("### 🛡️ 假突破警示 (Fake-Signal / Trap Radar)")
            st.caption("彙整近期觸發 MACD 背離或假突破/假跌破警報的標的，依趨勢強度指數排序。")
            trap_df = ScannerEngine.get_trap_alerts(result_df)
            if trap_df.empty:
                st.caption("✅ 篩選名單中目前無標的觸發背離或假突破/假跌破警報。")
            else:
                preferred_cols_trap = ["排名", "標的", "市場別", "收盤價", "趨勢強度指數", "實驗評分（ai_score）", "動能強度評分（實驗）",
                                       "假突破警報", "賣出訊號", "操作建議", "短線建議", "波段建議", "未來走向"]
                show_cols_trap = [c for c in preferred_cols_trap if c in trap_df.columns]
                missing_cols_trap = [c for c in preferred_cols_trap if c not in trap_df.columns]
                if missing_cols_trap:
                    st.caption(f"⚠️ 偵測到 scanner_engine.py 版本較舊，缺少欄位：{', '.join(missing_cols_trap)}（請確認已更新 engines/scanner_engine.py 與 engines/timeframe_engine.py 並重啟服務）")
                st.dataframe(_df_display(trap_df[show_cols_trap]), width="stretch", hide_index=True)
                st.caption("⚠️ 假突破警報代表近期偵測到MACD背離或價格假突破/假跌破收回，動能可能已經或即將失效，請留意追高/殺低風險。")

            st.markdown("---")
            st.markdown("### 🏭 產業強弱排名")
            industry_df = IndustryEngine.rank_industries(result_df)
            if industry_df.empty:
                st.caption("⚠️ 尚無法產生產業排名（篩選結果為空，或股票代碼皆不在預設產業對照表中）。")
            else:
                st.dataframe(_df_display(industry_df), width="stretch", hide_index=True)

                industry_options = industry_df["產業"].tolist()
                selected_industry = st.selectbox(
                    "🔍 點選查看該產業內的成分股表現", industry_options, key="industry_select"
                )
                if selected_industry:
                    constituents = IndustryEngine.get_industry_constituents(result_df, selected_industry)
                    st.dataframe(_df_display(constituents), width="stretch", hide_index=True)

                st.markdown("#### 🔁 產業輪動觀察（時間序列版）")
                st.caption(
                    "⚠️ 上面的產業排名是「這次篩選當下」的單一快照；這裡改用本次篩選名單裡每檔股票"
                    "的歷史股價，計算「等權重」平均報酬曲線，觀察最近5日/20日/60日哪個產業動能"
                    "轉強或轉弱。這不是市值加權的真正產業指數，樣本也僅限本次篩選名單，僅供參考。"
                )
                rotation_btn = st.button("🔁 計算產業輪動（讀取歷史股價）", key="rotation_btn")
                if rotation_btn:
                    with st.spinner("計算產業輪動中..."):
                        try:
                            scan_codes = result_df["代碼"].astype(str).tolist()
                            st.session_state["rotation_report"] = SectorRotationEngine.build_rotation_report(
                                tickers=scan_codes, use_cache=use_cache_scan
                            )
                        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                            st.session_state["rotation_report"] = {"status": "unavailable", "error": str(e)}

                rotation_report = st.session_state.get("rotation_report")
                if rotation_report and rotation_report.get("status") == "ok":
                    st.dataframe(_df_display(rotation_report["rotation_table"]), width="stretch", hide_index=True)
                    st.line_chart(rotation_report["return_curves"])
                    if rotation_report.get("failed_tickers"):
                        st.caption(f"⚠️ 以下股票歷史股價抓取失敗，未列入產業輪動計算：{', '.join(rotation_report['failed_tickers'])}")
                elif rotation_report and rotation_report.get("status") == "unavailable":
                    st.caption("⚠️ 目前資料不足以計算產業輪動（可能是篩選名單股票太少、都是ETF/未分類，或歷史資料不足）。")

            st.markdown("---")
            st.markdown("### 🎓 基本面綜合評估（實驗） Top 候選 (五維度評分，快速模式)")
            st.caption("⚠️ 批次篩選為了效能，刻意不對每檔股票額外呼叫籌碼/基本面外部資料源，籌碼面改用OBV/量能代理、基本面與財務面顯示中性分數，僅供初步篩選；決定下單前建議點進「個股分析」查看該股完整的五維度評分（會自動帶入真實籌碼與基本面資料）。")
            academy_top_df = ScannerEngine.get_academy_top_n(result_df, n=top_n, min_grade="B")
            if academy_top_df.empty:
                st.caption("目前篩選名單中沒有符合 B 級以上門檻的標的（快速模式下基本面/財務面為中性分數，門檻天生較難達到）。")
            else:
                preferred_cols_ac = ["排名", "標的", "市場別", "收盤價", "綜合評級（實驗）", "綜合評分（實驗）",
                                     "市場面評分", "基本面評分", "技術面評分", "籌碼面評分", "財務面評分", "實驗評分（ai_score）", "動能等級（實驗）"]
                show_cols_ac = [c for c in preferred_cols_ac if c in academy_top_df.columns]
                st.dataframe(_df_display(academy_top_df[show_cols_ac]), width="stretch", hide_index=True)

            dim_weakest = ScannerEngine.get_dimension_weakest(result_df)
            if dim_weakest:
                st.caption(f"📊 本次篩選名單維度分析：最弱維度為「{dim_weakest['最弱維度']}」(平均 {dim_weakest['最弱維度平均分']} 分)，最強維度為「{dim_weakest['最強維度']}」(平均 {dim_weakest['最強維度平均分']} 分)。")

            st.markdown("---")
            st.markdown("### ⚡ 三項評分一致性 (趨勢強度指數 + 動能強度評分（實驗） + 綜合評級（實驗） 三者皆看好)")
            st.caption("三套評分系統分別回答短期/動能/中長期三個不同時間尺度的問題，三者同時共識代表短中長期角度一致，非保證獲利。")
            consensus_df = ScannerEngine.get_multi_signal_consensus(result_df)
            if consensus_df.empty:
                st.caption("目前篩選名單中沒有三個信號同時共識看好的標的。")
            else:
                preferred_cols_cs = ["排名", "標的", "市場別", "收盤價", "趨勢強度指數", "實驗評分（ai_score）", "動能強度評分（實驗）", "綜合評分（實驗）", "一致性程度", "綜合評級（實驗）", "動能等級（實驗）"]
                show_cols_cs = [c for c in preferred_cols_cs if c in consensus_df.columns]
                st.dataframe(_df_display(consensus_df[show_cols_cs]), width="stretch", hide_index=True)

            st.markdown("---")
            st.markdown("### 💼 投資組合建構 (Portfolio Construction)")
            st.caption(
                "⚠️ 規則式（反波動度加權＋產業集中度上限）資金配置建議，不是嚴謹的最佳化結果，"
                "也不是下單指令，僅供參考起點，下單前請自行覆核。"
            )
            pf_col1, pf_col2, pf_col3, pf_col4 = st.columns(4)
            with pf_col1:
                pf_top_n = st.number_input("最多持股檔數", min_value=2, max_value=30, value=10, key="pf_top_n")
            with pf_col2:
                pf_min_score = st.number_input("實驗評分（ai_score） 門檻", min_value=0, max_value=100, value=70, key="pf_min_score")
            with pf_col3:
                pf_industry_cap = st.number_input("單一產業權重上限(%)", min_value=10, max_value=100, value=30, key="pf_industry_cap")
            with pf_col4:
                pf_capital = st.number_input("預計投入資金(元)", min_value=10000, value=1000000, step=10000, key="pf_capital")
            pf_exclude_illiquid = st.checkbox(
                "排除極低流動性標的 (🔴，v2.9.7 新增)", value=True, key="pf_exclude_illiquid",
                help="日均成交值過低的股票，建議權重算得再精確也很難照建議金額進出，預設排除。"
            )

            if st.button("💼 建立建議投資組合", key="pf_build_btn"):
                try:
                    st.session_state["portfolio_result"] = PortfolioEngine.build_portfolio(
                        result_df, top_n=pf_top_n, min_ai_score=pf_min_score,
                        max_industry_weight_pct=pf_industry_cap, capital=pf_capital,
                        exclude_illiquid=pf_exclude_illiquid,
                    )
                except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                    st.session_state["portfolio_result"] = {"status": "empty", "note": f"⚠️ 建立投資組合時發生錯誤：{e}"}

            portfolio_result = st.session_state.get("portfolio_result")
            if portfolio_result:
                if portfolio_result["status"] != "ok":
                    st.warning(portfolio_result["note"])
                else:
                    st.dataframe(_df_display(portfolio_result["weights_table"]), width="stretch", hide_index=True)
                    pf_dcol1, pf_dcol2 = st.columns(2)
                    with pf_dcol1:
                        st.markdown("**產業集中度分布**")
                        st.dataframe(_df_display(portfolio_result["industry_breakdown"]), width="stretch", hide_index=True)
                    with pf_dcol2:
                        st.metric("實際配置金額", f"NT$ {portfolio_result['total_allocated']:,.0f}")
                        st.metric("零股/未配置餘額", f"NT$ {portfolio_result['cash_remaining']:,.0f}")
                    st.caption(portfolio_result["note"])

                    # v2.9.7 新增：極低流動性排除清單
                    _illiquid_excl = portfolio_result.get("illiquid_excluded")
                    if _illiquid_excl is not None and not _illiquid_excl.empty:
                        with st.expander(f"🔴 已排除 {len(_illiquid_excl)} 檔極低流動性標的"):
                            st.dataframe(_df_display(_illiquid_excl), width="stretch", hide_index=True)

                    corr_check = portfolio_result.get("correlation_check", {})
                    if corr_check.get("status") == "ok":
                        with st.expander("🔬 相關性集中風險檢查（專業風控觀點，補足產業上限防不住的風險）"):
                            st.caption(
                                "⚠️ 產業集中度上限只防得住「掛在同一個官方產業分類」的風險，防不住「不同產業"
                                "但實際上齊漲齊跌」的相關性風險。這裡額外計算候選股歷史報酬的相關性。"
                            )
                            cc1, cc2 = st.columns(2)
                            cc1.metric("平均兩兩相關係數", corr_check["avg_correlation"])
                            cc2.metric("最高相關的一對", f"{corr_check['max_correlation_pair'][0]}-{corr_check['max_correlation_pair'][1]}",
                                       delta=f"{corr_check['max_correlation']}")
                            for f in corr_check["flags"]:
                                st.markdown(f"- {f}")

                    # v2.9.6 新增：Portfolio Beta / VaR 匯總
                    with st.expander("📐 投資組合層級 Beta / VaR 匯總（v2.9.6 新增）"):
                        if st.button("計算組合 Beta / VaR", key="pf_risk_btn"):
                            with st.spinner("計算中，需個別抓取每檔候選股與大盤基準資料..."):
                                st.session_state["portfolio_risk_result"] = PortfolioEngine.compute_portfolio_risk(
                                    portfolio_result["weights_table"]
                                )
                        pf_risk = st.session_state.get("portfolio_risk_result")
                        if pf_risk:
                            if pf_risk.get("status") == "ok":
                                prc1, prc2 = st.columns(2)
                                prc1.metric("Portfolio Beta（加權平均，精確值）", f"{pf_risk['portfolio_beta']:.2f}")
                                prc2.metric("Portfolio VaR 95%（保守上界近似）", f"{pf_risk['portfolio_var_95_pct']:.2f}%")
                                st.dataframe(_df_display(pf_risk["per_stock"]), width="stretch", hide_index=True)
                            st.caption(pf_risk.get("note", ""))

                    st.markdown("#### 🔄 投資組合再平衡")
                    st.caption(
                        "⚠️ 輸入你目前實際持有的股票與張數，跟上面的目標配置比對，算出需要加碼/減碼的標的。"
                        "這是靜態快照比較，不考慮交易成本或稅務影響，不構成投資建議。"
                    )
                    holdings_input = st.text_area(
                        "目前持股（代碼:張數，逗號分隔）", value="",
                        placeholder="例如：2330:5,2317:10,3711:3", key="rebalance_holdings_input",
                    )
                    min_adjust_input = st.number_input(
                        "調整門檻（張數差距小於此不建議調整）", min_value=1, max_value=50, value=1,
                        key="rebalance_min_lots",
                    )

                    if st.button("🔄 計算再平衡建議", key="rebalance_btn"):
                        try:
                            holdings = {}
                            for item in holdings_input.split(","):
                                item = item.strip()
                                if not item or ":" not in item:
                                    continue
                                code, lots = item.split(":", 1)
                                code = code.strip()
                                if code:
                                    holdings[code] = int(float(lots.strip()))
                            st.session_state["rebalance_result"] = PortfolioEngine.build_rebalance_plan(
                                holdings, portfolio_result["weights_table"], min_adjust_lots=min_adjust_input,
                            )
                        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                            st.session_state["rebalance_result"] = {"status": "empty", "note": f"⚠️ 計算再平衡時發生錯誤：{e}"}

                    rebalance_result = st.session_state.get("rebalance_result")
                    if rebalance_result:
                        if rebalance_result.get("status") != "ok":
                            st.warning(rebalance_result.get("note", "⚠️ 無法計算再平衡。"))
                        else:
                            st.dataframe(_df_display(rebalance_result["rebalance_table"]), width="stretch", hide_index=True)
                            st.caption(rebalance_result["note"])

            with st.expander("📋 查看完整篩選結果"):
                st.dataframe(_df_display(result_df), width="stretch", hide_index=True)

            if not error_df.empty:
                with st.expander(f"⚠️ 篩選失敗清單 ({len(error_df)} 檔)"):
                    st.dataframe(_df_display(error_df), width="stretch", hide_index=True)
    else:
        st.info("👈 請在左側設定篩選清單，然後點擊「📡 啟動條件篩選（自訂清單）」。")
