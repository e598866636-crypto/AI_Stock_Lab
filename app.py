import streamlit as st
import json
import os
from html import escape as html_escape
import numpy as np
import pandas as pd
import plotly.graph_objects as fgo
from engines.logging_config import get_logger
logger = get_logger(__name__)

# v2.9.70.1 熱修：Streamlit Cloud 熱重載會沿用 sys.modules 內的舊版
# engines 模組，新版 app.py import 新函數名（如 format_percent_value）
# 時在模組頂層直接 ImportError、整個 app 無法啟動。守衛必須在
# from-import 之前執行：先 import 模組本體，缺任一所需名稱或
# LOGIC_VERSION 過舊就 reload 磁碟上的新版，再取名稱。
import importlib as _importlib


def _ensure_fresh_module(module_name, required_names, min_logic_version=0):
    mod = _importlib.import_module(module_name)
    if (getattr(mod, "LOGIC_VERSION", 0) < min_logic_version
            or any(not hasattr(mod, n) for n in required_names)):
        mod = _importlib.reload(mod)
    return mod


_ui_search = _ensure_fresh_module(
    "engines.ui_search_helpers",
    ("_resolve_stock_search", "_resolve_custom_scan_list"))
_resolve_stock_search = _ui_search._resolve_stock_search
_resolve_custom_scan_list = _ui_search._resolve_custom_scan_list

_ui_fmt = _ensure_fresh_module(
    "engines.ui_format_helpers",
    ("format_metric_value", "format_stars", "trend_state_label",
     "EXPERIMENTAL_SCORE_WARNING", "display_value", "display_count",
     "sanitize_display_rows", "source_status_label",
     "resolve_source_display_status", "latest_date_display",
     "format_percent_value", "institutional_participation_display"),
    min_logic_version=701)
format_metric_value = _ui_fmt.format_metric_value
format_stars = _ui_fmt.format_stars
trend_state_label = _ui_fmt.trend_state_label
EXPERIMENTAL_SCORE_WARNING = _ui_fmt.EXPERIMENTAL_SCORE_WARNING
display_value = _ui_fmt.display_value
display_count = _ui_fmt.display_count
sanitize_display_rows = _ui_fmt.sanitize_display_rows
source_status_label = _ui_fmt.source_status_label
resolve_source_display_status = _ui_fmt.resolve_source_display_status
latest_date_display = _ui_fmt.latest_date_display
format_percent_value = _ui_fmt.format_percent_value
institutional_participation_display = _ui_fmt.institutional_participation_display

_ui_sanitize = _ensure_fresh_module(
    "engines.ui_display_sanitize",
    ("display_text", "sanitize_dataframe_for_display"),
    min_logic_version=701)
display_text = _ui_sanitize.display_text
_df_display = _ui_sanitize.sanitize_dataframe_for_display
from engines.data_engine import DataEngine
from engines.indicator_engine import IndicatorEngine
from engines.structure_engine import StructureEngine
from engines.divergence_engine import DivergenceEngine
from engines.strategy_engine import StrategyEngine
from engines.momentum_engine import MomentumEngine
from engines.evidence_engine import EvidenceEngine
from engines.risk_engine import RiskEngine
from engines.backtest_engine import BacktestEngine
from engines.db_engine import DatabaseEngine
from engines.scanner_engine import ScannerEngine
from engines.chip_engine import ChipEngine
from engines.chip_flow_engine import ChipFlowEngine
from engines.industry_engine import IndustryEngine
from engines.name_engine import NameEngine
# v2.9.66：雲端熱重載可能沿用舊版 name_engine（市場別回「上市/上櫃」），
# 以 LOGIC_VERSION 守衛強制 reload 一次。
try:
    import engines.name_engine as _name_mod
    if getattr(_name_mod, "LOGIC_VERSION", 0) < 69:
        import importlib as _il_name
        _il_name.reload(_name_mod)
        NameEngine = _name_mod.NameEngine
except Exception:
    pass
from engines.timeframe_engine import TimeframeEngine
from engines.fundamental_engine import FundamentalEngine
from engines.etf_engine import ETFEngine
from engines.stock_academy_engine import StockAcademyEngine
from engines.stock_directory_engine import StockDirectoryEngine
from engines.macro_engine import MacroEngine
from engines.options_engine import OptionsEngine
from engines.sector_rotation_engine import SectorRotationEngine
from engines.portfolio_engine import PortfolioEngine
from engines.seasonality_engine import SeasonalityEngine
from engines.pattern_engine import PatternEngine
from engines.breakout_engine import BreakoutEngine
from engines.rs_rating_engine import RSRatingEngine
from engines.canslim_engine import CanslimEngine
from engines.stage_engine import StageEngine
from engines.decision_engine import DecisionEngine
from engines.decision_audit_engine import DecisionAuditEngine
from engines.news_engine import NewsEngine
from engines.data_quality_engine import DataQualityEngine
from engines.data_maintenance_engine import DataMaintenanceEngine
from engines.auto_data_sync_engine import AutoDataSyncEngine
from research.event_inventory import run_inventory, backfill_event_etf_classification
from research.bagger_lab_ui import render_bagger_lab



# v2.9.52 盤中當日變化（TWSE MIS 官方即時行情，快取 60 秒節流）
@st.cache_data(ttl=60, show_spinner=False)
def _intraday_cached(codes_key: str):
    import sqlite3 as _sq3
    from engines.intraday import fetch_intraday
    codes = [c.strip() for c in codes_key.split(",") if c.strip()]
    markets = {}
    try:
        _c = _sq3.connect("data/tqai.db")
        for _code, _mkt in _c.execute(
                "SELECT code, market FROM stock_directory WHERE code IN (%s)"
                % ",".join("?" * len(codes)), codes):
            markets[_code] = "otc" if _mkt == "otc" else "tse"
        _c.close()
    except Exception:
        pass
    return fetch_intraday([(c, markets.get(c, "tse")) for c in codes])

def _render_intraday():
    st.markdown("### 📡 盤中行情（TWSE MIS）")
    _codes = st.text_input("盤中追蹤代號（逗號分隔）", value="2464,1591,3441,2409,1312",
                           key="intraday_codes")
    if st.button("更新盤中資料", key="intraday_refresh"):
        _intraday_cached.clear()
    try:
        _d = _intraday_cached(_codes)
    except Exception as _e:
        st.warning(f"盤中資料暫無法取得：{_e}")
        return
    if not _d.get("indices"):
        _mis_stats, _mis_latest, _ = _auto_update_snapshot()
        st.info("目前抓不到 MIS 盤中資料（非交易時段、休市或來源暫時不可用），"
                "不顯示推估數字；以下分析改用本機快取收盤"
                f"（快取 {int(_mis_stats.get('cached_tickers') or 0)} 檔、"
                f"資料日期 {_mis_latest or '未知'}，非即時）。")
        return
    st.caption(f"資料時間：{_d.get('as_of') or '未知'}｜來源：{_d['source']}｜快取 60 秒")
    _cols = st.columns(len(_d["indices"]))
    for _i, _q in enumerate(_d["indices"]):
        _cols[_i].metric(_q["name"], f"{_q['price']:,.2f}",
                         f"{_q['change']:+,.2f} ({_q['change_pct']:+.2f}%)")
    if _d["stocks"]:
        st.markdown("**追蹤個股盤中**")
        st.dataframe(_df_display([{"代號": q["code"], "名稱": q["name"], "成交價": q["price"],
                       "漲跌%": q["change_pct"], "最高": q["high"], "最低": q["low"],
                       "成交量(張)": q["volume_lots"], "時間": q["time"]}
                      for q in _d["stocks"]]), width="stretch", hide_index=True)
    if _d["sectors"]:
        st.markdown("**類股指數盤中漲跌（資金方向）**")
        st.dataframe(_df_display([{"類股": q["sector"], "指數": q["price"], "漲跌%": q["change_pct"]}
                      for q in _d["sectors"]]), width="stretch", hide_index=True)
    st.caption("類股成交比重與漲跌家數請至玩股網類股頁/騰落線查看（下方連結）；"
               "TQAI 不抓取玩股網專有資料。")

# v2.9.52 玩股網（WantGoo）公開頁面深連結：只連結、不抓取專有/登入資料
def _render_wantgoo_links(keys=None, ticker=None):
    try:
        from engines.wantgoo import market_links as _wg_links, stock_url as _wg_stock
        st.markdown("#### 🔗 外部參考連結（玩股網 WantGoo）")
        if ticker:
            st.link_button(f"玩股網個股頁：{ticker}（即時走勢、壓力支撐、法人、主力）",
                           _wg_stock(ticker), use_container_width=True)
        _links = [l for l in _wg_links() if keys is None or l["key"] in keys]
        _cols = st.columns(3)
        for _i, _l in enumerate(_links):
            with _cols[_i % 3]:
                st.link_button(_l["label"], _l["url"], use_container_width=True,
                               help=_l["description"])
        st.caption("玩股網為外部資訊來源，點擊後於玩股網查看即時資料；主力分點等登入/專有資料 TQAI 不抓取、不編造。"
                   "TQAI 內建數字來自官方來源（TWSE T86、集保 TDCC、官方產業分類）。")
    except Exception as _e:
        st.caption(f"玩股網連結暫無法產生：{_e}")

# v2.9.68 注意/處置燈號：TWSE/TPEx 官方公開端點，快取 30 分鐘；
# 測試環境不打網路，抓取失敗回 None 顯示缺項，不編造。
@st.cache_data(ttl=1800, show_spinner=False)
def _notice_disposal_cached(_today_iso: str):
    from engines.notice_disposal import fetch_notice_disposal
    return fetch_notice_disposal()

def _notice_disposal_data():
    if os.environ.get("PYTEST_CURRENT_TEST") or \
            os.environ.get("TQAI_DISABLE_NOTICE_DISPOSAL") == "1":
        return None
    try:
        from datetime import date as _date_nd
        return _notice_disposal_cached(_date_nd.today().isoformat())
    except Exception:
        return None

def _notice_disposal_caption(_nd):
    # v2.9.70：去重口徑明示（檔數去重、筆數原始），委派模組單一實作
    try:
        import engines.notice_disposal as _nd_mod
        if getattr(_nd_mod, "LOGIC_VERSION", 0) < 70:
            import importlib as _il_nd; _il_nd.reload(_nd_mod)
        return _nd_mod.notice_disposal_caption(_nd)
    except Exception:
        if not _nd:
            return "注意/處置燈號：缺項（官方端點未取得或測試環境停用），不編造。"
        return (f"注意/處置燈號（官方公告，查詢日 {_nd.get('as_of')}，檔數去重）："
                f"注意 {_nd.get('attention_count')} 檔、處置 {_nd.get('disposal_count')} 檔。"
                "燈號為公告狀態描述，非買賣建議。")

# 設置企業級寬螢幕版面
APP_VERSION = "v2.9.70.1"  # 全站版本單一來源，子模組不再各自標舊版號

def _stale_guard(key, signature, label):
    """v2.9.65：條件切換（預設/排序/法人別/門檻）後，舊數字不得冒充
    新條件。切換當下先顯示更新中提示，計算完成後改標目前顯示條件。"""
    _ph = st.empty()
    _prev = st.session_state.get(key)
    if _prev is not None and _prev != signature:
        _ph.warning(f"⏳ 條件已變更（{label}），下方數字重新計算中，"
                    "更新完成前請勿以舊數字判讀。")
    st.session_state[key] = signature
    return _ph

def _stale_done(ph, label):
    ph.caption(f"✅ 目前顯示條件：{label}")
st.set_page_config(layout="wide", page_title=f"TQAI Pro Enterprise {APP_VERSION}", page_icon="📈")

# v2.9.41 冷啟動種子名錄（雲端 DB 為空時載入官方快照）
try:
    from engines.seed_bootstrap import ensure_seed_directory as _ensure_seed
    _ensure_seed()
except Exception:
    pass

# v2.9.55 程式自動更新：開啟時偵測快取不足/資料落後，自動有界輪替同步。
# 同一 session 只觸發一次（session_state guard）；快取足但來源落後時跨
# session 6 小時節流；環境變數 TQAI_DISABLE_AUTO_UPDATE=1 可停用（測試用）。
def _auto_update_snapshot():
    import sqlite3 as _sq
    _stats = {"cached_tickers": 0, "total_rows": 0}
    _latest = None
    _last_attempt = None
    try:
        _stats = DatabaseEngine.get_db_stats()
    except Exception:
        pass
    try:
        _c = _sq.connect(DatabaseEngine.DEFAULT_DB_PATH)
        _row = _c.execute("SELECT MAX(date) FROM stock_prices").fetchone()
        _latest = _row[0] if _row else None
        try:
            _r2 = _c.execute("SELECT value FROM auto_sync_config WHERE key='auto_update_last_attempt'").fetchone()
            _last_attempt = _r2[0] if _r2 else None
        except Exception:
            pass
        _c.close()
    except Exception:
        pass
    return _stats, _latest, _last_attempt

def _expected_close_date_str():
    """應有收盤日（最近已收盤交易日，13:30 後含當日）；失敗回 None 顯示未知。"""
    try:
        from engines.auto_update import expected_latest_trading_day as _exp_day
        return _exp_day().isoformat()
    except Exception:
        return None

def _run_program_auto_update():
    if os.environ.get("TQAI_DISABLE_AUTO_UPDATE") == "1":
        return
    if st.session_state.get("auto_update_attempted"):
        return
    try:
        from engines.auto_update import auto_update_decision
        _stats, _latest, _last_attempt = _auto_update_snapshot()
        _decision = auto_update_decision(_stats.get("cached_tickers"), _latest,
                                         already_attempted=False,
                                         last_attempt_at=_last_attempt)
        st.session_state["auto_update_decision"] = _decision
        if not _decision["should_run"]:
            st.session_state["auto_update_attempted"] = True
            return
        _rounds = int(_decision["rounds"])
        _results = []
        _prev_cached = int(_stats.get("cached_tickers") or 0)
        _reached = False
        with st.status(f"🔄 程式自動更新中（{'；'.join(_decision['reasons'])}），"
                       f"最多 {_rounds} 輪、每輪最多 300 檔，達 850 檔即停…",
                       expanded=True) as _status:
            for _i in range(_rounds):
                st.write(f"第 {_i + 1}/{_rounds} 輪同步中…")
                _res = AutoDataSyncEngine.run(
                    profile="auto_on_open", trigger_type="program_auto_update",
                    db_path=DatabaseEngine.DEFAULT_DB_PATH,
                    project_root=os.path.dirname(os.path.abspath(__file__)),
                    universe="directory", max_tickers=300, batch_size=20)
                _results.append({"status": _res.get("status"),
                                 "finished_at": _res.get("finished_at")})
                _stats2, _latest2, _ = _auto_update_snapshot()
                st.write(f"第 {_i + 1} 輪完成：快取 {display_count(_stats2.get('cached_tickers'))} 檔，"
                         f"資料日期 {display_text(_latest2, missing='未知')}（狀態 {display_text(_res.get('status'), missing='未知')}）")
                _now_cached = int(_stats2.get("cached_tickers") or 0)
                if _now_cached >= 850 and \
                        str(_latest2 or "") >= _decision["expected_date"]:
                    _reached = True
                    break
                if _now_cached <= _prev_cached and _i >= 1:
                    st.write("本輪快取無成長，停止自動輪替（來源可能節流）；"
                             "可稍後重新開啟或到資料同步手動同步。")
                    _reached = True  # 無成長才鎖定 session，避免每次互動重跑
                    break
                _prev_cached = max(_prev_cached, _now_cached)
            _status.update(label="🔄 程式自動更新完成" if _reached else
                           "🔄 自動更新本輪完成，快取尚未達 850 檔，下次互動將繼續補齊",
                           state="complete")
        # v2.9.62：達標或無成長才鎖定 session；未達標但有成長時不鎖，
        # 下次互動/切換工作區自動續跑（舊版同步前就鎖定，中斷後停在
        # 298 檔不再補，策略候選只剩資料不足死路訊息）。
        st.session_state["auto_update_attempted"] = _reached
        st.session_state["auto_update_reached"] = _reached
        try:
            AutoDataSyncEngine._set_config("auto_update_last_attempt",
                                           _decision["checked_at"])
        except Exception:
            pass
        st.session_state["auto_update_result"] = _results
        st.cache_data.clear()
    except Exception as _e:
        st.warning(f"程式自動更新未完成（{type(_e).__name__}: {_e}）；"
                   "可到「🤖 資料同步」手動同步。")

_run_program_auto_update()

