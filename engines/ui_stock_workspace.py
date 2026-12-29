"""engines/ui_stock_workspace.py — 個股分析渲染（v2.9.75 app.py 拆分第七步）。

最大工作區（原 app.py 約 1,630 行）整段抽離，行為不變：注意/處置燈號、
特徵引擎流水線、多子圖技術分析、實驗評分、證據清單、回測與新聞。
st 與依賴由呼叫端以 deps dict 注入；app.py 以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組
ImportError。v2.9.75 另加載入效能快取：RS/相對量宇宙、基準、籌碼與
基本面報告 cache_data 10 分鐘，鍵含 DB 簽章，同步後自動失效。
"""

LOGIC_VERSION = 96


from engines.ui_stock_helpers import close_date_notice, compute_rs_universe  # noqa: F401


def _fresh95(module_name, required_names):
    """v2.9.95 熱重載守衛：新模組缺名或 LOGIC_VERSION<95 就 reload 磁碟版。"""
    import importlib as _il
    mod = _il.import_module(module_name)
    if (getattr(mod, "LOGIC_VERSION", 0) < 96
            or any(not hasattr(mod, n) for n in required_names)):
        mod = _il.reload(mod)
    return mod


def _chip_5d_from_db(code, db_path):
    """本機 inst_daily_history 單檔法人近5日合計（張）與連買/連賣天數。

    無表/無列回全 None（體檢卡明示資料不足），不逐日打外部 API。
    近5日合計需滿 5 列才給，避免以少天數冒充 5 日。
    """
    import sqlite3 as _sq
    code = str(code).strip().upper().replace(".TW", "").replace(".TWO", "")
    try:
        conn = _sq.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT date, foreign_net, trust_net, dealer_net"
                " FROM inst_daily_history WHERE code=? ORDER BY date DESC"
                " LIMIT 15", (code,)).fetchall()
        finally:
            conn.close()
    except Exception:
        return None, None, None, 0, None
    if not rows:
        return None, None, None, 0, None
    totals = [sum(v or 0 for v in r[1:4]) for r in rows]  # 新到舊，股
    net5_lots = sum(totals[:5]) / 1000.0 if len(totals) >= 5 else None
    streak, direction = 0, None
    for t in totals:
        sign = "buy" if t > 0 else "sell" if t < 0 else "flat"
        if direction is None:
            direction = sign
        if sign != direction or sign == "flat":
            break
        streak += 1
    return net5_lots, streak, direction, len(rows), rows[0][0]


def _render_health_card(st, *, card):
    st.markdown("### 🩺 個股六項體檢")
    cols = st.columns(6)
    for col, item in zip(cols, card["items"]):
        col.markdown(f"**{item['icon']} {item['label']}：{item['light']}**")
        col.caption(item["basis"])
    st.caption(card["disclaimer"])


def _render_dividend_valuation(st, *, code, snap, official, close,
                               close_date, db_path, df_display, val_result):
    """v2.9.95 股利品質卡＋估值分位（累積歷史）卡，基本面區塊後。"""
    import pandas as _pd
    # --- 股利品質卡與填息 ---
    st.markdown("#### 🎁 股利品質卡與填息")
    try:
        _dc = _fresh95("engines.dividend_card", ("build_dividend_card",))
        _eps_ttm = snap.get("eps_ttm")
        _off = dict(official or {})
        _off["eps_ttm"] = _eps_ttm if (_eps_ttm is not None
                                       and _pd.notna(_eps_ttm)) else None
        if _off.get("dividend_yield_pct") is None:
            _off["dividend_yield_pct"] = snap.get("dividend_yield_pct")
        card = _dc.build_dividend_card(_off, close)
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("殖利率", f"{card['dividend_yield_pct']:.2f}%"
                  if card["dividend_yield_pct"] is not None else "資料不足",
                  help=card["yield_basis"] or "官方快照缺項")
        d2.metric("現金股利（元）", f"{card['cash_dividend']:.2f}"
                  if card["cash_dividend"] is not None else "資料不足",
                  help=card.get("cash_dividend_basis") or "官方預告/分派皆缺項")
        d3.metric("除息日（預告）", str(card.get("ex_date_iso")
                  or card["ex_date"] or "資料不足"))
        d4.metric("填息所需漲幅", f"{card['fill_gain_pct']:.2f}%"
                  if card["fill_gain_pct"] is not None else "資料不足",
                  help=card["fill_basis"] or "缺現金股利/收盤，不計算")
        st.caption(f"股利品質標籤：{card['quality_label']}"
                   f"（{card['quality_rule']}）"
                   + (f"｜配息率 {card['payout_ratio_pct']:.1f}%"
                      f"（{card['payout_basis']}）"
                      if card["payout_ratio_pct"] is not None else "")
                   + (f"｜除息參考價推算 {card['ex_reference_price']:.2f} 元"
                      f"（收盤 {close_date}）"
                      if card["ex_reference_price"] is not None else ""))
        for _m in card["missing"]:
            st.caption(f"⚠️ {_m}")
        for _n in card["notes"]:
            st.caption(f"ℹ️ {_n}")
    except Exception as _e:
        st.caption(f"⚠️ 股利品質卡暫無法顯示（{type(_e).__name__}），明示缺項不編造。")

    # --- 估值分位（累積歷史） ---
    st.markdown("#### 📐 估值分位（累積歷史）")
    try:
        v = val_result
        cur = v["current"]
        v1, v2, v3, v4 = st.columns(4)
        v1.metric("目前 PE（TTM）", f"{cur['pe']:.1f}"
                  if cur["pe"] is not None else "資料不足")
        v2.metric("PE 歷史分位", f"{v['pe_percentile']:.0f}%"
                  if v["pe_percentile"] is not None
                  else f"累積中 {v['history_n']} 筆")
        v3.metric("目前 PB", f"{cur['pb']:.2f}"
                  if cur["pb"] is not None else "資料不足")
        v4.metric("PB 歷史分位", f"{v['pb_percentile']:.0f}%"
                  if v["pb_percentile"] is not None
                  else f"累積中 {v['history_n']} 筆")
        if v["status"] != "ok":
            st.caption(f"⚠️ {v['message']}")
        else:
            st.caption(f"累積歷史 {v['history_n']} 筆"
                       f"（{v['coverage_start']}～{v['coverage_end']}）；"
                       f"來源：{v['source']}。分位低＝相對自身歷史便宜，"
                       "非低估保證、非買賣訊號。")
            _rows = []
            for _p in (10, 25, 50, 75, 90):
                _rows.append({
                    "分位帶": f"{_p}%",
                    "PE 分位帶": (round(v["pe_bands"][_p], 2)
                                  if v["pe_bands"].get(_p) is not None else None),
                    "河流圖推算價格（元）": (
                        round(v["river_prices"][_p], 2)
                        if (v.get("river_prices") or {}).get(_p) is not None
                        else None),
                    "PB 分位帶": (round(v["pb_bands"][_p], 2)
                                  if v["pb_bands"].get(_p) is not None else None),
                })
            st.dataframe(df_display(_pd.DataFrame(_rows)),
                         use_container_width=True, hide_index=True)
            if v.get("river_note"):
                st.caption(f"ℹ️ {v['river_note']}")
        st.caption("雲端檔案系統不持久，估值累積重啟後可能清空並重新累積。")
    except Exception as _e:
        st.caption(f"⚠️ 估值分位卡暫無法顯示（{type(_e).__name__}），明示缺項不編造。")


