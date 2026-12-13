"""CLI runner untuk menjalankan backtest dari terminal dan membandingkan mode exit."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from bot.backtest.data_loader import BinanceHistoricalDataLoader, generate_synthetic_candles
from bot.backtest.metrics import BacktestMetrics, compute_metrics, export_trades_to_csv
from bot.backtest.simulator import BacktestConfig, BacktestSimulator
from bot.core.models import ExitMode, StrategyConfig


def _parse_date_ms(date_str: str, end_of_day: bool = False) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    if end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59)
    return int(dt.timestamp() * 1000)


def _format_pf(pf: float) -> str:
    return "INF" if pf == float("inf") else f"{pf:.2f}"


def _print_comparison_table(rows: list[tuple[str, BacktestMetrics]]) -> None:
    header = (
        f"{'Mode Exit':<15} | {'Trades':>6} | {'Winrate':>8} | {'Net %':>8} | "
        f"{'PF':>6} | {'MaxDD %':>8} | {'Exp (R)':>8} | {'Fees+Fund':>10}"
    )
    print("\n" + "=" * len(header))
    print(header)
    print("-" * len(header))
    for mode_name, m in rows:
        cost = m.total_fees_usd + m.total_funding_usd
        print(
            f"{mode_name:<15} | {m.total_trades:>6d} | {m.winrate_pct:>7.2f}% | "
            f"{m.net_profit_pct:>7.2f}% | {_format_pf(m.profit_factor):>6} | "
            f"{m.max_drawdown_pct:>7.2f}% | {m.expectancy_r:>8.3f} | {cost:>10.2f}"
        )
    print("=" * len(header) + "\n")


def main(argv: list[str] | None = None) -> int:
    """Titik masuk CLI `bot-backtest`."""
    parser = argparse.ArgumentParser(
        description="Backtester NY Open 5m EMA + Chandelier Exit (Binance Futures)"
    )
    parser.add_argument("--symbol", default="BTCUSDT", help="Pair futures (default: BTCUSDT)")
    parser.add_argument("--start", default="2025-01-01", help="Tanggal mulai UTC YYYY-MM-DD")
    parser.add_argument("--end", default="2025-03-31", help="Tanggal akhir UTC YYYY-MM-DD")
    parser.add_argument(
        "--exit-mode",
        choices=[m.value for m in ExitMode],
        default=ExitMode.TRAILING_PURE.value,
        help="Mode exit tunggal jika tidak memakai --compare-modes",
    )
    parser.add_argument(
        "--compare-modes",
        action="store_true",
        help="Bandingkan seluruh 3 mode exit (trailing_pure, fixed_rr, hybrid)",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Gunakan data sintetis offline (tanpa koneksi ke Binance)",
    )
    parser.add_argument("--days", type=int, default=90, help="Jumlah hari untuk mode --synthetic")
    parser.add_argument("--csv", type=Path, default=None, help="Path ekspor CSV trade history")
    parser.add_argument("--proxy", default=None, help="URL proxy HTTP/SOCKS5 opsional")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("../data"),
        help="Direktori penyimpanan cache Parquet",
    )

    args = parser.parse_args(argv)

    if args.synthetic:
        candles = generate_synthetic_candles(num_days=args.days)
        funding_rates = None
    else:
        start_ms = _parse_date_ms(args.start, end_of_day=False)
        end_ms = _parse_date_ms(args.end, end_of_day=True)
        loader = BinanceHistoricalDataLoader(data_dir=args.data_dir, proxy_url=args.proxy)
        candles = loader.load_ohlcv(symbol=args.symbol, start_ms=start_ms, end_ms=end_ms)
        funding_rates = loader.load_funding_rates(
            symbol=args.symbol, start_ms=start_ms, end_ms=end_ms
        )

    modes = list(ExitMode) if args.compare_modes else [ExitMode(args.exit_mode)]
    bt_cfg = BacktestConfig()
    summary_rows: list[tuple[str, BacktestMetrics]] = []

    for mode in modes:
        strat_cfg = StrategyConfig(symbols=[args.symbol], exit_mode=mode)
        sim = BacktestSimulator(strategy_config=strat_cfg, backtest_config=bt_cfg)
        res = sim.run(symbol=args.symbol, candles=candles, funding_rates=funding_rates)
        metrics = compute_metrics(res.trades, res.equity_curve, bt_cfg.initial_capital)
        summary_rows.append((mode.value, metrics))

        if args.csv is not None and not args.compare_modes:
            export_trades_to_csv(res.trades, args.csv)
            print(f"CSV riwayat trade diekspor ke: {args.csv}")

    _print_comparison_table(summary_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
