# -*- coding: utf-8 -*-
"""Streamlit interface for evidence-first long-horizon growth research."""
from __future__ import annotations
import json
import hashlib
from datetime import date
import pandas as pd
from research.bagger_engine import evaluate_candidate
from research.bagger_batch import TEMPLATE_COLUMNS, evaluate_batch_frame
from research.bagger_registry import list_candidates, save_candidate, save_candidates, delete_candidate


def _as_float(raw):
    text = str(raw or "").strip().replace(",", "").replace("%", "")
    if not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not pd.notna(value):
        return None
    return value


def _metric_card(col, label, value, help_text=None):
    col.metric(label, value, help=help_text)


def render_bagger_lab(st):
    """Render page; kept in its own module to avoid disturbing existing app pages."""
    try:
        candidates = list_candidates()
    except ValueError as exc:
        candidates = []
        st.error(str(exc))

    st.markdown(
        """<section class="tqai-page-hero">
          <div class="tqai-eyebrow">LONG-TERM COMPOUNDER RESEARCH</div>
          <h1>百倍股研究室</h1>
          <p>以財務事實、估值數學與明確假設找出值得追蹤的長期成長企業；不以分數冒充機率，也不保證百倍報酬。</p>
          <div class="tqai-hero-steps"><span>01 財務事實</span><span>02 成長品質</span><span>03 情境估值</span><span>04 反證與追蹤</span></div>
        </section>""",
        unsafe_allow_html=True,
    )
    top = st.columns(4)
    _metric_card(top[0], "已保存研究案例", f"{len(candidates)}", "在本機 data/bagger_watchlist.json")
    high = sum(1 for r in candidates if r.get("classification") == "高潛力研究候選")
    _metric_card(top[1], "高潛力研究候選", f"{high}", "不是百倍機率或買進訊號")
    verified = sum(1 for r in candidates if r.get("source_verified"))
    _metric_card(top[2], "已標記核對來源", f"{verified}", "由使用者確認，不代表程式已獨立查證")
    _metric_card(top[3], "模型輸出", "情境估值", "不輸出無依據的上漲機率")

    # v2.9.38 百倍數學速算：先看需要多誇張的成長，再填研究案例
    with st.expander("🧮 百倍所需成長速算（先算數學，再談夢想）", expanded=False):
        _yrs = st.slider("持有年數", 5, 30, 15, key="bagger_years")
        _mult = st.selectbox("目標倍數", [10, 20, 50, 100], index=3, key="bagger_mult")
        _need = (_mult ** (1 / _yrs) - 1) * 100
        st.metric(f"{_yrs} 年 {_mult} 倍所需年化報酬", f"{_need:.1f}%")
        st.caption("這是股價年化報酬，還沒扣股數稀釋與估值收縮；營收成長通常要更高。"
                   "若所需年化超過 25%，請先質疑假設，而不是調高假設。")
    st.markdown("#### 研究前檢查清單")
    _chk = st.columns(4)
    _chk[0].markdown('<div class="tqai-home-card"><h3>① 財務事實</h3><p>營收、毛利、ROIC、FCF 來自同一財報期別並已核對。</p></div>', unsafe_allow_html=True)
    _chk[1].markdown('<div class="tqai-home-card"><h3>② 成長品質</h3><p>成長來自量、價還是併購？護城河證據是什麼？</p></div>', unsafe_allow_html=True)
    _chk[2].markdown('<div class="tqai-home-card"><h3>③ 估值情境</h3><p>熊／基準／牛三情境都看，終值倍數不要用最高點。</p></div>', unsafe_allow_html=True)
    _chk[3].markdown('<div class="tqai-home-card"><h3>④ 反證追蹤</h3><p>寫下什麼證據出現就放棄，並保存研究快照。</p></div>', unsafe_allow_html=True)

    tab_new, tab_batch, tab_saved, tab_method = st.tabs(["＋ 單檔研究", "⇧ 批次匯入", "▤ 候選資料庫", "ⓘ 方法與操作"])

    with tab_new:
        st.markdown("### 建立企業研究案例")
        st.caption("請以同一財報期別的單位填入數值。金額一律採新台幣百萬元；未知欄位請留白，不要填 0 假裝已知。")
        with st.form("bagger_research_form", clear_on_submit=False):
            idc1, idc2, idc3 = st.columns([1, 2, 1])
            with idc1:
                ticker = st.text_input("股票代碼／研究代號", placeholder="例如：2330", max_chars=24)
            with idc2:
                company_name = st.text_input("公司名稱", placeholder="請填正式名稱")
            with idc3:
                source_date = st.text_input("財報期別", placeholder="例如：2025 年報")
            datec1, datec2 = st.columns(2)
            with datec1:
                available_date = st.text_input("資料公開日期（YYYY-MM-DD）", placeholder="例如：2026-03-15")
            with datec2:
                as_of_date = st.date_input("研究基準日期（只能使用當日已公開資料）", value=date.today(), max_value=date.today()).isoformat()

            st.markdown("#### A. 可核對的公司事實")
            fact1, fact2, fact3 = st.columns(3)
            with fact1:
                market_cap = st.text_input("目前市值（新台幣百萬元）", placeholder="例如：50000")
                revenue = st.text_input("最近年度營收（新台幣百萬元）", placeholder="例如：18000")
                revenue_cagr = st.text_input("近三年營收 CAGR（%）", placeholder="例如：18.5")
            with fact2:
                gross_margin = st.text_input("最近年度毛利率（%）", placeholder="例如：42")
                operating_margin = st.text_input("最近年度營業利益率（%）", placeholder="例如：16")
                roic = st.text_input("ROIC（%）", placeholder="例如：14；不確定可留白")
            with fact3:
                fcf_years = st.selectbox("近三年自由現金流為正的年數", ["未知", "0", "1", "2", "3"], index=0)
                net_debt = st.text_input("淨負債／EBITDA（倍）", placeholder="負值可能代表淨現金；不明可留白")
                dilution = st.text_input("近三年股數變化（%）", placeholder="增資為正、股數減少為負")
            source_type = st.selectbox("主要資料來源類型", ["公司年報／季報", "公開資訊觀測站／交易所公告", "財報與官方資料交叉核對", "券商／第三方資料", "自行估計／尚未核實"])
            source_verified = st.checkbox("我已核對上述核心數字與其期別（此勾選由研究者負責，系統不會假稱已查證）", value=False)

            st.markdown("#### B. 長期估值假設（不是事實）")
            st.caption("以下是研究情境，不是公司指引或模型預測。請自行設定保守程度，再查看熊／基準／牛三種結果的敏感度。")
            ass1, ass2, ass3, ass4, ass5 = st.columns(5)
            with ass1:
                base_cagr = st.text_input("未來營收 CAGR 假設（%）", placeholder="例如：20")
            with ass2:
                net_margin = st.text_input("終值淨利率假設（%）", placeholder="例如：12")
            with ass3:
                terminal_pe = st.text_input("終值本益比假設（倍）", placeholder="例如：25")
            with ass4:
                forecast_share_change = st.text_input("未來每三年股數變化（%）", placeholder="例如：0")
            with ass5:
                horizon = st.selectbox("研究期間（年）", [5, 7, 10, 12, 15, 20, 25, 30], index=2)
            submitted = st.form_submit_button("計算研究分數與估值情境", type="primary", use_container_width=True)

        if submitted:
            facts = {
                "ticker": ticker, "company_name": company_name,
                "market_cap_twd_mn": _as_float(market_cap), "revenue_twd_mn": _as_float(revenue),
                "revenue_cagr_3y_pct": _as_float(revenue_cagr), "gross_margin_pct": _as_float(gross_margin),
                "operating_margin_pct": _as_float(operating_margin), "roic_pct": _as_float(roic),
                "fcf_positive_years_3y": None if fcf_years == "未知" else int(fcf_years),
                "net_debt_to_ebitda": _as_float(net_debt), "share_count_change_3y_pct": _as_float(dilution),
                "source_date": source_date, "available_date": available_date,
                "as_of_date": as_of_date, "source_type": source_type,
            }
            assumptions = {
                "base_revenue_cagr_pct": _as_float(base_cagr), "base_net_margin_pct": _as_float(net_margin),
                "terminal_pe": _as_float(terminal_pe), "horizon_years": horizon,
                "forecast_share_count_change_3y_pct": _as_float(forecast_share_change),
            }
            result = evaluate_candidate(facts, assumptions, source_verified=source_verified)
            st.session_state["bagger_current_result"] = result
            st.session_state["bagger_current_facts"] = facts
            st.session_state["bagger_current_assumptions"] = assumptions

        result = st.session_state.get("bagger_current_result")
        if result:
            st.caption("下方顯示最近一次計算結果。修改表單資料後，必須重新按「計算研究分數與估值情境」才會更新；不會在背景自動改寫舊結果。")
            st.markdown("---")
            if not result.get("valid"):
                st.error("輸入尚未通過檢查，請修正後重新計算。")
                for err in result.get("errors", []):
                    st.markdown(f"- {err}")
            else:
                result_cols = st.columns([1, 1, 2])
                result_cols[0].metric("透明研究分數", f"{result['score']:.1f} / 100")
                result_cols[1].metric("已覆蓋維度權重", f"{result['coverage_pct']:.0f}%")
                with result_cols[2]:
                    st.markdown(f"### {result['classification']}")
                    st.caption("評分是研究篩選排序，不是達成 100 倍的機率。")
                if result["evidence_complete"]:
                    st.success("基本資料覆蓋與來源核對標記達到研究門檻；仍需獨立複核。")
                else:
                    st.warning("此案例尚未達研究證據門檻。請補齊維度、資料期別並核對原始來源後，再把分數與其他公司比較。")
                breakdown = []
                for key, item in result["score_breakdown"].items():
                    breakdown.append({"維度": item["label"], "權重": item["weight"], "輸入值": item["value"], "得分": item["points"], "單位／解釋": item["unit"]})
                st.dataframe(pd.DataFrame(breakdown), use_container_width=True, hide_index=True)

                st.markdown("#### 熊／基準／牛情境估值")
                scenario_rows = []
                for scenario_key, label in (("bear", "熊市情境"), ("base", "基準情境"), ("bull", "牛市情境")):
                    scenario = result["scenarios"][scenario_key]
                    scenario_rows.append({
                        "情境": label, "營收 CAGR 假設%": round(scenario["revenue_cagr_pct"], 2),
                        "終值淨利率%": round(scenario["net_margin_pct"], 2), "終值 P/E": round(scenario["terminal_pe"], 2),
                        "未來營收（百萬元）": round(scenario["future_revenue_twd_mn"], 2),
                        "終值淨利（百萬元）": round(scenario["future_net_income_twd_mn"], 2),
                        "未來股數／目前股數倍數": round(scenario["future_share_factor"], 3),
                        "P/E 估值適用": "是" if scenario["valuation_applicable"] else "否（終值虧損／零利潤）",
                        "每股價值倍數（模型）": round(scenario["per_share_multiple"], 2) if scenario["per_share_multiple"] is not None else "不適用",
                        "年化報酬等值%": round(scenario["implied_annualized_return_pct"], 2) if scenario["implied_annualized_return_pct"] is not None else "不適用",
                    })
                st.dataframe(pd.DataFrame(scenario_rows), use_container_width=True, hide_index=True)
                _scenario_plot_values = [scenario["per_share_multiple"] for scenario in (result["scenarios"]["bear"], result["scenarios"]["base"], result["scenarios"]["bull"])]
                if any(v is not None for v in _scenario_plot_values):
                    st.bar_chart(pd.DataFrame({"每股價值倍數（模型）": _scenario_plot_values}, index=["熊市", "基準", "牛市"]), use_container_width=True, height=240)
                st.caption("情境計算假設終值淨利 × 終值 P/E，並以使用者獨立輸入的未來每三年股數變化假設延伸；未單獨調整淨現金／負債、股利、可轉債、優先股或其他資本結構變化，僅作敏感度分析。終值淨利不為正時會標示 P/E 不適用，而不是硬算成零目標價。")

                targets = pd.DataFrame([{
                    "目標每股倍數": f"{r['target_multiple']}x", "研究年限": r["years"],
                    "所需年化股價報酬%": round(r["required_cagr_pct"], 2),
                    "所需終值營收（百萬元）": round(r["required_revenue_twd_mn"], 2),
                    "營收需成長倍數": round(r["revenue_multiple_needed"], 2),
                    "所需營收 CAGR%": round(r["required_revenue_cagr_pct"], 2) if r["required_revenue_cagr_pct"] is not None else "不適用",
                } for r in result["required_cagr"]])
                st.markdown("#### 5x／10x／100x 的必要條件：不是預測，是數學反推")
                st.dataframe(targets, use_container_width=True, hide_index=True)
                st.caption("反推結果以基準情境的終值 P/E、淨利率與未來股數變化為假設。若所需營收 CAGR 遠高於歷史紀錄，必須提出具體、可核對的市場與公司證據。")
                if result["warnings"]:
                    with st.expander(f"需留意的風險與資料缺口（{len(result['warnings'])}）", expanded=True):
                        for warning in result["warnings"]:
                            st.markdown(f"- {warning}")
                st.info(result["disclosure"])
                _single_signature_payload = {
                    "ticker": result.get("ticker"), "facts": result.get("facts"),
                    "assumptions": result.get("assumptions"), "source_date": result.get("source_date"),
                    "available_date": result.get("available_date"), "as_of_date": result.get("as_of_date"),
                    "source_verified": result.get("source_verified"),
                }
                _single_signature = hashlib.sha256(json.dumps(_single_signature_payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()
                _single_already_saved = st.session_state.get("bagger_single_saved_signature") == _single_signature
                if st.button("已保存此版本" if _single_already_saved else "保存到本機候選資料庫", type="primary", key="bagger_save_result", disabled=_single_already_saved):
                    try:
                        saved = save_candidate(result)
                        st.session_state["bagger_single_saved_signature"] = _single_signature
                        st.success(f"已保存 {saved['ticker']} 研究案例，編號 {saved['case_id'][:10]}。相同輸入不會在本次工作階段重複保存。")
                    except Exception as exc:
                        st.error(f"保存失敗：{type(exc).__name__}: {exc}")

    with tab_batch:
        st.markdown("### 從已核對的財務資料批次篩選候選企業")
        st.caption("此功能不會自動抓取或補造全市場資料。請先整理你有權使用且保留資料期別的 CSV；每列一家公司，所有金額使用新台幣百萬元。")
        template = pd.DataFrame(columns=list(TEMPLATE_COLUMNS)).to_csv(index=False).encode("utf-8-sig")
        st.download_button("下載批次 CSV 範本", template, "tqai_bagger_import_template.csv", "text/csv")
        st.markdown("**必要欄位說明**：`ticker`、`company_name`、`market_cap_twd_mn`、`revenue_twd_mn`、`share_count_change_3y_pct`、`base_revenue_cagr_pct`、`base_net_margin_pct`、`terminal_pe`、`forecast_share_count_change_3y_pct`、`horizon_years`。其餘事實缺漏會降低覆蓋率；不可用 0 假裝資料已知。")
        uploaded = st.file_uploader("上傳財務資料 CSV（UTF-8／UTF-8 BOM）", type=["csv"], key="bagger_batch_csv")
        batch_signature = hashlib.sha256(uploaded.getvalue()).hexdigest() if uploaded is not None else ""
        if uploaded is not None:
            st.caption(f"已選擇檔案：{uploaded.name}；檔案指紋：{batch_signature[:12]}…")
            if st.button("執行批次篩選", type="primary", key="bagger_batch_run"):
                try:
                    uploaded.seek(0)
                    frame = pd.read_csv(uploaded, encoding="utf-8-sig")
                    batch_output = evaluate_batch_frame(frame)
                    if not batch_output.get("valid_upload"):
                        st.session_state["bagger_batch_upload_errors"] = batch_output.get("errors", ["CSV 格式不正確。"])
                        st.session_state.pop("bagger_batch_results", None)
                    else:
                        previous_signature = st.session_state.get("bagger_batch_signature")
                        st.session_state["bagger_batch_results"] = batch_output.get("results", [])
                        st.session_state["bagger_batch_signature"] = batch_signature
                        st.session_state["bagger_batch_upload_errors"] = []
                        if previous_signature != batch_signature:
                            st.session_state["bagger_batch_saved_signature"] = None
                except Exception as exc:
                    st.session_state["bagger_batch_upload_errors"] = [f"CSV 讀取或評估失敗：{type(exc).__name__}: {exc}"]
                    st.session_state.pop("bagger_batch_results", None)
        for upload_error in st.session_state.get("bagger_batch_upload_errors", []):
            st.error(upload_error)
        batch_results = st.session_state.get("bagger_batch_results", [])
        current_signature = st.session_state.get("bagger_batch_signature")
        # Never display/save a previously evaluated file when the user has selected
        # a different CSV but has not yet pressed the evaluate button.
        if uploaded is None or current_signature != batch_signature:
            batch_results = []
            if uploaded is not None:
                st.info("已選擇新檔案；請按「執行批次篩選」後才會顯示新結果。")
        if batch_results and current_signature == batch_signature:
            valid_results = [r for r in batch_results if r.get("valid")]
            invalid_results = [r for r in batch_results if not r.get("valid")]
            st.markdown("#### 批次結果")
            b1, b2, b3 = st.columns(3)
            b1.metric("總列數", len(batch_results))
            b2.metric("可評估", len(valid_results))
            b3.metric("資料錯誤", len(invalid_results))
            if valid_results:
                summary_rows = [{
                    "代碼": r.get("ticker"), "公司": r.get("company_name"), "研究分類": r.get("classification"),
                    "分數": r.get("score"), "覆蓋率%": r.get("coverage_pct"),
                    "基準情境倍數": round(r["scenarios"]["base"]["per_share_multiple"], 2),
                    "資料期別": r.get("source_date"), "公開日期": r.get("available_date"),
                    "資料年齡（日）": r.get("source_age_days"),
                    "已核對標記": "是" if r.get("source_verified") else "否",
                } for r in valid_results]
                summary_df = pd.DataFrame(summary_rows).sort_values(["覆蓋率%", "分數"], ascending=False)
                st.dataframe(summary_df, use_container_width=True, hide_index=True)
                st.download_button("下載批次篩選結果 CSV", summary_df.to_csv(index=False).encode("utf-8-sig"), "tqai_bagger_batch_results.csv", "text/csv")
                if invalid_results:
                    with st.expander(f"查看無法評估的列（{len(invalid_results)}）"):
                        st.dataframe(pd.DataFrame([{"CSV 列": r.get("csv_row_number"), "代碼": r.get("ticker"), "公司": r.get("company_name"), "錯誤": "；".join(r.get("errors", []))} for r in invalid_results]), use_container_width=True, hide_index=True)
                already_saved = st.session_state.get("bagger_batch_saved_signature") == current_signature
                if st.button("保存全部格式有效的研究案例", type="primary", key="bagger_batch_save", disabled=already_saved):
                    try:
                        saved_records = save_candidates(valid_results)
                        st.session_state["bagger_batch_saved_signature"] = current_signature
                        st.success(f"已原子性保存 {len(saved_records)} 筆。相同 CSV 指紋不會在本次工作階段重複保存。")
                    except Exception as exc:
                        st.error(f"批次保存未完成：{type(exc).__name__}: {exc}。請先查看候選資料庫，避免重複追加。")
            else:
                st.warning("沒有可評估的資料列，請修正 CSV 錯誤。")

    with tab_saved:
        st.markdown("### 已保存候選企業")
        if not candidates:
            st.info("目前還沒有研究案例。到「新增研究」輸入已核對資料並計算後，再按「保存到本機候選資料庫」。")
        else:
            summary = []
            for row in candidates:
                base = ((row.get("scenarios") or {}).get("base") or {})
                summary.append({
                    "保存時間": row.get("saved_at"), "代碼": row.get("ticker"), "公司": row.get("company_name"),
                    "研究分類": row.get("classification"), "分數": row.get("score"),
                    "覆蓋率%": row.get("coverage_pct"), "基準情境倍數": round(base.get("per_share_multiple", 0), 2),
                    "財報期別": row.get("source_date"), "資料公開日": row.get("available_date"),
                    "研究基準日": row.get("as_of_date"), "資料年齡（日）": row.get("source_age_days"),
            "已核對標記": "是" if row.get("source_verified") else "否",
                })
            st.dataframe(pd.DataFrame(summary), use_container_width=True, hide_index=True)
            export_json = json.dumps(candidates, ensure_ascii=False, indent=2)
            st.download_button("下載候選資料 JSON 備份", export_json.encode("utf-8"), "bagger_watchlist_backup.json", "application/json")
            export_csv = pd.DataFrame(summary).to_csv(index=False).encode("utf-8-sig")
            st.download_button("下載候選清單 CSV", export_csv, "bagger_watchlist.csv", "text/csv")
            delete_options = {f"{r.get('ticker')}｜{r.get('company_name')}｜{str(r.get('case_id'))[:8]}": r.get("case_id") for r in candidates}
            selected = st.selectbox("選擇要刪除的研究案例（只刪候選資料庫紀錄）", ["不刪除"] + list(delete_options.keys()))
            confirm_delete = st.checkbox("我確認只刪除該筆本機研究快照", key="bagger_confirm_delete")
            if selected != "不刪除" and st.button("刪除所選案例", key="bagger_delete_candidate", disabled=not confirm_delete):
                try:
                    if delete_candidate(delete_options[selected]):
                        st.success("已刪除該研究案例；原始財報與交易資料不受影響。")
                        st.rerun()
                except Exception as exc:
                    st.error(f"刪除失敗：{type(exc).__name__}: {exc}")

    with tab_method:
        st.markdown("### 使用流程")
        steps = [
            ("01｜先核對事實", "從公司年報、季報或官方公告取得同一期別的營收、毛利率、營業利益率、ROIC、現金流與股數變化。"),
            ("02｜填入資料公開日", "公開日期必須不晚於研究基準日；財報期別與公開日期是兩件事，不能用財報所屬年度取代公開日。"),
            ("03｜再填寫估值假設", "未來 CAGR、終值淨利率與終值本益比是研究假設，不是已知事實。請設多組合理假設做敏感度測試。"),
            ("04｜閱讀風險與覆蓋率", "缺失欄位不補零或中性分數；低覆蓋案例不應與完整案例直接排序。"),
            ("05｜保存並持續追蹤", "每次財報更新時另存新快照，對照過去假設是否實現；不可用事後資訊回填舊期的輸入。"),
        ]
        for title, body in steps:
            st.markdown(f"**{title}**  \n{body}")
        st.warning("目前這是研究工具，不會自動抓取或驗證每家公司的歷史財報，也不會輸出買進指令。輸入值仍須由研究者自行核對。")