# v2.9.41：提升資料同步的清洗診斷、來源狀態視覺層級，以及同步結果的原始／最終品質區分。
st.markdown("""
<style>
:root { --tqai-ink:#14243a; --tqai-muted:#64748b; --tqai-accent:#0f9f91; --tqai-line:#dce5ef; }
html, body, [class*="css"] { font-family: Inter, "Noto Sans TC", "Microsoft JhengHei", sans-serif; }
[data-testid="stAppViewContainer"] { background: linear-gradient(180deg, #f7f9fc 0%, #f3f6fb 100%); }
[data-testid="stHeader"] { background: rgba(247,249,252,.86); }
.block-container { max-width: 1600px; padding-top: 1.35rem; padding-bottom: 3rem; }
[data-testid="stSidebar"] { background: #eef3f8; border-right: 1px solid #d9e3ee; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { color: #42536b; }
[data-testid="stMetric"] { background:#ffffff; border:1px solid var(--tqai-line); border-radius:14px; padding:14px 16px; box-shadow:0 3px 12px rgba(20,36,58,.035); }
[data-testid="stMetricLabel"] { color:#64748b; font-weight:600; }
[data-testid="stMetricValue"] { color:var(--tqai-ink); font-weight:750; }
[data-testid="stExpander"] { background:#ffffff; border:1px solid var(--tqai-line); border-radius:12px; overflow:hidden; }
[data-testid="stTabs"] button { font-weight:650; }
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] button { border-radius:10px; min-height:2.65rem; font-weight:650; border:1px solid #d4dfeb; transition:all .15s ease; }
.stButton > button[kind="primary"], [data-testid="stFormSubmitButton"] button[kind="primary"] { background:linear-gradient(135deg,#0f766e,#0f9f91); border-color:#0f766e; color:white; box-shadow:0 4px 10px rgba(15,118,110,.15); }
.stButton > button:hover, .stDownloadButton > button:hover { border-color:#0f9f91; transform:translateY(-1px); }
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input, [data-testid="stSelectbox"] > div, [data-testid="stTextArea"] textarea { border-radius:9px; }
[data-testid="stDataFrame"], [data-testid="stTable"] { border:1px solid var(--tqai-line); border-radius:12px; overflow:hidden; background:#fff; }
[data-testid="stAlert"] { border-radius:12px; }
[data-testid="stTabs"] [role="tab"] { border-radius:9px 9px 0 0; padding:9px 13px; }
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible, input:focus-visible, textarea:focus-visible { outline:3px solid rgba(15,159,145,.35); outline-offset:2px; }
.stButton > button:disabled { opacity:.52; cursor:not-allowed; transform:none; }
.tqai-section-kicker { color:#0f766e; font-size:.76rem; text-transform:uppercase; font-weight:800; letter-spacing:.12em; }
.tqai-action-card { height:100%; padding:15px 16px; border-radius:14px; background:#fff; border:1px solid var(--tqai-line); }
.tqai-action-card p { color:var(--tqai-muted); font-size:.86rem; line-height:1.55; margin-bottom:0; }
.tqai-step-note { padding:12px 14px; background:#f8fafc; border:1px solid #dce5ef; border-left:4px solid #0f9f91; border-radius:10px; color:#334155; }
.tqai-global-header { display:flex; align-items:center; justify-content:space-between; gap:1rem; padding:14px 20px; margin:0 0 18px 0; color:white; border-radius:16px; background:linear-gradient(110deg,#14243a 0%,#203b5c 60%,#0f766e 100%); box-shadow:0 8px 24px rgba(20,36,58,.12); }
.tqai-global-brand { font-size:1.06rem; font-weight:800; letter-spacing:.02em; }
.tqai-global-sub { margin-top:3px; color:#d8e5f3; font-size:.78rem; }
.tqai-version-pill { flex:0 0 auto; border:1px solid rgba(255,255,255,.26); color:#e5fff9; padding:6px 10px; border-radius:999px; font-size:.78rem; font-weight:700; background:rgba(255,255,255,.08); }
.tqai-page-hero { padding:25px 27px 23px; margin-bottom:18px; border-radius:18px; background:linear-gradient(115deg,#13243b 0%,#24466a 67%,#0f766e 100%); color:white; box-shadow:0 9px 24px rgba(20,36,58,.12); }
.tqai-page-hero h1 { color:white; margin:.2rem 0 .55rem; font-size:2rem; letter-spacing:.01em; }
.tqai-page-hero p { color:#dce8f5; max-width:900px; line-height:1.65; margin-bottom:.8rem; }
.tqai-eyebrow { color:#8ce3d7; font-size:.75rem; font-weight:800; letter-spacing:.14em; }
.tqai-hero-steps { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
.tqai-hero-steps span { background:rgba(255,255,255,.10); border:1px solid rgba(255,255,255,.18); color:#eaf6ff; padding:5px 10px; border-radius:999px; font-size:.78rem; }
.tqai-home-card { height:100%; background:#fff; border:1px solid #dce5ef; border-radius:15px; padding:18px 18px 15px; box-shadow:0 4px 14px rgba(20,36,58,.035); }
.tqai-home-card h3 { margin:0 0 8px; color:#14243a; font-size:1.05rem; }
.tqai-home-card p { margin:0; color:#64748b; line-height:1.55; font-size:.9rem; }
.tqai-small-note { color:#64748b; font-size:.82rem; }
.tqai-source-card { min-height:190px; height:100%; padding:17px 17px 15px; margin-bottom:10px; position:relative; overflow:hidden; background:rgba(255,255,255,.98); border:1px solid #dce5ef; border-radius:15px; box-shadow:0 4px 15px rgba(20,36,58,.035); transition:transform .16s ease, box-shadow .16s ease; }
.tqai-source-card:before { content:""; position:absolute; left:0; right:0; top:0; height:3px; background:linear-gradient(90deg,#0f766e,#45c7b2,#93c5fd); }
.tqai-source-card:hover { transform:translateY(-2px); box-shadow:0 8px 22px rgba(20,36,58,.075); }
.tqai-source-head { display:flex; align-items:flex-start; justify-content:space-between; gap:8px; margin-bottom:8px; }
.tqai-source-name { font-size:.99rem; font-weight:800; color:#14243a; line-height:1.4; }
.tqai-source-provider { font-size:.76rem; color:#64748b; line-height:1.4; margin-top:4px; }
.tqai-source-pill { white-space:nowrap; display:inline-block; padding:4px 8px; border-radius:999px; font-weight:800; font-size:.72rem; border:1px solid transparent; }
.tqai-source-pill.fresh { color:#166534; background:#dcfce7; border-color:#bbf7d0; }
.tqai-source-pill.degraded, .tqai-source-pill.due { color:#92400e; background:#fef3c7; border-color:#fde68a; }
.tqai-source-pill.stale, .tqai-source-pill.error, .tqai-source-pill.blocked { color:#991b1b; background:#fee2e2; border-color:#fecaca; }
.tqai-source-pill.unknown, .tqai-source-pill.running { color:#475569; background:#f1f5f9; border-color:#cbd5e1; }
.tqai-source-meta { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin:11px 0; }
.tqai-source-meta div { padding:8px 9px; background:#f8fafc; border-radius:9px; border:1px solid #edf2f7; }
.tqai-source-meta small { display:block; font-size:.69rem; color:#64748b; margin-bottom:3px; }
.tqai-source-meta strong { display:block; font-size:.79rem; color:#1e293b; overflow-wrap:anywhere; }
.tqai-source-action { font-size:.79rem; color:#475569; line-height:1.5; margin:6px 0 0; }
.tqai-health-banner { display:block; padding:14px 17px; margin:12px 0 16px; border:1px solid #dce5ef; border-left:5px solid #94a3b8; border-radius:12px; background:#fff; color:#334155; box-shadow:0 3px 12px rgba(20,36,58,.025); line-height:1.6; }
.tqai-health-banner.critical { border-left-color:#dc2626; background:linear-gradient(90deg,#fff7f7,#fff 45%); }
.tqai-health-banner.warning { border-left-color:#d97706; background:linear-gradient(90deg,#fffbeb,#fff 45%); }
.tqai-health-banner.healthy { border-left-color:#059669; background:linear-gradient(90deg,#f0fdf4,#fff 45%); }
[data-testid="stForm"] { background:rgba(255,255,255,.82); padding:18px 18px 14px; border:1px solid #dce5ef; border-radius:16px; box-shadow:0 4px 15px rgba(20,36,58,.025); }
[data-testid="stForm"] [data-testid="stMarkdownContainer"] p { color:#475569; }
.tqai-result-strip { display:flex; flex-wrap:wrap; gap:10px; margin:8px 0 14px; }
.tqai-result-chip { border:1px solid #dce5ef; background:#fff; border-radius:11px; padding:9px 12px; color:#334155; font-size:.82rem; }
[data-testid="stSidebar"] [data-testid="stRadio"] label { padding:7px 10px; border-radius:9px; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:hover { background:#e2ebf5; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) { background:#0f766e; color:white; font-weight:700; }
.stMultiSelect [data-baseweb="tag"] { background:#0f766e; }
@media (max-width: 720px) { [data-testid="stSidebar"] { min-width:240px; } .tqai-version-pill { display:none; } .block-container { padding: .8rem .8rem 2rem; } .tqai-global-header { padding:12px 14px; } .tqai-page-hero { padding:19px; } .tqai-page-hero h1 { font-size:1.55rem; } }

/* v2.9.41 全版面美化：深色專業終端風 */
[data-testid="stAppViewContainer"] { background: radial-gradient(1200px 600px at 80% -10%, #16324a 0%, #0b1220 55%) !important; color:#e6eef7; }
[data-testid="stHeader"] { background: rgba(11,18,32,.85) !important; backdrop-filter: blur(8px); }
[data-testid="stSidebar"] { background: linear-gradient(180deg,#0e1a2c,#0b1220) !important; border-right:1px solid #1e344d !important; }
[data-testid="stSidebar"] * { color:#dbe7f3; }
[data-testid="stMetric"] { background:linear-gradient(160deg,#132238,#0f1c30) !important; border:1px solid #213a57 !important; border-radius:16px !important; box-shadow:0 8px 24px rgba(0,0,0,.35) !important; }
[data-testid="stMetricLabel"] { color:#8fb3cc !important; letter-spacing:.04em; }
[data-testid="stMetricValue"] { color:#f2f8ff !important; }
[data-testid="stExpander"], [data-testid="stForm"] { background:#101d31 !important; border:1px solid #213a57 !important; border-radius:16px !important; }
[data-testid="stDataFrame"], [data-testid="stTable"] { border:1px solid #213a57 !important; border-radius:14px !important; background:#0f1c30 !important; }
h1,h2,h3,h4 { color:#f2f8ff !important; letter-spacing:.01em; }
p, li, .stCaption, [data-testid="stCaptionContainer"] { color:#b9cbdd; }
.stButton > button { background:#132238; color:#e6eef7; border:1px solid #2a4a6b !important; border-radius:12px !important; }
.stButton > button[kind="primary"] { background:linear-gradient(135deg,#0d9488,#2dd4bf) !important; color:#04241f !important; font-weight:800; border:none !important; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:hover { background:#1a2f47 !important; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) { background:linear-gradient(90deg,#0d9488,#14b8a6) !important; color:#04241f !important; }
.tqai-home-card,.tqai-action-card,.tqai-source-card { background:linear-gradient(160deg,#132238,#0f1c30) !important; border:1px solid #213a57 !important; color:#dbe7f3; }
.tqai-home-card h3,.tqai-source-name { color:#f2f8ff !important; }
.tqai-home-card p,.tqai-action-card p { color:#9db8cf !important; }
[data-testid="stAlert"] { border-radius:14px !important; }
hr { border-color:#213a57 !important; }
::-webkit-scrollbar { width:10px; height:10px; } ::-webkit-scrollbar-thumb { background:#2a4a6b; border-radius:8px; }
</style>
<style>
/* v2.9.52 美編：卡片層次、間距、圓角、hover */
.tqai-home-card{border-radius:16px!important;padding:18px!important;transition:transform .15s ease,border-color .15s ease}
.tqai-home-card:hover{transform:translateY(-2px);border-color:rgba(45,212,191,.55)!important}
[data-testid="stMetric"]{border-radius:14px!important;padding:14px 16px!important}
.stButton>button{border-radius:12px!important;font-weight:600}
[data-testid="stExpander"]{border-radius:14px!important;overflow:hidden}
h1{letter-spacing:.02em} h2,h3{letter-spacing:.01em}
[data-testid="stDataFrame"]{border-radius:12px;overflow:hidden}
section[data-testid="stSidebar"] .stRadio label{border-radius:10px;padding:6px 10px}
</style>

<div class="tqai-global-header">
  <div><div class="tqai-global-brand">TQAI PRO　／　QUANTITATIVE DECISION STUDIO</div><div class="tqai-global-sub">資料可信度　→　研究證據　→　風險決策　→　事後驗證</div></div>
  <div class="tqai-version-pill">ENTERPRISE · v2.9.70</div>
</div>
""", unsafe_allow_html=True)

_data_health = {"status": "unknown", "issues": []}
_data_health_messages = []

# 每次 Streamlit session 載入時先檢查本機資料新鮮度與研究輸出一致性。
# 此檢查只讀取 SQLite/CSV/JSON，不會發送網路請求，也不會自動改寫資料。
try:
    _data_health = DataQualityEngine.inspect()
    _data_health_messages = DataQualityEngine.format_messages(_data_health)
    _health_status_for_banner = str(_data_health.get("status", "unknown")).lower()
    if _health_status_for_banner in {"blocked", "stale"}:
        st.error(
            f"資料品質狀態：{_health_status_for_banner.upper()}。部分行情不可用或已過期；歷史分析仍可查看，但近期交易訊號應先停止採用並檢查資料。"
        )
        if _data_health_messages:
            with st.expander(f"查看 {len(_data_health_messages)} 項資料品質警示"):
                for _message in _data_health_messages:
                    st.markdown(f"- {_message}")
    elif _data_health_messages:
        st.warning(f"資料品質提醒：共有 {len(_data_health_messages)} 項需要確認，部分分析可能不完整。")
        with st.expander("查看資料品質詳細原因"):
            for _message in _data_health_messages:
                st.markdown(f"- {_message}")
    elif _health_status_for_banner == "unknown":
        st.warning("資料品質狀態未知：健康檢查未能提供完整結果。請先到資料品質中心重新診斷。")
except Exception as _health_exc:
    # 健康檢查不可讓主介面起不來，但要明確揭露無法檢查的狀態。
    st.warning(f"資料品質檢查暫時無法完成：{type(_health_exc).__name__}: {_health_exc}")

# 頂部市場條（v2.9.41 快取 10 分鐘，避免每次互動重查 DB）
@st.cache_data(ttl=120, show_spinner=False)
def _market_strip_html() -> str:
    # v2.9.58：頁首優先 TWSE MIS 最新報價（含當日收盤），抓不到才退快取並標日期；
    # 快取漲跌只算連續交易日，缺日不把多日漲跌誤標單日（12/23 指數缺 12/22 列曾誤顯示 -5.69%）。
    import sqlite3 as _sq
    from engines.intraday import consecutive_change_pct, fetch_quotes
    _items = [("^TWII", "t00", "加權指數"), ("2330", "2330", "台積電"),
              ("0050", "0050", "元大台灣50"), ("2317", "2317", "鴻海"), ("2454", "2454", "聯發科")]
    _mis = {}
    try:
        _mis = {q["code"]: q for q in fetch_quotes([f"tse_{c}.tw" for _, c, _ in _items])}
    except Exception:
        _mis = {}
    _conn = _sq.connect("data/tqai.db")
    _strip, _dates, _used_mis = [], [], False
    for _sym, _code, _label in _items:
        _q = _mis.get(_code)
        if _q and _q.get("price"):
            _chg = _q.get("change_pct") or 0.0
            _arrow = "▲" if _chg > 0 else ("▼" if _chg < 0 else "—")
            _color = "#f87171" if _chg > 0 else ("#4ade80" if _chg < 0 else "#94a3b8")
            _d = str(_q.get("date") or "")
            _d = f"{_d[:4]}-{_d[4:6]}-{_d[6:]}" if len(_d) == 8 else _d
            _strip.append(f'<span style="margin-right:18px">{_label} <b>{_q["price"]:,.2f}</b> '
                          f'<span style="color:{_color}">{_arrow} {_chg:+.2f}%</span> '
                          f'<span style="opacity:.65">({_d} MIS)</span></span>')
            _dates.append(_d); _used_mis = True
            continue
        _rows = _conn.execute(
            "SELECT date, close FROM stock_prices WHERE ticker=? ORDER BY date DESC LIMIT 2",
            (_sym,)).fetchall()
        if _rows:
            _chg, _gap = consecutive_change_pct(_rows)
            if _chg is None:
                _chg_html = f'<span style="opacity:.65">（缺前一交易日，不計單日漲跌）</span>'
            else:
                _arrow = "▲" if _chg > 0 else ("▼" if _chg < 0 else "—")
                _color = "#f87171" if _chg > 0 else ("#4ade80" if _chg < 0 else "#94a3b8")
                _chg_html = f'<span style="color:{_color}">{_arrow} {_chg:+.2f}%</span>'
            _strip.append(f'<span style="margin-right:18px">{_label} <b>{_rows[0][1]:,.2f}</b> '
                          f'{_chg_html} <span style="opacity:.65">({_rows[0][0]} 快取)</span></span>')
            _dates.append(str(_rows[0][0]))
    _conn.close()
    if _strip and _dates:
        _latest = max(_dates)
        _src = "TWSE MIS 最新報價" if _used_mis else "快取收盤（非即時）"
        _strip.insert(0, f'<span style="margin-right:18px;opacity:.65">行情列：{_src} {_latest}</span>')
    return "".join(_strip)

try:
    _strip_html = _market_strip_html()
    if _strip_html:
        st.markdown('<div style="padding:10px 16px;border:1px solid #213a57;border-radius:12px;'
                    'background:#0f1c30;margin-bottom:14px;font-size:.92rem">'
                    + _strip_html + "</div>", unsafe_allow_html=True)
except Exception:
    pass

def _set_ticker_scoped_state(key: str, ticker: str, value):
    """
    ⚠️ 修正說明：大戶持股／董監持股／季節循環分析／短線命中率這幾個子功能的
    查詢結果，原本直接存在跟股票代碼無關的固定 session_state key 底下。
    情境重現：分析 2330 時查了大戶持股，接著換成分析 2317 並重新啟動分析，
    這個子功能區塊會「繼續顯示 2330 的舊資料」（因為沒有被清除，也不會
    自動重新查詢），而且更容易造成混淆的是：畫面上其他有用到當下 `ticker`
    變數的部分（例如大戶持股歷史趨勢圖）會正確顯示 2317 的資料，變成同一
    個畫面混雜兩檔股票的資訊。

    修法：把查詢當下的股票代碼一起存進去，讀取時比對是否跟目前分析中的
    股票一致，不一致就視為「這檔股票還沒查詢過」，不會顯示舊資料。
    """
    st.session_state[key] = {"_ticker": ticker, "_value": value}


def _get_ticker_scoped_state(key: str, ticker: str):
    wrapper = st.session_state.get(key)
    if wrapper and wrapper.get("_ticker") == ticker:
        return wrapper.get("_value")
    return None



def _set_navigation_mode(target: str):
    # v2.9.68：資料同步＋資料品質中心合併為「🗂️ 資料管理」單一入口兩頁籤；
    # 舊目標名稱自動映射到對應頁籤，既有按鈕全部保留可達。
    if target in ("🤖 資料同步", "🧰 資料品質中心"):
        st.session_state["data_mgmt_tab"] = target
        target = "🗂️ 資料管理"
    st.session_state["navigation_mode"] = target

# 預設旗標讓首頁等純導覽頁也能安全共用下方既有分支。
run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
force_refresh = False

