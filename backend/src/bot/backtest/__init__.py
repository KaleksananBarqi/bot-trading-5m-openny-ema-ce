"""Paket mesin backtest realistis (data loader, simulator, metrik, dan CLI)."""

from bot.backtest.data_loader import BinanceHistoricalDataLoader, generate_synthetic_candles
from bot.backtest.metrics import BacktestMetrics, compute_metrics, export_trades_to_csv
from bot.backtest.simulator import (
    BacktestConfig,
    BacktestResult,
    BacktestSimulator,
    EquityPoint,
    TradeRecord,
)

__all__ = [
    "BacktestConfig",
    "BacktestMetrics",
    "BacktestResult",
    "BacktestSimulator",
    "BinanceHistoricalDataLoader",
    "EquityPoint",
    "TradeRecord",
    "compute_metrics",
    "export_trades_to_csv",
    "generate_synthetic_candles",
]
