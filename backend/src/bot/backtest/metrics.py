"""Perhitungan metrik kuantitatif performa backtest dan ekspor CSV."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bot.backtest.simulator import EquityPoint, TradeRecord


@dataclass(frozen=True)
class BacktestMetrics:
    """Ringkasan statistik performa hasil backtest."""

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


def compute_metrics(
    trades: list[TradeRecord],
    equity_curve: list[EquityPoint],
    initial_capital: float,
) -> BacktestMetrics:
    """Menghitung metrik lengkap termasuk Profit Factor, Max Drawdown, dan Expectancy R."""
    final_equity = equity_curve[-1].equity if equity_curve else initial_capital
    net_profit_usd = final_equity - initial_capital
    net_profit_pct = (net_profit_usd / initial_capital) * 100.0 if initial_capital > 0 else 0.0

    total_trades = len(trades)
    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl <= 0]

    win_count = len(wins)
    loss_count = len(losses)
    winrate_pct = (win_count / total_trades) * 100.0 if total_trades > 0 else 0.0

    gross_profit = sum(t.net_pnl for t in wins)
    gross_loss = abs(sum(t.net_pnl for t in losses))
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    # Hitung Max Drawdown dari equity curve
    peak = initial_capital
    max_dd_usd = 0.0
    max_dd_pct = 0.0
    for pt in equity_curve:
        if pt.equity > peak:
            peak = pt.equity
        dd_usd = peak - pt.equity
        dd_pct = (dd_usd / peak) * 100.0 if peak > 0 else 0.0
        if dd_usd > max_dd_usd:
            max_dd_usd = dd_usd
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct

    expectancy_r = (
        sum(t.r_multiple for t in trades) / total_trades if total_trades > 0 else 0.0
    )
    avg_win_r = sum(t.r_multiple for t in wins) / win_count if win_count > 0 else 0.0
    avg_loss_r = sum(t.r_multiple for t in losses) / loss_count if loss_count > 0 else 0.0
    avg_hold_hours = (
        sum(t.hold_minutes for t in trades) / total_trades / 60.0 if total_trades > 0 else 0.0
    )
    total_fees_usd = sum(t.fee_paid for t in trades)
    total_funding_usd = sum(t.funding_paid for t in trades)

    return BacktestMetrics(
        initial_capital=initial_capital,
        final_equity=final_equity,
        net_profit_usd=net_profit_usd,
        net_profit_pct=net_profit_pct,
        total_trades=total_trades,
        win_count=win_count,
        loss_count=loss_count,
        winrate_pct=winrate_pct,
        profit_factor=profit_factor,
        max_drawdown_usd=max_dd_usd,
        max_drawdown_pct=max_dd_pct,
        expectancy_r=expectancy_r,
        avg_win_r=avg_win_r,
        avg_loss_r=avg_loss_r,
        avg_hold_hours=avg_hold_hours,
        total_fees_usd=total_fees_usd,
        total_funding_usd=total_funding_usd,
    )


def export_trades_to_csv(trades: list[TradeRecord], output_path: Path) -> Path:
    """Mengekspor seluruh riwayat trade hasil backtest ke file CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "position_id",
        "symbol",
        "side",
        "qty",
        "entry_price",
        "exit_price",
        "initial_sl",
        "entry_time_utc",
        "exit_time_utc",
        "exit_reason",
        "gross_pnl",
        "fee_paid",
        "funding_paid",
        "net_pnl",
        "r_multiple",
        "hold_minutes",
    ]
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for t in trades:
            entry_iso = datetime.fromtimestamp(
                t.entry_time_ms / 1000.0, tz=UTC
            ).isoformat()
            exit_iso = datetime.fromtimestamp(
                t.exit_time_ms / 1000.0, tz=UTC
            ).isoformat()
            writer.writerow(
                {
                    "position_id": t.position_id,
                    "symbol": t.symbol,
                    "side": t.side.value,
                    "qty": f"{t.qty:.6f}",
                    "entry_price": f"{t.entry_price:.4f}",
                    "exit_price": f"{t.exit_price:.4f}",
                    "initial_sl": f"{t.initial_sl:.4f}",
                    "entry_time_utc": entry_iso,
                    "exit_time_utc": exit_iso,
                    "exit_reason": t.exit_reason.value,
                    "gross_pnl": f"{t.gross_pnl:.4f}",
                    "fee_paid": f"{t.fee_paid:.4f}",
                    "funding_paid": f"{t.funding_paid:.4f}",
                    "net_pnl": f"{t.net_pnl:.4f}",
                    "r_multiple": f"{t.r_multiple:.4f}",
                    "hold_minutes": f"{t.hold_minutes:.1f}",
                }
            )
    return output_path