with st.sidebar:
    st.header("TQAI 台股分析平台")
    st.caption("先確認資料，再做分析；分數不等於機率。")
    # v2.9.52 功能審計：日常看盤在前、研究實驗降級在後、維護最後
    mode_options = ["🏠 市場總覽", "🎯 Anna 策略候選", "🔍 個股分析", "🏆 市場排行", "📊 籌碼分析", "📰 盤後籌碼報告", "🔁 法人連續買賣超",
                    "📡 條件篩選（自訂清單）", "🌍 總經監測", "📰 新聞監測（自選股）",
                    "🔬 事件研究", "📈 長期複利研究", "🗂️ 資料管理"]
    st.markdown("**🧭 工作區**")
    mode = st.radio("選擇工作區", mode_options, key="navigation_mode",
                    label_visibility="collapsed",
                    help="先由市場總覽查看資料狀態，再進入研究功能。")
    _sidebar_status = str(_data_health.get("status", "unknown")).upper()
    if _sidebar_status in {"STALE", "BLOCKED"}:
        st.warning(f"資料狀態：{_sidebar_status}。建議先進入資料品質中心。")
    elif _sidebar_status == "DEGRADED":
        st.info("資料狀態：DEGRADED。部分分析證據不足。")
    else:
        st.caption(f"資料狀態：{_sidebar_status}")
    st.markdown("---")
    
    if mode == "🔍 個股分析":
        try:
            import engines.ui_presets as _uip_mod
            if getattr(_uip_mod, "LOGIC_VERSION", 0) < 68:
                import importlib as _il_uip
                _il_uip.reload(_uip_mod)
            _recent = _uip_mod.dedupe_recent(st.session_state.get("recent_stocks"))
            st.session_state["recent_stocks"] = _recent
        except Exception:
            _recent = st.session_state.get("recent_stocks") or []
        if _recent:
            st.caption("🕘 最近查詢（快速切換）")
            # v2.9.65：側欄寬度有限，4 欄 chips 標籤被截斷無法辨識；
            # 改 2 欄、代號與名稱分行顯示。
            for _i, _r in enumerate(_recent[:4]):
                if _i % 2 == 0:
                    _rcols = st.columns(2)
                if _rcols[_i % 2].button(
                        f"{_r['code']}\n{display_text(_r.get('name'), missing='')}".strip(),
                        key=f"recent_{_r['code']}", width="stretch"):
                    st.session_state["stock_search_input"] = _r["code"]
        # v2.9.66：快速按鈕排除已在最近查詢者，避免 2330 重複出現兩排。
        _recent_codes = {str(_r.get("code")) for _r in _recent}
        _quick_list = [(_c, _n) for _c, _n in [("2330", "台積電"), ("2317", "鴻海"),
                                                ("2454", "聯發科"), ("0050", "台灣50")]
                       if _c not in _recent_codes]
        for _i, (_code, _nm) in enumerate(_quick_list):
            if _i % 2 == 0:
                _quick = st.columns(2)
            if _quick[_i % 2].button(f"{_code}\n{_nm}", key=f"quick_{_code}",
                                     width="stretch"):
                st.session_state["stock_search_input"] = _code
        search_input = st.text_input(
            "輸入股票代碼或中文名稱 (例: 2330 或 台積電)", value="2330",
            key="stock_search_input"
        )

        # ⚠️ 新增：中文名稱搜尋解析（見上方 _resolve_stock_search 說明）。
        # 這裡在每次腳本重跑時都重新解析（Streamlit 的標準模式），不需要
        # 額外的 session_state 狀態機，行為簡單且不會有過期快取的問題。
        ticker, name_candidates, resolve_error = _resolve_stock_search(search_input)

        if name_candidates:
            option_labels = [
                f"[{c['code']}] {c['name']}" + (f"（{c['market']}）" if c.get('market') else "")
                for c in name_candidates
            ]
            chosen_label = st.selectbox(
                f"🔎「{search_input.strip()}」找到 {len(name_candidates)} 筆符合的股票，請選擇：",
                option_labels,
            )
            ticker = name_candidates[option_labels.index(chosen_label)]["code"]
        elif resolve_error:
            st.warning(resolve_error)
        elif ticker and not str(search_input).strip().isdigit():
            # 純數字輸入不需要提示（使用者本來就是打代碼），但用中文名稱
            # 解析出唯一結果時，顯示解析結果讓使用者確認打的是對的股票。
            resolved_name = NameEngine.get_name(ticker)
            st.caption(f"🔎 已將「{search_input.strip()}」解析為 [{ticker}] {resolved_name}")

        if ticker:
            import engines.ui_presets as _uip2
            if getattr(_uip2, "LOGIC_VERSION", 0) < 68:
                import importlib as _il_uip2
                _il_uip2.reload(_uip2)
            _push_recent = _uip2.push_recent
            st.session_state["recent_stocks"] = _push_recent(
                st.session_state.get("recent_stocks"), ticker,
                NameEngine.get_name(ticker) or "")
        run_btn = st.button(
            "🚀 啟動 多因子綜合分析", width="stretch", type="primary",
            disabled=(not ticker),
        )
        use_cache = st.checkbox("🗄️ 使用資料庫快取 (建議開啟)", value=True)
        force_refresh = st.button("🔄 強制重新抓取最新資料", width="stretch", disabled=(not ticker))
        scan_btn = False
        rank_btn = False
        chip_flow_btn = False
        macro_btn = False
        news_center_btn = False
        research_btn = False
    elif mode == "📡 條件篩選（自訂清單）":
        st.caption(f"條件篩選（自訂清單）（非全市場）：留空使用預設觀察名單 {len(ScannerEngine.DEFAULT_WATCHLIST)} 檔，也可以自行輸入想篩選的股票代碼。")
        custom_list = st.text_area(
            "自訂股票清單（逗號分隔，可混用代碼與中文名稱，留空則使用預設清單）",
            value="", placeholder="例如：2330,鴻海,00631L"
        )
        top_n = st.slider("顯示前 N 名", min_value=5, max_value=30, value=10)
        use_cache_scan = st.checkbox("🗄️ 使用資料庫快取 (建議開啟)", value=True, key="scan_cache")
        scan_btn = st.button("📡 啟動條件篩選（自訂清單）", width="stretch", type="primary")
        run_btn = False
        force_refresh = False
        rank_btn = False
        chip_flow_btn = False
        macro_btn = False
        news_center_btn = False
        research_btn = False
    elif mode == "🏆 市場排行":
        st.caption("抓取當日（或最近交易日）全市場三大法人買賣超排行，僅涵蓋上市股票。")
        rank_top_n = st.slider("每類別顯示前 N 名", min_value=5, max_value=50, value=20, key="rank_top_n")
        rank_btn = st.button("🏆 抓取最新排行", width="stretch", type="primary")
        run_btn = False
        scan_btn = False
        force_refresh = False
        chip_flow_btn = False
        macro_btn = False
        news_center_btn = False
        research_btn = False
    elif mode == "📊 籌碼分析":
        st.caption(
            "📊 籌碼分析：逐日抓取全市場三大法人買賣超與融資融券餘額，"
            "累積成時間序列，計算「連續買賣天數」（不是單日數字），"
            "並依連續天數排序做成多張 Top N 排行。"
        )
        st.caption(
            "借券（證券借貸）餘額連續增減已納入（TWSE TWT72U 官方資料）；"
            "抓不到時標示缺項，不用假資料填充。"
        )
        st.caption(
            "⚠️ 籌碼評分（實驗） 是主觀指定、未經回測驗證的複合分數（is_validated=False），"
            "排行只是把同一個分數排序顯示，不代表已驗證有效，僅供參考。"
        )
        cf_lookback = st.slider("回溯天數", min_value=10, max_value=60, value=30, key="cf_lookback")
        cf_top_n = st.slider("每項排行顯示前 N 名", min_value=5, max_value=50, value=20, key="cf_top_n")
        cf_use_cache = st.checkbox("🗄️ 使用資料庫快取（同日內建議開啟，避免重複逐日抓取）",
                                    value=True, key="cf_use_cache")
        chip_flow_btn = st.button("📊 計算全市場籌碼連續動能", width="stretch", type="primary")
        run_btn = False
        scan_btn = False
        rank_btn = False
        force_refresh = False
        macro_btn = False
        news_center_btn = False
        research_btn = False
    elif mode == "🌍 總經監測":
        st.caption(
            "🌍 總經監測：抓取美元指數／美元台幣／VIX／黃金／原油／美國十年期公債殖利率／"
            "那斯達克／標普500／費半(SOX)／台灣加權指數，作為判斷大盤環境的背景參考。"
        )
        st.caption("⚠️ 這裡的訊號是常見經驗法則的方向性參考，不是嚴謹統計檢定，也不會用來計算任何個股的 趨勢強度指數。")
        macro_btn = st.button("🌍 抓取最新總經數據", width="stretch", type="primary")
        run_btn = False
        scan_btn = False
        rank_btn = False
        force_refresh = False
        news_center_btn = False
        research_btn = False
    elif mode == "📰 新聞監測（自選股）":
        st.caption(
            "📰 新聞監測（自選股）：彙總你在「交易日誌」功能裡標記過狀態的自選股"
            "（讀取既有的持股狀態紀錄），逐檔查新聞篇數與情緒，做成每日摘要。"
        )
        st.caption("⚠️ 只彙總你自己的自選股清單，不是大盤或美股/Fed等國際總經新聞，範圍界定見 NewsEngine 說明。")
        news_center_btn = st.button("📰 更新自選股新聞總覽", width="stretch", type="primary")
        run_btn = False
        scan_btn = False
        rank_btn = False
        macro_btn = False
        force_refresh = False
        research_btn = False
    elif mode == "🔬 事件研究":
        st.caption(
            "🔬 事件研究（Research Lab）：對現有 BreakoutEngine 的箱型突破訊號"
            "做歷史事件盤點（Phase A Event Inventory）——只統計「發生過幾次、分布在哪、"
            "有量/無量確認各占多少」，不計算報酬率、不做回測，也不會影響 趨勢強度指數 或任何"
            "既有的個股分析/決策邏輯。"
        )
        st.caption(
            "⚠️ 全市場篩選（約1000~1700檔）保守估計要數十分鐘以上（純程式運算成本，"
            "非網路延遲），建議先用「觀察名單」跑過一次確認邏輯與資料格式正常，"
            "再考慮全市場。中途可以關閉分頁，之後勾選「續跑」從上次進度接著跑。"
        )
        ei_universe_label = st.radio(
            "篩選範圍", ["觀察名單（快，建議先跑）", "全市場（慢，需先建立代碼目錄）"],
            key="ei_universe",
        )
        ei_limit = st.number_input(
            "限制處理檔數（0 = 不限制，測試用）", min_value=0, value=0, step=5, key="ei_limit",
        )
        ei_resume = st.checkbox(
            "續跑（讀取上次進度的 checkpoint，中斷後不用整批重跑）", value=True, key="ei_resume",
        )
        ei_sleep = st.slider(
            "每檔股票間隔秒數（避免短時間內對 yfinance/TWSE 打太快）",
            min_value=0.0, max_value=2.0, value=0.3, step=0.1, key="ei_sleep",
        )
        research_btn = st.button("🔬 開始事件盤點 (Phase A)", width="stretch", type="primary")
        run_btn = False
        scan_btn = False
        rank_btn = False
        macro_btn = False
        news_center_btn = False
    elif mode == "🎯 Anna 策略候選":
        st.caption("Anna 從台股挑選短線／隔日沖／波段／長線候選，附理由、參考進場區間、參考停損、目標與失效條件。")
        run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
        force_refresh = False

    elif mode == "📰 盤後籌碼報告":
        st.caption("官方盤後籌碼：指數/櫃買、法人期現貨上市上櫃分列、"
                   "大額交易人、散戶指標、PC ratio、VIX；缺項標示不編造。")
        run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
        force_refresh = False
    elif mode == "🔁 法人連續買賣超":
        st.caption("官方法人明細連買/連續賣超天數（上市+上櫃、排除 ETF），"
                   "含外資投信外資投信同向買超；狀態描述非買賣建議。")
        run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
        force_refresh = False
    elif mode == "📈 長期複利研究":
        st.caption("以財務事實、估值情境與明確風險假設研究長期成長企業。")
        st.info("先填已核對的財報數據，再閱讀熊／基準／牛情境；研究分數不是百倍機率。")
        run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
        force_refresh = False
    elif mode == "🗂️ 資料管理":
        st.caption("資料同步與資料品質中心合併入口：頁面內切換兩頁籤，功能全部保留。外部同步只會在使用者按下按鈕後執行；未知值不會被推測填補。")
        run_btn = scan_btn = rank_btn = chip_flow_btn = macro_btn = news_center_btn = research_btn = False
        force_refresh = False
    
    st.markdown("---")
    try:
        db_stats = DatabaseEngine.get_db_stats()
        st.caption(f"📦 快取股票數: {db_stats['cached_tickers']} 檔 ／ {db_stats['total_rows']} 筆K線")
        _au = st.session_state.get("auto_update_decision") or {}
        if _au:
            st.caption(f"🔄 自動更新：最新日K {display_text(_au.get('latest_data_date'), missing='未知')}"
                       f"（應有收盤日 {display_text(_au.get('expected_date'), missing='未知')}；盤中當日為估計K、"
                       "收盤後才算應有）｜下次預期 "
                       f"{str(_au.get('next_expected_update') or '')[:16].replace('T', ' ')} 後開啟時")
    except Exception:
        st.caption("📦 資料庫尚未初始化（首次查詢後會自動建立）")
    
    st.markdown("---")
    st.caption(f"版本：TQAI Pro Enterprise {APP_VERSION}")
    st.caption("研究流程：資料 → 證據 → 決策 → 驗證")

# 🎯 Anna 策略候選（v2.9.52）：Anna 策略候選（短線/隔日沖/波段/長線）
if mode == "🎯 Anna 策略候選":
    from engines.operation_desk import HORIZONS, RISK_RULES, attach_intraday_prices, select_picks
    st.markdown("### 🎯 Anna 策略候選")
    st.caption("策略候選清單（Anna 依公開資料與量化條件篩選）")
    st.caption("Anna 從台股挑選短線／隔日沖／波段／長線候選，附理由、參考進場區間、參考停損、目標與失效條件。"
               "狀態描述、非買賣建議、無獲利保證；情境機率為判斷式估計、未經校準；最終交易由你本人執行，不自動下單。")
    try:
        import importlib as _il2
        import engines.trend_signals as _ts2
        _il2.reload(_ts2)
        @st.cache_data(ttl=600, show_spinner=False)
        def _desk_scan():
            return _ts2.scan_cached_strength()
        _scan = _desk_scan()
    except Exception as _e:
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
        _dc2.button("前往資料同步 →", key="desk_goto_sync",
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
            _picks = attach_intraday_prices(_picks, _intra)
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
                           "盤中價/價格": pk["price"], "漲跌%": pk.get("change_pct"),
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
                   "短線/隔日沖量能與近漲停不追、波段乖離季線≤25%、長線不破季線；"
                   "機率為公式估計未校準。")
        if _excluded:
            # v2.9.63：同一檔可能在多週期被排除，計數以不重複檔數為準
            _excl_unique = len({e.get("code") for e in _excluded})
            with st.expander(f"被過濾排除的候選（{_excl_unique} 檔、{len(_excluded)} 筆週期紀錄，含原因）"):
                st.dataframe(_df_display(_excluded), width="stretch", hide_index=True)
        st.markdown("#### 風險控制規則")
        for _r in RISK_RULES:
            st.markdown(f"- {_r}")
        _render_wantgoo_links(keys={"ranking", "major_rank", "foreign_rank", "industry"})


# 📰 盤後籌碼報告（v2.9.58）：官方資料卡片 + 歷史累積
if mode == "📰 盤後籌碼報告":
    from engines.chip_report import latest_chip_report, load_chip_history, save_chip_history
    st.markdown("### 📰 盤後籌碼報告")
    st.caption("TWSE/TAIFEX 官方公開資料計算，紅漲綠跌；查不到的項目標示缺項，不編造。"
               "狀態描述，非買賣建議。")
    @st.cache_data(ttl=1800, show_spinner="抓取官方盤後籌碼…")
    def _chip_report_cached():
        return latest_chip_report()
    if st.button("🔄 更新籌碼報告", key="chip_report_refresh"):
        _chip_report_cached.clear()
    _rep = _chip_report_cached()
    st.caption(f"資料日期：{_rep.get('date') or '缺項'}｜來源：{_rep.get('sources') or '缺項'}")
    def _card(label, value, pct=None):
        color = "#FF6B6B" if (pct or 0) > 0 else "#2DD4BF" if (pct or 0) < 0 else "inherit"
        sub = f"<div style='color:{color}'>{pct:+.2f}%</div>" if pct is not None else ""
        return (f"<div style='border:1px solid #22314d;border-radius:12px;padding:12px'>"
                f"<div style='opacity:.7;font-size:.85em'>{label}</div>"
                f"<div style='font-size:1.35em;font-weight:700'>{value}</div>{sub}</div>")
    _idx = _rep.get("indices") or {}
    _cols = st.columns(5)
    for _c, (_k, _lab) in zip(_cols, [("taiex", "加權"), ("otc", "櫃買"),
                                      ("electronics", "電子"), ("financial", "金融")]):
        _v = _idx.get(_k)
        _c.markdown(_card(_lab, f"{_v['close']:,.2f}" if _v else "缺項",
                          _v["pct"] if _v else None), unsafe_allow_html=True)
    _fut = _rep.get("futures") or {}
    _cols[4].markdown(_card("台指期 / 期現價差",
                            f"{_fut.get('close','缺項')} / {_fut.get('basis','缺項')}",
                            _fut.get("pct")), unsafe_allow_html=True)
    _cash, _ifut = _rep.get("inst_cash") or {}, _rep.get("inst_futures") or {}
    _cash_otc = _rep.get("inst_cash_otc") or {}
    _cash_all = _rep.get("inst_cash_combined") or {}
    st.markdown("#### 三大法人期現貨（現貨上市/上櫃分列）")
    def _yi(v):
        return v if v is not None else "缺項"
    st.dataframe(_df_display([{"法人": n, "上市現貨(億)": _yi(_cash.get(k)),
                   "上櫃現貨(億)": _yi(_cash_otc.get(k)),
                   "上市+上櫃(億)": _yi(_cash_all.get(k)),
                   "期貨淨部位(口)": _yi(_ifut.get(k))}
                  for k, n in [("foreign", "外資"), ("trust", "投信"), ("dealer", "自營商")]]),
                 width="stretch", hide_index=True)
    def _yi_txt(v):
        return f"{v:+,.2f} 億" if v is not None else "缺項"
    st.caption(f"合計現貨：上市 {_yi_txt(_cash.get('total'))}｜上櫃 {_yi_txt(_cash_otc.get('total'))}"
               f"｜上市+上櫃 {_yi_txt(_cash_all.get('total'))}｜成交金額："
               f"{_rep.get('turnover_yi'):,.2f} 億（{_rep.get('turnover_note', '上市')}）"
               if _rep.get('turnover_yi') is not None else
               f"｜上市+上櫃 {_yi_txt(_cash_all.get('total'))}｜成交金額：缺項")
    st.caption("期貨淨部位口徑：TAIFEX 三大法人臺股期貨（TXF）未平倉多空淨額（口）；"
               "投信淨多單與外資淨空單量級接近屬官方統計原值，非欄位誤植。")
    st.caption("口徑：" + str(_rep.get("inst_cash_caliber") or
               "上市=TWSE BFI82U、上櫃=TPEx 彙總、合計=上市+上櫃；官方可能事後修正。"))
    _ret = _rep.get("retail") or {}
    _cols = st.columns(4)
    for _c, _lab, _val in zip(_cols, ["小台散戶指標", "微台散戶指標", "PC ratio（未平倉）", "VIX"],
                              [_ret.get("mtx"), _ret.get("tmf"), _rep.get("pc_ratio"),
                               _rep.get("vix")]):
        _suffix = "" if _lab == "VIX" else "%"  # PC ratio 此值為未平倉比，非成交量比
        _c.markdown(_card(_lab, f"{_val}{_suffix}" if _val is not None else "缺項"),
                    unsafe_allow_html=True)
    st.caption(f"PC ratio 口徑：{_rep.get('pc_ratio_caliber', 'TXO 所有月份 Put/Call 未平倉比')}")
    _lt = _rep.get("large_traders") or {}
    st.markdown("#### 大額交易人（台指期，所有月份合計）")
    if _lt:
        _lc = st.columns(2)
        _lc[0].markdown(_card("前五大淨部位(口)", f"{_lt.get('top5_net'):,}"
                              if _lt.get("top5_net") is not None else "缺項"),
                        unsafe_allow_html=True)
        _lc[1].markdown(_card("前十大淨部位(口)", f"{_lt.get('top10_net'):,}"
                              if _lt.get("top10_net") is not None else "缺項"),
                        unsafe_allow_html=True)
        if _lt.get("scope"):
            st.caption(str(_lt["scope"]))
    else:
        st.info("大額交易人缺項（官方資料未取得）。")
    st.markdown("#### 類股資金占比")
    if _rep.get("sectors"):
        st.dataframe(_df_display(_rep["sectors"]), width="stretch", hide_index=True)
    else:
        st.info("類股占比缺項（官方資料未取得）。")
    if _rep.get("missing"):
        _reasons = _rep.get("missing_reasons") or {}
        st.warning("缺項（不編造）：" + "、".join(
            f"{m}（{_reasons[m]}）" if _reasons.get(m) else m
            for m in _rep["missing"]))
    try:
        save_chip_history(_rep)
        _hist = load_chip_history()
        if len(_hist) >= 2:
            st.markdown("#### 歷史趨勢（累積中）")
            st.line_chart({"外資期貨淨部位": [(h.get("inst_futures") or {}).get("foreign") for h in _hist],
                           "小台散戶%": [(h.get("retail") or {}).get("mtx") for h in _hist],
                           "PC ratio": [h.get("pc_ratio") for h in _hist]})
        st.caption(f"已累積 {len(_hist)} 個交易日歷史。")
    except Exception as _e:
        st.caption(f"歷史累積暫無法寫入：{_e}")

# 🔁 法人連續買賣超（v2.9.58）
if mode == "🔁 法人連續買賣超":
    # v2.9.58：雲端熱重載可能快取舊版 streak_stats（缺 filter_streak_rows）造成 ImportError，強制 reload
    import importlib as _il_streak
    import engines.institutional as _inst_mod
    _il_streak.reload(_inst_mod)
    import engines.streak_core as _streak_core_mod
    if getattr(_streak_core_mod, "LOGIC_VERSION", 0) < 70:
        _il_streak.reload(_streak_core_mod)
    import engines.streak_stats as _streak_mod
    _il_streak.reload(_streak_mod)
    ACTORS, filter_streak_rows = _streak_mod.ACTORS, _streak_mod.filter_streak_rows
    SORT_KEYS, sort_streak_rows = _streak_mod.SORT_KEYS, _streak_mod.sort_streak_rows
    BACKFILL_DAYS = _streak_mod.BACKFILL_DAYS
    streak_summary, sync_streak_history = _streak_mod.streak_summary, _streak_mod.sync_streak_history
    st.markdown("### 🔁 法人連續買賣超")
    st.caption("上市 T86＋上櫃官方明細，排除 ETF；連買/連續賣超天數與累計張數，"
               "狀態描述，非買賣建議。")
    _actor_label = st.radio("法人別", list(ACTORS.values()), horizontal=True, key="streak_actor")
    _actor = [k for k, v in ACTORS.items() if v == _actor_label][0]
    def _streak_sync_with_progress(_label):
        _bar = st.progress(0.0, text=_label)
        def _prog(_done, _total, _cursor):
            _bar.progress(min(1.0, _done / max(1, _total)),
                          text=f"{_label}：已確認 {_done}/{_total} 個交易日（回溯至 {_cursor}）")
        _res = sync_streak_history(days=BACKFILL_DAYS, progress=_prog)
        _bar.progress(1.0, text="回補完成")
        return _res
    if st.button(f"🔄 回補/更新法人連續買賣超歷史（上限 {BACKFILL_DAYS} 交易日，首次約 5 分鐘）",
                 key="streak_sync"):
        _sync = _streak_sync_with_progress("回補官方法人明細")
        st.success(f"已存 {_sync['stored_days']} 個交易日，最新 {_sync['latest_date']}"
                   f"；缺口：{_sync['missing'] or '無'}")
    _sum = streak_summary(_actor)
    # v2.9.62：累積未滿 BACKFILL_DAYS 也自動補齊（舊版只有完全無資料才
    # 自動回補，雲端停在 15 日永遠不補滿 40 日，長連買被截斷）。
    if ((_sum.get("stored_days") or 0) < BACKFILL_DAYS
            and not st.session_state.get("streak_auto_sync_done")
            and not os.environ.get("PYTEST_CURRENT_TEST")
            and os.environ.get("TQAI_DISABLE_STREAK_AUTO_SYNC") != "1"):
        st.session_state["streak_auto_sync_done"] = True
        st.info(f"目前累積 {_sum.get('stored_days') or 0}/{BACKFILL_DAYS} 個交易日，"
                "自動回補中（首次約 5 分鐘，已存日期不重抓）…")
        _sync = _streak_sync_with_progress("自動回補法人連續買賣超歷史")
        st.success(f"自動回補完成：已存 {_sync['stored_days']} 個交易日，"
                   f"最新 {_sync['latest_date']}；缺口：{_sync['missing'] or '無'}")
        _sum = streak_summary(_actor)
    if not _sum.get("latest_date"):
        st.info("尚無歷史資料，按上方按鈕回補官方法人明細後顯示。")
    else:
        _cc = _sum.get("counts") or {}
        st.caption(f"資料日期：{_sum['latest_date']}｜累積 {_sum['stored_days']}/{BACKFILL_DAYS} 個交易日"
                   f"｜追蹤普通股 {_sum.get('universe')} 檔（上市/上櫃，排除 ETF/權證）"
                   f"＝連續買超 {_cc.get('buy_total', '—')}＋連續賣超 {_cc.get('sell_total', '—')}"
                   f"＋零方向 {_cc.get('zero_total', '—')}")
        if (_sum.get("stored_days") or 0) < BACKFILL_DAYS:
            st.warning(f"歷史尚未補滿 {BACKFILL_DAYS} 日（目前 {_sum['stored_days']} 日），"
                       "連買/連續賣超天數以現有視窗計算、長天數可能被截斷；"
                       "按上方回補按鈕或重新開啟本頁自動補齊（約 5 分鐘）。")
        _c = _sum["counts"]
        st.markdown(f"連續買超 ≥3/≥5/≥10 日：{_c['buy>=3']} / {_c['buy>=5']} / {_c['buy>=10']} 檔｜"
                    f"連續賣超 ≥3/≥5/≥10 日：{_c['sell>=3']} / {_c['sell>=5']} / {_c['sell>=10']} 檔")
        _cov = _sum.get("close_coverage") or {}
        st.caption(f"5 日累計張數為近 5 個交易日法人買賣超加總；"
                   f"{_sum.get('estimate_caliber', '估計金額（以最新收盤估算）')}（萬元）"
                   f"＝5 日累計張數×最新收盤÷10，非實際成交金額。"
                   f"最新收盤覆蓋 {_cov.get('with_close', '—')}/{_cov.get('total', '—')} 檔"
                   f"（{_sum.get('close_coverage_pct', '—')}%；來源 {_sum.get('close_sources') or '—'}"
                   f"；來源日期 {_sum.get('close_source_dates') or '—'}），"
                   "缺收盤標示缺項與原因；收盤日期可能早於法人資料日期，見清單欄位。"
                   + (f"缺項來源：{_sum.get('close_missing_reasons')}" if _sum.get('close_missing_reasons') else ""))
        _fc1, _fc2, _fc3 = st.columns(3)
        _fmode = _fc1.radio("天數篩選", ["全部", "至少", "剛好"], horizontal=True,
                            key="streak_filter_mode")
        _fdays = _fc2.slider("天數", 1, BACKFILL_DAYS, 5, key="streak_filter_days",
                             disabled=(_fmode == "全部"))
        _sort_label = _fc3.selectbox("清單排序", list(SORT_KEYS.values()),
                                     key="streak_sort_by")
        _sort_by = [k for k, v in SORT_KEYS.items() if v == _sort_label][0]
        # v2.9.59：以全體名單篩選計數（與總覽一致），清單僅顯示前 20 名
        _streak_ph = _stale_guard("streak_signature", (_actor, _fmode, _fdays),
                                  f"法人別 {_actor_label}、天數篩選 {_fmode} {_fdays} 日")
        _buy_all = filter_streak_rows(_sum.get("buy_all") or _sum["buy_top"], _fmode, _fdays)
        _sell_all = filter_streak_rows(_sum.get("sell_all") or _sum["sell_top"], _fmode, _fdays)
        _buy_rows = sort_streak_rows(_buy_all, _sort_by, "buy")[:20]
        _sell_rows = sort_streak_rows(_sell_all, _sort_by, "sell")[:20]
        _nd_streak = _notice_disposal_data()
        def _streak_display(_rows):
            from engines.notice_disposal import badge_for as _badge
            return [{"代號": _r.get("code"), "名稱": _r.get("name"),
                     "注意/處置": _badge(_r.get("code"), _nd_streak),
                     "方向": _r.get("direction") or "—",
                     "連續天數": _r.get("streak"),
                     "連續累計張數": _r.get("cum_lots"),
                     "當日張數": _r.get("today_lots"),
                     "5日累計張數": _r.get("cum5_lots"),
                     "5日實際天數": _r.get("cum5_days"),
                     "最新收盤": _r.get("latest_close") if _r.get("latest_close") else "缺項",
                     "估計金額（以最新收盤估算，萬元）":
                         _r.get("est_amount_5d_wan")
                         if _r.get("est_amount_5d_wan") is not None else "缺項",
                     "收盤日期": _r.get("close_date") or "缺項",
                     "收盤來源": _r.get("close_source") or (_r.get("close_missing_reason") or "缺項")} for _r in _rows]
        _label = "全部" if _fmode == "全部" else f"{_fmode} {_fdays} 日"
        st.caption(f"篩選：{_label}｜全體符合連續買超 {len(_buy_all)} 檔、連續賣超 {len(_sell_all)} 檔"
                   "（清單顯示前 20 名）")
        _l, _r = st.columns(2)
        with _l:
            st.markdown("#### 連續買超 Top")
            st.dataframe(_df_display(_streak_display(_buy_rows) or [{"說明": "無符合天數名單"}]),
                         width="stretch", hide_index=True)
        with _r:
            st.markdown("#### 連續賣超 Top")
            st.dataframe(_df_display(_streak_display(_sell_rows) or [{"說明": "無符合天數名單"}]),
                         width="stretch", hide_index=True)
        st.caption(_notice_disposal_caption(_nd_streak))
        st.markdown("#### 外資＋投信同向連續買超 ≥3 日（外資投信同向買超）")
        st.caption("排序：一致性程度＝min(外資天數, 投信天數) 由大到小，其次合計天數。")
        st.dataframe(_df_display(_sum["same_direction"] or [{"說明": "目前無符合名單"}]),
                     width="stretch", hide_index=True)
        _stale_done(_streak_ph, f"法人別 {_actor_label}、天數篩選 {_fmode} {_fdays} 日")

