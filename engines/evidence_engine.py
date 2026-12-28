import pandas as pd
import numpy as np

from engines.signal_conditions import canonical_frame, judge_at


class EvidenceEngine:
    """
    🧾 Evidence Engine 證據引擎 + Confidence Engine 信心模型

    把 Judge Agent 的單一 趨勢強度指數 拆解成「看得到的證據」：
      1. evidence_list   : 每一筆訊號至少 3 個有星等(★)的證據，含多/空/風險極性
      2. confidence_pct   : 模型對目前判斷的信心程度（多空證據是否一致、強度是否足夠）
      3. data_quality_pct : 計算當下指標所用資料的完整度（避免假訊號建立在缺值資料上）

    設計理念對應規劃文件：
        趨勢強度指數 90 / Confidence 84% / 資料品質 95%
    """

    # 用來檢查資料完整度的核心欄位
    _REQUIRED_COLS = [
        "close", "atr_14", "ema_8", "sma_20", "sma_60", "sma_200",
        "macd_hist", "rsi_14", "k_9", "d_9", "rvol",
        "volatility_ratio", "obv", "obv_sma",
    ]

    @staticmethod
    def _stars(value, breakpoints):
        """依數值大小，將證據強度映射為 1~5 顆星"""
        stars = 1
        for bp in breakpoints:
            if value >= bp:
                stars += 1
        return int(np.clip(stars, 1, 5))

    # ==========================================
    # 1. 主要進入點：對整張 df 計算證據相關欄位
    # ==========================================
    @staticmethod
    def add_evidence(df: pd.DataFrame):
        # 重複欄位名時 df[col] 回 DataFrame 會讓後續運算崩潰/歧義，留第一欄
        df = df.loc[:, ~df.columns.duplicated()].copy()

        # ---- 資料品質：以 _REQUIRED_COLS 全集為分母（v2.9.70-D）----
        # 舊版只算「存在欄位」的非缺值比例，整欄缺失反而品質 100，
        # 假訊號建立在缺欄資料上仍顯示滿分。缺欄每列計 0 分扣分；
        # 欄位存在但值缺失／非數值同樣扣分。
        missing_cols = [col for col in EvidenceEngine._REQUIRED_COLS
                        if col not in df.columns]
        present = pd.DataFrame(index=df.index)
        for col in EvidenceEngine._REQUIRED_COLS:
            if col in df.columns:
                present[col] = pd.to_numeric(df[col], errors="coerce").notna()
            else:
                present[col] = False
        completeness = present.mean(axis=1) * 100 if len(df) else pd.Series(dtype=float)
        # 近 5 筆滾動平均，避免單一筆雜訊造成品質分數震盪
        df["data_quality_pct"] = completeness.rolling(5, min_periods=1).mean().clip(0, 100)
        df["data_quality_missing_cols"] = ", ".join(missing_cols)

        # ---- 多空證據強度評分（用於信心模型） ----
        # 缺欄／缺值不得以中性 50 冒充共識：該分量計 0。
        def _score_col(name):
            if name not in df.columns:
                return pd.Series(np.nan, index=df.index, dtype=float)
            return pd.to_numeric(df[name], errors="coerce")

        bull_score = _score_col("bull_score")
        bear_score = _score_col("bear_score")
        ai_score = _score_col("ai_score")

        # 多空雙方共識程度：bull_score 與 (100 - bear_score) 越接近，代表兩個 Agent 看法一致 → 信心越高
        agreement = (100 - (bull_score - (100 - bear_score)).abs()).fillna(0).clip(0, 100)

        # 趨勢強度指數 越極端（接近 0 或 100），代表判斷越果斷 → 信心加分；越接近 50（曖昧不明）→ 信心扣分
        decisiveness = ((ai_score - 50).abs() * 2).fillna(0).clip(0, 100)

        raw_confidence = (agreement * 0.5) + (decisiveness * 0.3) + (df["data_quality_pct"] * 0.2)
        # v2.9.70-D：信心不得超過資料品質——品質低時信心有上限，
        # 缺欄扣分後不可能再出現品質／信心雙 100 的假訊號。
        df["confidence_pct"] = np.minimum(raw_confidence.clip(0, 100),
                                          df["data_quality_pct"])

        df["confidence_label"] = np.select(
            [df["confidence_pct"] >= 80, df["confidence_pct"] >= 55],
            ["🟢 高信心", "🟡 中性信心"],
            default="🔴 低信心（證據分歧或資料不足）",
        )

        return df

    # ==========================================
    # 2. 取得單一時間點（預設最新一筆）的證據清單
    # ==========================================
    @staticmethod
    def get_evidence_list(df: pd.DataFrame, idx: int = -1):
        # v2.9.70：與 13 條件同一判定來源（signal_conditions.judge_at）與
        # 同一列序（canonical_frame：日期排序、同日留最後一列）。
        # 舊版 prev=df.iloc[idx-1] 在 idx=0 時繞回最後一列（未來資料），
        # 未排序/重複日期時 prev 也不是前一交易列，造成證據與 13 條件矛盾。
        cdf = canonical_frame(df)
        if len(cdf) == 0:
            return []
        pos = idx if idx >= 0 else len(cdf) + idx
        if pos < 0 or pos >= len(cdf):
            raise IndexError(f"get_evidence_list idx {idx} out of range")
        row = cdf.iloc[pos]
        prev = cdf.iloc[pos - 1] if pos > 0 else None
        judged = judge_at(cdf, pos)

        def val(col, default=np.nan):
            if col not in row.index:
                return default
            return pd.to_numeric(pd.Series([row[col]]), errors="coerce").iloc[0]

        def prev_val(col, default=np.nan):
            if prev is None or col not in prev.index:
                return default
            return pd.to_numeric(pd.Series([prev[col]]), errors="coerce").iloc[0]

        evidence = []

        def add(label, active, stars, polarity, detail=""):
            if active:
                evidence.append({
                    "label": label,
                    "stars": int(stars),
                    "polarity": polarity,   # "bull" | "bear" | "risk"
                    "detail": detail,
                })

        close = val("close")
        atr = val("atr_14", np.nan)

        # --- 多頭證據 ---
        macd_hist = val("macd_hist")
        macd_prev = prev_val("macd_hist")
        if pd.notna(macd_hist):
            _macd_note = ("由負翻正（今日翻紅）" if judged.get("MACD翻紅")
                          else "持續放大" if pd.notna(macd_prev) and macd_hist > macd_prev
                          else "柱狀體為正（狀態，非今日翻紅）")
            add("MACD 動能轉強", macd_hist > 0,
                EvidenceEngine._stars(abs(macd_hist) / (atr + 1e-9) * 100, [1, 3, 6, 10]),
                "bull", f"柱狀體 {macd_hist:.3f}，{_macd_note}")

        rvol = val("rvol")
        if pd.notna(rvol):
            add("成交量明顯放大 (RVOL)", rvol > 1.3,
                EvidenceEngine._stars(rvol, [1.3, 1.6, 2.0, 3.0]),
                "bull", f"相對量能 {rvol:.2f} 倍")

        sma_60 = val("sma_60")
        if judged.get("站上季線") is not None:
            add("站上季線 (60MA)", judged["站上季線"],
                EvidenceEngine._stars((close - sma_60) / sma_60 * 100, [1, 3, 6, 10]),
                "bull", f"乖離 {((close - sma_60) / sma_60 * 100):.1f}%")

        k9, d9 = val("k_9"), val("d_9")
        if judged.get("KD黃金交叉") is not None:
            add("KD 黃金交叉", judged["KD黃金交叉"], 4, "bull", f"K={k9:.1f} D={d9:.1f}（今日交叉）")

        obv, obv_sma = val("obv"), val("obv_sma")
        if pd.notna(obv) and pd.notna(obv_sma):
            add("OBV 資金流入 (能量潮走高)", obv > obv_sma, 3, "bull")

        # --- MTM 動量指標與寶塔線（v2.8 新增，見 indicator_engine.py 說明） ---
        # ⚠️ 沿用選股學院文件對 MTM 的提醒：訊號在0上下反覆穿越、雜訊多，
        # 這裡只把「動能由負轉正/由正轉負」這種相對明確的反轉時刻列為證據，
        # 不是每天都會觸發，且僅供輔助參考，不單獨構成買賣依據。
        mtm = val("mtm")
        mtm_prev = prev_val("mtm")
        if pd.notna(mtm) and pd.notna(mtm_prev) and pd.notna(atr) and atr > 0:
            add("MTM動能由負轉正 (動能反轉向上)", (mtm > 0) and (mtm_prev <= 0),
                EvidenceEngine._stars(abs(mtm) / (atr + 1e-9) * 100, [1, 3, 6, 10]),
                "bull", f"MTM={mtm:.2f}")
            add("MTM動能由正轉負 (動能反轉向下)", (mtm < 0) and (mtm_prev >= 0),
                EvidenceEngine._stars(abs(mtm) / (atr + 1e-9) * 100, [1, 3, 6, 10]),
                "bear", f"MTM={mtm:.2f}")

        # ⚠️ 沿用選股學院文件對寶塔線的提醒：這是落後指標，翻紅/翻黑代表
        # 「趨勢已經確立」而非預測轉折，訊號會比真正的反轉點慢，僅供
        # 輔助參考。這裡只在「當天剛翻轉」時列為證據，不是整段紅/黑期間
        # 每天都顯示，避免同一個事件被重複列入證據清單。
        # bool(np.nan) 為 True：缺值不得誤報翻轉，只認明確 True/1
        def _flag(col):
            raw = row[col] if col in row.index else False
            return raw is True or raw == 1 or str(raw).strip().lower() == "true"
        add("寶塔線翻紅 (趨勢向上確立)", _flag("pagoda_flip_up"), 3, "bull")
        add("寶塔線翻黑 (趨勢向下確立)", _flag("pagoda_flip_down"), 3, "bear")

        rsi = val("rsi_14")
        if pd.notna(rsi):
            add("RSI 強勢區", rsi > 55, EvidenceEngine._stars(rsi, [55, 60, 65, 70]), "bull", f"RSI={rsi:.1f}")
            add("RSI 弱勢區", rsi < 45, EvidenceEngine._stars(100 - rsi, [55, 60, 65, 70]), "bear", f"RSI={rsi:.1f}")

        # --- 空頭 / 風險證據 ---
        ema_8 = val("ema_8")
        if pd.notna(ema_8) and pd.notna(close):
            add("短均線蓋頭 (跌破 EMA8)", close < ema_8,
                EvidenceEngine._stars((ema_8 - close) / ema_8 * 100, [1, 3, 6, 10]),
                "bear", f"乖離 {((close - ema_8) / ema_8 * 100):.1f}%")

        if judged.get("KD死亡交叉") is not None:
            add("KD 死亡交叉", judged["KD死亡交叉"], 4, "bear", f"K={k9:.1f} D={d9:.1f}（今日交叉）")

        if judged.get("跌破年線") is not None:
            add("跌破年線 (200MA)", judged["跌破年線"], 5, "bear", "長線多頭結構轉弱")

        if pd.notna(sma_60) and pd.notna(close):
            bias_60 = (close - sma_60) / sma_60 * 100
            add("乖離過大／均值回歸風險", abs(bias_60) > 15,
                EvidenceEngine._stars(abs(bias_60), [15, 20, 25, 30]),
                "risk", f"季線乖離 {bias_60:.1f}%")

        vol_ratio = val("volatility_ratio")
        if pd.notna(vol_ratio):
            _vol_series = pd.to_numeric(cdf["volatility_ratio"], errors="coerce")
            vol_mean = _vol_series.iloc[max(0, pos - 60):pos].mean() if pos > 0 else np.nan
            if pd.notna(vol_mean) and vol_mean > 0:
                add("波動率異常放大", vol_ratio > vol_mean * 1.3,
                    EvidenceEngine._stars(vol_ratio / vol_mean, [1.3, 1.6, 2.0, 2.5]),
                    "risk", f"目前波動率為均值的 {vol_ratio / vol_mean:.1f} 倍")

        # 依星等排序（強證據優先），同星等則多頭優先顯示
        polarity_order = {"bull": 0, "bear": 1, "risk": 2}
        evidence.sort(key=lambda e: (-e["stars"], polarity_order.get(e["polarity"], 9)))
        return evidence