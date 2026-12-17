"""engines/kzone_chart.py — 多子圖同步 K 線圖（v2.9.28）

借鏡 Darvish K-Zone 的閱讀體驗：價格/量/MACD/KD/RSI/分數上下堆疊，
共用時間軸、同步十字線（hovermode=x unified），子圖可開關、上限 6 個。
法人買賣超需籌碼資料源，欄位存在才顯示，不編造。
"""
import plotly.graph_objects as go
from plotly.subplots import make_subplots

PANELS = ["成交量", "外資", "投信", "自營商", "MACD", "KD", "RSI", "分數", "OBV"]
MAX_PANELS = 6


def build_kzone_figure(df, panels=None, title=""):
    panels = [p for p in (panels or ["成交量", "MACD", "KD"]) if p in PANELS][:MAX_PANELS]
    rows = 1 + len(panels)
    heights = [0.5] + [0.5 / max(len(panels), 1)] * len(panels) if panels else [1.0]
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True,
                        vertical_spacing=0.02, row_heights=heights,
                        subplot_titles=["價格"] + panels)
    x = df["date"]
    fig.add_trace(go.Candlestick(x=x, open=df["open"], high=df["high"],
                                 low=df["low"], close=df["close"], name="K線"), row=1, col=1)
    for col, name, color in [("sma_20", "MA20", "#ffcc00"), ("sma_60", "MA60", "#ff66cc"),
                             ("bb_upper", "BB上", "rgba(150,150,255,0.5)"),
                             ("bb_lower", "BB下", "rgba(150,150,255,0.5)")]:
        if col in df.columns:
            fig.add_trace(go.Scatter(x=x, y=df[col], name=name, mode="lines",
                                     line=dict(color=color, width=1)), row=1, col=1)
    if "marker" in df.columns:
        _b = df[df["marker"] == "B"]
        _s = df[df["marker"] == "S"]
        if len(_b):
            fig.add_trace(go.Scatter(x=_b["date"], y=_b["low"] * 0.98, mode="markers+text",
                                     text=["B"] * len(_b), textposition="bottom center",
                                     marker=dict(symbol="triangle-up", size=14, color="#38bdf8"),
                                     name="趨勢轉強 B"), row=1, col=1)
        if len(_s):
            fig.add_trace(go.Scatter(x=_s["date"], y=_s["high"] * 1.02, mode="markers+text",
                                     text=["S"] * len(_s), textposition="top center",
                                     marker=dict(symbol="triangle-down", size=14, color="#fb923c"),
                                     name="趨勢轉弱 S"), row=1, col=1)
    for i, panel in enumerate(panels, start=2):
        if panel == "成交量":
            colors = ["#e74c3c" if c >= o else "#2ecc71" for c, o in zip(df["close"], df["open"])]
            fig.add_trace(go.Bar(x=x, y=df["volume"], name="成交量",
                                 marker_color=colors), row=i, col=1)
        elif panel in ("外資", "投信", "自營商"):
            _col = {"外資": "foreign_net", "投信": "trust_net", "自營商": "dealer_net"}[panel]
            if _col in df.columns:
                _vals = df[_col].fillna(0)
                _colors = ["#e74c3c" if v >= 0 else "#2ecc71" for v in _vals]
                fig.add_trace(go.Bar(x=x, y=_vals / 1000, name=f"{panel}買賣超(千股)",
                                     marker_color=_colors), row=i, col=1)
                fig.add_hline(y=0, line_dash="dot", row=i, col=1)
        elif panel == "MACD" and "macd_hist" in df.columns:
            fig.add_trace(go.Bar(x=x, y=df["macd_hist"], name="MACD柱"), row=i, col=1)
            fig.add_trace(go.Scatter(x=x, y=df["macd_dif"], name="DIF", mode="lines"), row=i, col=1)
            fig.add_trace(go.Scatter(x=x, y=df["macd_dea"], name="DEA", mode="lines"), row=i, col=1)
        elif panel == "KD" and "k_9" in df.columns:
            fig.add_trace(go.Scatter(x=x, y=df["k_9"], name="K", mode="lines"), row=i, col=1)
            fig.add_trace(go.Scatter(x=x, y=df["d_9"], name="D", mode="lines"), row=i, col=1)
            fig.add_hline(y=80, line_dash="dot", row=i, col=1)
            fig.add_hline(y=20, line_dash="dot", row=i, col=1)
        elif panel == "RSI" and "rsi_14" in df.columns:
            fig.add_trace(go.Scatter(x=x, y=df["rsi_14"], name="RSI14", mode="lines"), row=i, col=1)
            fig.add_hline(y=70, line_dash="dot", row=i, col=1)
            fig.add_hline(y=30, line_dash="dot", row=i, col=1)
        elif panel == "分數":
            if "ai_score" in df.columns:
                fig.add_trace(go.Scatter(x=x, y=df["ai_score"], name="ai_score（狀態）",
                                         mode="lines"), row=i, col=1)
            if "trend_score" in df.columns:
                fig.add_trace(go.Scatter(x=x, y=df["trend_score"], name="trend_score（驗證中）",
                                         mode="lines"), row=i, col=1)
            fig.add_hline(y=70, line_dash="dot", row=i, col=1)
            fig.add_hline(y=45, line_dash="dot", row=i, col=1)
        elif panel == "OBV" and "obv" in df.columns:
            fig.add_trace(go.Scatter(x=x, y=df["obv"], name="OBV", mode="lines"), row=i, col=1)
            if "obv_sma" in df.columns:
                fig.add_trace(go.Scatter(x=x, y=df["obv_sma"], name="OBV均線", mode="lines"), row=i, col=1)
    fig.update_layout(template="plotly_dark", height=380 + 150 * len(panels),
                      title=title, hovermode="x unified",
                      xaxis_rangeslider_visible=False,
                      margin=dict(l=20, r=20, t=40, b=20),
                      legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1))
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    return fig