# ==========================================
# 🏠 市場總覽：首次進入即提供清楚的工作流程與捷徑
# ==========================================
if mode == "🏠 市場總覽":
    st.markdown("""<section class="tqai-page-hero">
      <div class="tqai-eyebrow">WELCOME TO TQAI PRO</div><h1>量化決策工作台</h1>
      <p>用一致的工作流程完成個股研究、全市場篩選、籌碼觀察與長期成長企業研究。每個分數都需要資料支持，每個交易想法都需要風險與反證。</p>
      <div class="tqai-hero-steps"><span>1 先檢查資料</span><span>2 研究候選標的</span><span>3 查看反證與風險</span><span>4 保存研究證據</span></div>
    </section>""", unsafe_allow_html=True)
    # v2.9.62：快取計數單一來源 get_db_stats（與側欄/自動更新一致）；
    # 健康檢查只提供狀態與提醒，不再各自計數（曾出現 BLOCKED 0 筆與
    # 快取 298 檔並存的矛盾數字）。
    _home_db, _home_latest_raw, _ = _auto_update_snapshot()
    # v2.9.70：最新日K與應有收盤日分開顯示；盤中當日K是估計值，
    # 不得與已收盤日期混為一欄（舊版只有「資料最新日期」一欄）。
    _home_date = latest_date_display(_home_latest_raw, _expected_close_date_str())
    _home_latest = _home_date["latest"]
    try:
        _home_status = _data_health.get("status", "unknown")
    except Exception:
        _home_status = "unknown"
    try:
        _home_tickers = int(float(_home_db.get("cached_tickers") or 0))
    except (TypeError, ValueError):
        _home_tickers = 0
    if _home_tickers > 0 and str(_home_status).lower() == "blocked":
        _home_status = "degraded"  # 有快取資料時不顯示 BLOCKED 0 筆式矛盾
    # v2.9.63：待處理=品質提醒同一計數（warning/error 去重後訊息數），
    # 不再用原始 issues 數（曾 3 vs 提醒 2 不一致）。
    _home_issue_count = len(_data_health_messages)
    hm1, hm2, hm3, hm4, hm5, hm6 = st.columns(6)
    hm1.metric("資料品質", display_value(str(_home_status).upper(), missing="未知"))
    hm2.metric("快取股票（不含指數）", display_count(_home_db.get("cached_tickers"), suffix=" 檔"),
               help="單一來源 get_db_stats：COUNT DISTINCT ticker 且不含 ^ 指數／代理代碼。品質中心「代碼數（含指數）」定義不同、數字較大，非矛盾。")
    hm3.metric("行情筆數", display_count(_home_db.get("total_rows")))
    hm4.metric(f"最新日K日期（{_home_date['label']}）", _home_date["latest"],
               help="本機 stock_prices 最新日期。盤中當日K為估計值、收盤後定版；與右欄應有收盤日比較才知是否達標。")
    hm5.metric("應有收盤日", _home_date["expected"],
               help="最近一個已收盤交易日（工作日 13:30 後含當日，假日曆跳過休市日）。")
    hm6.metric("待處理項目（品質提醒）", f"{_home_issue_count:,}")
    st.caption(_home_date["caption"] + "。這些是資料狀態指標，不是策略績效。行情日期、名錄覆蓋和研究證據必須分開檢查。")
    if _home_status in {"blocked", "stale"}:
        st.error("建議下一步：先修復資料，再做近期交易判斷。舊行情只能用於明確標記日期的歷史研究。")
        st.button("前往資料品質中心 →", key="home_fix_data_priority", type="primary",
                  on_click=_set_navigation_mode, args=("🧰 資料品質中心",), use_container_width=True)
    elif _home_status == "degraded":
        st.warning("建議下一步：先查看未完成的資料源與研究警示，再決定哪些分析可用。")
        st.button("查看資料與來源狀態 →", key="home_review_data_priority",
                  on_click=_set_navigation_mode, args=("🧰 資料品質中心",), use_container_width=True)
    elif _home_status == "ok":
        st.success("資料健康檢查未發現目前已知的重大問題；這仍不代表交易訊號已具備獲利優勢。")
    else:
        st.warning("目前無法確認資料狀態。請前往資料品質中心重新診斷，暫勿將未驗證資料用於近期交易決策。")
    st.markdown("### 市場重點")
    _focus = st.columns(3)
    _focus[0].markdown(f'<div class="tqai-home-card"><h3>📈 資料狀態</h3><p>品質 {display_value(str(_home_status).upper(), missing="未知")}｜快取（不含指數）{display_count(_home_db.get("cached_tickers"))} 檔｜最新日K {_home_latest}（{_home_date["label"]}）｜應有收盤日 {_home_date["expected"]}。先確認資料可信再看訊號。</p></div>', unsafe_allow_html=True)
    _focus[1].markdown(f'<div class="tqai-home-card"><h3>⭐ 候選流程</h3><p>排行交集挑候選（快取 {_home_tickers:,} 檔），再進個股分析看 多子圖技術分析 與法人複核。</p></div>', unsafe_allow_html=True)
    _focus[2].markdown(f'<div class="tqai-home-card"><h3>⚠️ 待處理異常</h3><p>目前 {_home_issue_count:,} 項資料提醒；異常先修再看訊號，詳見資料品質中心。</p></div>', unsafe_allow_html=True)
    _render_intraday()
    _render_wantgoo_links()
    st.markdown("### 📰 自選股新聞")
    st.caption("彙總交易日誌標記過的自選股新聞篇數與情緒（規則式情緒、非大盤新聞）；完整明細在新聞監測。")
    st.button("開啟新聞監測（自選股） →", key="home_news_center", use_container_width=True,
              on_click=_set_navigation_mode, args=("📰 新聞監測（自選股）",))
    st.markdown("### 功能導覽")
    hcols = st.columns(3)
    home_cards = [
        ("🔍 個股分析", "多子圖技術分析、法人子圖、轉強/轉弱標記（B/S）、技術條件清單。", "🔍 個股分析"),
        ("🏆 市場排行", "趨勢條件交集、產業地圖、法人排行，先看全市場強弱。", "🏆 市場排行"),
        ("📊 籌碼分析", "籌碼日報、大戶持股、融資融券與借券連續增減；法人法人連續買賣超請看法人連續買賣超。", "📊 籌碼分析"),
        ("📡 條件篩選（自訂清單）", f"自訂清單條件篩選（預設 {len(ScannerEngine.DEFAULT_WATCHLIST)} 檔，非全市場），結果需個股複核。", "📡 條件篩選（自訂清單）"),
        ("🌍 總經監測", "總經與市場環境輔助資訊。", "🌍 總經監測"),
        ("📰 新聞監測（自選股）", "追蹤股新聞彙整。", "📰 新聞監測（自選股）"),
        ("🔬 事件研究", "研究工具，結果需樣本外驗證。", "🔬 事件研究"),
        ("📈 長期複利研究", "長期成長研究框架，非選股訊號。", "📈 長期複利研究"),
        ("🗂️ 資料管理", "資料同步（行情、名錄與集保持股）與資料品質中心，單一入口兩頁籤。", "🗂️ 資料管理"),
    ]
    for i, (title, body, target) in enumerate(home_cards):
        with hcols[i % 3]:
            st.markdown(f'<div class="tqai-home-card"><h3>{title}</h3><p>{body}</p></div>', unsafe_allow_html=True)
            st.button("開啟工作區 →", key=f"home_nav_{i}", use_container_width=True,
                      on_click=_set_navigation_mode, args=(target,))
    st.markdown("### 建議檢視順序")
    st.markdown("""1. **先看資料品質**：行情日期、股票名錄、資料覆蓋與財報期別。
2. **再研究個股或篩選候選**：初步排名不能直接當成買進結論。
3. **閱讀風險、反證與估值情境**：包含股數稀釋、流動性、成交成本與模型假設。
4. **保存決策／研究快照**：每次更新保留當時資料期別，後續才可比較原始假設與結果。""")
    if _data_health.get("status") in {"blocked", "stale"}:
        st.warning("目前資料品質尚未達當前交易使用門檻。建議先更新行情與股票名錄，再分析近期機會。")

if mode == "📈 長期複利研究":
    render_bagger_lab(st)

# v2.9.68 資料管理：資料同步＋資料品質中心單一入口，總覽卡＋兩頁籤
_data_mgmt_tab = None
if mode == "🗂️ 資料管理":
    st.markdown("""<section class="tqai-page-hero">
      <div class="tqai-eyebrow">DATA MANAGEMENT · v2.9.70</div><h1>資料管理</h1>
      <p>資料同步與資料品質中心合併為單一入口：先看總覽，再切換頁籤執行同步、診斷與修復。全部原功能保留可達。</p>
      <div class="tqai-hero-steps"><span>1 看總覽</span><span>2 同步官方來源</span><span>3 診斷品質</span><span>4 修復驗收</span></div>
    </section>""", unsafe_allow_html=True)
    _dm_stats, _dm_latest, _ = _auto_update_snapshot()
    _dm_date = latest_date_display(_dm_latest, _expected_close_date_str())
    _dm_cols = st.columns(5)
    _dm_cols[0].metric("資料品質", display_value(str((_data_health or {}).get("status") or "unknown").upper(), missing="未知"))
    _dm_cols[1].metric("快取股票（不含指數）", display_count(_dm_stats.get("cached_tickers"), suffix=" 檔"),
                       help="單一來源 get_db_stats（不含 ^ 指數／代理代碼）；與首頁、側欄、自動更新同一計數。")
    _dm_cols[2].metric("行情筆數", display_count(_dm_stats.get("total_rows")))
    _dm_cols[3].metric(f"最新日K日期（{_dm_date['label']}）", _dm_date["latest"],
                       help="盤中當日K為估計值、收盤後定版。")
    _dm_cols[4].metric("應有收盤日", _dm_date["expected"],
                       help="最近一個已收盤交易日（13:30 後含當日）。")
    _data_mgmt_tab = st.radio("資料管理頁籤", ["🤖 資料同步", "🧰 資料品質中心"],
                              horizontal=True, key="data_mgmt_tab",
                              label_visibility="collapsed")

