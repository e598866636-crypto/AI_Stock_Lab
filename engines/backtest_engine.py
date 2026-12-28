import pandas as pd
import numpy as np


class BacktestEngine:
    """
    📈 回測引擎 (Backtest Engine)

    ⚠️ 修正說明（v2.6）：
    1. 【回測循環邏輯】原本進出場門檻（ai_score >= 70 / <= 45）與 StrategyEngine 顯示
       給使用者看的「操作建議」門檻完全相同 —— 這代表回測只是在覆誦訊號定義本身，
       不構成獨立驗證。這裡把進出場門檻改為可傳入參數（entry_threshold /
       exit_score_threshold），並允許回測時使用跟顯示邏輯不同的組合，同時把
       這件事在 summary 裡明講出來（'note' 欄位），避免使用者誤以為這是嚴謹的
       樣本外驗證。
    2. 【風控斷點未被使用】原本完全忽略 StrategyEngine 算出的 ATR 參考停損/停利，只靠
       ai_score 掉到 45 以下才出場 —— 跟前端展示的「風險預算試算」是兩套邏輯。
       現在參考停損（stop_loss）／停利（target_1）會用當日 High/Low 觸價判斷，
       優先於 ai_score 出場，是主要風控機制。
    3. 【同根 K 棒撮合】原本訊號當天用同一根 K 棒的收盤價成交，等於用「已經知道
       當天收盤」的價格去執行「當天才產生」的訊號，不符合實際下單流程。改為
       訊號隔日以開盤價撮合（execution lag = 1 bar）。
    4. 【交易成本】原本完全沒扣手續費與證交稅，報酬率與勝率系統性虛高。加入
       可調的買賣手續費與賣出證交稅（預設近似台股實際稅費）。
    5. 【全倉進出】原本每筆訊號都全倉買賣，沒有部位控管；加入 position_size_pct
       參數，預設保留 1.0（全倉）以維持相容，但讓使用者可以調整。
    6. 名稱更正：這是「樣本內回測 (In-Sample Backtest)」，不是 Walk-Forward
       樣本外驗證，兩者意義不同，避免誤導。

    ⚠️ 修正說明（v2.9.7 新增，專業投資角度覆核後補上）：
    7. 【流動性/參與率未被檢查】原本回測完全沒有檢查「這筆交易的部位，
       相對當天實際成交量，會不會大到不切實際」——一個策略如果績效主要
       靠幾筆「買進部位遠超過當天真實成交量」的交易撐起來，這種績效在
       真實市場根本不可能被完整執行（大單會嚴重推高買進成本、甚至找不到
       對手盤），屬於回測常見的「流動性幻覺」偏誤。這裡在每筆買進成交時
       額外記錄「參與率」（買進股數 / 當天成交量），並在 summary 統計
       參與率過高（預設>10%，機構實務上常見的單日參與率警戒線，非監管
       硬性規定）的交易筆數與比例，讓使用者知道這個回測績效有多少比例
       建立在不切實際的成交假設上——不會自動調整撮合結果或報酬率，只做
       如實揭露，避免使用者誤信一個「其實無法真實執行」的高報酬率策略。
    """

    @staticmethod
    def _safe_float(value):
        if isinstance(value, (pd.Series, np.ndarray, list)):
            return float(value[0]) if len(value) else float("nan")
        return float(value)

    @staticmethod
    def run_backtest(
        df: pd.DataFrame,
        initial_capital: float = 100000,
        entry_threshold: float = 70,
        exit_score_threshold: float = 45,
        use_atr_exit: bool = True,
        position_size_pct: float = 1.0,
        buy_fee_pct: float = 0.1425 / 100,
        sell_fee_pct: float = 0.1425 / 100,
        sell_tax_pct: float = None,  # None=依 instrument_type：個股0.3%/股票型ETF0.1%
        execution_lag: int = 1,
        max_participation_pct: float = 10.0,
        slippage_bps: float = 5.0,  # v2.9.87 預設 5bps（原 0 低估成本）
        instrument_type: str = "stock",  # stock|etf，決定預設證交稅
        assume_limit_lock_unfilled: bool = True,
        limit_pct: float = 0.10,
        limit_tolerance_pct: float = 0.5,
    ):
        """
        執行樣本內回測（非樣本外 Walk-Forward 驗證）。

        參數：
            entry_threshold      進場門檻（ai_score 高於此值觸發買進意圖）
            exit_score_threshold 訊號面出場門檻（ai_score 低於此值觸發賣出意圖，
                                  次於 ATR 參考停損停利）
            use_atr_exit         是否啟用 stop_loss / target_1 觸價出場（建議開啟，
                                  這是修正前版本完全缺漏的風控機制）
            position_size_pct    每次進場動用的資金比例（1.0 = 全倉）
            buy_fee_pct/sell_fee_pct/sell_tax_pct  交易成本（預設近似台股實際費率）
            execution_lag        訊號產生後延遲幾根 K 棒才成交（預設 1 根，
                                  用「隔日開盤價」成交，避免用同根K棒收盤價
                                  撮合當天才產生的訊號）
            max_participation_pct  v2.9.7 新增。買進成交量佔當天真實成交量的
                                  百分比門檻，超過此門檻的買進會被記錄為
                                  「參與率過高」（見 class docstring 的
                                  v2.9.7 說明），僅供揭露統計，不影響實際
                                  撮合價格與報酬率計算。若 df 沒有 volume
                                  欄位，這項檢查會被跳過。
        """
        if not isinstance(df, pd.DataFrame):
            raise TypeError("BacktestEngine 的 df 必須是 pandas.DataFrame。")
        if not np.isfinite(initial_capital) or initial_capital <= 0:
            raise ValueError("initial_capital 必須是大於 0 的有限數值。")
        if not np.isfinite(position_size_pct) or not (0 < position_size_pct <= 1):
            raise ValueError("position_size_pct 必須大於 0 且不超過 1。")
        for fee_name, fee_value in (("buy_fee_pct", buy_fee_pct),
                                    ("sell_fee_pct", sell_fee_pct),
                                    ("sell_tax_pct", 0.0 if sell_tax_pct is None else sell_tax_pct)):
            if not np.isfinite(fee_value) or fee_value < 0:
                raise ValueError(f"{fee_name} 必須是大於或等於 0 的有限數值。")
        if isinstance(execution_lag, bool) or not isinstance(execution_lag, (int, np.integer)) or execution_lag < 1:
            raise ValueError("execution_lag 必須是大於或等於 1 的整數。")
        if not np.isfinite(max_participation_pct) or max_participation_pct < 0:
            raise ValueError("max_participation_pct 必須是大於或等於 0 的有限數值。")
        if not np.isfinite(slippage_bps) or slippage_bps < 0:
            raise ValueError("slippage_bps 必須是大於或等於 0 的有限數值。")
        if not np.isfinite(limit_pct) or not (0 < limit_pct < 1):
            raise ValueError("limit_pct 必須介於 0 與 1 之間。")
        if not np.isfinite(limit_tolerance_pct) or limit_tolerance_pct < 0:
            raise ValueError("limit_tolerance_pct 必須是大於或等於 0 的有限數值。")
        if instrument_type not in ("stock", "etf"):
            raise ValueError("instrument_type 必須是 'stock' 或 'etf'。")
        if sell_tax_pct is None:
            sell_tax_pct = 0.10 / 100 if instrument_type == "etf" else 0.30 / 100
        slippage = slippage_bps / 10000.0  # v2.9.25：買進加價、賣出減價
        if df.empty:
            raise ValueError("回測資料為空：請確認行情下載、日期範圍及上游篩選條件；未產生回測績效。")

        df = df.copy()
        required_cols = ['date', 'close', 'open', 'high', 'low', 'ai_score']
        for col in required_cols:
            if col not in df.columns:
                raise ValueError(f"BacktestEngine 需要欄位 '{col}'，請確認上游 pipeline 已完整執行。")

        parsed_dates = pd.to_datetime(df['date'], errors='coerce')
        if parsed_dates.isna().any():
            raise ValueError("BacktestEngine 的 date 欄位包含空值或無法解析的日期。")
        df['date'] = parsed_dates
        for col in ['open', 'high', 'low', 'close']:
            df[col] = pd.to_numeric(df[col], errors='coerce')
            values = df[col].to_numpy(dtype=float)
            if not np.isfinite(values).all() or (values <= 0).any():
                raise ValueError(f"BacktestEngine 的 {col} 欄位必須全部是大於 0 的有限數值。")
        df['ai_score'] = pd.to_numeric(df['ai_score'], errors='coerce')
        if (df['high'] < df['low']).any():
            raise ValueError("行情資料錯誤：high 不可小於 low。")
        if ((df['open'] < df['low']) | (df['open'] > df['high']) |
                (df['close'] < df['low']) | (df['close'] > df['high'])).any():
            raise ValueError("行情資料錯誤：open/close 必須落在 low 與 high 之間。")
        df = df.sort_values('date').reset_index(drop=True)
        n = len(df)

        capital = initial_capital
        position = 0.0
        holding = False
        buy_price = 0.0
        position_cost_basis = 0.0  # 進場投入的資金（含買進手續費）
        entry_stop = np.nan
        entry_target = np.nan
        pending_signal = None  # (action, reason, signal_index)
        trades = []
        unfilled_trades = []
        equity_curve = []
        exit_reason_pending = None

        def _limit_locked(idx, direction):
            # v2.9.76：漲跌停鎖死未成交假設。一字板（高=低）且漲跌幅接近
            # 漲跌停幅度時，視為排隊未成交；僅近似判斷，實際撮合依委託順序。
            if not assume_limit_lock_unfilled or idx <= 0:
                return False
            prev_close = BacktestEngine._safe_float(df.iloc[idx - 1]['close'])
            cur = df.iloc[idx]
            hi = BacktestEngine._safe_float(cur['high']); lo = BacktestEngine._safe_float(cur['low'])
            cl = BacktestEngine._safe_float(cur['close'])
            if prev_close <= 0 or hi > lo * 1.0005:
                return False
            move_pct = (cl / prev_close - 1) * 100
            tol = limit_tolerance_pct
            if direction == 'up':
                return move_pct >= limit_pct * 100 - tol
            return move_pct <= -(limit_pct * 100 - tol)

        for i in range(n):
            row = df.iloc[i]
            current_date = row['date']
            o = BacktestEngine._safe_float(row['open'])
            h = BacktestEngine._safe_float(row['high'])
            l = BacktestEngine._safe_float(row['low'])
            c = BacktestEngine._safe_float(row['close'])
            score = BacktestEngine._safe_float(row['ai_score'])

            # ---- 先處理延遲成交：昨天(或更早)產生的訊號，今天用開盤價撮合 ----
            if pending_signal is not None:
                action, reason, signal_index = pending_signal
                # execution_lag 是實際等待的 K 棒數，不只是風控欄位的回看偏移。
                if i - signal_index >= execution_lag:
                    if action == 'buy' and not holding and _limit_locked(i, 'up'):
                        unfilled_trades.append({'type': 'Buy', 'date': current_date,
                            'reason': 'limit_up_locked_unfilled', 'signal_reason': reason})
                    elif action == 'buy' and not holding:
                        fill_price = o * (1 + slippage)
                        invest_capital = capital * position_size_pct
                        fee = invest_capital * buy_fee_pct
                        net_capital = invest_capital - fee
                        position = net_capital / fill_price
                        capital -= invest_capital
                        buy_price = fill_price
                        position_cost_basis = invest_capital
                        holding = True
                        entry_stop = BacktestEngine._safe_float(df.iloc[signal_index].get('stop_loss', np.nan)) \
                            if 'stop_loss' in df.columns else np.nan
                        entry_target = BacktestEngine._safe_float(df.iloc[signal_index].get('target_1', np.nan)) \
                            if 'target_1' in df.columns else np.nan
                        # v2.9.7 新增：參與率揭露（見 class docstring 說明），
                        # 用「撮合當天」（i，非訊號產生日）的真實成交量計算，
                        # 這樣才是實際要吃下這筆量的那一天，而非訊號產生的前一天。
                        day_volume = BacktestEngine._safe_float(row.get('volume', np.nan)) if 'volume' in df.columns else np.nan
                        participation_pct = (position / day_volume * 100) if pd.notna(day_volume) and day_volume > 0 else np.nan
                        trades.append({'type': 'Buy', 'date': current_date, 'price': fill_price,
                                        'fee': fee, 'reason': reason, 'participation_pct': participation_pct})
                    elif action == 'sell' and holding and _limit_locked(i, 'down'):
                        unfilled_trades.append({'type': 'Sell', 'date': current_date,
                            'reason': 'limit_down_locked_unfilled', 'signal_reason': reason})
                    elif action == 'sell' and holding:
                        fill_price = o * (1 - slippage)
                        gross = position * fill_price
                        fee = gross * sell_fee_pct
                        tax = gross * sell_tax_pct
                        net_proceeds = gross - fee - tax
                        capital += net_proceeds
                        pnl = (fill_price - buy_price) / buy_price if buy_price else 0.0
                        net_pnl = net_proceeds - position_cost_basis
                        net_pnl_pct = (net_pnl / position_cost_basis) if position_cost_basis else 0.0
                        trades.append({'type': 'Sell', 'date': current_date, 'price': fill_price,
                                        'fee': fee + tax, 'pnl': pnl, 'pnl_net_pct': net_pnl_pct,
                                        'pnl_net_cash': net_pnl, 'reason': reason})
                        position = 0.0
                        holding = False
                        buy_price = 0.0
                        position_cost_basis = 0.0
                        entry_stop = np.nan
                        entry_target = np.nan
                    pending_signal = None

            # ---- 持倉中：優先檢查 ATR 參考停損停利觸價（用當日高低價判斷，較符合實際）----
            exited_intrabar = False
            if holding and use_atr_exit and _limit_locked(i, 'down') and (
                    (pd.notna(entry_stop) and l <= entry_stop) or (pd.notna(entry_target) and h >= entry_target)):
                unfilled_trades.append({'type': 'Sell', 'date': current_date,
                    'reason': 'limit_down_locked_unfilled', 'signal_reason': 'atr_exit'})
                exited_intrabar = True  # 當日無法出場，避免同日重複產生出場訊號
            elif holding and use_atr_exit:
                if pd.notna(entry_stop) and l <= entry_stop:
                    fill_price = min(entry_stop, o) * (1 - slippage)  # 開盤跳空低於參考停損則以開盤價出場
                    gross = position * fill_price
                    fee = gross * sell_fee_pct
                    tax = gross * sell_tax_pct
                    net_proceeds = gross - fee - tax
                    capital += net_proceeds
                    pnl = (fill_price - buy_price) / buy_price if buy_price else 0.0
                    net_pnl = net_proceeds - position_cost_basis
                    net_pnl_pct = (net_pnl / position_cost_basis) if position_cost_basis else 0.0
                    trades.append({'type': 'Sell', 'date': current_date, 'price': fill_price,
                                    'fee': fee + tax, 'pnl': pnl, 'pnl_net_pct': net_pnl_pct,
                                    'pnl_net_cash': net_pnl, 'reason': 'stop_loss'})
                    position = 0.0
                    holding = False
                    buy_price = 0.0
                    position_cost_basis = 0.0
                    entry_stop = np.nan
                    entry_target = np.nan
                    exited_intrabar = True
                elif pd.notna(entry_target) and h >= entry_target:
                    fill_price = max(entry_target, o) * (1 - slippage)
                    gross = position * fill_price
                    fee = gross * sell_fee_pct
                    tax = gross * sell_tax_pct
                    net_proceeds = gross - fee - tax
                    capital += net_proceeds
                    pnl = (fill_price - buy_price) / buy_price if buy_price else 0.0
                    net_pnl = net_proceeds - position_cost_basis
                    net_pnl_pct = (net_pnl / position_cost_basis) if position_cost_basis else 0.0
                    trades.append({'type': 'Sell', 'date': current_date, 'price': fill_price,
                                    'fee': fee + tax, 'pnl': pnl, 'pnl_net_pct': net_pnl_pct,
                                    'pnl_net_cash': net_pnl, 'reason': 'target'})
                    position = 0.0
                    holding = False
                    buy_price = 0.0
                    position_cost_basis = 0.0
                    entry_stop = np.nan
                    entry_target = np.nan
                    exited_intrabar = True

            # ---- 產生新訊號（延遲到下一根 K 棒才成交）----
            if not exited_intrabar:
                if score >= entry_threshold and not holding and pending_signal is None:
                    pending_signal = ('buy', 'ai_score_entry', i)
                elif score <= exit_score_threshold and holding and pending_signal is None:
                    pending_signal = ('sell', 'ai_score_exit', i)

            # 對未平倉部位按「假設此刻清算」扣除預估賣出成本，避免期末持倉的
            # 權益曲線因完全忽略賣出手續費/證交稅而偏高；不是實際成交紀錄。
            liquidation_cost = position * c * (sell_fee_pct + sell_tax_pct) if holding else 0.0
            current_equity = capital + (position * c) - liquidation_cost
            equity_curve.append(current_equity)

        df['equity'] = equity_curve

        total_return = (equity_curve[-1] - initial_capital) / initial_capital * 100
        equity_series = pd.Series(equity_curve)
        roll_max = equity_series.cummax()
        drawdown = (equity_series - roll_max) / roll_max.replace(0, np.nan)
        max_drawdown = drawdown.min() * 100 if not drawdown.empty else 0.0

        sell_trades = [t for t in trades if t['type'] == 'Sell']
        buy_trades = [t for t in trades if t['type'] == 'Buy']
        win_trades = [t for t in sell_trades if t.get('pnl_net_pct', t.get('pnl', 0)) > 0]
        win_rate = (len(win_trades) / len(sell_trades) * 100) if len(sell_trades) > 0 else 0.0
        total_fees = sum(t.get('fee', 0) for t in trades)

        # v2.9.7 新增：參與率統計（見 class docstring 說明）
        participation_values = [t['participation_pct'] for t in buy_trades
                                 if pd.notna(t.get('participation_pct'))]
        high_participation_trades = [p for p in participation_values if p > max_participation_pct]
        if participation_values:
            liquidity_realism = {
                'checked': True,
                'avg_participation_pct': round(float(np.mean(participation_values)), 2),
                'max_participation_pct': round(float(np.max(participation_values)), 2),
                'high_participation_trades': len(high_participation_trades),
                'high_participation_trades_pct': round(
                    len(high_participation_trades) / len(participation_values) * 100, 1
                ),
                'threshold_pct': max_participation_pct,
                'note': (
                    f"買進交易中有 {len(high_participation_trades)}/{len(participation_values)} 筆"
                    f"（{round(len(high_participation_trades) / len(participation_values) * 100, 1)}%）"
                    f"的買進股數超過當天真實成交量的 {max_participation_pct:.0f}%，這些交易在真實市場"
                    f"很難原價足量成交，實際績效可能不如此回測結果——參與率門檻為經驗法則，"
                    f"非監管硬性規定。"
                ) if high_participation_trades else (
                    f"所有買進交易的參與率皆未超過 {max_participation_pct:.0f}% 門檻，"
                    f"就流動性角度而言，此回測的成交假設相對合理。"
                ),
            }
        else:
            liquidity_realism = {
                'checked': False,
                'note': "⚠️ df 缺少 volume 欄位或無有效買進交易，未執行參與率檢查。",
            }

        stop_exits = len([t for t in sell_trades if t.get('reason') == 'stop_loss'])
        target_exits = len([t for t in sell_trades if t.get('reason') == 'target'])
        score_exits = len([t for t in sell_trades if t.get('reason') == 'ai_score_exit'])

        # ⚠️ v2.9.5 新增：原本 summary 只有 total_return / max_drawdown / win_rate，
        # 缺少 CAGR、Sharpe、Sortino、Expectancy、Profit Factor 這幾個專業機構
        # 評估策略時的標準指標——沒有這些，兩個策略之間唯一能比的只有總報酬率，
        # 但總報酬率完全無法反映「這個報酬是承擔多大風險/多穩定換來的」。
        # 同時保留原始價格漲跌率（gross）與扣除買賣手續費、證交稅後的淨報酬。
        # 既有 summary 的 avg_win/avg_loss/expectancy 改採淨報酬，避免把毛報酬當成實際績效。
        gross_pnl_list = [t.get('pnl', 0.0) for t in sell_trades]
        net_pnl_pct_list = [t.get('pnl_net_pct', t.get('pnl', 0.0)) for t in sell_trades]
        net_pnl_cash_list = [t.get('pnl_net_cash', t.get('pnl', 0.0)) for t in sell_trades]
        win_pnls = [p for p in net_pnl_pct_list if p > 0]
        loss_pnls = [p for p in net_pnl_pct_list if p <= 0]

        avg_win_pct = (np.mean(win_pnls) * 100) if win_pnls else 0.0
        avg_loss_pct = (abs(np.mean(loss_pnls)) * 100) if loss_pnls else 0.0
        gross_expectancy_pct = (np.mean(gross_pnl_list) * 100) if gross_pnl_list else 0.0
        expectancy_pct = (np.mean(net_pnl_pct_list) * 100) if net_pnl_pct_list else 0.0

        # Profit Factor 以各筆交易「淨損益金額」合計計算，而非未扣成本的百分比相加。
        net_profit = sum(p for p in net_pnl_cash_list if p > 0)
        net_loss = abs(sum(p for p in net_pnl_cash_list if p < 0))
        profit_factor = (net_profit / net_loss) if net_loss > 0 else (np.inf if net_profit > 0 else 0.0)

        # CAGR：用實際交易日數年化，避免不同回測區間長度的策略被總報酬率誤導比較
        trading_days = max(n, 1)
        years = trading_days / 252.0
        cagr = (((equity_curve[-1] / initial_capital) ** (1 / years) - 1) * 100) if years > 0 and equity_curve[-1] > 0 else np.nan

        # Sharpe / Sortino：用權益曲線的日報酬率計算，無風險利率簡化為 0
        equity_returns = equity_series.pct_change().dropna()
        if len(equity_returns) > 5 and equity_returns.std() > 0:
            sharpe = (equity_returns.mean() / equity_returns.std()) * np.sqrt(252)
        else:
            sharpe = np.nan

        downside_returns = equity_returns[equity_returns < 0]
        if len(equity_returns) > 5 and len(downside_returns) > 0 and downside_returns.std() > 0:
            sortino = (equity_returns.mean() / downside_returns.std()) * np.sqrt(252)
        else:
            sortino = np.nan

        summary = {
            'initial_capital': initial_capital,
            'final_equity': equity_curve[-1] if equity_curve else initial_capital,
            'total_return': total_return,
            'cagr_pct': round(cagr, 2) if pd.notna(cagr) else None,
            'max_drawdown': max_drawdown,
            'sharpe_ratio': round(float(sharpe), 2) if pd.notna(sharpe) else None,
            'sortino_ratio': round(float(sortino), 2) if pd.notna(sortino) else None,
            'total_trades': len(sell_trades),
            'win_rate': win_rate,
            'avg_win_pct': round(avg_win_pct, 2),
            'avg_loss_pct': round(avg_loss_pct, 2),
            'expectancy_pct': round(expectancy_pct, 2),  # 扣除成本後的每筆平均報酬率
            'gross_expectancy_pct': round(gross_expectancy_pct, 2),
            'profit_factor': round(profit_factor, 2) if np.isfinite(profit_factor) else None,  # 淨損益金額口徑
            'open_position': bool(holding),
            'unrealized_net_return_pct': round(((position * (df.iloc[-1]['close'] * (1 - sell_fee_pct - sell_tax_pct)) - position_cost_basis) / position_cost_basis) * 100, 2) if holding and position_cost_basis else None,
            'total_fees_paid': total_fees,
            'cost_breakdown': {
                'buy_fee_pct': buy_fee_pct * 100, 'sell_fee_pct': sell_fee_pct * 100,
                'sell_tax_pct': sell_tax_pct * 100, 'slippage_bps': slippage_bps,
                'total_fees_paid': total_fees,
                'cost_drag_pct_of_initial': round(total_fees / initial_capital * 100, 3) if initial_capital else None,
                'note': '手續費/證交稅已逐筆扣除；滑價以買進加價、賣出減價反映於成交價，'
                        '未另計入 total_fees_paid。ETF 證交稅率 0.1%、個股 0.3%（instrument_type 決定，可用 sell_tax_pct 覆寫）。',
            },
            'unfilled_trades': unfilled_trades,
            'unfilled_count': len(unfilled_trades),
            'execution_assumptions': {
                'assume_limit_lock_unfilled': assume_limit_lock_unfilled,
                'limit_pct': limit_pct, 'limit_tolerance_pct': limit_tolerance_pct,
                'note': '一字漲停買單/一字跌停賣單假設當日未成交，訊號取消、次日條件仍成立才重新觸發；'
                        '以高=低且漲跌幅接近漲跌停近似判斷，實際成交依委託排隊與盤中打開情形。',
            },
            'liquidity_realism': liquidity_realism,
            'exit_breakdown': {
                '參考停損出場': stop_exits,
                '停利出場': target_exits,
                '趨勢強度指數轉弱出場': score_exits,
            },
            'note': (
                "⚠️ 此為樣本內回測 (In-Sample)，進出場門檻與策略引擎顯示門檻相同，"
                "不構成樣本外 (Out-of-Sample) 驗證，僅供邏輯檢視，不應直接作為績效保證。"
                "既有 avg_win_pct/avg_loss_pct/expectancy_pct 採扣除買進手續費、賣出手續費與證交稅後的交易淨報酬；"
                "gross_expectancy_pct 保留未扣交易成本的價格報酬作為對照。Profit Factor 以淨損益金額計算。"
                "Sharpe/Sortino 以無風險利率=0簡化計算，交易筆數過少時（例如<10筆）"
                "這些統計量的可信度很低，請一併參考 total_trades。"
            ),
        }

        return df, summary

    # ==========================================
    # 7. 多策略比較 (Strategy Comparison)
    # ==========================================
    # ⚠️ v2.9.5 新增：原本只能個別呼叫 run_backtest 一次比一次，沒有一個
    # 統一的比較框架。這裡讓使用者可以一次傳入多組參數（例如不同的
    # entry_threshold/exit_score_threshold 組合，模擬「策略A vs 策略B」），
    # 回傳一張並排比較表，用 CAGR/Sharpe/Sortino/Win Rate/MDD/Expectancy/
    # Profit Factor 這幾個機構常用指標排序，取代「憑感覺選策略」。
    @staticmethod
    def compare_strategies(df: pd.DataFrame, strategies: list, initial_capital: float = 100000) -> pd.DataFrame:
        """
        參數：
            strategies : list of dict，每個 dict 是要傳給 run_backtest 的參數組合，
                         務必包含 'name' 鍵作為策略顯示名稱，例如：
                         [
                           {'name': '積極型(70/45)', 'entry_threshold': 70, 'exit_score_threshold': 45},
                           {'name': '保守型(80/55)', 'entry_threshold': 80, 'exit_score_threshold': 55},
                         ]
        回傳：
            pd.DataFrame，每列是一個策略的績效指標，依 Sharpe Ratio 由高到低排序
            （而非依總報酬率排序——高報酬率若伴隨極端風險，不代表是更好的策略）。
        """
        rows = []
        for strat in strategies:
            strat = dict(strat)
            name = strat.pop('name', f"策略{len(rows)+1}")
            try:
                _, summary = BacktestEngine.run_backtest(df, initial_capital=initial_capital, **strat)
                rows.append({
                    '策略名稱': name,
                    '總報酬率(%)': round(summary['total_return'], 2),
                    'CAGR(%)': summary['cagr_pct'],
                    '最大回撤(%)': round(summary['max_drawdown'], 2),
                    'Sharpe': summary['sharpe_ratio'],
                    'Sortino': summary['sortino_ratio'],
                    '勝率(%)': round(summary['win_rate'], 1),
                    '交易次數': summary['total_trades'],
                    '期望值(%)': summary['expectancy_pct'],
                    'Profit Factor': summary['profit_factor'],
                })
            except Exception as e:
                rows.append({'策略名稱': name, '總報酬率(%)': None, 'CAGR(%)': None,
                             '最大回撤(%)': None, 'Sharpe': None, 'Sortino': None,
                             '勝率(%)': None, '交易次數': 0, '期望值(%)': None,
                             'Profit Factor': None, '錯誤': str(e)})

        result = pd.DataFrame(rows)
        if not result.empty and 'Sharpe' in result.columns:
            result = result.sort_values('Sharpe', ascending=False, na_position='last').reset_index(drop=True)
        return result

    # ==========================================
    # 8. 樣本外分段驗證 (Walk-Forward Style Out-of-Sample Validation)
    # ==========================================
    # ⚠️ v2.9.6 新增，且務必先讀這段誠實揭露：
    # 本專案的 ai_score 進出場門檻是「寫死的常數」，不是從歷史資料「擬合/
    # 優化」出來的參數，嚴格來說沒有「訓練集」可言，因此無法做學術定義上
    # 完整的 Walk-Forward Optimization（那需要每個窗口重新優化參數、再套用
    # 到下一個窗口）。
    #
    # 這裡能夠誠實提供、也確實有價值的是：把資料切成連續的時間分段，
    # 各自獨立回測，檢查「同一組固定門檻，在不同時間窗口的表現是否一致」
    # ——如果策略只在其中一段（例如牛市段）績效好、其他段全部虧錢，
    # 代表這組門檻是對特定市場狀態過擬合，而不是真的穩健。這是「時間穩健性
    # 檢定」，不是「參數優化後的樣本外驗證」，兩者不要混為一談，這裡的
    # summary note 會明講這個差異。
    @staticmethod
    def run_segment_validation(df: pd.DataFrame, n_segments: int = 4, initial_capital: float = 100000,
                                **backtest_kwargs) -> dict:
        """
        把 df 依時間順序切成 n_segments 段（不重疊），對每一段獨立呼叫
        run_backtest（每段都用同樣的固定參數、各自從 initial_capital 起算），
        回傳每段結果與跨段一致性統計。

        跨段一致性統計包含：
          consistent_positive_segments : 總報酬率為正的段數
          consistency_ratio             : 上述段數 / 總段數（越接近1代表策略在
                                          不同時間窗口都能賺錢，穩健性越高；
                                          偏低代表績效高度依賴特定市場狀態）
        """
        df = df.sort_values('date').reset_index(drop=True)
        n = len(df)
        if n < n_segments * 30:
            return {
                'status': 'insufficient_data',
                'message': f'⚠️ 資料筆數（{n}）不足以切成 {n_segments} 段（每段至少需30個交易日），'
                           f'建議減少 n_segments 或提供更長的歷史資料。',
            }

        segment_size = n // n_segments
        segments = []
        for i in range(n_segments):
            start = i * segment_size
            end = n if i == n_segments - 1 else (i + 1) * segment_size
            seg_df = df.iloc[start:end].reset_index(drop=True)
            if len(seg_df) < 30:
                continue
            try:
                _, summary = BacktestEngine.run_backtest(seg_df, initial_capital=initial_capital, **backtest_kwargs)
                segments.append({
                    'segment': i + 1,
                    'date_start': str(seg_df['date'].iloc[0]),
                    'date_end': str(seg_df['date'].iloc[-1]),
                    'total_return': summary['total_return'],
                    'max_drawdown': summary['max_drawdown'],
                    'win_rate': summary['win_rate'],
                    'total_trades': summary['total_trades'],
                    'sharpe_ratio': summary['sharpe_ratio'],
                })
            except Exception as e:
                segments.append({'segment': i + 1, 'error': str(e)})

        valid_segments = [s for s in segments if 'error' not in s]
        positive_segments = [s for s in valid_segments if s['total_return'] > 0]
        consistency_ratio = (len(positive_segments) / len(valid_segments)) if valid_segments else 0.0

        return {
            'status': 'ok',
            'segments': segments,
            'n_segments': n_segments,
            'consistent_positive_segments': len(positive_segments),
            'consistency_ratio': round(consistency_ratio, 2),
            'note': (
                "⚠️ 這是「固定門檻在不同時間段的穩健性檢定」，不是「參數優化後的樣本外驗證」"
                "（本系統的進出場門檻本來就不是從資料擬合出來的，沒有可優化的訓練集）。"
                "consistency_ratio 偏低（例如<0.5）代表這組門檻的績效高度依賴特定市場狀態，"
                "不宜直接視為「未來也會賺錢」的保證。"
            ),
        }