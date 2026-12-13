"""Skema request dan response Pydantic untuk REST API & WebSocket."""

from __future__ import annotations

from pydantic import BaseModel, Field

from bot.core.models import ExitMode, StrategyConfig
from bot.execution.base import ExecutionMode


class BotStartRequest(BaseModel):
    """Permintaan untuk menyalakan trading engine."""

    mode: ExecutionMode = ExecutionMode.PAPER
    paper_equity: float = Field(default=10000.0, gt=0.0)


class KillSwitchRequest(BaseModel):
    """Permintaan untuk mengeksekusi Emergency Kill Switch."""

    reason: str = "Kill Switch dari GUI Lokal"


class BacktestRunRequest(BaseModel):
    """Parameter lengkap untuk menjalankan simulasi backtest melalui GUI."""

    symbol: str = "BTCUSDT"
    start_date: str = "2025-01-01"
    end_date: str = "2025-03-31"
    use_synthetic: bool = True
    days: int = Field(default=60, ge=7, le=365)
    initial_capital: float = Field(default=10000.0, gt=0.0)
    taker_fee_pct: float = Field(default=0.0005, ge=0.0)
    maker_fee_pct: float = Field(default=0.0002, ge=0.0)
    slippage_pct: float = Field(default=0.0002, ge=0.0)
    exit_mode: ExitMode = ExitMode.TRAILING_PURE
    compare_modes: bool = True
    strategy_override: StrategyConfig | None = None


class ChartCandlePoint(BaseModel):
    """Satu titik candle beserta overlay EMA dan Chandelier Exit untuk Lightweight Charts."""

    time: int  # Epoch detik UTC (standar TradingView Lightweight Charts)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    ema: float | None = None
    ce_long: float | None = None
    ce_short: float | None = None


class ChartMarkerPoint(BaseModel):
    """Marker entry atau exit pada chart."""

    time: int
    position: str  # "belowBar" | "aboveBar"
    color: str
    shape: str  # "arrowUp" | "arrowDown" | "circle"
    text: str


class BacktestChartBundle(BaseModel):
    """Paket data chart lengkap hasil backtest."""

    symbol: str
    candles: list[ChartCandlePoint]
    markers: list[ChartMarkerPoint]


class BacktestMetricsDTO(BaseModel):
    """Serialisasi metrik backtest untuk respons JSON."""

    mode: str
    initial_capital: float
    final_equity: float
    net_profit_usd: float
    net_profit_pct: float
    total_trades: int
    win_count: int
    loss_count: int
    winrate_pct: float
    profit_factor: float
    max_drawdown_usd: float
    max_drawdown_pct: float
    expectancy_r: float
    avg_win_r: float
    avg_loss_r: float
    avg_hold_hours: float
    total_fees_usd: float
    total_funding_usd: float


class BacktestTradeDTO(BaseModel):
    """Serialisasi satu baris riwayat trade hasil backtest."""

    position_id: str
    symbol: str
    side: str
    qty: float
    entry_price: float
    exit_price: float
    initial_sl: float
    entry_time_ms: int
    exit_time_ms: int
    exit_reason: str
    gross_pnl: float
    fee_paid: float
    funding_paid: float
    net_pnl: float
    r_multiple: float
    hold_minutes: float


class EquityPointDTO(BaseModel):
    """Titik kurva ekuitas (waktu epoch detik dan nilai ekuitas)."""

    time: int
    equity: float


class BacktestRunResponse(BaseModel):
    """Hasil lengkap eksekusi backtest untuk Backtest Lab GUI."""

    symbol: str
    primary_mode: str
    metrics: BacktestMetricsDTO
    comparison: list[BacktestMetricsDTO]
    equity_curve: list[EquityPointDTO]
    trades: list[BacktestTradeDTO]
    chart_data: BacktestChartBundle


class StatusSnapshotResponse(BaseModel):
    """Snapshot status bot, posisi aktif, log terbaru, dan konfigurasi."""

    status: str
    mode: str | None = None
    equity_usdt: float = 0.0
    config: StrategyConfig
    open_positions: list[dict]
    recent_logs: list[dict]
    reconcile_warning: list[str] = Field(default_factory=list)


class ConfigUpdateResponse(BaseModel):
    """Respons pembaruan konfigurasi strategi."""

    config: StrategyConfig
    saved_version_id: int
    applied_immediately: bool
    message: str