if mode == "🗂️ 資料管理" and _data_mgmt_tab == "🧰 資料品質中心":
    current_report = _data_health or {"status": "unknown", "issues": []}
    st.markdown("""<section class="tqai-page-hero">
      <div class="tqai-eyebrow">DATA HEALTH & REPAIR · v2.9.70</div><h1>資料診斷與品質中心</h1>
      <p>依照「診斷 → 同步 → 修復 → 驗收」完成資料維護。所有修復都保留來源證據；不確定的價格、ETF 身分與持股變化不會被猜測補值。</p>
      <div class="tqai-hero-steps"><span>1 診斷問題</span><span>2 同步官方來源</span><span>3 修復或隔離</span><span>4 重新驗收</span></div>
    </section>""", unsafe_allow_html=True)
    price_detail = current_report.get("prices", {}) or {}
    quality_detail = price_detail.get("ohlcv_quality", {}) or {}
    directory_detail = current_report.get("stock_directory", {}) or {}
    holder_detail = current_report.get("shareholding_history", {}) or {}
    event_detail = current_report.get("research_events", {}) or {}
    stale_tickers = int(price_detail.get("stale_ticker_count", 0) or 0)
    invalid_rows = quality_detail.get("invalid_unique_rows")

    overview_cols = st.columns(5)
    overview_cols[0].metric("整體狀態", display_value(str(current_report.get("status") or "unknown").upper(), missing="未知"))
    overview_cols[1].metric("過期代碼", f"{stale_tickers:,}")
    overview_cols[2].metric("無效 OHLCV 列", display_count(invalid_rows, missing="未知"))
    overview_cols[3].metric("名錄筆數（列）", display_count(directory_detail.get("rows")),
                            help="stock_directory 列數（COUNT *）；資料同步頁「名錄代碼」為 DISTINCT code，定義不同。")
    overview_cols[4].metric("事件 ETF 未驗證", display_count(event_detail.get("etf_unknown_rows"), missing="未知"))

    st.markdown("<div class='tqai-step-note'><b>安全順序：</b>先查看診斷明細，再同步來源，然後只修復已定位的問題。隔離無效列會改變有效行情表，執行前請先備份 <code>data/tqai.db</code>。</div>", unsafe_allow_html=True)

    last_result = st.session_state.get("data_maintenance_last_result")
    if last_result:
        action = last_result.get("action", "維護操作")
        nested_result = last_result.get("result") if isinstance(last_result.get("result"), dict) else {}
        has_error = bool(last_result.get("error")) or nested_result.get("status") == "error"
        with st.container(border=True):
            st.markdown(f"**最近操作：{action}**")
            is_degraded = (nested_result.get("status") == "degraded"
                           or bool(nested_result.get("refresh_errors"))
                           or bool(nested_result.get("classification_error"))
                           or (nested_result.get("after_invalid_rows") not in (None, 0)))
            if has_error:
                st.error(str(last_result.get("error") or nested_result.get("error") or nested_result.get("message") or "操作未成功，請查看結果明細。"))
            elif is_degraded:
                st.warning("操作已執行，但仍有部分資料源或資料列未通過驗證。請查看回傳細節與最新診斷，不要把降級狀態視為完整成功。")
            elif action != "audit":
                st.success("操作已執行。請以本次診斷與來源同步狀態確認結果；不以 HTTP 成功作為資料完整的唯一依據。")
            with st.expander("查看操作回傳細節"):
                st.caption("技術 JSON 稽核區：null＝缺項/未知，保留原始值供稽核。")
                st.json(last_result)

    maint_tabs = st.tabs(["🧭 診斷總覽", "🔄 同步官方來源", "🛠️ 修復行情", "📊 詳細資料", "📄 匯出報告"])
    with maint_tabs[0]:
        st.markdown("### 資料品質待處理項目")
        issue_rows = [{"等級": str(item.get("severity", "info")).upper(),
                       "項目": item.get("code", ""), "說明": item.get("message", "")}
                      for item in current_report.get("issues", [])]
        if issue_rows:
            st.dataframe(pd.DataFrame(sanitize_display_rows(issue_rows)), use_container_width=True, hide_index=True)
        else:
            st.success("目前診斷未發現已知資料品質警示；策略預測能力仍須另外驗證。")
        c1, c2 = st.columns([1, 2])
        with c1:
            if st.button("🔎 重新執行完整診斷", key="maint_audit", type="primary", use_container_width=True):
                st.session_state["data_maintenance_last_result"] = {"action": "audit", "status": "completed"}
                st.rerun()
        with c2:
            st.caption(f"報告產生時間：{display_value(current_report.get('generated_at'), missing='未知')}；檢查基準日：{display_value(current_report.get('as_of_date'), missing='未知')}。診斷只讀取本機資料，不會自動發出網路請求或改寫行情。")
        if current_report.get("status") in {"blocked", "stale", "degraded"}:
            st.warning("系統目前有資料缺口。先處理可修復項目，其他尚無可靠來源的欄位應保留未知。")

    with maint_tabs[1]:
        st.markdown("### 官方資料來源同步")
        st.caption("同步動作會連線到官方或設定的外部來源。同步後請檢查來源日期、筆數與剩餘未知值。")
        sync_c1, sync_c2, sync_c3 = st.columns(3)
        with sync_c1:
            st.markdown("**股票名錄**")
            st.caption("上市／上櫃／興櫃名稱與市場別；若證券種類來源不可用，ETF 分類會維持未知。")
            if st.button("📚 同步全市場名錄", key="maint_directory", type="primary", use_container_width=True):
                with st.spinner("正在下載並驗證官方市場名錄…"):
                    sync_result = StockDirectoryEngine.refresh_all()
                st.session_state["data_maintenance_last_result"] = {"action": "refresh_directory", "result": sync_result}
                st.rerun()
        with sync_c2:
            st.markdown("**集保持股**")
            st.caption("TDCC 週資料。第一次同步只建立基準，至少兩個不同報告日期才可比較變化。")
            if st.button("👥 同步 TDCC 快照", key="maint_shareholding", type="primary", use_container_width=True):
                try:
                    with st.spinner("正在下載、驗證並保存 TDCC 集保持股…"):
                        holder_df = ChipEngine._fetch_shareholding_distribution_full(use_cache=False)
                    if holder_df is None or holder_df.empty:
                        message = getattr(ChipEngine, "_last_fetch_error", {}).get("shareholding", "資料來源未回傳有效資料")
                        st.session_state["data_maintenance_last_result"] = {"action": "sync_shareholding", "error": message}
                    else:
                        source_frame = DatabaseEngine.load_data_source_sync()
                        meta = source_frame[source_frame["source_key"] == "tdcc_shareholding"] if not source_frame.empty else source_frame
                        meta_row = meta.iloc[0].to_dict() if not meta.empty else {}
                        st.session_state["data_maintenance_last_result"] = {"action": "sync_shareholding", "status": "ok", "raw_rows": len(holder_df), "metadata": meta_row}
                except Exception as exc:
                    st.session_state["data_maintenance_last_result"] = {"action": "sync_shareholding", "error": f"{type(exc).__name__}: {exc}"}
                st.rerun()
        with sync_c3:
            st.markdown("**事件 ETF 分類**")
            st.caption("只回填具官方來源證據的分類；當前分類不一定代表事件發生當日的歷史身分。")
            if st.button("🏷️ 回填事件 ETF 身分", key="maint_event_etf", use_container_width=True):
                try:
                    event_result = backfill_event_etf_classification()
                    st.session_state["data_maintenance_last_result"] = {"action": "backfill_event_etf", "result": event_result}
                except Exception as exc:
                    st.session_state["data_maintenance_last_result"] = {"action": "backfill_event_etf", "error": f"{type(exc).__name__}: {exc}"}
                st.rerun()
        with st.expander("最近同步結果與來源紀錄"):
            source_map = current_report.get("data_sources", {}) or {}
            if source_map:
                source_rows = [{"資料源": key, "狀態": source_status_label(value.get("status")), "最新成功時間": value.get("last_success_at"),
                                "資料日期": value.get("source_data_date"), "筆數": value.get("record_count"), "訊息": value.get("message")}
                               for key, value in source_map.items()]
                st.dataframe(pd.DataFrame(sanitize_display_rows(source_rows)), use_container_width=True, hide_index=True)
            else:
                st.info("尚無資料源同步紀錄。先執行一次同步，再查看此處結果。")

    with maint_tabs[2]:
        st.markdown("### OHLCV 行情資料修復")
        st.markdown("修復會先保存原始資料與原因，再嘗試可信來源重抓。來源無法驗證的列會被隔離，不會用鄰近價格或推測值補齊。")
        examples = quality_detail.get("invalid_examples", []) or []
        if examples:
            invalid_rows_view = [{"代碼": row.get("ticker"), "日期": row.get("date"),
                                  "問題原因": "、".join(row.get("reasons", []) or []),
                                  "開盤": (row.get("values") or {}).get("open"),
                                  "最高": (row.get("values") or {}).get("high"),
                                  "最低": (row.get("values") or {}).get("low"),
                                  "收盤": (row.get("values") or {}).get("close"),
                                  "成交量": (row.get("values") or {}).get("volume")}
                                 for row in examples]
            invalid_df = pd.DataFrame(sanitize_display_rows(invalid_rows_view))
            st.dataframe(_df_display(invalid_df), use_container_width=True, hide_index=True)
            st.download_button("下載無效行情清單 CSV", invalid_df.to_csv(index=False).encode("utf-8-sig"),
                               "tqai_invalid_ohlcv_rows.csv", "text/csv", use_container_width=True)
        elif invalid_rows == 0:
            st.success("目前 OHLCV 審核未發現無效唯一列。這不代表行情已更新到最新交易日。")
        else:
            st.warning("目前無法取得可顯示的無效列明細。請先重新診斷，並檢查 stock_prices 必要欄位是否完整。")
        stale_examples = price_detail.get("stale_ticker_examples", []) or []
        if stale_tickers:
            st.warning(f"另有 {stale_tickers} 檔股票的最新行情超出門檻；名單僅列出前 20 檔。")
            stale_df = pd.DataFrame(sanitize_display_rows([{"代碼": code} for code in stale_examples]))
            st.dataframe(_df_display(stale_df), use_container_width=True, hide_index=True)
            st.download_button("下載過期代碼樣本 CSV（前 20 檔）", stale_df.to_csv(index=False).encode("utf-8-sig"),
                               "tqai_stale_tickers_sample.csv", "text/csv", use_container_width=True)
        confirm_quarantine = st.checkbox("我已備份資料庫，並理解無法由來源驗證的無效行情會移入隔離表", key="maint_confirm_quarantine")
        if st.button("🛠️ 嘗試來源修復並隔離無效列", key="maint_repair_ohlcv", disabled=not confirm_quarantine,
                     type="primary", use_container_width=True):
            with st.spinner("正在重抓來源並逐列驗證；此操作可能需要一些時間…"):
                try:
                    repair_result = DataMaintenanceEngine.repair_invalid_ohlcv(refresh_from_source=True)
                    st.session_state["data_maintenance_last_result"] = {"action": "repair_invalid_ohlcv", "result": repair_result}
                except Exception as exc:
                    st.session_state["data_maintenance_last_result"] = {"action": "repair_invalid_ohlcv", "error": f"{type(exc).__name__}: {exc}"}
            st.rerun()

    with maint_tabs[3]:
        detail_tabs = st.tabs(["📈 行情", "📚 名錄／ETF", "👥 集保持股", "🔬 事件研究", "🗃️ 隔離資料", "🔌 資料源"])
        with detail_tabs[0]:
            st.markdown("#### 行情完整性")
            d1, d2, d3, d4 = st.columns(4)
            d1.metric("行情列數", display_count(price_detail.get("rows")))
            d2.metric("代碼數（含指數）", display_count(price_detail.get("tickers")),
                      help="COUNT DISTINCT ticker（含 ^TWII 等指數／代理代碼）；總覽「快取股票（不含指數）」為單一來源計數，兩者差額即指數／代理代碼數（如 300 含指數 vs 297 不含），非資料缺漏。")
            d3.metric("日期範圍起點", display_value(price_detail.get("first_date"), missing="未知"))
            _pd_date = latest_date_display(price_detail.get("latest_date"), _expected_close_date_str())
            d4.metric(f"最新行情（含指數・{_pd_date['label']}）", _pd_date["latest"],
                      help="含指數列的 MAX(date)；應有收盤日 " + _pd_date["expected"] + "。盤中估計K未收盤前不算已收盤資料。")
            _cached_n = _dm_stats.get("cached_tickers")
            if price_detail.get("tickers") is not None and _cached_n is not None:
                try:
                    _diff_n = int(float(price_detail["tickers"])) - int(float(_cached_n))
                except (TypeError, ValueError):
                    _diff_n = None
                if _diff_n is not None and _diff_n >= 0:
                    st.caption(f"計數口徑：快取股票（不含指數，單一來源）{display_count(_cached_n)} 檔；本表代碼數（含指數）{display_count(price_detail.get('tickers'))} 檔，差額 {_diff_n} 檔為指數／代理代碼。")
            qtable = quality_detail
            qrows = [{"檢查項目": label, "列數": qtable.get(key)} for label, key in [
                ("OHLC 核心欄位缺漏", "missing_core_ohlc_rows"), ("非正價格", "nonpositive_price_rows"),
                ("不可能 OHLC 組合", "impossible_ohlc_rows"), ("負成交量", "negative_volume_rows"),
                ("缺漏成交量", "missing_volume_rows"), ("零成交量（資訊項）", "zero_volume_rows"),
                ("盤中估計 K 棒（資訊項）", "intraday_estimate_rows")]]
            st.dataframe(pd.DataFrame(sanitize_display_rows(qrows)), use_container_width=True, hide_index=True)
            st.caption(f"重複 ticker/date 組數：{display_count(price_detail.get('duplicate_ticker_date_groups'), missing='未知')}；過期代碼數：{stale_tickers}。原因筆數可能重疊，無效唯一列應看單獨欄位。")
        with detail_tabs[1]:
            st.markdown("#### 股票名錄與 ETF 證據")
            st.metric("名錄筆數（列）", display_count(directory_detail.get("rows")),
                      help="COUNT * 列數；資料同步頁「名錄代碼」為 DISTINCT code。")
            market_counts = directory_detail.get("market_counts") or {}
            if market_counts:
                st.dataframe(pd.DataFrame(sanitize_display_rows([{"市場": k, "代碼數": v} for k, v in market_counts.items()])), use_container_width=True, hide_index=True)
            class_counts = directory_detail.get("etf_classification_counts") or {}
            if class_counts:
                st.dataframe(pd.DataFrame(sanitize_display_rows([{"分類狀態": k, "筆數": v} for k, v in class_counts.items()])), use_container_width=True, hide_index=True)
            st.caption(f"官方分類已驗證：{display_count(directory_detail.get('official_etf_known_rows'), missing='未知')}；未知／未驗證：{display_count(directory_detail.get('etf_unknown_rows'), missing='未知')}。推測分類只作提示，不視為官方證據。")
        with detail_tabs[2]:
            st.markdown("#### 集保持股歷史")
            h1, h2, h3 = st.columns(3)
            h1.metric("快照列數", display_count(holder_detail.get("rows")))
            h2.metric("代碼數", display_count(holder_detail.get("codes")))
            h3.metric("不同報告日期", display_count(holder_detail.get("snapshot_dates")))
            st.info({"missing": "尚無快照；請同步 TDCC 建立基準。", "baseline_only": "已有基準快照；需累積至少另一個不同週期日期才能比較變化。", "comparable": "已具備兩個以上不同報告日期，可進行歷史比較。"}.get(holder_detail.get("state"), "狀態未知（缺項）"))
            if holder_detail.get("latest_date"):
                st.caption(f"資料範圍：{display_value(holder_detail.get('first_date'), missing='未知')} 至 {display_value(holder_detail.get('latest_date'), missing='未知')}；最新快照年齡：{display_count(holder_detail.get('age_days'), missing='未知')} 天。")
        with detail_tabs[3]:
            st.markdown("#### 突破事件資料")
            ecols = st.columns(4)
            ecols[0].metric("CSV 原始列", display_count(event_detail.get("csv_rows_raw"), missing="未知"))
            ecols[1].metric("唯一事件", display_count(event_detail.get("event_rows_unique"), missing="未知"))
            ecols[2].metric("ETF 未驗證", display_count(event_detail.get("etf_unknown_rows"), missing="未知"))
            ecols[3].metric("摘要一致", display_value(event_detail.get("summary_consistent"), missing="未知"))
            st.caption(f"官方 ETF 驗證覆蓋率：{display_value(event_detail.get('etf_verified_coverage_pct'), missing='未知')}；重複事件：{display_count(event_detail.get('duplicate_event_rows'), missing='未知')}；無效事件：{display_count(event_detail.get('invalid_rows'), missing='未知')}。")
        with detail_tabs[4]:
            st.markdown("#### 異常資料隔離（可稽核，不自動恢復）")
            qcount = ((current_report.get("quarantine", {}) or {}).get("rows", 0))
            st.caption(f"目前隔離表共 {display_count(qcount, missing='未知')} 筆。為避免每次頁面重跑都解析完整原始載荷，明細採手動載入。")
            if st.checkbox("載入最近 100 筆隔離明細", key="maint_load_quarantine", value=False):
                quarantine_info = DataMaintenanceEngine.list_quarantine(limit=100)
                st.caption(display_value(quarantine_info.get("message"), missing="") or f"共 {display_count(quarantine_info.get('total_rows'))} 筆隔離紀錄；目前顯示最近 {display_count(quarantine_info.get('returned_rows'))} 筆。")
                if quarantine_info.get("state_counts"):
                    st.dataframe(pd.DataFrame(sanitize_display_rows([{"狀態": k, "筆數": v} for k, v in quarantine_info["state_counts"].items()])), use_container_width=True, hide_index=True)
                if quarantine_info.get("rows"):
                    qdisplay = [{"ID": row.get("id"), "代碼": row.get("ticker"), "日期": row.get("date"),
                                 "原因": "、".join(row.get("reasons") or []), "處理狀態": row.get("restoration_state"),
                                 "隔離時間": row.get("quarantined_at"), "SHA-256 前 12 碼": display_value(row.get("payload_sha256"))[:12]}
                                for row in quarantine_info["rows"]]
                    st.dataframe(pd.DataFrame(sanitize_display_rows(qdisplay)), use_container_width=True, hide_index=True)
                    st.download_button("下載最近 100 筆隔離紀錄 JSON", json.dumps(quarantine_info, ensure_ascii=False, indent=2, default=str).encode("utf-8"),
                                       "tqai_quarantine_records_recent_100.json", "application/json", use_container_width=True)
        with detail_tabs[5]:
            st.markdown("#### 資料來源狀態")
            source_map = current_report.get("data_sources", {}) or {}
            if source_map:
                source_rows = [{"資料源": key, "狀態": source_status_label(value.get("status")), "最後嘗試": value.get("last_attempt_at"),
                                "最後成功": value.get("last_success_at"), "資料日期": value.get("source_data_date"),
                                "筆數": value.get("record_count"), "訊息": value.get("message")}
                               for key, value in source_map.items()]
                st.dataframe(pd.DataFrame(sanitize_display_rows(source_rows)), use_container_width=True, hide_index=True)
            else:
                st.info("尚無外部資料源紀錄。同步後可在此查看成功時間、資料日期和錯誤訊息。")

    with maint_tabs[4]:
        report_text = json.dumps(current_report, ensure_ascii=False, indent=2, default=str)
        issue_markdown = "# TQAI Pro 資料品質摘要\n\n" + "\n".join(
            f"- **{display_text(item.get('severity'), missing='info').upper()} · {display_text(item.get('code'))}**：{display_text(item.get('message'))}"
            for item in current_report.get("issues", []))
        dl1, dl2 = st.columns(2)
        dl1.download_button("下載完整診斷 JSON", report_text.encode("utf-8"), "tqai_data_quality_report.json",
                            "application/json", use_container_width=True)
        dl2.download_button("下載人類可讀摘要", issue_markdown, "tqai_data_quality_summary.md",
                            "text/markdown", use_container_width=True)
        st.caption("建議在每次資料同步或修復前後各保存一份報告，以便比較資料筆數、日期與未知項目是否真的改善。")
        with st.expander("查看完整技術 JSON"):
            st.caption("技術 JSON 稽核區：null＝缺項/未知，保留原始值供稽核。")
            st.json(current_report)

if mode == "🔍 個股分析" and force_refresh and ticker:
    try:
        DatabaseEngine.clear_cache(str(ticker).strip())
        st.sidebar.success(f"已清除 {ticker} 的快取，請重新點擊分析按鈕")
    except Exception:
        logger.exception('suppressed exception in %s', __name__)

# ==========================================
# 📡 條件篩選（自訂清單）模式
# ==========================================
# ⚠️ 修正說明：原本整個結果顯示區塊都包在 `if scan_btn:` 底下。st.button() 的
# True 狀態只維持「按下當下觸發的那一次 rerun」，使用者接下來只要跟頁面上
# 任何其他元件互動（例如下面的產業下拉選單），Streamlit 就會重新執行整個
# script，這時候 scan_btn 已經變回 False，整個 if 區塊（包含下拉選單本身
# 依賴的資料）就不會被渲染，導致「切換產業看不到結果」。
# 修正做法：按下按鈕時把篩選結果寫進 st.session_state，顯示邏輯改成
# 「只要 session_state 裡有資料就渲染」，不再綁定按鈕的瞬間狀態。
if mode == "📡 條件篩選（自訂清單）":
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
                        except Exception as e:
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
                except Exception as e:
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
                        except Exception as e:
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

# ==========================================
# 🏆 市場排行模式（v2.8 新增，對應選股學院「排行選股法」）
# ==========================================
if mode == "🏆 市場排行":
    st.markdown("### 🎯 趨勢條件交集（本機快取）")
    st.caption("強勢 ∩ 60日正報酬 / 弱勢 ∩ 60日負報酬，用 TQAI 自己的趨勢強度指數做交集；"
               "狀態描述、非買賣建議。已排除 ETF（含槓桿/反向），只留個股；快取檔數越多榜單越完整。")
    try:
        import importlib as _il
        import engines.trend_signals as _ts
        _il.reload(_ts)
        @st.cache_data(ttl=600, show_spinner=False)
        def scan_cached_strength():
            return _ts.scan_cached_strength()
        _scan = scan_cached_strength()
        if _scan.empty:
            st.info("本機快取資料不足，先到資料同步更新行情。")
        else:
            from engines.ui_presets import (FOCUS_STRATEGIES as _FOCUS,
                                             save_strategy as _save_strat,
                                             sort_filter_ranking as _sort_rank)
            with st.expander("⭐ 焦點條件清單（有資料來源者）"):
                for _f in _FOCUS:
                    st.markdown(f"- **{_f['name']}**（{_f['where']}）：{_f['desc']}")
                st.caption("分點/神秘券商/高手勝率屬付費專有資料，TQAI 無來源、不編造。")
            _rc = st.columns(3)
            _sort_by = _rc[0].selectbox("排序欄位", ["trend_score", "60日漲幅%", "收盤"],
                                        format_func=lambda v: "趨勢強度指數" if v == "trend_score" else v,
                                        key="rank_sort_by")
            _min_score = _rc[1].slider("多方趨勢強度指數門檻≥", 0, 100, 70,
                                       key="rank_min_score")
            _show_n = _rc[2].slider("顯示檔數", 5, 50, 20, key="rank_show_n")
            _sc = st.columns(2)
            _strat_name = _sc[0].text_input("策略名稱（儲存目前排序/門檻）",
                                            key="rank_strat_name")
            if _sc[1].button("💾 儲存策略", key="rank_strat_save") and _strat_name.strip():
                st.session_state["rank_strategies"] = _save_strat(
                    st.session_state.get("rank_strategies"), _strat_name,
                    {"sort_by": _sort_by, "min_score": _min_score, "show_n": _show_n})
                st.success(f"已儲存策略「{_strat_name.strip()}」（本次工作階段）")
            _saved = st.session_state.get("rank_strategies") or {}
            if _saved:
                st.caption("已存策略：" + "、".join(
                    f"{k}（{v['sort_by']}≥{v['min_score']}，前{v['show_n']}）"
                    for k, v in _saved.items()))
            _strong_all = _scan[(_scan["狀態"] == "強勢") & (_scan["60日漲幅%"] > 0)]
            _weak_all = _scan[(_scan["狀態"] == "弱勢") & (_scan["60日漲幅%"] < 0)]
            _rank_ph = _stale_guard("rank_signature", (_sort_by, _min_score, _show_n),
                                    f"排序 {_sort_by}、門檻≥{_min_score}、顯示 {_show_n} 檔")
            _strong = _sort_rank(_strong_all, _sort_by, False, _min_score, _show_n)
            _weak = _sort_rank(_weak_all, _sort_by, True, None, _show_n)
            _nd_rank = _notice_disposal_data()
            try:
                from engines.notice_disposal import annotate_dataframe as _annotate_nd
                _strong = _annotate_nd(_strong, "代號", _nd_rank)
                _weak = _annotate_nd(_weak, "代號", _nd_rank)
            except Exception:
                pass
            st.caption(_notice_disposal_caption(_nd_rank))
            _c1, _c2 = st.columns(2)
            with _c1:
                st.markdown(f"**多方條件交集（符合 {len(_strong_all)} 檔，顯示 {len(_strong)}）**")
                st.dataframe(_df_display(_strong.rename(columns={"trend_score": "趨勢強度指數"})), width="stretch", hide_index=True)
            with _c2:
                st.markdown(f"**空方條件交集（符合 {len(_weak_all)} 檔，顯示 {len(_weak)}）**")
                st.dataframe(_df_display(_weak.rename(columns={"trend_score": "趨勢強度指數"})), width="stretch", hide_index=True)
            _stale_done(_rank_ph, f"排序 {_sort_by}、門檻≥{_min_score}、顯示 {_show_n} 檔")
    except Exception as _e:
        st.caption(f"趨勢條件交集暫無法產生：{_e}")
    with st.expander("🗺️ 產業地圖／產業資金熱力圖（快取成分股趨勢強弱）"):
        st.caption("依官方產業分類彙總本機快取成分股；色階＝相對指標（強勢占比/平均趨勢強度指數/交集占比/平均60日漲幅，紅=相對高、綠=相對低），絕對檔數僅格內標註不著色。成分為快取子集（排除指數/ETF/K線不足），覆蓋對帳見下方；檔數少的產業代表性有限。")
        try:
            import sqlite3 as _sq2
            _conn2 = _sq2.connect("data/tqai.db")
            _dir = __import__("pandas").read_sql("SELECT code, industry, is_etf FROM stock_directory", _conn2)
            _cache2 = __import__("pandas").read_sql("SELECT ticker, COUNT(*) AS bars FROM stock_prices GROUP BY ticker", _conn2)
            _conn2.close()
            _scan2 = scan_cached_strength()
            if _scan2.empty:
                st.info("快取資料不足。")
            else:
                from engines.industry_heatmap import (build_industry_heatmap,
                                                      classify_cache_exclusions,
                                                      industry_rotation_summary)
                _cov2 = classify_cache_exclusions(_cache2, _scan2, _dir)
                _heat = build_industry_heatmap(_scan2, _dir, cache_coverage=_cov2)
                st.caption(_heat["coverage"]["note"])
                st.caption(_heat["definitions"]["strong"] + "；" + _heat["definitions"]["intersection"]
                           + "；" + _heat["definitions"]["coloring"])
                _g = _heat["agg"]
                if _g.empty:
                    st.info("產業彙總資料不足。")
                else:
                    _fig_heat = fgo.Figure(data=fgo.Heatmap(
                        z=_heat["z"], x=_heat["metrics"], y=_heat["industries"],
                        text=_heat["text"], texttemplate="%{text}",
                        colorscale=[[0, "#1a9850"], [0.5, "#ffffbf"], [1, "#d73027"]],
                        zmin=0, zmax=1, colorbar=dict(title="相對強弱")))
                    _fig_heat.update_layout(
                        height=max(340, 30 * len(_heat["industries"])),
                        margin=dict(l=10, r=10, t=30, b=10),
                        title="產業資金熱力圖（色階=相對指標、格內標註檔數）",
                        yaxis=dict(autorange="reversed"))
                    st.plotly_chart(_fig_heat, width="stretch")
                    _rot = industry_rotation_summary(_g)
                    st.markdown("**產業輪動讀法（狀態描述）**")
                    st.markdown("- 相對強勢產業：" + "；".join(_rot["strong"]))
                    st.markdown("- 相對弱勢產業：" + "；".join(_rot["weak"]))
                    st.dataframe(_df_display(_g.round(1)), width="stretch", hide_index=True)
        except Exception as _e:
            st.caption(f"產業地圖暫無法產生：{_e}")
    _render_wantgoo_links(keys={"industry","ranking","adl","foreign_rank","major_rank","dividend_yield"})
    st.divider()
    if rank_btn:
        with st.spinner("抓取 TWSE 全市場三大法人買賣超資料中..."):
            try:
                st.session_state["rank_result"] = ChipEngine.get_market_wide_institutional_ranking(top_n=rank_top_n)
            except Exception as e:
                st.session_state["rank_result"] = {"status": "unavailable", "message": f"⚠️ 排行抓取失敗：{e}"}

    rank_result = st.session_state.get("rank_result")

    if rank_result:
        if rank_result.get("status") != "ok":
            st.warning(rank_result.get("message", "⚠️ 暫時無法取得排行資料。"))
        else:
            st.success(f"📅 資料日期：{rank_result['date']}（共 {rank_result['total_stocks']} 檔上市股票有三大法人買賣超資料）")
            st.caption("⚠️ 僅涵蓋「上市」股票，上櫃（TPEx）因資料來源不同，暫不支援此排行。資料來源：TWSE 三大法人買賣超日報 (T86)。")

            category = st.selectbox("選擇法人類別", ["三大法人合計", "外資", "投信", "自營商"])
            rankings = rank_result["rankings"][category]

            # 把「標的」（[代碼] 名稱，跟其他頁面格式一致）排到最前面顯示，
            # 原始的「代碼」「名稱」欄位保留在 DataFrame 裡（CSV 下載會完整
            # 匯出全部欄位），只是顯示順序上讓「標的」優先。
            display_cols = ["標的", "外資買賣超", "投信買賣超", "自營商買賣超", "三大法人合計買賣超"]

            def _reorder(d):
                cols = [c for c in display_cols if c in d.columns]
                rest = [c for c in d.columns if c not in cols]
                return d[cols + rest]

            buy_df = _reorder(rankings["買超前N名"])
            sell_df = _reorder(rankings["賣超前N名"])

            rk_col1, rk_col2 = st.columns(2)
            with rk_col1:
                st.markdown(f"#### 🟢 {category} 買超前 N 名")
                st.dataframe(_df_display(buy_df), width="stretch", hide_index=True)
                st.download_button(
                    "⬇️ 下載買超名單 (CSV)",
                    data=buy_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"institutional_ranking_{category}_buy_{rank_result['date']}.csv",
                    mime="text/csv",
                    key="dl_buy_csv",
                )
            with rk_col2:
                st.markdown(f"#### 🔴 {category} 賣超前 N 名")
                st.dataframe(_df_display(sell_df), width="stretch", hide_index=True)
                st.download_button(
                    "⬇️ 下載賣超名單 (CSV)",
                    data=sell_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"institutional_ranking_{category}_sell_{rank_result['date']}.csv",
                    mime="text/csv",
                    key="dl_sell_csv",
                )

            st.caption("💡 提示：連續多日出現在同一類別買超前段班的個股，依選股學院文件經驗，較具備波段上漲潛力；建議搭配「個股分析」頁面查看該股的技術面/基本面是否同步支持。")
    else:
        st.info("👈 請在左側點擊「🏆 抓取最新排行」。")

