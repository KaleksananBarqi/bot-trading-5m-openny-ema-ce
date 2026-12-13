"""CLI runner `bot-run` untuk menjalankan bot pada mode Paper, Testnet, atau Live."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal

from bot.config import AppSettings
from bot.core.models import ExitMode, MarginMode, StrategyConfig
from bot.engine.runner import TradingEngineRunner
from bot.execution.base import BotStatus, ExecutionGateway, ExecutionMode
from bot.execution.binance_adapter import BinanceExecutionAdapter
from bot.execution.paper_broker import PaperBroker
from bot.notifications.notifier import NotificationDispatcher
from bot.persistence.db import Database
from bot.persistence.repositories import BotRepository


async def _run_bot(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = AppSettings()
    mode = ExecutionMode(args.mode)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    strategy_config = StrategyConfig(
        symbols=symbols,
        exit_mode=ExitMode(args.exit_mode),
        margin_mode=MarginMode(args.margin_mode),
        max_leverage=args.max_leverage,
        risk_per_trade_pct=args.risk_pct,
    )

    db = Database(settings.db_path)
    await db.connect()
    repo = BotRepository(db)

    notifier = NotificationDispatcher(
        telegram_bot_token=settings.telegram_bot_token,
        telegram_chat_id=settings.telegram_chat_id,
        discord_webhook_url=settings.discord_webhook_url,
        proxy_url=settings.proxy_url,
    )

    gateway: ExecutionGateway
    if mode == ExecutionMode.PAPER:
        gateway = PaperBroker(
            initial_equity=args.paper_equity,
            proxy_url=settings.proxy_url,
        )
    elif mode == ExecutionMode.TESTNET:
        if not settings.binance_testnet_api_key or not settings.binance_testnet_api_secret:
            raise ValueError(
                "BINANCE_TESTNET_API_KEY dan BINANCE_TESTNET_API_SECRET wajib diisi di .env."
            )
        gateway = BinanceExecutionAdapter(
            mode=mode,
            api_key=settings.binance_testnet_api_key,
            api_secret=settings.binance_testnet_api_secret,
            proxy_url=settings.proxy_url,
        )
    else:
        if not settings.binance_api_key or not settings.binance_api_secret:
            raise ValueError("BINANCE_API_KEY dan BINANCE_API_SECRET wajib diisi di .env.")
        gateway = BinanceExecutionAdapter(
            mode=mode,
            api_key=settings.binance_api_key,
            api_secret=settings.binance_api_secret,
            proxy_url=settings.proxy_url,
        )

    runner = TradingEngineRunner(
        mode=mode,
        strategy_config=strategy_config,
        gateway=gateway,
        repo=repo,
        notifier=notifier,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    try:
        report = await runner.start(start_watchers=True)
        if runner.status == BotStatus.PAUSED_RECONCILE:
            logging.warning(
                "Bot dijeda (PAUSED_RECONCILE) karena ada posisi tidak tercatat: %s",
                report.untracked_exchange_positions,
            )
            return 2

        logging.info(
            "Bot berjalan (mode=%s, symbols=%s). Tekan Ctrl+C untuk berhenti.",
            mode,
            symbols,
        )
        await stop_event.wait()
    finally:
        await runner.stop()
        await db.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Titik masuk CLI `bot-run`."""
    parser = argparse.ArgumentParser(description="Menjalankan NY Open EMA+CE Trading Bot")
    parser.add_argument(
        "--mode",
        choices=[m.value for m in ExecutionMode],
        default=ExecutionMode.PAPER.value,
        help="Mode eksekusi: paper, testnet, atau live",
    )
    parser.add_argument(
        "--symbols",
        default="BTCUSDT",
        help="Daftar pair dipisah koma (default: BTCUSDT)",
    )
    parser.add_argument(
        "--exit-mode",
        choices=[m.value for m in ExitMode],
        default=ExitMode.TRAILING_PURE.value,
        help="Mode exit: trailing_pure, fixed_rr, atau hybrid",
    )
    parser.add_argument(
        "--margin-mode",
        choices=[m.value for m in MarginMode],
        default=MarginMode.ISOLATED.value,
        help="Mode margin: isolated atau cross",
    )
    parser.add_argument("--max-leverage", type=float, default=5.0, help="Batas leverage maksimum")
    parser.add_argument(
        "--risk-pct",
        type=float,
        default=0.01,
        help="Risiko per trade (0.01 = 1%%)",
    )
    parser.add_argument(
        "--paper-equity",
        type=float,
        default=10000.0,
        help="Modal awal khusus mode paper",
    )

    args = parser.parse_args(argv)
    return asyncio.run(_run_bot(args))


if __name__ == "__main__":
    raise SystemExit(main())
