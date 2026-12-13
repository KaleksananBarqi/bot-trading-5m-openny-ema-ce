export type ExecutionMode = "paper" | "testnet" | "live";
export type ExitMode = "trailing_pure" | "fixed_rr" | "hybrid";
export type OverlapPolicy = "ignore" | "close_reverse" | "pyramid";
export type MarginMode = "cross" | "isolated";

export interface StrategyConfig {
  symbols: string[];
  timezone: string;
  session_hour: number;
  session_minute: number;
  trade_weekends: boolean;
  skip_us_holidays: boolean;
  ema_length: number;
  ce_atr_period: number;
  ce_atr_multiplier: number;
  ce_use_close: boolean;
  risk_per_trade_pct: number;
  max_total_risk_pct: number;
  max_concurrent_positions: number;
  margin_mode: MarginMode;
  max_leverage: number;
  liq_safety_buffer_pct: number;
  exit_mode: ExitMode;
  fixed_rr_ratio: number;
  partial_tp_rr: number;
  partial_tp_pct: number;
  move_sl_to_breakeven: boolean;
  min_sl_step_pct: number;
  overlap_policy: OverlapPolicy;
  max_pyramid_entries: number;
}

export interface StoredPosition {
  position_id: string;
  mode: string;
  symbol: string;
  side: "LONG" | "SHORT";
  qty: number;
  entry_price: number;
  initial_sl: number;
  current_sl: number;
  tp_price: number | null;
  partial_tp_price: number | null;
  partial_tp_taken: boolean;
  sl_order_id: string | null;
  tp_order_id: string | null;
  risk_pct: number;
  pyramid_count: number;
  status: string;
  opened_at_ms: number;
  updated_at_ms: number;
}

export interface ExecutionLogEntry {
  id: number | null;
  level: string;
  event_type: string;
  symbol: string | null;
  message: string;
  created_at_ms: number;
}

export interface StatusSnapshot {
  status: "STOPPED" | "RUNNING" | "PAUSED_RECONCILE" | "ERROR";
  mode: string | null;
  equity_usdt: number;
  config: StrategyConfig;
  open_positions: StoredPosition[];
  recent_logs: ExecutionLogEntry[];
  reconcile_warning: string[];
}

export interface ChartCandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number;
  ema?: number | null;
  ce_long?: number | null;
  ce_short?: number | null;
}

export interface ChartMarkerPoint {
  time: number;
  position: "belowBar" | "aboveBar";
  color: string;
  shape: "arrowUp" | "arrowDown" | "circle";
  text: string;
}

export interface BacktestMetrics {
  mode: string;
  initial_capital: number;
  final_equity: number;
  net_profit_usd: number;
  net_profit_pct: number;
  total_trades: number;
  win_count: number;
  loss_count: number;
  winrate_pct: number;
  profit_factor: number;
  max_drawdown_usd: number;
  max_drawdown_pct: number;
  expectancy_r: number;
  avg_win_r: number;
  avg_loss_r: number;
  avg_hold_hours: number;
  total_fees_usd: number;
  total_funding_usd: number;
}

export interface BacktestTrade {
  position_id: string;
  symbol: string;
  side: string;
  qty: number;
  entry_price: number;
  exit_price: number;
  initial_sl: number;
  entry_time_ms: number;
  exit_time_ms: number;
  exit_reason: string;
  gross_pnl: number;
  fee_paid: number;
  funding_paid: number;
  net_pnl: number;
  r_multiple: number;
  hold_minutes: number;
}

export interface BacktestRunResponse {
  symbol: string;
  primary_mode: string;
  metrics: BacktestMetrics;
  comparison: BacktestMetrics[];
  equity_curve: { time: number; equity: number }[];
  trades: BacktestTrade[];
  chart_data: {
    symbol: string;
    candles: ChartCandlePoint[];
    markers: ChartMarkerPoint[];
  };
}