# ==========================================
# 📊 籌碼分析模式（v2.9.14 新增）
# ==========================================
# ⚠️ 跟上面「🏆 市場排行」的差異：那個只看「單日」買賣超排序；這裡是
# 逐日累積 lookback_days 天的時間序列，排的是「連續天數」，見
# ChipFlowEngine 檔案開頭「連續性比單日更有參考價值」的設計說明。
if mode == "📊 籌碼分析":
    with st.expander("📰 籌碼日報（最新交易日法人買賣超 Top）", expanded=True):
        st.caption("TWSE T86 官方資料，僅上市；狀態描述、非買賣建議。")
        if st.button("抓取最新籌碼日報", key="chip_daily_btn"):
            try:
                from datetime import date as _d, timedelta as _td
                from engines.institutional import fetch_institutional_day
                _df = None; _day = None
                for _i in range(7):
                    _cand = _d.today() - _td(days=_i)
                    _tmp = fetch_institutional_day(_cand)
                    if _tmp is not None and len(_tmp):
                        _df, _day = _tmp, _cand; break
                if _df is None:
                    st.warning("近 7 天無法人資料（假日或來源未更新）。")
                else:
                    _df = _df.copy()
                    _df["法人合計"] = _df["foreign_net"] + _df["trust_net"] + _df["dealer_net"]
                    _show = _df.rename(columns={"code":"代號","name":"名稱","foreign_net":"外資(股)","trust_net":"投信(股)","dealer_net":"自營商(股)"})
                    st.success(f"資料日期 {_day}")
                    _c1, _c2 = st.columns(2)
                    with _c1:
                        st.markdown("**法人買超 Top 15**")
                        st.dataframe(_df_display(_show.nlargest(15, "法人合計")[["代號","名稱","外資(股)","投信(股)","自營商(股)","法人合計"]]), width="stretch", hide_index=True)
                    with _c2:
                        st.markdown("**法人賣超 Top 15**")
                        st.dataframe(_df_display(_show.nsmallest(15, "法人合計")[["代號","名稱","外資(股)","投信(股)","自營商(股)","法人合計"]]), width="stretch", hide_index=True)
            except Exception as _e:
                st.warning(f"籌碼日報抓取失敗：{_e}")
    with st.expander("🐋 大戶持股比例 Top（集保快照）"):
        st.caption("TDCC 集保大戶持股比例，僅個股、排除 ETF；單一快照只能看水準、不能看變化。")
        try:
            import sqlite3 as _sq
            _conn = _sq.connect("data/tqai.db")
            _lh = __import__("pandas").read_sql(
                "SELECT s.code AS 代號, d.name AS 名稱, s.large_holder_pct AS 大戶比例, "
                "s.total_holders AS 股東人數, s.date AS 日期 FROM shareholding_snapshot_history s "
                "LEFT JOIN stock_directory d ON d.code = s.code "
                "WHERE s.date = (SELECT MAX(date) FROM shareholding_snapshot_history) "
                "AND (d.is_etf IS NULL OR d.is_etf = 0) AND s.code NOT LIKE '00%' AND s.total_holders > 100 AND d.name IS NOT NULL "
                "ORDER BY s.large_holder_pct DESC LIMIT 20", _conn)
            _conn.close()
            if _lh.empty:
                st.info("尚無集保快照，先同步資料。")
            else:
                st.dataframe(_df_display(_lh), width="stretch", hide_index=True)
        except Exception as _e:
            st.caption(f"大戶持股暫無法產生：{_e}")
    if chip_flow_btn:
        with st.spinner(f"逐日抓取近 {cf_lookback} 個交易日的全市場籌碼快照並計算連續天數中（第一次查詢較慢）..."):
            try:
                st.session_state["chip_flow_result"] = ChipFlowEngine.build_chip_flow_dashboard(
                    lookback_days=cf_lookback, top_n=cf_top_n, use_cache=cf_use_cache,
                )
            except Exception as e:
                st.session_state["chip_flow_result"] = {"status": "unavailable", "message": f"⚠️ 籌碼分析計算失敗：{e}"}

    cf_result = st.session_state.get("chip_flow_result")

    if cf_result:
        if cf_result.get("status") != "ok":
            st.warning(cf_result.get("message", "⚠️ 暫時無法取得籌碼分析資料。"))
        else:
            st.success(f"📅 資料日期：{cf_result['as_of_date']}（累積 {cf_result['days_used']} 個交易日的連續天數資料，僅涵蓋上市股票）")
            if cf_result.get("lending_status") == "not_implemented":
                st.caption(cf_result.get("lending_message", "⚠️ 借券資料尚未支援。"))
            if cf_result.get("margin_status_message"):
                st.caption(f"⚠️ 融資融券資料：{cf_result['margin_status_message']}")

            _chip_window = st.radio("統計天數窗（法人累計／融資融券與借券變化）",
                                    [5, 10, 20], horizontal=True, key="chip_stat_window",
                                    format_func=lambda _w: f"{_w} 日")
            st.caption(f"天數窗 {_chip_window} 日：法人為窗內買賣超累計張數，融資融券／借券為窗內餘額變化張數；"
                       "序列不足窗長時以實際天數計算並標示。僅涵蓋上市股票，與法人連續買賣超頁（上市＋上櫃）口徑不同。")
            cf_tab1, cf_tab2, cf_tab4, cf_tab3 = st.tabs(["🏛️ 三大法人連續買賣", "💰 融資融券連續增減", "📦 借券餘額連續增減", "🏆 綜合 籌碼評分（實驗）"])

            with cf_tab1:
                st.info("法人法人連續買賣超已統一至「🔁 法人連續買賣超」工作區（上市＋上櫃、40 日回補、分天數篩選），此頁不再重複顯示僅上市的法人連續榜，避免口徑混淆。本頁保留融資融券、借券與 籌碼評分（實驗） 獨有內容。")
                st.button("前往法人連續買賣超 →", key="chip_to_streak", type="primary",
                          on_click=_set_navigation_mode, args=("🔁 法人連續買賣超",), use_container_width=True)
                _inst_raw = cf_result.get("institutional_streaks_raw") or {}
                if any(((_c or {}).get("total") or {}).get("daily_net_shares")
                       for _c in _inst_raw.values()):
                    from engines.chip_windows import rank_window_cumulative
                    _actor_win = st.selectbox("法人別（天數窗累計）",
                                              ["三大法人合計", "外資", "投信", "自營商"],
                                              key="chip_window_actor")
                    _actor_key = {"三大法人合計": "total", "外資": "foreign",
                                  "投信": "trust", "自營商": "dealer"}[_actor_win]
                    _win_rank = rank_window_cumulative(
                        _inst_raw, _actor_key, _chip_window, top_n=cf_top_n,
                        names=cf_result.get("institutional_names") or {})
                    _wc1, _wc2 = st.columns(2)
                    with _wc1:
                        st.markdown(f"#### {_actor_win} {_chip_window} 日累計買超前 N 名")
                        st.dataframe(_df_display(_win_rank["買超前N名"]), width="stretch", hide_index=True)
                    with _wc2:
                        st.markdown(f"#### {_actor_win} {_chip_window} 日累計賣超前 N 名")
                        st.dataframe(_df_display(_win_rank["賣超前N名"]), width="stretch", hide_index=True)
                else:
                    st.info("天數窗累計缺項：目前快取為舊格式（無逐日序列），取消「使用資料庫快取」重新計算後顯示。")

            with cf_tab2:
                margin_rankings = cf_result.get("margin_rankings", {})
                if not margin_rankings:
                    st.info("融資融券資料目前無法取得，此頁暫時無排行可顯示。")
                else:
                    mc1, mc2 = st.columns(2)
                    with mc1:
                        st.markdown("#### 🔴 融資連續增加前 N 名（融資餘額增加）")
                        st.dataframe(_df_display(margin_rankings["融資"].get("連增前N名", pd.DataFrame())), width="stretch", hide_index=True)
                        st.markdown("#### 🟢 融資連續減少前 N 名（融資餘額減少，需搭配股價判斷）")
                        st.dataframe(_df_display(margin_rankings["融資"].get("連減前N名", pd.DataFrame())), width="stretch", hide_index=True)
                    with mc2:
                        st.markdown("#### 🔴 融券連續增加前 N 名（融券餘額增加）")
                        st.dataframe(_df_display(margin_rankings["融券"].get("連增前N名", pd.DataFrame())), width="stretch", hide_index=True)
                        st.markdown("#### 🟢 融券連續減少前 N 名（融券餘額減少）")
                        st.dataframe(_df_display(margin_rankings["融券"].get("連減前N名", pd.DataFrame())), width="stretch", hide_index=True)

                _margin_raw = cf_result.get("margin_streaks_raw") or {}
                if any(((_c or {}).get("margin_balance") or {}).get("daily_balances")
                       for _c in _margin_raw.values()):
                    from engines.chip_windows import rank_window_balance
                    st.markdown(f"#### 融資融券 {_chip_window} 日餘額變化")
                    for _bal_key, _bal_label in (("margin_balance", "融資"),
                                                 ("short_balance", "融券")):
                        _bal_rank = rank_window_balance(
                            _margin_raw, _bal_key, _chip_window, top_n=cf_top_n,
                            names=cf_result.get("margin_names") or {})
                        _bc1, _bc2 = st.columns(2)
                        with _bc1:
                            st.markdown(f"**{_bal_label} {_chip_window} 日增加前 N 名**")
                            st.dataframe(_df_display(_bal_rank["增加前N名"]), width="stretch", hide_index=True)
                        with _bc2:
                            st.markdown(f"**{_bal_label} {_chip_window} 日減少前 N 名**")
                            st.dataframe(_df_display(_bal_rank["減少前N名"]), width="stretch", hide_index=True)
                elif margin_rankings:
                    st.info("天數窗變化缺項：目前快取為舊格式（無逐日餘額序列），取消「使用資料庫快取」重新計算後顯示。")

            with cf_tab4:
                _lending = cf_result.get("lending_rankings") or {}
                if not _lending:
                    st.info("借券資料目前無法取得，此頁暫時無排行可顯示。")
                else:
                    lc1, lc2 = st.columns(2)
                    with lc1:
                        st.markdown("#### 🔴 借券餘額連續增加前 N 名（借券餘額增加）")
                        st.dataframe(_df_display(_lending.get("連增前N名", pd.DataFrame())), width="stretch", hide_index=True)
                    with lc2:
                        st.markdown("#### 🟢 借券餘額連續減少前 N 名（借券餘額減少）")
                        st.dataframe(_df_display(_lending.get("連減前N名", pd.DataFrame())), width="stretch", hide_index=True)
                    _lend_raw = cf_result.get("lending_streaks_raw") or {}
                    if any(((_c or {}).get("lending_balance") or {}).get("daily_balances")
                           for _c in _lend_raw.values()):
                        from engines.chip_windows import rank_window_balance as _rwb_lend
                        _lend_rank = _rwb_lend(_lend_raw, "lending_balance",
                                               _chip_window, top_n=cf_top_n,
                                               names=cf_result.get("lending_names") or {})
                        st.markdown(f"#### 借券餘額 {_chip_window} 日變化")
                        _lc3, _lc4 = st.columns(2)
                        with _lc3:
                            st.dataframe(_df_display(_lend_rank["增加前N名"]), width="stretch", hide_index=True)
                        with _lc4:
                            st.dataframe(_df_display(_lend_rank["減少前N名"]), width="stretch", hide_index=True)

            with cf_tab3:
                st.warning(
                    "⚠️ 籌碼評分（實驗） 是主觀指定、未經任何回測驗證的複合分數（is_validated=False），"
                    "權重（外資25／投信35／三大法人合計20／融資連減10／融券回補10）沒有統計證據支撐，"
                    "排行只是把同一個分數排序顯示，不代表已驗證有效，僅供參考，不構成投資建議。"
                )
                st.dataframe(_df_display(cf_result["chip_score_ranking"]), width="stretch", hide_index=True)
                st.caption("💡 各分項天數欄位刻意保留展開顯示，不是只給一個總分——方便自行判斷要不要信任、要不要重新加權。")

            st.download_button(
                "⬇️ 下載 籌碼評分（實驗） 排行 (CSV)",
                data=cf_result["chip_score_ranking"].to_csv(index=False).encode("utf-8-sig"),
                file_name=f"chip_score_ranking_{cf_result['as_of_date']}.csv",
                mime="text/csv",
                key="dl_chip_score_csv",
            )
    else:
        st.info("👈 請在左側點擊「📊 計算全市場籌碼連續動能」。")

# ==========================================
# 🌍 總經監測模式（v2.9 新增）
# ==========================================
# ⚠️ 範圍說明：這裡只涵蓋能用 yfinance 真實取得的總經代理指標子集合，
# 詳見 macro_engine.py 的 class docstring。這是「背景參考儀表板」，
# 不會影響任何個股的 ai_score/momentum_score 計算。
if mode == "🌍 總經監測":
    if macro_btn:
        with st.spinner("抓取總經與跨市場報價中..."):
            try:
                snapshot = MacroEngine.get_snapshot()
                flags = MacroEngine.build_macro_flags(snapshot)
                st.session_state["macro_snapshot"] = snapshot
                st.session_state["macro_flags"] = flags
            except Exception as e:
                st.session_state["macro_snapshot"] = None
                st.session_state["macro_flags"] = [f"⚠️ 總經資料抓取失敗：{e}"]

    snapshot = st.session_state.get("macro_snapshot")
    flags = st.session_state.get("macro_flags")

    if snapshot:
        st.markdown("## 🌍 總經監測")

        rows = []
        for name, item in snapshot.items():
            if item.get("status") != "ok":
                rows.append({"指標": name, "代碼": display_text(item.get("symbol"), missing=""), "最新值": "缺項",
                             "日變動%": None, "5日變動%": None, "20日變動%": None})
            else:
                rows.append({
                    "指標": name, "代碼": item["symbol"], "最新值": item["latest"],
                    "日變動%": item["chg_1d_pct"], "5日變動%": item["chg_5d_pct"],
                    "20日變動%": item["chg_20d_pct"],
                })
        macro_df = pd.DataFrame(rows)
        st.dataframe(_df_display(macro_df), width="stretch", hide_index=True)

        failed_items = {name: item for name, item in snapshot.items() if item.get("status") != "ok"}
        if failed_items:
            with st.expander(f"⚠️ 有 {len(failed_items)} 項指標抓取失敗，點擊查看技術細節"):
                for name, item in failed_items.items():
                    st.caption(f"**{name}**（{display_text(item.get('symbol'), missing='')}）：{display_text(item.get('message'), missing='未知原因')}")

        st.markdown("#### 📋 市場方向觀察（經驗法則，僅供參考）")
        for f in (flags or []):
            st.markdown(f"- {f}")

        st.caption("⚠️ 以上規則為市場常見經驗法則，不是嚴謹統計檢定結果，不構成投資建議；資料來源為 Yahoo Finance 即時/近期報價。")

        st.markdown("---")
        st.markdown("#### 📐 臺指選擇權 Put/Call Ratio")
        st.caption(
            "⚠️ 資料源：TAIFEX官方公開網頁，僅涵蓋臺指選擇權(TXO)，不含個股選擇權/Greeks/IV；"
            "PCR偏高/偏低在市場上有兩種相反的解讀角度（避險需求 vs 情緒過度反轉訊號），僅供參考。"
        )
        if st.button("📐 抓取最新PCR資料", key="pcr_btn"):
            with st.spinner("抓取TAIFEX臺指選擇權Put/Call Ratio中..."):
                try:
                    st.session_state["pcr_report"] = OptionsEngine.build_pcr_report()
                except Exception as e:
                    st.session_state["pcr_report"] = {"status": "unavailable", "message": f"⚠️ PCR資料抓取時發生錯誤：{e}"}

        pcr_report = st.session_state.get("pcr_report")
        if pcr_report:
            if pcr_report.get("status") != "ok":
                st.warning(pcr_report.get("message", "⚠️ PCR資料暫時無法使用。"))
            else:
                pcr_col1, pcr_col2 = st.columns(2)
                pcr_col1.metric("未平倉量PCR%", f"{pcr_report['pcr_oi_pct']}%")
                pcr_col2.metric("成交量PCR%", f"{pcr_report['pcr_volume_pct']}%")
                st.line_chart(pcr_report["history"].set_index("date")[["pcr_oi_pct", "pcr_volume_pct"]])
                for f in pcr_report["flags"]:
                    st.markdown(f"- {f}")
    elif flags:
        for f in flags:
            st.warning(f)
    else:
        st.info("👈 請在左側點擊「🌍 抓取最新總經數據」。")

# ==========================================
# 📰 新聞監測（自選股）（Phase 2，v2.9.12 新增）
# ==========================================
# ⚠️ 說明：彙總 watchlist_status 表（既有的自選股/持股狀態紀錄，沒有另
# 開新表）裡每一檔股票的新聞，逐檔查詢篇數與情緒，並用 NewsEngine.
# build_daily_market_summary() 做成當日重點主題彙總。範圍限定在使用者
# 自己的自選股，不是大盤或美股/Fed等國際總經新聞（見 NewsEngine 說明）。
if mode == "📰 新聞監測（自選股）":
    # v2.9.70 app.py 拆分第二步：渲染抽至 engines/ui_news_workspace.py
    from engines.ui_news_workspace import render_news_workspace
    render_news_workspace(st, NewsEngine, news_center_btn)



# ==========================================
# 🔬 事件研究（Research Lab / Breakout Event Inventory, Phase A）
# ==========================================
# ⚠️ 這裡只負責觸發 research/event_inventory.py 的 Phase A 事件盤點、並把
# 結果用 Streamlit 呈現出來——統計邏輯、Stop Rule 門檻、Registry 一致性
# 驗證全部都在 research/ 模組裡，這裡不重複實作，也不修改任何既有的
# 趨勢強度指數 / Decision Engine 邏輯，兩邊完全獨立（見上傳的 research/ 說明）。
if mode == "🔬 事件研究":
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
            except Exception:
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
            except Exception as e:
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
        except Exception:
            st.caption("（尚未找到原始事件 CSV，可能是這次盤點沒有偵測到任何事件。）")

        try:
            from research.event_inventory import ERRORS_CSV
            errors_df = pd.read_csv(ERRORS_CSV, encoding="utf-8-sig")
            if not errors_df.empty:
                with st.expander(f"⚠️ 有 {len(errors_df)} 檔股票處理失敗，點擊查看"):
                    st.dataframe(_df_display(errors_df), width="stretch", hide_index=True)
        except Exception:
            logger.exception('suppressed exception in %s', __name__)

# ==========================================
# 🔍 個股分析模式
# ==========================================
# ⚠️ 修正說明：比照上面「📡 條件篩選（自訂清單）模式」已經修過的同一種問題。
# run_btn 的 True 只在按下當下觸發的那一次 rerun 有效；這個分析頁面底下
# 的大戶持股／董監持股／季節循環分析都是額外的按鈕，點擊後會觸發新的
# rerun，這時候 run_btn 已經變回 False。如果直接用 run_btn 當作整個
# 分析結果區塊的顯示條件，會導致「點擊這些子按鈕之後，上面整份分析
# 結果都消失、看起來像沒東西」。改用 session_state 記住「目前正在分析
# 哪一檔」，顯示條件改成檢查這個持久化的狀態，而不是按鈕的瞬間狀態。
if run_btn and ticker:
    st.session_state["analysis_ticker"] = ticker