def render_stock_workspace(st, *, analysis_ticker, use_cache,
                           db_cache_signature, deps):
    BacktestEngine = deps['BacktestEngine']
    BreakoutEngine = deps['BreakoutEngine']
    CanslimEngine = deps['CanslimEngine']
    ChipEngine = deps['ChipEngine']
    ChipFlowEngine = deps['ChipFlowEngine']
    DataEngine = deps['DataEngine']
    DatabaseEngine = deps['DatabaseEngine']
    DecisionAuditEngine = deps['DecisionAuditEngine']
    DecisionEngine = deps['DecisionEngine']
    DivergenceEngine = deps['DivergenceEngine']
    ETFEngine = deps['ETFEngine']
    EXPERIMENTAL_SCORE_WARNING = deps['EXPERIMENTAL_SCORE_WARNING']
    EvidenceEngine = deps['EvidenceEngine']
    FundamentalEngine = deps['FundamentalEngine']
    IndicatorEngine = deps['IndicatorEngine']
    IndustryEngine = deps['IndustryEngine']
    MomentumEngine = deps['MomentumEngine']
    NameEngine = deps['NameEngine']
    NewsEngine = deps['NewsEngine']
    PatternEngine = deps['PatternEngine']
    RSRatingEngine = deps['RSRatingEngine']
    RiskEngine = deps['RiskEngine']
    ScannerEngine = deps['ScannerEngine']
    SeasonalityEngine = deps['SeasonalityEngine']
    StageEngine = deps['StageEngine']
    StockAcademyEngine = deps['StockAcademyEngine']
    StrategyEngine = deps['StrategyEngine']
    StructureEngine = deps['StructureEngine']
    TimeframeEngine = deps['TimeframeEngine']
    _df_display = deps['_df_display']
    _get_ticker_scoped_state = deps['_get_ticker_scoped_state']
    _notice_disposal_caption = deps['_notice_disposal_caption']
    _notice_disposal_data = deps['_notice_disposal_data']
    _render_wantgoo_links = deps['_render_wantgoo_links']
    _set_ticker_scoped_state = deps['_set_ticker_scoped_state']
    _stale_done = deps['_stale_done']
    _stale_guard = deps['_stale_guard']
    display_count = deps['display_count']
    display_text = deps['display_text']
    fgo = deps['fgo']
    format_metric_value = deps['format_metric_value']
    format_percent_value = deps['format_percent_value']
    format_stars = deps['format_stars']
    institutional_participation_display = deps['institutional_participation_display']
    logger = deps['logger']
    np = deps['np']
    pd = deps['pd']
    trend_state_label = deps['trend_state_label']
    ticker = analysis_ticker  # 讓下面既有的渲染邏輯繼續沿用 ticker 這個變數名稱
    _nd_stock = _notice_disposal_data()
    try:
        from engines.notice_disposal import badge_for as _badge_stock
        _stock_badge = _badge_stock(ticker, _nd_stock)
    except (ImportError, KeyError, TypeError, ValueError):
        _stock_badge = "缺項"
    if _stock_badge.startswith("🔴"):
        st.error(f"注意/處置燈號：{_stock_badge}（{ticker} 目前在官方處置期間）")
    elif _stock_badge.startswith("🟠"):
        st.warning(f"注意/處置燈號：{_stock_badge}（{ticker} 處置即將開始）")
    elif _stock_badge.startswith("🟡"):
        st.warning(f"注意/處置燈號：{_stock_badge}（{ticker} 近期列入官方注意名單）")
    else:
        st.caption(f"注意/處置燈號：{_stock_badge}")
    st.caption(_notice_disposal_caption(_nd_stock))
    _render_wantgoo_links(keys={"institutional","margin","dividend_calendar"}, ticker=ticker)
    with st.spinner("啟動底層特徵引擎與 Agent 辯論中..."):
        # AI Decision Pipeline 流水線執行
        # ⚠️ 修正說明：這段原本完全沒有 try/except。DataEngine.get_stock_data()
        # 依設計會在查無資料時主動 raise Exception（見 data_engine.py），
        # 例如代碼打錯、興櫃股票資料覆蓋率低、網路不穩或yfinance暫時異常
        # 都會觸發——原本這個例外會直接讓整個 Streamlit 頁面顯示一坨原始
        # Python traceback崩潰，而不是友善的錯誤訊息。現在包起來，失敗時
        # 顯示清楚的錯誤原因並用 st.stop() 乾淨地中止這次執行，不影響
        # 使用者下次操作。
        try:
            df = DataEngine.get_stock_data(ticker, use_cache=use_cache)
            df = IndicatorEngine.add_indicators(df)
            df = StructureEngine.add_swing_points(df)
            df = PatternEngine.add_patterns(df)  # v2.9.5：接入原本孤兒的頭肩/缺口/雙頂雙底/旗形偵測
            df = StageEngine.add_stage_analysis(df)  # v2.9.6：Weinstein 四階段分析
            df = RiskEngine.add_risk_metrics(df)
            df = RiskEngine.add_liquidity_metrics(df)  # v2.9.7 新增：流動性風險（見 risk_engine.py 說明）
            df = DivergenceEngine.add_defense_signals(df)
            df = StrategyEngine.generate_signals(df)
            df = MomentumEngine.add_momentum_score(df)
            df = EvidenceEngine.add_evidence(df)
        except Exception as e:
            st.error(f"⚠️ 無法取得或處理「{ticker}」的股價資料：{e}")
            st.stop()

        # ==========================================
        # 終極防禦工程：欄位對齊與安全檢查 (避免 KeyError)
        # ==========================================
        # ⚠️ 修正說明：這個欄位補齊區塊原本放在 BacktestEngine.run_backtest(df)
        # 之後才執行。若上游引擎因為資料不足（例如 atr_14 缺失）而沒有算出
        # stop_loss/target_1，代表 BacktestEngine 執行當下這兩欄根本不存在
        # （ATR 參考停損停利機制被靜默關閉，只能靠 ai_score 出場），但畫面上
        # 事後才補上的「假參考停損價」卻會顯示出來，兩者完全對不上。現在把這個
        # 區塊移到 BacktestEngine 之前，確保回測引擎跟畫面顯示看到的是
        # 同一組欄位/數值。
        #
        # 同時修正：原本 fallback 用的參考停損/停利倍數 (1.5x / 2.0x / 4.0x) 跟
        # StrategyEngine 實際公式 (2.0x / 2.5x / 5.0x) 不一致，但下方 UI 卡片
        # 的標籤是寫死的「2.0x / 2.5x / 5.0x ATR」——一旦 fallback 觸發，數字
        # 與標籤會互相矛盾，對風控工具而言是會誤導下單的顯示錯誤。現在統一
        # 成跟 StrategyEngine 相同的倍數，維持全系統公式一致。
        fallback_atr = df['atr_14'] if 'atr_14' in df.columns else df['close'] * 0.02

        required_columns_with_defaults = {
            'market_regime': '🔄 盤整或未知狀態 (請更新 strategy_engine.py)',
            'ai_score': 50.0,
            'confidence': 'Medium (中性)',
            'action_guide': '👀 震盪觀望 (多空拉鋸，建議控制倉位)',
            'bull_reason': '⚠️ 多頭辯護因子未完全載入，請確認底層引擎版本。',
            'bear_reason': '⚠️ 空頭辯護因子未完全載入，請確認底層引擎版本。',
            'risk_reason': '⚠️ 風控審查因子未完全載入，請確認底層引擎版本。',
            'stop_loss': df['close'] - (2.0 * fallback_atr),
            'target_1': df['close'] + (2.5 * fallback_atr),
            'target_2': df['close'] + (5.0 * fallback_atr),
            'zigzag': np.nan,
            'confidence_pct': np.nan,  # v2.9.70-D：缺 evidence 欄位＝缺項，不得預設品質100/信心50
            'data_quality_pct': np.nan,
            'data_quality_missing_cols': 'evidence_engine 未產出',
            'confidence_label': '缺項（evidence_engine 未產出）',
            'volatility_annualized': np.nan,
            'rolling_mdd_60d': np.nan,
            'var_95_pct': np.nan,
            'var_99_pct': np.nan,
            'bearish_divergence': False,
            'bullish_divergence': False,
            'divergence_note': '',
            'breakout_up': False,
            'breakout_down': False,
            'bull_trap_confirmed': False,
            'bear_trap_confirmed': False,
            'trap_note': '',
            'momentum_score': 50.0,
            'momentum_grade': 'C (請更新 momentum_engine.py)',
            'momentum_score_complete': False,
            'momentum_effective_max_score': 75.0,
            'momentum_unscored_layers': '⑦ RS Rank（15分）、⑧ 相對成交量排名（10分）',
            'is_a_grade_candidate': False,
            'momentum_penalty_alert': False,
            'reversal_watch': False,
            'trap_alert': False,
            'defense_risk_flag': False,
            'entry_signal': '⚪ 無明確買進訊號 (請更新 strategy_engine.py)',
            'exit_signal': '⚪ 無明確賣出訊號 (請更新 strategy_engine.py)',
            'stage': np.nan,
            'stage_label': '⚠️ 資料不足（請更新 stage_engine.py）',
            'stage_note': '',
        }

        for col, default_val in required_columns_with_defaults.items():
            if col not in df.columns:
                df[col] = default_val

        # ==========================================
        # 回測資料準備
        # ==========================================
        # ⚠️ 修正說明：df 的最後一筆可能是 DataEngine 用「盤中即時報價」撐開
        # OHLC 產生的估計值（is_intraday_estimate=True），本質上是尚未收盤
        # 定案的資料。RiskEngine.compute_beta() 已經會排除這一筆再計算，
        # 但原本 BacktestEngine 卻直接把它當一般歷史K棒跑進全樣本回測（含
        # 參考停損/停利觸價判斷與報酬率計算），等於用未定案資料做決策，跟
        # RiskEngine 的處理方式不一致。這裡讓回測輸入資料也排除掉這一筆，
        # 並且刻意不覆蓋主要的 df（Dashboard 顯示仍然要看得到最新的即時估計）。
        if 'is_intraday_estimate' in df.columns and bool(df['is_intraday_estimate'].iloc[-1]):
            backtest_input_df = df.iloc[:-1].copy()
        else:
            backtest_input_df = df

        if len(backtest_input_df) >= 30:
            _, report = BacktestEngine.run_backtest(backtest_input_df, instrument_type='etf' if str(ticker).startswith('00') else 'stock')
        else:
            report = {
                'total_return': 0.0, 'win_rate': 0.0, 'max_drawdown': 0.0,
                'total_fees_paid': 0.0,
                'exit_breakdown': {'參考停損出場': 0, '停利出場': 0, '實驗評分轉弱出場': 0},
                'note': "⚠️ 排除盤中即時估計值後，可用歷史資料不足，暫不執行回測。",
            }

        # 大盤基準資料（用於 Beta 計算），抓取失敗不影響主流程
        # v2.9.75 效能：基準/籌碼/基本面報告快取 10 分鐘（鍵含代碼與 DB
        # 簽章），頁面互動 rerun 不重抓外部資料；同步後簽章變更自動失效。
        @st.cache_data(ttl=600, show_spinner=False)
        def _benchmark_cached(_db_sig):
            return DataEngine.get_benchmark_data()

        @st.cache_data(ttl=600, show_spinner=False)
        def _chip_report_cached(_ticker, _db_sig):
            return ChipEngine.build_chip_report(_ticker)

        @st.cache_data(ttl=600, show_spinner=False)
        def _fundamental_report_cached(_ticker, _db_sig):
            return FundamentalEngine.build_fundamental_report(_ticker)

        try:
            benchmark_df = _benchmark_cached(db_cache_signature())
        except Exception:
            benchmark_df = None

        try:
            risk_report = RiskEngine.build_risk_report(df, benchmark_df)
        except Exception:
            risk_report = None

        try:
            chip_report = _chip_report_cached(ticker, db_cache_signature())
        except Exception:
            chip_report = {"status": "unavailable", "message": "⚠️ 籌碼中心初始化失敗。"}

        try:
            fundamental_report = _fundamental_report_cached(ticker, db_cache_signature())
        except Exception:
            fundamental_report = {"status": "unavailable", "message": "⚠️ 基本面與財務面中心初始化失敗。"}

        # ==========================================
        # v2.9.5 新增：RS Rating（相對本次觀察名單的排名）
        # ==========================================
        # ⚠️ BreakoutEngine 的介面是「dict報告」模式（跟 chip_report/
        # fundamental_report 同一種模式），跟其他「df進df出」引擎不同，
        # 所以刻意只在個股分析頁面呼叫，不塞進批次 scan() 的迴圈
        # （原因見對話中的說明：批次模式沒有 theme_score/chip_report可即時
        # 提供，硬塞會產生大量看起來很差、但其實只是「資料不足」的假分數）。
        try:
            # v2.9.75 效能：RS/相對量宇宙（24 檔逐檔讀取+指標）快取 10 分鐘，
            # 快取鍵含 DB 簽章，同步寫入後自動失效；舊數字不冒充新資料。
            @st.cache_data(ttl=600, show_spinner=False)
            def _rs_universe_cached(_db_sig):
                return compute_rs_universe(DataEngine, IndicatorEngine,
                                           RSRatingEngine,
                                           ScannerEngine.DEFAULT_WATCHLIST)
            _rs_universe_raw, _rvol_universe_raw = _rs_universe_cached(
                db_cache_signature())
            _rs_universe_raw = dict(_rs_universe_raw)
            _rvol_universe_raw = dict(_rvol_universe_raw)
            _self_raw = RSRatingEngine.compute_raw_score(df)
            if _self_raw.get('status') == 'ok':
                _rs_universe_raw[ticker] = _self_raw['raw_score']
            if 'rvol' in df.columns and pd.notna(df['rvol'].iloc[-1]):
                _rvol_universe_raw[ticker] = float(df['rvol'].iloc[-1])
            _rs_rankings = RSRatingEngine.rank_universe(_rs_universe_raw)
            _rvol_rankings = RSRatingEngine.rank_universe(_rvol_universe_raw)
            rs_info = _rs_rankings.get(ticker, {'rs_rating': None, 'universe_size': 0})
            rvol_info = _rvol_rankings.get(ticker, {'percentile': None})
        except Exception:
            rs_info = {'rs_rating': None, 'universe_size': 0}
            rvol_info = {'percentile': None}

        # v2.9.6：現在才知道跨股票 RS Rating 與相對成交量排名，重新計算
        # momentum_score，取代第 715 行算出的「不完整評分」（見
        # MomentumEngine docstring）。只重算這一層，不用重跑整條 pipeline。
        try:
            df = MomentumEngine.add_momentum_score(
                df, rs_rating=rs_info.get('rs_rating'), relative_volume_percentile=rvol_info.get('percentile')
            )
            latest = df.iloc[-1]
        except Exception:
            logger.exception('suppressed exception in %s', __name__)

        try:
            breakout_report = BreakoutEngine.analyze(df, chip_report=chip_report)  # 題材/基本面未評（None），實際滿分65
        except Exception as e:
            breakout_report = {'error': f'⚠️ 動能強度評分（實驗）引擎執行失敗：{e}'}

        try:
            canslim_report = CanslimEngine.analyze(
                df, fundamental_report=fundamental_report, chip_report=chip_report,
                market_regime=df['market_regime'].iloc[-1] if 'market_regime' in df.columns else None,
                rs_rating=rs_info.get('rs_rating'),
            )
        except Exception as e:
            canslim_report = None

        # 個股分析頁面：帶入真實的 chip_report / fundamental_report，
        # 算出完整的基本面綜合評估（實驗）五維度評分（跟批次篩選的「快速模式」不同，
        # 那邊為了效能刻意不呼叫這兩個外部資料源，見 scanner_engine.py 說明）。
        try:
            academy_report = StockAcademyEngine.build_report(
                df, chip_report=chip_report, fundamental_report=fundamental_report
            )
        except Exception:
            academy_report = {}

        try:
            tf_report = TimeframeEngine.build_report(df)
        except Exception:
            tf_report = {}

        latest = df.iloc[-1]

        try:
            evidence_list = EvidenceEngine.get_evidence_list(df, -1)
        except Exception:
            evidence_list = []

        # ==========================================
        # Dashboard Layer: 監測視覺化
        # ==========================================
        st.markdown(f"## 📊 標的 `{NameEngine.get_tag(ticker)}` 企業級分析監測")
        st.caption(f"市場別：{NameEngine.get_market_type(ticker)}")

        from engines.ui_stock_watchlist_journal import render_watchlist_journal as _rwj
        _rwj(st, ticker=ticker, DatabaseEngine=DatabaseEngine, df_display=_df_display)
        st.markdown("---")

        st.markdown("---")

        # --- 頂部：宏觀狀態與最終裁決 ---
        r1, r2, r3, r4 = st.columns(4)

        # 兼容處理單值或 Series 形式的 close
        raw_close = latest['close']
        latest_close = float(raw_close.iloc[0] if isinstance(raw_close, (np.ndarray, list, pd.Series)) else raw_close)

        from engines.trend_score import add_trend_score as _add_trend_top
        _trend_df = _add_trend_top(df)
        _trend_latest = float(_trend_df["trend_score"].iloc[-1]) if len(_trend_df) else float("nan")
        _close_date = str(df["date"].iloc[-1])[:10] if "date" in df.columns and len(df) else "日期未知"
        r1.metric(f"最新收盤價（{_close_date}）", f"{latest_close:.2f}",
                  help="日 K 最新收盤（快取/調整價），非 MIS 即時價；盤中價見頁首市場條與策略候選。")
        r2.metric("🌍 市場狀態 (Market Regime)", f"{latest['market_regime']}")
        r3.metric("📈 趨勢強度指數", f"{_trend_latest:.1f} / 100" if pd.notna(_trend_latest) else "資料不足",
                  help="中期趨勢狀態描述（季線位置、60日動能、季線乖離）；權重先驗、樣本外驗證中，非買賣訊號。")
        r4.metric("🛡️ 決策信心 (Confidence)", f"{latest['confidence']}")
        # v2.9.78：收盤日期與應有收盤日/最新日K不一致時明示
        try:
            from engines.auto_update import expected_latest_trading_day as _exp_day
            _expected_close = _exp_day().isoformat()
        except Exception:
            _expected_close = None
        _is_est = bool(latest.get('is_intraday_estimate', False)) \
            if 'is_intraday_estimate' in df.columns else False
        _notice_kind, _notice_msg = close_date_notice(
            _close_date, _expected_close, _is_est)
        if _notice_kind in ("intraday_estimate", "lagging", "mismatch", "unknown"):
            st.warning(_notice_msg)
        else:
            st.caption(_notice_msg)
        from engines.ui_presets import health_light as _health
        _hl, _hl_desc = _health(_trend_latest)
        st.caption(f"持股狀態檢視：{_hl}（{_hl_desc}；狀態描述非買賣建議）")
        st.caption(f"趨勢狀態：{trend_state_label(_trend_latest)}。預設只突出趨勢強度指數＋證據＋13 條件；五套實驗評分（滿分各不相同，見警語逐套標示）已收進下方「實驗評分」expander。")

        st.info(f"**⚖️ 主審裁決 (Judge Action Guide)：** {latest['action_guide']}")

        sig_col1, sig_col2 = st.columns(2)
        sig_col1.markdown(f"**🎯 買進訊號：** {display_text(latest.get('entry_signal'), missing='資料不足')}")
        sig_col2.markdown(f"**🚪 賣出訊號：** {display_text(latest.get('exit_signal'), missing='資料不足')}")
        st.caption("ℹ️ 買賣訊號已納入近期背離/假突破防禦訊號（見下方風險評估與假突破警示），與 趨勢強度指數 為互補資訊，仍請自行評估風險。")

        if bool(latest.get('trap_alert', False)):
            trap_msg = latest.get('trap_note', '') or latest.get('divergence_note', '') or "近期偵測到背離或假突破/假跌破警報。"
            st.warning(f"🛡️ **假突破警報：** {trap_msg}")

        # --- v2.9.95 個股六項體檢卡（證據彙總前，狀態描述非買賣訊號） ---
        _snap_h = (fundamental_report.get("snapshot") or {}) \
            if fundamental_report.get("status") == "ok" else {}
        _off_h = _snap_h.get("official_fundamentals") or {}
        _cur_pe = _off_h.get("pe_ratio")
        if _cur_pe is None and pd.notna(_snap_h.get("pe_ttm")):
            _cur_pe = float(_snap_h["pe_ttm"])
        _cur_pb = _off_h.get("price_to_book")
        if _cur_pb is None and pd.notna(_snap_h.get("price_to_book")):
            _cur_pb = float(_snap_h["price_to_book"])
        try:
            _vh = _fresh95("engines.valuation_history",
                           ("valuation_percentile",))
            _val_result = _vh.valuation_percentile(
                ticker, db_path=DatabaseEngine.DEFAULT_DB_PATH,
                current={"pe": _cur_pe, "pb": _cur_pb, "close": latest_close})
        except Exception:
            _val_result = {"status": "accumulating", "history_n": 0,
                           "current": {"pe": _cur_pe, "pb": _cur_pb,
                                       "close": latest_close, "date": None},
                           "pe_percentile": None, "pb_percentile": None,
                           "message": "估值歷史讀取失敗，明示缺項不編造。"}
        try:
            _net5, _streak_d, _streak_dir, _chip_n, _chip_date = \
                _chip_5d_from_db(ticker, DatabaseEngine.DEFAULT_DB_PATH)
            _rev_yoy = _off_h.get("revenue_yoy_pct")
            _rev_label = "月營收年增"
            if _rev_yoy is None and pd.notna(_snap_h.get("revenue_growth_yoy")):
                _rev_yoy = float(_snap_h["revenue_growth_yoy"]) * 100
                _rev_label = "營收年增（近四季）"
            _hc = _fresh95("engines.stock_health_card", ("build_health_card",))
            _health_card = _hc.build_health_card(
                trend_score=(_trend_latest if pd.notna(_trend_latest) else None),
                close=latest_close,
                sma60=(float(latest["sma_60"])
                       if "sma_60" in df.columns and pd.notna(latest["sma_60"])
                       else None),
                pe=_cur_pe, pe_percentile=_val_result.get("pe_percentile"),
                dividend_yield_pct=(_off_h.get("dividend_yield_pct")
                                    if _off_h.get("dividend_yield_pct") is not None
                                    else _snap_h.get("dividend_yield_pct")),
                institutional_net_5d_lots=_net5,
                streak_days=_streak_d, streak_direction=_streak_dir,
                revenue_yoy_pct=_rev_yoy, revenue_label=_rev_label,
                volatility_pct=((risk_report or {}).get("volatility_annualized")
                                if risk_report else None),
                debt_ratio_pct=(_snap_h.get("debt_ratio_pct")
                                if pd.notna(_snap_h.get("debt_ratio_pct"))
                                else None))
            _render_health_card(st, card=_health_card)
            if _chip_date:
                st.caption(f"籌碼體檢依據：本機法人累積至 {_chip_date}"
                           f"（取最近 {_chip_n} 列）；缺列不補值。")
        except Exception as _he:
            st.caption(f"⚠️ 六項體檢卡暫無法顯示（{type(_he).__name__}），"
                       "明示缺項不編造。")

        st.markdown("---")

        # --- 證據彙總與信心評估（實驗） ---
        st.markdown("### 🧾 證據彙總與信心評估（實驗）")

        e1, e2, e3 = st.columns([1, 1, 2])
        e1.metric("📈 趨勢強度指數", f"{_trend_latest:.1f}" if pd.notna(_trend_latest) else "資料不足")
        _dq = latest.get('data_quality_pct')
        _cf_pct = latest.get('confidence_pct')
        e2.metric("📊 資料品質 (Data Quality)",
                  f"{float(_dq):.0f}%" if pd.notna(_dq) else "缺項",
                  help="以核心欄位全集為分母，整欄缺失扣分；信心不得超過資料品質。")
        e3.metric("🧠 信心程度 (Confidence)",
                  f"{float(_cf_pct):.0f}%  ·  {display_text(latest.get('confidence_label'))}"
                  if pd.notna(_cf_pct) else "缺項")
        if latest.get('data_quality_missing_cols'):
            st.caption(f"⚠️ 資料品質缺欄（已扣分）：{latest['data_quality_missing_cols']}")

        if evidence_list:
            bull_ev = [e for e in evidence_list if e['polarity'] == 'bull']
            bear_ev = [e for e in evidence_list if e['polarity'] == 'bear']
            risk_ev = [e for e in evidence_list if e['polarity'] == 'risk']

            ev_col1, ev_col2, ev_col3 = st.columns(3)

            def render_evidence(col, title, items, empty_msg):
                with col:
                    st.markdown(f"**{title}**")
                    if not items:
                        st.caption(empty_msg)
                    for item in items:
                        stars = format_stars(item['stars'])
                        detail = f"　_{item['detail']}_" if item.get('detail') else ""
                        st.markdown(f"- {item['label']}　`{stars}`{detail}")

            render_evidence(ev_col1, "🟢 多頭證據", bull_ev, "目前無明顯多頭證據")
            render_evidence(ev_col2, "🔴 空頭證據", bear_ev, "目前無明顯空頭證據")
            render_evidence(ev_col3, "🛡️ 風險證據", risk_ev, "目前無異常風險證據")
        else:
            st.caption("⚠️ 尚無足夠資料生成證據清單。")

        st.markdown("#### ✅ 13 技術條件（最新一日狀態）")
        try:
            from engines.signal_conditions import latest_status as _latest_conds_top
            _cond_status = _latest_conds_top(_trend_df)
            _cond_cols = st.columns(4)
            for _ci, (_cname, _cok) in enumerate(_cond_status.items()):
                _cond_cols[_ci % 4].markdown(f"{'🟢' if _cok else '⚪'} {_cname}")
            st.caption(f"成立 {sum(_cond_status.values())} / {len(_cond_status)} 項；條件為狀態篩選，多數短期預測力弱，非買賣建議。多子圖技術分析 區可勾選條件看歷史成立日。")
        except Exception:
            st.caption("⚠️ 13 條件暫無法計算（資料不足）。")

        st.markdown("---")

        # --- 技術指標：MTM 動量指標／寶塔線 (v2.8 新增) ---
        st.markdown("### 📐 技術指標 (MTM 動量指標／寶塔線)")
        mt1, mt2 = st.columns(2)

        with mt1:
            mtm_val = latest.get('mtm', np.nan)
            mtm_val = float(mtm_val.iloc[0] if isinstance(mtm_val, (np.ndarray, list, pd.Series)) else mtm_val)
            if pd.notna(mtm_val):
                direction = "🟢 動能為正（近期股價高於n日前）" if mtm_val > 0 else ("🔴 動能為負（近期股價低於n日前）" if mtm_val < 0 else "🟡 動能持平")
                st.metric("📊 MTM 動量指標", f"{mtm_val:.2f}", help="MTM = 今日收盤價 - n日前收盤價，衡量股價變動的速度")
                st.caption(direction)
            else:
                st.caption("⚠️ MTM 資料不足（K線筆數不足n天）")
            st.caption("⚠️ MTM 訊號容易在0上下反覆穿越、雜訊較多，建議搭配均線/MACD等趨勢指標一起判讀，不宜單獨作為買賣依據。")

        with mt2:
            pagoda_trend = latest.get('pagoda_trend', None)
            if pagoda_trend == "red":
                st.success("🔴➡️🟩 寶塔線：目前為「翻紅」狀態（趨勢向上已確立）")
            elif pagoda_trend == "black":
                st.error("⬛ 寶塔線：目前為「翻黑」狀態（趨勢向下已確立）")
            else:
                st.caption("⚠️ 寶塔線資料不足，尚未產生翻轉訊號")
            st.caption("⚠️ 寶塔線屬於落後指標，翻紅/翻黑代表趨勢「已經」確立，而非預測轉折，訊號通常會落後真正的高低點數天，盤整格局容易出現進出頻繁但無獲利的情況。")

        st.markdown("---")

        # --- 風險評估 ---
        st.markdown("### 🛡️ 風險評估")

        if risk_report:
            rk1, rk2, rk3, rk4, rk5, rk6 = st.columns(6)

            vol = risk_report['volatility_annualized']
            mdd = risk_report['max_drawdown_60d']
            beta = risk_report['beta']
            var95 = risk_report['var_95_pct']
            rr = risk_report['reward_risk_ratio']
            avg_tv = risk_report.get('avg_trading_value_20d', float('nan'))

            rk1.metric("📈 年化波動率", f"{vol:.1f}%" if pd.notna(vol) else "資料不足")
            rk2.metric("📉 60日最大回撤", f"{mdd:.1f}%" if pd.notna(mdd) else "資料不足")
            rk3.metric("β Beta (相對大盤)", f"{beta:.2f}" if pd.notna(beta) else "資料不足")
            rk4.metric("🎲 VaR (95%, 單日)", f"{var95:.1f}%" if pd.notna(var95) else "資料不足")
            rk5.metric("⚖️ 報酬風險比 (RR)", f"{rr:.2f}" if pd.notna(rr) else "資料不足")
            # v2.9.7 新增：流動性風險（近20日日均成交值），見 risk_engine.py 說明
            rk6.metric("💧 流動性", display_text(risk_report.get('liquidity_level'), missing='資料不足'),
                       help=f"近20日日均成交值：約 {avg_tv/1e6:.0f} 百萬元" if pd.notna(avg_tv) else "資料不足")

            st.markdown(f"**綜合風險等級：{risk_report['risk_level']}**")
            for flag in risk_report['risk_flags']:
                st.caption(flag)
        else:
            st.caption("⚠️ 風險中心計算失敗，請確認 risk_engine.py 是否已正確放入 engines 資料夾。")

        st.markdown("---")

        # --- 籌碼資料 ---
        st.markdown("### 🏦 籌碼資料")

        if chip_report and chip_report.get("status") == "ok":
            inst = chip_report.get("institutional")
            margin = chip_report.get("margin")

            ch1, ch2, ch3, ch4 = st.columns(4)
            if inst:
                ch1.metric("🌍 外資買賣超 (張)", f"{inst['foreign_net']/1000:,.0f}", help=f"資料日期：{inst['date']}")
                ch2.metric("🏛️ 投信買賣超 (張)", f"{inst['trust_net']/1000:,.0f}")
                ch3.metric("💼 自營商買賣超 (張)", f"{inst['dealer_net']/1000:,.0f}")
                ch4.metric("📊 三大法人合計 (張)", f"{inst['total_net']/1000:,.0f}")
                # v2.9.70-D 法人參與度：|合計買賣超|/同日成交量；
                # 分母缺失或日期不一致顯示缺項，不得 0.00%。
                _inst_date = str(inst.get('date') or '')[:10]
                _vol_row = None
                if 'date' in df.columns and 'volume' in df.columns and _inst_date:
                    _match = df[df['date'].astype(str).str[:10] == _inst_date]
                    if not _match.empty:
                        _vol_row = _match.iloc[-1]
                st.metric("🏛️ 法人參與度（|三大法人合計買賣超|／同日成交量）",
                          institutional_participation_display(
                              inst.get('total_net'),
                              _vol_row.get('volume') if _vol_row is not None else None,
                              net_date=_inst_date,
                              volume_date=str(_vol_row.get('date'))[:10] if _vol_row is not None else None),
                          help="分子為三大法人合計買賣超絕對值（股），分母為法人資料日當日成交量（股）；"
                               "缺同日成交量或日期不一致顯示缺項，不跨日相除。")
            else:
                st.caption("ℹ️ 暫無三大法人買賣超資料（可能為上櫃股票或近期非交易日）。")

            if margin:
                cm1, cm2 = st.columns(2)
                cm1.metric("💳 融資餘額變化 (張)", f"{margin['margin_change']/1000:,.1f}", help=f"目前餘額 {margin['margin_balance']/1000:,.0f} 張")
                cm2.metric("📉 融券餘額變化 (張)", f"{margin['short_change']/1000:,.1f}", help=f"目前餘額 {margin['short_balance']/1000:,.0f} 張")

            for flag in chip_report.get("flags", []):
                st.caption(flag)

            # v2.9.7 新增：融資餘額趨勢（見 chip_engine.py get_margin_trend 說明）。
            # 刻意做成按鈕、不隨頁面自動觸發——這個查詢要逐日打 TWSE API，
            # 比其他籌碼資料慢很多，不適合每次進頁面就自動打。
            with st.expander("💳 融資餘額趨勢（近20個交易日，需額外查詢）"):
                st.caption("⚠️ 這個查詢要逐日呼叫 TWSE 融資融券頁面，約需20次請求，比其他籌碼資料慢，僅在按下按鈕時才查詢。")
                if st.button("查詢融資餘額趨勢", key="margin_trend_btn"):
                    with st.spinner("逐日查詢融資餘額中（約需數秒至數十秒）..."):
                        try:
                            st.session_state["margin_trend_report"] = ChipEngine.get_margin_trend(ticker)
                        except Exception as e:
                            st.session_state["margin_trend_report"] = {"status": "unavailable", "message": f"⚠️ 查詢失敗：{e}"}
                margin_trend = st.session_state.get("margin_trend_report")
                if margin_trend and margin_trend.get("status") == "ok":
                    mt1, mt2 = st.columns(2)
                    mt1.metric("融資餘額變化率", f"{margin_trend['change_pct']:+.1f}%",
                               help=f"取樣 {margin_trend['days_used']} 個交易日")
                    mt2.metric("最新融資餘額 (張)", f"{margin_trend['latest_balance']/1000:,.0f}")
                    st.caption(margin_trend["flag"])
                elif margin_trend:
                    st.caption(margin_trend.get("message", "⚠️ 查詢失敗或資料不足。"))
        else:
            msg = chip_report.get("message", "⚠️ 暫時無法取得籌碼資料。") if chip_report else "⚠️ 暫時無法取得籌碼資料。"
            st.caption(msg)
            st.caption("ℹ️ 籌碼中心僅支援上市股票，資料來源為 TWSE 公開資訊，需要對外網路連線。")

        st.markdown("---")

        # --- 基本面與財務分析 ---
        st.markdown("### 📑 基本面與財務分析")
        _fund_src = (fundamental_report.get("snapshot") or {}).get("source") or "yfinance 財務摘要（Yahoo Finance）"
        _fund_date = (fundamental_report.get("snapshot") or {}).get("fetched_date") or "抓取日未知"
        st.caption(f"資料來源：{_fund_src}｜抓取日期：{_fund_date}（財務欄位為近四季/最新申報口徑，非即時）。"
                   "台股覆蓋率有限，缺值顯示「資料不足」不填補；有值與缺值並存代表該欄位來源未提供，非計算錯誤。")

        if fundamental_report.get("status") == "not_applicable":
            st.info(fundamental_report.get("message"))
            st.markdown("#### 📊 ETF 專屬分析")
            st.caption(
                "⚠️ 沒有淨值(NAV)資料，無法計算折溢價；也沒有追蹤誤差資料——這兩項是機構評估ETF的重要指標，"
                "但受限於免費資料源，本引擎老實承認做不到。技術面/籌碼面分析請參考本頁面其他區塊，ETF本身"
                "跟一般股票用同一套市場交易，既有分析同樣適用。"
            )
            try:
                etf_report = ETFEngine.build_etf_report(ticker, etf_name=NameEngine.get_name(ticker))
            except Exception as e:
                etf_report = {"status": "unavailable", "message": f"⚠️ ETF分析時發生錯誤：{e}"}

            if etf_report.get("status") == "ok":
                info = etf_report["info"]
                etf_col1, etf_col2, etf_col3 = st.columns(3)
                etf_col1.metric("ETF類型", etf_report["etf_type"]["label"])
                etf_col2.metric("資產規模(原幣別,來源:yfinance)", f"{info['total_assets']:,.0f}" if info.get("total_assets") else "資料不足")
                etf_col3.metric("配息殖利率", f"{info['yield_pct']:.2f}%" if info.get("yield_pct") is not None else "資料不足")
                for f in etf_report["flags"]:
                    st.markdown(f"- {f}")
            else:
                st.warning(etf_report.get("message", "⚠️ ETF分析暫時無法使用。"))
        elif fundamental_report.get("status") != "ok":
            st.caption(fundamental_report.get("message", "⚠️ 暫時無法取得基本面資料。"))
        else:
            snap = fundamental_report["snapshot"]

            def _fmt(val, suffix="", multiplier=1, decimals=1):
                return format_metric_value(val, suffix=suffix, multiplier=multiplier, decimals=decimals)

            # v2.9.78：EPS 分 TTM 與官方累計 YTD 兩欄，口徑不混；
            # 本益比標示分母口徑（近四季 EPS，非累計 EPS）。
            fd1, fd2, fd3, fd4, fd4b = st.columns(5)
            fd1.metric("💰 EPS (近四季, TTM)", _fmt(snap.get("eps_ttm"), decimals=2),
                       help="近四季合計 EPS；DCF 基期與本益比分母皆此口徑。")
            fd2.metric(f"🧾 EPS (累計, YTD・{snap.get('eps_ytd_period') or '累計'})",
                       _fmt(snap.get("eps_ytd"), decimals=2),
                       help="官方財報年初至今累計基本 EPS，非近四季 TTM，"
                            "不得與本益比互相推算。")
            fd3.metric("📊 本益比 (TTM)", _fmt(snap["pe_ttm"], decimals=1),
                       help=snap.get("pe_denominator")
                       or "股價 ÷ 近四季 EPS（TTM），分母非累計 EPS。")
            fd4.metric("📈 本益比 (預估, Forward)", _fmt(snap["pe_forward"], decimals=1))
            fd4b.metric("📘 股價淨值比 (P/B)", _fmt(snap["price_to_book"], decimals=2))
            if snap.get("pe_denominator"):
                st.caption(f"ℹ️ 本益比分母口徑：{snap['pe_denominator']}。")
            # v2.9.78 MOPS 官方公開資訊：重大訊息（當日快照）/除權息預告
            _off = snap.get("official_fundamentals") or {}
            for _mi in (_off.get("material_info_today") or []):
                st.warning(f"📣 重大訊息（公開資訊觀測站，公司輸入；發言 "
                           f"{_mi.get('date') or '日期未知'}）：{_mi.get('subject') or '主旨缺項'}"
                           f"（{_mi.get('clause') or '條款未知'}）")
            for _ex in (_off.get("exdividend_forecast") or []):
                st.caption(f"🎁 除權除息預告（TWSE TWT48U）：{_ex.get('ex_date') or '日期未知'} "
                           f"{_ex.get('kind') or ''}"
                           + (f"，現金股利 {_ex['cash_dividend']:.2f} 元"
                              if _ex.get("cash_dividend") is not None else ""))
            # v2.9.79：Markdown 連結必須閉合；裸網址緊貼全形括號會被
            # autolink 併入後續中文說明，href 變成含 %EF%BC%88 的壞連結。
            st.caption("🔗 [公開資訊觀測站](https://mopsov.twse.com.tw/mops/web/index)"
                       "（月營收/財報/重大訊息/法說/股東會/XBRL，資料由各公司輸入；"
                       "本程式僅用官方 OpenAPI 快照：t187ap04 重大訊息當日、"
                       "t187ap05 月營收、t187ap06 財報、TWT48U 除權息預告；"
                       "歷史重大訊息/法說/股東會無 OpenAPI 快照，請至 MOPS 查閱，不爬取網站。）")

            fd5, fd6, fd7, fd8 = st.columns(4)
            mc = snap["market_cap"]
            fd5.metric("🏢 總市值", f"{mc/1e8:,.1f} 億" if pd.notna(mc) else "資料不足")
            ec = snap["estimated_capital"]
            fd6.metric("🧮 股本 (概略估算)", f"{ec/1e8:,.1f} 億" if pd.notna(ec) else "資料不足",
                       help="以流通在外股數 × 台股常見面額10元概略估算，非精確財報數字，詳見引擎說明")
            fd7.metric("📖 每股淨值", _fmt(snap["book_value_per_share"], decimals=2))
            rev = snap["revenue_ttm"]
            fd8.metric("💵 營收 (近四季)", f"{rev/1e8:,.1f} 億" if pd.notna(rev) else "資料不足")

            fd9, fd10, fd11, fd12 = st.columns(4)
            fd9.metric("🚀 營收年增率", _fmt(snap["revenue_growth_yoy"], suffix="%", multiplier=100))
            fd10.metric("🏦 ROA (資產報酬率)", _fmt(snap["roa"], suffix="%", multiplier=100))
            fd11.metric("💎 ROE (股東權益報酬率)", _fmt(snap["roe"], suffix="%", multiplier=100))
            debt_ratio = snap.get("debt_ratio_pct", np.nan)
            if pd.notna(debt_ratio):
                fd12.metric("⚖️ 負債比例 (精算)", _fmt(debt_ratio, suffix="%", decimals=1),
                            help="以真實資產負債表精算：負債總額 / 資產總額（嚴謹定義）")
            else:
                fd12.metric("⚖️ 負債權益比 (近似)", _fmt(snap["debt_to_equity"], suffix="%", decimals=0),
                            help="抓不到資產負債表精算值，退而求其次改用 yfinance 的負債/股東權益比近似，兩者分母不同")

            fd13, fd14 = st.columns(2)
            fd13.metric("🏭 毛利率", _fmt(snap["gross_margin"], suffix="%", multiplier=100))
            fd14.metric("⚙️ 營業利益率", _fmt(snap["operating_margin"], suffix="%", multiplier=100))

            st.markdown("**綜合觀察：**")
            for flag in fundamental_report.get("flags", []):
                st.caption(flag)

            st.caption("ℹ️ 「成立時間」「主力買賣超」「集保庫存」「董監持股比例」等選股學院提及的指標，yfinance 無對應資料來源，本區塊不假造這些欄位；如需要請改查詢公開資訊觀測站 (MOPS) 或券商看盤軟體。")

            # --- DCF/DDM 估值試算（v2.11 新增，取代原本手動填 Excel 的估值工具） ---
            st.markdown("#### 💹 DCF/DDM 估值試算")
            st.caption(
                "兩階段獲利/股利折現模型：未來10年逐年折現 + 第11年後用永續成長率算終值。"
                "這是估值「參考」工具，不是精確的財報級 DCF——用 EPS × 配息率近似股東實際可得的現金流，"
                "對配息穩定、資本支出溫和的成熟公司較適用；成長率/折現率完全由你輸入，系統不會替你判斷合理性。"
            )

            base_eps_for_dcf = snap.get("eps_ttm")
            if base_eps_for_dcf is None or pd.isna(base_eps_for_dcf) or base_eps_for_dcf <= 0:
                st.caption("⚠️ 近四季 EPS（TTM）缺值或為負，DCF/DDM 需要正的 TTM EPS 當基期，"
                           "暫時無法計算；官方累計 EPS（YTD）不作 DCF 基期。")
            else:
                dcf_col1, dcf_col2, dcf_col3 = st.columns(3)
                g1_5 = dcf_col1.number_input("1-5年成長率 (%)", value=15.0, step=1.0, key=f"dcf_g15_{ticker}") / 100
                g6_10 = dcf_col1.number_input("6-10年成長率 (%)", value=7.0, step=1.0, key=f"dcf_g610_{ticker}") / 100
                terminal_g = dcf_col2.number_input("永續成長率 (%)", value=2.0, step=0.5, key=f"dcf_termg_{ticker}",
                                                    help="不建議超過長期市場GDP成長水準") / 100
                payout_override = dcf_col2.number_input(
                    "配息率 (%，留空自動查詢)", value=100.0, step=5.0, min_value=0.0, max_value=100.0,
                    key=f"dcf_payout_{ticker}",
                    help="預設100%等同「獲利全部折現」；yfinance 若查得到實際配息率，可以改填更貼近實際的數字") / 100
                rf = dcf_col3.number_input("無風險利率 (%)", value=3.0, step=0.5, key=f"dcf_rf_{ticker}") / 100
                rp = dcf_col3.number_input("風險補償 (%)", value=3.0, step=0.5, key=f"dcf_rp_{ticker}") / 100

                if st.button("📐 計算 DCF/DDM 估值", key=f"dcf_calc_btn_{ticker}"):
                    try:
                        dcf_report = FundamentalEngine.build_dcf_valuation_report(
                            ticker, growth_rate_y1_5=g1_5, growth_rate_y6_10=g6_10,
                            terminal_growth_rate=terminal_g, risk_free_rate=rf, risk_premium=rp,
                            payout_ratio=payout_override,
                        )
                    except Exception as e:
                        dcf_report = {"status": "unavailable", "message": f"⚠️ 估值計算時發生錯誤：{e}"}

                    if dcf_report.get("status") == "invalid_input":
                        st.warning(dcf_report.get("message"))
                    elif dcf_report.get("status") != "ok":
                        st.caption(dcf_report.get("message", "⚠️ 暫時無法計算 DCF/DDM 估值。"))
                    else:
                        dr = dcf_report["dcf_result"]
                        dcf_r1, dcf_r2, dcf_r3 = st.columns(3)
                        dcf_r1.metric("💎 估算股票內在價值", f"{dr['intrinsic_value_per_share']:,.2f} 元")
                        if "current_price" in dr:
                            dcf_r2.metric("目前股價", f"{dr['current_price']:,.2f} 元")
                        if "potential_upside_pct" in dr:
                            dcf_r3.metric("潛在獲利率", f"{dr['potential_upside_pct']:+.1f}%",
                                          help="依「選股學院」文件建議，>30%屬於較有把握的區間，>50%代表安全邊際更充足")
                        disc_rate = dcf_report["discount_rate_report"]["discount_rate"]
                        st.caption(f"折現率（風險溢酬堆疊法，非嚴格CAPM）：{disc_rate*100:.1f}% ｜ "
                                   f"配息率：{dr['payout_ratio_used']*100:.0f}%"
                                   + ("（等同全部獲利折現，非真實配息率）" if dr["is_pure_earnings_model"] else ""))
                        if dcf_report.get("payout_ratio_warning"):
                            st.caption(dcf_report["payout_ratio_warning"])
                        if dcf_report["discount_rate_report"].get("warning"):
                            st.caption(dcf_report["discount_rate_report"]["warning"])
                        if dr.get("warning"):
                            st.caption(dr["warning"])

        st.markdown("---")

        # --- v2.9.95 股利品質卡＋估值分位（基本面區塊後） ---
        _snap_dv = (fundamental_report.get("snapshot") or {}) \
            if fundamental_report.get("status") == "ok" else {}
        _render_dividend_valuation(
            st, code=ticker, snap=_snap_dv,
            official=_snap_dv.get("official_fundamentals") or {},
            close=latest_close, close_date=_close_date,
            db_path=DatabaseEngine.DEFAULT_DB_PATH,
            df_display=_df_display, val_result=_val_result)

        st.markdown("---")
        with st.expander("🧪 實驗評分（未驗證）：ai_score／基本面綜合評估（實驗）五維／Breakout 七層／CAN SLIM", expanded=False):
            st.warning(EXPERIMENTAL_SCORE_WARNING)
            st.metric("🤖 實驗評分（ai_score，未驗證）", f"{latest['ai_score']:.1f} / 84",
                      help="公式可達上限 84 分（bull 上限100、bear 下限40、風控乘數≤1）；clip 0–100 非可達滿分。")
            st.caption("ai_score 短線 IC 接近零、70/45 門檻回測 6/7 虧損（2026-12-16 研究），只作研究對照。")
            # --- 基本面綜合評估（實驗）五維度評分 (Stock Academy Engine) ---
            st.markdown("### 🎓 基本面綜合評估（實驗） (五維度評分：市場面／基本面／技術面／籌碼面／財務面)")

            if academy_report:
                comp = academy_report.get("綜合評級", {})
                ac1, ac2, ac3 = st.columns([1, 1, 2])
                _ac_eff = comp.get('實際滿分', 100)
                ac1.metric("🎓 綜合評分（實際滿分）", f"{display_text(comp.get('總分'))} / {_ac_eff:g}",
                           help=f"設計滿分 100；未評維度：{comp.get('未評維度') or '無'}。"
                                "籌碼面公式上限 17/20，全評實際滿分 97。")
                ac2.metric("🏅 學級", display_text(comp.get('學級')))
                ac3.metric("💬 評語", display_text(comp.get('評語'), missing='資料不足'))

                st.caption(display_text(academy_report.get("資料完整度提示"), missing=""))

                dims = academy_report.get("五維度明細", {})
                dim_cols = st.columns(5)
                dim_order = ["市場面", "基本面", "技術面", "籌碼面", "財務面"]
                for col, dim_name in zip(dim_cols, dim_order):
                    data = dims.get(dim_name, {"分數": 0, "分析": []})
                    with col:
                        st.markdown(f"**{dim_name}**　`{display_text(data.get('分數'))}/{display_text(data.get('實際滿分'), missing='20')}`")
                        for point in data.get("分析", []):
                            st.caption(point)

                st.markdown("**🎯 關鍵提示：**")
                for tip in academy_report.get("關鍵提示", []):
                    st.markdown(f"- {tip}")

                st.caption("⚠️ 基本面綜合評級（實驗）是「中長期體質」視角，跟上方實驗評分（ai_score，短期波段）、動能強度評分（實驗）（動能結構）是三套獨立、互不加權混合的評分系統，刻意分開呈現，避免同一組事實被重複計分。三者請並參，不應只依賴其中一項下單。")
            else:
                st.caption("⚠️ 基本面綜合評估（實驗）評分計算失敗，請確認 stock_academy_engine.py 是否已正確放入 engines 資料夾。")

            st.markdown("---")

            # ==========================================
            # v2.9.5 新增：波段條件評估（實驗） (VCP/Breakout + RS Rating + CAN SLIM)
            # ==========================================
            # ⚠️ 這三個區塊組合起來，對應原本專案評估報告指出的最大缺口——
            # 「有很多分析能力，但沒有真正的波段條件評估（實驗）」。BreakoutEngine 其實
            # 早就寫好（七層動能強度評分（實驗），邏輯上等同 VCP/Darvas Box 的箱型收斂+突破
            # 確認），只是從未被 app.py import；PatternEngine 同樣如此。這裡正式
            # 把兩者接上，並新增 RS Rating（跨股票排名）與 CAN SLIM 量化評分
            # （原本完全沒有的兩塊）。
            st.markdown("### 🚀 波段條件評估（實驗） (VCP/Breakout · RS Rating · CAN SLIM · Stage Analysis)")

            # ==========================================
            # v2.9.6 新增：決策共識儀表板 (Decision Consensus)
            # v2.9.7 擴充：接入籌碼面/產業輪動/流動性/總經背景，見 decision_engine.py
            # v2.9.9 擴充：接入公司治理（董監設質比例），見 decision_engine.py
            # ==========================================
            # ⚠️ 規則式共識彙整，不是機器學習/LLM決策系統，詳見 decision_engine.py 說明。
            try:
                # 產業輪動訊號：需要使用者先在「🏭 產業分析」頁面按下計算按鈕，
                # 這裡才讀得到 st.session_state["rotation_report"]；沒有計算過時
                # sector_signal 保持 None，DecisionEngine 會如實顯示「資料不足」，
                # 不會為了「看起來完整」而硬湊一個假訊號。
                sector_signal = None
                _rotation_report = st.session_state.get("rotation_report")
                if _rotation_report and _rotation_report.get("status") == "ok":
                    try:
                        _stock_industry = IndustryEngine.get_industry(ticker)
                        _rtable = _rotation_report.get("rotation_table")
                        if _rtable is not None and not _rtable.empty and _stock_industry in _rtable["產業"].values:
                            _row = _rtable[_rtable["產業"] == _stock_industry].iloc[0]
                            sector_signal = {"status": "ok", "signal": _row["輪動訊號"], "industry": _stock_industry}
                    except Exception:
                        sector_signal = None

                # 總經背景：需要使用者先在「🌍 總經監測」頁面按下抓取按鈕，
                # 同樣沒有值時就原樣傳 None，不計入投票（見 decision_engine.py 說明）。
                _macro_flags = st.session_state.get("macro_flags")

                # 公司治理（董監設質）：需要使用者先在下方「董監事持股與設質分析」
                # 展開區按下查詢按鈕，才會有 ticker-scoped 的 insider_report；
                # 沒有值時原樣傳 None，DecisionEngine 會顯示「資料不足」。
                _insider_report = _get_ticker_scoped_state("insider_report", ticker)

                # 新聞面：需要使用者已在下方「📰 新聞情緒中心」展開區按過
                # 「抓取最新相關新聞並分析情緒」，才會有 ticker-scoped 的
                # news_report；沒有值時原樣傳 None，DecisionEngine 會顯示
                # 「資料不足」。
                _news_report_for_consensus = _get_ticker_scoped_state("news_report", ticker)

                # 籌碼連續動能（v2.9.14 新增）：需要使用者已在下方「📊 籌碼連續動能」
                # 展開區按過查詢按鈕，才會有 ticker-scoped 的 chip_flow_report；沒有值
                # 時原樣傳 None，DecisionEngine 會顯示「資料不足」（跟 insider_report／
                # news_report 是同一套「選用、預設不觸發全市場逐日抓取」的設計）。
                _chip_flow_report_for_consensus = _get_ticker_scoped_state("chip_flow_report", ticker)
                if _chip_flow_report_for_consensus and _chip_flow_report_for_consensus.get("status") != "ok":
                    _chip_flow_report_for_consensus = None

                consensus = DecisionEngine.build_consensus(
                    latest, canslim_report=canslim_report, breakout_report=breakout_report,
                    rs_rating=rs_info.get('rs_rating'), risk_level=risk_report.get('risk_level'),
                    chip_report=chip_report, sector_signal=sector_signal, macro_flags=_macro_flags,
                    liquidity_level=risk_report.get('liquidity_level'), insider_report=_insider_report,
                    news_report=_news_report_for_consensus, chip_flow_report=_chip_flow_report_for_consensus,
                    market_data_date=latest.get("date"),
                    market_data_is_intraday_estimate=latest.get("is_intraday_estimate", False),
                    history_df=_trend_df,
                )
                st.markdown(f"#### 🧭 共識儀表板：{consensus['decision']}")
                cd1, cd2, cd3, cd4 = st.columns(4)
                cd1.metric("偏多維度", f"{consensus['bullish_count']} / {consensus['total_dims']}")
                cd2.metric("偏空維度", f"{consensus['bearish_count']} / {consensus['total_dims']}")
                cd3.metric("一致度", f"{consensus['agreement_pct']:.0f}%")
                cd4.metric("有效資料覆蓋率", f"{consensus.get('data_coverage_pct', 0):.0f}%")
                _freshness = consensus.get("market_data_freshness", "unknown")
                if _freshness != "fresh":
                    st.warning(
                        f"行情時間閘門：{display_text(consensus.get('market_data_freshness_note'), missing='無法確認行情日期')}。"
                        "本次共識只能作為觀察，不代表可執行交易。"
                    )
                else:
                    st.caption(
                        f"行情日期：{display_text(consensus.get('market_data_date'), missing='未知')}，"
                        f"距檢查日 {display_text(consensus.get('market_data_age_days'), missing='未知')} 個曆日。"
                    )
                _sj = consensus.get("signal_judgement") or {}
                if _sj:
                    _sj_txt = "｜".join(
                        f"{k}：{'成立' if v else '未成立' if v is False else '資料不足'}"
                        for k, v in _sj.items())
                    st.caption(f"訊號判定（與證據/13 條件同源，年線=SMA200）：{_sj_txt}")
                if consensus.get("unavailable_dims"):
                    st.caption("資料不足的方向維度：" + "、".join(consensus["unavailable_dims"]))
                vote_cols = st.columns(len(consensus['votes']))
                for col, (dim, (label, _)) in zip(vote_cols, consensus['votes'].items()):
                    col.markdown(f"**{dim}**\n\n{label}")
                if consensus.get('macro_context'):
                    with st.expander("🌍 總經背景（僅供參考，不計入偏多/偏空票數）"):
                        for m in consensus['macro_context']:
                            st.caption(m)
                st.caption(consensus['disclosure'])
                if consensus.get("decision_reasons"):
                    with st.expander("為什麼得到這個結論？查看理由與未通過閘門"):
                        st.markdown("**決策理由**")
                        for _reason in consensus["decision_reasons"]:
                            st.markdown(f"- {_reason}")
                        if consensus.get("failed_gates"):
                            st.markdown("**未通過的硬性閘門**")
                            for _gate in consensus["failed_gates"]:
                                st.markdown(f"- `{_gate['code']}`：{_gate['message']}")
                        else:
                            st.caption("本次沒有觸發已實作的硬性閘門；這不代表訊號已被證明具有預測能力。")

                # v2.9.14：使用者明確按下按鈕才保存快照，避免 Streamlit 每次 rerun
                # 都把同一個畫面記成新的決策事件。日誌採 JSONL + SHA-256 hash chain。
                with st.expander("🧾 決策 DNA：保存可追溯快照"):
                    st.caption(
                        "只有按下保存才會新增紀錄。快照包含當下票數、閘門、行情日期與有限的特徵欄位；"
                        "不會送出網路，也不會下單。雜湊鏈可偵測一般性修改，但不是防止檔案管理者重寫整份日誌的不可變儲存。"
                    )
                    _audit_col1, _audit_col2 = st.columns(2)
                    with _audit_col1:
                        if st.button("保存本次決策快照", key=f"decision_audit_save_{ticker}"):
                            try:
                                _saved_audit = DecisionAuditEngine.append_snapshot(
                                    ticker=ticker, latest=latest, consensus=consensus,
                                    extra_context={"screen": "individual_stock_analysis"},
                                )
                                st.success(
                                    f"已保存第 {_saved_audit['sequence']} 筆決策快照。"
                                    f"雜湊：{_saved_audit['record_hash'][:16]}…"
                                )
                            except Exception as _audit_exc:
                                st.error(f"決策快照保存失敗：{type(_audit_exc).__name__}: {_audit_exc}")
                    with _audit_col2:
                        if st.button("驗證決策紀錄鏈", key=f"decision_audit_verify_{ticker}"):
                            _verification = DecisionAuditEngine.verify_journal()
                            if _verification["valid"]:
                                st.success(f"驗證通過：{_verification['records_checked']} 筆紀錄，雜湊鏈完整。")
                            else:
                                st.error(f"驗證失敗：{display_text(_verification.get('error'), missing='未知原因')}")
                    _recent_audit = DecisionAuditEngine.read_recent(limit=10)
                    _verification = _recent_audit.get("verification", {})
                    if not _verification.get("valid", False):
                        st.error("本機決策紀錄目前無法通過雜湊鏈驗證；請先保留檔案並調查，系統不會自動覆寫修復。")
                    elif _verification.get("records_checked", 0):
                        st.caption(f"本機目前有 {_verification['records_checked']} 筆快照；最新 10 筆如下。")
                        _audit_rows = []
                        for _record in _recent_audit.get("records", []):
                            _audit_rows.append({
                                "序號": _record.get("sequence"),
                                "紀錄時間": _record.get("recorded_at"),
                                "股票": _record.get("ticker"),
                                "決策": _record.get("decision"),
                                "行情新鮮度": (_record.get("market_data") or {}).get("market_data_freshness"),
                                "資料覆蓋率%": (_record.get("counts") or {}).get("data_coverage_pct"),
                                "雜湊前綴": str(_record.get("record_hash", ""))[:16],
                            })
                        st.dataframe(_df_display(pd.DataFrame(_audit_rows)), use_container_width=True, hide_index=True)
                    else:
                        st.caption("尚無決策快照。為避免在每次畫面刷新時重複記錄，請在需要留存判斷時手動保存。")
            except Exception as e:
                st.caption(f"⚠️ 共識儀表板計算失敗：{e}")

            st.markdown("---")

            # v2.9.6 新增：Weinstein 四階段分析
            stage_summary = StageEngine.get_stage_summary(df)
            st.markdown("**📊 Stage Analysis (Weinstein 四階段)**")
            st_col1, st_col2 = st.columns([1, 3])
            st_col1.metric("目前階段", stage_summary['stage_label'])
            with st_col2:
                st.caption(stage_summary['stage_note'] or "資料不足，無法判斷階段。")
                st.caption("⚠️ 簡化版判斷（僅用均線位置與斜率），未納入成交量型態與相對大盤強弱，"
                           "適合當第一層濾網，不建議單獨依賴。")

            bo_col, rs_col = st.columns([2, 1])

            with bo_col:
                st.markdown("**🚀 強勢股七層條件評分 (BreakoutEngine — 概念對應 VCP/Darvas Box)**")
                if breakout_report and 'error' not in breakout_report:
                    bo1, bo2 = st.columns(2)
                    _bo_eff = breakout_report.get('effective_max_score', breakout_report['max_possible_score'])
                    bo1.metric("總分（實際滿分）", f"{breakout_report['total_score']:.1f} / {_bo_eff}",
                               help=f"設計滿分 {breakout_report['max_possible_score']}；未評層 "
                                    f"{'、'.join(breakout_report.get('unscored_layers') or []) or '無'}"
                                    f"（{breakout_report.get('unscored_max_score', 0)} 分）不計入實際滿分。")
                    bo2.metric("等級", breakout_report['grade'])
                    if breakout_report.get('baiting_alert'):
                        st.warning(breakout_report['baiting_alert'])
                    yl = breakout_report.get('year_line_filter', {})
                    st.caption(f"年線濾網（SMA240 口徑，與證據/13 條件年線 SMA200 不同）：{display_text(yl.get('reason'), missing='資料不足')}")
                    with st.expander("查看七層評分明細"):
                        for name, item in breakout_report.get('score_breakdown', {}).items():
                            st.markdown(f"- **{name}**：{item['score']} / {item['max']}"
                                        + (f"　_{item.get('source', '')}_" if item.get('source') else ""))
                    st.caption(f"⚠️ 未評層：{'、'.join(breakout_report.get('unscored_layers') or []) or '無'}"
                               f"（共 {breakout_report.get('unscored_max_score', 0)} 分不計入分母），"
                               f"實際滿分為 {_bo_eff} 分（設計滿分 {breakout_report['max_possible_score']} 分），"
                               f"占實際滿分 {display_text(breakout_report.get('score_pct_of_effective'))}%。未評不代表真的沒題材；"
                               "等級門檻仍依設計滿分，未評時不可與完整評分直接比較。")
                else:
                    st.caption(breakout_report.get('error', '⚠️ 動能強度評分（實驗）資料不足（建議至少30個交易日）。') if breakout_report else "⚠️ 資料不足")

            with rs_col:
                st.markdown("**🏆 RS Rating (相對強度排名)**")
                rs_rating_val = rs_info.get('rs_rating')
                if rs_rating_val is not None:
                    st.metric("RS Rating", f"{rs_rating_val} / 99")
                    st.caption(RSRatingEngine.grade_from_rating(rs_rating_val))
                else:
                    st.metric("RS Rating", "資料不足")
                    st.caption("⚠️ 排名母體不足，無法計算")
                st.caption(f"ℹ️ 排名母體：本次觀察名單共 {display_count(rs_info.get('universe_size'))} 檔股票"
                           "（**不是**全市場排名，母體越小統計意義越弱，僅供本觀察名單內部比較）。")

            st.markdown("**📋 CAN SLIM 量化評分**")
            if canslim_report:
                cs1, cs2 = st.columns([1, 2])
                cs1.metric("CAN SLIM 總分（實際滿分）", f"{canslim_report['total_score']:.1f} / {canslim_report['max_score']} ({canslim_report['pct']:.0f}%)",
                           help="設計滿分 100；ETF 排除 C/A 後實際滿分 70；一般股缺資料項以 0 分計，見下方缺項標示。")
                if canslim_report.get('missing_letters'):
                    st.caption(f"⚠️ CAN SLIM 缺項（以 0 分計、非已評低分）："
                               f"{'、'.join(canslim_report['missing_letters'])}；"
                               f"未評排除：{'、'.join(canslim_report.get('unscored_letters') or []) or '無'}。")
                cs2.metric("評級", canslim_report['grade'])
                letter_cols = st.columns(7)
                for col, (letter, item) in zip(letter_cols, canslim_report['letters'].items()):
                    with col:
                        st.markdown(f"**{letter}**　`{item['score']}/{item['max']}`")
                with st.expander("查看七項評分細節"):
                    letter_names = {'C': 'Current Earnings（代理：營收年增率）', 'A': 'Annual Earnings（代理：ROE）',
                                    'N': 'New High（新高）', 'S': 'Supply/Demand（量能）',
                                    'L': 'Leader（RS Rating）', 'I': 'Institutional（法人認養）',
                                    'M': 'Market Direction（大盤方向）'}
                    for letter, item in canslim_report['letters'].items():
                        st.markdown(f"- **{letter} — {letter_names.get(letter, '')}**：{item['note']}")
                st.warning(canslim_report['disclosure'])
            else:
                st.caption("⚠️ CAN SLIM 評分計算失敗。")

            st.markdown("---")

        # --- 部位規模試算 (Kelly / ATR Position Sizing) ---
        st.markdown("### 🎯 部位規模試算 (Kelly Criterion / ATR Position Sizing)")
        st.caption("⚠️ 以下兩種部位配置皆為輔助工具，非下單建議；請務必先閱讀各自的警告說明再參考使用。")

        pos_col1, pos_col2 = st.columns(2)
        with pos_col1:
            st.markdown("**📐 ATR 部位配置**")
            account_equity_input = st.number_input("假設帳戶淨值（元）", min_value=10000, value=1000000, step=10000, key=f"acct_{ticker}")
            risk_pct_input = st.slider("單筆願意承受的最大虧損（% 帳戶淨值）", 0.5, 5.0, 1.0, 0.5, key=f"riskpct_{ticker}")
            atr_val = latest.get('atr_14', np.nan)
            atr_val = float(atr_val.iloc[0] if isinstance(atr_val, (np.ndarray, list, pd.Series)) else atr_val) if pd.notna(atr_val) else np.nan
            atr_pos = RiskEngine.compute_atr_position_size(account_equity_input, latest_close, atr_val, risk_pct_per_trade=risk_pct_input)
            if atr_pos.get('status') == 'ok':
                st.metric("建議股數", f"{atr_pos['shares']:,}")
                st.caption(f"部位金額：{atr_pos['position_value']:,.0f} 元"
                           f"（{atr_pos['shares']:,} 股 × 錨價 {atr_pos.get('anchor_price', latest_close):,.2f}"
                           f"（{_close_date} 收盤），佔淨值 {atr_pos['position_pct_of_equity']:.1f}%）")
                st.caption(atr_pos['note'])
            else:
                st.caption(atr_pos.get('note', '⚠️ 資料不足'))

        with pos_col2:
            st.markdown("**🎲 Kelly 準則部位配置**")
            kelly_result = RiskEngine.compute_kelly_fraction(
                report.get('win_rate', 0), report.get('avg_win_pct', 0), report.get('avg_loss_pct', 0)
            )
            if kelly_result.get('status') == 'ok':
                st.metric("建議部位比例（半凱利封頂）", f"{kelly_result['kelly_pct']:.1f}%")
                st.caption(f"全凱利原始值：{kelly_result['full_kelly_pct']:.1f}%（僅供參考，實務不建議直接使用全凱利）")
                st.caption(kelly_result['note'])
            else:
                st.caption(kelly_result.get('note', '⚠️ 資料不足'))
            st.caption("⚠️ Kelly 計算基於本頁面上方樣本內回測的歷史勝率/賺賠比，交易筆數過少時可信度低，"
                       "且历史績效不代表未來表現。")

        st.markdown("---")

        # --- 核心：多因子正反評估面板 (Multi-Factor Review) ---
        st.markdown("### 🗣️ 多因子正反評估 (Multi-Factor Review)")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.success(f"**🟢 Bull Agent (多頭辯護)**\n\n💡 觀點：\n\n{latest['bull_reason']}")
        with c2:
            st.error(f"**🔴 Bear Agent (空頭辯護)**\n\n💡 觀點：\n\n{latest['bear_reason']}")
        with c3:
            st.warning(f"**🛡️ Risk Agent (風控審查)**\n\n💡 觀點：\n\n{latest['risk_reason']}")

        st.markdown("---")

        # --- 多週期策略與未來走向 (Timeframe & Outlook Engine) ---
        st.markdown("### ⏳ 多週期趨勢評估 (短線／波段／長線)")
        if tf_report and "error" not in tf_report:
            tf_col1, tf_col2, tf_col3 = st.columns(3)

            def _render_tf_card(col, title, info):
                with col:
                    st.markdown(f"**{title}**　`{display_text(info.get('view'), missing='資料不足')}`")
                    st.caption(f"操作週期：{display_text(info.get('horizon'), missing='資料不足')}")
                    st.markdown(f"依據：{display_text(info.get('reason'), missing='資料不足')}")
                    st.markdown(f"建議：{display_text(info.get('action'), missing='資料不足')}")

                    plan = info.get("trade_plan", {})
                    if plan.get("available"):
                        st.markdown("**📍 進場／出場價位參考**")
                        st.caption(f"進場參考價：約 {plan['entry_ref_price']}｜{plan['entry_condition']}")
                        target_line = f"出場目標：約 {plan['exit_target_price']}｜{plan['exit_target_condition']}"
                        st.caption(target_line)
                        st.caption(f"參考停損價：約 {plan['exit_stop_price']}｜{plan['exit_stop_condition']}")
                        st.caption(f"ℹ️ {plan['timing_note']}")
                    elif plan.get("note"):
                        st.caption(f"ℹ️ {plan['note']}")

            _render_tf_card(tf_col1, "⚡ 短線", tf_report.get("short_term", {}))
            _render_tf_card(tf_col2, "🌊 波段", tf_report.get("swing", {}))
            _render_tf_card(tf_col3, "🏔️ 長線", tf_report.get("long_term", {}))

            with st.expander("📊 短線進出場公式的簡化版歷史命中率檢查"):
                st.caption(
                    "⚠️ 這是簡化統計，不是跟 BacktestEngine 同等嚴謹的回測——用當天收盤價/ATR"
                    "當基準（比實際交易更樂觀），沒有計算手續費。僅供參考，不代表未來表現，不構成投資建議。"
                )
                if st.button("📊 執行短線命中率檢查", key="short_term_hitrate_btn"):
                    try:
                        _set_ticker_scoped_state("short_term_hitrate", ticker, TimeframeEngine.backtest_short_term_hit_rate(df))
                    except Exception as e:
                        _set_ticker_scoped_state("short_term_hitrate", ticker, {"status": "unavailable", "message": f"檢查時發生錯誤：{e}"})

                hitrate = _get_ticker_scoped_state("short_term_hitrate", ticker)
                if hitrate:
                    if hitrate.get("status") != "ok":
                        st.warning(hitrate.get("message", "⚠️ 無法計算命中率。"))
                    else:
                        hr1, hr2, hr3 = st.columns(3)
                        hr1.metric("目標優先命中", f"{hitrate['target_hit']} 次")
                        hr2.metric("參考停損優先觸發", f"{hitrate['stop_hit']} 次")
                        hr3.metric("目標命中率", f"{hitrate['win_rate_pct']}%")
                        st.caption(hitrate["note"])

            st.warning(
                "⚠️ 以上進場／出場價位都是「依目前技術結構與波動率(ATR)推算出的參考價位」，"
                "不是保證會被觸及的價位，也不是對未來日期的預測，市場可能直接跳空穿越、"
                "或永遠不回測到這個價位，不構成投資建議，請自行評估風險。"
            )

            st.markdown("#### 🔮 情境分析")
            outlook = tf_report.get("outlook", {})
            st.markdown(f"**綜合傾向：`{display_text(outlook.get('bias'), missing='資料不足')}`** — {display_text(outlook.get('bias_note'), missing='')}")

            levels = outlook.get("key_levels", {})
            lv1, lv2, lv3 = st.columns(3)
            lv1.metric("推算支撐區", format_metric_value(levels.get('support_est'), decimals=2))
            lv2.metric("推算壓力區", format_metric_value(levels.get('resistance_est'), decimals=2))
            lv3.metric("季線(60MA)", format_metric_value(levels.get('sma_60'), decimals=2))

            for scenario in outlook.get("scenarios", []):
                st.markdown(f"- **{scenario['condition']}** → {scenario['implication']}")

            st.warning(outlook.get("disclaimer", "⚠️ 本區塊僅供技術面情境參考，不構成投資建議。"))
        else:
            st.caption("⚠️ 尚無足夠資料生成多週期策略報告（請確認 timeframe_engine.py 是否已正確放入 engines 資料夾）。")

        st.markdown("---")

        with st.expander("🧪 實驗評分（未驗證）：動能強度（實驗） momentum（完整 100 分／未評排名層實際滿分見內）", expanded=False):
            st.warning(EXPERIMENTAL_SCORE_WARNING)
            # --- 動能強度評估（實驗） (Momentum Engine) ---
            st.markdown("### 🚀 動能強度評估（實驗） (九層過濾評分，完整滿分 100 分，含跨股票 RS Rank)")
            mo1, mo2, mo3 = st.columns([1, 1, 2])
            _mo_eff = latest.get('momentum_effective_max_score', 100)
            mo1.metric("🚀 動能強度評分（實驗） (Momentum Score)",
                       f"{float(latest['momentum_score']):.1f} / {float(_mo_eff):g}",
                       help="分母為實際滿分：完整評分 100，未評 RS Rank/相對成交量排名時扣 15/10 分。")
            mo2.metric("🏅 動能等級（實驗）", f"{latest['momentum_grade']}")
            if bool(latest.get('momentum_score_complete', False)):
                st.caption("✅ 本評分已納入跨股票 RS Rank 與相對成交量排名（第⑦⑧層），為完整評分，實際滿分 100 分。")
            else:
                st.caption(f"⚠️ 本評分未評層：{latest.get('momentum_unscored_layers') or '第⑦⑧層'}"
                           f"（不計入分母），實際滿分 {float(_mo_eff):g} 分（設計滿分 100），"
                           "非完整評分，請參考下方九層明細。")
            with mo3:
                # 修正：原本只要 trap_alert 為 True 就顯示「本層評分已扣分」，但
                # trap_alert 也包含不影響本層分數的底部反轉觀察訊號（底背離/假跌破
                # 確認），會出現「顯示扣分警告，但分數其實是滿分」的矛盾。改用
                # momentum_penalty_alert（真正造成扣分的假突破/頂背離）判斷。
                penalty_active = bool(latest.get('momentum_penalty_alert', latest.get('trap_alert', False)))
                reversal_watch_active = bool(latest.get('reversal_watch', False))
                if penalty_active:
                    st.error("🛡️ 假突破/背離防禦層：近期觸發假突破/頂背離警報，本層評分已扣分")
                elif reversal_watch_active:
                    st.info("👀 觀察：近期出現底背離/假跌破反轉訊號（不影響動能強度評分（實驗），僅供留意可能的底部訊號）")
                else:
                    st.success("🛡️ 假突破/背離防禦層：近期無警報，本層滿分")

            try:
                breakdown = MomentumEngine.get_momentum_breakdown(
                    df, -1, rs_rating=rs_info.get('rs_rating'), relative_volume_percentile=rvol_info.get('percentile')
                )
            except Exception:
                breakdown = []

            if breakdown:
                for layer in breakdown:
                    icon = "✅" if layer["passed"] else "⬜"
                    _layer_max = f"（滿分 {layer['max']}）" if layer.get('max') else ""
                    st.markdown(f"{icon} **{layer['layer']}**{_layer_max}　_{layer['detail']}_")
            else:
                st.caption("⚠️ 尚無足夠資料生成動能強度評分（實驗）明細。")

            st.caption("⚠️ 動能強度評分（實驗）與實驗評分（ai_score）是兩套獨立邏輯，刻意不互相加權平均：實驗評分回答『值不值得操作』，動能強度評分（實驗）回答『技術結構像不像強勢股』，請兩者並參，不應單獨依賴其中一項下單。")

            st.markdown("---")

            # --- 數據面板：回測與風險預算 ---
            # ⚠️ 修正說明：原標題「Walk-Forward 樣本內回測」用詞矛盾且誤導 ——
        # Walk-Forward 指的是滾動式樣本外驗證，這裡實際上是樣本內回測，
        # 進出場門檻與策略顯示邏輯相同，不構成獨立的樣本外驗證。已改用
        # 正確名稱，並把 BacktestEngine 回傳的 note／出場原因拆解／已扣費用
        # 一併顯示，避免使用者誤信這是嚴謹的策略驗證結果。
        col_bt1, col_bt2 = st.columns([1, 1])
        with col_bt1:
            st.markdown("#### 📈 樣本內回測 (近兩年，已扣手續費/證交稅)")
            m1, m2, m3 = st.columns(3)
            m1.metric("策略總報酬率", f"{report['total_return']:.2f}%")
            m2.metric("交易勝率", f"{report['win_rate']:.1f}%")
            m3.metric("最大歷史回撤 (MDD)", f"{report['max_drawdown']:.2f}%")

            # v2.9.5 新增：CAGR / Sharpe / Sortino / 期望值 / Profit Factor
            # ——原本只有總報酬率跟MDD，沒辦法判斷這個報酬是用多大風險換來的，
            # 也沒辦法跟其他策略比較「風險調整後報酬」。
            if 'cagr_pct' in report:
                m4, m5, m6 = st.columns(3)
                cagr = report.get('cagr_pct')
                m4.metric("CAGR (年化報酬率)", format_metric_value(cagr, suffix="%", decimals=2))
                sharpe = report.get('sharpe_ratio')
                m5.metric("Sharpe Ratio", format_metric_value(sharpe, decimals=2),
                          help="無風險利率簡化為0；交易筆數過少時可信度低")
                sortino = report.get('sortino_ratio')
                m6.metric("Sortino Ratio", format_metric_value(sortino, decimals=2))

                m7, m8 = st.columns(2)
                pf = report.get('profit_factor')
                m7.metric("Profit Factor", format_metric_value(pf, decimals=2),
                          help=">1 代表總獲利大於總虧損")
                m8.metric("期望值 (每筆交易平均報酬)", format_metric_value(report.get('expectancy_pct'), suffix="%", decimals=2))

            if 'total_fees_paid' in report:
                st.caption(f"💸 已扣總交易成本：約 {report['total_fees_paid']:,.0f} 元")
            if 'exit_breakdown' in report:
                breakdown = report['exit_breakdown']
                st.caption(
                    f"出場原因分布 — 參考停損: {breakdown.get('參考停損出場', 0)} 次 / "
                    f"停利: {breakdown.get('停利出場', 0)} 次 / "
                    f"趨勢強度指數轉弱: {breakdown.get('實驗評分轉弱出場', 0)} 次"
                )
            # v2.9.7 新增：流動性/參與率真實性檢查（見 backtest_engine.py 說明）
            liq_check = report.get('liquidity_realism')
            if liq_check and liq_check.get('checked'):
                lc1, lc2, lc3 = st.columns(3)
                lc1.metric("平均參與率", format_percent_value(liq_check.get('avg_participation_pct')),
                           help="買進股數 ÷ 當天真實成交量")
                lc2.metric("最高單筆參與率", format_percent_value(liq_check.get('max_participation_pct')))
                lc3.metric("參與率過高筆數", f"{liq_check['high_participation_trades']}/{report['total_trades']}")
                if liq_check['high_participation_trades'] > 0:
                    st.warning(liq_check['note'])
                else:
                    st.caption(liq_check['note'])
            elif liq_check:
                st.caption(liq_check['note'])
            if 'note' in report:
                st.caption(report['note'])
            # v2.9.96 回測報告五卡
            try:
                import importlib as _il_br
                import engines.backtest_report as _br_mod
                if getattr(_br_mod, "LOGIC_VERSION", 0) < 96:
                    _il_br.reload(_br_mod)
                with st.expander("🃏 回測報告五卡（報酬/風險/交易品質/成本執行/可信度）"):
                    for _card in _br_mod.build_report_cards(report):
                        st.markdown(f"**{_card['title']}**")
                        st.dataframe(_df_display(pd.DataFrame(
                            [{"項目": k, "值": v} for k, v in _card["items"]])),
                            width="stretch", hide_index=True)
                        if _card.get("note"):
                            st.caption(_card["note"])
            except Exception as _e:
                st.caption(f"⚠️ 回測五卡暫不可用：{_e}")

        with col_bt2:
            st.markdown("#### 🎯 風險預算試算 (基於 ATR 動能)")
            n1, n2, n3 = st.columns(3)

            # 兼容處理參考停損停利值
            raw_sl = latest['stop_loss']
            raw_t1 = latest['target_1']
            raw_t2 = latest['target_2']
            val_sl = float(raw_sl.iloc[0] if isinstance(raw_sl, (np.ndarray, list, pd.Series)) else raw_sl)
            val_t1 = float(raw_t1.iloc[0] if isinstance(raw_t1, (np.ndarray, list, pd.Series)) else raw_t1)
            val_t2 = float(raw_t2.iloc[0] if isinstance(raw_t2, (np.ndarray, list, pd.Series)) else raw_t2)

            # 修正：標籤倍數原本與 StrategyEngine 實際公式（2.0x / 2.5x / 5.0x ATR）不符，
            # 已修正為正確倍數，避免使用者依錯誤標示的風險預算下單。
            n1.metric("🛡️ 建議參考停損點 (2.0x ATR)", f"{val_sl:.2f}")
            n2.metric("🎯 目標獲利 1 (2.5x ATR)", f"{val_t1:.2f}")
            n3.metric("🏆 目標獲利 2 (5.0x ATR)", f"{val_t2:.2f}")

        st.markdown("---")

        # ==========================================
        # v2.9.5 新增：多策略比較 (Strategy Comparison)
        # ==========================================
        # ⚠️ 原本只能一次跑一組參數，沒辦法直接比較「積極型」vs「保守型」
        # 進出場門檻何者風險調整後報酬較好。這裡用 BacktestEngine.compare_strategies
        # 內建三組常見的門檻組合，並依 Sharpe Ratio 排序，取代「憑感覺選門檻」。
        st.markdown("#### ⚔️ 多策略比較 (相同資料，不同進出場門檻)")
        try:
            strategy_variants = [
                {'name': '🔥 積極型 (70/45)', 'entry_threshold': 70, 'exit_score_threshold': 45},
                {'name': '⚖️ 均衡型 (75/50)', 'entry_threshold': 75, 'exit_score_threshold': 50},
                {'name': '🛡️ 保守型 (80/55)', 'entry_threshold': 80, 'exit_score_threshold': 55},
            ]
            compare_df = BacktestEngine.compare_strategies(backtest_input_df, strategy_variants)
            st.dataframe(_df_display(compare_df), width="stretch", hide_index=True)
            st.caption("⚠️ 三組門檻皆為樣本內回測，彼此之間互相比較仍然只是同一份歷史資料的不同切法，"
                       "不構成樣本外驗證；Sharpe/Sortino 在交易筆數很少時（例如個位數）統計上不可靠，"
                       "請一併參考「交易次數」欄位再判斷。")
        except Exception as e:
            st.caption(f"⚠️ 多策略比較執行失敗：{e}")

        # ==========================================
        # v2.9.6 新增：樣本外分段穩健性檢驗 (Segment Validation)
        # ==========================================
        st.markdown("#### 🧪 分段穩健性檢驗（非參數優化式 Walk-Forward）")
        try:
            seg_result = BacktestEngine.run_segment_validation(backtest_input_df, n_segments=4)
            if seg_result['status'] == 'ok':
                sc1, sc2 = st.columns(2)
                sc1.metric("穩健度 (獲利段數比例)", f"{seg_result['consistency_ratio']*100:.0f}%")
                sc2.metric("獲利段數 / 總段數", f"{seg_result['consistent_positive_segments']} / {seg_result['n_segments']}")
                seg_table = pd.DataFrame(seg_result['segments'])
                st.dataframe(_df_display(seg_table), width="stretch", hide_index=True)
                st.warning(seg_result['note'])
            else:
                st.caption(seg_result.get('message', '⚠️ 資料不足，無法進行分段檢定。'))
        except Exception as e:
            st.caption(f"⚠️ 分段穩健性檢驗執行失敗：{e}")

        # ==========================================
        # 互動式 K 線圖與斐波那契矩陣
        # ==========================================
        st.markdown("---")
        st.markdown("#### 📈 多子圖技術分析（共用時間軸、同步十字線）")
        _range_days = st.radio("區間", [60, 120, 250, 500], index=1, horizontal=True,
                               format_func=lambda d: f"近{d}日", key="kzone_range")
        from engines.kzone_chart import PANELS as _KZ_PANELS, build_kzone_figure
        from engines.trend_score import add_trend_score as _add_trend
        from engines.ui_presets import KZONE_PRESETS as _PRESETS, preset_panels as _preset
        _preset_name = st.radio("子圖預設組合", list(_PRESETS), horizontal=True,
                                key="kzone_preset")
        if st.session_state.get("_kzone_preset_applied") != _preset_name:
            st.session_state["kzone_panels"] = _preset(_preset_name)
            st.session_state["_kzone_preset_applied"] = _preset_name
        _panels = st.multiselect("子圖（最多 6 個，可再微調）", _KZ_PANELS,
                                 key="kzone_panels")
        _bc = st.columns(2)
        _buy_th = _bc[0].slider("轉強門檻（B）（趨勢強度指數上穿）", 50, 95, 70, key="bs_buy_th")
        _sell_th = _bc[1].slider("轉弱門檻（S）（趨勢強度指數下穿）", 5, 49, 45, key="bs_sell_th")
        if (_buy_th, _sell_th) != (70, 45):
            st.caption("自訂 轉強/轉弱門檻（B/S）未經因子驗證，僅供狀態觀察。")
        _kz_label = (f"預設 {_preset_name}、區間近{_range_days}日、"
                     f"轉強門檻（B） {_buy_th}、轉弱門檻（S） {_sell_th}")
        _kz_ph = _stale_guard("kzone_signature",
                              (_preset_name, tuple(_panels), _range_days, _buy_th, _sell_th),
                              _kz_label)
        _full_trend_df = _add_trend(df)
        recent_df = _full_trend_df.tail(_range_days).copy()
        if any(_p in _panels for _p in ("外資", "投信", "自營商")):
            try:
                from engines.institutional import fetch_institutional_history
                _inst = fetch_institutional_history(str(ticker), days=60)
                if not _inst.empty:
                    recent_df = recent_df.merge(
                        _inst[["date", "foreign_net", "trust_net", "dealer_net"]],
                        on="date", how="left")
                else:
                    st.caption("法人資料暫無（上櫃或來源未更新），子圖留空不編造。")
            except Exception:
                st.caption("法人資料抓取失敗，子圖留空。")
        try:
            import engines.trend_signals as _ts_mod
            if getattr(_ts_mod, "LOGIC_VERSION", 0) < 68:
                import importlib as _il_ts
                _il_ts.reload(_ts_mod)
            classify_strength = _ts_mod.classify_strength
            # v2.9.66：先以完整歷史計算波段標記再截取區間，波段切分
            # 不受顯示視窗起點影響；定義為波段最高分，門檻單調。
            _marked_full = _ts_mod.compute_trend_markers(_full_trend_df, _buy_th, _sell_th)
            recent_df["marker"] = _marked_full["marker"].tail(_range_days).values
            _strength = classify_strength(recent_df)
            _nb = int((recent_df["marker"] == "B").sum())
            _ns = int((recent_df["marker"] == "S").sum())
            st.caption(f"趨勢狀態：{_strength}｜區間內 轉強標記（B） {_nb} 個（門檻 {_buy_th}）、"
                       f"轉弱標記（S） {_ns} 個（門檻 {_sell_th}；波段最高分定義，每波段至多一個，門檻提高標記不增）。"
                       "連續同向標記代表趨勢延續，單一標記可能是雜訊；"
                       "震盪盤容易反覆觸發，適合波段觀察、不適合當沖短線。標記為狀態描述，非買賣建議。")
        except Exception:
            pass
        fig = build_kzone_figure(recent_df, panels=_panels[:6])
        # 背離/假突破假跌破標記疊在價格子圖
        for col, label, ref_col, symbol, color in [
            ('bearish_divergence', '🔴 頂背離', 'high', 'triangle-down', '#ff4d4d'),
            ('bullish_divergence', '🟢 底背離', 'low', 'triangle-up', '#33cc33'),
            ('bull_trap_confirmed', '⚠️ 假突破', 'high', 'x', '#ffcc00'),
            ('bear_trap_confirmed', '⚠️ 假跌破假跌破', 'low', 'x', '#ff9933'),
        ]:
            if col in recent_df.columns:
                hits = recent_df[recent_df[col] == True]
                if not hits.empty:
                    fig.add_trace(fgo.Scatter(
                        x=hits['date'], y=hits[ref_col], mode='markers', name=label,
                        marker=dict(size=11, symbol=symbol, color=color,
                                    line=dict(width=1, color='white'))), row=1, col=1)
        st.plotly_chart(fig, width="stretch")
        _stale_done(_kz_ph, _kz_label)
        st.caption("分數子圖：實驗評分（ai_score）為狀態描述、趨勢強度指數驗證中，皆非買賣訊號（見因子 IC 報告）。")
        # v2.9.96 Bar Replay 回放訓練（PIT：只揭露游標以前）
        with st.expander("⏪ Bar Replay 回放訓練（逐根揭露、未來不顯示）"):
            try:
                import importlib as _il_rp
                import engines.bar_replay as _rp_mod
                if getattr(_rp_mod, "LOGIC_VERSION", 0) < 96:
                    _il_rp.reload(_rp_mod)
                _rp_df = _full_trend_df.tail(250).reset_index(drop=True)
                _rp_cursor = st.slider(
                    "回放游標（第幾根 K 棒）", 0, max(len(_rp_df) - 1, 0),
                    max(len(_rp_df) - 21, 0), key="bar_replay_cursor")
                _rp_stats = _rp_mod.replay_stats(_rp_df, _rp_cursor)
                _rp_vis = _rp_mod.replay_slice(_rp_df, _rp_cursor)
                if _rp_stats.get("status") == "ok":
                    _rc = st.columns(4)
                    _rc[0].metric("回放日期", _rp_stats["date"] or "—")
                    _rc[1].metric("收盤", f"{_rp_stats['close']:.2f}")
                    _rc[2].metric("相對起點", f"{_rp_stats['change_from_start_pct']}%")
                    _rc[3].metric("可見 K 棒", f"{_rp_stats['visible_bars']}/{_rp_stats['total_bars']}")
                    st.caption(f"MA20 {_rp_stats['ma20'] or '資料不足'}・MA60 "
                               f"{_rp_stats['ma60'] or '資料不足'}・量比(20日) "
                               f"{_rp_stats['volume_ratio_20d'] or '資料不足'}・"
                               f"可見區間高低 {_rp_stats['visible_high']:.2f}/"
                               f"{_rp_stats['visible_low']:.2f}。{_rp_stats['note']}")
                    st.line_chart(_rp_vis.set_index("date")["close"])
                    st.dataframe(_df_display(_rp_vis.tail(10)[
                        [c for c in ["date", "open", "high", "low", "close", "volume"]
                         if c in _rp_vis.columns]]),
                        width="stretch", hide_index=True)
                else:
                    st.caption(_rp_stats.get("note", "無資料可回放。"))
            except Exception as _e:
                st.caption(f"⚠️ 回放訓練暫不可用：{_e}")
        st.markdown("#### ✅ 技術條件清單（全部成立才計入）")
        from engines.signal_conditions import CONDITIONS as _CONDS, evaluate_conditions as _eval_conds, latest_status as _latest_conds
        _sel = st.multiselect("條件", list(_CONDS), default=["站上季線", "均線多頭排列"],
                              key="signal_conditions")
        # v2.9.70：以完整歷史判定（截斷視窗會切掉 prev 列，KD 交叉等
        # 事件判定與個股頁頂部 13 條件不一致）；顯示再截取區間。
        _status = _latest_conds(_full_trend_df)
        _cols = st.columns(4)
        for _i, (_name, _ok) in enumerate(_status.items()):
            _cols[_i % 4].markdown(f"{'🟢' if _ok else '⚪'} {_name}")
        if _sel:
            _ev = _eval_conds(_full_trend_df, _sel).tail(len(recent_df))
            _hits = recent_df[_ev["全部成立"].values]
            st.caption(f"所選 {len(_sel)} 個條件在區間內同時成立 {len(_hits)} 天"
                       f"（最新一日：{'成立' if _ev['全部成立'].iloc[-1] else '未成立'}）。"
                       "條件為狀態篩選，因子研究顯示多數技術條件短期預測力弱，非買賣建議。")
            if not _hits.empty:
                st.dataframe(_df_display(_hits[["date", "close"]].tail(20)), width="stretch", hide_index=True)

        st.markdown("---")
        with st.expander("🏦 大戶持股／千張大戶分析 — 資料源：TDCC集保戶股權分散表，點擊展開後執行"):
            st.caption(
                "⚠️ 每週更新一次（反映集保帳戶而非實質受益人，非即時資料），"
                "「大戶」採業界慣例定義：持股1,000張以上；歷史趨勢是本系統自己逐週累積的記錄，"
                "剛開始使用時筆數會很少，屬正常現象。"
            )
            if st.button("🏦 查詢大戶持股分布（抓取TDCC開放資料）", key="shareholding_btn"):
                with st.spinner("下載並解析集保戶股權分散表中（全市場單一檔案，第一次查詢較慢）..."):
                    try:
                        _set_ticker_scoped_state("shareholding_report", ticker, ChipEngine.get_shareholding_distribution(ticker))
                    except Exception as e:
                        _set_ticker_scoped_state("shareholding_report", ticker, {"status": "unavailable", "message": f"⚠️ 大戶持股資料查詢時發生錯誤：{e}"})

            shareholding_report = _get_ticker_scoped_state("shareholding_report", ticker)
            if shareholding_report:
                if shareholding_report.get("status") != "ok":
                    st.warning(shareholding_report.get("message", "⚠️ 大戶持股資料暫時無法使用。"))
                else:
                    sh_col1, sh_col2, sh_col3 = st.columns(3)
                    sh_col1.metric("資料日期", shareholding_report["date"])
                    sh_col2.metric("千張大戶持股佔比",
                                   format_percent_value(shareholding_report.get('large_holder_pct'),
                                                        missing="缺項（級距缺列或佔比缺值）"))
                    sh_col3.metric("千張大戶人數", f"{shareholding_report['large_holder_count']:,}")

                    st.dataframe(_df_display(shareholding_report["tiers"]), width="stretch", hide_index=True)
                    for f in shareholding_report["flags"]:
                        st.markdown(f"- {f}")

                    trend = ChipEngine.get_shareholding_trend(ticker)
                    from engines.shareholding_history import summarize_change as _sh_sum
                    _sh = _sh_sum(trend)
                    st.caption(f"ℹ️ {_sh['message']}")
                    if len(trend) >= 2:
                        st.markdown("**大戶持股佔比歷史趨勢（本系統累積記錄）**")
                        _c1, _c2 = st.columns(2)
                        _c1.metric("較前期變化（pp）", _sh["change_prev_pp"],
                                   f"前期 {_sh['prev_date']}")
                        if _sh["change_4snap_pp"] is not None:
                            _c2.metric("較 4 期前變化（pp）", _sh["change_4snap_pp"],
                                       f"基準 {_sh['change_4snap_date']}")
                        st.line_chart(trend.set_index("date")["large_holder_pct"])

        # v2.9.88 拆分第一步：董監區塊抽至 ui_stock_insider
        from engines.ui_stock_insider import render_insider_section as _render_insider
        _render_insider(st, ticker=ticker, chip_engine=ChipEngine,
                        get_state=_get_ticker_scoped_state,
                        set_state=_set_ticker_scoped_state,
                        df_display=_df_display,
                        format_metric_value=format_metric_value)

        with st.expander("📊 籌碼連續動能（選用）— 需要全市場逐日累積資料，點擊展開後執行"):
            st.caption(
                "⚠️ 這裡直接複用籌碼中心・連續動能頁籤的全市場計算結果（同一份30天回溯資料，"
                "不會為了單一股票重新對 TWSE 逐日發送請求）。如果還沒在該頁面按過"
                "「計算全市場籌碼連續動能」，這裡會先幫你算一次（第一次查詢較慢）。"
            )
            if st.button("📊 查詢本股票的連續買賣天數（複用/計算全市場籌碼資料）", key="chip_flow_ticker_btn"):
                with st.spinner("取得全市場籌碼連續動能資料中..."):
                    try:
                        _cf = st.session_state.get("chip_flow_result")
                        if not _cf or _cf.get("status") != "ok":
                            _cf = ChipFlowEngine.build_chip_flow_dashboard(lookback_days=30, top_n=20, use_cache=True)
                            st.session_state["chip_flow_result"] = _cf
                        if _cf.get("status") == "ok":
                            _inst = _cf.get("institutional_streaks_raw", {}).get(ticker)
                            _score = _cf.get("chip_score_raw", {}).get(ticker)
                            _set_ticker_scoped_state("chip_flow_report", ticker,
                                                      {"status": "ok", "as_of_date": _cf["as_of_date"],
                                                       **(_inst or {}), "chip_score": _score.get("chip_score") if _score else None,
                                                       "chip_score_breakdown": _score.get("breakdown") if _score else None})
                        else:
                            _set_ticker_scoped_state("chip_flow_report", ticker,
                                                      {"status": "unavailable", "message": _cf.get("message", "⚠️ 籌碼資料暫時無法取得。")})
                    except Exception as e:
                        _set_ticker_scoped_state("chip_flow_report", ticker, {"status": "unavailable", "message": f"⚠️ 查詢時發生錯誤：{e}"})

            _chip_flow_report = _get_ticker_scoped_state("chip_flow_report", ticker)
            if _chip_flow_report:
                if _chip_flow_report.get("status") != "ok":
                    st.warning(_chip_flow_report.get("message", "⚠️ 籌碼連續動能資料暫時無法使用。"))
                elif not _chip_flow_report.get("total"):
                    st.info(f"「{ticker}」近期沒有三大法人買賣超的連續天數資料（可能是資料日內掛零或未上市股票）。")
                else:
                    cf_c1, cf_c2, cf_c3, cf_c4 = st.columns(4)
                    for col, label, key in zip(
                        [cf_c1, cf_c2, cf_c3, cf_c4], ["外資", "投信", "自營商", "三大法人合計"],
                        ["foreign", "trust", "dealer", "total"]
                    ):
                        info = _chip_flow_report.get(key, {})
                        direction_label = {"buy": "連買", "sell": "連賣", "flat": "無連續"}.get(info.get("direction"), "無連續")
                        col.metric(label, f"{direction_label} {info.get('days', 0)}天")
                    if _chip_flow_report.get("chip_score") is not None:
                        st.caption(f"⚠️ 籌碼評分（實驗） {_chip_flow_report['chip_score']}（主觀指定、未經回測驗證，僅供參考，不構成投資建議）")

        with st.expander("📅 季節循環分析 (Seasonality) — 需額外抓取10年歷史資料，點擊展開後執行"):
            st.caption(
                "⚠️ 這裡只統計「月份別歷史報酬」，不做除權息行情/選舉行情等需要額外事件資料源的分析；"
                "樣本數很小（10年資料每個月份也只有約10個獨立觀察值），任何規律都可能只是雜訊，"
                "不是穩定可複製的效應，僅供參考，不能單獨依此做進出場決策。"
            )
            if st.button("📅 執行季節循環分析（抓取10年歷史資料）", key="seasonality_btn"):
                with st.spinner("抓取長天期歷史資料並計算月份統計中..."):
                    try:
                        _set_ticker_scoped_state("seasonality_report", ticker, SeasonalityEngine.build_seasonality_report(ticker))
                    except Exception as e:
                        _set_ticker_scoped_state("seasonality_report", ticker, {"status": "unavailable", "message": f"⚠️ 季節循環分析時發生錯誤：{e}"})

            seasonality_report = _get_ticker_scoped_state("seasonality_report", ticker)
            if seasonality_report:
                if seasonality_report.get("status") != "ok":
                    st.warning(seasonality_report.get("message", "⚠️ 季節性分析暫時無法使用。"))
                else:
                    st.caption(f"共涵蓋約 {seasonality_report['years_covered']} 個曆年的歷史資料。")
                    st.dataframe(_df_display(seasonality_report["monthly_table"]), width="stretch", hide_index=True)
                    for f in seasonality_report["flags"]:
                        st.markdown(f"- {f}")

        # ==========================================
        # 📰 新聞情緒中心（Phase 1+2，v2.9.12 新增）
        # ==========================================
        # ⚠️ 說明：來源是 Google 新聞 RSS（免費/免金鑰），情緒判斷是分層
        # 加權關鍵字（Tier1硬資訊權重2／Tier2軟敘述權重1）+ 時間衰減，
        # 不是語意理解，詳細範圍與限制見 NewsEngine class docstring。
        # 這裡刻意「不」把新聞情緒併入七層評分或AI總分，只單獨呈現，
        # 由使用者自行跟技術面/籌碼面/基本面交叉判斷，理由見達人視角提醒。
        # Phase 2：AI摘要（規則式baseline，可選接LLM）、概念股關聯、
        # 與技術面共振檢查（用DecisionEngine既有的評分換算成星等）。
        with st.expander("📰 新聞情緒中心 — 資料源：Google新聞RSS，規則式情緒分析（免費，非LLM）"):
            st.caption(
                "⚠️ 新聞情緒是落後或同步指標，不是獨立的進出場訊號，"
                "規則式關鍵字判讀無法理解反諷、條件句或「利多出盡」這類語境，"
                "僅供輔助參考，不構成投資建議。"
            )
            if st.button("📰 抓取最新相關新聞並分析情緒", key="news_btn"):
                with st.spinner("抓取新聞並進行情緒分析中..."):
                    try:
                        _news_stock_name = NameEngine.get_name(ticker)
                        _set_ticker_scoped_state(
                            "news_report", ticker,
                            NewsEngine.get_news_with_sentiment(ticker, name=_news_stock_name),
                        )
                    except Exception as e:
                        _set_ticker_scoped_state(
                            "news_report", ticker,
                            {"status": "error", "error": f"⚠️ 新聞抓取時發生錯誤：{e}", "items": []},
                        )

            news_report = _get_ticker_scoped_state("news_report", ticker)
            if news_report:
                if news_report.get("status") == "error":
                    st.error(news_report.get("error", "⚠️ 新聞暫時無法使用。"))
                elif news_report.get("status") == "empty" or not news_report.get("items"):
                    st.info("目前查無相關新聞（可能是搜尋關鍵字沒有命中，或近期確實沒有報導）。")
                else:
                    stats = news_report["summary_stats"]
                    vol = news_report.get("volume_change", {})

                    st.caption(
                        f"共抓到 {display_count(stats.get('total'))} 篇原始報導，事件去重後為 {display_count(stats.get('unique_events'))} 則獨立事件"
                        "（同一事件被多家媒體轉載只算一次，避免情緒分數被灌水）。"
                    )
                    n_col1, n_col2, n_col3 = st.columns(3)
                    n_col1.metric("整體新聞偏向（加權，去重後）", stats["overall_bias"],
                                  f"加權分數 {stats['weighted_bias_score']}")
                    n_col2.metric("利多／利空／中性（去重後事件數）",
                                  f"{stats['bullish']} / {stats['bearish']} / {stats['neutral']}")
                    trend_label = {"increase": "📈 較上次增加", "decrease": "📉 較上次減少",
                                    "flat": "→ 與上次持平", "unknown": "（首次查詢，無比較基準）"}
                    n_col3.metric("新聞量變化（原始篇數）", trend_label.get(vol.get("trend"), "—"))

                    ai_summary = news_report.get("ai_summary", {})
                    _stars = ai_summary.get("stars", 1)
                    st.markdown("**📋 AI摘要**")
                    st.write(f"{'★' * _stars}{'☆' * (5 - _stars)}　整體評價：{display_text(ai_summary.get('label'), missing='資料不足')}")
                    for b in ai_summary.get("bullets", []):
                        st.markdown(f"- {b}")
                    st.caption(
                        f"摘要方式: {'LLM' if ai_summary.get('method') == 'llm' else '規則式（統計高頻事件標籤，非語意摘要）'}"
                    )

                    # 新聞 × 技術面 共振檢查：技術面星等用上方「共識儀表板」
                    # (consensus) 的偏多維度比例粗略換算，需要使用者已經跑過
                    # 主分析流程才會有 consensus 這個變數，沒有就跳過不硬湊。
                    try:
                        _tech_stars = max(1, min(5, round(1 + 4 * (consensus['bullish_count'] / max(consensus['total_dims'], 1)))))
                        _resonance = NewsEngine.compute_resonance(_stars, _tech_stars)
                        st.markdown("**🔗 新聞 × 技術面 共振檢查**")
                        st.caption(
                            f"新聞面 {'★' * _stars} ／ 技術面(共識儀表板換算) {'★' * _tech_stars}"
                        )
                        st.info(_resonance["message"])
                    except NameError:
                        st.caption("ℹ️ 尚未產生「共識儀表板」結果，暫時無法做新聞×技術面共振檢查。")
                    except Exception:
                        logger.exception('suppressed exception in %s', __name__)

                    st.markdown("**達人視角提醒**")
                    for note in news_report.get("investor_notes", []):
                        st.caption(f"• {note}")

                    st.markdown("---")
                    icon_map = {"bullish": "🟢", "bearish": "🔴", "neutral": "🟡"}
                    for item in news_report["items"]:
                        if not item.get("is_representative", True):
                            continue  # 非代表新聞（同事件的重複報導）預設收起不重複列出
                        sentiment = item["sentiment"]
                        icon = icon_map.get(sentiment["label"], "🟡")
                        method_label = "LLM" if sentiment.get("method") == "llm" else "規則式"
                        st.markdown(f"{icon} **{item['title']}**")
                        tag_str = "、".join(item.get("event_tags", [])) or "無"
                        dup_note = f"，另有 {item['duplicate_count']} 篇媒體報導同一事件（已合併計分，不重複列出）" if item.get("duplicate_count") else ""
                        conf = item.get("event_confidence") or {}
                        conf_note = f" · 事件可信度: {display_text(conf.get('level'))}（{display_count(conf.get('source_count'))}家獨立來源)" if conf else ""
                        st.caption(
                            f"{display_text(item.get('source'), missing='來源未知')}（可信度權重{format_metric_value(item.get('source_weight'), decimals=2)}） · {display_text(item.get('published'), missing='日期未知')} · "
                            f"分析方式: {method_label} · 標籤: {tag_str}{dup_note}{conf_note}"
                        )
                        if item.get("related_concepts"):
                            concept_str = "、".join(
                                f"{c['name']}({c['code']}) {'★' * c['stars']}"
                                for c in item["related_concepts"][:5]
                            )
                            st.caption(f"📌 可能受影響個股（示範性對照表，非投資建議）: {concept_str}")
                        if item.get("link"):
                            st.caption(f"[原文連結]({item['link']})")