analysis_ticker = st.session_state.get("analysis_ticker")

if mode == "🔍 個股分析" and analysis_ticker:
    ticker = analysis_ticker  # 讓下面既有的渲染邏輯繼續沿用 ticker 這個變數名稱
    _nd_stock = _notice_disposal_data()
    try:
        from engines.notice_disposal import badge_for as _badge_stock
        _stock_badge = _badge_stock(ticker, _nd_stock)
    except Exception:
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
            _, report = BacktestEngine.run_backtest(backtest_input_df)
        else:
            report = {
                'total_return': 0.0, 'win_rate': 0.0, 'max_drawdown': 0.0,
                'total_fees_paid': 0.0,
                'exit_breakdown': {'參考停損出場': 0, '停利出場': 0, '實驗評分轉弱出場': 0},
                'note': "⚠️ 排除盤中即時估計值後，可用歷史資料不足，暫不執行回測。",
            }

        # 大盤基準資料（用於 Beta 計算），抓取失敗不影響主流程
        try:
            benchmark_df = DataEngine.get_benchmark_data()
        except Exception:
            benchmark_df = None
        
        try:
            risk_report = RiskEngine.build_risk_report(df, benchmark_df)
        except Exception:
            risk_report = None
        
        try:
            chip_report = ChipEngine.build_chip_report(ticker)
        except Exception:
            chip_report = {"status": "unavailable", "message": "⚠️ 籌碼中心初始化失敗。"}

        try:
            fundamental_report = FundamentalEngine.build_fundamental_report(ticker)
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
            _rs_universe_raw = {}
            _rvol_universe_raw = {}  # v2.9.6 新增：跟 RS 用同一輪迴圈收集相對成交量
            for _t in ScannerEngine.DEFAULT_WATCHLIST:
                try:
                    _udf = DataEngine.get_stock_data(_t, use_cache=True, max_age_hours=6)
                    _rs_raw = RSRatingEngine.compute_raw_score(_udf)
                    if _rs_raw.get('status') == 'ok':
                        _rs_universe_raw[_t] = _rs_raw['raw_score']
                    _udf_ind = IndicatorEngine.add_indicators(_udf)
                    if 'rvol' in _udf_ind.columns and pd.notna(_udf_ind['rvol'].iloc[-1]):
                        _rvol_universe_raw[_t] = float(_udf_ind['rvol'].iloc[-1])
                except Exception:
                    continue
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

        # ==========================================
        # 📋 Watchlist 狀態機 (v2.9.10 新增，v2.9.11 擴充部位欄位)
        # ==========================================
        # ⚠️ 這是「使用者手動標記」的追蹤工具，不會自動幫你判斷該不該換狀態，
        # 也不會自動幫你算/改進場價、股數、參考停損價，見 db_engine.py 的誠實
        # 範圍界定說明。狀態與部位資訊會存進本機 SQLite，跨 session 持久保存。
        _wl_current = DatabaseEngine.get_watchlist_status(ticker)
        wl_col1, wl_col2, wl_col3 = st.columns([1, 2, 1])
        with wl_col1:
            _wl_status_text = _wl_current['status'] if _wl_current else "（尚未追蹤）"
            st.metric("📋 追蹤狀態", _wl_status_text)
            if _wl_current and _wl_current.get('entry_price'):
                st.caption(
                    f"進場價 {_wl_current['entry_price']:.2f} × {_wl_current.get('shares') or 0:.0f}股"
                    + (f"　目前參考停損 {_wl_current['current_stop']:.2f}" if _wl_current.get('current_stop') else "")
                )
        with wl_col2:
            _wl_options = DatabaseEngine.WATCHLIST_STATES
            _wl_default_idx = _wl_options.index(_wl_current['status']) if _wl_current and _wl_current['status'] in _wl_options else 0
            wl_new_status = st.selectbox("切換狀態", _wl_options, index=_wl_default_idx, key=f"wl_select_{ticker}")
            wl_note = st.text_input("備註（選填）", value=_wl_current.get('note', '') if _wl_current else '', key=f"wl_note_{ticker}")
            with st.expander("部位資訊（選填，未填則沿用原本紀錄）"):
                wl_pos_col1, wl_pos_col2, wl_pos_col3 = st.columns(3)
                wl_entry_price = wl_pos_col1.number_input(
                    "進場價", min_value=0.0, value=float(_wl_current.get('entry_price') or 0.0) if _wl_current else 0.0,
                    key=f"wl_entry_{ticker}")
                wl_shares = wl_pos_col2.number_input(
                    "股數", min_value=0.0, value=float(_wl_current.get('shares') or 0.0) if _wl_current else 0.0,
                    key=f"wl_shares_{ticker}")
                wl_stop = wl_pos_col3.number_input(
                    "目前參考停損價", min_value=0.0, value=float(_wl_current.get('current_stop') or 0.0) if _wl_current else 0.0,
                    key=f"wl_stop_{ticker}")
        with wl_col3:
            st.markdown("&nbsp;")
            if st.button("更新狀態", key=f"wl_update_{ticker}"):
                _wl_result = DatabaseEngine.set_watchlist_status(
                    ticker, wl_new_status, note=wl_note or None,
                    entry_price=wl_entry_price or None, shares=wl_shares or None, current_stop=wl_stop or None,
                )
                if _wl_result["status"] == "ok":
                    st.success(f"已更新為「{wl_new_status}」")
                    st.rerun()
                else:
                    st.error(_wl_result["message"])
        with st.expander("📜 狀態變化歷史"):
            _wl_hist = DatabaseEngine.get_watchlist_history(ticker)
            if _wl_hist.empty:
                st.caption("尚無歷史紀錄。")
            else:
                st.dataframe(_df_display(_wl_hist), width="stretch", hide_index=True)

        # ==========================================
        # 📔 交易日誌 (Trade Journal) — v2.9.11 新增
        # ==========================================
        # ⚠️ 這裡記錄的是「使用者自己輸入的實際成交」，用來計算真實勝率/
        # 期望值——跟下方 BacktestEngine 的歷史模擬是兩回事，刻意分開
        # 呈現，不會混為一談，見 db_engine.py 的說明。
        with st.expander("📔 交易日誌（記錄實際成交，計算真實績效）"):
            st.caption("⚠️ 這裡的統計只反映你自己輸入的實際交易，不是回測模擬；請只填寫真的成交過的價格與股數。")
            tj_tab1, tj_tab2 = st.tabs(["新增交易", "歷史紀錄與統計"])
            with tj_tab1:
                tj_mode = st.radio("動作", ["記錄新進場", "登記出場"], horizontal=True, key=f"tj_mode_{ticker}")
                if tj_mode == "記錄新進場":
                    tj_c1, tj_c2, tj_c3 = st.columns(3)
                    tj_entry_date = tj_c1.date_input("進場日期", key=f"tj_entry_date_{ticker}")
                    tj_entry_price = tj_c2.number_input("進場價", min_value=0.0, key=f"tj_entry_price_{ticker}")
                    tj_shares = tj_c3.number_input("股數", min_value=0.0, key=f"tj_shares_{ticker}")
                    tj_strategy = st.text_input("策略標籤（選填，例如 VCP / CANSLIM）", key=f"tj_strategy_{ticker}")
                    tj_note = st.text_input("備註（選填）", key=f"tj_journal_note_{ticker}")
                    if st.button("送出進場紀錄", key=f"tj_submit_entry_{ticker}"):
                        if tj_entry_price <= 0 or tj_shares <= 0:
                            st.error("⚠️ 進場價與股數需大於0。")
                        else:
                            _tj_res = DatabaseEngine.log_trade_entry(
                                ticker, str(tj_entry_date), tj_entry_price, tj_shares,
                                strategy_tag=tj_strategy or None, note=tj_note or None,
                            )
                            st.success(f"已記錄，交易編號 #{_tj_res['trade_id']}")
                            st.rerun()
                else:
                    _tj_open = DatabaseEngine.get_trade_journal(ticker=ticker)
                    _tj_open = _tj_open[_tj_open["exit_price"].isna()] if not _tj_open.empty else _tj_open
                    if _tj_open.empty:
                        st.caption("目前沒有進行中（尚未登記出場）的交易。")
                    else:
                        _tj_id_options = {
                            f"#{r['id']} - {r['entry_date']} 進場 {r['entry_price']:.2f} × {r['shares']:.0f}股": r['id']
                            for _, r in _tj_open.iterrows()
                        }
                        tj_pick = st.selectbox("選擇要登記出場的交易", list(_tj_id_options.keys()), key=f"tj_pick_{ticker}")
                        tj_ec1, tj_ec2 = st.columns(2)
                        tj_exit_date = tj_ec1.date_input("出場日期", key=f"tj_exit_date_{ticker}")
                        tj_exit_price = tj_ec2.number_input("出場價", min_value=0.0, key=f"tj_exit_price_{ticker}")
                        if st.button("送出出場紀錄", key=f"tj_submit_exit_{ticker}"):
                            if tj_exit_price <= 0:
                                st.error("⚠️ 出場價需大於0。")
                            else:
                                DatabaseEngine.log_trade_exit(_tj_id_options[tj_pick], str(tj_exit_date), tj_exit_price)
                                st.success("已登記出場")
                                st.rerun()
            with tj_tab2:
                _tj_hist = DatabaseEngine.get_trade_journal(ticker=ticker)
                if _tj_hist.empty:
                    st.caption("尚無交易紀錄。")
                else:
                    st.dataframe(_df_display(_tj_hist), width="stretch", hide_index=True)
                    _tj_stats = DatabaseEngine.compute_journal_stats(ticker=ticker)
                    if _tj_stats.get("status") == "ok":
                        tjs1, tjs2, tjs3, tjs4 = st.columns(4)
                        tjs1.metric("真實勝率", f"{_tj_stats['win_rate_pct']:.1f}%")
                        tjs2.metric("平均獲利", f"{_tj_stats['avg_win_pct']:.2f}%")
                        tjs3.metric("平均虧損", f"{_tj_stats['avg_loss_pct']:.2f}%")
                        tjs4.metric("期望值", f"{_tj_stats['expectancy_pct']:.2f}%")
                        if "low_sample_warning" in _tj_stats:
                            st.warning(_tj_stats["low_sample_warning"])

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

            fd1, fd2, fd3, fd4 = st.columns(4)
            fd1.metric("💰 EPS (近四季, TTM)", _fmt(snap["eps_ttm"], decimals=2))
            fd2.metric("📊 本益比 (TTM)", _fmt(snap["pe_ttm"], decimals=1))
            fd3.metric("📈 本益比 (預估, Forward)", _fmt(snap["pe_forward"], decimals=1))
            fd4.metric("📘 股價淨值比 (P/B)", _fmt(snap["price_to_book"], decimals=2))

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

            base_eps_for_dcf = snap["eps_ttm"]
            if pd.isna(base_eps_for_dcf) or base_eps_for_dcf <= 0:
                st.caption("⚠️ 近四季 EPS 缺值或為負，DCF/DDM 估值需要正的 EPS 當基期，暫時無法計算。")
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
                    if len(trend) >= 2:
                        st.markdown("**大戶持股佔比歷史趨勢（本系統累積記錄）**")
                        st.line_chart(trend.set_index("date")["large_holder_pct"])
                    else:
                        st.caption("ℹ️ 目前只有本次查詢的單一筆記錄，趨勢圖需要多次（跨週）查詢後才會累積出來。")

        with st.expander("🏛️ 董監事／大股東持股與設質分析 — 資料源：證交所董監持股開放資料，僅支援上市股票"):
            st.caption(
                "⚠️ 只支援上市股票（上櫃另有不同資料檔案，尚未驗證，暫不支援），每月更新一次，"
                "反映申報當下持股，不是即時資料；設質比例高不代表一定有問題，需搭配其他資訊綜合判斷，不構成投資建議。"
            )
            if st.button("🏛️ 查詢董監事持股與設質狀況（抓取證交所開放資料）", key="insider_btn"):
                with st.spinner("下載並解析董監事持股資料中（全市場單一檔案，第一次查詢較慢）..."):
                    try:
                        _set_ticker_scoped_state("insider_report", ticker, ChipEngine.get_insider_holdings(ticker))
                    except Exception as e:
                        _set_ticker_scoped_state("insider_report", ticker, {"status": "unavailable", "message": f"⚠️ 董監事持股資料查詢時發生錯誤：{e}"})

            insider_report = _get_ticker_scoped_state("insider_report", ticker)
            if insider_report:
                if insider_report.get("status") != "ok":
                    st.warning(insider_report.get("message", "⚠️ 董監事持股資料暫時無法使用。"))
                else:
                    in_col1, in_col2 = st.columns(2)
                    in_col1.metric("資料年月", insider_report["data_month"])
                    pledge_display = format_metric_value(insider_report.get('max_pledge_pct'), suffix="%", decimals=1)
                    in_col2.metric("設質比例（個人/關係人較高者）", pledge_display)

                    st.dataframe(_df_display(insider_report["detail"]), width="stretch", hide_index=True)
                    for f in insider_report["flags"]:
                        st.markdown(f"- {f}")

                    if not insider_report["high_pledge_table"].empty:
                        st.markdown("**⚠️ 個人設質比例超過50%的內部人**")
                        st.dataframe(_df_display(insider_report["high_pledge_table"]), width="stretch", hide_index=True)

        with st.expander("📊 籌碼連續動能（選用）— 需要全市場逐日累積資料，點擊展開後執行"):
            st.caption(
                "⚠️ 這裡直接複用「📊 籌碼分析」頁面的全市場計算結果（同一份30天回溯資料，"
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

if mode == "🗂️ 資料管理" and _data_mgmt_tab == "🤖 資料同步":
    st.markdown("""<section class='tqai-page-hero'>
      <div class='tqai-eyebrow'>AUTOMATED DATA PIPELINE · v2.9.70</div>
      <h1>資料同步</h1>
      <p>把官方名錄、輪替式歷史日 K、加權指數、到期的 TDCC 集保持股與 ETF 事件分類串成可追蹤資料管線。每次執行都會記錄結果並重新檢查資料品質。</p>
      <div class='tqai-hero-steps'><span>1 選擇來源</span><span>2 分批調取</span><span>3 寫入 SQLite</span><span>4 品質驗收</span></div>
    </section>""", unsafe_allow_html=True)
    st.info("本功能會對外部資料源發出網路請求。股票日 K 每次採輪替批次，優先補缺漏／過期代碼；單一代碼未出現在批次回應時，會有限度地再做單檔重抓。批次原始異常與最後採用資料的異常分開統計；單檔重抓若成功修復，會標示為「已恢復」，而不是把暫時性批次異常等同最終落庫錯誤。未來日期、無效 OHLC、重複日期與當日未收盤 K 棒分開統計；缺資料不會用猜測值補齊。")

    st.markdown(f"#### 🔄 程式自動更新狀態（{APP_VERSION}）")
    st.caption("開啟程式時自動偵測：快取低於 850 檔或資料日期落後應有交易日"
               "（工作日 13:30 收盤後含當日），自動輪替同步（每輪 300 檔、最多 3 輪，"
               "同一 session 只觸發一次）。程式碼本身由 Streamlit Cloud 依 GitHub main "
               "自動部署，不做自我修改。下方手動按鈕永遠保留。")
    try:
        _au_stats, _au_latest_date, _au_last_attempt = _auto_update_snapshot()
        from engines.auto_update import auto_update_decision as _au_decide
        _au_now = _au_decide(_au_stats.get("cached_tickers"), _au_latest_date,
                             already_attempted=True, last_attempt_at=_au_last_attempt)
        _au_cols = st.columns(4)
        _au_date = latest_date_display(_au_latest_date, _au_now.get("expected_date"))
        _au_cols[0].metric("快取股票數（不含指數）", display_count(_au_stats.get("cached_tickers"), suffix=" 檔"),
                           help="單一來源 get_db_stats，與首頁／總覽同一計數；全市場門檻 850 檔。")
        _au_cols[1].metric("K 線筆數", display_count(_au_stats.get("total_rows")))
        _au_cols[2].metric(f"最新日K日期（{_au_date['label']}）", _au_date["latest"], help="盤中當日K為估計值，收盤後定版；與應有收盤日比較才知達標與否")
        _au_cols[3].metric("應有收盤日", _au_date["expected"], help="最近一個已收盤交易日（13:30後含當日）")
        st.caption(f"上次自動嘗試：{display_value(_au_last_attempt, missing='尚無')}｜下次預期更新："
                   f"{display_value(str(_au_now.get('next_expected_update') or '').replace('T', ' '), missing='未知')} 後開啟程式時"
                   + (f"｜目前判斷：{'；'.join(_au_now['reasons'])}" if _au_now.get("reasons") else "｜目前判斷：資料已達門檻與新鮮度"))
    except Exception as _au_exc:
        st.caption(f"自動更新狀態暫無法讀取：{_au_exc}")

    try:
        _auto_latest = AutoDataSyncEngine.get_latest_run()
        _auto_history = AutoDataSyncEngine.get_run_history(limit=20)
    except Exception as _auto_history_exc:
        _auto_latest, _auto_history = None, []
        st.warning(f"無法讀取自動同步歷史：{type(_auto_history_exc).__name__}: {_auto_history_exc}")

    _last_summary = (_auto_latest or {}).get("summary", {}) if _auto_latest else {}
    _last_prices = ((_last_summary.get("sources") or {}).get("stock_prices") or {})
    _last_dq = _last_summary.get("data_quality") or {}
    try:
        _pipeline_health = AutoDataSyncEngine.get_pipeline_health(db_path=DatabaseEngine.DEFAULT_DB_PATH)
    except Exception as _pipeline_exc:
        _pipeline_health = {"sources": [], "coverage": {}}
        st.warning(f"無法建立來源新鮮度總覽：{type(_pipeline_exc).__name__}: {_pipeline_exc}")
    _coverage = _pipeline_health.get("coverage", {}) or {}
    _auto_cols = st.columns(4)
    _auto_cols[0].metric("最近執行狀態", display_value(str((_auto_latest or {}).get("status") or "尚未執行").upper(), missing="尚未執行"))
    _auto_cols[1].metric("本次實際更新股票", display_count(_last_prices.get("updated"), suffix=" 檔"),
                         help="實際成功更新檔數；每輪上限 300 檔，實際可少於上限（如 297：失敗、無新資料或候選不足），不以 300 冒充實際。")
    _local_date = latest_date_display(_coverage.get("price_latest_date") or _last_prices.get("latest_data_date") or _last_dq.get("latest_price_date"), _expected_close_date_str())
    _auto_cols[2].metric(f"本機行情最新日期（{_local_date['label']}）", _local_date["latest"],
                         help="不含指數的最新日K；應有收盤日 " + _local_date["expected"] + "。")
    _auto_cols[3].metric("最後執行時間", display_value((_auto_latest or {}).get("finished_at") or (_auto_latest or {}).get("started_at"), missing="尚無"))

    _coverage_cols = st.columns(6)
    _coverage_cols[0].metric("名錄代碼（DISTINCT）", display_count(_coverage.get("directory_count")),
                             help="COUNT DISTINCT code；品質中心「名錄筆數（列）」為 COUNT *，定義不同。")
    _coverage_cols[1].metric("行情代碼（不含指數・有效日期）", display_count(_coverage.get("price_ticker_count")),
                             help="不含 ^ 指數且至少有一列可解析日期的代碼數；總覽「快取股票（不含指數）」含僅有無效日期列的代碼，兩者差額即該類代碼。")
    _coverage_cols[2].metric("過期／缺日期代碼", display_count(_coverage.get("price_stale_ticker_count")))
    _coverage_cols[3].metric("落後最新指數日", display_count(_coverage.get("price_lagging_benchmark_count")),
                              help="只作為檢查線索；停牌或當日無成交個股可能合法落後，不等於一定缺資料。")
    _coverage_cols[4].metric("ETF 官方分類", display_count(_coverage.get("etf_official_count")))
    _coverage_cols[5].metric("集保最新日期", display_value(_coverage.get("shareholding_latest_date"), missing="未建立"))
    if _coverage.get("price_ticker_count") is not None and _dm_stats.get("cached_tickers") is not None:
        st.caption(f"計數口徑：快取股票（不含指數，單一來源）{display_count(_dm_stats.get('cached_tickers'))} 檔；"
                   f"行情代碼（不含指數・有效日期）{display_count(_coverage.get('price_ticker_count'))} 檔；"
                   "品質中心代碼數另含指數／代理代碼。三者定義不同、非互相矛盾。")

    def _quality_metric_value(value):
        return display_count(value, missing="未知")
    st.markdown("#### 本機行情完整性（直接檢查 SQLite）")
    _stored_quality_cols = st.columns(4)
    _stored_quality_cols[0].metric("未來日期行情列", _quality_metric_value(_coverage.get("price_future_rows", 0)),
                                    help="以台北日期為基準；未來日期通常代表來源日期或時區異常，應優先處理。")
    _stored_quality_cols[1].metric("無效 OHLCV 列", _quality_metric_value(_coverage.get("price_invalid_ohlcv_rows", 0)),
                                    help="檢查缺值、非正價格、負成交量及 OHLC 高低區間關係。")
    _stored_quality_cols[2].metric("無效日期列", _quality_metric_value(_coverage.get("price_invalid_date_rows", 0)),
                                    help="依 YYYY-MM-DD 日期解析；不能解析的日期不會被算成未來日期。")
    _stored_quality_cols[3].metric("盤中估計 K 棒", _quality_metric_value(_coverage.get("price_intraday_estimate_rows", 0)),
                                    help="歷史日 K 模型應排除尚未收盤的估計棒。")
    _dup_quality_cols = st.columns(3)
    _dup_quality_cols[0].metric("重複代碼／日期群組", _quality_metric_value(_coverage.get("price_duplicate_key_groups", 0)))
    _dup_quality_cols[1].metric("重複額外列", _quality_metric_value(_coverage.get("price_duplicate_extra_rows", 0)))
    _dup_quality_cols[2].metric("行情表缺少必要欄位", display_count(len(_coverage.get("price_schema_missing_columns") or [])))
    st.caption("注意：這些是獨立診斷指標，同一列資料可能同時符合不同條件，不能把各項數字直接相加當作唯一錯誤列數。")
    if _coverage.get("price_schema_missing_columns"):
        st.warning("目前行情表缺少必要欄位：" + "、".join(display_value(c) for c in _coverage["price_schema_missing_columns"]))

    _source_health = [dict(_src, status=resolve_source_display_status(
                          _src, expected_date=_expected_close_date_str(),
                          cached_tickers=_dm_stats.get("cached_tickers")))
                      for _src in (_pipeline_health.get("sources", []) or [])]
    _state_counts = {}
    for _source in _source_health:
        _state_counts[_source.get("status", "unknown")] = _state_counts.get(_source.get("status", "unknown"), 0) + 1
    _critical_bad = sum(_state_counts.get(_state, 0) for _state in ("error", "stale", "blocked"))
    _warn_bad = sum(_state_counts.get(_state, 0) for _state in ("degraded", "due", "unknown", "running"))
    _fresh_count = int(_state_counts.get("fresh", 0))
    try:
        _unknown_etf_count = int(float(_coverage.get("etf_unknown_count") or 0))
    except (TypeError, ValueError):
        _unknown_etf_count = 0
    _health_total = max(1, len(_source_health))
    st.markdown("### 資料管線概況")
    _status_cols = st.columns(4)
    _status_cols[0].metric("正常來源", f"{_fresh_count}/{len(_source_health)}", help="新鮮度和最近成功狀態符合目前來源政策，不代表來源完整或絕對正確。")
    _status_cols[1].metric("需優先處理", f"{_critical_bad}", help="過期、同步失敗或被必要條件阻擋的來源。")
    _status_cols[2].metric("待驗證／警示", f"{_warn_bad}", help="包含待更新、未知、執行中或部分異常的來源。")
    _status_cols[3].metric("ETF 分類未知", f"{_unknown_etf_count:,}", help="未知不等於非 ETF；只有具備可追溯來源的分類才算官方確認。")
    if _critical_bad:
        st.markdown(f"<div class='tqai-health-banner critical'><strong>資料來源需要處理</strong><br>有 {_critical_bad} 個來源過期、失敗或受阻。請依下方來源卡片逐一處理；「同步成功」不等於來源資料日期已新鮮。</div>", unsafe_allow_html=True)
    elif _warn_bad:
        st.markdown(f"<div class='tqai-health-banner warning'><strong>資料來源尚未全數驗證</strong><br>有 {_warn_bad} 個來源待更新、未知或部分異常。先檢查日期口徑和失敗原因，再進行近期分析。</div>", unsafe_allow_html=True)
    else:
        st.markdown("<div class='tqai-health-banner healthy'><strong>來源狀態正常</strong><br>仍需檢查全市場覆蓋率、缺漏代碼與資料來源限制；這不是預測準確或獲利能力的證明。</div>", unsafe_allow_html=True)

    st.markdown("### 資料來源健康狀態")
    st.caption("精準度原則：最後成功同步時間 ≠ 來源資料日期。系統分開記錄來源回傳異常與最終採用資料；若來源日期倒退，會拒絕覆寫來源狀態。個股行情採 Yahoo Finance 調整後 OHLC（repair 為供應商盡力修復），適合一致口徑的歷史研究，不是交易所原始成交價或可成交委託價。")
    for _offset in range(0, len(_source_health), 3):
        _cards = st.columns(3)
        for _card_col, _source in zip(_cards, _source_health[_offset:_offset + 3]):
            _state = str(_source.get("status", "unknown")).lower()
            _state_label = source_status_label(_state)
            _source_date_text = display_value(_source.get("source_data_date"), missing="來源未提供")
            _date_semantics = display_value(_source.get("source_date_semantics"), missing="日期口徑未說明")
            _success_text = display_value(_source.get("last_success_at"), missing="尚無成功紀錄")
            _record_text = display_count(_source.get("record_count"), missing="未提供")
            _recommended = display_value(_source.get("recommended_action"), missing="檢查來源狀態")
            _provider_text = display_value(_source.get("provider"))
            _card_html = f"""<div class='tqai-source-card'>
              <div class='tqai-source-head'><div><div class='tqai-source-name'>{html_escape(str(_source.get('label') or _source.get('source_key') or '資料源'))}</div>
              <div class='tqai-source-provider'>{html_escape(_provider_text)}</div></div>
              <span class='tqai-source-pill {html_escape(_state)}'>{html_escape(_state_label)}</span></div>
              <div class='tqai-source-meta'><div><small>來源資料日期</small><strong>{html_escape(_source_date_text)}</strong></div>
              <div><small>紀錄筆數</small><strong>{html_escape(_record_text)}</strong></div>
              <div><small>最後成功同步</small><strong>{html_escape(_success_text)}</strong></div>
              <div><small>資料距今</small><strong>{html_escape(display_count(_source.get('source_age_days'), missing='未知'))} 天</strong></div></div>
              <div class='tqai-source-action'><strong>日期口徑：</strong>{html_escape(_date_semantics)}</div>
              <div class='tqai-source-action'><strong>建議下一步：</strong>{html_escape(_recommended)}</div>
              {('<div class="tqai-source-action">' + html_escape(display_value(_source.get('message'), missing='')) + '</div>') if display_value(_source.get('message'), missing='') else ''}
            </div>"""
            _card_col.markdown(_card_html, unsafe_allow_html=True)

    if _source_health:
        _source_table = pd.DataFrame([{
            "資料源": _source.get("label"), "狀態": source_status_label(_source.get("status")),
            "來源日期／口徑": _source.get("source_data_date"), "日期解讀": _source.get("source_date_semantics"), "最後嘗試": _source.get("last_attempt_at"),
            "最後成功": _source.get("last_success_at"), "距上次成功（小時）": _source.get("success_age_hours"),
            "紀錄數": _source.get("record_count"), "來源": _source.get("provider"),
            "建議": _source.get("recommended_action"), "回報": _source.get("message")
        } for _source in _source_health])
        with st.expander("查看可下載的來源診斷明細", expanded=False):
            st.dataframe(pd.DataFrame(sanitize_display_rows(_source_table.to_dict("records"))), use_container_width=True, hide_index=True)
            st.download_button("下載來源健康報告 JSON", json.dumps(_pipeline_health, ensure_ascii=False, indent=2, default=str).encode("utf-8"),
                               "tqai_source_health.json", "application/json")

    with st.expander("精準度規則與資料日期口徑", expanded=False):
        st.markdown("""
        **行情清洗規則**
        
        - 缺失或無法解析的日期、缺失／無限數值、非正價格、負成交量與不合理 OHLC 高低區間會分項計數。
        - 未來日期會排除；當日日 K 在台北時間 13:30 收盤前視為尚未收盤並排除，收盤後納入（v2.9.55）。
        - 同一代碼同一天重複時只保留最後一筆，並獨立記錄重複數，不與無效列混加。
        - 批次回應的原始異常與單檔重抓後的最終異常分開；只有最終採用資料異常才直接使行情結果降級，成功重抓則保留稽核計數。
        - 來源最新日期早於本機最新日期時拒絕寫入該次同步，避免將較舊來源結果覆蓋近期狀態。
        
        **資料解讀限制**
        
        yfinance 的 `auto_adjust=True` 會使用調整後 OHLC，適合一致口徑的歷史研究，但不等於交易所原始成交價。`repair=True` 是盡力修復，不保證資料一定正確。資料來源日期落後、停牌、無成交或來源覆蓋不足時，必須看個股實際日期與失敗清單，不能只看「最近同步成功」。
        """)

    st.markdown("### 執行資料同步")
    with st.form("auto_data_sync_form", clear_on_submit=False):
        _sync_col1, _sync_col2, _sync_col3 = st.columns([1.2, 1, 1])
        with _sync_col1:
            _sync_universe_label = st.selectbox("行情股票池", ["全市場上市／上櫃輪替", "自選追蹤清單", "本機已快取代碼"], index=0,
                help="全市場模式會按游標逐批輪替；已建立的追蹤清單會優先另行更新。興櫃不納入日 K 批量下載，因 yfinance 覆蓋不足。")
        with _sync_col2:
            _sync_max_tickers = st.select_slider("本次最多更新股票", options=[20, 40, 60, 80, 100, 150, 200, 300, 500], value=300,
                help="日常排程預設 300 檔；引擎會先選缺行情／過期標的，再依輪替游標補足名額。初次建立大量歷史資料時，可先從 40–100 檔開始。")
        with _sync_col3:
            _sync_batch_size = st.select_slider("每批代碼數", options=[5, 10, 15, 20, 30, 40, 50], value=20,
                help="批次過大可能被上游限制；批次過小則請求次數增加。")
        _sync_pause = st.select_slider("批次間隔（秒）", options=[0.0, 0.25, 0.5, 1.0, 2.0], value=0.5,
            help="在不同行情批次之間暫停，以降低上游資料源壓力；即使設定為 0，也仍使用分批請求。")
        _sync_flags1, _sync_flags2 = st.columns(2)
        with _sync_flags1:
            _sync_directory = st.checkbox("檢查／更新官方股票名錄（24 小時內成功會跳過）", value=True)
            _sync_prices = st.checkbox("下載上市／上櫃股票歷史日 K", value=True)
            _sync_benchmark = st.checkbox("更新加權指數歷史日 K", value=True)
            _sync_macro = st.checkbox("更新總經代理指標（美元、VIX、利率、商品等；6 小時內成功會跳過）", value=True)
        with _sync_flags2:
            _sync_shareholding = st.checkbox("同步 TDCC 集保持股（6 天內成功會跳過）", value=True)
            _sync_news = st.checkbox("更新追蹤清單新聞（12 小時內成功會跳過）", value=True)
            _sync_news_max = st.select_slider("本次最多調取新聞的追蹤股票", options=[5, 10, 15, 20, 30, 50], value=20)
            _sync_event = st.checkbox("回填本地事件 ETF 分類（只用現有官方證據）", value=True)
            _sync_force = st.checkbox("強制重抓名錄、總經與集保持股", value=False,
                help="不建議日常使用；會忽略來源的更新期限，但不會跳過資料驗證。")
        _sync_submit = st.form_submit_button("▶ 立即執行資料同步", type="primary", use_container_width=True)

    if _sync_submit:
        _universe = {"全市場上市／上櫃輪替": "directory", "自選追蹤清單": "watchlist", "本機已快取代碼": "cached"}[_sync_universe_label]
        _progress_bar = st.progress(0.0)
        _progress_text = st.empty()
        def _sync_progress(event):
            _message = str(event.get("message", "同步中…"))
            _progress_text.caption(_message)
            _total = int(event.get("total", 0) or 0)
            _completed = int(event.get("completed", 0) or 0)
            if _total > 0:
                _progress_bar.progress(max(0.0, min(1.0, _completed / _total)))
        with st.spinner("自動資料管線執行中；請勿同時啟動另一個同步工作…"):
            _auto_result = AutoDataSyncEngine.run(
                profile="manual", trigger_type="streamlit_ui", db_path=DatabaseEngine.DEFAULT_DB_PATH,
                project_root=os.path.dirname(os.path.abspath(__file__)), universe=_universe,
                max_tickers=int(_sync_max_tickers), batch_size=int(_sync_batch_size),
                refresh_directory=bool(_sync_directory), update_prices=bool(_sync_prices),
                update_benchmark=bool(_sync_benchmark), update_macro=bool(_sync_macro),
                update_watchlist_news=bool(_sync_news), news_max_tickers=int(_sync_news_max),
                sync_shareholding=bool(_sync_shareholding), backfill_events=bool(_sync_event),
                force=bool(_sync_force), progress=_sync_progress, request_pause_seconds=float(_sync_pause))
        st.session_state["auto_data_sync_last_ui_result"] = _auto_result
        st.rerun()

    _ui_result = st.session_state.get("auto_data_sync_last_ui_result")
    if _ui_result:
        st.markdown("### 最近一次操作結果")
        if _ui_result.get("status") == "ok":
            st.success("同步工作完成。請以各來源狀態和最終資料品質報告作為驗收依據。")
        elif _ui_result.get("status") == "busy":
            st.warning(display_value(_ui_result.get("message"), missing="已有工作執行中。"))
        elif _ui_result.get("status") == "degraded":
            st.warning("同步工作已執行，但有來源失敗、部分股票無資料或資料品質仍有警示。")
        else:
            st.error(display_value(_ui_result.get("error"), missing="同步工作未完成。"))
        _source_results = _ui_result.get("sources", {}) or {}
        _price_sync_result = _source_results.get("stock_prices", {}) if isinstance(_source_results, dict) else {}
        _quality_counts = _price_sync_result.get("source_quality_counts", {}) if isinstance(_price_sync_result, dict) else {}
        if _quality_counts:
            st.markdown("#### 最終採用行情的清洗統計")
            _quality_labels = [
                ("原始回應列", "raw_rows"), ("最終有效列", "valid_rows"), ("無效日期列", "invalid_date_rows"),
                ("數值缺失／無限值", "missing_numeric_rows"), ("OHLC 不合理", "invalid_ohlc_rows"),
                ("未來日期列", "future_dated_rows"), ("重複日期（已去重）", "duplicate_date_rows"),
                ("當日未收盤（排除）", "partial_current_day_rows"), ("缺必要欄位列", "required_columns_missing_rows"),
                ("缺必要欄位回應", "required_columns_missing_responses"),
            ]
            for _quality_start in range(0, len(_quality_labels), 4):
                _qcols = st.columns(4)
                for _qcol, (_qlabel, _qkey) in zip(_qcols, _quality_labels[_quality_start:_quality_start + 4]):
                    _qcol.metric(_qlabel, display_count(_quality_counts.get(_qkey)))
            _final_bad = int(_price_sync_result.get("final_quality_anomaly_rows", _price_sync_result.get("invalid_source_rows", 0)) or 0)
            _batch_counts = _price_sync_result.get("batch_quality_counts", {}) or {}
            _batch_bad = sum(int(_batch_counts.get(k, 0) or 0) for k in ("invalid_date_rows", "missing_numeric_rows", "invalid_ohlc_rows", "future_dated_rows", "duplicate_date_rows", "required_columns_missing_rows"))
            _batch_schema_bad = int(_batch_counts.get("required_columns_missing_responses", 0) or 0)
            _fallback_attempts = int(_price_sync_result.get("single_symbol_fallback_attempts", 0) or 0)
            if _fallback_attempts:
                st.caption(f"單檔品質重試：嘗試 {_fallback_attempts} 檔，選用較佳結果 {int(_price_sync_result.get('single_symbol_fallback_recovered', 0) or 0)} 檔；沒有改善的重試 {int(_price_sync_result.get('single_symbol_fallback_failed', 0) or 0)} 檔。")
            if _price_sync_result.get("quality_recovered_by_fallback") and _final_bad == 0:
                st.success(f"單檔重抓已恢復批次回應品質：原始批次異常計數 {_batch_bad}，最終採用資料異常列 {_final_bad}。原始異常仍保留在報告中供稽核。")
            elif _final_bad:
                st.warning(f"最終採用資料仍有 {_final_bad} 項來源列異常；請查看失敗代碼及完整 JSON，不要直接把結果用於近期交易。")
            elif _batch_bad or _batch_schema_bad:
                st.info(f"批次來源曾出現異常（列異常 {_batch_bad}、缺必要欄位回應 {_batch_schema_bad} 次）；請分辨單檔重試是否已恢復，原始計數保留供稽核。")
            _basis = _price_sync_result.get("price_basis") or {}
            if _basis:
                st.caption(f"價格基礎：{display_value(_basis.get('provider'))}；auto_adjust={display_value(_basis.get('auto_adjust'))}；repair={display_value(_basis.get('repair'))}。{display_value(_basis.get('meaning'), missing='')}")
        if _source_results:
            _source_rows = []
            for _source_name, _source_result in _source_results.items():
                if not isinstance(_source_result, dict):
                    continue
                _source_rows.append({"資料源": _source_name, "狀態": source_status_label(_source_result.get("status")),
                    "更新筆數／股票數（實際）": next((_source_result[k] for k in ("updated", "rows", "raw_rows", "record_count") if _source_result.get(k) is not None), None),
                    "本次補更新缺漏／過期": _source_result.get("stale_selected"),
                    "待更新候選數": _source_result.get("stale_candidate_count"),
                    "失敗數": len(_source_result.get("failed") or []) if isinstance(_source_result.get("failed"), list) else None,
                    "最新資料日期": _source_result.get("latest_data_date") or _source_result.get("source_data_date"),
                    "說明": _source_result.get("message") or _source_result.get("reason") or _source_result.get("error")})
            if _source_rows:
                st.dataframe(pd.DataFrame(sanitize_display_rows(_source_rows)), use_container_width=True, hide_index=True)
                st.caption("更新筆數／股票數為實際成功數；每輪上限 300 檔，實際少於上限（如 297）代表失敗／無新資料／候選不足，不以 300 冒充。缺項＝來源未提供該欄位。")
        _failed_tickers = _price_sync_result.get("failed", []) if isinstance(_price_sync_result, dict) else []
        if _failed_tickers:
            with st.expander(f"查看行情失敗／拒絕寫入代碼（{len(_failed_tickers)} 檔）", expanded=True):
                _failed_df = pd.DataFrame(sanitize_display_rows(_failed_tickers))
                st.dataframe(_df_display(_failed_df), use_container_width=True, hide_index=True)
                st.download_button("下載失敗代碼 CSV", _failed_df.to_csv(index=False).encode("utf-8-sig"),
                                   "tqai_failed_price_tickers.csv", "text/csv")
        with st.expander("查看完整同步結果 JSON"):
            st.caption("技術 JSON 稽核區：null＝缺項/未知，保留原始值供稽核。")
            st.json(_ui_result)

    st.markdown("### Windows 排程設定")
    st.markdown("排程會更新官方名錄、輪替式個股日 K、加權指數、總經代理指標，以及到期的 TDCC 集保持股與追蹤清單新聞；事件 ETF 分類只回填本地研究資料。請先完成依賴安裝，再用 PowerShell 執行專案根目錄內的 `安裝每日資料同步排程.ps1`。預設於每個工作日 19:15 執行，單次最多更新 300 檔、每批 20 檔並間隔 0.5 秒、最多調取 20 檔追蹤清單新聞；電腦需要開機且目前使用者已登入。")
    st.code("Set-ExecutionPolicy -Scope Process Bypass\n.\\安裝每日資料同步排程.ps1\n\n# 手動觸發已建立的排程\nStart-ScheduledTask -TaskName 'TQAI-Pro-AutoDataSync'\n\n# 查詢最近執行結果\nGet-ScheduledTaskInfo -TaskName 'TQAI-Pro-AutoDataSync'", language="powershell")
    st.caption("更簡單的方式：在 Windows 直接雙擊 `安裝資料同步排程.bat`；要停用時雙擊 `移除資料同步排程.bat`。")
    st.caption("預設每晚最多處理 300 檔，先更新缺行情或過期代碼，再以輪替游標公平涵蓋其餘股票。每批之間暫停 0.5 秒，不會一次對全市場發出數千個個別請求。當名錄含約 2,000 檔時，完整輪替仍需要多次執行；自選清單模式可用於更頻繁地更新主要追蹤股票。")

    st.markdown("### 最近 20 次同步紀錄")
    if _auto_history:
        _history_rows = []
        for _run in _auto_history:
            _sum = _run.get("summary", {}) or {}
            _price = ((_sum.get("sources") or {}).get("stock_prices") or {})
            _history_rows.append({"開始時間": _run.get("started_at"), "完成時間": _run.get("finished_at"),
                "觸發方式": _run.get("trigger_type"), "模式": _run.get("profile"), "狀態": _run.get("status"),
                "更新股票數（實際）": _price.get("updated"), "失敗股票數": len(_price.get("failed") or []) if isinstance(_price.get("failed"), list) else None,
                "資料品質": (_sum.get("data_quality") or {}).get("status"), "Run ID": _run.get("run_id")})
        _history_rows = sanitize_display_rows(_history_rows)
        st.dataframe(_df_display(pd.DataFrame(_history_rows)), use_container_width=True, hide_index=True)
        st.download_button("下載最近同步紀錄 CSV", pd.DataFrame(_history_rows).to_csv(index=False).encode("utf-8-sig"),
                           "tqai_auto_sync_history.csv", "text/csv")
    else:
        st.info("目前尚無自動資料同步紀錄。可先按上方按鈕執行一次，或安裝 Windows 排程。")

# v2.9.41 全站頁尾免責與資料來源（法遵建議）
st.markdown("---")
st.caption(
    "⚠️ 免責聲明：TQAI 為個人研究工具，非投資顧問事業，所有分數、條件與回測"
    "皆為歷史資料的狀態描述與研究結果，不構成投資建議或買賣候選，過去績效不保證未來。"
    "資料來源：TWSE/TPEx 公開資料、TDCC 集保、Yahoo Finance；調整後價格非實際成交價。"
    "投資前請自行查證並評估風險。"
)
